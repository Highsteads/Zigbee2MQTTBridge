#! /usr/bin/env python
# -*- coding: utf-8 -*-
# Filename:    test_start_and_dialog_rules.py
# Description: What a device's start does and does not do: which devices are
#              asked for their state, a smoke alarm's sub-type, a light's
#              colour flags written onto the server's own props, a button's
#              action list refreshed when any option is missing. And the
#              Friendly Name check in a device's dialog.
# Author:      CliveS & Claude Fable 5.2
# Date:        07-12-2026

import indigo  # stub
import pytest
from indigo_stub import FakeDevice

from z2m_constants import _BUTTON_ACTION_VALUES

PREFIX = "zigbee2mqtt"
SWITCH = [{"type": "switch", "features": [
    {"name": "state", "property": "state", "type": "binary", "access": 7}]}]


def _start(plugin, dev, monkeypatch):
    booked = []
    monkeypatch.setattr(
        plugin, "_schedule_state_request",
        lambda dev_id, fname, type_id, prefix, dev_props=None:
            booked.append((fname, type_id)))
    plugin.deviceStartComm(dev)
    return booked


def _device(make_device, dev_id, name, type_id, **props):
    return make_device(dev_id, name, type_id,
                       pluginProps=dict(props, friendly_name=name))


# ── which devices are asked when they start (finding 80) ─────────────────────

@pytest.mark.parametrize("type_id, props", [
    ("z2mContactSensor", {"power_source": "Battery"}),
    ("z2mButton", {"power_source": "Battery"}),
    ("z2mOccupancySensor", {"power_source": "Battery"}),
    ("z2mTemperatureSensor", {}),               # power source not known
    ("z2mButton", {}),
])
def test_a_device_that_cannot_answer_is_not_asked_at_start(
        plugin, make_device, monkeypatch, type_id, props):
    dev = _device(make_device, 7101, "Quiet", type_id, **props)
    assert _start(plugin, dev, monkeypatch) == []


@pytest.mark.parametrize("type_id, props", [
    ("z2mRelay", {"power_source": "Mains (single phase)"}),
    ("z2mRelay", {}),                           # made before 2.2.0
    ("z2mLight", {}),
    ("z2mCover", {}),
    ("z2mLock", {"power_source": "Battery"}),   # listens for commands
    ("z2mThermostat", {"power_source": "Battery"}),
    # A light, switch or blind is asked at start whatever its power source,
    # as before 2.20.10 (P4 audit, N1): a no-neutral switch module reports
    # "Battery", and one switched while the plugin was stopped kept its old
    # on/off state until it next reported.
    ("z2mRelay", {"power_source": "Battery"}),
    ("z2mLight", {"power_source": "DC Source"}),
    ("z2mCover", {"power_source": "Battery"}),
])
def test_a_device_that_can_answer_is_still_asked_at_start(
        plugin, make_device, monkeypatch, type_id, props):
    dev = _device(make_device, 7102, "Awake", type_id, **props)
    assert _start(plugin, dev, monkeypatch) == [("Awake", type_id)]


def test_a_mains_sensor_is_asked_only_for_what_can_be_read(
        plugin, make_device, monkeypatch):
    ieee = "0x00124b00deadbe71"
    dev = _device(make_device, 7103, "Radar", "z2mOccupancySensor",
                  power_source="Mains (single phase)", ieee_address=ieee)
    plugin.bridge_devices[ieee] = {
        "ieee_address": ieee, "friendly_name": "Radar", "_mqtt_prefix": PREFIX,
        "definition": {"exposes": [
            {"name": "presence", "property": "presence", "type": "binary",
             "access": 1}]}}
    assert _start(plugin, dev, monkeypatch) == []


def _book(plugin, dev, monkeypatch, at_start=True):
    """Book the request through the real rule; return what the timer would run."""
    booked = []
    monkeypatch.setattr(
        plugin, "_schedule_state_request",
        lambda dev_id, fname, type_id, prefix, dev_props=None:
            booked.append((fname, type_id, prefix, dev_props)))
    plugin._book_state_request(dev, dev.pluginProps["friendly_name"], PREFIX,
                               at_start=at_start)
    return booked


def _fire(plugin, monkeypatch, booking):
    """Run the timer's target with the booked arguments; return what was sent."""
    sent = []
    monkeypatch.setattr(plugin, "_publish",
                        lambda topic, payload: sent.append((topic, payload)) or True)
    plugin.mqtt_connected = True
    fname, type_id, prefix, dev_props = booking
    plugin._request_state(fname, type_id, prefix, dev_props)
    return sent


def test_a_mains_sensor_started_before_the_device_list_is_judged_when_asked(
        plugin, make_device, monkeypatch):
    """P4 audit, N2: at a plugin start the device list has not arrived, so a
    mains sensor that can be read was never booked. It is booked by the type
    and power-source rules, and what to ask is judged when the request fires."""
    ieee = "0x00124b00deadbe73"
    dev = _device(make_device, 7107, "Radar", "z2mOccupancySensor",
                  power_source="Mains (single phase)", ieee_address=ieee)
    bookings = _book(plugin, dev, monkeypatch)
    assert [(b[0], b[1]) for b in bookings] == [("Radar", "z2mOccupancySensor")]
    plugin.bridge_devices[ieee] = {
        "ieee_address": ieee, "friendly_name": "Radar", "_mqtt_prefix": PREFIX,
        "definition": {"exposes": [
            {"name": "state", "property": "state", "type": "enum", "access": 5,
             "values": ["idle", "busy"]}]}}
    assert _fire(plugin, monkeypatch, bookings[0]) == [
        (f"{PREFIX}/Radar/get", {"state": ""})]


def test_a_mains_sensor_whose_list_never_came_is_not_asked(
        plugin, make_device, monkeypatch):
    """With the device list still missing when the timer fires, the old
    fallback stands: a sensor is not asked."""
    dev = _device(make_device, 7108, "Radar", "z2mOccupancySensor",
                  power_source="Mains (single phase)",
                  ieee_address="0x00124b00deadbe74")
    bookings = _book(plugin, dev, monkeypatch)
    assert len(bookings) == 1
    assert _fire(plugin, monkeypatch, bookings[0]) == []


def test_a_switch_whose_list_never_came_is_still_asked_for_its_state(
        plugin, make_device, monkeypatch):
    dev = _device(make_device, 7109, "Hall Switch", "z2mRelay",
                  power_source="Battery", ieee_address="0x00124b00deadbe75")
    bookings = _book(plugin, dev, monkeypatch)
    assert _fire(plugin, monkeypatch, bookings[0]) == [
        (f"{PREFIX}/Hall Switch/get", {"state": ""})]


@pytest.mark.parametrize("at_start", [True, False])
def test_a_sensor_whose_power_source_is_unknown_is_not_asked(
        plugin, make_device, monkeypatch, at_start):
    """Only a light, switch or blind is taken to be mains powered when
    zigbee2mqtt has not said: a sensor might be asleep on a cell."""
    ieee = "0x00124b00deadbe76"
    dev = _device(make_device, 7112, "Odd Sensor", "z2mSensor", ieee_address=ieee)
    plugin.bridge_devices[ieee] = {
        "ieee_address": ieee, "friendly_name": "Odd Sensor", "_mqtt_prefix": PREFIX,
        "definition": {"exposes": [
            {"name": "state", "property": "state", "type": "enum", "access": 5,
             "values": ["idle", "busy"]}]}}
    assert _book(plugin, dev, monkeypatch, at_start=at_start) == []


def test_a_group_is_not_asked(plugin, make_device):
    dev = _device(make_device, 7104, "Downstairs", "z2mGroupLight")
    assert plugin._book_state_request(dev, "Downstairs", PREFIX, at_start=True) is False


def test_a_reconnect_counts_only_the_requests_it_booked(
        plugin, make_device, monkeypatch):
    """P2 audit N5: a device with nothing to ask was counted as asked."""
    ieee = "0x00124b00deadbe72"
    plug = _device(make_device, 7105, "Plug", "z2mRelay",
                   power_source="Mains (single phase)")
    odd = _device(make_device, 7106, "Odd Plug", "z2mRelay",
                  power_source="Mains (single phase)", ieee_address=ieee)
    plugin.bridge_devices[ieee] = {
        "ieee_address": ieee, "friendly_name": "Odd Plug", "_mqtt_prefix": PREFIX,
        "definition": {"exposes": [{"type": "switch", "features": [
            {"name": "state", "property": "state", "type": "binary",
             "access": 3}]}]}}
    booked = []
    monkeypatch.setattr(
        plugin, "_schedule_state_request",
        lambda dev_id, fname, type_id, prefix, dev_props=None: booked.append(fname))
    plugin.friendly_name_map[(PREFIX, "Plug")] = plug.id
    plugin.friendly_name_map[(PREFIX, "Odd Plug")] = odd.id
    assert plugin._refresh_after_connect([PREFIX]) == 1
    assert booked == ["Plug"]


# ── a smoke alarm's sub-type (finding 81) ────────────────────────────────────

def test_a_smoke_alarm_that_also_reads_temperature_is_a_smoke_sensor(
        plugin, make_device):
    dev = _device(make_device, 7110, "Landing Alarm", "z2mSensor",
                  has_smoke=True, has_temperature=True, has_battery=True)
    plugin._apply_indigo_subtype(dev)
    assert dev.subType == indigo.kSensorDeviceSubType.Smoke


def test_a_plain_room_sensor_on_the_generic_type_is_still_a_thermometer(
        plugin, make_device):
    dev = _device(make_device, 7111, "Cellar", "z2mSensor", has_temperature=True)
    plugin._apply_indigo_subtype(dev)
    assert dev.subType == indigo.kSensorDeviceSubType.Temperature


# ── a light's colour flags (finding 84) ──────────────────────────────────────

def test_a_lights_colour_flags_go_onto_the_servers_props_not_an_old_copy(
        plugin, make_device):
    base = {"friendly_name": "Lamp", "has_color": True, "has_color_temp": True}
    server = make_device(7120, "Lamp", "z2mLight",
                         pluginProps=dict(base, seenDynamicKeys="effect"))
    stale = FakeDevice(id=7120, name="Lamp", deviceTypeId="z2mLight",
                       pluginProps=dict(base))
    plugin._apply_light_capabilities(stale)
    assert server.pluginProps["seenDynamicKeys"] == "effect"
    assert server.pluginProps["SupportsRGB"] is True
    assert server.pluginProps["SupportsWhiteTemperature"] is True


# ── a button's list of actions (finding 88) ──────────────────────────────────

def _button(plugin, make_device, missing=()):
    states = {f"lastAction.{v}": False for v in _BUTTON_ACTION_VALUES
              if v not in missing}
    # The health counters have their own refresh; give the device those so
    # the only refresh counted is the one for the action list.
    states.update({key: 0 for key in plugin._V210_HEALTH_STATES})
    states.update(lastCommandProblem="", lastCommandProblemTime="")   # v2.23.0
    states["pressCount"] = 7
    dev = _device(make_device, 7130, "Fob", "z2mButton", has_battery=True)
    dev.states = states
    dev.refreshed = 0

    def changed():
        dev.refreshed += 1

    dev.stateListOrDisplayStateIdChanged = changed
    return dev


def test_a_button_missing_one_later_option_has_its_list_refreshed(
        plugin, make_device, monkeypatch):
    """Only 'single' was looked for, so a button made before a later option
    was added kept a list without it, and Indigo refuses a value the
    device's own list does not hold."""
    dev = _button(plugin, make_device, missing=("brightnessStop",))
    _start(plugin, dev, monkeypatch)
    assert dev.refreshed == 1
    assert dev.states["pressCount"] == 7


def test_a_button_with_every_option_is_left_alone(plugin, make_device, monkeypatch):
    dev = _button(plugin, make_device)
    _start(plugin, dev, monkeypatch)
    assert dev.refreshed == 0
    assert dev.states["pressCount"] == 7


# ── the Friendly Name in a device's dialog (finding 145) ─────────────────────

def _cache(plugin, ieee="0x00124b00deadbe81", fname="Hall Lamp", prefix=PREFIX):
    plugin.bridge_devices[ieee] = {
        "ieee_address": ieee, "friendly_name": fname, "_mqtt_prefix": prefix,
        "definition": {"exposes": SWITCH, "vendor": "Acme", "model": "PLUG-1"}}


def test_a_misspelt_friendly_name_is_refused_with_a_reason(plugin):
    _cache(plugin)
    ok, values, errors = plugin.validateDeviceConfigUi(
        {"friendly_name": "Hall lamp"}, "z2mRelay", 0)
    assert ok is False
    assert "Hall lamp" in errors["friendly_name"]
    assert values["friendly_name"] == "Hall lamp"


def test_a_name_zigbee2mqtt_has_is_taken_and_brings_its_address(plugin):
    _cache(plugin)
    result = plugin.validateDeviceConfigUi(
        {"friendly_name": " Hall Lamp "}, "z2mRelay", 0)
    assert result[0] is True
    assert result[1]["ieee_address"] == "0x00124b00deadbe81"
    assert result[1]["model"] == "PLUG-1"


def test_a_name_only_the_other_bridge_has_is_refused(plugin):
    """P4 audit, N3: a device made by hand listens on its own bridge, so a
    name that only the other bridge has would give a device that never hears
    anything."""
    _cache(plugin, ieee="0x00124b00deadbe82", fname="Porch Lamp")
    _cache(plugin, prefix="zigbee2mqtt_garage")
    ok, values, errors = plugin.validateDeviceConfigUi(
        {"friendly_name": "Hall Lamp", "mqtt_prefix": PREFIX}, "z2mRelay", 0)
    assert ok is False
    assert "ieee_address" not in values
    assert "zigbee2mqtt_garage" in errors["friendly_name"]


def test_a_name_is_taken_while_its_own_bridges_list_has_not_arrived(plugin):
    """P4 audit, N3: the other bridge's list having arrived says nothing about
    this one, so a new device is not refused on the strength of it."""
    _cache(plugin, prefix="zigbee2mqtt_garage")
    result = plugin.validateDeviceConfigUi(
        {"friendly_name": "Hall Lamp", "mqtt_prefix": PREFIX}, "z2mRelay", 0)
    assert result[0] is True
    assert "ieee_address" not in result[1]
    result = plugin.validateDeviceConfigUi(
        {"friendly_name": "Never Heard Of", "mqtt_prefix": PREFIX}, "z2mRelay", 0)
    assert result[0] is True


def test_a_name_on_its_own_bridge_is_taken_when_both_bridges_have_one(plugin):
    _cache(plugin, ieee="0x00124b00deadbe83", prefix="zigbee2mqtt_garage")
    _cache(plugin)
    result = plugin.validateDeviceConfigUi(
        {"friendly_name": "Hall Lamp", "mqtt_prefix": PREFIX}, "z2mRelay", 0)
    assert result[0] is True
    assert result[1]["ieee_address"] == "0x00124b00deadbe81"


def test_any_name_is_taken_while_no_device_list_has_arrived(plugin):
    assert plugin.validateDeviceConfigUi(
        {"friendly_name": "Anything"}, "z2mRelay", 0)[0] is True


def test_an_unchanged_name_saves_even_when_zigbee2mqtt_no_longer_lists_it(
        plugin, make_device):
    """A device disabled or removed in zigbee2mqtt must still let its other
    settings be saved."""
    _cache(plugin)
    dev = _device(make_device, 7140, "Old Lamp", "z2mRelay")
    assert plugin.validateDeviceConfigUi(
        {"friendly_name": "Old Lamp"}, "z2mRelay", dev.id)[0] is True
    assert plugin.validateDeviceConfigUi(
        {"friendly_name": "Old Lamp 2"}, "z2mRelay", dev.id)[0] is False


@pytest.mark.parametrize("type_id", ["z2mCoordinator", "z2mGroupLight",
                                     "z2mTemperatureSecondary"])
def test_a_bridge_a_group_and_a_split_out_device_are_not_checked(plugin, type_id):
    _cache(plugin)
    assert plugin.validateDeviceConfigUi(
        {"friendly_name": "No Such"}, type_id, 0)[0] is True


def test_a_device_made_before_the_command_problem_states_gets_them_at_start(
        plugin, make_device, monkeypatch, logs):
    """2.23.0 adds lastCommandProblem and its time. A device made earlier has
    its list of states read again when it starts, and the Event Log is told
    nothing about it."""
    dev = _button(plugin, make_device)
    del dev.states["lastCommandProblem"], dev.states["lastCommandProblemTime"]
    _start(plugin, dev, monkeypatch)
    assert dev.refreshed == 1
    assert not any("new state" in m for m in logs.event_messages)
    assert logs.activity_has("registered 2 new state(s)")
