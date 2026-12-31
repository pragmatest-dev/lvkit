"""Timed Loop and Timed Sequence: what the structure and its four data nodes become.

A Timed Loop is a loop and a Timed Sequence a Flat Sequence; each owns an Input
Node and an Output Node beside it and a Left Data Node and a Right Data Node in its
frame (``graph/timed_structure.py``). The structure's generator reads the four
nodes' terminals once (``plan``) and writes everything they say; the nodes' own
generators (``generate_data_node``) only bind what the structure has not.

Each data node terminal is a field of the Input Node's ``Timing`` cluster
(``TimingField``) and means one thing:

- Input Node. Error guards the whole structure: it does not run on an error, its
  outputs take their defaults and the Output Node's Error is the incoming error.
  Source Name and Source Type say the clock: a software clock (the 1 kHz clock of a
  host loop) paces the loop with ``time.monotonic()`` and ``time.sleep``, keeping
  the phase (Mode 2: discard missed periods, maintain original phase); an FPGA
  clock counts ticks of a clock Python does not have, so its period generates
  nothing. Structure Name, Priority and Processor are left out (parallel branches
  run one after another, so neither is observable). Offset 0, Deadline, Start and
  Timeout -1 and Mode 2 are what the code does; any other value, wired or stored, is
  a gap, as is a wired Source Name.
- Left Data Node. Error is the Input Node's error. Its timing readings are computed
  from ``time.monotonic()`` (milliseconds since the loop (or the Timed Sequence)
  began, as a software clock counts); a reading NI marks unavailable with no previous
  frame is the type's default, and an FPGA clock's readings are ticks of a clock
  Python does not have, so a gap. The first iteration's previous-iteration readings
  are the start (0), False and 0: NI states no value for them.
- Right Data Node. Error that occurred ends the loop after the iteration, untimed,
  and is the Output Node's Error; Period is the next iteration's period (-1 leaves
  it).
- Output Node. Error is the incoming error, else the Right Data Node's. Its readings
  are those of the last iteration.
"""

from __future__ import annotations

import ast
import textwrap
from dataclasses import dataclass, field

from lvkit.conversion_gap import ConversionGap
from lvkit.graph.models import AnyGraphNode, LoopNode, PrimitiveNode, SequenceNode
from lvkit.graph.timed_structure import (
    stored_int,
    stored_text,
    timing_field_of,
    timing_source_kind,
)
from lvkit.models import (
    LVTypeKind,
    Terminal,
    TimingField,
    TimingSourceKind,
    XDataNodeRole,
)

from ..ast_utils import build_assign, parse_expr
from ..context import CodeGenContext
from ..error_flow import assigned_names, error_occurred, first_error
from ..error_flow import no_error_occurred as no_error
from ..fragment import CodeFragment
from ..type_default import type_default

F = TimingField

# Inputs of the Input and Right Data Nodes that are left out, wired or not.
_LEFT_OUT = frozenset({F.STRUCTURE_NAME, F.PRIORITY, F.ASSIGNED_CPU})
# The value each setting of the Input Node must hold for the code to be what the
# structure does: no offset, no deadline, no start, no timeout, Mode 2.
_REQUIRED = {F.OFFSET: 0, F.DEADLINE: -1, F.START: -1, F.TIMEOUT: -1, F.MODE: 2}
# Readings NI marks unavailable where there is no frame before: a one-frame Timed
# Loop has no previous frame, nor a Start (NI, Timed Loop: "Unavailable in
# single-frame Timed Loop"). They return the type's default.
_NO_FRAME_BEFORE_LOOP = frozenset(
    {
        F.EXPECTED_END_PREVIOUS_FRAME,
        F.ACTUAL_END_PREVIOUS_FRAME,
        F.FINISHED_LATE_PREVIOUS_FRAME,
        F.START,
        F.FRAME_DURATION,
    }
)
# The Left Data Node of a Timed Sequence's one frame has no previous frame either
# (NI, Timed Sequence: "Unavailable in first frame").
_NO_FRAME_BEFORE_SEQUENCE = _NO_FRAME_BEFORE_LOOP | {F.GLOBAL_END_TIME}
# The state a reading is computed from, each a variable of the generated loop.
_BEGAN = "began"
_BEGAN_NS = "began_ns"
_LAST_END = "last_end"
_LAST_EXPECTED_END = "last_expected_end"
_LAST_LATE = "last_late"
_LAST_DURATION = "last_duration"
_LAST_END_NS = "last_end_ns"
_ENDED = "ended"
_NOW = "now"
_NEXT_PERIOD = "next_period"
_ENDED_NS = "ended_ns"
_TIMING_START = "timing_start"
_ERROR = "loop_error"


@dataclass(frozen=True)
class Reading:
    """A timing reading: its Python expression (``{name}`` marks a variable of the
    loop) and the state variables it reads."""

    expr: str
    needs: frozenset[str]


def _ms(later: str, start: str = "{timing_start}") -> str:
    return f"round(({later} - {start}) * 1000)"


# What each reading is, in milliseconds since the loop began (a software clock's
# unit). Left Data Node readings are taken at the start of an iteration, so the
# "previous" ones are those of the iteration before; the Output Node's are those of
# the last iteration, which the same variables hold once it has ended.
_READINGS: dict[TimingField, Reading] = {
    F.ACTUAL_START_ITERATION: Reading(
        _ms("{began}"), frozenset({_BEGAN, _TIMING_START})
    ),
    F.ACTUAL_START_FRAME: Reading(_ms("{began}"), frozenset({_BEGAN, _TIMING_START})),
    F.EXPECTED_START_ITERATION: Reading(_ms("{due}"), frozenset({_TIMING_START})),
    F.EXPECTED_START_FRAME: Reading(_ms("{due}"), frozenset({_TIMING_START})),
    F.ACTUAL_END_PREVIOUS_ITERATION: Reading(
        _ms("{last_end}"), frozenset({_LAST_END, _TIMING_START})
    ),
    F.EXPECTED_END_PREVIOUS_ITERATION: Reading(
        _ms("{last_expected_end}"), frozenset({_LAST_EXPECTED_END, _TIMING_START})
    ),
    F.FINISHED_LATE_PREVIOUS_ITERATION: Reading("{last_late}", frozenset({_LAST_LATE})),
    F.ITERATION_DURATION: Reading(
        "round({last_duration} * 1000)", frozenset({_LAST_DURATION})
    ),
    F.GLOBAL_START_TIME: Reading("{began_ns}", frozenset({_BEGAN_NS})),
    F.GLOBAL_END_TIME: Reading("{last_end_ns}", frozenset({_LAST_END_NS})),
    F.DEADLINE: Reading("round({period} * 1000)", frozenset()),
    F.PERIOD: Reading("round({period} * 1000)", frozenset()),
    F.MODE: Reading("2", frozenset()),
    F.OFFSET: Reading("0", frozenset()),
    F.TIMEOUT: Reading("-1", frozenset()),
    F.WAKEUP_REASON: Reading("0", frozenset()),
}
# What the Output Node can return.
_OUTPUT_READINGS = _NO_FRAME_BEFORE_LOOP - {F.START} | frozenset(
    {
        F.ACTUAL_END_PREVIOUS_ITERATION,
        F.EXPECTED_END_PREVIOUS_ITERATION,
        F.FINISHED_LATE_PREVIOUS_ITERATION,
        F.ITERATION_DURATION,
        F.GLOBAL_END_TIME,
    }
)
# A Timed Sequence's one frame, read the same way: the structure begins at
# ``timing_start``, the frame at ``began`` and ends at ``ended``. With no deadline
# (Deadline -1, NI: "-1 indicates no deadline") the frame never finishes late.
_SEQUENCE_LEFT: dict[TimingField, Reading] = {
    F.ACTUAL_START_ITERATION: Reading(
        _ms("{began}"), frozenset({_BEGAN, _TIMING_START})
    ),
    F.ACTUAL_START_FRAME: Reading(_ms("{began}"), frozenset({_BEGAN, _TIMING_START})),
    F.EXPECTED_START_ITERATION: Reading("0", frozenset()),
    F.EXPECTED_START_FRAME: Reading("0", frozenset()),
    F.GLOBAL_START_TIME: Reading("{began_ns}", frozenset({_BEGAN_NS})),
    F.DEADLINE: Reading("-1", frozenset()),
    F.OFFSET: Reading("0", frozenset()),
    F.TIMEOUT: Reading("-1", frozenset()),
    F.WAKEUP_REASON: Reading("0", frozenset()),
}
_SEQUENCE_OUTPUT: dict[TimingField, Reading] = {
    F.ACTUAL_END_PREVIOUS_FRAME: Reading(
        _ms("{ended}"), frozenset({_ENDED, _TIMING_START})
    ),
    F.FINISHED_LATE_PREVIOUS_FRAME: Reading("False", frozenset()),
    F.FRAME_DURATION: Reading(
        "round(({ended} - {began}) * 1000)", frozenset({_ENDED, _BEGAN})
    ),
    F.ITERATION_DURATION: Reading(_ms("{ended}"), frozenset({_ENDED, _TIMING_START})),
    F.GLOBAL_END_TIME: Reading("{ended_ns}", frozenset({_ENDED_NS})),
}
# A reading that is a time in nanoseconds: a whole number, never a time stamp.
_NANOSECONDS = frozenset({F.GLOBAL_START_TIME, F.GLOBAL_END_TIME})


def _label(terminal: Terminal, field_: TimingField | None) -> str:
    if terminal.name:
        return terminal.name
    return field_.name.replace("_", " ").title() if field_ is not None else "an input"


@dataclass
class TimedPlan:
    """What a Timed Loop or Timed Sequence's four data nodes ask for."""

    structure: LoopNode | SequenceNode
    input: PrimitiveNode
    left: PrimitiveNode
    right: PrimitiveNode
    output: PrimitiveNode
    kind: TimingSourceKind | None
    # The expression the Input Node's Error holds ("None" when it is not wired).
    error_in: str
    # The period in milliseconds: a number, or the wire's expression.
    period_ms: str | None
    # Left Data Node and Output Node readings the code computes, by terminal.
    left_readings: dict[str, TimingField] = field(default_factory=dict)
    output_readings: dict[str, TimingField] = field(default_factory=dict)
    # Variables of the generated loop, allocated by ``_allocate``.
    names: dict[str, str] = field(default_factory=dict)
    # A Timed Sequence's code before and after its frame.
    sequence_start: list[ast.stmt] = field(default_factory=list)
    sequence_end: list[ast.stmt] = field(default_factory=list)

    @property
    def is_loop(self) -> bool:
        return isinstance(self.structure, LoopNode)

    @property
    def paced(self) -> bool:
        """Whether the loop waits out its period: a software clock's."""
        return self.is_loop and self.kind is TimingSourceKind.ONE_KHZ

    @property
    def right_error_terminal(self) -> Terminal | None:
        return next(
            (
                t
                for t in self.right.terminals
                if t.direction == "input" and timing_field_of(t) is F.ERROR
            ),
            None,
        )

    @property
    def right_period_terminal(self) -> Terminal | None:
        return next(
            (
                t
                for t in self.right.terminals
                if t.direction == "input" and timing_field_of(t) is F.PERIOD
            ),
            None,
        )

    def table(self, output: bool) -> dict[TimingField, Reading]:
        """The readings the Left Data Node (or the Output Node) can be computed
        from."""
        if self.is_loop:
            return _READINGS
        return _SEQUENCE_OUTPUT if output else _SEQUENCE_LEFT

    def unavailable(self, output: bool) -> frozenset[TimingField]:
        """The readings that return the type's default: there is no frame before."""
        if self.is_loop:
            return _NO_FRAME_BEFORE_LOOP
        return frozenset() if output else _NO_FRAME_BEFORE_SEQUENCE

    def needed_state(self) -> frozenset[str]:
        """The state variables the computed readings read, and the ones those read."""
        needs: set[str] = set()
        for output, readings in (
            (False, self.left_readings),
            (True, self.output_readings),
        ):
            table = self.table(output)
            for field_ in readings.values():
                if field_ in table and field_ not in self.unavailable(output):
                    needs |= table[field_].needs
        if _LAST_LATE in needs:
            needs.add(_LAST_EXPECTED_END)
        if _LAST_DURATION in needs:
            needs.add(_BEGAN)
        return frozenset(needs)


def _nodes(
    structure: LoopNode | SequenceNode, ctx: CodeGenContext
) -> tuple[PrimitiveNode, PrimitiveNode, PrimitiveNode, PrimitiveNode]:
    word = "Timed Loop" if isinstance(structure, LoopNode) else "Timed Sequence"
    parts = structure.timing
    if parts is None:
        raise ConversionGap(
            f"a {word} whose data nodes the file does not name", structure
        )
    if len(parts.frames) != 1:
        raise ConversionGap(
            f"a {word} with {len(parts.frames)} frames has no code generation: "
            "only a structure with one frame converts",
            structure,
        )
    found: list[AnyGraphNode | None] = [
        ctx.graph.get_graph_node(node_id) if ctx.graph is not None else None
        for node_id in (
            parts.config_node,
            parts.frames[0].left_node,
            parts.frames[0].right_node,
            parts.output_node,
        )
    ]
    nodes = [n for n in found if isinstance(n, PrimitiveNode)]
    if len(nodes) != 4:
        raise ConversionGap(f"a {word} whose data nodes are not all read", structure)
    return nodes[0], nodes[1], nodes[2], nodes[3]


def plan(structure: LoopNode | SequenceNode, ctx: CodeGenContext) -> TimedPlan:
    """Read the four data nodes of ``structure`` and check that everything they say
    has Python code, else raise the ``ConversionGap`` that names the first thing
    that has none."""
    input_node, left, right, output = _nodes(structure, ctx)
    is_loop = isinstance(structure, LoopNode)
    kind = timing_source_kind(input_node)
    if is_loop and kind is None:
        raise ConversionGap(
            "the Timed Loop's timing source is not known: its Input Node stores no "
            "Source Type of 1 (a software clock) or 8 (an FPGA clock)",
            input_node,
        )
    error_in = "None"
    period_ms: str | None = None
    for terminal in input_node.terminals:
        if terminal.direction != "input" or terminal.hidden:
            continue
        field_ = timing_field_of(terminal)
        wired = ctx.is_wired(terminal.id)
        if field_ is F.ERROR:
            error_in = ctx.wired_input(terminal.id, input_node) or "None"
        elif field_ is F.PERIOD and wired:
            if kind is None:
                raise ConversionGap(
                    "the Input Node's wired Period has no unit: its timing source "
                    "is not known",
                    input_node,
                )
            if kind is TimingSourceKind.ONE_KHZ:
                period_ms = ctx.wired_input(terminal.id, input_node)
        elif wired and field_ not in _LEFT_OUT | {F.PERIOD}:
            raise ConversionGap(
                f"the Input Node's wired {_label(terminal, field_)} has no code "
                "generation: only Error, Period, Structure Name, Priority and "
                "Processor are read",
                input_node,
            )
    for field_, required in _REQUIRED.items():
        stored = stored_int(input_node, field_)
        if stored is not None and stored != required:
            raise ConversionGap(
                f"the Input Node's {field_.name.replace('_', ' ').title()} is "
                f"{stored}: only {required} has code generation",
                input_node,
            )
    for field_ in (F.SECONDARY_SOURCE_TYPE, F.IO_SCAN_ENGINE_MODE):
        stored_other = (
            stored_text(input_node, field_)
            if field_ is F.SECONDARY_SOURCE_TYPE
            else stored_int(input_node, field_)
        )
        if stored_other not in (None, "", 0):
            raise ConversionGap(
                f"the Input Node's {field_.name.replace('_', ' ').title()} is "
                f"{stored_other}, which has no code generation",
                input_node,
            )
    if period_ms is None and is_loop and kind is TimingSourceKind.ONE_KHZ:
        stored_period = stored_int(input_node, F.PERIOD)
        if stored_period is None:
            raise ConversionGap("the Input Node stores no Period", input_node)
        period_ms = str(stored_period)
    result = TimedPlan(
        structure, input_node, left, right, output, kind, error_in, period_ms
    )
    _check_right(result, ctx)
    _read_outputs(result, ctx)
    return result


def _check_right(plan_: TimedPlan, ctx: CodeGenContext) -> None:
    for terminal in plan_.right.terminals:
        if terminal.direction != "input" or terminal.hidden:
            continue
        field_ = timing_field_of(terminal)
        if not ctx.is_wired(terminal.id) or field_ in _LEFT_OUT | {F.ERROR}:
            continue
        if field_ is F.PERIOD and plan_.kind is not None:
            continue
        raise ConversionGap(
            f"the Right Data Node's wired {_label(terminal, field_)} has no code "
            "generation: only Error, Period, Priority and Processor are read",
            plan_.right,
        )


def _role(node: PrimitiveNode, plan_: TimedPlan) -> str:
    """The name of ``node`` among the structure's data nodes, as a gap message
    writes it."""
    if node.id == plan_.output.id:
        return XDataNodeRole.OUTPUT.title
    if node.id == plan_.input.id:
        return XDataNodeRole.INPUT.title
    if node.id == plan_.left.id:
        return XDataNodeRole.LEFT_DATA.title
    return XDataNodeRole.RIGHT_DATA.title


def _reading_of(
    terminal: Terminal, node: PrimitiveNode, output: bool, plan_: TimedPlan
) -> TimingField | None:
    """The reading ``terminal`` of the Left Data Node or Output Node asks for, or
    the ``ConversionGap`` when the code cannot compute it; ``None`` for Error."""
    field_ = timing_field_of(terminal)
    if field_ is F.ERROR:
        return None
    label = _label(terminal, field_)
    where = f"the wired reading {label} of the {_role(node, plan_)}"
    if plan_.kind is TimingSourceKind.FPGA:
        raise ConversionGap(
            f"{where} has no code generation: the Input Node's timing source is an "
            "FPGA clock, whose readings count ticks of a clock Python does not have",
            node,
        )
    if plan_.kind is None:
        raise ConversionGap(
            f"{where} has no unit: the Input Node's timing source is not known",
            node,
        )
    if field_ is F.PRIORITY or field_ is F.ASSIGNED_CPU:
        if stored_int(plan_.input, field_) is None:
            raise ConversionGap(
                f"{where} has no value: the Input Node stores none", node
            )
        return field_
    table = plan_.table(output)
    allowed = _OUTPUT_READINGS if output and plan_.is_loop else None
    if (
        field_ is None
        or field_ not in table | dict.fromkeys(plan_.unavailable(output))
        or (allowed is not None and field_ not in allowed)
    ):
        word = "Timed Loop" if plan_.is_loop else "Timed Sequence"
        raise ConversionGap(
            f"{where} has no code generation in a {word} with one frame", node
        )
    lv_type = terminal.lv_type
    if (
        field_ in _NANOSECONDS
        and field_ not in plan_.unavailable(output)
        and (
            lv_type is None
            or lv_type.kind is not LVTypeKind.PRIMITIVE
            or (lv_type.underlying_type or "") == "Timestamp"
        )
    ):
        raise ConversionGap(
            f"{where} is a time stamp, which has no code generation", node
        )
    return field_


def _read_outputs(plan_: TimedPlan, ctx: CodeGenContext) -> None:
    """Find the wired readings of the Left Data Node and Output Node."""
    for node, readings, output in (
        (plan_.left, plan_.left_readings, False),
        (plan_.output, plan_.output_readings, True),
    ):
        for terminal in node.terminals:
            if terminal.direction != "output" or terminal.hidden:
                continue
            if not ctx.is_wired(terminal.id):
                continue
            field_ = _reading_of(terminal, node, output, plan_)
            if field_ is not None:
                readings[terminal.id] = field_


def _statements(source: str) -> list[ast.stmt]:
    return ast.parse(textwrap.dedent(source)).body


def _allocate(plan_: TimedPlan, ctx: CodeGenContext) -> dict[str, str]:
    """The names the generated loop's variables take."""
    base = {
        "period": "period",
        "due": "due",
        _TIMING_START: _TIMING_START,
        _BEGAN: _BEGAN,
        _BEGAN_NS: _BEGAN_NS,
        _LAST_END: _LAST_END,
        _LAST_EXPECTED_END: _LAST_EXPECTED_END,
        _LAST_LATE: _LAST_LATE,
        _LAST_DURATION: _LAST_DURATION,
        _LAST_END_NS: _LAST_END_NS,
        _ENDED: _ENDED,
        _NOW: _NOW,
        _NEXT_PERIOD: _NEXT_PERIOD,
        _ENDED_NS: _ENDED_NS,
        _ERROR: _ERROR,
    }
    return {
        key: ctx.make_output_var(name, plan_.structure.id) for key, name in base.items()
    }


def _expression(
    field_: TimingField,
    plan_: TimedPlan,
    output: bool,
    terminal: Terminal,
    ctx: CodeGenContext,
) -> str:
    if field_ is F.PRIORITY:
        return str(stored_int(plan_.input, F.PRIORITY))
    if field_ is F.ASSIGNED_CPU:
        return str(stored_int(plan_.input, F.ASSIGNED_CPU))
    if field_ in plan_.unavailable(output):
        return ast.unparse(type_default(ctx, terminal.lv_type))
    return plan_.table(output)[field_].expr.format(**plan_.names)


@dataclass
class LoopCode:
    """The statements a Timed Loop adds around a While Loop's."""

    before: list[ast.stmt] = field(default_factory=list)
    start_of_iteration: list[ast.stmt] = field(default_factory=list)
    end_of_iteration: list[ast.stmt] = field(default_factory=list)
    after_stop_test: list[ast.stmt] = field(default_factory=list)


def start_loop(
    plan_: TimedPlan, ctx: CodeGenContext, inner: CodeGenContext
) -> LoopCode:
    """What runs before the loop and at the start of each iteration; binds the
    Left Data Node's outputs in ``inner``."""
    code = LoopCode()
    names = plan_.names = _allocate(plan_, ctx)
    needed = plan_.needed_state()
    lines: list[str] = []
    if plan_.paced:
        ctx.add_import("import time")
        lines.append(f"{names['period']} = {plan_.period_ms} / 1000")
        lines.append(f"{names['due']} = time.monotonic()")
        if _TIMING_START in needed:
            lines.append(f"{names[_TIMING_START]} = {names['due']}")
        for state, initial in (
            (_LAST_END, names["due"]),
            (_LAST_EXPECTED_END, names["due"]),
            (_LAST_LATE, "False"),
            (_LAST_DURATION, "0.0"),
            (_LAST_END_NS, "0"),
        ):
            if state in needed:
                lines.append(f"{names[state]} = {initial}")
    if plan_.right_error_terminal is not None and ctx.is_wired(
        plan_.right_error_terminal.id
    ):
        lines.append(f"{names[_ERROR]} = None")
    code.before = _statements("\n".join(lines)) if lines else []
    prologue: list[str] = []
    if _BEGAN in needed:
        prologue.append(f"{names[_BEGAN]} = time.monotonic()")
    if _BEGAN_NS in needed:
        prologue.append(f"{names[_BEGAN_NS]} = time.time_ns()")
    for terminal in plan_.left.terminals:
        if terminal.direction != "output" or terminal.hidden:
            continue
        if terminal.id in plan_.left_readings:
            var = ctx.make_output_var(
                plan_.left_readings[terminal.id].name.lower(), plan_.left.id
            )
            reading = _expression(
                plan_.left_readings[terminal.id], plan_, False, terminal, ctx
            )
            prologue.append(f"{var} = {reading}")
            inner.bind(terminal.id, var)
        elif timing_field_of(terminal) is F.ERROR:
            inner.bind(terminal.id, plan_.error_in)
    code.start_of_iteration = _statements("\n".join(prologue)) if prologue else []
    return code


def start_sequence(plan_: TimedPlan, ctx: CodeGenContext) -> None:
    """Bind the Left Data Node's outputs before the frame is generated, and write
    what the frame's readings are taken from: the structure begins at
    ``timing_start``, the frame at ``began`` and ends at ``ended``."""
    plan_.names = _allocate(plan_, ctx)
    names = plan_.names
    needed = plan_.needed_state()
    before: list[str] = []
    after: list[str] = []
    if needed:
        ctx.add_import("import time")
    if _TIMING_START in needed:
        before.append(f"{names[_TIMING_START]} = time.monotonic()")
    if _BEGAN in needed:
        before.append(f"{names[_BEGAN]} = time.monotonic()")
    if _BEGAN_NS in needed:
        before.append(f"{names[_BEGAN_NS]} = time.time_ns()")
    if _ENDED in needed:
        after.append(f"{names[_ENDED]} = time.monotonic()")
    if _ENDED_NS in needed:
        after.append(f"{names[_ENDED_NS]} = time.time_ns()")
    plan_.sequence_start = _statements("\n".join(before)) if before else []
    plan_.sequence_end = _statements("\n".join(after)) if after else []
    for terminal in plan_.left.terminals:
        if terminal.direction != "output" or terminal.hidden:
            continue
        if terminal.id in plan_.left_readings:
            var = ctx.make_output_var(
                plan_.left_readings[terminal.id].name.lower(), plan_.left.id
            )
            reading = _expression(
                plan_.left_readings[terminal.id], plan_, False, terminal, ctx
            )
            plan_.sequence_start.extend(_statements(f"{var} = {reading}"))
            ctx.bind(terminal.id, var)
        elif timing_field_of(terminal) is F.ERROR:
            ctx.bind(terminal.id, plan_.error_in)


def end_loop(plan_: TimedPlan, code: LoopCode, inner: CodeGenContext) -> None:
    """What runs at the end of each iteration, once the body is generated."""
    names = plan_.names
    needed = plan_.needed_state()
    lines: list[str] = []
    if needed & {_LAST_END, _LAST_LATE, _LAST_DURATION}:
        lines.append(f"{names['ended']} = time.monotonic()")
        if _LAST_EXPECTED_END in needed:
            lines.append(
                f"{names[_LAST_EXPECTED_END]} = {names['due']} + {names['period']}"
            )
        if _LAST_LATE in needed:
            lines.append(
                f"{names[_LAST_LATE]} = {names['ended']} > {names[_LAST_EXPECTED_END]}"
            )
        if _LAST_DURATION in needed:
            lines.append(
                f"{names[_LAST_DURATION]} = {names['ended']} - {names[_BEGAN]}"
            )
        if _LAST_END_NS in needed:
            lines.append(f"{names[_LAST_END_NS]} = time.time_ns()")
        if _LAST_END in needed:
            lines.append(f"{names[_LAST_END]} = {names['ended']}")
    code.end_of_iteration = _statements("\n".join(lines)) if lines else []
    error = plan_.right_error_terminal
    if error is not None and inner.is_wired(error.id):
        value = inner.wired_input(error.id, plan_.right)
        code.end_of_iteration.extend(
            _statements(
                f"{names[_ERROR]} = {value}\n"
                f"if {error_occurred(names[_ERROR])}:\n    break\n"
            )
        )
    if plan_.paced:
        pace = [f"{names['due']} += {names['period']}"]
        period = plan_.right_period_terminal
        if period is not None and inner.is_wired(period.id):
            value = inner.wired_input(period.id, plan_.right)
            pace.append(
                f"{names[_NEXT_PERIOD]} = {value}\n"
                f"if {names[_NEXT_PERIOD]} != -1:\n"
                f"    {names['period']} = {names[_NEXT_PERIOD]} / 1000"
            )
        pace.append(
            f"{names[_NOW]} = time.monotonic()\n"
            f"if {names[_NOW]} > {names['due']}:\n"
            f"    {names['due']} += math.ceil(({names[_NOW]} - {names['due']}) / "
            f"{names['period']}) * {names['period']}\n"
            f"time.sleep({names['due']} - {names[_NOW]})"
        )
        inner.add_import("import math")
        code.after_stop_test = _statements("\n".join(pace))


def _output_statements(
    plan_: TimedPlan, ctx: CodeGenContext
) -> tuple[list[ast.stmt], dict[str, str], dict[str, Terminal]]:
    """What runs after the structure, inside the guard: the Output Node's readings
    and Error, with the variable each is bound to and the terminal of each."""
    statements: list[ast.stmt] = []
    bindings: dict[str, str] = {}
    terminals: dict[str, Terminal] = {}
    for terminal in plan_.output.terminals:
        if terminal.direction != "output" or terminal.hidden:
            continue
        if terminal.id in plan_.output_readings:
            var = ctx.make_output_var(
                plan_.output_readings[terminal.id].name.lower(), plan_.output.id
            )
            statements.append(
                build_assign(
                    var,
                    parse_expr(
                        _expression(
                            plan_.output_readings[terminal.id],
                            plan_,
                            True,
                            terminal,
                            ctx,
                        )
                    ),
                )
            )
            bindings[terminal.id] = var
            terminals[var] = terminal
        elif timing_field_of(terminal) is F.ERROR and ctx.is_wired(terminal.id):
            var = ctx.make_output_var("error_out", plan_.output.id)
            right = plan_.right_error_terminal
            own = "None"
            if right is not None and ctx.is_wired(right.id):
                own = (
                    plan_.names[_ERROR]
                    if plan_.is_loop
                    else ctx.wired_input(right.id, plan_.right) or "None"
                )
            value = (
                plan_.error_in if own == "None" else first_error(plan_.error_in, own)
            )
            statements.append(build_assign(var, parse_expr(value)))
            bindings[terminal.id] = var
            terminals[var] = terminal
    return statements, bindings, terminals


def finish(
    plan_: TimedPlan, fragment: CodeFragment, ctx: CodeGenContext
) -> CodeFragment:
    """``fragment``, the structure's code, with the Output Node's outputs after it
    and all of it run only when no error came in on the Input Node's Error; when an
    error did, every output takes its type's default and the Output Node's Error is
    the incoming error."""
    after, bindings, output_terminals = _output_statements(plan_, ctx)
    body = [
        *plan_.sequence_start,
        *fragment.statements,
        *plan_.sequence_end,
        *after,
    ]
    fragment.bindings.update(bindings)
    if plan_.error_in == "None":
        fragment.statements = body
        return fragment
    structure_terminals = {t.id: t for t in plan_.structure.terminals}
    defaults: dict[str, ast.stmt] = {}
    assigned = assigned_names(body)
    for terminal_id, value in list(fragment.bindings.items()):
        terminal = structure_terminals.get(terminal_id) or next(
            (t for t in output_terminals.values() if t.id == terminal_id), None
        )
        if terminal is None:
            continue
        expression = parse_expr(value)
        if not isinstance(expression, ast.Name | ast.Constant):
            var = ctx.make_output_var(terminal.name or "value", plan_.structure.id)
            body.append(build_assign(var, expression))
            fragment.bindings[terminal_id] = var
            value = var
            assigned.add(var)
        if value in assigned:
            error_out = timing_field_of(terminal) is F.ERROR
            defaults.setdefault(
                value,
                build_assign(
                    value,
                    parse_expr(plan_.error_in)
                    if error_out
                    else type_default(ctx, terminal.lv_type),
                ),
            )
    fragment.statements = [
        ast.If(
            test=parse_expr(no_error(plan_.error_in)),
            body=body,
            orelse=list(defaults.values()) or [ast.Pass()],
        )
    ]
    return fragment


def generate_data_node(node: PrimitiveNode, ctx: CodeGenContext) -> CodeFragment:
    """A data node: what its structure bound stays; any other output is ``None``
    (a structure that is a gap raises where it would run)."""
    bindings: dict[str, str] = {}
    graph = ctx.graph
    for terminal in node.terminals:
        if terminal.direction != "output":
            continue
        bound = graph.get_var_name(terminal.id) if graph is not None else None
        bindings[terminal.id] = bound or "None"
    return CodeFragment(statements=[], bindings=bindings)
