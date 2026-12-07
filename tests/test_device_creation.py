#! /usr/bin/env python
# -*- coding: utf-8 -*-
# Filename:    test_device_creation.py
# Description: Creating an Indigo device for a zigbee2mqtt device: a name
#              Indigo already has is not a refusal, a radio that already has a
#              device does not get a second one, a failed interview is called
#              that, the folder is found by its id, and a device switched off
#              in zigbee2mqtt is not called removed.
# Author:      CliveS & Claude Fable 5.2
# Date:        07-12-2026

import pytest

PREFIX = "zigbee2mqtt"
GARAGE = "zigbee2mqtt_garage"
RELAY = [{"type": "switch",
          "features": [{"name": "state", "property": "state", "type": "binary",
                        "access": 7}]}]
STAND_IN = {"exposes": [{"name": "linkquality", "type": "numeric", "access": 1}],
            "model": "", "vendor": ""}


def _entry(ieee, fname, prefix=PREFIX, **over):
    d = {"ieee_address": ieee, "friendly_name": fname, "type": "Router",
         "interview_completed": True, "interview_state": "SUCCESSFUL",
         "_mqtt_prefix": prefix,
         "definition": {"exposes": RELAY, "model": "PLUG-1", "vendor": "Acme"}}
    d.update(over)
    return d


@pytest.fixture
def house(plugin, monkeypatch):
    import indigo
    from indigo_stub import DeviceShim
    monkeypatch.setattr(indigo, "device", DeviceShim(indigo.devices), raising=False)
    monkeypatch.setattr(indigo.devices, "folders", type(indigo.devices.folders)())
    return plugin


def _named(name):
    import indigo
    return [d for d in indigo.devices if d.name == name]


# ── a name Indigo already has (finding 83) ───────────────────────────────────

def test_a_device_named_like_one_indigo_already_has_is_still_created(
        house, make_device, logs):
    make_device(6101, "Heater", "z2mRelay",
                pluginProps={"friendly_name": "Heater",
                             "ieee_address": "0x00124b00deadbe01"})
    result = house._try_create_device(
        _entry("0x00124b00deadbe02", "Heater", prefix=GARAGE), 0,
        house._get_existing_friendly_names())
    assert result == "created"
    made = _named(f"Heater ({GARAGE})")
    assert len(made) == 1
    assert made[0].pluginProps["friendly_name"] == "Heater"
    assert made[0].pluginProps["mqtt_prefix"] == GARAGE
    assert logs.event_has("already has a device called 'Heater'")
    assert not logs.at("ERROR")


def test_the_name_goes_on_to_a_number_when_that_is_taken_too(house, make_device):
    make_device(6102, "Heater", "z2mRelay")
    make_device(6103, f"Heater ({GARAGE})", "z2mRelay")
    make_device(6104, f"Heater ({GARAGE}) #2", "z2mRelay")
    assert house._free_device_name("Heater", GARAGE) == f"Heater ({GARAGE}) #3"
    assert house._free_device_name("Cooler", GARAGE) == "Cooler"


# ── a radio that already has a device (finding 85) ───────────────────────────

def test_a_radio_that_already_has_a_device_gets_no_second_one(
        house, make_device, logs):
    """Renamed in zigbee2mqtt while its Indigo device was disabled: the old
    device is in no map, so the name looked new."""
    make_device(6105, "Porch Lamp", "z2mRelay", enabled=False,
                pluginProps={"friendly_name": "Porch Lamp",
                             "ieee_address": "0x00124b00deadbe05"})
    result = house._try_create_device(
        _entry("0x00124b00deadbe05", "Porch Light"), 0, set())
    assert result == "exists"
    assert not _named("Porch Light")
    warnings = logs.at("WARNING")
    assert len(warnings) == 1
    assert "Porch Lamp" in warnings[0] and "Porch Light" in warnings[0]


def test_a_split_out_device_or_a_group_does_not_hold_a_radio(house, make_device):
    make_device(6106, "Loft Temperature", "z2mTemperatureSecondary",
                pluginProps={"friendly_name": "Loft",
                             "ieee_address": "0x00124b00deadbe06"})
    make_device(6107, "Loft", "z2mOccupancySensor",
                pluginProps={"friendly_name": "Loft",
                             "ieee_address": "0x00124b00deadbe06"})
    assert house._existing_radios() == {"0x00124b00deadbe06": "Loft"}


def test_the_automatic_create_follows_the_same_rule(house, make_device):
    existing = _entry("0x00124b00deadbe07", "Old Name")
    make_device(6108, "Old Name", "z2mRelay",
                pluginProps={"friendly_name": "Old Name",
                             "ieee_address": "0x00124b00deadbe07"})
    house.bridge_devices = {"0x00124b00deadbe07": existing}
    house._process_bridge_devices([existing], prefix=PREFIX)
    # The Indigo device is now disabled, so it follows no rename.
    import indigo
    indigo.devices[6108].enabled = False
    house.friendly_name_map.clear()
    house.ieee_map.clear()
    house._process_bridge_devices(
        [_entry("0x00124b00deadbe07", "New Name"),
         _entry("0x00124b00deadbe08", "Brand New")], prefix=PREFIX)
    assert not _named("New Name")
    assert len(_named("Brand New")) == 1


# ── a failed interview (U4) ──────────────────────────────────────────────────

def test_a_failed_interview_is_called_failed_not_not_yet(house, logs):
    result = house._try_create_device(
        _entry("0x00124b00deadbe09", "0x00124b00deadbe09", definition=STAND_IN,
               interview_completed=False, interview_state="FAILED"), 0, set())
    assert result == "no_definition"
    warnings = logs.at("WARNING")
    assert len(warnings) == 1
    assert "could not finish interviewing" in warnings[0]
    assert "not yet" not in warnings[0]


def test_an_interview_still_running_is_called_not_yet(house, logs):
    result = house._try_create_device(
        _entry("0x00124b00deadbe10", "0x00124b00deadbe10", definition=STAND_IN,
               interview_completed=False, interview_state="IN_PROGRESS"), 0, set())
    assert result == "no_definition"
    assert "not yet interviewed" in logs.at("WARNING")[0]


# ── a new device's first start (findings 79, 123) ────────────────────────────

def test_a_created_device_is_noted_as_new_and_a_failed_create_is_not(
        house, monkeypatch):
    house._try_create_device(_entry("0x00124b00deadbe11", "Fresh"), 0, set())
    assert house._take_new_device(PREFIX, "Fresh") is True

    import indigo

    def refuse(**_kwargs):
        raise RuntimeError("no")

    monkeypatch.setattr(indigo.device, "create", refuse)
    assert house._try_create_device(
        _entry("0x00124b00deadbe12", "Refused"), 0, set()) == "error"
    assert house._take_new_device(PREFIX, "Refused") is False


# ── the folder is found by its id (finding 171) ──────────────────────────────

def test_a_renamed_folder_is_still_the_one_new_devices_go_in(house):
    import indigo
    first = house._ensure_device_folder("Zigbee2MQTT")
    indigo.devices.folders[0].name = "Zigbee"
    assert house._ensure_device_folder("Zigbee2MQTT") == first
    assert len(indigo.devices.folders) == 1


def test_a_folder_already_there_by_name_is_adopted_and_remembered(house):
    import indigo
    there = indigo.devices.folders.create("Zigbee2MQTT")
    assert house._ensure_device_folder("Zigbee2MQTT") == there.id
    there.name = "Lights"
    assert house._ensure_device_folder("Zigbee2MQTT") == there.id


def test_a_deleted_folder_is_made_again(house):
    import indigo
    first = house._ensure_device_folder("Zigbee2MQTT")
    del indigo.devices.folders[:]
    second = house._ensure_device_folder("Zigbee2MQTT")
    assert second != first
    assert [f.name for f in indigo.devices.folders] == ["Zigbee2MQTT"]


@pytest.mark.parametrize("stored", ["", "abc", None, "0"])
def test_a_blank_or_odd_stored_folder_id_falls_back_to_the_name(house, stored):
    import indigo
    from z2m_constants import PREF_DEVICE_FOLDER
    house.pluginPrefs[PREF_DEVICE_FOLDER] = stored
    there = indigo.devices.folders.create("Zigbee2MQTT")
    assert house._ensure_device_folder("Zigbee2MQTT") == there.id


# ── disabled in zigbee2mqtt is not removed (finding 146) ─────────────────────

def _with_a_disabled_one(house, make_device):
    make_device(6120, "Live Plug", "z2mRelay",
                pluginProps={"friendly_name": "Live Plug",
                             "ieee_address": "0x00124b00deadbe20"})
    make_device(6121, "Xmas Tree", "z2mRelay",
                pluginProps={"friendly_name": "Xmas Tree",
                             "ieee_address": "0x00124b00deadbe21"})
    make_device(6122, "Gone Plug", "z2mRelay",
                pluginProps={"friendly_name": "Gone Plug",
                             "ieee_address": "0x00124b00deadbe22"})
    house._process_bridge_devices(
        [_entry("0x00124b00deadbe20", "Live Plug"),
         _entry("0x00124b00deadbe21", "Xmas Tree", disabled=True)], prefix=PREFIX)


def test_the_orphan_report_lists_a_disabled_device_apart(house, make_device, logs):
    _with_a_disabled_one(house, make_device)
    house.report_orphaned_devices()
    warnings = " ".join(logs.at("WARNING"))
    assert "Gone Plug" in warnings
    assert "Xmas Tree" not in warnings
    assert "1 orphaned" in warnings
    info = " ".join(logs.at("INFO"))
    assert "Xmas Tree" in info and "disabled in zigbee2mqtt" in info


def test_the_capability_refresh_does_not_warn_about_a_disabled_device(
        house, make_device, logs):
    _with_a_disabled_one(house, make_device)
    house.refresh_device_capabilities()
    warnings = " ".join(logs.at("WARNING"))
    assert "Xmas Tree" not in warnings
    assert "Gone Plug" in warnings
    assert logs.event_has("Xmas Tree: disabled in zigbee2mqtt", level="INFO")


def test_a_device_enabled_again_is_no_longer_called_disabled(house, make_device):
    import indigo
    _with_a_disabled_one(house, make_device)
    assert house._disabled_in_zigbee2mqtt(indigo.devices[6121]) is True
    house._process_bridge_devices(
        [_entry("0x00124b00deadbe20", "Live Plug"),
         _entry("0x00124b00deadbe21", "Xmas Tree")], prefix=PREFIX)
    assert house._disabled_in_zigbee2mqtt(indigo.devices[6121]) is False


def test_a_coordinator_listed_as_disabled_is_not_remembered_as_a_disabled_device(
        house, make_device):
    """P4 audit N6, C9b: the bridge's own radio is never one of the devices
    the orphan report and the capability refresh call disabled."""
    _with_a_disabled_one(house, make_device)
    house._process_bridge_devices(
        [_entry("0x00124b00deadbe20", "Live Plug"),
         _entry("0x00124b00deadbe2f", "Coordinator", type="Coordinator",
                disabled=True)], prefix=PREFIX)
    assert "0x00124b00deadbe2f" not in house._disabled_devices[PREFIX]
    assert house._disabled_devices[PREFIX] == {}


# ── the capability refresh and a stand-in definition (finding 21) ────────────

def test_the_capability_refresh_leaves_a_device_alone_after_a_failed_interview(
        house, make_device, logs):
    """zigbee2mqtt's stand-in exposes link quality and nothing else. Read as
    the truth it took colour from a bulb and power from a plug."""
    dev = make_device(6130, "Desk Plug", "z2mRelay",
                      pluginProps={"friendly_name": "Desk Plug",
                                   "ieee_address": "0x00124b00deadbe30",
                                   "has_power": True, "has_energy": True})
    before = dict(dev.pluginProps)
    house.bridge_devices = {"0x00124b00deadbe30": _entry(
        "0x00124b00deadbe30", "Desk Plug", definition=STAND_IN,
        interview_completed=False, interview_state="FAILED")}
    house.refresh_device_capabilities()
    assert dict(dev.pluginProps) == before
    assert logs.event_has("has not finished interviewing", level="WARNING")
