#! /usr/bin/env python
# -*- coding: utf-8 -*-
# Filename:    z2m_secrets.py
# Description: The four MQTT credentials, read from the shared IndigoSecrets.py
#              master one key at a time, so one missing key cannot blank the
#              other three. PluginConfig is the fallback when a value is
#              absent here — that resolution lives in z2m_mqtt.py, the only
#              consumer. A file that cannot be read at all (a syntax error, a
#              half-edited line) counts as no file, and LOAD_PROBLEM says why.
#
#              Extracted in v2.2.0 so the MQTT mixin can read the credentials
#              without importing plugin.py, which would be circular.
#
#              NOTE the module cache. IndigoSecrets is an ordinary Python
#              module, so each plugin host keeps whatever was on disk when it
#              first imported it and never re-reads the file. Editing
#              IndigoSecrets.py therefore changes nothing here until the plugin
#              restarts — a rotated key is not live on save.
# Author:      CliveS & Claude Opus 5
# Date:        14-08-2026
# Version:     1.0

import importlib as _importlib
import sys as _sys

SECRETS_FOLDER = "/Library/Application Support/Perceptive Automation"
SECRETS_FILE   = SECRETS_FOLDER + "/IndigoSecrets.py"

_sys.path.insert(0, SECRETS_FOLDER)

# Why the file could not be read, in words safe to log: the kind of fault and,
# for a syntax error, its line. Never the file's text, which holds the
# password. "" when it loaded, or when there is no file at all. plugin.py says
# it once at start-up (deep review 07-12-2026, finding 53).
LOAD_PROBLEM = ""

try:
    _secrets = _importlib.import_module("IndigoSecrets")
except Exception as _e:
    _secrets = None
    if isinstance(_e, ModuleNotFoundError) and _e.name == "IndigoSecrets":
        # No file: the Configure window's fields are used, as they always were.
        pass
    else:
        # A syntax error, or anything else the file raised as it ran (a
        # half-edited file, say), an import inside it that failed included
        # (P6 audit N4). Before, only ImportError was caught, so this stopped
        # the whole plugin loading, Configure fallback and all, and an
        # ImportError from inside the file passed for no file.
        LOAD_PROBLEM = type(_e).__name__
        if isinstance(_e, SyntaxError) and getattr(_e, "lineno", None):
            LOAD_PROBLEM += f" on line {_e.lineno}"

# One key at a time, so a missing key blanks only itself.
MQTT_BROKER = getattr(_secrets, "MQTT_BROKER", "")
# Blank, NOT 1883. A default here would outrank the Broker Port the user
# typed in the Configure window, because z2m_mqtt reads this first — so a
# missing line, or a missing file, would silently force 1883 (fixed 2.9.0).
MQTT_PORT     = getattr(_secrets, "MQTT_PORT", "")
MQTT_USERNAME = getattr(_secrets, "MQTT_USERNAME", "")
MQTT_PASSWORD = getattr(_secrets, "MQTT_PASSWORD", "")
