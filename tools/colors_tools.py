# -*- coding: utf-8 -*-
"""Color tools"""

from mcp.server.fastmcp import Context
from typing import Dict, Any, Optional, List
from .utils import format_response


def register_colors_tools(mcp, revit_get, revit_post, revit_image=None):
    """Register color tools with the MCP server."""

    @mcp.tool()
    async def color_splash(
        category_name: str,
        parameter_name: Optional[str] = None,
        use_gradient: bool = False,
        custom_colors: Optional[List[str]] = None,
        clear: bool = False,
        ctx: Context = None,
    ) -> str:
        """
        Color elements in a category based on parameter values, or clear those colors.

        Elements with the same parameter value get the same color (graphic
        overrides by element). The overrides go to the active view AND to
        every other non-template view of the same view type (e.g. all floor
        plans), not only the active one. clear=true removes the overrides of
        that category the same way. Use list_category_parameters to find
        parameter names. Each call asks for approval in Revit and is one
        undo step.

        Args:
            category_name: Category name as shown in Revit (e.g. "Paredes", "Portas").
            parameter_name: Parameter whose value picks the color (e.g. "Marca",
                "Nome do tipo"). Required unless clear=true.
            use_gradient: Gradient instead of distinct colors (default false).
            custom_colors: Colors in hex, e.g. ["#FF0000", "#00FF00"].
            clear: Remove the color overrides of category_name instead of
                coloring (default false); then give only category_name.
        """
        try:
            if clear:
                extra = [name for name, value in (
                    ("parameter_name", parameter_name), ("custom_colors", custom_colors),
                    ("use_gradient", use_gradient or None)) if value is not None]
                if extra:
                    return "Error: with clear=true give only category_name (remove {})".format(
                        ", ".join(extra))
                if ctx:
                    await ctx.info("Clearing color overrides for {} elements".format(
                        category_name))
                response = await revit_post("/clear_colors/", {"category_name": category_name},
                                            ctx)
                return format_response(response)

            if not parameter_name:
                return "Error: parameter_name is required (or pass clear=true to remove colors)"
            data = {
                "category_name": category_name,
                "parameter_name": parameter_name,
                "use_gradient": use_gradient,
            }

            if custom_colors:
                data["custom_colors"] = custom_colors

            if ctx:
                await ctx.info(
                    "Color splashing {} elements by {}".format(
                        category_name, parameter_name
                    )
                )
            response = await revit_post("/color_splash/", data, ctx, timeout=60.0)
            return format_response(response)

        except Exception as e:
            error_msg = "Error {} colors: {}".format("clearing" if clear else "applying", str(e))
            if ctx:
                await ctx.error(error_msg)
            return error_msg

    @mcp.tool()
    async def list_category_parameters(category_name: str, ctx: Context = None) -> str:
        """
        Get available parameters for elements in a category

        This tool helps you discover what parameters are available for coloring
        by listing all parameters found on elements in the specified category.

        Args:
            category_name: Name of the category to check parameters for (e.g., "Walls", "Doors")
            ctx: MCP context for logging

        Returns:
            List of available parameters with their types and sample values
        """
        try:
            data = {"category_name": category_name}

            if ctx:
                await ctx.info(
                    "Getting available parameters for {} category".format(category_name)
                )
            response = await revit_post("/list_category_parameters/", data, ctx)
            return format_response(response)

        except Exception as e:
            error_msg = "Error listing category parameters: {}".format(str(e))
            if ctx:
                await ctx.error(error_msg)
            return error_msg
