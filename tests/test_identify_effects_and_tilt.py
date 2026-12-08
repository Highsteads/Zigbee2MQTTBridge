#! /usr/bin/env python
# -*- coding: utf-8 -*-
# Filename:    test_identify_effects_and_tilt.py
# Description: Identify, Start Light Effect and Set Cover Tilt are offered and
#              sent only where zigbee2mqtt's definition says the device can do
#              them, with the value checked against it, once.
# Author:      CliveS & Claude Opus 5.5
# Date:        08-12-2026
# Version:     1.0
"""Payloads as zigbee2mqtt's device pages give them: {"identify": "identify"},
{"effect": "<value>"}, {"tilt": n}. Exposes are made up in zigbee2mqtt's
shape, with made-up addresses; no cover exists in the first user's house, so
the cover is built from zigbee2mqtt's documented cover expose."""

import indigo
import pytest

from conftest import FakeAction

HOUSE = "zigbee2mqtt"
BULB  = "0x00124b00deadbe31"
PLAIN = "0x00124b00deadbe32"
BLIND = "0x00124b00deadbe33"
FLAT  = "0x00124b00deadbe34"

BULB_EXPOSES = [
    {"type": "light", "features": [
        {"name": "state", "property": "state", "type": "binary", "access": 7},
        {"name": "brightness", "property": "brightness", "type": "numeric", "access": 7}]},
    {"name": "effect", "property": "effect", "type": "enum", "access": 2,
     "values": ["blink", "breathe", "okay", "candle", "finish_effect", "stop_effect"]},
    {"name": "identify", "property": "identify", "type": "enum", "access": 2,
     "values": ["identify"]},
]
PLAIN_EXPOSES = [
    {"type": "switch", "features": [
        {"name": "state", "property": "state", "type": "binary", "access": 7}]},
    {"name": "linkquality", "property": "linkquality", "type": "numeric", "access": 1},
]
BLIND_EXPOSES = [
    {"type": "cover", "features": [
        {"name": "state", "property": "state", "type": "enum", "access": 7,
         "values": ["OPEN", "CLOSE", "STOP"]},
        {"name": "position", "property": "position", "type": "numeric", "access": 7},
        {"name": "tilt", "property": "tilt", "type": "numeric", "access": 7,
         "value_min": 0, "value_max": 100}]},
]
FLAT_EXPOSES = [
    {"type": "cover", "features": [
        {"name": "position", "property": "position", "type": "numeric", "access": 7},
        {"name": "tilt", "property": "tilt", "type": "numeric", "access": 1}]},
]


def _published(plugin, monkeypatch, works=True):
    out = []
    monkeypatch.setattr(plugin, "_publish", lambda t, p: out.append((t, p)) or works)
    return out


@pytest.fixture
def devices(plugin, make_device):
    made = {}
    for dev_id, name, type_id, ieee, exposes in (
            (7401, "Study Bulb", "z2mLight", BULB, BULB_EXPOSES),
            (7402, "Study Plug", "z2mRelay", PLAIN, PLAIN_EXPOSES),
            (7403, "Study Blind", "z2mCover", BLIND, BLIND_EXPOSES),
            (7404, "Flat Blind", "z2mCover", FLAT, FLAT_EXPOSES)):
        plugin.bridge_devices[ieee] = {"friendly_name": name, "_mqtt_prefix": HOUSE,
                                       "definition": {"exposes": exposes}}
        made[name] = make_device(dev_id, name, type_id,
                                 pluginProps={"friendly_name": name, "ieee_address": ieee,
                                              "mqtt_prefix": HOUSE})
    return made


def test_only_devices_that_can_identify_are_listed(plugin, devices):
    assert plugin.list_identify_devices() == [("7401", "Study Bulb")]


def test_identify_from_the_menu_sends_once(plugin, devices, monkeypatch, logs):
    out = _published(plugin, monkeypatch)
    plugin.menu_identify_device({"targetDevice": "7401"})
    assert out == [(f"{HOUSE}/Study Bulb/set", {"identify": "identify"})]
    assert logs.event_messages[-1].startswith("Study Bulb: asked it to identify itself.")


def test_identify_refuses_a_device_that_cannot(plugin, devices, monkeypatch, logs):
    out = _published(plugin, monkeypatch)
    plugin.action_identify(FakeAction(), dev=devices["Study Plug"])
    plugin.menu_identify_device({"targetDevice": "none"})
    assert out == []
    assert len(logs.at("WARNING")) == 2


def test_identify_with_no_cached_definition_sends_nothing(plugin, devices, monkeypatch):
    out = _published(plugin, monkeypatch)
    plugin.bridge_devices.pop(BULB)
    plugin.action_identify(FakeAction(), dev=devices["Study Bulb"])
    assert out == []


def test_the_effects_listed_are_the_bulbs_own(plugin, devices):
    rows = plugin.list_device_effects(targetId=7401)
    assert [v for v, _ in rows] == ["blink", "breathe", "okay", "candle",
                                    "finish_effect", "stop_effect"]
    assert dict(rows)["stop_effect"] == "stop effect"
    assert plugin.list_device_effects(targetId=7402) == [
        ("none", "-- this light lists no effects --")]


def test_an_effect_is_sent_once_when_it_is_the_bulbs(plugin, devices, monkeypatch):
    out = _published(plugin, monkeypatch)
    plugin.action_start_effect(FakeAction(props={"effect": "candle"}), dev=devices["Study Bulb"])
    assert out == [(f"{HOUSE}/Study Bulb/set", {"effect": "candle"})]


@pytest.mark.parametrize("effect", ["fireworks", "", None, "none"])
def test_an_effect_not_in_the_list_is_refused(plugin, devices, monkeypatch, logs, effect):
    out = _published(plugin, monkeypatch)
    plugin.action_start_effect(FakeAction(props={"effect": effect}), dev=devices["Study Bulb"])
    assert out == [] and len(logs.at("WARNING")) == 1


def test_tilt_is_sent_on_a_cover_that_can_tilt(plugin, devices, monkeypatch):
    out = _published(plugin, monkeypatch)
    plugin.action_set_cover_tilt(FakeAction(props={"tilt": "30"}), dev=devices["Study Blind"])
    assert out == [(f"{HOUSE}/Study Blind/set", {"tilt": 30})]


@pytest.mark.parametrize("raw", ["101", "-1", "half", "", "12.5", None, True])
def test_an_odd_tilt_is_refused(plugin, devices, monkeypatch, logs, raw):
    out = _published(plugin, monkeypatch)
    plugin.action_set_cover_tilt(FakeAction(props={"tilt": raw}), dev=devices["Study Blind"])
    assert out == [] and len(logs.at("ERROR")) == 1


def test_a_cover_whose_tilt_is_read_only_is_refused(plugin, devices, monkeypatch, logs):
    out = _published(plugin, monkeypatch)
    plugin.action_set_cover_tilt(FakeAction(props={"tilt": "30"}), dev=devices["Flat Blind"])
    assert out == []
    assert "cannot" not in logs.at("WARNING")[0] and "can tilt" in logs.at("WARNING")[0]


def test_the_dialogs_refuse_what_the_device_cannot_do(plugin, devices):
    def check(type_id, dev_id, values):
        ok, _v, errors = plugin.validateActionConfigUi(indigo.Dict(values), type_id, dev_id)
        return ok, set(errors.keys())
    assert check("identifyDevice", 7401, {}) == (True, set())
    assert check("identifyDevice", 7402, {})[0] is False
    assert check("startLightEffect", 7401, {"effect": "okay"}) == (True, set())
    assert check("startLightEffect", 7401, {"effect": "fireworks"}) == (False, {"effect"})
    assert check("setCoverTilt", 7403, {"tilt": "40"}) == (True, set())
    assert check("setCoverTilt", 7403, {"tilt": "400"}) == (False, {"tilt"})
    assert check("setCoverTilt", 7404, {"tilt": "40"}) == (False, {"tilt"})


def test_identify_and_effect_are_never_managed_settings(plugin):
    """Write-only features stay out of the Device Settings section (point 28),
    so nothing ever re-sends them."""
    names = [f["property"] for f in plugin._iter_settable_exposes(BULB_EXPOSES)]
    assert "identify" not in names and "effect" not in names


def test_nothing_is_sent_by_itself(plugin, devices, monkeypatch):
    out = _published(plugin, monkeypatch)
    for _ in range(5):
        plugin._drain_queue()
    plugin._process_message(f"{HOUSE}/Study Bulb", {"state": "ON", "brightness": 10})
    assert out == []


@pytest.mark.parametrize("raw", ["inf", "-inf", "1e999", "nan"])
def test_a_tilt_too_large_to_be_a_number_is_refused_not_raised(plugin, devices, monkeypatch,
                                                               logs, raw):
    """float() takes "inf" and int() raises OverflowError on it (2.23.0)."""
    out = _published(plugin, monkeypatch)
    plugin.action_set_cover_tilt(FakeAction(props={"tilt": raw}), dev=devices["Study Blind"])
    assert out == [] and len(logs.at("ERROR")) == 1
    ok, _v, errors = plugin.validateActionConfigUi(indigo.Dict({"tilt": raw}), "setCoverTilt", 7403)
    assert not ok and set(errors.keys()) == {"tilt"}


def test_identify_is_refused_in_the_dialogs_own_alert(plugin, devices):
    """An error keyed on a label field shows nothing, so the reason goes in
    the alert sheet Indigo drops down for "showAlertText" (2.23.0)."""
    ok, _v, errors = plugin.validateActionConfigUi(indigo.Dict({}), "identifyDevice", 7402)
    assert not ok and set(errors.keys()) == {"showAlertText"}
    assert "no way for this device to identify itself" in errors["showAlertText"]
