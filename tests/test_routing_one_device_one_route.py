#! /usr/bin/env python
# -*- coding: utf-8 -*-
# Filename:    test_routing_one_device_one_route.py
# Description: A Zigbee device's messages go to one Indigo device, chosen by
#              (bridge prefix, friendly name). Two things broke that:
#              - a Zigbee address listed by BOTH bridges (an old record left
#                behind after a move): each device list overwrote the other's
#                entry and the Indigo device swapped bridge on every list.
#                Now it stays with the bridge it is bound to, one warning
#                says so, and a real move is judged only once the bridge it
#                is bound to has sent its own list, whichever list is first.
#              - two Indigo devices bound to one Zigbee device (a duplicate):
#                stopping either dropped the route for both. Now a stop takes
#                out only its own entries, the route goes back to the other,
#                and the takeover is warned about once.
# Author:      CliveS & Claude Fable 5.2
# Date:        07-12-2026

import pytest

HOUSE  = "zigbee2mqtt"
GARAGE = "zigbee2mqtt_garage"
IEEE   = "0x00124b00dead8801"


@pytest.fixture(autouse=True)
def _two_bridges(plugin):
    plugin.pluginPrefs["mqtt_garage_topic_prefix"] = GARAGE


def _record(fname="Mover", ieee=IEEE):
    return {"ieee_address": ieee, "friendly_name": fname, "type": "Router",
            "interview_completed": True,
            "definition": {"model": "M1", "exposes": [
                {"name": "state", "property": "state", "type": "binary", "access": 7}]}}


def _mover(plugin, make_device, prefix=HOUSE, fname="Mover"):
    dev = make_device(8801, "Mover", "z2mRelay",
                      pluginProps={"friendly_name": fname, "ieee_address": IEEE,
                                   "mqtt_prefix": prefix})
    plugin.ieee_map[IEEE] = dev.id
    plugin.friendly_name_map[(prefix, fname)] = dev.id
    return dev


# ── finding 10: listed by both bridges ───────────────────────────────────────

def test_a_device_both_bridges_list_stays_where_it_is_bound(plugin, make_device, logs):
    dev = _mover(plugin, make_device, prefix=HOUSE)
    for _ in range(3):                      # lists keep arriving from each side
        plugin._process_bridge_devices([_record()], prefix=HOUSE)
        plugin._process_bridge_devices([_record("Mover Old")], prefix=GARAGE)
        assert dev.pluginProps["mqtt_prefix"] == HOUSE
        assert dev.pluginProps["friendly_name"] == "Mover"
        assert plugin.friendly_name_map.get((HOUSE, "Mover")) == dev.id
        assert (GARAGE, "Mover Old") not in plugin.friendly_name_map
        assert plugin.bridge_devices[IEEE]["_mqtt_prefix"] == HOUSE, \
            "its own bridge's record is the one kept"
    warned = [m for m in logs.at("WARNING") if "listed by both" in m]
    assert len(warned) == 1 and HOUSE in warned[0] and GARAGE in warned[0]
    assert not [m for m in logs.event_messages if "Device moved" in m]


def test_the_same_holds_when_the_other_bridges_list_comes_first(
        plugin, make_device, logs):
    dev = _mover(plugin, make_device, prefix=HOUSE)
    plugin._process_bridge_devices([_record("Mover Old")], prefix=GARAGE)
    assert dev.pluginProps["mqtt_prefix"] == HOUSE, "not judged on half the picture"
    plugin._process_bridge_devices([_record()], prefix=HOUSE)
    plugin._process_bridge_devices([_record("Mover Old")], prefix=GARAGE)
    assert dev.pluginProps["mqtt_prefix"] == HOUSE
    assert dev.pluginProps["friendly_name"] == "Mover"
    assert plugin.bridge_devices[IEEE]["_mqtt_prefix"] == HOUSE
    assert len([m for m in logs.at("WARNING") if "listed by both" in m]) == 1


@pytest.mark.parametrize("order", [(GARAGE, HOUSE), (HOUSE, GARAGE)])
def test_a_real_move_is_followed_whichever_list_is_first(plugin, make_device, order):
    """Bound to the house bridge, which no longer has it; the garage does."""
    dev = _mover(plugin, make_device, prefix=HOUSE)
    lists = {HOUSE: [], GARAGE: [_record()]}
    for prefix in order:
        plugin._process_bridge_devices(lists[prefix], prefix=prefix)
    assert dev.pluginProps["mqtt_prefix"] == GARAGE
    assert plugin.friendly_name_map.get((GARAGE, "Mover")) == dev.id
    assert (HOUSE, "Mover") not in plugin.friendly_name_map


def test_a_move_waits_for_the_bound_bridges_own_list(plugin, make_device):
    dev = _mover(plugin, make_device, prefix=HOUSE)
    plugin._process_bridge_devices([_record()], prefix=GARAGE)
    assert dev.pluginProps["mqtt_prefix"] == HOUSE
    assert plugin.friendly_name_map.get((HOUSE, "Mover")) == dev.id


def test_a_device_bound_to_a_prefix_no_longer_configured_still_moves(
        plugin, make_device):
    """Its old bridge will never send a list, so there is nothing to wait for."""
    dev = _mover(plugin, make_device, prefix="zigbee2mqtt_old")
    plugin._process_bridge_devices([_record()], prefix=HOUSE)
    assert dev.pluginProps["mqtt_prefix"] == HOUSE


def test_with_no_indigo_device_the_newer_list_still_wins(plugin, logs):
    plugin._process_bridge_devices([_record()], prefix=HOUSE)
    plugin._process_bridge_devices([_record("Other")], prefix=GARAGE)
    assert plugin.bridge_devices[IEEE]["_mqtt_prefix"] == GARAGE
    assert not [m for m in logs.at("WARNING") if "listed by both" in m]


# ── finding 25: two Indigo devices, one Zigbee device ────────────────────────

def _twins(plugin, make_device):
    props = {"friendly_name": "Lamp", "ieee_address": IEEE, "mqtt_prefix": HOUSE}
    original = make_device(8811, "Lamp", "z2mRelay", pluginProps=dict(props))
    copy     = make_device(8812, "Lamp copy", "z2mRelay", pluginProps=dict(props))
    plugin.deviceStartComm(original)
    plugin.deviceStartComm(copy)
    return original, copy


def test_a_duplicate_taking_the_route_is_warned_about_once(plugin, make_device, logs):
    original, copy = _twins(plugin, make_device)
    assert plugin.friendly_name_map[(HOUSE, "Lamp")] == copy.id
    warned = [m for m in logs.at("WARNING") if "both bound to" in m]
    assert len(warned) == 1 and "Lamp copy" in warned[0]
    plugin.deviceStartComm(original)
    plugin.deviceStartComm(copy)
    assert len([m for m in logs.at("WARNING") if "both bound to" in m]) == 1


def test_one_device_restarting_is_not_a_duplicate(plugin, make_device, logs):
    dev = make_device(8813, "Solo", "z2mRelay",
                      pluginProps={"friendly_name": "Solo", "ieee_address": IEEE,
                                   "mqtt_prefix": HOUSE})
    plugin.deviceStartComm(dev)
    plugin.deviceStopComm(dev)
    plugin.deviceStartComm(dev)
    assert not [m for m in logs.at("WARNING") if "both bound to" in m]


def test_stopping_the_copy_gives_the_route_back(plugin, make_device, logs):
    original, copy = _twins(plugin, make_device)
    plugin.deviceStopComm(copy)
    assert plugin.friendly_name_map[(HOUSE, "Lamp")] == original.id
    assert plugin.ieee_map[IEEE] == original.id
    assert [m for m in logs.at("INFO") if "now receives the messages" in m]
    plugin.msg_queue.put((f"{HOUSE}/Lamp", {"state": "ON"}, False))
    plugin._drain_queue()
    assert original.states["onOffState"] is True


def test_stopping_the_one_without_the_route_changes_nothing(plugin, make_device):
    original, copy = _twins(plugin, make_device)
    plugin.deviceStopComm(original)
    assert plugin.friendly_name_map[(HOUSE, "Lamp")] == copy.id
    assert plugin.ieee_map[IEEE] == copy.id


def test_a_disabled_twin_is_not_handed_the_route(plugin, make_device):
    original, copy = _twins(plugin, make_device)
    original.enabled = False
    plugin.deviceStopComm(copy)
    assert (HOUSE, "Lamp") not in plugin.friendly_name_map
    assert IEEE not in plugin.ieee_map


def test_the_last_device_stopping_leaves_no_route(plugin, make_device):
    dev = make_device(8814, "Solo", "z2mRelay",
                      pluginProps={"friendly_name": "Solo", "ieee_address": IEEE,
                                   "mqtt_prefix": HOUSE})
    plugin.deviceStartComm(dev)
    plugin.deviceStopComm(dev)
    assert (HOUSE, "Solo") not in plugin.friendly_name_map and IEEE not in plugin.ieee_map


def test_two_coordinator_tiles_for_one_bridge(plugin, make_device, logs):
    first  = make_device(8821, "Bridge", "z2mCoordinator",
                         pluginProps={"mqtt_prefix": HOUSE})
    second = make_device(8822, "Bridge copy", "z2mCoordinator",
                         pluginProps={"mqtt_prefix": HOUSE})
    plugin.deviceStartComm(first)
    plugin.deviceStartComm(second)
    assert plugin.coordinator_map[HOUSE] == second.id
    assert len([m for m in logs.at("WARNING") if "both bound to" in m]) == 1
    plugin.deviceStopComm(first)
    assert plugin.coordinator_map[HOUSE] == second.id, "not its entry to remove"
    plugin.deviceStopComm(second)
    assert plugin.coordinator_map[HOUSE] == first.id, "handed back"


def test_same_name_on_the_other_bridge_is_a_different_route(plugin, make_device, logs):
    house  = make_device(8831, "House Switch", "z2mRelay",
                         pluginProps={"friendly_name": "Switch", "mqtt_prefix": HOUSE,
                                      "ieee_address": "0x00124b00dead8831"})
    garage = make_device(8832, "Garage Switch", "z2mRelay",
                         pluginProps={"friendly_name": "Switch", "mqtt_prefix": GARAGE,
                                      "ieee_address": "0x00124b00dead8832"})
    plugin.deviceStartComm(house)
    plugin.deviceStartComm(garage)
    assert not [m for m in logs.at("WARNING") if "both bound to" in m]
    plugin.msg_queue.put((f"{GARAGE}/Switch", {"state": "ON"}, False))
    plugin._drain_queue()
    assert garage.states.get("onOffState") is True
    assert house.states.get("onOffState") is not True
    plugin.deviceStopComm(garage)
    assert plugin.friendly_name_map[(HOUSE, "Switch")] == house.id
    assert (GARAGE, "Switch") not in plugin.friendly_name_map
