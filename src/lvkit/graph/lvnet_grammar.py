"""lvnet grammar constants -- the exact punctuation/keyword literals the
lvnet text format (§2-§10) is built from.

Defined ONCE here (this module is the grammar's render source-of-truth) and
imported verbatim into ``netlist.py`` (render), ``lvnet_parse.py`` (parse),
and ``lvnet_reconstruct.py`` (rehydrate), so render/parse/reconstruct can
never silently drift onto two slightly different literals for the same
token. This is a LEAF module -- it imports nothing from ``.netlist``,
``.lvnet_parse``, or ``.lvnet_reconstruct``.
"""

from __future__ import annotations

import re

from ..models import DisableStructureKind, TunnelMode
from ..parser.flags import MECHANICAL_ACTION_NAMES
from .netlist_models import (
    CaseSettings,
    FeedbackSettings,
    ForLoopSettings,
    FunctionSettings,
    NetlistInstanceKind,
    NodeSettings,
    ReferenceTargetKind,
    SharedVariableSettings,
    ShiftRegisterSettings,
    WhileLoopSettings,
)

# ------------------------------------------------------------------
# Grammar delimiters -- the exact punctuation/keyword literals §2-§10 is
# built from. Defined ONCE here (this module is the grammar's render
# source-of-truth) and imported verbatim into lvnet_parse.py/lvnet_
# reconstruct.py, so a round-trip can never silently break from render and
# parse drifting onto two slightly different literals for the same token.
#
# Two near-identical-looking fragments are DELIBERATELY kept separate,
# never folded together:
# - ``_LVNET_TYPE_SEP`` (`` : ``, fixed-width) vs. ``_LVNET_BLOCK_OPEN``
#   (`` :``, no trailing space) -- a terminal's ``name : Type`` clause is a
#   different grammar role from a construct header's trailing block-opener
#   (``case <sel> :``, ``vi <name> :``, ``while-loop :``, ...), even though
#   both happen to contain a colon.
# - A COLUMN-ALIGNED line (``_render_term_group``'s ``: ``/its caller's
#   ``= `` trailing text, and the padded output-drive line's own ``= ``)
#   never routes through these fixed-width constants -- the leading space
#   there comes from ``str.ljust`` padding, not from the literal itself, so
#   gluing those call sites to the 3-char constants would either double a
#   space or force a derivation for no real drift-safety gain (the parse
#   side recovers the split by SEARCHING for the fixed-width token with
#   ``str.find``, which already tolerates arbitrary extra padding either
#   side of it). Left as documented one-off literals at their call sites.
# ------------------------------------------------------------------
# The single indent unit -- ONE nesting level of every lvnet block. The whole
# renderer nests by string-concatenating this (``indent + _LVNET_INDENT``); the
# parser recovers a level by its width (``_LVNET_INDENT_WIDTH``), so the two
# sides share one source of truth and can't drift on how deep a level is.
_LVNET_INDENT = "  "
_LVNET_INDENT_WIDTH = len(_LVNET_INDENT)
_LVNET_TYPE_SEP = " : "  # `name : Type` / `handle : component` (§3/§7)
_LVNET_DRIVER_OP = " = "  # `= driver` / `name = def` (§4/§7/§8/§10)
_LVNET_BLOCK_OPEN = " :"  # trailing block-opener (§2/§7/§8)
_LVNET_ANNOTATION_SEP = " ; "  # fixed-width trailing-annotation sep (§6)
_LVNET_TERMINAL_SEP = "::"  # `<handle>::<terminal>` / structure-scoped net (§9)
_LVNET_TYPEDEF_NAV_PREFIX = "./"  # the `; ./path` nav clause's own prefix
# The `uses :` manifest's own qualified;path separator -- a padding-
# tolerant sibling of ``_LVNET_ANNOTATION_SEP`` (2 chars, not 3: the space
# before it comes from ``_lvnet_capped_pad``'s column padding, same
# reasoning as the column-aligned one-offs above) -- kept as its own named
# constant rather than a one-off because, unlike those, BOTH render
# (``render_lvnet_uses``) and parse (``_parse_uses_block``) spell it out
# as a literal, so it is a genuine cross-file drift risk.
_LVNET_DEP_PATH_SEP = "; "
# The verbose-only markers that end a ``uses :`` entry: ``(missing)`` for a
# dependency whose file was not found, ``(found <path>)`` for a file found
# somewhere other than where its stored path points.
_LVNET_DEP_MISSING = " (missing)"
_LVNET_DEP_FOUND_OPEN = " (found "
_LVNET_ENUM_OPEN = "enum{"  # §10 lossless enum/ring/cluster open tokens
_LVNET_RING_OPEN = "ring{"
_LVNET_CLUSTER_OPEN = "Cluster{"
# The ``(<settings>)`` group of a node or structure header (§3): ``name=value``
# items joined by ``, ``, no spaces around the ``=`` (the spaced `` = `` stays the
# binding operator, §4).
_LVNET_SETTING_ASSIGN = "="
_LVNET_SETTING_ITEM_SEP = ", "
# Each header keyword that carries settings -> the dataclass of its settings (one
# per kind, ``netlist_models``). The reader looks the kind up here.
LVNET_SETTINGS_BY_KEYWORD: dict[str, type[NodeSettings]] = {
    "function": FunctionSettings,
    "while-loop": WhileLoopSettings,
    "for-loop": ForLoopSettings,
    "case": CaseSettings,
    "feedback-node": FeedbackSettings,
    "shift-register": ShiftRegisterSettings,
    "shared-variable": SharedVariableSettings,
}
# The terminal names of a loop's drive lines: ``loop_<uid>::N`` (a For Loop's
# count wire) and ``loop_<uid>::condition`` (the wire on its conditional
# terminal).
_LVNET_LOOP_COUNT_TERMINAL = "N"
_LVNET_LOOP_CONDITION_TERMINAL = "condition"
# The unwired mark in a drive position that has no value to show.
_LVNET_UNWIRED = "?"

# A sequence local's drive position holds ``(sequence local unreadable
# "<reason>")`` instead of a source when its wiring is not one LabVIEW allows.
_LVNET_SEQUENCE_LOCAL_UNREADABLE = "sequence local unreadable"
# The problem mark of a unit lvnet could not read, written ``(unreadable "<reason>")``:
# a ``uses :`` ``assembly`` entry for a .NET assembly link record that could not be
# read, a ``shared-variable`` header whose library link could not be read.
_LVNET_UNREADABLE_MARK = "unreadable"
_LVNET_DEFAULT_KEYWORD = "default"  # the §4 non-empty-value keyword
_LVNET_UNWIRED_KEYWORD = "unwired"  # the §4 not-connected keyword
# What introduces the value of an unwired input that is not the empty value.
_LVNET_UNWIRED_NOTE_PREFIX = f"{_LVNET_UNWIRED_KEYWORD} ; {_LVNET_DEFAULT_KEYWORD} "
# A named type's value with every field at its default: ``Type()`` (§4).
_LVNET_DEFAULT_CONSTRUCTOR_SUFFIX = "()"
# The words a front-panel control name must not spell BARE (§4): each reads as
# a literal or reserved form wherever a net name is read -- a Boolean literal,
# the Not-a-Path literal, the unwired-driver mark, the unwired-default
# keyword.
_LVNET_RESERVED_CONTROL_NAMES = frozenset(
    {"True", "False", "NotAPath", "default", "unwired", "?"}
)
# A control whose terminal sits inside a structure is read there: ``read <Control>``.
_LVNET_READ_KEYWORD = "read"
_LVNET_REFERENCE_KEYWORD = "vi-server-reference"
# A control name that opens with one of these reads as the construct the
# prefix introduces: a ``Path(...)`` literal, a ``(default <Type>)`` or other
# parenthesised form, the ``read <control>`` line, and the border constructs a
# loop body hands back to its own parser.
_LVNET_RESERVED_CONTROL_PREFIXES = (
    "Path(",
    "(",
    f"{_LVNET_READ_KEYWORD} ",
    "shift-register ",
    "tunnel ",
)
# The §5 boundary-row front-panel caption clause: ``caption "<text>"``, or
# ``caption hidden "<text>"`` when the caption is set but not shown.
_LVNET_CAPTION_KEYWORD = "caption"
_LVNET_CAPTION_HIDDEN_KEYWORD = "hidden"
# The §5 boundary-row start-state words, written between the requirement and
# the ``default`` clause: ``starts-hidden`` for a control hidden when the VI
# starts, and ``starts-disabled`` / ``starts-grayed-out`` for a Disabled value
# of 1 / 2 (``FPTerminal.starts_hidden`` / ``enable_state``).
_LVNET_STARTS_HIDDEN_WORD = "starts-hidden"
_LVNET_STARTS_ENABLE_WORDS = {1: "starts-disabled", 2: "starts-grayed-out"}
# A Boolean's Mechanical Action other than Switch When Pressed (0), written after
# the start-state words: ``mech-switch-when-released`` ...
# ``mech-latch-until-released`` for the values 1-5 (``FPTerminal.mechanical_action``).
_LVNET_MECH_ACTION_WORDS = {
    value: "mech-" + name.lower().replace(" ", "-")
    for value, name in enumerate(MECHANICAL_ACTION_NAMES)
    if value
}
# The OPTIONAL bottom-appendix `types :` footnote section header (§10) and
# the OPTIONAL `uses :` dependency-manifest header (§2/§7) -- each its own
# full line (2-space indent), matched verbatim by lvnet_parse.py.
_TYPES_HEADER_LINE = f"{_LVNET_INDENT}types :"
_USES_HEADER_LINE = f"{_LVNET_INDENT}uses :"
_TYPEDEF_KEYWORD = "typedef"  # the `.ctl` module header keyword (§2.1)
_TYPE_KEYWORD = "type"  # a typedef module's `type : <def>` line (§2.1)
_FIELDS_HEADER_LINE = f"{_LVNET_INDENT}fields{_LVNET_BLOCK_OPEN}"
# Phase 2 (lvnet redesign): the LV-mirroring section layout -- a VI's own
# connector pane (`front-panel :`, OPTIONAL -- omitted when the pane is
# empty and the pattern is unknown) and its diagram body (`block-diagram :`,
# ALWAYS present). Both are 2-space-indent section headers, exactly like
# `uses :`/`types :` above -- their own content nests one level deeper (4
# spaces), matched verbatim by lvnet_parse.py.
_FRONT_PANEL_HEADER_LINE = f"{_LVNET_INDENT}front-panel :"
_BLOCK_DIAGRAM_HEADER_LINE = f"{_LVNET_INDENT}block-diagram :"
# The `front-panel :` section's own `pattern : <conId>` line keyword (§2's
# connector-pane identity) and the unconditional `@<index>` trailing column
# every ON-PANE boundary terminal row gains (present in BOTH terse and
# verbose -- pane slot identity is structural, not a lossless-verbosity
# nicety, unlike the `<requirement>`/`default <value>` clause it sits next
# to). OFF-PANE terminals (a front-panel control not on the connector pane)
# are not surfaced by this pass -- deferred, needs build-side plumbing.
_LVNET_PATTERN_KEYWORD = "pattern"
_LVNET_PANE_INDEX_PREFIX = "@"

# Column-alignment caps (lvnet §14: "density is a view concern"). A single
# outlier terminal -- a named enum with ~300 members shown structurally
# because it happens to be anonymous, or just a long field/type name --
# must not drag every SIBLING line's column out to match it (the event-VI
# regression this pass fixes: one 1267-char line of near-total whitespace).
# Chosen so a normal name/type ("methodName (\"runTest\")", "TestCase.lvclass")
# aligns exactly as before; only a genuine outlier overflows on its own.
_LVNET_NAME_CAP = 32
_LVNET_TYPE_CAP = 40

# The OPTIONAL trailing ``(id <uid>)`` structure-identity annotation on a
# scope header line (§8, verbose-only -- render_lvnet's own render-
# rehydration axis, md §11, not a readability nicety: terse output never
# carries it, byte-identical to before this constant existed). Every
# ``NetlistScope`` -- case/for-loop/while-loop/flat-sequence/stacked-
# sequence/diagram-disable/conditional-disable/type-specialization/
# event-structure -- carries a real BD ``uid`` (``netlist_build.uid_of``),
# but only a structure that also happens to drive an output tunnel (case/
# loop's shift-register/output-tunnel merges, or a sequence/disabled/event
# structure's own output tunnel -- see ``_frame_net_name_gn``) ever spells
# that uid into a net name (``case_UID::outK`` etc, below) -- a structure
# with NO such output (e.g. a case/loop with no output tunnel/shift
# register, or a sequence/disabled/event structure that drives nothing out)
# has NO way to recover its own identity from the body text otherwise.
# Verified against the real corpus (``.tmp/probe_scope_uid_gap.py``): WITHOUT
# this annotation, ``WaveGen.vi``/``VI Tester Menu Launch.vi``/``Graphical
# Test Runner - Main UI - .vi`` each reconstruct one or more scopes with a
# freshly-minted uid instead of the original's -- a real, not theoretical,
# graph-identity round-trip gap. Kept as its own named constant (mirrors
# ``_LVNET_DEP_PATH_SEP``'s reasoning above): BOTH render
# (``render_lvnet._lvnet_scope_id_suffix``) and parse
# (``lvnet_parse._split_scope_header_id``) spell it out as a literal.
_LVNET_SCOPE_ID_PREFIX = " (id "
# The same suffix names a front-panel terminal on its ``front-panel :`` row and on
# its drive / ``read`` line, when its label is shared: ``Rate (id 5020) = 3``.
# A number followed by the enum or ring item it names: `2 (verify)`.
_LVNET_NUMBER_ITEM_RE = re.compile(r"^(-?\d+) \((.+)\)$")
_LVNET_ID_SUFFIX_RE = re.compile(r" \(id (\d+)\)$")


def lvnet_id_suffix(uid: str | None) -> str:
    """`` (id <uid>)``, or nothing for a terminal without an identity."""
    return f"{_LVNET_SCOPE_ID_PREFIX}{uid})" if uid is not None else ""


def split_id_suffix(token: str) -> tuple[str, str | None]:
    """A name token and the uid of its trailing `` (id <uid>)``, if it has one."""
    m = _LVNET_ID_SUFFIX_RE.search(token)
    return (token[: m.start()], m.group(1)) if m is not None else (token, None)


# A structure-scoped net name (``case_UID.outK``/``loop_UID.shiftK``/
# ``loop_UID.outK``/``sequence_UID.outK``/``disabled_UID.outK``/
# ``event_UID.outK`` -- built by ``_gamma_net_name_gn``/``_eta_net_name_gn``/
# ``_mu_net_name_gn``/``_frame_net_name_gn``; Phase 3: ``UID`` is the
# structure's own stable BD uid, not a small per-structure counter) always
# has this exact ``<prefix>_<uid>.<rest>`` shape -- ONE dot, never more. A
# boundary control's bare name and a feedback net (``fbK``) have no dot at
# all and never match.
_LVNET_STRUCTURE_NET_RE = re.compile(
    r"^((?:case|loop|sequence|disabled|event|inplace)_\d+)\.(.+)$"
)

# A front-panel control name that spells a RENDERED structure net
# (``case_UID::outK``, ``loop_UID::i``, ...) or a Feedback Node net (``fbK``)
# would be read back as that net, so it renders quoted.
_LVNET_STRUCTURE_NET_TEXT_RE = re.compile(
    r"^(?:(?:case|loop|sequence|disabled|event|inplace)_\d+::|fb\d+$)"
)

# ``LOCAL_VARIABLE`` (now designed, §7 revised again): a read/write TAP on a
# control's own net, not a generic `<keyword> <handle> : <component>` +
# terminal-block declaration -- it carries no component identity of its own
# (the tapped control's own `front-panel :` row already names the type) and
# no terminal block (a read's single output/a write's single input is spelled
# inline: `local-variable <handle> : read` / `local-variable <handle> :
# write = <source>`). Rendered by its own dedicated branch in
# ``_render_lvnet_instance`` -- kept OUT of ``_LVNET_INSTANCE_KEYWORDS`` below
# for the same reason ``feedback-node`` is: its shape doesn't fit the generic
# dict-lookup + terminal-block path.

# ``VI_SERVER_REFERENCE``: a Control Reference constant, one line
# ``vi-server-reference <handle> : <target>`` with no terminal block. The target is
# ``This VI`` / ``This Application`` (the class its type records), ``?`` (neither
# is decoded) or the control it references as a §4 control-name token (a control
# named like one of the three is quoted).
_LVNET_REFERENCE_TARGET_WORDS: dict[ReferenceTargetKind, str] = {
    ReferenceTargetKind.THIS_VI: "This VI",
    ReferenceTargetKind.THIS_APPLICATION: "This Application",
    ReferenceTargetKind.UNKNOWN: "?",
}

# The §7 header keyword for every instance kind that DOES declare itself via
# the generic ``<keyword> <handle> : <component>`` + terminal-block form
# (everything except ``LOCAL_VARIABLE``, handled separately above, and
# ``NetlistFeedback`` -- not a ``NetlistInstanceKind`` at all).
#
# ``IN_PLACE_ELEMENT`` is deliberately ABSENT: an In Place Element Structure
# is no longer projected as a flat instance at all (the graph-native builder
# emits it as a ``NetlistScope`` of kind ``"inplace"`` -- see
# ``netlist_build._build_inplace_scope_gn`` / ``render_lvnet.
# _render_lvnet_inplace_scope``), so it never reaches the generic instance
# render/parse path. Keeping the keyword here would also make
# ``lvnet_parse._NODE_KEYWORDS`` match the ``in-place-element (id N) :`` scope
# header as a node line before the scope dispatch ever saw it.
_LVNET_INSTANCE_KEYWORDS: dict[NetlistInstanceKind, str] = {
    NetlistInstanceKind.SUBVI: "subVI",
    NetlistInstanceKind.FUNCTION: "function",
    NetlistInstanceKind.PROPERTY_NODE: "property-node",
    NetlistInstanceKind.INVOKE_NODE: "invoke-node",
    NetlistInstanceKind.FORMULA_NODE: "formula-node",
    NetlistInstanceKind.EXPRESSION_NODE: "expression-node",
    NetlistInstanceKind.SHARED_VARIABLE: "shared-variable",
}

# The lvnet §8 scope header keyword for an In Place Element Structure --
# rendered/parsed as a scope (single implicit body, like a loop), NOT an
# instance (see ``_LVNET_INSTANCE_KEYWORDS`` above for why it is not there).
_LVNET_INPLACE_SCOPE_KEYWORD = "in-place-element"

# The instance kinds whose header's component is the node's formula text as one
# quoted literal (§4), or absent when the VI stores no text.
_LVNET_SCRIPT_KINDS = frozenset(
    {NetlistInstanceKind.FORMULA_NODE, NetlistInstanceKind.EXPRESSION_NODE}
)
_LVNET_SCRIPT_KEYWORDS = frozenset(
    _LVNET_INSTANCE_KEYWORDS[kind] for kind in _LVNET_SCRIPT_KINDS
)

# ``EtaMerge.mode`` -> lvnet §8's border-construct WORD ("mode: auto-indexing |
# last-value | concatenating | pass-through"). Purely a display remap; a mode-less
# tunnel renders the honest ``"?"``.
_LVNET_TUNNEL_MODE_WORD: dict[TunnelMode, str] = {
    TunnelMode.INDEXING: "auto-indexing",
    TunnelMode.LAST_VALUE: "last-value",
    TunnelMode.CONCATENATING: "concatenating",
    TunnelMode.PASSTHROUGH: "pass-through",
}


def _lvnet_tunnel_mode_word(mode: TunnelMode | None) -> str:
    return _LVNET_TUNNEL_MODE_WORD[mode] if mode is not None else "?"

# ``DisableStructureKind`` -> lvnet §8's disable-family structure KEYWORD.
# Straight from the §8 table -- no invented word.
_LVNET_DISABLE_KEYWORD: dict[DisableStructureKind, str] = {
    DisableStructureKind.DIAGRAM: "diagram-disable",
    DisableStructureKind.CONDITIONAL: "conditional-disable",
    DisableStructureKind.TYPE_SPEC: "type-specialization",
}

# The lvnet §4/§10 string-literal escape table: standard backslash escapes
# for the four control chars a real LabVIEW string constant is actually
# observed to carry (CR, LF, TAB, plus the two syntactic chars the quoting
# itself introduces -- a literal backslash and a literal double-quote).
# Anything else in the C0 control range (U+0000-U+001F) -- unobserved in the
# corpus but not excludable -- falls through to a `\xHH` escape below rather
# than being guessed at. This is the ONE lvnet literal-value escape table;
# ``lvnet_parse._LVNET_STRING_UNESCAPES`` is its exact reverse.

# §14-style column-alignment caps for the ``uses :`` manifest (mirrors
# ``_LVNET_NAME_CAP``/``_LVNET_TYPE_CAP`` above) -- a long qualified identity
# (``Class.lvclass:VeryLongSubVIName.vi``) overflows on its own line instead
# of stretching every sibling dependency line's column out to match it.
_LVNET_DEP_KIND_CAP = 12
_LVNET_DEP_QUALIFIED_CAP = 60

# Indent of a ``uses :`` entry's inline §7a interface lines -- one level
# (2 spaces) deeper than the entry's own 4-space indent, matching the SAME
# "header, then body at +2" rule every other lvnet block follows (a node's
# own in/out block nests at ``indent + _LVNET_INDENT`` under its declaration --
# see ``_render_lvnet_instance``).
_LVNET_DEP_INTERFACE_INDENT = _LVNET_INDENT * 3

# A verbose ``uses :`` entry of a malleable VI's saved copy ends with one line
# per Type Specialization Structure of the copy, at the interface's indent:
# ``type-specialization (frame=N) (id UID)`` (§7a).
_LVNET_DEP_TYPE_SPEC_WORD = _LVNET_DISABLE_KEYWORD[DisableStructureKind.TYPE_SPEC]
_LVNET_DEP_TYPE_SPEC_RE = re.compile(
    rf"^{_LVNET_DEP_TYPE_SPEC_WORD} \(frame=(\d+)\) \(id (\S+)\)$"
)


def lvnet_type_specialization_line(frame: int, uid: str) -> str:
    """The ``uses :`` line for one Type Specialization Structure of a saved copy
    (see ``_LVNET_DEP_TYPE_SPEC_RE``, its reader)."""
    return f"{_LVNET_DEP_TYPE_SPEC_WORD} (frame={frame}) (id {uid})"


def lvnet_net_separator(bare: str) -> str:
    """Reformat a structure-scoped net name's separator from the model's
    stored ``.`` to lvnet's ``::`` (§9) -- a RENDER-TIME-ONLY transform of a
    string this same module deterministically constructs in exactly this
    shape (``_tunnel_net_name_gn``/``_mu_net_name_gn``/``_frame_net_name_gn``);
    the model's own
    stored string is never mutated, so ``netlist_to_dict`` (which must keep
    ``.``) is untouched. A boundary control's bare name or
    an ``fbK`` feedback net (neither ever contains this shape) pass through
    unchanged.
    """
    m = _LVNET_STRUCTURE_NET_RE.match(bare)
    if m is None:
        return bare
    prefix, rest = m.groups()
    return f"{prefix}{_LVNET_TERMINAL_SEP}{rest}"

# The name of a structure's plain input tunnel (``in0``), which a header declares.
_TUNNEL_INPUT_NAME_RE = re.compile(r"^in\d+$")
# The name of a structure's output tunnel (``out1``), which a header declares.
_TUNNEL_OUTPUT_NAME_RE = re.compile(r"^out\d+$")
