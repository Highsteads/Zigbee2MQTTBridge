#! /usr/bin/env python
# -*- coding: utf-8 -*-
# Filename:    test_bridge_actions_with_a_gone_bridge.py
# Description: The bridge actions say so when the bridge chosen in them is
#              no longer configured, instead of doing nothing in silence.
# Author:      CliveS & Claude Opus 5.5
# Date:        07-12-2026
# Version:     1.0
"""Finding 103 of the 07-12-2026 deep review: after a topic prefix changes, a
scheduled Check for Missing Routers or Report Network Map stopped running and
said nothing, where Back Up zigbee2mqtt already warned."""

from types import SimpleNamespace

import pytest

PREFIX = "zigbee2mqtt"
GONE = "zigbee2mqtt_old"

ACTIONS = [("action_check_routers", "Check for Missing Routers", "coordinator_check"),
           ("action_network_map", "Report Network Map", "networkmap"),
           ("action_backup", "Back Up zigbee2mqtt", "backup")]


def _published(plugin, monkeypatch):
    out = []
    monkeypatch.setattr(plugin, "_publish", lambda t, p: out.append((t, p)) or True)
    return out


@pytest.mark.parametrize("method, title, _kind", ACTIONS)
def test_a_gone_bridge_is_named_once_and_nothing_is_sent(plugin, monkeypatch, logs,
                                                         method, title, _kind):
    out = _published(plugin, monkeypatch)
    getattr(plugin, method)(SimpleNamespace(props={"bridge": GONE}))
    assert out == []
    warned = logs.at("WARNING")
    assert warned == [f"{title}: the chosen bridge is no longer configured."], warned


@pytest.mark.parametrize("method, _title, kind", ACTIONS)
def test_a_configured_bridge_is_asked(plugin, monkeypatch, logs, method, _title, kind):
    out = _published(plugin, monkeypatch)
    getattr(plugin, method)(SimpleNamespace(props={"bridge": PREFIX}))
    assert [t for t, _ in out] == [f"{PREFIX}/bridge/request/{kind}"]
    assert logs.at("WARNING") == []
