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

from ..models import DisableStructureKind
from .netlist_models import (
    BorderNodeSettings,
    CallLibrarySettings,
    CaseSettings,
    EventNodeSettings,
    ExpressViSettings,
    FeedbackSettings,
    ForLoopSettings,
    FormulaSettings,
    FunctionSettings,
    InvokeNodeSettings,
    NetlistInstanceKind,
    NodeSettings,
    ObjectNodeSettings,
    PropertyNodeSettings,
    ReferenceTargetKind,
    SharedVariableSettings,
    StructureTerminalSettings,
    SubdiagramSettings,
    SubviSettings,
    TimedLoopSettings,
    WhileLoopSettings,
    XDataNodeSettings,
)
from .structure_words import STRUCTURE_WORDS_PATTERN

# The structure words (``case-structure``, ``while-loop``, ...) a structure
# handle starts with.
_STRUCTURE_WORDS_PATTERN = STRUCTURE_WORDS_PATTERN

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
#   (``:``, attached to the last token) -- a terminal's ``name : Type`` clause
#   is a different grammar role from a construct header's trailing block-opener
#   (``case <sel>:``, ``vi <name>:``, ``while-loop#<uid>:``, ...), even though
#   both happen to contain a colon.
# - A COLUMN-ALIGNED line (the ``uses:`` entry's kind and qualified columns,
#   the padded output-drive line's own ``= ``) never routes through these
#   fixed-width constants -- the leading space there comes from ``str.ljust``
#   padding, not from the literal itself, so gluing those call sites to the
#   3-char constants would either double a space or force a derivation for no
#   real drift-safety gain (the parse side recovers the split by SEARCHING for
#   the fixed-width token with ``str.find``, which already tolerates arbitrary
#   extra padding either side of it). Left as documented one-off literals at
#   their call sites.
# ------------------------------------------------------------------
# The single indent unit -- ONE nesting level of every lvnet block. The whole
# renderer nests by string-concatenating this (``indent + _LVNET_INDENT``); the
# parser recovers a level by its width (``_LVNET_INDENT_WIDTH``), so the two
# sides share one source of truth and can't drift on how deep a level is.
_LVNET_INDENT = "  "
_LVNET_INDENT_WIDTH = len(_LVNET_INDENT)
_LVNET_TYPE_SEP = " : "  # `name : Type` / `handle : component` (§3/§7)
_LVNET_DRIVER_OP = " = "  # `= driver` / `name = def` (§4/§7/§8/§10)
_LVNET_BLOCK_OPEN = ":"  # block opener, attached to the line's last token (§2/§7/§8)
_LVNET_ANNOTATION_SEP = " ; "  # fixed-width trailing-annotation sep (§6)
_LVNET_TERMINAL_SEP = "::"  # `<handle>::<terminal>` / structure-scoped net (§9)
# The settings group of a line (§2.3): ``with (<settings>)``, its `(` after the word
# ``with`` (a value constructor's `(` is attached to its type or value word).
# ``name=value`` items are joined by ``, ``, no spaces around the ``=`` (the spaced
# `` = `` stays the binding operator, §4).
_LVNET_SETTINGS_WORD = "with"
_LVNET_SETTINGS_PREFIX = f" {_LVNET_SETTINGS_WORD} "  # what precedes the group's `(`
_LVNET_SETTING_ASSIGN = "="
_LVNET_SETTING_ITEM_SEP = ", "
# Each header keyword that carries settings -> the dataclass of its settings (one
# per kind, ``netlist_models``). The reader looks the kind up here.
LVNET_SETTINGS_BY_KEYWORD: dict[str, type[NodeSettings]] = {
    "subvi": SubviSettings,
    "express-vi": ExpressViSettings,
    "function": FunctionSettings,
    "property-node": PropertyNodeSettings,
    "invoke-node": InvokeNodeSettings,
    "border-node": BorderNodeSettings,
    "call-library": CallLibrarySettings,
    "event-data-node": EventNodeSettings,
    "event-filter-node": EventNodeSettings,
    "formula-node": FormulaSettings,
    "expression-node": FormulaSettings,
    "free-label": FormulaSettings,
    "local-variable": ObjectNodeSettings,
    "global-variable": ObjectNodeSettings,
    "vi-server-reference": ObjectNodeSettings,
    "terminal": ObjectNodeSettings,
    "while-loop": WhileLoopSettings,
    "timed-loop": TimedLoopSettings,
    "for-loop": ForLoopSettings,
    "case-structure": CaseSettings,
    "feedback-node": FeedbackSettings,
    "shift-register": StructureTerminalSettings,
    "sequence-local": StructureTerminalSettings,
    "subdiagram": SubdiagramSettings,
    "tunnel": StructureTerminalSettings,
    "in": StructureTerminalSettings,
    "out": StructureTerminalSettings,
    "shared-variable": SharedVariableSettings,
}
# A keyword whose header takes another settings dataclass when its group has the
# named setting: a function with a ``role`` is one of the data nodes of a Timed
# Loop or Timed Sequence.
LVNET_SETTINGS_VARIANTS: dict[str, tuple[tuple[str, type[NodeSettings]], ...]] = {
    "function": (("role", XDataNodeSettings),),
}


def settings_class_for(keyword: str, setting_names: list[str]) -> type[NodeSettings]:
    """The settings dataclass the header of ``keyword`` with a group naming
    ``setting_names`` reads as."""
    for name, variant in LVNET_SETTINGS_VARIANTS.get(keyword, ()):
        if name in setting_names:
            return variant
    return LVNET_SETTINGS_BY_KEYWORD[keyword]


# The unwired mark in a drive position that has no value to show.
_LVNET_UNWIRED = "?"

# A sequence local's drive position holds ``(sequence local unreadable
# "<reason>")`` instead of a source when its wiring is not one LabVIEW allows.
_LVNET_SEQUENCE_LOCAL_UNREADABLE = "sequence local unreadable"
# The problem mark of a unit lvnet could not read, written ``(unreadable "<reason>")``:
# a ``uses:`` ``assembly`` entry for a .NET assembly link record that could not be
# read, a ``shared-variable`` header whose library link could not be read.
_LVNET_UNREADABLE_MARK = "unreadable"
_LVNET_DEFAULT_KEYWORD = "default"  # the §4.1 non-empty-value keyword
_LVNET_UNWIRED_KEYWORD = "unwired"  # the §4 not-connected keyword
# What introduces the value of an unwired input that is not the empty value.
_LVNET_UNWIRED_NOTE_PREFIX = f"{_LVNET_UNWIRED_KEYWORD} ; {_LVNET_DEFAULT_KEYWORD} "
# What introduces the documented behavior of an unwired input that holds no value
# (§4.1): ``unwired ; default-behavior "<text>"``.
_LVNET_DEFAULT_BEHAVIOR_KEYWORD = "default-behavior"
_LVNET_UNWIRED_BEHAVIOR_PREFIX = (
    f"{_LVNET_UNWIRED_KEYWORD} ; {_LVNET_DEFAULT_BEHAVIOR_KEYWORD} "
)
# A control whose terminal sits inside a structure is a ``terminal`` node there (§7).
_LVNET_TERMINAL_NODE_KEYWORD = "terminal"
_LVNET_REFERENCE_KEYWORD = "vi-server-reference"
# The OPTIONAL `types:` section header (§10) and
# the OPTIONAL `uses:` dependency-manifest header (§7a) -- each its own
# full line (2-space indent), matched verbatim by lvnet_parse.py.
_TYPES_HEADER_LINE = f"{_LVNET_INDENT}types{_LVNET_BLOCK_OPEN}"
_USES_HEADER_LINE = f"{_LVNET_INDENT}uses{_LVNET_BLOCK_OPEN}"
_CONTROL_FILE_KEYWORD = "control-file"  # the `.ctl` module header keyword (§2.1)
_TYPE_KEYWORD = "type"  # a control-file module's `type : <def>` line (§2.1)
# Phase 2 (lvnet redesign): the LV-mirroring section layout -- a VI's own
# connector pane (`front-panel:`, OPTIONAL -- omitted when the pane is
# empty and the pattern is unknown) and its diagram body (`block-diagram:`,
# ALWAYS present). Both are 2-space-indent section headers, exactly like
# `uses:`/`types:` above -- their own content nests one level deeper (4
# spaces), matched verbatim by lvnet_parse.py.
# The word of a control or indicator reference, ``front-panel::'<label>'``, and of
# the section that declares them (§9); the section's own ``pattern : <conId>`` line
# keyword (§2's connector-pane identity).
_LVNET_FRONT_PANEL_WORD = "front-panel"
_LVNET_PATTERN_KEYWORD = "pattern"
_FRONT_PANEL_HEADER_LINE = (
    f"{_LVNET_INDENT}{_LVNET_FRONT_PANEL_WORD}{_LVNET_BLOCK_OPEN}"
)
_BLOCK_DIAGRAM_HEADER_LINE = f"{_LVNET_INDENT}block-diagram{_LVNET_BLOCK_OPEN}"

# A front-panel control name that spells a RENDERED structure net
# (``case_UID::outK``, ``loop_UID::i``, ...) or a Feedback Node net (``fbK``)
# would be read back as that net, so it renders quoted.
_LVNET_STRUCTURE_NET_TEXT_RE = re.compile(
    rf"^(?:(?:{_STRUCTURE_WORDS_PATTERN})#\d+::|fb\d+$)"
)

# ``VI_SERVER_REFERENCE``: a Control Reference constant, one line
# ``vi-server-reference#<uid> : <type> with (object=<target>)`` with no terminal
# block, read as ``vi-server-reference#<uid>::value``. The target is ``this-vi`` /
# ``this-application`` (the class its type records), ``?`` (neither is decoded) or
# the control it references, ``front-panel::'<label>'[#<uid>]``.
_LVNET_REFERENCE_TARGET_WORDS: dict[ReferenceTargetKind, str] = {
    ReferenceTargetKind.THIS_VI: "this-vi",
    ReferenceTargetKind.THIS_APPLICATION: "this-application",
    ReferenceTargetKind.UNKNOWN: "?",
}
# What a ``vi-server-reference`` is read as: its one output, named after the node.
_LVNET_REFERENCE_VALUE = "value"

# The §7 header keyword of every instance kind, which declares itself via the
# generic ``<keyword> <handle> : <component>`` + terminal-block form
# (``NetlistFeedback`` is not a ``NetlistInstanceKind`` at all).
#
# ``IN_PLACE_ELEMENT`` is deliberately ABSENT: an In Place Element Structure
# is not projected as a flat instance (the graph builder
# emits it as a ``NetlistScope`` of kind ``"inplace"`` -- see
# ``netlist_build._build_inplace_scope_gn`` / ``render_lvnet.
# _render_lvnet_inplace_scope``), so it never reaches the generic instance
# render/parse path. Keeping the keyword here would also make
# ``lvnet_parse._NODE_KEYWORDS`` match the ``in-place-element#<uid>:`` scope
# header as a node line before the scope dispatch ever saw it.
_LVNET_INSTANCE_KEYWORDS: dict[NetlistInstanceKind, str] = {
    NetlistInstanceKind.SUBVI: "subvi",
    NetlistInstanceKind.EXPRESS_VI: "express-vi",
    NetlistInstanceKind.FUNCTION: "function",
    NetlistInstanceKind.PROPERTY_NODE: "property-node",
    NetlistInstanceKind.INVOKE_NODE: "invoke-node",
    NetlistInstanceKind.BORDER_NODE: "border-node",
    NetlistInstanceKind.CALL_LIBRARY: "call-library",
    NetlistInstanceKind.EVENT_DATA_NODE: "event-data-node",
    NetlistInstanceKind.EVENT_FILTER_NODE: "event-filter-node",
    NetlistInstanceKind.FORMULA_NODE: "formula-node",
    NetlistInstanceKind.EXPRESSION_NODE: "expression-node",
    NetlistInstanceKind.FREE_LABEL: "free-label",
    NetlistInstanceKind.SHARED_VARIABLE: "shared-variable",
    NetlistInstanceKind.LOCAL_VARIABLE: "local-variable",
    NetlistInstanceKind.GLOBAL_VARIABLE: "global-variable",
    NetlistInstanceKind.VI_SERVER_REFERENCE: "vi-server-reference",
}

# The lvnet §8 scope header keyword for an In Place Element Structure --
# rendered/parsed as a scope (single implicit body, like a loop), NOT an
# instance (see ``_LVNET_INSTANCE_KEYWORDS`` above for why it is not there).
_LVNET_INPLACE_SCOPE_KEYWORD = "in-place-element"

# The instance kinds whose header's component is the node's formula text as one
# quoted literal (§2.2), or absent when the VI stores no text.
_LVNET_SCRIPT_KINDS = frozenset(
    {NetlistInstanceKind.FORMULA_NODE, NetlistInstanceKind.EXPRESSION_NODE}
)
_LVNET_SCRIPT_KEYWORDS = frozenset(
    _LVNET_INSTANCE_KEYWORDS[kind] for kind in _LVNET_SCRIPT_KINDS
)
# The instance kinds whose header has no `` : <what>`` part: a formula's text, a
# Call Library Function Node's library, the object a node is attached to and a
# Property or Invoke Node's class and method are settings, and an Event Data or
# Event Filter Node has none.
_LVNET_VARIABLE_KINDS = frozenset(
    {
        NetlistInstanceKind.LOCAL_VARIABLE,
        NetlistInstanceKind.GLOBAL_VARIABLE,
        NetlistInstanceKind.SHARED_VARIABLE,
    }
)
_LVNET_SETTINGS_ONLY_KINDS = _LVNET_SCRIPT_KINDS | _LVNET_VARIABLE_KINDS | {
    NetlistInstanceKind.CALL_LIBRARY,
    NetlistInstanceKind.FREE_LABEL,
    NetlistInstanceKind.PROPERTY_NODE,
    NetlistInstanceKind.INVOKE_NODE,
    NetlistInstanceKind.EVENT_DATA_NODE,
    NetlistInstanceKind.EVENT_FILTER_NODE,
}
_LVNET_SETTINGS_ONLY_KEYWORDS = frozenset(
    _LVNET_INSTANCE_KEYWORDS[kind] for kind in _LVNET_SETTINGS_ONLY_KINDS
)

# ``DisableStructureKind`` -> lvnet §8's disable-family structure KEYWORD.
# Straight from the §8 table -- no invented word.
_LVNET_DISABLE_KEYWORD: dict[DisableStructureKind, str] = {
    DisableStructureKind.DIAGRAM: "diagram-disable",
    DisableStructureKind.CONDITIONAL: "conditional-disable",
    DisableStructureKind.TYPE_SPEC: "type-specialization",
}

# The lvnet §2.2/§10.3 string-literal escape table: standard backslash escapes
# for the four control chars a real LabVIEW string constant is actually
# observed to carry (CR, LF, TAB, plus the two syntactic chars the quoting
# itself introduces -- a literal backslash and a literal double-quote).
# Anything else in the C0 control range (U+0000-U+001F) -- unobserved in the
# corpus but not excludable -- falls through to a `\xHH` escape below rather
# than being guessed at. This is the ONE lvnet literal-value escape table;
# ``lvnet_parse._LVNET_STRING_UNESCAPES`` is its exact reverse.
