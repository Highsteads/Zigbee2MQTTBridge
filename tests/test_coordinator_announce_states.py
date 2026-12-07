#! /usr/bin/env python
# -*- coding: utf-8 -*-
# Filename:    test_coordinator_announce_states.py
# Description: The coordinator's announce-only states (deep review 07-12-2026,
#              the plugin half of findings 9, 42 and 97). lastEvent* is one slot
#              shared by every event, so the device an announce trigger's script
#              reads could already be another event's. lastAnnounceDevice,
#              lastAnnounceTime and recentAnnounces are written only for
#              deviceAnnounced, in the same state write as lastEvent*, before the
#              trigger fires. Each recentAnnounces entry carries "onBefore": the
#              announcing device's on/off as the plugin held it when the
#              announce arrived, so Zigbee_Power_Cycle_Watch can tell a lamp
#              somebody had on from one that lit itself after a power cut.
#              The interface is fixed: that script reads it.
# Author:      CliveS & Claude Opus 5.5
# Date:        07-12-2026

import json
import re
import time
from datetime import datetime
from pathlib import Path

import indigo  # stub
import pytest
from indigo_stub import FakeTrigger

import z2m_link_health

HOUSE   = "zigbee2mqtt"
GARAGE  = "zigbee2mqtt_garage"
STAMP   = re.compile(r"^\d{4}-\d\d-\d\d \d\d:\d\d:\d\d$")
ANNOUNCE_STATES = ("lastAnnounceDevice", "lastAnnounceTime", "recentAnnounces")


class _Clock:
    def __init__(self, now=1_800_000_000.0):
        self.now = now

    def __call__(self):
        return self.now


@pytest.fixture
def clock(monkeypatch):
    c = _Clock()
    monkeypatch.setattr(time, "time", c)
    return c


@pytest.fixture
def london(monkeypatch):
    """Local time in Europe/London for the test, put back afterwards."""
    monkeypatch.setenv("TZ", "Europe/London")
    time.tzset()
    yield
    monkeypatch.undo()
    time.tzset()


def _coordinator(plugin, make_device, prefix=HOUSE, dev_id=7301, **extra_states):
    states = {"lastEvent": "", "lastEventDevice": "", "lastEventTime": "",
              "lastUpdate": "", "status": "online",
              "lastAnnounceDevice": "", "lastAnnounceTime": "", "recentAnnounces": ""}
    states.update(extra_states)
    coord = make_device(dev_id, f"Bridge {prefix}", "z2mCoordinator",
                        pluginProps={"mqtt_prefix": prefix}, states=states)
    plugin.coordinator_map[prefix] = coord.id
    return coord


def _lamp(plugin, make_device, dev_id=7401, name="Hall Lamp", on=False,
          type_id="z2mLight", prefix=HOUSE, **states):
    base = {"onOffState": on, "availability": "online"}
    base.update(states)
    dev = make_device(dev_id, name, type_id,
                      pluginProps={"friendly_name": name, "mqtt_prefix": prefix,
                                   "ieee_address": f"0x00124b00dead{dev_id:04d}"},
                      states=base)
    plugin.friendly_name_map[(prefix, name)] = dev.id
    plugin.ieee_map[f"0x00124b00dead{dev_id:04d}"] = dev.id
    return dev


def _announce(plugin, name, prefix=HOUSE, ieee=None):
    data = {"friendly_name": name} if name else {}
    if ieee:
        data["ieee_address"] = ieee
    plugin._process_bridge_event({"type": "device_announce", "data": data}, prefix)


def _recent(coord):
    raw = coord.states["recentAnnounces"]
    data = json.loads(raw)
    assert isinstance(data, list)
    return data


# ── the write itself ─────────────────────────────────────────────────────────

def test_an_announce_writes_the_three_states_with_last_event(plugin, make_device, clock):
    coord = _coordinator(plugin, make_device)
    _lamp(plugin, make_device, on=True)
    batches = []
    real = coord.updateStatesOnServer

    def record(updates, **kw):
        batches.append({u["key"] for u in updates})
        real(updates, **kw)

    coord.updateStatesOnServer = record
    _announce(plugin, "Hall Lamp")
    together = [b for b in batches if "lastEvent" in b]
    assert len(together) == 1, "one state write"
    assert set(ANNOUNCE_STATES) <= together[0], "announce states ride with lastEvent*"
    assert coord.states["lastAnnounceDevice"] == "Hall Lamp"
    assert coord.states["lastAnnounceTime"] == coord.states["lastEventTime"]
    assert STAMP.match(coord.states["lastAnnounceTime"])
    entry = _recent(coord)[0]
    assert list(entry) == ["device", "time", "epoch", "onBefore"]
    assert entry["device"] == "Hall Lamp"
    assert entry["time"] == coord.states["lastAnnounceTime"]
    assert entry["epoch"] == pytest.approx(clock.now)
    assert isinstance(entry["epoch"], float)
    assert datetime.fromtimestamp(entry["epoch"]).strftime("%Y-%m-%d %H:%M:%S") \
        == entry["time"]
    assert entry["onBefore"] is True


def test_the_states_are_written_before_the_trigger_fires(plugin, make_device, clock,
                                                         monkeypatch):
    coord = _coordinator(plugin, make_device)
    _lamp(plugin, make_device)
    seen = []
    monkeypatch.setattr(indigo.trigger, "execute",
                        lambda trig: seen.append(dict(coord.states)))
    plugin.triggerStartProcessing(FakeTrigger(1, "deviceAnnounced"))
    _announce(plugin, "Hall Lamp")
    assert len(seen) == 1
    assert seen[0]["lastAnnounceDevice"] == "Hall Lamp"
    assert json.loads(seen[0]["recentAnnounces"])[0]["device"] == "Hall Lamp"


@pytest.mark.parametrize("event, data", [
    ("device_joined", {"friendly_name": "New Bulb"}),
    ("device_leave", {"friendly_name": "Old Bulb"}),
    ("device_interview", {"friendly_name": "Awkward Bulb", "status": "failed"}),
])
def test_other_bridge_events_leave_the_announce_states_alone(plugin, make_device, clock,
                                                             event, data):
    coord = _coordinator(plugin, make_device)
    _lamp(plugin, make_device)
    _announce(plugin, "Hall Lamp")
    before = {k: coord.states[k] for k in ANNOUNCE_STATES}
    clock.now += 5
    plugin._process_bridge_event({"type": event, "data": data}, HOUSE)
    assert coord.states["lastEventDevice"] != "Hall Lamp"
    assert {k: coord.states[k] for k in ANNOUNCE_STATES} == before


def test_plugin_events_leave_the_announce_states_alone(plugin, make_device, clock):
    """offlineCountChanged, deviceRejoined and the rest go through _fire_event
    too, and were what overwrote an announce (finding 97)."""
    coord = _coordinator(plugin, make_device)
    _lamp(plugin, make_device)
    _announce(plugin, "Hall Lamp")
    before = {k: coord.states[k] for k in ANNOUNCE_STATES}
    for event_id in ("offlineCountChanged", "deviceRejoined", "bridgeOnline"):
        clock.now += 1
        plugin._fire_event(event_id, HOUSE, "Landing Sensor")
    assert coord.states["lastEvent"] == "bridgeOnline"
    assert {k: coord.states[k] for k in ANNOUNCE_STATES} == before


def test_each_bridge_keeps_its_own_list(plugin, make_device, clock):
    house  = _coordinator(plugin, make_device, HOUSE, 7301)
    garage = _coordinator(plugin, make_device, GARAGE, 7302)
    _announce(plugin, "Hall Lamp", HOUSE)
    clock.now += 1
    _announce(plugin, "Garage Light", GARAGE)
    assert [e["device"] for e in _recent(house)] == ["Hall Lamp"]
    assert [e["device"] for e in _recent(garage)] == ["Garage Light"]


def test_an_announce_with_only_an_address_is_named_by_it(plugin, make_device, clock):
    coord = _coordinator(plugin, make_device)
    _announce(plugin, None, ieee="0x00124b00deadbe99")
    assert coord.states["lastAnnounceDevice"] == "0x00124b00deadbe99"
    assert coord.states["lastEventDevice"] == "0x00124b00deadbe99"
    assert _recent(coord)[0]["onBefore"] is None


# ── the list ─────────────────────────────────────────────────────────────────

def test_newest_first_and_at_most_ten(plugin, make_device, clock):
    coord = _coordinator(plugin, make_device)
    for n in range(12):
        clock.now += 2
        _announce(plugin, f"Bulb {n}")
    names = [e["device"] for e in _recent(coord)]
    assert names == [f"Bulb {n}" for n in range(11, 1, -1)]


def test_entries_older_than_fifteen_minutes_go_when_one_is_added(plugin, make_device,
                                                                  clock):
    coord = _coordinator(plugin, make_device)
    _announce(plugin, "Old Bulb")
    clock.now += 14 * 60
    _announce(plugin, "Middle Bulb")
    assert [e["device"] for e in _recent(coord)] == ["Middle Bulb", "Old Bulb"]
    clock.now += 2 * 60                             # Old Bulb is now 16 minutes old
    _announce(plugin, "New Bulb")
    assert [e["device"] for e in _recent(coord)] == ["New Bulb", "Middle Bulb"]


def test_the_same_device_announcing_twice_is_listed_twice(plugin, make_device, clock):
    """Each announce is its own power-up: the watch claims each one separately."""
    coord = _coordinator(plugin, make_device)
    _lamp(plugin, make_device)
    _announce(plugin, "Hall Lamp")
    clock.now += 4
    _announce(plugin, "Hall Lamp")
    entries = _recent(coord)
    assert [e["device"] for e in entries] == ["Hall Lamp", "Hall Lamp"]
    assert entries[0]["epoch"] > entries[1]["epoch"]


def test_across_midnight(plugin, make_device, clock, london):
    coord = _coordinator(plugin, make_device)
    clock.now = datetime(2026, 12, 7, 23, 40).timestamp()
    _announce(plugin, "Early Bulb")
    clock.now = datetime(2026, 12, 7, 23, 55).timestamp()
    _announce(plugin, "Late Bulb")
    clock.now = datetime(2026, 12, 8, 0, 5).timestamp()
    _announce(plugin, "Midnight Bulb")
    entries = _recent(coord)
    assert [e["device"] for e in entries] == ["Midnight Bulb", "Late Bulb"]
    assert entries[0]["time"] == "2026-12-08 00:05:00"
    assert entries[1]["time"] == "2026-12-07 23:55:00"
    assert coord.states["lastAnnounceTime"] == "2026-12-08 00:05:00"


def test_across_the_october_clock_change(plugin, make_device, clock, london):
    """25-10-2026: 01:59:59 BST is followed by 01:00:00 GMT. The local stamps go
    backwards, so age is judged on epoch seconds, never on the stamp."""
    coord = _coordinator(plugin, make_device)
    clock.now = 1_792_889_400.0                     # 00:50:00 UTC = 01:50:00 BST
    _announce(plugin, "Before Bulb")
    clock.now += 20 * 60                            # 01:10:00 UTC = 01:10:00 GMT
    _announce(plugin, "After Bulb")
    entries = _recent(coord)
    assert [e["device"] for e in entries] == ["After Bulb"], \
        "20 minutes apart, though the stamps read 40 minutes backwards: the first is gone"
    assert entries[0]["time"] == "2026-10-25 01:10:00"
    clock.now += 5 * 60                             # 01:15:00 GMT
    _announce(plugin, "Later Bulb")
    assert [e["device"] for e in _recent(coord)] == ["Later Bulb", "After Bulb"]


def test_across_the_october_clock_change_the_repeated_hour_is_kept(plugin, make_device,
                                                                   clock, london):
    coord = _coordinator(plugin, make_device)
    clock.now = 1_792_889_700.0                     # 00:55:00 UTC = 01:55:00 BST
    _announce(plugin, "Before Bulb")
    clock.now += 10 * 60                            # 01:05:00 UTC = 01:05:00 GMT
    _announce(plugin, "After Bulb")
    entries = _recent(coord)
    assert [e["device"] for e in entries] == ["After Bulb", "Before Bulb"], \
        "ten minutes apart, though the stamps read fifty minutes backwards"
    assert entries[1]["time"] == "2026-10-25 01:55:00"
    assert entries[0]["time"] == "2026-10-25 01:05:00"


def test_a_restart_keeps_the_list(plugin_mod, make_device, clock):
    stored = json.dumps([
        {"device": "Hall Lamp", "time": "x", "epoch": clock.now - 60, "onBefore": False},
        {"device": "Stale Bulb", "time": "y", "epoch": clock.now - 3600, "onBefore": None},
    ])
    fresh = plugin_mod.Plugin(pluginId="com.clives.indigoplugin.z2mbridge",
                              pluginDisplayName="Zigbee2MQTT Bridge",
                              pluginVersion="test",
                              pluginPrefs={"mqtt_topic_prefix": HOUSE})
    coord = _coordinator(fresh, make_device, recentAnnounces=stored)
    _announce(fresh, "Porch Light")
    assert [e["device"] for e in _recent(coord)] == ["Porch Light", "Hall Lamp"]


@pytest.mark.parametrize("stored", [
    "not json", "{}", "[1, 2]", '[{"device": "No Epoch"}]',
    '[{"device": "Word Epoch", "epoch": "soon"}]', '[{"epoch": 1800000000.0}]',
])
def test_a_stored_list_that_will_not_read_is_started_afresh(plugin, make_device, clock,
                                                            stored):
    coord = _coordinator(plugin, make_device, recentAnnounces=stored)
    _announce(plugin, "Porch Light")
    assert [e["device"] for e in _recent(coord)] == ["Porch Light"]


# ── onBefore ─────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("type_id", ["z2mLight", "z2mRelay"])
@pytest.mark.parametrize("on", [True, False])
def test_on_before_is_the_state_the_plugin_held(plugin, make_device, clock, type_id, on):
    coord = _coordinator(plugin, make_device)
    _lamp(plugin, make_device, on=on, type_id=type_id)
    _announce(plugin, "Hall Lamp")
    assert _recent(coord)[0]["onBefore"] is on


def test_on_before_is_read_before_the_power_up_report(plugin, make_device, clock):
    """The bulb lights itself and reports ON about 2 s after its announce."""
    coord = _coordinator(plugin, make_device)
    lamp = _lamp(plugin, make_device, on=False)
    _announce(plugin, "Hall Lamp")
    clock.now += 2
    plugin._process_device_state("Hall Lamp", {"state": "ON", "brightness": 254},
                                 prefix=HOUSE)
    assert lamp.states["onOffState"] is True
    assert _recent(coord)[0]["onBefore"] is False


def test_on_before_is_null_without_an_indigo_device(plugin, make_device, clock):
    coord = _coordinator(plugin, make_device)
    _announce(plugin, "Not In Indigo")
    assert _recent(coord)[0]["onBefore"] is None


@pytest.mark.parametrize("type_id", ["z2mContactSensor", "z2mOccupancySensor",
                                     "z2mRepeater", "z2mButton", "z2mCover", "z2mLock"])
def test_on_before_is_null_for_a_device_that_is_not_switched(plugin, make_device, clock,
                                                             type_id):
    coord = _coordinator(plugin, make_device)
    _lamp(plugin, make_device, name="Landing Thing", on=True, type_id=type_id)
    _announce(plugin, "Landing Thing")
    assert _recent(coord)[0]["onBefore"] is None


@pytest.mark.parametrize("error", [z2m_link_health.OFFLINE_ERROR,
                                   z2m_link_health.LINK_ERROR, "some other fault"])
def test_on_before_is_null_for_a_device_in_error(plugin, make_device, clock, error):
    coord = _coordinator(plugin, make_device)
    lamp = _lamp(plugin, make_device, on=True)
    lamp.errorState = error
    _announce(plugin, "Hall Lamp")
    assert _recent(coord)[0]["onBefore"] is None


def test_on_before_is_null_when_availability_reads_offline(plugin, make_device, clock):
    coord = _coordinator(plugin, make_device)
    _lamp(plugin, make_device, on=True, availability="offline")
    _announce(plugin, "Hall Lamp")
    assert _recent(coord)[0]["onBefore"] is None


def test_on_before_is_null_just_after_the_device_came_back(plugin, make_device, clock):
    """zigbee-herdsman reports the device seen (availability online) before its
    announce, so a lamp back from an outage has its error lifted a moment before
    the announce: its on/off is from before the outage, not current."""
    coord = _coordinator(plugin, make_device)
    lamp = _lamp(plugin, make_device, on=True)
    plugin._process_availability("Hall Lamp", {"state": "offline"}, prefix=HOUSE)
    assert lamp.errorState == z2m_link_health.OFFLINE_ERROR
    clock.now += 3600
    plugin._process_availability("Hall Lamp", {"state": "online"}, prefix=HOUSE)
    assert lamp.errorState == ""
    clock.now += 1
    _announce(plugin, "Hall Lamp")
    assert _recent(coord)[0]["onBefore"] is None


def test_on_before_counts_again_once_the_device_has_been_back_a_while(
        plugin, make_device, clock):
    coord = _coordinator(plugin, make_device)
    lamp = _lamp(plugin, make_device, on=True)
    plugin._process_availability("Hall Lamp", {"state": "offline"}, prefix=HOUSE)
    plugin._process_availability("Hall Lamp", {"state": "online"}, prefix=HOUSE)
    assert lamp.errorState == ""
    clock.now += 600
    _announce(plugin, "Hall Lamp")
    assert _recent(coord)[0]["onBefore"] is True


def test_on_before_is_null_just_after_bridge_down_was_lifted(plugin, make_device, clock):
    coord = _coordinator(plugin, make_device)
    lamp = _lamp(plugin, make_device, on=True)
    lamp.errorState = z2m_link_health.LINK_ERROR
    plugin._availability_cache[(HOUSE, "Hall Lamp")] = "online"
    assert plugin._lift_link_mark(lamp.id, HOUSE) is True
    assert lamp.errorState == ""
    clock.now += 2
    _announce(plugin, "Hall Lamp")
    assert _recent(coord)[0]["onBefore"] is None


def test_on_before_finds_the_device_by_address_after_a_rename(plugin, make_device, clock):
    coord = _coordinator(plugin, make_device)
    lamp = _lamp(plugin, make_device, on=True)
    plugin.friendly_name_map.pop((HOUSE, "Hall Lamp"))
    _announce(plugin, "Hall Lamp Renamed", ieee=lamp.pluginProps["ieee_address"])
    entry = _recent(coord)[0]
    assert entry["device"] == "Hall Lamp Renamed"
    assert entry["onBefore"] is True


def test_on_before_ignores_a_device_on_the_other_bridge(plugin, make_device, clock):
    coord = _coordinator(plugin, make_device, GARAGE, 7302)
    lamp = _lamp(plugin, make_device, on=True)            # on the house bridge
    _announce(plugin, "Somewhere", prefix=GARAGE, ieee=lamp.pluginProps["ieee_address"])
    assert _recent(coord)[0]["onBefore"] is None


# ── existing coordinators and the declaration ───────────────────────────────

def test_an_existing_coordinator_registers_the_new_states(plugin, make_device,
                                                          monkeypatch):
    monkeypatch.setattr(plugin, "_publish_offline_count", lambda *a, **k: None)
    coord = make_device(7310, "Bridge zigbee2mqtt", "z2mCoordinator",
                        pluginProps={"mqtt_prefix": HOUSE},
                        states={"lastEvent": "", "lastEventDevice": "", "lastEventTime": "",
                                "healthOsMemoryPercent": 0.0, "healthLastUpdate": "",
                                "offlineDevices": 0, "missingRouters": 0, "lastBackup": "",
                                "mqttConnected": False, "availabilityTracking": "",
                                "batteryOfflineAfter": "", "status": ""})
    calls = []
    coord.stateListOrDisplayStateIdChanged = lambda: calls.append(1)
    plugin.deviceStartComm(coord)
    assert calls == [1]


def test_the_states_are_declared_for_the_coordinator():
    import xml.etree.ElementTree as ET
    server = Path(__file__).resolve().parent.parent / "Zigbee2MQTTBridge.indigoPlugin" \
        / "Contents" / "Server Plugin" / "Devices.xml"
    node = ET.parse(server).getroot().find("Device[@id='z2mCoordinator']")
    declared = {s.get("id"): s.findtext("ValueType") for s in node.iter("State")}
    for key in ANNOUNCE_STATES:
        assert declared.get(key) == "String", key


# ── a repeat announce in one power-up keeps the first one's onBefore ────────

def test_a_repeat_announce_after_the_on_report_keeps_the_first_answer(
        plugin, make_device, clock):
    """A lamp that was off loses power, announces, lights itself and reports
    ON, then announces again. Read at the repeat, its on/off would say it had
    been on, and the newest entry is the one a script takes."""
    coord = _coordinator(plugin, make_device)
    lamp = _lamp(plugin, make_device, on=False)
    _announce(plugin, "Hall Lamp")
    clock.now += 2
    plugin._process_device_state("Hall Lamp", {"state": "ON", "brightness": 254},
                                 prefix=HOUSE)
    assert lamp.states["onOffState"] is True
    clock.now += 5
    _announce(plugin, "Hall Lamp")
    recent = _recent(coord)
    assert [e["device"] for e in recent] == ["Hall Lamp", "Hall Lamp"]
    assert [e["onBefore"] for e in recent] == [False, False]
    assert set(recent[0]) == {"device", "time", "epoch", "onBefore"}
    assert recent[0]["epoch"] - recent[1]["epoch"] == 7


def test_the_first_announce_of_a_burst_decides_for_every_repeat_inside_its_minute(
        plugin, make_device, clock):
    """Three announces inside the minute that begins with the first: the
    second and the third both take the first one's answer."""
    coord = _coordinator(plugin, make_device)
    _lamp(plugin, make_device, on=False)
    _announce(plugin, "Hall Lamp")
    plugin._process_device_state("Hall Lamp", {"state": "ON"}, prefix=HOUSE)
    clock.now += 25
    _announce(plugin, "Hall Lamp")
    clock.now += 25
    _announce(plugin, "Hall Lamp")
    assert [e["onBefore"] for e in _recent(coord)] == [False, False, False]


def test_the_minute_is_counted_from_the_first_announce_not_the_latest(
        plugin, make_device, clock):
    """P3 audit N2. Each announce is within a minute of the one before, but
    the third is 90 s after the first. The lamp was switched on by hand in
    between, so the third must say it was on, not carry the first one's
    'off' along a chain. The fourth is in the third's minute and takes its
    answer."""
    coord = _coordinator(plugin, make_device)
    _lamp(plugin, make_device, on=False)
    _announce(plugin, "Hall Lamp")
    clock.now += 45
    _announce(plugin, "Hall Lamp")
    plugin._process_device_state("Hall Lamp", {"state": "ON"}, prefix=HOUSE)
    clock.now += 45
    _announce(plugin, "Hall Lamp")
    plugin._process_device_state("Hall Lamp", {"state": "OFF"}, prefix=HOUSE)
    clock.now += 45
    _announce(plugin, "Hall Lamp")
    recent = _recent(coord)
    assert [e["onBefore"] for e in recent] == [True, True, False, False]
    assert all(set(e) == {"device", "time", "epoch", "onBefore"} for e in recent)


def test_a_chain_whose_first_announce_is_long_past_reads_the_state_as_it_is(
        plugin, make_device, clock):
    coord = _coordinator(plugin, make_device)
    _lamp(plugin, make_device, on=False)
    _announce(plugin, "Hall Lamp")
    for _ in range(2):
        clock.now += 50
        _announce(plugin, "Hall Lamp")      # 50 s: carried. 100 s: a new burst
    plugin._process_device_state("Hall Lamp", {"state": "ON"}, prefix=HOUSE)
    clock.now += 70                         # 170 s: past the 100 s burst too
    _announce(plugin, "Hall Lamp")
    assert [e["onBefore"] for e in _recent(coord)] == [True, False, False, False]


def test_a_null_is_carried_forward_too(plugin, make_device, clock):
    coord = _coordinator(plugin, make_device)
    lamp = _lamp(plugin, make_device, on=True, availability="offline")
    _announce(plugin, "Hall Lamp")
    lamp.states["availability"] = "online"
    clock.now += 40                       # past the 30 s after an outage lifts
    _announce(plugin, "Hall Lamp")
    assert [e["onBefore"] for e in _recent(coord)] == [None, None]


def test_an_announce_more_than_a_minute_later_reads_the_state_as_it_is(
        plugin, make_device, clock):
    coord = _coordinator(plugin, make_device)
    _lamp(plugin, make_device, on=False)
    _announce(plugin, "Hall Lamp")
    plugin._process_device_state("Hall Lamp", {"state": "ON"}, prefix=HOUSE)
    clock.now += 61
    _announce(plugin, "Hall Lamp")
    assert [e["onBefore"] for e in _recent(coord)] == [True, False]


def test_exactly_a_minute_later_still_counts_as_the_same_power_up(plugin, make_device,
                                                                  clock):
    coord = _coordinator(plugin, make_device)
    _lamp(plugin, make_device, on=False)
    _announce(plugin, "Hall Lamp")
    plugin._process_device_state("Hall Lamp", {"state": "ON"}, prefix=HOUSE)
    clock.now += 60
    _announce(plugin, "Hall Lamp")
    assert _recent(coord)[0]["onBefore"] is False


def test_another_devices_announce_carries_nothing_forward(plugin, make_device, clock):
    coord = _coordinator(plugin, make_device)
    _lamp(plugin, make_device, 7401, "Hall Lamp", on=False)
    _lamp(plugin, make_device, 7402, "Porch Lamp", on=True)
    _announce(plugin, "Hall Lamp")
    clock.now += 3
    _announce(plugin, "Porch Lamp")
    assert [(e["device"], e["onBefore"]) for e in _recent(coord)] == [
        ("Porch Lamp", True), ("Hall Lamp", False)]


def test_the_same_name_on_the_other_bridge_carries_nothing_forward(plugin, make_device,
                                                                   clock):
    house  = _coordinator(plugin, make_device, HOUSE, 7301)
    garage = _coordinator(plugin, make_device, GARAGE, 7302)
    _lamp(plugin, make_device, 7401, "Lamp", on=False, prefix=HOUSE)
    _lamp(plugin, make_device, 7402, "Lamp", on=True, prefix=GARAGE)
    _announce(plugin, "Lamp", prefix=HOUSE)
    clock.now += 3
    _announce(plugin, "Lamp", prefix=GARAGE)
    assert _recent(house)[0]["onBefore"] is False
    assert _recent(garage)[0]["onBefore"] is True


def test_a_burst_pushed_out_of_the_list_still_decides_its_repeats(
        plugin, make_device, clock):
    """P4 audit, N4: more than ten announces inside the minute push the first
    of a burst out of the ten-entry list. The repeat must still take that
    first answer, not read the lamp's own power-up report as 'was on'."""
    coord = _coordinator(plugin, make_device)
    _lamp(plugin, make_device, on=False)
    _announce(plugin, "Hall Lamp")
    plugin._process_device_state("Hall Lamp", {"state": "ON"}, prefix=HOUSE)
    for n in range(10):
        clock.now += 4
        _announce(plugin, f"Sensor {n}")
    assert "Hall Lamp" not in [e["device"] for e in _recent(coord)]
    clock.now += 5                        # 45 s after the first
    _announce(plugin, "Hall Lamp")
    recent = _recent(coord)
    assert recent[0]["device"] == "Hall Lamp"
    assert recent[0]["onBefore"] is False
    assert set(recent[0]) == {"device", "time", "epoch", "onBefore"}
    assert len(recent) == 10
    clock.now += 30                       # 75 s after the first: a new burst
    _announce(plugin, "Hall Lamp")
    assert _recent(coord)[0]["onBefore"] is True


def test_a_repeat_after_a_restart_keeps_the_stored_answer(plugin, make_device, clock):
    """The list is read back from the coordinator, so the rule holds across a
    plugin restart inside the minute."""
    stored = json.dumps([{"device": "Hall Lamp", "time": "2027-01-15 08:00:00",
                          "epoch": clock.now - 20, "onBefore": False}])
    coord = _coordinator(plugin, make_device, recentAnnounces=stored)
    _lamp(plugin, make_device, on=True)
    _announce(plugin, "Hall Lamp")
    assert [e["onBefore"] for e in _recent(coord)] == [False, False]


# ── what the P2 audit's surviving mutants got past ──────────────────────────

def test_a_stored_epoch_too_large_for_a_float_drops_only_that_entry(
        plugin, make_device, clock, logs):
    stored = ('[{"device": "Huge", "epoch": 1' + "0" * 400 + '},'
              ' {"device": "Kept", "epoch": %r, "onBefore": true}]' % (clock.now - 30))
    coord = _coordinator(plugin, make_device, recentAnnounces=stored)
    _announce(plugin, "Porch Light")
    assert [e["device"] for e in _recent(coord)] == ["Porch Light", "Kept"]
    assert HOUSE in plugin._recent_announces, "seeded, so later announces work"
    assert logs.at("ERROR") == []
    _announce(plugin, "Path Light")
    assert [e["device"] for e in _recent(coord)][:2] == ["Path Light", "Porch Light"]


def test_if_the_announce_states_cannot_be_made_the_trigger_still_fires(
        plugin, make_device, clock, monkeypatch):
    coord = _coordinator(plugin, make_device, lastAnnounceDevice="Earlier",
                         recentAnnounces="[]")
    _lamp(plugin, make_device)
    trigger = FakeTrigger(1, "deviceAnnounced")
    plugin.triggerStartProcessing(trigger)
    indigo.trigger.reset()
    handled = []
    monkeypatch.setattr(plugin, "exception_handler",
                        lambda *a, **k: handled.append(k.get("context")))

    def broken(*a, **k):
        raise RuntimeError("no states today")

    monkeypatch.setattr(plugin, "_announce_states", broken)
    _announce(plugin, "Hall Lamp")
    assert indigo.trigger.executed == [trigger]
    assert coord.states["lastEvent"] == "deviceAnnounced"
    assert coord.states["lastEventDevice"] == "Hall Lamp"
    assert STAMP.match(coord.states["lastEventTime"])
    assert coord.states["lastAnnounceDevice"] == "Earlier", "left as they were"
    assert coord.states["recentAnnounces"] == "[]"
    assert len(handled) == 1 and "Hall Lamp" in handled[0]


def test_reading_the_on_off_failing_does_not_stop_the_trigger_either(
        plugin, make_device, clock, monkeypatch):
    coord = _coordinator(plugin, make_device)
    trigger = FakeTrigger(1, "deviceAnnounced")
    plugin.triggerStartProcessing(trigger)
    indigo.trigger.reset()
    monkeypatch.setattr(plugin, "exception_handler", lambda *a, **k: None)

    def broken(*a, **k):
        raise KeyError("gone")

    monkeypatch.setattr(plugin, "_on_before_announce", broken)
    _announce(plugin, "Hall Lamp")
    assert indigo.trigger.executed == [trigger]
    assert coord.states["lastEventDevice"] == "Hall Lamp"


@pytest.mark.parametrize("held", [1, 0, "on", "off", "true", "", None, 254, [True]])
def test_an_on_off_that_is_not_true_or_false_gives_null(plugin, make_device, clock,
                                                        held):
    coord = _coordinator(plugin, make_device)
    _lamp(plugin, make_device, on=held)
    _announce(plugin, "Hall Lamp")
    assert _recent(coord)[0]["onBefore"] is None


@pytest.mark.parametrize("data", ["Hall Lamp", ["Hall Lamp"], 7, None, True])
def test_event_data_that_is_not_an_object_is_an_event_for_an_unknown_device(
        plugin, make_device, clock, logs, data):
    coord = _coordinator(plugin, make_device)
    trigger = FakeTrigger(1, "deviceAnnounced")
    plugin.triggerStartProcessing(trigger)
    indigo.trigger.reset()
    plugin._process_bridge_event({"type": "device_announce", "data": data}, HOUSE)
    assert indigo.trigger.executed == [trigger]
    assert coord.states["lastEventDevice"] == "unknown"
    assert _recent(coord)[0] == {"device": "unknown", "onBefore": None,
                                 "time": coord.states["lastAnnounceTime"],
                                 "epoch": clock.now}
    assert logs.at("ERROR") == []
