#! /usr/bin/env python
# -*- coding: utf-8 -*-
# Filename:    test_pairing_waits_for_the_answer.py
# Description: Enable and Disable Pairing say what zigbee2mqtt answered,
#              not what the plugin hoped, matched by transaction.
# Author:      CliveS & Claude Opus 5.5
# Date:        07-12-2026
# Version:     1.0
"""Finding 100 of the 07-12-2026 deep review: the menu logged 'Permit join
ENABLED ... new devices can now pair' as soon as the request was handed to
the broker, even when zigbee2mqtt refused it or was not running.

zigbee2mqtt 2.x answers bridge/request/permit_join {"time": n} on
bridge/response/permit_join with {"data": {"time": n}, "status": "ok"} and
the transaction echoed, or status "error" with a reason. Opening one bridge
only is a later feature, so both are still asked."""

PREFIX = "zigbee2mqtt"
GARAGE = "zigbee2mqtt_garage"


def _published(plugin, monkeypatch, works=True):
    out = []
    monkeypatch.setattr(plugin, "_publish",
                        lambda t, p: out.append((t, p)) or works)
    return out


def _answer(plugin, prefix, body, status="ok", data=None, error=None):
    payload = {"status": status, "data": data if data is not None else {},
               "transaction": body["transaction"]}
    if error:
        payload["error"] = error
    plugin._process_message(f"{prefix}/bridge/response/permit_join", payload)


def test_opening_is_asked_of_both_bridges_and_not_claimed_yet(plugin, monkeypatch, logs):
    plugin.pluginPrefs["mqtt_garage_topic_prefix"] = GARAGE
    out = _published(plugin, monkeypatch)
    plugin.permit_join_enable()
    assert [(t, p["time"]) for t, p in out] == [
        (f"{PREFIX}/bridge/request/permit_join", 254),
        (f"{GARAGE}/bridge/request/permit_join", 254)]
    assert logs.event_messages == [
        f"Asked zigbee2mqtt on '{PREFIX}' to open pairing for 254 seconds.",
        f"Asked zigbee2mqtt on '{GARAGE}' to open pairing for 254 seconds."]


def test_pairing_is_said_to_be_open_once_zigbee2mqtt_says_so(plugin, monkeypatch, logs):
    out = _published(plugin, monkeypatch)
    plugin.permit_join_enable()
    _answer(plugin, PREFIX, out[0][1], data={"time": 254})
    assert logs.event_messages[-1] == (
        f"zigbee2mqtt on '{PREFIX}' is open for pairing for 254 seconds. "
        f"New devices can join now.")
    assert plugin._bridge_requests == {}


def test_the_time_zigbee2mqtt_gives_is_the_one_reported(plugin, monkeypatch, logs):
    out = _published(plugin, monkeypatch)
    plugin.permit_join_enable()
    _answer(plugin, PREFIX, out[0][1], data={"time": 120})
    assert "open for pairing for 120 seconds" in logs.event_messages[-1]


def test_an_answer_without_a_time_falls_back_on_what_was_asked(plugin, monkeypatch, logs):
    out = _published(plugin, monkeypatch)
    plugin.permit_join_enable()
    _answer(plugin, PREFIX, out[0][1], data={"time": True})
    assert "open for pairing for 254 seconds" in logs.event_messages[-1]


def test_a_refusal_is_a_warning_with_the_reason(plugin, monkeypatch, logs):
    out = _published(plugin, monkeypatch)
    plugin.permit_join_enable()
    _answer(plugin, PREFIX, out[0][1], status="error", error="Invalid payload")
    assert logs.at("WARNING") == [
        f"zigbee2mqtt on '{PREFIX}' refused to open pairing: Invalid payload"]
    assert not any("open for pairing" in m for m in logs.event_messages)


def test_closing_is_confirmed_by_the_answer(plugin, monkeypatch, logs):
    out = _published(plugin, monkeypatch)
    plugin.permit_join_disable()
    assert out[0][1]["time"] == 0
    assert logs.event_messages == [f"Asked zigbee2mqtt on '{PREFIX}' to close pairing."]
    _answer(plugin, PREFIX, out[0][1], data={"time": 0})
    assert logs.event_messages[-1] == f"zigbee2mqtt on '{PREFIX}' has closed pairing."


def test_no_answer_is_said_once(plugin, monkeypatch, logs):
    _published(plugin, monkeypatch)
    plugin.permit_join_enable()
    for request in plugin._bridge_requests.values():
        request["sent"] -= 61
    plugin._check_bridge_requests()
    plugin._check_bridge_requests()
    assert logs.at("WARNING") == [
        f"zigbee2mqtt on '{PREFIX}' did not answer the request to open pairing. "
        f"Check it is running, then try again."]


def test_someone_elses_answer_is_not_ours(plugin, monkeypatch, logs):
    """zigbee2mqtt's own web page asks on the same topics."""
    _published(plugin, monkeypatch)
    plugin.permit_join_enable()
    _answer(plugin, PREFIX, {"transaction": "frontend-7"}, data={"time": 254})
    assert not any("open for pairing" in m for m in logs.event_messages)
    assert len(plugin._bridge_requests) == 1


def test_nothing_is_claimed_when_the_request_could_not_be_sent(plugin, monkeypatch, logs):
    _published(plugin, monkeypatch, works=False)
    plugin.permit_join_enable()
    assert not any("Asked zigbee2mqtt" in m for m in logs.event_messages)
    assert plugin._bridge_requests == {}
