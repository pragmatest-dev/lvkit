"""A structure's border terminals across two versions of a VI: which outer
tunnel is which, and which frame each inner tunnel face belongs to.

A border terminal (an outer tunnel terminal, one frame's inner face) is an
ordinary wire end. ``correlate_tunnels`` pairs the outer tunnels of one matched
structure; ``tunnel_idents`` carries that pairing, and the frame pairing, onto
every border terminal so a wire on it compares across versions.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import NamedTuple

from ..diff.correlate import correlate_by_keys
from ..models import TunnelTerminal
from .core import uid_of
from .diff_frames import FrameMatching, FramePairs, frames_of
from .models import AnyGraphNode, LoopNode, Wire
from .operations import frame_position
from .tunnel_names import outer_tunnels


class Face(NamedTuple):
    """A border terminal inside a structure: one frame's inner face of a tunnel,
    or a loop's conditional terminal. ``structure`` is its structure's uid and
    ``position`` its frame's (None for a loop or flat sequence, which have one
    body)."""

    structure: str
    position: int | None


@dataclass
class TunnelIdents:
    """Border terminals across versions. ``head_to_base`` renames a head
    terminal uid to its base uid when LabVIEW re-keyed it; ``owned`` holds the
    uids of tunnels added or removed, and of Conditional tunnels' condition
    terminals (their wires are the tunnel's own change); ``faces_a`` /
    ``faces_b`` map each side's inner border terminal id to its ``Face``."""

    head_to_base: dict[str, str] = field(default_factory=dict)
    owned: set[str] = field(default_factory=set)
    faces_a: dict[str, Face] = field(default_factory=dict)
    faces_b: dict[str, Face] = field(default_factory=dict)


def terminal_wiring(
    wires: list[Wire],
    vi_self: str,
    term_id: str,
    to_head: Mapping[str, str],
) -> list[tuple[str, str, str]]:
    """Every wire on one terminal as ``(role, neighbour-UID,
    neighbour-terminal-UID)`` — on a tunnel's OUTER terminal, what it carries
    in from / out to the surrounding diagram. ``to_head`` translates a
    base-side neighbour UID to its head-side counterpart (exact/fuzzy match),
    so the same wiring yields the same tuples in both versions."""

    def nid(node_id: str) -> str:
        uid = "__self__" if node_id == vi_self else uid_of(node_id)
        return to_head.get(uid, uid)

    out: list[tuple[str, str, str]] = []
    for w in wires:
        if w.source.terminal_id == term_id:
            out.append(("out", nid(w.dest.node_id), uid_of(w.dest.terminal_id)))
        if w.dest.terminal_id == term_id:
            out.append(("in", nid(w.source.node_id), uid_of(w.source.terminal_id)))
    return sorted(out)


def correlate_tunnels(
    op_a: AnyGraphNode,
    op_b: AnyGraphNode,
    wires_a: list[Wire],
    wires_b: list[Wire],
    va: str,
    vb: str,
    to_head: Mapping[str, str],
) -> tuple[
    list[tuple[TunnelTerminal, TunnelTerminal]],
    list[TunnelTerminal],
    list[TunnelTerminal],
]:
    """A matched structure's border terminals paired across versions: by kept
    terminal UID, then by the outside wiring they carry (neighbour node +
    terminal, then neighbour node alone). Returns ``(pairs, removed, added)``."""
    tunnels_a = outer_tunnels(op_a)
    tunnels_b = outer_tunnels(op_b)
    # Keyed by the terminal OBJECT, not its id: two revisions of the same file
    # share terminal ids, but each side's terminals are distinct objects.
    wiring: dict[int, list[tuple[str, str, str]]] = {
        id(t): terminal_wiring(wires_a, va, t.id, to_head) for t in tunnels_a
    }
    wiring |= {id(t): terminal_wiring(wires_b, vb, t.id, {}) for t in tunnels_b}

    def by_wiring(t: TunnelTerminal) -> object | None:
        w = wiring[id(t)]
        return (t.direction, tuple(w)) if w else None

    def by_neighbour(t: TunnelTerminal) -> object | None:
        w = wiring[id(t)]
        return (t.direction, tuple((r, n) for r, n, _ in w)) if w else None

    return correlate_by_keys(
        tunnels_a,
        tunnels_b,
        [lambda t: uid_of(t.id), by_wiring, by_neighbour],
    )


def faces_of(op: AnyGraphNode, outer: TunnelTerminal) -> list[TunnelTerminal]:
    """The inner face terminals of ``outer``, one per frame of ``op``."""
    return [
        t
        for t in op.terminals
        if isinstance(t, TunnelTerminal)
        and t.boundary == "inner"
        and t.paired_id == outer.id
    ]


def _face_position(op: AnyGraphNode, face: TunnelTerminal) -> int | None:
    if face.frame_position is not None:
        return face.frame_position
    frames = frames_of(op)
    if frames is None or face.frame is None:
        return None
    return frame_position(frames, face.frame)


def tunnel_idents(
    structure_pairs: Sequence[tuple[AnyGraphNode, AnyGraphNode]],
    wires_a: list[Wire],
    wires_b: list[Wire],
    va: str,
    vb: str,
    to_head: Mapping[str, str],
    frame_pairs: Sequence[FramePairs],
) -> TunnelIdents:
    """The border-terminal identities of every matched structure pair
    ``(base op, head op)``, tunnels matched by ``correlate_tunnels`` and frames
    by ``frame_pairs``."""
    out = TunnelIdents()
    matching = FrameMatching(frame_pairs)
    for op_a, op_b in structure_pairs:
        sa, sb = uid_of(op_a.id), uid_of(op_b.id)
        pairs, removed, added = correlate_tunnels(
            op_a, op_b, wires_a, wires_b, va, vb, to_head
        )
        for ta in (*removed, *(p[0] for p in pairs)):
            for f in faces_of(op_a, ta):
                out.faces_a[f.id] = Face(sa, _face_position(op_a, f))
        for tb in (*added, *(p[1] for p in pairs)):
            for f in faces_of(op_b, tb):
                out.faces_b[f.id] = Face(sb, _face_position(op_b, f))
        for op, uid, faces in ((op_a, sa, out.faces_a), (op_b, sb, out.faces_b)):
            if isinstance(op, LoopNode) and op.stop_condition_terminal:
                faces[op.stop_condition_terminal] = Face(uid, None)
        for t in (*(p[0] for p in pairs), *removed, *(p[1] for p in pairs), *added):
            if t.condition_terminal:
                out.owned.add(uid_of(t.condition_terminal))
        for t in removed:
            out.owned |= {uid_of(t.id), *(uid_of(f.id) for f in faces_of(op_a, t))}
        for t in added:
            out.owned |= {uid_of(t.id), *(uid_of(f.id) for f in faces_of(op_b, t))}
        for ta, tb in pairs:
            if uid_of(ta.id) != uid_of(tb.id):
                out.head_to_base[uid_of(tb.id)] = uid_of(ta.id)
            faces_b = faces_of(op_b, tb)
            for fa in faces_of(op_a, ta):
                pos = _face_position(op_a, fa)
                want = matching.after_frame(sa, pos) if pos is not None else None
                for fb in faces_b:
                    pb = _face_position(op_b, fb)
                    same = pb == want if pos is not None else pb is None
                    if same and uid_of(fa.id) != uid_of(fb.id):
                        out.head_to_base[uid_of(fb.id)] = uid_of(fa.id)
    return out


def tunnel_bridges(ops: Iterable[AnyGraphNode]) -> frozenset[tuple[str, str]]:
    """Each tunnel's outer/inner terminal pair as ``(source, dest)`` terminal
    ids, both orders: the connection a tunnel itself makes, as opposed to a wire
    the user drew between two of a structure's border terminals (the iteration
    terminal into an output tunnel's face)."""
    pairs: set[tuple[str, str]] = set()
    for op in ops:
        for t in op.terminals:
            if isinstance(t, TunnelTerminal) and t.paired_id is not None:
                pairs |= {(t.id, t.paired_id), (t.paired_id, t.id)}
    return frozenset(pairs)
