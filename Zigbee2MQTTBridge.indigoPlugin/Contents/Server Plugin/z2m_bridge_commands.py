#! /usr/bin/env python
# -*- coding: utf-8 -*-
# Filename:    z2m_bridge_commands.py
# Description: Requests to zigbee2mqtt itself that a user chooses (v2.22.0):
#              Interview a Device Again..., pairing on one network or through
#              one router for a chosen time (menu and actions), and Set
#              zigbee2mqtt Log Level for a while, put back afterwards.
#
#              Each one is sent once, when a user picks it in a menu or an
#              action, and never again by itself. The one thing put back by
#              itself is a log level the user set for a fixed time, and only
#              the level that was there before, only once, and only when
#              zigbee2mqtt still shows the level the plugin set. A second
#              level set on top of a timed one takes the plan's place only
#              once zigbee2mqtt answers ok, so a refused one loses nothing
#              (v2.23.0), and the stored plans are changed under one lock.
#
#              The requests and replies, from zigbee2mqtt's own page
#              (guide/usage/mqtt_topics_and_messages, read 08-12-2026):
#              * bridge/request/device/interview {"id": <IEEE or name>}, reply
#                {"data": {"id": ...}, "status": "ok"}.
#              * bridge/request/permit_join {"time": n} or {"time": n,
#                "device": <router name>}, time 0 closes; reply {"data":
#                {"time": n}, "status": "ok"}. Handled by _permit_join.
#              * bridge/request/options {"options": {"advanced": {"log_level":
#                "debug"}}}, reply {"data": {"restart_required": false},
#                "status": "ok"}. The levels are those of zigbee2mqtt's
#                settings schema: error, warning, info, debug.
#              Every reply carries our transaction, and an error reply is
#              reported with its reason (the pattern of z2m_bridge_tools).
# Author:      CliveS & Claude Opus 5.5
# Date:        08-12-2026
# Version:     1.0

import json
import threading
import time
from datetime import datetime

import z2m_helpers
from z2m_detection import _interview_gave_up, _interview_unfinished

try:
    import indigo  # noqa: F401  — injected by the plugin host at runtime
except ImportError:
    indigo = None


def log(*args, **kwargs):
    return z2m_helpers.log(*args, **kwargs)


def log_activity(*args, **kwargs):
    return z2m_helpers.log_activity(*args, **kwargs)


INTERVIEW_KIND = "device/interview"
OPTIONS_KIND   = "options"

# zigbee2mqtt's longest pairing window, and the choice meaning "no router".
PAIRING_SECONDS_MAX = 254
VIA_COORDINATOR     = "coordinator"

# zigbee2mqtt's own log levels (settings.schema.json, advanced.log_level).
LOG_LEVELS      = ("error", "warning", "info", "debug")
PUT_BACK_NEVER  = "never"
PUT_BACK_CHOICES = {"15": 15, "60": 60, PUT_BACK_NEVER: None}
PUT_BACK_PREF   = "logLevelPutBack"


def _clock(when):
    """A time as a person says it: 3:15pm."""
    stamp = datetime.fromtimestamp(when)
    hour = stamp.hour % 12 or 12
    return f"{hour}:{stamp.minute:02d}{'am' if stamp.hour < 12 else 'pm'}"


def read_pairing_seconds(raw):
    """1 to 254 seconds from a dialog or action, or None."""
    if isinstance(raw, bool):
        return None
    text = str(raw if raw is not None else "").strip()
    if not text:
        return PAIRING_SECONDS_MAX
    # "inf" and "1e999" are numbers to float() and an OverflowError to int().
    try:
        number = float(text)
        whole  = int(number)
    except (ValueError, OverflowError):
        return None
    if number != whole:
        return None
    return whole if 1 <= whole <= PAIRING_SECONDS_MAX else None


def _level(raw):
    """A zigbee2mqtt log level in its own spelling, or None. zigbee2mqtt 1.x
    said "warn"; 2.x says "warning"."""
    text = str(raw or "").strip().lower()
    if text == "warn":
        text = "warning"
    return text if text in LOG_LEVELS else None


class BridgeCommandsMixin:
    """See the file header above."""

    # ── Interview a device again ─────────────────────────────────────────────

    def _two_bridges(self):
        return len(self._bridge_prefixes()) > 1

    def list_interview_devices(self, filter="", valuesDict=None, typeId="", targetId=0):
        """Every device in zigbee2mqtt's lists. The ones whose interview has
        not finished come first, then those not in Indigo, then the rest."""
        with self.maps_lock:
            in_indigo = set(self.ieee_map)
        two = self._two_bridges()
        rows = []
        for ieee, data in self.bridge_devices.items():
            if not isinstance(data, dict):
                continue
            name = str(data.get("friendly_name") or ieee)
            label = f"{name} ({data.get('_mqtt_prefix')})" if two else name
            if _interview_unfinished(data):
                tier = 0
                label += (" - interview failed" if _interview_gave_up(data)
                          else " - interview not finished")
            elif ieee not in in_indigo:
                tier = 1
                label += " - not in Indigo"
            else:
                tier = 2
            rows.append((tier, name.lower(), ieee, label))
        rows.sort()
        return [(ieee, label) for _t, _n, ieee, label in rows] \
            or [("none", "-- no devices in zigbee2mqtt's lists yet --")]

    def menu_interview_device(self, valuesDict=None, typeId=None):
        ieee = str((valuesDict or {}).get("targetDevice") or "").strip()
        data = self.bridge_devices.get(ieee) if ieee else None
        if not isinstance(data, dict):
            log("No device chosen to interview again, or zigbee2mqtt no longer "
                "lists it.", level="WARNING")
            return True
        prefix = data.get("_mqtt_prefix") or self._topic_prefix()
        name = str(data.get("friendly_name") or ieee)
        if self._bridge_request(prefix, INTERVIEW_KIND, {"id": ieee}, name=name):
            log(f"{name}: asked zigbee2mqtt on '{self._bridge_label(prefix)}' to interview it again. "
                f"It can take a minute or two, and the log says how it went.")
        return True

    def _report_interview(self, prefix, request, data, ok, error):
        name = request.get("name", "The device")
        if ok:
            log(f"{name}: zigbee2mqtt on '{self._bridge_label(prefix)}' has interviewed it again.")
        else:
            log(f"{name}: zigbee2mqtt on '{self._bridge_label(prefix)}' could not interview it "
                f"again: {error}. A battery device has to be awake: press its "
                f"button or set off its sensor, then try again.", level="WARNING")

    # ── Pairing on one network, through one router ───────────────────────────

    def dialog_choice_changed(self, valuesDict=None, typeId="", targetId=0):
        """A menu with a callback makes Indigo reload the lists below it."""
        return valuesDict

    def _routers(self, prefix):
        """[(IEEE, friendly name)] of this bridge's routers, by name."""
        rows = []
        for ieee, data in self.bridge_devices.items():
            if not isinstance(data, dict) or data.get("_mqtt_prefix") != prefix:
                continue
            if str(data.get("type") or "") != "Router":
                continue
            rows.append((ieee, str(data.get("friendly_name") or ieee)))
        return sorted(rows, key=lambda r: r[1].lower())

    def list_pairing_routers(self, filter="", valuesDict=None, typeId="", targetId=0):
        rows = [(VIA_COORDINATOR, "The coordinator (the usual way)")]
        prefixes = self._chosen_prefixes((valuesDict or {}).get("bridge"))
        if len(prefixes) != 1 or str((valuesDict or {}).get("bridge") or "all") == "all":
            return rows
        return rows + self._routers(prefixes[0])

    def _pairing_choice(self, values, opening):
        """(prefixes, seconds, router name or None) a dialog or action asked
        for, or (None, reason) when it cannot be done as asked."""
        bridge = str(values.get("bridge") or "all").strip()
        prefixes = self._chosen_prefixes(bridge)
        if not prefixes:
            return None, "the chosen zigbee2mqtt is no longer configured"
        seconds = 0
        if opening:
            seconds = read_pairing_seconds(values.get("seconds"))
            if seconds is None:
                return None, f"the time must be a whole number of seconds from 1 to {PAIRING_SECONDS_MAX}"
        router = None
        via = str(values.get("via") or VIA_COORDINATOR).strip()
        if opening and via not in ("", VIA_COORDINATOR):
            if bridge == "all" or len(prefixes) != 1:
                return None, "a router can be chosen only with one zigbee2mqtt"
            router = dict(self._routers(prefixes[0])).get(via)
            if router is None:
                return None, (f"the chosen router is no longer a router in "
                              f"zigbee2mqtt '{prefixes[0]}'s list")
        return (prefixes, seconds, router), None

    def _run_pairing(self, values, opening, where):
        choice, reason = self._pairing_choice(values or {}, opening)
        if choice is None:
            log(f"{where}: {reason}, so nothing was sent.", level="WARNING")
            return
        prefixes, seconds, router = choice
        self._permit_join(seconds, prefixes=prefixes, router=router)

    def action_enable_pairing(self, action):
        self._run_pairing(action.props, True, "Enable Zigbee Pairing")

    def action_disable_pairing(self, action):
        self._run_pairing(action.props, False, "Disable Zigbee Pairing")

    def _validate_pairing_action(self, values, typeId, errors):
        choice = str(values.get("bridge") or "")
        if choice in ("", "none") or not self._chosen_prefixes(choice):
            errors["bridge"] = "Choose a zigbee2mqtt."
            return
        if typeId != "enableZigbeePairing":
            return
        if read_pairing_seconds(values.get("seconds")) is None:
            errors["seconds"] = f"A whole number of seconds from 1 to {PAIRING_SECONDS_MAX}."
        _choice, reason = self._pairing_choice(values, True)
        if _choice is None and "router" in reason:
            errors["via"] = f"Choose the coordinator: {reason}."

    # ── zigbee2mqtt's log level, for a while ─────────────────────────────────

    # One thread at a time reads, changes and stores the plans: a menu or an
    # action sets a level on one thread while the run loop puts one back on
    # another. Held for the dictionary work only, never across a publish.
    _put_back_lock = threading.Lock()

    def _put_back_plans(self):
        """{prefix: {"found", "set", "until", "transaction", "pending"}} from
        the plugin's settings. Anything unreadable is left out.

        "set" and "until" are the level in force and when it goes back.
        "pending" lists, oldest first, each later level asked for on top of
        that one which zigbee2mqtt has not yet answered: {"transaction",
        "set", "until"}, where an "until" of None means leave it there. A
        later level takes the plan's place only once it is answered ok, so a
        refused one costs nothing."""
        raw = self.pluginPrefs.get(PUT_BACK_PREF, "")
        try:
            stored = json.loads(raw) if raw else {}
        except (TypeError, ValueError):
            return {}
        plans = {}
        if not isinstance(stored, dict):
            return plans
        for prefix, plan in stored.items():
            if not isinstance(plan, dict):
                continue
            found, wanted = _level(plan.get("found")), _level(plan.get("set"))
            try:
                until = float(plan.get("until"))
            except (TypeError, ValueError):
                continue
            if found and wanted:
                plans[str(prefix)] = {"found": found, "set": wanted, "until": until,
                                      "transaction": str(plan.get("transaction") or ""),
                                      "pending": self._pending_levels(plan.get("pending"))}
        return plans

    @staticmethod
    def _pending_levels(stored):
        pending = []
        for asked in stored if isinstance(stored, list) else []:
            if not isinstance(asked, dict) or not _level(asked.get("set")):
                continue
            until = asked.get("until")
            if until is not None:
                try:
                    until = float(until)
                except (TypeError, ValueError):
                    continue
            pending.append({"transaction": str(asked.get("transaction") or ""),
                            "set": _level(asked.get("set")), "until": until})
        return pending

    def _change_put_back_plans(self, change):
        """Read the plans, let change(plans) alter them and store them again,
        as one step no other thread can come between. Gives back what
        change() returned."""
        with self._put_back_lock:
            plans  = self._put_back_plans()
            before = json.dumps(plans, sort_keys=True)
            result = change(plans)
            after  = json.dumps(plans, sort_keys=True)
            if after != before:
                self.pluginPrefs[PUT_BACK_PREF] = after if plans else ""
        if after != before:
            # A pref written outside the Configure window reaches disk only on
            # a clean shutdown otherwise, and the point is to survive a restart.
            self.savePluginPrefs()
        return result

    def _current_log_level(self, prefix):
        return _level((self._bridge_info_cache.get(prefix) or {}).get("log_level"))

    def _log_level_choice(self, values):
        """(prefixes, level, minutes or None) or (None, reason)."""
        prefixes = self._chosen_prefixes(values.get("bridge"))
        if not prefixes:
            return None, "the chosen zigbee2mqtt is no longer configured"
        level = _level(values.get("level"))
        if level is None:
            return None, f"the level must be one of {', '.join(LOG_LEVELS)}"
        back = str(values.get("putBack") or "").strip()
        if back not in PUT_BACK_CHOICES:
            return None, "choose when to put the level back"
        return (prefixes, level, PUT_BACK_CHOICES[back]), None

    def _set_log_level(self, values, where):
        choice, reason = self._log_level_choice(values or {})
        if choice is None:
            log(f"{where}: {reason}, so nothing was sent.", level="WARNING")
            return
        prefixes, level, minutes = choice
        for prefix in prefixes:
            self._set_one_log_level(prefix, level, minutes, where)

    def _log_level_unanswered(self, prefix):
        """True while zigbee2mqtt on this bridge has not answered the last
        log level change the plugin asked for, a put-back included."""
        return any(request.get("kind") == OPTIONS_KIND and request.get("prefix") == prefix
                   for request in list(self._bridge_requests.values()))

    def _set_one_log_level(self, prefix, level, minutes, where):
        if self._log_level_unanswered(prefix):
            # What to put back to is read from what zigbee2mqtt last
            # answered. A second level asked for before the first is
            # answered could be left up for ever (F3 audit, N5), so it
            # waits: the reply comes within seconds.
            log(f"{where}: zigbee2mqtt on '{self._bridge_label(prefix)}' has not yet answered the "
                f"last log level change, so nothing was sent. Try again in a "
                f"moment.", level="WARNING")
            return
        earlier = self._put_back_plans().get(prefix)
        found = earlier["found"] if earlier else self._current_log_level(prefix)
        if minutes is not None and found is None:
            log(f"{where}: the plugin has not yet heard which log level "
                f"zigbee2mqtt on '{self._bridge_label(prefix)}' uses, so it could not put it back "
                f"afterwards. Nothing was sent. Try again in a minute, or "
                f"choose Never.", level="WARNING")
            return
        transaction = self._bridge_request(
            prefix, OPTIONS_KIND, {"options": {"advanced": {"log_level": level}}},
            level=level, purpose="set", minutes=minutes)
        if not transaction:
            return
        leave = minutes is None or level == found
        until = None if leave else time.time() + minutes * 60

        def note(plans):
            plan = plans.get(prefix)
            if plan is not None:
                # An earlier plan stands until zigbee2mqtt takes this level:
                # a refusal must not lose the put-back already promised.
                plan["pending"].append({"transaction": transaction, "set": level,
                                        "until": until})
            elif not leave:
                plans[prefix] = {"found": found, "set": level, "until": until,
                                 "transaction": transaction, "pending": []}

        self._change_put_back_plans(note)
        if leave:
            ending = (" and leave it there" if minutes is None else
                      ", which is the level it had before, so there is nothing "
                      "to put back")
            log(f"Asked zigbee2mqtt on '{self._bridge_label(prefix)}' to log at {level}{ending}.")
            return
        log(f"Asked zigbee2mqtt on '{self._bridge_label(prefix)}' to log at {level}. The plugin "
            f"puts it back to {found} at about {_clock(until)}.")

    @staticmethod
    def _take_level(plans, prefix, asked):
        """A later level zigbee2mqtt took becomes the plan. One to be left
        there, or the level first found, ends the plan."""
        plan = plans[prefix]
        if asked["until"] is None:
            plans.pop(prefix, None)
            return
        plan["set"], plan["until"] = asked["set"], asked["until"]
        plan["transaction"] = asked["transaction"]
        plan["pending"] = [later for later in plan["pending"] if later is not asked]

    def _log_level_answered(self, prefix, transaction, ok):
        """Bring the plan for this bridge up to date with a reply to a set."""
        def answered(plans):
            plan = plans.get(prefix)
            if plan is None:
                return
            for index, asked in enumerate(plan["pending"]):
                if asked["transaction"] != transaction:
                    continue
                if ok:
                    # Anything asked before it has been overtaken.
                    plan["pending"] = plan["pending"][index:]
                    self._take_level(plans, prefix, asked)
                else:
                    plan["pending"].pop(index)
                return
            if ok or plan["transaction"] != transaction:
                return
            if plan["pending"]:
                # The first level was refused and a later one is still to be
                # answered: nothing is in force yet but the level found.
                plan["set"] = plan["found"]
            else:
                plans.pop(prefix, None)

        self._change_put_back_plans(answered)

    def menu_set_log_level(self, valuesDict=None, typeId=None):
        self._set_log_level(valuesDict, "Set zigbee2mqtt Log Level")
        return True

    def action_set_log_level(self, action):
        self._set_log_level(action.props, "Set zigbee2mqtt Log Level")

    def _validate_log_level_action(self, values, errors):
        choice = str(values.get("bridge") or "")
        if choice in ("", "none") or not self._chosen_prefixes(choice):
            errors["bridge"] = "Choose a zigbee2mqtt."
        if _level(values.get("level")) is None:
            errors["level"] = "Choose a log level."
        if str(values.get("putBack") or "") not in PUT_BACK_CHOICES:
            errors["putBack"] = "Choose when to put it back."

    def _report_options_reply(self, prefix, request, data, ok, error):
        level = request.get("level", "?")
        if request.get("purpose") == "restore":
            if ok:
                log_activity(self, f"zigbee2mqtt on '{self._bridge_label(prefix)}' logs at {level} "
                                   f"again, as it did before")
            else:
                log(f"zigbee2mqtt on '{self._bridge_label(prefix)}' refused to go back to logging "
                    f"at {level}: {error}. Set it yourself, from the plugin's "
                    f"menu or zigbee2mqtt's own page.", level="WARNING")
            return
        if not ok:
            self._log_level_answered(prefix, request.get("transaction"), False)
            # An earlier timed level is still in force and still goes back.
            kept = self._put_back_plans().get(prefix)
            tail = ""
            if kept and kept["set"] != kept["found"]:
                tail = (f". It still logs at {kept['set']}, as set before, and "
                        f"the plugin still puts it back to {kept['found']} at "
                        f"about {_clock(kept['until'])}")
            log(f"zigbee2mqtt on '{self._bridge_label(prefix)}' refused to log at {level}: {error}{tail}",
                level="WARNING")
            return
        self._log_level_answered(prefix, request.get("transaction"), True)
        restart = isinstance(data, dict) and data.get("restart_required") is True
        tail = " It says it needs a restart for that." if restart else ""
        log_activity(self, f"zigbee2mqtt on '{self._bridge_label(prefix)}' now logs at {level}.{tail}")
        if restart:
            log(f"zigbee2mqtt on '{self._bridge_label(prefix)}' says it needs a restart before it "
                f"logs at {level}.", level="WARNING")

    def _check_log_level_put_back(self, now=None):
        """Put back, once, each level the user set for a fixed time."""
        if not self.pluginPrefs.get(PUT_BACK_PREF):
            return
        now      = time.time() if now is None else now
        prefixes = set(self._bridge_prefixes())
        heard    = {prefix: self._current_log_level(prefix) for prefix in prefixes
                    if self.mqtt_connected
                    and self._bridge_state_cache.get(prefix) == "online"}

        def decide(plans):
            """Take each plan whose time is up out of the store, and say what
            is to be done about it once the lock is let go."""
            todo = []
            for prefix, plan in list(plans.items()):
                if now < plan["until"]:
                    continue
                if prefix not in prefixes:
                    plans.pop(prefix, None)
                    todo.append(("gone", prefix, plan, None))
                    continue
                # Only when it can be heard: a level read from a bridge that
                # is down is stale, and a request to it would go unanswered.
                current = heard.get(prefix)
                if current is None:
                    continue
                # A later level that was never answered but is the one in
                # force was taken all the same.
                taken = [asked for asked in plan["pending"] if asked["set"] == current]
                if taken:
                    self._take_level(plans, prefix, taken[-1])
                    if prefix not in plans:
                        todo.append(("left", prefix, plan, current))
                        continue
                    plan["pending"] = []
                    if now < plan["until"]:
                        continue
                plans.pop(prefix, None)
                if current == plan["found"]:
                    todo.append(("back", prefix, plan, current))
                elif current != plan["set"]:
                    todo.append(("other", prefix, plan, current))
                else:
                    todo.append(("restore", prefix, plan, current))
            return todo

        for what, prefix, plan, current in self._change_put_back_plans(decide):
            if what == "gone":
                log(f"zigbee2mqtt '{self._bridge_label(prefix)}' is no longer configured, so the "
                    f"plugin could not put its log level back to "
                    f"{plan['found']}.", level="WARNING")
            elif what == "left":
                log_activity(self, f"zigbee2mqtt on '{self._bridge_label(prefix)}' logs at {current}, "
                                   f"which it was last asked to keep, so nothing "
                                   f"was put back")
            elif what == "back":
                log_activity(self, f"zigbee2mqtt on '{self._bridge_label(prefix)}' already logs at "
                                   f"{current} again, so nothing was put back")
            elif what == "other":
                log(f"zigbee2mqtt on '{self._bridge_label(prefix)}' now logs at {current}, which is "
                    f"neither the {plan['set']} the plugin set nor the "
                    f"{plan['found']} it found, so someone changed it since. "
                    f"The plugin has left it as it is.")
            elif self._bridge_request(prefix, OPTIONS_KIND,
                                      {"options": {"advanced": {"log_level": plan["found"]}}},
                                      level=plan["found"], purpose="restore"):
                log_activity(self, f"Putting zigbee2mqtt on '{self._bridge_label(prefix)}' back to "
                                   f"logging at {plan['found']}")
            else:
                log(f"The plugin could not ask zigbee2mqtt on '{self._bridge_label(prefix)}' to go "
                    f"back to logging at {plan['found']}. Set it yourself, from "
                    f"the plugin's menu or zigbee2mqtt's own page.",
                    level="WARNING")
