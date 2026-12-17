"""A changed wire's drawn width in the diff's JSON: the width the renderer draws
that wire at, so the viewer's band is the wire's own width plus a margin."""

from __future__ import annotations

import json
from pathlib import Path

from lvkit.models import LVType, LVTypeKind
from lvkit.render.style import wire_carrier_type, wire_style
from lvkit.vi_diff import diff_vi_files

DATA = Path(__file__).parent / "data" / "issue376"

DBL = LVType(kind=LVTypeKind.PRIMITIVE, underlying_type="NumFloat64")
DBL_ARRAY = LVType(kind=LVTypeKind.ARRAY, underlying_type="Array", element_type=DBL)


def test_a_modified_wire_carries_the_width_of_each_version() -> None:
    body = diff_vi_files(
        DATA / "A" / "case.vi", DATA / "B" / "case.vi", fmt="json", warm_index=False
    ).body
    (change,) = json.loads(body)["changes"]
    assert change["path_width"] == 1.2
    assert change["path_before_width"] == 1.2
    assert change["chain_path_widths"] is None


def test_an_array_wire_is_wider_by_a_dimension() -> None:
    assert wire_style(wire_carrier_type(DBL, [DBL])).width == 1.2
    assert wire_style(wire_carrier_type(DBL_ARRAY, [DBL_ARRAY])).width == 1.2 + 1.6


def test_an_array_wire_into_a_scalar_is_drawn_as_its_element() -> None:
    assert wire_style(wire_carrier_type(DBL_ARRAY, [DBL])).width == 1.2
