"""Terse lvnet writes a constant of a named cluster type that holds the type's
default value as ``(default <Type>)``, and a named type's name alone; verbose
lvnet and JSON keep the full value, and both read back (#273). One tiny diagram
per case."""

from __future__ import annotations

import json

import pytest

from lvkit.graph.lvnet_parse import parse_lvnet
from lvkit.graph.lvnet_reconstruct import reconstruct_module
from lvkit.graph.netlist import render_lvnet
from tests.error_diagrams import Project, Vi, project  # noqa: F401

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


def _vi(type_desc: str, hex_value: str, *, label: str | None = None) -> Vi:
    vi = Vi("Const.vi")
    pair = vi.add_type(type_desc)
    out = vi.indicator("out", pair)
    vi.wire(vi.constant(pair, hex_value, label=label), out)
    return vi


def test_a_default_valued_named_cluster_is_shortened_in_terse(
    project: Project,  # noqa: F811
) -> None:
    project.add(_vi(PAIR, DEFAULT_PAIR))
    views = project.views("Const.vi")
    assert "    out = (default Pair)\n" in views.terse + "\n"
    assert "    out = {'code': 0, 'source': ''}" in views.lvnet
    assert "(default Pair)" not in views.lvnet
    assert "{'code': 0, 'source': ''}" in json.dumps(views.json)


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
    assert "(default" not in views.terse
    assert views.terse.splitlines()[-1].startswith("    out = {'code': ")


def test_a_labeled_constant_names_its_type_alone_in_terse(
    project: Project,  # noqa: F811
) -> None:
    project.add(_vi(PAIR, DEFAULT_PAIR, label="Start"))
    views = project.views("Const.vi")
    assert "constant Start_103 : Pair = (default Pair)" in views.terse
    assert (
        "constant Start_103 : Pair{code, source} = {'code': 0, 'source': ''}"
        in views.lvnet
    )


def test_corpus_class_default_is_one_short_line_and_reads_back() -> None:
    from pathlib import Path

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
    assert "in   input cluster  : Item_Interface = (default Item_Interface)" in terse
    assert "= {'Init': Path(\"/\"), 'Exit': Path(\"/\")" in verbose
    assert max(len(line) for line in terse.splitlines()) < 200
    for is_verbose, text in ((True, verbose), (False, terse)):
        rebuilt = reconstruct_module(parse_lvnet(text))
        assert render_lvnet(rebuilt, display_name=path.name, verbose=is_verbose) == text


@pytest.mark.parametrize("label", [None, "Start"])
def test_terse_and_verbose_read_back(
    project: Project,  # noqa: F811
    label: str | None,
) -> None:
    project.add(_vi(PAIR, DEFAULT_PAIR, label=label))
    views = project.views("Const.vi")
    for verbose, text in ((True, views.lvnet), (False, views.terse)):
        rebuilt = reconstruct_module(parse_lvnet(text))
        assert render_lvnet(rebuilt, display_name="Const.vi", verbose=verbose) == text
