#! /usr/bin/env python
# -*- coding: utf-8 -*-
# Filename:    test_button_press_is_live.py
# Description: A retained or replayed payload is never a button press (DESIGN
#              point 22): it must not move Press Count, Button Action or the
#              button number, and it must never turn a sensor into a button.
#              And a press is an event, not a state: the button's on/off state
#              is no longer set to "Pressed" and left there for ever.
# Author:      CliveS & Claude Fable 5.2
# Date:        07-12-2026

import indigo  # stub
import pytest
from indigo_stub import FakeTrigger

HOUSE = "zigbee2mqtt"


@pytest.fixture(autouse=True)
def _quiet(plugin, monkeypatch):
    monkeypatch.setattr(plugin, "_check_setting_drift", lambda *a, **k: None)
    monkeypatch.setattr(plugin, "_mqtt_liveness_check", lambda *a, **k: None)
    indigo.trigger.reset()


def _button(plugin, make_device, states=None):
    dev = make_device(8201, "Remote", "z2mButton",
                      pluginProps={"friendly_name": "Remote", "mqtt_prefix": HOUSE,
                                   "ieee_address": "0x00124b00dead8201"},
                      states=dict(states or {"pressCount": 7, "lastAction": "single",
                                             "lastButton": 0}))
    plugin.friendly_name_map[(HOUSE, "Remote")] = dev.id
    return dev


def _send(plugin, payload, retained):
    plugin.msg_queue.put((f"{HOUSE}/Remote", payload, retained))
    plugin._drain_queue()


def test_a_retained_press_moves_nothing_but_battery_and_link(plugin, make_device):
    dev = _button(plugin, make_device)
    trigger = FakeTrigger(1, "buttonPressed")
    trigger.pluginProps = {"deviceId": str(dev.id), "action": "any"}
    plugin.triggerStartProcessing(trigger)
    for _ in range(3):                    # a start, a reconnect, a re-subscribe
        _send(plugin, {"action": "2_double", "battery": 71, "linkquality": 88},
              retained=True)
    assert dev.states["pressCount"] == 7
    assert dev.states["lastAction"] == "single"
    assert dev.states["lastButton"] == 0
    assert "onOffState" not in dev.states
    assert dev.states["battery"] == 71 and dev.states["linkQuality"] == 88
    assert indigo.trigger.executed == []


def test_the_same_press_live_counts(plugin, make_device):
    dev = _button(plugin, make_device)
    _send(plugin, {"action": "2_double", "battery": 71}, retained=False)
    assert dev.states["pressCount"] == 8
    assert dev.states["lastAction"] == "double"
    assert dev.states["lastButton"] == 2


def test_a_press_no_longer_sets_the_on_off_state(plugin, make_device):
    """Nothing ever cleared it, so it read on for ever after the first press
    and a trigger on it ran once in the device's life."""
    dev = _button(plugin, make_device)
    for _ in range(2):
        _send(plugin, {"action": "single"}, retained=False)
    assert [w for w in dev.state_writes if w[0] == "onOffState"] == []


def test_one_left_on_by_an_earlier_version_goes_off_at_the_next_live_press(
        plugin, make_device):
    dev = _button(plugin, make_device,
                  states={"pressCount": 3, "onOffState": True})
    _send(plugin, {"action": "single"}, retained=True)
    assert dev.states["onOffState"] is True, "a replay changes nothing"
    _send(plugin, {"action": "single"}, retained=False)
    assert dev.states["onOffState"] is False
    assert [w for w in dev.state_writes if w[0] == "onOffState"] == [
        ("onOffState", False, "Idle")]
    _send(plugin, {"action": "single"}, retained=False)
    assert len([w for w in dev.state_writes if w[0] == "onOffState"]) == 1, \
        "put back once, then left alone"


def test_a_press_count_that_is_not_a_number_starts_again(plugin, make_device):
    dev = _button(plugin, make_device, states={"pressCount": ""})
    _send(plugin, {"action": "single"}, retained=False)
    assert dev.states["pressCount"] == 1
