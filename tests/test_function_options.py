"""A function's right-click options stored in its own ``objFlags``
(``data/function_options.json``): Search and Replace String's Regular Expression,
Write to Text File's and Read from Text File's Convert EOL, Read from Text File's
Read Lines and In Range and Coerce's limits are boolean settings of the function
line, written when they differ from the value of a newly placed node, read back
exactly, and the one place that decodes the bits for code generation.

Each test builds a tiny diagram and reads it through every view.
"""

from __future__ import annotations

import builtins
import re
from pathlib import Path
from typing import IO, Any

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
    I32,
    PATH,
    REQUIRED,
    STR,
    ErrorViews,
    Package,
    Project,
    Vi,
    project,  # noqa: F401  (the fixture)
)
from tests.test_in_range_and_coerce import _run as in_range
from tests.test_lvnet_identity import _assert_graph_identity
from tests.test_search_and_replace_errors import _replace
from tests.test_write_to_text_file import _write as write_package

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


def test_json_carries_each_option_the_function_has_defaults_included(
    project: Project,  # noqa: F811
) -> None:
    def settings(views: ErrorViews) -> dict:
        return next(n for n in views.json["body"] if n.get("kind") == "instance")[
            "settings"
        ]

    assert settings(_search(project, 0))["regular-expression"] is False
    assert settings(_write(project, BIT_2))["convert-eol"] is True
    off = settings(_write(project, 0))
    assert off["convert-eol"] is False
    assert "read-lines" not in off
    read = settings(_read(project, BIT_2 | BIT_4))
    assert (read["convert-eol"], read["read-lines"]) == (True, True)


def test_generated_code_follows_regular_expression(
    project: Project,  # noqa: F811
) -> None:
    on = _replace(project, regex=True).function("a.c", ".")
    assert (on.result, on.error_out) == ("X.c", None)


def test_generated_code_without_regular_expression_is_plain(
    project: Project,  # noqa: F811
) -> None:
    off = _replace(project, regex=False).function("a.c", ".")
    assert (off.result, off.error_out) == ("aXc", None)


def test_generated_code_with_convert_eol_off_writes_the_string_as_it_is(
    project: Project,  # noqa: F811
    tmp_path: Path,
) -> None:
    package = write_package(project, flags=0x280)
    target = tmp_path / "out.txt"
    package.function(target, "a\nb")
    assert target.read_bytes() == b"a\nb"


def _read_package(
    project: Project,  # noqa: F811
    flags: int,
    *,
    with_count: bool = False,
) -> Package:
    vi = Vi("Read Text.vi")
    target = vi.control("target", PATH, REQUIRED)
    text_type = vi.add_type(_LINES) if with_count and flags & BIT_4 else STR
    text = vi.indicator("text", text_type)
    out = vi.error_out()
    slots = [
        ("error out", 0, ERR, True),
        ("text", 2, text_type, True),
        ("error in", 8, ERR, False),
        ("file", 11, PATH, False),
    ]
    if with_count:
        slots.append(("count", 10, I32, False))
    node = vi.primitive(8070, slots, obj_flags=flags)
    vi.wire(target, node["file"])
    if with_count:
        vi.wire(vi.control("count", I32, REQUIRED), node["count"])
    vi.wire(node["text"], text)
    vi.wire(node["error out"], out)
    project.add(vi)
    return project.generate("Read Text.vi")


_LINES = (
    '<TypeDesc Type="Array" Format="inline">'
    '<Dimension Flags="0x00FF" FixedSize="0xFFFFFF" />'
    f'<TypeDesc TypeID="{STR}" /></TypeDesc>'
)

_THREE_LINES = b"one\r\ntwo\nthree"


def _read_text(
    project: Project,  # noqa: F811
    tmp_path: Path,
    flags: int,
    count: int | None = None,
) -> object:
    source = tmp_path / "in.txt"
    source.write_bytes(_THREE_LINES)
    package = _read_package(project, flags, with_count=count is not None)
    if count is None:
        return package.function(source).text
    return package.function(source, count=count).text


@pytest.mark.parametrize("flags", [BIT_2 | BIT_4, BIT_4])
def test_read_lines_without_count_reads_one_line_as_a_string(
    project: Project,  # noqa: F811
    tmp_path: Path,
    flags: int,
) -> None:
    assert _read_text(project, tmp_path, flags) == "one"


@pytest.mark.parametrize(
    ("flags", "count", "expected"),
    [
        (BIT_2 | BIT_4, 2, ["one", "two"]),
        (BIT_2 | BIT_4, -1, ["one", "two", "three"]),
        (BIT_4, -1, ["one", "two", "three"]),
        (BIT_2, 3, "one"),
        (BIT_2, -1, "one\ntwo\nthree"),
    ],
)
def test_count_limits_what_is_read(
    project: Project,  # noqa: F811
    tmp_path: Path,
    flags: int,
    count: int,
    expected: object,
) -> None:
    assert _read_text(project, tmp_path, flags, count) == expected


def test_a_file_opened_from_a_path_is_closed_after_the_read(
    project: Project,  # noqa: F811
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    source = tmp_path / "in.txt"
    source.write_bytes(_THREE_LINES)
    package = _read_package(project, BIT_2)
    opened: list[IO[str]] = []
    real_open = builtins.open

    def recording_open(*args: Any, **kwargs: Any) -> IO[str]:
        handle = real_open(*args, **kwargs)
        opened.append(handle)
        return handle

    monkeypatch.setattr(builtins, "open", recording_open)
    package.function(source)
    monkeypatch.undo()
    assert opened
    assert all(handle.closed for handle in opened)


def test_generated_code_without_read_lines_returns_the_text(
    project: Project,  # noqa: F811
    tmp_path: Path,
) -> None:
    source = tmp_path / "in.txt"
    source.write_bytes(b"one\r\ntwo")
    result = _read_package(project, BIT_2).function(source)
    assert result.text == "one\ntwo"


def test_generated_code_with_convert_eol_off_reads_the_text_as_it_is(
    project: Project,  # noqa: F811
    tmp_path: Path,
) -> None:
    source = tmp_path / "in.txt"
    source.write_bytes(b"one\r\ntwo")
    result = _read_package(project, 0).function(source)
    assert result.text == "one\r\ntwo"


def test_generated_in_range_includes_the_upper_limit_when_the_option_is_on() -> None:
    assert in_range(48.0, 57.0, 57.0, flags=0x300000).in_range is True
    assert in_range(48.0, 57.0, 57.0, flags=0x200000).in_range is False
    assert in_range(48.0, 48.0, 57.0, flags=0x100000).in_range is False
