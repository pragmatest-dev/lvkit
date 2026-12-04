"""Helpers every part of the lvnet reconstruction shares: the error it raises,
what a declared handle resolves to, and the reverse of how a literal or a net
reference is written."""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterator
from dataclasses import dataclass

from ..models import LVType, LVTypeKind, ScalarValue, StructuredValue
from ..terminal_default import DefaultBehavior
from .border_kind import parse_terminal_word
from .lvnet_grammar import (
    _LVNET_DEFAULT_CONSTRUCTOR_SUFFIX,
    _LVNET_SEQUENCE_LOCAL_UNREADABLE,
    _LVNET_STRUCTURE_NET_TEXT_RE,
    _LVNET_TERMINAL_SEP,
    _LVNET_UNWIRED_KEYWORD,
    _LVNET_UNWIRED_NOTE_PREFIX,
)
from .lvnet_handles import (
    control_reference_text,
    read_control_reference,
    split_reference,
)
from .lvnet_parse import (
    DRIVE_NET_RE,
    ParsedBodyItem,
    ParsedFeedback,
    ParsedGlobalVariable,
    ParsedIndicatorDrive,
    ParsedLocalVariable,
    ParsedLvnet,
    ParsedNode,
    ParsedScope,
    _unquote_name_token,
)
from .lvnet_quoted import LvnetParseError, scan_quoted_literal
from .lvnet_scalar import DisplayText, is_display_text_type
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
    InlineConstantSettings,
    NetRef,
    NodeTerminal,
    StructureTerminal,
    UnknownDefault,
    UnresolvedRef,
)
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
    # A Feedback Node: its handle is its own net (``fb<k>``) and ``uid`` is the
    # uid its references name.
    is_feedback: bool = False
    # A labeled constant's value, type and display format, which every reference
    # to its handle holds.
    constant_value: StructuredValue = None
    lv_type: LVType | None = None
    display_format: str | None = None
    # The document's type reader, held by the entry named ``TYPES_KEY``.
    types: TypeTable | None = None
    # A node written with Terminal lines: its output terminals, which a reference
    # names by their token.
    outputs: tuple[NodeTerminal, ...] | None = None


# The registry key of the entry that holds the document's type reader; no handle
# starts with the NUL character.
TYPES_KEY = "\x00types"


def structure_terminal(text: str) -> StructureTerminal:
    """The reference a structure net's text names (``case_7::out0``,
    ``loop_3::shift0``): the reverse of ``structure_terminal_text``. A Feedback
    Node's ``fb<k>`` is named by its handle, not read here."""
    m = DRIVE_NET_RE.match(text)
    parsed = parse_terminal_word(m["terminal"], m["word"]) if m is not None else None
    if m is None or parsed is None:
        raise LvnetReconstructError(
            f"{text!r} is not a structure's net: expected <structure>_<uid>"
            f"{_LVNET_TERMINAL_SEP}<out<K> | shift<K> | i | local<K> | get<K> | "
            f"put<K> | in<K> | timeout | dynamic>"
        )
    kind, ordinal = parsed
    return StructureTerminal(m["uid"], kind, ordinal)


def parse_lvnet_value(token: str, lv_type: LVType | None) -> ScalarValue:
    """A boundary control's ``default <value>`` text back to its value: a scalar
    (``read_scalar``), else -- only for a type whose values are written as display
    text (``is_display_text_type``) or a type the text does not resolve -- the display
    text of an array, cluster or other non-scalar value (``[]``, ``{'a': 1}``,
    ``None``) as written. Any other unreadable text is an error, never a guess."""
    try:
        return read_scalar(token, lv_type)
    except ValueError as error:
        if token.strip().startswith('"') or not (
            lv_type is None or is_display_text_type(lv_type)
        ):
            raise LvnetReconstructError(str(error)) from error
        return DisplayText(token.strip())


def parse_pane_default(
    token: str, lv_type: LVType | None
) -> tuple[ScalarValue, StructuredValue]:
    """A boundary control's ``default <value>`` text back to ``(scalar, decoded
    value)``: a cluster or array control's default is read as a value of its type
    (the decoded value, no scalar); any other text is a scalar default
    (``parse_lvnet_value``)."""
    if lv_type is not None and lv_type.kind in (LVTypeKind.CLUSTER, LVTypeKind.ARRAY):
        try:
            return None, read_value(token, lv_type)
        except (LvnetParseError, ValueError):
            pass
    return parse_lvnet_value(token, lv_type), None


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
    return ControlRef(name=reference.name, terminal_uid=reference.uid)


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
    for declared in target.outputs:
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
    token: LiteralToken, lv_type: LVType | None, display_format: str | None
) -> ConstantRef:
    """The constant a literal token writes, read as a value of ``lv_type`` (read by
    its form alone when the type is not known)."""
    value = read_declared_value(token.text, lv_type)
    return ConstantRef(
        constant_uid=None,
        value=value,
        lv_type=lv_type,
        display_format=display_format,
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
    text = read_trailing_settings(InlineConstantSettings, text.lstrip(), "a source")[0]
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
    reference = split_reference(text)
    if reference is not None:
        handle_part, terminal = reference
        terminal_text = terminal
        if terminal.startswith('"'):
            terminal = _unquote_name_token(terminal)
        target = registry.get(handle_part)
        if target is not None and not target.is_constant:
            # ``node_uid`` is the recovered identity: ``_render_lvnet_source``
            # resolves it straight through ``handles.by_uid`` on the way back
            # out (as it does a labeled constant's ``constant_uid``).
            if target.outputs is not None:
                return output_terminal(target, terminal_text)
            return node_terminal(target.uid, terminal)
        if _LVNET_STRUCTURE_NET_TEXT_RE.match(text):
            # A structure-scoped net (`case_UID::outK`, `loop_UID::shiftK`, ...).
            return structure_terminal(text)
        # A producer the diagram does not name (a wire from a node that is not
        # there): the model keeps it as `<node>.<terminal>`.
        return UnresolvedRef(node_name=handle_part, terminal=terminal)
    target = registry.get(text)
    if target is not None and target.is_constant:
        return ConstantRef(
            constant_uid=target.uid,
            value=target.constant_value,
            lv_type=target.lv_type,
            display_format=target.display_format,
        )
    if target is not None and target.is_feedback:
        return FeedbackRef(target.uid)
    if _LVNET_STRUCTURE_NET_TEXT_RE.match(text):
        raise LvnetReconstructError(f"{text!r} names no Feedback Node")
    raise LvnetReconstructError(f"{text!r} is not a value, a net or a handle")


def parse_source_token(
    text: str,
    registry: dict[str, HandleTarget],
    lv_type: LVType | None = None,
) -> NetRef | DefaultValue:
    """``source_reference`` with an inlined value read as a value of ``lv_type``, the
    type the source's position declares (None where the text declares none)."""
    head, stated = read_trailing_settings(InlineConstantSettings, text, "a source")
    display_format = None
    if stated is not None:
        text, display_format = head, stated.constant_format
        if stated.constant_type is not None:
            holder = registry.get(TYPES_KEY)
            if holder is None or holder.types is None:
                raise LvnetReconstructError(f"no type reader for the source {text!r}")
            lv_type = holder.types.read(stated.constant_type)
    ref = source_reference(text, registry)
    if isinstance(ref, LiteralToken):
        return _constant_ref(ref, lv_type, display_format)
    if isinstance(ref, DefaultValue):
        return unwired_default(_LVNET_UNWIRED_KEYWORD, lv_type)
    return ref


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
    elif isinstance(item, ParsedLocalVariable | ParsedGlobalVariable):
        if item.source is not None:
            yield item.source
    elif isinstance(item, ParsedFeedback):
        yield from (x for x in (item.init, item.each) if x is not None)
    elif isinstance(item, ParsedIndicatorDrive):
        yield item.source
    elif isinstance(item, ParsedScope):
        if item.selector is not None:
            yield item.selector
        for sr in item.shift_registers:
            yield from (x for x in (sr.init, sr.each) if x is not None)
        for tunnel in item.tunnels:
            yield tunnel.source
            if tunnel.condition is not None:
                yield tunnel.condition
        yield from (d.source for d in (*item.drives, *item.inputs))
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
        ref = source_reference(text, registry)
        if (
            isinstance(ref, ControlRef)
            and ref.terminal_uid is None
            and ref.name in shared
        ):
            raise LvnetReconstructError(
                f"{ref.name!r} labels several controls and indicators and a wire "
                f"reads it without a #<uid>: write "
                f"{control_reference_text(ref.name, '<uid>')}"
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
    ``unwired ; default <value>`` that value or ``(<behaviour>)``."""
    descriptor = type_descriptor
    if descriptor is None:
        descriptor = lv_type.type_descriptor() if lv_type is not None else "?"
    content: DefaultContent
    if text == _LVNET_UNWIRED_KEYWORD:
        found = default_structured_value(lv_type)
        content = UnknownDefault.UNKNOWN if found is None else found
    else:
        shown = text[len(_LVNET_UNWIRED_NOTE_PREFIX) :]
        if shown.startswith("(") and shown.endswith(")"):
            try:
                content = DefaultBehavior(shown[1:-1])
            except ValueError as error:
                raise LvnetReconstructError(str(error)) from error
        else:
            content = read_declared_value(shown, lv_type)
    return DefaultValue(value=content, type_descriptor=descriptor, lv_type=lv_type)


def indicator_type_key(name: str) -> str:
    """The registry key of the type the ``front-panel :`` row of the indicator
    labelled ``name`` declares; no handle starts with the NUL character."""
    return f"\x00indicator {name}"
