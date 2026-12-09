"""The text a net reference reads as, computed from the reference and the module.

A net reference (``netlist_models.NetRef``) holds what a wire's source IS: the
node's uid and the terminal, a structure's border, a control, a constant. The
node's name, its ``#n`` count, the structure's word (``case``, ``loop``, ...) and
the short display name are made here, from the module's instances and scopes
(``net_names``), by the views that print them: the JSON writer, the text netlist
of a diff and ``render_lvnet``.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from .border_kind import BorderKind, terminal_word
from .lvnet_handles import feedback_reference_text
from .lvnet_value_write import value_text
from .netlist_models import (
    NET_REF_CLASSES,
    ConstantRef,
    ControlRef,
    FeedbackRef,
    NetlistInstance,
    NetlistItem,
    NetlistModule,
    NetlistScope,
    NetlistTerminalBinding,
    NetRef,
    NodeTerminal,
    StructureTerminal,
    UnresolvedRef,
)
from .structure_words import structure_handle, structure_word


class NetRefError(ValueError):
    """A net reference names something its module does not hold: a model fault."""


@dataclass(frozen=True)
class NetNames:
    """What a module says about the nodes and structures its references name:
    the display name and the ``#n`` count of each instance, the net-vocabulary
    word of each structure by uid, and the wire into each input tunnel of a
    structure (``input_sources``), which a view that names the producer behind a
    tunnel follows (``hop_input_tunnels``)."""

    names_by_uid: dict[str, str]
    occurrence_by_uid: dict[str, int | None]
    structure_word_by_uid: dict[str, str] = field(default_factory=dict)
    input_sources: dict[StructureTerminal, NetRef] = field(default_factory=dict)


def net_names(module: NetlistModule) -> NetNames:
    """The names and ``#n`` counts of every instance of ``module`` and the words of
    its structures, nested structures included."""
    names: dict[str, str] = {}
    occurrences: dict[str, int | None] = {}
    words: dict[str, str] = {}
    input_sources: dict[StructureTerminal, NetRef] = {}

    def walk(items: list[NetlistItem]) -> None:
        for item in items:
            if isinstance(item, NetlistInstance):
                names[item.uid] = item.name
                occurrences[item.uid] = item.occurrence
            elif isinstance(item, NetlistScope):
                words[item.uid] = structure_word(
                    item.kind,
                    sequence_is_flat=item.sequence_is_flat,
                    disable_kind=item.disable_kind,
                )
                input_sources.update(
                    (t.net, t.source)
                    for t in item.terminals
                    if t.net.kind is BorderKind.STRUCTURE_INPUT
                    and isinstance(t.source, NET_REF_CLASSES)
                )
                for frame in item.frames:
                    walk(frame.body)

    walk(module.body)
    return NetNames(names, occurrences, words, input_sources)


def hop_input_tunnels(ref: NetRef, names: NetNames) -> NetRef:
    """The producer behind ``ref``: a structure's input tunnel is replaced by the
    wire into it, through every structure it passes."""
    while isinstance(ref, StructureTerminal) and ref in names.input_sources:
        ref = names.input_sources[ref]
    return ref


def terminal_word_of(ref: StructureTerminal) -> str:
    """The border's name after its structure's: ``out0``, ``shift1``, ``i``."""
    return terminal_word(ref.kind, ref.ordinal, ref.back)


def structure_handle_text(uid: str, names: NetNames) -> str:
    """A structure's handle, ``<word>#<uid>`` (``case-structure#7``,
    ``while-loop#3``)."""
    try:
        word = names.structure_word_by_uid[uid]
    except KeyError:
        raise NetRefError(
            f"a net reference names structure {uid!r}, which the module holds no "
            f"structure of"
        ) from None
    return structure_handle(word, uid)


def structure_terminal_text(
    ref: StructureTerminal, names: NetNames, separator: str = "."
) -> str:
    """A structure border as its net is written: ``<handle><separator><name>``
    (``case-structure#7.out0``, ``while-loop#3::shift0``)."""
    handle = structure_handle_text(ref.structure_uid, names)
    return f"{handle}{separator}{terminal_word_of(ref)}"


def feedback_ref_text(ref: FeedbackRef) -> str:
    """A Feedback Node's value as a wire reads it: ``feedback-node#<uid>::value``."""
    return feedback_reference_text(ref.feedback_uid)


def ref_node(ref: NetRef, names_by_uid: dict[str, str]) -> str | None:
    """The display name of the node a reference names; ``None`` for a control, a
    structure's border and a constant."""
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


def node_terminal_name(ref: NodeTerminal) -> str:
    """A node terminal's name, or its index when it has none."""
    return ref.name if ref.name is not None else str(ref.index)


def terminal_key(ref: NodeTerminal) -> tuple[str, int | str]:
    """What tells a node's terminals apart: its uid and the terminal's index, or
    its name when the node has no terminal lines (a variable's one terminal)."""
    return (
        ref.node_uid,
        ref.index if ref.index is not None else node_terminal_name(ref),
    )


def binding_terminal_name(binding: NetlistTerminalBinding) -> str:
    """An input terminal's name, or its index when it has none."""
    if binding.name is not None:
        return binding.name
    return str(binding.index)


def ref_terminal(ref: NetRef, names: NetNames) -> str:
    """The text the reference holds after the node: a terminal's name (else its
    index), a structure border's net, a control's label or a constant's value."""
    match ref:
        case NodeTerminal():
            return node_terminal_name(ref)
        case UnresolvedRef():
            return ref.terminal
        case StructureTerminal():
            return structure_terminal_text(ref, names)
        case FeedbackRef():
            return feedback_ref_text(ref)
        case ControlRef():
            return ref.name
        case ConstantRef():
            return value_text(ref.value, ref.lv_type)


def ref_occurrence(ref: NetRef, occurrence_by_uid: dict[str, int | None]) -> int | None:
    """The ``#n`` count of the node a reference names, ``None`` when its name is
    unique in the VI."""
    if isinstance(ref, NodeTerminal):
        return occurrence_by_uid.get(ref.node_uid)
    return None


def ref_bare(ref: NetRef, names: NetNames) -> str:
    """The net's short display name. A terminal with a name shows that name; an
    unnamed one (its text is its index) shows ``<node>#<n>.<index>``, since a
    bare index alone would mean nothing."""
    if isinstance(ref, NodeTerminal):
        if ref.name is not None:
            return ref.name
        occurrence = ref_occurrence(ref, names.occurrence_by_uid)
        tag = f"#{occurrence}" if occurrence else ""
        return f"{ref_node(ref, names.names_by_uid)}{tag}.{ref.index}"
    if isinstance(ref, UnresolvedRef):
        return f"{ref.node_name}.{ref.terminal}"
    return ref_terminal(ref, names)


def ref_render(ref: NetRef, names: NetNames, *, qualified: bool) -> str:
    """The reference as text: ``"CallTestMethod.execTime"`` / ``"Not#2.0"`` when
    ``qualified``; the short display name otherwise, and for a reference with no
    node (a control, a structure's border, a constant)."""
    node = ref_node(ref, names.names_by_uid)
    if not qualified or node is None:
        return ref_bare(ref, names)
    occurrence = ref_occurrence(ref, names.occurrence_by_uid)
    tag = f"#{occurrence}" if occurrence else ""
    return f"{node}{tag}.{ref_terminal(ref, names)}"
