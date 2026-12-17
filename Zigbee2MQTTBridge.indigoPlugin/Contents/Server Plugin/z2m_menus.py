#! /usr/bin/env python
# -*- coding: utf-8 -*-
# Filename:    z2m_menus.py
# Description: Plugins-menu callbacks: discovery, coordinator creation, capability
#              refresh, the orphan and network-health reports, pairing and the
#              diagnostic banner.
#
#              A mixin on Plugin, extracted in v2.2.0 when plugin.py had grown
#              past 5,000 lines. `self` is the Plugin instance throughout, so
#              class attributes and the other mixins' methods resolve through
#              the MRO exactly as they did before the split.
# Author:      CliveS & Claude Opus 5
# Date:        14-08-2026
# Version:     1.0

import z2m_helpers

try:
    import indigo  # noqa: F401  — injected by the plugin host at runtime
except ImportError:
    indigo = None

import os as _os
import sys as _sys
import time

_sys.path.insert(0, _os.getcwd())
try:
    from plugin_utils import log_startup_banner
except ImportError:
    log_startup_banner = None

from z2m_groups import is_group
from z2m_replace_marks import MADE_PROP, is_replaced
from z2m_secondary import is_secondary
from z2m_link_health import NOT_ANSWERING
from z2m_detection import (
    _build_capabilities_display, _detect_contact_sensor_capabilities,
    _detect_device_type, _detect_light_capabilities, _interview_gave_up,
    _interview_unfinished,
    _detect_occupancy_sensor_capabilities, _detect_relay_capabilities,
    _detect_sensor_capabilities, _detect_temperature_sensor_capabilities,
    _detect_soil_sensor_capabilities,
    _detect_water_leak_sensor_capabilities,
)

# zigbee2mqtt's longest pairing window, in seconds.
PERMIT_JOIN_SECONDS = 254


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


class MenusMixin:
    """See the file header above."""

    # ── Menu callbacks ────────────────────────────────────────────────────────

    def _get_existing_friendly_names(self):
        """Return a set of (mqtt_prefix, friendly_name) for all active devices
        owned by this plugin. Prefix-qualified (v1.9.22) so a name reused on the
        other bridge doesn't block that bridge's device from being created."""
        names = set()
        for dev in indigo.devices.iter(self.pluginId):
            # A copy retired by Replace a Device keeps a name zigbee2mqtt may
            # give to another device later; it must not block that one.
            if is_replaced(dev):
                continue
            fn = dev.pluginProps.get("friendly_name", "")
            if fn:
                names.add((self._device_prefix(dev), fn))
        return names

    def _existing_radios(self):
        """{IEEE address: Indigo device name} for every radio this plugin has
        a device for, enabled or not (deep review 07-12-2026, finding 85).

        'Already exists' was decided by name alone. A device renamed in
        zigbee2mqtt while its Indigo device was disabled is not followed (a
        disabled device is in no map), so Discover & Create made a second
        device for the same radio and the first, which every trigger and
        script points at, went quietly stale. Split-out devices, channels and
        groups carry no radio of their own and are left out.
        """
        radios = {}
        for dev in indigo.devices.iter(self.pluginId):
            if (dev.deviceTypeId == "z2mCoordinator" or is_secondary(dev)
                    or is_group(dev) or is_replaced(dev)):
                continue
            ieee = (dev.pluginProps.get("ieee_address") or "").strip()
            if ieee:
                radios.setdefault(ieee, dev.name)
        return radios

    @staticmethod
    def _free_device_name(fname, prefix):
        """An Indigo name for a new device: the zigbee2mqtt name, or, when
        Indigo already has a device called that, the name with its bridge and
        then a number (finding 83). Indigo refuses a second device of the same
        name, so a garage device named like any other device in the house
        could never be created. Routing is by the friendly_name prop, never
        by this name."""
        if fname not in indigo.devices:
            return fname
        base = f"{fname} ({prefix})"
        name, i = base, 2
        while name in indigo.devices:
            name = f"{base} #{i}"
            i += 1
        return name

    def _try_create_device(self, device_data, folder_id, existing_names,
                           existing_radios=None):
        """Attempt to create a single Indigo device from Z2M device_data.

        Returns one of: 'created', 'exists', 'coordinator', 'no_definition',
        'never' (on the Never Create list, v2.21.0), 'error'.
        existing_names is a set of (prefix, friendly_name) tuples, updated
        in-place when a device is successfully created. existing_radios is
        the {IEEE: Indigo name} of _existing_radios, read here when the caller
        has not passed one, and updated in place likewise.
        """
        fname  = device_data.get("friendly_name", "")
        d_type = device_data.get("type", "")
        d_prefix = device_data.get("_mqtt_prefix", self._topic_prefix())

        if d_type == "Coordinator":
            return "coordinator"
        if (d_prefix, fname) in existing_names:
            return "exists"
        if existing_radios is None:
            existing_radios = self._existing_radios()
        ieee = (device_data.get("ieee_address") or "").strip()
        if ieee and ieee in existing_radios:
            log(f"  not creating '{fname}': the Indigo device "
                f"'{existing_radios[ieee]}' is already this radio ({ieee}) under "
                f"another zigbee2mqtt name. If it was renamed in zigbee2mqtt "
                f"while that device was disabled, put '{fname}' in its "
                f"Friendly Name and enable it.", level="WARNING")
            return "exists"
        # The Never Create list (v2.21.0). Checked after "exists", so it can
        # never touch a device Indigo already has, and before the interview,
        # so a device the user never wants is not warned about either.
        if self._never_create(d_prefix, fname, ieee):
            return "never"

        definition = device_data.get("definition")
        if _interview_unfinished(device_data):
            if _interview_gave_up(device_data):
                log(f"  skip: zigbee2mqtt could not finish interviewing "
                    f"'{fname}'. Interview it again with Plugins, Zigbee2MQTT "
                    f"Bridge, Interview a Device Again..., or pair it again, "
                    f"then run Discover & Create Devices.",
                    level="WARNING")
            else:
                log(f"  skip (not yet interviewed by z2m): {fname}", level="WARNING")
            return "no_definition"

        try:
            # Detection/props-build INSIDE the guard (v1.9.22): a malformed or
            # schema-shifted definition used to raise out of these helpers and
            # abort the WHOLE Discover & Create pass / auto-create batch — one
            # bad device must cost only itself.
            exposes        = definition.get("exposes", [])
            device_type_id = _detect_device_type(exposes, model=definition.get("model", ""))
            plugin_props   = self._build_plugin_props(device_type_id, device_data, definition, exposes)
            plugin_props["mqtt_prefix"] = device_data.get("_mqtt_prefix", self._topic_prefix())
            # When the plugin made it (v2.25.0): Replace a Device takes over
            # the radio of a device made for it only while it is this new.
            plugin_props[MADE_PROP] = int(time.time())
            name = self._free_device_name(fname, d_prefix)
            # Its first deviceStartComm labels the readings 'Not reported
            # yet' (findings 79, 123). Noted BEFORE the create, because Indigo
            # may start the device before create() returns.
            self._note_new_device(d_prefix, fname)
            new_dev = indigo.device.create(
                protocol=indigo.kProtocol.Plugin,
                name=name,
                pluginId=self.pluginId,
                deviceTypeId=device_type_id,
                folder=folder_id,
                props=plugin_props,
            )
            vendor = definition.get("vendor", "")
            model  = definition.get("model", "")
            log(f"  created {device_type_id}: '{new_dev.name}'"
                + (f" ({vendor} {model})" if vendor or model else ""))
            if name != fname:
                log(f"  Indigo already has a device called '{fname}', so the "
                    f"new one is named '{name}'. Rename it as you like: it "
                    f"follows zigbee2mqtt by its Friendly Name setting.")
            existing_names.add((d_prefix, fname))  # prevent duplicate creation within same pass
            if ieee:
                existing_radios[ieee] = new_dev.name
            return "created"
        except Exception as e:
            self._forget_new_device(d_prefix, fname)
            log(f"  error creating '{fname}': {e}", level="ERROR")
            return "error"

    def discover_create_devices(self, valuesDict=None, typeId=None):
        """Scan the bridge device cache and create an Indigo device for every
        Z2M device not already in Indigo, except those on the Never Create
        list. New devices land in the Folder for New Devices setting's folder,
        'Zigbee2MQTT' unless changed (created if absent). It runs whether or
        not Create New Devices by Themselves is on.
        """
        if not self.bridge_devices:
            log("No bridge device data yet. "
                "Wait for MQTT connection then use Refresh Device List, or wait ~10s.",
                level="WARNING")
            return

        folder_id       = self._ensure_device_folder(self._new_device_folder_name())
        existing_names  = self._get_existing_friendly_names()
        existing_radios = self._existing_radios()

        counts = {"created": 0, "exists": 0, "coordinator": 0,
                  "no_definition": 0, "never": 0, "error": 0}
        for device_data in self.bridge_devices.values():
            result = self._try_create_device(device_data, folder_id, existing_names,
                                             existing_radios)
            counts[result] += 1
            if result == "exists" and self.debug:
                log(f"  skip (exists): {device_data.get('friendly_name', '?')}")

        # zigbee2mqtt groups become devices too (v2.14.0).
        groups = self.create_group_devices(folder_id)

        parts = [f"{counts['created']} created",
                 f"{counts['exists']} already existed"]
        if groups["created"] or groups["exists"]:
            parts.append(f"{groups['created']} group(s) created, "
                         f"{groups['exists']} already existed")
        if groups["skipped"]:
            parts.append(f"{groups['skipped']} group(s) with no lights or "
                         f"switches skipped")
        if groups["error"]:
            parts.append(f"{groups['error']} group error(s)")
        if counts["coordinator"]:
            parts.append(f"{counts['coordinator']} coordinator(s) skipped")
        if counts["no_definition"]:
            parts.append(f"{counts['no_definition']} device(s) zigbee2mqtt has "
                         f"not finished interviewing skipped")
        never = counts["never"] + groups.get("never", 0)
        if never:
            parts.append(f"{never} on the Never Create list skipped")
        if counts["error"]:
            parts.append(f"{counts['error']} error(s)")
        log(f"Discover & Create complete: {', '.join(parts)}")

    def create_coordinator_devices(self, valuesDict=None, typeId=None):
        """Create a z2mCoordinator device for every configured MQTT prefix
        that doesn't already have one, however many there are (v2.25.0).
        Names are 'Z2M Bridge (<prefix>)': the topic, not the network's name,
        so a device made before a name was given is named the same way."""
        folder_id = self._ensure_device_folder(self._new_device_folder_name())
        prefixes  = self._bridge_prefixes()

        created = 0
        existed = 0
        for prefix in prefixes:
            if prefix in self.coordinator_map:
                log(f"  exists: coordinator for prefix '{prefix}'")
                existed += 1
                continue
            name = f"Z2M Bridge ({prefix})"
            # Avoid duplicate name collision
            base = name
            i = 2
            while name in indigo.devices:
                name = f"{base} #{i}"
                i += 1
            try:
                new_dev = indigo.device.create(
                    protocol     = indigo.kProtocol.Plugin,
                    address      = prefix,
                    name         = name,
                    description  = f"Z2M bridge / coordinator status — prefix {prefix}",
                    pluginId     = self.pluginId,
                    deviceTypeId = "z2mCoordinator",
                    folder       = folder_id,
                    props        = {"mqtt_prefix": prefix},
                )
                log(f"  created coordinator: '{new_dev.name}' (prefix={prefix})")
                created += 1
            except Exception as e:
                self.exception_handler(e, log_failing_statement=True,
                                       context=f"create coordinator for '{prefix}'")
        log(f"Create Coordinator Devices complete: {created} created, {existed} already existed")

    def refresh_bridge_devices(self, valuesDict=None, typeId=None):
        """Menu item: have the broker resend the retained device list.

        zigbee2mqtt has no request for the list (see _replay_retained), so
        this re-subscribes, which makes the broker send it again. A list that
        never comes is reported by _check_device_list_wait.
        """
        # The wait starts before the re-subscribe, so a list that comes back
        # at once cannot arrive before it and leave a false warning (finding
        # 149). A prefix that was not re-subscribed waits for nothing.
        wanted = list(self._subscribed_prefixes or ())
        self._await_device_list(wanted)
        prefixes = self._replay_retained()
        for prefix in wanted:
            if prefix not in prefixes:
                self._device_list_wait.pop(prefix, None)
        if not prefixes:
            log("Cannot refresh the device list: the plugin is not connected "
                "to the MQTT broker.", level="WARNING")
            return
        log(f"Asked the MQTT broker to send the device list again for "
            f"{' and '.join(prefixes)}.")

    _CAP_DETECTORS = {
        "z2mLight":             _detect_light_capabilities,
        "z2mContactSensor":     _detect_contact_sensor_capabilities,
        "z2mOccupancySensor":   _detect_occupancy_sensor_capabilities,
        "z2mWaterLeakSensor":   _detect_water_leak_sensor_capabilities,
        "z2mTemperatureSensor": _detect_temperature_sensor_capabilities,
        "z2mSoilSensor":        _detect_soil_sensor_capabilities,
        "z2mSensor":            _detect_sensor_capabilities,
        "z2mRelay":             _detect_relay_capabilities,
    }

    def refresh_device_capabilities(self, valuesDict=None, typeId=None):
        """Menu item: re-detect has_* / capabilities_display for every existing
        Z2M Indigo device by re-running the per-type capability detector against
        the live exposes in self.bridge_devices. Then re-apply the Indigo subType
        so devices created before a capability landed (or before z2mSensor
        subType backfill arrived in v1.8.0/1.9.1) get their flags + subType
        corrected without delete-and-recreate. Idempotent.
        """
        if not self.bridge_devices:
            log("No bridge device data yet — wait for MQTT or run "
                "'Refresh Device List from MQTT' first.", level="WARNING")
            return

        # Index bridge cache by both ieee and (prefix, friendly_name) for fast
        # lookup — the fname fallback is prefix-qualified (v1.9.22) so a name
        # shared across the two bridges can't resolve to the wrong entry.
        by_ieee = {}
        by_fname = {}
        for d in self.bridge_devices.values():
            ieee = (d.get("ieee_address") or "").strip()
            fn   = (d.get("friendly_name") or "").strip()
            if ieee:
                by_ieee[ieee] = d
            if fn:
                by_fname[(d.get("_mqtt_prefix", self._topic_prefix()), fn)] = d

        changed = unchanged = missing = no_def = skipped = disabled = 0
        for dev in indigo.devices.iter(self.pluginId):
            type_id = dev.deviceTypeId
            if type_id == "z2mCoordinator":
                skipped += 1
                continue

            detector = self._CAP_DETECTORS.get(type_id)
            if type_id == "z2mThermostat":
                # v2.25.0: cooling, presets and fan modes, where the
                # definition lists them. A thermostat with nothing to gain or
                # lose is passed over exactly as it always was.
                data = by_ieee.get((dev.pluginProps.get("ieee_address") or "").strip())
                if data is None:
                    data = by_fname.get((
                        self._device_prefix(dev),
                        (dev.pluginProps.get("friendly_name") or "").strip()))
                try:
                    updated = self._refresh_thermostat_extras(dev, data)
                except Exception as e:
                    self.exception_handler(e, log_failing_statement=True,
                                           context=f"refresh caps for {dev.name}")
                    updated = False
                if updated:
                    changed += 1
                    continue
            if detector is None:
                # No capability detector for this type (z2mRepeater, z2mCover,
                # z2mButton handled inline at create time). Still re-apply
                # subType in case it's missing.
                self._apply_indigo_subtype(dev)
                skipped += 1
                continue

            props = dev.pluginProps
            ieee  = (props.get("ieee_address") or "").strip()
            fname = (props.get("friendly_name") or "").strip()

            data = by_ieee.get(ieee) if ieee else None
            if data is None and fname:
                data = by_fname.get((self._device_prefix(dev), fname))

            if data is None:
                if self._disabled_in_zigbee2mqtt(dev):
                    # Still paired, only switched off there (finding 146).
                    log(f"  {dev.name}: disabled in zigbee2mqtt - skipping")
                    disabled += 1
                    continue
                log(f"  {dev.name}: not in bridge cache (ieee={ieee or '?'}, "
                    f"fname={fname or '?'}) — skipping", level="WARNING")
                missing += 1
                continue

            # The same gate as creation (finding 21). After a failed interview
            # zigbee2mqtt publishes a stand-in definition that exposes link
            # quality and nothing else: read as the truth, it stripped colour
            # from a bulb and power from a plug, and no restart put them back.
            definition = data.get("definition")
            if _interview_unfinished(data):
                log(f"  {dev.name}: zigbee2mqtt has not finished interviewing "
                    f"it - skipping, its capabilities are left as they are",
                    level="WARNING")
                no_def += 1
                continue

            exposes = definition.get("exposes", []) or []
            try:
                caps = detector(exposes)
            except Exception as e:
                self.exception_handler(e, log_failing_statement=True,
                                       context=f"refresh caps for {dev.name}")
                continue

            # Build the full set of target props in one dict, then diff in one pass.
            # For z2mLight we add the Indigo-native colour flags using the SAME
            # helper as _apply_light_capabilities to prevent the two paths drifting
            # apart (would cause a deviceStartComm <-> refresh flip-flop).
            target = dict(caps)
            if type_id == "z2mLight":
                target.update(self._compute_light_native_flags(
                    caps.get("has_color",      False),
                    caps.get("has_color_temp", False),
                ))

            # Backfill power_source onto devices created before v2.2.0 stored
            # it. Only when zigbee2mqtt actually reports one — writing an empty
            # string would look like a deliberate "unknown" rather than an
            # absent field, and the mains check reads it either way.
            reported_source = data.get("power_source")
            if reported_source:
                target["power_source"] = reported_source

            new_props = dict(props)
            diffs = []
            for k, v in target.items():
                old = new_props.get(k)
                if old != v:
                    diffs.append((k, old, v))
                    new_props[k] = v

            if diffs:
                # Only worth rebuilding capabilities_display if a capability flag
                # actually changed — skips ~50 string-format calls on a no-op refresh.
                new_display = _build_capabilities_display(type_id, new_props)
                if new_props.get("capabilities_display") != new_display:
                    diffs.append(("capabilities_display",
                                  new_props.get("capabilities_display"),
                                  new_display))
                    new_props["capabilities_display"] = new_display

            if diffs:
                try:
                    # Merge ONLY the diff keys onto a fresh read under the props
                    # lock — the consumer thread may have written seenDynamicKeys
                    # between this loop's earlier read and now, and replacing
                    # with the stale full dict would silently drop that (v1.9.23).
                    with self.props_lock:
                        fresh = dict(indigo.devices[dev.id].pluginProps)
                        for k, _old, new_val in diffs:
                            fresh[k] = new_val
                        dev.replacePluginPropsOnServer(fresh)
                except Exception as e:
                    self.exception_handler(e, log_failing_statement=True,
                                           context=f"replacePluginProps {dev.name}")
                    continue
                # Re-fetch so _apply_indigo_subtype sees the new props
                refreshed = indigo.devices[dev.id]
                old_subtype = refreshed.subType
                self._apply_indigo_subtype(refreshed)
                refreshed = indigo.devices[refreshed.id]
                summary = ", ".join(
                    f"{k}: {old!r}->{new!r}" for k, old, new in diffs
                )
                subtype_note = ""
                if refreshed.subType != old_subtype:
                    subtype_note = f"; subType {old_subtype or '∅'!r}->{refreshed.subType!r}"
                log(f"  {dev.name}: updated [{summary}]{subtype_note}")
                changed += 1
            else:
                # Props unchanged, but subType might still need backfilling
                old_subtype = dev.subType
                self._apply_indigo_subtype(dev)
                refreshed = indigo.devices[dev.id]
                if refreshed.subType != old_subtype:
                    log(f"  {dev.name}: no capability changes; "
                        f"subType {old_subtype or '∅'!r}->{refreshed.subType!r}")
                    changed += 1
                else:
                    if self.debug:
                        log(f"  {dev.name}: no change")
                    unchanged += 1

        parts = [f"{changed} updated", f"{unchanged} unchanged"]
        if missing:
            parts.append(f"{missing} not in bridge cache")
        if no_def:
            parts.append(f"{no_def} not interviewed by zigbee2mqtt yet")
        if disabled:
            parts.append(f"{disabled} disabled in zigbee2mqtt")
        if skipped:
            parts.append(f"{skipped} skipped (no detector)")
        log(f"Refresh Device Capabilities complete: {', '.join(parts)}")

    def _banner_extras(self):
        """One source of truth for the diagnostic banner lines — used by both
        showPluginInfo and Test MQTT Connection (estate convention)."""
        z2m_count = sum(1 for _ in indigo.devices.iter(self.pluginId))
        # A message received, never a connect or a rebuild (finding 110).
        last_msg = self.last_msg_ts
        last_msg_text = ("none yet" if last_msg is None
                         else f"{time.time() - last_msg:.0f}s ago")
        extras = [
            ("MQTT Broker:", f"{self._effective_broker()}:{self._effective_port()}"),
        ]
        # Every network, each with its name where it has one (v2.25.0). The
        # main prefix keeps its heading whatever it holds, the others are
        # numbered from "Second Prefix:" as they always were.
        def shown(prefix):
            name = self._bridge_label(prefix)
            return prefix if name == prefix else f"{prefix} ({name})"
        main = self._topic_prefix()
        extras.append(("Topic Prefix:", shown(main)))
        others = [prefix for prefix in self._bridge_prefixes() if prefix != main]
        for number, prefix in enumerate(others, start=2):
            heading = "Second Prefix:" if number == 2 else f"Prefix {number}:"
            extras.append((heading, shown(prefix)))
        # zigbee2mqtt's version and the coordinator's type and firmware, per
        # bridge, from bridge/info (v2.21.0).
        for prefix in self._bridge_prefixes():
            extras.append((f"Z2M {prefix}:", self._versions_extra(prefix)))
        extras += [
            ("MQTT Status:", "connected" if self.mqtt_connected else "disconnected"),
            ("Last Message:", last_msg_text),
            ("Queue Depth:", str(self.msg_queue.qsize())),
            ("Silence Limit:", f"{self._silence_limit()}s"),
            ("Bridge Devices Cached:", str(len(self.bridge_devices))),
            ("Z2M Indigo Devices:", str(z2m_count)),
            ("Timestamps in Log:", "ON" if self.timestamp_enabled else "OFF"),
        ]
        return extras

    def showPluginInfo(self, valuesDict=None, typeId=None):
        if log_startup_banner:
            log_startup_banner(self.pluginId, self.pluginDisplayName, self.pluginVersion,
                               extras=self._banner_extras())
        else:
            indigo.server.log(f"{self.pluginDisplayName} v{self.pluginVersion}")

    def testMqttConnection(self, valuesDict=None, typeId=None):
        """Menu: full banner + live connection checks in one log dump (estate
        convention — exactly what a user pastes into a forum support post).
        v1.10.0."""
        # Always dump the full banner first so the environment and the test
        # result land together.
        self.showPluginInfo()
        problems = []
        if not self._effective_broker():
            problems.append("no broker configured (IndigoSecrets.MQTT_BROKER "
                            "or the config dialog)")
        if self.mqtt_client is None:
            problems.append("MQTT client not started")
        if not self.mqtt_connected:
            problems.append("not connected to the broker")
        # Traffic means a message received on this connection, not the
        # connect itself, which also restarts the watchdog's clock (110).
        if self.mqtt_connected:
            if self.last_msg_ts is None or self._msg_count <= self._msg_count_at_connect:
                problems.append("connected, but no message has arrived since it "
                                "connected")
            else:
                rx_age = time.time() - self.last_msg_ts
                if rx_age > self._silence_limit():
                    problems.append(f"connected but silent for {rx_age:.0f}s "
                                    f"(limit {self._silence_limit()}s)")
        for prefix in self._bridge_prefixes():
            state = self._bridge_state_cache.get(prefix)
            if state == NOT_ANSWERING:
                problems.append(f"bridge '{self._bridge_label(prefix)}' does not answer a health check")
            elif state and state != "online":
                problems.append(f"bridge '{self._bridge_label(prefix)}' reports {state}")
            elif prefix in self._unconfirmed_online:
                # Only the broker's retained "online" so far, which outlives a
                # dead zigbee2mqtt (deep review 07-12-2026).
                problems.append(f"bridge '{self._bridge_label(prefix)}' has not been heard since "
                                f"the plugin connected")
            elif state is None:
                problems.append(f"no bridge/state seen yet from '{self._bridge_label(prefix)}'")
            avail_problem = self._availability_problem(prefix)   # v2.19.0
            if avail_problem:
                problems.append(avail_problem)
            problems += self._settings_problems(prefix)          # v2.21.0
        # zigbee2mqtt's own settings, one plain line each per bridge, read
        # from the bridge/info the plugin already holds (v2.21.0).
        for prefix in self._bridge_prefixes():
            for _verdict, text in self._settings_check_lines(prefix):
                self.logger.info(f"Bridge '{self._bridge_label(prefix)}': {text}")
        if problems:
            for p in problems:
                self.logger.error(f"Connection test FAILED — {p}")
        else:
            self.logger.info("Connection test PASSED — broker connected, "
                             "traffic flowing, all bridges online")

    def report_orphaned_devices(self, valuesDict=None, typeId=None):
        """Menu: list Indigo devices this plugin owns whose z2m device no
        longer exists in the bridge cache (removed/re-paired in z2m). Report
        only — never deletes (v1.10.0)."""
        if not self.bridge_devices:
            log("No bridge device data yet: wait for MQTT or run "
                "'Refresh Device List from MQTT' first.", level="WARNING")
            return
        known_ieee  = {ieee for ieee in self.bridge_devices}
        known_fname = {(d.get("_mqtt_prefix", self._topic_prefix()),
                        (d.get("friendly_name") or "").strip())
                       for d in self.bridge_devices.values()}
        configured = set(self._bridge_prefixes())
        orphans  = []
        disabled = []
        waiting  = {}       # prefix -> devices not judged, its list not here yet
        for dev in indigo.devices.iter(self.pluginId):
            # Nothing is skipped here but the coordinator, on purpose: a
            # secondary or a copy Replace a Device retired that is no longer
            # in zigbee2mqtt is as much an orphan as any other device.
            if dev.deviceTypeId == "z2mCoordinator":
                continue
            ieee  = (dev.pluginProps.get("ieee_address") or "").strip()
            fname = (dev.pluginProps.get("friendly_name") or "").strip()
            key   = (self._device_prefix(dev), fname)
            if is_group(dev):
                # A group is known by its id, not an IEEE (v2.14.0). Until
                # that bridge's group list has arrived it cannot be judged.
                groups = self.bridge_groups.get(self._device_prefix(dev))
                try:
                    gid = int(dev.pluginProps.get("group_id"))
                except (TypeError, ValueError):
                    gid = None
                if groups is None or gid in groups:
                    continue
                orphans.append((dev.name, f"group {gid}", fname or "-"))
                continue
            if key[0] in configured and key[0] not in self._device_baseline:
                # That bridge's device list has not arrived since the plugin
                # started, so nothing on it can be judged yet (finding 101).
                waiting[key[0]] = waiting.get(key[0], 0) + 1
                continue
            if ieee and ieee in known_ieee:
                continue
            if ieee and ieee in self._coordinator_ieees:
                continue   # the bridge's own radio — excluded from the cache by design
            if not ieee and key in known_fname:
                continue
            if self._disabled_in_zigbee2mqtt(dev):
                # Switched off in zigbee2mqtt, not removed (finding 146): it
                # is still paired, and deleting its Indigo device would lose
                # the id every trigger and script points at.
                disabled.append((dev.name, ieee or "-", fname or "-"))
                continue
            orphans.append((dev.name, ieee or "-", fname or "-"))
        for prefix in sorted(waiting):
            count = waiting[prefix]
            those = "1 device on it was" if count == 1 else f"{count} devices on it were"
            log(f"zigbee2mqtt on '{self._bridge_label(prefix)}' has not sent its device list since the "
                f"plugin started, so {those} not checked. Run 'Refresh Device "
                f"List from MQTT', then try again.", level="WARNING")
        if disabled:
            log(f"{len(disabled)} device(s) disabled in zigbee2mqtt - still "
                f"paired, so not orphaned. Nothing to delete:")
            for name, ieee, fname in sorted(disabled):
                log(f"  {name}  (ieee={ieee}, friendly_name={fname})")
        if not orphans:
            total = sum(1 for _ in indigo.devices.iter(self.pluginId))
            unchecked = sum(waiting.values())
            if unchecked:
                log(f"No orphaned devices among the plugin devices checked "
                    f"({total - unchecked} of {total})")
            elif disabled:
                log(f"No orphaned devices among the {total} plugin devices")
            else:
                log(f"No orphaned devices: all {total} "
                    f"plugin devices match the bridge cache")
            return
        log(f"{len(orphans)} orphaned device(s), in Indigo but no longer known "
            f"to zigbee2mqtt (removed or re-paired?). Review them, and delete by "
            f"hand any that are really gone:", level="WARNING")
        for name, ieee, fname in sorted(orphans):
            log(f"  {name}  (ieee={ieee}, friendly_name={fname})", level="WARNING")

    def report_network_health(self, valuesDict=None, typeId=None):
        """Menu: dump what bridge/health last reported for each bridge (v2.1.0).

        Sorted worst-first on the counters that matter — a device that keeps
        rejoining or hopping network address is the one causing trouble, and
        neither fact is visible anywhere else in Indigo.
        """
        if not self._health_cache:
            log("No health data yet. zigbee2mqtt publishes bridge/health every "
                "10 minutes by default — wait for the next report, or check "
                "'health' is enabled in the zigbee2mqtt configuration.",
                level="WARNING")
            return

        for prefix, devices in sorted(self._health_cache.items()):
            dev_id = self.coordinator_map.get(prefix)
            header = f"Network health for '{self._bridge_label(prefix)}'"
            if dev_id:
                try:
                    coord = indigo.devices[dev_id]
                    header += (f" — z2m up {coord.states.get('healthProcessUptime', '?')}, "
                               f"host memory {coord.states.get('healthOsMemoryPercent', '?')}%, "
                               f"MQTT queue {coord.states.get('healthMqttQueued', '?')} "
                               f"(reported {coord.states.get('healthLastUpdate', '?')})")
                except KeyError:
                    pass
            log(header)

            rows = []
            for ieee, record in devices.items():
                with self.maps_lock:
                    indigo_id = self.ieee_map.get(ieee)
                try:
                    name = indigo.devices[indigo_id].name if indigo_id else f"[{ieee}]"
                except KeyError:
                    name = f"[{ieee}]"
                rows.append((int(record.get("leave_count") or 0),
                             int(record.get("network_address_changes") or 0),
                             name))

            flagged = [r for r in rows if r[0] or r[1]]
            if not flagged:
                log(f"  All {len(rows)} device(s) steady — no rejoins and no "
                    f"network address changes since zigbee2mqtt started")
                continue
            log(f"  {len(flagged)} of {len(rows)} device(s) have rejoined or "
                f"moved since zigbee2mqtt started:", level="WARNING")
            for leaves, changes, name in sorted(rows, reverse=True):
                if not leaves and not changes:
                    continue
                log(f"    {name}: {leaves} rejoin(s), {changes} address change(s)",
                    level="WARNING")

    def permit_join_enable(self, valuesDict=None, typeId=None):
        """Menu: open pairing (v2.22.0: on the zigbee2mqtt, through the
        device and for the time the dialog chose; with no dialog values, every
        bridge for 254 s, zigbee2mqtt's maximum, as before). The log says
        pairing is open only once zigbee2mqtt answers that it is (finding
        100); the coordinator tile's permitJoin state follows too."""
        if valuesDict is None:
            self._permit_join(PERMIT_JOIN_SECONDS)
        else:
            self._run_pairing(valuesDict, True, "Enable Pairing")
        return True

    def permit_join_disable(self, valuesDict=None, typeId=None):
        """Menu: close pairing at once (v1.10.0), on the zigbee2mqtt the
        dialog chose (v2.22.0), every bridge with no dialog values. Closing
        always closes the whole network, never one router."""
        if valuesDict is None:
            self._permit_join(0)
        else:
            self._run_pairing(valuesDict, False, "Disable Pairing")
        return True

    def _permit_join(self, seconds, prefixes=None, router=None):
        """Ask each bridge (every one unless named) to open (seconds > 0) or
        close pairing, through one router when `router` names one (v2.22.0,
        finding 144). The answer comes back on bridge/response/permit_join
        with our transaction. Sent once: nothing here ever opens it again."""
        seconds = max(0, min(PERMIT_JOIN_SECONDS, int(seconds)))
        body = {"time": seconds}
        if router and seconds:
            body["device"] = router
        for prefix in (self._bridge_prefixes() if prefixes is None else prefixes):
            if self._bridge_request(prefix, "permit_join", body, seconds=seconds,
                                    router=body.get("device")):
                through = f" through {router}" if body.get("device") else ""
                what = (f"open pairing{through} for {seconds} seconds" if seconds
                        else "close pairing")
                log(f"Asked zigbee2mqtt on '{self._bridge_label(prefix)}' to {what}.")

    def menuToggleTimestamps(self):
        """The stamp on this plugin's own lines (self.logger) and on log()'s,
        which carry nearly every Event Log line it writes (finding 109)."""
        self.timestamp_enabled = not self.timestamp_enabled
        self.pluginPrefs["timestampEnabled"] = self.timestamp_enabled
        # A pref written from a menu reaches disk only on a clean shutdown
        # otherwise (finding 125).
        self.savePluginPrefs()
        if self._ts_filter:
            self._ts_filter.enabled = self.timestamp_enabled
        state = "ON" if self.timestamp_enabled else "OFF"
        indigo.server.log(f"[{self.pluginDisplayName}] Timestamps in Log -> {state}")
