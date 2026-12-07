#! /usr/bin/env python
# -*- coding: utf-8 -*-
# Filename:    test_props_fresh_read.py
# Description: Every props writer on the message path reads the SERVER's copy
#              under props_lock, changes only its own keys, and writes back.
#              They used to copy the props of the device object fetched when
#              the message began, so a write made since (the menu's capability
#              refresh, a dialog save, an earlier step of the same message)
#              was put back as it had been. In these tests the plugin is
#              handed a stale object that is NOT the one in the registry,
#              which is what a plugin holds in real Indigo.
# Author:      CliveS & Claude Fable 5.2
# Date:        07-12-2026

import threading

import indigo  # stub
import pytest
from indigo_stub import DeviceShim, FakeDevice

HOUSE = "zigbee2mqtt"
IEEE  = "0x00124b00dead8701"


@pytest.fixture(autouse=True)
def _world(plugin, monkeypatch):
    monkeypatch.setattr(indigo, "device", DeviceShim(indigo.devices), raising=False)


def _server_and_snapshot(make_device, type_id, server_props, snapshot_props, states=None):
    """The registry's device, and an older object for the same id."""
    base = {"friendly_name": "Thing", "mqtt_prefix": HOUSE, "ieee_address": IEEE}
    server = make_device(8701, "Thing", type_id, pluginProps={**base, **server_props},
                         states=dict(states or {}))
    stale = FakeDevice(id=8701, name="Thing", deviceTypeId=type_id,
                       pluginProps={**base, **snapshot_props}, states=dict(states or {}))
    return server, stale


def test_rewrite_props_starts_from_the_servers_copy(plugin, make_device):
    server, stale = _server_and_snapshot(
        make_device, "z2mLight", {"has_color": True, "saved_since": "yes"}, {})
    written = plugin._rewrite_props(stale, lambda p: p.update(mine=1))
    assert server.pluginProps["saved_since"] == "yes"
    assert server.pluginProps["has_color"] is True
    assert server.pluginProps["mine"] == 1 and written["mine"] == 1


def test_rewrite_props_holds_the_props_lock_for_the_whole_read_and_write(
        plugin, make_device):
    """Asked from another thread, as the menu's refresh would be."""
    server, stale = _server_and_snapshot(make_device, "z2mLight", {}, {})
    seen = []

    def free_for_another_thread():
        got = []

        def ask():
            got.append(plugin.props_lock.acquire(blocking=False))
            if got[-1]:
                plugin.props_lock.release()

        worker = threading.Thread(target=ask)
        worker.start()
        worker.join()
        return got[0]

    real = server.replacePluginPropsOnServer

    def replace(props):
        seen.append(free_for_another_thread())
        real(props)

    server.replacePluginPropsOnServer = replace
    plugin._rewrite_props(stale, lambda p: seen.append(free_for_another_thread()))
    assert seen == [False, False], "held at the change and at the write"
    assert free_for_another_thread() is True, "and let go afterwards"


def test_a_device_that_has_gone_is_written_as_handed_over(plugin):
    orphan = FakeDevice(id=8799, name="Gone", deviceTypeId="z2mLight",
                        pluginProps={"a": 1})
    plugin._rewrite_props(orphan, lambda p: p.update(b=2))
    assert dict(orphan.pluginProps) == {"a": 1, "b": 2}


def test_a_new_dynamic_field_does_not_undo_a_props_write_made_meanwhile(
        plugin, make_device):
    server, stale = _server_and_snapshot(
        make_device, "z2mSensor", {"has_battery": True, "capability_note": "refreshed"},
        {"has_battery": False})
    plugin._capture_raw_fields(stale, {"some_new_reading": 4.5})
    assert server.pluginProps["has_battery"] is True
    assert server.pluginProps["capability_note"] == "refreshed"
    assert "someNewReading" in server.pluginProps["seenDynamicKeys"]


def test_a_dynamic_key_recorded_since_the_snapshot_is_kept(plugin, make_device):
    server, stale = _server_and_snapshot(
        make_device, "z2mSensor", {"seenDynamicKeys": "alreadyThere",
                                   "dynamicKeyTypes": "alreadyThere:real"}, {})
    plugin._capture_raw_fields(stale, {"some_new_reading": 4.5})
    seen = server.pluginProps["seenDynamicKeys"]
    assert "alreadyThere" in seen and "someNewReading" in seen, \
        "a key recorded since the snapshot is kept"


def test_forgetting_a_secondary_keeps_what_else_changed(plugin, make_device):
    server, stale = _server_and_snapshot(
        make_device, "z2mOccupancySensor",
        {"z2msec_temperature": True, "z2msec_temperature_id": "424242",
         "z2msec_humidity": True, "z2msec_humidity_id": "515151"},
        {"z2msec_temperature": True, "z2msec_temperature_id": "424242"})
    assert plugin._live_secondary(stale, "temperature") is None     # 424242 is gone
    assert "z2msec_temperature_id" not in server.pluginProps
    assert server.pluginProps["z2msec_humidity_id"] == "515151", \
        "the pointer saved since the snapshot is not wiped"


def test_creating_a_secondary_keeps_what_else_changed(plugin, make_device):
    server, stale = _server_and_snapshot(
        make_device, "z2mOccupancySensor", {"saved_since": "yes"}, {})
    plugin._create_secondary(stale, "temperature")
    assert server.pluginProps["saved_since"] == "yes"
    assert server.pluginProps["z2msec_temperature"] is True
    assert int(server.pluginProps["z2msec_temperature_id"]) in indigo.devices


# ── turning a native property on (P2 audit N6) ───────────────────────────────

def test_enabling_a_native_property_keeps_what_else_changed(plugin, make_device):
    server, stale = _server_and_snapshot(
        make_device, "z2mLock", {"saved_since": "yes"}, {})
    assert plugin._enable_native_prop(stale, "IsLockSubType") is True
    assert server.pluginProps["IsLockSubType"] is True
    assert server.pluginProps["saved_since"] == "yes"


def test_a_property_the_server_already_has_is_not_a_first_enable(plugin, make_device):
    server, stale = _server_and_snapshot(
        make_device, "z2mLock", {"IsLockSubType": True, "saved_since": "yes"}, {})
    assert plugin._enable_native_prop(stale, "IsLockSubType") is False
    assert server.pluginProps["saved_since"] == "yes"


def test_a_property_already_on_writes_nothing(plugin, make_device):
    server, _ = _server_and_snapshot(make_device, "z2mLock", {"IsLockSubType": True}, {})
    server.replacePluginPropsOnServer = lambda props: pytest.fail("no write needed")
    assert plugin._enable_native_prop(server, "IsLockSubType") is False
