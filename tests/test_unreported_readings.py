#! /usr/bin/env python
# -*- coding: utf-8 -*-
# Filename:    test_unreported_readings.py
# Description: A reading a device has not sent says 'Not reported yet' and is
#              not taken for a real zero. Indigo holds a zero for every
#              declared state from the moment a device is made, so the plugin
#              labels it, never seeds one itself, and its own readers (the
#              native meter backfill, Energy Reset) go by the label.
# Author:      CliveS & Claude Fable 5.2
# Date:        07-12-2026

import indigo  # stub
import pytest

from z2m_constants import NOT_REPORTED_UI

PREFIX = "zigbee2mqtt"


def _start(plugin, dev, monkeypatch):
    """deviceStartComm with the status request recorded, not timed."""
    booked = []
    monkeypatch.setattr(
        plugin, "_schedule_state_request",
        lambda dev_id, fname, type_id, prefix, dev_props=None:
            booked.append((fname, type_id)))
    plugin.deviceStartComm(dev)
    return booked


def _room_sensor(make_device, dev_id=5101, name="Loft", states=None, **props):
    base = {"friendly_name": name, "ieee_address": f"0x00124b00deadc{dev_id:03d}"[:18],
            "has_temperature": True, "has_humidity": True, "has_battery": True,
            "power_source": "Battery"}
    base.update(props)
    return make_device(dev_id, name, "z2mTemperatureSensor", pluginProps=base,
                       states=states if states is not None else {
                           "temperature": 0.0, "humidity": 0.0, "pressure": 0.0,
                           "illuminance": 0.0, "battery": 0})


# ── a device created a moment ago ────────────────────────────────────────────

def test_a_new_room_sensor_says_not_reported_yet_and_keeps_its_zero(
        plugin, make_device, monkeypatch):
    dev = _room_sensor(make_device)
    plugin._note_new_device(PREFIX, "Loft")
    _start(plugin, dev, monkeypatch)
    for key in ("temperature", "humidity", "battery"):
        assert dev.states[f"{key}.ui"] == NOT_REPORTED_UI
        assert dev.states[key] == 0
    # What the device does not measure is left alone.
    assert "pressure.ui" not in dev.states
    assert "illuminance.ui" not in dev.states


def test_the_label_is_one_write_that_leaves_an_error_state_alone(
        plugin, make_device):
    dev = _room_sensor(make_device)
    dev.errorState = "offline"
    plugin._label_unreported_readings(dev, new=True)
    assert dev.batch_writes == [(["temperature", "humidity", "battery"], False)]
    assert dev.errorState == "offline"


def test_the_first_real_reading_takes_the_label_away(plugin, make_device):
    dev = _room_sensor(make_device)
    plugin._label_unreported_readings(dev, new=True)
    plugin._apply_updates(dev, [("temperature", 0.0, "0.0 C")])
    assert dev.states["temperature.ui"] == "0.0 C"
    assert plugin._reading_reported(dev, "temperature") is True
    assert plugin._reading_reported(dev, "humidity") is False


def test_a_new_door_sensor_says_its_contact_is_not_reported_yet(
        plugin, make_device):
    """A true/false reading is written without display text, so it can be
    labelled only on a device made a moment ago."""
    dev = make_device(5102, "Shed Door", "z2mContactSensor",
                      pluginProps={"friendly_name": "Shed Door", "has_battery": True},
                      states={"contact": False, "battery": 0})
    plugin._label_unreported_readings(dev, new=True)
    assert dev.states["contact.ui"] == NOT_REPORTED_UI
    assert dev.states["contact"] is False


def test_an_existing_door_sensor_keeps_its_contact_as_it_is(plugin, make_device):
    dev = make_device(5103, "Back Door", "z2mContactSensor",
                      pluginProps={"friendly_name": "Back Door", "has_battery": True},
                      states={"contact": False, "battery": 87, "battery.ui": "87 %"})
    plugin._label_unreported_readings(dev, new=False)
    assert dev.state_writes == []


def test_the_new_device_note_is_used_once_and_lapses(plugin, monkeypatch):
    import z2m_device_states
    plugin._note_new_device(PREFIX, "Loft")
    assert plugin._take_new_device(PREFIX, "Loft") is True
    assert plugin._take_new_device(PREFIX, "Loft") is False
    assert plugin._take_new_device("zigbee2mqtt_garage", "Loft") is False

    now = [1000.0]
    monkeypatch.setattr(z2m_device_states.time, "monotonic", lambda: now[0])
    plugin._note_new_device(PREFIX, "Loft")
    now[0] += z2m_device_states.NEW_DEVICE_WINDOW + 1
    assert plugin._take_new_device(PREFIX, "Loft") is False


def test_a_reading_is_labelled_before_the_device_can_be_sent_a_report(
        plugin, make_device, monkeypatch):
    """The look and the write must both come before the device is routed, or
    a report arriving between them would be written over with the label."""
    dev = _room_sensor(make_device)
    seen = []
    real = plugin._label_unreported_readings

    def watched(d, new=False):
        seen.append((PREFIX, "Loft") in plugin.friendly_name_map)
        return real(d, new=new)

    monkeypatch.setattr(plugin, "_label_unreported_readings", watched)
    _start(plugin, dev, monkeypatch)
    assert seen == [False]
    assert plugin.friendly_name_map[(PREFIX, "Loft")] == dev.id


# ── a device that already exists ─────────────────────────────────────────────

def test_an_existing_number_at_zero_with_no_display_text_is_labelled(
        plugin, make_device, monkeypatch):
    dev = _room_sensor(make_device, states={
        "temperature": 19.5, "temperature.ui": "19.5 C",
        "humidity": 0.0, "battery": 0})
    _start(plugin, dev, monkeypatch)
    assert dev.states["temperature"] == 19.5
    assert dev.states["temperature.ui"] == "19.5 C"
    assert dev.states["humidity.ui"] == NOT_REPORTED_UI
    assert dev.states["battery.ui"] == NOT_REPORTED_UI


def test_a_real_zero_is_never_relabelled(plugin, make_device):
    """0.0 W from an idle plug and 0 % from a flat cell are readings."""
    dev = make_device(5104, "Kettle", "z2mRelay",
                      pluginProps={"friendly_name": "Kettle", "has_power": True,
                                   "has_energy": True},
                      states={"power": 0.0, "power.ui": "0.0 W",
                              "energy": 12.25, "energy.ui": "12.250 kWh"})
    plugin._label_unreported_readings(dev, new=False)
    plugin._label_unreported_readings(dev, new=True)
    assert dev.state_writes == []


def test_a_reading_reported_this_run_is_not_labelled_at_a_comm_restart(
        plugin, make_device, monkeypatch):
    """P4 audit, N5: a real zero whose display text the host has dropped is
    still a reading. One the plugin has written from a report since it
    started is never labelled when the device restarts."""
    dev = _room_sensor(make_device, states={
        "temperature": 21.0, "temperature.ui": "21.0 C",
        "humidity": 0.0, "battery": 0})
    plugin._apply_updates(dev, [("temperature", 0.0, "0.0 C"), ("battery", 0, "0%")])
    del dev.states["temperature.ui"]
    del dev.states["battery.ui"]
    plugin._label_unreported_readings(dev, new=False)
    assert "temperature.ui" not in dev.states
    assert "battery.ui" not in dev.states
    assert dev.states["humidity.ui"] == NOT_REPORTED_UI, "never reported: labelled"


def test_a_write_that_failed_does_not_count_as_reported(plugin, make_device):
    dev = _room_sensor(make_device, states={"temperature": 0.0, "battery": 0})

    def refuse(*_a, **_k):
        raise RuntimeError("refused")

    dev.updateStatesOnServer = refuse
    dev.updateStateOnServer = refuse
    plugin._apply_updates(dev, [("temperature", 0.0, "0.0 C")])
    assert (dev.id, "temperature") not in plugin._readings_heard


def test_a_non_zero_number_with_no_display_text_is_never_labelled(
        plugin, make_device):
    """P4 audit N6, L2: only a zero can be Indigo's stand-in."""
    dev = _room_sensor(make_device, states={"temperature": 19.5, "humidity": 48.0,
                                            "battery": 87})
    plugin._label_unreported_readings(dev, new=False)
    plugin._label_unreported_readings(dev, new=True)
    assert dev.state_writes == [] and dev.batch_writes == []
    assert dev.states["temperature"] == 19.5 and dev.states["battery"] == 87


def test_a_new_device_holding_true_is_not_labelled(plugin, make_device):
    """P4 audit N6, L3b: a True is a report, and labelling writes the zero,
    which would turn an open door shut."""
    dev = make_device(5106, "Shed Door", "z2mContactSensor",
                      pluginProps={"friendly_name": "Shed Door", "has_battery": True},
                      states={"contact": True, "battery": 0})
    plugin._label_unreported_readings(dev, new=True)
    assert dev.states["contact"] is True
    assert "contact.ui" not in dev.states


def test_a_mains_sensor_with_a_cell_still_has_its_battery_labelled(
        plugin, make_device):
    """Design point 33: a device whose zigbee2mqtt definition lists a battery
    has a cell, whatever it says about its supply, so its battery reading is
    labelled like any other. One with no battery reading is not touched."""
    with_cell = make_device(5107, "Hall Radar", "z2mOccupancySensor",
                            pluginProps={"friendly_name": "Hall Radar",
                                         "has_battery": True, "has_presence": True,
                                         "power_source": "Mains (single phase)"},
                            states={"battery": 0, "presence": False})
    plugin._label_unreported_readings(with_cell, new=True)
    assert with_cell.states["battery.ui"] == NOT_REPORTED_UI
    assert with_cell.states["presence.ui"] == NOT_REPORTED_UI
    no_cell = make_device(5109, "Loft Radar", "z2mOccupancySensor",
                          pluginProps={"friendly_name": "Loft Radar",
                                       "power_source": "Mains (single phase)"},
                          states={"battery": 0})
    plugin._label_unreported_readings(no_cell, new=True)
    assert "battery.ui" not in no_cell.states


def test_a_new_door_sensor_started_by_indigo_labels_its_contact(
        plugin, make_device, monkeypatch):
    """P4 audit N6, L6c: deviceStartComm passes on that the device is new."""
    dev = make_device(5108, "Gate", "z2mContactSensor",
                      pluginProps={"friendly_name": "Gate", "has_battery": True,
                                   "power_source": "Battery"},
                      states={"contact": False, "battery": 0})
    plugin._note_new_device(PREFIX, "Gate")
    _start(plugin, dev, monkeypatch)
    assert dev.states["contact.ui"] == NOT_REPORTED_UI
    assert dev.states["contact"] is False


def test_a_state_the_device_does_not_hold_is_not_made(plugin, make_device):
    dev = _room_sensor(make_device, states={})
    plugin._label_unreported_readings(dev, new=True)
    assert dev.states == {}


def test_a_mains_device_is_not_told_its_battery_is_unreported(plugin, make_device):
    dev = make_device(5105, "Hall Plug", "z2mRelay",
                      pluginProps={"friendly_name": "Hall Plug",
                                   "power_source": "Mains (single phase)"},
                      states={"battery": 0})
    plugin._label_unreported_readings(dev, new=True)
    assert "battery.ui" not in dev.states


def test_labelling_twice_writes_once(plugin, make_device):
    dev = _room_sensor(make_device)
    plugin._label_unreported_readings(dev, new=False)
    writes = len(dev.state_writes)
    plugin._label_unreported_readings(dev, new=False)
    assert len(dev.state_writes) == writes


def test_the_label_is_narrated_in_the_plugin_log_not_the_event_log(
        plugin, make_device, logs):
    dev = _room_sensor(make_device)
    plugin._label_unreported_readings(dev, new=True)
    assert logs.activity_has("Not reported yet")
    assert logs.event == []


# ── nothing is seeded ────────────────────────────────────────────────────────

READINGS = {"temperature", "humidity", "pressure", "illuminance", "battery",
            "power", "energy", "contact", "motion", "occupancy", "presence",
            "waterLeak", "smoke", "colorTemp", "tiltAngle", "valvePosition",
            "lastAction", "lastButton"}


def test_no_reading_is_in_the_table_of_states_written_at_start(plugin):
    for type_id, defaults in plugin._DEVICE_STATE_DEFAULTS.items():
        if type_id == "z2mGroupLight":
            continue        # a group's colour temperature is the group's own
        seeded = {key for key, _ in defaults} & READINGS
        assert not seeded, f"{type_id} still seeds {sorted(seeded)}"


@pytest.mark.parametrize("type_id, props", [
    ("z2mTemperatureSensor", {"has_temperature": True, "has_humidity": True,
                              "has_battery": True}),
    ("z2mRelay", {"has_power": True, "has_energy": True}),
    ("z2mButton", {"has_battery": True}),
    ("z2mContactSensor", {"has_battery": True}),
    ("z2mSensor", {"has_temperature": True, "has_smoke": True}),
])
def test_a_device_with_no_states_is_given_no_reading(plugin, make_device,
                                                     type_id, props):
    dev = make_device(5110, "Bare", type_id,
                      pluginProps=dict(props, friendly_name="Bare"))
    plugin._ensure_device_states(dev)
    plugin._label_unreported_readings(dev, new=True)
    assert not set(dev.states) & READINGS


def test_a_button_keeps_its_press_count_seed(plugin, make_device):
    dev = make_device(5111, "Fob", "z2mButton",
                      pluginProps={"friendly_name": "Fob"})
    plugin._ensure_device_states(dev)
    assert dev.states.get("pressCount") == 0


# ── the plugin's own readers ─────────────────────────────────────────────────

def _plug(make_device, states, dev_id=5120):
    return make_device(dev_id, "Tumble Dryer", "z2mRelay",
                       pluginProps={"friendly_name": "Tumble Dryer",
                                    "has_power": True, "has_energy": True},
                       states=states)


@pytest.mark.parametrize("states", [
    {"power": 0.0, "energy": 0.0},
    {"power": 0.0, "power.ui": NOT_REPORTED_UI,
     "energy": 0.0, "energy.ui": NOT_REPORTED_UI},
])
def test_a_plug_that_never_reported_gets_no_native_meter_at_start(
        plugin, make_device, states):
    dev = _plug(make_device, states)
    plugin._backfill_native_attributes(dev)
    assert "curEnergyLevel" not in dev.states
    assert "accumEnergyTotal" not in dev.states
    assert not dev.pluginProps.get("SupportsEnergyMeter")
    assert not dev.pluginProps.get("SupportsEnergyMeterCurPower")


def test_a_plug_idle_at_a_real_zero_still_gets_its_native_meter(
        plugin, make_device):
    dev = _plug(make_device, {"power": 0.0, "power.ui": "0.0 W",
                              "energy": 3.5, "energy.ui": "3.500 kWh"})
    plugin._backfill_native_attributes(dev)
    assert dev.states.get("curEnergyLevel") == 0.0
    assert dev.states.get("accumEnergyTotal") == 3.5


@pytest.mark.parametrize("states", [
    {"energy": 0.0},
    {"energy": 0.0, "energy.ui": NOT_REPORTED_UI},
])
def test_energy_reset_does_not_count_from_a_zero_the_plug_never_sent(
        plugin, make_device, make_action, logs, states):
    dev = _plug(make_device, states, dev_id=5121)
    plugin.actionControlUniversal(
        make_action(deviceAction=indigo.kUniversalAction.EnergyReset), dev)
    assert "energyResetOffset" not in dev.pluginProps
    assert logs.event_has("no energy reading has arrived", level="WARNING")


def test_energy_reset_counts_from_a_real_zero(plugin, make_device, make_action):
    dev = _plug(make_device, {"energy": 0.0, "energy.ui": "0.000 kWh"},
                dev_id=5122)
    plugin.actionControlUniversal(
        make_action(deviceAction=indigo.kUniversalAction.EnergyReset), dev)
    assert dev.pluginProps.get("energyResetOffset") == 0.0


@pytest.mark.parametrize("states, reported", [
    ({}, False),
    ({"power": 0.0}, False),
    ({"power": 0}, False),
    ({"power": 0.0, "power.ui": NOT_REPORTED_UI}, False),
    ({"power": 0.0, "power.ui": "0.0 W"}, True),
    ({"power": 41.2}, True),
    ({"power": False}, False),
    ({"power": "n/a"}, False),
])
def test_what_counts_as_a_reported_reading(plugin, make_device, states, reported):
    dev = make_device(5123, "Any", "z2mRelay", states=states)
    assert plugin._reading_reported(dev, "power") is reported
