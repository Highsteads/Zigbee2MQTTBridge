#! /usr/bin/env python
# -*- coding: utf-8 -*-
# Filename:    test_held_reporting.py
# Description: Held reporting settings: the plugin keeps a device's Zigbee
#              reporting figures in the device's own props, says where
#              zigbee2mqtt differs, and sends the figures that differ when a
#              user asks, or by itself only with "Put held reporting back by
#              itself" ticked. Nothing but reporting requests is published.
# Author:      CliveS & Claude Fable 5.2
# Date:        08-12-2026
# Version:     1.0
"""Where the payload shapes come from. The device list entries follow
zigbee2mqtt's documented bridge/devices message (endpoints.<n> with bindings,
configured_reportings and clusters). The request and its reply follow
zigbee2mqtt's lib/extension/bridge.ts as read on GitHub at tags 1.42.0, 2.6.0,
2.7.0, 2.13.0 and 2.14.3: bridge/request/device/reporting/configure from
2.7.0, bridge/request/device/configure_reporting before it and still taken
to 2.14.3, where it is marked to go in 3.0, answered on bridge/response/<the
same name> with status, data and our transaction. The plugin keeps to the
older name below 3.0, the one seen to work on a live network. None of it was
recorded from a live bridge. Addresses, names and figures are made up."""

import json
import time
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

import z2m_reporting as rep

HOUSE   = "zigbee2mqtt"
PLUG_A  = "0x00124b00deadbe41"
PLUG_B  = "0x00124b00deadbe42"
OTHER   = "0x00124b00deadbe43"
NEW     = f"{HOUSE}/bridge/request/device/reporting/configure"
OLD     = f"{HOUSE}/bridge/request/device/configure_reporting"
BUNDLE  = (Path(__file__).resolve().parent.parent / "Zigbee2MQTTBridge.indigoPlugin"
           / "Contents" / "Server Plugin")

VOLTS   = ("haElectricalMeasurement", "rmsVoltage")
WATTS   = ("haElectricalMeasurement", "activePower")
ENERGY  = ("seMetering", "currentSummDelivered")
FIGURES = ("1 haElectricalMeasurement rmsVoltage 20 600 5, "
           "1 haElectricalMeasurement activePower 15 600 8, "
           "1 seMetering currentSummDelivered 120 1800 25")
WANTED  = {VOLTS: (20, 600, 5), WATTS: (15, 600, 8), ENERGY: (120, 1800, 25)}
DEFAULT = {VOLTS: (5, 3600, 5), WATTS: (5, 3600, 5), ENERGY: (5, 3600, 1)}


def _rows(figures):
    return [{"cluster": cluster, "attribute": attribute,
             "minimum_report_interval": low, "maximum_report_interval": high,
             "reportable_change": change}
            for (cluster, attribute), (low, high, change) in figures.items()]


def _entry(ieee, fname, figures=None, model="PLUG-1", rows=None, **more):
    entry = {"ieee_address": ieee, "friendly_name": fname, "type": "Router",
             "interview_completed": True, "interview_state": "SUCCESSFUL",
             "power_source": "Mains (single phase)",
             "definition": {"model": model, "vendor": "Made Up", "exposes": [
                 {"type": "switch", "features": [
                     {"name": "state", "property": "state", "type": "binary",
                      "access": 7}]}]},
             "endpoints": {"1": {
                 "bindings": [],
                 "configured_reportings": rows if rows is not None
                 else _rows(DEFAULT if figures is None else figures),
                 "clusters": {"input": ["genBasic", "genOnOff",
                                        "haElectricalMeasurement", "seMetering"],
                              "output": ["genOta"]},
                 "scenes": []}}}
    entry.update(more)
    return entry


class House:
    """The plugin with three plugs and what it published."""

    def __init__(self, plugin, make_device, monkeypatch):
        self.plugin = plugin
        self.out = []
        self.works = True
        monkeypatch.setattr(plugin, "_publish",
                            lambda t, p: self.out.append((t, p)) or self.works)
        plugin.mqtt_connected = True
        plugin._bridge_info_cache[HOUSE] = {"version": "2.13.0"}
        plugin._bridge_state_cache[HOUSE] = "online"
        self.a = self._plug(make_device, 8401, "Kettle Plug", PLUG_A, "PLUG-1")
        self.b = self._plug(make_device, 8402, "Lamp Plug", PLUG_B, "PLUG-1")
        self.c = self._plug(make_device, 8403, "Fan Plug", OTHER, "PLUG-9")
        self.lists()

    def _plug(self, make_device, dev_id, name, ieee, model):
        dev = make_device(dev_id, name, "z2mRelay",
                          pluginProps={"friendly_name": name, "ieee_address": ieee,
                                       "mqtt_prefix": HOUSE, "vendor": "Made Up",
                                       "model": model, "has_power": True,
                                       "power_source": "Mains (single phase)",
                                       "z2mset_metering_only_mode": "ON"})
        self.plugin.ieee_map[ieee] = dev.id
        self.plugin.friendly_name_map[(HOUSE, name)] = dev.id
        return dev

    def lists(self, a=None, b=None, c=None, retained=False):
        """zigbee2mqtt publishes its device list."""
        entries = [_entry(PLUG_A, "Kettle Plug", a), _entry(PLUG_B, "Lamp Plug", b),
                   _entry(OTHER, "Fan Plug", c, model="PLUG-9")]
        self.plugin._current_retained = retained
        try:
            self.plugin._process_message(f"{HOUSE}/bridge/devices", entries)
        finally:
            self.plugin._current_retained = False

    def hold(self, dev=None, **values):
        dev = dev or self.a
        asked = {"targetDevice": str(dev.id), "source": "figures", "figures": FIGURES}
        asked.update(values)
        return self.plugin.menu_hold_reporting(asked)

    def held(self, dev=None):
        import indigo
        return indigo.devices[(dev or self.a).id].pluginProps.get("z2mrep_held")

    def answer(self, index=-1, status="ok", error=None, then=None):
        """zigbee2mqtt answers request `index`. On success it publishes its
        device list first, as bridge.ts does: `then` is what that list shows
        for the three plugs."""
        topic, body = self.out[index]
        kind = topic.split("/bridge/request/")[1]
        if then is not None:
            self.lists(*then)
        payload = {"status": status, "data": {} if error else dict(body),
                   "transaction": body["transaction"]}
        if error:
            payload["error"] = error
        self.plugin._process_message(f"{HOUSE}/bridge/response/{kind}", payload)

    def steady(self, seconds=rep.STEADY_SECONDS):
        """The run loop's check, `seconds` after the last list: an automatic
        send waits until a device's list has stood still for a minute."""
        self.plugin._check_reporting_steady(now=time.time() + seconds)

    def sent(self):
        """(attribute, shortest, longest, change, device id) for each request."""
        return [(p["attribute"], p["minimum_report_interval"],
                 p["maximum_report_interval"], p["reportable_change"], p["id"])
                for _t, p in self.out]


@pytest.fixture
def house(plugin, make_device, monkeypatch):
    import indigo
    from indigo_stub import DeviceShim
    monkeypatch.setattr(indigo, "device", DeviceShim(indigo.devices), raising=False)
    return House(plugin, make_device, monkeypatch)


# ── Typed figures and the limits ─────────────────────────────────────────────

def test_typed_figures_become_entries():
    entries, problems = rep.parse_figures(FIGURES)
    assert problems == []
    assert entries == [
        {"endpoint": 1, "cluster": "haElectricalMeasurement", "attribute": "rmsVoltage",
         "min": 20, "max": 600, "change": 5},
        {"endpoint": 1, "cluster": "haElectricalMeasurement", "attribute": "activePower",
         "min": 15, "max": 600, "change": 8},
        {"endpoint": 1, "cluster": "seMetering", "attribute": "currentSummDelivered",
         "min": 120, "max": 1800, "change": 25}]
    assert rep.figures_text(entries) == FIGURES


def test_entries_may_be_parted_by_new_lines_or_semicolons():
    entries, problems = rep.parse_figures(
        "1 genOnOff onOff 5 3600 0\n2 genOnOff onOff 5 3600 0; 3 6 0 10 600 0.5")
    assert problems == []
    assert [(e["endpoint"], e["cluster"], e["attribute"], e["change"]) for e in entries] \
        == [(1, "genOnOff", "onOff", 0), (2, "genOnOff", "onOff", 0), (3, 6, 0, 0.5)]


@pytest.mark.parametrize("text, reason", [
    ("1 genOnOff onOff 5 3600", "is not an entry"),
    ("1 genOnOff onOff 5 3600 0 9", "is not an entry"),
    ("one genOnOff onOff 5 3600 0", "is not an entry"),
    ("1 genOnOff onOff five 3600 0", "is not an entry"),
    ("1 genOnOff onOff 5.5 3600 0", "is not an entry"),
    ("1 genOnOff onOff 5 3600 lots", "is not an entry"),
    ("1 gen/OnOff onOff 5 3600 0", "is not an entry"),
    ("1 genOnOff on\"Off 5 3600 0", "is not an entry"),
    ("1 genOnOff onOff 5 3600 nan", "is not an entry"),
    ("1 genOnOff onOff 5 3600 inf", "is not an entry"),
    ("1 genOnOff onOff 4 3600 0", "at least 5 seconds"),
    ("1 genOnOff onOff 0 3600 0", "at least 5 seconds"),
    ("1 genOnOff onOff -5 3600 0", "at least 5 seconds"),
    ("1 genOnOff onOff 60 59 0", "at least the shortest"),
    ("1 genOnOff onOff 5 65001 0", "at most 65000"),
    ("1 genOnOff onOff 5 65535 0", "at most 65000"),
    ("1 genOnOff onOff 5 3600 -1", "cannot be negative"),
    ("0 genOnOff onOff 5 3600 0", "from 1 to 254"),
    ("255 genOnOff onOff 5 3600 0", "from 1 to 254"),
    ("1 genOnOff onOff 5 3600 0, 1 genOnOff onOff 9 3600 0", "given twice"),
])
def test_figures_outside_the_limits_are_refused_in_plain_words(text, reason):
    entries, problems = rep.parse_figures(text)
    assert len(problems) == 1 and reason in problems[0]
    assert problems[0].isascii()
    assert all(rep.check_entry(e) is None for e in entries)


@pytest.mark.parametrize("junk", [None, "", "   ", ",,,", 7, ["1 genOnOff onOff 5 9 0"],
                                  {"a": 1}, b"1 genOnOff onOff 5 9 0", True])
def test_junk_in_the_figures_field_never_raises(junk):
    entries, problems = rep.parse_figures(junk)
    assert isinstance(entries, list) and isinstance(problems, list)


def test_the_limits_sit_at_their_edges():
    assert rep.parse_figures("1 genOnOff onOff 5 5 0") == (
        [{"endpoint": 1, "cluster": "genOnOff", "attribute": "onOff",
          "min": 5, "max": 5, "change": 0}], [])
    assert rep.parse_figures("254 genOnOff onOff 65000 65000 0")[1] == []


# ── Which request name ───────────────────────────────────────────────────────

@pytest.mark.parametrize("version, kind", [
    ("3.0.0", "device/reporting/configure"),
    ("3.0.0-dev", "device/reporting/configure"),
    ("v3.1.2", "device/reporting/configure"),
    ("10.0.0", "device/reporting/configure"),
    ("2.99.9", "device/configure_reporting"),
    ("2.14.3", "device/configure_reporting"),
    ("2.13.0", "device/configure_reporting"),
    ("2.7.0", "device/configure_reporting"),
    ("2.6.3", "device/configure_reporting"),
    ("2.0.0", "device/configure_reporting"),
    ("1.42.0", "device/configure_reporting"),
    ("", "device/configure_reporting"),
    (None, "device/configure_reporting"),
    ("unknown", "device/configure_reporting"),
    (2, "device/configure_reporting"),
])
def test_the_request_name_goes_by_the_version_zigbee2mqtt_reports(version, kind):
    assert rep.reporting_request_kind(version) == kind


# ── Reading zigbee2mqtt's device list ────────────────────────────────────────

def test_what_zigbee2mqtt_has_set_is_read_from_its_device_list():
    current = rep.current_reporting(_entry(PLUG_A, "Kettle Plug"))
    assert [(e["cluster"], e["attribute"], e["min"], e["max"], e["change"])
            for e in current] == [
        ("haElectricalMeasurement", "activePower", 5, 3600, 5),
        ("haElectricalMeasurement", "rmsVoltage", 5, 3600, 5),
        ("seMetering", "currentSummDelivered", 5, 3600, 1)]
    assert all(e["endpoint"] == 1 for e in current)


@pytest.mark.parametrize("entry", [
    None, {}, {"endpoints": None}, {"endpoints": []}, {"endpoints": {"1": None}},
    {"endpoints": {"1": {"configured_reportings": "none"}}},
    {"endpoints": {"1": {"configured_reportings": [None, 4, "x", {}]}}},
    {"endpoints": {"x": {"configured_reportings": _rows(DEFAULT)}}},
    {"endpoints": {"1": {"configured_reportings": [
        {"cluster": "genOnOff", "attribute": "onOff",
         "minimum_report_interval": "soon", "maximum_report_interval": 9,
         "reportable_change": 0}]}}},
])
def test_a_device_list_not_in_the_documented_shape_reads_as_nothing(entry):
    assert rep.current_reporting(entry) == []


def test_a_row_with_no_change_figure_is_kept_as_unknown_never_as_zero():
    rows = [{"cluster": "genOnOff", "attribute": "onOff",
             "minimum_report_interval": 10, "maximum_report_interval": 3600}]
    current = rep.current_reporting(_entry(PLUG_A, "Kettle Plug", rows=rows))
    assert current[0]["change"] is None
    held, _ = rep.parse_figures("1 genOnOff onOff 10 3600 0")
    assert rep.differences(held, current) == []          # no figure is not a difference
    held, _ = rep.parse_figures("1 genOnOff onOff 20 3600 0")
    assert len(rep.differences(held, current)) == 1
    assert rep.check_entry(current[0]) == "zigbee2mqtt gives no smallest change for it"
    assert rep.entry_text(current[0]).endswith(" ?")


def test_only_the_entries_that_differ_are_differences():
    held, _ = rep.parse_figures(FIGURES)
    now = rep.current_reporting(_entry(PLUG_A, "Kettle Plug",
                                       {VOLTS: (20, 600, 5), WATTS: (5, 3600, 5)}))
    differing = rep.differences(held, now)
    assert [(h["attribute"], None if c is None else c["min"]) for h, c in differing] \
        == [("activePower", 5), ("currentSummDelivered", None)]


def test_a_whole_number_sent_back_as_a_float_is_the_same_figure():
    held, _ = rep.parse_figures("1 genOnOff onOff 10 3600 5")
    rows = [{"cluster": "genOnOff", "attribute": "onOff",
             "minimum_report_interval": 10.0, "maximum_report_interval": 3600,
             "reportable_change": 5.0}]
    assert rep.differences(held, rep.current_reporting(
        _entry(PLUG_A, "Kettle Plug", rows=rows))) == []


# ── Holding ──────────────────────────────────────────────────────────────────

def test_typed_figures_are_kept_with_the_device_and_nothing_is_sent(house, logs):
    before = dict(house.a.pluginProps)
    assert house.hold() is True
    assert json.loads(house.held()) == rep.parse_figures(FIGURES)[0]
    after = dict(house.a.pluginProps)
    after.pop("z2mrep_held")
    assert after == before, "every other prop, the relay lock among them, is as it was"
    assert house.out == []
    assert logs.event_messages == [
        f"Kettle Plug: now holds 3 reporting entries: {FIGURES}. Nothing was sent."]
    assert house.held(house.b) is None and house.held(house.c) is None


def test_keeping_what_zigbee2mqtt_has_now_takes_only_what_may_be_held(house, logs):
    house.lists(a={VOLTS: (30, 300, 10), WATTS: (0, 3600, 5)})
    assert house.hold(source="now", figures="ignored") is True
    assert rep.figures_text(json.loads(house.held())) == \
        "1 haElectricalMeasurement rmsVoltage 30 300 10"
    left = [m for m in logs.event_messages if "not taken to be held" in m]
    assert len(left) == 1 and "activePower" in left[0] and "at least 5 seconds" in left[0]
    assert house.out == []


def test_keeping_what_zigbee2mqtt_has_now_is_refused_when_there_is_none(house):
    house.lists(a={})
    before = dict(house.a.pluginProps)
    ok, _values, errors = house.hold(source="now")
    assert ok is False and "no reporting" in errors["source"]
    assert dict(house.a.pluginProps) == before and house.out == []


def test_stopping_takes_the_figures_away_and_sends_nothing(house, logs):
    house.hold()
    assert house.hold(source="stop") is True
    assert house.held() is None
    assert house.out == []
    assert "no longer holds reporting settings" in logs.event_messages[-1]
    assert house.plugin.list_held_devices() == [
        ("none", "-- no device holds reporting settings --")]


@pytest.mark.parametrize("values, field, words", [
    ({"figures": ""}, "figures", "Type at least one entry"),
    ({"figures": "1 genOnOff onOff 1 3600 0"}, "figures", "at least 5 seconds"),
    ({"figures": "2 genOnOff onOff 5 3600 0"}, "figures", "no endpoint 2"),
    ({"figures": "1 genLevelCtrl currentLevel 5 3600 1"}, "figures",
     "no cluster genLevelCtrl on endpoint 1"),
    ({"source": "sideways"}, "source", "Choose what to hold"),
    ({"targetDevice": ""}, "targetDevice", "Choose a Zigbee device"),
    ({"targetDevice": "none"}, "targetDevice", "Choose a Zigbee device"),
    ({"targetDevice": "99999"}, "targetDevice", "Choose a Zigbee device"),
    ({"targetDevice": None}, "targetDevice", "Choose a Zigbee device"),
])
def test_a_wrong_field_keeps_the_dialog_open_and_saves_nothing(house, values, field, words):
    before = dict(house.a.pluginProps)
    ok, _values, errors = house.hold(**values)
    assert ok is False
    assert words in errors[field]
    assert dict(house.a.pluginProps) == before
    assert house.out == []


def test_a_cluster_given_by_number_is_not_judged_against_the_names(house):
    assert house.hold(figures="1 2820 1285 20 600 5") is True
    assert json.loads(house.held())[0]["cluster"] == 2820


def test_the_same_figures_go_to_ticked_devices_of_the_same_model_only(house, logs):
    assert house.hold(copyTo=[str(house.b.id), str(house.c.id), "none", "junk"]) is True
    assert house.held(house.b) == house.held()
    assert house.held(house.c) is None
    warned = logs.at("WARNING")
    assert len(warned) == 1 and "Fan Plug is not the same make and model" in warned[0]
    assert "Kettle Plug and Lamp Plug: now hold 3 reporting entries" in logs.event_messages[-1]
    assert house.out == []
    assert house.plugin.list_same_model_devices(valuesDict={"targetDevice": str(house.a.id)}) \
        == [(str(house.b.id), "Lamp Plug")]


def test_picking_a_device_fills_the_figures_and_shows_what_is_set(house):
    values = house.plugin.reporting_device_chosen({"targetDevice": str(house.a.id)})
    assert values["figures"] == (
        "1 haElectricalMeasurement activePower 5 3600 5, "
        "1 haElectricalMeasurement rmsVoltage 5 3600 5, "
        "1 seMetering currentSummDelivered 5 3600 1")
    house.hold()
    values = house.plugin.reporting_device_chosen({"targetDevice": str(house.a.id)})
    assert values["figures"] == FIGURES
    rows = house.plugin.list_reporting_now(valuesDict={"targetDevice": str(house.a.id)})
    assert rows[1] == ("1 haElectricalMeasurement rmsVoltage 5 3600 5",
                       "1 haElectricalMeasurement rmsVoltage 5 3600 5 - differs "
                       "from the figures held")
    assert house.plugin.reporting_device_chosen({"targetDevice": "none"})["figures"] == ""
    assert house.plugin.list_reporting_now() == [("none", "-- choose a device --")]
    assert house.plugin.reporting_device_chosen(None) is None


def test_figures_put_in_the_props_by_hand_outside_the_limits_are_not_used(house):
    house.a.pluginProps["z2mrep_held"] = json.dumps([
        {"endpoint": 1, "cluster": "genOnOff", "attribute": "onOff",
         "min": 1, "max": 3600, "change": 0},
        {"endpoint": 1, "cluster": "seMetering", "attribute": "currentSummDelivered",
         "min": 60, "max": 900, "change": 10},
        "junk", {"endpoint": 1}])
    assert [e["attribute"] for e in house.plugin._held_reporting(house.a)] == [
        "currentSummDelivered"]
    for junk in ("not json", "[1, 2", "{}", "7", 7):
        house.a.pluginProps["z2mrep_held"] = junk
        assert house.plugin._held_reporting(house.a) == []


# ── The action ───────────────────────────────────────────────────────────────

def test_the_action_holds_figures_for_its_device(house, make_action, logs):
    house.plugin.action_hold_reporting(
        make_action(props={"source": "figures", "figures": FIGURES,
                           "copyTo": str(house.b.id)}), house.a)
    assert house.held() and house.held(house.b) == house.held()
    assert house.out == []


def test_the_action_with_wrong_figures_saves_nothing_and_says_why(house, make_action, logs):
    house.plugin.action_hold_reporting(
        make_action(props={"source": "figures", "figures": "1 genOnOff onOff 2 9 0"}),
        house.a)
    assert house.held() is None and house.out == []
    warned = logs.at("WARNING")
    assert len(warned) == 1
    assert "Hold Reporting Settings saved nothing" in warned[0]


def test_the_actions_are_checked_when_they_are_saved(house):
    ok = house.plugin.validateActionConfigUi(
        {"source": "figures", "figures": FIGURES}, "holdReporting", house.a.id)
    assert ok is True or ok[0] is True
    bad = house.plugin.validateActionConfigUi(
        {"source": "figures", "figures": "nonsense"}, "holdReporting", house.a.id)
    assert bad[0] is False and "figures" in bad[2]
    bad = house.plugin.validateActionConfigUi(
        {"targetDevice": "12345"}, "reapplyReporting", 0)
    assert bad[0] is False and "targetDevice" in bad[2]
    ok = house.plugin.validateActionConfigUi({"targetDevice": "all"}, "reapplyReporting", 0)
    assert ok is True or ok[0] is True


# ── Check Reporting ──────────────────────────────────────────────────────────

def test_check_reporting_with_nothing_held_says_so(house, logs):
    assert house.plugin.check_reporting() is True
    assert logs.event_messages == [
        "Check Reporting: no device holds reporting settings. Use Hold Reporting "
        "Settings to keep a device's."]
    assert house.out == []


def test_check_reporting_names_each_device_that_differs(house, logs):
    house.hold(copyTo=[str(house.b.id)])
    house.lists(b=WANTED)
    logs.event.clear()
    house.plugin.check_reporting()
    warned = logs.at("WARNING")
    assert len(warned) == 1
    assert warned[0].startswith("  Kettle Plug: 3 of 3 held reporting entries differ "
                                "from zigbee2mqtt: ")
    assert ("rmsVoltage on haElectricalMeasurement (endpoint 1) is every 5 to 3600 "
            "seconds, or on a change of 5, held is every 20 to 600 seconds, or on a "
            "change of 5") in warned[0]
    assert logs.event_messages[-1] == (
        "Check Reporting: 2 devices hold reporting settings: 1 matches zigbee2mqtt "
        "and 1 differs. Re-apply Reporting sends the figures that differ.")
    assert all(m.isascii() for m in logs.event_messages)
    assert house.out == []


def test_check_reporting_says_when_an_entry_is_not_set_at_all(house, logs):
    house.hold()
    house.lists(a={VOLTS: (20, 600, 5), WATTS: (15, 600, 8)})
    house.plugin.check_reporting()
    warned = logs.at("WARNING")[-1]
    assert "1 of 3 held reporting entries differs" in warned
    assert "currentSummDelivered on seMetering (endpoint 1) is not set in zigbee2mqtt" \
        in warned


def test_check_reporting_says_when_a_device_cannot_be_checked(house, logs):
    house.hold()
    house.plugin.bridge_devices.pop(PLUG_A)
    house.plugin.check_reporting()
    assert any("Kettle Plug: not checked, zigbee2mqtt's device list does not hold it"
               in m for m in logs.at("WARNING"))
    assert "1 could not be checked" in logs.event_messages[-1]
    assert house.out == []


# ── Re-apply Reporting ───────────────────────────────────────────────────────

def test_reapply_sends_only_the_entries_that_differ_one_at_a_time(house, logs):
    house.hold()
    house.lists(a={VOLTS: (20, 600, 5), WATTS: (5, 3600, 5), ENERGY: (5, 3600, 1)})
    assert house.plugin.menu_reapply_reporting({"targetDevice": str(house.a.id)}) is True
    assert len(house.out) == 1, "the second waits for the first to be answered"
    topic, body = house.out[0][0], dict(house.out[0][1])
    assert topic == OLD
    assert body.pop("transaction").startswith("indigo-device_configure_reporting-")
    assert body == {"id": PLUG_A, "endpoint": 1, "cluster": "haElectricalMeasurement",
                    "attribute": "activePower", "minimum_report_interval": 15,
                    "maximum_report_interval": 600, "reportable_change": 8}
    house.answer(then=({VOLTS: (20, 600, 5), WATTS: (15, 600, 8), ENERGY: (5, 3600, 1)},
                       None, None))
    assert len(house.out) == 2 and house.out[1][1]["attribute"] == "currentSummDelivered"
    house.answer(then=(WANTED, None, None))
    assert len(house.out) == 2
    assert house.plugin._bridge_requests == {}
    assert logs.event_messages[-2:] == [
        "Re-apply Reporting: sending 2 reporting entries to Kettle Plug, one at a "
        "time. The log says how each device went.",
        "Kettle Plug: zigbee2mqtt set 2 reporting entries (activePower and "
        "currentSummDelivered)."]
    assert logs.at("WARNING") == []
    assert logs.activity_has("Kettle Plug: zigbee2mqtt set reporting for activePower on "
                             "haElectricalMeasurement (endpoint 1) to every 15 to 600 "
                             "seconds, or on a change of 8")


def test_reapply_to_all_goes_through_every_held_device_in_turn(house, logs):
    house.hold(copyTo=[str(house.b.id)])
    house.plugin.menu_reapply_reporting({"targetDevice": "all"})
    for _ in range(6):
        house.answer()
    assert [row[0] for row in house.sent()] == [
        "rmsVoltage", "activePower", "currentSummDelivered"] * 2
    assert [row[4] for row in house.sent()] == [PLUG_A] * 3 + [PLUG_B] * 3
    assert all(topic == OLD for topic, _p in house.out)
    assert not house.plugin._reporting_busy(house.a.id)
    assert not house.plugin._reporting_busy(house.b.id)


def test_a_device_that_already_matches_is_sent_nothing(house, logs):
    house.hold()
    house.lists(a=WANTED)
    house.plugin.menu_reapply_reporting({"targetDevice": str(house.a.id)})
    assert house.out == []
    assert logs.event_messages[-1] == (
        "Re-apply Reporting: Kettle Plug already matches zigbee2mqtt, so nothing was "
        "sent to it.")


def test_reapply_with_nothing_held_sends_nothing(house, logs):
    house.plugin.menu_reapply_reporting({"targetDevice": "all"})
    assert house.out == []
    assert "no device holds reporting settings" in logs.event_messages[-1]
    house.plugin.menu_reapply_reporting({"targetDevice": str(house.a.id)})
    assert house.out == []
    assert "Kettle Plug holds no reporting settings" in logs.at("WARNING")[-1]


@pytest.mark.parametrize("version, topic", [("2.6.0", OLD), (None, OLD), ("1.42.0", OLD),
                                            ("2.7.0", OLD), ("2.14.3", OLD),
                                            ("3.0.0", NEW)])
def test_the_request_goes_out_under_the_name_for_that_version(house, logs, version, topic):
    if version is None:
        house.plugin._bridge_info_cache.pop(HOUSE)
    else:
        house.plugin._bridge_info_cache[HOUSE] = {"version": version}
    house.hold(figures="1 seMetering currentSummDelivered 120 1800 25")
    house.plugin.menu_reapply_reporting({"targetDevice": "all"})
    assert [t for t, _p in house.out] == [topic]
    house.answer(then=({ENERGY: (120, 1800, 25)}, None, None))   # on the same name
    assert house.plugin._bridge_requests == {}
    assert "zigbee2mqtt set 1 reporting entry (currentSummDelivered)" \
        in logs.event_messages[-1]


def test_an_error_reply_is_said_plainly_and_the_rest_for_that_device_is_dropped(house, logs):
    house.hold(copyTo=[str(house.b.id)])
    house.plugin.menu_reapply_reporting({"targetDevice": "all"})
    house.answer(status="error", error="Failed to configure reporting (timeout)")
    warned = logs.at("WARNING")
    assert warned == [
        "Kettle Plug: zigbee2mqtt could not set its reporting for rmsVoltage on "
        "haElectricalMeasurement (endpoint 1): Failed to configure reporting "
        "(timeout). 2 more entries for it were not sent. A battery device has to be "
        "awake: press its button or set off its sensor, then run Re-apply Reporting."]
    assert warned[0].isascii()
    assert len(house.out) == 2 and house.out[1][1]["id"] == PLUG_B, \
        "the next device is still asked"
    assert not house.plugin._reporting_busy(house.a.id)


def test_no_answer_is_said_once_and_the_next_device_is_asked(house, logs):
    house.hold(copyTo=[str(house.b.id)])
    house.plugin.menu_reapply_reporting({"targetDevice": "all"})
    for request in house.plugin._bridge_requests.values():
        request["sent"] -= 61
    house.plugin._check_bridge_requests()
    warned = logs.at("WARNING")
    assert warned[0] == (f"zigbee2mqtt on '{HOUSE}' did not answer the request to set "
                         f"reporting on Kettle Plug. Check it is running, then try again.")
    assert warned[1] == ("Kettle Plug: zigbee2mqtt did not answer for rmsVoltage on "
                         "haElectricalMeasurement (endpoint 1). 2 more entries for it "
                         "were not sent.")
    assert len(warned) == 2
    assert len(house.out) == 2 and house.out[1][1]["id"] == PLUG_B
    assert not house.plugin._reporting_busy(house.a.id)


def test_a_request_that_cannot_be_published_is_not_shown_as_sent(house, logs):
    house.hold(copyTo=[str(house.b.id)])
    house.works = False
    house.plugin.menu_reapply_reporting({"targetDevice": "all"})
    assert len(house.out) == 1                       # tried once, refused
    assert house.plugin._bridge_requests == {}
    warned = logs.at("WARNING")
    assert warned == [
        "6 reporting requests for Kettle Plug and Lamp Plug were not sent, because the "
        "plugin could not publish to the MQTT broker. Run Re-apply Reporting once it "
        "is connected again."]
    assert not house.plugin._reporting_busy(house.a.id)
    assert not house.plugin._reporting_busy(house.b.id)
    house.works = True
    house.plugin.menu_reapply_reporting({"targetDevice": str(house.a.id)})
    assert len(house.out) == 2, "a later ask is not stuck behind the lost one"


def test_a_device_already_being_sent_its_figures_is_not_asked_twice(house, logs):
    house.hold()
    house.plugin.menu_reapply_reporting({"targetDevice": str(house.a.id)})
    house.plugin.menu_reapply_reporting({"targetDevice": str(house.a.id)})
    assert len(house.out) == 1
    assert "is already being sent its reporting figures" in logs.event_messages[-1]


def test_a_device_zigbee2mqtt_does_not_list_is_sent_nothing(house, logs):
    house.hold()
    house.plugin.bridge_devices.pop(PLUG_A)
    house.plugin.menu_reapply_reporting({"targetDevice": str(house.a.id)})
    assert house.out == []
    assert "nothing was sent to Kettle Plug, zigbee2mqtt's device list does not hold it" \
        in logs.at("WARNING")[-1]


def test_send_now_sends_as_the_figures_are_saved(house, logs):
    assert house.hold(applyNow=True) is True
    assert len(house.out) == 1 and house.out[0][0] == OLD
    assert not any("Nothing was sent" in m for m in logs.event_messages)


def test_the_reapply_action_takes_one_device_or_all(house, make_action, logs):
    house.hold(copyTo=[str(house.b.id)])
    house.plugin.action_reapply_reporting(make_action(props={"targetDevice": house.b.id}))
    assert len(house.out) == 1 and house.out[0][1]["id"] == PLUG_B
    house.plugin.action_reapply_reporting(make_action(props={"targetDevice": "4"}))
    assert len(house.out) == 1
    assert "nothing was sent" in logs.at("WARNING")[-1]
    house.plugin.action_reapply_reporting(make_action(props={}))      # all
    for _ in range(6):
        house.answer()
    assert {row[4] for row in house.sent()} == {PLUG_A, PLUG_B}


def test_a_reply_that_is_not_ours_does_nothing(house, logs):
    house.hold()
    house.plugin.menu_reapply_reporting({"targetDevice": str(house.a.id)})
    for payload in ({"status": "ok", "data": {}, "transaction": "someone-elses"},
                    {"status": "ok", "data": {}}, "ok", None, []):
        house.plugin._process_message(
            f"{HOUSE}/bridge/response/device/configure_reporting", payload)
        house.plugin._process_message(
            f"{HOUSE}/bridge/response/device/reporting/configure", payload)
    assert len(house.out) == 1
    assert house.plugin._reporting_busy(house.a.id)


# ── Putting it back by itself: off unless ticked ─────────────────────────────

def _auto(house, on=True):
    house.plugin.pluginPrefs["putHeldReportingBack"] = on


def test_the_setting_is_off_by_default_and_then_nothing_is_ever_sent(house, logs):
    assert "putHeldReportingBack" not in house.plugin.pluginPrefs
    field = [f for f in ET.parse(BUNDLE / "PluginConfig.xml").getroot().iter("Field")
             if f.get("id") == "putHeldReportingBack"]
    assert len(field) == 1 and field[0].get("defaultValue") == "false"
    house.hold()
    logs.event.clear()
    for _ in range(3):
        house.lists()                      # differs every time
        house.steady()
    assert house.out == []
    assert logs.event_messages == []


@pytest.mark.parametrize("stored", [False, "false", "False", "0", "", None, "no"])
def test_the_setting_saved_as_off_in_any_form_sends_nothing(house, stored):
    house.plugin.pluginPrefs["putHeldReportingBack"] = stored
    house.hold()
    house.lists()
    house.steady()
    assert house.out == []


def test_ticked_a_changed_list_sends_the_held_figures_once(house, logs):
    _auto(house)
    house.hold()
    house.lists(a=WANTED)
    house.steady()
    assert house.out == []                 # matches: nothing to do
    logs.event.clear()
    house.lists()                          # the device was set up again
    house.steady(rep.STEADY_SECONDS - 1)
    assert house.out == [], "not until its list has stood still for a minute"
    house.steady()
    assert len(house.out) == 1 and house.out[0][0] == OLD
    assert logs.event_messages == [], "said in the plugin's own log until it is done"
    assert logs.activity_has("Kettle Plug: zigbee2mqtt shows different reporting from "
                             "the figures held, so they are being sent")
    house.answer(then=({VOLTS: (20, 600, 5), WATTS: (5, 3600, 5), ENERGY: (5, 3600, 1)},
                       None, None))
    house.answer(then=({VOLTS: (20, 600, 5), WATTS: (15, 600, 8), ENERGY: (5, 3600, 1)},
                       None, None))
    house.answer(then=(WANTED, None, None))
    assert len(house.out) == 3
    assert logs.event_messages == [
        "Kettle Plug: its reporting in zigbee2mqtt differed from the figures held, so "
        "they were sent again, and zigbee2mqtt set 3 reporting entries (rmsVoltage, "
        "activePower and currentSummDelivered)."]
    house.lists(a=WANTED)
    house.steady()
    assert len(house.out) == 3


def test_ticked_a_device_with_nothing_held_is_never_sent_anything(house):
    _auto(house)
    for _ in range(3):
        house.lists()
        house.steady()
    assert house.out == []


def test_ticked_a_replayed_list_sends_nothing(house):
    _auto(house)
    house.hold()
    house.lists(retained=True)
    house.steady()
    assert house.out == []
    house.lists()
    house.steady()
    assert len(house.out) == 1


def test_ticked_it_is_sent_at_most_once_in_six_hours(house, monkeypatch):
    _auto(house)
    house.hold()
    clock = [1_800_000_000.0]
    monkeypatch.setattr(time, "time", lambda: clock[0])
    house.lists()
    house.steady()
    assert len(house.out) == 1
    house.answer(status="error", error="Timeout")          # asleep: 2 dropped
    assert len(house.out) == 1
    for step in (60, 3600, 4 * 3600):
        clock[0] += step
        house.lists()
        house.steady()
    assert len(house.out) == 1, "five hours and a bit on: still within six hours"
    clock[0] += 3600
    house.lists()
    house.steady()
    assert len(house.out) == 2


@pytest.mark.parametrize("how", ["marked offline", "error state", "bridge offline",
                                 "bridge not answering", "broker link down", "disabled"])
def test_ticked_nothing_is_sent_while_the_device_is_out_of_reach(house, how):
    _auto(house)
    house.hold()
    plugin = house.plugin
    if how == "marked offline":
        plugin._offline_marked[house.a.id] = (HOUSE, "Kettle Plug", 0)
    elif how == "error state":
        house.a.errorState = "offline"
    elif how == "bridge offline":
        plugin._bridge_state_cache[HOUSE] = "offline"
    elif how == "bridge not answering":
        from z2m_link_health import NOT_ANSWERING
        plugin._bridge_state_cache[HOUSE] = NOT_ANSWERING
    elif how == "broker link down":
        plugin.mqtt_connected = False
    else:
        house.a.enabled = False
    entries = [_entry(PLUG_A, "Kettle Plug"), _entry(PLUG_B, "Lamp Plug"),
               _entry(OTHER, "Fan Plug", model="PLUG-9")]
    plugin._process_bridge_devices(entries, prefix=HOUSE)
    house.steady()
    assert house.out == []
    # Back in reach, the next list sends it: being out of reach used up nothing.
    plugin._offline_marked.pop(house.a.id, None)
    house.a.errorState = ""
    house.a.enabled = True
    plugin._bridge_state_cache[HOUSE] = "online"
    plugin.mqtt_connected = True
    plugin._process_bridge_devices(entries, prefix=HOUSE)
    house.steady()
    assert len(house.out) == 1


def test_ticked_figures_zigbee2mqtt_takes_but_does_not_show_are_never_sent_in_a_loop(
        house, logs, monkeypatch):
    _auto(house)
    house.hold(figures="1 seMetering currentSummDelivered 120 1800 25")
    clock = [1_800_000_000.0]
    monkeypatch.setattr(time, "time", lambda: clock[0])
    stuck = {ENERGY: (120, 1800, 1)}        # takes it, shows another change
    house.lists(a=stuck)
    house.steady()
    assert len(house.out) == 1
    house.answer(then=(stuck, None, None))
    warned = logs.at("WARNING")
    assert len(warned) == 1
    assert warned[0].startswith("Kettle Plug: zigbee2mqtt took the figures, but its "
                                "device list still shows different reporting: ")
    assert "will not send them again by itself" in warned[0]
    for _ in range(4):
        clock[0] += 7 * 3600
        house.lists(a=stuck)
        house.steady()
    assert len(house.out) == 1, "the same difference is never sent again by itself"
    assert len(logs.at("WARNING")) == 1
    clock[0] += 7 * 3600
    house.lists(a={ENERGY: (5, 3600, 1)})   # something new changed it
    house.steady()
    assert len(house.out) == 2
    # A user can still send it whenever they like.
    house.answer(then=(stuck, None, None))
    house.plugin.menu_reapply_reporting({"targetDevice": str(house.a.id)})
    assert len(house.out) == 3


def test_ticked_a_failure_is_a_warning_once_then_the_plugins_own_log(house, logs,
                                                                     monkeypatch):
    _auto(house)
    house.hold(figures="1 seMetering currentSummDelivered 120 1800 25")
    clock = [1_800_000_000.0]
    monkeypatch.setattr(time, "time", lambda: clock[0])
    house.lists()
    house.steady()
    house.answer(status="error", error="Timeout")
    assert len(logs.at("WARNING")) == 1 and "could not set its reporting" in logs.at("WARNING")[0]
    clock[0] += 7 * 3600
    house.lists()
    house.steady()
    house.answer(status="error", error="Timeout")
    assert len(house.out) == 2
    assert len(logs.at("WARNING")) == 1
    assert logs.activity_has("Kettle Plug: zigbee2mqtt could not set its reporting")


def test_ticked_a_list_that_comes_while_a_send_is_in_hand_starts_nothing_more(house):
    _auto(house)
    house.hold(copyTo=[str(house.b.id)])
    house.plugin.menu_reapply_reporting({"targetDevice": "all"})
    for _ in range(4):
        house.lists()                      # each request republishes the list
        house.steady()
    assert len(house.out) == 1


def test_new_figures_forget_what_was_sent_for_the_old_ones(house, monkeypatch):
    _auto(house)
    house.hold(figures="1 seMetering currentSummDelivered 120 1800 25")
    house.lists()
    house.steady()
    house.answer(status="error", error="Timeout")
    house.lists()
    house.steady()
    assert len(house.out) == 1             # within six hours
    house.hold(figures="1 seMetering currentSummDelivered 90 1800 25")
    house.lists()
    house.steady()
    assert len(house.out) == 2 and house.out[1][1]["minimum_report_interval"] == 90


# ── Waiting for zigbee2mqtt to finish its own set-up (audit F4, N2) ──────────

def test_ticked_it_waits_for_zigbee2mqtts_own_set_up_after_a_pairing(house, logs,
                                                                      monkeypatch):
    """The order the F4 audit worked out from zigbee2mqtt's configure
    extension, not recorded from a live bridge: the list published when the
    interview ends shows no reporting yet, zigbee2mqtt then sets its own and
    publishes the list again. Figures sent at the first list would be put
    back to zigbee2mqtt's at once, and then wait six hours."""
    _auto(house)
    house.hold()
    clock = [1_800_000_000.0]
    monkeypatch.setattr(time, "time", lambda: clock[0])
    house.lists(a={})                       # the interview has just ended
    house.steady(30)
    assert house.out == []
    clock[0] += 20
    house.lists()                           # zigbee2mqtt has set its own
    house.steady(rep.STEADY_SECONDS - 1)
    assert house.out == [], "the minute starts again when the list changes"
    house.steady()
    assert len(house.out) == 1
    house.answer(then=({VOLTS: (20, 600, 5), WATTS: (5, 3600, 5), ENERGY: (5, 3600, 1)},
                       None, None))
    house.answer(then=({VOLTS: (20, 600, 5), WATTS: (15, 600, 8), ENERGY: (5, 3600, 1)},
                       None, None))
    house.answer(then=(WANTED, None, None))
    assert [row[0] for row in house.sent()] == [
        "rmsVoltage", "activePower", "currentSummDelivered"]
    assert logs.at("WARNING") == []
    for _ in range(3):
        clock[0] += 600
        house.lists(a=WANTED)
        house.steady()
    assert len(house.out) == 3


def test_ticked_a_list_that_never_stands_still_sends_nothing(house, monkeypatch):
    _auto(house)
    house.hold()
    clock = [1_800_000_000.0]
    monkeypatch.setattr(time, "time", lambda: clock[0])
    for step in range(120):                 # an hour, a changed list every 30 s
        clock[0] += 30
        house.lists(a={VOLTS: (5, 3600 + step, 5), WATTS: (5, 3600, 5),
                       ENERGY: (5, 3600, 1)})
        house.plugin._check_reporting_steady(now=clock[0] + 29)
    assert house.out == []
    house.steady()                          # then it stands still
    assert len(house.out) == 1


def test_ticked_waiting_adds_no_send_however_often_zigbee2mqtt_puts_its_own_back(
        house, logs, monkeypatch):
    """A zigbee2mqtt that puts its own reporting back after every send, and
    publishes its list every ten minutes, for a week."""
    _auto(house)
    house.hold()
    clock = [1_800_000_000.0]
    monkeypatch.setattr(time, "time", lambda: clock[0])
    for _ in range(7 * 24 * 6):
        clock[0] += 600
        house.lists()
        house.steady()
        while house.plugin._bridge_requests:
            house.answer(then=(DEFAULT, None, None))
    assert len(house.out) == 3, "one send of the three entries, then never again"
    assert len(logs.at("WARNING")) == 1
    assert "will not send them again by itself" in logs.at("WARNING")[0]


def test_ticked_the_run_loop_sends_once_the_list_has_stood_still(house, monkeypatch):
    _auto(house)
    house.hold()
    clock = [1_800_000_000.0]
    monkeypatch.setattr(time, "time", lambda: clock[0])
    monkeypatch.setattr(house.plugin, "_mqtt_liveness_check", lambda *a, **k: None)
    house.lists()
    house.plugin._drain_queue()
    assert house.out == []
    clock[0] += rep.STEADY_SECONDS
    house.plugin._drain_queue()
    assert len(house.out) == 1


def test_ticked_the_setting_turned_off_while_waiting_sends_nothing(house):
    _auto(house)
    house.hold()
    house.lists()
    _auto(house, on=False)
    house.steady()
    assert house.out == []
    assert house.plugin._reporting_steady == {}


# ── What an automatic send carries, and to whom ──────────────────────────────

def test_ticked_an_automatic_send_carries_only_the_entries_that_differ(house):
    _auto(house)
    house.hold()
    house.lists(a={VOLTS: (20, 600, 5), WATTS: (5, 3600, 5), ENERGY: (5, 3600, 1)})
    house.steady()
    house.answer(then=({VOLTS: (20, 600, 5), WATTS: (15, 600, 8), ENERGY: (5, 3600, 1)},
                       None, None))
    house.answer(then=(WANTED, None, None))
    assert [row[0] for row in house.sent()] == ["activePower", "currentSummDelivered"]


def test_ticked_one_request_is_in_flight_at_a_time(house):
    """The automatic send and one a user asks for share one line of
    requests: neither goes out while another waits for its answer."""
    _auto(house)
    house.hold()
    house.lists()
    house.steady()
    assert len(house.out) == 1
    assert house.hold(dev=house.b, applyNow=True) is True     # Send now, meanwhile
    for count in range(1, 7):
        assert len(house.out) == count, "the next waits for the answer to the last"
        assert len(house.plugin._bridge_requests) == 1
        house.answer()
    assert len(house.out) == 6
    assert [row[4] for row in house.sent()] == [PLUG_A] * 3 + [PLUG_B] * 3


def test_ticked_a_list_from_one_bridge_never_sends_to_another_bridges_device(
        house, make_device):
    plugin = house.plugin
    garage, shed_ieee = "garage", "0x00124b00deadbe44"
    shed = make_device(8404, "Shed Plug", "z2mRelay",
                       pluginProps={"friendly_name": "Shed Plug", "ieee_address": shed_ieee,
                                    "mqtt_prefix": garage, "vendor": "Made Up",
                                    "model": "PLUG-1"})
    plugin.ieee_map[shed_ieee] = shed.id
    plugin.friendly_name_map[(garage, "Shed Plug")] = shed.id
    plugin._bridge_state_cache[garage] = "online"
    plugin._bridge_info_cache[garage] = {"version": "2.13.0"}
    garage_list = [_entry(shed_ieee, "Shed Plug")]
    plugin._process_bridge_devices(garage_list, prefix=garage)   # setting still off
    house.hold(dev=shed)
    _auto(house)
    house.lists()                           # the house bridge's list
    house.steady()
    assert house.out == [], "the shed plug is the garage bridge's to judge"
    plugin._process_bridge_devices(garage_list, prefix=garage)
    house.steady()
    assert len(house.out) == 1
    assert house.out[0][0] == f"{garage}/bridge/request/device/configure_reporting"
    assert house.out[0][1]["id"] == shed_ieee


def test_at_most_forty_entries_are_held_for_one_device(house):
    typed = ", ".join(f"1 seMetering {attribute} 60 900 1"
                      for attribute in (f"attr{n}" for n in range(rep.MAX_HELD_ENTRIES + 1)))
    entries, problems = rep.parse_figures(typed)
    assert problems == [f"At most {rep.MAX_HELD_ENTRIES} entries can be held for one device."]
    entries, problems = rep.parse_figures(", ".join(typed.split(", ")[:rep.MAX_HELD_ENTRIES]))
    assert problems == [] and len(entries) == rep.MAX_HELD_ENTRIES
    import indigo
    rows = [{"endpoint": 1, "cluster": "seMetering", "attribute": f"attr{n}",
             "min": 60, "max": 900, "change": 1} for n in range(rep.MAX_HELD_ENTRIES + 5)]
    dev = indigo.devices[house.a.id]
    props = dict(dev.pluginProps)
    props["z2mrep_held"] = json.dumps(rows)
    dev.replacePluginPropsOnServer(props)
    held = house.plugin._held_reporting(indigo.devices[house.a.id])
    assert [e["attribute"] for e in held] == [f"attr{n}" for n in range(rep.MAX_HELD_ENTRIES)]


def test_ticked_a_matching_list_clears_the_difference_a_full_send_left(house, logs,
                                                                       monkeypatch):
    _auto(house)
    house.hold(figures="1 seMetering currentSummDelivered 120 1800 25")
    clock = [1_800_000_000.0]
    monkeypatch.setattr(time, "time", lambda: clock[0])
    stuck = {ENERGY: (120, 1800, 1)}
    house.lists(a=stuck)
    house.steady()
    house.answer(then=(stuck, None, None))  # taken, and still shows another change
    assert len(house.out) == 1
    clock[0] += 7 * 3600
    house.lists(a={ENERGY: (120, 1800, 25)})   # then it matched after all
    house.steady()
    clock[0] += 600
    house.lists(a=stuck)                    # and the same difference came back
    house.steady()
    assert len(house.out) == 2, "a difference that went away is news when it returns"


def test_ticked_no_answer_is_a_warning_once_then_the_plugins_own_log(house, logs,
                                                                     monkeypatch):
    _auto(house)
    house.hold(figures="1 seMetering currentSummDelivered 120 1800 25")
    clock = [1_800_000_000.0]
    monkeypatch.setattr(time, "time", lambda: clock[0])
    for _ in range(7 * 4):                  # every six hours and a bit, for a week
        house.lists()
        house.steady()
        for request in house.plugin._bridge_requests.values():
            request["sent"] -= 61
        house.plugin._check_bridge_requests()
        clock[0] += 6 * 3600 + 120
    assert len(house.out) == 28
    said = (f"zigbee2mqtt on '{HOUSE}' did not answer the request to set reporting on "
            f"Kettle Plug. Check it is running, then try again.")
    assert logs.at("WARNING") == [said]
    assert logs.activity_has(said)
    # A send a user asks for still says so every time.
    house.plugin.menu_reapply_reporting({"targetDevice": str(house.a.id)})
    for request in house.plugin._bridge_requests.values():
        request["sent"] -= 61
    house.plugin._check_bridge_requests()
    assert logs.at("WARNING") == [said, said]


# ── Only reporting requests, ever ────────────────────────────────────────────

def test_nothing_but_reporting_requests_is_published(house, make_action):
    _auto(house)
    plugin = house.plugin
    house.hold(copyTo=[str(house.b.id)], applyNow=True)
    house.answer()
    house.answer(status="error", error="Timeout")
    house.lists()
    house.steady()
    plugin.check_reporting()
    plugin.menu_reapply_reporting({"targetDevice": "all"})
    plugin.action_reapply_reporting(make_action(props={"targetDevice": "all"}))
    plugin.action_hold_reporting(make_action(props={"source": "now"}), house.c)
    house.hold(source="stop")
    house.lists()
    for request in plugin._bridge_requests.values():
        request["sent"] -= 61
    plugin._check_bridge_requests()
    assert house.out, "the scenario sent something"
    keys = {"id", "endpoint", "cluster", "attribute", "minimum_report_interval",
            "maximum_report_interval", "reportable_change", "transaction"}
    for topic, body in house.out:
        assert topic == OLD
        assert set(body) == keys
        assert body["id"] in (PLUG_A, PLUG_B)
        assert body["cluster"] in ("haElectricalMeasurement", "seMetering")
    import indigo
    for dev in (house.a, house.b, house.c):
        assert indigo.devices[dev.id].pluginProps["z2mset_metering_only_mode"] == "ON"
        assert indigo.devices[dev.id].state_writes == [] or all(
            key != "onOffState" for key, _v, _u in indigo.devices[dev.id].state_writes)


# ── Where else it shows ──────────────────────────────────────────────────────

def test_set_up_again_on_a_device_that_holds_reporting_points_at_reapply(house, make_action,
                                                                         logs):
    house.hold()
    house.plugin.action_reconfigure_device(make_action(), house.a)
    topic, body = house.out[-1]
    assert topic == f"{HOUSE}/bridge/request/device/configure"
    house.plugin._process_message(
        f"{HOUSE}/bridge/response/device/configure",
        {"status": "ok", "data": {"id": PLUG_A}, "transaction": body["transaction"]})
    said = logs.event_messages[-1]
    assert "This device holds reporting settings: run Re-apply Reporting" in said
    assert said.isascii()
    assert len(house.out) == 1, "setting it up again sends no reporting by itself"


def test_device_details_shows_held_reporting_only_where_some_is_held(house):
    plugin = house.plugin
    without = plugin._device_report_lines(house.b, plugin._bridge_entry_for(house.b), HOUSE)
    assert not any("Held reporting" in line for line in without)
    house.hold()
    lines = plugin._device_report_lines(house.a, plugin._bridge_entry_for(house.a), HOUSE)
    held = [line for line in lines if "Held reporting" in line]
    assert len(held) == 1
    assert held[0].startswith(f"  Held reporting: {FIGURES}, and zigbee2mqtt differs: ")
    house.lists(a=WANTED)
    lines = plugin._device_report_lines(house.a, plugin._bridge_entry_for(house.a), HOUSE)
    assert f"  Held reporting: {FIGURES}, and zigbee2mqtt has the same." in lines


# ── Faults, and what changes between the list and the minute (P8 audit T1) ───

def test_ticked_one_devices_send_failing_does_not_stop_the_others(house, logs,
                                                                   monkeypatch):
    _auto(house)
    house.hold(house.a)
    house.hold(house.b)
    house.lists()
    assert set(house.plugin._reporting_steady) == {house.a.id, house.b.id}
    real = house.plugin._queue_reporting

    def queue(dev, *args, **kwargs):
        if dev.id == house.a.id:
            raise RuntimeError("made-up failure")
        return real(dev, *args, **kwargs)

    monkeypatch.setattr(house.plugin, "_queue_reporting", queue)
    house.steady()
    assert any("made-up failure" in m for m in logs.at("ERROR"))
    assert house.out and {p["id"] for _t, p in house.out} == {PLUG_B}
    assert house.plugin._reporting_steady == {}, "a failed wait is not tried every pass"


def test_ticked_the_run_loop_check_failing_logs_one_error_and_later_checks_run(
        house, logs, monkeypatch):
    plugin = house.plugin
    ran = []

    def broken(*args, **kwargs):
        raise RuntimeError("made-up check failure")

    monkeypatch.setattr(plugin, "_check_reporting_steady", broken)
    monkeypatch.setattr(plugin, "_mqtt_liveness_check", lambda *a, **k: None)
    monkeypatch.setattr(plugin, "_check_link_health", lambda *a, **k: ran.append("link"))
    plugin._drain_queue()
    assert logs.at("ERROR") == ["held reporting check error: made-up check failure"]
    assert ran == ["link"], "the checks after it still ran"


@pytest.mark.parametrize("how", ["disabled", "no longer held", "back in interview"])
def test_ticked_a_device_that_changed_between_the_list_and_the_minute_gets_nothing(
        house, logs, how):
    _auto(house)
    house.hold()
    house.lists()
    assert house.a.id in house.plugin._reporting_steady
    if how == "disabled":
        house.a.enabled = False
    elif how == "no longer held":
        house.plugin._rewrite_props(house.a, lambda props: props.pop("z2mrep_held"))
    else:
        entry = house.plugin.bridge_devices[PLUG_A]
        entry["interview_completed"] = False
        entry["interview_state"] = "INTERVIEWING"
    house.steady()
    assert house.out == []
    assert house.plugin._reporting_auto_at == {}
    assert logs.at("ERROR") == [], "left out quietly, not by a failure"


def test_the_setting_off_notes_no_wait_for_a_differing_list(house):
    _auto(house, on=False)
    house.hold()
    house.lists()
    assert house.plugin._reporting_steady == {}
    assert house.plugin._reporting_auto_sig == {}


def test_ticked_new_figures_drop_a_wait_that_was_for_the_old_ones(house):
    _auto(house)
    house.hold()
    house.lists()
    assert house.a.id in house.plugin._reporting_steady
    house.hold(figures="1 seMetering currentSummDelivered 90 1800 25")
    assert house.a.id not in house.plugin._reporting_steady
    house.steady()
    assert house.out == []
