#! /usr/bin/env python
# -*- coding: utf-8 -*-
# Filename:    z2m_actions.py
# Description: Every Indigo action callback — the actionControlXxx family (each device
#              class has its OWN action attribute) plus the Actions.xml handlers.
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

import json
import math

from z2m_helpers import _brightness_100_to_255, _kelvin_to_mireds
from z2m_secondary import CHANNEL_TYPE_ID, LIGHT_CHANNEL_TYPE_ID, LIGHT_KEYS

# A fade longer than an hour is a mistake, not a fade (v2.13.0).
FADE_MAX_SECONDS = 3600

# What Set Color Temperature sends, and its dialog accepts (Kelvin).
KELVIN_MIN = 1000
KELVIN_MAX = 10000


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


class ActionsMixin:
    """See the file header above."""

    # ── Action handlers ───────────────────────────────────────────────────────

    def actionControlDevice(self, action, dev):
        """Handle all plugin device actions.

        In Indigo 2025.x all plugin device actions are routed through actionControlDevice
        regardless of device class.  Forward dimmer-class devices (z2mLight, z2mCover) to
        actionControlDimmer so their SetBrightness / SetColorLevels / etc. are handled.
        """
        if dev.deviceTypeId in ("z2mLight", "z2mCover", "z2mGroupLight",
                                LIGHT_CHANNEL_TYPE_ID):
            self.actionControlDimmer(action, dev)
            return

        cmd    = action.deviceAction
        if (dev.deviceTypeId == "z2mGroupRelay"
                and cmd == indigo.kDeviceAction.RequestStatus):
            self._seed_group_state(dev, announce=True)
            return
        if dev.deviceTypeId == CHANNEL_TYPE_ID:
            self._channel_action(cmd, dev)
            return
        fname  = dev.pluginProps.get("friendly_name", "")
        prefix = self._device_prefix(dev)

        # Repeaters take no commands — their onOffState mirrors availability.
        # Publishing a /set used to log apparent success at a device that
        # ignores it (v1.9.23). Status requests are still allowed.
        if (dev.deviceTypeId == "z2mRepeater"
                and cmd != indigo.kDeviceAction.RequestStatus):
            log(f"{dev.name} is a repeater — it takes no on/off commands "
                f"(its state mirrors availability)", level="WARNING")
            return

        # Locks speak their own words, not ON/OFF (v1.10.0). With IsLockSubType
        # set, Indigo's Lock and Unlock arrive as kDeviceAction.Lock and Unlock;
        # On and Off (an older trigger or control page) still lock and unlock.
        # Locked is on, as in Indigo's own lock example.
        if dev.deviceTypeId == "z2mLock":
            key, lock_word, unlock_word = self._lock_words(dev)
            if cmd == indigo.kDeviceAction.Toggle:
                cmd = (indigo.kDeviceAction.Unlock if dev.onState
                       else indigo.kDeviceAction.Lock)
            if cmd in (indigo.kDeviceAction.Lock, indigo.kDeviceAction.TurnOn):
                self._publish_cmd(f"{prefix}/{fname}/set", {key: lock_word},
                                  dev, "lock")
            elif cmd in (indigo.kDeviceAction.Unlock, indigo.kDeviceAction.TurnOff):
                self._publish_cmd(f"{prefix}/{fname}/set", {key: unlock_word},
                                  dev, "unlock")
            elif cmd == indigo.kDeviceAction.RequestStatus:
                self._status_request(dev)
            else:
                log(f"Unhandled lock action {cmd} for {dev.name}", level="WARNING")
            return

        # A multi-channel switch with no plain state is switched through its
        # first channel (2.12.0); everything else keeps "state".
        key = self._relay_state_key(dev) if dev.deviceTypeId == "z2mRelay" else "state"
        self._switch_command(cmd, dev, prefix, fname, key)

    def _lock_words(self, dev):
        """(payload key, word that locks, word that unlocks) for a lock.

        Read from the lock's own expose: zigbee-herdsman-converters' e.lock()
        carries a binary state feature whose value_on and value_off are the
        words that lock takes, under its own property (state_<endpoint> on a
        lock with endpoints). Until zigbee2mqtt's device list has arrived the
        usual "state", "LOCK" and "UNLOCK" are used, as before.
        """
        return self._lock_words_for(dev.ownerProps)

    def _lock_words_for(self, props):
        """_lock_words from a device's props alone (see _relay_state_key_for)."""
        return self._lock_map_for(props)[:3]

    def _lock_map_for(self, props):
        """_lock_words_for, and fourth the key the bolt is reported under.

        Sending and reading both come from here, so a lock is always read from
        the lock that is commanded: lock_state_<endpoint> beside
        state_<endpoint>.
        """
        ieee = ((props or {}).get("ieee_address") or "").strip()
        entry = self.bridge_devices.get(ieee) if ieee else None
        exposes = (((entry or {}).get("definition") or {}).get("exposes")) or []
        for item in exposes:
            if not isinstance(item, dict) or item.get("type") != "lock":
                continue
            for feat in item.get("features") or []:
                if not (isinstance(feat, dict) and feat.get("type") == "binary"
                        and feat.get("name") == "state"):
                    continue
                key = feat.get("property") or "state"
                on, off = feat.get("value_on"), feat.get("value_off")
                if (isinstance(key, str) and isinstance(on, str) and on
                        and isinstance(off, str) and off):
                    return key, on, off, self._bolt_key(item, key)
        return "state", "LOCK", "UNLOCK", "lock_state"

    @staticmethod
    def _bolt_key(item, state_key):
        """The lock_state key of one lock expose: its own where it names one,
        otherwise the one that goes with its state key."""
        for feat in item.get("features") or []:
            if isinstance(feat, dict) and feat.get("name") == "lock_state":
                key = feat.get("property")
                if isinstance(key, str) and key:
                    return key
        if state_key.startswith("state_"):
            return f"lock_{state_key}"
        return "lock_state"

    def _switch_command(self, cmd, dev, prefix, fname, key):
        """On / off / toggle / status for one switch, under its own key."""
        if cmd == indigo.kDeviceAction.TurnOn:
            self._publish_cmd(f"{prefix}/{fname}/set", {key: "ON"}, dev, "on")
        elif cmd == indigo.kDeviceAction.TurnOff:
            self._publish_cmd(f"{prefix}/{fname}/set", {key: "OFF"}, dev, "off")
        elif cmd == indigo.kDeviceAction.Toggle:
            new_state = "OFF" if dev.onState else "ON"
            self._publish_cmd(f"{prefix}/{fname}/set", {key: new_state}, dev,
                              f"toggle -> {new_state.lower()}")
        elif cmd == indigo.kDeviceAction.RequestStatus:
            self._status_request(dev)
        else:
            log(f"Unhandled relay action {cmd} for {dev.name}", level="WARNING")

    def _channel_action(self, cmd, dev):
        """A further channel of a multi-channel switch (2.12.0).

        It has no zigbee2mqtt name of its own: commands go to its PARENT's
        name as state_<channel>. The parent is looked up each time rather than
        trusting the name copied at creation, which a rename in zigbee2mqtt
        would leave behind.
        """
        parent, endpoint = self._channel_parent(dev)
        if parent is None:
            return
        fname = parent.pluginProps.get("friendly_name", "")
        self._switch_command(cmd, dev, self._device_prefix(parent), fname,
                             f"state_{endpoint}")

    def _channel_parent(self, dev):
        """(the switch or dimmer, endpoint) a further channel belongs to,
        looked up now, or (None, None) after an ERROR saying nothing could be
        sent."""
        endpoint = (dev.ownerProps.get("channel_endpoint") or "").strip()
        try:
            parent = indigo.devices[int(dev.ownerProps.get("primary_device_id") or 0)]
        except (KeyError, TypeError, ValueError):
            parent = None
        if parent is None or not endpoint:
            what = "dimmer" if dev.deviceTypeId == LIGHT_CHANNEL_TYPE_ID else "switch"
            log(f"{dev.name}: cannot find the {what} this channel belongs to — "
                f"nothing sent", level="ERROR")
            return None, None
        return parent, endpoint

    def _light_out(self, dev, payload):
        """A light command under the keys this light uses: unchanged for an
        ordinary bulb, suffixed with the first channel on a multi-gang dimmer
        with no plain light (2.26.0), so {"state": "ON"} goes as
        {"state_l1": "ON"}. Keys such as transition are left alone."""
        suffix = self._light_suffix(dev)
        if not suffix:
            return payload
        return {(f"{key}{suffix}" if key in LIGHT_KEYS else key): value
                for key, value in payload.items()}

    def _light_channel_action(self, action, dev):
        """A further channel of a multi-gang dimmer (2.26.0).

        Like a switch channel it has no zigbee2mqtt name of its own: commands
        go to its parent's current name as state_<channel> and
        brightness_<channel>, the keys zigbee2mqtt documents for these.
        """
        cmd = action.deviceAction
        if cmd == indigo.kDeviceAction.RequestStatus:
            self._status_request(dev)
            return
        parent, endpoint = self._channel_parent(dev)
        if parent is None:
            return
        topic = (f"{self._device_prefix(parent)}/"
                 f"{parent.pluginProps.get('friendly_name', '')}/set")
        state_key, level_key = f"state_{endpoint}", f"brightness_{endpoint}"

        if cmd == indigo.kDimmerRelayAction.TurnOn:
            self._publish_cmd(topic, {state_key: "ON"}, dev, "on")
        elif cmd == indigo.kDimmerRelayAction.TurnOff:
            self._publish_cmd(topic, {state_key: "OFF"}, dev, "off")
        elif cmd == indigo.kDimmerRelayAction.Toggle:
            new_state = "OFF" if dev.onState else "ON"
            self._publish_cmd(topic, {state_key: new_state}, dev,
                              f"toggle -> {new_state.lower()}")
        elif cmd == indigo.kDimmerRelayAction.SetBrightness:
            level = max(0, min(100, int(action.actionValue)))
            self._publish_cmd(topic, {level_key: _brightness_100_to_255(level),
                                      state_key: "ON" if level > 0 else "OFF"},
                              dev, f"set brightness to {level}%")
        elif cmd in (indigo.kDimmerRelayAction.BrightenBy,
                     indigo.kDimmerRelayAction.DimBy):
            delta = int(action.actionValue)
            if cmd == indigo.kDimmerRelayAction.BrightenBy:
                level, verb = min(100, dev.brightness + delta), "brighten"
            else:
                level, verb = max(0, dev.brightness - delta), "dim"
            self._publish_cmd(topic, {level_key: _brightness_100_to_255(level),
                                      state_key: "ON" if level > 0 else "OFF"},
                              dev, f"{verb} by {delta}% -> {level}%")
        else:
            log(f"{dev.name}: a dimmer channel has no colour of its own, so "
                f"action {cmd} was not sent", level="WARNING")

    def _status_request(self, dev):
        """Send Status Request and Refresh Device State, whichever route Indigo
        takes (the device's own class, the universal action or the plugin's
        own action), so every route follows one rule (deep review 07-12-2026,
        U3).

        A /get, which reads: nothing is ever set. It asks only for what
        zigbee2mqtt can read from the device (finding 74), a channel through
        its switch's current name, and says 'sent' only when the request went
        (78). A group has no state of its own: it is worked out from its
        members instead (design point 32).
        """
        if dev.deviceTypeId in ("z2mGroupLight", "z2mGroupRelay"):
            self._seed_group_state(dev, announce=True)
            return
        if dev.deviceTypeId in (CHANNEL_TYPE_ID, LIGHT_CHANNEL_TYPE_ID):
            parent, endpoint = self._channel_parent(dev)
            if parent is None:
                return
            fname   = parent.pluginProps.get("friendly_name", "")
            prefix  = self._device_prefix(parent)
            payload = {f"state_{endpoint}": ""}
            if dev.deviceTypeId == LIGHT_CHANNEL_TYPE_ID:
                payload[f"brightness_{endpoint}"] = ""
        else:
            fname   = dev.pluginProps.get("friendly_name", "")
            prefix  = self._device_prefix(dev)
            payload = self._status_payload(dev)
        if not payload:
            log_activity(self, f"{dev.name}: zigbee2mqtt cannot read anything from this "
                               f"device, which sends its readings by itself, so no "
                               f"status request was sent")
            return
        if not self.mqtt_connected:
            log_activity(self, f"{dev.name}: status request not sent - not connected "
                               f"to the MQTT broker")
            return
        # Activity, not an action on the house: a /get asks zigbee2mqtt to
        # read the device and publish what it hears.
        if self._publish(f"{prefix}/{fname}/get", payload):
            log_activity(self, f'sent "{dev.name}" status request')
        else:
            log_activity(self, f"{dev.name}: status request not sent - the MQTT "
                               f"broker did not take it")

    def _status_payload(self, dev):
        """What a status request asks a device for (see _status_request).

        A light, a valve, a switch, a blind and a lock are asked for their own
        state as before (a valve for its own setpoint key). Anything else is
        asked for every reading zigbee2mqtt says it can read, which may be
        none; before the device list has arrived it is asked as before.
        """
        props   = dict(dev.pluginProps)
        type_id = dev.deviceTypeId
        if type_id in ("z2mLight", "z2mThermostat"):
            return self._get_payload(type_id, props)
        if type_id == "z2mRelay":
            return {self._relay_state_key(dev): ""}
        if type_id == "z2mLock":
            return {self._lock_words(dev)[0]: ""}
        if type_id == "z2mCover":
            return {"state": ""}
        readable = self._readable_keys(props)
        if readable is None:
            return {"state": ""}
        return {key: "" for key in readable}

    def actionControlDimmer(self, action, dev):
        """Handle dimmer-class device actions (z2mLight, z2mCover and, from
        v2.14.0, z2mGroupLight — a group takes the same /set as a bulb)."""
        cmd    = action.deviceAction
        # action.deviceAction is a kDeviceAction; kDimmerRelayAction has no
        # RequestStatus (2.17.1 — it raised AttributeError on every action).
        # A light's status request reached "Unhandled dimmer action" until the
        # deep review of 07-12-2026; a group is still seeded from its members.
        if cmd == indigo.kDeviceAction.RequestStatus:
            self._status_request(dev)
            return
        if dev.deviceTypeId == LIGHT_CHANNEL_TYPE_ID:
            self._light_channel_action(action, dev)
            return
        fname  = dev.pluginProps.get("friendly_name", "")
        prefix = self._device_prefix(dev)
        is_cover = (dev.deviceTypeId == "z2mCover")
        # A multi-gang dimmer's own commands go to its first channel (2.26.0).
        out = (lambda payload: payload) if is_cover else \
            (lambda payload: self._light_out(dev, payload))

        if cmd == indigo.kDimmerRelayAction.TurnOn:
            if is_cover:
                self._publish_cmd(f"{prefix}/{fname}/set", {"state": "OPEN"}, dev, "open")
            else:
                self._publish_cmd(f"{prefix}/{fname}/set", out({"state": "ON"}), dev, "on")

        elif cmd == indigo.kDimmerRelayAction.TurnOff:
            if is_cover:
                self._publish_cmd(f"{prefix}/{fname}/set", {"state": "CLOSE"}, dev, "close")
            else:
                self._publish_cmd(f"{prefix}/{fname}/set", out({"state": "OFF"}), dev, "off")

        elif cmd == indigo.kDimmerRelayAction.Toggle:
            if is_cover:
                new_state = "CLOSE" if dev.onState else "OPEN"
            else:
                new_state = "OFF" if dev.onState else "ON"
            self._publish_cmd(f"{prefix}/{fname}/set", out({"state": new_state}), dev,
                              f"toggle -> {new_state.lower()}")

        elif cmd == indigo.kDimmerRelayAction.SetBrightness:
            level = action.actionValue  # 0-100
            if is_cover:
                self._publish_cmd(f"{prefix}/{fname}/set", {"position": level}, dev,
                                  f"set position to {level}%")
            else:
                brightness = _brightness_100_to_255(level)
                payload = {"brightness": brightness, "state": "ON" if level > 0 else "OFF"}
                self._publish_cmd(f"{prefix}/{fname}/set", out(payload), dev,
                                  f"set brightness to {level}%")

        elif cmd in (indigo.kDimmerRelayAction.BrightenBy, indigo.kDimmerRelayAction.DimBy):
            current = dev.brightness
            delta   = action.actionValue
            if cmd == indigo.kDimmerRelayAction.BrightenBy:
                new_level = min(100, current + delta)
            else:
                new_level = max(0, current - delta)
            if is_cover:
                verb = "open" if cmd == indigo.kDimmerRelayAction.BrightenBy else "close"
                self._publish_cmd(f"{prefix}/{fname}/set", {"position": new_level}, dev,
                                  f"{verb} by {delta}% -> {new_level}%")
            else:
                brightness = _brightness_100_to_255(new_level)
                payload = {"brightness": brightness, "state": "ON" if new_level > 0 else "OFF"}
                verb = "brighten" if cmd == indigo.kDimmerRelayAction.BrightenBy else "dim"
                self._publish_cmd(f"{prefix}/{fname}/set", out(payload), dev,
                                  f"{verb} by {delta}% -> {new_level}%")

        elif cmd == indigo.kDimmerRelayAction.SetColorLevels:
            # Only applicable to z2mLight
            if is_cover:
                log(f"{dev.name}: SetColorLevels not applicable to cover", level="WARNING")
                return
            color_vals = action.actionValue
            if "whiteTemperature" in color_vals:
                kelvin = int(color_vals["whiteTemperature"])
                kelvin = max(1000, min(10000, kelvin))
                mireds = _kelvin_to_mireds(kelvin)
                if self._publish_cmd(f"{prefix}/{fname}/set",
                                     out({"color_temp": mireds, "state": "ON"}), dev,
                                     f"set color temp to {kelvin}K"):
                    self._note_kelvin_sent(dev, mireds, kelvin)
            elif all(k in color_vals for k in ("redLevel", "greenLevel", "blueLevel")):
                r = int(round(float(color_vals["redLevel"])   / 100.0 * 255))
                g = int(round(float(color_vals["greenLevel"]) / 100.0 * 255))
                b = int(round(float(color_vals["blueLevel"])  / 100.0 * 255))
                self._publish_cmd(f"{prefix}/{fname}/set",
                                  out({"color": {"r": r, "g": g, "b": b}, "state": "ON"}), dev,
                                  f"set color RGB ({r}, {g}, {b})")
            else:
                log(f"{dev.name}: SetColorLevels — no actionable channels in {list(color_vals.keys())}", level="WARNING")

        else:
            log(f"Unhandled dimmer action {cmd} for {dev.name}", level="WARNING")

    def actionControlUniversal(self, action, dev):
        # Indigo's universal-action callback is actionControlUniversal (confirmed
        # against all SDK device examples) — NOT actionControlUniversalDevices, which
        # Indigo never calls (the old name left this handler dead; everyday Send Status
        # Request still worked because the class-specific handlers also service it).
        cmd = action.deviceAction

        if cmd in (indigo.kUniversalAction.RequestStatus,
                   indigo.kUniversalAction.EnergyUpdate):
            # One rule with the class route (U3): a channel through its switch,
            # a two-gang switch by its first channel, a group from its members
            # (2.17.1). An energy update re-asks rather than invents a value.
            self._status_request(dev)
        elif cmd == indigo.kUniversalAction.EnergyReset:
            # The kWh counter lives on the Zigbee device and cannot be reset
            # from here, so rebase Indigo's accumulator against the current
            # raw reading instead.  Writing accumEnergyTotal to 0.0 on its own
            # would be undone by the next payload.
            # A zero the device never sent is no reading to count from: the
            # next payload would show its whole lifetime total as use since
            # the reset (deep review 07-12-2026, finding 86).
            raw = (self._coerce_meter_value(dev.states.get("energy"))
                   if self._reading_reported(dev, "energy") else None)
            if raw is None:
                log(f"{dev.name}: cannot reset the energy total — no energy "
                    f"reading has arrived from zigbee2mqtt yet", level="WARNING")
                return
            self._set_energy_offset(dev, raw)
            self._write_native_state(dev, "accumEnergyTotal", 0.0, "0.000 kWh",
                                     just_enabled=False)
            log(f"{dev.name}: energy total reset — Indigo now counts from the "
                f"device's current {raw:.3f} kWh reading")
        else:
            log(f"Unhandled universal action {cmd} for {dev.name}", level="WARNING")

    def actionControlSensor(self, action, dev):
        """Handle sensor-class device actions.

        z2m sensors are read-only — the network does not accept commands back
        to them — so the only meaningful action is RequestStatus: a /get that
        asks zigbee2mqtt to read the device now, for whatever it can read
        (often nothing: most sensors send their readings by themselves, and a
        battery sensor is usually asleep). Implementing this method silences the
        'plugin does not define method actionControlSensor' error that
        Indigo logs whenever any Send Status Request (or similar) action
        is fired against a z2m sensor device.

        NOTE: SensorAction uses .sensorAction (NOT .deviceAction — that
        attribute only exists on DeviceAction / DimmerAction). Confirmed
        25-05-2026: passing action.deviceAction raises
        "'SensorAction' object has no attribute 'deviceAction'".
        """
        cmd = action.sensorAction

        if cmd == indigo.kSensorAction.RequestStatus:
            self._status_request(dev)
        else:
            log(f"Unhandled sensor action {cmd} for {dev.name} "
                f"(sensors are read-only)", level="WARNING")

    def actionControlThermostat(self, action, dev):
        """Handle thermostat-class device actions for z2mThermostat (v1.10.0).

        NOTE: thermostat actions arrive via action.thermostatAction (each device
        class has its OWN action attribute — .deviceAction raises here).
        Setpoints publish the z2m key stored in the device's setpoint_key prop
        (current_heating_setpoint by default; some TRVs use occupied_).

        Cool, the cool setpoint and Indigo's two fan modes are sent only where
        the device's own definition lists them (z2m_climate.py, v2.25.0);
        heat, auto and off go as they always did.
        """
        cmd    = action.thermostatAction
        fname  = dev.pluginProps.get("friendly_name", "")
        prefix = self._device_prefix(dev)
        sp_key = dev.pluginProps.get("setpoint_key", "current_heating_setpoint")

        def _current_setpoint():
            """The setpoint the valve last reported, or None when it has not
            reported a real one (absent, 0, not a number). A step from a
            made-up 0 sent about 1 degree (deep review 07-12-2026, 75)."""
            try:
                sp = float(dev.states.get("setpointHeat"))
            except (TypeError, ValueError):
                return None
            return sp if math.isfinite(sp) and sp > 0 else None

        if cmd == indigo.kThermostatAction.SetHeatSetpoint:
            try:
                sp = round(float(action.actionValue), 1)
            except (TypeError, ValueError):
                log(f"{dev.name}: invalid heat setpoint value", level="ERROR")
                return
            self._publish_cmd(f"{prefix}/{fname}/set", {sp_key: sp}, dev,
                              f"set heat setpoint to {sp}")
        elif cmd in (indigo.kThermostatAction.IncreaseHeatSetpoint,
                     indigo.kThermostatAction.DecreaseHeatSetpoint):
            try:
                delta = float(action.actionValue)
            except (TypeError, ValueError):
                delta = 1.0
            if cmd == indigo.kThermostatAction.DecreaseHeatSetpoint:
                delta = -delta
            current = _current_setpoint()
            if current is None:
                self._no_setpoint_to_step(dev)
                return
            self._setpoint_step_warned.discard(dev.id)
            sp = round(current + delta, 1)
            self._publish_cmd(f"{prefix}/{fname}/set", {sp_key: sp}, dev,
                              f"set heat setpoint to {sp}")
        elif cmd == indigo.kThermostatAction.SetHvacMode:
            mode_map = {}
            try:
                mode_map = {indigo.kHvacMode.Heat:     "heat",
                            indigo.kHvacMode.HeatCool: "auto",
                            indigo.kHvacMode.Off:      "off"}
            except Exception:
                pass
            z2m_mode = mode_map.get(action.actionMode)
            try:
                wants_cool = action.actionMode == indigo.kHvacMode.Cool
            except Exception:
                wants_cool = False
            if z2m_mode:
                self._publish_cmd(f"{prefix}/{fname}/set",
                                  {"system_mode": z2m_mode}, dev,
                                  f"set mode {z2m_mode}")
            elif wants_cool and self._thermostat_cool_mode(
                    dev, f"{prefix}/{fname}/set"):
                pass    # sent, or refused with its own reason
            else:
                modes = ("heat/cool/auto/off" if self._thermostat_can_cool(dev)
                         else "heat/auto/off")
                log(f"{dev.name}: HVAC mode {action.actionMode} not supported "
                    f"({modes} only)", level="WARNING")
        elif cmd in (indigo.kThermostatAction.SetCoolSetpoint,
                     indigo.kThermostatAction.IncreaseCoolSetpoint,
                     indigo.kThermostatAction.DecreaseCoolSetpoint):
            self._thermostat_cool_setpoint(action, dev, f"{prefix}/{fname}/set")
        elif cmd == indigo.kThermostatAction.SetFanMode:
            self._thermostat_fan_mode(action, dev, f"{prefix}/{fname}/set")
        elif cmd in (indigo.kThermostatAction.RequestStatusAll,
                     indigo.kThermostatAction.RequestTemperatures,
                     indigo.kThermostatAction.RequestSetpoints,
                     indigo.kThermostatAction.RequestMode):
            self._status_request(dev)
        else:
            log(f"Unhandled thermostat action {cmd} for {dev.name}",
                level="WARNING")

    def _no_setpoint_to_step(self, dev):
        """Increase or Decrease Heat Setpoint on a valve that has reported no
        setpoint: nothing is sent. Said once on the Event Log per valve until a
        step finds a setpoint, then in the plugin's activity log (75)."""
        if dev.id in self._setpoint_step_warned:
            log_activity(self, f"{dev.name}: still no heat setpoint reported, so the "
                               f"step up or down was not sent")
            return
        self._setpoint_step_warned.add(dev.id)
        log(f"{dev.name}: has not reported a heat setpoint yet, so there is nothing "
            f"to step up or down from - nothing was sent. Use Set Heat Setpoint to "
            f"give it one.", level="WARNING")

    @staticmethod
    def _whole_number(raw):
        """An int from a typed action's field, or None when it is not one.

        The typed actions and their dialogs both read their numbers through
        this, so a dialog refuses exactly what its action could not use.
        """
        if isinstance(raw, bool):
            return None
        try:
            return int(str(raw).strip())
        except (TypeError, ValueError):
            pass
        # 50.0 and "50.0" are whole numbers too, and a script may hand either
        # over (P2 audit N2). A fraction, nan and inf are still refused.
        try:
            number = float(str(raw).strip())
        except (TypeError, ValueError):
            return None
        if not math.isfinite(number) or number != int(number):
            return None
        return int(number)

    def action_set_color_temperature(self, action, dev=None, callerWaitingForResult=None):
        """Action: set light color temperature in Kelvin."""
        if dev is None:
            dev = indigo.devices[action.deviceId]
        if not (dev.pluginProps.get("has_color_temp", False) or dev.supportsWhiteTemperature):
            log(f"{dev.name}: color temperature not supported", level="WARNING")
            return
        raw    = action.props.get("kelvin", 2700)
        kelvin = self._whole_number(raw)
        if kelvin is None:
            log(f"{dev.name}: Set Color Temperature needs a whole number of Kelvin, "
                f"not {raw!r} — nothing sent", level="ERROR")
            return
        # An action saved before its dialog checked the value: keep it in range.
        kelvin = max(KELVIN_MIN, min(KELVIN_MAX, kelvin))
        fname  = dev.pluginProps.get("friendly_name", "")
        prefix = self._device_prefix(dev)
        mireds = _kelvin_to_mireds(kelvin)
        if self._publish_cmd(f"{prefix}/{fname}/set",
                             self._light_out(dev, {"color_temp": mireds, "state": "ON"}),
                             dev, f"set color temp to {kelvin}K"):
            self._note_kelvin_sent(dev, mireds, kelvin)

    def _note_kelvin_sent(self, dev, mireds, kelvin):
        """Remember the white temperature just sent to a light (2.27.0).

        zigbee2mqtt works in mireds, a whole number, so 2050 K goes as 488
        and 488 comes back as 2049 K. Until 2.27.0 the light then read 1 to
        3 K off what was set (81 of the 91 settings from 2000 to 6500 K in
        steps of 50), and a script or app that compared the two saw a
        change that never happened. See _shown_kelvin."""
        self._kelvin_sent[dev.id] = (int(mireds), int(kelvin))

    def action_set_brightness(self, action, dev=None, callerWaitingForResult=None):
        """Action: set brightness (light) or position (cover) 0-100."""
        if dev is None:
            dev = indigo.devices[action.deviceId]
        raw   = action.props.get("brightness", 100)
        level = self._whole_number(raw)
        if level is None:
            log(f"{dev.name}: Set Brightness / Position needs a whole number from "
                f"0 to 100, not {raw!r} — nothing sent", level="ERROR")
            return
        level  = max(0, min(100, level))
        fname  = dev.pluginProps.get("friendly_name", "")
        prefix = self._device_prefix(dev)
        if dev.deviceTypeId == "z2mCover":
            self._publish_cmd(f"{prefix}/{fname}/set", {"position": level}, dev,
                              f"set position to {level}%")
        else:
            brightness = _brightness_100_to_255(level)
            self._publish_cmd(f"{prefix}/{fname}/set",
                              self._light_out(dev, {"brightness": brightness,
                                                    "state": "ON" if level > 0 else "OFF"}),
                              dev, f"set brightness to {level}%")

    def action_stop_cover(self, action, dev=None, callerWaitingForResult=None):
        """Action: stop a blind wherever it is (v2.13.0)."""
        if dev is None:
            dev = indigo.devices[action.deviceId]
        fname  = dev.pluginProps.get("friendly_name", "")
        prefix = self._device_prefix(dev)
        self._publish_cmd(f"{prefix}/{fname}/set", {"state": "STOP"}, dev, "stop")

    @staticmethod
    def _fade_values(props):
        """(brightness 0-100, seconds) from an action's props, or None."""
        try:
            level = float(str(props.get("brightness", "")).strip())
            seconds = float(str(props.get("seconds", "")).strip())
        except (TypeError, ValueError):
            return None
        if not (0 <= level <= 100) or not (0 <= seconds <= FADE_MAX_SECONDS):
            return None
        return int(round(level)), (int(seconds) if seconds == int(seconds) else seconds)

    def action_fade_light(self, action, dev=None, callerWaitingForResult=None):
        """Action: change a light's brightness gradually (v2.13.0).

        zigbee2mqtt passes `transition` (seconds) to the bulb, which does the
        fading itself, so there is no stepping from here. 0% fades it off.
        """
        if dev is None:
            dev = indigo.devices[action.deviceId]
        values = self._fade_values(action.props)
        if values is None:
            log(f"{dev.name}: Fade Light needs a brightness from 0 to 100 and "
                f"seconds from 0 to {FADE_MAX_SECONDS} — nothing sent",
                level="ERROR")
            return
        level, seconds = values
        if level == 0:
            payload = {"state": "OFF", "transition": seconds}
        else:
            payload = {"state": "ON", "brightness": _brightness_100_to_255(level),
                       "transition": seconds}
        fname  = dev.pluginProps.get("friendly_name", "")
        prefix = self._device_prefix(dev)
        self._publish_cmd(f"{prefix}/{fname}/set", self._light_out(dev, payload), dev,
                          f"fade to {level}% over {seconds}s")

    def action_set_cover_position(self, action, dev=None, callerWaitingForResult=None):
        """Action: set cover position 0-100."""
        if dev is None:
            dev = indigo.devices[action.deviceId]
        raw      = action.props.get("position", 50)
        position = self._whole_number(raw)
        if position is None:
            log(f"{dev.name}: Set Cover Position needs a whole number from 0 to 100, "
                f"not {raw!r} — nothing sent", level="ERROR")
            return
        position = max(0, min(100, position))
        fname    = dev.pluginProps.get("friendly_name", "")
        prefix   = self._device_prefix(dev)
        self._publish_cmd(f"{prefix}/{fname}/set", {"position": position}, dev,
                          f"set position to {position}%")

    def action_refresh_state(self, action, dev=None, callerWaitingForResult=None):
        """Action: Refresh Device State, the same as Send Status Request."""
        if dev is None:
            dev = indigo.devices[action.deviceId]
        self._status_request(dev)

    def action_publish_custom(self, action, dev=None, callerWaitingForResult=None):
        """Action: publish a user-supplied JSON payload to this device's /set
        topic (v1.10.0) — the escape hatch for device options the typed actions
        don't cover (sensitivity, LED modes, calibration, child lock...). Uses
        z2m's snake_case property names, e.g. {"motion_sensitivity": "high"}."""
        if dev is None:
            dev = indigo.devices[action.deviceId]
        raw = (action.props.get("json_payload") or "").strip()
        try:
            payload = json.loads(raw)
            if not isinstance(payload, dict):
                raise ValueError("payload must be a JSON object")
        except (ValueError, TypeError) as e:
            log(f"{dev.name}: custom payload is not valid JSON ({e}): {raw!r}",
                level="ERROR")
            return
        fname  = dev.pluginProps.get("friendly_name", "")
        prefix = self._device_prefix(dev)
        self._publish_cmd(f"{prefix}/{fname}/set", payload, dev,
                          f"custom payload {payload}")

    def validateActionConfigUi(self, valuesDict, typeId, deviceId):
        """Validate action dialogs at save time (v1.10.0 — the custom-publish
        JSON gets checked here instead of failing at run time)."""
        errors = indigo.Dict()
        # The typed actions' numbers, with the bounds each action applies.
        for type_id, field, low, high, words in (
                ("setColorTemperature", "kelvin", KELVIN_MIN, KELVIN_MAX,
                 "a whole number of Kelvin"),
                ("setBrightness", "brightness", 0, 100, "a whole number"),
                ("setCoverPosition", "position", 0, 100, "a whole number")):
            if typeId != type_id:
                continue
            value = self._whole_number(valuesDict.get(field))
            if value is None or not low <= value <= high:
                errors[field] = f"Must be {words} from {low} to {high}."
        if typeId == "fadeLight" and self._fade_values(valuesDict) is None:
            errors["brightness"] = "Brightness must be a number from 0 to 100."
            errors["seconds"] = f"Seconds must be a number from 0 to {FADE_MAX_SECONDS}."
        if typeId in ("recallScene", "storeScene", "removeScene"):
            self._validate_scene_action(valuesDict, typeId, errors)
        if typeId in ("backupBridge", "checkRouters", "restartBridge", "networkMap"):
            choice = str(valuesDict.get("bridge") or "")
            if choice in ("", "none") or (choice == "all" and typeId == "restartBridge"):
                errors["bridge"] = "Choose a zigbee2mqtt."
        # v2.22.0: pairing, the log level and the device commands.
        if typeId in ("enableZigbeePairing", "disableZigbeePairing"):
            self._validate_pairing_action(valuesDict, typeId, errors)
        if typeId == "setLogLevel":
            self._validate_log_level_action(valuesDict, errors)
        self._validate_device_command_action(valuesDict, typeId, deviceId, errors)
        # v2.23.0: the feature and its value, against zigbee2mqtt's definition.
        if typeId == "setDeviceFeature":
            self._validate_set_feature_action(valuesDict, deviceId, errors)
        # v2.24.0: held reporting figures, and a change of device type.
        if typeId == "holdReporting":
            self._validate_hold_reporting_action(valuesDict, deviceId, errors)
        if typeId == "reapplyReporting":
            self._validate_reapply_reporting_action(valuesDict, errors)
        if typeId == "changeDeviceType":
            self._validate_change_type_action(valuesDict, deviceId, errors)
        # v2.25.0: the zigbee2mqtt device that takes a failed one's place.
        if typeId == "replaceDevice":
            self._validate_replace_action(valuesDict, deviceId, errors)
        # v2.25.0: a preset the thermostat itself lists.
        if typeId == "setThermostatPreset":
            self._validate_thermostat_preset_action(valuesDict, deviceId, errors)
        # v2.25.0: one of zigbee2mqtt's own options for the device.
        if typeId == "setDeviceOption":
            self._validate_device_option_action(valuesDict, deviceId, errors)
        if typeId == "publishCustom":
            raw = (valuesDict.get("json_payload") or "").strip()
            try:
                parsed = json.loads(raw)
                if not isinstance(parsed, dict):
                    raise ValueError("must be a JSON object, e.g. {\"key\": \"value\"}")
            except (ValueError, TypeError) as e:
                errors["json_payload"] = f"Not a valid JSON object: {e}"
        return (len(errors) == 0), valuesDict, errors
