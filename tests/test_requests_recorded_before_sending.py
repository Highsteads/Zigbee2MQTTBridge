#! /usr/bin/env python
# -*- coding: utf-8 -*-
# Filename:    test_requests_recorded_before_sending.py
# Description: Whatever a reply is matched against is written down BEFORE the
#              request goes out, and taken back if it never went. Otherwise a
#              reply handled at once (the message thread can beat the line
#              after the publish) finds nothing, is dropped as someone
#              else's, and leaves a false "did not answer", a ten-minute
#              firmware hold that should have lifted, or a stale "stop"
#              mark. The same goes for the wait for a device list that the
#              Refresh menu starts.
#
#              Each test hands the plugin a client that delivers the reply
#              inside the publish (or subscribe) call itself: the earliest
#              any reply could ever be handled.
# Author:      CliveS & Claude Opus 5.5
# Date:        07-12-2026

import time

import pytest

import z2m_bridge_tools
import z2m_ota

PREFIX = "zigbee2mqtt"
IEEE   = "0x00124b00deadbe0c"


@pytest.fixture
def clock(monkeypatch):
    now = [1_800_000_000.0]
    monkeypatch.setattr(time, "time", lambda: now[0])
    monkeypatch.setattr(z2m_ota.time, "monotonic", lambda: now[0])
    return now


def _answer_inside_publish(plugin, monkeypatch, reply, ok=True):
    """_publish that hands the reply over before it returns."""
    sent = []

    def publish(topic, payload):
        sent.append((topic, dict(payload)))
        if ok:
            reply(topic, payload)
        return ok

    monkeypatch.setattr(plugin, "_publish", publish)
    return sent


# ── bridge requests ─────────────────────────────────────────────────────────

def test_a_reply_handled_at_once_is_still_ours(plugin, monkeypatch, clock, logs):
    def reply(topic, payload):
        plugin._process_bridge_response(
            "restart", {"status": "ok", "transaction": payload["transaction"]}, PREFIX)

    _answer_inside_publish(plugin, monkeypatch, reply)
    assert plugin._bridge_request(PREFIX, "restart")
    assert any("is restarting" in m for m in logs.event_messages), logs.event
    clock[0] += z2m_bridge_tools.REPLY_WAIT["restart"] + 1
    plugin._check_bridge_requests()
    assert not any("did not answer" in m for m in logs.event_messages)


def test_a_request_not_sent_leaves_nothing_waiting(plugin, monkeypatch, clock, logs):
    _answer_inside_publish(plugin, monkeypatch, None, ok=False)
    assert plugin._bridge_request(PREFIX, "restart") is None
    assert plugin._bridge_requests == {}
    clock[0] += 3600
    plugin._check_bridge_requests()
    assert not any("did not answer" in m for m in logs.event_messages)


# ── firmware: the hold and the stop mark ────────────────────────────────────

def _porch(plugin, make_device, state="available"):
    dev = make_device(2920, "Porch Light", "z2mLight",
                      pluginProps={"friendly_name": "Porch", "ieee_address": IEEE,
                                   "mqtt_prefix": PREFIX,
                                   "power_source": "Mains (single phase)"},
                      states={"updateState": state, "updateInstalledVersion": "100",
                              "updateLatestVersion": "101"})
    plugin.bridge_devices[IEEE] = {"ieee_address": IEEE, "friendly_name": "Porch",
                                   "_mqtt_prefix": PREFIX,
                                   "definition": {"supports_ota": True, "exposes": []}}
    plugin.ieee_map[IEEE] = dev.id
    plugin.friendly_name_map[(PREFIX, "Porch")] = dev.id
    return dev


@pytest.mark.parametrize("when,action", [("now", "update"), ("next", "schedule")])
def test_a_busy_reply_handled_at_once_still_lifts_the_hold(plugin, make_device,
                                                           monkeypatch, clock, logs,
                                                           when, action):
    def reply(topic, payload):
        if topic.endswith(f"/ota_update/{action}"):
            plugin._process_ota_response(
                action, {"status": "error", "data": {}, "transaction": IEEE,
                         "error": "Update or check for update already in progress"},
                PREFIX)

    sent = _answer_inside_publish(plugin, monkeypatch, reply)
    dev = _porch(plugin, make_device)
    plugin._start_firmware_update(dev, when=when)
    assert dev.id not in plugin._ota_requested
    plugin._start_firmware_update(dev, when=when)
    assert len(sent) == 2, "the refusal lifted the hold, so asking again is sent"
    assert not any("already asked" in m for m in logs.at("WARNING"))


@pytest.mark.parametrize("when", ["now", "next"])
def test_a_firmware_request_not_sent_sets_no_hold(plugin, make_device, monkeypatch,
                                                  clock, when):
    _answer_inside_publish(plugin, monkeypatch, None, ok=False)
    dev = _porch(plugin, make_device)
    plugin._start_firmware_update(dev, when=when)
    assert dev.id not in plugin._ota_requested


def test_a_refused_stop_handled_at_once_leaves_no_mark(plugin, make_device,
                                                       monkeypatch, clock, logs):
    def reply(topic, payload):
        plugin._process_ota_response(
            "update/abort", {"status": "error", "data": {}, "transaction": IEEE,
                             "error": "No update in progress"}, PREFIX)

    _answer_inside_publish(plugin, monkeypatch, reply)
    dev = _porch(plugin, make_device, state="updating")
    plugin._cancel_firmware_update(dev)
    assert dev.id not in plugin._ota_aborting


def test_a_stop_not_sent_leaves_no_mark(plugin, make_device, monkeypatch, clock):
    _answer_inside_publish(plugin, monkeypatch, None, ok=False)
    dev = _porch(plugin, make_device, state="updating")
    plugin._cancel_firmware_update(dev)
    assert dev.id not in plugin._ota_aborting


def test_a_stop_that_is_sent_is_marked(plugin, make_device, monkeypatch, clock):
    _answer_inside_publish(plugin, monkeypatch, lambda topic, payload: None)
    dev = _porch(plugin, make_device, state="updating")
    plugin._cancel_firmware_update(dev)
    assert dev.id in plugin._ota_aborting


# ── 149: Refresh Device List ────────────────────────────────────────────────

class _ListAtOnce:
    """A client whose re-subscribe brings the retained device list back, and
    has it handled, before subscribe returns."""

    def __init__(self, plugin):
        self.plugin = plugin

    def subscribe(self, topic, qos=0):
        prefix = topic[:-2]
        self.plugin._current_retained = True       # the broker's replay
        try:
            self.plugin._process_message(f"{prefix}/bridge/devices", [])
        finally:
            self.plugin._current_retained = False
        return (0, 1)


def test_a_device_list_that_comes_back_at_once_leaves_no_wait(plugin, clock, logs):
    plugin.mqtt_client = _ListAtOnce(plugin)
    plugin.mqtt_connected = True
    plugin._subscribed_prefixes = (PREFIX,)
    plugin.refresh_bridge_devices()
    assert plugin._device_list_wait == {}
    clock[0] += 60
    plugin._check_device_list_wait()
    assert not any("No device list" in m for m in logs.event_messages)


def test_a_prefix_not_resubscribed_waits_for_nothing(plugin, clock, logs):
    class _Refuses:
        def subscribe(self, topic, qos=0):
            return (4, None)                      # not sent
    plugin.mqtt_client = _Refuses()
    plugin.mqtt_connected = True
    plugin._subscribed_prefixes = (PREFIX,)
    plugin.refresh_bridge_devices()
    assert plugin._device_list_wait == {}
    assert any("not connected" in m for m in logs.at("WARNING"))
