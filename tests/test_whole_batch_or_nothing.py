#! /usr/bin/env python
# -*- coding: utf-8 -*-
# Filename:    test_whole_batch_or_nothing.py
# Description: Real Indigo takes a batch of state writes whole or not at all:
#              one value of the wrong type for its state and the lot is
#              refused. The stub models that (typed_batches, on for every
#              test through conftest). These tests pin the model, and drive
#              each handler with the awkward values zigbee2mqtt can send
#              (a number as text, a whole number as a fraction, a null) to
#              show no handler lets one sink its batch.
# Author:      CliveS & Claude Fable 5.2
# Date:        07-12-2026

import pytest
from indigo_stub import FakeDevice, declared_list_options, declared_state_types

HOUSE = "zigbee2mqtt"


def _device(plugin, make_device, dev_id, name, type_id, **props):
    """A device holding every state Devices.xml declares for its type, as a
    real one does, so a write to any of them is judged."""
    states = {}
    for key, kind in declared_state_types(type_id).items():
        states[key] = {"Boolean": False, "Integer": 0, "Float": 0.0}.get(kind, "")
    base = {"friendly_name": name, "mqtt_prefix": HOUSE,
            "ieee_address": f"0x00124b00dead{dev_id:04d}"}
    base.update(props)
    dev = make_device(dev_id, name, type_id, pluginProps=base, states=states)
    if type_id == "z2mCoordinator":
        plugin.coordinator_map[HOUSE] = dev.id
    else:
        plugin.friendly_name_map[(HOUSE, name)] = dev.id
        plugin.ieee_map[base["ieee_address"]] = dev.id
    return dev


@pytest.fixture(autouse=True)
def _quiet(plugin, monkeypatch):
    monkeypatch.setattr(plugin, "_check_setting_drift", lambda *a, **k: None)
    monkeypatch.setattr(plugin, "_mqtt_liveness_check", lambda *a, **k: None)


# ── the model itself ─────────────────────────────────────────────────────────

@pytest.mark.expects_dropped_batch
@pytest.mark.parametrize("key, value", [
    ("battery", "80"), ("battery", 80.5), ("battery", True), ("battery", None),
    ("contact", "true"), ("contact", 1), ("onOffState", 1),
    ("linkQuality", "70"), ("availability", 5),
])
def test_one_wrong_typed_value_loses_the_whole_batch(make_device, key, value):
    dev = make_device(9001, "Door", "z2mContactSensor", states={"contact": True})
    dev.updateStatesOnServer([{"key": "contact", "value": False},
                              {"key": "lastSeen", "value": "now"},
                              {"key": key, "value": value}])
    assert dev.states == {"contact": True}
    assert dev.state_writes == [] and dev.batch_writes == []
    assert dev.dropped_batches[0][1][0] == key


def test_a_well_typed_batch_is_written(make_device):
    dev = make_device(9002, "Door", "z2mContactSensor")
    dev.updateStatesOnServer([{"key": "contact", "value": False},
                              {"key": "battery", "value": 80, "uiValue": "80 %"},
                              {"key": "linkQuality", "value": 70},
                              {"key": "madeUpDynamicState", "value": object()}])
    assert dev.dropped_batches == []
    assert dev.states["battery"] == 80


def test_a_float_state_takes_a_whole_number(make_device):
    dev = make_device(9003, "Plug", "z2mRelay")
    dev.updateStatesOnServer([{"key": "power", "value": 12}])
    assert dev.dropped_batches == [] and dev.states["power"] == 12


@pytest.mark.expects_dropped_batch
@pytest.mark.parametrize("value", ["sideways", "Single", 1, None])
def test_a_list_state_takes_only_one_of_its_options(make_device, value):
    """P4 audit, N7: real Indigo refuses a List value that is not one of the
    state's options (an invalid enumeration value)."""
    dev = make_device(9004, "Remote", "z2mButton", states={"lastAction": "single"})
    dev.updateStatesOnServer([{"key": "lastAction", "value": value},
                              {"key": "pressCount", "value": 3}])
    assert dev.states == {"lastAction": "single"}
    assert dev.dropped_batches[0][1][0] == "lastAction"


def test_a_list_option_is_written(make_device):
    dev = make_device(9005, "Remote", "z2mButton")
    assert "double" in declared_list_options("z2mButton")["lastAction"]
    dev.updateStatesOnServer([{"key": "lastAction", "value": "double",
                               "uiValue": "double"}])
    assert dev.dropped_batches == [] and dev.states["lastAction"] == "double"


@pytest.mark.expects_dropped_batch
@pytest.mark.parametrize("key, value", [
    ("setpointHeat", "21.5"), ("setpointHeat", None), ("setpointHeat", True),
    ("temperatureInput1", "19.0"), ("setpointCool", "24"),
    ("hvacCoolerIsOn", 0),
])
def test_a_thermostat_native_of_the_wrong_type_loses_the_batch(
        make_device, key, value):
    """P4 audit, N7: the thermostat natives are judged by the types the
    official device class reference gives them."""
    dev = make_device(9006, "Valve", "z2mThermostat")
    dev.updateStatesOnServer([{"key": "battery", "value": 80},
                              {"key": key, "value": value}])
    assert dev.dropped_batches[0][1][0] == key
    assert "battery" not in dev.states


def test_a_well_typed_thermostat_batch_is_written(make_device):
    dev = make_device(9007, "Valve", "z2mThermostat",
                      pluginProps={"ShowCoolHeatEquipmentStateUI": True})
    dev.updateStatesOnServer([{"key": "setpointHeat", "value": 21.5},
                              {"key": "temperatureInput1", "value": 19},
                              {"key": "hvacHeaterIsOn", "value": True}])
    assert dev.dropped_batches == []
    assert dev.states["setpointHeat"] == 21.5


@pytest.mark.expects_dropped_batch
def test_a_dropped_batch_fails_the_test_that_did_not_expect_it(make_device):
    """What conftest's check goes by."""
    dev = make_device(9004, "Door", "z2mContactSensor")
    dev.updateStatesOnServer([{"key": "battery", "value": "flat"}])
    assert FakeDevice.all_dropped_batches == [("Door", ("battery", "flat", "Integer"))]


def test_every_device_type_has_its_declared_types_read():
    for type_id in ("z2mLight", "z2mRelay", "z2mContactSensor", "z2mOccupancySensor",
                    "z2mButton", "z2mSensor", "z2mCoordinator"):
        assert declared_state_types(type_id), type_id
    assert declared_state_types("z2mButton")["lastAction"] == "List"
    assert declared_state_types("z2mContactSensor")["battery"] == "Integer"


# ── each handler, with the awkward values zigbee2mqtt can send ───────────────

AWKWARD = [
    ("z2mContactSensor", {},
     {"contact": "false", "battery": "80", "voltage": "3005", "linkquality": 70.0,
      "last_seen": 1786726129574, "tamper": None}),
    ("z2mContactSensor", {},
     {"contact": None, "battery": 80.6, "linkquality": "70", "last_seen": None}),
    ("z2mOccupancySensor", {"has_presence": True, "has_pir": True,
                            "has_illuminance": True, "has_temperature": True,
                            "has_humidity": True},
     {"presence": 1, "occupancy": "true", "illuminance": "12", "temperature": "19.5",
      "humidity": 50, "battery": 99.0, "linkquality": 80.0}),
    ("z2mOccupancySensor", {"has_presence": True},
     {"presence": None, "illuminance_lux": None, "temperature": None,
      "battery": None, "linkquality": None}),
    ("z2mLight", {"has_color": True, "has_color_temp": True},
     {"state": "ON", "brightness": 127.0, "color_temp": "370", "color_mode": 5,
      "color": {"x": "0.3", "y": 0.3}, "linkquality": "90"}),
    ("z2mLight", {"has_color_temp": True},
     {"state": None, "brightness": None, "color_temp": None, "color_mode": None,
      "linkquality": 12.9}),
    ("z2mRelay", {"has_power": True, "has_energy": True},
     {"state": "OFF", "power": "12.5", "energy": 3, "linkquality": 66.0,
      "voltage": "240", "current": 0}),
    ("z2mRelay", {"has_power": True, "has_energy": True},
     {"state": 1, "power": None, "energy": "n/a", "linkquality": True}),
    ("z2mButton", {"has_battery": True},
     {"action": "2_double", "battery": "55", "linkquality": 40.0, "voltage": 2900.0}),
    ("z2mButton", {"has_battery": True},
     {"action": 7, "battery": 55.5, "linkquality": None}),
    ("z2mButton", {"has_battery": True},
     {"action": "never_heard_of_it", "battery": True}),
    ("z2mSensor", {"has_temperature": True, "has_humidity": True, "has_smoke": True,
                   "has_pressure": True, "has_illuminance": True,
                   "has_contact": True, "has_occupancy": True,
                   "has_water_leak": True},
     {"temperature": "21", "humidity": "45.5", "pressure": 1013, "illuminance": 5.0,
      "smoke": "false", "contact": 0, "occupancy": 1, "water_leak": None,
      "battery": "100", "linkquality": 255.0}),
    ("z2mSensor", {"has_temperature": True, "has_smoke": True},
     {"temperature": None, "smoke": None, "battery": None, "linkquality": "x",
      "gas": "true", "carbon_monoxide": 1}),
]


@pytest.mark.parametrize("type_id, props, payload", AWKWARD)
def test_no_awkward_value_sinks_a_devices_batch(plugin, make_device, type_id,
                                                props, payload):
    dev = _device(plugin, make_device, 9010, "Thing", type_id, **props)
    plugin.msg_queue.put((f"{HOUSE}/Thing", payload, False))
    plugin._drain_queue()
    assert dev.dropped_batches == []
    if any(v is not None for v in payload.values()):
        assert dev.batch_writes, "the handler wrote something"
    for key, value in dev.states.items():
        kind = declared_state_types(type_id).get(key)
        if kind == "Integer":
            assert isinstance(value, int) and not isinstance(value, bool), key
        elif kind == "Boolean":
            assert isinstance(value, bool), key


def test_a_good_reading_beside_an_awkward_one_still_lands(plugin, make_device):
    dev = _device(plugin, make_device, 9011, "Thing", "z2mContactSensor")
    plugin.msg_queue.put((f"{HOUSE}/Thing",
                          {"contact": False, "battery": "not a number",
                           "linkquality": 61}, False))
    plugin._drain_queue()
    assert dev.dropped_batches == []
    assert dev.states["linkQuality"] == 61
    assert dev.states["contact"] is False


HEALTH = {
    "response_time": 1786726129574,
    "os":      {"load_average": [0.12, 0.08, 0.05], "memory_percent": 88.37},
    "process": {"uptime_sec": 1045872, "memory_used_mb": 114.06},
    "mqtt":    {"connected": True, "queued": 0, "published": 273162, "received": 941},
    "devices": {},
}


@pytest.mark.parametrize("health", [
    HEALTH,
    {**HEALTH, "os": {"load_average": ["0.12"], "memory_percent": "88.37"},
     "process": {"uptime_sec": "1045872", "memory_used_mb": 114},
     "mqtt": {"connected": 1, "queued": 0.0, "published": "273162",
              "received": 941.0}},
    {**HEALTH, "os": {"load_average": None, "memory_percent": None},
     "process": {"uptime_sec": None, "memory_used_mb": None},
     "mqtt": {"connected": None, "queued": None, "published": None,
              "received": None}},
    {"response_time": "soon"},
])
def test_no_awkward_health_report_sinks_the_coordinators_batch(
        plugin, make_device, monkeypatch, health):
    monkeypatch.setattr(plugin, "_fire_event", lambda *a, **k: None)
    coord = _device(plugin, make_device, 9020, "Bridge", "z2mCoordinator")
    plugin._process_bridge_health(health, HOUSE)
    assert coord.dropped_batches == []
    if health is HEALTH:
        assert coord.states["healthMqttPublished"] == 273162


@pytest.mark.parametrize("info", [
    {"version": "2.14.3", "commit": "abc", "coordinator": {
        "type": "zStack3x0", "ieee_address": "0x00124b00deadbe99",
        "meta": {"revision": 20240710}},
     "network": {"channel": 11, "pan_id": 6754, "extended_pan_id": "0xdd"},
     "permit_join": False, "restart_required": False, "log_level": "info",
     "config": {"devices": {}, "groups": {}}},
    {"version": 2, "commit": None, "coordinator": {
        "type": None, "meta": {"revision": "20240710"}},
     "network": {"channel": "11", "pan_id": "0x1a62", "extended_pan_id": 221},
     "permit_join": "false", "restart_required": 1, "log_level": None},
    {"version": None, "coordinator": None, "network": None, "permit_join": None},
])
def test_no_awkward_bridge_info_sinks_the_coordinators_batch(
        plugin, make_device, info):
    coord = _device(plugin, make_device, 9021, "Bridge", "z2mCoordinator")
    plugin._process_bridge_info(info, HOUSE)
    plugin._process_bridge_state("online", HOUSE)
    plugin._process_bridge_event(
        {"type": "device_announce", "data": {"friendly_name": "Lamp"}}, HOUSE)
    assert coord.dropped_batches == []
    assert coord.batch_writes, "the coordinator was written to"
    assert coord.states["lastAnnounceDevice"] == "Lamp"
