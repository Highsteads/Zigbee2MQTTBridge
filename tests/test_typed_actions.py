#! /usr/bin/env python
# -*- coding: utf-8 -*-
# Filename:    test_typed_actions.py
# Description: The plugin's own typed actions, Set Color Temperature, Set
#              Brightness / Position and Set Cover Position, report a command
#              the way every other command does: 'sent' in the plugin's log
#              only when the broker took it, an ERROR naming the device when it
#              did not (deep review 07-12-2026, findings 20, 124, 138 and 148).
#              Their dialogs refuse a value the action could not use, with the
#              same bounds the action applies when it runs (152 and 170).
# Author:      CliveS & Claude Opus 5.5
# Date:        07-12-2026

import pytest


def _recorder(plugin, ok=True):
    sent = []

    def fake_publish(topic, payload):
        sent.append((topic, payload))
        return ok

    plugin._publish = fake_publish
    return sent


def _bulb(make_device, **props):
    p = {"friendly_name": "Kitchen Bulb", "has_color_temp": True}
    p.update(props)
    return make_device(4201, "Kitchen Bulb", "z2mLight", pluginProps=p)


def _blind(make_device, **props):
    p = {"friendly_name": "Study Blind"}
    p.update(props)
    return make_device(4202, "Study Blind", "z2mCover", pluginProps=p)


# ── Set Color Temperature ────────────────────────────────────────────────────

def test_colour_temperature_sent_is_logged_as_sent(plugin, make_device, make_action, logs):
    sent = _recorder(plugin)
    dev = _bulb(make_device)
    plugin.action_set_color_temperature(make_action(props={"kelvin": "2700"}), dev)
    assert sent == [("zigbee2mqtt/Kitchen Bulb/set", {"color_temp": 370, "state": "ON"})]
    assert logs.activity_has('sent "Kitchen Bulb" set color temp to 2700K')
    assert logs.at("WARNING") == [] and logs.at("ERROR") == []


def test_colour_temperature_not_handed_over_is_an_error_naming_the_light(
        plugin, make_device, make_action, logs):
    _recorder(plugin, ok=False)
    dev = _bulb(make_device)
    plugin.action_set_color_temperature(make_action(props={"kelvin": "2700"}), dev)
    errors = logs.at("ERROR")
    assert len(errors) == 1 and '"Kitchen Bulb" set color temp to 2700K' in errors[0]
    assert not logs.activity_has('sent "Kitchen Bulb"')


def test_colour_temperature_goes_to_the_lights_own_bridge(plugin, make_device, make_action):
    sent = _recorder(plugin)
    dev = _bulb(make_device, mqtt_prefix="zigbee2mqtt_garage")
    plugin.action_set_color_temperature(make_action(props={"kelvin": "4000"}), dev)
    assert sent[0][0] == "zigbee2mqtt_garage/Kitchen Bulb/set"


# ── Set Brightness / Position ────────────────────────────────────────────────

def test_brightness_sent_is_logged_as_sent(plugin, make_device, make_action, logs):
    sent = _recorder(plugin)
    dev = _bulb(make_device)
    plugin.action_set_brightness(make_action(props={"brightness": "50"}), dev)
    assert sent == [("zigbee2mqtt/Kitchen Bulb/set", {"brightness": 127, "state": "ON"})]
    assert logs.activity_has('sent "Kitchen Bulb" set brightness to 50%')


def test_brightness_not_handed_over_is_an_error_naming_the_light(
        plugin, make_device, make_action, logs):
    _recorder(plugin, ok=False)
    dev = _bulb(make_device)
    plugin.action_set_brightness(make_action(props={"brightness": "50"}), dev)
    errors = logs.at("ERROR")
    assert len(errors) == 1 and '"Kitchen Bulb" set brightness to 50%' in errors[0]
    assert not logs.activity_has('sent "Kitchen Bulb"')


def test_brightness_on_a_blind_sets_its_position(plugin, make_device, make_action, logs):
    sent = _recorder(plugin)
    dev = _blind(make_device)
    plugin.action_set_brightness(make_action(props={"brightness": "30"}), dev)
    assert sent == [("zigbee2mqtt/Study Blind/set", {"position": 30})]
    assert logs.activity_has('sent "Study Blind" set position to 30%')


def test_brightness_on_a_blind_not_handed_over_is_an_error(plugin, make_device,
                                                           make_action, logs):
    _recorder(plugin, ok=False)
    dev = _blind(make_device)
    plugin.action_set_brightness(make_action(props={"brightness": "30"}), dev)
    errors = logs.at("ERROR")
    assert len(errors) == 1 and '"Study Blind" set position to 30%' in errors[0]


# ── Set Cover Position ───────────────────────────────────────────────────────

def test_cover_position_sent_is_logged_as_sent(plugin, make_device, make_action, logs):
    sent = _recorder(plugin)
    dev = _blind(make_device)
    plugin.action_set_cover_position(make_action(props={"position": "75"}), dev)
    assert sent == [("zigbee2mqtt/Study Blind/set", {"position": 75})]
    assert logs.activity_has('sent "Study Blind" set position to 75%')


def test_cover_position_not_handed_over_is_an_error_naming_the_blind(
        plugin, make_device, make_action, logs):
    _recorder(plugin, ok=False)
    dev = _blind(make_device)
    plugin.action_set_cover_position(make_action(props={"position": "75"}), dev)
    errors = logs.at("ERROR")
    assert len(errors) == 1 and '"Study Blind" set position to 75%' in errors[0]
    assert not logs.activity_has('sent "Study Blind"')


# ── the dialogs check the values ─────────────────────────────────────────────

@pytest.mark.parametrize("value", ["2700", " 4000 ", "1000", "10000"])
def test_a_usable_colour_temperature_saves(plugin, value):
    ok, _, errors = plugin.validateActionConfigUi({"kelvin": value}, "setColorTemperature", 1)
    assert ok and "kelvin" not in errors


@pytest.mark.parametrize("value", ["27OO", "", "999", "10001", "2700K", "warm"])
def test_an_unusable_colour_temperature_is_refused(plugin, value):
    ok, _, errors = plugin.validateActionConfigUi({"kelvin": value}, "setColorTemperature", 1)
    assert not ok and "1000" in errors["kelvin"] and "10000" in errors["kelvin"]


@pytest.mark.parametrize("value", ["0", "50", "100", " 7 "])
def test_a_usable_level_saves(plugin, value):
    ok, _, errors = plugin.validateActionConfigUi({"brightness": value}, "setBrightness", 1)
    assert ok and "brightness" not in errors


@pytest.mark.parametrize("value", ["50%", "", "-1", "101", "half"])
def test_an_unusable_level_is_refused(plugin, value):
    ok, _, errors = plugin.validateActionConfigUi({"brightness": value}, "setBrightness", 1)
    assert not ok and "0" in errors["brightness"] and "100" in errors["brightness"]


@pytest.mark.parametrize("value", ["0", "50", "100"])
def test_a_usable_position_saves(plugin, value):
    ok, _, errors = plugin.validateActionConfigUi({"position": value}, "setCoverPosition", 1)
    assert ok and "position" not in errors


@pytest.mark.parametrize("value", ["fifty", "", "-5", "150", "50.5"])
def test_an_unusable_position_is_refused(plugin, value):
    ok, _, errors = plugin.validateActionConfigUi({"position": value}, "setCoverPosition", 1)
    assert not ok and "position" in errors


def test_what_the_dialog_accepts_the_action_sends_unchanged(plugin, make_device,
                                                            make_action):
    """The dialog's bounds are the action's: every value it accepts runs as
    typed, with nothing clamped."""
    sent = _recorder(plugin)
    bulb = _bulb(make_device)
    blind = _blind(make_device)
    for kelvin in ("1000", "10000"):
        assert plugin.validateActionConfigUi({"kelvin": kelvin}, "setColorTemperature", 1)[0]
        plugin.action_set_color_temperature(make_action(props={"kelvin": kelvin}), bulb)
    for level in ("0", "100"):
        assert plugin.validateActionConfigUi({"position": level}, "setCoverPosition", 1)[0]
        plugin.action_set_cover_position(make_action(props={"position": level}), blind)
    assert [p for _, p in sent] == [
        {"color_temp": 1000, "state": "ON"}, {"color_temp": 100, "state": "ON"},
        {"position": 0}, {"position": 100}]


def test_a_value_the_dialog_refuses_is_not_sent_at_run_time(plugin, make_device,
                                                            make_action, logs):
    """An action saved before the dialog checked it still sends nothing it
    cannot read, and says so naming the device."""
    sent = _recorder(plugin)
    bulb = _bulb(make_device)
    plugin.action_set_color_temperature(make_action(props={"kelvin": "27OO"}), bulb)
    assert sent == []
    assert any("Kitchen Bulb" in m for m in logs.at("ERROR"))
