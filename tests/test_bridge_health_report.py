#! /usr/bin/env python
# -*- coding: utf-8 -*-
# Filename:    test_bridge_health_report.py
# Description: bridge/health and bridge/info (deep review 07-12-2026).
#              * 58, 115: healthLastUpdate is the age of the memory figure (the
#                startup_z2m_check script reads it that way), so it moves only
#                when a report carried the figure.
#              * 60: one malformed device entry no longer stops the rest of the
#                report.
#              * 141: a health entry is the bridge talking about a device, not
#                the device talking. Counters are written only when they change,
#                and the message rate never on a device marked offline or
#                'bridge down', so a dead device's comm time is not kept fresh.
#              * 59: bridgeRestartRequired fires on a live change to true, not
#                on the retained replay every plugin start brings.
# Author:      CliveS & Claude Opus 5.5
# Date:        07-12-2026
# Version:     1.0

import json
from datetime import datetime

import indigo  # stub
import pytest

PREFIX = "zigbee2mqtt"

HEALTH = {
    "response_time": 1786726129574,
    "os":      {"load_average": [0.12, 0.08, 0.05], "memory_percent": 88.37},
    "process": {"uptime_sec": 1045872, "memory_used_mb": 114.06},
    "mqtt":    {"connected": True, "queued": 0, "published": 273162, "received": 941},
    "devices": {"0xaaa": {"messages": 6575, "messages_per_sec": 0.0063,
                          "leave_count": 0, "network_address_changes": 0}},
}


class _Msg:
    def __init__(self, topic, payload, retain):
        self.topic   = topic
        self.payload = json.dumps(payload).encode("utf-8")
        self.retain  = retain


def _send(plugin, topic, payload, retain=False):
    plugin._on_mqtt_message(None, None, _Msg(topic, payload, retain))
    plugin._drain_queue()


@pytest.fixture
def coord(plugin, make_device, monkeypatch):
    events = []
    monkeypatch.setattr(plugin, "_fire_event",
                        lambda event_id, prefix, *a, **k: events.append(event_id))
    dev = make_device(7301, "Bridge", "z2mCoordinator",
                      pluginProps={"mqtt_prefix": PREFIX},
                      states={"healthOsMemoryPercent": 0.0, "healthOsLoad1": 0.0,
                              "healthProcessMemoryMb": 0.0, "healthProcessUptime": "",
                              "healthMqttQueued": 0, "healthMqttPublished": 0,
                              "healthMqttReceived": 0, "healthLastUpdate": "",
                              "restartRequired": False, "lastUpdate": "",
                              "status": ""})
    plugin.coordinator_map[PREFIX] = dev.id
    dev.events = events
    return dev


# ── 58, 115: the stamp belongs to the memory figure ─────────────────────────

def test_the_stamp_is_the_report_time_in_the_usual_format(plugin, coord):
    plugin._process_bridge_health(HEALTH, PREFIX)
    stamp = coord.states["healthLastUpdate"]
    expected = datetime.fromtimestamp(HEALTH["response_time"] / 1000.0)
    assert datetime.strptime(stamp, "%Y-%m-%d %H:%M:%S") == expected.replace(microsecond=0)
    assert coord.states["healthOsMemoryPercent"] == 88.37


@pytest.mark.parametrize("os_info", [
    pytest.param({"load_average": [0.5, 0.4, 0.3]}, id="no memory figure"),
    pytest.param({"load_average": [0.5, 0.4, 0.3], "memory_percent": None}, id="null"),
    pytest.param({"load_average": [0.5, 0.4, 0.3], "memory_percent": "high"}, id="junk"),
])
def test_a_report_without_the_memory_figure_leaves_its_stamp(plugin, coord, os_info):
    plugin._process_bridge_health(HEALTH, PREFIX)
    stamp = coord.states["healthLastUpdate"]
    later = {**HEALTH, "response_time": HEALTH["response_time"] + 600_000, "os": os_info}
    plugin._process_bridge_health(later, PREFIX)
    assert coord.states["healthLastUpdate"] == stamp
    assert coord.states["healthOsMemoryPercent"] == 88.37
    assert coord.states["healthOsLoad1"] == 0.5, "the rest of the report is still used"


def test_an_unreadable_report_time_moves_no_stamp(plugin, coord):
    plugin._process_bridge_health(HEALTH, PREFIX)
    stamp = coord.states["healthLastUpdate"]
    plugin._process_bridge_health({**HEALTH, "response_time": "soon"}, PREFIX)
    assert coord.states["healthLastUpdate"] == stamp


@pytest.mark.parametrize("section", ["os", "process", "mqtt"])
def test_a_section_of_the_wrong_shape_is_skipped(plugin, coord, logs, section):
    plugin._process_bridge_health({**HEALTH, section: ["not", "an", "object"]}, PREFIX)
    assert not logs.at("ERROR")
    assert coord.states["healthMqttPublished"] == (0 if section == "mqtt" else 273162)


# ── 60: one bad entry ───────────────────────────────────────────────────────

def test_one_malformed_entry_does_not_stop_the_rest(plugin, coord, make_device, logs):
    first  = make_device(7302, "First Sensor", "z2mSensor")
    second = make_device(7303, "Second Sensor", "z2mSensor")
    plugin.ieee_map["0xaaa"] = first.id
    plugin.ieee_map["0xbbb"] = second.id
    payload = {**HEALTH, "devices": {
        "0xaaa": {"messages_per_sec": "junk", "leave_count": 2,
                  "network_address_changes": [1]},
        "0xbbb": {"messages_per_sec": 0.02, "leave_count": 3,
                  "network_address_changes": 1},
    }}
    plugin._process_bridge_health(payload, PREFIX)
    assert first.states.get("leaveCount") == 2, "the good fields of a bad entry are kept"
    assert "messagesPerSec" not in first.states
    assert "networkAddressChanges" not in first.states
    assert second.states["leaveCount"] == 3
    assert second.states["messagesPerSec"] == 0.02
    assert not logs.at("ERROR") and not logs.at("WARNING")


def test_an_entry_that_raises_leaves_the_others_written(plugin, coord, make_device,
                                                        logs, monkeypatch):
    """P1-N4: the coercions catch every piece of junk the other tests send, so
    the per-entry guard itself was never exercised. Here Indigo fails to hand
    back one device: that entry is reported once, and the rest are written."""
    first  = make_device(7308, "First Sensor", "z2mSensor")
    second = make_device(7309, "Second Sensor", "z2mSensor")
    plugin.ieee_map["0xaaa"] = first.id
    plugin.ieee_map["0xbbb"] = second.id
    registry = type(indigo.devices)
    real = registry.__getitem__

    def flaky(self, key):
        if key == first.id:
            raise RuntimeError("Indigo did not answer")
        return real(self, key)

    monkeypatch.setattr(registry, "__getitem__", flaky)
    payload = {**HEALTH, "devices": {
        "0xaaa": {"messages_per_sec": 0.01, "leave_count": 1, "network_address_changes": 0},
        "0xbbb": {"messages_per_sec": 0.02, "leave_count": 3, "network_address_changes": 1},
    }}
    plugin._process_bridge_health(payload, PREFIX)
    assert second.states["leaveCount"] == 3
    assert second.states["messagesPerSec"] == 0.02
    assert first.state_writes == []
    errors = [m for lvl, m in logs.event if lvl == "ERROR"]
    assert any("health report entry for '0xaaa'" in m for m in errors), errors
    assert not any("0xbbb" in m for m in errors), errors
    assert coord.states["healthMqttPublished"] == 273162, "the bridge's own figures too"


# ── 141: the bridge talking about a device is not the device talking ────────

def test_an_unchanged_report_writes_nothing(plugin, coord, make_device):
    dev = make_device(7304, "Hall Sensor", "z2mSensor")
    plugin.ieee_map["0xaaa"] = dev.id
    plugin._process_bridge_health(HEALTH, PREFIX)
    writes = len(dev.state_writes)
    plugin._process_bridge_health(HEALTH, PREFIX)
    assert len(dev.state_writes) == writes


@pytest.mark.parametrize("error", ["offline", "bridge down"])
def test_a_dead_device_has_nothing_written(plugin, coord, make_device, error):
    """Its rate decays a little each report; writing that would keep its comm
    time under ten minutes old for as long as it stays dead."""
    dev = make_device(7305, "Shed Sensor", "z2mSensor",
                      states={"messagesPerSec": 0.0063, "leaveCount": 0,
                              "networkAddressChanges": 0})
    dev.setErrorStateOnServer(error)
    plugin.ieee_map["0xaaa"] = dev.id
    decayed = {**HEALTH, "devices": {"0xaaa": {"messages_per_sec": 0.0058,
                                               "leave_count": 0,
                                               "network_address_changes": 0}}}
    plugin._process_bridge_health(decayed, PREFIX)
    assert dev.state_writes == []
    assert dev.errorState == error


def test_a_live_device_still_has_its_rate_written(plugin, coord, make_device):
    dev = make_device(7306, "Busy Sensor", "z2mSensor",
                      states={"messagesPerSec": 0.0063, "leaveCount": 0,
                              "networkAddressChanges": 0})
    plugin.ieee_map["0xaaa"] = dev.id
    busier = {**HEALTH, "devices": {"0xaaa": {"messages_per_sec": 0.0091,
                                              "leave_count": 0,
                                              "network_address_changes": 0}}}
    plugin._process_bridge_health(busier, PREFIX)
    assert dev.state_writes == [("messagesPerSec", 0.0091, None)]


def test_a_rejoin_on_a_dead_device_is_still_recorded(plugin, coord, make_device):
    dev = make_device(7307, "Loft Sensor", "z2mSensor",
                      states={"messagesPerSec": 0.0063, "leaveCount": 0,
                              "networkAddressChanges": 0})
    dev.setErrorStateOnServer("offline")
    plugin.ieee_map["0xaaa"] = dev.id
    rejoined = {**HEALTH, "devices": {"0xaaa": {"messages_per_sec": 0.0058,
                                                "leave_count": 1,
                                                "network_address_changes": 0}}}
    plugin._process_bridge_health(rejoined, PREFIX)
    assert dev.states["leaveCount"] == 1
    assert dev.errorState == "offline"


# ── 59: restart required ────────────────────────────────────────────────────

def _info(required):
    return {"version": "2.6.0", "restart_required": required}


def test_a_standing_flag_at_start_is_not_news(plugin, coord, logs):
    _send(plugin, f"{PREFIX}/bridge/info", _info(True), retain=True)
    assert coord.states["restartRequired"] is True
    assert not coord.events
    assert not logs.event, logs.event


def test_a_live_change_to_true_fires_once(plugin, coord, logs):
    _send(plugin, f"{PREFIX}/bridge/info", _info(False), retain=True)
    _send(plugin, f"{PREFIX}/bridge/info", _info(True))
    _send(plugin, f"{PREFIX}/bridge/info", _info(True))
    assert coord.events == ["bridgeRestartRequired"]
    assert len(logs.at("WARNING")) == 1


def test_a_change_seen_only_in_a_replay_is_said_without_the_event(plugin, coord, logs):
    """Set while the plugin was disconnected: worth one line, but the event
    is for a change seen as it happens."""
    _send(plugin, f"{PREFIX}/bridge/info", _info(False), retain=True)
    _send(plugin, f"{PREFIX}/bridge/info", _info(True), retain=True)
    assert not coord.events
    assert not logs.at("WARNING")
    assert len([m for m in logs.at("INFO") if "asking to be restarted" in m]) == 1


def test_cleared_and_set_again_fires_again(plugin, coord):
    _send(plugin, f"{PREFIX}/bridge/info", _info(False), retain=True)
    _send(plugin, f"{PREFIX}/bridge/info", _info(True))
    _send(plugin, f"{PREFIX}/bridge/info", _info(False))
    _send(plugin, f"{PREFIX}/bridge/info", _info(True))
    assert coord.events == ["bridgeRestartRequired", "bridgeRestartRequired"]
