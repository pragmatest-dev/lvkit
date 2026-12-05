"""A stacked shift register is one ``shift-register`` line with its depth, the wires
into its extra left elements (``shift0-init-back1``) and its elements read in the
body (``shift0``, ``shift0-back1``) and after the loop (``shift0-out``).

The diagram is tiny heap XML (``structure_diagrams.py``): a For Loop of 3 iterations
with one register of depth 2 (left elements start at 7 and 9) whose right terminal
is fed by an Increment and drives the indicator ``result``."""

from __future__ import annotations

from pathlib import Path

import pytest

from lvkit.graph import load_vi_by_path
from lvkit.graph.loading import LoadMode
from lvkit.graph.lvnet_parse import parse_lvnet
from lvkit.graph.lvnet_reconstruct import reconstruct_module
from lvkit.graph.netlist import build_netlist_from_graph, render_lvnet
from lvkit.graph.netlist_models import NetlistScope, ScopeTerminal
from tests.structure_diagrams import (
    I32,
    Views,
    constant,
    diag,
    face,
    fp_terminal,
    front_panel_xml,
    increment,
    load,
    loop,
    root_diagram,
    srn,
    tunnel,
    wire,
)
from tests.test_lvnet_identity import _assert_graph_identity


def _stacked_xml() -> str:
    right = tunnel("rSR", 442, 440, [441], output=True).replace(
        "<typeDesc>",
        '<lsrDCOList elements="2"><SL__arrayElement uid="421" />'
        '<SL__arrayElement uid="431" /></lsrDCOList><typeDesc>',
        1,
    )
    border = [
        tunnel("lMax", 410, 411, [412]),
        tunnel("lSR", 420, 421, [422]),
        tunnel("lSR", 430, 431, [432]),
        right,
    ]
    inner = diag(
        450,
        nodes=[
            srn(460, [face(412, 411), face(422, 421), face(432, 431), face(441, 440)])
        ],
    )
    inner = inner.replace('<nodeList elements="1">', '<nodeList elements="3">', 1)
    inner = inner.replace(
        "</nodeList>", increment(20) + increment(30) + "</nodeList>", 1
    )
    return root_diagram(
        [loop("forLoop", 400, border, inner)],
        [
            srn(
                800,
                [
                    constant(701, I32, 3),
                    constant(702, I32, 7),
                    constant(703, I32, 9),
                    fp_terminal(5030, 30),
                ],
            )
        ],
        [
            wire(901, 701, 410),
            wire(902, 702, 420),
            wire(906, 703, 430),
            wire(903, 422, 23),
            wire(907, 432, 33),
            wire(904, 21, 441),
            wire(905, 442, 5030),
        ],
    )


def _views(tmp_path: Path) -> Views:
    (tmp_path / "T_FPHb.xml").write_text(
        front_panel_xml({}, {30: "result"}, pane={0: 30}), encoding="utf-8"
    )
    return load(tmp_path, _stacked_xml())


def test_a_stacked_register_is_one_line_with_its_depth(tmp_path: Path) -> None:
    views = _views(tmp_path)
    lines = views.diagram.splitlines()
    assert "      shift-register shift0 : I32 with (depth=2, constant=#702) = 7" in lines  # noqa: E501
    assert "      for-loop#400::shift0-init-back1 with (constant=#703) = 9" in lines
    assert "    front-panel::'result' = for-loop#400::shift0-out" in lines
    assert "        in 'x'@1 : I32 = for-loop#400::shift0" in lines
    assert "        in 'x'@1 : I32 = for-loop#400::shift0-back1" in lines
    assert "      for-loop#400::shift0-next = 'Increment'#20::'x+1'" in lines


def test_a_stacked_register_reads_back_to_the_same_graph(tmp_path: Path) -> None:
    views = _views(tmp_path)
    module = build_netlist_from_graph(views.graph, views.vi)
    rebuilt = reconstruct_module(parse_lvnet(views.lvnet))
    _assert_graph_identity(module, rebuilt, "T.vi")
    assert render_lvnet(rebuilt, display_name="T.vi", verbose=True) == views.lvnet
    scope = rebuilt.body[0]
    assert isinstance(scope, NetlistScope)
    registers = [t for t in scope.terminals if isinstance(t, ScopeTerminal)]
    register = next(t for t in registers if t.depth == 2)
    assert len(register.back) == 1


_CORPUS = Path(".lvkit/cache/samples/LabVIEW-OOP-Classes")
_FILTER_MPA = (
    _CORPUS / "DAQ/Analog Input/AI_class/utils/Filter - Moving Point Average.vi"
)
_MONITOR_TORQUE = (
    _CORPUS / "Hardware/Moog Animatics SmartMotor/SmartMotor_class/Monitor Torque.vi"
)


@pytest.mark.needs_samples
@pytest.mark.parametrize(
    ("vi", "register", "back_wires"),
    [
        (_FILTER_MPA, "shift-register shift0 : DBL with (depth=20) unwired", 19),
        (_MONITOR_TORQUE, "shift-register shift0 : I32 with (depth=9) = constant#600", 8),  # noqa: E501
    ],
    ids=["twenty_deep_uninitialized", "nine_deep_initialized"],
)
def test_a_corpus_stacked_register_reads_back_to_the_same_graph(
    vi: Path, register: str, back_wires: int
) -> None:
    """A register of depth n is one line and n-1 ``init-back`` wires per register."""
    if not vi.exists():
        pytest.skip(f"sample corpus VI not present: {vi}")
    graph, key = load_vi_by_path(vi, LoadMode.MINIMAL, layout=False)
    module = build_netlist_from_graph(graph, key)
    text = render_lvnet(module, display_name=vi.name, verbose=True)
    assert register in text
    assert text.count("::shift0-init-back") == back_wires
    rebuilt = reconstruct_module(parse_lvnet(text))
    _assert_graph_identity(module, rebuilt, vi.name)
    assert render_lvnet(rebuilt, display_name=vi.name, verbose=True) == text
