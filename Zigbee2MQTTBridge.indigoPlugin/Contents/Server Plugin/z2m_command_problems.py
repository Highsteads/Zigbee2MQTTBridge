#! /usr/bin/env python
# -*- coding: utf-8 -*-
# Filename:    z2m_command_problems.py
# Description: Say when a device did not take a command (v2.23.0).
#
#              A command that reaches zigbee2mqtt but not the device used to
#              leave only a "sent" line in the plugin's own log: the Indigo
#              device stayed as it was and nothing said why. zigbee2mqtt does
#              say why, as a line on <base>/bridge/logging, which the plugin
#              received and dropped. This module reads that topic and matches,
#              loosely and only these, two of its error lines:
#
#                Publish 'set' '<key>' to '<friendly name>' failed: '<reason>'
#                No converter available for '<key>' on '<friendly name>': (...)
#
#              The wording is zigbee2mqtt's own (its lib/extension/publish.ts,
#              read 08-12-2026) and is not an API, so anything that does not
#              match says nothing. The payload is {"message", "level",
#              "namespace"}; the message may start with its namespace ("z2m: "),
#              so the forms are looked for anywhere in it. zigbee2mqtt strips
#              an endpoint from the key it names (a command sent as state_l1
#              is reported as 'state'), and skips a line identical to the one
#              before it, so a failure that repeats word for word may come
#              once.
#
#              Only a 'set' the plugin itself sent for a user or an automation
#              in the last minute and a half counts. The plugin's own /get
#              requests fail whenever a device is asleep or unpowered, and a
#              managed setting it puts back can fail when a battery device has
#              gone back to sleep (design point 28); neither is remembered, so
#              neither can match.
#
#              What a user sees: the device's lastCommandProblem and
#              lastCommandProblemTime states, cleared by the device's next
#              report; the event "Zigbee Command Not Answered", once for each
#              standing problem; and one line in the plugin's own log, or in
#              the Event Log as a WARNING when "Show Command Problems in the
#              Event Log" is on (off by default). Several devices failing
#              together, as when a router dies, are said in one line with a
#              count. A device zigbee2mqtt already reports offline never warns
#              and fires nothing: a plug that is off at the wall by design is
#              in its normal state (design point 9), and the plugin has already
#              said once that commands to an offline device may not arrive.
#
#              Other warnings and errors from zigbee2mqtt go to the plugin's
#              own log file only, each said once in ten minutes with a count of
#              repeats, when "Log Other zigbee2mqtt Warnings and Errors" is on
#              (off by default). They never reach the Event Log.
# Author:      CliveS & Claude Fable 5.2
# Date:        08-12-2026
# Version:     1.0

import re
import time
from datetime import datetime

import z2m_helpers
from z2m_link_health import OFFLINE_ERROR

try:
    import indigo  # noqa: F401  — injected by the plugin host at runtime
except ImportError:
    indigo = None


def log(*args, **kwargs):
    return z2m_helpers.log(*args, **kwargs)


def log_activity(*args, **kwargs):
    return z2m_helpers.log_activity(*args, **kwargs)


PREF_EVENT_LOG = "showCommandProblemsInEventLog"
PREF_OTHER     = "logZigbee2mqttProblems"

EVENT_ID       = "commandNotAnswered"
PROBLEM_STATES = ("lastCommandProblem", "lastCommandProblemTime")
PROBLEM_STAMP  = "%Y-%m-%d %H:%M:%S"

COMMAND_WINDOW = 90      # seconds a command the plugin sent stays remembered
COMMANDS_KEPT  = 20      # remembered commands for one device
BURST_QUIET    = 5       # a problem waits this long for others to join it
BURST_HOLD     = 30      # ...but is never held longer than this
BURST_AT       = 3       # this many devices together are said in one line
BURST_NAMED    = 5       # names given in that line
OTHER_REPEAT   = 600     # the same other line is said again after this long
OTHER_KEPT     = 200     # other lines remembered for de-duplication
REASON_LIMIT   = 160     # characters of zigbee2mqtt's reason kept
LINE_LIMIT     = 300     # characters of an other line kept

# Searched for anywhere in the message: zigbee2mqtt puts its namespace first.
_FAILED = re.compile(
    r"Publish 'set' '(?P<key>[^']*)' to '(?P<name>.+?)' failed: '(?P<reason>.*)'",
    re.DOTALL)
_NO_CONVERTER = re.compile(
    r"No converter available for '(?P<key>[^']*)' on '(?P<name>.+?)'"
    r"(?::\s*\(.*\))?\s*$", re.DOTALL)

# zigbee2mqtt's reason, loosely, in plain words. First match wins.
_REASONS = (
    ("no network route",      "zigbee2mqtt found no route to the device"),
    ("no_network_route",      "zigbee2mqtt found no route to the device"),
    ("channel access",        "the radio channel was too busy"),
    ("channel_access",        "the radio channel was too busy"),
    ("no ack",                "the device did not acknowledge it"),
    ("no_ack",                "the device did not acknowledge it"),
    ("timeout",               "the device did not answer in time"),
    ("timed out",             "the device did not answer in time"),
    ("delivery failed",       "the message could not be delivered"),
    ("delivery_failed",       "the message could not be delivered"),
    ("unsupported_attribute", "the device says it does not support this"),
    ("unsup",                 "the device says it does not support this"),
    ("invalid_value",         "the device refused the value"),
    ("read_only",             "the device says this cannot be changed"),
)


def _ascii(text, limit):
    """One line of plain ASCII, cut to a length."""
    text = " ".join(str(text).split())
    text = text.encode("ascii", "replace").decode("ascii")
    return text if len(text) <= limit else text[:limit - 3] + "..."


def read_command_problem(message):
    """(key, friendly name, zigbee2mqtt's reason or None) from one of the two
    lines this module knows, or None for anything else. A reason of None is
    the 'no converter' line."""
    if not isinstance(message, str):
        return None
    found = _FAILED.search(message)
    if found:
        return found.group("key"), found.group("name"), found.group("reason")
    found = _NO_CONVERTER.search(message)
    if found:
        return found.group("key"), found.group("name"), None
    return None


def problem_words(key, reason):
    """What went wrong, in plain words: the key and zigbee2mqtt's reason."""
    if reason is None:
        return (f"'{key}' was not sent on: zigbee2mqtt has no way to set "
                f"'{key}' on this device")
    low = reason.lower()
    why = next((words for needle, words in _REASONS if needle in low),
               "zigbee2mqtt could not get it to the device")
    said = _ascii(reason, REASON_LIMIT)
    tail = f" (zigbee2mqtt said: {said})" if said else ""
    return f"'{key}' was not taken: {why}{tail}"


def _key_matches(sent, logged):
    """A key the plugin sent against the one zigbee2mqtt names, which has
    lost any endpoint: state_l1 is reported as 'state'."""
    return sent == logged or sent.startswith(logged + "_")


def _names(names):
    """'a', 'a and b', 'a, b and c'."""
    names = list(names)
    if len(names) <= 1:
        return "".join(names)
    return f"{', '.join(names[:-1])} and {names[-1]}"


class CommandProblemsMixin:
    """See the file header above."""

    def _init_command_problems(self):
        # (prefix, friendly name) -> [[monotonic time, dev id, set of keys]]:
        # commands sent for a user or an automation. Guarded by maps_lock.
        self._commands_sent = {}
        # (prefix, friendly name) -> {"dev_id", "count"}: a problem that
        # stands until the device's next report. Guarded by maps_lock.
        self._command_problems = {}
        # [(monotonic time, device name, words)]: problems not yet said,
        # waiting to see whether more devices join them. Message thread only.
        self._problem_lines = []
        # (prefix, line) -> [monotonic time last said, repeats since]:
        # other zigbee2mqtt lines. Message thread only.
        self._other_lines = {}

    def _pref_on(self, name):
        """A checkbox read afresh, so a change takes effect at once."""
        value = self.pluginPrefs.get(name, False)
        if isinstance(value, bool):
            return value
        return str(value).strip().lower() in ("true", "1", "yes", "on")

    # ── Remembering what was sent ────────────────────────────────────────────

    def _remember_command(self, topic, payload, dev):
        """Note a /set the plugin has just sent for a user or an automation.
        Never called for a /get or for a managed setting put back."""
        if dev is None or not hasattr(self, "_commands_sent"):
            return
        prefix, fname = self._command_route(topic, dev)
        if prefix is None:
            return
        keys = {str(k) for k in payload} if isinstance(payload, dict) else set()
        if not keys:
            return
        now = time.monotonic()
        with self.maps_lock:
            sent = self._commands_sent.setdefault((prefix, fname), [])
            sent[:] = [entry for entry in sent if now - entry[0] <= COMMAND_WINDOW]
            sent.append([now, dev.id, keys])
            del sent[:-COMMANDS_KEPT]

    def _take_sent_command(self, prefix, fname, key, now):
        """The id of the device a remembered command with this key was sent
        for, or None. Each remembered key answers for one failure line."""
        with self.maps_lock:
            sent = self._commands_sent.get((prefix, fname))
            if not sent:
                return None
            sent[:] = [entry for entry in sent if now - entry[0] <= COMMAND_WINDOW]
            found = None
            for entry in sent:
                match = next((k for k in entry[2] if _key_matches(k, key)), None)
                if match is not None:
                    entry[2].discard(match)
                    found = entry[1]
                    break
            sent[:] = [entry for entry in sent if entry[2]]
            if not sent:
                self._commands_sent.pop((prefix, fname), None)
            return found

    # ── zigbee2mqtt's log ────────────────────────────────────────────────────

    def _process_bridge_logging(self, payload, prefix, now=None):
        """One line of zigbee2mqtt's log. Only its warnings and errors matter,
        and a retained one is history."""
        if self._current_retained or not isinstance(payload, dict):
            return
        message = payload.get("message")
        level = str(payload.get("level") or "").strip().lower()
        if not isinstance(message, str) or not message.strip():
            return
        if level not in ("error", "warning", "warn"):
            return
        now = time.monotonic() if now is None else now
        problem = read_command_problem(message) if level == "error" else None
        if problem is not None:
            key, fname, reason = problem
            sender = self._take_sent_command(prefix, fname, key, now)
            if sender is not None:
                self._command_not_taken(prefix, fname, key, reason, sender, now)
                return
        self._note_other_line(prefix, level, message, now)

    def _command_not_taken(self, prefix, fname, key, reason, sender, now):
        """A command the plugin sent was not taken by the device."""
        with self.maps_lock:
            dev_id = self.friendly_name_map.get((prefix, fname), sender)
            offline = dev_id in self._offline_marked
        try:
            dev = indigo.devices[dev_id]
        except KeyError:
            return
        words = problem_words(key, reason)
        offline = offline or (getattr(dev, "errorState", "") or "") == OFFLINE_ERROR
        self._write_command_problem(dev, words)
        with self.maps_lock:
            standing = self._command_problems.get((prefix, fname))
            first = standing is None
            if first:
                standing = self._command_problems[(prefix, fname)] = {
                    "dev_id": dev.id, "count": 0}
            standing["count"] += 1
            count = standing["count"]
        if offline:
            # Its normal state where a plug is off at the wall by design
            # (design point 9), and already said once by the command itself.
            log_activity(self, f"{dev.name} did not take a command while "
                               f"zigbee2mqtt reports it offline: {words}")
            return
        if not first:
            log_activity(self, f"{dev.name} did not take another command "
                               f"({count} since its last report): {words}")
            return
        self._problem_lines.append((now, dev.name, words))
        ieee, name = self._event_identity(dev)
        self._fire_event(EVENT_ID, prefix, dev.name, ieee=ieee, fname=name or fname)

    def _write_command_problem(self, dev, words):
        if not all(key in dev.states for key in PROBLEM_STATES):
            return        # a device whose state list could not be refreshed
        try:
            dev.updateStatesOnServer([
                {"key": "lastCommandProblem", "value": _ascii(words, 255)},
                {"key": "lastCommandProblemTime",
                 "value": datetime.now().strftime(PROBLEM_STAMP)},
            ], clearErrorState=False)
        except Exception as e:
            self.exception_handler(e, log_failing_statement=True,
                                   context=f"{dev.name} command problem states")

    def _clear_command_problem(self, dev, prefix, fname):
        """The device has reported, so whatever stood in its way is over."""
        with self.maps_lock:
            standing = self._command_problems.pop((prefix, fname), None)
        if standing is None and not dev.states.get("lastCommandProblem"):
            return
        if not all(key in dev.states for key in PROBLEM_STATES):
            return
        try:
            dev.updateStatesOnServer([
                {"key": "lastCommandProblem", "value": ""},
                {"key": "lastCommandProblemTime", "value": ""},
            ], clearErrorState=False)
        except Exception as e:
            self.exception_handler(e, log_failing_statement=True,
                                   context=f"{dev.name} clearing its command problem")
            return
        log_activity(self, f"{dev.name} has reported again, so its command "
                           f"problem is cleared")

    # ── Saying it, with a burst as one line ──────────────────────────────────

    def _check_command_problems(self, now=None):
        """Say the problems that have waited long enough. Three devices or
        more together are one line with a count: a router that has died
        fails every command that went through it."""
        now = time.monotonic() if now is None else now
        if getattr(self, "_commands_sent", None):
            with self.maps_lock:      # forget commands too old to match
                for route in list(self._commands_sent):
                    kept = [entry for entry in self._commands_sent[route]
                            if now - entry[0] <= COMMAND_WINDOW]
                    if kept:
                        self._commands_sent[route][:] = kept
                    else:
                        self._commands_sent.pop(route, None)
        lines = getattr(self, "_problem_lines", None)
        if not lines:
            return
        if now - lines[-1][0] < BURST_QUIET and now - lines[0][0] < BURST_HOLD:
            return
        self._problem_lines = []
        if len(lines) < BURST_AT:
            for _when, name, words in lines:
                self._say_command_problem(f"{name} did not take a command: {words}.")
            return
        names = []
        for _when, name, _words in lines:
            if name not in names:
                names.append(name)
        shown = names[:BURST_NAMED]
        if len(names) > len(shown):
            shown.append(f"{len(names) - BURST_NAMED} more")
        self._say_command_problem(
            f"{len(names)} devices did not take a command within a few "
            f"seconds of each other: {_names(shown)}. A router they share may "
            f"be off or out of reach. Each device's lastCommandProblem state "
            f"holds what zigbee2mqtt said.")

    def _say_command_problem(self, line):
        if self._pref_on(PREF_EVENT_LOG):
            log(line, level="WARNING")
        else:
            log_activity(self, line)

    # ── Everything else zigbee2mqtt warns about ──────────────────────────────

    def _note_other_line(self, prefix, level, message, now):
        """Another warning or error from zigbee2mqtt: the plugin's own log
        file only, and only when its setting is on."""
        if not self._pref_on(PREF_OTHER):
            return
        line = _ascii(message, LINE_LIMIT)
        entry = self._other_lines.get((prefix, line))
        if entry is not None and now - entry[0] < OTHER_REPEAT:
            entry[1] += 1
            return
        repeats = entry[1] if entry is not None else 0
        if len(self._other_lines) >= OTHER_KEPT:
            oldest = min(self._other_lines, key=lambda k: self._other_lines[k][0])
            self._other_lines.pop(oldest, None)
        self._other_lines[(prefix, line)] = [now, 0]
        word = "error" if level == "error" else "warning"
        again = (f" (and {repeats} more time{'s' if repeats != 1 else ''} "
                 f"since it was last noted here)") if repeats else ""
        logger = getattr(self, "logger", None)
        if logger is not None:
            logger.debug(f"zigbee2mqtt on '{prefix}' logged this {word}: "
                         f"{line}{again}")
