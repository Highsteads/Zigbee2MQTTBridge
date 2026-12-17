#! /usr/bin/env python
# -*- coding: utf-8 -*-
# Filename:    z2m_reporting.py
# Description: Held reporting settings (v2.24.0): the plugin keeps a device's
#              Zigbee reporting figures and puts them back when zigbee2mqtt
#              shows different ones, as it does after a device is paired
#              again, set up again or interviewed again.
#
#              A reporting entry says how often a device sends one reading by
#              itself: the endpoint, the cluster and the attribute, the
#              shortest gap between reports in seconds, the longest gap in
#              seconds, and the smallest change worth a report, in the
#              attribute's own raw units. zigbee2mqtt lists what it has set
#              in its device list (bridge/devices, endpoints.<n>.
#              configured_reportings), and that list is all this module
#              reads: it asks the device nothing.
#
#              The held entries live in the device's own props (z2mrep_held,
#              a JSON list), as managed settings do (design point 28). Hold
#              Reporting Settings saves them, Check Reporting says where
#              zigbee2mqtt differs, and Re-apply Reporting sends the entries
#              that differ. Nothing is sent unless a user asked, with one
#              exception a user switches on: "Put held reporting back by
#              itself" in Configure, off by default. With it on, a live
#              device list that shows a held device's reporting has changed
#              makes the plugin send the held figures once, only while the
#              device is online, at most once per device in six hours, and
#              never again against a state a full send did not cure. A device
#              list replayed when the plugin connects is not news (design
#              point 22) and sends nothing.
#
#              v2.24.1: the automatic send waits until what the device list
#              shows for the device has stood still for a minute (audit F4,
#              N2). After a pairing or an interview zigbee2mqtt sets its own
#              reporting on the device and publishes its list again when it
#              is done, so figures sent at the first list could be put back
#              to zigbee2mqtt's at once, and then wait six hours. Waiting adds
#              no send, so it cannot go round in a circle.
#
#              The request, read from zigbee2mqtt's lib/extension/bridge.ts
#              on GitHub (GPL: read, nothing copied):
#                <base>/bridge/request/device/reporting/configure
#              from zigbee2mqtt 2.7.0, and before that only
#                <base>/bridge/request/device/configure_reporting
#              which 2.7.0 to 2.14.3 still take and mark for removal in 3.0.
#              Both go to one handler. The payload is {"id", "endpoint",
#              "cluster", "attribute", "minimum_report_interval",
#              "maximum_report_interval", "reportable_change"}, the three
#              figures as numbers. The reply comes on bridge/response/<the
#              same name> with the transaction, and zigbee2mqtt publishes its
#              device list again before it replies. The handler also binds
#              the cluster to the coordinator, as zigbee2mqtt's own Reporting
#              page does. The name is chosen by the version zigbee2mqtt
#              reports in bridge/info: the old one for every version below
#              3.0 and when the version is not known, the new one from 3.0.
#              The old name is the one that has been seen to work on a live
#              network (sent by hand, 07-11-2026), and every version to
#              2.14.3 takes it, so the new name, read from source only, is
#              kept for the versions said to drop the old one.
#
#              Requests go one at a time, each waiting for its reply. An
#              error or no answer drops the rest for that device, so a
#              sleeping device is asked once and not four times. Only
#              reporting requests are ever published from here: no /set, no
#              option, nothing that switches a device.
# Author:      CliveS & Claude Fable 5.2
# Date:        08-12-2026
# Version:     1.0

import collections
import json
import math
import re
import threading
import time

import z2m_helpers
from z2m_bridge_tools import REPORTING_KINDS, _join, _plural
from z2m_detection import _interview_unfinished
from z2m_groups import is_group
from z2m_replace_marks import REPORTING_WAIT_PROP, is_replaced, waits_for_user
from z2m_secondary import is_secondary

try:
    import indigo  # noqa: F401  — injected by the plugin host at runtime
except ImportError:
    indigo = None


def log(*args, **kwargs):
    return z2m_helpers.log(*args, **kwargs)


def log_activity(*args, **kwargs):
    return z2m_helpers.log_activity(*args, **kwargs)


HELD_PROP          = "z2mrep_held"
AUTO_PREF          = "putHeldReportingBack"
REPORT_MIN_SECONDS = 5        # the shortest gap a held entry may ask for
REPORT_MAX_SECONDS = 65000    # the longest gap; 65535 would switch reporting off
AUTO_GAP_SECONDS   = 6 * 3600
STEADY_SECONDS     = 60       # a device's list must stand still this long first
MAX_HELD_ENTRIES   = 40

KIND_NEW, KIND_OLD = REPORTING_KINDS   # device/reporting/configure, then the older name
NEW_NAME_FROM   = (3, 0)      # 2.7.0 is the first to take KIND_NEW; 3.0 is to drop KIND_OLD

SOURCE_FIGURES = "figures"
SOURCE_NOW     = "now"
SOURCE_STOP    = "stop"
ALL_HELD       = "all"

_NAME = re.compile(r"^[A-Za-z][A-Za-z0-9_]{0,63}$")
_SPLIT_ENTRIES = re.compile(r"[,;\n]+")


# ── Pure helpers ─────────────────────────────────────────────────────────────

def reporting_request_kind(version):
    """The request name the zigbee2mqtt of this version takes."""
    found = re.match(r"^\s*v?(\d+)\.(\d+)", str(version or ""))
    if found and (int(found.group(1)), int(found.group(2))) >= NEW_NAME_FROM:
        return KIND_NEW
    return KIND_OLD


def _whole(value):
    """A whole number from a number or from text, else None."""
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        return int(value) if math.isfinite(value) and value == int(value) else None
    text = str(value if value is not None else "").strip()
    return int(text) if re.match(r"^-?\d+$", text) else None


def _number(value):
    """A finite number from a number or from text, else None. A whole one
    comes back as an int."""
    if isinstance(value, bool) or value is None:
        return None
    try:
        number = float(str(value).strip())
    except (TypeError, ValueError):
        return None
    if not math.isfinite(number):
        return None
    return int(number) if number == int(number) else number


def _name_or_id(value):
    """A cluster or attribute as zigbee2mqtt names it: a name, or a number
    for one it has no name for. None for anything else."""
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, int):
        return value if value >= 0 else None
    text = str(value).strip()
    if re.match(r"^\d+$", text):
        return int(text)
    return text if _NAME.match(text) else None


def make_entry(endpoint, cluster, attribute, shortest, longest, change):
    """One entry in the plugin's own shape, or None when a part of it is not
    a thing zigbee2mqtt could mean. The limits are check_entry's."""
    entry = {"endpoint":  _whole(endpoint),
             "cluster":   _name_or_id(cluster),
             "attribute": _name_or_id(attribute),
             "min":       _whole(shortest),
             "max":       _whole(longest),
             "change":    _number(change)}
    if any(value is None for value in entry.values()):
        return None
    return entry


def entry_key(entry):
    return (str(entry["endpoint"]), str(entry["cluster"]), str(entry["attribute"]))


def check_entry(entry):
    """Why an entry may not be held or sent, or None when it may."""
    if entry["change"] is None:
        return "zigbee2mqtt gives no smallest change for it"
    if not 1 <= entry["endpoint"] <= 254:
        return "the endpoint must be from 1 to 254"
    if entry["min"] < REPORT_MIN_SECONDS:
        return (f"the shortest gap must be at least {REPORT_MIN_SECONDS} seconds, "
                f"so a device cannot flood the network")
    if entry["max"] < entry["min"]:
        return "the longest gap must be at least the shortest"
    if entry["max"] > REPORT_MAX_SECONDS:
        return f"the longest gap must be at most {REPORT_MAX_SECONDS} seconds"
    if entry["change"] < 0:
        return "the smallest change cannot be negative"
    return None


def entry_text(entry):
    """An entry as it is typed: endpoint cluster attribute shortest longest
    change. A change zigbee2mqtt does not give shows as a question mark,
    which cannot be typed back in."""
    change = "?" if entry["change"] is None else entry["change"]
    return (f"{entry['endpoint']} {entry['cluster']} {entry['attribute']} "
            f"{entry['min']} {entry['max']} {change}")


def figures_text(entries):
    return ", ".join(entry_text(e) for e in entries)


def what(entry):
    return f"{entry['attribute']} on {entry['cluster']} (endpoint {entry['endpoint']})"


def figures(entry):
    if entry["change"] is None:
        return f"every {entry['min']} to {entry['max']} seconds"
    return (f"every {entry['min']} to {entry['max']} seconds, or on a change "
            f"of {entry['change']}")


def parse_figures(text):
    """(entries, problems) from text typed as
    "endpoint cluster attribute shortest longest change", entries apart by
    commas, semicolons or new lines. Each problem is a plain sentence."""
    entries, problems, seen = [], [], set()
    for raw in _SPLIT_ENTRIES.split(str(text or "")):
        parts = raw.split()
        if not parts:
            continue
        shown = " ".join(parts)
        if len(parts) != 6:
            problems.append(f"'{shown}' is not an entry: give the endpoint, cluster, "
                            f"attribute, shortest gap, longest gap and smallest "
                            f"change, with spaces between them.")
            continue
        entry = make_entry(*parts)
        if entry is None:
            problems.append(f"'{shown}' is not an entry: the endpoint and the two "
                            f"gaps are whole numbers, the change is a number, and "
                            f"the cluster and attribute are zigbee2mqtt's names "
                            f"for them.")
            continue
        reason = check_entry(entry)
        if reason:
            problems.append(f"'{shown}' cannot be held: {reason}.")
            continue
        if entry_key(entry) in seen:
            problems.append(f"{what(entry)} is given twice.")
            continue
        seen.add(entry_key(entry))
        entries.append(entry)
    if len(entries) > MAX_HELD_ENTRIES:
        problems.append(f"At most {MAX_HELD_ENTRIES} entries can be held for one device.")
    return entries, problems


def current_reporting(bridge_entry):
    """What zigbee2mqtt's device list says is set, as entries. Anything not
    in the documented shape is left out. A row with no reportable_change (an
    on/off attribute may have none) is kept with its change unknown: None,
    never a made-up zero."""
    found = []
    endpoints = (bridge_entry or {}).get("endpoints")
    if not isinstance(endpoints, dict):
        return found
    for endpoint, body in endpoints.items():
        rows = body.get("configured_reportings") if isinstance(body, dict) else None
        if not isinstance(rows, list):
            continue
        for row in rows:
            if not isinstance(row, dict):
                continue
            change = row.get("reportable_change")
            entry = make_entry(endpoint, row.get("cluster"), row.get("attribute"),
                               row.get("minimum_report_interval"),
                               row.get("maximum_report_interval"),
                               0 if change is None else change)
            if entry is None:
                continue
            if change is None:
                entry["change"] = None
            found.append(entry)
    return sorted(found, key=entry_key)


def differences(held, current):
    """[(held entry, what zigbee2mqtt has for it or None)] where they differ.
    Where zigbee2mqtt gives no smallest change for an entry, the two gaps
    alone are compared: no figure is not a different figure."""
    have = {entry_key(e): e for e in current}
    out = []
    for entry in held:
        now = have.get(entry_key(entry))
        if now is None or (now["min"], now["max"]) != (entry["min"], entry["max"]) \
                or (now["change"] is not None and now["change"] != entry["change"]):
            out.append((entry, now))
    return out


def _signature(differing):
    return tuple(sorted(
        ((entry_key(h), (h["min"], h["max"], h["change"]),
          None if c is None else (c["min"], c["max"], c["change"]))
         for h, c in differing), key=lambda row: row[0]))


def _shown(current):
    """What zigbee2mqtt's list shows for a device, to tell whether it has
    changed since the last list."""
    return tuple((entry_key(e), e["min"], e["max"], e["change"]) for e in current)


def _difference_text(held, now):
    if now is None:
        return f"{what(held)} is not set in zigbee2mqtt, held is {figures(held)}"
    return f"{what(held)} is {figures(now)}, held is {figures(held)}"


def _ticked(value):
    if isinstance(value, bool):
        return value
    return str(value if value is not None else "").strip().lower() in (
        "true", "1", "yes", "on")


def _ids(value):
    """Device ids from a list field (a list in Indigo) or from text with
    commas, as an action run from a script may give them."""
    if value is None or isinstance(value, bool):
        return []
    if isinstance(value, (str, int)):
        items = str(value).split(",")
    else:
        try:
            items = list(value)
        except TypeError:
            items = [value]
    ids = []
    for item in items:
        number = _whole(item)
        if number is not None and number not in ids:
            ids.append(number)
    return ids


class ReportingMixin:
    """See the file header above."""

    def _init_reporting(self):
        # One lock for the queue and the automatic records: menus and actions
        # run on Indigo's thread, replies on the message thread. Never held
        # across a publish, a log line or an Indigo call.
        self._reporting_lock     = threading.Lock()
        self._reporting_jobs     = collections.deque()
        self._reporting_inflight = None
        self._reporting_runs     = {}    # dev id -> what this send has done so far
        self._reporting_auto_at  = {}    # dev id -> when the plugin last sent by itself
        self._reporting_auto_sig = {}    # dev id -> the difference a full send left
        self._reporting_auto_said = set()  # dev ids whose automatic failure was said
        # dev id -> [what its list showed, since when]: an automatic send
        # waits until that has stood still for STEADY_SECONDS (v2.24.1).
        self._reporting_steady   = {}

    # ── Reading ──────────────────────────────────────────────────────────────

    def _held_reporting(self, dev):
        """The entries held for this device. One that is not in shape or is
        outside the limits is left out, however it got into the props."""
        raw = dev.pluginProps.get(HELD_PROP)
        if not raw:
            return []
        try:
            rows = json.loads(raw) if isinstance(raw, str) else list(raw)
        except (TypeError, ValueError):
            return []
        held, seen = [], set()
        for row in rows if isinstance(rows, list) else []:
            if not isinstance(row, dict):
                continue
            entry = make_entry(row.get("endpoint"), row.get("cluster"),
                               row.get("attribute"), row.get("min"),
                               row.get("max"), row.get("change"))
            if entry is None or check_entry(entry) or entry_key(entry) in seen:
                continue
            seen.add(entry_key(entry))
            held.append(entry)
        return held[:MAX_HELD_ENTRIES]

    def _reporting_radio(self, dev):
        # A copy retired by Replace a Device holds a radio's address that the
        # kept device holds too: nothing is read from or sent to it (2.27.2).
        return (dev is not None and not is_replaced(dev) and getattr(dev, "pluginId", self.pluginId) == self.pluginId
                and dev.deviceTypeId != "z2mCoordinator"
                and not is_secondary(dev) and not is_group(dev))

    def _reporting_device(self, value):
        """The device a dialog or action named, if it is one of ours that
        zigbee2mqtt can be asked about."""
        number = _whole(value)
        if number is None:
            return None
        try:
            dev = indigo.devices[number]
        except (KeyError, TypeError):
            return None
        return dev if self._reporting_radio(dev) else None

    def _reporting_now(self, dev):
        """(entries zigbee2mqtt has set, None), or (None, why they cannot be
        read). Read from the cached device list: nothing is asked."""
        entry = self._bridge_entry_for(dev)
        if entry is None:
            if self._disabled_in_zigbee2mqtt(dev):
                return None, "it is disabled in zigbee2mqtt"
            return None, ("zigbee2mqtt's device list does not hold it yet (run "
                          "Refresh Device List from MQTT)")
        if _interview_unfinished(entry):
            return None, "zigbee2mqtt has not finished interviewing it"
        return current_reporting(entry), None

    def _reporting_endpoints(self, dev):
        """The endpoint numbers zigbee2mqtt lists for the device, or None
        when its list does not say."""
        endpoints = (self._bridge_entry_for(dev) or {}).get("endpoints")
        if not isinstance(endpoints, dict) or not endpoints:
            return None
        return {str(key) for key in endpoints}

    def _endpoint_clusters(self, dev, endpoint):
        """The names of the clusters zigbee2mqtt lists as the device's own on
        one endpoint (its input clusters, the side reporting is set on), or
        None when its list does not say."""
        endpoints = (self._bridge_entry_for(dev) or {}).get("endpoints")
        body = endpoints.get(str(endpoint)) if isinstance(endpoints, dict) else None
        clusters = body.get("clusters") if isinstance(body, dict) else None
        names = clusters.get("input") if isinstance(clusters, dict) else None
        if not isinstance(names, list) or not names \
                or not all(isinstance(n, str) for n in names):
            return None
        return names

    def _held_devices(self):
        rows = []
        for dev in indigo.devices.iter(self.pluginId):
            if self._reporting_radio(dev) and self._held_reporting(dev):
                rows.append(dev)
        return sorted(rows, key=lambda d: d.name.lower())

    # ── Dialog lists and callbacks ───────────────────────────────────────────

    def _reporting_dialog_device(self, valuesDict, targetId):
        dev = self._reporting_device(targetId) if targetId else None
        if dev is None:
            dev = self._reporting_device((valuesDict or {}).get("targetDevice"))
        return dev

    def list_reporting_now(self, filter="", valuesDict=None, typeId="", targetId=0):
        """What zigbee2mqtt has set now, one row an entry, to read."""
        dev = self._reporting_dialog_device(valuesDict, targetId)
        if dev is None:
            return [("none", "-- choose a device --")]
        current, why = self._reporting_now(dev)
        if current is None:
            return [("none", f"-- {why} --")]
        if not current:
            return [("none", "-- zigbee2mqtt shows no reporting set for it --")]
        held = {entry_key(e): e for e in self._held_reporting(dev)}
        rows = []
        for entry in current:
            mine = held.get(entry_key(entry))
            if mine is None:
                note = ""
            elif differences([mine], [entry]):
                note = " - differs from the figures held"
            else:
                note = " - held"
            rows.append((entry_text(entry), f"{entry_text(entry)}{note}"))
        return rows

    def list_same_model_devices(self, filter="", valuesDict=None, typeId="", targetId=0):
        """The plugin's other devices of the same make and model."""
        dev = self._reporting_dialog_device(valuesDict, targetId)
        if dev is None:
            return [("none", "-- choose a device --")]
        rows = [(str(d.id), d.name) for d in self._same_model(dev)]
        return rows or [("none", "-- no other device of this model --")]

    def _same_model(self, dev):
        model = str(dev.pluginProps.get("model") or "").strip()
        vendor = str(dev.pluginProps.get("vendor") or "").strip()
        if not model:
            return []
        rows = [d for d in indigo.devices.iter(self.pluginId)
                if d.id != dev.id and self._reporting_radio(d)
                and str(d.pluginProps.get("model") or "").strip() == model
                and str(d.pluginProps.get("vendor") or "").strip() == vendor]
        return sorted(rows, key=lambda d: d.name.lower())

    def list_held_devices(self, filter="", valuesDict=None, typeId="", targetId=0):
        rows = [(str(d.id), d.name) for d in self._held_devices()]
        if not rows:
            return [("none", "-- no device holds reporting settings --")]
        return [(ALL_HELD, "Every device that holds reporting settings")] + rows

    def reporting_device_chosen(self, valuesDict=None, typeId="", targetId=0):
        """Picking a device shows what it has and fills the figures: the
        ones held, or with none held, the ones zigbee2mqtt has now."""
        if valuesDict is None:
            return valuesDict
        dev = self._reporting_dialog_device(valuesDict, 0)
        if dev is None:
            valuesDict["figures"] = ""
            return valuesDict
        held = self._held_reporting(dev)
        if not held:
            current, _why = self._reporting_now(dev)
            held = [e for e in current or [] if check_entry(e) is None]
        valuesDict["figures"] = figures_text(held)
        return valuesDict

    # ── Holding ──────────────────────────────────────────────────────────────

    def _entries_to_hold(self, values, dev, errors):
        """The entries a dialog asks to hold ([] to stop holding), or None
        with `errors` saying which field is wrong."""
        source = str(values.get("source") or SOURCE_FIGURES).strip()
        if source == SOURCE_STOP:
            return []
        if source == SOURCE_NOW:
            current, why = self._reporting_now(dev)
            if current is None:
                errors["source"] = f"Not read: {why}."
                return None
            usable = [e for e in current if check_entry(e) is None]
            if not usable:
                errors["source"] = (
                    "zigbee2mqtt shows no reporting for this device that can be "
                    f"held (a shortest gap of {REPORT_MIN_SECONDS} seconds or more, "
                    "with a smallest change). Type the figures instead.")
                return None
            return usable[:MAX_HELD_ENTRIES]
        if source != SOURCE_FIGURES:
            errors["source"] = "Choose what to hold."
            return None
        entries, problems = parse_figures(values.get("figures"))
        if problems:
            errors["figures"] = problems[0]
            return None
        if not entries:
            errors["figures"] = (
                "Type at least one entry as: endpoint cluster attribute shortest "
                "longest change. For example: 1 genOnOff onOff 5 3600 0")
            return None
        known = self._reporting_endpoints(dev)
        if known is not None:
            for entry in entries:
                if str(entry["endpoint"]) not in known:
                    errors["figures"] = (
                        f"zigbee2mqtt lists no endpoint {entry['endpoint']} for this "
                        f"device. It has {_join(sorted(known, key=lambda k: (len(k), k)))}.")
                    return None
                clusters = self._endpoint_clusters(dev, entry["endpoint"])
                if clusters is not None and isinstance(entry["cluster"], str) \
                        and entry["cluster"] not in clusters:
                    errors["figures"] = (
                        f"zigbee2mqtt lists no cluster {entry['cluster']} on endpoint "
                        f"{entry['endpoint']} of this device. It has "
                        f"{_join(sorted(clusters))}.")
                    return None
        return entries

    def _save_held(self, dev, entries):
        text = json.dumps(entries, separators=(",", ":")) if entries else ""

        def change(props):
            if text:
                props[HELD_PROP] = text
            else:
                props.pop(HELD_PROP, None)
            # Figures the user has just held are this device's own (v2.25.0).
            props.pop(REPORTING_WAIT_PROP, None)

        self._rewrite_props(dev, change)
        with self._reporting_lock:
            # New figures: what the plugin sent by itself for the old ones
            # says nothing about these.
            self._reporting_auto_at.pop(dev.id, None)
            self._reporting_auto_sig.pop(dev.id, None)
            self._reporting_auto_said.discard(dev.id)
            self._reporting_steady.pop(dev.id, None)

    def _hold_reporting(self, dev, values, where):
        """Save what a dialog or action asked for. Returns the errors, empty
        when it was saved. Sends only when Send Now is ticked."""
        errors = indigo.Dict()
        if dev is None:
            errors["targetDevice"] = "Choose a Zigbee device of this plugin."
            return errors
        entries = self._entries_to_hold(values, dev, errors)
        if entries is None:
            return errors
        send_now = _ticked(values.get("applyNow"))
        targets = [dev]
        for dev_id in _ids(values.get("copyTo")):
            other = self._reporting_device(dev_id)
            if other is None or other.id == dev.id:
                continue
            if other.id not in {d.id for d in self._same_model(dev)}:
                log(f"{where}: {other.name} is not the same make and model as "
                    f"{dev.name}, so the figures were not copied to it.",
                    level="WARNING")
                continue
            targets.append(other)
        try:
            for target in targets:
                self._save_held(target, entries)
        except Exception as e:
            self.exception_handler(e, log_failing_statement=True,
                                   context=f"{where} for {dev.name}")
            errors["targetDevice"] = "The figures could not be saved. The log says why."
            return errors
        names = _join(d.name for d in targets)
        if not entries:
            log(f"{names}: no longer {'holds' if len(targets) == 1 else 'hold'} "
                f"reporting settings. Nothing was sent, and the reporting set in "
                f"zigbee2mqtt stays as it is.")
            return errors
        if str(values.get("source") or "").strip() == SOURCE_NOW:
            current, _why = self._reporting_now(dev)
            left = [e for e in current or [] if check_entry(e)]
            if left:
                log(f"{dev.name}: {_plural(len(left), 'entry', 'entries')} zigbee2mqtt "
                    f"shows {'was' if len(left) == 1 else 'were'} not taken to be "
                    f"held: {_join(f'{what(e)} ({check_entry(e)})' for e in left)}.")
        tail = "" if send_now else " Nothing was sent."
        log(f"{names}: now {'holds' if len(targets) == 1 else 'hold'} "
            f"{_plural(len(entries), 'reporting entry', 'reporting entries')}: "
            f"{figures_text(entries)}.{tail}")
        if send_now:
            self._reapply_reporting(targets, where)
        return errors

    def menu_hold_reporting(self, valuesDict=None, typeId=None):
        values = valuesDict or {}
        errors = self._hold_reporting(
            self._reporting_device(values.get("targetDevice")), values,
            "Hold Reporting Settings")
        if len(errors):
            return (False, valuesDict, errors)
        return True

    def _validate_hold_reporting_action(self, valuesDict, deviceId, errors):
        dev = self._reporting_device(deviceId)
        if dev is None:
            errors["source"] = "Choose a Zigbee device of this plugin."
            return
        self._entries_to_hold(valuesDict, dev, errors)

    def action_hold_reporting(self, action, dev=None, callerWaitingForResult=None):
        dev = self._action_device(action, dev, "Hold Reporting Settings")
        if dev is None:
            return
        errors = self._hold_reporting(
            dev if self._reporting_radio(dev) else None, action.props,
            "Hold Reporting Settings")
        for field in list(errors.keys()):
            log(f"{dev.name}: Hold Reporting Settings saved nothing: "
                f"{errors[field]}", level="WARNING")

    # ── Checking ─────────────────────────────────────────────────────────────

    def _report_held_reporting(self, dev):
        """Lines for Device Details. None for a device that holds nothing,
        so every other device's report reads as it did."""
        if not self._reporting_radio(dev):
            return []
        held = self._held_reporting(dev)
        if not held:
            return []
        current, why = self._reporting_now(dev)
        if current is None:
            verdict = f"zigbee2mqtt's own could not be read: {why}"
        else:
            differing = differences(held, current)
            verdict = ("zigbee2mqtt has the same" if not differing else
                       "zigbee2mqtt differs: "
                       + "; ".join(_difference_text(h, c) for h, c in differing))
        return [f"  Held reporting: {figures_text(held)}, and {verdict}."]

    def check_reporting(self, valuesDict=None, typeId=None):
        """Menu: say, for each device that holds reporting, where zigbee2mqtt
        differs. Reads the cached device list and sends nothing."""
        devices = self._held_devices()
        if not devices:
            log("Check Reporting: no device holds reporting settings. Use Hold "
                "Reporting Settings to keep a device's.")
            return True
        match = differ = unread = 0
        for dev in devices:
            held = self._held_reporting(dev)
            current, why = self._reporting_now(dev)
            if current is None:
                unread += 1
                log(f"  {dev.name}: not checked, {why}.", level="WARNING")
                continue
            differing = differences(held, current)
            if not differing:
                match += 1
                continue
            differ += 1
            log(f"  {dev.name}: {len(differing)} of "
                f"{_plural(len(held), 'held reporting entry', 'held reporting entries')} "
                f"{'differs' if len(differing) == 1 else 'differ'} from zigbee2mqtt: "
                f"{'; '.join(_difference_text(h, c) for h, c in differing)}.",
                level="WARNING")
        parts = [f"{match} {'matches' if match == 1 else 'match'} zigbee2mqtt"]
        if differ:
            parts.append(f"{differ} {'differs' if differ == 1 else 'differ'}")
        if unread:
            parts.append(f"{unread} could not be checked")
        tail = " Re-apply Reporting sends the figures that differ." if differ else ""
        log(f"Check Reporting: {_plural(len(devices), 'device')} "
            f"{'holds' if len(devices) == 1 else 'hold'} reporting settings: "
            f"{_join(parts)}.{tail}")
        return True

    # ── Sending ──────────────────────────────────────────────────────────────

    def _reporting_busy(self, dev_id):
        with self._reporting_lock:
            return dev_id in self._reporting_runs

    def _reapply_targets(self, value):
        """The devices a Re-apply dialog or action named, or None."""
        text = str(value if value is not None else ALL_HELD).strip() or ALL_HELD
        if text == ALL_HELD:
            return self._held_devices()
        dev = self._reporting_device(text)
        return None if dev is None else [dev]

    def menu_reapply_reporting(self, valuesDict=None, typeId=None):
        targets = self._reapply_targets((valuesDict or {}).get("targetDevice"))
        if targets is None:
            errors = indigo.Dict()
            errors["targetDevice"] = "Choose a device that holds reporting settings."
            return (False, valuesDict, errors)
        self._reapply_reporting(targets, "Re-apply Reporting")
        return True

    def _validate_reapply_reporting_action(self, valuesDict, errors):
        if self._reapply_targets(valuesDict.get("targetDevice")) is None:
            errors["targetDevice"] = "Choose a device that holds reporting settings."

    def action_reapply_reporting(self, action):
        targets = self._reapply_targets(action.props.get("targetDevice"))
        if targets is None:
            log("Re-apply Reporting: the device chosen is no longer one of this "
                "plugin's Zigbee devices, so nothing was sent.", level="WARNING")
            return
        self._reapply_reporting(targets, "Re-apply Reporting")

    def _reapply_reporting(self, devices, where):
        """Send, for each device, the held entries zigbee2mqtt differs on.
        Asked for by a user: said in the Event Log."""
        if not devices:
            log(f"{where}: no device holds reporting settings, so nothing was sent.")
            return
        sending, entries, match = [], 0, []
        for dev in devices:
            # The user has asked for the figures kept from a replaced device
            # to be sent: they are this device's from now on (v2.25.0).
            if waits_for_user(dev, REPORTING_WAIT_PROP):
                try:
                    self._rewrite_props(
                        dev, lambda props: props.pop(REPORTING_WAIT_PROP, None))
                except Exception as e:
                    self.exception_handler(e, log_failing_statement=True,
                                           context=f"{dev.name}: ending the wait on its reporting")
            held = self._held_reporting(dev)
            if not held:
                log(f"{where}: {dev.name} holds no reporting settings, so nothing "
                    f"was sent to it.", level="WARNING")
                continue
            current, why = self._reporting_now(dev)
            if current is None:
                log(f"{where}: nothing was sent to {dev.name}, {why}.",
                    level="WARNING")
                continue
            differing = [h for h, _c in differences(held, current)]
            if not differing:
                match.append(dev.name)
                continue
            if not self._queue_reporting(dev, differing, auto=False):
                log(f"{where}: {dev.name} is already being sent its reporting "
                    f"figures, so it was not asked again.")
                continue
            sending.append(dev.name)
            entries += len(differing)
        if match:
            log(f"{where}: {_join(match)} already "
                f"{'matches' if len(match) == 1 else 'match'} zigbee2mqtt, so "
                f"nothing was sent to {'it' if len(match) == 1 else 'them'}.")
        if sending:
            log(f"{where}: sending {_plural(entries, 'reporting entry', 'reporting entries')} "
                f"to {_join(sending)}, one at a time. The log says how each "
                f"device went.")
            self._reporting_send_next()

    def _queue_reporting(self, dev, entries, auto):
        """Line up this device's entries. False when it is already in hand."""
        bridge = self._bridge_entry_for(dev) or {}
        ieee = str(bridge.get("ieee_address")
                   or dev.pluginProps.get("ieee_address") or "").strip()
        entries = [e for e in entries if check_entry(e) is None]
        if not ieee or not entries:
            return False
        with self._reporting_lock:
            if dev.id in self._reporting_runs:
                return False
            self._reporting_runs[dev.id] = {"name": dev.name, "auto": auto,
                                            "ok": [], "failed": None}
            for entry in entries:
                self._reporting_jobs.append(
                    {"dev_id": dev.id, "name": dev.name, "ieee": ieee,
                     "prefix": self._device_prefix(dev), "entry": entry,
                     "auto": auto})
        return True

    def _reporting_drop_queued(self, dev_id):
        """Drop the requests lined up for one device and not yet published.
        One already published is left to be answered. Returns how many went."""
        with self._reporting_lock:
            kept = [j for j in self._reporting_jobs if j["dev_id"] != dev_id]
            dropped = len(self._reporting_jobs) - len(kept)
            self._reporting_jobs = collections.deque(kept)
            inflight = self._reporting_inflight
            if not (isinstance(inflight, dict) and inflight.get("dev_id") == dev_id):
                self._reporting_runs.pop(dev_id, None)
        return dropped

    def _bridge_version(self, prefix):
        info = self._bridge_info_cache.get(prefix)
        return info.get("version") if isinstance(info, dict) else None

    def _reporting_send_next(self):
        """Publish the next request, if none is waiting for its reply."""
        with self._reporting_lock:
            if self._reporting_inflight is not None or not self._reporting_jobs:
                return
            job = self._reporting_jobs.popleft()
            self._reporting_inflight = job
        entry = job["entry"]
        kind = reporting_request_kind(self._bridge_version(job["prefix"]))
        body = {"id":                      job["ieee"],
                "endpoint":                entry["endpoint"],
                "cluster":                 entry["cluster"],
                "attribute":               entry["attribute"],
                "minimum_report_interval": entry["min"],
                "maximum_report_interval": entry["max"],
                "reportable_change":       entry["change"]}
        if self._bridge_request(job["prefix"], kind, body, name=job["name"],
                                reporting=job):
            return
        # Not published: the link to the broker is down, and _publish has
        # said so. Nothing queued behind it would fare better.
        with self._reporting_lock:
            self._reporting_inflight = None
            lost = [job] + list(self._reporting_jobs)
            self._reporting_jobs.clear()
            self._reporting_runs.clear()
        names = []
        for item in lost:
            if item["name"] not in names:
                names.append(item["name"])
        log(f"{_plural(len(lost), 'reporting request')} for {_join(names)} "
            f"{'was' if len(lost) == 1 else 'were'} not sent, because the plugin "
            f"could not publish to the MQTT broker. Run Re-apply Reporting once "
            f"it is connected again.", level="WARNING")

    def _report_reporting_reply(self, prefix, request, data, ok, error):
        """From _process_bridge_response: zigbee2mqtt answered one request."""
        self._reporting_answered(request.get("reporting"), ok, error)

    def _reporting_no_reply(self, request):
        """From _check_bridge_requests, which has said that zigbee2mqtt did
        not answer."""
        self._reporting_answered(request.get("reporting"), False, None)

    def _reporting_answered(self, job, ok, error):
        if not isinstance(job, dict):
            return
        dev_id, entry = job["dev_id"], job["entry"]
        dropped = 0
        with self._reporting_lock:
            if self._reporting_inflight is job:
                self._reporting_inflight = None
            run = self._reporting_runs.get(dev_id)
            if not ok:
                kept = [j for j in self._reporting_jobs if j["dev_id"] != dev_id]
                dropped = len(self._reporting_jobs) - len(kept)
                self._reporting_jobs = collections.deque(kept)
            more = any(j["dev_id"] == dev_id for j in self._reporting_jobs)
            if run is not None:
                if ok:
                    run["ok"].append(entry)
                else:
                    run["failed"] = (entry, error, dropped)
                if not more:
                    self._reporting_runs.pop(dev_id, None)
        if ok:
            log_activity(self, f"{job['name']}: zigbee2mqtt set reporting for "
                               f"{what(entry)} to {figures(entry)}")
        if run is not None and not more:
            try:
                self._reporting_finished(dev_id, run)
            except Exception as e:
                self.exception_handler(e, log_failing_statement=True,
                                       context=f"reporting result for {job['name']}")
        self._reporting_send_next()

    def _reporting_finished(self, dev_id, run):
        """Every request for one device is answered: say how it went."""
        name, auto, done = run["name"], run["auto"], run["ok"]
        if done:
            lead = (f"{name}: its reporting in zigbee2mqtt differed from the "
                    f"figures held, so they were sent again, and " if auto
                    else f"{name}: ")
            log(f"{lead}zigbee2mqtt set "
                f"{_plural(len(done), 'reporting entry', 'reporting entries')} "
                f"({_join(str(e['attribute']) for e in done)}).")
        if run["failed"] is not None:
            entry, error, dropped = run["failed"]
            rest = (f" {_plural(dropped, 'more entry', 'more entries')} for it "
                    f"{'was' if dropped == 1 else 'were'} not sent." if dropped else "")
            if error is None:
                said = (f"{name}: zigbee2mqtt did not answer for {what(entry)}."
                        f"{rest}") if dropped else ""
            else:
                said = (f"{name}: zigbee2mqtt could not set its reporting for "
                        f"{what(entry)}: {error}.{rest} A battery device has to "
                        f"be awake: press its button or set off its sensor, then "
                        f"run Re-apply Reporting.")
            if said:
                self._say_reporting_failure(dev_id, auto, said)
            return
        try:
            dev = indigo.devices[dev_id]
        except (KeyError, TypeError):
            return
        current, _why = self._reporting_now(dev)
        if current is None:
            return
        differing = differences(self._held_reporting(dev), current)
        with self._reporting_lock:
            self._reporting_auto_said.discard(dev_id)
            if differing:
                # Sent in full and it stayed: never sent again by itself
                # while zigbee2mqtt shows this same difference.
                self._reporting_auto_sig[dev_id] = _signature(differing)
            else:
                self._reporting_auto_sig.pop(dev_id, None)
        if differing:
            log(f"{name}: zigbee2mqtt took the figures, but its device list still "
                f"shows different reporting: "
                f"{'; '.join(_difference_text(h, c) for h, c in differing)}. The "
                f"plugin will not send them again by itself while it shows this.",
                level="WARNING")

    def _say_reporting_failure(self, dev_id, auto, said):
        """A failure a user asked for is always a warning. One the plugin
        sent by itself is a warning once, then goes to the plugin's own log
        until a send works."""
        if auto:
            with self._reporting_lock:
                repeat = dev_id in self._reporting_auto_said
                self._reporting_auto_said.add(dev_id)
            if repeat:
                log_activity(self, said)
                return
        log(said, level="WARNING")

    # ── Putting it back by itself (off by default) ───────────────────────────

    def _reporting_online(self, dev):
        """Nothing says this device or its bridge is out of reach."""
        prefix = self._device_prefix(dev)
        if not self.mqtt_connected:
            return False
        if self._bridge_state_cache.get(prefix) not in (None, "online"):
            return False
        with self.maps_lock:
            marked = dev.id in self._offline_marked
        return not marked and not (getattr(dev, "errorState", "") or "")

    def _reporting_after_device_list(self, prefix):
        """From _process_bridge_devices. With the setting on, note each held
        device of this bridge whose reporting now differs, and when its list
        last changed. _check_reporting_steady sends to it once that has stood
        still for STEADY_SECONDS. Nothing is sent from here."""
        if not self._pref_on(AUTO_PREF) or self._current_retained:
            return
        now = time.time()
        for dev in indigo.devices.iter(self.pluginId):
            if not dev.pluginProps.get(HELD_PROP) or not self._reporting_radio(dev):
                continue
            if self._device_prefix(dev) != prefix or not getattr(dev, "enabled", True):
                continue
            if waits_for_user(dev, REPORTING_WAIT_PROP):
                continue              # held for the radio it had before (v2.25.0)
            held = self._held_reporting(dev)
            current, _why = self._reporting_now(dev)
            if not held or current is None:
                continue
            differing = differences(held, current)
            shown = _shown(current)
            with self._reporting_lock:
                if dev.id in self._reporting_runs:
                    continue          # being sent now: its own list is on its way
                if not differing:
                    self._reporting_auto_sig.pop(dev.id, None)
                    self._reporting_steady.pop(dev.id, None)
                    continue
                waiting = self._reporting_steady.get(dev.id)
                if waiting is None or waiting[0] != shown:
                    self._reporting_steady[dev.id] = [shown, now]

    def _check_reporting_steady(self, now=None):
        """From the run loop. Send the held figures to each device whose
        differing reporting has stood still for STEADY_SECONDS: once, online
        only, at most once per device in six hours."""
        if not self._reporting_steady:
            return
        now = time.time() if now is None else now
        with self._reporting_lock:
            due = [dev_id for dev_id, (_shown, since) in self._reporting_steady.items()
                   if now - since >= STEADY_SECONDS]
            for dev_id in due:
                self._reporting_steady.pop(dev_id, None)
        if not due or not self._pref_on(AUTO_PREF):
            return
        queued = False
        for dev_id in due:
            try:
                dev = indigo.devices[dev_id]
            except (KeyError, TypeError):
                continue
            try:
                queued = self._reporting_auto_send(dev, now) or queued
            except Exception as e:
                self.exception_handler(e, log_failing_statement=True,
                                       context=f"held reporting for {dev.name}")
        if queued:
            self._reporting_send_next()

    def _reporting_auto_send(self, dev, now):
        """Line up the automatic send for one device, read afresh from the
        newest device list. True when it was lined up."""
        if not dev.pluginProps.get(HELD_PROP) or not self._reporting_radio(dev) \
                or not getattr(dev, "enabled", True):
            return False
        # Replace a Device (v2.25.0): the figures were held for the radio
        # this device had before, and wait for the user to send them.
        if waits_for_user(dev, REPORTING_WAIT_PROP):
            return False
        held = self._held_reporting(dev)
        current, _why = self._reporting_now(dev)
        if not held or current is None:
            return False
        differing = differences(held, current)
        with self._reporting_lock:
            if dev.id in self._reporting_runs:
                return False
            if not differing:
                self._reporting_auto_sig.pop(dev.id, None)
                return False
            if self._reporting_auto_sig.get(dev.id) == _signature(differing):
                return False
            last = self._reporting_auto_at.get(dev.id)
            if last is not None and now - last < AUTO_GAP_SECONDS:
                return False
        if not self._reporting_online(dev):
            return False
        if not self._queue_reporting(dev, [h for h, _c in differing], auto=True):
            return False
        with self._reporting_lock:
            self._reporting_auto_at[dev.id] = now
        log_activity(self, f"{dev.name}: zigbee2mqtt shows different reporting "
                           f"from the figures held, so they are being sent")
        return True
