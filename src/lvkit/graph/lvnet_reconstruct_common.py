"""Helpers every part of the lvnet reconstruction shares: the error it raises,
what a declared handle resolves to, and the reverse of how a literal or a net
reference is written."""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterator
from dataclasses import dataclass

from ..models import LVType, ScalarValue
from ..path_value import is_path_text
from .border_kind import parse_terminal_word
from .lvnet_grammar import (
    _LVNET_DEFAULT_CONSTRUCTOR_SUFFIX,
    _LVNET_NUMBER_ITEM_RE,
    _LVNET_STRUCTURE_NET_TEXT_RE,
    _LVNET_TERMINAL_SEP,
    _LVNET_UNWIRED_KEYWORD,
    split_id_suffix,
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
from .lvnet_quoted import scan_quoted_literal, unescape_lvnet_string
from .lvnet_scalar import DisplayText, is_display_text_type
from .netlist_models import (
    ConstantRef,
    ControlRef,
    DefaultValue,
    FeedbackRef,
    NetRef,
    NodeTerminal,
    StructureTerminal,
    UnresolvedRef,
)
from .netref_text import node_terminal_name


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


def parse_lvnet_literal(token: str) -> ScalarValue:
    """The reverse of ``render_lvnet.lvnet_literal_token``: a rendered literal
    VALUE token (a boundary control's own ``default <value>`` text) back to
    a raw ``ScalarValue``. Raises on anything that isn't one of the four
    shapes ``lvnet_literal_token`` ever emits (quoted string / ``True`` /
    ``False`` / a bare number) -- never guesses."""
    token = token.strip()
    if is_path_text(token):
        return token
    number_item = _LVNET_NUMBER_ITEM_RE.match(token)
    if number_item:
        token = number_item.group(1)
    if token.startswith('"'):
        end = scan_quoted_literal(token, 0)
        if end != len(token):
            raise LvnetReconstructError(
                f"trailing text after quoted literal: {token!r}"
            )
        return unescape_lvnet_string(token)
    if token == "True":
        return True
    if token == "False":
        return False
    try:
        return int(token)
    except ValueError:
        pass
    try:
        return float(token)
    except ValueError:
        pass
    raise LvnetReconstructError(f"cannot parse lvnet literal token: {token!r}")


def parse_lvnet_value(token: str, lv_type: LVType | None) -> ScalarValue:
    """A boundary control's ``default <value>`` text back to its value: a
    ``parse_lvnet_literal``, else -- only for a type whose values are written as
    display text (``is_display_text_type``) or a type the text does not resolve --
    the display text of an array, cluster or other non-scalar value (``[]``,
    ``{'a': 1}``, ``None``) as written. Any other unreadable text is an error, never
    a guess."""
    try:
        return parse_lvnet_literal(token)
    except LvnetReconstructError:
        if token.strip().startswith('"') or not (
            lv_type is None or is_display_text_type(lv_type)
        ):
            raise
        return DisplayText(token.strip())


def is_numeric_literal(text: str) -> bool:
    """A number, alone or followed by the enum or ring item it names (`2 (verify)`)."""
    if _LVNET_NUMBER_ITEM_RE.match(text):
        return True
    try:
        float(text)
        return True
    except ValueError:
        return False


def _control_ref(control: HandleTarget, uid: str | None) -> ControlRef:
    return ControlRef(name=control.name, terminal_uid=uid)


def node_terminal(node_uid: str, token: str) -> NodeTerminal:
    """The reference to the terminal the text names ``token``: an unnamed
    terminal is written as its index, so a token of ASCII digits is that index."""
    if token.isascii() and token.isdigit():
        return NodeTerminal(node_uid=node_uid, name=None, index=int(token))
    return NodeTerminal(node_uid=node_uid, name=token)


def _literal_ref(text: str) -> ConstantRef:
    return ConstantRef(
        constant_uid=None, value_text=text, lvnet_value=text, default_type=None
    )


def parse_source_token(
    text: str, registry: dict[str, HandleTarget]
) -> NetRef | DefaultValue:
    """The reverse of ``netlist._render_lvnet_source``: a rendered
    ``= <driver>``/merge-source VALUE token back to a ``NetRef`` (a net
    reference: node-terminal, boundary control, structural net, or an inlined
    literal) or a ``DefaultValue`` (the drive-position ``(default <Type>)``
    form -- an unwired case-output tunnel/shift-register/feedback init).

    A plain literal token (quoted string / ``True``/``False``/number) is
    reconstructed as a ``ConstantRef`` with no uid and ``lvnet_value`` set
    to the SAME text. A drive-position ``(default <Type>)`` is always an
    unwired default, never a wired constant.
    """
    # Only LEADING whitespace is stripped; a TRAILING space is preserved
    # because it can be part of a real net/terminal NAME (a LabVIEW control
    # literally named ``"Analog Acquisition "``) -- ``_render_lvnet_source``
    # re-emits the stored ``terminal`` verbatim, so stripping it here would
    # lose it on round-trip. The value is extracted raw (no alignment padding
    # trails a driver), so there is no spurious trailing whitespace to shed.
    text = text.lstrip()
    if text == _LVNET_UNWIRED_KEYWORD:
        return DefaultValue(literal="?", type_descriptor="?")
    named, uid = split_id_suffix(text)
    if uid is not None:
        # A control named by its terminal (its label is shared).
        control = registry.get(text)
        if control is None or not control.is_boundary:
            raise LvnetReconstructError(f"{named!r} names no control (id {uid})")
        return _control_ref(control, uid)
    if text.startswith('"'):
        end = scan_quoted_literal(text, 0)
        if end != len(text):
            raise LvnetReconstructError(
                f"trailing text after quoted literal in source: {text!r}"
            )
        control = registry.get(text)
        if control is not None and control.is_boundary:
            return _control_ref(control, None)
        return _literal_ref(text)
    if text in ("True", "False") or is_numeric_literal(text) or is_path_text(text):
        return _literal_ref(text)
    if (
        text.endswith(_LVNET_DEFAULT_CONSTRUCTOR_SUFFIX)
        and len(text) > len(_LVNET_DEFAULT_CONSTRUCTOR_SUFFIX)
        and _LVNET_TERMINAL_SEP not in text
    ):
        # A named type's value with every field at its default (``Type()``).
        return ConstantRef(
            constant_uid=None,
            value_text=text,
            lvnet_value=text,
            default_type=text[: -len(_LVNET_DEFAULT_CONSTRUCTOR_SUFFIX)],
        )
    if _LVNET_TERMINAL_SEP in text:
        handle_part, _, terminal = text.partition(_LVNET_TERMINAL_SEP)
        if terminal.startswith('"'):
            terminal = _unquote_name_token(terminal)
        target = registry.get(handle_part)
        if target is not None and not target.is_constant:
            # ``node_uid`` is the recovered identity: ``_render_lvnet_source``
            # resolves it straight through ``handles.by_uid`` on the way back
            # out (as it does a labeled constant's ``constant_uid``).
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
            value_text=text,
            lvnet_value=None,
            default_type=None,
        )
    if target is not None and target.is_boundary:
        return _control_ref(target, None)
    if target is not None and target.is_feedback:
        return FeedbackRef(target.uid)
    if _LVNET_STRUCTURE_NET_TEXT_RE.match(text):
        raise LvnetReconstructError(f"{text!r} names no Feedback Node")
    # A value the grammar has no literal form for (a cluster or array shown as
    # text): the constant's text.
    return _literal_ref(text)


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
# Types (the reverse of lvnet_type_lossless_def / lvnet_type_ref)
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
) -> set[tuple[str, str]]:
    """The ``(producer uid, terminal)`` of every node output the document names
    as a source: the outputs a wire leaves."""
    sources = [s for item in parsed.body for s in _item_sources(item)]
    sources.extend(d.source for d in parsed.output_drives)
    found: set[tuple[str, str]] = set()
    for text in sources:
        ref = parse_source_token(text, registry)
        if isinstance(ref, NodeTerminal):
            found.add((ref.node_uid, node_terminal_name(ref)))
    return found


def check_shared_references(
    parsed: ParsedLvnet, registry: dict[str, HandleTarget]
) -> None:
    """A label that several controls share is named by terminal wherever a wire
    reads it; terse text names none, so it cannot be read back."""
    counts = Counter(r.name for r in parsed.boundary if r.direction == "in")
    shared = {n for n, k in counts.items() if k > 1}
    if not shared:
        return
    sources = [s for item in parsed.body for s in _item_sources(item)]
    sources.extend(d.source for d in parsed.output_drives)
    for text in sources:
        ref = parse_source_token(text, registry)
        if (
            isinstance(ref, ControlRef)
            and ref.terminal_uid is None
            and ref.name in shared
        ):
            raise LvnetReconstructError(
                f"{ref.name!r} labels several controls and a wire reads it: "
                f"terse text cannot say which; use verbose text, which gives "
                f"each its terminal id"
            )
