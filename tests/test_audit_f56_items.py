#! /usr/bin/env python
# -*- coding: utf-8 -*-
# Filename:    test_audit_f56_items.py
# Description: Guards for two faults the 2.25.0 audit found before release.
#              N1: "fanMode" was added to the reserved state names, so a fan
#              or air purifier's fan_mode report moved to a new state and
#              triggers on its fanMode stopped firing with no word.
#              N2: a copy retired by Replace a Device was still healed to,
#              listed as holding a radio, and counted as holding a name.
# Author:      CliveS & Claude Opus 5.5
# Date:        08-12-2026
# Version:     1.1

import indigo

IEEE_NEW = "0x00124b0000aaaa01"      # made-up addresses
IEEE_OLD = "0x00124b0000bbbb02"


def test_a_fan_mode_report_on_a_non_thermostat_keeps_its_fanmode_state(plugin):
    assert plugin._sanitise_state_key("fan_mode") == "fanMode"


def _copy(make_device, id, name, fname, ieee):
    return make_device(id, name, "z2mRelay", pluginProps={
        "friendly_name": fname, "ieee_address": ieee,
        "mqtt_prefix": "zigbee2mqtt", "replaced_by": "8701"})


def test_a_retired_copy_is_never_healed_to_a_live_radio(plugin, make_device):
    copy = _copy(make_device, 9401, "Plug (replaced, safe to delete)",
                 "Plug Spare", IEEE_OLD)
    plugin.pluginPrefs["mqtt_topic_prefix"] = "zigbee2mqtt"
    cache = {IEEE_NEW: {"friendly_name": "Plug Spare",
                        "_mqtt_prefix": "zigbee2mqtt"}}
    assert plugin._heal_ieee_bindings(cache, "zigbee2mqtt") == 0
    assert indigo.devices[9401].pluginProps["ieee_address"] == IEEE_OLD
    assert plugin.ieee_map.get(IEEE_NEW) != copy.id


def test_a_retired_copy_holds_no_radio_and_no_name(plugin, make_device):
    _copy(make_device, 9402, "Lamp (replaced, safe to delete)",
          "Lamp Spare", IEEE_OLD)
    assert IEEE_OLD not in plugin._existing_radios()
    assert all(fname != "Lamp Spare"
               for _prefix, fname in plugin._get_existing_friendly_names())


def test_an_old_address_is_never_handed_back_to_a_retired_copy(plugin, make_device):
    """A device healed off an address hands it to whichever device still
    stores it, but never to a copy Replace a Device retired (short audit M3)."""
    live = make_device(9403, "Hall Plug", "z2mRelay", pluginProps={
        "friendly_name": "Hall Plug", "ieee_address": IEEE_OLD,
        "mqtt_prefix": "zigbee2mqtt"})
    _copy(make_device, 9404, "Hall Plug (replaced, safe to delete)",
          "Hall Plug Old", IEEE_OLD)
    plugin.pluginPrefs["mqtt_topic_prefix"] = "zigbee2mqtt"
    plugin.ieee_map[IEEE_OLD] = live.id
    cache = {IEEE_NEW: {"friendly_name": "Hall Plug",
                        "_mqtt_prefix": "zigbee2mqtt"}}
    assert plugin._heal_ieee_bindings(cache, "zigbee2mqtt") == 1
    assert plugin.ieee_map.get(IEEE_NEW) == live.id
    assert IEEE_OLD not in plugin.ieee_map
