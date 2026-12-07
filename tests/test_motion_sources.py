#! /usr/bin/env python
# -*- coding: utf-8 -*-
# Filename:    test_motion_sources.py
# Description: A motion sensor's on/off state is the OR of every way the
#              device reports motion. A source was only ever set, never
#              dropped, so one that stopped arriving while it read true held
#              the room "Detected" for ever, restarts included (a PIR swapped
#              for a radar under the same name, a converter renaming a
#              reading). A source is now dropped, but only on evidence: the
#              device's own list of readings no longer has it. Absence from
#              one message proves nothing. Also: `pir` is shown as a state.
# Author:      CliveS & Claude Fable 5.2
# Date:        07-12-2026

import pytest

HOUSE = "zigbee2mqtt"
IEEE  = "0x00124b00dead8601"


def _binary(name):
    return {"name": name, "property": name, "type": "binary", "access": 1}


@pytest.fixture(autouse=True)
def _quiet(plugin, monkeypatch):
    monkeypatch.setattr(plugin, "_check_setting_drift", lambda *a, **k: None)
    monkeypatch.setattr(plugin, "_mqtt_liveness_check", lambda *a, **k: None)


def _sensor(plugin, make_device, type_id="z2mOccupancySensor", states=None,
            exposes=None, **entry):
    dev = make_device(8601, "Room", type_id,
                      pluginProps={"friendly_name": "Room", "mqtt_prefix": HOUSE,
                                   "ieee_address": IEEE},
                      states=dict(states or {}))
    plugin.friendly_name_map[(HOUSE, "Room")] = dev.id
    if exposes is not None:
        record = {"ieee_address": IEEE, "friendly_name": "Room", "_mqtt_prefix": HOUSE,
                  "interview_completed": True,
                  "definition": {"model": "M1", "exposes": exposes}}
        record.update(entry)
        plugin.bridge_devices[IEEE] = record
        plugin._device_baseline.add(HOUSE)
    return dev


def _send(plugin, payload):
    plugin.msg_queue.put((f"{HOUSE}/Room", payload, False))
    plugin._drain_queue()


def test_a_source_the_device_no_longer_has_stops_holding_the_room(
        plugin, make_device, logs):
    """Occupancy was true when the PIR was swapped for a radar that reports
    presence only."""
    dev = _sensor(plugin, make_device, states={"occupancy": True, "onOffState": True},
                  exposes=[_binary("presence")])
    _send(plugin, {"presence": False})
    assert dev.states["onOffState"] is False
    assert dev.states["occupancy"] is False, "so a restart does not bring it back"
    assert "occupancy" not in plugin._motion_states[dev.id]
    assert logs.activity_has("no longer reports")
    assert not [m for m in logs.at("WARNING") + logs.at("INFO")
                if "no longer reports" in m], "routine: the activity log only"


def test_it_stays_dropped_after_a_restart(plugin, make_device):
    dev = _sensor(plugin, make_device, states={"occupancy": True, "onOffState": True},
                  exposes=[_binary("presence")])
    _send(plugin, {"presence": False})
    plugin._motion_states.clear()                  # what a plugin restart does
    _send(plugin, {"presence": False})
    assert dev.states["onOffState"] is False


def test_the_generic_sensor_drops_it_too(plugin, make_device):
    dev = _sensor(plugin, make_device, type_id="z2mSensor",
                  exposes=[_binary("presence")])
    plugin._motion_states[dev.id] = {"occupancy": True}
    _send(plugin, {"presence": False})
    assert dev.states["motion"] is False and dev.states["onOffState"] is False


# ── never on absence alone ───────────────────────────────────────────────────

def test_a_source_the_device_still_lists_is_kept_when_one_message_omits_it(
        plugin, make_device):
    """The FP300 shape: radar and PIR report separately. Dropping on absence
    would clear a room with someone still in it."""
    dev = _sensor(plugin, make_device, exposes=[_binary("presence"), _binary("occupancy")])
    _send(plugin, {"occupancy": True})
    _send(plugin, {"presence": False})
    assert dev.states["onOffState"] is True
    assert plugin._motion_states[dev.id] == {"occupancy": True, "presence": False}


def test_with_no_device_list_nothing_is_dropped(plugin, make_device):
    dev = _sensor(plugin, make_device, states={"occupancy": True, "onOffState": True})
    _send(plugin, {"presence": False})
    assert dev.states["onOffState"] is True


def test_an_unfinished_interview_is_not_evidence(plugin, make_device):
    dev = _sensor(plugin, make_device, states={"occupancy": True, "onOffState": True},
                  exposes=[_binary("presence")], interview_completed=False)
    _send(plugin, {"presence": False})
    assert dev.states["onOffState"] is True


def test_a_list_with_no_exposes_is_not_evidence(plugin, make_device):
    dev = _sensor(plugin, make_device, states={"occupancy": True, "onOffState": True},
                  exposes=[])
    _send(plugin, {"presence": False})
    assert dev.states["onOffState"] is True


def test_the_other_bridges_record_of_the_same_address_is_not_evidence(
        plugin, make_device):
    dev = _sensor(plugin, make_device, states={"occupancy": True, "onOffState": True},
                  exposes=[_binary("presence")], _mqtt_prefix="zigbee2mqtt_garage")
    _send(plugin, {"presence": False})
    assert dev.states["onOffState"] is True


def test_a_message_with_no_motion_reading_drops_nothing(plugin, make_device):
    dev = _sensor(plugin, make_device, states={"occupancy": True, "onOffState": True},
                  exposes=[_binary("presence")])
    _send(plugin, {"battery": 80, "linkquality": 60})
    assert dev.states["onOffState"] is True and dev.states["occupancy"] is True


# ── finding 151: pir is shown ────────────────────────────────────────────────

def test_pir_is_shown_as_a_state_and_still_counts_as_motion(plugin, make_device):
    dev = _sensor(plugin, make_device)
    _send(plugin, {"pir": True, "presence": False})
    assert dev.states["pir"] is True
    assert dev.states["onOffState"] is True
    _send(plugin, {"pir": False})
    assert dev.states["pir"] is False and dev.states["onOffState"] is False
