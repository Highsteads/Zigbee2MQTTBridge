#! /usr/bin/env python
# -*- coding: utf-8 -*-
# Filename:    test_mqtt_outage_reporting.py
# Description: What the Event Log says when the MQTT broker goes away, or will
#              not let the plugin in. A refused login is said once, however
#              often paho tries again. While the broker stays away the watchdog
#              keeps starting the connection afresh, but the Event Log hears
#              about the outage once, and once more when it is working again.
#              A drop after a working session is still said. The banner's Last
#              Message and the connection test count only messages received,
#              never a connect or a rebuild.
#              The paho stand-in lets the plugin's real start, stop and rebuild
#              run; nothing here touches a real broker.
# Author:      CliveS & Claude Opus 5.5
# Date:        07-12-2026

import json
import time

import pytest

PREFIX = "zigbee2mqtt"


class _RC:
    """paho ReasonCode stand-in: is_failure from 0x80 up, as paho has it."""

    def __init__(self, value, name):
        self.value = value
        self._name = name

    @property
    def is_failure(self):
        return self.value >= 0x80

    def __str__(self):
        return self._name


RC_OK          = _RC(0, "Success")
RC_NOT_AUTH    = _RC(135, "Not authorized")
RC_UNSPECIFIED = _RC(128, "Unspecified error")


class _Msg:
    def __init__(self, topic, payload, retain=False):
        self.topic   = topic
        self.payload = json.dumps(payload).encode("utf-8")
        self.retain  = retain


class _Client:
    """A paho client that never touches the network. Each test says what the
    broker does by calling the callbacks the plugin wired up."""

    def __init__(self):
        self.published  = []
        self.subscribed = []
        self.mid        = 0
        self.stopped    = False

    def username_pw_set(self, username, password):
        pass

    def reconnect_delay_set(self, min_delay, max_delay):
        pass

    def connect_async(self, host, port, keepalive=60):
        pass

    def loop_start(self):
        pass

    def loop_stop(self):
        self.stopped = True

    def disconnect(self):
        # paho 2.1.0 with its loop stopped writes DISCONNECT at once and calls
        # on_disconnect with Success on the calling thread.
        callback = getattr(self, "on_disconnect", None)
        if callback is not None:
            callback(self, None, None, RC_OK)

    def subscribe(self, topic, qos=0):
        self.mid += 1
        self.subscribed.append((topic, self.mid))
        return (0, self.mid)

    def publish(self, topic, payload, qos=0):
        self.published.append(topic)
        return type("_Info", (), {"rc": 0})()


class _Paho:
    """Stand-in for the paho.mqtt.client module."""

    class CallbackAPIVersion:
        VERSION2 = 2

    def __init__(self):
        self.clients = []

    def Client(self, version, client_id=""):
        client = _Client()
        self.clients.append(client)
        return client


class _Clock:
    def __init__(self):
        self.now = 1_800_000_000.0

    def __call__(self):
        return self.now


@pytest.fixture
def clock(monkeypatch):
    c = _Clock()
    monkeypatch.setattr(time, "time", c)
    return c


@pytest.fixture
def paho(mqtt_mod, secrets_mod, monkeypatch):
    fake = _Paho()
    monkeypatch.setattr(mqtt_mod, "mqtt", fake)
    # A made-up broker, the same here and in CI, whatever this Mac holds.
    monkeypatch.setattr(secrets_mod, "MQTT_BROKER", "192.168.1.10")
    monkeypatch.setattr(secrets_mod, "MQTT_PORT", "1883")
    monkeypatch.setattr(secrets_mod, "MQTT_USERNAME", "")
    monkeypatch.setattr(secrets_mod, "MQTT_PASSWORD", "")
    return fake


def _client(plugin):
    return plugin.mqtt_client


def _message(plugin, client=None):
    """A message arrives: the retained device list, as after any subscribe."""
    plugin._on_mqtt_message(client or _client(plugin), None,
                            _Msg(f"{PREFIX}/bridge/devices", []))


def _session(plugin):
    """Start the client and let the broker accept it; a message arrives."""
    plugin._start_mqtt()
    client = _client(plugin)
    plugin._on_mqtt_connect(client, None, None, RC_OK)
    _message(plugin, client)
    plugin._drain_queue()
    return client


def _run(plugin, clock, seconds, step=5, every_30s=None):
    end = clock.now + seconds
    while clock.now < end:
        clock.now += step
        if every_30s and int(clock.now) % 30 == 0:
            every_30s(_client(plugin))
        plugin._drain_queue()


# ── 8: a refused login ───────────────────────────────────────────────────────

def test_a_refused_login_is_said_once_however_often_paho_tries(plugin, paho, clock,
                                                               logs):
    """paho calls on_connect with the refusal, then on_disconnect, on every
    try. Only the refusal is news, and only once."""
    plugin._start_mqtt()
    for _ in range(6):
        client = _client(plugin)
        plugin._on_mqtt_connect(client, None, None, RC_NOT_AUTH)
        plugin._on_mqtt_disconnect(client, None, None, RC_UNSPECIFIED)
        clock.now += 30
        plugin._drain_queue()
    assert len(logs.event) == 1, logs.event
    level, message = logs.event[0]
    assert level == "ERROR" and "Not authorized" in message
    assert not logs.event_has("disconnected unexpectedly")
    # It never connected, so nothing disconnected: not even a quiet line.
    assert not any("disconnected" in m for m in logs.activity), logs.activity


def test_a_drop_after_a_working_session_is_still_said(plugin, paho, clock, logs):
    client = _session(plugin)
    plugin._on_mqtt_disconnect(client, None, None, RC_UNSPECIFIED)
    plugin._drain_queue()
    warned = logs.at("WARNING")
    assert len(warned) == 1 and "disconnected unexpectedly" in warned[0]


def test_a_clean_stop_is_not_an_outage(plugin, paho, clock, logs):
    _session(plugin)
    plugin._stop_mqtt()
    _run(plugin, clock, 3600)
    assert logs.event == []
    assert logs.activity_has("disconnected cleanly")


# ── 49 and 142: a broker that stays away ────────────────────────────────────

def test_a_long_broker_outage_is_said_once_and_its_end_once(plugin, paho, clock,
                                                             logs):
    client = _session(plugin)
    plugin._on_mqtt_disconnect(client, None, None, RC_UNSPECIFIED)
    plugin._drain_queue()

    def unreachable(current):
        plugin._on_mqtt_connect_fail(current, None)

    _run(plugin, clock, 2 * 3600, every_30s=unreachable)
    assert len(paho.clients) > 15, "the watchdog still starts the connection afresh"
    assert plugin._probe_sent_ts == 0.0, "no probe is sent while not connected"

    client = _client(plugin)
    plugin._on_mqtt_connect(client, None, None, RC_OK)
    _message(plugin, client)
    _run(plugin, clock, 60)

    levels = [level for level, _m in logs.event]
    assert levels == ["WARNING", "ERROR", "INFO"], logs.event
    assert not logs.event_has("cannot publish")
    assert "disconnected unexpectedly" in logs.event[0][1]
    assert "unreachable" in logs.event[1][1]
    back = logs.event[2][1]
    assert "working again" in back and "2 hours" in back
    assert back.isascii()
    assert logs.activity_has("starting the connection again")


def test_an_outage_found_by_the_watchdog_alone_is_said_once(plugin, paho, clock,
                                                            logs):
    """A socket that closes before the broker answers fires on_disconnect
    only, which is no news without a session. The watchdog finds it."""
    plugin._start_mqtt()
    _run(plugin, clock, 3 * 3600)
    assert len(paho.clients) > 15
    warned = logs.at("WARNING")
    assert len(warned) == 1, logs.event
    assert "not connected" in warned[0] and warned[0].isascii()


def test_a_wedged_connection_is_said_once_however_often_it_is_rebuilt(
        plugin, paho, clock, logs):
    """Connected, but nothing arrives, not even the probe's echo."""
    client = _session(plugin)
    for _ in range(4):
        _run(plugin, clock, 700)                 # probe, then rebuild
        client = _client(plugin)
        plugin._on_mqtt_connect(client, None, None, RC_OK)
        plugin._drain_queue()
    assert len(paho.clients) >= 5
    warned = logs.at("WARNING")
    assert len(warned) == 1 and "probe unanswered" in warned[0], logs.event
    assert not logs.at("INFO"), "nothing has arrived, so it is not working yet"
    _message(plugin, client)
    plugin._drain_queue()
    assert len([m for m in logs.at("INFO") if "working again" in m]) == 1


def test_a_short_drop_says_how_long_it_lasted(plugin, paho, clock, logs):
    client = _session(plugin)
    plugin._on_mqtt_disconnect(client, None, None, RC_UNSPECIFIED)
    plugin._drain_queue()
    clock.now += 40
    plugin._on_mqtt_connect(client, None, None, RC_OK)
    _message(plugin, client)
    plugin._drain_queue()
    back = [m for m in logs.at("INFO") if "working again" in m]
    assert len(back) == 1 and "40 seconds" in back[0]


def test_a_second_outage_is_said_again(plugin, paho, clock, logs):
    client = _session(plugin)
    for _ in range(2):
        plugin._on_mqtt_disconnect(client, None, None, RC_UNSPECIFIED)
        plugin._drain_queue()
        clock.now += 60
        plugin._on_mqtt_connect(client, None, None, RC_OK)
        _message(plugin, client)
        plugin._drain_queue()
    assert len(logs.at("WARNING")) == 2
    assert len([m for m in logs.at("INFO") if "working again" in m]) == 2


def test_a_connect_alone_does_not_end_the_outage(plugin, paho, clock, logs):
    client = _session(plugin)
    plugin._on_mqtt_disconnect(client, None, None, RC_UNSPECIFIED)
    plugin._drain_queue()
    plugin._on_mqtt_connect(client, None, None, RC_OK)
    plugin._drain_queue()
    assert not any("working again" in m for m in logs.event_messages)


# ── 110: what the banner and the test call the last message ─────────────────

def _extra(plugin, label):
    return dict(plugin._banner_extras())[label]


def test_the_banner_says_none_yet_until_a_message_arrives(plugin, paho, clock):
    plugin._start_mqtt()
    plugin._on_mqtt_connect(_client(plugin), None, None, RC_OK)
    plugin._drain_queue()
    assert _extra(plugin, "Last Message:") == "none yet"
    clock.now += 7
    _message(plugin)
    clock.now += 3
    assert _extra(plugin, "Last Message:") == "3s ago"


def test_a_rebuild_is_not_a_message(plugin, paho, clock):
    _session(plugin)
    clock.now += 900
    plugin._rebuild_mqtt()
    assert _extra(plugin, "Last Message:") == "900s ago"


def test_the_connection_test_wants_a_message_since_connecting(plugin, paho, clock):
    _session(plugin)
    clock.now += 60
    plugin._rebuild_mqtt()
    plugin._on_mqtt_connect(_client(plugin), None, None, RC_OK)
    plugin._drain_queue()
    plugin.logger.records.clear()
    plugin.testMqttConnection()
    failed = [m for lvl, m in plugin.logger.records if "FAILED" in m]
    assert any("no message has arrived since it connected" in m for m in failed)
    clock.now += 1
    _message(plugin)
    plugin.logger.records.clear()
    plugin.testMqttConnection()
    assert not any("no message has arrived" in m for _lvl, m in plugin.logger.records)


# ── P6 audit: what the four surviving mutations showed was untested ─────────

def test_a_message_counted_before_the_drop_is_read_still_ends_it(plugin, paho,
                                                                   clock, logs):
    """The paho thread can lose the connection, get it back and receive a
    message before the main thread reads the drop. The drop carries the count
    it was given at, so that message ends the outage (P6 audit M7)."""
    client = _session(plugin)
    plugin._on_mqtt_disconnect(client, None, None, RC_UNSPECIFIED)
    clock.now += 20
    plugin._on_mqtt_connect(client, None, None, RC_OK)
    _message(plugin, client)
    plugin._drain_queue()
    assert len(logs.at("WARNING")) == 1, logs.event
    back = [m for m in logs.at("INFO") if "working again" in m]
    assert len(back) == 1, logs.event


def test_time_asleep_is_not_counted_in_an_outage(plugin, paho, clock, logs):
    """The Mac sleeps during an outage and wakes hours later. The outage is
    timed from the wake, as the link clocks are (P6 audit M10)."""
    client = _session(plugin)
    plugin._on_mqtt_disconnect(client, None, None, RC_UNSPECIFIED)
    plugin._drain_queue()
    clock.now += 60
    plugin.prepare_to_sleep()
    clock.now += 8 * 3600
    plugin.wake_up()
    clock.now += 40
    client = _client(plugin)
    plugin._on_mqtt_connect(client, None, None, RC_OK)
    _message(plugin, client)
    plugin._drain_queue()
    back = [m for m in logs.at("INFO") if "working again" in m]
    assert len(back) == 1, logs.event
    assert back[0].endswith("working again, after 40 seconds."), back[0]


def test_an_outage_does_not_end_while_the_connection_is_down(plugin, paho, clock,
                                                              logs):
    """The connection comes back for a moment, one message arrives, and it
    drops again before the main thread reads any of it. A message counted is
    not the end of the outage while the connection is down (P6 audit X2)."""
    client = _session(plugin)
    plugin._on_mqtt_disconnect(client, None, None, RC_UNSPECIFIED)
    plugin._on_mqtt_connect(client, None, None, RC_OK)
    _message(plugin, client)
    plugin._on_mqtt_disconnect(client, None, None, RC_UNSPECIFIED)
    plugin._drain_queue()
    assert not any("working again" in m for m in logs.event_messages), logs.event
    _run(plugin, clock, 60)
    assert not any("working again" in m for m in logs.event_messages), logs.event
    plugin._on_mqtt_connect(client, None, None, RC_OK)
    _message(plugin, client)
    plugin._drain_queue()
    back = [m for m in logs.at("INFO") if "working again" in m]
    assert len(back) == 1 and "1 minute" in back[0], logs.event


def test_a_second_drop_in_the_same_outage_is_not_warned_again(plugin, paho, clock,
                                                              logs):
    """The broker lets the plugin back in but nothing arrives, then the
    connection drops again. That is the same outage: one warning, and the
    second drop is activity (P6 audit X18)."""
    client = _session(plugin)
    plugin._on_mqtt_disconnect(client, None, None, RC_UNSPECIFIED)
    plugin._drain_queue()
    clock.now += 30
    plugin._on_mqtt_connect(client, None, None, RC_OK)
    plugin._drain_queue()
    clock.now += 30
    plugin._on_mqtt_disconnect(client, None, None, RC_UNSPECIFIED)
    plugin._drain_queue()
    warned = logs.at("WARNING")
    assert len(warned) == 1 and "disconnected unexpectedly" in warned[0], logs.event
    assert logs.activity_has("during the same outage"), logs.activity
    clock.now += 30
    plugin._on_mqtt_connect(client, None, None, RC_OK)
    _message(plugin, client)
    plugin._drain_queue()
    back = [m for m in logs.at("INFO") if "working again" in m]
    assert len(back) == 1 and back[0].endswith("after 1 minute."), logs.event
