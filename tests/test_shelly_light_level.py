#! /usr/bin/env python
# -*- coding: utf-8 -*-
# Filename:    test_shelly_light_level.py
# Description: v2.27.0 - the Shelly BLU H&T Display ZB's light level becomes a
#              state, and the extra light-level-only message zigbee2mqtt
#              publishes on <prefix>/<name>/level is let go quietly.
# Author:      CliveS & Claude Opus 5.5
# Date:        16-12-2026
# Version:     1.0
"""There is no such sensor in this house, so the fixture is built from
zigbee2mqtt's device page for the Shelly SBHT-103C
(https://www.zigbee2mqtt.io/devices/SBHT-103C.html, read 16-12-2026): battery
(%), temperature (C), humidity (%) and light_level (enum dark, twilight,
bright), each published and readable with /get, dark_threshold and
bright_threshold (lx, 0 to 65535, also settable) and identify (settable only).
The extra message on <name>/level, carrying the light level alone, is
described in autolog's 2026.1.12 release notes (MIT): it holds none of the
device's other readings. Its exact payload is not documented, so the test
sends {"light_level": ...}, the one field the notes say it carries.

Access bits follow zigbee-herdsman-converters: 1 published, 2 settable,
4 readable with /get.
"""

import pytest

import indigo  # stub

PREFIX = "zigbee2mqtt"

SBHT_103C = [
    {"type": "numeric", "name": "battery", "property": "battery", "access": 5,
     "unit": "%", "value_min": 0, "value_max": 100},
    {"type": "numeric", "name": "temperature", "property": "temperature", "access": 5,
     "unit": "°C"},
    {"type": "numeric", "name": "humidity", "property": "humidity", "access": 5,
     "unit": "%"},
    {"type": "enum", "name": "light_level", "property": "light_level", "access": 5,
     "values": ["dark", "twilight", "bright"]},
    {"type": "numeric", "name": "dark_threshold", "property": "dark_threshold",
     "access": 7, "unit": "lx", "value_min": 0, "value_max": 65535},
    {"type": "numeric", "name": "bright_threshold", "property": "bright_threshold",
     "access": 7, "unit": "lx", "value_min": 0, "value_max": 65535},
    {"type": "enum", "name": "identify", "property": "identify", "access": 2,
     "values": ["identify"]},
]


def _sensor(plugin, make_device, name="Lounge HT", dev_id=2711, ieee="0x00124b00deadbe80"):
    dev = make_device(dev_id, name, "z2mTemperatureSensor",
                      pluginProps={"friendly_name": name, "ieee_address": ieee,
                                   "mqtt_prefix": PREFIX, "has_temperature": True,
                                   "has_humidity": True, "has_battery": True})
    plugin.bridge_devices[ieee] = {"ieee_address": ieee, "friendly_name": name,
                                   "_mqtt_prefix": PREFIX,
                                   "definition": {"exposes": SBHT_103C}}
    plugin.friendly_name_map[(PREFIX, name)] = dev.id
    plugin.ieee_map[ieee] = dev.id
    return dev


def test_the_display_is_a_temperature_sensor(plugin_mod):
    assert plugin_mod._detect_device_type(SBHT_103C, "SBHT-103C") == "z2mTemperatureSensor"


def test_light_level_becomes_a_text_state(plugin, make_device, logs):
    dev = _sensor(plugin, make_device)
    plugin._process_message(f"{PREFIX}/Lounge HT",
                            {"temperature": 19.4, "humidity": 51, "battery": 88,
                             "light_level": "twilight", "dark_threshold": 50,
                             "bright_threshold": 400})
    assert dev.states["temperature"] == 19.4
    assert dev.states["lightLevel"] == "twilight"
    assert dev.pluginProps["dynamicKeyTypes"]
    plugin._process_message(f"{PREFIX}/Lounge HT", {"light_level": "bright"})
    assert dev.states["lightLevel"] == "bright"
    plugin._process_message(f"{PREFIX}/Lounge HT", {"light_level": "dark"})
    assert dev.states["lightLevel"] == "dark"
    assert logs.at("WARNING") == [] and logs.at("ERROR") == []


@pytest.mark.parametrize("debug", [False, True])
def test_the_level_message_is_let_go_quietly(plugin, make_device, logs, debug):
    plugin.debug = debug
    dev = _sensor(plugin, make_device)
    plugin._process_message(f"{PREFIX}/Lounge HT", {"temperature": 19.4,
                                                    "light_level": "dark"})
    writes = list(dev.state_writes)
    props = dict(dev.pluginProps)
    said = (list(logs.event), list(logs.activity))
    for level in ("bright", "twilight", "dark"):
        plugin._process_message(f"{PREFIX}/Lounge HT/level", {"light_level": level})
    # Nothing is written: the main message carries the light level too.
    assert dev.state_writes == writes
    assert dict(dev.pluginProps) == props
    assert dev.states["lightLevel"] == "dark"
    # And nothing is said, at any level, in either log.
    assert (logs.event, logs.activity) == said
    assert logs.at("WARNING") == [] and logs.at("ERROR") == []


def test_a_bare_string_on_the_level_topic_is_let_go_too(plugin, make_device, logs):
    _sensor(plugin, make_device)
    plugin._process_message(f"{PREFIX}/Lounge HT/level", "bright")
    plugin._process_message(f"{PREFIX}/Lounge HT/level", "")
    assert logs.at("WARNING") == [] and logs.at("ERROR") == []


def test_a_device_whose_own_name_ends_in_level_still_works(plugin, make_device, logs):
    """A friendly name may hold a slash. One called "Shed/level" is a device
    of its own, and its messages reach it, not the device called "Shed"."""
    shed = _sensor(plugin, make_device, name="Shed", dev_id=2712, ieee="0x00124b00deadbe81")
    level = make_device(2713, "Shed Level Switch", "z2mRelay",
                        pluginProps={"friendly_name": "Shed/level",
                                     "ieee_address": "0x00124b00deadbe82",
                                     "mqtt_prefix": PREFIX})
    plugin.friendly_name_map[(PREFIX, "Shed/level")] = level.id
    plugin.ieee_map["0x00124b00deadbe82"] = level.id
    shed_writes = list(shed.state_writes)
    plugin._process_message(f"{PREFIX}/Shed/level", {"state": "ON", "linkquality": 120})
    assert indigo.devices[level.id].states["onOffState"] is True
    assert shed.state_writes == shed_writes
    plugin._process_message(f"{PREFIX}/Shed/level", {"state": "OFF"})
    assert indigo.devices[level.id].states["onOffState"] is False
    assert logs.at("WARNING") == [] and logs.at("ERROR") == []
