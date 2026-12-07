#! /usr/bin/env python
# -*- coding: utf-8 -*-
# Filename:    test_secondary_ownership.py
# Description: A parent's pointer to a split-out device is only a claim. A
#              device made by duplicating a parent in Indigo carries the
#              original's pointers, and followed blindly two parents fed one
#              secondary and unticking a reading on the copy retired the
#              original's. The secondary's own primary_device_id says whose it
#              is. Also: the illuminance secondary reads the same figure as
#              its parent (illuminance_lux when the device sends one).
# Author:      CliveS & Claude Fable 5.2
# Date:        07-12-2026

import indigo  # stub
import pytest
from indigo_stub import DeviceShim

HOUSE = "zigbee2mqtt"
EXPOSES = [
    {"property": "occupancy", "type": "binary", "access": 1},
    {"property": "temperature", "type": "numeric", "access": 1},
    {"property": "illuminance", "type": "numeric", "access": 1},
]


@pytest.fixture(autouse=True)
def _world(plugin, monkeypatch):
    monkeypatch.setattr(indigo, "device", DeviceShim(indigo.devices), raising=False)
    monkeypatch.setattr(plugin, "_check_setting_drift", lambda *a, **k: None)
    monkeypatch.setattr(plugin, "_mqtt_liveness_check", lambda *a, **k: None)


def _parent(plugin, make_device, dev_id, fname, ieee, props=None):
    base = {"friendly_name": fname, "ieee_address": ieee, "mqtt_prefix": HOUSE}
    base.update(props or {})
    dev = make_device(dev_id, f"{fname} Sensor", "z2mOccupancySensor", pluginProps=base)
    plugin.bridge_devices[ieee] = {
        "ieee_address": ieee, "friendly_name": fname, "_mqtt_prefix": HOUSE,
        "interview_completed": True,
        "definition": {"model": "M1", "exposes": EXPOSES}}
    plugin.friendly_name_map[(HOUSE, fname)] = dev.id
    return dev


def _pair(plugin, make_device):
    """An original with a temperature secondary, and a copy of it made by
    duplicating in Indigo and then pointed at another Zigbee device."""
    original = _parent(plugin, make_device, 8501, "Hall", "0x00124b00dead8501")
    plugin._sync_secondaries(original, {"z2msec_temperature": "true"})
    secondary_id = plugin._secondary_dev_id(original, "temperature")
    copied = {k: v for k, v in original.pluginProps.items() if k.startswith("z2msec_")}
    copy = _parent(plugin, make_device, 8502, "Landing", "0x00124b00dead8502",
                   props=copied)
    assert plugin._secondary_dev_id(copy, "temperature") == secondary_id
    return original, copy, indigo.devices[secondary_id]


def _send(plugin, fname, payload):
    plugin.msg_queue.put((f"{HOUSE}/{fname}", payload, False))
    plugin._drain_queue()


def test_the_copys_readings_never_reach_the_originals_secondary(plugin, make_device, logs):
    original, copy, secondary = _pair(plugin, make_device)
    _send(plugin, "Hall", {"temperature": 19.5})
    _send(plugin, "Landing", {"temperature": 30.0})
    assert secondary.states["temperature"] == 19.5
    assert plugin._secondary_dev_id(indigo.devices[copy.id], "temperature") is None
    assert indigo.devices[copy.id].pluginProps["z2msec_temperature"] is False
    assert plugin._secondary_dev_id(indigo.devices[original.id], "temperature") \
        == secondary.id
    said = [m for m in logs.event_messages if "belongs to another device" in m]
    assert len(said) == 1
    _send(plugin, "Landing", {"temperature": 31.0})
    assert len([m for m in logs.event_messages
                if "belongs to another device" in m]) == 1, "said once"


def test_unticking_on_the_copy_leaves_the_originals_secondary_alone(plugin, make_device):
    original, copy, secondary = _pair(plugin, make_device)
    name = secondary.name
    plugin._sync_secondaries(copy, {"z2msec_temperature": "false"})
    assert secondary.name == name, "not renamed as retired"
    assert secondary.id in indigo.device.getGroupList(original.id), "still grouped"
    assert plugin._secondary_dev_id(indigo.devices[original.id], "temperature") \
        == secondary.id
    assert plugin._secondary_dev_id(indigo.devices[copy.id], "temperature") is None


def test_ticking_on_the_copy_gives_it_a_secondary_of_its_own(plugin, make_device):
    original, copy, secondary = _pair(plugin, make_device)
    plugin._sync_secondaries(copy, {"z2msec_temperature": "true"})
    own_id = plugin._secondary_dev_id(indigo.devices[copy.id], "temperature")
    assert own_id and own_id != secondary.id
    assert str(indigo.devices[own_id].pluginProps["primary_device_id"]) == str(copy.id)
    _send(plugin, "Landing", {"temperature": 30.0})
    assert indigo.devices[own_id].states["temperature"] == 30.0
    assert "temperature" not in secondary.states


def test_the_error_marks_follow_only_a_devices_own_secondaries(plugin, make_device):
    original, copy, secondary = _pair(plugin, make_device)
    assert plugin._secondaries_of(original) == [secondary]
    assert plugin._secondaries_of(copy) == []


def test_a_pointer_at_something_that_is_not_a_secondary_is_dropped(plugin, make_device):
    other = make_device(8510, "A Lamp", "z2mLight", pluginProps={})
    dev = _parent(plugin, make_device, 8503, "Porch", "0x00124b00dead8503",
                  props={"z2msec_temperature": True,
                         "z2msec_temperature_id": str(other.id)})
    _send(plugin, "Porch", {"temperature": 12.0})
    assert "temperature" not in other.states and "sensorValue" not in other.states
    assert plugin._secondary_dev_id(indigo.devices[dev.id], "temperature") is None


def test_the_owner_still_feeds_and_retires_its_own(plugin, make_device):
    original = _parent(plugin, make_device, 8504, "Study", "0x00124b00dead8504")
    plugin._sync_secondaries(original, {"z2msec_temperature": "true"})
    secondary = indigo.devices[plugin._secondary_dev_id(original, "temperature")]
    _send(plugin, "Study", {"temperature": 21.0})
    assert secondary.states["temperature"] == 21.0
    plugin._sync_secondaries(indigo.devices[original.id], {"z2msec_temperature": "false"})
    assert "ungrouped" in secondary.name.lower() or "[" in secondary.name
    assert plugin._secondary_dev_id(indigo.devices[original.id], "temperature") is None


# ── finding 72: the same figure as the parent ────────────────────────────────

def test_the_illuminance_secondary_takes_the_lux_figure_when_there_is_one(
        plugin, make_device):
    parent = _parent(plugin, make_device, 8505, "Loft", "0x00124b00dead8505")
    plugin._sync_secondaries(parent, {"z2msec_illuminance": "true"})
    secondary = indigo.devices[plugin._secondary_dev_id(parent, "illuminance")]
    _send(plugin, "Loft", {"illuminance": 21761, "illuminance_lux": 150})
    assert secondary.states["illuminance"] == 150
    assert indigo.devices[parent.id].states["illuminance"] == 150, "as the parent shows"
    _send(plugin, "Loft", {"illuminance": 80})
    assert secondary.states["illuminance"] == 80, "alone, illuminance is the figure"
    _send(plugin, "Loft", {"illuminance": 9999, "illuminance_lux": None})
    assert secondary.states["illuminance"] == 9999


def test_a_device_that_is_not_split_out_is_never_owned(plugin, make_device):
    """P3 audit N5. The claim is checked on the device pointed at: a plain
    device that happens to carry the parent's id in primary_device_id (a copy
    of a split-out device's props, say) is not a secondary, and must not be
    fed or retired as one."""
    parent = _parent(plugin, make_device, 8521, "Study", "0x00124b00dead8521")
    plain = make_device(8522, "Study Thermometer", "z2mTemperatureSensor",
                        pluginProps={"friendly_name": "Other",
                                     "primary_device_id": str(parent.id)})
    assert plugin._owns_secondary(parent, plain) is False

    real = make_device(8523, "Study Temperature", "z2mTemperatureSecondary",
                       pluginProps={"friendly_name": "Study",
                                    "primary_device_id": str(parent.id)})
    assert plugin._owns_secondary(parent, real) is True
    assert plugin._owns_secondary(plain, real) is False
