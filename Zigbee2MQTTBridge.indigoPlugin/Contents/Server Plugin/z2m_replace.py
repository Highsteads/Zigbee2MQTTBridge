#! /usr/bin/env python
# -*- coding: utf-8 -*-
# Filename:    z2m_replace.py
# Description: Replace a Device (v2.25.0): a Zigbee device has failed and a
#              new one has been paired in its place. The Indigo device stays,
#              with its id, name, folder, triggers, schedules and control
#              pages, and is pointed at the new zigbee2mqtt device.
#
#              It runs only when a user picks it, from the Replace a Device
#              menu item or the action of the same name. Nothing in the
#              plugin calls it by itself.
#
#              The move is made in Indigo alone. Nothing is published to
#              zigbee2mqtt or to either device: no rename, no remove, no
#              setting. (The kept device restarts, and as at any start the
#              plugin then asks it for its state.) Renaming the new device,
#              and removing the dead one, stay with zigbee2mqtt's own pages.
#
#              The new device is chosen from zigbee2mqtt's device lists as
#              the plugin last heard them (bridge/devices of every network):
#              a device with no Indigo device, or one whose only Indigo
#              device the plugin made in the last REPLACE_COPY_DAYS days,
#              which is what happens when a replacement is paired while
#              Create New Devices by Themselves is on.
#
#              Refused, each with a plain sentence and with nothing changed:
#              a bridge device, a group, a split-out device or another
#              plugin's device as the one to keep; the device it already is;
#              a new device zigbee2mqtt has not finished interviewing or
#              whose entry cannot be read; one whose features do not fit the
#              kept device's Indigo type; one that lacks a control the kept
#              device has (colour, colour temperature, tilt, heating mode, a
#              switch channel that has its own Indigo device); one that an
#              established Indigo device already has; and a request without
#              the "Yes, move it" tick.
#
#              What changes on the kept device: its zigbee2mqtt name, address
#              and network, its model, vendor and power source, and the
#              capability props, worked out again for its type from the new
#              device's features as creation and Refresh Device Capabilities
#              do. The routing maps point (network, name) and the address at
#              it at once. Its split-out devices carry the new identity too.
#
#              Its managed settings (z2mset_*) and held reporting figures
#              (z2mrep_held) are kept, but they were written for the old
#              device. They are not sent, and the plugin's own put-back of
#              each is paused, until the user applies them: saving the
#              device's settings ends the pause for managed settings, and
#              Hold Reporting Settings or Re-apply Held Reporting ends it for
#              reporting.
#
#              The Indigo device the plugin had made for the new one, if any,
#              is never deleted. Its communication is switched off, it is
#              renamed "<name> (replaced, safe to delete)", it is marked so it
#              never takes a route again, and the log says so.
#
#              NOT YET PROVEN. Built from Indigo's documents
#              (indigo.device.enable, replacePluginPropsOnServer) and this
#              plugin's own routing, with tests on a stand-in for Indigo. It
#              has not been run against a live server.
# Author:      CliveS & Claude Fable 5.2; Claude Opus 5.6 (2.27.4)
# Date:        28-12-2026
# Version:     1.0

import time

import z2m_helpers
from z2m_bridge_tools import _join
from z2m_change_type import (REPLAY_SECONDS, TYPE_NAMES, exposes_in_shape,
                             types_that_fit)
from z2m_detection import _interview_unfinished, _light_layout, _switch_layout
from z2m_groups import is_group
from z2m_replace_marks import (MADE_PROP, REPLACE_COPY_DAYS, REPLACED_PROP,
                               REPORTING_WAIT_PROP, SETTINGS_WAIT_PROP,
                               is_replaced)
from z2m_reporting import HELD_PROP, _ticked
from z2m_secondary import channel_label, is_secondary
from z2m_settings import SETTING_PREFIX

try:
    import indigo  # noqa: F401  — injected by the plugin host at runtime
except ImportError:
    indigo = None


def log(*args, **kwargs):
    return z2m_helpers.log(*args, **kwargs)


def log_activity(*args, **kwargs):
    return z2m_helpers.log_activity(*args, **kwargs)


NO_DEVICE   = "none"
COPY_SUFFIX = " (replaced, safe to delete)"

# The capability flags that are controls: a kept device that has one may not
# be given a radio without it. Every other has_* flag is a reading.
CONTROL_FLAGS = (("has_color_temp", "colour temperature"),
                 ("has_color", "colour"),
                 ("has_tilt", "tilt"),
                 ("SupportsHvacOperationMode", "a heating mode"),
                 ("has_cooling", "cooling"),
                 ("has_fan_modes", "fan modes"),
                 ("has_presets", "presets"))


def _text(value):
    return "" if value is None else str(value).strip()


def readable_entry(entry):
    """True when a bridge/devices entry holds what the move needs: a name,
    an address and the network it came from, each as text."""
    if not isinstance(entry, dict):
        return False
    return all(isinstance(entry.get(key), str) and entry.get(key).strip()
               for key in ("friendly_name", "ieee_address", "_mqtt_prefix"))


class ReplaceDeviceMixin:
    """See the file header above."""

    # ── Who is who ───────────────────────────────────────────────────────────

    def _replace_old_device(self, value):
        """(the Indigo device to keep, None), or (None, why it cannot be)."""
        try:
            dev = indigo.devices[int(_text(value))]
        except (KeyError, TypeError, ValueError):
            return None, "Choose a Zigbee device of this plugin."
        name = dev.name
        if getattr(dev, "pluginId", self.pluginId) != self.pluginId:
            return None, f"'{name}' is not a device of this plugin."
        if dev.deviceTypeId == "z2mCoordinator":
            return None, (f"'{name}' is a zigbee2mqtt bridge device, not a "
                          f"Zigbee device.")
        if is_group(dev):
            return None, (f"'{name}' is a zigbee2mqtt group, which has no "
                          f"radio to replace.")
        if is_secondary(dev):
            return None, (f"'{name}' is a split-out device. Choose the device "
                          f"it belongs to.")
        if dev.deviceTypeId not in TYPE_NAMES:
            return None, f"'{name}' is not a Zigbee device of this plugin."
        if is_replaced(dev):
            return None, (f"'{name}' has itself been replaced: another Indigo "
                          f"device has its radio.")
        return dev, None

    def _replace_dialog_device(self, valuesDict, targetId):
        dev = self._replace_old_device(targetId)[0] if targetId else None
        if dev is None:
            dev = self._replace_old_device((valuesDict or {}).get("targetDevice"))[0]
        return dev

    def _replace_entry(self, value):
        """zigbee2mqtt's entry for the address a dialog gave, or None."""
        wanted = _text(value).lower()
        if not wanted or wanted == NO_DEVICE:
            return None
        cache = self.bridge_devices or {}
        for ieee, entry in list(cache.items()):
            if _text(ieee).lower() == wanted:
                return entry
        return None

    def _bound_to(self, entry, but=None):
        """The plugin's Indigo devices bound to this zigbee2mqtt device, by
        address or by (network, name), enabled or not. Bridge devices,
        groups, split-out devices and replaced copies are left out, and so
        is `but`."""
        ieee   = entry["ieee_address"].strip().lower()
        fname  = entry["friendly_name"].strip()
        prefix = entry["_mqtt_prefix"]
        found = []
        for dev in indigo.devices.iter(self.pluginId):
            if (dev.deviceTypeId == "z2mCoordinator" or is_secondary(dev)
                    or is_group(dev) or is_replaced(dev)):
                continue
            if but is not None and dev.id == but.id:
                continue
            props = dev.pluginProps
            if (_text(props.get("ieee_address")).lower() == ieee
                    or (_text(props.get("friendly_name")) == fname
                        and self._device_prefix(dev) == prefix)):
                found.append(dev)
        return found

    @staticmethod
    def _made_lately(dev, now=None):
        """True when the plugin made this device in the last
        REPLACE_COPY_DAYS days."""
        try:
            made = int(float(_text(dev.pluginProps.get(MADE_PROP))))
        except (TypeError, ValueError, OverflowError):
            return False
        age = (time.time() if now is None else now) - made
        return -300 <= age <= REPLACE_COPY_DAYS * 86400

    def _replace_copy(self, entry, old):
        """(the Indigo device made for the new radio or None, None), or
        (None, why the new radio cannot be taken)."""
        bound = self._bound_to(entry, but=old)
        if not bound:
            return None, None
        if len(bound) > 1:
            return None, (f"More than one Indigo device is bound to it "
                          f"({_join(repr(d.name) for d in bound)}). Delete the "
                          f"ones that are not wanted, then try again.")
        copy = bound[0]
        if not self._made_lately(copy):
            return None, (f"The Indigo device '{copy.name}' already has it, and "
                          f"the plugin did not make that device in the last "
                          f"{REPLACE_COPY_DAYS} days. If '{copy.name}' is not "
                          f"wanted, delete it and try again.")
        if copy.deviceTypeId not in TYPE_NAMES:
            return None, f"The Indigo device '{copy.name}' already has it."
        if self._secondaries_of(copy):
            return None, (f"The Indigo device made for it, '{copy.name}', has "
                          f"split-out devices of its own. Untick them in its "
                          f"settings, then try again.")
        return copy, None

    # ── What the dialog shows ────────────────────────────────────────────────

    def _entry_words(self, entry):
        definition = entry.get("definition") if isinstance(entry.get("definition"), dict) else {}
        made = " ".join(part for part in (_text(definition.get("vendor")),
                                          _text(definition.get("model"))) if part)
        return made or "model not known"

    def list_replacement_devices(self, filter="", valuesDict=None, typeId="", targetId=0):
        """The zigbee2mqtt devices that could take the place of the chosen
        Indigo device: those with no Indigo device, and those whose only
        Indigo device the plugin made lately. The value is the address."""
        old = self._replace_dialog_device(valuesDict, targetId)
        if old is None:
            return [(NO_DEVICE, "-- choose the device to keep first --")]
        own = _text(old.pluginProps.get("ieee_address")).lower()
        rows = []
        for ieee, entry in list((self.bridge_devices or {}).items()):
            try:
                if not readable_entry(entry) or entry.get("type") == "Coordinator":
                    continue
                if entry["ieee_address"].strip().lower() == own:
                    continue
                copy, why = self._replace_copy(entry, old)
                if why:
                    continue          # an established Indigo device has it
                label = (f"{entry['friendly_name'].strip()} - "
                         f"{self._entry_words(entry)}, on "
                         f"{self._bridge_label(entry['_mqtt_prefix'])}")
                if _interview_unfinished(entry):
                    label += " - interview not finished"
                if copy is not None:
                    label += f" - Indigo device '{copy.name}' was made for it"
                rows.append((_text(ieee), label))
            except Exception:
                continue              # one entry out of shape costs only itself
        return (sorted(rows, key=lambda row: row[1].lower())
                or [(NO_DEVICE, "-- no zigbee2mqtt device is free to take its place --")])

    def list_replace_summary(self, filter="", valuesDict=None, typeId="", targetId=0):
        """Both devices side by side, to read, then whether the move can be
        made."""
        old = self._replace_dialog_device(valuesDict, targetId)
        if old is None:
            return [("none", "-- choose the device to keep --")]
        props = old.pluginProps
        rows = [("old", f"Now: '{_text(props.get('friendly_name')) or '?'}' - "
                        f"{self._props_words(props)}, on "
                        f"{self._bridge_label(self._device_prefix(old))}, last "
                        f"seen {_text(old.states.get('lastSeen')) or 'not known'}")]
        entry = self._replace_entry((valuesDict or {}).get("newDevice"))
        if entry is None or not readable_entry(entry):
            return rows + [("none", "-- choose the device that takes its place --")]
        errors = {}
        plan = self._check_replace(old, entry["ieee_address"], True, errors)
        copy = plan["copy"] if plan else None
        seen = _text(copy.states.get("lastSeen")) if copy is not None else ""
        rows.append(("new", f"New: '{entry['friendly_name'].strip()}' - "
                            f"{self._entry_words(entry)}, on "
                            f"{self._bridge_label(entry['_mqtt_prefix'])}, last "
                            f"seen {seen or 'not known'}"))
        if errors:
            rows += [("why", f"Cannot be moved: {message}")
                     for message in errors.values()]
            return rows
        if copy is not None:
            rows.append(("copy", f"'{copy.name}' was made for the new one: it is "
                                 f"switched off and renamed, never deleted"))
        if plan["notes"]:
            rows.append(("notes", f"The new one does not report: "
                                  f"{_join(plan['notes'])}"))
        rows.append(("ok", f"'{old.name}' keeps its id, name, folder, triggers "
                           f"and settings"))
        return rows

    @staticmethod
    def _props_words(props):
        made = " ".join(part for part in (_text(props.get("vendor")),
                                          _text(props.get("model"))) if part)
        return made or "model not known"

    def replace_choice_changed(self, valuesDict=None, typeId="", targetId=0):
        """A new choice reloads the lists below it and clears the tick, so a
        tick given for one pair is never used for another."""
        if valuesDict is not None:
            offered = {value for value, _label in self.list_replacement_devices(
                valuesDict=valuesDict, targetId=targetId)}
            if _text(valuesDict.get("newDevice")) not in offered:
                valuesDict["newDevice"] = NO_DEVICE
            valuesDict["confirm"] = False
        return valuesDict

    # ── Checking a request ───────────────────────────────────────────────────

    def _controls_missing(self, old, exposes, target):
        """The controls the kept device has that the new radio lacks."""
        props = old.pluginProps
        missing = [words for flag, words in CONTROL_FLAGS
                   if z2m_helpers._payload_bool(props.get(flag)) is True
                   and z2m_helpers._payload_bool(target.get(flag)) is not True]
        if old.deviceTypeId == "z2mLight":
            channels, kind = _light_layout(exposes)[1], "dimmer"      # 2.26.0
        else:
            channels, kind = _switch_layout(exposes)[1], "switch"
        for secondary in self._secondaries_of(old):
            endpoint = _text(secondary.pluginProps.get("channel_endpoint"))
            if endpoint and endpoint not in channels:
                missing.append(f"{kind} channel {channel_label(endpoint)} "
                               f"('{secondary.name}')")
        return missing

    @staticmethod
    def _readings_missing(old, target):
        """The readings the kept device has that the new radio does not give.
        Said, never refused."""
        props = old.pluginProps
        controls = {flag for flag, _words in CONTROL_FLAGS}
        return sorted(key[4:].replace("_", " ") for key in props.keys()
                      if key.startswith("has_") and key not in controls
                      and z2m_helpers._payload_bool(props.get(key)) is True
                      and z2m_helpers._payload_bool(target.get(key)) is False)

    def _check_replace(self, old, new_ieee, confirmed, errors,
                       new_field="newDevice", confirm_field="confirm"):
        """Fill `errors` when the move may not go ahead, else return the
        plan: the entry, the props to write and the copy to retire. Never
        raises, whatever the device list holds."""
        entry = self._replace_entry(new_ieee)
        if _text(new_ieee).lower() in ("", NO_DEVICE):
            errors[new_field] = "Choose the zigbee2mqtt device that takes its place."
            return None
        if entry is None:
            errors[new_field] = ("zigbee2mqtt's device list no longer holds that "
                                 "device. Run Refresh Device List from MQTT and "
                                 "choose again.")
            return None
        if not readable_entry(entry):
            errors[new_field] = ("zigbee2mqtt's entry for that device cannot be "
                                 "read, so nothing was changed.")
            return None
        if entry.get("type") == "Coordinator":
            errors[new_field] = "That is the zigbee2mqtt coordinator, not a device."
            return None
        props = old.pluginProps
        if (entry["ieee_address"].strip().lower()
                == _text(props.get("ieee_address")).lower()
                or (entry["friendly_name"].strip() == _text(props.get("friendly_name"))
                    and entry["_mqtt_prefix"] == self._device_prefix(old))):
            errors[new_field] = f"That is the device '{old.name}' already is."
            return None
        try:
            unfinished = _interview_unfinished(entry)
        except Exception:
            unfinished = True
        if unfinished:
            errors[new_field] = ("zigbee2mqtt has not finished interviewing the "
                                 "new device. Wait for it, or use Interview a "
                                 "Device Again, then try again.")
            return None
        definition = entry.get("definition")
        exposes = definition.get("exposes") if isinstance(definition, dict) else None
        if not isinstance(exposes, list):
            errors[new_field] = "zigbee2mqtt lists no features for the new device."
            return None
        exposes = exposes_in_shape(exposes)
        type_name = TYPE_NAMES[old.deviceTypeId]
        try:
            fits = types_that_fit(exposes, router=_text(entry.get("type")) == "Router")
            target = self._build_plugin_props(old.deviceTypeId, entry, definition, exposes)
            missing = self._controls_missing(old, exposes, target)
            copy, why = self._replace_copy(entry, old)
        except Exception as e:
            log_activity(self, f"Replace a Device: the entry for "
                               f"{entry['friendly_name']!r} could not be read "
                               f"({type(e).__name__}: {e})")
            errors[new_field] = ("zigbee2mqtt's entry for that device cannot be "
                                 "read, so nothing was changed.")
            return None
        if old.deviceTypeId not in fits:
            errors[new_field] = (f"'{old.name}' is a {type_name}, and the new "
                                 f"device's features do not fit one, so it cannot "
                                 f"take its place.")
            return None
        if missing:
            errors[new_field] = (f"The new device has no {_join(missing)}, which "
                                 f"'{old.name}' controls, so it cannot take its "
                                 f"place.")
            return None
        if why:
            errors[new_field] = why
            return None
        if not confirmed:
            errors[confirm_field] = "Tick 'Yes, move it' to go ahead."
            return None
        target["mqtt_prefix"] = entry["_mqtt_prefix"]
        return {"entry": entry, "target": target, "copy": copy,
                "notes": self._readings_missing(old, target)}

    def _validate_replace_action(self, valuesDict, deviceId, errors):
        old, why = self._replace_old_device(deviceId)
        if old is None:
            errors["newDevice"] = why
            return
        self._check_replace(old, valuesDict.get("newDevice"),
                            _ticked(valuesDict.get("confirm")), errors)

    # ── Menu and action ──────────────────────────────────────────────────────

    def menu_replace_device(self, valuesDict=None, typeId=None):
        values = valuesDict or {}
        errors = indigo.Dict()
        old, why = self._replace_old_device(values.get("targetDevice"))
        plan = None
        if old is None:
            errors["targetDevice"] = why
        else:
            plan = self._check_replace(old, values.get("newDevice"),
                                       _ticked(values.get("confirm")), errors)
        if len(errors) or plan is None:
            return (False, valuesDict, errors)
        done, why = self._replace_device(old, plan)
        if not done:
            # Said in the Event Log too. The dialog stays open with the reason.
            errors["newDevice"] = why
            return (False, valuesDict, errors)
        return True

    def action_replace_device(self, action, dev=None, callerWaitingForResult=None):
        dev = self._action_device(action, dev, "Replace a Device")
        if dev is None:
            return
        props = getattr(action, "props", None) or {}
        errors = {}
        old, why = self._replace_old_device(dev.id)
        plan = None
        if old is None:
            errors["targetDevice"] = why
        else:
            plan = self._check_replace(old, props.get("newDevice"),
                                       _ticked(props.get("confirm")), errors)
        if errors or plan is None:
            for message in errors.values():
                log(f"{dev.name}: Replace a Device changed nothing: {message}",
                    level="WARNING")
            return
        self._replace_device(old, plan)

    # ── The move ─────────────────────────────────────────────────────────────

    def _free_copy_name(self, name):
        wanted = f"{name}{COPY_SUFFIX}"
        candidate, n = wanted, 2
        while candidate in indigo.devices:
            candidate = f"{wanted} {n}"
            n += 1
        return candidate

    def _retire_copy(self, copy, old):
        """Switch off the Indigo device the plugin made for the new radio,
        mark it and rename it. Returns (its new name, None), or (None, why)
        with the copy as it was. Never deletes it."""
        was_name, was_enabled = copy.name, getattr(copy, "enabled", True)
        try:
            indigo.device.enable(copy, value=False)
        except Exception as e:
            return None, f"Indigo would not switch off '{was_name}': {e}"
        try:
            self._rewrite_props(
                copy, lambda props: props.__setitem__(REPLACED_PROP, str(old.id)))
        except Exception as e:
            self._put_copy_back(copy, was_name, was_enabled)
            return None, f"'{was_name}' could not be marked as replaced: {e}"
        props  = copy.pluginProps
        fname  = _text(props.get("friendly_name"))
        ieee   = _text(props.get("ieee_address"))
        prefix = self._device_prefix(copy)
        with self.maps_lock:
            if self.friendly_name_map.get((prefix, fname)) == copy.id:
                self.friendly_name_map.pop((prefix, fname), None)
            if ieee and self.ieee_map.get(ieee) == copy.id:
                self.ieee_map.pop(ieee, None)
        new_name = self._free_copy_name(was_name)
        try:
            fresh = indigo.devices[copy.id]
            fresh.name = new_name
            fresh.replaceOnServer()
        except Exception as e:
            log(f"'{was_name}' could not be renamed ({e}). It is switched off "
                f"and no longer receives messages, and is safe to delete.",
                level="WARNING")
            new_name = was_name
        return new_name, None

    def _put_copy_back(self, copy, was_name, was_enabled):
        """Undo _retire_copy as far as it got. Best effort: what could not be
        undone is said."""
        try:
            self._rewrite_props(copy, lambda props: props.pop(REPLACED_PROP, None))
            fresh = indigo.devices[copy.id]
            if fresh.name != was_name:
                fresh.name = was_name
                fresh.replaceOnServer()
            if was_enabled:
                indigo.device.enable(copy, value=True)
                # Indigo starts it again and it takes its routes. Until then,
                # and where nothing else has them, they are its own as before.
                props = fresh.pluginProps
                fname, ieee = _text(props.get("friendly_name")), _text(props.get("ieee_address"))
                with self.maps_lock:
                    if fname:
                        self.friendly_name_map.setdefault(
                            (self._device_prefix(fresh), fname), copy.id)
                    if ieee:
                        self.ieee_map.setdefault(ieee, copy.id)
            return True
        except Exception as e:
            log(f"'{was_name}' could not be put back as it was ({e}). Enable it "
                f"by hand if you want it to carry on.", level="WARNING")
            return False

    def _replace_device(self, old, plan):
        """Point one Indigo device at another zigbee2mqtt device. Every check
        has passed. Nothing is published."""
        entry, target, copy = plan["entry"], dict(plan["target"]), plan["copy"]
        name = old.name
        was = old.pluginProps
        old_fname, old_ieee = _text(was.get("friendly_name")), _text(was.get("ieee_address"))
        old_prefix = self._device_prefix(old)
        new_fname, new_ieee = entry["friendly_name"].strip(), entry["ieee_address"].strip()
        new_prefix = entry["_mqtt_prefix"]
        had_pins = any(key.startswith(SETTING_PREFIX) and _text(was.get(key))
                       for key in was.keys())
        had_held = bool(_text(was.get(HELD_PROP)))

        copy_name = was_copy_name = None
        if copy is not None:
            was_copy_name, was_copy_enabled = copy.name, getattr(copy, "enabled", True)
            copy_name, why = self._retire_copy(copy, old)
            if why:
                said = f"Replace a Device changed nothing: {why}."
                log(f"{name}: {said}", level="ERROR")
                return False, said

        def change(props):
            props.update(target)
            if had_pins:
                props.setdefault(SETTINGS_WAIT_PROP, old_ieee or old_fname or "old")
            if had_held:
                props.setdefault(REPORTING_WAIT_PROP, old_ieee or old_fname or "old")

        try:
            self._rewrite_props(old, change)
            dev = indigo.devices[old.id]
        except Exception as e:
            back = ""
            if copy is not None:
                done = self._put_copy_back(copy, was_copy_name, was_copy_enabled)
                back = (f" '{was_copy_name}' was put back as it was."
                        if done else "")
            said = (f"Replace a Device could not give it the new device: {e}. "
                    f"It is still '{old_fname}'.{back}")
            log(f"{name}: {said}", level="ERROR")
            return False, said

        # Routing, at once. A device that is switched off is in no map, and
        # takes its routes when it is enabled.
        running = bool(getattr(dev, "enabled", True))
        with self.maps_lock:
            if self.friendly_name_map.get((old_prefix, old_fname)) == dev.id:
                self.friendly_name_map.pop((old_prefix, old_fname), None)
            if old_ieee and self.ieee_map.get(old_ieee) == dev.id:
                self.ieee_map.pop(old_ieee, None)
            if running:
                self.friendly_name_map[(new_prefix, new_fname)] = dev.id
                self.ieee_map[new_ieee] = dev.id

        try:
            shown = self._settle_replaced(dev, copy, new_prefix, new_fname,
                                          new_ieee, running)
        except Exception as e:
            self.exception_handler(e, log_failing_statement=True,
                                   context=f"{name} after its device was replaced")
            shown = "its readings fill in as the new device reports"

        model = self._entry_words(entry)
        made = (f" The Indigo device the plugin had made for the new one is "
                f"switched off and is now called '{copy_name}': delete it when "
                f"you are ready." if copy is not None else "")
        # Said loosely on purpose: _book_state_request decides at the start
        # whether this kind of device is asked at all (a battery sensor is not).
        asks = (" As at any start, the plugin then asks it for its current "
                "state if it is a kind that can answer." if running else "")
        off = ("" if running else f" '{name}' is switched off in Indigo, so it "
                                  f"receives nothing until you enable it.")
        log(f"{name}: it is now the zigbee2mqtt device '{new_fname}' ({model}) on "
            f"'{self._bridge_label(new_prefix)}', in place of '{old_fname}'. Its "
            f"Indigo id, name, folder, triggers and settings are kept, and "
            f"{shown}. Nothing was deleted, and the move itself sent nothing to "
            f"zigbee2mqtt.{asks}{made}{off}")
        if had_pins or had_held:
            kept, how = [], []
            if had_pins:
                kept.append("managed settings")
                how.append("save its settings in Indigo to apply the managed settings")
            if had_held:
                kept.append("held reporting figures")
                how.append("run Re-apply Held Reporting to send the reporting figures")
            log(f"{name}: its {_join(kept)} were written for the old device. "
                f"They are kept and nothing has been sent, and the plugin will "
                f"not put them back by itself until you apply them: "
                f"{' and '.join(how)}.")
        if plan["notes"]:
            log(f"{name}: the new device does not report {_join(plan['notes'])}, "
                f"so what it shows for that stays as the old device left it.")
        if self._replace_entry(old_ieee) is not None:
            log(f"{name}: zigbee2mqtt still lists the old device '{old_fname}'. "
                f"Remove it in zigbee2mqtt's own pages when you are ready. Until "
                f"then Discover & Create Devices would make a new Indigo device "
                f"for it, unless you add it to the Never Create list.")
        return True, None

    def _settle_replaced(self, dev, copy, prefix, fname, ieee, running):
        """Indigo-side housekeeping after the props moved. Returns the words
        for what the kept device now shows."""
        # Its split-out devices carry the identity they were made with.
        for secondary in self._secondaries_of(dev):
            def change(props):
                props["friendly_name"] = fname
                props["ieee_address"]  = ieee
                props["mqtt_prefix"]   = prefix
            self._rewrite_props(secondary, change)
        self._apply_indigo_subtype(dev)
        if dev.deviceTypeId == "z2mLight":
            self._apply_light_capabilities(indigo.devices[dev.id])
        dev = indigo.devices[dev.id]
        # What was counted, timed or remembered for the old radio is not the
        # new one's.
        self._forget_drift(dev.id)
        self._cancel_state_request(dev.id)
        self._motion_states.pop(dev.id, None)
        with self._reporting_lock:
            self._reporting_auto_at.pop(dev.id, None)
            self._reporting_auto_sig.pop(dev.id, None)
            self._reporting_auto_said.discard(dev.id)
            self._reporting_steady.pop(dev.id, None)
        # Reporting requests lined up for it and not yet sent are addressed to
        # the old radio: they are dropped, not sent.
        dropped = self._reporting_drop_queued(dev.id)
        if dropped:
            log_activity(self, f"{dev.name}: {dropped} reporting "
                               f"{'request' if dropped == 1 else 'requests'} "
                               f"lined up for the old device "
                               f"{'was' if dropped == 1 else 'were'} dropped, "
                               f"not sent")
        # What the new radio last reported this session was heard by the
        # device made for it. Show it on the kept device, as a replayed
        # message: never a press, never a setting put back, nothing sent.
        with self._payload_lock:
            heard = self._last_payloads.pop(copy.id, None) if copy is not None else None
            if heard:
                self._last_payloads[dev.id] = dict(heard)
            else:
                self._last_payloads.pop(dev.id, None)
        if not running:
            return "it shows the new device's readings once it is enabled"
        self._replay_cached_availability(dev, prefix, fname)
        if self._queue_replay(dev):
            self._type_change_replay[dev.id] = time.time() + REPLAY_SECONDS
            return "what the new device last reported is being shown on it"
        return ("it shows the old device's last readings until the new one "
                "reports")
