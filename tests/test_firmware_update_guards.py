#! /usr/bin/env python
# -*- coding: utf-8 -*-
# Filename:    test_firmware_update_guards.py
# Description: The guards around starting a firmware update and reading what
#              comes back. A request is not repeated while zigbee2mqtt has not
#              yet started the first, and only a change in the device's own
#              firmware state lifts that hold. "Already in progress" means
#              zigbee2mqtt is busy with the device: not a failure, and the
#              request can be asked again. A stop that was asked for does not turn a finished
#              update into "stopped", and it lapses. A device that reports no
#              firmware version has no update waiting anywhere: not in its
#              states, the status report, the picker or the action. A reply is
#              tied to a device only by an address or name the plugin knows,
#              and its own error reply by the transaction it sent.
#              "Install" defaults to the next time a battery device asks, and
#              now for a mains one. Update Device Firmware is not filed with the
#              everyday device actions.
# Author:      CliveS & Claude Opus 5.5
# Date:        07-12-2026

import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

import indigo  # stub
import z2m_ota
from indigo_stub import FakeTrigger

PREFIX = "zigbee2mqtt"
OTA    = f"{PREFIX}/bridge/request/device/ota_update"
IEEE   = "0x00124b00deadbe0a"
SERVER_PLUGIN = next((Path(__file__).parent.parent).glob(
    "*.indigoPlugin/Contents/Server Plugin"))


@pytest.fixture
def clock(monkeypatch):
    now = [10000.0]
    monkeypatch.setattr(z2m_ota.time, "monotonic", lambda: now[0])
    return now


@pytest.fixture
def sent(plugin, monkeypatch):
    out = []
    monkeypatch.setattr(plugin, "_publish", lambda t, p: out.append((t, p)) or True)
    return out


@pytest.fixture
def events(plugin):
    indigo.trigger.reset()
    for i, event in enumerate(("otaUpdateAvailable", "otaUpdateFinished",
                               "otaUpdateFailed")):
        plugin.triggerStartProcessing(FakeTrigger(i + 1, event))
    return lambda: [t.pluginTypeId for t in indigo.trigger.executed]


def _dev(plugin, make_device, state="available", installed="100", latest="101",
         power="Mains (single phase)", has_battery=False, dev_id=2910):
    states = {"updateState": state}
    if installed is not None:
        states["updateInstalledVersion"] = installed
    if latest is not None:
        states["updateLatestVersion"] = latest
    props = {"friendly_name": "Porch", "ieee_address": IEEE, "mqtt_prefix": PREFIX,
             "has_battery": has_battery}
    if power is not None:
        props["power_source"] = power
    dev = make_device(dev_id, "Porch Light", "z2mLight", pluginProps=props,
                      states=states)
    plugin.bridge_devices[IEEE] = {"ieee_address": IEEE, "friendly_name": "Porch",
                                   "_mqtt_prefix": PREFIX,
                                   "definition": {"supports_ota": True, "exposes": []}}
    plugin.ieee_map[IEEE] = dev.id
    plugin.friendly_name_map[(PREFIX, "Porch")] = dev.id
    return dev


def _update(state, installed=100, latest=101, **extra):
    return dict({"state": state, "installed_version": installed,
                 "latest_version": latest}, **extra)


def _reply(plugin, action, status, data=None, transaction=None, error=None):
    payload = {"status": status, "data": data or {}}
    if transaction is not None:
        payload["transaction"] = transaction
    if error is not None:
        payload["error"] = error
    plugin._process_ota_response(action, payload, PREFIX)


# ── 91: one request at a time ────────────────────────────────────────────────

def test_a_second_request_before_the_device_starts_is_not_sent(plugin, make_device,
                                                              sent, clock, logs):
    dev = _dev(plugin, make_device)
    plugin._start_firmware_update(dev, when="now")
    plugin._start_firmware_update(dev, when="now")
    assert sent == [(f"{OTA}/update", {"id": IEEE, "transaction": IEEE})]
    warned = [m for m in logs.at("WARNING") if "Porch Light" in m]
    assert len(warned) == 1 and "already asked" in warned[0]
    assert warned[0].isascii()


def test_a_second_request_is_sent_once_the_wait_is_over(plugin, make_device, sent,
                                                       clock):
    dev = _dev(plugin, make_device)
    plugin._start_firmware_update(dev, when="now")
    clock[0] += 11 * 60
    plugin._start_firmware_update(dev, when="now")
    assert len(sent) == 2


def test_a_refused_request_can_be_asked_again_at_once(plugin, make_device, sent,
                                                     clock, events):
    dev = _dev(plugin, make_device)
    plugin._start_firmware_update(dev, when="now")
    _reply(plugin, "update", "error", transaction=IEEE,
           error="Device 'Porch' did not respond to OTA request")
    plugin._start_firmware_update(dev, when="now")
    assert len(sent) == 2
    assert events() == ["otaUpdateFailed"]


def test_a_change_of_firmware_state_lets_it_be_asked_again(plugin, make_device,
                                                          sent, clock):
    dev = _dev(plugin, make_device)
    plugin._start_firmware_update(dev, when="now")
    plugin._process_update_object(dev, _update("updating", progress=3))
    plugin._process_update_object(dev, _update("available"))
    plugin._start_firmware_update(dev, when="now")
    assert len(sent) == 2


@pytest.mark.parametrize("when, action", [("now", "update"), ("next", "schedule")])
def test_already_in_progress_is_not_a_failure(plugin, make_device, sent, clock,
                                             events, logs, when, action):
    """zigbee2mqtt refuses while it is checking or updating the device. This
    request started nothing, so nothing has failed, no event fires, and it
    can be asked again at once."""
    dev = _dev(plugin, make_device)
    plugin._start_firmware_update(dev, when=when)
    _reply(plugin, action, "error", transaction=IEEE,
           error="Update or check for update already in progress for 'Porch'")
    assert events() == []
    assert logs.at("ERROR") == [] and logs.at("WARNING") == []
    said = [m for m in logs.at("INFO") if "busy" in m]
    assert len(said) == 1 and said[0].startswith("Porch Light")
    assert "try again" in said[0].lower() and said[0].isascii()
    plugin._start_firmware_update(dev, when=when)
    assert len(sent) == 2, "the refusal lifted the hold"


def test_a_busy_reply_the_plugin_cannot_place_says_nothing(plugin, make_device,
                                                          events, logs):
    """Someone else's request, from zigbee2mqtt's own page: not ours to report."""
    _dev(plugin, make_device)
    _reply(plugin, "update", "error", transaction="frontend-7",
           error="Update or check for update already in progress for 'Shed'")
    assert events() == []
    assert not any("busy" in m or "in progress" in m for m in logs.event_messages)


def test_a_report_with_the_same_firmware_state_keeps_the_hold(plugin, make_device,
                                                             sent, clock):
    """A routine report that still says "available" is not the device moving
    on from the request."""
    dev = _dev(plugin, make_device)
    plugin._start_firmware_update(dev, when="now")
    plugin._process_update_object(dev, _update("available"))
    plugin._start_firmware_update(dev, when="now")
    assert len(sent) == 1


def test_another_devices_report_keeps_this_ones_hold(plugin, make_device, sent,
                                                    clock):
    dev = _dev(plugin, make_device)
    other = make_device(2911, "Shed Light", "z2mLight",
                        pluginProps={"friendly_name": "Shed",
                                     "ieee_address": "0x00124b00deadbe0b",
                                     "mqtt_prefix": PREFIX},
                        states={"updateState": "available"})
    plugin._start_firmware_update(dev, when="now")
    plugin._process_update_object(other, _update("updating", progress=3))
    plugin._start_firmware_update(dev, when="now")
    assert len(sent) == 1


def test_our_own_failed_reply_is_tied_by_its_transaction(plugin, make_device,
                                                        sent, clock, events, logs):
    """An error reply carries no id, and this one's text names no device: the
    transaction the plugin sent is what ties it back."""
    dev = _dev(plugin, make_device)
    plugin._start_firmware_update(dev, when="now")
    _reply(plugin, "update", "error", transaction=IEEE, error="Timeout")
    assert events() == ["otaUpdateFailed"]
    assert any(m.startswith("Porch Light") for m in logs.at("ERROR"))
    plugin._start_firmware_update(dev, when="now")
    assert len(sent) == 2, "the refusal lifted the hold"


# ── 92: a stop that was asked for ────────────────────────────────────────────

def test_an_update_that_finishes_after_a_stop_was_asked_is_finished(
        plugin, make_device, sent, clock, events, logs):
    dev = _dev(plugin, make_device, state="updating")
    plugin._cancel_firmware_update(dev)
    plugin._process_update_object(dev, _update("idle", installed=101))
    assert events() == ["otaUpdateFinished"]
    assert any("firmware update finished" in m for m in logs.event_messages)
    assert not any("stopped, as asked" in m for m in logs.event_messages)


def test_a_stop_asked_long_ago_does_not_mark_a_later_failure(
        plugin, make_device, sent, clock, events, logs):
    dev = _dev(plugin, make_device, state="updating")
    plugin._cancel_firmware_update(dev)
    clock[0] += 16 * 60
    plugin._process_update_object(dev, _update("available"))
    assert events() == ["otaUpdateFailed"]
    assert not any("stopped, as asked" in m for m in logs.event_messages)


def test_a_new_update_clears_an_unanswered_stop(plugin, make_device, sent, clock,
                                               events, logs):
    dev = _dev(plugin, make_device, state="updating")
    plugin._cancel_firmware_update(dev)
    dev.states["updateState"] = "available"       # the stop took, unreported
    plugin._start_firmware_update(dev, when="now")
    assert dev.id not in plugin._ota_aborting
    plugin._process_update_object(dev, _update("updating", progress=1))
    plugin._process_update_object(dev, _update("available"))
    assert events() == ["otaUpdateFailed"]


def test_a_stop_asked_just_now_is_still_a_stop(plugin, make_device, sent, clock,
                                              events, logs):
    dev = _dev(plugin, make_device, state="updating")
    plugin._cancel_firmware_update(dev)
    clock[0] += 60
    plugin._process_update_object(dev, _update("available"))
    assert events() == []
    assert any("stopped, as asked" in m for m in logs.event_messages)


# ── 93 and 129: no firmware version, no update waiting ───────────────────────

def test_no_versions_means_no_update_waiting_in_the_states(plugin, make_device,
                                                          events):
    dev = _dev(plugin, make_device, state="idle", installed=None, latest=None)
    plugin._process_update_object(dev, _update("available", None, None))
    assert dev.states["updateState"] == "available"
    assert dev.states["updateAvailable"] is False
    assert events() == []


def test_versions_arriving_later_announce_the_update_once(plugin, make_device,
                                                         events):
    dev = _dev(plugin, make_device, state="idle", installed=None, latest=None)
    plugin._process_update_object(dev, _update("available", None, None))
    plugin._process_update_object(dev, _update("available"))
    plugin._process_update_object(dev, _update("available"))
    assert dev.states["updateAvailable"] is True
    assert events() == ["otaUpdateAvailable"]


def test_a_device_already_announced_is_not_announced_again(plugin, make_device,
                                                          events):
    dev = _dev(plugin, make_device, state="available")
    dev.states["updateAvailable"] = True
    plugin._process_update_object(dev, _update("available"))
    assert events() == []


@pytest.mark.parametrize("when", ["now", "next", "auto"])
def test_the_action_refuses_a_device_with_no_versions(plugin, make_device,
                                                     make_action, sent, clock,
                                                     logs, when):
    dev = _dev(plugin, make_device, installed="", latest="")
    plugin.action_update_firmware(make_action(props={"when": when}), dev)
    assert sent == []
    warned = [m for m in logs.at("WARNING") if "Porch Light" in m]
    assert len(warned) == 1 and "no firmware version" in warned[0]
    assert warned[0].isascii()


def test_the_report_lists_a_device_with_no_versions_as_unable(plugin, make_device,
                                                             logs):
    _dev(plugin, make_device, installed="", latest="")
    plugin.report_firmware_status()
    assert [m for m in logs.at("WARNING") if "Porch Light" in m] == []
    assert any("Porch Light" in m and "no firmware version" in m
               for m in logs.at("INFO"))
    assert any("0 with one available" in m for m in logs.at("INFO"))


# ── 96: replies the plugin cannot tie to a device ────────────────────────────

def test_a_failed_reply_for_a_device_not_known_fires_nothing(plugin, make_device,
                                                            events, logs):
    _dev(plugin, make_device)
    _reply(plugin, "update", "error", transaction="frontend-7",
           error="Device 'Garden Thing' does not exist")
    assert events() == []
    assert not any(m.startswith("frontend-7") for m in logs.event_messages)


def test_a_reply_naming_the_device_is_tied_to_it(plugin, make_device, events,
                                                monkeypatch):
    _dev(plugin, make_device)
    fired = []
    real = plugin._fire_event
    monkeypatch.setattr(plugin, "_fire_event", lambda event, prefix, name, **kw:
                        fired.append((event, name)) or real(event, prefix, name, **kw))
    _reply(plugin, "update", "error", data={"id": "Porch"}, error="Timeout")
    assert fired == [("otaUpdateFailed", "Porch Light")]


def test_a_finished_update_named_by_its_name_is_said_once(plugin, make_device,
                                                         events, logs):
    """An update started from zigbee2mqtt's own page: the reply names the
    device, the state route knows its id, and the two are one update."""
    dev = _dev(plugin, make_device, state="updating")
    _reply(plugin, "update", "ok", data={"id": "Porch", "from": {}, "to": {
        "software_build_id": "1.2.3"}})
    plugin._process_update_object(dev, _update("idle", installed=101))
    assert len([m for m in logs.event_messages
                if "firmware update finished" in m]) == 1


# ── 155: when an update installs ─────────────────────────────────────────────

@pytest.mark.parametrize("power, has_battery, expected", [
    ("Battery", False, "schedule"),
    ("Mains (single phase)", False, "update"),
    ("Mains (single phase)", True, "schedule"),   # a cell, whatever it says
    (None, False, "schedule"),                    # unknown: the safe choice
])
def test_auto_installs_now_only_on_a_mains_device(plugin, make_device, make_action,
                                                 sent, clock, power, has_battery,
                                                 expected):
    dev = _dev(plugin, make_device, power=power, has_battery=has_battery)
    plugin.action_update_firmware(make_action(props={"when": "auto"}), dev)
    assert sent == [(f"{OTA}/{expected}", {"id": IEEE, "transaction": IEEE})]


def test_the_menu_with_no_choice_given_picks_for_the_device(plugin, make_device,
                                                           sent, clock):
    dev = _dev(plugin, make_device, power="Battery")
    plugin.menu_update_firmware({"targetDevice": str(dev.id)})
    assert sent == [(f"{OTA}/schedule", {"id": IEEE, "transaction": IEEE})]


def test_an_action_saved_with_no_choice_still_installs_now(plugin, make_device,
                                                          make_action, sent, clock):
    """An action saved before 2.16.0 has no "when": it always meant now."""
    dev = _dev(plugin, make_device, power="Battery")
    plugin.action_update_firmware(make_action(props={}), dev)
    assert sent == [(f"{OTA}/update", {"id": IEEE, "transaction": IEEE})]


def _when_field(root, tag, item_id):
    item = next(e for e in root.iter(tag) if e.get("id") == item_id)
    field = next(f for f in item.iter("Field") if f.get("id") == "when")
    return field.get("defaultValue"), [o.get("value") for o in field.iter("Option")]


@pytest.mark.parametrize("xml_file, tag, item_id", [
    ("Actions.xml", "Action", "updateFirmware"),
    ("MenuItems.xml", "MenuItem", "updateFirmwareMenu"),
])
def test_install_defaults_to_choosing_by_the_device(xml_file, tag, item_id):
    root = ET.parse(SERVER_PLUGIN / xml_file).getroot()
    default, options = _when_field(root, tag, item_id)
    assert default == "auto"
    assert set(options) == {"auto", "now", "next"}


# ── 164: where the action is filed ───────────────────────────────────────────

def test_update_firmware_is_not_filed_with_the_everyday_device_actions():
    root = ET.parse(SERVER_PLUGIN / "Actions.xml").getroot()
    action = next(a for a in root.iter("Action") if a.get("id") == "updateFirmware")
    assert action.get("uiPath") is None
    assert action.get("deviceFilter"), "the device list stays"
