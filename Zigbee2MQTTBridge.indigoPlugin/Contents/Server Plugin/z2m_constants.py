#! /usr/bin/env python
# -*- coding: utf-8 -*-
# Filename:    z2m_constants.py
# Description: Plugin-wide constants: identity, timings, the declared lastAction
#              enum, the per-type handled-payload-key map, and the Indigo state
#              names that must never be used as dynamic state IDs.
#              Extracted from plugin.py in v2.2.0 — it had reached 5,238 lines
#              and every new feature made it worse. Behaviour is unchanged; the
#              names are re-exported from plugin.py so existing imports and the
#              test suite keep working.
# Author:      CliveS & Claude Opus 5
# Date:        14-08-2026
# Version:     1.0

# ── Constants ─────────────────────────────────────────────────────────────────
PLUGIN_ID      = "com.clives.indigoplugin.z2mbridge"
PLUGIN_NAME    = "Zigbee2MQTT Bridge"
# Plugin version is read dynamically from Info.plist via self.pluginVersion;
# do NOT hardcode here — Info.plist is the single source of truth.

RECONNECT_DELAY      = 30   # seconds between MQTT reconnect attempts
# Application-level liveness backstop (paho's own auto-reconnect can wedge silently):
MQTT_SILENCE_LIMIT   = 300  # no inbound MQTT message for this long => rebuild the client
MQTT_WATCHDOG_EVERY  = 30   # seconds between liveness checks in runConcurrentThread
DEVICE_LIST_WAIT     = 30   # seconds to wait for a retained bridge/devices before saying it is missing
STATE_REQUEST_DELAY  = 2    # seconds after deviceStartComm before requesting state
# v2.18.0 link health (z2m_link_health.py):
LINK_DOWN_GRACE      = 180  # seconds a bridge may be unreachable before its devices are marked "bridge down"
LINK_CHECK_EVERY     = 5    # seconds between link-health checks in runConcurrentThread
# Live evidence per bridge (deep review 07-12-2026, z2m_link_health.py):
PROBE_ANSWER_WAIT    = 30   # seconds a bridge has to answer its own health check before it is "not answering"
PROBE_ECHO_WAIT      = 10   # seconds for the watchdog probe's broker echo before the connection counts as wedged
BRIDGE_REFRESH_DELAY = 30   # seconds after a bridge comes back before its mains devices are asked, if no device list came
# v2.19.0 (z2m_availability_config.py):
AVAILABILITY_WAIT    = 600  # seconds after connecting with no availability message before warning it is off
DEVICE_FOLDER_NAME   = "Zigbee2MQTT"
# Plugin pref holding the id of the folder new devices go in, so a renamed
# folder is still found (deep review 07-12-2026, finding 171).
PREF_DEVICE_FOLDER   = "newDeviceFolderId"
# The folder name that remembered id was found or made for (v2.21.0). When
# the Folder for New Devices setting names another folder, the id is not used.
# An install from before 2.21.0 has none: its id was the usual folder's.
PREF_DEVICE_FOLDER_FOR = "newDeviceFolderFor"
# What a reading says while the device has not sent one. Indigo holds a zero
# for every declared state from the moment a device is made, so the number
# cannot be left out: the display text is what tells it from a real reading,
# and the plugin's own readers go by it (findings 79, 86, 87, 123).
NOT_REPORTED_UI      = "Not reported yet"
NEW_DEVICE_WINDOW    = 120  # seconds after creating a device in which its first start counts as new

# Declared lastAction enum Option values (must stay in sync with the z2mButton
# <State id="lastAction"> <List> in Devices.xml). _normalise_action maps any token
# NOT in this set to "other", so a multi-function remote's action always lands on a
# real Option (and fires its auto-generated lastAction.<value> bool sub-state)
# instead of writing a token the enum can't display — which silently vanished.
_BUTTON_ACTION_VALUES = frozenset({
    "single", "double", "triple", "quadruple", "hold", "release", "press",
    "on", "off", "toggle",
    "brightnessMoveUp", "brightnessMoveDown", "brightnessStop",
    "brightnessStepUp", "brightnessStepDown",
    "arrowLeftClick", "arrowRightClick", "arrowLeftHold", "arrowRightHold",
    "arrowLeftRelease", "arrowRightRelease",
    "colorTemperatureMoveUp", "colorTemperatureMoveDown",
    "moveUp", "moveDown", "upPress", "downPress", "upHold", "downHold",
    # Rotary and dial remotes (2.27.0): which way it was turned.
    "rotateLeft", "rotateRight", "colorTemperatureStepUp", "colorTemperatureStepDown",
    "saturationMove", "hueMove", "hueStop",
    "other",
})

# MQTT payload keys consumed for EVERY device type (mesh/meta fields that either
# every handler writes semantically, or the plugin deliberately swallows).
# last_seen left this set in v1.10.0 — _capture_raw_fields transforms it into a
# human-readable `lastSeen` dynamic String state instead of swallowing it.
_ALWAYS_CONSUMED_KEYS = {
    # Handled by the OTA mixin, which turns it into update* states.
    "update", "update_available",
    "linkquality",                    # written as linkQuality by every handler
    "update_available", "update",     # OTA meta — deliberately not states
    "click",                          # legacy reclassification trigger only
}

# Payload keys each device type's _process_*_state handler ACTUALLY writes as
# named states. _capture_raw_fields skips these (plus _ALWAYS_CONSUMED_KEYS) for
# the device's own type and imports everything else as a typed dynamic state.
#
# v1.9.21: this replaces the old single global _HANDLED_PAYLOAD_KEYS set, which
# claimed keys NO handler wrote (smoke/vibration/tamper/voltage/current/
# battery_low) and claimed keys globally that only SOME types handle — so a
# smoke alarm, a contact sensor's temperature or a metering bulb's power was
# neither semantically handled NOR dynamically captured: silent total data loss.
_HANDLED_KEYS_BY_TYPE = {
    "z2mLight":             {"state", "brightness", "color_temp", "color_mode", "color"},
    "z2mGroupLight":        {"state", "brightness", "color_temp", "color_mode", "color"},
    "z2mRelay":             {"state", "power", "energy"},
    "z2mGroupRelay":        {"state"},
    "z2mCover":             {"state", "position", "tilt"},
    "z2mButton":            {"action", "battery"},
    "z2mRepeater":          set(),
    "z2mContactSensor":     {"contact", "battery"},
    # "pir" is NOT here (deep review 07-12-2026, finding 151): the handler
    # folds it into the motion reading but gives it no state of its own, so
    # listing it kept it out of sight. Left out, it is captured as the dynamic
    # state "pir", which also lets a restart find it still true.
    "z2mOccupancySensor":   {"motion", "occupancy", "presence", "illuminance",
                             "illuminance_lux", "temperature", "humidity", "battery"},
    "z2mWaterLeakSensor":   {"water_leak", "temperature", "battery"},
    "z2mTemperatureSensor": {"temperature", "humidity", "pressure", "illuminance",
                             "illuminance_lux", "battery"},
    "z2mSoilSensor":        {"soil_moisture", "temperature", "humidity", "illuminance",
                             "illuminance_lux", "battery"},
    "z2mSensor":            {"smoke", "water_leak", "motion", "occupancy", "presence",
                             "pir", "contact", "temperature", "humidity", "pressure",
                             "illuminance", "illuminance_lux", "battery"},
    "z2mLock":              {"state", "lock_state", "battery"},
    # preset and fan_mode are the declared states `preset` and `deviceFanMode`
    # (v2.25.0). occupied_cooling_setpoint is NOT here: it reaches Indigo's
    # setpointCool only on a thermostat that has one to set, so it is still
    # picked up as the plain state it always was.
    "z2mThermostat":        {"local_temperature", "current_heating_setpoint",
                             "occupied_heating_setpoint", "system_mode",
                             "running_state", "position", "battery",
                             "preset", "fan_mode"},
}

# Conservative fallback for any type not in the table (e.g. future types):
# the union of everything any handler writes — matches the old global set's
# behaviour minus the never-written keys.
_HANDLED_KEYS_FALLBACK = set().union(*_HANDLED_KEYS_BY_TYPE.values())


def _handled_keys_for(device_type_id):
    """Keys _capture_raw_fields must NOT import for this device type."""
    return _ALWAYS_CONSUMED_KEYS | _HANDLED_KEYS_BY_TYPE.get(
        device_type_id, _HANDLED_KEYS_FALLBACK)

# Indigo-reserved state names to avoid as dynamic state IDs (silently shadow
# native device properties — see global CLAUDE.md and feedback_indigo_state_visibility).
# "fanMode" is NOT here: it is a property of Indigo's thermostat class only, and
# the thermostat already writes fan_mode to deviceFanMode. A fan or air purifier
# reporting fan_mode has always had a dynamic fanMode state that triggers read.
_RESERVED_STATE_NAMES = {
    "batteryLevel", "brightnessLevel", "onOffState", "sensorValue",
    "whiteTemperature", "redLevel", "greenLevel", "blueLevel",
    "coolerIsOn", "heaterIsOn", "hvacOperationMode", "temperatureInput1",
    "setpointHeat", "setpointCool",
}
