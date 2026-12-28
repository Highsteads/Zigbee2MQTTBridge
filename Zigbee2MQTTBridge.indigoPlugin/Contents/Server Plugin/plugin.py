#! /usr/bin/env python
# -*- coding: utf-8 -*-
# Filename:    plugin.py
# Description: Zigbee2MQTT Bridge — general zigbee2mqtt device integration for Indigo.
#              Auto-discovers all device types (lights, relays, sensors, covers) from
#              the zigbee2mqtt bridge and creates matching Indigo devices in a
#              "Zigbee2MQTT" device folder via Plugins > Discover & Create Devices.
# Author:      CliveS & Claude Fable 5.1; Claude Opus 5.5 (2.8.3, 2.9.0, 2.10.0, 2.11.0, 2.12.0, 2.13.0, 2.14.0, 2.15.0, 2.16.0, 2.17.0, 2.17.1, 2.18.0, 2.19.0, 2.20.0, 2.20.1, 2.20.2, 2.20.7, 2.20.8, 2.20.9, 2.20.10, 2.20.11, 2.20.12, 2.20.13, 2.21.0, 2.22.0, 2.23.0, 2.24.0, 2.24.1, 2.25.0, 2.25.1, 2.25.2, 2.26.0, 2.27.0); Claude Fable 5.2 (2.20.3, 2.27.1, 2.27.2, 2.27.3); Claude Opus 5.6 (2.27.4)
# Date:        28-12-2026 23:00
# Version:     2.27.4
#
# Release history: docs/changelog.md in the repository.

import os as _os
import queue
import sys as _sys
import threading
import time
import xml.etree.ElementTree as _ET

# ── Startup banner + secrets ─────────────────────────────────────────────────
_sys.path.insert(0, _os.getcwd())
try:
    from plugin_utils import log_startup_banner
except ImportError:
    log_startup_banner = None
try:
    from plugin_utils import install_timestamp_filter
except ImportError:
    install_timestamp_filter = None
try:
    from plugin_utils import as_bool
except ImportError:
    # Per-key try/except so a plugin_utils older than v1.3 loses only this
    # helper rather than blanking the two above it. Reads "false" as False,
    # as plugin_utils' own does (finding 160).
    def as_bool(value, default=False):
        if isinstance(value, bool):
            return value
        if value is None or value == "":
            return default
        if isinstance(value, (int, float)):
            return bool(value)
        text = str(value).strip().lower()
        if text in ("true", "1", "yes", "on", "t"):
            return True
        if text in ("false", "0", "no", "off", "f"):
            return False
        return default

# Credentials live in z2m_secrets.py from v2.2.0 so the MQTT mixin can read them
# without importing this file, which would be circular. Re-exported here because
# the resolution order (IndigoSecrets first, PluginConfig as fallback) is
# unchanged and other code in this file reads them.
from z2m_secrets import (            # noqa: F401
    MQTT_BROKER, MQTT_PASSWORD, MQTT_PORT, MQTT_USERNAME,
)
import z2m_secrets                    # noqa: E402  (LOAD_PROBLEM, read at start-up)

import indigo  # noqa: E402  (Indigo injects this at runtime)

# ── paho-mqtt (installed by Indigo from requirements.txt) ────────────────────
try:
    import paho.mqtt.client as mqtt
except ImportError:
    mqtt = None

# colormath was dropped in v1.9.16 — it was unmaintained (last release 2018,
# SyntaxWarnings on Python 3.13) and pulled numpy (~40 MB) onto every install,
# all for one XY→RGB conversion that _xy_to_rgb now does in pure Python with
# the standard sRGB matrix + gamma encode.

# ── Extracted modules (v2.2.0) ────────────────────────────────────────────────
# plugin.py had reached 5,238 lines. The constants, the pure helpers and the
# exposes-driven classifier are now their own modules; the Plugin class stays
# here.
#
# THESE IMPORTS DEPEND ON THE `_sys.path.insert(0, _os.getcwd())` ABOVE, and
# nothing here will tell you if that ever moves. At runtime Indigo sets cwd to
# this "Server Plugin" directory, and that insert is what puts it on sys.path —
# `__file__` is not defined inside a plugin host, so there is no other handle on
# it. The test suite CANNOT catch a reordering, because conftest.py adds the
# same directory to sys.path itself before importing this module: the tests
# would stay green while the plugin failed to start at all. Keep these imports
# below that insert.
#
# Everything is re-exported into this module's namespace deliberately, NOT as a
# tidiness afterthought: the test suite reaches for `plugin_mod._detect_device_type`
# and friends, and other code in this file uses them unqualified. Re-exporting
# keeps the split invisible to both.
from z2m_constants import (          # noqa: F401
    PLUGIN_ID, PLUGIN_NAME,
    RECONNECT_DELAY, MQTT_SILENCE_LIMIT, MQTT_WATCHDOG_EVERY,
    STATE_REQUEST_DELAY, DEVICE_FOLDER_NAME, PREF_DEVICE_FOLDER,
    PREF_DEVICE_FOLDER_FOR,
    _BUTTON_ACTION_VALUES, _ALWAYS_CONSUMED_KEYS, _HANDLED_KEYS_BY_TYPE,
    _HANDLED_KEYS_FALLBACK, _handled_keys_for, _RESERVED_STATE_NAMES,
)
import z2m_helpers                    # noqa: F401  (late-bound log, below)
from z2m_helpers import (            # noqa: F401
    _LOG_LEVELS, _lvl,
    _xy_to_rgb, _hs_to_rgb,
    _brightness_255_to_100, _brightness_100_to_255,
    _kelvin_to_mireds, _mireds_to_kelvin,
    _format_last_seen, _payload_bool, _iter_features,
)
from z2m_detection import (          # noqa: F401
    _detect_device_type,
    _detect_light_capabilities, _detect_contact_sensor_capabilities,
    _detect_occupancy_sensor_capabilities, _detect_water_leak_sensor_capabilities,
    _detect_temperature_sensor_capabilities, _detect_sensor_capabilities,
    _detect_soil_sensor_capabilities,
    _detect_relay_capabilities, _build_capabilities_display,
)


# Late-bound so z2m_helpers.log is the ONE place logging can be patched — see
# the same note in each mixin module.
def log(*args, **kwargs):
    # Transparent pass-through: forward EXACTLY what the caller passed. Naming
    # the parameters here would turn `log(msg)` into a two-positional call,
    # which silently breaks anything that patches log with a narrower
    # signature — and a patched logger that raises TypeError is a confusing
    # way to discover a refactor changed a call shape.
    return z2m_helpers.log(*args, **kwargs)


def log_activity(*args, **kwargs):
    # Same late-binding reason as log() above: z2m_helpers stays the single
    # owner of logging and therefore the single place a test can patch.
    return z2m_helpers.log_activity(*args, **kwargs)


from z2m_actions import ActionsMixin
from z2m_availability_config import AvailabilityConfigMixin
from z2m_battery_summary import LowBatteryMixin
from z2m_bridge import BridgeMixin
from z2m_bridge_commands import BridgeCommandsMixin
from z2m_bridge_list import BRIDGE_PREFS, BridgeListMixin, check_settings, prefix_set
from z2m_bridge_settings import BridgeSettingsMixin
from z2m_bridge_tools import BridgeToolsMixin
from z2m_change_type import ChangeTypeMixin, NewestPayload
from z2m_climate import CLIMATE_STATES, ClimateMixin, detect_thermostat_extras
from z2m_command_problems import CommandProblemsMixin, PROBLEM_STATES
from z2m_creation import CreationChoicesMixin
from z2m_debug_devices import DebugDevicesMixin
from z2m_definition_watch import DefinitionWatchMixin
from z2m_device_commands import DeviceCommandsMixin
from z2m_device_options import DeviceOptionsMixin
from z2m_device_report import DeviceReportMixin
from z2m_groups import GroupsMixin, is_group
from z2m_link_health import LinkHealthMixin
from z2m_scenes import ScenesMixin
from z2m_network_map import NetworkMapMixin
from z2m_device_states import DeviceStatesMixin
from z2m_event_filters import EventFiltersMixin
from z2m_menus import MenusMixin
from z2m_mqtt import MqttMixin
from z2m_native import NativeAttributesMixin
from z2m_ota import OtaMixin
from z2m_replace import ReplaceDeviceMixin
from z2m_replace_marks import is_replaced
from z2m_reporting import ReportingMixin
from z2m_secondary import SecondaryDevicesMixin, is_secondary
from z2m_set_feature import SetFeatureMixin
from z2m_settings import SettingsMixin
from z2m_state_processing import StateProcessingMixin


# ── Plugin ────────────────────────────────────────────────────────────────────


# Configure settings that change only what is logged. A Save that changes
# these and nothing else leaves the MQTT connection alone (finding 106); any
# other change, a broker change above all, reconnects at once.
LOGGING_PREFS = frozenset({"showDebugInfo", "logActivityToEventLog",
                           "timestampEnabled"})
# Settings read afresh each time they are used, which change neither the
# connection nor what is subscribed to (v2.21.0): what is made by itself and
# where, the Never Create list and the Low Battery level. A Save that changes
# only these, or the logging ones, keeps MQTT connected too.
QUIET_SAVE_PREFS = LOGGING_PREFS | frozenset({
    "autoCreateDevices", "newDeviceFolderName", "neverCreateDevices",
    "lowBatteryPercent",
    # v2.23.0: where a command a device did not take is said, and whether
    # zigbee2mqtt's other warnings are kept. Both are read at each use.
    "showCommandProblemsInEventLog", "logZigbee2mqttProblems",
    # v2.24.0: whether held reporting is put back without being asked. Read
    # at each device list.
    "putHeldReportingBack"})


def _config_defaults(folder=None):
    """What the Configure window shows in a field the saved prefs do not
    hold yet: each field's defaultValue in PluginConfig.xml, read from the
    plugin's own folder, which Indigo makes the working folder (P6 audit N2).
    Empty when the file cannot be read, and then a Save reconnects, as it
    did before."""
    path = _os.path.join(folder or _os.getcwd(), "PluginConfig.xml")
    try:
        root = _ET.parse(path).getroot()
    except (OSError, _ET.ParseError):
        return {}
    return {field.get("id"): field.get("defaultValue")
            for field in root.iter("Field")
            if field.get("id") and field.get("defaultValue") is not None}


CONFIG_DEFAULTS = _config_defaults()


def _save_keeps_connection(before, after, defaults=None):
    """True when a Save changed at least one setting of QUIET_SAVE_PREFS
    (the logging ones and, from 2.21.0, the new-device and Low Battery ones)
    and nothing else. With no copy of the old values, or no change at all,
    False, so the Save reconnects as it always has.

    Only the keys the dialog sent back are compared. Every broker setting is
    a field of the window, so it is always among them; a pref the plugin keeps
    for itself (the new-device folder, the timestamp choice) may not be, and
    a host that leaves it out has not changed it.

    A field the saved prefs do not hold yet is compared with what the window
    showed in it, its default (`defaults`, PluginConfig.xml's own; P6 audit
    N2). Values are compared exactly as typed: z2m_mqtt uses a password
    with its spaces, so one with a space added is a different password (N1).
    A tick box is compared as true or false, whichever way it was stored."""
    if before is None:
        return False
    if defaults is None:
        defaults = CONFIG_DEFAULTS

    def text(value):
        if value is None:
            return ""
        if isinstance(value, bool):
            return "true" if value else "false"
        return str(value)

    def old(key):
        return before.get(key) if key in before else defaults.get(key)

    changed = {k for k in after.keys() if text(old(k)) != text(after.get(k))}
    quiet = QUIET_SAVE_PREFS
    if changed & BRIDGE_PREFS:
        # v2.25.0: the networks' settings changed. If the SET of topic
        # prefixes is what it was (a network was named or renamed, or the
        # same prefixes were typed in another order), nothing is subscribed
        # to or dropped, so the connection stays. A prefix added or taken
        # away reconnects, which is what subscribes to the new set.
        was = {key: old(key) for key in BRIDGE_PREFS
               if key in before or key in defaults}
        now = dict(was)
        now.update({key: after.get(key) for key in BRIDGE_PREFS if key in after.keys()})
        if prefix_set(was) == prefix_set(now):
            quiet = quiet | BRIDGE_PREFS
    return bool(changed) and changed <= quiet


# v2.8.3: per-message housekeeping states with no history worth keeping. SQL
# Logger reads the comma-separated `sqlLoggerIgnoreStates` shared prop,
# case-insensitively.
SQL_LOGGER_CHURN_STATES = ("lastSeen", "linkQuality", "messagesPerSec")


def merge_sql_logger_ignore(existing, extra=SQL_LOGGER_CHURN_STATES):
    """Return the new sqlLoggerIgnoreStates value, or None when nothing changes.

    Keeps every entry the user already listed, in their order, and appends the
    missing churn states. "*" (ignore the whole device) is left as it is.
    """
    current = [t.strip() for t in str(existing or "").split(",") if t.strip()]
    if len(current) == 1 and current[0] == "*":
        return None
    have = {t.lower() for t in current}
    missing = [t for t in extra if t.lower() not in have]
    if not missing:
        return None
    return ", ".join(current + missing)


class Plugin(
    ActionsMixin,
    AvailabilityConfigMixin,
    BridgeMixin,
    BridgeCommandsMixin,
    BridgeListMixin,
    BridgeSettingsMixin,
    BridgeToolsMixin,
    ChangeTypeMixin,
    ClimateMixin,
    CommandProblemsMixin,
    CreationChoicesMixin,
    DebugDevicesMixin,
    DefinitionWatchMixin,
    DeviceCommandsMixin,
    DeviceOptionsMixin,
    DeviceReportMixin,
    DeviceStatesMixin,
    EventFiltersMixin,
    GroupsMixin,
    LinkHealthMixin,
    LowBatteryMixin,
    MenusMixin,
    MqttMixin,
    NativeAttributesMixin,
    NetworkMapMixin,
    OtaMixin,
    ReplaceDeviceMixin,
    ReportingMixin,
    ScenesMixin,
    SecondaryDevicesMixin,
    SetFeatureMixin,
    SettingsMixin,
    StateProcessingMixin,
    indigo.PluginBase,
):
    # indigo.PluginBase is LAST on purpose. Python resolves left to right, so a
    # method defined in a mixin must win over PluginBase's default — putting
    # PluginBase first would silently restore every default this plugin
    # overrides, and nothing would raise.

    def __init__(self, pluginId, pluginDisplayName, pluginVersion, pluginPrefs):
        super().__init__(pluginId, pluginDisplayName, pluginVersion, pluginPrefs)

        self.pluginId          = pluginId
        self.pluginDisplayName = pluginDisplayName
        self.pluginVersion     = pluginVersion

        self.timestamp_enabled = as_bool(pluginPrefs.get("timestampEnabled", True), True)
        # log() reads this plugin's timestamp choice and copies warnings and
        # errors to its own log file (findings 108 and 109).
        z2m_helpers.bind_plugin(self)
        if install_timestamp_filter:
            self._ts_filter = install_timestamp_filter(self, enabled=self.timestamp_enabled)
        else:
            self._ts_filter = None

        self.debug = pluginPrefs.get("showDebugInfo", False)

        # Routine narration -- command echoes, status requests, the MQTT
        # connect steps -- goes to this plugin's own log file only, unless the
        # user asks for it back on the shared Event Log. Default OFF: those
        # lines were 82 of the plugin's ~100 Event Log lines a day (measured
        # 01-05 Sep 2026) and they grow with the network. See
        # z2m_helpers.log_activity for the mechanism.
        self.log_activity_to_event_log = as_bool(
            pluginPrefs.get("logActivityToEventLog", False), False)

        # MQTT state
        self.mqtt_client    = None
        self.mqtt_connected = False
        self.mqtt_lock      = threading.Lock()
        # The rc of the latest _publish on this thread, so _publish_cmd can word
        # a refusal truthfully (deep review 07-12-2026, finding 50). Per thread:
        # two commands can be published at once from different threads.
        self._publish_result = threading.local()
        # Outages a "may not arrive" warning has been given for (findings 54
        # and 135): ("device", radio id) until zigbee2mqtt reports it online,
        # ("bridge", prefix, dev id) until that bridge is online again.
        self._offline_cmd_warned = set()  # type: set[tuple]

        # The coordinator's recentAnnounces, per prefix, newest first (deep
        # review 07-12-2026, findings 9, 42 and 97). Seeded from the stored
        # state at the first announce, so a restart keeps the list. Only the
        # message thread touches it.
        self._recent_announces = {}  # type: dict[str, list]
        # (prefix, device name) -> (epoch, onBefore) of the first announce of
        # that device's latest burst, kept apart from the ten-entry list,
        # which a busy minute can push it out of (P4 audit, N4). Only the
        # message thread touches it.
        self._announce_bursts = {}  # type: dict[tuple, tuple]
        # dev id -> when an offline or bridge-down error was last lifted. An
        # announce just after it finds an on/off from before the outage.
        self._error_lifted_at = {}  # type: dict[int, float]

        # Guards the device-lookup maps below (friendly_name_map / ieee_map /
        # coordinator_map). They are mutated by BOTH the Indigo lifecycle thread
        # (deviceStartComm / deviceStopComm) and the MQTT consumer thread
        # (reclassify rebuild + bridge/devices rename), so a comprehension rebuild
        # can otherwise race a concurrent pop into a RuntimeError. RLock so a guarded
        # method may nest. Held ONLY for pure dict ops — never across an indigo.* call.
        self.maps_lock      = threading.RLock()

        # Message queue (paho callback -> main thread via runConcurrentThread)
        self.msg_queue = queue.Queue()

        # MQTT liveness backstop — stamp of last inbound message + last watchdog check.
        self.last_rx_ts       = time.time()
        self._last_mqtt_check = 0.0
        # Messages received, and when the latest came (paho thread). Unlike
        # last_rx_ts, which a connect or a rebuild also resets to give the
        # watchdog a fresh window, these move only when a message arrives:
        # the banner and the connection test read them (finding 110).
        self._msg_count            = 0
        self._msg_count_at_connect = 0
        self.last_msg_ts           = None   # type: float | None
        # An outage of the broker connection, said once when it starts and
        # once when a message arrives again (findings 8, 49 and 142). None
        # while the connection works; the mark is _msg_count when it began.
        # Only the message thread touches these.
        self._mqtt_outage_since = None   # type: float | None
        self._mqtt_outage_mark  = 0
        # Subscriptions sent at connect, by paho message id, until the broker
        # answers; and the prefixes it refused, said once each (finding 52).
        # Only paho's thread changes them.
        self._sub_mids    = {}       # type: dict[int, str]
        self._sub_refused = set()    # type: set[str]
        # Outstanding liveness probe: ts of the bridge/request/health_check
        # probe the watchdog sent to distinguish a wedged socket from a QUIET
        # network. 0.0 = no probe outstanding.
        self._probe_sent_ts   = 0.0

        # prefix -> when we last asked the broker to resend the device list
        # and are still waiting for it (2.11.0). Cleared when bridge/devices
        # arrives; reported once if it never does.
        self._device_list_wait = {}
        # Prefixes whose first device list has been seen. Auto-create compares
        # each later list against it; an EMPTY first list is still a baseline
        # (2.11.0).
        self._device_baseline = set()
        # dev id (or name) -> when otaUpdateFailed last fired for it (2.11.0).
        self._ota_failed_at = {}
        # v2.16.0: release notes zigbee2mqtt sent for a device's waiting
        # update, and the devices whose running update we asked to stop.
        self._release_notes = {}
        # dev id -> monotonic time a stop was asked for (findings 92), and a
        # request zigbee2mqtt has not yet acted on (91).
        self._ota_aborting  = {}  # type: dict[int, float]
        self._ota_requested = {}  # type: dict[int, float]
        # Managed settings (deep review 07-12-2026): (dev id, setting) -> the
        # record of a drifted setting's sends (findings 28 and 44), the
        # (dev id, setting) pins already named as never acted on (29, 154),
        # and dev id -> monotonic time of the device's last daily try (P6
        # audit N3). Guarded by maps_lock.
        self._drift_tries    = {}  # type: dict[tuple, dict]
        self._setting_notes  = set()  # type: set[tuple]
        self._drift_daily_at = {}  # type: dict[int, float]
        # When the broker last refused a device's daily try (P7 audit N1).
        self._drift_daily_refused_at = {}  # type: dict[int, float]
        # Groups and scenes (deep review 07-12-2026), all guarded by
        # maps_lock: group dev id -> the connection on which zigbee2mqtt last
        # published its state live (finding 26); group dev id -> prefix, for
        # a group zigbee2mqtt no longer lists (27); dev id -> {scene id:
        # (monotonic time, name)} for scenes just stored (89).
        self._group_live_conn = {}  # type: dict[int, int]
        self._groups_gone     = {}  # type: dict[int, str]
        self._scenes_pending  = {}  # type: dict[int, dict]
        # Per instance, not the class-level dict OtaMixin declares: a class
        # dict is shared by every Plugin made in one process, so in the tests
        # one test's "finished" silenced the next for five minutes (v2.16.0).
        self._update_announced = {}
        # v2.13.0 bridge tools: our outstanding bridge/request transactions,
        # each bridge's offline devices, and whether the message being handled
        # is a retained replay (which is never a button press or a change).
        self._request_seq        = 0
        self._bridge_requests    = {}
        self._offline_by_prefix  = {}
        self._current_retained   = False
        # prefix -> {group id: bridge/groups entry} (v2.14.0).
        self.bridge_groups       = {}

        # Per-device state-request timers (deviceStartComm's settle delay),
        # tracked so stop/shutdown can cancel them (v1.9.22 — an untracked
        # Timer could fire after its device was deleted or the plugin stopped).
        self._state_request_timers = {}  # type: dict[int, threading.Timer]

        # Plain-string prefix snapshot for the paho-thread on_connect callback
        # (set in _start_mqtt_locked — no indigo.Dict reads off-main-thread).
        self._subscribed_prefixes = ()

        # (dev.id, state_key) pairs whose write already failed once — the first
        # failure logs a WARNING, repeats stay at debug (see _apply_updates).
        self._state_write_warned = set()

        # Valves already warned that + or - has no reported setpoint to step
        # from (deep review 07-12-2026, 75); cleared by the next step that has one.
        self._setpoint_step_warned = set()  # type: set[int]

        # Once-per-outage connect-failure reporting (v1.10.0): paho retries
        # forever, so unreachable-broker / bad-credential errors are reported
        # once per distinct condition and re-armed by a successful connect.
        self._connect_fail_reported = False
        self._last_connect_fail_msg = None

        # IEEE addresses of the bridges' own coordinator radios (v1.10.0).
        # bridge/devices entries of type Coordinator are deliberately excluded
        # from the device cache, so without this the orphan report flags the
        # coordinator radio's repeater tile as orphaned (live false positive:
        # the SLZB-06P7 house radio).
        self._coordinator_ieees = set()
        # prefix -> {IEEE: friendly_name} of the devices that bridge's latest
        # list marks disabled. Left out of the cache, but not "removed"
        # (deep review 07-12-2026, finding 146).
        self._disabled_devices = {}
        # (prefix, friendly_name) -> when this plugin asked Indigo to create
        # the device, so its first start can label its readings (79, 123).
        self._new_devices = {}
        # (dev id, state key) of the readings a report has written since the
        # plugin started: never labelled 'Not reported yet' at a comm restart
        # (P4 audit, N5). Guarded by maps_lock.
        self._readings_heard = set()  # type: set[tuple]

        # Serialises pluginProps read-modify-write cycles (dict(dev.pluginProps)
        # -> mutate -> replacePluginPropsOnServer) between the MQTT consumer
        # thread (_capture_raw_fields, capability self-heal) and Indigo's
        # menu/UI threads (refresh_device_capabilities). Unlike maps_lock this
        # IS deliberately held across the replace call — that's the whole
        # point: two interleaved RMWs silently drop one side's changes
        # (v1.9.23). Menu ops are rare, so contention is negligible.
        self.props_lock = threading.RLock()

        # bridge/devices cache: ieee_address -> full device dict
        self.bridge_devices = {}     # type: dict[str, dict]

        # Active Indigo devices: (mqtt_prefix, friendly_name) -> indigo device id.
        # Prefix-qualified since v1.9.22: with two bridges (house + garage) a
        # friendly name shared across them used to collide into ONE entry —
        # both physical devices' payloads routed to a single Indigo device and
        # the second could never be auto-created.
        self.friendly_name_map = {}  # type: dict[tuple[str, str], int]

        # Active Indigo devices: ieee_address -> indigo device id
        # Used for O(1) rename detection when Z2M changes a friendly_name
        self.ieee_map = {}  # type: dict[str, int]
        # Devices already warned about as a duplicate IEEE binding (v2.7.2).
        self._dup_binding_warned = set()  # type: set[int]
        # Pairs of devices bound to one name or prefix, warned about once
        # (deep review 07-12-2026, finding 25).
        self._shared_route_warned = set()  # type: set[frozenset[int]]
        # IEEE addresses both bridges list, warned about once (finding 10).
        self._both_bridges_warned = set()  # type: set[str]

        # Tracks which non-primary prefixes have produced at least one MQTT message.
        # Used for diagnostic logging — fires once per prefix per session.
        self._seen_prefixes = set()  # type: set[str]

        # Coordinator devices: mqtt_prefix -> indigo device id (one per Z2M bridge)
        self.coordinator_map = {}  # type: dict[str, int]

        # Latest bridge/info payload per prefix (cached so menu items / refresh can
        # re-populate states without round-tripping MQTT).
        self._bridge_info_cache = {}  # type: dict[str, dict]

        # Latest bridge/state per prefix — cached because the retained MQTT message
        # may arrive before any coordinator device exists.  Replayed on
        # deviceStartComm so the freshly created device picks up online/offline.
        self._bridge_state_cache = {}  # type: dict[str, str]

        # Last availability verdict per (prefix, friendly_name), for devices
        # known OR NOT YET started — replayed at deviceStartComm (v2.20.1).
        self._availability_cache = {}  # type: dict[tuple[str, str], str]

        # Per-device motion component states for occupancy sensors.
        # Stores last known bool for each motion-related key the device has ever sent
        # (motion, occupancy, presence, pir, ...).  Partial payloads only update the
        # keys they contain, so the OR across all stored values is always correct.
        self._motion_states = {}  # type: dict[int, dict[str, bool]]

        # dev id -> (mireds, Kelvin) of the last white temperature the plugin
        # sent the light (2.27.0). A report of those same mireds shows the
        # Kelvin that was asked for, not 1-3 K off it from the round trip.
        self._kelvin_sent = {}  # type: dict[int, tuple[int, int]]

        # Devices whose cached displayStateId disagrees with the XML, noted
        # once per session rather than at every deviceStartComm.
        self._display_state_noted = set()  # type: set[int]

        # Last bridge/health per prefix: ieee -> {leave_count, network_address_changes}.
        # Held only to spot a RISE between reports; the counters themselves are
        # cumulative since zigbee2mqtt started, so their absolute value says
        # nothing about the last ten minutes.
        self._health_cache = {}  # type: dict[str, dict[str, dict]]

        # Enabled triggers of ours: trigger id -> trigger object.  Populated by
        # triggerStartProcessing; the only route to raising a plugin event.
        self.event_triggers = {}  # type: dict[int, object]

        # Bridge status last announced per prefix, so bridgeOnline / bridgeOffline
        # fire on a CHANGE rather than on every retained republish.
        self._bridge_status_announced = {}  # type: dict[str, str]

        # Last seen restart_required per prefix — same rising-edge reasoning.
        self._bridge_info_previous = {}  # type: dict[str, bool]

        # Broker / bridge outage tracking and the "bridge down" marks (v2.18.0).
        self._init_link_health()
        # Is zigbee2mqtt's availability tracking on? (v2.19.0)
        self._init_availability_config()
        # v2.21.0: the low battery summary, the note when zigbee2mqtt
        # describes a device differently, Debug Devices, and the Never Create
        # notes.
        self._init_low_battery()
        self._init_definition_watch()
        self._init_debug_devices()
        self._init_creation_choices()
        # v2.22.0: the safety stops of moves a user started (hold to dim).
        self._init_device_commands()
        self._init_climate()
        # v2.23.0: commands sent, and the ones zigbee2mqtt says were not taken.
        self._init_command_problems()
        # v2.24.0: held reporting settings, and Change Device Type.
        self._init_reporting()
        self._init_change_type()
        # v2.25.0: the list of zigbee2mqtt networks and their names.
        self._init_bridge_list()

        # Startup banner moved to showPluginInfo on demand (revised 25-May-2026 per Jay).

    # ── Lifecycle ─────────────────────────────────────────────────────────────

    def startup(self):
        # Indigo already logs 'Starting plugin <Name> <version> (pid N)' to the
        # Event Log, so this line only ever doubled it -- two Event Log lines
        # per restart for no new fact.
        log_activity(self, f"{PLUGIN_NAME} starting up")
        # A secrets file that would not load no longer stops the plugin
        # loading (finding 53). Say so once, naming the file and the kind of
        # fault, never what the file holds.
        if z2m_secrets.LOAD_PROBLEM:
            log(f"Could not read {z2m_secrets.SECRETS_FILE} "
                f"({z2m_secrets.LOAD_PROBLEM}), so the plugin is using the broker "
                f"settings in its Configure window instead. Correct the file, "
                f"then restart the plugin.", level="WARNING")
        self._start_mqtt()

    def shutdown(self):
        # Doubles Indigo's own 'Stopping plugin' / 'Stopped plugin' pair.
        log_activity(self, f"{PLUGIN_NAME} shutting down")
        for dev_id in list(self._state_request_timers):
            self._cancel_state_request(dev_id)
        self._stop_mqtt()

    # ── Mac sleep / wake — disconnect MQTT cleanly on sleep so Mosquitto
    # ── doesn't hold the previous session as a stale ghost client. On wake
    # ── reconnect; retained messages will reseed device state.
    def prepare_to_sleep(self):
        log("Mac going to sleep — disconnecting from Mosquitto cleanly")
        # The link check stands down until wake_up has restarted its clocks:
        # on waking, the thread can run a check before wake_up does, and the
        # hours asleep then read as an outage (deep review 07-12-2026,
        # finding 55).
        self._asleep = True
        self._stop_mqtt()
        super().prepare_to_sleep()
    prepareToSleep = prepare_to_sleep

    def wake_up(self):
        log("Mac woke — reconnecting to Mosquitto")
        # Give the fresh connection a full silence window, otherwise the liveness
        # watchdog sees the pre-sleep last_rx_ts (potentially hours old) and tears
        # the just-rebuilt client straight back down on the next check.
        self.last_rx_ts = time.time()
        # Likewise the outage clocks: time asleep is not an outage (v2.18.0).
        self._restart_link_clocks()
        if self._mqtt_outage_since is not None:
            self._mqtt_outage_since = self.last_rx_ts
        self._asleep = False
        # MQTT FIRST, then super() (which restarts device comm): the settle-delay
        # /get requests deviceStartComm schedules used to race the reconnect and
        # die on a not-yet-connected client (v1.9.23).
        self._start_mqtt()
        super().wake_up()
    wakeUp = wake_up

    def runConcurrentThread(self):
        """Drain the MQTT message queue on the Indigo main thread."""
        while True:
            self._drain_queue()
            self.sleep(0.2)

    def _drain_queue(self):
        """One consumer pass: process every queued MQTT message, then run the
        liveness check. Each message AND the liveness check are isolated so one
        bad item logs-and-continues instead of killing the only consumer thread
        (which would silently stop all device updates — the failure the watchdog
        exists to prevent). Extracted from runConcurrentThread as a test seam."""
        while not self.msg_queue.empty():
            try:
                item = self.msg_queue.get_nowait()
            except queue.Empty:
                break
            topic, payload = item[0], item[1]
            if isinstance(payload, NewestPayload):
                # v2.24.1: a type change's replay is what the device last
                # reported when it is handled, so a report heard since the
                # change is never put back by an older one (audit F4, N1).
                payload = self._last_payload(payload.dev_id)
                if not payload:
                    continue
            # A retained message is the broker replaying the last one it kept,
            # not something that just happened (v2.13.0).
            self._current_retained = bool(item[2]) if len(item) > 2 else False
            if self._debug_devices:
                # Debug Devices (v2.21.0): before handling, so a message that
                # then fails is still in the plugin's own log.
                try:
                    self._debug_note_received(topic, payload, self._current_retained)
                except Exception as e:
                    log(f"Debug Devices could not note {topic!r}: {e}", level="ERROR")
            try:
                self._process_message(topic, payload)
            except Exception as e:
                log(f"error processing message {topic!r}: {e}", level="ERROR")
            finally:
                self._current_retained = False
        try:
            self._check_mqtt_outage_over()
        except Exception as e:
            log(f"MQTT outage check error: {e}", level="ERROR")
        try:
            self._mqtt_liveness_check()
        except Exception as e:
            log(f"liveness check error: {e}", level="ERROR")
        try:
            self._check_device_list_wait()
        except Exception as e:
            log(f"device-list check error: {e}", level="ERROR")
        try:
            self._check_bridge_requests()
        except Exception as e:
            log(f"bridge request check error: {e}", level="ERROR")
        # v2.24.1: held reporting put back once a device's list stands still.
        try:
            self._check_reporting_steady()
        except Exception as e:
            log(f"held reporting check error: {e}", level="ERROR")
        try:
            self._check_link_health()
        except Exception as e:
            log(f"link health check error: {e}", level="ERROR")
        try:
            self._check_availability_reports()
        except Exception as e:
            log(f"availability check error: {e}", level="ERROR")
        try:
            self._check_low_batteries()
        except Exception as e:
            log(f"low battery check error: {e}", level="ERROR")
        try:
            self._check_debug_expiry()
        except Exception as e:
            log(f"Debug Devices time limit check error: {e}", level="ERROR")
        # v2.22.0: a move a user started and never stopped, and a log level
        # the user set for a while.
        try:
            self._check_move_safety()
        except Exception as e:
            log(f"safety stop check error: {e}", level="ERROR")
        try:
            self._check_log_level_put_back()
        except Exception as e:
            log(f"log level put back check error: {e}", level="ERROR")
        # v2.23.0: say the commands devices did not take, a burst as one line.
        try:
            self._check_command_problems()
        except Exception as e:
            log(f"command problem check error: {e}", level="ERROR")

    # NB: no stopConcurrentThread override — the base implementation sets
    # stopThread AND writes the wake pipe so self.sleep() returns instantly.
    # The old `self.stopThread = True` override discarded that pipe-wake and
    # made shutdown wait out the sleep interval (removed v1.9.23).

    # ── Plugin preferences ────────────────────────────────────────────────────

    def validatePrefsConfigUi(self, valuesDict):
        # self.pluginPrefs holds the old values here and the new ones by
        # closedPrefsConfigUi, so keep a copy to see what a Save changed
        # (finding 106).
        self._prefs_before_save = dict(self.pluginPrefs)
        errors = indigo.Dict()
        # The zigbee2mqtt networks and their names (z2m_bridge_list). A
        # prefix is a literal topic, so no wildcards and no empty levels.
        # Several levels are fine (2.11.0). One prefix inside another would
        # subscribe the broker to the same messages twice, so that is
        # refused, as is a prefix given twice (v2.25.0: for the list of
        # further prefixes as well as the two fields).
        for field, message in check_settings(valuesDict).items():
            errors[field] = message
        # Numeric fields: catch bad values AT THE DIALOG instead of silently
        # falling back at runtime (v1.9.23).
        port_raw = str(valuesDict.get("mqtt_port", "")).strip()
        if port_raw:
            try:
                port = int(port_raw)
                if not (1 <= port <= 65535):
                    raise ValueError
            except (TypeError, ValueError):
                errors["mqtt_port"] = "Port must be a number between 1 and 65535."
        # Backups (v2.13.0). The file holds the Zigbee network key, so it must
        # never land where the web server hands files to anyone.
        folder = str(valuesDict.get("backupFolder", "") or "").strip()
        if folder and not _os.path.isabs(_os.path.expanduser(folder)):
            errors["backupFolder"] = "Give the full path of a folder, starting with /."
        elif "web assets" in folder.lower():
            errors["backupFolder"] = ("Not under Web Assets — anything there can be "
                                      "downloaded by anyone who can reach Indigo.")
        keep_raw = str(valuesDict.get("backupKeep", "")).strip()
        if keep_raw:
            try:
                if not 1 <= int(keep_raw) <= 100:
                    raise ValueError
            except (TypeError, ValueError):
                errors["backupKeep"] = "Keep a number of backups from 1 to 100."
        limit_raw = str(valuesDict.get("mqtt_silence_limit", "")).strip()
        if limit_raw:
            try:
                if int(limit_raw) < 60:
                    raise ValueError
            except (TypeError, ValueError):
                errors["mqtt_silence_limit"] = ("Silence limit must be a number "
                                                "of seconds, 60 or more.")
        # v2.21.0. Blank means the usual 20.
        low_raw = str(valuesDict.get("lowBatteryPercent", "") or "").strip()
        if low_raw:
            try:
                if not 0 <= int(low_raw) <= 100:
                    raise ValueError
            except (TypeError, ValueError):
                errors["lowBatteryPercent"] = ("Give a whole number from 0 to 100, "
                                               "or leave it blank for 20.")
        return (len(errors) == 0), valuesDict, errors

    def closedPrefsConfigUi(self, valuesDict, userCancelled):
        before = getattr(self, "_prefs_before_save", None)
        self._prefs_before_save = None
        if not userCancelled:
            self.debug = valuesDict.get("showDebugInfo", False)
            self.log_activity_to_event_log = as_bool(
                valuesDict.get("logActivityToEventLog", False), False)
            # A new Low Battery level counts at the next pass, not a minute
            # later (v2.21.0).
            self._low_battery_next = 0
            if _save_keeps_connection(before, valuesDict):
                # Reconnecting would drop any command sent meanwhile and ask
                # every mains device for its state again, for nothing
                # (finding 106).
                log_activity(self, "Preferences saved: nothing the MQTT "
                                   "connection uses changed, so it stays connected")
                return
            log("Preferences saved: reconnecting MQTT")
            # Atomic rebuild under one lock — a config save must not race the
            # liveness watchdog into leaking a second paho client.
            self._rebuild_mqtt()

    # ── Device lifecycle ──────────────────────────────────────────────────────

    def _keep_churn_out_of_sql_logger(self, dev):
        """v2.8.3: see SQL_LOGGER_CHURN_STATES. Writes only when something is
        missing, so a restart re-checks every device without rewriting it."""
        try:
            shared = dev.sharedProps
            merged = merge_sql_logger_ignore(shared.get("sqlLoggerIgnoreStates", ""))
            if merged is None:
                return
            shared["sqlLoggerIgnoreStates"] = merged
            dev.replaceSharedPropsOnServer(shared)
            if self.debug:
                log(f"{dev.name}: SQL Logger now skips {merged}")
        except Exception as exc:
            log(f"{dev.name}: could not set the SQL Logger ignore list ({exc}); "
                f"history keeps a row per message", level="WARNING")

    def deviceStartComm(self, dev):
        # Debug Devices works out a debugged device's topics again when it
        # restarts: its zigbee2mqtt name or bridge may be what changed.
        self._debug_device_restarted(dev)
        # Coordinator devices have no friendly_name — they're indexed by mqtt_prefix
        if dev.deviceTypeId == "z2mCoordinator":
            prefix = dev.pluginProps.get("mqtt_prefix", "").strip()
            if not prefix:
                log(f"Coordinator '{dev.name}' has no mqtt_prefix — skipping",
                    level="WARNING")
                return
            with self.maps_lock:
                holder = self.coordinator_map.get(prefix)
                self.coordinator_map[prefix] = dev.id
            self._warn_shared_route(dev, holder, f"the bridge '{self._bridge_label(prefix)}'")
            # v2.1.0 added the health and lastEvent states — register them
            # before anything tries to write one.
            dev = self._refresh_state_list_if_missing(
                dev, self._V210_COORDINATOR_STATES + self._V213_COORDINATOR_STATES
                + self._V218_COORDINATOR_STATES + self._V219_COORDINATOR_STATES
                + self._ANNOUNCE_COORDINATOR_STATES + self._F1_COORDINATOR_STATES)
            # Write mqttConnected afresh on the next link check (v2.18.0).
            self._coord_mqtt_shown.pop(prefix, None)
            # And the low battery summary at the next pass (v2.21.0).
            self._low_battery_shown.pop(prefix, None)
            # And the availability verdict, now (v2.19.0).
            self._avail_shown.pop(prefix, None)
            self._show_availability_on_coordinator(prefix)
            self._ensure_device_states(dev)
            self._publish_offline_count(prefix)
            # If we already have a cached bridge/info or bridge/state for this
            # prefix (retained MQTT may have arrived before this device existed),
            # push them now so the device populates immediately.
            cached_info = self._bridge_info_cache.get(prefix)
            if cached_info:
                self._process_bridge_info(cached_info, prefix)
            cached_state = self._bridge_state_cache.get(prefix)
            if cached_state:
                self._update_coordinator(prefix, status=cached_state)
            # Backfill deviceCount from current cache
            count = sum(1 for d in self.bridge_devices.values()
                        if d.get("_mqtt_prefix") == prefix)
            if count:
                dev.updateStateOnServer("deviceCount", value=count,
                                        clearErrorState=False)
            if self.debug:
                log(f"Started coordinator: {dev.name} (prefix={prefix})")
            return

        # A secondary carries its parent's friendly_name and ieee_address but
        # is not a radio. Registering it under them took the parent's routing
        # over: the parent froze and the secondary got reports it had no
        # handler for. Its readings arrive through _route_to_secondaries
        # (2.11.0).
        if is_secondary(dev):
            if self.debug:
                log(f"Started secondary device: {dev.name}")
            return

        # A zigbee2mqtt group (v2.14.0): routed by its name like a device, but
        # no radio of its own — no IEEE, no /get, no health counters.
        if is_group(dev):
            self._start_group(dev)
            return

        # Replace a Device (v2.25.0) gave this device's radio to another
        # Indigo device and switched this one off. Enabled again, it must
        # not take the route back: only one device can receive a radio's
        # messages, and the kept one is the one everything points at.
        if is_replaced(dev):
            log_activity(self, f"{dev.name}: Replace a Device gave its Zigbee "
                               f"device to another Indigo device, so it receives "
                               f"nothing. It is safe to delete.")
            return

        props = dev.pluginProps
        fname = props.get("friendly_name", "").strip()
        if not fname:
            log(f"Device '{dev.name}' has no friendly_name — skipping", level="WARNING")
            return

        # Readings the device has not sent say so, and are not shown as a
        # zero. Done BEFORE the device is routed: no report can reach it yet,
        # so a real reading can never be written over (findings 79, 86, 87).
        self._label_unreported_readings(
            dev, new=self._take_new_device(self._device_prefix(dev), fname))

        ieee = props.get("ieee_address", "")
        with self.maps_lock:
            holder = self.friendly_name_map.get((self._device_prefix(dev), fname))
            self.friendly_name_map[(self._device_prefix(dev), fname)] = dev.id
            if ieee:
                self.ieee_map[ieee] = dev.id
        self._warn_shared_route(
            dev, holder, f"'{fname}' on '{self._device_prefix(dev)}'")

        # Apply Indigo subType — dynamic for lights (Dimmer vs ColorDimmer);
        # static for everything else.  Also backfills devices created before
        # subType was declared in Devices.xml.
        self._apply_indigo_subtype(dev)

        # Apply stored color/capability flags to Indigo device
        if dev.deviceTypeId == "z2mLight":
            self._apply_light_capabilities(dev)

        # A lock made before the prop was set at creation gets it once here,
        # so Indigo offers Lock and Unlock. Written only while it is missing,
        # and not a change that restarts the device (design point 27).
        if dev.deviceTypeId == "z2mLock":
            self._enable_native_prop(dev, "IsLockSubType")
        elif dev.deviceTypeId == "z2mThermostat":
            # A valve made before the deep review of 07-12-2026 was given
            # ShowCoolHeatEquipmentStateUI False, so it has no hvacHeaterIsOn
            # to write to (69).
            self._enable_native_prop(dev, "ShowCoolHeatEquipmentStateUI")
            # v2.25.0: the device's own preset and fan mode words. Said in
            # the plugin's own log, as every thermostat gets them at once.
            dev = self._refresh_state_list_if_missing(dev, CLIMATE_STATES,
                                                      quiet=True)
            # Cooling, presets and fan modes are built from zigbee2mqtt's
            # documents and not yet proven: said once per thermostat.
            self._note_unproven_thermostat(dev)
        elif dev.deviceTypeId == "z2mSoilSensor":
            # Built from zigbee2mqtt's documents and not yet proven (2.27.0):
            # said once per soil sensor, at its first start.
            self._note_unproven_soil_sensor(dev)

        # Backfill the native attributes from what the device already holds, so
        # an existing install populates at restart rather than waiting hours for
        # each battery device's next report (v2.1.0).
        self._backfill_native_attributes(dev)

        # v2.1.0 added the per-device network-health counters — register them
        # before bridge/health arrives, or every write is refused server-side.
        dev = self._refresh_state_list_if_missing(dev, self._V210_HEALTH_STATES)
        # v2.23.0 added the two command problem states to every device. Said
        # in the plugin's own log: it is every device at once, and routine.
        dev = self._refresh_state_list_if_missing(dev, PROBLEM_STATES, quiet=True)

        # Ensure all custom states exist — guards against states added to Devices.xml
        # after a device was originally created (avoids "state key not defined" errors)
        self._ensure_device_states(dev)

        self._keep_churn_out_of_sql_logger(dev)

        # An availability report that arrived before this device was routed
        # was dropped until v2.20.1 — a sensor already dead at restart stayed
        # green. Apply it now that the device exists and is routed.
        # First lift a "bridge down" left by a previous run (v2.20.2), so the
        # replay can put "offline" back where zigbee2mqtt says so.
        self._clear_leftover_link_mark(dev)
        self._replay_cached_availability(dev, self._device_prefix(dev), fname)

        # displayStateId is cached on the device record at create time and is
        # read-only on existing instances — only fix for a stale value after a
        # <UiDisplayStateId> change in Devices.xml is delete + recreate.
        expected_display = self._EXPECTED_DISPLAY_STATE.get(dev.deviceTypeId)
        if expected_display and dev.displayStateId != expected_display:
            # INFO, not WARNING, and deliberately so. Indigo caches
            # displayStateId on the device record at creation and it is
            # read-only afterwards, so the ONLY cure is delete-and-recreate —
            # which changes the device id and breaks every trigger, script and
            # control page pointing at it. On this estate those references are
            # real, so the cure costs more than the symptom and the answer is
            # to leave it alone.
            #
            # An amber warning that recurs at every restart and can never be
            # acted on does active harm: it teaches you to skim startup
            # warnings, which is exactly when a real one appears. The fact is
            # still recorded, just not dressed as a problem.
            if self.debug or dev.id not in self._display_state_noted:
                self._display_state_noted.add(dev.id)
                # Two of these per restart on this estate, and the reasoning
                # above says in its own words that nothing should be done about
                # it. A fact worth recording, but not on a shared dashboard.
                log_activity(self,
                             f"{dev.name}: shows {dev.displayStateId!r} in the device "
                             f"list where the current XML would use {expected_display!r}. "
                             f"Cosmetic only — Indigo fixes this at creation time, so it "
                             f"would take a delete and recreate, which is rarely worth "
                             f"breaking the device's id for.")

        # v1.9.12 one-time migration: lastAction became a List enumeration, so
        # Indigo now auto-generates lastAction.<value> boolean sub-states. A
        # device created before the change keeps its old (String) cached state
        # list until we refresh it. Detect by the absence of a sub-state:
        # stateListOrDisplayStateIdChanged() surfaces the sub-states and they
        # persist on the device record, so this skips on subsequent starts.
        # (A guard pluginProp is NOT used — replacePluginPropsOnServer during
        # deviceStartComm doesn't reliably persist.)
        # EVERY declared option is checked, not only "single" (deep review
        # 07-12-2026, finding 88): Indigo keeps each device's own list and
        # refuses a value that list does not hold, so a button made after
        # 1.9.12 but before a later option was added would have had that
        # option's presses refused.
        if dev.deviceTypeId == "z2mButton":
            missing = sorted(v for v in _BUTTON_ACTION_VALUES
                             if f"lastAction.{v}" not in dev.states)
            if missing:
                try:
                    dev.stateListOrDisplayStateIdChanged()
                    dev.refreshFromServer()
                    log(f"{dev.name}: refreshed its list of button actions: "
                        f"{len(missing)} per-action sub-state(s) (lastAction."
                        f"{missing[0]} and the like) are now available; the "
                        f"matching one goes true on the next press")
                except Exception as e:
                    log(f"{dev.name}: lastAction enum state-list refresh failed: {e}",
                        level="WARNING")

        if self.debug:
            log(f"Started device: {dev.name} (type={dev.deviceTypeId}, name={fname})")

        # v2.24.0: if Indigo restarted the device because Change Device Type
        # changed it, what it last reported is handled once more. Nothing is
        # sent, and at any other start this does nothing.
        self._replay_after_type_change(dev)

        # Request current state after brief delay (MQTT needs time to settle).
        # Only from a device that can answer and has something zigbee2mqtt
        # can read (finding 80): a sleeping battery sensor or button was
        # asked for a "state" it does not have at every plugin start.
        self._book_state_request(dev, fname, self._device_prefix(dev), at_start=True)

    def _schedule_state_request(self, dev_id, fname, device_type_id, prefix,
                                dev_props=None):
        """Ask the device for its state after a short settle delay. Timers are
        daemonised and tracked per-device so deviceStopComm/shutdown can cancel
        them — an untracked Timer could fire after the device was deleted or
        the plugin stopped (v1.9.22; also the deviceStartComm test seam).
        dev_props is a plain-dict snapshot for the capability-gated /get —
        the Timer thread must not read live indigo objects."""
        self._cancel_state_request(dev_id)
        t = threading.Timer(STATE_REQUEST_DELAY, self._request_state,
                            args=(fname, device_type_id, prefix, dev_props))
        t.daemon = True
        self._state_request_timers[dev_id] = t
        t.start()

    def _cancel_state_request(self, dev_id):
        t = self._state_request_timers.pop(dev_id, None)
        if t is not None:
            t.cancel()






    # ── Auto-create helpers ───────────────────────────────────────────────────

    def _ensure_device_folder(self, name):
        """Return the id of the folder new devices go in, creating it if absent.

        The folder is remembered by its id (deep review 07-12-2026, finding
        171), so one the user has renamed is still used. It was found by its
        name alone, and a fresh 'Zigbee2MQTT' folder appeared the next time a
        device paired. The name is the fallback: for the first time, and when
        the remembered folder has been deleted.

        From 2.21.0 the id is remembered with the name it was found for, and
        used only while that is the name asked for, so a new Folder for New
        Devices setting takes effect while a renamed folder keeps working.
        """
        folders = list(indigo.devices.folders)
        try:
            stored = int(self.pluginPrefs.get(PREF_DEVICE_FOLDER) or 0)
        except (TypeError, ValueError):
            stored = 0
        stored_for = str(self.pluginPrefs.get(PREF_DEVICE_FOLDER_FOR)
                         or DEVICE_FOLDER_NAME)
        if (stored and stored_for == name
                and any(folder.id == stored for folder in folders)):
            return stored
        for folder in folders:
            if folder.name == name:
                self._remember_device_folder(folder.id, name)
                return folder.id
        new_folder = indigo.devices.folder.create(name)
        log(f"Created device folder: '{name}'")
        self._remember_device_folder(new_folder.id, name)
        return new_folder.id

    def _remember_device_folder(self, folder_id, name=DEVICE_FOLDER_NAME):
        try:
            self.pluginPrefs[PREF_DEVICE_FOLDER] = int(folder_id)
            self.pluginPrefs[PREF_DEVICE_FOLDER_FOR] = str(name)
        except Exception as e:
            if self.debug:
                log(f"could not remember the device folder: {e}")

    def _build_plugin_props(self, device_type_id, device_data, definition, exposes):
        """Build the pluginProps dict for a new auto-created device."""
        props = {
            "friendly_name":         device_data.get("friendly_name", ""),
            "ieee_address":          device_data.get("ieee_address", ""),
            "vendor":                definition.get("vendor", ""),
            "model":                 definition.get("model", ""),
            # zigbee2mqtt tells us how the device is powered ("Battery",
            # "Mains (single phase)", or absent). Stored so a mains device is
            # never given a battery state it can only ever report as 0 —
            # which reads as a flat cell rather than as "no battery here".
            "power_source":          device_data.get("power_source") or "",
        }

        if device_type_id == "z2mLight":
            caps = _detect_light_capabilities(exposes)
            props.update(caps)
            # Single source of truth for the native colour flags — must match
            # _apply_light_capabilities / Refresh Capabilities. SupportsColor is
            # has_color OR has_color_temp: a CT-only bulb needs it as the prereq for
            # SupportsWhiteTemperature, else Indigo silently ignores CT. The old
            # create-time logic (SupportsColor = has_color alone, and no
            # SupportsWhite) created CT-only bulbs unable to do colour temp until a
            # manual Refresh Capabilities — v1.9.3 fixed the refresh path but not
            # this create path.
            props.update(self._compute_light_native_flags(caps["has_color"],
                                                          caps["has_color_temp"]))

        elif device_type_id == "z2mContactSensor":
            caps = _detect_contact_sensor_capabilities(exposes)
            props.update(caps)

        elif device_type_id == "z2mOccupancySensor":
            caps = _detect_occupancy_sensor_capabilities(exposes)
            props.update(caps)

        elif device_type_id == "z2mWaterLeakSensor":
            caps = _detect_water_leak_sensor_capabilities(exposes)
            props.update(caps)

        elif device_type_id == "z2mTemperatureSensor":
            caps = _detect_temperature_sensor_capabilities(exposes)
            props.update(caps)

        elif device_type_id == "z2mSoilSensor":
            caps = _detect_soil_sensor_capabilities(exposes)
            props.update(caps)

        elif device_type_id == "z2mSensor":
            caps = _detect_sensor_capabilities(exposes)
            props.update(caps)

        elif device_type_id == "z2mRelay":
            caps = _detect_relay_capabilities(exposes)
            props.update(caps)

        elif device_type_id == "z2mRepeater":
            caps = {}  # no sensor capabilities — availability + linkQuality only

        elif device_type_id == "z2mCover":
            names = {feat.get("name") for feat in _iter_features(exposes)}
            caps  = {"has_tilt": "tilt" in names}
            props.update(caps)

        elif device_type_id == "z2mButton":
            names = {feat.get("name") for feat in _iter_features(exposes)}
            caps  = {"has_battery": "battery" in names}
            props.update(caps)

        elif device_type_id == "z2mLock":
            names = {feat.get("name") for feat in _iter_features(exposes)}
            caps  = {"has_battery": "battery" in names}
            props.update(caps)
            # Indigo offers Lock and Unlock, and accepts indigo.device.lock()
            # and unlock(), only on a relay carrying this prop.
            props["IsLockSubType"] = True

        elif device_type_id == "z2mThermostat":
            names = {feat.get("name") for feat in _iter_features(exposes)}
            caps  = {"has_battery": "battery" in names}
            props.update(caps)
            # Some TRVs expose occupied_heating_setpoint instead of
            # current_heating_setpoint — remember which one to publish to.
            props["setpoint_key"] = ("occupied_heating_setpoint"
                                     if ("occupied_heating_setpoint" in names
                                         and "current_heating_setpoint" not in names)
                                     else "current_heating_setpoint")
            # Native thermostat behaviour flags. A heat-only TRV lists no
            # cool setpoint and no fan modes, so both stay False for it; a
            # thermostat that lists them is given them (v2.25.0).
            extras = detect_thermostat_extras(exposes)
            props.update({
                "NumTemperatureInputs":       1,
                "NumHumidityInputs":          0,
                "SupportsHeatSetpoint":       True,
                "SupportsCoolSetpoint":       extras["SupportsCoolSetpoint"],
                "SupportsHvacOperationMode":  "system_mode" in names,
                "SupportsHvacFanMode":        extras["SupportsHvacFanMode"],
                # Gives the device Indigo's own hvacHeaterIsOn (heatIsOn),
                # written from running_state (deep review 07-12-2026, 69).
                "ShowCoolHeatEquipmentStateUI": True,
            })
            # Only the flags that are true: a heat-only valve is made with
            # exactly the props it always had.
            props.update({flag: True for flag in
                          ("has_cooling", "has_presets", "has_fan_modes")
                          if extras[flag]})

        else:
            caps = {}

        props["capabilities_display"] = _build_capabilities_display(device_type_id, props)
        return props

    # ── Light capability helpers ──────────────────────────────────────────────

    def exception_handler(self, exc, log_failing_statement=False, context=""):
        """Log an exception with full traceback. When log_failing_statement is
        True, also extract the actual source line that raised from the deepest
        traceback frame — invaluable when one device out of dozens triggers a
        failure and the bare message doesn't say which line in which method
        blew up.
        """
        import traceback
        tb = exc.__traceback__
        last_frame = None
        while tb is not None:
            last_frame = tb
            tb = tb.tb_next
        prefix = f"{context}: " if context else ""
        log(f"{prefix}{type(exc).__name__}: {exc}", level="ERROR")
        if log_failing_statement and last_frame is not None:
            fname    = last_frame.tb_frame.f_code.co_filename
            lineno   = last_frame.tb_lineno
            funcname = last_frame.tb_frame.f_code.co_name
            try:
                # encoding="utf-8" — Indigo's open() defaults to ASCII and
                # plugin source contains em-dashes (CLAUDE.md gotcha)
                with open(fname, encoding="utf-8") as f:
                    src_line = f.readlines()[lineno - 1].strip()
            except Exception:
                src_line = "(source unavailable)"
            short = fname.rsplit("/", 1)[-1]
            log(f"  at {short}:{lineno} in {funcname}() -> {src_line}", level="ERROR")
        log(traceback.format_exc(), level="ERROR")

    def _apply_indigo_subtype(self, dev):
        """Set dev.subType so Indigo, HomeKitLink-Siri and control pages get the
        right semantic class (icon + accessory kind). Dynamic for lights (colour
        capability) and for z2mSensor catch-all (inferred from capability flags).
        Static for everything else. Skips devices without a clean SDK match
        (z2mWaterLeakSensor, z2mRepeater, z2mButton, and mixed-capability z2mSensor).
        """
        target = None
        type_id = dev.deviceTypeId

        if type_id in ("z2mLight", "z2mGroupLight"):
            has_col = dev.pluginProps.get("has_color", False)
            target = (indigo.kDimmerDeviceSubType.ColorDimmer if has_col
                      else indigo.kDimmerDeviceSubType.Dimmer)
        elif type_id == "z2mRelay":
            target = indigo.kRelayDeviceSubType.Outlet
        elif type_id == "z2mGroupRelay":
            target = indigo.kRelayDeviceSubType.Switch
        elif type_id == "z2mContactSensor":
            target = indigo.kSensorDeviceSubType.DoorWindow
        elif type_id == "z2mOccupancySensor":
            target = indigo.kSensorDeviceSubType.Motion
        elif type_id == "z2mTemperatureSensor":
            target = indigo.kSensorDeviceSubType.Temperature
        elif type_id == "z2mCover":
            target = indigo.kDimmerDeviceSubType.Blind
        elif type_id == "z2mSensor":
            # Backfill: devices created before the specific sensor types existed
            # are still on the catch-all but their capability flags reveal which
            # specific subType they would have got under the v1.8.0 classifier.
            # Setting subType in place keeps the deviceId intact (no trigger /
            # control page breakage) while giving HomeKitLink-Siri the right
            # accessory routing. Mixed-capability sensors get no subType.
            props        = dev.pluginProps
            has_contact  = props.get("has_contact",    False)
            has_occ      = props.get("has_occupancy",  False)
            has_leak     = props.get("has_water_leak", False)
            has_env      = (props.get("has_temperature", False)
                            or props.get("has_humidity",    False)
                            or props.get("has_pressure",    False)
                            or props.get("has_illuminance", False))
            if props.get("has_smoke", False):
                # A smoke alarm is a smoke alarm whatever else it measures:
                # one that also reports temperature was presented to
                # HomeKitLink and control pages as a thermometer (deep
                # review 07-12-2026, finding 81).
                target = indigo.kSensorDeviceSubType.Smoke
            elif has_contact and not has_occ and not has_leak:
                target = indigo.kSensorDeviceSubType.DoorWindow
            elif has_occ and not has_contact and not has_leak:
                target = indigo.kSensorDeviceSubType.Motion
            elif has_env and not has_contact and not has_occ and not has_leak:
                target = indigo.kSensorDeviceSubType.Temperature

        if target is None:
            return
        # Saved from a fresh copy (v2.25.1). replaceOnServer sends the whole
        # record, name included, and `dev` may be the copy deviceStartComm was
        # handed before a rename: saving it put the old name back. On a
        # server that keeps no subType a plugin sets, this save runs at every start.
        try:
            fresh = indigo.devices[dev.id]
        except Exception:
            return              # deleted meanwhile: nothing to save to
        if fresh.subType != target:
            fresh.subType = target
            fresh.replaceOnServer()
        dev.subType = target

    @staticmethod
    def _compute_light_native_flags(has_color, has_color_temp):
        # SupportsColor must be True for any lamp with colour OR CT — it's the
        # top-level prerequisite for both SupportsRGB and SupportsWhiteTemperature.
        # A CT-only bulb still needs SupportsColor=True or Indigo silently ignores
        # SupportsWhiteTemperature.
        return {
            "SupportsColor":            has_color or has_color_temp,
            "SupportsRGB":              has_color,
            "SupportsWhite":            has_color_temp,
            "SupportsWhiteTemperature": has_color_temp,
        }

    def _apply_light_capabilities(self, dev):
        """Set Indigo color capability flags from stored pluginProps (z2mLight only)."""
        props   = dev.pluginProps
        has_col = props.get("has_color",      False)
        has_ct  = props.get("has_color_temp", False)

        # If both flags are absent pluginProps is likely empty/unreadable — skip to
        # avoid clobbering existing capability flags with False values.
        if not has_col and not has_ct:
            return

        # Always call replacePluginPropsOnServer when capability data is present.
        # Indigo only propagates native attributes to the device via this call.
        # The props written are the server's copy, read inside the lock, with
        # the four flags added (deep review 07-12-2026, finding 84). The copy
        # handed to deviceStartComm was written back whole, so a prop the
        # message thread had stored since (a newly seen payload field) was
        # put back as it had been.
        flags = self._compute_light_native_flags(has_col, has_ct)
        self._rewrite_props(dev, lambda new_props: new_props.update(flags))

