#! /usr/bin/env python
# -*- coding: utf-8 -*-
# Filename:    z2m_device_report.py
# Description: Report Device Details... (v2.21.0). One block in the Event Log
#              holding what a forum helper asks about a Zigbee device: what
#              zigbee2mqtt says it is (model, maker, firmware, power, the
#              interview, addresses, endpoints and clusters, bindings and
#              reporting, every feature and whether it can be set or asked
#              for, its options in zigbee2mqtt's settings, availability, last
#              seen and link quality), and what Indigo holds for it (type, id,
#              abilities, and each managed setting with whether the device
#              agrees).
#
#              It reads only the plugin's own copies of zigbee2mqtt's device
#              list and settings and the Indigo device, so it asks nothing of
#              the device or zigbee2mqtt. No secret goes in it: not the network
#              key, not the broker password, and no option whose name suggests
#              a secret. It still holds the device's addresses and names, so
#              the guide says to read it before posting it anywhere public.
#
#              A device zigbee2mqtt has no Indigo device for can be reported
#              too, from the list alone.
# Author:      CliveS & Claude Opus 5.5
# Date:        08-12-2026
# Version:     1.0

import json
import re
import unicodedata

import z2m_helpers
from z2m_detection import _interview_unfinished
from z2m_groups import is_group
from z2m_replace_marks import is_replaced
from z2m_secondary import is_secondary

try:
    import indigo  # noqa: F401  — injected by the plugin host at runtime
except ImportError:
    indigo = None


def log(*args, **kwargs):
    return z2m_helpers.log(*args, **kwargs)


REPORT_MENU_ID = "reportDeviceDetailsMenu"
# The list value of a device only zigbee2mqtt knows: "ieee:" and its address.
ZIGBEE_ONLY    = "ieee:"
# An option whose name holds one of these is left out of the report.
SECRET_WORDS   = ("password", "passwd", "passphrase", "secret", "token", "key",
                  "install", "credential", "auth", "user_code", "usercode",
                  "pin_code", "pincode")
# Short ones count only as a whole word of the name ("pin", "PIN", "doorPin",
# "wifi_pass"), so "mapping" and "bypass_time" are not taken for secrets.
SECRET_WHOLE_WORDS = frozenset({"pin", "pass", "pwd", "psk"})
_WORD_BREAK    = re.compile(r"(?<=[a-z0-9])(?=[A-Z])|[^A-Za-z0-9]+")
# zigbee2mqtt's units and labels carry these; the Event Log is kept ASCII.
_PLAIN_TEXT    = {"\u00b0C": "degC", "\u00b0F": "degF", "\u00b0": "deg",
                  "\u00b5": "u", "\u03bc": "u", "\u00b2": "2", "\u00b3": "3",
                  "\u2103": "degC", "\u2109": "degF", "\u2126": "ohm",
                  "\u03a9": "ohm", "\u2013": "-", "\u2014": "-",
                  "\u2018": "'", "\u2019": "'", "\u201c": '"', "\u201d": '"',
                  "\u00d7": "x", "\u2026": "..."}
# Longest option value shown, in characters.
VALUE_LIMIT    = 200


def _join(items, word="and"):
    items = [str(i) for i in items]
    if len(items) <= 1:
        return "".join(items)
    return f"{', '.join(items[:-1])} {word} {items[-1]}"


def _text(value):
    """A plain value as text, or '' for nothing, a dict or a list."""
    if value is None or isinstance(value, (dict, list, tuple, set)):
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    return str(value).strip()


def _is_secret(name):
    text = str(name)
    low = text.lower()
    if any(word in low for word in SECRET_WORDS):
        return True
    words = {w.lower() for w in _WORD_BREAK.split(text) if w}
    return bool(words & SECRET_WHOLE_WORDS)


def plain_ascii(text):
    """A report line as plain ASCII: a degree sign becomes 'deg', an accent
    is dropped, and anything else that is not ASCII becomes '?'."""
    text = str(text)
    if text.isascii():
        return text
    for odd, plain in _PLAIN_TEXT.items():
        text = text.replace(odd, plain)
    text = "".join(c for c in unicodedata.normalize("NFKD", text)
                   if not unicodedata.combining(c))
    return text.encode("ascii", "replace").decode("ascii")


def _without_secrets(value):
    """A copy of an option value with every key that suggests a secret gone."""
    if isinstance(value, dict):
        return {str(k): _without_secrets(v) for k, v in value.items()
                if not _is_secret(k)}
    if isinstance(value, (list, tuple)):
        return [_without_secrets(v) for v in value]
    return value


def _option_text(value):
    if isinstance(value, (dict, list, tuple)):
        text = json.dumps(_without_secrets(value), default=str, sort_keys=True)
    else:
        text = _text(value) or ('""' if value == "" else "none")
    if len(text) > VALUE_LIMIT:
        text = f"{text[:VALUE_LIMIT]} ... (cut)"
    return text


def _access_words(access):
    """zigbee2mqtt's access bits in words: 1 reported, 2 can be set, 4 can be
    asked for."""
    if not isinstance(access, int) or isinstance(access, bool) or access <= 0:
        return "access not given"
    words = []
    if access & 1:
        words.append("reported")
    if access & 2:
        words.append("can be set")
    if access & 4:
        words.append("can be asked for")
    return _join(words) or "access not given"


def _kind_words(feature):
    kind = _text(feature.get("type")) or "type not given"
    if kind == "numeric":
        low, high = _text(feature.get("value_min")), _text(feature.get("value_max"))
        if low and high:
            kind += f" {low} to {high}"
        unit = _text(feature.get("unit"))
        if unit:
            kind += f", {unit}"
    elif kind == "enum":
        values = feature.get("values")
        if isinstance(values, list):
            shown = [_text(v) for v in values if _text(v)]
            if shown:
                kind += f": {_join(shown, 'or')}"
    return kind


def feature_lines(exposes, parent=""):
    """One line per feature, nested ones included, a composite's parts
    named after it ('color.x')."""
    lines = []
    if not isinstance(exposes, list):
        return lines
    for entry in exposes:
        if not isinstance(entry, dict):
            continue
        prop = _text(entry.get("property")) or _text(entry.get("name"))
        sub = entry.get("features")
        if isinstance(sub, list) and sub:
            inner = parent
            if prop and entry.get("type") == "composite":
                lines.append(f"    {parent}{prop} (composite): "
                             f"{_access_words(entry.get('access'))}.")
                inner = f"{parent}{prop}."
            lines.extend(feature_lines(sub, inner))
            continue
        if not prop:
            continue
        lines.append(f"    {parent}{prop} ({_kind_words(entry)}): "
                     f"{_access_words(entry.get('access'))}.")
    return lines


def _number(value):
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    try:
        return int(str(value).strip(), 0)
    except (TypeError, ValueError):
        return None


class DeviceReportMixin:
    """See the file header above."""

    # ── The list ─────────────────────────────────────────────────────────────

    def list_report_devices(self, filter="", valuesDict=None, typeId="", targetId=0):
        """This plugin's Zigbee devices, then the devices zigbee2mqtt lists
        that have no Indigo device. No coordinators, groups or split-out
        devices."""
        rows, radios, names = [], set(), set()
        for dev in indigo.devices.iter(self.pluginId):
            if (dev.deviceTypeId == "z2mCoordinator" or is_group(dev)
                    or is_secondary(dev) or is_replaced(dev)):
                continue    # a retired copy shares its radio with the kept device (2.27.2)
            props = dev.pluginProps
            ieee = str(props.get("ieee_address") or "").strip()
            fname = str(props.get("friendly_name") or "").strip()
            if ieee:
                radios.add(ieee)
            if fname:
                names.add((self._device_prefix(dev), fname))
            rows.append((str(dev.id), dev.name))
        for ieee, entry in sorted((self.bridge_devices or {}).items()):
            if not isinstance(entry, dict) or ieee in radios or "," in str(ieee):
                continue
            prefix = entry.get("_mqtt_prefix") or self._topic_prefix()
            fname = _text(entry.get("friendly_name")) or ieee
            if (prefix, fname) in names:
                continue
            rows.append((f"{ZIGBEE_ONLY}{ieee}",
                         f"{fname} (zigbee2mqtt only, no Indigo device)"))
        return sorted(rows, key=lambda row: row[1].lower())

    # ── The menu ─────────────────────────────────────────────────────────────

    def menu_report_device(self, valuesDict=None, typeId=None):
        chosen = _text((valuesDict or {}).get("targetDevice"))
        dev, entry, prefix = self._report_subject(chosen)
        if dev is None and entry is None:
            log("Report Device Details: No device chosen, or the one chosen is no "
                "longer known. Choose a device from the list.", level="WARNING")
            return True
        log("\n".join(plain_ascii(line)
                      for line in self._device_report_lines(dev, entry, prefix)))
        return True

    def _report_subject(self, chosen):
        """(Indigo device or None, zigbee2mqtt entry or None, prefix)."""
        if chosen.startswith(ZIGBEE_ONLY):
            ieee = chosen[len(ZIGBEE_ONLY):].strip()
            entry = (self.bridge_devices or {}).get(ieee)
            if not isinstance(entry, dict):
                return None, None, None
            prefix = entry.get("_mqtt_prefix") or self._topic_prefix()
            return self._indigo_device_for(prefix, ieee, entry), entry, prefix
        try:
            dev = indigo.devices[int(chosen)]
        except (KeyError, TypeError, ValueError):
            return None, None, None
        if (getattr(dev, "pluginId", self.pluginId) != self.pluginId
                or dev.deviceTypeId == "z2mCoordinator" or is_group(dev)
                or is_secondary(dev)):
            return None, None, None
        entry = self._bridge_entry_for(dev)
        return dev, entry, self._device_prefix(dev)

    # ── The block ────────────────────────────────────────────────────────────

    def _device_report_lines(self, dev, entry, prefix):
        title = dev.name if dev is not None else _text((entry or {}).get("friendly_name"))
        lines = [f"Device details for '{title}'. Read it through before posting it "
                 f"anywhere public: it holds the device's addresses and names."]
        sections = ((self._report_zigbee, (entry, prefix, dev)),
                    (self._report_indigo, (dev, entry)))
        for build, args in sections:
            try:
                lines.extend(build(*args))
            except Exception as e:   # one odd field must not lose the block
                lines.append(f"  (this part could not be read: {type(e).__name__})")
        return lines

    def _report_zigbee(self, entry, prefix, dev):
        if not isinstance(entry, dict):
            return [f"zigbee2mqtt on '{self._bridge_label(prefix)}': its device list has no entry for "
                    f"this device, so only Indigo's side is shown."]
        lines = [f"zigbee2mqtt on '{self._bridge_label(prefix)}', from the plugin's copy of its device list:"]
        definition = entry.get("definition")
        definition = definition if isinstance(definition, dict) else {}
        fname = _text(entry.get("friendly_name"))
        lines.append(f"  Name: {fname or 'not given'}.")
        if entry.get("supported") is False:
            lines.append("  zigbee2mqtt does not support this device, so it may "
                         "offer only basic features until support is added.")
        if _interview_unfinished(entry):
            lines.append("  zigbee2mqtt has not finished interviewing this device, "
                         "so what follows may be incomplete or a stand-in.")
        model, vendor = _text(definition.get("model")), _text(definition.get("vendor"))
        about = _text(definition.get("description"))
        line = f"  Model: {model or 'not given'}"
        if vendor:
            line += f", made by {vendor}"
        if about:
            line += f" ({about})"
        lines.append(line + ".")
        model_id, maker = _text(entry.get("model_id")), _text(entry.get("manufacturer"))
        if model_id or maker:
            lines.append(f"  As the device names itself: model {model_id or 'not given'}, "
                         f"manufacturer {maker or 'not given'}.")
        note = _text(entry.get("description"))
        if note:
            lines.append(f"  Description in zigbee2mqtt: {note}.")
        build, date = _text(entry.get("software_build_id")), _text(entry.get("date_code"))
        lines.append(f"  Firmware: build {build or 'not given'}, date code "
                     f"{date or 'not given'}.")
        lines.append(f"  Power: {_text(entry.get('power_source')) or 'not given'}.")
        state = _text(entry.get("interview_state"))
        if not state and isinstance(entry.get("interview_completed"), bool):
            state = "completed" if entry["interview_completed"] else "not completed"
        supported = entry.get("supported")
        lines.append(f"  Interview: {state or 'not given'}. Supported: "
                     f"{'yes' if supported is True else 'no' if supported is False else 'not given'}.")
        network = _number(entry.get("network_address"))
        address = (f"{network} (0x{network:04x})" if network is not None and network >= 0
                   else "not given")
        lines.append(f"  IEEE address: {_text(entry.get('ieee_address')) or 'not given'}. "
                     f"Network address: {address}. Type: "
                     f"{_text(entry.get('type')) or 'not given'}.")
        lines.extend(self._report_endpoints(entry.get("endpoints")))
        features = feature_lines(definition.get("exposes"))
        lines.append("  Features:" if features else "  Features: none listed.")
        lines.extend(features)
        lines.extend(self._report_options(prefix, entry))
        lines.extend(self._report_live(prefix, fname, dev))
        return lines

    def _report_endpoints(self, endpoints):
        if not isinstance(endpoints, dict) or not endpoints:
            return ["  Endpoints: none listed."]
        lines = []
        for ep_id in sorted(endpoints, key=lambda k: (_number(k) is None, _number(k) or 0, str(k))):
            ep = endpoints.get(ep_id)
            ep = ep if isinstance(ep, dict) else {}
            clusters = ep.get("clusters")
            clusters = clusters if isinstance(clusters, dict) else {}
            ins = [_text(c) for c in (clusters.get("input") or []) if _text(c)] \
                if isinstance(clusters.get("input"), list) else []
            outs = [_text(c) for c in (clusters.get("output") or []) if _text(c)] \
                if isinstance(clusters.get("output"), list) else []
            lines.append(f"  Endpoint {ep_id}: input clusters {_join(ins) or 'none'}, "
                         f"output clusters {_join(outs) or 'none'}.")
            bindings = ep.get("bindings")
            for binding in bindings if isinstance(bindings, list) else []:
                text = self._binding_text(binding)
                if text:
                    lines.append(f"    Binding: {text}.")
            reportings = ep.get("configured_reportings")
            for rep in reportings if isinstance(reportings, list) else []:
                if not isinstance(rep, dict):
                    continue
                lines.append(
                    f"    Reporting: {_text(rep.get('cluster')) or 'cluster not given'} "
                    f"{_text(rep.get('attribute')) or 'attribute not given'}, no more "
                    f"often than every {_text(rep.get('minimum_report_interval')) or '?'} "
                    f"seconds, at least every "
                    f"{_text(rep.get('maximum_report_interval')) or '?'} seconds, and on "
                    f"a change of {_text(rep.get('reportable_change')) or '?'}.")
        return lines

    def _binding_text(self, binding):
        if not isinstance(binding, dict):
            return ""
        cluster = _text(binding.get("cluster")) or "a cluster"
        target = binding.get("target")
        target = target if isinstance(target, dict) else {}
        if target.get("type") == "group":
            return f"{cluster} to group {_text(target.get('id')) or 'not given'}"
        ieee = _text(target.get("ieee_address"))
        if not ieee:
            return f"{cluster} to a target not given"
        known = ""
        if ieee in getattr(self, "_coordinator_ieees", set()):
            known = " (the coordinator)"
        else:
            other = (self.bridge_devices or {}).get(ieee)
            if isinstance(other, dict) and _text(other.get("friendly_name")):
                known = f" ({_text(other.get('friendly_name'))})"
        ep = _text(target.get("endpoint"))
        return f"{cluster} to {ieee}{known}" + (f" endpoint {ep}" if ep else "")

    def _report_options(self, prefix, entry):
        """The device's own options in zigbee2mqtt's settings (bridge/info),
        without anything that suggests a secret."""
        info = self._bridge_info_cache.get(prefix)
        config = info.get("config") if isinstance(info, dict) else None
        devices = config.get("devices") if isinstance(config, dict) else None
        if not isinstance(devices, dict):
            return ["  Options in zigbee2mqtt's settings: not known (its settings "
                    "have not arrived, or do not list devices)."]
        ieee = _text(entry.get("ieee_address"))
        options = devices.get(ieee)
        if not isinstance(options, dict):
            return ["  Options in zigbee2mqtt's settings: none beyond its name."]
        shown, hidden = [], 0
        for key in sorted(options, key=str):
            if key == "friendly_name":
                continue
            if _is_secret(key):
                hidden += 1
                continue
            shown.append(f"{key} {_option_text(options[key])}")
        line = f"  Options in zigbee2mqtt's settings: {_join(shown) or 'none beyond its name'}."
        if hidden:
            line += (f" {hidden} more left out, as {'its name suggests' if hidden == 1 else 'their names suggest'}"
                     f" a secret.")
        return [line]

    def _report_live(self, prefix, fname, dev):
        lines = []
        verdict = self._availability_cache.get((prefix, fname)) if fname else None
        if not verdict and dev is not None:
            verdict = _text(dev.states.get("availability"))
        lines.append(f"  Availability: {verdict or 'not reported (availability tracking may be off)'}.")
        if dev is None:
            lines.append("  Last seen and link quality: not known here, as they come "
                         "with the device's own messages and it has no Indigo device.")
            return lines
        seen = _text(dev.states.get("lastSeen"))
        quality = _text(dev.states.get("linkQuality"))
        lines.append(f"  Last seen: {seen or 'not reported'}. Link quality: "
                     f"{quality or 'not reported'}.")
        return lines

    def _report_indigo(self, dev, entry):
        if dev is None:
            return ["Indigo: no Indigo device for it. Discover & Create Devices "
                    "makes one, unless it is on the Never Create list."]
        props = dev.pluginProps
        lines = ["Indigo:",
                 f"  Device '{dev.name}', id {dev.id}, type {dev.deviceTypeId}"
                 f"{'' if getattr(dev, 'enabled', True) else ', disabled'}."]
        abilities = [f"{key} {'yes' if z2m_helpers._payload_bool(props.get(key)) else 'no'}"
                     for key in sorted(props.keys()) if str(key).startswith("has_")]
        lines.append(f"  Abilities: {_join(abilities) or 'none recorded'}.")
        lines.extend(self._report_managed(dev))
        lines.extend(self._report_held_reporting(dev))      # v2.24.0
        return lines

    def _report_managed(self, dev):
        intended = self._intended_settings(dev.ownerProps)
        if not intended:
            return ["  Managed settings: none kept."]
        specs = {self._spec_name(s): s for s in self._managed_settings_for(dev)}
        lines = []
        for name, raw in sorted(intended.items()):
            spec = specs.get(name)
            if _is_secret(name):
                # A lock's code, say: that one is kept is worth saying, what
                # it is kept at is not (F1 audit, item 2).
                gone = "" if spec is not None else (", but zigbee2mqtt no longer "
                                                    "offers it for this device")
                lines.append(f"  Managed setting {name}: kept (its value is not "
                             f"shown){gone}.")
                continue
            if spec is None:
                lines.append(f"  Managed setting {name}: kept at {raw}, but zigbee2mqtt "
                             f"no longer offers it for this device.")
                continue
            want = self._coerce_setting(spec, raw)
            have = self._reported_setting(dev, spec)
            agree = self._compare_values(spec, want, have)
            if have is None:
                verdict = "the device has not reported it yet"
            elif agree is True:
                verdict = f"the device reports {_option_text(have)}, so it agrees"
            elif agree is False:
                verdict = f"the device reports {_option_text(have)}, so it differs"
            else:
                verdict = (f"the device reports {_option_text(have)}, which cannot be "
                           f"compared")
            lines.append(f"  Managed setting {name}: kept at {raw}, and {verdict}.")
        return lines
