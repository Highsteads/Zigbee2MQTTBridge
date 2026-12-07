#! /usr/bin/env python
# -*- coding: utf-8 -*-
# Filename:    test_mqtt_subscribe_refusal.py
# Description: A broker that lets the plugin in but refuses its subscription
#              (an access list, ACL, that does not allow the user to read the
#              zigbee2mqtt topics). Nothing under that prefix can then arrive,
#              so the Event Log says so once, naming the prefix and the access
#              list, and the warning about a missing device list, which would
#              blame zigbee2mqtt, is not given. A granted subscription says
#              nothing. The paho callback only queues; the main thread logs.
# Author:      CliveS & Claude Opus 5.5
# Date:        07-12-2026

import queue

from conftest import RC_OK, FakeReasonCode

HOUSE  = "zigbee2mqtt"
GARAGE = "zigbee2mqtt_garage"

GRANTED_QOS1 = FakeReasonCode(1, "Granted QoS 1", False)
REFUSED      = FakeReasonCode(0x80, "Unspecified error", True)


class _Client:
    """Hands out a message id for each subscription, as paho does."""

    def __init__(self):
        self.mid  = 0
        self.sent = {}           # topic -> mid of its latest subscribe

    def subscribe(self, topic, qos=0):
        self.mid += 1
        self.sent[topic] = self.mid
        return (0, self.mid)


def _connect(plugin, prefixes=(HOUSE, GARAGE)):
    """paho's thread: the broker accepts the login and the plugin subscribes."""
    plugin._subscribed_prefixes = prefixes
    client = _Client()
    plugin.mqtt_client = client
    plugin._on_mqtt_connect(client, None, None, RC_OK, None)
    return client


def _answer(plugin, client, prefix, code):
    """paho's thread: the broker's SUBACK for that prefix's subscription."""
    plugin._on_mqtt_subscribe(client, None, client.sent[f"{prefix}/#"], [code], None)


def _refusals(logs):
    return [m for m in logs.at("ERROR") if "refused the plugin's subscription" in m]


def test_a_refused_subscription_is_said_once_naming_the_prefix(plugin, logs):
    client = _connect(plugin)
    _answer(plugin, client, HOUSE, GRANTED_QOS1)
    _answer(plugin, client, GARAGE, REFUSED)
    plugin._drain_queue()
    refused = _refusals(logs)
    assert len(refused) == 1, logs.event
    assert f"'{GARAGE}/#'" in refused[0] and "access list" in refused[0]
    assert f"'{HOUSE}/#'" not in refused[0]
    assert refused[0].isascii()


def test_no_device_list_warning_blames_zigbee2mqtt_after_a_refusal(plugin, logs):
    client = _connect(plugin)
    plugin._drain_queue()                      # __connected__ starts both waits
    assert set(plugin._device_list_wait) == {HOUSE, GARAGE}
    _answer(plugin, client, GARAGE, REFUSED)
    plugin._drain_queue()
    assert set(plugin._device_list_wait) == {HOUSE}
    for prefix in list(plugin._device_list_wait):
        plugin._device_list_wait[prefix] -= 31
    plugin._check_device_list_wait()
    lists = [m for m in logs.at("WARNING") if "No device list" in m]
    assert len(lists) == 1 and f"'{HOUSE}'" in lists[0], logs.event


def test_reconnecting_does_not_say_it_again_or_wait_for_its_list(plugin, logs):
    for _ in range(3):
        client = _connect(plugin)
        _answer(plugin, client, GARAGE, REFUSED)
        plugin._drain_queue()
        plugin.mqtt_connected = False
    assert len(_refusals(logs)) == 1
    assert GARAGE not in plugin._device_list_wait


def test_a_grant_after_a_refusal_lets_a_later_refusal_be_said(plugin, logs):
    client = _connect(plugin)
    _answer(plugin, client, GARAGE, REFUSED)
    plugin._drain_queue()
    client = _connect(plugin)
    _answer(plugin, client, GARAGE, GRANTED_QOS1)    # the access list was mended
    plugin._drain_queue()
    client = _connect(plugin)
    _answer(plugin, client, GARAGE, REFUSED)         # and broken again
    plugin._drain_queue()
    assert len(_refusals(logs)) == 2


def test_a_granted_subscription_says_nothing(plugin, logs):
    client = _connect(plugin)
    _answer(plugin, client, HOUSE, GRANTED_QOS1)
    _answer(plugin, client, GARAGE, GRANTED_QOS1)
    plugin._drain_queue()
    assert not logs.at("ERROR") and not logs.at("WARNING")


def test_an_answer_to_a_subscription_it_did_not_track_is_ignored(plugin, logs):
    """The Refresh menu re-subscribes through _replay_retained, whose ids are
    not tracked."""
    client = _connect(plugin)
    plugin._on_mqtt_subscribe(client, None, 999, [REFUSED], None)
    plugin._drain_queue()
    assert not _refusals(logs)


def test_a_client_that_gives_no_message_id_is_still_fine(plugin, logs):
    class _Old:
        def subscribe(self, topic, qos=0):
            return None
    plugin._subscribed_prefixes = (HOUSE,)
    plugin.mqtt_client = _Old()
    plugin._on_mqtt_connect(plugin.mqtt_client, None, None, RC_OK, None)
    plugin._drain_queue()
    assert plugin.mqtt_connected is True
    assert not logs.at("ERROR")


def test_the_paho_callback_only_queues(plugin, helpers_mod, monkeypatch):
    said = []
    monkeypatch.setattr(helpers_mod, "log", lambda *a, **k: said.append(a))
    plugin.msg_queue = queue.Queue()
    client = _connect(plugin, (GARAGE,))
    plugin.msg_queue.get_nowait()                    # __connected__
    _answer(plugin, client, GARAGE, REFUSED)
    topic, payload = plugin.msg_queue.get_nowait()
    assert topic == "__subscribe_refused__"
    assert payload == {"prefix": GARAGE, "reason": "Unspecified error"}
    assert said == [], "no Indigo log calls on the paho thread"


def test_the_start_wires_the_answer_and_forgets_old_ids(plugin, mqtt_mod, secrets_mod,
                                                        monkeypatch):
    built = []

    class _Built(_Client):
        def username_pw_set(self, *a):
            pass

        def reconnect_delay_set(self, **k):
            pass

        def connect_async(self, *a, **k):
            pass

        def loop_start(self):
            pass

    class _Paho:
        class CallbackAPIVersion:
            VERSION2 = 2

        @staticmethod
        def Client(*a, **k):
            built.append(_Built())
            return built[-1]

    monkeypatch.setattr(mqtt_mod, "mqtt", _Paho)
    monkeypatch.setattr(secrets_mod, "MQTT_BROKER", "192.168.1.10")
    monkeypatch.setattr(secrets_mod, "MQTT_PORT", "1883")
    monkeypatch.setattr(secrets_mod, "MQTT_USERNAME", "")
    monkeypatch.setattr(secrets_mod, "MQTT_PASSWORD", "")
    plugin._sub_mids = {41: HOUSE}                   # left from an old client
    plugin._start_mqtt()
    assert built and built[0].on_subscribe == plugin._on_mqtt_subscribe
    assert plugin._sub_mids == {}
