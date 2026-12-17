#! /usr/bin/env python
# -*- coding: utf-8 -*-
# Filename:    z2m_ota.py
# Description: Firmware updates — surfacing what zigbee2mqtt already knows about
#              each device's firmware, asking it to check, and starting an
#              update when the user explicitly asks for one.
#
#              NOTHING HERE UPDATES A DEVICE ON ITS OWN, and that is deliberate.
#              A Zigbee OTA takes many minutes, runs over a battery-powered
#              radio link, and a failed one can leave a device unusable. It is
#              a decision for a person who knows the device is reachable and
#              can afford it to be busy — never a side effect of a poll.
# Author:      CliveS & Claude Opus 5; Claude Fable 5.2 (1.1)
# Date:        17-12-2026
# Version:     1.1

import re
import time

import z2m_helpers
from z2m_replace_marks import is_replaced
from z2m_secondary import is_secondary

try:
    import indigo  # noqa: F401  — injected by the plugin host at runtime
except ImportError:
    indigo = None


def log(*args, **kwargs):
    return z2m_helpers.log(*args, **kwargs)


def log_activity(*args, **kwargs):
    return z2m_helpers.log_activity(*args, **kwargs)


# zigbee2mqtt publishes an `update` object inside the device's own state topic:
#   {"update": {"state": "idle"|"available"|"updating",
#               "installed_version": N, "latest_version": N,
#               "progress": N, "remaining": N,
#               "latest_release_notes": "...", "latest_source": "..."}}
#
# `update_available` is a separate top-level field that z2m 2.x leaves as null —
# measured on this estate — so `update.state` is the authoritative signal and
# the old field is deliberately ignored.
STATE_IDLE      = "idle"
STATE_AVAILABLE = "available"
STATE_UPDATING  = "updating"
# v2.16.0: zigbee2mqtt 2.14.2 otaUpdate.ts. A scheduled update installs the
# next time the DEVICE asks for one (queryNextImageRequest) — the safe route
# for a battery device, which is asleep when "update now" is sent. A failed
# scheduled attempt goes back to "scheduled" and is tried again.
STATE_SCHEDULED = "scheduled"
WHEN_NOW  = "now"
WHEN_NEXT = "next"
# The default for a new action or the menu (deep review 07-12-2026, finding
# 155, design point 19): now for a device zigbee2mqtt says runs on mains, the
# next time it asks for anything else, which a sleeping battery device needs.
# An action saved before this has "now" or "next" stored and keeps it.
WHEN_AUTO = "auto"
RELEASE_NOTES_SHOWN = 300     # characters of release notes put in the log

# A request zigbee2mqtt has not yet acted on is not sent again for this long
# (finding 91): a repeat in that window is refused by zigbee2mqtt as "already
# in progress", which used to read as a failed update. A change in the
# device's Firmware State, or a refusal, ends the wait at once.
OTA_REQUEST_HOLD = 10 * 60
# A stop that was asked for marks the end of the update it was asked about,
# and no later one (finding 92).
OTA_ABORT_HOLD = 15 * 60



# The picker's value when nothing is waiting (v2.20.6; it was "", which Indigo refuses).
NO_UPDATES = "none"


def _versions_unknown(installed, latest):
    """True when neither version is known: z2m sends None, a state not yet
    written reads ""."""
    return all(v is None or str(v).strip() in ("", "None") for v in (installed, latest))


class OtaMixin:
    """Firmware update reporting and explicit, user-driven updates."""

    # dev id (or name) -> when completion was last announced, so the two
    # routes that both notice an update ending cannot say so twice.
    _update_announced = {}

    # ── Reading what z2m already tells us ────────────────────────────────────

    def _process_update_object(self, dev, update):
        """Turn a device's `update` object into states, and raise the event.

        Version numbers are opaque integers chosen by the manufacturer, so
        `installed != latest` is NOT a reliable "update available" test — some
        devices report a latest that equals installed while still saying idle,
        and others number their builds in ways that do not compare. z2m has
        already done this work, so trust `state` and use the versions for
        display only.
        """
        if not isinstance(update, dict):
            return
        state = str(update.get("state") or "").strip().lower()
        if not state:
            return

        previous = dev.states.get("updateState")
        was_waiting = str(dev.states.get("updateAvailable", "")).lower() == "true"
        if state != previous:
            # The device has moved on from whatever was asked, so a new
            # request is not a repeat (finding 91).
            self._ota_requested.pop(dev.id, None)
        notes = str(update.get("latest_release_notes") or "").strip()
        if notes:
            self._release_notes[dev.id] = notes
        # A device that reports no version cannot take an update from
        # zigbee2mqtt (v2.20.6), so nothing is waiting for it, whatever its
        # state says (finding 93).
        unknown = _versions_unknown(update.get("installed_version"),
                                    update.get("latest_version"))
        updates = [
            ("updateState", state),
            ("updateAvailable",
             state in (STATE_AVAILABLE, STATE_SCHEDULED) and not unknown),
        ]
        for key, prop in (("updateInstalledVersion", "installed_version"),
                          ("updateLatestVersion", "latest_version")):
            value = update.get(prop)
            if value is not None:
                updates.append((key, str(value)))
        if state == STATE_UPDATING:
            progress = update.get("progress")
            if progress is not None:
                try:
                    updates.append(("updateProgress", float(progress)))
                except (TypeError, ValueError):
                    pass
        self._apply_updates(dev, updates)

        # Fire on the RISING EDGE only. This object rides along with ordinary
        # state payloads, so a device with an update pending republishes
        # "available" every few minutes — firing each time would turn one
        # pending update into a trigger storm. Coming back to "available"
        # from a stopped or failed update is not news either (v2.16.0).
        # A device that reports no version at all (installed and latest both
        # missing) cannot take an update from z2m: on 10-Oct-2026 a sensor with
        # no OTA cluster said "available (installed None, latest None)" after a
        # re-interview, and the update then failed (v2.20.6). Say nothing,
        # and keep Firmware Update Available clear, so the versions arriving
        # later are news (finding 93).
        if (state == STATE_AVAILABLE and not unknown
                and not (previous == STATE_AVAILABLE and was_waiting)
                and previous not in (STATE_UPDATING, STATE_SCHEDULED)):
            log(f"{dev.name}: a firmware update is available "
                f"(installed {update.get('installed_version')}, "
                f"latest {update.get('latest_version')})")
            if notes:
                short = " ".join(notes.split())
                if len(short) > RELEASE_NOTES_SHOWN:
                    short = short[:RELEASE_NOTES_SHOWN].rstrip() + "..."
                log(f"{dev.name}: release notes: {short}")
            ieee, fname = self._event_identity(dev)
            self._fire_event("otaUpdateAvailable", self._device_prefix(dev), dev.name,
                             ieee=ieee, fname=fname)

        if previous == STATE_SCHEDULED and state == STATE_UPDATING:
            log(f"{dev.name}: the scheduled firmware update has started. The "
                f"device asked for it, so it is awake and listening.")

        # Leaving `updating` is how an update ENDS, and the device itself is the
        # one saying so — which makes this more reliable than the bridge's reply,
        # since that can be missed while the device reboots into its new image.
        #
        # Note that progress reaching 100 is NOT the end: that only means the
        # image has transferred. The device then writes it and restarts, and it
        # is the state leaving `updating` that says it came back.
        if previous == STATE_UPDATING and state != STATE_UPDATING:
            now_version = update.get("installed_version")
            asked = self._ota_aborting.pop(dev.id, None)
            if (asked is not None and state != STATE_IDLE
                    and time.monotonic() - asked < OTA_ABORT_HOLD):
                # We asked for it to stop: a stop, not a failure (v2.16.0).
                # Reaching idle means it finished before the stop arrived, so
                # that is still a finished update, and a stop asked for long
                # ago says nothing about this one (finding 92).
                log(f"{dev.name}: firmware update stopped, as asked. The device "
                    f"is still on version {now_version if now_version is not None else 'unknown'}.")
                return
            if state == STATE_SCHEDULED:
                # A scheduled update that failed goes back on the schedule and
                # is tried again — the update is not over (v2.16.0).
                log(f"{dev.name}: the firmware update did not finish this time. "
                    f"zigbee2mqtt will try again the next time the device asks.",
                    level="WARNING")
                return
            if state == STATE_IDLE:
                self._announce_update_finished(
                    dev.name, self._format_firmware_version(now_version),
                    dev_id=dev.id)
                ieee, fname = self._event_identity(dev)
                self._fire_event("otaUpdateFinished", self._device_prefix(dev),
                                 dev.name, ieee=ieee, fname=fname)
            else:
                # Back to `available` means the device is still on the old
                # image: the update did not take.
                log(f"{dev.name}: firmware update did not complete — the device "
                    f"is still on version {now_version if now_version is not None else 'unknown'}",
                    level="WARNING")
                self._announce_update_failed(self._device_prefix(dev), dev.name,
                                             dev_id=dev.id)

    # ── Asking zigbee2mqtt to look ───────────────────────────────────────────

    def _ota_supported(self, dev):
        """True only when zigbee2mqtt says this device's definition supports OTA."""
        ieee = (dev.ownerProps.get("ieee_address") or "").strip()
        entry = self.bridge_devices.get(ieee) if ieee else None
        definition = (entry or {}).get("definition") or {}
        return bool(definition.get("supports_ota"))

    def check_firmware_updates(self, valuesDict=None, typeId=None):
        """Menu: ask each bridge to check every OTA-capable device it owns.

        Checking is read-only — it asks the device what version it holds and
        compares against the online index. It does not install anything.
        """
        checked = skipped = 0
        for dev in indigo.devices.iter(self.pluginId):
            # A secondary carries its parent's address: counting it would ask
            # the same radio twice and list it twice (2.11.0). So does a copy
            # that Replace a Device retired: it keeps the radio's address
            # while the kept device holds it too (2.27.1).
            if (dev.deviceTypeId == "z2mCoordinator" or is_secondary(dev)
                    or is_replaced(dev)):
                continue
            ieee = (dev.ownerProps.get("ieee_address") or "").strip()
            if not ieee:
                continue
            if not self._ota_supported(dev):
                skipped += 1
                continue
            prefix = self._device_prefix(dev)
            if self._publish(f"{prefix}/bridge/request/device/ota_update/check",
                             {"id": ieee}):
                checked += 1
        if not checked:
            log(f"No firmware checks sent — {skipped} device(s) do not support "
                f"over-the-air updates and none that do were reachable.",
                level="WARNING")
            return
        log(f"Asked zigbee2mqtt to check {checked} device(s) for firmware "
            f"updates ({skipped} do not support it). Replies arrive over the "
            f"next few minutes and land on each device's update states — "
            f"battery devices answer only when they next wake.")

    def report_firmware_status(self, valuesDict=None, typeId=None):
        """Menu: what the plugin currently knows about each device's firmware."""
        rows = []
        for dev in indigo.devices.iter(self.pluginId):
            # A secondary or a copy retired by Replace a Device carries a
            # radio's address that another device holds too (2.11.0, 2.27.1).
            if (dev.deviceTypeId == "z2mCoordinator" or is_secondary(dev)
                    or is_replaced(dev)):
                continue
            if not self._ota_supported(dev):
                continue
            state = dev.states.get("updateState") or "unknown"
            if state == STATE_AVAILABLE and not self._update_waiting(dev):
                # Nothing it can take (finding 93): the picker leaves it out
                # and the action refuses it, so the report must not offer it.
                state = "no firmware version reported, so it cannot be updated"
            rows.append((state, dev.name,
                         dev.states.get("updateInstalledVersion") or "?",
                         dev.states.get("updateLatestVersion") or "?",
                         self._release_notes.get(dev.id, "")))
        if not rows:
            log("No devices report over-the-air update support.", level="WARNING")
            return
        pending = [r for r in rows if r[0] == STATE_AVAILABLE]
        scheduled = [r for r in rows if r[0] == STATE_SCHEDULED]
        log(f"Firmware: {len(rows)} device(s) support updates, "
            f"{len(pending)} with one available, {len(scheduled)} scheduled")
        for state, name, installed, latest, notes in sorted(rows):
            level = "WARNING" if state == STATE_AVAILABLE else "INFO"
            log(f"  {name}: {state} (installed {installed}, latest {latest})",
                level=level)
            if notes and state in (STATE_AVAILABLE, STATE_SCHEDULED):
                short = " ".join(notes.split())
                if len(short) > RELEASE_NOTES_SHOWN:
                    short = short[:RELEASE_NOTES_SHOWN].rstrip() + "..."
                log(f"    release notes: {short}")
        if not pending:
            return
        log("  To install one: Plugins -> Zigbee2MQTT Bridge -> Update Device "
            "Firmware... and pick it from the list. Do it when the device can "
            "be busy for a few minutes, as an interrupted update can leave it "
            "unusable. A battery device installs it the next time it asks, "
            "unless you choose otherwise.")

    # ── Starting an update, only ever on request ─────────────────────────────

    def action_update_firmware(self, action, dev=None, callerWaitingForResult=None):
        """Action: start an OTA update for one device (for use in a trigger,
        schedule or action group). The menu item below is the easier route for
        a one-off; both go through the same guards."""
        if dev is None:
            log("Update Device Firmware: no device given", level="ERROR")
            return
        # An action saved before 2.16.0 has no "when", and it always meant now.
        self._start_firmware_update(dev, when=action.props.get("when", WHEN_NOW))

    def list_devices_with_updates(self, filter="", valuesDict=None, typeId="",
                                  targetId=0):
        """Devices with an update genuinely waiting, for the menu picker.

        Only `available` devices are listed. Offering the whole estate and
        refusing most of it afterwards would be a worse dialog than one that
        simply shows what can be done.
        """
        rows = []
        for dev in indigo.devices.iter(self.pluginId):
            if is_replaced(dev):
                continue        # a retired copy: its radio is the kept device's
            if dev.states.get("updateState") != STATE_AVAILABLE:
                continue
            if not self._update_waiting(dev):
                continue        # nothing it can take: see _process_update_object
            installed = dev.states.get("updateInstalledVersion") or "?"
            latest    = dev.states.get("updateLatestVersion") or "?"
            rows.append((str(dev.id), f"{dev.name}  ({installed} -> {latest})"))
        if not rows:
            # A menu with no options looks broken. Say why it is empty, and the
            # callback refuses this value. Not "": Indigo refuses an empty id
            # from a dynamic list and logs "illegal ID string" (v2.20.6).
            return [(NO_UPDATES, "-- no updates waiting --")]
        return sorted(rows, key=lambda r: r[1])

    def menu_update_firmware(self, valuesDict=None, typeId=None):
        """Menu: pick a device with an update waiting and start it.

        Menu ConfigUIs are never validated by Indigo — the validation stubs are
        commented out in plugin_base.py — so everything is checked here rather
        than relying on the dialog to have done it.
        """
        chosen = str((valuesDict or {}).get("targetDevice") or "").strip()
        if not chosen or chosen == NO_UPDATES:
            log("No device chosen — nothing to update.", level="WARNING")
            return True
        try:
            dev = indigo.devices[int(chosen)]
        except (ValueError, KeyError):
            log(f"Could not find the chosen device ({chosen!r}).", level="ERROR")
            return True
        self._start_firmware_update(dev, when=(valuesDict or {}).get("when", WHEN_AUTO))
        return True

    # ── Cancelling (v2.16.0) ─────────────────────────────────────────────────

    def _cancel_firmware_update(self, dev):
        """Unschedule a scheduled update, or stop one that is running."""
        ieee = (dev.ownerProps.get("ieee_address") or "").strip()
        state = dev.states.get("updateState")
        prefix = self._device_prefix(dev)
        if not ieee or state not in (STATE_SCHEDULED, STATE_UPDATING):
            log(f"{dev.name}: no firmware update is scheduled or running — "
                f"nothing to cancel.", level="WARNING")
            return
        if state == STATE_SCHEDULED:
            if self._publish(f"{prefix}/bridge/request/device/ota_update/unschedule",
                             {"id": ieee, "transaction": ieee}):
                log(f"{dev.name}: asked zigbee2mqtt to cancel the scheduled "
                    f"firmware update.")
            return
        # Marked before it is sent, so a reply handled at once finds it, and
        # unmarked if it is not sent (finding 156).
        self._ota_aborting[dev.id] = time.monotonic()
        if self._publish(f"{prefix}/bridge/request/device/ota_update/update/abort",
                         {"id": ieee, "transaction": ieee}):
            log(f"{dev.name}: asked zigbee2mqtt to stop the firmware update. The "
                f"device stays on its old firmware.")
        else:
            self._ota_aborting.pop(dev.id, None)

    def action_cancel_firmware(self, action, dev=None, callerWaitingForResult=None):
        if dev is None:
            log("Cancel Device Firmware Update: no device given", level="ERROR")
            return
        self._cancel_firmware_update(dev)

    def list_devices_updating_or_scheduled(self, filter="", valuesDict=None,
                                           typeId="", targetId=0):
        rows = []
        for dev in indigo.devices.iter(self.pluginId):
            state = dev.states.get("updateState")
            if state in (STATE_SCHEDULED, STATE_UPDATING):
                what = "scheduled" if state == STATE_SCHEDULED else "installing now"
                rows.append((str(dev.id), f"{dev.name}  ({what})"))
        if not rows:
            return [("none", "-- nothing scheduled or installing --")]
        return sorted(rows, key=lambda r: r[1])

    def menu_cancel_firmware(self, valuesDict=None, typeId=None):
        chosen = str((valuesDict or {}).get("targetDevice") or "").strip()
        try:
            dev = indigo.devices[int(chosen)]
        except (TypeError, ValueError, KeyError):
            log("No device chosen — nothing cancelled.", level="WARNING")
            return True
        self._cancel_firmware_update(dev)
        return True

    def _start_firmware_update(self, dev, when=WHEN_NOW):
        """The one guarded path to starting an update, shared by both routes.

        when=WHEN_NEXT schedules it instead: zigbee2mqtt installs it the next
        time the device asks for an update (v2.16.0).

        Guarded rather than trusting the caller: an update fired at a device
        that cannot take one is the expensive mistake here.
        """
        ieee = (dev.ownerProps.get("ieee_address") or "").strip()
        if not ieee:
            log(f"{dev.name}: no IEEE address stored — cannot start a firmware "
                f"update", level="ERROR")
            return
        if not self._ota_supported(dev):
            log(f"{dev.name}: zigbee2mqtt reports this device does not support "
                f"over-the-air updates — nothing sent", level="ERROR")
            return
        state = dev.states.get("updateState")
        if state == STATE_UPDATING:
            log(f"{dev.name}: an update is already running — leaving it alone",
                level="WARNING")
            return
        if state == STATE_SCHEDULED:
            log(f"{dev.name}: an update is already scheduled — it installs the "
                f"next time the device asks. Cancel it first to change that.",
                level="WARNING")
            return
        if state != STATE_AVAILABLE:
            log(f"{dev.name}: no update is available (state is {state or 'unknown'}). "
                f"Run Check for Firmware Updates first.", level="WARNING")
            return
        if not self._update_waiting(dev):
            # The 2.20.6 picker rule, for the action as well (findings 93, 129).
            log(f"{dev.name}: zigbee2mqtt reports no firmware version for this "
                f"device, so it cannot take an update and nothing was sent.",
                level="WARNING")
            return
        asked = self._ota_requested.get(dev.id)
        if asked is not None and time.monotonic() - asked < OTA_REQUEST_HOLD:
            minutes = max(1, round((time.monotonic() - asked) / 60))
            log(f"{dev.name}: a firmware update was already asked for {minutes} "
                f"minute{'s' if minutes != 1 else ''} ago and zigbee2mqtt has not "
                f"started it yet, so this request was not sent. Watch the "
                f"device's Firmware State, or try again in ten minutes.",
                level="WARNING")
            return
        # A stop asked for earlier belongs to an earlier update (finding 92).
        self._ota_aborting.pop(dev.id, None)
        when, why = self._when_to_install(dev, when)
        prefix = self._device_prefix(dev)
        # The hold is set before the request is sent, so a reply handled at
        # once (a refusal lifts it) finds it, and lifted if nothing was sent
        # (finding 156).
        self._ota_requested[dev.id] = time.monotonic()
        if when == WHEN_NEXT:
            if self._publish(f"{prefix}/bridge/request/device/ota_update/schedule",
                             {"id": ieee, "transaction": ieee}):
                log(f"{dev.name}: asked zigbee2mqtt to install the firmware update "
                    f"the next time the device asks for one.{why}")
            else:
                self._ota_requested.pop(dev.id, None)
            return
        # The transaction comes back on the reply, including an error reply,
        # whose data is otherwise empty — it is how the failure is tied back
        # to this device (2.11.0).
        if self._publish(f"{prefix}/bridge/request/device/ota_update/update",
                         {"id": ieee, "transaction": ieee}):
            log(f"{dev.name}: firmware update started. It can take several "
                f"minutes and the device will be unresponsive meanwhile, so do "
                f"not power it off. Watch its Update Progress state.{why}")
        else:
            self._ota_requested.pop(dev.id, None)

    @staticmethod
    def _update_waiting(dev):
        """False for a device that reports neither firmware version, which
        cannot take an update from zigbee2mqtt (v2.20.6, findings 93, 129)."""
        return not _versions_unknown(dev.states.get("updateInstalledVersion"),
                                     dev.states.get("updateLatestVersion"))

    def _when_to_install(self, dev, when):
        """(now or next, a sentence saying why) for the Install choice.

        "auto" installs now only on a device zigbee2mqtt says runs on mains.
        A battery device is asleep when "now" is sent, so it fails, and one
        whose power source is not known is treated the same way: scheduling
        only means waiting until it asks (finding 155, design point 19).
        """
        when = str(when or WHEN_NOW).strip().lower()
        if when == WHEN_NEXT:
            return WHEN_NEXT, ""
        if when != WHEN_AUTO:
            return WHEN_NOW, ""
        if self._is_mains_powered(dev.ownerProps):
            return WHEN_NOW, " It runs on mains, so it installs now."
        return WHEN_NEXT, (" It runs on a battery, or zigbee2mqtt has not said, "
                           "so it waits until the device is awake.")

    @staticmethod
    def _format_firmware_version(value):
        """Render a firmware version readably, whatever shape it arrives in.

        zigbee2mqtt sends the `to` field of an update reply as a DICT —
        {'date_code': '20260514', 'file_version': 16788992,
         'software_build_id': '1.163.1'} — and printing that raw put a Python
        dict in the middle of a sentence in the event log. The build id is the
        part a person recognises ("1.163.1"); the file version is the opaque
        integer the rest of the plugin compares on.
        """
        if value is None:
            return ""
        if not isinstance(value, dict):
            return str(value)
        build = value.get("software_build_id")
        file_version = value.get("file_version")
        date_code = str(value.get("date_code") or "")
        parts = []
        if build:
            parts.append(str(build))
        if file_version is not None:
            parts.append(f"build {file_version}" if build else str(file_version))
        if len(date_code) == 8 and date_code.isdigit():
            months = ("Jan", "Feb", "Mar", "Apr", "May", "Jun",
                      "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")
            try:
                parts.append(f"{int(date_code[6:8])} "
                             f"{months[int(date_code[4:6]) - 1]} {date_code[0:4]}")
            except (ValueError, IndexError):
                pass
        return f"{parts[0]} ({', '.join(parts[1:])})" if len(parts) > 1 else \
            (parts[0] if parts else "")

    def _announce_update_finished(self, name, version_text, dev_id=None):
        """Say an update finished — ONCE.

        Both routes reach this: the bridge's reply, which carries the readable
        version, and the device leaving `updating`, which is the reliable
        signal but knows only the opaque file version. They arrive seconds
        apart, so without this the log would carry two "finished" lines for one
        update, saying the same thing differently.

        First one through wins, which is the right way round: the reply usually
        lands first and has the better text, and if it never comes the state
        change still announces it.
        """
        key = dev_id if dev_id is not None else name
        now = time.time()
        last = self._update_announced.get(key, 0)
        self._update_announced[key] = now
        if now - last < 300:
            return False
        on_version = f" — now running {version_text}" if version_text else ""
        log(f"{name}: firmware update finished{on_version}")
        return True

    def _announce_update_failed(self, prefix, name, dev_id=None):
        """Fire otaUpdateFailed ONCE per failed update.

        zigbee2mqtt reports a failed transfer twice: the device's update state
        goes back to `available`, then the error reply to the request arrives.
        Both routes fired the event until 2.11.0, so every trigger on it ran
        twice, the second time for a device called "unknown". Keyed on the
        device id where known, the same way _announce_update_finished is.
        """
        key = dev_id if dev_id is not None else name
        now = time.time()
        last = self._ota_failed_at.get(key, 0)
        self._ota_failed_at[key] = now
        if now - last < 300:
            return False
        try:
            dev = indigo.devices[dev_id] if dev_id is not None else None
        except KeyError:
            dev = None
        ieee, fname = self._event_identity(dev)
        self._fire_event("otaUpdateFailed", prefix, name, ieee=ieee,
                         fname=fname if dev is not None else name)
        return True

    # ── Replies from zigbee2mqtt ─────────────────────────────────────────────

    # Ordinary outcomes of asking a Zigbee mesh about firmware, NOT faults.
    # A battery sensor spends nearly all its life asleep and simply will not
    # answer; some devices advertise OTA support they cannot actually perform;
    # and asking twice while one check is still running is harmless. Logging
    # these at ERROR turned a routine check across 19 devices into eight red
    # lines, which is how a log stops being worth reading.
    _EXPECTED_OTA_FAILURES = (
        "didn't respond",
        "did not respond",
        "no endpoint found",
        "already in progress",
        "timeout",
    )

    def _process_ota_response(self, action, payload, prefix):
        """Handle bridge/response/device/ota_update/{check,update}."""
        if not isinstance(payload, dict):
            return
        status = str(payload.get("status") or "").lower()
        data = payload.get("data") or {}

        # On an ERROR reply zigbee2mqtt sends `data: {}`, so there is no id.
        # It does hand back the transaction we sent (the ieee, for updates
        # started here), and its error text names the device by its
        # zigbee2mqtt name in quotes — try those in turn (2.11.0). Where none
        # of them identifies it, say nothing rather than invent a name.
        # The id can be an address or a name (an update started from
        # zigbee2mqtt's own page sends its name), and a transaction counts
        # only when it is the address of a device the plugin has: anyone's
        # reply lands on this topic, with their own transaction (finding 96).
        who = str(data.get("id") or "")
        name = who
        dev_id = None
        with self.maps_lock:
            if who:
                dev_id = self.ieee_map.get(who)
                if dev_id is None:
                    dev_id = self.friendly_name_map.get((prefix, who))
            if dev_id is None and status == "error":
                dev_id = self.ieee_map.get(str(payload.get("transaction") or ""))
        if dev_id is not None:
            try:
                name = indigo.devices[dev_id].name
            except KeyError:
                dev_id = None
        if dev_id is None and status == "error":
            named = re.search(r"'([^']+)'", str(payload.get("error") or ""))
            if named:
                with self.maps_lock:
                    dev_id = self.friendly_name_map.get((prefix, named.group(1)))
                if dev_id is not None:
                    try:
                        name = indigo.devices[dev_id].name
                    except KeyError:
                        dev_id = None

        if status == "error":
            reason = payload.get("error") or "no reason given"
            prefix_text = f"{name}: " if name else ""
            if (action in ("update", "schedule")
                    and "already in progress" in str(reason).lower()):
                # zigbee2mqtt refuses while it is checking OR updating the
                # device ("Update or check for update already in progress").
                # This request started nothing, so nothing has failed and no
                # event fires, but the hold is lifted so it can be asked again
                # (finding 91, P5 audit B2). A reply the plugin cannot tie to
                # one of its devices is someone else's request.
                if dev_id is None:
                    log_activity(self, f"zigbee2mqtt on '{self._bridge_label(prefix)}' refused a firmware "
                                       f"request because it is busy: {reason}")
                    return
                self._ota_requested.pop(dev_id, None)
                log(f"{name}: zigbee2mqtt is busy with this device, checking it "
                    f"for an update or already updating it, so it did not start "
                    f"this request. Try again in a few minutes.")
                return
            # The demotion applies to a CHECK only. Asking a sleeping sensor
            # whether it has an update and getting no answer is routine; an
            # UPDATE you deliberately started failing is not, whatever the
            # reason given.
            expected = action == "check" and any(
                token in str(reason).lower() for token in self._EXPECTED_OTA_FAILURES)
            what = {"schedule": "scheduling the update",
                    "unschedule": "cancelling the scheduled update",
                    "update/abort": "stopping the update"}.get(action, f"firmware {action}")
            log(f"{prefix_text}{what} did not complete: {reason}",
                level="INFO" if expected else "ERROR")
            if dev_id is not None:
                if action in ("update", "schedule"):
                    # Refused, so asking again is not a repeat (finding 91).
                    self._ota_requested.pop(dev_id, None)
                if action == "update/abort":
                    self._ota_aborting.pop(dev_id, None)
                if action == "update":
                    # Only for a device the reply is tied to: an update the
                    # plugin cannot place is told by its state, if it is ours
                    # (finding 96).
                    self._announce_update_failed(prefix, name, dev_id=dev_id)
            return
        if action == "schedule":
            log(f"{name or 'The device'}: firmware update scheduled. It installs "
                f"the next time the device asks for one — for a battery device "
                f"that can be hours away.")
            return
        if action == "unschedule":
            log(f"{name or 'The device'}: the scheduled firmware update is cancelled.")
            return
        if action == "update/abort":
            return            # the state change says it stopped
        if action == "check":
            # zigbee2mqtt 2.x spells it update_available; the camelCase form
            # read here until 2.11.0 never arrives, so every check said only
            # "completed".
            updated = data.get("update_available", data.get("updateAvailable"))
            if updated is None:
                log(f"{name}: firmware check completed")
            else:
                log(f"{name}: firmware check completed — "
                    f"{'an update is available' if updated else 'already current'}")
        elif action == "update":
            # Keyed on the device id, the SAME key the state-change route
            # uses. Keying one on the id and the other on the name meant the
            # two never matched and both spoke — which is the whole thing this
            # was meant to prevent.
            self._announce_update_finished(
                name or "A device", self._format_firmware_version(data.get("to")),
                dev_id=dev_id)
