#! /usr/bin/env python
# -*- coding: utf-8 -*-
# Filename:    test_device_type_detection.py
# Description: Tests for _detect_device_type — the heart of the Discover & Create
#              Devices menu item. Bad detection means devices get wrong types and
#              users have to delete + recreate, so this gets thorough coverage.
# Author:      CliveS & Claude Opus 4.7
# Date:        25-05-2026


def test_detect_light_ct(plugin_mod, fixtures):
    assert plugin_mod._detect_device_type(fixtures.LIGHT_CT) == "z2mLight"


def test_detect_light_rgb_ct(plugin_mod, fixtures):
    assert plugin_mod._detect_device_type(fixtures.LIGHT_RGB_CT) == "z2mLight"


def test_detect_light_via_nested_brightness(plugin_mod):
    """A bare numeric brightness leaf (no type='light' composite) should still
    classify as z2mLight — Hue White Ambiance bulbs and some no-name Tuya
    lights emit this shape."""
    exposes = [
        {"name": "state",      "type": "binary",  "access": 7},
        {"name": "brightness", "type": "numeric", "access": 7},
    ]
    assert plugin_mod._detect_device_type(exposes) == "z2mLight"


def test_detect_relay_simple(plugin_mod, fixtures):
    assert plugin_mod._detect_device_type(fixtures.RELAY) == "z2mRelay"


def test_detect_relay_with_metering(plugin_mod, fixtures):
    assert plugin_mod._detect_device_type(fixtures.RELAY_WITH_POWER) == "z2mRelay"


def test_detect_relay_writable_state_only(plugin_mod):
    """Plugs exposing only a writable state leaf (no switch composite)."""
    exposes = [
        {"name": "state", "type": "binary", "access": 7,
         "value_on": "ON", "value_off": "OFF"},
        {"name": "linkquality", "type": "numeric", "access": 1},
    ]
    assert plugin_mod._detect_device_type(exposes) == "z2mRelay"


def test_detect_contact_sensor(plugin_mod, fixtures):
    assert plugin_mod._detect_device_type(fixtures.CONTACT) == "z2mContactSensor"


def test_detect_occupancy_sensor(plugin_mod, fixtures):
    assert plugin_mod._detect_device_type(fixtures.OCCUPANCY) == "z2mOccupancySensor"


def test_detect_presence_mmwave_is_occupancy_class(plugin_mod, fixtures):
    """mmWave presence sensors expose 'presence' instead of 'occupancy'.
    Both classify as the same Indigo device type."""
    assert plugin_mod._detect_device_type(fixtures.PRESENCE_MMWAVE) == "z2mOccupancySensor"


def test_detect_water_leak_sensor(plugin_mod, fixtures):
    assert plugin_mod._detect_device_type(fixtures.WATER_LEAK) == "z2mWaterLeakSensor"


def test_detect_environmental_sensor(plugin_mod, fixtures):
    assert plugin_mod._detect_device_type(fixtures.TEMP_HUMIDITY) == "z2mTemperatureSensor"


def test_detect_cover_composite(plugin_mod, fixtures):
    assert plugin_mod._detect_device_type(fixtures.COVER) == "z2mCover"


def test_detect_cover_position_only(plugin_mod):
    """Some blinds expose only a numeric position feature — no cover composite."""
    exposes = [
        {"name": "position",    "type": "numeric", "access": 7,
         "value_min": 0, "value_max": 100},
        {"name": "linkquality", "type": "numeric", "access": 1},
    ]
    assert plugin_mod._detect_device_type(exposes) == "z2mCover"


def test_detect_button(plugin_mod, fixtures):
    assert plugin_mod._detect_device_type(fixtures.BUTTON) == "z2mButton"


def test_detect_repeater_by_lq_only_exposes(plugin_mod, fixtures):
    """A device whose exposes contains only link_quality is a repeater/router."""
    assert plugin_mod._detect_device_type(fixtures.REPEATER_LQ_ONLY) == "z2mRepeater"


def test_detect_repeater_empty_exposes(plugin_mod, fixtures):
    """Some coordinators/routers expose nothing at all."""
    assert plugin_mod._detect_device_type(fixtures.REPEATER_EMPTY) == "z2mSensor"
    # Empty exposes maps to z2mSensor (the catch-all) — repeater detection
    # requires either a model hint or at least the linkquality leaf.


def test_detect_repeater_via_model_name(plugin_mod):
    """Model contains 'repeater' → z2mRepeater regardless of exposes."""
    assert plugin_mod._detect_device_type(
        [{"name": "state", "type": "binary", "access": 7}],
        model="TS0207_Repeater"
    ) == "z2mRepeater"


def test_detect_repeater_smlight_models(plugin_mod):
    """The SLZB-06/-07 family is matched by PREFIX (v2.7.3), not an exact
    list — SLZB-06P10 was created as z2mRelay on 02-09-2026 because it was not
    on the old exact list. Any future SKU in either family must classify too,
    not only the ones enumerated here."""
    for m in ("SLZB-06P7", "SLZB-06P10", "SLZB-06P12", "SLZB-06", "SLZB-07",
              "slzb-06p7", "SLZB-06-Whatever-Next"):
        assert plugin_mod._detect_device_type(
            [{"name": "state", "type": "binary", "access": 7}],
            model=m,
        ) == "z2mRepeater", m


def test_detect_repeater_does_not_match_unrelated_model(plugin_mod):
    """The prefix match must not swallow an unrelated model that happens to
    start similarly — it has to be the SLZB family specifically."""
    assert plugin_mod._detect_device_type(
        [{"name": "state", "type": "binary", "access": 7}],
        model="SLZBish Smart Plug",
    ) == "z2mRelay"


def test_detect_mixed_sensor_falls_back_to_generic(plugin_mod, fixtures):
    """Devices with contact + occupancy together don't fit the specific
    sensor sub-types — they should fall back to the generic z2mSensor."""
    assert plugin_mod._detect_device_type(fixtures.MIXED_SENSOR) == "z2mSensor"


def test_detect_priority_repeater_over_relay(plugin_mod):
    """If model says repeater, that wins even if exposes has writable state."""
    exposes = [
        {"name": "state", "type": "binary", "access": 7,
         "value_on": "ON", "value_off": "OFF"},
    ]
    assert plugin_mod._detect_device_type(exposes, model="TuYa Repeater") == "z2mRepeater"


def test_detect_priority_light_over_relay(plugin_mod):
    """Brightness leaf wins over writable state — bulb has both."""
    exposes = [
        {"name": "state",      "type": "binary",  "access": 7,
         "value_on": "ON", "value_off": "OFF"},
        {"name": "brightness", "type": "numeric", "access": 7},
    ]
    assert plugin_mod._detect_device_type(exposes) == "z2mLight"


def test_detect_priority_cover_over_relay(plugin_mod):
    """Position leaf wins over writable state — blind has both."""
    exposes = [
        {"name": "state",    "type": "binary",  "access": 7},
        {"name": "position", "type": "numeric", "access": 7,
         "value_min": 0, "value_max": 100},
    ]
    assert plugin_mod._detect_device_type(exposes) == "z2mCover"


def test_detect_relay_wins_over_button_with_writable_state(plugin_mod):
    """CONTRACT FLIPPED in v1.9.21 (this test previously asserted z2mButton).
    A writable state alongside an action enum now classifies as z2mRelay:
    decoupled-mode wall switches and scene-capable relays genuinely have both,
    and creating them as buttons loses on/off control of the load PERMANENTLY
    (reclassify only ever converts TOWARD button). The error asymmetry decides
    it — a rare button mis-exposing a writable state leaf still surfaces its
    presses via the dynamic `action` state on the relay device, whereas a
    relay created as a button is unusable for its primary function."""
    exposes = [
        {"name": "state",  "type": "binary", "access": 7,
         "value_on": "ON", "value_off": "OFF"},
        {"name": "action", "type": "enum",   "access": 1,
         "values": ["single", "double", "long"]},
    ]
    assert plugin_mod._detect_device_type(exposes) == "z2mRelay"


def test_detect_none_exposes_is_sensor(plugin_mod):
    """Robust against ``exposes=None`` — empty/None falls through to z2mSensor."""
    assert plugin_mod._detect_device_type(None) == "z2mSensor"


# ── a remote that reports the brightness it sends (deep review 07-12-2026) ───

def test_a_dimmer_remote_with_a_read_only_brightness_is_a_button(plugin_mod):
    """Finding 22: a remote lists the brightness it sends as a number that
    can only be read. It was created as a light nothing could dim, and its
    presses were lost."""
    exposes = [
        {"name": "action", "type": "enum", "access": 1,
         "values": ["on", "off", "brightness_move_up", "brightness_stop"]},
        {"name": "brightness", "type": "numeric", "access": 1},
        {"name": "battery", "type": "numeric", "access": 1},
        {"name": "linkquality", "type": "numeric", "access": 1},
    ]
    assert plugin_mod._detect_device_type(exposes) == "z2mButton"


def test_a_brightness_with_no_access_given_is_not_a_light(plugin_mod):
    exposes = [{"name": "brightness", "type": "numeric"},
               {"name": "linkquality", "type": "numeric", "access": 1}]
    assert plugin_mod._detect_device_type(exposes) != "z2mLight"


def test_a_writable_brightness_beside_an_action_list_is_still_a_light(plugin_mod):
    exposes = [
        {"name": "state", "type": "binary", "access": 7},
        {"name": "brightness", "type": "numeric", "access": 7},
        {"name": "action", "type": "enum", "access": 1, "values": ["on", "off"]},
    ]
    assert plugin_mod._detect_device_type(exposes) == "z2mLight"


def test_an_alarm_or_door_sensor_with_a_button_is_not_a_button(plugin_mod):
    """Finding 82: a leak, smoke or door sensor that also lists an action is
    the sensor. As a button it would never show its alarm."""
    import pytest
    for reading, wanted in (("water_leak", "z2mWaterLeakSensor"),
                            ("smoke", "z2mSensor"),
                            ("contact", "z2mContactSensor")):
        exposes = [
            {"name": reading, "type": "binary", "access": 1},
            {"name": "action", "type": "enum", "access": 1, "values": ["single"]},
            {"name": "battery", "type": "numeric", "access": 1},
        ]
        got = plugin_mod._detect_device_type(exposes)
        if got != wanted:
            pytest.fail(f"{reading} with an action list was made {got}")
