#! /usr/bin/env python
# -*- coding: utf-8 -*-
# Filename:    test_thermostat_cooling_presets_fan.py
# Description: A Zigbee thermostat that can do more than heat. The plugin reads
#              the thermostat's own lists from zigbee2mqtt's definition of it
#              (system_mode, preset and fan_mode values, and whether it has an
#              occupied_cooling_setpoint) and offers Indigo's Cool mode, a cool
#              setpoint, Indigo's two fan modes and a Set Thermostat Preset
#              action only where the device lists them. A radiator valve that
#              lists none of them must behave exactly as it did.
#
#              BUILT FROM THE DOCUMENTS, NOT YET PROVEN. No thermostat of any
#              of these kinds was on hand, so nothing here was captured from a
#              real device. The shape of each fixture (the fields a climate, a
#              fan, an enum and a numeric feature carry, and the access numbers
#              1 published, 2 set, 4 get) follows zigbee-herdsman-converters'
#              src/lib/exposes.ts (MIT licence, Copyright (c) 2018 Koen
#              Kanters). The values each device lists are from zigbee2mqtt's
#              own documents, read on 08-12-2026: the guide's "Exposes" page
#              for the climate example and each model's page under
#              zigbee2mqtt.io/devices/. No field was invented. Addresses are
#              made up.
# Author:      CliveS & Claude Fable 5.2
# Date:        08-12-2026
# Version:     1.0

import xml.etree.ElementTree as ET

import indigo  # stub
import pytest
from conftest import SERVER_DIR, FakeAction

import z2m_climate as climate

HOUSE = "zigbee2mqtt"


def _num(name, access, low=None, high=None, step=None, unit="°C"):
    feature = {"type": "numeric", "name": name, "label": name.replace("_", " ").capitalize(),
               "property": name, "access": access, "unit": unit}
    if low is not None:
        feature.update({"value_min": low, "value_max": high, "value_step": step})
    return feature


def _enum(name, values, access, prop=None):
    return {"type": "enum", "name": name, "label": name.replace("_", " ").capitalize(),
            "property": prop or name, "values": list(values), "access": access}


# Danfoss Ally 014G2461 (zigbee2mqtt.io/devices/014G2461.html): a radiator
# valve that only heats. Climate: local_temperature, occupied_heating_setpoint
# 5 to 35, system_mode "heat" alone, pi_heating_demand, running_state idle or
# heat. It stands for every heat-only valve.
HEAT_ONLY = [
    {"type": "climate", "features": [
        _num("occupied_heating_setpoint", 7, 5, 35, 0.5),
        _num("local_temperature", 5),
        _enum("system_mode", ["heat"], 7),
        _num("pi_heating_demand", 1, unit="%"),
        _enum("running_state", ["idle", "heat"], 5),
    ]},
    _num("battery", 1, unit="%"),
    _num("linkquality", 1, unit="lqi"),
]

# The climate example on zigbee2mqtt's "Exposes" guide page: heat, cool and
# auto, both setpoints from 7 to 30, presets hold and program, and a fan mode
# feature named "mode" whose property is fan_mode. It stands for a full
# heating and cooling thermostat.
HEAT_COOL = [
    {"type": "climate", "features": [
        _num("occupied_heating_setpoint", 7, 7, 30, 0.5),
        _num("occupied_cooling_setpoint", 7, 7, 30, 0.5),
        _num("local_temperature", 3),
        _enum("system_mode", ["off", "auto", "heat", "cool"], 7),
        _enum("preset", ["hold", "program"], 7),
        _enum("running_state", ["idle", "heat", "cool"], 3),
        _enum("mode", ["off", "low", "medium", "high", "on", "auto", "smart"], 7,
              prop="fan_mode"),
    ]},
    _num("linkquality", 1, unit="lqi"),
]

# Owon AC201 air conditioner controller (zigbee2mqtt.io/devices/AC201.html).
# Climate: system_mode off, heat, cool, auto, dry and fan_only, both setpoints
# 8 to 30, ac_louver_position, local_temperature. Its fan is a SEPARATE fan
# expose: fan_state ON or OFF and fan_mode low, medium, high, on or auto. No
# presets. The page does not list ac_louver_position's values, so that
# feature is left out here.
AIR_CON = [
    {"type": "climate", "features": [
        _enum("system_mode", ["off", "heat", "cool", "auto", "dry", "fan_only"], 7),
        _num("occupied_heating_setpoint", 7, 8, 30, 1),
        _num("occupied_cooling_setpoint", 7, 8, 30, 1),
        _num("local_temperature", 5),
    ]},
    {"type": "fan", "features": [
        {"type": "binary", "name": "state", "label": "State", "property": "fan_state",
         "access": 7, "value_on": "ON", "value_off": "OFF"},
        _enum("mode", ["low", "medium", "high", "on", "auto"], 7, prop="fan_mode"),
    ]},
    _num("linkquality", 1, unit="lqi"),
]

# Aqara SRTS-A01 radiator valve (zigbee2mqtt.io/devices/SRTS-A01.html):
# occupied_heating_setpoint 5 to 30, local_temperature (cannot be read on
# demand), system_mode off or heat, preset manual, away or auto. Presets and
# no cooling.
PRESETS_NO_COOLING = [
    {"type": "climate", "features": [
        _num("occupied_heating_setpoint", 7, 5, 30, 0.5),
        _num("local_temperature", 1),
        _enum("system_mode", ["off", "heat"], 7),
        _enum("preset", ["manual", "away", "auto"], 7),
    ]},
    _num("battery", 1, unit="%"),
    _num("linkquality", 1, unit="lqi"),
]

# Moes BRT-100-TRV (zigbee2mqtt.io/devices/BRT-100-TRV.html): the other
# setpoint name, current_heating_setpoint 0 to 35, which cannot be read on
# demand, system_mode "heat" alone, running_state idle or heat, and presets
# programming, manual, temporary_manual and holiday.
PRESETS_CURRENT_SETPOINT = [
    {"type": "climate", "features": [
        _num("local_temperature", 1),
        _num("current_heating_setpoint", 3, 0, 35, 0.5),
        _num("local_temperature_calibration", 3, -9, 9, 1),
        _enum("system_mode", ["heat"], 3),
        _enum("running_state", ["idle", "heat"], 1),
        _enum("preset", ["programming", "manual", "temporary_manual", "holiday"], 3),
    ]},
    _num("battery", 1, unit="%"),
]

KINDS = {
    "heat only":        ("0x00124b00deadc001", HEAT_ONLY),
    "heat and cool":    ("0x00124b00deadc002", HEAT_COOL),
    "air con":          ("0x00124b00deadc003", AIR_CON),
    "presets":          ("0x00124b00deadc004", PRESETS_NO_COOLING),
    "presets current":  ("0x00124b00deadc005", PRESETS_CURRENT_SETPOINT),
}


class _ThermostatAction:
    def __init__(self, cmd, value=None, mode=None):
        self.thermostatAction = cmd
        self.actionValue      = value
        self.actionMode       = mode


def _published(plugin, monkeypatch):
    out = []
    plugin.mqtt_connected = True
    monkeypatch.setattr(plugin, "_publish", lambda t, p: out.append((t, p)) or True)
    return out


def _made(plugin, make_device, kind, dev_id=5100, cached=True, states=None, name=None):
    """A thermostat as the plugin would create it from this definition."""
    ieee, exposes = KINDS[kind]
    name = name or f"{kind.title()} Stat"
    if cached:
        plugin.bridge_devices[ieee] = {"ieee_address": ieee, "friendly_name": name,
                                       "_mqtt_prefix": HOUSE,
                                       "definition": {"exposes": exposes}}
    props = plugin._build_plugin_props(
        "z2mThermostat", {"friendly_name": name, "ieee_address": ieee},
        {"vendor": "Example", "model": "Model", "exposes": exposes}, exposes)
    props["mqtt_prefix"] = HOUSE
    dev = make_device(dev_id, name, "z2mThermostat", pluginProps=dict(props),
                      states=dict(states or {}))
    plugin.friendly_name_map[(HOUSE, name)] = dev_id
    plugin.ieee_map[ieee] = dev_id
    return dev


def _do(plugin, dev, cmd, value=None, mode=None):
    plugin.actionControlThermostat(_ThermostatAction(cmd, value, mode), dev)


def _mode(plugin, dev, mode):
    _do(plugin, dev, indigo.kThermostatAction.SetHvacMode, mode=mode)


def _fan(plugin, dev, mode):
    _do(plugin, dev, indigo.kThermostatAction.SetFanMode, mode=mode)


def _preset(plugin, dev, preset):
    plugin.action_set_thermostat_preset(FakeAction(props={"preset": preset}), dev)


# ── What the device's own definition lists ───────────────────────────────────

def test_the_lists_are_read_from_each_definition():
    heat = climate.climate_lists(HEAT_ONLY)
    assert heat["modes"] == ["heat"] and heat["presets"] == [] and heat["fan_modes"] == []
    assert heat["cool_key"] is None and heat["fan_key"] is None
    assert heat["heat_keys"] == ["occupied_heating_setpoint"]

    both = climate.climate_lists(HEAT_COOL)
    assert both["modes"] == ["off", "auto", "heat", "cool"]
    assert both["presets"] == ["hold", "program"] and both["preset_key"] == "preset"
    assert both["fan_modes"] == ["off", "low", "medium", "high", "on", "auto", "smart"]
    assert both["fan_key"] == "fan_mode"
    assert both["cool_key"] == "occupied_cooling_setpoint"

    air = climate.climate_lists(AIR_CON)
    assert air["fan_modes"] == ["low", "medium", "high", "on", "auto"], \
        "a fan listed beside the climate entry is this thermostat's fan"
    assert air["presets"] == [] and air["cool_key"] == "occupied_cooling_setpoint"

    presets = climate.climate_lists(PRESETS_CURRENT_SETPOINT)
    assert presets["presets"] == ["programming", "manual", "temporary_manual", "holiday"]
    assert presets["heat_keys"] == ["current_heating_setpoint"]
    assert presets["cool_key"] is None


@pytest.mark.parametrize("exposes", [
    None, [], "climate", [None, 7, "x"], [{"type": "climate"}],
    [{"type": "climate", "features": "none"}],
    [{"type": "climate", "features": [None, {"name": "preset"}, {"type": "enum"},
                                      {"type": "enum", "name": "preset", "values": "manual",
                                       "access": 7},
                                      {"type": "enum", "name": "preset", "access": 7,
                                       "values": [None, 3, "", {"a": 1}]},
                                      {"type": "enum", "name": "system_mode", "access": "7",
                                       "values": ["cool"]},
                                      {"type": "numeric", "name": "occupied_cooling_setpoint",
                                       "access": True}]}],
], ids=["none", "empty", "text", "junk-entries", "no-features", "features-text",
        "junk-features"])
def test_a_definition_that_is_not_as_documented_lists_nothing(exposes):
    lists = climate.climate_lists(exposes)
    assert lists["presets"] == [] and lists["fan_modes"] == []
    assert lists["cool_key"] is None
    assert "cool" not in lists["set_modes"]
    assert climate.detect_thermostat_extras(exposes) == {
        "SupportsCoolSetpoint": False, "SupportsHvacFanMode": False,
        "has_cooling": False, "has_presets": False, "has_fan_modes": False}


def test_a_list_that_cannot_be_set_is_not_offered():
    read_only = [{"type": "climate", "features": [
        _enum("system_mode", ["heat", "cool"], 1),
        _enum("preset", ["manual", "away"], 1),
        _enum("fan_mode", ["on", "auto"], 5),
        _num("occupied_cooling_setpoint", 5, 7, 30, 0.5)]}]
    lists = climate.climate_lists(read_only)
    assert lists["presets"] == [] and lists["fan_modes"] == [] and lists["cool_key"] is None
    assert lists["modes"] == ["heat", "cool"] and lists["set_modes"] == []


# ── The props a new thermostat is made with ──────────────────────────────────

def test_a_heat_only_valve_is_made_exactly_as_before(plugin):
    ieee, exposes = KINDS["heat only"]
    props = plugin._build_plugin_props(
        "z2mThermostat", {"friendly_name": "Valve", "ieee_address": ieee},
        {"vendor": "Danfoss", "model": "014G2461", "exposes": exposes}, exposes)
    # Recorded from the plugin as it stood before this feature (08-12-2026).
    assert dict(props) == {
        "friendly_name": "Valve", "ieee_address": ieee,
        "vendor": "Danfoss", "model": "014G2461", "power_source": "",
        "has_battery": True, "setpoint_key": "occupied_heating_setpoint",
        "NumTemperatureInputs": 1, "NumHumidityInputs": 0,
        "SupportsHeatSetpoint": True, "SupportsCoolSetpoint": False,
        "SupportsHvacOperationMode": True, "SupportsHvacFanMode": False,
        "ShowCoolHeatEquipmentStateUI": True,
        "capabilities_display": "z2mThermostat",
    }
    for key in ("has_cooling", "has_presets", "has_fan_modes", climate.UNPROVEN_PROP):
        assert key not in props, f"a heat-only valve must not gain {key}"
    assert props["SupportsCoolSetpoint"] is False and props["SupportsHvacFanMode"] is False


@pytest.mark.parametrize("kind, cool, fan, flags", [
    ("heat and cool",   True,  True,  {"has_cooling", "has_presets", "has_fan_modes"}),
    ("air con",         True,  True,  {"has_cooling", "has_fan_modes"}),
    ("presets",         False, False, {"has_presets"}),
    ("presets current", False, False, {"has_presets"}),
])
def test_a_new_thermostat_is_given_what_its_definition_lists(plugin, kind, cool, fan, flags):
    ieee, exposes = KINDS[kind]
    props = plugin._build_plugin_props(
        "z2mThermostat", {"friendly_name": "Stat", "ieee_address": ieee},
        {"vendor": "Example", "model": "Model", "exposes": exposes}, exposes)
    assert props["SupportsCoolSetpoint"] is cool
    assert props["SupportsHvacFanMode"] is fan
    assert props["SupportsHeatSetpoint"] is True
    have = {k for k in ("has_cooling", "has_presets", "has_fan_modes") if props.get(k) is True}
    assert have == flags
    assert {k for k in ("has_cooling", "has_presets", "has_fan_modes") if k in props} == flags


def test_fan_modes_without_auto_or_on_do_not_switch_indigos_fan_control_on(plugin):
    speeds = [{"type": "climate", "features": [
        _num("occupied_heating_setpoint", 7, 5, 30, 0.5),
        _enum("system_mode", ["off", "heat"], 7),
        _enum("fan_mode", ["low", "medium", "high"], 7)]}]
    extras = climate.detect_thermostat_extras(speeds)
    assert extras["has_fan_modes"] is True
    assert extras["SupportsHvacFanMode"] is False, \
        "Indigo's Auto and Always On have nothing to map to on this device"


# ── A heat-only valve: nothing changes ───────────────────────────────────────

def test_a_heat_only_valve_takes_heat_auto_off_and_a_setpoint_as_before(
        plugin, make_device, monkeypatch, logs):
    dev = _made(plugin, make_device, "heat only", states={"setpointHeat": 19.0})
    out = _published(plugin, monkeypatch)
    _do(plugin, dev, indigo.kThermostatAction.SetHeatSetpoint, 21)
    _do(plugin, dev, indigo.kThermostatAction.IncreaseHeatSetpoint, 0.5)
    _mode(plugin, dev, indigo.kHvacMode.Heat)
    _mode(plugin, dev, indigo.kHvacMode.HeatCool)
    _mode(plugin, dev, indigo.kHvacMode.Off)
    topic = f"{HOUSE}/{dev.name}/set"
    assert out == [(topic, {"occupied_heating_setpoint": 21.0}),
                   (topic, {"occupied_heating_setpoint": 19.5}),
                   (topic, {"system_mode": "heat"}),
                   (topic, {"system_mode": "auto"}),
                   (topic, {"system_mode": "off"})]
    assert logs.at("WARNING") == [] and logs.at("ERROR") == []


def test_a_heat_only_valve_refuses_everything_it_lacks(plugin, make_device, monkeypatch,
                                                      logs):
    dev = _made(plugin, make_device, "heat only", states={"setpointHeat": 19.0})
    out = _published(plugin, monkeypatch)
    _mode(plugin, dev, indigo.kHvacMode.Cool)
    assert logs.at("WARNING")[-1] == (f"{dev.name}: HVAC mode {indigo.kHvacMode.Cool} not "
                                      f"supported (heat/auto/off only)"), \
        "the wording a heat-only valve has always given"
    _do(plugin, dev, indigo.kThermostatAction.SetCoolSetpoint, 24)
    _do(plugin, dev, indigo.kThermostatAction.IncreaseCoolSetpoint, 1)
    _do(plugin, dev, indigo.kThermostatAction.DecreaseCoolSetpoint, 1)
    _fan(plugin, dev, indigo.kFanMode.Auto)
    _fan(plugin, dev, indigo.kFanMode.AlwaysOn)
    _preset(plugin, dev, "manual")
    assert out == [], "nothing may be sent for what the valve does not list"
    warnings = logs.at("WARNING")
    assert len(warnings) == 7
    assert all(dev.name in w for w in warnings)
    assert sum("cool setpoint" in w for w in warnings) == 3
    assert sum("fan mode" in w for w in warnings) == 2
    assert sum("preset" in w for w in warnings) == 1


def test_a_heat_only_valves_reports_write_what_they_always_wrote(plugin, make_device):
    dev = _made(plugin, make_device, "heat only")
    plugin._process_thermostat_state(dev, {
        "local_temperature": 20.5, "occupied_heating_setpoint": 21, "system_mode": "heat",
        "running_state": "heat", "pi_heating_demand": 40, "battery": 80, "linkquality": 120})
    # Recorded from the plugin as it stood before this feature (08-12-2026).
    assert dev.state_writes == [
        ("temperatureInput1", 20.5, "20.5 °C"), ("setpointHeat", 21.0, "21.0 °C"),
        ("hvacOperationMode", indigo.kHvacMode.Heat, None), ("runningState", "heat", None),
        ("hvacHeaterIsOn", True, None), ("battery", 80, "80 %"),
        ("linkQuality", 120, "120 / 255"), ("batteryLevel", 80, "80%")]
    assert dev.states["hvacOperationMode"] == indigo.kHvacMode.Heat
    assert dev.states["hvacHeaterIsOn"] is True


def test_a_heat_only_valve_is_asked_for_what_it_was_always_asked(plugin, make_device):
    dev = _made(plugin, make_device, "heat only")
    assert plugin._get_payload("z2mThermostat", dev.pluginProps) == {
        "local_temperature": "", "occupied_heating_setpoint": "", "system_mode": ""}


def test_a_stray_cooling_report_does_not_reach_a_heat_only_valve(plugin, make_device, logs):
    """The native states do not exist on it: a write would be refused and, in
    one batch, would take the real readings with it."""
    dev = _made(plugin, make_device, "heat only")
    plugin._process_thermostat_state(dev, {
        "local_temperature": 20.5, "occupied_cooling_setpoint": 25, "fan_mode": "auto",
        "running_state": "cool"})
    written = [w[0] for w in dev.state_writes]
    assert "setpointCool" not in written and "hvacFanMode" not in written
    assert "hvacCoolerIsOn" not in written and "hvacHeaterIsOn" not in written
    assert dev.states["temperatureInput1"] == 20.5
    assert dev.states["runningState"] == "cool" and dev.states["deviceFanMode"] == "auto"
    assert logs.at("WARNING") == [] and logs.at("ERROR") == []


# ── Heating and cooling: every mode and setpoint path ────────────────────────

@pytest.mark.parametrize("kind", ["heat and cool", "air con"])
def test_cool_and_the_three_older_modes_are_sent(plugin, make_device, monkeypatch, logs,
                                                 kind):
    dev = _made(plugin, make_device, kind)
    out = _published(plugin, monkeypatch)
    for mode in (indigo.kHvacMode.Cool, indigo.kHvacMode.Heat, indigo.kHvacMode.HeatCool,
                 indigo.kHvacMode.Off):
        _mode(plugin, dev, mode)
    assert [p for _t, p in out] == [{"system_mode": "cool"}, {"system_mode": "heat"},
                                    {"system_mode": "auto"}, {"system_mode": "off"}]
    assert {t for t, _p in out} == {f"{HOUSE}/{dev.name}/set"}
    assert logs.at("WARNING") == []


def test_a_programme_mode_is_still_refused(plugin, make_device, monkeypatch, logs):
    dev = _made(plugin, make_device, "heat and cool")
    out = _published(plugin, monkeypatch)
    _mode(plugin, dev, indigo.kHvacMode.ProgramCool)
    assert out == []
    assert logs.at("WARNING") == [f"{dev.name}: HVAC mode {indigo.kHvacMode.ProgramCool} "
                                  f"not supported (heat/cool/auto/off only)"]


def test_the_cool_setpoint_is_set_and_stepped_from_what_was_reported(
        plugin, make_device, monkeypatch, logs):
    dev = _made(plugin, make_device, "heat and cool")
    out = _published(plugin, monkeypatch)
    _do(plugin, dev, indigo.kThermostatAction.SetCoolSetpoint, "24.26")
    assert out == [(f"{HOUSE}/{dev.name}/set", {"occupied_cooling_setpoint": 24.3})]
    assert "setpointCool" not in [w[0] for w in dev.state_writes], \
        "the state waits for the device's own report"

    plugin._process_thermostat_state(dev, {"occupied_cooling_setpoint": 25})
    assert dev.states["setpointCool"] == 25.0
    _do(plugin, dev, indigo.kThermostatAction.IncreaseCoolSetpoint, 0.5)
    _do(plugin, dev, indigo.kThermostatAction.DecreaseCoolSetpoint, 2)
    assert [p for _t, p in out[1:]] == [{"occupied_cooling_setpoint": 25.5},
                                        {"occupied_cooling_setpoint": 23.0}]
    assert logs.at("WARNING") == []


@pytest.mark.parametrize("states", [{}, {"setpointCool": 0}, {"setpointCool": None},
                                    {"setpointCool": "warm"}],
                         ids=["absent", "zero", "none", "word"])
def test_a_cool_step_with_no_reported_setpoint_sends_nothing(plugin, make_device,
                                                             monkeypatch, logs, states):
    dev = _made(plugin, make_device, "heat and cool", states=states)
    out = _published(plugin, monkeypatch)
    for _ in range(3):
        _do(plugin, dev, indigo.kThermostatAction.IncreaseCoolSetpoint, 1)
        _do(plugin, dev, indigo.kThermostatAction.DecreaseCoolSetpoint, 1)
    assert out == []
    warnings = logs.at("WARNING")
    assert len(warnings) == 1, "said once per thermostat, not once per press"
    assert dev.name in warnings[0] and "Set Cool Setpoint" in warnings[0]


def test_a_cool_setpoint_that_is_not_a_number_is_refused(plugin, make_device, monkeypatch,
                                                        logs):
    dev = _made(plugin, make_device, "heat and cool")
    out = _published(plugin, monkeypatch)
    for bad in ("warm", None, float("nan"), float("inf")):
        _do(plugin, dev, indigo.kThermostatAction.SetCoolSetpoint, bad)
    assert out == [] and len(logs.at("ERROR")) == 4


def test_the_heat_setpoint_still_goes_to_the_heating_key(plugin, make_device, monkeypatch):
    dev = _made(plugin, make_device, "heat and cool", states={"setpointHeat": 20.0})
    out = _published(plugin, monkeypatch)
    _do(plugin, dev, indigo.kThermostatAction.SetHeatSetpoint, 21)
    _do(plugin, dev, indigo.kThermostatAction.DecreaseHeatSetpoint, 1)
    assert [p for _t, p in out] == [{"occupied_heating_setpoint": 21.0},
                                    {"occupied_heating_setpoint": 19.0}]


# ── Fan modes ────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("kind", ["heat and cool", "air con"])
def test_indigos_two_fan_modes_are_sent_in_the_devices_own_words(plugin, make_device,
                                                                 monkeypatch, logs, kind):
    dev = _made(plugin, make_device, kind)
    out = _published(plugin, monkeypatch)
    _fan(plugin, dev, indigo.kFanMode.Auto)
    _fan(plugin, dev, indigo.kFanMode.AlwaysOn)
    assert out == [(f"{HOUSE}/{dev.name}/set", {"fan_mode": "auto"}),
                   (f"{HOUSE}/{dev.name}/set", {"fan_mode": "on"})]
    assert logs.at("WARNING") == []


def test_a_fan_mode_the_device_does_not_list_is_refused(plugin, make_device, monkeypatch,
                                                       logs):
    ieee = "0x00124b00deadc006"
    exposes = [{"type": "climate", "features": [
        _num("occupied_heating_setpoint", 7, 5, 30, 0.5),
        _enum("system_mode", ["off", "heat", "cool"], 7),
        _enum("fan_mode", ["low", "high", "auto"], 7)]}]
    KINDS["auto fan"] = (ieee, exposes)
    try:
        dev = _made(plugin, make_device, "auto fan")
    finally:
        del KINDS["auto fan"]
    out = _published(plugin, monkeypatch)
    _fan(plugin, dev, indigo.kFanMode.AlwaysOn)
    assert out == []
    warning = logs.at("WARNING")[-1]
    assert dev.name in warning and "low, high and auto" in warning
    _fan(plugin, dev, indigo.kFanMode.Auto)
    assert out == [(f"{HOUSE}/{dev.name}/set", {"fan_mode": "auto"})]


def test_presets_without_cooling_refuse_cool_the_cool_setpoint_and_the_fan(
        plugin, make_device, monkeypatch, logs):
    dev = _made(plugin, make_device, "presets")
    out = _published(plugin, monkeypatch)
    _mode(plugin, dev, indigo.kHvacMode.Cool)
    _do(plugin, dev, indigo.kThermostatAction.SetCoolSetpoint, 24)
    _fan(plugin, dev, indigo.kFanMode.Auto)
    assert out == [] and len(logs.at("WARNING")) == 3


# ── Presets ──────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("kind, preset", [
    ("heat and cool", "program"), ("presets", "away"),
    ("presets current", "temporary_manual")])
def test_a_listed_preset_is_sent_once(plugin, make_device, monkeypatch, logs, kind, preset):
    dev = _made(plugin, make_device, kind)
    out = _published(plugin, monkeypatch)
    _preset(plugin, dev, preset)
    assert out == [(f"{HOUSE}/{dev.name}/set", {"preset": preset})]
    assert "preset" not in dev.states, "the state waits for the device's own report"
    assert logs.at("WARNING") == [] and logs.event == []
    assert logs.activity_has(f'sent "{dev.name}" set preset {preset}')


@pytest.mark.parametrize("wanted", ["holiday", "", None, "none", "AWAY", 3])
def test_a_preset_the_device_does_not_list_is_refused(plugin, make_device, monkeypatch,
                                                     logs, wanted):
    dev = _made(plugin, make_device, "presets")
    out = _published(plugin, monkeypatch)
    _preset(plugin, dev, wanted)
    assert out == []
    warning = logs.at("WARNING")[-1]
    assert dev.name in warning and "manual, away and auto" in warning


def test_the_preset_list_is_the_devices_own(plugin, make_device):
    dev = _made(plugin, make_device, "presets current")
    assert plugin.list_thermostat_presets(targetId=dev.id) == [
        ("programming", "programming"), ("manual", "manual"),
        ("temporary_manual", "temporary manual"), ("holiday", "holiday")]
    plain = _made(plugin, make_device, "heat only", dev_id=5101)
    listed = plugin.list_thermostat_presets(targetId=plain.id)
    assert listed == [(climate.NO_PRESET, listed[0][1])] and "no presets" in listed[0][1]
    assert plugin.list_thermostat_presets(targetId=999999)[0][0] == climate.NO_PRESET
    assert plugin.list_thermostat_presets(targetId="junk")[0][0] == climate.NO_PRESET


def test_the_preset_dialog_refuses_what_the_action_would_refuse(plugin, make_device):
    dev = _made(plugin, make_device, "presets")
    ok, _values, errors = plugin.validateActionConfigUi(
        {"preset": "away"}, "setThermostatPreset", dev.id)
    assert ok is True and len(errors) == 0
    for bad in ("holiday", "", climate.NO_PRESET):
        ok, _values, errors = plugin.validateActionConfigUi(
            {"preset": bad}, "setThermostatPreset", dev.id)
        assert ok is False and "preset" in errors
    plain = _made(plugin, make_device, "heat only", dev_id=5102)
    ok, _values, errors = plugin.validateActionConfigUi(
        {"preset": "manual"}, "setThermostatPreset", plain.id)
    assert ok is False and "lists no presets" in errors["preset"]
    ok, _values, errors = plugin.validateActionConfigUi(
        {"preset": "manual"}, "setThermostatPreset", 0)
    assert ok is False and "preset" in errors


# ── Before zigbee2mqtt's device list has arrived ────────────────────────────

def test_without_the_device_list_the_new_things_are_refused_and_heat_still_goes(
        plugin, make_device, monkeypatch, logs):
    dev = _made(plugin, make_device, "heat and cool", cached=False,
                states={"setpointCool": 24.0})
    out = _published(plugin, monkeypatch)
    _mode(plugin, dev, indigo.kHvacMode.Cool)
    _do(plugin, dev, indigo.kThermostatAction.SetCoolSetpoint, 24)
    _do(plugin, dev, indigo.kThermostatAction.IncreaseCoolSetpoint, 1)
    _fan(plugin, dev, indigo.kFanMode.Auto)
    _preset(plugin, dev, "hold")
    assert out == []
    warnings = logs.at("WARNING")
    assert len(warnings) == 5
    assert all("device list" in w for w in warnings)
    _mode(plugin, dev, indigo.kHvacMode.Heat)
    _do(plugin, dev, indigo.kThermostatAction.SetHeatSetpoint, 20)
    assert [p for _t, p in out] == [{"system_mode": "heat"},
                                    {"occupied_heating_setpoint": 20.0}]


# ── Indigo's states follow the report, never the command ────────────────────

def test_no_state_moves_on_a_command(plugin, make_device, monkeypatch):
    dev = _made(plugin, make_device, "heat and cool", states={"setpointCool": 25.0})
    _published(plugin, monkeypatch)
    before = dict(dev.states)
    _mode(plugin, dev, indigo.kHvacMode.Cool)
    _do(plugin, dev, indigo.kThermostatAction.SetCoolSetpoint, 22)
    _do(plugin, dev, indigo.kThermostatAction.IncreaseCoolSetpoint, 1)
    _fan(plugin, dev, indigo.kFanMode.AlwaysOn)
    _preset(plugin, dev, "hold")
    assert dev.states == before and dev.state_writes == []


def test_the_report_sets_mode_setpoint_fan_and_preset(plugin, make_device):
    dev = _made(plugin, make_device, "heat and cool")
    plugin._process_thermostat_state(dev, {
        "system_mode": "cool", "occupied_cooling_setpoint": 24.5,
        "occupied_heating_setpoint": 19, "fan_mode": "on", "preset": "hold",
        "running_state": "cool", "local_temperature": 26.1})
    assert dev.states["hvacOperationMode"] == indigo.kHvacMode.Cool
    assert dev.states["setpointCool"] == 24.5 and dev.states["setpointHeat"] == 19.0
    assert dev.states["hvacFanMode"] == indigo.kFanMode.AlwaysOn
    assert dev.states["deviceFanMode"] == "on" and dev.states["preset"] == "hold"
    assert dev.states["hvacCoolerIsOn"] is True and dev.states["hvacHeaterIsOn"] is False
    assert dev.states["runningState"] == "cool"

    plugin._process_thermostat_state(dev, {"system_mode": "auto", "fan_mode": "auto",
                                           "running_state": "heat", "preset": "program"})
    assert dev.states["hvacOperationMode"] == indigo.kHvacMode.HeatCool
    assert dev.states["hvacFanMode"] == indigo.kFanMode.Auto
    assert dev.states["hvacCoolerIsOn"] is False and dev.states["hvacHeaterIsOn"] is True
    assert dev.states["preset"] == "program"

    plugin._process_thermostat_state(dev, {"running_state": "idle"})
    assert dev.states["hvacCoolerIsOn"] is False and dev.states["hvacHeaterIsOn"] is False


def test_a_fan_word_indigo_has_no_mode_for_is_shown_and_not_guessed(plugin, make_device):
    dev = _made(plugin, make_device, "air con")
    plugin._process_thermostat_state(dev, {"fan_mode": "auto"})
    plugin._process_thermostat_state(dev, {"fan_mode": "medium"})
    assert dev.states["deviceFanMode"] == "medium"
    assert dev.states["hvacFanMode"] == indigo.kFanMode.Auto, \
        "Indigo has only Auto and Always On: its own state is left as last reported"
    assert [w[0] for w in dev.state_writes].count("hvacFanMode") == 1


def test_a_mode_word_indigo_has_no_mode_for_leaves_the_mode_alone(plugin, make_device):
    dev = _made(plugin, make_device, "air con")
    plugin._process_thermostat_state(dev, {"system_mode": "cool"})
    for word in ("dry", "fan_only"):
        plugin._process_thermostat_state(dev, {"system_mode": word})
    assert dev.states["hvacOperationMode"] == indigo.kHvacMode.Cool
    assert [w[0] for w in dev.state_writes].count("hvacOperationMode") == 1


@pytest.mark.parametrize("payload", [
    {"preset": None}, {"preset": 4}, {"preset": ""}, {"fan_mode": None},
    {"fan_mode": {"a": 1}}, {"occupied_cooling_setpoint": None},
    {"occupied_cooling_setpoint": "warm"}, {"occupied_cooling_setpoint": True},
])
def test_a_report_with_no_word_or_number_writes_nothing(plugin, make_device, payload):
    dev = _made(plugin, make_device, "heat and cool")
    plugin._process_thermostat_state(dev, payload)
    assert dev.state_writes == []


def test_presets_show_on_a_thermostat_without_cooling(plugin, make_device):
    dev = _made(plugin, make_device, "presets")
    plugin._process_thermostat_state(dev, {"preset": "away", "system_mode": "heat"})
    assert dev.states["preset"] == "away"
    written = [w[0] for w in dev.state_writes]
    assert "hvacCoolerIsOn" not in written and "hvacFanMode" not in written


def test_the_whole_message_route_reaches_the_new_states(plugin, make_device):
    dev = _made(plugin, make_device, "heat and cool")
    plugin._process_message(f"{HOUSE}/{dev.name}",
                            {"preset": "hold", "fan_mode": "low", "system_mode": "cool"})
    assert dev.states["preset"] == "hold" and dev.states["deviceFanMode"] == "low"
    assert dev.states["hvacOperationMode"] == indigo.kHvacMode.Cool
    seen = str(dev.pluginProps.get("seenDynamicKeys", "")).split(",")
    assert "preset" not in seen and "deviceFanMode" not in seen, \
        "a declared state is not also captured as a made-up one"
    assert "fanMode" not in seen and "z2mFanMode" not in seen, \
        "fan_mode is handled, so no made-up state shadows Indigo's fanMode"


# ── What the automatic refresh asks for ──────────────────────────────────────

def test_a_cooling_thermostat_is_also_asked_for_what_it_can_be_asked(plugin, make_device):
    dev = _made(plugin, make_device, "heat and cool")
    assert plugin._get_payload("z2mThermostat", dev.pluginProps) == {
        "local_temperature": "", "occupied_heating_setpoint": "", "system_mode": "",
        "occupied_cooling_setpoint": "", "preset": "", "fan_mode": ""}
    aqara = _made(plugin, make_device, "presets", dev_id=5103)
    assert plugin._get_payload("z2mThermostat", aqara.pluginProps) == {
        "local_temperature": "", "occupied_heating_setpoint": "", "system_mode": "",
        "preset": ""}
    moes = _made(plugin, make_device, "presets current", dev_id=5104)
    assert plugin._get_payload("z2mThermostat", moes.pluginProps) == {
        "local_temperature": "", "current_heating_setpoint": "", "system_mode": ""}, \
        "its preset cannot be read on demand, so it is not asked for"


def test_without_the_device_list_only_the_old_three_are_asked_for(plugin, make_device):
    dev = _made(plugin, make_device, "heat and cool", cached=False)
    assert plugin._get_payload("z2mThermostat", dev.pluginProps) == {
        "local_temperature": "", "occupied_heating_setpoint": "", "system_mode": ""}


# ── The once-per-device line: built from the documents, not yet proven ───────

def _start(plugin, monkeypatch, dev):
    monkeypatch.setattr(plugin, "_schedule_state_request", lambda *a, **k: None)
    plugin.deviceStartComm(dev)


@pytest.mark.parametrize("kind, words", [
    ("heat and cool", "cooling, presets and fan modes"),
    ("air con", "cooling and fan modes"),
    ("presets", "presets"),
])
def test_the_not_yet_proven_line_is_said_once_per_thermostat(plugin, make_device,
                                                            monkeypatch, logs, kind, words):
    dev = _made(plugin, make_device, kind)
    _start(plugin, monkeypatch, dev)
    said = [m for m in logs.event_messages if "not yet proven" in m]
    assert len(said) == 1
    assert dev.name in said[0] and words in said[0]
    assert "zigbee2mqtt's documents" in said[0]
    assert "https://github.com/Highsteads/Zigbee2MQTTBridge/issues" in said[0]
    assert dev.pluginProps[climate.UNPROVEN_PROP] is True
    _start(plugin, monkeypatch, dev)
    _start(plugin, monkeypatch, dev)
    assert len([m for m in logs.event_messages if "not yet proven" in m]) == 1
    assert logs.at("WARNING") == [] and logs.at("ERROR") == []


def test_a_heat_only_valve_is_never_given_the_line(plugin, make_device, monkeypatch, logs):
    dev = _made(plugin, make_device, "heat only")
    before = dict(dev.pluginProps)
    _start(plugin, monkeypatch, dev)
    assert not [m for m in logs.event_messages if "proven" in m]
    assert climate.UNPROVEN_PROP not in dev.pluginProps
    assert {k: v for k, v in dev.pluginProps.items() if k in before} == before


def test_the_line_is_not_said_when_it_could_not_be_remembered(plugin, make_device,
                                                             monkeypatch, logs):
    """Said without being recorded, it would be said again at every start."""
    dev = _made(plugin, make_device, "presets")

    def refuse(_props):
        raise RuntimeError("the server would not take the props")

    monkeypatch.setattr(dev, "replacePluginPropsOnServer", refuse)
    plugin._note_unproven_thermostat(dev)
    assert not [m for m in logs.event_messages if "not yet proven" in m]


# ── Existing thermostats: new states, and Refresh Device Capabilities ───────

def test_the_two_new_states_are_declared_for_thermostats_only():
    root = ET.parse(SERVER_DIR / "Devices.xml").getroot()
    have = {}
    for device in root:
        ids = {s.get("id") for s in device.iter("State")}
        if {"preset", "deviceFanMode"} & ids:
            have[device.get("id")] = {
                s.get("id"): s.find("ValueType").text.strip()
                for s in device.iter("State") if s.get("id") in ("preset", "deviceFanMode")}
    assert have == {"z2mThermostat": {"preset": "String", "deviceFanMode": "String"}}


def test_an_existing_thermostat_gets_the_new_states_quietly_at_start(
        plugin, make_device, monkeypatch, logs):
    older = {"messagesPerSec": 0.0, "leaveCount": 0, "networkAddressChanges": 0,
             "updateState": "", "updateAvailable": False, "lastCommandProblem": "",
             "lastCommandProblemTime": ""}
    dev = _made(plugin, make_device, "heat only", states=older)
    _start(plugin, monkeypatch, dev)
    assert logs.activity_has("registered 2 new state(s) added in this version "
                             "(preset, deviceFanMode)")
    assert not [m for m in logs.event_messages if "new state" in m], \
        "every thermostat at once, and routine: the plugin's own log"
    refreshes = dev.state_list_refreshes
    assert refreshes == 1
    dev.states.update({"preset": "", "deviceFanMode": ""})
    _start(plugin, monkeypatch, dev)
    assert dev.state_list_refreshes == refreshes, "only while a state is missing"


def _older(plugin, make_device, kind, dev_id=5200):
    """A thermostat made before this version: no flags beyond the old ones."""
    dev = _made(plugin, make_device, kind, dev_id=dev_id)
    old = {k: v for k, v in dev.pluginProps.items()
           if k not in ("has_cooling", "has_presets", "has_fan_modes")}
    old.update({"SupportsCoolSetpoint": False, "SupportsHvacFanMode": False})
    dev.replacePluginPropsOnServer(old)
    return dev


def test_refresh_device_capabilities_gives_an_older_thermostat_its_extras(
        plugin, make_device, logs):
    dev = _older(plugin, make_device, "heat and cool")
    plugin.refresh_device_capabilities()
    props = indigo.devices[dev.id].pluginProps
    assert props["SupportsCoolSetpoint"] is True and props["SupportsHvacFanMode"] is True
    assert props["has_cooling"] is True and props["has_presets"] is True
    assert props["has_fan_modes"] is True
    assert props["setpoint_key"] == "occupied_heating_setpoint", "nothing else is touched"
    said = [m for m in logs.event_messages if "not yet proven" in m]
    assert len(said) == 1 and dev.name in said[0]
    plugin.refresh_device_capabilities()
    assert len([m for m in logs.event_messages if "not yet proven" in m]) == 1


def test_refresh_device_capabilities_leaves_a_heat_only_valve_alone(plugin, make_device,
                                                                   logs):
    dev = _made(plugin, make_device, "heat only")
    before = dict(dev.pluginProps)
    writes = []
    real = dev.replacePluginPropsOnServer
    dev.replacePluginPropsOnServer = lambda p: (writes.append(1), real(p))[1]
    plugin.refresh_device_capabilities()
    assert writes == [], "no props write for a valve with nothing new"
    assert dict(dev.pluginProps) == before
    assert not [m for m in logs.event_messages if dev.name in m]


def test_a_thermostat_that_lost_a_list_has_the_flag_put_right(plugin, make_device):
    dev = _made(plugin, make_device, "heat and cool")
    ieee = KINDS["heat and cool"][0]
    plugin.bridge_devices[ieee]["definition"]["exposes"] = HEAT_ONLY
    plugin.refresh_device_capabilities()
    props = indigo.devices[dev.id].pluginProps
    assert props["SupportsCoolSetpoint"] is False and props["SupportsHvacFanMode"] is False
    assert props["has_cooling"] is False and props["has_presets"] is False


def test_an_unfinished_interview_takes_nothing_away(plugin, make_device, logs):
    dev = _made(plugin, make_device, "heat and cool")
    ieee = KINDS["heat and cool"][0]
    plugin.bridge_devices[ieee].update({
        "interview_completed": False, "supported": False,
        "definition": {"exposes": [_num("linkquality", 1, unit="lqi")]}})
    before = dict(dev.pluginProps)
    plugin.refresh_device_capabilities()
    assert dict(indigo.devices[dev.id].pluginProps) == before


# ── The action and its dialog ────────────────────────────────────────────────

def test_the_preset_action_is_offered_for_thermostats_only():
    root = ET.parse(SERVER_DIR / "Actions.xml").getroot()
    action = next(a for a in root if a.get("id") == "setThermostatPreset")
    assert action.get("deviceFilter") == "self.z2mThermostat"
    assert action.get("uiPath") == "DeviceActions"
    assert action.find("Name").text == "Set Thermostat Preset"
    assert action.find("CallbackMethod").text == "action_set_thermostat_preset"
    menu = next(f for f in action.iter("Field") if f.get("id") == "preset")
    assert menu.find("List").get("method") == "list_thermostat_presets"


def test_the_action_finds_its_device_from_the_step(plugin, make_device, monkeypatch):
    dev = _made(plugin, make_device, "presets")
    out = _published(plugin, monkeypatch)
    action = FakeAction(props={"preset": "auto"})
    action.deviceId = dev.id
    plugin.action_set_thermostat_preset(action)
    assert out == [(f"{HOUSE}/{dev.name}/set", {"preset": "auto"})]


def test_the_preset_action_is_refused_for_what_is_not_a_thermostat(plugin, make_device,
                                                                  monkeypatch, logs):
    lamp = make_device(5300, "Lamp", "z2mLight",
                       pluginProps={"friendly_name": "Lamp", "mqtt_prefix": HOUSE})
    out = _published(plugin, monkeypatch)
    _preset(plugin, lamp, "away")
    assert out == [] and "not a thermostat" in logs.at("WARNING")[-1]
