#! /usr/bin/env python
# -*- coding: utf-8 -*-
# Filename:    test_v2271_replaced_firmware.py
# Description: v2.27.1 - a copy retired by Replace a Device keeps the radio's
#              address, so the firmware check must not ask that radio twice,
#              and the firmware report and the update picker must not list it
#              twice. Built from the plugin's own marks (z2m_replace_marks),
#              the same prop Replace a Device writes on a retired copy.
# Author:      CliveS & Claude Fable 5.2
# Date:        17-12-2026
# Version:     1.0

import z2m_replace_marks as marks

PREFIX = "zigbee2mqtt"
IEEE = "0xrep1"


def _pair(plugin, make_device, state="available", marked=True):
    """The kept device and the copy Replace a Device retired: same radio."""
    props = {"friendly_name": "Kettle Plug", "ieee_address": IEEE,
             "mqtt_prefix": PREFIX}
    states = {"updateState": state, "updateInstalledVersion": "1",
              "updateLatestVersion": "2"}
    kept = make_device(8701, "Kettle Plug", "z2mRelay",
                       pluginProps=dict(props), states=dict(states))
    copy = make_device(8702, "Kettle Plug (retired copy)", "z2mRelay",
                       pluginProps=({**props, marks.REPLACED_PROP: "8701"} if marked else dict(props)),
                       states=dict(states))
    plugin.bridge_devices[IEEE] = {
        "ieee_address": IEEE, "friendly_name": "Kettle Plug",
        "_mqtt_prefix": PREFIX,
        "definition": {"supports_ota": True, "exposes": []}}
    return kept, copy


def test_a_retired_copy_is_not_asked_about_firmware(plugin, make_device,
                                                    monkeypatch):
    _pair(plugin, make_device)
    sent = []
    monkeypatch.setattr(plugin, "_publish", lambda t, p: sent.append(p) or True)
    plugin.check_firmware_updates()
    assert sent == [{"id": IEEE}], "one radio, asked once"


def test_a_retired_copy_is_not_listed_in_the_firmware_report(plugin, make_device,
                                                             logs):
    _pair(plugin, make_device)
    plugin.report_firmware_status()
    lines = [m for m in logs.event_messages if "Kettle Plug" in m]
    assert len([m for m in lines if "available" in m]) == 1
    assert not any("retired copy" in m for m in logs.event_messages)
    assert any("1 device(s) support updates" in m for m in logs.event_messages)


def test_a_retired_copy_is_not_offered_to_update(plugin, make_device):
    kept, _copy = _pair(plugin, make_device)
    rows = plugin.list_devices_with_updates()
    assert [r[0] for r in rows] == [str(kept.id)]


def test_a_device_that_is_not_retired_is_still_checked_and_listed(
        plugin, make_device, monkeypatch, logs):
    """The guard is the mark, not the address: with no mark both are real."""
    _pair(plugin, make_device, marked=False)
    sent = []
    monkeypatch.setattr(plugin, "_publish", lambda t, p: sent.append(p) or True)
    plugin.check_firmware_updates()
    assert len(sent) == 2
    assert len(plugin.list_devices_with_updates()) == 2


def test_a_retired_copy_is_not_a_reporting_radio_or_a_report_choice(plugin, make_device):
    kept, copy = _pair(plugin, make_device)
    assert plugin._reporting_radio(kept)
    assert not plugin._reporting_radio(copy)
    assert [r[0] for r in plugin.list_report_devices() if r[0].isdigit()] == [str(kept.id)]
