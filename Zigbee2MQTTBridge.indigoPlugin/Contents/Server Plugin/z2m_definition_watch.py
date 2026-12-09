#! /usr/bin/env python
# -*- coding: utf-8 -*-
# Filename:    z2m_definition_watch.py
# Description: Notices when zigbee2mqtt starts describing a device differently
#              (v2.21.0). After a zigbee2mqtt update or a fresh interview a
#              device can gain a feature, such as power-on behaviour, lose
#              one, or change model, and Indigo shows none of it until someone
#              runs Refresh Device Capabilities. The plugin keeps a short
#              fingerprint of each device's description (its model, and each
#              feature's property, type and access), compares it with every
#              device list, and writes one note to its own log for each change.
#
#              It only tells. A device is typed once, when it is made, and
#              nothing here retypes, recreates or changes one: that stays the
#              user's choice, through Refresh Device Capabilities. (From
#              v2.25.2 the stored make and model, which are a record and not a
#              feature, follow zigbee2mqtt by themselves: see
#              _backfill_device_details in z2m_bridge.py.)
#
#              The first list after a start is the baseline, so a start says
#              nothing. A failed interview's stand-in description (no model,
#              link quality only) is not a change: it is skipped, and the
#              device's last real description stands.
# Author:      CliveS & Claude Opus 5.5
# Date:        07-12-2026
# Version:     1.0

import z2m_helpers
from z2m_detection import _interview_unfinished

try:
    import indigo  # noqa: F401  — injected by the plugin host at runtime
except ImportError:
    indigo = None


def log_activity(*args, **kwargs):
    return z2m_helpers.log_activity(*args, **kwargs)


def _features(exposes, out=None):
    """{feature name: (type, access)} for every named feature, nested ones
    included. Anything that is not a feature is passed over."""
    out = {} if out is None else out
    if not isinstance(exposes, list):
        return out
    for entry in exposes:
        if not isinstance(entry, dict):
            continue
        name = entry.get("property") or entry.get("name")
        if name and not isinstance(name, (dict, list)):
            access = entry.get("access")
            out[str(name)] = (str(entry.get("type") or ""),
                              access if isinstance(access, int) else None)
        _features(entry.get("features"), out)
    return out


def definition_fingerprint(entry):
    """(model, {feature: (type, access)}) for a device list entry, or None
    when zigbee2mqtt has not finished describing it."""
    if not isinstance(entry, dict) or _interview_unfinished(entry):
        return None
    definition = entry.get("definition")
    if not isinstance(definition, dict):
        return None
    model = definition.get("model")
    model = "" if model is None or isinstance(model, (dict, list)) else str(model)
    return model, _features(definition.get("exposes"))


def describe_change(old, new):
    """What changed between two fingerprints, in a few words, or ''."""
    old_model, old_features = old
    new_model, new_features = new
    parts = []
    if old_model != new_model:
        parts.append(f"model {old_model or 'none'} is now {new_model or 'none'}")
    added   = sorted(set(new_features) - set(old_features))
    gone    = sorted(set(old_features) - set(new_features))
    altered = sorted(name for name in set(old_features) & set(new_features)
                     if old_features[name] != new_features[name])
    if added:
        parts.append(f"new: {', '.join(added)}")
    if gone:
        parts.append(f"gone: {', '.join(gone)}")
    if altered:
        parts.append(f"changed: {', '.join(altered)}")
    return "; ".join(parts)


class DefinitionWatchMixin:
    """See the file header above."""

    def _init_definition_watch(self):
        # (prefix, IEEE) -> the last real fingerprint seen. In memory only, so
        # the first list after a start is the baseline.
        self._definition_prints = {}   # type: dict[tuple, tuple]

    def _note_definition_changes(self, prefix, entries):
        """Compare each of this bridge's devices with its last description
        and note any change for a device that has an Indigo device."""
        for ieee, entry in entries.items():
            if not isinstance(entry, dict) or entry.get("_mqtt_prefix") != prefix:
                continue
            fingerprint = definition_fingerprint(entry)
            if fingerprint is None:
                continue                       # not described yet: no change
            key = (prefix, ieee)
            before = self._definition_prints.get(key)
            self._definition_prints[key] = fingerprint
            if before is None or before == fingerprint:
                continue
            change = describe_change(before, fingerprint)
            dev = self._indigo_device_for(prefix, ieee, entry)
            if dev is None or not change:
                continue
            log_activity(self, f"zigbee2mqtt now describes '{dev.name}' "
                               f"differently ({change}). Its Indigo device keeps "
                               f"its type and features: run Refresh Device "
                               f"Capabilities to pick this up.")

    def _indigo_device_for(self, prefix, ieee, entry):
        """This plugin's Indigo device for a zigbee2mqtt device, or None."""
        fname = str(entry.get("friendly_name") or "")
        with self.maps_lock:
            dev_id = self.ieee_map.get(ieee)
            if dev_id is None:
                dev_id = self.friendly_name_map.get((prefix, fname))
        if dev_id is None:
            return None
        try:
            return indigo.devices[dev_id]
        except KeyError:
            return None
