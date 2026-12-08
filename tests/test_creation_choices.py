#! /usr/bin/env python
# -*- coding: utf-8 -*-
# Filename:    test_creation_choices.py
# Description: The user chooses what the plugin makes by itself: whether new
#              devices are created as they join, which folder they go in, and
#              a Never Create list of names or IEEE addresses (with * as a
#              wildcard) that auto-create and Discover & Create both honour.
#              The defaults behave exactly as before, and no existing device
#              is ever touched by any of these.
# Author:      CliveS & Claude Opus 5.5
# Date:        07-12-2026
# Version:     1.0
"""Feature batch F1, gap 10."""

import pytest

import indigo  # stub

PREFIX = "zigbee2mqtt"
RELAY = [{"type": "switch",
          "features": [{"name": "state", "property": "state", "type": "binary",
                        "access": 7}]}]


def _entry(ieee, fname, prefix=PREFIX):
    return {"ieee_address": ieee, "friendly_name": fname, "type": "Router",
            "interview_completed": True, "interview_state": "SUCCESSFUL",
            "_mqtt_prefix": prefix,
            "definition": {"exposes": RELAY, "model": "PLUG-1", "vendor": "Acme"}}


@pytest.fixture
def house(plugin, monkeypatch):
    from indigo_stub import DeviceShim
    monkeypatch.setattr(indigo, "device", DeviceShim(indigo.devices), raising=False)
    monkeypatch.setattr(indigo.devices, "folders", type(indigo.devices.folders)())
    return plugin


# As saved by the Configure window (strings, real tick boxes).
SAVED = {"mqtt_broker": "192.168.1.10", "mqtt_port": "1883", "mqtt_username": "",
         "mqtt_password": "", "mqtt_topic_prefix": "zigbee2mqtt",
         "mqtt_garage_topic_prefix": "", "backupFolder": "", "backupKeep": "10",
         "mqtt_silence_limit": "300", "markDevicesWhenBridgeDown": True,
         "logActivityToEventLog": False, "showDebugInfo": False}


def _named(name):
    return [d for d in indigo.devices if d.name == name]


def _join_later(plugin, *entries):
    """A baseline list, then a later list with the new devices on it."""
    plugin._process_bridge_devices([], prefix=PREFIX)
    plugin._process_bridge_devices([dict(e) for e in entries], prefix=PREFIX)


# ── the defaults change nothing ──────────────────────────────────────────────

def test_by_default_a_device_that_joins_is_created_in_the_usual_folder(house):
    _join_later(house, _entry("0x00124b00deadbe51", "Porch Plug"))
    made = _named("Porch Plug")
    assert len(made) == 1
    folder = next(f for f in indigo.devices.folders if f.id == made[0].folderId)
    assert folder.name == "Zigbee2MQTT"


@pytest.mark.parametrize("pref, value", [("autoCreateDevices", True),
                                         ("newDeviceFolderName", ""),
                                         ("neverCreateDevices", "")])
def test_each_setting_s_default_matches_the_dialog(pref, value):
    import xml.etree.ElementTree as ET
    from conftest import SERVER_DIR
    root = ET.parse(SERVER_DIR / "PluginConfig.xml").getroot()
    field = next(f for f in root.iter("Field") if f.get("id") == pref)
    shown = field.get("defaultValue")
    assert (shown == "true") if value is True else (shown == value)


# ── create new devices by themselves ─────────────────────────────────────────

@pytest.mark.parametrize("off", [False, "false"])
def test_with_auto_create_off_a_joining_device_is_not_made(house, off):
    house.pluginPrefs["autoCreateDevices"] = off
    _join_later(house, _entry("0x00124b00deadbe52", "Porch Plug"))
    assert _named("Porch Plug") == []


def test_with_auto_create_off_discover_still_creates_it(house, logs):
    house.pluginPrefs["autoCreateDevices"] = False
    _join_later(house, _entry("0x00124b00deadbe53", "Porch Plug"))
    house.discover_create_devices()
    assert len(_named("Porch Plug")) == 1


@pytest.mark.parametrize("auto, made", [(True, 1), (False, 0)])
def test_auto_create_governs_a_new_group_too(house, auto, made):
    house.pluginPrefs["autoCreateDevices"] = auto
    house.bridge_devices = {"0x00124b00deadbe54": _entry("0x00124b00deadbe54", "Plug A")}
    group = {"id": 7, "friendly_name": "Lounge",
             "members": [{"ieee_address": "0x00124b00deadbe54", "endpoint": 1}]}
    house._process_bridge_groups([], PREFIX)
    house._process_bridge_groups([group], PREFIX)
    assert len(_named("Lounge")) == made


# ── the folder for new devices ───────────────────────────────────────────────

def test_a_chosen_folder_is_used_and_made_when_missing(house):
    house.pluginPrefs["newDeviceFolderName"] = "Zigbee Things"
    _join_later(house, _entry("0x00124b00deadbe55", "Porch Plug"))
    made = _named("Porch Plug")[0]
    assert [f.name for f in indigo.devices.folders] == ["Zigbee Things"]
    assert made.folderId == indigo.devices.folders[0].id


def test_changing_the_folder_name_moves_new_devices_not_old_ones(house):
    _join_later(house, _entry("0x00124b00deadbe56", "First Plug"))
    first = _named("First Plug")[0]
    house.pluginPrefs["newDeviceFolderName"] = "Garden"
    house._process_bridge_devices([_entry("0x00124b00deadbe56", "First Plug"),
                                   _entry("0x00124b00deadbe57", "Second Plug")],
                                  prefix=PREFIX)
    second = _named("Second Plug")[0]
    names = {f.id: f.name for f in indigo.devices.folders}
    assert names[first.folderId] == "Zigbee2MQTT"
    assert names[second.folderId] == "Garden"


def test_the_chosen_folder_is_still_used_after_it_is_renamed(house):
    house.pluginPrefs["newDeviceFolderName"] = "Garden"
    first = house._ensure_device_folder(house._new_device_folder_name())
    indigo.devices.folders[0].name = "Outside"
    assert house._ensure_device_folder(house._new_device_folder_name()) == first


def test_an_install_from_before_keeps_its_remembered_folder(house):
    """2.20 remembered the folder's id alone, always for the usual name."""
    from z2m_constants import PREF_DEVICE_FOLDER
    there = indigo.devices.folders.create("Zigbee2MQTT")
    there.name = "Lights"                       # renamed by the user
    house.pluginPrefs[PREF_DEVICE_FOLDER] = there.id
    _join_later(house, _entry("0x00124b00deadbe5a", "Porch Plug"))
    assert _named("Porch Plug")[0].folderId == there.id
    assert [f.name for f in indigo.devices.folders] == ["Lights"]


@pytest.mark.parametrize("raw", ["", "   ", None])
def test_a_blank_folder_name_means_the_usual_folder(house, raw):
    if raw is not None:
        house.pluginPrefs["newDeviceFolderName"] = raw
    assert house._new_device_folder_name() == "Zigbee2MQTT"


# ── never create ─────────────────────────────────────────────────────────────

@pytest.mark.parametrize("never", ["Porch Plug", "porch plug", "Porch*",
                                   "*plug", "0x00124B00DEADBE58",
                                   "Kitchen Remote, Porch Plug",
                                   "Kitchen Remote\nPorch Plug", "0x00124b00*"])
def test_a_device_on_the_never_create_list_is_not_made(house, never):
    house.pluginPrefs["neverCreateDevices"] = never
    _join_later(house, _entry("0x00124b00deadbe58", "Porch Plug"))
    assert _named("Porch Plug") == []


@pytest.mark.parametrize("never", ["Porch", "Plug", "Porch Plug 2", "*Lamp", "0x00124b00"])
def test_an_entry_must_match_the_whole_name(house, never):
    house.pluginPrefs["neverCreateDevices"] = never
    _join_later(house, _entry("0x00124b00deadbe59", "Porch Plug"))
    assert len(_named("Porch Plug")) == 1


def test_discover_honours_the_list_and_counts_what_it_skipped(house, logs):
    house.pluginPrefs["neverCreateDevices"] = "Porch*"
    house.bridge_devices = {
        "0x00124b00deadbe60": _entry("0x00124b00deadbe60", "Porch Plug"),
        "0x00124b00deadbe61": _entry("0x00124b00deadbe61", "Hall Plug")}
    house.discover_create_devices()
    assert _named("Porch Plug") == [] and len(_named("Hall Plug")) == 1
    summary = [m for m in logs.event_messages if m.startswith("Discover & Create complete")]
    assert summary and "1 on the Never Create list skipped" in summary[0]


def test_a_skip_is_logged_once_per_device_to_the_plugin_s_own_log(house, logs):
    house.pluginPrefs["neverCreateDevices"] = "Porch Plug"
    house.bridge_devices = {"0x00124b00deadbe62": _entry("0x00124b00deadbe62", "Porch Plug")}
    house.discover_create_devices()
    house.discover_create_devices()
    said = [m for m in logs.activity if "Never Create" in m and "Porch Plug" in m]
    assert len(said) == 1
    assert not any("Never Create list in" in m for m in logs.event_messages)


def test_the_list_never_touches_a_device_that_already_exists(house, make_device):
    dev = make_device(8502, "Porch Plug", "z2mRelay",
                      pluginProps={"friendly_name": "Porch Plug", "mqtt_prefix": PREFIX,
                                   "ieee_address": "0x00124b00deadbe63"})
    house.pluginPrefs["neverCreateDevices"] = "Porch Plug"
    house.pluginPrefs["newDeviceFolderName"] = "Garden"
    before = (dev.deviceTypeId, dev.folderId, dict(dev.pluginProps))
    house.bridge_devices = {"0x00124b00deadbe63": _entry("0x00124b00deadbe63", "Porch Plug")}
    house.discover_create_devices()
    assert indigo.devices[8502] is dev
    assert (dev.deviceTypeId, dev.folderId, dict(dev.pluginProps)) == before


@pytest.mark.parametrize("never, made", [("", 1), ("Lounge", 0), ("lou*", 0)])
def test_a_group_on_the_list_is_not_made_by_discover(house, never, made):
    house.pluginPrefs["neverCreateDevices"] = never
    house.bridge_devices = {"0x00124b00deadbe64": _entry("0x00124b00deadbe64", "Plug B")}
    house.bridge_groups = {PREFIX: {8: {"id": 8, "friendly_name": "Lounge",
                                        "members": [{"ieee_address": "0x00124b00deadbe64",
                                                     "endpoint": 1}]}}}
    house.discover_create_devices()
    assert len(_named("Lounge")) == made


# ── saving these settings keeps the MQTT connection ──────────────────────────

@pytest.mark.parametrize("changes", [{"autoCreateDevices": False},
                                     {"newDeviceFolderName": "Garden"},
                                     {"neverCreateDevices": "Porch*"},
                                     {"lowBatteryPercent": "30"}])
def test_saving_only_these_settings_keeps_the_connection(plugin, monkeypatch, changes):
    rebuilds = []
    monkeypatch.setattr(plugin, "_rebuild_mqtt", lambda *a, **k: rebuilds.append(1))
    plugin.pluginPrefs = indigo.Dict(SAVED)
    values = dict(SAVED, **changes)
    assert plugin.validatePrefsConfigUi(values)[0]
    plugin.pluginPrefs.update(values)
    plugin.closedPrefsConfigUi(values, False)
    assert rebuilds == []


@pytest.mark.parametrize("raw, ok", [("20", True), ("0", True), ("100", True),
                                     ("", True), ("abc", False), ("101", False),
                                     ("-1", False), ("12.5", False)])
def test_the_low_battery_setting_is_checked_in_the_dialog(plugin, raw, ok):
    valid, _values, errors = plugin.validatePrefsConfigUi(dict(SAVED, lowBatteryPercent=raw))
    assert valid is ok
    assert ("lowBatteryPercent" in errors) is (not ok)


# ── F1 audit: the wildcard match, a group that joins, Save, the folder ───────

@pytest.mark.parametrize("pattern, name, expected", [
    ("Porch Plug", "porch plug", True), ("Porch Plug", "Porch Plug 2", False),
    ("porch*", "Porch Plug", True), ("*plug", "Porch Plug", True),
    ("*or*lu*", "Porch Plug", True), ("p*p*g", "Porch Plug", True),
    ("p**g", "Porch Plug", True), ("***", "anything", True), ("*", "", True),
    ("porch*plug*", "Porch Plug", True), ("*porch", "Porch Plug", False),
    ("plug*", "Porch Plug", False), ("po*po", "po", False), ("ab*ba", "aba", False),
    ("ab*ba", "abba", True), ("a*b*a", "aba", True), ("a*a*a", "aa", False),
    ("x?z", "x?z", True), ("x?z", "xyz", False), ("[ab]", "[ab]", True),
    ("[ab]", "a", False), ("a.c", "abc", False), ("", "", True), ("", "x", False),
    ("Lamp/*", "Lamp/Left", True), ("0x00124b00*", "0x00124B00DEADBE58", True),
    # Each piece must come after the one before it, and none may be used twice.
    ("*b*a*", "ab", False), ("*ab*ab*", "xabx", False), ("*ab*ab*", "abab", True),
    ("a*a", "a", False), ("a*b*c", "abbc", True), ("a*bc*c", "abc", False),
])
def test_the_wildcard_matches_whole_names_in_order(pattern, name, expected):
    import z2m_creation
    assert z2m_creation.wildcard_match(pattern, name) is expected


def test_a_pattern_of_many_stars_is_answered_at_once():
    """It took 5.6 s as a regular expression, on the message thread. The
    check runs in a process of its own with a time limit, so a matcher that
    is slow again fails here and does not hang the whole suite."""
    import os
    import subprocess
    import sys
    from conftest import SERVER_DIR
    code = (
        "import sys, time\n"
        "sys.path.insert(0, sys.argv[1])\n"
        "import z2m_creation\n"
        "started = time.perf_counter()\n"
        "for _ in range(200):\n"
        "    assert z2m_creation.wildcard_match('*a' * 20 + '*b', 'a' * 400) is False\n"
        "    assert z2m_creation.wildcard_match('*a' * 20 + '*', 'a' * 400) is True\n"
        "assert time.perf_counter() - started < 1.0, 'too slow'\n"
        "print('answered')\n")
    try:
        done = subprocess.run([sys.executable, "-B", "-c", code, str(SERVER_DIR)],
                              capture_output=True, text=True, timeout=20,
                              env=dict(os.environ, PYTHONDONTWRITEBYTECODE="1"))
    except subprocess.TimeoutExpired:
        pytest.fail("a pattern of many stars was not answered within 20 seconds")
    assert done.returncode == 0 and done.stdout.strip() == "answered", done.stderr[-400:]


@pytest.mark.parametrize("never, made", [("", 1), ("Lounge", 0), ("lou*", 0),
                                         ("Lounge Lamp", 1)])
def test_a_group_that_appears_by_itself_honours_the_list(house, never, made):
    house.pluginPrefs["neverCreateDevices"] = never
    house.bridge_devices = {"0x00124b00deadbe65": _entry("0x00124b00deadbe65", "Plug C")}
    group = {"id": 9, "friendly_name": "Lounge",
             "members": [{"ieee_address": "0x00124b00deadbe65", "endpoint": 1}]}
    house._process_bridge_groups([], PREFIX)
    house._process_bridge_groups([group], PREFIX)
    assert len(_named("Lounge")) == made


def test_saving_the_settings_makes_the_low_battery_pass_due(plugin, monkeypatch):
    monkeypatch.setattr(plugin, "_rebuild_mqtt", lambda *a, **k: None)
    plugin.pluginPrefs = indigo.Dict(SAVED)
    plugin._low_battery_next = 10 ** 12
    plugin.closedPrefsConfigUi(dict(SAVED, lowBatteryPercent="30"), True)
    assert plugin._low_battery_next == 10 ** 12          # cancelled: nothing changes
    plugin.closedPrefsConfigUi(dict(SAVED, lowBatteryPercent="30"), False)
    assert plugin._low_battery_next == 0


def test_a_folder_found_by_its_name_is_remembered_with_that_name(house):
    """So a rename afterwards does not make a second folder."""
    from z2m_constants import PREF_DEVICE_FOLDER, PREF_DEVICE_FOLDER_FOR
    there = indigo.devices.folders.create("Garden")
    house.pluginPrefs["newDeviceFolderName"] = "Garden"
    assert house._ensure_device_folder(house._new_device_folder_name()) == there.id
    assert int(house.pluginPrefs[PREF_DEVICE_FOLDER]) == there.id
    assert house.pluginPrefs[PREF_DEVICE_FOLDER_FOR] == "Garden"
    there.name = "Outside"
    assert house._ensure_device_folder(house._new_device_folder_name()) == there.id
    assert [f.name for f in indigo.devices.folders] == ["Outside"]
