import asyncio
import re

import main
from tools.instructions import SERVER_INSTRUCTIONS

# Claude Code truncates server instructions at 4096 characters.
CLAUDE_CODE_LIMIT = 4096


def _tool_names():
    return {tool.name for tool in asyncio.run(main.mcp.list_tools())}


def test_instructions_are_served():
    assert main.mcp.instructions == SERVER_INSTRUCTIONS


def test_instructions_fit_the_claude_code_limit():
    assert len(SERVER_INSTRUCTIONS) <= CLAUDE_CODE_LIMIT


def test_every_tool_named_in_the_instructions_exists():
    # Tool names are snake_case words with at least one underscore.
    named = set(re.findall(r"\b[a-z]+(?:_[a-z]+)+\b", SERVER_INSTRUCTIONS))
    named -= {"dry_run"}  # a parameter, not a tool
    missing = named - _tool_names()
    assert not missing, "instructions name tools that do not exist: {}".format(sorted(missing))
