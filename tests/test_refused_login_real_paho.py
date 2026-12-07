#! /usr/bin/env python
# -*- coding: utf-8 -*-
# Filename:    test_refused_login_real_paho.py
# Description: A broker that turns the plugin's login away, met with REAL paho
#              and a tiny fake broker on localhost. paho hands the refusal to
#              on_connect and then calls on_disconnect as well ('Unspecified
#              error'), and does both again on every retry. Only the refusal
#              may reach the main thread: the disconnect of a connection that
#              never came up is not news (finding 8).
#
#              CI installs paho from requirements.txt, so this runs there
#              (finding 127). Wherever paho 2.x cannot be imported, this
#              module SKIPS.
# Author:      CliveS & Claude Opus 5.5
# Date:        07-12-2026

import queue
import socket
import threading
import time

import pytest

paho = pytest.importorskip("paho.mqtt.client")
if not hasattr(paho, "CallbackAPIVersion"):
    pytest.skip("paho 1.x installed; the plugin needs 2.x", allow_module_level=True)

CONNACK_NOT_AUTHORISED = b"\x20\x02\x00\x05"     # MQTT 3.1.1 return code 5


class RefusingBroker:
    """Accept one client, read its CONNECT, refuse it."""

    def __init__(self):
        self._srv = socket.socket()
        self._srv.bind(("127.0.0.1", 0))
        self._srv.listen(1)
        self.port    = self._srv.getsockname()[1]
        self._thread = threading.Thread(target=self._serve, daemon=True)
        self._thread.start()

    def _serve(self):
        self._srv.settimeout(5)
        try:
            conn, _ = self._srv.accept()
        except socket.timeout:
            return
        with conn:
            conn.settimeout(5)
            conn.recv(1024)                       # CONNECT
            conn.sendall(CONNACK_NOT_AUTHORISED)
            try:
                while conn.recv(1024):
                    pass
            except (socket.timeout, OSError):
                pass
        self._srv.close()


@pytest.fixture
def refused(plugin, mqtt_mod, secrets_mod, monkeypatch):
    monkeypatch.setattr(mqtt_mod, "mqtt", paho)          # real paho
    monkeypatch.setattr(secrets_mod, "MQTT_BROKER", "")
    monkeypatch.setattr(secrets_mod, "MQTT_PORT", None)
    monkeypatch.setattr(secrets_mod, "MQTT_USERNAME", "")
    monkeypatch.setattr(secrets_mod, "MQTT_PASSWORD", "")
    broker = RefusingBroker()
    plugin.pluginPrefs["mqtt_broker"] = "127.0.0.1"
    plugin.pluginPrefs["mqtt_port"]   = str(broker.port)
    plugin.msg_queue = queue.Queue()
    calls = []
    real = plugin._on_mqtt_disconnect

    def spy(*args, **kwargs):
        calls.append(args)
        return real(*args, **kwargs)

    monkeypatch.setattr(plugin, "_on_mqtt_disconnect", spy)
    plugin._start_mqtt()
    deadline = time.time() + 5
    while not calls and time.time() < deadline:
        time.sleep(0.02)
    plugin._stop_mqtt()
    queued = []
    while not plugin.msg_queue.empty():
        queued.append(plugin.msg_queue.get_nowait())
    return calls, queued


def test_paho_really_calls_on_disconnect_after_a_refusal(refused):
    """The premise: without it, the next test could pass for nothing."""
    calls, _queued = refused
    assert calls, "paho never called on_disconnect after the refusal"


def test_only_the_refusal_reaches_the_main_thread(refused):
    _calls, queued = refused
    topics = [item[0] for item in queued]
    assert topics.count("__error__") == 1, queued
    assert "Not authorized" in queued[topics.index("__error__")][1]["msg"]
    assert "__disconnected__" not in topics, queued
