#! /usr/bin/env python
# -*- coding: utf-8 -*-
# Filename:    z2m_set_feature.py
# Description: The Set Device Feature action (v2.23.0): change any feature a
#              device says it can be told, chosen from a list with a value the
#              device accepts, in place of typing JSON with zigbee2mqtt's own
#              property names.
#
#              The list is every feature in zigbee2mqtt's cached definition of
#              the device whose access includes 2 (set) and that takes one
#              value: a choice (enum), on or off (binary), a number or text.
#              Features inside a composite keep their path and are sent inside
#              their parent, as managed settings are ({"color_options":
#              {"execute_if_off": true}}). A light's colour (x and y, or hue
#              and saturation) is left out: one half of a colour is not a
#              colour, and Indigo's own colour controls set it. Anything else
#              still goes through Publish Custom Payload.
#
#              The list has two parts. Settings and controls can be read back.
#              Commands are write-only (access 2 alone: identify, restart,
#              calibrate, self-test): the device does what it is told and
#              reports nothing, so they are sent once and never again. A name
#              that says reset, restart, factory or the like carries a plain
#              warning in the list.
#
#              A feature held as a managed setting (a z2mset_ value in the
#              device's own dialog, design point 28) is named as held in the
#              list. A one-off change to it is put back at the device's next
#              report, and the dialog says so and where to change the held
#              value. The plugin can only see what it holds itself: a value a
#              script keeps, or a lock on the device, is not known to it, so
#              the dialog's standing note covers those in general words.
#
#              The value is checked against the feature at save and again when
#              the action runs, from the cached definition and not from the
#              dialog's hidden fields, so a step saved through another route
#              is checked just the same. A device or feature that is not in
#              the cache is refused with the reason. One /set, once.
# Author:      CliveS & Claude Fable 5.2
# Date:        08-12-2026
# Version:     1.0

import re
import z2m_helpers
from z2m_groups import is_group
from z2m_secondary import is_secondary

try:
    import indigo  # noqa: F401  — injected by the plugin host at runtime
except ImportError:
    indigo = None


def log(*args, **kwargs):
    return z2m_helpers.log(*args, **kwargs)


def log_activity(*args, **kwargs):
    return z2m_helpers.log_activity(*args, **kwargs)


ACCESS_PUBLISHED = 1
ACCESS_SET       = 2

FEATURE_KINDS = {"enum": "enum", "binary": "binary", "numeric": "number",
                 "text": "text"}
KIND_NONE     = "none"
NO_FEATURE    = "none"
HEADING       = "heading_"
VALUE_FIELDS  = {"enum": "enumValue", "binary": "binaryValue",
                 "number": "numberValue", "text": "textValue"}

# A composite that is one value in two halves.
WHOLE_COMPOSITES = frozenset({"color_xy", "color_hs"})
# Names that deserve a second look before they go in a schedule.
RISKY_WORDS = ("reset", "restart", "reboot", "factory", "erase", "clear",
               "delete", "remove", "unbind", "format")
VALUES_SHOWN = 4
HELD_WHERE = ("To change the value kept, open the device's own settings "
              "(Edit Device Settings) and use its Device Settings section")


def _usable_access(feature):
    access = feature.get("access", 0)
    return access if isinstance(access, int) and not isinstance(access, bool) else 0


def _plain_number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _well_formed(feature):
    """True when the parts of a feature this module reads are of the types
    zigbee2mqtt documents: the type a name it knows, an enum's values a
    list, a number's limits numbers and its presets a list. Anything else is
    not offered as settable: reading it raised TypeError (F3 audit, N4)."""
    kind = feature.get("type")
    if not isinstance(kind, str) or kind not in FEATURE_KINDS:
        return False
    if kind == "enum":
        values = feature.get("values")
        return values is None or (
            isinstance(values, list)
            and all(isinstance(v, (str, int, float)) for v in values))
    if kind == "numeric":
        for key in ("value_min", "value_max", "value_step"):
            if feature.get(key) is not None and not _plain_number(feature.get(key)):
                return False
        presets = feature.get("presets")
        return presets is None or isinstance(presets, list)
    return True


def iter_settable_features(exposes, path=(), parent_label=""):
    """Every feature a device can be told that takes one value. Each comes
    with its `_path` (parents, then itself), its parent's label and
    `_write_only` when the device never reports it back."""
    if not isinstance(exposes, list):
        return
    for feature in exposes:
        if not isinstance(feature, dict):
            continue
        inner = feature.get("features")
        if isinstance(inner, list) and inner:
            if feature.get("name") in WHOLE_COMPOSITES:
                continue
            inner_path, inner_label = path, parent_label
            prop = feature.get("property")
            if feature.get("type") == "composite" and isinstance(prop, str) and prop:
                inner_path = path + (prop,)
                inner_label = feature.get("label") or prop.replace("_", " ").title()
            yield from iter_settable_features(inner, inner_path, inner_label)
            continue
        access = _usable_access(feature)
        prop = feature.get("property")
        if not access & ACCESS_SET or not isinstance(prop, str) or not prop:
            continue
        if not _well_formed(feature):
            continue
        yield dict(feature, _path=path + (prop,), _parent_label=parent_label,
                   _write_only=not access & ACCESS_PUBLISHED)


def is_risky(spec):
    """True for a name such as reset, restart or factory."""
    words = " ".join(str(spec.get(k) or "") for k in ("property", "name", "label"))
    words = words.lower()
    # A risky word must start a word: "preset" holds "reset" but is not one
    # (v2.25.0). "factory_reset", "soft reset" and "resetEnergy" still are.
    return any(re.search(rf"(?<![a-z]){word}", words) for word in RISKY_WORDS)


class SetFeatureMixin:
    """See the file header above."""

    # ── What the device offers ───────────────────────────────────────────────

    def _settable_features(self, dev):
        """{stored name: feature} in the definition's order, or None when
        zigbee2mqtt's definition of the device is not in the cache."""
        if dev is None or dev.deviceTypeId == "z2mCoordinator" \
                or is_secondary(dev) or is_group(dev):
            return None
        exposes = self._cached_exposes(dev)
        if exposes is None:
            return None
        found = {}
        for spec in iter_settable_features(exposes):
            found.setdefault(self._spec_name(spec), spec)
        return found

    def _held_settings(self, dev):
        """{stored name: raw value} the device's own dialog holds."""
        try:
            return self._intended_settings(dev.ownerProps)
        except Exception:
            return {}

    def _feature_takes(self, spec):
        """What a feature takes, in a few words, for the list and the dialog."""
        kind = spec.get("type")
        if kind == "enum":
            values = [str(v) for v in spec.get("values") or []]
            shown = values[:VALUES_SHOWN]
            more = f" and {len(values) - VALUES_SHOWN} more" if len(values) > VALUES_SHOWN else ""
            return (", ".join(shown) + more) if shown else "a choice"
        if kind == "binary":
            return "on or off"
        if kind == "numeric":
            rule = self._setting_rule(spec) or "a number"
            unit = str(spec.get("unit") or "").strip()
            presets = ", ".join(self._presets(spec))
            words = f"{rule} {unit}".strip()
            return f"{words}, or {presets}" if presets else words
        return "text"

    def _feature_row(self, name, spec, held):
        label = f"{self._spec_label(spec)}: {self._feature_takes(spec)}"
        if name in held:
            label += f" [held at {held[name]} by Device Settings]"
        if is_risky(spec):
            label += " [take care: this may restart or reset the device]"
        return (name, label.encode("ascii", "replace").decode("ascii"))

    def _dialog_device(self, target_id):
        try:
            return indigo.devices[int(target_id)]
        except (KeyError, TypeError, ValueError):
            return None

    def list_settable_features(self, filter="", valuesDict=None, typeId="", targetId=0):
        dev = self._dialog_device(targetId)
        features = self._settable_features(dev) if dev is not None else None
        if features is None:
            return [(NO_FEATURE, "-- zigbee2mqtt's description of this device "
                                 "has not arrived --")]
        if not features:
            return [(NO_FEATURE, "-- this device offers nothing to set --")]
        held = self._held_settings(dev)
        settings = [(n, s) for n, s in features.items() if not s["_write_only"]]
        commands = [(n, s) for n, s in features.items() if s["_write_only"]]
        rows = [(NO_FEATURE, "-- choose a feature --")]
        if settings:
            rows.append((f"{HEADING}settings", "-- Settings and controls --"))
            rows += [self._feature_row(n, s, held) for n, s in settings]
        if commands:
            rows.append((f"{HEADING}commands",
                         "-- Commands: sent once, nothing is reported back --"))
            rows += [self._feature_row(n, s, held) for n, s in commands]
        return rows

    def list_feature_values(self, filter="", valuesDict=None, typeId="", targetId=0):
        dev = self._dialog_device(targetId)
        features = (self._settable_features(dev) if dev is not None else None) or {}
        spec = features.get(str((valuesDict or {}).get("feature") or ""))
        if spec is None or spec.get("type") != "enum":
            return [(NO_FEATURE, "-- choose a feature first --")]
        rows = []
        for value in spec.get("values") or []:
            if isinstance(value, (str, int, float)) and not isinstance(value, bool):
                rows.append((str(value), str(value).replace("_", " ")))
        return rows or [(NO_FEATURE, "-- this feature lists no values --")]

    def set_feature_chosen(self, valuesDict=None, typeId="", targetId=0):
        """The Feature menu changed: show the right value field, what the
        feature takes, and whether its value is held."""
        if valuesDict is None:
            return valuesDict
        dev = self._dialog_device(targetId)
        features = (self._settable_features(dev) if dev is not None else None) or {}
        name = str(valuesDict.get("feature") or "")
        spec = features.get(name)
        valuesDict["featureKind"] = KIND_NONE
        valuesDict["featureHeld"] = "no"
        valuesDict["featureTakes"] = ""
        valuesDict["featureHeldNote"] = ""
        if spec is None:
            return valuesDict
        valuesDict["featureKind"] = FEATURE_KINDS[spec["type"]]
        valuesDict["featureTakes"] = self._feature_takes(spec)
        held = self._held_settings(dev)
        if name in held:
            valuesDict["featureHeld"] = "yes"
            valuesDict["featureHeldNote"] = (
                f"kept at {held[name]} by Device Settings, so a change made "
                f"here is put back at the device's next report")
        return valuesDict

    # ── The value ────────────────────────────────────────────────────────────

    def _feature_value(self, spec, props):
        """(value to send, None) or (None, why not), from the field that
        belongs to the feature's kind, or from a plain `value` given by a
        script."""
        kind = FEATURE_KINDS[spec["type"]]
        field = VALUE_FIELDS[kind]
        raw = props.get(field)
        if raw is None or (kind != "binary" and str(raw).strip() in ("", NO_FEATURE)):
            given = props.get("value")
            raw = given if given is not None else raw
        if kind == "enum":
            values = [v for v in spec.get("values") or []
                      if isinstance(v, (str, int, float)) and not isinstance(v, bool)]
            if (raw is None or str(raw).strip() in ("", NO_FEATURE)) and len(values) == 1:
                return values[0], None          # a command with one value
            value = self._coerce_setting(spec, raw)
            if value is None:
                return None, f"Choose one of: {', '.join(str(v) for v in values)}."
            return value, None
        if kind == "binary":
            value = self._coerce_setting(spec, raw)
            if value is None:
                return None, "It is either on or off."
            return value, None
        if kind == "number":
            if isinstance(raw, bool):
                raw = None
            value = self._coerce_setting(spec, raw)
            if value is None:
                return None, f"It takes {self._feature_takes(spec)}."
            return value, None
        text = str(raw if raw is not None else "").strip()
        if not text:
            return None, "Type the text to send."
        return text, None

    def _validate_set_feature_action(self, values, deviceId, errors):
        dev = self._dialog_device(deviceId)
        features = self._settable_features(dev) if dev is not None else None
        if features is None:
            errors["feature"] = ("zigbee2mqtt's description of this device has "
                                 "not arrived, so its features are not known yet.")
            return
        name = str(values.get("feature") or "").strip()
        spec = features.get(name)
        if spec is None:
            errors["feature"] = "Choose one of this device's features."
            return
        kind = FEATURE_KINDS[spec["type"]]
        _value, why = self._feature_value(spec, values)
        if why is not None:
            errors[VALUE_FIELDS[kind]] = why
        # Whatever the dialog's hidden fields held, store what is true.
        values["featureKind"] = kind
        values["featureHeld"] = "yes" if name in self._held_settings(dev) else "no"

    # ── The action ───────────────────────────────────────────────────────────

    def action_set_device_feature(self, action, dev=None, callerWaitingForResult=None):
        """Send one feature's value to the device, once."""
        dev = self._action_device(action, dev, "Set Device Feature")
        if dev is None:
            return False
        features = self._settable_features(dev)
        topic = self._set_topic(dev)
        if features is None or topic is None:
            log(f"{dev.name}: Set Device Feature not sent: zigbee2mqtt's "
                f"description of this device is not known to the plugin (it has "
                f"not arrived yet, or the device is not in zigbee2mqtt's list).",
                level="WARNING")
            return False
        props = action.props
        name = str(props.get("feature") or "").strip()
        spec = features.get(name)
        if spec is None:
            log(f"{dev.name}: Set Device Feature not sent: '{name}' is not a "
                f"feature zigbee2mqtt says this device can be told.",
                level="WARNING")
            return False
        value, why = self._feature_value(spec, props)
        if why is not None:
            log(f"{dev.name}: Set Device Feature not sent: the value for "
                f"'{name}' is not valid. {why}", level="ERROR")
            return False
        payload = self._nest({name: spec}, {name: value})
        label = self._spec_label(spec)
        if not self._publish_cmd(topic, payload, dev, f"set {label} to {value}"):
            return False
        held = self._held_settings(dev).get(name)
        if held is not None and not self._values_agree(spec, self._coerce_setting(spec, held),
                                                       value):
            log_activity(self, f"{dev.name}: '{name}' is held at {held} by its "
                               f"Device Settings, so this change lasts until the "
                               f"device's next report. {HELD_WHERE}")
        return True
