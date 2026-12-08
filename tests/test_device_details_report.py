#! /usr/bin/env python
# -*- coding: utf-8 -*-
# Filename:    test_device_details_report.py
# Description: Report Device Details... writes one block holding everything a
#              forum helper asks about a device, from the plugin's copy of
#              zigbee2mqtt's device list and settings only. It asks the device
#              and zigbee2mqtt nothing, adds no secret, and says plainly when
#              zigbee2mqtt does not support the device or has not finished
#              interviewing it.
# Author:      CliveS & Claude Opus 5.5
# Date:        07-12-2026
# Version:     1.0
"""Feature batch F1, gap 4. The device entry is made up in the shape of
zigbee2mqtt's documented bridge/devices (docs mqtt_topics.md)."""

import pytest

import indigo  # stub

HOUSE = "zigbee2mqtt"
IEEE  = "0x00124b00deadbe71"
COORD = "0x00124b00deadbe00"

EXPOSES = [
    {"type": "light", "features": [
        {"name": "state", "property": "state", "type": "binary", "access": 7,
         "value_on": "ON", "value_off": "OFF"},
        {"name": "brightness", "property": "brightness", "type": "numeric",
         "access": 7, "value_min": 0, "value_max": 254}]},
    {"name": "power_on_behavior", "property": "power_on_behavior", "type": "enum",
     "access": 7, "values": ["off", "on", "toggle", "previous"]},
    {"name": "linkquality", "property": "linkquality", "type": "numeric",
     "access": 1, "unit": "lqi"},
]


def _entry(**over):
    entry = {
        "ieee_address": IEEE, "type": "Router", "network_address": 12345,
        "supported": True, "disabled": False, "friendly_name": "Hall Lamp",
        "description": "by the stairs", "power_source": "Mains (single phase)",
        "software_build_id": "1.104.2", "date_code": "20230209",
        "model_id": "LCT015", "manufacturer": "Made Up Lighting",
        "interview_completed": True, "interview_state": "SUCCESSFUL",
        "endpoints": {"11": {
            "bindings": [{"cluster": "genOnOff",
                          "target": {"type": "endpoint", "ieee_address": COORD,
                                     "endpoint": 1}},
                         {"cluster": "genLevelCtrl", "target": {"type": "group", "id": 5}}],
            "configured_reportings": [{"cluster": "genOnOff", "attribute": "onOff",
                                       "minimum_report_interval": 0,
                                       "maximum_report_interval": 3600,
                                       "reportable_change": 0}],
            "clusters": {"input": ["genBasic", "genOnOff", "genLevelCtrl"],
                         "output": ["genOta"]},
            "scenes": []}},
        "definition": {"model": "9290012573A", "vendor": "Made Up Lighting",
                       "description": "White and colour bulb E27",
                       "exposes": EXPOSES, "supports_ota": True},
        "_mqtt_prefix": HOUSE,
    }
    entry.update(over)
    return entry


INFO = {"version": "2.6.3",
        "config": {"mqtt": {"base_topic": HOUSE, "user": "made-up-user"},
                   "devices": {IEEE: {"friendly_name": "Hall Lamp", "transition": 1,
                                      "retain": False,
                                      "made_up_password": "never-shown-1",
                                      "install_code": "never-shown-2"}}}}


@pytest.fixture
def lamp(plugin, make_device):
    dev = make_device(8601, "Hall Lamp", "z2mLight",
                      pluginProps={"friendly_name": "Hall Lamp", "ieee_address": IEEE,
                                   "mqtt_prefix": HOUSE, "has_brightness": True,
                                   "has_color": False, "has_color_temp": False,
                                   "z2mset_power_on_behavior": "previous"},
                      states={"lastSeen": "2026-12-07 10:15:00", "linkQuality": 132,
                              "powerOnBehavior": "previous", "availability": "online"})
    plugin.bridge_devices = {IEEE: _entry()}
    plugin._bridge_info_cache[HOUSE] = INFO
    plugin.ieee_map[IEEE] = dev.id
    plugin.friendly_name_map[(HOUSE, "Hall Lamp")] = dev.id
    plugin._availability_cache[(HOUSE, "Hall Lamp")] = "online"
    return dev


def _report(plugin, chosen, logs):
    before = len(logs.event)
    assert plugin.menu_report_device(indigo.Dict({"targetDevice": chosen}),
                                     "reportDeviceDetailsMenu") is True
    new = logs.event[before:]
    assert len(new) == 1, "the report is one block"
    return new[0][1]


def test_the_report_holds_what_a_helper_asks_for(plugin, lamp, logs):
    block = _report(plugin, str(lamp.id), logs)
    for needed in ("9290012573A", "Made Up Lighting", "White and colour bulb E27",
                   "by the stairs", "1.104.2", "20230209", "Mains (single phase)",
                   "SUCCESSFUL", IEEE, "12345", "genBasic", "genOta",
                   "genOnOff", "genLevelCtrl", "group 5", "onOff", "3600",
                   "brightness", "power_on_behavior", "transition", "online",
                   "2026-12-07 10:15:00", "132", "z2mLight", str(lamp.id),
                   "has_brightness"):
        assert needed in block, needed
    assert "can be set" in block and "can be asked for" in block
    assert "agrees" in block
    assert block.isascii()


def test_the_report_adds_no_secret(plugin, lamp, logs):
    plugin.pluginPrefs["mqtt_password"] = "made-up-broker-password"
    block = _report(plugin, str(lamp.id), logs)
    for secret in ("never-shown-1", "never-shown-2", "made-up-broker-password",
                   "network_key"):
        assert secret not in block


def test_an_unsupported_device_is_said_plainly(plugin, lamp, logs):
    plugin.bridge_devices[IEEE] = _entry(supported=False)
    block = _report(plugin, str(lamp.id), logs)
    assert "does not support" in block


def test_an_unfinished_interview_is_said_plainly(plugin, lamp, logs):
    plugin.bridge_devices[IEEE] = _entry(interview_state="FAILED",
                                         interview_completed=False,
                                         definition={"model": "", "exposes": []})
    block = _report(plugin, str(lamp.id), logs)
    assert "has not finished interviewing" in block


def test_a_device_with_no_indigo_device_can_be_reported(plugin, logs):
    plugin.bridge_devices = {IEEE: _entry(friendly_name="Shed Lamp")}
    rows = dict(plugin.list_report_devices())
    value = next(v for v, label in rows.items() if "Shed Lamp" in label)
    block = _report(plugin, value, logs)
    assert "9290012573A" in block
    assert "no Indigo device" in block


def test_the_list_offers_devices_and_zigbee2mqtt_only_ones_but_no_coordinator(
        plugin, lamp, make_device):
    make_device(8609, "Z2M Bridge", "z2mCoordinator", pluginProps={"mqtt_prefix": HOUSE})
    plugin.bridge_devices["0x00124b00deadbe72"] = _entry(
        ieee_address="0x00124b00deadbe72", friendly_name="Shed Lamp")
    labels = [label for _value, label in plugin.list_report_devices()]
    assert "Hall Lamp" in labels
    assert any("Shed Lamp" in label for label in labels)
    assert not any("Z2M Bridge" in label for label in labels)
    assert all("," not in value for value, _label in plugin.list_report_devices())


def test_an_indigo_device_zigbee2mqtt_does_not_list_still_gets_its_indigo_side(
        plugin, lamp, logs):
    plugin.bridge_devices = {}
    block = _report(plugin, str(lamp.id), logs)
    assert "has no entry" in block
    assert "z2mLight" in block


def test_nothing_is_asked_of_zigbee2mqtt(plugin, lamp, logs, monkeypatch):
    sent = []
    monkeypatch.setattr(plugin, "_publish", lambda *a, **k: sent.append(a) or True)
    _report(plugin, str(lamp.id), logs)
    assert sent == []


@pytest.mark.parametrize("odd", [
    {"endpoints": "x", "definition": {"exposes": "x"}},
    {"endpoints": {"1": None}, "definition": None, "network_address": None},
    {"endpoints": {"1": {"bindings": [None, 5], "configured_reportings": "x",
                         "clusters": {"input": None}}},
     "definition": {"exposes": [None, {"features": "x"}, 7]}},
])
def test_odd_fields_are_refused_without_an_exception(plugin, lamp, logs, odd):
    plugin.bridge_devices[IEEE] = _entry(**odd)
    plugin._bridge_info_cache[HOUSE] = {"config": "odd"}
    block = _report(plugin, str(lamp.id), logs)
    assert "could not be read" not in block, "each odd field is handled, not caught"
    assert "Indigo:" in block


@pytest.mark.parametrize("chosen", ["", "none", "abc", "999999", "ieee:0xnothing"])
def test_no_device_chosen_says_so(plugin, lamp, logs, chosen):
    assert plugin.menu_report_device(indigo.Dict({"targetDevice": chosen}),
                                     "reportDeviceDetailsMenu") is True
    assert logs.event_has("No device chosen", level="WARNING")


# ── F1 audit: secrets, refusals, the value limit and plain ASCII ─────────────

def _options(plugin, **options):
    info = {"config": {"devices": {IEEE: dict({"friendly_name": "Hall Lamp"}, **options)}}}
    plugin._bridge_info_cache[HOUSE] = info


@pytest.mark.parametrize("name", ["pin", "PIN", "doorPin", "pin_code", "user_code",
                                  "wifi_pass", "passphrase", "pwd", "psk", "PSK",
                                  "admin-pwd", "userCode"])
def test_an_option_named_for_a_code_or_passphrase_is_left_out(plugin, lamp, logs, name):
    _options(plugin, **{name: "made-up-4321"})
    block = _report(plugin, str(lamp.id), logs)
    assert "made-up-4321" not in block and "1 more left out" in block


@pytest.mark.parametrize("name", ["mapping", "bypass_time", "spin_speed", "pinging",
                                  "transition", "compass"])
def test_an_ordinary_option_is_still_shown(plugin, lamp, logs, name):
    _options(plugin, **{name: "made-up-value"})
    assert f"{name} made-up-value" in _report(plugin, str(lamp.id), logs)


def test_a_secret_nested_inside_an_option_is_stripped(plugin, lamp, logs):
    _options(plugin, homeassistant={"name": "Lamp", "PIN": "made-up-9911",
                                    "extra": [{"api_token": "made-up-tok",
                                               "wifi": {"psk": "made-up-psk", "ssid": "x"}}]})
    block = _report(plugin, str(lamp.id), logs)
    for secret in ("made-up-9911", "made-up-tok", "made-up-psk"):
        assert secret not in block
    assert '"name": "Lamp"' in block and '"ssid": "x"' in block


def test_a_managed_setting_named_for_a_code_keeps_its_value_out(plugin, lamp, logs):
    lamp.pluginProps["z2mset_pin_code__pin_code"] = "4321"
    lamp.pluginProps["z2mset_auto_relock_time"] = "30"
    block = _report(plugin, str(lamp.id), logs)
    assert "4321" not in block
    assert "Managed setting pin_code__pin_code: kept (its value is not shown)" in block
    assert "Managed setting auto_relock_time: kept at 30" in block


def test_a_long_option_value_is_cut_at_the_limit(plugin, lamp, logs):
    import z2m_device_report
    _options(plugin, note="n" * 500, table={"rows": ["r" * 50] * 20})
    block = _report(plugin, str(lamp.id), logs)
    assert "n" * z2m_device_report.VALUE_LIMIT + " ... (cut)" in block
    assert "n" * (z2m_device_report.VALUE_LIMIT + 1) not in block
    assert block.count("... (cut)") == 2


def test_the_report_is_refused_for_what_is_not_a_radio_of_ours(plugin, lamp, logs,
                                                               make_device):
    stranger = make_device(8602, "Somebody's Lamp", "z2mLight",
                           pluginProps={"friendly_name": "Hall Lamp", "ieee_address": IEEE})
    stranger.pluginId = "com.example.another-plugin"
    coordinator = make_device(8603, "Bridge", "z2mCoordinator",
                              pluginProps={"mqtt_prefix": HOUSE})
    group = make_device(8604, "All Lamps", "z2mGroupLight",
                        pluginProps={"friendly_name": "All Lamps", "mqtt_prefix": HOUSE})
    split = make_device(8605, "Hall Lamp Temperature", "z2mTemperatureSecondary",
                        pluginProps={"parent_device_id": str(lamp.id)})
    for dev in (stranger, coordinator, group, split):
        before = len(logs.event)
        plugin.menu_report_device(indigo.Dict({"targetDevice": str(dev.id)}),
                                  "reportDeviceDetailsMenu")
        said = logs.event[before:]
        assert len(said) == 1 and said[0][0] == "WARNING", dev.name
        assert "No device chosen" in said[0][1]


def test_the_report_reaches_the_event_log_as_plain_ascii(plugin, lamp, logs):
    exposes = EXPOSES + [
        {"name": "temperature", "property": "temperature", "type": "numeric",
         "access": 1, "unit": "°C", "label": "Température"},
        {"name": "pm25", "property": "pm25", "type": "numeric", "access": 1,
         "unit": "µg/m³"}]
    plugin.bridge_devices[IEEE] = _entry(
        description="by the stairs – café side ☃",
        definition={"model": "9290012573A", "vendor": "Made Up Lighting",
                    "description": "Bulb", "exposes": exposes})
    block = _report(plugin, str(lamp.id), logs)
    assert block.isascii()
    assert "degC" in block and "ug/m3" in block
    assert "by the stairs - cafe side ?" in block
