#! /usr/bin/env python
# -*- coding: utf-8 -*-
# Filename:    test_new_scene_numbers.py
# Description: How Store Zigbee Scene picks a number for "A new scene". It
#              never guesses: with no list of the group's or light's scenes
#              from zigbee2mqtt it stores nothing and says why. A number just
#              stored is not handed out again before zigbee2mqtt's list shows
#              it, and a name already in use replaces that scene rather than
#              adding another.
# Author:      CliveS & Claude Opus 5.5
# Date:        07-12-2026

import time

import z2m_scenes

PREFIX = "zigbee2mqtt"
IEEE = "0x00124b00deadbeef"
EVENING = {"id": 1, "name": "Evening"}
READING = {"id": 3, "name": "Reading"}


def _published(plugin, monkeypatch, ok=True):
    out = []
    monkeypatch.setattr(plugin, "_publish", lambda t, p: out.append((t, p)) or ok)
    return out


def _clock(monkeypatch, start=1000.0):
    now = [start]
    monkeypatch.setattr(time, "monotonic", lambda: now[0])
    return now


def _group(plugin, make_device, scenes=None, listed=True, dev_id=2601):
    dev = make_device(dev_id, "Lounge Lamps", "z2mGroupLight",
                      pluginProps={"friendly_name": "Lounge Lamps", "mqtt_prefix": PREFIX,
                                   "group_id": "5"})
    if listed:
        plugin.bridge_groups[PREFIX] = {5: {"id": 5, "friendly_name": "Lounge Lamps",
                                            "members": [], "scenes": scenes or []}}
    return dev


def _light(plugin, make_device, scenes=None, listed=True, dev_id=2602):
    dev = make_device(dev_id, "Hall Lamp", "z2mLight",
                      pluginProps={"friendly_name": "Hall Lamp", "ieee_address": IEEE,
                                   "mqtt_prefix": PREFIX})
    if listed:
        plugin.bridge_devices[IEEE] = {"ieee_address": IEEE, "_mqtt_prefix": PREFIX,
                                       "endpoints": {"11": {"scenes": scenes or []}}}
    return dev


def _store(plugin, make_action, dev, scene="new", name=""):
    plugin.action_store_scene(make_action(props={"scene": scene, "sceneName": name}), dev)


def _ids(out):
    return [p["scene_store"]["ID"] for _, p in out if "scene_store" in p]


# ── No list, no guess ────────────────────────────────────────────────────────

def test_a_new_group_scene_waits_for_the_group_list(plugin, make_device, make_action,
                                                    monkeypatch, logs):
    dev = _group(plugin, make_device, listed=False)
    out = _published(plugin, monkeypatch)
    _store(plugin, make_action, dev, name="Film")
    assert out == []
    warned = [m for m in logs.at("WARNING") if "Lounge Lamps" in m]
    assert len(warned) == 1 and "nothing was stored" in warned[0] and warned[0].isascii()


def test_a_group_missing_from_the_list_stores_nothing(plugin, make_device, make_action,
                                                     monkeypatch):
    dev = _group(plugin, make_device, listed=False)
    plugin.bridge_groups[PREFIX] = {9: {"id": 9, "friendly_name": "Other", "scenes": []}}
    out = _published(plugin, monkeypatch)
    _store(plugin, make_action, dev)
    assert out == []


def test_a_new_light_scene_waits_for_the_device_list(plugin, make_device, make_action,
                                                    monkeypatch, logs):
    dev = _light(plugin, make_device, listed=False)
    out = _published(plugin, monkeypatch)
    _store(plugin, make_action, dev)
    assert out == []
    assert any("Hall Lamp" in m and "nothing was stored" in m for m in logs.at("WARNING"))


def test_a_known_group_with_no_scenes_starts_at_one(plugin, make_device, make_action,
                                                    monkeypatch):
    dev = _group(plugin, make_device, [])
    out = _published(plugin, monkeypatch)
    _store(plugin, make_action, dev)
    assert out == [(f"{PREFIX}/Lounge Lamps/set",
                    {"scene_store": {"ID": 1, "name": "Scene 1"}})]


def test_replacing_a_chosen_scene_needs_no_list(plugin, make_device, make_action,
                                               monkeypatch):
    """The person chose the number, so nothing is guessed."""
    dev = _group(plugin, make_device, listed=False)
    out = _published(plugin, monkeypatch)
    _store(plugin, make_action, dev, scene="2", name="Late")
    assert _ids(out) == [2]


# ── A number just stored ─────────────────────────────────────────────────────

def test_two_new_scenes_in_a_row_take_different_numbers(plugin, make_device, make_action,
                                                       monkeypatch):
    _clock(monkeypatch)
    dev = _group(plugin, make_device, [EVENING, READING])
    out = _published(plugin, monkeypatch)
    _store(plugin, make_action, dev, name="Film")
    _store(plugin, make_action, dev, name="Dinner")
    assert _ids(out) == [2, 4]


def test_the_same_holds_for_a_light(plugin, make_device, make_action, monkeypatch):
    _clock(monkeypatch)
    dev = _light(plugin, make_device, [EVENING])
    out = _published(plugin, monkeypatch)
    _store(plugin, make_action, dev)
    _store(plugin, make_action, dev)
    assert _ids(out) == [2, 3]


def test_a_store_that_was_not_sent_holds_no_number(plugin, make_device, make_action,
                                                   monkeypatch):
    _clock(monkeypatch)
    dev = _group(plugin, make_device, [EVENING])
    out = _published(plugin, monkeypatch, ok=False)
    _store(plugin, make_action, dev)
    _store(plugin, make_action, dev)
    assert _ids(out) == [2, 2]


def test_a_number_that_never_appears_is_free_again_later(plugin, make_device, make_action,
                                                         monkeypatch):
    now = _clock(monkeypatch)
    dev = _group(plugin, make_device, [EVENING])
    out = _published(plugin, monkeypatch)
    _store(plugin, make_action, dev)
    now[0] += z2m_scenes.SCENE_PENDING_HOLD + 1
    _store(plugin, make_action, dev)
    assert _ids(out) == [2, 2]


def test_each_device_keeps_its_own_numbers(plugin, make_device, make_action, monkeypatch):
    _clock(monkeypatch)
    group = _group(plugin, make_device, [EVENING])
    light = _light(plugin, make_device, [EVENING])
    out = _published(plugin, monkeypatch)
    _store(plugin, make_action, group)
    _store(plugin, make_action, light)
    assert _ids(out) == [2, 2]


def test_removing_a_scene_frees_its_number(plugin, make_device, make_action, monkeypatch):
    _clock(monkeypatch)
    dev = _group(plugin, make_device, [EVENING])
    out = _published(plugin, monkeypatch)
    _store(plugin, make_action, dev)
    plugin.action_remove_scene(make_action(props={"scene": "2"}), dev)
    _store(plugin, make_action, dev)
    assert _ids(out) == [2, 2]


# ── A name already in use ────────────────────────────────────────────────────

def test_a_name_already_stored_replaces_that_scene(plugin, make_device, make_action,
                                                   monkeypatch):
    _clock(monkeypatch)
    dev = _group(plugin, make_device, [EVENING, READING])
    out = _published(plugin, monkeypatch)
    _store(plugin, make_action, dev, name="  reading ")
    assert out == [(f"{PREFIX}/Lounge Lamps/set",
                    {"scene_store": {"ID": 3, "name": "reading"}})]


def test_a_name_just_stored_is_replaced_too(plugin, make_device, make_action, monkeypatch):
    """A saved action with a name, run twice before zigbee2mqtt's list comes
    back, keeps one scene."""
    _clock(monkeypatch)
    dev = _group(plugin, make_device, [EVENING])
    out = _published(plugin, monkeypatch)
    _store(plugin, make_action, dev, name="Film")
    _store(plugin, make_action, dev, name="Film")
    assert _ids(out) == [2, 2]


def test_no_name_makes_a_new_scene_each_time(plugin, make_device, make_action,
                                             monkeypatch):
    _clock(monkeypatch)
    dev = _group(plugin, make_device, [EVENING])
    out = _published(plugin, monkeypatch)
    for _ in range(3):
        _store(plugin, make_action, dev)
    assert _ids(out) == [2, 3, 4]
