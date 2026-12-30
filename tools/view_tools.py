# -*- coding: utf-8 -*-
"""View-related tools for capturing and listing Revit views"""

import json
from typing import Optional

from mcp.server.fastmcp import Context
from .utils import format_response

# Groups returned by the /list_views/ route, in its order.
VIEW_GROUPS = ("floor_plans", "ceiling_plans", "elevations", "sections", "3d_views",
               "drafting_views", "schedules", "other")
MAX_VIEW_LIMIT = 5000


def _filter_views(views_by_type, view_type, contains, limit):
    """Filter the route's {group: [names]} by group and name, then cap at limit."""
    needle = contains.casefold() if contains else None
    groups = [view_type] if view_type else (
        list(VIEW_GROUPS) + [g for g in views_by_type if g not in VIEW_GROUPS])
    views, total, returned = {}, 0, 0
    for group in groups:
        names = [name for name in views_by_type.get(group) or []
                 if needle is None or needle in str(name).casefold()]
        total += len(names)
        kept = names[:max(0, limit - returned)]
        returned += len(kept)
        if kept:
            views[group] = kept
    return {"views": views, "total": total, "returned": returned,
            "truncated": returned < total}


def register_view_tools(mcp, revit_get, revit_post, revit_image):
    """Register view-related tools"""

    @mcp.tool()
    async def get_revit_view(view_name: str, ctx: Context = None):
        """Export a specific Revit view as an image.

        Args:
            view_name: Exact view name, as listed by list_revit_views. If not
                found, the error lists available view names.
        """
        return await revit_image(f"/get_view/{view_name}", ctx)

    @mcp.tool()
    async def list_revit_views(
        current_view: bool = True,
        view_type: Optional[str] = None,
        contains: Optional[str] = None,
        limit: int = 200,
        ctx: Context = None,
    ) -> str:
        """
        List the model's views by type and describe the active view.

        Returns JSON with "current_view" (the active view: name, id, type,
        scale, detail level, crop box, view family type, discipline, template
        status) and "views" (view names grouped by type), with "total" (views
        matching the filters), "returned" and "truncated". Templates and
        internal views are left out. If one part fails, the other is returned
        with "current_view_error" or "views_error".

        Args:
            current_view: Include the active view's details (default true).
            view_type: Only one group: floor_plans, ceiling_plans, elevations,
                sections, 3d_views, drafting_views, schedules or other.
            contains: Case-insensitive substring of the view name.
            limit: Maximum number of view names returned (default 200).
        """
        if view_type is not None and view_type not in VIEW_GROUPS:
            return "Error: view_type must be one of {}".format(", ".join(VIEW_GROUPS))
        if (not isinstance(limit, int) or isinstance(limit, bool)
                or not 1 <= limit <= MAX_VIEW_LIMIT):
            return "Error: limit must be a whole number from 1 to {}".format(MAX_VIEW_LIMIT)

        result = {}
        errors = []  # format_response text of each failed route
        if current_view:
            if ctx:
                await ctx.info("Getting current view information...")
            info = await revit_get("/current_view_info/", ctx)
            if isinstance(info, dict) and info.get("status") == "success":
                result["current_view"] = info.get("view_info", {})
            else:
                result["current_view_error"] = format_response(info)
                errors.append(result["current_view_error"])

        response = await revit_get("/list_views/", ctx)
        if isinstance(response, dict) and response.get("status") == "success":
            result.update(_filter_views(response.get("views_by_type") or {},
                                        view_type, contains, limit))
        else:
            result["views_error"] = format_response(response)
            errors.append(result["views_error"])

        if "views" not in result and "current_view" not in result:
            # Nothing worked: a plain error, as the separate calls returned.
            return "\n".join(errors)
        return json.dumps(result, indent=2, ensure_ascii=False)

    @mcp.tool()
    async def get_current_view_elements(
        limit: int = 5000,
        include_levels: bool = False,
        include_location: bool = False,
        ctx: Context = None,
    ) -> str:
        """
        Get elements visible in the currently active view in Revit.

        Returns per element: element_id, name, category, category_id.
        Also returns category_counts (always for ALL elements, even if truncated).

        If the response contains truncated=true, not all elements were returned.
        Check total_elements vs returned_elements and increase limit if needed.

        Args:
            limit: Maximum number of elements to return (default 5000).
            include_levels: Include level name and level_id per element. Default false.
            include_location: Include location geometry (point or curve). Default false.
        """
        if ctx:
            await ctx.info("Getting elements in current view...")
        data = {
            "limit": limit,
            "include_levels": include_levels,
            "include_location": include_location,
        }
        response = await revit_post("/current_view_elements/", data, ctx)
        return format_response(response)
