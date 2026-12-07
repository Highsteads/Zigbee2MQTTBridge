#! /usr/bin/env python
# -*- coding: utf-8 -*-
# Filename:    test_secrets_file_problems.py
# Description: A secrets file that will not load (a syntax error, or a line
#              that fails as it runs) counts as no file: the plugin still
#              loads, uses the broker settings in its Configure window, and
#              says once which file and what kind of fault, never what the
#              file holds. A file that loads gives its keys one at a time.
#
#              Every file here is MADE UP and written to pytest's scratch
#              folder. A finder placed first on sys.meta_path serves it as
#              IndigoSecrets, so the real file on the Indigo server is never
#              imported, and each test checks the finder was really used.
#              Nothing that might be a real value is ever put in an assert
#              expression, where a failure would print it.
# Author:      CliveS & Claude Opus 5.5
# Date:        07-12-2026

import importlib.abc
import importlib.util
import sys

import pytest

MADE_UP_PASSWORD = "made-up-password-not-real-7"


class _ServeFile(importlib.abc.MetaPathFinder):
    """Answers the import of IndigoSecrets with one made-up file."""

    def __init__(self, path):
        self.path = str(path)
        self.used = False

    def find_spec(self, name, path=None, target=None):
        if name != "IndigoSecrets":
            return None
        self.used = True
        return importlib.util.spec_from_file_location(name, self.path)


def _load(monkeypatch, tmp_path, text):
    """A fresh copy of z2m_secrets whose IndigoSecrets is `text`."""
    import z2m_secrets
    made_up = tmp_path / "IndigoSecrets.py"
    made_up.write_text(text, encoding="utf-8")
    finder = _ServeFile(made_up)
    # The copy the plugin imported (the made-up one tests/conftest.py puts in
    # the cache, never the real file) must not be handed back from the
    # cache: take it out for this test only.
    monkeypatch.delitem(sys.modules, "IndigoSecrets", raising=False)
    monkeypatch.setattr(sys, "meta_path", [finder] + sys.meta_path)
    spec = importlib.util.spec_from_file_location("z2m_secrets_made_up",
                                                  z2m_secrets.__file__)
    fresh = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(fresh)
    assert finder.used, "the made-up file was not the one imported"
    return fresh


def _blank(fresh):
    return all(getattr(fresh, k) == "" for k in
               ("MQTT_BROKER", "MQTT_PORT", "MQTT_USERNAME", "MQTT_PASSWORD"))


def test_a_syntax_error_counts_as_no_file(monkeypatch, tmp_path):
    fresh = _load(monkeypatch, tmp_path,
                  'MQTT_BROKER = "192.168.1.10"\n'
                  f'MQTT_PASSWORD = "{MADE_UP_PASSWORD}"\n'
                  'MQTT_PORT = 1883 this line is half edited\n')
    assert _blank(fresh), "a file that will not load must give no values"
    assert fresh.LOAD_PROBLEM == "SyntaxError on line 3"


def test_a_file_that_fails_as_it_runs_counts_as_no_file(monkeypatch, tmp_path):
    fresh = _load(monkeypatch, tmp_path,
                  'MQTT_BROKER = "192.168.1.10"\n'
                  f'MQTT_PASSWORD = "{MADE_UP_PASSWORD}"\n'
                  'MQTT_PORT = int("not a number")\n')
    assert _blank(fresh)
    assert fresh.LOAD_PROBLEM == "ValueError"


@pytest.mark.parametrize("line, problem", [
    ("from no_such_module_made_up import thing\n", "ModuleNotFoundError"),
    ('raise ImportError("made up")\n', "ImportError"),
])
def test_an_import_that_fails_inside_the_file_is_a_fault_in_it(monkeypatch, tmp_path,
                                                               line, problem):
    """P6 audit N4: only the file itself being missing means no file. An
    import that fails inside it is a fault in the file, named like any
    other, and nothing the file holds goes into the name."""
    fresh = _load(monkeypatch, tmp_path,
                  'MQTT_BROKER = "192.168.1.10"\n'
                  f'MQTT_PASSWORD = "{MADE_UP_PASSWORD}"\n' + line)
    assert _blank(fresh)
    assert fresh.LOAD_PROBLEM == problem


def test_a_file_that_loads_gives_each_key_it_has(monkeypatch, tmp_path):
    fresh = _load(monkeypatch, tmp_path,
                  'MQTT_BROKER = "192.168.1.10"\n'
                  'MQTT_PORT = 1884\n')
    found = (fresh.MQTT_BROKER, fresh.MQTT_PORT, fresh.MQTT_USERNAME,
             fresh.MQTT_PASSWORD)
    same = found == ("192.168.1.10", 1884, "", "")
    assert same, "each key from the made-up file, and blanks for the rest"
    assert fresh.LOAD_PROBLEM == ""


def test_no_file_at_all_is_not_a_problem(monkeypatch):
    import z2m_secrets
    monkeypatch.setitem(sys.modules, "IndigoSecrets", None)    # import fails
    spec = importlib.util.spec_from_file_location("z2m_secrets_no_file",
                                                  z2m_secrets.__file__)
    fresh = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(fresh)
    assert _blank(fresh)
    assert fresh.LOAD_PROBLEM == ""


@pytest.fixture
def quiet_start(plugin, monkeypatch):
    """startup() without a broker: only what it says matters here."""
    monkeypatch.setattr(plugin, "_start_mqtt", lambda: None)
    return plugin


def test_the_plugin_says_once_which_file_and_what_fault(quiet_start, monkeypatch,
                                                        tmp_path, secrets_mod, logs):
    fresh = _load(monkeypatch, tmp_path,
                  f'MQTT_PASSWORD = "{MADE_UP_PASSWORD}"\n'
                  'MQTT_BROKER = "192.168.1.10" +\n')
    for key in ("MQTT_BROKER", "MQTT_PORT", "MQTT_USERNAME", "MQTT_PASSWORD",
                "LOAD_PROBLEM"):
        monkeypatch.setattr(secrets_mod, key, getattr(fresh, key))
    quiet_start.startup()
    warned = logs.at("WARNING")
    assert len(warned) == 1, logs.event
    assert "IndigoSecrets.py" in warned[0] and "SyntaxError on line 2" in warned[0]
    assert "Configure window" in warned[0]
    assert warned[0].isascii()
    leaked = any(MADE_UP_PASSWORD in m or "192.168.1.10" in m
                 for m in logs.event_messages + logs.activity)
    assert not leaked, "nothing the file holds may reach the log"


def test_a_file_that_loads_says_nothing_at_start(quiet_start, monkeypatch,
                                                 secrets_mod, logs):
    monkeypatch.setattr(secrets_mod, "LOAD_PROBLEM", "")
    quiet_start.startup()
    assert logs.event == []
