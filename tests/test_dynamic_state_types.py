#! /usr/bin/env python
# -*- coding: utf-8 -*-
# Filename:    test_dynamic_state_types.py
# Description: Dynamic-state types: _infer_state_type, _settled_token,
#              _fit_dynamic_value, _load_dynamic_types and what
#              _capture_raw_fields persists and writes. A state's type is fixed
#              when the state is first made, as Indigo fixes it: every later
#              value is fitted to that type or left out with one warning, and
#              the recorded type never drifts.
# Author:      CliveS & Claude Fable 5.2
# Date:        07-12-2026
# Version:     2.0

import json

import pytest


# ── _infer_state_type: the type for a field seen for the first time ───────────

def test_infer_bool(plugin):
    assert plugin._infer_state_type(True) == "bool"
    assert plugin._infer_state_type(False) == "bool"


def test_every_number_starts_as_real(plugin):
    """JSON has one number type: a reading that is 0 now and 0.52 a minute on
    must not be fixed as a whole number for good. bool is not a number."""
    assert plugin._infer_state_type(3) == "real"
    assert plugin._infer_state_type(0) == "real"
    assert plugin._infer_state_type(24.5) == "real"
    assert plugin._infer_state_type(-1.0) == "real"


def test_only_the_exact_words_on_and_off_make_an_on_off_state(plugin):
    assert plugin._infer_state_type("ON") == "onoff"
    assert plugin._infer_state_type("OFF") == "onoff"
    # Lower case is one value of a list (power_on_behavior: off, on, toggle,
    # previous), which an on/off state could never hold.
    assert plugin._infer_state_type("off") == "str"
    assert plugin._infer_state_type("on") == "str"
    assert plugin._infer_state_type("  On  ") == "str"


def test_infer_str(plugin):
    assert plugin._infer_state_type("previous") == "str"
    assert plugin._infer_state_type("LOCK") == "str"        # not ON/OFF
    assert plugin._infer_state_type({"a": 1}) == "str"
    assert plugin._infer_state_type([1, 2]) == "str"


# ── _fit_dynamic_value: a value made to fit the state's own type ──────────────

def test_fit_bool(plugin):
    assert plugin._fit_dynamic_value(True, "bool") == (True, False)
    assert plugin._fit_dynamic_value(0, "bool") == (False, False)
    assert plugin._fit_dynamic_value("false", "bool") == (False, False)


def test_fit_onoff_to_real_bool(plugin):
    assert plugin._fit_dynamic_value("ON", "onoff") == (True, False)
    assert plugin._fit_dynamic_value("off", "onoff") == (False, False)


@pytest.mark.parametrize("value", ["toggle", "previous", "", 5, 0.5, {"a": 1}, [1]])
def test_a_yes_or_no_state_refuses_anything_else(plugin, value):
    for token in ("bool", "onoff"):
        with pytest.raises(ValueError):
            plugin._fit_dynamic_value(value, token)


def test_fit_int(plugin):
    value, rounded = plugin._fit_dynamic_value(3, "int")
    assert value == 3 and isinstance(value, int) and rounded is False
    assert plugin._fit_dynamic_value(3.0, "int") == (3, False)
    assert plugin._fit_dynamic_value("7", "int") == (7, False)


def test_a_fraction_into_a_whole_number_state_is_rounded_and_flagged(plugin):
    value, rounded = plugin._fit_dynamic_value(0.52, "int")
    assert value == 1 and isinstance(value, int) and rounded is True


def test_fit_real(plugin):
    value, rounded = plugin._fit_dynamic_value(2, "real")
    assert value == 2.0 and isinstance(value, float) and rounded is False


@pytest.mark.parametrize("value", ["high", "", {"a": 1}, float("nan"), float("inf")])
def test_a_number_state_refuses_what_is_not_a_number(plugin, value):
    for token in ("int", "real"):
        with pytest.raises(ValueError):
            plugin._fit_dynamic_value(value, token)


def test_fit_str(plugin):
    assert plugin._fit_dynamic_value("previous", "str") == ("previous", False)
    assert plugin._fit_dynamic_value(5, "str") == ("5", False)


def test_fit_dict_to_json(plugin):
    out, _rounded = plugin._fit_dynamic_value({"a": 1}, "str")
    assert json.loads(out) == {"a": 1}


# ── _settled_token: the state's own value says what type it is ───────────────

def test_the_live_value_decides_the_type(plugin, make_device):
    dev = make_device(305, "Dev", "z2mSensor",
                      states={"a": 5, "b": 5.0, "c": "x", "d": True})
    assert plugin._settled_token(dev, "a", "real") == "int"     # Indigo kept Integer
    assert plugin._settled_token(dev, "b", "int") == "real"
    assert plugin._settled_token(dev, "c", "onoff") == "str"
    assert plugin._settled_token(dev, "d", "str") == "bool"
    # Agreement keeps the recorded token, on/off included.
    assert plugin._settled_token(dev, "d", "onoff") == "onoff"
    assert plugin._settled_token(dev, "a", "int") == "int"
    # Nothing to read: the recorded token stands, and text when there is none.
    assert plugin._settled_token(dev, "missing", "real") == "real"
    assert plugin._settled_token(dev, "missing", None) == "str"


# ── _load_dynamic_types ───────────────────────────────────────────────────────

def test_load_types_empty(plugin, make_device):
    dev = make_device(300, "Dev", "z2mSensor", pluginProps={})
    assert plugin._load_dynamic_types(dev) == {}


def test_load_types_valid(plugin, make_device):
    dev = make_device(301, "Dev", "z2mSensor",
                      pluginProps={"dynamicKeyTypes": '{"deviceTemperature":"real"}'})
    assert plugin._load_dynamic_types(dev) == {"deviceTemperature": "real"}


def test_load_types_corrupt_returns_empty(plugin, make_device):
    dev = make_device(302, "Dev", "z2mSensor",
                      pluginProps={"dynamicKeyTypes": "not json"})
    assert plugin._load_dynamic_types(dev) == {}


# ── _capture_raw_fields — type persistence + typed writes ─────────────────────

def _writes_dict(dev):
    return {k: v for (k, v, _ui) in dev.state_writes}


def _types(dev):
    return json.loads(dev.pluginProps["dynamicKeyTypes"])


def test_capture_persists_inferred_types(plugin, make_device):
    dev = make_device(310, "Dev", "z2mSensor",
                      pluginProps={"seenDynamicKeys": ""})
    # NB: payload keys must NOT be handled keys (those go to the type handler
    # and are deliberately skipped by _capture_raw_fields).
    plugin._capture_raw_fields(dev, {
        "child_lock":         True,        # bool
        "device_temperature": 24.5,        # real
        "restart_count":      3,           # a number: real
        "led_state":          "ON",        # onoff -> bool
        "power_on_behavior":  "off",       # one value of a list: text
    })
    types = _types(dev)
    assert types["childLock"]         == "bool"
    assert types["deviceTemperature"] == "real"
    assert types["restartCount"]      == "real"
    assert types["ledState"]          == "onoff"
    assert types["powerOnBehavior"]   == "str"

    w = _writes_dict(dev)
    assert w["childLock"] is True
    assert w["deviceTemperature"] == 24.5 and isinstance(w["deviceTemperature"], float)
    assert w["restartCount"] == 3.0 and isinstance(w["restartCount"], float)
    assert w["ledState"] is True            # "ON" coerced to a real bool
    assert w["powerOnBehavior"] == "off"


def test_the_dynamic_fields_of_one_message_go_in_one_write(plugin, make_device):
    """Finding 65: one server write, with clearErrorState=False on it."""
    dev = make_device(309, "Dev", "z2mSensor", pluginProps={"seenDynamicKeys": ""})
    dev.errorState = "offline"
    plugin._capture_raw_fields(dev, {"child_lock": True, "voltage": 3000,
                                     "power_on_behavior": "previous"})
    assert dev.batch_writes == [(["childLock", "voltage", "powerOnBehavior"], False)]
    assert dev.errorState == "offline", "a routine write must not clear the error"


def test_a_legacy_string_state_stays_a_string(plugin, make_device):
    """A state from before types were recorded was made as text, and Indigo
    keeps it so. Declaring it a number changed nothing on the server, and the
    number then written was refused (finding 24)."""
    dev = make_device(311, "Dev", "z2mSensor",
                      pluginProps={"seenDynamicKeys": "deviceTemperature"},
                      states={"deviceTemperature": "24.5"})
    plugin._capture_raw_fields(dev, {"device_temperature": 25.5})
    assert _types(dev)["deviceTemperature"] == "str"
    assert _writes_dict(dev)["deviceTemperature"] == "25.5"


def test_a_number_state_is_never_retyped_by_a_later_value(plugin, make_device, logs):
    dev = make_device(312, "Dev", "z2mSensor", pluginProps={"seenDynamicKeys": ""})
    plugin._capture_raw_fields(dev, {"distance": 1})        # whole first
    assert _types(dev)["distance"] == "real"
    plugin._capture_raw_fields(dev, {"distance": 1.5})      # a fraction later
    assert _types(dev)["distance"] == "real"
    assert dev.states["distance"] == 1.5
    plugin._capture_raw_fields(dev, {"distance": "far"})    # not a number
    assert _types(dev)["distance"] == "real", "the type never drifts"
    assert dev.states["distance"] == 1.5, "it keeps its last value"
    assert len([m for m in logs.at("WARNING") if "'distance'" in m]) == 1


def test_a_yes_or_no_state_keeps_its_type_and_says_so_once(plugin, make_device, logs):
    dev = make_device(313, "Dev", "z2mSensor", pluginProps={"seenDynamicKeys": ""})
    plugin._capture_raw_fields(dev, {"mode": True})        # bool first
    assert _types(dev)["mode"] == "bool"
    for _ in range(3):
        plugin._capture_raw_fields(dev, {"mode": "eco"})   # a word later
    assert _types(dev)["mode"] == "bool"
    assert dev.states["mode"] is True
    warned = [m for m in logs.at("WARNING") if "'mode'" in m]
    assert len(warned) == 1 and "true or false" in warned[0] and "'eco'" in warned[0]
    # A value that fits is still written afterwards.
    plugin._capture_raw_fields(dev, {"mode": False})
    assert dev.states["mode"] is False


def test_an_old_whole_number_state_rounds_a_fraction_and_says_so_once(
        plugin, make_device, logs):
    """Made as an Integer by an earlier version: it stays one."""
    dev = make_device(314, "Dev", "z2mSensor",
                      pluginProps={"seenDynamicKeys": "distance",
                                   "dynamicKeyTypes": '{"distance":"int"}'},
                      states={"distance": 2})
    plugin._capture_raw_fields(dev, {"distance": 2.6})
    plugin._capture_raw_fields(dev, {"distance": 3.4})
    assert dev.states["distance"] == 3 and isinstance(dev.states["distance"], int)
    assert _types(dev)["distance"] == "int"
    assert len([m for m in logs.at("WARNING") if "whole" in m]) == 1


# ── A server that behaves as Indigo was measured to ───────────────────────────

class _TypedDevice:
    """Wraps a FakeDevice with Indigo's measured rule for state types
    (12-09-2026): a state keeps the type it was made with whatever is declared
    later, and a batch carrying a value of the wrong type is dropped WHOLE,
    with no exception."""

    def __init__(self, dev, types):
        self._dev    = dev
        self._types  = dict(types)      # state id -> Python type
        self.dropped = []

    def __getattr__(self, name):
        return getattr(self._dev, name)

    def _fits(self, key, value):
        want = self._types.get(key)
        if want is None:                # a new state: made with this type
            self._types[key] = type(value)
            return True
        return type(value) is want

    def updateStatesOnServer(self, updates, clearErrorState=True):
        if not all(self._fits(u["key"], u["value"]) for u in updates):
            self.dropped.append([u["key"] for u in updates])
            return
        self._dev.updateStatesOnServer(updates, clearErrorState=clearErrorState)

    def updateStateOnServer(self, key, value, uiValue=None, clearErrorState=True, **_k):
        self.updateStatesOnServer([{"key": key, "value": value}],
                                  clearErrorState=clearErrorState)


def test_a_state_an_earlier_version_widened_is_written_as_what_it_is(
        plugin, make_device, logs):
    """The fault as it stood on real Indigo: 'distance' was made an Integer,
    a float came, the plugin recorded 'real' and wrote floats from then on,
    and the server refused every one in silence. The state's own value shows
    its type, so it is written as a whole number again and nothing is dropped."""
    inner = make_device(315, "Dev", "z2mSensor",
                        pluginProps={"seenDynamicKeys": "distance,ledState",
                                     "dynamicKeyTypes":
                                         '{"distance":"real","ledState":"str"}'},
                        states={"distance": 2, "ledState": True})
    dev = _TypedDevice(inner, {"distance": int, "ledState": bool})
    plugin._capture_raw_fields(dev, {"distance": 4.0, "led_state": "OFF"})
    assert dev.dropped == []
    assert inner.states["distance"] == 4 and inner.states["ledState"] is False
    assert _types(inner) == {"distance": "int", "ledState": "bool"}
    assert not logs.at("WARNING") and not logs.at("ERROR")
    assert logs.activity_has("distance")


def test_no_value_of_the_wrong_type_ever_reaches_the_server(plugin, make_device):
    """Drift in every direction against a server that drops the whole batch
    on one wrong type: nothing is ever dropped, and good values keep landing."""
    inner = make_device(316, "Dev", "z2mSensor", pluginProps={"seenDynamicKeys": ""})
    dev = _TypedDevice(inner, {})
    plugin._capture_raw_fields(dev, {"a": 1, "b": "ON", "c": True, "d": "off"})
    for payload in ({"a": 1.5, "b": "toggle", "c": 7, "d": "previous"},
                    {"a": "x", "b": "OFF", "c": "no idea", "d": 3},
                    {"a": 2, "b": {"k": 1}, "c": False, "d": [1, 2]}):
        plugin._capture_raw_fields(dev, payload)
    assert dev.dropped == []
    assert inner.states == {"a": 2.0, "b": False, "c": False, "d": "[1,2]"}


# ── a new field is announced to the server, and a failure undoes only itself ─

def _thing(plugin, make_device, dev_id=8950, **props):
    base = {"friendly_name": "Thing", "mqtt_prefix": "zigbee2mqtt",
            "ieee_address": f"0x00124b00dead{dev_id:04d}"}
    base.update(props)
    dev = make_device(dev_id, "Thing", "z2mRelay", pluginProps=base)
    plugin.friendly_name_map[("zigbee2mqtt", "Thing")] = dev.id
    return dev


def _say(plugin, payload):
    plugin.msg_queue.put(("zigbee2mqtt/Thing", payload, False))
    plugin._drain_queue()


def test_a_new_field_refreshes_the_devices_state_list_once(plugin, make_device,
                                                           monkeypatch):
    """P3 audit N5 (D8). Indigo refuses a write to a state the device's own
    list does not hold, so the list is refreshed before the first write of a
    new field, and not again for a field already known."""
    monkeypatch.setattr(plugin, "_check_setting_drift", lambda *a, **k: None)
    dev = _thing(plugin, make_device)
    order = []
    real_refresh = dev.stateListOrDisplayStateIdChanged
    real_write = dev.updateStatesOnServer

    def refresh():
        order.append("refresh")
        return real_refresh()

    def write(updates, clearErrorState=True):
        if any(u["key"] == "childLock" for u in updates):
            order.append("write")
        return real_write(updates, clearErrorState=clearErrorState)

    dev.stateListOrDisplayStateIdChanged = refresh
    dev.updateStatesOnServer = write
    _say(plugin, {"state": "ON", "child_lock": "LOCK"})
    assert dev.state_list_refreshes == 1
    assert order == ["refresh", "write"]
    assert dev.states["childLock"] == "LOCK"
    _say(plugin, {"state": "ON", "child_lock": "UNLOCK"})
    assert dev.state_list_refreshes == 1
    assert dev.states["childLock"] == "UNLOCK"


def test_a_failed_refresh_puts_back_only_the_two_keys_it_wrote(
        plugin, make_device, monkeypatch, logs):
    """P3 audit N5 (P4). The rollback must not write back a whole copy of the
    props as they were: a prop saved meanwhile would be undone with it."""
    monkeypatch.setattr(plugin, "_check_setting_drift", lambda *a, **k: None)
    dev = _thing(plugin, make_device, dev_id=8951, seenDynamicKeys="oldField",
                 dynamicKeyTypes='{"oldField":"str"}', keep_me="as it was")

    def refuse():
        # Another writer saves a prop, and changes one, before the failure.
        props = dict(dev.pluginProps)
        props["saved_since"] = "yes"
        props["keep_me"] = "changed since"
        dev.replacePluginPropsOnServer(props)
        raise RuntimeError("server said no")

    dev.stateListOrDisplayStateIdChanged = refuse
    _say(plugin, {"state": "ON", "child_lock": "LOCK"})
    assert logs.event_has("rolling back", level="ERROR")
    assert dev.pluginProps["seenDynamicKeys"] == "oldField"
    assert dev.pluginProps["dynamicKeyTypes"] == '{"oldField":"str"}'
    assert dev.pluginProps["saved_since"] == "yes"
    assert dev.pluginProps["keep_me"] == "changed since"
    assert "childLock" not in dev.states


def test_a_failed_first_field_leaves_no_trace_of_the_two_keys(
        plugin, make_device, monkeypatch, logs):
    monkeypatch.setattr(plugin, "_check_setting_drift", lambda *a, **k: None)
    dev = _thing(plugin, make_device, dev_id=8952)

    def refuse():
        raise RuntimeError("server said no")

    dev.stateListOrDisplayStateIdChanged = refuse
    _say(plugin, {"state": "ON", "child_lock": "LOCK"})
    assert "seenDynamicKeys" not in dev.pluginProps
    assert "dynamicKeyTypes" not in dev.pluginProps
    assert dev.pluginProps["friendly_name"] == "Thing"
