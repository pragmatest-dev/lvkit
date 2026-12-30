"""Gaps: the parts of a VI that code generation cannot convert.

Every gap goes through one mechanism, wherever it is found. Generation records a
``Gap`` (VI, node, kind, reason) that the caller prints as a warning, and the
generated code raises ``NotImplementedError(<reason>)`` where the node would run,
with the node's outputs bound to ``None`` and the values wired to its inputs listed
by terminal name just before the ``raise``. Only ``ConversionGap`` errors take this
path; errors that mean the package cannot be written, or that lvkit itself is
wrong, stop generation.
"""

from __future__ import annotations

import ast
import dataclasses
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any

from lvkit.conversion_gap import ConversionGap
from lvkit.graph.core import InMemoryVIGraph
from lvkit.graph.models import (
    AnyGraphNode,
    InPlaceNode,
    LoopNode,
    SequenceNode,
    StructureNode,
)
from lvkit.models import Terminal, TunnelTerminal
from lvkit.parser.constants import TUNNEL_CLASS_TIMING
from lvkit.parser.node_types import get_display_name
from lvkit.primitive_resolver import PrimitiveResolutionNeeded, TerminalResolutionNeeded
from lvkit.run_report import UNSUPPORTED_NODE, Problem, ProblemKind, ProblemStage
from lvkit.vilib_resolver import CatalogPaneMismatch, VILibResolutionNeeded

from .ast_utils import build_assign, parse_expr, to_var_name
from .errors import MissingVIError, UnknownDefault
from .fragment import CodeFragment
from .module_declarations import ModuleDeclarations

if TYPE_CHECKING:
    from .context import CodeGenContext

# The kinds `lvkit unresolved` lists. A gap fits the first four by what it is;
# every other node gap is an "unsupported_node", and a gap in no node at all (a
# class whose parent is not loaded, a constant with no value to write) is an
# "unsupported_vi". A call of a VI that was not found is a "missing_vi", and an
# unwired input the function's code uses, whose default the catalog does not
# know, is an "unknown_default".
UNKNOWN_PRIMITIVE = "unknown_primitive"
PLACEHOLDER_PRIMITIVE = "placeholder_primitive"
UNMAPPED_VILIB = "unmapped_vilib"
TERMINAL_MAPPING = "terminal_mapping"
UNKNOWN_DEFAULT = "unknown_default"
UNSUPPORTED_VI = "unsupported_vi"
MISSING_VI = "missing_vi"
# A front-panel control the generated panel (``generate --panel``) has no widget
# for.
UNSUPPORTED_CONTROL = "unsupported_control"
# A control property (Visible, Disabled, Maximum, ...) the VI sets or reads, or the
# file stores the control in, that the generated panel's widget for the control
# cannot show.
UNSUPPORTED_CONTROL_PROPERTY = "unsupported_control_property"


@dataclass(frozen=True)
class Gap:
    """One thing in a VI that code generation cannot convert."""

    vi: str
    node_id: str | None
    node_name: str | None
    kind: str
    # What the gap is about: a primResID, a node kind, a VI name.
    identifier: str
    name: str
    reason: str
    # The full diagnostic the error carries.
    detail: str
    # The file name of the VI the message names (``InMemoryVIGraph.vi_file_name``);
    # the file name of ``vi`` when empty.
    vi_name: str = ""

    def diagnostic(self) -> list[str]:
        """The lines of the error's own diagnostic that say more than the reason
        (the primitive's connector pane, the fix to make)."""
        if not self.detail or " ".join(self.detail.split()) == self.reason:
            return []
        return [
            line
            for line in self.detail.splitlines()
            if line.strip() and not line.strip().startswith("In VI:")
        ]

    @property
    def message(self) -> str:
        """What the generated ``NotImplementedError`` says: the reason, then the
        kind, VI and node, then the diagnostic the error carries (the primitive's
        connector pane, the paths tried), enough to finish the conversion without
        running lvkit again."""
        shown = self.vi_name or Path(self.vi).name
        lines = [self.reason, f"gap kind: {self.kind}", f"VI: {shown}"]
        if self.node_name:
            lines.append(f"node: {self.node_name}")
        lines.extend(self.diagnostic())
        return "\n".join(lines)


def gap_problem(gap: Gap, graph: InMemoryVIGraph) -> Problem:
    """The problem a gap is on its VI's node: the VI as the user sees it, the
    node, the reason and the gap's diagnostic."""
    vi = graph.key_label(gap.vi)
    return Problem(
        vi=vi,
        key=gap.vi,
        stage=ProblemStage.GENERATE,
        kind=ProblemKind.GAP,
        reason=gap.reason,
        node=gap.node_name,
        detail=tuple(gap.diagnostic()),
        code=gap.kind,
    )


class GapLog(list[Gap]):
    """The gaps of a VI, in the order found. In a fail-fast run, recording a gap is
    where the run ends: the gap is put on its VI's node right after it is added,
    and the run stops there."""

    def __init__(self, graph: InMemoryVIGraph | None = None) -> None:
        super().__init__()
        self.graph = graph

    def append(self, gap: Gap) -> None:
        super().append(gap)
        settings = self.graph.run_settings if self.graph is not None else None
        if (
            self.graph is not None
            and settings is not None
            and settings.fail_fast
            and settings.gaps_are_problems
        ):
            self.graph.record_problem(gap.vi, gap_problem(gap, self.graph))


def gap_of(
    exc: ConversionGap,
    vi: str,
    node: AnyGraphNode | None,
    label: str | None = None,
    graph: InMemoryVIGraph | None = None,
) -> Gap:
    """The record of ``exc``, raised while generating ``node`` of ``vi``; ``label``
    names what the gap is in when it is in no node (a constant). ``graph`` names
    ``vi`` in the message when it is a saved copy."""
    node = node or exc.node
    node_name = node.display_name if node is not None else label or exc.node_name
    reason = exc.summary()
    kind, identifier, name = UNSUPPORTED_VI, vi, reason
    if isinstance(exc, PrimitiveResolutionNeeded):
        if exc.node_kind:
            kind, identifier = UNSUPPORTED_NODE, exc.node_kind
            name = exc.subject
        else:
            kind = PLACEHOLDER_PRIMITIVE if exc.placeholder else UNKNOWN_PRIMITIVE
            identifier, name = exc.prim_id, exc.prim_name or "unknown"
    elif isinstance(exc, VILibResolutionNeeded):
        kind, identifier, name = UNMAPPED_VILIB, exc.vi_name, exc.vi_name
    elif isinstance(exc, CatalogPaneMismatch):
        kind, identifier, name = TERMINAL_MAPPING, exc.vi_name, exc.vi_name
    elif isinstance(exc, MissingVIError):
        # A missing VI is named by its path (``<vilib>/...`` or project
        # relative): two files of one name at two paths are two missing VIs.
        kind, identifier, name = MISSING_VI, exc.recorded_path or exc.name, exc.name
    elif isinstance(exc, TerminalResolutionNeeded):
        kind, identifier, name = TERMINAL_MAPPING, exc.prim_name, exc.prim_name
    elif isinstance(exc, UnknownDefault):
        kind, identifier, name = UNKNOWN_DEFAULT, exc.function, exc.terminal
    elif node is not None:
        kind = UNSUPPORTED_NODE
        identifier = (
            get_display_name(
                node.node_type, graph.primitive_catalog if graph else None
            )
            if node.node_type
            else "node"
        )
    return Gap(
        vi=vi,
        node_id=node.id if node is not None else None,
        node_name=node_name,
        kind=kind,
        identifier=identifier,
        name=name,
        reason=reason,
        detail=str(exc),
        vi_name=graph.vi_file_name(vi) if graph is not None else "",
    )


def raise_statement(reason: str) -> ast.stmt:
    """``raise NotImplementedError(reason)``."""
    return ast.Raise(
        exc=ast.Call(
            func=ast.Name(id="NotImplementedError", ctx=ast.Load()),
            args=[ast.Constant(value=reason)],
            keywords=[],
        ),
        cause=None,
    )


def is_gap_raise(stmt: ast.stmt) -> bool:
    """Whether ``stmt`` is a ``raise NotImplementedError(...)``: the raise a gap
    writes. The code after it is kept, for the developer who replaces the raise."""
    return (
        isinstance(stmt, ast.Raise)
        and isinstance(stmt.exc, ast.Call)
        and isinstance(stmt.exc.func, ast.Name)
        and stmt.exc.func.id == "NotImplementedError"
    )


def _outputs(node: AnyGraphNode) -> list[Terminal]:
    """The terminals other nodes read from ``node``: its outputs, and for a
    structure the outer side of its output tunnels (its other terminals belong to
    its diagram) and, for an In Place Element Structure, the output ports its data
    comes back out on."""
    if isinstance(node, StructureNode):
        return [
            term
            for term in node.terminals
            if term.direction == "output"
            and (
                term.boundary == "outer"
                if isinstance(term, TunnelTerminal)
                else isinstance(node, InPlaceNode)
            )
        ]
    return [term for term in node.terminals if term.direction == "output"]


def _inputs(node: AnyGraphNode, ctx: CodeGenContext) -> list[Terminal]:
    """The terminals other nodes feed on ``node``, in terminal order: its inputs,
    without a structure's inner side, which is fed from its own diagram: the inside
    of a tunnel, and a loop's or a sequence's plain terminals (the stop terminal, a
    sequence local). A Timed Loop's or Timed Sequence's Input Node is part of the
    structure: its inputs come first, and the timing link between the two is not
    listed."""
    inputs = sorted(
        (
            term
            for term in node.terminals
            if term.direction == "input"
            and not term.hidden
            and (
                term.boundary == "outer"
                and term.tunnel_type != TUNNEL_CLASS_TIMING
                if isinstance(term, TunnelTerminal)
                else not isinstance(node, LoopNode | SequenceNode)
            )
        ),
        key=lambda term: term.index,
    )
    timing = node.timing if isinstance(node, LoopNode | SequenceNode) else None
    if timing is None or timing.config_node is None or ctx.graph is None:
        return inputs
    input_node = ctx.graph.get_graph_node(timing.config_node)
    return inputs if input_node is None else [*_inputs(input_node, ctx), *inputs]


WiredValues = list[tuple[Terminal, str]]


def wired_values(node: AnyGraphNode, ctx: CodeGenContext) -> WiredValues:
    """Each wired input of ``node`` with the expression that feeds it. Read before
    the node's generator runs: a generator may name its own terminals after
    variables it then takes back. A wire that has no Python value (from a node in a
    cycle, or from a terminal its VI does not have) is left out, where
    ``ctx.wired_input`` would stop generation: the gap's reason says what is
    broken."""
    return [
        (term, value)
        for term in _inputs(node, ctx)
        if ctx.is_wired(term.id)
        and (value := ctx.resolve(term.id, allow_none=True)) is not None
    ]


def _wired_values_statement(wired: WiredValues) -> ast.stmt:
    """``{'reference': vi_refnum, 'error in (no error)': error_in}``: each value by
    its terminal's name, else ``input index=N`` as the reason names it (the index is
    also added to a name two terminals share)."""
    names = [term.name or term.display_name for term, _ in wired]
    labels = [
        f"input index={term.index}"
        if not name
        else f"{name} (index={term.index})"
        if names.count(name) > 1
        else name
        for (term, _), name in zip(wired, names, strict=True)
    ]
    values = ast.Dict(
        keys=[ast.Constant(value=label) for label in labels],
        values=[parse_expr(value) for _, value in wired],
    )
    return ast.Expr(value=values)


def gap_fragment(
    node: AnyGraphNode, ctx: CodeGenContext, reason: str, wired: WiredValues
) -> CodeFragment:
    """What a gap node generates: its outputs bound to ``None``, the values wired
    to its inputs (``wired``), then the ``raise``."""
    statements: list[ast.stmt] = []
    bindings: dict[str, str] = {}
    for term in _outputs(node):
        name = (
            ctx.output_tunnel_var_name(term.id, node.id)
            if isinstance(term, TunnelTerminal)
            else None
        )
        var = ctx.make_output_var(
            to_var_name(name or term.name or f"out_{term.index}"),
            node.id,
            terminal_id=term.id,
        )
        ctx.bind(term.id, var)
        bindings[term.id] = var
        statements.append(build_assign(var, ast.Constant(value=None)))
    if wired:
        statements.append(_wired_values_statement(wired))
    statements.append(raise_statement(reason))
    return CodeFragment(statements=statements, bindings=bindings)


class ModuleState:
    """Every store a generator adds to as it writes a module (imports, helper
    functions, ``ctypes`` declarations, data files, the gap list), copied so
    the additions of a generator that fails can be taken back."""

    def __init__(self, ctx: CodeGenContext) -> None:
        self._ctx = ctx
        self._saved: dict[str, Any] = {}
        for field in dataclasses.fields(ctx):
            value = getattr(ctx, field.name)
            if isinstance(value, ModuleDeclarations):
                self._saved[field.name] = value.snapshot()
            elif isinstance(value, (set, dict, list)):
                self._saved[field.name] = (
                    set(value)
                    if isinstance(value, set)
                    else dict(value)
                    if isinstance(value, dict)
                    else list(value)
                )

    def restore(self) -> None:
        """Put every store back to what it held when this state was taken."""
        for name, saved in self._saved.items():
            current = getattr(self._ctx, name)
            if isinstance(current, ModuleDeclarations):
                current.restore(saved)
            elif isinstance(current, set):
                current.clear()
                current.update(saved)
            elif isinstance(current, dict):
                current.clear()
                current.update(saved)
            else:
                current[:] = saved


def _wired_terminals(node: AnyGraphNode, ctx: CodeGenContext) -> list[str]:
    """The wired terminals of a call, as ``input index=0 type=NumInt32``."""
    return [
        f"{t.direction} index={t.index} type="
        f"{(t.lv_type.underlying_type or t.lv_type.kind.value) if t.lv_type else '?'}"
        for t in node.terminals
        if ctx.is_wired(t.id)
    ]


class GapGuard:
    """The outcome of ``catch_gap``: the fragment of the gap, when one occurred."""

    def __init__(self) -> None:
        self.fragment: CodeFragment | None = None


@contextmanager
def catch_gap(node: AnyGraphNode, ctx: CodeGenContext) -> Iterator[GapGuard]:
    """Run a generator of ``node``; when it fails with a ``ConversionGap``, take
    back what it added to the module, record the gap, and leave in
    ``guard.fragment`` the code that raises where the node would run."""
    guard = GapGuard()
    state = ModuleState(ctx)
    wired = wired_values(node, ctx)
    try:
        yield guard
    except ConversionGap as exc:
        state.restore()
        if isinstance(exc, MissingVIError):
            exc.call_terminals = _wired_terminals(node, ctx)
        gap = gap_of(exc, ctx.vi_name or "", node, graph=ctx.graph)
        ctx.gaps.append(gap)
        guard.fragment = gap_fragment(node, ctx, gap.message, wired)


class EntryGuard:
    """The outcome of ``catch_entry_gap``."""

    def __init__(self) -> None:
        self.failed = False


@contextmanager
def catch_entry_gap(ctx: CodeGenContext, label: str | None) -> Iterator[EntryGuard]:
    """Run code that makes a value the function evaluates when it is entered (a
    constant). When it fails with a ``ConversionGap``, take back what it added to
    the module, record the gap, and add the ``raise`` to the start of the
    function: the value is evaluated there."""
    guard = EntryGuard()
    state = ModuleState(ctx)
    try:
        yield guard
    except ConversionGap as exc:
        state.restore()
        gap = gap_of(exc, ctx.vi_name or "", None, label, ctx.graph)
        ctx.gaps.append(gap)
        ctx.entry_raises.append(raise_statement(gap.message))
        guard.failed = True


def vi_body(
    ctx: CodeGenContext, vi_name: str, build: Callable[[], list[ast.stmt]]
) -> list[ast.stmt]:
    """The statements ``build`` makes for the function of VI ``vi_name``. A gap
    that belongs to no node makes the whole body raise, after the raises of what
    the function evaluates when it is entered."""
    state = ModuleState(ctx)
    try:
        return build()
    except ConversionGap as exc:
        state.restore()
        gap = gap_of(exc, vi_name, None, graph=ctx.graph)
        ctx.gaps.append(gap)
        return [*ctx.entry_raises, raise_statement(gap.message)]
