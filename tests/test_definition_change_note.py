#! /usr/bin/env python
# -*- coding: utf-8 -*-
# Filename:    test_definition_change_note.py
# Description: When zigbee2mqtt starts describing a device differently (a new
#              or lost feature, a feature that changed, a new model), the
#              plugin says so once in its own log and points at Refresh Device
#              Capabilities. It never retypes or recreates the device, nor
#              changes its features or states. From v2.25.2 the stored vendor
#              and model follow zigbee2mqtt (test_make_and_model_follow.py).
# Author:      CliveS & Claude Opus 5.5
# Date:        07-12-2026
# Version:     1.0
"""Feature batch F1, gap 17. The first list after a start is the baseline,
and a failed interview's stand-in definition is not a change."""

import pytest

HOUSE = "zigbee2mqtt"
IEEE  = "0x00124b00deadbe31"

PLUG = [{"type": "switch",
         "features": [{"name": "state", "property": "state", "type": "binary",
                       "access": 7}]},
        {"name": "power", "property": "power", "type": "numeric", "access": 5},
        {"name": "linkquality", "property": "linkquality", "type": "numeric",
         "access": 1}]
POWER_ON = {"name": "power_on_behavior", "property": "power_on_behavior",
            "type": "enum", "access": 7, "values": ["off", "on", "previous"]}
STAND_IN = {"exposes": [{"name": "linkquality", "type": "numeric", "access": 1}],
            "model": "", "vendor": ""}


def _entry(exposes=PLUG, model="3RSP02028BZ", interview="SUCCESSFUL", fname="Hall Plug"):
    return {"ieee_address": IEEE, "friendly_name": fname, "type": "Router",
            "interview_completed": interview == "SUCCESSFUL",
            "interview_state": interview, "power_source": "Mains (single phase)",
            "definition": {"model": model, "vendor": "Made Up", "exposes": exposes}}


@pytest.fixture
def house(plugin, make_device, monkeypatch):
    import indigo
    from indigo_stub import DeviceShim
    monkeypatch.setattr(indigo, "device", DeviceShim(indigo.devices), raising=False)
    dev = make_device(8301, "Hall Plug", "z2mRelay",
                      pluginProps={"friendly_name": "Hall Plug", "ieee_address": IEEE,
                                   "mqtt_prefix": HOUSE,
                                   "power_source": "Mains (single phase)",
                                   "has_power": True})
    plugin.ieee_map[IEEE] = dev.id
    plugin.friendly_name_map[(HOUSE, "Hall Plug")] = dev.id
    plugin.dev = dev
    return plugin


def _notes(logs):
    return [m for m in logs.activity if "describes" in m]


def test_no_note_on_the_first_list_after_a_start(house, logs):
    house._process_bridge_devices([_entry(PLUG + [POWER_ON])], prefix=HOUSE)
    assert _notes(logs) == []


def test_a_new_feature_is_noted_once_and_names_the_menu(house, logs):
    house._process_bridge_devices([_entry()], prefix=HOUSE)
    house._process_bridge_devices([_entry(PLUG + [POWER_ON])], prefix=HOUSE)
    house._process_bridge_devices([_entry(PLUG + [POWER_ON])], prefix=HOUSE)
    notes = _notes(logs)
    assert len(notes) == 1
    assert "'Hall Plug'" in notes[0]
    assert "power_on_behavior" in notes[0]
    assert "Refresh Device Capabilities" in notes[0]
    assert notes[0].isascii()
    assert not any("describes" in m for m in logs.event_messages), \
        "the note belongs in the plugin's own log"


def test_a_lost_feature_is_noted(house, logs):
    house._process_bridge_devices([_entry(PLUG + [POWER_ON])], prefix=HOUSE)
    house._process_bridge_devices([_entry()], prefix=HOUSE)
    notes = _notes(logs)
    assert len(notes) == 1 and "power_on_behavior" in notes[0] and "gone" in notes[0]


def test_a_feature_that_changed_its_access_is_noted(house, logs):
    house._process_bridge_devices([_entry()], prefix=HOUSE)
    changed = [dict(PLUG[0]), {**PLUG[1], "access": 1}, PLUG[2]]
    house._process_bridge_devices([_entry(changed)], prefix=HOUSE)
    notes = _notes(logs)
    assert len(notes) == 1 and "power" in notes[0] and "changed" in notes[0]


def test_a_new_model_is_noted(house, logs):
    house._process_bridge_devices([_entry()], prefix=HOUSE)
    house._process_bridge_devices([_entry(model="3RSP02028BZ-2")], prefix=HOUSE)
    notes = _notes(logs)
    assert len(notes) == 1 and "3RSP02028BZ-2" in notes[0]


def test_a_failed_interview_s_stand_in_is_not_a_change(house, logs):
    house._process_bridge_devices([_entry()], prefix=HOUSE)
    stand_in = _entry(interview="FAILED")
    stand_in["definition"] = STAND_IN
    stand_in["interview_completed"] = False
    house._process_bridge_devices([stand_in], prefix=HOUSE)
    house._process_bridge_devices([_entry()], prefix=HOUSE)
    assert _notes(logs) == []


def test_a_device_with_no_indigo_device_gets_no_note(plugin, logs):
    plugin._process_bridge_devices([_entry(fname="Shed Plug")], prefix=HOUSE)
    plugin._process_bridge_devices([_entry(PLUG + [POWER_ON], fname="Shed Plug")],
                                   prefix=HOUSE)
    assert _notes(logs) == []


def test_the_device_itself_is_never_changed(house, logs, monkeypatch):
    # Its type, features and states stay. Only the stored vendor and model,
    # a record of what the radio is, follow zigbee2mqtt (v2.25.2).
    import indigo
    made, gone, published = [], [], []
    monkeypatch.setattr(indigo.device, "create", lambda *a, **k: made.append(k))
    monkeypatch.setattr(indigo.device, "delete", lambda *a, **k: gone.append(a))
    monkeypatch.setattr(house, "_publish", lambda *a, **k: published.append(a) or True)
    house._process_bridge_devices([_entry()], prefix=HOUSE)
    record = ("vendor", "model")

    def kept(props):
        return {k: v for k, v in dict(props).items() if k not in record}
    before = (house.dev.deviceTypeId, kept(house.dev.pluginProps), dict(house.dev.states))
    house._process_bridge_devices([_entry(PLUG + [POWER_ON], model="Other")], prefix=HOUSE)
    after = (house.dev.deviceTypeId, kept(house.dev.pluginProps), dict(house.dev.states))
    assert before == after
    assert house.dev.pluginProps["model"] == "Other"
    assert made == [] and gone == [] and published == []
    assert len(_notes(logs)) == 1


def test_odd_exposes_are_refused_without_an_exception(house, logs):
    house._process_bridge_devices([_entry()], prefix=HOUSE)
    odd = _entry()
    odd["definition"] = {"model": "3RSP02028BZ", "exposes": "not a list"}
    house._process_bridge_devices([odd], prefix=HOUSE)
    odd["definition"] = {"model": None, "exposes": [None, 5, {"features": "x"}]}
    house._process_bridge_devices([odd], prefix=HOUSE)
