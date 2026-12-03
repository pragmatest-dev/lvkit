"""Terse lvnet writes a constant of a named cluster type that holds the type's
default value as ``<Type>()``, and a named type's name alone; verbose
lvnet and JSON keep the full value, and both read back to the same graph: the
constant stays a constant, an unwired terminal stays unwired (#273). One tiny
diagram per case."""

from __future__ import annotations

import json
import re
from dataclasses import fields, is_dataclass
from pathlib import Path

import pytest

from lvkit.graph.lvnet_parse import parse_lvnet
from lvkit.graph.lvnet_reconstruct import reconstruct_module
from lvkit.graph.netlist import build_netlist_from_graph, render_lvnet
from lvkit.graph.netlist_models import (
    ConstantRef,
    ControlRef,
    DefaultValue,
    NetlistModule,
    NodeTerminal,
    StructureNet,
    UnresolvedRef,
)
from tests.error_diagrams import (  # noqa: F401
    I32,
    REQUIRED,
    Project,
    Vi,
    project,
)

PAIR = (
    '<TypeDesc Type="TypeDef"><TypeDesc Type="Cluster" Nested="True" Label="Pair">'
    '<TypeDesc TypeID="4" /><TypeDesc TypeID="5" />'
    '</TypeDesc><Label Text="Pair.ctl" /></TypeDesc>'
)
ANONYMOUS = (
    '<TypeDesc Type="Cluster"><TypeDesc TypeID="4" /><TypeDesc TypeID="5" /></TypeDesc>'
)
DEFAULT_PAIR = "0000000000000000"
FILLED_PAIR = "0000000500000000"
FILLED_TEXT = "000000000000000141"
FULL_PAIR = "{'code': 0, 'source': ''}"
_STRUCTURE_NET = re.compile(
    r"^(?:(?:case|loop|sequence|disabled|event|inplace)_\d+[.:]|fb\d+$)"
)


def _vi(type_desc: str, hex_value: str, *, label: str | None = None) -> Vi:
    vi = Vi("Const.vi")
    pair = vi.add_type(type_desc)
    out = vi.indicator("out", pair)
    vi.wire(vi.constant(pair, hex_value, label=label), out)
    return vi


def _drive_kinds(node: object, path: str = "") -> list[tuple[str, str]]:
    """What drives each position of a netlist: a wire from a producer, a
    constant, a control, or the unwired default; by position, never by uid or
    type text, so two netlists with the same nodes and wires give the same list."""
    if isinstance(node, DefaultValue):
        return [(path, "default")]
    if isinstance(node, ControlRef):
        return [(path, "control")]
    if isinstance(node, NodeTerminal | UnresolvedRef):
        return [(path, "net")]
    if isinstance(node, StructureNet) and _STRUCTURE_NET.match(node.text):
        return [(path, "structure net")]
    if isinstance(node, StructureNet | ConstantRef):
        return [(path, "constant")]
    if isinstance(node, list | tuple):
        return [
            kind
            for i, item in enumerate(node)
            for kind in _drive_kinds(item, f"{path}[{i}]")
        ]
    if is_dataclass(node) and not isinstance(node, type):
        return [
            kind
            for f in fields(node)
            if f.name != "lv_type"
            for kind in _drive_kinds(getattr(node, f.name), f"{path}.{f.name}")
        ]
    return []


def _module(project: Project, name: str) -> NetlistModule:  # noqa: F811
    views = project.views(name)
    return build_netlist_from_graph(views.graph, views.vi)


def _assert_same_graph(module: NetlistModule, text: str) -> None:
    rebuilt = reconstruct_module(parse_lvnet(text))
    assert _drive_kinds(rebuilt) == _drive_kinds(module)


def test_a_default_valued_named_cluster_is_shortened_in_terse(
    project: Project,  # noqa: F811
) -> None:
    project.add(_vi(PAIR, DEFAULT_PAIR))
    views = project.views("Const.vi")
    assert "    out = Pair()\n" in views.terse + "\n"
    assert f"    out = {FULL_PAIR}" in views.lvnet
    assert "Pair()" not in views.lvnet
    assert FULL_PAIR in json.dumps(views.json)


@pytest.mark.parametrize(
    "type_desc, hex_value",
    [(PAIR, FILLED_PAIR), (PAIR, FILLED_TEXT), (ANONYMOUS, DEFAULT_PAIR)],
)
def test_a_value_that_is_not_the_default_or_an_anonymous_cluster_stays_full(
    project: Project,  # noqa: F811
    type_desc: str,
    hex_value: str,
) -> None:
    project.add(_vi(type_desc, hex_value))
    views = project.views("Const.vi")
    assert "()" not in views.terse
    assert views.terse.splitlines()[-1].startswith("    out = {'code': ")


def test_a_labeled_constant_names_its_type_alone_in_terse(
    project: Project,  # noqa: F811
) -> None:
    project.add(_vi(PAIR, DEFAULT_PAIR, label="Start"))
    views = project.views("Const.vi")
    assert "constant Start_103 : Pair = Pair()" in views.terse
    assert f"constant Start_103 : Pair{{code, source}} = {FULL_PAIR}" in views.lvnet


@pytest.mark.parametrize("label", [None, "Start"])
def test_terse_and_verbose_read_back_to_the_same_graph(
    project: Project,  # noqa: F811
    label: str | None,
) -> None:
    project.add(_vi(PAIR, DEFAULT_PAIR, label=label))
    views = project.views("Const.vi")
    for verbose, text in ((True, views.lvnet), (False, views.terse)):
        rebuilt = reconstruct_module(parse_lvnet(text))
        assert render_lvnet(rebuilt, display_name="Const.vi", verbose=verbose) == text
    module = _module(project, "Const.vi")
    _assert_same_graph(module, views.terse)
    _assert_same_graph(module, views.lvnet)


def test_a_shift_register_started_from_the_default_keeps_its_constant(
    project: Project,  # noqa: F811
) -> None:
    vi = Vi("Register.vi")
    pair = vi.add_type(PAIR)
    n = vi.control("n", I32, REQUIRED)
    out = vi.indicator("out", pair)
    loop = vi.loop("forLoop", shift_registers=[pair])
    register = loop.shift_registers[0]
    vi.wire(n, loop.selector)
    vi.wire(vi.constant(pair, DEFAULT_PAIR), register.left_outer)
    vi.wire(register.left_face, register.right_face)
    vi.wire(register.right_outer, out)
    project.add(vi)
    views = project.views("Register.vi")
    assert "init = Pair()" in views.terse
    assert "Pair()" not in views.lvnet
    module = _module(project, "Register.vi")
    _assert_same_graph(module, views.terse)
    _assert_same_graph(module, views.lvnet)


def test_an_output_tunnel_driven_by_the_default_constant_is_written_short(
    project: Project,  # noqa: F811
) -> None:
    """A constant on an output tunnel is written ``<Type>()`` in terse too."""
    vi = Vi("Tunnel.vi")
    pair = vi.add_type(PAIR)
    n = vi.control("n", I32, REQUIRED)
    out = vi.indicator("out", pair)
    loop = vi.loop("forLoop", tunnels=[(pair, True)])
    vi.wire(n, loop.selector)
    with vi.inside(loop.scopes[0]):
        constant = vi.constant(pair, DEFAULT_PAIR)
    vi.wire(constant, loop.tunnels[0].faces[0])
    vi.wire(loop.tunnels[0].outer, out)
    project.add(vi)
    views = project.views("Tunnel.vi")
    assert "= Pair()" in views.terse
    assert f"= {FULL_PAIR}" in views.lvnet
    module = _module(project, "Tunnel.vi")
    _assert_same_graph(module, views.terse)
    _assert_same_graph(module, views.lvnet)


def test_an_unwired_output_tunnel_still_reads_back_unwired(
    project: Project,  # noqa: F811
) -> None:
    vi = Vi("Unwired.vi")
    pair = vi.add_type(PAIR)
    n = vi.control("n", I32, REQUIRED)
    out = vi.indicator("out", pair)
    loop = vi.loop("forLoop", tunnels=[(pair, True)])
    vi.wire(n, loop.selector)
    vi.wire(loop.tunnels[0].outer, out)
    project.add(vi)
    views = project.views("Unwired.vi")
    assert "last-value unwired" in views.terse
    module = _module(project, "Unwired.vi")
    assert "default" in {kind for _, kind in _drive_kinds(module)}
    _assert_same_graph(module, views.terse)


def test_an_unwired_input_still_reads_back_unwired(
    project: Project,  # noqa: F811
) -> None:
    vi = Vi("Call.vi")
    out = vi.indicator("out", I32)
    callee = vi.step("Step.vi")
    vi.wire(callee["r"], out)
    project.add(vi)
    views = project.views("Call.vi")
    module = _module(project, "Call.vi")
    kinds = {kind for _, kind in _drive_kinds(module)}
    assert "default" in kinds
    _assert_same_graph(module, views.terse)


def test_corpus_class_default_is_one_short_line_and_reads_back() -> None:
    from lvkit.graph.netlist_build import build_netlist_from_graph
    from tests.corpus_graphs import load_corpus_vi

    path = Path(
        ".lvkit/cache/samples/actor-framework/Providers/AddActor/Item_Interface.vi"
    )
    if not path.exists():
        pytest.skip(f"Sample not available: {path}")
    graph, key = load_corpus_vi(path)
    module = build_netlist_from_graph(graph, key)
    terse = render_lvnet(module, display_name=path.name)
    verbose = render_lvnet(module, display_name=path.name, verbose=True)
    assert "in   input cluster  : Item_Interface = Item_Interface()" in terse
    assert "= {'Init': Path(\"/\"), 'Exit': Path(\"/\")" in verbose
    # The value is one short line; the type's own definition is in the footnote.
    diagram, _, footnote = terse.partition("\n  types :")
    assert max(len(line) for line in diagram.splitlines()) < 200
    assert "    Item_Interface = Cluster{" in footnote
    for is_verbose, text in ((True, verbose), (False, terse)):
        rebuilt = reconstruct_module(parse_lvnet(text))
        assert render_lvnet(rebuilt, display_name=path.name, verbose=is_verbose) == text
        assert _drive_kinds(rebuilt) == _drive_kinds(module)


@pytest.mark.parametrize(
    "label, defined",
    [("Start", True), (None, False)],
)
def test_terse_defines_the_named_types_of_the_lines_that_carry_a_value(
    project: Project,  # noqa: F811
    label: str | None,
    defined: bool,
) -> None:
    """A labeled constant is a line with a value, so terse defines its named
    type; an indicator drive carries no type of its own, so terse defines none."""
    project.add(_vi(PAIR, DEFAULT_PAIR, label=label))
    views = project.views("Const.vi")
    assert ("\n  types :\n    Pair = Cluster{ code : " in views.terse) is defined
    assert "\n  types :\n    Pair = Cluster{ code : " in views.lvnet
