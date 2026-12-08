#! /usr/bin/env python
# -*- coding: utf-8 -*-
# Filename:    z2m_settings.py
# Description: Managed device settings — the firmware settings that live on the
#              Zigbee device itself (sensitivity, delays, reporting intervals),
#              held as intent in pluginProps, offered in the device's own config
#              dialog, and re-asserted when the device drifts away from them.
#
#              This exists because those settings live on the SENSOR, not in
#              Indigo, so nothing owned them and nothing noticed when they
#              changed. Two FP300s were deliberately set to AI-adaptive OFF on
#              24-Jun-2026 and were back ON by 06-Jul — inside a burst of
#              power_outage_count increments, i.e. a battery change restoring
#              the firmware defaults. They stayed wrong for FOUR WEEKS while
#              bedroom presence fragmented every night, with nothing logged.
# Author:      CliveS & Claude Opus 5
# Date:        14-08-2026
# Version:     1.0

import json
import math
import re
import time
from decimal import Decimal, InvalidOperation

import z2m_helpers

try:
    import indigo  # noqa: F401  — injected by the plugin host at runtime
except ImportError:
    indigo = None


from z2m_bridge_tools import _join
from z2m_groups import GROUP_TYPE_IDS
from z2m_replace_marks import SETTINGS_WAIT_PROP, waits_for_user
from z2m_secondary import SECONDARY_TYPE_IDS


def log(*args, **kwargs):
    return z2m_helpers.log(*args, **kwargs)


def log_activity(*args, **kwargs):
    return z2m_helpers.log_activity(*args, **kwargs)


# Access is a bitmask on every expose: 1 = published in state, 2 = settable via
# /set, 4 = gettable via /get.
ACCESS_PUBLISHED = 1
ACCESS_SET       = 2
ACCESS_GET       = 4

# Prefix for the stored intent. Namespaced so it can never collide with the
# plugin's own props or with a device's own captured fields.
SETTING_PREFIX = "z2mset_"

# Joins a composite child's path into its stored name: color_options +
# execute_if_off -> color_options__execute_if_off (2.11.0).
PATH_JOIN = "__"

# A setting the device will not hold is sent again at most once in
# DRIFT_RETRY_SECONDS, and after DRIFT_MAX_TRIES sends the plugin stops and
# says so once (deep review 07-12-2026, findings 28 and 44). After that it
# tries once in DRIFT_DAILY_SECONDS, on a live drifted report, so a sensor
# that reset and missed all three writes is not left drifted for good (P5
# audit B3). That daily try is one per device, with one warning, and covers
# every setting the plugin has given up on there, however the device reports
# them (P6 audit N3). It counts only once the broker has taken it (N5). An
# agreement starts the count
# afresh only once it has lasted DRIFT_HELD_SECONDS between two reports:
# zigbee2mqtt echoes a value it was sent before the device reports what it
# really holds, and that one echo is not the device keeping the value (B1).
DRIFT_RETRY_SECONDS = 30 * 60
DRIFT_MAX_TRIES     = 3
DRIFT_HELD_SECONDS  = 30 * 60
DRIFT_DAILY_SECONDS = 24 * 3600

# A device's own controls, which zigbee2mqtt lists as settable and readable
# like a setting but which the house and the user change all the time: on/off,
# level, colour temperature, a blind's position and tilt, a valve's setpoints
# and modes (finding 29). Pinning one would turn the drift check against every
# switch-off, dim or unlock. Settings that only look alike, such as
# color_temp_startup and power_on_behavior, stay. Colour (`color`) stays as
# well: design point 28 names it as a setting.
CONTROL_PROPERTIES = frozenset({
    "state", "brightness", "color_temp", "position", "tilt",
    "system_mode", "fan_mode",
})
CONTROL_PATTERN = re.compile(
    r"^(state_.+|.+_setpoint|(brightness|color_temp|position|tilt)_l\d+)$")


class SettingsMixin:
    """Managed device settings — see the file header above."""

    # ── Discovery ────────────────────────────────────────────────────────────

    @staticmethod
    def _iter_settable_exposes(exposes, path=(), parent_label=""):
        """Yield every expose that is a genuine, manageable SETTING.

        The rule is access & SET *and* access & PUBLISHED. Both halves matter:

        * Without SET we could not write it.
        * Without PUBLISHED we could never read back what the device actually
          has, so we could not tell drift from agreement — and a setting we
          cannot verify is one we would re-assert blindly for ever.

        That second half is also what keeps us away from the write-only
        entries, which are COMMANDS wearing a setting's clothes:
        `restart_device`, `spatial_learning`, `identify`, and the FP300's
        twenty-four `detection_range_N` flags all carry access=2 alone.
        Re-asserting `restart_device` whenever a device reconnected would
        reboot it in a loop, so this distinction is load-bearing, not tidiness.
        """
        if not isinstance(exposes, list):
            return                # an odd definition offers no settings
        for feature in exposes:
            if not isinstance(feature, dict):
                continue
            if isinstance(feature.get("features"), list) and feature["features"]:
                # A light / switch / climate WRAPPER only groups its features:
                # they are top-level properties and are sent as they are. A
                # COMPOSITE with a property of its own is a parent: its
                # features travel inside it ({"color_options":
                # {"execute_if_off": true}}). Flattening both the same way sent
                # a composite's children bare, which the device ignores, and
                # missed their drift (2.11.0).
                inner_path, inner_label = path, parent_label
                if feature.get("type") == "composite" and isinstance(feature.get("property"), str) \
                        and feature["property"]:
                    inner_path = path + (feature["property"],)
                    inner_label = (feature.get("label")
                                   or feature["property"].replace("_", " ").title())
                yield from SettingsMixin._iter_settable_exposes(
                    feature["features"], inner_path, inner_label)
                continue
            access = feature.get("access", 0) or 0
            if isinstance(access, bool) or not isinstance(access, int):
                continue
            if not (access & ACCESS_SET and access & ACCESS_PUBLISHED):
                continue
            if not isinstance(feature.get("property"), str) or not feature["property"]:
                continue
            if feature.get("type") not in ("binary", "numeric", "enum", "text"):
                continue
            if not path and SettingsMixin._is_control(feature["property"]):
                continue          # a control, not a setting (finding 29)
            if path:
                feature = dict(feature, _path=path + (feature["property"],),
                               _parent_label=parent_label)
            yield feature

    @staticmethod
    def _is_control(prop):
        """True for a property that is one of the device's controls."""
        prop = str(prop or "")
        return prop in CONTROL_PROPERTIES or bool(CONTROL_PATTERN.match(prop))

    def _managed_settings_for(self, dev):
        """The settable exposes for this device, from the live bridge cache."""
        props = dev.ownerProps
        ieee = (props.get("ieee_address") or "").strip()
        entry = self.bridge_devices.get(ieee) if ieee else None
        if not entry:
            return []
        definition = entry.get("definition")
        if not isinstance(definition, dict):
            return []
        return list(self._iter_settable_exposes(definition.get("exposes") or []))

    # ── Stored intent ────────────────────────────────────────────────────────

    @staticmethod
    def _setting_key(prop):
        return SETTING_PREFIX + prop

    @staticmethod
    def _spec_path(spec):
        """Where the setting lives in a payload: its parents, then itself."""
        return tuple(spec.get("_path") or (spec["property"],))

    @staticmethod
    def _spec_label(spec):
        """The setting's name as the dialog shows it."""
        label = spec.get("label") or spec["property"].replace("_", " ").title()
        if spec.get("_parent_label"):
            label = f"{spec['_parent_label']}: {label}"
        return label

    @staticmethod
    def _spec_name(spec):
        """The name the intent is stored under. A top-level setting keeps
        its own property, as before 2.11.0, so nothing already stored moves; a
        composite's child joins its path with a double underscore."""
        return PATH_JOIN.join(SettingsMixin._spec_path(spec))

    @staticmethod
    def _value_at(container, path):
        """(found, value) for a path through nested dicts."""
        value = container
        for step in path:
            if not isinstance(value, dict) or step not in value:
                return False, None
            value = value[step]
        return True, value

    @staticmethod
    def _nest(specs, values):
        """Build the /set payload from {spec name: value}."""
        out = {}
        for name, value in values.items():
            path = SettingsMixin._spec_path(specs[name])
            node = out
            for step in path[:-1]:
                node = node.setdefault(step, {})
            node[path[-1]] = value
        return out

    def _reported_setting(self, dev, spec):
        """What the device last reported for this setting, or None.

        A composite arrives as one state holding the whole object, which the
        raw-field capture stores as JSON text, so it is read back from that.
        """
        path = self._spec_path(spec)
        top = dev.states.get(self._sanitise_state_key(path[0]))
        if len(path) == 1:
            return top
        if isinstance(top, str):
            try:
                top = json.loads(top)
            except ValueError:
                return None
        found, value = self._value_at(top, path[1:])
        return value if found else None

    @staticmethod
    def _intended_settings(props):
        """Every setting the user has pinned, as {z2m property: raw string}.

        An empty value means 'not managed' — the user cleared the field, so we
        stop having an opinion about it rather than pinning it to blank.
        """
        out = {}
        for key, value in (props or {}).items():
            if not key.startswith(SETTING_PREFIX):
                continue
            if value is None or str(value).strip() == "":
                continue
            out[key[len(SETTING_PREFIX):]] = str(value).strip()
        return out

    @staticmethod
    def _coerce_setting(spec, raw):
        """Turn a stored string back into the type zigbee2mqtt expects.

        Everything comes out of a ConfigUI as a string — including a checkbox,
        which arrives as "true"/"false" — so this is the boundary where the
        payload gets its real type back. Returns None when the value cannot be
        made sense of, and the caller then leaves the setting alone rather than
        publishing a guess.
        """
        if raw is None:
            return None
        text = str(raw).strip()
        if text == "":
            return None
        kind = spec.get("type")
        if kind == "binary":
            low = text.lower()
            if low in ("true", "1", "yes", "on"):
                return spec.get("value_on", True)
            if low in ("false", "0", "no", "off"):
                return spec.get("value_off", False)
            return None
        if kind == "numeric":
            # A numeric expose may declare named PRESETS, and a preset's value
            # can sit outside the ordinary range on purpose: a Hue bulb's
            # color_temp_startup runs 153-500 but `previous` is 65535, meaning
            # "come back at the colour it had". Accept the name or the value
            # and let a preset past the range check (2.12.0).
            presets = SettingsMixin._presets(spec)
            if text.lower() in presets:
                return presets[text.lower()]
            try:
                number = float(text)
            except (TypeError, ValueError):
                return None
            if not math.isfinite(number):
                # nan passes every range check and inf passes a missing
                # bound, and int() of either raised out of the drift check
                # (finding 94).
                return None
            if number in presets.values():
                return int(number) if number == int(number) else number
            lo, hi = spec.get("value_min"), spec.get("value_max")
            if lo is not None and number < lo:
                return None
            if hi is not None and number > hi:
                return None
            if not SettingsMixin._on_step(number, spec.get("value_step"), lo):
                # The device would round or refuse it and report something
                # else, and the drift check would never see it agree
                # (finding 44).
                return None
            return int(number) if number == int(number) else number
        if kind == "enum":
            values = spec.get("values") or []
            # Match case-insensitively but publish the EXACT token z2m declared —
            # these are matched literally at the far end.
            for value in values:
                if str(value).lower() == text.lower():
                    return value
            return None
        return text   # text

    @staticmethod
    def _usable_number(value):
        """A real, finite int or float, or None."""
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            return None
        return value if math.isfinite(value) else None

    @staticmethod
    def _on_step(number, step, lo):
        """True when the number sits on the expose's value_step, counted from
        its value_min or from nought (either will do, so a value is never
        refused for the way the grid is counted), or when the expose gives no
        usable step. Worked in decimals, so 0.3 is on a step of 0.1."""
        step = SettingsMixin._usable_number(step)
        if step is None or step <= 0:
            return True
        try:
            value, size = Decimal(repr(float(number))), Decimal(repr(float(step)))
            bases = [Decimal(0)]
            lo = SettingsMixin._usable_number(lo)
            if lo is not None:
                bases.append(Decimal(repr(float(lo))))
            return any((value - base) % size == 0 for base in bases)
        except (InvalidOperation, ValueError, OverflowError):
            return True

    @staticmethod
    def _setting_rule(spec):
        """What a numeric setting takes, in words: 'from 10 to 300 in steps
        of 5', or "" when the expose gives neither."""
        lo, hi = spec.get("value_min"), spec.get("value_max")
        words = f"from {lo} to {hi}" if lo is not None or hi is not None else ""
        step = SettingsMixin._usable_number(spec.get("value_step"))
        if step is not None and step > 0:
            words = f"{words} in steps of {step}".strip()
        return words

    @staticmethod
    def _presets(spec):
        """{lower-case preset name: value} for a numeric expose."""
        out = {}
        for preset in spec.get("presets") or []:
            if not isinstance(preset, dict):
                continue
            name, value = preset.get("name"), preset.get("value")
            if name and isinstance(value, (int, float)) and not isinstance(value, bool):
                out[str(name).lower()] = value
        return out

    @staticmethod
    def _binary_as_bool(spec, value):
        """Reduce a binary value to a real bool, or None if it makes no sense.

        A binary expose declares its OWN on/off tokens, and devices genuinely
        disagree about what they are — the FP300 publishes
        `ai_sensitivity_adaptive` as the strings "ON"/"OFF" while publishing
        `led_disabled_night` as real booleans, on the same device.

        So NEVER use Python truthiness here. `bool("OFF")` is True, because a
        non-empty string is truthy — which made the intended value "OFF" and a
        reported False disagree for ever, publishing the setting again on every
        payload that mentioned it. On a battery sensor that is a write storm.
        Live-hit 15-08-2026 minutes after the feature shipped; the tests missed
        it because the fixture omitted value_on/value_off, so it exercised the
        one shape that happens to work.
        """
        if isinstance(value, bool):
            return value
        if value is None:
            return None
        text = str(value).strip().lower()
        if text == str(spec.get("value_on", "\0")).strip().lower():
            return True
        if text == str(spec.get("value_off", "\0")).strip().lower():
            return False
        if text in ("true", "1", "yes", "on"):
            return True
        if text in ("false", "0", "no", "off"):
            return False
        return None

    @staticmethod
    def _compare_values(spec, intended, reported):
        """True (agrees), False (genuinely differs), or None (cannot tell).

        Three answers rather than two, because the two callers want opposite
        things from "cannot tell": a drift check must stay its hand, while a
        dialog save should go ahead — the user has just asked for that value.
        Collapsing unknown into either one gets the other caller wrong, and the
        wrong one is a write storm at a battery device.
        """
        if reported is None or intended is None:
            return None
        kind = spec.get("type")
        if kind == "numeric":
            try:
                return abs(float(intended) - float(reported)) < 1e-9
            except (TypeError, ValueError):
                return None
        if kind == "binary":
            want = SettingsMixin._binary_as_bool(spec, intended)
            have = SettingsMixin._binary_as_bool(spec, reported)
            if want is None or have is None:
                return None
            return want == have
        return str(intended).lower() == str(reported).lower()

    @staticmethod
    def _values_agree(spec, intended, reported):
        """True only when the device DEFINITELY holds the intended value.

        Both sides are reduced to a common form first, because they arrive in
        different ones: the intended value has been coerced into whatever token
        the device wants to be SENT, while the reported value is whatever the
        device chose to PUBLISH, and for binaries those are often not the same
        type at all.

        Unknown is not agreement, so this is safe for "should I send it?" —
        but do NOT invert it to mean drift. Use _compare_values for that.
        """
        return SettingsMixin._compare_values(spec, intended, reported) is True

    # ── Drift detection and re-assertion ─────────────────────────────────────

    def _check_setting_drift(self, dev, payload):
        """Compare a fresh payload against the pinned settings and re-assert.

        Called on the back of an INBOUND message, which is the whole trick: a
        battery device only accepts a write while it is awake, and zigbee2mqtt
        does not reliably queue one for a sleeping sensor. A device that has
        just published is provably awake, so this is the one moment a write is
        certain to land — no polling, no guessing, no queue.

        A retained replay is the broker speaking, not the device, so it is
        never acted on (finding 130). A setting the device will not hold is
        sent again at most once in DRIFT_RETRY_SECONDS and given up after
        DRIFT_MAX_TRIES sends, with one warning (findings 28 and 44), then
        tried once a day (P5 audit B3): one send and one warning a day for
        the device, covering every setting given up on there (P6 audit N3).
        A stored value the device will not take is never sent, and is named
        once (B4).
        """
        if not isinstance(payload, dict):
            return
        if self._current_retained:
            return
        # Replace a Device (v2.25.0): the stored values were written for the
        # radio this device had before. Nothing is put back on the new one
        # until the user has saved the device's settings.
        if waits_for_user(dev, SETTINGS_WAIT_PROP):
            return
        intended = self._intended_settings(dev.ownerProps)
        if not intended:
            return

        specs = {self._spec_name(s): s for s in self._managed_settings_for(dev)}
        if not specs:
            return

        now = time.monotonic()
        to_send, tries_used = {}, 1
        # Settings given up on before this report that it shows still drifted
        # (they make the daily try due), and any given up on at this report,
        # which wait for the device's next daily try.
        given_up, gave_up_now = {}, set()
        for prop, raw_intent in sorted(intended.items()):
            spec = specs.get(prop)
            if spec is None:
                # No longer offered by this device's definition. Said once
                # when it is a pin that can never work (finding 154) or a
                # control that is no longer held (finding 29).
                self._note_dead_pin(dev, prop, specs)
                continue
            found, reported = self._value_at(payload, self._spec_path(spec))
            if not found:
                continue          # this payload says nothing about it
            if reported is None:
                # Present in the payload but null — zigbee2mqtt publishes these
                # after a restart. That is "the device has not told us", NOT
                # "the device disagrees", and treating it as drift would fire a
                # write off the back of no information. Inaction is cheap here:
                # the real value arrives with the next payload.
                continue
            want = self._coerce_setting(spec, raw_intent)
            if want is None:
                # An unusable stored value: never publish a guess, but say
                # once that it is not acted on (P5 audit B4).
                self._note_unusable_pin(dev, prop, spec, raw_intent)
                continue
            verdict = self._compare_values(spec, want, reported)
            if verdict is True:
                self._drift_agrees(dev, prop, now)
                continue
            if verdict is None:
                # Cannot be compared. Only a definite difference is drift —
                # anything else and we stay our hand rather than write to a
                # device off the back of a value we did not understand.
                continue
            step, tries = self._drift_step(dev, prop, want, now)
            if step == "first":
                log(f"{dev.name}: '{prop}' is {reported!r} but was set to "
                    f"{want!r}, so the plugin is sending it again", level="WARNING")
            elif step == "give up":
                log(f"{dev.name}: '{prop}' still reads {reported!r} after {tries} "
                    f"tries to set it to {want!r}, so the plugin has stopped "
                    f"sending it on every report and will try once a day "
                    f"instead. Check the device in zigbee2mqtt, then change or "
                    f"clear the setting in the device's dialog, which lets the "
                    f"plugin try again at once.", level="WARNING")
                gave_up_now.add(prop)
            elif step == "given up":
                given_up[prop] = (reported, want)
            if step in ("first", "again"):
                to_send[prop] = want
                tries_used = max(tries_used, tries)

        daily = {}
        if given_up:
            daily = self._drift_daily(dev, now, specs, intended, gave_up_now)
        retries = dict(to_send)
        to_send.update(daily)
        if not to_send:
            return
        if tries_used > 1:
            reason = f"drift, try {tries_used} of {DRIFT_MAX_TRIES}"
        elif daily:
            reason = "drift, the daily try"
        else:
            reason = "drift"
        if self._publish_settings(dev, self._nest(specs, to_send), reason=reason):
            # The daily try's warning only once the broker has taken it, so
            # reports queued while it was down do not repeat it (P7 audit N1).
            self._say_daily_try(dev, daily, given_up)
            self._drift_daily_sent(dev, daily, now)
        else:
            self._drift_unsent(dev, retries)
            self._drift_daily_refused(dev, daily, now)

    # ── how often a drifted setting is sent (findings 28 and 44) ─────────────
    # One record per (device id, setting) while it is drifted: the value
    # wanted, how many sends the broker took, when the last went, whether the
    # plugin has given up, and since when the device has agreed. Memory only:
    # a plugin restart starts every count afresh. Guarded by maps_lock, held
    # for the dictionary work only.

    def _drift_step(self, dev, prop, want, now):
        """What to do about one drifted setting now: ("first" | "again" |
        "wait" | "give up" | "given up", sends so far). Whether a setting
        given up on is sent today is the device's daily try, decided by
        _drift_daily."""
        key = (dev.id, prop)
        with self.maps_lock:
            rec = self._drift_tries.get(key)
            if rec is None or rec["want"] != want:
                rec = {"want": want, "tries": 0, "last": None, "gave_up": False}
                self._drift_tries[key] = rec
            # A drift ends any agreement. Only agreement that lasted between
            # two reports starts the count again, and _drift_agrees drops the
            # record for that; one agreeing report, such as zigbee2mqtt's echo
            # of the value it was sent, does not (P5 audit B1).
            rec["held_since"] = None
            if rec["gave_up"]:
                return "given up", rec["tries"]
            if rec["last"] is not None and now - rec["last"] < DRIFT_RETRY_SECONDS:
                return "wait", rec["tries"]
            if rec["tries"] >= DRIFT_MAX_TRIES:
                rec["gave_up"] = True
                return "give up", rec["tries"]
            rec["tries"] += 1
            rec["last"] = now
            return ("first" if rec["tries"] == 1 else "again"), rec["tries"]

    def _drift_daily(self, dev, now, specs, intended, skip=()):
        """The device's daily try after giving up (P5 audit B3): {setting:
        value} to send now, or {} when it is not due.

        One send a day for the device, however many settings it has been
        given up on for and however its reports carry them, so one warning
        a day too (P6 audit N3). The try is due once a setting given up on
        has waited DRIFT_DAILY_SECONDS since it was last sent and the device
        has had no daily try for as long. It then covers every setting given
        up on whose last report still disagreed, at the value its pin wants
        now, except those given up on at this very report (`skip`), which
        wait for the next one. Nothing is counted here: _drift_daily_sent
        counts the try once the broker has taken it (N5). A try the broker
        refused is not that day's, but the next waits DRIFT_RETRY_SECONDS,
        so reports queued while the broker is down send it once, not each
        (P7 audit N1).
        """
        wants = {prop: self._coerce_setting(spec, intended[prop])
                 for prop, spec in specs.items() if prop in intended}
        pending, due = {}, False
        with self.maps_lock:
            last_daily = self._drift_daily_at.get(dev.id)
            if last_daily is not None and now - last_daily < DRIFT_DAILY_SECONDS:
                return {}
            refused = self._drift_daily_refused_at.get(dev.id)
            if refused is not None and now - refused < DRIFT_RETRY_SECONDS:
                return {}         # the broker refused it lately (P7 audit N1)
            for (dev_id, prop), rec in self._drift_tries.items():
                if (dev_id != dev.id or not rec["gave_up"] or prop in skip
                        or rec.get("held_since") is not None):
                    continue
                if wants.get(prop) is None or wants[prop] != rec["want"]:
                    continue      # no longer pinned to this value
                pending[prop] = rec["want"]
                if rec["last"] is None or now - rec["last"] >= DRIFT_DAILY_SECONDS:
                    due = True
        return pending if due else {}

    @staticmethod
    def _say_daily_try(dev, daily, given_up):
        """The one warning of a device's daily try. `given_up` holds what
        this report showed for each setting it carried."""
        if not daily:
            return
        if len(daily) == 1:
            # Every setting in `given_up` is in the daily try (none was given
            # up on at this report and its pin is the record's), so a daily
            # try of one setting is always one this report carried.
            (prop, want), = daily.items()
            log(f"{dev.name}: '{prop}' still reads {given_up[prop][0]!r} instead "
                f"of {want!r}, so the plugin is sending it once more, as it does "
                f"once a day after giving up.", level="WARNING")
            return
        names = _join(f"'{p}'" for p in sorted(daily))
        log(f"{dev.name}: {names} still do not read what they were set to, so "
            f"the plugin is sending them once more, as it does once a day after "
            f"giving up.", level="WARNING")

    def _drift_daily_sent(self, dev, props, now):
        """The broker took the daily try: it is that day's, for the device
        and for each setting in it."""
        if not props:
            return
        with self.maps_lock:
            self._drift_daily_at[dev.id] = now
            self._drift_daily_refused_at.pop(dev.id, None)
            for prop in props:
                rec = self._drift_tries.get((dev.id, prop))
                if rec is not None:
                    rec["last"] = now

    def _drift_daily_refused(self, dev, props, now):
        """The broker refused the daily try: not that day's, but the next
        waits DRIFT_RETRY_SECONDS (P7 audit N1)."""
        if not props:
            return
        with self.maps_lock:
            self._drift_daily_refused_at[dev.id] = now

    def _drift_agrees(self, dev, prop, now):
        """The device reports the wanted value. Once it has done so for
        DRIFT_HELD_SECONDS the record goes, and a later drift is a new one."""
        key = (dev.id, prop)
        with self.maps_lock:
            rec = self._drift_tries.get(key)
            if rec is None:
                return
            held = rec.get("held_since")
            if held is None:
                rec["held_since"] = now
            elif now - held >= DRIFT_HELD_SECONDS:
                del self._drift_tries[key]

    def _drift_unsent(self, dev, props):
        """The broker refused the message: those sends do not count."""
        with self.maps_lock:
            for prop in props:
                rec = self._drift_tries.get((dev.id, prop))
                if rec is not None:
                    rec["tries"] = max(0, rec["tries"] - 1)

    def _forget_drift(self, dev_id):
        """A dialog save: every count for the device starts afresh, and a
        dead pin may be named again."""
        with self.maps_lock:
            for key in [k for k in self._drift_tries if k[0] == dev_id]:
                del self._drift_tries[key]
            self._drift_daily_at.pop(dev_id, None)
            self._drift_daily_refused_at.pop(dev_id, None)
            for key in [k for k in self._setting_notes if k[0] == dev_id]:
                self._setting_notes.discard(key)

    def _note_unusable_pin(self, dev, prop, spec, raw):
        """Say once per plugin run that a stored value the device will not
        take, such as a number off its step, is not sent (P5 audit B4). The
        same once-only rule as a dead pin; a dialog save lets it be said
        again."""
        key = (dev.id, prop)
        with self.maps_lock:
            if key in self._setting_notes:
                return
            self._setting_notes.add(key)
        rule = self._setting_rule(spec) if spec.get("type") == "numeric" else ""
        takes = f" It takes a number {rule}." if rule else ""
        log(f"{dev.name}: '{prop}' is pinned to {raw!r}, which is not valid for "
            f"this setting, so the plugin does not send it.{takes} Set it again "
            f"in the device's dialog.", level="WARNING")

    def _dead_pin_kind(self, prop, specs):
        """Why a stored pin with no setting of its name can never work:
        ("renamed", spec) for a composite's child stored under its bare name
        before 2.11.0 (finding 154), ("control", None) for one of the
        device's controls (finding 29), or (None, None)."""
        for spec in specs.values():
            path = self._spec_path(spec)
            if len(path) > 1 and path[-1] == prop:
                return "renamed", spec
        if self._is_control(prop):
            return "control", None
        return None, None

    def _note_dead_pin(self, dev, prop, specs):
        """Say once per plugin run that a stored pin is not acted on."""
        kind, spec = self._dead_pin_kind(prop, specs)
        if kind is None:
            return
        key = (dev.id, prop)
        with self.maps_lock:
            if key in self._setting_notes:
                return
            self._setting_notes.add(key)
        if kind == "renamed":
            log(f"{dev.name}: the setting stored as '{prop}' dates from before "
                f"version 2.11.0 and was never sent in a form the device "
                f"understood, so the plugin does not send it. Set it again in "
                f"the device's dialog, where it is now '{self._spec_label(spec)}'. "
                f"Saving the dialog removes the old one.", level="WARNING")
        else:
            log(f"{dev.name}: '{prop}' was pinned as a device setting, but it is "
                f"one of the device's controls, so the plugin no longer puts it "
                f"back. Saving the device's dialog removes it.", level="WARNING")

    def _publish_settings(self, dev, values, reason="", asked=False):
        """Publish a settings payload to the device's /set topic. `asked` is
        True when a person has just saved it in the device's dialog: only
        then is it remembered as a command, so that zigbee2mqtt saying the
        device did not take it is passed on (v2.23.0). A setting put back by
        the drift check is never remembered: a battery device that has gone
        back to sleep refuses those as a matter of course (design point 28)."""
        if not values:
            return False
        fname = (dev.ownerProps.get("friendly_name") or "").strip()
        if not fname:
            return False
        prefix = self._device_prefix(dev)
        topic = f"{prefix}/{fname}/set"
        if self._publish(topic, values):
            if asked:
                self._remember_command(topic, values, dev)
            detail = f" ({reason})" if reason else ""
            log(f"{dev.name}: applied {json.dumps(values, sort_keys=True)}{detail}")
            return True
        log(f"{dev.name}: could not apply {sorted(values)}: the broker did not "
            f"accept the message", level="WARNING")
        return False

    # ── Device config dialog ─────────────────────────────────────────────────

    def getDeviceConfigUiXml(self, typeId, devId):
        """Append a Device Settings section to the type's static ConfigUI.

        Overrides an UNDOCUMENTED PluginBase hook (plugin_base.py:1240, whose
        default returns the static ConfigUIRawXml). Any failure here falls
        straight back to that default — a device that cannot open its own
        config dialog would be far worse than one without this section.
        """
        base = super().getDeviceConfigUiXml(typeId, devId)
        try:
            dev = indigo.devices[devId]
        except Exception:
            return base
        try:
            specs = self._managed_settings_for(dev)
            if not specs:
                return base
            fields = self._build_settings_fields(dev, specs)
            if not fields:
                return base
            if "</ConfigUI>" not in (base or ""):
                return base
            return base.replace("</ConfigUI>", fields + "\n</ConfigUI>", 1)
        except Exception as e:
            self.exception_handler(e, log_failing_statement=True,
                                   context=f"settings ConfigUI for '{dev.name}'")
            return base

    def _build_settings_fields(self, dev, specs):
        """Generate the ConfigUI XML for this device's settable exposes."""
        from xml.sax.saxutils import escape, quoteattr

        parts = [
            '\n    <Field id="z2mSettingsSep" type="separator"/>',
            '    <Field id="z2mSettingsLabel" type="label" fontColor="darkgray">',
            '        <Label>Device Settings — stored here and re-applied if the '
            'device loses them (a battery change resets some sensors to their '
            'defaults). Leave a field blank to stop managing it.</Label>',
            '    </Field>',
        ]
        for spec in specs:
            field_id = self._setting_key(self._spec_name(spec))
            label = self._spec_label(spec)
            desc = (spec.get("description") or "").strip()
            # What the device currently reports, so the dialog opens showing
            # reality rather than an empty box the user must guess at.
            current = self._reported_setting(dev, spec)
            hint = f" Currently reporting: {current}." if current not in (None, "") else ""
            kind = spec.get("type")

            if kind == "enum":
                parts.append(f'    <Field id={quoteattr(field_id)} type="menu" defaultValue="">')
                parts.append(f'        <Label>{escape(label)}:</Label>')
                parts.append('        <List>')
                parts.append('            <Option value="">-- not managed --</Option>')
                for value in spec.get("values") or []:
                    parts.append(f'            <Option value={quoteattr(str(value))}>'
                                 f'{escape(str(value))}</Option>')
                parts.append('        </List>')
            elif kind == "binary":
                # A menu rather than a checkbox: a checkbox has no third state,
                # so it could not express "not managed" and would silently pin
                # every binary setting to False the moment the dialog was saved.
                parts.append(f'    <Field id={quoteattr(field_id)} type="menu" defaultValue="">')
                parts.append(f'        <Label>{escape(label)}:</Label>')
                parts.append('        <List>')
                parts.append('            <Option value="">-- not managed --</Option>')
                parts.append('            <Option value="true">On</Option>')
                parts.append('            <Option value="false">Off</Option>')
                parts.append('        </List>')
            else:
                parts.append(f'    <Field id={quoteattr(field_id)} type="textfield" defaultValue="">')
                parts.append(f'        <Label>{escape(label)}:</Label>')
                if kind == "numeric":
                    lo, hi = spec.get("value_min"), spec.get("value_max")
                    presets = self._presets(spec)
                    if presets:
                        desc = (f"Or type one of: {', '.join(presets)}. "
                                f"{desc}").strip()
                        named = [n for n, v in presets.items() if v == current]
                        if named:
                            hint = f" Currently reporting: {current} ({named[0]})."
                    step = self._usable_number(spec.get("value_step"))
                    steps = (f" in steps of {step}"
                             if step is not None and step > 0 else "")
                    if lo is not None or hi is not None:
                        desc = f"Range {lo} to {hi}{steps}. {desc}".strip()
                    elif steps:
                        desc = f"In steps of {step}. {desc}".strip()

            if desc or hint:
                parts.append(f'        <Description>{escape((desc + hint).strip())}</Description>')
            parts.append('    </Field>')
        return "\n".join(parts)

    def validateDeviceConfigUi(self, valuesDict, typeId, devId):
        """Check a retyped friendly name, and drop the settings the user left
        blank before Indigo stores them.

        A generated dialog offers a field per settable expose — two dozen on an
        FP300 — and Indigo stores every one, so leaving them alone buries the
        handful that mean something under a pile of empty props. Blank already
        means "no opinion", so removing them changes nothing except how
        readable the device's properties are.

        A blank the device has a pinned value for is kept as an explicit ""
        instead (deep review 07-12-2026, findings U6 and U9): whether a host
        replaces the stored props with the returned dict or merges it into
        them is not documented, and only an explicit blank clears the pin on
        both. A pin that can never work, a control or a composite child under
        its name from before 2.11.0, is cleared the same way (29, 154).
        """
        try:
            stored = indigo.devices[devId].pluginProps
        except Exception:
            stored = {}
        for key in [k for k in list(valuesDict.keys())
                    if k.startswith(SETTING_PREFIX)
                    and str(valuesDict.get(k) or "").strip() == ""]:
            if str(stored.get(key) or "").strip():
                valuesDict[key] = ""
            else:
                del valuesDict[key]
        self._clear_dead_pins(valuesDict, devId)
        problem = self._check_friendly_name(valuesDict, typeId, devId)
        if problem:
            errors = indigo.Dict()
            errors["friendly_name"] = problem
            return (False, valuesDict, errors)
        problem = self._check_coordinator_prefix(valuesDict, typeId)
        if problem:
            errors = indigo.Dict()
            errors["mqtt_prefix"] = problem
            return (False, valuesDict, errors)
        return (True, valuesDict)

    def _check_coordinator_prefix(self, valuesDict, typeId):
        """A bridge device's topic prefix must be one set in Configure, or it
        never hears anything (finding 165). Its dialog fills in "zigbee2mqtt",
        which is wrong for anyone whose zigbee2mqtt uses another."""
        if typeId != "z2mCoordinator" or "mqtt_prefix" not in valuesDict:
            return ""
        typed = str(valuesDict.get("mqtt_prefix") or "").strip()
        configured = self._bridge_prefixes()
        if typed in configured:
            valuesDict["mqtt_prefix"] = typed
            return ""
        return ("Use a topic prefix set in the plugin's Configure window: "
                + ", ".join(configured) + ".")

    def _clear_dead_pins(self, valuesDict, devId):
        """Blank every stored pin the plugin cannot act on (findings 29, 154).

        Judged only when the device's definition is known: without it there is
        no telling an old name from a setting this device simply lacks.
        """
        try:
            dev = indigo.devices[devId]
        except Exception:
            return
        try:
            specs = {self._spec_name(s): s for s in self._managed_settings_for(dev)}
            if not specs:
                return
            for key in list(valuesDict.keys()):
                if not key.startswith(SETTING_PREFIX):
                    continue
                prop = key[len(SETTING_PREFIX):]
                if prop in specs or not str(valuesDict.get(key) or "").strip():
                    continue
                if self._dead_pin_kind(prop, specs)[0] is not None:
                    valuesDict[key] = ""
        except Exception as e:
            self.exception_handler(e, log_failing_statement=True,
                                   context=f"checking the settings of '{dev.name}'")

    def _check_friendly_name(self, valuesDict, typeId, devId):
        """The error to show for the Friendly Name typed in a device dialog,
        or "" (deep review 07-12-2026, finding 145).

        A misspelt name, or one no bridge has, used to save without a word
        and give a device that never updated. Checked only when the name is
        NEW to the device (a new device, or a changed name): a device whose
        zigbee2mqtt entry has gone or is disabled there can still have its
        other settings saved. The name is looked for on the bridge this
        device uses only, and any name is taken while that bridge's device
        list has not arrived, because then nothing is known (P4 audit, N3).
        Bridges, split-out devices and groups are not named this way.

        A name that is found brings its address, make and model with it.
        """
        if (typeId == "z2mCoordinator" or typeId in SECONDARY_TYPE_IDS
                or typeId in GROUP_TYPE_IDS or "friendly_name" not in valuesDict):
            return ""
        typed = str(valuesDict.get("friendly_name") or "").strip()
        if not typed or not self.bridge_devices:
            return ""
        try:
            stored_props = indigo.devices[devId].pluginProps
        except Exception:
            stored_props = {}
        if typed == str(stored_props.get("friendly_name") or "").strip():
            return ""
        own_prefix = (str(valuesDict.get("mqtt_prefix") or "").strip()
                      or str(stored_props.get("mqtt_prefix") or "").strip()
                      or self._topic_prefix())
        # Judged against the device's own bridge only (P4 audit, N3): the
        # device listens there, so a name only the other bridge has gives a
        # device that never hears anything, and the other bridge's list says
        # nothing about whether this one's has arrived.
        default_prefix = self._topic_prefix()
        own = [d for d in self.bridge_devices.values()
               if d.get("_mqtt_prefix", default_prefix) == own_prefix]
        if not own:
            return ""
        matches = [d for d in own
                   if str(d.get("friendly_name") or "").strip() == typed]
        if not matches:
            elsewhere = sorted({d.get("_mqtt_prefix", default_prefix)
                                for d in self.bridge_devices.values()
                                if str(d.get("friendly_name") or "").strip() == typed})
            if elsewhere:
                return (f"'{typed}' is on the zigbee2mqtt at '{elsewhere[0]}', "
                        f"but this device listens to '{own_prefix}'. Use Discover "
                        f"& Create Devices to add it, so it gets the right bridge.")
            return (f"zigbee2mqtt has no device called '{typed}'. Check the "
                    f"spelling (capitals and spaces count), or run Refresh "
                    f"Device List from MQTT if it has only just been paired.")
        entry = matches[0]
        definition = entry.get("definition") or {}
        if entry.get("ieee_address"):
            valuesDict["ieee_address"] = entry["ieee_address"]
        if definition.get("vendor"):
            valuesDict["vendor"] = definition["vendor"]
        if definition.get("model"):
            valuesDict["model"] = definition["model"]
        return ""

    def closedDeviceConfigUi(self, valuesDict, userCancelled, typeId, devId):
        """Publish any setting the user changed, once the dialog is saved."""
        # Chain first: more than one mixin hooks this, and whichever appears
        # earlier in the MRO would otherwise silently swallow the others.
        try:
            super().closedDeviceConfigUi(valuesDict, userCancelled, typeId, devId)
        except AttributeError:
            pass
        if userCancelled:
            return
        try:
            dev = indigo.devices[devId]
        except Exception:
            return
        # Whatever was saved, every drift count for the device starts afresh.
        self._forget_drift(dev.id)
        # The user has saved the settings of a device whose radio was
        # replaced: they are this device's again, and are kept from now on
        # as any managed setting is (v2.25.0).
        if waits_for_user(dev, SETTINGS_WAIT_PROP):
            try:
                self._rewrite_props(
                    dev, lambda props: props.pop(SETTINGS_WAIT_PROP, None))
                dev = indigo.devices[devId]
                log_activity(self, f"{dev.name}: its managed settings, kept from "
                                   f"the device it replaced, are in use again")
            except Exception as e:
                self.exception_handler(e, log_failing_statement=True,
                                       context=f"{dev.name}: ending the wait on its settings")
        try:
            specs = {self._spec_name(s): s for s in self._managed_settings_for(dev)}
            if not specs:
                return
            to_send = {}
            for prop, spec in specs.items():
                raw = valuesDict.get(self._setting_key(prop))
                if raw is None or str(raw).strip() == "":
                    continue      # not managed — say nothing to the device
                want = self._coerce_setting(spec, raw)
                if want is None:
                    rule = (self._setting_rule(spec)
                            if spec.get("type") == "numeric" else "")
                    takes = f" It takes a number {rule}." if rule else ""
                    log(f"{dev.name}: '{prop}' value {raw!r} is not valid for this "
                        f"setting, so it was not sent.{takes}", level="WARNING")
                    continue
                reported = self._reported_setting(dev, spec)
                if self._values_agree(spec, want, reported):
                    continue      # already correct, no need to disturb the device
                to_send[prop] = want
            if to_send:
                self._publish_settings(dev, self._nest(specs, to_send),
                                       reason="saved from the device dialog",
                                       asked=True)
        except Exception as e:
            self.exception_handler(e, log_failing_statement=True,
                                   context=f"applying settings for '{dev.name}'")
