# -*- coding: utf-8 -*-
"""Family and placement tools"""

from mcp.server.fastmcp import Context
from typing import Any, Dict, Optional
from .utils import format_response


def register_family_tools(mcp, revit_get, revit_post):
    """Register family-related tools"""

    @mcp.tool()
    async def place_family(
        family_name: str,
        type_name: Optional[str] = None,
        x: float = 0.0,
        y: float = 0.0,
        z: float = 0.0,
        rotation: float = 0.0,
        level_name: Optional[str] = None,
        properties: Optional[Dict[str, Any]] = None,
        ctx: Context = None,
    ) -> str:
        """Place a family instance at a specified location in the Revit model.

        Coordinates are Revit internal units (FEET), not meters, from the
        internal origin. Family and type names must match exactly (use
        list_families). For doors and windows in walls prefer
        place_hosted_families (meters, picks the host wall).

        Args:
            family_name: Exact family name as loaded in the model.
            type_name: Exact type name. Default: the first type found.
            x: X coordinate in feet.
            y: Y coordinate in feet.
            z: Z coordinate in feet.
            rotation: Rotation around the vertical axis, in degrees.
            level_name: Exact level name to host the instance. Default: no level.
            properties: Instance parameters to set, {"name": value}; numeric
                values are raw Revit internal units (lengths in feet).
                Parameters that are missing or read-only are reported, not fatal.
        """
        data = {
            "family_name": family_name,
            "type_name": type_name,
            "location": {"x": x, "y": y, "z": z},
            "rotation": rotation,
            "level_name": level_name,
            "properties": properties or {},
        }
        response = await revit_post("/place_family/", data, ctx)
        return format_response(response)

    @mcp.tool()
    async def list_families(
        contains: Optional[str] = None, limit: int = 50, ctx: Context = None
    ) -> str:
        """Get a flat list of available family types in the current Revit model.

        Args:
            contains: Case-insensitive substring of the family or type name.
            limit: Maximum number of family types returned (default 50).
        """
        data = {"limit": limit}
        if contains:
            data["contains"] = contains
        result = await revit_post("/list_families/", data, ctx)
        return format_response(result)
