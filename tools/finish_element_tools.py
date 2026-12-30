# -*- coding: utf-8 -*-
"""Finish floors and ceilings from room boundaries (spec 020)"""

import math
from mcp.server.fastmcp import Context
from typing import List, Literal, Optional
from .utils import format_response

MAX_ROOMS = 200
BOUNDARY_LOCATIONS = ("finish", "center")
MAX_FLOOR_OFFSET_M = 5.0
MAX_CEILING_HEIGHT_M = 10.0
KINDS = ("floor", "ceiling")
ROUTES = {"floor": "/create_floors_from_rooms/", "ceiling": "/create_ceilings_from_rooms/"}


def _is_number(value):
    return (isinstance(value, (int, float)) and not isinstance(value, bool)
            and math.isfinite(value))


def _selection_payload(room_numbers, room_ids, level):
    """(payload, error) for the room selection shared by both kinds."""
    if room_numbers is not None and room_ids is not None:
        return None, "Error: give room_numbers or room_ids, not both"
    if room_numbers is None and room_ids is None and level is None:
        return None, "Error: give room_numbers, room_ids or level to choose the rooms"
    data = {}
    if room_numbers is not None:
        if not room_numbers:
            return None, "Error: room_numbers must not be empty"
        if len(room_numbers) > MAX_ROOMS:
            return None, "Error: at most {} rooms per call, got {}".format(
                MAX_ROOMS, len(room_numbers))
        numbers = []
        for number in room_numbers:
            if isinstance(number, int) and not isinstance(number, bool):
                number = str(number)
            if not isinstance(number, str) or not number.strip():
                return None, "Error: room_numbers must be room numbers (text)"
            numbers.append(number)
        data["room_numbers"] = numbers
    if room_ids is not None:
        if not room_ids:
            return None, "Error: room_ids must not be empty"
        if len(room_ids) > MAX_ROOMS:
            return None, "Error: at most {} rooms per call, got {}".format(
                MAX_ROOMS, len(room_ids))
        if not all(isinstance(v, int) and not isinstance(v, bool) for v in room_ids):
            return None, "Error: room_ids must be integers"
        data["room_ids"] = list(room_ids)
    if level is not None:
        if not isinstance(level, str) or not level.strip():
            return None, "Error: level must be a non-empty name"
        data["level"] = level
    return data, None


def _common_error(type_key, type_name, boundary_location, expected_count):
    if expected_count is not None and (not isinstance(expected_count, int)
                                       or isinstance(expected_count, bool) or expected_count < 0):
        return "Error: expected_count must be a whole number >= 0"
    if type_name is not None and (not isinstance(type_name, str) or not type_name.strip()):
        return "Error: {} must be a non-empty name".format(type_key)
    if boundary_location not in BOUNDARY_LOCATIONS:
        return "Error: boundary_location must be one of {}".format(", ".join(BOUNDARY_LOCATIONS))
    return None


def register_finish_element_tools(mcp, revit_get, revit_post):
    """Register the floor/ceiling-from-room tool with the MCP server."""

    @mcp.tool()
    async def create_floors_ceilings_from_rooms(
        kind: Literal["floor", "ceiling"],
        room_numbers: Optional[List[str]] = None,
        room_ids: Optional[List[int]] = None,
        level: Optional[str] = None,
        type_name: Optional[str] = None,
        offset_m: Optional[float] = None,
        height_m: Optional[float] = None,
        boundary_location: str = "finish",
        skip_existing: bool = True,
        dry_run: bool = True,
        expected_count: Optional[int] = None,
        ctx: Context = None,
    ) -> str:
        """
        Create one finish floor or one ceiling per room, on the room boundary.

        Use it so room_finishes and quantities_by_rule measure modeled floors
        and ceilings (ceilings also give the height for wall areas). One call
        creates one kind: for floors and ceilings, call it twice.

        Choose the rooms with room_numbers (optionally with level), room_ids,
        or level alone (every placed room on that level); at most 200 rooms.
        Rooms that cannot get one are listed in "skipped" with a reason:
        unplaced, not_enclosed, existing_floor / existing_ceiling (for floors,
        one whose centre lies in the room and is not much bigger than it; a
        slab under several rooms does not count), invalid_boundary, not_found,
        not_a_room, other_level, and for ceilings no_ceiling_height: without
        height_m a ceiling goes at the room top only when the room's upper
        limit is its own level and the top is at most 6 m above it. The
        remaining rooms are created all or nothing.

        Workflow: call with dry_run=true (the default): Revit creates the
        elements inside a transaction and rolls it back, so the result shows
        the real area of each one (area_m2) and Revit warnings WITHOUT changing
        the model. Show that plan to the user, and only then call again with
        dry_run=false. The real run asks for approval in Revit once and is a
        single undo step. Pass the dry run's result count as expected_count.
        Each element is put in its room's phase ("phase"; "phase_note" if
        Revit did not allow it), and only elements that exist in that phase
        count as existing.

        Args:
            kind: "floor" (finish floors) or "ceiling" (ceilings).
            room_numbers: Room numbers (text), e.g. ["101", "102"].
            room_ids: Room element ids, instead of room_numbers.
            level: Level name (case-insensitive); alone, selects every placed room on it.
            type_name: Floor or ceiling type name as shown in Revit. Default: the
                model's default type for that kind.
            offset_m: Floors only: height offset from the room's level in meters
                (default 0, range -5..5).
            height_m: Ceilings only: ceiling height above the room's level in
                meters (0..10), e.g. 2.6. Recommended.
            boundary_location: "finish" (wall finish faces, default) or "center" (wall centerlines).
            skip_existing: Skip rooms that already have one of that kind (default true).
            dry_run: Validate and preview only (default true). Use false to apply.
            expected_count: With dry_run=false, the number of elements the dry run
                planned; Revit refuses (409) if the model changed and the count differs.
        """
        if kind not in KINDS:
            return "Error: kind must be one of {}".format(", ".join(KINDS))
        if kind == "floor" and height_m is not None:
            return "Error: height_m is for kind=\"ceiling\"; for floors use offset_m"
        if kind == "ceiling" and offset_m is not None:
            return "Error: offset_m is for kind=\"floor\"; for ceilings use height_m"

        data, error = _selection_payload(room_numbers, room_ids, level)
        error = error or _common_error("type_name", type_name, boundary_location, expected_count)
        if kind == "floor":
            if offset_m is None:
                offset_m = 0.0
            if not error and (not _is_number(offset_m) or abs(offset_m) > MAX_FLOOR_OFFSET_M):
                error = "Error: offset_m must be a number between -{0} and {0}".format(
                    MAX_FLOOR_OFFSET_M)
        elif not error and height_m is not None and (
                not _is_number(height_m) or height_m <= 0 or height_m > MAX_CEILING_HEIGHT_M):
            error = "Error: height_m must be a number above 0 and up to {}".format(
                MAX_CEILING_HEIGHT_M)
        if error:
            return error

        if ctx:
            await ctx.info("{} {}s from rooms...".format(
                "Validating" if dry_run else "Creating", kind))
        # Same payloads and routes as before the two tools were merged.
        if kind == "floor":
            data["offset_m"] = offset_m
        data.update({"boundary_location": boundary_location,
                     "skip_existing": skip_existing, "dry_run": dry_run})
        if type_name is not None:
            data["{}_type".format(kind)] = type_name
        if kind == "ceiling" and height_m is not None:
            data["height_m"] = height_m
        if expected_count is not None:
            data["expected_count"] = expected_count
        response = await revit_post(ROUTES[kind], data, ctx, timeout=120.0)
        return format_response(response)
