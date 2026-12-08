#! /usr/bin/env python
# -*- coding: utf-8 -*-
# Filename:    test_low_battery_summary.py
# Description: Each Z2M Coordinator counts and names its own bridge's devices
#              whose battery is below a plugin setting (20 percent unless
#              changed) or that zigbee2mqtt flags battery_low, and raises
#              "Low Battery Count Changed" when the number changes. It writes
#              no log line and sends no alert: in this house another script
#              owns battery messages.
# Author:      CliveS & Claude Opus 5.5
# Date:        07-12-2026
# Version:     1.0
"""Feature batch F1, gap 16. A device that has not sent a battery reading yet
is neither low nor fine, so it is left out."""

import pytest

import indigo  # stub
from indigo_stub import FakeTrigger

HOUSE  = "zigbee2mqtt"
SECOND = "zigbee2mqtt_2"


def _coordinator(plugin, make_device, prefix=HOUSE, dev_id=7901):
    coord = make_device(dev_id, f"Z2M Bridge ({prefix})", "z2mCoordinator",
                        pluginProps={"mqtt_prefix": prefix},
                        states={"lowBatteryCount": 0, "lowBatteryNames": "",
                                "lastEvent": "", "lastEventDevice": "",
                                "lastEventTime": "", "lastUpdate": ""})
    plugin.coordinator_map[prefix] = coord.id
    return coord


def _sensor(make_device, dev_id, name, battery=None, ui=None, low=None,
            prefix=HOUSE, power="Battery", type_id="z2mContactSensor", **kw):
    states = {}
    if battery is not None:
        states["battery"] = battery
        states["battery.ui"] = f"{battery} %" if ui is None else ui
    if low is not None:
        states["batteryLow"] = low
    props = {"friendly_name": name, "mqtt_prefix": prefix, "has_battery": True,
             "power_source": power}
    props.update(kw.pop("props", {}))
    return make_device(dev_id, name, type_id, pluginProps=props, states=states, **kw)


def _trigger(plugin, bridge=None, trigger_id=1):
    trigger = FakeTrigger(trigger_id, "lowBatteryCountChanged")
    trigger.pluginProps = {} if bridge is None else {"bridge": bridge}
    plugin.triggerStartProcessing(trigger)
    indigo.trigger.reset()
    return trigger


def test_devices_below_the_setting_are_counted_and_named(plugin, make_device):
    coord = _coordinator(plugin, make_device)
    _sensor(make_device, 8001, "Back Door", battery=12)
    _sensor(make_device, 8002, "Attic Hatch", battery=5)
    _sensor(make_device, 8003, "Kitchen Window", battery=80)
    _sensor(make_device, 8004, "Loft Leak", battery=20)        # not below 20
    plugin._low_battery_pass()
    assert coord.states["lowBatteryCount"] == 2
    assert coord.states["lowBatteryNames"] == "Attic Hatch and Back Door"


def test_three_names_read_as_a_person_writes_a_list(plugin, make_device):
    coord = _coordinator(plugin, make_device)
    for dev_id, name in ((8011, "Cellar"), (8012, "Attic"), (8013, "Byre")):
        _sensor(make_device, dev_id, name, battery=3)
    plugin._low_battery_pass()
    assert coord.states["lowBatteryNames"] == "Attic, Byre and Cellar"


def test_battery_low_from_zigbee2mqtt_counts_whatever_the_percentage(plugin, make_device):
    coord = _coordinator(plugin, make_device)
    _sensor(make_device, 8021, "Front Door", battery=90, low=True)
    _sensor(make_device, 8022, "Side Door", low="true")
    _sensor(make_device, 8023, "Bin Store", battery=90, low=False)
    plugin._low_battery_pass()
    assert coord.states["lowBatteryCount"] == 2
    assert coord.states["lowBatteryNames"] == "Front Door and Side Door"


@pytest.mark.parametrize("states", [
    {"battery": 0, "battery.ui": "Not reported yet"},
    {"battery": 0},                         # Indigo's own zero, never written
    {},
])
def test_a_device_with_no_battery_reading_yet_is_left_out(plugin, make_device, states):
    coord = _coordinator(plugin, make_device)
    make_device(8031, "New Sensor", "z2mContactSensor", states=dict(states),
                pluginProps={"friendly_name": "New Sensor", "mqtt_prefix": HOUSE,
                             "has_battery": True, "power_source": "Battery"})
    plugin._low_battery_pass()
    assert coord.states["lowBatteryCount"] == 0
    assert coord.states["lowBatteryNames"] == ""


def test_a_reported_flat_battery_is_low(plugin, make_device):
    coord = _coordinator(plugin, make_device)
    _sensor(make_device, 8035, "Flat One", battery=0, ui="0 %")
    plugin._low_battery_pass()
    assert coord.states["lowBatteryCount"] == 1


def test_a_mains_device_is_never_low(plugin, make_device):
    coord = _coordinator(plugin, make_device)
    make_device(8041, "Hall Plug", "z2mRelay", states={"battery": 0, "battery.ui": "Mains"},
                pluginProps={"friendly_name": "Hall Plug", "mqtt_prefix": HOUSE,
                             "power_source": "Mains (single phase)"})
    plugin._low_battery_pass()
    assert coord.states["lowBatteryCount"] == 0


def test_each_bridge_counts_only_its_own_devices(plugin, make_device):
    plugin.pluginPrefs["mqtt_garage_topic_prefix"] = SECOND
    house  = _coordinator(plugin, make_device, HOUSE, 7911)
    second = _coordinator(plugin, make_device, SECOND, 7912)
    _sensor(make_device, 8051, "House Door", battery=4)
    _sensor(make_device, 8052, "Barn Door", battery=6, prefix=SECOND)
    _sensor(make_device, 8053, "Barn Window", battery=7, prefix=SECOND)
    plugin._low_battery_pass()
    assert (house.states["lowBatteryCount"], house.states["lowBatteryNames"]) == (1, "House Door")
    assert (second.states["lowBatteryCount"], second.states["lowBatteryNames"]) == (
        2, "Barn Door and Barn Window")


def test_disabled_devices_groups_and_split_out_devices_are_left_out(plugin, make_device):
    coord = _coordinator(plugin, make_device)
    _sensor(make_device, 8061, "Disabled Door", battery=3, enabled=False)
    _sensor(make_device, 8062, "Lounge Lights", battery=3, type_id="z2mGroupLight",
            props={"group_id": "4"})
    _sensor(make_device, 8063, "Door Temperature", battery=3, type_id="z2mTemperatureSecondary",
            props={"parent_device_id": "8064"})
    plugin._low_battery_pass()
    assert coord.states["lowBatteryCount"] == 0


@pytest.mark.parametrize("raw, expected", [
    (None, 20), ("", 20), ("abc", 20), ("150", 20), ("-5", 20),
    ("30", 30), (30, 30), ("0", 0), ("100", 100), ("25.0", 25)])
def test_the_setting_is_read_safely(plugin, raw, expected):
    if raw is not None:
        plugin.pluginPrefs["lowBatteryPercent"] = raw
    assert plugin._low_battery_percent() == expected


def test_the_setting_changes_what_counts(plugin, make_device):
    coord = _coordinator(plugin, make_device)
    _sensor(make_device, 8071, "Back Door", battery=25)
    plugin._low_battery_pass()
    assert coord.states["lowBatteryCount"] == 0
    plugin.pluginPrefs["lowBatteryPercent"] = "30"
    plugin._low_battery_pass()
    assert coord.states["lowBatteryCount"] == 1


def test_the_event_fires_on_a_change_but_not_on_the_first_pass(plugin, make_device):
    coord = _coordinator(plugin, make_device)
    door = _sensor(make_device, 8081, "Back Door", battery=10)
    trigger = _trigger(plugin)
    plugin._low_battery_pass()                    # the start: a baseline
    assert indigo.trigger.executed == []
    assert coord.states["lowBatteryCount"] == 1
    plugin._low_battery_pass()                    # nothing new
    assert indigo.trigger.executed == []
    _sensor(make_device, 8082, "Attic Hatch", battery=9)
    plugin._low_battery_pass()
    assert indigo.trigger.executed == [trigger]
    assert coord.states["lowBatteryCount"] == 2
    assert coord.states["lastEvent"] == "lowBatteryCountChanged"
    assert coord.states["lastEventDevice"] == "Attic Hatch"
    door.states["battery"], door.states["battery.ui"] = 100, "100 %"   # new cells
    plugin._low_battery_pass()
    assert indigo.trigger.executed == [trigger, trigger]
    assert coord.states["lastEventDevice"] == "Back Door"


def test_the_event_can_watch_one_bridge(plugin, make_device):
    plugin.pluginPrefs["mqtt_garage_topic_prefix"] = SECOND
    _coordinator(plugin, make_device, HOUSE, 7921)
    _coordinator(plugin, make_device, SECOND, 7922)
    house_only = _trigger(plugin, bridge=HOUSE, trigger_id=1)
    second_only = _trigger(plugin, bridge=SECOND, trigger_id=2)
    either = _trigger(plugin, bridge="all", trigger_id=3)
    plugin._low_battery_pass()
    _sensor(make_device, 8091, "Barn Door", battery=2, prefix=SECOND)
    plugin._low_battery_pass()
    assert second_only in indigo.trigger.executed
    assert either in indigo.trigger.executed
    assert house_only not in indigo.trigger.executed


def test_the_event_s_bridge_must_be_chosen(plugin):
    ok, _values, errors = plugin.validateEventConfigUi(
        indigo.Dict({"bridge": "none"}), "lowBatteryCountChanged", 0)
    assert not ok and "bridge" in errors
    ok, _values, errors = plugin.validateEventConfigUi(
        indigo.Dict({"bridge": "all"}), "lowBatteryCountChanged", 0)
    assert ok


def test_nothing_is_logged_or_sent_at_all(plugin, make_device, logs):
    _coordinator(plugin, make_device)
    _trigger(plugin)
    plugin._low_battery_pass()
    _sensor(make_device, 8101, "Back Door", battery=1, low=True)
    plugin._low_battery_pass()
    assert logs.event == [] and logs.activity == []
    assert plugin.logger.records == []


def test_the_coordinator_is_written_only_when_the_summary_changes(plugin, make_device):
    coord = _coordinator(plugin, make_device)
    _sensor(make_device, 8111, "Back Door", battery=10)
    plugin._low_battery_pass()
    writes = len(coord.batch_writes)
    plugin._low_battery_pass()
    plugin._low_battery_pass()
    assert len(coord.batch_writes) == writes


def test_a_long_list_of_names_is_cut_with_how_many_more(plugin, make_device):
    coord = _coordinator(plugin, make_device)
    for n in range(40):
        _sensor(make_device, 8200 + n, f"Window Contact Sensor Number {n:02d}", battery=1)
    plugin._low_battery_pass()
    names = coord.states["lowBatteryNames"]
    assert coord.states["lowBatteryCount"] == 40
    assert len(names) <= 200
    assert names.startswith("Window Contact Sensor Number 00, ")
    assert names.endswith(" more")


def test_a_coordinator_started_later_is_given_the_summary(plugin, make_device):
    _sensor(make_device, 8121, "Back Door", battery=10)
    plugin._low_battery_pass()
    coord = _coordinator(plugin, make_device)
    plugin.deviceStartComm(coord)
    plugin._low_battery_pass()
    assert coord.states["lowBatteryCount"] == 1


def test_the_queue_runs_the_pass_only_when_it_is_due(plugin, monkeypatch):
    calls = []
    monkeypatch.setattr(plugin, "_low_battery_pass", lambda: calls.append(1))
    plugin._low_battery_next = 0
    plugin._drain_queue()
    plugin._drain_queue()
    assert calls == [1]


def test_the_default_setting_is_20_percent_in_the_dialog():
    import xml.etree.ElementTree as ET
    from conftest import SERVER_DIR
    root = ET.parse(SERVER_DIR / "PluginConfig.xml").getroot()
    field = next(f for f in root.iter("Field") if f.get("id") == "lowBatteryPercent")
    assert field.get("defaultValue") == "20"
