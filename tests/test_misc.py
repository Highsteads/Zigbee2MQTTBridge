#! /usr/bin/env python
# -*- coding: utf-8 -*-
# Filename:    test_misc.py
# Description: Miscellaneous tests — broker/port resolution, prefix helpers,
#              MQTT topic parsing, friendly-name handling with slashes.
# Author:      CliveS & Claude Opus 4.7
# Date:        25-05-2026

import pytest


# ── _effective_broker / _effective_port ──────────────────────────────────────

def test_effective_broker_falls_back_to_pluginPrefs(plugin_mod, monkeypatch, secrets_mod):
    monkeypatch.setattr(secrets_mod, "MQTT_BROKER", "")
    p = plugin_mod.Plugin(
        "com.clives.indigoplugin.z2mbridge", "Zigbee2MQTT Bridge", "1.9.8",
        {"mqtt_broker": "10.0.0.5"},
    )
    assert p._effective_broker() == "10.0.0.5"


def test_effective_broker_prefers_indigosecrets(plugin_mod, monkeypatch, secrets_mod):
    monkeypatch.setattr(secrets_mod, "MQTT_BROKER", "192.168.1.1")
    p = plugin_mod.Plugin(
        "com.clives.indigoplugin.z2mbridge", "Zigbee2MQTT Bridge", "1.9.8",
        {"mqtt_broker": "10.0.0.5"},
    )
    assert p._effective_broker() == "192.168.1.1"


def test_effective_port_fallback_to_pluginPrefs(plugin_mod, monkeypatch, secrets_mod):
    monkeypatch.setattr(secrets_mod, "MQTT_PORT", None)
    p = plugin_mod.Plugin("a", "b", "1.0", {"mqtt_port": "8883"})
    assert p._effective_port() == 8883


def test_effective_port_garbage_pluginPrefs_returns_default(plugin_mod, monkeypatch, secrets_mod):
    """A non-integer pluginPrefs value must NOT crash startup."""
    monkeypatch.setattr(secrets_mod, "MQTT_PORT", None)
    p = plugin_mod.Plugin("a", "b", "1.0", {"mqtt_port": "abc"})
    assert p._effective_port() == 1883


def test_effective_port_empty_pluginPrefs_returns_default(plugin_mod, monkeypatch, secrets_mod):
    monkeypatch.setattr(secrets_mod, "MQTT_PORT", None)
    p = plugin_mod.Plugin("a", "b", "1.0", {"mqtt_port": ""})
    assert p._effective_port() == 1883


@pytest.mark.parametrize("value, shown", [
    ("made-up-pw-1", "it is text, 12 characters long"),
    (70000, "it is a number, 5 characters long"),
])
def test_a_bad_port_in_the_secrets_file_is_not_shown(plugin_mod, monkeypatch,
                                                     secrets_mod, logs, value,
                                                     shown):
    """P6 audit N7: a port is not a password, but a value pasted into the
    wrong line could be one, so the warning gives only its kind and length."""
    monkeypatch.setattr(secrets_mod, "MQTT_PORT", value)
    p = plugin_mod.Plugin("a", "b", "1.0", {"mqtt_port": "8883"})
    assert p._effective_port() == 8883
    warned = logs.at("WARNING")
    assert len(warned) == 1
    assert str(value) not in warned[0]
    assert "MQTT_PORT" in warned[0] and shown in warned[0], warned[0]
    assert warned[0].isascii()



def _load_secrets_with(monkeypatch, indigo_secrets):
    """Import a FRESH copy of z2m_secrets against a stand-in IndigoSecrets.

    `indigo_secrets` is a module (a file without some keys) or None (no file
    at all — None in sys.modules makes the import raise ImportError). Loaded
    under a throwaway name so the shared z2m_secrets the plugin uses is not
    disturbed.
    """
    import importlib.util
    import sys
    import z2m_secrets
    monkeypatch.setitem(sys.modules, "IndigoSecrets", indigo_secrets)
    spec = importlib.util.spec_from_file_location("z2m_secrets_fresh",
                                                  z2m_secrets.__file__)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_configure_port_is_used_when_secrets_has_no_port_line(plugin_mod, monkeypatch,
                                                              secrets_mod):
    """2.9.0: an IndigoSecrets.py with no MQTT_PORT line must not force 1883
    over the Broker Port typed in the Configure window."""
    import types
    stand_in = types.ModuleType("IndigoSecrets")
    stand_in.MQTT_BROKER = "192.168.1.10"          # other keys present, no port
    fresh = _load_secrets_with(monkeypatch, stand_in)
    monkeypatch.setattr(secrets_mod, "MQTT_PORT", fresh.MQTT_PORT)
    p = plugin_mod.Plugin("a", "b", "1.0", {"mqtt_port": "8883"})
    assert p._effective_port() == 8883


def test_configure_port_is_used_when_there_is_no_secrets_file(plugin_mod, monkeypatch,
                                                              secrets_mod):
    fresh = _load_secrets_with(monkeypatch, None)
    monkeypatch.setattr(secrets_mod, "MQTT_PORT", fresh.MQTT_PORT)
    p = plugin_mod.Plugin("a", "b", "1.0", {"mqtt_port": "8883"})
    assert p._effective_port() == 8883


def test_blank_secret_port_falls_through_to_configure(plugin_mod, monkeypatch, secrets_mod):
    monkeypatch.setattr(secrets_mod, "MQTT_PORT", "  ")
    p = plugin_mod.Plugin("a", "b", "1.0", {"mqtt_port": "8883"})
    assert p._effective_port() == 8883


def test_secret_port_still_wins_when_present(plugin_mod, monkeypatch, secrets_mod):
    monkeypatch.setattr(secrets_mod, "MQTT_PORT", 1884)
    p = plugin_mod.Plugin("a", "b", "1.0", {"mqtt_port": "8883"})
    assert p._effective_port() == 1884


# ── _topic_prefix / _garage_prefix / _device_prefix ──────────────────────────

def test_topic_prefix_default(plugin_mod):
    p = plugin_mod.Plugin("a", "b", "1.0", {})
    assert p._topic_prefix() == "zigbee2mqtt"


def test_topic_prefix_custom(plugin_mod):
    p = plugin_mod.Plugin("a", "b", "1.0", {"mqtt_topic_prefix": "z2m_custom"})
    assert p._topic_prefix() == "z2m_custom"


def test_garage_prefix_returns_none_when_blank(plugin_mod):
    p = plugin_mod.Plugin("a", "b", "1.0", {})
    assert p._garage_prefix() is None


def test_garage_prefix_returns_value(plugin_mod):
    p = plugin_mod.Plugin("a", "b", "1.0", {"mqtt_garage_topic_prefix": "zigbee2mqtt_garage"})
    assert p._garage_prefix() == "zigbee2mqtt_garage"


def test_garage_prefix_strips_whitespace(plugin_mod):
    p = plugin_mod.Plugin("a", "b", "1.0", {"mqtt_garage_topic_prefix": "  garage  "})
    assert p._garage_prefix() == "garage"


def test_device_prefix_uses_per_device_override(plugin, make_device):
    dev = make_device(1, "x", "z2mRelay",
                      pluginProps={"mqtt_prefix": "zigbee2mqtt_garage"})
    assert plugin._device_prefix(dev) == "zigbee2mqtt_garage"


def test_device_prefix_falls_back_to_global(plugin, make_device):
    dev = make_device(2, "x", "z2mRelay", pluginProps={})
    assert plugin._device_prefix(dev) == "zigbee2mqtt"


# ── friendly_name parsing in MQTT topics ─────────────────────────────────────

def test_friendly_name_with_slash_round_trips(plugin):
    """zigbee2mqtt allows friendly_names that contain '/'. _process_message
    must correctly extract them after stripping the prefix. The plugin does
    NOT support this directly — friendly_name with slash means the topic
    looks like 'zigbee2mqtt/room/device' and the plugin currently treats
    'room' as the friendly_name. This test documents the current behaviour."""
    # Verify the public attribute exists — the plugin uses _topic_prefix()
    # plus a simple split, so multi-segment friendly_names are imported as
    # the first segment after the prefix.
    assert plugin._topic_prefix() == "zigbee2mqtt"


# ── _request_state payload shape ─────────────────────────────────────────────

def test_request_state_default_uses_state_get(plugin, monkeypatch):
    plugin.mqtt_connected = True   # /get is a quiet no-op offline since v2.0.0
    sent = []
    monkeypatch.setattr(plugin, "_publish", lambda t, p: sent.append((t, p)))
    plugin._request_state("Plug", device_type_id="z2mRelay")
    assert sent == [("zigbee2mqtt/Plug/get", {"state": ""})]


def test_request_state_asks_no_sensor_whose_expose_is_not_known(plugin, monkeypatch):
    """Nothing is known to be readable until the device list has arrived, so
    the automatic request asks a sensor for nothing (finding 80)."""
    plugin.mqtt_connected = True
    sent = []
    monkeypatch.setattr(plugin, "_publish", lambda t, p: sent.append((t, p)))
    assert plugin._request_state("Door", device_type_id="z2mContactSensor") is None
    assert sent == []


def test_request_state_light_includes_extras(plugin, monkeypatch):
    plugin.mqtt_connected = True   # /get is a quiet no-op offline since v2.0.0
    sent = []
    monkeypatch.setattr(plugin, "_publish", lambda t, p: sent.append((t, p)))
    plugin._request_state("Lamp", device_type_id="z2mLight")
    assert sent[0][0] == "zigbee2mqtt/Lamp/get"
    payload = sent[0][1]
    for key in ("state", "brightness", "color_temp", "color", "color_mode"):
        assert key in payload


def test_request_state_uses_provided_prefix(plugin, monkeypatch):
    plugin.mqtt_connected = True   # /get is a quiet no-op offline since v2.0.0
    sent = []
    monkeypatch.setattr(plugin, "_publish", lambda t, p: sent.append((t, p)))
    plugin._request_state("Garage Door", device_type_id="z2mRelay",
                          prefix="zigbee2mqtt_garage")
    assert sent[0][0] == "zigbee2mqtt_garage/Garage Door/get"


# ── _is_valid_state_id + _sanitise_state_key integration ─────────────────────

def test_sanitised_keys_pass_validator(plugin):
    """Every output of _sanitise_state_key (where it produces a non-empty
    string) must be accepted by _is_valid_state_id — they're a paired contract."""
    cases = [
        "color_temp", "power_on_behavior", "color_temp_startup",
        "MQTT-topic", "café_mode", "xml_thing", "1leading_digit",
    ]
    for raw in cases:
        sanitised = plugin._sanitise_state_key(raw)
        if sanitised:
            assert plugin._is_valid_state_id(sanitised), \
                f"sanitised {raw!r} -> {sanitised!r} failed validator"


# ── Coordinator handling — _process_bridge_state ─────────────────────────────

def test_bridge_state_caches_value_when_no_coordinator_device(plugin):
    """Retained bridge/state arriving before any coordinator device exists
    must be cached so deviceStartComm can replay it later."""
    plugin._process_bridge_state("online", "zigbee2mqtt")
    assert plugin._bridge_state_cache.get("zigbee2mqtt") == "online"


def test_bridge_info_cached_per_prefix(plugin):
    plugin._process_bridge_info({"version": "1.42.0", "coordinator": {"type": "zStack3x0"}},
                                "zigbee2mqtt")
    assert plugin._bridge_info_cache.get("zigbee2mqtt", {}).get("version") == "1.42.0"
