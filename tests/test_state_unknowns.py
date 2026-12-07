#! /usr/bin/env python
# -*- coding: utf-8 -*-
# Filename:    test_state_unknowns.py
# Description: A reading the device never gave changes nothing (deep review
#              07-12-2026). A lit light at its lowest level stays on (findings
#              12 and 31). A null or unknown on/off word is no reading, not Off
#              (U2 and 68), and nor is a null cover state, lock state or
#              setpoint. A brightness report without a state leaves an off
#              light alone (67). A colour of x = y = 0 and a colour
#              temperature of 0 mireds are nonsense, not green and 1,000,000 K
#              (150). Only a bulb that has colour gets red, green and blue
#              levels (66). Every test drives the real handler through
#              _process_device_state, as a message from zigbee2mqtt does.
# Author:      CliveS & Claude Opus 5.5
# Date:        07-12-2026

import pytest

PREFIX = "zigbee2mqtt"


def _routed(plugin, make_device, dev_id, name, type_id, states=None, **props):
    p = {"friendly_name": name, "mqtt_prefix": PREFIX}
    p.update(props)
    dev = make_device(dev_id, name, type_id, pluginProps=p, states=dict(states or {}))
    if "onOffState" in (states or {}):
        dev.onState = bool(states["onOffState"])
    plugin.friendly_name_map[(PREFIX, name)] = dev.id
    return dev


def _feed(plugin, name, payload):
    plugin._process_device_state(name, payload, prefix=PREFIX)


def _writes(dev, key):
    return [v for k, v, _ in dev.state_writes if k == key]


# ── 12 and 31: brightness 1 is lit ───────────────────────────────────────────

def test_a_light_at_its_lowest_level_stays_on(plugin, make_device):
    dev = _routed(plugin, make_device, 4301, "Landing Lamp", "z2mLight",
                  states={"onOffState": False, "brightnessLevel": 0})
    _feed(plugin, "Landing Lamp", {"state": "ON", "brightness": 1})
    assert dev.states["onOffState"] is True
    assert dev.states["brightnessLevel"] == 1
    assert False not in _writes(dev, "onOffState"), "never shown off, not even for a moment"


def test_a_light_fading_off_at_zero_still_reads_off(plugin, make_device):
    """Some bulbs publish ON with brightness 0 at the end of a fade to off."""
    dev = _routed(plugin, make_device, 4302, "Landing Lamp", "z2mLight",
                  states={"onOffState": True, "brightnessLevel": 40})
    _feed(plugin, "Landing Lamp", {"state": "ON", "brightness": 0})
    assert dev.states["onOffState"] is False
    assert dev.states["brightnessLevel"] == 0


def test_brightness_1_converts_to_1_and_0_to_0(helpers_mod):
    assert helpers_mod._brightness_255_to_100(1) == 1
    assert helpers_mod._brightness_255_to_100(0) == 0
    assert helpers_mod._brightness_255_to_100(254) == 100


# ── U2 and 68: a null or unknown on/off word is no reading ──────────────────

@pytest.mark.parametrize("word", [None, "", "TOGGLE", "unknown", 7])
def test_a_light_with_no_real_state_keeps_its_state(plugin, make_device, word):
    dev = _routed(plugin, make_device, 4303, "Hall Lamp", "z2mLight",
                  states={"onOffState": True, "brightnessLevel": 80})
    _feed(plugin, "Hall Lamp", {"state": word})
    assert _writes(dev, "onOffState") == []
    assert dev.states["onOffState"] is True


def test_a_light_with_a_null_state_and_a_level_is_not_turned_off(plugin, make_device):
    dev = _routed(plugin, make_device, 4304, "Hall Lamp", "z2mLight",
                  states={"onOffState": True, "brightnessLevel": 80})
    _feed(plugin, "Hall Lamp", {"state": None, "brightness": 153})
    assert _writes(dev, "onOffState") == []
    assert dev.states["brightnessLevel"] == 60


@pytest.mark.parametrize("word", [None, "", "TOGGLE", "unknown"])
def test_a_plug_with_no_real_state_keeps_its_state(plugin, make_device, word):
    dev = _routed(plugin, make_device, 4305, "Fridge Plug", "z2mRelay",
                  states={"onOffState": True})
    _feed(plugin, "Fridge Plug", {"state": word, "power": 85.0})
    assert _writes(dev, "onOffState") == []
    assert dev.states["onOffState"] is True
    assert dev.states["power"] == 85.0, "the rest of the message still counts"


def test_on_and_off_in_any_case_still_count(plugin, make_device):
    dev = _routed(plugin, make_device, 4306, "Fridge Plug", "z2mRelay",
                  states={"onOffState": True})
    _feed(plugin, "Fridge Plug", {"state": "off"})
    assert dev.states["onOffState"] is False
    _feed(plugin, "Fridge Plug", {"state": " On "})
    assert dev.states["onOffState"] is True


def test_a_blind_with_a_null_state_keeps_its_state(plugin, make_device):
    dev = _routed(plugin, make_device, 4307, "Study Blind", "z2mCover",
                  states={"onOffState": True, "coverState": "open"})
    _feed(plugin, "Study Blind", {"state": None})
    assert _writes(dev, "coverState") == []
    assert dev.states["coverState"] == "open"


@pytest.mark.parametrize("bad", ["", "  ", 0, True, {"a": 1}])
def test_a_blind_with_a_state_that_is_not_a_word_keeps_its_state(plugin, make_device, bad):
    dev = _routed(plugin, make_device, 4308, "Study Blind", "z2mCover",
                  states={"onOffState": True, "coverState": "open"})
    _feed(plugin, "Study Blind", {"state": bad})
    assert _writes(dev, "coverState") == []
    assert _writes(dev, "onOffState") == []


def test_a_blind_word_the_plugin_does_not_know_is_shown_as_said(plugin, make_device):
    """The blind's own word is information, so it is shown; it does not open or
    close the blind in Indigo."""
    dev = _routed(plugin, make_device, 4320, "Study Blind", "z2mCover",
                  states={"onOffState": True, "coverState": "open"})
    _feed(plugin, "Study Blind", {"state": "OPENING"})
    assert dev.states["coverState"] == "opening"
    assert _writes(dev, "onOffState") == []


def test_a_blind_still_reports_open_closed_and_stopped(plugin, make_device):
    dev = _routed(plugin, make_device, 4309, "Study Blind", "z2mCover",
                  states={"onOffState": True, "coverState": "open"})
    _feed(plugin, "Study Blind", {"state": "CLOSE"})
    assert dev.states["coverState"] == "close" and dev.states["onOffState"] is False
    _feed(plugin, "Study Blind", {"state": "STOP"})
    assert dev.states["coverState"] == "stop" and dev.states["onOffState"] is False
    _feed(plugin, "Study Blind", {"state": "OPEN"})
    assert dev.states["coverState"] == "open" and dev.states["onOffState"] is True


@pytest.mark.parametrize("bad", [None, "", 3])
def test_a_lock_with_no_real_lock_state_keeps_it(plugin, make_device, bad):
    dev = _routed(plugin, make_device, 4310, "Front Door Lock", "z2mLock",
                  states={"onOffState": True, "lockState": "locked"})
    _feed(plugin, "Front Door Lock", {"lock_state": bad})
    assert _writes(dev, "lockState") == []
    assert dev.states["lockState"] == "locked"
    assert _writes(dev, "onOffState") == []


def test_a_thermostat_with_a_null_setpoint_uses_the_other_key(plugin, make_device):
    dev = _routed(plugin, make_device, 4311, "Study TRV", "z2mThermostat",
                  states={"setpointHeat": 19.0})
    _feed(plugin, "Study TRV", {"current_heating_setpoint": None,
                                "occupied_heating_setpoint": 20.5})
    assert dev.states["setpointHeat"] == 20.5


def test_a_thermostat_with_no_setpoint_at_all_keeps_its_own(plugin, make_device):
    dev = _routed(plugin, make_device, 4312, "Study TRV", "z2mThermostat",
                  states={"setpointHeat": 19.0})
    _feed(plugin, "Study TRV", {"current_heating_setpoint": None, "local_temperature": 18.2})
    assert _writes(dev, "setpointHeat") == []


# ── 67: brightness without a state ───────────────────────────────────────────

def test_a_level_report_on_an_off_light_leaves_it_alone(plugin, make_device):
    dev = _routed(plugin, make_device, 4313, "Desk Lamp", "z2mLight",
                  states={"onOffState": False, "brightnessLevel": 0})
    _feed(plugin, "Desk Lamp", {"brightness": 153})
    assert _writes(dev, "brightnessLevel") == []
    assert _writes(dev, "onOffState") == []


def test_a_level_report_on_a_lit_light_is_its_level(plugin, make_device):
    dev = _routed(plugin, make_device, 4314, "Desk Lamp", "z2mLight",
                  states={"onOffState": True, "brightnessLevel": 20})
    _feed(plugin, "Desk Lamp", {"brightness": 153})
    assert dev.states["brightnessLevel"] == 60
    assert _writes(dev, "onOffState") == []


@pytest.mark.parametrize("bad", [None, "bright", -5])
def test_a_nonsense_level_changes_nothing(plugin, make_device, bad):
    dev = _routed(plugin, make_device, 4315, "Desk Lamp", "z2mLight",
                  states={"onOffState": True, "brightnessLevel": 20})
    _feed(plugin, "Desk Lamp", {"state": "ON", "brightness": bad})
    assert _writes(dev, "brightnessLevel") == []
    assert dev.states["onOffState"] is True


# ── 150: nonsense colours ────────────────────────────────────────────────────

def test_a_colour_of_x_and_y_zero_is_no_colour(plugin, make_device):
    dev = _routed(plugin, make_device, 4316, "Colour Bulb", "z2mLight",
                  states={"onOffState": True, "redLevel": 10, "greenLevel": 20,
                          "blueLevel": 30},
                  has_color=True)
    _feed(plugin, "Colour Bulb", {"state": "ON", "color": {"x": 0, "y": 0}})
    for key in ("redLevel", "greenLevel", "blueLevel"):
        assert _writes(dev, key) == []


def test_a_colour_temperature_of_zero_is_no_reading(plugin, make_device):
    dev = _routed(plugin, make_device, 4317, "White Bulb", "z2mLight",
                  states={"onOffState": True, "whiteTemperature": 2700},
                  has_color_temp=True)
    _feed(plugin, "White Bulb", {"state": "ON", "color_temp": 0})
    assert _writes(dev, "whiteTemperature") == []
    assert _writes(dev, "colorTemp") == []


def test_the_converters_say_no_reading_for_nonsense(helpers_mod):
    assert helpers_mod._xy_to_rgb(0, 0) is None
    assert helpers_mod._xy_to_rgb(0.3, -0.1) is None
    assert helpers_mod._mireds_to_kelvin(0) is None
    assert helpers_mod._mireds_to_kelvin(-10) is None
    assert helpers_mod._mireds_to_kelvin(370) == 2703


# ── 66: red, green and blue only where the bulb has colour ──────────────────

def test_a_white_only_bulb_gets_no_red_green_or_blue(plugin, make_device):
    dev = _routed(plugin, make_device, 4318, "White Bulb", "z2mLight",
                  states={"onOffState": True}, has_color_temp=True)
    assert dev.supportsColor is True and dev.supportsRGB is False   # as Indigo has it
    _feed(plugin, "White Bulb", {"state": "ON", "color": {"x": 0.45, "y": 0.41},
                                 "color_temp": 370})
    for key in ("redLevel", "greenLevel", "blueLevel"):
        assert _writes(dev, key) == []
    assert dev.states["whiteTemperature"] == 2703


def test_a_colour_bulb_still_gets_red_green_and_blue(plugin, make_device):
    dev = _routed(plugin, make_device, 4319, "Colour Bulb", "z2mLight",
                  states={"onOffState": True}, has_color=True, has_color_temp=True)
    _feed(plugin, "Colour Bulb", {"state": "ON", "color": {"x": 0.4, "y": 0.4}})
    for key in ("redLevel", "greenLevel", "blueLevel"):
        assert len(_writes(dev, key)) == 1


def test_a_switch_channel_with_no_real_state_keeps_its_state(plugin, make_device):
    import indigo
    ieee = "0x00124b00deadbe21"
    exposes = [{"type": "switch", "endpoint": ep, "features": [
        {"name": "state", "property": f"state_{ep}", "type": "binary", "access": 7,
         "value_on": "ON", "value_off": "OFF", "endpoint": ep}]} for ep in ("l1", "l2")]
    dev = _routed(plugin, make_device, 4321, "Landing Switch", "z2mRelay",
                  states={"onOffState": False}, ieee_address=ieee)
    plugin.bridge_devices[ieee] = {"ieee_address": ieee, "friendly_name": "Landing Switch",
                                   "_mqtt_prefix": PREFIX, "definition": {"exposes": exposes}}
    plugin._sync_secondaries(dev, {"z2msec_channel_l2": "true"})
    child = indigo.devices[plugin._secondary_dev_id(dev, "channel_l2")]
    _feed(plugin, "Landing Switch", {"state_l1": "OFF", "state_l2": "ON"})
    assert child.states["onOffState"] is True
    before = len(child.state_writes)
    _feed(plugin, "Landing Switch", {"state_l2": "BOGUS"})
    _feed(plugin, "Landing Switch", {"state_l2": ""})
    assert child.state_writes[before:] == []
    assert child.states["onOffState"] is True
