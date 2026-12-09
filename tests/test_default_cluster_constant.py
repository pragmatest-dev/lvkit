"""A constant of a named cluster type that holds the type's default value is
``Cluster()`` in terse and verbose lvnet alike (the line's type names the cluster),
and both read back to the same graph: the constant stays a constant, an unwired
terminal stays unwired (#273). One tiny diagram per case."""

from __future__ import annotations

import re
from dataclasses import fields, is_dataclass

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
    StructureTerminal,
    UnresolvedRef,
)
from tests.error_diagrams import (  # noqa: F401
    I32,
    REQUIRED,
    Project,
    Vi,
    project,
)
from tests.samples import SAMPLES_ROOT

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
FULL_PAIR = "Cluster()"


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
    if isinstance(node, StructureTerminal):
        return [(path, "structure net")]
    if isinstance(node, ConstantRef):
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


def test_a_default_valued_named_cluster_is_an_empty_cluster_in_both_modes(
    project: Project,  # noqa: F811
) -> None:
    project.add(_vi(PAIR, DEFAULT_PAIR))
    views = project.views("Const.vi")
    assert "    front-panel::'out' = Cluster()\n" in views.terse + "\n"
    assert f"    front-panel::'out' with (constant=#103) = {FULL_PAIR}" in views.lvnet
    assert "Pair()" not in views.lvnet + views.terse
    assert views.json["outputs"][0]["source"]["value"] == {"code": 0, "source": ""}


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
    assert "Pair()" not in views.terse
    out_line = next(
        x
        for x in views.terse.splitlines()
        if x.startswith("    front-panel::'out' = ")
    )
    assert out_line.startswith("    front-panel::'out' = Cluster(")


def test_a_labeled_default_constant_is_an_empty_cluster_in_both_modes(
    project: Project,  # noqa: F811
) -> None:
    project.add(_vi(PAIR, DEFAULT_PAIR, label="Start"))
    views = project.views("Const.vi")
    assert (
        "constant#103 : TypeDef{'Pair.ctl'} with (label=\"Start\") = Cluster()"
    ) in views.terse
    assert (
        "constant#103 : TypeDef{'Pair.ctl'} "
        f'with (label="Start", label-visible=True) = {FULL_PAIR}'
    ) in views.lvnet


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
    assert "shift-register shift0 : TypeDef{'Pair.ctl'} = Cluster()" in views.terse
    assert "Pair()" not in views.lvnet + views.terse
    module = _module(project, "Register.vi")
    _assert_same_graph(module, views.terse)
    _assert_same_graph(module, views.lvnet)


def test_an_output_tunnel_driven_by_the_default_constant_is_an_empty_cluster(
    project: Project,  # noqa: F811
) -> None:
    """A constant on an output tunnel is ``Cluster()`` in terse too."""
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
    assert f"= {FULL_PAIR}" in views.terse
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
    assert "for-loop#106::out0 unwired" in views.terse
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


@pytest.mark.needs_samples
def test_corpus_typedef_default_is_one_short_line_and_reads_back() -> None:
    from lvkit.graph.netlist_build import build_netlist_from_graph
    from tests.corpus_graphs import load_corpus_vi

    path = SAMPLES_ROOT.joinpath(
        "actor-framework/Providers/AddActor/Item_Interface.vi"
    )
    if not path.exists():
        pytest.skip(f"Sample not available: {path}")
    graph, key = load_corpus_vi(path)
    module = build_netlist_from_graph(graph, key)
    terse = render_lvnet(module, display_name=path.name)
    verbose = render_lvnet(module, display_name=path.name, verbose=True)
    assert (
        "in 'input cluster' : TypeDef{'Item_Interface.ctl'} = Cluster()"
    ) in terse
    assert re.search(
        r"in 'input cluster'@\d+ : TypeDef\{'Item_Interface.ctl'\} "
        r"with \(constant=#\d+, constant-label=[^)]*\) = Cluster\(\)",
        verbose,
    )
    # The value is one short line; the type's own definition is in `types:`.
    diagram = terse.split("  block-diagram:\n", 1)[1]
    assert max(len(line) for line in diagram.splitlines()) < 200
    assert "    type 'Item_Interface.ctl' : Cluster{" in terse.split("  uses:")[0]
    for is_verbose, text in ((True, verbose), (False, terse)):
        rebuilt = reconstruct_module(parse_lvnet(text))
        assert render_lvnet(rebuilt, display_name=path.name, verbose=is_verbose) == text
        assert _drive_kinds(rebuilt) == _drive_kinds(module)




@pytest.mark.parametrize("label", ["Start", None])
def test_terse_defines_the_named_types_of_the_lines_it_writes(
    project: Project,  # noqa: F811
    label: str | None,
) -> None:
    """The front-panel line writes the named type, so terse defines it with or
    without a labeled constant."""
    project.add(_vi(PAIR, DEFAULT_PAIR, label=label))
    views = project.views("Const.vi")
    entry = (
        "\n  types:\n    type 'Pair.ctl' : "
        "Cluster{'code' : I32, 'source' : String}"
    )
    assert entry in views.terse
    assert entry in views.lvnet
