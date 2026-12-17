#! /usr/bin/env python
# -*- coding: utf-8 -*-
# Filename:    z2m_battery_summary.py
# Description: The low battery summary on each Z2M Coordinator (v2.21.0):
#              lowBatteryCount and lowBatteryNames count that bridge's own
#              devices whose battery is below the plugin's Low Battery setting
#              (20 percent unless changed) or that zigbee2mqtt flags
#              battery_low, and "Low Battery Count Changed" fires when the
#              number changes. One place and one trigger for low Zigbee
#              batteries, instead of a trigger per device.
#
#              Silent by design: no log line and no alert of any kind. In the
#              first user's house another script owns battery messages, and a
#              plugin that also spoke would say everything twice. The states
#              and the event are offered; what to do with them is the user's.
#
#              The readings are the devices' own states, read every minute,
#              so there is one owner of each battery figure. A device that has
#              not sent a battery reading yet is neither low nor fine, so it is
#              left out, and so is a mains device's stand-in.
# Author:      CliveS & Claude Opus 5.5
# Date:        07-12-2026
# Version:     1.0

import time

from z2m_groups import is_group
from z2m_helpers import _payload_bool
from z2m_secondary import is_secondary

try:
    import indigo  # noqa: F401  — injected by the plugin host at runtime
except ImportError:
    indigo = None

LOW_BATTERY_PERCENT_DEFAULT = 20
LOW_BATTERY_PREF            = "lowBatteryPercent"
# How often the devices' battery states are read again. A battery falls over
# weeks, so a minute is plenty.
LOW_BATTERY_EVERY           = 60
# lowBatteryNames is shown on control pages and read by scripts: past this
# many characters the rest are counted rather than named.
NAMES_LIMIT                 = 200
LOW_BATTERY_EVENT           = "lowBatteryCountChanged"


def _join(names):
    names = list(names)
    if len(names) <= 1:
        return "".join(names)
    return f"{', '.join(names[:-1])} and {names[-1]}"


def join_names_capped(names, limit=NAMES_LIMIT):
    """Names as a person writes a list, cut to `limit` characters with
    'and N more' for the rest."""
    names = list(names)
    text = _join(names)
    if len(text) <= limit:
        return text
    for shown in range(len(names) - 1, 0, -1):
        text = f"{', '.join(names[:shown])} and {len(names) - shown} more"
        if len(text) <= limit:
            return text
    return f"{len(names)} devices"


def read_low_battery_percent(prefs):
    """The Low Battery setting as a whole percentage from 0 to 100. A blank,
    unreadable or out-of-range value gives the default, never an exception."""
    raw = prefs.get(LOW_BATTERY_PREF, LOW_BATTERY_PERCENT_DEFAULT) if prefs else None
    if raw is None or isinstance(raw, bool) or str(raw).strip() == "":
        return LOW_BATTERY_PERCENT_DEFAULT
    try:
        value = int(float(str(raw).strip()))
    except (TypeError, ValueError):
        return LOW_BATTERY_PERCENT_DEFAULT
    if not 0 <= value <= 100:
        return LOW_BATTERY_PERCENT_DEFAULT
    return value


class LowBatteryMixin:
    """See the file header above."""

    def _init_low_battery(self):
        # prefix -> (count, names) last written to that bridge's coordinator,
        # so it is written only when the summary changes.
        self._low_battery_shown = {}   # type: dict[str, tuple]
        # prefix -> the set of device ids low at the last pass. Absent until
        # the first pass after a start, which is a baseline and fires nothing.
        self._low_battery_ids = {}     # type: dict[str, set]
        # The first pass waits a minute, by when the broker's retained device
        # messages have arrived.
        self._low_battery_next = time.time() + LOW_BATTERY_EVERY

    def _low_battery_percent(self):
        return read_low_battery_percent(self.pluginPrefs)

    def _battery_is_low(self, dev, threshold):
        """True when the device says its battery is low, False when it gave a
        reading that is fine, None when it has given none yet."""
        props = dev.pluginProps
        flag_key = self._sanitise_state_key("battery_low")
        if flag_key in dev.states and _payload_bool(dev.states.get(flag_key)) is True:
            return True
        if self._is_mains_powered(props) or "battery" not in dev.states:
            return None
        if not self._reading_reported(dev, "battery"):
            return None
        percent = self._coerce_battery_percent(dev.states.get("battery"))
        if percent is None:
            return None
        return percent < threshold

    def _low_battery_devices(self):
        """{prefix: {device id: name}} of every device whose battery is low."""
        threshold = self._low_battery_percent()
        low = {}
        for dev in indigo.devices.iter(self.pluginId):
            # `not dev.enabled` also leaves out a copy Replace a Device
            # retired, which is switched off and holds a live radio's battery.
            if (dev.deviceTypeId == "z2mCoordinator" or is_group(dev)
                    or is_secondary(dev) or not dev.enabled):
                continue
            try:
                if self._battery_is_low(dev, threshold) is not True:
                    continue
            except Exception as e:
                self.exception_handler(e, log_failing_statement=True,
                                       context=f"low battery check of '{dev.name}'")
                continue
            low.setdefault(self._device_prefix(dev), {})[dev.id] = dev.name
        return low

    def _check_low_batteries(self, now=None):
        """Run the pass when it is due. Called from the message loop."""
        now = time.time() if now is None else now
        if now < self._low_battery_next:
            return
        self._low_battery_next = now + LOW_BATTERY_EVERY
        self._low_battery_pass()

    def _low_battery_pass(self):
        """Count, name and publish each bridge's low batteries, and raise the
        event where the number changed since the last pass."""
        low = self._low_battery_devices()
        with self.maps_lock:
            prefixes = set(self._bridge_prefixes()) | set(self.coordinator_map) | set(low)
        for prefix in sorted(prefixes):
            devices = low.get(prefix, {})
            names = sorted(devices.values(), key=str.lower)
            shown = (len(names), join_names_capped(names))
            if self._low_battery_shown.get(prefix) != shown:
                self._low_battery_shown[prefix] = shown
                self._update_coordinator(prefix, lowBatteryCount=shown[0],
                                         lowBatteryNames=shown[1])
            before = self._low_battery_ids.get(prefix)
            now_ids = set(devices)
            self._low_battery_ids[prefix] = now_ids
            if before is None or len(before) == len(now_ids):
                continue
            changed = now_ids - before or before - now_ids
            name_of = dict(devices)
            for dev_id in changed - set(name_of):
                try:
                    name_of[dev_id] = indigo.devices[dev_id].name
                except KeyError:
                    continue
            changed_names = sorted((name_of[i] for i in changed if i in name_of),
                                   key=str.lower)
            self._fire_event(LOW_BATTERY_EVENT, prefix,
                             join_names_capped(changed_names))
