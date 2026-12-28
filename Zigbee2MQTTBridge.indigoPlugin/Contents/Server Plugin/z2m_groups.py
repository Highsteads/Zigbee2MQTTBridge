#! /usr/bin/env python
# -*- coding: utf-8 -*-
# Filename:    z2m_groups.py
# Description: zigbee2mqtt groups as Indigo devices (v2.14.0).
#
#              A zigbee2mqtt group switches all its members with ONE Zigbee
#              broadcast, so the lights in it change together instead of one
#              after another, and to Indigo it is just another light or
#              switch. Autolog's plugin, Home Assistant, Homey, homebridge-z2m,
#              ioBroker and Node-RED all offer this; we did not.
#
#              Facts it rests on, read from zigbee2mqtt 2.14.2's source:
#              * `<prefix>/bridge/groups` is retained: a list of {id,
#                friendly_name, description, scenes, members: [{ieee_address,
#                endpoint}]} (bridge.ts publishGroups).
#              * Commands go to `<prefix>/<group name>/set`, exactly as for a
#                device, and the group's state arrives on `<prefix>/<group
#                name>` — so the existing light and relay code drives a group
#                once it is in friendly_name_map.
#              * zigbee2mqtt publishes a group's state when a MEMBER changes:
#                on when any member is on, off only when all are (groups.ts,
#                off_state "all_members_off"). A group has no state of its own
#                to ask for, so it is never sent /get. The plugin works it out
#                from its members' Indigo states, with the same rule, when the
#                group list arrives and whenever a member's on/off state is
#                written, until zigbee2mqtt publishes the group's own state
#                live on this connection; a reconnect, or zigbee2mqtt coming
#                back, starts that again (deep review 07-12-2026, finding 26).
#                A publish made while the plugin was away is lost: it uses a
#                clean MQTT session.
#              * A group is available while any member is (availability.ts).
#              * "default_bind_group" (id 901) is zigbee2mqtt's own, used for
#                binding remotes — never a device.
# Author:      CliveS & Claude Opus 5.5; Claude Opus 5.6 (2.27.4)
# Date:        28-12-2026
# Version:     1.0

import z2m_helpers
from z2m_detection import _detect_device_type, _detect_light_capabilities

try:
    import indigo  # noqa: F401  — injected by the plugin host at runtime
except ImportError:
    indigo = None


def log(*args, **kwargs):
    return z2m_helpers.log(*args, **kwargs)


def log_activity(*args, **kwargs):
    return z2m_helpers.log_activity(*args, **kwargs)


GROUP_LIGHT = "z2mGroupLight"
GROUP_RELAY = "z2mGroupRelay"
GROUP_TYPE_IDS = (GROUP_LIGHT, GROUP_RELAY)
DEFAULT_BIND_GROUP = "default_bind_group"

# The error state of a group device whose group zigbee2mqtt no longer lists
# (finding 27).
GONE_ERROR = "not in zigbee2mqtt"


def is_group(dev):
    return getattr(dev, "deviceTypeId", None) in GROUP_TYPE_IDS


class GroupsMixin:
    """See the file header above."""

    # ── What a group is ──────────────────────────────────────────────────────

    def _group_members(self, entry, prefix):
        """[(ieee, bridge cache entry or None)] for a group's members, each
        device once even when several of its endpoints are members."""
        seen, out = set(), []
        for member in entry.get("members") or []:
            ieee = str((member or {}).get("ieee_address") or "")
            if not ieee or ieee in seen:
                continue
            seen.add(ieee)
            data = self.bridge_devices.get(ieee)
            if data is not None and data.get("_mqtt_prefix") != prefix:
                data = None
            out.append((ieee, data))
        return out

    def _group_kind(self, entry, prefix):
        """(device type, light capabilities) for a group, or (None, {}).

        A light group if any member is a light, a switch group if any member
        is a switch, otherwise nothing: a group of sensors or blinds is no
        light or switch, and zigbee2mqtt's own default_bind_group is never a
        device. Colour and white temperature are offered when ANY member has
        them; a member that cannot simply ignores the command.
        """
        if not isinstance(entry, dict) or entry.get("friendly_name") == DEFAULT_BIND_GROUP:
            return None, {}
        lights, relays = [], False
        for _ieee, data in self._group_members(entry, prefix):
            definition = (data or {}).get("definition") or {}
            exposes = definition.get("exposes") or []
            kind = _detect_device_type(exposes, model=definition.get("model", ""))
            if kind == "z2mLight":
                lights.append(exposes)
            elif kind == "z2mRelay":
                relays = True
        if lights:
            caps = {"has_brightness": True, "has_color": False, "has_color_temp": False}
            for exposes in lights:
                found = _detect_light_capabilities(exposes)
                caps["has_color"] = caps["has_color"] or found["has_color"]
                caps["has_color_temp"] = caps["has_color_temp"] or found["has_color_temp"]
            return GROUP_LIGHT, caps
        if relays:
            return GROUP_RELAY, {}
        return None, {}

    def _group_devices(self, prefix=None):
        """{(prefix, group id): Indigo device} for our group devices."""
        out = {}
        for dev in indigo.devices.iter(self.pluginId):
            if not is_group(dev):
                continue
            props = dev.ownerProps
            dev_prefix = props.get("mqtt_prefix") or self._topic_prefix()
            if prefix is not None and dev_prefix != prefix:
                continue
            try:
                out[(dev_prefix, int(props.get("group_id")))] = dev
            except (TypeError, ValueError):
                continue
        return out

    # ── bridge/groups ────────────────────────────────────────────────────────

    def _process_bridge_groups(self, payload, prefix):
        """Cache the group list, keep group devices current, create new ones.

        A group is new when it was not in the last list for this bridge, or
        had no members then — zigbee2mqtt's web page makes an empty group
        first and adds members after, publishing the list each time. The first
        list for a bridge after the plugin starts is the baseline and creates
        nothing, the same rule as for devices.
        """
        if not isinstance(payload, list):
            return
        previous = self.bridge_groups.get(prefix)
        current = {}
        for entry in payload:
            if isinstance(entry, dict) and isinstance(entry.get("id"), int):
                current[entry["id"]] = entry
        self.bridge_groups[prefix] = current
        self._refresh_group_devices(prefix)
        # From 2.21.0 a new group is made by itself only while Create New
        # Devices by Themselves is on, and never when the Never Create list
        # names it.
        if previous is None or not self._auto_create_on():
            return
        fresh = [entry for gid, entry in current.items()
                 if entry.get("members")
                 and not (previous.get(gid) or {}).get("members")]
        if not fresh:
            return
        existing = self._group_devices(prefix)
        folder_id = None
        for entry in fresh:
            if (prefix, entry["id"]) in existing:
                continue
            if self._never_create(prefix, self._group_name(entry), what="group"):
                continue
            if folder_id is None:
                folder_id = self._ensure_device_folder(self._new_device_folder_name())
            self._create_group_device(entry, prefix, folder_id)

    @staticmethod
    def _group_name(entry):
        """A group's zigbee2mqtt name, or 'Group <id>' when it has none."""
        return str(entry.get("friendly_name") or f"Group {entry.get('id')}")

    def _create_group_device(self, entry, prefix, folder_id):
        """Make the Indigo device for one group. Returns 'created', 'skipped'
        or 'error'."""
        kind, caps = self._group_kind(entry, prefix)
        if kind is None:
            return "skipped"
        fname = self._group_name(entry)
        name, n = fname, 2
        while name in indigo.devices:
            name = f"{fname} (group)" if n == 2 else f"{fname} (group {n})"
            n += 1
        props = {"friendly_name": fname, "mqtt_prefix": prefix,
                 "group_id": str(entry["id"])}
        if kind == GROUP_LIGHT:
            props.update(caps)
            props.update(self._compute_light_native_flags(caps["has_color"],
                                                          caps["has_color_temp"]))
        try:
            new_dev = indigo.device.create(
                protocol=indigo.kProtocol.Plugin,
                name=name,
                pluginId=self.pluginId,
                deviceTypeId=kind,
                folder=folder_id,
                props=props,
            )
        except Exception as e:
            self.exception_handler(e, log_failing_statement=True,
                                   context=f"creating a device for group '{fname}'")
            return "error"
        what = "light" if kind == GROUP_LIGHT else "switch"
        log(f"  created group {what}: '{new_dev.name}' with "
            f"{len(self._group_members(entry, prefix))} member(s)")
        return "created"

    def create_group_devices(self, folder_id):
        """Discover & Create: a device for every group that has none yet,
        except those the Never Create list names (v2.21.0)."""
        counts = {"created": 0, "skipped": 0, "error": 0, "exists": 0, "never": 0}
        existing = self._group_devices()
        for prefix, groups in self.bridge_groups.items():
            for gid, entry in groups.items():
                if (prefix, gid) in existing:
                    counts["exists"] += 1
                    continue
                if not entry.get("members"):
                    counts["skipped"] += 1
                    continue
                if self._never_create(prefix, self._group_name(entry), what="group"):
                    counts["never"] += 1
                    continue
                counts[self._create_group_device(entry, prefix, folder_id)] += 1
        return counts

    def _refresh_group_devices(self, prefix):
        """Bring every group device on this bridge up to date: its name if
        the group was renamed in zigbee2mqtt, its members, and for a light
        group the colour abilities of its members and its on/off state
        (finding 26).

        A group the bridge's list no longer has is marked gone and lets go of
        its name, and one that comes back is used again (finding 27). That is
        judged only once this bridge's group list has arrived: before then
        nothing is known, and this also runs on every device list.
        """
        groups = self.bridge_groups.get(prefix)
        for (dev_prefix, gid), dev in self._group_devices(prefix).items():
            entry = (groups or {}).get(gid)
            try:
                if entry is None:
                    if groups is not None and getattr(dev, "enabled", True):
                        self._group_gone(dev, prefix)
                    continue
                self._group_back(dev, prefix)
                self._refresh_group_device(dev, entry, prefix)
                if getattr(dev, "enabled", True):
                    self._seed_group_state(indigo.devices[dev.id], automatic=True)
            except Exception as e:
                self.exception_handler(e, log_failing_statement=True,
                                       context=f"group device '{dev.name}'")

    # ── A group zigbee2mqtt no longer has (finding 27) ───────────────────────

    def _group_is_gone(self, dev):
        with self.maps_lock:
            return dev.id in self._groups_gone

    def _group_gone(self, dev, prefix):
        """The group is not in its bridge's list: let go of its name, so a
        device zigbee2mqtt later gives that name gets its messages, mark the
        device, and say so once until it comes back."""
        fname = (dev.ownerProps.get("friendly_name") or "").strip()
        with self.maps_lock:
            held = bool(fname) and self.friendly_name_map.get((prefix, fname)) == dev.id
            if held:
                self.friendly_name_map.pop((prefix, fname), None)
            first = dev.id not in self._groups_gone
            self._groups_gone[dev.id] = prefix
            self._group_live_conn.pop(dev.id, None)
        if held:
            self._hand_route_back(dev, prefix=prefix, fname=fname,
                                  reason="is a group zigbee2mqtt no longer has")
        if getattr(dev, "errorState", "") != GONE_ERROR:
            try:
                dev.setErrorStateOnServer(GONE_ERROR)
            except Exception as e:
                self.exception_handler(e, log_failing_statement=True,
                                       context=f"marking group '{dev.name}'")
        if first:
            log(f"{dev.name}: zigbee2mqtt on '{self._bridge_label(prefix)}' no longer has the group "
                f"'{fname}', so this device sends and receives nothing. Delete "
                f"it, or make the group again in zigbee2mqtt.", level="WARNING")

    def _group_back(self, dev, prefix):
        """The group is in its bridge's list: clear a gone mark, from this
        run or an earlier one, and take its name back if nothing else has."""
        with self.maps_lock:
            was_gone = self._groups_gone.pop(dev.id, None) is not None
        if getattr(dev, "errorState", "") == GONE_ERROR:
            try:
                dev.setErrorStateOnServer(None)
            except Exception as e:
                self.exception_handler(e, log_failing_statement=True,
                                       context=f"clearing group '{dev.name}'")
        if not was_gone:
            return
        fname = (dev.ownerProps.get("friendly_name") or "").strip()
        if fname and getattr(dev, "enabled", True):
            with self.maps_lock:
                self.friendly_name_map.setdefault((prefix, fname), dev.id)
        log(f"{dev.name}: zigbee2mqtt on '{self._bridge_label(prefix)}' has the group '{fname}' "
            f"again, so this device is used again.")

    def _refresh_group_device(self, dev, entry, prefix):
        old_fname = dev.ownerProps.get("friendly_name", "")
        new_fname = str(entry.get("friendly_name") or old_fname)
        kind, caps = self._group_kind(entry, prefix)
        changes = {}
        if new_fname != old_fname:
            changes["friendly_name"] = new_fname
        if dev.deviceTypeId == GROUP_LIGHT and kind == GROUP_LIGHT:
            for key in ("has_color", "has_color_temp"):
                if bool(dev.ownerProps.get(key)) != caps[key]:
                    changes[key] = caps[key]
        if ("friendly_name" in changes and dev.name == old_fname
                and new_fname not in indigo.devices):
            # The Indigo name goes BEFORE the props (v2.25.1): the props change
            # restarts the device, and a start handed a copy without the new
            # name saved the old one back (seen live, 09-12-2026).
            renamed_from = self._rename_indigo_device(
                dev.id, old_fname, new_fname, still_follows="it still follows the group")
        else:
            renamed_from = None
        if changes:
            with self.props_lock:
                props = dict(indigo.devices[dev.id].pluginProps)
                props.update(changes)
                if "has_color" in changes or "has_color_temp" in changes:
                    props.update(self._compute_light_native_flags(
                        bool(props.get("has_color")), bool(props.get("has_color_temp"))))
                dev.replacePluginPropsOnServer(props)
            if renamed_from is not None:
                self._keep_indigo_rename(dev.id, renamed_from, new_fname)
            dev = indigo.devices[dev.id]
        if "friendly_name" in changes:
            with self.maps_lock:
                # Only this group's own entry: a device zigbee2mqtt has since
                # given the old name may hold it (finding 27).
                if self.friendly_name_map.get((prefix, old_fname)) == dev.id:
                    self.friendly_name_map.pop((prefix, old_fname), None)
                self.friendly_name_map[(prefix, new_fname)] = dev.id
            log(f"Group renamed in zigbee2mqtt: '{old_fname}' -> '{new_fname}'")
        names = self._group_member_names(entry, prefix)
        self._apply_updates(dev, [("memberCount", len(names), str(len(names))),
                                  ("members", ", ".join(names)),
                                  ("scenes", self._scene_summary(dev))])

    def _group_member_names(self, entry, prefix):
        names = []
        for ieee, data in self._group_members(entry, prefix):
            with self.maps_lock:
                dev_id = self.ieee_map.get(ieee)
            name = None
            if dev_id is not None:
                try:
                    name = indigo.devices[dev_id].name
                except KeyError:
                    name = None
            names.append(name or (data or {}).get("friendly_name") or ieee)
        return sorted(names, key=str.lower)

    # ── Running a group device ───────────────────────────────────────────────

    def _start_group(self, dev):
        """deviceStartComm for a group: route its topic to it, and show a state.

        It is never sent /get (a group has no state of its own to report), so
        it starts from its members until zigbee2mqtt next publishes one.
        """
        fname = (dev.ownerProps.get("friendly_name") or "").strip()
        if not fname:
            log(f"Group device '{dev.name}' has no friendly_name — skipping",
                level="WARNING")
            return
        prefix = self._device_prefix(dev)
        groups = self.bridge_groups.get(prefix)
        if groups is not None and self._group_id(dev) not in groups:
            # Its bridge's list is here and has no such group: it must not
            # take a name zigbee2mqtt may have given a device (finding 27).
            self._group_gone(dev, prefix)
        else:
            with self.maps_lock:
                self.friendly_name_map[(prefix, fname)] = dev.id
        self._apply_indigo_subtype(dev)
        if dev.deviceTypeId == GROUP_LIGHT:
            self._apply_light_capabilities(dev)
        # v2.15.0 added "scenes" — register it on group devices made by 2.14.0.
        dev = self._refresh_state_list_if_missing(dev, ("scenes",))
        # v2.23.0: a group can fail to take a command too.
        dev = self._refresh_state_list_if_missing(
            dev, ("lastCommandProblem", "lastCommandProblemTime"), quiet=True)
        self._ensure_device_states(dev)
        self._keep_churn_out_of_sql_logger(dev)
        self._seed_group_state(dev)
        # A group's availability can arrive before it is started (v2.20.1).
        self._clear_leftover_link_mark(dev)   # v2.20.2
        self._replay_cached_availability(dev, self._device_prefix(dev), fname)

    @staticmethod
    def _group_id(dev):
        try:
            return int(dev.ownerProps.get("group_id"))
        except (TypeError, ValueError):
            return None

    def _seed_group_state(self, dev, announce=False, automatic=False):
        """On when any member is on, off only when every one is off:
        zigbee2mqtt's own rule, from the members' Indigo devices.

        A member that is offline (any error state) or has no on/off state
        says nothing about the group, and with no member to go by the state
        is left as it was (finding 90). An automatic call, when the group
        list arrives or a member changes, does nothing once zigbee2mqtt has
        published the group's own state live on this connection, which is
        the better word (finding 26). Only a change is written.
        """
        if automatic and self._group_heard_live(dev):
            return
        prefix = self._device_prefix(dev)
        gid = self._group_id(dev)
        entry = (self.bridge_groups.get(prefix) or {}).get(gid) if gid is not None else None
        if entry is None:
            if announce:
                log(f"{dev.name}: its members are not known yet, so its state "
                    f"cannot be worked out. It follows zigbee2mqtt from the next "
                    f"change.")
            return
        states = []
        for ieee, _data in self._group_members(entry, prefix):
            with self.maps_lock:
                dev_id = self.ieee_map.get(ieee)
            try:
                member = indigo.devices[dev_id]
            except (KeyError, TypeError):
                continue
            on = getattr(member, "onState", None)
            if getattr(member, "errorState", "") or not isinstance(on, bool):
                continue
            states.append(on)
        if not states:
            if announce:
                log(f"{dev.name}: none of its members is answering just now, so "
                    f"its state was left as it was.")
            return
        on = any(states)
        if dev.states.get("onOffState") != on:
            self._apply_updates(dev, [("onOffState", on, "on" if on else "off")])
        if announce:
            log_activity(self, f'"{dev.name}": a group has no state of its own to '
                               f'ask for, so it was worked out from its members: '
                               f'{"on" if on else "off"}')

    # ── Who has the better word on a group's state (finding 26) ──────────────

    def _note_group_heard(self, dev):
        """zigbee2mqtt published the group's own state live."""
        seq = self._conn_seq
        if seq is not None:
            with self.maps_lock:
                self._group_live_conn[dev.id] = seq

    def _group_heard_live(self, dev):
        seq = self._conn_seq
        with self.maps_lock:
            return seq is not None and self._group_live_conn.get(dev.id) == seq

    def _forget_group_publishes(self, prefix):
        """zigbee2mqtt on `prefix` has come back: what it published before
        may be out of date, so the members decide again."""
        for (_prefix, _gid), dev in self._group_devices(prefix).items():
            with self.maps_lock:
                self._group_live_conn.pop(dev.id, None)

    def _member_on_off_written(self, dev):
        """A device's on/off state was written: work out again every group
        it is a member of."""
        if is_group(dev) or not self.bridge_groups:
            return
        ieee = str(dev.ownerProps.get("ieee_address") or "").strip()
        if not ieee:
            return
        with self.maps_lock:
            if self.ieee_map.get(ieee) != dev.id:
                return            # a split-out channel or a copy: not the radio
        prefix = self._device_prefix(dev)
        gids = {gid for gid, entry in (self.bridge_groups.get(prefix) or {}).items()
                if any(str((m or {}).get("ieee_address") or "") == ieee
                       for m in entry.get("members") or [])}
        if not gids:
            return
        for (_prefix, gid), group in self._group_devices(prefix).items():
            if gid in gids and getattr(group, "enabled", True) \
                    and not self._group_is_gone(group):
                try:
                    self._seed_group_state(group, automatic=True)
                except Exception as e:
                    self.exception_handler(e, log_failing_statement=True,
                                           context=f"group device '{group.name}'")
