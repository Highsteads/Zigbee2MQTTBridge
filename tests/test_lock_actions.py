#! /usr/bin/env python
# -*- coding: utf-8 -*-
# Filename:    test_lock_actions.py
# Description: A Zigbee door lock answers Indigo's own Lock and Unlock (deep
#              review 07-12-2026, findings 19, 23 and 41). Indigo refuses
#              indigo.device.lock() and unlock() on a relay without the
#              pluginProp IsLockSubType, and the plugin used to drop
#              kDeviceAction.Lock and Unlock with a warning. There is no
#              Zigbee lock in this house, so these tests are the only proof:
#              every one drives the real dispatch, actionControlDevice.
# Author:      CliveS & Claude Opus 5.5
# Date:        07-12-2026

import indigo  # stub

LOCK_IEEE = "0x00124b00deadbe01"

# zigbee-herdsman-converters' e.lock(): a "lock" entry whose binary state
# feature carries the words the lock itself uses.
EXPOSES_LOCK = [
    {"type": "lock", "features": [
        {"name": "state", "property": "state", "type": "binary", "access": 7,
         "value_on": "LOCK", "value_off": "UNLOCK"},
        {"name": "lock_state", "property": "lock_state", "type": "enum", "access": 5,
         "values": ["not_fully_locked", "locked", "unlocked"]},
    ]},
    {"name": "battery", "property": "battery", "type": "numeric", "access": 5},
    {"name": "linkquality", "property": "linkquality", "type": "numeric", "access": 1},
]


def _lock(plugin, make_device, exposes=EXPOSES_LOCK, dev_id=4101, **props):
    pluginProps = {"friendly_name": "Front Door Lock", "ieee_address": LOCK_IEEE}
    pluginProps.update(props)
    dev = make_device(dev_id, "Front Door Lock", "z2mLock", pluginProps=pluginProps,
                      states={"onOffState": False})
    if exposes is not None:
        plugin.bridge_devices[LOCK_IEEE] = {
            "ieee_address": LOCK_IEEE, "friendly_name": "Front Door Lock",
            "definition": {"exposes": exposes}}
    return dev


def _recorder(plugin, ok=True):
    sent = []

    def fake_publish(topic, payload):
        sent.append((topic, payload))
        return ok

    plugin._publish = fake_publish
    return sent


# ── the prop Indigo needs ────────────────────────────────────────────────────

def test_a_new_lock_is_made_with_indigo_lock_controls(plugin):
    props = plugin._build_plugin_props(
        "z2mLock", {"friendly_name": "Front Door Lock", "ieee_address": LOCK_IEEE},
        {"vendor": "Example", "model": "LOCK-1"}, EXPOSES_LOCK)
    assert props["IsLockSubType"] is True


def test_an_existing_lock_gets_lock_controls_once_at_start(plugin, make_device,
                                                           monkeypatch):
    monkeypatch.setattr(plugin, "_schedule_state_request", lambda *a, **k: None)
    dev = _lock(plugin, make_device)
    assert "IsLockSubType" not in dev.pluginProps
    writes = []
    real = dev.replacePluginPropsOnServer

    def counting(new_props):
        writes.append(dict(new_props))
        real(new_props)

    dev.replacePluginPropsOnServer = counting
    plugin.deviceStartComm(dev)
    assert dev.pluginProps["IsLockSubType"] is True
    assert dev.pluginProps["friendly_name"] == "Front Door Lock"   # nothing else lost
    first = len(writes)
    assert first >= 1
    plugin.deviceStartComm(dev)
    assert len(writes) == first   # already there: not written again


def test_adding_the_lock_prop_does_not_restart_the_device(plugin, make_device):
    """Design point 27: only a change of name, IEEE address or prefix cycles a
    device's communication."""
    old = _lock(plugin, make_device)
    new = _lock(plugin, make_device, dev_id=4102, IsLockSubType=True)
    assert plugin.didDeviceCommPropertyChange(old, new) is False


def test_other_device_types_get_no_lock_prop(plugin, make_device, monkeypatch):
    monkeypatch.setattr(plugin, "_schedule_state_request", lambda *a, **k: None)
    dev = make_device(4103, "Hall Plug", "z2mRelay",
                      pluginProps={"friendly_name": "Hall Plug"})
    plugin.deviceStartComm(dev)
    assert "IsLockSubType" not in dev.pluginProps


# ── Lock and Unlock reach the lock ───────────────────────────────────────────

def test_lock_action_locks(plugin, make_device, make_action, logs):
    sent = _recorder(plugin)
    dev = _lock(plugin, make_device)
    plugin.actionControlDevice(make_action(deviceAction=indigo.kDeviceAction.Lock), dev)
    assert sent == [("zigbee2mqtt/Front Door Lock/set", {"state": "LOCK"})]
    assert logs.activity_has('sent "Front Door Lock" lock')
    assert logs.at("WARNING") == [] and logs.at("ERROR") == []


def test_unlock_action_unlocks(plugin, make_device, make_action, logs):
    sent = _recorder(plugin)
    dev = _lock(plugin, make_device)
    plugin.actionControlDevice(make_action(deviceAction=indigo.kDeviceAction.Unlock), dev)
    assert sent == [("zigbee2mqtt/Front Door Lock/set", {"state": "UNLOCK"})]
    assert logs.activity_has('sent "Front Door Lock" unlock')
    assert logs.at("WARNING") == [] and logs.at("ERROR") == []


def test_turn_on_and_off_still_lock_and_unlock(plugin, make_device, make_action):
    sent = _recorder(plugin)
    dev = _lock(plugin, make_device)
    plugin.actionControlDevice(make_action(deviceAction=indigo.kDeviceAction.TurnOn), dev)
    plugin.actionControlDevice(make_action(deviceAction=indigo.kDeviceAction.TurnOff), dev)
    assert [p for _, p in sent] == [{"state": "LOCK"}, {"state": "UNLOCK"}]


def test_the_words_sent_are_the_locks_own(plugin, make_device, make_action):
    """The payload comes from the lock's expose, not a fixed guess."""
    exposes = [{"type": "lock", "features": [
        {"name": "state", "property": "state", "type": "binary", "access": 7,
         "value_on": "lock", "value_off": "unlock"}]}]
    sent = _recorder(plugin)
    dev = _lock(plugin, make_device, exposes=exposes)
    plugin.actionControlDevice(make_action(deviceAction=indigo.kDeviceAction.Lock), dev)
    plugin.actionControlDevice(make_action(deviceAction=indigo.kDeviceAction.Unlock), dev)
    assert [p for _, p in sent] == [{"state": "lock"}, {"state": "unlock"}]


def test_a_lock_on_an_endpoint_uses_that_endpoints_key(plugin, make_device, make_action):
    exposes = [{"type": "lock", "endpoint": "left", "features": [
        {"name": "state", "property": "state_left", "type": "binary", "access": 7,
         "value_on": "LOCK", "value_off": "UNLOCK"}]}]
    sent = _recorder(plugin)
    dev = _lock(plugin, make_device, exposes=exposes)
    plugin.actionControlDevice(make_action(deviceAction=indigo.kDeviceAction.Lock), dev)
    assert sent == [("zigbee2mqtt/Front Door Lock/set", {"state_left": "LOCK"})]


def test_before_the_device_list_arrives_the_usual_words_are_sent(plugin, make_device,
                                                                 make_action):
    sent = _recorder(plugin)
    dev = _lock(plugin, make_device, exposes=None)
    plugin.actionControlDevice(make_action(deviceAction=indigo.kDeviceAction.Lock), dev)
    plugin.actionControlDevice(make_action(deviceAction=indigo.kDeviceAction.Unlock), dev)
    assert [p for _, p in sent] == [{"state": "LOCK"}, {"state": "UNLOCK"}]


def test_toggle_works_from_the_locks_state(plugin, make_device, make_action):
    sent = _recorder(plugin)
    dev = _lock(plugin, make_device)
    dev.onState = True          # locked
    plugin.actionControlDevice(make_action(deviceAction=indigo.kDeviceAction.Toggle), dev)
    dev.onState = False         # unlocked
    plugin.actionControlDevice(make_action(deviceAction=indigo.kDeviceAction.Toggle), dev)
    assert [p for _, p in sent] == [{"state": "UNLOCK"}, {"state": "LOCK"}]


def test_a_lock_command_not_handed_over_is_an_error_naming_the_lock(plugin, make_device,
                                                                    make_action, logs):
    _recorder(plugin, ok=False)
    dev = _lock(plugin, make_device)
    plugin.actionControlDevice(make_action(deviceAction=indigo.kDeviceAction.Lock), dev)
    errors = logs.at("ERROR")
    assert len(errors) == 1 and '"Front Door Lock" lock' in errors[0]
    assert not logs.activity_has('sent "Front Door Lock"')


def test_a_lock_goes_to_its_own_bridge(plugin, make_device, make_action):
    sent = _recorder(plugin)
    dev = _lock(plugin, make_device, mqtt_prefix="zigbee2mqtt_garage")
    plugin.actionControlDevice(make_action(deviceAction=indigo.kDeviceAction.Lock), dev)
    assert sent[0][0] == "zigbee2mqtt_garage/Front Door Lock/set"
