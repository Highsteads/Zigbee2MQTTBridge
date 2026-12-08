#! /usr/bin/env python
# -*- coding: utf-8 -*-
# Filename:    test_pairing_choices.py
# Description: Enable and Disable Pairing choose the zigbee2mqtt, the router
#              and the time, from the menu and from two actions, and send once.
# Author:      CliveS & Claude Opus 5.5
# Date:        08-12-2026
# Version:     1.0
"""Finding 144 of the 07-12-2026 deep review. zigbee2mqtt's page gives
{"time": 60, "device": "bulb"} for pairing through one router, and time 0 to
close. Made-up addresses."""

import pytest

from conftest import FakeAction

HOUSE  = "zigbee2mqtt"
SECOND = "zigbee2mqtt_second"
ROUTER = "0x00124b00deadbe21"
SLEEPY = "0x00124b00deadbe22"
FAR    = "0x00124b00deadbe23"


def _published(plugin, monkeypatch, works=True):
    out = []
    monkeypatch.setattr(plugin, "_publish", lambda t, p: out.append((t, p)) or works)
    return out


def _two_bridges(plugin):
    plugin.pluginPrefs["mqtt_garage_topic_prefix"] = SECOND
    plugin.bridge_devices = {
        ROUTER: {"friendly_name": "Landing Plug", "_mqtt_prefix": HOUSE, "type": "Router"},
        SLEEPY: {"friendly_name": "Door Sensor", "_mqtt_prefix": HOUSE, "type": "EndDevice"},
        FAR: {"friendly_name": "Barn Plug", "_mqtt_prefix": SECOND, "type": "Router"},
    }


def test_the_menu_with_its_defaults_opens_every_bridge_as_before(plugin, monkeypatch):
    _two_bridges(plugin)
    out = _published(plugin, monkeypatch)
    plugin.permit_join_enable({"bridge": "all", "via": "coordinator", "seconds": "254"})
    assert [(t, {k: v for k, v in p.items() if k != "transaction"}) for t, p in out] == [
        (f"{HOUSE}/bridge/request/permit_join", {"time": 254}),
        (f"{SECOND}/bridge/request/permit_join", {"time": 254})]


def test_one_bridge_through_one_router_for_a_minute(plugin, monkeypatch, logs):
    _two_bridges(plugin)
    out = _published(plugin, monkeypatch)
    plugin.permit_join_enable({"bridge": HOUSE, "via": ROUTER, "seconds": "60"})
    assert len(out) == 1
    topic, body = out[0]
    assert topic == f"{HOUSE}/bridge/request/permit_join"
    assert body["time"] == 60 and body["device"] == "Landing Plug"
    assert logs.event_messages == [
        f"Asked zigbee2mqtt on '{HOUSE}' to open pairing through Landing Plug "
        f"for 60 seconds."]
    plugin._process_message(f"{HOUSE}/bridge/response/permit_join",
                            {"status": "ok", "data": {"time": 60},
                             "transaction": body["transaction"]})
    assert logs.event_messages[-1] == (
        f"zigbee2mqtt on '{HOUSE}' is open for pairing through Landing Plug for "
        f"60 seconds. New devices can join now.")


def test_the_router_list_is_that_bridges_routers_only(plugin):
    _two_bridges(plugin)
    assert plugin.list_pairing_routers(valuesDict={"bridge": "all"}) == [
        ("coordinator", "The coordinator (the usual way)")]
    assert plugin.list_pairing_routers(valuesDict={"bridge": HOUSE}) == [
        ("coordinator", "The coordinator (the usual way)"), (ROUTER, "Landing Plug")]


@pytest.mark.parametrize("values", [
    {"bridge": HOUSE, "via": SLEEPY, "seconds": "60"},   # not a router
    {"bridge": HOUSE, "via": FAR, "seconds": "60"},      # the other bridge's
    {"bridge": "all", "via": ROUTER, "seconds": "60"},   # a router needs one bridge
    {"bridge": HOUSE, "seconds": "0"},
    {"bridge": HOUSE, "seconds": "255"},
    {"bridge": HOUSE, "seconds": "ten"},
    {"bridge": HOUSE, "seconds": "12.5"},
    {"bridge": "gone"},
])
def test_an_odd_choice_sends_nothing_and_says_why(plugin, monkeypatch, logs, values):
    _two_bridges(plugin)
    out = _published(plugin, monkeypatch)
    plugin.permit_join_enable(values)
    assert out == []
    assert len(logs.at("WARNING")) == 1
    assert "nothing was sent" in logs.at("WARNING")[0]


def test_a_blank_time_is_zigbee2mqtts_longest(plugin, monkeypatch):
    out = _published(plugin, monkeypatch)
    plugin.permit_join_enable({"bridge": HOUSE, "seconds": ""})
    assert out[0][1]["time"] == 254


def test_closing_one_bridge_closes_it_whole(plugin, monkeypatch, logs):
    _two_bridges(plugin)
    out = _published(plugin, monkeypatch)
    plugin.permit_join_disable({"bridge": SECOND, "via": FAR})
    assert [(t, {k: v for k, v in p.items() if k != "transaction"}) for t, p in out] == [
        (f"{SECOND}/bridge/request/permit_join", {"time": 0})]
    assert logs.event_messages == [f"Asked zigbee2mqtt on '{SECOND}' to close pairing."]


def test_the_actions_open_and_close(plugin, monkeypatch):
    _two_bridges(plugin)
    out = _published(plugin, monkeypatch)
    plugin.action_enable_pairing(FakeAction(props={"bridge": SECOND, "via": FAR,
                                                   "seconds": "120"}))
    plugin.action_disable_pairing(FakeAction(props={"bridge": "all"}))
    sent = [(t, {k: v for k, v in p.items() if k != "transaction"}) for t, p in out]
    assert sent == [
        (f"{SECOND}/bridge/request/permit_join", {"time": 120, "device": "Barn Plug"}),
        (f"{HOUSE}/bridge/request/permit_join", {"time": 0}),
        (f"{SECOND}/bridge/request/permit_join", {"time": 0})]


def test_the_action_dialogs_check_every_field(plugin):
    import indigo
    _two_bridges(plugin)
    ok, _v, errors = plugin.validateActionConfigUi(
        indigo.Dict({"bridge": "none", "via": "coordinator", "seconds": "254"}),
        "enableZigbeePairing", 0)
    assert not ok and "bridge" in errors
    ok, _v, errors = plugin.validateActionConfigUi(
        indigo.Dict({"bridge": HOUSE, "via": "coordinator", "seconds": "999"}),
        "enableZigbeePairing", 0)
    assert not ok and "seconds" in errors
    ok, _v, errors = plugin.validateActionConfigUi(
        indigo.Dict({"bridge": HOUSE, "via": FAR, "seconds": "60"}),
        "enableZigbeePairing", 0)
    assert not ok and "via" in errors
    ok, _v, errors = plugin.validateActionConfigUi(
        indigo.Dict({"bridge": HOUSE, "via": ROUTER, "seconds": "60"}),
        "enableZigbeePairing", 0)
    assert ok, errors
    ok, _v, errors = plugin.validateActionConfigUi(
        indigo.Dict({"bridge": "all"}), "disableZigbeePairing", 0)
    assert ok, errors


def test_nothing_reopens_pairing_by_itself(plugin, monkeypatch):
    """However long the plugin runs after a window closes, it asks nothing."""
    out = _published(plugin, monkeypatch)
    plugin.permit_join_enable({"bridge": HOUSE, "seconds": "30"})
    body = out[0][1]
    plugin._process_message(f"{HOUSE}/bridge/response/permit_join",
                            {"status": "ok", "data": {"time": 30},
                             "transaction": body["transaction"]})
    plugin._process_message(f"{HOUSE}/bridge/info", {"permit_join": False})
    for _ in range(5):
        plugin._drain_queue()
    assert len(out) == 1
