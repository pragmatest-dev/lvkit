"""The pictures of a VI: which ``render`` draws for each request and format, the
cache slot and key of the tabbed page, the tabbed viewer page and the combined
SVG."""

from __future__ import annotations

import json
import re
import sys
import xml.etree.ElementTree as ET
from pathlib import Path
from xml.sax.saxutils import quoteattr

import pytest

from lvkit import cli, output_cache
from lvkit.cache_paths import LibraryRoots
from lvkit.render.combined import render_combined_svg
from lvkit.render.render_viewer import (
    build_ctl_viewer,
    build_render_viewer,
    build_tabbed_viewer,
)
from lvkit.render_view import RenderView, views_for

_VI = Path(__file__).parent / "corpus" / "issues" / "36" / "bundle-unbundle-names.vi"
BD, FP, COMBINED = (
    RenderView.BLOCK_DIAGRAM,
    RenderView.FRONT_PANEL,
    RenderView.COMBINED,
)


@pytest.mark.parametrize(
    ("name", "requested", "fmt", "expected"),
    [
        ("A.vi", None, "html", (COMBINED,)),
        ("A.vi", None, "svg", (BD,)),
        ("A.vi", "block-diagram", "html", (BD,)),
        ("A.vi", "block-diagram", "svg", (BD,)),
        ("A.vi", "front-panel", "html", (FP,)),
        ("A.vi", "front-panel", "svg", (FP,)),
        ("A.vi", "combined", "html", (COMBINED,)),
        ("A.vi", "combined", "svg", (COMBINED,)),
        ("A.vi", "both", "html", (BD, FP)),
        ("A.vi", "both", "svg", (BD, FP)),
        ("C.ctl", None, "html", (FP,)),
        ("C.ctl", None, "svg", (FP,)),
        ("C.ctl", "block-diagram", "svg", (FP,)),
        ("C.ctl", "combined", "html", (FP,)),
        ("C.ctl", "both", "html", (FP,)),
    ],
)
def test_the_pictures_a_request_asks_of_a_file(
    name: str, requested: str | None, fmt: str, expected: tuple[RenderView, ...]
) -> None:
    assert views_for(Path(name), requested, fmt) == expected


def test_a_view_that_is_not_one_of_the_choices_is_an_error() -> None:
    with pytest.raises(ValueError, match="view must be one of"):
        views_for(Path("A.vi"), "side", "html")


def test_the_tabbed_page_has_its_own_cache_slot_and_options_key(
    tmp_path: Path,
) -> None:
    (tmp_path / "proj" / ".git").mkdir(parents=True)
    vi = tmp_path / "proj" / "Names.vi"
    vi.write_bytes(b"x")
    roots = LibraryRoots()
    slot = output_cache.render_slot(vi, "html", roots, COMBINED)
    assert slot.name == "vi.combined.html"
    assert slot != output_cache.render_slot(vi, "html", roots, BD)
    assert "|view=combined|" in output_cache.render_options_tag(
        "html", "auto", None, view=COMBINED
    )


def test_a_render_key_names_its_view() -> None:
    with pytest.raises(TypeError):
        output_cache.render_options_tag("html", "auto", None)  # type: ignore[call-arg]


def _render(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, name: str, *args: str
) -> str:
    out = tmp_path / name
    monkeypatch.setattr(
        sys, "argv", ["lvkit", "render", str(_VI), *args, "-o", str(out)]
    )
    assert cli.main() == 0
    return out.read_text(encoding="utf-8")


def test_html_defaults_to_the_tabbed_page_and_svg_to_the_block_diagram(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    page = _render(monkeypatch, tmp_path, "d.html", "--format", "html")
    assert page.count('class="lv-picture"') == 2
    assert page.index('data-lv-picture="block-diagram"') < page.index(
        'data-lv-picture="front-panel"'
    )
    default_svg = _render(monkeypatch, tmp_path, "d.svg")
    diagram = _render(monkeypatch, tmp_path, "b.svg", "--view", "block-diagram")
    assert default_svg == diagram
    assert "data-lv-view" not in default_svg


def test_combined_svg_holds_both_pictures_with_the_diagram_first(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    svg = _render(monkeypatch, tmp_path, "c.svg", "--view", "combined")
    assert svg.index('data-lv-view="block-diagram"') < svg.index(
        'data-lv-view="front-panel"'
    )
    assert ">Elements in array<" in svg
    assert "execution" in json.loads(ET.fromstring(svg).attrib["data-lv-properties"])


def _inner(width: int, height: int, x: int = 0, y: int = 0, extra: str = "") -> str:
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg"{extra} width="{width}" '
        f'height="{height}" viewBox="{x} {y} {width} {height}"><rect/></svg>'
    )


def test_the_combined_svg_nests_each_picture_at_its_own_viewbox_origin() -> None:
    bd = _inner(300, 200, extra=' data-lv-properties="{}" data-lv-health="[]"')
    fp = _inner(120, 90, -12, -12)
    svg = render_combined_svg(bd, fp, title="T")
    root = re.match(r"<svg [^>]*>", svg)
    assert root
    assert 'viewBox="0 0 300 200"' in root.group(0)
    assert 'width="300" height="200"' in root.group(0)
    assert 'data-lv-properties="{}"' in root.group(0)
    assert 'data-lv-health="[]"' in root.group(0)
    first = re.search(r'<svg x="0" y="0" data-lv-view="block-diagram"[^>]*>', svg)
    assert first and 'viewBox="0 0 300 200"' in first.group(0)
    second = re.search(
        r'<svg x="-12" y="-12" data-lv-view="front-panel" style="display:none"[^>]*>',
        svg,
    )
    assert second and 'viewBox="-12 -12 120 90"' in second.group(0)


def test_text_of_a_vi_on_the_combined_svg_root_stays_inside_its_attribute() -> None:
    properties = json.dumps({"help_url": "x\" onload=\"alert(1)// <b>"})
    bd = _inner(300, 200, extra=f" data-lv-properties={quoteattr(properties)}")
    root = ET.fromstring(render_combined_svg(bd, _inner(120, 90), title="T"))
    assert root.attrib["data-lv-properties"] == properties
    assert "onload" not in root.attrib


def test_the_combined_svg_has_no_tab_strip_in_its_markup_but_a_script() -> None:
    svg = render_combined_svg(_inner(300, 200), _inner(120, 90), title="T")
    assert 'class="lv-view-tabs"' not in svg
    assert svg.count("<script>") == 1
    root_id = re.search(r'<svg [^>]*id="(lv-view-[0-9a-f]{8})"', svg)
    assert root_id
    assert f'getElementById("{root_id.group(1)}")' in svg
    assert "__ROOT_ID__" not in svg
    assert "root.__lvInit" in svg


def test_the_combined_svg_strip_takes_its_colours_from_the_theme_variables() -> None:
    svg = render_combined_svg(_inner(300, 200), _inner(120, 90), title="T")
    assert "fill:var(--lv-loop-term," in svg
    assert "fill:var(--lv-canvas," in svg
    assert "fill:var(--lv-text," in svg
    assert re.search(r'"#[0-9a-fA-F]{6}"', svg) is None


def test_the_tabbed_page_holds_both_pictures_and_the_tab_buttons() -> None:
    page = build_tabbed_viewer(_inner(300, 200), _inner(120, 90), title="Name")
    assert page.startswith("<!doctype html>\n<meta charset='utf-8'>\n")
    bd = page.index('<div class="lv-picture" data-lv-picture="block-diagram">')
    fp = page.index('<div class="lv-picture" data-lv-picture="front-panel" hidden>')
    assert bd < fp
    assert 'data-lv-picture="block-diagram" aria-selected="true">Block Diagram' in page
    assert 'data-lv-picture="front-panel" aria-selected="false">Front Panel' in page
    assert 'id="lvHiddenBtn"' in page
    assert "window.lvShowPicture=" in page
    assert re.search(r"<[a-z][^>]*\son[a-z]+=", page) is None
    assert re.findall(r"__[A-Z_]+__", page) == []


def test_the_single_picture_pages_carry_no_tab_chrome() -> None:
    diagram = build_render_viewer(_inner(300, 200), title="Name")
    assert 'class="lv-picture"' not in diagram
    assert '<button id="lvHiddenBtn"' not in diagram
    assert 'role="tablist"' not in diagram
    control = build_ctl_viewer(_inner(300, 200), title="Name")
    assert '<button id="lvHiddenBtn"' in control
    assert " hidden>Show hidden" not in control
    assert 'role="tablist"' not in control
