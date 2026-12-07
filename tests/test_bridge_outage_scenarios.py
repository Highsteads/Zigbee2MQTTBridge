#! /usr/bin/env python
# -*- coding: utf-8 -*-
# Filename:    test_bridge_outage_scenarios.py
# Description: The outage stories, driven end to end through the real paho
#              callbacks, the message queue, the drain loop and the link check,
#              on a fake clock with a fake broker that keeps retained messages:
#                * a broker restart with both zigbee2mqtt instances alive;
#                * a broker restart while the garage zigbee2mqtt stays dead;
#                * a plugin start while one zigbee2mqtt is dead (or alive but
#                  quiet, or dead with "bridge down" left by the last run).
#              Each one counts the Event Log lines: an outage gives a few lines
#              (down, and back), never one per device.
#              Deep review 07-12-2026, findings 1, 2, 43, 45, 51 and 57: a
#              retained message is history, not proof that its publisher is
#              alive.
# Author:      CliveS & Claude Opus 5.5
# Date:        07-12-2026
# Version:     1.0

import json
import time

import pytest

import z2m_link_health
from conftest import FakeReasonCode
from z2m_constants import LINK_DOWN_GRACE

HOUSE  = "zigbee2mqtt"
GARAGE = "zigbee2mqtt_garage"
LINK   = z2m_link_health.LINK_ERROR

RC_OK      = FakeReasonCode(0, "Success", False)
RC_DROPPED = FakeReasonCode(7, "Unspecified error", True)


class _Clock:
    """time.time() for every plugin module, moved by the test alone."""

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
    """paho stand-in. A publish goes to the fake broker, which echoes it back
    (the plugin subscribes to prefix/#) and lets a live zigbee2mqtt answer."""

    def __init__(self, world):
        self.world     = world
        self.published = []

    def publish(self, topic, payload, qos=0):
        self.published.append(topic)
        self.world.on_publish(topic)
        return type("_Info", (), {"rc": 0})()

    def subscribe(self, topic, qos=0):
        pass

    def loop_stop(self):
        pass

    def disconnect(self):
        pass


class World:
    """Two zigbee2mqtt instances, a broker that keeps retained messages, and
    the plugin under test."""

    def __init__(self, plugin, make_device, clock, monkeypatch):
        self.plugin   = plugin
        self.clock    = clock
        self.alive    = {HOUSE: True, GARAGE: True}
        self.chatty   = {HOUSE: True, GARAGE: True}
        self.retained = {}
        self.client   = _Client(self)
        self.asked    = []
        self.events   = []
        plugin.pluginPrefs["mqtt_garage_topic_prefix"] = GARAGE
        plugin._subscribed_prefixes = (HOUSE, GARAGE)
        monkeypatch.setattr(plugin, "_schedule_state_request",
                            lambda dev_id, fname, type_id, prefix, **k:
                            self.asked.append((prefix, fname)))
        monkeypatch.setattr(plugin, "_fire_event",
                            lambda event_id, prefix, *a, **k:
                            self.events.append((event_id, prefix)))

        def dev(dev_id, name, type_id, prefix, power):
            return make_device(dev_id, name, type_id,
                               pluginProps={"friendly_name": name,
                                            "mqtt_prefix": prefix,
                                            "ieee_address": f"0x00124b00dead{dev_id:04x}",
                                            "power_source": power},
                               states={"availability": "online"})

        self.devices = {
            "lamp": dev(9801, "Hall Lamp", "z2mLight", HOUSE, "Mains (single phase)"),
            "leak": dev(9802, "Utility Leak", "z2mWaterLeakSensor", HOUSE, "Battery"),
            "shed": dev(9803, "Shed Door", "z2mContactSensor", GARAGE, "Battery"),
            "plug": dev(9804, "Garage Plug", "z2mRelay", GARAGE, "Mains (single phase)"),
        }
        coord_states = {"status": "", "mqttConnected": False, "lastUpdate": "",
                        "offlineDevices": 0, "offlineDeviceNames": "",
                        "availabilityTracking": "", "batteryOfflineAfter": ""}
        self.coords = {
            HOUSE:  make_device(9805, "House Bridge", "z2mCoordinator",
                                pluginProps={"mqtt_prefix": HOUSE},
                                states=dict(coord_states)),
            GARAGE: make_device(9806, "Garage Bridge", "z2mCoordinator",
                                pluginProps={"mqtt_prefix": GARAGE},
                                states=dict(coord_states)),
        }
        for prefix in (HOUSE, GARAGE):
            self.retained[f"{prefix}/bridge/state"] = {"state": "online"}
            self.retained[f"{prefix}/bridge/info"] = {
                "version": "2.6.0", "config": {"availability": {"enabled": True}}}
            self.retained[f"{prefix}/bridge/devices"] = []
        for d in self.devices.values():
            self.retained[f"{d.pluginProps['mqtt_prefix']}/{d.name}/availability"] = \
                {"state": "online"}

    # -- the fake broker ------------------------------------------------------

    def _deliver(self, topic, payload, retain):
        self.plugin._on_mqtt_message(None, None, _Msg(topic, payload, retain))

    def on_publish(self, topic):
        self._deliver(topic, {}, retain=False)          # our own echo
        for prefix in (HOUSE, GARAGE):
            if topic == f"{prefix}/bridge/request/health_check" and self.alive[prefix]:
                self._deliver(f"{prefix}/bridge/response/health_check",
                              {"status": "ok", "data": {"healthy": True}}, retain=False)

    def z2m_publishes(self, prefix, tail, payload, retain=False):
        topic = f"{prefix}/{tail}"
        if retain:
            self.retained[topic] = payload
        if self.plugin.mqtt_connected:
            self._deliver(topic, payload, retain=False)  # live: retain flag 0

    # -- what happens ---------------------------------------------------------

    def start_devices(self):
        for d in list(self.coords.values()) + list(self.devices.values()):
            self.plugin.deviceStartComm(d)

    def connect(self):
        """The plugin (re)connects; the broker replays what it kept."""
        self.plugin.mqtt_client = self.client
        self.plugin._on_mqtt_connect(self.client, None, None, RC_OK)
        for topic, payload in list(self.retained.items()):
            self._deliver(topic, payload, retain=True)
        self.plugin._drain_queue()

    def broker_goes_down(self):
        self.plugin._on_mqtt_disconnect(self.client, None, None, RC_DROPPED)
        self.plugin._drain_queue()

    def z2m_reconnects(self, prefix):
        self.alive[prefix] = self.chatty[prefix] = True
        self.z2m_publishes(prefix, "bridge/state", {"state": "online"}, retain=True)
        self.z2m_publishes(prefix, "bridge/devices", [], retain=True)

    def run(self, seconds, step=5):
        """Let time pass; a chatty live bridge has a device report each minute."""
        end = self.clock.now + seconds
        while self.clock.now < end:
            self.clock.now += step
            if int(self.clock.now) % 60 == 0:
                for prefix, name in ((HOUSE, "Hall Lamp"), (GARAGE, "Garage Plug")):
                    if self.alive[prefix] and self.chatty[prefix]:
                        self.z2m_publishes(prefix, name, {"state": "ON"})
            self.plugin._drain_queue()

    # -- reading the result ---------------------------------------------------

    def errors(self, *keys):
        return {k: self.devices[k].errorState for k in keys}


@pytest.fixture
def clock(monkeypatch):
    c = _Clock()
    monkeypatch.setattr(time, "time", c)
    return c


@pytest.fixture
def world(plugin, make_device, clock, monkeypatch):
    w = World(plugin, make_device, clock, monkeypatch)
    w.start_devices()
    w.connect()
    w.run(120)
    return w


def _lines(logs, needle, level=None):
    rows = logs.event if level is None else [r for r in logs.event if r[0] == level]
    return [m for _lvl, m in rows if needle in m]


def _no_errors(logs):
    assert not logs.at("ERROR"), logs.at("ERROR")


# ── a broker restart with both bridges alive ────────────────────────────────

def test_a_short_broker_restart_marks_nothing(world, logs):
    logs.event.clear()
    world.broker_goes_down()
    world.run(30)
    world.connect()
    world.z2m_reconnects(HOUSE)
    world.z2m_reconnects(GARAGE)
    world.run(300)
    assert world.errors("lamp", "leak", "shed", "plug") == \
        {"lamp": "", "leak": "", "shed": "", "plug": ""}
    assert len(logs.at("WARNING")) == 1, logs.event        # the disconnect itself
    assert not _lines(logs, "Cannot hear")
    assert not _lines(logs, "not answering")
    _no_errors(logs)


def test_a_long_broker_outage_gives_one_line_per_bridge_each_way(world, logs):
    logs.event.clear()
    world.broker_goes_down()
    world.run(LINK_DOWN_GRACE + 60)
    assert set(world.errors("lamp", "leak", "shed", "plug").values()) == {LINK}
    world.connect()
    world.run(5)
    world.z2m_reconnects(HOUSE)
    world.z2m_reconnects(GARAGE)
    world.run(120)
    assert world.errors("lamp", "leak", "shed", "plug") == \
        {"lamp": "", "leak": "", "shed": "", "plug": ""}
    assert len(_lines(logs, "Cannot hear", "WARNING")) == 2
    assert len(_lines(logs, "reachable again")) == 2
    assert all("lifted from 2 device(s)" in m for m in _lines(logs, "reachable again"))
    assert not _lines(logs, "back online"), "one line per bridge, not one per device"
    # The broker connection's own end is said once too (findings 49, 142).
    assert len(_lines(logs, "working again", "INFO")) == 1
    assert len(logs.event) == 6, logs.event   # disconnect, 2 down, its end, 2 back
    _no_errors(logs)


def test_the_retained_replay_alone_lifts_no_mark(world, logs):
    """Reconnected, both bridges' retained 'online' replayed, nothing live yet."""
    world.broker_goes_down()
    world.run(LINK_DOWN_GRACE + 60)
    world.alive[HOUSE] = world.alive[GARAGE] = False      # nothing answers yet
    world.chatty[HOUSE] = world.chatty[GARAGE] = False
    world.connect()
    world.run(20)
    assert set(world.errors("lamp", "leak", "shed", "plug").values()) == {LINK}


# ── a broker restart while the garage zigbee2mqtt stays dead ────────────────

def test_a_garage_that_never_comes_back_is_found_and_marked(world, logs):
    logs.event.clear()
    world.broker_goes_down()
    world.alive[GARAGE] = world.chatty[GARAGE] = False    # died with the broker: no will
    world.run(30)
    world.connect()                                       # stale retained 'online'
    world.z2m_reconnects(HOUSE)
    world.run(90)                                         # two checks (P1-N1)
    assert world.coords[GARAGE].states["status"] == "not answering"
    assert ("bridgeOffline", GARAGE) in world.events
    world.run(LINK_DOWN_GRACE)
    assert world.errors("shed", "plug") == {"shed": LINK, "plug": LINK}
    assert world.errors("lamp", "leak") == {"lamp": "", "leak": ""}
    assert world.coords[HOUSE].states["status"] == "online"
    assert len(_lines(logs, "not answering", "WARNING")) == 1
    assert len(_lines(logs, "Cannot hear", "WARNING")) == 1
    assert len(logs.at("WARNING")) == 3, logs.event       # disconnect, not answering, down
    world.run(600)
    assert len(logs.at("WARNING")) == 3, "and nothing more while it stays dead"
    _no_errors(logs)


def test_a_long_outage_keeps_the_dead_garage_marked(world, logs):
    world.broker_goes_down()
    world.alive[GARAGE] = world.chatty[GARAGE] = False
    world.run(LINK_DOWN_GRACE + 60)
    logs.event.clear()
    world.connect()
    world.z2m_reconnects(HOUSE)
    world.run(120)
    assert world.errors("lamp", "leak") == {"lamp": "", "leak": ""}
    assert world.errors("shed", "plug") == {"shed": LINK, "plug": LINK}
    assert not [e for e in world.devices["shed"].error_writes[-3:] if e is None], \
        "the mark was never lifted, not even for a moment"
    assert not _lines(logs, "back online")
    assert len(_lines(logs, "reachable again")) == 1      # the house only
    assert len(_lines(logs, "not answering", "WARNING")) == 1
    _no_errors(logs)


def test_the_garage_coming_back_is_said_once_and_asked_for_state(world, logs):
    world.broker_goes_down()
    world.alive[GARAGE] = world.chatty[GARAGE] = False
    world.run(30)
    world.connect()
    world.z2m_reconnects(HOUSE)
    world.run(LINK_DOWN_GRACE + 60)
    assert world.errors("shed", "plug") == {"shed": LINK, "plug": LINK}
    logs.event.clear()
    world.asked.clear()
    world.z2m_reconnects(GARAGE)
    world.run(60)
    assert world.errors("shed", "plug") == {"shed": "", "plug": ""}
    assert world.coords[GARAGE].states["status"] == "online"
    assert ("bridgeOnline", GARAGE) in world.events
    assert len(_lines(logs, "came back online")) == 1
    assert len(_lines(logs, "reachable again")) == 1
    assert len(logs.event) == 2, logs.event
    assert (GARAGE, "Garage Plug") in world.asked, "finding 136: mains devices are asked"
    assert (GARAGE, "Shed Door") not in world.asked, "a battery device is asleep"
    assert not [a for a in world.asked if a[0] == HOUSE]
    _no_errors(logs)


def test_a_garage_that_reconnects_late_after_a_broker_restart_is_never_called_dead(
        world, logs):
    """P1-N1: the broker restarts and the garage zigbee2mqtt takes 45 s to get
    back onto it, longer than one health check's wait."""
    logs.event.clear()
    world.broker_goes_down()
    world.alive[GARAGE] = world.chatty[GARAGE] = False    # not on the broker yet
    world.run(30)
    world.connect()                                       # stale retained 'online'
    world.z2m_reconnects(HOUSE)
    world.run(45)
    world.z2m_reconnects(GARAGE)
    world.run(LINK_DOWN_GRACE + 60)
    assert world.coords[GARAGE].states["status"] == "online"
    assert ("bridgeOffline", GARAGE) not in world.events
    assert ("bridgeOnline", GARAGE) not in world.events
    assert not _lines(logs, "not answering")
    assert world.errors("lamp", "leak", "shed", "plug") == \
        {"lamp": "", "leak": "", "shed": "", "plug": ""}
    assert len(logs.at("WARNING")) == 1, logs.event       # the disconnect itself
    _no_errors(logs)


# ── a plugin start while one zigbee2mqtt is dead ────────────────────────────

@pytest.fixture
def cold(plugin, make_device, clock, monkeypatch):
    """The world before the plugin has started anything."""
    return World(plugin, make_device, clock, monkeypatch)


def test_start_with_the_garage_reported_offline(cold, logs):
    cold.alive[GARAGE] = cold.chatty[GARAGE] = False
    cold.retained[f"{GARAGE}/bridge/state"] = {"state": "offline"}   # its will
    cold.start_devices()
    cold.connect()
    cold.run(LINK_DOWN_GRACE + 30)
    assert cold.errors("shed", "plug") == {"shed": LINK, "plug": LINK}
    assert cold.errors("lamp", "leak") == {"lamp": "", "leak": ""}
    assert cold.coords[GARAGE].states["status"] == "offline"
    assert len(logs.at("WARNING")) == 1, logs.event
    assert _lines(logs, "Cannot hear", "WARNING")
    _no_errors(logs)


def test_start_with_the_garage_dead_behind_a_stale_online(cold, logs):
    """Its last will never ran, so the broker still holds 'online' for it."""
    cold.alive[GARAGE] = cold.chatty[GARAGE] = False
    cold.start_devices()
    cold.connect()
    cold.run(60)
    assert cold.coords[GARAGE].states["status"] == "not answering"
    assert ("bridgeOffline", GARAGE) not in cold.events, \
        "where a bridge stands at start is a starting point, not a change"
    cold.run(LINK_DOWN_GRACE)
    assert cold.errors("shed", "plug") == {"shed": LINK, "plug": LINK}
    assert cold.errors("lamp", "leak") == {"lamp": "", "leak": ""}
    assert cold.coords[HOUSE].states["status"] == "online"
    assert len(logs.at("WARNING")) == 1, logs.event     # the 'Cannot hear' line
    assert _lines(logs, "Cannot hear", "WARNING")
    assert "does not answer" in _lines(logs, "Cannot hear")[0]
    _no_errors(logs)


def test_start_with_the_garage_alive_but_quiet(cold, logs):
    cold.chatty[GARAGE] = False                         # answers a health check only
    cold.start_devices()
    cold.connect()
    cold.run(LINK_DOWN_GRACE + 600)
    assert cold.errors("lamp", "leak", "shed", "plug") == \
        {"lamp": "", "leak": "", "shed": "", "plug": ""}
    assert cold.coords[GARAGE].states["status"] == "online"
    assert not logs.at("WARNING"), logs.event
    _no_errors(logs)


def test_start_mid_outage_keeps_the_marks_left_by_the_last_run(cold, logs):
    """Restarted during a garage outage: the marks stay, never flapping clear."""
    cold.alive[GARAGE] = cold.chatty[GARAGE] = False
    for key in ("shed", "plug", "lamp"):
        cold.devices[key].setErrorStateOnServer(LINK)
        cold.devices[key].error_writes.clear()
    cold.start_devices()
    cold.connect()
    cold.run(LINK_DOWN_GRACE + 60)
    assert cold.errors("shed", "plug") == {"shed": LINK, "plug": LINK}
    for key in ("shed", "plug"):
        assert None not in cold.devices[key].error_writes, \
            f"{key}: the leftover was cleared and set again"
    assert cold.errors("lamp") == {"lamp": ""}, "the house is heard, so its leftover goes"
    assert logs.activity_has("left over")
    _no_errors(logs)


def test_start_with_both_alive_lifts_every_leftover(cold, logs):
    for key in ("shed", "plug", "lamp", "leak"):
        cold.devices[key].setErrorStateOnServer(LINK)
    cold.start_devices()
    cold.connect()
    cold.run(60)
    assert cold.errors("lamp", "leak", "shed", "plug") == \
        {"lamp": "", "leak": "", "shed": "", "plug": ""}
    assert not logs.at("WARNING"), logs.event
    _no_errors(logs)
