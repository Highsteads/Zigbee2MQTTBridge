#! /usr/bin/env python
# -*- coding: utf-8 -*-
# Filename:    z2m_mqtt.py
# Description: The MQTT client itself: broker resolution, connect/disconnect lifecycle,
#              the application-level liveness backstop that catches a wedged
#              half-open socket, publishing, and the paho callbacks.
#
#              A mixin on Plugin, extracted in v2.2.0 when plugin.py had grown
#              past 5,000 lines. `self` is the Plugin instance throughout, so
#              class attributes and the other mixins' methods resolve through
#              the MRO exactly as they did before the split.
# Author:      CliveS & Claude Opus 5
# Date:        14-08-2026
# Version:     1.0

import z2m_helpers

try:
    import indigo  # noqa: F401  — injected by the plugin host at runtime
except ImportError:
    indigo = None

import json
import time

try:
    import paho.mqtt.client as mqtt
except ImportError:
    mqtt = None

from z2m_constants import (
    DEVICE_LIST_WAIT, MQTT_SILENCE_LIMIT, MQTT_WATCHDOG_EVERY, RECONNECT_DELAY,
)
from z2m_link_health import NOT_ANSWERING, OFFLINE_ERROR
import z2m_secrets

# paho's MQTTErrorCode.MQTT_ERR_NO_CONN, written out because CI has no paho.
# A QoS 1 publish refused with it stays in paho's outgoing queue and is sent
# again when the same client reconnects (paho 2.1.0, finding 50).
MQTT_ERR_NO_CONN = 4

# The credentials are read through the MODULE, not imported by name, for the
# same late-binding reason as log(): `from z2m_secrets import MQTT_PORT` would
# freeze the value at import, so a test (or a future reload path) patching
# z2m_secrets would have no effect here and the mismatch would be silent.


# `log` is a LATE-BOUND delegate, deliberately not `from z2m_helpers import log`.
# A direct import binds the function object once at import time, so patching it
# in one module would leave every other module still calling the original — the
# split's first attempt broke 15 tests on exactly that. Resolving the attribute
# on each call keeps z2m_helpers as the single owner of logging, and therefore
# the single place to patch.
def log(*args, **kwargs):
    # Transparent pass-through: forward EXACTLY what the caller passed. Naming
    # the parameters here would turn `log(msg)` into a two-positional call,
    # which silently breaks anything that patches log with a narrower
    # signature — and a patched logger that raises TypeError is a confusing
    # way to discover a refactor changed a call shape.
    return z2m_helpers.log(*args, **kwargs)


def log_activity(*args, **kwargs):
    # Same late-binding reason as log() above: z2m_helpers stays the single
    # owner of logging and therefore the single place a test can patch.
    return z2m_helpers.log_activity(*args, **kwargs)


def _how_long(seconds):
    """A span as a person says it: '40 seconds', '12 minutes', '2 hours and
    5 minutes'."""
    seconds = max(0, int(seconds))
    if seconds < 60:
        return f"{seconds} second{'' if seconds == 1 else 's'}"
    if seconds < 3600:
        minutes = seconds // 60
        return f"{minutes} minute{'' if minutes == 1 else 's'}"
    hours, minutes = seconds // 3600, (seconds % 3600) // 60
    text = f"{hours} hour{'' if hours == 1 else 's'}"
    if minutes:
        text += f" and {minutes} minute{'' if minutes == 1 else 's'}"
    return text


def _subscribe_mid(result):
    """The message id paho gave a subscription it sent, or None."""
    try:
        rc, mid = result
    except (TypeError, ValueError):
        return None
    return mid if rc == 0 else None


class MqttMixin:
    """See the file header above."""

    # ── MQTT internals ────────────────────────────────────────────────────────

    def _effective_broker(self):
        # IndigoSecrets first, PluginConfig fallback, "" if neither set.
        return z2m_secrets.MQTT_BROKER or self.pluginPrefs.get("mqtt_broker", "").strip()

    def _effective_port(self):
        # IndigoSecrets first, but only when it genuinely holds a port — a
        # missing or blank MQTT_PORT falls through to the Configure window's
        # Broker Port, and 1883 only when neither gives a usable number.
        secret = z2m_secrets.MQTT_PORT
        if secret is not None and str(secret).strip():
            # IndigoSecrets may hold the port as a string ("1883") — paho.connect
            # needs an int, so coerce it here too rather than trusting the type.
            try:
                port = int(str(secret).strip())
            except (TypeError, ValueError):
                port = 0
            if 1 <= port <= 65535:
                return port
            # Never the value itself: a line pasted into the wrong place
            # could hold a password (P6 audit N7). Only its kind and length.
            kind = {"str": "text", "int": "a number", "float": "a number"}.get(
                type(secret).__name__, f"a {type(secret).__name__}")
            log(f"MQTT_PORT in IndigoSecrets.py is not a port from 1 to 65535 "
                f"(it is {kind}, {len(str(secret))} characters long, not shown "
                f"here), so the Broker Port in Configure is used instead",
                level="WARNING")
        raw = self.pluginPrefs.get("mqtt_port", "1883") or 1883
        try:
            return int(raw)
        except (TypeError, ValueError):
            log(f"Invalid Broker Port in plugin config ({raw!r}) — using 1883",
                level="WARNING")
            return 1883

    def _topic_prefix(self):
        return self.pluginPrefs.get("mqtt_topic_prefix", "zigbee2mqtt").strip()

    def _garage_prefix(self):
        """Return the optional second zigbee2mqtt topic prefix, or None if
        not configured. The pref key still says garage, where the first user's
        second network was; renaming it would lose every stored value.
        Anything that wants every network asks _bridge_list() or
        _bridge_prefixes() (z2m_bridge_list.py), never this and
        _topic_prefix() as a pair (v2.25.0)."""
        p = self.pluginPrefs.get("mqtt_garage_topic_prefix", "").strip()
        return p if p else None

    def _device_prefix(self, dev):
        """Return the MQTT topic prefix for a device (stored per-device, falls back to primary)."""
        return dev.pluginProps.get("mqtt_prefix", self._topic_prefix())

    def _start_mqtt(self):
        with self.mqtt_lock:
            self._start_mqtt_locked()

    def _start_mqtt_locked(self):
        """Body of _start_mqtt — the caller MUST already hold self.mqtt_lock."""
        if mqtt is None:
            log("paho-mqtt not available — cannot connect. Check requirements.txt installation.", level="ERROR")
            return

        # Defensive: a mispaired call while a client is already live would
        # orphan its running network thread (every message then delivered
        # twice). Tear the old one down first (v1.9.23).
        if self.mqtt_client is not None:
            log("MQTT start requested while a client is already running — "
                "stopping the old client first", level="WARNING")
            self._stop_mqtt_locked()

        broker   = self._effective_broker()
        port     = self._effective_port()
        username = z2m_secrets.MQTT_USERNAME or self.pluginPrefs.get("mqtt_username", "").strip()
        password = z2m_secrets.MQTT_PASSWORD or self.pluginPrefs.get("mqtt_password", "")

        if not broker:
            # First-run awaiting configuration is EXPECTED — not red (INFO per
            # the estate convention; v1.9.23).
            log("MQTT broker not configured yet. Set MQTT_BROKER in IndigoSecrets.py OR "
                "fill Broker Host in Plugins -> Zigbee2MQTT Bridge -> Configure.")
            return

        # Snapshot the topic prefixes as plain strings for the paho-thread
        # callbacks — _on_mqtt_connect must not read self.pluginPrefs (an
        # indigo.Dict) off the Indigo main thread (v1.9.23).
        self._subscribed_prefixes = tuple(self._bridge_prefixes())

        try:
            # paho 2.x (v2.0.0): callback_api_version is a REQUIRED first
            # positional — without it 2.x raises ValueError and the bridge
            # never connects. VERSION2 callbacks carry ReasonCode objects.
            client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2,
                                 client_id=f"indigo_z2mbridge_{int(time.time())}")
            if username:
                client.username_pw_set(username, password)
            client.on_connect      = self._on_mqtt_connect
            client.on_disconnect   = self._on_mqtt_disconnect
            client.on_message      = self._on_mqtt_message
            # The broker's answer to each subscription (finding 52).
            client.on_subscribe    = self._on_mqtt_subscribe
            self._sub_mids         = {}
            # v1.10.0: an unreachable broker used to be completely silent —
            # paho retries connect_async forever without ever reporting.
            client.on_connect_fail = self._on_mqtt_connect_fail
            client.reconnect_delay_set(min_delay=5, max_delay=RECONNECT_DELAY)
            client.connect_async(broker, port, keepalive=60)
            client.loop_start()
            self.mqtt_client = client
            # One of ~6 connect-sequence lines per restart. A connect that
            # FAILS is reported separately and still reaches the Event Log.
            log_activity(self, f"MQTT connecting to {broker}:{port}")
        except Exception as e:
            log(f"MQTT connect error: {e}", level="ERROR")

    def _stop_mqtt(self):
        with self.mqtt_lock:
            self._stop_mqtt_locked()

    def _stop_mqtt_locked(self):
        """Body of _stop_mqtt — the caller MUST already hold self.mqtt_lock."""
        if self.mqtt_client:
            try:
                self.mqtt_client.loop_stop()
                self.mqtt_client.disconnect()
            except Exception:
                pass
            self.mqtt_client    = None
            self.mqtt_connected = False

    def _rebuild_mqtt(self):
        """Atomically tear down and rebuild the MQTT client under a SINGLE lock
        acquisition, so no other thread can slip a _start_mqtt between the stop and
        the start. Two threads run this sequence — the liveness watchdog (on
        runConcurrentThread) and closedPrefsConfigUi (Indigo's config thread) — and
        if they interleave a bare _stop_mqtt() + _start_mqtt() pair, both _start
        calls run, the second self.mqtt_client store orphans the first client's
        still-running network thread, and every message is then delivered twice.
        Both callers MUST use this, never a separate stop-then-start."""
        with self.mqtt_lock:
            self._stop_mqtt_locked()
            self.last_rx_ts = time.time()   # give the rebuild a full fresh window
            self._start_mqtt_locked()

    def _mqtt_liveness_check(self):
        """Self-heal backstop: paho's loop_start auto-reconnect can wedge on a
        half-open socket after a network blip without firing on_disconnect (this is
        what left a lamp dead on 29-05-2026 — "sent" logged into a dead socket,
        zero inbound, mqtt_connected still True). If no MQTT message has arrived for
        MQTT_SILENCE_LIMIT seconds, tear the client down and rebuild it from scratch,
        regardless of what mqtt_connected reports."""
        now = time.time()
        if now - self._last_mqtt_check < MQTT_WATCHDOG_EVERY:
            return
        self._last_mqtt_check = now
        if self.mqtt_client is None:
            return  # not started, or deliberately stopped
        silent = now - self.last_rx_ts
        limit  = self._silence_limit()
        if silent <= limit:
            self._probe_sent_ts = 0.0   # traffic flowing — clear any stale probe
            return

        # v1.9.22: silence alone can't distinguish a wedged socket from a
        # legitimately QUIET network (keepalive PINGRESPs don't fire on_message
        # — a sparse install with a few battery sensors would rebuild every
        # cycle forever). Two-stage check: first PROBE, then rebuild only if
        # nothing has arrived by the NEXT watchdog tick.
        #
        # The probe is published under prefix/#, which we subscribe to, so the
        # broker hands it straight back: that echo alone proves the socket,
        # which is what this check is for. zigbee2mqtt answering on
        # bridge/response/health_check is a second message on top. Until
        # 2.11.0 the probe was bridge/request/devices, which zigbee2mqtt does
        # not support and silently ignores — it only ever worked through the
        # echo.
        #
        # Each outage is said once, however many rebuilds it takes, and once
        # more when a message arrives again (_check_mqtt_outage_over). The
        # rebuilds themselves go on as before, as activity (findings 49, 142).
        if self._probe_sent_ts and self.last_rx_ts < self._probe_sent_ts:
            self._probe_sent_ts = 0.0
            if self._open_mqtt_outage(now):
                log(f"MQTT silent for over {_how_long(limit)} and the liveness "
                    f"probe unanswered, so the connection looks stuck. The plugin "
                    f"is starting it again, keeps trying quietly, and will say "
                    f"when messages arrive again.", level="WARNING")
            else:
                log_activity(self, f"MQTT still silent after {silent:.0f}s: "
                                   f"starting the connection again")
            self._rebuild_mqtt()
            return
        if not self.mqtt_connected:
            # No point probing: paho is still trying to connect. Starting the
            # client afresh is kept as a backstop, but it is not news.
            self._restart_unconnected(now, silent, limit)
            return
        prefix = self._topic_prefix()
        if self._publish(f"{prefix}/bridge/request/health_check", {}):
            self._probe_sent_ts = now
            if self.debug:
                log(f"MQTT silent for {silent:.0f}s - sent liveness probe "
                    f"(bridge/request/health_check), will rebuild if unanswered")
        else:
            # The connection went in the moment since the check above, or the
            # client refused the probe: the same as not connected.
            self._restart_unconnected(now, silent, limit)

    def _restart_unconnected(self, now, silent, limit):
        """The watchdog found the client silent and not connected: start it
        afresh, saying so once per outage (findings 49, 142)."""
        self._probe_sent_ts = 0.0
        if self._open_mqtt_outage(now):
            log(f"MQTT silent for over {_how_long(limit)} and the plugin is not "
                f"connected to the broker, so it is starting the connection again. "
                f"It keeps trying quietly and will say when messages arrive "
                f"again.", level="WARNING")
        else:
            log_activity(self, f"MQTT still not connected after {silent:.0f}s: "
                               f"starting the connection again")
        self._rebuild_mqtt()

    def _open_mqtt_outage(self, now=None, seen=None):
        """Note that the broker connection is not working, unless that is
        already noted. True when this outage is new, so the caller says it;
        every later sign of the same outage is activity (findings 8, 49, 142).

        `seen` is how many messages had arrived when the sign was given, from
        the paho thread; a message counted after it ends the outage."""
        if self._mqtt_outage_since is not None:
            return False
        self._mqtt_outage_since = time.time() if now is None else now
        self._mqtt_outage_mark  = self._msg_count if seen is None else seen
        return True

    def _check_mqtt_outage_over(self, now=None):
        """Say once that the connection works again. That takes a message
        received since the outage began, not a connect alone: a broker can let
        the plugin in and still deliver nothing."""
        since = self._mqtt_outage_since
        if since is None or not self._connection_up():
            return
        if self._msg_count <= self._mqtt_outage_mark:
            return
        now = time.time() if now is None else now
        self._mqtt_outage_since = None
        log(f"The connection to the MQTT broker is working again, after "
            f"{_how_long(now - since)}.")

    def _replay_retained(self):
        """Ask the broker to send every retained message under our prefixes again.

        zigbee2mqtt has no request that returns the device list. It publishes
        bridge/devices RETAINED and answers nothing on bridge/request/devices:
        its 2.13.0 request table has no such key and ignores unknown ones. The
        plugin sent that request on connect and from the Refresh menu until
        2.11.0 and never had a reply.

        Subscribing again to a filter we already hold replaces the
        subscription, and MQTT then resends its retained messages. Measured on
        this broker 02-10-2026: an identical re-subscribe to the garage prefix
        delivered bridge/devices a second time, retain flag set. The cost is
        the same replay every reconnect already causes.

        Returns the prefixes replayed; empty when not connected.
        """
        with self.mqtt_lock:
            client = self.mqtt_client
            if client is None or not self.mqtt_connected:
                return []
            done = []
            for prefix in self._subscribed_prefixes or ():
                try:
                    rc = client.subscribe(f"{prefix}/#", qos=1)[0]
                except Exception as e:
                    log(f"Could not re-subscribe to {prefix}/#: {e}",
                        level="WARNING")
                    continue
                if rc == 0:
                    done.append(prefix)
            return done

    def _await_device_list(self, prefixes):
        """Note that a device list should now arrive for each prefix. Not for
        one whose subscription the broker refused: that has been said, and
        nothing can arrive there (finding 52)."""
        now = time.time()
        for prefix in prefixes:
            if prefix in self._sub_refused:
                continue
            self._device_list_wait[prefix] = now

    def _check_device_list_wait(self):
        """Say so, once, when an expected device list never came."""
        if not self._device_list_wait:
            return
        now = time.time()
        for prefix, asked in list(self._device_list_wait.items()):
            if now - asked < DEVICE_LIST_WAIT:
                continue
            self._device_list_wait.pop(prefix, None)
            if self._mqtt_outage_since is not None:
                # Nothing at all is arriving, and the outage has been said.
                # The missing list is part of it, not zigbee2mqtt's doing.
                continue
            log(f"No device list has arrived from zigbee2mqtt on '{self._bridge_label(prefix)}'. "
                f"zigbee2mqtt publishes it when it starts and leaves it on the "
                f"broker; if the broker has restarted since, restarting "
                f"zigbee2mqtt makes it publish the list again.",
                level="WARNING")

    def _silence_limit(self):
        """Watchdog silence limit in seconds — configurable for sparse/quiet
        installs (pref mqtt_silence_limit), guarded coercion, floor of 60s."""
        try:
            return max(60, int(self.pluginPrefs.get("mqtt_silence_limit",
                                                    MQTT_SILENCE_LIMIT)))
        except (TypeError, ValueError):
            return MQTT_SILENCE_LIMIT

    def _publish(self, topic, payload):
        """Publish a JSON payload to an MQTT topic.

        Returns True only when the message was accepted by a live client with a
        success rc — False when not connected, on a non-zero publish rc, or on
        exception. Callers that report 'sent ...' to the user MUST check this
        (v1.9.22): before, a command dropped on a disconnected/wedged client
        still logged as sent.

        Every publish passes through here, so Debug Devices (v2.21.0) notes
        each command sent to a device being debugged, and whether it went."""
        ok = self._publish_now(topic, payload)
        if getattr(self, "_debug_devices", None):
            try:
                self._debug_note_sent(topic, payload, ok)
            except Exception as e:
                log(f"Debug Devices could not note a command to {topic}: {e}",
                    level="ERROR")
        return ok

    def _publish_now(self, topic, payload):
        """The publish itself: see _publish."""
        result = getattr(self, "_publish_result", None)
        with self.mqtt_lock:
            if not self.mqtt_connected or not self.mqtt_client:
                log(f"MQTT not connected — cannot publish to {topic}", level="WARNING")
                return False
            try:
                info = self.mqtt_client.publish(topic, json.dumps(payload), qos=1)
                rc = getattr(info, "rc", 0)
                if result is not None:
                    result.rc = rc
                if rc == MQTT_ERR_NO_CONN:
                    # Kept in paho's queue, not refused (finding 50).
                    log(f"MQTT publish to {topic} not sent yet - the link to the "
                        f"broker has just dropped, and it may still go when the "
                        f"link returns", level="WARNING")
                    return False
                if rc != 0:
                    log(f"MQTT publish rc={rc} on {topic} — message not queued",
                        level="WARNING")
                    return False
                if self.debug:
                    log(f"MQTT publish -> {topic}: {payload}")
                return True
            except Exception as e:
                log(f"MQTT publish error on {topic}: {e}", level="ERROR")
                return False

    def _publish_cmd(self, topic, payload, dev, verb):
        """Publish a device command and log honestly: 'sent ...' only when the
        publish was actually handed to a live client, an ERROR naming the
        device otherwise (the _publish WARNING alone doesn't say WHICH device's
        command was lost).

        The success half is ACTIVITY, so it goes to the plugin's own log file
        and not the Event Log. It was the single biggest source of noise on the
        estate's shared log -- 'sent "X" set brightness to N%', 'set color temp
        to NK', 'on', 'off' came to 82 lines a day between them over the five
        days to 05-09-2026.

        Indigo does NOT log a state change of its own for these devices --
        verified against the live Event Log on 06-09-2026 -- so this echo is the
        only record that the command went out. That is why it is moved rather
        than dropped: it lands in the plugin's own log, which is where a person
        debugging a light that did not respond will look, and the "Log Routine
        Activity to the Event Log" pref puts it back on the shared log for
        anyone who wants it there.

        The failure half stays an ERROR in the Event Log: a command that never
        reached the network is exactly what someone needs to be told. When paho
        kept it to send after a reconnect, the ERROR says it may still go (50).

        A command to a device, or through a bridge, that zigbee2mqtt reports
        offline is still passed on, since zigbee2mqtt may yet reach it, but the
        Event Log says once per device per outage that it may not arrive, and
        each 'sent' line says why (deep review 07-12-2026, findings 54, 135)."""
        if dev is not None and dev.id in getattr(self, "_groups_gone", {}):
            # Its name may be a device's now, which this would switch
            # (finding 27).
            log(f"{dev.name}: zigbee2mqtt no longer has this group, so {verb} "
                f"was not sent.", level="WARNING")
            return False
        result = getattr(self, "_publish_result", None)
        if result is not None:
            result.rc = None   # a refusal left from an earlier publish is not this one's
        if self._publish(topic, payload):
            # A command that went cancels the safety stop of a move on the
            # same light (v2.22.0, hold to dim), and is remembered for a
            # minute and a half in case zigbee2mqtt says the device did not
            # take it (v2.23.0).
            self._note_command_sent(topic, payload, dev)
            outage = self._command_may_not_arrive(topic, dev)
            if outage is None:
                log_activity(self, f'sent "{dev.name}" {verb}')
                return True
            key, reason, until = outage
            log_activity(self, f'sent "{dev.name}" {verb} - but {reason}')
            with self.maps_lock:
                first = key not in self._offline_cmd_warned
                self._offline_cmd_warned.add(key)
            if first:
                log(f"{dev.name}: {reason}, so commands to it may not arrive "
                    f"until {until} (this one: {verb})", level="WARNING")
            return True
        if getattr(result, "rc", None) == MQTT_ERR_NO_CONN:
            log(f"{dev.name}: {verb} not sent yet - the link to the MQTT broker has "
                f"just dropped. It may still go when the link returns.", level="ERROR")
        else:
            log(f'FAILED to send "{dev.name}" {verb} — command not delivered',
                level="ERROR")
        return False

    def _command_route(self, topic, dev):
        """(prefix, friendly_name) a /set topic goes to, or (None, None).

        The longest known prefix wins, so a command for 'zigbee2mqtt/garage'
        is never read as one for 'zigbee2mqtt'. A channel's command carries its
        switch's name, so the route names the radio either way."""
        prefixes = set(self._configured_prefixes()) | set(self._bridge_state_cache)
        prefixes |= set(self._seen_prefixes)
        prefixes.add(self._device_prefix(dev))
        for prefix in sorted((p for p in prefixes if p), key=len, reverse=True):
            head = prefix + "/"
            if topic.startswith(head) and topic.endswith("/set") \
                    and len(topic) > len(head) + len("/set"):
                return prefix, topic[len(head):-len("/set")]
        return None, None

    def _command_may_not_arrive(self, topic, dev):
        """Why a command just handed to the broker may not reach its device:
        (outage key, reason, until), or None when nothing says so.

        The key is cleared when the outage ends (_apply_availability for a
        device, _note_bridge_state for a bridge), so the warning is given once
        per device per outage. A bridge whose state is not known says nothing:
        no information is not an outage."""
        prefix, fname = self._command_route(topic, dev)
        if prefix is None:
            return None
        state = self._bridge_state_cache.get(prefix)
        if state not in (None, "online"):
            key = ("bridge", prefix, dev.id)
            if state == NOT_ANSWERING:
                return (key, f"zigbee2mqtt on '{self._bridge_label(prefix)}' is not answering",
                        "it answers again")
            words = "offline" if state == "offline" else f"'{state}'"
            return (key, f"zigbee2mqtt on '{self._bridge_label(prefix)}' reports itself {words}",
                    "it is back")
        with self.maps_lock:
            radio = self.friendly_name_map.get((prefix, fname))
            marked = radio is not None and radio in self._offline_marked
        if not marked and (getattr(dev, "errorState", "") or "") != OFFLINE_ERROR:
            return None
        return (("device", dev.id if radio is None else radio),
                "zigbee2mqtt reports the device offline", "it is back online")

    def _request_state(self, friendly_name, device_type_id="z2mSensor", prefix=None,
                       dev_props=None):
        """Ask zigbee2mqtt to publish the current state for a device: the
        automatic refresh, after deviceStartComm and after a reconnect.

        When dev_props is supplied, the z2mLight /get payload only asks for the
        colour fields the bulb actually supports — requesting color/color_temp
        from a plain dimmable bulb makes z2m log an error per request (v1.9.23).

        Quietly a no-op while disconnected (v2.0.0): these are best-effort
        refreshes — retained payloads reseed every device on reconnect, and a
        broker outage at startup used to spray one WARNING per device from the
        settle-delay timers.

        Returns True when the /get was handed to the broker, False when it was
        not (not connected, or refused), and None when there was nothing to
        ask (deep review 07-12-2026, finding 78)."""
        if not self.mqtt_connected:
            if self.debug:
                log(f"skipping state request for '{friendly_name}' — MQTT not connected")
            return False
        if prefix is None:
            prefix = self._topic_prefix()
        payload = self._get_payload(device_type_id, dev_props)
        if not payload:
            return None
        return bool(self._publish(f"{prefix}/{friendly_name}/get", payload))

    def _get_payload(self, device_type_id, dev_props=None):
        """What the automatic refresh asks for (see _request_state), or None.

        A radiator valve is asked for its own setpoint key (finding 77). A
        sensor, repeater or button is asked for "state" only when its expose
        shows one zigbee2mqtt can read, so a plugin start reads nothing new
        from a sensor and no longer asks one for a 'state' it does not have
        (finding 74); while the device list has not arrived, nothing is
        known to be readable, so it is not asked at all (finding 80).

        A switch, a blind and a lock follow the rule the user's own status
        request does (P2 audit, N4): a switch is asked for its own key
        (state_<channel> on a multi-channel switch with no plain state), a
        lock for the key its expose names, a blind for its state or, where
        that cannot be read, its position. One whose expose shows nothing
        zigbee2mqtt can read under that key is not asked. Before the device
        list arrives they are asked for "state", as they always were.
        """
        if device_type_id == "z2mThermostat":
            sp_key = (dev_props or {}).get("setpoint_key") or "current_heating_setpoint"
            payload = {"local_temperature": "", sp_key: "", "system_mode": ""}
            # v2.25.0: a thermostat with cooling, presets or fan modes is
            # also asked for those its definition says can be read.
            for key in self._thermostat_get_extras(dev_props):
                payload.setdefault(key, "")
            return payload
        if device_type_id == "z2mLight" and dev_props is not None:
            payload = {"state": "", "brightness": ""}
            if dev_props.get("has_color_temp"):
                payload["color_temp"] = ""
            if dev_props.get("has_color"):
                payload["color"] = ""
            if dev_props.get("has_color_temp") or dev_props.get("has_color"):
                payload["color_mode"] = ""
            # A multi-gang dimmer with no plain light is asked for its first
            # channel's keys (2.26.0), as a two-gang switch is.
            suffix = self._light_suffix_for(dev_props)
            if suffix:
                payload = {f"{key}{suffix}": value for key, value in payload.items()}
            return payload
        if device_type_id == "z2mLight":
            return {"state": "", "brightness": "", "color_temp": "", "color": "",
                    "color_mode": ""}
        readable = self._readable_keys(dev_props or {})
        if device_type_id in ("z2mRelay", "z2mCover", "z2mLock"):
            if device_type_id == "z2mRelay":
                wanted = (self._relay_state_key_for(dev_props),)
            elif device_type_id == "z2mLock":
                wanted = (self._lock_words_for(dev_props)[0],)
            else:
                wanted = ("state", "position")
            if readable is None:
                return {wanted[0]: ""}
            for key in wanted:
                if key in readable:
                    return {key: ""}
            return None
        if readable is None or "state" not in readable:
            return None
        return {"state": ""}

    def _readable_keys(self, dev_props):
        """The payload keys zigbee2mqtt can read from this device now: every
        feature of its expose whose access includes 4 (get), settings left out.
        None while the device list has not arrived, so the caller can fall back
        to what it asked before. A composite with a property of its own (a
        light's colour) is one key, as zigbee2mqtt names it."""
        ieee = (dev_props.get("ieee_address") or "").strip()
        entry = self.bridge_devices.get(ieee) if ieee else None
        if not entry:
            return None
        exposes = ((entry.get("definition") or {}).get("exposes")) or []
        keys = []

        def walk(items):
            for feature in items or []:
                if not isinstance(feature, dict):
                    continue
                prop = feature.get("property")
                if feature.get("features") and not prop:
                    walk(feature["features"])
                    continue
                access = feature.get("access") or 0
                if (isinstance(prop, str) and prop and isinstance(access, int)
                        and access & 4 and feature.get("category") != "config"
                        and prop not in keys):
                    keys.append(prop)

        walk(exposes)
        return keys

    # ── paho callbacks (run on paho thread — queue only, no Indigo calls) ─────

    def _on_mqtt_connect(self, client, userdata, flags, reason_code, properties=None):
        # paho 2.x VERSION2 signature (v2.0.0): reason_code is a ReasonCode
        # object (is_failure/str), properties is None on MQTT 3.1.1, flags is a
        # ConnectFlags dataclass (unused here).
        if not reason_code.is_failure:
            self.mqtt_connected = True
            self.last_rx_ts     = time.time()   # fresh connection — reset the liveness clock
            # The messages counted from here on are this connection's (110).
            self._msg_count_at_connect = self._msg_count
            # A successful connect re-arms the once-per-outage failure reporting.
            self._connect_fail_reported = False
            self._last_connect_fail_msg = None
            # Prefixes were snapshotted as plain strings at client-build time —
            # no self.pluginPrefs (indigo.Dict) reads on the paho thread.
            subscribed = []
            for prefix in getattr(self, "_subscribed_prefixes", ()) or ("zigbee2mqtt",):
                mid = _subscribe_mid(client.subscribe(f"{prefix}/#", qos=1))
                if mid is not None:
                    # The broker's answer comes to _on_mqtt_subscribe, on
                    # this same thread, once this callback has returned.
                    self._sub_mids[mid] = prefix
                subscribed.append(f"{prefix}/#")
            # No log() here — this runs on the paho thread ("queue only, no
            # Indigo calls"); the __connected__ handler logs it on the main thread.
            self.msg_queue.put(("__connected__", {"subscribed": subscribed}))
        else:
            # str(ReasonCode) is already human-readable ("Not authorized",
            # "Bad user name or password", ...). Under VERSION2 even a 3.1.1
            # broker's CONNACK errors arrive as MQTT-v5 reason codes, so the
            # old 1-5 int label table could never match again — deleted (v2.0.0).
            msg = f"MQTT connect failed: {reason_code}"
            # paho retries forever — a wrong password used to produce this
            # ERROR on EVERY reconnect attempt. Report each distinct reason
            # once per outage (v1.10.0); a successful connect re-arms.
            if msg != self._last_connect_fail_msg:
                self._last_connect_fail_msg = msg
                self.msg_queue.put(("__error__", {
                    "msg": f"{msg}. The plugin keeps trying quietly, and will "
                           f"say when messages arrive again.",
                    "seen": self._msg_count}))

    def _on_mqtt_connect_fail(self, client, userdata):
        """paho callback (paho thread): the async connect attempt failed at the
        network level (broker unreachable/refused). Without this, an
        unreachable broker is completely silent (v1.10.0). Reported once per
        outage — paho retries forever."""
        if not self._connect_fail_reported:
            self._connect_fail_reported = True
            self.msg_queue.put(("__error__", {
                "msg": "MQTT broker unreachable: check the host and port, and that "
                       "the broker is running. The plugin keeps trying quietly, "
                       "and will say when messages arrive again.",
                "seen": self._msg_count}))

    def _on_mqtt_disconnect(self, client, userdata, disconnect_flags,
                            reason_code, properties=None):
        # paho 2.x VERSION2 signature (v2.0.0). Normalise at the boundary so
        # the main-thread __disconnected__ route keeps its int semantics
        # (0 = clean); carry the readable reason for the log line.
        #
        # Only the end of a connection that was up is news. paho also calls
        # this after every refused login and every socket that closes before
        # the broker answers, once per retry, and the refusal itself is
        # reported once by _on_mqtt_connect (finding 8).
        was_up = self.mqtt_connected
        self.mqtt_connected = False
        if not was_up:
            return
        try:
            rc_val = int(reason_code.value)
        except (AttributeError, TypeError, ValueError):
            rc_val = 0 if reason_code in (0, None) else 1
        self.msg_queue.put(("__disconnected__",
                            {"rc": rc_val, "reason": str(reason_code),
                             "seen": self._msg_count}))

    def _on_mqtt_subscribe(self, client, userdata, mid, reason_code_list,
                           properties=None):
        """paho callback (paho thread): the broker's answer to a subscription
        made at connect. A refusal is the broker's access list at work, and
        nothing under that prefix can then arrive. Reported once per prefix
        until a later subscription to it is granted (finding 52)."""
        prefix = self._sub_mids.pop(mid, None)
        if prefix is None:
            return   # not one of ours, or a re-subscribe from _replay_retained
        refused = [rc for rc in (reason_code_list or [])
                   if getattr(rc, "is_failure", False)]
        if not refused:
            self._sub_refused.discard(prefix)
            return
        if prefix in self._sub_refused:
            return
        self._sub_refused.add(prefix)
        self.msg_queue.put(("__subscribe_refused__",
                            {"prefix": prefix, "reason": str(refused[0])}))

    def _on_mqtt_message(self, client, userdata, msg):
        self.last_rx_ts = time.time()   # liveness: any inbound message proves the link is alive
        # What the banner and the connection test call the last message (110):
        # only a message received, never a connect or a rebuild.
        self.last_msg_ts = self.last_rx_ts
        self._msg_count += 1
        try:
            raw = msg.payload.decode("utf-8")
        except UnicodeDecodeError:
            return  # binary payload
        try:
            payload = json.loads(raw)
        except json.JSONDecodeError:
            # Older Z2M publishes bare strings like `online` on bridge/state.
            # Pass the raw decoded string through so handlers can deal with it.
            payload = raw
        self.msg_queue.put((msg.topic, payload, bool(getattr(msg, "retain", False))))
