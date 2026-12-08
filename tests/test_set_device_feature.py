#! /usr/bin/env python
# -*- coding: utf-8 -*-
# Filename:    test_set_device_feature.py
# Description: Set Device Feature lists what zigbee2mqtt says a device can be
#              told, checks the value against the feature, names a feature
#              held as a managed setting, refuses cleanly, and sends once.
# Author:      CliveS & Claude Fable 5.2
# Date:        08-12-2026
# Version:     1.0
"""The exposes are made up in the shape zigbee2mqtt documents (its Exposes
page: access bits, value_on and value_off, value_min, value_max, value_step,
unit, presets, composites with a property of their own), after the kinds of
feature a presence sensor, a colour bulb and a metering plug list. They were
not copied from a running network, and the addresses are made up. What a
device does with a nested composite, or with a write-only command, has not
been seen on hardware."""

import xml.etree.ElementTree as ET

import indigo
import pytest
from conftest import SERVER_DIR, FakeAction

import z2m_set_feature as set_feature

HOUSE  = "zigbee2mqtt"
SENSOR = "0x00124b00deadbe61"
BULB   = "0x00124b00deadbe62"
PLUG   = "0x00124b00deadbe63"
BARE   = "0x00124b00deadbe64"

SENSOR_EXPOSES = [
    {"name": "presence", "property": "presence", "type": "binary", "access": 1},
    {"name": "motion_sensitivity", "property": "motion_sensitivity", "type": "enum",
     "access": 7, "label": "Motion sensitivity", "values": ["low", "medium", "high"]},
    {"name": "ai_sensitivity_adaptive", "property": "ai_sensitivity_adaptive",
     "type": "binary", "access": 7, "value_on": "ON", "value_off": "OFF"},
    {"name": "absence_delay_timer", "property": "absence_delay_timer", "type": "numeric",
     "access": 7, "value_min": 10, "value_max": 300, "value_step": 5, "unit": "s"},
    {"name": "detection_range", "property": "detection_range", "type": "numeric",
     "access": 2, "value_min": 0, "value_max": 16777215},
    {"name": "restart_device", "property": "restart_device", "type": "enum",
     "access": 2, "values": ["restart_device"]},
    {"name": "spatial_learning", "property": "spatial_learning", "type": "enum",
     "access": 2, "values": ["start_learning"]},
    {"name": "note", "property": "note", "type": "text", "access": 3},
    {"name": "schedule", "property": "schedule", "type": "list", "access": 3},
    {"name": "linkquality", "property": "linkquality", "type": "numeric", "access": 1},
]
BULB_EXPOSES = [
    {"type": "light", "features": [
        {"name": "state", "property": "state", "type": "binary", "access": 7,
         "value_on": "ON", "value_off": "OFF", "value_toggle": "TOGGLE"},
        {"name": "brightness", "property": "brightness", "type": "numeric", "access": 7,
         "value_min": 0, "value_max": 254},
        {"name": "color_temp_startup", "property": "color_temp_startup", "type": "numeric",
         "access": 7, "value_min": 153, "value_max": 500, "unit": "mired",
         "presets": [{"name": "previous", "value": 65535, "description": "As it was"}]},
        {"name": "color_xy", "property": "color", "type": "composite", "access": 7,
         "features": [
             {"name": "x", "property": "x", "type": "numeric", "access": 7},
             {"name": "y", "property": "y", "type": "numeric", "access": 7}]},
    ]},
    {"name": "color_options", "property": "color_options", "type": "composite",
     "label": "Color options", "access": 7, "features": [
         {"name": "execute_if_off", "property": "execute_if_off", "type": "binary",
          "access": 7, "value_on": True, "value_off": False}]},
    {"name": "effect", "property": "effect", "type": "enum", "access": 2,
     "values": ["blink", "breathe", "okay"]},
    {"name": "identify", "property": "identify", "type": "enum", "access": 2,
     "values": ["identify"]},
]
PLUG_EXPOSES = [
    {"type": "switch", "features": [
        {"name": "state", "property": "state", "type": "binary", "access": 7,
         "value_on": "ON", "value_off": "OFF"}]},
    {"name": "power_on_behavior", "property": "power_on_behavior", "type": "enum",
     "access": 7, "values": ["off", "on", "previous"]},
    {"name": "reset_energy", "property": "reset_energy", "type": "binary", "access": 2,
     "label": "Reset energy", "value_on": "RESET", "value_off": "NONE"},
    {"name": "power", "property": "power", "type": "numeric", "access": 5, "unit": "W"},
]


def _published(plugin, monkeypatch, works=True):
    out = []
    monkeypatch.setattr(plugin, "_publish", lambda t, p: out.append((t, p)) or works)
    return out


@pytest.fixture
def devices(plugin, make_device):
    made = {}
    for dev_id, name, type_id, ieee, exposes, extra in (
            (7701, "Den Sensor", "z2mOccupancySensor", SENSOR, SENSOR_EXPOSES,
             {"z2mset_motion_sensitivity": "high", "z2mset_absence_delay_timer": ""}),
            (7702, "Den Bulb", "z2mLight", BULB, BULB_EXPOSES, {}),
            (7703, "Den Plug", "z2mRelay", PLUG, PLUG_EXPOSES, {}),
            (7704, "Den Mystery", "z2mSensor", BARE, None, {})):
        if exposes is not None:
            plugin.bridge_devices[ieee] = {"friendly_name": name, "_mqtt_prefix": HOUSE,
                                           "definition": {"exposes": exposes}}
        props = {"friendly_name": name, "ieee_address": ieee, "mqtt_prefix": HOUSE}
        props.update(extra)
        made[name] = make_device(dev_id, name, type_id, pluginProps=props)
        plugin.friendly_name_map[(HOUSE, name)] = dev_id
    return made


def _run(plugin, dev, **props):
    return plugin.action_set_device_feature(FakeAction(props=props), dev=dev)


def _check(plugin, dev_id, **values):
    ok, saved, errors = plugin.validateActionConfigUi(indigo.Dict(values),
                                                      "setDeviceFeature", dev_id)
    return ok, saved, set(errors.keys())


# ── The list ────────────────────────────────────────────────────────────────

def test_the_list_has_settings_first_and_commands_in_their_own_part(plugin, devices):
    rows = plugin.list_settable_features(targetId=7701)
    values = [v for v, _ in rows]
    assert values == ["none", "heading_settings", "motion_sensitivity",
                      "ai_sensitivity_adaptive", "absence_delay_timer", "note",
                      "heading_commands", "detection_range", "restart_device",
                      "spatial_learning"]
    labels = dict(rows)
    assert labels["heading_commands"].startswith("-- Commands: sent once")
    assert "presence" not in values and "linkquality" not in values   # cannot be told
    assert "schedule" not in values                                   # not one value


def test_each_row_says_what_the_feature_takes(plugin, devices):
    labels = dict(plugin.list_settable_features(targetId=7701))
    assert labels["motion_sensitivity"].startswith("Motion sensitivity: low, medium, high")
    assert labels["ai_sensitivity_adaptive"] == "Ai Sensitivity Adaptive: on or off"
    assert labels["absence_delay_timer"] == \
        "Absence Delay Timer: from 10 to 300 in steps of 5 s"
    assert labels["note"] == "Note: text"
    bulb = dict(plugin.list_settable_features(targetId=7702))
    assert bulb["color_temp_startup"] == \
        "Color Temp Startup: from 153 to 500 mired, or previous"
    assert bulb["color_options__execute_if_off"] == "Color options: Execute If Off: on or off"
    assert all(label.isascii() for label in list(labels.values()) + list(bulb.values()))


def test_half_a_colour_is_not_offered(plugin, devices):
    values = [v for v, _ in plugin.list_settable_features(targetId=7702)]
    assert not any("color__" in v or v in ("x", "y") for v in values)
    assert {"state", "brightness", "effect", "identify"} <= set(values)


def test_a_held_feature_is_named_as_held(plugin, devices):
    labels = dict(plugin.list_settable_features(targetId=7701))
    assert labels["motion_sensitivity"].endswith("[held at high by Device Settings]")
    assert "held" not in labels["absence_delay_timer"]      # blank means not managed
    assert "held" not in labels["ai_sensitivity_adaptive"]


def test_a_name_such_as_restart_or_reset_carries_a_warning(plugin, devices):
    sensor = dict(plugin.list_settable_features(targetId=7701))
    plug = dict(plugin.list_settable_features(targetId=7703))
    warning = "[take care: this may restart or reset the device]"
    assert sensor["restart_device"].endswith(warning)
    assert plug["reset_energy"].endswith(warning)
    assert warning not in sensor["spatial_learning"] and warning not in plug["state"]


def test_a_device_not_in_the_cache_or_not_a_radio_lists_nothing(plugin, devices, make_device):
    assert plugin.list_settable_features(targetId=7704)[0][0] == "none"
    assert len(plugin.list_settable_features(targetId=7704)) == 1
    assert len(plugin.list_settable_features(targetId=99999)) == 1
    assert len(plugin.list_settable_features(targetId="x")) == 1
    make_device(7705, "Den Group", "z2mGroupLight",
                pluginProps={"friendly_name": "Den Group", "mqtt_prefix": HOUSE,
                             "ieee_address": BULB})
    assert len(plugin.list_settable_features(targetId=7705)) == 1
    plugin.bridge_devices[BARE] = {"friendly_name": "Den Mystery", "_mqtt_prefix": HOUSE,
                                   "definition": {"exposes": [
                                       {"name": "battery", "property": "battery",
                                        "type": "numeric", "access": 1}]}}
    assert plugin.list_settable_features(targetId=7704) == [
        ("none", "-- this device offers nothing to set --")]


@pytest.mark.parametrize("exposes", [None, "text", [None, 7, "x", {"features": "odd"}],
                                     [{"property": "a", "type": "enum", "access": "2"}],
                                     [{"property": "a", "type": "enum", "access": True}],
                                     [{"property": 7, "type": "enum", "access": 2}],
                                     [{"property": "a", "type": "odd", "access": 2}]])
def test_an_odd_definition_offers_nothing_and_does_not_raise(exposes):
    assert list(set_feature.iter_settable_features(exposes)) == []


ODD_FEATURES = [
    {"property": "a", "name": "a", "type": ["enum"], "access": 2, "values": ["x"]},
    {"property": "b", "name": "b", "type": {"enum": 1}, "access": 2},
    {"property": "c", "name": "c", "type": "enum", "access": 2, "values": 7},
    {"property": "d", "name": "d", "type": "enum", "access": 2, "values": "low"},
    {"property": "e", "name": "e", "type": "enum", "access": 2, "values": [["low"], {}]},
    {"property": "f", "name": "f", "type": "numeric", "access": 2, "value_min": "low"},
    {"property": "g", "name": "g", "type": "numeric", "access": 2, "value_max": [9]},
    {"property": "h", "name": "h", "type": "numeric", "access": 2, "value_step": True},
    {"property": "i", "name": "i", "type": "numeric", "access": 2, "presets": 7},
]


@pytest.mark.parametrize("feature", ODD_FEATURES, ids=lambda f: f["property"])
def test_a_feature_of_the_wrong_shape_is_not_settable_and_raises_nothing(
        plugin, devices, monkeypatch, logs, feature):
    """A list as the type, values 7, a lowest value of "low" or presets 7:
    zigbee2mqtt sends none of them, and reading one raised TypeError."""
    out = _published(plugin, monkeypatch)
    good = {"property": "mode", "name": "mode", "label": "Mode", "type": "enum",
            "access": 7, "values": ["eco", "comfort"]}
    assert [f["property"] for f in set_feature.iter_settable_features([feature, good])] \
        == ["mode"]
    plugin.bridge_devices[BULB]["definition"]["exposes"] = [feature, good]
    rows = plugin.list_settable_features(targetId=7702)
    assert feature["property"] not in [v for v, _ in rows] and "mode" in [v for v, _ in rows]
    name = feature["property"]
    assert plugin.list_feature_values(valuesDict={"feature": name},
                                      targetId=7702)[0][0] == "none"
    chosen = plugin.set_feature_chosen(indigo.Dict({"feature": name}), "", 7702)
    assert chosen["featureKind"] == "none"
    ok, _saved, errors = _check(plugin, 7702, feature=name, enumValue="x", numberValue="1")
    assert ok is False and "feature" in errors
    assert _run(plugin, devices["Den Bulb"], feature=name, enumValue="x",
                numberValue="1") is False
    assert out == [] and logs.at("ERROR") == []
    assert _run(plugin, devices["Den Bulb"], feature="mode", enumValue="eco") is True
    assert out == [(f"{HOUSE}/Den Bulb/set", {"mode": "eco"})]


def test_a_plain_enum_or_number_with_nothing_else_given_is_still_settable():
    bare = [{"property": "a", "type": "enum", "access": 2},
            {"property": "b", "type": "numeric", "access": 2},
            {"property": "c", "type": "numeric", "access": 2, "value_min": 0,
             "value_max": 2.5, "value_step": 0.5, "presets": []},
            {"property": "d", "type": "enum", "access": 2, "values": ["x", 1, 2.5]}]
    assert [f["property"] for f in set_feature.iter_settable_features(bare)] == \
        ["a", "b", "c", "d"]


def test_the_values_menu_is_the_features_own(plugin, devices):
    rows = plugin.list_feature_values(valuesDict={"feature": "motion_sensitivity"},
                                      targetId=7701)
    assert rows == [("low", "low"), ("medium", "medium"), ("high", "high")]
    rows = plugin.list_feature_values(valuesDict={"feature": "spatial_learning"},
                                      targetId=7701)
    assert rows == [("start_learning", "start learning")]
    for chosen in ("absence_delay_timer", "none", "heading_settings", "", None):
        assert plugin.list_feature_values(valuesDict={"feature": chosen},
                                          targetId=7701)[0][0] == "none"


def test_choosing_a_feature_shows_its_field_and_whether_it_is_held(plugin, devices):
    def chosen(feature, dev_id=7701):
        return plugin.set_feature_chosen(indigo.Dict({"feature": feature}), "", dev_id)
    out = chosen("motion_sensitivity")
    assert out["featureKind"] == "enum" and out["featureHeld"] == "yes"
    assert out["featureHeldNote"].startswith("kept at high by Device Settings")
    out = chosen("absence_delay_timer")
    assert out["featureKind"] == "number" and out["featureHeld"] == "no"
    assert out["featureTakes"] == "from 10 to 300 in steps of 5 s"
    assert chosen("ai_sensitivity_adaptive")["featureKind"] == "binary"
    assert chosen("note")["featureKind"] == "text"
    for nothing in ("none", "heading_commands", "", "no_such_feature"):
        out = chosen(nothing)
        assert out["featureKind"] == "none" and out["featureHeld"] == "no"
    assert chosen("motion_sensitivity", dev_id=7704)["featureKind"] == "none"
    assert plugin.set_feature_chosen(None, "", 7701) is None


# ── Sending ─────────────────────────────────────────────────────────────────

def test_a_choice_is_sent_once_with_zigbee2mqtts_own_token(plugin, devices, monkeypatch):
    out = _published(plugin, monkeypatch)
    assert _run(plugin, devices["Den Sensor"], feature="motion_sensitivity",
                enumValue="MEDIUM") is True
    assert out == [(f"{HOUSE}/Den Sensor/set", {"motion_sensitivity": "medium"})]


def test_on_and_off_send_the_features_own_words(plugin, devices, monkeypatch):
    out = _published(plugin, monkeypatch)
    _run(plugin, devices["Den Sensor"], feature="ai_sensitivity_adaptive", binaryValue=True)
    _run(plugin, devices["Den Sensor"], feature="ai_sensitivity_adaptive", binaryValue="false")
    assert [p for _t, p in out] == [{"ai_sensitivity_adaptive": "ON"},
                                    {"ai_sensitivity_adaptive": "OFF"}]


def test_a_number_is_checked_against_range_step_and_presets(plugin, devices, monkeypatch,
                                                            logs):
    out = _published(plugin, monkeypatch)
    sensor, bulb = devices["Den Sensor"], devices["Den Bulb"]
    assert _run(plugin, sensor, feature="absence_delay_timer", numberValue="120") is True
    assert _run(plugin, bulb, feature="color_temp_startup", numberValue="previous") is True
    assert _run(plugin, bulb, feature="color_temp_startup", numberValue=" 370 ") is True
    assert [p for _t, p in out] == [{"absence_delay_timer": 120},
                                    {"color_temp_startup": 65535},
                                    {"color_temp_startup": 370}]
    for bad in ("5", "301", "122", "lots", "", "nan", "inf", "1e999", None, True):
        assert _run(plugin, sensor, feature="absence_delay_timer", numberValue=bad) is False
    assert len(out) == 3 and len(logs.at("ERROR")) == 10
    assert "from 10 to 300 in steps of 5 s" in logs.at("ERROR")[0]


def test_a_composites_child_is_sent_inside_its_parent(plugin, devices, monkeypatch):
    out = _published(plugin, monkeypatch)
    _run(plugin, devices["Den Bulb"], feature="color_options__execute_if_off",
         binaryValue=True)
    assert out == [(f"{HOUSE}/Den Bulb/set", {"color_options": {"execute_if_off": True}})]


def test_text_is_sent_as_typed_and_blank_is_refused(plugin, devices, monkeypatch, logs):
    out = _published(plugin, monkeypatch)
    assert _run(plugin, devices["Den Sensor"], feature="note", textValue=" hall ") is True
    assert _run(plugin, devices["Den Sensor"], feature="note", textValue="  ") is False
    assert out == [(f"{HOUSE}/Den Sensor/set", {"note": "hall"})]


def test_a_command_with_one_value_needs_no_value_chosen(plugin, devices, monkeypatch):
    out = _published(plugin, monkeypatch)
    _run(plugin, devices["Den Sensor"], feature="restart_device")
    _run(plugin, devices["Den Sensor"], feature="spatial_learning", enumValue="none")
    assert [p for _t, p in out] == [{"restart_device": "restart_device"},
                                    {"spatial_learning": "start_learning"}]


def test_a_script_can_give_a_plain_value(plugin, devices, monkeypatch):
    out = _published(plugin, monkeypatch)
    sensor = devices["Den Sensor"]
    _run(plugin, sensor, feature="motion_sensitivity", value="low")
    _run(plugin, sensor, feature="absence_delay_timer", value=60)
    _run(plugin, sensor, feature="ai_sensitivity_adaptive", value="off")
    assert [p for _t, p in out] == [{"motion_sensitivity": "low"},
                                    {"absence_delay_timer": 60},
                                    {"ai_sensitivity_adaptive": "OFF"}]


def test_a_value_the_feature_does_not_list_is_refused(plugin, devices, monkeypatch, logs):
    out = _published(plugin, monkeypatch)
    for props in ({"feature": "motion_sensitivity", "enumValue": "extreme"},
                  {"feature": "motion_sensitivity"},
                  {"feature": "motion_sensitivity", "enumValue": "none"},
                  {"feature": "ai_sensitivity_adaptive", "binaryValue": "perhaps"},
                  {"feature": "ai_sensitivity_adaptive"}):
        assert _run(plugin, devices["Den Sensor"], **props) is False
    assert out == [] and len(logs.at("ERROR")) == 5
    assert "Choose one of: low, medium, high." in logs.at("ERROR")[0]


def test_an_unknown_feature_or_device_is_refused_cleanly(plugin, devices, monkeypatch, logs):
    out = _published(plugin, monkeypatch)
    sensor = devices["Den Sensor"]
    for feature in ("presence", "linkquality", "schedule", "heading_commands", "none",
                    "", None, "no_such_thing"):
        assert _run(plugin, sensor, feature=feature, enumValue="x") is False
    assert _run(plugin, devices["Den Mystery"], feature="motion_sensitivity",
                enumValue="low") is False
    plugin.bridge_devices.pop(SENSOR)
    assert _run(plugin, sensor, feature="motion_sensitivity", enumValue="low") is False
    assert out == [] and len(logs.at("WARNING")) == 10 and logs.at("ERROR") == []
    assert "has not arrived yet, or the device is not in zigbee2mqtt's list" \
        in logs.at("WARNING")[-1]


def test_no_device_given_is_refused(plugin, devices, monkeypatch, logs):
    out = _published(plugin, monkeypatch)
    action = FakeAction(props={"feature": "motion_sensitivity", "enumValue": "low"})
    action.deviceId = 424242
    assert plugin.action_set_device_feature(action) is False
    assert out == []


def test_it_is_sent_once_and_never_again(plugin, devices, monkeypatch):
    out = _published(plugin, monkeypatch)
    _run(plugin, devices["Den Sensor"], feature="restart_device")
    for _ in range(3):
        plugin._drain_queue()
        plugin._process_message(f"{HOUSE}/Den Sensor", {"presence": True})
    assert [t for t, _p in out if t.endswith("/set")] == [f"{HOUSE}/Den Sensor/set"]


def test_a_failed_publish_says_so_and_returns_false(plugin, devices, monkeypatch, logs):
    _published(plugin, monkeypatch, works=False)
    assert _run(plugin, devices["Den Sensor"], feature="motion_sensitivity",
                enumValue="low") is False
    assert len(logs.at("ERROR")) == 1


# ── Held features ───────────────────────────────────────────────────────────

def test_a_one_off_change_to_a_held_feature_says_it_will_be_put_back(plugin, devices,
                                                                     monkeypatch, logs):
    out = _published(plugin, monkeypatch)
    sensor = devices["Den Sensor"]
    _run(plugin, sensor, feature="motion_sensitivity", enumValue="low")
    assert out == [(f"{HOUSE}/Den Sensor/set", {"motion_sensitivity": "low"})]
    assert logs.activity_has("'motion_sensitivity' is held at high by its Device Settings")
    assert logs.activity_has("Edit Device Settings")
    assert logs.event == []                             # the Event Log stays quiet
    assert sensor.pluginProps["z2mset_motion_sensitivity"] == "high"   # the hold is untouched
    logs.activity.clear()
    _run(plugin, sensor, feature="motion_sensitivity", enumValue="high")
    assert not logs.activity_has("is held at")          # the same value: nothing to put back


def test_the_action_changes_no_held_value_and_sends_nothing_by_itself(plugin, devices,
                                                                      monkeypatch):
    out = _published(plugin, monkeypatch)
    before = dict(devices["Den Sensor"].pluginProps.items())
    plugin.list_settable_features(targetId=7701)
    plugin.list_feature_values(valuesDict={"feature": "motion_sensitivity"}, targetId=7701)
    plugin.set_feature_chosen(indigo.Dict({"feature": "motion_sensitivity"}), "", 7701)
    _check(plugin, 7701, feature="motion_sensitivity", enumValue="low")
    assert out == [] and dict(devices["Den Sensor"].pluginProps.items()) == before


# ── Saving the dialog ───────────────────────────────────────────────────────

def test_the_dialog_checks_the_value_against_the_feature(plugin, devices):
    assert _check(plugin, 7701, feature="motion_sensitivity", enumValue="low")[0] is True
    assert _check(plugin, 7701, feature="motion_sensitivity", enumValue="odd")[2] == {
        "enumValue"}
    assert _check(plugin, 7701, feature="absence_delay_timer", numberValue="7")[2] == {
        "numberValue"}
    assert _check(plugin, 7701, feature="absence_delay_timer", numberValue="60")[0] is True
    assert _check(plugin, 7701, feature="note", textValue="")[2] == {"textValue"}
    assert _check(plugin, 7701, feature="ai_sensitivity_adaptive", binaryValue=False)[0] is True
    assert _check(plugin, 7701, feature="restart_device", enumValue="none")[0] is True
    for nothing in ("none", "heading_settings", "", "presence"):
        assert _check(plugin, 7701, feature=nothing)[2] == {"feature"}
    assert _check(plugin, 7704, feature="motion_sensitivity", enumValue="low")[2] == {
        "feature"}
    assert _check(plugin, 0, feature="motion_sensitivity", enumValue="low")[2] == {"feature"}


def test_saving_stores_the_true_kind_whatever_the_hidden_field_held(plugin, devices):
    ok, saved, _ = _check(plugin, 7701, feature="motion_sensitivity", enumValue="low",
                          featureKind="number", featureHeld="no")
    assert ok and saved["featureKind"] == "enum" and saved["featureHeld"] == "yes"


def test_the_action_is_declared_for_radios_with_fields_that_can_be_seen():
    root = ET.parse(SERVER_DIR / "Actions.xml").getroot()
    action = next(a for a in root if a.get("id") == "setDeviceFeature")
    assert action.findtext("Name") == "Set Device Feature"
    assert action.get("uiPath") == "DeviceActions"
    assert "Group" not in action.get("deviceFilter")
    assert "self.z2mCoordinator" not in action.get("deviceFilter")
    fields = {f.get("id"): f for f in action.iter("Field")}
    # A visibility test is a "contains", so the kind is never empty and no
    # kind's word sits inside another's.
    assert fields["featureKind"].get("defaultValue") == "none"
    kinds = ["none"] + sorted(set(set_feature.FEATURE_KINDS.values()))
    assert not any(a != b and a in b for a in kinds for b in kinds)
    for field_id, kind in set_feature.VALUE_FIELDS.items():
        assert fields[kind].get("visibleBindingId") == "featureKind"
        assert fields[kind].get("visibleBindingValue") == field_id
    label = fields["label_feature_held_info"].findtext("Label")
    assert "put back at the device's next report" in label
    assert "Device Settings section" in label
    assert "script of your own" in label and "lock on the device" in label


def test_publish_custom_payload_is_still_there(plugin, devices, monkeypatch):
    out = _published(plugin, monkeypatch)
    plugin.action_publish_custom(
        FakeAction(props={"json_payload": '{"detection_range": 16777215}'}),
        dev=devices["Den Sensor"])
    assert out == [(f"{HOUSE}/Den Sensor/set", {"detection_range": 16777215})]
