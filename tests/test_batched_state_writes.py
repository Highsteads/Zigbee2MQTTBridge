#! /usr/bin/env python
# -*- coding: utf-8 -*-
# Filename:    test_batched_state_writes.py
# Description: One message, one state write. _apply_updates used to send each
#              state on its own, in list order, so a payload reached the server
#              half applied and every message cost one write (and one SQL
#              Logger row) per state. These tests drive real payloads through
#              the real dispatch and pin what the batch must keep:
#              clearErrorState=False, last value wins, a named fallback when
#              the batch call fails, and the order triggers rely on.
# Author:      CliveS & Claude Fable 5.2
# Date:        07-12-2026

import indigo  # stub
import pytest
from indigo_stub import FakeTrigger

HOUSE = "zigbee2mqtt"


def _device(plugin, make_device, dev_id, name, type_id, states=None, **props):
    base = {"friendly_name": name, "mqtt_prefix": HOUSE,
            "ieee_address": f"0x00124b00dead{dev_id:04d}"}
    base.update(props)
    dev = make_device(dev_id, name, type_id, pluginProps=base, states=states or {})
    plugin.friendly_name_map[(HOUSE, name)] = dev.id
    plugin.ieee_map[base["ieee_address"]] = dev.id
    return dev


def _send(plugin, name, payload, retained=False):
    plugin.msg_queue.put((f"{HOUSE}/{name}", payload, retained))
    plugin._drain_queue()


@pytest.fixture(autouse=True)
def _quiet(plugin, monkeypatch):
    """Nothing here is about settings, firmware or the link checks."""
    monkeypatch.setattr(plugin, "_check_setting_drift", lambda *a, **k: None)
    monkeypatch.setattr(plugin, "_mqtt_liveness_check", lambda *a, **k: None)


# ── one write per message ────────────────────────────────────────────────────

@pytest.mark.parametrize("type_id, payload, keys", [
    ("z2mRelay", {"state": "ON", "power": 12.5, "energy": 3.25, "linkquality": 90},
     ["onOffState", "power", "energy", "linkQuality"]),
    ("z2mContactSensor", {"contact": False, "battery": 80, "linkquality": 70},
     ["contact", "onOffState", "battery", "linkQuality"]),
    ("z2mWaterLeakSensor", {"water_leak": True, "battery": 55},
     ["waterLeak", "onOffState", "battery"]),
    ("z2mTemperatureSensor", {"temperature": 19.5, "humidity": 50, "linkquality": 60},
     ["temperature", "humidity", "linkQuality"]),
    ("z2mOccupancySensor", {"presence": True, "illuminance": 12, "linkquality": 80},
     ["presence", "motion", "onOffState", "illuminance", "linkQuality"]),
])
def test_a_message_is_one_state_write(plugin, make_device, type_id, payload, keys):
    dev = _device(plugin, make_device, 8101, "Thing", type_id,
                  SupportsBatteryLevel=True, has_presence=True)
    _send(plugin, "Thing", payload)
    typed = [b for b in dev.batch_writes if "linkQuality" in b[0] or "onOffState" in b[0]
             or "temperature" in b[0]]
    assert typed == [(keys, False)], "one write, in handler order, error state kept"


def test_a_light_told_on_at_level_nought_never_shows_on(plugin, make_device):
    """The fade-to-off shape: the old path wrote on, level 0, then off. The
    last value for a key wins, and only that reaches the server."""
    dev = _device(plugin, make_device, 8102, "Lamp", "z2mLight", onState=False,
                  states={"onOffState": False})
    _send(plugin, "Lamp", {"state": "ON", "brightness": 0})
    on_off = [v for k, v, _ui in dev.state_writes if k == "onOffState"]
    assert on_off == [False], "never on, not even for a moment"
    assert dev.batch_writes[0] == (["onOffState", "brightnessLevel"], False)


def test_the_last_value_and_its_display_text_win(plugin, make_device):
    dev = make_device(8103, "Any", "z2mSensor")
    plugin._apply_updates(dev, [("a", 1, "one"), ("b", 2), ("a", 3)])
    assert dev.batch_writes == [(["a", "b"], False)]
    assert dev.state_writes == [("a", 3, None), ("b", 2, None)]
    dev.state_writes.clear()
    plugin._apply_updates(dev, [("a", 1), ("a", 4, "four")])
    assert dev.state_writes == [("a", 4, "four")]


def test_nothing_to_write_is_no_server_call(plugin, make_device):
    dev = _device(plugin, make_device, 8104, "Quiet", "z2mContactSensor")
    plugin._apply_updates(dev, [])
    assert dev.batch_writes == [] and dev.state_writes == []


# ── clearErrorState=False rides on the batch ─────────────────────────────────

@pytest.mark.parametrize("type_id, payload", [
    ("z2mLight", {"state": "ON", "brightness": 200, "linkquality": 50}),
    ("z2mRelay", {"state": "OFF", "power": 0}),
    ("z2mContactSensor", {"contact": True}),
    ("z2mOccupancySensor", {"occupancy": False}),
    ("z2mSensor", {"temperature": 20.1, "smoke": False}),
    ("z2mWaterLeakSensor", {"water_leak": False}),
    ("z2mTemperatureSensor", {"temperature": 20.1}),
    ("z2mRepeater", {"linkquality": 99}),
    ("z2mButton", {"action": "single", "battery": 90}),
    ("z2mCover", {"state": "OPEN", "position": 100}),
    ("z2mLock", {"lock_state": "locked"}),
    ("z2mThermostat", {"local_temperature": 19.0, "running_state": "idle"}),
])
def test_a_routine_message_never_clears_offline(plugin, make_device, type_id, payload):
    """DESIGN point 21: a retained replay or a cached republish must not wipe
    the "offline" error. Every write of every type, static and dynamic, goes
    with clearErrorState=False, and the stub clears the error as Indigo does
    when a write forgets it."""
    dev = _device(plugin, make_device, 8105, "Marked", type_id, has_pir=True,
                  SupportsBatteryLevel=True)
    dev.errorState = "offline"
    extra = dict(payload, some_new_field=7, another="text")
    _send(plugin, "Marked", extra)
    assert dev.batch_writes, "the message did write"
    assert all(clear is False for _keys, clear in dev.batch_writes)
    assert dev.errorState == "offline"


def test_a_secondarys_reading_does_not_clear_its_error(plugin, make_device):
    parent = _device(plugin, make_device, 8106, "Room Sensor", "z2mOccupancySensor",
                     z2msec_temperature=True, z2msec_temperature_id="8107")
    child = make_device(8107, "Room Sensor [Temperature]", "z2mTemperatureSecondary",
                        pluginProps={"primary_device_id": str(parent.id),
                                     "SupportsSensorValue": True})
    child.errorState = "offline"
    _send(plugin, "Room Sensor", {"temperature": 21.3})
    assert child.states["temperature"] == 21.3 and child.states["sensorValue"] == 21.3
    assert all(clear is False for _keys, clear in child.batch_writes)
    assert child.errorState == "offline"


# ── when the batch call itself fails ─────────────────────────────────────────

def test_a_failed_batch_falls_back_and_names_the_bad_state_once(plugin, make_device, logs):
    dev = _device(plugin, make_device, 8108, "Strict", "z2mContactSensor")
    dev.static_state_keys = ["contact", "linkQuality"]
    dev.strict_states = True          # "battery" is not declared: Indigo refuses it
    for _ in range(3):
        _send(plugin, "Strict", {"contact": False, "battery": 80, "linkquality": 70})
    assert dev.states["contact"] is False and dev.states["onOffState"] is True
    assert dev.states["linkQuality"] == 70, "the states after the bad one still land"
    warned = [m for m in logs.at("WARNING") if "could not update state" in m]
    assert len(warned) == 1 and "'battery'" in warned[0]


def test_the_fallback_keeps_the_error_state_too(plugin, make_device):
    dev = make_device(8109, "Old Stub", "z2mSensor")
    dev.errorState = "offline"

    def refuse(updates, **_kw):
        raise RuntimeError("no batch call here")

    dev.updateStatesOnServer = refuse
    plugin._apply_updates(dev, [("temperature", 20.0, "20.0 C"), ("humidity", 40.0)])
    assert dev.states["temperature"] == 20.0 and dev.states["humidity"] == 40.0
    assert dev.errorState == "offline"


# ── the native mirrors still follow ──────────────────────────────────────────

def test_battery_and_energy_mirrors_read_the_collapsed_values(plugin, make_device):
    plug = _device(plugin, make_device, 8110, "Plug", "z2mRelay",
                   SupportsEnergyMeterCurPower=True, SupportsEnergyMeter=True)
    _send(plugin, "Plug", {"state": "ON", "power": 41.5, "energy": 7.125})
    assert plug.states["curEnergyLevel"] == 41.5
    assert plug.states["accumEnergyTotal"] == 7.125
    door = _device(plugin, make_device, 8111, "Door", "z2mContactSensor",
                   SupportsBatteryLevel=True)
    _send(plugin, "Door", {"contact": True, "battery": 64})
    assert door.states["batteryLevel"] == 64


# ── order: states first, then the trigger ────────────────────────────────────

def test_a_buttons_states_are_on_the_server_before_its_trigger_runs(
        plugin, make_device, monkeypatch):
    """A Button Pressed trigger's script reads lastAction and pressCount: the
    press's own states must already be there when it runs, in one write."""
    dev = _device(plugin, make_device, 8112, "Remote", "z2mButton",
                  states={"pressCount": 4})
    trigger = FakeTrigger(1, "buttonPressed")
    trigger.pluginProps = {"deviceId": str(dev.id), "action": "any"}
    plugin.triggerStartProcessing(trigger)
    seen = []
    monkeypatch.setattr(
        indigo.trigger, "execute",
        lambda t: seen.append((dev.states.get("lastAction"), dev.states.get("pressCount"),
                               len(dev.batch_writes))))
    _send(plugin, "Remote", {"action": "double", "linkquality": 40})
    assert seen == [("double", 5, 1)], "written once, before the trigger"


def test_announce_states_ride_with_last_event_before_the_trigger(
        plugin, make_device, monkeypatch):
    """The coordinator's announce states go in the same write as lastEvent*,
    and that write is done before the announce trigger runs. Driven through
    the queue, as a live bridge/event arrives."""
    coord = make_device(8113, "Bridge", "z2mCoordinator",
                        pluginProps={"mqtt_prefix": HOUSE},
                        states={"lastEvent": "", "lastEventDevice": "", "lastEventTime": "",
                                "lastUpdate": "", "status": "online",
                                "lastAnnounceDevice": "", "lastAnnounceTime": "",
                                "recentAnnounces": ""})
    plugin.coordinator_map[HOUSE] = coord.id
    _device(plugin, make_device, 8114, "Hall Lamp", "z2mLight",
            states={"onOffState": True, "availability": "online"}, onState=True)
    trigger = FakeTrigger(2, "deviceAnnounced")
    plugin.triggerStartProcessing(trigger)
    seen = []
    monkeypatch.setattr(
        indigo.trigger, "execute",
        lambda t: seen.append((coord.states["lastEvent"], coord.states["lastEventDevice"],
                               coord.states["lastAnnounceDevice"],
                               bool(coord.states["recentAnnounces"]))))
    plugin.msg_queue.put((f"{HOUSE}/bridge/event",
                          {"type": "device_announce",
                           "data": {"friendly_name": "Hall Lamp"}}, False))
    plugin._drain_queue()
    assert len(seen) == 1 and seen[0][1:] == ("Hall Lamp", "Hall Lamp", True)
    assert seen[0][0], "lastEvent was written first"
    together = [keys for keys, _clear in coord.batch_writes if "lastEvent" in keys]
    assert len(together) == 1
    assert {"lastEventDevice", "lastEventTime", "lastAnnounceDevice",
            "lastAnnounceTime", "recentAnnounces"} <= set(together[0])
