#! /usr/bin/env python
# -*- coding: utf-8 -*-
# Filename:    indigo_stub.py
# Description: Minimal stand-in for the `indigo` module used inside Indigo's
#              embedded Python interpreter. Lets plugin.py import outside the
#              Indigo host so the pure-helper functions and the static / mock-able
#              instance methods can be unit-tested. NOT a runtime replacement —
#              it raises if a method is called that the tests have not explicitly
#              stubbed.
# Author:      CliveS & Claude Opus 4.7
# Date:        25-05-2026
# Version:     1.0

from __future__ import annotations

import copy
import datetime as _datetime
import os
import sys
import tempfile
import types


# ── enum-like containers ─────────────────────────────────────────────────────

class _Enum:
    """Tiny enum stand-in — every attribute access returns a unique sentinel.

    Real Indigo enums are opaque objects; tests only care that the same constant
    compares equal to itself. We back them with a stable string token so
    ``indigo.kSensorAction.RequestStatus`` always returns the same value across
    accesses, and so test failures print something meaningful.
    """

    def __init__(self, namespace: str):
        self._namespace = namespace
        self._values: dict[str, str] = {}

    def __getattr__(self, name: str) -> str:
        if name.startswith("_"):
            raise AttributeError(name)
        if name not in self._values:
            self._values[name] = f"{self._namespace}.{name}"
        return self._values[name]


kDeviceAction        = _Enum("kDeviceAction")


class _StrictEnum(_Enum):
    """An _Enum that refuses names the real Indigo enum lacks, so a test fails
    where Indigo would raise AttributeError (2.17.1: kDimmerRelayAction has no
    RequestStatus, and the permissive stub let that through)."""

    def __init__(self, namespace: str, members):
        super().__init__(namespace)
        self._members = frozenset(members)

    def __getattr__(self, name: str) -> str:
        if not name.startswith("_") and name not in self._members:
            raise AttributeError(f"indigo.{self._namespace} has no {name}")
        return super().__getattr__(name)


# Live members of indigo.kDimmerRelayAction on Indigo 2025.2.0 (05-10-2026).
kDimmerRelayAction   = _StrictEnum("kDimmerRelayAction",
                                   ("TurnOn", "TurnOff", "Toggle", "SetBrightness",
                                    "BrightenBy", "DimBy", "SetColorLevels",
                                    "AllOff", "AllLightsOn", "AllLightsOff"))
kSensorAction        = _Enum("kSensorAction")
kUniversalAction     = _Enum("kUniversalAction")
kThermostatAction    = _Enum("kThermostatAction")
kDimmerDeviceSubType = _Enum("kDimmerDeviceSubType")
kSensorDeviceSubType = _Enum("kSensorDeviceSubType")
kRelayDeviceSubType  = _Enum("kRelayDeviceSubType")
kStateImageSel       = _Enum("kStateImageSel")
kProtocol            = _Enum("kProtocol")
kHvacMode            = _Enum("kHvacMode")
# Live members of indigo.kFanMode (tests/test_indigo_names_exist.py).
kFanMode             = _StrictEnum("kFanMode", ("AlwaysOn", "Auto"))


# ── server-side log / Dict ────────────────────────────────────────────────────

class _Server:
    def __init__(self):
        self.log_lines: list[tuple[str, str]] = []
        # Attributes that plugin_utils.log_startup_banner reads from indigo.server.
        self.version    = "2025.2.0"
        self.apiVersion = "3.4"

    def log(self, message: str, level: str = "INFO", type: str | None = None):  # noqa: A002
        self.log_lines.append((level, str(message)))

    # The versioned Indigo folder. Never a shared path such as /tmp: the
    # plugin's default backup folder sits beside it, and a backup holds the
    # Zigbee network key. conftest points it into each test's own scratch
    # folder; anywhere else it is a fresh folder made for the run (deep
    # review 07-12-2026, finding 133).
    install_folder = None

    def getInstallFolderPath(self):
        if self.install_folder is None:
            release = ".".join(self.version.split(".")[:2])
            self.install_folder = os.path.join(
                tempfile.mkdtemp(prefix="indigo-stub-"), f"Indigo {release}")
        return self.install_folder

    # No-ops for things plugin code calls but tests don't exercise.
    def getReflectorURL(self):
        return ""


server = _Server()


class Dict:
    """Indigo's own dictionary as Indigo 2025.2 behaves, recorded from a real
    server on 05-10-2026 (deep review 07-12-2026, finding 168). Until then
    this stub was a dict subclass, so code that leaned on dict behaviour
    passed every test and would fail in Indigo. What a test now meets:

    - It is not a dict: isinstance(d, dict) is False, json.dumps refuses it,
      and it is never equal to a dict with the same contents.
    - It has no pop() (nor copy() or setdefault()).
    - A key must be a str that could be an XML tag name. Indigo refuses with
      RuntimeError a key holding a space or starting with a digit or an
      underscore (all measured), or starting with other punctuation or with
      xml in any case (its documentation), and with TypeError a key that is
      not a str. A dot inside a key is fine (measured). Characters other than
      letters, digits and . - _ : were not measured: the stub refuses them,
      as an XML tag name would.
    - A value read from it is a copy, so changing a list or dict read out of
      it changes nothing inside it. Bytes go in as text, and a datetime is
      refused. Indigo turns a list or tuple into an indigo.List, which is not
      a list either. The stub keeps a plain list and has no List class, as
      nothing in the suite stores one (checked 07-12-2026).
    - Keys come back sorted. get, keys, values, items, update, del, len, in,
      to_dict() and dict(d) work.

    The plugin's pluginPrefs, and a FakeDevice's pluginProps (ownerProps) and
    sharedProps, are this class, as in Indigo. A FakeDevice's states stay a
    plain dict: in Indigo they are one of these too, but this stub's own
    state writes and about 145 tests read and compare them as a dict, and the
    plugin only reads them with get, [] and in. Nor does dev.pluginProps hand
    back a fresh copy on each read, as Indigo's does: tests set devices up by
    writing into it. tests/test_indigo_containers.py drives the code that
    takes Indigo's containers from Indigo: the dialog and action callbacks.
    """

    _NAME_CHARS = frozenset("abcdefghijklmnopqrstuvwxyz"
                            "ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789._-:")

    def __init__(self, initial=None, **kwargs):
        self._items = {}
        if initial is not None:
            self.update(initial)
        if kwargs:
            self.update(kwargs)

    @classmethod
    def _check_key(cls, key):
        if not isinstance(key, str):
            raise TypeError(f"indigo.Dict keys are text, not {type(key).__name__}")
        if (not key or not ("a" <= key[0].lower() <= "z")
                or key[:3].lower() == "xml"
                or any(c not in cls._NAME_CHARS for c in key)):
            raise RuntimeError("LowLevelBadParameterError -- illegal XML tag "
                               "name character")

    @classmethod
    def _stored(cls, value):
        """The value as Indigo keeps it, or TypeError for one it cannot."""
        if value is None or isinstance(value, (bool, int, float, str)):
            return value
        if isinstance(value, (bytes, bytearray)):
            return bytes(value).decode("utf-8", "replace")
        if isinstance(value, (list, tuple)):
            return [cls._stored(v) for v in value]
        if isinstance(value, (dict, Dict)):
            return Dict(value)
        if isinstance(value, _datetime.datetime):
            raise TypeError("No registered converter was able to produce a C++ "
                            "rvalue of type CCString from this Python object of "
                            "type datetime.datetime")
        raise TypeError(f"indigo.Dict cannot hold a {type(value).__name__}")

    def __setitem__(self, key, value):
        self._check_key(key)
        self._items[key] = self._stored(value)

    def __getitem__(self, key):
        try:
            return copy.deepcopy(self._items[key])
        except KeyError:
            raise KeyError(f"key {key} not found in dict") from None

    def __delitem__(self, key):
        try:
            del self._items[key]
        except KeyError:
            raise KeyError(f"key {key} not found in dict") from None

    def __contains__(self, key):
        return key in self._items

    def __len__(self):
        return len(self._items)

    def __iter__(self):
        return iter(sorted(self._items))

    def keys(self):
        return sorted(self._items)

    def values(self):
        return [self[k] for k in self.keys()]

    def items(self):
        return [(k, self[k]) for k in self.keys()]

    def get(self, key, default=None):
        return self[key] if key in self._items else default

    def update(self, other=(), **kwargs):
        pairs = other.items() if hasattr(other, "items") else other
        for key, value in list(pairs) + list(kwargs.items()):
            self[key] = value

    def to_dict(self):
        def plain(value):
            if isinstance(value, Dict):
                return value.to_dict()
            if isinstance(value, list):
                return [plain(v) for v in value]
            return value
        return {k: plain(v) for k, v in sorted(self._items.items())}

    def __repr__(self):
        return f"indigo.Dict({self.to_dict()!r})"


# ── PluginBase ───────────────────────────────────────────────────────────────

class PluginBase:
    """Minimal PluginBase. Subclasses only get what tests need."""

    def __init__(self, pluginId, pluginDisplayName, pluginVersion, pluginPrefs):
        self.pluginId          = pluginId
        self.pluginDisplayName = pluginDisplayName
        self.pluginVersion     = pluginVersion
        # Indigo's own container, as in a real plugin (finding 168).
        self.pluginPrefs       = Dict(pluginPrefs if pluginPrefs is not None else {})
        self.debug             = False

        # The logger plugin_utils.install_timestamp_filter attaches to, and the
        # one z2m_helpers.log_activity() writes routine narration into. It now
        # RECORDS what it was given, in `.records` as (level, message) pairs, so
        # a test can assert the narration really did reach the plugin's own log
        # rather than merely vanishing from the Event Log. A no-op stand-in
        # could not tell those two apart, which is the whole point of the split.
        class _Logger:
            def __init__(self):
                self.records = []

            def addFilter(self, *_args, **_kwargs): pass
            def removeFilter(self, *_args, **_kwargs): pass

            def _record(self, level, msg, *_a, **_k):
                self.records.append((level, msg))

            def info(self, msg="", *a, **k):    self._record("INFO", msg, *a, **k)
            def debug(self, msg="", *a, **k):   self._record("DEBUG", msg, *a, **k)
            def warning(self, msg="", *a, **k): self._record("WARNING", msg, *a, **k)
            def error(self, msg="", *a, **k):   self._record("ERROR", msg, *a, **k)

        self.logger = _Logger()

    # Real PluginBase reads Devices.xml into devicesTypeDict when it starts:
    # devicesTypeDict[<type id>]["States"] is that type's <States> as a list
    # of dicts keyed "Key" (Indigo's plugin guide, getDeviceStateList). Built
    # here from the plugin's real Devices.xml.
    @property
    def devicesTypeDict(self):
        if not _DECLARED_STATE_TYPES:
            _read_declared_states()
        return {type_id: {"States": [{"Key": key, "Type": kind}
                                     for key, kind in states.items()]}
                for type_id, states in _DECLARED_STATE_TYPES.items()}

    # The real one writes pluginPrefs to disk (indigo.server.savePluginPrefs);
    # the stub counts the calls so a test can see a menu saved its choice.
    def savePluginPrefs(self):
        self.prefs_saved = getattr(self, "prefs_saved", 0) + 1

    # plugin.py overrides most of these; PluginBase shouldn't need to do real work.
    # PluginBase's dynamic-ConfigUI hook. The real one (plugin_base.py:1240)
    # returns the type's static ConfigUIRawXml; the stub returns a minimal
    # well-formed document so a mixin overriding it has something to append to.
    device_config_ui_xml = "<?xml version=\"1.0\"?>\n<ConfigUI>\n</ConfigUI>"

    def getDeviceConfigUiXml(self, typeId, devId):
        return self.device_config_ui_xml

    def closedDeviceConfigUi(self, values_dict, user_cancelled, type_id, dev_id):
        return None

    def deviceUpdated(self, *_args, **_kwargs): pass
    def stateListOrDisplayStateIdChanged(self, *_args, **_kwargs): pass

    def getDeviceStateList(self, dev):
        """Return the device's statically-declared states as [{'Key': id}, ...].
        Tests set dev.static_state_keys to control what Devices.xml would declare.
        A fresh list each call (the real one returns a live ref; plugin.py copies
        it before appending dynamic states)."""
        keys = getattr(dev, "static_state_keys", None) or []
        return [{"Key": k} for k in keys]

    # State-dict builders plugin.py's getDeviceStateList override uses to declare
    # dynamic states. Real Indigo returns richer dicts; the 'Key'/'Type' subset is
    # what the tests assert on.
    @staticmethod
    def _state_dict(key, trigger_label, label, type_name):
        return {"Key": key, "TriggerLabel": trigger_label, "StateLabel": label,
                "Type": type_name}

    def getDeviceStateDictForBoolTrueFalseType(self, key, trigger_label, label):
        return self._state_dict(key, trigger_label, label, "BoolTrueFalse")

    def getDeviceStateDictForBoolOnOffType(self, key, trigger_label, label):
        return self._state_dict(key, trigger_label, label, "BoolOnOff")

    def getDeviceStateDictForIntegerType(self, key, trigger_label, label):
        return self._state_dict(key, trigger_label, label, "Integer")

    def getDeviceStateDictForRealType(self, key, trigger_label, label):
        return self._state_dict(key, trigger_label, label, "Real")

    def getDeviceStateDictForStringType(self, key, trigger_label, label):
        return self._state_dict(key, trigger_label, label, "String")

    # Lifecycle hooks the plugin chains via super() — no-ops are enough for tests.
    def sleep(self, *_args, **_kwargs): pass
    def wake_up(self, *_args, **_kwargs): pass
    wakeUp = wake_up
    def prepare_to_sleep(self, *_args, **_kwargs): pass
    prepareToSleep = prepare_to_sleep


# ── Device registry ──────────────────────────────────────────────────────────

# The native states' types. The thermostat ones are as the official device
# class reference gives them (setpointHeat, setpointCool and temperatureInput#
# float, hvacCoolerIsOn boolean; P4 audit, N7). hvacOperationMode is left
# unjudged: its type is the kHvacMode enumeration, and what real Indigo does
# with a plain number or string there has not been measured.
_NATIVE_STATE_TYPES = {
    "onOffState": "Boolean", "brightnessLevel": "Integer",
    "batteryLevel": "Integer", "curEnergyLevel": "Float",
    "accumEnergyTotal": "Float", "hvacHeaterIsOn": "Boolean",
    "hvacCoolerIsOn": "Boolean", "setpointHeat": "Float",
    "setpointCool": "Float", "temperatureInput1": "Float",
    "redLevel": "Float", "greenLevel": "Float", "blueLevel": "Float",
    "whiteTemperature": "Float",
}
_DECLARED_STATE_TYPES = {}
# device type -> {List state id: the option values Devices.xml gives it}.
_DECLARED_LIST_OPTIONS = {}


def _read_declared_states():
    import xml.etree.ElementTree as ET
    from pathlib import Path
    xml_path = (Path(__file__).resolve().parent.parent
                / "Zigbee2MQTTBridge.indigoPlugin" / "Contents"
                / "Server Plugin" / "Devices.xml")
    for device in ET.parse(xml_path).getroot().iter("Device"):
        types, options = {}, {}
        for state in device.iter("State"):
            value_type = state.find("ValueType")
            if value_type is None:
                continue
            kind = (value_type.text or "").strip() or "List"
            types[state.get("id")] = kind
            if kind == "List":
                options[state.get("id")] = {
                    option.get("value") for option in value_type.iter("Option")}
        _DECLARED_STATE_TYPES[device.get("id")] = types
        _DECLARED_LIST_OPTIONS[device.get("id")] = options


def declared_state_types(device_type_id):
    """{state id: 'Boolean' | 'Integer' | 'Float' | 'String' | 'List'} as
    Devices.xml declares them for one device type. Read once."""
    if not _DECLARED_STATE_TYPES:
        _read_declared_states()
    return _DECLARED_STATE_TYPES.get(device_type_id, {})


def declared_list_options(device_type_id):
    """{List state id: set of its option values} for one device type."""
    if not _DECLARED_STATE_TYPES:
        _read_declared_states()
    return _DECLARED_LIST_OPTIONS.get(device_type_id, {})


class FakeDevice:
    """Sufficient for the plugin's read paths and to capture state writes.

    Mimics the relevant subset of indigo.Device for tests. State writes go into
    ``self.states`` and ``self.state_writes`` (a list of every write so order-
    sensitive tests can assert on it).
    """

    all_dropped_batches = []      # every refused batch in the test, any device

    def __init__(self, id, name, deviceTypeId, pluginProps=None, states=None,
                 onState=False, brightness=0, sensorValue=None,
                 displayStateId="onOffState", subType="", static_state_keys=None,
                 folderId=0, enabled=True):
        self.id              = id
        self.name            = name
        self.deviceTypeId    = deviceTypeId
        self.folderId        = folderId
        self.enabled         = enabled
        self.static_state_keys = static_state_keys or []   # Devices.xml static states
        # Indigo's own container, as on a real device (finding 168). States
        # stay a plain dict: see the note on Dict above.
        self.pluginProps     = Dict(pluginProps or {})
        self.ownerProps      = self.pluginProps           # alias used by plugin code
        self.states          = states or {}
        self._add_native_states()   # Indigo gives them at creation too (v2.25.0)
        self.state_writes    = []                         # list of (key, value, ui)
        self.batch_writes    = []                         # one (keys, clearErrorState) per updateStatesOnServer call
        self.dropped_batches = []                         # (keys, (key, value, type)) per refused batch
        self.onState         = onState
        self.brightness      = brightness
        self.sensorValue     = sensorValue
        self.displayStateId  = displayStateId
        self.subType         = subType
        self.pluginId        = "com.clives.indigoplugin.z2mbridge"
        # As the plugin sets them (_compute_light_native_flags): SupportsColor
        # is on for a colour OR a white-temperature bulb, SupportsRGB only for
        # colour. A stub that had supportsColor follow has_color alone could not
        # see a white-only bulb handed red, green and blue (deep review 66).
        has_color            = bool(pluginProps and pluginProps.get("has_color"))
        has_color_temp       = bool(pluginProps and pluginProps.get("has_color_temp"))
        self.supportsColor   = has_color or has_color_temp
        self.supportsRGB     = has_color
        self.supportsWhiteTemperature = has_color_temp
        self.errorState      = ""
        self.error_writes    = []                         # every setErrorStateOnServer call
        self.sharedProps     = Dict()
        self.shared_writes   = 0

    def replaceSharedPropsOnServer(self, props):
        self.sharedProps = Dict(props)
        self.shared_writes += 1

    # Native attributes exist ONLY while the matching Supports* property is set
    # — Indigo's conditional inheritance, the same rule that governs
    # sensorValue and onOffState.  Modelling it here is the point: a stub that
    # accepted these writes unconditionally would pass whether or not the
    # plugin ever sets the property, which is exactly the bug worth catching.
    _CONDITIONAL_NATIVE_STATES = {
        "batteryLevel":     "SupportsBatteryLevel",
        "curEnergyLevel":   "SupportsEnergyMeterCurPower",
        "accumEnergyTotal": "SupportsEnergyMeter",
        # A thermostat's heatIsOn is False "if the corresponding state
        # dev.states['hvacHeaterIsOn'] is not present", and the docs check
        # ShowCoolHeatEquipmentStateUI for support. Whether Indigo refuses the
        # write without it is not measured; refusing is the safe model.
        "hvacHeaterIsOn":   "ShowCoolHeatEquipmentStateUI",
        "hvacCoolerIsOn":   "ShowCoolHeatEquipmentStateUI",
        # The cool setpoint and the fan mode belong to a thermostat that says
        # it has them. Whether Indigo refuses the write without the prop is
        # not measured either; refusing is again the safe model.
        "setpointCool":     "SupportsCoolSetpoint",
        "hvacFanMode":      "SupportsHvacFanMode",
    }

    # ── server-side methods plugin.py calls on the device object ─────────────

    def refreshFromServer(self):
        return None

    def setErrorStateOnServer(self, value):
        # Real Indigo turns the state column red; None clears it.
        self.errorState = "" if value is None else str(value)
        self.error_writes.append(value)

    def updateStateOnServer(self, key, value, uiValue=None, clearErrorState=True,
                            **_kwargs):
        # Optional strictness (v1.9.22, stub-drift fix): real Indigo REJECTS a
        # write to a state key that isn't declared. Tests opt in by setting
        # dev.strict_states = True after declaring static_state_keys (and any
        # dynamic keys via pluginProps seenDynamicKeys) — the permissive default
        # keeps the existing suite behaviour.
        gate = self._CONDITIONAL_NATIVE_STATES.get(key)
        if gate is not None and not self.pluginProps.get(gate, False):
            # Enforced whether or not strict_states is on: this one is not
            # about XML declaration, it is Indigo refusing a native attribute
            # the device has not been given.
            raise KeyError(f"native state '{key}' does not exist on "
                           f"{self.name} — {gate} is not set")
        if getattr(self, "strict_states", False):
            declared = set(self.static_state_keys)
            declared.update(k for k in self.pluginProps.get(
                "seenDynamicKeys", "").split(",") if k)
            declared.update({"onOffState", "brightnessLevel", "sensorValue",
                             "redLevel", "greenLevel", "blueLevel",
                             "whiteTemperature"})   # native class states
            declared.update(self._CONDITIONAL_NATIVE_STATES)   # gated above
            if key not in declared:
                raise KeyError(f"state key '{key}' not declared on {self.name} "
                               f"(real Indigo rejects this write)")
        self.states[key]    = value
        # A state's display text lives beside it as "<key>.ui", and only
        # while one was given: a plain write retires the old text. Without
        # this a 'Not reported yet' label could never be seen to go when the
        # first real reading arrived.
        if uiValue is not None:
            self.states[f"{key}.ui"] = str(uiValue)
        else:
            self.states.pop(f"{key}.ui", None)
        self.state_writes.append((key, value, uiValue))
        if key == "onOffState":
            self.onState = bool(value)
        # Real Indigo clears the device's error state on every state write
        # unless told not to (v2.10.0).  A stub that left it alone hid the
        # whole class of fault where a routine write wipes a real error.
        if clearErrorState:
            self.errorState = ""

    # Real Indigo takes a batch whole or not at all: one value whose type
    # disagrees with the state's declared type and the server refuses the
    # lot. Applied key by key (Woad's way, and this stub's until the P3
    # audit, N4) a handler value of the wrong type could sink a real batch
    # and no test would see it. With typed_batches on, such a batch is
    # dropped and recorded in dropped_batches. conftest turns it on for
    # every test and fails any test that dropped one it did not expect.
    typed_batches = False

    def _batch_type_fault(self, updates):
        """(key, value, declared type) for the first value in a batch that
        the state's declared type cannot hold, or None. Only states declared
        in Devices.xml for this device type, and the native ones, are judged:
        a dynamic state's type is the plugin's own to give, and a key nothing
        declares is judged only under strict_states, where a test says which
        keys its device has (P4 audit, N7).

        A List state takes only one of its options: real Indigo refuses any
        other value as an invalid enumeration value. Whether it then drops
        the rest of the batch has not been measured, so the stub treats it as
        it treats a wrong type, which is enough to fail the test."""
        declared = declared_state_types(self.deviceTypeId)
        options = declared_list_options(self.deviceTypeId)
        for u in updates:
            kind = declared.get(u["key"]) or _NATIVE_STATE_TYPES.get(u["key"])
            if kind is None:
                continue
            value = u["value"]
            if kind == "Boolean":
                ok = isinstance(value, bool)
            elif kind == "Integer":
                ok = isinstance(value, int) and not isinstance(value, bool)
            elif kind == "Float":
                ok = (isinstance(value, (int, float))
                      and not isinstance(value, bool))
            elif kind == "List":
                ok = (isinstance(value, str)
                      and value in options.get(u["key"], {value}))
            else:                               # String
                ok = isinstance(value, str)
            if not ok:
                return (u["key"], value, kind)
        return None

    def updateStatesOnServer(self, updates, clearErrorState=True):
        if self.typed_batches:
            fault = self._batch_type_fault(updates)
            if fault is not None:
                self.dropped_batches.append(([u["key"] for u in updates], fault))
                FakeDevice.all_dropped_batches.append((self.name, fault))
                return
        self.batch_writes.append(([u["key"] for u in updates], clearErrorState))
        for u in updates:
            self.updateStateOnServer(u["key"], u["value"], u.get("uiValue"),
                                     clearErrorState=clearErrorState)

    def replacePluginPropsOnServer(self, new_props):
        # Indigo REPLACES (not merges) — match real behaviour. Stored as
        # Indigo stores it, so a key Indigo would refuse fails the test.
        self.pluginProps = Dict(new_props)
        self.ownerProps  = self.pluginProps
        # Indigo gives the device a native state once its Supports* property
        # is set (conditional inheritance); Woad does not. A test sets
        # dev.server_adds_native_states = False to model a server that never
        # adds them (v2.25.0).
        self._add_native_states()

    def _add_native_states(self):
        if getattr(self, "server_adds_native_states", True):
            for key, gate in self._CONDITIONAL_NATIVE_STATES.items():
                if self.pluginProps.get(gate, False) and key not in self.states:
                    self.states[key] = self._NATIVE_START.get(key, 0)

    _NATIVE_START = {"batteryLevel": 0, "curEnergyLevel": 0.0,
                     "accumEnergyTotal": 0.0, "hvacHeaterIsOn": False,
                     "hvacCoolerIsOn": False, "setpointCool": 0.0,
                     "hvacFanMode": 0}

    def replaceOnServer(self):
        return None

    def stateListOrDisplayStateIdChanged(self):
        # Counted, so a test can see that a new dynamic state was announced
        # to the server (P3 audit, D8). A no-op that could not be observed
        # let the call be deleted with every test still green.
        self.state_list_refreshes = getattr(self, "state_list_refreshes", 0) + 1
        return None


class _DeviceRegistry:
    def __init__(self):
        self._by_id: dict[int, FakeDevice] = {}
        self.folders = _FolderCollection()

    def add(self, dev: FakeDevice):
        self._by_id[dev.id] = dev

    def __getitem__(self, key):
        if isinstance(key, str):
            for d in self._by_id.values():
                if d.name == key:
                    return d
            raise KeyError(key)
        return self._by_id[key]

    def __contains__(self, key):
        # Live-verified on real Indigo: `<id> in indigo.devices` returns False
        # for an unknown id rather than raising. Without this the `in` would
        # fall back to __iter__ and compare an int against device OBJECTS,
        # which is False even for ids that DO exist — a silently wrong answer.
        if isinstance(key, int):
            return key in self._by_id
        return any(d is key or getattr(d, "name", None) == key
                   for d in self._by_id.values())

    def __iter__(self):
        return iter(self._by_id.values())

    def iter(self, *_args, **_kwargs):
        return iter(self._by_id.values())


class _Folder:
    def __init__(self, id, name):
        self.id   = id
        self.name = name


class _FolderCollection(list):
    def __init__(self):
        super().__init__()
        self._next_id = 1

    def create(self, name):
        self._next_id += 1
        f = _Folder(self._next_id, name)
        self.append(f)
        return f

    @property
    def folder(self):
        return self


devices = _DeviceRegistry()


# A second registry-like shim so `indigo.devices.folder.create(...)` works.
class _FolderShim:
    @staticmethod
    def create(name):
        return devices.folders.create(name)


devices.folder = _FolderShim()


# Variable registry — unused but referenced by some plugin paths in passing.
class _Vars:
    def __init__(self): self._by_id = {}
    def __getitem__(self, k): return self._by_id[k]


variables = _Vars()


# Trigger execution stub.
class FakeTrigger:
    """Minimal stand-in for an indigo trigger of ours (v2.1.0 plugin events).

    Only `id`, `name` and `pluginTypeId` are read by the plugin — the last is
    what decides which triggers a raised event executes.
    """

    def __init__(self, id, pluginTypeId, name=None):
        self.id           = id
        self.pluginTypeId = pluginTypeId
        self.name         = name or f"trigger-{id}"


class _TriggerShim:
    """Records executions so tests can assert which triggers fired, and — just
    as importantly — that the wrong ones did not."""

    def __init__(self):
        self.executed = []

    def execute(self, trigger):
        self.executed.append(trigger)

    def reset(self):
        self.executed.clear()


trigger = _TriggerShim()


class FakeStateTrigger:
    """A Device State Changed trigger, as indigo.triggers lists one: the
    device it watches and the state, read by Change Device Type. Only `id`,
    `name`, `deviceId` and `stateSelector` are modelled."""

    def __init__(self, id, name, deviceId, stateSelector):
        self.id            = id
        self.name          = name
        self.deviceId      = deviceId
        self.stateSelector = stateSelector


class _Triggers:
    """indigo.triggers: iter("indigo.devStateChange") gives the Device State
    Changed triggers. A test adds its own with add(); conftest empties the
    collection after each test. Set `refuse` to an exception to have iter()
    raise it, as a host that cannot list triggers would."""

    def __init__(self):
        self._items = []
        self.refuse = None
        self.asked  = []

    def add(self, trigger):
        self._items.append(trigger)
        return trigger

    def clear(self):
        self._items.clear()
        self.refuse = None
        self.asked.clear()

    def iter(self, filter=""):
        self.asked.append(filter)
        if self.refuse is not None:
            raise self.refuse
        if filter not in ("", "indigo.devStateChange"):
            return iter(())
        return iter(list(self._items))

    def __iter__(self):
        return iter(list(self._items))


triggers = _Triggers()


# indigo.device (singular) namespace — create/delete, backed by the registry.
# Tests that need isolation should monkeypatch indigo.device with a fresh
# DeviceShim(devices) rather than a bare Mock (a Mock left on the shared module
# leaks into later tests — seen with an early reclassify test).
class DeviceShim:
    def __init__(self, registry):
        self._registry = registry
        self._next_id = 900000
        self.groups = {}

    def create(self, protocol=None, name="", pluginId="", deviceTypeId="",
               folder=0, props=None, **_kwargs):
        self._next_id += 1
        dev = FakeDevice(id=self._next_id, name=name, deviceTypeId=deviceTypeId,
                         pluginProps=dict(props or {}), folderId=folder)
        self._registry.add(dev)
        return dev

    def groupWithDevice(self, dev_id, target_id=None):
        """Records the grouping. Real Indigo makes the OLDEST member the root
        regardless of argument order, so tests assert on membership only."""
        self.groups.setdefault(target_id, set()).add(dev_id)

    def ungroupDevice(self, dev):
        dev_id = getattr(dev, "id", dev)
        for members in self.groups.values():
            members.discard(dev_id)

    def getGroupList(self, dev_id):
        for root, members in self.groups.items():
            if dev_id == root or dev_id in members:
                return [root] + sorted(members)
        return [dev_id]

    def delete(self, dev):
        dev_id = getattr(dev, "id", dev)
        self._registry._by_id.pop(dev_id, None)

    # indigo.device.enable(dev_or_id, value=True): switch a device's
    # communication on or off (Indigo's scripting reference, base class).
    # Real Indigo then calls the owning plugin's deviceStopComm or
    # deviceStartComm; a test that wants that calls it by hand, as for every
    # other lifecycle step here. `refuse_enable` (an exception) makes the
    # call fail.
    refuse_enable = None

    def enable(self, dev, value=True):
        self.enable_calls = getattr(self, "enable_calls", [])
        if self.refuse_enable is not None:
            raise self.refuse_enable
        dev_id = getattr(dev, "id", dev)
        self._registry._by_id[dev_id].enabled = bool(value)
        self.enable_calls.append((dev_id, bool(value)))

    # indigo.device.changeDeviceTypeId(dev, newTypeId): the owning plugin
    # gives one of its devices another of its types, in place. What real
    # Indigo does to the device's state values on the change has not been
    # measured, so two models are offered and the plugin must be right under
    # both: by default the states are left as they were, and with
    # `type_change_adds_states` the new type's declared states appear at
    # their zero, as they do on a device just made. `refuse_type_change` (an
    # exception) makes the call fail, and `ignore_type_change` makes it
    # return having changed nothing.
    refuse_type_change      = None
    ignore_type_change      = False
    type_change_adds_states = False

    def changeDeviceTypeId(self, dev, new_type_id):
        self.type_changes = getattr(self, "type_changes", [])
        if self.refuse_type_change is not None:
            raise self.refuse_type_change
        dev_id = getattr(dev, "id", dev)
        target = self._registry._by_id[dev_id]
        self.type_changes.append((dev_id, target.deviceTypeId, new_type_id))
        if self.ignore_type_change:
            return
        target.deviceTypeId      = new_type_id
        target.static_state_keys = list(declared_state_types(new_type_id))
        if self.type_change_adds_states:
            zero = {"Boolean": False, "Integer": 0, "Float": 0.0, "String": "",
                    "List": ""}
            for key, kind in declared_state_types(new_type_id).items():
                target.states.setdefault(key, zero.get(kind, ""))


device = DeviceShim(devices)


# ── Module installation helper ───────────────────────────────────────────────

def install():
    """Install this stub as `indigo` in sys.modules. Call from conftest.py
    BEFORE importing plugin.py."""
    mod = types.ModuleType("indigo")
    mod.PluginBase           = PluginBase
    mod.Dict                 = Dict
    mod.server               = server
    mod.devices              = devices
    mod.device               = device
    mod.variables            = variables
    mod.trigger              = trigger
    mod.triggers             = triggers

    mod.kDeviceAction        = kDeviceAction
    mod.kDimmerRelayAction   = kDimmerRelayAction
    mod.kSensorAction        = kSensorAction
    mod.kUniversalAction     = kUniversalAction
    mod.kThermostatAction    = kThermostatAction
    mod.kDimmerDeviceSubType = kDimmerDeviceSubType
    mod.kSensorDeviceSubType = kSensorDeviceSubType
    mod.kRelayDeviceSubType  = kRelayDeviceSubType
    mod.kStateImageSel       = kStateImageSel
    mod.kProtocol            = kProtocol
    mod.kHvacMode            = kHvacMode
    mod.kFanMode             = kFanMode

    sys.modules["indigo"] = mod
    return mod
