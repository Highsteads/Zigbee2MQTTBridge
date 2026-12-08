#! /usr/bin/env python
# -*- coding: utf-8 -*-
# Filename:    test_log_level_for_a_while.py
# Description: Set zigbee2mqtt Log Level sends once, remembers the level it
#              found and when to put it back, survives a restart, and puts
#              back only that level, only once, and only if nobody else
#              changed it in the meantime.
# Author:      CliveS & Claude Opus 5.5
# Date:        08-12-2026
# Version:     1.0
"""zigbee2mqtt: bridge/request/options {"options": {"advanced": {"log_level":
"debug"}}}, reply {"data": {"restart_required": false}, "status": "ok"}; the
level in force is bridge/info's log_level."""

import json
import time

import pytest

from conftest import FakeAction, plugin_module

HOUSE  = "zigbee2mqtt"
SECOND = "zigbee2mqtt_second"


def _published(plugin, monkeypatch, works=True):
    out = []
    monkeypatch.setattr(plugin, "_publish", lambda t, p: out.append((t, p)) or works)
    return out


def _live(plugin, prefix=HOUSE, level="info"):
    plugin.mqtt_connected = True
    plugin._bridge_state_cache[prefix] = "online"
    plugin._bridge_info_cache[prefix] = {"log_level": level}


def _answer(plugin, body, prefix=HOUSE, status="ok", error=None, data=None):
    payload = {"status": status, "data": data or {"restart_required": False},
               "transaction": body["transaction"]}
    if error:
        payload["error"] = error
    plugin._process_message(f"{prefix}/bridge/response/options", payload)


def _plans(plugin):
    raw = plugin.pluginPrefs.get("logLevelPutBack", "")
    return json.loads(raw) if raw else {}


def test_by_default_nothing_is_stored_and_nothing_is_put_back(plugin, monkeypatch):
    out = _published(plugin, monkeypatch)
    _live(plugin)
    plugin._check_log_level_put_back(now=time.time() + 10 ** 6)
    assert out == [] and _plans(plugin) == {}


def test_a_timed_level_is_sent_once_and_remembered(plugin, monkeypatch, logs):
    out = _published(plugin, monkeypatch)
    _live(plugin)
    before = time.time()
    plugin.menu_set_log_level({"bridge": HOUSE, "level": "debug", "putBack": "15"})
    assert len(out) == 1
    topic, body = out[0]
    assert topic == f"{HOUSE}/bridge/request/options"
    assert body["options"] == {"advanced": {"log_level": "debug"}}
    plan = _plans(plugin)[HOUSE]
    assert plan["found"] == "info" and plan["set"] == "debug"
    assert before + 15 * 60 - 1 <= plan["until"] <= time.time() + 15 * 60 + 1
    assert plugin.prefs_saved >= 1
    assert logs.event_messages[0].startswith(
        f"Asked zigbee2mqtt on '{HOUSE}' to log at debug. The plugin puts it back to info at about ")
    _answer(plugin, body)
    assert logs.activity_has(f"zigbee2mqtt on '{HOUSE}' now logs at debug.")


def test_it_is_put_back_once_when_the_time_is_up(plugin, monkeypatch, logs):
    out = _published(plugin, monkeypatch)
    _live(plugin)
    plugin.menu_set_log_level({"bridge": HOUSE, "level": "debug", "putBack": "60"})
    _answer(plugin, out[0][1])
    plugin._bridge_info_cache[HOUSE] = {"log_level": "debug"}
    until = _plans(plugin)[HOUSE]["until"]
    plugin._check_log_level_put_back(now=until - 1)
    assert len(out) == 1
    plugin._check_log_level_put_back(now=until + 1)
    plugin._check_log_level_put_back(now=until + 2)
    assert len(out) == 2
    assert out[1][1]["options"] == {"advanced": {"log_level": "info"}}
    assert _plans(plugin) == {}
    _answer(plugin, out[1][1])
    assert logs.activity_has(f"zigbee2mqtt on '{HOUSE}' logs at info again, as it did before")


def test_a_restart_in_between_still_puts_it_back(plugin, monkeypatch):
    out = _published(plugin, monkeypatch)
    _live(plugin)
    plugin.menu_set_log_level({"bridge": HOUSE, "level": "debug", "putBack": "15"})
    stored = dict(plugin.pluginPrefs)
    later = plugin_module.Plugin("com.clives.indigoplugin.z2mbridge", "Zigbee2MQTT Bridge",
                                 "test", stored)
    sent = _published(later, monkeypatch)
    _live(later, level="debug")
    later._check_log_level_put_back(now=time.time() + 16 * 60)
    assert [p["options"] for _t, p in sent] == [{"advanced": {"log_level": "info"}}]
    assert len(out) == 1


def test_someone_elses_change_is_left_alone_and_said(plugin, monkeypatch, logs):
    out = _published(plugin, monkeypatch)
    _live(plugin)
    plugin.menu_set_log_level({"bridge": HOUSE, "level": "debug", "putBack": "15"})
    plugin._bridge_info_cache[HOUSE] = {"log_level": "warning"}
    plugin._check_log_level_put_back(now=time.time() + 16 * 60)
    assert len(out) == 1 and _plans(plugin) == {}
    assert "someone changed it since. The plugin has left it as it is." in logs.event_messages[-1]


def test_already_back_sends_nothing(plugin, monkeypatch, logs):
    out = _published(plugin, monkeypatch)
    _live(plugin)
    plugin.menu_set_log_level({"bridge": HOUSE, "level": "debug", "putBack": "15"})
    plugin._check_log_level_put_back(now=time.time() + 16 * 60)
    assert len(out) == 1 and _plans(plugin) == {}
    assert logs.activity_has("already logs at info again")


def test_it_waits_while_the_bridge_cannot_be_heard(plugin, monkeypatch):
    out = _published(plugin, monkeypatch)
    _live(plugin)
    plugin.menu_set_log_level({"bridge": HOUSE, "level": "debug", "putBack": "15"})
    plugin._bridge_info_cache[HOUSE] = {"log_level": "debug"}
    plugin._bridge_state_cache[HOUSE] = "offline"
    plugin._check_log_level_put_back(now=time.time() + 16 * 60)
    assert len(out) == 1 and HOUSE in _plans(plugin)
    plugin._bridge_state_cache[HOUSE] = "online"
    plugin._check_log_level_put_back(now=time.time() + 17 * 60)
    assert len(out) == 2


def test_a_put_back_that_cannot_be_sent_is_said_and_not_tried_again(plugin, monkeypatch, logs):
    out = _published(plugin, monkeypatch)
    _live(plugin)
    plugin.menu_set_log_level({"bridge": HOUSE, "level": "debug", "putBack": "15"})
    plugin._bridge_info_cache[HOUSE] = {"log_level": "debug"}
    monkeypatch.setattr(plugin, "_publish", lambda t, p: out.append((t, p)) and False)
    plugin._check_log_level_put_back(now=time.time() + 16 * 60)
    plugin._check_log_level_put_back(now=time.time() + 17 * 60)
    assert len(out) == 2 and _plans(plugin) == {}
    assert any("could not ask zigbee2mqtt" in m for m in logs.at("WARNING"))


def test_a_refused_level_is_reported_and_forgotten(plugin, monkeypatch, logs):
    out = _published(plugin, monkeypatch)
    _live(plugin)
    plugin.menu_set_log_level({"bridge": HOUSE, "level": "debug", "putBack": "15"})
    _answer(plugin, out[0][1], status="error", error="Invalid options")
    assert logs.at("WARNING") == [f"zigbee2mqtt on '{HOUSE}' refused to log at debug: Invalid options"]
    assert _plans(plugin) == {}


def test_never_leaves_it_and_stores_nothing(plugin, monkeypatch, logs):
    out = _published(plugin, monkeypatch)
    plugin.menu_set_log_level({"bridge": HOUSE, "level": "warning", "putBack": "never"})
    assert len(out) == 1 and _plans(plugin) == {}
    assert logs.event_messages == [
        f"Asked zigbee2mqtt on '{HOUSE}' to log at warning and leave it there."]


def test_a_timed_level_with_no_known_level_is_refused(plugin, monkeypatch, logs):
    out = _published(plugin, monkeypatch)
    plugin.menu_set_log_level({"bridge": HOUSE, "level": "debug", "putBack": "15"})
    assert out == [] and _plans(plugin) == {}
    assert "Nothing was sent" in logs.at("WARNING")[0]


def test_a_second_timed_level_keeps_the_first_found_level(plugin, monkeypatch):
    out = _published(plugin, monkeypatch)
    _live(plugin)
    plugin.menu_set_log_level({"bridge": HOUSE, "level": "debug", "putBack": "15"})
    _answer(plugin, out[0][1])
    plugin._bridge_info_cache[HOUSE] = {"log_level": "debug"}
    plugin.menu_set_log_level({"bridge": HOUSE, "level": "warning", "putBack": "60"})
    # The first plan stands until zigbee2mqtt takes the second level.
    plan = _plans(plugin)[HOUSE]
    assert plan["found"] == "info" and plan["set"] == "debug"
    _answer(plugin, out[1][1])
    plan = _plans(plugin)[HOUSE]
    assert plan["found"] == "info" and plan["set"] == "warning" and plan["pending"] == []
    assert plan["until"] > time.time() + 59 * 60
    assert len(out) == 2


def test_the_action_does_the_same(plugin, monkeypatch):
    out = _published(plugin, monkeypatch)
    _live(plugin)
    plugin.action_set_log_level(FakeAction(props={"bridge": "all", "level": "debug",
                                                  "putBack": "15"}))
    assert len(out) == 1 and HOUSE in _plans(plugin)


@pytest.mark.parametrize("values", [
    {"bridge": HOUSE, "level": "loud", "putBack": "15"},
    {"bridge": HOUSE, "level": "debug", "putBack": "7"},
    {"bridge": "gone", "level": "debug", "putBack": "15"},
    {},
])
def test_odd_choices_send_nothing(plugin, monkeypatch, logs, values):
    out = _published(plugin, monkeypatch)
    _live(plugin)
    plugin.menu_set_log_level(values)
    assert out == [] and len(logs.at("WARNING")) == 1


def test_the_action_dialog_checks_every_field(plugin):
    import indigo
    ok, _v, errors = plugin.validateActionConfigUi(
        indigo.Dict({"bridge": "none", "level": "loud", "putBack": "7"}), "setLogLevel", 0)
    assert not ok and {"bridge", "level", "putBack"} <= set(errors.keys())
    ok, _v, errors = plugin.validateActionConfigUi(
        indigo.Dict({"bridge": "all", "level": "debug", "putBack": "15"}), "setLogLevel", 0)
    assert ok, errors


def test_unreadable_stored_plans_are_ignored(plugin, monkeypatch):
    out = _published(plugin, monkeypatch)
    _live(plugin, level="debug")
    for raw in ("{not json", "[1, 2]", json.dumps({HOUSE: {"found": "loud", "set": "debug",
                                                            "until": 0}})):
        plugin.pluginPrefs["logLevelPutBack"] = raw
        plugin._check_log_level_put_back(now=time.time())
    assert out == []


# ── A second level on top of a timed one (2.23.0, audit of 2.22.0) ───────────

def _two_levels(plugin, out, second, back):
    """debug for 15 minutes, taken; then a second level, not yet answered."""
    plugin.menu_set_log_level({"bridge": HOUSE, "level": "debug", "putBack": "15"})
    _answer(plugin, out[0][1])
    plugin._bridge_info_cache[HOUSE] = {"log_level": "debug"}
    first = _plans(plugin)[HOUSE]["until"]
    plugin.menu_set_log_level({"bridge": HOUSE, "level": second, "putBack": back})
    return first


def test_a_refused_second_level_keeps_the_first_put_back(plugin, monkeypatch, logs):
    out = _published(plugin, monkeypatch)
    _live(plugin)
    first = _two_levels(plugin, out, "warning", "60")
    _answer(plugin, out[1][1], status="error", error="Invalid options")
    plan = _plans(plugin)[HOUSE]
    assert (plan["set"], plan["found"], plan["until"], plan["pending"]) == (
        "debug", "info", first, [])
    warning = logs.at("WARNING")[-1]
    assert warning.startswith(f"zigbee2mqtt on '{HOUSE}' refused to log at warning: "
                              f"Invalid options. It still logs at debug, as set before")
    assert "still puts it back to info at about " in warning
    plugin._check_log_level_put_back(now=first + 1)
    assert out[-1][1]["options"] == {"advanced": {"log_level": "info"}}
    assert len(out) == 3 and _plans(plugin) == {}


def test_a_second_level_that_never_took_is_not_blamed_on_someone_else(plugin, monkeypatch, logs):
    out = _published(plugin, monkeypatch)
    _live(plugin)
    first = _two_levels(plugin, out, "warning", "60")
    plugin._check_log_level_put_back(now=first + 1)
    assert out[-1][1]["options"] == {"advanced": {"log_level": "info"}}
    assert len(out) == 3 and _plans(plugin) == {}
    assert not any("someone changed it" in m for m in logs.event_messages)


def test_a_second_level_taken_but_never_answered_goes_back_at_its_own_time(plugin, monkeypatch):
    out = _published(plugin, monkeypatch)
    _live(plugin)
    first = _two_levels(plugin, out, "warning", "60")
    plugin._bridge_info_cache[HOUSE] = {"log_level": "warning"}
    plugin._check_log_level_put_back(now=first + 1)
    plan = _plans(plugin)[HOUSE]
    assert len(out) == 2 and plan["set"] == "warning" and plan["pending"] == []
    plugin._check_log_level_put_back(now=plan["until"] + 1)
    assert out[-1][1]["options"] == {"advanced": {"log_level": "info"}}
    assert len(out) == 3 and _plans(plugin) == {}


@pytest.mark.parametrize("second, back", [("debug", "never"), ("warning", "never"),
                                          ("info", "60")])
def test_never_or_the_level_found_ends_an_earlier_plan_once_taken(plugin, monkeypatch,
                                                                    second, back):
    out = _published(plugin, monkeypatch)
    _live(plugin)
    _two_levels(plugin, out, second, back)
    assert _plans(plugin)[HOUSE]["set"] == "debug"       # not before it is taken
    _answer(plugin, out[1][1])
    assert _plans(plugin) == {}
    plugin._bridge_info_cache[HOUSE] = {"log_level": second}
    plugin._check_log_level_put_back(now=time.time() + 10 ** 6)
    assert len(out) == 2


def test_a_refused_never_keeps_the_first_put_back(plugin, monkeypatch):
    out = _published(plugin, monkeypatch)
    _live(plugin)
    first = _two_levels(plugin, out, "warning", "never")
    _answer(plugin, out[1][1], status="error", error="Invalid options")
    plugin._check_log_level_put_back(now=first + 1)
    assert out[-1][1]["options"] == {"advanced": {"log_level": "info"}}
    assert len(out) == 3 and _plans(plugin) == {}


def test_a_never_that_took_without_an_answer_is_left_alone(plugin, monkeypatch, logs):
    out = _published(plugin, monkeypatch)
    _live(plugin)
    first = _two_levels(plugin, out, "warning", "never")
    plugin._bridge_info_cache[HOUSE] = {"log_level": "warning"}
    plugin._check_log_level_put_back(now=first + 1)
    assert len(out) == 2 and _plans(plugin) == {}
    assert logs.activity_has("which it was last asked to keep, so nothing was put back")
    assert not any("someone changed it" in m for m in logs.event_messages)


def test_a_level_asked_before_the_last_is_answered_is_refused_and_said(plugin, monkeypatch,
                                                                        logs):
    """What to put back to is read from what zigbee2mqtt last answered, so a
    second change sent before that answer could be left up for ever."""
    out = _published(plugin, monkeypatch)
    _live(plugin)
    plugin.menu_set_log_level({"bridge": HOUSE, "level": "debug", "putBack": "15"})
    before = _plans(plugin)
    plugin.menu_set_log_level({"bridge": HOUSE, "level": "warning", "putBack": "60"})
    assert len(out) == 1 and _plans(plugin) == before
    warning = logs.at("WARNING")[-1]
    assert f"zigbee2mqtt on '{HOUSE}' has not yet answered the last log level change" in warning
    assert "nothing was sent" in warning
    _answer(plugin, out[0][1])
    plugin._bridge_info_cache[HOUSE] = {"log_level": "debug"}
    plugin.menu_set_log_level({"bridge": HOUSE, "level": "warning", "putBack": "60"})
    assert len(out) == 2 and out[1][1]["options"] == {"advanced": {"log_level": "warning"}}


def test_a_never_asked_before_the_last_is_answered_is_refused_too(plugin, monkeypatch, logs):
    """The run the audit found: 'leave it there' answered, then a timed level
    sent before that answer found no plan and stayed up for ever."""
    out = _published(plugin, monkeypatch)
    _live(plugin)
    plugin.menu_set_log_level({"bridge": HOUSE, "level": "debug", "putBack": "never"})
    plugin.menu_set_log_level({"bridge": HOUSE, "level": "warning", "putBack": "15"})
    plugin.action_set_log_level(FakeAction(props={"bridge": HOUSE, "level": "error",
                                                  "putBack": "never"}))
    assert len(out) == 1 and _plans(plugin) == {}
    assert len([m for m in logs.at("WARNING") if "has not yet answered" in m]) == 2


def test_a_level_asked_while_a_put_back_is_unanswered_is_refused(plugin, monkeypatch, logs):
    out = _published(plugin, monkeypatch)
    _live(plugin)
    plugin.menu_set_log_level({"bridge": HOUSE, "level": "debug", "putBack": "15"})
    _answer(plugin, out[0][1])
    plugin._bridge_info_cache[HOUSE] = {"log_level": "debug"}
    plugin._check_log_level_put_back(now=_plans(plugin)[HOUSE]["until"] + 1)
    assert out[-1][1]["options"] == {"advanced": {"log_level": "info"}} and len(out) == 2
    plugin.menu_set_log_level({"bridge": HOUSE, "level": "warning", "putBack": "15"})
    assert len(out) == 2 and "has not yet answered" in logs.at("WARNING")[-1]
    _answer(plugin, out[1][1])
    plugin._bridge_info_cache[HOUSE] = {"log_level": "info"}
    plugin.menu_set_log_level({"bridge": HOUSE, "level": "warning", "putBack": "15"})
    assert len(out) == 3
    plan = _plans(plugin)[HOUSE]
    assert (plan["found"], plan["set"], plan["pending"]) == ("info", "warning", [])


def test_an_unanswered_level_on_one_bridge_does_not_hold_up_another(plugin, monkeypatch):
    plugin.pluginPrefs["mqtt_garage_topic_prefix"] = SECOND
    out = _published(plugin, monkeypatch)
    _live(plugin)
    _live(plugin, prefix=SECOND)
    plugin.menu_set_log_level({"bridge": HOUSE, "level": "debug", "putBack": "15"})
    plugin.menu_set_log_level({"bridge": SECOND, "level": "debug", "putBack": "15"})
    assert [t for t, _p in out] == [f"{HOUSE}/bridge/request/options",
                                    f"{SECOND}/bridge/request/options"]


def test_a_level_never_answered_does_not_block_for_ever(plugin, monkeypatch, logs):
    out = _published(plugin, monkeypatch)
    _live(plugin)
    plugin.menu_set_log_level({"bridge": HOUSE, "level": "debug", "putBack": "15"})
    for request in plugin._bridge_requests.values():
        request["sent"] = time.time() - 3600
    plugin._check_bridge_requests()
    plugin.menu_set_log_level({"bridge": HOUSE, "level": "warning", "putBack": "15"})
    assert len(out) == 2
    assert not any("has not yet answered" in m for m in logs.at("WARNING"))


def test_the_run_loop_puts_it_back(plugin, monkeypatch):
    out = _published(plugin, monkeypatch)
    _live(plugin)
    plugin.menu_set_log_level({"bridge": HOUSE, "level": "debug", "putBack": "15"})
    plugin._bridge_info_cache[HOUSE] = {"log_level": "debug"}
    plugin._drain_queue()
    assert len(out) == 1                                  # not before its time
    stored = _plans(plugin)
    stored[HOUSE]["until"] = time.time() - 1
    plugin.pluginPrefs["logLevelPutBack"] = json.dumps(stored)
    plugin._drain_queue()
    plugin._drain_queue()
    assert [p["options"] for _t, p in out[1:]] == [{"advanced": {"log_level": "info"}}]


def test_a_gone_bridges_plan_is_dropped_and_said(plugin, monkeypatch, logs):
    out = _published(plugin, monkeypatch)
    plugin.pluginPrefs["logLevelPutBack"] = json.dumps(
        {"zigbee2mqtt_gone": {"found": "info", "set": "debug", "until": 0}})
    plugin._check_log_level_put_back(now=time.time())
    assert out == [] and _plans(plugin) == {}
    assert "no longer configured" in logs.at("WARNING")[-1]


def test_two_threads_cannot_undo_each_others_plans(plugin, monkeypatch):
    """A set on one bridge whose publish lets the other bridge's put-back run
    in the middle of it (the run loop is another thread): the plan put back
    must not be stored again, and its level must go back only once."""
    plugin.pluginPrefs["mqtt_garage_topic_prefix"] = SECOND
    _live(plugin)
    _live(plugin, prefix=SECOND)
    out, held = [], []

    def publish(topic, payload):
        held.append(plugin._put_back_lock.locked())
        out.append((topic, payload))
        if topic.startswith(SECOND) and len(out) == 2:
            plugin._check_log_level_put_back(now=time.time() + 16 * 60)
        return True

    monkeypatch.setattr(plugin, "_publish", publish)
    plugin.menu_set_log_level({"bridge": HOUSE, "level": "debug", "putBack": "15"})
    plugin._bridge_info_cache[HOUSE] = {"log_level": "debug"}
    plugin.menu_set_log_level({"bridge": SECOND, "level": "debug", "putBack": "60"})
    assert list(_plans(plugin)) == [SECOND]
    plugin._check_log_level_put_back(now=time.time() + 17 * 60)
    restores = [t for t, p in out if p["options"] == {"advanced": {"log_level": "info"}}]
    assert restores == [f"{HOUSE}/bridge/request/options"]
    assert held == [False] * len(out)                     # never across a publish


@pytest.mark.parametrize("seconds", ["inf", "-inf", "1e999", "nan", "Infinity"])
def test_a_number_too_large_to_be_one_is_refused_not_raised(plugin, monkeypatch, logs, seconds):
    from z2m_bridge_commands import read_pairing_seconds
    assert read_pairing_seconds(seconds) is None
    import indigo
    ok, _v, errors = plugin.validateActionConfigUi(
        indigo.Dict({"bridge": HOUSE, "via": "coordinator", "seconds": seconds}),
        "enableZigbeePairing", 0)
    assert not ok and "seconds" in errors
    out = _published(plugin, monkeypatch)
    plugin.permit_join_enable({"bridge": HOUSE, "seconds": seconds})
    assert out == [] and "nothing was sent" in logs.at("WARNING")[0]


def test_a_change_to_the_plans_waits_for_the_one_in_hand(plugin, monkeypatch):
    """The plans are read, changed and stored under one lock, so a set on a
    menu thread waits while the run loop is in the middle of a put-back."""
    import threading
    out = _published(plugin, monkeypatch)
    _live(plugin)
    setter = threading.Thread(target=plugin.menu_set_log_level, daemon=True, args=(
        {"bridge": HOUSE, "level": "debug", "putBack": "15"},))
    with plugin._put_back_lock:
        setter.start()
        setter.join(timeout=0.3)
        assert setter.is_alive() and _plans(plugin) == {}
        assert len(out) == 1                              # sent, not yet stored
    setter.join(timeout=5)
    assert not setter.is_alive() and _plans(plugin)[HOUSE]["set"] == "debug"
