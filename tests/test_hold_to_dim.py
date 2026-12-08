#! /usr/bin/env python
# -*- coding: utf-8 -*-
# Filename:    test_hold_to_dim.py
# Description: Start and Stop Brightening or Dimming, and Warmer or Cooler, on
#              lights and light groups, with the safety stop that ends a move
#              a user started when no stop comes.
# Author:      CliveS & Claude Opus 5.5
# Date:        08-12-2026
# Version:     1.0
"""Payloads from zigbee2mqtt's device pages: {"brightness_move": -40} dims at
40 a second, "stop" stops; {"brightness_move_onoff": n} turns on from off;
{"color_temp_move": 60} moves warmer. Made-up addresses."""

import indigo
import pytest

from conftest import FakeAction

HOUSE  = "zigbee2mqtt"
CT     = "0x00124b00deadbe41"
DIMMER = "0x00124b00deadbe42"
PLUG   = "0x00124b00deadbe43"

CT_EXPOSES = [{"type": "light", "features": [
    {"name": "state", "property": "state", "type": "binary", "access": 7},
    {"name": "brightness", "property": "brightness", "type": "numeric", "access": 7},
    {"name": "color_temp", "property": "color_temp", "type": "numeric", "access": 7}]}]
DIMMER_EXPOSES = [{"type": "light", "features": [
    {"name": "state", "property": "state", "type": "binary", "access": 7},
    {"name": "brightness", "property": "brightness", "type": "numeric", "access": 7}]}]
PLUG_EXPOSES = [{"type": "switch", "features": [
    {"name": "state", "property": "state", "type": "binary", "access": 7}]}]


def _published(plugin, monkeypatch, works=True):
    out = []
    monkeypatch.setattr(plugin, "_publish", lambda t, p: out.append((t, p)) or works)
    return out


@pytest.fixture
def lights(plugin, make_device):
    made = {}
    for dev_id, name, type_id, ieee, exposes in (
            (7501, "Lounge Lamp", "z2mLight", CT, CT_EXPOSES),
            (7502, "Hall Dimmer", "z2mLight", DIMMER, DIMMER_EXPOSES),
            (7503, "Lounge Plug", "z2mRelay", PLUG, PLUG_EXPOSES)):
        plugin.bridge_devices[ieee] = {"friendly_name": name, "_mqtt_prefix": HOUSE,
                                       "definition": {"exposes": exposes}}
        made[name] = make_device(dev_id, name, type_id,
                                 pluginProps={"friendly_name": name, "ieee_address": ieee,
                                              "mqtt_prefix": HOUSE})
    plugin.bridge_groups[HOUSE] = {
        5: {"id": 5, "friendly_name": "Downstairs",
            "members": [{"ieee_address": DIMMER}, {"ieee_address": PLUG}]}}
    made["Downstairs"] = make_device(7504, "Downstairs", "z2mGroupLight",
                                     pluginProps={"friendly_name": "Downstairs",
                                                  "group_id": "5", "mqtt_prefix": HOUSE})
    return made


def _start(plugin, dev, kind="brightness", **props):
    action = FakeAction(props=props)
    if kind == "brightness":
        plugin.action_start_brightness_move(action, dev=dev)
    else:
        plugin.action_start_color_temp_move(action, dev=dev)


def test_dimming_sends_a_negative_rate(plugin, lights, monkeypatch):
    out = _published(plugin, monkeypatch)
    _start(plugin, lights["Lounge Lamp"], direction="down", rate="30", safetySeconds="10")
    assert out == [(f"{HOUSE}/Lounge Lamp/set", {"brightness_move": -30})]


def test_turn_on_from_off_uses_the_onoff_move(plugin, lights, monkeypatch):
    out = _published(plugin, monkeypatch)
    _start(plugin, lights["Lounge Lamp"], direction="up", rate="40", turnOn=True,
           safetySeconds="10")
    assert out == [(f"{HOUSE}/Lounge Lamp/set", {"brightness_move_onoff": 40})]


def test_warmer_is_a_positive_colour_temperature_move(plugin, lights, monkeypatch):
    out = _published(plugin, monkeypatch)
    _start(plugin, lights["Lounge Lamp"], "color_temp", direction="warmer", rate="60",
           safetySeconds="10")
    _start(plugin, lights["Lounge Lamp"], "color_temp", direction="cooler", rate="60",
           safetySeconds="10")
    assert [p for _t, p in out] == [{"color_temp_move": 60}, {"color_temp_move": -60}]


def test_the_stops_send_stop(plugin, lights, monkeypatch):
    out = _published(plugin, monkeypatch)
    dev = lights["Lounge Lamp"]
    plugin.action_stop_brightness_move(FakeAction(), dev=dev)
    plugin.action_stop_color_temp_move(FakeAction(), dev=dev)
    assert [p for _t, p in out] == [{"brightness_move": "stop"}, {"color_temp_move": "stop"}]


def test_a_light_without_colour_temperature_refuses_warmer(plugin, lights, monkeypatch, logs):
    out = _published(plugin, monkeypatch)
    _start(plugin, lights["Hall Dimmer"], "color_temp", direction="warmer", rate="40",
           safetySeconds="10")
    assert out == [] and len(logs.at("WARNING")) == 1


def test_a_group_moves_when_a_member_can(plugin, lights, monkeypatch):
    out = _published(plugin, monkeypatch)
    _start(plugin, lights["Downstairs"], direction="up", rate="40", safetySeconds="10")
    assert out == [(f"{HOUSE}/Downstairs/set", {"brightness_move": 40})]
    _start(plugin, lights["Downstairs"], "color_temp", direction="warmer", rate="40",
           safetySeconds="10")
    assert len(out) == 1          # no member has colour temperature


@pytest.mark.parametrize("props", [
    {"direction": "sideways", "rate": "40", "safetySeconds": "10"},
    {"direction": "up", "rate": "0", "safetySeconds": "10"},
    {"direction": "up", "rate": "256", "safetySeconds": "10"},
    {"direction": "up", "rate": "fast", "safetySeconds": "10"},
    {"direction": "up", "rate": "40", "safetySeconds": "0"},
    {"direction": "up", "rate": "40", "safetySeconds": "301"},
    {},
])
def test_odd_fields_send_nothing(plugin, lights, monkeypatch, logs, props):
    out = _published(plugin, monkeypatch)
    _start(plugin, lights["Lounge Lamp"], **props)
    assert out == [] and plugin._move_safety == {}
    assert len(logs.at("ERROR")) == 1


def test_the_safety_stop_comes_when_no_stop_does(plugin, lights, monkeypatch, logs):
    out = _published(plugin, monkeypatch)
    _start(plugin, lights["Lounge Lamp"], direction="up", rate="40", safetySeconds="10")
    due = plugin._move_safety[(7501, "brightness")]["due"]
    plugin._check_move_safety(now=due - 0.5)
    assert len(out) == 1
    plugin._check_move_safety(now=due + 0.1)
    plugin._check_move_safety(now=due + 5)
    assert out[1:] == [(f"{HOUSE}/Lounge Lamp/set", {"brightness_move": "stop"})]
    assert logs.activity_has("No stop came for Lounge Lamp within 10 seconds")


def test_the_stop_cancels_the_safety_stop(plugin, lights, monkeypatch):
    out = _published(plugin, monkeypatch)
    dev = lights["Lounge Lamp"]
    _start(plugin, dev, direction="up", rate="40", safetySeconds="10")
    plugin.action_stop_brightness_move(FakeAction(), dev=dev)
    plugin._check_move_safety(now=10 ** 12)
    assert len(out) == 2


def test_any_later_command_cancels_it(plugin, lights, monkeypatch, make_action):
    out = _published(plugin, monkeypatch)
    dev = lights["Lounge Lamp"]
    _start(plugin, dev, direction="up", rate="40", safetySeconds="10")
    plugin.actionControlDimmer(make_action(deviceAction=indigo.kDimmerRelayAction.TurnOff), dev)
    plugin._check_move_safety(now=10 ** 12)
    assert [p for _t, p in out] == [{"brightness_move": 40}, {"state": "OFF"}]


def test_starting_warmer_leaves_a_dims_safety_stop_alone(plugin, lights, monkeypatch):
    out = _published(plugin, monkeypatch)
    dev = lights["Lounge Lamp"]
    _start(plugin, dev, direction="down", rate="40", safetySeconds="10")
    _start(plugin, dev, "color_temp", direction="warmer", rate="40", safetySeconds="20")
    plugin.action_stop_color_temp_move(FakeAction(), dev=dev)
    plugin._check_move_safety(now=10 ** 12)
    assert [p for _t, p in out] == [{"brightness_move": -40}, {"color_temp_move": 40},
                                    {"color_temp_move": "stop"}, {"brightness_move": "stop"}]


def test_a_command_to_another_light_does_not_cancel_it(plugin, lights, monkeypatch, make_action):
    out = _published(plugin, monkeypatch)
    _start(plugin, lights["Lounge Lamp"], direction="up", rate="40", safetySeconds="10")
    plugin.actionControlDimmer(make_action(deviceAction=indigo.kDimmerRelayAction.TurnOff),
                               lights["Hall Dimmer"])
    plugin._check_move_safety(now=10 ** 12)
    assert out[-1] == (f"{HOUSE}/Lounge Lamp/set", {"brightness_move": "stop"})


def test_a_start_that_was_not_sent_has_no_safety_stop(plugin, lights, monkeypatch):
    _published(plugin, monkeypatch, works=False)
    _start(plugin, lights["Lounge Lamp"], direction="up", rate="40", safetySeconds="10")
    assert plugin._move_safety == {}


def test_the_safety_stop_is_sent_once_even_if_it_fails(plugin, lights, monkeypatch):
    out = _published(plugin, monkeypatch)
    _start(plugin, lights["Lounge Lamp"], direction="up", rate="40", safetySeconds="10")
    monkeypatch.setattr(plugin, "_publish", lambda t, p: out.append((t, p)) and False)
    plugin._check_move_safety(now=10 ** 12)
    plugin._check_move_safety(now=10 ** 12 + 60)
    assert len(out) == 2


def test_the_queue_runs_the_safety_check(plugin, lights, monkeypatch):
    out = _published(plugin, monkeypatch)
    _start(plugin, lights["Lounge Lamp"], direction="up", rate="40", safetySeconds="10")
    plugin._move_safety[(7501, "brightness")]["due"] = 0
    plugin._drain_queue()
    assert out[-1][1] == {"brightness_move": "stop"}


def test_nothing_moves_unless_a_user_starts_it(plugin, lights, monkeypatch):
    out = _published(plugin, monkeypatch)
    for _ in range(3):
        plugin._drain_queue()
    assert out == []


def test_the_dialogs_check_the_light_and_the_fields(plugin, lights):
    def check(type_id, dev_id, values):
        ok, _v, errors = plugin.validateActionConfigUi(indigo.Dict(values), type_id, dev_id)
        return ok, set(errors.keys())
    good = {"direction": "up", "rate": "40", "turnOn": False, "safetySeconds": "10"}
    assert check("startBrightnessMove", 7501, good) == (True, set())
    assert check("startBrightnessMove", 7504, good) == (True, set())
    assert check("startBrightnessMove", 7501, dict(good, rate="999"))[1] == {"rate"}
    assert check("startBrightnessMove", 7501, dict(good, safetySeconds="x"))[1] == {"safetySeconds"}
    warm = {"direction": "warmer", "rate": "40", "safetySeconds": "10"}
    assert check("startColorTempMove", 7501, warm) == (True, set())
    assert check("startColorTempMove", 7502, warm)[1] == {"direction"}
    assert check("startColorTempMove", 7501, dict(warm, direction="up"))[1] == {"direction"}


@pytest.mark.parametrize("field", ["rate", "safetySeconds"])
@pytest.mark.parametrize("raw", ["inf", "-inf", "1e999", "nan"])
def test_a_number_too_large_to_be_one_is_refused_not_raised(plugin, lights, monkeypatch,
                                                            logs, field, raw):
    """float() takes "inf" and int() raises OverflowError on it (2.23.0)."""
    good = {"direction": "up", "rate": "40", "turnOn": False, "safetySeconds": "10"}
    ok, _v, errors = plugin.validateActionConfigUi(
        indigo.Dict(dict(good, **{field: raw})), "startBrightnessMove", 7501)
    assert not ok and set(errors.keys()) == {field}
    out = _published(plugin, monkeypatch)
    _start(plugin, lights["Lounge Lamp"], **dict(good, **{field: raw}))
    assert out == [] and plugin._move_safety == {} and len(logs.at("ERROR")) == 1


def test_the_stop_actions_have_a_window_with_nothing_to_set(plugin, lights):
    """Indigo may read a step made from an action with no window as "not
    completely configured", so each Stop has one that holds a note only
    (2.23.0). It still saves with nothing in it."""
    import os
    import xml.etree.ElementTree as ET
    from conftest import SERVER_DIR
    root = ET.parse(os.path.join(SERVER_DIR, "Actions.xml")).getroot()
    actions = {a.get("id"): a for a in root.iter("Action")}
    for action_id in ("stopBrightnessMove", "stopColorTempMove", "stopCover"):
        fields = actions[action_id].findall("ConfigUI/Field")
        assert fields and {f.get("type") for f in fields} == {"label"}, action_id
        assert actions[action_id].find("CallbackMethod") is not None
    for action_id in ("stopBrightnessMove", "stopColorTempMove"):
        ok, _v, errors = plugin.validateActionConfigUi(indigo.Dict({}), action_id, 7501)
        assert ok and not errors
