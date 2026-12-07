#! /usr/bin/env python
# -*- coding: utf-8 -*-
# Filename:    test_v2202_leftover_bridge_down.py
# Description: v2.20.2 — a "bridge down" error left by a PREVIOUS run is lifted.
#              Before, _link_marked (in memory) did not know it, so nothing ever
#              cleared it when zigbee2mqtt's availability was off — and Water
#              Leak Monitor, which ignores a sensor in error, stopped watching
#              for leaks for good.
#              Since the deep review of 07-12-2026 (findings 1, 2 and 43) it is
#              lifted once that bridge has been heard live, at start if it
#              already has been. Lifting it at once made a device whose bridge
#              was still dead look live for three minutes, then marked it again;
#              now a still-down bridge adopts the mark without clearing it.
# Author:      CliveS & Claude
# Date:        01-11-2026
# Version:     1.0

import pytest

import z2m_link_health
from z2m_constants import LINK_DOWN_GRACE

LINK = z2m_link_health.LINK_ERROR
NAME = "Utility Leak"


@pytest.fixture
def leak(make_device):
    return make_device(9701, NAME, "z2mWaterLeakSensor",
                       pluginProps={"friendly_name": NAME, "ieee_address": "0xlb"})


def _start(plugin, dev):
    plugin.deviceStartComm(dev)
    plugin._cancel_state_request(dev.id)


def _connect(plugin):
    plugin.mqtt_client    = object()
    plugin.mqtt_connected = True
    plugin._process_message("__connected__", {"subscribed": ["zigbee2mqtt/#"]})


def _bridge_heard(plugin):
    """Something live from zigbee2mqtt itself."""
    plugin._process_message("zigbee2mqtt/bridge/info", {"version": "2.6.0"})


def _check(plugin, at):
    plugin._last_link_check = 0.0
    plugin._check_link_health(now=at)


def test_a_mark_from_the_previous_run_is_lifted_once_the_bridge_is_heard(plugin, leak,
                                                                          logs):
    """The bug: restart mid-outage, availability off, bridge now fine."""
    leak.setErrorStateOnServer(LINK)
    _connect(plugin)
    _start(plugin, leak)
    assert leak.errorState == LINK, "held until the bridge says something live"
    _bridge_heard(plugin)
    _check(plugin, 1_000_000.0)
    assert not leak.errorState
    assert logs.activity_has("left over")
    assert not logs.at("WARNING"), "routine housekeeping, not news"


def test_a_mark_from_the_previous_run_is_lifted_at_start_once_heard(plugin, leak, logs):
    leak.setErrorStateOnServer(LINK)
    _connect(plugin)
    _bridge_heard(plugin)
    _start(plugin, leak)
    assert not leak.errorState
    assert logs.activity_has("left over")


def test_offline_from_zigbee2mqtt_takes_over(plugin, leak):
    """Cleared first, then the cached availability replay puts 'offline' back."""
    leak.setErrorStateOnServer(LINK)
    plugin._process_availability(NAME, {"state": "offline"})
    _start(plugin, leak)
    assert leak.errorState == "offline"


def test_a_mark_set_this_session_is_left_to_the_link_check(plugin, leak):
    """A device restarted mid-outage keeps its mark; the link check lifts it."""
    plugin.friendly_name_map[("zigbee2mqtt", NAME)] = leak.id
    plugin.mqtt_connected = False
    plugin.mqtt_client = None
    t0 = 1_000_000.0
    plugin._last_link_check = 0.0
    plugin._check_link_health(now=t0)
    plugin._last_link_check = 0.0
    plugin._check_link_health(now=t0 + LINK_DOWN_GRACE)
    assert leak.errorState == LINK
    _start(plugin, leak)
    assert leak.errorState == LINK


@pytest.mark.parametrize("other", ["offline", "something else"])
def test_other_errors_are_not_touched(plugin, leak, other):
    leak.setErrorStateOnServer(other)
    _start(plugin, leak)
    assert leak.errorState == other


def test_still_down_keeps_the_mark_and_adopts_it(plugin, leak):
    """A leftover is never lifted while its bridge is still down, so a real,
    continuing outage is not hidden even for the grace."""
    leak.setErrorStateOnServer(LINK)
    _start(plugin, leak)
    assert leak.errorState == LINK
    plugin.mqtt_connected = False
    plugin.mqtt_client = None
    t0 = 1_000_000.0
    plugin._last_link_check = 0.0
    plugin._check_link_health(now=t0)
    plugin._last_link_check = 0.0
    plugin._check_link_health(now=t0 + LINK_DOWN_GRACE)
    assert leak.errorState == LINK
    assert None not in leak.error_writes, "never cleared and set again"
    assert plugin._link_marked.get(leak.id) == "zigbee2mqtt"


def test_a_group_with_a_leftover_mark_is_lifted_too(plugin, make_device, monkeypatch):
    monkeypatch.setattr(plugin, "_seed_group_state", lambda *a, **k: None)
    group = make_device(9702, "Hall Lamps", "z2mGroupLight",
                        pluginProps={"friendly_name": "Hall Lamps",
                                     "mqtt_prefix": "zigbee2mqtt", "group_id": "7"})
    group.setErrorStateOnServer(LINK)
    _connect(plugin)
    plugin.deviceStartComm(group)
    assert group.errorState == LINK
    _bridge_heard(plugin)
    _check(plugin, 1_000_000.0)
    assert not group.errorState
