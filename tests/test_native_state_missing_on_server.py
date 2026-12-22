#! /usr/bin/env python
# -*- coding: utf-8 -*-
# Filename:    test_native_state_missing_on_server.py
# Description: A native state the device does not have is never written.
#              A server that never gives a device Indigo's native batteryLevel
#              (seen when the plugin turned SupportsBatteryLevel on after the
#              device was made) answered every battery write with
#              a server-side Error, about one a minute for a new motion sensor
#              (08-12-2026). The plugin now reads the device afresh once and,
#              when the state is still missing, leaves the write out and says
#              so once, in its debug log only. Each test here fails on the
#              2.24.1 code, which wrote the state regardless.
# Author:      CliveS & Claude Opus 5.5
# Date:        08-12-2026
# Version:     1.0

import indigo


def _bare_server_device(make_device, id, name, type_id, **props):
    """A device on a server that never adds native states."""
    dev = make_device(id, name, type_id, pluginProps=dict({"friendly_name": name}, **props))
    dev.server_adds_native_states = False
    for key in ("batteryLevel", "curEnergyLevel", "accumEnergyTotal"):
        dev.states.pop(key, None)
    return dev


def _native_writes(dev, key):
    return [w for w in dev.state_writes if w[0] == key]


def test_battery_is_not_written_when_the_server_never_adds_it(plugin, make_device, logs):
    dev = _bare_server_device(make_device, 9301, "Motion Sensor", "z2mOccupancySensor",
                     SupportsBatteryLevel=True)
    for pct in (100, 99, 98):
        plugin._apply_updates(dev, [("battery", pct)])
    assert dev.states.get("battery") == 98, "the plugin's own battery state is still written"
    assert _native_writes(dev, "batteryLevel") == [], "no write reaches a state the device lacks"
    assert "batteryLevel" not in dev.states
    assert not [m for lvl, m in logs.event if lvl in ("WARNING", "ERROR")]


def test_first_report_after_enabling_is_left_out_too(plugin, make_device, logs):
    dev = _bare_server_device(make_device, 9302, "Door Sensor", "z2mContactSensor")
    plugin._apply_updates(dev, [("battery", 64)])
    assert dev.pluginProps.get("SupportsBatteryLevel") is True
    assert _native_writes(dev, "batteryLevel") == []
    assert not [m for lvl, m in logs.event if lvl in ("WARNING", "ERROR")]


def test_the_debug_line_is_said_once_per_device(plugin, make_device, logs):
    plugin.debug = True
    dev = _bare_server_device(make_device, 9303, "Leak Sensor", "z2mWaterLeakSensor",
                     SupportsBatteryLevel=True)
    for pct in (90, 89, 88, 87):
        plugin._apply_updates(dev, [("battery", pct)])
    said = [m for _lvl, m in logs.event if "no native 'batteryLevel'" in m]
    assert len(said) == 1, said
    assert all(lvl not in ("WARNING", "ERROR") for lvl, _m in logs.event)


def test_energy_is_not_written_when_the_server_never_adds_it(plugin, make_device, logs):
    dev = _bare_server_device(make_device, 9304, "Plug", "z2mRelay",
                     SupportsEnergyMeterCurPower=True, SupportsEnergyMeter=True)
    plugin._apply_updates(dev, [("power", 41.5), ("energy", 7.125)])
    assert _native_writes(dev, "curEnergyLevel") == []
    assert _native_writes(dev, "accumEnergyTotal") == []
    assert not [m for lvl, m in logs.event if lvl in ("WARNING", "ERROR")]


def test_a_state_that_appears_on_the_fresh_read_is_written(plugin, make_device):
    from indigo_stub import FakeDevice
    stale = make_device(9305, "Sensor", "z2mSensor",
                        pluginProps={"friendly_name": "Sensor", "SupportsBatteryLevel": True})
    stale.states.pop("batteryLevel", None)      # this copy is out of date ...
    fresh = FakeDevice(id=9305, name="Sensor", deviceTypeId="z2mSensor",
                       pluginProps={"friendly_name": "Sensor", "SupportsBatteryLevel": True})
    indigo.devices.add(fresh)                   # ... the server's has the state
    plugin._apply_updates(stale, [("battery", 55)])
    assert fresh.states.get("batteryLevel") == 55
    assert _native_writes(stale, "batteryLevel") == []


def test_indigo_still_gets_the_native_battery(plugin, make_device):
    dev = make_device(9306, "Hall Sensor", "z2mSensor",
                      pluginProps={"friendly_name": "Hall Sensor"})
    plugin._apply_updates(dev, [("battery", 87)])
    plugin._apply_updates(dev, [("battery", 86)])
    assert dev.states.get("batteryLevel") == 86


# ── a feature named "preset" is not a reset (v2.25.0) ────────────────────────

def test_preset_is_not_a_risky_name():
    import z2m_set_feature
    assert not z2m_set_feature.is_risky({"property": "preset", "name": "preset"})
    assert not z2m_set_feature.is_risky({"property": "preset_mode"})


def test_real_reset_names_are_still_risky():
    import z2m_set_feature
    for name in ("reset", "factory_reset", "soft reset", "resetEnergy", "restart_device"):
        assert z2m_set_feature.is_risky({"property": name}), name
