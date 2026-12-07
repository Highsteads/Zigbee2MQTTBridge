#! /usr/bin/env python
# -*- coding: utf-8 -*-
# Filename:    test_group_state_and_gone_groups.py
# Description: A zigbee2mqtt group's on/off state and a group that has gone.
#              The state is worked out from the members when the group list
#              arrives and whenever a member's on/off state is written, until
#              zigbee2mqtt publishes the group's own state live on this
#              connection, and again once zigbee2mqtt comes back online. Only
#              the enabled groups still in zigbee2mqtt that hold the member are
#              worked out. A member that is offline or has no on/off state says
#              nothing, and with no member to go by the state is left as it
#              was. A group zigbee2mqtt no longer lists lets go of its name, is
#              marked, sends no commands, never blocks a device renamed onto
#              its name and is never handed that name back when the device
#              stops; it is used again if the group comes back.
# Author:      CliveS & Claude Opus 5.5
# Date:        07-12-2026

import indigo  # stub

PREFIX = "zigbee2mqtt"
LAMP = [{"type": "light", "features": [
    {"name": "state", "property": "state", "type": "binary", "access": 7},
    {"name": "brightness", "property": "brightness", "type": "numeric", "access": 7}]}]
IEEE_A = "0x00124b00deadb0a1"
IEEE_B = "0x00124b00deadb0b2"


class _OkClient:
    """paho stand-in whose publish always succeeds."""

    def __init__(self):
        self.published = []

    def publish(self, topic, payload, qos=0):
        self.published.append((topic, payload, qos))
        return type("_Info", (), {"rc": 0})()


def _connected(plugin):
    """A live connection, as __connected__ leaves it."""
    plugin.mqtt_connected = True
    plugin.mqtt_client    = _OkClient()
    plugin._note_link_up()
    return plugin.mqtt_client


def _member(plugin, make_device, ieee, name, dev_id, on=False):
    plugin.bridge_devices[ieee] = {"ieee_address": ieee, "friendly_name": name,
                                   "_mqtt_prefix": PREFIX,
                                   "definition": {"exposes": LAMP, "model": "X"}}
    dev = make_device(dev_id, name, "z2mLight",
                      pluginProps={"friendly_name": name, "ieee_address": ieee,
                                   "mqtt_prefix": PREFIX},
                      states={"onOffState": on}, onState=on)
    plugin.ieee_map[ieee] = dev.id
    plugin.friendly_name_map[(PREFIX, name)] = dev.id
    return dev


def _group(gid=10, name="Lounge Lamps", *ieees):
    return {"id": gid, "friendly_name": name, "description": None, "scenes": [],
            "members": [{"ieee_address": i, "endpoint": 11} for i in ieees]}


def _group_dev(plugin, make_device, dev_id=2960, gid=10, name="Lounge Lamps",
               on=False):
    return make_device(dev_id, name, "z2mGroupLight",
                       pluginProps={"friendly_name": name, "mqtt_prefix": PREFIX,
                                    "group_id": str(gid), "has_brightness": True,
                                    "has_color": False, "has_color_temp": False},
                       states={"onOffState": on, "brightnessLevel": 0}, onState=on)


def _lounge(plugin, make_device, a_on=False, b_on=True):
    a = _member(plugin, make_device, IEEE_A, "Lamp A", 2961, on=a_on)
    b = _member(plugin, make_device, IEEE_B, "Lamp B", 2962, on=b_on)
    group = _group_dev(plugin, make_device)
    plugin.deviceStartComm(group)        # before the list: nothing known yet
    plugin._process_bridge_groups([_group(10, "Lounge Lamps", IEEE_A, IEEE_B)], PREFIX)
    return a, b, indigo.devices[group.id]


def _say(plugin, name, payload, retained=False):
    plugin.msg_queue.put((f"{PREFIX}/{name}", payload, retained))
    plugin._drain_queue()


def _group_writes(dev):
    return [w for w in dev.state_writes if w[0] == "onOffState"]


# ── 26: the state is worked out again ────────────────────────────────────────

def test_a_group_is_worked_out_when_the_group_list_arrives(plugin, make_device):
    _a, _b, group = _lounge(plugin, make_device)
    assert group.states["onOffState"] is True, "on when any member is on"


def test_a_member_change_works_the_group_out_again(plugin, make_device):
    _connected(plugin)
    _a, _b, group = _lounge(plugin, make_device)
    assert group.states["onOffState"] is True
    _say(plugin, "Lamp B", {"state": "OFF"})
    assert group.states["onOffState"] is False


def test_the_groups_own_live_state_is_the_better_word(plugin, make_device):
    _connected(plugin)
    _a, _b, group = _lounge(plugin, make_device)
    _say(plugin, "Lounge Lamps", {"state": "ON"})
    _say(plugin, "Lamp B", {"state": "OFF"})
    assert group.states["onOffState"] is True, "zigbee2mqtt says, not the plugin"
    _say(plugin, "Lounge Lamps", {"state": "OFF"})
    assert group.states["onOffState"] is False


def test_a_new_connection_lets_the_members_decide_again(plugin, make_device):
    _connected(plugin)
    _a, _b, group = _lounge(plugin, make_device)
    _say(plugin, "Lounge Lamps", {"state": "ON"})
    plugin._note_link_up()               # reconnected: a group publish may be lost
    _say(plugin, "Lamp B", {"state": "OFF"})
    assert group.states["onOffState"] is False


def test_zigbee2mqtt_back_online_lets_the_members_decide_again(plugin, make_device):
    """zigbee2mqtt restarting is not a new connection to the broker, but what
    it published before may be out of date."""
    _connected(plugin)
    _a, _b, group = _lounge(plugin, make_device)
    _say(plugin, "Lounge Lamps", {"state": "ON"})
    for state in ("online", "offline", "online"):
        plugin._announce_bridge_status(PREFIX, state)
    plugin._refresh_bridge_devices(PREFIX)
    _say(plugin, "Lamp B", {"state": "OFF"})
    assert group.states["onOffState"] is False


def _worked_out(plugin, monkeypatch):
    """Which group devices a member change works out again."""
    seen = []
    real = plugin._seed_group_state
    monkeypatch.setattr(plugin, "_seed_group_state", lambda dev, **kw:
                        seen.append(dev.id) or real(dev, **kw))
    return seen


def _two_groups(plugin, make_device):
    """Lounge Lamps holds A and B; Hall Lamps holds B and a third lamp."""
    _member(plugin, make_device, IEEE_A, "Lamp A", 2961, on=False)
    _member(plugin, make_device, IEEE_B, "Lamp B", 2962, on=True)
    _member(plugin, make_device, "0x00124b00deadb0c3", "Lamp C", 2963, on=True)
    lounge = _group_dev(plugin, make_device)
    hall = _group_dev(plugin, make_device, dev_id=2964, gid=11, name="Hall Lamps")
    return lounge, hall


def test_a_member_change_works_out_only_the_groups_that_hold_it(
        plugin, make_device, monkeypatch):
    _connected(plugin)
    lounge, hall = _two_groups(plugin, make_device)
    plugin._process_bridge_groups([_group(10, "Lounge Lamps", IEEE_A, IEEE_B),
                                   _group(11, "Hall Lamps", "0x00124b00deadb0c3")],
                                  PREFIX)
    seen = _worked_out(plugin, monkeypatch)
    _say(plugin, "Lamp A", {"state": "ON"})
    assert seen == [lounge.id]


def test_a_member_change_leaves_a_disabled_group_alone(plugin, make_device,
                                                       monkeypatch):
    _connected(plugin)
    lounge, hall = _two_groups(plugin, make_device)
    hall.enabled = False
    plugin._process_bridge_groups([_group(10, "Lounge Lamps", IEEE_A, IEEE_B),
                                   _group(11, "Hall Lamps", IEEE_B)], PREFIX)
    seen = _worked_out(plugin, monkeypatch)
    _say(plugin, "Lamp B", {"state": "OFF"})
    assert seen == [lounge.id]


def test_a_member_change_leaves_a_group_marked_gone_alone(plugin, make_device,
                                                          monkeypatch):
    """The gone mark stands in for the moment before the list that brings a
    group back has been read: until then it is not used."""
    _connected(plugin)
    lounge, hall = _two_groups(plugin, make_device)
    plugin._process_bridge_groups([_group(10, "Lounge Lamps", IEEE_A, IEEE_B),
                                   _group(11, "Hall Lamps", IEEE_B)], PREFIX)
    plugin._groups_gone[hall.id] = PREFIX
    seen = _worked_out(plugin, monkeypatch)
    _say(plugin, "Lamp B", {"state": "OFF"})
    assert seen == [lounge.id]


def test_a_retained_group_state_does_not_stop_it(plugin, make_device):
    _connected(plugin)
    _a, _b, group = _lounge(plugin, make_device)
    _say(plugin, "Lounge Lamps", {"state": "ON"}, retained=True)
    _say(plugin, "Lamp B", {"state": "OFF"})
    assert group.states["onOffState"] is False


def test_only_a_change_is_written(plugin, make_device):
    _connected(plugin)
    _a, _b, group = _lounge(plugin, make_device)
    before = len(_group_writes(group))
    for _ in range(3):
        _say(plugin, "Lamp B", {"state": "ON"})
    plugin._process_bridge_groups([_group(10, "Lounge Lamps", IEEE_A, IEEE_B)], PREFIX)
    assert len(_group_writes(group)) == before


# ── 90: who counts ───────────────────────────────────────────────────────────

def test_an_offline_member_does_not_count(plugin, make_device):
    a = _member(plugin, make_device, IEEE_A, "Lamp A", 2961, on=False)
    b = _member(plugin, make_device, IEEE_B, "Lamp B", 2962, on=True)
    b.setErrorStateOnServer("offline")
    group = _group_dev(plugin, make_device, on=True)
    plugin._process_bridge_groups([_group(10, "Lounge Lamps", IEEE_A, IEEE_B)], PREFIX)
    assert indigo.devices[group.id].states["onOffState"] is False
    assert a.errorState == ""


def test_with_no_member_answering_the_group_is_left_as_it_was(plugin, make_device,
                                                             make_action, logs):
    for ieee, name, dev_id in ((IEEE_A, "Lamp A", 2961), (IEEE_B, "Lamp B", 2962)):
        _member(plugin, make_device, ieee, name, dev_id,
                on=False).setErrorStateOnServer("offline")
    group = _group_dev(plugin, make_device, on=True)
    plugin._process_bridge_groups([_group(10, "Lounge Lamps", IEEE_A, IEEE_B)], PREFIX)
    group = indigo.devices[group.id]
    assert group.states["onOffState"] is True
    plugin.actionControlDevice(
        make_action(deviceAction=indigo.kDeviceAction.RequestStatus), group)
    assert group.states["onOffState"] is True
    said = [m for m in logs.event_messages + logs.activity
            if "Lounge Lamps" in m and "left as it was" in m]
    assert said and all(m.isascii() for m in said)


def test_a_member_with_no_on_off_state_does_not_count(plugin, make_device):
    _member(plugin, make_device, IEEE_A, "Lamp A", 2961, on=False)
    odd = _member(plugin, make_device, IEEE_B, "Lamp B", 2962, on=True)
    odd.onState = None
    group = _group_dev(plugin, make_device, on=True)
    plugin._process_bridge_groups([_group(10, "Lounge Lamps", IEEE_A, IEEE_B)], PREFIX)
    assert indigo.devices[group.id].states["onOffState"] is False


# ── 27: a group that has gone ────────────────────────────────────────────────

def _gone(plugin, make_device):
    group = _group_dev(plugin, make_device)
    plugin.deviceStartComm(group)
    plugin._process_bridge_groups([], PREFIX)
    return indigo.devices[group.id]


def test_a_gone_group_lets_go_of_its_name_and_says_so_once(plugin, make_device, logs):
    group = _gone(plugin, make_device)
    plugin._process_bridge_groups([], PREFIX)
    assert (PREFIX, "Lounge Lamps") not in plugin.friendly_name_map
    assert group.errorState == "not in zigbee2mqtt"
    warned = [m for m in logs.at("WARNING") if "Lounge Lamps" in m]
    assert len(warned) == 1 and warned[0].isascii()


def test_a_device_renamed_onto_a_gone_groups_name_takes_it(plugin, make_device, logs):
    group = _gone(plugin, make_device)
    lamp = _member(plugin, make_device, IEEE_A, "Hall Lamp", 2963)
    plugin._process_bridge_devices(
        [{"ieee_address": IEEE_A, "friendly_name": "Lounge Lamps", "type": "Router",
          "definition": {"exposes": LAMP, "model": "X", "vendor": "V"}}], prefix=PREFIX)
    assert lamp.pluginProps["friendly_name"] == "Lounge Lamps"
    assert plugin.friendly_name_map[(PREFIX, "Lounge Lamps")] == lamp.id
    assert plugin.ieee_map[IEEE_A] == lamp.id
    assert not indigo.devices[group.id].pluginProps.get("ieee_address"), \
        "a group never takes a device's address"
    assert not any("already the Indigo device" in m for m in logs.at("WARNING"))


def test_a_group_holding_a_name_never_blocks_a_device_rename(plugin, make_device, logs):
    """zigbee2mqtt gives a device and a group different names, so a group
    device holding a name a device now has is out of date, even before the
    group list has arrived."""
    group = _group_dev(plugin, make_device)
    plugin.deviceStartComm(group)
    lamp = _member(plugin, make_device, IEEE_A, "Hall Lamp", 2963)
    plugin._process_bridge_devices(
        [{"ieee_address": IEEE_A, "friendly_name": "Lounge Lamps", "type": "Router",
          "definition": {"exposes": LAMP, "model": "X", "vendor": "V"}}], prefix=PREFIX)
    assert lamp.pluginProps["friendly_name"] == "Lounge Lamps"
    assert plugin.friendly_name_map[(PREFIX, "Lounge Lamps")] == lamp.id
    assert not indigo.devices[group.id].pluginProps.get("ieee_address")
    assert not any("already the Indigo device" in m for m in logs.at("WARNING"))


def test_a_gone_group_is_not_handed_its_name_back(plugin, make_device):
    """A device took the gone group's name and then stops: the name is not
    handed back to the group, which zigbee2mqtt no longer has."""
    group = _gone(plugin, make_device)
    lamp = _member(plugin, make_device, IEEE_A, "Lounge Lamps", 2963)
    plugin.deviceStopComm(lamp)
    assert plugin.friendly_name_map.get((PREFIX, "Lounge Lamps")) != group.id
    assert (PREFIX, "Lounge Lamps") not in plugin.friendly_name_map


def test_a_gone_group_sends_no_commands(plugin, make_device, make_action, monkeypatch,
                                        logs):
    out = []
    monkeypatch.setattr(plugin, "_publish", lambda t, p: out.append((t, p)) or True)
    group = _gone(plugin, make_device)
    plugin.actionControlDevice(
        make_action(deviceAction=indigo.kDimmerRelayAction.TurnOn), group)
    assert out == []
    assert any("Lounge Lamps" in m and "not sent" in m for m in logs.at("WARNING"))


def test_a_group_back_in_zigbee2mqtt_is_used_again(plugin, make_device, make_action,
                                                   monkeypatch):
    out = []
    monkeypatch.setattr(plugin, "_publish", lambda t, p: out.append((t, p)) or True)
    group = _gone(plugin, make_device)
    plugin._process_bridge_groups([_group(10, "Lounge Lamps")], PREFIX)
    group = indigo.devices[group.id]
    assert plugin.friendly_name_map[(PREFIX, "Lounge Lamps")] == group.id
    assert group.errorState == ""
    plugin.actionControlDevice(
        make_action(deviceAction=indigo.kDimmerRelayAction.TurnOn), group)
    assert out == [(f"{PREFIX}/Lounge Lamps/set", {"state": "ON"})]


def test_a_gone_group_does_not_claim_its_name_at_start(plugin, make_device):
    plugin.bridge_groups[PREFIX] = {}
    group = _group_dev(plugin, make_device)
    plugin.deviceStartComm(group)
    assert (PREFIX, "Lounge Lamps") not in plugin.friendly_name_map
    assert indigo.devices[group.id].errorState == "not in zigbee2mqtt"


def test_nothing_is_gone_before_the_group_list_arrives(plugin, make_device):
    group = _group_dev(plugin, make_device)
    plugin.deviceStartComm(group)
    plugin._process_bridge_devices(
        [{"ieee_address": IEEE_A, "friendly_name": "Lamp A", "type": "Router",
          "definition": {"exposes": LAMP, "model": "X", "vendor": "V"}}], prefix=PREFIX)
    assert plugin.friendly_name_map[(PREFIX, "Lounge Lamps")] == group.id
    assert indigo.devices[group.id].errorState == ""


def test_a_renamed_group_leaves_a_devices_route_alone(plugin, make_device):
    """The group list can come after a device has taken the group's old name."""
    group = _group_dev(plugin, make_device)
    plugin.deviceStartComm(group)
    lamp = _member(plugin, make_device, IEEE_A, "Lounge Lamps", 2963)
    plugin.friendly_name_map[(PREFIX, "Lounge Lamps")] = lamp.id
    plugin._process_bridge_groups([_group(10, "Lounge Group")], PREFIX)
    assert plugin.friendly_name_map[(PREFIX, "Lounge Lamps")] == lamp.id
    assert plugin.friendly_name_map[(PREFIX, "Lounge Group")] == group.id
