"""Keep public tool descriptions and local consent checks consistent.

What the model sees for each tool is built here, in one place:

* the tool description is the one-line summary from ``tools/catalog.py``
  (the single source of the summary, also used by the Autodesk manifest)
  followed by the wrapper docstring's body (workflow, item formats, units,
  which tool to call before or after), without its summary paragraph and
  without its ``Args:``/``Returns:`` sections;
* each documented argument in the docstring's Google-style ``Args:`` section
  becomes the ``description`` of that property in the tool's inputSchema.
"""
import inspect
import re
from functools import wraps
from typing import Annotated

from mcp.types import ToolAnnotations
from pydantic import Field
from revit_mcp.pairing import get_token, PairingError
from .catalog import TOOL_DESCRIPTIONS

READ_ONLY = {
    "get_revit_status", "get_revit_model_info", "get_revit_view",
    "list_revit_views", "get_current_view_elements",
    "list_families", "list_category_parameters",
    "get_selected_elements", "get_element_parameters",
    "model_health_report", "export_schedule", "export_rooms",
    "audit_template", "check_sheets", "check_render_materials", "room_finishes",
    "quantities_by_rule",
    "phases_report",
}

# Docstring sections left out of the public description: arguments go to the
# inputSchema, and return values are described in the body when they matter.
_HIDDEN_SECTIONS = {"args", "arguments", "parameters", "returns", "raises"}
_SECTION = re.compile(r"^([A-Za-z]+):\s*$")
_ARGUMENT = re.compile(r"^(\*{0,2}\w+)(?:\s*\([^)]*\))?:\s*(.*)$")


def _split_docstring(docstring):
    """Return (body, args) from a Google-style docstring.

    body is the docstring without its summary paragraph and hidden sections;
    args maps each argument name to its (possibly multi-line) description.
    A section runs from its ``Name:`` line until the next non-blank line
    that is not indented.
    """
    lines = inspect.cleandoc(docstring or "").splitlines()
    # The summary paragraph (up to the first blank line) is replaced by the
    # catalog sentence.
    while lines and lines[0].strip():
        lines.pop(0)
    body, args = [], {}
    section = None
    current = None
    for line in lines:
        header = _SECTION.match(line)
        if header:
            section = header.group(1).lower()
            current = None
            if section not in _HIDDEN_SECTIONS:
                section = None
                body.append(line)
            continue
        if section and line.strip() and not line[0].isspace():
            section = None
        if section is None:
            body.append(line)
            continue
        if section not in ("args", "arguments", "parameters") or not line.strip():
            continue
        text = line.strip()
        indent = len(line) - len(line.lstrip())
        argument = _ARGUMENT.match(text)
        if argument and (current is None or indent <= current[1]):
            name = argument.group(1).lstrip("*")
            args[name] = [argument.group(2)]
            current = (name, indent)
        elif current is not None:
            args[current[0]].append(text)
    body_text = re.sub(r"\n{3,}", "\n\n", "\n".join(body)).strip()
    return body_text, {name: " ".join(part for part in parts if part).strip()
                       for name, parts in args.items()}


def public_description(name, docstring):
    """Catalog summary + docstring body (no summary, Args or Returns)."""
    body, _ = _split_docstring(docstring)
    summary = TOOL_DESCRIPTIONS[name]
    return summary + ("\n\n" + body if body else "")


def argument_descriptions(docstring):
    """Map each argument documented in the docstring's Args to its text."""
    return _split_docstring(docstring)[1]


def _described_signature(function):
    """Signature of function whose parameters carry their Args description.

    FastMCP builds the inputSchema from the signature with pydantic, so an
    ``Annotated[..., Field(description=...)]`` annotation becomes the
    property's "description". Context parameters are left untouched (FastMCP
    removes them from the schema).
    """
    signature = inspect.signature(function, eval_str=True)
    descriptions = argument_descriptions(function.__doc__)
    parameters = []
    for parameter in signature.parameters.values():
        text = descriptions.get(parameter.name)
        if text and parameter.annotation is not inspect.Parameter.empty:
            parameter = parameter.replace(
                annotation=Annotated[parameter.annotation, Field(description=text)])
        parameters.append(parameter)
    return signature.replace(parameters=parameters)


class ReviewedTools:
    def __init__(self, server):
        self.server = server

    def tool(self, **kwargs):
        def register(function):
            @wraps(function)
            async def paired_tool(*args, **arguments):
                try:
                    get_token()
                except PairingError as error:
                    return "Error: " + str(error)
                return await function(*args, **arguments)

            name = function.__name__
            paired_tool.__signature__ = _described_signature(function)
            kwargs["description"] = public_description(name, function.__doc__)
            kwargs["annotations"] = ToolAnnotations(
                readOnlyHint=name in READ_ONLY,
                destructiveHint=name not in READ_ONLY,
                openWorldHint=name in {"execute_revit_code", "sync_with_central",
                                       "open_document", "save_document", "launch_revit",
                                       "import_parameters_from_csv",
                                       "export_sheets_pdf"},
            )
            return self.server.tool(**kwargs)(paired_tool)
        return register
