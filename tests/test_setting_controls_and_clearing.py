#! /usr/bin/env python
# -*- coding: utf-8 -*-
# Filename:    test_setting_controls_and_clearing.py
# Description: Which device settings the dialog offers and how a pin is
#              cleared. A device's own controls (on/off, level, colour
#              temperature, a lock or blind, a valve's setpoints and modes) are
#              never offered or put back as settings. A pin the plugin cannot
#              act on, a control or a composite child stored under its name
#              from before 2.11.0, is named once and cleared when the dialog is
#              saved. Clearing a pinned setting stores an explicit blank, so it
#              works whether the host replaces the device's props or merges
#              into them.
# Author:      CliveS & Claude Opus 5.5
# Date:        07-12-2026

import json
from pathlib import Path

import pytest

PREFIX = "zigbee2mqtt"
IEEE   = "0x00124b00deadbe29"

HUE = json.loads((Path(__file__).parent / "zoo_real" / "light_bulb.json")
                 .read_text(encoding="utf-8"))["exposes"]

LOCK = [{"type": "lock", "features": [
    {"type": "binary", "property": "state", "name": "state", "access": 7,
     "value_on": "LOCK", "value_off": "UNLOCK"},
    {"type": "enum", "property": "lock_state", "name": "lock_state", "access": 1,
     "values": ["locked", "unlocked"]}]},
    {"type": "numeric", "property": "auto_relock_time", "name": "auto_relock_time",
     "access": 7, "value_min": 0, "value_max": 3600}]

COVER = [{"type": "cover", "features": [
    {"type": "enum", "property": "state", "name": "state", "access": 7,
     "values": ["OPEN", "CLOSE", "STOP"]},
    {"type": "numeric", "property": "position", "name": "position", "access": 7,
     "value_min": 0, "value_max": 100},
    {"type": "numeric", "property": "tilt", "name": "tilt", "access": 7,
     "value_min": 0, "value_max": 100}]},
    {"type": "binary", "property": "motor_reversal", "name": "motor_reversal",
     "access": 7, "value_on": "ON", "value_off": "OFF"}]

CLIMATE = [{"type": "climate", "features": [
    {"type": "numeric", "property": "occupied_heating_setpoint",
     "name": "occupied_heating_setpoint", "access": 7,
     "value_min": 5, "value_max": 30, "value_step": 0.5},
    {"type": "numeric", "property": "local_temperature", "name": "local_temperature",
     "access": 5},
    {"type": "enum", "property": "system_mode", "name": "system_mode", "access": 7,
     "values": ["off", "heat"]},
    {"type": "numeric", "property": "local_temperature_calibration",
     "name": "local_temperature_calibration", "access": 7,
     "value_min": -5, "value_max": 5, "value_step": 0.1}]}]

SWITCH_2CH = [{"type": "switch", "endpoint": "l1", "features": [
    {"type": "binary", "property": "state_l1", "name": "state", "access": 7,
     "value_on": "ON", "value_off": "OFF"}]},
    {"type": "switch", "endpoint": "l2", "features": [
        {"type": "binary", "property": "state_l2", "name": "state", "access": 7,
         "value_on": "ON", "value_off": "OFF"}]},
    {"type": "enum", "property": "power_on_behavior_l1", "name": "power_on_behavior",
     "access": 7, "values": ["off", "on", "previous"]}]


@pytest.fixture
def sent(plugin, monkeypatch):
    out = []
    monkeypatch.setattr(plugin, "_publish",
                        lambda topic, payload: out.append((topic, payload)) or True)
    monkeypatch.setattr(plugin, "_mqtt_liveness_check", lambda *a, **k: None)
    return out


def _device(plugin, make_device, exposes, type_id="z2mLight", dev_id=2900,
            name="Lounge Lamp", **pins):
    props = {"friendly_name": name, "ieee_address": IEEE, "mqtt_prefix": PREFIX,
             "power_source": "Mains (single phase)"}
    props.update({f"z2mset_{k}": v for k, v in pins.items()})
    dev = make_device(dev_id, name, type_id, pluginProps=props)
    plugin.bridge_devices[IEEE] = {
        "ieee_address": IEEE, "friendly_name": name, "_mqtt_prefix": PREFIX,
        "definition": {"model": "TEST-1", "exposes": exposes}}
    plugin.friendly_name_map[(PREFIX, name)] = dev.id
    plugin.ieee_map[IEEE] = dev.id
    return dev


def _offered(plugin, dev):
    return {plugin._spec_name(s) for s in plugin._managed_settings_for(dev)}


# ── 29: a device's controls are not settings ─────────────────────────────────

def test_a_lights_controls_are_not_offered_and_its_settings_are(plugin, make_device):
    """The real Hue definition: state, brightness and colour temperature are
    what the house switches all day. Start-up colour temperature, power-on
    behaviour and colour (design point 28) stay settings."""
    dev = _device(plugin, make_device, HUE)
    offered = _offered(plugin, dev)
    assert not offered & {"state", "brightness", "color_temp"}
    assert {"color_temp_startup", "power_on_behavior", "color__x", "color__y",
            "color__hue", "color__saturation"} <= offered


def test_the_dialog_has_no_field_for_a_control(plugin, make_device):
    dev = _device(plugin, make_device, HUE)
    xml = plugin._build_settings_fields(dev, plugin._managed_settings_for(dev))
    for control in ("state", "brightness", "color_temp"):
        assert f'id="z2mset_{control}"' not in xml
    assert 'id="z2mset_color_temp_startup"' in xml


@pytest.mark.parametrize("exposes, type_id, kept, dropped", [
    (LOCK, "z2mLock", {"auto_relock_time"}, {"state"}),
    (COVER, "z2mCover", {"motor_reversal"}, {"state", "position", "tilt"}),
    (CLIMATE, "z2mThermostat", {"local_temperature_calibration"},
     {"occupied_heating_setpoint", "system_mode"}),
    (SWITCH_2CH, "z2mRelay", {"power_on_behavior_l1"}, {"state_l1", "state_l2"}),
])
def test_a_lock_blind_valve_or_switch_offers_only_its_settings(
        plugin, make_device, exposes, type_id, kept, dropped):
    dev = _device(plugin, make_device, exposes, type_id=type_id)
    offered = _offered(plugin, dev)
    assert kept <= offered
    assert not offered & dropped


def test_a_pinned_control_is_not_put_back_and_is_named_once(plugin, make_device,
                                                            sent, logs):
    """Pinned 'State: On' before this release: switching the lamp off must
    not switch it back on."""
    dev = _device(plugin, make_device, HUE, state="true")
    plugin._check_setting_drift(dev, {"state": "OFF"})
    plugin._check_setting_drift(dev, {"state": "OFF"})
    assert sent == []
    warned = [m for m in logs.at("WARNING") if "Lounge Lamp" in m]
    assert len(warned) == 1
    assert "'state'" in warned[0] and "controls" in warned[0]
    assert warned[0].isascii()


# ── 154: a composite child stored under its old name ─────────────────────────

def test_an_old_composite_pin_is_named_once_and_never_sent(plugin, make_device,
                                                          sent, logs):
    dev = _device(plugin, make_device, HUE, x="0.4")
    plugin._check_setting_drift(dev, {"color": {"x": 0.1, "y": 0.2}})
    plugin._check_setting_drift(dev, {"color": {"x": 0.1, "y": 0.2}})
    assert sent == []
    warned = [m for m in logs.at("WARNING") if "Lounge Lamp" in m]
    assert len(warned) == 1
    assert "'x'" in warned[0] and "2.11.0" in warned[0] and "Color" in warned[0]
    assert warned[0].isascii()


def test_a_blank_pin_under_an_old_name_says_nothing(plugin, make_device, sent, logs):
    """The house's old keys are all blank (finding 154): no warning for them."""
    dev = _device(plugin, make_device, HUE, x="", state="", brightness="")
    plugin._check_setting_drift(dev, {"state": "OFF", "color": {"x": 0.1}})
    assert sent == []
    assert [m for m in logs.at("WARNING") if "Lounge Lamp" in m] == []


def test_a_saved_dialog_lets_an_old_pin_be_named_again(plugin, make_device,
                                                       sent, logs):
    dev = _device(plugin, make_device, HUE, x="0.4")
    plugin._check_setting_drift(dev, {"color": {"x": 0.1}})
    plugin.closedDeviceConfigUi({}, False, "z2mLight", dev.id)
    plugin._check_setting_drift(dev, {"color": {"x": 0.1}})
    assert len([m for m in logs.at("WARNING") if "2.11.0" in m]) == 2


def test_saving_the_dialog_clears_pins_that_cannot_work(plugin, make_device):
    dev = _device(plugin, make_device, HUE, x="0.4", state="true",
                  color__x="0.3")
    ok, values = plugin.validateDeviceConfigUi(dict(dev.pluginProps), "z2mLight",
                                               dev.id)
    assert ok is True
    assert values["z2mset_x"] == "" and values["z2mset_state"] == ""
    assert values["z2mset_color__x"] == "0.3", "a working pin is kept"


def test_pins_are_left_alone_while_the_device_list_is_missing(plugin, make_device):
    """Without the definition nothing is known about what the pins mean."""
    dev = _device(plugin, make_device, HUE, x="0.4", state="true")
    plugin.bridge_devices.clear()
    _, values = plugin.validateDeviceConfigUi(dict(dev.pluginProps), "z2mLight",
                                              dev.id)
    assert values["z2mset_x"] == "0.4" and values["z2mset_state"] == "true"


# ── U6 and U9: clearing a pin works on any host ──────────────────────────────

def _saved(stored, returned, host):
    """What a host keeps after the dialog: replacing the props with what
    validateDeviceConfigUi returned, or merging that into them."""
    if host == "replace":
        return dict(returned)
    merged = dict(stored)
    merged.update(returned)
    return merged


@pytest.mark.parametrize("host", ["replace", "merge"])
def test_clearing_a_pinned_setting_stops_it_being_managed_on_any_host(
        plugin, make_device, sent, host):
    dev = _device(plugin, make_device, HUE, power_on_behavior="on")
    values = dict(dev.pluginProps)
    values["z2mset_power_on_behavior"] = ""      # '-- not managed --'
    ok, returned = plugin.validateDeviceConfigUi(values, "z2mLight", dev.id)
    assert ok is True
    assert returned["z2mset_power_on_behavior"] == ""
    dev.replacePluginPropsOnServer(_saved(dev.pluginProps, returned, host))
    assert "power_on_behavior" not in plugin._intended_settings(dev.pluginProps)
    plugin._check_setting_drift(dev, {"power_on_behavior": "off"})
    assert sent == []


def test_a_blank_that_was_never_stored_is_still_dropped(plugin, make_device):
    dev = _device(plugin, make_device, HUE)
    _, returned = plugin.validateDeviceConfigUi(
        {"z2mset_power_on_behavior": "", "z2mset_color_temp_startup": " ",
         "friendly_name": "Lounge Lamp"}, "z2mLight", dev.id)
    assert "z2mset_power_on_behavior" not in returned
    assert "z2mset_color_temp_startup" not in returned


def test_a_new_device_drops_every_blank(plugin):
    """A device being made has nothing stored, so nothing needs clearing."""
    _, returned = plugin.validateDeviceConfigUi(
        {"z2mset_power_on_behavior": ""}, "z2mLight", 0)
    assert returned == {}
