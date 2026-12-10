#! /usr/bin/env python
# -*- coding: utf-8 -*-
# Filename:    test_change_device_type.py
# Description: Change Device Type: one of the plugin's Zigbee devices is given
#              a different Indigo type in place, only when a user asks, only
#              to a type its features fit, with the triggers that would stop
#              named first. The device keeps its id, name, folder and props,
#              and nothing is sent to zigbee2mqtt or the device.
# Author:      CliveS & Claude Fable 5.2
# Date:        08-12-2026
# Version:     1.0
"""What is and is not modelled. indigo.device.changeDeviceTypeId is the stub's
(tests/indigo_stub.py): what real Indigo, or Woad, does to a device's states
when its type changes has not been measured, so the tests that turn on it run
under both of the stub's models. indigo.triggers.iter("indigo.devStateChange")
and a trigger's deviceId and stateSelector follow Indigo's object model
documents. The exposes are in zigbee2mqtt's documented shape. Addresses and
names are made up."""

import ast
import time
import xml.etree.ElementTree as ET
from pathlib import Path

import indigo  # stub
import pytest
from indigo_stub import DeviceShim, FakeStateTrigger, FakeTrigger

import z2m_change_type as ct

HOUSE  = "zigbee2mqtt"
SENSOR = "0x00124b00deadbe51"
PLUG   = "0x00124b00deadbe52"
BULB   = "0x00124b00deadbe53"
LOCK   = "0x00124b00deadbe54"
BUNDLE = (Path(__file__).resolve().parent.parent / "Zigbee2MQTTBridge.indigoPlugin"
          / "Contents" / "Server Plugin")

LINK = {"name": "linkquality", "property": "linkquality", "type": "numeric", "access": 1}
PRESENCE = [
    {"name": "presence", "property": "presence", "type": "binary", "access": 1,
     "value_on": True, "value_off": False},
    {"name": "action", "property": "action", "type": "enum", "access": 1,
     "values": ["region_1_enter", "region_1_leave"]},
    {"name": "temperature", "property": "temperature", "type": "numeric", "access": 1},
    LINK]
SWITCH = [
    {"type": "switch", "features": [
        {"name": "state", "property": "state", "type": "binary", "access": 7,
         "value_on": "ON", "value_off": "OFF"}]},
    {"name": "power", "property": "power", "type": "numeric", "access": 1},
    LINK]
LIGHT = [
    {"type": "light", "features": [
        {"name": "state", "property": "state", "type": "binary", "access": 7,
         "value_on": "ON", "value_off": "OFF"},
        {"name": "brightness", "property": "brightness", "type": "numeric", "access": 7},
        {"name": "color_temp", "property": "color_temp", "type": "numeric", "access": 7}]},
    LINK]
DOOR_LOCK = [
    {"type": "lock", "features": [
        {"name": "state", "property": "state", "type": "binary", "access": 7,
         "value_on": "LOCK", "value_off": "UNLOCK"}]},
    {"name": "battery", "property": "battery", "type": "numeric", "access": 1},
    LINK]
VALVE = [
    {"type": "climate", "features": [
        {"name": "occupied_heating_setpoint", "property": "occupied_heating_setpoint",
         "type": "numeric", "access": 7},
        {"name": "local_temperature", "property": "local_temperature",
         "type": "numeric", "access": 1},
        {"name": "position", "property": "position", "type": "numeric", "access": 7}]},
    LINK]
BLIND = [
    {"type": "cover", "features": [
        {"name": "state", "property": "state", "type": "enum", "access": 7,
         "values": ["OPEN", "CLOSE", "STOP"]},
        {"name": "position", "property": "position", "type": "numeric", "access": 7}]},
    LINK]
REMOTE = [
    {"name": "action", "property": "action", "type": "enum", "access": 1,
     "values": ["single", "double"]},
    {"name": "brightness", "property": "brightness", "type": "numeric", "access": 1},
    {"name": "battery", "property": "battery", "type": "numeric", "access": 1}, LINK]


def _entry(ieee, fname, exposes, kind="EndDevice", **more):
    entry = {"ieee_address": ieee, "friendly_name": fname, "type": kind,
             "_mqtt_prefix": HOUSE, "interview_completed": True,
             "interview_state": "SUCCESSFUL", "power_source": "Battery",
             "definition": {"model": "MADE-UP-1", "vendor": "Made Up",
                            "exposes": exposes}}
    entry.update(more)
    return entry


class House:
    def __init__(self, plugin, make_device, monkeypatch):
        self.plugin = plugin
        self.out = []
        monkeypatch.setattr(plugin, "_publish", lambda t, p: self.out.append((t, p)) or True)
        monkeypatch.setattr(plugin, "_mqtt_liveness_check", lambda *a, **k: None)
        indigo.trigger.reset()
        self.make_device = make_device
        self.sensor = self.add(8501, "Den Presence", "z2mSensor", SENSOR, PRESENCE,
                               props={"has_occupancy": True, "has_temperature": True,
                                      "seenDynamicKeys": "action",
                                      "z2mset_motion_sensitivity": "high",
                                      "z2mrep_held": "[]", "power_source": "Battery"},
                               states={"motion": True, "onOffState": True,
                                       "contact": False, "temperature": 21.5,
                                       "temperature.ui": "21.5 C", "linkQuality": 80,
                                       "action": "region_1_enter"},
                               folderId=77)
        self.plug = self.add(8502, "Hall Plug", "z2mRelay", PLUG, SWITCH, kind="Router",
                             props={"has_power": True,
                                    "power_source": "Mains (single phase)"},
                             states={"onOffState": True, "power": 12.0})
        self.bulb = self.add(8503, "Desk Bulb", "z2mLight", BULB, LIGHT, kind="Router",
                             props={"has_brightness": True, "has_color_temp": True,
                                    "has_color": False, "SupportsColor": True,
                                    "SupportsWhiteTemperature": True},
                             states={"onOffState": True, "brightnessLevel": 40})

    def add(self, dev_id, name, type_id, ieee, exposes, kind="EndDevice", props=None,
            states=None, folderId=0):
        plugin_props = {"friendly_name": name, "ieee_address": ieee, "mqtt_prefix": HOUSE,
                        "vendor": "Made Up", "model": "MADE-UP-1"}
        plugin_props.update(props or {})
        dev = self.make_device(dev_id, name, type_id, pluginProps=plugin_props,
                               states=dict(states or {}), folderId=folderId)
        self.plugin.ieee_map[ieee] = dev.id
        self.plugin.friendly_name_map[(HOUSE, name)] = dev.id
        self.plugin.bridge_devices[ieee] = _entry(ieee, name, exposes, kind)
        return dev

    def change(self, dev, new_type, understand=False):
        return self.plugin.menu_change_device_type(
            {"targetDevice": str(dev.id), "newType": new_type, "understand": understand})

    def hears(self, dev, payload, retained=False):
        self.plugin.msg_queue.put((f"{HOUSE}/{dev.name}", payload, retained))
        self.plugin._drain_queue()


@pytest.fixture
def house(plugin, make_device, monkeypatch):
    monkeypatch.setattr(indigo, "device", DeviceShim(indigo.devices), raising=False)
    return House(plugin, make_device, monkeypatch)


@pytest.fixture(params=["states left as they were", "new states appear at zero"])
def either_model(request, house):
    """The two ways the stub models a type change (see the stub)."""
    indigo.device.type_change_adds_states = request.param.startswith("new")
    return house


# ── The table of types ───────────────────────────────────────────────────────

def test_the_table_of_types_is_what_devices_xml_declares():
    declared = {d.get("id"): (d.findtext("Name"), d.get("type"))
                for d in ET.parse(BUNDLE / "Devices.xml").getroot().iter("Device")}
    for type_id, name, indigo_class, _controls in ct.TYPES:
        assert declared[type_id] == (name, indigo_class)
    left_out = set(declared) - set(ct.TYPE_NAMES)
    assert left_out == {"z2mCoordinator", "z2mTemperatureSecondary",
                        "z2mHumiditySecondary", "z2mIlluminanceSecondary",
                        "z2mPressureSecondary", "z2mRelayChannel", "z2mLightChannel",
                        "z2mGroupLight",
                        "z2mGroupRelay"}, "only radios can change type"


@pytest.mark.parametrize("exposes, router, fits", [
    (PRESENCE, False, ["z2mButton", "z2mOccupancySensor", "z2mTemperatureSensor",
                       "z2mSensor"]),
    (SWITCH, True, ["z2mRelay", "z2mSensor", "z2mRepeater"]),
    (LIGHT, False, ["z2mLight", "z2mRelay", "z2mSensor"]),
    (DOOR_LOCK, False, ["z2mLock", "z2mSensor"]),
    (VALVE, False, ["z2mThermostat", "z2mSensor"]),
    (BLIND, False, ["z2mCover", "z2mSensor"]),
    (REMOTE, False, ["z2mButton", "z2mSensor"]),
    ([LINK], True, ["z2mSensor", "z2mRepeater"]),
    ([], False, ["z2mSensor"]),
    (None, False, ["z2mSensor"]),
    ([None, 7, "x", {"name": "contact", "type": "binary"}], False,
     ["z2mContactSensor", "z2mSensor"]),
    ([{"name": "water_leak", "type": "binary", "access": 1}], False,
     ["z2mWaterLeakSensor", "z2mSensor"]),
])
def test_only_the_types_the_features_fit_are_offered(exposes, router, fits):
    assert ct.types_that_fit(exposes, router=router) == fits


CONTACT = {"name": "contact", "property": "contact", "type": "binary", "access": 1}


@pytest.mark.parametrize("odd", [
    {"name": "contact", "property": "contact", "type": "binary", "access": "1"},
    {"name": "contact", "property": "contact", "type": "binary", "access": True},
    {"name": ["contact"], "property": "contact", "type": "binary", "access": 1},
    {"name": {"contact": 1}, "property": "contact", "type": "binary", "access": 1},
    {"name": "contact", "property": "contact", "type": ["binary"], "access": 1},
    {"name": "contact", "property": ["contact"], "type": "binary", "access": 1},
    {"type": ["switch"], "features": [
        {"name": "state", "property": "state", "type": "binary", "access": 7}]},
    {"type": "switch", "features": 7},
    {"type": "switch", "features": {"name": "state"}},
    ["contact"], "contact", 7, None,
])
def test_a_feature_out_of_zigbee2mqtts_shape_counts_as_absent(odd):
    """zigbee2mqtt does not send these. One that came would stop nothing."""
    assert ct.types_that_fit([odd, LINK]) == ["z2mSensor"]
    assert ct.types_that_fit([odd, CONTACT, LINK]) == ["z2mContactSensor", "z2mSensor"]
    assert ct.types_that_fit([{"type": "light", "features": [odd]}, LINK]) \
        == ["z2mLight", "z2mSensor"]


@pytest.mark.parametrize("exposes", [None, "light", 7, {"type": "light"}])
def test_exposes_that_are_not_a_list_fit_only_the_generic_sensor(exposes):
    assert ct.types_that_fit(exposes) == ["z2mSensor"]


def test_the_window_reads_a_device_with_a_feature_out_of_shape(house, logs):
    before = house.plugin.list_types_that_fit(valuesDict={"targetDevice": "8501"})
    house.plugin.bridge_devices[SENSOR]["definition"]["exposes"] = PRESENCE + [
        {"name": ["odd"], "property": "odd", "type": "binary", "access": "1"}]
    assert house.plugin.list_types_that_fit(valuesDict={"targetDevice": "8501"}) == before
    errors = indigo.Dict()
    house.plugin._check_type_change(house.sensor, "z2mOccupancySensor", False, errors)
    assert dict(errors) == {}
    assert house.change(house.sensor, "z2mOccupancySensor") is True
    assert indigo.devices[8501].deviceTypeId == "z2mOccupancySensor"
    assert logs.at("ERROR") == [], "the set-up after the change finished"
    assert indigo.devices[8501].pluginProps["has_presence"] is True
    assert house.out == []


def test_a_lock_is_never_offered_as_a_relay_and_a_remote_never_as_a_light():
    assert "z2mRelay" not in ct.types_that_fit(DOOR_LOCK)
    assert "z2mLight" not in ct.types_that_fit(REMOTE)      # brightness is read-only
    assert "z2mCover" not in ct.types_that_fit(VALVE)       # a valve is not a blind


# ── What the dialog shows ────────────────────────────────────────────────────

def test_the_dialog_lists_the_fitting_types_without_the_one_it_has(house):
    rows = house.plugin.list_types_that_fit(
        valuesDict={"targetDevice": str(house.sensor.id)})
    assert rows == [("z2mButton", "Z2M Button / Scene"),
                    ("z2mOccupancySensor", "Z2M Occupancy Sensor - what its features "
                                           "suggest"),
                    ("z2mTemperatureSensor", "Z2M Temperature Sensor")]
    assert house.plugin.list_types_that_fit(targetId=house.plug.id) == [
        ("z2mSensor", "Z2M Sensor"), ("z2mRepeater", "Z2M Repeater")]
    assert house.plugin.list_types_that_fit() == [("none", "-- choose a device --")]


def test_the_dialog_says_why_when_the_features_cannot_be_read(house):
    plugin = house.plugin
    values = {"targetDevice": str(house.sensor.id)}
    plugin.bridge_devices[SENSOR]["interview_state"] = "FAILED"
    assert plugin.list_types_that_fit(valuesDict=values) == [
        ("none", "-- zigbee2mqtt has not finished interviewing it --")]
    plugin.bridge_devices[SENSOR] = _entry(SENSOR, "Den Presence", None)
    plugin.bridge_devices[SENSOR]["definition"] = {"model": "X", "exposes": "none"}
    assert plugin.list_types_that_fit(valuesDict=values) == [
        ("none", "-- zigbee2mqtt lists no features for it --")]
    plugin.bridge_devices.pop(SENSOR)
    assert "does not hold it yet" in plugin.list_types_that_fit(valuesDict=values)[0][1]


def test_picking_another_device_clears_a_type_that_does_not_fit_it(house):
    plugin = house.plugin
    values = {"targetDevice": str(house.plug.id), "newType": "z2mOccupancySensor"}
    assert plugin.change_type_choice_changed(values)["newType"] == "none"
    values = {"targetDevice": str(house.sensor.id), "newType": "z2mOccupancySensor"}
    assert plugin.change_type_choice_changed(values)["newType"] == "z2mOccupancySensor"
    assert plugin.change_type_choice_changed(None) is None


def _triggers(house):
    indigo.triggers.add(FakeStateTrigger(41, "Door alert", house.sensor.id, "contact"))
    indigo.triggers.add(FakeStateTrigger(42, "Lights on", house.sensor.id, "onOffState"))
    indigo.triggers.add(FakeStateTrigger(43, "Region one", house.sensor.id,
                                         "action.region_1_enter"))
    indigo.triggers.add(FakeStateTrigger(44, "Other door", house.plug.id, "contact"))
    indigo.triggers.add(FakeStateTrigger(45, "Warm room", house.sensor.id, "temperature"))
    indigo.triggers.add(FakeStateTrigger(46, "Any change", house.sensor.id, ""))
    indigo.triggers.add(FakeStateTrigger(47, "Smoke", house.sensor.id, "smoke"))


def test_the_dialog_lists_the_triggers_that_would_stop(house):
    _triggers(house)
    values = {"targetDevice": str(house.sensor.id), "newType": "z2mOccupancySensor"}
    assert house.plugin.list_change_type_triggers(valuesDict=values) == [
        ("41", "Door alert - watches contact"), ("47", "Smoke - watches smoke")]
    assert indigo.triggers.asked == ["indigo.devStateChange"]
    values["newType"] = "z2mTemperatureSensor"
    assert house.plugin.list_change_type_triggers(valuesDict=values) == [
        ("41", "Door alert - watches contact"), ("47", "Smoke - watches smoke")]
    values["newType"] = "none"
    assert house.plugin.list_change_type_triggers(valuesDict=values) == [
        ("none", "-- choose a device and a new type --")]


def test_the_dialog_says_when_no_trigger_would_stop_or_none_can_be_read(house):
    values = {"targetDevice": str(house.sensor.id), "newType": "z2mOccupancySensor"}
    assert house.plugin.list_change_type_triggers(valuesDict=values) == [
        ("none", "-- no trigger watches a state the new type lacks --")]
    indigo.triggers.refuse = RuntimeError("not supported here")
    row = house.plugin.list_change_type_triggers(valuesDict=values)[0][1]
    assert row == ("-- the triggers could not be read: Indigo would not list them "
                   "(not supported here) --")


# ── The change ───────────────────────────────────────────────────────────────

def test_the_device_keeps_its_id_name_folder_and_settings(either_model, logs):
    house = either_model
    before = dict(house.sensor.pluginProps)
    assert house.change(house.sensor, "z2mOccupancySensor") is True
    dev = indigo.devices[8501]
    assert dev is house.sensor and dev.deviceTypeId == "z2mOccupancySensor"
    assert (dev.id, dev.name, dev.folderId) == (8501, "Den Presence", 77)
    props = dict(dev.pluginProps)
    for key in ("friendly_name", "ieee_address", "mqtt_prefix", "vendor", "model",
                "power_source", "seenDynamicKeys", "z2mset_motion_sensitivity",
                "z2mrep_held"):
        assert props[key] == before[key], key
    assert props["type_chosen"] is True
    assert props["has_presence"] is True and props["has_temperature"] is True
    assert "has_occupancy" not in props, "a flag only the old type had is gone"
    assert dev.subType == indigo.kSensorDeviceSubType.Motion
    assert dev.state_list_refreshes >= 1
    assert indigo.device.type_changes == [(8501, "z2mSensor", "z2mOccupancySensor")]
    assert house.out == [], "nothing is sent to zigbee2mqtt or the device"
    assert indigo.trigger.executed == []
    assert logs.at("WARNING") == [] and logs.at("ERROR") == []
    said = [m for m in logs.event_messages if "changed from" in m]
    assert said == [
        "Den Presence: changed from Z2M Sensor to Z2M Occupancy Sensor. Its id, name, "
        "folder, zigbee2mqtt name and settings are kept, nothing was sent to the "
        "device, and its readings fill in as the device reports."]


def test_what_the_device_last_said_is_shown_on_the_new_type(either_model, logs):
    house = either_model
    trigger = FakeTrigger(1, "buttonPressed")
    trigger.pluginProps = {"deviceId": "8501", "action": "any"}
    house.plugin.triggerStartProcessing(trigger)
    house.hears(house.sensor, {"presence": True, "temperature": 19.5, "linkquality": 91,
                               "action": "region_1_enter"})
    indigo.trigger.reset()
    house.sensor.state_writes.clear()
    assert house.change(house.sensor, "z2mOccupancySensor") is True
    queued = [(t, p.dev_id if isinstance(p, ct.NewestPayload) else p, r)
              for t, p, r in house.plugin.msg_queue.queue]
    assert queued == [(f"{HOUSE}/Den Presence", 8501, True)], \
        "a replayed message, read when it is handled"
    assert house.plugin._last_payload(8501) == {
        "presence": True, "temperature": 19.5, "linkquality": 91}, \
        "a press is never kept"
    house.plugin._drain_queue()
    dev = indigo.devices[8501]
    assert dev.states["presence"] is True and dev.states["presence.ui"] == "Detected"
    assert dev.states["onOffState"] is True
    assert dev.states["temperature"] == 19.5
    assert house.out == []
    assert indigo.trigger.executed == []
    assert "what the device last reported is being shown on it" in [
        m for m in logs.event_messages if "changed from" in m][0]


def test_new_readings_are_labelled_and_old_ones_kept(house):
    """Under the model where a new state appears at zero. A state that came
    across with a real reading keeps it."""
    indigo.device.type_change_adds_states = True
    assert house.change(house.sensor, "z2mOccupancySensor") is True
    dev = indigo.devices[8501]
    assert dev.states["temperature"] == 21.5 and dev.states["temperature.ui"] == "21.5 C"
    assert dev.states["illuminance"] == 0
    assert "illuminance.ui" not in dev.states, "not a thing this device measures"
    assert dev.states["availability"] in ("", "unknown")
    house.plugin.msg_queue.queue.clear()
    # A button gains a battery reading it has never sent.
    remote = house.add(8504, "Remote", "z2mSensor", "0x00124b00deadbe55", REMOTE,
                       states={"linkQuality": 70})
    assert house.change(remote, "z2mButton") is True
    remote = indigo.devices[8504]
    assert remote.states["battery"] == 0
    assert remote.states["battery.ui"] == "Not reported yet"


def test_indigo_restarting_the_device_shows_the_last_report_once_more(house):
    house.hears(house.sensor, {"presence": False, "linkquality": 60})
    house.change(house.sensor, "z2mOccupancySensor")
    house.plugin.msg_queue.queue.clear()
    house.plugin.deviceStartComm(indigo.devices[8501])
    replays = [(t, p.dev_id if isinstance(p, ct.NewestPayload) else p, r)
               for t, p, r in house.plugin.msg_queue.queue
               if t == f"{HOUSE}/Den Presence"]
    assert replays == [(f"{HOUSE}/Den Presence", 8501, True)]
    house.plugin._drain_queue()
    assert indigo.devices[8501].states["presence"] is False
    house.plugin.msg_queue.queue.clear()
    house.plugin.deviceStartComm(indigo.devices[8501])
    assert not [item for item in house.plugin.msg_queue.queue
                if item[0] == f"{HOUSE}/Den Presence"], "once, not at every start"
    assert house.out == [] or all("/set" not in t and "/bridge/request" not in t
                                  for t, _p in house.out)


@pytest.mark.parametrize("when", ["handled during the change", "queued during the change"])
def test_a_report_heard_since_the_change_is_never_put_back_by_an_older_one(house,
                                                                          monkeypatch, when):
    """The change runs on Indigo's thread, the reports on the message thread:
    a live report can be handled, or wait in the queue, while it runs."""
    house.hears(house.sensor, {"presence": True, "temperature": 19.5, "linkquality": 80})
    live = {"presence": False, "temperature": 20.5, "linkquality": 82}
    real = indigo.device.changeDeviceTypeId

    def change_while_the_device_reports(dev, new_type):
        real(dev, new_type)
        if when.startswith("handled"):
            house.hears(house.sensor, live)
        else:
            house.plugin.msg_queue.put((f"{HOUSE}/Den Presence", dict(live), False))

    monkeypatch.setattr(indigo.device, "changeDeviceTypeId", change_while_the_device_reports)
    assert house.change(house.sensor, "z2mOccupancySensor") is True
    house.plugin._drain_queue()
    dev = indigo.devices[8501]
    assert dev.states["presence"] is False
    assert dev.states["temperature"] == 20.5


def test_the_replay_after_a_restart_shows_the_newest_report(house):
    house.hears(house.sensor, {"presence": True, "linkquality": 60})
    house.change(house.sensor, "z2mOccupancySensor")
    house.plugin._drain_queue()
    house.hears(house.sensor, {"presence": False, "linkquality": 61})
    house.plugin.deviceStartComm(indigo.devices[8501])
    house.plugin._drain_queue()
    assert indigo.devices[8501].states["presence"] is False


@pytest.mark.parametrize("later, replayed", [(ct.REPLAY_SECONDS - 1, True),
                                             (ct.REPLAY_SECONDS + 1, False)])
def test_the_replay_after_a_restart_is_kept_for_a_minute(house, monkeypatch, later,
                                                         replayed):
    house.hears(house.sensor, {"presence": True, "linkquality": 60})
    clock = [1_800_000_000.0]
    monkeypatch.setattr(time, "time", lambda: clock[0])
    house.change(house.sensor, "z2mOccupancySensor")
    house.plugin.msg_queue.queue.clear()
    clock[0] += later
    house.plugin.deviceStartComm(indigo.devices[8501])
    replays = [item for item in house.plugin.msg_queue.queue
               if isinstance(item[1], ct.NewestPayload)]
    assert bool(replays) is replayed
    assert 8501 not in house.plugin._type_change_replay, "kept for one start only"


def test_a_replay_with_nothing_heard_is_dropped_when_it_is_handled(house):
    house.plugin.msg_queue.put((f"{HOUSE}/Den Presence", ct.NewestPayload(8501), True))
    house.sensor.state_writes.clear()
    house.plugin._drain_queue()
    assert house.sensor.state_writes == []
    assert house.plugin._current_retained is False


def test_a_retained_message_is_not_what_the_device_last_said(house):
    house.hears(house.sensor, {"presence": True}, retained=True)
    assert house.plugin._last_payload(8501) == {}
    house.hears(house.sensor, {"presence": False, "action": "region_1_leave"})
    assert house.plugin._last_payload(8501) == {"presence": False}


def test_the_triggers_that_stop_are_named_in_the_log_and_left_alone(house, logs):
    _triggers(house)
    before = [(t.id, t.name, t.deviceId, t.stateSelector) for t in indigo.triggers]
    assert house.change(house.sensor, "z2mOccupancySensor") is True
    warned = logs.at("WARNING")
    assert warned == [
        "Den Presence: the trigger \"Door alert\" watches contact, which a Z2M "
        "Occupancy Sensor does not have. It will stop running until you point it at "
        "another state. The plugin has not changed it.",
        "Den Presence: the trigger \"Smoke\" watches smoke, which a Z2M Occupancy "
        "Sensor does not have. It will stop running until you point it at another "
        "state. The plugin has not changed it."]
    assert [(t.id, t.name, t.deviceId, t.stateSelector) for t in indigo.triggers] == before
    assert "2 triggers on it watch states it no longer has (Door alert and Smoke)." in [
        m for m in logs.event_messages if "changed from" in m][0]
    assert all(m.isascii() for m in logs.event_messages)


# ── Refusals ─────────────────────────────────────────────────────────────────

def _unchanged(house, dev, type_id, props):
    assert indigo.devices[dev.id].deviceTypeId == type_id
    assert dict(indigo.devices[dev.id].pluginProps) == props
    assert getattr(indigo.device, "type_changes", []) == []
    assert house.out == []
    assert list(house.plugin.msg_queue.queue) == []


@pytest.mark.parametrize("who, new_type", [("plug", "z2mSensor"), ("plug", "z2mRepeater"),
                                           ("bulb", "z2mRelay"), ("bulb", "z2mSensor")])
def test_losing_controls_is_refused_until_the_box_is_ticked(house, who, new_type, logs):
    dev = getattr(house, who)
    old_type, props = dev.deviceTypeId, dict(dev.pluginProps)
    ok, _values, errors = house.change(dev, new_type)
    assert ok is False
    controls = "switch" if who == "plug" else "light"
    assert f"has no {controls} controls" in errors["understand"]
    _unchanged(house, dev, old_type, props)
    for unticked in ("false", "", None, "no", 0):
        assert house.change(dev, new_type, understand=unticked)[0] is False
    assert house.change(dev, new_type, understand=True) is True
    assert indigo.devices[dev.id].deviceTypeId == new_type
    assert house.out == []


def test_a_light_made_a_relay_loses_its_light_flags(house):
    house.change(house.bulb, "z2mRelay", understand="true")
    props = dict(indigo.devices[8503].pluginProps)
    for gone in ("has_brightness", "has_color_temp", "has_color", "SupportsColor",
                 "SupportsWhiteTemperature"):
        assert gone not in props
    assert props["friendly_name"] == "Desk Bulb" and props["type_chosen"] is True
    assert indigo.devices[8503].subType == indigo.kRelayDeviceSubType.Outlet


def test_a_change_that_keeps_no_controls_to_lose_needs_no_tick(house):
    assert house.change(house.sensor, "z2mTemperatureSensor") is True


def test_triggers_that_cannot_be_read_need_the_box_ticked(house, logs):
    indigo.triggers.refuse = RuntimeError("not supported here")
    props = dict(house.sensor.pluginProps)
    ok, _values, errors = house.change(house.sensor, "z2mOccupancySensor")
    assert ok is False and "could not be read" in errors["understand"]
    _unchanged(house, house.sensor, "z2mSensor", props)
    assert house.change(house.sensor, "z2mOccupancySensor", understand=True) is True
    assert any("the triggers on it could not be read" in m for m in logs.at("WARNING"))


@pytest.mark.parametrize("values, field, words", [
    ({"newType": "z2mSensor"}, "newType", "It is a Z2M Sensor already"),
    ({"newType": "z2mLight"}, "newType", "Choose one of the types its features fit"),
    ({"newType": "z2mRelay"}, "newType", "Choose one of the types its features fit"),
    ({"newType": "z2mCoordinator"}, "newType", "Choose one of the types"),
    ({"newType": "none"}, "newType", "Choose one of the types"),
    ({"newType": ""}, "newType", "Choose one of the types"),
    ({"newType": None}, "newType", "Choose one of the types"),
    ({"newType": ["z2mButton"]}, "newType", "Choose one of the types"),
    ({"targetDevice": "none"}, "targetDevice", "Choose a Zigbee device"),
    ({"targetDevice": ""}, "targetDevice", "Choose a Zigbee device"),
    ({"targetDevice": None}, "targetDevice", "Choose a Zigbee device"),
    ({"targetDevice": "424242"}, "targetDevice", "Choose a Zigbee device"),
])
def test_a_wrong_choice_keeps_the_dialog_open_and_changes_nothing(house, values, field,
                                                                 words):
    props = dict(house.sensor.pluginProps)
    asked = {"targetDevice": str(house.sensor.id), "newType": "z2mOccupancySensor",
             "understand": True}
    asked.update(values)
    ok, _values, errors = house.plugin.menu_change_device_type(asked)
    assert ok is False and words in errors[field]
    _unchanged(house, house.sensor, "z2mSensor", props)


@pytest.mark.parametrize("type_id, props", [
    ("z2mCoordinator", {"mqtt_prefix": HOUSE}),
    ("z2mGroupLight", {"friendly_name": "Den Lights", "mqtt_prefix": HOUSE}),
    ("z2mTemperatureSecondary", {"friendly_name": "Den Presence", "mqtt_prefix": HOUSE,
                                 "parentDeviceId": "8501"}),
])
def test_only_a_radio_can_change_type(house, make_device, type_id, props):
    other = make_device(8590, "Not A Radio", type_id, pluginProps=props)
    ok, _values, errors = house.plugin.menu_change_device_type(
        {"targetDevice": str(other.id), "newType": "z2mSensor", "understand": True})
    assert ok is False and "Choose a Zigbee device" in errors["targetDevice"]
    assert other.deviceTypeId == type_id
    assert getattr(indigo.device, "type_changes", []) == []


def test_another_plugins_device_is_never_touched(house, make_device):
    other = make_device(8591, "Foreign", "z2mSensor",
                        pluginProps={"friendly_name": "Den Presence", "mqtt_prefix": HOUSE,
                                     "ieee_address": SENSOR})
    other.pluginId = "com.example.other"
    ok, _values, errors = house.plugin.menu_change_device_type(
        {"targetDevice": str(other.id), "newType": "z2mOccupancySensor",
         "understand": True})
    assert ok is False and "targetDevice" in errors
    assert getattr(indigo.device, "type_changes", []) == []


@pytest.mark.parametrize("how", ["not listed", "interview failed", "no features"])
def test_features_that_cannot_be_read_refuse_the_change(house, how):
    plugin = house.plugin
    if how == "not listed":
        plugin.bridge_devices.pop(SENSOR)
    elif how == "interview failed":
        plugin.bridge_devices[SENSOR]["interview_completed"] = False
    else:
        plugin.bridge_devices[SENSOR]["definition"]["exposes"] = None
    props = dict(house.sensor.pluginProps)
    ok, _values, errors = house.change(house.sensor, "z2mOccupancySensor", understand=True)
    assert ok is False and "features cannot be read" in errors["newType"]
    _unchanged(house, house.sensor, "z2mSensor", props)


def test_indigo_refusing_the_change_leaves_everything_as_it_was(house, logs):
    indigo.device.refuse_type_change = RuntimeError("not allowed")
    props = dict(house.sensor.pluginProps)
    states = dict(house.sensor.states)
    assert house.change(house.sensor, "z2mOccupancySensor") is True   # the dialog closes
    assert house.sensor.deviceTypeId == "z2mSensor"
    assert dict(house.sensor.pluginProps) == props
    assert house.sensor.states == states
    assert logs.at("ERROR") == [
        "Den Presence: Indigo would not change its type to Z2M Occupancy Sensor: not "
        "allowed. Nothing was changed."]
    assert not any("changed from" in m for m in logs.event_messages)
    assert house.out == [] and list(house.plugin.msg_queue.queue) == []


def test_indigo_answering_but_not_changing_the_type_is_said(house, logs):
    indigo.device.ignore_type_change = True
    props = dict(house.sensor.pluginProps)
    house.change(house.sensor, "z2mOccupancySensor")
    assert house.sensor.deviceTypeId == "z2mSensor"
    assert dict(house.sensor.pluginProps) == props
    assert logs.at("ERROR") == [
        "Den Presence: Indigo did not change its type: it is still a Z2M Sensor. "
        "Nothing else was changed."]
    assert house.out == [] and list(house.plugin.msg_queue.queue) == []


def test_a_set_up_that_fails_after_the_change_still_marks_the_type_as_chosen(
        house, monkeypatch, logs):
    from z2m_state_processing import _type_was_chosen

    def broken(*args, **kwargs):
        raise RuntimeError("the new type's props could not be worked out")

    monkeypatch.setattr(house.plugin, "_build_plugin_props", broken)
    assert house.change(house.sensor, "z2mOccupancySensor") is True
    dev = indigo.devices[8501]
    assert dev.deviceTypeId == "z2mOccupancySensor"
    assert dev.pluginProps["type_chosen"] is True
    assert _type_was_chosen(dev), "never made a button by itself afterwards"
    assert any("could not finish setting it up" in m for m in logs.at("ERROR"))


def _what_it_sets(change):
    """The keys a props-changing function sets, found by running it on a copy."""
    props = {}
    try:
        change(props)
    except Exception:
        pass
    return props


def test_the_marks_own_write_failing_is_said_and_the_change_carries_on(house, logs,
                                                                       monkeypatch):
    real = house.plugin._rewrite_props
    refused = []

    def rewrite(dev, change):
        if not refused and "type_chosen" in _what_it_sets(change):
            refused.append(dev.id)          # only the mark's own write, the first
            raise RuntimeError("made-up write failure")
        return real(dev, change)

    monkeypatch.setattr(house.plugin, "_rewrite_props", rewrite)
    assert house.change(house.sensor, "z2mOccupancySensor") is True
    dev = indigo.devices[8501]
    assert dev.deviceTypeId == "z2mOccupancySensor"
    assert dev.pluginProps["has_presence"] is True, "the set-up still ran"
    errors = logs.at("ERROR")
    assert errors[0] == ("Den Presence: marking its type as chosen: RuntimeError: "
                         "made-up write failure")
    assert not any("could not finish setting it up" in m for m in errors)


# ── The action ───────────────────────────────────────────────────────────────

def test_the_action_changes_its_device(house, make_action, logs):
    house.plugin.action_change_device_type(
        make_action(props={"newType": "z2mOccupancySensor"}), house.sensor)
    assert indigo.devices[8501].deviceTypeId == "z2mOccupancySensor"
    assert house.out == []


def test_the_action_is_checked_again_when_it_runs(house, make_action, logs):
    props = dict(house.plug.pluginProps)
    house.plugin.action_change_device_type(
        make_action(props={"newType": "z2mSensor", "understand": "false"}), house.plug)
    house.plugin.action_change_device_type(
        make_action(props={"newType": "z2mLight", "understand": True}), house.plug)
    house.plugin.action_change_device_type(make_action(props={}), house.plug)
    warned = logs.at("WARNING")
    assert len(warned) == 3
    assert all(m.startswith("Hall Plug: Change Device Type changed nothing: ")
               for m in warned)
    _unchanged(house, house.plug, "z2mRelay", props)


def test_the_action_is_checked_when_it_is_saved(house):
    plugin = house.plugin
    ok = plugin.validateActionConfigUi({"newType": "z2mOccupancySensor"},
                                       "changeDeviceType", house.sensor.id)
    assert ok is True or ok[0] is True
    bad = plugin.validateActionConfigUi({"newType": "z2mLight"}, "changeDeviceType",
                                        house.sensor.id)
    assert bad[0] is False and "newType" in bad[2]
    bad = plugin.validateActionConfigUi({"newType": "z2mSensor"}, "changeDeviceType",
                                        house.plug.id)
    assert bad[0] is False and "understand" in bad[2]
    bad = plugin.validateActionConfigUi({"newType": "z2mSensor"}, "changeDeviceType", 0)
    assert bad[0] is False


# ── Never by itself ──────────────────────────────────────────────────────────

def test_a_type_a_user_chose_is_never_made_a_button_by_itself(house):
    plugin = house.plugin
    remote = house.add(8504, "Remote", "z2mSensor", "0x00124b00deadbe55",
                       [REMOTE[0], REMOTE[2], LINK])
    plugin._device_baseline.add(HOUSE)
    assert plugin._should_reclassify_as_button(remote, {"action": "single"}) is True
    remote.pluginProps["type_chosen"] = True
    assert plugin._should_reclassify_as_button(remote, {"action": "single"}) is False
    remote.pluginProps["type_chosen"] = "true"            # as a saved dialog stores it
    assert plugin._should_reclassify_as_button(remote, {"action": "single"}) is False
    house.hears(remote, {"action": "single"})
    assert indigo.devices[8504].deviceTypeId == "z2mSensor"


def test_only_the_menu_and_the_action_can_change_a_type():
    """Read from the source: changeDeviceTypeId is called in one place, and
    that place is reached only from the two callbacks a user starts."""
    callers = {}
    for path in sorted(BUNDLE.glob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for func in ast.walk(tree):
            if not isinstance(func, ast.FunctionDef):
                continue
            for node in ast.walk(func):
                if isinstance(node, ast.Attribute) and node.attr in (
                        "changeDeviceTypeId", "_change_device_type"):
                    callers.setdefault(node.attr, set()).add((path.name, func.name))
    assert callers["changeDeviceTypeId"] == {("z2m_change_type.py", "_change_device_type")}
    assert callers["_change_device_type"] == {
        ("z2m_change_type.py", "menu_change_device_type"),
        ("z2m_change_type.py", "action_change_device_type")}


def test_nothing_is_ever_published_by_a_type_change(house, make_action):
    _triggers(house)
    plugin = house.plugin
    house.hears(house.sensor, {"presence": True})
    house.hears(house.plug, {"state": "ON", "power": 5})
    house.change(house.sensor, "z2mOccupancySensor")
    house.change(house.plug, "z2mSensor", understand=True)
    plugin.action_change_device_type(
        make_action(props={"newType": "z2mRelay", "understand": True}), house.bulb)
    plugin.list_types_that_fit(targetId=house.bulb.id)
    plugin.list_change_type_triggers(valuesDict={"targetDevice": "8503",
                                                 "newType": "z2mSensor"})
    plugin._drain_queue()
    assert house.out == []
