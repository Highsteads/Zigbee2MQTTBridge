#! /usr/bin/env python
# -*- coding: utf-8 -*-
# Filename:    test_secondary_follows_parent_errors.py
# Description: A split-out (secondary) device follows its parent's error marks
#              (deep review 07-12-2026, findings 11 and 17). Secondaries are kept
#              out of MQTT routing on purpose, so neither the availability
#              handler nor the link check ever reached them: a dead presence
#              sensor's '[Temperature]' device kept its last reading with no
#              error, and HomeKit or a heating rule read it as live.
# Author:      CliveS & Claude Opus 5.5
# Date:        07-12-2026
# Version:     1.0

import json
import time

import indigo  # stub
import pytest

import z2m_link_health
from z2m_constants import LINK_DOWN_GRACE

HOUSE   = "zigbee2mqtt"
LINK    = z2m_link_health.LINK_ERROR
OFFLINE = z2m_link_health.OFFLINE_ERROR

EXPOSES = [
    {"property": "presence", "type": "binary", "access": 1},
    {"property": "temperature", "type": "numeric", "access": 1},
    {"property": "illuminance", "type": "numeric", "access": 1},
]


class _Clock:
    def __init__(self):
        self.now = 1_800_000_000.0

    def __call__(self):
        return self.now


class _Msg:
    def __init__(self, topic, payload, retain):
        self.topic   = topic
        self.payload = json.dumps(payload).encode("utf-8")
        self.retain  = retain


class _Client:
    def __init__(self, plugin):
        self.plugin = plugin

    def publish(self, topic, payload, qos=0):
        self.plugin._on_mqtt_message(None, None, _Msg(topic, {}, False))
        return type("_Info", (), {"rc": 0})()


@pytest.fixture
def clock(monkeypatch):
    c = _Clock()
    monkeypatch.setattr(time, "time", c)
    return c


@pytest.fixture
def sensor(plugin, make_device, clock, monkeypatch):
    """A presence sensor with temperature and illuminance split out."""
    monkeypatch.setattr(plugin, "_schedule_state_request", lambda *a, **k: None)
    monkeypatch.setattr(plugin, "_fire_event", lambda *a, **k: None)
    parent = make_device(9501, "Lounge Presence", "z2mOccupancySensor",
                         pluginProps={"friendly_name": "Lounge Presence",
                                      "ieee_address": "0x00124b00deadbe01",
                                      "mqtt_prefix": HOUSE},
                         states={"availability": "online"})
    plugin.bridge_devices["0x00124b00deadbe01"] = {
        "ieee_address": "0x00124b00deadbe01", "friendly_name": "Lounge Presence",
        "_mqtt_prefix": HOUSE, "definition": {"model": "PS-S04D", "exposes": EXPOSES},
    }
    plugin._sync_secondaries(parent, {"z2msec_temperature": "true",
                                      "z2msec_illuminance": "true"})
    parent = indigo.devices[parent.id]
    plugin.friendly_name_map[(HOUSE, "Lounge Presence")] = parent.id
    plugin.mqtt_client    = _Client(plugin)
    plugin.mqtt_connected = True
    plugin._process_message("__connected__", {"subscribed": [f"{HOUSE}/#"]})
    temp = indigo.devices[plugin._secondary_dev_id(parent, "temperature")]
    lux  = indigo.devices[plugin._secondary_dev_id(parent, "illuminance")]
    return {"parent": parent, "temp": temp, "lux": lux}


def _send(plugin, topic, payload, retain=False):
    plugin._on_mqtt_message(None, None, _Msg(topic, payload, retain))
    plugin._drain_queue()


def _check(plugin, clock, advance=0.0):
    clock.now += advance
    plugin._last_link_check = 0.0
    plugin._check_link_health()


def _errors(sensor):
    return {k: d.errorState for k, d in sensor.items()}


def test_offline_reaches_every_secondary(plugin, sensor):
    _send(plugin, f"{HOUSE}/Lounge Presence/availability", {"state": "offline"})
    assert _errors(sensor) == {"parent": OFFLINE, "temp": OFFLINE, "lux": OFFLINE}


def test_back_online_clears_them_all(plugin, sensor, logs):
    _send(plugin, f"{HOUSE}/Lounge Presence/availability", {"state": "offline"})
    _send(plugin, f"{HOUSE}/Lounge Presence/availability", {"state": "online"})
    assert _errors(sensor) == {"parent": "", "temp": "", "lux": ""}
    assert len([m for m in logs.event_messages if "back online" in m]) == 1, \
        "one line for the sensor, not one per split-out reading"


def test_a_reading_routed_while_offline_keeps_the_mark(plugin, sensor):
    """A cached or late report must not make a dead sensor's reading look live."""
    _send(plugin, f"{HOUSE}/Lounge Presence/availability", {"state": "offline"})
    _send(plugin, f"{HOUSE}/Lounge Presence", {"temperature": 21.4, "illuminance": 40})
    assert sensor["temp"].states["temperature"] == 21.4
    assert _errors(sensor) == {"parent": OFFLINE, "temp": OFFLINE, "lux": OFFLINE}


def test_bridge_down_reaches_the_secondaries_and_lifts_with_the_parent(plugin, sensor,
                                                                       clock):
    plugin.mqtt_connected = False
    _check(plugin, clock)
    _check(plugin, clock, LINK_DOWN_GRACE + 1)
    assert _errors(sensor) == {"parent": LINK, "temp": LINK, "lux": LINK}
    clock.now += 5
    plugin.mqtt_connected = True
    plugin._process_message("__connected__", {"subscribed": [f"{HOUSE}/#"]})
    _send(plugin, f"{HOUSE}/Lounge Presence", {"presence": False})
    _check(plugin, clock, 5)
    assert _errors(sensor) == {"parent": "", "temp": "", "lux": ""}


def test_a_secondary_cleared_mid_outage_is_marked_again(plugin, sensor, clock):
    """The link check judges every pass, the split-out devices included."""
    plugin.mqtt_connected = False
    _check(plugin, clock)
    _check(plugin, clock, LINK_DOWN_GRACE + 1)
    sensor["temp"].setErrorStateOnServer(None)
    _check(plugin, clock, 5)
    assert _errors(sensor) == {"parent": LINK, "temp": LINK, "lux": LINK}


def test_an_error_someone_else_set_on_a_secondary_is_left_alone(plugin, sensor):
    sensor["lux"].setErrorStateOnServer("something else")
    _send(plugin, f"{HOUSE}/Lounge Presence/availability", {"state": "offline"})
    _send(plugin, f"{HOUSE}/Lounge Presence/availability", {"state": "online"})
    assert sensor["lux"].errorState == "something else"
    assert sensor["temp"].errorState == ""


def test_a_deleted_secondary_is_skipped(plugin, sensor):
    del indigo.devices._by_id[sensor["lux"].id]
    _send(plugin, f"{HOUSE}/Lounge Presence/availability", {"state": "offline"})
    assert sensor["temp"].errorState == OFFLINE
