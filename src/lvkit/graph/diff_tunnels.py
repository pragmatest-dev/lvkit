"""A structure's outer tunnels across two versions of a VI.

A border terminal (an outer tunnel terminal, one frame's inner face) is an
ordinary wire end, compared by its own uid. ``correlate_tunnels`` pairs the
outer tunnels of one matched structure; ``tunnel_owned`` names the terminals
whose wires belong to a tunnel's own change, and ``tunnel_identity``
renames the terminals LabVIEW re-keyed.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from typing import NamedTuple

from ..diff.correlate import correlate_by_keys
from ..models import TunnelTerminal
from .core import uid_of
from .diff_frames import FrameMatching, FramePairs, frames_of
from .models import AnyGraphNode, Wire
from .operations import frame_position
from .tunnel_names import outer_tunnels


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
    """The frame position of an inner face; None for a loop or flat sequence."""
    if face.frame_position is not None:
        return face.frame_position
    frames = frames_of(op)
    if frames is None or face.frame is None:
        return None
    return frame_position(frames, face.frame)


class TunnelIdentity(NamedTuple):
    """``renames`` maps a head uid LabVIEW re-keyed (an outer tunnel terminal,
    or one frame's inner face) to its base uid; ``owned`` holds the uids whose
    wires are a tunnel's own change."""

    renames: dict[str, str]
    owned: set[str]


def tunnel_identity(
    structure_pairs: Sequence[tuple[AnyGraphNode, AnyGraphNode]],
    wires_a: list[Wire],
    wires_b: list[Wire],
    va: str,
    vb: str,
    to_head: Mapping[str, str],
    frame_pairs: Sequence[FramePairs],
) -> TunnelIdentity:
    """Tunnel identity across versions, from one ``correlate_tunnels`` call per
    matched structure ``(base op, head op)``. ``owned`` is an added or removed
    tunnel's outer terminal and every inner face, and every Conditional
    tunnel's condition terminal. ``renames`` follows each paired tunnel, and
    each of its inner faces through the frame pairing (a loop or flat sequence
    face pairs with the partner's one face)."""
    renames: dict[str, str] = {}
    owned: set[str] = set()
    matching = FrameMatching(frame_pairs)
    for op_a, op_b in structure_pairs:
        pairs, removed, added = correlate_tunnels(
            op_a, op_b, wires_a, wires_b, va, vb, to_head
        )
        for t in (*(p[0] for p in pairs), *removed, *(p[1] for p in pairs), *added):
            if t.condition_terminal:
                owned.add(uid_of(t.condition_terminal))
        for op, tunnels in ((op_a, removed), (op_b, added)):
            for t in tunnels:
                owned |= {uid_of(t.id), *(uid_of(f.id) for f in faces_of(op, t))}
        for ta, tb in pairs:
            if uid_of(ta.id) != uid_of(tb.id):
                renames[uid_of(tb.id)] = uid_of(ta.id)
            faces_b = faces_of(op_b, tb)
            for fa in faces_of(op_a, ta):
                pos = _face_position(op_a, fa)
                want = (
                    matching.after_frame(uid_of(op_a.id), pos)
                    if pos is not None
                    else None
                )
                for fb in faces_b:
                    pb = _face_position(op_b, fb)
                    same = pb == want if pos is not None else pb is None
                    if same and uid_of(fa.id) != uid_of(fb.id):
                        renames[uid_of(fb.id)] = uid_of(fa.id)
    return TunnelIdentity(renames, owned)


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
