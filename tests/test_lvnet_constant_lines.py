"""A constant has a line of its own only with a shown label or more than one wire
(spec §10.1); otherwise it is written where it is read. One tiny diagram per
case, read back to the same graph in both modes."""

from __future__ import annotations

import pytest

from lvkit.graph.lvnet_parse import parse_lvnet
from lvkit.graph.lvnet_reconstruct import reconstruct_module
from lvkit.graph.netlist import build_netlist_from_graph, render_lvnet
from tests.corpus_graphs import load_corpus_vi
from tests.error_diagrams import I32, Project, Vi, project  # noqa: F401
from tests.samples import SAMPLES_ROOT


def _vi(*, label: str | None, label_hidden: bool, wires: int) -> Vi:
    vi = Vi("Const.vi")
    outs = [vi.indicator(f"out{n}", I32) for n in range(wires)]
    vi.wire(vi.constant(I32, "00000007", label=label, label_hidden=label_hidden), *outs)
    return vi


def _round_trips(text: str, verbose: bool) -> None:
    rebuilt = reconstruct_module(parse_lvnet(text))
    assert render_lvnet(rebuilt, display_name="Const.vi", verbose=verbose) == text


def test_a_constant_with_a_shown_label_has_a_line_of_its_own(
    project: Project,  # noqa: F811
) -> None:
    project.add(_vi(label="Start", label_hidden=False, wires=1))
    views = project.views("Const.vi")
    assert 'constant#103 : I32 with (label="Start") = 7' in views.terse
    assert "front-panel::'out0' = constant#103::value" in views.terse
    assert 'constant#103 : I32 with (label="Start", label-visible=True) = 7' in views.lvnet  # noqa: E501
    _round_trips(views.terse, False)
    _round_trips(views.lvnet, True)


def test_a_constant_with_a_hidden_label_and_one_wire_is_written_where_it_is_read(
    project: Project,  # noqa: F811
) -> None:
    project.add(_vi(label="Start", label_hidden=True, wires=1))
    views = project.views("Const.vi")
    assert "constant#" not in views.terse
    assert "front-panel::'out0' = 7" in views.terse
    assert (
        "front-panel::'out0' with (constant=#103, constant-label=\"Start\") = 7"
        in views.lvnet
    )
    _round_trips(views.terse, False)
    _round_trips(views.lvnet, True)


@pytest.mark.parametrize("label_hidden", [True, False])
def test_a_constant_with_two_wires_has_a_line_of_its_own(
    project: Project,  # noqa: F811
    label_hidden: bool,
) -> None:
    project.add(_vi(label=None, label_hidden=label_hidden, wires=2))
    views = project.views("Const.vi")
    assert "    constant#106 : I32 = 7" in views.terse
    assert "front-panel::'out0' = constant#106::value" in views.terse
    assert "front-panel::'out1' = constant#106::value" in views.terse
    _round_trips(views.terse, False)
    _round_trips(views.lvnet, True)


def test_a_constant_without_a_label_and_one_wire_is_written_where_it_is_read(
    project: Project,  # noqa: F811
) -> None:
    project.add(_vi(label=None, label_hidden=False, wires=1))
    views = project.views("Const.vi")
    assert "constant#" not in views.terse
    assert "front-panel::'out0' = 7" in views.terse
    assert "front-panel::'out0' with (constant=#103) = 7" in views.lvnet
    _round_trips(views.terse, False)
    _round_trips(views.lvnet, True)


MERGE_DIFF_IMAGES = SAMPLES_ROOT / (
    "measurement-plugin-labview/Source/Tools/subVIs"
    "/Merge Diff Images.vi"
)


@pytest.mark.needs_samples
def test_constants_labelled_with_quotes_are_lines_of_their_own_and_round_trip() -> None:
    """The two constants of Merge Diff Images are labelled ``225" observed …``: the
    label is a setting, never part of the handle."""
    graph, key = load_corpus_vi(MERGE_DIFF_IMAGES)
    module = build_netlist_from_graph(graph, key)
    for verbose in (False, True):
        name = "Merge Diff Images.vi"
        text = render_lvnet(module, display_name=name, verbose=verbose)
        assert ('constant#612 : U8 with (label="225\\" observed to represent green"') in text  # noqa: E501
        assert "tunnel in2 : U8 = constant#2291::value" in text
        rebuilt = reconstruct_module(parse_lvnet(text))
        assert render_lvnet(rebuilt, display_name=name, verbose=verbose) == text
