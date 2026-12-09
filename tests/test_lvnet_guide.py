"""The lvnet reading guide: one docs page, served by the MCP server."""

from __future__ import annotations

import asyncio
import tomllib
from pathlib import Path

from lvkit._data import lvnet_guide
from lvkit.mcp import server as srv
from lvkit.mcp.server.vi_tools import LVNET_GUIDE_URI

_REPO = Path(__file__).resolve().parents[1]
_PAGE = _REPO / "docs" / "reference" / "lvnet.md"


def test_the_guide_is_the_docs_page() -> None:
    assert lvnet_guide() == _PAGE.read_text(encoding="utf-8")


def test_the_wheel_and_sdist_carry_the_page() -> None:
    build = tomllib.loads((_REPO / "pyproject.toml").read_text())["tool"]["hatch"][
        "build"
    ]["targets"]
    assert build["wheel"]["force-include"] == {
        "docs/reference/lvnet.md": "lvkit/data/lvnet.md"
    }
    assert "docs/reference/lvnet.md" in build["sdist"]["include"]


def test_the_mcp_server_lists_and_serves_the_guide() -> None:
    resources = asyncio.run(srv.mcp.list_resources())
    listed = {str(r.uri): r for r in resources}
    fields = listed[LVNET_GUIDE_URI].model_dump()
    # mcp 2.0 names the field ``mime_type``, mcp 1.x ``mimeType``.
    assert fields.get("mime_type", fields.get("mimeType")) == "text/markdown"
    contents = asyncio.run(srv.mcp.read_resource(LVNET_GUIDE_URI))
    texts = [getattr(c, "content", None) for c in contents]  # type: ignore[union-attr]
    assert texts == [_PAGE.read_text(encoding="utf-8")]


def test_read_vi_and_read_ctl_point_at_the_guide() -> None:
    tools = {t.name: t for t in asyncio.run(srv.mcp.list_tools())}
    for name in ("read_vi", "read_ctl"):
        assert LVNET_GUIDE_URI in (tools[name].description or "")
