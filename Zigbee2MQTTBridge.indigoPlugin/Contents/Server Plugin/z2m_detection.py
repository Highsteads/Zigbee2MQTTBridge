#! /usr/bin/env python
# -*- coding: utf-8 -*-
# Filename:    z2m_detection.py
# Description: Device-type classification and capability detection, driven entirely
#              by a device's zigbee2mqtt `exposes` definition. This is the layer
#              the device zoo tests exercise against real captured payloads.
#              Extracted from plugin.py in v2.2.0 — it had reached 5,238 lines
#              and every new feature made it worse. Behaviour is unchanged; the
#              names are re-exported from plugin.py so existing imports and the
#              test suite keep working.
# Author:      CliveS & Claude Opus 5
# Date:        14-08-2026
# Version:     1.0

from z2m_helpers import _iter_features

def _interview_unfinished(device_data):
    """True while zigbee2mqtt has not finished interviewing a device.

    A missing definition is the plain case. The other one (v2.20.3): when the
    first interview attempt fails, zigbee2mqtt publishes the device WITH a
    stand-in definition that has no model and exposes nothing but link
    quality, and marks it interview_completed False. Creating from that makes
    every device a repeater, and the type cannot be changed afterwards.
    """
    if device_data.get("definition") is None:
        return True
    if device_data.get("interview_completed") is False:
        return True
    return str(device_data.get("interview_state", "")).upper() in (
        "PENDING", "IN_PROGRESS", "FAILED")


def _interview_gave_up(device_data):
    """True when zigbee2mqtt says the interview FAILED, as against still
    running. Waiting does not cure that one: the device has to be interviewed
    again (or paired again) in zigbee2mqtt, so the log must not say 'not yet
    interviewed' (deep review 07-12-2026, U4).

    The gate itself (_interview_unfinished) is left as wide as it was. Whether
    zigbee2mqtt ever publishes a failed interview beside a real definition was
    not measured, and holding back a device costs one more interview, where
    creating it from a stand-in fixes the wrong type for good.
    """
    return str(device_data.get("interview_state", "")).upper() == "FAILED"


def _detect_device_type(exposes, model=""):
    """
    Determine the best Indigo device type for a zigbee2mqtt device from its
    exposes list.  Priority: Repeater > Light > Cover > Relay > Sensor (default).

    Returns one of: "z2mLight", "z2mRelay", "z2mContactSensor", "z2mOccupancySensor",
                    "z2mWaterLeakSensor", "z2mSoilSensor", "z2mTemperatureSensor",
                    "z2mSensor", "z2mCover", "z2mRepeater"
    """
    # Repeater: model name contains "repeater", or is a known coordinator/repeater
    # model that exposes a writable state (e.g. SMLIGHT SLZB series).
    _KNOWN_REPEATER_MODELS = {
        "ts0207_repeater",  # Tuya USB repeater
    }
    # SMLIGHT SLZB-06/-07 hardware ships as a family of variants (P7, P10, P12,
    # the bare board...) that all run as coordinator/repeater radios. An exact
    # list needs a new entry for every new SKU and silently misses the next one
    # — live-hit 02-09-2026, when the SLZB-06P10 (not on the list) was created
    # as z2mRelay instead of z2mRepeater. Match the family by prefix instead.
    _KNOWN_REPEATER_MODEL_PREFIXES = ("slzb-06", "slzb-07")
    model_lower = model.lower() if model else ""
    if ("repeater" in model_lower or model_lower in _KNOWN_REPEATER_MODELS
            or model_lower.startswith(_KNOWN_REPEATER_MODEL_PREFIXES)):
        return "z2mRepeater"
    if exposes:
        feature_names = {feat.get("name") for feat in _iter_features(exposes)}
        if feature_names <= {"linkquality", "link_quality"} or not feature_names:
            return "z2mRepeater"

    if not exposes:
        return "z2mSensor"

    # Drop malformed (non-dict) entries once, so the direct top-level loops
    # below can't crash on a junk element (v1.9.22 — _iter_features already
    # skips them, but `for entry in exposes` does not).
    exposes = [e for e in exposes if isinstance(e, dict)]
    if not exposes:
        return "z2mSensor"

    # Check for Light (composite type "light" OR nested "brightness" feature)
    for entry in exposes:
        if entry.get("type") == "light":
            return "z2mLight"
    # Also detect lights that expose "brightness" at any nesting level. It
    # must be WRITABLE (access bit 2), as the cover and relay rules ask: a
    # dimmer remote reports the brightness it sends as a read-only number
    # beside its action list, and was created as a light that nothing could
    # dim and whose presses were lost (deep review 07-12-2026, finding 22).
    for feat in _iter_features(exposes):
        if (feat.get("name") == "brightness" and feat.get("type") == "numeric"
                and (feat.get("access", 0) or 0) & 2):
            return "z2mLight"

    # Check for Thermostat/TRV (composite type "climate") — v1.10.0. Checked
    # BEFORE cover so a TRV's valve-position leaf can never reach the cover
    # rule, and before lock/button/relay so climate always wins.
    for entry in exposes:
        if entry.get("type") == "climate":
            return "z2mThermostat"

    # Check for Lock (composite type "lock") — v1.10.0. Before the button and
    # relay checks: a lock's writable binary state (LOCK/UNLOCK) would
    # otherwise classify as z2mRelay and be sent ON/OFF.
    for entry in exposes:
        if entry.get("type") == "lock":
            return "z2mLock"

    # Check for Cover (composite type "cover", or a WRITABLE flat "position"
    # feature outside a climate composite). The writability + no-climate gates
    # (v1.9.21) stop TRVs being created as blinds: Tuya/Moes TRVs expose a
    # read-only valve-position percentage, and treating that as a cover sends
    # OPEN/CLOSE commands at a radiator valve. A genuine flat-expose cover's
    # position is writable (access bit 1).
    for entry in exposes:
        if entry.get("type") == "cover":
            return "z2mCover"
    if not any(entry.get("type") == "climate" for entry in exposes):
        for feat in _iter_features(exposes):
            if feat.get("name") == "position" and (feat.get("access", 0) & 2):
                return "z2mCover"

    # Check for Button/Scene controller (has "action" enum feature — TuYa TS0042, Ikea remotes etc.)
    # TWO gates before we accept the button classification:
    # 1. Not when the device reports presence/occupancy/motion/pir: on such
    #    sensors the `action` enum carries region/presence events (enter/leave/
    #    occupied), not scene-controller presses — the sensor is the primary
    #    type. Without this the Aqara FP1 (RTCZCGQ11LM: presence + action) was
    #    mis-classified as a button and lost its presence semantics (v1.9.17).
    # 2. Not when the device has an output capability (switch composite or
    #    writable binary state): a decoupled-mode wall switch or scene-capable
    #    relay must be created as z2mRelay or its load can never be switched
    #    from Indigo (v1.9.21 — mirrors _should_reclassify_as_button, which
    #    already refused to CONVERT such a device but couldn't undo a wrong
    #    creation). Its scene presses surface via the dynamic `action` state.
    # 3. Not when the device is an alarm or a contact sensor (deep review
    #    07-12-2026, finding 14): smoke, gas, carbon monoxide, water leak or
    #    contact. Created as a button, its on/off state would never show the
    #    alarm, and no trigger on it would ever run.
    _btn_names = {feat.get("name") for feat in _iter_features(exposes)}
    if not (_btn_names & {"presence", "occupancy", "motion", "pir",
                          "smoke", "gas", "carbon_monoxide", "water_leak",
                          "contact"}):
        _has_output = any(entry.get("type") == "switch" for entry in exposes) or any(
            feat.get("name") == "state" and feat.get("type") == "binary"
            and (feat.get("access", 0) & 2)
            for feat in _iter_features(exposes)
        )
        if not _has_output:
            for feat in _iter_features(exposes):
                if feat.get("name") == "action" and feat.get("type") == "enum":
                    return "z2mButton"

    # Check for Relay (writable binary "state" feature at top level or inside "switch" composite)
    for entry in exposes:
        if entry.get("type") == "switch":
            # switch composites always contain a writable state feature
            return "z2mRelay"
    for feat in _iter_features(exposes):
        if (feat.get("name") == "state"
                and feat.get("type") == "binary"
                and (feat.get("access", 0) & 2)):  # bit 1 = writable
            return "z2mRelay"

    # Distinguish sensor sub-types before falling back to generic sensor
    feature_names = {feat.get("name") for feat in _iter_features(exposes)}
    has_contact    = "contact"    in feature_names
    has_occupancy  = "occupancy"  in feature_names
    has_presence   = "presence"   in feature_names
    has_water_leak = "water_leak" in feature_names
    has_temp       = "temperature" in feature_names
    has_humidity   = "humidity"    in feature_names
    has_pressure   = "pressure"    in feature_names
    has_illuminance = any(n in feature_names for n in ("illuminance", "illuminance_lux"))
    has_smoke      = "smoke"      in feature_names
    has_gas_or_co  = bool(feature_names & {"gas", "carbon_monoxide"})

    # A smoke alarm is the generic sensor, whatever else it measures: only that
    # type raises its native on/off state for smoke. A Tuya 228WZH reports
    # temperature and humidity too, and used to fall through to the
    # environmental type below, whose on/off state never moves (2.11.0).
    # The same goes for a gas or carbon monoxide alarm (deep review
    # 07-12-2026, finding 16).
    if has_smoke or has_gas_or_co:
        return "z2mSensor"

    # Pure contact sensor: has contact, no occupancy/presence/water_leak
    if has_contact and not has_occupancy and not has_presence and not has_water_leak:
        return "z2mContactSensor"

    # Occupancy/presence sensor: has occupancy or presence, no contact
    if (has_occupancy or has_presence) and not has_contact:
        return "z2mOccupancySensor"

    # Water leak sensor: has water_leak, no contact/occupancy
    if has_water_leak and not has_contact and not has_occupancy and not has_presence:
        return "z2mWaterLeakSensor"

    # Soil moisture sensor (2.27.0): soil moisture is the reading it is
    # bought for, so it is the main value, ahead of the air temperature and
    # humidity it may also report (HOBEIAN ZG-303Z, Third Reality 3RSM0347Z).
    # Before 2.27.0 these became the environmental type below, which shows
    # temperature. Only a new device is made this type: nothing changes the
    # type of a device that exists (Change Device Type offers it).
    has_soil = "soil_moisture" in feature_names
    if (has_soil and not has_contact and not has_occupancy and not has_presence
            and not has_water_leak):
        return "z2mSoilSensor"

    # Environmental sensor: temperature/humidity/pressure/illuminance, no binary alarms
    has_env = has_temp or has_humidity or has_pressure or has_illuminance
    if has_env and not has_contact and not has_occupancy and not has_presence and not has_water_leak:
        return "z2mTemperatureSensor"

    # Default: generic catch-all (mixed capabilities or unknown)
    return "z2mSensor"


def _switch_layout(exposes):
    """(state key the device itself uses, channels that need their own device).

    A multi-channel switch publishes one switch per channel, each with its
    property suffixed by the channel: state_l1, state_l2 (zigbee-herdsman-
    converters, Base.withEndpoint). Many — a Tuya TS0002 among them — have NO
    plain `state` at all, so before 2.12.0 the device never showed on or off
    and its On/Off went to whatever channel zigbee2mqtt picked as default.

    With no plain state, the device follows its first channel and the rest
    are offered as their own devices. With a plain state as well, the device
    keeps it and every channel is offered.
    """
    channels, plain = [], False
    for entry in exposes or []:
        if entry.get("type") != "switch":
            continue
        endpoint = entry.get("endpoint")
        if not endpoint:
            plain = True
        elif str(endpoint) not in channels:
            channels.append(str(endpoint))
    if not channels:
        return "state", []
    if plain:
        return "state", channels
    return f"state_{channels[0]}", channels[1:]


def _light_layout(exposes):
    """(key suffix the light itself uses, channels that need their own device).

    A multi-gang dimmer publishes one light per channel, each feature's
    property suffixed by the channel: state_l1, brightness_l1, state_l2,
    brightness_l2 (zigbee-herdsman-converters, Base.withEndpoint; the
    zigbee2mqtt device page for the Tuya TS110E_2gang_2, read 10-12-2026,
    lists exactly those and no light without a channel). Before 2.26.0 the
    device read and sent plain state and brightness, which such a dimmer
    neither reports nor routes to a known gang.

    The same rule as a switch (_switch_layout): with no plain light, the
    device follows its first channel ("_l1") and the rest are offered as
    their own devices; with a plain light as well, it keeps the plain keys
    ("") and every channel is offered. An ordinary bulb gives ("", []).
    """
    channels, plain = [], False
    for entry in exposes or []:
        if not isinstance(entry, dict) or entry.get("type") != "light":
            continue
        endpoint = entry.get("endpoint")
        if not endpoint:
            plain = True
        elif str(endpoint) not in channels:
            channels.append(str(endpoint))
    if not channels:
        return "", []
    if plain:
        return "", channels
    return f"_{channels[0]}", channels[1:]


def _detect_light_capabilities(exposes):
    """Return dict of capability flags for a z2mLight device."""
    has_color_temp = False
    has_color      = False
    for feat in _iter_features(exposes):
        name = feat.get("name", "")
        if name == "color_temp":
            has_color_temp = True
        elif name in ("color_xy", "color_hs", "color"):
            has_color = True
    return {
        "has_brightness":  True,
        "has_color_temp":  has_color_temp,
        "has_color":       has_color,
    }


def _detect_contact_sensor_capabilities(exposes):
    """Return capability flags for a z2mContactSensor device."""
    names = {feat.get("name") for feat in _iter_features(exposes)}
    return {
        "has_battery": "battery" in names,
    }


def _detect_occupancy_sensor_capabilities(exposes):
    """Return capability flags for a z2mOccupancySensor device."""
    names = {feat.get("name") for feat in _iter_features(exposes)}
    return {
        "has_battery":      "battery"      in names,
        "has_pir":          "occupancy"    in names,
        "has_presence":     "presence"     in names,
        "has_illuminance":  any(n in names for n in ("illuminance", "illuminance_lux")),
        "has_temperature":  "temperature"  in names,
        "has_humidity":     "humidity"     in names,
    }


def _detect_water_leak_sensor_capabilities(exposes):
    """Return capability flags for a z2mWaterLeakSensor device."""
    names = {feat.get("name") for feat in _iter_features(exposes)}
    return {
        "has_battery":     "battery"     in names,
        "has_temperature": "temperature" in names,  # some leak sensors also report temp
    }


def _detect_temperature_sensor_capabilities(exposes):
    """Return capability flags for a z2mTemperatureSensor device."""
    names = {feat.get("name") for feat in _iter_features(exposes)}
    return {
        "has_battery":     "battery"     in names,
        "has_temperature": "temperature" in names,
        "has_humidity":    "humidity"    in names,
        "has_pressure":    "pressure"    in names,
        "has_illuminance": any(n in names for n in ("illuminance", "illuminance_lux")),
    }


def _detect_soil_sensor_capabilities(exposes):
    """Return capability flags for a z2mSoilSensor device (2.27.0)."""
    names = {feat.get("name") for feat in _iter_features(exposes)}
    return {
        "has_soil_moisture": "soil_moisture" in names,
        "has_battery":       "battery"       in names,
        "has_temperature":   "temperature"   in names,
        "has_humidity":      "humidity"      in names,
        "has_illuminance":   any(n in names for n in ("illuminance", "illuminance_lux")),
    }


def _detect_sensor_capabilities(exposes):
    """Return capability flags for a generic z2mSensor device (catch-all)."""
    names = {feat.get("name") for feat in _iter_features(exposes)}
    return {
        "has_temperature":  "temperature"  in names,
        "has_humidity":     "humidity"     in names,
        "has_contact":      "contact"      in names,
        "has_occupancy":    ("occupancy" in names or "presence" in names or "motion" in names),
        "has_water_leak":   "water_leak"   in names,
        "has_smoke":        "smoke"        in names,
        "has_battery":      "battery"      in names,
        "has_pressure":     "pressure"     in names,
        "has_illuminance":  any(n in names for n in ("illuminance", "illuminance_lux")),
    }


def _detect_relay_capabilities(exposes):
    """Return dict of relay capability flags for a z2mRelay device."""
    names = {feat.get("name") for feat in _iter_features(exposes)}
    return {
        "has_power":  "power"  in names,
        "has_energy": "energy" in names,
    }


def _build_capabilities_display(device_type_id, caps):
    """Build a human-readable capabilities string for the device ConfigUI."""
    parts = []
    if device_type_id == "z2mLight":
        parts.append("on/off")
        if caps.get("has_brightness"):
            parts.append("brightness")
        if caps.get("has_color_temp"):
            parts.append("color temp")
        if caps.get("has_color"):
            parts.append("full color")
    elif device_type_id == "z2mRelay":
        parts.append("on/off")
        if caps.get("has_power"):
            parts.append("power (W)")
        if caps.get("has_energy"):
            parts.append("energy (kWh)")
    elif device_type_id == "z2mContactSensor":
        parts.append("contact (open/closed)")
        if caps.get("has_battery"):
            parts.append("battery")
    elif device_type_id == "z2mOccupancySensor":
        parts.append("occupancy/presence")
        if caps.get("has_illuminance"):
            parts.append("illuminance")
        if caps.get("has_temperature"):
            parts.append("temperature")
        if caps.get("has_humidity"):
            parts.append("humidity")
        if caps.get("has_battery"):
            parts.append("battery")
    elif device_type_id == "z2mWaterLeakSensor":
        parts.append("water leak")
        if caps.get("has_temperature"):
            parts.append("temperature")
        if caps.get("has_battery"):
            parts.append("battery")
    elif device_type_id == "z2mTemperatureSensor":
        if caps.get("has_temperature"):
            parts.append("temperature")
        if caps.get("has_humidity"):
            parts.append("humidity")
        if caps.get("has_pressure"):
            parts.append("pressure")
        if caps.get("has_illuminance"):
            parts.append("illuminance")
        if caps.get("has_battery"):
            parts.append("battery")
        if not parts:
            parts.append("environmental sensor")
    elif device_type_id == "z2mSoilSensor":
        parts.append("soil moisture")
        if caps.get("has_temperature"):
            parts.append("temperature")
        if caps.get("has_humidity"):
            parts.append("humidity")
        if caps.get("has_illuminance"):
            parts.append("illuminance")
        if caps.get("has_battery"):
            parts.append("battery")
    elif device_type_id == "z2mSensor":
        if caps.get("has_temperature"):
            parts.append("temperature")
        if caps.get("has_humidity"):
            parts.append("humidity")
        if caps.get("has_contact"):
            parts.append("contact")
        if caps.get("has_occupancy"):
            parts.append("motion/occupancy")
        if caps.get("has_water_leak"):
            parts.append("water leak")
        if caps.get("has_illuminance"):
            parts.append("illuminance")
        if caps.get("has_pressure"):
            parts.append("pressure")
        if caps.get("has_battery"):
            parts.append("battery")
        if not parts:
            parts.append("generic sensor")
    elif device_type_id == "z2mRepeater":
        parts.append("repeater / router")
    elif device_type_id == "z2mCover":
        parts.append("position (0-100)")
        if caps.get("has_tilt"):
            parts.append("tilt")
    elif device_type_id == "z2mButton":
        parts.append("button actions")
        if caps.get("has_battery"):
            parts.append("battery")
    return ", ".join(parts) if parts else device_type_id
