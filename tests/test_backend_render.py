"""``SvgBackend.render()``'s root ``<svg>``: explicit ``width``/``height``
matching ``viewBox``, so a bare inline SVG (no width/height, only viewBox)
never falls to a browser's default replaced-element sizing -- which stretches
it to its container's full width and scales height to match, harmless-looking
for a wide block diagram but a 10x-oversized page for a tall, narrow front
panel (issue #101, 2026-09-28: a 128x582 front panel rendered at 1369x6224
CSS px in both `lvkit docs` and the interactive viewer)."""

from __future__ import annotations

import re
from xml.etree import ElementTree

from lvkit.render.backend import SvgBackend
from lvkit.render.glyphs.structures.base import draw_dither_band


def _svg_tag(svg: str) -> str:
    (tag,) = re.findall(r"<svg\b[^>]*>", svg)
    return tag


def test_root_svg_width_height_match_viewbox() -> None:
    backend = SvgBackend()
    svg = backend.render((10.0, 20.0, 138.0, 602.0))
    tag = _svg_tag(svg)
    assert 'width="128"' in tag
    assert 'height="582"' in tag
    assert 'viewBox="10 20 128 582"' in tag


def test_root_svg_width_height_track_a_wide_bounds_too() -> None:
    """Not just the tall/narrow case -- the normal wide-diagram shape."""
    backend = SvgBackend()
    svg = backend.render((0.0, 0.0, 713.0, 249.0))
    tag = _svg_tag(svg)
    assert 'width="713"' in tag
    assert 'height="249"' in tag


def test_control_characters_a_string_selector_can_hold_stay_well_formed() -> None:
    """XML 1.0 cannot carry a NUL (even as a character reference): the SVG shows
    U+FFFD instead, so the whole document still parses."""
    backend = SvgBackend()
    backend.begin_group(data={"lv-frames": "\x08;\x00\x00;Default"})
    backend.text(5.0, 5.0, "a\x00b", 10.0)
    backend.end_group()
    svg = backend.render((0.0, 0.0, 20.0, 20.0))
    ElementTree.fromstring(svg)
    assert "a�b" in svg


def test_dither_band_is_four_pattern_rects_and_shared_patterns() -> None:
    """A case structure's border band is one rect per strip filled with a shared
    two-colour checker pattern, not one rect per pixel."""
    backend = SvgBackend()
    draw_dither_band(backend, (10.0, 10.0, 60.0, 50.0), 5.0, "#111111", "#eeeeee")
    draw_dither_band(backend, (110.0, 10.0, 160.0, 50.0), 5.0, "#111111", "#eeeeee")
    svg = backend.render((0.0, 0.0, 200.0, 100.0), root_id="t")
    root = ElementTree.fromstring(svg)
    ns = "{http://www.w3.org/2000/svg}"
    body = [e for e in root if e.tag == ns + "rect"]
    assert len(body) == 8
    assert all(e.get("fill", "").startswith("url(#t-k") for e in body)
    patterns = list(root.iter(ns + "pattern"))
    # The second band sits at the same phase as the first, so it adds no pattern.
    assert 1 <= len(patterns) <= 4
    assert len({p.get("id") for p in patterns}) == len(patterns)
    for p in patterns:
        assert p.get("patternUnits") == "userSpaceOnUse"
        assert [c.get("fill") for c in p] == ["#eeeeee", "#111111", "#111111"]


def test_checker_pattern_keeps_theme_colour_variables() -> None:
    backend = SvgBackend()
    dark = "var(--lv-dark, #111111)"
    backend.checker_rect(
        0.0, 0.0, 10.0, 10.0, dark=dark, light="#ffffff", tile=(1.0, 1.0)
    )
    svg = backend.render((0.0, 0.0, 20.0, 20.0), root_id="t")
    ElementTree.fromstring(svg)
    assert f'fill="{dark}"' in svg
