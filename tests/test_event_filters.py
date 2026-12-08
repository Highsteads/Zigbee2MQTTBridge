#! /usr/bin/env python
# -*- coding: utf-8 -*-
# Filename:    test_event_filters.py
# Description: A trigger on a device event can watch one zigbee2mqtt and one
#              device, a bridge event one zigbee2mqtt, and a trigger with no
#              choice stored fires exactly as before.
# Author:      CliveS & Claude Opus 5.5
# Date:        08-12-2026
# Version:     1.0
"""Finding 143 of the 07-12-2026 deep review. The device is stored by its IEEE
address and zigbee2mqtt name, so a device not yet in Indigo can be watched.
Addresses here are made up."""

import xml.etree.ElementTree as ET

import indigo
import pytest
from conftest import SERVER_DIR
from indigo_stub import FakeTrigger

HOUSE  = "zigbee2mqtt"
SECOND = "zigbee2mqtt_second"
LAMP   = "0x00124b00deadbe01"
OTHER  = "0x00124b00deadbe02"
NEWBIE = "0x00124b00deadbe03"


def _cache(plugin):
    plugin.pluginPrefs["mqtt_garage_topic_prefix"] = SECOND
    plugin.bridge_devices = {
        LAMP:  {"ieee_address": LAMP, "friendly_name": "Hall Lamp",
                "_mqtt_prefix": HOUSE, "type": "Router"},
        OTHER: {"ieee_address": OTHER, "friendly_name": "Porch Light",
                "_mqtt_prefix": SECOND, "type": "Router"},
    }


def _trigger(plugin, event_id, props=None, trigger_id=1):
    trigger = FakeTrigger(trigger_id, event_id)
    trigger.pluginProps = dict(props or {})
    plugin.triggerStartProcessing(trigger)
    indigo.trigger.reset()
    return trigger


def _saved(plugin, event_id, values):
    ok, saved, errors = plugin.validateEventConfigUi(indigo.Dict(values), event_id, 0)
    return ok, dict(saved.items()) if hasattr(saved, "items") else saved, errors


def _event(plugin, etype, ieee, name, prefix=HOUSE):
    plugin._process_message(f"{prefix}/bridge/event",
                            {"type": etype,
                             "data": {"ieee_address": ieee, "friendly_name": name}})


@pytest.fixture(autouse=True)
def _reset_triggers():
    indigo.trigger.reset()
    yield
    indigo.trigger.reset()


def test_a_trigger_saved_before_the_choices_fires_for_every_device(plugin):
    _cache(plugin)
    old = _trigger(plugin, "deviceAnnounced")
    _event(plugin, "device_announce", LAMP, "Hall Lamp")
    _event(plugin, "device_announce", OTHER, "Porch Light", prefix=SECOND)
    assert indigo.trigger.executed == [old, old]


def test_one_device_chosen_from_the_list_fires_only_for_it(plugin):
    _cache(plugin)
    ok, saved, _ = _saved(plugin, "deviceAnnounced",
                          {"bridge": "all", "device": f"ieee:{LAMP}"})
    assert ok and saved["deviceIeee"] == LAMP and saved["deviceName"] == "Hall Lamp"
    trigger = _trigger(plugin, "deviceAnnounced", saved)
    _event(plugin, "device_announce", OTHER, "Porch Light", prefix=SECOND)
    assert indigo.trigger.executed == []
    _event(plugin, "device_announce", LAMP, "Hall Lamp")
    assert indigo.trigger.executed == [trigger]


def test_the_address_wins_so_a_renamed_device_still_matches(plugin):
    _cache(plugin)
    trigger = _trigger(plugin, "deviceJoined",
                       {"deviceIeee": LAMP, "deviceName": "Hall Lamp"})
    _event(plugin, "device_joined", LAMP, "Hall Lamp Renamed")
    assert indigo.trigger.executed == [trigger]
    indigo.trigger.reset()
    # Another radio given the old name is not the device chosen.
    _event(plugin, "device_joined", NEWBIE, "Hall Lamp")
    assert indigo.trigger.executed == []


def test_a_device_not_in_indigo_can_be_typed_by_address(plugin):
    _cache(plugin)
    ok, saved, _ = _saved(plugin, "deviceJoined",
                          {"bridge": HOUSE, "device": "typed",
                           "deviceText": NEWBIE.upper().replace("0X", "0x")})
    assert ok and saved["deviceIeee"] == NEWBIE and saved["deviceName"] == ""
    trigger = _trigger(plugin, "deviceJoined", saved)
    _event(plugin, "device_joined", NEWBIE, NEWBIE)
    assert indigo.trigger.executed == [trigger]


def test_a_device_can_be_typed_by_name(plugin):
    _cache(plugin)
    ok, saved, _ = _saved(plugin, "deviceInterviewFailed",
                          {"bridge": "all", "device": "typed", "deviceText": "Shed Sensor"})
    assert ok and saved["deviceName"] == "Shed Sensor" and saved["deviceIeee"] == ""
    trigger = _trigger(plugin, "deviceInterviewFailed", saved)
    plugin._process_message(f"{HOUSE}/bridge/event", {
        "type": "device_interview",
        "data": {"friendly_name": "Shed Sensor", "ieee_address": NEWBIE,
                 "status": "failed"}})
    assert indigo.trigger.executed == [trigger]


def test_the_bridge_choice_still_applies_to_device_events(plugin):
    _cache(plugin)
    trigger = _trigger(plugin, "deviceLeft", {"bridge": SECOND})
    _event(plugin, "device_leave", LAMP, "Hall Lamp")
    assert indigo.trigger.executed == []
    _event(plugin, "device_leave", OTHER, "Porch Light", prefix=SECOND)
    assert indigo.trigger.executed == [trigger]


def test_a_bridge_event_watches_one_bridge(plugin):
    _cache(plugin)
    house = _trigger(plugin, "bridgeOffline", {"bridge": HOUSE}, trigger_id=1)
    either = _trigger(plugin, "bridgeOffline", {}, trigger_id=2)
    plugin._fire_event("bridgeOffline", SECOND, SECOND)
    assert indigo.trigger.executed == [either]
    indigo.trigger.executed.clear()
    plugin._fire_event("bridgeOffline", HOUSE, HOUSE)
    assert sorted(t.id for t in indigo.trigger.executed) == sorted([house.id, either.id])


def test_device_choices_do_not_touch_a_bridge_event(plugin):
    _cache(plugin)
    trigger = _trigger(plugin, "bridgeOnline", {"deviceIeee": LAMP})
    plugin._fire_event("bridgeOnline", HOUSE, HOUSE)
    assert indigo.trigger.executed == [trigger]


def test_the_health_events_carry_the_device(plugin, make_device):
    _cache(plugin)
    dev = make_device(7301, "Hall Lamp", "z2mLight",
                      pluginProps={"friendly_name": "Hall Lamp", "ieee_address": LAMP,
                                   "mqtt_prefix": HOUSE})
    plugin.ieee_map[LAMP] = dev.id
    chosen = _trigger(plugin, "deviceRejoined", {"deviceIeee": LAMP}, trigger_id=1)
    other = _trigger(plugin, "deviceRejoined", {"deviceIeee": OTHER}, trigger_id=2)
    previous = {}
    plugin._process_one_device_health(LAMP, {"leave_count": 1}, HOUSE, previous, True)
    plugin._process_one_device_health(LAMP, {"leave_count": 2}, HOUSE, previous, False)
    assert indigo.trigger.executed == [chosen]
    assert other not in indigo.trigger.executed


def test_a_firmware_event_carries_the_device(plugin, make_device):
    _cache(plugin)
    dev = make_device(7302, "Hall Lamp", "z2mLight",
                      pluginProps={"friendly_name": "Hall Lamp", "ieee_address": LAMP,
                                   "mqtt_prefix": HOUSE})
    chosen = _trigger(plugin, "otaUpdateFailed", {"deviceIeee": LAMP}, trigger_id=1)
    other = _trigger(plugin, "otaUpdateFailed", {"deviceIeee": OTHER}, trigger_id=2)
    plugin._announce_update_failed(HOUSE, dev.name, dev_id=dev.id)
    assert indigo.trigger.executed == [chosen]
    assert other not in indigo.trigger.executed


@pytest.mark.parametrize("values, field", [
    ({"bridge": "nowhere", "device": "any"}, "bridge"),
    ({"bridge": "all", "device": "typed", "deviceText": "  "}, "deviceText"),
    ({"bridge": "all", "device": "rubbish"}, "device"),
    ({"bridge": HOUSE, "device": f"ieee:{OTHER}"}, "device"),
])
def test_odd_choices_are_refused_without_an_exception(plugin, values, field):
    _cache(plugin)
    ok, _saved_values, errors = _saved(plugin, "deviceAnnounced", values)
    assert not ok and field in errors


def test_any_device_stores_no_device(plugin):
    _cache(plugin)
    ok, saved, _ = _saved(plugin, "otaUpdateAvailable", {"bridge": "all", "device": "any"})
    assert ok and saved["deviceIeee"] == "" and saved["deviceName"] == ""


def test_the_device_list_offers_any_the_cache_and_typed(plugin, make_device):
    _cache(plugin)
    make_device(7303, "Kitchen Plug", "z2mRelay",
                pluginProps={"friendly_name": "Kitchen Plug",
                             "ieee_address": "0x00124b00deadbe04", "mqtt_prefix": HOUSE})
    rows = plugin.list_event_devices(valuesDict={"bridge": HOUSE})
    values = [v for v, _ in rows]
    assert values[0] == "any" and values[-1] == "typed"
    assert f"ieee:{LAMP}" in values and "ieee:0x00124b00deadbe04" in values
    assert f"ieee:{OTHER}" not in values


def test_every_device_event_has_the_device_choice_and_bridge_events_the_bridge():
    root = ET.parse(SERVER_DIR / "Events.xml").getroot()
    fields = {e.get("id"): [f.get("id") for f in e.iter("Field")] for e in root.iter("Event")}
    for event_id in ("deviceJoined", "deviceLeft", "deviceAnnounced",
                     "deviceInterviewFailed", "deviceInterviewSuccessful",
                     "deviceRejoined", "deviceAddressChanged", "otaUpdateAvailable",
                     "otaUpdateFinished", "otaUpdateFailed"):
        assert {"bridge", "device", "deviceText"} <= set(fields[event_id]), event_id
    for event_id in ("bridgeOffline", "bridgeOnline", "bridgeRestartRequired",
                     "offlineCountChanged"):
        assert fields[event_id] == ["bridge"], event_id


def test_an_event_naming_no_device_does_not_satisfy_a_device_choice(plugin):
    """A trigger for one device must stay quiet for an event the plugin
    cannot tie to any device, and for a name it has never heard of."""
    _cache(plugin)
    chosen = _trigger(plugin, "deviceAnnounced", {"bridge": "all", "deviceIeee": LAMP,
                                                  "deviceName": "Hall Lamp"})
    assert plugin._trigger_matches(chosen, "deviceAnnounced", HOUSE) is False
    assert plugin._trigger_matches(chosen, "deviceAnnounced", HOUSE, fname="Unknown") is False
    assert plugin._trigger_matches(chosen, "deviceAnnounced", HOUSE, ieee=NEWBIE,
                                   fname="Unknown") is False
    plugin._process_message(f"{HOUSE}/bridge/event", {"type": "device_announce", "data": {}})
    _event(plugin, "device_announce", NEWBIE, "Unknown")
    assert indigo.trigger.executed == []
    _event(plugin, "device_announce", LAMP, "Hall Lamp")
    assert indigo.trigger.executed == [chosen]


def test_typed_text_wins_when_the_device_menu_was_never_chosen(plugin):
    """A blank Device menu with text typed below used to save as Any device."""
    _cache(plugin)
    ok, saved, _ = _saved(plugin, "deviceAnnounced", {"bridge": "all", "device": "",
                                                      "deviceText": "0x" + NEWBIE[2:].upper()})
    assert ok and saved["device"] == "typed" and saved["deviceIeee"] == NEWBIE
    ok, saved, _ = _saved(plugin, "deviceAnnounced", {"bridge": "all",
                                                      "deviceText": " Porch Light "})
    assert ok and saved["device"] == "typed" and saved["deviceName"] == "Porch Light"
    # Any device, chosen on purpose, still wins over text left in the box,
    # and a blank menu with a blank box is still Any device.
    ok, saved, _ = _saved(plugin, "deviceAnnounced", {"bridge": "all", "device": "any",
                                                      "deviceText": "Porch Light"})
    assert ok and saved["deviceIeee"] == "" and saved["deviceName"] == ""
    ok, saved, _ = _saved(plugin, "deviceAnnounced", {"bridge": "all", "device": "",
                                                      "deviceText": "  "})
    assert ok and saved["device"] == "any" and saved["deviceName"] == ""
