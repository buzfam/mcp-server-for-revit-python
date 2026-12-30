# -*- coding: utf-8 -*-
"""Startup tasks: settings, opt-in rule for the network server, lock, actions."""
import ast
import os
from pathlib import Path

import pytest

from revit_mcp import autostart

ROOT = Path(__file__).resolve().parents[2]


def test_settings_default_to_empty_and_round_trip(tmp_path):
    path = str(tmp_path / "sub" / "settings.json")
    assert autostart.read_settings(path) == {}
    autostart.write_setting("auto_update", False, path)
    autostart.write_setting("auto_start_remote", True, path)
    assert autostart.read_settings(path) == {"auto_update": False, "auto_start_remote": True}


def test_corrupt_settings_read_as_empty(tmp_path):
    path = tmp_path / "settings.json"
    path.write_text("{not json")
    assert autostart.read_settings(str(path)) == {}
    path.write_text("[1, 2]")
    assert autostart.read_settings(str(path)) == {}


def test_auto_update_is_on_unless_turned_off():
    assert autostart.auto_update_enabled({})
    assert autostart.auto_update_enabled({"auto_update": True})
    assert not autostart.auto_update_enabled({"auto_update": False})


@pytest.mark.parametrize("settings, has_token, expected", [
    ({}, False, False),   # fresh install: never opens a network port on its own
    ({}, True, True),     # remote access was set up once on this PC
    ({"auto_start_remote": False}, True, False),
    ({"auto_start_remote": True}, False, True),
    ({"auto_start_remote": "yes"}, True, False),  # only a real true turns it on
])
def test_auto_start_rule(settings, has_token, expected):
    assert autostart.auto_start_enabled(settings, has_token) is expected


def test_lock_is_fresh_only_for_a_recent_lock(tmp_path):
    path = str(tmp_path / "autostart.lock")
    assert not autostart.lock_is_fresh(path)
    autostart.take_lock(path)
    assert autostart.lock_is_fresh(path)
    old = os.path.getmtime(path) - autostart.LOCK_SECONDS - 1
    os.utime(path, (old, old))
    assert not autostart.lock_is_fresh(path)


@pytest.mark.parametrize("running, stale, wanted, action", [
    (False, False, True, "start"),
    (False, False, False, "none"),
    (True, False, True, "none"),
    (True, True, True, "restart"),
    (True, True, False, "restart"),  # started by hand on old code: still refresh it
    (True, False, False, "none"),    # never stops a server someone started by hand
])
def test_server_action(running, stale, wanted, action):
    assert autostart.server_action(running, stale, wanted) == action


def test_startup_runs_the_tasks_in_the_background_after_pairing():
    source = (ROOT / "startup.py").read_text("utf-8")
    tree = ast.parse(source)
    calls = [ast.unparse(node.func) for node in ast.walk(tree) if isinstance(node, ast.Call)]
    assert "run_in_background" in calls
    assert source.index("auto_pair()") < source.index("run_in_background(")
    assert source.index("register_routes()\n") < source.index("run_in_background(")
