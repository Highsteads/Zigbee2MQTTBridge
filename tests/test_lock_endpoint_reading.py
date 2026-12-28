#! /usr/bin/env python
# -*- coding: utf-8 -*-
# Filename:    test_lock_endpoint_reading.py
# Description: A lock is read from the same keys it is sent commands on. A lock
#              on an endpoint reports state_<endpoint> and
#              lock_state_<endpoint> (zigbee-herdsman-converters, e.lock() and
#              Base.withEndpoint), which used to be ignored. There is no Zigbee
#              lock in the house, so these are fakes: nothing here is proven on
#              hardware.
# Author:      CliveS & Claude Opus 5.6
# Date:        28-12-2026

import indigo  # stub
import pytest

PREFIX = "zigbee2mqtt"
IEEE = "0x00124b00deadbe31"
NAME = "Side Door"


def _entry(endpoint="", with_lock_state=True):
    tail = f"_{endpoint}" if endpoint else ""
    features = [{"name": "state", "property": f"state{tail}", "type": "binary",
                 "access": 7, "value_on": "LOCK", "value_off": "UNLOCK"}]
    if with_lock_state:
        features.append({"name": "lock_state", "property": f"lock_state{tail}",
                         "type": "enum", "access": 1,
                         "values": ["not_fully_locked", "locked", "unlocked"]})
    entry = {"type": "lock", "features": features}
    if endpoint:
        entry["endpoint"] = endpoint
    return entry


PLAIN = [_entry()]
LEFT = [_entry("left")]
TWO = [_entry("left"), _entry("right")]


def _lock(plugin, make_device, exposes, locked=None, type_id="z2mLock", dev_id=4501):
    states = {} if locked is None else {"onOffState": locked}
    dev = make_device(dev_id, NAME, type_id,
                      pluginProps={"friendly_name": NAME, "mqtt_prefix": PREFIX,
                                   "ieee_address": IEEE},
                      states=states)
    if locked is not None:
        dev.onState = locked
    plugin.friendly_name_map[(PREFIX, NAME)] = dev.id
    if exposes is not None:
        plugin.bridge_devices[IEEE] = {"ieee_address": IEEE, "friendly_name": NAME,
                                       "definition": {"exposes": exposes}}
    return dev


def _say(plugin, payload):
    plugin._process_device_state(NAME, payload, prefix=PREFIX)


def _writes(dev, key):
    return [v for k, v, _ in dev.state_writes if k == key]


# ── an ordinary lock: exactly as before ──────────────────────────────────────

@pytest.mark.parametrize("payload, locked, word", [
    ({"state": "LOCK"}, True, None),
    ({"state": "UNLOCK"}, False, None),
    ({"state": "LOCK", "lock_state": "locked"}, True, "locked"),
    ({"state": "LOCK", "lock_state": "not_fully_locked"}, False, "not_fully_locked"),
    ({"state": "UNLOCK", "lock_state": "locked"}, True, "locked"),
])
def test_a_plain_lock_reads_as_before(plugin, make_device, payload, locked, word):
    dev = _lock(plugin, make_device, PLAIN)
    _say(plugin, payload)
    assert _writes(dev, "onOffState") == [locked]
    assert _writes(dev, "lockState") == ([] if word is None else [word])


# ── a lock on an endpoint ────────────────────────────────────────────────────

def test_what_is_sent_to_an_endpoint_lock_is_read_back(plugin, make_device, make_action):
    sent = []
    plugin._publish = lambda topic, payload: sent.append(payload) or True
    dev = _lock(plugin, make_device, LEFT, locked=False)
    plugin.actionControlDevice(make_action(deviceAction=indigo.kDeviceAction.Lock), dev)
    assert sent == [{"state_left": "LOCK"}]
    _say(plugin, sent[0])
    assert dev.states["onOffState"] is True


def test_an_endpoint_locks_bolt_wins_over_its_command(plugin, make_device):
    dev = _lock(plugin, make_device, LEFT, locked=True)
    _say(plugin, {"state_left": "LOCK", "lock_state_left": "not_fully_locked"})
    assert dev.states["onOffState"] is False
    assert dev.states["lockState"] == "not_fully_locked"


def test_lock_state_is_found_beside_state_when_not_exposed(plugin, make_device):
    dev = _lock(plugin, make_device, [_entry("left", with_lock_state=False)])
    _say(plugin, {"lock_state_left": "locked"})
    assert dev.states["onOffState"] is True


@pytest.mark.parametrize("payload, locked", [
    ({"state": "LOCK"}, True),
    ({"state": "UNLOCK", "lock_state": "unlocked"}, False),
    # state_left is only the echo of our own command, the bolt has the last word
    ({"state_left": "LOCK", "state": "UNLOCK", "lock_state": "unlocked"}, False),
    # a blank under the endpoint's key does not hide the plain reading
    ({"state": "LOCK", "lock_state": "unlocked", "lock_state_left": None}, False),
    ({"state": "UNLOCK", "state_left": None}, False),
    ({"state": "LOCK", "state_left": ""}, True),
])
def test_an_endpoint_lock_that_reports_plain_keys_is_still_read(plugin, make_device,
                                                                payload, locked):
    """A definition without multiEndpoint names state_left and reports state."""
    dev = _lock(plugin, make_device, LEFT, locked=not locked)
    _say(plugin, payload)
    assert _writes(dev, "onOffState") == [locked]


def test_a_plug_whose_child_lock_is_a_lock_expose_follows_its_own_state(plugin, make_device):
    """zigbee2mqtt 1.x showed child_lock as a lock, so such a plug could be a z2mLock."""
    child = [{"type": "lock", "features": [
        {"name": "state", "property": "child_lock", "type": "binary", "access": 3,
         "value_on": "LOCK", "value_off": "UNLOCK"}]}]
    dev = _lock(plugin, make_device, child, locked=False)
    _say(plugin, {"state": "ON", "child_lock": "UNLOCK"})
    assert _writes(dev, "onOffState") == [True]


# ── several locks: the device is the first, as commands are ──────────────────

def test_two_locks_read_the_one_commanded(plugin, make_device):
    dev = _lock(plugin, make_device, TWO)
    _say(plugin, {"state_left": "UNLOCK", "lock_state_left": "unlocked",
                  "state_right": "LOCK", "lock_state_right": "locked"})
    assert _writes(dev, "onOffState") == [False]
    assert _writes(dev, "lockState") == ["unlocked"]


@pytest.mark.parametrize("locked", [True, False])
def test_a_reply_about_the_other_lock_changes_nothing(plugin, make_device, locked):
    dev = _lock(plugin, make_device, TWO, locked=locked)
    _say(plugin, {"state_right": "UNLOCK" if locked else "LOCK",
                  "lock_state_right": "unlocked" if locked else "locked"})
    assert _writes(dev, "onOffState") == []
    assert _writes(dev, "lockState") == []


# ── unknown or missing is neither locked nor unlocked ────────────────────────

@pytest.mark.parametrize("payload", [
    {}, {"linkquality": 90},
    {"state_left": None}, {"state_left": ""}, {"state_left": "jammed"},
    {"lock_state_left": None}, {"lock_state_left": ""}, {"lock_state_left": 1},
    {"lock_state_left": "jammed"},
    {"state_left": None, "lock_state_left": None},
])
@pytest.mark.parametrize("locked", [True, False])
def test_an_unknown_value_leaves_an_endpoint_lock_alone(plugin, make_device,
                                                       payload, locked):
    dev = _lock(plugin, make_device, LEFT, locked=locked)
    _say(plugin, payload)
    assert _writes(dev, "onOffState") == []


# ── switches and lights with endpoints are not touched ───────────────────────

def test_a_two_gang_switch_still_follows_its_first_channel(plugin, make_device):
    exposes = [{"type": "switch", "endpoint": ep, "features": [
        {"name": "state", "property": f"state_{ep}", "type": "binary", "access": 7}]}
        for ep in ("l1", "l2")]
    dev = _lock(plugin, make_device, exposes, type_id="z2mRelay")
    _say(plugin, {"state_l1": "ON", "state_l2": "OFF"})
    assert _writes(dev, "onOffState") == [True]


def test_a_two_gang_dimmer_still_follows_its_first_channel(plugin, make_device):
    exposes = [{"type": "light", "endpoint": ep, "features": [
        {"name": "state", "property": f"state_{ep}", "type": "binary", "access": 7},
        {"name": "brightness", "property": f"brightness_{ep}", "type": "numeric",
         "access": 7}]} for ep in ("l1", "l2")]
    dev = _lock(plugin, make_device, exposes, type_id="z2mLight")
    _say(plugin, {"state_l1": "ON", "brightness_l1": 254, "state_l2": "OFF"})
    assert dev.states["onOffState"] is True
    assert dev.states["brightnessLevel"] == 100
