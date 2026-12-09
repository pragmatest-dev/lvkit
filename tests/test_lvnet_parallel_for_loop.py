"""A parallel For Loop's parallel instances terminal ``P`` reads the same in every
view: ``in P : I32 = <source>`` (or ``unwired``) right after ``in N``, the value the
loop hands its body read inside as ``for-loop#<uid>::P``, hidden with
``(hidden=True)``. ``parallel=True`` and ``in P`` go together; a stored
``parallel-instances`` count is written on any For Loop that has one.

The diagram is tiny heap XML (``structure_diagrams.py``): a For Loop of 3 iterations
whose body increments the value it reads (the parallel instances terminal's inner
face, or the left shift register) and feeds the right shift register, whose value
after the loop drives the indicator ``result``.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from lvkit.codegen.builder import build_module
from lvkit.graph.border_kind import BorderKind
from lvkit.graph.lvnet_parse import parse_lvnet
from lvkit.graph.lvnet_reconstruct import LvnetReconstructError, reconstruct_module
from lvkit.graph.netlist import build_netlist_from_graph, render_lvnet
from tests.helpers import exec_generated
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

_PARALLEL = '<ParForWorkers uid="431" />'
_STATIC_4 = "<ParForNumStaticWorkers>04</ParForNumStaticWorkers>"
_STATIC_10 = "<ParForNumStaticWorkers>0A</ParForNumStaticWorkers>"
_HIDDEN = 0x800000


def _loop_xml(
    *,
    extra: str,
    parallel: bool,
    wired: bool = True,
    read: bool = True,
    hidden: bool = False,
) -> str:
    """A For Loop of 3 iterations. ``parallel``: it has the terminal P (outer 430,
    inner 432), wired from the constant 4 when ``wired``; ``read``: the body
    increments P's inner face, else the left shift register's."""
    border = [tunnel("lMax", 410, 411, [412]), tunnel("lSR", 420, 421, [422])]
    faces = [face(412, 411), face(422, 421), face(441, 440)]
    constants = [constant(701, I32, 3), constant(702, I32, 7), fp_terminal(5030, 30)]
    wires = [
        wire(901, 701, 410),
        wire(902, 702, 420),
        wire(904, 21, 441),
        wire(905, 442, 5030),
    ]
    if parallel:
        border.append(tunnel("parForWorkers", 430, 431, [432]))
        flags = f"<objFlags>{_HIDDEN}</objFlags>" if hidden else ""
        faces.append(
            f'<SL__arrayElement class="term" uid="432">{flags}'
            '<dco uid="431" /></SL__arrayElement>'
        )
        if wired:
            constants.append(constant(703, I32, 4))
            wires.append(wire(906, 703, 430))
    wires.append(wire(903, 432 if parallel and read else 422, 23))
    border.append(tunnel("rSR", 442, 440, [441], output=True))
    inner = diag(450, nodes=[srn(460, faces)])
    inner = inner.replace('<nodeList elements="1">', '<nodeList elements="2">', 1)
    inner = inner.replace("</nodeList>", increment(20) + "</nodeList>", 1)
    return root_diagram(
        [loop("forLoop", 400, border, inner, extra)],
        [srn(800, constants)],
        wires,
    )


def _views(tmp_path: Path, **kwargs: object) -> Views:
    (tmp_path / "T_FPHb.xml").write_text(
        front_panel_xml({}, {30: "result"}, pane={0: 30}), encoding="utf-8"
    )
    return load(tmp_path, _loop_xml(**kwargs))  # type: ignore[arg-type]


def test_a_wired_p_is_declared_after_n_and_read_in_the_body(tmp_path: Path) -> None:
    views = _views(tmp_path, extra=_PARALLEL + _STATIC_4, parallel=True)
    assert "for-loop#400 with (parallel=True, parallel-instances=4):" in views.lvnet
    assert (
        "      in N : I32 with (constant=#701) = 3\n"
        "      in P : I32 with (constant=#703) = 4\n"
        "      out i : I32\n"
        "      shift-register shift0 : I32 with (constant=#702) = 7\n"
    ) in views.lvnet
    assert views.lvnet.count("for-loop#400::P") == 1
    assert "= for-loop#400::P" in views.lvnet
    assert "in P : I32 = 4\n      out i : I32\n" in views.terse
    assert "    in  parallel instances terminal" in views.describe
    scope = _scope(views)
    assert scope["settings"] == {
        "kind": "for",
        "parallel": True,
        "parallel-instances": 4,
    }
    p = next(
        t
        for t in scope["terminals"]
        if t["net"]["kind"] == "For Loop parallel instances terminal"
    )
    assert p["direction"] == "in" and not p["hidden"]


def _scope(views: Views) -> dict:
    return next(i for i in views.json["body"] if i["kind"] == "for")


def test_an_unwired_p_says_unwired(tmp_path: Path) -> None:
    views = _views(
        tmp_path, extra=_PARALLEL + _STATIC_4, parallel=True, wired=False, read=False
    )
    assert "      in P : I32 unwired\n" in views.lvnet
    assert "      in P : I32 unwired\n" in views.terse
    assert "for-loop#400::P" not in views.lvnet


def test_a_hidden_p_is_marked_like_a_hidden_n(tmp_path: Path) -> None:
    views = _views(
        tmp_path, extra=_PARALLEL, parallel=True, wired=False, read=False, hidden=True
    )
    assert "      in P : I32 with (hidden=True) unwired\n" in views.lvnet
    assert "in P" not in views.terse
    reread = reconstruct_module(parse_lvnet(views.terse))
    scope = reread.body[0]
    assert any(
        t.net.kind is BorderKind.PARALLEL_INSTANCES and t.hidden
        for t in scope.terminals  # type: ignore[union-attr]
    )


def test_a_serial_loop_with_a_stored_count_writes_it_and_no_p(tmp_path: Path) -> None:
    views = _views(tmp_path, extra=_STATIC_10, parallel=False)
    assert "for-loop#400 with (parallel-instances=10):" in views.lvnet
    assert "in P" not in views.lvnet
    assert (
        "      in N : I32 with (constant=#701) = 3\n      out i : I32\n"
    ) in views.lvnet
    assert "for-loop#400 with (parallel-instances=10):" in views.terse


@pytest.mark.parametrize(
    "kwargs",
    [
        {"extra": _PARALLEL + _STATIC_4, "parallel": True},
        {"extra": _PARALLEL, "parallel": True, "wired": False, "read": False},
        {"extra": _PARALLEL, "parallel": True, "hidden": True, "wired": False},
        {"extra": _STATIC_10, "parallel": False},
    ],
)
def test_the_text_reads_back_to_the_same_graph(
    tmp_path: Path, kwargs: dict[str, object]
) -> None:
    views = _views(tmp_path, **kwargs)
    module = build_netlist_from_graph(views.graph, views.vi)
    rebuilt = reconstruct_module(parse_lvnet(views.lvnet))
    _assert_graph_identity(module, rebuilt, "T.vi")
    assert render_lvnet(rebuilt, display_name="T.vi", verbose=True) == views.lvnet


def test_in_p_needs_parallel_and_a_missing_p_reads_hidden(tmp_path: Path) -> None:
    views = _views(tmp_path, extra=_PARALLEL + _STATIC_4, parallel=True)
    without_flag = views.lvnet.replace(
        "with (parallel=True, parallel-instances=4)", "with (parallel-instances=4)"
    )
    with pytest.raises(LvnetReconstructError, match="for-loop#400.*parallel=True"):
        reconstruct_module(parse_lvnet(without_flag))
    # In terse text a loop with parallel=True and no `in P` has its P hidden.
    terse = views.terse.replace(
        "      in P : I32 = 4\n", ""
    )
    reread = reconstruct_module(parse_lvnet(terse)).body[0]
    p = next(
        t
        for t in reread.terminals  # type: ignore[union-attr]
        if t.net.kind is BorderKind.PARALLEL_INSTANCES
    )
    assert p.hidden


def test_the_generated_function_runs(tmp_path: Path) -> None:
    views = _views(tmp_path, extra=_PARALLEL + _STATIC_4, parallel=True)
    context = views.graph.get_vi_context(views.vi)
    source = build_module(context, views.vi, graph=views.graph)
    namespace: dict[str, object] = {}
    exec_generated(source, namespace, "T.py")  # noqa: S102
    assert namespace["t"]().result == 5  # type: ignore[operator]
