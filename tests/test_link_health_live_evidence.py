#! /usr/bin/env python
# -*- coding: utf-8 -*-
# Filename:    test_link_health_live_evidence.py
# Description: Link health judged on live evidence (deep review 07-12-2026).
#              A retained message is the broker replaying history; only a
#              non-retained message from that bridge, newer than the mark, shows
#              zigbee2mqtt is alive. The link check judges the current state on
#              every pass, so a mark wrongly cleared comes back.
#              Findings 1, 2, 43, 45, 46, 51, 55, 57, 62, 105 and 136.
# Author:      CliveS & Claude Opus 5.5
# Date:        07-12-2026
# Version:     1.0

import json
import time

import pytest

import z2m_link_health
from z2m_constants import LINK_DOWN_GRACE, PROBE_ANSWER_WAIT

HOUSE  = "zigbee2mqtt"
GARAGE = "garage"
LINK   = z2m_link_health.LINK_ERROR


class _Clock:
    def __init__(self):
        self.now = 1_800_000_000.0

    def __call__(self):
        return self.now


class _Msg:
    def __init__(self, topic, payload, retain):
        self.topic   = topic
        self.payload = json.dumps(payload).encode("utf-8")
        self.retain  = retain


class _Client:
    """paho stand-in. The plugin subscribes to prefix/#, so the broker hands
    every publish straight back: the echo arrives like any other message. No
    zigbee2mqtt answers here; a test sends the answer itself."""

    def __init__(self, plugin):
        self.plugin    = plugin
        self.published = []

    def publish(self, topic, payload, qos=0):
        self.published.append(topic)
        self.plugin._on_mqtt_message(None, None, _Msg(topic, {}, False))
        return type("_Info", (), {"rc": 0})()

    def subscribe(self, topic, qos=0):
        pass


@pytest.fixture
def clock(monkeypatch):
    c = _Clock()
    monkeypatch.setattr(time, "time", c)
    return c


@pytest.fixture
def house(plugin, make_device, clock, monkeypatch):
    """Two house devices, one garage device, both coordinators, connected."""
    plugin.pluginPrefs["mqtt_garage_topic_prefix"] = GARAGE
    plugin._subscribed_prefixes = (HOUSE, GARAGE)
    asked = []
    monkeypatch.setattr(plugin, "_schedule_state_request",
                        lambda dev_id, fname, type_id, prefix, **k:
                        asked.append((prefix, fname)))
    events = []
    monkeypatch.setattr(plugin, "_fire_event",
                        lambda event_id, prefix, *a, **k: events.append((event_id, prefix)))
    devs = {
        "leak": make_device(9201, "Leak", "z2mWaterLeakSensor",
                            pluginProps={"friendly_name": "Leak", "power_source": "Battery"},
                            states={"availability": "online"}),
        "plug": make_device(9202, "Plug", "z2mRelay",
                            pluginProps={"friendly_name": "Plug",
                                         "power_source": "Mains (single phase)"},
                            states={"availability": "online"}),
        "shed": make_device(9203, "Shed", "z2mRelay",
                            pluginProps={"friendly_name": "Shed", "mqtt_prefix": GARAGE,
                                         "power_source": "Mains (single phase)"},
                            states={"availability": "online"}),
    }
    for key, prefix in (("leak", HOUSE), ("plug", HOUSE), ("shed", GARAGE)):
        plugin.friendly_name_map[(prefix, devs[key].name)] = devs[key].id
    for prefix, dev_id in ((HOUSE, 9204), (GARAGE, 9205)):
        coord = make_device(dev_id, f"Bridge {prefix}", "z2mCoordinator",
                            pluginProps={"mqtt_prefix": prefix},
                            states={"status": "", "mqttConnected": False,
                                    "lastUpdate": ""})
        plugin.coordinator_map[prefix] = coord.id
        devs[f"coord_{prefix}"] = coord
    client = _Client(plugin)
    plugin.mqtt_client = client
    plugin.mqtt_connected = True
    plugin._process_message("__connected__", {"subscribed": [f"{HOUSE}/#", f"{GARAGE}/#"]})
    devs["client"], devs["asked"], devs["events"] = client, asked, events
    return devs


def _send(plugin, topic, payload, retain=False):
    plugin._on_mqtt_message(None, None, _Msg(topic, payload, retain))
    plugin._drain_queue()


def _check(plugin, clock, advance=0.0):
    clock.now += advance
    plugin._last_link_check = 0.0
    plugin._check_link_health()


def _lose_broker_past_the_grace(plugin, clock):
    plugin.mqtt_connected = False
    _check(plugin, clock)
    _check(plugin, clock, LINK_DOWN_GRACE + 1)


def _reconnect(plugin, clock):
    clock.now += 5
    plugin.mqtt_connected = True
    plugin._process_message("__connected__", {"subscribed": [f"{HOUSE}/#", f"{GARAGE}/#"]})


# ── 1, 2, 43: retained availability 'online' is not proof of life ───────────

def test_retained_online_availability_leaves_bridge_down_alone(plugin, house, clock, logs):
    _lose_broker_past_the_grace(plugin, clock)
    assert house["shed"].errorState == LINK
    _reconnect(plugin, clock)
    _send(plugin, f"{GARAGE}/Shed/availability", {"state": "online"}, retain=True)
    _check(plugin, clock, 5)
    assert house["shed"].errorState == LINK
    assert not logs.event_has("back online")


def test_retained_online_writes_nothing_on_a_bridge_down_device(plugin, house, clock):
    """Not even the availability state: that would be a dead bridge's history
    shown as the device's current state."""
    house["shed"].states["availability"] = "offline"
    _lose_broker_past_the_grace(plugin, clock)
    assert house["shed"].errorState == LINK
    house["shed"].state_writes.clear()
    _reconnect(plugin, clock)
    _send(plugin, f"{GARAGE}/Shed/availability", {"state": "online"}, retain=True)
    assert not [w for w in house["shed"].state_writes if w[0] == "availability"]
    assert house["shed"].states["availability"] == "offline"


def test_a_live_message_from_that_bridge_lifts_its_marks(plugin, house, clock, logs):
    _lose_broker_past_the_grace(plugin, clock)
    _reconnect(plugin, clock)
    _send(plugin, f"{GARAGE}/Shed", {"state": "ON"})
    _check(plugin, clock, 5)
    assert not house["shed"].errorState
    assert house["leak"].errorState == LINK, "one bridge's traffic is no evidence for the other"
    _send(plugin, f"{HOUSE}/Plug", {"state": "OFF"})
    _check(plugin, clock, 5)
    assert not house["leak"].errorState and not house["plug"].errorState


def test_live_traffic_from_before_the_reconnect_is_not_evidence(plugin, house, clock):
    _send(plugin, f"{GARAGE}/Shed", {"state": "ON"})       # heard, then the broker went
    _lose_broker_past_the_grace(plugin, clock)
    _reconnect(plugin, clock)
    _check(plugin, clock, 5)
    assert house["shed"].errorState == LINK


@pytest.mark.parametrize("topic", [
    f"{GARAGE}/bridge/request/health_check",   # our own probe's echo
    f"{GARAGE}/Shed/set",                      # a command, ours or a script's
    f"{GARAGE}/Shed/get",
    f"{GARAGE}/Shed/set/state",
])
def test_echoes_of_requests_and_commands_are_not_evidence(plugin, house, clock, topic):
    _lose_broker_past_the_grace(plugin, clock)
    _reconnect(plugin, clock)
    _send(plugin, topic, {"state": "ON"})
    _check(plugin, clock, 5)
    assert house["shed"].errorState == LINK


def test_a_mark_wrongly_cleared_comes_back_on_the_next_pass(plugin, house, clock):
    _lose_broker_past_the_grace(plugin, clock)
    house["shed"].setErrorStateOnServer(None)              # however it happened
    _check(plugin, clock, 5)
    assert house["shed"].errorState == LINK


def test_an_offline_device_keeps_offline_through_the_outage(plugin, house, clock):
    house["leak"].setErrorStateOnServer("offline")
    _lose_broker_past_the_grace(plugin, clock)
    _check(plugin, clock, 5)
    assert house["leak"].errorState == "offline"


# ── 51: one line per bridge, with the true count ────────────────────────────

def test_lifting_says_how_many_it_really_lifted(plugin, house, clock, logs):
    _lose_broker_past_the_grace(plugin, clock)
    _reconnect(plugin, clock)
    for name in ("Leak", "Plug"):
        _send(plugin, f"{HOUSE}/{name}/availability", {"state": "online"}, retain=True)
    _send(plugin, f"{HOUSE}/Plug", {"state": "ON"})
    _check(plugin, clock, 5)
    lines = [m for m in logs.event_messages if "reachable again" in m]
    assert len(lines) == 1 and "lifted from 2 device(s)" in lines[0], logs.event
    assert not logs.event_has("back online")


# ── 57, 45: a retained bridge/state 'online' does not end an outage ─────────

def test_a_retained_bridge_online_does_not_end_a_bridge_outage(plugin, house, clock, logs):
    _send(plugin, f"{GARAGE}/bridge/state", {"state": "online"})
    _send(plugin, f"{GARAGE}/bridge/state", {"state": "offline"})
    _check(plugin, clock)
    _check(plugin, clock, LINK_DOWN_GRACE + 1)
    assert house["shed"].errorState == LINK
    _send(plugin, f"{GARAGE}/bridge/state", {"state": "online"}, retain=True)
    _check(plugin, clock, 5)
    assert house["shed"].errorState == LINK
    assert not logs.event_has("came back online")
    assert ("bridgeOnline", GARAGE) not in house["events"]


def test_a_live_bridge_online_ends_it(plugin, house, clock, logs):
    _send(plugin, f"{GARAGE}/bridge/state", {"state": "online"})
    _send(plugin, f"{GARAGE}/bridge/state", {"state": "offline"})
    _check(plugin, clock)
    _check(plugin, clock, LINK_DOWN_GRACE + 1)
    _send(plugin, f"{GARAGE}/bridge/state", {"state": "online"})
    _check(plugin, clock, 5)
    assert not house["shed"].errorState
    assert logs.event_has("came back online")


def test_an_unconfirmed_bridge_is_probed_and_judged(plugin, house, clock, logs):
    """45: heard live, then after a reconnect only a retained 'online' and
    nothing live: zigbee2mqtt did not come back with the broker."""
    _send(plugin, f"{GARAGE}/bridge/state", {"state": "online"})
    plugin.mqtt_connected = False
    _check(plugin, clock, 5)
    _reconnect(plugin, clock)
    _send(plugin, f"{GARAGE}/bridge/state", {"state": "online"}, retain=True)
    _check(plugin, clock, 5)
    assert f"{GARAGE}/bridge/request/health_check" in house["client"].published
    assert f"{HOUSE}/bridge/request/health_check" not in house["client"].published
    _check(plugin, clock, PROBE_ANSWER_WAIT)
    assert house[f"coord_{GARAGE}"].states["status"] == "not answering"
    assert ("bridgeOffline", GARAGE) in house["events"]
    assert logs.event_has("not answering", level="WARNING")
    _check(plugin, clock, 60)
    assert len(logs.at("WARNING")) == 1, logs.event


def test_an_answer_settles_it_quietly(plugin, house, clock, logs):
    _send(plugin, f"{GARAGE}/bridge/state", {"state": "online"}, retain=True)
    _check(plugin, clock, 5)
    _send(plugin, f"{GARAGE}/bridge/response/health_check", {"status": "ok"})
    _check(plugin, clock, PROBE_ANSWER_WAIT + 5)
    assert house[f"coord_{GARAGE}"].states["status"] == "online"
    assert not logs.event
    assert not house["events"]


def test_a_quiet_bridge_is_probed_after_the_silence_limit(plugin, house, clock):
    _send(plugin, f"{GARAGE}/Shed", {"state": "ON"})
    for _ in range(10):                       # the house stays busy
        _send(plugin, f"{HOUSE}/Plug", {"state": "ON"})
        _check(plugin, clock, 25)
    assert f"{GARAGE}/bridge/request/health_check" not in house["client"].published
    for _ in range(4):
        _send(plugin, f"{HOUSE}/Plug", {"state": "ON"})
        _check(plugin, clock, 25)
    assert f"{GARAGE}/bridge/request/health_check" in house["client"].published
    assert f"{HOUSE}/bridge/request/health_check" not in house["client"].published


# ── 45: Test MQTT Connection says what the link check found ─────────────────

def _connection_test_failures(plugin, monkeypatch):
    """Run the menu item; return its FAILED lines. The banner is not wanted."""
    monkeypatch.setattr(plugin, "showPluginInfo", lambda *a, **k: None)
    monkeypatch.setattr(plugin, "_effective_broker", lambda: "192.168.1.10")
    plugin.logger.records.clear()
    plugin.testMqttConnection()
    return [m for level, m in plugin.logger.records if level == "ERROR"]


def test_connection_test_names_a_bridge_that_does_not_answer(plugin, house, clock,
                                                             monkeypatch):
    """A dead zigbee2mqtt behind the broker's stale 'online' used to pass."""
    _send(plugin, f"{GARAGE}/bridge/state", {"state": "online"}, retain=True)
    _check(plugin, clock, 5)
    _check(plugin, clock, PROBE_ANSWER_WAIT)
    failed = _connection_test_failures(plugin, monkeypatch)
    assert any(f"bridge '{GARAGE}' does not answer a health check" in m
               for m in failed), failed
    assert not any(f"bridge '{HOUSE}'" in m for m in failed), failed


def test_connection_test_names_a_bridge_known_only_from_the_broker(plugin, house,
                                                                   monkeypatch):
    _send(plugin, f"{HOUSE}/bridge/state", {"state": "online"}, retain=True)
    failed = _connection_test_failures(plugin, monkeypatch)
    assert any(f"bridge '{HOUSE}' has not been heard since the plugin connected" in m
               for m in failed), failed


def test_connection_test_passes_once_each_bridge_is_heard(plugin, house, monkeypatch):
    for prefix in (HOUSE, GARAGE):
        _send(plugin, f"{prefix}/bridge/state", {"state": "online"}, retain=True)
        _send(plugin, f"{prefix}/bridge/response/health_check", {"status": "ok"})
    assert _connection_test_failures(plugin, monkeypatch) == []
    assert any(level == "INFO" and "Connection test PASSED" in m
               for level, m in plugin.logger.records)


# ── 62: a device restarted mid-outage keeps its mark ────────────────────────

def test_a_restart_mid_outage_keeps_the_mark(plugin, house, clock, logs):
    _lose_broker_past_the_grace(plugin, clock)
    plugin.deviceStopComm(house["shed"])
    plugin.deviceStartComm(house["shed"])
    assert house["shed"].errorState == LINK
    assert not logs.activity_has("left over")
    assert None not in house["shed"].error_writes


# ── 105: a prefix no longer in the settings ─────────────────────────────────

def test_devices_on_a_dropped_prefix_are_marked_after_the_grace(plugin, house, clock):
    plugin.pluginPrefs["mqtt_garage_topic_prefix"] = "garage_typo"
    _check(plugin, clock)
    assert house[f"coord_{GARAGE}"].states["mqttConnected"] is False
    assert house[f"coord_{HOUSE}"].states["mqttConnected"] is True
    _check(plugin, clock, LINK_DOWN_GRACE + 1)
    assert house["shed"].errorState == LINK
    assert not house["plug"].errorState


# ── 55: sleep ───────────────────────────────────────────────────────────────

def test_no_outage_is_announced_between_sleep_and_wake(plugin, house, clock, logs,
                                                       monkeypatch):
    monkeypatch.setattr(plugin, "_stop_mqtt", lambda: setattr(plugin, "mqtt_connected", False))
    monkeypatch.setattr(plugin, "_start_mqtt", lambda: None)
    plugin.prepare_to_sleep()
    _check(plugin, clock, 1)                 # one pass before the Mac sleeps
    _check(plugin, clock, 6 * 3600)          # the Mac wakes; wake_up not yet run
    _check(plugin, clock, 5)
    assert not logs.event_has("Cannot hear")
    assert not house["shed"].errorState
    plugin.wake_up()
    _check(plugin, clock, 5)
    assert not house["shed"].errorState


# ── 46: a wedged connection counts as a lost one ────────────────────────────

def test_a_wedge_marks_once_the_probe_echo_is_missing(plugin, house, clock, logs):
    plugin.last_rx_ts = clock.now
    clock.now += 320
    plugin._probe_sent_ts = clock.now - 15          # the watchdog's probe, no echo
    _check(plugin, clock)
    assert house["shed"].errorState == LINK and house["leak"].errorState == LINK
    assert logs.event_has("gone silent", level="WARNING")
    assert house[f"coord_{HOUSE}"].states["mqttConnected"] is False


def test_an_echoed_probe_is_no_wedge(plugin, house, clock):
    plugin._probe_sent_ts = clock.now
    clock.now += 15
    plugin.last_rx_ts = clock.now                   # the echo came back
    _check(plugin, clock)
    assert not house["shed"].errorState


# ── 136: a bridge back online has its mains devices asked again ─────────────

def test_a_bridge_back_online_asks_its_mains_devices(plugin, house, clock):
    _send(plugin, f"{GARAGE}/bridge/state", {"state": "online"})
    _send(plugin, f"{GARAGE}/bridge/state", {"state": "offline"})
    house["asked"].clear()
    _send(plugin, f"{GARAGE}/bridge/state", {"state": "online"})
    assert not house["asked"], "not before zigbee2mqtt has settled"
    _send(plugin, f"{GARAGE}/bridge/devices", [])
    assert house["asked"] == [(GARAGE, "Shed")]


def test_or_thirty_seconds_later_without_a_device_list(plugin, house, clock):
    _send(plugin, f"{GARAGE}/bridge/state", {"state": "online"})
    _send(plugin, f"{GARAGE}/bridge/state", {"state": "offline"})
    house["asked"].clear()
    _send(plugin, f"{GARAGE}/bridge/state", {"state": "online"})
    _check(plugin, clock, 10)
    assert not house["asked"]
    _check(plugin, clock, 25)
    assert house["asked"] == [(GARAGE, "Shed")]
    _check(plugin, clock, 60)
    assert house["asked"] == [(GARAGE, "Shed")], "once"


def test_the_first_bridge_state_asks_nothing(plugin, house, clock):
    house["asked"].clear()
    _send(plugin, f"{GARAGE}/bridge/state", {"state": "online"}, retain=True)
    _send(plugin, f"{GARAGE}/bridge/devices", [], retain=True)
    _check(plugin, clock, 60)
    assert not house["asked"]


# ── offline marks set this session ──────────────────────────────────────────

def test_an_offline_mark_waits_for_the_bridge_to_be_heard(plugin, house, clock, logs):
    _send(plugin, f"{HOUSE}/Leak/availability", {"state": "offline"})
    assert house["leak"].errorState == "offline"
    _reconnect(plugin, clock)
    _send(plugin, f"{HOUSE}/Leak/availability", {"state": "online"}, retain=True)
    _check(plugin, clock, 5)
    assert house["leak"].errorState == "offline"
    _send(plugin, f"{HOUSE}/Plug", {"state": "ON"})
    _check(plugin, clock, 5)
    assert not house["leak"].errorState
    assert logs.event_has("Leak: back online")
