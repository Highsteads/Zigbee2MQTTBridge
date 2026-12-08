#! /usr/bin/env python
# -*- coding: utf-8 -*-
# Filename:    z2m_device_commands.py
# Description: Device commands a user chooses (v2.22.0): Identify a Device...
#              and the Identify action, Start Light Effect, hold to dim (Start
#              and Stop Brightening or Dimming, Start and Stop Warmer or
#              Cooler) and Set Cover Tilt.
#
#              Each is offered only where zigbee2mqtt's cached definition of
#              the device says it can be done: a writable `identify`, `effect`
#              or `tilt` feature, or for the moves a writable `brightness` or
#              `color_temp` on a light (a group: on any member). Every value is
#              checked against that definition before anything is sent, and
#              nothing is ever sent again by itself, with one exception: a
#              move a user started is stopped by the plugin after a set time
#              (10 s unless changed) if no stop came, in case the stop was
#              lost. That safety stop is cancelled by the stop, or by any later
#              command to that light from the plugin.
#
#              The payloads, from zigbee2mqtt's device pages (read 08-12-2026):
#              {"identify": "identify"}, {"effect": "<one of its values>"},
#              {"brightness_move": <rate, negative dims>} and "stop" to stop,
#              {"brightness_move_onoff": <rate>} which turns a light on from
#              off, {"color_temp_move": <rate, positive is warmer>} and "stop",
#              and {"tilt": 0-100} on a cover. `brightness_move` and
#              `color_temp_move` are not listed in a light's exposes:
#              zigbee2mqtt accepts them on any light with brightness or colour
#              temperature, so those features are what is looked for.
#              Identify and effect are write-only, so managed settings never
#              list them (design point 28).
# Author:      CliveS & Claude Opus 5.5
# Date:        08-12-2026
# Version:     1.0

import time

import z2m_helpers
from z2m_groups import is_group
from z2m_helpers import _iter_features
from z2m_secondary import is_secondary

try:
    import indigo  # noqa: F401  — injected by the plugin host at runtime
except ImportError:
    indigo = None


def log(*args, **kwargs):
    return z2m_helpers.log(*args, **kwargs)


def log_activity(*args, **kwargs):
    return z2m_helpers.log_activity(*args, **kwargs)


ACCESS_SET = 2

MOVE_BRIGHTNESS = "brightness"
MOVE_COLOR_TEMP = "color_temp"
# What each move sends, and the payload keys that belong to it.
MOVE_KEYS = {MOVE_BRIGHTNESS: ("brightness_move", "brightness_move_onoff"),
             MOVE_COLOR_TEMP: ("color_temp_move",)}
MOVE_WORDS = {MOVE_BRIGHTNESS: "brightening or dimming",
              MOVE_COLOR_TEMP: "getting warmer or cooler"}
MOVE_RATE_DEFAULT = 40
MOVE_RATE_MAX = {MOVE_BRIGHTNESS: 255, MOVE_COLOR_TEMP: 500}
SAFETY_STOP_DEFAULT = 10
SAFETY_STOP_MAX = 300

IDENTIFY_MENU_ID = "identifyDeviceMenu"


def _whole(raw, low, high, default=None):
    """A whole number from low to high from a dialog field, or None. Blank
    gives the default when there is one."""
    if isinstance(raw, bool):
        return None
    text = str(raw if raw is not None else "").strip()
    if not text and default is not None:
        return default
    # "inf" and "1e999" are numbers to float() and an OverflowError to int().
    try:
        number = float(text)
        whole  = int(number)
    except (ValueError, OverflowError):
        return None
    if number != whole:
        return None
    return whole if low <= whole <= high else None


def _writable(feature):
    access = feature.get("access", 0) if isinstance(feature, dict) else 0
    return isinstance(access, int) and not isinstance(access, bool) \
        and bool(access & ACCESS_SET)


def _writable_feature(exposes, name):
    """The first writable feature of this name, or None."""
    for feature in _iter_features(exposes or []):
        if feature.get("name") == name and _writable(feature) \
                and not feature.get("features"):
            return feature
    return None


def _key(feature, name):
    """The payload key: the feature's property (it may carry an endpoint)."""
    return str(feature.get("property") or name)


class DeviceCommandsMixin:
    """See the file header above."""

    def _init_device_commands(self):
        # (dev id, kind) -> {"due": monotonic time, "topic", "name"}: the
        # safety stop of a move a user started. Guarded by maps_lock.
        self._move_safety = {}

    # ── What a device can do, from zigbee2mqtt's definition ─────────────────

    def _cached_exposes(self, dev):
        """The exposes zigbee2mqtt lists for a radio, or None when unknown."""
        ieee = str(dev.ownerProps.get("ieee_address") or "").strip()
        data = self.bridge_devices.get(ieee) if ieee else None
        if not isinstance(data, dict):
            return None
        definition = data.get("definition")
        if not isinstance(definition, dict):
            return None
        exposes = definition.get("exposes")
        return exposes if isinstance(exposes, list) else None

    def _feature_for(self, dev, name):
        if dev is None or dev.deviceTypeId == "z2mCoordinator" or is_secondary(dev) \
                or is_group(dev):
            return None
        return _writable_feature(self._cached_exposes(dev), name)

    def _effect_values(self, dev):
        feature = self._feature_for(dev, "effect")
        if feature is None:
            return []
        values = []
        for value in feature.get("values") or []:
            if isinstance(value, (str, int)) and not isinstance(value, bool) \
                    and str(value) not in values:
                values.append(str(value))
        return values

    def _can_move(self, dev, kind):
        """True when a light, or any light in a group, has a writable
        brightness (or colour temperature) that zigbee2mqtt can move."""
        name = MOVE_BRIGHTNESS if kind == MOVE_BRIGHTNESS else MOVE_COLOR_TEMP
        if is_group(dev):
            prefix = self._device_prefix(dev)
            entry = (self.bridge_groups.get(prefix) or {}).get(self._group_id(dev))
            if not isinstance(entry, dict):
                return False
            for _ieee, data in self._group_members(entry, prefix):
                exposes = (((data or {}).get("definition") or {}).get("exposes")) or []
                if self._light_feature(exposes, name) is not None:
                    return True
            return False
        if dev.deviceTypeId != "z2mLight":
            return False
        return self._light_feature(self._cached_exposes(dev) or [], name) is not None

    @staticmethod
    def _light_feature(exposes, name):
        for entry in exposes or []:
            if isinstance(entry, dict) and entry.get("type") == "light":
                found = _writable_feature(entry.get("features") or [], name)
                if found is not None:
                    return found
        return None

    def _set_topic(self, dev):
        fname = str(dev.pluginProps.get("friendly_name") or "").strip()
        if not fname:
            return None
        return f"{self._device_prefix(dev)}/{fname}/set"

    # ── Identify ─────────────────────────────────────────────────────────────

    def list_identify_devices(self, filter="", valuesDict=None, typeId="", targetId=0):
        rows = [(str(d.id), d.name) for d in indigo.devices.iter(self.pluginId)
                if self._feature_for(d, "identify") is not None]
        return sorted(rows, key=lambda r: r[1].lower()) \
            or [("none", "-- no device can identify itself --")]

    def _identify(self, dev, where):
        feature = self._feature_for(dev, "identify")
        topic = self._set_topic(dev) if dev is not None else None
        if feature is None or topic is None:
            name = dev.name if dev is not None else "The device"
            log(f"{where}: zigbee2mqtt lists no way for {name} to identify "
                f"itself, so nothing was sent.", level="WARNING")
            return False
        values = [str(v) for v in (feature.get("values") or []) if isinstance(v, str)]
        value = "identify" if "identify" in values or not values else values[0]
        return self._publish_cmd(topic, {_key(feature, "identify"): value}, dev,
                                 "identify")

    def menu_identify_device(self, valuesDict=None, typeId=None):
        chosen = str((valuesDict or {}).get("targetDevice") or "").strip()
        try:
            dev = indigo.devices[int(chosen)]
        except (KeyError, TypeError, ValueError):
            log("No device chosen to identify.", level="WARNING")
            return True
        if self._identify(dev, "Identify a Device"):
            log(f"{dev.name}: asked it to identify itself. Most devices blink "
                f"or beep for a few seconds.")
        return True

    def action_identify(self, action, dev=None, callerWaitingForResult=None):
        dev = self._action_device(action, dev, "Identify")
        if dev is not None:
            self._identify(dev, "Identify")

    def _action_device(self, action, dev, where):
        if dev is not None:
            return dev
        try:
            return indigo.devices[action.deviceId]
        except (KeyError, AttributeError, TypeError):
            log(f"{where}: no device given.", level="WARNING")
            return None

    # ── Light effects ────────────────────────────────────────────────────────

    def list_device_effects(self, filter="", valuesDict=None, typeId="", targetId=0):
        try:
            dev = indigo.devices[int(targetId)]
        except (KeyError, TypeError, ValueError):
            dev = None
        values = self._effect_values(dev) if dev is not None else []
        return [(v, v.replace("_", " ")) for v in values] \
            or [("none", "-- this light lists no effects --")]

    def action_start_effect(self, action, dev=None, callerWaitingForResult=None):
        dev = self._action_device(action, dev, "Start Light Effect")
        if dev is None:
            return
        wanted = str(action.props.get("effect") or "").strip()
        values = self._effect_values(dev)
        topic = self._set_topic(dev)
        if wanted not in values or topic is None:
            why = ("it lists no effects" if not values else
                   f"'{wanted}' is not one of its effects ({', '.join(values)})")
            log(f"{dev.name}: Start Light Effect not sent: zigbee2mqtt says "
                f"{why}.", level="WARNING")
            return
        feature = self._feature_for(dev, "effect")
        self._publish_cmd(topic, {_key(feature, "effect"): wanted}, dev,
                          f"effect {wanted}")

    # ── Hold to dim: moves and their safety stop ─────────────────────────────

    def _move_props(self, props, kind):
        """(rate with its sign, safety seconds, turn on) or None."""
        rate = _whole(props.get("rate"), 1, MOVE_RATE_MAX[kind], MOVE_RATE_DEFAULT)
        safety = _whole(props.get("safetySeconds"), 1, SAFETY_STOP_MAX,
                        SAFETY_STOP_DEFAULT)
        direction = str(props.get("direction") or "").strip()
        ups = {MOVE_BRIGHTNESS: "up", MOVE_COLOR_TEMP: "warmer"}
        downs = {MOVE_BRIGHTNESS: "down", MOVE_COLOR_TEMP: "cooler"}
        if rate is None or safety is None or direction not in (ups[kind], downs[kind]):
            return None
        signed = rate if direction == ups[kind] else -rate
        turn_on = props.get("turnOn") in (True, "true", "True")
        return signed, safety, turn_on

    def _start_move(self, action, dev, kind, where):
        dev = self._action_device(action, dev, where)
        if dev is None:
            return
        values = self._move_props(action.props, kind)
        topic = self._set_topic(dev)
        if not self._can_move(dev, kind) or topic is None:
            log(f"{dev.name}: {where} not sent: zigbee2mqtt does not say this "
                f"light can do it.", level="WARNING")
            return
        if values is None:
            log(f"{dev.name}: {where} not sent: the rate, direction or safety "
                f"stop time is not valid.", level="ERROR")
            return
        rate, safety, turn_on = values
        key = MOVE_KEYS[kind][1] if kind == MOVE_BRIGHTNESS and turn_on else MOVE_KEYS[kind][0]
        if self._publish_cmd(topic, {key: rate}, dev,
                             f"start {MOVE_WORDS[kind]} at {rate} a second"):
            with self.maps_lock:
                self._move_safety[(dev.id, kind)] = {
                    "due": time.monotonic() + safety, "topic": topic,
                    "name": dev.name, "seconds": safety}

    def _stop_move(self, action, dev, kind, where):
        dev = self._action_device(action, dev, where)
        if dev is None:
            return
        topic = self._set_topic(dev)
        if topic is None or dev.deviceTypeId not in ("z2mLight", "z2mGroupLight"):
            log(f"{dev.name}: {where} not sent: it is not a light zigbee2mqtt "
                f"can move.", level="WARNING")
            return
        self._publish_cmd(topic, {MOVE_KEYS[kind][0]: "stop"}, dev,
                          f"stop {MOVE_WORDS[kind]}")

    def action_start_brightness_move(self, action, dev=None, callerWaitingForResult=None):
        self._start_move(action, dev, MOVE_BRIGHTNESS, "Start Brightening or Dimming")

    def action_stop_brightness_move(self, action, dev=None, callerWaitingForResult=None):
        self._stop_move(action, dev, MOVE_BRIGHTNESS, "Stop Brightening or Dimming")

    def action_start_color_temp_move(self, action, dev=None, callerWaitingForResult=None):
        self._start_move(action, dev, MOVE_COLOR_TEMP, "Start Warmer or Cooler")

    def action_stop_color_temp_move(self, action, dev=None, callerWaitingForResult=None):
        self._stop_move(action, dev, MOVE_COLOR_TEMP, "Stop Warmer or Cooler")

    def _note_command_sent(self, topic, payload, dev=None):
        """Any command from the plugin to a light cancels the safety stop of
        a move on it. A payload of one move's own keys (its start or its stop)
        touches only that move, so starting warmer does not cancel the safety
        stop of a dim still running. Called for every device command that
        went, which is also remembered for a while in case zigbee2mqtt says
        the device did not take it (v2.23.0, z2m_command_problems)."""
        self._remember_command(topic, payload, dev)
        safety = getattr(self, "_move_safety", None)
        if not safety:
            return
        keys = set(payload) if isinstance(payload, dict) else set()
        kinds = [kind for kind, own in MOVE_KEYS.items() if keys and keys <= set(own)]
        with self.maps_lock:
            for dev_kind in list(self._move_safety):
                entry = self._move_safety[dev_kind]
                if entry["topic"] != topic:
                    continue
                if kinds and dev_kind[1] not in kinds:
                    continue
                self._move_safety.pop(dev_kind, None)

    def _check_move_safety(self, now=None):
        """Stop each move whose safety time has passed without a stop."""
        if not getattr(self, "_move_safety", None):
            return
        now = time.monotonic() if now is None else now
        with self.maps_lock:
            due = [(dev_kind, entry) for dev_kind, entry in self._move_safety.items()
                   if now >= entry["due"]]
            for dev_kind, _entry in due:
                self._move_safety.pop(dev_kind, None)
        for (dev_id, kind), entry in due:
            try:
                dev = indigo.devices[dev_id]
            except KeyError:
                continue
            log_activity(self, f"No stop came for {dev.name} within "
                               f"{entry['seconds']} seconds, so the plugin is "
                               f"stopping its {MOVE_WORDS[kind]}")
            self._publish_cmd(entry["topic"], {MOVE_KEYS[kind][0]: "stop"}, dev,
                              f"safety stop of {MOVE_WORDS[kind]}")

    # ── Cover tilt ───────────────────────────────────────────────────────────

    def action_set_cover_tilt(self, action, dev=None, callerWaitingForResult=None):
        dev = self._action_device(action, dev, "Set Cover Tilt")
        if dev is None:
            return
        feature = self._feature_for(dev, "tilt") if dev.deviceTypeId == "z2mCover" else None
        topic = self._set_topic(dev)
        if feature is None or topic is None:
            log(f"{dev.name}: Set Cover Tilt not sent: zigbee2mqtt does not "
                f"say this cover can tilt.", level="WARNING")
            return
        raw = action.props.get("tilt")
        tilt = _whole(raw, 0, 100)
        if tilt is None:
            log(f"{dev.name}: Set Cover Tilt needs a whole number from 0 to "
                f"100, not {raw!r}, so nothing was sent.", level="ERROR")
            return
        self._publish_cmd(topic, {_key(feature, "tilt"): tilt}, dev,
                          f"set tilt to {tilt}%")

    # ── Saving the actions ───────────────────────────────────────────────────

    def _validate_device_command_action(self, values, typeId, deviceId, errors):
        try:
            dev = indigo.devices[int(deviceId)]
        except (KeyError, TypeError, ValueError):
            dev = None
        if typeId == "identifyDevice":
            if self._feature_for(dev, "identify") is None:
                # A label cannot show an error, so say it in the dialog's
                # own alert sheet.
                errors["showAlertText"] = ("zigbee2mqtt lists no way for this "
                                           "device to identify itself, so this "
                                           "action cannot be saved for it.")
        elif typeId == "startLightEffect":
            effects = self._effect_values(dev)
            if not effects:
                errors["effect"] = "zigbee2mqtt lists no effects for this light."
            elif str(values.get("effect") or "") not in effects:
                errors["effect"] = "Choose one of this light's effects."
        elif typeId in ("startBrightnessMove", "startColorTempMove"):
            kind = MOVE_BRIGHTNESS if typeId == "startBrightnessMove" else MOVE_COLOR_TEMP
            if dev is None or not self._can_move(dev, kind):
                errors["direction"] = "zigbee2mqtt does not say this light can do this."
            if _whole(values.get("rate"), 1, MOVE_RATE_MAX[kind], MOVE_RATE_DEFAULT) is None:
                errors["rate"] = f"A whole number from 1 to {MOVE_RATE_MAX[kind]}."
            if _whole(values.get("safetySeconds"), 1, SAFETY_STOP_MAX,
                      SAFETY_STOP_DEFAULT) is None:
                errors["safetySeconds"] = f"A whole number of seconds from 1 to {SAFETY_STOP_MAX}."
            if self._move_props(values, kind) is None and "direction" not in errors \
                    and "rate" not in errors and "safetySeconds" not in errors:
                errors["direction"] = "Choose a direction."
        elif typeId == "setCoverTilt":
            if dev is None or dev.deviceTypeId != "z2mCover" \
                    or self._feature_for(dev, "tilt") is None:
                errors["tilt"] = "zigbee2mqtt does not say this cover can tilt."
            elif _whole(values.get("tilt"), 0, 100) is None:
                errors["tilt"] = "A whole number from 0 to 100."
