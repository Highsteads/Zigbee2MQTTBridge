#! /usr/bin/env python
# -*- coding: utf-8 -*-
# Filename:    test_white_temperature_exact.py
# Description: v2.27.0 - a white temperature set from Indigo reads back as the
#              Kelvin that was asked for, not 1-3 K off it after the round
#              trip through zigbee2mqtt's whole-number mireds. A change made
#              elsewhere still shows its own conversion.
# Author:      CliveS & Claude Opus 5.5
# Date:        16-12-2026
# Version:     1.0
"""zigbee2mqtt takes and reports a light's colour temperature in mireds
(1,000,000 / Kelvin), a whole number (color_temp, documented on every
colour-temperature light's device page). 2050 K is sent as 488 mireds, and
1,000,000 / 488 is 2049.18, so before 2.27.0 the light read 2049 K."""

import pytest

import indigo  # stub
from z2m_helpers import _kelvin_to_mireds, _mireds_to_kelvin

PREFIX = "zigbee2mqtt"


def _lamp(plugin, make_device, dev_id=2720, name="Desk Lamp"):
    dev = make_device(dev_id, name, "z2mLight",
                      pluginProps={"friendly_name": name, "mqtt_prefix": PREFIX,
                                   "has_color_temp": True, "has_brightness": True},
                      states={"onOffState": True, "brightnessLevel": 100})
    plugin.friendly_name_map[(PREFIX, name)] = dev.id
    return dev


@pytest.fixture
def sent(plugin, monkeypatch):
    out = []
    plugin.mqtt_connected = True
    monkeypatch.setattr(plugin, "_publish", lambda t, p: out.append((t, p)) or True)
    return out


def _set_by_indigo(plugin, make_action, dev, kelvin):
    plugin.actionControlDimmer(make_action(
        deviceAction=indigo.kDimmerRelayAction.SetColorLevels,
        actionValue={"whiteTemperature": kelvin}), dev)


def _echo(plugin, sent, name="Desk Lamp"):
    """zigbee2mqtt reports back the mireds it was sent."""
    plugin._process_device_state(name, {"color_temp": sent[-1][1]["color_temp"],
                                        "state": "ON"}, prefix=PREFIX)


def test_the_round_trip_was_off_before():
    """The problem this answers: most settings come back a few K off."""
    off = [k for k in range(2000, 6501, 50) if _mireds_to_kelvin(_kelvin_to_mireds(k)) != k]
    assert len(off) == 81
    assert _mireds_to_kelvin(_kelvin_to_mireds(2050)) == 2049


@pytest.mark.parametrize("kelvin", list(range(2000, 6501, 50)))
def test_every_setting_reads_back_exactly(plugin, make_device, make_action, sent, kelvin):
    dev = _lamp(plugin, make_device)
    _set_by_indigo(plugin, make_action, dev, kelvin)
    _echo(plugin, sent)
    assert dev.states["whiteTemperature"] == kelvin
    assert dev.states["colorTemp"] == kelvin
    assert dev.states["colorTemp.ui"] == f"{kelvin} K"


def test_the_set_color_temperature_action_reads_back_exactly(plugin, make_device,
                                                            make_action, sent):
    dev = _lamp(plugin, make_device)
    plugin.action_set_color_temperature(make_action(props={"kelvin": "2050"}), dev)
    assert sent[-1][1]["color_temp"] == 488
    _echo(plugin, sent)
    assert dev.states["whiteTemperature"] == 2050


def test_a_change_made_elsewhere_shows_its_own_conversion(plugin, make_device,
                                                         make_action, sent):
    dev = _lamp(plugin, make_device)
    _set_by_indigo(plugin, make_action, dev, 2050)
    _echo(plugin, sent)
    assert dev.states["whiteTemperature"] == 2050
    # The Hue app, a scene or a remote moves it to 371 mireds.
    plugin._process_device_state("Desk Lamp", {"color_temp": 371}, prefix=PREFIX)
    assert dev.states["whiteTemperature"] == _mireds_to_kelvin(371) == 2695


def test_a_report_before_any_command_shows_its_own_conversion(plugin, make_device):
    dev = _lamp(plugin, make_device)
    plugin._process_device_state("Desk Lamp", {"color_temp": 488}, prefix=PREFIX)
    assert dev.states["whiteTemperature"] == 2049


def test_a_report_part_way_through_a_fade_does_not_lose_the_setting(plugin, make_device,
                                                                   make_action, sent):
    dev = _lamp(plugin, make_device)
    _set_by_indigo(plugin, make_action, dev, 2050)
    plugin._process_device_state("Desk Lamp", {"color_temp": 400}, prefix=PREFIX)
    assert dev.states["whiteTemperature"] == 2500
    _echo(plugin, sent)
    assert dev.states["whiteTemperature"] == 2050


def test_each_light_keeps_its_own_setting(plugin, make_device, make_action, sent):
    one = _lamp(plugin, make_device)
    two = _lamp(plugin, make_device, dev_id=2721, name="Bed Lamp")
    _set_by_indigo(plugin, make_action, one, 2050)
    plugin._process_device_state("Bed Lamp", {"color_temp": 488}, prefix=PREFIX)
    assert two.states["whiteTemperature"] == 2049
    _echo(plugin, sent)
    assert one.states["whiteTemperature"] == 2050


def test_a_newer_setting_replaces_the_older(plugin, make_device, make_action, sent):
    dev = _lamp(plugin, make_device)
    _set_by_indigo(plugin, make_action, dev, 2050)
    _set_by_indigo(plugin, make_action, dev, 2750)
    plugin._process_device_state("Desk Lamp", {"color_temp": 488}, prefix=PREFIX)
    assert dev.states["whiteTemperature"] == 2049
    _echo(plugin, sent)
    assert dev.states["whiteTemperature"] == 2750


def test_a_command_that_did_not_go_is_not_remembered(plugin, make_device, make_action,
                                                     monkeypatch):
    dev = _lamp(plugin, make_device)
    monkeypatch.setattr(plugin, "_publish", lambda t, p: False)
    _set_by_indigo(plugin, make_action, dev, 2050)
    plugin._process_device_state("Desk Lamp", {"color_temp": 488}, prefix=PREFIX)
    assert dev.states["whiteTemperature"] == 2049


def test_the_first_channel_of_a_dimmer_reads_back_exactly(plugin, make_device,
                                                         make_action, sent):
    """A light that follows its first channel (2.26.0) is sent color_temp_l1
    and reports it under the same key."""
    dev = _lamp(plugin, make_device)
    plugin.bridge_devices["0xct"] = {
        "ieee_address": "0xct", "friendly_name": "Desk Lamp", "_mqtt_prefix": PREFIX,
        "definition": {"exposes": [{"type": "light", "endpoint": "l1", "features": [
            {"name": "state", "property": "state_l1", "type": "binary", "access": 7},
            {"name": "color_temp", "property": "color_temp_l1", "type": "numeric",
             "access": 7}]}]}}
    dev.pluginProps["ieee_address"] = "0xct"
    _set_by_indigo(plugin, make_action, dev, 2050)
    assert sent[-1][1] == {"color_temp_l1": 488, "state_l1": "ON"}
    plugin._process_device_state("Desk Lamp", {"color_temp_l1": 488}, prefix=PREFIX)
    assert dev.states["whiteTemperature"] == 2050


def test_a_set_color_temperature_that_did_not_go_is_not_remembered(plugin, make_device,
                                                                  make_action, monkeypatch):
    dev = _lamp(plugin, make_device)
    monkeypatch.setattr(plugin, "_publish", lambda t, p: False)
    plugin.action_set_color_temperature(make_action(props={"kelvin": "2050"}), dev)
    assert plugin._kelvin_sent == {}
    plugin._process_device_state("Desk Lamp", {"color_temp": 488}, prefix=PREFIX)
    assert dev.states["whiteTemperature"] == 2049
