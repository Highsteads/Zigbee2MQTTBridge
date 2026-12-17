#! /usr/bin/env python
# -*- coding: utf-8 -*-
# Filename:    z2m_event_filters.py
# Description: Which device and which zigbee2mqtt a trigger watches (v2.22.0,
#              finding 143). The device events (joined, left, announced, the
#              interview, rejoin, address and firmware events) can watch one
#              zigbee2mqtt and one device; the bridge events can watch one
#              zigbee2mqtt. "All bridges" and "Any device" are the defaults,
#              and a trigger saved before 2.22.0, which holds no choice, fires
#              exactly as it did.
#
#              The device is stored by its IEEE address and its zigbee2mqtt
#              name, not by an Indigo device id, so a trigger can wait for a
#              device that is not in Indigo yet (one that has not finished its
#              interview, or is on the Never Create list), or for one typed by
#              name or address before it has ever joined. The address wins
#              where both sides know it, so a renamed device still matches.
# Author:      CliveS & Claude Opus 5.5
# Date:        08-12-2026
# Version:     1.0

import re

try:
    import indigo  # noqa: F401  — injected by the plugin host at runtime
except ImportError:
    indigo = None

from z2m_secondary import is_secondary

DEVICE_EVENTS = ("deviceJoined", "deviceLeft", "deviceAnnounced",
                 "deviceInterviewFailed", "deviceInterviewSuccessful",
                 "deviceRejoined", "deviceAddressChanged",
                 "otaUpdateAvailable", "otaUpdateFinished", "otaUpdateFailed",
                 "commandNotAnswered")
BRIDGE_EVENTS = ("bridgeOffline", "bridgeOnline", "bridgeRestartRequired",
                 "offlineCountChanged", "lowBatteryCountChanged")

ANY_DEVICE   = "any"
TYPED_DEVICE = "typed"
IEEE_HEAD    = "ieee:"
IEEE_PATTERN = re.compile(r"^0x[0-9a-fA-F]{16}$")


class EventFiltersMixin:
    """See the file header above."""

    def list_event_devices(self, filter="", valuesDict=None, typeId="", targetId=0):
        """'Any device', every device in zigbee2mqtt's lists for the chosen
        bridge (Indigo's devices of ours too, should a list not have come
        yet), then 'typed below'."""
        bridge = str((valuesDict or {}).get("bridge") or "all").strip()
        two = len(self._bridge_prefixes()) > 1
        found = {}
        for ieee, data in self.bridge_devices.items():
            if not isinstance(data, dict):
                continue
            prefix = data.get("_mqtt_prefix")
            if bridge != "all" and prefix != bridge:
                continue
            name = str(data.get("friendly_name") or ieee)
            found[ieee.lower()] = (f"{IEEE_HEAD}{ieee}",
                                   f"{name} ({self._bridge_label(prefix)})" if two else name)
        for dev in indigo.devices.iter(self.pluginId):
            # A copy Replace a Device retired is not skipped: it holds a radio
            # the kept device holds too, and `found` keeps one row a radio.
            if dev.deviceTypeId == "z2mCoordinator" or is_secondary(dev):
                continue
            ieee = str(dev.ownerProps.get("ieee_address") or "").strip()
            if not ieee or ieee.lower() in found:
                continue
            prefix = self._device_prefix(dev)
            if bridge != "all" and prefix != bridge:
                continue
            found[ieee.lower()] = (f"{IEEE_HEAD}{ieee}", dev.name)
        rows = sorted(found.values(), key=lambda r: r[1].lower())
        return ([(ANY_DEVICE, "Any device")] + rows
                + [(TYPED_DEVICE, "A name or address typed below")])

    def _cached_name(self, ieee):
        data = self.bridge_devices.get(ieee)
        if isinstance(data, dict):
            return str(data.get("friendly_name") or "").strip()
        with self.maps_lock:
            dev_id = self.ieee_map.get(ieee)
        try:
            return str(indigo.devices[dev_id].pluginProps.get("friendly_name") or "").strip()
        except (KeyError, TypeError):
            return ""

    def _validate_event_filters(self, values, typeId, errors):
        """Check the bridge, and store the chosen device's address and name."""
        if typeId not in DEVICE_EVENTS and typeId not in BRIDGE_EVENTS:
            return
        bridge = str(values.get("bridge") or "all").strip()
        if bridge != "all" and bridge not in self._bridge_prefixes():
            errors["bridge"] = ("Choose a zigbee2mqtt, or All bridges. Set its "
                                "topic prefix in the plugin's Configure window first.")
        if typeId not in DEVICE_EVENTS:
            return
        choice = str(values.get("device") or "").strip()
        if not choice:
            # A trigger made by a script, or saved with the menu never
            # touched: text typed for a device is meant, so it wins.
            choice = (TYPED_DEVICE if str(values.get("deviceText") or "").strip()
                      else ANY_DEVICE)
            values["device"] = choice
        ieee = name = ""
        if choice.startswith(IEEE_HEAD):
            ieee = choice[len(IEEE_HEAD):].strip()
            name = self._cached_name(ieee)
            data = self.bridge_devices.get(ieee)
            prefix = data.get("_mqtt_prefix") if isinstance(data, dict) else None
            if bridge != "all" and prefix not in (None, bridge):
                errors["device"] = "That device is on another zigbee2mqtt."
        elif choice == TYPED_DEVICE:
            typed = str(values.get("deviceText") or "").strip()
            if not typed:
                errors["deviceText"] = "Type the device's zigbee2mqtt name or its IEEE address."
            elif IEEE_PATTERN.match(typed):
                ieee = typed.lower()
            else:
                name = typed
        elif choice not in ("", ANY_DEVICE):
            errors["device"] = "Choose a device, or Any device."
        values["deviceIeee"] = ieee
        values["deviceName"] = name

    def _trigger_matches(self, trigger, event_id, prefix, ieee=None, fname=None):
        """True when a trigger's stored choices take this event. A trigger
        with none, saved before they existed, takes every one."""
        props = getattr(trigger, "pluginProps", None) or {}
        bridge = str(props.get("bridge") or "all").strip()
        if bridge not in ("all", prefix):
            return False
        if event_id not in DEVICE_EVENTS:
            return True
        want_ieee = str(props.get("deviceIeee") or "").strip().lower()
        want_name = str(props.get("deviceName") or "").strip()
        if not want_ieee and not want_name:
            return True
        ieee = str(ieee or "").strip().lower()
        fname = str(fname or "").strip()
        if not ieee and fname:
            ieee = self._ieee_for_name(prefix, fname)
        if want_ieee and ieee:
            return want_ieee == ieee
        if want_name and fname:
            return want_name == fname
        return False

    def _ieee_for_name(self, prefix, fname):
        for ieee, data in self.bridge_devices.items():
            if isinstance(data, dict) and data.get("_mqtt_prefix") == prefix \
                    and data.get("friendly_name") == fname:
                return ieee.lower()
        return ""

    def _event_identity(self, dev):
        """(IEEE, zigbee2mqtt name) of an Indigo device, for an event."""
        if dev is None:
            return None, None
        props = dev.ownerProps
        return (str(props.get("ieee_address") or "").strip() or None,
                str(props.get("friendly_name") or "").strip() or None)
