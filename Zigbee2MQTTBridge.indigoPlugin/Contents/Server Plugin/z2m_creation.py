#! /usr/bin/env python
# -*- coding: utf-8 -*-
# Filename:    z2m_creation.py
# Description: What the plugin makes by itself (v2.21.0). Three settings in
#              the Configure window:
#
#              - Create New Devices by Themselves (on unless changed): a
#                device or group that joins zigbee2mqtt gets its Indigo device
#                at once. Off, nothing is made until Discover & Create Devices
#                is run.
#              - Folder for New Devices (blank means the usual "Zigbee2MQTT").
#              - Never Create: zigbee2mqtt names or IEEE addresses, with * as
#                a wildcard, that neither the automatic path nor Discover &
#                Create ever makes a device for.
#
#              They govern only what is made. A device Indigo already has is
#              never moved, changed or deleted by any of them, and the
#              defaults behave exactly as before.
#
#              A device skipped because it is on the Never Create list is
#              named once per start in the plugin's own log, so the Event Log
#              stays quiet and the choice is still traceable.
# Author:      CliveS & Claude Opus 5.5
# Date:        08-12-2026
# Version:     1.0

import re

import z2m_helpers
from z2m_constants import DEVICE_FOLDER_NAME
from z2m_helpers import _payload_bool


def log_activity(*args, **kwargs):
    return z2m_helpers.log_activity(*args, **kwargs)


PREF_AUTO_CREATE  = "autoCreateDevices"
PREF_FOLDER_NAME  = "newDeviceFolderName"
PREF_NEVER_CREATE = "neverCreateDevices"


def never_create_patterns(raw):
    """The Never Create entries as typed, from text separated by commas or
    line breaks (an Indigo text field holds one line, so commas are the usual
    way). Blank entries are dropped. Matching ignores case."""
    if raw is None or isinstance(raw, bool):
        return []
    entries = re.split(r"[,\r\n]+", str(raw))
    return [entry.strip() for entry in entries if entry.strip()]


def wildcard_match(pattern, name):
    """True when `name` matches `pattern` whole, where * stands for any run
    of characters and every other character, ? and [ included, stands for
    itself. Case is ignored.

    Done by finding the pieces between the stars in order, which takes time
    in step with the length of the name. The regular expression this
    replaces took 5.6 s on the message thread for '*a*a*a*a*a*a*a*a*a*b'
    against forty a's (F1 audit, item 3)."""
    name = name.lower()
    parts = pattern.lower().split("*")
    if len(parts) == 1:
        return name == parts[0]
    first, last = parts[0], parts[-1]
    if len(name) < len(first) + len(last) \
            or not name.startswith(first) or not name.endswith(last):
        return False
    at, end = len(first), len(name) - len(last)
    for part in parts[1:-1]:
        if not part:
            continue              # two stars together are one
        found = name.find(part, at, end)
        if found < 0:
            return False
        at = found + len(part)
    return True


def never_create_match(patterns, *names):
    """The first entry that matches one of `names` whole, or None."""
    wanted = [str(n).strip() for n in names if n is not None and str(n).strip()]
    for pattern in patterns:
        if any(wildcard_match(pattern, name) for name in wanted):
            return pattern
    return None


class CreationChoicesMixin:
    """See the file header above."""

    def _init_creation_choices(self):
        # (prefix, zigbee2mqtt name) already named in the plugin's own log as
        # on the Never Create list since this start.
        self._never_noted = set()   # type: set[tuple]

    def _auto_create_on(self):
        """Create New Devices by Themselves: on unless the user turned it off.
        A never-saved install has no value, which is on."""
        raw = self.pluginPrefs.get(PREF_AUTO_CREATE, True)
        if raw is None or (isinstance(raw, str) and not raw.strip()):
            return True
        value = _payload_bool(raw)
        return True if value is None else value

    def _new_device_folder_name(self):
        """The folder new devices go in: the user's choice, or "Zigbee2MQTT"."""
        raw = self.pluginPrefs.get(PREF_FOLDER_NAME, "")
        name = "" if raw is None or isinstance(raw, bool) else str(raw).strip()
        return name or DEVICE_FOLDER_NAME

    def _never_create(self, prefix, fname, ieee="", what="device"):
        """True when the Never Create list covers this device or group, and
        then name it once per start in the plugin's own log."""
        patterns = never_create_patterns(self.pluginPrefs.get(PREF_NEVER_CREATE, ""))
        if not patterns:
            return False
        matched = never_create_match(patterns, fname, ieee)
        if matched is None:
            return False
        key = (prefix, str(fname))
        if key not in self._never_noted:
            self._never_noted.add(key)
            log_activity(self, f"No Indigo device made for the zigbee2mqtt {what} "
                               f"'{fname}' on '{self._bridge_label(prefix)}': it is on the Never Create "
                               f"list in the plugin's Configure window (entry "
                               f"'{matched}').")
        return True
