# -*- coding: utf-8 -*-
"""launch_revit is refused in remote mode (no approval dialog, no disk probing)."""
import json

import pytest

import tools.launch_tools as module
from tools.launch_tools import register_launch_tools

INSTALLS = [{"year": "2025", "path": "C:/Revit2025/Revit.exe"}]


@pytest.fixture
def launch(mock_mcp, mock_revit_get, monkeypatch):
    # monkeypatch restores _remote_mode and argv after each test.
    monkeypatch.setattr(module, "_remote_mode", False)
    monkeypatch.setattr(module.sys, "argv", ["main.py"])
    calls = {"isfile": [], "popen": []}

    def fake_isfile(path):
        calls["isfile"].append(path)
        return True

    def fake_popen(cmd, *args, **kwargs):
        calls["popen"].append(cmd)

    async def fake_wait(revit_get, ctx, timeout):
        return True, {"status": "active"}

    monkeypatch.setattr(module.os.path, "isfile", fake_isfile)
    monkeypatch.setattr(module.subprocess, "Popen", fake_popen)
    monkeypatch.setattr(module, "_find_revit_installations", lambda: INSTALLS)
    monkeypatch.setattr(module, "_wait_for_revit_ready", fake_wait)
    register_launch_tools(mock_mcp, mock_revit_get)
    return mock_mcp.tools, calls


async def test_remote_mode_refuses_before_disk_and_popen(launch, monkeypatch):
    tools, calls = launch
    monkeypatch.setattr(module, "_remote_mode", True)
    result = json.loads(await tools["launch_revit"](ctx=None, file_path="C:/secret/a.rvt"))
    assert result["status"] == "error"
    assert "network" in result["error"] and "approval dialog" in result["error"]
    assert "secret" not in result["error"]
    assert calls == {"isfile": [], "popen": []}


async def test_remote_host_in_argv_refuses(launch, monkeypatch):
    tools, calls = launch
    monkeypatch.setattr(module.sys, "argv", ["main.py", "--http", "--host", "0.0.0.0"])
    result = json.loads(await tools["launch_revit"](ctx=None))
    assert result["status"] == "error" and "network" in result["error"]
    assert calls == {"isfile": [], "popen": []}


async def test_local_mode_launches_as_before(launch):
    tools, calls = launch
    result = json.loads(await tools["launch_revit"](ctx=None, file_path="C:/p/a.rvt"))
    assert result["status"] == "success"
    assert calls["isfile"] == ["C:/p/a.rvt"]
    assert calls["popen"] == [["C:/Revit2025/Revit.exe", "C:/p/a.rvt"]]


async def test_installations_still_listed_in_remote_mode(launch, mock_mcp, mock_revit_get,
                                                        monkeypatch):
    from tools.status_tools import register_status_tools
    register_status_tools(mock_mcp, mock_revit_get)
    monkeypatch.setattr(module, "_remote_mode", True)
    mock_revit_get.return_value = {"status": "active", "health": "healthy"}
    result = json.loads(await mock_mcp.tools["get_revit_status"](
        include_installations=True, ctx=None))
    assert result["installations"] == INSTALLS and result["installation_count"] == 1


def test_set_remote_mode(monkeypatch):
    monkeypatch.setattr(module, "_remote_mode", False)
    monkeypatch.setattr(module.sys, "argv", ["main.py"])
    assert module.launch_allowed()
    module.set_remote_mode(True)
    assert module._remote_mode is True and not module.launch_allowed()


def test_main_turns_off_launch_before_serving_on_the_network():
    import ast
    from pathlib import Path
    source = (Path(__file__).resolve().parents[2] / "main.py").read_text(encoding="utf-8")
    tree = ast.parse(source)
    main_fn = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "main")
    remote_branch = next(n for n in ast.walk(main_fn) if isinstance(n, ast.If)
                         and ast.unparse(n.test) == "args.remote")
    imports = [n for n in ast.walk(remote_branch) if isinstance(n, ast.ImportFrom)
               and n.module == "tools.launch_tools"]
    assert imports
    alias = imports[0].names[0]
    assert alias.name == "set_remote_mode"
    calls = [ast.unparse(c) for c in ast.walk(remote_branch) if isinstance(c, ast.Call)]
    assert "{}(True)".format(alias.asname or alias.name) in calls
