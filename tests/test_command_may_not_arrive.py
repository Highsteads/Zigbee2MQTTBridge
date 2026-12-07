#! /usr/bin/env python
# -*- coding: utf-8 -*-
# Filename:    test_command_may_not_arrive.py
# Description: What a command's log lines say when it may not arrive (deep
#              review 07-12-2026). Findings 54 and 135: a command to a device,
#              or through a bridge, that zigbee2mqtt reports offline was logged
#              'sent' and nothing more. It is still passed on (zigbee2mqtt may
#              reach it), but the Event Log now says once per device per outage
#              that it may not arrive. Finding 50: a publish refused with paho's
#              "no connection" stays in paho's queue and may be delivered when
#              the link returns, so it is no longer called "not delivered".
# Author:      CliveS & Claude Opus 5.5
# Date:        07-12-2026

import pytest

import z2m_link_health

HOUSE   = "zigbee2mqtt"
OFFLINE = z2m_link_health.OFFLINE_ERROR
NOT_ANSWERING = z2m_link_health.NOT_ANSWERING


class _Info:
    def __init__(self, rc):
        self.rc = rc


class _Client:
    def __init__(self, rc=0):
        self.rc        = rc
        self.published = []

    def publish(self, topic, payload, qos=0):
        self.published.append((topic, payload, qos))
        return _Info(self.rc)


@pytest.fixture
def broker(plugin, monkeypatch):
    monkeypatch.setattr(plugin, "_fire_event", lambda *a, **k: None)
    plugin.mqtt_connected = True
    plugin.mqtt_client    = _Client()
    return plugin.mqtt_client


def _lamp(plugin, make_device, dev_id=5101, name="Porch Lamp"):
    dev = make_device(dev_id, name, "z2mLight",
                      pluginProps={"friendly_name": name,
                                   "ieee_address": f"0x00124b00deadb{dev_id:03d}"[-18:],
                                   "mqtt_prefix": HOUSE},
                      states={"onOffState": False, "availability": "online"})
    plugin.friendly_name_map[(HOUSE, name)] = dev.id
    return dev


def _switch_on(plugin, dev):
    return plugin._publish_cmd(f"{HOUSE}/{dev.pluginProps['friendly_name']}/set",
                               {"state": "ON"}, dev, "on")


def _availability(plugin, dev, state):
    plugin._process_availability(dev.pluginProps["friendly_name"], {"state": state},
                                 prefix=HOUSE)


def _cmd_warnings(logs):
    return [m for m in logs.at("WARNING") if "may not arrive" in m]


# ── 54: the device reads offline ─────────────────────────────────────────────

def test_a_command_to_an_offline_device_is_still_sent_and_said_once(
        plugin, make_device, broker, logs):
    dev = _lamp(plugin, make_device)
    _availability(plugin, dev, "offline")
    assert dev.errorState == OFFLINE
    logs.event.clear()

    assert _switch_on(plugin, dev) is True
    assert _switch_on(plugin, dev) is True
    assert [t for t, _p, _q in broker.published] == [f"{HOUSE}/Porch Lamp/set"] * 2, \
        "the command is still passed on: zigbee2mqtt may yet reach it"
    warnings = _cmd_warnings(logs)
    assert len(warnings) == 1, "once per device per outage, not once per command"
    assert "Porch Lamp" in warnings[0] and "offline" in warnings[0]
    assert all("offline" in m for m in logs.activity if m.startswith('sent "Porch Lamp"'))


def test_the_next_outage_is_said_again(plugin, make_device, broker, logs):
    dev = _lamp(plugin, make_device)
    _availability(plugin, dev, "offline")
    _switch_on(plugin, dev)
    _availability(plugin, dev, "online")
    _switch_on(plugin, dev)
    _availability(plugin, dev, "offline")
    _switch_on(plugin, dev)
    assert len(_cmd_warnings(logs)) == 2


def test_an_online_device_gets_no_note(plugin, make_device, broker, logs):
    dev = _lamp(plugin, make_device)
    _availability(plugin, dev, "online")
    _switch_on(plugin, dev)
    assert not _cmd_warnings(logs)
    assert logs.activity_has('sent "Porch Lamp" on')
    assert not any("offline" in m for m in logs.activity)


def test_each_offline_device_is_said_once(plugin, make_device, broker, logs):
    one = _lamp(plugin, make_device, 5101, "Porch Lamp")
    two = _lamp(plugin, make_device, 5102, "Path Lamp")
    for dev in (one, two):
        _availability(plugin, dev, "offline")
    for _ in range(3):
        _switch_on(plugin, one)
        _switch_on(plugin, two)
    warnings = _cmd_warnings(logs)
    assert len(warnings) == 2
    assert any("Porch Lamp" in m for m in warnings)
    assert any("Path Lamp" in m for m in warnings)


def test_a_failed_publish_gets_no_offline_note(plugin, make_device, broker, logs):
    dev = _lamp(plugin, make_device)
    _availability(plugin, dev, "offline")
    broker.rc = 1                                   # refused outright
    assert _switch_on(plugin, dev) is False
    assert not _cmd_warnings(logs), "the ERROR already says it did not go"
    assert logs.at("ERROR")


# ── 135: the bridge reads offline or not answering ──────────────────────────

def test_a_command_while_the_bridge_is_offline_is_said_once(plugin, make_device, broker,
                                                            logs):
    dev = _lamp(plugin, make_device)
    plugin._process_bridge_state({"state": "offline"}, HOUSE)
    logs.event.clear()
    for _ in range(3):
        assert _switch_on(plugin, dev) is True
    assert len(broker.published) == 3
    warnings = _cmd_warnings(logs)
    assert len(warnings) == 1
    assert "Porch Lamp" in warnings[0] and f"'{HOUSE}'" in warnings[0]
    assert "offline" in warnings[0]


def test_a_bridge_that_does_not_answer_is_named_so(plugin, make_device, broker, logs):
    dev = _lamp(plugin, make_device)
    plugin._mark_not_answering(HOUSE, 1_800_000_000.0)
    logs.event.clear()
    _switch_on(plugin, dev)
    warnings = _cmd_warnings(logs)
    assert len(warnings) == 1 and "not answering" in warnings[0]


def test_the_bridge_coming_back_ends_the_outage(plugin, make_device, broker, logs):
    dev = _lamp(plugin, make_device)
    plugin._process_bridge_state({"state": "offline"}, HOUSE)
    _switch_on(plugin, dev)
    plugin._process_bridge_state({"state": "online"}, HOUSE)
    _switch_on(plugin, dev)
    assert len(_cmd_warnings(logs)) == 1, "nothing to say while it is online"
    plugin._process_bridge_state({"state": "offline"}, HOUSE)
    _switch_on(plugin, dev)
    assert len(_cmd_warnings(logs)) == 2


def test_an_unknown_bridge_state_says_nothing(plugin, make_device, broker, logs):
    dev = _lamp(plugin, make_device)
    assert HOUSE not in plugin._bridge_state_cache
    _switch_on(plugin, dev)
    assert not _cmd_warnings(logs), "no information is not an outage"


def test_the_other_bridge_being_offline_says_nothing(plugin, make_device, broker, logs):
    plugin.pluginPrefs["mqtt_garage_topic_prefix"] = "zigbee2mqtt_garage"
    dev = _lamp(plugin, make_device)
    plugin._process_bridge_state({"state": "offline"}, "zigbee2mqtt_garage")
    _switch_on(plugin, dev)
    assert not _cmd_warnings(logs)


def test_a_prefix_inside_a_longer_prefix_is_not_confused(plugin, make_device, broker, logs):
    """'zigbee2mqtt' offline must not be read into a command for 'zigbee2mqtt/garage'."""
    plugin.pluginPrefs["mqtt_garage_topic_prefix"] = "zigbee2mqtt/garage"
    dev = make_device(5103, "Garage Lamp", "z2mLight",
                      pluginProps={"friendly_name": "Garage Lamp",
                                   "ieee_address": "0x00124b00deadb103",
                                   "mqtt_prefix": "zigbee2mqtt/garage"})
    plugin._process_bridge_state({"state": "offline"}, HOUSE)
    plugin._process_bridge_state({"state": "online"}, "zigbee2mqtt/garage")
    plugin._publish_cmd("zigbee2mqtt/garage/Garage Lamp/set", {"state": "ON"}, dev, "on")
    assert not _cmd_warnings(logs)


# ── 50: paho's "no connection" keeps the message ────────────────────────────

def test_no_connection_is_not_called_undelivered(plugin, make_device, broker, logs):
    dev = _lamp(plugin, make_device)
    broker.rc = 4                                   # paho MQTT_ERR_NO_CONN
    assert _switch_on(plugin, dev) is False
    every = " ".join(logs.event_messages + logs.activity)
    assert "not queued" not in every
    assert "not delivered" not in every
    errors = logs.at("ERROR")
    assert len(errors) == 1
    assert "Porch Lamp" in errors[0]
    assert "may still" in errors[0], "paho resends it when the same link returns"
    assert not logs.activity_has('sent "')


def test_other_refusals_keep_their_wording(plugin, make_device, broker, logs):
    dev = _lamp(plugin, make_device)
    broker.rc = 1
    assert _switch_on(plugin, dev) is False
    errors = logs.at("ERROR")
    assert len(errors) == 1 and "not delivered" in errors[0]


def test_a_stale_refusal_does_not_colour_the_next_command(plugin, make_device, broker,
                                                          logs, monkeypatch):
    """A refusal remembered from an earlier publish must not be read as this one's."""
    dev = _lamp(plugin, make_device)
    broker.rc = 4
    _switch_on(plugin, dev)
    monkeypatch.setattr(plugin, "_publish", lambda t, p: False)
    logs.event.clear()
    _switch_on(plugin, dev)
    errors = logs.at("ERROR")
    assert len(errors) == 1 and "not delivered" in errors[0]


def test_a_channel_of_an_offline_switch_is_judged_by_its_switch(plugin, make_device,
                                                                broker, logs):
    """A further channel has no zigbee2mqtt name: its commands carry the
    switch's, so the switch's outage is the one that counts."""
    switch = make_device(5110, "Landing Switch", "z2mRelay",
                         pluginProps={"friendly_name": "Landing",
                                      "ieee_address": "0x00124b00deadb110",
                                      "mqtt_prefix": HOUSE},
                         states={"onOffState": False})
    plugin.friendly_name_map[(HOUSE, "Landing")] = switch.id
    channel = make_device(5111, "Landing Switch [Channel L2]", "z2mRelayChannel",
                          pluginProps={"primary_device_id": str(switch.id),
                                       "channel_endpoint": "l2"})
    _availability(plugin, switch, "offline")
    for _ in range(2):
        plugin._publish_cmd(f"{HOUSE}/Landing/set", {"state_l2": "ON"}, channel, "on")
    warnings = _cmd_warnings(logs)
    assert len(warnings) == 1 and "Landing Switch [Channel L2]" in warnings[0]
    _availability(plugin, switch, "online")
    _availability(plugin, switch, "offline")
    plugin._publish_cmd(f"{HOUSE}/Landing/set", {"state_l2": "ON"}, channel, "on")
    assert len(_cmd_warnings(logs)) == 2


# ── what the P2 audit's surviving mutants got past ──────────────────────────

def test_each_device_on_a_dead_bridge_is_said_once(plugin, make_device, broker, logs):
    """Once per device, not once per bridge: the second device's commands may
    not arrive either, and its warning names it."""
    one = _lamp(plugin, make_device, 5101, "Porch Lamp")
    two = _lamp(plugin, make_device, 5102, "Path Lamp")
    plugin._process_bridge_state({"state": "offline"}, HOUSE)
    logs.event.clear()
    for _ in range(3):
        _switch_on(plugin, one)
        _switch_on(plugin, two)
    warnings = _cmd_warnings(logs)
    assert len(warnings) == 2
    assert len([m for m in warnings if m.startswith("Porch Lamp:")]) == 1
    assert len([m for m in warnings if m.startswith("Path Lamp:")]) == 1


def test_both_are_said_again_at_the_bridges_next_outage(plugin, make_device, broker,
                                                        logs):
    one = _lamp(plugin, make_device, 5101, "Porch Lamp")
    two = _lamp(plugin, make_device, 5102, "Path Lamp")
    for _ in range(2):
        plugin._process_bridge_state({"state": "offline"}, HOUSE)
        _switch_on(plugin, one)
        _switch_on(plugin, two)
        plugin._process_bridge_state({"state": "online"}, HOUSE)
    assert len(_cmd_warnings(logs)) == 4


def test_a_device_that_only_shows_the_offline_error_is_still_warned_about(
        plugin, make_device, broker, logs):
    """After a plugin restart the offline mark is not in memory yet: all there
    is to go on is the red 'offline' the device still shows."""
    dev = _lamp(plugin, make_device)
    dev.errorState = OFFLINE
    assert dev.id not in plugin._offline_marked
    for _ in range(2):
        assert _switch_on(plugin, dev) is True
    warnings = _cmd_warnings(logs)
    assert len(warnings) == 1 and "reports the device offline" in warnings[0]


def test_another_error_on_the_device_is_not_called_offline(plugin, make_device, broker,
                                                           logs):
    dev = _lamp(plugin, make_device)
    dev.errorState = "low signal"
    _switch_on(plugin, dev)
    assert not _cmd_warnings(logs)
