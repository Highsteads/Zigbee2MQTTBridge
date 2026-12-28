#! /usr/bin/env python
# -*- coding: utf-8 -*-
# Filename:    z2m_native.py
# Description: Mirrors into Indigo's native battery and energy-meter attributes, and the
#              one-time state-list refresh that registers states added to
#              Devices.xml after a device was created.
#
#              A mixin on Plugin, extracted in v2.2.0 when plugin.py had grown
#              past 5,000 lines. `self` is the Plugin instance throughout, so
#              class attributes and the other mixins' methods resolve through
#              the MRO exactly as they did before the split.
# Author:      CliveS & Claude Opus 5; Claude Opus 5.6 (2.27.4)
# Date:        28-12-2026
# Version:     1.0

import z2m_helpers

from z2m_constants import NOT_REPORTED_UI

# What the battery state says while its 0 is only the seed (v2.20.4). From the
# deep review of 07-12-2026 every reading says the same.
BATTERY_NOT_REPORTED_UI = NOT_REPORTED_UI

try:
    import indigo  # noqa: F401  — injected by the plugin host at runtime
except ImportError:
    indigo = None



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
    return z2m_helpers.log_activity(*args, **kwargs)


class NativeAttributesMixin:
    """See the file header above."""

    # ── Native Indigo attribute mirrors (v2.1.0) ─────────────────────────────
    # Indigo carries first-class battery and energy-meter attributes that are
    # entirely separate from any custom state, and a device only gets them when
    # the matching Supports* property is True — the same conditional
    # inheritance that governs sensorValue and onOffState.  Until v2.1.0 this
    # plugin set neither, so every battery-powered Zigbee device was invisible
    # to Indigo's own low-battery reporting (and to anything reading
    # dev.batteryLevel), while metering plugs never reached the Energy UI.
    #
    # The custom `battery` / `power` / `energy` states are KEPT — other plugins
    # read them — and both the custom state and the native attribute are
    # written from the SAME call, so each fact still has exactly one writer.

    @staticmethod
    def _coerce_battery_percent(raw):
        """Return an int 0-100, or None when the payload holds no usable reading.

        None must never become 0.  A flat battery and an absent reading are
        different facts, and reporting the absent one as 0 would raise a false
        low-battery alert on a device that simply hasn't said yet.  Booleans
        are rejected for the same reason — True would otherwise coerce to 1%.
        """
        if raw is None or isinstance(raw, bool):
            return None
        try:
            pct = int(round(float(raw)))
        except (TypeError, ValueError):
            return None
        return max(0, min(100, pct))

    @staticmethod
    def _coerce_meter_value(raw):
        """Return a float for a power/energy reading, or None if unusable.

        zigbee2mqtt publishes a null for these fields after a restart, which is
        an absent reading rather than a genuine zero.
        """
        if raw is None or isinstance(raw, bool):
            return None
        try:
            return float(raw)
        except (TypeError, ValueError):
            return None

    @staticmethod
    def _reading_reported(dev, key):
        """False while a reading state holds only a stand-in.

        Indigo gives every declared state a zero when the device is made, so
        a zero by itself proves nothing. Every real write of a reading
        carries display text ("0.0 W", "3 %"), so a zero is real only when it
        has display text that is not the 'Not reported yet' label. A value
        other than zero cannot be a stand-in. (Findings 79, 86, 87.)
        """
        ui = dev.states.get(f"{key}.ui")
        if ui == NOT_REPORTED_UI:
            return False
        value = dev.states.get(key)
        if value is None or isinstance(value, bool):
            return False
        try:
            is_zero = float(value) == 0.0
        except (TypeError, ValueError):
            return False
        return bool(ui) or not is_zero

    def _enable_native_prop(self, dev, prop_name):
        """Turn a native Supports* property on once.

        Returns True only when this call was the one that set it, so the caller
        can tell a first-time enable (where the native state may not exist yet)
        from steady state.
        """
        if dev.pluginProps.get(prop_name, False):
            return False
        # The server's copy is read inside the lock, so a props write made
        # since this object was fetched is kept (P2 audit N6).
        was_set = []

        def enable(props):
            was_set.append(bool(props.get(prop_name, False)))
            props[prop_name] = True

        self._rewrite_props(dev, enable)
        return not was_set[0]

    def _write_native_state(self, dev, key, value, ui_value, just_enabled):
        """Write a native attribute, tolerating the first write after enabling.

        Indigo materialises the native state as a side effect of the property
        change, so the very first write can land before it exists.  That one is
        expected and is not worth a warning; anything after it is real and is
        surfaced once per (device, key).

        v2.25.0: a native state the device does not have is never written.
        Indigo would refuse the write on the server side and log an Error for
        every report, which no try/except here can see. A server that never
        creates the state (one did not add batteryLevel when a plugin turned
        SupportsBatteryLevel on after the device was made) logged one such
        Error a minute for a new motion sensor. The device is read afresh
        once; if the state is still missing, the write is left out and the
        plugin's debug log says so once per device and state.
        """
        if key not in dev.states:
            try:
                fresh = indigo.devices[dev.id]
            except Exception:
                fresh = None
            if fresh is None or key not in fresh.states:
                if not just_enabled:
                    absent_key = (dev.id, f"absent:{key}")
                    if absent_key not in self._state_write_warned:
                        self._state_write_warned.add(absent_key)
                        if self.debug:
                            log(f"{dev.name}: it has no native '{key}' state on this "
                                f"server, so that reading is shown only in its "
                                f"own state")
                return False
            dev = fresh
        try:
            dev.updateStateOnServer(key, value, uiValue=ui_value,
                                    clearErrorState=False)
            return True
        except Exception as e:
            if just_enabled:
                if self.debug:
                    log(f"{dev.name}: native '{key}' not ready on first write "
                        f"({e}) — the next payload will carry it")
                return False
            warn_key = (dev.id, f"native:{key}")
            if warn_key not in self._state_write_warned:
                self._state_write_warned.add(warn_key)
                log(f"{dev.name}: could not update native '{key}': {e}",
                    level="WARNING")
            return False

    def _mirror_native_battery(self, dev, raw):
        """Mirror a battery percentage into Indigo's native batteryLevel."""
        pct = self._coerce_battery_percent(raw)
        if pct is None:
            return
        just_enabled = self._enable_native_prop(dev, "SupportsBatteryLevel")
        if just_enabled:
            log(f"{dev.name}: native battery reporting enabled — this device "
                f"now appears in Indigo's own low-battery list")
        self._write_native_state(dev, "batteryLevel", pct, f"{pct}%", just_enabled)

    def _mirror_native_energy(self, dev, power_w=None, energy_kwh=None):
        """Mirror power/energy into Indigo's native energy-meter attributes.

        `curEnergyLevel` is instantaneous watts and maps straight across.
        `accumEnergyTotal` is Indigo's own accumulator, which the user can
        reset — but zigbee2mqtt reports a counter held on the device, which
        this plugin cannot reset.  The gap is bridged by storing the raw
        reading taken at the moment of the last reset in `energyResetOffset`
        and reporting the difference.  Without that, an Energy Reset action
        would appear to work and then be undone by the very next payload.
        """
        watts = self._coerce_meter_value(power_w)
        kwh   = self._coerce_meter_value(energy_kwh)
        if watts is None and kwh is None:
            return

        just_enabled = False
        if watts is not None:
            just_enabled |= self._enable_native_prop(dev, "SupportsEnergyMeterCurPower")
        if kwh is not None:
            just_enabled |= self._enable_native_prop(dev, "SupportsEnergyMeter")
        if just_enabled:
            log(f"{dev.name}: native energy metering enabled — this device now "
                f"reports into Indigo's Energy UI")

        if watts is not None:
            self._write_native_state(dev, "curEnergyLevel", round(watts, 1),
                                     f"{watts:.1f} W", just_enabled)
        if kwh is not None:
            offset = self._coerce_meter_value(
                dev.pluginProps.get("energyResetOffset")) or 0.0
            if kwh < offset:
                # The device's own counter has gone backwards — a factory reset
                # or firmware reflash.  Holding the old offset would report a
                # negative total for ever, so drop it and start again from here.
                log(f"{dev.name}: zigbee2mqtt energy counter went backwards "
                    f"({kwh} < stored offset {offset}) — the device's own "
                    f"counter was reset, so the Indigo accumulator baseline "
                    f"has been cleared")
                self._set_energy_offset(dev, 0.0)
                offset = 0.0
            total = max(0.0, kwh - offset)
            self._write_native_state(dev, "accumEnergyTotal", round(total, 3),
                                     f"{total:.3f} kWh", just_enabled)

    # States added to Devices.xml after a device was created do NOT appear on
    # that device until its cached state list is refreshed.  Indigo rejects the
    # write SERVER-side and logs "state key <k> not defined (ignoring update
    # request)" — it does not raise, so a try/except around the write sees
    # nothing and the state silently never populates.  Live-hit on the v2.1.0
    # health states: 20 devices logged three errors each and the coordinator
    # populated nothing at all (its updater filters on `k in dev.states`, so it
    # dropped them without even that).
    _V210_HEALTH_STATES = ("messagesPerSec", "leaveCount", "networkAddressChanges",
                           "updateState", "updateAvailable")
    _V210_COORDINATOR_STATES = ("healthOsMemoryPercent", "healthLastUpdate",
                                "lastEvent")
    # v2.13.0: offline count, missing routers, last backup.
    _V213_COORDINATOR_STATES = ("offlineDevices", "missingRouters", "lastBackup")
    # v2.18.0: whether the plugin is connected to the MQTT broker.
    _V218_COORDINATOR_STATES = ("mqttConnected",)
    # Deep review 07-12-2026 (findings 9, 42, 97): announce-only states.
    _ANNOUNCE_COORDINATOR_STATES = ("lastAnnounceDevice", "lastAnnounceTime",
                                    "recentAnnounces")

    def _refresh_state_list_if_missing(self, dev, required_keys, quiet=False):
        """Re-register the device's state list when a declared state is absent.

        Returns the device to keep using — refreshed if the list was rebuilt,
        since the local copy is stale immediately afterwards. `quiet` says the
        routine line in the plugin's own log, for states added to every device
        at once (v2.23.0); a refresh that fails is a WARNING either way.
        """
        missing = [k for k in required_keys if k not in dev.states]
        if not missing:
            return dev
        try:
            dev.stateListOrDisplayStateIdChanged()
            dev.refreshFromServer()
            said = (f"{dev.name}: registered {len(missing)} new state(s) added in "
                    f"this version ({', '.join(missing)})")
            if quiet:
                log_activity(self, said)
            else:
                log(said)
        except Exception as e:
            log(f"{dev.name}: could not refresh the state list for "
                f"{', '.join(missing)}: {e}", level="WARNING")
        return dev

    def _backfill_native_attributes(self, dev):
        """Seed the native attributes at deviceStartComm from stored states.

        Battery devices report every few hours, so without this an existing
        install would populate only as each device happened to speak up.

        A stored battery of exactly 0 is SKIPPED.  Indigo holds a 0 in the
        custom `battery` state from the day the device is made, so 0 cannot be
        told apart from a
        device that has never reported — and of the two ways to be wrong,
        announcing a false flat battery is much the worse.  A genuinely flat
        device corrects itself on its next payload.
        """
        try:
            mains = self._is_mains_powered(dev.ownerProps)
            battery = self._coerce_battery_percent(dev.states.get("battery"))
            if mains and battery is not None:
                # An existing mains device may already carry a battery state
                # seeded to 0 by an older version. The state cannot be removed
                # once it exists, so label it instead — a bare 0 reads as a
                # flat cell, and a number that means nothing is worse than no
                # number at all (v2.2.0).
                dev.updateStateOnServer("battery", 0, uiValue="Mains",
                                        clearErrorState=False)
            elif battery == 0 and dev.states.get("battery.ui") == "Mains":
                # Labelled "Mains" by an earlier version on the device's own
                # word, but zigbee2mqtt lists a battery for it (v2.20.4).  The
                # 0 is still only the seed, so say that until it reports.
                dev.updateStateOnServer("battery", 0,
                                        uiValue=BATTERY_NOT_REPORTED_UI,
                                        clearErrorState=False)
                log(f"{dev.name}: battery powered, not mains - its battery "
                    f"reading now says '{BATTERY_NOT_REPORTED_UI}' until the "
                    f"device sends one")
            elif battery:
                self._mirror_native_battery(dev, battery)
            elif battery == 0 and self.debug:
                log(f"{dev.name}: stored battery is 0 — skipping the native "
                    f"backfill, since a never-reported battery reads the same")

            # A zero that is only Indigo's stand-in is not a meter reading:
            # mirrored, it switched native metering on and showed a confident
            # 0 W and 0.000 kWh for a plug that had never reported (86).
            power  = (self._coerce_meter_value(dev.states.get("power"))
                      if self._reading_reported(dev, "power") else None)
            energy = (self._coerce_meter_value(dev.states.get("energy"))
                      if self._reading_reported(dev, "energy") else None)
            if power is not None or energy is not None:
                self._mirror_native_energy(dev, power, energy)
        except Exception as e:
            self.exception_handler(e, log_failing_statement=True,
                                   context=f"native backfill for '{dev.name}'")

    def _set_energy_offset(self, dev, value):
        """Store the raw zigbee2mqtt energy reading that means 'zero' from now on."""
        with self.props_lock:
            new_props = dict(dev.pluginProps)
            new_props["energyResetOffset"] = float(value)
            dev.replacePluginPropsOnServer(new_props)
        try:
            dev.refreshFromServer()
        except Exception:
            pass
