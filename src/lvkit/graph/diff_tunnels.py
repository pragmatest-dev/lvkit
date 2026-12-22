"""A structure's outer tunnels across two versions of a VI.

A border terminal (an outer tunnel terminal, one frame's inner face) is an
ordinary wire end, compared by its own uid. ``correlate_tunnels`` pairs the
outer tunnels of one matched structure (``correlate_structures`` does it once
per structure); ``tunnel_identity`` returns the terminals whose wires belong to
a tunnel's own change (``owned``) and the terminals LabVIEW re-keyed
(``renames``).
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from typing import TYPE_CHECKING, NamedTuple

from ..diff.correlate import correlate_by_keys
from ..models import TunnelTerminal
from .core import uid_of
from .diff_frames import FrameMatching, FramePairs, face_frame_position
from .models import AnyGraphNode, Wire
from .netlist_structure_io import inner_faces
from .tunnel_names import outer_tunnels

if TYPE_CHECKING:
    from .core import InMemoryVIGraph


def terminal_wiring(
    wires: list[Wire],
    vi_self: str,
    term_id: str,
    to_head: Mapping[str, str],
    renames: Mapping[str, str] | None = None,
) -> list[tuple[str, str, str]]:
    """Every wire on one terminal as ``(role, neighbour-UID,
    neighbour-terminal-UID)`` — on a tunnel's OUTER terminal, what it carries
    in from / out to the surrounding diagram. ``to_head`` translates a
    base-side neighbour UID to its head-side counterpart (exact/fuzzy match),
    so the same wiring yields the same tuples in both versions. ``renames``
    translates a head-side neighbour terminal UID LabVIEW re-keyed (another
    tunnel's terminal) to its base UID."""

    def nid(node_id: str) -> str:
        uid = "__self__" if node_id == vi_self else uid_of(node_id)
        return to_head.get(uid, uid)

    def tid(terminal_id: str) -> str:
        uid = uid_of(terminal_id)
        return uid if renames is None else renames.get(uid, uid)

    out: list[tuple[str, str, str]] = []
    for w in wires:
        if w.source.terminal_id == term_id:
            out.append(("out", nid(w.dest.node_id), tid(w.dest.terminal_id)))
        if w.dest.terminal_id == term_id:
            out.append(("in", nid(w.source.node_id), tid(w.source.terminal_id)))
    return sorted(out)


def correlate_tunnels(
    op_a: AnyGraphNode,
    op_b: AnyGraphNode,
    wires_a: list[Wire],
    wires_b: list[Wire],
    va: str,
    vb: str,
    to_head: Mapping[str, str],
    renames: Mapping[str, str],
) -> tuple[
    list[tuple[TunnelTerminal, TunnelTerminal]],
    list[TunnelTerminal],
    list[TunnelTerminal],
]:
    """A matched structure's border terminals paired across versions: by kept
    terminal UID, then by the outside wiring they carry (neighbour node +
    terminal), then by the wiring on their inner faces, then by the outside
    neighbour node alone. A tunnel whose outside neighbour is another
    structure's re-keyed tunnel cannot be told by terminal uid there; what its
    faces connect to inside still can. ``renames`` is the head-to-base
    translation of the tunnel terminals already paired (``TunnelIdentity``),
    applied to the head side's neighbours. Returns ``(pairs, removed, added)``."""
    tunnels_a = outer_tunnels(op_a)
    tunnels_b = outer_tunnels(op_b)
    # Keyed by the terminal OBJECT, not its id: two revisions of the same file
    # share terminal ids, but each side's terminals are distinct objects.
    wiring: dict[int, list[tuple[str, str, str]]] = {
        id(t): terminal_wiring(wires_a, va, t.id, to_head) for t in tunnels_a
    }
    wiring |= {
        id(t): terminal_wiring(wires_b, vb, t.id, {}, renames) for t in tunnels_b
    }
    inner: dict[int, list[tuple[str, str, str]]] = {}
    for op, tunnels, wires, vi, translate, renamed in (
        (op_a, tunnels_a, wires_a, va, to_head, {}),
        (op_b, tunnels_b, wires_b, vb, {}, renames),
    ):
        for t in tunnels:
            inner[id(t)] = sorted(
                w
                for face in inner_faces(op, t)
                for w in terminal_wiring(wires, vi, face.id, translate, renamed)
            )

    def by_wiring(t: TunnelTerminal) -> object | None:
        w = wiring[id(t)]
        return (t.direction, tuple(w)) if w else None

    def by_inner_wiring(t: TunnelTerminal) -> object | None:
        w = inner[id(t)]
        return (t.direction, tuple(w)) if w else None

    def by_neighbour(t: TunnelTerminal) -> object | None:
        w = wiring[id(t)]
        return (t.direction, tuple((r, n) for r, n, _ in w)) if w else None

    return correlate_by_keys(
        tunnels_a,
        tunnels_b,
        [lambda t: uid_of(t.id), by_inner_wiring, by_wiring, by_neighbour],
    )


class StructureTunnels(NamedTuple):
    """One matched structure's border terminals paired across versions:
    ``(base op, head op)``, then ``correlate_tunnels``'s result."""

    op_a: AnyGraphNode
    op_b: AnyGraphNode
    pairs: list[tuple[TunnelTerminal, TunnelTerminal]]
    removed: list[TunnelTerminal]
    added: list[TunnelTerminal]


class TunnelIdentity(NamedTuple):
    """``renames`` maps a head uid LabVIEW re-keyed (an outer tunnel terminal,
    or one frame's inner face) to its base uid; ``owned`` holds the uids whose
    wires are a tunnel's own change."""

    renames: dict[str, str]
    owned: set[str]


def tunnel_identity(
    graph_a: InMemoryVIGraph,
    graph_b: InMemoryVIGraph,
    structures: Sequence[StructureTunnels],
    frame_pairs: Sequence[FramePairs],
) -> TunnelIdentity:
    """Tunnel identity across versions from each matched structure's paired
    tunnels. ``owned`` is an added or removed tunnel's outer terminal and every
    inner face, and every Conditional tunnel's condition terminal. ``renames``
    follows each paired tunnel, and each of its inner faces through the frame
    pairing (a loop or flat sequence face pairs with the partner's one face)."""
    renames: dict[str, str] = {}
    owned: set[str] = set()
    matching = FrameMatching(frame_pairs)
    for op_a, op_b, pairs, removed, added in structures:
        for t in (*(p[0] for p in pairs), *removed, *(p[1] for p in pairs), *added):
            if t.condition_terminal:
                owned.add(uid_of(t.condition_terminal))
        for op, tunnels in ((op_a, removed), (op_b, added)):
            for t in tunnels:
                owned |= {uid_of(t.id), *(uid_of(f.id) for f in inner_faces(op, t))}
        for ta, tb in pairs:
            if uid_of(ta.id) != uid_of(tb.id):
                renames[uid_of(tb.id)] = uid_of(ta.id)
            faces_b = inner_faces(op_b, tb)
            for fa in inner_faces(op_a, ta):
                pos = face_frame_position(graph_a, op_a, fa.id)
                want = (
                    matching.after_frame(uid_of(op_a.id), pos)
                    if pos is not None
                    else None
                )
                for fb in faces_b:
                    pb = face_frame_position(graph_b, op_b, fb.id)
                    same = pb == want if pos is not None else pb is None
                    if same and uid_of(fa.id) != uid_of(fb.id):
                        renames[uid_of(fb.id)] = uid_of(fa.id)
    return TunnelIdentity(renames, owned)


def pair_tunnels(
    graph_a: InMemoryVIGraph,
    graph_b: InMemoryVIGraph,
    structure_pairs: Sequence[tuple[AnyGraphNode, AnyGraphNode]],
    wires_a: list[Wire],
    wires_b: list[Wire],
    va: str,
    vb: str,
    to_head: Mapping[str, str],
    frame_pairs: Sequence[FramePairs],
) -> tuple[list[StructureTunnels], TunnelIdentity]:
    """Every matched structure's ``(base op, head op)`` tunnels paired across
    versions, in the order given, and the identity that follows from them.
    A tunnel whose neighbours are other structures' tunnels is paired by what
    those were paired to, so the pairing is repeated with the identity of the
    previous round until it stops changing (at most once per structure)."""
    identity = TunnelIdentity({}, set())
    structures: list[StructureTunnels] = []
    for _ in range(len(structure_pairs) + 1):
        structures = [
            StructureTunnels(
                op_a,
                op_b,
                *correlate_tunnels(
                    op_a, op_b, wires_a, wires_b, va, vb, to_head, identity.renames
                ),
            )
            for op_a, op_b in structure_pairs
        ]
        paired = tunnel_identity(graph_a, graph_b, structures, frame_pairs)
        if paired.renames == identity.renames:
            break
        identity = paired
    return structures, paired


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
