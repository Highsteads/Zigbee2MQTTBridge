#! /usr/bin/env python
# -*- coding: utf-8 -*-
# Filename:    test_prefs_save_and_logging.py
# Description: Saving Configure reconnects only when something other than the
#              logging boxes changed; routine lines reach the Event Log once;
#              warnings and errors reach the plugin's own log file too;
#              Toggle Timestamps in Log governs every line and is saved; and
#              the small helper and dialog mismatches of finding 160 and 165.
# Author:      CliveS & Claude Opus 5.5
# Date:        07-12-2026
# Version:     1.0
"""Findings 106, 107, 108, 109, 125, 160 and 165 of the 07-12-2026 deep
review. Point to keep: Configure must still apply a broker change at once;
only a pure logging change may skip the rebuild."""

import ast
import logging
from pathlib import Path

import pytest

import indigo  # stub
import z2m_helpers

SERVER_DIR = next(Path(__file__).resolve().parents[1].glob(
    "*.indigoPlugin/Contents/Server Plugin"))

SAVED = {"mqtt_broker": "192.168.1.10", "mqtt_port": "1883", "mqtt_username": "",
         "mqtt_password": "", "mqtt_topic_prefix": "zigbee2mqtt",
         "mqtt_garage_topic_prefix": "", "backupFolder": "", "backupKeep": "10",
         "mqtt_silence_limit": "300", "markDevicesWhenBridgeDown": True,
         "logActivityToEventLog": False, "showDebugInfo": False}


# ── 106: a Save reconnects only when it has to ───────────────────────────────

def _save(plugin, monkeypatch, **changes):
    """Open Configure on SAVED, change some fields, press Save, as Indigo
    does it: validate, then store the new values, then closed."""
    rebuilds = []
    monkeypatch.setattr(plugin, "_rebuild_mqtt", lambda *a, **k: rebuilds.append(1))
    # Indigo's own container, which has no clear(): put a fresh one in.
    plugin.pluginPrefs = indigo.Dict(SAVED)
    values = dict(SAVED, **changes)
    ok = plugin.validatePrefsConfigUi(values)[0]
    assert ok
    plugin.pluginPrefs.update(values)
    plugin.closedPrefsConfigUi(values, False)
    return len(rebuilds)


@pytest.mark.parametrize("changes", [{"showDebugInfo": True},
                                     {"logActivityToEventLog": True},
                                     {"showDebugInfo": True,
                                      "logActivityToEventLog": True}])
def test_a_logging_change_alone_keeps_the_connection(plugin, monkeypatch, logs, changes):
    assert _save(plugin, monkeypatch, **changes) == 0
    assert not any("reconnecting" in m for m in logs.event_messages)
    assert plugin.debug is changes.get("showDebugInfo", False)
    assert plugin.log_activity_to_event_log is changes.get("logActivityToEventLog", False)


@pytest.mark.parametrize("changes", [{"mqtt_broker": "192.168.1.11"},
                                     {"mqtt_port": "1884"},
                                     {"mqtt_username": "z2m"},
                                     {"mqtt_password": "changed"},
                                     {"mqtt_topic_prefix": "house/zigbee2mqtt"},
                                     {"mqtt_garage_topic_prefix": "zigbee2mqtt_garage"},
                                     {"mqtt_silence_limit": "600"},
                                     {"backupKeep": "5"},
                                     {"mqtt_broker": "192.168.1.11", "showDebugInfo": True}])
def test_anything_else_reconnects_at_once(plugin, monkeypatch, logs, changes):
    assert _save(plugin, monkeypatch, **changes) == 1
    assert "Preferences saved: reconnecting MQTT" in logs.event_messages


def test_a_save_that_changed_nothing_still_reconnects(plugin, monkeypatch):
    """Saving has always meant reconnecting; nothing here was a logging change."""
    assert _save(plugin, monkeypatch) == 1


def test_a_never_saved_number_is_not_a_change(plugin, monkeypatch):
    """A fresh install holds 300 where the dialog sends back "300"."""
    rebuilds = []
    monkeypatch.setattr(plugin, "_rebuild_mqtt", lambda *a, **k: rebuilds.append(1))
    plugin.pluginPrefs = indigo.Dict(dict(SAVED, mqtt_silence_limit=300))
    values = dict(SAVED, showDebugInfo=True)
    plugin.validatePrefsConfigUi(values)
    plugin.closedPrefsConfigUi(values, False)
    assert rebuilds == []


def test_a_pref_the_dialog_does_not_carry_is_not_a_change(plugin, monkeypatch):
    """The plugin keeps a few prefs of its own, such as the new-device folder
    and the timestamp choice, which are not fields of the Configure window. A
    host that sends back only the window's fields has not changed them."""
    rebuilds = []
    monkeypatch.setattr(plugin, "_rebuild_mqtt", lambda *a, **k: rebuilds.append(1))
    plugin.pluginPrefs = indigo.Dict(dict(SAVED, newDeviceFolderId=12345,
                                          timestampEnabled=False))
    values = dict(SAVED, showDebugInfo=True)
    plugin.validatePrefsConfigUi(values)
    plugin.closedPrefsConfigUi(values, False)
    assert rebuilds == []


def test_without_the_copy_from_validation_it_reconnects(plugin, monkeypatch):
    rebuilds = []
    monkeypatch.setattr(plugin, "_rebuild_mqtt", lambda *a, **k: rebuilds.append(1))
    plugin.closedPrefsConfigUi(dict(SAVED, showDebugInfo=True), False)
    assert rebuilds == [1]


def test_a_cancelled_save_forgets_the_copy(plugin, monkeypatch):
    rebuilds = []
    monkeypatch.setattr(plugin, "_rebuild_mqtt", lambda *a, **k: rebuilds.append(1))
    plugin.pluginPrefs.update(SAVED)
    plugin.validatePrefsConfigUi(dict(SAVED, showDebugInfo=True))
    plugin.closedPrefsConfigUi(dict(SAVED, showDebugInfo=True), True)
    assert rebuilds == [] and plugin._prefs_before_save is None
    plugin.closedPrefsConfigUi(dict(SAVED, showDebugInfo=True), False)
    assert rebuilds == [1], "a stale copy must not decide a later save"


# ── P6 audit N1: a value is compared as typed ────────────────────────────────

@pytest.mark.parametrize("field, typed", [("mqtt_password", "made-up "),
                                          ("mqtt_password", " made-up"),
                                          ("mqtt_username", "z2m "),
                                          ("mqtt_broker", "192.168.1.10 ")])
def test_a_value_changed_only_in_spaces_still_reconnects(plugin, monkeypatch,
                                                         field, typed):
    """z2m_mqtt uses the password as typed, spaces and all, so a password
    with a space added is a different password, even saved with a logging
    box."""
    rebuilds = []
    monkeypatch.setattr(plugin, "_rebuild_mqtt", lambda *a, **k: rebuilds.append(1))
    saved = dict(SAVED, mqtt_password="made-up", mqtt_username="z2m")
    plugin.pluginPrefs = indigo.Dict(saved)
    values = dict(saved, showDebugInfo=True)
    values[field] = typed
    plugin.validatePrefsConfigUi(values)
    plugin.closedPrefsConfigUi(values, False)
    assert rebuilds == [1]


# ── P6 audit N2: a field the prefs do not hold yet ───────────────────────────

# What the house's prefs held: three keys, the rest never saved.
FEW = {"mqtt_topic_prefix": "zigbee2mqtt",
       "mqtt_garage_topic_prefix": "zigbee2mqtt_garage", "showDebugInfo": False}


def _dialog_on(saved, **changes):
    """What the Configure window sends back when opened on `saved`: each
    field it does not hold shows its default from PluginConfig.xml."""
    values = {}
    for field, default in _xml_defaults().items():
        values[field] = saved.get(field, default)
    for field in ("markDevicesWhenBridgeDown", "logActivityToEventLog",
                  "showDebugInfo"):
        values[field] = str(values[field]).lower() == "true"   # a real bool
    values.update(changes)
    return values


def _xml_defaults():
    import xml.etree.ElementTree as ET
    root = ET.parse(SERVER_DIR / "PluginConfig.xml").getroot()
    return {f.get("id"): f.get("defaultValue") for f in root.iter("Field")
            if f.get("defaultValue") is not None}


def test_the_first_logging_save_on_few_saved_prefs_keeps_the_connection(
        plugin, plugin_mod, monkeypatch):
    rebuilds = []
    monkeypatch.setattr(plugin, "_rebuild_mqtt", lambda *a, **k: rebuilds.append(1))
    plugin.pluginPrefs = indigo.Dict(FEW)
    values = _dialog_on(FEW, showDebugInfo=True)
    assert plugin.validatePrefsConfigUi(values)[0]
    plugin.closedPrefsConfigUi(values, False)
    assert rebuilds == []
    assert plugin.debug is True


@pytest.mark.parametrize("changes", [{"mqtt_broker": "192.168.1.10"},
                                     {"mqtt_port": "1884"},
                                     {"backupKeep": "5"},
                                     {"markDevicesWhenBridgeDown": False}])
def test_a_field_typed_into_for_the_first_time_reconnects(plugin, plugin_mod,
                                                          monkeypatch, changes):
    rebuilds = []
    monkeypatch.setattr(plugin, "_rebuild_mqtt", lambda *a, **k: rebuilds.append(1))
    plugin.pluginPrefs = indigo.Dict(FEW)
    values = _dialog_on(FEW, showDebugInfo=True, **changes)
    plugin.validatePrefsConfigUi(values)
    plugin.closedPrefsConfigUi(values, False)
    assert rebuilds == [1]


def test_the_plugin_knows_each_fields_default(plugin_mod):
    """The defaults the plugin compares with are PluginConfig.xml's own."""
    assert plugin_mod.CONFIG_DEFAULTS == _xml_defaults()
    assert plugin_mod.CONFIG_DEFAULTS["mqtt_port"] == "1883"


def test_without_the_defaults_a_first_save_reconnects(plugin_mod):
    """If PluginConfig.xml could not be read, a Save reconnects, as before."""
    after = _dialog_on(FEW, showDebugInfo=True)
    assert plugin_mod._save_keeps_connection(dict(FEW), after, defaults={}) is False
    assert plugin_mod._config_defaults("/no/such/folder") == {}


# ── 107: a routine line reaches the Event Log once ───────────────────────────

def test_with_both_boxes_ticked_a_routine_line_goes_once(plugin, logs):
    plugin.debug = True                      # the debug route carries it
    plugin.log_activity_to_event_log = True
    z2m_helpers.log_activity(plugin, 'sent "Hall Lamp" on')
    assert logs.event_messages == []
    assert plugin.logger.records == [("DEBUG", 'sent "Hall Lamp" on')]


def test_with_only_the_routine_box_it_still_goes(plugin, logs):
    plugin.debug = False
    plugin.log_activity_to_event_log = True
    z2m_helpers.log_activity(plugin, 'sent "Hall Lamp" on')
    assert logs.event_messages == ['sent "Hall Lamp" on']


# ── 108 and 109: what log() itself writes ────────────────────────────────────

class _FileHandler(logging.Handler):
    def __init__(self):
        super().__init__()
        self.lines = []

    def emit(self, record):
        self.lines.append((record.levelno, record.getMessage()))


@pytest.fixture
def bound(plugin, monkeypatch):
    """The plugin as a host runs it: a logger with its own file handler."""
    plugin.plugin_file_handler = _FileHandler()
    plugin.logger = logging.getLogger("z2m-test-plugin")
    monkeypatch.setitem(z2m_helpers._BOUND, "plugin", plugin)
    monkeypatch.setattr(indigo.server, "log_lines", [], raising=False)
    return plugin


def test_a_warning_reaches_the_plugins_own_file_once(bound):
    z2m_helpers.log('FAILED to send "Hall Lamp" on', level="ERROR")
    z2m_helpers.log("Bridge device cache updated: 5 device(s) total")
    assert bound.plugin_file_handler.lines == [
        (logging.ERROR, 'FAILED to send "Hall Lamp" on')]
    event = [m for _lvl, m in indigo.server.log_lines]
    assert len(event) == 2 and event[0].endswith('FAILED to send "Hall Lamp" on')


def test_no_file_handler_writes_nothing_more(plugin, monkeypatch):
    monkeypatch.setitem(z2m_helpers._BOUND, "plugin", plugin)
    monkeypatch.setattr(indigo.server, "log_lines", [], raising=False)
    z2m_helpers.log("broker unreachable", level="WARNING")
    assert len(indigo.server.log_lines) == 1


def test_timestamps_off_leaves_log_lines_unstamped(bound):
    bound.timestamp_enabled = False
    z2m_helpers.log("MQTT connected")
    bound.timestamp_enabled = True
    z2m_helpers.log("MQTT connected")
    first, second = (m for _lvl, m in indigo.server.log_lines)
    assert first == "MQTT connected"
    assert second.startswith("[") and second.endswith("] MQTT connected")


def test_the_menu_flips_the_stamp_and_saves_the_choice(bound):
    bound.timestamp_enabled = True
    bound.menuToggleTimestamps()
    assert bound.timestamp_enabled is False
    assert bound.pluginPrefs["timestampEnabled"] is False
    assert getattr(bound, "prefs_saved", 0) == 1, "saved at once, not at shutdown"
    z2m_helpers.log("MQTT connected")
    assert indigo.server.log_lines[-1][1] == "MQTT connected"


# ── 160: small helpers ───────────────────────────────────────────────────────

def _fallback_as_bool():
    """plugin.py's own as_bool, used when plugin_utils is too old to have one."""
    tree = ast.parse((SERVER_DIR / "plugin.py").read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if (isinstance(node, ast.Try) and any(
                isinstance(s, ast.ImportFrom) and s.module == "plugin_utils"
                and any(a.name == "as_bool" for a in s.names) for s in node.body)):
            func = next(s for h in node.handlers for s in h.body
                        if isinstance(s, ast.FunctionDef) and s.name == "as_bool")
            space = {}
            exec(compile(ast.Module(body=[func], type_ignores=[]), "plugin.py", "exec"),
                 space)
            return space["as_bool"]
    raise AssertionError("plugin.py has no fallback as_bool")


@pytest.mark.parametrize("value, default, expected", [
    ("false", True, False), ("False", True, False), ("0", True, False),
    ("true", False, True), ("on", False, True), (True, False, True),
    (0, True, False), ("", True, True), (None, False, False), ("junk", True, True)])
def test_the_fallback_as_bool_is_not_fooled_by_false(value, default, expected):
    assert _fallback_as_bool()(value, default) is expected


def test_a_saved_false_timestamp_choice_is_read_as_false(plugin_mod):
    p = plugin_mod.Plugin("com.clives.indigoplugin.z2mbridge", "Zigbee2MQTT Bridge",
                          "test", {"mqtt_topic_prefix": "zigbee2mqtt",
                                   "timestampEnabled": "false"})
    assert p.timestamp_enabled is False


@pytest.mark.parametrize("level, expected", [
    (True, logging.INFO), (False, logging.INFO), (" warning ", logging.WARNING),
    ("ERROR", logging.ERROR), (logging.DEBUG, logging.DEBUG), ("junk", logging.INFO)])
def test_a_level_is_read_as_a_level(level, expected):
    assert z2m_helpers._lvl(level) == expected


# ── 165: dialog mismatches ───────────────────────────────────────────────────

def test_all_bridges_is_offered_with_one_bridge(plugin):
    assert plugin.list_bridge_prefixes(filter="all") == [
        ("all", "All bridges"), ("zigbee2mqtt", "zigbee2mqtt")]
    assert plugin.list_bridge_prefixes() == [("zigbee2mqtt", "zigbee2mqtt")]


def test_with_no_bridge_nothing_is_offered(plugin):
    plugin.pluginPrefs["mqtt_topic_prefix"] = ""
    assert plugin.list_bridge_prefixes(filter="all") == [
        ("none", "-- no bridge configured --")]


def test_a_bridge_device_needs_a_prefix_set_in_configure(plugin):
    plugin.pluginPrefs["mqtt_garage_topic_prefix"] = "zigbee2mqtt_garage"
    result = plugin.validateDeviceConfigUi({"mqtt_prefix": "z2m"}, "z2mCoordinator", 0)
    assert result[0] is False
    assert result[2]["mqtt_prefix"] == ("Use a topic prefix set in the plugin's "
                                        "Configure window: zigbee2mqtt, "
                                        "zigbee2mqtt_garage.")
    ok = plugin.validateDeviceConfigUi({"mqtt_prefix": " zigbee2mqtt_garage "},
                                       "z2mCoordinator", 0)
    assert ok[0] is True and ok[1]["mqtt_prefix"] == "zigbee2mqtt_garage"
