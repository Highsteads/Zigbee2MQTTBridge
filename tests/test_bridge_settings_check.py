#! /usr/bin/env python
# -*- coding: utf-8 -*-
# Filename:    test_bridge_settings_check.py
# Description: Test MQTT Connection reads each zigbee2mqtt's own settings from
#              its bridge/info and says, one line each, whether output,
#              retain, last_seen and availability suit the plugin, with the
#              zigbee2mqtt version and the coordinator's type and firmware.
#              Show Plugin Info and the coordinator show the versions. Read
#              only: nothing is asked of zigbee2mqtt.
# Author:      CliveS & Claude Opus 5.5
# Date:        07-12-2026
# Version:     1.0
"""Feature batch F1, gap 8. The payloads are made up in the shape of
zigbee2mqtt's documented bridge/info (docs mqtt_topics.md, 'bridge/info':
version, coordinator.type, coordinator.meta.revision, config without the
network key)."""

import time

import pytest

HOUSE  = "zigbee2mqtt"
SECOND = "zigbee2mqtt_2"


def _info(output="json", retain_off=False, last_seen="ISO_8601", avail=True,
          revision=20240710, version="2.6.3", ctype="zStack3x0"):
    advanced = {}
    if output is not None:
        advanced["output"] = output
    if last_seen is not None:
        advanced["last_seen"] = last_seen
    return {"version": version,
            "coordinator": {"ieee_address": "0x00124b00deadbe01", "type": ctype,
                            "meta": {"revision": revision, "transportrev": 2}},
            "config": {"advanced": advanced,
                       "mqtt": {"base_topic": HOUSE, "server": "mqtt://192.168.1.10",
                                "force_disable_retain": retain_off},
                       "availability": {"enabled": avail}}}


class _Client:
    def __init__(self):
        self.published = []

    def publish(self, topic, payload, qos=0):
        self.published.append((topic, payload))
        return type("_Info", (), {"rc": 0})()


def _healthy(plugin, prefixes=(HOUSE,)):
    # A fresh plugin per test, so setting these on the instance leaks nothing.
    plugin._effective_broker = lambda: "192.168.1.10"
    plugin.mqtt_client    = _Client()
    plugin.mqtt_connected = True
    plugin._msg_count_at_connect = 0
    plugin._msg_count = 5
    plugin.last_msg_ts = time.time()
    for prefix in prefixes:
        plugin._bridge_state_cache[prefix] = "online"
    return plugin.mqtt_client


def _lines(plugin):
    return [message for _level, message in plugin.logger.records]


def _run_test(plugin):
    plugin.logger.records.clear()
    plugin.testMqttConnection()
    return _lines(plugin)


def test_each_setting_gets_one_plain_line(plugin):
    client = _healthy(plugin)
    plugin._process_bridge_info(_info(), HOUSE)
    lines = _run_test(plugin)
    about = [m for m in lines if m.startswith(f"Bridge '{HOUSE}'")]
    assert any("zigbee2mqtt 2.6.3" in m and "zStack3x0" in m and "20240710" in m
               for m in about)
    assert any("output is json" in m for m in about)
    assert any("retain is not forced off" in m for m in about)
    assert any("last_seen is ISO_8601" in m for m in about)
    assert any("availability" in m and "is on" in m for m in about)
    assert len(about) == 5
    assert all(m.isascii() for m in about)
    assert any("Connection test PASSED" in m for m in lines)
    assert client.published == [], "a settings check must ask zigbee2mqtt nothing"


def test_attribute_only_output_fails_the_test(plugin):
    _healthy(plugin)
    plugin._process_bridge_info(_info(output="attribute"), HOUSE)
    lines = _run_test(plugin)
    assert any("output is attribute" in m and "json" in m for m in lines)
    assert any(level == "ERROR" and "output" in m for level, m in plugin.logger.records)


def test_attribute_and_json_output_is_fine(plugin):
    _healthy(plugin)
    plugin._process_bridge_info(_info(output="attribute_and_json"), HOUSE)
    lines = _run_test(plugin)
    assert any("Connection test PASSED" in m for m in lines)


def test_an_output_zigbee2mqtt_leaves_unset_is_its_default_json(plugin):
    _healthy(plugin)
    plugin._process_bridge_info(_info(output=None), HOUSE)
    lines = _run_test(plugin)
    assert any("output is not set" in m and "json" in m for m in lines)
    assert any("Connection test PASSED" in m for m in lines)


@pytest.mark.parametrize("value", [True, "true"])
def test_retain_forced_off_fails_the_test(plugin, value):
    _healthy(plugin)
    plugin._process_bridge_info(_info(retain_off=value), HOUSE)
    lines = _run_test(plugin)
    assert any("retain is forced off" in m for m in lines)
    assert any(level == "ERROR" and "retain" in m for level, m in plugin.logger.records)


@pytest.mark.parametrize("value", ["disable", None])
def test_last_seen_off_is_said_but_does_not_fail_the_test(plugin, value):
    _healthy(plugin)
    plugin._process_bridge_info(_info(last_seen=value), HOUSE)
    lines = _run_test(plugin)
    assert any("last_seen is off" in m and "Last Seen" in m for m in lines)
    assert any("Connection test PASSED" in m for m in lines)


def test_availability_off_gets_its_line_and_still_fails_as_before(plugin):
    _healthy(plugin)
    plugin._process_bridge_info(_info(avail=False), HOUSE)
    lines = _run_test(plugin)
    assert any(m.startswith(f"Bridge '{HOUSE}'") and "availability" in m
               and "disabled" in m for m in lines)
    assert any("Connection test FAILED" in m and "availability" in m for m in lines)


def test_a_bridge_whose_settings_have_not_arrived_says_so(plugin):
    _healthy(plugin)
    lines = _run_test(plugin)
    about = [m for m in lines if m.startswith(f"Bridge '{HOUSE}'")]
    assert len(about) == 1
    assert "has not sent its settings (bridge/info) yet" in about[0]
    assert not any("output is" in m for m in lines), "no guessing"


def test_each_bridge_gets_its_own_lines(plugin):
    plugin.pluginPrefs["mqtt_garage_topic_prefix"] = SECOND
    _healthy(plugin, (HOUSE, SECOND))
    plugin._process_bridge_info(_info(), HOUSE)
    plugin._process_bridge_info(_info(output="attribute", version="2.5.1"), SECOND)
    lines = _run_test(plugin)
    assert any(m.startswith(f"Bridge '{HOUSE}'") and "output is json" in m for m in lines)
    assert any(m.startswith(f"Bridge '{SECOND}'") and "output is attribute" in m
               for m in lines)
    assert any(m.startswith(f"Bridge '{SECOND}'") and "2.5.1" in m for m in lines)


@pytest.mark.parametrize("info", [
    {"version": 7, "coordinator": "zStack", "config": "not a dict"},
    {"coordinator": {"meta": "odd"}, "config": {"advanced": [], "mqtt": None}},
    {"config": {"advanced": {"output": {"nested": 1}, "last_seen": 5}}},
])
def test_odd_settings_are_refused_without_an_exception(plugin, info):
    _healthy(plugin)
    plugin._process_bridge_info(info, HOUSE)
    lines = _run_test(plugin)
    assert any(m.startswith(f"Bridge '{HOUSE}'") for m in lines)


def test_show_plugin_info_adds_the_versions(plugin):
    plugin.pluginPrefs["mqtt_garage_topic_prefix"] = SECOND
    plugin._process_bridge_info(_info(), HOUSE)
    extras = dict(plugin._banner_extras())
    assert "2.6.3" in extras[f"Z2M {HOUSE}:"]
    assert "20240710" in extras[f"Z2M {HOUSE}:"]
    assert extras[f"Z2M {SECOND}:"] == "bridge/info not received yet"


def test_the_coordinator_shows_the_firmware_revision(plugin, make_device):
    coord = make_device(7801, "Z2M Bridge", "z2mCoordinator",
                        pluginProps={"mqtt_prefix": HOUSE},
                        states={"version": "", "coordinator": "",
                                "coordinatorFirmware": "", "lastUpdate": ""})
    plugin.coordinator_map[HOUSE] = coord.id
    plugin._process_bridge_info(_info(revision="7.4.4.0 build 0"), HOUSE)
    assert coord.states["coordinatorFirmware"] == "7.4.4.0 build 0"
    assert coord.states["coordinator"] == "zStack3x0"


def test_an_existing_coordinator_is_given_the_new_states(plugin, make_device):
    """A coordinator made by an older version holds every older state but
    none of this version's, so starting it must register them once."""
    older = (plugin._V210_COORDINATOR_STATES + plugin._V213_COORDINATOR_STATES
             + plugin._V218_COORDINATOR_STATES + plugin._V219_COORDINATOR_STATES
             + plugin._ANNOUNCE_COORDINATOR_STATES)
    coord = make_device(7802, "Z2M Bridge", "z2mCoordinator",
                        pluginProps={"mqtt_prefix": HOUSE},
                        states={key: "" for key in older})
    plugin.deviceStartComm(coord)
    assert getattr(coord, "state_list_refreshes", 0) == 1
    assert set(plugin._F1_COORDINATOR_STATES) == {
        "coordinatorFirmware", "lowBatteryCount", "lowBatteryNames"}
