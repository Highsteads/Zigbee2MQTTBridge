#! /usr/bin/env python
# -*- coding: utf-8 -*-
# Filename:    test_more_networks_and_names.py
# Description: More than two zigbee2mqtt networks, each with a name. One
#              helper gives the ordered list of (topic prefix, name) and every
#              reader of the two old settings goes through it. A two-prefix
#              install must listen, route and subscribe exactly as before,
#              with no Configure save and after a save that changes nothing.
#              Further prefixes come from one list field, checked strictly in
#              the Configure window and read leniently by the running plugin.
#              A name is shown in menus and log lines in place of the topic.
#              MQTT reconnects only when the SET of prefixes changed.
# Author:      CliveS & Claude Fable 5.2
# Date:        08-12-2026
# Version:     1.0
"""Every prefix here is made up. Nothing is sent: the paho client is a fake
that records what was subscribed to."""

import xml.etree.ElementTree as ET

import pytest

import indigo  # stub
import z2m_bridge_list
from conftest import RC_OK, SERVER_DIR

MAIN   = "zigbee2mqtt"
SECOND = "zigbee2mqtt_garage"
THIRD  = "zigbee2mqtt_3"
FOURTH = "site/zigbee2mqtt_4"

# What a two-prefix install's prefs hold today: neither new key is there.
TWO = {"mqtt_broker": "192.168.1.10", "mqtt_port": "1883", "mqtt_username": "",
       "mqtt_password": "", "mqtt_topic_prefix": MAIN,
       "mqtt_garage_topic_prefix": SECOND, "backupFolder": "", "backupKeep": "10",
       "mqtt_silence_limit": "300", "markDevicesWhenBridgeDown": True,
       "logActivityToEventLog": False, "showDebugInfo": False}
# What the Configure window sends back for it when nothing is touched: the
# same values, and the three new fields at their empty defaults.
NEW_FIELDS = {"mqtt_more_topic_prefixes": "", "mqtt_topic_prefix_name": "",
              "mqtt_second_topic_prefix_name": ""}


def _values(**changes):
    """The Configure window's values for a two-prefix install, with changes."""
    values = dict(TWO, **NEW_FIELDS)
    values.update(changes)
    return values


class _Client:
    def __init__(self):
        self.topics = []

    def subscribe(self, topic, qos=0):
        self.topics.append(topic)
        return (0, len(self.topics))


def _plugin(plugin_mod, **prefs):
    return plugin_mod.Plugin("com.clives.indigoplugin.z2mbridge",
                             "Zigbee2MQTT Bridge", "test", dict(prefs))


def _subscriptions(plugin, monkeypatch, mqtt_mod, secrets_mod):
    """Start MQTT as the plugin does and let the broker accept the login:
    the topics the plugin then subscribes to, in order."""
    built = []

    class _Built(_Client):
        def username_pw_set(self, *a):
            pass

        def reconnect_delay_set(self, **k):
            pass

        def connect_async(self, *a, **k):
            pass

        def loop_start(self):
            pass

        def loop_stop(self, *a, **k):
            pass

        def disconnect(self, *a, **k):
            pass

    class _Paho:
        class CallbackAPIVersion:
            VERSION2 = 2

        @staticmethod
        def Client(*a, **k):
            built.append(_Built())
            return built[-1]

    monkeypatch.setattr(mqtt_mod, "mqtt", _Paho)
    monkeypatch.setattr(secrets_mod, "MQTT_BROKER", "192.168.1.10")
    monkeypatch.setattr(secrets_mod, "MQTT_PORT", "1883")
    monkeypatch.setattr(secrets_mod, "MQTT_USERNAME", "")
    monkeypatch.setattr(secrets_mod, "MQTT_PASSWORD", "")
    plugin._start_mqtt()
    client = built[-1]
    plugin._on_mqtt_connect(client, None, None, RC_OK, None)
    return client.topics


@pytest.fixture
def mqtt_mod():
    import z2m_mqtt
    return z2m_mqtt


def _routed(plugin, monkeypatch, topic):
    """Which prefix and name the router gives a device message on a topic."""
    calls = []
    monkeypatch.setattr(plugin, "_process_device_state",
                        lambda fname, payload, prefix=None: calls.append((prefix, fname)))
    plugin._process_message(topic, {"state": "ON"})
    return calls


def _save(plugin, monkeypatch, before, **changes):
    """Open Configure on `before`, change some fields, press Save, as Indigo
    does it: validate, store the new values, then closed. Returns how many
    times MQTT was rebuilt."""
    rebuilds = []
    monkeypatch.setattr(plugin, "_rebuild_mqtt", lambda *a, **k: rebuilds.append(1))
    plugin.pluginPrefs = indigo.Dict(before)
    values = dict(before, **NEW_FIELDS)
    values.update(changes)
    ok, _values, errors = plugin.validatePrefsConfigUi(values)
    assert ok, dict(errors)
    plugin.pluginPrefs.update(values)
    plugin.closedPrefsConfigUi(values, False)
    return len(rebuilds)


# ── A two-prefix install is exactly as it was ───────────────────────────────

def test_two_prefixes_never_saved_give_the_list_they_always_gave(plugin_mod):
    plugin = _plugin(plugin_mod, **TWO)
    assert plugin._bridge_list() == [(MAIN, MAIN), (SECOND, SECOND)]
    assert plugin._bridge_prefixes() == [MAIN, SECOND]
    assert plugin._topic_prefix() == MAIN and plugin._garage_prefix() == SECOND
    assert plugin._configured_prefixes() == {MAIN, SECOND}


def test_two_prefixes_subscribe_and_route_as_before(plugin_mod, monkeypatch,
                                                    mqtt_mod, secrets_mod):
    plugin = _plugin(plugin_mod, **TWO)
    assert _subscriptions(plugin, monkeypatch, mqtt_mod, secrets_mod) == [
        f"{MAIN}/#", f"{SECOND}/#"]
    assert _routed(plugin, monkeypatch, f"{MAIN}/Lamp") == [(MAIN, "Lamp")]
    assert _routed(plugin, monkeypatch, f"{SECOND}/Door") == [(SECOND, "Door")]
    assert _routed(plugin, monkeypatch, f"{THIRD}/Lamp") == []


def test_a_save_with_nothing_changed_leaves_the_two_prefixes_as_they_were(
        plugin_mod, monkeypatch, mqtt_mod, secrets_mod, make_device):
    plugin = _plugin(plugin_mod, **TWO)
    dev = make_device(31, "Side Door", "z2mContactSensor", pluginProps={
        "friendly_name": "Door", "mqtt_prefix": SECOND,
        "ieee_address": "0x00124b00deadbe01"})
    plugin.deviceStartComm(dev)
    before = (plugin._bridge_list(), dict(plugin.friendly_name_map))

    # As it always has, a Save that changed nothing reconnects once.
    assert _save(plugin, monkeypatch, TWO) == 1

    # The stored prefs: the two old keys untouched, the three new ones empty.
    assert plugin.pluginPrefs["mqtt_topic_prefix"] == MAIN
    assert plugin.pluginPrefs["mqtt_garage_topic_prefix"] == SECOND
    for key in NEW_FIELDS:
        assert plugin.pluginPrefs[key] == ""
    assert (plugin._bridge_list(), dict(plugin.friendly_name_map)) == before
    assert plugin.friendly_name_map[(SECOND, "Door")] == dev.id
    monkeypatch.undo()
    assert _subscriptions(plugin, monkeypatch, mqtt_mod, secrets_mod) == [
        f"{MAIN}/#", f"{SECOND}/#"]
    assert _routed(plugin, monkeypatch, f"{SECOND}/Door") == [(SECOND, "Door")]


def test_the_new_fields_default_to_empty(plugin_mod):
    for key in NEW_FIELDS:
        assert plugin_mod.CONFIG_DEFAULTS[key] == ""
    root = ET.parse(SERVER_DIR / "PluginConfig.xml").getroot()
    ids = [f.get("id") for f in root.iter("Field")]
    # The two old fields are still there under their old ids.
    assert "mqtt_topic_prefix" in ids and "mqtt_garage_topic_prefix" in ids


def test_one_prefix_alone_is_one_network(plugin):
    assert plugin._bridge_list() == [(MAIN, MAIN)]


# ── Three and four networks ─────────────────────────────────────────────────

def _four(plugin_mod, **more):
    prefs = dict(TWO, mqtt_more_topic_prefixes=f"{THIRD} = Workshop, {FOURTH}")
    prefs.update(more)
    return _plugin(plugin_mod, **prefs)


def test_three_prefixes_are_listed_subscribed_and_routed(
        plugin_mod, monkeypatch, mqtt_mod, secrets_mod):
    plugin = _plugin(plugin_mod, **dict(TWO, mqtt_more_topic_prefixes=THIRD))
    assert plugin._bridge_prefixes() == [MAIN, SECOND, THIRD]
    assert _subscriptions(plugin, monkeypatch, mqtt_mod, secrets_mod) == [
        f"{MAIN}/#", f"{SECOND}/#", f"{THIRD}/#"]
    assert _routed(plugin, monkeypatch, f"{THIRD}/Lamp") == [(THIRD, "Lamp")]


def test_four_prefixes_are_listed_subscribed_and_routed(
        plugin_mod, monkeypatch, mqtt_mod, secrets_mod):
    plugin = _four(plugin_mod)
    assert plugin._bridge_list() == [(MAIN, MAIN), (SECOND, SECOND),
                                     (THIRD, "Workshop"), (FOURTH, FOURTH)]
    assert _subscriptions(plugin, monkeypatch, mqtt_mod, secrets_mod) == [
        f"{MAIN}/#", f"{SECOND}/#", f"{THIRD}/#", f"{FOURTH}/#"]
    assert _routed(plugin, monkeypatch, f"{THIRD}/Lamp") == [(THIRD, "Lamp")]
    # A prefix of two levels, and a friendly name with a slash in it.
    assert _routed(plugin, monkeypatch, f"{FOURTH}/Hall/Lamp") == [(FOURTH, "Hall/Lamp")]
    assert _routed(plugin, monkeypatch, "site/other/Lamp") == []
    assert plugin._configured_prefixes() == {MAIN, SECOND, THIRD, FOURTH}


def test_a_device_on_the_fourth_network_is_reached_by_its_prefix_and_name(
        plugin_mod, make_device, monkeypatch):
    plugin = _four(plugin_mod)
    dev = make_device(41, "Shed Lamp", "z2mLight", pluginProps={
        "friendly_name": "Lamp", "mqtt_prefix": FOURTH,
        "ieee_address": "0x00124b00deadbe02"})
    plugin.deviceStartComm(dev)
    assert plugin.friendly_name_map[(FOURTH, "Lamp")] == dev.id
    assert (MAIN, "Lamp") not in plugin.friendly_name_map


def test_every_network_gets_its_bridge_device_from_the_same_menu_item(
        plugin_mod, logs):
    plugin = _four(plugin_mod)
    plugin.create_coordinator_devices()
    made = {d.pluginProps["mqtt_prefix"]: d.name
            for d in indigo.devices.iter(plugin.pluginId)
            if d.deviceTypeId == "z2mCoordinator"}
    # Named for the topic, never the network's name, as before.
    assert made == {p: f"Z2M Bridge ({p})" for p in (MAIN, SECOND, THIRD, FOURTH)}
    for dev in list(indigo.devices.iter(plugin.pluginId)):
        plugin.deviceStartComm(dev)
    assert set(plugin.coordinator_map) == {MAIN, SECOND, THIRD, FOURTH}
    plugin.create_coordinator_devices()
    assert logs.event_has("0 created, 4 already existed")
    for dev in list(indigo.devices.iter(plugin.pluginId)):
        indigo.devices._by_id.pop(dev.id, None)


def test_taking_a_prefix_out_never_deletes_a_device(plugin_mod, monkeypatch,
                                                    make_device):
    plugin = _plugin(plugin_mod)
    three = dict(TWO, mqtt_more_topic_prefixes=THIRD, mqtt_topic_prefix_name="",
                 mqtt_second_topic_prefix_name="")
    dev = make_device(51, "Barn Plug", "z2mOutlet", pluginProps={
        "friendly_name": "Plug", "mqtt_prefix": THIRD,
        "ieee_address": "0x00124b00deadbe03"})
    deleted = []
    monkeypatch.setattr(indigo.device, "delete", lambda d: deleted.append(d))
    plugin.pluginPrefs = indigo.Dict(three)
    plugin.deviceStartComm(dev)
    assert _save(plugin, monkeypatch, three, mqtt_more_topic_prefixes="") == 1
    assert deleted == [] and dev.id in indigo.devices
    assert plugin._bridge_prefixes() == [MAIN, SECOND]
    assert _routed(plugin, monkeypatch, f"{THIRD}/Plug") == []


def test_eight_networks_is_the_most(plugin_mod):
    six = ", ".join(f"net_{n}" for n in range(3, 9))
    plugin = _plugin(plugin_mod, **dict(TWO, mqtt_more_topic_prefixes=six))
    assert len(plugin._bridge_prefixes()) == z2m_bridge_list.MAX_BRIDGES == 8
    assert plugin.validatePrefsConfigUi(dict(TWO, mqtt_more_topic_prefixes=six))[0]
    nine = six + ", net_9"
    ok, _values, errors = plugin.validatePrefsConfigUi(
        dict(TWO, mqtt_more_topic_prefixes=nine))
    assert not ok
    assert errors["mqtt_more_topic_prefixes"] == (
        "That is more than 8 zigbee2mqtt networks in all, which is the most "
        "the plugin listens to.")


def test_a_list_put_in_the_prefs_by_hand_is_held_to_eight_too(plugin_mod, logs):
    """The Configure window refuses a ninth. Prefs written some other way
    are not trusted to have been through it."""
    eight = ", ".join(f"net_{n}" for n in range(3, 11))
    plugin = _plugin(plugin_mod, **dict(TWO, mqtt_more_topic_prefixes=eight))
    assert plugin._bridge_prefixes() == [MAIN, SECOND] + [f"net_{n}" for n in range(3, 9)]
    assert len(logs.at("WARNING")) == 1
    assert "net_9" in logs.at("WARNING")[0] and "net_10" in logs.at("WARNING")[0]


def test_a_message_goes_to_the_longest_prefix_that_fits(plugin_mod, monkeypatch):
    """The window refuses one prefix inside another. Prefs saved before
    that check, or written by hand, can still hold such a pair, and the
    inner network's messages must not be read as the outer one's."""
    plugin = _plugin(plugin_mod, **dict(TWO, mqtt_garage_topic_prefix=f"{MAIN}/annex"))
    assert _routed(plugin, monkeypatch, f"{MAIN}/annex/Lamp") == [(f"{MAIN}/annex", "Lamp")]
    assert _routed(plugin, monkeypatch, f"{MAIN}/Lamp") == [(MAIN, "Lamp")]


def test_the_configure_window_states_the_limit():
    root = ET.parse(SERVER_DIR / "PluginConfig.xml").getroot()
    note = next(f for f in root.iter("Field")
                if f.get("id") == "label_mqtt_more_topic_prefixes_info")
    assert f"up to {z2m_bridge_list.MAX_BRIDGES} networks" in note.findtext("Label")


# ── Names ───────────────────────────────────────────────────────────────────

def _named(plugin_mod):
    return _four(plugin_mod, mqtt_topic_prefix_name="House",
                 mqtt_second_topic_prefix_name="Outbuilding")


def test_names_come_from_all_three_places(plugin_mod):
    plugin = _named(plugin_mod)
    assert plugin._bridge_list() == [(MAIN, "House"), (SECOND, "Outbuilding"),
                                     (THIRD, "Workshop"), (FOURTH, FOURTH)]
    assert plugin._bridge_label(THIRD) == "Workshop"
    assert plugin._bridge_label(FOURTH) == FOURTH            # no name: the topic
    assert plugin._bridge_label("not_configured") == "not_configured"
    # The prefixes themselves are what everything is keyed by.
    assert plugin._bridge_prefixes() == [MAIN, SECOND, THIRD, FOURTH]


def test_a_menu_of_networks_shows_the_names_and_gives_the_prefixes(plugin_mod):
    plugin = _named(plugin_mod)
    assert plugin.list_bridge_prefixes(filter="all") == [
        ("all", "All bridges"), (MAIN, "House"), (SECOND, "Outbuilding"),
        (THIRD, "Workshop"), (FOURTH, FOURTH)]


def test_the_trigger_s_device_menu_shows_the_name(plugin_mod):
    plugin = _named(plugin_mod)
    plugin.bridge_devices = {"0x00124b00deadbe04": {
        "ieee_address": "0x00124b00deadbe04", "friendly_name": "Bench Lamp",
        "_mqtt_prefix": THIRD}}
    rows = plugin.list_event_devices(valuesDict={"bridge": "all"})
    assert ("ieee:0x00124b00deadbe04", "Bench Lamp (Workshop)") in rows


def test_a_log_line_says_the_name_and_keeps_the_topic_where_it_is_a_topic(
        plugin_mod, logs):
    plugin = _named(plugin_mod)
    plugin._process_message("__subscribe_refused__",
                            {"prefix": THIRD, "reason": "Not authorized"})
    line = logs.at("ERROR")[-1]
    assert f"'{THIRD}/#'" in line                           # the topic itself
    assert "nothing from zigbee2mqtt on 'Workshop' can arrive" in line


def test_with_no_name_a_log_line_says_the_topic_as_before(plugin_mod, logs):
    plugin = _plugin(plugin_mod, **TWO)
    plugin._process_message("__subscribe_refused__",
                            {"prefix": SECOND, "reason": "Not authorized"})
    assert f"nothing from zigbee2mqtt on '{SECOND}' can arrive" in logs.at("ERROR")[-1]


def test_the_banner_lists_every_network_with_its_name(plugin_mod):
    plugin = _named(plugin_mod)
    extras = dict(plugin._banner_extras())
    assert extras["Topic Prefix:"] == f"{MAIN} (House)"
    assert extras["Second Prefix:"] == f"{SECOND} (Outbuilding)"
    assert extras["Prefix 3:"] == f"{THIRD} (Workshop)"
    assert extras["Prefix 4:"] == FOURTH
    for prefix in (MAIN, SECOND, THIRD, FOURTH):
        assert f"Z2M {prefix}:" in extras


def test_the_banner_of_a_two_prefix_install_reads_as_before(plugin_mod):
    extras = dict(_plugin(plugin_mod, **TWO)._banner_extras())
    assert extras["Topic Prefix:"] == MAIN and extras["Second Prefix:"] == SECOND
    assert "Prefix 3:" not in extras


def test_a_name_that_cannot_be_used_falls_back_to_the_topic(plugin_mod):
    plugin = _plugin(plugin_mod, **dict(
        TWO, mqtt_topic_prefix_name="Same", mqtt_second_topic_prefix_name="same",
        mqtt_more_topic_prefixes=f"{THIRD} = {MAIN}"))
    assert plugin._bridge_list() == [(MAIN, "Same"), (SECOND, SECOND), (THIRD, THIRD)]


# ── What the Configure window refuses ───────────────────────────────────────

REFUSED = [
    # The two long-standing fields keep their checks and their words.
    ({"mqtt_topic_prefix": ""}, "mqtt_topic_prefix", "Topic prefix is required."),
    ({"mqtt_topic_prefix": "zig+bee"}, "mqtt_topic_prefix",
     "A topic prefix cannot contain + or #."),
    ({"mqtt_garage_topic_prefix": "zigbee2mqtt/#"}, "mqtt_garage_topic_prefix",
     "A topic prefix cannot contain + or #."),
    ({"mqtt_topic_prefix": "/zigbee2mqtt"}, "mqtt_topic_prefix",
     "A topic prefix cannot start or end with / or contain //."),
    ({"mqtt_garage_topic_prefix": MAIN}, "mqtt_garage_topic_prefix",
     "The two topic prefixes must be different, and neither can sit inside the other."),
    ({"mqtt_garage_topic_prefix": f"{MAIN}/inner"}, "mqtt_garage_topic_prefix",
     "The two topic prefixes must be different, and neither can sit inside the other."),
    # The list.
    ({"mqtt_more_topic_prefixes": f"{THIRD},, net_4"}, "mqtt_more_topic_prefixes",
     "There is an empty entry in the list. Take out the extra comma."),
    ({"mqtt_more_topic_prefixes": f"{THIRD},"}, "mqtt_more_topic_prefixes",
     "There is an empty entry in the list. Take out the extra comma."),
    ({"mqtt_more_topic_prefixes": "net 3"}, "mqtt_more_topic_prefixes",
     "The topic prefix 'net 3' cannot contain a space."),
    ({"mqtt_more_topic_prefixes": "net_#"}, "mqtt_more_topic_prefixes",
     "The topic prefix 'net_#' cannot contain + or #."),
    ({"mqtt_more_topic_prefixes": "net_+"}, "mqtt_more_topic_prefixes",
     "The topic prefix 'net_+' cannot contain + or #."),
    ({"mqtt_more_topic_prefixes": "net_3/"}, "mqtt_more_topic_prefixes",
     "The topic prefix 'net_3/' cannot start or end with / or contain //."),
    ({"mqtt_more_topic_prefixes": f"{THIRD}, {THIRD}"}, "mqtt_more_topic_prefixes",
     f"The topic prefix '{THIRD}' is given more than once. Each network is listed once."),
    ({"mqtt_more_topic_prefixes": MAIN}, "mqtt_more_topic_prefixes",
     f"The topic prefix '{MAIN}' is given more than once. Each network is listed once."),
    ({"mqtt_more_topic_prefixes": SECOND}, "mqtt_more_topic_prefixes",
     f"The topic prefix '{SECOND}' is given more than once. Each network is listed once."),
    ({"mqtt_more_topic_prefixes": f"{MAIN}/attic"}, "mqtt_more_topic_prefixes",
     f"The topic prefixes '{MAIN}/attic' and '{MAIN}' cannot be used together: "
     f"one sits inside the other, so its messages would arrive twice."),
    ({"mqtt_more_topic_prefixes": "site/a, site"}, "mqtt_more_topic_prefixes",
     "The topic prefixes 'site' and 'site/a' cannot be used together: "
     "one sits inside the other, so its messages would arrive twice."),
    ({"mqtt_more_topic_prefixes": "= Workshop"}, "mqtt_more_topic_prefixes",
     "'= Workshop' has a name but no topic prefix before the =."),
    ({"mqtt_more_topic_prefixes": f"{THIRD} ="}, "mqtt_more_topic_prefixes",
     f"'{THIRD} =' has an equals sign but no name after it. Take out the = or add a name."),
    ({"mqtt_more_topic_prefixes": f"{THIRD} = a = b"}, "mqtt_more_topic_prefixes",
     f"'{THIRD} = a = b' has more than one equals sign. Write a prefix, or a prefix = a name."),
    # Names.
    ({"mqtt_topic_prefix_name": "A, B"}, "mqtt_topic_prefix_name",
     "The name 'A, B' cannot contain a comma or an equals sign."),
    ({"mqtt_topic_prefix_name": "x" * 41}, "mqtt_topic_prefix_name",
     f"The name '{'x' * 40}' is longer than 40 characters."),
    ({"mqtt_topic_prefix_name": "Tab\there"}, "mqtt_topic_prefix_name",
     "The name 'Tab\there' holds a character that cannot be shown."),
    ({"mqtt_topic_prefix_name": "House", "mqtt_second_topic_prefix_name": "house"},
     "mqtt_second_topic_prefix_name",
     "The name 'house' is used twice. Give each network a name of its own."),
    ({"mqtt_topic_prefix_name": "Workshop",
      "mqtt_more_topic_prefixes": f"{THIRD} = Workshop"}, "mqtt_more_topic_prefixes",
     "The name 'Workshop' is used twice. Give each network a name of its own."),
    ({"mqtt_topic_prefix_name": SECOND}, "mqtt_topic_prefix_name",
     f"The name '{SECOND}' is the topic prefix of one of the networks. Choose "
     f"another name, or leave it blank to show the topic prefix."),
    ({"mqtt_garage_topic_prefix": "", "mqtt_second_topic_prefix_name": "Outbuilding"},
     "mqtt_second_topic_prefix_name",
     "Give the Second Topic Prefix as well, or clear this name."),
]


@pytest.mark.parametrize("changes, field, message", REFUSED)
def test_the_configure_window_refuses_it_in_plain_words(plugin, changes, field, message):
    values = dict(TWO, **NEW_FIELDS)
    values.update(changes)
    ok, _values, errors = plugin.validatePrefsConfigUi(values)
    assert ok is False
    assert errors[field] == message


@pytest.mark.parametrize("more", ["", "   ", THIRD, f"{THIRD} = Workshop",
                                  f"  {THIRD}=Workshop ,{FOURTH}  ",
                                  f"{THIRD} = Out by the gate, {FOURTH} = Flat 2"])
def test_a_good_list_is_accepted(plugin, more):
    values = _values(mqtt_more_topic_prefixes=more)
    assert plugin.validatePrefsConfigUi(values)[0] is True


def test_a_space_in_the_two_old_fields_is_still_allowed(plugin):
    """Only the list is new, so only the list gets the new no-space rule: a
    prefix with a space that has worked until now must still be saved."""
    values = _values(mqtt_topic_prefix="my zigbee")
    assert plugin.validatePrefsConfigUi(values)[0] is True


# ── MQTT reconnects only when the set of prefixes changed ───────────────────

@pytest.mark.parametrize("changes", [
    {"mqtt_topic_prefix_name": "House"},
    {"mqtt_second_topic_prefix_name": "Outbuilding"},
    {"mqtt_topic_prefix_name": "House", "mqtt_second_topic_prefix_name": "Outbuilding",
     "showDebugInfo": True}])
def test_naming_a_network_keeps_the_connection(plugin, monkeypatch, logs, changes):
    assert _save(plugin, monkeypatch, TWO, **changes) == 0
    assert logs.activity_has("nothing the MQTT connection uses changed, so it "
                             "stays connected")
    assert not any("reconnecting" in m for m in logs.event_messages)
    # The name is in use at once, with no restart.
    if "mqtt_topic_prefix_name" in changes:
        assert plugin._bridge_label(MAIN) == "House"


def test_renaming_or_reordering_the_list_keeps_the_connection(plugin, monkeypatch):
    four = _values(mqtt_more_topic_prefixes=f"{THIRD}, {FOURTH}")
    assert _save(plugin, monkeypatch, four,
                 mqtt_more_topic_prefixes=f"{THIRD} = Workshop, {FOURTH}") == 0
    assert _save(plugin, monkeypatch, four,
                 mqtt_more_topic_prefixes=f"{FOURTH},{THIRD}") == 0
    # The same four prefixes, one moved from the second field to the list.
    assert _save(plugin, monkeypatch, four, mqtt_garage_topic_prefix=THIRD,
                 mqtt_more_topic_prefixes=f"{SECOND}, {FOURTH}") == 0


@pytest.mark.parametrize("changes", [
    {"mqtt_more_topic_prefixes": THIRD},                    # one added
    {"mqtt_more_topic_prefixes": f"{THIRD} = Workshop"},    # added with a name
    {"mqtt_garage_topic_prefix": ""},                       # one taken away
    {"mqtt_garage_topic_prefix": THIRD},                    # one swapped
    {"mqtt_topic_prefix": "house/zigbee2mqtt"},
    {"mqtt_topic_prefix_name": "House", "mqtt_broker": "192.168.1.11"}])
def test_a_changed_set_of_prefixes_reconnects(plugin, monkeypatch, logs, changes):
    assert _save(plugin, monkeypatch, TWO, **changes) == 1
    assert "Preferences saved: reconnecting MQTT" in logs.event_messages


def test_taking_a_prefix_from_the_list_reconnects(plugin, monkeypatch):
    three = _values(mqtt_more_topic_prefixes=f"{THIRD} = Workshop")
    assert _save(plugin, monkeypatch, three, mqtt_more_topic_prefixes="") == 1


def test_the_first_save_after_the_update_with_only_a_name_keeps_the_connection(
        plugin, monkeypatch):
    """The stored prefs do not hold the new keys yet: they are compared with
    the fields' defaults, so naming a network is the only change seen."""
    assert "mqtt_more_topic_prefixes" not in TWO
    assert _save(plugin, monkeypatch, TWO, mqtt_topic_prefix_name="House") == 0


def test_the_helper_compares_sets_not_text(plugin_mod):
    keeps = plugin_mod._save_keeps_connection
    was = _values(mqtt_more_topic_prefixes=f"{THIRD}, {FOURTH}")
    assert keeps(was, dict(was, mqtt_more_topic_prefixes=f" {FOURTH} ,{THIRD}=Flat")) is True
    assert keeps(was, dict(was, mqtt_more_topic_prefixes=THIRD)) is False
    assert keeps(was, dict(was)) is False                   # nothing changed
    assert keeps(None, dict(was, mqtt_topic_prefix_name="House")) is False


# ── Blank or junk never raises ──────────────────────────────────────────────

JUNK = [None, "", "   ", ",", ",,,", "=", "= =", "a=b=c", "#", "+/#", "/", "//",
        "a b", 42, 3.5, True, False, ["zigbee2mqtt_3"], {"a": 1}, object(),
        "x" * 5000, f"{MAIN}, {MAIN}", f"{MAIN}/in", "\x00", "é = è", " , = , "]


# Indigo's own prefs cannot hold an arbitrary object, so that one is given to
# the plain functions only (the test after this).
STORABLE = [j for j in JUNK if type(j) is not object]


@pytest.mark.parametrize("junk", STORABLE, ids=[repr(j)[:24] for j in STORABLE])
def test_junk_in_the_list_or_a_name_never_raises(plugin_mod, junk, logs):
    prefs = dict(TWO, mqtt_more_topic_prefixes=junk, mqtt_topic_prefix_name=junk,
                 mqtt_second_topic_prefix_name=junk)
    plugin = _plugin(plugin_mod, **prefs)
    rows = plugin._bridge_list()
    # The two old settings always stand, whatever the new ones hold.
    assert [p for p, _n in rows][:2] == [MAIN, SECOND]
    assert all(isinstance(p, str) and p and isinstance(n, str) and n for p, n in rows)
    assert len({p for p, _n in rows}) == len(rows) <= z2m_bridge_list.MAX_BRIDGES
    for prefix in list(plugin._bridge_prefixes()) + ["other"]:
        assert plugin._bridge_label(prefix)
    result = plugin.validatePrefsConfigUi(dict(prefs))       # refuses or accepts
    assert result[0] in (True, False)
    plugin.list_bridge_prefixes(filter="all")
    plugin._banner_extras()


@pytest.mark.parametrize("junk", JUNK, ids=[type(j).__name__ + repr(j)[:16] for j in JUNK])
def test_junk_in_the_two_old_settings_never_raises(junk):
    for values in ({"mqtt_topic_prefix": junk},
                   {"mqtt_topic_prefix": MAIN, "mqtt_garage_topic_prefix": junk},
                   junk):
        rows, dropped = z2m_bridge_list.bridge_list(values)
        assert isinstance(rows, list) and isinstance(dropped, list)
        assert isinstance(z2m_bridge_list.check_settings(values), dict)
        assert isinstance(z2m_bridge_list.prefix_set(values), frozenset)


def test_blank_prefs_give_the_usual_main_network(plugin_mod):
    assert _plugin(plugin_mod)._bridge_list() == [(MAIN, MAIN)]
    assert _plugin(plugin_mod, mqtt_topic_prefix="")._bridge_list() == []


def test_an_entry_the_plugin_cannot_use_is_left_out_and_said_once(plugin_mod, logs):
    """A list that reached the prefs without the Configure window's check."""
    plugin = _plugin(plugin_mod, **dict(
        TWO, mqtt_more_topic_prefixes=f"{THIRD}, bad one, {MAIN}/in, {SECOND}, #"))
    for _ in range(3):
        assert plugin._bridge_prefixes() == [MAIN, SECOND, THIRD]
    warnings = [m for m in logs.at("WARNING") if "More Topic Prefixes" in m]
    assert len(warnings) == 1
    assert "holds 4 entries the plugin cannot use, so they are left out" in warnings[0]
    assert "'bad one'" in warnings[0]


def test_a_second_prefix_equal_to_the_main_one_is_one_network(plugin_mod, monkeypatch,
                                                              mqtt_mod, secrets_mod):
    plugin = _plugin(plugin_mod, mqtt_topic_prefix=MAIN, mqtt_garage_topic_prefix=MAIN)
    assert plugin._bridge_prefixes() == [MAIN]
    assert _subscriptions(plugin, monkeypatch, mqtt_mod, secrets_mod) == [f"{MAIN}/#"]


def test_the_list_is_read_again_when_the_settings_change(plugin_mod):
    plugin = _plugin(plugin_mod, **TWO)
    assert plugin._bridge_prefixes() == [MAIN, SECOND]
    plugin.pluginPrefs["mqtt_more_topic_prefixes"] = f"{THIRD} = Workshop"
    assert plugin._bridge_list()[-1] == (THIRD, "Workshop")
    plugin.pluginPrefs["mqtt_more_topic_prefixes"] = ""
    assert plugin._bridge_prefixes() == [MAIN, SECOND]


def test_the_caller_cannot_change_the_plugin_s_copy_of_the_list(plugin_mod):
    plugin = _plugin(plugin_mod, **TWO)
    plugin._bridge_list().append(("extra", "extra"))
    assert plugin._bridge_prefixes() == [MAIN, SECOND]
