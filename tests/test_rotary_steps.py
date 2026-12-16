#! /usr/bin/env python
# -*- coding: utf-8 -*-
# Filename:    test_rotary_steps.py
# Description: v2.27.0 - a scene rotary or dial remote: which way it was
#              turned reaches the button's Button Action state and the Zigbee
#              Button Pressed trigger, and how far (step size, rate,
#              transition time) is already in the device's states when that
#              trigger's actions run.
# Author:      CliveS & Claude Opus 5.5
# Date:        16-12-2026
# Version:     1.0
"""There is no rotary remote in this house, so the fixtures are built from
zigbee2mqtt's device pages, read 16-12-2026:

* Tuya ERS-10TZBVK-AA (https://www.zigbee2mqtt.io/devices/ERS-10TZBVK-AA.html):
  action (enum: toggle, brightness_step_up, brightness_step_down,
  color_temperature_step_up, color_temperature_step_down, saturation_move,
  hue_move, hue_stop, single, double, hold, rotate_left, rotate_right),
  action_brightness_delta (-255 to 255), action_step_size (0 to 255),
  action_color_temperature_delta, action_transition_time (s), action_rate
  (0 to 255), all published and read only; battery; operation_mode (enum
  command/event, settable).
* IKEA E1744 SYMFONISK (https://www.zigbee2mqtt.io/devices/E1744.html):
  action (enum: toggle, brightness_move_up, brightness_move_down,
  brightness_stop, brightness_step_up, brightness_step_down), battery,
  identify. Its page lists no action_* readings; the move presses are tested
  with action_rate, the field zigbee-herdsman-converters' move converter adds.

zigbee2mqtt sends action_* readings only in the message of the press they
belong to. The exact payload of each press is not on the device pages, so the
combinations below are the documented fields, not a recording.
"""

from pathlib import Path
import xml.etree.ElementTree as ET

import pytest

import indigo  # stub
from indigo_stub import FakeTrigger
from z2m_constants import _BUTTON_ACTION_VALUES

PREFIX = "zigbee2mqtt"
SERVER = (Path(__file__).resolve().parent.parent / "Zigbee2MQTTBridge.indigoPlugin"
          / "Contents" / "Server Plugin")

ERS_ACTIONS = ["toggle", "brightness_step_up", "brightness_step_down",
               "color_temperature_step_up", "color_temperature_step_down",
               "saturation_move", "hue_move", "hue_stop", "single", "double", "hold",
               "rotate_left", "rotate_right"]


def _num(name, lo=None, hi=None, unit=None):
    item = {"type": "numeric", "name": name, "property": name, "access": 1}
    if lo is not None:
        item["value_min"], item["value_max"] = lo, hi
    if unit:
        item["unit"] = unit
    return item


ERS_10TZBVK_AA = [
    _num("action_brightness_delta", -255, 255),
    _num("action_step_size", 0, 255),
    _num("action_color_temperature_delta", -65535, 65535),
    _num("action_transition_time", unit="s"),
    _num("action_rate", 0, 255),
    _num("battery", 0, 100, "%"),
    {"type": "enum", "name": "operation_mode", "property": "operation_mode",
     "access": 7, "values": ["command", "event"]},
    {"type": "enum", "name": "action", "property": "action", "access": 1,
     "values": ERS_ACTIONS},
]

E1744 = [
    {"type": "enum", "name": "identify", "property": "identify", "access": 2,
     "values": ["identify"]},
    _num("battery", 0, 100, "%"),
    {"type": "enum", "name": "action", "property": "action", "access": 1,
     "values": ["toggle", "brightness_move_up", "brightness_move_down",
                "brightness_stop", "brightness_step_up", "brightness_step_down"]},
]


@pytest.fixture(autouse=True)
def _quiet(plugin, monkeypatch):
    monkeypatch.setattr(plugin, "_check_setting_drift", lambda *a, **k: None)
    monkeypatch.setattr(plugin, "_mqtt_liveness_check", lambda *a, **k: None)
    indigo.trigger.reset()


def _dial(plugin, make_device, exposes=ERS_10TZBVK_AA, name="Dial"):
    dev = make_device(2730, name, "z2mButton",
                      pluginProps={"friendly_name": name, "mqtt_prefix": PREFIX,
                                   "ieee_address": "0x00124b00deadbe90"},
                      states={"pressCount": 0, "lastAction": "other", "lastButton": 0})
    plugin.bridge_devices["0x00124b00deadbe90"] = {
        "ieee_address": "0x00124b00deadbe90", "friendly_name": name,
        "_mqtt_prefix": PREFIX, "definition": {"exposes": exposes}}
    plugin.friendly_name_map[(PREFIX, name)] = dev.id
    plugin.ieee_map["0x00124b00deadbe90"] = dev.id
    return dev


def _watch(plugin, monkeypatch, dev, action="any"):
    """A Zigbee Button Pressed trigger that notes what its actions would read."""
    seen = []
    trigger = FakeTrigger(1, "buttonPressed")
    trigger.pluginProps = {"deviceId": str(dev.id), "action": action}
    plugin.triggerStartProcessing(trigger)

    def execute(t):
        seen.append(dict(indigo.devices[dev.id].states))

    monkeypatch.setattr(indigo.trigger, "execute", execute, raising=False)
    return seen


def _turn(plugin, payload, name="Dial"):
    plugin.msg_queue.put((f"{PREFIX}/{name}", payload, False))
    plugin._drain_queue()


def test_a_rotary_is_a_button(plugin_mod):
    assert plugin_mod._detect_device_type(ERS_10TZBVK_AA, "ERS-10TZBVK-AA") == "z2mButton"
    assert plugin_mod._detect_device_type(E1744, "E1744") == "z2mButton"


@pytest.mark.parametrize("raw, token", [("rotate_left", "rotateLeft"),
                                        ("rotate_right", "rotateRight"),
                                        ("brightness_step_up", "brightnessStepUp"),
                                        ("brightness_step_down", "brightnessStepDown"),
                                        ("color_temperature_step_up",
                                         "colorTemperatureStepUp"),
                                        ("color_temperature_step_down",
                                         "colorTemperatureStepDown")])
def test_the_direction_reaches_the_button_action_state(plugin, make_device, raw, token):
    dev = _dial(plugin, make_device)
    _turn(plugin, {"action": raw})
    assert dev.states["lastAction"] == token
    assert dev.states["pressCount"] == 1


def test_every_documented_action_has_a_button_action_of_its_own():
    """None of the rotary's presses reads as 'other'."""
    import plugin as plugin_module
    tokens = {plugin_module.Plugin._normalise_action(a) for a in ERS_ACTIONS}
    assert "other" not in tokens
    tokens |= {plugin_module.Plugin._normalise_action(a)
               for a in E1744[2]["values"]}
    assert "other" not in tokens


def test_the_new_button_actions_are_declared_in_devices_xml():
    root = ET.parse(SERVER / "Devices.xml").getroot()
    button = next(d for d in root if d.get("id") == "z2mButton")
    state = next(s for s in button.iter("State") if s.get("id") == "lastAction")
    options = {o.get("value") for o in state.iter("Option")}
    assert options == set(_BUTTON_ACTION_VALUES)
    for token in ("rotateLeft", "rotateRight", "colorTemperatureStepUp",
                  "colorTemperatureStepDown", "saturationMove", "hueMove", "hueStop"):
        assert token in options


def test_the_step_is_in_place_when_the_trigger_runs(plugin, make_device, monkeypatch):
    dev = _dial(plugin, make_device)
    seen = _watch(plugin, monkeypatch, dev, action="brightness_step_up")
    _turn(plugin, {"action": "brightness_step_up", "action_step_size": 13,
                   "action_transition_time": 0.01, "battery": 80})
    assert len(seen) == 1
    assert seen[0]["lastAction"] == "brightnessStepUp"
    assert seen[0]["actionStepSize"] == 13
    assert seen[0]["actionTransitionTime"] == 0.01
    # A bigger turn: the next run of the trigger sees the bigger step.
    _turn(plugin, {"action": "brightness_step_up", "action_step_size": 51,
                   "action_transition_time": 0.02})
    assert seen[1]["actionStepSize"] == 51


def test_the_step_is_written_before_the_button_action(plugin, make_device):
    """A Device State Changed trigger on Button Action runs when that state
    is written, so the step must already be there."""
    dev = _dial(plugin, make_device)
    _turn(plugin, {"action": "brightness_step_down", "action_step_size": 26})
    keys = [w[0] for w in dev.state_writes]
    assert keys.index("actionStepSize") < keys.index("lastAction")


def test_the_rate_of_a_move_is_in_place_too(plugin, make_device, monkeypatch):
    dev = _dial(plugin, make_device, exposes=E1744)
    seen = _watch(plugin, monkeypatch, dev)
    _turn(plugin, {"action": "brightness_move_up", "action_rate": 195})
    assert seen[0]["lastAction"] == "brightnessMoveUp"
    assert seen[0]["actionRate"] == 195
    _turn(plugin, {"action": "brightness_stop"})
    assert seen[1]["lastAction"] == "brightnessStop"


def test_a_turn_runs_only_the_trigger_for_its_own_direction(plugin, make_device, monkeypatch):
    dev = _dial(plugin, make_device)
    left = _watch(plugin, monkeypatch, dev, action="rotate_left")
    _turn(plugin, {"action": "rotate_right"})
    assert left == []
    _turn(plugin, {"action": "rotate_left"})
    assert len(left) == 1 and left[0]["lastAction"] == "rotateLeft"


def test_a_replayed_turn_counts_no_press_and_runs_nothing(plugin, make_device, monkeypatch):
    """A retained turn is not a press. Its step is still kept as a reading,
    written after everything else, as 2.26.0 wrote every extra field."""
    dev = _dial(plugin, make_device)
    seen = _watch(plugin, monkeypatch, dev)
    plugin.msg_queue.put((f"{PREFIX}/Dial", {"action": "rotate_left",
                                             "action_step_size": 9}, True))
    plugin._drain_queue()
    assert seen == []
    assert dev.states["pressCount"] == 0
    assert dev.states["lastAction"] == "other"
    assert dev.states["actionStepSize"] == 9


def _writes(dev):
    return [w[0] for w in dev.state_writes]


def test_an_occupancy_sensor_sending_an_action_keeps_the_2_26_0_order(plugin, make_device):
    """An FP1-style message: the extra fields, action_* or not, still come
    after the sensor's own presence and on/off writes."""
    dev = make_device(2731, "Hall FP1", "z2mOccupancySensor",
                      pluginProps={"friendly_name": "Hall FP1", "mqtt_prefix": PREFIX})
    plugin.friendly_name_map[(PREFIX, "Hall FP1")] = dev.id
    _turn(plugin, {"presence": True, "presence_event": "enter",
                   "action": "region_1_enter"}, name="Hall FP1")
    keys = _writes(dev)
    own = [k for k in ("presence", "motion", "onOffState") if k in keys]
    assert own, keys
    for extra in ("presenceEvent", "action"):
        assert extra in keys
        assert keys.index(extra) > max(keys.index(k) for k in own), keys


def test_a_relay_sending_an_action_keeps_the_2_26_0_order(plugin, make_device):
    dev = make_device(2732, "Hall Switch", "z2mRelay",
                      pluginProps={"friendly_name": "Hall Switch", "mqtt_prefix": PREFIX})
    plugin.friendly_name_map[(PREFIX, "Hall Switch")] = dev.id
    _turn(plugin, {"state": "ON", "action": "scene_1", "action_group": 5},
          name="Hall Switch")
    keys = _writes(dev)
    assert keys.index("action") > keys.index("onOffState"), keys
    # A wall switch's scene press runs Button Pressed too, so its own
    # action_* readings come first, like a dial's, and only those.
    assert keys.index("actionGroup") < keys.index("onOffState"), keys
    assert keys.count("actionGroup") == 1 and keys.count("action") == 1


def test_only_the_action_readings_come_early_on_a_button(plugin, make_device):
    dev = _dial(plugin, make_device)
    _turn(plugin, {"action": "brightness_step_up", "action_step_size": 13,
                   "operation_mode": "command"})
    keys = _writes(dev)
    assert keys.index("actionStepSize") < keys.index("lastAction")
    assert keys.index("operationMode") > keys.index("lastAction")


@pytest.mark.parametrize("retained", [False, True])
def test_each_field_is_written_once_per_message(plugin, make_device, retained):
    dev = _dial(plugin, make_device)
    plugin.msg_queue.put((f"{PREFIX}/Dial",
                          {"action": "brightness_step_up", "action_step_size": 13,
                           "action_transition_time": 0.01, "action_rate": 40,
                           "operation_mode": "event", "battery": 80}, retained))
    plugin._drain_queue()
    keys = _writes(dev)
    for key in ("actionStepSize", "actionTransitionTime", "actionRate",
                "operationMode"):
        assert keys.count(key) == 1, (key, keys)


def test_an_existing_button_is_given_the_new_actions_at_its_next_start(plugin, make_device,
                                                                      monkeypatch, logs):
    """Indigo keeps each device's own list of options and refuses a value it
    does not hold, so a button made before 2.27.0 needs its list refreshed."""
    dev = _dial(plugin, make_device)
    for token in _BUTTON_ACTION_VALUES - {"rotateLeft"}:
        dev.states[f"lastAction.{token}"] = False
    monkeypatch.setattr(plugin, "_schedule_state_request", lambda *a, **k: None)
    plugin.deviceStartComm(dev)
    assert logs.event_has("refreshed its list of button actions")
    assert logs.event_has("lastAction.rotateLeft")
