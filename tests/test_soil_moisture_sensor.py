#! /usr/bin/env python
# -*- coding: utf-8 -*-
# Filename:    test_soil_moisture_sensor.py
# Description: v2.27.0 - a soil moisture sensor is made a Z2M Soil Moisture
#              Sensor, whose main value is its soil moisture in %, keeping air
#              temperature and humidity as states of their own. Devices that
#              exist keep their type.
# Author:      CliveS & Claude Opus 5.5
# Date:        16-12-2026
# Version:     1.0
"""There is no soil sensor in this house, so the fixtures are built from
zigbee2mqtt's own device pages, read 16-12-2026:

* HOBEIAN ZG-303Z (https://www.zigbee2mqtt.io/devices/ZG-303Z.html) exposes
  water_warning (enum none/alarm, read only), temperature (C), humidity (%),
  soil_moisture (%), all published and read only, then temperature_unit
  (enum celsius/fahrenheit), temperature_calibration, humidity_calibration,
  soil_calibration, temperature_sampling, soil_sampling and soil_warning,
  each published and settable, and battery (%).
* Third Reality 3RSM0347Z (https://www.zigbee2mqtt.io/devices/3RSM0347Z.html)
  exposes battery, temperature and soil_moisture, each published and
  readable with /get, plus three settable calibrations. zigbee2mqtt itself
  lists no humidity for it. autolog's 2026.1.12 release notes (MIT) say the
  external converter some users add sends the same value as both
  soil_moisture and humidity, so a payload of that shape is tested too.

Access bits follow zigbee-herdsman-converters: 1 published, 2 settable,
4 readable with /get.
"""

from pathlib import Path
import xml.etree.ElementTree as ET

import pytest

import indigo  # stub
import z2m_change_type
import z2m_state_processing as sp

PREFIX = "zigbee2mqtt"
SERVER = (Path(__file__).resolve().parent.parent / "Zigbee2MQTTBridge.indigoPlugin"
          / "Contents" / "Server Plugin")
ISSUES = "https://github.com/Highsteads/Zigbee2MQTTBridge/issues"


def _num(name, access=1, unit=None, lo=None, hi=None):
    item = {"type": "numeric", "name": name, "property": name, "access": access}
    if unit:
        item["unit"] = unit
    if lo is not None:
        item["value_min"], item["value_max"] = lo, hi
    return item


def _enum(name, values, access=1):
    return {"type": "enum", "name": name, "property": name, "access": access,
            "values": list(values)}


ZG_303Z = [
    _enum("water_warning", ["none", "alarm"]),
    _num("temperature", unit="°C"),
    _num("humidity", unit="%"),
    _num("soil_moisture", unit="%"),
    _enum("temperature_unit", ["celsius", "fahrenheit"], access=3),
    _num("temperature_calibration", 3, "°C", -2, 2),
    _num("humidity_calibration", 3, "%", -30, 30),
    _num("soil_calibration", 3, "%", -30, 30),
    _num("temperature_sampling", 3, "s", 5, 3600),
    _num("soil_sampling", 3, "s", 5, 3600),
    _num("soil_warning", 3, "%", 0, 100),
    _num("battery", unit="%", lo=0, hi=100),
]

THIRD_REALITY_3RSM0347Z = [
    _num("battery", 5, "%", 0, 100),
    _num("temperature", 5, "°C"),
    _num("soil_moisture", 5, "%"),
    _num("celsius_degree_calibration", 7, "°C", -200, 200),
    _num("humidity_calibration", 7, "%", -100, 100),
    _num("fahrenheit_degree_calibration", 7, "°F", -200, 200),
]


def _soil(plugin, make_device, exposes=ZG_303Z, dev_id=2701, name="Tomatoes",
          ieee="0x00124b00deadbe70"):
    props = plugin._build_plugin_props(
        "z2mSoilSensor", {"friendly_name": name, "ieee_address": ieee},
        {"vendor": "Example", "model": "Model", "exposes": exposes}, exposes)
    props["mqtt_prefix"] = PREFIX
    dev = make_device(dev_id, name, "z2mSoilSensor", pluginProps=dict(props))
    plugin.bridge_devices[ieee] = {"ieee_address": ieee, "friendly_name": name,
                                   "_mqtt_prefix": PREFIX,
                                   "definition": {"exposes": exposes}}
    plugin.friendly_name_map[(PREFIX, name)] = dev.id
    plugin.ieee_map[ieee] = dev.id
    return dev


# ── which type a new device is given ─────────────────────────────────────────

@pytest.mark.parametrize("exposes, model", [(ZG_303Z, "ZG-303Z"),
                                            (THIRD_REALITY_3RSM0347Z, "3RSM0347Z")])
def test_a_soil_sensor_is_made_a_soil_moisture_sensor(plugin_mod, exposes, model):
    assert plugin_mod._detect_device_type(exposes, model) == "z2mSoilSensor"


def test_a_sensor_without_soil_moisture_is_unchanged(plugin_mod):
    air = [_num("temperature", unit="°C"), _num("humidity", unit="%"),
           _num("battery", unit="%")]
    assert plugin_mod._detect_device_type(air, "SNZB-02") == "z2mTemperatureSensor"


def test_a_leak_or_contact_still_wins_over_soil_moisture(plugin_mod):
    leak = [{"type": "binary", "name": "water_leak", "property": "water_leak",
             "access": 1}, _num("soil_moisture", unit="%")]
    assert plugin_mod._detect_device_type(leak, "") == "z2mWaterLeakSensor"


def test_soil_moisture_with_contact_and_leak_is_not_a_soil_sensor(plugin_mod):
    """A contact or a leak takes the device's on/off, so either one keeps the
    kind it had before 2.27.0, whatever else it reports."""
    contact = {"type": "binary", "name": "contact", "property": "contact", "access": 1}
    leak = {"type": "binary", "name": "water_leak", "property": "water_leak", "access": 1}
    soil = _num("soil_moisture", unit="%")
    both = plugin_mod._detect_device_type([contact, leak, soil], "")
    assert both not in ("z2mSoilSensor", None)
    assert plugin_mod._detect_device_type([contact, leak], "") == both
    only_contact = plugin_mod._detect_device_type([contact, soil], "")
    assert only_contact != "z2mSoilSensor"
    assert only_contact == plugin_mod._detect_device_type([contact], "")


def test_the_capabilities_name_soil_moisture_first(plugin, plugin_mod):
    props = plugin._build_plugin_props(
        "z2mSoilSensor", {"friendly_name": "Pot"}, {"exposes": ZG_303Z}, ZG_303Z)
    assert props["has_soil_moisture"] is True
    assert props["has_temperature"] is True and props["has_humidity"] is True
    assert props["has_battery"] is True and props["has_illuminance"] is False
    assert props["capabilities_display"].startswith("soil moisture")
    third = plugin._build_plugin_props(
        "z2mSoilSensor", {"friendly_name": "Pot"},
        {"exposes": THIRD_REALITY_3RSM0347Z}, THIRD_REALITY_3RSM0347Z)
    assert third["has_humidity"] is False and third["has_soil_moisture"] is True


# ── Devices.xml: the main value is soil moisture ─────────────────────────────

def test_the_type_shows_soil_moisture_as_its_main_value():
    root = ET.parse(SERVER / "Devices.xml").getroot()
    device = next(d for d in root if d.get("id") == "z2mSoilSensor")
    assert device.get("type") == "sensor"
    assert device.findtext("UiDisplayStateId") == "soilMoisture"
    states = {s.get("id"): s.findtext("ValueType") for s in device.iter("State")}
    assert states["soilMoisture"] == "Float"
    for kept in ("temperature", "humidity", "illuminance", "battery"):
        assert kept in states
    assert device.findtext("Name") == z2m_change_type.TYPE_NAMES["z2mSoilSensor"]


# ── readings ─────────────────────────────────────────────────────────────────

def test_soil_moisture_is_the_main_value_in_percent(plugin, make_device):
    dev = _soil(plugin, make_device)
    plugin._process_device_state("Tomatoes", {"soil_moisture": 41.27, "temperature": 12.34,
                                              "humidity": 77, "battery": 90,
                                              "water_warning": "none"},
                                 prefix=PREFIX)
    assert dev.states["soilMoisture"] == 41.3
    assert dev.states["soilMoisture.ui"] == "41.3 %"
    assert dev.states["temperature"] == 12.3
    assert dev.states["humidity"] == 77.0
    assert dev.states["battery"] == 90
    # Anything else the device sends is still kept, as on every type.
    assert dev.states["waterWarning"] == "none"


def test_humidity_carrying_the_same_value_does_not_replace_soil_moisture(plugin, make_device):
    """The 3RSM0347Z with the converter some users add sends the same figure
    twice: both states get it, and the main value stays soil moisture."""
    dev = _soil(plugin, make_device, THIRD_REALITY_3RSM0347Z)
    plugin._process_device_state("Tomatoes", {"soil_moisture": 55, "humidity": 55,
                                              "temperature": 9.5}, prefix=PREFIX)
    assert dev.states["soilMoisture"] == 55.0
    assert dev.states["humidity"] == 55.0
    plugin._process_device_state("Tomatoes", {"humidity": 20}, prefix=PREFIX)
    assert dev.states["soilMoisture"] == 55.0


def test_an_unreadable_soil_moisture_is_no_reading(plugin, make_device, logs):
    dev = _soil(plugin, make_device)
    plugin._process_device_state("Tomatoes", {"soil_moisture": 30}, prefix=PREFIX)
    plugin._process_device_state("Tomatoes", {"soil_moisture": "wet"}, prefix=PREFIX)
    plugin._process_device_state("Tomatoes", {"soil_moisture": None}, prefix=PREFIX)
    assert dev.states["soilMoisture"] == 30.0
    assert logs.at("ERROR") == []


def test_soil_moisture_is_not_also_made_a_dynamic_state(plugin, make_device):
    dev = _soil(plugin, make_device)
    plugin._process_device_state("Tomatoes", {"soil_moisture": 30}, prefix=PREFIX)
    assert "soilMoisture" not in (dev.pluginProps.get("seenDynamicKeys") or "").split(",")


# ── the once-per-device line ─────────────────────────────────────────────────

def _start(plugin, monkeypatch, dev):
    monkeypatch.setattr(plugin, "_schedule_state_request", lambda *a, **k: None)
    plugin.deviceStartComm(dev)


def test_the_not_yet_proven_line_is_said_once_per_soil_sensor(plugin, make_device,
                                                              monkeypatch, logs):
    dev = _soil(plugin, make_device)
    _start(plugin, monkeypatch, dev)
    said = [m for m in logs.event_messages if "not yet proven" in m]
    assert len(said) == 1
    assert "Tomatoes" in said[0] and "soil moisture sensor" in said[0]
    assert "zigbee2mqtt's documents" in said[0] and ISSUES in said[0]
    assert dev.pluginProps[sp.SOIL_NOTED_PROP] is True
    _start(plugin, monkeypatch, dev)
    _start(plugin, monkeypatch, dev)
    assert len([m for m in logs.event_messages if "not yet proven" in m]) == 1
    assert logs.at("WARNING") == [] and logs.at("ERROR") == []


def test_other_sensors_are_never_given_the_line(plugin, make_device, monkeypatch, logs):
    dev = make_device(2702, "Hall Temp", "z2mTemperatureSensor",
                      pluginProps={"friendly_name": "Hall Temp", "mqtt_prefix": PREFIX})
    _start(plugin, monkeypatch, dev)
    assert not [m for m in logs.event_messages if "not yet proven" in m]
    assert sp.SOIL_NOTED_PROP not in dev.pluginProps


def test_the_line_is_not_said_when_it_could_not_be_remembered(plugin, make_device,
                                                             monkeypatch, logs):
    dev = _soil(plugin, make_device)

    def refuse(_props):
        raise RuntimeError("the server would not take the props")

    monkeypatch.setattr(dev, "replacePluginPropsOnServer", refuse)
    plugin._note_unproven_soil_sensor(dev)
    assert not [m for m in logs.event_messages if "not yet proven" in m]


# ── creation, and devices that exist ─────────────────────────────────────────

@pytest.fixture
def house(plugin, monkeypatch):
    from indigo_stub import DeviceShim
    monkeypatch.setattr(indigo, "device", DeviceShim(indigo.devices), raising=False)
    monkeypatch.setattr(indigo.devices, "folders", type(indigo.devices.folders)())
    return plugin


def test_a_new_soil_sensor_is_created_as_one(house):
    entry = {"ieee_address": "0x00124b00deadbe71", "friendly_name": "Basil",
             "type": "EndDevice", "interview_completed": True,
             "interview_state": "SUCCESSFUL", "_mqtt_prefix": PREFIX,
             "definition": {"exposes": ZG_303Z, "model": "ZG-303Z", "vendor": "HOBEIAN"}}
    assert house._try_create_device(entry, 0, set()) == "created"
    made = [d for d in indigo.devices if d.name == "Basil"]
    assert len(made) == 1 and made[0].deviceTypeId == "z2mSoilSensor"
    assert made[0].pluginProps["has_soil_moisture"] is True


def test_a_soil_sensor_made_before_2_27_keeps_its_type(plugin, make_device, logs):
    """Nothing changes a device's type by itself: one made as a temperature
    sensor stays one, its soil moisture a state of its own as before."""
    dev = make_device(2703, "Old Pot", "z2mTemperatureSensor",
                      pluginProps={"friendly_name": "Old Pot", "mqtt_prefix": PREFIX,
                                   "ieee_address": "0x00124b00deadbe72",
                                   "has_temperature": True})
    plugin.bridge_devices["0x00124b00deadbe72"] = {
        "ieee_address": "0x00124b00deadbe72", "friendly_name": "Old Pot",
        "_mqtt_prefix": PREFIX, "definition": {"exposes": ZG_303Z}}
    plugin.friendly_name_map[(PREFIX, "Old Pot")] = dev.id
    plugin.ieee_map["0x00124b00deadbe72"] = dev.id
    plugin._process_device_state("Old Pot", {"soil_moisture": 33, "temperature": 8},
                                 prefix=PREFIX)
    assert indigo.devices[dev.id].deviceTypeId == "z2mTemperatureSensor"
    assert dev.states["temperature"] == 8.0
    assert dev.states["soilMoisture"] == 33


def test_change_device_type_offers_the_new_type(plugin_mod):
    assert "z2mSoilSensor" in z2m_change_type.types_that_fit(ZG_303Z)
    assert "z2mSoilSensor" in z2m_change_type.types_that_fit(THIRD_REALITY_3RSM0347Z)
    air = [_num("temperature", unit="°C")]
    assert "z2mSoilSensor" not in z2m_change_type.types_that_fit(air)
