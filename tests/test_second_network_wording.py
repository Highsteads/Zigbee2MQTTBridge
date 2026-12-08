#! /usr/bin/env python
# -*- coding: utf-8 -*-
# Filename:    test_second_network_wording.py
# Description: The second topic prefix is described for any second
#              zigbee2mqtt network, not a garage. Only words change: the pref
#              key and any value already stored stay exactly as they are.
# Author:      CliveS & Claude Opus 5.5
# Date:        07-12-2026
# Version:     1.0
"""Feature batch F1, gap 18."""

import xml.etree.ElementTree as ET

from conftest import REPO_ROOT, SERVER_DIR

SHOWN_TAGS = ("Label", "Description", "Name", "TriggerLabel",
              "ControlPageLabel", "Title")


def _field(xml_name, field_id):
    root = ET.parse(SERVER_DIR / xml_name).getroot()
    return next(f for f in root.iter("Field") if f.get("id") == field_id)


def test_the_second_prefix_field_is_labelled_for_any_second_network():
    field = _field("PluginConfig.xml", "mqtt_garage_topic_prefix")
    label = field.findtext("Label")
    shown = f"{label} {field.findtext('Description') or ''}".lower()
    assert label == "Second Topic Prefix:"
    assert "garage" not in shown


def test_no_word_a_user_sees_in_the_dialogs_says_garage():
    for xml in sorted(SERVER_DIR.glob("*.xml")):
        for element in ET.parse(xml).getroot().iter():
            if element.tag in SHOWN_TAGS and element.text:
                assert "garage" not in element.text.lower(), (xml.name, element.text)


def test_the_banner_names_the_second_prefix_neutrally(plugin):
    plugin.pluginPrefs["mqtt_garage_topic_prefix"] = "zigbee2mqtt_2"
    extras = dict(plugin._banner_extras())
    assert extras["Second Prefix:"] == "zigbee2mqtt_2"
    assert not any("garage" in label.lower() for label in extras)


def test_a_stored_second_prefix_is_read_from_the_same_key_as_before(plugin):
    """This house keeps both of its prefixes with no change."""
    plugin.pluginPrefs["mqtt_garage_topic_prefix"] = "zigbee2mqtt_garage"
    assert plugin._garage_prefix() == "zigbee2mqtt_garage"
    assert plugin._bridge_prefixes() == ["zigbee2mqtt", "zigbee2mqtt_garage"]


def test_the_settings_page_uses_the_dialog_s_name_for_the_field():
    text = (REPO_ROOT / "docs" / "settings.md").read_text(encoding="utf-8")
    assert "**Second Topic Prefix**" in text
    assert "Garage Topic Prefix" not in text
