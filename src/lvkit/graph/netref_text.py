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

from .border_kind import terminal_word
from .lvnet_value_write import value_text
from .netlist_models import (
    ConstantRef,
    ControlRef,
    FeedbackRef,
    NetlistFeedback,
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
from .netlist_structure_io import net_word


class NetRefError(ValueError):
    """A net reference names something its module does not hold: a model fault."""


@dataclass(frozen=True)
class NetNames:
    """What a module says about the nodes and structures its references name:
    the display name and the ``#n`` count of each instance, the net-vocabulary
    word of each structure and the ``fb<k>`` text of each Feedback Node, by uid."""

    names_by_uid: dict[str, str]
    occurrence_by_uid: dict[str, int | None]
    structure_word_by_uid: dict[str, str] = field(default_factory=dict)
    feedback_net_by_uid: dict[str, str] = field(default_factory=dict)


def net_names(module: NetlistModule) -> NetNames:
    """The names and ``#n`` counts of every instance of ``module``, the words of
    its structures and the nets of its Feedback Nodes, nested structures
    included."""
    names: dict[str, str] = {}
    occurrences: dict[str, int | None] = {}
    words: dict[str, str] = {}
    feedback: dict[str, str] = {}

    def walk(items: list[NetlistItem]) -> None:
        for item in items:
            if isinstance(item, NetlistInstance):
                names[item.uid] = item.name
                occurrences[item.uid] = item.occurrence
            elif isinstance(item, NetlistFeedback):
                feedback[item.uid] = item.net
            elif isinstance(item, NetlistScope):
                words[item.uid] = net_word(item.kind)
                for frame in item.frames:
                    walk(frame.body)

    walk(module.body)
    return NetNames(names, occurrences, words, feedback)


def terminal_word_of(ref: StructureTerminal) -> str:
    """The border's name after its structure's: ``out0``, ``shift1``, ``i``."""
    return terminal_word(ref.kind, ref.ordinal)


def structure_terminal_text(
    ref: StructureTerminal, names: NetNames, separator: str = "."
) -> str:
    """A structure border as its net is written: ``<word>_<uid><separator><name>``
    (``case_7.out0``, ``loop_3::shift0``)."""
    try:
        word = names.structure_word_by_uid[ref.structure_uid]
    except KeyError:
        raise NetRefError(
            f"a net reference names the {ref.kind.value} of {ref.structure_uid!r}, "
            f"which the module holds no structure of"
        ) from None
    return f"{word}_{ref.structure_uid}{separator}{terminal_word_of(ref)}"


def feedback_ref_text(ref: FeedbackRef, names: NetNames) -> str:
    """A Feedback Node's net, ``fb<k>``."""
    try:
        return names.feedback_net_by_uid[ref.feedback_uid]
    except KeyError:
        raise NetRefError(
            f"a net reference names Feedback Node {ref.feedback_uid!r}, which the "
            f"module does not hold"
        ) from None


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
            return feedback_ref_text(ref, names)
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
