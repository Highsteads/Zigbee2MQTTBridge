#! /usr/bin/env python
# -*- coding: utf-8 -*-
# Filename:    conftest.py
# Description: Shared pytest fixtures. Installs the indigo module stub BEFORE
#              plugin.py is imported anywhere in the test session, then
#              imports the plugin module and exposes it as a fixture.
# Author:      CliveS & Claude Opus 4.7
# Date:        25-05-2026

from __future__ import annotations

import errno
import ipaddress
import itertools
import os
import socket
import sys
import threading
import time
import types
from pathlib import Path

import pytest

# ── No test reaches the house (deep review 07-12-2026, finding 126) ──────────
#
# plugin.py imports z2m_secrets, which reads IndigoSecrets.py from the Indigo
# server's own folder by its full path. On the server that is the house's
# broker and its password, and with paho importable, a test that reached
# _start_mqtt (startup, wake_up, a Configure save, a rebuild) could connect to
# the real broker and drive real devices. So, before the plugin is imported:
#
# - IndigoSecrets is a module MADE UP here with every key blank. It is never a
#   copy of the real file, which is never opened.
# - Every socket that tries to reach anything but this machine is refused, and
#   the test that tried fails (see _no_test_reaches_the_network below). A fake
#   broker on 127.0.0.1, as the real-paho tests use, is still allowed.

SECRETS_STUB = types.ModuleType("IndigoSecrets")
SECRETS_STUB.__doc__       = "Made up by tests/conftest.py: every key blank."
SECRETS_STUB.MQTT_BROKER   = ""
SECRETS_STUB.MQTT_PORT     = ""
SECRETS_STUB.MQTT_USERNAME = ""
SECRETS_STUB.MQTT_PASSWORD = ""
SECRETS_STUB.MADE_UP_BY_THE_TESTS = True
sys.modules["IndigoSecrets"] = SECRETS_STUB


class NetworkRefused(ConnectionRefusedError):
    """A test tried to reach something other than this machine."""


# Every refused attempt this session: (what, where, thread name). paho's own
# thread adds to it, hence the lock.
REFUSED_CONNECTIONS = []
_refused_lock = threading.Lock()

_real_connect     = socket.socket.connect
_real_connect_ex  = socket.socket.connect_ex
_real_sendto      = socket.socket.sendto
_real_getaddrinfo = socket.getaddrinfo
_real_gethostbyname = socket.gethostbyname


def _local_host(host):
    """True for this machine: 'localhost' or a loopback address."""
    if isinstance(host, (bytes, bytearray)):
        host = bytes(host).decode("ascii", "replace")
    host = str(host)
    if host.lower() == "localhost":
        return True
    try:
        return ipaddress.ip_address(host.split("%", 1)[0]).is_loopback
    except ValueError:
        return False


def _local_address(address):
    """True for a socket address on this machine. A str or bytes address is
    a Unix socket's file path."""
    if isinstance(address, (str, bytes, bytearray)):
        return True
    try:
        return _local_host(address[0])
    except (TypeError, IndexError, KeyError):
        return False


def _numeric_or_local(host):
    """True when looking `host` up asks no name server: no name at all, this
    machine, or an address written as numbers (the connect is checked
    afterwards on its own)."""
    if host is None or host in ("", b""):
        return True
    if _local_host(host):
        return True
    text = bytes(host).decode("ascii", "replace") \
        if isinstance(host, (bytes, bytearray)) else str(host)
    try:
        ipaddress.ip_address(text.split("%", 1)[0])
        return True
    except ValueError:
        return False


def _refuse(what, where):
    with _refused_lock:
        REFUSED_CONNECTIONS.append((what, repr(where),
                                    threading.current_thread().name))
    raise NetworkRefused(errno.ECONNREFUSED,
                         f"tests may not reach the network: {what} {where!r} "
                         f"was refused by tests/conftest.py")


def _guarded_connect(self, address):
    if not _local_address(address):
        _refuse("connect to", address)
    return _real_connect(self, address)


def _guarded_connect_ex(self, address):
    if not _local_address(address):
        try:
            _refuse("connect to", address)
        except NetworkRefused:
            return errno.ECONNREFUSED
    return _real_connect_ex(self, address)


def _guarded_sendto(self, data, *args):
    if args and not _local_address(args[-1]):
        _refuse("send to", args[-1])
    return _real_sendto(self, data, *args)


def _guarded_getaddrinfo(host, *args, **kwargs):
    if not _numeric_or_local(host):
        _refuse("look up", host)
    return _real_getaddrinfo(host, *args, **kwargs)


def _guarded_gethostbyname(host):
    if not _numeric_or_local(host):
        _refuse("look up", host)
    return _real_gethostbyname(host)


socket.socket.connect    = _guarded_connect
socket.socket.connect_ex = _guarded_connect_ex
socket.socket.sendto     = _guarded_sendto
socket.getaddrinfo       = _guarded_getaddrinfo
socket.gethostbyname     = _guarded_gethostbyname

# ── Install indigo stub BEFORE any test imports plugin.py ────────────────────

THIS = Path(__file__).resolve()
TESTS_DIR  = THIS.parent
REPO_ROOT  = TESTS_DIR.parent
SERVER_DIR = REPO_ROOT / "Zigbee2MQTTBridge.indigoPlugin" / "Contents" / "Server Plugin"

# Stub goes on sys.path so `from indigo_stub import install` works
sys.path.insert(0, str(TESTS_DIR))
# Plugin source dir so `import plugin` resolves
sys.path.insert(0, str(SERVER_DIR))

from indigo_stub import install as install_indigo_stub  # noqa: E402

install_indigo_stub()

# Indigo's plugin lives in a path Python won't import as a normal module name
# unless we tweak this — and plugin.py expects ``os.getcwd()`` to be the
# Server Plugin dir at import time (for ``from plugin_utils import …``).
os.chdir(str(SERVER_DIR))

import plugin as plugin_module  # noqa: E402


# ── Fixtures ─────────────────────────────────────────────────────────────────

@pytest.fixture(autouse=True)
def _no_test_reaches_the_network(request, monkeypatch):
    """Every test starts with the made-up secrets, whatever an earlier test
    did to them, and fails if anything in it tried to reach the network
    (finding 126). The refusal alone is not enough: paho meets it on its own
    thread and quietly tries again, so a test could pass while it tried. A
    test marked ``expects_refused_connection`` asserts on the refusal itself.

    An attempt by a thread an earlier test left running is counted against
    the test running at the time; the thread name in the failure says so."""
    import z2m_secrets
    for key in ("MQTT_BROKER", "MQTT_PORT", "MQTT_USERNAME", "MQTT_PASSWORD"):
        monkeypatch.setattr(z2m_secrets, key, "")
    monkeypatch.setitem(sys.modules, "IndigoSecrets", SECRETS_STUB)
    start = refused_count()
    yield
    fail_if_it_tried(start, expected=bool(
        request.node.get_closest_marker("expects_refused_connection")))


def refused_count():
    """How many attempts to reach the network have been refused so far."""
    with _refused_lock:
        return len(REFUSED_CONNECTIONS)


def fail_if_it_tried(start, expected=False):
    """Fail the running test if anything was refused since `start`, unless
    the test expected it. Kept apart from the fixture so a test can prove
    that it fails."""
    with _refused_lock:
        attempts = REFUSED_CONNECTIONS[start:]
    if attempts and not expected:
        pytest.fail("a test tried to reach the network, which tests may not do "
                    f"(what, where, thread): {attempts}")


_install_runs = itertools.count(1)


@pytest.fixture(autouse=True)
def _install_folder_in_scratch(tmp_path_factory):
    """indigo.server.getInstallFolderPath() inside this test's own scratch
    folder, under pytest's temporary folder (finding 133). The default backup
    folder sits beside it, so a test that saves a backup without a Backup
    Folder setting writes it there, never to a shared folder such as /tmp,
    and never where another test looks. Nothing is made unless written to."""
    import indigo
    base = tmp_path_factory.getbasetemp() / "indigo-servers" / f"test{next(_install_runs)}"
    indigo.server.install_folder = str(base / "Indigo 2025.2")
    yield
    indigo.server.install_folder = None



@pytest.fixture
def local_time_zone():
    """Call it with a zone name to run the rest of the test with the Mac's
    local time in that zone. Put back afterwards. A test of local time must
    pin its zone, or it passes or fails by where it runs (finding 131)."""
    if not hasattr(time, "tzset"):
        pytest.skip("this platform cannot change its time zone")
    before = os.environ.get("TZ")

    def use(zone):
        os.environ["TZ"] = zone
        time.tzset()

    yield use
    if before is None:
        os.environ.pop("TZ", None)
    else:
        os.environ["TZ"] = before
    time.tzset()

@pytest.fixture(autouse=True)
def _isolate_device_registry():
    """Clear devices the PLUGIN created between tests.

    make_device removes what it made, but devices created through
    indigo.device.create (secondary devices, reclassify) are invisible to it
    and used to accumulate — which made a name-clash test see leftovers from
    three earlier tests and assert on the wrong suffix.
    """
    import indigo
    before = set(indigo.devices._by_id)
    yield
    for dev_id in set(indigo.devices._by_id) - before:
        indigo.devices._by_id.pop(dev_id, None)
    if hasattr(indigo.device, "groups"):
        indigo.device.groups.clear()
    # What a Change Device Type test set on the shared stub goes with it.
    indigo.triggers.clear()
    for name in ("refuse_type_change", "ignore_type_change",
                 "type_change_adds_states", "type_changes"):
        indigo.device.__dict__.pop(name, None)


@pytest.fixture(autouse=True)
def _unbind_the_plugin():
    """Each Plugin binds itself to z2m_helpers.log() (its timestamp choice and
    its own log file, findings 108 and 109). Unbind after every test, so one
    test's plugin never decides how a later test's lines are written."""
    import z2m_helpers
    yield
    z2m_helpers._BOUND.clear()


@pytest.fixture(autouse=True)
def _batches_are_whole_or_nothing(request, monkeypatch):
    """Every test runs with the stub refusing a batch of state writes that
    holds a value of the wrong type for its state, as real Indigo does (P3
    audit, N4). A test that drops one fails, unless it is marked
    ``expects_dropped_batch`` and asserts on the drop itself."""
    from indigo_stub import FakeDevice
    monkeypatch.setattr(FakeDevice, "typed_batches", True)
    monkeypatch.setattr(FakeDevice, "all_dropped_batches", [])
    yield
    dropped = list(FakeDevice.all_dropped_batches)
    if dropped and not request.node.get_closest_marker("expects_dropped_batch"):
        pytest.fail("real Indigo would have refused a whole batch of state "
                    f"writes: {dropped}")


@pytest.fixture
def plugin_mod():
    """The imported plugin module — for tests of module-level helpers."""
    return plugin_module


@pytest.fixture
def plugin():
    """A fresh Plugin instance with default prefs. State is per-test."""
    p = plugin_module.Plugin(
        pluginId          = "com.clives.indigoplugin.z2mbridge",
        pluginDisplayName = "Zigbee2MQTT Bridge",
        pluginVersion     = "test",   # fixture version — not a real release number
        pluginPrefs       = {"mqtt_topic_prefix": "zigbee2mqtt"},
    )
    yield p


@pytest.fixture
def helpers_mod():
    """The module that OWNS log().

    Patch logging here, never on plugin.py. Since the v2.2.0 split the plugin
    is several modules and each calls log through z2m_helpers, so this is the
    single place a patch takes effect everywhere. Patching plugin.py would
    silently miss every mixin — which is exactly what happened when the split
    first landed.
    """
    import z2m_helpers
    return z2m_helpers


class _LogCapture:
    """What a piece of plugin code said, split by WHERE it said it.

    ``event``    - (level, message) pairs that reached the shared Indigo Event
                   Log through z2m_helpers.log(). Every WARNING and ERROR must
                   be here: Log_Error_Watch.py reads the Event Log and nothing
                   else, so a fault that only lands in the plugin's own file is
                   a fault nobody is watching.
    ``activity`` - messages routed through z2m_helpers.log_activity(), i.e.
                   routine narration written to the plugin's own log file.

    Assert on both. A test that only checks a line is absent from ``event``
    passes just as happily when the line was deleted outright, and the whole
    point of the split is that nothing was lost.
    """

    def __init__(self):
        self.event    = []
        self.activity = []

    # -- Event Log ----------------------------------------------------------
    @property
    def event_messages(self):
        return [m for _, m in self.event]

    def at(self, level):
        return [m for lvl, m in self.event if lvl == level]

    def event_has(self, needle, level=None):
        rows = self.event if level is None else [r for r in self.event if r[0] == level]
        return any(needle in m for _, m in rows)

    # -- the plugin's own log -----------------------------------------------
    def activity_has(self, needle):
        return any(needle in m for m in self.activity)


@pytest.fixture
def logs(monkeypatch):
    """Capture both logging channels at their single owner, z2m_helpers.

    log_activity is WRAPPED rather than replaced, so the real routing still
    runs underneath: with log_activity_to_event_log set, the line correctly
    shows up in BOTH lists, and a test can prove the opt-in works.
    """
    import z2m_helpers

    cap = _LogCapture()
    real_activity = z2m_helpers.log_activity

    def _log(message, level="INFO"):
        cap.event.append((level, str(message)))

    def _log_activity(plugin, message):
        cap.activity.append(str(message))
        return real_activity(plugin, message)

    monkeypatch.setattr(z2m_helpers, "log", _log)
    monkeypatch.setattr(z2m_helpers, "log_activity", _log_activity)
    return cap


@pytest.fixture
def secrets_mod():
    """The module that OWNS the MQTT credentials.

    Same reasoning as helpers_mod: z2m_mqtt reads them through the module
    rather than importing the names, so this is the one place a patch lands.
    """
    import z2m_secrets
    return z2m_secrets


@pytest.fixture
def mqtt_mod():
    """The module that OWNS the paho client handle (z2m_mqtt.mqtt)."""
    import z2m_mqtt
    return z2m_mqtt


@pytest.fixture
def make_device():
    """Factory: build a FakeDevice and register it in the indigo.devices stub."""
    import indigo  # the stub
    from indigo_stub import FakeDevice

    created = []

    def _make(id, name, deviceTypeId, **kwargs):
        dev = FakeDevice(id=id, name=name, deviceTypeId=deviceTypeId, **kwargs)
        indigo.devices.add(dev)
        created.append(dev)
        return dev

    yield _make

    # cleanup
    for dev in created:
        indigo.devices._by_id.pop(dev.id, None)


# ── Fixture exposes (real-world payload samples) ─────────────────────────────

# Minimal canonical zigbee2mqtt `exposes` arrays representing the device
# classes the plugin can recognise. Modelled on real payloads from z2m docs.

EXPOSES_LIGHT_CT = [{
    "type": "light",
    "features": [
        {"name": "state",       "type": "binary",  "access": 7,
         "value_on": "ON", "value_off": "OFF"},
        {"name": "brightness",  "type": "numeric", "access": 7,
         "value_min": 0, "value_max": 254},
        {"name": "color_temp",  "type": "numeric", "access": 7,
         "value_min": 153, "value_max": 500},
    ],
}, {"name": "linkquality", "type": "numeric", "access": 1}]

EXPOSES_LIGHT_RGB_CT = [{
    "type": "light",
    "features": [
        {"name": "state",       "type": "binary",  "access": 7,
         "value_on": "ON", "value_off": "OFF"},
        {"name": "brightness",  "type": "numeric", "access": 7,
         "value_min": 0, "value_max": 254},
        {"name": "color_temp",  "type": "numeric", "access": 7,
         "value_min": 153, "value_max": 500},
        {"name": "color_xy",    "type": "composite", "access": 7,
         "features": [
            {"name": "x", "type": "numeric"},
            {"name": "y", "type": "numeric"},
         ]},
    ],
}]

EXPOSES_RELAY = [{
    "type": "switch",
    "features": [
        {"name": "state", "type": "binary", "access": 7,
         "value_on": "ON", "value_off": "OFF"},
    ],
}, {"name": "linkquality", "type": "numeric", "access": 1}]

EXPOSES_RELAY_WITH_POWER = [{
    "type": "switch",
    "features": [
        {"name": "state", "type": "binary", "access": 7,
         "value_on": "ON", "value_off": "OFF"},
    ],
}, {"name": "power",  "type": "numeric", "access": 1},
   {"name": "energy", "type": "numeric", "access": 1},
   {"name": "linkquality", "type": "numeric", "access": 1}]

EXPOSES_CONTACT = [
    {"name": "contact",     "type": "binary", "access": 1,
     "value_on": False, "value_off": True},
    {"name": "battery",     "type": "numeric", "access": 1, "unit": "%"},
    {"name": "linkquality", "type": "numeric", "access": 1},
]

EXPOSES_OCCUPANCY = [
    {"name": "occupancy",   "type": "binary", "access": 1,
     "value_on": True,  "value_off": False},
    {"name": "illuminance_lux", "type": "numeric", "access": 1},
    {"name": "battery",     "type": "numeric", "access": 1},
    {"name": "linkquality", "type": "numeric", "access": 1},
]

EXPOSES_PRESENCE_MMWAVE = [
    {"name": "presence",    "type": "binary", "access": 1,
     "value_on": True, "value_off": False},
    {"name": "linkquality", "type": "numeric", "access": 1},
]

EXPOSES_WATER_LEAK = [
    {"name": "water_leak",  "type": "binary", "access": 1,
     "value_on": True, "value_off": False},
    {"name": "battery",     "type": "numeric", "access": 1},
    {"name": "linkquality", "type": "numeric", "access": 1},
]

EXPOSES_TEMP_HUMIDITY = [
    {"name": "temperature", "type": "numeric", "access": 1, "unit": "°C"},
    {"name": "humidity",    "type": "numeric", "access": 1, "unit": "%"},
    {"name": "pressure",    "type": "numeric", "access": 1, "unit": "hPa"},
    {"name": "battery",     "type": "numeric", "access": 1},
    {"name": "linkquality", "type": "numeric", "access": 1},
]

EXPOSES_COVER = [{
    "type": "cover",
    "features": [
        {"name": "state",    "type": "enum", "access": 7,
         "values": ["OPEN", "CLOSE", "STOP"]},
        {"name": "position", "type": "numeric", "access": 7,
         "value_min": 0, "value_max": 100},
    ],
}, {"name": "linkquality", "type": "numeric", "access": 1}]

EXPOSES_BUTTON = [
    {"name": "action", "type": "enum", "access": 1,
     "values": ["single", "double", "long", "hold", "release"]},
    {"name": "battery",     "type": "numeric", "access": 1},
    {"name": "linkquality", "type": "numeric", "access": 1},
]

EXPOSES_REPEATER_LQ_ONLY = [
    {"name": "linkquality", "type": "numeric", "access": 1},
]

EXPOSES_REPEATER_EMPTY: list = []

EXPOSES_MIXED_SENSOR = [
    {"name": "contact",     "type": "binary", "access": 1},
    {"name": "occupancy",   "type": "binary", "access": 1},
    {"name": "linkquality", "type": "numeric", "access": 1},
]


@pytest.fixture
def fixtures():
    """Bundle of named exposes payloads, accessed as ``fixtures.LIGHT_CT`` etc."""
    class _Fixtures: ...
    f = _Fixtures()
    f.LIGHT_CT             = EXPOSES_LIGHT_CT
    f.LIGHT_RGB_CT         = EXPOSES_LIGHT_RGB_CT
    f.RELAY                = EXPOSES_RELAY
    f.RELAY_WITH_POWER     = EXPOSES_RELAY_WITH_POWER
    f.CONTACT              = EXPOSES_CONTACT
    f.OCCUPANCY            = EXPOSES_OCCUPANCY
    f.PRESENCE_MMWAVE      = EXPOSES_PRESENCE_MMWAVE
    f.WATER_LEAK           = EXPOSES_WATER_LEAK
    f.TEMP_HUMIDITY        = EXPOSES_TEMP_HUMIDITY
    f.COVER                = EXPOSES_COVER
    f.BUTTON               = EXPOSES_BUTTON
    f.REPEATER_LQ_ONLY     = EXPOSES_REPEATER_LQ_ONLY
    f.REPEATER_EMPTY       = EXPOSES_REPEATER_EMPTY
    f.MIXED_SENSOR         = EXPOSES_MIXED_SENSOR
    return f


# ── Action helper ────────────────────────────────────────────────────────────

class FakeAction:
    """Stand-in for the action object Indigo passes to actionControl* methods."""

    def __init__(self, deviceAction=None, sensorAction=None,
                 actionValue=None, props=None):
        self.deviceAction = deviceAction
        self.sensorAction = sensorAction
        self.actionValue  = actionValue
        self.props        = props or {}


@pytest.fixture
def make_action():
    return FakeAction

# ── paho 2.x reason-code fake (v2.0.0 migration) ─────────────────────────────
# Lets the suite run without paho, which only the real-paho tests need (they
# skip without it): plugin.py's VERSION2 callbacks read
# reason_code.is_failure / .value / str(). Import in tests via
# `from conftest import FakeReasonCode`.

class FakeReasonCode:
    def __init__(self, value=0, name="Success", is_failure=False):
        self.value      = value
        self._name      = name
        self.is_failure = is_failure

    def __str__(self):
        return self._name

    def __int__(self):
        return self.value


RC_OK       = FakeReasonCode(0, "Success", False)
RC_BAD_AUTH = FakeReasonCode(134, "Bad user name or password", True)
RC_DROPPED  = FakeReasonCode(1, "Unspecified error", True)
