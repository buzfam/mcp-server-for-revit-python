# -*- coding: utf-8 -*-
"""The documentation of every tool must reach the model.

The public description starts with the catalog summary and carries the
wrapper docstring's body (workflow, item formats, units); every argument of
the inputSchema carries the text of the docstring's Args section.
"""
import json
import re

from main import mcp
from tools.catalog import TOOL_DESCRIPTIONS
from tools.registration import argument_descriptions, public_description

# A tool description above this size costs context on every request.
MAX_DESCRIPTION = 2500
# Words that look like a tool call (verb_...) but name something else.
NOT_TOOLS = {"export_settings", "import_report", "tag_ids"}
TOOL_LIKE = re.compile(
    r"\b(?:get|list|create|place|set|bulk|export|check|apply|tag|clear|execute|"
    r"launch|open|close|save|sync|renumber|import|audit)_[a-z0-9_]+\b")


async def _tools():
    return await mcp.list_tools()


async def test_description_starts_with_catalog_summary_and_has_body():
    tools = await _tools()
    assert {tool.name for tool in tools} == set(TOOL_DESCRIPTIONS)
    for tool in tools:
        summary = TOOL_DESCRIPTIONS[tool.name]
        assert tool.description.startswith(summary), tool.name
        assert len(tool.description) < MAX_DESCRIPTION, (tool.name, len(tool.description))
        assert "Args:" not in tool.description, tool.name
        assert "\n    ctx:" not in tool.description, tool.name


async def test_workflow_details_reach_the_model():
    tools = {tool.name: tool for tool in await _tools()}
    walls = tools["create_walls"]
    assert "dry_run=true" in walls.description
    assert "METERS" in walls.description
    assert '{"start": [0, 0], "end": [5, 0]}' in walls.inputSchema["properties"]["walls"]["description"]
    assert "get_element_parameters first" in tools["bulk_set_parameters"].description


async def test_every_argument_has_a_description():
    missing = []
    for tool in await _tools():
        properties = tool.inputSchema.get("properties", {})
        assert "ctx" not in properties, tool.name
        for name, schema in properties.items():
            if not (schema.get("description") or "").strip():
                missing.append("{}.{}".format(tool.name, name))
    assert missing == []


async def test_tools_cited_in_documentation_exist():
    tools = await _tools()
    names = {tool.name for tool in tools}
    arguments = set()
    for tool in tools:
        arguments |= set(tool.inputSchema.get("properties", {}))
    unknown = set()
    for tool in tools:
        text = tool.description + json.dumps(tool.inputSchema, ensure_ascii=False)
        for word in TOOL_LIKE.findall(text):
            if word not in names and word not in arguments and word not in NOT_TOOLS:
                unknown.add("{} -> {}".format(tool.name, word))
    assert unknown == set()


def test_docstring_parsing():
    doc = '''
    Summary line that the catalog replaces,
    still the summary paragraph.

    Body paragraph with dry_run=true.

    Notes:
        Kept, it is not an argument section.

    Args:
        first: One line.
        second: Spans
            two lines.
        **extra: Keyword arguments.
        ctx: MCP context.

    Returns:
        Dropped.
    '''
    args = argument_descriptions(doc)
    assert args == {"first": "One line.", "second": "Spans two lines.",
                    "extra": "Keyword arguments.", "ctx": "MCP context."}
    description = public_description("list_families", doc)
    assert description.startswith(TOOL_DESCRIPTIONS["list_families"] + "\n\nBody paragraph")
    assert "Summary line" not in description
    assert "Notes:\n    Kept" in description
    assert "Dropped" not in description and "One line" not in description
    assert public_description("list_families", None) == TOOL_DESCRIPTIONS["list_families"]
