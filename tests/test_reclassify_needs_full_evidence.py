#! /usr/bin/env python
# -*- coding: utf-8 -*-
# Filename:    test_reclassify_needs_full_evidence.py
# Description: The auto-reclassify-to-button path deletes a device and makes a
#              new one, with a new id, and Indigo deletes every trigger that
#              watched the old one. So a device that exists keeps its type
#              unless ALL the evidence is there: a live message, the bridge's
#              device list cached, the device found on its OWN bridge with its
#              interview finished, an `action` enum in its exposes, and no
#              presence, contact or alarm reading anywhere. Each test here
#              sends a named action through the real dispatch and checks that
#              nothing was deleted.
# Author:      CliveS & Claude Fable 5.2
# Date:        07-12-2026

import indigo  # stub
import pytest
from indigo_stub import DeviceShim

from z2m_detection import _detect_device_type

HOUSE  = "zigbee2mqtt"
GARAGE = "zigbee2mqtt_garage"

ACTION   = {"name": "action", "property": "action", "type": "enum", "access": 1,
            "values": ["single", "region_1_enter"]}
BATTERY  = {"name": "battery", "property": "battery", "type": "numeric", "access": 1}
PRESENCE = {"name": "presence", "property": "presence", "type": "binary", "access": 1}


def _binary(name):
    return {"name": name, "property": name, "type": "binary", "access": 1}


@pytest.fixture
def world(plugin, monkeypatch):
    plugin.pluginPrefs["mqtt_garage_topic_prefix"] = GARAGE
    monkeypatch.setattr(indigo, "device", DeviceShim(indigo.devices), raising=False)
    monkeypatch.setattr(plugin, "_check_setting_drift", lambda *a, **k: None)
    monkeypatch.setattr(plugin, "_mqtt_liveness_check", lambda *a, **k: None)
    deleted = []
    real_delete = indigo.device.delete

    def delete(dev):
        deleted.append(dev.id)
        real_delete(dev)

    monkeypatch.setattr(indigo.device, "delete", delete)
    return deleted


def _device(plugin, make_device, dev_id, name, type_id, prefix=HOUSE, states=None):
    ieee = f"0x00124b00dead{dev_id:04d}"
    dev = make_device(dev_id, name, type_id,
                      pluginProps={"friendly_name": name, "mqtt_prefix": prefix,
                                   "ieee_address": ieee},
                      states=states or {})
    plugin.friendly_name_map[(prefix, name)] = dev.id
    plugin.ieee_map[ieee] = dev.id
    return dev


def _list(plugin, dev, exposes, prefix=None, **extra):
    """zigbee2mqtt's record of the device, as its bridge's list caches it."""
    prefix = prefix or dev.pluginProps["mqtt_prefix"]
    entry = {"ieee_address": dev.pluginProps["ieee_address"],
             "friendly_name": dev.pluginProps["friendly_name"],
             "_mqtt_prefix": prefix, "interview_completed": True,
             "definition": {"model": "X1", "exposes": exposes}}
    entry.update(extra)
    plugin.bridge_devices[entry["ieee_address"]] = entry
    plugin._device_baseline.add(prefix)
    return entry


def _send(plugin, dev, payload, retained=False):
    prefix = dev.pluginProps["mqtt_prefix"]
    plugin.msg_queue.put((f"{prefix}/{dev.pluginProps['friendly_name']}",
                          payload, retained))
    plugin._drain_queue()


def _still_there(dev, type_id):
    return indigo.devices[dev.id].deviceTypeId == type_id


# ── the one case that still converts ─────────────────────────────────────────

def test_a_pure_button_with_the_whole_evidence_still_becomes_a_button(
        plugin, make_device, world):
    dev = _device(plugin, make_device, 8301, "Puck", "z2mSensor")
    _list(plugin, dev, [ACTION, BATTERY])
    _send(plugin, dev, {"action": "single", "battery": 90})
    assert world == [dev.id]
    new_id = plugin.friendly_name_map[(HOUSE, "Puck")]
    new = indigo.devices[new_id]
    assert new.deviceTypeId == "z2mButton" and new.pluginProps["has_battery"] is True
    assert new.states["lastAction"] == "single"


# ── finding 13: before the device list is cached ─────────────────────────────

def test_a_presence_sensor_kept_as_z2msensor_survives_a_region_action_with_no_list(
        plugin, make_device, world):
    """The Aqara FP1 shape: typed z2mSensor on purpose, sends region events as
    `action`. With no device list cached the old guard converted on type
    alone."""
    dev = _device(plugin, make_device, 8302, "Dining Room Presence", "z2mSensor")
    assert plugin.bridge_devices == {}
    _send(plugin, dev, {"action": "region_1_enter", "presence": True})
    assert world == [] and _still_there(dev, "z2mSensor")
    assert dev.states["motion"] is True, "and the message is still handled"


@pytest.mark.parametrize("type_id", ["z2mSensor", "z2mRepeater", "z2mRelay",
                                     "z2mTemperatureSensor"])
def test_no_device_list_means_no_conversion_of_anything(plugin, make_device, world,
                                                        type_id):
    dev = _device(plugin, make_device, 8303, "Unknown", type_id)
    _send(plugin, dev, {"action": "single"})
    assert world == [] and _still_there(dev, type_id)


def test_a_list_for_the_other_bridge_only_is_not_a_list(plugin, make_device, world):
    dev = _device(plugin, make_device, 8304, "Puck", "z2mSensor")
    plugin._device_baseline.add(GARAGE)
    _send(plugin, dev, {"action": "single"})
    assert world == []


def test_a_device_its_bridge_does_not_list_is_left_alone(plugin, make_device, world):
    dev = _device(plugin, make_device, 8305, "Puck", "z2mSensor")
    plugin._device_baseline.add(HOUSE)          # list arrived, device not on it
    _send(plugin, dev, {"action": "single"})
    assert world == []


def test_an_unfinished_interview_is_not_evidence(plugin, make_device, world):
    dev = _device(plugin, make_device, 8306, "Puck", "z2mSensor")
    _list(plugin, dev, [ACTION, BATTERY], interview_completed=False)
    _send(plugin, dev, {"action": "single"})
    assert world == []


def test_exposes_without_an_action_are_not_a_button(plugin, make_device, world):
    dev = _device(plugin, make_device, 8307, "Thermo", "z2mTemperatureSensor")
    _list(plugin, dev, [{"name": "temperature", "property": "temperature",
                         "type": "numeric", "access": 1}, BATTERY])
    _send(plugin, dev, {"action": "single", "temperature": 20})
    assert world == [] and _still_there(dev, "z2mTemperatureSensor")


# ── retained is never a press, so never a reason to convert ──────────────────

def test_a_retained_action_never_converts(plugin, make_device, world):
    dev = _device(plugin, make_device, 8308, "Puck", "z2mSensor")
    _list(plugin, dev, [ACTION, BATTERY])
    _send(plugin, dev, {"action": "single"}, retained=True)
    assert world == [] and _still_there(dev, "z2mSensor")


# ── finding 14: alarms and contacts ──────────────────────────────────────────

@pytest.mark.parametrize("reading", ["water_leak", "smoke", "gas", "carbon_monoxide",
                                     "contact", "tamper", "vibration",
                                     "presence", "occupancy", "motion", "pir"])
def test_a_device_that_reports_an_alarm_or_contact_is_never_a_button(
        plugin, make_device, world, reading):
    dev = _device(plugin, make_device, 8309, "Alarm", "z2mSensor")
    _list(plugin, dev, [ACTION, _binary(reading), BATTERY])
    _send(plugin, dev, {"action": "alarm_1"})
    assert world == [] and _still_there(dev, "z2mSensor")


@pytest.mark.parametrize("type_id", ["z2mWaterLeakSensor", "z2mContactSensor",
                                     "z2mOccupancySensor", "z2mLight", "z2mCover",
                                     "z2mLock", "z2mThermostat", "z2mGroupLight",
                                     "z2mGroupRelay"])
def test_types_whose_state_or_controls_matter_never_convert(plugin, make_device, world,
                                                            type_id):
    """Even when zigbee2mqtt's exposes show nothing but an action."""
    dev = _device(plugin, make_device, 8310, "Kept", type_id)
    _list(plugin, dev, [ACTION, BATTERY])
    _send(plugin, dev, {"action": "single"})
    assert world == [] and _still_there(dev, type_id)


@pytest.mark.parametrize("payload_key", ["water_leak", "smoke", "contact", "presence",
                                         "occupancy"])
def test_a_payload_carrying_a_sensor_reading_is_not_a_buttons(plugin, make_device, world,
                                                              payload_key):
    """The exposes say button, the message itself says otherwise."""
    dev = _device(plugin, make_device, 8311, "Odd", "z2mSensor")
    _list(plugin, dev, [ACTION, BATTERY])
    _send(plugin, dev, {"action": "single", payload_key: False})
    assert world == []


@pytest.mark.parametrize("state_key", ["motion", "smoke", "waterLeak", "contact"])
def test_a_device_that_has_shown_a_reading_is_not_a_button(plugin, make_device, world,
                                                           state_key):
    dev = _device(plugin, make_device, 8312, "Odd", "z2mSensor", states={state_key: True})
    _list(plugin, dev, [ACTION, BATTERY])
    _send(plugin, dev, {"action": "single"})
    assert world == []


def test_a_device_with_a_motion_history_this_session_is_not_a_button(
        plugin, make_device, world):
    dev = _device(plugin, make_device, 8313, "Odd", "z2mSensor")
    _list(plugin, dev, [ACTION, BATTERY])
    plugin._motion_states[dev.id] = {"presence": False}
    _send(plugin, dev, {"action": "single"})
    assert world == []


# ── finding 64: never the other bridge's device of the same name ─────────────

def test_the_other_bridges_device_of_the_same_name_is_not_read(plugin, make_device, world):
    """House 'Switch' is a relay with no list entry of its own. The garage has
    a pure button called 'Switch'. The old lookup took the first entry with
    that name and approved the delete."""
    dev = _device(plugin, make_device, 8314, "Switch", "z2mRelay", prefix=HOUSE)
    plugin._device_baseline.add(HOUSE)
    plugin.bridge_devices["0x00124b00deadffff"] = {
        "ieee_address": "0x00124b00deadffff", "friendly_name": "Switch",
        "_mqtt_prefix": GARAGE, "interview_completed": True,
        "definition": {"model": "B1", "exposes": [ACTION, BATTERY]}}
    plugin._device_baseline.add(GARAGE)
    _send(plugin, dev, {"action": "single"})
    assert world == [] and _still_there(dev, "z2mRelay")


def test_an_entry_under_the_devices_address_from_the_other_bridge_is_not_read(
        plugin, make_device, world):
    dev = _device(plugin, make_device, 8315, "Mover", "z2mSensor", prefix=HOUSE)
    _list(plugin, dev, [ACTION, BATTERY], prefix=GARAGE)
    plugin._device_baseline.add(HOUSE)
    _send(plugin, dev, {"action": "single"})
    assert world == []


def test_the_bridge_entry_is_found_by_name_on_the_devices_own_bridge(plugin, make_device):
    dev = _device(plugin, make_device, 8316, "Puck", "z2mSensor")
    plugin.bridge_devices = {
        "0x00124b00dead0aaa": {"ieee_address": "0x00124b00dead0aaa",
                               "friendly_name": "Puck", "_mqtt_prefix": GARAGE},
        "0x00124b00dead0bbb": {"ieee_address": "0x00124b00dead0bbb",
                               "friendly_name": "Puck", "_mqtt_prefix": HOUSE},
    }
    assert plugin._bridge_entry_for(dev)["ieee_address"] == "0x00124b00dead0bbb"


# ── at creation: an alarm that also has an action is not made a button ───────

@pytest.mark.parametrize("reading, expected", [
    ("smoke", "z2mSensor"), ("gas", "z2mSensor"), ("carbon_monoxide", "z2mSensor"),
    ("water_leak", "z2mWaterLeakSensor"), ("contact", "z2mContactSensor"),
])
def test_an_alarm_with_an_action_is_created_as_its_own_type(reading, expected):
    assert _detect_device_type([ACTION, _binary(reading), BATTERY]) == expected


def test_a_pure_button_is_still_created_as_a_button():
    assert _detect_device_type([ACTION, BATTERY]) == "z2mButton"


@pytest.mark.parametrize("reading", ["gas", "carbon_monoxide"])
def test_a_gas_or_co_alarm_that_measures_temperature_is_the_alarm_type(reading):
    exposes = [_binary(reading), BATTERY,
               {"name": "temperature", "property": "temperature", "type": "numeric",
                "access": 1}]
    assert _detect_device_type(exposes) == "z2mSensor"
