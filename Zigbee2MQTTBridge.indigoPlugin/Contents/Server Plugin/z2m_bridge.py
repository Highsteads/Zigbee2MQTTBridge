#! /usr/bin/env python
# -*- coding: utf-8 -*-
# Filename:    z2m_bridge.py
# Description: Everything arriving under prefix/bridge/: the topic router, the device
#              cache, bridge state and info, the health report, and the events
#              raised from bridge/event plus their trigger lifecycle.
#
#              A mixin on Plugin, extracted in v2.2.0 when plugin.py had grown
#              past 5,000 lines. `self` is the Plugin instance throughout, so
#              class attributes and the other mixins' methods resolve through
#              the MRO exactly as they did before the split.
# Author:      CliveS & Claude Opus 5; Claude Opus 5.6 (2.27.4)
# Date:        28-12-2026
# Version:     1.0

import z2m_helpers

try:
    import indigo  # noqa: F401  — injected by the plugin host at runtime
except ImportError:
    indigo = None

import json
import math
import time
from datetime import datetime

from z2m_bridge_settings import read_bridge_settings
from z2m_constants import PROBE_ANSWER_WAIT
from z2m_detection import _interview_unfinished
from z2m_groups import is_group
from z2m_helpers import _availability_state
from z2m_link_health import LINK_ERROR, NOT_ANSWERING, OFFLINE_ERROR
from z2m_secondary import is_secondary
from z2m_replace_marks import is_replaced

# The coordinator's announce-only states (deep review 07-12-2026, findings 9,
# 42 and 97). Zigbee_Power_Cycle_Watch.py reads them, so the state names and
# the shape of a recentAnnounces entry are fixed.
ANNOUNCE_KEEP      = 10        # entries in recentAnnounces, newest first
ANNOUNCE_MAX_AGE   = 15 * 60   # seconds: older entries go when one is added
# A device whose "offline" or "bridge down" was lifted this many seconds or
# less before its announce still holds the on/off it had before the outage.
ANNOUNCE_AFTER_LIFT = 30
# A repeat announce of one device within this many seconds keeps the first
# one's onBefore. Zigbee_Power_Cycle_Watch acts on announces up to 60 s old.
ANNOUNCE_REPEAT    = 60
# The device types whose on/off a power cut can change by itself.
ANNOUNCE_SWITCHED  = ("z2mLight", "z2mRelay")
ANNOUNCE_STAMP     = "%Y-%m-%d %H:%M:%S"


# `log` is a LATE-BOUND delegate, deliberately not `from z2m_helpers import log`.
# A direct import binds the function object once at import time, so patching it
# in one module would leave every other module still calling the original — the
# split's first attempt broke 15 tests on exactly that. Resolving the attribute
# on each call keeps z2m_helpers as the single owner of logging, and therefore
# the single place to patch.
def log(*args, **kwargs):
    # Transparent pass-through: forward EXACTLY what the caller passed. Naming
    # the parameters here would turn `log(msg)` into a two-positional call,
    # which silently breaks anything that patches log with a narrower
    # signature — and a patched logger that raises TypeError is a confusing
    # way to discover a refactor changed a call shape.
    return z2m_helpers.log(*args, **kwargs)


def log_activity(*args, **kwargs):
    # Same late-binding reason as log() above: z2m_helpers stays the single
    # owner of logging and therefore the single place a test can patch.
    return z2m_helpers.log_activity(*args, **kwargs)


def _number(val):
    """A finite float from a report field, or None. A bool, a list or junk
    text is no number, and one bad field must not stop the rest of a report
    (deep review 07-12-2026, finding 60)."""
    if isinstance(val, bool) or not isinstance(val, (int, float, str)):
        return None
    try:
        num = float(val)
    except (TypeError, ValueError):
        return None
    return num if math.isfinite(num) else None


def _whole(val):
    """A whole number from a report field, or None."""
    num = _number(val)
    if num is None or num != int(num):
        return None
    return int(num)


def _section(payload, key):
    """One part of a bridge/health report, or {} when it is not an object."""
    section = payload.get(key)
    return section if isinstance(section, dict) else {}


def _make_and_model(props, both=False):
    """A device's stored vendor and model: as one phrase, or as a pair."""
    vendor = str(props.get("vendor") or "").strip()
    model  = str(props.get("model") or "").strip()
    if both:
        return (vendor, model)
    return " ".join(part for part in (vendor, model) if part)


class BridgeMixin:
    """See the file header above."""

    # ── Message processing (Indigo main thread) ───────────────────────────────

    def _process_message(self, topic, payload):
        """Route an MQTT message to the appropriate handler."""
        # Internal control messages
        if topic == "__connected__":
            # A new connection: nothing heard before it is evidence for
            # anything after it (deep review 07-12-2026).
            self._note_link_up()
            # The connect sequence is activity, not news: it emitted six Event
            # Log lines on every restart while saying only that the ordinary
            # thing happened. A connect that FAILS is reported separately and
            # still reaches the Event Log, as does an unexpected disconnect
            # below, so the shared log now carries the trouble and not the
            # routine.
            log_activity(self,
                         f"MQTT connected to {self._effective_broker()}:{self._effective_port()}")
            subscribed = payload.get("subscribed")
            if subscribed:
                log_activity(self, f"MQTT subscribed to: {', '.join(subscribed)}")
            # Subscribing has just made the broker send the retained device
            # list. Until 2.11.0 this also published bridge/request/devices
            # as a fallback, but zigbee2mqtt has no such request and ignores
            # it, so it never helped. Watch for the list instead, and say so
            # if it does not come.
            prefixes = [s[:-2] for s in (subscribed or []) if s.endswith("/#")]
            self._await_device_list(prefixes)
            # zigbee2mqtt does not retain device state by default, so anything
            # that changed while we were disconnected is unknown. Ask every
            # mains device again (v2.18.0); battery devices are asleep.
            # The retained availability replay is due now (v2.19.0).
            self._start_availability_wait(prefixes)
            asked = self._refresh_after_connect(prefixes)
            if asked:
                log_activity(self, f"Asking {asked} mains device(s) for their "
                                   f"current state after connecting")
            return
        if topic == "__disconnected__":
            if not self._connection_up():
                self._note_link_down()
            rc = payload.get("rc", "?")
            if rc == 0:
                # A clean disconnect is us shutting down or sleeping on
                # purpose. The unexpected branch below stays a WARNING.
                log_activity(self, "MQTT disconnected cleanly")
            else:
                reason = payload.get("reason", "")
                detail = f"rc={rc}" + (f", {reason}" if reason else "")
                # Said once per outage, and its end once (findings 49, 142).
                if self._open_mqtt_outage(seen=payload.get("seen")):
                    log(f"MQTT disconnected unexpectedly ({detail}). The plugin "
                        f"keeps trying to connect again, and will say when "
                        f"messages arrive again.", level="WARNING")
                else:
                    log_activity(self, f"MQTT disconnected again ({detail}) "
                                       f"during the same outage")
            return
        if topic == "__error__":
            # Each of these is already said once per cause (on the paho side).
            self._open_mqtt_outage(seen=payload.get("seen"))
            log(payload.get("msg", "MQTT error"), level="ERROR")
            return
        if topic == "__subscribe_refused__":
            prefix = payload.get("prefix", "")
            # Nothing can come, so a wait for its device list would only end
            # in a warning that blames zigbee2mqtt (finding 52).
            self._device_list_wait.pop(prefix, None)
            log(f"The MQTT broker refused the plugin's subscription to "
                f"'{prefix}/#' ({payload.get('reason') or 'no reason given'}), so "
                f"nothing from zigbee2mqtt on '{self._bridge_label(prefix)}' can arrive. Check the "
                f"broker's access list (ACL) for the user the plugin connects as, "
                f"then restart the plugin.", level="ERROR")
            return

        # Determine which prefix this message belongs to. Match the WHOLE
        # configured prefix: zigbee2mqtt allows a base topic of several levels
        # ("house/zigbee2mqtt"), and comparing only the first level dropped
        # every message under one (2.11.0). parts[0] is then the full prefix,
        # so everything below can keep indexing parts as before.
        primary = self._topic_prefix()
        effective_prefix = None
        for candidate in sorted(self._bridge_prefixes(), key=len, reverse=True):
            if topic.startswith(candidate + "/"):
                effective_prefix = candidate
                break
        if effective_prefix is None:
            return
        parts = [effective_prefix] + topic[len(effective_prefix) + 1:].split("/")
        if len(parts) < 2 or not parts[1]:
            return

        # First-message diagnostic for non-primary prefixes
        if effective_prefix != primary and effective_prefix not in self._seen_prefixes:
            self._seen_prefixes.add(effective_prefix)
            log_activity(self,
                         f"First MQTT message received from prefix "
                         f"'{effective_prefix}' — topic: {topic}")

        # Live evidence that zigbee2mqtt on this prefix is up (deep review
        # 07-12-2026). A retained message is the broker replaying history, and
        # an echo of a request or command proves only the broker.
        if not self._current_retained and self._is_zigbee2mqtt_talking(parts):
            self._note_heard(effective_prefix)

        # Bridge topics: prefix/bridge/...
        if parts[1] == "bridge":
            if len(parts) >= 3:
                bt = parts[2]
                if bt == "devices":
                    self._process_bridge_devices(payload, effective_prefix)
                    # A bridge just back online has settled once it sends its
                    # device list: ask its mains devices now (finding 136).
                    if not self._current_retained:
                        self._refresh_bridge_devices(effective_prefix)
                elif bt == "groups":
                    self._process_bridge_groups(payload, effective_prefix)
                elif bt == "state":
                    self._process_bridge_state(payload, effective_prefix)
                elif bt == "info":
                    self._process_bridge_info(payload, effective_prefix)
                elif bt == "health":
                    self._process_bridge_health(payload, effective_prefix)
                elif bt == "event":
                    self._process_bridge_event(payload, effective_prefix)
                elif bt == "logging":
                    # zigbee2mqtt's own log (v2.23.0): a command a device
                    # did not take is said here and nowhere else.
                    self._process_bridge_logging(payload, effective_prefix)
                elif bt == "response" and len(parts) >= 6 \
                        and parts[3] == "device" and parts[4] == "ota_update":
                    # The whole tail: "update/abort" must not read as "update",
                    # whose reply means an update finished (v2.16.0).
                    self._process_ota_response("/".join(parts[5:]), payload,
                                               effective_prefix)
                elif bt == "response" and len(parts) >= 4:
                    self._process_bridge_response("/".join(parts[3:]), payload,
                                                  effective_prefix)
            return

        # Availability: last path component is "availability"
        # Handles friendly names with embedded slashes correctly
        if parts[-1] == "availability":
            fname = "/".join(parts[1:-1])
            # Only a real verdict shows availability tracking is on (v2.19.0).
            # An empty payload is zigbee2mqtt clearing a retained topic.
            if _availability_state(payload) is not None:
                self._note_availability_seen(effective_prefix,
                                             retained=self._current_retained)
            self._process_availability(fname, payload, prefix=effective_prefix)
            return

        # Device state: everything after prefix is the friendly_name
        fname = "/".join(parts[1:])
        self._process_device_state(fname, payload, prefix=effective_prefix)

    def _process_bridge_devices(self, payload, prefix=None):
        """Cache ALL non-coordinator, non-disabled zigbee2mqtt devices.

        After updating the cache, auto-creates any device that is genuinely new
        (i.e. its IEEE address was not present for this prefix before this update).
        The startup flood is avoided by only acting when the cache already held
        entries for this prefix — meaning we have a baseline to compare against.
        """
        if not isinstance(payload, list):
            log(f"Ignoring bridge/devices payload of unexpected type "
                f"{type(payload).__name__} from prefix '{prefix or self._topic_prefix()}'",
                level="WARNING")
            return
        if prefix is None:
            prefix = self._topic_prefix()
        self._device_list_wait.pop(prefix, None)

        # Snapshot IEEE addresses known for this prefix before the update
        old_ieee = {ieee for ieee, d in self.bridge_devices.items()
                    if d.get("_mqtt_prefix") == prefix}
        had_baseline = prefix in self._device_baseline
        self._device_baseline.add(prefix)
        # Seen before but not yet interviewed (no definition): creation was
        # skipped, so they must count as NEW on the refresh that brings the
        # definition, or they are never created at all (v2.7.2).
        pending = {ieee for ieee, d in self.bridge_devices.items()
                   if d.get("_mqtt_prefix") == prefix and _interview_unfinished(d)}

        old_count = len(self.bridge_devices)
        # Preserve entries from the other prefix; replace only entries for this prefix
        new_cache = {ieee: d for ieee, d in self.bridge_devices.items()
                     if d.get("_mqtt_prefix") != prefix}
        # Devices this bridge lists as disabled: left out of the cache as
        # before, but remembered, so the orphan report and the capability
        # refresh can say "disabled in zigbee2mqtt" and not "removed"
        # (deep review 07-12-2026, finding 146). Rebuilt from every list.
        disabled_here = {}
        for d in payload:
            ieee = d.get("ieee_address", "")
            if ieee and d.get("disabled", False) and d.get("type") != "Coordinator":
                disabled_here[ieee] = str(d.get("friendly_name") or "").strip()
            if not ieee or d.get("disabled", False):
                continue
            if d.get("type") == "Coordinator":
                # Remember the radio's own ieee — the orphan report must not
                # flag its repeater tile just because the cache excludes it.
                self._coordinator_ieees.add(ieee)
                continue
            entry = dict(d)
            entry["_mqtt_prefix"] = prefix
            other = new_cache.get(ieee)
            if (other is not None and other.get("_mqtt_prefix") != prefix
                    and self._keep_other_bridges_entry(
                        ieee, prefix, other.get("_mqtt_prefix"), d.get("friendly_name"))):
                continue      # listed by both bridges: the device's own one stands
            new_cache[ieee] = entry
        self.bridge_devices = new_cache
        self._disabled_devices[prefix] = disabled_here
        count = len(self.bridge_devices)
        if self.debug or count != old_count:
            label = (f" [{self._bridge_label(prefix)}]"
                     if prefix != self._topic_prefix() else "")
            log(f"Bridge device cache updated{label}: {count} device(s) total")

        # A stored IEEE that disagrees with zigbee2mqtt's for the same
        # friendly_name is corrected BEFORE rename detection reads the clash
        # as a rename (v2.7.2).
        self._heal_ieee_bindings(new_cache, prefix)

        # Detect friendly_name renames and prefix migrations for existing devices.
        # Uses ieee_map for O(1) lookup — no full Indigo device iteration needed.
        for ieee, data in new_cache.items():
            if data.get("_mqtt_prefix") == prefix:
                self._follow_rename_or_move(ieee, data, prefix)
        # A device bound to THIS bridge that this list no longer has, and that
        # the other bridge lists, has moved there. Judged here as well as when
        # the other list arrives, so the answer does not turn on which list
        # came first (finding 10).
        for ieee, data in new_cache.items():
            other_prefix = data.get("_mqtt_prefix")
            if other_prefix == prefix:
                continue
            with self.maps_lock:
                dev_id = self.ieee_map.get(ieee)
            try:
                dev = indigo.devices[dev_id] if dev_id is not None else None
            except KeyError:
                dev = None
            if dev is not None and dev.pluginProps.get(
                    "mqtt_prefix", self._topic_prefix()) == prefix:
                self._follow_rename_or_move(ieee, data, other_prefix)

        # A device zigbee2mqtt now describes differently is noted once in the
        # plugin's own log; nothing about the device changes (v2.21.0).
        try:
            self._note_definition_changes(prefix, new_cache)
        except Exception as e:
            self.exception_handler(e, log_failing_statement=True,
                                   context=f"comparing the device descriptions on '{prefix}'")

        # Auto-create devices that are brand new to this prefix.
        # Guard: skip the first list for a prefix, which is the startup load.
        # Until 2.11.0 the guard was "old_ieee is non-empty", which read a
        # network holding only its coordinator as no baseline at all: a first
        # device that joined while we were disconnected arrived complete,
        # was cached, skipped, and then never counted as new again.
        # From 2.21.0 only while Create New Devices by Themselves is on;
        # Discover & Create still makes them when it is off.
        if had_baseline and self._auto_create_on():
            new_ieee = {ieee for ieee in new_cache
                        if new_cache[ieee].get("_mqtt_prefix") == prefix
                        and (ieee not in old_ieee
                             or (ieee in pending
                                 and not _interview_unfinished(new_cache[ieee])))}
            if new_ieee:
                folder_id       = self._ensure_device_folder(self._new_device_folder_name())
                existing_names  = self._get_existing_friendly_names()
                existing_radios = self._existing_radios()
                for ieee in new_ieee:
                    self._try_create_device(new_cache[ieee], folder_id,
                                            existing_names, existing_radios)

        # Backfill power_source onto devices created before v2.2.0 stored it,
        # and keep the stored vendor and model in step with zigbee2mqtt
        # (v2.25.2). Done HERE rather than in deviceStartComm because the cache
        # is empty at that point — devices start before MQTT connects — so this
        # is the first moment the answer actually exists. It runs after the
        # address heal above, so a radio swapped in by name is read as itself.
        self._backfill_device_details(prefix)

        # Group devices take their names and colour abilities from their
        # members, which this list has just updated (v2.14.0).
        self._refresh_group_devices(prefix)

        # Update the coordinator's deviceCount + lastUpdate (if one exists for this prefix)
        self._update_coordinator(prefix, deviceCount=sum(
            1 for d in self.bridge_devices.values()
            if d.get("_mqtt_prefix") == prefix))

        # v2.24.0: with "Put held reporting back by itself" on (off by
        # default), a held device whose reporting this list shows changed is
        # sent its held figures, once. Does nothing with the setting off, or
        # for a list the broker replayed.
        try:
            self._reporting_after_device_list(prefix)
        except Exception as e:
            self.exception_handler(e, log_failing_statement=True,
                                   context=f"checking held reporting on '{prefix}'")

    def _disabled_in_zigbee2mqtt(self, dev):
        """True when a bridge's latest device list shows this device's radio,
        or its name on its own bridge, as disabled there (finding 146)."""
        ieee  = (dev.pluginProps.get("ieee_address") or "").strip()
        fname = (dev.pluginProps.get("friendly_name") or "").strip()
        for prefix, entries in self._disabled_devices.items():
            if ieee and ieee in entries:
                return True
            if (not ieee and fname and prefix == self._device_prefix(dev)
                    and fname in entries.values()):
                return True
        return False

    def _keep_other_bridges_entry(self, ieee, prefix, other_prefix, fname):
        """An IEEE address that BOTH bridges list: True to keep the entry
        already cached from `other_prefix`, False to take `prefix`'s.

        Deep review 07-12-2026, finding 10. A device moved from one network to
        the other can leave its old record in the first zigbee2mqtt's
        database, so both list it. The cache is keyed by address, so each list
        used to overwrite the other's entry, and the move detector then saw a
        change of bridge on every device list from either side: the Indigo
        device swapped prefix and name back and forth, restarting each time,
        and commands followed whichever list came last.

        Which record is the live one cannot be told from the lists. So the
        Indigo device stays with the bridge it is bound to, that bridge's
        entry stands, and one WARNING names both and what to remove. With no
        Indigo device bound to either, the newer list wins, as before.
        """
        with self.maps_lock:
            dev_id = self.ieee_map.get(ieee)
        try:
            dev = indigo.devices[dev_id] if dev_id is not None else None
        except KeyError:
            dev = None
        if dev is None:
            return False
        bound = dev.pluginProps.get("mqtt_prefix", self._topic_prefix())
        if bound not in (prefix, other_prefix):
            return False
        if ieee not in self._both_bridges_warned:
            self._both_bridges_warned.add(ieee)
            stale = other_prefix if bound == prefix else prefix
            log(f"The Zigbee device {ieee} is listed by both zigbee2mqtt bridges, "
                f"'{bound}' and '{stale}'. The Indigo device '{dev.name}' stays "
                f"with '{bound}' and nothing has been moved. If the device now "
                f"lives on '{stale}', remove it from the zigbee2mqtt on '{bound}' "
                f"and the Indigo device follows; otherwise remove the old record "
                f"('{fname or ieee}') from the zigbee2mqtt on '{stale}'",
                level="WARNING")
        return bound == other_prefix

    def _follow_rename_or_move(self, ieee, data, prefix):
        """Make the Indigo device for this IEEE address follow zigbee2mqtt's
        friendly_name, and its bridge if it has moved. `prefix` is the bridge
        whose list `data` came from."""
        dev_id = self.ieee_map.get(ieee)
        if dev_id is None:
            return
        try:
            dev = indigo.devices[dev_id]
        except KeyError:
            return
        new_fname      = data.get("friendly_name", "")
        old_fname      = dev.pluginProps.get("friendly_name", "")
        stored_prefix  = dev.pluginProps.get("mqtt_prefix", self._topic_prefix())
        prefix_changed = stored_prefix != prefix
        name_changed   = new_fname and old_fname and new_fname != old_fname

        # A move is judged only once the bridge the device is bound to has
        # sent its own list this session (finding 10). Until then nothing
        # says whether that bridge still has the device, and moving on half
        # the picture could bind it to a stale record. The check is made
        # again when that list arrives (see _process_bridge_devices).
        if (prefix_changed and stored_prefix not in self._device_baseline
                and stored_prefix in self._bridge_prefixes()):
            return

        if name_changed and self._name_owned_elsewhere(dev, ieee, prefix,
                                                       old_fname, new_fname):
            return

        if prefix_changed or name_changed:
            try:
                # The Indigo name is written BEFORE the props (v2.25.1). A props
                # change restarts the device, and deviceStartComm is handed a
                # copy taken then; with the name written after, that copy still
                # held the old one, and the start's sub-type save put it back
                # with no error (seen live on 09-12-2026).
                renamed_from = None
                if name_changed:
                    renamed_from = self._rename_indigo_device(
                        dev.id, old_fname, new_fname)
                # Read fresh and write under the props lock, changing only
                # the identity keys. Copying the props from the snapshot
                # taken above and writing them back unlocked could undo a
                # capability refresh the menu thread saved in between
                # (2.11.0) — the same read-modify-write every other props
                # writer already does under this lock.
                with self.props_lock:
                    new_props = dict(indigo.devices[dev.id].pluginProps)
                    if prefix_changed:
                        new_props["mqtt_prefix"] = prefix
                    if name_changed:
                        new_props["friendly_name"] = new_fname
                    dev.replacePluginPropsOnServer(new_props)
                # Repoint the prefix-qualified map on EITHER change — a
                # prefix migration moves the key even when the name is
                # unchanged (v1.9.22).
                with self.maps_lock:
                    self.friendly_name_map.pop((stored_prefix, old_fname), None)
                    self.friendly_name_map[
                        (prefix, new_fname if name_changed else old_fname)] = dev.id
                if renamed_from is not None:
                    self._keep_indigo_rename(dev.id, renamed_from, new_fname)
                if prefix_changed and name_changed:
                    log(f"Device moved+renamed: '{old_fname}' -> '{new_fname}' "
                        f"(prefix: {stored_prefix} -> {prefix})")
                elif prefix_changed:
                    log(f"Device moved: '{new_fname}' "
                        f"(prefix: {stored_prefix} -> {prefix})")
                else:
                    log(f"Device renamed: '{old_fname}' -> '{new_fname}'")
            except Exception as e:
                log(f"Error updating device '{old_fname}': {e}", level="ERROR")

    def _rename_indigo_device(self, dev_id, old_fname, new_fname,
                              still_follows="MQTT routing follows the new "
                                            "friendly_name"):
        """Give the Indigo device zigbee2mqtt's new name, from a fresh copy so
        the save carries nothing older than this moment (v2.25.1). Returns the
        name it replaced, or None when nothing was renamed."""
        try:
            fresh = indigo.devices[dev_id]
            was = fresh.name
            if was == new_fname:
                return None
            fresh.name = new_fname
            fresh.replaceOnServer()
            return was
        except Exception as e:
            # A duplicate Indigo name aborts the rename — keep the old Indigo
            # name; the props and map, written next, still move to the new
            # friendly_name so MQTT routing follows z2m (v1.9.23).
            log(f"Could not rename Indigo device '{old_fname}' "
                f"to '{new_fname}' ({e}) — keeping the Indigo "
                f"name; {still_follows}", level="WARNING")
            return None

    def _keep_indigo_rename(self, dev_id, was, new_fname):
        """Look once more after the props write. A device start running at the
        same moment can save a copy it read just before the rename, putting the
        old name back, and once the props hold the new friendly_name nothing
        would rename it again (v2.25.1)."""
        try:
            if indigo.devices[dev_id].name != was:
                return
        except Exception:
            return              # deleted meanwhile
        log_activity(self, f"'{new_fname}': the old name '{was}' came back "
                           f"straight after the rename, so it is renamed again")
        self._rename_indigo_device(dev_id, was, new_fname)

    def _backfill_device_details(self, prefix):
        """Keep each device's stored power_source, vendor and model in step
        with zigbee2mqtt's entry for its address.

        power_source is filled only while it is missing (v2.2.0): a stored
        value wins. vendor and model follow zigbee2mqtt whenever it reports
        one that differs, or the device stores none (v2.25.2). Before that
        they were written only at creation, in the device dialog and by
        Replace a Device, so a device given a new radio by name (old radio
        removed in zigbee2mqtt, new one given its name) kept the old radio's
        make and model for good. Seen 09-12-2026 on two windows swapped that
        way, and two devices made by hand stored none.

        One props write per device, and only when something changes: a props
        change restarts the device, so a device already right costs a
        dictionary lookup per list. A device whose interview is unfinished is
        skipped, because its definition may be a stand-in (v2.20.3). A copy
        Replace a Device retired is a record only and is left as it is.
        """
        for dev in indigo.devices.iter(self.pluginId):
            if dev.deviceTypeId == "z2mCoordinator" or is_secondary(dev) \
                    or is_replaced(dev):
                continue
            try:
                self._backfill_one_device(dev, prefix)
            except Exception as e:
                self.exception_handler(e, log_failing_statement=True,
                                       context=f"device details backfill for '{dev.name}'")

    def _backfill_one_device(self, dev, prefix):
        # Only the device's own network speaks for it. The cache is keyed by
        # address alone, so a radio still listed on the other network too
        # would otherwise have its make and model flip with each network's
        # list, a restart every time.
        if self._device_prefix(dev) != prefix:
            return
        ieee = (dev.ownerProps.get("ieee_address") or "").strip()
        entry = self.bridge_devices.get(ieee) if ieee else None
        if not entry or entry.get("_mqtt_prefix") != prefix:
            return
        with self.props_lock:
            try:
                fresh = indigo.devices[dev.id]
            except KeyError:
                return              # deleted meanwhile
            new_props = dict(fresh.pluginProps)
            was = _make_and_model(new_props)
            changes = self._details_from_entry(new_props, entry)
            if not changes:
                return
            new_props.update(changes)
            fresh.replacePluginPropsOnServer(new_props)
        self._say_details_changed(dev.id, dev.name, was, new_props, changes)

    def _details_from_entry(self, props, entry):
        """What zigbee2mqtt's entry asks of a device's stored details, as a
        dict of changes (empty when none). power_source only while missing;
        vendor and model as one pair, whenever they differ, so a new model is
        never left beside the old radio's maker. Nothing from an entry whose
        interview is unfinished (its definition may be a stand-in, v2.20.3),
        and never a blank model."""
        changes = {}
        source = entry.get("power_source")
        if source and not props.get("power_source"):
            changes["power_source"] = source
        definition = entry.get("definition")
        if isinstance(definition, dict) and not _interview_unfinished(entry):
            model = str(definition.get("model") or "").strip()
            if model:
                vendor = str(definition.get("vendor") or "").strip()
                if _make_and_model(props, both=True) != (vendor, model):
                    changes["vendor"] = vendor
                    changes["model"]  = model
        return changes

    def _say_details_changed(self, dev_id, name, was, props, changes):
        if "model" in changes:
            before = f"'{was}' was stored" if was else "none stored"
            log(f"{name}: zigbee2mqtt reports it as {_make_and_model(props)}, so "
                f"its stored make and model now say so ({before})")
        if "power_source" in changes:
            try:
                dev = indigo.devices[dev_id]
            except KeyError:
                return
            if self._is_mains_powered(props) and "battery" in dev.states:
                # Existing mains device carrying a seeded 0 — label it, as
                # the state itself cannot be removed once it exists.
                dev.updateStateOnServer("battery", 0, uiValue="Mains",
                                        clearErrorState=False)
                log(f"{dev.name}: mains powered — its battery reading was a "
                    f"seeded 0 and is now labelled accordingly")

    def _heal_ieee_bindings(self, new_cache, prefix):
        """Make every stored ieee_address agree with zigbee2mqtt's for the
        device's friendly_name (v2.7.2). Returns how many were corrected.

        A device made by duplicating another in the Indigo client carries the
        original's IEEE, and the dialog shows that field read-only, so the user
        cannot put it right. Routing follows friendly_name, so the copy works —
        until the rename detector, which keys on IEEE, reads the clash as a
        rename and rewrites the copy to the original's name. The friendly_name
        is what the user typed; the IEEE follows it.
        """
        by_name = {}
        for ieee, d in new_cache.items():
            if d.get("_mqtt_prefix") != prefix:
                continue
            fname = (d.get("friendly_name") or "").strip()
            if fname:
                by_name[fname] = ieee
        if not by_name:
            return 0

        healed = 0
        for dev in indigo.devices.iter(self.pluginId):
            # A group has a group id, never an IEEE address. A group device
            # still holding a name a device now has (zigbee2mqtt never lets a
            # device and a group share one) must not take that device's
            # address, or the device's rename lands on the group (finding 27).
            # A copy Replace a Device retired keeps the old name and address
            # for the record only: healing it would hand it a live device's
            # radio while it is switched off and hears nothing.
            if dev.deviceTypeId == "z2mCoordinator" or is_secondary(dev) \
                    or is_group(dev) or is_replaced(dev):
                continue
            if self._device_prefix(dev) != prefix:
                continue
            props  = dev.pluginProps
            fname  = (props.get("friendly_name") or "").strip()
            stored = (props.get("ieee_address") or "").strip()
            actual = by_name.get(fname)
            if not actual or stored == actual:
                continue
            try:
                with self.props_lock:
                    new_props = dict(dev.pluginProps)
                    new_props["ieee_address"] = actual
                    # The new radio's make, model and power source go in the
                    # same write (v2.25.2), so the device restarts once.
                    was = _make_and_model(new_props)
                    details = self._details_from_entry(new_props,
                                                       new_cache.get(actual) or {})
                    new_props.update(details)
                    dev.replacePluginPropsOnServer(new_props)
                try:
                    dev.refreshFromServer()
                except Exception:
                    pass
                with self.maps_lock:
                    if stored and self.ieee_map.get(stored) == dev.id:
                        # Hand the old address back to whichever device still
                        # legitimately stores it, so ITS rename detection lives on.
                        del self.ieee_map[stored]
                        for other in indigo.devices.iter(self.pluginId):
                            if other.id != dev.id and not is_secondary(other) and \
                                    not is_replaced(other) and \
                                    (other.pluginProps.get("ieee_address") or "").strip() == stored:
                                self.ieee_map[stored] = other.id
                                break
                    self.ieee_map[actual] = dev.id
                owner = ((new_cache.get(stored) or {}).get("friendly_name")
                         if stored else None)
                if owner:
                    carried = f"'{owner}'s address {stored}"
                elif stored:
                    carried = f"{stored}, which zigbee2mqtt does not list"
                else:
                    carried = "no address at all"
                log(f"'{dev.name}': IEEE address set to {actual} — it carried {carried}, "
                    f"and zigbee2mqtt has '{fname}' at {actual}")
                self._say_details_changed(dev.id, dev.name, was, new_props, details)
                healed += 1
            except Exception as e:
                self.exception_handler(e, log_failing_statement=True,
                                       context=f"IEEE heal for '{dev.name}'")
        return healed

    def _name_owned_elsewhere(self, dev, ieee, prefix, old_fname, new_fname):
        """True when what looks like a rename is really a DUPLICATE binding:
        another Indigo device already owns `new_fname`, so moving this one onto
        it would steal that device's routing (v2.7.2). Warns once per device.
        """
        with self.maps_lock:
            other = self.friendly_name_map.get((prefix, new_fname))
        if other is None or other == dev.id:
            return False
        try:
            owner = indigo.devices[other]
        except Exception:
            owner = None
        if owner is not None and is_group(owner):
            # zigbee2mqtt never gives a device and a group the same name, so a
            # group device holding the name a device now has is out of date:
            # the device takes it (finding 27).
            return False
        warned = getattr(self, "_dup_binding_warned", None)
        if warned is None:
            warned = self._dup_binding_warned = set()
        if dev.id not in warned:
            warned.add(dev.id)
            try:
                other_name = indigo.devices[other].name
            except Exception:
                other_name = str(other)
            log(f"'{dev.name}' carries the IEEE address {ieee}, which zigbee2mqtt "
                f"reports as '{new_fname}' — already the Indigo device "
                f"'{other_name}'. zigbee2mqtt has no device named '{old_fname}', "
                f"so this one receives nothing: delete it, or give it a "
                f"friendly_name zigbee2mqtt knows", level="WARNING")
        return True

    def _process_bridge_state(self, payload, prefix):
        """Handle prefix/bridge/state.  Payload is either a JSON dict
        {"state": "online"} (newer Z2M) or a bare string "online" (older).

        A retained "online" is history (deep review 07-12-2026, findings 45
        and 57). zigbee2mqtt's last will covers this topic, but a broker
        restart while zigbee2mqtt is dead leaves its old "online" standing,
        and the broker replays it on every subscribe. So until something live
        backs it, it changes nothing: the link check asks for a health check,
        and an answer (or any live message) confirms it. "offline" is taken
        as given, retained or not, since it is the safer reading."""
        if isinstance(payload, dict):
            raw = payload.get("state", "")
        elif isinstance(payload, str):
            raw = payload
        else:
            return
        state = str(raw or "").strip().strip('"').strip()
        if not state:
            return
        if state == "online":
            if self._current_retained and not self._retained_online_agrees(prefix):
                self._unconfirmed_online.add(prefix)
                if self.debug:
                    log(f"Bridge '{self._bridge_label(prefix)}': the broker still holds 'online', "
                        f"not yet heard live")
                return
            self._unconfirmed_online.discard(prefix)
            if not self._current_retained:
                self._note_heard(prefix, resolve=False)
        else:
            self._unconfirmed_online.discard(prefix)
        self._set_bridge_state(prefix, state)

    def _retained_online_agrees(self, prefix):
        """A retained "online" may stand only where it changes no verdict: the
        bridge has been heard live on this connection, and nothing says it is
        down. It never ends an outage."""
        if not self._heard_since_connection(prefix):
            return False
        if self._bridge_state_cache.get(prefix) not in (None, "online"):
            return False
        with self.maps_lock:
            return prefix not in self._link_down_announced

    def _set_bridge_state(self, prefix, state):
        """Record where a bridge stands, show it, and say so on a change."""
        self._bridge_state_cache[prefix] = state
        self._update_coordinator(prefix, status=state)
        self._note_bridge_state(prefix, state)   # outage clock (v2.18.0)
        self._announce_bridge_status(prefix, state)
        if self.debug:
            log(f"Bridge '{self._bridge_label(prefix)}' state: {state}")

    def _announce_bridge_status(self, prefix, state):
        """Raise the bridge events on a CHANGE only (v2.1.0).

        Where a bridge stands when the plugin first hears of it is a starting
        point, not a change, so it is recorded silently. "offline" and "not
        answering" are both down: moving between them says nothing new.
        """
        previous = self._bridge_status_announced.get(prefix)
        if previous == state:
            return
        self._bridge_status_announced[prefix] = state
        if previous is None:
            return
        if state == "online":
            log(f"Zigbee2MQTT bridge '{self._bridge_label(prefix)}' came back online")
            self._fire_event("bridgeOnline", prefix, prefix)
            self._book_bridge_refresh(prefix)    # finding 136
            return
        if previous != "online" and NOT_ANSWERING in (state, previous):
            return
        if state == NOT_ANSWERING:
            log(f"Zigbee2MQTT bridge '{self._bridge_label(prefix)}' is not answering - no reply to "
                f"a health check within {PROBE_ANSWER_WAIT} seconds",
                level="WARNING")
        else:
            log(f"Zigbee2MQTT bridge '{self._bridge_label(prefix)}' went {state}", level="WARNING")
        self._fire_event("bridgeOffline", prefix, prefix)

    def _process_bridge_info(self, payload, prefix):
        """Handle prefix/bridge/info — comprehensive bridge metadata."""
        if not isinstance(payload, dict):
            log(f"Ignoring bridge/info payload of unexpected type "
                f"{type(payload).__name__} from prefix '{prefix}'", level="WARNING")
            return
        self._bridge_info_cache[prefix] = payload

        kv = {}
        version = payload.get("version", "")
        if version:
            kv["version"] = str(version)
        coord = payload.get("coordinator", {})
        if isinstance(coord, dict):
            ctype = coord.get("type", "")
            if ctype:
                kv["coordinator"] = str(ctype)
            # v2.21.0: the coordinator's firmware revision. A number on a
            # Texas Instruments stick (20240710), text on others.
            revision = read_bridge_settings(payload)["firmware"]
            if revision:
                kv["coordinatorFirmware"] = revision
        kv["permitJoin"]      = bool(payload.get("permit_join", False))
        permit_end = payload.get("permit_join_end")
        kv["permitJoinEnd"]   = "" if permit_end is None else str(permit_end)
        kv["restartRequired"] = bool(payload.get("restart_required", False))
        log_level = payload.get("log_level", "")
        if log_level:
            kv["logLevel"] = str(log_level)
        net = payload.get("network", {})
        if isinstance(net, dict):
            if "channel" in net:
                try:
                    kv["networkChannel"] = int(net["channel"])
                except (TypeError, ValueError):
                    pass
            if "pan_id" in net:
                try:
                    kv["panId"] = int(net["pan_id"])
                except (TypeError, ValueError):
                    pass
            if "extended_pan_id" in net:
                kv["extendedPanId"] = str(net["extended_pan_id"])

        # Fire the restart-required event on a rising edge seen LIVE only
        # (deep review 07-12-2026, finding 59). bridge/info is retained, so a
        # standing flag replays at every plugin start and every reconnect: the
        # first sighting is a starting point, and a rise seen only in a replay
        # happened while the plugin was not listening, worth one line but not
        # the event.
        was_required = self._bridge_info_previous.get(prefix)
        now_required = kv["restartRequired"]
        self._bridge_info_previous[prefix] = now_required
        if now_required and was_required is False:
            if self._current_retained:
                log(f"Zigbee2MQTT bridge '{self._bridge_label(prefix)}' is asking to be restarted "
                    f"(it asked while the plugin was not connected)")
            else:
                log(f"Zigbee2MQTT bridge '{self._bridge_label(prefix)}' is asking to be restarted",
                    level="WARNING")
                self._fire_event("bridgeRestartRequired", prefix, prefix)

        self._update_coordinator(prefix, **kv)
        # Is availability tracking on? A dead device is invisible without it.
        self._note_availability_config(prefix, payload)   # v2.19.0

    def _update_coordinator(self, prefix, **state_kv):
        """Push a batch of state updates to the coordinator device bound to
        this MQTT prefix. Silently no-ops if no coordinator device exists
        for the prefix (user hasn't created one yet)."""
        with self.maps_lock:
            dev_id = self.coordinator_map.get(prefix)
        if dev_id is None:
            return
        try:
            dev = indigo.devices[dev_id]
        except KeyError:
            with self.maps_lock:
                self.coordinator_map.pop(prefix, None)
            return
        state_kv["lastUpdate"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        updates = [{"key": k, "value": v} for k, v in state_kv.items()
                   if k in dev.states]
        if updates:
            try:
                # The plugin never sets an error on a coordinator, so keeping
                # one changes nothing today, and the guard test then needs no
                # exception (finding 132).
                dev.updateStatesOnServer(updates, clearErrorState=False)
            except Exception as e:
                self.exception_handler(e, log_failing_statement=True,
                                       context=f"coordinator '{dev.name}' update")

    # ── bridge/health (v2.1.0) ───────────────────────────────────────────────
    # zigbee2mqtt publishes this every 10 minutes by default and it was being
    # dropped on the floor.  It carries the only estate-wide evidence of a
    # device rejoining or hopping routing parent — leave_count and
    # network_address_changes — which is the answer to "why did that sensor go
    # quiet".  Counters are cumulative since zigbee2mqtt started
    # (reset_on_check defaults to false), so a RISE is the signal, never a
    # non-zero value.

    @staticmethod
    def _format_uptime(seconds):
        """Render an uptime in seconds as a short readable string."""
        try:
            secs = int(float(seconds))
        except (TypeError, ValueError):
            return ""
        if secs < 0:
            return ""
        days, rem   = divmod(secs, 86400)
        hours, rem  = divmod(rem, 3600)
        mins        = rem // 60
        if days:
            return f"{days}d {hours}h"
        if hours:
            return f"{hours}h {mins}m"
        return f"{mins}m"

    def _process_bridge_health(self, payload, prefix):
        """Update the coordinator and per-device health counters."""
        if not isinstance(payload, dict):
            log(f"bridge/health from '{self._bridge_label(prefix)}' was not a JSON object — ignored",
                level="WARNING")
            return

        # A part of the wrong shape is skipped, not fatal (finding 60).
        os_info   = _section(payload, "os")
        proc      = _section(payload, "process")
        mqtt_info = _section(payload, "mqtt")
        devices   = payload.get("devices")

        load  = os_info.get("load_average")
        load1 = _number(load[0]) if isinstance(load, (list, tuple)) and load else None

        reported = payload.get("response_time")
        try:
            reported_str = datetime.fromtimestamp(
                float(reported) / 1000.0).strftime("%Y-%m-%d %H:%M:%S")
        except (TypeError, ValueError, OSError, OverflowError):
            reported_str = ""

        coordinator_states = {
            "healthOsLoad1":         load1,
            "healthProcessMemoryMb": _number(proc.get("memory_used_mb")),
            "healthProcessUptime":   self._format_uptime(proc.get("uptime_sec")) or None,
            "healthMqttQueued":      _whole(mqtt_info.get("queued")),
            "healthMqttPublished":   _whole(mqtt_info.get("published")),
            "healthMqttReceived":    _whole(mqtt_info.get("received")),
        }
        # healthLastUpdate is the age of healthOsMemoryPercent, and nothing
        # else: startup_z2m_check.py reads it that way to judge whether the
        # memory figure is fresh enough to act on. So the stamp moves only
        # when this report carried a memory figure, and the two are written
        # together or not at all (deep review 07-12-2026, findings 58 and
        # 115). The state name and its "%Y-%m-%d %H:%M:%S" local format stay
        # as they were, because that script parses them.
        memory = _number(os_info.get("memory_percent"))
        if memory is not None and reported_str:
            coordinator_states["healthOsMemoryPercent"] = memory
            coordinator_states["healthLastUpdate"]      = reported_str
        self._update_coordinator(
            prefix, **{k: v for k, v in coordinator_states.items() if v is not None})

        if isinstance(devices, dict):
            self._process_device_health(devices, prefix)

    def _process_device_health(self, devices, prefix):
        """Write per-device counters and raise events on a genuine rise.

        A health entry is zigbee2mqtt talking about a device, not the device
        talking (deep review 07-12-2026, finding 141). Indigo moves a device's
        last-communication time on every state write, so a value is written
        only when it changed, and the message rate only when the device has
        sent something since the last report and is not marked offline or
        'bridge down'. Otherwise a dead device, whose rate decays a little in
        every report, would look heard from every ten minutes."""
        previous = self._health_cache.setdefault(prefix, {})
        first_report = not previous

        for ieee, record in devices.items():
            if not isinstance(record, dict):
                continue
            try:
                self._process_one_device_health(ieee, record, prefix, previous,
                                                first_report)
            except Exception as e:
                # One bad entry must not stop the rest (finding 60).
                self.exception_handler(e, log_failing_statement=True,
                                       context=f"health report entry for '{ieee}'")

    def _process_one_device_health(self, ieee, record, prefix, previous, first_report):
        with self.maps_lock:
            dev_id = self.ieee_map.get(ieee)

        leaves   = _whole(record.get("leave_count"))
        changes  = _whole(record.get("network_address_changes"))
        messages = _whole(record.get("messages"))
        rate     = _number(record.get("messages_per_sec"))
        was      = previous.get(ieee, {})
        previous[ieee] = {"leave_count": leaves,
                          "network_address_changes": changes,
                          "messages": messages}

        if dev_id is None:
            return   # a Zigbee device with no Indigo device — nothing to write
        try:
            dev = indigo.devices[dev_id]
        except KeyError:
            return

        dead   = (getattr(dev, "errorState", "") or "") in (OFFLINE_ERROR, LINK_ERROR)
        talked = messages is None or was.get("messages") is None \
            or messages != was.get("messages")
        states = dev.states
        updates = []
        if rate is not None and talked and not dead:
            rate = round(rate, 4)
            if states.get("messagesPerSec") != rate:
                updates.append(("messagesPerSec", rate))
        if leaves is not None and states.get("leaveCount") != leaves:
            updates.append(("leaveCount", leaves))
        if changes is not None and states.get("networkAddressChanges") != changes:
            updates.append(("networkAddressChanges", changes))
        if updates:
            self._apply_updates(dev, updates)

        # On the first sighting of a device there is nothing to compare
        # against, so a non-zero counter is history, not news.  Announcing
        # it would fire every trigger in the house on plugin start.
        #
        # This is belt-and-braces: _counter_rose already returns False when
        # either side is None, which covers the same ground.  Kept because
        # the two guard different things — this one the absence of a prior
        # READING, that one the absence of a VALUE — and a mutation test
        # confirmed each masks the other, so neither alone is pinned.
        if first_report or not was:
            return
        if self._counter_rose(was.get("leave_count"), leaves):
            log(f"{dev.name}: rejoined the Zigbee network "
                f"(leave count {was.get('leave_count')} -> {leaves})",
                level="WARNING")
            self._fire_event("deviceRejoined", prefix, dev.name, ieee=ieee,
                             fname=self._event_identity(dev)[1])
        if self._counter_rose(was.get("network_address_changes"), changes):
            log(f"{dev.name}: changed network address "
                f"({was.get('network_address_changes')} -> {changes})")
            self._fire_event("deviceAddressChanged", prefix, dev.name, ieee=ieee,
                             fname=self._event_identity(dev)[1])

    @staticmethod
    def _counter_rose(before, after):
        """True only for a real increase between two readings.

        A missing reading on either side means 'unknown', never 'no change' —
        and a counter that went DOWN means zigbee2mqtt restarted, which is not
        a rejoin either.
        """
        if before is None or after is None:
            return False
        try:
            return int(after) > int(before)
        except (TypeError, ValueError):
            return False

    # ── bridge/event (v2.1.0) ────────────────────────────────────────────────
    # Payload shape per the zigbee2mqtt docs:
    #   {"type": "device_joined",    "data": {"friendly_name": .., "ieee_address": ..}}
    #   {"type": "device_announce",  "data": {...}}
    #   {"type": "device_leave",     "data": {...}}
    #   {"type": "device_interview", "data": {..., "status": "started|successful|failed"}}

    _EVENT_TYPE_MAP = {
        "device_joined":   "deviceJoined",
        "device_leave":    "deviceLeft",
        "device_announce": "deviceAnnounced",
    }
    _INTERVIEW_STATUS_MAP = {
        "failed":     "deviceInterviewFailed",
        "successful": "deviceInterviewSuccessful",
    }

    def _process_bridge_event(self, payload, prefix):
        """Turn a bridge/event message into an Indigo trigger event."""
        if not isinstance(payload, dict):
            log(f"bridge/event from '{self._bridge_label(prefix)}' was not a JSON object — ignored",
                level="WARNING")
            return

        etype = payload.get("type")
        data  = payload.get("data")
        if not isinstance(data, dict):
            data = {}
        name  = (data.get("friendly_name") or data.get("ieee_address") or "unknown")

        event_id = self._EVENT_TYPE_MAP.get(etype)
        announced = None
        if event_id == "deviceAnnounced":
            # First, before anything that follows the announce can change the
            # device's on/off (findings 9, 42 and 97).
            announced = self._note_announce(prefix, name, data)
        if etype == "device_interview":
            status   = str(data.get("status", "")).lower()
            event_id = self._INTERVIEW_STATUS_MAP.get(status)
            if event_id is None:
                if self.debug:
                    log(f"bridge/event interview '{status}' for {name} — "
                        f"no matching Indigo event")
                return
            level = "WARNING" if status == "failed" else "INFO"
            log(f"Zigbee device '{name}' interview {status}", level=level)
        elif event_id is None:
            # An unrecognised event type is worth saying out loud rather than
            # dropping — zigbee2mqtt may add types we don't know about yet.
            log(f"bridge/event: unhandled type '{etype}' for '{name}' on "
                f"'{self._bridge_label(prefix)}'")
            return
        else:
            verb = {"deviceJoined": "joined the network",
                    "deviceLeft":   "left the network",
                    "deviceAnnounced": "announced itself"}[event_id]
            # Joining and leaving change what the network IS, and someone will
            # want to see those. An announcement is just a device saying hello
            # after a battery change, a power blip or a reboot -- it happens
            # unprompted, several times a week, and changes nothing.
            if event_id == "deviceAnnounced":
                log_activity(self, f"Zigbee device '{name}' {verb} ({self._bridge_label(prefix)})")
            else:
                log(f"Zigbee device '{name}' {verb} ({self._bridge_label(prefix)})")

        ieee = data.get("ieee_address") or None
        fname = data.get("friendly_name") or None
        if announced is None:
            self._fire_event(event_id, prefix, name, ieee=ieee, fname=fname)
        else:
            when, states = announced
            self._fire_event(event_id, prefix, name, extra_states=states, when=when,
                             ieee=ieee, fname=fname)

    def _fire_event(self, event_id, prefix, device_name, extra_states=None, when=None,
                    ieee=None, fname=None):
        """Record the event on the coordinator, then execute matching triggers.

        The coordinator states are written FIRST so a trigger's own actions can
        read the device name straight out of them — plugin events carry no
        payload of their own. extra_states (an announce's own states) go in
        the same write, and `when` is the moment the event was handled.
        `ieee` and `fname` name the device to a trigger that watches one
        (v2.22.0, finding 143).
        """
        when = time.time() if when is None else when
        try:
            self._update_coordinator(
                prefix,
                lastEvent=event_id,
                lastEventDevice=device_name,
                lastEventTime=datetime.fromtimestamp(when).strftime(ANNOUNCE_STAMP),
                **(extra_states or {}),
            )
        except Exception as e:
            self.exception_handler(e, log_failing_statement=True,
                                   context=f"coordinator event stamp for {event_id}")

        with self.maps_lock:
            triggers = list(self.event_triggers.values())
        for trigger in triggers:
            try:
                if trigger.pluginTypeId != event_id:
                    continue
                # A trigger may watch one bridge (v2.21.0) and one device
                # (v2.22.0); one with no choice stored watches every one.
                if not self._trigger_matches(trigger, event_id, prefix,
                                             ieee=ieee, fname=fname):
                    continue
                indigo.trigger.execute(trigger)
            except Exception as e:
                self.exception_handler(e, log_failing_statement=True,
                                       context=f"executing trigger for {event_id}")

    # ── announces on the coordinator (deep review 07-12-2026) ────────────────
    # Findings 9, 42 and 97. lastEvent* is one slot every event shares, so by
    # the time an announce trigger's script read lastEventDevice it could hold
    # another event's device, and nothing said whether a lamp that announced
    # had been on before it lost power. lastAnnounceDevice, lastAnnounceTime
    # and recentAnnounces are written only for an announce, in the same state
    # write as lastEvent*, before the trigger fires.

    def _note_announce(self, prefix, name, data):
        """(when, states) for an announce, or None if they could not be made,
        so the event still fires with lastEvent* alone."""
        try:
            when = time.time()
            on_before = self._on_before_announce(prefix, data, when)
            return when, self._announce_states(prefix, name, when, on_before)
        except Exception as e:
            self.exception_handler(e, log_failing_statement=True,
                                   context=f"announce states for '{name}'")
            return None

    def _on_before_announce(self, prefix, data, when):
        """The announcing device's on/off as the plugin holds it when the
        announce arrives: True or False, or None when that is not a current
        on/off - no Indigo device on this bridge, a device that is not a light
        or switch, one that read offline or in error, or one only just back
        from an outage."""
        fname = data.get("friendly_name")
        ieee  = data.get("ieee_address")
        dev_id = None
        by_address = False
        with self.maps_lock:
            if isinstance(fname, str) and fname:
                dev_id = self.friendly_name_map.get((prefix, fname))
            if dev_id is None and isinstance(ieee, str) and ieee:
                dev_id = self.ieee_map.get(ieee)   # renamed in zigbee2mqtt
                by_address = True
        if dev_id is None:
            return None
        try:
            dev = indigo.devices[dev_id]
        except KeyError:
            return None
        if by_address and self._device_prefix(dev) != prefix:
            return None   # the same address on another bridge is another radio
        if dev.deviceTypeId not in ANNOUNCE_SWITCHED:
            return None
        if getattr(dev, "errorState", "") or dev.states.get("availability") == "offline":
            return None
        with self.maps_lock:
            lifted = self._error_lifted_at.get(dev.id)
        if lifted is not None and when - lifted <= ANNOUNCE_AFTER_LIFT:
            return None
        on = dev.states.get("onOffState")
        return on if isinstance(on, bool) else None

    def _announce_states(self, prefix, name, when, on_before):
        """The three states for one announce. recentAnnounces is JSON: newest
        first, at most ANNOUNCE_KEEP entries, none older than ANNOUNCE_MAX_AGE.
        Age is judged on epoch seconds, never on the local stamps, which run
        backwards across the October clock change."""
        stamp = datetime.fromtimestamp(when).strftime(ANNOUNCE_STAMP)
        if prefix not in self._recent_announces:
            self._recent_announces[prefix] = self._stored_announces(prefix, when)
        kept = [e for e in self._recent_announces[prefix]
                if abs(when - e["epoch"]) <= ANNOUNCE_MAX_AGE]
        # A device can announce more than once in one power-up, and a repeat
        # can land after its own report of coming on. Read then, its on/off
        # would say "was on" for a lamp that lit itself. So a repeat within
        # ANNOUNCE_REPEAT of the FIRST announce of its burst carries that
        # entry's onBefore forward, null included, and the first announce
        # decides for all of them (P2 audit N1).
        #
        # The window is pinned to that first announce, the one whose onBefore
        # was read and not carried (P3 audit N2). Measured from the newest
        # earlier entry it rolled: a lamp switched by hand between announces
        # each under a minute apart kept an onBefore from long before. The
        # first of a burst is found from the entries themselves, oldest
        # first: an announce more than ANNOUNCE_REPEAT after the first of the
        # burst before it began a new one.
        #
        # Each device's burst start (epoch and onBefore) is also kept apart
        # from the list (P4 audit, N4): more than ANNOUNCE_KEEP announces
        # inside the minute push the first of a burst out of the list. The
        # list is read only when nothing is held, after a restart.
        key = (prefix, name)
        burst = self._announce_bursts.get(key)
        if burst is None:
            first = None
            for earlier in reversed(kept):        # oldest first
                if earlier["device"] != name:
                    continue
                if first is None or earlier["epoch"] - first["epoch"] > ANNOUNCE_REPEAT:
                    first = earlier
            if first is not None:
                burst = (first["epoch"], first["onBefore"])
        if burst is not None and abs(when - burst[0]) <= ANNOUNCE_REPEAT:
            on_before = burst[1]
        else:
            burst = (float(when), on_before)
        self._announce_bursts[key] = burst
        for old_key in [k for k, (epoch, _) in self._announce_bursts.items()
                        if abs(when - epoch) > ANNOUNCE_MAX_AGE]:
            del self._announce_bursts[old_key]
        entries = ([{"device": name, "time": stamp, "epoch": round(float(when), 3),
                     "onBefore": on_before}] + kept)[:ANNOUNCE_KEEP]
        self._recent_announces[prefix] = entries
        return {"lastAnnounceDevice": name, "lastAnnounceTime": stamp,
                "recentAnnounces": json.dumps(entries)}

    def _stored_announces(self, prefix, when):
        """recentAnnounces as the coordinator holds it, so a restart keeps the
        list. An entry that will not read is dropped, never guessed at."""
        with self.maps_lock:
            dev_id = self.coordinator_map.get(prefix)
        if dev_id is None:
            return []
        try:
            raw = indigo.devices[dev_id].states.get("recentAnnounces", "")
            stored = json.loads(raw) if raw else []
        except (KeyError, TypeError, ValueError):
            return []
        if not isinstance(stored, list):
            return []
        entries = []
        for item in stored:
            if not isinstance(item, dict):
                continue
            device, epoch = item.get("device"), item.get("epoch")
            if not isinstance(device, str) or not device:
                continue
            if isinstance(epoch, bool) or not isinstance(epoch, (int, float)):
                continue
            try:
                # An int too large for a float raises OverflowError here
                # rather than reading as not finite (P2 audit N3).
                if not math.isfinite(epoch) or abs(when - epoch) > ANNOUNCE_MAX_AGE:
                    continue
                epoch = float(epoch)
            except OverflowError:
                continue
            stamp = item.get("time")
            if not isinstance(stamp, str):
                stamp = datetime.fromtimestamp(epoch).strftime(ANNOUNCE_STAMP)
            on_before = item.get("onBefore")
            entries.append({"device": device, "time": stamp, "epoch": float(epoch),
                            "onBefore": on_before if isinstance(on_before, bool) else None})
        return entries

    # ── Trigger lifecycle ────────────────────────────────────────────────────
    # Indigo calls these as a trigger of ours is enabled or disabled.  There is
    # no indigo.server.fireEvent and no inherited self.triggerEvent — the only
    # way to raise a plugin event is to hold the trigger objects and call
    # indigo.trigger.execute() on the ones whose pluginTypeId matches.

    def triggerStartProcessing(self, trigger):
        with self.maps_lock:
            self.event_triggers[trigger.id] = trigger
        if self.debug:
            log(f"Watching trigger '{trigger.name}' ({trigger.pluginTypeId})")

    def triggerStopProcessing(self, trigger):
        with self.maps_lock:
            self.event_triggers.pop(trigger.id, None)
        if self.debug:
            log(f"Stopped watching trigger '{trigger.name}'")
