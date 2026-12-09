#! /usr/bin/env python
# -*- coding: utf-8 -*-
# Filename:    test_rename_reaches_the_server.py
# Description: v2.25.1: a rename made in zigbee2mqtt must reach the Indigo
#              name, and no save may carry an old name back.
#              Seen live on 09-12-2026 under Woad: an Aqara E1 renamed in
#              zigbee2mqtt at 13:42 and 13:43 kept its 0x54ef... name with no
#              error logged. The props change restarted the device, the
#              restart handed deviceStartComm a copy taken before the name was
#              written, and _apply_indigo_subtype saved that copy. It saves at
#              every start there, because Woad keeps no subType a plugin sets.
#              These tests serve each device as a server does: a fresh copy
#              for every indigo.devices[id], a copy handed to the restart at
#              the moment the props change, and (by default) no subType kept.
# Author:      CliveS & Claude Opus 5.5
# Date:        09-12-2026 14:20 GMT
# Version:     1.0

import indigo  # stub
from indigo_stub import FakeDevice

PREFIX = "zigbee2mqtt"
IEEE   = "0x00124b00c0ffee01"
OLD    = "0x00124b00c0ffee01"
NEW    = "Conservatory Left Window Contact"


class _CopyingServer:
    """One stored device, handed out as copies the way a server does."""

    def __init__(self, record, keeps_subtype=False):
        self.record         = record
        self.keeps_subtype  = keeps_subtype
        self.restart_copies = []      # the copy each restart was handed
        self.saves          = []      # the name each replaceOnServer sent
        self.on_props       = None    # runs just after a props write

    def copy(self):
        r = self.record
        c = FakeDevice(id=r.id, name=r.name, deviceTypeId=r.deviceTypeId,
                       pluginProps=dict(r.pluginProps), subType=r.subType,
                       folderId=r.folderId)
        server = self

        def replace_on_server():
            # The whole record goes back, its name included.
            server.saves.append(c.name)
            server.record.name = c.name
            if server.keeps_subtype:
                server.record.subType = c.subType

        def replace_props(new_props):
            server.record.replacePluginPropsOnServer(new_props)
            # A props change restarts the device: deviceStartComm is handed a
            # copy as the device stands now.
            server.restart_copies.append(server.copy())
            if server.on_props is not None:
                server.on_props()

        c.replaceOnServer            = replace_on_server
        c.replacePluginPropsOnServer = replace_props
        return c


def _serve(monkeypatch, record, keeps_subtype=False):
    server = _CopyingServer(record, keeps_subtype)
    registry = type(indigo.devices)
    real_get = registry.__getitem__

    real_iter = registry.iter

    def get(self, key):
        if key == record.id:
            return server.copy()
        return real_get(self, key)

    def iterate(self, *args, **kwargs):
        for dev in real_iter(self, *args, **kwargs):
            yield server.copy() if dev is record else dev

    monkeypatch.setattr(registry, "__getitem__", get)
    monkeypatch.setattr(registry, "iter", iterate)
    return server


def _sensor(make_device, dev_id=7301, name=OLD, subType=""):
    return make_device(dev_id, name, "z2mContactSensor", subType=subType,
                       pluginProps={"friendly_name": OLD, "ieee_address": IEEE,
                                    "mqtt_prefix": PREFIX, "has_contact": True})


def _route(plugin, dev):
    plugin.ieee_map[IEEE] = dev.id
    plugin.friendly_name_map[(PREFIX, OLD)] = dev.id


# ── a device renamed in zigbee2mqtt ─────────────────────────────────────────

def test_a_rename_survives_the_restart_its_props_change_causes(
        plugin, make_device, monkeypatch):
    record = _sensor(make_device)
    _route(plugin, record)
    server = _serve(monkeypatch, record)
    plugin._follow_rename_or_move(IEEE, {"friendly_name": NEW}, PREFIX)
    assert server.restart_copies, "the props change should restart the device"
    # The restart runs after the rename, as it did live.
    for start_copy in server.restart_copies:
        plugin.deviceStartComm(start_copy)
    assert record.name == NEW
    assert record.pluginProps["friendly_name"] == NEW


def test_the_name_is_on_the_server_before_the_props_change(
        plugin, make_device, monkeypatch):
    record = _sensor(make_device)
    _route(plugin, record)
    server = _serve(monkeypatch, record)
    plugin._follow_rename_or_move(IEEE, {"friendly_name": NEW}, PREFIX)
    assert [c.name for c in server.restart_copies] == [NEW], (
        "the copy the restart is handed must already carry the new name")


def test_a_start_that_saves_an_old_copy_meanwhile_is_put_right(
        plugin, make_device, monkeypatch):
    # The race the review found: a start reads the device just before the
    # rename and saves just after it. Once the props hold the new name nothing
    # would rename it again, so the plugin looks once more.
    record = _sensor(make_device)
    _route(plugin, record)
    server = _serve(monkeypatch, record)
    early = server.copy()                       # read before the rename
    server.on_props = lambda: early.replaceOnServer()
    plugin._follow_rename_or_move(IEEE, {"friendly_name": NEW}, PREFIX)
    assert record.name == NEW
    assert server.saves == [NEW, OLD, NEW]


def test_a_move_without_a_rename_keeps_the_users_own_name(
        plugin, make_device, monkeypatch):
    record = make_device(7302, "My Own Name", "z2mContactSensor",
                         pluginProps={"friendly_name": "Garage Sensor",
                                      "ieee_address": IEEE,
                                      "mqtt_prefix": PREFIX, "has_contact": True})
    plugin.ieee_map[IEEE] = record.id
    plugin._device_baseline.add(PREFIX)
    server = _serve(monkeypatch, record)
    plugin._follow_rename_or_move(IEEE, {"friendly_name": "Garage Sensor"}, "garage")
    assert record.pluginProps["mqtt_prefix"] == "garage"
    assert record.name == "My Own Name"
    assert server.saves == [], "a move alone saves no name"


def test_a_rename_that_fails_still_moves_the_routing(
        plugin, make_device, monkeypatch, logs):
    record = _sensor(make_device)
    _route(plugin, record)
    server = _serve(monkeypatch, record)
    real_copy = server.copy

    def copy_that_refuses_a_name():
        c = real_copy()

        def refuse():
            raise ValueError("name already used")
        c.replaceOnServer = refuse
        return c

    server.copy = copy_that_refuses_a_name
    plugin._follow_rename_or_move(IEEE, {"friendly_name": NEW}, PREFIX)
    assert record.name == OLD
    assert record.pluginProps["friendly_name"] == NEW
    assert plugin.friendly_name_map.get((PREFIX, NEW)) == record.id
    assert any("Could not rename" in m for m in logs.event_messages)


# ── the sub-type step at a device's start ───────────────────────────────────

def test_a_stale_copy_cannot_put_an_old_name_back(plugin, make_device, monkeypatch):
    record = _sensor(make_device)
    server = _serve(monkeypatch, record)
    stale = server.copy()              # handed out before the rename
    record.name = NEW                  # renamed on the server meanwhile
    plugin._apply_indigo_subtype(stale)
    assert record.name == NEW
    assert server.saves == [NEW], "the sub-type save should go from a fresh copy"


def test_a_server_that_keeps_the_subtype_is_saved_once(plugin, make_device,
                                                       monkeypatch):
    record = _sensor(make_device)
    server = _serve(monkeypatch, record, keeps_subtype=True)
    plugin._apply_indigo_subtype(server.copy())
    plugin._apply_indigo_subtype(server.copy())
    assert record.subType == indigo.kSensorDeviceSubType.DoorWindow
    assert server.saves == [OLD], "a second start has nothing to save"


def test_the_callers_copy_shows_the_subtype_too(plugin, make_device, monkeypatch):
    record = _sensor(make_device)
    server = _serve(monkeypatch, record, keeps_subtype=True)
    handed = server.copy()
    plugin._apply_indigo_subtype(handed)
    assert handed.subType == indigo.kSensorDeviceSubType.DoorWindow


def test_a_device_deleted_before_its_subtype_is_saved_is_left_alone(
        plugin, make_device):
    gone = FakeDevice(id=7399, name="Gone", deviceTypeId="z2mContactSensor")
    plugin._apply_indigo_subtype(gone)      # not in indigo.devices: no error
    assert gone.subType == ""


# ── a group renamed in zigbee2mqtt ──────────────────────────────────────────

def test_a_group_rename_is_on_the_server_before_the_props_change(
        plugin, make_device, monkeypatch):
    record = make_device(7310, "Lounge Lamps", "z2mGroupLight",
                         pluginProps={"friendly_name": "Lounge Lamps",
                                      "mqtt_prefix": PREFIX, "group_id": "10",
                                      "has_brightness": True,
                                      "has_color_temp": True, "has_color": False},
                         states={"onOffState": False, "brightnessLevel": 0})
    plugin.friendly_name_map[(PREFIX, "Lounge Lamps")] = record.id
    server = _serve(monkeypatch, record)
    plugin._process_bridge_groups(
        [{"id": 10, "friendly_name": "Snug Lamps", "description": None,
          "scenes": [], "members": []}], PREFIX)
    assert [c.name for c in server.restart_copies] == ["Snug Lamps"]
    for start_copy in server.restart_copies:
        plugin._apply_indigo_subtype(start_copy)
    assert record.name == "Snug Lamps"
    assert record.pluginProps["friendly_name"] == "Snug Lamps"


def _lounge_group(make_device, dev_id=7311):
    return make_device(dev_id, "Lounge Lamps", "z2mGroupLight",
                       pluginProps={"friendly_name": "Lounge Lamps",
                                    "mqtt_prefix": PREFIX, "group_id": "10",
                                    "has_brightness": True,
                                    "has_color_temp": True, "has_color": False},
                       states={"onOffState": False, "brightnessLevel": 0})


_SNUG = {"id": 10, "friendly_name": "Snug Lamps", "description": None,
         "scenes": [], "members": []}


def test_a_group_start_that_saves_an_old_copy_meanwhile_is_put_right(
        plugin, make_device, monkeypatch):
    record = _lounge_group(make_device)
    plugin.friendly_name_map[(PREFIX, "Lounge Lamps")] = record.id
    server = _serve(monkeypatch, record)
    early = server.copy()
    server.on_props = lambda: early.replaceOnServer()
    plugin._process_bridge_groups([_SNUG], PREFIX)
    assert record.name == "Snug Lamps"


def test_a_group_does_not_take_a_name_another_device_has(
        plugin, make_device, monkeypatch):
    record = _lounge_group(make_device)
    make_device(7312, "Snug Lamps", "z2mRelay", pluginProps={})
    plugin.friendly_name_map[(PREFIX, "Lounge Lamps")] = record.id
    server = _serve(monkeypatch, record)
    plugin._process_bridge_groups([_SNUG], PREFIX)
    assert record.name == "Lounge Lamps"
    assert record.pluginProps["friendly_name"] == "Snug Lamps"
    assert server.saves == []
