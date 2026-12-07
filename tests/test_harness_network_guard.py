#! /usr/bin/env python
# -*- coding: utf-8 -*-
# Filename:    test_harness_network_guard.py
# Description: The guard in tests/conftest.py that keeps every test away from
#              the house (deep review 07-12-2026, finding 126). The plugin
#              reads a made-up IndigoSecrets with every key blank, never the
#              real file, and a try to reach any other machine is refused and
#              fails the test that made it, even when the code that tried
#              swallowed the refusal, as paho does. These tests prove the
#              guard can fail before anything trusts it to pass.
# Author:      CliveS & Claude Opus 5.5
# Date:        07-12-2026

import errno
import os
import socket
import subprocess
import sys
import threading
import time

import pytest

import conftest

MADE_UP = ("192.0.2.10", 1883)      # RFC 5737 documentation range: no such host


def test_the_plugin_reads_the_made_up_secrets(secrets_mod):
    """The stub is made in conftest.py, never copied from the real file."""
    stub = conftest.SECRETS_STUB
    assert sys.modules["IndigoSecrets"] is stub
    assert secrets_mod._secrets is stub
    assert secrets_mod.LOAD_PROBLEM == ""
    assert not hasattr(stub, "__file__"), "a module loaded from a file"
    names = {n for n in vars(stub) if not n.startswith("__")}
    assert names == {"MQTT_BROKER", "MQTT_PORT", "MQTT_USERNAME", "MQTT_PASSWORD",
                     "MADE_UP_BY_THE_TESTS"}
    assert all(getattr(stub, n) == "" for n in names - {"MADE_UP_BY_THE_TESTS"})
    for key in ("MQTT_BROKER", "MQTT_PORT", "MQTT_USERNAME", "MQTT_PASSWORD"):
        assert getattr(secrets_mod, key) == ""


@pytest.mark.expects_refused_connection
def test_every_way_out_is_refused_and_counted():
    start = conftest.refused_count()
    with socket.socket() as s:
        s.settimeout(1)
        with pytest.raises(ConnectionRefusedError):
            s.connect(MADE_UP)
        assert s.connect_ex(MADE_UP) == errno.ECONNREFUSED
    with pytest.raises(ConnectionRefusedError):
        socket.create_connection(MADE_UP, timeout=1)
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as u:
        with pytest.raises(ConnectionRefusedError):
            u.sendto(b"x", ("192.0.2.10", 53))
    with pytest.raises(ConnectionRefusedError):
        socket.getaddrinfo("broker.example.invalid", 1883)
    with pytest.raises(ConnectionRefusedError):
        socket.gethostbyname("broker.example.invalid")
    tried = conftest.REFUSED_CONNECTIONS[start:]
    assert len(tried) == 6, tried
    assert [what for what, _where, _thread in tried] == [
        "connect to", "connect to", "connect to", "send to", "look up", "look up"]


def test_this_machine_is_still_allowed():
    """A fake broker on 127.0.0.1, as the real-paho tests use."""
    start = conftest.refused_count()
    with socket.socket() as server:
        server.bind(("127.0.0.1", 0))
        server.listen(1)
        port = server.getsockname()[1]
        with socket.create_connection(("localhost", port), timeout=2):
            pass
    assert socket.getaddrinfo("localhost", port)
    assert conftest.refused_count() == start


PROBE = '''
import socket
import threading

import pytest


def _try():
    s = socket.socket()
    s.settimeout(1)
    try:
        s.connect(("192.0.2.10", 1883))
    except OSError:
        pass              # what paho does: note it, try again later
    finally:
        s.close()


def test_swallowed_on_the_test_thread():
    _try()


def test_swallowed_on_another_thread():
    t = threading.Thread(target=_try, name="paho-stand-in")
    t.start()
    t.join(5)


@pytest.mark.expects_refused_connection
def test_expected():
    _try()


def test_no_try():
    pass
'''


def test_a_try_the_test_did_not_expect_fails_it(tmp_path):
    """Run a small suite under this conftest in a separate pytest. A try the
    code swallowed still fails its test, from whichever thread it came, and
    the marker lets a test that asserts on the refusal through."""
    (tmp_path / "test_probe.py").write_text(PROBE, encoding="utf-8")
    (tmp_path / "pytest.ini").write_text(
        "[pytest]\nmarkers =\n    expects_refused_connection: probe\n",
        encoding="utf-8")
    env = dict(os.environ)
    env["PYTHONPATH"] = os.pathsep.join(
        p for p in (str(conftest.TESTS_DIR), env.get("PYTHONPATH")) if p)
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    run = subprocess.run(
        [sys.executable, "-m", "pytest", "-p", "conftest", "-p", "no:cacheprovider",
         "-q", f"--basetemp={tmp_path / 'inner'}", str(tmp_path / "test_probe.py")],
        cwd=tmp_path, env=env, capture_output=True, text=True, timeout=120)
    out = run.stdout + run.stderr
    assert run.returncode == 1, out
    assert "ERROR at teardown of test_swallowed_on_the_test_thread" in out, out
    assert "ERROR at teardown of test_swallowed_on_another_thread" in out, out
    assert "a test tried to reach the network" in out and "paho-stand-in" in out
    assert "ERROR at teardown of test_expected" not in out
    assert "ERROR at teardown of test_no_try" not in out
    assert "4 passed, 2 errors" in out, out


@pytest.mark.expects_refused_connection
def test_the_plugin_with_real_paho_is_refused_on_pahos_thread(plugin, mqtt_mod,
                                                              secrets_mod,
                                                              monkeypatch):
    """The case the guard exists for: the plugin starts a real paho client
    with a broker set, and paho's own thread tries to connect."""
    paho = pytest.importorskip("paho.mqtt.client")
    if not hasattr(paho, "CallbackAPIVersion"):
        pytest.skip("paho 1.x installed; the plugin needs 2.x")
    monkeypatch.setattr(mqtt_mod, "mqtt", paho)
    monkeypatch.setattr(secrets_mod, "MQTT_BROKER", MADE_UP[0])
    monkeypatch.setattr(secrets_mod, "MQTT_PORT", str(MADE_UP[1]))
    start = conftest.refused_count()
    plugin._start_mqtt()
    try:
        deadline = time.time() + 5
        while conftest.refused_count() == start and time.time() < deadline:
            time.sleep(0.02)
    finally:
        plugin._stop_mqtt()
    tried = conftest.REFUSED_CONNECTIONS[start:]
    assert tried, "paho never tried, so this proves nothing"
    assert all(what == "connect to" and "192.0.2.10" in where
               for what, where, _thread in tried), tried
    assert all(thread != threading.main_thread().name for *_x, thread in tried)
