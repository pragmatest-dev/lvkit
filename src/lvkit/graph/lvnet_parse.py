"""Round-trip parser for the lvnet text surface (``render_lvnet``).

See ``docs/_internal/design/netlist-language.md`` §2 (skeleton), §3 (the
terminal-line grammar), §4 (the ``=`` binding operator; §4.1 ``; default``),
§5 (the ``wiring_rule`` keyword), §7 (nodes), §8 (structures), §9 (handles
and references) for the
grammar this parses against. The losslessness gate for the whole lvnet
surface is ``parse_lvnet(render_lvnet(module, verbose=True))`` reproducing
``module``'s semantic content -- ``boundary_signature``/``netlist_signature``
are the comparable projections that gate compares.

Increment 1 built the harness on the boundary block only. Increment 2 grew it
to the BODY: node declarations, their terminal lines, net references, and the
CLOSED case/for-loop/while-loop/shift-register/tunnel constructs. Increment 3
(this pass) adds the three families the Phase-1 model had flattened to a
generic scope: ``flat-sequence``/``stacked-sequence``, ``diagram-disable``/
``conditional-disable``/``type-specialization``, and ``event-structure`` --
see ``_parse_labeled_frames``, shared by all three (none of them carry an
output merge to drive, unlike a case frame). A construct genuinely outside
lvnet's §8 vocabulary still raises ``LvnetParseError`` naming it, rather than
guessing a shape.

Phase 4 (graph-identity round-trip) recovers ``ParsedScope.uid`` from a
header's own OPTIONAL trailing `` (id <uid>)`` annotation (``lvnet_
reconstruct.py``'s stronger gate: not just a matching TEXT projection, but
the SAME structure/node identity the original graph carried) -- see
``_split_scope_header_id``.

Parsing is grammar-aware, not regex-guesswork over the whole line: every line
is split on the SAME structural markers ``render_lvnet`` composes it from
(`` : `` opens a type/component clause; `` = `` opens a driver/source clause;
a trailing ``default [<value>]``/`` ; inverted`` clause is peeled off the
right) -- never a single "parse the whole line" regex. Indentation is
tracked exactly (2 spaces per nesting level, per §2) rather than inferred. A
line that doesn't fit this grammar raises ``LvnetParseError`` naming the
exact line, per this project's "never silently skip" rule -- there is no
silent best-effort fallback.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field, replace
from enum import Enum
from typing import Any, NamedTuple

from ..models import DisableStructureKind, LVType, ScalarValue
from .lvnet_drives import (
    frame_drives,
    is_dead_slot,
    loop_condition_drives,
    loop_count_drives,
    structure_input_drives,
)
from .lvnet_grammar import (
    _BLOCK_DIAGRAM_HEADER_LINE,
    _FRONT_PANEL_HEADER_LINE,
    _LVNET_ANNOTATION_SEP,
    _LVNET_BLOCK_OPEN,
    _LVNET_CAPTION_HIDDEN_KEYWORD,
    _LVNET_CAPTION_KEYWORD,
    _LVNET_CLUSTER_OPEN,
    _LVNET_DEFAULT_KEYWORD,
    _LVNET_DEP_FOUND_OPEN,
    _LVNET_DEP_MISSING,
    _LVNET_DEP_PATH_SEP,
    _LVNET_DEP_TYPE_SPEC_RE,
    _LVNET_DISABLE_KEYWORD,
    _LVNET_DRIVER_OP,
    _LVNET_ENUM_OPEN,
    _LVNET_INDENT_WIDTH,
    _LVNET_INPLACE_SCOPE_KEYWORD,
    _LVNET_INSTANCE_KEYWORDS,
    _LVNET_LOOP_CONDITION_TERMINAL,
    _LVNET_LOOP_COUNT_TERMINAL,
    _LVNET_MECH_ACTION_WORDS,
    _LVNET_PANE_INDEX_PREFIX,
    _LVNET_PATTERN_KEYWORD,
    _LVNET_READ_KEYWORD,
    _LVNET_REFERENCE_KEYWORD,
    _LVNET_REFERENCE_TARGET_WORDS,
    _LVNET_RING_OPEN,
    _LVNET_SCOPE_ID_PREFIX,
    _LVNET_SCRIPT_KEYWORDS,
    _LVNET_STARTS_ENABLE_WORDS,
    _LVNET_STARTS_HIDDEN_WORD,
    _LVNET_TERMINAL_SEP,
    _LVNET_TYPE_SEP,
    _LVNET_TYPEDEF_NAV_PREFIX,
    _LVNET_UNREADABLE_MARK,
    _LVNET_UNWIRED_KEYWORD,
    _LVNET_UNWIRED_NOTE_PREFIX,
    _STRUCTURE_WORDS_PATTERN,
    _TYPES_HEADER_LINE,
    _USES_HEADER_LINE,
    LVNET_SETTINGS_BY_KEYWORD,
    _lvnet_tunnel_mode_word,
    split_id_suffix,
)
from .lvnet_quoted import (
    LvnetParseError,
    scan_quoted_literal,
    split_top_level_commas,
    unescape_lvnet_string,
)
from .lvnet_scalar import lvnet_literal_token, lvnet_value_token
from .lvnet_settings import read_header_settings, settings_absent
from .netlist import (
    ConnectorPaneTerminal,
    DefaultValue,
    DependencyKind,
    EtaMerge,
    InPlaceBorderDrive,
    MuMerge,
    NetlistConstant,
    NetlistControlRead,
    NetlistFeedback,
    NetlistIndicatorDrive,
    NetlistInstance,
    NetlistInstanceKind,
    NetlistItem,
    NetlistModule,
    NetlistScope,
)
from .netlist_models import (
    CaseSettings,
    ControlRef,
    FeedbackSettings,
    ForLoopSettings,
    FunctionSettings,
    NodeSettings,
    ReferenceTarget,
    ReferenceTargetKind,
    SharedVariableSettings,
    ShiftRegisterSettings,
    TypeSpecialization,
    WhileLoopSettings,
)
from .netref_text import node_terminal_name
from .render_lvnet import (
    _assign_lvnet_handles,
    _lv_type_comparison_shape,
    _lvnet_ambiguous_named_types,
    _lvnet_case_header,
    _lvnet_component,
    _lvnet_loop_keyword,
    _lvnet_requirement_trailing,
    _LvnetHandles,
    _render_lvnet_source,
    _tunnel_type_label,
    lvnet_item_suffix,
    lvnet_reference_target_token,
    lvnet_source_text,
    lvnet_unwired_trailing,
    pane_default_is_written,
    structure_tunnel_declarations,
)
from .selector_text import RANGE_SEPARATOR, StringRangeText

# lvnet §5's three real dispositions -- ``unknown`` never renders a keyword
# at all (terse and verbose both omit it, see ``_lvnet_requirement_trailing``),
# so it is never a token this parser needs to recognize on a BOUNDARY line
# (node/call-site terminal lines never carry this axis at all this pass).
_REQUIREMENT_WORDS = frozenset({"required", "recommended", "optional"})

_HEADER_RE = re.compile(rf"^vi (.+){_LVNET_BLOCK_OPEN}$")
# The OPTIONAL ``uses :`` dependency-manifest header (§7a) --
# immediately after the ``vi <name> :`` header, before the boundary block
# (see ``_parse_uses_block``). Rendered by ``render_lvnet_uses`` -- reuses
# ``netlist._USES_HEADER_LINE`` directly, never a second hand-spelled copy.
# One dependency entry: 4-space indent, then the kind keyword, then at least
# one space, then the qualified identity (+ optional ``; ./path`` nav).
_USES_ENTRY_RE = re.compile(r"^    (\S+)\s+(.+)$")
# Reuses ``render_lvnet``'s OWN kind enum directly, rather than a second
# hand-maintained word list that could drift from it.
_USES_KIND_WORDS = frozenset(k.value for k in DependencyKind)
# The ``in ``/``out`` terminal-line shape, matched against already
# indent-stripped CONTENT -- reused for every node's own terminal block AND
# (Phase 2) the ``front-panel :`` section's boundary block, both of which
# nest at whatever depth their own header sits at (4 spaces for the
# boundary block, one level deeper than a node's own declaration for a
# node's terminals).
_TERMINAL_CONTENT_RE = re.compile(r"^(in|out)\s+(.+)$")
# Phase 2's unconditional ``@<index>`` trailing column on a boundary
# terminal row (``render_lvnet._lvnet_pane_index_suffix``) -- an ON-PANE
# terminal's connector-pane slot index, always the RIGHTMOST token on the
# line when present (peeled off before requirement/default extraction, see
# ``_split_type_requirement_default``).
_PANE_INDEX_RE = re.compile(rf"^{re.escape(_LVNET_PANE_INDEX_PREFIX)}(\d+)$")
# The same ``@<index>`` token as the LAST whitespace-delimited token of a raw
# line tail -- used to peel it off WITHOUT ``str.split()`` (which would collapse
# a multi-space default VALUE). A quoted value ends with ``"``, so a trailing
# ``@<digits>`` preceded by whitespace is unambiguously the pane-index column.
_PANE_INDEX_TRAILING_RE = re.compile(
    rf"\s{re.escape(_LVNET_PANE_INDEX_PREFIX)}(\d+)\s*$"
)

# The §7 header keywords a node-DECLARATION line can open with (reusing
# ``render_lvnet``'s OWN keyword table directly, rather than a second
# hand-maintained list that could drift from it).
_NODE_KEYWORDS: tuple[str, ...] = tuple(_LVNET_INSTANCE_KEYWORDS.values())

# §8's sequence/disabled/event-structure family headers, as rendered
# verbatim by ``_render_lvnet_sequence_scope``/``_render_lvnet_disabled_scope``/
# ``_render_lvnet_event_scope`` -- recognized so ``_parse_one_item_or_drive``
# can dispatch to the matching parser (see ``_parse_sequence_scope``/
# ``_parse_disabled_scope``/``_parse_event_scope`` below).
_SEQUENCE_SCOPE_HEADERS = frozenset(
    {f"flat-sequence{_LVNET_BLOCK_OPEN}", f"stacked-sequence{_LVNET_BLOCK_OPEN}"}
)
_DISABLED_SCOPE_HEADERS = frozenset(
    {
        f"diagram-disable{_LVNET_BLOCK_OPEN}",
        f"conditional-disable{_LVNET_BLOCK_OPEN}",
        f"type-specialization{_LVNET_BLOCK_OPEN}",
    }
)
_EVENT_SCOPE_HEADER = f"event-structure{_LVNET_BLOCK_OPEN}"
# §8's In-Place-Element-Structure header, as rendered by
# ``_render_lvnet_inplace_scope`` -- a single implicit body (like a loop), no
# ``frame`` sub-headers, no border constructs.
_INPLACE_SCOPE_HEADER = f"{_LVNET_INPLACE_SCOPE_KEYWORD}{_LVNET_BLOCK_OPEN}"

# The OPTIONAL bottom-appendix ``types :`` footnote section header (§10,
# verbose-only) -- immediately after the final boundary-output-drive block,
# at the very end of the document (see ``_parse_types_block``). Rendered by
# ``render_lvnet._render_lvnet_types`` -- reuses ``lvnet_grammar._TYPES_HEADER_LINE``
# directly, never a second hand-spelled copy.


class LvnetUnsupportedConstructError(NotImplementedError):
    """Raised by the MODULE-side ``netlist_signature`` builder if it ever
    meets a ``NetlistScope.kind`` outside the closed set §8 defines (case/
    for/while/sequence/disabled/event) -- kept symmetric with
    ``LvnetParseError`` so a VI exercising a genuinely new construct fails
    LOUDLY on whichever side reaches it first, never silently by producing a
    signature the other side can't match. Unreachable for any construct this
    module currently builds a ``NetlistScope`` for.
    """


def _collapse_padding(text: str) -> str:
    """``text`` with each run of spaces outside a quoted name or literal made
    one space and the ends stripped: the column-alignment padding goes, and a
    quoted name keeps its own spaces (``"triggeredAt  Index (Total)"``)."""
    out: list[str] = []
    i, n = 0, len(text)
    while i < n:
        ch = text[i]
        if ch == '"':
            end = scan_quoted_literal(text, i)
            out.append(text[i:end])
            i = end
        elif ch.isspace():
            while i < n and text[i].isspace():
                i += 1
            out.append(" ")
        else:
            out.append(ch)
            i += 1
    return "".join(out).strip()


def _validate_if_quoted(value: str, line_no: int) -> None:
    """A driver/default/constant VALUE token that (now, md §2.2/§10.3) looks
    like a quoted lvnet string literal must actually BE one, end to end --
    catches a truncated or malformed escape at parse time (loudly) instead
    of it silently surviving as opaque text into ``netlist_signature``.
    Every OTHER token shape (a net identifier, ``True``/``False``, a bare
    number) is untouched -- this only fires when the value's own first
    character is a literal-string open quote.
    """
    if not value.startswith('"'):
        return
    end = scan_quoted_literal(value, 0)
    if end != len(value):
        raise LvnetParseError(
            f"line {line_no}: trailing text after closing quote in value "
            f"token: {value!r}"
        )
    unescape_lvnet_string(value)  # raises LvnetParseError if malformed


# ============================================================
# Boundary block (increment 1)
# ============================================================


@dataclass(frozen=True)
class ParsedBoundaryTerminal:
    """One parsed ``in ``/``out`` boundary line (lvnet §3's terminal-line
    grammar, applied to the VI's own connector pane): ``(name, type,
    direction, requirement, default, index)`` -- the same facts §3 composes a
    terminal line from, minus the ``= <driver>`` clause (§2: a boundary line
    never carries one -- it's the pane CONTRACT, not a wire).

    ``requirement`` is the bare §5 keyword text (``"required"`` /
    ``"recommended"`` / ``"optional"``), or ``None`` when the line carries
    none (terse mode, or an ``unknown``/unresolved wiring rule -- both
    render identically, see ``_lvnet_requirement_trailing``).

    ``default`` is the raw VALUE text following the ``default`` keyword
    (e.g. ``'""'``, ``'"1"'``), the literal string ``"default"`` for the BARE
    keyword (§4.1: a class/refnum type with no literal default), or ``None``
    when the line carries no default clause at all.

    ``index`` is the Phase 2 ``@<index>`` pane-slot column
    (``ConnectorPaneTerminal.index``), or ``None`` when the row carried none
    -- an OFF-PANE front-panel control/indicator (a control/indicator that
    exists on the front panel but isn't wired onto the connector pane, see
    ``render_lvnet._lvnet_pane_index_suffix``).
    ``_parse_front_panel_block`` doesn't otherwise distinguish an on-pane
    row from an off-pane one -- both are just
    ``in``/``out`` lines at the same indent -- so this ``index`` field IS
    the on-pane/off-pane discriminator downstream (``boundary_signature``/
    ``reconstruct_module``).
    """

    name: str
    type: str
    direction: str  # "in" | "out"
    requirement: str | None
    default: str | None
    index: int | None = None
    # The front-panel caption (unescaped text; None when the row has no
    # ``caption`` clause) and whether it is shown (no ``hidden`` marker).
    caption: str | None = None
    caption_visible: bool = False
    # How the control starts: a ``starts-hidden`` word, and the Disabled value of
    # a ``starts-disabled`` (1) / ``starts-grayed-out`` (2) word (0 with neither).
    starts_hidden: bool = False
    enable_state: int = 0
    mechanical_action: int = 0
    # The ` (id <uid>)` after the name, when the label is shared (verbose text).
    uid: str | None = None


def _top_level_word_index(words: list[str], target: str) -> int:
    """Index of the first ``target`` word at brace/bracket DEPTH ZERO, or
    ``-1``. A terminal's ``<Type>`` may now be an inline anonymous composite
    in the capital lossless grammar (``enum{m = 2}`` / ``Cluster{ a : X }``)
    whose OWN tokens include bare ``=``/``default``/``:`` -- those live at
    depth >= 1 and must never be mistaken for the LINE's own ``= <driver>`` /
    ``default`` operator. Depth is accumulated from the words BEFORE each one
    (a brace is counted from the word it sits in, so a
    ``{``/``}`` is its own boundary character within a word), so the
    separator words that open a driver/default clause are seen at depth 0."""
    depth = 0
    for i, w in enumerate(words):
        if depth == 0 and w == target:
            return i
        depth += w.count("{") + w.count("[") - w.count("}") - w.count("]")
    return -1


def _find_top_level_sep(text: str, token: str) -> int:
    """Index of the first ``token`` substring at brace/bracket DEPTH ZERO and
    OUTSIDE any quoted literal in ``text``, or ``-1`` -- the string counterpart of
    ``_top_level_word_index`` for splitters that scan the raw tail (``constant``
    lines) rather than a word list, so an inline ``enum{m = 2}`` type's own ``=``
    or a quoted ``(unreadable "a : b")`` reason can't be mistaken for the line's own
    separator."""
    depth = 0
    in_quote = False
    escaped = False
    i = 0
    end = len(text) - len(token)
    while i <= end:
        c = text[i]
        if in_quote:
            if escaped:
                escaped = False
            elif c == "\\":
                escaped = True
            elif c == '"':
                in_quote = False
        elif c == '"':
            in_quote = True
        elif c in "{[":
            depth += 1
        elif c in "}]":
            depth -= 1
        elif depth == 0 and text.startswith(token, i):
            return i
        i += 1
    return -1


class _BoundaryTail(NamedTuple):
    """The pieces of a BOUNDARY terminal line's post-``:`` tail."""

    type: str
    requirement: str | None
    default: str | None
    caption: str | None
    caption_visible: bool
    index: int | None
    starts_hidden: bool = False
    enable_state: int = 0
    mechanical_action: int = 0


def _split_trailing_caption(raw: str, line_no: int) -> tuple[str, str | None, bool]:
    """Peel a trailing ``caption [hidden] "<text>"`` clause off ``raw`` (the
    tail with ``@<index>`` already removed): ``(rest, caption, visible)``.

    The clause ends with an escaped string literal, so its opening quote is
    found scanning BACKWARD for the first ``"`` preceded by an even number of
    backslashes (``lvnet_literal_token`` escapes every ``"`` and ``\\`` in the
    text). A trailing quoted literal that is not preceded by the ``caption``
    keyword (a ``default "..."`` value) is left untouched."""
    stripped = raw.rstrip()
    if not stripped.endswith('"') or len(stripped) < 2:
        return raw, None, False
    i = len(stripped) - 2
    while i >= 0:
        if stripped[i] == '"':
            backslashes = 0
            j = i - 1
            while j >= 0 and stripped[j] == "\\":
                backslashes += 1
                j -= 1
            if backslashes % 2 == 0:
                break
        i -= 1
    if i < 0:
        return raw, None, False
    before = stripped[:i]
    hidden_marker = f" {_LVNET_CAPTION_KEYWORD} {_LVNET_CAPTION_HIDDEN_KEYWORD} "
    plain_marker = f" {_LVNET_CAPTION_KEYWORD} "
    if before.endswith(hidden_marker):
        rest, visible = before[: -len(hidden_marker)], False
    elif before.endswith(plain_marker):
        rest, visible = before[: -len(plain_marker)], True
    else:
        return raw, None, False
    token = stripped[i:]
    _validate_if_quoted(token, line_no)
    return rest, unescape_lvnet_string(token), visible


def _split_type_requirement_default(
    tail: str, line_no: int, line: str
) -> _BoundaryTail:
    """Split a BOUNDARY terminal line's post-``:`` tail into ``(type,
    requirement, default, caption, index)`` per §3's ``<Type> [<requirement>]
    [default <value>] [caption [hidden] "<text>"] [@<index>]`` order -- no
    ``= <driver>`` clause is ever expected here (§2: the pane is a contract,
    not a wire).

    The ``default`` VALUE is taken as a RAW substring (never
    ``" ".join(split())``) so a multi-space UI status literal survives
    verbatim; the TYPE (and the requirement keyword) lose
    ``_render_term_group``'s column-alignment padding (``_collapse_padding``),
    and a quoted name inside the type keeps its own spaces. Columns are peeled
    right-to-left in ``render_lvnet``'s own append order: ``@<index>``
    (outermost) first, then the ``caption`` clause, then the ``default`` clause
    at brace
    DEPTH ZERO -- a ``<Type>`` never contains the bare word ``default`` (it is
    LVType descriptor syntax, never LabVIEW vocabulary), and a quoted VALUE's
    own ``default``/``@N`` text is shielded by its surrounding quotes.
    """
    if _find_top_level_sep(tail, _LVNET_DRIVER_OP) != -1:
        raise LvnetParseError(
            f"line {line_no}: boundary terminal line must not carry a "
            f"'= <driver>' clause (§2: the pane is a contract, not a wire): "
            f"{line!r}"
        )
    raw = tail
    if not raw.strip():
        raise LvnetParseError(f"line {line_no}: missing type after ':': {line!r}")

    index: int | None = None
    m = _PANE_INDEX_TRAILING_RE.search(raw)
    if m is not None:
        index = int(m.group(1))
        raw = raw[: m.start()]

    if not raw.strip():
        raise LvnetParseError(
            f"line {line_no}: empty type after stripping '@index': {line!r}"
        )

    raw, caption, caption_visible = _split_trailing_caption(raw, line_no)

    default: str | None = None
    def_pos = _find_top_level_sep(raw, f" {_LVNET_DEFAULT_KEYWORD}")
    if def_pos != -1:
        rest = raw[def_pos + 1 :].rstrip()  # drop the separating space + any pad
        raw = raw[:def_pos]
        if rest == _LVNET_DEFAULT_KEYWORD:
            default = _LVNET_DEFAULT_KEYWORD
        else:
            default = rest[len(_LVNET_DEFAULT_KEYWORD) + 1 :]
            _validate_if_quoted(default, line_no)

    type_str = _collapse_padding(raw)
    mech_action = 0
    head, _, last = type_str.rpartition(" ")
    for value, word in _LVNET_MECH_ACTION_WORDS.items():
        if last == word:
            mech_action, type_str = value, head
    enable_state = 0
    head, _, last = type_str.rpartition(" ")
    for value, word in _LVNET_STARTS_ENABLE_WORDS.items():
        if last == word:
            enable_state, type_str = value, head
    starts_hidden = False
    head, _, last = type_str.rpartition(" ")
    if last == _LVNET_STARTS_HIDDEN_WORD:
        starts_hidden, type_str = True, head
    requirement: str | None = None
    head, _, last = type_str.rpartition(" ")
    if last in _REQUIREMENT_WORDS:
        requirement, type_str = last, head

    if not type_str:
        raise LvnetParseError(
            f"line {line_no}: empty type after stripping requirement/default "
            f"keywords: {line!r}"
        )
    return _BoundaryTail(
        type_str,
        requirement,
        default,
        caption,
        caption_visible,
        index,
        starts_hidden,
        enable_state,
        mech_action,
    )


def _split_node_terminal_tail(
    tail: str, line_no: int, line: str
) -> tuple[str, str | None, str | None, bool]:
    """Split a NODE terminal line's post-``:`` tail into ``(type, driver,
    default, inverted)`` -- the node-call counterpart of
    ``_split_type_requirement_default``: every INPUT line carries EXACTLY
    one of ``= <driver>`` / ``default <value>`` (never both, never neither
    -- ``_render_lvnet_instance``'s own invariant), optionally suffixed
    `` ; inverted`` (the spec's form is the §3 setting `inverted=True`); an
    OUTPUT line carries neither. No requirement
    keyword ever appears here (§5).

    The line's own ``= <driver>`` / ``default <value>`` operator is found at
    brace/bracket DEPTH ZERO (so an inline ``enum{m = 2}`` type's own ``=``
    is skipped), and the value after it is taken as a RAW substring -- NEVER
    ``" ".join(split())`` -- so a string literal's or a path's consecutive
    spaces survive verbatim (a multi-space UI status literal; a VI filename
    like ``To and  From String Array.vi`` inside a ``handle::path::uid`` net
    reference). A ``<Type>`` never legitimately contains ``= ``/`` default``
    at depth 0, so the operator is unambiguous even though the value may
    repeat it.
    """
    text = tail
    inverted = False
    inverted_suffix = f"{_LVNET_ANNOTATION_SEP}inverted"
    if text.endswith(inverted_suffix):
        text = text[: -len(inverted_suffix)]
        inverted = True

    driver: str | None = None
    default: str | None = None
    eq_pos = _find_top_level_sep(text, _LVNET_DRIVER_OP)
    unwired_sep = f" {_LVNET_UNWIRED_KEYWORD}"
    un_pos = _find_top_level_sep(text, unwired_sep)
    if un_pos != -1 and (eq_pos == -1 or un_pos < eq_pos):
        type_str = _collapse_padding(text[:un_pos])
        default = text[un_pos + 1 :]
        if default != _LVNET_UNWIRED_KEYWORD and not default.startswith(
            _LVNET_UNWIRED_NOTE_PREFIX
        ):
            raise LvnetParseError(
                f"line {line_no}: after 'unwired' only '; default <value>' may "
                f"follow: {line!r}"
            )
        _validate_if_quoted(default[len(_LVNET_UNWIRED_NOTE_PREFIX) :], line_no)
    elif eq_pos != -1:
        # The type before the operator loses the column-ALIGNMENT padding
        # ``_render_term_group`` inserts (``_collapse_padding``; a quoted name
        # in it keeps its spaces); the driver value after it is raw.
        type_str = _collapse_padding(text[:eq_pos])
        driver = text[eq_pos + len(_LVNET_DRIVER_OP) :]
        if not driver:
            raise LvnetParseError(f"line {line_no}: '=' with no driver value: {line!r}")
        _validate_if_quoted(driver, line_no)
    else:
        type_str = _collapse_padding(text)

    if not type_str:
        raise LvnetParseError(
            f"line {line_no}: empty type after stripping '='/'unwired': {line!r}"
        )
    return type_str, driver, default, inverted


# ============================================================
# Body IR
# ============================================================


@dataclass(frozen=True)
class ParsedTerminalLine:
    """One ``in ``/``out`` terminal line inside a node's own block (§3, the
    node-call form): ``name : type`` plus EXACTLY one of ``driver``
    (`` = <net-or-literal>``) or ``default`` (the unwired clause as written:
    ``unwired`` or ``unwired ; default <value>``), or neither for an OUTPUT
    line. ``inverted`` is the `` ; inverted`` annotation (the spec's form
    is the §3 setting ``inverted=True``).
    """

    name: str
    type: str
    direction: str  # "in" | "out"
    driver: str | None
    default: str | None
    inverted: bool = False


@dataclass(frozen=True)
class ParsedNode:
    """One node declaration (§7): ``<kind> <handle> : <component>`` plus its
    terminal block. ``local-variable`` is NOT one of these -- its ``read``/
    ``write`` shape carries no component and no terminal block, so it parses
    to its own ``ParsedLocalVariable`` instead (see there).

    A ``formula-node`` / ``expression-node`` whose VI stores no formula text
    has no ``component`` (``None``); its header is ``<kind> <handle>``.
    """

    kind: str  # the §7 header keyword, e.g. "subVI", "function"
    handle: str | None
    component: str | None
    # A Compound Arithmetic function's or Shared Variable's ``(<settings>)``; the
    # ``component`` is the header text before them.
    settings: FunctionSettings | SharedVariableSettings | None = None
    terminals: tuple[ParsedTerminalLine, ...] = ()


@dataclass(frozen=True)
class ParsedConstant:
    """``constant <handle> : <Type> = <value>`` (§7) -- a single line, no
    terminal block."""

    handle: str
    type: str
    value: str


@dataclass(frozen=True)
class ParsedLocalVariable:
    """``local-variable <handle> : read`` (a SOURCE) or ``local-variable
    <handle> : write = <source>`` (a SINK) -- §7. A single
    line, no component and no terminal block (the tapped control's own type
    is already spelled at its ``front-panel :`` row, resolved there by
    name -- repeating it here would be redundant)."""

    handle: str
    is_write: bool
    source: str | None = None  # write only; None for a read


@dataclass(frozen=True)
class ParsedVIServerReference:
    """``vi-server-reference <handle> : <target>`` (§7): a Control Reference
    constant, one line with no terminal block."""

    handle: str
    target: ReferenceTarget


@dataclass(frozen=True)
class ParsedGlobalVariable:
    """``global-variable <handle> : read <Global VI>::<control>`` (a SOURCE) or
    ``global-variable <handle> : write <Global VI>::<control> = <source>`` (a
    SINK) -- §7. A single line: the Global VI and the control of it that is read
    or written."""

    handle: str
    is_write: bool
    global_vi: str
    control: str
    source: str | None = None  # write only; None for a read


class DriveKind(Enum):
    """What a ``<structure>_<uid>::<terminal> = <source>`` line drives, read once
    from the terminal's name."""

    STRUCTURE_INPUT = "input"  # `::in<K>` and `::timeout`: a wire into the structure
    EVENT_DYNAMIC = "dynamic"  # `::dynamic`: the Event Structure's dynamic pair
    LOOP_COUNT = "count"  # `::N`: a For Loop's count
    LOOP_CONDITION = "condition"  # `::condition`: a loop's conditional terminal
    SEQUENCE_LOCAL = "local"  # `::local<K>`: a Stacked Sequence local
    OUTPUT = "output"  # `::out<K>`, `::put<K>`: a value the structure passes out


DRIVE_NET_RE = re.compile(
    rf"^(?P<word>{_STRUCTURE_WORDS_PATTERN})_(?P<uid>\d+)"
    rf"{re.escape(_LVNET_TERMINAL_SEP)}(?P<terminal>.+)$"
)
_DRIVE_TERMINAL_KINDS: tuple[tuple[re.Pattern[str], DriveKind], ...] = (
    (re.compile(r"^(?:in\d+|timeout)$"), DriveKind.STRUCTURE_INPUT),
    (re.compile(r"^dynamic$"), DriveKind.EVENT_DYNAMIC),
    (re.compile(rf"^{_LVNET_LOOP_COUNT_TERMINAL}$"), DriveKind.LOOP_COUNT),
    (re.compile(rf"^{_LVNET_LOOP_CONDITION_TERMINAL}$"), DriveKind.LOOP_CONDITION),
    (re.compile(r"^local\d+$"), DriveKind.SEQUENCE_LOCAL),
)


def classify_drive(net: str) -> tuple[DriveKind, str | None]:
    """A structure net's drive kind and the structure's uid (``None`` when the
    net does not read as ``<structure>_<uid>::<terminal>``)."""
    m = DRIVE_NET_RE.match(net)
    if m is None:
        return DriveKind.OUTPUT, None
    terminal = m.group("terminal")
    for pattern, kind in _DRIVE_TERMINAL_KINDS:
        if pattern.match(terminal):
            return kind, m.group("uid")
    return DriveKind.OUTPUT, m.group("uid")


@dataclass(frozen=True)
class ParsedDrive:
    """A bare ``<structure>_<uid>::<terminal> = <source>`` line -- a case
    frame's own contribution to a case-output tunnel, a loop's count or
    condition wire, any structure's output or input tunnel (§8). A drive whose
    sink is a front-panel indicator is a ``ParsedIndicatorDrive``. ``kind`` and
    ``structure_uid`` are read from the net once, here."""

    net: str
    source: str
    kind: DriveKind = DriveKind.OUTPUT
    structure_uid: str | None = None


@dataclass(frozen=True)
class ParsedIndicatorDrive:
    """``<Indicator> = <source>``: the drive line of a front-panel indicator --
    at the end of the diagram, or inside the structure that holds its terminal.
    Its sink is a control name, never a ``<structure>_<uid>::<terminal>`` net."""

    name: str
    source: str
    uid: str | None = None  # the ` (id <uid>)` after the name, when the label is shared


@dataclass(frozen=True)
class ParsedControlRead:
    """``read <Control>``: a control whose terminal sits inside this structure."""

    name: str
    uid: str | None = None


@dataclass(frozen=True)
class ParsedShiftRegister:
    """``shift-register <net> :`` + its ``init``/``each`` lines (§8); a register
    with ``initialized=False`` has no ``init`` line (``init`` is ``None``)."""

    net: str
    init: str | None
    each: str | None
    settings: ShiftRegisterSettings = ShiftRegisterSettings()
    type: str | None = None  # the register's type, after its net


@dataclass(frozen=True)
class ParsedTunnel:
    """``tunnel <net> : <mode> = <source>`` (§8) -- a single line; or, for a
    Conditional tunnel, ``tunnel <net> : <mode> :`` + its ``value``/
    ``condition`` lines."""

    net: str
    mode: str
    source: str
    condition: str | None = None
    type: str | None = None  # the tunnel's type, before its mode


@dataclass(frozen=True)
class ParsedFeedback:
    """``feedback-node <net> (<settings>) :`` + its ``init``/``each`` lines
    (§7); one with ``initialized=False`` has no ``init`` line (``init`` is
    ``None``)."""

    net: str
    settings: FeedbackSettings
    init: str | None
    each: str | None


@dataclass(frozen=True)
class ParsedFrame:
    """One case frame: its (already-quoted, verbatim) display label, its own
    body items, and its own case-output-drive lines (§8: "each frame
    declares what it drives ... inside the frame")."""

    label: str  # kept WITH its surrounding quotes, verbatim as rendered
    body: tuple[ParsedBodyItem, ...] = ()
    drives: tuple[ParsedDrive, ...] = ()
    # Case-scope ONLY (§8's ``"Error", default`` convention -- always
    # ``False`` for the frame-only families, which don't encode this in
    # their header): recovered by ``_parse_case_frame_header`` from the
    # header's trailing/sole ``default`` list entry, matching
    # ``NetlistFrame.is_default`` on the build side so
    # ``lvnet_reconstruct``'s ``GammaCase.frame_key`` lookup (``"default" if
    # is_default else label``) agrees with the original.
    is_default: bool = False
    # Case-scope ONLY: the frame's selector values, unquoted and unescaped, in
    # header order (``NetlistFrame.values`` on the build side). Empty for a pure
    # ``frame default :`` and for the frame-only families.
    values: tuple[str, ...] = ()


@dataclass(frozen=True)
class ParsedScope:
    """A structure (§8) -- every kind is now covered: ``"case"``, the two
    loop kinds (``"for-loop"``/``"while-loop"``), and the three frame-only
    families the Phase-1 model had flattened to a generic scope kind --
    ``"flat-sequence"``/``"stacked-sequence"``, ``"diagram-disable"``/
    ``"conditional-disable"``/``"type-specialization"``, and
    ``"event-structure"``.

    ``case`` and the frame-only families use ``selector`` (case only,
    ``None`` otherwise) + ``frames`` (frame headers + per-frame drives, empty
    for the frame-only families -- see ``_parse_labeled_frames``); a loop
    uses ``body`` directly (its single implicit body, §2) plus its own
    ``shift_registers``/``tunnels`` border constructs (§8), rendered as
    siblings of ``body``'s own items. The two shapes don't overlap in
    practice (a loop's ``frames`` is always empty; every other kind's
    ``body``/``shift_registers``/``tunnels`` are always empty) -- kept as one
    dataclass because all of them are "a structure with a kind and
    contents," not because the fields are meaningful together.
    """

    kind: str  # "case" | "for-loop" | "while-loop" | one of §8's frame-only kinds
    selector: str | None = None  # case only
    frames: tuple[ParsedFrame, ...] = ()  # case + frame-only families
    body: tuple[ParsedBodyItem, ...] = ()  # loop only
    shift_registers: tuple[ParsedShiftRegister, ...] = ()  # loop only
    tunnels: tuple[ParsedTunnel, ...] = ()  # loop only
    # Drive lines of a structure with a single implicit body: a loop's count /
    # conditional-terminal wires, an In Place Element's border inputs.
    drives: tuple[ParsedDrive, ...] = ()
    # Case / Sequence / Disable / Event: the drive lines that open the block
    # before the first frame (wires into the structure that no frame reads).
    inputs: tuple[ParsedDrive, ...] = ()
    # The tunnels the header declares, ``in   in0 : <Type>`` / ``out  out1 : <Type>``.
    declared: tuple[ParsedTerminalLine, ...] = ()
    # The structure's ``(<settings>)`` (a case, a loop); ``None`` for a structure
    # with none.
    settings: CaseSettings | ForLoopSettings | WhileLoopSettings | None = None
    # Phase 4: the header's own OPTIONAL trailing ``(id <uid>)`` annotation
    # (``_LVNET_SCOPE_ID_PREFIX``, verbose-only) -- the structure's real BD
    # uid, recovered by ``_split_scope_header_id`` BEFORE this scope's own
    # header-matching logic ever sees the header content (so every existing
    # ``content == ...``/``content.startswith(...)`` check below keeps
    # working against the header with its id annotation already stripped).
    # ``None`` for a header carrying no such annotation (terse text, or
    # lvnet text rendered before this pass existed) -- ``lvnet_reconstruct.
    # py`` falls back to a net-derived or freshly-minted uid in that case.
    uid: str | None = None


ParsedBodyItem = (
    ParsedNode
    | ParsedScope
    | ParsedFeedback
    | ParsedConstant
    | ParsedLocalVariable
    | ParsedVIServerReference
    | ParsedGlobalVariable
    | ParsedIndicatorDrive
    | ParsedControlRead
)


@dataclass(frozen=True)
class ParsedDependencyTerminal:
    """One parsed inline connector-pane terminal under a ``uses :`` ``subVI``
    entry (lvnet §7a, verbose-only): ``(name, type, direction)`` only -- no
    requirement keyword, no driver/default (``_render_lvnet_dependency_
    interface`` never emits either: this is the dependency's SIGNATURE, not
    a call site's own wiring)."""

    name: str
    type: str
    direction: str  # "in" | "out"


@dataclass(frozen=True)
class ParsedDependency:
    """One parsed ``uses :`` entry (§7a) -- the exact fields
    ``NetlistDependency`` renders: the §7 kind keyword (``subVI``/
    ``typedef``/``class``), the fully-qualified identity, the optional
    ``; ./path`` nav annotation (``None`` when the line carried none), and
    (§7a, verbose-only) the ordered inline connector-pane interface a
    ``subVI`` entry may carry right under its own line -- ``()`` for a
    ``class``/``typedef`` entry, an unresolved ``subVI`` dependency, or
    terse mode (``render_lvnet_uses`` never emits the block there)."""

    kind: str
    qualified: str
    path: str | None = None
    interface: tuple[ParsedDependencyTerminal, ...] = field(default_factory=tuple)
    unreadable: str | None = None
    missing: bool = False
    found: str | None = None
    type_specializations: tuple[TypeSpecialization, ...] = ()


@dataclass(frozen=True)
class ParsedTypeDef:
    """One ``types :`` footnote entry (§10): the lossless structural
    ``def_text`` (``enum{...}``/``Cluster{...}``) and, when the entry carried
    a ``; ./path`` nav suffix, the ``path`` from it (the ``./`` prefix
    removed) -- kept so ``reconstruct_module`` can restore
    ``LVType.typedef_path`` and re-render the exact ``; ./path``."""

    def_text: str
    path: str | None = None


@dataclass(frozen=True)
class ParsedLvnet:
    """The result of parsing an lvnet text: header, the OPTIONAL ``uses :``
    dependency manifest, the Phase 2 ``front-panel :`` section (pattern +
    boundary block), the ``block-diagram :`` body + its trailing
    boundary-output-drive lines, and the OPTIONAL bottom-appendix
    ``types :`` footnote section (§10, verbose-only).

    ``pattern_id`` is ``ConnectorPane.pattern_id`` (the conId) -- ``None``
    when the ``front-panel :`` section carried no ``pattern :`` line (an
    unknown pattern, or no ``front-panel :`` section at all).

    ``types`` maps each NAMED type to its ``ParsedTypeDef`` (the structural
    ``def_text`` plus the optional ``; ./path``) -- ``netlist_signature``'s
    strengthened type comparison resolves a bare by-name type reference
    through this dict (``_parsed_type_ref_shape``), recursively, to compare
    full structure against the module side instead of by-name-vs-by-name;
    ``reconstruct_module`` also reads each entry's ``path``.
    """

    vi_name: str
    uses: tuple[ParsedDependency, ...] = field(default_factory=tuple)
    pattern_id: int | None = None
    boundary: tuple[ParsedBoundaryTerminal, ...] = field(default_factory=tuple)
    body: tuple[ParsedBodyItem, ...] = field(default_factory=tuple)
    output_drives: tuple[ParsedIndicatorDrive, ...] = field(default_factory=tuple)
    types: dict[str, ParsedTypeDef] = field(default_factory=dict)


# ============================================================
# Line-oriented cursor + shared helpers
# ============================================================


class _Cursor:
    """A position into the text's ``splitlines()`` list -- shared by every
    parsing function below so nested constructs (a case frame's own body, a
    node's own terminal block) can consume exactly as many lines as they
    need and hand control back to their caller."""

    __slots__ = ("lines", "pos")

    def __init__(self, lines: list[str], pos: int = 0) -> None:
        self.lines = lines
        self.pos = pos

    @property
    def line_no(self) -> int:
        return self.pos + 1

    def peek(self) -> str | None:
        return self.lines[self.pos] if self.pos < len(self.lines) else None

    def take(self) -> str:
        line = self.lines[self.pos]
        self.pos += 1
        return line


def _indent_len(line: str) -> int:
    return len(line) - len(line.lstrip(" "))


def _expect_kv_line(
    cursor: _Cursor, indent: int, keyword: str, *, required: bool
) -> str | None:
    """Read one ``<keyword> = <value>`` child line (a shift-register's or
    feedback-node's ``init``/``each``) at EXACTLY ``indent`` spaces, or
    return/raise per ``required`` when it's absent."""
    line = cursor.peek()
    prefix = f"{keyword}{_LVNET_DRIVER_OP}"
    if line is None or line.strip() == "" or _indent_len(line) != indent:
        if required:
            raise LvnetParseError(
                f"line {cursor.line_no}: expected a {prefix!r} line, found end of block"
            )
        return None
    content = line[indent:]
    if content == f"{keyword} {_LVNET_UNWIRED_KEYWORD}":
        cursor.take()
        return _LVNET_UNWIRED_KEYWORD
    if not content.startswith(prefix):
        if required:
            raise LvnetParseError(
                f"line {cursor.line_no}: expected {prefix!r}, got {line!r}"
            )
        return None
    cursor.take()
    return content[len(prefix) :]


def _parse_terminal_line(cursor: _Cursor, indent: int) -> ParsedTerminalLine:
    """Read one ``in ``/``out`` terminal line at EXACTLY ``indent`` spaces. Any
    other line is a genuine grammar violation -- raised, never silently skipped."""
    line = cursor.peek()
    assert line is not None
    content = line[indent:]
    m = _TERMINAL_CONTENT_RE.match(content)
    if m is None:
        raise LvnetParseError(
            f"line {cursor.line_no}: expected an 'in '/'out' terminal "
            f"line, got {line!r}"
        )
    line_no = cursor.line_no
    cursor.take()
    direction, rest = m.group(1), m.group(2)
    # Quote-aware ` : ` split: a terminal NAME may be quoted (a control
    # named ``"Image Parameters : Image Type"``), so find the name/type
    # separator OUTSIDE the quoted name, then unquote it.
    sep_idx = _find_first_top_level(rest, _LVNET_TYPE_SEP)
    if sep_idx == -1:
        raise LvnetParseError(
            f"line {line_no}: missing ' : <Type>' clause (§3): {line!r}"
        )
    name = _unquote_name_token(rest[:sep_idx])
    tail = rest[sep_idx + len(_LVNET_TYPE_SEP) :]
    if not name:
        raise LvnetParseError(f"line {line_no}: empty terminal name: {line!r}")
    type_str, driver, default, inverted = _split_node_terminal_tail(
        tail, line_no, line
    )
    return ParsedTerminalLine(
        name=name,
        type=type_str,
        direction=direction,
        driver=driver,
        default=default,
        inverted=inverted,
    )


def _parse_terminal_block(cursor: _Cursor, indent: int) -> list[ParsedTerminalLine]:
    """Read a node's own ``in ``/``out`` terminal block at EXACTLY
    ``indent`` spaces, stopping at the first line that ISN'T one (a dedent,
    or a blank line)."""
    terminals: list[ParsedTerminalLine] = []
    while True:
        line = cursor.peek()
        if line is None or line.strip() == "" or _indent_len(line) != indent:
            break
        terminals.append(_parse_terminal_line(cursor, indent))
    return terminals


def _parse_tunnel_declarations(
    cursor: _Cursor, indent: int
) -> tuple[ParsedTerminalLine, ...]:
    """The ``in   in0 : <Type>`` / ``out  out1 : <Type>`` lines a structure
    declares its tunnels with (§8), ahead of everything else in its block."""
    declared: list[ParsedTerminalLine] = []
    while True:
        line = cursor.peek()
        if (
            line is None
            or line.strip() == ""
            or _indent_len(line) != indent
            or _TERMINAL_CONTENT_RE.match(line[indent:]) is None
        ):
            break
        declared.append(_parse_terminal_line(cursor, indent))
    return tuple(declared)


# ============================================================
# Body item parsing
# ============================================================


def _parse_node(
    cursor: _Cursor, indent: int, kw: str, content: str, line_no: int
) -> ParsedNode:
    rest = content[len(kw) + 1 :]
    sep_idx = rest.find(_LVNET_TYPE_SEP)
    component: str | None
    if sep_idx != -1:
        handle = rest[:sep_idx]
        component = rest[sep_idx + len(_LVNET_TYPE_SEP) :]
    elif kw in _LVNET_SCRIPT_KEYWORDS:
        handle, component = rest, None
    else:
        raise LvnetParseError(
            f"line {line_no}: node declaration missing ' : <component>' "
            f"(§7): {content!r}"
        )
    if not handle or " " in handle:
        raise LvnetParseError(
            f"line {line_no}: node handle must be a single space-free "
            f"token (§7/§9): {content!r}"
        )
    settings: NodeSettings | None = None
    if component is not None and kw in LVNET_SETTINGS_BY_KEYWORD:
        component, settings = read_header_settings(
            kw, component, f"line {line_no}: {content!r}"
        )
        if settings is None:
            settings = settings_absent(LVNET_SETTINGS_BY_KEYWORD[kw])
    assert settings is None or isinstance(
        settings, FunctionSettings | SharedVariableSettings
    )
    terminals = _parse_terminal_block(cursor, indent + _LVNET_INDENT_WIDTH)
    return ParsedNode(
        kind=kw,
        handle=handle,
        component=component,
        settings=settings,
        terminals=tuple(terminals),
    )


def _parse_local_variable(content: str, line_no: int) -> ParsedLocalVariable:
    """``local-variable <handle> : read`` / ``local-variable <handle> :
    write = <source>`` (§7) -- a single line, no cursor
    consumption (unlike ``_parse_node``, there is no following terminal
    block to read)."""
    rest = content[len("local-variable ") :]
    sep_idx = rest.find(_LVNET_TYPE_SEP)
    if sep_idx == -1:
        raise LvnetParseError(
            f"line {line_no}: local-variable declaration missing "
            f"' : read'/' : write = <source>' (§7): {content!r}"
        )
    handle = rest[:sep_idx]
    tail = rest[sep_idx + len(_LVNET_TYPE_SEP) :]
    if not handle or " " in handle:
        raise LvnetParseError(
            f"line {line_no}: local-variable handle must be a single "
            f"space-free token (§7/§9): {content!r}"
        )
    if tail == "read":
        return ParsedLocalVariable(handle=handle, is_write=False)
    write_prefix = f"write{_LVNET_DRIVER_OP}"
    if tail == f"write {_LVNET_UNWIRED_KEYWORD}":
        return ParsedLocalVariable(
            handle=handle, is_write=True, source=_LVNET_UNWIRED_KEYWORD
        )
    if not tail.startswith(write_prefix):
        raise LvnetParseError(
            f"line {line_no}: local-variable must be ' : read' or "
            f"' : write = <source>' (§7): {content!r}"
        )
    source = tail[len(write_prefix) :]
    if not source:
        raise LvnetParseError(
            f"line {line_no}: local-variable write has an empty source: {content!r}"
        )
    return ParsedLocalVariable(handle=handle, is_write=True, source=source)


def _parse_vi_server_reference(content: str, line_no: int) -> ParsedVIServerReference:
    """``vi-server-reference <handle> : <target>`` (§7) -- a single line."""
    rest = content[len(_LVNET_REFERENCE_KEYWORD) + 1 :]
    sep_idx = rest.find(_LVNET_TYPE_SEP)
    handle = rest[:sep_idx] if sep_idx != -1 else ""
    if not handle or " " in handle:
        raise LvnetParseError(
            f"line {line_no}: expected 'vi-server-reference <handle> : <target>' "
            f"with a single space-free handle (§7): {content!r}"
        )
    text, uid = split_id_suffix(rest[sep_idx + len(_LVNET_TYPE_SEP) :])
    for kind, word in _LVNET_REFERENCE_TARGET_WORDS.items():
        if text == word:
            return ParsedVIServerReference(handle, ReferenceTarget(kind))
    name = _unquote_name_token(text)
    if not name:
        raise LvnetParseError(
            f"line {line_no}: a vi-server-reference needs a target (§7): {content!r}"
        )
    return ParsedVIServerReference(
        handle,
        ReferenceTarget(
            ReferenceTargetKind.CONTROL, ControlRef(name=name, terminal_uid=uid)
        ),
    )


def _split_global_target(text: str, line_no: int) -> tuple[str, str, str]:
    """``<Global VI>::<control>`` at the start of ``text`` -> ``(global_vi,
    control, rest)``: each half bare, or double-quoted (a quoted half ends at its
    closing quote; a bare Global VI ends at the first ``::``). The control is a
    quoted token or, bare, runs to the first `` = `` (a bare name never holds one,
    §4) -- ``rest`` is what follows it."""
    if text.startswith('"'):
        end = scan_quoted_literal(text, 0)
        global_vi = unescape_lvnet_string(text[:end])
        after = text[end:]
    else:
        sep = text.find(_LVNET_TERMINAL_SEP)
        if sep == -1:
            raise LvnetParseError(
                f"line {line_no}: global-variable target missing "
                f"'<Global VI>{_LVNET_TERMINAL_SEP}<control>' (§7): {text!r}"
            )
        global_vi = text[:sep]
        after = text[sep:]
    if not after.startswith(_LVNET_TERMINAL_SEP):
        raise LvnetParseError(
            f"line {line_no}: global-variable target missing "
            f"'{_LVNET_TERMINAL_SEP}' after the Global VI name (§7): {text!r}"
        )
    after = after[len(_LVNET_TERMINAL_SEP) :]
    if after.startswith('"'):
        end = scan_quoted_literal(after, 0)
        control = unescape_lvnet_string(after[:end])
        rest = after[end:]
    else:
        sep = after.find(_LVNET_DRIVER_OP)
        control, rest = (after, "") if sep == -1 else (after[:sep], after[sep:])
    if not global_vi or not control:
        raise LvnetParseError(
            f"line {line_no}: global-variable target has an empty name (§7): {text!r}"
        )
    return global_vi, control, rest


@dataclass(frozen=True)
class SharedVariableComponent:
    """A ``shared-variable`` header's component, split: the library (``None``
    when the node's library is not recorded), the variable name, ``read`` or
    ``write``, and why the library link was unreadable (``None`` when it was read)."""

    library: str | None
    variable: str
    access: str
    library_unreadable: str | None = None


def _first_unquoted_type_sep(text: str) -> int:
    """Index of the first `` : `` outside a quoted name token (a token opens a
    quote only at the start of the text or right after ``::``), or ``-1``."""
    i = 0
    while i < len(text):
        if text[i] == '"' and (i == 0 or text[:i].endswith(_LVNET_TERMINAL_SEP)):
            i = scan_quoted_literal(text, i)
        elif text.startswith(_LVNET_TYPE_SEP, i):
            return i
        else:
            i += 1
    return -1


def _split_shared_variable_access(
    rest: str, component: str
) -> tuple[str, str | None]:
    """``read`` / ``write`` followed by an optional ``(unreadable "<reason>")`` mark
    -> ``(access, unreadable reason)``."""
    error = LvnetParseError(
        f"shared-variable component must be '<library>::<variable name> : read'"
        f" or '<library>::<variable name> : write', then an optional "
        f"'(unreadable \"<reason>\")' (§7): {component!r}"
    )
    for access in ("read", "write"):
        if rest == access:
            return access, None
        if rest.startswith(f"{access} ("):
            mark = rest[len(access) + 1 :]
            break
    else:
        raise error
    prefix = f"({_LVNET_UNREADABLE_MARK} "
    if not mark.startswith(prefix + '"'):
        raise error
    end = scan_quoted_literal(mark, len(prefix))
    if mark[end:] != ")":
        raise error
    return access, unescape_lvnet_string(mark[len(prefix) : end])


def split_shared_variable_component(component: str) -> SharedVariableComponent:
    """A ``shared-variable`` header's ``<library>::<variable name> : <read|write>``
    component (the ``<library>::`` half is absent for a node whose library the VI
    does not record, and a trailing attribute may follow ``read``/``write``).
    Each name is a name token (§2.2), bare or quoted; a quoted library ends at its
    closing quote, a bare one at the first ``::``; ``read``/``write`` is what
    follows the first `` : `` outside a quoted name."""
    sep_at = _first_unquoted_type_sep(component)
    if sep_at == -1:
        raise LvnetParseError(
            f"shared-variable component must be '<library>::<variable name> : read'"
            f" or '<library>::<variable name> : write' (§7): {component!r}"
        )
    target = component[:sep_at]
    access, unreadable = _split_shared_variable_access(
        component[sep_at + len(_LVNET_TYPE_SEP) :], component
    )
    if target.startswith('"'):
        end = scan_quoted_literal(target, 0)
        first, after = unescape_lvnet_string(target[:end]), target[end:]
    else:
        sep_at = target.find(_LVNET_TERMINAL_SEP)
        if sep_at == -1:
            first, after = target, ""
        else:
            first, after = target[:sep_at], target[sep_at:]
    if not after:
        return SharedVariableComponent(None, first, access, unreadable)
    if not after.startswith(_LVNET_TERMINAL_SEP):
        raise LvnetParseError(
            f"shared-variable library must be followed by '{_LVNET_TERMINAL_SEP}' "
            f"(§7): {component!r}"
        )
    variable = _unquote_name_token(after[len(_LVNET_TERMINAL_SEP) :])
    if not first or not variable:
        raise LvnetParseError(
            f"shared-variable target has an empty name (§7): {component!r}"
        )
    return SharedVariableComponent(first, variable, access, unreadable)


def _parse_global_variable(content: str, line_no: int) -> ParsedGlobalVariable:
    """``global-variable <handle> : read <Global VI>::<control>`` / ``global-
    variable <handle> : write <Global VI>::<control> = <source>`` (§7)."""
    rest = content[len("global-variable ") :]
    sep_idx = rest.find(_LVNET_TYPE_SEP)
    if sep_idx == -1:
        raise LvnetParseError(
            f"line {line_no}: global-variable declaration missing "
            f"' : read <Global VI>::<control>' or ' : write <Global VI>::<control> "
            f"= <source>' (§7): {content!r}"
        )
    handle = rest[:sep_idx]
    tail = rest[sep_idx + len(_LVNET_TYPE_SEP) :]
    if not handle or " " in handle:
        raise LvnetParseError(
            f"line {line_no}: global-variable handle must be a single "
            f"space-free token (§7/§9): {content!r}"
        )
    if tail.startswith("read "):
        global_vi, control, trailing = _split_global_target(tail[5:], line_no)
        if trailing:
            raise LvnetParseError(
                f"line {line_no}: unexpected text after a global-variable read "
                f"(§7): {content!r}"
            )
        return ParsedGlobalVariable(
            handle=handle, is_write=False, global_vi=global_vi, control=control
        )
    if not tail.startswith("write "):
        raise LvnetParseError(
            f"line {line_no}: global-variable must be ' : read ...' or "
            f"' : write ... = <source>' (§7): {content!r}"
        )
    global_vi, control, trailing = _split_global_target(tail[6:], line_no)
    if trailing == f" {_LVNET_UNWIRED_KEYWORD}":
        return ParsedGlobalVariable(
            handle=handle,
            is_write=True,
            global_vi=global_vi,
            control=control,
            source=_LVNET_UNWIRED_KEYWORD,
        )
    if not trailing.startswith(_LVNET_DRIVER_OP):
        raise LvnetParseError(
            f"line {line_no}: global-variable write needs '= <source>' or "
            f"'unwired' (§7): {content!r}"
        )
    source = trailing[len(_LVNET_DRIVER_OP) :]
    if not source:
        raise LvnetParseError(
            f"line {line_no}: global-variable write has an empty source: {content!r}"
        )
    _validate_if_quoted(source, line_no)
    return ParsedGlobalVariable(
        handle=handle,
        is_write=True,
        global_vi=global_vi,
        control=control,
        source=source,
    )


def _parse_constant_line(content: str, line_no: int) -> ParsedConstant:
    """``constant <handle> : <Type> = <value>`` (§7). The ``= <value>``
    separator is found at brace DEPTH ZERO (``_find_top_level_sep``): a
    ``<Type>`` that is an inline anonymous ``enum{m = 2}`` carries its own
    ``=`` tokens, so a naive first-``" = "`` would split inside the type --
    the first DEPTH-ZERO match is always the real operator, regardless of
    what the (possibly quoted, md §2.2/§10.3) value afterward contains."""
    rest = content[len("constant ") :]
    sep_idx = rest.find(_LVNET_TYPE_SEP)
    if sep_idx == -1:
        raise LvnetParseError(
            f"line {line_no}: constant line missing ' : <Type>' (§7): {content!r}"
        )
    handle = rest[:sep_idx]
    tail = rest[sep_idx + len(_LVNET_TYPE_SEP) :]
    eq_idx = _find_top_level_sep(tail, _LVNET_DRIVER_OP)
    if eq_idx == -1:
        raise LvnetParseError(
            f"line {line_no}: constant line missing ' = <value>' (§7): {content!r}"
        )
    value = tail[eq_idx + len(_LVNET_DRIVER_OP) :]
    _validate_if_quoted(value, line_no)
    return ParsedConstant(handle=handle, type=tail[:eq_idx], value=value)


class _RegisterBlock(NamedTuple):
    """A register header's net, its settings and its ``init`` / ``each`` lines."""

    net: str
    settings: NodeSettings
    init: str | None
    each: str | None
    type: str | None = None


def _parse_register_block(
    cursor: _Cursor, indent: int, keyword: str, content: str, line_no: int
) -> _RegisterBlock:
    """``<keyword> <net> (<settings>) :`` + its ``init`` / ``each`` lines, for a
    ``feedback-node`` (§7) or a ``shift-register`` (§8). The settings'
    ``initialized`` says whether an ``init`` line is there: a register with an
    unwired initializer has none."""
    where = f"line {line_no}: {content!r}"
    rest = content[len(keyword) + 1 :]
    if not rest.endswith(_LVNET_BLOCK_OPEN):
        raise LvnetParseError(f"{where}: {keyword} header must end with ' :'")
    head, settings = read_header_settings(
        keyword, rest[: -len(_LVNET_BLOCK_OPEN)], where
    )
    # A shift register states its type after its net (``<net> : <Type>``).
    net, type_sep, type_text = head.partition(_LVNET_TYPE_SEP)
    declared_type = _collapse_padding(type_text) if type_sep else None
    if settings is None:
        settings = settings_absent(LVNET_SETTINGS_BY_KEYWORD[keyword])
    if settings is None:
        raise LvnetParseError(f"{where}: {keyword} header needs its '(<settings>)'")
    assert isinstance(settings, FeedbackSettings | ShiftRegisterSettings)
    child_indent = indent + _LVNET_INDENT_WIDTH
    init = _expect_kv_line(cursor, child_indent, "init", required=settings.initialized)
    if not settings.initialized and init is not None:
        raise LvnetParseError(f"{where}: an uninitialized {keyword} has no 'init' line")
    each = _expect_kv_line(cursor, child_indent, "each", required=False)
    return _RegisterBlock(net, settings, init, each, declared_type)


def _parse_feedback(
    cursor: _Cursor, indent: int, content: str, line_no: int
) -> ParsedFeedback:
    net, settings, init, each, _ = _parse_register_block(
        cursor, indent, "feedback-node", content, line_no
    )
    assert isinstance(settings, FeedbackSettings)
    return ParsedFeedback(net=net, settings=settings, init=init, each=each)


def _parse_shift_register(
    cursor: _Cursor, body_indent: int, content: str, line_no: int
) -> ParsedShiftRegister:
    net, settings, init, each, declared_type = _parse_register_block(
        cursor, body_indent, "shift-register", content, line_no
    )
    assert isinstance(settings, ShiftRegisterSettings)
    return ParsedShiftRegister(
        net=net, init=init, each=each, settings=settings, type=declared_type
    )


def _split_tunnel_type(head: str) -> tuple[str | None, str]:
    """``(<Type>, <mode>)`` of a tunnel's text between its net's `` : `` and its
    driver: the mode is the last word, the type is everything before it."""
    type_text, sep, mode = head.rpartition(" ")
    if not sep:
        return None, head
    return _collapse_padding(type_text), mode


def _parse_tunnel(
    cursor: _Cursor, body_indent: int, content: str, line_no: int
) -> ParsedTunnel:
    rest = content[len("tunnel ") :]
    sep_idx = rest.find(_LVNET_TYPE_SEP)
    if sep_idx == -1:
        raise LvnetParseError(
            f"line {line_no}: tunnel line missing ' : <Type> <mode>' (§8): {content!r}"
        )
    net = rest[:sep_idx]
    tail = rest[sep_idx + len(_LVNET_TYPE_SEP) :]
    eq_idx = _find_top_level_sep(tail, _LVNET_DRIVER_OP)
    unwired_suffix = f" {_LVNET_UNWIRED_KEYWORD}"
    if eq_idx == -1 and tail.endswith(_LVNET_BLOCK_OPEN):
        # A Conditional tunnel's block: its value, then its condition.
        child_indent = body_indent + _LVNET_INDENT_WIDTH
        value = _expect_kv_line(cursor, child_indent, "value", required=True)
        assert value is not None
        condition = _expect_kv_line(cursor, child_indent, "condition", required=False)
        tunnel_type, mode = _split_tunnel_type(tail[: -len(_LVNET_BLOCK_OPEN)])
        return ParsedTunnel(
            net=net, mode=mode, source=value, condition=condition, type=tunnel_type
        )
    if eq_idx == -1 and tail.endswith(unwired_suffix):
        tunnel_type, mode = _split_tunnel_type(tail[: -len(unwired_suffix)])
        return ParsedTunnel(
            net=net, mode=mode, source=_LVNET_UNWIRED_KEYWORD, type=tunnel_type
        )
    if eq_idx == -1:
        raise LvnetParseError(
            f"line {line_no}: tunnel line missing ' = <source>' (§8): {content!r}"
        )
    tunnel_type, mode = _split_tunnel_type(tail[:eq_idx])
    return ParsedTunnel(
        net=net,
        mode=mode,
        source=tail[eq_idx + len(_LVNET_DRIVER_OP) :],
        type=tunnel_type,
    )


def _split_scope_header_id(content: str) -> tuple[str, str | None]:
    """Split OFF an OPTIONAL trailing `` (id <uid>)`` structure-identity
    annotation (§8, Phase 4, verbose-only) from a scope-header line's
    content, immediately before its block-opening `` :`` -- the exact
    reverse of ``render_lvnet._lvnet_scope_id_suffix``. Returns the REDUCED
    content, as if the annotation had never been there (so every existing
    header-matching branch in ``_parse_one_item_or_drive`` -- and every
    kind-specific parser's own header slicing below it -- keeps working
    completely unchanged), plus the recovered uid (``None`` when the line
    carries no such annotation: not a parse error, just a header rendered
    terse, or by a build of ``render_lvnet`` that predates this pass).

    A false-positive strip is not a realistic risk: every real scope header
    this could ever be called on is either a fixed keyword (``for-loop
    :``/``while-loop :``/the frame-only families' own headers) or a ``case
    <selector> :`` line whose selector is always a single space-free net
    token (§9) -- never itself containing literal `` (id <digits>)`` text.
    """
    if not content.endswith(_LVNET_BLOCK_OPEN):
        return content, None
    body = content[: -len(_LVNET_BLOCK_OPEN)]
    if not body.endswith(")"):
        return content, None
    open_idx = body.rfind(_LVNET_SCOPE_ID_PREFIX)
    if open_idx == -1:
        return content, None
    uid = body[open_idx + len(_LVNET_SCOPE_ID_PREFIX) : -1]
    if not uid.isdigit():
        return content, None
    return body[:open_idx] + _LVNET_BLOCK_OPEN, uid


_LOOP_KEYWORDS = ("for-loop", "while-loop")


def _split_loop_header(
    content: str, line_no: int
) -> tuple[str, ForLoopSettings | WhileLoopSettings] | None:
    """A loop header's ``(keyword, settings)``, or ``None`` when ``content`` is not
    a loop header. A header with no ``(<settings>)`` group has every setting at its
    default; a While Loop has a setting with none (``stop``), so it must have one."""
    if not content.endswith(_LVNET_BLOCK_OPEN):
        return None
    body = content[: -len(_LVNET_BLOCK_OPEN)]
    keyword = body.split(" ", 1)[0]
    if keyword not in _LOOP_KEYWORDS:
        return None
    where = f"line {line_no}: {content!r}"
    head, settings = read_header_settings(keyword, body, where)
    if settings is None:
        settings = settings_absent(LVNET_SETTINGS_BY_KEYWORD[keyword])
    if head != keyword or settings is None:
        raise LvnetParseError(
            f"{where}: a {keyword} header is '{keyword}' with its '(<settings>)', "
            f"nothing else"
        )
    assert isinstance(settings, ForLoopSettings | WhileLoopSettings)
    return keyword, settings


def _parse_loop_scope(
    cursor: _Cursor,
    indent: int,
    kind: str,
    settings: ForLoopSettings | WhileLoopSettings,
    uid: str | None,
) -> ParsedScope:
    body_indent = indent + _LVNET_INDENT_WIDTH
    declared = _parse_tunnel_declarations(cursor, body_indent)
    body, drives = _parse_items(
        cursor, body_indent, stop_prefixes=("shift-register ", "tunnel ")
    )
    shift_registers: list[ParsedShiftRegister] = []
    tunnels: list[ParsedTunnel] = []
    while True:
        line = cursor.peek()
        if line is None or line.strip() == "" or _indent_len(line) != body_indent:
            break
        line_content = line[body_indent:]
        cur_line_no = cursor.line_no
        if line_content.startswith("shift-register "):
            cursor.take()
            shift_registers.append(
                _parse_shift_register(cursor, body_indent, line_content, cur_line_no)
            )
        elif line_content.startswith("tunnel "):
            cursor.take()
            tunnels.append(
                _parse_tunnel(cursor, body_indent, line_content, cur_line_no)
            )
        else:
            break
    return ParsedScope(
        kind=kind,
        body=tuple(body),
        shift_registers=tuple(shift_registers),
        tunnels=tuple(tunnels),
        drives=tuple(drives),
        declared=declared,
        settings=settings,
        uid=uid,
    )


_LVNET_CASE_DEFAULT_SUFFIX = f", {_LVNET_DEFAULT_KEYWORD}"


def _parse_case_frame_header(
    header: str, frame_line_no: int, frame_line: str
) -> tuple[str, tuple[str, ...], bool]:
    """Split one case-frame header's post-``frame ``, pre-``` :``` text into
    ``(label, values, is_default)`` (§8 -- ``_lvnet_case_frame_header``'s exact
    inverse): a comma list of quoted values, then the bare keyword ``default``
    as the list's last (or only) entry.

    - ``frame default :`` -- a pure default frame with no value of its own;
      ``label`` is the ``"Default"`` sentinel and ``values`` is empty.
    - ``frame "A", "B" :`` -- a plain frame; ``label`` is the quoted list
      verbatim and ``values`` the unescaped values.
    - ``frame "Error", default :`` -- a frame that catches values AND is the
      default (the Error-cluster case).

    Values are scanned one quoted literal at a time (honoring ``\\``-escapes
    via ``scan_quoted_literal``), so a string value may itself contain
    ``", default"``.
    """
    error = LvnetParseError(
        f"line {frame_line_no}: expected 'frame \"<value>\"[, \"<value>\"]"
        f"[, default] :' or 'frame default :' inside a case scope (§8), "
        f"got {frame_line!r}"
    )
    values: list[str] = []
    pos = 0
    while True:
        if header[pos:] == _LVNET_DEFAULT_KEYWORD:
            label = header[:pos].removesuffix(", ") or "Default"
            return label, tuple(values), True
        start: str | None = None
        if header.startswith('"', pos):
            end = scan_quoted_literal(header, pos)
            start = unescape_lvnet_string(header[pos:end])
            pos = end
        elif not header.startswith(RANGE_SEPARATOR + '"', pos):
            raise error
        if header.startswith(RANGE_SEPARATOR, pos):
            pos += len(RANGE_SEPARATOR)
            finish: str | None = None
            if header.startswith('"', pos):
                end = scan_quoted_literal(header, pos)
                finish = unescape_lvnet_string(header[pos:end])
                pos = end
            values.append(StringRangeText(start, finish))
        else:
            values.append(start or "")
        if pos == len(header):
            return header, tuple(values), False
        if not header.startswith(", ", pos):
            raise error
        pos += 2


def _split_trailing_default(header: str) -> tuple[str, bool]:
    """Peel an optional trailing ``, default`` marker (§8) off a frame
    header, returning ``(label, is_default)`` for the frame-only families
    (``_parse_labeled_frames``: sequence/disabled/event, whose labels may be
    BARE -- ``Enabled``, ``[0]`` -- or quoted).

    A plain suffix strip is exact for BOTH, and -- unlike a quote-literal
    scan -- never chokes on an event label whose OWN text embeds raw quotes
    (``"[2] "Abort": Value Change"``, a real corpus label): a QUOTED label
    always ends with its closing ``"``, so a genuine trailing marker
    (appended AFTER the quote by ``_render_lvnet_disabled_scope``) is exactly
    a header ending in ``", default"`` -- never confused with a ``, default``
    occurring INSIDE the quotes (which is followed by that closing ``"``); a BARE label
    (``Enabled``/``[0]``) is a comma-free token, so the same check is exact."""
    if header.endswith(_LVNET_CASE_DEFAULT_SUFFIX):
        return header[: -len(_LVNET_CASE_DEFAULT_SUFFIX)], True
    return header, False


def _parse_case_scope(
    cursor: _Cursor, indent: int, content: str, line_no: int, uid: str | None
) -> ParsedScope:
    selector, settings = read_header_settings(
        "case",
        content[len("case ") : -len(_LVNET_BLOCK_OPEN)],
        f"line {line_no}: {content!r}",
    )
    if settings is None:
        settings = settings_absent(CaseSettings)
    assert isinstance(settings, CaseSettings)
    frame_indent = indent + _LVNET_INDENT_WIDTH
    body_indent = indent + _LVNET_INDENT_WIDTH * 2
    declared, inputs = _parse_block_inputs(cursor, frame_indent)
    frames: list[ParsedFrame] = []
    while True:
        line = cursor.peek()
        if line is None or line.strip() == "" or _indent_len(line) != frame_indent:
            break
        frame_line_no = cursor.line_no
        frame_line = cursor.take()
        frame_content = frame_line[frame_indent:]
        if not (
            frame_content.startswith("frame ")
            and frame_content.endswith(_LVNET_BLOCK_OPEN)
        ):
            raise LvnetParseError(
                f"line {frame_line_no}: expected 'frame \"<value>\"[, default] :' "
                f"or 'frame default :' inside a case scope (§8), got {frame_line!r}"
            )
        header = frame_content[len("frame ") : -len(_LVNET_BLOCK_OPEN)]
        label, values, is_default = _parse_case_frame_header(
            header, frame_line_no, frame_line
        )
        items, drives = _parse_items(cursor, body_indent)
        frames.append(
            ParsedFrame(
                label=label,
                body=tuple(items),
                drives=tuple(drives),
                is_default=is_default,
                values=values,
            )
        )
    if not frames:
        raise LvnetParseError(
            f"line {line_no}: case scope has no frames (§8): {content!r}"
        )
    return ParsedScope(
        kind="case",
        selector=selector,
        frames=tuple(frames),
        inputs=tuple(inputs),
        declared=declared,
        settings=settings,
        uid=uid,
    )


def _parse_block_inputs(
    cursor: _Cursor, frame_indent: int
) -> tuple[tuple[ParsedTerminalLine, ...], list[ParsedDrive]]:
    """The lines that open a frame-bearing structure's block ahead of its first
    ``frame`` header: its tunnel declarations, then the drive lines of the wires
    into the structure that no frame reads."""
    declared = _parse_tunnel_declarations(cursor, frame_indent)
    inputs: list[ParsedDrive] = []
    while True:
        line = cursor.peek()
        if line is None or line.strip() == "" or _indent_len(line) != frame_indent:
            break
        content = line[frame_indent:]
        if content.startswith("frame "):
            break
        drive = _parse_drive_line(content, cursor.line_no)
        if not isinstance(drive, ParsedDrive):
            break
        cursor.take()
        inputs.append(drive)
    return declared, inputs


def _parse_labeled_frames(
    cursor: _Cursor,
    frame_indent: int,
    body_indent: int,
) -> tuple[tuple[ParsedTerminalLine, ...], list[ParsedDrive], list[ParsedFrame]]:
    """Parse the opening input lines and a run of ``frame <label> :`` blocks (§8)
    at EXACTLY ``frame_indent`` spaces -- shared by the sequence/disabled/event-
    structure families (``_parse_sequence_scope``/``_parse_disabled_scope``/
    ``_parse_event_scope``), unlike ``_parse_case_scope`` which requires its
    label to be quoted: these families render some labels bare (``[0]``,
    ``Enabled``) and some quoted (a Conditional Disable symbol condition, an
    event label) -- so ``label`` is kept VERBATIM, quotes and all, exactly as
    ``_parse_case_scope`` already does for its own (always-quoted) labels.
    A frame ends with the ``net = source`` drive lines of what it passes out.
    """
    declared, inputs = _parse_block_inputs(cursor, frame_indent)
    frames: list[ParsedFrame] = []
    while True:
        line = cursor.peek()
        if line is None or line.strip() == "" or _indent_len(line) != frame_indent:
            break
        frame_line_no = cursor.line_no
        frame_line = cursor.take()
        frame_content = frame_line[frame_indent:]
        if not (
            frame_content.startswith("frame ")
            and frame_content.endswith(_LVNET_BLOCK_OPEN)
        ):
            raise LvnetParseError(
                f"line {frame_line_no}: expected 'frame <label> :' (§8), "
                f"got {frame_line!r}"
            )
        header = frame_content[len("frame ") : -len(_LVNET_BLOCK_OPEN)]
        label, is_default = _split_trailing_default(header)
        items, drives = _parse_items(cursor, body_indent)
        frames.append(
            ParsedFrame(
                label=label,
                body=tuple(items),
                drives=tuple(drives),
                is_default=is_default,
            )
        )
    return declared, inputs, frames


def _parse_sequence_scope(
    cursor: _Cursor, indent: int, content: str, line_no: int, uid: str | None
) -> ParsedScope:
    """``flat-sequence :`` / ``stacked-sequence :`` (§8) -- ``frame [i] :``
    per frame, matching ``_render_lvnet_sequence_scope`` exactly."""
    kind = "flat-sequence" if content == "flat-sequence :" else "stacked-sequence"
    declared, inputs, frames = _parse_labeled_frames(
        cursor,
        indent + _LVNET_INDENT_WIDTH,
        indent + _LVNET_INDENT_WIDTH * 2,
    )
    if not frames:
        raise LvnetParseError(
            f"line {line_no}: {kind} scope has no frames (§8): {content!r}"
        )
    return ParsedScope(
        kind=kind,
        frames=tuple(frames),
        inputs=tuple(inputs),
        declared=declared,
        uid=uid,
    )


def _parse_disabled_scope(
    cursor: _Cursor, indent: int, content: str, line_no: int, uid: str | None
) -> ParsedScope:
    """``diagram-disable :`` / ``conditional-disable :`` / ``type-
    specialization :`` (§8), matching ``_render_lvnet_disabled_scope``
    exactly -- ``kind`` is the exact header word (minus its trailing
    ``" :"``), so ``netlist_signature`` compares it directly against
    ``_LVNET_DISABLE_KEYWORD[scope.disable_kind]`` with no extra mapping."""
    kind = content[: -len(_LVNET_BLOCK_OPEN)]
    declared, inputs, frames = _parse_labeled_frames(
        cursor, indent + _LVNET_INDENT_WIDTH, indent + _LVNET_INDENT_WIDTH * 2
    )
    if not frames:
        raise LvnetParseError(
            f"line {line_no}: {kind} scope has no frames (§8): {content!r}"
        )
    return ParsedScope(
        kind=kind,
        frames=tuple(frames),
        inputs=tuple(inputs),
        declared=declared,
        uid=uid,
    )


def _parse_inplace_scope(
    cursor: _Cursor, indent: int, content: str, line_no: int, uid: str | None
) -> ParsedScope:
    """``in-place-element :`` (§8) -- a single implicit body (like a loop, via
    ``body``, NOT ``frames``), matching ``_render_lvnet_inplace_scope``
    exactly: no ``frame`` sub-headers and no border ``shift-register``/
    ``tunnel`` constructs. Its bare ``inplace_<uid>::put<k> = <source>`` lines
    are the values the body wires into its border nodes' inputs
    (``ParsedScope.drives``)."""
    body_indent = indent + _LVNET_INDENT_WIDTH
    body, drives = _parse_items(cursor, body_indent)
    return ParsedScope(
        kind=_LVNET_INPLACE_SCOPE_KEYWORD,
        body=tuple(body),
        drives=tuple(drives),
        uid=uid,
    )


def _parse_event_scope(
    cursor: _Cursor, indent: int, content: str, line_no: int, uid: str | None
) -> ParsedScope:
    """``event-structure :`` (§8) -- ``frame "<event>" :`` per event case,
    matching ``_render_lvnet_event_scope`` exactly."""
    declared, inputs, frames = _parse_labeled_frames(
        cursor, indent + _LVNET_INDENT_WIDTH, indent + _LVNET_INDENT_WIDTH * 2
    )
    if not frames:
        raise LvnetParseError(
            f"line {line_no}: event-structure scope has no frames (§8): {content!r}"
        )
    return ParsedScope(
        kind="event-structure",
        frames=tuple(frames),
        inputs=tuple(inputs),
        declared=declared,
        uid=uid,
    )


def _parse_drive_line(
    content: str, line_no: int
) -> ParsedDrive | ParsedIndicatorDrive | None:
    """A ``<net> = <source>`` drive line, or ``None`` when ``content`` is not
    one. A line with a top-level `` = `` and no top-level `` : `` before it is a
    drive line whatever its first word is -- a node, constant or variable line
    always carries its `` : `` first, and a net name is bare or quoted, so a
    control named ``case x`` still drives as ``case x = <source>``."""
    unwired_suffix = f" {_LVNET_UNWIRED_KEYWORD}"
    if content.endswith(unwired_suffix):
        net = content[: -len(unwired_suffix)]
        if DRIVE_NET_RE.match(net) and _find_first_top_level(
            content, _LVNET_TYPE_SEP
        ) == -1:
            kind, structure_uid = classify_drive(net)
            return ParsedDrive(
                net=net,
                source=_LVNET_UNWIRED_KEYWORD,
                kind=kind,
                structure_uid=structure_uid,
            )
    sep = _find_first_top_level(content, _LVNET_DRIVER_OP)
    if sep == -1:
        return None
    type_sep = _find_first_top_level(content, _LVNET_TYPE_SEP)
    if type_sep != -1 and type_sep < sep:
        return None
    source = content[sep + len(_LVNET_DRIVER_OP) :]
    _validate_if_quoted(source, line_no)
    sink, uid = split_id_suffix(content[:sep])
    net = _unquote_name_token(sink)
    # A structure net is never quoted and always holds ``::``; a control name
    # that holds it is written quoted (``lvnet_control_name_token``).
    if uid is None and not sink.startswith('"') and _LVNET_TERMINAL_SEP in net:
        kind, structure_uid = classify_drive(net)
        return ParsedDrive(
            net=net, source=source, kind=kind, structure_uid=structure_uid
        )
    return ParsedIndicatorDrive(name=net, source=source, uid=uid)


def _parse_one_item_or_drive(
    cursor: _Cursor, indent: int, content: str, line_no: int
) -> ParsedBodyItem | ParsedDrive:
    drive = _parse_drive_line(content, line_no)
    if drive is not None:
        return drive
    if content.startswith(f"{_LVNET_READ_KEYWORD} "):
        token, uid = split_id_suffix(content[len(_LVNET_READ_KEYWORD) + 1 :])
        return ParsedControlRead(name=_unquote_name_token(token), uid=uid)
    if content.startswith("local-variable "):
        return _parse_local_variable(content, line_no)
    if content.startswith(f"{_LVNET_REFERENCE_KEYWORD} "):
        return _parse_vi_server_reference(content, line_no)
    if content.startswith("global-variable "):
        return _parse_global_variable(content, line_no)
    if content.startswith("constant "):
        return _parse_constant_line(content, line_no)
    if content.startswith("feedback-node "):
        return _parse_feedback(cursor, indent, content, line_no)
    for kw in _NODE_KEYWORDS:
        if content.startswith(kw + " "):
            return _parse_node(cursor, indent, kw, content, line_no)
    # Strip an optional Phase-4 `` (id <uid>)`` header annotation BEFORE any
    # of the scope-header matching below -- every one of these checks (an
    # exact-set membership, a `startswith`) was written against the header
    # AS IF that annotation never existed, and stays correct unchanged once
    # it's peeled off here (see ``_split_scope_header_id``'s own docstring).
    scope_content, scope_uid = _split_scope_header_id(content)
    loop_header = _split_loop_header(scope_content, line_no)
    if loop_header is not None:
        return _parse_loop_scope(
            cursor, indent, loop_header[0], loop_header[1], scope_uid
        )
    if scope_content.startswith("case ") and scope_content.endswith(_LVNET_BLOCK_OPEN):
        return _parse_case_scope(cursor, indent, scope_content, line_no, scope_uid)
    if scope_content in _SEQUENCE_SCOPE_HEADERS:
        return _parse_sequence_scope(cursor, indent, scope_content, line_no, scope_uid)
    if scope_content in _DISABLED_SCOPE_HEADERS:
        return _parse_disabled_scope(cursor, indent, scope_content, line_no, scope_uid)
    if scope_content == _EVENT_SCOPE_HEADER:
        return _parse_event_scope(cursor, indent, scope_content, line_no, scope_uid)
    if scope_content == _INPLACE_SCOPE_HEADER:
        return _parse_inplace_scope(cursor, indent, scope_content, line_no, scope_uid)
    raise LvnetParseError(f"line {line_no}: unrecognized body line: {content!r}")


def _should_stop(cursor: _Cursor, indent: int, stop_prefixes: tuple[str, ...]) -> bool:
    line = cursor.peek()
    if line is None or line.strip() == "":
        return True
    line_indent = _indent_len(line)
    if line_indent < indent:
        return True
    if line_indent > indent:
        raise LvnetParseError(
            f"line {cursor.line_no}: unexpected indentation (expected "
            f"{indent} spaces): {line!r}"
        )
    content = line[indent:]
    return any(content.startswith(p) for p in stop_prefixes)


def _parse_items(
    cursor: _Cursor, indent: int, stop_prefixes: tuple[str, ...] = ()
) -> tuple[list[ParsedBodyItem], list[ParsedDrive]]:
    """Parse a run of sibling body items (+ any bare drive lines interleaved
    among them, §8's per-frame case-output drives) at EXACTLY ``indent``
    spaces, stopping at a dedent, a blank line, or a line starting with one
    of ``stop_prefixes`` (used by a loop scope to hand control back once its
    body ends and its own ``shift-register``/``tunnel`` siblings begin)."""
    items: list[ParsedBodyItem] = []
    drives: list[ParsedDrive] = []
    while not _should_stop(cursor, indent, stop_prefixes):
        line_no = cursor.line_no
        line = cursor.take()
        content = line[indent:]
        result = _parse_one_item_or_drive(cursor, indent, content, line_no)
        if isinstance(result, ParsedDrive):
            drives.append(result)
        else:
            items.append(result)
    return items, drives


# ============================================================
# Top-level parse
# ============================================================

# Indent of a ``uses :`` entry's inline §7a interface lines -- one level
# (2 spaces) deeper than the entry's own 4-space indent, matching
# ``netlist._LVNET_DEP_INTERFACE_INDENT``.
_USES_INTERFACE_INDENT = 6


def _parse_dependency_interface(
    cursor: _Cursor, indent: int
) -> tuple[tuple[ParsedDependencyTerminal, ...], tuple[TypeSpecialization, ...]]:
    """Read a ``subVI`` ``uses :`` entry's inline connector-pane interface
    (lvnet §7a, verbose-only), immediately following that entry's own line,
    at EXACTLY ``indent`` spaces -- the SAME ``in ``/``out`` terminal-line
    shape as a boundary line (§3), minus the §5 requirement keyword and §3
    default clause (``_render_lvnet_dependency_interface`` never emits
    either). Stops at the first line that isn't one: a dedent back to the
    next ``uses :`` entry (4-space) or the boundary block (2-space), or the
    end of the manifest. Absent entirely (``()``) for a ``class``/``typedef``
    entry or an unresolved ``subVI`` dependency -- ``render_lvnet`` never
    emits the block in either case, so its absence here is never itself an
    error. The ``in``/``out`` lines are followed, for a saved copy of a
    malleable VI, by one ``type-specialization (frame=N) (id UID)`` line per Type
    Specialization Structure (§7a), returned beside them.
    """
    terminals: list[ParsedDependencyTerminal] = []
    specializations: list[TypeSpecialization] = []
    while True:
        line = cursor.peek()
        if line is None or line.strip() == "" or _indent_len(line) != indent:
            break
        content = line[indent:]
        spec = _LVNET_DEP_TYPE_SPEC_RE.match(content)
        if spec is not None:
            cursor.take()
            specializations.append(
                TypeSpecialization(int(spec.group(1)), spec.group(2))
            )
            continue
        m = _TERMINAL_CONTENT_RE.match(content)
        if m is None:
            raise LvnetParseError(
                f"line {cursor.line_no}: expected an 'in '/'out' dependency "
                f"interface line (§7a), got {line!r}"
            )
        line_no = cursor.line_no
        cursor.take()
        direction, rest = m.group(1), m.group(2)
        # Quote-aware ` : ` split + unquote, same as the node/boundary terminal
        # parsers: a dependency-interface terminal NAME may be quoted (a subVI
        # control named ``"TestResult in (None: Create New)"``).
        sep_idx = _find_first_top_level(rest, _LVNET_TYPE_SEP)
        if sep_idx == -1:
            raise LvnetParseError(
                f"line {line_no}: missing ' : <Type>' clause in dependency "
                f"interface line (§3/§7a): {line!r}"
            )
        name = _unquote_name_token(rest[:sep_idx])
        type_str = rest[sep_idx + len(_LVNET_TYPE_SEP) :]
        if not name:
            raise LvnetParseError(
                f"line {line_no}: empty terminal name in dependency "
                f"interface line: {line!r}"
            )
        terminals.append(
            ParsedDependencyTerminal(name=name, type=type_str, direction=direction)
        )
    return tuple(terminals), tuple(specializations)


def _parse_uses_block(cursor: _Cursor) -> tuple[ParsedDependency, ...]:
    """Parse the OPTIONAL ``uses :`` dependency manifest (§7a) --
    immediately after the ``vi <name> :`` header, before the boundary block.
    Absent entirely (``()``) when the next line isn't exactly the ``uses :``
    header -- ``render_lvnet`` omits the section when the VI has no
    dependencies, rather than emit an empty header, so its absence is never
    itself an error.

    Once inside a confirmed ``uses :`` block, every entry line is expected at
    EXACTLY 4-space indent (one level deeper than the header's 2 spaces) --
    the boundary block's own ``in ``/``out`` lines are always 2-space (never
    4-space), so indent alone unambiguously ends this block with no blank-line
    separator needed (matching ``render_lvnet``'s own header-to-boundary
    style, which has none either).
    """
    if cursor.peek() != _USES_HEADER_LINE:
        return ()
    cursor.take()
    entries: list[ParsedDependency] = []
    while True:
        line = cursor.peek()
        if line is None or _indent_len(line) != 4:
            break
        line_no = cursor.line_no
        cursor.take()
        m = _USES_ENTRY_RE.match(line)
        if m is None:
            raise LvnetParseError(
                f"line {line_no}: expected a 'uses :' dependency entry, got {line!r}"
            )
        kind, rest = m.group(1), m.group(2)
        if kind not in _USES_KIND_WORDS:
            raise LvnetParseError(
                f"line {line_no}: unrecognized 'uses :' kind {kind!r} "
                f"(expected one of {sorted(_USES_KIND_WORDS)}): {line!r}"
            )
        unreadable_prefix = f'({_LVNET_UNREADABLE_MARK} "'
        if kind == DependencyKind.ASSEMBLY.value and rest.startswith(
            unreadable_prefix
        ):
            start = len(unreadable_prefix) - 1
            end = scan_quoted_literal(rest, start)
            if rest[end:] != ")":
                raise LvnetParseError(
                    f"line {line_no}: expected '(unreadable \"<reason>\")': {line!r}"
                )
            entries.append(
                ParsedDependency(
                    kind=kind,
                    qualified="",
                    unreadable=unescape_lvnet_string(rest[start:end]),
                )
            )
            continue
        rest, missing, found = _split_dependency_marks(rest)
        sep_idx = rest.find(_LVNET_DEP_PATH_SEP)
        if sep_idx == -1:
            qualified, path = rest.strip(), None
        else:
            qualified, path = (
                rest[:sep_idx].rstrip(),
                rest[sep_idx + len(_LVNET_DEP_PATH_SEP) :],
            )
        if not qualified:
            raise LvnetParseError(
                f"line {line_no}: empty qualified identity in 'uses :' entry: {line!r}"
            )
        interface, specializations = _parse_dependency_interface(
            cursor, _USES_INTERFACE_INDENT
        )
        entries.append(
            ParsedDependency(
                kind=kind,
                qualified=qualified,
                path=path,
                interface=interface,
                missing=missing,
                found=found,
                type_specializations=specializations,
            )
        )
    if not entries:
        raise LvnetParseError(
            "'uses :' header present but the block has no dependency entries"
        )
    return tuple(entries)


_DEP_FOUND_RE = re.compile(re.escape(_LVNET_DEP_FOUND_OPEN) + r"(.+)\)$")


def _split_dependency_marks(rest: str) -> tuple[str, bool, str | None]:
    """``rest`` of a ``uses :`` entry without its verbose-only ending, and what
    the ending said: ``(missing)`` and ``(found <path>)``. A mark is only read at
    the END of the line, so a file name holding parentheses is left whole."""
    found = None
    m = _DEP_FOUND_RE.search(rest)
    if m is not None:
        found, rest = m.group(1), rest[: m.start()]
    missing = rest.endswith(_LVNET_DEP_MISSING)
    if missing:
        rest = rest[: -len(_LVNET_DEP_MISSING)]
    return rest, missing, found


def _parse_boundary_terminal_line(
    content: str, line_no: int, line: str
) -> ParsedBoundaryTerminal:
    """Parse one already indent-stripped ``in ``/``out`` boundary CONTENT
    line (§3, applied to the connector pane) -- shared by
    ``_parse_front_panel_block``."""
    m = _TERMINAL_CONTENT_RE.match(content)
    if m is None:
        raise LvnetParseError(
            f"line {line_no}: expected an 'in '/'out' boundary terminal "
            f"line, got {line!r}"
        )
    direction, rest = m.group(1), m.group(2)
    # Quote-aware ` : ` split: a terminal NAME that contains the structural
    # ``" : "`` (a control named ``"Image Parameters : Image Type"``) is
    # rendered QUOTED, so the name/type separator is the first ` : ` OUTSIDE
    # the quoted name; then unquote it. (A name with a bare colon and no
    # surrounding spaces -- ``"txtRuns:"`` -- never matched ` : ` anyway.)
    sep_idx = _find_first_top_level(rest, _LVNET_TYPE_SEP)
    if sep_idx == -1:
        raise LvnetParseError(
            f"line {line_no}: missing ' : <Type>' clause (§3): {line!r}"
        )
    name_token, uid = split_id_suffix(rest[:sep_idx].rstrip())
    name = _unquote_name_token(name_token)
    tail = rest[sep_idx + len(_LVNET_TYPE_SEP) :]
    if not name:
        raise LvnetParseError(f"line {line_no}: empty terminal name: {line!r}")
    split = _split_type_requirement_default(tail, line_no, line)
    return ParsedBoundaryTerminal(
        name=name,
        type=split.type,
        direction=direction,
        requirement=split.requirement,
        default=split.default,
        index=split.index,
        caption=split.caption,
        caption_visible=split.caption_visible,
        starts_hidden=split.starts_hidden,
        enable_state=split.enable_state,
        mechanical_action=split.mechanical_action,
        uid=uid,
    )


def _parse_front_panel_block(
    cursor: _Cursor,
) -> tuple[int | None, list[ParsedBoundaryTerminal]]:
    """Parse the OPTIONAL Phase 2 ``front-panel :`` section (the VI's own
    connector pane): the ``pattern : <conId>`` line (OPTIONAL -- omitted by
    ``render_lvnet`` when the pattern is unknown) followed by the boundary
    ``in``/``out`` terminal block, both at 4-space indent (one level deeper
    than the section header's own 2 spaces). Absent entirely (``(None,
    [])``) when the next line isn't exactly the ``front-panel :`` header --
    ``render_lvnet`` omits the section when there is nothing to show, rather
    than emit an empty header, so its absence here is never itself an
    error.
    """
    if cursor.peek() != _FRONT_PANEL_HEADER_LINE:
        return None, []
    cursor.take()
    content_indent = _LVNET_INDENT_WIDTH * 2

    pattern_id: int | None = None
    pattern_prefix = f"{_LVNET_PATTERN_KEYWORD}{_LVNET_TYPE_SEP}"
    line = cursor.peek()
    if line is not None and _indent_len(line) == content_indent:
        content = line[content_indent:]
        if content.startswith(pattern_prefix):
            line_no = cursor.line_no
            cursor.take()
            pattern_text = content[len(pattern_prefix) :]
            try:
                pattern_id = int(pattern_text)
            except ValueError:
                raise LvnetParseError(
                    f"line {line_no}: 'pattern :' value must be an integer "
                    f"conId: {line!r}"
                ) from None

    boundary: list[ParsedBoundaryTerminal] = []
    while True:
        line = cursor.peek()
        if line is None or _indent_len(line) != content_indent:
            break
        line_no = cursor.line_no
        cursor.take()
        boundary.append(
            _parse_boundary_terminal_line(line[content_indent:], line_no, line)
        )
    return pattern_id, boundary


def _parse_block_diagram_block(
    cursor: _Cursor,
) -> tuple[list[ParsedBodyItem], list[ParsedDrive]]:
    """Parse the Phase 2 ``block-diagram :`` section (ALWAYS present,
    unlike ``front-panel :``/``uses :``/``types :`` -- every VI has a
    diagram, even an empty one): the VI's own body, one level deeper (4
    spaces) than the section header. The boundary-output-drive lines
    (§4's ``<out name> = <source-net>``) live at the END of this SAME
    body, at the SAME indent as its own top-level items -- rendered with
    the plain generic ``net = source`` shape (``render_lvnet``'s own
    ``_LVNET_DRIVER_OP``), so they parse through the exact same generic
    bare-drive path ``_parse_items``/``_parse_one_item_or_drive`` already
    uses for a case frame's own drives; no dedicated output-drive grammar
    or "stray drives are an error" check is needed here any more.
    """
    line = cursor.peek()
    if line != _BLOCK_DIAGRAM_HEADER_LINE:
        raise LvnetParseError(
            f"line {cursor.line_no}: expected the 'block-diagram :' "
            f"section header, got {line!r}"
        )
    cursor.take()
    content_indent = _LVNET_INDENT_WIDTH * 2
    return _parse_items(cursor, content_indent)


def _parse_types_block(cursor: _Cursor) -> dict[str, ParsedTypeDef]:
    """Parse the OPTIONAL bottom-appendix ``types :`` footnote section
    (§10, verbose-only) -- immediately after the final boundary-output-
    drive block, at the very end of the document. Absent entirely (``{}``)
    when the next line isn't exactly the ``types :`` header --
    ``render_lvnet`` omits the section when the VI has no NAMED types,
    rather than emit an empty header, so its absence here is never itself
    an error.

    Each entry is ``<Name> = <def>[ ; ./path]`` at 4-space indent (one level
    deeper than the header's 2 spaces) -- the FIRST `` = `` occurrence is
    always the real name/def separator (a type's own display name never
    itself contains `` = ``, matching every other name/value split in this
    module), and the trailing `` ; ./path`` nav clause (if present) is
    stripped from the stored def text -- ``;`` never appears inside the
    lossless grammar itself (``lvnet_type_lossless_def`` never emits one),
    so this split can never clip real structure.
    """
    if cursor.peek() != _TYPES_HEADER_LINE:
        return {}
    cursor.take()
    defs: dict[str, ParsedTypeDef] = {}
    while True:
        line = cursor.peek()
        if line is None or _indent_len(line) != 4:
            break
        line_no = cursor.line_no
        cursor.take()
        content = line[4:]
        eq_idx = content.find(_LVNET_DRIVER_OP)
        if eq_idx == -1:
            raise LvnetParseError(
                f"line {line_no}: expected a 'types :' entry "
                f"'<Name> = <def>' (§10), got {line!r}"
            )
        name = content[:eq_idx]
        rest = content[eq_idx + len(_LVNET_DRIVER_OP) :]
        # The path follows the first " ; " outside a quoted name or a brace.
        sep = _find_first_top_level(rest, _LVNET_ANNOTATION_SEP)
        def_text = rest if sep == -1 else rest[:sep]
        path_suffix = "" if sep == -1 else rest[sep + len(_LVNET_ANNOTATION_SEP) :]
        # The nav suffix is the typedef's recorded path: ``./`` and the path as
        # recorded, or its library path (``<vilib>/...``) as it is
        # (``render_lvnet._typedef_nav``). Strip a leading ``./`` to recover the
        # recorded path; a library path is the recorded path already.
        path = (
            path_suffix[len(_LVNET_TYPEDEF_NAV_PREFIX) :]
            if path_suffix.startswith(_LVNET_TYPEDEF_NAV_PREFIX)
            else (path_suffix or None)
        )
        if not name:
            raise LvnetParseError(
                f"line {line_no}: empty type name in 'types :' entry: {line!r}"
            )
        defs[name] = ParsedTypeDef(def_text=def_text, path=path)
    return defs


def parse_lvnet(text: str) -> ParsedLvnet:
    """Parse an lvnet text's ``vi <name> :`` header, OPTIONAL ``uses :``
    dependency manifest, OPTIONAL Phase 2 ``front-panel :`` section
    (pattern + boundary block), the ``block-diagram :`` BODY (with its
    trailing boundary-output-drive lines), and OPTIONAL bottom-appendix
    ``types :`` footnote section (§10). Raises ``LvnetParseError`` naming
    the exact line on anything that doesn't fit the grammar this increment
    knows -- never silently skips.
    """
    lines = text.splitlines()
    if not lines:
        raise LvnetParseError("empty lvnet text: no 'vi <name> :' header line")

    header_match = _HEADER_RE.match(lines[0])
    if header_match is None:
        raise LvnetParseError(
            f"line 1: expected a 'vi <name> :' header, got {lines[0]!r}"
        )
    vi_name = header_match.group(1)

    cursor = _Cursor(lines, pos=1)
    uses = _parse_uses_block(cursor)
    pattern_id, boundary = _parse_front_panel_block(cursor)
    body_items, structure_drives = _parse_block_diagram_block(cursor)
    type_defs = _parse_types_block(cursor)
    if structure_drives:
        raise LvnetParseError(
            f"the diagram drives {structure_drives[0].net!r}, which is a "
            f"structure's terminal (§8): that line belongs inside the structure"
        )
    if any(isinstance(item, ParsedControlRead) for item in body_items):
        raise LvnetParseError(
            "'read <Control>' belongs inside a structure (§8): a control on the "
            "VI's own diagram has no line"
        )

    return ParsedLvnet(
        vi_name=vi_name,
        uses=uses,
        pattern_id=pattern_id,
        boundary=tuple(boundary),
        body=tuple(i for i in body_items if not isinstance(i, ParsedIndicatorDrive)),
        output_drives=tuple(
            i for i in body_items if isinstance(i, ParsedIndicatorDrive)
        ),
        types=type_defs,
    )


# ============================================================
# Signatures -- the canonical, comparable projections
# ============================================================

# The comparable projection of ONE type reference in a signature tuple --
# either a plain ``("leaf", <label string>)`` (unchanged, string-equality
# comparison) or a decomposed structural shape once a §10 NAMED type is
# reached (``("enum", members)`` / ``("cluster", fields)`` / ``("array",
# dims, inner)`` / ``("refnum", ref_type, inner, event_name)`` / ``("named", name)`` on
# a cycle) -- see ``netlist._lv_type_comparison_shape`` (MODULE side) and
# ``_parsed_type_ref_shape`` below (PARSED side), which build the identical
# shape independently so the two compare directly.
TypeShape = tuple[Any, ...]


def _find_first_top_level(text: str, sep: str) -> int:
    """Index of the FIRST ``sep`` at brace/bracket depth 0 and OUTSIDE any
    quoted token, or ``-1`` -- the name/ordinal (`` = ``) and name/type
    (`` : ``) separator finder for §10 members/fields, so a QUOTED name whose
    own text embeds the separator (``"a : b" : DBL``) is not mis-split."""
    depth = 0
    in_quote = False
    escaped = False
    i = 0
    end = len(text) - len(sep)
    while i <= end:
        ch = text[i]
        if in_quote:
            if escaped:
                escaped = False
            elif ch == "\\":
                escaped = True
            elif ch == '"':
                in_quote = False
        elif ch == '"':
            in_quote = True
        elif ch in "{[":
            depth += 1
        elif ch in "}]":
            depth -= 1
        elif depth == 0 and text.startswith(sep, i):
            return i
        i += 1
    return -1


def _split_event_name(body: str) -> tuple[str | None, str]:
    """A refnum body's ``(event name, element type text)``: a User Event leads
    with ``<name-token> : ``; any other refnum body is just the type text (a
    ``" : "`` only ever sits inside a nested ``Cluster{...}``, never at depth
    zero), so its name is ``None``."""
    sep_pos = _find_first_top_level(body, _LVNET_TYPE_SEP)
    if sep_pos == -1:
        return None, body.strip()
    return (
        _unquote_name_token(body[:sep_pos].strip()),
        body[sep_pos + len(_LVNET_TYPE_SEP) :].strip(),
    )


def _unquote_name_token(raw: str) -> str:
    """A §10 member/ordinal or field NAME as parsed -> its real value: a
    quoted token is unescaped (``lvnet_name_token``'s inverse), a bare token
    passes through. Mirrors the module side, which compares by the raw name."""
    raw = raw.strip()
    if raw.startswith('"'):
        return unescape_lvnet_string(raw)
    return raw


def parse_item_labels(body: str) -> tuple[tuple[str, int], ...]:
    """The ``(name, value)`` items of an ``enum{...}`` or ``ring{...}`` body, in
    item order: an item is ``name = value``, or just ``name`` for the next of
    0, 1, 2, .... ``?`` or empty is no items."""
    body = body.strip()
    if not body or body == "?":
        return ()
    items: list[tuple[str, int]] = []
    for position, part in enumerate(split_top_level_commas(body)):
        name, _, value_text = part.rpartition(_LVNET_DRIVER_OP)
        if name and value_text.strip().lstrip("-").isdigit():
            items.append((_unquote_name_token(name), int(value_text)))
        else:
            items.append((_unquote_name_token(part), position))
    return tuple(items)


def _parse_lossless_cluster_fields(
    body: str,
    types_dict: dict[str, ParsedTypeDef],
    seen: frozenset[str],
    ambiguous: frozenset[str],
) -> tuple[tuple[str, TypeShape], ...] | None:
    """Parse a ``Cluster{...}`` footnote body (§10) into ``(field_name,
    resolved_type_shape)`` pairs -- ``None`` for the honest ``Cluster{ ? }``
    placeholder (fields never loaded), mirroring the module side's
    ``("cluster", None)`` shape for the same case."""
    body = body.strip()
    if body == "?":
        return None
    if not body:
        return ()
    fields: list[tuple[str, TypeShape]] = []
    for part in split_top_level_commas(body):
        sep_pos = _find_first_top_level(part, _LVNET_TYPE_SEP)
        name = part[:sep_pos] if sep_pos != -1 else part
        type_text = part[sep_pos + len(_LVNET_TYPE_SEP) :] if sep_pos != -1 else ""
        fields.append(
            (
                _unquote_name_token(name),
                _parsed_type_ref_shape(
                    type_text.strip(), types_dict, seen, full=True, ambiguous=ambiguous
                ),
            )
        )
    return tuple(fields)


def _parsed_type_ref_shape(
    text: str,
    types_dict: dict[str, ParsedTypeDef],
    seen: frozenset[str] = frozenset(),
    *,
    full: bool = False,
    ambiguous: frozenset[str] = frozenset(),
) -> TypeShape:
    """The PARSED-side counterpart to ``netlist._lv_type_comparison_shape``
    -- built from TEXT (an already-flattened inline type label, OR a
    ``types :`` footnote's own def text) instead of a real ``LVType``, but
    producing the IDENTICAL tuple shape, so the two sides compare directly.
    See that function's docstring for the full ``full``/``seen``/
    ``ambiguous`` contract -- mirrored here exactly (``ambiguous`` --
    ``render_lvnet._lvnet_ambiguous_named_types``, computed from the MODULE and
    passed down by the caller when both sides are being compared against
    each other -- treats a name known to resolve to more than one distinct
    structure elsewhere in the module as unnamed, falling back to a bare
    leaf instead of resolving through ``types_dict``, since the flat
    one-entry-per-name footnote can't be trusted for it).

    Recognizes, in order: an array wrapper (``[...]``, one or more dims);
    a refnum wrapper (``<ref_type> refnum{...}`` / ``<ref_type> refnum`` /
    bare ``refnum``); the capitalized lossless-grammar structural forms
    (``enum{...}``/``ring{...}``/``Cluster{...}`` -- these NEVER appear in
    the terse/anonymous inline label, only inside a resolved footnote's
    own def text, so there's no ambiguity with an anonymous cluster's
    lowercase ``cluster{...}`` label); and finally a bare NAME that
    resolves through ``types_dict`` (recursively, cycle-guarded by
    ``seen``, skipped when the name is in ``ambiguous``). Anything else (a
    scalar token, a qualified class name, the lowercase
    ``cluster{...}``/``enum{...}``/``ring{...}`` anonymous label,
    ``"Error"``, an unresolved bare name) is an opaque ``("leaf", text)``
    -- compared by plain string equality, exactly as before this pass.
    """
    text = text.strip()
    if text.startswith("[") and text.endswith("]"):
        dims = 0
        inner = text
        while inner.startswith("[") and inner.endswith("]"):
            inner = inner[1:-1]
            dims += 1
        return (
            "array",
            dims,
            _parsed_type_ref_shape(
                inner.strip(), types_dict, seen, full=full, ambiguous=ambiguous
            ),
        )
    refnum_idx = text.find(" refnum{")
    if (
        refnum_idx != -1
        and text.endswith("}")
        and "{" not in text[:refnum_idx]
        and "[" not in text[:refnum_idx]
    ):
        # A genuine top-level refnum's ``<ref_type>`` is a bare word -- so a
        # brace BEFORE `` refnum{`` means this `` refnum{`` is nested inside a
        # ``Cluster{ ... refnum{...} ... }`` field, and the whole text is a
        # cluster (handled below), not a refnum.
        ref_type = text[:refnum_idx]
        event_name, inner = _split_event_name(text[refnum_idx + len(" refnum{") : -1])
        return (
            "refnum",
            ref_type,
            _parsed_type_ref_shape(
                inner, types_dict, seen, full=full, ambiguous=ambiguous
            ),
            event_name,
        )
    if text.endswith(" refnum") and "{" not in text:
        return ("leaf", text)
    if text.startswith(_LVNET_ENUM_OPEN) and text.endswith("}"):
        return ("enum", parse_item_labels(text[len(_LVNET_ENUM_OPEN) : -1]))
    if text.startswith(_LVNET_RING_OPEN) and text.endswith("}"):
        return ("ring", parse_item_labels(text[len(_LVNET_RING_OPEN) : -1]))
    if text.startswith(_LVNET_CLUSTER_OPEN) and text.endswith("}"):
        fields = _parse_lossless_cluster_fields(
            text[len(_LVNET_CLUSTER_OPEN) : -1], types_dict, seen, ambiguous
        )
        return ("cluster", fields)
    if text in types_dict and text not in ambiguous:
        if text in seen:
            return ("named", text)
        return _parsed_type_ref_shape(
            types_dict[text].def_text,
            types_dict,
            seen | {text},
            full=True,
            ambiguous=ambiguous,
        )
    return ("leaf", text)


def _module_default_token(
    default: ScalarValue, lv_type: LVType | None
) -> str | None:
    """The comparable ``default`` token for a MODULE-side BOUNDARY terminal
    (``ConnectorPaneTerminal.default``, a raw ``ScalarValue``) -- ``None``
    when the pane genuinely has no default recorded, else the exact literal
    text ``render_lvnet`` now emits for it (Gap #1, closed: see
    ``lvnet_literal_token`` in ``netlist.py``)."""
    if not pane_default_is_written(default, lv_type):
        return None
    return lvnet_value_token(default, lv_type) + lvnet_item_suffix(lv_type, default)


BoundarySignatureEntry = tuple[
    str,
    TypeShape,
    str,
    str | None,
    str | None,
    int | None,
    str | None,
    bool,
    bool,
    int,
    int,
]


def boundary_signature(
    module_or_parsed: NetlistModule | ParsedLvnet,
    parsed_types: dict[str, ParsedTypeDef] | None = None,
    ambiguous: frozenset[str] = frozenset(),
) -> tuple[BoundarySignatureEntry, ...]:
    """The canonical, comparable boundary projection: an ordered tuple of
    ``(name, type_shape, direction, wiring_requirement_or_None,
    default_token_or_None, pane_index_or_None, caption_or_None,
    caption_visible)`` per terminal (inputs then
    outputs) -- computed IDENTICALLY (same helper calls, same field
    sources) from a real ``NetlistModule`` and from a ``ParsedLvnet``.

    ``pane_index`` (Phase 2) is the connector-pane slot index
    (``ConnectorPaneTerminal.index`` / ``ParsedBoundaryTerminal.index``) --
    included so a round-trip proves the ``@<index>`` column itself
    survives, not just the terminal's name/type/requirement/default.

    ``type_shape`` is the STRENGTHENED §10 type comparison
    (``netlist._lv_type_comparison_shape`` / ``_parsed_type_ref_shape`` --
    a plain ``("leaf", label)`` unless a NAMED type is reached, in which
    case it's the full resolved structure). ``parsed_types`` is the
    ``ParsedLvnet.types`` footnote dict, needed ONLY to resolve the
    ``ParsedLvnet`` branch's by-name references -- unused (module side
    resolves directly from the real ``LVType`` objects it already holds).
    ``ambiguous`` -- see ``render_lvnet._lvnet_ambiguous_named_types`` -- names
    excluded from the strengthened resolution on BOTH branches.
    """
    if isinstance(module_or_parsed, ParsedLvnet):
        types_dict = parsed_types if parsed_types is not None else {}
        return tuple(
            (
                t.name,
                _parsed_type_ref_shape(t.type, types_dict, ambiguous=ambiguous),
                t.direction,
                t.requirement,
                t.default,
                t.index,
                t.caption,
                t.caption_visible,
                t.starts_hidden,
                t.enable_state,
                t.mechanical_action,
            )
            for t in module_or_parsed.boundary
        )

    module = module_or_parsed
    pane_terminals = module.connector_pane.terminals
    n_in = len(module.inputs)
    n_out = len(module.outputs)
    input_panes: list[ConnectorPaneTerminal] = pane_terminals[:n_in]
    output_panes: list[ConnectorPaneTerminal] = pane_terminals[n_in : n_in + n_out]
    # Everything after the on-pane inputs/outputs is an OFF-PANE front-panel
    # control/indicator (``ConnectorPaneTerminal.index is None``) -- it has no
    # ``module.inputs``/``.outputs`` counterpart, so its tuple is built straight
    # from the pane terminal itself, matching the PARSED branch above (which
    # reads every boundary line, on- or off-pane, uniformly from
    # ``ParsedLvnet.boundary``).
    off_panes = pane_terminals[n_in + n_out :]

    entries: list[BoundarySignatureEntry] = (
        [
            (
                inp.name,
                _lv_type_comparison_shape(inp.lv_type, ambiguous=ambiguous)
                if inp.lv_type is not None
                else ("leaf", inp.type_descriptor),
                "in",
                _lvnet_requirement_trailing(pane),
                _module_default_token(pane.default, pane.lv_type),
                pane.index,
                pane.caption,
                pane.caption_visible,
                pane.starts_hidden,
                pane.enable_state,
                pane.mechanical_action,
            )
            for inp, pane in zip(module.inputs, input_panes, strict=True)
        ]
        + [
            (
                o.name,
                _lv_type_comparison_shape(o.lv_type, ambiguous=ambiguous)
                if o.lv_type is not None
                else ("leaf", o.type_descriptor),
                "out",
                _lvnet_requirement_trailing(pane),
                _module_default_token(pane.default, pane.lv_type),
                pane.index,
                pane.caption,
                pane.caption_visible,
                pane.starts_hidden,
                pane.enable_state,
                pane.mechanical_action,
            )
            for o, pane in zip(module.outputs, output_panes, strict=True)
        ]
        + [
            (
                pane.name,
                _lv_type_comparison_shape(pane.lv_type, ambiguous=ambiguous)
                if pane.lv_type is not None
                else ("leaf", pane.type),
                "in" if pane.direction == "input" else "out",
                _lvnet_requirement_trailing(pane),
                _module_default_token(pane.default, pane.lv_type),
                pane.index,
                pane.caption,
                pane.caption_visible,
                pane.starts_hidden,
                pane.enable_state,
                pane.mechanical_action,
            )
            for pane in off_panes
        ]
    )
    return tuple(entries)


def _dependency_interface_signature(
    interface: list[ConnectorPaneTerminal], ambiguous: frozenset[str]
) -> tuple[tuple[str, str, TypeShape], ...]:
    """The comparable projection of a ``uses :`` ``subVI`` entry's inline
    §7a interface: ``(direction, name, type_shape)`` per terminal,
    ``"input"``/``"output"`` normalized to ``"in"``/``"out"`` the same way
    ``boundary_signature`` normalizes a boundary terminal's direction, and
    the type computed through the SAME strengthened §10 shape
    (``netlist._lv_type_comparison_shape``) ``boundary_signature`` uses.
    """
    return tuple(
        (
            "in" if t.direction == "input" else "out",
            t.name,
            _lv_type_comparison_shape(t.lv_type, ambiguous=ambiguous)
            if t.lv_type is not None
            else ("leaf", t.type),
        )
        for t in interface
    )


def _module_terminal_tuple(
    instance: NetlistInstance, handles: _LvnetHandles, ambiguous: frozenset[str]
) -> tuple[tuple[str, str, TypeShape, str | None, str | None, bool], ...]:
    entries: list[tuple[str, str, TypeShape, str | None, str | None, bool]] = []
    for b in sorted(instance.inputs, key=lambda b: b.pane_rank):
        if is_dead_slot(b.type, b.net is not None):
            continue
        type_shape = (
            _lv_type_comparison_shape(b.lv_type, ambiguous=ambiguous)
            if b.lv_type is not None
            else ("leaf", b.type)
        )
        if b.net is not None:
            driver = _render_lvnet_source(b.net, handles)
            default = None
        else:
            assert b.default is not None
            driver = None
            default = lvnet_unwired_trailing(b.default)
        entries.append(("in", b.terminal, type_shape, driver, default, b.inverted))
    for o in sorted(instance.outputs, key=lambda o: o.pane_rank):
        if is_dead_slot(o.type, o.read):
            continue
        type_shape = (
            _lv_type_comparison_shape(o.lv_type, ambiguous=ambiguous)
            if o.lv_type is not None
            else ("leaf", o.type)
        )
        terminal = node_terminal_name(o.net)
        entries.append(("out", terminal, type_shape, None, None, False))
    return tuple(entries)


def _module_instance_signature(
    instance: NetlistInstance, handles: _LvnetHandles, ambiguous: frozenset[str]
) -> tuple:
    if instance.kind == NetlistInstanceKind.LOCAL_VARIABLE:
        # Matches ``_parsed_item_signature``'s ``ParsedLocalVariable`` branch
        # exactly -- see ``_render_lvnet_local_variable`` for the shape this
        # mirrors (a write's single input's ``net``/``default``, a read's
        # empty ``inputs``).
        handle = handles.by_uid[instance.uid]
        if instance.inputs:
            binding = instance.inputs[0]
            if binding.net is not None:
                source_str = _render_lvnet_source(binding.net, handles)
            else:
                assert binding.default is not None
                source_str = _LVNET_UNWIRED_KEYWORD
            return ("local-variable", handle, "write", source_str)
        return ("local-variable", handle, "read")
    if instance.kind == NetlistInstanceKind.VI_SERVER_REFERENCE:
        assert instance.reference is not None
        return (
            "vi-server-reference",
            handles.by_uid[instance.uid],
            lvnet_reference_target_token(instance.reference),
        )
    if instance.kind == NetlistInstanceKind.GLOBAL_VARIABLE:
        # Matches ``_parsed_item_signature``'s ``ParsedGlobalVariable`` branch
        # exactly -- see ``_render_lvnet_global_variable``.
        assert instance.global_vi is not None
        handle = handles.by_uid[instance.uid]
        if instance.access == "write":
            binding = instance.inputs[0]
            if binding.net is not None:
                source_str = _render_lvnet_source(binding.net, handles)
            else:
                assert binding.default is not None
                source_str = _LVNET_UNWIRED_KEYWORD
            return (
                "global-variable",
                handle,
                "write",
                instance.global_vi,
                instance.name,
                source_str,
            )
        return ("global-variable", handle, "read", instance.global_vi, instance.name)
    header_kw = _LVNET_INSTANCE_KEYWORDS[instance.kind]
    handle = handles.by_uid[instance.uid]
    component = _lvnet_component(instance)
    terminals = _module_terminal_tuple(instance, handles, ambiguous)
    return ("node", header_kw, handle, component, instance.settings, terminals)


def _module_constant_signature(const: NetlistConstant, handles: _LvnetHandles) -> tuple:
    handle = handles.by_uid[const.uid]
    # ``lvnet_value`` (lvnet-escaped, md §2.2/§10.3) -- what ``_render_lvnet_
    # constant`` actually emits -- NOT ``const.value`` (the render_
    # netlist/netlist_to_dict-parity text, unescaped).
    return ("constant", handle, const.type, const.lvnet_value)


def _module_feedback_signature(fb: NetlistFeedback, handles: _LvnetHandles) -> tuple:
    init_str = (
        None
        if isinstance(fb.init, DefaultValue)
        else _render_lvnet_source(fb.init, handles)
    )
    each_str = _render_lvnet_source(fb.recur, handles) if fb.recur is not None else None
    return ("feedback", fb.net, fb.settings, init_str, each_str)


def _module_declarations(scope: NetlistScope) -> tuple[tuple[str, str, str], ...]:
    """The tunnels a structure declares under its header, as text."""
    return tuple(
        (direction, name, _tunnel_type_label(tunnel_type))
        for direction, name, tunnel_type in structure_tunnel_declarations(scope)
    )


def _parsed_declarations(item: ParsedScope) -> tuple[tuple[str, str, str], ...]:
    return tuple((d.direction, d.name, d.type) for d in item.declared)


def _module_case_scope_signature(
    scope: NetlistScope, handles: _LvnetHandles, ambiguous: frozenset[str]
) -> tuple:
    sel = (
        _render_lvnet_source(scope.selector, handles)
        if scope.selector is not None
        else "?"
    )
    frames = tuple(
        (
            _lvnet_case_header(frame.values, frame.is_default),
            _module_body_signature(frame.body, handles, ambiguous),
            tuple(frame_drives(scope, position, lvnet_source_text(handles))),
        )
        for position, frame in enumerate(scope.frames)
    )
    return (
        "scope",
        "case",
        sel,
        frames,
        tuple(structure_input_drives(scope, lvnet_source_text(handles))),
        _module_declarations(scope),
        scope.settings,
    )


def _module_loop_scope_signature(
    scope: NetlistScope, handles: _LvnetHandles, ambiguous: frozenset[str]
) -> tuple:
    kind_word = _lvnet_loop_keyword(scope)
    body_sig = _module_body_signature(scope.frames[0].body, handles, ambiguous)
    shift_regs: list[tuple[str, str | None, str | None, str]] = []
    tunnels: list[tuple[str, str, str, str | None, str]] = []
    for merge in scope.outputs:
        if isinstance(merge, MuMerge):
            net = _render_lvnet_source(merge.net, handles)
            init_str = (
                None
                if isinstance(merge.init, DefaultValue)
                else _render_lvnet_source(merge.init, handles)
            )
            each_str = (
                _render_lvnet_source(merge.recur, handles)
                if merge.recur is not None
                else None
            )
            shift_regs.append(
                (net, init_str, each_str, _tunnel_type_label(merge.tunnel_type))
            )
        elif isinstance(merge, EtaMerge):
            mode_word = _lvnet_tunnel_mode_word(merge.mode)
            if merge.conditional:
                mode_word += "+conditional"
            value_str = _render_lvnet_source(merge.value, handles)
            condition_str = (
                _render_lvnet_source(merge.condition, handles)
                if merge.condition is not None
                else None
            )
            net = _render_lvnet_source(merge.net, handles)
            tunnels.append(
                (
                    net,
                    mode_word,
                    value_str,
                    condition_str,
                    _tunnel_type_label(merge.tunnel_type),
                )
            )
    drives = (
        *structure_input_drives(scope, lvnet_source_text(handles)),
        *loop_count_drives(scope, lvnet_source_text(handles)),
        *loop_condition_drives(scope, lvnet_source_text(handles)),
    )
    return (
        "scope",
        kind_word,
        scope.settings,
        body_sig,
        tuple(shift_regs),
        tuple(tunnels),
        drives,
        _module_declarations(scope),
    )


def _module_frame_only_scope_signature(
    kind_word: str,
    scope: NetlistScope,
    frame_labels: list[str],
    handles: _LvnetHandles,
    ambiguous: frozenset[str],
) -> tuple:
    """Shared by the three frame-only scope families (sequence/disabled/
    event, see ``_parse_labeled_frames``'s docstring for why they share one
    shape): a frame's signature is its already-rendered label, its body and
    its drive lines, then the structure's opening input lines. The tuple
    matches a case scope's shape, so ``_parsed_item_signature``'s matching
    branch needs no special case."""
    frames = tuple(
        (
            label,
            _module_body_signature(frame.body, handles, ambiguous),
            tuple(frame_drives(scope, position, lvnet_source_text(handles))),
        )
        for position, (label, frame) in enumerate(
            zip(frame_labels, scope.frames, strict=True)
        )
    )
    return (
        "scope",
        kind_word,
        None,
        frames,
        tuple(structure_input_drives(scope, lvnet_source_text(handles))),
        _module_declarations(scope),
    )


def _module_sequence_scope_signature(
    scope: NetlistScope, handles: _LvnetHandles, ambiguous: frozenset[str]
) -> tuple:
    """``flat-sequence``/``stacked-sequence`` (§8) -- ``kind_word`` picked
    from ``scope.sequence_is_flat``, the label composed EXACTLY as
    ``_render_lvnet_sequence_scope`` does (``[<value>]``, never quoted)."""
    kind_word = "flat-sequence" if scope.sequence_is_flat else "stacked-sequence"
    return _module_frame_only_scope_signature(
        kind_word,
        scope,
        [f"[{frame.value}]" for frame in scope.frames],
        handles,
        ambiguous,
    )


def _module_disabled_scope_signature(
    scope: NetlistScope, handles: _LvnetHandles, ambiguous: frozenset[str]
) -> tuple:
    """``diagram-disable``/``conditional-disable``/``type-specialization``
    (§8) -- ``kind_word`` from ``scope.disable_kind`` via the SAME
    ``_LVNET_DISABLE_KEYWORD`` table the renderer uses; a Conditional
    Disable frame's label is quoted (its decoded symbol condition), the
    other two kinds' labels (``Enabled``/``Disabled``/``[i]``) are bare --
    matching ``_render_lvnet_disabled_scope`` exactly."""
    kind_word = _LVNET_DISABLE_KEYWORD[scope.disable_kind]
    quote = scope.disable_kind is DisableStructureKind.CONDITIONAL
    return _module_frame_only_scope_signature(
        kind_word,
        scope,
        [lvnet_literal_token(f.label) if quote else f.label for f in scope.frames],
        handles,
        ambiguous,
    )


def _module_event_scope_signature(
    scope: NetlistScope, handles: _LvnetHandles, ambiguous: frozenset[str]
) -> tuple:
    """``event-structure`` (§8) -- every frame label a string literal, matching
    ``_render_lvnet_event_scope`` exactly."""
    return _module_frame_only_scope_signature(
        "event-structure",
        scope,
        [lvnet_literal_token(f.label) for f in scope.frames],
        handles,
        ambiguous,
    )


def _module_inplace_scope_signature(
    scope: NetlistScope, handles: _LvnetHandles, ambiguous: frozenset[str]
) -> tuple:
    """``in-place-element`` (§8) -- a single implicit body plus its
    border-input drive lines, matching ``_render_lvnet_inplace_scope`` and the
    parse-side ``in-place-element`` branch of ``_parsed_item_signature``."""
    body_sig = _module_body_signature(scope.frames[0].body, handles, ambiguous)
    drive_entries = tuple(
        (
            _render_lvnet_source(drive.net, handles),
            _render_lvnet_source(drive.value, handles),
        )
        for drive in scope.outputs
        if isinstance(drive, InPlaceBorderDrive)
    )
    return ("scope", _LVNET_INPLACE_SCOPE_KEYWORD, None, body_sig, drive_entries)


def _module_body_signature(
    items: list[NetlistItem], handles: _LvnetHandles, ambiguous: frozenset[str]
) -> tuple:
    out: list[tuple] = []
    for item in items:
        if isinstance(item, NetlistInstance):
            out.append(_module_instance_signature(item, handles, ambiguous))
        elif isinstance(item, NetlistScope):
            if item.kind == "case":
                out.append(_module_case_scope_signature(item, handles, ambiguous))
            elif item.kind in ("for", "while"):
                out.append(_module_loop_scope_signature(item, handles, ambiguous))
            elif item.kind == "sequence":
                out.append(_module_sequence_scope_signature(item, handles, ambiguous))
            elif item.kind == "disabled":
                out.append(_module_disabled_scope_signature(item, handles, ambiguous))
            elif item.kind == "event":
                out.append(_module_event_scope_signature(item, handles, ambiguous))
            elif item.kind == "inplace":
                out.append(_module_inplace_scope_signature(item, handles, ambiguous))
            else:
                raise LvnetUnsupportedConstructError(
                    f"netlist_signature does not yet cover scope kind {item.kind!r}"
                )
        elif isinstance(item, NetlistFeedback):
            out.append(_module_feedback_signature(item, handles))
        elif isinstance(item, NetlistConstant):
            out.append(_module_constant_signature(item, handles))
        elif isinstance(item, NetlistIndicatorDrive):
            out.append(
                (
                    "indicator-drive",
                    item.output.name,
                    _render_lvnet_source(item.output.source, handles)
                    if item.output.source is not None
                    else "?",
                )
            )
        elif isinstance(item, NetlistControlRead):
            out.append(("read", item.name))
    return tuple(out)


_FRAME_ONLY_SCOPE_KINDS = frozenset(
    {
        "flat-sequence",
        "stacked-sequence",
        "diagram-disable",
        "conditional-disable",
        "type-specialization",
        "event-structure",
    }
)


def _parsed_item_signature(
    item: ParsedBodyItem,
    types_dict: dict[str, ParsedTypeDef],
    ambiguous: frozenset[str],
) -> tuple:
    """``types_dict`` (``ParsedLvnet.types``, the §10 footnote defs) and
    ``ambiguous`` (``render_lvnet._lvnet_ambiguous_named_types``) are threaded
    through every recursive call so a node's own terminal types
    (``ParsedNode.terminals``) can resolve a by-name reference to its full
    structure -- see ``_parsed_type_ref_shape``. Constants/feedback/tunnel
    sources carry no structured type of their own (unchanged, plain-text
    comparison, matching ``netlist.NetlistConstant``'s own scope -- see
    ``_iter_lv_types_in_items``'s docstring)."""
    if isinstance(item, ParsedConstant):
        return ("constant", item.handle, item.type, item.value)
    if isinstance(item, ParsedLocalVariable):
        # Matches ``_module_instance_signature``'s ``NetlistInstanceKind.
        # LOCAL_VARIABLE`` branch exactly.
        if item.is_write:
            return ("local-variable", item.handle, "write", item.source)
        return ("local-variable", item.handle, "read")
    if isinstance(item, ParsedVIServerReference):
        return (
            "vi-server-reference",
            item.handle,
            lvnet_reference_target_token(item.target),
        )
    if isinstance(item, ParsedGlobalVariable):
        # Matches ``_module_instance_signature``'s ``NetlistInstanceKind.
        # GLOBAL_VARIABLE`` branch exactly.
        if item.is_write:
            return (
                "global-variable",
                item.handle,
                "write",
                item.global_vi,
                item.control,
                item.source,
            )
        return ("global-variable", item.handle, "read", item.global_vi, item.control)
    if isinstance(item, ParsedFeedback):
        return ("feedback", item.net, item.settings, item.init, item.each)
    if isinstance(item, ParsedIndicatorDrive):
        return ("indicator-drive", item.name, item.source)
    if isinstance(item, ParsedControlRead):
        return ("read", item.name)
    if isinstance(item, ParsedScope):
        if item.kind == "case" or item.kind in _FRAME_ONLY_SCOPE_KINDS:
            # Same 3-tuple frame shape as a case scope (label, body, drives)
            # -- only a sequence frame populates ``drives`` (the sequence
            # locals it writes).
            #
            # A CASE frame's label is its header text rebuilt from the parsed
            # values and default flag -- matching
            # ``_module_case_scope_signature``'s own ``_lvnet_case_header`` call
            # on the module side. The frame-only families keep their label
            # verbatim (bare stays bare, matching their own module-side
            # signature builders exactly).
            frames = tuple(
                (
                    _lvnet_case_header(f.values, f.is_default)
                    if item.kind == "case"
                    else f.label,
                    tuple(
                        _parsed_item_signature(i, types_dict, ambiguous) for i in f.body
                    ),
                    tuple((d.net, d.source) for d in f.drives),
                )
                for f in item.frames
            )
            signature = (
                "scope",
                item.kind,
                item.selector,
                frames,
                tuple((d.net, d.source) for d in item.inputs),
                _parsed_declarations(item),
            )
            return (*signature, item.settings) if item.kind == "case" else signature
        body_sig = tuple(
            _parsed_item_signature(i, types_dict, ambiguous) for i in item.body
        )
        if item.kind == _LVNET_INPLACE_SCOPE_KEYWORD:
            return (
                "scope",
                item.kind,
                None,
                body_sig,
                tuple((d.net, d.source) for d in item.drives),
            )
        shift_regs = tuple(
            (sr.net, sr.init, sr.each, sr.type) for sr in item.shift_registers
        )
        tunnels = tuple(
            (t.net, t.mode, t.source, t.condition, t.type) for t in item.tunnels
        )
        drives = tuple((d.net, d.source) for d in item.drives)
        return (
            "scope",
            item.kind,
            item.settings,
            body_sig,
            shift_regs,
            tunnels,
            drives,
            _parsed_declarations(item),
        )
    if isinstance(item, ParsedNode):
        terminals = tuple(
            (
                t.direction,
                t.name,
                _parsed_type_ref_shape(t.type, types_dict, ambiguous=ambiguous),
                t.driver,
                t.default,
                t.inverted,
            )
            for t in item.terminals
        )
        return (
            "node",
            item.kind,
            item.handle,
            item.component,
            item.settings,
            terminals,
        )
    raise TypeError(f"unknown parsed body item: {item!r}")  # pragma: no cover


def netlist_signature(
    module_or_parsed: NetlistModule | ParsedLvnet,
    ambiguous_named_types: frozenset[str] | None = None,
) -> tuple:
    """The full, comparable projection of an lvnet document: ``(uses,
    pattern_id, boundary, body, drives)`` -- the ``uses :`` manifest, the
    Phase 2 ``front-panel :`` section's own ``pattern_id``
    (``ConnectorPane.pattern_id``) plus its boundary block, the
    ``block-diagram :`` body, and the final boundary-output-drive block --
    computed IDENTICALLY from a real ``NetlistModule`` (reusing
    ``render_lvnet``'s own private helpers directly, e.g.
    ``_lvnet_component``/``_render_lvnet_source``/``netlist._lv_type_
    comparison_shape``, so the module side is provably what the text would
    say) and from a ``ParsedLvnet``. Excludes uid and any derived/non-
    textual field, same principle as ``boundary_signature``.

    Every type reference anywhere in the comparison (boundary, ``uses :``
    dependency interfaces, node terminals) is now the STRENGTHENED §10
    shape: a plain ``("leaf", label)`` for anything with no ``types :``
    footnote to rehydrate from (compares by its existing inline structural
    form, unchanged), or the type's FULL resolved structure once a NAMED
    enum/ring/cluster is reached -- resolved from the real ``LVType``
    graph on the module side (``_lv_type_comparison_shape``) and through
    the parsed ``types :`` footnote dict on the parsed side
    (``_parsed_type_ref_shape``, fed ``parsed.types``) -- so a passing
    round-trip now proves TYPE REHYDRATION, not just by-name equality.

    ``ambiguous_named_types`` (``render_lvnet._lvnet_ambiguous_named_types``) is
    the set of names EXCLUDED from that strengthened resolution -- a name
    that genuinely resolves to more than one distinct structure at
    different occurrences in the module (a Variant-typed field, observed
    on a real corpus VI), where the flat one-entry-per-name ``types :``
    footnote can't be trusted for every occurrence. Module side: ``None``
    (the default) computes it fresh from ``module`` itself. Parsed side:
    ``None`` defaults to the empty set (a bare ``ParsedLvnet`` has no
    independent way to detect this from text alone) -- a caller comparing
    a parsed reproduction of a SPECIFIC module's own render should compute
    ``netlist.``:func:`_lvnet_ambiguous_named_types` from that module ONCE
    and pass the SAME set to both calls, so the two sides apply an
    identical exclusion.

    Every §8 structure kind is now covered (case/for-loop/while-loop/
    flat-sequence/stacked-sequence/diagram-disable/conditional-disable/
    type-specialization/event-structure); ``LvnetUnsupportedConstructError``
    (module side) / ``LvnetParseError`` (parsed side) remain as the loud
    failure for a genuinely new construct outside that set, rather than
    silently producing an incomparable signature.
    """
    if isinstance(module_or_parsed, ParsedLvnet):
        parsed = module_or_parsed
        types_dict = parsed.types
        ambiguous = (
            ambiguous_named_types if ambiguous_named_types is not None else frozenset()
        )
        uses = tuple(
            (
                d.kind,
                d.qualified,
                d.path,
                d.unreadable,
                tuple(
                    (
                        t.direction,
                        t.name,
                        _parsed_type_ref_shape(t.type, types_dict, ambiguous=ambiguous),
                    )
                    for t in d.interface
                ),
                tuple((s.frame, s.uid) for s in d.type_specializations),
            )
            for d in parsed.uses
        )
        boundary = boundary_signature(parsed, types_dict, ambiguous)
        body = tuple(
            _parsed_item_signature(item, types_dict, ambiguous) for item in parsed.body
        )
        drives = tuple((d.name, d.source) for d in parsed.output_drives)
        return (uses, parsed.pattern_id, boundary, body, drives)

    module = module_or_parsed
    ambiguous = (
        ambiguous_named_types
        if ambiguous_named_types is not None
        else _lvnet_ambiguous_named_types(module)
    )
    uses = tuple(
        (
            d.kind.value,
            d.qualified,
            d.path,
            d.unreadable,
            _dependency_interface_signature(d.interface, ambiguous),
            tuple((s.frame, s.uid) for s in d.type_specializations),
        )
        for d in module.dependencies
    )
    # The text the signature is compared with is verbose, which names a shared
    # label's terminal by uid.
    handles = replace(_assign_lvnet_handles(module), show_ids=True)
    boundary = boundary_signature(module, ambiguous=ambiguous)
    body = _module_body_signature(module.body, handles, ambiguous)
    drives = tuple(
        (
            o.name,
            _render_lvnet_source(o.source, handles) if o.source is not None else "?",
        )
        for o in (*module.outputs, *module.off_pane_outputs)
        if not o.placed
    )
    return (uses, module.connector_pane.pattern_id, boundary, body, drives)
