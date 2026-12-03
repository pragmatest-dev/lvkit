"""The text a net reference reads as, computed from the reference and the module.

A net reference (``netlist_models.NetRef``) holds what a wire's source IS: the
node's uid and the terminal, a structure's net, a control, a constant. The node's
name, its ``#n`` count and the short display name are made here, from the
module's instances (``net_names``), by the views that print them: the JSON writer,
the text netlist of a diff and ``render_lvnet``.
"""

from __future__ import annotations

from dataclasses import dataclass

from .netlist_models import (
    ConstantRef,
    ControlRef,
    NetlistInstance,
    NetlistItem,
    NetlistModule,
    NetlistScope,
    NetRef,
    NodeTerminal,
    StructureNet,
    UnresolvedRef,
)


class NetRefError(ValueError):
    """A net reference names something its module does not hold: a model fault."""


@dataclass(frozen=True)
class NetNames:
    """What a module's instances say about the nodes its references name: the
    display name and the ``#n`` count of each, by node uid."""

    names_by_uid: dict[str, str]
    occurrence_by_uid: dict[str, int | None]


def net_names(module: NetlistModule) -> NetNames:
    """The names and ``#n`` counts of every instance of ``module``, nested
    structures included."""
    names: dict[str, str] = {}
    occurrences: dict[str, int | None] = {}

    def walk(items: list[NetlistItem]) -> None:
        for item in items:
            if isinstance(item, NetlistInstance):
                names[item.uid] = item.name
                occurrences[item.uid] = item.occurrence
            elif isinstance(item, NetlistScope):
                for frame in item.frames:
                    walk(frame.body)

    walk(module.body)
    return NetNames(names, occurrences)


def ref_node(ref: NetRef, names_by_uid: dict[str, str]) -> str | None:
    """The display name of the node a reference names; ``None`` for a control, a
    structure's net and a constant."""
    if isinstance(ref, NodeTerminal):
        try:
            return names_by_uid[ref.node_uid]
        except KeyError:
            raise NetRefError(
                f"a net reference names node {ref.node_uid!r}, which the module "
                f"holds no instance of"
            ) from None
    if isinstance(ref, UnresolvedRef):
        return ref.node_name
    return None


def ref_terminal(ref: NetRef) -> str:
    """The text the reference holds after the node: a terminal's name (else its
    index), a net's name, a control's label or a constant's value."""
    match ref:
        case NodeTerminal():
            return ref.name if ref.name is not None else str(ref.index)
        case UnresolvedRef():
            return ref.terminal
        case StructureNet():
            return ref.text
        case ControlRef():
            return ref.name
        case ConstantRef():
            return ref.value_text


def ref_occurrence(ref: NetRef, occurrence_by_uid: dict[str, int | None]) -> int | None:
    """The ``#n`` count of the node a reference names, ``None`` when its name is
    unique in the VI."""
    if isinstance(ref, NodeTerminal):
        return occurrence_by_uid.get(ref.node_uid)
    return None


def ref_bare(
    ref: NetRef,
    names_by_uid: dict[str, str],
    occurrence_by_uid: dict[str, int | None],
) -> str:
    """The net's short display name. A terminal with a name shows that name; an
    unnamed one (its text is its index) shows ``<node>#<n>.<index>``, since a
    bare index alone would mean nothing."""
    if isinstance(ref, NodeTerminal):
        if ref.name is not None:
            return ref.name
        occurrence = ref_occurrence(ref, occurrence_by_uid)
        tag = f"#{occurrence}" if occurrence else ""
        return f"{ref_node(ref, names_by_uid)}{tag}.{ref.index}"
    if isinstance(ref, UnresolvedRef):
        return f"{ref.node_name}.{ref.terminal}"
    return ref_terminal(ref)


def ref_render(
    ref: NetRef,
    names_by_uid: dict[str, str],
    occurrence_by_uid: dict[str, int | None],
    *,
    qualified: bool,
) -> str:
    """The reference as text: ``"CallTestMethod.execTime"`` / ``"Not#2.0"`` when
    ``qualified``; the short display name otherwise, and for a reference with no
    node (a control, a structure's net, a constant)."""
    node = ref_node(ref, names_by_uid)
    if not qualified or node is None:
        return ref_bare(ref, names_by_uid, occurrence_by_uid)
    occurrence = ref_occurrence(ref, occurrence_by_uid)
    tag = f"#{occurrence}" if occurrence else ""
    return f"{node}{tag}.{ref_terminal(ref)}"
