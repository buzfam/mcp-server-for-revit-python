"""The tool-selection eval cases must match the tools the server registers (no network)."""
import importlib.util
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]


def _load_eval():
    spec = importlib.util.spec_from_file_location(
        "eval_tool_selection", ROOT / "scripts" / "eval_tool_selection.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


evaluation = _load_eval()


@pytest.fixture(scope="module")
def tools():
    return evaluation.load_server_tools()


def test_cases_match_current_tools(tools):
    cases = evaluation.load_cases(evaluation.DEFAULT_CASES)
    assert len(cases) >= 30
    assert evaluation.check_cases(cases, tools) == []


def test_check_cases_reports_unknown_tool_and_argument(tools):
    cases = [
        {"id": "a", "prompt": "x", "expected_tool": "no_such_tool"},
        {"id": "b", "prompt": "x", "expected_tool": "list_families",
         "expected_args": {"no_such_arg": 1}},
        {"id": "b", "prompt": "x", "expected_tool": "tag_elements",
         "expected_args": {"category": {"bogus": 1}}},
    ]
    problems = evaluation.check_cases(cases, tools)
    assert any("no_such_tool" in p for p in problems)
    assert any("no_such_arg" in p for p in problems)
    assert any("duplicate id" in p for p in problems)
    assert any("matcher" in p for p in problems)


def test_api_tool_format(tools):
    api_tools = evaluation.to_api_tools(tools)
    assert {"name", "description", "input_schema"} == set(api_tools[0])
    assert len(api_tools) == len(tools)


def test_args_use_schema_default_and_matchers():
    schema = {"type": "object", "required": ["target"], "properties": {
        "target": {"type": "string"}, "dry_run": {"type": "boolean", "default": True},
        "start": {"type": "integer", "default": 1},
        "file_path": {"anyOf": [{"type": "string"}, {"type": "null"}], "default": None}}}
    expected = {"dry_run": True, "target": {"contains": ["janela", "window"]},
                "file_path": {"absent": True}}
    ok, failures = evaluation.check_args({"target": "Janelas"}, schema, expected)
    assert ok, failures
    ok, failures = evaluation.check_args({"target": "Térreo", "dry_run": False}, schema, expected)
    assert not ok and len(failures) == 2
    assert evaluation.match_value("Pavimento Térreo", True, {"contains": "terreo"})
    assert evaluation.match_value(2.6, True, 2.6)
    assert not evaluation.match_value(1, True, True)


def test_score_counts_missing_call_and_schema_errors(tools):
    by_name = {t["name"]: t for t in tools}
    case = {"id": "x", "prompt": "x", "expected_tool": "renumber_elements",
            "expected_args": {"dry_run": True}}
    assert evaluation.score(case, None, by_name)["no_tool"] is True
    result = evaluation.score(case, {"name": "renumber_elements", "input": {}}, by_name)
    assert result["tool_ok"] and result["args_ok"] and not result["schema_ok"]
    result = evaluation.score(case, {"name": "execute_revit_code", "input": {"code": "x"}}, by_name)
    assert not result["tool_ok"] and result["schema_ok"]
