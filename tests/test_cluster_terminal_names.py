"""The whole-cluster terminals of Bundle/Unbundle By Name are NI's ``input cluster``
and ``output cluster`` in every view, found by the terminal's role and direction
(#273); the reader accepts the lvnet back."""

from __future__ import annotations

import json

import pytest

from lvkit.graph.lvnet_parse import parse_lvnet
from lvkit.graph.lvnet_reconstruct import reconstruct_module
from lvkit.graph.netlist import render_lvnet
from tests import error_construct_diagrams as C
from tests.error_diagrams import Project, project  # noqa: F401
from tests.samples import SAMPLES_ROOT


def test_unbundle_names_its_input_cluster(project: Project) -> None:  # noqa: F811
    views = project.views(C.unbundle_error(project))
    for text, slot in ((views.lvnet, "@0"), (views.terse, "")):
        assert (
            f"      in 'input cluster'{slot} : Error = front-panel::'error in'\n"
        ) in text
    assert "      out 'status'@1 : Boolean\n" in views.lvnet
    assert "      out 'status' : Boolean\n" in views.terse
    assert '"terminal":"input cluster"' in json.dumps(views.json, separators=(",", ":"))


def test_bundle_names_both_cluster_terminals(project: Project) -> None:  # noqa: F811
    views = project.views(C.bundle_error(project))
    for text, setting, slots in (
        (views.lvnet, " with (constant=#122)", ("@1", "@0")),
        (views.terse, "", ("", "")),
    ):
        assert (
            f"      in 'input cluster'{slots[0]} : Error{setting} = "
            "Error()\n"
        ) in text
        assert f"      out 'output cluster'{slots[1]} : Error\n" in text
        assert "= 'Bundle By Name'#112::'output cluster'" in text
    assert "in 0" not in views.describe


@pytest.mark.parametrize("case", [C.unbundle_error, C.bundle_error])
def test_the_names_round_trip_through_lvnet(project: Project, case) -> None:  # noqa: F811
    views = project.views(case(project))
    for verbose, text in ((True, views.lvnet), (False, views.terse)):
        rebuilt = reconstruct_module(parse_lvnet(text))
        assert render_lvnet(rebuilt, display_name="Err.vi", verbose=verbose) == text


@pytest.mark.needs_samples
def test_corpus_unbundle_by_name_is_named() -> None:
    from lvkit.graph.netlist_build import build_netlist_from_graph
    from tests.corpus_graphs import load_corpus_vi

    path = SAMPLES_ROOT.joinpath(
        "DCAF-DAQModule/source/editor node/Register For Events.vi"
    )
    if not path.exists():
        pytest.skip(f"Sample not available: {path}")
    graph, key = load_corpus_vi(path)
    text = render_lvnet(build_netlist_from_graph(graph, key), display_name=path.name)
    assert (
        "      in 'input cluster' : "
        "TypeDef{'Table Manager.lvlib:Table Manager.lvclass:references.ctl'}"
    ) in text
    assert "      in   0 " not in text
