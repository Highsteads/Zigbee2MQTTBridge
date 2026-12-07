#! /usr/bin/env python
# -*- coding: utf-8 -*-
# Filename:    test_link_bookkeeping_threads.py
# Description: The link-mark and offline bookkeeping is touched from two
#              threads: the message thread (availability, the link check) and
#              Indigo's callback thread (deviceStartComm, deviceStopComm). A
#              dict iterated on one while the other adds or removes a key raises
#              RuntimeError, and in deviceStopComm that aborted the method
#              before the device's routes were dropped (deep review 07-12-2026,
#              findings 63 and 157). Every touch now holds maps_lock; these
#              tests swap the containers for ones that note any touch made
#              without it.
# Author:      CliveS & Claude Opus 5.5
# Date:        07-12-2026
# Version:     1.0

import json
import time

import pytest

from z2m_constants import LINK_DOWN_GRACE

HOUSE  = "zigbee2mqtt"
GARAGE = "garage"


class _Watch:
    """Shared note of every unlocked touch, with where it happened."""

    def __init__(self, lock):
        self.lock     = lock
        self.unlocked = []

    def check(self, what):
        if not self.lock._is_owned():
            self.unlocked.append(what)


class _GuardedDict(dict):
    def __init__(self, watch, name, *args):
        super().__init__(*args)
        self._watch, self._name = watch, name

    def _touch(self, op):
        self._watch.check(f"{self._name}.{op}")

    def __getitem__(self, k):
        self._touch("getitem")
        return super().__getitem__(k)

    def __setitem__(self, k, v):
        self._touch("setitem")
        super().__setitem__(k, v)

    def __delitem__(self, k):
        self._touch("delitem")
        super().__delitem__(k)

    def __contains__(self, k):
        self._touch("contains")
        return super().__contains__(k)

    def __iter__(self):
        self._touch("iter")
        return super().__iter__()

    def get(self, k, default=None):
        self._touch("get")
        return super().get(k, default)

    def pop(self, k, *default):
        self._touch("pop")
        return super().pop(k, *default)

    def setdefault(self, k, default=None):
        self._touch("setdefault")
        return super().setdefault(k, default)

    def items(self):
        self._touch("items")
        return super().items()

    def keys(self):
        self._touch("keys")
        return super().keys()

    def values(self):
        self._touch("values")
        return super().values()


class _GuardedSet(set):
    def __init__(self, watch, name, *args):
        super().__init__(*args)
        self._watch, self._name = watch, name

    def _touch(self, op):
        self._watch.check(f"{self._name}.{op}")

    def add(self, v):
        self._touch("add")
        super().add(v)

    def discard(self, v):
        self._touch("discard")
        super().discard(v)

    def __contains__(self, v):
        self._touch("contains")
        return super().__contains__(v)

    def __iter__(self):
        self._touch("iter")
        return super().__iter__()

    def __len__(self):
        self._touch("len")
        return super().__len__()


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
def watched(plugin, make_device, clock, monkeypatch):
    monkeypatch.setattr(plugin, "_schedule_state_request", lambda *a, **k: None)
    monkeypatch.setattr(plugin, "_fire_event", lambda *a, **k: None)
    plugin.pluginPrefs["mqtt_garage_topic_prefix"] = GARAGE
    watch = _Watch(plugin.maps_lock)
    plugin._link_marked         = _GuardedDict(watch, "_link_marked")
    plugin._link_down_announced = _GuardedSet(watch, "_link_down_announced")
    plugin._offline_by_prefix   = _GuardedDict(
        watch, "_offline_by_prefix",
        {HOUSE: _GuardedSet(watch, "offline[house]"),
         GARAGE: _GuardedSet(watch, "offline[garage]")})
    devs = []
    for dev_id, name, prefix in ((9901, "Leak", HOUSE), (9902, "Shed", GARAGE)):
        dev = make_device(dev_id, name, "z2mContactSensor",
                          pluginProps={"friendly_name": name, "mqtt_prefix": prefix},
                          states={"availability": "online"})
        plugin.deviceStartComm(dev)
        devs.append(dev)
    plugin.mqtt_client    = _Client(plugin)
    plugin.mqtt_connected = True
    plugin._process_message("__connected__",
                            {"subscribed": [f"{HOUSE}/#", f"{GARAGE}/#"]})
    return watch, devs


def _send(plugin, topic, payload, retain=False):
    plugin._on_mqtt_message(None, None, _Msg(topic, payload, retain))
    plugin._drain_queue()


def _check(plugin, clock, advance=0.0):
    clock.now += advance
    plugin._last_link_check = 0.0
    plugin._check_link_health()


def test_marking_and_lifting_hold_the_lock(plugin, watched, clock):
    watch, (leak, shed) = watched
    plugin.mqtt_connected = False
    _check(plugin, clock)
    _check(plugin, clock, LINK_DOWN_GRACE + 1)
    assert leak.errorState == "bridge down"
    clock.now += 5
    plugin.mqtt_connected = True
    plugin._process_message("__connected__",
                            {"subscribed": [f"{HOUSE}/#", f"{GARAGE}/#"]})
    _send(plugin, f"{HOUSE}/Leak", {"contact": True})
    _send(plugin, f"{GARAGE}/Shed", {"contact": True})
    _check(plugin, clock, 5)
    assert leak.errorState == "" and shed.errorState == ""
    assert watch.unlocked == []


def test_stopping_a_marked_device_holds_the_lock(plugin, watched, clock):
    watch, (leak, _shed) = watched
    plugin.mqtt_connected = False
    _check(plugin, clock)
    _check(plugin, clock, LINK_DOWN_GRACE + 1)
    watch.unlocked.clear()
    plugin.deviceStopComm(leak)
    plugin.deviceStartComm(leak)
    assert watch.unlocked == []


def test_offline_bookkeeping_holds_the_lock(plugin, watched):
    watch, (leak, shed) = watched
    _send(plugin, f"{HOUSE}/Leak/availability", {"state": "offline"})
    _send(plugin, f"{GARAGE}/Shed/availability", {"state": "offline"})
    plugin.deviceStopComm(shed)
    _send(plugin, f"{HOUSE}/Leak/availability", {"state": "online"})
    assert watch.unlocked == []
