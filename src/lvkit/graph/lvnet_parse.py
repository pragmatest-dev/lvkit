"""Round-trip parser for the lvnet text surface (``render_lvnet``).

See ``docs/_internal/design/netlist-language.md`` §2 (skeleton), §3 (the
terminal-line grammar), §4 (the ``=`` binding operator; §4.1 ``; default``),
§5 (the ``wiring_rule`` keyword), §7 (nodes), §8 (structures), §9 (handles
and references) for the
grammar this parses against. The losslessness check for the whole lvnet
surface is ``reconstruct_module(parse_lvnet(render_lvnet(module,
verbose=True)))`` compared with ``module`` field by field
(``netlist_compare.compare_models``).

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

A structure's header is its handle, ``<word>#<uid>``, so ``ParsedScope.uid`` is
always read from the text (``_split_structure_header``).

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
from dataclasses import dataclass, field
from enum import Enum
from typing import TypeVar

from .interface_order import WiringRequirement
from .lvnet_front_panel_line import (
    FrontPanelLine,
    read_front_panel_line,
    read_interface_line,
)
from .lvnet_grammar import (
    _BLOCK_DIAGRAM_HEADER_LINE,
    _FRONT_PANEL_HEADER_LINE,
    _LVNET_ANNOTATION_SEP,
    _LVNET_BLOCK_OPEN,
    _LVNET_DEFAULT_KEYWORD,
    _LVNET_DEP_TYPE_SPEC_RE,
    _LVNET_DRIVER_OP,
    _LVNET_INDENT_WIDTH,
    _LVNET_INSTANCE_KEYWORDS,
    _LVNET_PATTERN_KEYWORD,
    _LVNET_READ_KEYWORD,
    _LVNET_REQUIRED_KEYWORD,
    _LVNET_REQUIRED_UNWIRED,
    _LVNET_SCRIPT_KINDS,
    _LVNET_SETTING_ASSIGN,
    _LVNET_SETTING_ITEM_SEP,
    _LVNET_TERMINAL_SEP,
    _LVNET_TYPE_SEP,
    _LVNET_TYPEDEF_NAV_PREFIX,
    _LVNET_UNWIRED_KEYWORD,
    _LVNET_UNWIRED_NOTE_PREFIX,
    _STRUCTURE_WORDS_PATTERN,
    _TYPES_HEADER_LINE,
    _USES_HEADER_LINE,
    LVNET_SETTINGS_BY_KEYWORD,
)
from .lvnet_handles import (
    ControlReference,
    has_kind_handle,
    has_name_handle,
    opens_constant_line,
    opens_feedback_line,
    opens_kind_handle,
    read_constant_handle,
    read_control_reference,
    read_feedback_handle,
    read_kind_handle,
    read_name_handle,
)
from .lvnet_lex import (
    find_top_level,
    mask_terminal_names,
    read_name,
    split_top_level,
    split_type_prefix,
)
from .lvnet_quoted import (
    LvnetParseError,
    scan_quoted_literal,
    unescape_lvnet_string,
)
from .lvnet_settings import (
    read_header_settings,
    read_settings,
    read_trailing_settings,
    settings_absent,
    split_settings,
)
from .lvnet_terminal_line import HIDDEN_SETTING
from .lvnet_terminal_line_read import read_terminal_token
from .lvnet_uses_entry import read_uses_entry
from .lvnet_wire_description import split_wire_descriptions
from .netlist_models import (
    CaseSettings,
    ConstantSettings,
    FeedbackSettings,
    ForLoopSettings,
    FrontPanelSettings,
    NetlistInstanceKind,
    NodeLabelSettings,
    NodeSettings,
    StructureTerminalSettings,
    TerminalSettings,
    TypeSpecialization,
    WhileLoopSettings,
)
from .selector_text import RANGE_SEPARATOR, StringRangeText
from .structure_words import IN_PLACE_WORD, LOOP_WORDS, SEQUENCE_WORDS, STRUCTURE_WORDS

_TYPE_ENTRY_WORD = "type"

_HEADER_RE = re.compile(rf"^vi (.+){_LVNET_BLOCK_OPEN}$")
# The OPTIONAL ``uses :`` dependency-manifest header (§7a) --
# immediately after the ``vi <name> :`` header, before the boundary block
# (see ``parse_uses_block``). Rendered by ``render_lvnet_uses`` -- reuses
# ``netlist._USES_HEADER_LINE`` directly, never a second hand-spelled copy.
# The ``in ``/``out`` terminal-line shape, matched against already
# indent-stripped CONTENT -- reused for every node's own terminal block AND
# (Phase 2) the ``front-panel :`` section's boundary block, both of which
# nest at whatever depth their own header sits at (4 spaces for the
# boundary block, one level deeper than a node's own declaration for a
# node's terminals).
_TERMINAL_CONTENT_RE = re.compile(r"^(in|out)\s+(.+)$")
# The §7 header keywords a node-DECLARATION line can open with (reusing
# ``render_lvnet``'s OWN keyword table directly, rather than a second
# hand-maintained list that could drift from it).
_NODE_KEYWORDS: tuple[str, ...] = tuple(_LVNET_INSTANCE_KEYWORDS.values())
# The keywords of the nodes whose handle is ``'<name>'#<uid>``, and the one of
# them whose header may add the callee's identity.
_NAME_HANDLE_KEYWORDS = frozenset(
    word for kind, word in _LVNET_INSTANCE_KEYWORDS.items() if has_name_handle(kind)
)
_SCRIPT_KEYWORDS = frozenset(
    _LVNET_INSTANCE_KEYWORDS[kind] for kind in _LVNET_SCRIPT_KINDS
)
_KIND_HANDLE_KEYWORDS = frozenset(
    word for kind, word in _LVNET_INSTANCE_KEYWORDS.items() if has_kind_handle(kind)
)
_SUBVI_KEYWORD = _LVNET_INSTANCE_KEYWORDS[NetlistInstanceKind.SUBVI]

# A structure's handle, ``<word>#<uid>`` (§8, §9).
_STRUCTURE_HANDLE_PATTERN = re.compile(
    rf"^(?P<word>{_STRUCTURE_WORDS_PATTERN})#(?P<uid>\d+)$"
)
# A Terminal line of a structure (§8): ``in <id> : ``, ``out <id> : ``,
# ``tunnel <id> : ``, ``shift-register <id> : ``.
_STRUCTURE_TERMINAL_RE = re.compile(
    r"^(?P<head>in|out|tunnel|shift-register) "
    r"(?P<id>[A-Za-z][A-Za-z0-9]*)(?P<colon> : |$)"
)

# The OPTIONAL bottom-appendix ``types :`` footnote section header (§10,
# verbose-only) -- immediately after the final boundary-output-drive block,
# at the very end of the document (see ``parse_types_block``). Rendered by
# ``render_lvnet._render_lvnet_types`` -- reuses ``lvnet_grammar._TYPES_HEADER_LINE``
# directly, never a second hand-spelled copy.


def _validate_if_quoted(value: str, line_no: int) -> None:
    """A driver/default/constant VALUE token that (now, md §2.2/§10.3) looks
    like a quoted lvnet string literal must actually BE one, end to end --
    catches a truncated or malformed escape at parse time (loudly) instead
    of it silently surviving as opaque text into the rebuilt model.
    Every OTHER token shape (a net identifier, ``True``/``False``, a bare
    number) is untouched -- this only fires when the value's own first
    character is a literal-string open quote.
    """
    if not value.startswith('"'):
        return
    value = split_settings(value)[0] if value.endswith(")") else value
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
    """One parsed ``in ``/``out`` front-panel line (§3, §5): the label, its
    ``#<uid>`` when the label is shared, the ``@<k>`` connector-pane slot (``None``
    for a control that is not on the pane, which is how ``reconstruct_module`` tells
    an on-pane row from an off-pane one), the type, the requirement, the settings
    and the text after ``; default``."""

    name: str
    type: str
    direction: str  # "in" | "out"
    requirement: WiringRequirement
    default: str | None
    settings: FrontPanelSettings
    index: int | None = None
    uid: str | None = None


def _type_prefix(tail: str, line_no: int, line: str) -> tuple[str, str]:
    """``(the type, the text after it)`` of a line's tail, which starts with a
    type (spec §10.2); a tail that does not is a grammar violation."""
    try:
        return split_type_prefix(tail)
    except LvnetParseError as e:
        raise LvnetParseError(f"line {line_no}: {e}: {line!r}") from None


def _split_node_terminal_tail(
    tail: str, line_no: int, line: str
) -> tuple[str, str | None, str | None, bool, bool, bool]:
    """Split a NODE terminal line's post-``:`` tail into ``(type, driver,
    default, inverted, required, hidden)`` -- the node-call counterpart of
    a front-panel line: every INPUT line carries EXACTLY
    one of ``= <driver>`` / ``default <value>`` (never both, never neither
    -- ``_render_lvnet_instance``'s own invariant), optionally suffixed
    the §3 setting `inverted=True` on its source, and `required unwired` for an
    unwired input its callee requires wired; an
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
    type_str, text = _type_prefix(tail, line_no, line)
    hidden = text.startswith(f" {HIDDEN_SETTING}")
    if hidden:
        text = text[len(HIDDEN_SETTING) + 1 :]
    required = text.lstrip().startswith(_LVNET_REQUIRED_UNWIRED)
    if required:
        text = text.replace(f"{_LVNET_REQUIRED_KEYWORD} ", "", 1)
    inverted = False

    driver: str | None = None
    default: str | None = None
    eq_pos = find_top_level(text, _LVNET_DRIVER_OP)
    unwired_sep = f" {_LVNET_UNWIRED_KEYWORD}"
    un_pos = find_top_level(text, unwired_sep)
    if un_pos != -1 and (eq_pos == -1 or un_pos < eq_pos):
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
        if text[:eq_pos].strip():
            raise LvnetParseError(
                f"line {line_no}: unexpected text after the type: "
                f"{text[:eq_pos].strip()!r}: {line!r}"
            )
        driver = text[eq_pos + len(_LVNET_DRIVER_OP) :]
        if not driver:
            raise LvnetParseError(f"line {line_no}: '=' with no driver value: {line!r}")
        _validate_if_quoted(driver, line_no)
        stated = read_trailing_settings(TerminalSettings, driver, f"line {line_no}")[1]
        inverted = stated is not None and stated.inverted
    elif text.strip():
        raise LvnetParseError(
            f"line {line_no}: unexpected text after the type: {text.strip()!r}"
        )

    return type_str, driver, default, inverted, required, hidden


# ============================================================
# Body IR
# ============================================================


@dataclass(frozen=True)
class ParsedTerminalLine:
    """One ``in ``/``out`` terminal line inside a node's own block (§3, the
    node-call form): ``<terminal> : type`` plus EXACTLY one of ``driver``
    (`` = <net-or-literal>``) or ``default`` (the unwired clause as written:
    ``unwired`` or ``unwired ; default <value>``), or neither for an OUTPUT
    line. ``inverted`` is the `` ; inverted`` annotation (the spec's form
    is the §3 setting ``inverted=True``). ``name`` is ``None`` for an unnamed
    terminal, ``path`` the cluster-level names of a nested element and ``index``
    the ``@k`` when the line writes one. A structure's tunnel declaration is
    named by its bare id and has neither a path nor an index.
    """

    name: str | None
    type: str
    direction: str  # "in" | "out"
    driver: str | None
    default: str | None
    inverted: bool = False
    required: bool = False
    path: tuple[str, ...] = ()
    index: int | None = None
    hidden: bool = False


@dataclass(frozen=True)
class ParsedNode:
    """One node declaration (§7): ``<kind> <handle> [: <what>] [(<settings>)] [:]``
    plus its terminal block. A ``subvi`` / ``function`` handle is
    ``'<name>'#<uid>`` and its ``component`` is the identity a ``subvi`` writes when
    it differs from the name, unquoted; a variable's, VI Server reference's and
    formula's handle is ``<kind>#<uid>`` and its ``component`` the target it names
    (``lvnet_node_target``), as written.
    """

    kind: str  # the §7 header keyword, e.g. "subvi", "function"
    handle: str | None
    component: str | None
    # The ``(<settings>)`` of the header, its kind's dataclass; the ``component`` is
    # the header text before them.
    settings: NodeLabelSettings | None = None
    terminals: tuple[ParsedTerminalLine, ...] = ()


@dataclass(frozen=True)
class ParsedConstant:
    """``constant#<uid> : <Type> [(<settings>)] = <value>`` (§10.1) -- a single
    line, no terminal block. ``label_visible`` is ``None`` when the line does not
    say (terse text writes shown labels only)."""

    handle: str
    type: str
    value: str
    label: str | None = None
    label_visible: bool | None = None
    format: str | None = None


class DriveKind(Enum):
    """What a ``<structure>#<uid>::<terminal> = <source>`` line drives, read once
    from the terminal's name."""

    EVENT_DYNAMIC = "dynamic"  # `::dynamic`: the Event Structure's dynamic pair
    LOOP_CONDITION = "condition"  # `::condition`: a loop's conditional terminal
    SHIFT_NEXT = "shift next"  # `::shift<K>-next`: a shift register's next value
    SHIFT_INIT_BACK = "shift init-back"  # `::shift<K>-init-back<J>`
    OUTPUT_CONDITION = "output condition"  # `::out<K>-condition`
    SEQUENCE_LOCAL = "local"  # `::local<K>`: a Stacked Sequence local
    OUTPUT = "output"  # `::out<K>`, `::put<K>`: a value the structure passes out


DRIVE_NET_RE = re.compile(
    rf"^(?P<word>{_STRUCTURE_WORDS_PATTERN})#(?P<uid>\d+)"
    rf"{re.escape(_LVNET_TERMINAL_SEP)}(?P<terminal>.+)$"
)
_DRIVE_TERMINAL_KINDS: tuple[tuple[re.Pattern[str], DriveKind], ...] = (
    (re.compile(r"^dynamic$"), DriveKind.EVENT_DYNAMIC),
    (re.compile(r"^condition$"), DriveKind.LOOP_CONDITION),
    (re.compile(r"^shift\d+-next$"), DriveKind.SHIFT_NEXT),
    (re.compile(r"^shift\d+-init-back\d+$"), DriveKind.SHIFT_INIT_BACK),
    (re.compile(r"^out\d+-condition$"), DriveKind.OUTPUT_CONDITION),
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
    """``front-panel::'<label>' = <source>``, or ``front-panel::'<label>' unwired``
    (``source`` is then ``unwired``): the drive line of a front-panel indicator --
    at the end of the diagram, or inside the structure that holds its terminal.
    Its sink is a control, never a ``<structure>_<uid>::<terminal>`` net."""

    name: str
    source: str
    uid: str | None = None  # the ``#<uid>`` after the label, when it is shared


@dataclass(frozen=True)
class ParsedControlRead:
    """``read front-panel::'<label>'``: a control whose terminal sits inside this
    structure."""

    name: str
    uid: str | None = None


@dataclass(frozen=True)
class ParsedStructureTerminal:
    """One Terminal line of a structure (§8): ``<head> <id> : <Type> [(<settings>)]
    [= <source> | unwired ...]``. ``head`` is ``in``, ``out``, ``tunnel`` or
    ``shift-register``; ``driver`` the text after ``=`` and ``default`` the unwired
    clause as written (``unwired`` or ``unwired ; default <value>``)."""

    head: str
    id: str
    type: str
    settings: StructureTerminalSettings = StructureTerminalSettings()
    driver: str | None = None
    default: str | None = None


@dataclass(frozen=True)
class ParsedFeedback:
    """``feedback-node#<uid> [: <type>] (<settings>)`` + its ``::init`` and
    ``::next`` wire lines (§7). ``init`` is the source text, or ``unwired`` when the
    node is not initialized; ``next`` is ``None`` when nothing is written to it."""

    uid: str
    settings: FeedbackSettings
    init: str
    next: str | None
    type: str | None = None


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
    """A structure (§8): ``"case-structure"``, the two loop kinds
    (``"for-loop"``/``"while-loop"``), ``"flat-sequence"``/``"stacked-sequence"``,
    ``"diagram-disable"``/``"conditional-disable"``/``"type-specialization"``,
    ``"event-structure"`` and ``"in-place-element"``.

    A case and the frame-only families use ``frames`` (frame headers + per-frame
    drives); a loop and an In Place Element use ``body`` directly (their single
    implicit body, §2) plus ``drives``. Every kind opens its block with its
    ``terminals``. The two shapes don't overlap in practice -- kept as one
    dataclass because all of them are "a structure with a kind and contents," not
    because the fields are meaningful together.
    """

    kind: str  # the header word: "case-structure", "while-loop", "flat-sequence", ...
    uid: str  # the structure's own, from its handle ``<word>#<uid>``
    frames: tuple[ParsedFrame, ...] = ()  # case + frame-only families
    body: tuple[ParsedBodyItem, ...] = ()  # loop, In Place Element
    # The Terminal lines that open the block: a case's selector, a loop's N,
    # condition and i, tunnels and shift registers, an Event Structure's timeout.
    terminals: tuple[ParsedStructureTerminal, ...] = ()
    # The wires into a stacked shift register's extra left elements
    # (``<handle>::shift<K>-init-back<J>``), written with its Terminal line.
    init_back: tuple[ParsedDrive, ...] = ()
    # Drive lines of a structure with a single implicit body: a loop's condition,
    # shift register next values and output tunnels, an In Place Element's border
    # inputs.
    drives: tuple[ParsedDrive, ...] = ()
    # The structure's ``(<settings>)`` (a case, a loop); ``None`` for a structure
    # with none.
    settings: CaseSettings | ForLoopSettings | WhileLoopSettings | None = None


ParsedBodyItem = (
    ParsedNode
    | ParsedScope
    | ParsedFeedback
    | ParsedConstant
    | ParsedIndicatorDrive
    | ParsedControlRead
)


@dataclass(frozen=True)
class ParsedDependency:
    """One parsed ``uses :`` entry (§7a) -- the exact fields
    ``NetlistDependency`` renders: the §7 kind keyword (``subVI``/
    ``type-def``/``class``), the fully-qualified identity, the stored path
    (``None`` when the line carried none), and
    (§7a, verbose-only) the ordered inline connector-pane interface a
    ``subVI`` entry may carry right under its own line -- ``()`` for a
    ``class``/``typedef`` entry, an unresolved ``subVI`` dependency, or
    terse mode (``render_lvnet_uses`` never emits the block there)."""

    kind: str
    qualified: str
    path: str | None = None
    interface: tuple[FrontPanelLine, ...] = field(default_factory=tuple)
    unreadable: str | None = None
    missing: bool = False
    found: str | None = None
    strict: bool = False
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
    ``def_text`` plus the optional ``; ./path``) -- ``reconstruct_module``
    resolves a bare by-name type reference through this dict and reads each
    entry's ``path``.
    """

    vi_name: str
    uses: tuple[ParsedDependency, ...] = field(default_factory=tuple)
    pattern_id: int | None = None
    boundary: tuple[ParsedBoundaryTerminal, ...] = field(default_factory=tuple)
    body: tuple[ParsedBodyItem, ...] = field(default_factory=tuple)
    output_drives: tuple[ParsedIndicatorDrive, ...] = field(default_factory=tuple)
    # The description of each wire that has one, by the text of its source.
    wire_descriptions: dict[str, str] = field(default_factory=dict)
    types: dict[str, ParsedTypeDef] = field(default_factory=dict)


# ============================================================
# Line-oriented cursor + shared helpers
# ============================================================


class Cursor:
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


def _parse_terminal_line(cursor: Cursor, indent: int) -> ParsedTerminalLine:
    """Read one ``in ``/``out`` terminal line of a node at EXACTLY ``indent``
    spaces (``'name'@k``, §3). Any other line is a genuine grammar violation --
    raised, never silently skipped."""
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
    name: str | None
    path: tuple[str, ...] = ()
    index: int | None = None
    try:
        token, end = read_terminal_token(rest)
        name, path, index = token.name, token.path, token.index
    except LvnetParseError as error:
        raise LvnetParseError(f"line {line_no}: {error}: {line!r}") from error
    if not rest[end:].startswith(_LVNET_TYPE_SEP):
        raise LvnetParseError(
            f"line {line_no}: missing ' : <Type>' clause (§3): {line!r}"
        )
    tail = rest[end + len(_LVNET_TYPE_SEP) :]
    type_str, driver, default, inverted, required, hidden = _split_node_terminal_tail(
        tail, line_no, line
    )
    return ParsedTerminalLine(
        name=name,
        type=type_str,
        direction=direction,
        driver=driver,
        default=default,
        inverted=inverted,
        required=required,
        path=path,
        index=index,
        hidden=hidden,
    )


def _parse_terminal_block(cursor: Cursor, indent: int) -> list[ParsedTerminalLine]:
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


# ============================================================
# Body item parsing
# ============================================================


def _split_name_handle_header(
    rest: str, kw: str, line_no: int, content: str
) -> tuple[str, str | None]:
    """``(handle, identity)`` of a ``subvi`` / ``function`` header (the text after
    its keyword, without settings or closing `` :``): ``'<name>'#<uid>`` and, for a
    ``subvi``, ``: '<identity>'`` when the identity differs from the name."""
    where = f"line {line_no}: {content!r}"
    found = read_name_handle(rest)
    if found is None:
        raise LvnetParseError(f"{where}: a {kw} handle is '<name>'#<uid> (§7/§9)")
    handle, end = rest[: found[1]], found[1]
    after = rest[end:]
    if not after:
        return handle, None
    if kw != _SUBVI_KEYWORD or not after.startswith(_LVNET_TYPE_SEP):
        raise LvnetParseError(f"{where}: unexpected text after the {kw} handle")
    identity_text = after[len(_LVNET_TYPE_SEP) :]
    try:
        identity, identity_end = read_name(identity_text)
    except LvnetParseError as error:
        raise LvnetParseError(f"{where}: {error}") from error
    if identity_end != len(identity_text):
        raise LvnetParseError(f"{where}: the identity of a {kw} is one quoted name")
    return handle, identity


def _split_kind_handle_header(
    rest: str, kw: str, line_no: int, content: str
) -> tuple[str, str | None]:
    """``(handle, what)`` of a ``<kind>#<uid>`` header (the text after its keyword,
    without settings or closing `` :``): the handle and the text after `` : ``."""
    where = f"line {line_no}: {content!r}"
    handle, sep, what = (kw + rest).partition(_LVNET_TYPE_SEP)
    if read_kind_handle(kw, handle) is None:
        raise LvnetParseError(f"{where}: a {kw} handle is {kw}#<uid> (§7/§9)")
    if not sep and kw not in _SCRIPT_KEYWORDS:
        raise LvnetParseError(f"{where}: a {kw} names its target: {handle} : <target>")
    return handle, what if sep else None


def _parse_node(
    cursor: Cursor, indent: int, kw: str, content: str, line_no: int
) -> ParsedNode:
    rest = content[len(kw) :]
    if rest.startswith(" "):
        rest = rest[1:]
    if rest.endswith(_LVNET_BLOCK_OPEN):
        rest = rest[: -len(_LVNET_BLOCK_OPEN)]
    rest, settings = read_header_settings(kw, rest, f"line {line_no}: {content!r}")
    if settings is None:
        settings = settings_absent(LVNET_SETTINGS_BY_KEYWORD[kw])
    component: str | None
    if kw in _NAME_HANDLE_KEYWORDS:
        handle, component = _split_name_handle_header(rest, kw, line_no, content)
    elif kw in _KIND_HANDLE_KEYWORDS:
        handle, component = _split_kind_handle_header(rest, kw, line_no, content)
    else:
        sep_idx = rest.find(_LVNET_TYPE_SEP)
        if sep_idx == -1:
            raise LvnetParseError(
                f"line {line_no}: node declaration missing ' : <component>' "
                f"(§7): {content!r}"
            )
        handle = rest[:sep_idx]
        component = rest[sep_idx + len(_LVNET_TYPE_SEP) :]
        if not handle or " " in handle:
            raise LvnetParseError(
                f"line {line_no}: node handle must be a single space-free "
                f"token (§7/§9): {content!r}"
            )
    assert isinstance(settings, NodeLabelSettings)
    terminals = _parse_terminal_block(cursor, indent + _LVNET_INDENT_WIDTH)
    return ParsedNode(
        kind=kw,
        handle=handle,
        component=component,
        settings=settings,
        terminals=tuple(terminals),
    )


_S = TypeVar("_S", bound=NodeSettings)


def _constant_settings(text: str, cls: type[_S], line_no: int, line: str) -> _S | None:
    """The settings group between a type and its `` = <value>`` (``None`` when
    nothing stands there); anything else there is a grammar violation."""
    stripped = text.strip()
    if not stripped:
        return None
    head, settings = read_trailing_settings(cls, f" {stripped}", f"line {line_no}")
    if settings is None or head.strip():
        raise LvnetParseError(
            f"line {line_no}: unexpected text after the type: {stripped!r}: {line!r}"
        )
    return settings


def _parse_constant_line(content: str, line_no: int) -> ParsedConstant:
    """``constant#<uid> : <Type> [(<settings>)] = <value>`` (§10.1). The
    ``= <value>`` separator is found at brace DEPTH ZERO (``find_top_level``): a
    ``<Type>`` that is an inline anonymous ``enum{m = 2}`` carries its own
    ``=`` tokens, so a naive first-``" = "`` would split inside the type --
    the first DEPTH-ZERO match is always the real operator, regardless of
    what the (possibly quoted, md §2.2/§10.3) value afterward contains."""
    sep_idx = content.find(_LVNET_TYPE_SEP)
    if sep_idx == -1:
        raise LvnetParseError(
            f"line {line_no}: constant line missing ' : <Type>' (§10.1): {content!r}"
        )
    handle = content[:sep_idx]
    if read_constant_handle(handle) is None:
        raise LvnetParseError(
            f"line {line_no}: a constant line begins constant#<uid>, got "
            f"{handle!r}: {content!r}"
        )
    type_str, after = _type_prefix(
        content[sep_idx + len(_LVNET_TYPE_SEP) :], line_no, content
    )
    eq_idx = find_top_level(after, _LVNET_DRIVER_OP)
    if eq_idx == -1:
        raise LvnetParseError(
            f"line {line_no}: constant line missing ' = <value>' (§10.1): {content!r}"
        )
    settings = _constant_settings(after[:eq_idx], ConstantSettings, line_no, content)
    value = after[eq_idx + len(_LVNET_DRIVER_OP) :]
    _validate_if_quoted(value, line_no)
    return ParsedConstant(
        handle=handle,
        type=type_str,
        value=value,
        label=settings.label if settings is not None else None,
        label_visible=settings.label_visible if settings is not None else None,
        format=settings.format if settings is not None else None,
    )


def _take_feedback_wire(
    cursor: Cursor, indent: int, handle: str, terminal: str, *, required: bool
) -> str | None:
    """The source of the ``<handle>::<terminal>`` wire line at the cursor
    (``unwired`` for ``<handle>::<terminal> unwired``), or ``None`` when the next
    line is not that wire and it is not required."""
    sink = f"{handle}{_LVNET_TERMINAL_SEP}{terminal}"
    line = cursor.peek()
    content = line[indent:] if line is not None and _indent_len(line) == indent else ""
    if content == f"{sink} {_LVNET_UNWIRED_KEYWORD}":
        cursor.take()
        return _LVNET_UNWIRED_KEYWORD
    if content.startswith(f"{sink}{_LVNET_DRIVER_OP}"):
        line_no = cursor.line_no
        cursor.take()
        source = content[len(sink) + len(_LVNET_DRIVER_OP) :]
        _validate_if_quoted(source, line_no)
        return source
    if required:
        raise LvnetParseError(
            f"line {cursor.line_no}: expected the wire line '{sink} = <source>' or "
            f"'{sink} unwired' under {handle}"
        )
    return None


def _parse_feedback(
    cursor: Cursor, indent: int, content: str, line_no: int
) -> ParsedFeedback:
    """``feedback-node#<uid> [: <type>] (<settings>)``, then its ``::init`` wire
    line and, when something is written to the node, its ``::next`` wire line."""
    where = f"line {line_no}: {content!r}"
    head, settings = read_header_settings("feedback-node", content, where)
    if settings is None:
        raise LvnetParseError(f"{where}: feedback-node needs its '(delay=<n>)'")
    assert isinstance(settings, FeedbackSettings)
    handle, type_sep, type_text = head.partition(_LVNET_TYPE_SEP)
    uid = read_feedback_handle(handle)
    if uid is None:
        raise LvnetParseError(f"{where}: a feedback-node handle is feedback-node#<uid>")
    init = _take_feedback_wire(cursor, indent, handle, "init", required=True)
    assert init is not None
    each = _take_feedback_wire(cursor, indent, handle, "next", required=False)
    return ParsedFeedback(
        uid=uid,
        settings=settings,
        init=init,
        next=each,
        type=type_text.strip() if type_sep else None,
    )


def _parse_structure_terminal(cursor: Cursor, indent: int) -> ParsedStructureTerminal:
    """Read one Terminal line of a structure at EXACTLY ``indent`` spaces (§8):
    ``<head> <id> : <Type> [(<settings>)] [= <source> | unwired ...]``."""
    line_no = cursor.line_no
    line = cursor.take()
    content = line[indent:]
    m = _STRUCTURE_TERMINAL_RE.match(content)
    if m is None:
        raise LvnetParseError(
            f"line {line_no}: not a structure Terminal line: {line!r}"
        )
    if not m["colon"]:
        raise LvnetParseError(
            f"line {line_no}: missing ' : <Type>' clause (§8): {line!r}"
        )
    type_str, rest = _type_prefix(content[m.end() :], line_no, content)
    settings = StructureTerminalSettings()
    if rest.startswith(" ("):
        close = rest.index(")")
        items = [
            tuple(part.split(_LVNET_SETTING_ASSIGN, 1))
            for part in split_top_level(rest[2:close], _LVNET_SETTING_ITEM_SEP)
        ]
        if any(len(item) != 2 for item in items):
            raise LvnetParseError(f"line {line_no}: bad settings group: {line!r}")
        settings = read_settings(
            StructureTerminalSettings,
            [(a, b) for a, b in items],
            f"line {line_no}: {content!r}",
        )
        rest = rest[close + 1 :]
    _, driver, default, _, _, _ = _split_node_terminal_tail(
        type_str + rest, line_no, content
    )
    return ParsedStructureTerminal(
        head=m["head"],
        id=m["id"],
        type=type_str,
        settings=settings,
        driver=driver,
        default=default,
    )


def _parse_structure_terminals(
    cursor: Cursor, indent: int
) -> tuple[tuple[ParsedStructureTerminal, ...], tuple[ParsedDrive, ...]]:
    """The Terminal lines that open a structure's block at EXACTLY ``indent``
    spaces, with the ``init-back`` wires of a stacked shift register among them."""
    terminals: list[ParsedStructureTerminal] = []
    init_back: list[ParsedDrive] = []
    while True:
        line = cursor.peek()
        if line is None or line.strip() == "" or _indent_len(line) != indent:
            break
        content = line[indent:]
        if _STRUCTURE_TERMINAL_RE.match(content) is not None:
            terminals.append(_parse_structure_terminal(cursor, indent))
            continue
        drive = _parse_drive_line(content, cursor.line_no)
        if isinstance(drive, ParsedDrive) and drive.kind is DriveKind.SHIFT_INIT_BACK:
            cursor.take()
            init_back.append(drive)
            continue
        break
    return tuple(terminals), tuple(init_back)


def _split_structure_header(
    content: str, line_no: int
) -> tuple[str, str, NodeSettings | None] | None:
    """``(word, uid, settings)`` of a structure's header line
    ``<word>#<uid>[ (<settings>)] :``, or ``None`` when ``content`` is not one. A
    loop header's settings are required where a kind has a setting without a
    default (a While Loop's ``stop``)."""
    if not content.endswith(_LVNET_BLOCK_OPEN):
        return None
    body = content[: -len(_LVNET_BLOCK_OPEN)]
    word = body.split("#", 1)[0]
    if word not in STRUCTURE_WORDS:
        return None
    where = f"line {line_no}: {content!r}"
    handle = body
    settings: NodeSettings | None = None
    if word in LVNET_SETTINGS_BY_KEYWORD:
        handle, settings = read_header_settings(word, body, where)
        if settings is None:
            settings = settings_absent(LVNET_SETTINGS_BY_KEYWORD[word])
            if settings is None:
                raise LvnetParseError(f"{where}: a {word} header needs its settings")
    found = _STRUCTURE_HANDLE_PATTERN.match(handle)
    if found is None:
        raise LvnetParseError(
            f"{where}: a structure header is '<word>#<uid>' with its settings, "
            f"nothing else"
        )
    return word, found["uid"], settings


def _parse_loop_scope(
    cursor: Cursor,
    indent: int,
    word: str,
    uid: str,
    settings: ForLoopSettings | WhileLoopSettings,
) -> ParsedScope:
    body_indent = indent + _LVNET_INDENT_WIDTH
    terminals, init_back = _parse_structure_terminals(cursor, body_indent)
    body, drives = _parse_items(cursor, body_indent)
    return ParsedScope(
        kind=word,
        uid=uid,
        body=tuple(body),
        terminals=terminals,
        init_back=init_back,
        drives=tuple(drives),
        settings=settings,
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
        f'line {frame_line_no}: expected \'frame "<value>"[, "<value>"]'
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
    cursor: Cursor,
    indent: int,
    content: str,
    line_no: int,
    uid: str,
    settings: CaseSettings,
) -> ParsedScope:
    frame_indent = indent + _LVNET_INDENT_WIDTH
    body_indent = indent + _LVNET_INDENT_WIDTH * 2
    terminals, _ = _parse_structure_terminals(cursor, frame_indent)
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
        kind="case-structure",
        uid=uid,
        frames=tuple(frames),
        terminals=terminals,
        settings=settings,
    )


def _parse_labeled_frames(
    cursor: Cursor,
    frame_indent: int,
    body_indent: int,
) -> tuple[tuple[ParsedStructureTerminal, ...], list[ParsedFrame]]:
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
    terminals, _ = _parse_structure_terminals(cursor, frame_indent)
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
    return terminals, frames


def _parse_sequence_scope(
    cursor: Cursor, indent: int, word: str, uid: str, line_no: int
) -> ParsedScope:
    """``flat-sequence#<uid> :`` / ``stacked-sequence#<uid> :`` (§8) -- ``frame [i] :``
    per frame, matching ``_render_lvnet_sequence_scope`` exactly."""
    terminals, frames = _parse_labeled_frames(
        cursor,
        indent + _LVNET_INDENT_WIDTH,
        indent + _LVNET_INDENT_WIDTH * 2,
    )
    if not frames:
        raise LvnetParseError(f"line {line_no}: {word} scope has no frames (§8)")
    return ParsedScope(kind=word, uid=uid, frames=tuple(frames), terminals=terminals)


def _parse_frame_only_scope(
    cursor: Cursor, indent: int, word: str, uid: str, line_no: int
) -> ParsedScope:
    """``diagram-disable#<uid> :`` / ``conditional-disable#<uid> :`` /
    ``type-specialization#<uid> :`` / ``event-structure#<uid> :`` (§8): a block of
    ``frame <label> :`` blocks, matching ``_render_lvnet_disabled_scope`` and
    ``_render_lvnet_event_scope`` exactly."""
    terminals, frames = _parse_labeled_frames(
        cursor, indent + _LVNET_INDENT_WIDTH, indent + _LVNET_INDENT_WIDTH * 2
    )
    if not frames:
        raise LvnetParseError(f"line {line_no}: {word} scope has no frames (§8)")
    return ParsedScope(kind=word, uid=uid, frames=tuple(frames), terminals=terminals)


def _parse_inplace_scope(cursor: Cursor, indent: int, uid: str) -> ParsedScope:
    """``in-place-element#<uid> :`` (§8) -- a single implicit body (like a loop, via
    ``body``, NOT ``frames``), matching ``_render_lvnet_inplace_scope``
    exactly: no ``frame`` sub-headers. Its bare ``<handle>::put<k> = <source>``
    lines are the values the body wires into its border nodes' inputs
    (``ParsedScope.drives``)."""
    body_indent = indent + _LVNET_INDENT_WIDTH
    body, drives = _parse_items(cursor, body_indent)
    return ParsedScope(
        kind=IN_PLACE_WORD, uid=uid, body=tuple(body), drives=tuple(drives)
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
    masked = mask_terminal_names(content)
    if content.endswith(unwired_suffix):
        net = content[: -len(unwired_suffix)]
        if find_top_level(masked, _LVNET_TYPE_SEP) == -1:
            control = _control_sink(net, line_no)
            if control is not None:
                return ParsedIndicatorDrive(
                    name=control.name,
                    source=_LVNET_UNWIRED_KEYWORD,
                    uid=control.uid,
                )
            if DRIVE_NET_RE.match(net):
                kind, structure_uid = classify_drive(net)
                return ParsedDrive(
                    net=net,
                    source=_LVNET_UNWIRED_KEYWORD,
                    kind=kind,
                    structure_uid=structure_uid,
                )
    sep = find_top_level(masked, _LVNET_DRIVER_OP)
    if sep == -1:
        return None
    type_sep = find_top_level(masked, _LVNET_TYPE_SEP)
    if type_sep != -1 and type_sep < sep:
        return None
    source = content[sep + len(_LVNET_DRIVER_OP) :]
    _validate_if_quoted(source, line_no)
    sink = content[:sep]
    control = _control_sink(sink, line_no)
    if control is not None:
        return ParsedIndicatorDrive(name=control.name, source=source, uid=control.uid)
    if _LVNET_TERMINAL_SEP not in sink:
        raise LvnetParseError(
            f"line {line_no}: a drive line's sink is a structure's "
            f"<structure>_<uid>::<terminal> or front-panel::'<label>': {content!r}"
        )
    kind, structure_uid = classify_drive(sink)
    return ParsedDrive(net=sink, source=source, kind=kind, structure_uid=structure_uid)


def _control_sink(text: str, line_no: int) -> ControlReference | None:
    """The control ``text`` is, when it is exactly ``front-panel::'<label>'[#<uid>]``;
    ``None`` when it does not open that way."""
    try:
        found = read_control_reference(text)
    except LvnetParseError as error:
        raise LvnetParseError(f"line {line_no}: {error}") from error
    if found is None:
        return None
    if found[1] != len(text):
        raise LvnetParseError(
            f"line {line_no}: unexpected text after the control {text[: found[1]]!r}"
        )
    return found[0]


def _parse_one_item_or_drive(
    cursor: Cursor, indent: int, content: str, line_no: int
) -> ParsedBodyItem | ParsedDrive:
    drive = _parse_drive_line(content, line_no)
    if drive is not None:
        return drive
    if content.startswith(f"{_LVNET_READ_KEYWORD} "):
        control = _control_sink(content[len(_LVNET_READ_KEYWORD) + 1 :], line_no)
        if control is None:
            raise LvnetParseError(
                f"line {line_no}: 'read' names a control, front-panel::'<label>': "
                f"{content!r}"
            )
        return ParsedControlRead(name=control.name, uid=control.uid)
    if opens_constant_line(content):
        return _parse_constant_line(content, line_no)
    if opens_feedback_line(content):
        return _parse_feedback(cursor, indent, content, line_no)
    for kw in _NODE_KEYWORDS:
        if content.startswith(kw + " ") or (
            kw in _KIND_HANDLE_KEYWORDS and opens_kind_handle(kw, content)
        ):
            return _parse_node(cursor, indent, kw, content, line_no)
    header = _split_structure_header(content, line_no)
    if header is not None:
        word, uid, settings = header
        if word in LOOP_WORDS:
            assert isinstance(settings, ForLoopSettings | WhileLoopSettings)
            return _parse_loop_scope(cursor, indent, word, uid, settings)
        if word == "case-structure":
            assert isinstance(settings, CaseSettings)
            return _parse_case_scope(cursor, indent, content, line_no, uid, settings)
        if word in SEQUENCE_WORDS:
            return _parse_sequence_scope(cursor, indent, word, uid, line_no)
        if word == IN_PLACE_WORD:
            return _parse_inplace_scope(cursor, indent, uid)
        return _parse_frame_only_scope(cursor, indent, word, uid, line_no)
    raise LvnetParseError(f"line {line_no}: unrecognized body line: {content!r}")


def _should_stop(cursor: Cursor, indent: int, stop_prefixes: tuple[str, ...]) -> bool:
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
    cursor: Cursor, indent: int, stop_prefixes: tuple[str, ...] = ()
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
    cursor: Cursor, indent: int
) -> tuple[tuple[FrontPanelLine, ...], tuple[TypeSpecialization, ...]]:
    """Read a ``subvi`` ``uses :`` entry's inline connector-pane interface (lvnet
    §7a, verbose-only), immediately following that entry's own line, at EXACTLY
    ``indent`` spaces: one ``in``/``out`` line per terminal
    (``read_interface_line``: the label, ``@k``, the type and the requirement
    word, no source). Stops at the first line that isn't one: a dedent back to the
    next ``uses :`` entry (4-space) or the front-panel block (2-space), or the end
    of the manifest. Absent entirely (``()``) for a ``class``/``type-def`` entry or
    an unresolved ``subvi`` dependency. The ``in``/``out`` lines are followed, for
    a saved copy of a malleable VI, by one ``type-specialization (frame=N) (id
    UID)`` line per Type Specialization Structure (§7a), returned beside them.
    """
    terminals: list[FrontPanelLine] = []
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
        where = f"line {cursor.line_no}"
        cursor.take()
        terminals.append(read_interface_line(content, where))
    return tuple(terminals), tuple(specializations)


def parse_uses_block(cursor: Cursor) -> tuple[ParsedDependency, ...]:
    """Parse the OPTIONAL ``uses :`` dependency manifest (§7a), immediately after
    the ``vi <name> :`` header, before the boundary block. Absent entirely (``()``)
    when the next line isn't exactly the ``uses :`` header: ``render_lvnet`` leaves
    the section out when there are no dependencies, so its absence is never an
    error.

    Once inside a confirmed ``uses :`` block, every entry line is at EXACTLY
    4-space indent (one level deeper than the header's 2 spaces); the boundary
    block's own ``in ``/``out`` lines are 2-space, so indent alone ends this block.
    Each entry is read by ``read_uses_entry``.
    """
    if cursor.peek() != _USES_HEADER_LINE:
        return ()
    cursor.take()
    entries: list[ParsedDependency] = []
    while True:
        line = cursor.peek()
        if line is None or _indent_len(line) != 4:
            break
        where = f"line {cursor.line_no}"
        cursor.take()
        entry = read_uses_entry(line[4:], where)
        interface, specializations = (
            ((), ())
            if entry.unreadable is not None
            else _parse_dependency_interface(cursor, _USES_INTERFACE_INDENT)
        )
        entries.append(
            ParsedDependency(
                kind=entry.kind.lvnet_word,
                qualified=entry.qualified,
                path=entry.path,
                interface=interface,
                unreadable=entry.unreadable,
                missing=entry.missing,
                found=entry.found,
                strict=entry.strict,
                type_specializations=specializations,
            )
        )
    if not entries:
        raise LvnetParseError(
            "'uses :' header present but the block has no dependency entries"
        )
    return tuple(entries)


def _parse_boundary_terminal_line(
    content: str, line_no: int, line: str
) -> ParsedBoundaryTerminal:
    """Parse one already indent-stripped ``in ``/``out`` front-panel CONTENT line
    (§3, §5), shared by ``_parse_front_panel_block``."""
    row = read_front_panel_line(content, f"line {line_no}")
    if row.default is not None:
        _validate_if_quoted(row.default, line_no)
    return ParsedBoundaryTerminal(
        name=row.name,
        type=row.type,
        direction="in" if row.direction == "input" else "out",
        requirement=row.requirement,
        default=row.default,
        settings=row.settings,
        index=row.index,
        uid=row.uid,
    )


def _parse_front_panel_block(
    cursor: Cursor,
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
    cursor: Cursor,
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


def parse_types_block(cursor: Cursor) -> dict[str, ParsedTypeDef]:
    """Parse the OPTIONAL ``types :`` section (spec §10.2), at the very end of the
    document. Absent entirely (``{}``) when the next line isn't exactly the
    ``types :`` header -- the section is left out when the VI has no named
    types, so its absence is never itself an error.

    Each entry is ``type '<identity>' : <definition>[ ; ./path]`` at 4-space
    indent (one level deeper than the header's 2 spaces): the definition is
    one type, and what follows it is the typedef's recorded path (a leading
    ``./`` is removed).
    """
    if cursor.peek() != _TYPES_HEADER_LINE:
        return {}
    cursor.take()
    defs: dict[str, ParsedTypeDef] = {}
    entry_prefix = f"{_TYPE_ENTRY_WORD} "
    while True:
        line = cursor.peek()
        if line is None or _indent_len(line) != 4:
            break
        line_no = cursor.line_no
        cursor.take()
        content = line[4:]
        try:
            if not content.startswith(entry_prefix):
                raise LvnetParseError("not a type entry")
            identity, end = read_name(content, len(entry_prefix))
            if not content.startswith(_LVNET_TYPE_SEP, end):
                raise LvnetParseError("missing ' : <definition>'")
            def_text, rest = split_type_prefix(content[end + len(_LVNET_TYPE_SEP) :])
        except LvnetParseError as e:
            raise LvnetParseError(
                f"line {line_no}: expected a 'types :' entry "
                f"\"type '<identity>' : <definition>\" (§10.2): {e}: {line!r}"
            ) from None
        path: str | None = None
        if rest:
            if not rest.startswith(_LVNET_ANNOTATION_SEP):
                raise LvnetParseError(
                    f"line {line_no}: text after the definition: {rest!r}"
                )
            path_suffix = rest[len(_LVNET_ANNOTATION_SEP) :]
            path = (
                path_suffix[len(_LVNET_TYPEDEF_NAV_PREFIX) :]
                if path_suffix.startswith(_LVNET_TYPEDEF_NAV_PREFIX)
                else (path_suffix or None)
            )
        defs[identity] = ParsedTypeDef(def_text=def_text, path=path)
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

    body_lines, wire_descriptions = split_wire_descriptions(lines)
    cursor = Cursor(body_lines, pos=1)
    uses = parse_uses_block(cursor)
    pattern_id, boundary = _parse_front_panel_block(cursor)
    body_items, structure_drives = _parse_block_diagram_block(cursor)
    type_defs = parse_types_block(cursor)
    if structure_drives:
        raise LvnetParseError(
            f"the diagram drives {structure_drives[0].net!r}, which is a "
            f"structure's terminal (§8): that line belongs inside the structure"
        )
    if any(isinstance(item, ParsedControlRead) for item in body_items):
        raise LvnetParseError(
            "'read front-panel::<label>' belongs inside a structure (§8): a control "
            "on the VI's own diagram has no line"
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
        wire_descriptions=wire_descriptions,
    )


def _unquote_name_token(raw: str) -> str:
    """A §10 member/ordinal or field NAME as parsed -> its real value: a
    quoted token is unescaped (``lvnet_name_token``'s inverse), a bare token
    passes through. Mirrors the module side, which compares by the raw name."""
    raw = raw.strip()
    if raw.startswith('"'):
        return unescape_lvnet_string(raw)
    return raw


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
