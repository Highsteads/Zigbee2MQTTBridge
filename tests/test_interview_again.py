#! /usr/bin/env python
# -*- coding: utf-8 -*-
# Filename:    test_interview_again.py
# Description: Interview a Device Again... lists the unfinished interviews
#              first, asks zigbee2mqtt once, and says what it answered.
# Author:      CliveS & Claude Opus 5.5
# Date:        08-12-2026
# Version:     1.0
"""zigbee2mqtt: bridge/request/device/interview {"id": ...}, answered on
bridge/response/device/interview with our transaction. Made-up addresses."""

HOUSE = "zigbee2mqtt"
DONE    = "0x00124b00deadbe11"
FAILED  = "0x00124b00deadbe12"
WAITING = "0x00124b00deadbe13"
LOOSE   = "0x00124b00deadbe14"


def _published(plugin, monkeypatch, works=True):
    out = []
    monkeypatch.setattr(plugin, "_publish", lambda t, p: out.append((t, p)) or works)
    return out


def _cache(plugin):
    plugin.bridge_devices = {
        DONE: {"friendly_name": "Bedroom Lamp", "_mqtt_prefix": HOUSE,
               "definition": {"model": "X"}, "interview_completed": True,
               "interview_state": "SUCCESSFUL"},
        FAILED: {"friendly_name": "Shed Sensor", "_mqtt_prefix": HOUSE,
                 "definition": {"model": None}, "interview_completed": False,
                 "interview_state": "FAILED"},
        WAITING: {"friendly_name": "Attic Sensor", "_mqtt_prefix": HOUSE,
                  "definition": None, "interview_state": "IN_PROGRESS"},
        LOOSE: {"friendly_name": "Garden Plug", "_mqtt_prefix": HOUSE,
                "definition": {"model": "Y"}, "interview_completed": True},
    }
    plugin.ieee_map[DONE] = 9001


def test_the_unfinished_come_first_then_those_not_in_indigo(plugin):
    _cache(plugin)
    rows = plugin.list_interview_devices()
    assert [v for v, _ in rows] == [WAITING, FAILED, LOOSE, DONE]
    labels = dict(rows)
    assert labels[FAILED] == "Shed Sensor - interview failed"
    assert labels[WAITING] == "Attic Sensor - interview not finished"
    assert labels[LOOSE] == "Garden Plug - not in Indigo"
    assert labels[DONE] == "Bedroom Lamp"


def test_an_empty_list_says_so(plugin):
    assert plugin.list_interview_devices() == [
        ("none", "-- no devices in zigbee2mqtt's lists yet --")]


def test_the_request_is_sent_once_with_the_address(plugin, monkeypatch, logs):
    _cache(plugin)
    out = _published(plugin, monkeypatch)
    plugin.menu_interview_device({"targetDevice": FAILED})
    assert len(out) == 1
    topic, body = out[0]
    assert topic == f"{HOUSE}/bridge/request/device/interview"
    assert body["id"] == FAILED and body["transaction"].startswith("indigo-device_interview-")
    assert logs.event_messages == [
        f"Shed Sensor: asked zigbee2mqtt on '{HOUSE}' to interview it again. "
        f"It can take a minute or two, and the log says how it went."]


def test_a_good_answer_is_said_plainly(plugin, monkeypatch, logs):
    _cache(plugin)
    out = _published(plugin, monkeypatch)
    plugin.menu_interview_device({"targetDevice": FAILED})
    plugin._process_message(f"{HOUSE}/bridge/response/device/interview",
                            {"status": "ok", "data": {"id": FAILED},
                             "transaction": out[0][1]["transaction"]})
    assert logs.event_messages[-1] == (
        f"Shed Sensor: zigbee2mqtt on '{HOUSE}' has interviewed it again.")
    assert plugin._bridge_requests == {}


def test_an_error_answer_is_a_warning_with_the_reason(plugin, monkeypatch, logs):
    _cache(plugin)
    out = _published(plugin, monkeypatch)
    plugin.menu_interview_device({"targetDevice": FAILED})
    plugin._process_message(f"{HOUSE}/bridge/response/device/interview",
                            {"status": "error", "data": {}, "error": "Timeout",
                             "transaction": out[0][1]["transaction"]})
    warning = logs.at("WARNING")[0]
    assert "could not interview it again: Timeout" in warning
    assert "has to be awake" in warning


def test_no_answer_is_said_once_after_five_minutes(plugin, monkeypatch, logs):
    _cache(plugin)
    _published(plugin, monkeypatch)
    plugin.menu_interview_device({"targetDevice": FAILED})
    for request in plugin._bridge_requests.values():
        request["sent"] -= 299
    plugin._check_bridge_requests()
    assert logs.at("WARNING") == []
    for request in plugin._bridge_requests.values():
        request["sent"] -= 2
    plugin._check_bridge_requests()
    plugin._check_bridge_requests()
    assert logs.at("WARNING") == [
        f"zigbee2mqtt on '{HOUSE}' did not answer the request to interview "
        f"Shed Sensor again. Check it is running, then try again."]


def test_a_missing_or_odd_choice_sends_nothing(plugin, monkeypatch, logs):
    _cache(plugin)
    out = _published(plugin, monkeypatch)
    for values in ({}, {"targetDevice": "none"}, {"targetDevice": "0xgone"}, None):
        plugin.menu_interview_device(values)
    assert out == []
    assert len(logs.at("WARNING")) == 4


def test_nothing_is_claimed_when_it_could_not_be_sent(plugin, monkeypatch, logs):
    _cache(plugin)
    _published(plugin, monkeypatch, works=False)
    plugin.menu_interview_device({"targetDevice": FAILED})
    assert not any("asked zigbee2mqtt" in m for m in logs.event_messages)
    assert plugin._bridge_requests == {}
