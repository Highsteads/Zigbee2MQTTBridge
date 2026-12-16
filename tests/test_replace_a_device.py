#! /usr/bin/env python
# -*- coding: utf-8 -*-
# Filename:    test_replace_a_device.py
# Description: Replace a Device: a failed Zigbee device's Indigo device is
#              kept, with its id, name, folder and settings, and pointed at
#              the zigbee2mqtt device paired in its place. Only when a user
#              asks and ticks the box, only for a new device of the same kind
#              with every control the old one had. Routing follows at once.
#              An Indigo device the plugin had made for the new one is
#              switched off, renamed and never deleted. Managed settings and
#              held reporting stay, and are not sent until the user applies
#              them. Nothing is published.
# Author:      CliveS & Claude Fable 5.2
# Date:        08-12-2026
# Version:     1.0
"""What is and is not modelled. indigo.device.enable is the stub's
(tests/indigo_stub.py), written from Indigo's scripting reference. Real
Indigo then calls deviceStopComm on the device switched off, and restarts a
device whose friendly_name, ieee_address or mqtt_prefix changed: the tests
that turn on that make those calls by hand, in both orders Indigo could make
them. The device list entries follow zigbee2mqtt's documented bridge/devices
message. None of it was recorded from a live bridge, and the feature has not
been run against a live Indigo. Addresses, names and models are made up."""

import ast
import json
import time
import xml.etree.ElementTree as ET
from types import SimpleNamespace

import indigo  # stub
import pytest
from conftest import SERVER_DIR
from indigo_stub import DeviceShim

import z2m_replace as rp
import z2m_replace_marks as marks
import z2m_reporting as rep

HOUSE = "zigbee2mqtt"
ANNEX = "zigbee2mqtt_annex"
OLD   = "0x00124b00deadbe71"
NEW   = "0x00124b00deadbe72"
OTHER = "0x00124b00deadbe73"
BULB  = "0x00124b00deadbe74"
SPARE = "0x00124b00deadbe75"
HUB   = "0x00124b00deadbe70"

LINK = {"name": "linkquality", "property": "linkquality", "type": "numeric", "access": 1}
STATE = {"name": "state", "property": "state", "type": "binary", "access": 7,
         "value_on": "ON", "value_off": "OFF"}
MEMORY = {"name": "power_outage_memory", "property": "power_outage_memory",
          "type": "enum", "access": 7, "values": ["on", "off", "restore"]}
PLUG = [{"type": "switch", "features": [STATE]},
        {"name": "power", "property": "power", "type": "numeric", "access": 1},
        {"name": "energy", "property": "energy", "type": "numeric", "access": 1},
        MEMORY, LINK]
PLAIN_PLUG = [{"type": "switch", "features": [STATE]}, MEMORY, LINK]
DIM = {"name": "brightness", "property": "brightness", "type": "numeric", "access": 7}
WHITE_BULB = [{"type": "light", "features": [
    STATE, DIM,
    {"name": "color_temp", "property": "color_temp", "type": "numeric", "access": 7}]},
    LINK]
DIM_BULB = [{"type": "light", "features": [STATE, DIM]}, LINK]
DOOR = [{"name": "contact", "property": "contact", "type": "binary", "access": 1},
        {"name": "battery", "property": "battery", "type": "numeric", "access": 1}, LINK]
TWO_GANG = [
    {"type": "switch", "endpoint": "l1", "features": [dict(STATE, property="state_l1")]},
    {"type": "switch", "endpoint": "l2", "features": [dict(STATE, property="state_l2")]},
    LINK]
ONE_GANG = [
    {"type": "switch", "endpoint": "l1", "features": [dict(STATE, property="state_l1")]},
    LINK]

VOLTS = {"endpoint": 1, "cluster": "haElectricalMeasurement", "attribute": "rmsVoltage",
         "min": 20, "max": 600, "change": 5}
ACTION_TYPES = ("self.z2mLight,self.z2mRelay,self.z2mContactSensor,"
                "self.z2mOccupancySensor,self.z2mWaterLeakSensor,"
                "self.z2mSoilSensor,self.z2mTemperatureSensor,self.z2mSensor,self.z2mRepeater,"
                "self.z2mCover,self.z2mButton,self.z2mLock,self.z2mThermostat")


def _entry(ieee, fname, exposes, kind="Router", prefix=HOUSE, model="PLUG-2", **more):
    entry = {"ieee_address": ieee, "friendly_name": fname, "type": kind,
             "_mqtt_prefix": prefix, "interview_completed": True,
             "interview_state": "SUCCESSFUL", "power_source": "Mains (single phase)",
             "definition": {"model": model, "vendor": "Made Up", "exposes": exposes},
             "endpoints": {"1": {
                 "bindings": [], "scenes": [],
                 "configured_reportings": [
                     {"cluster": "haElectricalMeasurement", "attribute": "rmsVoltage",
                      "minimum_report_interval": 5, "maximum_report_interval": 3600,
                      "reportable_change": 5}],
                 "clusters": {"input": ["genOnOff", "haElectricalMeasurement"],
                              "output": []}}}}
    entry.update(more)
    return entry


class _Wire:
    """A paho client that records anything the plugin tries to send."""

    def __init__(self):
        self.sent = []

    def publish(self, topic, payload=None, qos=0, retain=False):
        self.sent.append(("publish", topic, payload))
        return SimpleNamespace(rc=0, mid=len(self.sent))

    def subscribe(self, topic, qos=0):
        self.sent.append(("subscribe", topic))
        return (0, len(self.sent))

    def unsubscribe(self, topic):
        self.sent.append(("unsubscribe", topic))
        return (0, len(self.sent))


class House:
    """The plugin with a dead plug's Indigo device and the plug paired in
    its place, which zigbee2mqtt lists and Indigo may have a device for."""

    def __init__(self, plugin, make_device, monkeypatch):
        self.plugin = plugin
        self.make_device = make_device
        self.wire = _Wire()
        plugin.mqtt_client = self.wire
        plugin.mqtt_connected = True
        monkeypatch.setattr(plugin, "_mqtt_liveness_check", lambda *a, **k: None)
        plugin.pluginPrefs["mqtt_garage_topic_prefix"] = ANNEX
        plugin._bridge_info_cache[HOUSE] = {"version": "2.13.0"}
        plugin._bridge_state_cache[HOUSE] = "online"
        self.old = self.add(8701, "Kettle Plug", "z2mRelay", OLD, PLUG,
                            props={"has_power": True, "has_energy": True,
                                   "model": "PLUG-1", "type_chosen": True,
                                   "seenDynamicKeys": "voltage"},
                            states={"onOffState": True, "power": 1800.0,
                                    "lastSeen": "2026-12-01 09:15:00"},
                            folderId=77)
        self.cache(_entry(NEW, "Kettle Plug New", PLUG))

    def cache(self, entry):
        self.plugin.bridge_devices[entry["ieee_address"]] = entry
        return entry

    def add(self, dev_id, name, type_id, ieee, exposes, props=None, states=None,
            folderId=0, prefix=HOUSE, fname=None, start=True, enabled=True):
        """An Indigo device that has been there a long time, and its radio."""
        fname = fname or name
        plugin_props = {"friendly_name": fname, "ieee_address": ieee,
                        "mqtt_prefix": prefix, "vendor": "Made Up", "model": "PLUG-2",
                        "power_source": "Mains (single phase)"}
        plugin_props.update(props or {})
        dev = self.make_device(dev_id, name, type_id, pluginProps=plugin_props,
                               states=dict(states or {}), folderId=folderId,
                               enabled=enabled)
        if ieee not in self.plugin.bridge_devices:
            self.cache(_entry(ieee, fname, exposes, prefix=prefix,
                              model=plugin_props["model"]))
        if start and enabled:
            self.plugin.ieee_map[ieee] = dev.id
            self.plugin.friendly_name_map[(prefix, fname)] = dev.id
        return dev

    def copy(self, dev_id=8702, name="Kettle Plug New", age_days=0.5, **more):
        """The Indigo device the plugin made for the new plug when it joined."""
        props = {"has_power": True, "has_energy": True,
                 marks.MADE_PROP: int(time.time() - age_days * 86400)}
        props.update(more.pop("props", {}))
        return self.add(dev_id, name, "z2mRelay", NEW, PLUG, props=props,
                        fname="Kettle Plug New", **more)

    def replace(self, old=None, new=NEW, confirm=True):
        return self.plugin.menu_replace_device(
            {"targetDevice": str((old or self.old).id), "newDevice": new,
             "confirm": confirm})

    def refused(self, old=None, new=NEW, confirm=True):
        """The one sentence a refused request gave, with nothing changed."""
        before = self.snapshot()
        result = self.replace(old, new, confirm)
        assert result is not True and result[0] is False
        errors = dict(result[2])
        assert len(errors) == 1, errors
        assert self.snapshot() == before, "a refused request changes nothing"
        return next(iter(errors.values()))

    def snapshot(self):
        devices = {d.id: (d.name, d.enabled, d.deviceTypeId, dict(d.pluginProps))
                   for d in indigo.devices}
        return (devices, dict(self.plugin.friendly_name_map),
                dict(self.plugin.ieee_map), list(self.wire.sent),
                getattr(indigo.device, "enable_calls", []) and
                list(indigo.device.enable_calls))

    def hears(self, fname, payload, retained=False, prefix=HOUSE):
        self.plugin.msg_queue.put((f"{prefix}/{fname}", payload, retained))
        self.plugin._drain_queue()

    def kept(self):
        return indigo.devices[self.old.id]


@pytest.fixture
def house(plugin, make_device, monkeypatch):
    monkeypatch.setattr(indigo, "device", DeviceShim(indigo.devices), raising=False)
    return House(plugin, make_device, monkeypatch)


def _lines(logs, name="Kettle Plug:"):
    return [m for m in logs.event_messages if m.startswith(name)]


# ── The move, with no Indigo device made for the new one ────────────────────

def test_the_indigo_device_is_kept_and_takes_the_new_devices_identity(house, logs):
    assert house.replace() is True
    dev = house.kept()
    assert (dev.id, dev.name, dev.folderId, dev.deviceTypeId, dev.enabled) == (
        8701, "Kettle Plug", 77, "z2mRelay", True)
    props = dev.pluginProps
    assert props["friendly_name"] == "Kettle Plug New"
    assert props["ieee_address"] == NEW
    assert props["mqtt_prefix"] == HOUSE
    assert (props["vendor"], props["model"]) == ("Made Up", "PLUG-2")
    assert props["power_source"] == "Mains (single phase)"
    # What was the device's own stays.
    assert props["type_chosen"] is True and props["seenDynamicKeys"] == "voltage"
    assert house.wire.sent == [], "nothing is sent to zigbee2mqtt or the device"


def test_routing_follows_at_once_with_no_restart(house):
    plugin = house.plugin
    house.replace()
    assert plugin.friendly_name_map[(HOUSE, "Kettle Plug New")] == 8701
    assert plugin.ieee_map[NEW] == 8701
    assert (HOUSE, "Kettle Plug") not in plugin.friendly_name_map
    assert OLD not in plugin.ieee_map
    # A report from the new plug reaches the kept device...
    house.hears("Kettle Plug New", {"state": "OFF", "power": 0})
    assert house.kept().states["onOffState"] is False
    # ...and one under the dead plug's name reaches nothing.
    house.hears("Kettle Plug", {"state": "ON"})
    assert house.kept().states["onOffState"] is False


def test_the_capabilities_are_worked_out_again_for_the_new_device(house, logs):
    """As creation and Refresh Device Capabilities would: the kept device's
    type is unchanged, its flags are the new radio's."""
    house.cache(_entry(NEW, "Kettle Plug New", PLAIN_PLUG, power_source="Battery"))
    house.replace()
    props = house.kept().pluginProps
    assert props["has_power"] is False and props["has_energy"] is False
    assert props["capabilities_display"] == "on/off"
    assert props["power_source"] == "Battery"
    assert any("the new device does not report energy and power" in m
               for m in _lines(logs))


def test_a_new_device_on_another_network_moves_the_kept_device_there(house):
    house.cache(_entry(NEW, "Kettle Plug New", PLUG, prefix=ANNEX))
    house.replace()
    assert house.kept().pluginProps["mqtt_prefix"] == ANNEX
    assert house.plugin.friendly_name_map[(ANNEX, "Kettle Plug New")] == 8701
    house.hears("Kettle Plug New", {"state": "OFF"}, prefix=ANNEX)
    assert house.kept().states["onOffState"] is False
    house.hears("Kettle Plug New", {"state": "ON"}, prefix=HOUSE)
    assert house.kept().states["onOffState"] is False


def test_the_log_says_what_moved_and_that_nothing_was_deleted_or_sent(house, logs):
    house.replace()
    said = _lines(logs)
    assert said[0] == (
        "Kettle Plug: it is now the zigbee2mqtt device 'Kettle Plug New' (Made Up "
        "PLUG-2) on 'zigbee2mqtt', in place of 'Kettle Plug'. Its Indigo id, name, "
        "folder, triggers and settings are kept, and it shows the old device's "
        "last readings until the new one reports. Nothing was deleted, and "
        "the move itself sent nothing to zigbee2mqtt. As at any start, the "
            "plugin then asks it for its current state if it is a kind that "
            "can answer.")
    # zigbee2mqtt still lists the dead plug: removing it is left to the user.
    assert said[-1] == (
        "Kettle Plug: zigbee2mqtt still lists the old device 'Kettle Plug'. "
        "Remove it in zigbee2mqtt's own pages when you are ready. Until then "
        "Discover & Create Devices would make a new Indigo device for it, unless "
        "you add it to the Never Create list.")
    assert not logs.at("WARNING") and not logs.at("ERROR")
    assert all(m.isascii() for m in said)


def test_the_network_s_name_is_used_in_the_log_and_the_dialog(house, logs):
    house.plugin.pluginPrefs["mqtt_topic_prefix_name"] = "Main House"
    rows = dict(house.plugin.list_replacement_devices(
        valuesDict={"targetDevice": "8701"}))
    assert rows[NEW] == "Kettle Plug New - Made Up PLUG-2, on Main House"
    house.replace()
    assert "on 'Main House', in place of" in _lines(logs)[0]


def test_a_kept_device_that_is_switched_off_takes_no_route_until_enabled(house, logs):
    old = house.add(8711, "Shed Plug", "z2mRelay", SPARE, PLUG, enabled=False)
    assert house.replace(old) is True
    assert indigo.devices[8711].pluginProps["ieee_address"] == NEW
    assert (HOUSE, "Kettle Plug New") not in house.plugin.friendly_name_map
    assert NEW not in house.plugin.ieee_map
    assert "is switched off in Indigo, so it receives nothing until you enable it" \
        in _lines(logs, "Shed Plug:")[0]
    assert "asks it for its current state" not in _lines(logs, "Shed Plug:")[0], \
        "a switched-off device is not started, so nothing asks it"
    indigo.device.enable(old, value=True)
    house.plugin.deviceStartComm(indigo.devices[8711])
    assert house.plugin.friendly_name_map[(HOUSE, "Kettle Plug New")] == 8711


def test_indigo_restarting_the_kept_device_leaves_it_routed(house, logs):
    """Its friendly_name, address or network changed, so Indigo stops and
    starts it. Either way round the kept device ends up with the route."""
    house.replace()
    dev = house.kept()
    house.plugin.deviceStopComm(dev)
    assert (HOUSE, "Kettle Plug New") not in house.plugin.friendly_name_map
    house.plugin.deviceStartComm(dev)
    assert house.plugin.friendly_name_map[(HOUSE, "Kettle Plug New")] == 8701
    assert house.plugin.ieee_map[NEW] == 8701
    assert not logs.at("WARNING")


def test_split_out_devices_of_the_kept_device_carry_the_new_identity(house):
    channel = house.make_device(8721, "Wall Switch [Channel L2]", "z2mRelayChannel",
                                pluginProps={"primary_device_id": "8720",
                                             "friendly_name": "Wall Switch",
                                             "ieee_address": SPARE, "mqtt_prefix": HOUSE,
                                             "secondary_reading": "channel_l2",
                                             "channel_endpoint": "l2"})
    old = house.add(8720, "Wall Switch", "z2mRelay", SPARE, TWO_GANG,
                    props={"z2msec_channel_l2_id": "8721"})
    house.cache(_entry(NEW, "Wall Switch New", TWO_GANG))
    assert house.replace(old) is True
    props = indigo.devices[channel.id].pluginProps
    assert (props["friendly_name"], props["ieee_address"], props["mqtt_prefix"]) == (
        "Wall Switch New", NEW, HOUSE)
    assert props["primary_device_id"] == "8720"
    # The split-out device took no route of its own.
    assert house.plugin.friendly_name_map[(HOUSE, "Wall Switch New")] == 8720


# ── The Indigo device the plugin had made for the new one ───────────────────

def test_the_copy_is_switched_off_renamed_marked_and_never_deleted(house, logs,
                                                                   monkeypatch):
    copy = house.copy()
    deleted = []
    monkeypatch.setattr(indigo.device, "delete", lambda d: deleted.append(d))
    assert house.replace() is True
    after = indigo.devices[copy.id]
    assert deleted == [] and copy.id in indigo.devices
    assert after.enabled is False
    assert indigo.device.enable_calls == [(copy.id, False)]
    assert after.name == "Kettle Plug New (replaced, safe to delete)"
    assert after.pluginProps[marks.REPLACED_PROP] == "8701"
    assert house.kept().pluginProps["ieee_address"] == NEW
    assert ("The Indigo device the plugin had made for the new one is switched "
            "off and is now called 'Kettle Plug New (replaced, safe to delete)': "
            "delete it when you are ready.") in _lines(logs)[0]
    assert house.wire.sent == []


def test_routing_no_longer_reaches_the_copy(house, logs):
    copy = house.copy(states={"onOffState": True})
    plugin = house.plugin
    house.replace()
    assert plugin.friendly_name_map[(HOUSE, "Kettle Plug New")] == 8701
    assert plugin.ieee_map[NEW] == 8701
    assert copy.id not in plugin.friendly_name_map.values()
    assert copy.id not in plugin.ieee_map.values()
    house.hears("Kettle Plug New", {"state": "OFF"})
    assert house.kept().states["onOffState"] is False
    assert indigo.devices[copy.id].states["onOffState"] is True
    # Indigo tells the plugin the copy has stopped, after the move: the kept
    # device's route is not the copy's to take away or hand on.
    plugin.deviceStopComm(indigo.devices[copy.id])
    assert plugin.friendly_name_map[(HOUSE, "Kettle Plug New")] == 8701
    assert plugin.ieee_map[NEW] == 8701
    assert not logs.at("WARNING")


def test_a_copy_enabled_again_never_takes_the_route_back(house, logs):
    copy = house.copy()
    plugin = house.plugin
    house.replace()
    indigo.device.enable(copy, value=True)
    plugin.deviceStartComm(indigo.devices[copy.id])
    assert plugin.friendly_name_map[(HOUSE, "Kettle Plug New")] == 8701
    assert plugin.ieee_map[NEW] == 8701
    assert logs.activity_has("Replace a Device gave its Zigbee device to another "
                             "Indigo device, so it receives nothing. It is safe "
                             "to delete.")
    # And when the kept device stops, its route is not handed to the copy.
    plugin.deviceStopComm(house.kept())
    assert (HOUSE, "Kettle Plug New") not in plugin.friendly_name_map
    assert NEW not in plugin.ieee_map
    assert not any("now receives the messages" in m for m in logs.event_messages)


def test_what_the_new_device_last_reported_is_shown_on_the_kept_device(house, logs):
    house.copy()
    house.hears("Kettle Plug New", {"state": "OFF", "power": 3})     # heard by the copy
    assert house.kept().states["onOffState"] is True                # the dead plug's
    house.replace()
    house.plugin._drain_queue()
    assert house.kept().states["onOffState"] is False
    assert "what the new device last reported is being shown on it" in _lines(logs)[0]
    assert house.wire.sent == []


def test_a_taken_name_gets_a_number(house):
    house.make_device(8790, "Kettle Plug New (replaced, safe to delete)", "z2mSensor",
                      pluginProps={"friendly_name": "x", "ieee_address": SPARE})
    copy = house.copy()
    house.replace()
    assert indigo.devices[copy.id].name == "Kettle Plug New (replaced, safe to delete) 2"


def test_a_copy_that_cannot_be_renamed_is_still_retired(house, logs, monkeypatch):
    copy = house.copy()

    def refuse():
        raise RuntimeError("name in use")
    monkeypatch.setattr(copy, "replaceOnServer", refuse)
    assert house.replace() is True
    assert indigo.devices[copy.id].enabled is False
    assert house.plugin.friendly_name_map[(HOUSE, "Kettle Plug New")] == 8701
    assert any("could not be renamed" in m for m in logs.at("WARNING"))


def test_if_indigo_will_not_switch_the_copy_off_nothing_is_changed(house, logs):
    house.copy()
    indigo.device.refuse_enable = RuntimeError("server busy")
    before = house.snapshot()
    ok, _values, errors = house.replace()
    assert ok is False and dict(errors) == {
        "newDevice": "Replace a Device changed nothing: Indigo would not switch "
                     "off 'Kettle Plug New': server busy."}
    assert house.snapshot() == before
    assert logs.at("ERROR") == [
        "Kettle Plug: Replace a Device changed nothing: Indigo would not switch "
        "off 'Kettle Plug New': server busy."]


def test_if_the_kept_device_cannot_be_written_the_copy_is_put_back(house, logs,
                                                                   monkeypatch):
    copy = house.copy()
    real = house.plugin._rewrite_props

    def rewrite(dev, change):
        if dev.id == 8701:
            raise RuntimeError("props refused")
        return real(dev, change)
    monkeypatch.setattr(house.plugin, "_rewrite_props", rewrite)
    before = (dict(house.plugin.friendly_name_map), dict(house.plugin.ieee_map))
    ok, _values, errors = house.replace()
    assert ok is False and "could not give it the new device" in errors["newDevice"]
    assert (dict(house.plugin.friendly_name_map), dict(house.plugin.ieee_map)) == before
    after = indigo.devices[copy.id]
    assert (after.name, after.enabled) == ("Kettle Plug New", True)
    assert marks.REPLACED_PROP not in after.pluginProps
    assert house.kept().pluginProps["ieee_address"] == OLD
    assert house.plugin.friendly_name_map[(HOUSE, "Kettle Plug")] == 8701
    assert logs.at("ERROR") == [
        "Kettle Plug: Replace a Device could not give it the new device: props "
        "refused. It is still 'Kettle Plug'. 'Kettle Plug New' was put back as "
        "it was."]


def test_a_device_the_plugin_makes_is_stamped_and_can_then_be_taken_over(house):
    """End to end: the plugin makes the device for the new plug itself."""
    plugin = house.plugin
    names, radios = plugin._get_existing_friendly_names(), plugin._existing_radios()
    before = time.time()
    assert plugin._try_create_device(plugin.bridge_devices[NEW], 0, names, radios) \
        == "created"
    made = next(d for d in indigo.devices
                if d.pluginProps.get("ieee_address") == NEW)
    assert before - 1 <= made.pluginProps[marks.MADE_PROP] <= time.time() + 1
    plugin.deviceStartComm(made)
    rows = dict(plugin.list_replacement_devices(valuesDict={"targetDevice": "8701"}))
    assert rows[NEW].endswith("- Indigo device 'Kettle Plug New' was made for it")
    assert house.replace() is True
    assert indigo.devices[made.id].enabled is False
    assert plugin.ieee_map[NEW] == 8701
    indigo.devices._by_id.pop(made.id, None)


# ── Managed settings and held reporting: kept, never sent by themselves ─────

def _with_settings(house):
    held = json.dumps([VOLTS])
    house.plugin._rewrite_props(house.old, lambda props: props.update(
        {"z2mset_power_outage_memory": "restore", rep.HELD_PROP: held}))
    return held


def test_managed_settings_and_held_reporting_are_kept_and_said(house, logs):
    held = _with_settings(house)
    house.replace()
    props = house.kept().pluginProps
    assert props["z2mset_power_outage_memory"] == "restore"
    assert props[rep.HELD_PROP] == held
    assert props[marks.SETTINGS_WAIT_PROP] == OLD
    assert props[marks.REPORTING_WAIT_PROP] == OLD
    assert _lines(logs)[1] == (
        "Kettle Plug: its managed settings and held reporting figures were "
        "written for the old device. They are kept and nothing has been sent, "
        "and the plugin will not put them back by itself until you apply them: "
        "save its settings in Indigo to apply the managed settings and run "
        "Re-apply Held Reporting to send the reporting figures.")
    assert house.wire.sent == []


def test_a_device_with_neither_is_given_no_wait(house, logs):
    house.replace()
    props = house.kept().pluginProps
    assert marks.SETTINGS_WAIT_PROP not in props
    assert marks.REPORTING_WAIT_PROP not in props
    assert not any("were written for the old device" in m for m in _lines(logs))


def test_a_managed_setting_is_not_put_back_until_the_settings_are_saved(house):
    _with_settings(house)
    plugin = house.plugin
    # The harness can see a send: before the move, a report that differs
    # from the pin has it put back.
    house.hears("Kettle Plug", {"state": "ON", "power_outage_memory": "off"})
    topic, body = house.wire.sent[-1][1:]
    assert topic == f"{HOUSE}/Kettle Plug/set"
    assert json.loads(body) == {"power_outage_memory": "restore"}
    house.wire.sent.clear()

    house.replace()
    for _ in range(3):
        house.hears("Kettle Plug New", {"state": "ON", "power_outage_memory": "off"})
    assert house.wire.sent == [], "written for the old plug: not sent to the new"

    # The user opens the device's settings and saves them.
    values = dict(house.kept().pluginProps)
    assert plugin.validateDeviceConfigUi(values, "z2mRelay", 8701)[0] is True
    plugin.closedDeviceConfigUi(values, False, "z2mRelay", 8701)
    assert marks.SETTINGS_WAIT_PROP not in house.kept().pluginProps
    sent = [(t, json.loads(b)) for _k, t, b in house.wire.sent]
    assert sent == [(f"{HOUSE}/Kettle Plug New/set", {"power_outage_memory": "restore"})]


def test_a_cancelled_settings_dialog_does_not_end_the_wait(house):
    _with_settings(house)
    house.replace()
    values = dict(house.kept().pluginProps)
    house.plugin.closedDeviceConfigUi(values, True, "z2mRelay", 8701)
    assert house.kept().pluginProps[marks.SETTINGS_WAIT_PROP] == OLD
    house.hears("Kettle Plug New", {"state": "ON", "power_outage_memory": "off"})
    assert house.wire.sent == []


def _device_list(house):
    house.plugin._process_message(f"{HOUSE}/bridge/devices",
                                  [e for e in house.plugin.bridge_devices.values()
                                   if e["_mqtt_prefix"] == HOUSE])


def _steady(house):
    house.plugin._check_reporting_steady(now=time.time() + rep.STEADY_SECONDS)


def _requests(house):
    return [(t, json.loads(b)["id"]) for _k, t, b in house.wire.sent]


def _answer(house, status="error"):
    """zigbee2mqtt answers the request last sent. A dead plug gives an error."""
    _kind, topic, body = house.wire.sent[-1]
    payload = {"status": status, "data": {} if status == "error" else json.loads(body),
               "transaction": json.loads(body)["transaction"]}
    if status == "error":
        payload["error"] = "Failed to configure reporting (timeout)"
    house.plugin._process_message(topic.replace("/request/", "/response/"), payload)


def test_held_reporting_is_not_put_back_until_the_user_re_applies_it(house, logs):
    _with_settings(house)
    plugin = house.plugin
    plugin.pluginPrefs["putHeldReportingBack"] = True
    # The harness can see a send: before the move, the list differs from the
    # figures held and they are put back by themselves.
    _device_list(house)
    _steady(house)
    assert _requests(house) == [
        (f"{HOUSE}/bridge/request/device/configure_reporting", OLD)]
    _answer(house)                       # the dead plug does not take it
    house.wire.sent.clear()

    house.replace()
    for _ in range(2):
        _device_list(house)
        assert 8701 not in plugin._reporting_steady, "not even lined up to be judged"
        _steady(house)
    assert house.wire.sent == [], "held for the old plug: not sent to the new"

    assert plugin.menu_reapply_reporting({"targetDevice": "8701"}) is True
    assert _requests(house) == [
        (f"{HOUSE}/bridge/request/device/configure_reporting", NEW)]
    assert marks.REPORTING_WAIT_PROP not in house.kept().pluginProps
    assert house.kept().pluginProps[marks.SETTINGS_WAIT_PROP] == OLD


def test_requests_lined_up_for_the_old_device_are_dropped_not_sent(house, logs):
    """Two entries are being put back when the user replaces the device:
    the first is with zigbee2mqtt already, the second has not gone."""
    plugin = house.plugin
    watts = dict(VOLTS, attribute="activePower")
    plugin._rewrite_props(house.old, lambda props: props.update(
        {rep.HELD_PROP: json.dumps([VOLTS, watts])}))
    assert plugin.menu_reapply_reporting({"targetDevice": "8701"}) is True
    assert _requests(house) == [
        (f"{HOUSE}/bridge/request/device/configure_reporting", OLD)]
    house.replace()
    _answer(house, status="ok")
    assert len(house.wire.sent) == 1, "the second was for the old plug: dropped"
    assert not plugin._reporting_busy(8701)
    assert logs.activity_has("Kettle Plug: 1 reporting request lined up for the "
                             "old device was dropped, not sent")
    # And the device is free to be sent its figures when the user asks.
    house.wire.sent.clear()
    assert plugin.menu_reapply_reporting({"targetDevice": "8701"}) is True
    assert _requests(house) == [
        (f"{HOUSE}/bridge/request/device/configure_reporting", NEW)]


def test_holding_new_figures_ends_the_reporting_wait(house):
    _with_settings(house)
    house.replace()
    result = house.plugin.menu_hold_reporting(
        {"targetDevice": "8701", "source": "figures",
         "figures": "1 haElectricalMeasurement rmsVoltage 30 900 5"})
    assert result is True
    assert marks.REPORTING_WAIT_PROP not in house.kept().pluginProps
    assert house.wire.sent == []


# ── What is refused ─────────────────────────────────────────────────────────

def test_the_box_must_be_ticked(house):
    assert house.refused(confirm=False) == "Tick 'Yes, move it' to go ahead."
    assert house.refused(confirm="false") == "Tick 'Yes, move it' to go ahead."


@pytest.mark.parametrize("new", ["", "none", None, "   "])
def test_a_new_device_must_be_chosen(house, new):
    assert house.refused(new=new) == (
        "Choose the zigbee2mqtt device that takes its place.")


def test_a_bridge_device_cannot_be_replaced(house):
    hub = house.make_device(8730, "Z2M Bridge (zigbee2mqtt)", "z2mCoordinator",
                            pluginProps={"mqtt_prefix": HOUSE})
    assert house.refused(hub) == ("'Z2M Bridge (zigbee2mqtt)' is a zigbee2mqtt bridge "
                                  "device, not a Zigbee device.")


def test_a_group_cannot_be_replaced(house):
    group = house.make_device(8731, "Lounge Lights", "z2mGroupLight",
                              pluginProps={"friendly_name": "Lounge Lights",
                                           "mqtt_prefix": HOUSE})
    assert house.refused(group) == ("'Lounge Lights' is a zigbee2mqtt group, which "
                                    "has no radio to replace.")


def test_a_split_out_device_cannot_be_replaced(house):
    part = house.make_device(8732, "Porch [Temperature]", "z2mTemperatureSecondary",
                             pluginProps={"primary_device_id": "1",
                                          "friendly_name": "Porch"})
    assert house.refused(part) == ("'Porch [Temperature]' is a split-out device. "
                                   "Choose the device it belongs to.")


def test_another_plugin_s_device_cannot_be_replaced(house):
    theirs = house.make_device(8733, "Their Plug", "z2mRelay",
                               pluginProps={"friendly_name": "x", "ieee_address": OTHER})
    theirs.pluginId = "com.example.other"
    assert house.refused(theirs) == "'Their Plug' is not a device of this plugin."


@pytest.mark.parametrize("value", ["", "none", None, "abc", "12345", 0])
def test_a_device_that_is_not_there_is_refused(house, value):
    result = house.plugin.menu_replace_device(
        {"targetDevice": value, "newDevice": NEW, "confirm": True})
    assert result[0] is False
    assert dict(result[2]) == {"targetDevice": "Choose a Zigbee device of this plugin."}


def test_the_device_it_already_is_is_refused(house):
    assert house.refused(new=OLD) == "That is the device 'Kettle Plug' already is."
    assert house.refused(new=OLD.upper().replace("0X", "0x")) == (
        "That is the device 'Kettle Plug' already is.")


def test_a_device_zigbee2mqtt_no_longer_lists_is_refused(house):
    assert house.refused(new=SPARE) == (
        "zigbee2mqtt's device list no longer holds that device. Run Refresh "
        "Device List from MQTT and choose again.")


def test_the_coordinator_is_refused(house):
    house.cache(_entry(HUB, "Coordinator", [], kind="Coordinator"))
    assert house.refused(new=HUB) == "That is the zigbee2mqtt coordinator, not a device."


@pytest.mark.parametrize("change", [
    {"definition": None},
    {"interview_completed": False},
    {"interview_state": "IN_PROGRESS"},
    {"interview_state": "FAILED"}])
def test_an_unfinished_interview_is_refused(house, change):
    house.cache(_entry(NEW, "Kettle Plug New", PLUG, **change))
    assert house.refused() == (
        "zigbee2mqtt has not finished interviewing the new device. Wait for it, "
        "or use Interview a Device Again, then try again.")


def test_a_new_device_of_another_kind_is_refused(house):
    house.cache(_entry(NEW, "Back Door", DOOR, kind="EndDevice"))
    assert house.refused() == (
        "'Kettle Plug' is a Z2M Relay, and the new device's features do not fit "
        "one, so it cannot take its place.")


def test_a_new_device_without_a_control_the_old_one_has_is_refused(house):
    bulb = house.add(8740, "Desk Bulb", "z2mLight", BULB, WHITE_BULB,
                     props={"has_brightness": True, "has_color_temp": True,
                            "has_color": False})
    house.cache(_entry(NEW, "Desk Bulb New", DIM_BULB))
    assert house.refused(bulb) == (
        "The new device has no colour temperature, which 'Desk Bulb' controls, "
        "so it cannot take its place.")
    # With the control it goes.
    house.cache(_entry(NEW, "Desk Bulb New", WHITE_BULB))
    assert house.replace(bulb) is True


def test_a_new_device_without_a_switch_channel_in_use_is_refused(house):
    house.make_device(8751, "Wall Switch [Channel L2]", "z2mRelayChannel",
                      pluginProps={"primary_device_id": "8750",
                                   "channel_endpoint": "l2",
                                   "secondary_reading": "channel_l2"})
    old = house.add(8750, "Wall Switch", "z2mRelay", SPARE, TWO_GANG,
                    props={"z2msec_channel_l2_id": "8751"})
    house.cache(_entry(NEW, "Wall Switch New", ONE_GANG))
    assert house.refused(old) == (
        "The new device has no switch channel L2 ('Wall Switch [Channel L2]'), "
        "which 'Wall Switch' controls, so it cannot take its place.")


def test_a_device_an_established_indigo_device_has_is_refused(house):
    house.add(8760, "Iron Plug", "z2mRelay", OTHER, PLUG)        # no stamp at all
    assert house.refused(new=OTHER) == (
        "The Indigo device 'Iron Plug' already has it, and the plugin did not "
        "make that device in the last 7 days. If 'Iron Plug' is not wanted, "
        "delete it and try again.")


@pytest.mark.parametrize("age_days, taken", [(0, True), (6.9, True), (7.1, False),
                                             (400, False), (-1, False)])
def test_only_a_device_the_plugin_made_in_the_last_week_is_taken_over(
        house, age_days, taken):
    house.copy(age_days=age_days)
    if taken:
        assert house.replace() is True
    else:
        assert "did not make that device in the last 7 days" in house.refused()


@pytest.mark.parametrize("stamp", ["", "soon", None, [], "nan", "inf", True])
def test_a_stamp_that_is_not_a_time_is_no_stamp(house, stamp):
    house.copy(props={marks.MADE_PROP: stamp})
    assert "did not make that device in the last 7 days" in house.refused()


def test_a_copy_with_split_out_devices_of_its_own_is_refused(house):
    house.make_device(8771, "Kettle Plug New [Channel L2]", "z2mRelayChannel",
                      pluginProps={"primary_device_id": "8702",
                                   "channel_endpoint": "l2"})
    house.copy(props={"z2msec_channel_l2_id": "8771"})
    assert house.refused() == (
        "The Indigo device made for it, 'Kettle Plug New', has split-out devices "
        "of its own. Untick them in its settings, then try again.")


def test_two_indigo_devices_bound_to_the_new_one_are_refused(house):
    house.copy()
    house.copy(dev_id=8703, name="Kettle Plug New copy", start=False)
    assert house.refused() == (
        "More than one Indigo device is bound to it ('Kettle Plug New' and "
        "'Kettle Plug New copy'). Delete the ones that are not wanted, then try "
        "again.")


def test_a_device_already_replaced_cannot_be_the_one_to_keep(house):
    copy = house.copy()
    house.replace()
    house.cache(_entry(SPARE, "Another Plug", PLUG))
    assert house.refused(indigo.devices[copy.id], new=SPARE) == (
        "'Kettle Plug New (replaced, safe to delete)' has itself been replaced: "
        "another Indigo device has its radio.")


# ── A device list entry out of shape ────────────────────────────────────────

MALFORMED = [
    None, 7, "text", [], {},
    {"ieee_address": NEW},
    {"ieee_address": NEW, "friendly_name": 12, "_mqtt_prefix": HOUSE},
    {"ieee_address": NEW, "friendly_name": "", "_mqtt_prefix": HOUSE},
    {"ieee_address": NEW, "friendly_name": "Odd", "_mqtt_prefix": None},
    {"ieee_address": 5, "friendly_name": "Odd", "_mqtt_prefix": HOUSE},
    {"ieee_address": NEW, "friendly_name": "Odd", "_mqtt_prefix": HOUSE,
     "definition": "none"},
    {"ieee_address": NEW, "friendly_name": "Odd", "_mqtt_prefix": HOUSE,
     "definition": {"exposes": "none"}, "interview_completed": True},
    {"ieee_address": NEW, "friendly_name": "Odd", "_mqtt_prefix": HOUSE,
     "definition": {"exposes": [None, 4, "x", {"type": "switch", "features": 9}],
                    "model": ["a"], "vendor": {"b": 1}},
     "interview_completed": True},
    {"ieee_address": NEW, "friendly_name": "Odd", "_mqtt_prefix": HOUSE,
     "definition": {}, "interview_state": 7, "type": 3},
]


@pytest.mark.parametrize("entry", MALFORMED, ids=[repr(e)[:40] for e in MALFORMED])
def test_an_entry_out_of_shape_is_refused_and_never_raises(house, entry, make_action):
    plugin = house.plugin
    plugin.bridge_devices[NEW] = entry
    before = house.snapshot()
    values = {"targetDevice": "8701", "newDevice": NEW, "confirm": True}
    plugin.list_replacement_devices(valuesDict=values)
    plugin.list_replace_summary(valuesDict=values)
    plugin.replace_choice_changed(dict(values))
    result = plugin.menu_replace_device(dict(values))
    assert result is not True and result[0] is False
    assert len(dict(result[2])) == 1
    ok, _values, errors = plugin.validateActionConfigUi(
        {"newDevice": NEW, "confirm": True}, "replaceDevice", 8701)
    assert ok is False and len(dict(errors)) == 1
    plugin.action_replace_device(
        make_action(props={"newDevice": NEW, "confirm": True}), house.old)
    assert house.snapshot() == before


def test_a_key_that_is_not_an_address_never_raises(house):
    house.plugin.bridge_devices[None] = _entry(SPARE, "Odd", PLUG)
    house.plugin.bridge_devices[42] = "junk"
    rows = house.plugin.list_replacement_devices(valuesDict={"targetDevice": "8701"})
    assert (NEW, "Kettle Plug New - Made Up PLUG-2, on zigbee2mqtt") in rows
    assert house.replace() is True


# ── What the dialog shows ───────────────────────────────────────────────────

def test_the_new_device_menu_lists_free_devices_and_fresh_copies_only(house):
    house.add(8760, "Iron Plug", "z2mRelay", OTHER, PLUG)             # established
    house.cache(_entry(SPARE, "Spare Plug", PLUG, interview_completed=False))
    house.cache(_entry(HUB, "Coordinator", [], kind="Coordinator"))
    house.cache(_entry(BULB, "Annex Bulb", DIM_BULB, prefix=ANNEX, model="BULB-1"))
    house.copy()
    rows = house.plugin.list_replacement_devices(valuesDict={"targetDevice": "8701"})
    assert rows == [
        (BULB, "Annex Bulb - Made Up BULB-1, on zigbee2mqtt_annex"),
        (NEW, "Kettle Plug New - Made Up PLUG-2, on zigbee2mqtt - Indigo device "
              "'Kettle Plug New' was made for it"),
        (SPARE, "Spare Plug - Made Up PLUG-2, on zigbee2mqtt - interview not finished")]
    # In the action's dialog the device comes as the target.
    assert house.plugin.list_replacement_devices(targetId=8701) == rows


def test_the_menus_say_so_when_there_is_nothing_to_choose(house):
    plugin = house.plugin
    assert plugin.list_replacement_devices(valuesDict={}) == [
        ("none", "-- choose the device to keep first --")]
    plugin.bridge_devices.clear()
    assert plugin.list_replacement_devices(valuesDict={"targetDevice": "8701"}) == [
        ("none", "-- no zigbee2mqtt device is free to take its place --")]
    assert plugin.list_replace_summary(valuesDict={}) == [
        ("none", "-- choose the device to keep --")]


def test_the_summary_shows_both_side_by_side(house):
    copy = house.copy(states={"lastSeen": "2026-12-08 08:00:00"})
    rows = house.plugin.list_replace_summary(
        valuesDict={"targetDevice": "8701", "newDevice": NEW})
    assert rows == [
        ("old", "Now: 'Kettle Plug' - Made Up PLUG-1, on zigbee2mqtt, last seen "
                "2026-12-01 09:15:00"),
        ("new", "New: 'Kettle Plug New' - Made Up PLUG-2, on zigbee2mqtt, last "
                "seen 2026-12-08 08:00:00"),
        ("copy", "'Kettle Plug New' was made for the new one: it is switched off "
                 "and renamed, never deleted"),
        ("ok", "'Kettle Plug' keeps its id, name, folder, triggers and settings")]
    assert indigo.devices[copy.id].enabled is True, "showing it changes nothing"


def test_the_summary_says_why_a_move_cannot_be_made(house):
    house.cache(_entry(NEW, "Back Door", DOOR, kind="EndDevice"))
    rows = house.plugin.list_replace_summary(
        valuesDict={"targetDevice": "8701", "newDevice": NEW})
    assert rows[0][0] == "old"
    assert rows[1] == ("new", "New: 'Back Door' - Made Up PLUG-2, on zigbee2mqtt, "
                              "last seen not known")
    assert rows[2] == ("why", "Cannot be moved: 'Kettle Plug' is a Z2M Relay, and "
                              "the new device's features do not fit one, so it "
                              "cannot take its place.")
    assert house.plugin.list_replace_summary(valuesDict={"targetDevice": "8701"})[-1] \
        == ("none", "-- choose the device that takes its place --")


def test_a_new_choice_clears_the_tick_and_a_choice_no_longer_offered(house):
    values = house.plugin.replace_choice_changed(
        {"targetDevice": "8701", "newDevice": NEW, "confirm": True})
    assert values == {"targetDevice": "8701", "newDevice": NEW, "confirm": False}
    values = house.plugin.replace_choice_changed(
        {"targetDevice": "8701", "newDevice": SPARE, "confirm": True})
    assert values["newDevice"] == "none" and values["confirm"] is False
    assert house.plugin.replace_choice_changed(None) is None


# ── The action ──────────────────────────────────────────────────────────────

def test_the_action_moves_the_device_it_is_given(house, make_action, logs):
    house.copy()
    house.plugin.action_replace_device(
        make_action(props={"newDevice": NEW, "confirm": True}), house.old)
    assert house.kept().pluginProps["ieee_address"] == NEW
    assert house.plugin.ieee_map[NEW] == 8701
    assert indigo.devices[8702].enabled is False
    assert house.wire.sent == []


@pytest.mark.parametrize("props, said", [
    ({"newDevice": NEW}, "Tick 'Yes, move it' to go ahead."),
    ({"newDevice": NEW, "confirm": "no"}, "Tick 'Yes, move it' to go ahead."),
    ({"confirm": True}, "Choose the zigbee2mqtt device that takes its place."),
    ({"newDevice": OLD, "confirm": True},
     "That is the device 'Kettle Plug' already is."),
    ({}, "Choose the zigbee2mqtt device that takes its place.")])
def test_the_action_refuses_in_the_log_and_changes_nothing(house, make_action, logs,
                                                           props, said):
    before = house.snapshot()
    house.plugin.action_replace_device(make_action(props=props), house.old)
    assert logs.at("WARNING") == [
        f"Kettle Plug: Replace a Device changed nothing: {said}"]
    assert house.snapshot() == before


def test_the_action_refuses_a_device_that_is_not_a_radio(house, make_action, logs):
    hub = house.make_device(8730, "Z2M Bridge (zigbee2mqtt)", "z2mCoordinator",
                            pluginProps={"mqtt_prefix": HOUSE})
    house.plugin.action_replace_device(
        make_action(props={"newDevice": NEW, "confirm": True}), hub)
    assert logs.at("WARNING") == [
        "Z2M Bridge (zigbee2mqtt): Replace a Device changed nothing: 'Z2M Bridge "
        "(zigbee2mqtt)' is a zigbee2mqtt bridge device, not a Zigbee device."]
    house.plugin.action_replace_device(
        make_action(props={"newDevice": NEW, "confirm": True}))      # no device at all
    assert logs.at("WARNING")[-1] == "Replace a Device: no device given."


def test_the_action_s_dialog_checks_every_field(house):
    check = house.plugin.validateActionConfigUi
    assert check({"newDevice": NEW, "confirm": True}, "replaceDevice", 8701)[0] is True
    ok, _values, errors = check({"newDevice": NEW, "confirm": False}, "replaceDevice", 8701)
    assert ok is False and dict(errors) == {"confirm": "Tick 'Yes, move it' to go ahead."}
    ok, _values, errors = check({"newDevice": "junk", "confirm": 1}, "replaceDevice", 8701)
    assert ok is False and "no longer holds that device" in errors["newDevice"]
    ok, _values, errors = check({}, "replaceDevice", 0)
    assert ok is False and errors["newDevice"] == "Choose a Zigbee device of this plugin."
    assert house.snapshot()[3] == []


# ── Nothing is published, and nothing happens by itself ─────────────────────

def test_nothing_is_ever_published_by_replace_a_device(house, make_action,
                                                       monkeypatch):
    plugin = house.plugin
    # Fire the start-up state request at once (audit N3): the 2-second timer
    # used to hide it, so an empty wire proved nothing about the restart.
    monkeypatch.setattr(plugin, "_schedule_state_request",
                        lambda _id, fname, type_id, prefix, dev_props=None:
                        plugin._request_state(fname, type_id, prefix, dev_props))
    _with_settings(house)
    plugin.pluginPrefs["putHeldReportingBack"] = True
    house.copy()
    values = {"targetDevice": "8701", "newDevice": NEW, "confirm": True}
    plugin.list_replacement_devices(valuesDict=values)
    plugin.list_replace_summary(valuesDict=values)
    plugin.replace_choice_changed(dict(values))
    plugin.validateActionConfigUi({"newDevice": NEW, "confirm": True},
                                  "replaceDevice", 8701)
    plugin.menu_replace_device(values)
    plugin._drain_queue()
    house.hears("Kettle Plug New", {"state": "ON", "power_outage_memory": "off"})
    _device_list(house)
    _steady(house)
    plugin.deviceStopComm(indigo.devices[8702])
    plugin.deviceStopComm(house.kept())
    plugin.deviceStartComm(house.kept())
    plugin._drain_queue()
    # The only thing on the wire is the ordinary start-up question to the
    # kept device, which now answers as the new plug.
    sent = [s for s in house.wire.sent if s[0] == "publish"]
    assert sent and all(topic.endswith("/Kettle Plug New/get")
                        for _kind, topic, _payload in sent), house.wire.sent
    assert [s for s in house.wire.sent if s[0] != "publish"] == []


def test_only_the_menu_item_and_the_action_can_start_a_move():
    callers = {}
    for path in sorted(SERVER_DIR.glob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for func in [n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef)]:
            for node in ast.walk(func):
                if isinstance(node, ast.Attribute) and node.attr in (
                        "_replace_device", "_retire_copy"):
                    callers.setdefault(node.attr, set()).add((path.name, func.name))
    assert callers["_replace_device"] == {
        ("z2m_replace.py", "menu_replace_device"),
        ("z2m_replace.py", "action_replace_device")}
    assert callers["_retire_copy"] == {("z2m_replace.py", "_replace_device")}


def test_the_plugin_never_deletes_a_device_for_a_replacement():
    tree = ast.parse((SERVER_DIR / "z2m_replace.py").read_text(encoding="utf-8"))
    names = {n.attr for n in ast.walk(tree) if isinstance(n, ast.Attribute)}
    assert "delete" not in names and "_publish" not in names
    assert "_bridge_request" not in names and "_publish_settings" not in names


# ── The dialogs ─────────────────────────────────────────────────────────────

def _fields(element):
    return {f.get("id"): f for f in element.iter("Field")}


def test_the_menu_item_is_declared_with_its_callbacks(plugin):
    root = ET.parse(SERVER_DIR / "MenuItems.xml").getroot()
    item = next(m for m in root.iter("MenuItem") if m.get("id") == "replaceDeviceMenu")
    assert item.findtext("Name") == "Replace a Device..."
    assert item.findtext("CallbackMethod") == "menu_replace_device"
    fields = _fields(item)
    assert list(fields) == ["targetDevice", "newDevice", "replaceSummary", "confirm",
                            "label_replace_warning", "label_replace_info"]
    assert fields["confirm"].findtext("Label") == "Yes, move it:"
    assert fields["confirm"].get("defaultValue") == "false"
    for field in fields.values():
        for tag in ("CallbackMethod",):
            if field.find(tag) is not None:
                assert callable(getattr(plugin, field.findtext(tag)))
        if field.find("List") is not None:
            assert callable(getattr(plugin, field.find("List").get("method")))
    # It sits with the other device tools, after Change Device Type.
    ids = [m.get("id") for m in root.iter("MenuItem")]
    assert ids.index("replaceDeviceMenu") == ids.index("changeDeviceTypeMenu") + 1


def test_the_action_is_declared_for_radios_only_and_has_no_ui_path(plugin):
    root = ET.parse(SERVER_DIR / "Actions.xml").getroot()
    action = next(a for a in root.iter("Action") if a.get("id") == "replaceDevice")
    other = next(a for a in root.iter("Action") if a.get("id") == "changeDeviceType")
    assert action.get("deviceFilter") == other.get("deviceFilter") == ACTION_TYPES
    assert action.get("uiPath") is None
    assert action.findtext("Name") == "Replace a Device"
    assert action.findtext("CallbackMethod") == "action_replace_device"
    assert list(_fields(action)) == ["newDevice", "replaceSummary", "confirm",
                                     "label_replace_warning"]
    assert callable(plugin.action_replace_device)


def test_both_dialogs_say_it_is_not_yet_proven():
    for xml, owner, ident in (("MenuItems.xml", "MenuItem", "replaceDeviceMenu"),
                              ("Actions.xml", "Action", "replaceDevice")):
        root = ET.parse(SERVER_DIR / xml).getroot()
        item = next(e for e in root.iter(owner) if e.get("id") == ident)
        warning = _fields(item)["label_replace_warning"].findtext("Label")
        assert warning.startswith("Built from the documents, not yet proven")
        assert "never deleted" in " ".join(
            f.findtext("Label") or "" for f in _fields(item).values())


def test_the_marks_are_plain_prop_names():
    """Indigo refuses a prop whose name starts with an underscore."""
    for name in (marks.MADE_PROP, marks.REPLACED_PROP, marks.SETTINGS_WAIT_PROP,
                 marks.REPORTING_WAIT_PROP):
        assert name.isascii() and name[0].isalpha()
    assert rp.COPY_SUFFIX == " (replaced, safe to delete)"
    assert marks.REPLACE_COPY_DAYS == 7
