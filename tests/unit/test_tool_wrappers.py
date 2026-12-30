# -*- coding: utf-8 -*-
"""Tests for other tool module wrappers — verify endpoints and payloads."""
import pytest
from unittest.mock import AsyncMock
from tools.status_tools import register_status_tools
import json
import tools.launch_tools as launch_module
from tools.view_tools import register_view_tools
from tools.family_tools import register_family_tools
from tools.colors_tools import register_colors_tools
from tools.code_execution_tools import register_code_execution_tools


# ---- Status tools ----

class TestStatusTools:
    @pytest.fixture(autouse=True)
    def setup(self, mock_mcp, mock_revit_get):
        mock_revit_get.return_value = {"status": "active", "health": "healthy"}
        register_status_tools(mock_mcp, mock_revit_get)
        self.tools = mock_mcp.tools
        self.mock_get = mock_revit_get

    async def test_get_revit_status(self):
        await self.tools["get_revit_status"](ctx=None)
        self.mock_get.assert_called_once_with("/status/", None, timeout=10.0)

    async def test_status_without_installations_never_scans(self, monkeypatch):
        def boom():
            raise AssertionError("scanned")
        monkeypatch.setattr(launch_module, "_find_revit_installations", boom)
        result = await self.tools["get_revit_status"](ctx=None)
        assert "REVIT STATUS" in result

    async def test_status_with_installations(self, monkeypatch):
        installs = [{"year": "2025", "path": "C:/R/Revit.exe"}]
        monkeypatch.setattr(launch_module, "_find_revit_installations", lambda: installs)
        result = json.loads(await self.tools["get_revit_status"](
            include_installations=True, ctx=None))
        assert result["revit_status"]["status"] == "active"
        assert result["installations"] == installs and result["installation_count"] == 1

    async def test_status_revit_closed_still_lists_installations(self, monkeypatch):
        installs = [{"year": "2024", "path": "C:/R/Revit.exe"}]
        monkeypatch.setattr(launch_module, "_find_revit_installations", lambda: installs)
        self.mock_get.return_value = "Error: All connection attempts failed"
        result = json.loads(await self.tools["get_revit_status"](
            include_installations=True, ctx=None))
        assert result["revit_status_error"] == "Error: All connection attempts failed"
        assert "revit_status" not in result
        assert result["installations"] == installs

    async def test_status_installation_scan_failure_is_reported(self, monkeypatch):
        def boom():
            raise OSError("registry locked")
        monkeypatch.setattr(launch_module, "_find_revit_installations", boom)
        result = json.loads(await self.tools["get_revit_status"](
            include_installations=True, ctx=None))
        assert result["installations"] == []
        assert result["installations_error"] == "registry locked"

    async def test_get_revit_model_info(self):
        await self.tools["get_revit_model_info"](ctx=None)
        self.mock_get.assert_called_once_with("/model_info/", None)

    async def test_model_info_with_levels_and_family_categories(self):
        responses = {
            "/model_info/": {"status": "success", "project_info": {"name": "P"}},
            "/list_levels/": {"status": "success", "levels": [{"name": "T", "id": 7}]},
            "/list_family_categories/": {"status": "success", "categories": {"Portas": 3}},
        }
        self.mock_get.side_effect = lambda endpoint, ctx: responses[endpoint]
        result = json.loads(await self.tools["get_revit_model_info"](
            include=["levels", "family_categories"], ctx=None))
        assert [c.args[0] for c in self.mock_get.call_args_list] == [
            "/model_info/", "/list_levels/", "/list_family_categories/"]
        assert result["project_info"] == {"name": "P"}
        assert result["levels"] == [{"name": "T", "id": 7}]
        assert result["family_categories"] == {"Portas": 3}

    async def test_model_info_extra_failure_keeps_the_rest(self):
        responses = {
            "/model_info/": {"status": "success", "project_info": {}},
            "/list_levels/": "Error: 503 - no document",
        }
        self.mock_get.side_effect = lambda endpoint, ctx: responses[endpoint]
        result = json.loads(await self.tools["get_revit_model_info"](
            include=["levels"], ctx=None))
        assert result["project_info"] == {}
        assert result["levels_error"] == "Error: 503 - no document"

    async def test_model_info_rejects_unknown_include_without_calling_revit(self):
        result = await self.tools["get_revit_model_info"](include=["walls"], ctx=None)
        assert result.startswith("Error:") and "walls" in result
        self.mock_get.assert_not_called()


# ---- View tools ----

class TestViewTools:
    @pytest.fixture(autouse=True)
    def setup(self, mock_mcp, mock_revit_get, mock_revit_post, mock_revit_image):
        mock_revit_get.return_value = {"status": "success", "data": []}
        mock_revit_post.return_value = {"status": "success", "elements": []}
        register_view_tools(mock_mcp, mock_revit_get, mock_revit_post, mock_revit_image)
        self.tools = mock_mcp.tools
        self.mock_get = mock_revit_get
        self.mock_post = mock_revit_post
        self.mock_image = mock_revit_image

    def _views(self, views_by_type, view_info=None):
        responses = {
            "/list_views/": {"status": "success", "views_by_type": views_by_type},
            "/current_view_info/": view_info or {"status": "success",
                                                 "view_info": {"view_name": "Térreo"}},
        }
        self.mock_get.side_effect = lambda endpoint, ctx: responses[endpoint]

    async def test_list_revit_views_with_current_view(self):
        self._views({"floor_plans": ["Térreo"], "sections": ["Corte A"]})
        result = json.loads(await self.tools["list_revit_views"](ctx=None))
        assert [c.args[0] for c in self.mock_get.call_args_list] == [
            "/current_view_info/", "/list_views/"]
        assert result["current_view"] == {"view_name": "Térreo"}
        assert result["views"] == {"floor_plans": ["Térreo"], "sections": ["Corte A"]}
        assert result["total"] == 2 and result["truncated"] is False

    async def test_list_revit_views_without_current_view(self):
        self._views({"floor_plans": ["Térreo"]})
        result = json.loads(await self.tools["list_revit_views"](current_view=False, ctx=None))
        self.mock_get.assert_called_once_with("/list_views/", None)
        assert "current_view" not in result

    async def test_list_revit_views_filters_and_limit(self):
        self._views({"floor_plans": ["Planta Térreo", "Planta Cobertura", "Forro"],
                     "sections": ["Corte planta"]})
        result = json.loads(await self.tools["list_revit_views"](
            current_view=False, view_type="floor_plans", contains="PLANTA", ctx=None))
        assert result["views"] == {"floor_plans": ["Planta Térreo", "Planta Cobertura"]}
        assert result["total"] == 2
        result = json.loads(await self.tools["list_revit_views"](
            current_view=False, contains="planta", limit=2, ctx=None))
        assert result["views"] == {"floor_plans": ["Planta Térreo", "Planta Cobertura"]}
        assert result["total"] == 3 and result["returned"] == 2
        assert result["truncated"] is True

    async def test_list_revit_views_partial_failure(self):
        self._views({"schedules": ["Portas"]}, view_info="Error: 404 - No active view found")
        result = json.loads(await self.tools["list_revit_views"](ctx=None))
        assert result["current_view_error"] == "Error: 404 - No active view found"
        assert result["views"] == {"schedules": ["Portas"]}

    async def test_list_revit_views_both_fail(self):
        self.mock_get.side_effect = None
        self.mock_get.return_value = "Error: All connection attempts failed"
        result = await self.tools["list_revit_views"](ctx=None)
        assert result.startswith("Error: All connection attempts failed")

    @pytest.mark.parametrize("kwargs", [{"view_type": "plans"}, {"limit": 0},
                                        {"limit": True}])
    async def test_list_revit_views_rejects_bad_input_without_calling_revit(self, kwargs):
        result = await self.tools["list_revit_views"](ctx=None, **kwargs)
        assert result.startswith("Error:")
        self.mock_get.assert_not_called()

    async def test_get_revit_view(self):
        await self.tools["get_revit_view"](view_name="Level 1", ctx=None)
        self.mock_image.assert_called_once_with("/get_view/Level 1", None)

    async def test_get_current_view_elements(self):
        await self.tools["get_current_view_elements"](ctx=None)
        self.mock_post.assert_called_once_with(
            "/current_view_elements/",
            {"limit": 5000, "include_levels": False, "include_location": False},
            None,
        )


# ---- Family tools ----

class TestFamilyTools:
    @pytest.fixture(autouse=True)
    def setup(self, mock_mcp, mock_revit_get, mock_revit_post):
        mock_revit_get.return_value = {"status": "success", "data": []}
        mock_revit_post.return_value = {"status": "success", "message": "OK"}
        register_family_tools(mock_mcp, mock_revit_get, mock_revit_post)
        self.tools = mock_mcp.tools
        self.mock_get = mock_revit_get
        self.mock_post = mock_revit_post

    async def test_list_families_default(self):
        await self.tools["list_families"](ctx=None)
        self.mock_post.assert_called_once_with(
            "/list_families/", {"limit": 50}, None
        )

    async def test_list_families_with_filter(self):
        await self.tools["list_families"](contains="Door", limit=10, ctx=None)
        call_data = self.mock_post.call_args[0][1]
        assert call_data["contains"] == "Door"
        assert call_data["limit"] == 10

    async def test_place_family(self):
        await self.tools["place_family"](
            family_name="Basic Wall",
            type_name="Generic - 200mm",
            x=1.0, y=2.0, z=0.0,
            rotation=90.0,
            level_name="Level 1",
            ctx=None,
        )
        call_data = self.mock_post.call_args[0][1]
        assert call_data["family_name"] == "Basic Wall"
        assert call_data["type_name"] == "Generic - 200mm"
        assert call_data["location"] == {"x": 1.0, "y": 2.0, "z": 0.0}
        assert call_data["rotation"] == 90.0
        assert call_data["level_name"] == "Level 1"
        assert call_data["properties"] == {}

    async def test_place_family_with_properties(self):
        await self.tools["place_family"](
            family_name="Door",
            properties={"Width": 1.0},
            ctx=None,
        )
        call_data = self.mock_post.call_args[0][1]
        assert call_data["properties"] == {"Width": 1.0}


# ---- Color tools ----

class TestColorTools:
    @pytest.fixture(autouse=True)
    def setup(self, mock_mcp, mock_revit_get, mock_revit_post, mock_revit_image):
        mock_revit_post.return_value = {"status": "success", "message": "OK"}
        register_colors_tools(mock_mcp, mock_revit_get, mock_revit_post, mock_revit_image)
        self.tools = mock_mcp.tools
        self.mock_post = mock_revit_post

    async def test_color_splash(self):
        await self.tools["color_splash"](
            category_name="Walls", parameter_name="Type Name", ctx=None
        )
        call_data = self.mock_post.call_args[0][1]
        assert call_data["category_name"] == "Walls"
        assert call_data["parameter_name"] == "Type Name"
        assert call_data["use_gradient"] is False
        assert "custom_colors" not in call_data

    async def test_color_splash_with_options(self):
        await self.tools["color_splash"](
            category_name="Doors",
            parameter_name="Mark",
            use_gradient=True,
            custom_colors=["#FF0000", "#00FF00"],
            ctx=None,
        )
        call_data = self.mock_post.call_args[0][1]
        assert call_data["use_gradient"] is True
        assert call_data["custom_colors"] == ["#FF0000", "#00FF00"]

    async def test_color_splash_route(self):
        await self.tools["color_splash"](category_name="Walls", parameter_name="Mark",
                                         ctx=None)
        assert self.mock_post.call_args.args[0] == "/color_splash/"
        assert self.mock_post.call_args.kwargs == {"timeout": 60.0}

    async def test_color_splash_clear(self):
        await self.tools["color_splash"](category_name="Walls", clear=True, ctx=None)
        self.mock_post.assert_called_once_with(
            "/clear_colors/", {"category_name": "Walls"}, None
        )

    @pytest.mark.parametrize("kwargs, message", [
        ({"parameter_name": "Mark"}, "parameter_name"),
        ({"custom_colors": ["#FF0000"]}, "custom_colors"),
        ({"use_gradient": True}, "use_gradient"),
    ])
    async def test_color_splash_clear_rejects_other_arguments(self, kwargs, message):
        result = await self.tools["color_splash"](category_name="Walls", clear=True,
                                                  ctx=None, **kwargs)
        assert result.startswith("Error:") and message in result
        self.mock_post.assert_not_called()

    async def test_color_splash_needs_parameter_name(self):
        result = await self.tools["color_splash"](category_name="Walls", ctx=None)
        assert result.startswith("Error:") and "parameter_name" in result
        self.mock_post.assert_not_called()

    async def test_list_category_parameters(self):
        await self.tools["list_category_parameters"](
            category_name="Walls", ctx=None
        )
        self.mock_post.assert_called_once_with(
            "/list_category_parameters/", {"category_name": "Walls"}, None
        )


# ---- Code execution tools ----

class TestCodeExecutionTools:
    @pytest.fixture(autouse=True)
    def setup(self, mock_mcp, mock_revit_get, mock_revit_post, mock_revit_image):
        mock_revit_post.return_value = {
            "status": "success",
            "output": "hello",
        }
        register_code_execution_tools(
            mock_mcp, mock_revit_get, mock_revit_post, mock_revit_image
        )
        self.tools = mock_mcp.tools
        self.mock_post = mock_revit_post

    async def test_execute_code(self):
        result = await self.tools["execute_revit_code"](
            code="print('hello')", ctx=None
        )
        self.mock_post.assert_called_once_with(
            "/execute_code/",
            {"code": "print('hello')", "description": "Code execution"},
            None,
            timeout=60.0,
        )
        assert result == "hello"

    async def test_execute_code_custom_description(self):
        await self.tools["execute_revit_code"](
            code="x = 1", description="Set x", ctx=None
        )
        call_data = self.mock_post.call_args[0][1]
        assert call_data["description"] == "Set x"

    async def test_execute_code_connection_error(self):
        self.mock_post.side_effect = ConnectionError("refused")
        result = await self.tools["execute_revit_code"](
            code="print(1)", ctx=None
        )
        assert "Error during code execution" in result
