#! /usr/bin/env python
# -*- coding: utf-8 -*-
# Filename:    test_orphan_report_waits_for_each_list.py
# Description: Report Orphaned Devices judges a device only once its own
#              bridge's device list has arrived, and says which bridge it
#              could not check.
# Author:      CliveS & Claude Opus 5.5
# Date:        07-12-2026
# Version:     1.0
"""Finding 101 of the 07-12-2026 deep review: run soon after a start, with one
bridge's list in and the other's not, the report told the person to review
and delete every working device on the second bridge. Devices disabled in
zigbee2mqtt are listed apart already (finding 146, tested in
test_device_creation.py). Addresses are made up."""

PREFIX = "zigbee2mqtt"
GARAGE = "zigbee2mqtt_garage"


def _device(make_device, dev_id, name, ieee, prefix):
    return make_device(dev_id, name, "z2mRelay",
                       pluginProps={"friendly_name": name, "ieee_address": ieee,
                                    "mqtt_prefix": prefix})


def _known(ieee, name, prefix):
    return {"ieee_address": ieee, "friendly_name": name, "_mqtt_prefix": prefix}


def _two_bridges(plugin, make_device):
    """The house list is in; the garage's has not arrived yet."""
    plugin.pluginPrefs["mqtt_garage_topic_prefix"] = GARAGE
    _device(make_device, 6301, "Hall Plug", "0x00124b00deadbe31", PREFIX)
    _device(make_device, 6302, "Old Plug", "0x00124b00deadbe32", PREFIX)
    _device(make_device, 6303, "Garage Plug", "0x00124b00deadbe33", GARAGE)
    _device(make_device, 6304, "Garage Light", "0x00124b00deadbe34", GARAGE)
    plugin.bridge_devices = {
        "0x00124b00deadbe31": _known("0x00124b00deadbe31", "Hall Plug", PREFIX)}
    plugin._device_baseline.add(PREFIX)


def test_a_bridge_whose_list_has_not_arrived_is_not_judged(plugin, make_device, logs):
    _two_bridges(plugin, make_device)
    plugin.report_orphaned_devices()
    warned = logs.at("WARNING")
    text = "\n".join(warned)
    assert "Old Plug" in text, "the house bridge's gone device is still reported"
    assert "Garage Plug" not in text and "Garage Light" not in text
    assert "1 orphaned device(s)" in text
    waiting = [m for m in warned if "has not sent its device list" in m]
    assert waiting == [
        f"zigbee2mqtt on '{GARAGE}' has not sent its device list since the plugin "
        f"started, so 2 devices on it were not checked. Run 'Refresh Device List "
        f"from MQTT', then try again."]


def test_one_device_waiting_is_said_in_the_singular(plugin, make_device, logs):
    plugin.pluginPrefs["mqtt_garage_topic_prefix"] = GARAGE
    _device(make_device, 6301, "Hall Plug", "0x00124b00deadbe31", PREFIX)
    _device(make_device, 6303, "Garage Plug", "0x00124b00deadbe33", GARAGE)
    plugin.bridge_devices = {
        "0x00124b00deadbe31": _known("0x00124b00deadbe31", "Hall Plug", PREFIX)}
    plugin._device_baseline.add(PREFIX)
    plugin.report_orphaned_devices()
    assert any("so 1 device on it was not checked" in m for m in logs.at("WARNING"))
    assert "No orphaned devices among the plugin devices checked (1 of 2)" \
        in logs.at("INFO")


def test_once_the_list_arrives_its_gone_devices_are_reported(plugin, make_device, logs):
    _two_bridges(plugin, make_device)
    plugin.bridge_devices["0x00124b00deadbe33"] = _known(
        "0x00124b00deadbe33", "Garage Plug", GARAGE)
    plugin._device_baseline.add(GARAGE)
    plugin.report_orphaned_devices()
    text = "\n".join(logs.at("WARNING"))
    assert "Garage Light" in text and "Garage Plug" not in text
    assert "has not sent its device list" not in text
    assert "2 orphaned device(s)" in text


def test_nothing_orphaned_says_how_many_were_checked(plugin, make_device, logs):
    _two_bridges(plugin, make_device)
    plugin.bridge_devices["0x00124b00deadbe32"] = _known(
        "0x00124b00deadbe32", "Old Plug", PREFIX)
    plugin.report_orphaned_devices()
    assert "No orphaned devices among the plugin devices checked (2 of 4)" \
        in logs.at("INFO")


def test_a_device_on_a_bridge_no_longer_configured_is_still_judged(plugin, make_device,
                                                                   logs):
    """Its bridge will never send a list, so waiting for one would hide it."""
    _two_bridges(plugin, make_device)
    _device(make_device, 6305, "Shed Plug", "0x00124b00deadbe35", "zigbee2mqtt_shed")
    plugin.report_orphaned_devices()
    text = "\n".join(logs.at("WARNING"))
    assert "Shed Plug" in text and "zigbee2mqtt_shed" not in text.split("orphaned")[0]


def test_the_report_lines_are_plain_ascii(plugin, make_device, logs):
    _two_bridges(plugin, make_device)
    plugin.report_orphaned_devices()
    plugin.bridge_devices = {}
    plugin.report_orphaned_devices()
    for line in logs.event_messages:
        assert line.isascii(), line
