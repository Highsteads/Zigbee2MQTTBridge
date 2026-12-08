#! /usr/bin/env python
# -*- coding: utf-8 -*-
# Filename:    test_status_requests.py
# Description: Send Status Request and Refresh Device State (deep review
#              07-12-2026). They ask only for what zigbee2mqtt can read from
#              the device (finding 74), a radiator valve's own setpoint key
#              (77), say 'sent' only when the request went (78), and follow the
#              same rule from every route Indigo may use (U3). A status request
#              is a /get, which reads: nothing is ever set.
# Author:      CliveS & Claude Opus 5.5
# Date:        07-12-2026

import indigo  # stub
import pytest

PREFIX = "zigbee2mqtt"


def _connected_recorder(plugin, ok=True, connected=True):
    plugin.mqtt_connected = connected
    sent = []

    def fake_publish(topic, payload):
        sent.append((topic, payload))
        return ok

    plugin._publish = fake_publish
    return sent


def _with_exposes(plugin, ieee, name, exposes):
    plugin.bridge_devices[ieee] = {"ieee_address": ieee, "friendly_name": name,
                                   "_mqtt_prefix": PREFIX, "definition": {"exposes": exposes}}


CONTACT_EXPOSES = [
    {"name": "contact", "property": "contact", "type": "binary", "access": 1},
    {"name": "battery", "property": "battery", "type": "numeric", "access": 1},
    {"name": "voltage", "property": "voltage", "type": "numeric", "access": 1},
    {"name": "linkquality", "property": "linkquality", "type": "numeric", "access": 1},
]

CLIMATE_SENSOR_EXPOSES = [
    {"name": "temperature", "property": "temperature", "type": "numeric", "access": 5},
    {"name": "humidity", "property": "humidity", "type": "numeric", "access": 5},
    {"name": "battery", "property": "battery", "type": "numeric", "access": 5},
    {"name": "temperature_calibration", "property": "temperature_calibration",
     "type": "numeric", "access": 7, "category": "config"},
    {"name": "linkquality", "property": "linkquality", "type": "numeric", "access": 1},
]


def _sensor(plugin, make_device, exposes=CONTACT_EXPOSES, dev_id=4401,
            name="Back Door", type_id="z2mContactSensor"):
    ieee = f"0x00124b00deadbe{dev_id % 100:02d}"
    dev = make_device(dev_id, name, type_id,
                      pluginProps={"friendly_name": name, "ieee_address": ieee})
    if exposes is not None:
        _with_exposes(plugin, ieee, name, exposes)
    return dev


def _sensor_request(plugin, make_action, dev):
    plugin.actionControlSensor(make_action(sensorAction=indigo.kSensorAction.RequestStatus), dev)


# ── 74: ask only for what can be read ────────────────────────────────────────

def test_a_sensor_that_reports_by_itself_is_not_asked(plugin, make_device, make_action, logs):
    sent = _connected_recorder(plugin)
    dev = _sensor(plugin, make_device)
    _sensor_request(plugin, make_action, dev)
    assert sent == []
    assert not logs.activity_has('sent "Back Door"')
    assert logs.activity_has("Back Door") and logs.activity_has("no status request")
    assert logs.at("WARNING") == [] and logs.at("ERROR") == []


def test_a_sensor_is_asked_for_what_it_can_give(plugin, make_device, make_action, logs):
    sent = _connected_recorder(plugin)
    dev = _sensor(plugin, make_device, exposes=CLIMATE_SENSOR_EXPOSES, dev_id=4402,
                  name="Study Climate", type_id="z2mTemperatureSensor")
    _sensor_request(plugin, make_action, dev)
    assert sent == [(f"{PREFIX}/Study Climate/get",
                     {"temperature": "", "humidity": "", "battery": ""})]
    assert logs.activity_has('sent "Study Climate" status request')


def test_before_the_device_list_arrives_a_sensor_is_asked_as_before(plugin, make_device,
                                                                    make_action):
    sent = _connected_recorder(plugin)
    dev = _sensor(plugin, make_device, exposes=None, dev_id=4403)
    _sensor_request(plugin, make_action, dev)
    assert sent == [(f"{PREFIX}/Back Door/get", {"state": ""})]


def test_a_repeater_that_reports_nothing_readable_is_not_asked(plugin, make_device,
                                                               make_action, logs):
    sent = _connected_recorder(plugin)
    dev = _sensor(plugin, make_device, exposes=[
        {"name": "linkquality", "property": "linkquality", "type": "numeric", "access": 1}],
        dev_id=4404, name="Loft Repeater", type_id="z2mRepeater")
    plugin.actionControlDevice(make_action(deviceAction=indigo.kDeviceAction.RequestStatus), dev)
    assert sent == []
    assert logs.at("WARNING") == [] and logs.at("ERROR") == []


def test_refresh_device_state_follows_the_same_rule(plugin, make_device, make_action):
    sent = _connected_recorder(plugin)
    quiet = _sensor(plugin, make_device, dev_id=4405)
    plugin.action_refresh_state(make_action(), quiet)
    climate = _sensor(plugin, make_device, exposes=CLIMATE_SENSOR_EXPOSES, dev_id=4406,
                      name="Study Climate", type_id="z2mTemperatureSensor")
    plugin.action_refresh_state(make_action(), climate)
    assert sent == [(f"{PREFIX}/Study Climate/get",
                     {"temperature": "", "humidity": "", "battery": ""})]


# ── 77: the valve's own setpoint key ─────────────────────────────────────────

class _ThermostatAction:
    def __init__(self, cmd):
        self.thermostatAction = cmd
        self.actionValue = None


def _trv(make_device, key):
    return make_device(4407, "Study TRV", "z2mThermostat",
                       pluginProps={"friendly_name": "Study TRV", "setpoint_key": key})


def test_a_valve_status_request_asks_for_its_own_setpoint_key(plugin, make_device, logs):
    sent = _connected_recorder(plugin)
    dev = _trv(make_device, "occupied_heating_setpoint")
    plugin.actionControlThermostat(
        _ThermostatAction(indigo.kThermostatAction.RequestStatusAll), dev)
    assert sent == [(f"{PREFIX}/Study TRV/get", {"local_temperature": "",
                                                 "occupied_heating_setpoint": "",
                                                 "system_mode": ""})]
    assert logs.activity_has('sent "Study TRV" status request')


def test_the_start_up_refresh_also_asks_for_the_valves_own_key(plugin):
    sent = _connected_recorder(plugin)
    plugin._request_state("Study TRV", "z2mThermostat", PREFIX,
                          {"setpoint_key": "occupied_heating_setpoint"})
    assert "occupied_heating_setpoint" in sent[0][1]
    assert "current_heating_setpoint" not in sent[0][1]


def test_a_valve_with_no_setpoint_key_stored_asks_for_the_usual_one(plugin, make_device):
    sent = _connected_recorder(plugin)
    plugin._request_state("Old TRV", "z2mThermostat", PREFIX, {})
    assert "current_heating_setpoint" in sent[0][1]


# ── 78: 'sent' only when it went ─────────────────────────────────────────────

@pytest.mark.parametrize("route", ["lock", "relay", "sensor", "thermostat", "universal",
                                   "refresh"])
def test_no_sent_line_while_not_connected(plugin, make_device, make_action, logs, route):
    sent = _connected_recorder(plugin, connected=False)
    if route == "lock":
        dev = make_device(4410, "Front Door Lock", "z2mLock",
                          pluginProps={"friendly_name": "Front Door Lock"})
        plugin.actionControlDevice(
            make_action(deviceAction=indigo.kDeviceAction.RequestStatus), dev)
    elif route == "relay":
        dev = make_device(4411, "Hall Plug", "z2mRelay", pluginProps={"friendly_name": "Hall Plug"})
        plugin.actionControlDevice(
            make_action(deviceAction=indigo.kDeviceAction.RequestStatus), dev)
    elif route == "sensor":
        dev = _sensor(plugin, make_device, exposes=None, dev_id=4412)
        _sensor_request(plugin, make_action, dev)
    elif route == "thermostat":
        dev = _trv(make_device, "current_heating_setpoint")
        plugin.actionControlThermostat(
            _ThermostatAction(indigo.kThermostatAction.RequestStatusAll), dev)
    elif route == "universal":
        dev = make_device(4413, "Hall Plug", "z2mRelay", pluginProps={"friendly_name": "Hall Plug"})
        plugin.actionControlUniversal(
            make_action(deviceAction=indigo.kUniversalAction.RequestStatus), dev)
    else:
        dev = make_device(4414, "Hall Plug", "z2mRelay", pluginProps={"friendly_name": "Hall Plug"})
        plugin.action_refresh_state(make_action(), dev)
    assert sent == []
    assert not logs.activity_has('sent "')
    assert logs.activity_has("not sent")
    assert logs.at("WARNING") == [] and logs.at("ERROR") == []


def test_no_sent_line_when_the_broker_refuses_it(plugin, make_device, make_action, logs):
    _connected_recorder(plugin, ok=False)
    dev = make_device(4415, "Hall Plug", "z2mRelay", pluginProps={"friendly_name": "Hall Plug"})
    plugin.actionControlDevice(make_action(deviceAction=indigo.kDeviceAction.RequestStatus), dev)
    assert not logs.activity_has('sent "Hall Plug"')
    assert logs.activity_has("not sent")


def test_the_start_up_refresh_says_whether_it_went(plugin):
    _connected_recorder(plugin, ok=True)
    assert plugin._request_state("Hall Plug", "z2mRelay", PREFIX, {}) is True
    _connected_recorder(plugin, ok=False)
    assert plugin._request_state("Hall Plug", "z2mRelay", PREFIX, {}) is False
    _connected_recorder(plugin, connected=False)
    assert plugin._request_state("Hall Plug", "z2mRelay", PREFIX, {}) is False


# ── U3: every route follows one rule ─────────────────────────────────────────

def _switch(endpoint):
    return {"type": "switch", "endpoint": endpoint, "features": [
        {"name": "state", "property": f"state_{endpoint}", "type": "binary", "access": 7,
         "value_on": "ON", "value_off": "OFF", "endpoint": endpoint}]}


def _two_gang(plugin, make_device):
    ieee = "0x00124b00deadbe42"
    dev = make_device(4420, "Landing Switch", "z2mRelay",
                      pluginProps={"friendly_name": "Landing", "ieee_address": ieee,
                                   "mqtt_prefix": PREFIX},
                      states={"onOffState": False})
    _with_exposes(plugin, ieee, "Landing", [_switch("l1"), _switch("l2")])
    plugin.friendly_name_map[(PREFIX, "Landing")] = dev.id
    return dev


@pytest.mark.parametrize("route", ["device", "universal"])
def test_a_two_gang_switch_is_asked_for_its_first_channel(plugin, make_device, make_action,
                                                          route):
    sent = _connected_recorder(plugin)
    dev = _two_gang(plugin, make_device)
    if route == "device":
        plugin.actionControlDevice(
            make_action(deviceAction=indigo.kDeviceAction.RequestStatus), dev)
    else:
        plugin.actionControlUniversal(
            make_action(deviceAction=indigo.kUniversalAction.RequestStatus), dev)
    assert sent == [(f"{PREFIX}/Landing/get", {"state_l1": ""})]


@pytest.mark.parametrize("route", ["device", "universal", "refresh"])
def test_a_channel_is_asked_through_its_switch(plugin, make_device, make_action, route):
    dev = _two_gang(plugin, make_device)
    plugin._sync_secondaries(dev, {"z2msec_channel_l2": "true"})
    child = indigo.devices[plugin._secondary_dev_id(dev, "channel_l2")]
    props = dict(dev.pluginProps)
    props["friendly_name"] = "Upstairs Landing"       # renamed since the channel was made
    dev.replacePluginPropsOnServer(props)
    sent = _connected_recorder(plugin)
    if route == "device":
        plugin.actionControlDevice(
            make_action(deviceAction=indigo.kDeviceAction.RequestStatus), child)
    elif route == "universal":
        plugin.actionControlUniversal(
            make_action(deviceAction=indigo.kUniversalAction.RequestStatus), child)
    else:
        plugin.action_refresh_state(make_action(), child)
    assert sent == [(f"{PREFIX}/Upstairs Landing/get", {"state_l2": ""})]


def test_a_light_status_request_from_either_route_is_the_same(plugin, make_device,
                                                              make_action, logs):
    sent = _connected_recorder(plugin)
    dev = make_device(4421, "Desk Lamp", "z2mLight",
                      pluginProps={"friendly_name": "Desk Lamp", "has_color_temp": True})
    plugin.actionControlDevice(make_action(deviceAction=indigo.kDeviceAction.RequestStatus), dev)
    plugin.actionControlUniversal(
        make_action(deviceAction=indigo.kUniversalAction.RequestStatus), dev)
    assert len(sent) == 2 and sent[0] == sent[1]
    assert sent[0] == (f"{PREFIX}/Desk Lamp/get", {"state": "", "brightness": "",
                                                   "color_temp": "", "color_mode": ""})
    assert logs.at("WARNING") == [], "a status request is not an unhandled dimmer action"


def test_a_status_request_never_sets_anything(plugin, make_device, make_action):
    sent = _connected_recorder(plugin)
    devs = [
        make_device(4430, "Front Door Lock", "z2mLock", pluginProps={"friendly_name": "L"}),
        make_device(4431, "Hall Plug", "z2mRelay", pluginProps={"friendly_name": "P"}),
        make_device(4432, "Desk Lamp", "z2mLight", pluginProps={"friendly_name": "D"}),
        make_device(4433, "Study Blind", "z2mCover", pluginProps={"friendly_name": "B"}),
        _sensor(plugin, make_device, exposes=CLIMATE_SENSOR_EXPOSES, dev_id=4434,
                name="C", type_id="z2mSensor"),
    ]
    for dev in devs:
        plugin.actionControlUniversal(
            make_action(deviceAction=indigo.kUniversalAction.RequestStatus), dev)
        plugin.action_refresh_state(make_action(), dev)
    assert sent and all(topic.endswith("/get") for topic, _ in sent)
    assert all(set(payload.values()) == {""} for _, payload in sent)


# ── the start-up refresh asks no sensor for a reading it cannot give ────────

def test_the_start_up_refresh_skips_a_sensor_with_no_readable_state(plugin):
    sent = _connected_recorder(plugin)
    _with_exposes(plugin, "0x00124b00deadbe51", "Back Door", CONTACT_EXPOSES)
    assert plugin._request_state("Back Door", "z2mContactSensor", PREFIX,
                                 {"ieee_address": "0x00124b00deadbe51"}) is None
    assert sent == []


def test_the_start_up_refresh_asks_no_sensor_for_new_readings(plugin):
    """Starting the plugin starts no new Zigbee reads of a sensor's readings."""
    sent = _connected_recorder(plugin)
    _with_exposes(plugin, "0x00124b00deadbe52", "Study Climate", CLIMATE_SENSOR_EXPOSES)
    plugin._request_state("Study Climate", "z2mTemperatureSensor", PREFIX,
                          {"ieee_address": "0x00124b00deadbe52"})
    assert sent == []


def test_the_start_up_refresh_of_switches_is_unchanged(plugin):
    sent = _connected_recorder(plugin)
    for type_id in ("z2mRelay", "z2mCover", "z2mLock"):
        plugin._request_state("X", type_id, PREFIX, {})
    assert [p for _, p in sent] == [{"state": ""}] * 3


@pytest.mark.parametrize("type_id", ["z2mRelay", "z2mCover", "z2mLock"])
def test_the_start_up_refresh_asks_no_switch_blind_or_lock_for_a_state_it_cannot_read(
        plugin, type_id):
    """The automatic request follows the rule the user's own does (P2 audit,
    N4). A switch, blind or lock whose expose shows no 'state' zigbee2mqtt
    can read (a Tuya plug's is published only) is not asked, as finding 74
    already had it for a sensor. Until P4 it was asked whatever its expose
    said."""
    sent = _connected_recorder(plugin)
    ieee = "0x00124b00deadbe61"
    _with_exposes(plugin, ieee, "Odd One", [
        {"name": "state", "property": "state", "type": "binary", "access": 3},
        {"name": "linkquality", "property": "linkquality", "type": "numeric", "access": 1},
    ])
    assert plugin._request_state("Odd One", type_id, PREFIX,
                                 {"ieee_address": ieee}) is None
    assert sent == []


@pytest.mark.parametrize("type_id", ["z2mRelay", "z2mCover", "z2mLock"])
def test_the_start_up_refresh_asks_one_whose_state_can_be_read(plugin, type_id):
    sent = _connected_recorder(plugin)
    ieee = "0x00124b00deadbe63"
    _with_exposes(plugin, ieee, "Plain One", [
        {"name": "state", "property": "state", "type": "binary", "access": 7},
        {"name": "linkquality", "property": "linkquality", "type": "numeric", "access": 1},
    ])
    assert plugin._request_state("Plain One", type_id, PREFIX,
                                 {"ieee_address": ieee}) is True
    assert sent == [(f"{PREFIX}/Plain One/get", {"state": ""})]


def test_the_start_up_refresh_asks_a_two_gang_switch_for_its_first_channel(plugin):
    """P2 audit N4: the automatic request asked a multi-channel switch for
    'state', which it does not have; only the user's request knew better."""
    sent = _connected_recorder(plugin)
    ieee = "0x00124b00deadbe64"
    _with_exposes(plugin, ieee, "Landing", [_switch("l1"), _switch("l2")])
    assert plugin._request_state("Landing", "z2mRelay", PREFIX,
                                 {"ieee_address": ieee}) is True
    assert sent == [(f"{PREFIX}/Landing/get", {"state_l1": ""})]


def test_the_start_up_refresh_asks_a_lock_for_the_key_its_expose_names(plugin):
    sent = _connected_recorder(plugin)
    ieee = "0x00124b00deadbe65"
    _with_exposes(plugin, ieee, "Side Door", [{"type": "lock", "features": [
        {"name": "state", "property": "state_main", "type": "binary", "access": 7,
         "value_on": "LOCK", "value_off": "UNLOCK"}]}])
    assert plugin._request_state("Side Door", "z2mLock", PREFIX,
                                 {"ieee_address": ieee}) is True
    assert sent == [(f"{PREFIX}/Side Door/get", {"state_main": ""})]


def test_the_start_up_refresh_asks_a_blind_for_its_position_when_that_is_what_reads(
        plugin):
    sent = _connected_recorder(plugin)
    ieee = "0x00124b00deadbe66"
    _with_exposes(plugin, ieee, "Blind", [{"type": "cover", "features": [
        {"name": "state", "property": "state", "type": "enum", "access": 3,
         "values": ["OPEN", "CLOSE", "STOP"]},
        {"name": "position", "property": "position", "type": "numeric", "access": 7}]}])
    assert plugin._request_state("Blind", "z2mCover", PREFIX,
                                 {"ieee_address": ieee}) is True
    assert sent == [(f"{PREFIX}/Blind/get", {"position": ""})]


def test_a_sensor_with_the_same_expose_is_not_asked(plugin):
    sent = _connected_recorder(plugin)
    ieee = "0x00124b00deadbe62"
    _with_exposes(plugin, ieee, "Odd Sensor", [
        {"name": "state", "property": "state", "type": "binary", "access": 3}])
    assert plugin._request_state("Odd Sensor", "z2mSensor", PREFIX,
                                 {"ieee_address": ieee}) is None
    assert sent == []


def test_refresh_device_state_has_a_window_with_nothing_to_set(plugin, make_device):
    """As on the Stop actions: Indigo may read a step made from an action
    with no window as "not completely configured". It saves with nothing in
    it, and no action is left without a window."""
    import xml.etree.ElementTree as ET
    from conftest import SERVER_DIR
    root = ET.parse(SERVER_DIR / "Actions.xml").getroot()
    actions = {a.get("id"): a for a in root.iter("Action")}
    fields = actions["refreshState"].findall("ConfigUI/Field")
    assert fields and {f.get("type") for f in fields} == {"label"}
    assert actions["refreshState"].findtext("CallbackMethod") == "action_refresh_state"
    dev = make_device(7401, "Hall Lamp", "z2mLight",
                      pluginProps={"friendly_name": "Hall Lamp", "mqtt_prefix": PREFIX})
    ok, _values, errors = plugin.validateActionConfigUi(indigo.Dict({}), "refreshState", dev.id)
    assert ok and not errors
    bare = [a.get("id") for a in root.iter("Action")
            if a.find("CallbackMethod") is not None and not a.findall("ConfigUI/Field")]
    assert bare == []
