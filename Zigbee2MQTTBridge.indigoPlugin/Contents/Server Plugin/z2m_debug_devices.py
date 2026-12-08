#! /usr/bin/env python
# -*- coding: utf-8 -*-
# Filename:    z2m_debug_devices.py
# Description: Debug Devices... (v2.21.0). For each device ticked, the plugin
#              writes every message it receives from that device, and every
#              command it sends to it, to the plugin's own log, until the list
#              is cleared, the plugin restarts or a time limit passes (an hour
#              unless another is chosen). Every other device logs as before.
#
#              Chasing one misbehaving sensor used to mean Show Debug Info for
#              the whole plugin, which buries that device under all the rest.
#
#              The lines go to the plugin's own log file only (a DEBUG record,
#              which the Event Log does not show unless Show Debug Info is
#              ticked), and a long payload is cut. The choice lives in memory,
#              so a restart ends it. Nothing here sends anything to a device.
# Author:      CliveS & Claude Opus 5.5
# Date:        07-12-2026
# Version:     1.0

import json
import time

import z2m_helpers
from z2m_secondary import is_secondary

try:
    import indigo  # noqa: F401  — injected by the plugin host at runtime
except ImportError:
    indigo = None


def log(*args, **kwargs):
    return z2m_helpers.log(*args, **kwargs)


DEBUG_MENU_ID          = "debugDevicesMenu"
DEBUG_MINUTES_DEFAULT  = 60
DEBUG_MINUTES_MAX      = 24 * 60
# A payload longer than this many characters is cut, saying how much went.
DEBUG_PAYLOAD_LIMIT    = 800


def _join(names):
    names = list(names)
    if len(names) <= 1:
        return "".join(names)
    return f"{', '.join(names[:-1])} and {names[-1]}"


def _duration(minutes):
    if minutes % 60 == 0:
        hours = minutes // 60
        return f"{hours} hour" if hours == 1 else f"{hours} hours"
    return f"{minutes} minutes"


def read_debug_minutes(raw):
    """The chosen time limit in minutes; the default for anything odd."""
    try:
        minutes = int(float(str(raw).strip()))
    except (TypeError, ValueError):
        return DEBUG_MINUTES_DEFAULT
    if not 1 <= minutes <= DEBUG_MINUTES_MAX:
        return DEBUG_MINUTES_DEFAULT
    return minutes


def payload_text(payload, limit=DEBUG_PAYLOAD_LIMIT):
    """A payload as one line of ASCII, cut at `limit` characters."""
    if isinstance(payload, str):
        text = json.dumps(payload)
    else:
        try:
            text = json.dumps(payload, default=str)
        except (TypeError, ValueError):
            text = repr(payload)
    text = text.encode("ascii", "backslashreplace").decode("ascii")
    if len(text) > limit:
        text = f"{text[:limit]} ... ({len(text) - limit} characters cut)"
    return text


def _chosen_ids(value):
    """The device ids a list field sent back: a list (indigo.List in Indigo),
    or text with commas from anything else."""
    if value is None:
        return []
    if isinstance(value, str):
        items = value.split(",")
    else:
        try:
            items = list(value)
        except TypeError:
            items = [value]
    ids = []
    for item in items:
        try:
            ids.append(int(str(item).strip()))
        except (TypeError, ValueError):
            continue
    return ids


class DebugDevicesMixin:
    """See the file header above."""

    def _init_debug_devices(self):
        # Indigo device id -> when its debugging ends (seconds since 1970).
        self._debug_devices = {}   # type: dict[int, float]
        # (prefix, friendly name, IEEE, device id, until) for each of them,
        # longest name first. Built at the menu and when one of the devices
        # restarts, never per message, and swapped whole, so any thread may
        # read it.
        self._debug_route_list = ()

    # ── The menu ─────────────────────────────────────────────────────────────

    def list_debug_devices(self, filter="", valuesDict=None, typeId="", targetId=0):
        """Every device of ours that zigbee2mqtt knows by a name: radios and
        groups, not coordinators or split-out devices."""
        rows = [(str(d.id), d.name) for d in indigo.devices.iter(self.pluginId)
                if d.deviceTypeId != "z2mCoordinator" and not is_secondary(d)
                and str(d.pluginProps.get("friendly_name") or "").strip()]
        return sorted(rows, key=lambda r: r[1].lower())

    def getMenuActionConfigUiValues(self, menuId):
        """Open Debug Devices... with the devices being debugged ticked. Every
        other menu dialog opens as PluginBase opens it, with its defaults."""
        values = indigo.Dict()
        errors = indigo.Dict()
        if menuId == DEBUG_MENU_ID:
            values["devices"] = [str(dev_id) for dev_id in sorted(self._debug_devices)]
            values["minutes"] = str(DEBUG_MINUTES_DEFAULT)
            values["stopAll"] = False
        return values, errors

    def menu_debug_devices(self, valuesDict=None, typeId=None):
        values = valuesDict or {}
        if values.get("stopAll") in (True, "true", "True"):
            chosen = []
        else:
            chosen = _chosen_ids(values.get("devices"))
        minutes = read_debug_minutes(values.get("minutes"))
        until = time.time() + minutes * 60
        devices = {}
        for dev_id in chosen:
            try:
                dev = indigo.devices[dev_id]
            except KeyError:
                continue
            devices[dev.id] = dev.name
        self._debug_devices = {dev_id: until for dev_id in devices}
        self._build_debug_routes()
        if not devices:
            log("Debugging stopped: no device is being debugged now.")
            return True
        names = sorted(devices.values(), key=str.lower)
        them = "it" if len(names) == 1 else "them"
        log(f"Debugging {_join(names)} for {_duration(minutes)}. Every message "
            f"received from {them}, and every command sent to {them}, goes to "
            f"the plugin's own log file.")
        return True

    # ── Which device a topic belongs to ──────────────────────────────────────

    def _build_debug_routes(self):
        """Work out, once, the topics of the devices being debugged: at the
        menu, when one of them restarts (its name or bridge may have changed)
        and when one's time runs out. Longest name first, so 'Lamp/Left'
        beats 'Lamp'."""
        routes = []
        for dev_id, until in list(self._debug_devices.items()):
            try:
                dev = indigo.devices[dev_id]
            except KeyError:
                self._debug_devices.pop(dev_id, None)
                continue
            props = dev.pluginProps
            fname = str(props.get("friendly_name") or "").strip()
            if not fname:
                continue
            routes.append((self._device_prefix(dev), fname,
                           str(props.get("ieee_address") or "").strip(),
                           dev_id, until))
        routes.sort(key=lambda r: len(r[0]) + len(r[1]), reverse=True)
        self._debug_route_list = tuple(routes)

    def _debug_device_restarted(self, dev):
        """From deviceStartComm and deviceStopComm: a debugged device's
        topics are worked out again."""
        if dev.id in self._debug_devices:
            self._build_debug_routes()

    def _debug_device_for(self, topic, payload=None, now=None):
        """The debugged device this topic belongs to, or None. A device whose
        time limit has passed matches nothing, whether or not the run loop
        has got round to saying so."""
        now = time.time() if now is None else now
        for prefix, fname, ieee, dev_id, until in self._debug_route_list:
            if now >= until:
                continue
            base = f"{prefix}/{fname}"
            mine = topic == base or topic.startswith(base + "/")
            # A bridge request about this device names it in "id".
            if not mine and topic.startswith(f"{prefix}/bridge/request/") \
                    and isinstance(payload, dict):
                about = str(payload.get("id") or "").strip()
                mine = bool(about) and about in (fname, ieee)
            if not mine:
                continue
            try:
                return indigo.devices[dev_id]
            except KeyError:
                self._debug_devices.pop(dev_id, None)
                self._build_debug_routes()
                return None
        return None

    # ── The lines ────────────────────────────────────────────────────────────

    def _debug_note_received(self, topic, payload, retained=False):
        if not self._debug_devices:
            return
        self._check_debug_expiry()
        dev = self._debug_device_for(topic)
        if dev is None:
            return
        kept = " (retained)" if retained else ""
        self.logger.debug(f"Debug '{dev.name}': received{kept} {topic} "
                          f"{payload_text(payload)}")

    def _debug_note_sent(self, topic, payload, ok):
        if not self._debug_devices:
            return
        dev = self._debug_device_for(topic, payload)
        if dev is None:
            return
        outcome = "" if ok else " (not sent: the broker did not take it)"
        self.logger.debug(f"Debug '{dev.name}': sent {topic} "
                          f"{payload_text(payload)}{outcome}")

    def _check_debug_expiry(self, now=None):
        """End the debugging of each device whose time limit has passed.
        Called before each received message is noted as well as once a pass
        of the run loop, so 'ended' is said before anything later."""
        if not self._debug_devices:
            return
        now = time.time() if now is None else now
        ended = [dev_id for dev_id, until in list(self._debug_devices.items())
                 if now >= until]
        if not ended:
            return
        for dev_id in ended:
            self._debug_devices.pop(dev_id, None)
            try:
                name = indigo.devices[dev_id].name
            except KeyError:
                continue
            self.logger.debug(f"Debug '{name}': ended, its time limit passed.")
        self._build_debug_routes()
