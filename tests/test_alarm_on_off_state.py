#! /usr/bin/env python
# -*- coding: utf-8 -*-
# Filename:    test_alarm_on_off_state.py
# Description: The generic sensor's on/off state is what an alarm trigger and
#              HomeKit read. Any alarm that is set holds it on: smoke, carbon
#              monoxide, gas or a water leak. Before, the first alarm key met
#              decided alone (smoke false beside water_leak true read "OK"),
#              and gas and carbon monoxide never reached it.
# Author:      CliveS & Claude Fable 5.2
# Date:        07-12-2026

import pytest

HOUSE = "zigbee2mqtt"


@pytest.fixture(autouse=True)
def _quiet(plugin, monkeypatch):
    monkeypatch.setattr(plugin, "_check_setting_drift", lambda *a, **k: None)
    monkeypatch.setattr(plugin, "_mqtt_liveness_check", lambda *a, **k: None)


def _sensor(plugin, make_device, type_id="z2mSensor", states=None):
    dev = make_device(8401, "Alarm", type_id,
                      pluginProps={"friendly_name": "Alarm", "mqtt_prefix": HOUSE,
                                   "ieee_address": "0x00124b00dead8401"},
                      states=dict(states or {}))
    plugin.friendly_name_map[(HOUSE, "Alarm")] = dev.id
    return dev


def _send(plugin, payload):
    plugin.msg_queue.put((f"{HOUSE}/Alarm", payload, False))
    plugin._drain_queue()


def _on_off(dev):
    return [(v, ui) for k, v, ui in dev.state_writes if k == "onOffState"]


@pytest.mark.parametrize("payload, label", [
    ({"gas": True}, "Gas!"),
    ({"carbon_monoxide": True}, "CO!"),
    ({"smoke": False, "carbon_monoxide": True}, "CO!"),
    ({"smoke": False, "water_leak": True}, "Leak!"),
    ({"smoke": True, "water_leak": True}, "Smoke! Leak!"),
    ({"smoke": True, "carbon_monoxide": True, "gas": True}, "Smoke! CO! Gas!"),
    ({"carbon_monoxide": "true"}, "CO!"),
])
def test_any_alarm_that_is_set_holds_the_state_on(plugin, make_device, payload, label):
    dev = _sensor(plugin, make_device)
    _send(plugin, payload)
    assert _on_off(dev) == [(True, label)]


@pytest.mark.parametrize("payload", [
    {"smoke": False}, {"gas": False}, {"carbon_monoxide": False},
    {"smoke": False, "water_leak": False, "gas": False, "carbon_monoxide": False},
])
def test_every_alarm_clear_reads_ok(plugin, make_device, payload):
    dev = _sensor(plugin, make_device)
    _send(plugin, payload)
    assert _on_off(dev) == [(False, "OK")]


def test_gas_and_co_keep_states_of_their_own(plugin, make_device):
    """A trigger on the reading itself still works: both stay dynamic states."""
    dev = _sensor(plugin, make_device)
    _send(plugin, {"gas": True, "carbon_monoxide": False})
    assert dev.states["gas"] is True and dev.states["carbonMonoxide"] is False


def test_one_reading_clearing_does_not_cancel_anothers_alarm(plugin, make_device):
    dev = _sensor(plugin, make_device)
    _send(plugin, {"smoke": False, "water_leak": True})
    _send(plugin, {"smoke": False})                 # says nothing of the leak
    assert dev.states["onOffState"] is True and _on_off(dev)[-1] == (True, "Leak!")
    _send(plugin, {"carbon_monoxide": True})
    _send(plugin, {"water_leak": False})            # says nothing of the CO
    assert _on_off(dev)[-1] == (True, "CO!")
    _send(plugin, {"carbon_monoxide": False})
    assert _on_off(dev)[-1] == (False, "OK")


def test_a_standing_alarm_is_not_cleared_by_motion_or_contact(plugin, make_device):
    dev = _sensor(plugin, make_device, states={"smoke": True})
    _send(plugin, {"occupancy": False, "contact": True})
    assert _on_off(dev) == [(True, "Smoke!")]


@pytest.mark.parametrize("payload", [
    {"gas": 350}, {"carbon_monoxide": 12.5}, {"gas": None}, {"carbon_monoxide": ""},
    {"gas": {"ppm": 3}},
])
def test_a_number_or_nothing_under_an_alarm_name_is_not_an_alarm(plugin, make_device,
                                                                 payload):
    """A figure is a concentration, and an empty value is unknown: neither
    sets the alarm, and neither reads as all clear."""
    dev = _sensor(plugin, make_device)
    _send(plugin, payload)
    assert _on_off(dev) == []


def test_with_no_alarm_reading_motion_and_contact_still_decide(plugin, make_device):
    dev = _sensor(plugin, make_device)
    _send(plugin, {"occupancy": True})
    assert _on_off(dev)[-1] == (True, "Detected")
    _send(plugin, {"contact": False})
    assert _on_off(dev)[-1] == (True, "Open")


@pytest.mark.parametrize("key, word, state", [
    ("gas", "gas", "gas"), ("carbon_monoxide", "carbon monoxide", "carbonMonoxide"),
    ("smoke", "smoke", "smoke"),
])
def test_an_alarm_on_a_type_that_cannot_show_it_is_an_error_every_time(
        plugin, make_device, logs, key, word, state):
    _sensor(plugin, make_device, type_id="z2mTemperatureSensor")
    _send(plugin, {key: True, "temperature": 20})
    _send(plugin, {key: True, "temperature": 20})
    errors = [m for m in logs.at("ERROR") if f"reports {word}" in m]
    assert len(errors) == 2 and f"'{state}' state" in errors[0]
    _send(plugin, {key: False, "temperature": 20})
    assert len([m for m in logs.at("ERROR") if f"reports {word}" in m]) == 2
