# -*- coding: utf-8 -*-
"""In remote mode a client must not choose files on the PC (open, Save As)."""
import ast
from pathlib import Path

import pytest

import tools.document_tools as module
from tools.document_tools import register_document_tools


@pytest.fixture
def docs(mock_mcp, mock_revit_get, mock_revit_post, monkeypatch):
    # monkeypatch restores _remote_mode and argv after each test.
    monkeypatch.setattr(module, "_remote_mode", False)
    monkeypatch.setattr(module.sys, "argv", ["main.py"])
    mock_revit_post.return_value = {"status": "success"}
    register_document_tools(mock_mcp, mock_revit_get, mock_revit_post)
    return mock_mcp.tools, mock_revit_post


async def test_remote_mode_refuses_open_without_calling_revit(docs, monkeypatch):
    tools, post = docs
    monkeypatch.setattr(module, "_remote_mode", True)
    result = await tools["open_document"](ctx=None, file_path="C:/secret/a.rvt")
    assert result.startswith("Error: open_document") and "network" in result
    assert "secret" not in result
    post.assert_not_called()


async def test_remote_host_in_argv_refuses_open(docs, monkeypatch):
    tools, post = docs
    monkeypatch.setattr(module.sys, "argv", ["main.py", "--http", "--host", "0.0.0.0"])
    result = await tools["open_document"](ctx=None, file_path="C:/p/a.rvt")
    assert result.startswith("Error:")
    post.assert_not_called()


async def test_remote_mode_refuses_save_as(docs, monkeypatch):
    tools, post = docs
    monkeypatch.setattr(module, "_remote_mode", True)
    result = await tools["save_document"](ctx=None, file_path="C:/elsewhere/b.rvt")
    assert result.startswith("Error: save_document") and "network" in result
    post.assert_not_called()


async def test_remote_mode_still_saves_in_place(docs, monkeypatch):
    tools, post = docs
    monkeypatch.setattr(module, "_remote_mode", True)
    await tools["save_document"](ctx=None)
    post.assert_called_once()
    assert post.call_args.args[0] == "/save_document/"


async def test_local_mode_opens_and_saves_as_before(docs):
    tools, post = docs
    await tools["open_document"](ctx=None, file_path="C:/p/a.rvt")
    await tools["save_document"](ctx=None, file_path="C:/p/b.rvt")
    routes = [call.args[0] for call in post.call_args_list]
    assert routes == ["/open_document/", "/save_document/"]


def test_main_enables_document_remote_mode_in_network_mode():
    tree = ast.parse(Path(__file__).resolve().parents[2].joinpath("main.py").read_text("utf-8"))
    remote_blocks = [node for node in ast.walk(tree) if isinstance(node, ast.If)
                     and ast.unparse(node.test) == "args.remote"]
    assert remote_blocks, "main.py has no `if args.remote:` block"
    body = ast.unparse(remote_blocks[0])
    assert "from tools.document_tools import set_remote_mode" in body
    assert "set_document_remote_mode(True)" in body
