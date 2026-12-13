"""Graph builders for STRUCTURE nodes (loop / case / sequence / IPES).

Each handler takes a parsed structure node + the shared GraphBuildContext and
returns the typed graph StructureNode — the body is lifted verbatim from the
old _add_vi_to_graph if/elif chain (so output is byte-identical). The shared
post-dispatch in construction.py (nMux enrichment, g.add_node) is unchanged.
"""

from __future__ import annotations

import logging
from abc import ABC, abstractmethod

from lvkit.models import (
    CaseFrame,
    DisableStructureKind,
    EventFrame,
    FrameEvent,
    LoopKind,
    SequenceFrame,
    SequenceKind,
    Terminal,
    TerminalDirection,
)
from lvkit.parser.models import ParsedFlatSequenceStructure, ParsedNode

from ..event_registration import (
    dynamic_terminal_type,
    registration_rows,
    with_dynamic_names,
)
from ..models import (
    CaseStructureNode,
    DisableStructureNode,
    EventStructureNode,
    InPlaceNode,
    LoopNode,
    SequenceLocalLink,
    SequenceNode,
    StructureNode,
    WireEnd,
)
from .context import GraphBuildContext

logger = logging.getLogger(__name__)


def _first_frame_bg_color(frames: list) -> str | None:
    """The one representative ``bg_color`` for a multi-frame structure
    (case/disable/sequence/event) -- its FIRST frame's, since the common
    ``StructureNode.bg_color`` the body draws from is a single value, drawn
    once, before any frame's own content (see that field's own docstring)."""
    return frames[0].bg_color if frames else None


class StructureBuildHandler(ABC):
    """Builds one kind of structure graph node from a parsed node + context."""

    node_types: tuple[str, ...]

    @abstractmethod
    def build(
        self,
        node: ParsedNode,
        node_name: str | None,
        q_node_uid: str,
        ctx: GraphBuildContext,
    ) -> StructureNode: ...


class LoopBuildHandler(StructureBuildHandler):
    node_types = (LoopKind.WHILE, LoopKind.FOR, LoopKind.TIMED)

    def build(self, node, node_name, q_node_uid, ctx):
        loop_struct = ctx.loop_by_uid.get(node.uid)
        stop_cond: str | None = None
        stop_cond_inverted = False
        iteration: str | None = None
        parallel = False
        parallel_static_workers: int | None = None
        hidden_border_terminals: frozenset[str] = frozenset()
        bg_color: str | None = None
        timing = None

        parser_tunnels: list = []
        if loop_struct:
            parser_tunnels = loop_struct.tunnels
            if loop_struct.timing is not None:
                timing = loop_struct.timing.map_ids(ctx.qid)
            if loop_struct.stop_condition_terminal_uid:
                stop_cond = ctx.qid(loop_struct.stop_condition_terminal_uid)
            if loop_struct.iteration_terminal_uid:
                iteration = ctx.qid(loop_struct.iteration_terminal_uid)
            stop_cond_inverted = loop_struct.stop_condition_inverted
            parallel = loop_struct.parallel
            parallel_static_workers = loop_struct.parallel_static_workers
            hidden_border_terminals = loop_struct.hidden_border_terminals
            bg_color = loop_struct.bg_color

        structure_terminals = ctx.build_structure_terminals(
            parser_tunnels,
            q_node_uid,
        )
        return LoopNode(
            id=q_node_uid,
            vi_path=ctx.vi_name,
            name=node_name,
            label=node.label,
            label_visible=node.label_visible,
            caption=node.caption,
            node_type=node.node_type,
            terminals=structure_terminals,
            loop_type=LoopKind(node.node_type),
            timing=timing,
            stop_condition_terminal=stop_cond,
            iteration_terminal=iteration,
            stop_condition_inverted=stop_cond_inverted,
            parallel=parallel,
            parallel_static_workers=parallel_static_workers,
            hidden_border_terminals=hidden_border_terminals,
            bg_color=bg_color,
        )


class CaseBuildHandler(StructureBuildHandler):
    node_types = ("caseStruct", "select")

    def build(self, node, node_name, q_node_uid, ctx):
        case_struct = ctx.case_by_uid.get(node.uid)
        case_frames: list[CaseFrame] = []
        selector_term: str | None = None

        parser_tunnels: list = []
        if case_struct:
            parser_tunnels = case_struct.tunnels
            if case_struct.selector_terminal_uid:
                selector_term = ctx.qid(case_struct.selector_terminal_uid)
            case_frames = list(case_struct.frames)

        structure_terminals = ctx.build_structure_terminals(
            parser_tunnels,
            q_node_uid,
            case_frames=case_frames,
        )

        # Mark the selector terminal (see _add_vi_to_graph history).
        sel_uid = case_struct.selector_terminal_uid if case_struct else None
        if selector_term and sel_uid:
            existing = next(
                (t for t in structure_terminals if t.id == selector_term),
                None,
            )
            if existing:
                existing.name = "selector"
                sel_index = existing.index
            else:
                sel_ti = ctx.bd.terminal_info.get(sel_uid)
                sel_index = sel_ti.index if sel_ti else 0
                structure_terminals.append(
                    Terminal(
                        id=selector_term,
                        index=sel_index,
                        direction=TerminalDirection.INPUT,
                        name="selector",
                    )
                )
            if sel_uid not in ctx.term_lookup:
                ctx.term_lookup[sel_uid] = WireEnd(
                    terminal_id=selector_term,
                    node_id=q_node_uid,
                    index=sel_index,
                    name="selector",
                )

        return CaseStructureNode(
            id=q_node_uid,
            vi_path=ctx.vi_name,
            name=node_name,
            label=node.label,
            label_visible=node.label_visible,
            caption=node.caption,
            node_type=node.node_type,
            terminals=structure_terminals,
            frames=case_frames,
            selector_terminal=selector_term,
            displayed_frame=(case_struct.displayed_frame if case_struct else None),
            case_insensitive=(case_struct.case_insensitive if case_struct else False),
            bg_color=_first_frame_bg_color(case_frames),
        )


def _with_source_terminals(
    frame: EventFrame, ctx: GraphBuildContext
) -> list[FrameEvent]:
    """The events of ``frame``, each with the front-panel terminal of its
    source control."""
    return [
        event.model_copy(
            update={
                "source_terminal_id": ctx.front_panel_terminal_id(event.source_ddo_uid)
            }
        )
        for event in frame.events
    ]


class EventBuildHandler(StructureBuildHandler):
    """Builds an Event Structure — same frame-tunnel wiring as
    CaseBuildHandler (border tunnels use the identical per-frame ``selTun``-
    style shape — see parser/nodes/event.py), but no selector terminal: the
    active frame is chosen at runtime by whichever event fires, not a wire.
    """

    node_types = ("eventStruct",)

    def build(self, node, node_name, q_node_uid, ctx):
        event_struct = ctx.event_by_uid.get(node.uid)
        event_frames: list[EventFrame] = []
        displayed_frame: int | None = None

        parser_tunnels: list = []
        if event_struct:
            parser_tunnels = event_struct.tunnels
            event_frames = [
                frame.model_copy(update={"events": _with_source_terminals(frame, ctx)})
                for frame in event_struct.frames
            ]
            displayed_frame = event_struct.displayed_frame

        structure_terminals = ctx.build_structure_terminals(
            parser_tunnels,
            q_node_uid,
        )
        rows = registration_rows(dynamic_terminal_type(structure_terminals))
        event_frames = [
            with_dynamic_names(frame, frame.events, rows, displayed_frame)
            for frame in event_frames
        ]

        filter_node_uids = frozenset(
            ctx.qid(u) for u in (event_struct.filter_node_uids if event_struct else ())
        )

        return EventStructureNode(
            id=q_node_uid,
            vi_path=ctx.vi_name,
            name=node_name,
            label=node.label,
            label_visible=node.label_visible,
            caption=node.caption,
            node_type=node.node_type,
            terminals=structure_terminals,
            frames=event_frames,
            displayed_frame=displayed_frame,
            filter_node_uids=filter_node_uids,
            bg_color=_first_frame_bg_color(event_frames),
        )


def _join_sequence_locals(
    flat_seq: ParsedFlatSequenceStructure,
    q_node_uid: str,
    ctx: GraphBuildContext,
) -> list[SequenceLocalLink]:
    """Join each sequence local's write terminal to its read terminals with an
    internal edge on the structure (the way a tunnel's outer and inner sides
    are joined), so a reader resolves to the writer's source.

    The write is the frame terminal a wire drives; a read is one that drives a
    wire. NI defines a local as written in one frame and read only in later
    frames. A local wired any other way is kept as ``unreadable`` with the
    reason and gets no join, so the VI still loads."""
    sinks = {w.to_term for w in ctx.bd.wires}
    sources = {w.from_term for w in ctx.bd.wires}
    links: list[SequenceLocalLink] = []
    for local in flat_seq.sequence_locals:
        writes: list[tuple[int, str]] = []
        reads: list[tuple[int, str]] = []
        off_boundary: list[int] = []
        for frame_index, term_uid in enumerate(local.frame_terminal_uids):
            if term_uid not in sinks and term_uid not in sources:
                continue
            if term_uid not in ctx.term_lookup:
                off_boundary.append(frame_index)
                continue
            (writes if term_uid in sinks else reads).append((frame_index, term_uid))
        wired_frames = sorted([f for f, _ in writes + reads] + off_boundary)
        reason: str | None = None
        if off_boundary:
            reason = (
                f"wired terminal in frame(s) {off_boundary} is not on the "
                "structure's frame boundary"
            )
        elif len(writes) > 1:
            reason = (
                f"written in frames {[f for f, _ in writes]}; a sequence "
                "local has exactly one write"
            )
        elif reads and not writes:
            reason = f"read in frames {[f for f, _ in reads]} but never written"
        elif writes:
            early = [f for f, _ in reads if f <= writes[0][0]]
            if early:
                reason = (
                    f"written in frame {writes[0][0]} but read in frame(s) "
                    f"{early}; a read must come in a later frame"
                )
        link = SequenceLocalLink(
            frame_terminals=[ctx.qid(uid) for uid in local.frame_terminal_uids],
            write_terminal=(
                ctx.term_lookup[writes[0][1]].terminal_id
                if len(writes) == 1 and not off_boundary
                else None
            ),
            write_frame=writes[0][0] if len(writes) == 1 else None,
            read_terminals=[
                ctx.term_lookup[u].terminal_id for _, u in reads if u in ctx.term_lookup
            ],
            unreadable=reason,
            unreadable_frame=wired_frames[0] if reason else None,
        )
        links.append(link)
        if reason is None and link.write_terminal is not None:
            write_end = ctx.term_lookup[writes[0][1]]
            for _, read_uid in reads:
                ctx.graph.add_edge(
                    q_node_uid,
                    q_node_uid,
                    source=write_end,
                    dest=ctx.term_lookup[read_uid],
                    vi=ctx.vi_name,
                )
    return links


class SequenceBuildHandler(StructureBuildHandler):
    node_types = ("flatSequence", "seq", "sequence", "timeSequence")

    def build(self, node, node_name, q_node_uid, ctx):
        flat_seq = ctx.flatseq_by_uid.get(node.uid)
        seq_frames: list[SequenceFrame] = []

        parser_tunnels: list = []
        if flat_seq:
            parser_tunnels = flat_seq.tunnels
            seq_frames = list(flat_seq.frames)

        structure_terminals = ctx.build_structure_terminals(
            parser_tunnels,
            q_node_uid,
        )
        return SequenceNode(
            id=q_node_uid,
            vi_path=ctx.vi_name,
            name=node_name,
            label=node.label,
            label_visible=node.label_visible,
            caption=node.caption,
            node_type=node.node_type,
            terminals=structure_terminals,
            frames=seq_frames,
            sequence_locals=(
                _join_sequence_locals(flat_seq, q_node_uid, ctx) if flat_seq else []
            ),
            displayed_frame=(flat_seq.displayed_frame if flat_seq else None),
            sequence_kind=(flat_seq.kind if flat_seq else SequenceKind.FLAT),
            timing=(
                flat_seq.timing.map_ids(ctx.qid)
                if flat_seq and flat_seq.timing is not None
                else None
            ),
            bg_color=_first_frame_bg_color(seq_frames),
        )


class InPlaceBuildHandler(StructureBuildHandler):
    node_types = ("decomposeRecomposeStructure",)

    def build(self, node, node_name, q_node_uid, ctx):
        decompose_struct = ctx.decompose_by_uid.get(node.uid)
        if not decompose_struct:
            logger.warning(
                "VI %s: IPES %s not in parser structures — no tunnels extracted",
                ctx.vi_name,
                node.uid,
            )
        parser_tunnels = decompose_struct.tunnels if decompose_struct else []
        structure_terminals = ctx.build_structure_terminals(
            parser_tunnels,
            q_node_uid,
        )
        # Non-tunnel IPES data I/O terminals (decomposeClusterDCO) — not in
        # parser_tunnels but needed so codegen resolves the data variable.
        already_captured = {t.id for t in structure_terminals}
        for t_uid, t_info in ctx.bd.terminal_info.items():
            if t_info.parent_uid != node.uid:
                continue
            q_t_uid = ctx.qid(t_uid)
            if q_t_uid in already_captured:
                continue
            extra_lv_type = None
            if t_info.parsed_type:
                extra_lv_type = ctx.enrich_type(t_info.parsed_type)
            structure_terminals.append(
                Terminal(
                    id=q_t_uid,
                    direction=TerminalDirection.of(t_info.is_output),
                    index=t_info.index,
                    lv_type=extra_lv_type,
                    name=t_info.name,
                    dco_uid=t_info.dco_uid,
                )
            )
            if t_uid not in ctx.term_lookup:
                ctx.term_lookup[t_uid] = WireEnd(
                    terminal_id=q_t_uid,
                    node_id=q_node_uid,
                    index=t_info.index,
                    name=t_info.name,
                )
        return InPlaceNode(
            id=q_node_uid,
            vi_path=ctx.vi_name,
            name=node_name,
            label=node.label,
            label_visible=node.label_visible,
            caption=node.caption,
            node_type=node.node_type,
            terminals=structure_terminals,
        )


class DisableBuildHandler(StructureBuildHandler):
    """Builds a Diagram/Conditional Disable structure (class="commentNode").

    Same frame-tunnel wiring as CaseBuildHandler (reuses
    ``build_structure_terminals``'s ``case_frames=`` correlation, which is
    frame-model-agnostic despite the name), but produces a DisableStructureNode
    rather than a CaseStructureNode — see that type's docstring for why it
    must stay a distinct type instead of a case.
    """

    node_types = ("commentNode",)

    def build(self, node, node_name, q_node_uid, ctx):
        disable_struct = ctx.disable_by_uid.get(node.uid)
        disable_frames: list[CaseFrame] = []
        active_frame: int | None = None
        default_frame: int | None = None
        displayed_frame: int | None = None
        kind = DisableStructureKind.DIAGRAM

        parser_tunnels: list = []
        if disable_struct:
            parser_tunnels = disable_struct.tunnels
            disable_frames = list(disable_struct.frames)
            active_frame = disable_struct.active_frame
            default_frame = disable_struct.default_frame
            displayed_frame = disable_struct.displayed_frame
            kind = disable_struct.kind

        structure_terminals = ctx.build_structure_terminals(
            parser_tunnels,
            q_node_uid,
            case_frames=disable_frames,
        )

        return DisableStructureNode(
            id=q_node_uid,
            vi_path=ctx.vi_name,
            name=node_name,
            label=node.label,
            label_visible=node.label_visible,
            caption=node.caption,
            node_type=node.node_type,
            terminals=structure_terminals,
            frames=disable_frames,
            active_frame=active_frame,
            default_frame=default_frame,
            displayed_frame=displayed_frame,
            kind=kind,
            bg_color=_first_frame_bg_color(disable_frames),
        )


_HANDLERS: list[StructureBuildHandler] = [
    LoopBuildHandler(),
    CaseBuildHandler(),
    SequenceBuildHandler(),
    InPlaceBuildHandler(),
    DisableBuildHandler(),
    EventBuildHandler(),
]

STRUCTURE_BUILD_HANDLERS: dict[str, StructureBuildHandler] = {
    nt: h for h in _HANDLERS for nt in h.node_types
}
