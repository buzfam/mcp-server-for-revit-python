# -*- coding: utf-8 -*-
"""Document management tools for Revit MCP Server"""

import sys
from typing import Optional

from mcp.server.fastmcp import Context
from .csv_import_tools import argv_is_remote
from .utils import format_response

# Set by main.py when the server listens on the network (see set_remote_mode).
_remote_mode = False

REMOTE_PATH_REFUSED = (
    "Error: {} with a file path is disabled while the server is reachable from the "
    "network: a remote client must not choose files on this PC, and the approval "
    "dialog in Revit is skipped while 'allow all until Revit closes' is on. Ask "
    "someone at the PC to do it."
)


def set_remote_mode(enabled):
    """Refuse client-chosen file paths (open, Save As) in network mode."""
    global _remote_mode
    _remote_mode = bool(enabled)


def file_paths_allowed():
    return not (_remote_mode or argv_is_remote(sys.argv[1:]))


def register_document_tools(mcp, revit_get, revit_post):
    """Register document management tools with the MCP server."""

    @mcp.tool()
    async def open_document(
        ctx: Context,
        file_path: str,
        detach: bool = False,
        audit: bool = False,
    ) -> str:
        """Open a Revit document file in the running Revit instance.

        Supports workshared (central) files with options to detach from
        central or audit the file on open.

        Refused when the server is reachable from the network (remote mode):
        someone at the PC must open the file.

        Args:
            file_path: Absolute path to a .rvt, .rfa, or .rte file.
            detach: If True, open detached from central (workshared files only).
                    Preserves worksets but severs the link to the central model.
            audit: If True, audit the file on open to check for corruption.
        """
        if not file_paths_allowed():
            return REMOTE_PATH_REFUSED.format("open_document")
        data = {
            "file_path": file_path,
            "detach": detach,
            "audit": audit,
        }
        response = await revit_post("/open_document/", data, ctx, timeout=120.0)
        return format_response(response)

    @mcp.tool()
    async def close_document(
        ctx: Context,
        save: bool = False,
    ) -> str:
        """Close the active Revit document.

        Args:
            save: If True, save the document before closing.
                  If False (default), close without saving.
        """
        data = {"save": save}
        response = await revit_post("/close_document/", data, ctx)
        return format_response(response)

    @mcp.tool()
    async def save_document(
        ctx: Context,
        file_path: Optional[str] = None,
    ) -> str:
        """Save the active Revit document.

        If file_path is omitted, saves the document in place.
        If file_path is provided, performs a Save As to the new location.
        In remote mode (server reachable from the network) only saving in
        place is allowed.

        Args:
            file_path: Optional path for Save As. If omitted, saves in place.
        """
        if file_path and not file_paths_allowed():
            return REMOTE_PATH_REFUSED.format("save_document")
        data = {"file_path": file_path}
        response = await revit_post("/save_document/", data, ctx)
        return format_response(response)

    @mcp.tool()
    async def sync_with_central(
        ctx: Context,
        comment: str = "",
        compact: bool = False,
        relinquish_all: bool = True,
    ) -> str:
        """Synchronize the active workshared document with central.

        Only works with workshared (central model) documents. For non-workshared
        documents, use save_document instead.

        Args:
            comment: Sync comment visible in the worksharing log.
            compact: If True, compact the central model during sync.
            relinquish_all: If True (default), relinquish all borrowed elements
                           and worksets after sync.
        """
        data = {
            "comment": comment,
            "compact": compact,
            "relinquish_all": relinquish_all,
        }
        response = await revit_post("/sync_with_central/", data, ctx, timeout=120.0)
        return format_response(response)
