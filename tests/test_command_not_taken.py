#! /usr/bin/env python
# -*- coding: utf-8 -*-
# Filename:    test_command_not_taken.py
# Description: When zigbee2mqtt says a device did not take a command the
#              plugin sent, the device's states say so, the event runs, and
#              one line is written: in the plugin's own log, or in the Event
#              Log when the user has asked for it there.
# Author:      CliveS & Claude Fable 5.2
# Date:        08-12-2026
# Version:     1.0
"""Where the lines come from: they are built from the wording in zigbee2mqtt's
own source (lib/extension/publish.ts and lib/util/logger.ts, read 08-12-2026),
in the {"message", "level", "namespace"} shape lib/extension/bridge.ts
publishes on bridge/logging, with the kind of reason zigbee-herdsman gives for
a device that does not answer. They were not captured from a running network,
and every address and name in them is made up."""

import xml.etree.ElementTree as ET

import indigo
import pytest
from conftest import SERVER_DIR, FakeAction
from indigo_stub import FakeTrigger

import z2m_command_problems as problems

HOUSE = "zigbee2mqtt"
SECOND = "zigbee2mqtt_second"
LAMP  = "0x00124b00deadbe51"
PLUG  = "0x00124b00deadbe52"
PIR   = "0x00124b00deadbe53"
STATES = {"lastCommandProblem": "", "lastCommandProblemTime": ""}

TIMEOUT = ("z2m: Publish 'set' 'state' to 'Hall Lamp' failed: 'Error: ZCL command "
           "0x00124b00deadbe51/1 genOnOff.on({}, {\"timeout\":10000,"
           "\"disableResponse\":false,\"disableRecovery\":false,"
           "\"disableDefaultResponse\":false,\"direction\":0,\"reservedBits\":0,"
           "\"writeUndiv\":false}) failed (Timeout - 4521 - 1 - 37 - 6 - 11 "
           "after 10000ms)'")
NO_ACK = ("z2m: Publish 'set' 'brightness' to 'Hall Lamp' failed: 'Error: ZCL "
          "command 0x00124b00deadbe51/1 genLevelCtrl.moveToLevelWithOnOff("
          "{\"level\":120,\"transtime\":0}, {\"timeout\":10000}) failed (Data "
          "request failed with error: 'MAC no ack' (233))'")
NO_CONVERTER = "z2m: No converter available for 'colour_mode' on 'Hall Lamp': (\"warm\")"
OLD_NO_CONVERTER = "z2m: No converter available for 'set' 'colour_mode' (warm)"
GET_FAILED = ("z2m: Publish 'get' 'state' to 'Hall Lamp' failed: 'Error: ZCL "
              "command 0x00124b00deadbe51/1 genOnOff.read([\"onOff\"], {}) failed "
              "(Timeout - 4521 - 1 - 38 - 6 - 1 after 10000ms)'")
UNRELATED = "z2m: Failed to configure 'Hall Lamp', attempt 1 (Error: timed out)"


def _line(message, level="error"):
    return {"message": message, "level": level, "namespace": "z2m"}


def _published(plugin, monkeypatch, works=True):
    out = []
    monkeypatch.setattr(plugin, "_publish", lambda t, p: out.append((t, p)) or works)
    return out


def _logging(plugin, message, level="error", prefix=HOUSE, now=None):
    if now is None:
        plugin._process_message(f"{prefix}/bridge/logging", _line(message, level))
    else:
        plugin._process_bridge_logging(_line(message, level), prefix, now=now)


def _said(plugin, later=problems.BURST_QUIET + 1):
    """Let the wait for a burst pass."""
    import time
    plugin._check_command_problems(now=time.monotonic() + later)


@pytest.fixture(autouse=True)
def _reset_triggers():
    indigo.trigger.reset()
    yield
    indigo.trigger.reset()


@pytest.fixture
def lamp(plugin, make_device):
    dev = make_device(7501, "Hall Lamp", "z2mLight", states=dict(STATES),
                      pluginProps={"friendly_name": "Hall Lamp", "ieee_address": LAMP,
                                   "mqtt_prefix": HOUSE})
    plugin.friendly_name_map[(HOUSE, "Hall Lamp")] = dev.id
    plugin.ieee_map[LAMP] = dev.id
    plugin.bridge_devices[LAMP] = {"friendly_name": "Hall Lamp", "_mqtt_prefix": HOUSE,
                                   "ieee_address": LAMP}
    return dev


def _send(plugin, dev, payload, verb="on"):
    name = dev.pluginProps["friendly_name"]
    assert plugin._publish_cmd(f"{HOUSE}/{name}/set", payload, dev, verb)


def _trigger(plugin, props=None, trigger_id=1):
    trigger = FakeTrigger(trigger_id, "commandNotAnswered")
    trigger.pluginProps = dict(props or {})
    plugin.triggerStartProcessing(trigger)
    indigo.trigger.reset()
    return trigger


# ── Reading zigbee2mqtt's two lines ─────────────────────────────────────────

def test_both_forms_are_read_and_nothing_else():
    key, name, reason = problems.read_command_problem(TIMEOUT)
    assert (key, name) == ("state", "Hall Lamp") and "Timeout" in reason
    key, name, reason = problems.read_command_problem(NO_ACK)
    assert (key, name) == ("brightness", "Hall Lamp") and reason.endswith("(233))")
    assert problems.read_command_problem(NO_CONVERTER) == ("colour_mode", "Hall Lamp", None)
    for other in (OLD_NO_CONVERTER, GET_FAILED, UNRELATED, "", None, 7, {"a": 1}):
        assert problems.read_command_problem(other) is None


def test_a_name_with_an_apostrophe_or_a_slash_is_read_whole():
    line = "Publish 'set' 'state' to 'Children's Room/Lamp' failed: 'Error: x'"
    assert problems.read_command_problem(line) == ("state", "Children's Room/Lamp", "Error: x")
    line = "No converter available for 'x' on 'Children's Room/Lamp': (\"y\")"
    assert problems.read_command_problem(line) == ("x", "Children's Room/Lamp", None)


def test_a_line_far_longer_than_zigbee2mqtts_own_is_not_searched():
    """A line of a hundred thousand characters, made of repeated heads, held
    the message thread for over a second. zigbee2mqtt's own are a few hundred."""
    import time
    assert problems.read_command_problem(TIMEOUT + " " * (problems.SEARCH_LIMIT - len(TIMEOUT)))
    assert problems.read_command_problem(TIMEOUT + " " * problems.SEARCH_LIMIT) is None
    crafted = "Publish 'set' 'state' to '" * 6000 + "x"
    assert len(crafted) > 100000
    start = time.perf_counter()
    assert problems.read_command_problem(crafted) is None
    assert time.perf_counter() - start < 0.2


def test_the_words_name_the_key_and_the_reason_in_plain_english():
    words = problems.problem_words("state", "Error: ... failed (Timeout - 1 after 10000ms)")
    assert words.startswith("'state' was not taken: the device did not answer in time")
    assert "zigbee2mqtt said: Error:" in words
    assert "did not acknowledge" in problems.problem_words("state", "'MAC no ack' (233)")
    assert "no route" in problems.problem_words("state", "NWK_NO_ROUTE No network route (205)")
    assert "has no way to set 'colour_mode'" in problems.problem_words("colour_mode", None)
    odd = problems.problem_words("state", "café ° " + "x" * 400)
    assert odd.isascii() and len(odd) < 260


# ── A command the plugin sent ───────────────────────────────────────────────

def test_a_failed_set_writes_the_states_and_one_plugin_log_line(plugin, lamp, monkeypatch, logs):
    out = _published(plugin, monkeypatch)
    _send(plugin, lamp, {"state": "ON"})
    _logging(plugin, TIMEOUT)
    assert lamp.states["lastCommandProblem"].startswith(
        "'state' was not taken: the device did not answer in time")
    assert len(lamp.states["lastCommandProblemTime"]) == 19
    assert lamp.batch_writes[-1][1] is False          # an error mark is left alone
    _said(plugin)
    lines = [m for m in logs.activity if "did not take a command" in m]
    assert len(lines) == 1 and lines[0].startswith("Hall Lamp did not take a command: 'state'")
    assert logs.at("WARNING") == [] and logs.at("ERROR") == []
    assert out == [(f"{HOUSE}/Hall Lamp/set", {"state": "ON"})]   # nothing sent again


def test_the_event_log_setting_makes_it_one_warning(plugin, lamp, monkeypatch, logs):
    _published(plugin, monkeypatch)
    plugin.pluginPrefs["showCommandProblemsInEventLog"] = True
    _send(plugin, lamp, {"state": "ON"})
    _logging(plugin, TIMEOUT)
    assert logs.at("WARNING") == []                   # waits to see if more join it
    _said(plugin)
    assert len(logs.at("WARNING")) == 1
    assert logs.at("WARNING")[0].startswith("Hall Lamp did not take a command: 'state'")
    _said(plugin, later=120)
    assert len(logs.at("WARNING")) == 1               # said once


@pytest.mark.parametrize("stored", ["true", "True", "1"])
def test_the_setting_works_as_indigo_stores_it_and_at_once(plugin, lamp, monkeypatch, logs,
                                                         stored):
    _published(plugin, monkeypatch)
    _send(plugin, lamp, {"state": "ON"})
    _logging(plugin, TIMEOUT)
    plugin.pluginPrefs["showCommandProblemsInEventLog"] = stored   # no restart
    _said(plugin)
    assert len(logs.at("WARNING")) == 1


def test_the_no_converter_line_counts_for_a_key_the_plugin_sent(plugin, lamp, monkeypatch, logs):
    _published(plugin, monkeypatch)
    plugin.action_publish_custom(FakeAction(props={"json_payload": '{"colour_mode": "warm"}'}),
                                 dev=lamp)
    _logging(plugin, NO_CONVERTER)
    assert "has no way to set 'colour_mode'" in lamp.states["lastCommandProblem"]


def test_a_key_sent_with_an_endpoint_matches_the_bare_key(plugin, lamp, monkeypatch):
    _published(plugin, monkeypatch)
    _send(plugin, lamp, {"state_l1": "ON"})
    _logging(plugin, TIMEOUT)
    assert lamp.states["lastCommandProblem"]


def test_each_key_sent_answers_for_one_line(plugin, lamp, monkeypatch, logs):
    _published(plugin, monkeypatch)
    _send(plugin, lamp, {"state": "ON", "brightness": 120})
    _logging(plugin, TIMEOUT)
    _logging(plugin, NO_ACK)
    assert "'brightness' was not taken" in lamp.states["lastCommandProblem"]
    _logging(plugin, TIMEOUT.replace("4521", "4522"))   # nothing left to answer for it
    assert "'brightness' was not taken" in lamp.states["lastCommandProblem"]
    assert sum("did not take another command" in m for m in logs.activity) == 1


# ── What does not count ─────────────────────────────────────────────────────

def test_a_line_that_does_not_match_says_nothing(plugin, lamp, monkeypatch, logs):
    _published(plugin, monkeypatch)
    _send(plugin, lamp, {"state": "ON"})
    for message in (UNRELATED, OLD_NO_CONVERTER, GET_FAILED):
        _logging(plugin, message)
    _said(plugin)
    assert lamp.states["lastCommandProblem"] == ""
    assert logs.event == [] and indigo.trigger.executed == []


def test_a_line_for_an_unknown_device_says_nothing(plugin, lamp, monkeypatch, logs):
    _published(plugin, monkeypatch)
    _send(plugin, lamp, {"state": "ON"})
    _logging(plugin, TIMEOUT.replace("Hall Lamp", "Somebody Else's Lamp"))
    _logging(plugin, TIMEOUT, prefix="zigbee2mqtt_elsewhere")
    _said(plugin)
    assert lamp.states["lastCommandProblem"] == "" and logs.event == []


def test_the_same_name_on_two_networks_is_kept_apart(plugin, lamp, make_device, monkeypatch,
                                                     logs):
    """Both prefixes are configured, so the second network's line is read:
    it must not be laid on the first network's device of the same name."""
    plugin.pluginPrefs["mqtt_garage_topic_prefix"] = SECOND
    _published(plugin, monkeypatch)
    trigger = _trigger(plugin)
    other = make_device(7507, "Outbuilding Hall Lamp", "z2mLight", states=dict(STATES),
                        pluginProps={"friendly_name": "Hall Lamp", "mqtt_prefix": SECOND,
                                     "ieee_address": "0x00124b00deadbe57"})
    plugin.friendly_name_map[(SECOND, "Hall Lamp")] = other.id
    assert SECOND in plugin._configured_prefixes()
    _send(plugin, lamp, {"state": "ON"})
    _logging(plugin, TIMEOUT, prefix=SECOND)   # the other network's Hall Lamp
    _said(plugin)
    assert lamp.states["lastCommandProblem"] == ""
    assert other.states["lastCommandProblem"] == "" and indigo.trigger.executed == []
    _logging(plugin, TIMEOUT)                  # the plugin's own is still remembered
    assert "'state' was not taken" in lamp.states["lastCommandProblem"]
    assert other.states["lastCommandProblem"] == ""
    assert indigo.trigger.executed == [trigger]
    assert plugin._publish_cmd(f"{SECOND}/Hall Lamp/set", {"state": "ON"}, other, "on")
    _logging(plugin, TIMEOUT.replace("4521", "4700"))   # the first network's line
    assert other.states["lastCommandProblem"] == ""
    _logging(plugin, TIMEOUT.replace("4521", "4701"), prefix=SECOND)
    assert "'state' was not taken" in other.states["lastCommandProblem"]


def test_a_failure_of_a_command_the_plugin_did_not_send_says_nothing(plugin, lamp, logs):
    trigger = _trigger(plugin)
    _logging(plugin, TIMEOUT)             # the frontend's command, or a script's
    _said(plugin)
    assert lamp.states["lastCommandProblem"] == "" and logs.event == []
    assert trigger not in indigo.trigger.executed


def test_a_command_older_than_the_window_no_longer_counts(plugin, lamp, monkeypatch):
    import time
    _published(plugin, monkeypatch)
    _send(plugin, lamp, {"state": "ON"})
    _logging(plugin, TIMEOUT, now=time.monotonic() + problems.COMMAND_WINDOW + 1)
    assert lamp.states["lastCommandProblem"] == ""


def test_the_plugins_own_status_request_never_counts(plugin, lamp, monkeypatch, logs):
    out = _published(plugin, monkeypatch)
    plugin.mqtt_connected = True
    plugin._request_state("Hall Lamp", "z2mLight", prefix=HOUSE)
    assert out and out[0][0].endswith("/get")
    _logging(plugin, GET_FAILED)
    _logging(plugin, TIMEOUT)
    assert lamp.states["lastCommandProblem"] == "" and logs.event == []


def test_a_managed_setting_put_back_never_counts_but_a_dialog_save_does(
        plugin, make_device, monkeypatch, logs):
    _published(plugin, monkeypatch)
    dev = make_device(7503, "Landing Sensor", "z2mOccupancySensor", states=dict(STATES),
                      pluginProps={"friendly_name": "Landing Sensor", "ieee_address": PIR,
                                   "mqtt_prefix": HOUSE})
    plugin.friendly_name_map[(HOUSE, "Landing Sensor")] = dev.id
    failed = ("z2m: Publish 'set' 'motion_sensitivity' to 'Landing Sensor' failed: "
              "'Error: Timeout'")
    plugin._publish_settings(dev, {"motion_sensitivity": "high"}, reason="put back")
    _logging(plugin, failed)
    assert dev.states["lastCommandProblem"] == ""
    plugin._publish_settings(dev, {"motion_sensitivity": "high"},
                             reason="saved from the device dialog", asked=True)
    _logging(plugin, failed.replace("Timeout", "Timeout again"))
    assert "'motion_sensitivity' was not taken" in dev.states["lastCommandProblem"]


def test_a_retained_line_and_an_odd_payload_are_ignored(plugin, lamp, monkeypatch, logs):
    _published(plugin, monkeypatch)
    _send(plugin, lamp, {"state": "ON"})
    plugin._current_retained = True
    _logging(plugin, TIMEOUT)
    plugin._current_retained = False
    for payload in (None, "text", 7, [], {}, {"message": 7, "level": "error"},
                    {"message": TIMEOUT}, {"message": TIMEOUT, "level": "info"},
                    {"message": TIMEOUT, "level": "debug"}, {"level": "error"}):
        plugin._process_message(f"{HOUSE}/bridge/logging", payload)
    assert lamp.states["lastCommandProblem"] == "" and logs.event == []


def test_a_device_zigbee2mqtt_reports_offline_never_warns(plugin, lamp, monkeypatch, logs):
    """Design point 9: a plug that is off at the wall is in its normal state."""
    _published(plugin, monkeypatch)
    plugin.pluginPrefs["showCommandProblemsInEventLog"] = True
    trigger = _trigger(plugin)
    lamp.errorState = "offline"
    _send(plugin, lamp, {"state": "ON"})
    before = len(logs.event)                   # the command's own 'may not arrive'
    _logging(plugin, TIMEOUT)
    _said(plugin)
    assert lamp.states["lastCommandProblem"]   # the states still say what happened
    assert len(logs.event) == before and indigo.trigger.executed == []
    assert trigger not in indigo.trigger.executed
    assert logs.activity_has("did not take a command while zigbee2mqtt reports it offline")
    assert lamp.errorState == "offline"


def test_a_device_the_plugin_has_marked_offline_never_warns_either(plugin, lamp, monkeypatch,
                                                                   logs):
    """The mark the plugin keeps is enough: Indigo's error state need not
    have been written yet."""
    _published(plugin, monkeypatch)
    plugin.pluginPrefs["showCommandProblemsInEventLog"] = True
    trigger = _trigger(plugin)
    plugin._offline_marked[lamp.id] = (HOUSE, "Hall Lamp", 0)
    assert not lamp.errorState
    _send(plugin, lamp, {"state": "ON"})
    before = len(logs.event)
    _logging(plugin, TIMEOUT)
    _said(plugin)
    assert lamp.states["lastCommandProblem"]
    assert len(logs.event) == before and trigger not in indigo.trigger.executed
    assert logs.activity_has("did not take a command while zigbee2mqtt reports it offline")


@pytest.mark.parametrize("mark", ["errorState", "offline_marked"])
def test_the_first_failure_after_coming_back_without_a_report_still_warns(
        plugin, lamp, monkeypatch, logs, mark):
    """A failure while offline must leave nothing standing: the device may
    come back with no state report, and its first real failure then counts."""
    _published(plugin, monkeypatch)
    plugin.pluginPrefs["showCommandProblemsInEventLog"] = True
    trigger = _trigger(plugin)
    if mark == "errorState":
        lamp.errorState = "offline"
    else:
        plugin._offline_marked[lamp.id] = (HOUSE, "Hall Lamp", 0)
    for attempt in range(3):
        _send(plugin, lamp, {"state": "ON"})
        _logging(plugin, TIMEOUT.replace("4521", str(6000 + attempt)))
    assert plugin._command_problems == {} and indigo.trigger.executed == []
    lamp.errorState = ""                       # back, and no report has come
    plugin._offline_marked.pop(lamp.id, None)
    _send(plugin, lamp, {"state": "ON"})
    _logging(plugin, TIMEOUT.replace("4521", "6100"))
    _said(plugin)
    warnings = [m for m in logs.at("WARNING") if "did not take a command" in m]
    assert len(warnings) == 1 and warnings[0].startswith("Hall Lamp did not take a command")
    assert indigo.trigger.executed == [trigger]


# ── A command that worked is forgotten ──────────────────────────────────────

WAS = {"state": "OFF", "brightness": 40, "linkquality": 80}   # before the command


def test_a_report_showing_the_value_sent_ends_the_plugins_part_in_it(plugin, lamp, monkeypatch,
                                                                     logs):
    """Another program's failed command, a minute after one of the plugin's
    that worked, is not the plugin's."""
    _published(plugin, monkeypatch)
    trigger = _trigger(plugin)
    plugin._process_message(f"{HOUSE}/Hall Lamp", WAS)
    _send(plugin, lamp, {"state": "on", "brightness": 120})
    plugin._process_message(f"{HOUSE}/Hall Lamp", {"state": "ON", "brightness": 120,
                                                   "linkquality": 80})
    assert plugin._commands_sent == {}
    _logging(plugin, TIMEOUT)                  # somebody else's command
    _logging(plugin, NO_ACK)
    _said(plugin)
    assert lamp.states["lastCommandProblem"] == "" and indigo.trigger.executed == []
    assert trigger not in indigo.trigger.executed


def test_a_report_still_showing_the_old_value_forgets_nothing(plugin, lamp, monkeypatch):
    """zigbee2mqtt publishes all it holds with each report, so the key alone
    says nothing about a command still on its way."""
    _published(plugin, monkeypatch)
    trigger = _trigger(plugin)
    plugin._process_message(f"{HOUSE}/Hall Lamp", WAS)
    _send(plugin, lamp, {"state": "ON", "brightness": 120})
    plugin._process_message(f"{HOUSE}/Hall Lamp", {"state": "OFF", "brightness": 40,
                                                   "linkquality": 80})
    _logging(plugin, TIMEOUT)
    assert "'state' was not taken" in lamp.states["lastCommandProblem"]
    assert indigo.trigger.executed == [trigger]


def test_a_command_for_the_value_the_device_already_has_is_never_forgotten_early(
        plugin, lamp, monkeypatch):
    """Such a command cannot be seen to arrive: any routine report shows the
    value. Its failure must still be the plugin's."""
    _published(plugin, monkeypatch)
    trigger = _trigger(plugin)
    plugin._process_message(f"{HOUSE}/Hall Lamp", {"state": "ON", "brightness": 40})
    _send(plugin, lamp, {"state": "ON"})
    plugin._process_message(f"{HOUSE}/Hall Lamp", {"state": "ON", "brightness": 40,
                                                   "linkquality": 80})
    _logging(plugin, TIMEOUT)
    assert "'state' was not taken" in lamp.states["lastCommandProblem"]
    assert indigo.trigger.executed == [trigger]


def test_a_command_to_a_device_not_yet_heard_from_is_never_forgotten_early(
        plugin, lamp, monkeypatch):
    """Nothing is known of what it reported before, so nothing proves a change."""
    _published(plugin, monkeypatch)
    plugin._current_retained = True                       # history is not a report
    plugin._process_device_state("Hall Lamp", dict(WAS), prefix=HOUSE)
    plugin._current_retained = False
    _send(plugin, lamp, {"state": "ON"})
    plugin._process_message(f"{HOUSE}/Hall Lamp", {"state": "ON"})
    _logging(plugin, TIMEOUT)
    assert "'state' was not taken" in lamp.states["lastCommandProblem"]


def test_only_the_keys_the_report_confirms_are_forgotten(plugin, lamp, monkeypatch):
    _published(plugin, monkeypatch)
    plugin._process_message(f"{HOUSE}/Hall Lamp", WAS)
    _send(plugin, lamp, {"state": "ON", "brightness": 120})
    plugin._process_message(f"{HOUSE}/Hall Lamp", {"state": "ON", "brightness": 40})
    _logging(plugin, TIMEOUT)                  # state was taken: not the plugin's
    assert lamp.states["lastCommandProblem"] == ""
    _logging(plugin, NO_ACK)                   # brightness was not
    assert "'brightness' was not taken" in lamp.states["lastCommandProblem"]


def test_a_replayed_report_forgets_nothing(plugin, lamp, monkeypatch):
    _published(plugin, monkeypatch)
    plugin._process_message(f"{HOUSE}/Hall Lamp", WAS)
    _send(plugin, lamp, {"state": "ON"})
    plugin._current_retained = True
    plugin._process_device_state("Hall Lamp", {"state": "ON"}, prefix=HOUSE)
    plugin._current_retained = False
    _logging(plugin, TIMEOUT)
    assert "'state' was not taken" in lamp.states["lastCommandProblem"]


@pytest.mark.parametrize("sent, reported, same", [
    ("on", "ON", True), ("ON", "OFF", False), (120, 120, True), (120, 121, False),
    (120, 120.0, True), (True, True, True), (True, 1, False), (1, True, False),
    ("1", 1, False), ({"x": 0.3}, {"x": 0.3}, True), ({"x": 0.3}, {"x": 0.4}, False),
    (None, None, True), ("TOGGLE", "ON", False),
])
def test_what_counts_as_the_value_sent(sent, reported, same):
    assert problems._same_value(sent, reported) is same


# ── Once per problem, cleared by the next report ────────────────────────────

def test_a_repeat_while_the_problem_stands_is_not_said_again(plugin, lamp, monkeypatch, logs):
    _published(plugin, monkeypatch)
    plugin.pluginPrefs["showCommandProblemsInEventLog"] = True
    trigger = _trigger(plugin)
    for attempt in range(4):
        _send(plugin, lamp, {"state": "ON"})
        _logging(plugin, TIMEOUT.replace("4521", str(5000 + attempt)))
    _said(plugin)
    assert len(logs.at("WARNING")) == 1
    assert indigo.trigger.executed == [trigger]
    assert sum("did not take another command" in m for m in logs.activity) == 3


def test_the_next_live_report_clears_the_states_and_rearms(plugin, lamp, monkeypatch, logs):
    _published(plugin, monkeypatch)
    trigger = _trigger(plugin)
    _send(plugin, lamp, {"state": "ON"})
    _logging(plugin, TIMEOUT)
    plugin._current_retained = True                       # history clears nothing
    plugin._process_device_state("Hall Lamp", {"state": "OFF"}, prefix=HOUSE)
    plugin._current_retained = False
    assert lamp.states["lastCommandProblem"]
    plugin._process_message(f"{HOUSE}/Hall Lamp", {"state": "OFF", "linkquality": 80})
    assert lamp.states["lastCommandProblem"] == ""
    assert lamp.states["lastCommandProblemTime"] == ""
    assert logs.activity_has("Hall Lamp has reported again")
    _send(plugin, lamp, {"state": "ON"})
    _logging(plugin, TIMEOUT.replace("4521", "4600"))
    assert indigo.trigger.executed == [trigger, trigger]


def test_a_problem_left_from_before_a_restart_is_cleared_too(plugin, lamp):
    lamp.states.update(lastCommandProblem="'state' was not taken: x",
                       lastCommandProblemTime="2026-12-08 09:00:00")
    plugin._process_message(f"{HOUSE}/Hall Lamp", {"state": "ON"})
    assert lamp.states["lastCommandProblem"] == ""


def test_a_report_with_no_problem_writes_nothing_extra(plugin, lamp):
    plugin._process_message(f"{HOUSE}/Hall Lamp", {"state": "ON"})
    assert not any("lastCommandProblem" in keys for keys, _clear in lamp.batch_writes)


def test_a_device_without_the_new_states_is_left_alone(plugin, make_device, monkeypatch):
    _published(plugin, monkeypatch)
    dev = make_device(7504, "Old Lamp", "z2mLight",
                      pluginProps={"friendly_name": "Old Lamp", "mqtt_prefix": HOUSE})
    plugin.friendly_name_map[(HOUSE, "Old Lamp")] = dev.id
    _send(plugin, dev, {"state": "ON"})
    _logging(plugin, TIMEOUT.replace("Hall Lamp", "Old Lamp"))
    assert "lastCommandProblem" not in dev.states


# ── The event ───────────────────────────────────────────────────────────────

def test_the_event_runs_for_the_device_watched_and_names_it(plugin, lamp, make_device,
                                                            monkeypatch):
    _published(plugin, monkeypatch)
    plug = make_device(7502, "Study Plug", "z2mRelay", states=dict(STATES),
                       pluginProps={"friendly_name": "Study Plug", "ieee_address": PLUG,
                                    "mqtt_prefix": HOUSE})
    plugin.friendly_name_map[(HOUSE, "Study Plug")] = plug.id
    coordinator = make_device(7500, "Coordinator", "z2mCoordinator",
                              states={"lastEvent": "", "lastEventDevice": "",
                                      "lastEventTime": ""},
                              pluginProps={"mqtt_prefix": HOUSE})
    plugin.coordinator_map[HOUSE] = coordinator.id
    any_device = _trigger(plugin, trigger_id=1)
    only_plug = _trigger(plugin, {"bridge": "all", "deviceIeee": PLUG,
                                  "deviceName": "Study Plug"}, trigger_id=2)
    other_bridge = _trigger(plugin, {"bridge": "zigbee2mqtt_second"}, trigger_id=3)
    _send(plugin, lamp, {"state": "ON"})
    _logging(plugin, TIMEOUT)
    assert indigo.trigger.executed == [any_device]
    _send(plugin, plug, {"state": "ON"})
    _logging(plugin, TIMEOUT.replace("Hall Lamp", "Study Plug"))
    assert indigo.trigger.executed == [any_device, any_device, only_plug]
    assert other_bridge not in indigo.trigger.executed
    assert coordinator.states["lastEvent"] == "commandNotAnswered"
    assert coordinator.states["lastEventDevice"] == "Study Plug"


def test_the_event_is_declared_with_the_bridge_and_device_choices():
    root = ET.parse(SERVER_DIR / "Events.xml").getroot()
    event = next(e for e in root if e.get("id") == "commandNotAnswered")
    assert event.findtext("Name") == "Zigbee Command Not Answered"
    fields = {f.get("id") for f in event.iter("Field")}
    assert {"bridge", "device", "deviceText"} <= fields


def test_a_channels_command_is_marked_on_its_switch(plugin, make_device, monkeypatch):
    _published(plugin, monkeypatch)
    switch = make_device(7505, "Twin Switch", "z2mRelay", states=dict(STATES),
                         pluginProps={"friendly_name": "Twin Switch", "mqtt_prefix": HOUSE})
    channel = make_device(7506, "Twin Switch Right", "z2mRelayChannel",
                          pluginProps={"friendly_name": "Twin Switch", "mqtt_prefix": HOUSE,
                                       "parent_device_id": "7505"})
    plugin.friendly_name_map[(HOUSE, "Twin Switch")] = switch.id
    assert plugin._publish_cmd(f"{HOUSE}/Twin Switch/set", {"state_right": "ON"}, channel, "on")
    _logging(plugin, TIMEOUT.replace("Hall Lamp", "Twin Switch"))
    assert "'state' was not taken" in switch.states["lastCommandProblem"]


# ── A burst ─────────────────────────────────────────────────────────────────

def _many(plugin, make_device, count):
    made = []
    for i in range(count):
        name = f"Lamp {i + 1}"
        dev = make_device(7600 + i, name, "z2mLight", states=dict(STATES),
                          pluginProps={"friendly_name": name, "mqtt_prefix": HOUSE})
        plugin.friendly_name_map[(HOUSE, name)] = dev.id
        made.append(dev)
    return made


@pytest.mark.parametrize("shown", [False, True])
def test_a_burst_is_one_line_with_a_count(plugin, make_device, monkeypatch, logs, shown):
    _published(plugin, monkeypatch)
    plugin.pluginPrefs["showCommandProblemsInEventLog"] = shown
    lamps = _many(plugin, make_device, 8)
    for dev in lamps:
        _send(plugin, dev, {"state": "OFF"}, "off")
        _logging(plugin, TIMEOUT.replace("Hall Lamp", dev.name))
    _said(plugin)
    where = logs.at("WARNING") if shown else [
        m for m in logs.activity if "did not take a command" in m]
    assert len(where) == 1
    assert where[0].startswith("8 devices did not take a command")
    assert "Lamp 1, Lamp 2, Lamp 3, Lamp 4, Lamp 5 and 3 more" in where[0]
    if not shown:
        assert logs.at("WARNING") == []
    assert all(dev.states["lastCommandProblem"] for dev in lamps)


def test_one_device_failing_three_times_is_not_a_burst(plugin, lamp, monkeypatch, logs):
    """Devices are counted, not lines: '1 devices ... a router they share'
    was said for one lamp that failed, reported and failed again."""
    _published(plugin, monkeypatch)
    plugin.pluginPrefs["showCommandProblemsInEventLog"] = True
    for attempt in range(3):
        _send(plugin, lamp, {"state": "ON"})
        _logging(plugin, TIMEOUT.replace("4521", str(7000 + attempt)))
        plugin._process_message(f"{HOUSE}/Hall Lamp", {"state": "OFF"})
    _said(plugin)
    said = logs.at("WARNING")
    assert len(said) == 3
    assert all(m.startswith("Hall Lamp did not take a command: 'state'") for m in said)
    assert not any("devices did not take" in m for m in logs.event_messages)


def test_a_burst_counts_each_device_once(plugin, make_device, monkeypatch, logs):
    _published(plugin, monkeypatch)
    plugin.pluginPrefs["showCommandProblemsInEventLog"] = True
    lamps = _many(plugin, make_device, 3)
    for dev in lamps + lamps[:1]:
        _send(plugin, dev, {"state": "OFF"}, "off")
        _logging(plugin, TIMEOUT.replace("Hall Lamp", dev.name))
        if dev is lamps[0]:
            plugin._process_message(f"{HOUSE}/{dev.name}", {"state": "ON"})
    _said(plugin)
    said = logs.at("WARNING")
    assert len(said) == 1 and said[0].startswith("3 devices did not take a command")
    assert "Lamp 1, Lamp 2 and Lamp 3" in said[0]


def test_two_devices_are_still_named_one_by_one(plugin, make_device, monkeypatch, logs):
    _published(plugin, monkeypatch)
    plugin.pluginPrefs["showCommandProblemsInEventLog"] = True
    for dev in _many(plugin, make_device, 2):
        _send(plugin, dev, {"state": "OFF"}, "off")
        _logging(plugin, TIMEOUT.replace("Hall Lamp", dev.name))
    _said(plugin)
    assert [m.split(" did not")[0] for m in logs.at("WARNING")] == ["Lamp 1", "Lamp 2"]


def test_a_burst_that_keeps_coming_is_said_within_the_hold(plugin, make_device, monkeypatch,
                                                           logs):
    import time
    _published(plugin, monkeypatch)
    plugin.pluginPrefs["showCommandProblemsInEventLog"] = True
    start = time.monotonic()
    for i, dev in enumerate(_many(plugin, make_device, 12)):
        _send(plugin, dev, {"state": "OFF"}, "off")
        _logging(plugin, TIMEOUT.replace("Hall Lamp", dev.name), now=start + i * 3)
        plugin._check_command_problems(now=start + i * 3 + 1)
    said = logs.at("WARNING")
    assert len(said) == 1 and said[0].startswith("11 devices")   # at 30 s, not never


def test_the_run_loop_says_them(plugin, lamp, monkeypatch, logs):
    _published(plugin, monkeypatch)
    calls = []
    monkeypatch.setattr(plugin, "_check_command_problems", lambda: calls.append(1))
    plugin._drain_queue()
    assert calls == [1]


# ── zigbee2mqtt's other warnings and errors ─────────────────────────────────

class _Logger:
    def __init__(self):
        self.lines = []

    def debug(self, message):
        self.lines.append(message)


def test_other_lines_are_dropped_unless_asked_for(plugin, lamp, logs):
    plugin.logger = _Logger()
    _logging(plugin, UNRELATED)
    _logging(plugin, "z2m: MQTT publish failed", level="warning")
    assert plugin.logger.lines == [] and plugin._other_lines == {}


def test_other_lines_go_to_the_plugins_own_log_once_with_a_count(plugin, lamp, logs):
    import time
    plugin.logger = _Logger()
    plugin.pluginPrefs["logZigbee2mqttProblems"] = "true"
    plugin.log_activity_to_event_log = True          # even then, never the Event Log
    start = time.monotonic()
    for i in range(5):
        _logging(plugin, UNRELATED, now=start + i)
    _logging(plugin, "z2m: café is 21°", level="warning", now=start + 6)
    _logging(plugin, "z2m: debug chatter", level="debug", now=start + 7)
    _logging(plugin, UNRELATED, now=start + problems.OTHER_REPEAT + 1)
    lines = plugin.logger.lines
    assert len(lines) == 3 and all(line.isascii() for line in lines)
    assert lines[0].startswith("zigbee2mqtt on 'zigbee2mqtt' logged this error: z2m: Failed")
    assert "logged this warning" in lines[1]
    assert lines[2].endswith("(and 4 more times since it was last noted here)")
    assert logs.event == []


def test_the_other_lines_remembered_are_bounded(plugin, logs):
    plugin.logger = _Logger()
    plugin.pluginPrefs["logZigbee2mqttProblems"] = True
    for i in range(problems.OTHER_KEPT + 50):
        _logging(plugin, f"z2m: fault number {i}", now=float(i))
    assert len(plugin._other_lines) == problems.OTHER_KEPT


# ── The settings and the states exist where a user finds them ───────────────

def test_both_settings_are_plain_checkboxes_off_by_default(plugin_mod):
    root = ET.parse(SERVER_DIR / "PluginConfig.xml").getroot()
    fields = {f.get("id"): f for f in root.iter("Field")}
    for name in (problems.PREF_EVENT_LOG, problems.PREF_OTHER):
        assert fields[name].get("type") == "checkbox"
        assert fields[name].get("defaultValue") == "false"
        assert name in plugin_mod.QUIET_SAVE_PREFS       # a Save keeps MQTT connected
    assert fields[problems.PREF_EVENT_LOG].findtext("Label") == \
        "Show Command Problems in the Event Log"


def test_every_radio_and_group_type_declares_the_two_states():
    root = ET.parse(SERVER_DIR / "Devices.xml").getroot()
    have = {d.get("id") for d in root
            if {"lastCommandProblem", "lastCommandProblemTime"}
            <= {s.get("id") for s in d.iter("State")}}
    assert have == {"z2mLight", "z2mRelay", "z2mSensor", "z2mContactSensor",
                    "z2mOccupancySensor", "z2mWaterLeakSensor", "z2mTemperatureSensor",
                    "z2mSoilSensor", "z2mRepeater", "z2mCover", "z2mButton", "z2mLock", "z2mThermostat",
                    "z2mGroupLight", "z2mGroupRelay"}


def test_an_existing_device_gets_the_states_quietly_at_start(plugin, make_device, logs):
    dev = make_device(7507, "Older Lamp", "z2mLight",
                      states={"messagesPerSec": 0.0, "leaveCount": 0,
                              "networkAddressChanges": 0, "updateState": "",
                              "updateAvailable": False},
                      pluginProps={"friendly_name": "Older Lamp", "mqtt_prefix": HOUSE})
    plugin._refresh_state_list_if_missing(dev, problems.PROBLEM_STATES, quiet=True)
    assert dev.state_list_refreshes == 1
    assert logs.event == [] and logs.activity_has("registered 2 new state(s)")


def test_a_setting_saved_in_the_device_window_counts(plugin, make_device, monkeypatch):
    """The user asked for it, so a setting the device did not take when its
    own window was saved is a command problem like any other."""
    out = _published(plugin, monkeypatch)
    dev = make_device(7508, "Stairs Sensor", "z2mOccupancySensor", states=dict(STATES),
                      pluginProps={"friendly_name": "Stairs Sensor", "ieee_address": PIR,
                                   "mqtt_prefix": HOUSE,
                                   "z2mset_motion_sensitivity": "high"})
    plugin.friendly_name_map[(HOUSE, "Stairs Sensor")] = dev.id
    plugin.ieee_map[PIR] = dev.id
    plugin.bridge_devices[PIR] = {
        "ieee_address": PIR, "friendly_name": "Stairs Sensor", "_mqtt_prefix": HOUSE,
        "definition": {"model": "PS-S04D", "exposes": [
            {"property": "motion_sensitivity", "type": "enum", "access": 7,
             "values": ["low", "medium", "high"], "label": "Motion sensitivity"}]}}
    plugin.closedDeviceConfigUi({"z2mset_motion_sensitivity": "high"}, False,
                                "z2mOccupancySensor", dev.id)
    assert out == [(f"{HOUSE}/Stairs Sensor/set", {"motion_sensitivity": "high"})]
    _logging(plugin, "z2m: Publish 'set' 'motion_sensitivity' to 'Stairs Sensor' failed: "
                     "'Error: Timeout'")
    assert "'motion_sensitivity' was not taken" in dev.states["lastCommandProblem"]


def test_only_an_error_line_is_a_command_problem(plugin, lamp, monkeypatch, logs):
    """zigbee2mqtt logs a failed publish as an error. The same words at
    another level are not what this reads."""
    _published(plugin, monkeypatch)
    trigger = _trigger(plugin)
    _send(plugin, lamp, {"state": "ON"})
    for level in ("warning", "info", "debug"):
        _logging(plugin, TIMEOUT, level=level)
    assert lamp.states["lastCommandProblem"] == "" and indigo.trigger.executed == []
    _logging(plugin, TIMEOUT)
    assert lamp.states["lastCommandProblem"] and indigo.trigger.executed == [trigger]


def test_a_group_made_earlier_gets_the_states_once_and_quietly(plugin, make_device,
                                                               monkeypatch, logs):
    monkeypatch.setattr(plugin, "_schedule_state_request", lambda *a, **k: None)
    group = make_device(7509, "Lounge Lamps", "z2mGroupLight",
                        states={"onOffState": False, "brightnessLevel": 0, "scenes": ""},
                        pluginProps={"friendly_name": "Lounge Lamps", "mqtt_prefix": HOUSE,
                                     "group_id": "10", "has_brightness": True})
    plugin.deviceStartComm(group)
    assert group.state_list_refreshes == 1
    assert not any("new state" in m for m in logs.event_messages)
    group.states.update(STATES)                 # as Indigo holds them from then on
    plugin.deviceStartComm(group)
    assert group.state_list_refreshes == 1
