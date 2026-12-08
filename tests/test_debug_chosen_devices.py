#! /usr/bin/env python
# -*- coding: utf-8 -*-
# Filename:    test_debug_chosen_devices.py
# Description: Debug Devices... logs every message received from the devices
#              ticked, and every command sent to them, to the plugin's own
#              log, until the list is cleared, the plugin restarts or a time
#              limit passes. Every other device logs as before.
# Author:      CliveS & Claude Opus 5.5
# Date:        07-12-2026
# Version:     1.0
"""Feature batch F1, gap 11."""

import time

import pytest

import indigo  # stub

HOUSE = "zigbee2mqtt"


class _Client:
    def __init__(self):
        self.published = []

    def publish(self, topic, payload, qos=0):
        self.published.append((topic, payload))
        return type("_Info", (), {"rc": 0})()


@pytest.fixture
def two(plugin, make_device):
    lamp = make_device(8401, "Hall Lamp", "z2mLight",
                       pluginProps={"friendly_name": "Hall Lamp", "mqtt_prefix": HOUSE,
                                    "ieee_address": "0x00124b00deadbe41"})
    door = make_device(8402, "Back Door", "z2mContactSensor",
                       pluginProps={"friendly_name": "Back Door", "mqtt_prefix": HOUSE,
                                    "ieee_address": "0x00124b00deadbe42"})
    return lamp, door


def _debug_lines(plugin):
    return [m for level, m in plugin.logger.records if m.startswith("Debug '")]


def _choose(plugin, ids, minutes="60", stop=False):
    values = indigo.Dict({"devices": [str(i) for i in ids], "minutes": minutes,
                          "stopAll": stop})
    return plugin.menu_debug_devices(values, "debugDevicesMenu")


def _receive(plugin, topic, payload, retained=False):
    plugin.msg_queue.put((topic, payload, retained))
    plugin._drain_queue()


def test_a_chosen_device_s_messages_go_to_the_plugin_s_own_log(plugin, two, logs):
    lamp, _door = two
    _choose(plugin, [lamp.id])
    _receive(plugin, f"{HOUSE}/Hall Lamp", {"state": "ON", "brightness": 120})
    _receive(plugin, f"{HOUSE}/Back Door", {"contact": False})
    lines = _debug_lines(plugin)
    assert len(lines) == 1
    assert "Hall Lamp" in lines[0] and f"{HOUSE}/Hall Lamp" in lines[0]
    assert '"brightness": 120' in lines[0]
    assert ("DEBUG", lines[0]) in plugin.logger.records
    assert not any(m.startswith("Debug '") for m in logs.event_messages)


def test_the_menu_answer_says_which_devices_and_for_how_long(plugin, two, logs):
    lamp, door = two
    _choose(plugin, [lamp.id, door.id], minutes="15")
    said = [m for m in logs.event_messages if "Debugging" in m]
    assert len(said) == 1
    assert "Back Door and Hall Lamp" in said[0] and "15 minutes" in said[0]


def test_availability_and_other_device_topics_count_too(plugin, two):
    lamp, _door = two
    _choose(plugin, [lamp.id])
    _receive(plugin, f"{HOUSE}/Hall Lamp/availability", {"state": "online"})
    assert any(f"{HOUSE}/Hall Lamp/availability" in m for m in _debug_lines(plugin))


def test_a_retained_message_is_marked_so(plugin, two):
    lamp, _door = two
    _choose(plugin, [lamp.id])
    _receive(plugin, f"{HOUSE}/Hall Lamp", {"state": "OFF"}, retained=True)
    assert "retained" in _debug_lines(plugin)[0]


def test_a_long_payload_is_cut(plugin, two):
    lamp, _door = two
    _choose(plugin, [lamp.id])
    _receive(plugin, f"{HOUSE}/Hall Lamp", {"blob": "x" * 5000})
    line = _debug_lines(plugin)[0]
    assert len(line) < 1200
    assert "cut" in line


def test_a_command_sent_to_a_chosen_device_is_logged(plugin, two):
    lamp, door = two
    plugin.mqtt_client, plugin.mqtt_connected = _Client(), True
    _choose(plugin, [lamp.id])
    assert plugin._publish(f"{HOUSE}/Hall Lamp/set", {"state": "ON"}) is True
    assert plugin._publish(f"{HOUSE}/Back Door/get", {"contact": ""}) is True
    assert plugin._publish(f"{HOUSE}/bridge/request/device/configure",
                           {"id": "0x00124b00deadbe41"}) is True
    lines = _debug_lines(plugin)
    assert len(lines) == 2
    assert "sent" in lines[0] and f"{HOUSE}/Hall Lamp/set" in lines[0]
    assert "device/configure" in lines[1]


def test_a_command_that_could_not_go_says_so(plugin, two):
    lamp, _door = two
    plugin.mqtt_client, plugin.mqtt_connected = None, False
    _choose(plugin, [lamp.id])
    assert plugin._publish(f"{HOUSE}/Hall Lamp/set", {"state": "ON"}) is False
    assert "not sent" in _debug_lines(plugin)[0]


def test_the_time_limit_ends_it(plugin, two):
    lamp, _door = two
    _choose(plugin, [lamp.id], minutes="15")
    plugin._check_debug_expiry(now=time.time() + 15 * 60 + 1)
    plugin.logger.records.clear()
    _receive(plugin, f"{HOUSE}/Hall Lamp", {"state": "ON"})
    assert _debug_lines(plugin) == []
    assert plugin._debug_devices == {}


def test_the_end_of_the_time_limit_is_said_in_the_plugin_s_own_log(plugin, two, logs):
    lamp, _door = two
    _choose(plugin, [lamp.id], minutes="15")
    plugin._check_debug_expiry(now=time.time() + 15 * 60 + 1)
    assert any("Hall Lamp" in m and "ended" in m for level, m in plugin.logger.records)
    assert not any("ended" in m for m in logs.event_messages)


@pytest.mark.parametrize("how", ["stop", "none"])
def test_the_list_can_be_cleared(plugin, two, logs, how):
    lamp, _door = two
    _choose(plugin, [lamp.id])
    if how == "stop":
        _choose(plugin, [lamp.id], stop=True)
    else:
        _choose(plugin, [])
    assert plugin._debug_devices == {}
    plugin.logger.records.clear()
    _receive(plugin, f"{HOUSE}/Hall Lamp", {"state": "ON"})
    assert _debug_lines(plugin) == []
    assert any("stopped" in m for m in logs.event_messages)


@pytest.mark.parametrize("minutes, expected", [("abc", 60), ("", 60), (None, 60),
                                                ("-5", 60), ("240", 240)])
def test_the_time_limit_is_read_safely(plugin, two, minutes, expected):
    lamp, _door = two
    before = time.time()
    _choose(plugin, [lamp.id], minutes=minutes)
    until = plugin._debug_devices[lamp.id]
    assert before + expected * 60 - 5 <= until <= time.time() + expected * 60 + 5


def test_the_dialog_opens_with_the_current_devices_ticked(plugin, two):
    lamp, door = two
    _choose(plugin, [door.id])
    values, errors = plugin.getMenuActionConfigUiValues("debugDevicesMenu")
    assert list(values["devices"]) == [str(door.id)]
    other, _errors = plugin.getMenuActionConfigUiValues("networkMapMenu")
    assert "devices" not in other


def test_the_list_offers_devices_but_not_coordinators(plugin, two, make_device):
    make_device(8409, "Z2M Bridge", "z2mCoordinator", pluginProps={"mqtt_prefix": HOUSE})
    rows = plugin.list_debug_devices()
    assert [label for _value, label in rows] == ["Back Door", "Hall Lamp"]


def test_a_device_chosen_then_deleted_is_dropped_quietly(plugin, two):
    lamp, _door = two
    _choose(plugin, [lamp.id, 999999])
    assert set(plugin._debug_devices) == {lamp.id}


def test_with_nothing_chosen_a_message_costs_no_lookup(plugin, two, monkeypatch):
    monkeypatch.setattr(plugin, "_debug_routes",
                        lambda: (_ for _ in ()).throw(AssertionError("looked up")))
    _receive(plugin, f"{HOUSE}/Hall Lamp", {"state": "ON"})
