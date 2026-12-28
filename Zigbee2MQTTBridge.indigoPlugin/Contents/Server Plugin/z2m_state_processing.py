#! /usr/bin/env python
# -*- coding: utf-8 -*-
# Filename:    z2m_state_processing.py
# Description: Per-device-type payload handlers. One method per Indigo device type, each
#              turning a zigbee2mqtt state payload into Indigo state writes, plus
#              availability and the button reclassification guard.
#
#              A mixin on Plugin, extracted in v2.2.0 when plugin.py had grown
#              past 5,000 lines. `self` is the Plugin instance throughout, so
#              class attributes and the other mixins' methods resolve through
#              the MRO exactly as they did before the split.
# Author:      CliveS & Claude Opus 5; Claude Opus 5.6 (2.27.4)
# Date:        28-12-2026
# Version:     1.0

import z2m_helpers

try:
    import indigo  # noqa: F401  — injected by the plugin host at runtime
except ImportError:
    indigo = None

import time

from z2m_detection import _interview_unfinished
from z2m_helpers import (
    _availability_state, _brightness_255_to_100, _hs_to_rgb, _iter_features,
    _mireds_to_kelvin, _alarm_bool, _on_off_word, _payload_bool, _text_word,
    _xy_to_rgb,
)
from z2m_link_health import LINK_ERROR, OFFLINE_ERROR
from z2m_secondary import ISSUES_URL, LIGHT_KEYS

# Set on a soil sensor once the not-yet-proven line has been said (2.27.0).
SOIL_NOTED_PROP = "soilSensorNoted"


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


def _alarm_flag(raw):
    """True or False from a gas or carbon monoxide alarm reading, else None.

    Only a JSON true/false or a word counts. A number under one of these names
    is a concentration, not an alarm, and must not read as one.
    """
    if isinstance(raw, (bool, str)):
        return _alarm_bool(raw)
    return None


def _type_was_chosen(dev):
    """True when a user gave this device its type with Change Device Type
    (v2.24.0, the prop type_chosen). Such a device keeps the type it was
    given: it is never deleted and made again as a button."""
    value = dev.pluginProps.get("type_chosen", False)
    if isinstance(value, bool):
        return value
    return str(value).strip().lower() in ("true", "1", "yes", "on")


class StateProcessingMixin:
    """See the file header above."""

    def _process_availability(self, friendly_name, payload, prefix=None,
                              replayed=False):
        """Handle availability message — update the 'availability' state.
        Lookup is prefix-qualified (v1.9.22) so a name shared across the two
        bridges resolves to the right device.

        v2.20.1: the verdict is remembered for EVERY name, known or not, and
        replayed by deviceStartComm (_replay_cached_availability). A report
        that arrives before Indigo has started the device — the retained
        replay at startup, or one for a device Discover & Create has not made
        yet — used to be dropped here, so a sensor already dead at restart
        stayed green until zigbee2mqtt's verdict next CHANGED, which for a
        dead sensor is never. `replayed` keeps that replay from firing the
        offline-count trigger, as a retained message would not.

        Deep review 07-12-2026:
          * Only "online" and "offline" are verdicts (findings 56, 61, 99, 128
            and 137). An empty payload is zigbee2mqtt clearing a retained
            topic, for example when a device is removed or renamed; that, null
            or any other word is no information: nothing is marked, fired or
            written. A cleared topic also forgets the kept verdict, so a device
            later started under that name is not handed a dead one's "offline".
          * A retained "online" is history (findings 1, 2 and 43): per-device
            availability stays "online" on the broker after zigbee2mqtt dies,
            since its last will covers bridge/state only. So it never lifts a
            "bridge down", and never lifts an "offline" set this session until
            that bridge has been heard live since (the link check then applies
            it). A live "online" lifts "offline" at once; "bridge down" is the
            link check's, which lifts it for the whole bridge in one line.
          * A value that has not changed is not written again: Indigo counts
            any write as the device being heard.
        """
        if prefix is None:
            prefix = self._topic_prefix()
        key   = (prefix, friendly_name)
        state = _availability_state(payload)
        if state is None:
            if payload in ("", None):
                self._availability_cache.pop(key, None)
            if self.debug:
                log(f"{friendly_name}: availability message with no verdict "
                    f"({payload!r}) ignored")
            return
        hearsay = replayed or self._current_retained
        self._availability_cache[key] = state
        with self.maps_lock:
            dev_id = self.friendly_name_map.get(key)
        if dev_id is None:
            return
        try:
            dev = indigo.devices[dev_id]
        except KeyError:
            return
        try:
            self._apply_availability(dev, prefix, friendly_name, state, hearsay,
                                     replayed)
            if self.debug:
                log(f"{dev.name}: availability = {state}")
        except Exception as e:
            self.exception_handler(e, log_failing_statement=True,
                                   context=f"availability update for '{friendly_name}'")

    def _apply_availability(self, dev, prefix, friendly_name, state, hearsay, replayed):
        """The verdict for one routed device. See _process_availability."""
        is_online = (state == "online")
        error     = getattr(dev, "errorState", "") or ""
        if is_online and hearsay:
            if error == LINK_ERROR:
                return   # the link check lifts it once zigbee2mqtt is heard
            if error == OFFLINE_ERROR:
                with self.maps_lock:
                    entry = self._offline_marked.get(dev.id)
                if entry is not None and not self._heard_since(prefix, entry[2]):
                    return   # kept in the cache; _settle_offline_marks applies it

        if dev.states.get("availability") != state:
            dev.updateStateOnServer("availability", state, uiValue=state.capitalize(),
                                    clearErrorState=False)

        # For z2mRepeater devices mirror availability into onOffState so the
        # device list shows Online/Offline instead of the relay default On/Off.
        if dev.deviceTypeId == "z2mRepeater" and dev.states.get("onOffState") != is_online:
            dev.updateStateOnServer(
                "onOffState", is_online,
                uiValue="Online" if is_online else "Offline",
                clearErrorState=False,
            )

        # Mirror offline into Indigo's own error state (v2.1.0), which turns
        # the device red in the UI and is what DeviceHealthMonitor judges
        # health by.  Until now an offline Zigbee device looked perfectly
        # healthy to every other plugin on the server.
        #
        # This is zigbee2mqtt's own verdict after its configured timeout,
        # not our guess, so it is a real fault and not a quiet battery
        # device.
        #
        # v2.10.0: THIS IS THE ONLY PLACE THE "offline" ERROR IS SET OR
        # CLEARED.  Indigo's state writes clear a device's error by default,
        # and plenty of writes do not come from the device: bridge/health
        # rewrites counters every ten minutes, zigbee2mqtt republishes its
        # cached state on startup, and a retained "offline" replayed on
        # reconnect wrote `availability` (wiping the error) and then skipped
        # the set because the local copy still read "offline".  So every
        # routine write passes clearErrorState=False, and only zigbee2mqtt
        # saying "online" ends the fault.  A parent's split-out devices
        # follow it (findings 11 and 17).
        try:
            if is_online:
                if error == OFFLINE_ERROR:
                    dev.setErrorStateOnServer(None)
                    log(f"{dev.name}: back online")
                    self._follow_parent(dev, None)
                    # Its on/off is from before the outage for a moment yet
                    # (onBefore in recentAnnounces, findings 9, 42 and 97).
                    with self.maps_lock:
                        self._error_lifted_at[dev.id] = time.time()
                with self.maps_lock:
                    self._offline_marked.pop(dev.id, None)
                    # A command in its next outage is warned about again (54).
                    self._offline_cmd_warned.discard(("device", dev.id))
            else:
                if error != OFFLINE_ERROR:
                    with self.maps_lock:
                        self._link_marked.pop(dev.id, None)
                        self._leftover_marks.pop(dev.id, None)
                    dev.setErrorStateOnServer(OFFLINE_ERROR)
                    log(f"{dev.name}: zigbee2mqtt reports this device offline",
                        level="WARNING")
                    self._follow_parent(dev, OFFLINE_ERROR)
                with self.maps_lock:
                    self._offline_marked.setdefault(
                        dev.id, (prefix, friendly_name, self._heard_seq))
        except Exception as e:
            self.exception_handler(e, log_failing_statement=True,
                                   context=f"error state for '{dev.name}'")

        self._note_availability(dev, prefix, is_online, replayed=replayed)

    def _replay_cached_availability(self, dev, prefix, fname):
        """deviceStartComm: apply the last availability heard for this device,
        if it came before the device was routed (v2.20.1). Reads the cache at
        call time, so a report that lands meanwhile is never overwritten by an
        older one."""
        state = self._availability_cache.get((prefix, fname))
        if state is None:
            return
        self._process_availability(fname, {"state": state}, prefix=prefix,
                                   replayed=True)

    def _process_device_state(self, friendly_name, payload, prefix=None):
        """Dispatch a device state payload to the type-specific handler.
        Lookup is prefix-qualified (v1.9.22) so a name shared across the two
        bridges routes each bridge's payloads to its own device."""
        if prefix is None:
            prefix = self._topic_prefix()
        dev_id = self.friendly_name_map.get((prefix, friendly_name))
        if dev_id is None:
            return  # unknown device or from another plugin/prefix
        if not isinstance(payload, dict):
            return
        try:
            dev = indigo.devices[dev_id]
        except Exception:
            return

        # v2.24.0: the fields last heard, so Change Device Type can show them
        # on the new type. A replayed message is history and adds nothing.
        if not self._current_retained:
            self._remember_payload(dev_id, payload)

        # Auto-reclassify: if any non-button device receives an action payload
        # (e.g. a TuYa button misidentified as relay by zigbee2mqtt), delete
        # the wrong device and recreate it as z2mButton automatically. Require a
        # NAMED action (one carrying a letter) — a bare button index like "2" or
        # other junk carries no button semantics and must not drive a destructive
        # delete+recreate (the exposes guard below is the primary protection).
        action_val = payload.get("action")
        if (action_val not in (None, "") and any(c.isalpha() for c in str(action_val))
                and dev.deviceTypeId != "z2mButton"
                and self._should_reclassify_as_button(dev, payload)):
            self._reclassify_as_button(dev, payload)
            return

        # A live report ends a command problem the device had (v2.23.0).
        if payload and not self._current_retained:
            self._clear_command_problem(dev, prefix, friendly_name)
            self._forget_commands_taken(prefix, friendly_name, payload)

        # A live press's own readings (a rotary's action_step_size,
        # action_rate, action_transition_time and the like) are written
        # BEFORE the press itself (2.27.0). A trigger on Button Action runs
        # when that state is written, and a Button Pressed trigger just
        # after: written last, as before, both read the step of the turn
        # before. zigbee2mqtt sends these only with their own press. Only the
        # action_* readings move: every other field is still written after
        # the device's own handler, as in 2.26.0, so an occupancy sensor or a
        # relay that also sends an action keeps its old write order.
        early_keys = set()
        if (action_val not in (None, "") and isinstance(action_val, str)
                and not self._current_retained):
            early_keys = {k for k in payload
                          if isinstance(k, str) and k.startswith("action_")}
        if early_keys:
            try:
                self._capture_raw_fields(dev, {k: payload[k] for k in early_keys})
            except Exception as e:
                self.exception_handler(e, log_failing_statement=True,
                                       context=f"{dev.name} raw-field capture")
            try:
                dev = indigo.devices[dev_id]   # the capture may have refreshed it
            except Exception:
                pass

        type_id = dev.deviceTypeId
        if (type_id in ("z2mGroupLight", "z2mGroupRelay") and "state" in payload
                and not self._current_retained):
            # zigbee2mqtt's own word on the group, live: it stops the plugin
            # working the state out from the members on this connection
            # (finding 26).
            self._note_group_heard(dev)
        if type_id in ("z2mLight", "z2mGroupLight"):
            self._process_light_state(dev, payload)
        elif type_id in ("z2mRelay", "z2mGroupRelay"):
            self._process_relay_state(dev, payload)
        elif type_id == "z2mContactSensor":
            self._process_contact_sensor_state(dev, payload)
        elif type_id == "z2mOccupancySensor":
            self._process_occupancy_sensor_state(dev, payload)
        elif type_id == "z2mWaterLeakSensor":
            self._process_water_leak_sensor_state(dev, payload)
        elif type_id == "z2mTemperatureSensor":
            self._process_temperature_sensor_state(dev, payload)
        elif type_id == "z2mSoilSensor":
            self._process_soil_sensor_state(dev, payload)
        elif type_id == "z2mSensor":
            self._process_sensor_state(dev, payload)
        elif type_id == "z2mRepeater":
            self._process_repeater_state(dev, payload)
        elif type_id == "z2mCover":
            self._process_cover_state(dev, payload)
        elif type_id == "z2mButton":
            self._process_button_state(dev, payload)
        elif type_id == "z2mLock":
            self._process_lock_state(dev, payload)
        elif type_id == "z2mThermostat":
            self._process_thermostat_state(dev, payload)

        # Only the generic sensor turns smoke into its native on/off state. A
        # smoke alarm created as anything else (before 2.11.0, one that also
        # measured temperature became a temperature sensor) still records the
        # raw `smoke` state, but its on/off state never moves — so say so,
        # every time, because this is the one reading that must not go quiet.
        # Every press runs its Button Pressed triggers (v2.13.0), whatever
        # kind of device sent it — scene switches and relays send them too.
        if action_val not in (None, "") and isinstance(action_val, str):
            try:
                self._fire_button_event(dev, action_val)
            except Exception as e:
                self.exception_handler(e, log_failing_statement=True,
                                       context=f"{dev.name} Button Pressed triggers")

        # Gas and carbon monoxide are said the same way (finding 16).
        if type_id != "z2mSensor":
            for alarm_key, alarm_word, alarm_state in (
                    ("smoke", "smoke", "smoke"),
                    ("gas", "gas", "gas"),
                    ("carbon_monoxide", "carbon monoxide", "carbonMonoxide")):
                raw_alarm = payload.get(alarm_key)
                tripped = (_payload_bool(raw_alarm) if alarm_key == "smoke"
                           else _alarm_flag(raw_alarm))
                if tripped is True:
                    log(f"{dev.name} reports {alarm_word}. It was created as a "
                        f"{type_id} device, so its on/off state cannot show the "
                        f"alarm; a trigger on its '{alarm_state}' state still fires. "
                        f"Deleting it and running Discover & Create Devices makes it "
                        f"a proper alarm device, but gives it a new device id.",
                        level="ERROR")

        # After type-specific handling, capture any remaining payload fields as
        # dynamic states so all Z2M data is imported (not just the semantically-
        # mapped subset).  See _capture_raw_fields docstring.
        # The action_* readings already written above are left out, so no
        # field is written twice for one message.
        late_payload = payload
        if early_keys:
            late_payload = {k: v for k, v in payload.items() if k not in early_keys}
        try:
            self._capture_raw_fields(dev, late_payload)
        except Exception as e:
            self.exception_handler(e, log_failing_statement=True,
                                   context=f"{dev.name} raw-field capture")

        # Compare the payload against any pinned device settings and re-apply
        # what has drifted (v2.3.0).  Deliberately here, on the back of an
        # INBOUND message: a battery sensor only accepts a write while it is
        # awake and zigbee2mqtt does not reliably queue one for a sleeping
        # device, so a device that has just published is the one moment a write
        # is certain to land.
        # Firmware: zigbee2mqtt rides an `update` object along with ordinary
        # state payloads, so this is where update availability arrives.
        if isinstance(payload.get("update"), dict):
            try:
                self._process_update_object(dev, payload["update"])
            except Exception as e:
                self.exception_handler(e, log_failing_statement=True,
                                       context=f"{dev.name} firmware update object")

        # Copy any split-out readings to their own devices (v2.5.0).
        try:
            self._route_to_secondaries(dev, payload)
        except Exception as e:
            self.exception_handler(e, log_failing_statement=True,
                                   context=f"{dev.name} secondary devices")

        try:
            self._check_setting_drift(dev, payload)
        except Exception as e:
            self.exception_handler(e, log_failing_statement=True,
                                   context=f"{dev.name} setting drift check")

    def _payload_battery(self, raw):
        """A battery percentage from a payload, for the custom `battery` state.

        v2.20.0: was int(raw), which dropped a reading sent as text with a
        decimal ("87.5" raised ValueError and was skipped) and let True
        through as 1%. Now the SAME coercion as the native batteryLevel
        mirror (_coerce_battery_percent: rounded, clamped 0-100, bools and
        junk rejected), so the two states can never disagree. Raises
        ValueError when there is no usable reading, so every caller's
        existing except clause skips the write as before.
        """
        pct = self._coerce_battery_percent(raw)
        if pct is None:
            raise ValueError(f"no usable battery reading in {raw!r}")
        return pct

    def _is_valid_state_id(self, key):
        """Indigo XML state IDs must start with an ASCII letter and contain only
        ASCII letters and digits.  Underscores are NOT accepted — Indigo's XML
        validator rejects them with LowLevelBadParameterError 'illegal XML tag
        name character' even though XML itself permits them.  Convention in the
        Indigo SDK is camelCase (linkQuality, colorMode, batteryLevel, etc.).
        """
        if not key or not key[0].isascii() or not key[0].isalpha():
            return False
        for c in key:
            if not (c.isascii() and c.isalnum()):
                return False
        return True

    def _process_light_state(self, dev, payload):
        """Update z2mLight device states from MQTT payload."""
        # A multi-gang dimmer with no plain light follows its first channel
        # (2.26.0): its state_l1, brightness_l1 and so on are read as the
        # plain keys. Its other channels go to their own devices.
        suffix = self._light_suffix(dev)
        if suffix:
            payload = dict(payload)
            for word in LIGHT_KEYS:
                if f"{word}{suffix}" in payload:
                    payload[word] = payload[f"{word}{suffix}"]
        self._apply_updates(dev, self._light_updates(dev, payload))

    def _shown_kelvin(self, dev, mireds):
        """The Kelvin to show for a light's reported mireds (2.27.0).

        When the mireds are those the plugin last sent this light, the light
        shows the Kelvin that was asked for. Any other figure means the light
        was changed elsewhere (its app, a scene, a remote), and it shows its
        own conversion. The command is kept, not dropped at the first other
        figure: a light part way through a fade can report on the way, and
        dropping it then would put the 1-3 K back on the figure it settles
        at. A change elsewhere to the very same mireds is the same setting,
        and reads as the Kelvin that was asked for."""
        kelvin = _mireds_to_kelvin(mireds)
        sent = getattr(self, "_kelvin_sent", {}).get(getattr(dev, "id", None))
        if sent is not None and kelvin is not None and sent[0] == mireds:
            return sent[1]
        return kelvin

    def _light_updates(self, dev, payload):
        """The state updates a light report gives, for a z2mLight, a group
        light or (2.26.0) a dimmer channel, whose payload here holds its own
        channel's state and brightness under the plain keys."""
        has_ct  = getattr(dev, "supportsWhiteTemperature", False)
        has_col = getattr(dev, "supportsColor", False)
        # supportsColor is also on for a white-only bulb (it is Indigo's
        # prerequisite for white temperature), so red, green and blue go only
        # to a bulb with RGB (deep review 07-12-2026, finding 66).
        has_rgb = getattr(dev, "supportsRGB", False)

        updates = []

        # "ON" or "OFF" only: a null or any other word is no reading, and
        # leaves the light as it was (U2 and 68).
        state = _on_off_word(payload.get("state")) if "state" in payload else None
        if state is not None:
            updates.append(("onOffState", state))

        # Each numeric block is guarded so one malformed field (a non-numeric or
        # null value from a flaky device) is skipped rather than raising and dropping
        # the WHOLE update batch (the exception otherwise propagates to runConcurrentThread).
        if "brightness" in payload:
            try:
                raw = int(payload["brightness"])
            except (ValueError, TypeError):
                raw = None
            # Without an on/off word in the same message the light is as Indigo
            # last heard it: a level report alone never turns it on (67).
            is_on = state if state is not None else bool(dev.onState)
            if raw is None or raw < 0:
                pass                      # no reading
            elif not is_on:
                if state is False:
                    updates.append(("brightnessLevel", 0))
            else:
                # 1 is a lit lamp at its lowest and reads 1, never 0 (12 and 31).
                level = _brightness_255_to_100(raw)
                updates.append(("brightnessLevel", level))
                # Keep the two native states consistent: a dimmer at 0 brightness is
                # OFF in Indigo's model. Some bulbs briefly publish {"state":"ON",
                # "brightness":0} during a fade-to-off, which would otherwise leave
                # onOffState ON while the level reads 0. This append wins over the
                # state-derived onOffState above (updates apply in order).
                if level == 0:
                    updates.append(("onOffState", False))

        if has_ct and "color_temp" in payload and payload["color_temp"] is not None:
            try:
                kelvin = self._shown_kelvin(dev, int(payload["color_temp"]))
                if kelvin is not None:    # 0 mireds is no reading (150)
                    updates.append(("whiteTemperature", kelvin))
                    updates.append(("colorTemp", kelvin, f"{kelvin} K"))
            except (ValueError, TypeError):
                pass

        # colorMode only means something on a bulb with CT or colour — writing
        # it unconditionally surfaced the state on plain dimmers, which the
        # capability gate in _ensure_device_states deliberately hides (v1.9.23).
        if "color_mode" in payload and (has_col or has_ct):
            cm = payload["color_mode"]
            if cm == "color_temp":
                updates.append(("colorMode", "color_temp", "Color Temp"))
            elif cm in ("xy", "hs"):
                updates.append(("colorMode", "color_rgb", "Color"))

        if has_rgb:
            color = payload.get("color", {})
            if isinstance(color, dict):
                try:
                    if "x" in color and "y" in color:
                        rgb = _xy_to_rgb(float(color["x"]), float(color["y"]))
                        if rgb is not None:   # x = y = 0 is no colour (150)
                            r, g, b = rgb
                            updates.extend([("redLevel", r), ("greenLevel", g),
                                            ("blueLevel", b)])
                    elif "hue" in color and "saturation" in color:
                        r, g, b = _hs_to_rgb(float(color["hue"]), float(color["saturation"]))
                        updates.extend([("redLevel", r), ("greenLevel", g), ("blueLevel", b)])
                except (ValueError, TypeError):
                    pass

        if "linkquality" in payload:
            try:
                lq = int(payload["linkquality"])
                updates.append(("linkQuality", lq, f"{lq} / 255"))
            except (ValueError, TypeError):
                pass

        return updates

    def _process_relay_state(self, dev, payload):
        """Update z2mRelay device states from MQTT payload."""
        updates = []

        # A multi-channel switch with no plain state follows its first channel
        # (2.12.0); its other channels go to their own devices.
        key = self._relay_state_key(dev)
        if key not in payload:
            key = "state"
        # "ON" or "OFF" only: a null or any other word leaves it as it was (U2).
        state = _on_off_word(payload.get(key)) if key in payload else None
        if state is not None:
            updates.append(("onOffState", state))

        if "power" in payload:
            try:
                watts = float(payload["power"])
                updates.append(("power", watts, f"{watts:.1f} W"))
            except (ValueError, TypeError):
                pass

        if "energy" in payload:
            try:
                kwh = float(payload["energy"])
                updates.append(("energy", kwh, f"{kwh:.3f} kWh"))
            except (ValueError, TypeError):
                pass

        if "linkquality" in payload:
            try:
                lq = int(payload["linkquality"])
                updates.append(("linkQuality", lq, f"{lq} / 255"))
            except (ValueError, TypeError):
                pass

        self._apply_updates(dev, updates)

    def _process_contact_sensor_state(self, dev, payload):
        """Update z2mContactSensor device states from MQTT payload.

        contact=True  → door/window closed → onOffState=False  (sensor at rest)
        contact=False → door/window open   → onOffState=True   (sensor triggered)
        """
        updates = []

        if "contact" in payload:
            val = _payload_bool(payload["contact"])   # "false"/"OFF" tokens safe
            if val is not None:
                is_open = not val
                updates.append(("contact",    val))
                updates.append(("onOffState", is_open, "Open" if is_open else "Closed"))

        if "battery" in payload:
            try:
                bat = self._payload_battery(payload["battery"])
                updates.append(("battery", bat, f"{bat} %"))
            except (ValueError, TypeError):
                pass

        if "linkquality" in payload:
            try:
                lq = int(payload["linkquality"])
                updates.append(("linkQuality", lq, f"{lq} / 255"))
            except (ValueError, TypeError):
                pass

        self._apply_updates(dev, updates)

    # Motion sources whose last value the device keeps as a state of its own.
    # "motion" is NOT one: on these types the "motion" state is the combined
    # answer, and reading it back as a source would let it vote for itself.
    _MOTION_SOURCE_STATES = ("occupancy", "presence", "pir")

    def _motion_store(self, dev):
        """The last known value of each motion source for this device.

        Kept in memory so a report carrying only one source ORs against the
        others. When it is empty — after a plugin restart — it is rebuilt from
        the source states the device still shows. Before 2.11.0 it started
        empty, and a comm restart also wiped it, so a lone "occupancy": false
        cleared motion while the stored presence still said someone was there.

        Only a source that still says True is carried over. A False changes
        nothing in the OR, and the store's keys are also read as proof of what
        the device reports: these states are seeded False whether or not the
        hardware has them, so copying a False in told the capability self-heal
        a radar had a PIR (live, Bedroom 1 Wall, 02-10-2026).
        """
        store = self._motion_states.get(dev.id)
        if store is None:
            store = {}
            for key in self._MOTION_SOURCE_STATES:
                if dev.states.get(key) is True:
                    store[key] = True
            self._motion_states[dev.id] = store
        return store

    def _drop_lost_motion_sources(self, dev, store, payload):
        """Forget a motion source the device no longer has. Returns its keys.

        Deep review 07-12-2026, finding 70. A source is only ever set, so one
        that stops arriving while it reads True holds the room "Detected" for
        ever, and across restarts, since the store is rebuilt from the states.
        That happens when a PIR is swapped for a radar under the same name, or
        a zigbee2mqtt converter renames a reading.

        A source is dropped only on evidence: this message reports motion
        some other way, does not carry the source, and zigbee2mqtt's own list
        of what the device reports (its exposes, from the device's own bridge,
        interview finished) does not have it either. Absence from one message
        alone proves nothing: a device may report one reading at a time, and
        dropping on that would clear a room with someone still in it.
        """
        stale = [key for key in store if key not in payload]
        if not stale:
            return []
        entry = self._bridge_entry_for(dev)
        if entry is None or _interview_unfinished(entry):
            return []
        exposes = ((entry.get("definition") or {}).get("exposes")) or []
        feats = list(_iter_features(exposes))
        if not feats:
            return []
        reported = ({feat.get("name") for feat in feats}
                    | {feat.get("property") for feat in feats})
        dropped = [key for key in stale if key not in reported]
        for key in dropped:
            del store[key]
        if dropped:
            z2m_helpers.log_activity(
                self, f"{dev.name}: no longer reports {dropped}, so "
                      f"{'it is' if len(dropped) == 1 else 'they are'} left out "
                      f"of its motion reading")
        return dropped

    def _process_occupancy_sensor_state(self, dev, payload):
        """Update z2mOccupancySensor device states from MQTT payload.

        Both 'occupancy' (PIR) and 'presence' (mmWave) map to onOffState.
        Either being True sets onOffState=True so a fast PIR trigger is not lost.
        """
        updates = []

        # Motion-related keys that different sensors use under different names.
        # We track the last known value of every key a device has ever sent so
        # partial payloads (only one key changing) don't lose the other sensors' state.
        MOTION_KEYS = ("motion", "occupancy", "presence", "pir")

        store = self._motion_store(dev)
        motion_updated = False
        for key in MOTION_KEYS:
            if key in payload:
                val = _payload_bool(payload[key])   # string tokens safe
                if val is not None:
                    store[key] = val
                    motion_updated = True

        if motion_updated:
            # A source the device has lost reads Clear from now on (finding
            # 70), so a restart does not bring its old True back.
            for key in self._drop_lost_motion_sources(dev, store, payload):
                if dev.states.get(key) is True:
                    if key == "pir":
                        updates.append((key, False))
                    elif key != "motion":
                        updates.append((key, False, "Clear"))
            detected = any(store.values())
            # Update named custom states for keys the device actually sends
            if "occupancy" in store:
                updates.append(("occupancy", store["occupancy"],
                                "Detected" if store["occupancy"] else "Clear"))
            if "presence" in store:
                updates.append(("presence",  store["presence"],
                                "Detected" if store["presence"]  else "Clear"))
            updates.append(("motion",     detected))
            updates.append(("onOffState", detected, "Detected" if detected else "Clear"))

            if self.debug:
                log(f"{dev.name}: motion store={store} -> detected={detected}")

        # Self-heal capability flags if payload contains data the stored flags deny.
        # This corrects devices created when exposes data was incomplete.
        props = dev.ownerProps
        heal = {}
        if "occupancy" in store and not props.get("has_pir",      False):
            heal["has_pir"]      = True
        if "presence"  in store and not props.get("has_presence", False):
            heal["has_presence"] = True
        if heal:
            # Read afresh under the lock, not from this message's snapshot
            # (finding 71): see _rewrite_props.
            self._rewrite_props(dev, lambda fresh_props: fresh_props.update(heal))
            log(f"{dev.name}: corrected capability flags: {heal}")

        if "illuminance_lux" in payload or "illuminance" in payload:
            try:
                raw = payload.get("illuminance_lux", payload.get("illuminance"))
                illum = round(float(raw), 1)
                updates.append(("illuminance", illum, f"{illum} lux"))
            except (ValueError, TypeError):
                pass

        if "temperature" in payload:
            try:
                temp = round(float(payload["temperature"]), 1)
                updates.append(("temperature", temp, f"{temp} C"))
            except (ValueError, TypeError):
                pass

        if "humidity" in payload:
            try:
                hum = round(float(payload["humidity"]), 1)
                updates.append(("humidity", hum, f"{hum} %"))
            except (ValueError, TypeError):
                pass

        if "battery" in payload:
            try:
                bat = self._payload_battery(payload["battery"])
                updates.append(("battery", bat, f"{bat} %"))
            except (ValueError, TypeError):
                pass

        if "linkquality" in payload:
            try:
                lq = int(payload["linkquality"])
                updates.append(("linkQuality", lq, f"{lq} / 255"))
            except (ValueError, TypeError):
                pass

        self._apply_updates(dev, updates)

    def _process_water_leak_sensor_state(self, dev, payload):
        """Update z2mWaterLeakSensor device states from MQTT payload.

        water_leak=True  → leak detected → onOffState=True
        water_leak=False → all clear     → onOffState=False
        """
        updates = []

        if "water_leak" in payload:
            leak = _alarm_bool(payload["water_leak"])   # tokens safe; "" = unknown (v2.20.0)
            if leak is not None:
                updates.append(("waterLeak",   leak))
                updates.append(("onOffState",  leak, "Leak!" if leak else "OK"))

        if "temperature" in payload:
            try:
                temp = round(float(payload["temperature"]), 1)
                updates.append(("temperature", temp, f"{temp} C"))
            except (ValueError, TypeError):
                pass

        if "battery" in payload:
            try:
                bat = self._payload_battery(payload["battery"])
                updates.append(("battery", bat, f"{bat} %"))
            except (ValueError, TypeError):
                pass

        if "linkquality" in payload:
            try:
                lq = int(payload["linkquality"])
                updates.append(("linkQuality", lq, f"{lq} / 255"))
            except (ValueError, TypeError):
                pass

        self._apply_updates(dev, updates)

    def _process_temperature_sensor_state(self, dev, payload):
        """Update z2mTemperatureSensor device states from MQTT payload.

        Environmental sensor — no binary alarm state; onOffState is not used.
        """
        updates = []

        if "temperature" in payload:
            try:
                temp = round(float(payload["temperature"]), 1)
                updates.append(("temperature", temp, f"{temp} C"))
            except (ValueError, TypeError):
                pass

        if "humidity" in payload:
            try:
                hum = round(float(payload["humidity"]), 1)
                updates.append(("humidity", hum, f"{hum} %"))
            except (ValueError, TypeError):
                pass

        if "pressure" in payload:
            try:
                pres = round(float(payload["pressure"]), 1)
                updates.append(("pressure", pres, f"{pres} hPa"))
            except (ValueError, TypeError):
                pass

        if "illuminance_lux" in payload or "illuminance" in payload:
            try:
                raw   = payload.get("illuminance_lux", payload.get("illuminance"))
                illum = round(float(raw), 1)
                updates.append(("illuminance", illum, f"{illum} lux"))
            except (ValueError, TypeError):
                pass

        if "battery" in payload:
            try:
                bat = self._payload_battery(payload["battery"])
                updates.append(("battery", bat, f"{bat} %"))
            except (ValueError, TypeError):
                pass

        if "linkquality" in payload:
            try:
                lq = int(payload["linkquality"])
                updates.append(("linkQuality", lq, f"{lq} / 255"))
            except (ValueError, TypeError):
                pass

        self._apply_updates(dev, updates)

    def _process_soil_sensor_state(self, dev, payload):
        """Update z2mSoilSensor device states from MQTT payload (2.27.0).

        Soil moisture is the device's main value. Air temperature, humidity
        and light are kept as states of their own. The Third Reality
        3RSM0347Z, run with the converter some users add, sends the same
        figure as both soil_moisture and humidity: each goes to its own
        state, and the main value is always soil_moisture.
        """
        updates = []

        for key, state, unit in (("soil_moisture", "soilMoisture", "%"),
                                 ("temperature",   "temperature",  "C"),
                                 ("humidity",      "humidity",     "%")):
            if key in payload:
                try:
                    value = round(float(payload[key]), 1)
                    updates.append((state, value, f"{value} {unit}"))
                except (ValueError, TypeError):
                    pass

        if "illuminance_lux" in payload or "illuminance" in payload:
            try:
                raw   = payload.get("illuminance_lux", payload.get("illuminance"))
                illum = round(float(raw), 1)
                updates.append(("illuminance", illum, f"{illum} lux"))
            except (ValueError, TypeError):
                pass

        if "battery" in payload:
            try:
                bat = self._payload_battery(payload["battery"])
                updates.append(("battery", bat, f"{bat} %"))
            except (ValueError, TypeError):
                pass

        if "linkquality" in payload:
            try:
                lq = int(payload["linkquality"])
                updates.append(("linkQuality", lq, f"{lq} / 255"))
            except (ValueError, TypeError):
                pass

        self._apply_updates(dev, updates)

    def _note_unproven_soil_sensor(self, dev):
        """Say once per soil sensor that the plugin's support for it is built
        from zigbee2mqtt's documents and not yet proven (2.27.0). Remembered
        in the device's props BEFORE it is said, so a write that fails cannot
        make it a line at every start."""
        try:
            if dev.deviceTypeId != "z2mSoilSensor" or dev.pluginProps.get(SOIL_NOTED_PROP):
                return
            self._rewrite_props(dev, lambda p: p.__setitem__(SOIL_NOTED_PROP, True))
        except Exception as e:
            z2m_helpers.log_activity(self, f"{dev.name}: could not record the "
                                           f"not-yet-proven note ({e}), so it was not given")
            return
        log(f"'{dev.name}' is a soil moisture sensor. The plugin's support for "
            f"these is built from zigbee2mqtt's documents and not yet proven on a "
            f"real device. Please say how it behaves, good or bad, at {ISSUES_URL}")

    def _process_sensor_state(self, dev, payload):
        """Update z2mSensor device states from MQTT payload."""
        updates = []

        # Track which binary states are present for onOffState priority
        smoke      = None
        water_leak = None
        occupancy  = None
        contact    = None

        if "smoke" in payload:
            # Life-safety: smoke detectors classify as the generic sensor type,
            # so the alarm is surfaced here (declared `smoke` state + top
            # onOffState priority). _payload_bool handles the string tokens
            # ("false"/"OFF") a non-conforming device might publish — a raw
            # bool() would read those as True.
            # v2.20.0: _alarm_bool — an empty value must not clear the alarm.
            val = _alarm_bool(payload["smoke"])
            if val is not None:
                smoke = val
                updates.append(("smoke", val, "Smoke!" if val else "OK"))

        if "water_leak" in payload:
            val = _alarm_bool(payload["water_leak"])   # tokens safe; "" = unknown (v2.20.0)
            if val is not None:
                water_leak = val
                updates.append(("waterLeak", val))

        # Handle motion/occupancy/presence — different sensors use different key names:
        #   "motion"     — Aqara FP300 and similar (fires on movement, clears quickly)
        #   "occupancy"  — PIR sensors (fast trigger, clears after timeout)
        #   "presence"   — mmWave/radar sensors (slower trigger, stays True while stationary)
        #   "pir"        — some combo sensors expose the raw PIR channel under this name
        # Track the last-known value of every motion key in self._motion_states
        # (same store pattern as _process_occupancy_sensor_state) so a PARTIAL
        # payload (only one key changing) ORs against the others rather than
        # clearing them. Without the store a mixed PIR+mmWave device that lands on
        # this catch-all type drops a still-present person whenever one component
        # key updates on its own. Only clears when ALL known keys are False.
        store = self._motion_store(dev)
        motion_updated = False
        for key in ("motion", "occupancy", "presence", "pir"):
            if key in payload:
                val = _payload_bool(payload[key])   # string tokens safe
                if val is not None:
                    store[key] = val
                    motion_updated = True
        if motion_updated:
            self._drop_lost_motion_sources(dev, store, payload)   # finding 70
            combined = any(store.values())
            occupancy = combined
            updates.append(("motion", combined))

        if "contact" in payload:
            # contact=True means closed (sensor active), contact=False means open
            val = _payload_bool(payload["contact"])   # string tokens safe
            if val is not None:
                contact = val
                updates.append(("contact", val))

        if "temperature" in payload:
            try:
                temp = round(float(payload["temperature"]), 1)
                updates.append(("temperature", temp, f"{temp} C"))
            except (ValueError, TypeError):
                pass

        if "humidity" in payload:
            try:
                hum = round(float(payload["humidity"]), 1)
                updates.append(("humidity", hum, f"{hum} %"))
            except (ValueError, TypeError):
                pass

        if "pressure" in payload:
            try:
                pres = round(float(payload["pressure"]), 1)
                updates.append(("pressure", pres, f"{pres} hPa"))
            except (ValueError, TypeError):
                pass

        # Prefer illuminance_lux; fall back to illuminance
        illum_raw = payload.get("illuminance_lux", payload.get("illuminance"))
        if illum_raw is not None:
            try:
                illum = round(float(illum_raw), 1)
                updates.append(("illuminance", illum, f"{illum} lux"))
            except (ValueError, TypeError):
                pass

        if "battery" in payload:
            try:
                bat = self._payload_battery(payload["battery"])
                updates.append(("battery", bat, f"{bat} %"))
            except (ValueError, TypeError):
                pass

        if "linkquality" in payload:
            try:
                lq = int(payload["linkquality"])
                updates.append(("linkQuality", lq, f"{lq} / 255"))
            except (ValueError, TypeError):
                pass

        # Assign onOffState. An alarm comes first, and ANY alarm that is set
        # holds it on (deep review 07-12-2026, finding 16). Before, the first
        # alarm key met decided alone, so smoke false beside water_leak true
        # read "OK", and gas and carbon monoxide never reached it at all.
        #
        # An alarm this message does not mention stands as the device last
        # showed it: a report of one reading must not cancel another's alarm.
        # Gas and carbon monoxide keep their own states through the dynamic
        # capture ("gas", "carbonMonoxide"), which is where a last value is
        # read from.
        alarms = (
            ("smoke",           "smoke",          "Smoke!", smoke),
            ("carbon_monoxide", "carbonMonoxide", "CO!",    None),
            ("gas",             "gas",            "Gas!",   None),
            ("water_leak",      "waterLeak",      "Leak!",  water_leak),
        )
        alarm_reported = False
        alarm_labels   = []
        for payload_key, state_key, label, value in alarms:
            if value is None and payload_key in ("gas", "carbon_monoxide"):
                value = _alarm_flag(payload.get(payload_key))
            if value is not None:
                alarm_reported = True
            elif dev.states.get(state_key) is True:
                value = True
            if value:
                alarm_labels.append(label)
        if alarm_labels:
            updates.append(("onOffState", True, " ".join(alarm_labels)))
        elif alarm_reported:
            updates.append(("onOffState", False, "OK"))
        elif occupancy is not None:
            updates.append(("onOffState", occupancy, "Detected" if occupancy else "Clear"))
        elif contact is not None:
            # contact=False means open (door/window open) -> sensor triggered -> onOffState=True
            is_open = not contact
            updates.append(("onOffState", is_open, "Open" if is_open else "Closed"))

        self._apply_updates(dev, updates)

    def _process_repeater_state(self, dev, payload):
        """Update z2mRepeater device states from MQTT payload.

        Repeaters only report linkquality. onOffState is driven by availability,
        not by payload, so no onOffState update is made here.
        """
        updates = []
        if "linkquality" in payload:
            try:
                lq = int(payload["linkquality"])
                updates.append(("linkQuality", lq, f"{lq} / 255"))
            except (ValueError, TypeError):
                pass
        self._apply_updates(dev, updates)

    # Device types that may ever be turned into a button. Everything else keeps
    # its type whatever it sends: a light, cover, lock, valve or group has
    # controls to lose, and the on/off state of a presence, contact or leak
    # sensor is what its triggers watch.
    _MAY_BECOME_BUTTON = ("z2mSensor", "z2mRepeater", "z2mRelay", "z2mTemperatureSensor")

    # A device that reports any of these is that kind of sensor first. Its
    # `action`, if it has one, carries region or alarm events, not presses.
    _NOT_A_BUTTON_READINGS = frozenset({
        "presence", "occupancy", "motion", "pir",
        "water_leak", "smoke", "gas", "carbon_monoxide",
        "contact", "tamper", "vibration",
    })

    # States a device shows True only after it has reported that reading.
    _NOT_A_BUTTON_STATES = ("motion", "presence", "occupancy", "pir",
                            "smoke", "waterLeak", "contact")

    def _bridge_entry_for(self, dev):
        """zigbee2mqtt's own record of this device, from ITS bridge only.

        By IEEE address first, and by friendly_name only among the entries of
        the device's own prefix. A bare name matched across both bridges could
        hand back the other bridge's device of the same name (deep review
        07-12-2026, findings 13 and 64; DESIGN point 23).
        """
        props  = dev.pluginProps
        prefix = self._device_prefix(dev)
        ieee   = (props.get("ieee_address") or "").strip()
        fname  = (props.get("friendly_name") or "").strip()
        cache  = self.bridge_devices or {}
        entry  = cache.get(ieee) if ieee else None
        if entry is not None and entry.get("_mqtt_prefix") == prefix:
            return entry
        if fname:
            for d in cache.values():
                if (d.get("_mqtt_prefix") == prefix
                        and (d.get("friendly_name") or "").strip() == fname):
                    return d
        return None

    def _should_reclassify_as_button(self, dev, payload=None):
        """Guard for the auto-reclassify-to-button path, which DELETES a device
        and makes a new one: the id changes, Indigo deletes every trigger
        watching the old one, and nothing can undo it.

        So a device that exists keeps its type unless the whole of the evidence
        is there (deep review 07-12-2026, findings 13, 14 and 64; DESIGN points
        15 and 16). Every one of these must hold:

          * the message is live. A retained one is the broker replaying
            history (DESIGN point 22);
          * the device is one of the catch-all or relay types
            (_MAY_BECOME_BUTTON);
          * its bridge's device list has arrived this session, and lists the
            device, found by IEEE address or by name on its OWN bridge, with
            its interview finished;
          * those exposes hold an `action` enum: something zigbee2mqtt itself
            calls a button press;
          * they hold no presence, motion, contact or alarm reading
            (_NOT_A_BUTTON_READINGS), no light, cover, switch, lock or climate
            part, no brightness or position and no writable on/off state;
          * the payload carries none of those readings, and the device has
            never shown one.

        Before, a device whose exposes could not be found was converted on its
        type alone, which covered the presence sensors kept as z2mSensor on
        purpose (the Aqara FP1 sends region events as `action`), and a leak,
        smoke or contact sensor passed whenever one named action arrived.
        """
        if self._current_retained:
            return False
        if dev.deviceTypeId not in self._MAY_BECOME_BUTTON:
            return False
        if _type_was_chosen(dev):
            return False            # a user chose this type (v2.24.0)
        if self._device_prefix(dev) not in self._device_baseline:
            return False            # no device list yet: nothing to judge by
        data = self._bridge_entry_for(dev)
        if data is None or _interview_unfinished(data):
            return False
        exposes = ((data.get("definition") or {}).get("exposes")) or []
        exposes = [e for e in exposes if isinstance(e, dict)]
        if not exposes:
            return False
        feats = list(_iter_features(exposes))
        names = ({feat.get("name") for feat in feats}
                 | {feat.get("property") for feat in feats})
        if names & self._NOT_A_BUTTON_READINGS:
            return False
        if not any(feat.get("name") == "action" and feat.get("type") == "enum"
                   for feat in feats):
            return False
        for entry in exposes:
            if entry.get("type") in ("light", "cover", "switch", "lock", "climate"):
                return False
        for feat in feats:
            name = feat.get("name")
            if name in ("brightness", "position"):
                return False
            if (name == "state" and feat.get("type") == "binary"
                    and (feat.get("access", 0) & 2)):  # bit 1 = writable
                return False
        if isinstance(payload, dict) and self._NOT_A_BUTTON_READINGS & set(payload):
            return False
        if self._motion_states.get(dev.id):
            return False
        if any(dev.states.get(key) is True for key in self._NOT_A_BUTTON_STATES):
            return False
        return True

    def _reclassify_as_button(self, dev, payload):
        """Delete a misclassified device and recreate it as z2mButton.

        Called when an action payload arrives on a non-button device —
        typically a TuYa/Ikea button that zigbee2mqtt fingerprinted as relay.
        After recreation the action is processed immediately on the new device.
        """
        action_val    = str(payload.get("action", ""))
        old_id        = dev.id
        dev_name      = dev.name
        folder_id     = dev.folderId
        friendly_name = dev.pluginProps.get("friendly_name", "")
        ieee_address  = dev.pluginProps.get("ieee_address", "")
        vendor        = dev.pluginProps.get("vendor", "")
        model         = dev.pluginProps.get("model", "")
        mqtt_prefix   = dev.pluginProps.get("mqtt_prefix", self._topic_prefix())
        entry         = self._bridge_entry_for(dev) or {}
        has_battery   = any(f.get("name") == "battery" for f in _iter_features(
            ((entry.get("definition") or {}).get("exposes")) or []))

        log(f"Auto-reclassify: '{dev_name}' received action='{action_val}' "
            f"but is type '{dev.deviceTypeId}'. Recreating as Z2M Button...", level="WARNING")

        try:
            indigo.device.delete(dev)
        except Exception as e:
            log(f"Reclassify: could not delete '{dev_name}': {e}", level="ERROR")
            return

        # Remove stale mappings — BOTH friendly_name_map and ieee_map point at the
        # now-deleted old_id; leaving ieee_map stale makes rename detection resolve
        # the deleted device id. Under maps_lock: the comprehension rebuild iterates
        # the dict, so a concurrent deviceStopComm pop would otherwise RuntimeError.
        with self.maps_lock:
            self.friendly_name_map = {
                k: v for k, v in self.friendly_name_map.items() if v != old_id
            }
            self.ieee_map = {
                k: v for k, v in self.ieee_map.items() if v != old_id
            }

        # Derive has_battery from the device's CURRENT exposes instead of
        # hardcoding False (v1.9.23): buttons are battery devices almost by
        # definition, and the flag never healed afterwards (buttons have no
        # capability detector, so Refresh Device Capabilities skips them).
        # Read BEFORE the delete, from the device's own bridge (finding 64).

        new_props = {
            "friendly_name":      friendly_name,
            "ieee_address":       ieee_address,
            "vendor":             vendor,
            "model":              model,
            "has_battery":        has_battery,
            "capabilities_display": "button actions",
            "mqtt_prefix":        mqtt_prefix,
        }

        try:
            # Bug fix v1.9.9: _ensure_device_folder() requires the folder name —
            # was called with no argument here, crashing every reclassify of a
            # device that lived at the root level (folderId=0). Match the other
            # three call sites (discover_create_devices, create_coordinator_devices,
            # _process_bridge_devices) — all ask _new_device_folder_name()
            # (the Folder for New Devices setting, v2.21.0).
            folder_id_to_use = (folder_id if folder_id else
                                self._ensure_device_folder(self._new_device_folder_name()))
            new_dev = indigo.device.create(
                protocol=indigo.kProtocol.Plugin,
                name=dev_name,
                pluginId=self.pluginId,
                deviceTypeId="z2mButton",
                folder=folder_id_to_use,
                props=new_props,
            )
            with self.maps_lock:
                self.friendly_name_map[(mqtt_prefix, friendly_name)] = new_dev.id
                if ieee_address:
                    self.ieee_map[ieee_address] = new_dev.id
            log(f"Reclassify complete: '{dev_name}' is now Z2M Button (id={new_dev.id})")
            self._process_button_state(new_dev, payload)
        except Exception as e:
            log(f"Reclassify: could not create button device '{dev_name}': {e}", level="ERROR")

    def _process_button_state(self, dev, payload):
        """Update z2mButton device states from MQTT action payload.

        action payloads are stateless events (e.g. {"action": "1_single"}).
        pressCount always increments so Indigo triggers fire even on repeated
        presses of the same button (lastAction alone would not change value).

        Deep review 07-12-2026:
          * A retained message is the broker replaying history, never a press
            (finding 15, DESIGN point 22): it moves nothing but battery and
            link quality. Before, each replay at a start or reconnect added
            one to Press Count and ran every trigger watching it.
          * The on/off state is no longer set to "Pressed" (finding 73). A
            press is an event, not a state: nothing ever cleared it, so it
            read on for ever after the first press. One left on by an earlier
            version is put back to off at the next press.
        """
        updates = []

        if ("action" in payload and payload["action"] not in (None, "")
                and not self._current_retained):
            action = str(payload["action"])

            # Extract button number: "1_single" → 1, "2_double" → 2, "on" → 0
            btn = 0
            try:
                btn = int(action.split("_")[0])
            except (ValueError, IndexError):
                pass

            # lastAction is a List enumeration (v1.9.12) — write the normalised
            # camelCase token so Indigo's auto-generated lastAction.<value>
            # boolean sub-states fire. The button index lives in lastButton.
            norm_action = self._normalise_action(action)

            try:
                current_count = int(dev.states.get("pressCount", 0) or 0)
            except (TypeError, ValueError):
                current_count = 0
            new_count = (current_count % 9999) + 1

            updates.append(("lastAction",  norm_action, norm_action))
            updates.append(("lastButton",  btn,         str(btn)))
            updates.append(("pressCount",  new_count,   str(new_count)))
            if dev.states.get("onOffState") is True:
                updates.append(("onOffState", False, "Idle"))

            if self.debug:
                log(f"{dev.name}: action={action!r} -> {norm_action!r} "
                    f"button={btn} count={new_count}")

        if "battery" in payload:
            try:
                batt = self._payload_battery(payload["battery"])
                updates.append(("battery", batt, f"{batt}%"))
            except (ValueError, TypeError):
                pass

        if "linkquality" in payload:
            try:
                lq = int(payload["linkquality"])
                updates.append(("linkQuality", lq, f"{lq} / 255"))
            except (ValueError, TypeError):
                pass

        self._apply_updates(dev, updates)

    def _process_cover_state(self, dev, payload):
        """Update z2mCover device states from MQTT payload."""
        updates = []

        # A null, a number or an empty string is no word: nothing is written,
        # where str() used to store the word "none" (68).
        word = _text_word(payload.get("state")) if "state" in payload else None
        if word is not None:
            state_str = word.upper()
            updates.append(("coverState", state_str.lower(), state_str.capitalize()))
            if state_str == "OPEN":
                updates.append(("onOffState", True, "Open"))
            elif state_str in ("CLOSE", "CLOSED"):
                updates.append(("onOffState", False, "Closed"))
            # STOP: leave onOffState unchanged

        if "position" in payload:
            try:
                pos = int(payload["position"])
                pos = max(0, min(100, pos))
                updates.append(("brightnessLevel", pos))
                # Sync onOffState with position if no explicit state key in this payload
                if "state" not in payload:
                    is_open = pos > 0
                    updates.append(("onOffState", is_open, "Open" if is_open else "Closed"))
            except (ValueError, TypeError):
                pass

        if "tilt" in payload:
            try:
                tilt = int(payload["tilt"])
                updates.append(("tiltAngle", tilt, f"{tilt}%"))
            except (ValueError, TypeError):
                pass

        if "linkquality" in payload:
            try:
                lq = int(payload["linkquality"])
                updates.append(("linkQuality", lq, f"{lq} / 255"))
            except (ValueError, TypeError):
                pass

        self._apply_updates(dev, updates)

    def _process_lock_state(self, dev, payload):
        """Update z2mLock device states from MQTT payload (v1.10.0).

        z2m locks report `state` ("LOCK"/"UNLOCK") and the richer `lock_state`
        enum (locked / unlocked / not_fully_locked). onOffState follows the
        Indigo convention: ON = locked. lock_state wins over state when both
        are present — it reflects the bolt, not the last command.

        A lock on an endpoint reports both under suffixed keys, the same ones
        its commands use (_lock_map_for). Where they are absent or blank the plain keys
        are read: some definitions name an endpoint and still report plain. A state key
        that is no lock's own, such as child_lock, is never read as the lock.
        """
        updates = []
        locked = None
        state_key, _, _, bolt_key = self._lock_map_for(dev.ownerProps)
        if (not state_key.startswith("state_")
                or _text_word(payload.get(state_key)) is None):
            state_key = "state"
        if _text_word(payload.get(bolt_key)) is None:
            bolt_key = "lock_state"

        if state_key in payload:
            token = str(payload[state_key]).strip().upper()
            if token in ("LOCK", "LOCKED", "ON"):
                locked = True
            elif token in ("UNLOCK", "UNLOCKED", "OFF"):
                locked = False

        ls = _text_word(payload.get(bolt_key)) if bolt_key in payload else None
        if ls is not None:            # a null is no reading, not "none" (68)
            ls = ls.lower()
            updates.append(("lockState", ls))
            if ls == "locked":
                locked = True
            elif ls in ("unlocked", "not_fully_locked"):
                locked = False

        if locked is not None:
            updates.append(("onOffState", locked,
                            "Locked" if locked else "Unlocked"))

        if "battery" in payload:
            try:
                bat = self._payload_battery(payload["battery"])
                updates.append(("battery", bat, f"{bat} %"))
            except (ValueError, TypeError):
                pass

        if "linkquality" in payload:
            try:
                lq = int(payload["linkquality"])
                updates.append(("linkQuality", lq, f"{lq} / 255"))
            except (ValueError, TypeError):
                pass

        self._apply_updates(dev, updates)

    def _process_thermostat_state(self, dev, payload):
        """Update z2mThermostat (TRV) device states from MQTT payload (v1.10.0).

        Maps z2m climate fields to Indigo's native thermostat states:
        local_temperature -> temperatureInput1, current/occupied_heating_setpoint
        -> setpointHeat, system_mode -> hvacOperationMode. running_state and the
        (read-only) valve `position` land in custom states.

        v2.25.0: a thermostat that cools reports "cool" (hvacOperationMode
        Cool), and its cool setpoint, fan mode, preset and cooler state come
        from _climate_updates (z2m_climate.py). Every one of Indigo's states
        is written from the report, never from a command.
        """
        updates = []

        if "local_temperature" in payload:
            try:
                temp = round(float(payload["local_temperature"]), 1)
                updates.append(("temperatureInput1", temp, f"{temp} °C"))
            except (ValueError, TypeError):
                pass

        # The first of the two keys that holds a value: a TRV may send a null
        # under one and the reading under the other (68).
        setpoint_raw = payload.get("current_heating_setpoint")
        if setpoint_raw is None:
            setpoint_raw = payload.get("occupied_heating_setpoint")
        if setpoint_raw is not None:
            try:
                sp = round(float(setpoint_raw), 1)
                updates.append(("setpointHeat", sp, f"{sp} °C"))
            except (ValueError, TypeError):
                pass

        if "system_mode" in payload:
            mode = str(payload["system_mode"]).strip().lower()
            hvac = {"heat": indigo.kHvacMode.Heat,
                    "cool": indigo.kHvacMode.Cool,
                    "auto": indigo.kHvacMode.HeatCool,
                    "off":  indigo.kHvacMode.Off}.get(mode)
            if hvac is not None:
                updates.append(("hvacOperationMode", hvac))

        running = None
        if "running_state" in payload:
            running = _text_word(payload["running_state"])
            if running is not None:
                running = running.lower()
                updates.append(("runningState", running))
                # Indigo's own heater state, which the client, control pages
                # and Heater Is On triggers read (69). Only the two words that
                # say whether the valve calls for heat; the state exists only
                # once the device has ShowCoolHeatEquipmentStateUI.
                if (running in ("heat", "idle")
                        and dev.pluginProps.get("ShowCoolHeatEquipmentStateUI", False)):
                    updates.append(("hvacHeaterIsOn", running == "heat"))

        updates.extend(self._climate_updates(dev, payload, running))

        if "position" in payload:
            try:
                pos = int(payload["position"])
                updates.append(("valvePosition", pos, f"{pos} %"))
            except (ValueError, TypeError):
                pass

        if "battery" in payload:
            try:
                bat = self._payload_battery(payload["battery"])
                updates.append(("battery", bat, f"{bat} %"))
            except (ValueError, TypeError):
                pass

        if "linkquality" in payload:
            try:
                lq = int(payload["linkquality"])
                updates.append(("linkQuality", lq, f"{lq} / 255"))
            except (ValueError, TypeError):
                pass

        self._apply_updates(dev, updates)

    def _apply_updates(self, dev, updates):
        """
        Apply a list of state update tuples to an Indigo device in ONE server
        write. Each tuple is (key, value) or (key, value, uiValue).

        Deep review 07-12-2026, finding 65: the tuples used to go one call at
        a time, in list order, so a payload reached the server half applied
        (a light told ON at level 0 went on, then off) and every message cost
        one write, and one SQL Logger row, per state. Now the list is
        collapsed by state id, where the LAST value for a key wins as the
        handlers expect, and sent in one updateStatesOnServer call.

        clearErrorState=False rides on the batch as it did on every single
        write (DESIGN point 21). If the batch call itself raises, the states
        are written one at a time, so the once-per-key warning still names
        the state that failed.
        """
        collapsed = {}
        for item in updates:
            collapsed[item[0]] = (item[1], item[2] if len(item) > 2 else None)
        batch = []
        for key, (value, ui_value) in collapsed.items():
            entry = {"key": key, "value": value}
            if ui_value is not None:
                entry["uiValue"] = ui_value
            batch.append(entry)

        written = []
        if batch:
            try:
                dev.updateStatesOnServer(batch, clearErrorState=False)
                written = list(collapsed)
            except Exception:
                for entry in batch:
                    if self._write_one_state(dev, entry):
                        written.append(entry["key"])
        self._note_readings_heard(dev, written)
        if "onOffState" in written:
            try:
                self._member_on_off_written(dev)
            except Exception as e:
                self.exception_handler(e, log_failing_statement=True,
                                       context=f"groups of '{dev.name}'")

        # Mirror into Indigo's native attributes from this same write path, so
        # the custom state and the native one can never disagree (v2.1.0).
        try:
            if "battery" in collapsed:
                self._mirror_native_battery(dev, collapsed["battery"][0])
            if "power" in collapsed or "energy" in collapsed:
                self._mirror_native_energy(
                    dev,
                    collapsed["power"][0] if "power" in collapsed else None,
                    collapsed["energy"][0] if "energy" in collapsed else None)
        except Exception as e:
            self.exception_handler(e, log_failing_statement=True,
                                   context=f"native mirror for '{dev.name}'")

        if self.debug and batch:
            log(f"{dev.name}: updated {list(collapsed)}")

    def _note_readings_heard(self, dev, keys):
        """Remember which of this device's readings a report has written
        since the plugin started, so a comm restart never labels one 'Not
        reported yet' even where the host has dropped its display text (P4
        audit, N5). Only reading keys are kept."""
        readings = {key for key, _ in self._READING_STATES.get(dev.deviceTypeId, ())}
        heard = [(dev.id, key) for key in keys if key in readings]
        if heard:
            with self.maps_lock:
                self._readings_heard.update(heard)

    def _write_one_state(self, dev, entry):
        """One state on its own: the fallback when a batch write raised.
        True when the write went through."""
        key = entry["key"]
        try:
            if "uiValue" in entry:
                dev.updateStateOnServer(key, entry["value"], uiValue=entry["uiValue"],
                                        clearErrorState=False)
            else:
                dev.updateStateOnServer(key, entry["value"], clearErrorState=False)
            return True
        except Exception as e:
            # Always visible (v1.9.23): a swallowed write failure is
            # silent data loss — but only ONCE per (device, key) so a
            # persistently-failing state can't spam the log every payload.
            warn_key = (dev.id, key)
            if warn_key not in self._state_write_warned:
                self._state_write_warned.add(warn_key)
                log(f"{dev.name}: could not update state '{key}': {e} "
                    f"(further failures for this state logged at debug "
                    f"only)", level="WARNING")
            elif self.debug:
                log(f"{dev.name}: could not update '{key}': {e}", level="WARNING")
