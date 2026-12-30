# -*- coding: utf-8 -*-
"""Guard the MCP annotations of every registered tool.

Clients use readOnlyHint to auto-approve calls. A write tool that lands in
READ_ONLY (or a renamed tool that silently loses its hints) must fail here and
must make the manifest --check fail. Changing the snapshots below is meant to
be a deliberate, reviewed edit.
"""
import copy
import importlib.util
from pathlib import Path

import pytest

from main import mcp
from tools.registration import READ_ONLY

ROOT = Path(__file__).resolve().parents[2]

EXPECTED_READ_ONLY = {
    "audit_template",
    "check_render_materials",
    "check_sheets",
    "export_rooms",
    "export_schedule",
    "get_current_view_elements",
    "get_element_parameters",
    "get_revit_model_info",
    "get_revit_status",
    "get_revit_view",
    "get_selected_elements",
    "list_category_parameters",
    "list_families",
    "list_revit_views",
    "model_health_report",
    "phases_report",
    "quantities_by_rule",
    "room_finishes",
}

EXPECTED_OPEN_WORLD = {
    "execute_revit_code",
    "sync_with_central",
    "open_document",
    "save_document",
    "launch_revit",
    "import_parameters_from_csv",
    "export_sheets_pdf",
}

WRITE_PREFIXES = (
    "create_", "place_", "set_", "bulk_", "import_", "renumber_", "apply_",
    "tag_", "color_", "clear_", "open_", "save_", "close_", "sync_", "launch_",
    "execute_", "export_sheets",
)


async def _tools():
    return {tool.name: tool for tool in await mcp.list_tools()}


def _load_export_script():
    spec = importlib.util.spec_from_file_location(
        "export_mcp_manifest", ROOT / "scripts" / "export_mcp_manifest.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


async def test_every_tool_has_annotations():
    for name, tool in (await _tools()).items():
        assert tool.annotations is not None, name
        assert tool.annotations.readOnlyHint is not None, name
        assert tool.annotations.destructiveHint is not None, name
        assert tool.annotations.openWorldHint is not None, name


async def test_read_only_names_exist_as_registered_tools():
    tools = await _tools()
    assert sorted(READ_ONLY - set(tools)) == []


async def test_read_only_snapshot():
    tools = await _tools()
    actual = {name for name, tool in tools.items() if tool.annotations.readOnlyHint}
    assert actual == EXPECTED_READ_ONLY
    assert READ_ONLY == EXPECTED_READ_ONLY


async def test_open_world_snapshot_and_names_exist():
    tools = await _tools()
    assert sorted(EXPECTED_OPEN_WORLD - set(tools)) == []
    actual = {name for name, tool in tools.items() if tool.annotations.openWorldHint}
    assert actual == EXPECTED_OPEN_WORLD


async def test_read_only_and_destructive_are_opposites():
    for name, tool in (await _tools()).items():
        assert tool.annotations.readOnlyHint is (not tool.annotations.destructiveHint), name


async def test_write_named_tools_are_never_read_only():
    offenders = sorted(
        name for name, tool in (await _tools()).items()
        if name.startswith(WRITE_PREFIXES) and tool.annotations.readOnlyHint)
    assert offenders == []


async def test_manifest_records_annotations():
    module = _load_export_script()
    manifest = await module.build_manifest()
    tools = await _tools()
    assert [entry["name"] for entry in manifest["tools"]] == sorted(tools)
    for entry in manifest["tools"]:
        annotations = entry["annotations"]
        assert list(annotations) == [hint for hint in module.ANNOTATION_HINTS
                                     if hint in annotations]
        assert annotations["readOnlyHint"] is (entry["name"] in EXPECTED_READ_ONLY)
        assert annotations["openWorldHint"] is (entry["name"] in EXPECTED_OPEN_WORLD)


def _sample_manifest():
    return {
        "mcp_manifest_version": "1.0",
        "tools": [
            {"name": "list_families", "description": "Lists families.",
             "annotations": {"readOnlyHint": True, "destructiveHint": False,
                             "openWorldHint": False}},
            {"name": "set_parameter", "description": "Sets a parameter.",
             "annotations": {"readOnlyHint": False, "destructiveHint": True,
                             "openWorldHint": False}},
        ],
    }


def test_check_passes_on_identical_manifest():
    module = _load_export_script()
    assert module.manifest_differences(_sample_manifest(), _sample_manifest()) == []


@pytest.mark.parametrize("hint, value", [
    ("readOnlyHint", True),
    ("destructiveHint", False),
    ("openWorldHint", True),
])
def test_check_fails_when_an_annotation_changes(hint, value):
    module = _load_export_script()
    changed = _sample_manifest()
    changed["tools"][1]["annotations"][hint] = value
    differences = module.manifest_differences(_sample_manifest(), changed)
    assert len(differences) == 1
    assert differences[0].startswith("set_parameter.annotations")


def test_check_fails_when_annotations_are_missing_from_the_file():
    module = _load_export_script()
    old_format = copy.deepcopy(_sample_manifest())
    for entry in old_format["tools"]:
        del entry["annotations"]
    assert module.manifest_differences(old_format, _sample_manifest()) != []


def test_check_reports_added_and_removed_tools():
    module = _load_export_script()
    changed = _sample_manifest()
    changed["tools"].pop()
    differences = module.manifest_differences(_sample_manifest(), changed)
    assert differences == ["tool only in the file: set_parameter"]
