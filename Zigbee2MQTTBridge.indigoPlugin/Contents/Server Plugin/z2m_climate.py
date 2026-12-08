#! /usr/bin/env python
# -*- coding: utf-8 -*-
# Filename:    z2m_climate.py
# Description: Thermostats that can do more than heat: cooling, presets and
#              fan modes, each only where the device's own definition in
#              zigbee2mqtt lists it.
#
#              BUILT FROM THE DOCUMENTS, NOT YET PROVEN. There was no
#              thermostat with cooling, presets or fan modes to try this on:
#              it follows zigbee2mqtt's documents (the Exposes guide and the
#              device pages) and the shape of a climate and a fan entry in
#              zigbee-herdsman-converters' exposes.ts (MIT). A thermostat that
#              has any of the three is told so once in the Event Log, with
#              where to report.
#
#              What is read from the definition (climate_lists):
#                system_mode values   Indigo's Cool is sent only where "cool"
#                                     is listed and can be set. Heat, Heat Cool
#                                     (zigbee2mqtt's "auto") and Off are sent
#                                     as they always were.
#                occupied_cooling_setpoint
#                                     Indigo's cool setpoint, set and stepped.
#                fan_mode values      in the climate entry, or in a fan entry
#                                     beside it (an air conditioner
#                                     controller). Indigo has two fan modes:
#                                     Auto is the device's "auto", Always On
#                                     its "on". Any other speed is sent with
#                                     Set Device Feature.
#                preset values        the Set Thermostat Preset action.
#
#              The lists are read from the cached definition each time a
#              command is given, as effects and tilt are. The props hold only
#              what Indigo needs to know before that: SupportsCoolSetpoint and
#              SupportsHvacFanMode, and has_cooling, has_presets and
#              has_fan_modes, written when the device is made and by Refresh
#              Device Capabilities. A valve that lists none of them is given
#              none of the three has_ flags and nothing about it changes.
#
#              Indigo's own states follow what the device REPORTS, never what
#              was sent: hvacOperationMode, setpointCool, hvacFanMode,
#              hvacCoolerIsOn and hvacHeaterIsOn are written from the report
#              alone. The device's own words are kept in the states `preset`
#              and `deviceFanMode`. Not `fanMode`: every Indigo thermostat
#              already has a property by that name (a shortcut to hvacFanMode),
#              and a custom state named like a device property is shadowed by
#              it, as batteryLevel is (v2.25.0 lead fix). A mode or fan word Indigo
#              has no value for (dry, fan_only, low, medium, high) leaves
#              Indigo's state as it was last reported.
# Author:      CliveS & Claude Fable 5.2
# Date:        08-12-2026
# Version:     1.0

import math

import z2m_helpers
from z2m_detection import _interview_unfinished
from z2m_helpers import _text_word

try:
    import indigo  # noqa: F401  — injected by the plugin host at runtime
except ImportError:
    indigo = None


def log(*args, **kwargs):
    return z2m_helpers.log(*args, **kwargs)


def log_activity(*args, **kwargs):
    return z2m_helpers.log_activity(*args, **kwargs)


ACCESS_SET = 2
ACCESS_GET = 4

NO_PRESET     = "none"
UNPROVEN_PROP = "climateExtrasNoted"
ISSUES_URL    = "https://github.com/Highsteads/Zigbee2MQTTBridge/issues"
NO_LIST       = ("the device list from zigbee2mqtt has not arrived yet, so the "
                 "plugin cannot tell what this thermostat can do")

# The has_ flags a thermostat may carry, and the words for each.
EXTRA_FLAGS = (("has_cooling", "cooling"), ("has_presets", "presets"),
               ("has_fan_modes", "fan modes"))
# The device's own words, declared in Devices.xml for z2mThermostat.
CLIMATE_STATES = ("preset", "deviceFanMode")
COOL_SETPOINT = "occupied_cooling_setpoint"
HEAT_SETPOINTS = ("occupied_heating_setpoint", "current_heating_setpoint")


def _join(words):
    words = [str(w) for w in words]
    if len(words) <= 1:
        return "".join(words)
    return f"{', '.join(words[:-1])} and {words[-1]}"


def _access(feature, bit):
    access = feature.get("access", 0)
    return isinstance(access, int) and not isinstance(access, bool) and bool(access & bit)


def _words(feature):
    """An enum feature's values that are words, in the device's own order."""
    values = feature.get("values")
    out = []
    for value in values if isinstance(values, list) else []:
        if isinstance(value, str) and value.strip() and value not in out:
            out.append(value)
    return out


def _key(feature, name):
    prop = feature.get("property")
    return prop if isinstance(prop, str) and prop.strip() else name


def climate_lists(exposes):
    """What a thermostat's definition lists, from its climate entry and any
    fan entry beside it. Never raises, whatever the definition holds.

    modes       every system_mode value        set_modes  those that can be set
    presets     preset values that can be set  preset_key the payload key
    fan_modes   fan mode values that can be set  fan_key  the payload key
    cool_key    the cooling setpoint's key, or None when it has none to set
    heat_keys   the heating setpoint names it has
    running     running_state values
    readable    the keys of the above zigbee2mqtt can be asked for
    """
    found = {"modes": [], "set_modes": [], "presets": [], "preset_key": None,
             "fan_modes": [], "fan_key": None, "cool_key": None, "heat_keys": [],
             "running": [], "readable": []}
    for entry in exposes if isinstance(exposes, list) else []:
        if not isinstance(entry, dict) or entry.get("type") not in ("climate", "fan"):
            continue
        in_fan   = entry.get("type") == "fan"
        features = entry.get("features")
        for feature in features if isinstance(features, list) else []:
            if not isinstance(feature, dict):
                continue
            name = feature.get("name")
            kind = feature.get("type")
            can_set = _access(feature, ACCESS_SET)
            can_get = _access(feature, ACCESS_GET)
            # In a fan entry the feature is named "mode"; its property is
            # fan_mode either way.
            is_fan_mode = kind == "enum" and (
                name == "fan_mode" or feature.get("property") == "fan_mode")
            if is_fan_mode:
                if can_set and not found["fan_modes"] and _words(feature):
                    found["fan_modes"] = _words(feature)
                    found["fan_key"]   = _key(feature, "fan_mode")
                    if can_get:
                        found["readable"].append(found["fan_key"])
            elif in_fan:
                continue
            elif kind == "enum" and name == "system_mode":
                if not found["modes"]:
                    found["modes"] = _words(feature)
                    found["set_modes"] = list(found["modes"]) if can_set else []
            elif kind == "enum" and name == "preset":
                if can_set and not found["presets"] and _words(feature):
                    found["presets"]    = _words(feature)
                    found["preset_key"] = _key(feature, "preset")
                    if can_get:
                        found["readable"].append(found["preset_key"])
            elif kind == "enum" and name == "running_state":
                if not found["running"]:
                    found["running"] = _words(feature)
            elif kind == "numeric" and name == COOL_SETPOINT:
                if can_set and found["cool_key"] is None:
                    found["cool_key"] = _key(feature, COOL_SETPOINT)
                    if can_get:
                        found["readable"].append(found["cool_key"])
            elif kind == "numeric" and name in HEAT_SETPOINTS:
                if name not in found["heat_keys"]:
                    found["heat_keys"].append(name)
    return found


def detect_thermostat_extras(exposes):
    """The flags a thermostat is given for what its definition lists beyond
    heating. All False for a heat-only radiator valve."""
    lists = climate_lists(exposes)
    return {
        "SupportsCoolSetpoint": lists["cool_key"] is not None,
        # Indigo's fan control has Auto and Always On and nothing else.
        "SupportsHvacFanMode":  bool({"auto", "on"} & set(lists["fan_modes"])),
        "has_cooling":          (lists["cool_key"] is not None
                                 or "cool" in lists["set_modes"]),
        "has_presets":          bool(lists["presets"]),
        "has_fan_modes":        bool(lists["fan_modes"]),
    }


def _number(raw):
    """A finite number from an action's value, or None."""
    if isinstance(raw, bool):
        return None
    try:
        number = float(raw)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


class ClimateMixin:
    """See the file header above."""

    def _init_climate(self):
        # Thermostats told once that a cool step had nothing to step from.
        self._cool_step_warned = set()

    def _climate_lists(self, dev):
        """climate_lists for a thermostat, or None while zigbee2mqtt's
        definition of it is not known."""
        exposes = self._cached_exposes(dev)
        return None if exposes is None else climate_lists(exposes)

    # ── Commands ─────────────────────────────────────────────────────────────

    def _thermostat_can_cool(self, dev):
        """True when the cached definition lists "cool" as a mode that can be
        set. False when it does not, or when the definition is not known."""
        lists = self._climate_lists(dev)
        return lists is not None and "cool" in lists["set_modes"]

    def _thermostat_cool_mode(self, dev, topic):
        """Indigo's Cool. Returns True when this handled it (sent or said
        why not): False leaves the caller's own refusal to speak."""
        lists = self._climate_lists(dev)
        if lists is None:
            log(f"{dev.name}: Cool not sent: {NO_LIST}.", level="WARNING")
            return True
        if "cool" not in lists["set_modes"]:
            return False
        self._publish_cmd(topic, {"system_mode": "cool"}, dev, "set mode cool")
        return True

    def _thermostat_cool_setpoint(self, action, dev, topic):
        """Set, Increase and Decrease Cool Setpoint."""
        cmd   = action.thermostatAction
        what  = "Set Cool Setpoint"
        lists = self._climate_lists(dev)
        if lists is None:
            log(f"{dev.name}: the cool setpoint was not sent: {NO_LIST}.",
                level="WARNING")
            return
        key = lists["cool_key"]
        if key is None:
            log(f"{dev.name}: the cool setpoint was not sent: this device lists no "
                f"cool setpoint in zigbee2mqtt.", level="WARNING")
            return
        if cmd == indigo.kThermostatAction.SetCoolSetpoint:
            number = _number(action.actionValue)
            if number is None:
                log(f"{dev.name}: invalid cool setpoint value", level="ERROR")
                return
            sp = round(number, 1)
        else:
            delta = _number(action.actionValue)
            if delta is None:
                delta = 1.0
            if cmd == indigo.kThermostatAction.DecreaseCoolSetpoint:
                delta = -delta
            current = _number(dev.states.get("setpointCool"))
            if current is None or current <= 0:
                self._no_cool_setpoint_to_step(dev, what)
                return
            self._cool_step_warned.discard(dev.id)
            sp = round(current + delta, 1)
        self._publish_cmd(topic, {key: sp}, dev, f"set cool setpoint to {sp}")

    def _no_cool_setpoint_to_step(self, dev, what):
        """A step with no reported cool setpoint sends nothing. Said once on
        the Event Log per thermostat until a step finds one."""
        if dev.id in self._cool_step_warned:
            log_activity(self, f"{dev.name}: still no cool setpoint reported, so the "
                               f"step up or down was not sent")
            return
        self._cool_step_warned.add(dev.id)
        log(f"{dev.name}: has not reported a cool setpoint yet, so there is nothing "
            f"to step up or down from - nothing was sent. Use {what} to give it "
            f"one.", level="WARNING")

    def _thermostat_fan_mode(self, action, dev, topic):
        """Indigo's Auto and Always On, in the device's own words."""
        lists = self._climate_lists(dev)
        if lists is None:
            log(f"{dev.name}: the fan mode was not sent: {NO_LIST}.", level="WARNING")
            return
        modes = lists["fan_modes"]
        if not modes:
            log(f"{dev.name}: the fan mode was not sent: this device lists no fan "
                f"modes in zigbee2mqtt.", level="WARNING")
            return
        try:
            wanted = {indigo.kFanMode.Auto: "auto",
                      indigo.kFanMode.AlwaysOn: "on"}.get(action.actionMode)
        except Exception:
            wanted = None
        if wanted not in modes:
            asked = (f"'{wanted}'" if wanted else f"{action.actionMode}")
            log(f"{dev.name}: the fan mode was not sent: this device has no fan "
                f"mode {asked} (it lists {_join(modes)}). Its other fan modes can "
                f"be sent with Set Device Feature.", level="WARNING")
            return
        self._publish_cmd(topic, {lists["fan_key"]: wanted}, dev,
                          f"set fan mode {wanted}")

    # ── Set Thermostat Preset ────────────────────────────────────────────────

    def _preset_refusal(self, dev, wanted):
        """Why this preset cannot be sent to this device, or None."""
        if dev is None:
            return "choose a thermostat first"
        if dev.deviceTypeId != "z2mThermostat":
            return "this device is not a thermostat"
        lists = self._climate_lists(dev)
        if lists is None:
            return NO_LIST
        presets = lists["presets"]
        if not presets:
            return "this device lists no presets in zigbee2mqtt"
        if not isinstance(wanted, str) or wanted not in presets:
            return (f"'{wanted}' is not one of its presets "
                    f"({_join(presets)})")
        return None

    def list_thermostat_presets(self, filter="", valuesDict=None, typeId="", targetId=0):
        try:
            dev = indigo.devices[int(targetId)]
        except (KeyError, TypeError, ValueError):
            dev = None
        lists = self._climate_lists(dev) if dev is not None else None
        presets = lists["presets"] if lists else []
        return [(p, p.replace("_", " ")) for p in presets] \
            or [(NO_PRESET, "-- this thermostat lists no presets --")]

    def _validate_thermostat_preset_action(self, values, device_id, errors):
        try:
            dev = indigo.devices[int(device_id)]
        except (KeyError, TypeError, ValueError):
            dev = None
        wanted = values.get("preset")
        wanted = wanted.strip() if isinstance(wanted, str) else wanted
        why = self._preset_refusal(dev, wanted)
        if why is not None:
            errors["preset"] = why[:1].upper() + why[1:] + "."

    def action_set_thermostat_preset(self, action, dev=None, callerWaitingForResult=None):
        dev = self._action_device(action, dev, "Set Thermostat Preset")
        if dev is None:
            return
        wanted = action.props.get("preset")
        wanted = wanted.strip() if isinstance(wanted, str) else wanted
        why = self._preset_refusal(dev, wanted)
        topic = self._set_topic(dev) if why is None else None
        if why is None and topic is None:
            why = "it has no zigbee2mqtt name to send to"
        if why is not None:
            log(f"{dev.name}: Set Thermostat Preset not sent: {why}.", level="WARNING")
            return
        key = self._climate_lists(dev)["preset_key"]
        self._publish_cmd(topic, {key: wanted}, dev, f"set preset {wanted}")

    # ── What the automatic refresh asks for ──────────────────────────────────

    def _thermostat_get_extras(self, dev_props):
        """The extra keys a thermostat is asked for: its cool setpoint,
        preset and fan mode, each only where its definition lists it and says
        it can be read. None for a heat-only valve, which lists none of
        them, or while the definition is not known."""
        props = dev_props or {}
        ieee  = str(props.get("ieee_address") or "").strip()
        entry = self.bridge_devices.get(ieee) if ieee else None
        definition = entry.get("definition") if isinstance(entry, dict) else None
        exposes = definition.get("exposes") if isinstance(definition, dict) else None
        if not isinstance(exposes, list):
            return []
        return list(climate_lists(exposes)["readable"])

    # ── Reports ──────────────────────────────────────────────────────────────

    def _climate_updates(self, dev, payload, running):
        """The state updates a report gives beyond heating. `running` is the
        running_state word already read, or None. Empty for a payload that
        holds none of these fields."""
        props   = dev.pluginProps
        updates = []

        if COOL_SETPOINT in payload and props.get("SupportsCoolSetpoint", False):
            number = _number(payload[COOL_SETPOINT])
            if number is not None:
                sp = round(number, 1)
                updates.append(("setpointCool", sp, f"{sp} °C"))

        if "preset" in payload:
            word = _text_word(payload["preset"])
            if word is not None:
                updates.append(("preset", word))

        if "fan_mode" in payload:
            word = _text_word(payload["fan_mode"])
            if word is not None:
                updates.append(("deviceFanMode", word))
                if props.get("SupportsHvacFanMode", False):
                    fan = {"auto": indigo.kFanMode.Auto,
                           "on":   indigo.kFanMode.AlwaysOn}.get(word.lower())
                    if fan is not None:
                        updates.append(("hvacFanMode", fan))

        # hvacHeaterIsOn for "heat" and "idle" is the caller's, as it was.
        if (running in ("heat", "idle", "cool")
                and props.get("has_cooling", False)
                and props.get("ShowCoolHeatEquipmentStateUI", False)):
            updates.append(("hvacCoolerIsOn", running == "cool"))
            if running == "cool":
                updates.append(("hvacHeaterIsOn", False))
        return updates

    # ── Refresh Device Capabilities ──────────────────────────────────────────

    def _refresh_thermostat_extras(self, dev, data):
        """Put a thermostat's cooling, preset and fan flags right from
        zigbee2mqtt's definition of it. `data` is its entry in the cached
        device list, or None. Returns True when its props were changed.

        A flag the thermostat never had and still does not earn is not
        written, so a heat-only valve is left exactly as it is. An entry
        whose interview has not finished is not read: its stand-in definition
        lists nothing, and would take cooling away from a real thermostat.
        """
        if not isinstance(data, dict) or _interview_unfinished(data):
            return False
        definition = data.get("definition")
        exposes = definition.get("exposes") if isinstance(definition, dict) else None
        if not isinstance(exposes, list):
            return False
        target = detect_thermostat_extras(exposes)
        diffs  = []

        def change(props):
            for key, value in target.items():
                if key not in props and not value:
                    continue
                if z2m_helpers._payload_bool(props.get(key)) is not value:
                    diffs.append((key, props.get(key), value))
                    props[key] = value

        current = dict(dev.pluginProps)
        change(current)
        if not diffs:
            return False
        del diffs[:]
        self._rewrite_props(dev, change)
        summary = ", ".join(f"{k}: {old!r}->{new!r}" for k, old, new in diffs)
        log(f"  {dev.name}: updated [{summary}]")
        try:
            fresh = indigo.devices[dev.id]
        except (KeyError, TypeError):
            fresh = dev
        self._note_unproven_thermostat(fresh)
        return True

    # ── Built from the documents, not yet proven ─────────────────────────────

    def _note_unproven_thermostat(self, dev):
        """Say once per thermostat that its cooling, presets or fan modes are
        built from zigbee2mqtt's documents and not yet proven. Remembered in
        the device's props BEFORE it is said, so a write that fails cannot
        make it a line at every start."""
        try:
            props = dev.pluginProps
            if dev.deviceTypeId != "z2mThermostat" or props.get(UNPROVEN_PROP):
                return
            extras = [words for flag, words in EXTRA_FLAGS
                      if z2m_helpers._payload_bool(props.get(flag)) is True]
            if not extras:
                return
            self._rewrite_props(dev, lambda p: p.__setitem__(UNPROVEN_PROP, True))
        except Exception as e:
            log_activity(self, f"{dev.name}: could not record the not-yet-proven "
                               f"note ({e}), so it was not given")
            return
        log(f"{dev.name}: this thermostat has {_join(extras)}. The plugin's "
            f"support for {'that is' if len(extras) == 1 else 'those is'} built "
            f"from zigbee2mqtt's documents and not yet proven on a real device. "
            f"Please say how it behaves, good or bad, at {ISSUES_URL}")
