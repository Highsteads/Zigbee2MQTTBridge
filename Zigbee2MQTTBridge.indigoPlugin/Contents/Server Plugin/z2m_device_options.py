#! /usr/bin/env python
# -*- coding: utf-8 -*-
# Filename:    z2m_device_options.py
# Description: zigbee2mqtt's own per-device options (v2.25.0): the menu item
#              "zigbee2mqtt Device Options..." and the action "Set zigbee2mqtt
#              Device Option".
#
#              BUILT FROM THE DOCUMENTS, NOT YET PROVEN on a running
#              zigbee2mqtt. The request, its reply and where the values live
#              are as zigbee2mqtt's guide gives them ("MQTT topics and
#              messages", "Devices and groups" and "Device availability", read
#              08-12-2026).
#
#              These are settings zigbee2mqtt keeps about a device, not
#              settings of the device: how many decimal places a temperature
#              is published with, a calibration offset, how long occupancy is
#              held, debounce, and so on. The list in the dialog has two parts.
#              The device's own options come from the `options` list of its
#              definition in zigbee2mqtt's device list. The ones every device
#              has are the ones the guide lists. Each row says what the option
#              takes and what it is set to now, read from zigbee2mqtt's own
#              settings (bridge/info). Nothing is asked for: both are read
#              from what the plugin already holds.
#
#              One option is changed at a time. The value is checked against
#              the option (its type, its range, its step, its list of values)
#              from the cached definition, at save and again when the action
#              runs, so a step saved another way is checked just the same.
#              Then ONE request goes to <base>/bridge/request/device/options
#              with {"id": <zigbee2mqtt's name for the device>, "options":
#              {<the option>: <the value>}} and a transaction of ours. It is
#              never sent by itself, never on a timer and never repeated.
#
#              zigbee2mqtt's reply says what the device's options were (from)
#              and are (to) and whether zigbee2mqtt must be restarted. The
#              log says what changed in plain words. A restart that is needed,
#              an answer that does not match what was asked and an error are
#              a WARNING or an ERROR, which always reach the Event Log. The
#              cached settings are left alone: zigbee2mqtt publishes its
#              settings again when they change, and that message is their one
#              owner.
#
#              Never offered, whatever a definition lists: disabled and
#              friendly_name (they change the device in zigbee2mqtt itself),
#              retain, qos and retention (they change what the MQTT broker
#              does with the device's messages), expose_pin and any option
#              whose name suggests a secret. A group of values (a composite)
#              is not offered either: the dialog sets one value. An option
#              cannot be cleared from here.
# Author:      CliveS & Claude Fable 5.2
# Date:        08-12-2026
# Version:     1.0

import math
import re

import z2m_helpers
from z2m_detection import _interview_unfinished
from z2m_device_report import _is_secret, _join, _option_text, plain_ascii

try:
    import indigo  # noqa: F401  — injected by the plugin host at runtime
except ImportError:
    indigo = None


def log(*args, **kwargs):
    return z2m_helpers.log(*args, **kwargs)


def log_activity(*args, **kwargs):
    return z2m_helpers.log_activity(*args, **kwargs)


KIND         = "device/options"
NO_OPTION    = "none"
KIND_NONE    = "none"
HEADING      = "heading_"
GROUP        = "group"
VALUE_FIELDS = {"enum": "enumValue", "binary": "binaryValue", "number": "numberValue",
                "text": "textValue", "list": "textValue"}
SHOWN_FIELDS = ("optionNow", "optionTakes", "optionAbout")
TEXT_LIMIT   = 250
VALUES_SHOWN = 6
OTHERS_SHOWN = 6
ERROR_LIMIT  = 300
NAME_SHOWN   = 60
_NAME        = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]*")
_NUMBER      = re.compile(r"[+-]?(?:\d+\.?\d*|\.\d+)", re.ASCII)
TRUE_WORDS   = ("true", "1", "yes", "on")
FALSE_WORDS  = ("false", "0", "no", "off")

# Never offered, each with the reason the dialog and the log give.
NEVER_OFFERED = {
    "disabled": "it takes the device out of zigbee2mqtt itself, and the plugin "
                "would stop hearing from it",
    "friendly_name": "it renames the device in zigbee2mqtt itself, and the Indigo "
                     "device finds it by that name",
    "retain": "it changes what the MQTT broker keeps for the device",
    "qos": "it changes how the MQTT broker delivers the device's messages",
    "retention": "it changes how long the MQTT broker keeps the device's messages",
    "expose_pin": "it would put a lock's PIN codes in every message the lock sends",
}

NO_DEVICE   = "Choose a Zigbee device of this plugin."
NO_CHOICE   = "Choose one of this device's options."
NOT_SENT    = ("The request could not be sent to zigbee2mqtt. Check the plugin is "
               "connected to the MQTT broker, then try again.")
NOT_LISTED  = ("zigbee2mqtt's device list does not hold it yet (run Refresh Device "
               "List from MQTT)")


def _common(name, kind, about, **more):
    spec = {"name": name, "label": name.replace("_", " ").capitalize(), "kind": kind,
            "about": about}
    spec.update(more)
    return spec


# The options the guide's "Devices and groups" page lists for every device,
# and `availability` from its "Device availability" page (on or off only: a
# timeout of its own is a group of values). The words are this plugin's.
COMMON_OPTIONS = {spec["name"]: spec for spec in (
    _common("description", "text",
            "A note about the device, shown in zigbee2mqtt's own pages."),
    _common("debounce", "number",
            "Seconds zigbee2mqtt waits for the device to fall quiet before it "
            "publishes what the device sent as one message.", lo=0),
    _common("debounce_ignore", "list",
            "Names of values that are still published one by one while debounce "
            "holds the rest.", item="text"),
    _common("throttle", "number",
            "Seconds after one message in which zigbee2mqtt drops every other "
            "message from the device. Debounce wins where both are set.", lo=0),
    _common("optimistic", "binary",
            "Publish the new state as soon as a command succeeds, before the "
            "device reports it (zigbee2mqtt's default is on)."),
    _common("filtered_attributes", "list",
            "Names of values zigbee2mqtt leaves out of what it publishes for the "
            "device. The Indigo device stops being told them too.", item="text"),
    _common("filtered_cache", "list",
            "Names of values zigbee2mqtt does not carry over from one message of "
            "the device to the next.", item="text"),
    _common("filtered_optimistic", "list",
            "Names of values left out of the state published as soon as a command "
            "succeeds.", item="text"),
    _common("availability", "binary",
            "Whether zigbee2mqtt checks that this device is still there. Off stops "
            "the check for this device alone, and the Indigo device then never "
            "shows as offline."),
)}


def _plain_number(value):
    return (isinstance(value, (int, float)) and not isinstance(value, bool)
            and math.isfinite(value))


def _scalar(value):
    return isinstance(value, (str, int, float, bool))


def _n(number):
    return f"{number:g}"


def _shown(name):
    """A name someone typed, as it may be shown back."""
    return plain_ascii(str(name))[:NAME_SHOWN]


def refusal(name):
    """Why an option is never offered here, or None."""
    name = str(name)
    if name in NEVER_OFFERED:
        return f"{_shown(name)} is never offered here: {NEVER_OFFERED[name]}."
    if _is_secret(name):
        return f"{_shown(name)} is never offered here: its name suggests a secret."
    return None


def clean_option(raw):
    """One entry of a definition's `options` list as this module uses it,
    GROUP for a group of values, or None for anything that is not as
    zigbee2mqtt documents it. A limit that is not a number is dropped and the
    option kept, so nothing here can raise on what a definition holds."""
    if not isinstance(raw, dict):
        return None
    name, kind = raw.get("name"), raw.get("type")
    if not isinstance(name, str) or not isinstance(kind, str) \
            or not _NAME.fullmatch(name) or name == NO_OPTION or name.startswith(HEADING):
        return None
    if kind == "composite":
        return GROUP
    label, about = raw.get("label"), raw.get("description")
    spec = {"name": name,
            "label": label.strip() if isinstance(label, str) and label.strip()
            else name.replace("_", " ").capitalize(),
            "about": about.strip() if isinstance(about, str) else ""}
    if kind == "numeric":
        spec["kind"] = "number"
        for key, field in (("lo", "value_min"), ("hi", "value_max"), ("step", "value_step")):
            if _plain_number(raw.get(field)):
                spec[key] = raw[field]
        if spec.get("step", 1) <= 0:
            del spec["step"]
        if "lo" in spec and "hi" in spec and spec["lo"] > spec["hi"]:
            del spec["lo"], spec["hi"]
        unit = raw.get("unit")
        if isinstance(unit, str) and unit.strip():
            spec["unit"] = unit.strip()
    elif kind == "binary":
        spec["kind"] = "binary"
        on, off = raw.get("value_on", True), raw.get("value_off", False)
        if _scalar(on) and _scalar(off) and on != off:
            spec["on"], spec["off"] = on, off
    elif kind == "enum":
        values = raw.get("values")
        usable = [v for v in values if isinstance(v, (str, int, float))
                  and not isinstance(v, bool) and str(v).strip()] \
            if isinstance(values, list) else []
        if not usable:
            return None
        spec["kind"], spec["values"] = "enum", usable
    elif kind == "text":
        spec["kind"] = "text"
    elif kind == "list":
        item = raw.get("item_type")
        item_kind = item.get("type") if isinstance(item, dict) else None
        if item_kind not in ("numeric", "text"):
            return None
        spec["kind"] = "list"
        spec["item"] = "number" if item_kind == "numeric" else "text"
    else:
        return None
    return spec


def offered_options(definition):
    """(the device's own options, the ones every device has, the names that
    are groups of values), from zigbee2mqtt's definition of a device."""
    own, groups = {}, set()
    options = definition.get("options") if isinstance(definition, dict) else None
    for raw in options if isinstance(options, list) else []:
        spec = clean_option(raw)
        if spec == GROUP:
            groups.add(raw["name"])
        elif spec is not None and refusal(spec["name"]) is None:
            own.setdefault(spec["name"], spec)
    common = {name: spec for name, spec in COMMON_OPTIONS.items()
              if name not in own and name not in groups}
    return own, common, groups


def takes(spec):
    """What an option takes, in a few words."""
    kind = spec["kind"]
    if kind == "number":
        lo, hi = spec.get("lo"), spec.get("hi")
        if lo is not None and hi is not None:
            words = f"a number from {_n(lo)} to {_n(hi)}"
        elif lo is not None:
            words = f"a number of {_n(lo)} or more"
        elif hi is not None:
            words = f"a number of {_n(hi)} or less"
        else:
            words = "a number"
        if "step" in spec:
            words += f" in steps of {_n(spec['step'])}"
        if "unit" in spec:
            words += f" ({spec['unit']})"
        return words
    if kind == "binary":
        return "on or off"
    if kind == "enum":
        values = [str(v) for v in spec["values"]]
        if len(values) > VALUES_SHOWN:
            return f"{', '.join(values[:VALUES_SHOWN])} or {len(values) - VALUES_SHOWN} more"
        return _join(values, "or")
    if kind == "list":
        return ("numbers with commas between them" if spec["item"] == "number"
                else "words with commas between them")
    return "text"


def _number(raw):
    """A finite number from a number or from plain text, else None."""
    if isinstance(raw, bool):
        return None
    if isinstance(raw, (int, float)):
        number = raw
    elif isinstance(raw, str) and _NUMBER.fullmatch(raw.strip()):
        number = float(raw.strip())
    else:
        return None
    if not math.isfinite(number):
        return None
    return int(number) if number == int(number) else number


def _fits(spec, number):
    if "lo" in spec and number < spec["lo"]:
        return False
    if "hi" in spec and number > spec["hi"]:
        return False
    if "step" in spec:
        steps = (number - spec.get("lo", 0)) / spec["step"]
        return abs(steps - round(steps)) < 1e-6
    return True


def _given(spec, props):
    """What was given for the option: the dialog's field for its kind, or a
    plain `value` from a script when that field is empty."""
    raw = props.get(VALUE_FIELDS[spec["kind"]])
    if spec["kind"] == "enum" and raw is not None \
            and str(raw).strip() in [str(v) for v in spec["values"]]:
        return raw
    empty = raw is None or (spec["kind"] != "binary"
                            and isinstance(raw, str) and raw.strip() in ("", NO_OPTION))
    if empty and props.get("value") is not None:
        return props.get("value")
    return raw


def read_value(spec, props):
    """(the value to send, None), or (None, why it will not do)."""
    kind = spec["kind"]
    raw = _given(spec, props)
    if kind == "number":
        number = _number(raw)
        if number is None or not _fits(spec, number):
            return None, f"It takes {takes(spec)}."
        return number, None
    if kind == "binary":
        word = str(raw).strip().lower() if _scalar(raw) else ""
        if word in TRUE_WORDS:
            return spec.get("on", True), None
        if word in FALSE_WORDS:
            return spec.get("off", False), None
        return None, "It is either on or off."
    if kind == "enum":
        word = str(raw).strip() if _scalar(raw) and not isinstance(raw, bool) else ""
        for value in spec["values"]:
            if str(value) == word:
                return value, None
        return None, f"Choose {takes(spec)}."
    if kind == "list":
        if isinstance(raw, str):
            items = [part.strip() for part in raw.split(",") if part.strip()]
        elif isinstance(raw, (list, tuple)):
            items = list(raw)
        else:
            items = []
        if spec["item"] == "number":
            items = [_number(item) for item in items]
        elif not all(isinstance(item, str) and item.strip()
                     and len(item) <= TEXT_LIMIT for item in items):
            items = []
        else:
            items = [item.strip() for item in items]
        if not items or any(item is None for item in items):
            return None, f"It takes {takes(spec)}."
        return items, None
    text = str(raw).strip() if _scalar(raw) and not isinstance(raw, bool) else ""
    if not text:
        return None, "Type the text to send."
    if len(text) > TEXT_LIMIT:
        return None, f"The text may be up to {TEXT_LIMIT} characters long."
    return text, None


def _value_text(value):
    return plain_ascii(_option_text(value))


def _same(one, other):
    return one == other and isinstance(one, bool) == isinstance(other, bool)


class DeviceOptionsMixin:
    """See the file header above."""

    # ── What can be set, and what it is now ──────────────────────────────────

    def _option_entry(self, dev):
        """(zigbee2mqtt's record of the device, None), or (None, why its
        options cannot be set)."""
        entry = self._bridge_entry_for(dev)
        if entry is None:
            if self._disabled_in_zigbee2mqtt(dev):
                return None, "it is disabled in zigbee2mqtt"
            return None, NOT_LISTED
        if _interview_unfinished(entry):
            return None, "zigbee2mqtt has not finished interviewing it"
        if not self._option_target(entry):
            return None, "zigbee2mqtt's device list gives it no name"
        return entry, None

    @staticmethod
    def _option_target(entry):
        """zigbee2mqtt's own name for the device, as the request's id."""
        for key in ("friendly_name", "ieee_address"):
            value = entry.get(key)
            if isinstance(value, str) and value.strip():
                return value.strip()
        return ""

    def _option_spec(self, dev, name):
        """(entry, the option, None), or (None, None, why not)."""
        entry, why = self._option_entry(dev)
        if entry is None:
            return None, None, f"Nothing can be set: {why}."
        name = str(name if name is not None else "").strip()
        if name in ("", NO_OPTION) or name.startswith(HEADING):
            return None, None, NO_CHOICE
        refused = refusal(name)
        if refused is not None:
            return None, None, refused
        own, common, groups = offered_options(entry.get("definition"))
        if name in groups:
            return None, None, (f"{_shown(name)} is a group of values, which cannot "
                                f"be set from here. Use zigbee2mqtt's own pages for it.")
        spec = own.get(name) or common.get(name)
        if spec is None:
            return None, None, (f"{_shown(name)} is not one of the options "
                                f"zigbee2mqtt lists for this device.")
        return entry, spec, None

    def _option_now(self, entry, name):
        """(True, its value) when zigbee2mqtt's settings hold the option for
        this device, else (False, what is known instead)."""
        info = self._bridge_info_cache.get(entry.get("_mqtt_prefix"))
        config = info.get("config") if isinstance(info, dict) else None
        devices = config.get("devices") if isinstance(config, dict) else None
        if not isinstance(devices, dict):
            return False, "value not known yet"
        own = devices.get(entry.get("ieee_address"))
        if isinstance(own, dict) and name in own:
            return True, _value_text(own[name])
        defaults = config.get("device_options")
        if isinstance(defaults, dict) and name in defaults:
            return False, (f"not set; zigbee2mqtt's default for all devices is "
                           f"{_value_text(defaults[name])}")
        return False, "not set"

    def _option_row(self, entry, spec):
        is_set, text = self._option_now(entry, spec["name"])
        now = f"now {text}" if is_set else text
        return (spec["name"], plain_ascii(f"{spec['label']}: {takes(spec)} [{now}]"))

    # ── Dialog lists and callbacks ───────────────────────────────────────────

    def list_device_options(self, filter="", valuesDict=None, typeId="", targetId=0):
        """The options that can be set, each with what it takes and its value
        now. Read from what the plugin holds: nothing is asked."""
        dev = self._reporting_dialog_device(valuesDict, targetId)
        if dev is None:
            return [(NO_OPTION, "-- choose a device first --")]
        entry, why = self._option_entry(dev)
        if entry is None:
            return [(NO_OPTION, f"-- {why} --")]
        own, common, _groups = offered_options(entry.get("definition"))
        rows = [(NO_OPTION, "-- choose an option --")]
        if own:
            rows.append((f"{HEADING}device", "-- This device's own options --"))
            rows += [self._option_row(entry, spec) for spec in own.values()]
        rows.append((f"{HEADING}common", "-- Options every device has --"))
        rows += [self._option_row(entry, spec) for spec in common.values()]
        return rows

    def list_device_option_values(self, filter="", valuesDict=None, typeId="", targetId=0):
        dev = self._reporting_dialog_device(valuesDict, targetId)
        spec = None
        if dev is not None:
            _entry, spec, _why = self._option_spec(dev, (valuesDict or {}).get("option"))
        if spec is None or spec["kind"] != "enum":
            return [(NO_OPTION, "-- choose an option first --")]
        return [(str(value), str(value)) for value in spec["values"]]

    def device_option_chosen(self, valuesDict=None, typeId="", targetId=0):
        """The Option menu changed: show the right value field, what the
        option takes, what it is now and what zigbee2mqtt says about it."""
        if valuesDict is None:
            return valuesDict
        # Never empty: a visibility test is a "contains", and every binding
        # value contains the empty string.
        valuesDict["optionKind"] = KIND_NONE
        for field in SHOWN_FIELDS:
            valuesDict[field] = ""
        dev = self._reporting_dialog_device(valuesDict, targetId)
        if dev is None:
            return valuesDict
        entry, spec, _why = self._option_spec(dev, valuesDict.get("option"))
        if spec is None:
            return valuesDict
        valuesDict["optionKind"] = spec["kind"]
        valuesDict["optionTakes"] = plain_ascii(takes(spec))
        valuesDict["optionNow"] = self._option_now(entry, spec["name"])[1]
        valuesDict["optionAbout"] = (plain_ascii(spec["about"])
                                     or "zigbee2mqtt gives no description of it.")
        return valuesDict

    def device_option_device_chosen(self, valuesDict=None, typeId="", targetId=0):
        """Another device: its options are another list, so start again."""
        if valuesDict is None:
            return valuesDict
        valuesDict["option"] = NO_OPTION
        valuesDict["optionKind"] = KIND_NONE
        for field in SHOWN_FIELDS + ("numberValue", "textValue"):
            valuesDict[field] = ""
        valuesDict["enumValue"] = NO_OPTION
        valuesDict["binaryValue"] = False
        return valuesDict

    # ── One request ──────────────────────────────────────────────────────────

    def _device_option_job(self, dev, values, device_field):
        """((entry, option, value), None, None), or (None, the field at
        fault, why). Everything is checked here, before anything is sent."""
        if dev is None:
            return None, device_field, NO_DEVICE
        entry, spec, why = self._option_spec(dev, values.get("option"))
        if spec is None:
            return None, "option", why
        value, why = read_value(spec, values)
        if why is not None:
            return None, VALUE_FIELDS[spec["kind"]], why
        return (entry, spec, value), None, None

    def _send_device_option(self, dev, entry, spec, value, via):
        """Publish the one request. False when it could not be sent."""
        prefix = entry.get("_mqtt_prefix") or self._device_prefix(dev)
        name = spec["name"]
        sent = self._bridge_request(
            prefix, KIND, {"id": self._option_target(entry), "options": {name: value}},
            name=dev.name, option=name, value=value, via=via)
        if not sent:
            return False
        said = (f"{dev.name}: asked zigbee2mqtt on '{self._bridge_label(prefix)}' to set "
                f"its option {name} to {_value_text(value)}. The log says what it answers.")
        if via == "menu":
            log(said)
        else:
            log_activity(self, said)
        return True

    def menu_device_options(self, valuesDict=None, typeId=None):
        values = valuesDict if valuesDict is not None else {}
        errors = indigo.Dict()
        dev = self._reporting_device(values.get("targetDevice"))
        job, field, why = self._device_option_job(dev, values, "targetDevice")
        if job is None:
            errors[field] = why
        elif not self._send_device_option(dev, *job, via="menu"):
            errors["option"] = NOT_SENT
        if len(errors):
            return (False, valuesDict, errors)
        return True

    def _validate_device_option_action(self, valuesDict, deviceId, errors):
        job, field, why = self._device_option_job(
            self._reporting_device(deviceId), valuesDict, "option")
        if job is None:
            errors[field] = why
            return
        # Whatever the dialog's hidden field held, store what is true.
        valuesDict["optionKind"] = job[1]["kind"]

    def action_set_device_option(self, action, dev=None, callerWaitingForResult=None):
        """Change one option of the device in zigbee2mqtt, once."""
        where = "Set zigbee2mqtt Device Option"
        dev = self._action_device(action, dev, where)
        if dev is None:
            return False
        job, _field, why = self._device_option_job(
            dev if self._reporting_radio(dev) else None, action.props, "option")
        if job is None:
            log(f"{dev.name}: {where} sent nothing: {why}", level="WARNING")
            return False
        if not self._send_device_option(dev, *job, via="action"):
            log(f"{dev.name}: {where} sent nothing: {NOT_SENT}", level="WARNING")
            return False
        return True

    # ── What zigbee2mqtt answered ────────────────────────────────────────────

    def _report_device_option(self, prefix, request, data, ok, error):
        name = request.get("name", "The device")
        option = request.get("option", "the option")
        where = f"zigbee2mqtt on '{self._bridge_label(prefix)}'"
        if not ok:
            reason = plain_ascii(str(error)).strip()[:ERROR_LIMIT].rstrip(". ")
            log(f"{name}: {where} did not change its option {option}. It answered: "
                f"{reason or 'no reason given'}.", level="ERROR")
            return
        data = data if isinstance(data, dict) else {}
        before = data.get("from") if isinstance(data.get("from"), dict) else {}
        after = data.get("to") if isinstance(data.get("to"), dict) else {}
        worry = False
        if option not in after:
            said = (f"answered that it was done, but its answer does not show {option}, "
                    f"so the plugin cannot say what changed")
            worry = True
        else:
            new = _value_text(after[option])
            if option not in before:
                said = f"set {option} to {new} (it was not set before)"
            elif _same(before[option], after[option]):
                said = f"reports nothing changed: {option} was already {new}"
            else:
                said = f"changed {option} from {_value_text(before[option])} to {new}"
            if "value" in request and not _same(request["value"], after[option]):
                said += (f". {_value_text(request['value'])} was asked for, so check "
                         f"the option in zigbee2mqtt")
                worry = True
        line = f"{name}: {where} {said}."
        others = self._other_option_changes(before, after, option)
        if others:
            line += f" It also {_join(others)}."
        restart = data.get("restart_required")
        if restart is True:
            line += (" zigbee2mqtt must be restarted before this takes effect: use "
                     "Restart zigbee2mqtt in the plugin's menu.")
            worry = True
        elif restart is False and (others or "nothing changed" not in said):
            line += " No restart of zigbee2mqtt is needed."
        if worry:
            log(line, level="WARNING")
        elif request.get("via") == "menu":
            log(line)
        else:
            log_activity(self, line)

    @staticmethod
    def _other_option_changes(before, after, option):
        """Anything else zigbee2mqtt reports as different, without a name
        that suggests a secret."""
        changes = []
        for key in sorted(set(before) | set(after), key=str):
            if key == option or _is_secret(key):
                continue
            name = _shown(key)
            if key not in before:
                changes.append(f"set {name} to {_value_text(after[key])}")
            elif key not in after:
                changes.append(f"removed {name} (it was {_value_text(before[key])})")
            elif not _same(before[key], after[key]):
                changes.append(f"changed {name} from {_value_text(before[key])} "
                               f"to {_value_text(after[key])}")
        if len(changes) > OTHERS_SHOWN:
            more = len(changes) - OTHERS_SHOWN
            changes = changes[:OTHERS_SHOWN] + [f"made {more} more "
                                                f"{'change' if more == 1 else 'changes'}"]
        return changes
