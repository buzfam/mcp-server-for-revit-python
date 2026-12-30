# -*- coding: utf-8 -*-
"""Status and model information tools"""

import json
from typing import List, Literal, Optional

from mcp.server.fastmcp import Context
from . import launch_tools
from .utils import format_response

# Extra sections of get_revit_model_info and the read-only route behind each.
MODEL_INFO_EXTRAS = {
    "levels": "/list_levels/",
    "family_categories": "/list_family_categories/",
}


def _extra_section(name, response):
    """(key, value) to add for one extra section of get_revit_model_info."""
    if isinstance(response, dict) and response.get("status") == "success":
        return name, response.get("levels" if name == "levels" else "categories")
    return name + "_error", format_response(response)


def register_status_tools(mcp, revit_get):
    """Register status-related tools"""

    @mcp.tool()
    async def get_revit_status(include_installations: bool = False,
                               ctx: Context = None) -> str:
        """
        Check if the Revit MCP API is active and responding.

        With include_installations=true it also lists the Revit versions
        installed on this PC (year and Revit.exe path, read locally from the
        Windows registry and Program Files, without Revit), e.g. before
        launch_revit. Then the answer is JSON with "revit_status" (or
        "revit_status_error" when Revit is closed or not responding) and
        "installations"; the installations come back even if Revit is closed.

        Args:
            include_installations: Also list installed Revit versions (default false).
        """
        response = await revit_get("/status/", ctx, timeout=10.0)
        if not include_installations:
            return format_response(response)

        result = {}
        if isinstance(response, dict) and response.get("status") == "active":
            result["revit_status"] = response
        else:
            result["revit_status_error"] = format_response(response)
        result.update(launch_tools.installations_report())
        return json.dumps(result, indent=2, ensure_ascii=False)

    @mcp.tool()
    async def get_revit_model_info(
        include: Optional[List[Literal["levels", "family_categories"]]] = None,
        ctx: Context = None,
    ) -> str:
        """
        Get comprehensive information about the current Revit model.

        Always returns project info, element counts by category, warnings,
        levels (name and elevation in feet), rooms, view and sheet counts and
        linked models. include adds detail from other read-only calls:
        "levels" adds each level's element id (and elevation in feet) as
        "levels"; "family_categories" adds the categories of loaded families
        with their type counts as "family_categories". If an extra part fails,
        the rest is returned with "<part>_error".

        Args:
            include: Extra sections, any of "levels" and "family_categories".
        """
        extras = list(dict.fromkeys(include or []))
        unknown = [name for name in extras if name not in MODEL_INFO_EXTRAS]
        if unknown:
            return "Error: include accepts only {} (got {})".format(
                ", ".join(MODEL_INFO_EXTRAS), ", ".join(map(str, unknown)))
        response = await revit_get("/model_info/", ctx)
        if not extras:
            return format_response(response)

        if isinstance(response, dict) and response.get("status") == "success":
            result = dict(response)
        else:
            result = {"model_info_error": format_response(response)}
        for name in extras:
            key, value = _extra_section(name, await revit_get(MODEL_INFO_EXTRAS[name], ctx))
            result[key] = value
        return json.dumps(result, indent=2, ensure_ascii=False, default=str)
