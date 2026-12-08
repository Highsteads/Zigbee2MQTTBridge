#! /usr/bin/env python
# -*- coding: utf-8 -*-
# Filename:    test_backup_pruning_and_leftovers.py
# Description: Back Up zigbee2mqtt keeps the newest backups by the time they
#              were made, never deletes the one it has just saved, clears a
#              half-written backup left behind, and will not write the
#              network key into a folder Configure would have refused. In
#              the tests, the default folder is each test's own scratch.
# Author:      CliveS & Claude Opus 5.5
# Date:        07-12-2026
# Version:     1.0
"""Findings 102, 133 and 158 of the 07-12-2026 deep review.

The backup names used to carry the Mac's local time, and pruning sorted the
names. On the night the clocks go back, a backup made at 1:15am after the
change sorts before one made at 1:45am before it, so with few backups kept
the plugin deleted the file it had just written. Names now carry UTC with a
Z, older names still count by their local time, and pruning orders by time.

A backup is written as <name>.part and renamed when complete. If the plugin
stopped between the two, the .part file (which holds the network key) stayed
for ever, because pruning only ever looked at .zip names.
"""

import base64
import io
import os
import tempfile
import time
import zipfile
from datetime import datetime, timezone

import pytest

import indigo  # stub
import z2m_bridge_tools

PREFIX = "zigbee2mqtt"
GARAGE = "zigbee2mqtt_garage"
MINE = "zigbee2mqtt-backup-zigbee2mqtt-"


def _zip_b64():
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("configuration.yaml", "a: 1\n")
    return base64.b64encode(buf.getvalue()).decode()


def _published(plugin, monkeypatch):
    out = []
    monkeypatch.setattr(plugin, "_publish", lambda t, p: out.append((t, p)) or True)
    return out


def _back_up(plugin, monkeypatch, folder, keep):
    """Ask for a backup and answer it, as zigbee2mqtt would."""
    plugin.pluginPrefs["backupFolder"] = str(folder)
    plugin.pluginPrefs["backupKeep"] = str(keep)
    out = _published(plugin, monkeypatch)
    plugin.menu_backup({"bridge": PREFIX})
    topic, body = out[-1]
    assert topic == f"{PREFIX}/bridge/request/backup"
    plugin._process_message(f"{PREFIX}/bridge/response/backup",
                            {"status": "ok", "data": {"zip": _zip_b64()},
                             "transaction": body["transaction"]})


@pytest.fixture
def london():
    """Run the Mac's clock in UK time, where the clocks go back in October."""
    if not hasattr(time, "tzset"):
        pytest.skip("this platform cannot change its time zone")
    before = os.environ.get("TZ")
    os.environ["TZ"] = "Europe/London"
    time.tzset()
    try:
        summer, winter = 1782907200, 1792893600     # 01-07-2026 and 25-10-2026, UTC
        if (time.localtime(summer).tm_isdst, time.localtime(winter).tm_isdst) != (1, 0):
            pytest.skip("no time zone data for Europe/London here")
        yield
    finally:
        if before is None:
            os.environ.pop("TZ", None)
        else:
            os.environ["TZ"] = before
        time.tzset()


def _clock_at(monkeypatch, instant):
    """Make the backup code's clock read the given moment (a UTC datetime)."""
    class _Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            if tz is None:      # the Mac's own wall clock, as the old names used
                local = datetime.fromtimestamp(instant.timestamp())
                return cls(*local.timetuple()[:6])
            moment = instant.astimezone(tz)
            return cls(*moment.timetuple()[:6], tzinfo=tz)

    monkeypatch.setattr(z2m_bridge_tools, "datetime", _Clock)


def test_the_backup_just_saved_survives_the_night_the_clocks_go_back(
        plugin, monkeypatch, tmp_path, london):
    """1:45am BST and then 1:15am GMT, half an hour apart, on 25-10-2026."""
    folder = tmp_path / "z2m"
    folder.mkdir()
    before_change = folder / f"{MINE}2026-10-25-014500.zip"     # 00:45 UTC
    before_change.write_bytes(b"x")
    _clock_at(monkeypatch, datetime(2026, 10, 25, 1, 15, tzinfo=timezone.utc))
    _back_up(plugin, monkeypatch, folder, keep=1)
    names = sorted(p.name for p in folder.iterdir())
    assert names == [f"{MINE}2026-10-25-011500Z.zip"], names


def test_a_new_backup_is_named_in_utc(plugin, monkeypatch, tmp_path, london):
    """Noon UTC in July is 1pm on the Mac's clock; the name says noon, with a Z."""
    folder = tmp_path / "z2m"
    _clock_at(monkeypatch, datetime(2026, 7, 1, 12, 0, tzinfo=timezone.utc))
    _back_up(plugin, monkeypatch, folder, keep=10)
    assert sorted(p.name for p in folder.iterdir()) == [f"{MINE}2026-07-01-120000Z.zip"]


def test_backups_are_kept_by_when_they_were_made_not_by_name(plugin, tmp_path, london):
    """An old local name can sort after a newer UTC one; time decides."""
    folder = tmp_path / "z2m"
    folder.mkdir()
    old_local = f"{MINE}2026-10-25-014500.zip"       # 00:45 UTC, the older one
    new_utc = f"{MINE}2026-10-25-010000Z.zip"        # 01:00 UTC, the newer one
    for name in (old_local, new_utc):
        (folder / name).write_bytes(b"x")
    plugin.pluginPrefs["backupKeep"] = "1"
    assert plugin._prune_backups(str(folder), PREFIX) == 1
    assert sorted(p.name for p in folder.iterdir()) == [new_utc]


def test_old_and_new_names_are_pruned_together(plugin, tmp_path):
    """Older local names still count against the number to keep."""
    folder = tmp_path / "z2m"
    folder.mkdir()
    for day in (1, 2, 3):
        (folder / f"{MINE}2026-09-0{day}-120000.zip").write_bytes(b"x")
    for day in (4, 5):
        (folder / f"{MINE}2026-12-0{day}-120000Z.zip").write_bytes(b"x")
    plugin.pluginPrefs["backupKeep"] = "3"
    assert plugin._prune_backups(str(folder), PREFIX) == 2
    assert sorted(p.name for p in folder.iterdir()) == [
        f"{MINE}2026-09-03-120000.zip",
        f"{MINE}2026-12-04-120000Z.zip",
        f"{MINE}2026-12-05-120000Z.zip"]


def test_a_name_with_no_real_date_is_never_deleted(plugin, tmp_path):
    folder = tmp_path / "z2m"
    folder.mkdir()
    odd = f"{MINE}2026-13-45-999999Z.zip"
    (folder / odd).write_bytes(b"x")
    (folder / f"{MINE}2026-12-01-120000Z.zip").write_bytes(b"x")
    (folder / f"{MINE}2026-12-02-120000Z.zip").write_bytes(b"x")
    plugin.pluginPrefs["backupKeep"] = "1"
    assert plugin._prune_backups(str(folder), PREFIX) == 1
    assert sorted(p.name for p in folder.iterdir()) == [
        f"{MINE}2026-12-02-120000Z.zip", odd]


def test_the_file_just_saved_is_kept_even_if_another_looks_newer(plugin, tmp_path):
    """A wrong Mac clock must never make the plugin delete its new backup."""
    folder = tmp_path / "z2m"
    folder.mkdir()
    just_saved = f"{MINE}2026-12-07-120000Z.zip"
    from_the_future = f"{MINE}2027-06-01-120000Z.zip"
    for name in (just_saved, from_the_future):
        (folder / name).write_bytes(b"x")
    plugin.pluginPrefs["backupKeep"] = "1"
    plugin._prune_backups(str(folder), PREFIX, keep_name=just_saved)
    assert just_saved in {p.name for p in folder.iterdir()}


def test_a_half_written_backup_is_removed_after_an_hour(plugin, monkeypatch, tmp_path,
                                                        logs):
    folder = tmp_path / "z2m"
    folder.mkdir()
    two_hours_ago = time.time() - 7200
    stale = folder / f"{MINE}2026-12-06-030000Z.zip.part"
    stale_old_style = folder / f"{MINE}2026-11-01-030000.zip.part"
    fresh = folder / f"{MINE}2026-12-07-120000Z.zip.part"
    other_bridge = folder / f"zigbee2mqtt-backup-{GARAGE}-2026-12-06-030000Z.zip.part"
    not_ours = folder / "notes.zip.part"
    for path in (stale, stale_old_style, fresh, other_bridge, not_ours):
        path.write_bytes(b"network key")
    for path in (stale, stale_old_style, other_bridge, not_ours):
        os.utime(path, (two_hours_ago, two_hours_ago))
    _back_up(plugin, monkeypatch, folder, keep=10)
    names = {p.name for p in folder.iterdir()}
    assert stale.name not in names and stale_old_style.name not in names
    assert {fresh.name, other_bridge.name, not_ours.name} <= names
    removed = [m for m in logs.activity if "a backup left half-written" in m]
    assert len(removed) == 2, logs.activity
    assert not any("half-written" in m for m in logs.event_messages), \
        "tidying a leftover file is routine, not Event Log news"


@pytest.mark.parametrize("setting", ["Backups", "zigbee/backups",
                                     "/Library/x/Web Assets/public/backups"])
def test_a_folder_configure_would_refuse_falls_back_to_the_default(plugin, logs,
                                                                   setting):
    """The network key never goes to a relative or web-served folder."""
    default = os.path.join(os.path.dirname(indigo.server.getInstallFolderPath()),
                           "Zigbee2MQTT Backups")
    plugin.pluginPrefs["backupFolder"] = setting
    assert plugin._backup_folder() == default
    warned = [m for m in logs.at("WARNING") if "Backup Folder setting" in m]
    assert len(warned) == 1 and setting in warned[0] and default in warned[0]


def test_a_full_path_is_used_as_given(plugin, logs, tmp_path):
    plugin.pluginPrefs["backupFolder"] = str(tmp_path / "Zigbee Backups")
    assert plugin._backup_folder() == str(tmp_path / "Zigbee Backups")
    assert not logs.at("WARNING")


# ── 133: the default folder in the tests is the test's own ──────────────────

def _never_shared(path):
    """The folder must not sit straight in a shared temporary folder, where
    every run would share it. pytest's own folder may itself be under /tmp
    (it is on Linux, and so on GitHub), so only the folder's parent counts."""
    parent = os.path.dirname(os.path.realpath(path))
    shared = {os.path.realpath(top)
              for top in ("/tmp", "/private/tmp", "/var/tmp", "/private/var/tmp")}
    return parent not in shared


def test_the_default_backup_folder_is_in_this_tests_scratch(plugin, tmp_path_factory):
    """The default sits beside the install folder, which conftest puts in a
    folder of this test's own under pytest's temporary folder."""
    plugin.pluginPrefs["backupFolder"] = ""
    folder = plugin._backup_folder()
    servers = str(tmp_path_factory.getbasetemp() / "indigo-servers") + os.sep
    assert folder.startswith(servers), folder
    own = folder[len(servers):].split(os.sep)
    assert own[0].startswith("test") and own[0][4:].isdigit(), own
    assert own[1:] == ["Zigbee2MQTT Backups"], own
    assert _never_shared(folder), folder


def test_a_backup_with_no_folder_set_is_written_in_scratch(plugin, monkeypatch,
                                                           logs, tmp_path_factory):
    _back_up(plugin, monkeypatch, "", keep=3)
    folder = plugin._backup_folder()
    saved = [n for n in os.listdir(folder) if n.startswith(MINE)]
    assert len(saved) == 1, os.listdir(folder)
    assert folder.startswith(str(tmp_path_factory.getbasetemp()) + os.sep)
    assert os.stat(folder).st_mode & 0o777 == 0o700
    assert os.stat(os.path.join(folder, saved[0])).st_mode & 0o777 == 0o600
    assert any(folder in m for m in logs.event_messages if "Saved a backup" in m)


def test_the_stub_on_its_own_makes_a_folder_of_its_own(monkeypatch, tmp_path):
    """Outside the fixture, the stub makes a fresh folder where the system's
    temporary folder is, never a fixed one such as /tmp."""
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))
    monkeypatch.setattr(indigo.server, "install_folder", None)
    made = indigo.server.getInstallFolderPath()
    assert made.startswith(str(tmp_path) + os.sep), made
    assert os.path.basename(made) == "Indigo 2025.2"
    assert os.path.isdir(os.path.dirname(made))
