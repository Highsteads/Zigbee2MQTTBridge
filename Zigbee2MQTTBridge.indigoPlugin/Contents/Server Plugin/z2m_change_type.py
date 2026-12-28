#! /usr/bin/env python
# -*- coding: utf-8 -*-
# Filename:    z2m_change_type.py
# Description: Change Device Type (v2.24.0): give one of the plugin's Zigbee
#              devices a different Indigo type in place, so its id, name,
#              folder, zigbee2mqtt name, address and managed settings stay
#              and what points at the device by id keeps pointing at it.
#              The other way to change a type is to delete the device and
#              make it again, which changes the id and makes Indigo delete
#              every trigger that watches it.
#
#              It runs only when a user picks it, from the Change Device
#              Type menu item or the action of the same name. Nothing in the
#              plugin calls it by itself.
#
#              The types offered are those the device's features fit, read
#              from zigbee2mqtt's cached description of it (bridge/devices):
#              a light needs a light part, a contact sensor a contact
#              reading, and so on. The generic sensor fits anything.
#
#              Before the change the dialog and the log list every trigger on
#              a state of this device that the new type does not have. Such a
#              trigger stops running, and the plugin never edits it. A change
#              that takes away controls (from a light, switch, lock,
#              thermostat or cover to a type without them) is refused unless
#              the "Yes, I understand" box is ticked, and so is one made
#              while the triggers could not be read.
#
#              The change is Indigo's own indigo.device.changeDeviceTypeId,
#              called by the plugin that owns the device. Then the capability
#              props are worked out for the new type as at creation, the
#              state list is announced again, the new type's book-keeping
#              states are filled, and the last payload heard from the device
#              this session is handled again as a replayed message, so the
#              new type's states show what the device last said. Nothing is
#              sent to zigbee2mqtt or to the device from here. The replay
#              goes through the message queue marked as retained (design
#              point 22), so it is never a button press, never puts a
#              managed setting back and never starts anything.
#
#              A device whose type a user chose carries the prop type_chosen,
#              and is never converted to a button by itself afterwards. It is
#              written on its own as soon as Indigo has changed the type, so a
#              set-up that fails after that still leaves the device marked.
#
#              v2.24.1 (audit F4): the replay stands in the queue as a
#              NewestPayload and is read when the message thread handles it,
#              so a report heard since the change is never put back by an
#              older one (N1). A feature not in zigbee2mqtt's documented shape
#              is treated as absent when choosing the types that fit (N3).
#
#              NOT YET PROVEN. changeDeviceTypeId from the owning plugin has
#              not been seen working here: on this server the call from a script
#              or another plugin is known to be mishandled, and the owning
#              plugin's call is untested. What Indigo does to state values,
#              the display state and the device's comm on a type change was
#              not measured, so this code does not lean on any of it.
# Author:      CliveS & Claude Fable 5.2; Claude Opus 5.6 (2.27.4)
# Date:        28-12-2026
# Version:     1.0

import threading
import time

import z2m_helpers
from z2m_bridge_tools import _join, _plural
from z2m_detection import _detect_device_type, _interview_unfinished
from z2m_groups import is_group
from z2m_reporting import _ticked
from z2m_secondary import is_secondary

try:
    import indigo  # noqa: F401  — injected by the plugin host at runtime
except ImportError:
    indigo = None


def log(*args, **kwargs):
    return z2m_helpers.log(*args, **kwargs)


def log_activity(*args, **kwargs):
    return z2m_helpers.log_activity(*args, **kwargs)


# (type id, its name in Devices.xml, Indigo's class for it, what it controls).
# tests/test_change_device_type.py holds this table against Devices.xml.
TYPES = (
    ("z2mLight",             "Z2M Light",              "dimmer",     "light"),
    ("z2mRelay",             "Z2M Relay",              "relay",      "switch"),
    ("z2mCover",             "Z2M Cover",              "dimmer",     "cover"),
    ("z2mLock",              "Z2M Lock",               "relay",      "lock"),
    ("z2mThermostat",        "Z2M Thermostat / TRV",   "thermostat", "thermostat"),
    ("z2mButton",            "Z2M Button / Scene",     "sensor",     None),
    ("z2mContactSensor",     "Z2M Contact Sensor",     "sensor",     None),
    ("z2mOccupancySensor",   "Z2M Occupancy Sensor",   "sensor",     None),
    ("z2mWaterLeakSensor",   "Z2M Water Leak Sensor",  "sensor",     None),
    ("z2mTemperatureSensor", "Z2M Temperature Sensor", "sensor",     None),
    ("z2mSoilSensor",        "Z2M Soil Moisture Sensor", "sensor",   None),
    ("z2mSensor",            "Z2M Sensor",             "sensor",     None),
    ("z2mRepeater",          "Z2M Repeater",           "relay",      None),
)
TYPE_NAMES    = {t[0]: t[1] for t in TYPES}
TYPE_CLASS    = {t[0]: t[2] for t in TYPES}
TYPE_CONTROLS = {t[0]: t[3] for t in TYPES}

# The states Indigo itself gives each class of device. The plugin's radio
# sensors do not set SupportsSensorValue, so they have no sensorValue.
NATIVE_STATES = {
    "relay":      {"onOffState"},
    "dimmer":     {"onOffState", "brightnessLevel"},
    "sensor":     {"onOffState"},
    "thermostat": {"temperatureInput1", "temperatureInputsAll", "humidityInput1",
                   "humidityInputsAll", "setpointHeat", "setpointCool",
                   "hvacOperationMode", "hvacOperationModeIsOff",
                   "hvacOperationModeIsHeat", "hvacOperationModeIsCool",
                   "hvacOperationModeIsAuto", "hvacOperationModeIsProgramHeat",
                   "hvacOperationModeIsProgramCool", "hvacOperationModeIsProgramAuto",
                   "hvacFanMode", "hvacFanModeIsAuto", "hvacFanModeIsAlwaysOn",
                   "hvacHeaterIsOn", "hvacCoolerIsOn", "hvacFanIsOn"},
}
LIGHT_ONLY_NATIVE = {"whiteLevel", "whiteLevel2", "whiteTemperature", "redLevel",
                     "greenLevel", "blueLevel"}

NO_TYPE        = "none"
CHOSEN_PROP    = "type_chosen"
REPLAY_SECONDS = 60
# Never copied from the new type's creation props: the device keeps its own.
IDENTITY_PROPS = frozenset({"friendly_name", "ieee_address", "vendor", "model",
                            "power_source"})


class NewestPayload:
    """Stands in the message queue for a type change's replay. The message
    thread swaps it for what the device last reported when it handles it."""

    __slots__ = ("dev_id",)

    def __init__(self, dev_id):
        self.dev_id = dev_id

    def __repr__(self):
        return f"NewestPayload({self.dev_id})"


# ── Which types fit ──────────────────────────────────────────────────────────

def _in_shape(item):
    """A feature as zigbee2mqtt documents it: a dict whose name, property
    and type, where given, are text, whose access, where given, is a whole
    number, and whose features, where given, are a list."""
    if not isinstance(item, dict):
        return False
    if any(not isinstance(item.get(key), (str, type(None)))
           for key in ("name", "property", "type")):
        return False
    if not isinstance(item.get("features"), (list, type(None))):
        return False
    access = item.get("access")
    return access is None or (isinstance(access, int) and not isinstance(access, bool))


def exposes_in_shape(exposes):
    """A copy of `exposes` holding only the features in shape. One out of
    shape is left out with everything inside it."""
    kept = []
    for entry in exposes if isinstance(exposes, list) else []:
        if not _in_shape(entry):
            continue
        entry = dict(entry)
        if "features" in entry and entry["features"] is not None:
            entry["features"] = exposes_in_shape(entry["features"])
        kept.append(entry)
    return kept


def _all_features(entries):
    for entry in entries:
        yield entry
        yield from _all_features(entry.get("features") or [])


def types_that_fit(exposes, router=False):
    """The type ids, in TYPES order, that the features in `exposes` fit.
    A feature not in zigbee2mqtt's documented shape counts as absent."""
    exposes = exposes_in_shape(exposes)
    features = list(_all_features(exposes))
    names = {f.get("name") for f in features}
    tops = {e.get("type") for e in exposes}

    def writable(name, kind):
        return any(f.get("name") == name and f.get("type") == kind
                   and (f.get("access", 0) or 0) & 2 for f in features)

    fits = {
        "z2mLight":             "light" in tops or writable("brightness", "numeric"),
        # A lock's own state is a writable LOCK/UNLOCK: as a relay it would
        # be sent ON and OFF, so a lock is never offered as one.
        "z2mRelay":             "lock" not in tops and (
                                    "switch" in tops or writable("state", "binary")),
        "z2mCover":             "cover" in tops or ("climate" not in tops
                                                    and writable("position", "numeric")),
        "z2mLock":              "lock" in tops,
        "z2mThermostat":        "climate" in tops,
        "z2mButton":            any(f.get("name") == "action" and f.get("type") == "enum"
                                    for f in features),
        "z2mContactSensor":     "contact" in names,
        "z2mOccupancySensor":   bool(names & {"occupancy", "presence"}),
        "z2mWaterLeakSensor":   "water_leak" in names,
        "z2mTemperatureSensor": bool(names & {"temperature", "humidity", "pressure",
                                              "illuminance", "illuminance_lux"}),
        "z2mSoilSensor":        "soil_moisture" in names,
        "z2mSensor":            True,
        "z2mRepeater":          bool(router),
    }
    return [type_id for type_id, _n, _c, _k in TYPES if fits[type_id]]


def _state_base(selector):
    """The state a trigger's selector names: "lastAction.single" watches
    lastAction."""
    return str(selector if selector is not None else "").split(".")[0].strip()


class ChangeTypeMixin:
    """See the file header above."""

    def _init_change_type(self):
        # dev id -> the fields the device last reported this session, kept so
        # a type change can show them on the new type. Memory only.
        self._last_payloads = {}
        self._payload_lock  = threading.Lock()
        # dev id -> until when: what the device last reported is handled
        # once more if Indigo restarts the device after the change.
        self._type_change_replay = {}

    # ── The last payload heard ───────────────────────────────────────────────

    def _remember_payload(self, dev_id, payload):
        """From _process_device_state. A press is an event, not a state, so
        `action` is never kept."""
        if not isinstance(payload, dict) or not payload:
            return
        with self._payload_lock:
            kept = self._last_payloads.setdefault(dev_id, {})
            for key, value in payload.items():
                if key != "action":
                    kept[key] = value

    def _last_payload(self, dev_id):
        with self._payload_lock:
            return dict(self._last_payloads.get(dev_id) or {})

    def _replay_after_type_change(self, dev):
        """From deviceStartComm: if Indigo restarted the device because its
        type changed, what it last reported is queued once more, now that the
        device is routed again."""
        until = self._type_change_replay.pop(dev.id, None)
        if until is not None and time.time() <= until:
            self._queue_replay(dev)

    def _queue_replay(self, dev):
        """Queue the device's last report to be handled again. What it holds
        is read when the message thread reaches it, not now."""
        fname = str(dev.pluginProps.get("friendly_name") or "").strip()
        if not fname or not self._last_payload(dev.id):
            return False
        # Marked retained, as the broker marks history: handled by the
        # message thread like any replayed report, and nothing is published.
        self.msg_queue.put((f"{self._device_prefix(dev)}/{fname}",
                            NewestPayload(dev.id), True))
        return True

    # ── What the dialog shows ────────────────────────────────────────────────

    def _change_type_device(self, value):
        try:
            dev = indigo.devices[int(str(value).strip())]
        except (KeyError, TypeError, ValueError):
            return None
        if (getattr(dev, "pluginId", self.pluginId) != self.pluginId
                or dev.deviceTypeId not in TYPE_NAMES
                or is_secondary(dev) or is_group(dev)):
            return None
        return dev

    def _dialog_type_device(self, valuesDict, targetId):
        dev = self._change_type_device(targetId) if targetId else None
        if dev is None:
            dev = self._change_type_device((valuesDict or {}).get("targetDevice"))
        return dev

    def _type_evidence(self, dev):
        """(zigbee2mqtt's entry, its exposes, None), or (None, None, why the
        device's features cannot be read)."""
        entry = self._bridge_entry_for(dev)
        if entry is None:
            if self._disabled_in_zigbee2mqtt(dev):
                return None, None, "it is disabled in zigbee2mqtt"
            return None, None, ("zigbee2mqtt's device list does not hold it yet "
                                "(run Refresh Device List from MQTT)")
        if _interview_unfinished(entry):
            return None, None, "zigbee2mqtt has not finished interviewing it"
        exposes = (entry.get("definition") or {}).get("exposes")
        if not isinstance(exposes, list):
            return None, None, "zigbee2mqtt lists no features for it"
        return entry, exposes, None

    def _types_for(self, dev):
        """([type ids that fit, without the one it has], the type zigbee2mqtt's
        description suggests, None), or ([], None, why)."""
        entry, exposes, why = self._type_evidence(dev)
        if why:
            return [], None, why
        exposes = exposes_in_shape(exposes)      # one out of shape counts as absent
        fits = types_that_fit(exposes, router=str(entry.get("type") or "") == "Router")
        suggested = _detect_device_type(
            exposes, str((entry.get("definition") or {}).get("model") or ""))
        return [t for t in fits if t != dev.deviceTypeId], suggested, None

    def list_types_that_fit(self, filter="", valuesDict=None, typeId="", targetId=0):
        dev = self._dialog_type_device(valuesDict, targetId)
        if dev is None:
            return [(NO_TYPE, "-- choose a device --")]
        fits, suggested, why = self._types_for(dev)
        if why:
            return [(NO_TYPE, f"-- {why} --")]
        if not fits:
            return [(NO_TYPE, "-- no other type fits its features --")]
        rows = []
        for type_id in fits:
            note = " - what its features suggest" if type_id == suggested else ""
            rows.append((type_id, f"{TYPE_NAMES[type_id]}{note}"))
        return rows

    def list_change_type_triggers(self, filter="", valuesDict=None, typeId="", targetId=0):
        """The triggers that would stop running, one a row, to read."""
        dev = self._dialog_type_device(valuesDict, targetId)
        new_type = str((valuesDict or {}).get("newType") or "").strip()
        if dev is None or new_type not in TYPE_NAMES:
            return [("none", "-- choose a device and a new type --")]
        lost, why = self._triggers_losing_their_state(dev, new_type)
        if why:
            return [("none", f"-- the triggers could not be read: {why} --")]
        if not lost:
            return [("none", "-- no trigger watches a state the new type lacks --")]
        return [(str(trigger_id), f"{name} - watches {state}")
                for trigger_id, name, state in lost]

    def change_type_choice_changed(self, valuesDict=None, typeId="", targetId=0):
        """A new device or type reloads the lists below it. A new device
        clears the type chosen for the last one."""
        if valuesDict is not None:
            dev = self._dialog_type_device(valuesDict, targetId)
            fits = self._types_for(dev)[0] if dev is not None else []
            if str(valuesDict.get("newType") or "") not in fits:
                valuesDict["newType"] = NO_TYPE
        return valuesDict

    # ── States and triggers ──────────────────────────────────────────────────

    def _states_of_type(self, dev, type_id):
        """Every state id a device of `type_id` with this device's props
        would have, or None when Indigo's own list cannot be read."""
        try:
            declared = {str(s["Key"]) for s in self.devicesTypeDict[type_id]["States"]}
        except Exception:
            return None
        states = declared | NATIVE_STATES.get(TYPE_CLASS[type_id], set())
        if type_id == "z2mLight":
            states |= LIGHT_ONLY_NATIVE
        # States made from fields a payload carried stay: their list is a
        # prop of the device, and props are kept.
        for key in str(dev.pluginProps.get("seenDynamicKeys") or "").split(","):
            if key.strip():
                states.add(key.strip())
        return states

    def _triggers_losing_their_state(self, dev, new_type):
        """([(trigger id, name, state)], None) for the Device State Changed
        triggers on this device whose state the new type lacks, or
        ([], why) when they could not be read. Nothing is changed."""
        states = self._states_of_type(dev, new_type)
        if states is None:
            return [], "the new type's states could not be read from Indigo"
        folded = {s.lower() for s in states}
        try:
            triggers = list(indigo.triggers.iter("indigo.devStateChange"))
        except Exception as e:
            return [], f"Indigo would not list them ({e})"
        lost = []
        for trigger in triggers:
            try:
                if int(getattr(trigger, "deviceId", 0) or 0) != dev.id:
                    continue
                state = _state_base(getattr(trigger, "stateSelector", ""))
                name = str(getattr(trigger, "name", "") or f"trigger {trigger.id}")
                trigger_id = trigger.id
            except Exception:
                continue
            if state and state.lower() not in folded:
                lost.append((trigger_id, name, state))
        return sorted(lost, key=lambda row: row[1].lower()), None

    # ── Checking a request ───────────────────────────────────────────────────

    def _check_type_change(self, dev, new_type, understood, errors,
                           device_field="targetDevice"):
        """Fill `errors` when the change may not go ahead. Returns
        (triggers losing their state, why they could not be read)."""
        if dev is None:
            errors[device_field] = "Choose a Zigbee device of this plugin."
            return [], None
        fits, _suggested, why = self._types_for(dev)
        if why:
            errors["newType"] = f"The device's features cannot be read: {why}."
            return [], None
        if new_type == dev.deviceTypeId:
            errors["newType"] = f"It is a {TYPE_NAMES[new_type]} already."
            return [], None
        if new_type not in fits:
            errors["newType"] = "Choose one of the types its features fit."
            return [], None
        lost, unread = self._triggers_losing_their_state(dev, new_type)
        old_controls = TYPE_CONTROLS.get(dev.deviceTypeId)
        if not understood:
            if old_controls and TYPE_CONTROLS.get(new_type) != old_controls:
                errors["understand"] = (
                    f"A {TYPE_NAMES[new_type]} has no {old_controls} controls, so "
                    f"Indigo could no longer control this device. Tick the box if "
                    f"that is what you want.")
            elif unread:
                errors["understand"] = (
                    f"The triggers on this device could not be read ({unread}), so "
                    f"the plugin cannot say which would stop. Tick the box to go "
                    f"ahead anyway.")
        return lost, unread

    def _validate_change_type_action(self, valuesDict, deviceId, errors):
        self._check_type_change(self._change_type_device(deviceId),
                                str(valuesDict.get("newType") or "").strip(),
                                _ticked(valuesDict.get("understand")), errors,
                                device_field="newType")

    # ── Menu and action ──────────────────────────────────────────────────────

    def menu_change_device_type(self, valuesDict=None, typeId=None):
        values = valuesDict or {}
        errors = indigo.Dict()
        dev = self._change_type_device(values.get("targetDevice"))
        new_type = str(values.get("newType") or "").strip()
        lost, unread = self._check_type_change(dev, new_type,
                                               _ticked(values.get("understand")), errors)
        if len(errors):
            return (False, valuesDict, errors)
        self._change_device_type(dev, new_type, lost, unread)
        return True

    def action_change_device_type(self, action, dev=None, callerWaitingForResult=None):
        dev = self._action_device(action, dev, "Change Device Type")
        if dev is None:
            return
        errors = indigo.Dict()
        new_type = str(action.props.get("newType") or "").strip()
        lost, unread = self._check_type_change(
            self._change_type_device(dev.id), new_type,
            _ticked(action.props.get("understand")), errors,
            device_field="newType")
        if len(errors):
            for field in list(errors.keys()):
                log(f"{dev.name}: Change Device Type changed nothing: "
                    f"{errors[field]}", level="WARNING")
            return
        self._change_device_type(dev, new_type, lost, unread)

    # ── The change ───────────────────────────────────────────────────────────

    def _change_device_type(self, dev, new_type, lost, unread):
        """Change one device's type in place. Every check has passed."""
        old_type, name = dev.deviceTypeId, dev.name
        entry, exposes, why = self._type_evidence(dev)
        if why:
            log(f"{name}: Change Device Type changed nothing: {why}.", level="WARNING")
            return False
        old_states = set(dev.states.keys())
        for _trigger_id, trigger_name, state in lost:
            log(f"{name}: the trigger \"{trigger_name}\" watches {state}, which a "
                f"{TYPE_NAMES[new_type]} does not have. It will stop running until "
                f"you point it at another state. The plugin has not changed it.",
                level="WARNING")
        if unread:
            log(f"{name}: the triggers on it could not be read ({unread}), so check "
                f"by hand any that watch one of its states.", level="WARNING")
        try:
            indigo.device.changeDeviceTypeId(dev, new_type)
            dev = indigo.devices[dev.id]
        except Exception as e:
            log(f"{name}: Indigo would not change its type to "
                f"{TYPE_NAMES[new_type]}: {e}. Nothing was changed.", level="ERROR")
            return False
        if dev.deviceTypeId != new_type:
            log(f"{name}: Indigo did not change its type: it is still a "
                f"{TYPE_NAMES.get(dev.deviceTypeId, dev.deviceTypeId)}. Nothing "
                f"else was changed.", level="ERROR")
            return False
        # On its own, before the set-up below: if that fails, the device is
        # still marked as a type a user chose (audit F4, N4).
        try:
            self._rewrite_props(dev, lambda props: props.__setitem__(CHOSEN_PROP, True))
            dev = indigo.devices[dev.id]
        except Exception as e:
            self.exception_handler(e, log_failing_statement=True,
                                   context=f"{name}: marking its type as chosen")
        try:
            dev = self._settle_new_type(dev, old_type, entry,
                                        exposes_in_shape(exposes), old_states)
        except Exception as e:
            self.exception_handler(e, log_failing_statement=True,
                                   context=f"{name} after its type changed")
            log(f"{name}: it is now a {TYPE_NAMES[new_type]}, but the plugin could "
                f"not finish setting it up. Disable and enable the device, then "
                f"run Refresh Device Capabilities.", level="ERROR")
            return False
        shown = "what the device last reported is being shown on it"
        if self._queue_replay(dev):
            self._type_change_replay[dev.id] = time.time() + REPLAY_SECONDS
        else:
            shown = "its readings fill in as the device reports"
        stops = (f" {_plural(len(lost), 'trigger')} on it "
                 f"{'watches a state' if len(lost) == 1 else 'watch states'} it no "
                 f"longer has ({_join(n for _i, n, _s in lost)})." if lost else "")
        log(f"{name}: changed from {TYPE_NAMES.get(old_type, old_type)} to "
            f"{TYPE_NAMES[new_type]}. Its id, name, folder, zigbee2mqtt name and "
            f"settings are kept, nothing was sent to the device, and {shown}.{stops}")
        return True

    def _settle_new_type(self, dev, old_type, entry, exposes, old_states):
        """Give a device whose type has just changed what creation would
        have given it. Returns the device, fetched afresh."""
        new_type = dev.deviceTypeId
        definition = entry.get("definition") or {}
        target = self._build_plugin_props(new_type, entry, definition, exposes)
        old_only = set(self._build_plugin_props(old_type, entry, definition, exposes))
        for key in IDENTITY_PROPS:
            target.pop(key, None)
            old_only.discard(key)
        old_only -= set(target)

        def change(props):
            for key in old_only:
                props.pop(key, None)      # the old type's flags mean nothing now
            props.update(target)
            props[CHOSEN_PROP] = True

        self._rewrite_props(dev, change)
        dev = indigo.devices[dev.id]
        self._apply_indigo_subtype(dev)
        if new_type == "z2mLight":
            self._apply_light_capabilities(dev)
        dev = indigo.devices[dev.id]
        dev.stateListOrDisplayStateIdChanged()
        dev = indigo.devices[dev.id]
        self._ensure_device_states(dev)
        dev = indigo.devices[dev.id]
        # A state the old type did not have has never been reported: say so
        # in place of a zero or a false. A state that came across keeps what
        # it holds, and only a number with no text is labelled.
        fresh = set(dev.states.keys()) - old_states
        self._label_unreported_readings(dev, new=True, only=fresh)
        self._label_unreported_readings(dev)
        return indigo.devices[dev.id]

