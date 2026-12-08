#! /usr/bin/env python
# -*- coding: utf-8 -*-
# Filename:    z2m_bridge_tools.py
# Description: Looking after zigbee2mqtt itself from Indigo (v2.13.0) — back it
#              up to the Mac, restart it, check it for missing routers,
#              re-run a device's setup — plus the Button Pressed trigger and
#              the count of offline devices on each Coordinator.
#
#              These came out of the October 2026 comparison with Home
#              Assistant, Homey, homebridge-z2m and ioBroker. Every request
#              here is one zigbee2mqtt 2.13.0 really has (lib/extension/
#              bridge.ts requestLookup), and each was tried against both live
#              bridges before a line was written: the house bridge takes about
#              21 seconds to answer a backup, so nothing waits for a reply.
#              Requests carry a transaction id and only replies carrying one
#              of ours are acted on — zigbee2mqtt's own web page publishes its
#              backups on the same reply topic.
# Author:      CliveS & Claude Opus 5.5
# Date:        02-10-2026
# Version:     1.0

import base64
import binascii
import io
import os
import re
import time
import zipfile
from datetime import datetime, timezone

import z2m_helpers
from z2m_secondary import is_secondary

try:
    import indigo  # noqa: F401  — injected by the plugin host at runtime
except ImportError:
    indigo = None


def log(*args, **kwargs):
    return z2m_helpers.log(*args, **kwargs)


def log_activity(*args, **kwargs):
    return z2m_helpers.log_activity(*args, **kwargs)


# How long to wait for zigbee2mqtt to answer before saying so. A backup of the
# house bridge took 21 s when measured (02-10-2026); give it room.
REPLY_WAIT = {"backup": 180, "coordinator_check": 180, "restart": 60,
              "device/configure": 120, "permit_join": 60,
              # v2.22.0: an interview asks the device everything again, and
              # a battery device may take a while to wake.
              "device/interview": 300, "options": 60,
              # v2.24.0: one reporting entry, under either of the two names
              # zigbee2mqtt has had for the request (see z2m_reporting.py).
              "device/reporting/configure": 60, "device/configure_reporting": 60,
              # v2.25.0: one option of one device (see z2m_device_options.py).
              "device/options": 60,
              # The house network map took 130 s on 02-10-2026 (17 routers,
              # a second apart); allow for a much larger network.
              "networkmap": 900}
# v2.24.0: the two names of the reporting request (z2m_reporting.py owns the
# choice between them; it imports this module, so they are spelt here too).
REPORTING_KINDS = ("device/reporting/configure", "device/configure_reporting")

BACKUP_KEEP_DEFAULT = 10
BACKUP_NAME = "zigbee2mqtt-backup-{prefix}-{stamp}.zip"
# The stamp is UTC, marked Z, so names sort in the order the backups were
# made, the night the clocks go back included. Older names carry the Mac's
# local time and no Z, and still count (finding 102).
BACKUP_STAMP = "%Y-%m-%d-%H%M%S"
# A backup still named .part this long after it was last written was cut off
# mid-write (the plugin stopped between writing and renaming it). It holds the
# network key, so it is removed (finding 158).
BACKUP_PART_STALE = 3600
ANY_PRESS = "any"


def _safe(text):
    """A prefix as it can appear in a file name."""
    return re.sub(r"[^A-Za-z0-9_.-]+", "_", str(text)).strip("_") or "zigbee2mqtt"


def _plural(n, one, many=None):
    return f"{n} {one if n == 1 else (many or one + 's')}"


def _backup_time(stamp, utc):
    """When a backup was made, as seconds since 1970, read from its name, or
    None when the name holds no real date."""
    try:
        made = datetime.strptime(stamp, BACKUP_STAMP)
    except ValueError:
        return None
    if utc:
        return made.replace(tzinfo=timezone.utc).timestamp()
    return made.timestamp()      # an older name: the Mac's local time


def _join(names):
    names = list(names)
    if len(names) <= 1:
        return "".join(names)
    return f"{', '.join(names[:-1])} and {names[-1]}"


class BridgeToolsMixin:
    """See the file header above."""

    # ── Which bridges ────────────────────────────────────────────────────────

    # _bridge_prefixes() and _bridge_label() live in z2m_bridge_list.py
    # (v2.25.0): one place reads the network settings.

    def _chosen_prefixes(self, value):
        """The prefixes a dialog or action asked for; "all" means every one."""
        configured = self._bridge_prefixes()
        value = str(value or "all").strip()
        if value == "all":
            return configured
        return [value] if value in configured else []

    def list_bridge_prefixes(self, filter="", valuesDict=None, typeId="", targetId=0):
        """Dynamic list of configured bridges. filter="all" adds "All bridges",
        with one bridge too, so the dialogs' default "all" is always a row
        (finding 165). The value is always the topic prefix; what is shown is
        the network's name where it has one (v2.25.0)."""
        rows = list(self._bridge_list())
        if filter == "all" and rows:
            rows.insert(0, ("all", "All bridges"))
        return rows or [("none", "-- no bridge configured --")]

    def list_radio_devices(self, filter="", valuesDict=None, typeId="", targetId=0):
        """Every Zigbee device of ours that is a radio (no coordinators, no
        split-out devices), for picking one in a menu."""
        rows = [(str(d.id), d.name) for d in indigo.devices.iter(self.pluginId)
                if d.deviceTypeId not in ("z2mCoordinator", "z2mGroupLight", "z2mGroupRelay")
                and not is_secondary(d)]
        return sorted(rows, key=lambda r: r[1].lower()) or [("none", "-- no devices --")]

    # ── Requests and their replies ───────────────────────────────────────────

    def _bridge_request(self, prefix, kind, payload=None, **remember):
        """Publish bridge/request/<kind> with a transaction of ours.

        Recorded before it is published, so a reply handled at once is still
        known as ours; dropped again if the publish fails (finding 156)."""
        self._request_seq += 1
        transaction = f"indigo-{_safe(kind)}-{self._request_seq}-{int(time.time())}"
        body = dict(payload or {})
        body["transaction"] = transaction
        self._bridge_requests[transaction] = dict(remember, kind=kind, prefix=prefix,
                                                  sent=time.time())
        if not self._publish(f"{prefix}/bridge/request/{kind}", body):
            self._bridge_requests.pop(transaction, None)
            return None
        return transaction

    def _process_bridge_response(self, kind, payload, prefix):
        """bridge/response/<kind>: act only on a reply to one of our requests."""
        if not isinstance(payload, dict):
            return
        transaction = str(payload.get("transaction") or "")
        request = self._bridge_requests.pop(transaction, None)
        if request is None:
            return
        request["transaction"] = transaction
        ok = str(payload.get("status") or "").lower() == "ok"
        data = payload.get("data") or {}
        error = payload.get("error") or "no reason given"
        if kind == "backup":
            self._save_backup(prefix, data, ok, error)
        elif kind == "coordinator_check":
            self._report_routers(prefix, data, ok, error)
        elif kind == "networkmap":
            self._report_network_map(prefix, data, ok, error,
                                     seconds=time.time() - request["sent"])
        elif kind == "restart":
            if ok:
                log(f"zigbee2mqtt on '{self._bridge_label(prefix)}' is restarting. Its devices come "
                    f"back by themselves in about half a minute.")
            else:
                log(f"zigbee2mqtt on '{self._bridge_label(prefix)}' refused to restart: {error}",
                    level="WARNING")
        elif kind == "permit_join":
            self._report_permit_join(prefix, request, data, ok, error)
        elif kind == "device/interview":                       # v2.22.0
            self._report_interview(prefix, request, data, ok, error)
        elif kind == "options":                                # v2.22.0
            self._report_options_reply(prefix, request, data, ok, error)
        elif kind in REPORTING_KINDS:                          # v2.24.0
            self._report_reporting_reply(prefix, request, data, ok, error)
        elif kind == "device/options":                         # v2.25.0
            self._report_device_option(prefix, request, data, ok, error)
        elif kind == "device/configure":
            name = request.get("name", "The device")
            if ok and request.get("held_reporting"):
                # v2.24.0: this device's reporting figures are held.
                log(f"{name}: zigbee2mqtt has set it up again, which puts its "
                    f"reporting back to the default. This device holds reporting "
                    f"settings: run Re-apply Reporting to send them again, unless "
                    f"\"Put held reporting back by itself\" is ticked in Configure.")
            elif ok:
                # Setting a device up again puts its reporting back to
                # zigbee2mqtt's defaults (finding 159, design point 7).
                log(f"{name}: zigbee2mqtt has set it up again. Any reporting "
                    f"you set by hand in zigbee2mqtt has gone back to the "
                    f"default, so set it again if you changed it.")
            else:
                log(f"{name}: zigbee2mqtt could not set it up again: {error}. "
                    f"A battery device has to be awake: press its button or "
                    f"set off its sensor, then try again.", level="WARNING")

    def _check_bridge_requests(self):
        """Say so, once, when zigbee2mqtt never answered."""
        if not self._bridge_requests:
            return
        now = time.time()
        for transaction, request in list(self._bridge_requests.items()):
            kind = request["kind"]
            if now - request["sent"] < REPLY_WAIT.get(kind, 120):
                continue
            self._bridge_requests.pop(transaction, None)
            setting_reporting = (f"the request to set reporting on "
                                 f"{request.get('name', 'the device')}")
            what = {"backup": "the backup",
                    "device/reporting/configure": setting_reporting,
                    "device/configure_reporting": setting_reporting,
                    "coordinator_check": "the check for missing routers",
                    "restart": "the restart",
                    "device/configure": f"setting up {request.get('name', 'the device')} again",
                    "networkmap": "the network map",
                    "permit_join": ("the request to open pairing"
                                    if request.get("seconds") else
                                    "the request to close pairing"),
                    "device/interview": f"the request to interview {request.get('name', 'the device')} again",
                    "device/options": f"the request to change an option of {request.get('name', 'the device')}",
                    "options": ("the request to put its log level back"
                                if request.get("purpose") == "restore" else
                                "the request to change its log level"),
                    }.get(kind, kind)
            said = (f"zigbee2mqtt on '{request['prefix']}' did not answer {what}. "
                    f"Check it is running, then try again.")
            job = request.get("reporting") if kind in REPORTING_KINDS else None
            if isinstance(job, dict) and job.get("auto"):
                # v2.24.1: a send the plugin made by itself says this once,
                # then in the plugin's own log, as its other failures do
                # (audit F4, N5).
                self._say_reporting_failure(job["dev_id"], True, said)
            else:
                log(said, level="WARNING")
            if kind in REPORTING_KINDS:
                # v2.24.0: the next request waits on this one, so let it go.
                self._reporting_no_reply(request)

    def _report_permit_join(self, prefix, request, data, ok, error):
        """Say what zigbee2mqtt did with a pairing request (finding 100)."""
        asked = request.get("seconds", 0)
        if not ok:
            what = "open" if asked else "close"
            log(f"zigbee2mqtt on '{self._bridge_label(prefix)}' refused to {what} pairing: {error}",
                level="WARNING")
            return
        granted = data.get("time") if isinstance(data, dict) else None
        if isinstance(granted, bool) or not isinstance(granted, int):
            granted = asked       # zigbee2mqtt echoes the time; if not, ours
        via = request.get("router")
        through = f" through {via}" if via else ""
        if granted > 0:
            log(f"zigbee2mqtt on '{self._bridge_label(prefix)}' is open for pairing{through} for "
                f"{granted} seconds. New devices can join now.")
        else:
            log(f"zigbee2mqtt on '{self._bridge_label(prefix)}' has closed pairing.")

    # ── Backup ───────────────────────────────────────────────────────────────

    def _backup_folder(self):
        # Beside the versioned Indigo folder, so it survives an Indigo upgrade
        # and is not under Web Assets, which is served to anyone.
        default = os.path.join(os.path.dirname(indigo.server.getInstallFolderPath()),
                               "Zigbee2MQTT Backups")
        folder = str(self.pluginPrefs.get("backupFolder", "") or "").strip()
        if not folder:
            return default
        path = os.path.expanduser(folder)
        if not os.path.isabs(path) or "web assets" in path.lower():
            # The Configure window refuses both, but a value that reached the
            # settings some other way is not trusted with the network key
            # (finding 158).
            log(f"The Backup Folder setting ({folder}) is not a full path, or is "
                f"under Web Assets, so the backup goes to {default} instead. "
                f"Change it in Configure.", level="WARNING")
            return default
        return path

    def _backup_keep(self):
        try:
            return max(1, int(self.pluginPrefs.get("backupKeep", BACKUP_KEEP_DEFAULT)))
        except (TypeError, ValueError):
            return BACKUP_KEEP_DEFAULT

    def _start_backups(self, prefixes):
        asked = [p for p in prefixes if self._bridge_request(p, "backup")]
        if asked:
            log(f"Asked zigbee2mqtt on {_join(repr(p) for p in asked)} for a backup. "
                f"It takes up to a minute, and the log says where it was saved.")
        return asked

    def menu_backup(self, valuesDict=None, typeId=None):
        prefixes = self._chosen_prefixes((valuesDict or {}).get("bridge"))
        if not prefixes:
            log("No zigbee2mqtt chosen to back up.", level="WARNING")
        else:
            self._start_backups(prefixes)
        return True

    def action_backup(self, action):
        prefixes = self._chosen_prefixes(action.props.get("bridge"))
        if not prefixes:
            log("Back Up zigbee2mqtt: the chosen bridge is no longer configured.",
                level="WARNING")
            return
        self._start_backups(prefixes)

    def _save_backup(self, prefix, data, ok, error):
        """Write a backup reply to the backup folder, then keep only the newest.

        zigbee2mqtt sends its whole data folder as a base64 zip, and that
        holds the network key and the broker password: the file is written
        readable by this user only, its contents are never logged, and the
        default folder is outside Web Assets.
        """
        if not ok:
            log(f"zigbee2mqtt on '{self._bridge_label(prefix)}' could not make a backup: {error}",
                level="WARNING")
            return
        try:
            raw = base64.b64decode(str(data.get("zip") or ""), validate=True)
            with zipfile.ZipFile(io.BytesIO(raw)) as archive:
                if not archive.namelist() or archive.testzip() is not None:
                    raise zipfile.BadZipFile("empty or damaged")
        except (binascii.Error, ValueError, zipfile.BadZipFile) as e:
            log(f"zigbee2mqtt on '{self._bridge_label(prefix)}' sent a backup that is not a usable "
                f"zip file ({e}), so nothing was saved.", level="ERROR")
            return
        folder = self._backup_folder()
        stamp = datetime.now(timezone.utc).strftime(BACKUP_STAMP) + "Z"
        path = os.path.join(folder, BACKUP_NAME.format(prefix=_safe(prefix), stamp=stamp))
        temp = path + ".part"
        try:
            os.makedirs(folder, mode=0o700, exist_ok=True)
            fd = os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            with os.fdopen(fd, "wb") as handle:
                handle.write(raw)
            os.chmod(temp, 0o600)
            os.replace(temp, path)
        except OSError as e:
            try:
                os.remove(temp)
            except OSError:
                pass
            log(f"Could not save the zigbee2mqtt backup for '{self._bridge_label(prefix)}' in "
                f"{folder}: {e}", level="ERROR")
            return
        removed = self._prune_backups(folder, prefix, keep_name=os.path.basename(path))
        size = max(1, round(len(raw) / 1024))
        tail = f", and removed {_plural(removed, 'older one')}" if removed else ""
        log(f"Saved a backup of zigbee2mqtt '{self._bridge_label(prefix)}' ({size} KB) to {path}{tail}.")
        self._update_coordinator(prefix, lastBackup=datetime.now().strftime("%Y-%m-%d %H:%M:%S"))

    def _prune_backups(self, folder, prefix, keep_name=None):
        """Delete this bridge's oldest backups beyond the number to keep.

        Only files named exactly as this plugin names them are touched. They
        are ordered by the time in the name, never by the name itself, and
        the one just saved (keep_name) is never deleted (finding 102). A
        backup of this bridge left half-written for over an hour goes too
        (finding 158).
        """
        head = r"^zigbee2mqtt-backup-" + re.escape(_safe(prefix)) + r"-"
        pattern = re.compile(head + r"(\d{4}-\d{2}-\d{2}-\d{6})(Z?)\.zip$")
        partial = re.compile(head + r"\d{4}-\d{2}-\d{2}-\d{6}Z?\.zip\.part$")
        try:
            names = os.listdir(folder)
        except OSError:
            return 0
        dated = []
        for name in names:
            found = pattern.match(name)
            if not found:
                continue
            when = _backup_time(found.group(1), found.group(2) == "Z")
            if when is not None:          # a name with no real date is left alone
                dated.append((when, name))
        dated.sort()
        removed = 0
        for _when, name in dated[:-self._backup_keep()]:
            if name == keep_name:
                continue
            try:
                os.remove(os.path.join(folder, name))
                removed += 1
            except OSError as e:
                log(f"Could not remove the old backup {name}: {e}", level="WARNING")
        now = time.time()
        for name in names:
            if not partial.match(name):
                continue
            full = os.path.join(folder, name)
            try:
                if now - os.path.getmtime(full) < BACKUP_PART_STALE:
                    continue      # perhaps still being written
                os.remove(full)
                log_activity(self, f"Removed {name}, a backup left half-written")
            except OSError as e:
                log(f"Could not remove the half-written backup {name}: {e}",
                    level="WARNING")
        return removed

    # ── Restart ──────────────────────────────────────────────────────────────

    def _one_bridge(self, value):
        """The single bridge a restart names. "All bridges" is never accepted:
        restarting every network at once is not a thing to do by accident."""
        if str(value or "").strip() == "all":
            return None
        prefixes = self._chosen_prefixes(value)
        return prefixes[0] if len(prefixes) == 1 else None

    def _restart_bridge(self, prefix):
        if self._bridge_request(prefix, "restart"):
            log(f"Asked zigbee2mqtt on '{self._bridge_label(prefix)}' to restart.")

    def menu_restart_bridge(self, valuesDict=None, typeId=None):
        prefix = self._one_bridge((valuesDict or {}).get("bridge"))
        if prefix is None:
            log("Choose one zigbee2mqtt to restart.", level="WARNING")
            return True
        self._restart_bridge(prefix)
        return True

    def action_restart_bridge(self, action):
        prefix = self._one_bridge(action.props.get("bridge"))
        if prefix is None:
            log("Restart zigbee2mqtt: choose one zigbee2mqtt that is still "
                "configured.", level="WARNING")
            return
        self._restart_bridge(prefix)

    # ── Missing routers ──────────────────────────────────────────────────────

    def _check_routers(self, prefixes):
        asked = [p for p in prefixes if self._bridge_request(p, "coordinator_check")]
        if asked:
            log(f"Asked zigbee2mqtt on {_join(repr(p) for p in asked)} to check for "
                f"missing routers. It can take a minute or two on a big network.")

    def menu_check_routers(self, valuesDict=None, typeId=None):
        prefixes = self._chosen_prefixes((valuesDict or {}).get("bridge"))
        if not prefixes:
            log("No zigbee2mqtt chosen to check.", level="WARNING")
        else:
            self._check_routers(prefixes)
        return True

    def action_check_routers(self, action):
        prefixes = self._chosen_prefixes(action.props.get("bridge"))
        if not prefixes:
            # As Back Up does: a scheduled check must not stop silently
            # after a topic prefix changes (finding 103).
            log("Check for Missing Routers: the chosen bridge is no longer "
                "configured.", level="WARNING")
            return
        self._check_routers(prefixes)

    def _report_routers(self, prefix, data, ok, error):
        """A router the coordinator remembers but cannot reach — usually a mains
        device unplugged or switched off at the wall."""
        if not ok:
            log(f"zigbee2mqtt on '{self._bridge_label(prefix)}' could not check for missing routers: "
                f"{error}", level="WARNING")
            return
        missing = [m for m in (data.get("missing_routers") or []) if isinstance(m, dict)]
        names = [str(m.get("friendly_name") or m.get("ieee_address") or "?") for m in missing]
        self._update_coordinator(prefix, missingRouters=len(names),
                                 missingRouterNames=", ".join(names))
        if not names:
            log(f"zigbee2mqtt on '{self._bridge_label(prefix)}': no missing routers. Every router the "
                f"coordinator knows about is answering.")
            return
        verb = "is" if len(names) == 1 else "are"
        log(f"zigbee2mqtt on '{self._bridge_label(prefix)}': {_plural(len(names), 'router')} {verb} "
            f"missing — {_join(names)}. A router is a mains-powered device; one "
            f"that is switched off or unplugged leaves the devices that relied "
            f"on it to find another way.", level="WARNING")

    # ── Setting a device up again ────────────────────────────────────────────

    def _reconfigure_device(self, dev):
        ieee = (dev.ownerProps.get("ieee_address") or "").strip()
        if dev.deviceTypeId == "z2mCoordinator" or is_secondary(dev) or not ieee:
            log(f"{dev.name} is not a Zigbee device zigbee2mqtt can set up again.",
                level="WARNING")
            return
        prefix = self._device_prefix(dev)
        if self._bridge_request(prefix, "device/configure", {"id": ieee}, name=dev.name,
                                held_reporting=bool(dev.pluginProps.get("z2mrep_held"))):
            log(f"{dev.name}: asked zigbee2mqtt to set it up again.")

    def action_reconfigure_device(self, action, dev=None, callerWaitingForResult=None):
        if dev is None:
            try:
                dev = indigo.devices[action.deviceId]
            except (KeyError, AttributeError):
                log("Set Up Device Again: no device given.", level="WARNING")
                return
        self._reconfigure_device(dev)

    def menu_reconfigure_device(self, valuesDict=None, typeId=None):
        chosen = str((valuesDict or {}).get("targetDevice") or "").strip()
        try:
            dev = indigo.devices[int(chosen)]
        except (KeyError, TypeError, ValueError):
            log("No device chosen to set up again.", level="WARNING")
            return True
        self._reconfigure_device(dev)
        return True

    # ── Button Pressed trigger ───────────────────────────────────────────────

    def _device_action_values(self, dev):
        """The `action` values zigbee2mqtt says this device sends, in order."""
        ieee = (dev.ownerProps.get("ieee_address") or "").strip()
        entry = self.bridge_devices.get(ieee) if ieee else None
        values = []

        def walk(items):
            for feature in items or []:
                if feature.get("features"):
                    walk(feature["features"])
                    continue
                if feature.get("property") == "action" and feature.get("type") == "enum":
                    for value in feature.get("values") or []:
                        if str(value) not in values:
                            values.append(str(value))

        walk((((entry or {}).get("definition") or {}).get("exposes")) or [])
        return values

    def list_action_devices(self, filter="", valuesDict=None, typeId="", targetId=0):
        rows = [(str(d.id), d.name) for d in indigo.devices.iter(self.pluginId)
                if d.deviceTypeId != "z2mCoordinator" and not is_secondary(d)
                and (d.deviceTypeId == "z2mButton" or self._device_action_values(d))]
        return sorted(rows, key=lambda r: r[1].lower()) or [("none", "-- no buttons --")]

    def list_device_actions(self, filter="", valuesDict=None, typeId="", targetId=0):
        rows = [(ANY_PRESS, "Any press")]
        try:
            dev = indigo.devices[int((valuesDict or {}).get("deviceId") or 0)]
        except (KeyError, TypeError, ValueError):
            return rows
        return rows + [(v, v.replace("_", " ")) for v in self._device_action_values(dev)]

    def validateEventConfigUi(self, valuesDict, typeId, eventId):
        errors = indigo.Dict()
        if typeId == "buttonPressed":
            try:
                indigo.devices[int(valuesDict.get("deviceId") or 0)]
            except (KeyError, TypeError, ValueError):
                errors["deviceId"] = "Choose the device whose presses this watches."
        else:
            # The bridge choice of the bridge events and the bridge and
            # device choices of the device events (v2.21.0, v2.22.0).
            self._validate_event_filters(valuesDict, typeId, errors)
        return (len(errors) == 0), valuesDict, errors

    def button_device_chosen(self, valuesDict=None, typeId="", targetId=0):
        """Picking a device reloads the list of its presses."""
        return valuesDict

    def _fire_button_event(self, dev, action):
        """Run every Button Pressed trigger watching this device and press.

        Fires on EVERY press, including the same press twice in a row, which
        a trigger on a state change cannot see. A retained message replayed
        when the plugin reconnects is not a press and fires nothing.
        """
        if self._current_retained:
            return
        with self.maps_lock:
            triggers = list(self.event_triggers.values())
        for trigger in triggers:
            if trigger.pluginTypeId != "buttonPressed":
                continue
            props = trigger.pluginProps
            try:
                if int(props.get("deviceId") or 0) != dev.id:
                    continue
            except (TypeError, ValueError):
                continue
            wanted = str(props.get("action") or ANY_PRESS)
            if wanted not in (ANY_PRESS, action):
                continue
            try:
                indigo.trigger.execute(trigger)
            except Exception as e:
                self.exception_handler(e, log_failing_statement=True,
                                       context=f"Button Pressed trigger '{trigger.name}'")

    # ── Offline devices per bridge ───────────────────────────────────────────

    def _note_availability(self, dev, prefix, online, replayed=False):
        """Keep each bridge's set of offline devices, and say when it changes.

        A group is not a device: zigbee2mqtt calls it offline only when every
        member is, and those members are already counted.

        The sets are shared with Indigo's callback thread (deviceStopComm), so
        every touch holds maps_lock; the coordinator write and the trigger run
        after it is let go (deep review 07-12-2026, findings 63 and 157).
        """
        if dev.deviceTypeId in ("z2mGroupLight", "z2mGroupRelay"):
            return
        with self.maps_lock:
            offline = self._offline_by_prefix.setdefault(prefix, set())
            before  = len(offline)
            if online:
                offline.discard(dev.id)
            else:
                offline.add(dev.id)
            changed = len(offline) != before
        if changed:
            self._publish_offline_count(prefix)
            # A retained message, or a cached verdict replayed at device start
            # (v2.20.1), is not news.
            if not self._current_retained and not replayed:
                self._fire_event("offlineCountChanged", prefix, dev.name)

    def _forget_offline(self, dev):
        """A device that has stopped (disabled, deleted) no longer counts."""
        changed = []
        with self.maps_lock:
            for prefix, offline in self._offline_by_prefix.items():
                if dev.id in offline:
                    offline.discard(dev.id)
                    changed.append(prefix)
        for prefix in changed:
            self._publish_offline_count(prefix)

    def _publish_offline_count(self, prefix):
        with self.maps_lock:
            dev_ids = sorted(self._offline_by_prefix.get(prefix, ()))
        names = []
        for dev_id in dev_ids:
            try:
                names.append(indigo.devices[dev_id].name)
            except KeyError:
                continue
        names.sort(key=str.lower)
        self._update_coordinator(prefix, offlineDevices=len(names),
                                 offlineDeviceNames=", ".join(names))
