"""Which terminal is which in two versions of a node: a row added above others moves
them down without changing what they are wired to, and a wire that has nothing to do
with an added or removed node keeps its own row."""

# ruff: noqa: F811

from __future__ import annotations

from collections.abc import Callable

import pytest

from lvkit.graph.diff import diff_to_dict, format_diff
from lvkit.graph.diff_terminals import TerminalMatching
from lvkit.graph.models import PrimitiveNode
from lvkit.models import Terminal
from tests.error_diagrams import (
    BOOL,
    ERR,
    I32,
    STR,
    Project,
    Vi,
    bundle,
    project,  # noqa: F401
    unbundle,
)
from tests.panel_diagrams import value_property

_TERMINAL = '<SL__arrayElement class="term"'
_ROW_TYPES = {"status": BOOL, "code": I32, "source": STR}

Edit = Callable[[Vi], None]


@pytest.fixture
def subvis(project: Project) -> Project:
    """``project`` with the subVIs the diagrams below call."""
    for name in ("a.vi", "b.vi", "c.vi", *(f"{row}.vi" for row in _ROW_TYPES)):
        project.add(Vi(name))
    return project


def _diff(
    project: Project, before: Edit, after: Edit
) -> tuple[list[tuple[str, str, str | None]], list[str]]:
    """The ``(change, label, detail)`` of each change and the text report's lines."""
    views = []
    for name, build in (("Before.vi", before), ("After.vi", after)):
        vi = Vi(name)
        build(vi)
        project.add(vi)
        views.append(project.views(name))
    x, y = views
    data = diff_to_dict(x.graph, y.graph, x.vi, y.vi)
    text = format_diff(x.graph, y.graph, x.vi, y.vi)
    changes = [(c["change"], c["label"], c["detail"]) for c in data["changes"]]
    return changes, text.splitlines()


def _without_row(vi: Vi, row: int) -> None:
    """Take the row ``row`` out of the by-name node, drawn last, keeping every uid."""
    (at,) = [i for i, node in enumerate(vi.root.nodes) if 'class="nMux"' in node]
    head, *terminals = vi.root.nodes[at].split(_TERMINAL)
    first_row = len(terminals) - 3
    del terminals[first_row + row]
    vi.root.nodes[at] = _TERMINAL.join([head, *terminals])


def _bundle(with_status: bool) -> Edit:
    """Bundle By Name of an error, ``code`` and ``source`` each wired from its own
    subVI, and above them ``status`` when ``with_status``."""

    def build(vi: Vi) -> None:
        values = {
            row: vi.subvi(f"{row}.vi", v=(0, lv_type, True))["v"]
            for row, lv_type in _ROW_TYPES.items()
        }
        node = bundle(vi, [("status", 0), ("code", 1), ("source", 2)])
        for row in ("code", "source"):
            vi.wire(values[row], node[row])
        if not with_status:
            _without_row(vi, 0)

    return build


def _unbundle(with_status: bool) -> Edit:
    """Unbundle By Name of an error, ``code`` and ``source`` each wired to its own
    subVI, and above them ``status`` when ``with_status``."""

    def build(vi: Vi) -> None:
        cluster = vi.subvi("a.vi", e=(0, ERR, True))["e"]
        node = unbundle(vi, [("status", 0), ("code", 1), ("source", 2)])
        vi.wire(cluster, node["cluster"])
        for row in ("code", "source"):
            sink = vi.subvi(f"{row}.vi", v=(0, _ROW_TYPES[row], False))["v"]
            vi.wire(node[row], sink)
        if not with_status:
            _without_row(vi, 0)

    return build


@pytest.mark.parametrize(
    ("in_before", "detail"), [(False, "+status"), (True, "-status")]
)
@pytest.mark.parametrize("build", [_bundle, _unbundle])
def test_a_field_added_or_removed_above_others_moves_no_wire(
    subvis: Project, build: Callable[[bool], Edit], in_before: bool, detail: str
) -> None:
    changes, _ = _diff(subvis, build(in_before), build(not in_before))
    assert [(change, text) for change, _, text in changes] == [("modified", detail)]


def _one_field(field: str, index: int) -> Edit:
    """Unbundle By Name of an error with the one row ``field``, wired to ``c.vi``."""

    def build(vi: Vi) -> None:
        cluster = vi.subvi("a.vi", e=(0, ERR, True))["e"]
        node = unbundle(vi, [(field, index)])
        vi.wire(cluster, node["cluster"])
        vi.wire(node[field], vi.subvi("c.vi", v=(0, I32, False))["v"])

    return build


def test_a_row_set_to_another_field_is_reported(subvis: Project) -> None:
    changes, lines = _diff(subvis, _one_field("source", 2), _one_field("code", 1))
    assert [(change, text) for change, _, text in changes] == [
        ("modified", "+code, -source")
    ]
    assert len(lines) == 1 and lines[0].endswith("(+code, -source)")


def _property_node(*rows: str) -> Edit:
    return lambda vi: value_property(vi, vi.control("num", I32), list(rows)) and None


@pytest.mark.parametrize(
    ("before", "after", "detail"),
    [
        (["Visible"], ["Disabled"], "+Disabled, -Visible"),
        (["Visible"], ["Disabled", "Visible"], "+Disabled"),
        (["Disabled", "Visible"], ["Visible"], "-Disabled"),
        (["Disabled", "Visible"], ["Visible", "Disabled"], None),
    ],
)
def test_the_rows_of_a_property_node(
    project: Project, before: list[str], after: list[str], detail: str | None
) -> None:
    changes, _ = _diff(project, _property_node(*before), _property_node(*after))
    assert [text for _, _, text in changes] == ([] if detail is None else [detail])


def _row(name: str, field_index: int, position: int = 0) -> Terminal:
    return Terminal(
        id=f"{name}{field_index}",
        index=position,
        direction="output",
        display_name=name,
        nmux_role="list",
        nmux_field_index=field_index,
    )


@pytest.mark.parametrize(
    ("before", "after", "detail"),
    [
        (_row("source", 2), _row("code", 1), "+code, -source"),
        (_row("source", 2), _row("origin", 2), ""),
        (_row("source", 2), _row("source", 3), ""),
        (_row("source", 2), _row("source", 2, position=1), ""),
    ],
    ids=["switched", "renamed", "moved in its cluster", "moved down"],
)
def test_only_a_row_set_to_another_field_is_a_change_of_the_node(
    before: Terminal, after: Terminal, detail: str
) -> None:
    old, new = (
        PrimitiveNode(
            id=f"{side}::1", vi=side, vi_path=side, terminals=[row], node_type="nMux"
        )
        for side, row in (("a.vi", before), ("b.vi", after))
    )
    matching = TerminalMatching()
    assert matching.add(old, new, is_data_node=False).text == detail
    assert (matching.index_before(after.id, after.index) == before.index) == (
        not detail
    )


def _chain(*, wired: bool, extra: bool) -> Edit:
    """``a.vi`` and ``b.vi``, joined by a wire when ``wired``, and with ``extra`` an
    unrelated call of ``c.vi`` beside them."""

    def build(vi: Vi) -> None:
        source = vi.subvi("a.vi", v=(0, I32, True))["v"]
        sink = vi.subvi("b.vi", v=(0, I32, False))["v"]
        if wired:
            vi.wire(source, sink)
        if extra:
            vi.subvi("c.vi", v=(0, I32, True))

    return build


@pytest.mark.parametrize("with_extra", ["before", "after"])
@pytest.mark.parametrize("with_wire", ["before", "after"])
def test_a_wire_has_its_row_beside_an_added_or_removed_node(
    subvis: Project, with_wire: str, with_extra: str
) -> None:
    before, after = (
        _chain(wired=side == with_wire, extra=side == with_extra)
        for side in ("before", "after")
    )
    changes, lines = _diff(subvis, before, after)
    assert len(changes) == 2
    signs = {"before": "-", "after": "+"}
    (wire,) = [line for line in lines if "a.vi" in line]
    assert wire.startswith(signs[with_wire])
    (node,) = [line for line in lines if "c.vi" in line]
    assert node.startswith(signs[with_extra])


def test_the_wires_of_an_added_node_are_in_its_own_line(subvis: Project) -> None:
    def alone(vi: Vi) -> None:
        vi.subvi("a.vi", v=(0, I32, True))

    changes, lines = _diff(subvis, alone, _chain(wired=True, extra=False))
    assert [(change, label) for change, label, _ in changes] == [("added", "b.vi")]
    assert len(lines) == 1 and "a.vi" in lines[0]
