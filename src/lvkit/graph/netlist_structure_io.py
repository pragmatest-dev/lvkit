"""What flows through a structure's border, as netlist model entries.

A structure declares its terminals on lines of its own block (``ScopeTerminal``),
its output tunnels are driven per frame, and an Event Structure has a timeout and
a dynamic-terminal pair. This module builds those entries from the structure
node's terminals; the wire lookups it needs are handed in as ``StructureWires``
(the builder in ``netlist_build`` owns wire resolution).
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, replace

from ..models import Terminal, TunnelTerminal
from ..parser.constants import (
    TUNNEL_CLASS_CASE_SEL,
    TUNNEL_CLASS_EVENT_DYNAMIC,
    TUNNEL_CLASS_EVENT_TIMEOUT,
    TUNNEL_CLASS_INIT_FEEDBACK,
    TUNNEL_CLASS_LEFT_SR,
    TUNNEL_CLASS_LMAX,
    TUNNEL_CLASS_PARALLEL,
    TUNNEL_CLASS_RIGHT_SR,
    TUNNEL_CLASS_TIMING,
)
from .border_kind import BorderKind
from .core import uid_of
from .models import (
    AnyGraphNode,
    CaseStructureNode,
    DisableStructureNode,
    EventStructureNode,
    LoopNode,
    SequenceNode,
)
from .netlist_models import (
    DefaultValue,
    FrameOutputDrive,
    GammaCase,
    GammaMerge,
    NetlistFrame,
    NetRef,
    ScopeOutput,
    ScopeTerminal,
    StructureTerminal,
    TunnelType,
)
from .operations import frame_key

# The structures whose frames are all there is to them (no merge model of their own).
FRAME_ONLY_STRUCTURES: tuple[type, ...] = (
    SequenceNode,
    DisableStructureNode,
    EventStructureNode,
)


# Tunnel classes that are not plain input tunnels: a loop's shift register and
# count, a Feedback Node initializer, an Event Structure's timeout and dynamic
# pair, a Case structure's selector. A structure's ``in<K>`` numbering skips them.
NON_PLAIN_INPUT_TUNNELS = frozenset(
    {
        TUNNEL_CLASS_CASE_SEL,
        TUNNEL_CLASS_LEFT_SR,
        TUNNEL_CLASS_RIGHT_SR,
        TUNNEL_CLASS_LMAX,
        TUNNEL_CLASS_PARALLEL,
        TUNNEL_CLASS_INIT_FEEDBACK,
        TUNNEL_CLASS_EVENT_DYNAMIC,
        TUNNEL_CLASS_EVENT_TIMEOUT,
        TUNNEL_CLASS_TIMING,
    }
)


@dataclass(frozen=True)
class StructureWires:
    """The builder's wire lookups: the net feeding a terminal (``None`` when
    unwired), the same with the type default for an unwired one, and whether a
    terminal feeds anything."""

    wire: Callable[[str], NetRef | None]
    # (terminal id, inner face, outer face): the type default is the first of the
    # two faces that has a type.
    wire_or_default: Callable[
        [str | None, Terminal | None, Terminal | None], NetRef | DefaultValue
    ]
    has_reader: Callable[[str], bool]
    # The id of the node a wire into a terminal leaves, ``None`` when unwired.
    source_node: Callable[[str], str | None]


def tunnel_type_of(*faces: Terminal | None) -> TunnelType:
    """The type a tunnel is declared with: the first of its faces that has one."""
    face = next((f for f in faces if f is not None and f.lv_type is not None), None)
    if face is None:
        return TunnelType()
    return TunnelType(face.type_descriptor() or "?", face.lv_type)


def frame_output_tunnel_outers(node: AnyGraphNode) -> list[Terminal]:
    """Output-tunnel outer terminals of a Sequence / Disable / Event structure,
    in terminal order -- ``K`` of ``<kind>_<uid>.out<K>``. An Event Structure's
    dynamic pair is its own net, not an output tunnel."""
    return [
        t
        for t in node.terminals
        if isinstance(t, TunnelTerminal)
        and t.boundary == "outer"
        and t.direction == "output"
        and t.tunnel_type not in (TUNNEL_CLASS_EVENT_DYNAMIC, TUNNEL_CLASS_TIMING)
    ]


def _input_tunnel_outers(node: AnyGraphNode) -> list[TunnelTerminal]:
    """The structure's plain input tunnels (outer faces), in terminal order --
    ``K`` of ``<kind>_<uid>.in<K>`` counts ALL of them, read or not."""
    return [
        t
        for t in node.terminals
        if isinstance(t, TunnelTerminal)
        and t.boundary == "outer"
        and t.direction == "input"
        and t.tunnel_type not in NON_PLAIN_INPUT_TUNNELS
    ]


def inner_faces(node: AnyGraphNode, outer: Terminal) -> list[TunnelTerminal]:
    return [
        t
        for t in node.terminals
        if isinstance(t, TunnelTerminal)
        and t.boundary == "inner"
        and t.paired_id == outer.id
    ]


def _event_outers(
    node: EventStructureNode, tunnel_class: str, direction: str
) -> list[TunnelTerminal]:
    return [
        t
        for t in node.terminals
        if isinstance(t, TunnelTerminal)
        and t.tunnel_type == tunnel_class
        and t.boundary == "outer"
        and t.direction == direction
    ]


def output_tunnel_outers(node: AnyGraphNode) -> list[TunnelTerminal]:
    """The outer faces of a structure's output tunnels in terminal order: ``K`` of
    its ``out<K>``. A case has every output tunnel, a loop its ``lpTun`` ones (its
    shift registers are not tunnels), the frame-only structures theirs
    (``frame_output_tunnel_outers``)."""
    if isinstance(node, CaseStructureNode):
        return [
            t
            for t in node.terminals
            if isinstance(t, TunnelTerminal)
            and t.boundary == "outer"
            and t.direction == "output"
        ]
    if isinstance(node, LoopNode):
        return [
            t
            for t in node.terminals
            if isinstance(t, TunnelTerminal)
            and t.tunnel_type == "lpTun"
            and t.boundary == "outer"
            and t.direction == "output"
        ]
    return [
        t for t in frame_output_tunnel_outers(node) if isinstance(t, TunnelTerminal)
    ]


def input_tunnel_outers(node: AnyGraphNode) -> list[TunnelTerminal]:
    """A structure's plain input tunnels (outer faces), in terminal order: ``K`` of
    its ``in<K>``."""
    return _input_tunnel_outers(node)


def _declared_input(
    wires: StructureWires, outer: TunnelTerminal, faces: list[TunnelTerminal]
) -> NetRef | DefaultValue:
    """The wire into an input tunnel's outer face, the type default when unwired."""
    return wires.wire_or_default(outer.id, faces[0] if faces else None, outer)


def _flat_sequence_frame(
    node: AnyGraphNode, outer: TunnelTerminal, faces: list[TunnelTerminal], ordinal: int
) -> int | None:
    """The frame a Flat Sequence tunnel sits on: the frame position of its inner
    faces, which all share one. ``None`` for every other structure."""
    if not (isinstance(node, SequenceNode) and node.sequence_kind.drawn_flat):
        return None
    positions = {face.frame_position for face in faces}
    if len(positions) != 1 or None in positions:
        raise ValueError(
            f"Flat Sequence {node.id} tunnel {ordinal} ({outer.id}): inner faces "
            f"are on frames {sorted(map(str, positions))}, expected exactly one"
        )
    return positions.pop()


def build_tunnel_terminals(
    wires: StructureWires, node: AnyGraphNode
) -> list[ScopeTerminal]:
    """The input tunnels then the output tunnels of ``node``, each declared with its
    type, a loop tunnel with its mode (and an output one whether it is
    Conditional), a Flat Sequence tunnel with its frame."""
    uid = uid_of(node.id)
    is_loop = isinstance(node, LoopNode)
    terminals: list[ScopeTerminal] = []
    for k, outer in enumerate(_input_tunnel_outers(node)):
        faces = inner_faces(node, outer)
        terminals.append(
            ScopeTerminal(
                net=StructureTerminal(uid, BorderKind.STRUCTURE_INPUT, k),
                direction="in",
                declared=tunnel_type_of(outer, *faces),
                source=_declared_input(wires, outer, faces),
                mode=outer.mode if is_loop else None,
                frame=_flat_sequence_frame(node, outer, faces, k),
            )
        )
    for k, outer in enumerate(output_tunnel_outers(node)):
        faces = inner_faces(node, outer)
        kind = (
            _OUTPUT_BORDER_OF[type(node)]
            if type(node) in _OUTPUT_BORDER_OF
            else (BorderKind.FRAME_OUTPUT)
        )
        terminals.append(
            ScopeTerminal(
                net=StructureTerminal(uid, kind, k),
                direction="out",
                declared=tunnel_type_of(outer, *faces),
                mode=outer.mode if is_loop else None,
                conditional=outer.conditional if is_loop else False,
                frame=_flat_sequence_frame(node, outer, faces, k),
            )
        )
    return terminals


_OUTPUT_BORDER_OF: dict[type, BorderKind] = {
    CaseStructureNode: BorderKind.CASE_OUTPUT,
    LoopNode: BorderKind.LOOP_OUTPUT,
}

# What an Event Structure's timeout terminal holds when nothing is wired to it:
# -1, never time out (NI, Event Structure,
# docs-be.ni.com/api/bundle/labview-api-ref/page/structures/event-structure.html).
EVENT_TIMEOUT_DEFAULT = "-1"


def build_timing_terminal(node: LoopNode | SequenceNode) -> list[ScopeTerminal]:
    """The hidden timing terminal of a Timed Loop or Timed Sequence, declared with
    its type. The file wires it to the Input Node and its second face to the Output
    Node; the text writes no wire for either, as the reader joins them from the
    structure's ``TimedParts``."""
    if node.timing is None:
        return []
    return [
        ScopeTerminal(
            net=StructureTerminal(uid_of(node.id), BorderKind.TIMING, None),
            direction="in",
            declared=tunnel_type_of(outer, *inner_faces(node, outer)),
            hidden=True,
        )
        for outer in node.terminals
        if isinstance(outer, TunnelTerminal)
        and outer.tunnel_type == TUNNEL_CLASS_TIMING
        and outer.boundary == "outer"
        and outer.direction == "input"
    ]


def build_selector_terminal(
    wires: StructureWires, node: CaseStructureNode
) -> list[ScopeTerminal]:
    """A case's selector, declared with its type and the wire into it."""
    if not node.selector_terminal:
        return []
    face = next((t for t in node.terminals if t.id == node.selector_terminal), None)
    return [
        ScopeTerminal(
            net=StructureTerminal(uid_of(node.id), BorderKind.SELECTOR, None),
            direction="in",
            declared=tunnel_type_of(face),
            source=wires.wire_or_default(node.selector_terminal, face, None),
        )
    ]


def build_event_terminals(
    wires: StructureWires, node: EventStructureNode
) -> list[ScopeTerminal]:
    """An Event Structure's timeout and the left terminal of its dynamic pair, each
    declared with its type and the wire into it."""
    uid = uid_of(node.id)
    terminals: list[ScopeTerminal] = []
    for tunnel_class, kind in (
        (TUNNEL_CLASS_EVENT_TIMEOUT, BorderKind.EVENT_TIMEOUT),
        (TUNNEL_CLASS_EVENT_DYNAMIC, BorderKind.EVENT_DYNAMIC),
    ):
        for outer in _event_outers(node, tunnel_class, "input"):
            faces = inner_faces(node, outer)
            source = _declared_input(wires, outer, faces)
            if kind is BorderKind.EVENT_TIMEOUT and isinstance(source, DefaultValue):
                source = replace(source, value=EVENT_TIMEOUT_DEFAULT)
            terminals.append(
                ScopeTerminal(
                    net=StructureTerminal(uid, kind, None),
                    direction="in",
                    declared=tunnel_type_of(outer, *faces),
                    source=source,
                )
            )
    return terminals


def _frame_inner(node: AnyGraphNode, outer: Terminal, position: int) -> Terminal | None:
    """The inner face of ``outer`` in the frame at ``position``: a Disable
    structure's by the frame's :func:`frame_key`, a Sequence's and an Event
    Structure's by the frame position the file records."""
    if isinstance(node, DisableStructureNode):
        key = frame_key(node.frames[position], position)
        return next((t for t in inner_faces(node, outer) if t.frame == key), None)
    return next(
        (t for t in inner_faces(node, outer) if t.frame_position == position), None
    )


def build_frame_output_drives(
    wires: StructureWires, node: AnyGraphNode, frames: list[NetlistFrame]
) -> list[FrameOutputDrive]:
    """For each output tunnel of a Sequence, the value each frame that WIRES it
    passes out (no line for a frame that leaves it unwired: every frame runs)."""
    uid = uid_of(node.id)
    drives: list[FrameOutputDrive] = []
    for k, outer in enumerate(frame_output_tunnel_outers(node)):
        for i, frame in enumerate(frames):
            inner = _frame_inner(node, outer, i)
            value = wires.wire(inner.id) if inner is not None else None
            if value is not None:
                drives.append(
                    FrameOutputDrive(
                        net=StructureTerminal(uid, BorderKind.FRAME_OUTPUT, k),
                        frame=frame.value,
                        value=value,
                        position=i,
                    )
                )
    return drives


def build_gamma_outputs(
    wires: StructureWires, node: AnyGraphNode, frames: list[NetlistFrame]
) -> list[ScopeOutput]:
    """The output tunnels of a structure of which exactly one frame runs (an Event
    or Disable structure): each frame drives its tunnel like a case frame, and an
    unwired frame takes the type default. The text keys the frame that is the
    structure's default as ``default``."""
    uid = uid_of(node.id)
    outputs: list[ScopeOutput] = []
    for k, outer in enumerate(frame_output_tunnel_outers(node)):
        cases: list[GammaCase] = []
        for i, frame in enumerate(frames):
            inner = _frame_inner(node, outer, i)
            source = wires.wire_or_default(
                inner.id if inner is not None else None, inner, outer
            )
            cases.append(
                GammaCase(frame_key=frame.output_key, source=source, position=i)
            )
        outputs.append(
            GammaMerge(
                net=StructureTerminal(uid, BorderKind.FRAME_OUTPUT, k),
                selector=None,
                cases=cases,
            )
        )
    return outputs


def build_event_outputs(
    wires: StructureWires, node: EventStructureNode, frames: list[NetlistFrame]
) -> list[ScopeOutput]:
    """An Event Structure's output tunnels (see ``build_gamma_outputs``), then the
    frames that wire the inside right terminal of the dynamic pair, which
    replaces the value for what follows (an unwired frame passes the left value
    through)."""
    uid = uid_of(node.id)
    outputs = build_gamma_outputs(wires, node, frames)
    for outer in _event_outers(node, TUNNEL_CLASS_EVENT_DYNAMIC, "output"):
        for i, frame in enumerate(frames):
            inner = _frame_inner(node, outer, i)
            value = wires.wire(inner.id) if inner is not None else None
            if value is not None:
                outputs.append(
                    FrameOutputDrive(
                        net=StructureTerminal(uid, BorderKind.EVENT_DYNAMIC, None),
                        frame=frame.value,
                        value=value,
                        position=i,
                    )
                )
    return outputs
