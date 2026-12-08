#! /usr/bin/env python
# -*- coding: utf-8 -*-
# Filename:    z2m_replace_marks.py
# Description: The props Replace a Device (z2m_replace.py, v2.25.0) leaves on
#              a device, and how to read them. Kept apart from that module,
#              with no imports of the plugin's own, so the device lifecycle,
#              the managed settings and the held reporting can each ask
#              "was this device replaced?" or "do its settings wait for the
#              user?" without importing one another.
# Author:      CliveS & Claude Fable 5.2
# Date:        08-12-2026
# Version:     1.0

# On every device the plugin makes for a zigbee2mqtt device: when, as whole
# seconds since 1970. Replace a Device takes over the radio of such a device
# only while it is this new.
MADE_PROP           = "made_by_plugin_at"
REPLACE_COPY_DAYS   = 7
# On a device whose radio was given to another Indigo device: that device's
# id. A device carrying it is never routed again.
REPLACED_PROP       = "replaced_by"
# On the kept device while its managed settings, or its held reporting
# figures, wait for the user: what they were written for (the old radio's
# address). The plugin sends neither by itself while the prop is there.
SETTINGS_WAIT_PROP  = "settings_wait_for_user"
REPORTING_WAIT_PROP = "reporting_wait_for_user"


def _marked(dev, prop):
    try:
        value = dev.pluginProps.get(prop)
    except Exception:
        return False
    return value is not None and str(value).strip() != ""


def is_replaced(dev):
    """True for a device whose radio Replace a Device gave to another."""
    return _marked(dev, REPLACED_PROP)


def waits_for_user(dev, prop):
    """True while a kept device's managed settings (SETTINGS_WAIT_PROP) or
    held reporting (REPORTING_WAIT_PROP) wait for the user to apply them."""
    return _marked(dev, prop)
