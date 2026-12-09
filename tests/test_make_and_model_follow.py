#! /usr/bin/env python
# -*- coding: utf-8 -*-
# Filename:    test_make_and_model_follow.py
# Description: v2.25.2: a device's stored vendor and model follow what
#              zigbee2mqtt reports for its address. Until 2.25.1 they were
#              written only at creation, in the device dialog and by Replace a
#              Device. A device given a new radio by name (remove the old one
#              in zigbee2mqtt, give the new one its name) kept the old radio's
#              make and model for good: on 09-12-2026 two windows swapped that
#              way on 29-11 still said MCCGQ11LM and SNTZ007 on new Aqara E1
#              radios (MCCGQ14LM), and two devices made by hand stored none.
#              The entries below follow the shape of zigbee2mqtt's
#              bridge/devices message as read from this house on 09-12-2026
#              (ieee_address, friendly_name, power_source, interview_completed,
#              definition.vendor and definition.model). The addresses are made up.
# Author:      CliveS & Claude Opus 5.5
# Date:        09-12-2026 14:29 GMT
# Version:     1.0

import indigo  # stub

PREFIX = "zigbee2mqtt"


def _entry(ieee, name, vendor="Aqara", model="MCCGQ14LM", power="Battery",
           prefix=PREFIX, **extra):
    entry = {"ieee_address": ieee, "friendly_name": name, "type": "EndDevice",
             "power_source": power, "interview_completed": True,
             "definition": {"vendor": vendor, "model": model, "exposes": []},
             "_mqtt_prefix": prefix}
    entry.update(extra)
    return entry


def _window(make_device, dev_id, ieee="0x00aa00aa00aa0001", **props):
    base = {"friendly_name": "Bathroom Window", "ieee_address": ieee,
            "mqtt_prefix": PREFIX, "has_contact": True}
    base.update(props)
    return make_device(dev_id, "Bathroom Window", "z2mContactSensor", pluginProps=base)


def _count_props_writes(dev):
    writes = []
    real = dev.replacePluginPropsOnServer

    def counted(props):
        writes.append(dict(props))
        return real(props)
    dev.replacePluginPropsOnServer = counted
    return writes


# ── the cases seen live ─────────────────────────────────────────────────────

def test_a_stale_make_and_model_follow_zigbee2mqtt(plugin, make_device, logs):
    dev = _window(make_device, 8801, vendor="Tuya", model="SNTZ007",
                  power_source="Battery")
    plugin.bridge_devices[dev.pluginProps["ieee_address"]] = _entry(
        dev.pluginProps["ieee_address"], "Bathroom Window")
    plugin._backfill_device_details(PREFIX)
    assert dev.pluginProps["vendor"] == "Aqara"
    assert dev.pluginProps["model"] == "MCCGQ14LM"
    said = [m for m in logs.event_messages if "Bathroom Window" in m]
    assert len(said) == 1
    assert "Aqara MCCGQ14LM" in said[0] and "Tuya SNTZ007" in said[0]


def test_a_blank_make_and_model_are_filled(plugin, make_device, logs):
    dev = _window(make_device, 8802, power_source="Battery")
    plugin.bridge_devices[dev.pluginProps["ieee_address"]] = _entry(
        dev.pluginProps["ieee_address"], "Bathroom Window", vendor="Tuya",
        model="SNTZ007")
    plugin._backfill_device_details(PREFIX)
    assert dev.pluginProps["vendor"] == "Tuya"
    assert dev.pluginProps["model"] == "SNTZ007"
    assert any("none stored" in m for m in logs.event_messages)


def test_a_radio_swapped_by_name_takes_its_make_and_model_too(plugin, make_device):
    # The 29-11 swap: the old radio is gone from zigbee2mqtt and the new one
    # has the old name. The address heal moves the address; the same list
    # must leave the make and model right as well.
    old_ieee, new_ieee = "0x00bb00bb00bb0001", "0x00bb00bb00bb0002"
    dev = _window(make_device, 8803, ieee=old_ieee, vendor="Aqara",
                  model="MCCGQ11LM", power_source="Battery")
    plugin.ieee_map[old_ieee] = dev.id
    plugin.friendly_name_map[(PREFIX, "Bathroom Window")] = dev.id
    plugin._device_baseline.add(PREFIX)
    plugin._process_bridge_devices([_entry(new_ieee, "Bathroom Window")], PREFIX)
    assert dev.pluginProps["ieee_address"] == new_ieee
    assert dev.pluginProps["model"] == "MCCGQ14LM"


# ── what must not change ────────────────────────────────────────────────────

def test_a_device_already_right_is_not_written(plugin, make_device, logs):
    dev = _window(make_device, 8804, vendor="Aqara", model="MCCGQ14LM",
                  power_source="Battery")
    writes = _count_props_writes(dev)
    plugin.bridge_devices[dev.pluginProps["ieee_address"]] = _entry(
        dev.pluginProps["ieee_address"], "Bathroom Window")
    plugin._backfill_device_details(PREFIX)
    plugin._backfill_device_details(PREFIX)
    assert writes == [], "a props write restarts the device, so none is made"
    assert not logs.event_messages


def test_make_model_and_power_source_go_in_one_write(plugin, make_device):
    dev = _window(make_device, 8805, vendor="Tuya", model="SNTZ007")
    writes = _count_props_writes(dev)
    plugin.bridge_devices[dev.pluginProps["ieee_address"]] = _entry(
        dev.pluginProps["ieee_address"], "Bathroom Window")
    plugin._backfill_device_details(PREFIX)
    assert len(writes) == 1
    assert writes[0]["model"] == "MCCGQ14LM"
    assert writes[0]["power_source"] == "Battery"


def test_a_stored_power_source_still_wins(plugin, make_device):
    dev = _window(make_device, 8806, vendor="Tuya", model="SNTZ007",
                  power_source="Battery")
    plugin.bridge_devices[dev.pluginProps["ieee_address"]] = _entry(
        dev.pluginProps["ieee_address"], "Bathroom Window",
        power="Mains (single phase)")
    plugin._backfill_device_details(PREFIX)
    assert dev.pluginProps["model"] == "MCCGQ14LM"
    assert dev.pluginProps["power_source"] == "Battery"


def test_an_unfinished_interview_changes_nothing(plugin, make_device):
    # zigbee2mqtt lists a device whose first interview failed with a stand-in
    # definition (v2.20.3): never take a make or model from that.
    dev = _window(make_device, 8807, vendor="Tuya", model="SNTZ007",
                  power_source="Battery")
    ieee = dev.pluginProps["ieee_address"]
    for entry in (_entry(ieee, "Bathroom Window", interview_completed=False),
                  _entry(ieee, "Bathroom Window", interview_state="FAILED"),
                  dict(_entry(ieee, "Bathroom Window"), definition=None)):
        plugin.bridge_devices[ieee] = entry
        plugin._backfill_device_details(PREFIX)
    assert dev.pluginProps["model"] == "SNTZ007"
    assert dev.pluginProps["vendor"] == "Tuya"


def test_a_blank_model_from_zigbee2mqtt_is_never_written(plugin, make_device):
    dev = _window(make_device, 8808, vendor="Tuya", model="SNTZ007",
                  power_source="Battery")
    plugin.bridge_devices[dev.pluginProps["ieee_address"]] = _entry(
        dev.pluginProps["ieee_address"], "Bathroom Window", vendor="", model="")
    plugin._backfill_device_details(PREFIX)
    assert dev.pluginProps["model"] == "SNTZ007"
    assert dev.pluginProps["vendor"] == "Tuya"


def test_only_the_networks_own_list_is_used(plugin, make_device):
    dev = _window(make_device, 8809, vendor="Tuya", model="SNTZ007",
                  power_source="Battery")
    plugin.bridge_devices[dev.pluginProps["ieee_address"]] = _entry(
        dev.pluginProps["ieee_address"], "Bathroom Window", prefix="garage")
    plugin._backfill_device_details(PREFIX)
    assert dev.pluginProps["model"] == "SNTZ007"


def test_replaced_copies_split_out_devices_and_bridges_are_left_alone(
        plugin, make_device):
    from z2m_replace_marks import REPLACED_PROP
    from z2m_secondary import SECONDARY_TYPE_IDS
    ieee = "0x00cc00cc00cc0001"
    plugin.bridge_devices[ieee] = _entry(ieee, "Bathroom Window")
    copy = _window(make_device, 8810, ieee=ieee, vendor="Tuya", model="SNTZ007",
                   power_source="Battery", **{REPLACED_PROP: "8811"})
    part = make_device(8812, "Bathroom Window Part", sorted(SECONDARY_TYPE_IDS)[0],
                       pluginProps={"friendly_name": "Bathroom Window",
                                    "ieee_address": ieee, "mqtt_prefix": PREFIX,
                                    "model": "SNTZ007"})
    bridge = make_device(8813, "Z2M Bridge", "z2mCoordinator",
                         pluginProps={"mqtt_prefix": PREFIX, "ieee_address": ieee,
                                      "model": "SNTZ007"})
    plugin._backfill_device_details(PREFIX)
    for dev in (copy, part, bridge):
        assert indigo.devices[dev.id].pluginProps["model"] == "SNTZ007"


def test_one_device_out_of_shape_costs_only_itself(plugin, make_device):
    bad = _window(make_device, 8814, ieee="0x00dd00dd00dd0001", vendor="Tuya",
                  model="SNTZ007", power_source="Battery")
    good = _window(make_device, 8815, ieee="0x00dd00dd00dd0002", vendor="Tuya",
                   model="SNTZ007", power_source="Battery")
    for dev in (bad, good):
        plugin.bridge_devices[dev.pluginProps["ieee_address"]] = _entry(
            dev.pluginProps["ieee_address"], "Bathroom Window")

    def boom(props):
        raise RuntimeError("server refused")
    bad.replacePluginPropsOnServer = boom
    plugin._backfill_device_details(PREFIX)
    assert good.pluginProps["model"] == "MCCGQ14LM"


# ── from the review of 2.25.2 ───────────────────────────────────────────────

def test_a_device_ignores_the_other_networks_entry_for_its_address(
        plugin, make_device):
    # A radio moved to the house network can still be listed by the garage
    # one. Each list overwrites the cache entry, so the device must listen to
    # its own network only, or its model would flip with every list.
    dev = _window(make_device, 8820, vendor="Tuya", model="SNTZ007",
                  power_source="Battery")
    writes = _count_props_writes(dev)
    plugin.bridge_devices[dev.pluginProps["ieee_address"]] = _entry(
        dev.pluginProps["ieee_address"], "Bathroom Window", prefix="garage")
    plugin._backfill_device_details("garage")
    assert writes == []
    assert dev.pluginProps["model"] == "SNTZ007"


def test_make_and_model_are_one_pair(plugin, make_device):
    dev = _window(make_device, 8821, vendor="Tuya", model="SNTZ007",
                  power_source="Battery")
    plugin.bridge_devices[dev.pluginProps["ieee_address"]] = _entry(
        dev.pluginProps["ieee_address"], "Bathroom Window", vendor="")
    plugin._backfill_device_details(PREFIX)
    assert (dev.pluginProps["vendor"], dev.pluginProps["model"]) == ("", "MCCGQ14LM"), \
        "the old radio's maker must not be left beside the new model"


def test_a_model_change_alone_does_not_relabel_the_battery(plugin, make_device):
    dev = make_device(8822, "Hall Plug", "z2mRelay",
                      pluginProps={"friendly_name": "Hall Plug",
                                   "ieee_address": "0x00ee00ee00ee0001",
                                   "mqtt_prefix": PREFIX, "vendor": "Old",
                                   "model": "Plug1",
                                   "power_source": "Mains (single phase)"},
                      states={"battery": 0})
    plugin.bridge_devices["0x00ee00ee00ee0001"] = _entry(
        "0x00ee00ee00ee0001", "Hall Plug", vendor="New", model="Plug2",
        power="Mains (single phase)")
    plugin._backfill_device_details(PREFIX)
    assert dev.pluginProps["model"] == "Plug2"
    assert not [w for w in dev.state_writes if w[0] == "battery"]


def test_the_write_goes_from_a_fresh_copy(plugin, make_device, monkeypatch):
    # The pass walks a listing of the devices; the write must start from the
    # server's copy as it is now, or it could undo props saved meanwhile.
    from indigo_stub import FakeDevice
    record = _window(make_device, 8823, vendor="Tuya", model="SNTZ007",
                     power_source="Battery")
    listed = FakeDevice(id=record.id, name=record.name,
                        deviceTypeId=record.deviceTypeId,
                        pluginProps=dict(record.pluginProps))
    record.replacePluginPropsOnServer(dict(record.pluginProps, has_tamper=True))
    registry = type(indigo.devices)
    real_iter = registry.iter

    def iterate(self, *args, **kwargs):
        for dev in real_iter(self, *args, **kwargs):
            yield listed if dev is record else dev
    monkeypatch.setattr(registry, "iter", iterate)
    plugin.bridge_devices[record.pluginProps["ieee_address"]] = _entry(
        record.pluginProps["ieee_address"], "Bathroom Window")
    plugin._backfill_device_details(PREFIX)
    assert record.pluginProps["model"] == "MCCGQ14LM"
    assert record.pluginProps.get("has_tamper") is True, "a prop saved meanwhile is kept"


def test_a_radio_swapped_by_name_restarts_once(plugin, make_device):
    old_ieee, new_ieee = "0x00ff00ff00ff0001", "0x00ff00ff00ff0002"
    dev = _window(make_device, 8824, ieee=old_ieee, vendor="Tuya",
                  model="SNTZ007", power_source="Battery")
    writes = _count_props_writes(dev)
    plugin.ieee_map[old_ieee] = dev.id
    plugin.friendly_name_map[(PREFIX, "Bathroom Window")] = dev.id
    plugin._device_baseline.add(PREFIX)
    plugin._process_bridge_devices([_entry(new_ieee, "Bathroom Window")], PREFIX)
    assert len(writes) == 1, "address, make and model in one props write"
    assert writes[0]["ieee_address"] == new_ieee
    assert writes[0]["model"] == "MCCGQ14LM" and writes[0]["vendor"] == "Aqara"


def test_a_device_deleted_during_the_pass_is_passed_over_quietly(
        plugin, make_device, monkeypatch, logs):
    dev = _window(make_device, 8825, vendor="Tuya", model="SNTZ007",
                  power_source="Battery")
    plugin.bridge_devices[dev.pluginProps["ieee_address"]] = _entry(
        dev.pluginProps["ieee_address"], "Bathroom Window")
    registry = type(indigo.devices)
    real_get = registry.__getitem__

    def gone(self, key):
        if key == dev.id:
            raise KeyError(key)
        return real_get(self, key)
    monkeypatch.setattr(registry, "__getitem__", gone)
    errors = []
    monkeypatch.setattr(plugin, "exception_handler", lambda *a, **k: errors.append(a))
    plugin._backfill_device_details(PREFIX)
    assert errors == []
