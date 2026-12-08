#! /usr/bin/env python
# -*- coding: utf-8 -*-
# Filename:    test_zigbee2mqtt_device_options.py
# Description: zigbee2mqtt Device Options (menu item) and Set zigbee2mqtt
#              Device Option (action): one of zigbee2mqtt's own per-device
#              options is chosen from a list and given a value that is checked
#              before anything is sent. One request, once, and the log says
#              what zigbee2mqtt reports it changed.
#
#              BUILT FROM THE DOCUMENTS, NOT YET PROVEN. Nothing here was
#              captured from a running zigbee2mqtt. Where each shape is from,
#              all read on 08-12-2026:
#                the request and its reply     zigbee2mqtt's guide, "MQTT
#                    topics and messages": bridge/request/device/options takes
#                    {"id": ..., "options": {...}}, and the reply's data holds
#                    "from", "to", "id" and "restart_required".
#                a definition's "options" list  the same page (bridge/devices),
#                    with each option in the shape zigbee-herdsman-converters'
#                    src/lib/exposes.ts gives it (MIT licence, Copyright (c)
#                    2018 Koen Kanters): the `options` block there is where
#                    temperature_calibration, temperature_precision,
#                    occupancy_timeout, no_occupancy_since, transition,
#                    state_action, thermostat_unit, identify_timeout,
#                    simulated_brightness and expose_pin come from.
#                the options every device has   the guide's "Devices and
#                    groups" page (description, debounce, throttle,
#                    optimistic, the filtered_ lists, and the ones never
#                    offered here) and its "Device availability" page.
#                where the values are           bridge/info's "config", which
#                    the guide says is zigbee2mqtt's whole configuration:
#                    devices by IEEE address, as in configuration.yaml.
#              Addresses are made up.
# Author:      CliveS & Claude Fable 5.2
# Date:        08-12-2026
# Version:     1.0

import xml.etree.ElementTree as ET

import pytest
from conftest import SERVER_DIR, FakeAction

import z2m_device_options as device_options

HOUSE  = "zigbee2mqtt"
ANNEXE = "zigbee2mqtt_annexe"
SENSOR = "0x00124b00deadd001"
LAMP   = "0x00124b00deadd002"
LOCK   = "0x00124b00deadd003"
BARE   = "0x00124b00deadd004"
ODD    = "0x00124b00deadd005"
FAR    = "0x00124b00deadd006"

SET = 2


def _option(kind, name, description="", **more):
    spec = {"type": kind, "name": name, "label": name.replace("_", " ").capitalize(),
            "property": name, "access": SET, "description": description}
    spec.update(more)
    return spec


SENSOR_OPTIONS = [
    _option("numeric", "temperature_calibration",
            "Calibrates the temperature value (absolute offset), takes into effect on "
            "next report of device."),
    _option("numeric", "temperature_precision",
            "Number of digits after decimal point for temperature, takes into effect on "
            "next report of device.", value_min=0, value_max=3),
    _option("numeric", "occupancy_timeout",
            "Time in seconds after which occupancy is cleared after detecting it "
            "(default 90 seconds).", value_min=0),
    _option("list", "no_occupancy_since",
            "Sends a message the last time occupancy (occupancy: true) was detected.",
            item_type={"type": "numeric", "name": "time", "label": "Time", "access": 3}),
]
LAMP_OPTIONS = [
    _option("numeric", "transition",
            "Controls the transition time (in seconds) of on/off, brightness, color "
            "temperature (if applicable) and color (if applicable) changes.",
            value_min=0, value_step=0.1),
    _option("binary", "state_action",
            "State actions will also be published as 'action' when true (default false).",
            value_on=True, value_off=False),
    {"type": "composite", "name": "simulated_brightness", "label": "Simulated brightness",
     "property": "simulated_brightness", "access": SET,
     "description": "Simulate a brightness value.",
     "features": [_option("numeric", "delta", value_min=0),
                  _option("numeric", "interval", value_min=0, unit="ms")]},
]
LOCK_OPTIONS = [
    _option("binary", "expose_pin",
            "Expose pin of this lock in the published payload (default false).",
            value_on=True, value_off=False),
    _option("enum", "thermostat_unit",
            "Controls the temperature unit of the thermostat (default celsius).",
            values=["celsius", "fahrenheit"]),
    _option("numeric", "identify_timeout",
            "Sets duration of identification procedure in seconds.",
            value_min=1, value_max=30),
]


def _published(plugin, monkeypatch, works=True):
    out = []
    monkeypatch.setattr(plugin, "_publish", lambda t, p: out.append((t, p)) or works)
    return out


@pytest.fixture
def house(plugin, make_device):
    """Six devices on two networks, zigbee2mqtt's lists and its settings."""
    made = {}
    for dev_id, name, type_id, ieee, options, prefix in (
            (8801, "Hall Sensor", "z2mOccupancySensor", SENSOR, SENSOR_OPTIONS, HOUSE),
            (8802, "Hall Lamp", "z2mLight", LAMP, LAMP_OPTIONS, HOUSE),
            (8803, "Side Door", "z2mLock", LOCK, LOCK_OPTIONS, HOUSE),
            (8804, "Plain Plug", "z2mRelay", BARE, None, HOUSE),
            (8805, "Odd Thing", "z2mSensor", ODD, "junk", HOUSE),
            (8806, "Annexe Lamp", "z2mLight", FAR, LAMP_OPTIONS, ANNEXE)):
        definition = {"model": "Model", "vendor": "Example", "exposes": []}
        if options is not None:
            definition["options"] = options
        plugin.bridge_devices[ieee] = {
            "ieee_address": ieee, "friendly_name": name, "_mqtt_prefix": prefix,
            "interview_completed": True, "definition": definition}
        props = {"friendly_name": name, "ieee_address": ieee, "mqtt_prefix": prefix}
        made[name] = make_device(dev_id, name, type_id, pluginProps=props)
        plugin.friendly_name_map[(prefix, name)] = dev_id
        plugin.ieee_map[ieee] = dev_id
    plugin._bridge_info_cache[HOUSE] = {"version": "2.6.0", "restart_required": False, "config": {
        "device_options": {"transition": 0.5},
        "devices": {
            SENSOR: {"friendly_name": "Hall Sensor", "temperature_precision": 1,
                     "retain": False, "debounce": 2, "no_occupancy_since": [10, 60]},
            LAMP: {"friendly_name": "Hall Lamp", "description": "By the stairs",
                   "optimistic": False, "qos": 1},
            LOCK: {"friendly_name": "Side Door"},
            ODD: "junk",
        }}}
    return made


def _menu(plugin, dev, option, **fields):
    values = {"targetDevice": str(dev.id), "option": option}
    values.update(fields)
    return plugin.menu_device_options(values)


def _ours(plugin, out, index=-1):
    return out[index][1]["transaction"]


def _reply(plugin, out, prefix=HOUSE, **payload):
    payload.setdefault("transaction", _ours(plugin, out))
    plugin._process_message(f"{prefix}/bridge/response/device/options", payload)


# ── The list of options ──────────────────────────────────────────────────────

def test_the_list_is_the_definitions_options_then_the_common_ones(plugin, house):
    rows = plugin.list_device_options(valuesDict={"targetDevice": "8801"})
    names = [value for value, _label in rows]
    assert names == ["none", "heading_device", "temperature_calibration",
                     "temperature_precision", "occupancy_timeout", "no_occupancy_since",
                     "heading_common", "description", "debounce", "debounce_ignore",
                     "throttle", "optimistic", "filtered_attributes", "filtered_cache",
                     "filtered_optimistic", "availability"]
    labels = dict(rows)
    assert labels["temperature_precision"] == \
        "Temperature precision: a number from 0 to 3 [now 1]"
    assert labels["temperature_calibration"] == "Temperature calibration: a number [not set]"
    assert labels["occupancy_timeout"] == "Occupancy timeout: a number of 0 or more [not set]"
    assert labels["no_occupancy_since"] == \
        "No occupancy since: numbers with commas between them [now [10, 60]]"
    assert labels["debounce"].endswith("[now 2]")
    assert all(label.isascii() for _value, label in rows)


def test_what_is_never_offered_is_not_in_the_list_whatever_the_definition_says(plugin, house):
    for dev_id in (8801, 8802, 8803):
        names = {v for v, _l in plugin.list_device_options(valuesDict={
            "targetDevice": str(dev_id)})}
        assert not names & set(device_options.NEVER_OFFERED)
        assert "simulated_brightness" not in names, "a group of values is not offered"
    lock = {v for v, _l in plugin.list_device_options(valuesDict={"targetDevice": "8803"})}
    assert {"thermostat_unit", "identify_timeout"} <= lock and "expose_pin" not in lock


def test_a_default_for_every_device_is_shown_as_one(plugin, house):
    labels = dict(plugin.list_device_options(valuesDict={"targetDevice": "8802"}))
    assert labels["transition"] == ("Transition: a number of 0 or more in steps of 0.1 "
                                    "[not set; zigbee2mqtt's default for all devices is 0.5]")
    assert labels["optimistic"] == "Optimistic: on or off [now false]"
    assert labels["description"] == "Description: text [now By the stairs]"


def test_the_action_dialog_lists_for_its_own_device(plugin, house):
    names = [v for v, _l in plugin.list_device_options(targetId=8803)]
    assert names[:4] == ["none", "heading_device", "thermostat_unit", "identify_timeout"]


@pytest.mark.parametrize("values, target", [
    ({}, 0), ({"targetDevice": "none"}, 0), ({"targetDevice": "junk"}, 0), (None, 999999)])
def test_no_device_chosen_lists_nothing(plugin, house, values, target):
    rows = plugin.list_device_options(valuesDict=values, targetId=target)
    assert rows == [("none", "-- choose a device first --")]


def test_a_device_with_no_options_of_its_own_still_has_the_common_ones(plugin, house):
    for dev_id in (8804, 8805):
        names = [v for v, _l in plugin.list_device_options(valuesDict={
            "targetDevice": str(dev_id)})]
        assert names[:3] == ["none", "heading_common", "description"]
        assert "heading_device" not in names
    labels = dict(plugin.list_device_options(valuesDict={"targetDevice": "8805"}))
    assert labels["debounce"].endswith("[not set]"), "its settings entry is not as documented"


def test_a_device_zigbee2mqtt_does_not_list_says_so(plugin, house, make_device):
    make_device(8810, "Ghost", "z2mSensor",
                pluginProps={"friendly_name": "Ghost", "ieee_address": "0x00124b00deadd0ff",
                             "mqtt_prefix": HOUSE})
    rows = plugin.list_device_options(valuesDict={"targetDevice": "8810"})
    assert len(rows) == 1 and rows[0][0] == "none" and "device list" in rows[0][1]


def test_without_zigbee2mqtts_settings_the_values_are_said_to_be_unknown(plugin, house):
    plugin._bridge_info_cache.clear()
    labels = dict(plugin.list_device_options(valuesDict={"targetDevice": "8801"}))
    assert labels["temperature_precision"].endswith("[value not known yet]")


@pytest.mark.parametrize("options", [
    [None, 3, "text", {}, {"name": "x"}, {"type": "numeric"}, {"type": "numeric", "name": ""},
     {"type": "numeric", "name": 7}, {"type": "warp", "name": "odd"},
     {"type": "list", "name": "things"}, {"type": "list", "name": "pairs",
                                           "item_type": {"type": "composite"}},
     {"type": "numeric", "name": "limits", "value_min": "low", "value_max": None,
      "value_step": "big"},
     {"type": "enum", "name": "choice", "values": "celsius"},
     {"type": "enum", "name": "empty", "values": [None, {}, True]}],
    {"a": 1}, 7,
])
def test_a_definition_that_is_not_as_documented_does_not_break_the_list(plugin, house,
                                                                       options):
    plugin.bridge_devices[SENSOR]["definition"]["options"] = options
    rows = plugin.list_device_options(valuesDict={"targetDevice": "8801"})
    names = [v for v, _l in rows]
    assert "description" in names and "things" not in names and "pairs" not in names
    assert "odd" not in names and "empty" not in names and "choice" not in names
    if isinstance(options, list):
        assert dict(rows)["limits"] == "Limits: a number [not set]"


# ── Choosing an option fills the dialog ──────────────────────────────────────

@pytest.mark.parametrize("dev_id, option, kind, takes, now", [
    (8801, "temperature_precision", "number", "a number from 0 to 3", "1"),
    (8801, "no_occupancy_since", "list", "numbers with commas between them", "[10, 60]"),
    (8802, "state_action", "binary", "on or off", "not set"),
    (8803, "thermostat_unit", "enum", "celsius or fahrenheit", "not set"),
    (8802, "description", "text", "text", "By the stairs"),
    (8802, "transition", "number", "a number of 0 or more in steps of 0.1",
     "not set; zigbee2mqtt's default for all devices is 0.5"),
])
def test_choosing_an_option_shows_what_it_takes_and_its_value(plugin, house, dev_id, option,
                                                             kind, takes, now):
    values = plugin.device_option_chosen({"targetDevice": str(dev_id), "option": option})
    assert values["optionKind"] == kind
    assert values["optionTakes"] == takes and values["optionNow"] == now
    assert values["optionAbout"] and values["optionAbout"].isascii()


@pytest.mark.parametrize("option", ["none", "heading_device", "retain", "nonsense", ""])
def test_choosing_nothing_real_shows_no_value_field(plugin, house, option):
    values = plugin.device_option_chosen({"targetDevice": "8801", "option": option,
                                          "optionKind": "number", "optionNow": "x"})
    assert values["optionKind"] == "none", "never empty: a visibility test is a 'contains'"
    assert values["optionNow"] == "" and values["optionTakes"] == ""


def test_choosing_another_device_starts_again(plugin, house):
    values = plugin.device_option_device_chosen({
        "targetDevice": "8802", "option": "temperature_precision", "optionKind": "number",
        "numberValue": "2", "textValue": "x"})
    assert values["option"] == "none" and values["optionKind"] == "none"
    assert values["numberValue"] == "" and values["textValue"] == ""


def test_an_enum_options_values_are_listed(plugin, house):
    assert plugin.list_device_option_values(valuesDict={
        "targetDevice": "8803", "option": "thermostat_unit"}) == [
            ("celsius", "celsius"), ("fahrenheit", "fahrenheit")]
    assert plugin.list_device_option_values(valuesDict={
        "targetDevice": "8803", "option": "identify_timeout"})[0][0] == "none"


def test_looking_sends_nothing(plugin, house, monkeypatch):
    out = _published(plugin, monkeypatch)
    plugin.list_device_options(valuesDict={"targetDevice": "8801"})
    plugin.list_device_option_values(valuesDict={"targetDevice": "8803",
                                                 "option": "thermostat_unit"})
    plugin.device_option_chosen({"targetDevice": "8801", "option": "debounce"})
    plugin.device_option_device_chosen({"targetDevice": "8801"})
    assert out == [] and plugin._bridge_requests == {}


# ── Saving: one request, once ────────────────────────────────────────────────

@pytest.mark.parametrize("name, option, fields, sent", [
    ("Hall Sensor", "temperature_precision", {"numberValue": "2"}, 2),
    ("Hall Sensor", "temperature_calibration", {"numberValue": "-1.5"}, -1.5),
    ("Hall Sensor", "no_occupancy_since", {"textValue": "10, 60,300"}, [10, 60, 300]),
    ("Hall Sensor", "debounce", {"numberValue": "0.5"}, 0.5),
    ("Hall Sensor", "debounce_ignore", {"textValue": "action, occupancy"},
     ["action", "occupancy"]),
    ("Hall Lamp", "transition", {"numberValue": "1.5"}, 1.5),
    ("Hall Lamp", "state_action", {"binaryValue": True}, True),
    ("Hall Lamp", "optimistic", {"binaryValue": "false"}, False),
    ("Hall Lamp", "availability", {"binaryValue": False}, False),
    ("Hall Lamp", "description", {"textValue": "  Top of the stairs "}, "Top of the stairs"),
    ("Side Door", "thermostat_unit", {"enumValue": "fahrenheit"}, "fahrenheit"),
    ("Plain Plug", "throttle", {"numberValue": "10"}, 10),
])
def test_saving_sends_one_request_with_one_option(plugin, house, monkeypatch, logs, name,
                                                  option, fields, sent):
    out = _published(plugin, monkeypatch)
    assert _menu(plugin, house[name], option, **fields) is True
    assert len(out) == 1
    topic, body = out[0]
    assert topic == f"{HOUSE}/bridge/request/device/options"
    assert set(body) == {"id", "options", "transaction"}
    assert body["id"] == name and body["options"] == {option: sent}
    assert type(body["options"][option]) is type(sent)
    assert body["transaction"].startswith("indigo-device_options-")
    assert len(logs.event_messages) == 1
    said = logs.event_messages[0]
    assert said.startswith(f"{name}: asked zigbee2mqtt on '{HOUSE}' to set its option "
                           f"{option} to ")
    assert logs.at("WARNING") == [] and logs.at("ERROR") == []


@pytest.mark.parametrize("name, option, fields, field, words", [
    ("Hall Sensor", "temperature_precision", {"numberValue": "4"}, "numberValue", "from 0 to 3"),
    ("Hall Sensor", "temperature_precision", {"numberValue": "-1"}, "numberValue", "from 0 to 3"),
    ("Hall Sensor", "temperature_precision", {"numberValue": "two"}, "numberValue", "a number"),
    ("Hall Sensor", "temperature_precision", {"numberValue": ""}, "numberValue", "a number"),
    ("Hall Sensor", "temperature_precision", {"numberValue": "nan"}, "numberValue", "a number"),
    ("Hall Sensor", "temperature_precision", {"numberValue": "inf"}, "numberValue", "a number"),
    ("Hall Sensor", "temperature_precision", {"numberValue": True}, "numberValue", "a number"),
    ("Hall Sensor", "occupancy_timeout", {"numberValue": "-5"}, "numberValue", "0 or more"),
    ("Hall Sensor", "no_occupancy_since", {"textValue": "10, soon"}, "textValue", "numbers"),
    ("Hall Sensor", "no_occupancy_since", {"textValue": " , "}, "textValue", "numbers"),
    ("Hall Sensor", "debounce", {"numberValue": "-1"}, "numberValue", "0 or more"),
    ("Hall Lamp", "transition", {"numberValue": "0.25"}, "numberValue", "steps of 0.1"),
    ("Hall Lamp", "state_action", {"binaryValue": "perhaps"}, "binaryValue", "on or off"),
    ("Hall Lamp", "description", {"textValue": "   "}, "textValue", "text"),
    ("Hall Lamp", "description", {"textValue": "x" * 300}, "textValue", "250"),
    ("Side Door", "thermostat_unit", {"enumValue": "kelvin"}, "enumValue", "celsius or fahrenheit"),
    ("Side Door", "thermostat_unit", {"enumValue": "none"}, "enumValue", "celsius or fahrenheit"),
    ("Side Door", "identify_timeout", {"numberValue": "31"}, "numberValue", "from 1 to 30"),
])
def test_a_wrong_value_is_refused_before_anything_is_sent(plugin, house, monkeypatch, logs,
                                                          name, option, fields, field, words):
    out = _published(plugin, monkeypatch)
    result = _menu(plugin, house[name], option, **fields)
    assert result is not True
    ok, _values, errors = result
    assert ok is False and list(errors.keys()) == [field] and words in errors[field]
    assert out == [] and plugin._bridge_requests == {}
    assert logs.event == []


@pytest.mark.parametrize("option", sorted(device_options.NEVER_OFFERED)
                         + ["simulated_brightness", "network_key", "wifi_pass"])
def test_an_option_that_is_never_offered_is_refused_by_name(plugin, house, monkeypatch,
                                                           option):
    out = _published(plugin, monkeypatch)
    for dev in (house["Hall Sensor"], house["Hall Lamp"], house["Side Door"]):
        result = _menu(plugin, dev, option, numberValue="1", textValue="x",
                       binaryValue=True, enumValue="x", value="x")
        assert result is not True and "option" in result[2]
        assert option in result[2]["option"]
    assert out == []


def test_a_group_of_values_is_refused_as_one(plugin, house, monkeypatch):
    out = _published(plugin, monkeypatch)
    result = _menu(plugin, house["Hall Lamp"], "simulated_brightness", numberValue="1")
    assert "group of values" in result[2]["option"] and out == []
    # A definition that names a group as one of the common options: the
    # definition is what zigbee2mqtt takes, so the plain one is not offered.
    plugin.bridge_devices[LAMP]["definition"]["options"].append(
        {"type": "composite", "name": "debounce", "features": []})
    assert "debounce" not in [v for v, _l in plugin.list_device_options(targetId=8802)]
    assert "group of values" in _menu(plugin, house["Hall Lamp"], "debounce",
                                      numberValue="1")[2]["option"]
    assert out == []


def test_an_option_named_like_a_secret_is_never_listed_or_set(plugin, house, monkeypatch):
    """Not a documented option: a made-up one, to prove the rule holds
    whatever a definition comes to list."""
    out = _published(plugin, monkeypatch)
    plugin.bridge_devices[LOCK]["definition"]["options"] += [
        _option("text", "master_pin"), _option("text", "cloud_token")]
    names = [v for v, _l in plugin.list_device_options(targetId=8803)]
    assert "master_pin" not in names and "cloud_token" not in names
    for name in ("master_pin", "cloud_token"):
        result = _menu(plugin, house["Side Door"], name, textValue="1234")
        assert "suggests a secret" in result[2]["option"]
        assert "1234" not in result[2]["option"]
    assert out == []


def test_each_reason_for_never_offering_is_plain(plugin, house):
    reasons = {name: _menu(plugin, house["Hall Lamp"], name, numberValue="1")[2]["option"]
               for name in device_options.NEVER_OFFERED}
    assert "zigbee2mqtt itself" in reasons["friendly_name"]
    assert "zigbee2mqtt itself" in reasons["disabled"]
    for name in ("retain", "qos", "retention"):
        assert "MQTT broker" in reasons[name]
    assert all(r.endswith(".") and r.isascii() for r in reasons.values())


@pytest.mark.parametrize("values", [
    {"targetDevice": "8801", "option": "none"},
    {"targetDevice": "8801", "option": "heading_device"},
    {"targetDevice": "8801", "option": ""},
    {"targetDevice": "8801"},
    {"targetDevice": "8801", "option": "thermostat_unit", "enumValue": "celsius"},
    {"targetDevice": "none", "option": "debounce", "numberValue": "1"},
    {"option": "debounce", "numberValue": "1"},
    {},
])
def test_nothing_chosen_sends_nothing(plugin, house, monkeypatch, values):
    out = _published(plugin, monkeypatch)
    result = plugin.menu_device_options(values)
    assert result is not True and len(result[2]) == 1
    assert out == [] and plugin._bridge_requests == {}


def test_cancelled_or_empty_dialog_values_do_not_raise(plugin, house, monkeypatch):
    out = _published(plugin, monkeypatch)
    assert plugin.menu_device_options(None)[0] is False
    assert out == []


def test_a_device_not_in_zigbee2mqtts_list_is_refused_with_the_reason(plugin, house,
                                                                     monkeypatch,
                                                                     make_device):
    out = _published(plugin, monkeypatch)
    ghost = make_device(8811, "Ghost", "z2mSensor",
                        pluginProps={"friendly_name": "Ghost",
                                     "ieee_address": "0x00124b00deadd0fe",
                                     "mqtt_prefix": HOUSE})
    result = _menu(plugin, ghost, "debounce", numberValue="1")
    assert result[0] is False and "device list" in result[2]["option"]
    plugin.bridge_devices[SENSOR].update({"interview_completed": False})
    result = _menu(plugin, house["Hall Sensor"], "debounce", numberValue="1")
    assert result[0] is False and "interview" in result[2]["option"]
    assert out == []


@pytest.mark.parametrize("type_id", ["z2mCoordinator", "z2mGroupLight"])
def test_a_coordinator_or_group_is_not_a_device_with_options(plugin, house, monkeypatch,
                                                            make_device, logs, type_id):
    """Even when zigbee2mqtt's list holds an entry it would match."""
    out = _published(plugin, monkeypatch)
    ieee = "0x00124b00deadd0fd"
    plugin.bridge_devices[ieee] = {
        "ieee_address": ieee, "friendly_name": "Other", "_mqtt_prefix": HOUSE,
        "interview_completed": True, "definition": {"model": "M", "exposes": []}}
    other = make_device(8812, "Other", type_id,
                        pluginProps={"friendly_name": "Other", "ieee_address": ieee,
                                     "mqtt_prefix": HOUSE})
    result = _menu(plugin, other, "debounce", numberValue="1")
    assert result[0] is False and "targetDevice" in result[2]
    plugin.action_set_device_option(
        FakeAction(props={"option": "debounce", "numberValue": "1"}), other)
    assert "Choose a Zigbee device of this plugin." in logs.at("WARNING")[-1]
    assert plugin.list_device_options(targetId=8812)[0][0] == "none"
    assert out == [] and plugin._bridge_requests == {}


def test_a_request_that_could_not_be_sent_is_said_and_forgotten(plugin, house, monkeypatch,
                                                               logs):
    out = _published(plugin, monkeypatch, works=False)
    result = _menu(plugin, house["Hall Lamp"], "transition", numberValue="1")
    assert len(out) == 1
    assert result[0] is False and "could not be sent" in result[2]["option"]
    assert plugin._bridge_requests == {}
    assert not [m for m in logs.event_messages if "asked zigbee2mqtt" in m]


def test_the_devices_own_network_and_its_name_are_used(plugin, house, monkeypatch, logs):
    plugin.pluginPrefs.update({"mqtt_garage_topic_prefix": ANNEXE,
                               "mqtt_second_topic_prefix_name": "Annexe"})
    out = _published(plugin, monkeypatch)
    assert _menu(plugin, house["Annexe Lamp"], "transition", numberValue="2") is True
    assert out[0][0] == f"{ANNEXE}/bridge/request/device/options"
    label = plugin._bridge_label(ANNEXE)
    assert label == "Annexe"
    assert f"asked zigbee2mqtt on '{label}'" in logs.event_messages[0]
    _reply(plugin, out, prefix=ANNEXE, status="ok",
           data={"from": {}, "to": {"transition": 2}, "id": "Annexe Lamp",
                 "restart_required": False})
    assert f"zigbee2mqtt on '{label}'" in logs.event_messages[-1]


def test_zigbee2mqtts_own_name_for_the_device_is_the_id(plugin, house, monkeypatch):
    """Renamed in zigbee2mqtt since the Indigo device was made."""
    plugin.bridge_devices[LAMP]["friendly_name"] = "Stairs Lamp"
    out = _published(plugin, monkeypatch)
    _menu(plugin, house["Hall Lamp"], "transition", numberValue="1")
    assert out[0][1]["id"] == "Stairs Lamp"


# ── What zigbee2mqtt answers ────────────────────────────────────────────────

def test_a_good_answer_says_what_changed_and_that_no_restart_is_needed(plugin, house,
                                                                       monkeypatch, logs):
    out = _published(plugin, monkeypatch)
    _menu(plugin, house["Hall Sensor"], "temperature_precision", numberValue="2")
    _reply(plugin, out, status="ok", data={
        "from": {"friendly_name": "Hall Sensor", "temperature_precision": 1, "debounce": 2},
        "to": {"friendly_name": "Hall Sensor", "temperature_precision": 2, "debounce": 2},
        "id": "Hall Sensor", "restart_required": False})
    assert logs.event_messages[-1] == (
        f"Hall Sensor: zigbee2mqtt on '{HOUSE}' changed temperature_precision from 1 to 2. "
        f"No restart of zigbee2mqtt is needed.")
    assert logs.at("WARNING") == [] and logs.at("ERROR") == []
    assert plugin._bridge_requests == {}


def test_an_option_that_was_not_set_before_is_said_so(plugin, house, monkeypatch, logs):
    """The documented example: from {"retain": false} to {"retain": false,
    "transition": 1}."""
    out = _published(plugin, monkeypatch)
    _menu(plugin, house["Hall Lamp"], "transition", numberValue="1")
    _reply(plugin, out, status="ok", data={
        "from": {"retain": False}, "to": {"retain": False, "transition": 1},
        "id": "Hall Lamp", "restart_required": False})
    assert logs.event_messages[-1] == (
        f"Hall Lamp: zigbee2mqtt on '{HOUSE}' set transition to 1 (it was not set before). "
        f"No restart of zigbee2mqtt is needed.")


def test_no_word_on_a_restart_when_zigbee2mqtt_does_not_say(plugin, house, monkeypatch,
                                                           logs):
    out = _published(plugin, monkeypatch)
    _menu(plugin, house["Hall Lamp"], "transition", numberValue="1")
    _reply(plugin, out, status="ok", data={"from": {}, "to": {"transition": 1}})
    assert logs.event_messages[-1] == (
        f"Hall Lamp: zigbee2mqtt on '{HOUSE}' set transition to 1 (it was not set before).")
    assert logs.at("WARNING") == []


def test_a_restart_that_is_needed_is_a_warning(plugin, house, monkeypatch, logs):
    out = _published(plugin, monkeypatch)
    _menu(plugin, house["Hall Lamp"], "availability", binaryValue=False)
    _reply(plugin, out, status="ok", data={
        "from": {}, "to": {"availability": False}, "id": "Hall Lamp",
        "restart_required": True})
    warning = logs.at("WARNING")[-1]
    assert warning.startswith(f"Hall Lamp: zigbee2mqtt on '{HOUSE}' set availability to "
                              f"false (it was not set before).")
    assert "must be restarted" in warning and "Restart zigbee2mqtt" in warning


def test_an_answer_that_changed_nothing_is_said_so(plugin, house, monkeypatch, logs):
    out = _published(plugin, monkeypatch)
    _menu(plugin, house["Hall Sensor"], "temperature_precision", numberValue="1")
    same = {"friendly_name": "Hall Sensor", "temperature_precision": 1}
    _reply(plugin, out, status="ok", data={"from": dict(same), "to": dict(same),
                                           "id": "Hall Sensor"})
    assert logs.event_messages[-1] == (
        f"Hall Sensor: zigbee2mqtt on '{HOUSE}' reports nothing changed: "
        f"temperature_precision was already 1.")


def test_an_answer_that_differs_from_what_was_asked_is_a_warning(plugin, house, monkeypatch,
                                                                 logs):
    out = _published(plugin, monkeypatch)
    _menu(plugin, house["Hall Sensor"], "temperature_precision", numberValue="3")
    _reply(plugin, out, status="ok", data={
        "from": {"temperature_precision": 1}, "to": {"temperature_precision": 2},
        "id": "Hall Sensor", "restart_required": False})
    warning = logs.at("WARNING")[-1]
    assert "changed temperature_precision from 1 to 2" in warning
    assert "3 was asked for" in warning


@pytest.mark.parametrize("data", [None, {}, [], "ok", {"from": "x", "to": None},
                                  {"to": {"other": 1}}])
def test_an_answer_that_does_not_show_the_option_is_a_warning(plugin, house, monkeypatch,
                                                             logs, data):
    out = _published(plugin, monkeypatch)
    _menu(plugin, house["Hall Sensor"], "temperature_precision", numberValue="2")
    _reply(plugin, out, status="ok", data=data)
    warning = logs.at("WARNING")[-1]
    assert "Hall Sensor" in warning and "does not show temperature_precision" in warning


def test_other_changes_zigbee2mqtt_reports_are_said_too_but_never_a_secret(
        plugin, house, monkeypatch, logs):
    out = _published(plugin, monkeypatch)
    _menu(plugin, house["Hall Sensor"], "debounce", numberValue="3")
    _reply(plugin, out, status="ok", data={
        "from": {"debounce": 2, "throttle": 5, "pin_code": "1234"},
        "to": {"debounce": 3, "pin_code": "9999"}, "id": "Hall Sensor",
        "restart_required": False})
    said = logs.event_messages[-1]
    assert "changed debounce from 2 to 3" in said and "removed throttle (it was 5)" in said
    assert "1234" not in said and "9999" not in said and "pin_code" not in said


def test_an_error_answer_is_an_error_in_plain_words(plugin, house, monkeypatch, logs):
    out = _published(plugin, monkeypatch)
    _menu(plugin, house["Hall Sensor"], "temperature_precision", numberValue="2")
    _reply(plugin, out, status="error", data={},
           error="Device 'Hall Sensor' does not exist")
    assert logs.at("ERROR") == [
        f"Hall Sensor: zigbee2mqtt on '{HOUSE}' did not change its option "
        f"temperature_precision. It answered: Device 'Hall Sensor' does not exist."]
    assert plugin._bridge_requests == {}


def test_an_error_answer_with_no_reason_still_reads(plugin, house, monkeypatch, logs):
    out = _published(plugin, monkeypatch)
    _menu(plugin, house["Hall Sensor"], "temperature_precision", numberValue="2")
    _reply(plugin, out, status="error")
    assert "It answered: no reason given." in logs.at("ERROR")[0]


def test_an_answer_to_someone_elses_request_is_ignored(plugin, house, monkeypatch, logs):
    out = _published(plugin, monkeypatch)
    _menu(plugin, house["Hall Sensor"], "temperature_precision", numberValue="2")
    before = list(logs.event)
    for payload in ({"status": "ok", "data": {"from": {}, "to": {"transition": 1}}},
                    {"status": "ok", "transaction": "someone-else", "data": {}},
                    "junk", None):
        plugin._process_message(f"{HOUSE}/bridge/response/device/options", payload)
    assert logs.event == before and len(plugin._bridge_requests) == 1
    assert len(out) == 1


def test_no_answer_is_said_once_and_the_request_is_not_sent_again(plugin, house,
                                                                 monkeypatch, logs):
    out = _published(plugin, monkeypatch)
    _menu(plugin, house["Hall Sensor"], "temperature_precision", numberValue="2")
    for request in plugin._bridge_requests.values():
        request["sent"] -= 59
    plugin._check_bridge_requests()
    assert logs.at("WARNING") == []
    for request in plugin._bridge_requests.values():
        request["sent"] -= 2
    for _ in range(3):
        plugin._check_bridge_requests()
    assert logs.at("WARNING") == [
        f"zigbee2mqtt on '{HOUSE}' did not answer the request to change an option of "
        f"Hall Sensor. Check it is running, then try again."]
    assert len(out) == 1, "never repeated"


def test_the_cached_settings_are_left_for_zigbee2mqtt_to_update(plugin, house, monkeypatch):
    out = _published(plugin, monkeypatch)
    before = repr(plugin._bridge_info_cache)
    _menu(plugin, house["Hall Sensor"], "temperature_precision", numberValue="2")
    _reply(plugin, out, status="ok", data={"from": {"temperature_precision": 1},
                                           "to": {"temperature_precision": 2}})
    assert repr(plugin._bridge_info_cache) == before, "one owner: zigbee2mqtt's own message"


# ── The action ───────────────────────────────────────────────────────────────

def _act(plugin, dev, **props):
    plugin.action_set_device_option(FakeAction(props=props), dev)


def test_the_action_sends_one_request_and_keeps_the_event_log_quiet(plugin, house,
                                                                    monkeypatch, logs):
    out = _published(plugin, monkeypatch)
    _act(plugin, house["Hall Lamp"], option="transition", numberValue="2")
    assert len(out) == 1
    assert out[0] == (f"{HOUSE}/bridge/request/device/options",
                      {"id": "Hall Lamp", "options": {"transition": 2},
                       "transaction": _ours(plugin, out)})
    assert logs.event == [], "an action in a schedule does not narrate on the Event Log"
    assert logs.activity_has("Hall Lamp: asked zigbee2mqtt")
    _reply(plugin, out, status="ok", data={"from": {}, "to": {"transition": 2},
                                           "restart_required": False})
    assert logs.event == []
    assert logs.activity_has("set transition to 2 (it was not set before)")


def test_the_actions_error_answer_still_reaches_the_event_log(plugin, house, monkeypatch,
                                                              logs):
    out = _published(plugin, monkeypatch)
    _act(plugin, house["Hall Lamp"], option="transition", numberValue="2")
    _reply(plugin, out, status="error", error="Unknown option")
    assert len(logs.at("ERROR")) == 1 and "Unknown option" in logs.at("ERROR")[0]


def test_a_script_may_give_a_plain_value(plugin, house, monkeypatch):
    out = _published(plugin, monkeypatch)
    _act(plugin, house["Hall Lamp"], option="transition", value=1.5)
    _act(plugin, house["Hall Lamp"], option="state_action", value=True)
    _act(plugin, house["Side Door"], option="thermostat_unit", value="celsius")
    _act(plugin, house["Hall Sensor"], option="no_occupancy_since", value=[10, 60])
    assert [body["options"] for _t, body in out] == [
        {"transition": 1.5}, {"state_action": True}, {"thermostat_unit": "celsius"},
        {"no_occupancy_since": [10, 60]}]


@pytest.mark.parametrize("props, words", [
    ({"option": "transition", "numberValue": "-1"}, "0 or more"),
    ({"option": "retain", "binaryValue": True}, "MQTT broker"),
    ({"option": "nonsense", "numberValue": "1"}, "not one of"),
    ({"option": "transition"}, "a number"),
    ({"option": "transition", "value": {"a": 1}}, "a number"),
    ({"option": "transition", "value": float("inf")}, "a number"),
    ({"option": "transition", "value": float("nan")}, "a number"),
    ({"option": "transition", "value": True}, "a number"),
    ({"option": "no_occupancy_since", "value": [10, "soon"]}, "numbers"),
    ({}, "option"),
])
def test_the_action_checks_again_when_it_runs(plugin, house, monkeypatch, logs, props, words):
    """A step saved another way, or a definition that has changed since."""
    out = _published(plugin, monkeypatch)
    dev = house["Hall Lamp"] if "no_occupancy" not in str(props) else house["Hall Sensor"]
    _act(plugin, dev, **props)
    assert out == [] and plugin._bridge_requests == {}
    warning = logs.at("WARNING")[-1]
    assert warning.startswith(f"{dev.name}: Set zigbee2mqtt Device Option sent nothing: ")
    assert words in warning


def test_the_action_dialog_refuses_what_the_action_would(plugin, house):
    ok, values, errors = plugin.validateActionConfigUi(
        {"option": "transition", "numberValue": "1.5", "optionKind": "none"},
        "setDeviceOption", 8802)
    assert ok is True and len(errors) == 0
    assert values["optionKind"] == "number", "what is stored is what is true"
    for bad, field in (({"option": "transition", "numberValue": "-1"}, "numberValue"),
                       ({"option": "qos", "numberValue": "1"}, "option"),
                       ({"option": "none"}, "option")):
        ok, _values, errors = plugin.validateActionConfigUi(dict(bad), "setDeviceOption", 8802)
        assert ok is False and list(errors.keys()) == [field]
    ok, _values, errors = plugin.validateActionConfigUi(
        {"option": "transition", "numberValue": "1"}, "setDeviceOption", 0)
    assert ok is False and "option" in errors


def test_saving_the_action_dialog_sends_nothing(plugin, house, monkeypatch):
    out = _published(plugin, monkeypatch)
    plugin.validateActionConfigUi({"option": "transition", "numberValue": "1.5"},
                                  "setDeviceOption", 8802)
    assert out == [] and plugin._bridge_requests == {}


def test_the_action_finds_its_device_from_the_step(plugin, house, monkeypatch):
    out = _published(plugin, monkeypatch)
    action = FakeAction(props={"option": "transition", "numberValue": "1"})
    action.deviceId = 8802
    plugin.action_set_device_option(action)
    assert out[0][1]["id"] == "Hall Lamp"


# ── Nothing by itself ────────────────────────────────────────────────────────

def test_nothing_is_sent_by_starting_ticking_or_a_device_report(plugin, house, monkeypatch):
    out = _published(plugin, monkeypatch)
    plugin._check_bridge_requests()
    plugin._process_message(f"{HOUSE}/Hall Sensor", {"occupancy": True, "temperature": 20})
    plugin._process_message(f"{HOUSE}/bridge/response/device/options",
                            {"status": "ok", "data": {}})
    assert [t for t, _p in out if "device/options" in t] == []


# ── The menu item, the action and their dialogs ─────────────────────────────

def _fields(node):
    return {f.get("id"): f for f in node.iter("Field")}


def test_the_menu_item_and_the_action_are_declared():
    menu = next(m for m in ET.parse(SERVER_DIR / "MenuItems.xml").getroot()
                if m.get("id") == "deviceOptionsMenu")
    assert menu.find("Name").text == "zigbee2mqtt Device Options..."
    assert menu.find("CallbackMethod").text == "menu_device_options"
    action = next(a for a in ET.parse(SERVER_DIR / "Actions.xml").getroot()
                  if a.get("id") == "setDeviceOption")
    assert action.find("Name").text == "Set zigbee2mqtt Device Option"
    assert action.find("CallbackMethod").text == "action_set_device_option"
    assert action.get("uiPath") == "DeviceActions"
    kinds = set(action.get("deviceFilter").split(","))
    assert "self.z2mThermostat" in kinds and "self.z2mLight" in kinds
    assert not {k for k in kinds if "Coordinator" in k or "Group" in k}
    for node, with_device in ((menu, True), (action, False)):
        fields = _fields(node)
        assert ("targetDevice" in fields) is with_device
        assert fields["option"].find("List").get("method") == "list_device_options"
        assert fields["option"].find("CallbackMethod").text == "device_option_chosen"
        kind = fields["optionKind"]
        assert kind.get("hidden") == "true" and kind.get("defaultValue") == "none"
        for field_id, shown_for in (("enumValue", "enum"), ("binaryValue", "binary"),
                                    ("numberValue", "number"), ("textValue", "text, list")):
            assert fields[field_id].get("visibleBindingId") == "optionKind"
            assert fields[field_id].get("visibleBindingValue") == shown_for
        notes = " ".join(f.find("Label").text for f in fields.values()
                         if f.get("type") == "label")
        assert "not yet proven" in notes


def test_the_menu_item_sits_with_the_other_zigbee2mqtt_tools():
    ids = [m.get("id") for m in ET.parse(SERVER_DIR / "MenuItems.xml").getroot()]
    assert ids.index("sepBridgeTools") < ids.index("deviceOptionsMenu") < ids.index("sepReporting")
