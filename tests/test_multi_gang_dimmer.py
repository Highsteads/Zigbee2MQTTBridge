#! /usr/bin/env python
# -*- coding: utf-8 -*-
# Filename:    test_multi_gang_dimmer.py
# Description: v2.26.0 - a multi-gang dimmer: the device follows its first
#              channel, and each further channel can be a dimmer of its own.
# Author:      CliveS & Claude Opus 5.5
# Date:        10-12-2026
# Version:     1.0
"""There is no multi-gang dimmer in this house, so the fixture is built from
zigbee2mqtt's own documents: the device page for the Tuya TS110E_2gang_2
(https://www.zigbee2mqtt.io/devices/TS110E_2gang_2.html, read 10-12-2026)
lists two lights, on endpoints l1 and l2, each with state_<ch> (ON, OFF,
TOGGLE) and brightness_<ch> (0 to 254), set with {"state_l1": "ON"} and
{"brightness_l1": VALUE} on <name>/set, and no light without an endpoint.
The JSON shape of each light is zigbee-herdsman-converters'
e.light_brightness().withEndpoint(ch), which suffixes each feature's property
with the channel and stamps `endpoint` on the light and its features, as the
switch fixture in test_v2120_improvements.py does for a TS0002."""

from pathlib import Path
import xml.etree.ElementTree as ET

import indigo  # stub

PREFIX = "zigbee2mqtt"
SERVER = (Path(__file__).resolve().parent.parent / "Zigbee2MQTTBridge.indigoPlugin"
          / "Contents" / "Server Plugin")


def _light(endpoint=None):
    """A dimmable light, as e.light_brightness().withEndpoint(endpoint)."""
    sfx = f"_{endpoint}" if endpoint else ""
    features = [
        {"type": "binary", "name": "state", "label": "State", "access": 7,
         "property": f"state{sfx}", "value_on": "ON", "value_off": "OFF",
         "value_toggle": "TOGGLE"},
        {"type": "numeric", "name": "brightness", "label": "Brightness", "access": 7,
         "property": f"brightness{sfx}", "value_min": 0, "value_max": 254},
    ]
    entry = {"type": "light", "features": features}
    if endpoint:
        entry["endpoint"] = endpoint
        for feature in features:
            feature["endpoint"] = endpoint
    return entry


TS110E_2GANG = [
    _light("l1"), _light("l2"),
    {"type": "enum", "name": "power_on_behavior", "property": "power_on_behavior",
     "access": 7, "values": ["off", "previous", "on"]},
    {"type": "enum", "name": "switch_type_l1", "property": "switch_type_l1",
     "access": 7, "values": ["toggle", "state", "momentary"]},
]


def _published(plugin, monkeypatch):
    out = []
    plugin.mqtt_connected = True
    monkeypatch.setattr(plugin, "_publish", lambda t, p: out.append((t, p)) or True)
    return out


def _dimmer(plugin, make_device, dev_id=2610, exposes=None):
    dev = make_device(dev_id, "Hall Dimmer", "z2mLight",
                      pluginProps={"friendly_name": "Hall", "ieee_address": "0xdim",
                                   "mqtt_prefix": PREFIX, "has_brightness": True},
                      states={"onOffState": False, "brightnessLevel": 0})
    plugin.bridge_devices["0xdim"] = {"ieee_address": "0xdim", "friendly_name": "Hall",
                                      "_mqtt_prefix": PREFIX,
                                      "definition": {"exposes": exposes or TS110E_2GANG}}
    plugin.friendly_name_map[(PREFIX, "Hall")] = dev.id
    plugin.ieee_map["0xdim"] = dev.id
    return dev


def _channel(plugin, dev):
    plugin._sync_secondaries(dev, {"z2msec_channel_l2": "true"})
    return indigo.devices[plugin._secondary_dev_id(dev, "channel_l2")]


# ── layout and detection ─────────────────────────────────────────────────────

def test_layout_of_each_kind_of_light(plugin_mod):
    from z2m_detection import _light_layout
    assert _light_layout([_light()]) == ("", [])
    assert _light_layout(TS110E_2GANG) == ("_l1", ["l2"])
    assert _light_layout([_light(), _light("l1"), _light("l2")]) == ("", ["l1", "l2"])
    assert _light_layout([_light("l1"), _light("l2"), _light("l3")]) == ("_l1", ["l2", "l3"])
    assert _light_layout([]) == ("", [])
    assert _light_layout(None) == ("", [])
    assert _light_layout([None, "x", 7]) == ("", [])


def test_a_multi_gang_dimmer_is_still_a_light(plugin_mod):
    assert plugin_mod._detect_device_type(TS110E_2GANG, "TS110E_2gang_2") == "z2mLight"


# ── the device itself follows its first channel ──────────────────────────────

def test_the_device_follows_its_first_channel(plugin, make_device):
    dev = _dimmer(plugin, make_device)
    plugin._process_device_state("Hall", {"state_l1": "ON", "brightness_l1": 254,
                                          "state_l2": "OFF", "brightness_l2": 10},
                                 prefix=PREFIX)
    assert dev.states["onOffState"] is True
    assert dev.states["brightnessLevel"] == 100


def test_the_device_switches_and_dims_its_first_channel(plugin, make_device, make_action,
                                                       monkeypatch):
    dev = _dimmer(plugin, make_device)
    out = _published(plugin, monkeypatch)
    plugin.actionControlDimmer(make_action(deviceAction=indigo.kDimmerRelayAction.TurnOn), dev)
    plugin.actionControlDimmer(make_action(deviceAction=indigo.kDimmerRelayAction.SetBrightness,
                                           actionValue=50), dev)
    plugin.actionControlDimmer(make_action(deviceAction=indigo.kDeviceAction.RequestStatus),
                               dev)
    assert out[0] == (f"{PREFIX}/Hall/set", {"state_l1": "ON"})
    assert out[1][0] == f"{PREFIX}/Hall/set"
    assert set(out[1][1]) == {"brightness_l1", "state_l1"}
    assert out[1][1]["state_l1"] == "ON"
    assert out[2] == (f"{PREFIX}/Hall/get", {"state_l1": "", "brightness_l1": ""})


def test_the_fade_and_brightness_actions_use_the_first_channel(plugin, make_device,
                                                              make_action, monkeypatch):
    dev = _dimmer(plugin, make_device)
    out = _published(plugin, monkeypatch)
    plugin.action_fade_light(make_action(props={"brightness": "40", "seconds": "3"}), dev)
    plugin.action_set_brightness(make_action(props={"brightness": "0"}), dev)
    assert out[0][1].get("transition") == 3
    assert "state_l1" in out[0][1] and "brightness_l1" in out[0][1]
    assert "state" not in out[0][1]
    assert out[1][1] == {"brightness_l1": 1, "state_l1": "OFF"}   # 0% goes as 1 with OFF, as on a bulb


def test_an_ordinary_bulb_is_unchanged(plugin, make_device, make_action, monkeypatch):
    dev = _dimmer(plugin, make_device, exposes=[_light()])
    out = _published(plugin, monkeypatch)
    plugin.actionControlDimmer(make_action(deviceAction=indigo.kDimmerRelayAction.TurnOff), dev)
    plugin.actionControlDimmer(make_action(deviceAction=indigo.kDeviceAction.RequestStatus),
                               dev)
    assert out == [(f"{PREFIX}/Hall/set", {"state": "OFF"}),
                   (f"{PREFIX}/Hall/get", {"state": "", "brightness": ""})]
    plugin._process_device_state("Hall", {"state": "ON", "brightness": 127}, prefix=PREFIX)
    assert dev.states["onOffState"] is True
    assert plugin._offered_secondaries(dev) == []


def test_before_the_device_list_it_sends_plain_keys(plugin, make_device, make_action,
                                                    monkeypatch):
    dev = _dimmer(plugin, make_device)
    plugin.bridge_devices.clear()
    out = _published(plugin, monkeypatch)
    plugin.actionControlDimmer(make_action(deviceAction=indigo.kDimmerRelayAction.TurnOn), dev)
    assert out == [(f"{PREFIX}/Hall/set", {"state": "ON"})]


def test_a_light_with_a_plain_light_keeps_it_and_offers_every_channel(plugin, make_device,
                                                                      make_action,
                                                                      monkeypatch):
    dev = _dimmer(plugin, make_device, exposes=[_light(), _light("l1"), _light("l2")])
    out = _published(plugin, monkeypatch)
    plugin.actionControlDimmer(make_action(deviceAction=indigo.kDimmerRelayAction.TurnOn), dev)
    assert out == [(f"{PREFIX}/Hall/set", {"state": "ON"})]
    assert plugin._offered_secondaries(dev) == ["channel_l1", "channel_l2"]


# ── further channels ─────────────────────────────────────────────────────────

def test_the_second_channel_is_offered_and_made_as_a_dimmer(plugin, make_device, logs):
    dev = _dimmer(plugin, make_device)
    assert plugin._offered_secondaries(dev) == ["channel_l2"]
    child = _channel(plugin, dev)
    assert child.deviceTypeId == "z2mLightChannel"
    assert child.name == "Hall Dimmer [Channel L2]"
    assert child.pluginProps["channel_endpoint"] == "l2"
    assert child.id in indigo.device.groups.get(dev.id, set())
    notes = [m for m in logs.at("INFO") if "not yet proven" in m]
    assert len(notes) == 1 and "Hall Dimmer [Channel L2]" in notes[0]
    assert "issues" in notes[0]


def test_a_switch_channel_is_still_a_switch(plugin, make_device):
    from test_v2120_improvements import _two_gang
    dev = _two_gang(plugin, make_device, dev_id=2611)
    plugin._sync_secondaries(dev, {"z2msec_channel_l2": "true"})
    child = indigo.devices[plugin._secondary_dev_id(dev, "channel_l2")]
    assert child.deviceTypeId == "z2mRelayChannel"


def test_the_channel_follows_its_own_state_and_brightness(plugin, make_device, monkeypatch):
    monkeypatch.setattr(plugin, "_schedule_state_request", lambda *a, **k: None)
    dev = _dimmer(plugin, make_device)
    child = _channel(plugin, dev)
    plugin.deviceStartComm(child)
    assert plugin.friendly_name_map[(PREFIX, "Hall")] == dev.id, "a channel is not a radio"

    plugin._process_device_state("Hall", {"state_l1": "OFF", "brightness_l1": 200,
                                          "state_l2": "ON", "brightness_l2": 127},
                                 prefix=PREFIX)
    assert dev.states["onOffState"] is False
    assert child.states["onOffState"] is True
    assert child.states["brightnessLevel"] == 50
    assert child.states.get("lastUpdate")

    # A level alone, with the channel on, moves it.
    plugin._process_device_state("Hall", {"brightness_l2": 254}, prefix=PREFIX)
    assert child.states["brightnessLevel"] == 100
    # Off at level 0 reads 0; a junk word changes nothing.
    plugin._process_device_state("Hall", {"state_l2": "OFF"}, prefix=PREFIX)
    assert child.states["onOffState"] is False
    plugin._process_device_state("Hall", {"state_l2": "BOGUS"}, prefix=PREFIX)
    assert child.states["onOffState"] is False


def test_the_channel_switches_and_dims_its_own_channel(plugin, make_device, make_action,
                                                      monkeypatch):
    dev = _dimmer(plugin, make_device)
    child = _channel(plugin, dev)
    child.onState, child.brightness = True, 60
    out = _published(plugin, monkeypatch)
    for action in (
            make_action(deviceAction=indigo.kDimmerRelayAction.TurnOn),
            make_action(deviceAction=indigo.kDimmerRelayAction.Toggle),
            make_action(deviceAction=indigo.kDimmerRelayAction.SetBrightness, actionValue=0),
            make_action(deviceAction=indigo.kDimmerRelayAction.BrightenBy, actionValue=50),
            make_action(deviceAction=indigo.kDimmerRelayAction.DimBy, actionValue=10),
            make_action(deviceAction=indigo.kDeviceAction.RequestStatus)):
        plugin.actionControlDevice(action, child)
    assert out == [
        (f"{PREFIX}/Hall/set", {"state_l2": "ON"}),
        (f"{PREFIX}/Hall/set", {"state_l2": "OFF"}),
        (f"{PREFIX}/Hall/set", {"brightness_l2": 1, "state_l2": "OFF"}),
        (f"{PREFIX}/Hall/set", {"brightness_l2": 254, "state_l2": "ON"}),
        (f"{PREFIX}/Hall/set", {"brightness_l2": 127, "state_l2": "ON"}),
        (f"{PREFIX}/Hall/get", {"state_l2": "", "brightness_l2": ""}),
    ]


def test_the_channel_follows_a_rename_of_its_parent(plugin, make_device, make_action,
                                                   monkeypatch):
    dev = _dimmer(plugin, make_device)
    child = _channel(plugin, dev)
    props = dict(dev.pluginProps)
    props["friendly_name"] = "Front Hall"
    dev.replacePluginPropsOnServer(props)
    out = _published(plugin, monkeypatch)
    plugin.actionControlDimmer(make_action(deviceAction=indigo.kDimmerRelayAction.TurnOn),
                               child)
    assert out == [(f"{PREFIX}/Front Hall/set", {"state_l2": "ON"})]


def test_a_dimmer_channel_without_its_parent_sends_nothing(plugin, make_device, make_action,
                                                          monkeypatch, logs):
    child = make_device(2612, "Orphan [Channel L2]", "z2mLightChannel",
                        pluginProps={"primary_device_id": "999999",
                                     "channel_endpoint": "l2"})
    out = _published(plugin, monkeypatch)
    plugin.actionControlDevice(make_action(deviceAction=indigo.kDimmerRelayAction.TurnOn),
                               child)
    assert out == []
    assert any("cannot find the dimmer" in m for m in logs.at("ERROR"))


def test_a_colour_command_to_a_channel_is_refused(plugin, make_device, make_action,
                                                 monkeypatch, logs):
    dev = _dimmer(plugin, make_device)
    child = _channel(plugin, dev)
    out = _published(plugin, monkeypatch)
    plugin.actionControlDimmer(make_action(deviceAction=indigo.kDimmerRelayAction.SetColorLevels,
                                           actionValue={"whiteTemperature": 3000}), child)
    assert out == []
    assert any("no colour of its own" in m for m in logs.at("WARNING"))


def test_unticking_a_dimmer_channel_never_deletes_it(plugin, make_device):
    dev = _dimmer(plugin, make_device)
    child_id = _channel(plugin, dev).id
    plugin._sync_secondaries(dev, {"z2msec_channel_l2": "false"})
    assert child_id in indigo.devices
    assert "[UNUSED" in indigo.devices[child_id].name


def test_replace_names_a_dimmer_channel_the_new_radio_lacks(plugin, make_device):
    dev = _dimmer(plugin, make_device)
    child = _channel(plugin, dev)
    missing = plugin._controls_missing(dev, [_light()], {})
    assert any("dimmer channel L2" in m and child.name in m for m in missing)
    assert plugin._controls_missing(dev, TS110E_2GANG, {}) == []


def test_the_dimmer_channel_type_is_declared():
    node = ET.parse(SERVER / "Devices.xml").getroot().find("Device[@id='z2mLightChannel']")
    assert node is not None and node.get("type") == "dimmer"
    assert node.get("allowUserCreation") == "false"
    assert node.get("subType") == "indigo.kDimmerDeviceSubType.Dimmer"


def test_a_light_channel_is_a_secondary(plugin_mod):
    from z2m_secondary import SECONDARY_TYPE_IDS, is_secondary
    from indigo_stub import FakeDevice
    assert "z2mLightChannel" in SECONDARY_TYPE_IDS
    assert is_secondary(FakeDevice(id=1, name="x", deviceTypeId="z2mLightChannel"))
