#! /usr/bin/env python
# -*- coding: utf-8 -*-
# Filename:    test_availability_no_information.py
# Description: An availability message that says neither 'online' nor
#              'offline' is no information (deep review 07-12-2026, findings
#              56, 61, 99, 128 and 137). zigbee2mqtt clears a retained topic by
#              publishing an empty payload to it, for example when a device is
#              removed or renamed, and that used to read as 'offline': a red
#              device, a WARNING and the offline-count trigger for a device
#              nobody had heard die.
#              Also finding U1: a retained availability message from an earlier
#              setting is not proof that availability tracking is on now.
# Author:      CliveS & Claude Opus 5.5
# Date:        07-12-2026
# Version:     1.0

import pytest

from z2m_constants import AVAILABILITY_WAIT

HOUSE = "zigbee2mqtt"


class _Raw:
    """An MQTT message with raw payload bytes, as paho hands it over."""

    def __init__(self, topic, payload_bytes, retain):
        self.topic   = topic
        self.payload = payload_bytes
        self.retain  = retain


def _send(plugin, topic, payload_bytes, retain=False):
    plugin._on_mqtt_message(None, None, _Raw(topic, payload_bytes, retain))
    plugin._drain_queue()


@pytest.fixture
def leak(plugin, make_device, monkeypatch):
    events = []
    monkeypatch.setattr(plugin, "_fire_event",
                        lambda event_id, prefix, *a, **k: events.append(event_id))
    dev = make_device(9601, "Utility Leak", "z2mWaterLeakSensor",
                      pluginProps={"friendly_name": "Utility Leak"},
                      states={"availability": "online"})
    plugin.friendly_name_map[(HOUSE, "Utility Leak")] = dev.id
    dev.events = events
    return dev


NO_INFORMATION = [
    pytest.param(b"", id="empty retained clear"),
    pytest.param(b"null", id="null"),
    pytest.param(b"{}", id="object without a state"),
    pytest.param(b'{"state": null}', id="null state"),
    pytest.param(b'{"state": ""}', id="empty state"),
    pytest.param(b'"unknown"', id="unknown word"),
    pytest.param(b'{"state": "unknown"}', id="unknown state"),
]


@pytest.mark.parametrize("raw", NO_INFORMATION)
@pytest.mark.parametrize("retain", [True, False], ids=["retained", "live"])
def test_no_information_changes_nothing_on_a_healthy_device(plugin, leak, logs, raw,
                                                            retain):
    _send(plugin, f"{HOUSE}/Utility Leak/availability", raw, retain=retain)
    assert leak.errorState == ""
    assert not [w for w in leak.state_writes if w[0] == "availability"]
    assert not leak.events
    assert not logs.event, logs.event
    assert plugin._offline_by_prefix.get(HOUSE, set()) == set()


@pytest.mark.parametrize("raw", NO_INFORMATION)
def test_no_information_does_not_bring_an_offline_device_back(plugin, leak, logs, raw):
    _send(plugin, f"{HOUSE}/Utility Leak/availability", b'{"state": "offline"}')
    assert leak.errorState == "offline"
    logs.event.clear()
    leak.events.clear()
    _send(plugin, f"{HOUSE}/Utility Leak/availability", raw)
    assert leak.errorState == "offline"
    assert leak.states["availability"] == "offline"
    assert not leak.events
    assert not logs.event_has("back online")


@pytest.mark.parametrize("raw", [b"", b"null"])
def test_a_cleared_topic_forgets_the_verdict_kept_for_a_later_start(plugin, make_device,
                                                                    raw):
    """A removed device's topic is cleared; a device later started under that
    name must not be handed the dead device's 'offline'."""
    _send(plugin, f"{HOUSE}/Old Name/availability", b'{"state": "offline"}', retain=True)
    assert plugin._availability_cache.get((HOUSE, "Old Name")) == "offline"
    _send(plugin, f"{HOUSE}/Old Name/availability", raw, retain=True)
    assert (HOUSE, "Old Name") not in plugin._availability_cache
    dev = make_device(9602, "Old Name", "z2mContactSensor",
                      pluginProps={"friendly_name": "Old Name"})
    plugin.deviceStartComm(dev)
    plugin._cancel_state_request(dev.id)
    assert dev.errorState == ""


@pytest.mark.parametrize("raw", NO_INFORMATION)
def test_no_information_is_no_proof_that_availability_is_on(plugin, leak, raw):
    _send(plugin, f"{HOUSE}/Utility Leak/availability", raw, retain=True)
    assert plugin._availability_verdict(HOUSE) == "unknown"


def test_the_words_themselves_still_work(plugin, leak, logs):
    """The two real values, in the shapes zigbee2mqtt has used."""
    _send(plugin, f"{HOUSE}/Utility Leak/availability", b'"offline"')
    assert leak.errorState == "offline"
    _send(plugin, f"{HOUSE}/Utility Leak/availability", b'{"state": "online"}')
    assert leak.errorState == ""
    assert leak.events == ["offlineCountChanged", "offlineCountChanged"]


# ── U1: retained availability from an earlier setting ───────────────────────

def _info(enabled):
    return (b'{"version": "2.6.0", "config": {"availability": {"enabled": '
            + (b"true" if enabled else b"false") + b"}}}")


@pytest.mark.parametrize("order", ["info first", "replay first"])
def test_a_retained_replay_does_not_answer_availability_turned_off(plugin, leak, logs,
                                                                   order):
    replay = (f"{HOUSE}/Utility Leak/availability", b'{"state": "online"}')
    info   = (f"{HOUSE}/bridge/info", _info(False))
    for topic, raw in ((info, replay) if order == "info first" else (replay, info)):
        _send(plugin, topic, raw, retain=True)
    warnings = [m for m in logs.at("WARNING") if "availability turned off" in m]
    assert len(warnings) == 1, logs.event
    assert not logs.event_has("after all")
    assert plugin._availability_verdict(HOUSE) == "disabled"


def test_a_live_report_shows_some_devices_still_report(plugin, leak, logs):
    _send(plugin, f"{HOUSE}/bridge/info", _info(False), retain=True)
    _send(plugin, f"{HOUSE}/Utility Leak/availability", b'{"state": "online"}',
          retain=True)
    _send(plugin, f"{HOUSE}/Utility Leak/availability", b'{"state": "online"}')
    assert logs.event_has("after all")
    assert plugin._availability_verdict(HOUSE) == "some devices"


def test_with_the_setting_unknown_a_replay_still_counts(plugin, leak, logs):
    """zigbee2mqtt retains availability, so with it on the replay is the
    first proof there is, and the 'probably off' warning must not fire."""
    plugin.mqtt_connected = True
    plugin._bridge_state_cache[HOUSE] = "online"
    plugin._start_availability_wait([HOUSE])
    _send(plugin, f"{HOUSE}/Utility Leak/availability", b'{"state": "online"}',
          retain=True)
    since = plugin._avail_wait_from[HOUSE]
    plugin._check_availability_reports(now=since + AVAILABILITY_WAIT + 1)
    assert not logs.event_has("probably turned off")
    assert plugin._availability_verdict(HOUSE) == "enabled"
