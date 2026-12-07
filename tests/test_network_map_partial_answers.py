#! /usr/bin/env python
# -*- coding: utf-8 -*-
# Filename:    test_network_map_partial_answers.py
# Description: Report Network Map reads a router's `failed` list as
#              zigbee2mqtt means it, never shows an unknown link strength as
#              0, and its all-clear line claims only what it checked.
# Author:      CliveS & Claude Opus 5.5
# Date:        07-12-2026
# Version:     1.0
"""Findings 98 and 104 of the 07-12-2026 deep review.

zigbee2mqtt's networkMap.ts gives every router a `failed` list: "lqi" when
its neighbour table did not arrive, "routingTable" when its routing table did
not. Only the first leaves its links missing. End devices carry no `failed`.
Names and addresses are made up.
"""

import pytest

import z2m_network_map as nm

PREFIX = "zigbee2mqtt"
COORD, HALL, LOFT = "0xc0", "0xr1", "0xr2"
DOOR, BOILER = "0xe1", "0xe2"


def _node(ieee, name, kind, **extra):
    node = {"ieeeAddr": ieee, "friendlyName": name, "type": kind}
    node.update(extra)
    return node


def _link(source, target, lqi, relationship):
    return {"source": {"ieeeAddr": source}, "target": {"ieeeAddr": target},
            "lqi": lqi, "relationship": relationship}


def _map(loft_failed, door_lqi=180, loft_heard=200):
    """The coordinator, two routers, and two sensors on the loft router."""
    return {"nodes": [_node(COORD, "Coordinator", "Coordinator"),
                      _node(HALL, "Hall Repeater", "Router", failed=[]),
                      _node(LOFT, "Loft Repeater", "Router", failed=loft_failed),
                      _node(DOOR, "Back Door", "EndDevice"),
                      _node(BOILER, "Boiler Leak", "EndDevice")],
            "links": [_link(HALL, COORD, 190, 2), _link(LOFT, COORD, loft_heard, 2),
                      _link(DOOR, LOFT, door_lqi, 1), _link(BOILER, LOFT, 150, 1)]}


def _summary(value):
    return nm.summarise_network_map(value, lambda ieee, name: name)


@pytest.mark.parametrize("failed", [[], ["routingTable"], ("routingTable",),
                                    "routingTable", None])
def test_a_router_that_sent_its_neighbours_answered_the_scan(failed):
    summary = _summary(_map(failed))
    assert summary["not_scanned"] == []
    assert ("Loft Repeater", 2, 200, False, True) in summary["routers"]
    assert summary["no_route"] == []


@pytest.mark.parametrize("failed", [["lqi"], ["lqi", "routingTable"], ["LQI"],
                                    "lqi", True, {"lqi": "timeout"}])
def test_a_router_whose_neighbours_did_not_arrive_did_not_answer(failed):
    value = _map(failed)
    value["links"] = [l for l in value["links"] if l["target"]["ieeeAddr"] != LOFT]
    summary = _summary(value)
    assert summary["not_scanned"] == ["Loft Repeater"]
    assert ("Loft Repeater", 0, 200, False, False) in summary["routers"]


def test_a_routing_table_failure_alone_is_not_reported(plugin, logs):
    plugin._report_network_map(PREFIX, {"value": _map(["routingTable"])}, True, None)
    text = "\n".join(logs.event_messages)
    assert logs.at("WARNING") == []
    assert "did not answer" not in text
    assert "Loft Repeater: 2 devices rely on it" in text


def test_a_device_with_no_router_is_unsure_only_when_a_router_did_not_answer(plugin, logs):
    """With every router answering, no listing means no route."""
    value = _map([])
    value["links"] = [l for l in value["links"] if l["source"]["ieeeAddr"] != BOILER]
    plugin._report_network_map(PREFIX, {"value": value}, True, None)
    assert any("Boiler Leak: no router lists it, so it has no route" in m
               for m in logs.at("WARNING"))
    assert not any("did not answer" in m for m in logs.event_messages)


def test_an_unreadable_strength_is_never_shown_as_0(plugin, logs):
    value = _map([], door_lqi="n/a", loft_heard=None)
    summary = _summary(value)
    assert ("Back Door", "Loft Repeater", None) in summary["devices"]
    assert summary["weak"] == [], "an unknown strength is not a weak one"
    assert ("Loft Repeater", 2, nm.UNKNOWN, False, True) in summary["routers"]
    plugin._report_network_map(PREFIX, {"value": value}, True, None)
    text = "\n".join(logs.event_messages)
    assert "Back Door: through Loft Repeater, at a strength the map does not give." in text
    assert "Loft Repeater: 2 devices rely on it, and the coordinator hears it, at a " \
           "strength the map does not give." in text
    assert " 0 out of 255" not in text


def test_a_known_strength_beats_an_unknown_one_for_the_best_router(plugin):
    value = _map([])
    value["links"].append(_link(DOOR, HALL, "?", 1))
    assert ("Back Door", "Loft Repeater", 180) in _summary(value)["devices"]


def test_a_router_heard_at_0_is_heard_at_0(plugin, logs):
    plugin._report_network_map(PREFIX, {"value": _map([], loft_heard=0)}, True, None)
    text = "\n".join(logs.event_messages)
    assert "the coordinator hears it at 0 out of 255" in text
    assert "Loft Repeater: 2 devices rely on it, and it is out of" not in text


def test_the_all_clear_claims_only_what_was_checked(plugin, logs):
    """A router the coordinator hears weakly may route through another, so it
    is listed, not counted as trouble; the all-clear must not cover it."""
    plugin._report_network_map(PREFIX, {"value": _map([], loft_heard=20)}, True, None)
    text = "\n".join(logs.event_messages)
    assert logs.at("WARNING") == []
    assert ("Nothing needs attention: every device has a route, and no device's "
            "link to its router is weak.") in text
    assert "every link is reasonable" not in text
    assert "the coordinator hears it at 20 out of 255" in text
