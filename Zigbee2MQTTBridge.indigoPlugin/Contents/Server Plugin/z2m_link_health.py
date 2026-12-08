#! /usr/bin/env python
# -*- coding: utf-8 -*-
# Filename:    z2m_link_health.py
# Description: Say so when the plugin can no longer hear zigbee2mqtt, instead of
#              letting every device go on showing its last state as if live.
#
#              Ways the link can be down, per bridge prefix:
#                * the MQTT broker connection is lost (affects every prefix);
#                * the connection has wedged: the broker does not even hand our
#                  own health-check request back (affects every prefix);
#                * zigbee2mqtt itself reports bridge/state "offline";
#                * zigbee2mqtt does not answer a health check ("not answering"):
#                  its last will covers bridge/state only, so after a broker
#                  restart a dead instance still has a retained "online";
#                * the prefix is no longer in the plugin's settings, so nothing
#                  under it is heard any more.
#
#              Live evidence (deep review 07-12-2026). A retained message is the
#              broker replaying history, not proof that its publisher is alive.
#              Only a non-retained message that zigbee2mqtt itself sent on that
#              prefix counts, and only when it is newer than the mark it would
#              lift. Echoes of requests and commands (bridge/request/..., .../set,
#              .../get) never count. One bridge's traffic is no evidence for the
#              other. Every live message bumps one counter, so "newer than" is a
#              plain comparison and needs no clock.
#
#              What it does:
#                * The coordinator's `mqttConnected` state follows the broker
#                  connection at once (false while wedged, or for a prefix no
#                  longer in the settings).
#                * Once a prefix has been down for LINK_DOWN_GRACE seconds,
#                  every device routed through it is put in the Indigo error
#                  state LINK_ERROR ("bridge down"), and its split-out devices
#                  with it. The check judges the current state on every pass,
#                  so a mark lifted by anything else comes back.
#                * The marks are lifted, one Event Log line per bridge, only
#                  when that bridge has been heard live since the outage. A
#                  device zigbee2mqtt has called offline goes back to "offline".
#                * A bridge that has not been heard since the connection came
#                  up is asked for a health check; so is one quiet for the
#                  watchdog's silence limit. No answer in PROBE_ANSWER_WAIT
#                  seconds makes it "not answering", though the first check
#                  after a connect is asked once more before that: after a
#                  broker restart zigbee2mqtt can reconnect later than the
#                  plugin does.
#                * A "bridge down" left by an earlier run is held until the
#                  bridge has been heard, then lifted; one whose bridge is still
#                  down is adopted, never cleared and set again.
#
#              Rules kept from v2.10.0: the plugin never sets an error on a
#              coordinator (its routine writes would clear one), and a device
#              already in the "offline" error keeps that more specific error.
#
#              Threads: the marks are read and changed on the message thread
#              and on Indigo's callback thread (deviceStartComm/StopComm), so
#              every touch of the shared containers holds maps_lock, and no
#              lock is ever held across an Indigo call or a publish.
#
#              A mixin on Plugin; `self` is the Plugin instance throughout.
# Author:      CliveS & Claude Opus 5.5
# Date:        01-11-2026
# Version:     1.0

import z2m_helpers

try:
    import indigo  # noqa: F401  — injected by the plugin host at runtime
except ImportError:
    indigo = None

import time

from z2m_constants import (
    BRIDGE_REFRESH_DELAY, LINK_CHECK_EVERY, LINK_DOWN_GRACE, PROBE_ANSWER_WAIT,
    PROBE_ECHO_WAIT,
)
from z2m_secondary import is_secondary

LINK_ERROR      = "bridge down"     # the Indigo error text this module owns
OFFLINE_ERROR   = "offline"         # owned by _process_availability
NOT_ANSWERING   = "not answering"   # coordinator status: no reply to a health check
PREF_MARK_DOWN  = "markDevicesWhenBridgeDown"


# Late-bound delegate, for the same reason as every other mixin: z2m_helpers
# stays the single owner of logging and the single place a test patches it.
def log(*args, **kwargs):
    return z2m_helpers.log(*args, **kwargs)


def log_activity(*args, **kwargs):
    return z2m_helpers.log_activity(*args, **kwargs)


class LinkHealthMixin:
    """See the file header above."""

    def _init_link_health(self):
        """Called from Plugin.__init__."""
        self._broker_down_since   = None   # type: float | None
        self._bridge_down_since   = {}     # type: dict[str, float]
        self._link_marked         = {}     # type: dict[int, str]   dev id -> prefix
        self._link_down_announced = set()  # type: set[str]
        self._coord_mqtt_shown    = {}     # type: dict[str, bool]
        self._last_link_check     = 0.0
        # Live evidence (deep review 07-12-2026).
        self._heard_seq           = 0      # bumped by every live message and connection
        self._live_seq            = {}     # type: dict[str, int]    prefix -> its latest live message
        self._live_at             = {}     # type: dict[str, float]  prefix -> when that was
        self._conn_seq            = None   # type: int | None        None while not connected
        self._conn_at             = None   # type: float | None
        self._outage_seq          = {}     # type: dict[str, int]    prefix -> when its outage was announced
        self._unconfirmed_online  = set()  # type: set[str]  retained "online", nothing live yet
        self._not_answering       = {}     # type: dict[str, float]  prefix -> silent since
        self._probe_at            = {}     # type: dict[str, float]  prefix -> health check outstanding
        self._last_probe          = {}     # type: dict[str, float]  prefix -> last health check sent
        self._last_probe_sent     = 0.0    # the latest health check of any prefix
        self._prompt_probed       = set()  # type: set[str]  asked once since this connection
        self._prompt_asked_again  = set()  # type: set[str]  ...and asked a second time
        self._unconfigured_since  = {}     # type: dict[str, float]  prefix -> left the settings
        self._leftover_marks      = {}     # type: dict[int, str]    dev id -> prefix, from an earlier run
        self._offline_marked      = {}     # type: dict[int, tuple]  dev id -> (prefix, name, seq)
        self._refresh_due         = {}     # type: dict[str, float]  prefix -> ask its mains devices then
        self._asleep              = False

    # ── evidence ─────────────────────────────────────────────────────────────

    def _connection_up(self):
        return bool(self.mqtt_connected) and self.mqtt_client is not None

    def _note_link_up(self, now=None):
        """__connected__: a new connection. Nothing heard before it counts as
        evidence for anything after it."""
        now = time.time() if now is None else now
        self._heard_seq += 1
        self._conn_seq   = self._heard_seq
        self._conn_at    = now
        self._probe_at.clear()
        self._prompt_probed.clear()
        self._prompt_asked_again.clear()
        self._unconfirmed_online.clear()

    def _note_link_down(self):
        """__disconnected__ (and every link check while disconnected)."""
        self._conn_seq = None
        self._conn_at  = None
        self._probe_at.clear()

    def _note_heard(self, prefix, now=None, resolve=True):
        """A live message that zigbee2mqtt on `prefix` sent itself."""
        now = time.time() if now is None else now
        if self._conn_seq is None and self._connection_up():
            self._note_link_up(now)
        self._heard_seq += 1
        self._live_seq[prefix] = self._heard_seq
        self._live_at[prefix]  = now
        self._probe_at.pop(prefix, None)
        if resolve and (prefix in self._unconfirmed_online or prefix in self._not_answering):
            # It is talking, so it is up: a retained "online" is now backed by
            # something live, and a bridge that did not answer has come back.
            self._unconfirmed_online.discard(prefix)
            self._set_bridge_state(prefix, "online")

    def _heard_since(self, prefix, seq):
        """True when `prefix` has sent a live message on this connection that is
        newer than `seq`."""
        if self._conn_seq is None or not self._connection_up():
            return False
        return self._live_seq.get(prefix, -1) > max(seq, self._conn_seq)

    def _heard_since_connection(self, prefix):
        return self._heard_since(prefix, -1)

    def _link_heard_again(self, prefix):
        """Heard live since its outage was announced (and since the connection)."""
        return self._heard_since(prefix, self._outage_seq.get(prefix, -1))

    def _bridge_looks_alive(self, prefix):
        return (self._heard_since_connection(prefix)
                and prefix not in self._bridge_down_since
                and prefix not in self._not_answering)

    @staticmethod
    def _is_zigbee2mqtt_talking(parts):
        """True when a live message on these topic parts can only have come
        from zigbee2mqtt. parts[0] is the prefix.

        The plugin subscribes to prefix/#, so the broker hands back every
        request and command published under it, ours or a script's: an echo
        proves the broker works, not that zigbee2mqtt does. bridge/state is
        judged by _process_bridge_state itself, because its "offline" is the
        broker delivering zigbee2mqtt's last will.
        """
        if parts[1] == "bridge":
            return len(parts) >= 3 and parts[2] not in ("request", "state")
        if parts[-1] in ("set", "get"):
            return False
        if len(parts) >= 3 and parts[-2] in ("set", "get"):
            return False
        return True

    # ── bridge state inputs ──────────────────────────────────────────────────

    def _note_bridge_state(self, prefix, state, now=None):
        """From _set_bridge_state: start or stop this prefix's down clock."""
        now = time.time() if now is None else now
        if state == "online":
            self._bridge_down_since.pop(prefix, None)
            self._not_answering.pop(prefix, None)
            # A command in this bridge's next outage is warned about again
            # (findings 54 and 135).
            with self.maps_lock:
                for key in list(self._offline_cmd_warned):
                    if key[0] == "bridge" and key[1] == prefix:
                        self._offline_cmd_warned.discard(key)
        elif state != NOT_ANSWERING:
            # zigbee2mqtt has now said it is down. A bridge that already was not
            # answering keeps its clock, so the grace is not started again.
            silent_since = self._not_answering.pop(prefix, None)
            self._bridge_down_since.setdefault(
                prefix, now if silent_since is None else silent_since)

    def _mark_not_answering(self, prefix, now):
        """A health check went unanswered: zigbee2mqtt on `prefix` is not
        there, whatever the broker still holds for it. The grace counts from
        when it was last heard, or from this connection if later."""
        silent_since = max(self._live_at.get(prefix) or 0.0, self._conn_at or 0.0) or now
        self._not_answering.setdefault(prefix, silent_since)
        self._unconfirmed_online.discard(prefix)
        if self._bridge_state_cache.get(prefix) == NOT_ANSWERING:
            return
        self._bridge_state_cache[prefix] = NOT_ANSWERING
        self._update_coordinator(prefix, status=NOT_ANSWERING)
        self._announce_bridge_status(prefix, NOT_ANSWERING)

    def _restart_link_clocks(self):
        """After Mac wake: time spent asleep is not an outage. Without this the
        pre-sleep timestamp would make the grace look long expired and turn
        every device red for the second before the reconnect lands."""
        now = time.time()
        if self._broker_down_since is not None:
            self._broker_down_since = now
        for clocks in (self._bridge_down_since, self._not_answering,
                       self._unconfigured_since):
            for prefix in list(clocks):
                clocks[prefix] = now
        self._probe_at.clear()

    def _mark_devices_enabled(self):
        raw = self.pluginPrefs.get(PREF_MARK_DOWN, True)
        return str(raw).strip().lower() not in ("false", "0", "no", "off", "")

    def _configured_prefixes(self):
        return set(self._bridge_prefixes())

    # ── the periodic check (runConcurrentThread, via _drain_queue) ───────────

    def _check_link_health(self, now=None):
        if self._asleep:
            return   # prepare_to_sleep has run: the Mac sleeping is not an outage
        now = time.time() if now is None else now
        if now - self._last_link_check < LINK_CHECK_EVERY:
            return
        self._last_link_check = now

        connected = self._connection_up()
        if connected:
            self._broker_down_since = None
            if self._conn_seq is None:
                self._note_link_up(now)
        else:
            if self._broker_down_since is None:
                self._broker_down_since = now
            self._note_link_down()
        wedged     = connected and self._connection_wedged(now)
        configured = self._configured_prefixes()
        self._show_mqtt_on_coordinators(connected and not wedged, configured)

        with self.maps_lock:
            routed    = list(self.friendly_name_map.items())
            coords    = list(self.coordinator_map)
            leftovers = dict(self._leftover_marks)
            announced = set(self._link_down_announced)
        routed_prefixes = {p for (p, _f), _d in routed}

        for prefix in list(self._unconfigured_since):
            if prefix in configured:
                self._unconfigured_since.pop(prefix, None)
        prefixes = routed_prefixes | set(coords) | set(leftovers.values()) | configured
        for prefix in prefixes - configured:
            self._unconfigured_since.setdefault(prefix, now)

        if connected and not wedged:
            subscribed = set(self._subscribed_prefixes or ())
            candidates = ((routed_prefixes | set(coords) | set(self._bridge_state_cache)
                           | self._unconfirmed_online) & configured & subscribed)
            self._run_probes(now, candidates, announced | set(leftovers.values()))

        marking = self._mark_devices_enabled()
        for prefix in sorted(prefixes):
            reason = self._link_down_reason(prefix, now, wedged, configured)
            down = bool(reason) or (prefix in announced and not self._link_heard_again(prefix))
            if down and marking:
                dev_ids = [d for (p, _f), d in routed if p == prefix]
                self._mark_link_down(prefix, reason, dev_ids)
            else:
                self._clear_link_down(prefix, force=not marking, still_down=down)
            self._settle_offline_marks(prefix)

        if connected:
            for prefix, due in list(self._refresh_due.items()):
                if now >= due:
                    self._refresh_bridge_devices(prefix)

    def _link_down_reason(self, prefix, now, wedged, configured):
        """Why `prefix` has been unreachable for longer than the grace, or ""."""
        if prefix not in configured:
            since = self._unconfigured_since.get(prefix, now)
            if now - since >= LINK_DOWN_GRACE:
                return ("the plugin no longer listens on this prefix "
                        "(it is not in the plugin's settings)")
            return ""
        if self._broker_down_since is not None \
                and now - self._broker_down_since >= LINK_DOWN_GRACE:
            return "the MQTT broker connection is lost"
        if wedged and now - self.last_rx_ts >= LINK_DOWN_GRACE:
            return "the MQTT connection has gone silent"
        since = self._bridge_down_since.get(prefix)
        if since is not None and now - since >= LINK_DOWN_GRACE:
            return "zigbee2mqtt reports the bridge offline"
        since = self._not_answering.get(prefix)
        if since is not None and now - since >= LINK_DOWN_GRACE:
            return "zigbee2mqtt does not answer"
        return ""

    def _connection_wedged(self, now):
        """True when a health check went out and not even its echo came back.

        The plugin subscribes to prefix/#, so the broker hands every publish
        straight back. Nothing at all arriving since the latest probe, ours or
        the watchdog's, means the socket is dead even though paho still says
        connected. The watchdog rebuilds the client; this only stops the
        devices looking live meanwhile."""
        probe = max(self._probe_sent_ts or 0.0, self._last_probe_sent or 0.0)
        return bool(probe) and self.last_rx_ts < probe and now - probe >= PROBE_ECHO_WAIT

    def _show_mqtt_on_coordinators(self, connected, configured):
        with self.maps_lock:
            prefixes = list(self.coordinator_map)
        for prefix in prefixes:
            shown = bool(connected and prefix in configured)
            if self._coord_mqtt_shown.get(prefix) is shown:
                continue
            self._coord_mqtt_shown[prefix] = shown
            self._update_coordinator(prefix, mqttConnected=shown)

    # ── health checks ────────────────────────────────────────────────────────

    def _run_probes(self, now, candidates, held):
        """Ask zigbee2mqtt for a health check where nothing live says it is up.

        A prompt probe goes to a bridge not heard since the connection came up
        that has a reason to be doubted: only a retained "online" so far, an
        outage still announced, or leftover marks waiting. After that, a bridge
        quiet for the watchdog's silence limit is asked again. The watchdog's
        own probe of the house prefix is left exactly as it was.
        """
        for prefix, sent in list(self._probe_at.items()):
            if now - sent < PROBE_ANSWER_WAIT:
                continue
            if self.last_rx_ts < sent:
                continue   # not even the echo is back: the wedge check owns this
            self._probe_at.pop(prefix, None)
            if self._bridge_state_cache.get(prefix) not in (None, "online", NOT_ANSWERING):
                continue   # zigbee2mqtt has said where it stands meanwhile
            if prefix in self._prompt_probed and prefix not in self._prompt_asked_again \
                    and not self._heard_since_connection(prefix):
                # The first check since the connection came up went unanswered.
                # After a broker restart zigbee2mqtt can take longer than the
                # plugin to reconnect, so ask once more before saying it is not
                # answering (deep review 07-12-2026, P1-N1). The grace still
                # counts from the connection, so a dead bridge's devices are
                # marked no later than before.
                self._prompt_asked_again.add(prefix)
                self._send_probe(prefix, now, prompt=True)
                continue
            self._mark_not_answering(prefix, now)
        for prefix in sorted(candidates):
            if prefix in self._probe_at:
                continue
            if self._bridge_state_cache.get(prefix) not in (None, "online", NOT_ANSWERING) \
                    and prefix not in self._unconfirmed_online:
                continue   # it says it is offline: no question to ask
            prompt = (not self._heard_since_connection(prefix)
                      and prefix not in self._prompt_probed
                      and (prefix in self._unconfirmed_online or prefix in held))
            if not prompt:
                quiet_since = max(self._live_at.get(prefix) or 0.0, self._conn_at or 0.0,
                                  self._last_probe.get(prefix) or 0.0)
                if now - quiet_since < self._silence_limit():
                    continue
            self._send_probe(prefix, now, prompt)

    def _send_probe(self, prefix, now, prompt):
        self._last_probe[prefix] = now
        if prompt:
            self._prompt_probed.add(prefix)
        if self._publish(f"{prefix}/bridge/request/health_check", {}):
            self._probe_at[prefix] = now
            self._last_probe_sent  = now
            if self.debug:
                log(f"Asked zigbee2mqtt on '{self._bridge_label(prefix)}' for a health check "
                    f"({'not heard since connecting' if prompt else 'quiet'})")

    # ── marking and clearing ─────────────────────────────────────────────────

    def _mark_link_down(self, prefix, reason, dev_ids):
        """Put "bridge down" on this prefix's devices. Judged afresh on every
        pass, so a mark lifted by anything else is put back."""
        if not dev_ids:
            # Nothing is routed there, so there is nothing to mark and nothing
            # to say: a coordinator for a prefix no longer in the settings gave
            # "0 device(s) marked" as a WARNING at every start (P1-N8). The
            # coordinator's own status still says where the bridge stands, and
            # the first device routed there while it is down is announced.
            return
        with self.maps_lock:
            first = prefix not in self._link_down_announced
            if first:
                self._link_down_announced.add(prefix)
                self._outage_seq[prefix] = self._heard_seq
        marked, put_back = 0, []
        for dev_id in dev_ids:
            try:
                dev = indigo.devices[dev_id]
            except KeyError:
                continue
            error = getattr(dev, "errorState", "") or ""
            with self.maps_lock:
                ours = self._link_marked.get(dev_id) == prefix
            if error == LINK_ERROR:
                if not ours:
                    # Left by an earlier run, or by a restart mid-outage: the
                    # mark is right, so keep it rather than clear and set it.
                    with self.maps_lock:
                        self._link_marked[dev_id] = prefix
                        self._leftover_marks.pop(dev_id, None)
                marked += 1
                self._follow_parent(dev, LINK_ERROR)
                continue
            if error:
                continue   # zigbee2mqtt's own "offline", or someone else's: it stands
            try:
                dev.setErrorStateOnServer(LINK_ERROR)
            except Exception as e:
                self.exception_handler(e, log_failing_statement=True,
                                       context=f"bridge-down error for '{dev.name}'")
                continue
            with self.maps_lock:
                self._link_marked[dev_id] = prefix
                self._leftover_marks.pop(dev_id, None)
            marked += 1
            self._follow_parent(dev, LINK_ERROR)
            if ours:
                put_back.append(dev.name)
        if first:
            log(f"Cannot hear zigbee2mqtt on '{self._bridge_label(prefix)}' for over "
                f"{LINK_DOWN_GRACE // 60} minutes: {reason}. {marked} device(s) "
                f"marked '{LINK_ERROR}' - their states are the last ones heard, "
                f"not live - until it returns.", level="WARNING")
        elif put_back:
            log_activity(self, f"'{LINK_ERROR}' put back on {', '.join(put_back)}: "
                               f"zigbee2mqtt on '{self._bridge_label(prefix)}' has still not been heard")

    def _clear_link_down(self, prefix, force=False, still_down=False):
        """Lift this prefix's marks. `force` (marking turned off) lifts them
        whether or not the bridge is back."""
        with self.maps_lock:
            mine = [d for d, p in self._link_marked.items() if p == prefix]
            for dev_id in mine:
                self._link_marked.pop(dev_id, None)
            leftovers = [d for d, p in self._leftover_marks.items() if p == prefix]
            announced = prefix in self._link_down_announced
        restored = 0
        for dev_id in mine:
            if self._lift_link_mark(dev_id, prefix):
                restored += 1
        if leftovers and (force or self._bridge_looks_alive(prefix)):
            for dev_id in leftovers:
                with self.maps_lock:
                    self._leftover_marks.pop(dev_id, None)
                self._lift_link_mark(dev_id, prefix, leftover=True)
        if not announced:
            return
        with self.maps_lock:
            self._link_down_announced.discard(prefix)
            self._outage_seq.pop(prefix, None)
        if still_down:
            log(f"Marking devices '{LINK_ERROR}' is turned off, so it was lifted "
                f"from {restored} device(s) on '{self._bridge_label(prefix)}', though zigbee2mqtt there "
                f"has still not been heard")
        else:
            log(f"zigbee2mqtt on '{self._bridge_label(prefix)}' is reachable again - "
                f"'{LINK_ERROR}' lifted from {restored} device(s)")

    def _lift_link_mark(self, dev_id, prefix, leftover=False):
        """Take "bridge down" off one device. A device zigbee2mqtt last called
        offline goes back to "offline", not to healthy."""
        try:
            dev = indigo.devices[dev_id]
        except KeyError:
            return False
        if getattr(dev, "errorState", "") != LINK_ERROR:
            return False   # availability has already given its own verdict
        fname   = dev.pluginProps.get("friendly_name", "")
        verdict = self._availability_cache.get((prefix, fname)) \
            or dev.states.get("availability")
        error   = OFFLINE_ERROR if verdict == OFFLINE_ERROR else None
        try:
            dev.setErrorStateOnServer(error)
        except Exception as e:
            self.exception_handler(e, log_failing_statement=True,
                                   context=f"clearing '{LINK_ERROR}' on '{dev.name}'")
            return False
        if error:
            with self.maps_lock:
                self._offline_marked.setdefault(dev_id, (prefix, fname, self._heard_seq))
        else:
            with self.maps_lock:
                self._error_lifted_at[dev_id] = time.time()   # see _on_before_announce
        self._follow_parent(dev, error)
        if leftover:
            log_activity(self, f"{dev.name}: cleared a '{LINK_ERROR}' left over "
                               f"from before the plugin started")
        return True

    def _settle_offline_marks(self, prefix):
        """An "offline" set this session waits for the bridge to be heard live
        before a retained "online" may lift it. Apply the held "online" now
        that it has been."""
        with self.maps_lock:
            entries = [(d, f, s) for d, (p, f, s) in self._offline_marked.items()
                       if p == prefix]
        for dev_id, fname, seq in entries:
            if self._availability_cache.get((prefix, fname)) != "online":
                continue
            if not self._heard_since(prefix, seq):
                continue
            self._process_availability(fname, {"state": "online"}, prefix=prefix,
                                       replayed=True)
            with self.maps_lock:
                self._offline_marked.pop(dev_id, None)

    def _clear_leftover_link_mark(self, dev):
        """deviceStartComm / _start_group: a "bridge down" this session did not
        set (v2.20.2, held since the deep review of 07-12-2026).

        _link_marked lives in memory, so a mark left by the previous run (a
        plugin or Indigo restart during an outage) is not in it. Clearing it at
        once, as 2.20.2 did, made a device whose bridge was still dead look
        live for three minutes, then marked it again. So:
          * a device restarted mid-outage of this session keeps its mark;
          * a leftover whose bridge is already heard is lifted now;
          * any other is held, and the link check lifts it once the bridge is
            heard, or adopts it if the bridge proves to be down.
        Called BEFORE the cached availability replay, so a device zigbee2mqtt
        has called offline goes straight back to "offline".
        """
        if getattr(dev, "errorState", "") != LINK_ERROR:
            return
        prefix = self._device_prefix(dev)
        with self.maps_lock:
            if dev.id in self._link_marked:
                return
            if prefix in self._link_down_announced:
                self._link_marked[dev.id] = prefix
                self._leftover_marks.pop(dev.id, None)
                return
        if self._mark_devices_enabled() and not self._bridge_looks_alive(prefix):
            with self.maps_lock:
                self._leftover_marks[dev.id] = prefix
            return
        with self.maps_lock:
            self._leftover_marks.pop(dev.id, None)
        self._lift_link_mark(dev.id, prefix, leftover=True)

    def _forget_link_mark(self, dev):
        """deviceStopComm: stop tracking the mark. The error stays on the
        device; deviceStartComm picks it up again."""
        with self.maps_lock:
            self._link_marked.pop(dev.id, None)
            self._leftover_marks.pop(dev.id, None)

    # ── split-out devices (findings 11 and 17) ───────────────────────────────

    def _follow_parent(self, dev, error):
        """Give a parent's split-out devices its "offline" or "bridge down",
        or lift it with the parent. They carry no MQTT routing of their own,
        so nothing else ever reaches them. An error set by anyone else is
        left alone."""
        if is_secondary(dev):
            return
        for secondary in self._secondaries_of(dev):
            current = getattr(secondary, "errorState", "") or ""
            if current not in ("", LINK_ERROR, OFFLINE_ERROR):
                continue
            if current == (error or ""):
                continue
            try:
                secondary.setErrorStateOnServer(error or None)
            except Exception as e:
                self.exception_handler(e, log_failing_statement=True,
                                       context=f"error state for '{secondary.name}'")

    # ── finding 1: refresh after a reconnect ─────────────────────────────────

    # Types that are always mains powered in practice, for devices whose
    # power_source zigbee2mqtt has not reported yet.
    _REFRESH_TYPES_WITHOUT_POWER_SOURCE = ("z2mLight", "z2mRelay", "z2mCover")

    # Types asked when the plugin starts whatever their power source: a lock
    # and a radiator valve run on cells but listen for commands, and a light,
    # switch or blind listens too, whatever zigbee2mqtt calls its supply (a
    # no-neutral switch module reports "Battery", an LED controller "DC
    # Source"). All were asked at start before 2.20.10, and one switched while
    # the plugin was stopped kept its old on/off state until it next reported
    # (P4 audit, N1). After a reconnect they follow the mains rule, as they
    # have since v2.18.0.
    _REFRESH_TYPES_ASKED_AT_START = ("z2mLock", "z2mThermostat",
                                     "z2mLight", "z2mRelay", "z2mCover")

    def _book_state_request(self, dev, fname, prefix, at_start=False):
        """Book the automatic status request for one device, if it can answer
        and there is something to ask. True when one was booked.

        ONE rule for the request made when a device starts and the ones made
        after a reconnect or a bridge's return (deep review 07-12-2026,
        finding 80): the start used to ask every device, so each plugin start
        sent a /get for "state" to every sleeping battery sensor and button,
        which cannot answer, and zigbee2mqtt logged an error for each.

        Battery devices are skipped: they are asleep. Groups are skipped:
        their state follows from their members' answers. A device with
        nothing zigbee2mqtt can read (_get_payload) is skipped. A /get reads;
        nothing is ever set.
        """
        type_id = dev.deviceTypeId
        if type_id in ("z2mGroupLight", "z2mGroupRelay"):
            return False
        props = dict(dev.pluginProps)
        if at_start and type_id in self._REFRESH_TYPES_ASKED_AT_START:
            pass
        elif props.get("power_source"):
            if not self._is_mains_powered(props):
                return False
        elif type_id not in self._REFRESH_TYPES_WITHOUT_POWER_SOURCE:
            return False
        if at_start and self._readable_keys(props) is None:
            # Devices start before the device list arrives, so nothing is
            # known to be readable yet. The request is booked by the rules
            # above and judged when it fires, by when the list has usually
            # arrived (P4 audit, N2). If it still has not, _request_state
            # falls back as before: a switch, blind or lock is asked for its
            # state, anything else is not asked.
            pass
        elif not self._get_payload(type_id, props):
            return False
        self._schedule_state_request(dev.id, fname, type_id, prefix, dev_props=props)
        return True

    def _refresh_after_connect(self, prefixes):
        """Ask every started mains device on these prefixes for its state.

        zigbee2mqtt does not retain device state by default, so after the
        broker link drops nothing tells us what changed meanwhile. Which
        devices are asked is _book_state_request's rule.

        Returns how many requests were booked: a device with nothing to ask
        is not counted (P2 audit, N5).
        """
        wanted = set(prefixes)
        with self.maps_lock:
            routed = [(p, f, d) for (p, f), d in self.friendly_name_map.items()
                      if p in wanted]
        asked = 0
        for prefix, fname, dev_id in routed:
            try:
                dev = indigo.devices[dev_id]
            except KeyError:
                continue
            if self._book_state_request(dev, fname, prefix):
                asked += 1
        return asked

    # ── finding 136: refresh after one zigbee2mqtt comes back ────────────────

    def _book_bridge_refresh(self, prefix, now=None):
        """A bridge has come back online: its mains devices are asked again
        once it has settled, on its first live device list or after
        BRIDGE_REFRESH_DELAY seconds, whichever comes first. Asking is a /get,
        which reads; nothing is ever set."""
        now = time.time() if now is None else now
        self._refresh_due[prefix] = now + BRIDGE_REFRESH_DELAY

    def _refresh_bridge_devices(self, prefix):
        if self._refresh_due.pop(prefix, None) is None:
            return
        # Its group publishes from before may be out of date (finding 26).
        self._forget_group_publishes(prefix)
        asked = self._refresh_after_connect([prefix])
        if asked:
            log_activity(self, f"Asking {asked} mains device(s) on '{self._bridge_label(prefix)}' for "
                               f"their current state after zigbee2mqtt came back")
