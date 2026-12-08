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
    """Counted after the drain: the run loop logs and carries on past an
    exception, so a lookup that raised could never fail this test (F1 audit,
    item 4)."""
    calls = []
    real_for = plugin._debug_device_for
    real_build = plugin._build_debug_routes
    monkeypatch.setattr(plugin, "_debug_device_for",
                        lambda *a, **k: calls.append("for") or real_for(*a, **k))
    monkeypatch.setattr(plugin, "_build_debug_routes",
                        lambda: calls.append("build") or real_build())
    plugin.mqtt_connected = True
    plugin.mqtt_client = _Client()
    _receive(plugin, f"{HOUSE}/Hall Lamp", {"state": "ON"})
    plugin._publish(f"{HOUSE}/Hall Lamp/set", {"state": "ON"})
    assert calls == []
    _choose(plugin, [two[0].id])
    _receive(plugin, f"{HOUSE}/Hall Lamp", {"state": "ON"})
    assert calls.count("for") == 1          # and the count can be seen to move


def test_the_routes_are_worked_out_at_the_menu_not_for_each_message(plugin, two,
                                                                    monkeypatch):
    """F1 audit, item 1: fifty messages for a device not chosen used to cost
    fifty look-ups of every debugged device."""
    lamp, door = two
    _choose(plugin, [lamp.id])
    looked = []
    real = indigo.devices.__class__.__getitem__

    def counting(self, key):
        looked.append(key)
        return real(self, key)

    monkeypatch.setattr(indigo.devices.__class__, "__getitem__", counting)
    for _ in range(50):
        plugin._debug_note_received(f"{HOUSE}/Back Door", {"contact": True})
        plugin._debug_note_sent(f"{HOUSE}/Back Door/set", {"x": 1}, True)
    assert looked == []
    plugin._debug_note_received(f"{HOUSE}/Hall Lamp", {"state": "ON"})
    assert looked == [lamp.id]              # one, for the line that was written


def test_a_debugged_device_that_restarts_has_its_topics_worked_out_again(plugin, two):
    lamp, _door = two
    _choose(plugin, [lamp.id])
    lamp.pluginProps["friendly_name"] = "Landing Lamp"
    plugin._debug_device_restarted(lamp)
    plugin.logger.records.clear()
    _receive(plugin, f"{HOUSE}/Hall Lamp", {"state": "ON"})
    _receive(plugin, f"{HOUSE}/Landing Lamp", {"state": "ON"})
    assert len(_debug_lines(plugin)) == 1 and "Landing Lamp" in _debug_lines(plugin)[0]


def test_device_start_works_the_topics_out_again(plugin, two, monkeypatch):
    lamp, door = two
    _choose(plugin, [lamp.id])
    built = []
    monkeypatch.setattr(plugin, "_build_debug_routes", lambda: built.append(1))
    plugin._debug_device_restarted(door)        # not debugged: nothing to do
    assert built == []
    plugin.deviceStartComm(lamp)
    assert built == [1]


def test_messages_queued_past_the_time_limit_are_not_logged(plugin, two, monkeypatch):
    """F1 audit, item 1: the limit was checked only after a drain, so twenty
    queued messages handled after it were all logged before 'ended'."""
    lamp, _door = two
    _choose(plugin, [lamp.id], minutes="1")
    plugin.logger.records.clear()
    for _ in range(20):
        plugin.msg_queue.put((f"{HOUSE}/Hall Lamp", {"state": "ON"}, False))
    late = time.time() + 61
    monkeypatch.setattr(time, "time", lambda: late)
    plugin._drain_queue()
    assert _debug_lines(plugin) == ["Debug 'Hall Lamp': ended, its time limit passed."]
    assert plugin._debug_devices == {} and plugin._debug_route_list == ()


def test_a_command_sent_past_the_time_limit_is_not_logged(plugin, two):
    lamp, _door = two
    _choose(plugin, [lamp.id], minutes="1")
    plugin.logger.records.clear()
    assert plugin._debug_device_for(f"{HOUSE}/Hall Lamp/set", {"state": "ON"},
                                    now=time.time() + 61) is None
    assert plugin._debug_device_for(f"{HOUSE}/Hall Lamp/set", {"state": "ON"}) is lamp


def test_the_longest_name_wins_whichever_was_chosen_first(plugin, make_device):
    short = make_device(8411, "Lamp", "z2mLight",
                        pluginProps={"friendly_name": "Lamp", "mqtt_prefix": HOUSE})
    longer = make_device(8412, "Lamp Left", "z2mLight",
                         pluginProps={"friendly_name": "Lamp/Left", "mqtt_prefix": HOUSE})
    _choose(plugin, [short.id, longer.id])
    assert plugin._debug_device_for(f"{HOUSE}/Lamp/Left") is longer
    assert plugin._debug_device_for(f"{HOUSE}/Lamp/Left/set") is longer
    assert plugin._debug_device_for(f"{HOUSE}/Lamp") is short
    assert [route[1] for route in plugin._debug_route_list] == ["Lamp/Left", "Lamp"]


def test_the_end_is_said_before_a_later_message_is_noted(plugin, two):
    """A message that arrives after one device's time is up, and before the
    run loop has looked, says 'ended' first and then notes the message of the
    device still being watched."""
    lamp, door = two
    _choose(plugin, [lamp.id], minutes="15")
    plugin._debug_devices[door.id] = time.time() + 3600
    plugin._debug_devices[lamp.id] = time.time() - 1
    plugin._build_debug_routes()
    plugin.logger.records.clear()
    plugin._debug_note_received(f"{HOUSE}/Back Door", {"contact": False})
    lines = _debug_lines(plugin)
    assert len(lines) == 2
    assert lines[0] == "Debug 'Hall Lamp': ended, its time limit passed."
    assert lines[1].startswith("Debug 'Back Door': received")
    assert list(plugin._debug_devices) == [door.id]


def test_a_watched_device_deleted_from_indigo_is_dropped_at_its_next_message(plugin, two):
    lamp, door = two
    _choose(plugin, [lamp.id, door.id])
    del indigo.devices._by_id[lamp.id]
    _receive(plugin, f"{HOUSE}/Hall Lamp", {"state": "ON"})
    assert list(plugin._debug_devices) == [door.id]
    assert [route[3] for route in plugin._debug_route_list] == [door.id]
