#! /usr/bin/env python
# -*- coding: utf-8 -*-
# Filename:    test_set_up_again_reply.py
# Description: What the plugin says when zigbee2mqtt answers Set Up Device
#              Again. Setting a device up again puts its reporting back to
#              zigbee2mqtt's defaults, so the success line says so: a plug
#              whose reporting was set by hand otherwise goes quiet or coarse
#              with no word. Both lines are plain ASCII.
# Author:      CliveS & Claude Opus 5.5
# Date:        07-12-2026

PREFIX = "zigbee2mqtt"


def _set_up_again(plugin, make_device, make_action, monkeypatch, status, error=None):
    dev = make_device(2959, "Office Plug", "z2mRelay",
                      pluginProps={"friendly_name": "Office Plug",
                                   "ieee_address": "0x00124b00deadbe59",
                                   "mqtt_prefix": PREFIX})
    plugin.friendly_name_map[(PREFIX, "Office Plug")] = dev.id
    out = []
    monkeypatch.setattr(plugin, "_publish", lambda t, p: out.append((t, p)) or True)
    plugin.action_reconfigure_device(make_action(), dev)
    payload = {"status": status, "data": {"id": "0x00124b00deadbe59"},
               "transaction": out[0][1]["transaction"]}
    if error:
        payload["error"] = error
    plugin._process_message(f"{PREFIX}/bridge/response/device/configure", payload)


def test_the_success_line_says_hand_set_reporting_has_gone(plugin, make_device,
                                                           make_action, monkeypatch,
                                                           logs):
    _set_up_again(plugin, make_device, make_action, monkeypatch, "ok")
    said = [m for m in logs.at("INFO") if "Office Plug" in m and "has set it up" in m]
    assert len(said) == 1
    assert "reporting" in said[0] and "default" in said[0]
    assert said[0].isascii()
    assert logs.at("WARNING") == []


def test_the_failure_line_is_plain_ascii(plugin, make_device, make_action,
                                         monkeypatch, logs):
    _set_up_again(plugin, make_device, make_action, monkeypatch, "error",
                  error="Failed to configure (timeout)")
    warned = [m for m in logs.at("WARNING") if "Office Plug" in m]
    assert len(warned) == 1
    assert "could not set it up again" in warned[0]
    assert "Failed to configure (timeout)" in warned[0]
    assert warned[0].isascii()
