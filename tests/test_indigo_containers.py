#! /usr/bin/env python
# -*- coding: utf-8 -*-
# Filename:    test_indigo_containers.py
# Description: The plugin works with the containers Indigo hands it. In Indigo
#              a dialog's values, an action's props, a trigger's props and a
#              device's props are indigo.Dict, which is not a dict: it is
#              never equal to one, json cannot write it, it has no pop(), a
#              key must be a name an XML tag could have, and a value read out
#              of it is a copy. The stub's Dict now behaves the same (deep
#              review 07-12-2026, finding 168), so these tests first pin the
#              stub to what Indigo 2025.2 was measured to do, then drive each
#              callback whose argument Indigo builds: the Configure, device,
#              action and event dialogs, the menu and list callbacks, an
#              action and a trigger.
# Author:      CliveS & Claude Opus 5.5
# Date:        07-12-2026
"""Why a focused file as well as the changed stub: pluginPrefs, pluginProps
and sharedProps are indigo.Dict throughout the suite now, but most tests hand
the dialog callbacks a plain dict, and a device's states stay a plain dict in
the stub (see the note on indigo_stub.Dict). Here every argument Indigo would
build is Indigo's own container."""

import datetime
import json

import pytest

import indigo  # stub
from indigo_stub import FakeTrigger

PREFIX = "zigbee2mqtt"


# ── The stub keeps to what Indigo 2025.2 was measured to do ─────────────────
#
# Recorded on a real Indigo 2025.2 server on 05-10-2026, except the xml rule,
# which is from Indigo's documentation.

def test_it_is_not_a_dict_and_never_equals_one():
    d = indigo.Dict({"a": 1})
    assert not isinstance(d, dict)
    assert d != {"a": 1}
    assert dict(d) == {"a": 1} and d.to_dict() == {"a": 1}


def test_json_cannot_write_it():
    with pytest.raises(TypeError):
        json.dumps(indigo.Dict({"a": 1}))


def test_it_has_no_pop():
    with pytest.raises(AttributeError):
        indigo.Dict({"a": 1}).pop("a")


@pytest.mark.parametrize("key", ["has space", "1abc", "_hidden", "xmlKey", "XMLKey",
                                 "XmlKey", ""])
def test_a_key_indigo_refuses_is_refused(key):
    with pytest.raises(RuntimeError, match="illegal XML tag name"):
        indigo.Dict()[key] = 1


def test_a_key_that_is_not_text_is_refused():
    with pytest.raises(TypeError):
        indigo.Dict()[5] = 1


def test_a_dot_inside_a_key_is_fine():
    d = indigo.Dict()
    d["a.b"] = 1
    assert d["a.b"] == 1


def test_a_missing_key_and_get():
    d = indigo.Dict()
    with pytest.raises(KeyError, match="key nope not found in dict"):
        d["nope"]
    assert d.get("nope") is None
    assert d.get("nope", "x") == "x"


def test_keys_come_back_sorted():
    d = indigo.Dict()
    for key in ("z", "b", "a.b", "a"):
        d[key] = 1
    assert list(d.keys()) == ["a", "a.b", "b", "z"]
    assert list(d) == ["a", "a.b", "b", "z"]


def test_a_value_read_out_is_a_copy():
    d = indigo.Dict()
    d["m"] = {"x": 1}
    d["m"]["x"] = 2
    assert d["m"]["x"] == 1
    d["l"] = [1, 2]
    d["l"].append(3)
    assert d["l"] == [1, 2]


def test_what_it_stores():
    d = indigo.Dict()
    d["by"] = b"x"
    d["t"] = (1, 2)
    d["n"] = None
    assert d["by"] == "x" and d["t"] == [1, 2] and d["n"] is None
    assert not isinstance(d.get("missing"), dict)
    d["d"] = {"k": 1}
    assert not isinstance(d["d"], dict) and d["d"]["k"] == 1
    with pytest.raises(TypeError):
        d["dt"] = datetime.datetime(2026, 1, 1)


def test_del_update_and_len():
    d = indigo.Dict({"a": 1})
    d.update({"u": 1})
    del d["a"]
    assert "a" not in d and d["u"] == 1 and len(d) == 1


# ── The Configure dialog ─────────────────────────────────────────────────────

SAVED = {"mqtt_broker": "192.168.1.10", "mqtt_port": "1883", "mqtt_username": "",
         "mqtt_password": "", "mqtt_topic_prefix": PREFIX,
         "mqtt_garage_topic_prefix": "", "backupFolder": "", "backupKeep": "10",
         "mqtt_silence_limit": "300", "markDevicesWhenBridgeDown": True,
         "logActivityToEventLog": False, "showDebugInfo": False}


def _save_prefs(plugin, monkeypatch, **changes):
    """Configure saved as Indigo does it, every container Indigo's own."""
    rebuilds = []
    monkeypatch.setattr(plugin, "_rebuild_mqtt", lambda *a, **k: rebuilds.append(1))
    plugin.pluginPrefs = indigo.Dict(SAVED)
    values = indigo.Dict(dict(SAVED, **changes))
    ok, returned, errors = plugin.validatePrefsConfigUi(values)
    assert not isinstance(errors, dict)
    if ok:
        plugin.pluginPrefs.update(returned)
        plugin.closedPrefsConfigUi(returned, False)
    return ok, errors, len(rebuilds)


def test_configure_with_a_logging_change_keeps_the_connection(plugin, monkeypatch):
    ok, _errors, rebuilds = _save_prefs(plugin, monkeypatch, showDebugInfo=True)
    assert ok and rebuilds == 0 and plugin.debug is True


def test_configure_with_a_broker_change_reconnects(plugin, monkeypatch):
    ok, _errors, rebuilds = _save_prefs(plugin, monkeypatch, mqtt_broker="192.168.1.11")
    assert ok and rebuilds == 1


def test_configure_names_the_field_that_is_wrong(plugin, monkeypatch):
    ok, errors, rebuilds = _save_prefs(plugin, monkeypatch, mqtt_port="99999",
                                       mqtt_topic_prefix="a/#")
    assert not ok and rebuilds == 0
    assert sorted(errors.keys()) == ["mqtt_port", "mqtt_topic_prefix"]


# ── A device's dialog ────────────────────────────────────────────────────────

SETTINGS = [
    {"property": "motion_sensitivity", "type": "enum", "access": 7,
     "values": ["low", "medium", "high"]},
    {"property": "absence_delay_timer", "type": "numeric", "access": 7,
     "value_min": 1, "value_max": 300, "value_step": 1},
    {"property": "presence", "type": "binary", "access": 1},
]
IEEE = "0x00124b00deadbe68"


def _sensor(plugin, make_device, **props):
    base = {"friendly_name": "Hall Presence", "ieee_address": IEEE,
            "mqtt_prefix": PREFIX}
    base.update(props)
    dev = make_device(6801, "Hall Presence Sensor", "z2mOccupancySensor",
                      pluginProps=base, states={"motionSensitivity": "high"})
    plugin.bridge_devices[IEEE] = {
        "ieee_address": IEEE, "friendly_name": "Hall Presence", "_mqtt_prefix": PREFIX,
        "definition": {"model": "TEST-68", "exposes": SETTINGS}}
    return dev


@pytest.fixture
def sent(plugin, monkeypatch):
    out = []
    monkeypatch.setattr(plugin, "_publish",
                        lambda topic, payload: out.append((topic, payload)) or True)
    return out


def test_device_dialog_drops_blank_settings_from_indigos_container(plugin, make_device):
    dev = _sensor(plugin, make_device, z2mset_absence_delay_timer="60")
    values = indigo.Dict(dict(dev.pluginProps))
    values["z2mset_motion_sensitivity"] = ""      # never pinned: dropped
    values["z2mset_absence_delay_timer"] = " "    # pinned before: cleared
    ok, returned = plugin.validateDeviceConfigUi(values, "z2mOccupancySensor", dev.id)
    assert ok is True and not isinstance(returned, dict)
    assert "z2mset_motion_sensitivity" not in returned
    assert returned["z2mset_absence_delay_timer"] == ""
    dev.replacePluginPropsOnServer(returned)       # Indigo would store it as is
    assert "absence_delay_timer" not in plugin._intended_settings(dev.pluginProps)


def test_device_dialog_refuses_an_unknown_name_in_indigos_container(plugin, make_device):
    dev = _sensor(plugin, make_device)
    values = indigo.Dict(dict(dev.pluginProps))
    values["friendly_name"] = "Hall Presense"
    ok, _returned, errors = plugin.validateDeviceConfigUi(values, "z2mOccupancySensor",
                                                          dev.id)
    assert ok is False and list(errors.keys()) == ["friendly_name"]


def test_device_dialog_save_sends_only_the_change(plugin, make_device, sent):
    dev = _sensor(plugin, make_device)
    values = indigo.Dict({"z2mset_motion_sensitivity": "high",
                          "z2mset_absence_delay_timer": "120"})
    plugin.closedDeviceConfigUi(values, False, "z2mOccupancySensor", dev.id)
    assert sent == [(f"{PREFIX}/Hall Presence/set", {"absence_delay_timer": 120})]


def test_bridge_device_dialog_in_indigos_container(plugin):
    ok, returned = plugin.validateDeviceConfigUi(
        indigo.Dict({"mqtt_prefix": f" {PREFIX} "}), "z2mCoordinator", 0)
    assert ok is True and returned["mqtt_prefix"] == PREFIX


# ── Action and event dialogs ─────────────────────────────────────────────────

@pytest.mark.parametrize("type_id, values, wrong", [
    ("publishCustom", {"json_payload": "{broken"}, ["json_payload"]),
    ("publishCustom", {"json_payload": '{"a": 1}'}, []),
    ("fadeLight", {"brightness": "x", "seconds": "5"}, ["brightness", "seconds"]),
    ("fadeLight", {"brightness": "40", "seconds": "5"}, []),
    ("setBrightness", {"brightness": "101"}, ["brightness"]),
    ("storeScene", {"scene": "new", "sceneName": "Evening"}, []),
    ("recallScene", {"scene": ""}, ["scene"]),
    ("restartBridge", {"bridge": "all"}, ["bridge"]),
    ("networkMap", {"bridge": PREFIX}, []),
])
def test_action_dialogs_in_indigos_container(plugin, type_id, values, wrong):
    ok, returned, errors = plugin.validateActionConfigUi(indigo.Dict(values), type_id, 0)
    assert ok is (not wrong)
    assert not isinstance(returned, dict) and not isinstance(errors, dict)
    assert sorted(errors.keys()) == wrong


def test_event_dialog_in_indigos_container(plugin, make_device):
    ok, _v, errors = plugin.validateEventConfigUi(
        indigo.Dict({"deviceId": "none"}), "buttonPressed", 1)
    assert not ok and list(errors.keys()) == ["deviceId"]
    dev = _sensor(plugin, make_device)
    ok, _v, _e = plugin.validateEventConfigUi(
        indigo.Dict({"deviceId": str(dev.id), "action": "any"}), "buttonPressed", 1)
    assert ok


# ── Menus and lists ──────────────────────────────────────────────────────────

REMOTE = [{"type": "enum", "name": "action", "property": "action", "access": 1,
           "values": ["single", "double"]}]


def _remote(plugin, make_device):
    dev = make_device(6802, "Hall Remote", "z2mButton",
                      pluginProps={"friendly_name": "Hall Remote", "ieee_address": "0xrem68",
                                   "mqtt_prefix": PREFIX},
                      states={"pressCount": 0})
    plugin.friendly_name_map[(PREFIX, "Hall Remote")] = dev.id
    plugin.bridge_devices["0xrem68"] = {"ieee_address": "0xrem68", "_mqtt_prefix": PREFIX,
                                        "definition": {"exposes": REMOTE}}
    return dev


def test_menu_callbacks_take_indigos_container(plugin, make_device, monkeypatch):
    chosen = []
    monkeypatch.setattr(plugin, "_reconfigure_device", lambda dev: chosen.append(dev.id))
    monkeypatch.setattr(plugin, "_start_backups", lambda prefixes: chosen.append(prefixes))
    dev = _sensor(plugin, make_device)
    assert plugin.menu_reconfigure_device(indigo.Dict({"targetDevice": str(dev.id)}))
    assert plugin.menu_reconfigure_device(indigo.Dict())   # nothing chosen: a warning
    assert plugin.menu_backup(indigo.Dict({"bridge": PREFIX}))
    assert chosen == [dev.id, [PREFIX]]


def test_list_callbacks_take_indigos_container(plugin, make_device):
    dev = _remote(plugin, make_device)
    values = indigo.Dict({"deviceId": str(dev.id)})
    assert plugin.button_device_chosen(values) is values
    rows = plugin.list_device_actions(valuesDict=values)
    assert [r[0] for r in rows] == ["any", "single", "double"]
    assert plugin.list_device_actions(valuesDict=indigo.Dict()) == [("any", "Any press")]


# ── An action's props and a trigger's props ──────────────────────────────────

class _Action:
    def __init__(self, props, deviceId=0):
        self.props    = indigo.Dict(props)
        self.deviceId = deviceId


def test_actions_read_indigos_container(plugin, make_device, sent):
    dev = make_device(6803, "Study Lamp", "z2mLight",
                      pluginProps={"friendly_name": "Study Lamp", "mqtt_prefix": PREFIX})
    plugin.action_publish_custom(_Action({"json_payload": '{"effect": "blink"}'}), dev)
    plugin.action_fade_light(_Action({"brightness": "0", "seconds": "3"}), dev)
    assert sent == [(f"{PREFIX}/Study Lamp/set", {"effect": "blink"}),
                    (f"{PREFIX}/Study Lamp/set", {"state": "OFF", "transition": 3})]


def test_a_trigger_with_indigos_container_fires_on_a_press(plugin, make_device):
    indigo.trigger.reset()
    dev = _remote(plugin, make_device)
    trigger = FakeTrigger(6804, "buttonPressed")
    trigger.pluginProps = indigo.Dict({"deviceId": str(dev.id), "action": "single"})
    plugin.triggerStartProcessing(trigger)
    for action in ("single", "double"):
        plugin.msg_queue.put((f"{PREFIX}/Hall Remote", {"action": action}, False))
        plugin._drain_queue()
    assert indigo.trigger.executed == [trigger]
