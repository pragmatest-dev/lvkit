"""Helpers every part of the lvnet reconstruction shares: the error it raises,
what a declared handle resolves to, and the reverse of how a literal or a net
reference is written."""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterator
from dataclasses import dataclass, replace

from ..models import LVType, ScalarValue, StructuredValue, keeps_default_bytes
from ..terminal_default import DefaultBehavior
from .border_kind import parse_terminal_word
from .lvnet_grammar import (
    _LVNET_DEFAULT_CONSTRUCTOR_SUFFIX,
    _LVNET_REFERENCE_VALUE,
    _LVNET_SEQUENCE_LOCAL_UNREADABLE,
    _LVNET_STRUCTURE_NET_TEXT_RE,
    _LVNET_TERMINAL_SEP,
    _LVNET_UNWIRED_KEYWORD,
    _LVNET_UNWIRED_NOTE_PREFIX,
)
from .lvnet_handles import (
    constant_handle_text,
    control_reference_text,
    read_constant_reference,
    read_control_reference,
    read_feedback_reference,
    split_reference,
)
from .lvnet_lex import scan_name, unescape_name
from .lvnet_parse import (
    DRIVE_NET_RE,
    ParsedBodyItem,
    ParsedFeedback,
    ParsedIndicatorDrive,
    ParsedLvnet,
    ParsedNode,
    ParsedScope,
)
from .lvnet_quoted import LvnetParseError, scan_quoted_literal
from .lvnet_settings import read_trailing_settings
from .lvnet_terminal_line_read import read_terminal_token
from .lvnet_type_read import TypeTable
from .lvnet_type_write import UNKNOWN
from .lvnet_value_read import is_scalar_value_text, read_scalar, read_value
from .lvnet_value_write import opens_value_constructor
from .netlist_models import (
    ConstantRef,
    ControlRef,
    DefaultContent,
    DefaultValue,
    FeedbackRef,
    NetRef,
    NodeTerminal,
    StructureTerminal,
    TerminalSettings,
    UnknownDefault,
    UnresolvedRef,
)
from .netlist_value import pane_type_default
from .netref_text import terminal_key
from .type_default_value import default_structured_value


class LvnetReconstructError(ValueError):
    """A parsed lvnet document could not be reconstructed into a renderable
    ``NetlistModule`` -- a genuine shape this module doesn't (yet) know how
    to reverse, named explicitly rather than guessed. Kept a separate
    exception from ``LvnetParseError`` (the TEXT-level grammar failure):
    this one fires only on a document that parsed fine but whose semantic
    shape this reconstructor can't rebuild a model for.
    """


@dataclass(frozen=True)
class HandleTarget:
    """What a declared handle resolves to, for every later ``<handle>::
    <terminal>`` (or bare, for a labeled constant) reference to it: ``name``
    (so ``_assign_lvnet_handles`` re-derives the SAME BASE on the way back
    out) and ``uid`` -- the node's own real BD uid, recovered from
    the handle's own ``_<uid>`` suffix (``_handle_base_and_suffix``), not
    minted. ``uid`` serves both as the reconstructed instance/constant's own
    ``NetlistInstance.uid``/``NetlistConstant.uid`` and, for a later node-
    terminal reference, as ``NodeTerminal.node_uid`` -- the SAME identity
    ``_assign_lvnet_handles``/``_render_lvnet_source`` resolve through
    ``handles.by_uid`` on the way back out."""

    name: str
    uid: str
    is_constant: bool
    # A front-panel control's quoted name (see ``reconstruct_module``).
    is_boundary: bool = False
    # A front-panel row's object uid on the front panel (``#<uid>`` after its label).
    front_panel_uid: str | None = None
    # A Feedback Node: its handle is ``feedback-node#<uid>`` and ``uid`` is the
    # uid its references name.
    is_feedback: bool = False
    # A constant line's value, type, display format and label, which every
    # reference to its handle holds.
    constant_value: StructuredValue = None
    lv_type: LVType | None = None
    display_format: str | None = None
    label: str | None = None
    label_visible: bool = False
    unit_label: str | None = None
    unit_label_visible: bool = False
    # The document's type reader, held by the entry named ``TYPES_KEY``.
    types: TypeTable | None = None
    # The document's wire descriptions by source text, held by the entry named
    # ``DESCRIPTIONS_KEY``.
    descriptions: dict[str, str] | None = None
    # A node written with Terminal lines: its output terminals, which a reference
    # names by their token.
    outputs: tuple[NodeTerminal, ...] | None = None
    # A node's input terminals, which a reference names when the graph reads one
    # (a wire whose source is a variable's write terminal); an output of the same
    # token is found first.
    input_terminals: tuple[NodeTerminal, ...] = ()
    # A VI Server reference: its one output, which a reference names ``value``.
    value_terminal: NodeTerminal | None = None


# The registry key of the entry that holds the document's type reader; no handle
# starts with the NUL character.
TYPES_KEY = "\x00types"
# The registry key of the entry that holds the document's wire descriptions.
DESCRIPTIONS_KEY = "\x00descriptions"


def structure_terminal(text: str) -> StructureTerminal:
    """The reference a structure net's text names (``case_7::out0``,
    ``loop_3::shift0``): the reverse of ``structure_terminal_text``. A Feedback
    Node's ``fb<k>`` is named by its handle, not read here."""
    m = DRIVE_NET_RE.match(text)
    parsed = parse_terminal_word(m["terminal"], m["word"]) if m is not None else None
    if m is None or parsed is None:
        raise LvnetReconstructError(
            f"{text!r} is not a structure's net: expected <structure>_<uid>"
            f"{_LVNET_TERMINAL_SEP}<out<K> | shift<K> | i | local<K> | "
            f"in<K> | timeout | dynamic>"
        )
    kind, ordinal, back = parsed
    return StructureTerminal(m["uid"], kind, ordinal, back=back)


def parse_pane_default(
    token: str | None, lv_type: LVType | None
) -> ScalarValue | StructuredValue:
    """A boundary control's ``default <value>`` text back to its value, as
    ``ConnectorPaneTerminal.default`` holds it. No clause is the type's own default,
    ``?`` is a default the file does not record (None); any other text is a value of
    the type (``read_value`` for a type that keeps its default as decoded parts, else
    ``read_scalar``), or an error."""
    if token is None:
        return pane_type_default(lv_type)
    if token.strip() == UNKNOWN:
        return None
    try:
        if keeps_default_bytes(lv_type):
            return read_value(token, lv_type)
        return read_scalar(token, lv_type)
    except (LvnetParseError, ValueError) as error:
        raise LvnetReconstructError(str(error)) from error


def control_reference(
    text: str, registry: dict[str, HandleTarget]
) -> ControlRef | None:
    """The control ``text`` names when it is ``front-panel::'<label>'[#<uid>]``,
    else ``None``; a control the front panel does not declare is an error."""
    try:
        found = read_control_reference(text)
    except LvnetParseError as error:
        raise LvnetReconstructError(str(error)) from error
    if found is None:
        return None
    reference, end = found
    if end != len(text):
        raise LvnetReconstructError(
            f"unexpected text after the control {text[:end]!r}: {text[end:]!r}"
        )
    target = registry.get(control_reference_text(reference.name, reference.uid))
    if target is None or not target.is_boundary:
        raise LvnetReconstructError(f"{text!r} names no control of the front panel")
    return ControlRef(
        name=reference.name,
        terminal_uid=control_terminal_uid(reference.name, reference.uid, registry),
        front_panel_uid=reference.uid,
    )


def control_front_panel_uid(
    name: str, front_panel_uid: str | None, registry: dict[str, HandleTarget]
) -> str | None:
    """The front-panel uid of the ``front-panel:`` row with that label (and
    front-panel uid, when the reference writes one), when verbose text writes it."""
    target = registry.get(control_reference_text(name, front_panel_uid))
    return None if target is None else target.front_panel_uid


def control_terminal_uid(
    name: str, front_panel_uid: str | None, registry: dict[str, HandleTarget]
) -> str | None:
    """The block diagram uid of the control a reference names: the ``terminal`` of
    the ``front-panel:`` row with that label (and front-panel uid, when the
    reference writes one), when verbose text writes it there; terse text writes
    none."""
    target = registry.get(control_reference_text(name, front_panel_uid))
    if target is None:
        return None
    return target.uid or None


def node_terminal(node_uid: str, token: str) -> NodeTerminal:
    """The reference to the terminal the text names ``token``: an unnamed
    terminal is written as its index, so a token of ASCII digits is that index."""
    if token.isascii() and token.isdigit():
        return NodeTerminal(node_uid=node_uid, name=None, index=int(token))
    return NodeTerminal(node_uid=node_uid, name=token)


def output_terminal(target: HandleTarget, text: str) -> NodeTerminal:
    """The output terminal of the node ``target`` that the token ``text`` names
    (``'x'``, ``@2``, ``'x'@2``, ``'a'.'b'@4``): the one its Terminal line
    declares, found by its index, else by its name."""
    assert target.outputs is not None
    try:
        token, end = read_terminal_token(text)
    except LvnetParseError as error:
        raise LvnetReconstructError(
            f"{error}: a reference to a terminal of {target.name!r}"
        ) from error
    if end != len(text):
        raise LvnetReconstructError(
            f"unexpected text after the terminal {text[:end]!r}: {text[end:]!r}"
        )
    for declared in (*target.outputs, *target.input_terminals):
        if token.index is not None:
            matches = declared.index == token.index
        else:
            matches = declared.name == token.name and declared.path == token.path
        if matches:
            return declared
    raise LvnetReconstructError(
        f"{target.name!r} has no output terminal {text!r} among its Terminal lines"
    )


@dataclass(frozen=True)
class LiteralToken:
    """A source token that writes a value (§10.3), not yet read: its type comes from
    where it stands (``parse_source_token``)."""

    text: str


def _constant_ref(
    token: LiteralToken,
    lv_type: LVType | None,
    stated: TerminalSettings | None,
) -> ConstantRef:
    """The constant a literal token writes, read as a value of ``lv_type`` (read by
    its form alone when the type is not known), with what its settings state."""
    value = read_declared_value(token.text, lv_type)
    return ConstantRef(
        constant_uid=str(stated.constant) if stated and stated.constant else None,
        value=value,
        lv_type=lv_type,
        display_format=stated.constant_format if stated is not None else None,
        label=stated.constant_label if stated is not None else None,
        unit_label=stated.constant_unit_label if stated is not None else None,
        unit_label_visible=(
            stated is not None
            and stated.constant_unit_label is not None
            and stated.constant_unit_label_visible
        ),
    )


def _is_literal_text(text: str) -> bool:
    return (
        text.startswith('"')
        or is_scalar_value_text(text)
        or opens_value_constructor(text)
        or text.startswith(UNKNOWN)
    )


def source_reference(
    text: str, registry: dict[str, HandleTarget]
) -> NetRef | DefaultValue | LiteralToken:
    """The reverse of ``netlist._render_lvnet_source`` for the part that needs no
    type: a rendered ``= <driver>``/merge-source VALUE token back to a ``NetRef``
    (node-terminal, boundary control, structural net), a ``DefaultValue`` (the
    drive-position ``unwired`` mark) or the ``LiteralToken`` of an inlined value.
    A drive-position ``unwired`` is always an unwired default, never a wired
    constant.
    """
    # Only LEADING whitespace is stripped; a TRAILING space is preserved
    # because it can be part of a real net/terminal NAME (a LabVIEW control
    # literally named ``"Analog Acquisition "``) -- ``_render_lvnet_source``
    # re-emits the stored ``terminal`` verbatim, so stripping it here would
    # lose it on round-trip. The value is extracted raw (no alignment padding
    # trails a driver), so there is no spurious trailing whitespace to shed.
    text = read_trailing_settings(TerminalSettings, text.lstrip(), "a source")[0]
    if text.startswith(f"({_LVNET_SEQUENCE_LOCAL_UNREADABLE} "):
        return LiteralToken(text)
    if text == _LVNET_UNWIRED_KEYWORD:
        return DefaultValue(value=UnknownDefault.UNKNOWN, type_descriptor="?")
    control = control_reference(text, registry)
    if control is not None:
        return control
    if text.startswith('"'):
        end = scan_quoted_literal(text, 0)
        if end != len(text):
            raise LvnetReconstructError(
                f"trailing text after quoted literal in source: {text!r}"
            )
        return LiteralToken(text)
    if _is_literal_text(text):
        return LiteralToken(text)
    if (
        text.endswith(_LVNET_DEFAULT_CONSTRUCTOR_SUFFIX)
        and len(text) > len(_LVNET_DEFAULT_CONSTRUCTOR_SUFFIX)
        and _LVNET_TERMINAL_SEP not in text
    ):
        return LiteralToken(text)
    constant_uid = read_constant_reference(text)
    if constant_uid is not None:
        target = registry.get(constant_handle_text(constant_uid))
        if target is None or not target.is_constant:
            raise LvnetReconstructError(f"{text!r} names no constant line")
        return ConstantRef(
            constant_uid=constant_uid,
            value=target.constant_value,
            lv_type=target.lv_type,
            display_format=target.display_format,
            label=target.label,
            unit_label=target.unit_label,
            unit_label_visible=target.unit_label_visible,
        )
    reference = split_reference(text)
    if reference is not None:
        handle_part, terminal = reference
        terminal_text = terminal
        if terminal.startswith("'") and scan_name(terminal, 0) == len(terminal):
            terminal = unescape_name(terminal)
        target = registry.get(handle_part)
        if target is not None and target.is_feedback:
            if read_feedback_reference(text) is None:
                raise LvnetReconstructError(
                    f"{text!r}: a Feedback Node's wire reads feedback-node#<uid>::value"
                )
            return FeedbackRef(target.uid)
        if target is not None and not target.is_constant:
            # ``node_uid`` is the recovered identity: ``_render_lvnet_source``
            # resolves it straight through ``handles.by_uid`` on the way back
            # out (as it does a labeled constant's ``constant_uid``).
            if target.value_terminal is not None:
                if terminal_text != _LVNET_REFERENCE_VALUE:
                    raise LvnetReconstructError(
                        f"{text!r}: a VI Server reference's wire reads "
                        f"<handle>{_LVNET_TERMINAL_SEP}{_LVNET_REFERENCE_VALUE}"
                    )
                return target.value_terminal
            if target.outputs is not None:
                return output_terminal(target, terminal_text)
            return node_terminal(target.uid, terminal)
        if _LVNET_STRUCTURE_NET_TEXT_RE.match(text):
            # A structure-scoped net (`case_UID::outK`, `loop_UID::shiftK`, ...).
            return structure_terminal(text)
        # A producer the diagram does not name (a wire from a node that is not
        # there): the model keeps it as `<node>.<terminal>`.
        return UnresolvedRef(node_name=handle_part, terminal=terminal)
    raise LvnetReconstructError(f"{text!r} is not a value, a net or a handle")


def parse_source_token(
    text: str,
    registry: dict[str, HandleTarget],
    lv_type: LVType | None = None,
) -> NetRef | DefaultValue:
    """``source_reference`` with an inlined value read as a value of ``lv_type``, the
    type the source's position declares (None where the text declares none)."""
    head, stated = read_trailing_settings(TerminalSettings, text, "a source")
    if stated is not None:
        text = head
        if stated.constant_type is not None:
            holder = registry.get(TYPES_KEY)
            if holder is None or holder.types is None:
                raise LvnetReconstructError(f"no type reader for the source {text!r}")
            lv_type = holder.types.read(stated.constant_type)
    ref = source_reference(text, registry)
    if isinstance(ref, LiteralToken):
        return _described(_constant_ref(ref, lv_type, stated), text, registry)
    if isinstance(ref, DefaultValue):
        return unwired_default(_LVNET_UNWIRED_KEYWORD, lv_type)
    return _described(ref, text, registry)


def _described(ref: NetRef, text: str, registry: dict[str, HandleTarget]) -> NetRef:
    """``ref`` with the description the document gives the wire that reads
    ``text``."""
    holder = registry.get(DESCRIPTIONS_KEY)
    description = (
        holder.descriptions.get(text) if holder and holder.descriptions else None
    )
    return replace(ref, description=description) if description else ref


def require_netref(source: NetRef | DefaultValue) -> NetRef:
    """``source`` as a net reference, for a position that can only hold a wire or a
    constant (an input terminal's ``=``, a loop count, a shift register's ``init``).
    An unwired tunnel there is an error."""
    if isinstance(source, DefaultValue):
        raise LvnetReconstructError(
            f"an unwired {source.type_descriptor!r} stands where only a wire or a "
            f"constant can"
        )
    return source


# ============================================================
# Source references
# ============================================================


def _item_sources(item: ParsedBodyItem) -> Iterator[str]:
    """Every source text a parsed body item writes, nested bodies included."""
    if isinstance(item, ParsedNode):
        yield from (t.driver for t in item.terminals if t.driver is not None)
    elif isinstance(item, ParsedFeedback):
        yield from (x for x in (item.init, item.next) if x is not None)
    elif isinstance(item, ParsedIndicatorDrive):
        yield item.source
    elif isinstance(item, ParsedScope):
        yield from (t.driver for t in item.terminals if t.driver is not None)
        yield from (d.source for d in (*item.drives, *item.init_back))
        for frame in item.frames:
            yield from (d.source for d in frame.drives)
            for inner in frame.body:
                yield from _item_sources(inner)
        for inner in item.body:
            yield from _item_sources(inner)


def referenced_terminals(
    parsed: ParsedLvnet, registry: dict[str, HandleTarget]
) -> set[tuple[str, int | str]]:
    """The ``terminal_key`` of every node output the document names as a source:
    the outputs a wire leaves."""
    sources = [s for item in parsed.body for s in _item_sources(item)]
    sources.extend(d.source for d in parsed.output_drives)
    found: set[tuple[str, int | str]] = set()
    for text in sources:
        ref = source_reference(text, registry)
        if isinstance(ref, NodeTerminal):
            found.add(terminal_key(ref))
    return found


def check_shared_references(
    parsed: ParsedLvnet, registry: dict[str, HandleTarget]
) -> None:
    """A label that several controls and indicators share is named with its ``#<uid>``
    wherever a wire reads it (spec §9); a reference without one is ambiguous."""
    counts = Counter(r.name for r in parsed.boundary)
    shared = {n for n, k in counts.items() if k > 1}
    if not shared:
        return
    sources = [s for item in parsed.body for s in _item_sources(item)]
    sources.extend(d.source for d in parsed.output_drives)
    for text in sources:
        if not isinstance(source_reference(text, registry), ControlRef):
            continue
        found = read_control_reference(text)
        assert found is not None
        name = found[0].name
        if found[0].uid is None and name in shared:
            raise LvnetReconstructError(
                f"{name!r} labels several controls and indicators and a wire "
                f"reads it without a #<uid>: write "
                f"{control_reference_text(name, '<uid>')}"
            )


def read_declared_value(text: str, lv_type: LVType | None) -> StructuredValue:
    """The value ``text`` writes, of the type its position declares; ``Type()`` is
    a named type's value with every field at its default."""
    try:
        if text.endswith(_LVNET_DEFAULT_CONSTRUCTOR_SUFFIX) and (
            not opens_value_constructor(text)
        ):
            return default_structured_value(lv_type)
        return read_value(text, lv_type)
    except ValueError as error:
        raise LvnetReconstructError(str(error)) from error


def unwired_default(
    text: str, lv_type: LVType | None, type_descriptor: str | None = None
) -> DefaultValue:
    """What an unwired terminal of ``lv_type`` holds, from its text: ``unwired``
    alone is the type's default (none known for a type whose default is not read),
    ``unwired ; default <value>`` that value, ``?`` or ``(<behaviour>)``."""
    descriptor = type_descriptor
    if descriptor is None:
        descriptor = lv_type.type_descriptor() if lv_type is not None else "?"
    content: DefaultContent
    if text == _LVNET_UNWIRED_KEYWORD:
        found = default_structured_value(lv_type)
        content = UnknownDefault.UNKNOWN if found is None else found
    else:
        shown = text[len(_LVNET_UNWIRED_NOTE_PREFIX) :]
        if shown.strip() == UNKNOWN:
            content = UnknownDefault.UNKNOWN
        elif shown.startswith("(") and shown.endswith(")"):
            try:
                content = DefaultBehavior(shown[1:-1])
            except ValueError as error:
                raise LvnetReconstructError(str(error)) from error
        else:
            content = read_declared_value(shown, lv_type)
    return DefaultValue(value=content, type_descriptor=descriptor, lv_type=lv_type)


def indicator_type_key(name: str) -> str:
    """The registry key of the type the ``front-panel:`` row of the indicator
    labelled ``name`` declares; no handle starts with the NUL character."""
    return f"\x00indicator {name}"
