#! /usr/bin/env python
# -*- coding: utf-8 -*-
# Filename:    z2m_device_states.py
# Description: Device state declaration and the dynamic-state machinery: which states a
#              device type gets, the sanitiser and type inference behind captured
#              payload fields, and getDeviceStateList.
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

from z2m_constants import (
    NEW_DEVICE_WINDOW, NOT_REPORTED_UI,
    _BUTTON_ACTION_VALUES, _RESERVED_STATE_NAMES, _handled_keys_for,
)
from z2m_helpers import _format_last_seen
from z2m_groups import is_group
from z2m_replace_marks import is_replaced
from z2m_secondary import is_secondary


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
    return z2m_helpers.log_activity(*args, **kwargs)


class DeviceStatesMixin:
    """See the file header above."""


    # Expected displayStateId per device type — must match <UiDisplayStateId> in
    # Devices.xml.  Used by deviceStartComm to retroactively repair the cached
    # displayStateId on devices created before the XML value was changed.
    _EXPECTED_DISPLAY_STATE = {
        "z2mButton":            "lastAction",
        "z2mTemperatureSensor": "temperature",
        "z2mSoilSensor":        "soilMoisture",
    }

    # Default custom states for every device type.
    # Key   = state id as declared in Devices.xml
    # Value = safe initial value (correct Python type for the ValueType)
    # Native states (onOffState, brightnessLevel, sensorValue) are NOT listed —
    # Indigo owns those and they're always present.
    #
    # BOOK-KEEPING states only (deep review 07-12-2026, findings 79, 86, 87,
    # 123, 153, 163). What a device MEASURES is in _READING_STATES below and
    # is never seeded: a seeded 0 for a battery, a temperature or a meter
    # reads as a flat cell, a frozen room or an idle plug, and the plugin's
    # own readers took it for one. lastAction and lastButton are not seeded
    # either: the first is a List, which holds no "" option and registers
    # itself, and the second is an Integer that was being handed "".
    _DEVICE_STATE_DEFAULTS = {
        "z2mLight": [
            ("colorMode",    ""),
            ("availability", ""),
            ("linkQuality",  0),
        ],
        "z2mGroupLight": [
            ("colorMode",    ""),
            ("colorTemp",    0),
            ("availability", ""),
            ("memberCount",  0),
            ("members",      ""),
            ("scenes",       ""),
        ],
        "z2mGroupRelay": [
            ("availability", ""),
            ("memberCount",  0),
            ("members",      ""),
            ("scenes",       ""),
        ],
        "z2mRelay": [
            ("availability", ""),
            ("linkQuality",  0),
        ],
        "z2mContactSensor": [
            ("availability", ""),
            ("linkQuality",  0),
        ],
        "z2mOccupancySensor": [
            ("availability", ""),
            ("linkQuality",  0),
        ],
        "z2mWaterLeakSensor": [
            ("availability", ""),
            ("linkQuality",  0),
        ],
        "z2mTemperatureSensor": [
            ("availability", ""),
            ("linkQuality",  0),
        ],
        "z2mSoilSensor": [
            ("availability", ""),
            ("linkQuality",  0),
        ],
        "z2mCover": [
            ("coverState",   ""),
            ("availability", ""),
            ("linkQuality",  0),
        ],
        "z2mButton": [
            ("pressCount",   0),
            ("availability", ""),
            ("linkQuality",  0),
        ],
        "z2mLock": [
            ("lockState",    ""),
            ("availability", ""),
            ("linkQuality",  0),
        ],
        "z2mThermostat": [
            ("runningState", ""),
            ("availability", ""),
            ("linkQuality",  0),
        ],
        "z2mSensor": [
            ("availability", ""),
            ("linkQuality",  0),
        ],
        "z2mRepeater": [
            ("availability", ""),
            ("linkQuality",  0),
        ],
        "z2mCoordinator": [
            ("status",          "unknown"),
            ("version",         ""),
            ("coordinator",     ""),
            ("permitJoin",      False),
            ("permitJoinEnd",   ""),
            ("networkChannel",  0),
            ("panId",           0),
            ("extendedPanId",   ""),
            ("deviceCount",     0),
            ("restartRequired", False),
            ("logLevel",        ""),
            ("lastUpdate",      ""),
        ],
    }

    # What each device type MEASURES, with the zero of its declared type.
    # Never written as a bare value before the device has sent one: where
    # Indigo already holds its own zero for the state, the zero is given the
    # display text NOT_REPORTED_UI (see _label_unreported_readings), and where
    # the state does not exist yet it is left to appear with its first report.
    # A number is labelled on any device, because every real write of one
    # carries display text. A true/false reading is written without display
    # text, so it can be labelled only on a device made a moment ago.
    _READING_STATES = {
        "z2mLight":             [("colorTemp", 0)],
        "z2mRelay":             [("power", 0.0), ("energy", 0.0)],
        "z2mContactSensor":     [("contact", False), ("battery", 0)],
        "z2mOccupancySensor":   [("motion", False), ("occupancy", False),
                                 ("presence", False), ("illuminance", 0.0),
                                 ("temperature", 0.0), ("humidity", 0.0),
                                 ("battery", 0)],
        "z2mWaterLeakSensor":   [("waterLeak", False), ("temperature", 0.0),
                                 ("battery", 0)],
        "z2mTemperatureSensor": [("temperature", 0.0), ("humidity", 0.0),
                                 ("pressure", 0.0), ("illuminance", 0.0),
                                 ("battery", 0)],
        "z2mSoilSensor":        [("soilMoisture", 0.0), ("temperature", 0.0),
                                 ("humidity", 0.0), ("illuminance", 0.0),
                                 ("battery", 0)],
        "z2mCover":             [("tiltAngle", 0)],
        "z2mButton":            [("battery", 0)],
        "z2mLock":              [("battery", 0)],
        "z2mThermostat":        [("battery", 0)],
        "z2mSensor":            [("temperature", 0.0), ("humidity", 0.0),
                                 ("contact", False), ("motion", False),
                                 ("waterLeak", False), ("smoke", False),
                                 ("battery", 0), ("pressure", 0.0),
                                 ("illuminance", 0.0)],
    }

    # Map of state-id -> (capability flag(s) that must be true for the state to be
    # pre-initialised).  None means "always init for this device type" (universal
    # states like availability/linkQuality).  Used to filter _DEVICE_STATE_DEFAULTS
    # so unsupported entities don't appear in the Custom States panel.
    _STATE_CAPABILITY_GATE = {
        "z2mLight":            {"colorMode": "has_color", "colorTemp": "has_color_temp"},
        # voltage/current are not detected (_detect_relay_capabilities sets only
        # has_power/has_energy), not declared in Devices.xml, and not written by
        # _process_relay_state — so no gate for them (the old has_voltage/has_current
        # entries were dead).
        "z2mRelay":            {"power": "has_power", "energy": "has_energy"},
        "z2mContactSensor":    {"battery": "has_battery"},
        "z2mCover":            {"tiltAngle": "has_tilt"},
        "z2mButton":           {"battery": "has_battery"},
        "z2mLock":             {"battery": "has_battery"},
        "z2mThermostat":       {"battery": "has_battery"},
        "z2mOccupancySensor":  {"occupancy": "has_pir", "presence": "has_presence",
                                "illuminance": "has_illuminance",
                                "temperature": "has_temperature",
                                "humidity": "has_humidity",
                                "battery": "has_battery"},
        "z2mWaterLeakSensor":  {"battery": "has_battery", "temperature": "has_temperature"},
        "z2mTemperatureSensor": {"temperature": "has_temperature",
                                 "humidity": "has_humidity",
                                 "pressure": "has_pressure",
                                 "illuminance": "has_illuminance",
                                 "battery": "has_battery"},
        "z2mSoilSensor":       {"soilMoisture": "has_soil_moisture",
                                "temperature": "has_temperature",
                                "humidity": "has_humidity",
                                "illuminance": "has_illuminance",
                                "battery": "has_battery"},
        "z2mSensor":           {"temperature": "has_temperature",
                                "humidity": "has_humidity",
                                "contact": "has_contact",
                                "motion": "has_occupancy",
                                "waterLeak": "has_water_leak",
                                "smoke": "has_smoke",
                                "pressure": "has_pressure",
                                "illuminance": "has_illuminance",
                                "battery": "has_battery"},
    }

    @staticmethod
    def _is_mains_powered(props):
        """True only when zigbee2mqtt has SAID the device runs on mains.

        Absent or unrecognised means UNKNOWN, and unknown must not be treated
        as mains — suppressing the battery state on a device that does have a
        cell would hide a genuinely flat one, which is the costlier mistake of
        the two.  So this returns False unless the answer is explicit.

        A device zigbee2mqtt lists a battery reading for (has_battery) has a
        cell, whatever it says about its power source: the Third Reality
        3RTHS24BZ runs on two AAA cells and reports "Mains (single phase)"
        (v2.20.4).  The reading list comes from zigbee2mqtt's definition of
        the model; the power source is the device's own word.
        """
        if str(props.get("has_battery", "")).strip().lower() in ("true", "1"):
            return False
        source = str(props.get("power_source") or "").strip().lower()
        return source.startswith("mains")

    def _ensure_device_states(self, dev):
        """Initialise the book-keeping states this device type carries.

        Guards against a state added to Devices.xml after a device was made
        (a write to a state the device does not hold is refused). Readings
        are not written here, whatever the capability flags say: see
        _READING_STATES and _label_unreported_readings.
        """
        defaults = self._DEVICE_STATE_DEFAULTS.get(dev.deviceTypeId)
        if not defaults:
            return  # unknown or native-only type — nothing to do

        gates = self._STATE_CAPABILITY_GATE.get(dev.deviceTypeId, {})
        props = dev.ownerProps
        existing = set(dev.states.keys())
        to_write = []
        for key, val in defaults:
            if key in existing:
                # State already exists on the device record.  We DO NOT clear it back
                # to default — preserves any value already received.
                continue
            gate_prop = gates.get(key)
            if gate_prop and not props.get(gate_prop, False):
                continue  # capability not advertised — leave the state hidden
            to_write.append((key, val))

        if not to_write:
            return

        log(f"{dev.name}: initialising {len(to_write)} supported state(s): "
            f"{[k for k, _ in to_write]}")
        for key, val in to_write:
            try:
                dev.updateStateOnServer(key, val, clearErrorState=False)
            except Exception as e:
                log(f"{dev.name}: could not initialise state '{key}': {e}",
                    level="WARNING")

    def _note_new_device(self, prefix, fname):
        """A device is about to be created: its first start may label its
        readings (see _label_unreported_readings)."""
        self._new_devices[(prefix, fname)] = time.monotonic()

    def _forget_new_device(self, prefix, fname):
        self._new_devices.pop((prefix, fname), None)

    def _take_new_device(self, prefix, fname):
        """True once, for the first start of a device this plugin created
        within the last NEW_DEVICE_WINDOW seconds."""
        made = self._new_devices.pop((prefix, fname), None)
        return made is not None and time.monotonic() - made <= NEW_DEVICE_WINDOW

    def _label_unreported_readings(self, dev, new=False, only=None):
        """Say 'Not reported yet' on each reading the device has not sent.

        Indigo holds a zero for every declared state from the moment a device
        is made, so a new battery sensor read 0 %, a new room sensor 0
        degrees and a new metering plug 0 W, each indistinguishable from a
        real reading (deep review 07-12-2026, findings 79, 86, 87, 123). The
        number cannot be taken away, so its display text says what it is,
        and the plugin's own readers (_reading_reported) go by that text.

        Only a state that exists, that the device's capabilities include,
        and that still holds its zero is touched; the value written is that
        same zero, so nothing changes but the text. On a device made a
        moment ago (new) no report can have come, so a true/false reading
        is labelled too. On any other device only a NUMBER is: every real
        write of a number carries display text, so one without has never
        been reported, whereas a true/false reading is written without and
        cannot be told from a real one. A state that has display text is
        never touched, and nor is one a report has written since the plugin
        started, in case the host dropped its display text (P4 audit, N5).

        Called from deviceStartComm BEFORE the device is routed, so no report
        can arrive between the look and the write. Change Device Type
        (v2.24.0) calls it with `only`, the states the new type has just
        gained: those alone are treated as new.
        """
        readings = self._READING_STATES.get(dev.deviceTypeId)
        if not readings:
            return
        gates = self._STATE_CAPABILITY_GATE.get(dev.deviceTypeId, {})
        props = dev.ownerProps
        mains = self._is_mains_powered(props)
        updates = []
        for key, zero in readings:
            if key not in dev.states:
                continue          # not there yet: its first report makes it
            if only is not None and key not in only:
                continue
            if key == "battery" and mains:
                continue          # a mains device has no cell (v2.2.0)
            gate_prop = gates.get(key)
            if gate_prop and not props.get(gate_prop, False):
                continue          # not something this device measures
            value = dev.states.get(key)
            if isinstance(zero, bool):
                if not new or value not in (False, None, ""):
                    continue
            else:
                if isinstance(value, bool):
                    continue
                try:
                    if value not in (None, "") and float(value) != 0.0:
                        continue  # not a zero, so not a stand-in
                except (TypeError, ValueError):
                    continue
            if dev.states.get(f"{key}.ui"):
                continue          # has display text: reported, or labelled
            with self.maps_lock:
                heard = (dev.id, key) in self._readings_heard
            if heard:
                continue          # a report wrote it since the plugin started
            updates.append({"key": key, "value": zero, "uiValue": NOT_REPORTED_UI})
        if not updates:
            return
        try:
            dev.updateStatesOnServer(updates, clearErrorState=False)
        except Exception as e:
            log(f"{dev.name}: could not label its unreported readings: {e}",
                level="WARNING")
            return
        log_activity(self, f"{dev.name}: {len(updates)} reading(s) not sent by the "
                           f"device yet now say '{NOT_REPORTED_UI}': "
                           f"{', '.join(u['key'] for u in updates)}")

    def _rewrite_props(self, dev, change):
        """Change a device's plugin props: read them AFRESH under props_lock,
        hand them to change(props) to alter in place, and write them back.

        Deep review 07-12-2026, findings 71 and U5: the writers that said they
        re-read under the lock copied the props of the device object they had
        been handed, fetched when the message began. A props write made since
        by another thread (the menu's capability refresh, a dialog save), or
        earlier in the same message, was then put back as it had been. The
        lock makes the read-modify-write whole only if the read is the
        server's copy.

        The caller's own object is refreshed afterwards, so what it reads next
        is what was written. Returns the props written.
        """
        with self.props_lock:
            try:
                fresh = indigo.devices[dev.id]
            except (KeyError, TypeError):
                fresh = dev          # gone, or not registered: nothing newer
            props = dict(fresh.pluginProps)
            change(props)
            fresh.replacePluginPropsOnServer(props)
        if fresh is not dev:
            try:
                dev.refreshFromServer()
            except Exception:
                pass
        return props

    # ── Dynamic state capture ───────────────────────────────────────────────
    # Any MQTT payload field not listed in _HANDLED_PAYLOAD_KEYS (and not handled
    # by a type-specific dispatcher) is captured as a dynamic Indigo state.  The
    # union of all keys ever seen for a device is persisted in pluginProps as
    # seenDynamicKeys (CSV).  getDeviceStateList() advertises these to Indigo
    # so they appear in the Custom States panel after stateListOrDisplayStateIdChanged.

    @staticmethod
    def _normalise_action(action):
        """Reduce a raw z2m button action to a clean camelCase token for the
        lastAction enumeration state and its auto-generated boolean sub-states.

        Indigo builds enum sub-state IDs as "lastAction.<value>", and a state-id
        segment must be camelCase ASCII — no leading digit, no underscore (see
        the state-id naming rules). Raw z2m actions break that in two ways:
        a leading "<n>_" button-index prefix ("1_single") and underscore-joined
        compound names ("brightness_move_up"). We therefore drop the button
        index (it is captured separately in lastButton) and camelCase whatever
        remains:
            "1_single"            -> "single"
            "single"              -> "single"
            "2_double"            -> "double"
            "brightness_move_up"  -> "brightnessMoveUp"
            "hold"                -> "hold"
        Any token NOT in _BUTTON_ACTION_VALUES (an exotic/device-specific action,
        or one that reduces to nothing usable like a bare "2") returns "other" —
        a DECLARED enum Option, so the action still surfaces (display + the
        lastAction.other bool sub-state fires) instead of writing a value the enum
        can't show, which previously vanished entirely for multi-function remotes.
        """
        parts = [p for p in str(action).split("_") if p != ""]
        if parts and parts[0].isdigit():
            parts = parts[1:]  # drop button-index prefix — kept in lastButton
        if not parts:
            return "other"
        token = parts[0] + "".join(p[:1].upper() + p[1:] for p in parts[1:])
        token = "".join(c for c in token if c.isascii() and c.isalnum())
        token = token.lstrip("0123456789")
        if not token:
            return "other"
        return token if token in _BUTTON_ACTION_VALUES else "other"

    def _sanitise_state_key(self, key):
        """Convert an MQTT field name into a valid Indigo state ID (camelCase).

        Indigo's XML state-id validator rejects any non-ASCII-alphanumeric
        character including the underscore — even though XML itself allows them
        — with LowLevelBadParameterError 'illegal XML tag name character'.
        We therefore convert snake_case to camelCase (the SDK convention used
        in Devices.xml everywhere) so MQTT names like `color_temp_startup` and
        `power_on_behavior` become `colorTempStartup` and `powerOnBehavior`.
        """
        if not key:
            return ""
        # Split on any non-alnum (underscore, dash, dot, space, etc.) to get parts
        parts = []
        cur = []
        for c in key:
            if c.isascii() and c.isalnum():
                cur.append(c)
            else:
                if cur:
                    parts.append("".join(cur))
                    cur = []
        if cur:
            parts.append("".join(cur))
        if not parts:
            return ""
        # First part lowercase, subsequent parts Capitalised — camelCase
        sk = parts[0][0].lower() + parts[0][1:] + "".join(p[:1].upper() + p[1:] for p in parts[1:])
        # Strip any remaining non-ASCII-alnum (defensive — should be impossible after split)
        sk = "".join(c for c in sk if c.isascii() and c.isalnum())
        # Must start with an ASCII letter
        if not sk or not sk[0].isalpha():
            sk = "z2m" + (sk[:1].upper() + sk[1:] if sk else "")
        # XML reserves names starting with "xml" (case-insensitive)
        if sk[:3].lower() == "xml":
            sk = "z" + sk[0].upper() + sk[1:]
        if sk in _RESERVED_STATE_NAMES:
            sk = "z2m" + sk[0].upper() + sk[1:]
        return sk

    # ── Dynamic state type inference ─────────────────────────────────────────
    # Each captured field is tagged with a type token so getDeviceStateList can
    # declare it with the correct Indigo state type (Real / BoolOnOff /
    # BoolTrueFalse) instead of String.  Tokens are persisted per-device in the
    # dynamicKeyTypes pluginProp (JSON), because the value itself isn't written
    # until AFTER the state list is refreshed — so at declaration time dev.states
    # holds None and the type can only be known from the recorded token.
    #
    # A state's type is FIXED WHEN THE STATE IS MADE (deep review 07-12-2026,
    # finding 24). Indigo keeps the type a state was created with: declaring
    # it again as something else changes nothing, and a value of the wrong type
    # is then refused without a word, taking the rest of its batch with it
    # (measured on real Indigo, 12-09-2026). Until this fix a token was
    # "refined" when a later value disagreed (int to real, anything else to
    # str), on the plugin's side only, so the state stopped updating. Now the
    # token never changes after the first value, and every later value is
    # fitted to it or left out.

    _TOKEN_WORDS = {"bool": "true or false", "onoff": "on or off",
                    "int": "a whole number", "real": "a number", "str": "text"}

    @staticmethod
    def _infer_state_type(raw_val):
        """The type token for a field seen for the FIRST time.

        bool           -> "bool"  (BoolTrueFalse)
        "ON" / "OFF"   -> "onoff" (BoolOnOff)
        int or float   -> "real"  (Real)
        anything else  -> "str"   (String; dicts/lists are JSON-stringified)

        bool is checked before int because bool is a subclass of int.

        Every number is a Real: JSON has one number type, so a reading that
        starts 0 and is 0.52 the next minute would otherwise be fixed as a
        whole number for good. Only the exact words "ON" and "OFF", as
        zigbee2mqtt sends a binary, make an on/off state: a lower-case "on" or
        "off" is one value of a list (power_on_behavior is off, on, toggle or
        previous), and as on/off it could never hold the others.
        """
        if isinstance(raw_val, bool):
            return "bool"
        if isinstance(raw_val, (int, float)):
            return "real"
        if isinstance(raw_val, str) and raw_val in ("ON", "OFF"):
            return "onoff"
        return "str"

    @staticmethod
    def _live_state_token(dev, state_key):
        """The token for the type a state HOLDS on the server, or None.

        What the device hands back is the server's own answer to "what type is
        this state": a bool, an int, a float or text.
        """
        try:
            current = dev.states.get(state_key) if dev.states else None
        except Exception:
            current = None
        if isinstance(current, bool):
            return "bool"
        if isinstance(current, int):
            return "int"
        if isinstance(current, float):
            return "real"
        if isinstance(current, str):
            return "str"
        return None

    def _settled_token(self, dev, state_key, recorded):
        """The type a state that already exists is to be written as.

        The state's own value decides, where it has one: that is the type the
        server made it with. The recorded token stands in only when there is
        no value to read. So a state whose token an earlier version widened
        while Indigo kept the first type is written as what it is again, and a
        state from before tokens were kept takes the type it has.
        """
        live = self._live_state_token(dev, state_key)
        if live is None:
            return recorded or "str"
        if recorded == live or (live == "bool" and recorded in ("bool", "onoff")):
            return recorded
        return live

    @staticmethod
    def _fit_dynamic_value(raw_val, token):
        """(value, rounded) for a state of this type, or ValueError.

        The value written must be of the state's own type. One that cannot be
        made so is refused here, by the caller with a warning, where the
        server would have refused it in silence. `rounded` is True when a
        whole-number state was handed a fraction.
        """
        if isinstance(raw_val, (dict, list)):
            if token != "str":
                raise ValueError("a list or object")
            try:
                return json.dumps(raw_val, separators=(",", ":"), default=str)[:512], False
            except Exception:
                return str(raw_val)[:512], False
        if token in ("bool", "onoff"):
            if isinstance(raw_val, bool):
                return raw_val, False
            if isinstance(raw_val, (int, float)) and raw_val in (0, 1):
                return bool(raw_val), False
            if isinstance(raw_val, str):
                word = raw_val.strip().lower()
                if word in ("on", "true"):
                    return True, False
                if word in ("off", "false"):
                    return False, False
            raise ValueError("not a yes or no")
        if token in ("int", "real"):
            if isinstance(raw_val, bool):
                number = float(raw_val)
            else:
                try:
                    number = float(raw_val)
                except (TypeError, ValueError):
                    raise ValueError("not a number") from None
            if number != number or number in (float("inf"), float("-inf")):
                raise ValueError("not a number")
            if token == "real":
                return number, False
            whole = int(round(number))
            return whole, whole != number
        return str(raw_val), False

    def _load_dynamic_types(self, dev):
        """Return the persisted {state_id: type_token} map for a device."""
        raw = dev.pluginProps.get("dynamicKeyTypes", "")
        if not raw:
            return {}
        try:
            data = json.loads(raw)
            return data if isinstance(data, dict) else {}
        except Exception:
            return {}

    def _state_dict_for_token(self, key, label, token):
        """Build the Indigo state-list entry for a dynamic key, choosing the
        type-specific builder that matches its recorded type token."""
        if token == "bool":
            return self.getDeviceStateDictForBoolTrueFalseType(key, label, label)
        if token == "onoff":
            return self.getDeviceStateDictForBoolOnOffType(key, label, label)
        if token == "int":
            return self.getDeviceStateDictForIntegerType(key, label, label)
        if token == "real":
            return self.getDeviceStateDictForRealType(key, label, label)
        return self.getDeviceStateDictForStringType(key, label, label)

    def _static_state_ids(self, dev):
        """Set of statically-declared (Devices.xml) state IDs for this device type.

        Read from the BASE getDeviceStateList (the parser's static list) — read-only,
        never mutated here. Used by _capture_raw_fields to stop a dynamic payload
        field whose sanitised key collides with a static state from being captured
        and written with a possibly-mismatched dynamic type.
        """
        ids = set()
        try:
            base = indigo.PluginBase.getDeviceStateList(self, dev)
            for s in (base or []):
                k = s.get("Key") if hasattr(s, "get") else s["Key"]
                if k:
                    ids.add(k)
        except Exception:
            pass
        return ids

    def _capture_raw_fields(self, dev, payload):
        """Write every payload field that the type-specific dispatcher did not
        already handle.  First-time keys are added to pluginProps and the device's
        state list is refreshed.

        Each key's type is inferred from its FIRST value and persisted in
        dynamicKeyTypes so getDeviceStateList declares it with the correct Indigo
        state type.  bool -> BoolTrueFalse, "ON"/"OFF" -> BoolOnOff, a number ->
        Real, else String.  Complex types (dict, list) are JSON-stringified.
        None values are skipped.  The type never changes afterwards: a later
        value is fitted to the state's type, and one that cannot be is left
        out with one warning (see the note above _infer_state_type).

        State IDs are tightly validated against Indigo's XML element rules; any
        key that fails validation is dropped with a debug log so it never gets
        persisted to seen-set and corrupts subsequent stateListOrDisplay calls.
        """
        if not isinstance(payload, dict):
            return

        # v1.10.0: surface z2m's last_seen as a readable String state instead
        # of swallowing it — replace the raw key (ms epoch / ISO) with the
        # formatted value under the camelCase name the sanitiser would pick.
        if "last_seen" in payload:
            payload = dict(payload)
            formatted = _format_last_seen(payload.pop("last_seen"))
            if formatted:
                payload["lastSeen"] = formatted

        orig_props = dict(dev.pluginProps)
        seen_csv = orig_props.get("seenDynamicKeys", "")
        seen = set(s for s in seen_csv.split(",") if s and self._is_valid_state_id(s))
        type_map = self._load_dynamic_types(dev)
        new_keys = []
        settled  = []    # existing keys whose recorded token was put right
        # Phase 1: identify keys + values WITHOUT writing.  We must NOT call
        # updateStateOnServer for any state that isn't already declared in our
        # state list — Indigo logs a top-level "state key not defined" error
        # the first time, and we get one error per new key per device per session.
        # Collect them all, then declare in Phase 2, then write in Phase 3.
        pending = {}  # state_key -> state_val
        static_ids = None  # statically-declared state IDs (Devices.xml); built lazily

        handled_keys = _handled_keys_for(dev.deviceTypeId)
        for raw_key, raw_val in payload.items():
            if raw_key in handled_keys or raw_key.startswith("_"):
                continue
            if raw_val is None:
                continue
            state_key = self._sanitise_state_key(raw_key)
            if not state_key or not self._is_valid_state_id(state_key):
                if self.debug:
                    log(f"{dev.name}: dropping invalid state-id derived from '{raw_key}' -> '{state_key}'",
                        level="WARNING")
                continue

            # A field whose sanitised key collides with a state declared in
            # Devices.xml (e.g. a snake-case `link_quality` -> static `linkQuality`)
            # must NOT be captured dynamically: getDeviceStateList already skips
            # re-declaring it, and a dynamic-typed write could mismatch the static
            # ValueType. Leave it to the static state / type handler.
            if static_ids is None:
                static_ids = self._static_state_ids(dev)
            if state_key in static_ids:
                if self.debug:
                    log(f"{dev.name}: field '{raw_key}' collides with static state "
                        f"'{state_key}' — skipping dynamic capture", level="WARNING")
                continue

            if state_key not in seen:
                seen.add(state_key)
                new_keys.append(state_key)
                token = self._infer_state_type(raw_val)
                type_map[state_key] = token
            else:
                # The state exists, so its type is settled (finding 24).
                recorded = type_map.get(state_key)
                token    = self._settled_token(dev, state_key, recorded)
                if token != recorded:
                    type_map[state_key] = token
                    settled.append(state_key)

            try:
                state_val, rounded = self._fit_dynamic_value(raw_val, token)
            except ValueError:
                self._warn_dynamic_type(
                    dev, state_key,
                    f"{dev.name}: the state '{state_key}' was created as "
                    f"{self._TOKEN_WORDS.get(token, token)} and cannot hold "
                    f"{str(raw_val)[:60]!r}, so it keeps its last value. Indigo "
                    f"fixes a state's type when the state is first made. This "
                    f"is said once for this state")
                continue
            if rounded:
                self._warn_dynamic_type(
                    dev, state_key,
                    f"{dev.name}: the state '{state_key}' was created as a whole "
                    f"number, so {raw_val} is shown as {state_val}. Indigo fixes "
                    f"a state's type when the state is first made. This is said "
                    f"once for this state")
            pending[state_key] = state_val

        # Prune any dynamicKeyTypes entries whose key is no longer in the validated
        # seen set (e.g. a previously-persisted key that now fails validation) so the
        # two persisted stores stay in lock-step instead of leaving orphan type
        # entries behind. orphan_types also forces a write so an existing drift heals.
        orphan_types = set(type_map) - seen
        for k in orphan_types:
            type_map.pop(k, None)

        # Phase 2: if any key is new (OR a token was put right, OR an orphan was
        # pruned), persist FIRST, and refresh the state list for a new key, so
        # the writes in Phase 3 don't trigger "state key not defined" errors.
        if new_keys or settled or orphan_types:
            before = {}      # the two keys as the server held them

            def record(props):
                # Only these two keys, on props read afresh under the lock
                # (U5), and merged with what the server holds: a key recorded
                # since this device object was fetched is kept.
                for key in ("seenDynamicKeys", "dynamicKeyTypes"):
                    if key in props:
                        before[key] = props[key]
                held = {s for s in str(props.get("seenDynamicKeys", "")).split(",")
                        if s and self._is_valid_state_id(s)}
                try:
                    held_types = json.loads(props.get("dynamicKeyTypes") or "{}")
                except Exception:
                    held_types = {}
                if not isinstance(held_types, dict):
                    held_types = {}
                merged = held | seen
                types  = {k: v for k, v in held_types.items() if k in merged}
                types.update(type_map)
                props["seenDynamicKeys"] = ",".join(sorted(merged))
                props["dynamicKeyTypes"] = json.dumps(
                    types, separators=(",", ":"), sort_keys=True)

            def put_back(props):
                for key in ("seenDynamicKeys", "dynamicKeyTypes"):
                    if key in before:
                        props[key] = before[key]
                    else:
                        props.pop(key, None)

            try:
                self._rewrite_props(dev, record)
                if new_keys or orphan_types:
                    refreshed = indigo.devices[dev.id]
                    refreshed.stateListOrDisplayStateIdChanged()
                if new_keys:
                    log(f"{dev.name}: imported {len(new_keys)} new field(s): {new_keys}")
                if settled:
                    z2m_helpers.log_activity(
                        self, f"{dev.name}: dynamic state type(s) recorded as the "
                              f"states hold them: {settled}")
            except Exception as e:
                log(f"{dev.name}: dynamic-state refresh failed; rolling back. err={e}; "
                    f"new_keys={new_keys}", level="ERROR")
                try:
                    self._rewrite_props(dev, put_back)
                except Exception:
                    pass
                # Skip Phase 3: writes for the new keys would fail anyway.
                # Old keys' writes are also skipped to keep the message atomic.
                return

        # Phase 3: now safe to write all pending values, in one server write
        # (finding 65). They go apart from the type handler's own batch on
        # purpose: should the server ever refuse one of these, it must not
        # take an alarm or an on/off state with it.
        if not pending:
            return
        batch = [{"key": k, "value": v} for k, v in pending.items()]
        try:
            dev.updateStatesOnServer(batch, clearErrorState=False)
        except Exception:
            for entry in batch:
                try:
                    dev.updateStateOnServer(entry["key"], entry["value"],
                                            clearErrorState=False)
                except Exception as e:
                    if self.debug:
                        log(f"{dev.name}: dynamic state '{entry['key']}' write "
                            f"failed: {e}", level="WARNING")

    def _warn_dynamic_type(self, dev, state_key, message):
        """One WARNING per device and state for a value its type cannot hold."""
        warn_key = (dev.id, state_key, "type")
        if warn_key in self._state_write_warned:
            return
        self._state_write_warned.add(warn_key)
        log(message, level="WARNING")

    def getDeviceStateList(self, dev):
        """Override Indigo's static state list with the static + dynamic union.

        Static states come from Devices.xml.  Dynamic states are added on the fly
        as the device reports new fields via MQTT.  Every dynamic state ID is
        re-validated here as a defensive measure — even if a corrupted entry
        somehow lands in `seenDynamicKeys`, it cannot poison this list.

        IMPORTANT: indigo.PluginBase.getDeviceStateList returns the LIVE list
        object from the parser's internal devices_type_dict.  Mutating that
        list permanently corrupts subsequent reads (the same dynamic states
        get appended on every call, accumulating duplicates and eventually
        triggering "illegal XML tag name character" in Indigo's XML
        serialiser).  We therefore work on a fresh copy and return that.
        """
        original = indigo.PluginBase.getDeviceStateList(self, dev)
        if original is None:
            return original

        # Make a shallow copy.  indigo.List/indigo.Dict items inside are reused
        # by reference — that's fine; we only need the OUTER list to be a
        # distinct object so append() doesn't mutate the parser's cache.
        state_list = list(original)

        seen_csv = dev.pluginProps.get("seenDynamicKeys", "")
        if not seen_csv:
            return state_list

        type_map = self._load_dynamic_types(dev)

        # Build the set of static-state IDs already in the list.
        existing_ids = set()
        try:
            for s in state_list:
                k = s.get("Key") if hasattr(s, "get") else s["Key"]
                if k:
                    existing_ids.add(k)
        except Exception:
            existing_ids = set()

        for key in seen_csv.split(","):
            key = key.strip()
            if not key or key in existing_ids:
                continue
            if not self._is_valid_state_id(key):
                continue  # paranoid — should already be filtered by writer
            label = key[:1].upper() + key[1:]  # cosmetic camelCase -> CamelCase
            token = type_map.get(key)
            if token is None:
                # No recorded type yet (pre-upgrade device, before any payload has
                # arrived since the upgrade).  Fall back to inferring from the
                # current stored value, defaulting to String.  The next captured
                # payload records a proper token via _capture_raw_fields.
                # dev.states is None at declaration time (v1.9.13 note) — the
                # old hasattr() check passed and None.get() raised (v1.9.23).
                try:
                    current = dev.states.get(key) if dev.states else None
                except Exception:
                    current = None
                if isinstance(current, bool):
                    token = "bool"
                elif isinstance(current, float):
                    token = "real"
                elif isinstance(current, int):
                    token = "int"
                else:
                    token = "str"
            try:
                state_list.append(self._state_dict_for_token(key, label, token))
                existing_ids.add(key)
            except Exception:
                # Skip silently — the writer logs detail; this method must return
                # a clean list every time getDeviceStateList is called.
                continue
        return state_list

    def deviceStopComm(self, dev):
        """Take this device out of the routing maps, and only this device.

        Deep review 07-12-2026, finding 25. The entries were dropped whoever
        they pointed at, and nothing gave the route to another device that
        still needed it. A copy of a device (or of a coordinator) takes the
        original's route when it starts; when the copy was then deleted,
        disabled or edited, the original was left with no route, and its
        states and offline detection froze until the plugin restarted. Now an
        entry is removed only when it is this device's, and the route goes
        back to another started device bound to the same name, address or
        prefix.
        """
        if dev.deviceTypeId == "z2mCoordinator":
            prefix = dev.pluginProps.get("mqtt_prefix", "").strip()
            with self.maps_lock:
                mine = self.coordinator_map.get(prefix) == dev.id
                if mine:
                    self.coordinator_map.pop(prefix, None)
            if mine:
                self._hand_route_back(dev, prefix=prefix, coordinator=True)
            if self.debug:
                log(f"Stopped coordinator: {dev.name}")
            return
        if is_secondary(dev):
            # It never registered anything, and the keys it carries are its
            # PARENT's: popping them here removed the parent's route (2.11.0).
            return
        self._forget_offline(dev)
        self._forget_link_mark(dev)
        fname  = dev.pluginProps.get("friendly_name", "").strip()
        ieee   = dev.pluginProps.get("ieee_address", "")
        prefix = self._device_prefix(dev)
        self._cancel_state_request(dev.id)
        with self.maps_lock:
            had_name = self.friendly_name_map.get((prefix, fname)) == dev.id
            had_ieee = bool(ieee) and self.ieee_map.get(ieee) == dev.id
            if had_name:
                self.friendly_name_map.pop((prefix, fname), None)
            if had_ieee:
                self.ieee_map.pop(ieee, None)
            # _motion_states is deliberately KEPT: the device's last known
            # motion sources are still true across a comm restart, and
            # dropping them let a partial report clear motion (2.11.0).
        if had_name or had_ieee:
            self._hand_route_back(dev, prefix=prefix,
                                  fname=fname if had_name else "",
                                  ieee=ieee if had_ieee else "")
        if self.debug:
            log(f"Stopped device: {dev.name}")

    def _hand_route_back(self, stopped, prefix, fname="", ieee="", coordinator=False,
                         reason="which was bound to the same, has stopped"):
        """Give a route a stopped device held to another device that is bound
        to the same thing and still running (finding 25). The candidate is
        found without the lock; the entry is set under it, and only if
        nothing took it meanwhile. A group zigbee2mqtt no longer has is never
        the heir, and `reason` says why the route moved (finding 27)."""
        gone = getattr(self, "_groups_gone", {})
        try:
            others = [d for d in indigo.devices.iter(self.pluginId)
                      if d.id != stopped.id and getattr(d, "enabled", True)]
        except Exception:
            return
        heir_name = heir_ieee = None
        for other in others:
            props = other.pluginProps
            if coordinator:
                if (other.deviceTypeId == "z2mCoordinator"
                        and props.get("mqtt_prefix", "").strip() == prefix):
                    heir_name = other
                    break
                continue
            if other.deviceTypeId == "z2mCoordinator" or is_secondary(other):
                continue
            if other.id in gone or is_replaced(other):
                continue      # a replaced copy never takes a route (v2.25.0)
            if (fname and heir_name is None and self._device_prefix(other) == prefix
                    and props.get("friendly_name", "").strip() == fname):
                heir_name = other
            if (ieee and heir_ieee is None and not is_group(other)
                    and props.get("ieee_address", "") == ieee):
                heir_ieee = other
        with self.maps_lock:
            if coordinator:
                if heir_name is not None:
                    self.coordinator_map.setdefault(prefix, heir_name.id)
            else:
                if heir_name is not None:
                    self.friendly_name_map.setdefault((prefix, fname), heir_name.id)
                if heir_ieee is not None:
                    self.ieee_map.setdefault(ieee, heir_ieee.id)
        if heir_name is not None:
            what = f"the bridge '{self._bridge_label(prefix)}'" if coordinator else f"'{fname}'"
            log(f"'{heir_name.name}' now receives the messages for {what}: "
                f"'{stopped.name}', {reason}")

    def _warn_shared_route(self, dev, holder_id, what):
        """deviceStartComm: say, once per pair, that this device has taken a
        route another running device held (finding 25). Only one Indigo device
        can receive a Zigbee device's messages."""
        if holder_id is None or holder_id == dev.id:
            return
        try:
            holder = indigo.devices[holder_id]
        except KeyError:
            return
        if not getattr(holder, "enabled", True):
            return
        mine, theirs = dev.pluginProps, holder.pluginProps
        if dev.deviceTypeId == "z2mCoordinator":
            same = (holder.deviceTypeId == "z2mCoordinator"
                    and theirs.get("mqtt_prefix", "").strip()
                    == mine.get("mqtt_prefix", "").strip())
        else:
            same = (self._device_prefix(holder) == self._device_prefix(dev)
                    and theirs.get("friendly_name", "").strip()
                    == mine.get("friendly_name", "").strip())
        if not same:
            return            # a stale entry, not a second claimant
        pair = frozenset((dev.id, holder_id))
        if pair in self._shared_route_warned:
            return
        self._shared_route_warned.add(pair)
        log(f"'{dev.name}' and '{holder.name}' are both bound to {what}. Only one "
            f"Indigo device can receive its messages, and '{dev.name}' now does, "
            f"so '{holder.name}' will stop updating. Delete one of them, or give "
            f"it a name or prefix of its own", level="WARNING")

    @staticmethod
    def didDeviceCommPropertyChange(oldDevice, newDevice):
        """Restart device comm only for changes that materially affect the MQTT
        subscription or device identity.

        Z2M devices route via MQTT topics built from `friendly_name` and are
        identified by `ieee_address`; a change to either requires a fresh comm
        cycle so subscriptions and lookup maps track. The coordinator's
        `mqtt_prefix` defines the topic root.

        All other pluginProps — `vendor`, `model`, `capabilities_display`,
        internal capability flags, `seenDynamicKeys`, `dynamicKeyTypes` — are
        cosmetic or healing writes that should NOT cycle comm.
        """
        keys = ("friendly_name", "ieee_address", "mqtt_prefix")
        return any(oldDevice.pluginProps.get(k) != newDevice.pluginProps.get(k) for k in keys)
