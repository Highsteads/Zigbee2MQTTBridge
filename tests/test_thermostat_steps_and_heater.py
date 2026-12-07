#! /usr/bin/env python
# -*- coding: utf-8 -*-
# Filename:    test_thermostat_steps_and_heater.py
# Description: A Zigbee radiator valve (z2mThermostat), deep review 07-12-2026.
#              Finding 75: Increase / Decrease Heat Setpoint did its sum from 0
#              when the valve had never reported a setpoint, so + sent about
#              1 degree and - a setpoint below zero. It now sends nothing and
#              says why. Finding 69: running_state never reached Indigo's own
#              hvacHeaterIsOn (heatIsOn), so the client, control pages and
#              Heater Is On triggers never saw a valve calling for heat.
#              There is no Zigbee valve in this house: these tests are the proof.
# Author:      CliveS & Claude Opus 5.5
# Date:        07-12-2026

import indigo  # stub
import pytest

PREFIX = "zigbee2mqtt"


class _ThermostatAction:
    def __init__(self, cmd, value=None):
        self.thermostatAction = cmd
        self.actionValue      = value


def _valve(make_device, dev_id=4301, states=None, **props):
    pluginProps = {"friendly_name": "Study Valve", "ieee_address": "0x00124b00deadbe31",
                   "setpoint_key": "current_heating_setpoint"}
    pluginProps.update(props)
    return make_device(dev_id, "Study Valve", "z2mThermostat", pluginProps=pluginProps,
                       states=dict(states or {}))


def _recorder(plugin, monkeypatch):
    sent = []
    plugin.mqtt_connected = True
    monkeypatch.setattr(plugin, "_publish", lambda t, p: sent.append((t, p)) or True)
    return sent


def _step(plugin, dev, up=True, by=1.0):
    cmd = (indigo.kThermostatAction.IncreaseHeatSetpoint if up
           else indigo.kThermostatAction.DecreaseHeatSetpoint)
    plugin.actionControlThermostat(_ThermostatAction(cmd, by), dev)


# ── 75: a step needs a setpoint to step from ─────────────────────────────────

@pytest.mark.parametrize("states", [
    {},                                  # never reported
    {"setpointHeat": 0},                 # Indigo's empty default
    {"setpointHeat": 0.0},
    {"setpointHeat": None},
    {"setpointHeat": ""},
    {"setpointHeat": "not a number"},
    {"setpointHeat": -3.0},
], ids=["absent", "zero", "zero-float", "none", "empty", "word", "negative"])
@pytest.mark.parametrize("up", [True, False], ids=["increase", "decrease"])
def test_no_setpoint_reported_means_nothing_is_sent(plugin, make_device, monkeypatch,
                                                    logs, states, up):
    dev  = _valve(make_device, states=states)
    sent = _recorder(plugin, monkeypatch)
    _step(plugin, dev, up=up)
    assert sent == [], "a made-up setpoint was sent to the valve"
    warnings = logs.at("WARNING")
    assert len(warnings) == 1
    assert "Study Valve" in warnings[0]
    assert "Set Heat Setpoint" in warnings[0], "the warning should say what to use instead"
    assert not logs.activity_has('sent "')


def test_the_warning_is_given_once_while_the_valve_stays_silent(plugin, make_device,
                                                                monkeypatch, logs):
    dev  = _valve(make_device)
    sent = _recorder(plugin, monkeypatch)
    for _ in range(4):
        _step(plugin, dev, up=True)
        _step(plugin, dev, up=False)
    assert sent == []
    assert len(logs.at("WARNING")) == 1, "one warning per valve, not one per press"
    assert logs.activity_has("Study Valve"), "the later presses are still recorded"


def test_the_warning_comes_back_after_the_valve_has_reported(plugin, make_device,
                                                             monkeypatch, logs):
    dev  = _valve(make_device)
    sent = _recorder(plugin, monkeypatch)
    _step(plugin, dev)
    plugin._process_thermostat_state(dev, {"current_heating_setpoint": 19.5})
    _step(plugin, dev, by=0.5)
    assert sent == [(f"{PREFIX}/Study Valve/set", {"current_heating_setpoint": 20.0})]
    # The valve goes quiet again with no setpoint (a reset, a re-pair).
    dev.states["setpointHeat"] = 0
    _step(plugin, dev)
    assert len(logs.at("WARNING")) == 2
    assert len(sent) == 1


def test_a_reported_setpoint_is_stepped_on_the_valves_own_key(plugin, make_device,
                                                              monkeypatch, logs):
    dev  = _valve(make_device, states={"setpointHeat": 18.5},
                  setpoint_key="occupied_heating_setpoint")
    sent = _recorder(plugin, monkeypatch)
    _step(plugin, dev, up=False, by=0.5)
    assert sent == [(f"{PREFIX}/Study Valve/set", {"occupied_heating_setpoint": 18.0})]
    assert not logs.at("WARNING")


def test_a_reported_setpoint_given_as_text_is_still_used(plugin, make_device, monkeypatch):
    dev  = _valve(make_device, states={"setpointHeat": "21"})
    sent = _recorder(plugin, monkeypatch)
    _step(plugin, dev, up=True, by=1)
    assert sent == [(f"{PREFIX}/Study Valve/set", {"current_heating_setpoint": 22.0})]


# ── 69: the valve calling for heat reaches Indigo's own heater state ────────

def test_a_new_valve_is_made_with_the_heater_state(plugin):
    exposes = [{"type": "climate", "features": [
        {"name": "local_temperature", "property": "local_temperature", "type": "numeric",
         "access": 5},
        {"name": "current_heating_setpoint", "property": "current_heating_setpoint",
         "type": "numeric", "access": 7},
        {"name": "running_state", "property": "running_state", "type": "enum", "access": 5,
         "values": ["idle", "heat"]},
    ]}]
    props = plugin._build_plugin_props(
        "z2mThermostat", {"friendly_name": "Study Valve", "ieee_address": "0x00124b00deadbe31"},
        {"vendor": "Example", "model": "TRV-1"}, exposes)
    assert props["ShowCoolHeatEquipmentStateUI"] is True


def test_an_existing_valve_gets_the_heater_state_once_at_start(plugin, make_device,
                                                               monkeypatch):
    monkeypatch.setattr(plugin, "_schedule_state_request", lambda *a, **k: None)
    dev = _valve(make_device, ShowCoolHeatEquipmentStateUI=False)
    writes = []
    real = dev.replacePluginPropsOnServer

    def counting(new_props):
        writes.append(dict(new_props))
        real(new_props)

    dev.replacePluginPropsOnServer = counting
    old = type("Old", (), {"pluginProps": dict(dev.pluginProps)})()
    plugin.deviceStartComm(dev)
    assert dev.pluginProps["ShowCoolHeatEquipmentStateUI"] is True
    assert dev.pluginProps["setpoint_key"] == "current_heating_setpoint"   # nothing lost
    first = len(writes)
    assert first >= 1
    plugin.deviceStartComm(dev)
    assert len(writes) == first, "the prop is written once, not at every start"
    # Not a property that restarts the device's communication (design point 27).
    assert plugin.didDeviceCommPropertyChange(old, dev) is False


@pytest.mark.parametrize("word, heating", [
    ("heat", True), ("HEAT", True), (" heat ", True), ("idle", False), ("Idle", False),
])
def test_running_state_sets_the_heater_state(plugin, make_device, word, heating):
    dev = _valve(make_device, ShowCoolHeatEquipmentStateUI=True)
    plugin._process_thermostat_state(dev, {"running_state": word})
    assert dev.states["hvacHeaterIsOn"] is heating
    assert dev.states["runningState"] == word.strip().lower()


@pytest.mark.parametrize("word", ["cool", "fan_only", None, "", 1, {"a": 1}])
def test_any_other_running_state_leaves_the_heater_state_alone(plugin, make_device, word):
    dev = _valve(make_device, ShowCoolHeatEquipmentStateUI=True,
                 states={"hvacHeaterIsOn": True})
    plugin._process_thermostat_state(dev, {"running_state": word})
    assert dev.states["hvacHeaterIsOn"] is True
    assert not any(k == "hvacHeaterIsOn" for k, _v, _ui in dev.state_writes)


def test_a_valve_without_the_heater_state_is_not_written_and_warns_nothing(
        plugin, make_device, logs):
    """Indigo gives a thermostat hvacHeaterIsOn only with ShowCoolHeatEquipmentStateUI;
    a write before the prop is set would be refused, so none is attempted."""
    dev = _valve(make_device)                       # prop missing
    plugin._process_thermostat_state(dev, {"running_state": "heat"})
    assert dev.states["runningState"] == "heat"
    assert "hvacHeaterIsOn" not in dev.states
    assert not logs.at("WARNING")


def test_without_a_running_state_the_heater_state_is_left_alone(plugin, make_device):
    dev = _valve(make_device, ShowCoolHeatEquipmentStateUI=True,
                 states={"hvacHeaterIsOn": False})
    plugin._process_thermostat_state(dev, {"local_temperature": 19.2})
    assert not any(k == "hvacHeaterIsOn" for k, _v, _ui in dev.state_writes)


@pytest.mark.parametrize("word", [None, "", "   ", 0, 1, False, {"a": 1}, ["heat"]])
def test_a_running_state_with_no_word_is_not_stored(plugin, make_device, word):
    """A null used to be stored as the word 'none'. The state keeps what it
    last held."""
    dev = _valve(make_device, states={"runningState": "heat"})
    plugin._process_thermostat_state(dev, {"running_state": word,
                                           "local_temperature": 19.5})
    assert dev.states["runningState"] == "heat"
    assert not any(k == "runningState" for k, _v, _ui in dev.state_writes)
    assert dev.states["temperatureInput1"] == 19.5, "the rest of the message is used"
