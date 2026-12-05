"""A function's right-click options stored in its own ``objFlags``
(``data/function_options.json``): Search and Replace String's Regular Expression,
Write to Text File's and Read from Text File's Convert EOL, Read from Text File's
Read Lines and In Range and Coerce's limits are boolean settings of the function
line, written when they differ from the value of a newly placed node, read back
exactly, and the one place that decodes the bits for code generation.

Each test builds a tiny diagram and reads it through every view.
"""

from __future__ import annotations

import re

import pytest

from lvkit.function_options import (
    all_option_settings,
    decode_options,
    function_options,
    option_field,
)
from lvkit.graph.lvnet_parse import LvnetParseError, parse_lvnet
from lvkit.graph.lvnet_reconstruct import reconstruct_module
from lvkit.graph.netlist import render_lvnet
from lvkit.graph.netlist_models import FunctionSettings, NetlistInstance
from tests.error_diagrams import (
    ERR,
    PATH,
    STR,
    ErrorViews,
    Project,
    Vi,
    project,  # noqa: F401  (the fixture)
)
from tests.test_lvnet_identity import _assert_graph_identity

BIT_2 = 0x2000000
BIT_4 = 0x4000000


def _function(
    project: Project,  # noqa: F811
    prim_id: int,
    slots: list[tuple[str, int, int, bool]],
    flags: int,
) -> ErrorViews:
    name = f"Options {prim_id} {flags:x}.vi"
    vi = Vi(name)
    vi.primitive(prim_id, slots, obj_flags=flags)
    project.add(vi)
    return project.views(name)


def _search(project: Project, flags: int) -> ErrorViews:  # noqa: F811
    return _function(
        project,
        3914,
        [("result string", 4, STR, True), ("input string", 0, STR, False)],
        flags,
    )


def _write(project: Project, flags: int) -> ErrorViews:  # noqa: F811
    return _function(
        project,
        8080,
        [
            ("error out", 0, ERR, True),
            ("text", 10, STR, False),
            ("file", 11, PATH, False),
        ],
        flags,
    )


def _read(project: Project, flags: int) -> ErrorViews:  # noqa: F811
    return _function(
        project,
        8070,
        [
            ("error out", 0, ERR, True),
            ("text", 2, STR, True),
            ("file", 11, PATH, False),
        ],
        flags,
    )


def _round_trips(views: ErrorViews) -> None:
    name = re.match(r"vi '([^']*)'", views.lvnet.lstrip())
    assert name is not None
    NAME = name.group(1)
    rebuilt = reconstruct_module(parse_lvnet(views.lvnet))
    assert render_lvnet(rebuilt, display_name=NAME, verbose=True) == views.lvnet
    _assert_graph_identity(views.module, rebuilt, NAME)
    reread = reconstruct_module(parse_lvnet(views.terse))
    assert render_lvnet(reread, display_name=NAME) == views.terse


def _line(text: str, word: str) -> str:
    return next(line.strip() for line in text.splitlines() if word in line)


def _instance(views: ErrorViews) -> NetlistInstance:
    return next(i for i in views.module.body if isinstance(i, NetlistInstance))


def test_regular_expression_on_is_written(project: Project) -> None:  # noqa: F811
    views = _search(project, BIT_2)
    assert _line(views.lvnet, "function") == (
        "function 'Search and Replace String'#104 with "
        "(primitive-id=3914, regular-expression=True):"
    )
    assert _line(views.terse, "function") == (
        "function 'Search and Replace String'#104 with (regular-expression=True):"
    )
    assert _instance(views).options == {"regular-expression": True}
    node = next(n for n in views.json["body"] if n.get("kind") == "instance")
    assert node["settings"]["regular-expression"] is True
    assert "Search and Replace String" in views.describe
    _round_trips(views)


def test_regular_expression_off_is_not_written(project: Project) -> None:  # noqa: F811
    views = _search(project, 0)
    assert "regular-expression" not in views.lvnet + views.terse
    assert _instance(views).options == {"regular-expression": False}
    _round_trips(views)


def test_convert_eol_off_is_written_and_on_is_not(project: Project) -> None:  # noqa: F811
    off = _write(project, 0x280)
    assert _line(off.lvnet, "function") == (
        "function 'Write to Text File'#106 with (primitive-id=8080, convert-eol=False):"
    )
    _round_trips(off)
    on = _write(project, BIT_2 | 0x280)
    assert "convert-eol" not in on.lvnet
    assert _instance(on).options == {"convert-eol": True}
    _round_trips(on)


def test_read_lines_on_is_written(project: Project) -> None:  # noqa: F811
    views = _read(project, BIT_2 | BIT_4)
    assert _line(views.lvnet, "function") == (
        "function 'Read from Text File'#106 with (primitive-id=8070, read-lines=True):"
    )
    assert _instance(views).options == {"convert-eol": True, "read-lines": True}
    _round_trips(views)
    both = _read(project, BIT_4)
    assert "convert-eol=False, read-lines=True" in both.lvnet
    _round_trips(both)


def test_in_range_and_coerce_limits(project: Project) -> None:  # noqa: F811
    slots = [("in range", 0, STR, True), ("x", 3, STR, False)]
    upper = _function(project, 1127, slots, 0x300000)
    assert "include-upper-limit=True" in upper.lvnet
    assert "include-lower-limit" not in upper.lvnet
    _round_trips(upper)
    neither = _function(project, 1127, slots, 0x0)
    assert "include-lower-limit=False" in neither.lvnet
    assert "include-upper-limit" not in neither.lvnet
    _round_trips(neither)


def test_an_option_the_function_does_not_have_is_a_read_error(
    project: Project,  # noqa: F811
) -> None:
    views = _search(project, 0)
    bad = views.lvnet.replace("primitive-id=3914", "primitive-id=3914, read-lines=True")
    with pytest.raises(LvnetParseError, match="has no option 'read-lines'"):
        reconstruct_module(parse_lvnet(bad))


def test_every_option_word_has_a_function_settings_field() -> None:
    fields = {f for f in FunctionSettings.__dataclass_fields__}
    assert {option_field(w) for w in all_option_settings()} <= fields


def test_the_table_decodes_flags_for_code_generation() -> None:
    assert decode_options(3914, BIT_2) == {"regular-expression": True}
    assert decode_options(8080, 0x280) == {"convert-eol": False}
    assert decode_options(1042, 0xFFFFFFFF) == {}
    assert all(o.doc_url.startswith("https://") for o in function_options(8070))
