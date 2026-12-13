"""Timed Loop and Timed Sequence code generation on tiny diagrams: the generated
Python is read and run."""

# ruff: noqa: F811, F401

from __future__ import annotations

import time
from pathlib import Path

import pytest

from lvkit.graph import InMemoryVIGraph, load_vi_by_path
from lvkit.graph.models import PrimitiveNode
from lvkit.graph.timed_structure import (
    configured_default,
    decoded_state,
    timed_owners,
    timing_field_of,
)
from lvkit.load_mode import LoadMode
from lvkit.models import TimingField, XDataNodeRole
from lvkit.render.glyphs.nodes.xnode import XNodeGlyph
from lvkit.render.glyphs.structures.factory import structure_body_glyph
from lvkit.render.glyphs.structures.while_loop import TimedLoopGlyph
from lvkit.render.scene import build_scene
from tests.error_diagrams import (
    RECOMMENDED,
    REQUIRED,
    Project,
    Vi,
    failing_step,
    project,
    step_vi,
)
from tests.samples import SAMPLES_ROOT
from tests.timed_codegen_diagrams import (
    BOOL,
    ERR,
    I32,
    STR,
    TICK,
    F,
    Timed,
    shown,
    stopping_loop,
    stored_state,
    tick_vi,
    timed_loop,
    timed_sequence_node,
)
from tests.timed_diagrams import data_node, diagram, timed_sequence

NAME = "Timed.vi"
SOFTWARE_CLOCK = {"source_type": "1", "period": 20, "mode": 2}

_PACED_LOOP = """\
    period = 20 / 1000
    due = time.monotonic()
    while True:
        tick_result = tick()
        if tick_result.stop:
            break
        due += period
        now = time.monotonic()
        if now > due:
            due += math.ceil((now - due) / period) * period
        time.sleep(due - now)
"""


def _vi(project: Project, **kwargs: object) -> tuple[Vi, Timed]:
    """A VI holding a Timed Loop that stops after three iterations."""
    project.add(tick_vi())
    vi = Vi(NAME)
    timed = timed_loop(vi, **kwargs)  # type: ignore[arg-type]
    stopping_loop(vi, timed)
    return vi, timed


def _generate(project: Project, vi: Vi, stop_after: int = 3):  # noqa: ANN202, F811
    project.add(vi)
    return project.generate(NAME, {"tick": TICK.format(stop_after=stop_after)})


def test_a_software_clock_loop_is_paced_and_keeps_its_phase(
    project: Project,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    stored_state(monkeypatch, **SOFTWARE_CLOCK)
    vi, _ = _vi(project)
    package = _generate(project, vi)
    assert package.gaps == []
    assert package.source.endswith(f"def timed():\n{_PACED_LOOP}".rstrip("\n"))
    started = time.monotonic()
    package.function()
    assert time.monotonic() - started >= 0.04
    assert len(package.stub("tick").CALLS) == 3


def test_an_fpga_clock_loop_generates_no_pacing(
    project: Project,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    stored_state(monkeypatch, source_type="8", period=1, mode=2)
    vi, _ = _vi(project)
    package = _generate(project, vi)
    assert package.gaps == []
    assert package.source.endswith(
        "def timed():\n"
        "    while True:\n"
        "        tick_result = tick()\n"
        "        if tick_result.stop:\n"
        "            break"
    )
    package.function()
    assert len(package.stub("tick").CALLS) == 3


def test_a_wired_period_is_read_once_in_milliseconds(
    project: Project,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    stored_state(monkeypatch, source_type="1", period=999, mode=2)
    project.add(tick_vi())
    vi = Vi(NAME)
    period = vi.control("period", I32, REQUIRED)
    timed = timed_loop(vi, input=[shown(F.PERIOD, I32)])
    stopping_loop(vi, timed)
    vi.wire(period, timed.input[F.PERIOD])
    package = _generate(project, vi)
    assert "    period_2 = period / 1000\n" in package.source
    started = time.monotonic()
    package.function(period=10)
    assert 0.02 <= time.monotonic() - started < 0.5


def test_an_unwired_stop_runs_until_the_right_data_node_error_ends_it(
    project: Project,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    stored_state(monkeypatch, source_type="8", period=1, mode=2)
    project.add(step_vi("fail.vi"))
    vi = Vi(NAME)
    timed = timed_loop(
        vi,
        right=[shown(F.ERROR, ERR)],
        output=[shown(F.ERROR, ERR, output=True)],
    )
    with vi.inside(timed.body):
        step = vi.step("fail.vi")
    with vi.inside(timed.body):
        vi.wire(vi.int_constant(0), step["x"])
    vi.wire(step["error out"], timed.right[F.ERROR])
    vi.wire(timed.output[F.ERROR], vi.error_out(RECOMMENDED))
    project.add(vi)
    package = project.generate(NAME, {"fail": failing_step("fail", 7)})
    assert package.gaps == []
    assert package.source.endswith(
        "def timed() -> TimedResult:\n"
        "    loop_error = None\n"
        "    while True:\n"
        "        fail_result = fail(x=0)\n"
        "        loop_error = fail_result.error_out\n"
        "        if loop_error is not None and loop_error.status:\n"
        "            break\n"
        "    error_out = loop_error\n"
        "    return TimedResult(error_out=error_out)"
    )
    assert package.function().error_out.code == 7


def test_the_left_data_node_reads_the_clock(
    project: Project,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    stored_state(monkeypatch, **SOFTWARE_CLOCK)
    project.add(tick_vi())
    vi = Vi(NAME)
    timed = timed_loop(
        vi,
        left=[shown(F.EXPECTED_START_ITERATION, I32, output=True)],
        tunnels=[(I32, True)],
    )
    stopping_loop(vi, timed)
    (out,) = timed.structure.tunnels
    vi.wire(timed.left[F.EXPECTED_START_ITERATION], out.faces[0])
    vi.wire(out.outer, vi.indicator("last", I32))
    package = _generate(project, vi)
    assert "round((due - timing_start) * 1000)" in package.source
    assert package.function().last == 40


def test_the_input_node_error_skips_the_structure(
    project: Project,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    stored_state(monkeypatch, **SOFTWARE_CLOCK)
    project.add(tick_vi())
    vi = Vi(NAME)
    error_in = vi.error_in(RECOMMENDED)
    timed = timed_loop(
        vi,
        input=[shown(F.ERROR, ERR)],
        output=[shown(F.ERROR, ERR, output=True)],
    )
    stopping_loop(vi, timed)
    vi.wire(error_in, timed.input[F.ERROR])
    vi.wire(timed.output[F.ERROR], vi.error_out(RECOMMENDED))
    package = _generate(project, vi)
    assert package.source.endswith(
        "def timed(*, error_in: LabVIEWError | None=None) -> TimedResult:\n"
        "    if error_in is None or not error_in.status:\n"
        + "\n".join(f"    {line}" for line in _PACED_LOOP.splitlines())
        + "\n        error_out = error_in\n"
        "    else:\n"
        "        error_out = error_in\n"
        "    return TimedResult(error_out=error_out)"
    )
    calls = package.stub("tick").CALLS
    assert package.function().error_out is None
    assert len(calls) == 3
    failed = package.function(error_in=package.error(5))
    assert failed.error_out.code == 5
    assert len(calls) == 3


def test_a_wired_mode_is_a_gap(
    project: Project,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    stored_state(monkeypatch, **SOFTWARE_CLOCK)
    project.add(tick_vi())
    vi = Vi(NAME)
    mode = vi.control("mode", I32, REQUIRED)
    timed = timed_loop(vi, input=[shown(F.MODE, I32)])
    stopping_loop(vi, timed)
    vi.wire(mode, timed.input[F.MODE])
    package = _generate(project, vi)
    (gap,) = package.gaps
    assert gap.reason == (
        "the Input Node's wired Mode has no code generation: only Error, Period, "
        "Structure Name, Priority and Processor are read"
    )
    with pytest.raises(NotImplementedError, match="wired Mode"):
        package.function(mode=2)


def test_a_loop_whose_clock_is_not_stored_is_a_gap(
    project: Project,
) -> None:
    vi, _ = _vi(project)
    package = _generate(project, vi)
    (gap,) = package.gaps
    assert "timing source is not known" in gap.reason


def test_a_stored_mode_other_than_2_is_a_gap(
    project: Project,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    stored_state(monkeypatch, source_type="1", period=20, mode=0)
    vi, _ = _vi(project)
    package = _generate(project, vi)
    (gap,) = package.gaps
    assert gap.reason == "the Input Node's Mode is 0: only 2 has code generation"


@pytest.mark.parametrize("clock", ["1", "8"])
def test_the_iteration_terminal_counts_from_zero_and_stops_at_the_largest_i32(
    clock: str,
    project: Project,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    stored_state(monkeypatch, source_type=clock, period=1, mode=2)
    project.add(tick_vi())
    vi = Vi(NAME)
    timed = timed_loop(vi, tunnels=[(I32, True)])
    stopping_loop(vi, timed)
    (out,) = timed.structure.tunnels
    vi.wire(timed.structure.iteration, out.faces[0])
    vi.wire(out.outer, vi.indicator("last", I32))
    package = _generate(project, vi)
    assert package.gaps == []
    assert "i = min(i + 1, 2 ** 31 - 1)" in package.source
    assert package.function().last == 2


def test_a_timed_sequence_runs_its_frame_once(
    project: Project,
) -> None:
    vi = Vi(NAME)
    xml = diagram(timed_sequence(data_nodes=True), data_node("910"), data_node("920"))
    vi._bd_xml = lambda: xml  # type: ignore[method-assign]
    project.add(vi)
    package = project.generate(NAME)
    assert package.gaps == []
    assert "NotImplementedError" not in package.source
    assert package.source.endswith("def timed():\n    pass")
    package.function()


def test_an_unwired_input_takes_the_value_of_the_state_field_its_id_names(
    project: Project, monkeypatch: pytest.MonkeyPatch
) -> None:
    stored_state(
        monkeypatch,
        listed=(F.SOURCE_NAME, F.PRIORITY),
        source_name="1 kHz",
        source_type="1",
        period=20,
        priority=100,
        assigned_cpu=-2,
    )
    vi = Vi(NAME)
    timed_loop(
        vi,
        input=[
            shown(F.SOURCE_NAME, STR),
            shown(F.PRIORITY, I32),
            shown(F.ASSIGNED_CPU, I32),
        ],
    )
    project.add(vi)
    verbose = project.views(NAME).lvnet
    assert 'in @1 : String unwired ; default "1 kHz"\n' in verbose
    assert "in @2 : I32 unwired ; default 100\n" in verbose
    # The state lists no field 28, so that input takes no stored value.
    assert "in @3 : I32 unwired ; default ?\n" in verbose


_GENERATE_SIGNAL = SAMPLES_ROOT.joinpath(
    "niveristand-engine-simulation-toolkit-fpga-ip",
    "IP Source",
    "Knock Sensor",
    "Generate Signal.vi",
)


@pytest.mark.needs_samples
def test_every_terminal_id_of_an_input_node_is_a_field_its_state_lists() -> None:
    """The terminal's ``<id>`` is the 1-based place of its field in the ``Timing``
    cluster, and the state lists that field by the same ``ID``, on a real file."""
    graph, vi = load_vi_by_path(_GENERATE_SIGNAL, LoadMode.MINIMAL, layout=False)
    owners = timed_owners(graph.iter_nodes(vi))
    inputs = [
        graph.get_graph_node(node_id)
        for node_id, owner in owners.items()
        if owner.role is XDataNodeRole.INPUT
    ]
    assert inputs
    for node in inputs:
        assert isinstance(node, PrimitiveNode)
        state = decoded_state(node)
        assert state is not None
        timing = next(f for f in state[1].fields or [] if f.name == "Timing")
        names = tuple(f.name for f in timing.type.fields or [])
        assert names == tuple(f.label for f in TimingField)
        for terminal in node.terminals:
            field = timing_field_of(terminal)
            if field is None:
                continue
            assert terminal.name == field.label
            assert configured_default(node, field) is not None


def test_a_data_node_draws_as_an_xnode_headed_by_its_role_at_its_stored_bounds(
    tmp_path: Path,
) -> None:
    bd_xml = tmp_path / "TimedSeq_BDHb.xml"
    bd_xml.write_text(
        diagram(timed_sequence(data_nodes=True), data_node("910"), data_node("920")),
        encoding="utf-8",
    )
    graph = InMemoryVIGraph()
    graph.load_vi(bd_xml, layout=True)
    scene = build_scene(graph, graph.list_vis()[0])
    assert scene is not None
    drawn = {rn.dom_id: rn for rn in scene.nodes}
    titles = {
        "910": "Input Node",
        "920": "Output Node",
        "930": "Left Data Node",
        "940": "Right Data Node",
    }
    for uid, title in titles.items():
        glyph = drawn[uid].glyph
        assert isinstance(glyph, XNodeGlyph)
        assert glyph.resource_name == title
        left, top, right, bottom = drawn[uid].bounds
        # The XML stores (top, left, bottom, right) = (10, 10, 60, 60).
        assert (right - left, bottom - top) == (50, 50)


def _sequence_vi(
    project: Project, readings: list[tuple[str, int, bool]], **kwargs: object
) -> Vi:
    """A Timed Sequence whose frame calls ``tick`` and whose readings (indicator
    name, field, is Output Node) are wired to indicators."""
    project.add(tick_vi())
    vi = Vi(NAME)
    left = [shown(f, I32, output=True) for _, f, out in readings if not out]
    output = [shown(f, I32, output=True) for _, f, out in readings if out]
    timed = timed_sequence_node(vi, left=left, output=output, **kwargs)  # type: ignore[arg-type]
    with vi.inside(timed.body):
        vi.subvi("tick.vi", stop=(0, BOOL, True))
    for name, field, out in readings:
        node = timed.output if out else timed.left
        vi.wire(node[field], vi.indicator(name, I32))
    return vi


def test_a_timed_sequence_frame_readings_are_computed_from_the_clock(
    project: Project, monkeypatch: pytest.MonkeyPatch
) -> None:
    stored_state(monkeypatch, source_type="1")
    vi = _sequence_vi(
        project,
        [
            ("started", F.ACTUAL_START_FRAME, False),
            ("global_start", F.GLOBAL_START_TIME, False),
            ("previous_end", F.ACTUAL_END_PREVIOUS_FRAME, False),
            ("duration", F.FRAME_DURATION, True),
            ("late", F.FINISHED_LATE_PREVIOUS_FRAME, True),
        ],
    )
    package = _generate(project, vi, 1)
    print(package.source)
    assert package.gaps == []
    result = package.function()
    assert result.started == 0
    assert result.previous_end == 0
    assert result.duration >= 0
    assert result.late == 0


def test_an_fpga_clock_reading_is_a_gap_because_it_counts_ticks(
    project: Project, monkeypatch: pytest.MonkeyPatch
) -> None:
    stored_state(monkeypatch, source_type="8", period=1, mode=2)
    vi = _sequence_vi(project, [("started", F.ACTUAL_START_FRAME, False)])
    package = _generate(project, vi, 1)
    (gap,) = package.gaps
    assert "FPGA clock, whose readings count ticks of a clock Python does not have" in (
        gap.reason
    )


def test_a_loop_reads_the_previous_iteration_and_has_no_previous_frame(
    project: Project, monkeypatch: pytest.MonkeyPatch
) -> None:
    stored_state(monkeypatch, **SOFTWARE_CLOCK)
    project.add(tick_vi())
    vi = Vi(NAME)
    timed = timed_loop(
        vi,
        left=[
            shown(F.ACTUAL_END_PREVIOUS_ITERATION, I32, output=True),
            shown(F.ACTUAL_END_PREVIOUS_FRAME, I32, output=True),
        ],
        tunnels=[(I32, True), (I32, True)],
    )
    stopping_loop(vi, timed)
    first, second = timed.structure.tunnels
    vi.wire(timed.left[F.ACTUAL_END_PREVIOUS_ITERATION], first.faces[0])
    vi.wire(timed.left[F.ACTUAL_END_PREVIOUS_FRAME], second.faces[0])
    vi.wire(first.outer, vi.indicator("previous_iteration", I32))
    vi.wire(second.outer, vi.indicator("previous_frame", I32))
    package = _generate(project, vi)
    assert package.gaps == []
    result = package.function()
    # The last iteration read the end of the one before it (milliseconds since the
    # loop began). A one-frame loop has no previous frame (NI: "Unavailable in
    # single-frame Timed Loop"): the type's default.
    assert result.previous_iteration >= 0
    assert result.previous_frame == 0


def test_a_timed_loop_draws_in_a_blue_band_and_a_timed_sequence_flat() -> None:
    loop = structure_body_glyph("timeLoop")
    assert isinstance(loop, TimedLoopGlyph)
    assert not isinstance(structure_body_glyph("whileLoop"), TimedLoopGlyph)
