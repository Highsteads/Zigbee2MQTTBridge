#! /usr/bin/env python
# -*- coding: utf-8 -*-
# Filename:    test_setting_drift_limits.py
# Description: A managed setting the device will not hold is not rewritten on
#              every report. The plugin sends it again at most once in half an
#              hour, gives up after three sends with one plain warning, then
#              tries once a day, and starts afresh only once the device has
#              held the value for half an hour between two reports, the pin
#              changes or the dialog is saved. It acts only on a live report,
#              never on a retained replay from the broker. A number off the
#              device's step, or one that is not finite (nan, inf), is never
#              sent and never stops the check, and a stored one is named once.
# Author:      CliveS & Claude Opus 5.5
# Date:        07-12-2026

import time

import pytest

PREFIX = "zigbee2mqtt"
IEEE   = "0x00124b00deadbe91"

# Shapes from the real FP300 definition (tests/zoo_real/occupancy_pir.json).
EXPOSES = [
    {"property": "ai_sensitivity_adaptive", "type": "binary", "access": 7,
     "value_on": "ON", "value_off": "OFF", "label": "AI sensitivity adaptive"},
    {"property": "motion_sensitivity", "type": "enum", "access": 7,
     "values": ["low", "medium", "high"], "label": "Motion sensitivity"},
    {"property": "absence_delay_timer", "type": "numeric", "access": 7,
     "value_min": 10, "value_max": 300, "value_step": 5,
     "label": "Absence delay timer"},
    {"property": "temp_reporting_threshold", "type": "numeric", "access": 7,
     "value_min": 0.2, "value_max": 3, "value_step": 0.1,
     "label": "Temp reporting threshold"},
    {"property": "unbounded_number", "type": "numeric", "access": 7},
]


@pytest.fixture
def clock(monkeypatch):
    now = [5000.0]
    monkeypatch.setattr(time, "monotonic", lambda: now[0])
    return now


@pytest.fixture
def sent(plugin, monkeypatch):
    out = []
    monkeypatch.setattr(plugin, "_publish",
                        lambda topic, payload: out.append((topic, payload)) or True)
    monkeypatch.setattr(plugin, "_mqtt_liveness_check", lambda *a, **k: None)
    return out


def _sensor(plugin, make_device, dev_id=9101, name="Bedroom Wall", **pins):
    props = {"friendly_name": name, "ieee_address": IEEE, "mqtt_prefix": PREFIX,
             "power_source": "Battery", "has_battery": True}
    props.update({f"z2mset_{k}": v for k, v in pins.items()})
    dev = make_device(dev_id, name, "z2mOccupancySensor", pluginProps=props)
    plugin.bridge_devices[IEEE] = {
        "ieee_address": IEEE, "friendly_name": name, "_mqtt_prefix": PREFIX,
        "definition": {"model": "PS-S04D", "exposes": EXPOSES}}
    plugin.friendly_name_map[(PREFIX, name)] = dev.id
    plugin.ieee_map[IEEE] = dev.id
    return dev


def _warnings(logs):
    return [m for m in logs.at("WARNING") if "Bedroom Wall" in m]


# ── 130: only a live report is acted on ──────────────────────────────────────

def _deliver(plugin, payload, retained, name="Bedroom Wall"):
    plugin.msg_queue.put((f"{PREFIX}/{name}", payload, retained))
    plugin._drain_queue()


def test_a_retained_replay_does_not_resend_a_setting(plugin, make_device, sent,
                                                     clock, logs):
    """The broker replays a retained payload, not the device, so the device
    is not known to be awake and the value may be old."""
    _sensor(plugin, make_device, ai_sensitivity_adaptive="false")
    _deliver(plugin, {"ai_sensitivity_adaptive": "ON", "battery": 90}, retained=True)
    assert sent == []
    assert _warnings(logs) == []
    _deliver(plugin, {"ai_sensitivity_adaptive": "ON", "battery": 90}, retained=False)
    assert sent == [(f"{PREFIX}/Bedroom Wall/set", {"ai_sensitivity_adaptive": "OFF"})]
    assert len(_warnings(logs)) == 1


# ── 28 and 44: a setting the device will not hold ────────────────────────────

def test_the_same_drift_three_times_running_is_sent_once(plugin, make_device, sent,
                                                         clock, logs):
    dev = _sensor(plugin, make_device, absence_delay_timer="120")
    for _ in range(3):
        clock[0] += 10
        plugin._check_setting_drift(dev, {"absence_delay_timer": 60})
    assert sent == [(f"{PREFIX}/Bedroom Wall/set", {"absence_delay_timer": 120})]
    assert len(_warnings(logs)) == 1


def test_it_is_sent_again_each_half_hour_then_given_up_once(plugin, make_device,
                                                           sent, clock, logs):
    dev = _sensor(plugin, make_device, absence_delay_timer="120")
    for minutes in (0, 30, 60):
        clock[0] = 5000.0 + minutes * 60
        plugin._check_setting_drift(dev, {"absence_delay_timer": 60})
        clock[0] += 60
        plugin._check_setting_drift(dev, {"absence_delay_timer": 60})
    assert len(sent) == 3
    assert len(_warnings(logs)) == 1, "a resend is not a new warning"
    for minutes in (90, 120, 300, 600):
        clock[0] = 5000.0 + minutes * 60
        plugin._check_setting_drift(dev, {"absence_delay_timer": 60})
    assert len(sent) == 3
    warned = _warnings(logs)
    assert len(warned) == 2
    assert "after 3 tries" in warned[1] and "stopped" in warned[1]
    assert warned[1].isascii()


def test_a_value_that_only_seems_to_take_still_counts_towards_giving_up(
        plugin, make_device, sent, clock, logs):
    """zigbee2mqtt echoes the value it was sent, then the device reports what
    it really holds. A brief agreement between them is not the device
    holding the value, so it must not start the count again."""
    dev = _sensor(plugin, make_device, absence_delay_timer="120")
    for _ in range(40):
        plugin._check_setting_drift(dev, {"absence_delay_timer": 60})
        clock[0] += 5
        plugin._check_setting_drift(dev, {"absence_delay_timer": 120})
        clock[0] += 5 * 60
    assert len(sent) == 3
    assert len(_warnings(logs)) == 2


def test_ten_hours_of_reports_never_become_a_loop(plugin, make_device, sent,
                                                   clock, logs):
    dev = _sensor(plugin, make_device, absence_delay_timer="120",
                  motion_sensitivity="high")
    for _ in range(600):
        plugin._check_setting_drift(dev, {"absence_delay_timer": 60,
                                          "motion_sensitivity": "low"})
        clock[0] += 60
    assert len(sent) == 3, "both settings go in one message each time"
    assert sent[0][1] == {"absence_delay_timer": 120, "motion_sensitivity": "high"}
    assert len(_warnings(logs)) == 4, "one first and one last word per setting"


def test_a_device_that_held_the_value_starts_afresh(plugin, make_device, sent,
                                                   clock, logs):
    """The live case: a battery change puts the default back weeks later."""
    dev = _sensor(plugin, make_device, ai_sensitivity_adaptive="false")
    plugin._check_setting_drift(dev, {"ai_sensitivity_adaptive": "ON"})
    clock[0] += 60
    plugin._check_setting_drift(dev, {"ai_sensitivity_adaptive": "OFF"})
    clock[0] += 3 * 24 * 3600
    plugin._check_setting_drift(dev, {"ai_sensitivity_adaptive": "OFF"})
    clock[0] += 14 * 24 * 3600
    plugin._check_setting_drift(dev, {"ai_sensitivity_adaptive": "ON"})
    assert len(sent) == 2
    assert len(_warnings(logs)) == 2


def test_after_giving_up_a_new_pin_is_tried(plugin, make_device, sent, clock, logs):
    dev = _sensor(plugin, make_device, absence_delay_timer="120")
    for minutes in (0, 30, 60, 90):
        clock[0] = 5000.0 + minutes * 60
        plugin._check_setting_drift(dev, {"absence_delay_timer": 60})
    assert len(sent) == 3
    dev.pluginProps["z2mset_absence_delay_timer"] = "150"
    clock[0] += 60
    plugin._check_setting_drift(dev, {"absence_delay_timer": 60})
    assert sent[-1][1] == {"absence_delay_timer": 150}


def test_after_giving_up_saving_the_dialog_lets_it_try_again(
        plugin, make_device, sent, clock):
    dev = _sensor(plugin, make_device, absence_delay_timer="120")
    for minutes in (0, 30, 60, 90):
        clock[0] = 5000.0 + minutes * 60
        plugin._check_setting_drift(dev, {"absence_delay_timer": 60})
    plugin.closedDeviceConfigUi({"z2mset_absence_delay_timer": "120"}, False,
                                "z2mOccupancySensor", dev.id)
    count = len(sent)
    clock[0] += 60
    plugin._check_setting_drift(dev, {"absence_delay_timer": 60})
    assert len(sent) == count + 1


def test_a_cancelled_dialog_changes_nothing(plugin, make_device, sent, clock):
    dev = _sensor(plugin, make_device, absence_delay_timer="120")
    for minutes in (0, 30, 60, 90):
        clock[0] = 5000.0 + minutes * 60
        plugin._check_setting_drift(dev, {"absence_delay_timer": 60})
    plugin.closedDeviceConfigUi({"z2mset_absence_delay_timer": "120"}, True,
                                "z2mOccupancySensor", dev.id)
    clock[0] += 60
    plugin._check_setting_drift(dev, {"absence_delay_timer": 60})
    assert len(sent) == 3


def test_each_device_keeps_its_own_count(plugin, make_device, sent, clock):
    one = _sensor(plugin, make_device, absence_delay_timer="120")
    other = make_device(9102, "Landing Wall", "z2mOccupancySensor",
                        pluginProps=dict(one.pluginProps, friendly_name="Landing Wall"))
    plugin._check_setting_drift(one, {"absence_delay_timer": 60})
    plugin._check_setting_drift(other, {"absence_delay_timer": 60})
    assert [t for t, _ in sent] == [f"{PREFIX}/Bedroom Wall/set",
                                    f"{PREFIX}/Landing Wall/set"]


def test_a_send_the_broker_refused_is_not_counted(plugin, make_device, clock,
                                                  monkeypatch, logs):
    dev = _sensor(plugin, make_device, absence_delay_timer="120")
    tried = []
    monkeypatch.setattr(plugin, "_publish",
                        lambda topic, payload: tried.append(payload) and False)
    for minutes in (0, 30, 60, 90, 120):
        clock[0] = 5000.0 + minutes * 60
        plugin._check_setting_drift(dev, {"absence_delay_timer": 60})
    assert len(tried) == 5, "never sent, so never given up on"
    assert not any("stopped" in m for m in _warnings(logs))



def test_a_slow_reporter_is_still_given_up_on_after_three_sends(
        plugin, make_device, sent, clock, logs):
    """zigbee2mqtt echoes the value it was sent at once, and the device's own
    report comes more than half an hour later. One agreeing report is not
    agreement that lasted, so it must not start the count again."""
    dev = _sensor(plugin, make_device, absence_delay_timer="120")
    for _ in range(12):
        plugin._check_setting_drift(dev, {"absence_delay_timer": 60})    # the device
        clock[0] += 2
        plugin._check_setting_drift(dev, {"absence_delay_timer": 120})   # the echo
        clock[0] += 31 * 60
    assert len(sent) == 3
    warned = _warnings(logs)
    assert len(warned) == 2
    assert "after 3 tries" in warned[1]


def test_two_agreeing_reports_close_together_do_not_end_the_count(
        plugin, make_device, sent, clock, logs):
    """The record goes only once the device has agreed for half an hour, not
    at its second agreeing report."""
    dev = _sensor(plugin, make_device, absence_delay_timer="120")
    plugin._check_setting_drift(dev, {"absence_delay_timer": 60})
    clock[0] += 5
    plugin._check_setting_drift(dev, {"absence_delay_timer": 120})
    clock[0] += 60
    plugin._check_setting_drift(dev, {"absence_delay_timer": 120})
    clock[0] += 30 * 60
    plugin._check_setting_drift(dev, {"absence_delay_timer": 60})
    assert len(sent) == 2
    assert len(_warnings(logs)) == 1, "a second send, not a new first drift"


def test_after_giving_up_it_tries_once_a_day(plugin, make_device, sent, clock,
                                            logs):
    """A sensor that reset and missed all three writes is not left drifted
    for good: one send and one warning a day, on a live report."""
    dev = _sensor(plugin, make_device, absence_delay_timer="120")
    for minutes in (0, 30, 60, 90):
        clock[0] = 5000.0 + minutes * 60
        plugin._check_setting_drift(dev, {"absence_delay_timer": 60})
    assert len(sent) == 3
    sends_at = []
    clock[0] = 5000.0 + 60 * 60                      # the third send
    for _ in range(3 * 24 * 6):                     # a report every ten minutes
        clock[0] += 600
        before = len(sent)
        plugin._check_setting_drift(dev, {"absence_delay_timer": 60})
        if len(sent) > before:
            sends_at.append(clock[0])
    assert len(sends_at) == 3, "once a day for three days"
    assert all(b - a >= 24 * 3600 for a, b in zip(sends_at, sends_at[1:]))
    assert sends_at[0] - (5000.0 + 60 * 60) >= 24 * 3600
    assert all(payload == {"absence_delay_timer": 120} for _t, payload in sent)
    daily = [m for m in _warnings(logs) if "once a day" in m and "once more" in m]
    assert len(daily) == 3
    assert all(m.isascii() for m in daily)
    assert len(_warnings(logs)) == 2 + 3


def test_a_day_without_a_report_waits_for_the_next_one(plugin, make_device, sent,
                                                       clock):
    dev = _sensor(plugin, make_device, absence_delay_timer="120")
    for minutes in (0, 30, 60, 90):
        clock[0] = 5000.0 + minutes * 60
        plugin._check_setting_drift(dev, {"absence_delay_timer": 60})
    clock[0] += 5 * 24 * 3600
    plugin._check_setting_drift(dev, {"absence_delay_timer": 60})
    plugin._check_setting_drift(dev, {"absence_delay_timer": 60})
    assert len(sent) == 4, "one try for the day, however long it was quiet"


def test_holding_the_value_after_a_daily_try_starts_afresh(plugin, make_device,
                                                          sent, clock, logs):
    dev = _sensor(plugin, make_device, absence_delay_timer="120")
    for minutes in (0, 30, 60, 90):
        clock[0] = 5000.0 + minutes * 60
        plugin._check_setting_drift(dev, {"absence_delay_timer": 60})
    clock[0] += 24 * 3600
    plugin._check_setting_drift(dev, {"absence_delay_timer": 60})        # daily try
    for _ in range(2):
        clock[0] += 31 * 60
        plugin._check_setting_drift(dev, {"absence_delay_timer": 120})   # it held
    clock[0] += 3600
    plugin._check_setting_drift(dev, {"absence_delay_timer": 60})        # a new drift
    assert len(sent) == 5
    assert "sending it again" in _warnings(logs)[-1]


def test_a_stored_value_the_device_will_not_take_is_named_once(
        plugin, make_device, sent, clock, logs):
    """A pin off the device's step is never sent, and the drift check says so
    once, naming the setting and what the device takes."""
    dev = _sensor(plugin, make_device, absence_delay_timer="121")
    for _ in range(5):
        clock[0] += 3600
        plugin._check_setting_drift(dev, {"absence_delay_timer": 60})
    assert sent == []
    warned = _warnings(logs)
    assert len(warned) == 1
    assert "'absence_delay_timer'" in warned[0] and "'121'" in warned[0]
    assert "10 to 300" in warned[0] and "steps of 5" in warned[0]
    assert warned[0].isascii()


def test_a_value_the_device_will_not_take_is_named_again_after_a_save(
        plugin, make_device, sent, clock, logs):
    dev = _sensor(plugin, make_device, absence_delay_timer="121")
    plugin._check_setting_drift(dev, {"absence_delay_timer": 60})
    plugin.closedDeviceConfigUi({"z2mset_absence_delay_timer": "121"}, False,
                                "z2mOccupancySensor", dev.id)
    clock[0] += 60
    plugin._check_setting_drift(dev, {"absence_delay_timer": 60})
    assert sent == []
    named = [m for m in _warnings(logs) if "does not send it" in m]
    assert len(named) == 2


# ── 44: a number off the device's step ───────────────────────────────────────

@pytest.mark.parametrize("spec, raw, expected", [
    ({"value_min": 10, "value_max": 300, "value_step": 5}, "120", 120),
    ({"value_min": 10, "value_max": 300, "value_step": 5}, "121", None),
    ({"value_min": 10, "value_max": 300, "value_step": 5}, "12.5", None),
    ({"value_min": 0.2, "value_max": 3, "value_step": 0.1}, "0.3", 0.3),
    ({"value_min": 0.2, "value_max": 3, "value_step": 0.1}, "0.35", None),
    ({"value_min": 0.5, "value_max": 3600, "value_step": 0.5}, "60", 60),
    ({"value_min": 0, "value_max": 16777215, "value_step": 1}, "16777215", 16777215),
    ({"value_min": -10, "value_max": 60, "value_step": 0.1}, "-2.3", -2.3),
    ({"value_min": 1, "value_max": 300}, "121.25", 121.25),           # no step
    ({"value_min": 1, "value_max": 300, "value_step": 0}, "121.25", 121.25),
    ({"value_min": 1, "value_max": 300, "value_step": True}, "121.25", 121.25),
    ({"value_min": 1, "value_max": 300, "value_step": "5"}, "121.25", 121.25),
])
def test_a_number_must_sit_on_the_devices_step(plugin_mod, spec, raw, expected):
    got = plugin_mod.Plugin._coerce_setting(dict(spec, type="numeric"), raw)
    assert got == expected
    if expected is not None:
        assert type(got) is type(expected)



@pytest.mark.parametrize("raw, expected", [
    ("3", 3),        # on the step counted from the lowest value, 1
    ("4", 4),        # on the step counted from nought
    ("3.5", None),   # on neither
])
def test_the_step_counts_from_the_lowest_value_and_from_nought(plugin_mod, raw,
                                                               expected):
    spec = {"type": "numeric", "value_min": 1, "value_max": 99, "value_step": 2}
    assert plugin_mod.Plugin._coerce_setting(spec, raw) == expected

def test_a_preset_is_taken_whatever_the_step(plugin_mod):
    spec = {"type": "numeric", "value_min": 153, "value_max": 500, "value_step": 10,
            "presets": [{"name": "previous", "value": 65535}]}
    assert plugin_mod.Plugin._coerce_setting(spec, "previous") == 65535
    assert plugin_mod.Plugin._coerce_setting(spec, "65535") == 65535


def test_saving_a_number_off_the_step_says_what_the_device_takes(
        plugin, make_device, sent, logs):
    dev = _sensor(plugin, make_device)
    plugin.closedDeviceConfigUi({"z2mset_absence_delay_timer": "121"}, False,
                                "z2mOccupancySensor", dev.id)
    assert sent == []
    warned = _warnings(logs)
    assert len(warned) == 1
    assert "not valid" in warned[0] and "10 to 300" in warned[0]
    assert "steps of 5" in warned[0]
    assert warned[0].isascii()


def test_the_dialog_names_the_step(plugin, make_device):
    dev = _sensor(plugin, make_device)
    xml = plugin._build_settings_fields(dev, plugin._managed_settings_for(dev))
    assert "Range 10 to 300 in steps of 5." in xml


# ── 94: nan and inf are never a value ────────────────────────────────────────

@pytest.mark.parametrize("raw", ["nan", "NaN", "inf", "-inf", "Infinity", "1e999"])
@pytest.mark.parametrize("bounds", [{}, {"value_min": 10, "value_max": 300},
                                    {"value_min": 10}, {"value_max": 300}])
def test_a_number_that_is_not_finite_is_refused(plugin_mod, raw, bounds):
    spec = dict(bounds, type="numeric")
    assert plugin_mod.Plugin._coerce_setting(spec, raw) is None


@pytest.mark.parametrize("prop", ["absence_delay_timer", "unbounded_number"])
@pytest.mark.parametrize("raw", ["nan", "inf", "-inf"])
def test_a_stored_nan_or_inf_does_not_stop_the_other_settings(
        plugin, make_device, sent, clock, logs, prop, raw):
    dev = _sensor(plugin, make_device, motion_sensitivity="high", **{prop: raw})
    plugin._check_setting_drift(dev, {prop: 60, "motion_sensitivity": "low"})
    assert sent == [(f"{PREFIX}/Bedroom Wall/set", {"motion_sensitivity": "high"})]
    assert logs.at("ERROR") == []


@pytest.mark.parametrize("prop", ["absence_delay_timer", "unbounded_number"])
@pytest.mark.parametrize("raw", ["nan", "inf", "-inf"])
def test_saving_nan_or_inf_sends_nothing_and_says_why(plugin, make_device, sent,
                                                     logs, prop, raw):
    dev = _sensor(plugin, make_device)
    plugin.closedDeviceConfigUi({f"z2mset_{prop}": raw,
                                 "z2mset_motion_sensitivity": "high"}, False,
                                "z2mOccupancySensor", dev.id)
    assert sent == [(f"{PREFIX}/Bedroom Wall/set", {"motion_sensitivity": "high"})]
    assert any("not valid" in m for m in _warnings(logs))
    assert logs.at("ERROR") == []
