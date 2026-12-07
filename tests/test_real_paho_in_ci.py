#! /usr/bin/env python
# -*- coding: utf-8 -*-
# Filename:    test_real_paho_in_ci.py
# Description: The real-paho tests skip wherever paho cannot be imported. CI
#              installs the plugin's own pinned paho-mqtt from
#              requirements.txt so that they run there (deep review
#              07-12-2026, finding 127). These make sure of it: on GitHub
#              Actions paho must be importable, and wherever it is installed
#              it must be the version the plugin ships with.
# Author:      CliveS & Claude Opus 5.5
# Date:        07-12-2026

import importlib.metadata
import importlib.util
import os
import re

import pytest

from conftest import SERVER_DIR


def _pinned():
    text = (SERVER_DIR / "requirements.txt").read_text(encoding="utf-8")
    pins = re.findall(r"^paho-mqtt==(\S+)", text, re.M)
    assert len(pins) == 1, "requirements.txt must pin paho-mqtt exactly once"
    return pins[0]


def test_ci_has_paho_so_the_real_paho_tests_run():
    if os.environ.get("GITHUB_ACTIONS") != "true":
        pytest.skip("paho is needed on GitHub Actions only; here it is optional")
    assert importlib.util.find_spec("paho") is not None, (
        "the workflow must install requirements.txt, or every real-paho test "
        "skips and CI stays green without them")


def test_the_paho_the_tests_use_is_the_one_the_plugin_ships_with():
    try:
        installed = importlib.metadata.version("paho-mqtt")
    except importlib.metadata.PackageNotFoundError:
        pytest.skip("paho-mqtt is not installed here")
    assert installed == _pinned()
