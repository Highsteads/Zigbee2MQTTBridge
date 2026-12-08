#! /usr/bin/env python
# -*- coding: utf-8 -*-
# Filename:    z2m_bridge_settings.py
# Description: zigbee2mqtt's own settings, read from each bridge's bridge/info
#              (v2.21.0). Test MQTT Connection says, one plain line each,
#              whether output, retain, last_seen and availability suit the
#              plugin, with the zigbee2mqtt version and the coordinator's type
#              and firmware revision. Show Plugin Info shows the versions.
#
#              A few zigbee2mqtt settings break the plugin without a word:
#              with output set to attribute alone every device goes quiet,
#              with retain forced off the broker keeps no device list for the
#              plugin after a restart, and with last_seen off Last Seen never
#              moves. Node-RED's bridge node checks the same.
#
#              Read only. Nothing here asks zigbee2mqtt for anything: it reads
#              the copy of bridge/info the plugin already holds, and says so
#              when there is none yet rather than guessing. zigbee2mqtt leaves
#              the network key out of bridge/info's config itself.
# Author:      CliveS & Claude Opus 5.5
# Date:        07-12-2026
# Version:     1.0

from z2m_availability_config import HOW_TO_TURN_ON
from z2m_helpers import _payload_bool

# The output settings that still publish each device's readings as one JSON
# message, which is all the plugin reads.
JSON_OUTPUTS = ("json", "attribute_and_json")
# zigbee2mqtt's own default for last_seen: off.
LAST_SEEN_OFF = "disable"


def _text(value):
    """A plain setting as text, or "" for a missing, empty or nested one."""
    if value is None or isinstance(value, (dict, list, tuple, bool)):
        return ""
    return str(value).strip()


def _section(container, key):
    value = container.get(key) if isinstance(container, dict) else None
    return value if isinstance(value, dict) else {}


def read_bridge_settings(info):
    """What the checks need from one bridge/info payload, or None when there
    is none. A field zigbee2mqtt did not send is None, never a guess."""
    if not isinstance(info, dict):
        return None
    config   = _section(info, "config")
    advanced = _section(config, "advanced")
    mqtt     = _section(config, "mqtt")
    coord    = _section(info, "coordinator")
    meta     = _section(coord, "meta")
    retain_off = None
    if "force_disable_retain" in mqtt:
        retain_off = _payload_bool(mqtt["force_disable_retain"])
    return {
        "has_config":       bool(config),
        "version":          _text(info.get("version")),
        "coordinator_type": _text(coord.get("type")),
        "firmware":         _text(meta.get("revision")),
        "output":           _text(advanced.get("output")) if "output" in advanced else None,
        "retain_off":       retain_off,
        "last_seen":        _text(advanced.get("last_seen")) if "last_seen" in advanced else None,
    }


def versions_text(settings):
    """'zigbee2mqtt 2.6.3, coordinator zStack3x0, firmware revision 20240710'."""
    version  = settings.get("version") or "version not given"
    ctype    = settings.get("coordinator_type") or "type not given"
    firmware = settings.get("firmware") or "not given"
    return f"zigbee2mqtt {version}, coordinator {ctype}, firmware revision {firmware}"


def settings_lines(settings):
    """[(verdict, text)] for output, retain and last_seen. verdict is True
    (suits the plugin), False (stops it working) or None (worth knowing)."""
    if not settings.get("has_config"):
        return [(None, "its bridge/info carries no settings, so output, retain "
                       "and last_seen cannot be checked.")]
    lines = []
    output = settings.get("output")
    if output is None:
        lines.append((True, "output is not set, so zigbee2mqtt sends json, which "
                            "the plugin needs."))
    elif output in JSON_OUTPUTS:
        lines.append((True, f"output is {output}, so readings arrive as json, "
                            f"which the plugin needs."))
    else:
        shown = output or "not readable"
        lines.append((False, f"output is {shown}, so readings do not arrive as "
                             f"json and the plugin hears nothing from its "
                             f"devices. Set output to json in zigbee2mqtt."))
    if settings.get("retain_off") is True:
        lines.append((False, "retain is forced off (mqtt.force_disable_retain), "
                             "so the broker keeps no device list and after a "
                             "restart the plugin has none until zigbee2mqtt "
                             "sends one by itself. Turn force_disable_retain "
                             "off in zigbee2mqtt."))
    else:
        lines.append((True, "retain is not forced off, so the broker keeps the "
                            "device list for the plugin."))
    last_seen = settings.get("last_seen")
    if last_seen is None or last_seen.lower() in (LAST_SEEN_OFF, ""):
        lines.append((None, "last_seen is off, so each device's Last Seen never "
                            "moves. Set last_seen to ISO_8601 in zigbee2mqtt to "
                            "have it."))
    else:
        lines.append((True, f"last_seen is {last_seen}, so Last Seen moves."))
    return lines


def availability_line(verdict):
    """The availability check (v2.19.0) as one plain line."""
    if verdict == "enabled":
        return (True, "availability tracking is on, so a device that stops "
                      "answering is shown offline.")
    if verdict == "some devices":
        return (True, "availability tracking is off in general but on for some "
                      "devices, so only those are shown offline when they stop "
                      "answering.")
    if verdict in ("disabled", "probably off"):
        return (False, f"availability tracking is {verdict}, so a device that "
                       f"stops answering is not reported. {HOW_TO_TURN_ON}")
    return (None, "whether availability tracking is on is not known yet.")


class BridgeSettingsMixin:
    """See the file header above."""

    # v2.21.0: the coordinator's firmware revision, from bridge/info, and the
    # low battery summary (z2m_battery_summary).
    _F1_COORDINATOR_STATES = ("coordinatorFirmware", "lowBatteryCount",
                              "lowBatteryNames")

    def _bridge_settings(self, prefix):
        return read_bridge_settings(self._bridge_info_cache.get(prefix))

    def _settings_check_lines(self, prefix):
        """[(verdict, text)] for Test MQTT Connection, one bridge."""
        settings = self._bridge_settings(prefix)
        if settings is None:
            return [(None, "zigbee2mqtt has not sent its settings (bridge/info) "
                           "yet, so they cannot be checked.")]
        lines = [(None, versions_text(settings) + ".")]
        lines += settings_lines(settings)
        lines.append(availability_line(self._availability_verdict(prefix)))
        return lines

    def _settings_problems(self, prefix):
        """Short reasons for the connection test's verdict: the settings that
        stop the plugin hearing its devices. Availability has its own
        (_availability_problem), as before."""
        settings = self._bridge_settings(prefix)
        if settings is None or not settings.get("has_config"):
            return []
        problems = []
        output = settings.get("output")
        if output is not None and output not in JSON_OUTPUTS:
            problems.append(f"zigbee2mqtt on '{self._bridge_label(prefix)}' does not send json "
                            f"(output: {output or 'not readable'})")
        if settings.get("retain_off") is True:
            problems.append(f"zigbee2mqtt on '{self._bridge_label(prefix)}' forces retain off, so "
                            f"the broker keeps no device list")
        return problems

    def _versions_extra(self, prefix):
        """The value Show Plugin Info shows for one bridge."""
        settings = self._bridge_settings(prefix)
        if settings is None:
            return "bridge/info not received yet"
        return versions_text(settings)[len("zigbee2mqtt "):]
