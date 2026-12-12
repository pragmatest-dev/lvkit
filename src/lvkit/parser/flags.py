"""LabVIEW flag bit constants for terminal and control parsing."""

from .models import ParsedWiringRule
from .utils import FP_HIDDEN

# Terminal flags (from objFlags/termFlags)
TERMINAL_IS_OUTPUT = 0x1  # Bit 0: terminal is output (vs input)

# A node's ``<term>`` ``objFlags`` bit 0x800000 marks the terminal hidden: the
# developer turned it off in Visible Items, or the node never draws it (the
# reference terminals of a Property Node linked to a control, an Event Data Node's
# event cluster). ``docs/_internal/design/labview-binary-format.md``, "A node
# terminal's hidden bit".
TERMINAL_HIDDEN = 0x800000

# Terminal DCO flags (from <dco><objFlags>)
# Compound Arithmetic (and similar) nodes: bit 16 set on a terminal's DCO
# means "invert this terminal" (Not before an input, Not after the output).
TERMINAL_DCO_INVERTED = 0x00010000  # Bit 16: terminal value is inverted
# Index Array: bit 16 on an index terminal's DCO means indexing is disabled for
# its dimension, so the dimension is taken whole. Set on every unwired index of a
# multi-dimensional array whose dimension is taken whole, never on a wired index or
# on an enabled one (read over the sample corpus).
TERMINAL_DCO_INDEXING_DISABLED = 0x00010000
# Invoke Nodes: bit 16 on an ``invokeItem`` DCO marks the method row (its
# return value). LabVIEW stores that row as an output DCO and an input DCO; only
# the output is a terminal on the node.
INVOKE_ITEM_METHOD_ROW = 0x00010000  # Bit 16 on an invokeItem DCO


def is_hidden_terminal(flags: int) -> bool:
    """Whether a node's ``<term>`` ``objFlags`` mark the terminal hidden."""
    return bool(flags & TERMINAL_HIDDEN)


def is_method_row_input(dco_class: str | None, flags: int) -> bool:
    """Whether a DCO is the input half of an Invoke Node's method row, which
    has no terminal on the node (the return value is an output only)."""
    return (
        dco_class == "invokeItem"
        and bool(flags & INVOKE_ITEM_METHOD_ROW)
        and not is_output_terminal(flags)
    )


# Call Library Function Nodes: bit 16 on an ``extFuncArg`` DCO marks the
# return-value row. LabVIEW stores every row as an input terminal and an output
# terminal; the return value's input terminal is never wired and the node draws
# only its output.
EXT_FUNC_ARG_RETURN_VALUE = 0x00010000  # Bit 16 on an extFuncArg DCO


def is_ext_func_return_value(dco_class: str | None, flags: int) -> bool:
    """Whether a DCO is a Call Library Function Node's return-value row."""
    return dco_class == "extFuncArg" and bool(flags & EXT_FUNC_ARG_RETURN_VALUE)


# Front panel control flags: bit 0 of a control's own ``ddo`` ``objFlags`` is set
# for an indicator (``docs/_internal/design/labview-binary-format.md`` "Front
# panel structure").
FP_IS_INDICATOR = 0x1

# The same ``objFlags`` record a control's starting state (labview-binary-format.md
# "A control's starting Visible and Disabled state is in its ddo objFlags"): bit 3
# (``FP_HIDDEN``, ``parser/utils.py``, read by :func:`starts_hidden`) is set on a
# control hidden when the VI starts; bit 9 on a disabled one, and bits 9 and 7
# together on one disabled and greyed out.
FP_DISABLED = 0x200
FP_GREYED_OUT = 0x80

# A Boolean control's mechanical action is three independent bits of the same
# ``objFlags`` (labview-binary-format.md "A Boolean's mechanical action is in its
# ddo objFlags"): bit 16 until released, bit 17 latch, bit 18 released (against
# pressed).
FP_BOOL_UNTIL_RELEASED = 0x10000
FP_BOOL_LATCH = 0x20000
FP_BOOL_ON_RELEASE = 0x40000

# The values of LabVIEW's Disabled property (DisabledEnum): enabled, disabled,
# disabled and greyed out.
ENABLE_STATE_ENABLED = 0
ENABLE_STATE_DISABLED = 1
ENABLE_STATE_GREYED_OUT = 2

# Connector-pane TypeDesc ``Flags`` (the Function TypeDesc that CONP points to,
# one child per connector slot). Bit 8 marks an output; bits 11 and 12 are the
# wiring rule and never both set: bit 12 = Required, bit 11 = Recommended,
# neither = Optional. Bit 15 marks a Dynamic Dispatch terminal (always
# alongside bit 12 on an input / bit 11 on an output), so it adds no wiring-rule
# state; it says the VI is a dynamic-dispatch member of a class.
CONPANE_FLAG_OUTPUT = 0x0100  # Bit 8
CONPANE_FLAG_RECOMMENDED = 0x0800  # Bit 11
CONPANE_FLAG_REQUIRED = 0x1000  # Bit 12
CONPANE_FLAG_DYNAMIC_DISPATCH = 0x8000  # Bit 15

# Function (pane) flags that add fields after the slot lists, whose layout is not
# read: bit 11 adds two 32-bit fields and bit 15 a last sub-type.
CONPANE_FUNCTION_FLAG_EXTRA_FIELDS = 0x0800
CONPANE_FUNCTION_FLAG_LAST_SUBTYPE = 0x8000
CONPANE_FUNCTION_FLAGS_WITH_EXTRA_FIELDS = (
    CONPANE_FUNCTION_FLAG_EXTRA_FIELDS | CONPANE_FUNCTION_FLAG_LAST_SUBTYPE
)

# A connector-pane Function TypeDesc stores ``Pattern`` as the pane's pattern id
# less 4800, shifted left 3 bits; the low 3 bits are not the id (the lowest pattern
# id is 4800).
CONPANE_FIRST_PATTERN_ID = 4800
CONPANE_PATTERN_SHIFT = 3


def pattern_id_of(stored_pattern: int) -> int:
    """The connector-pane pattern id (4815 ...) a Function TypeDesc's stored
    ``Pattern`` holds."""
    return CONPANE_FIRST_PATTERN_ID + (stored_pattern >> CONPANE_PATTERN_SHIFT)


def is_output_terminal(flags: int) -> bool:
    """Check if terminal flags indicate an output terminal."""
    return bool(flags & TERMINAL_IS_OUTPUT)


def is_indexing_disabled(flags: int) -> bool:
    """Check if an Index Array index terminal's DCO objFlags disable indexing."""
    return bool(flags & TERMINAL_DCO_INDEXING_DISABLED)


def is_inverted_terminal(flags: int) -> bool:
    """Check if a terminal's DCO objFlags mark it as inverted ("Not")."""
    return bool(flags & TERMINAL_DCO_INVERTED)


def is_indicator(flags: int) -> bool:
    """Check if a front-panel control's ``ddo`` ``objFlags`` mark an indicator."""
    return bool(flags & FP_IS_INDICATOR)


def starts_hidden(flags: int) -> bool:
    """Whether a front-panel control's ``ddo`` ``objFlags`` mark it hidden when
    the VI starts (Visible False)."""
    return bool(flags & FP_HIDDEN)


def starting_enable_state(flags: int) -> int | None:
    """The Disabled property's value a control starts with, from its ``ddo``
    ``objFlags``: enabled when neither bit is set, disabled when only the
    disabled bit is, disabled and greyed out when both are. The greyed bit never
    occurs without the disabled bit in the corpus; such flags give None."""
    disabled = bool(flags & FP_DISABLED)
    greyed = bool(flags & FP_GREYED_OUT)
    if disabled and greyed:
        return ENABLE_STATE_GREYED_OUT
    if disabled:
        return ENABLE_STATE_DISABLED
    if not greyed:
        return ENABLE_STATE_ENABLED
    return None


MECHANICAL_ACTION_NAMES = (
    "Switch When Pressed",
    "Switch When Released",
    "Switch Until Released",
    "Latch When Pressed",
    "Latch When Released",
    "Latch Until Released",
)
"""The names of the Mechanical Action values 0-5, in NI's order (LabVIEW's Boolean
shortcut menu, top left to bottom right)."""


def mechanical_action(flags: int) -> int | None:
    """The Mechanical Action a Boolean control is saved with, from its ``ddo``
    ``objFlags``, as the number NI's property gives (0-5 "as shown in the shortcut
    menu from top left to bottom right": Switch When Pressed, Switch When Released,
    Switch Until Released, Latch When Pressed, Latch When Released, Latch Until
    Released): 3 for a latch plus 0 pressed, 1 released or 2 until released. The
    until-released and released bits never occur together in the corpus; such flags
    give None."""
    released = bool(flags & FP_BOOL_ON_RELEASE)
    until = bool(flags & FP_BOOL_UNTIL_RELEASED)
    if released and until:
        return None
    trigger = 1 if released else 2 if until else 0
    return (3 if flags & FP_BOOL_LATCH else 0) + trigger


def get_wiring_rule(flags: int) -> ParsedWiringRule:
    """Decode a connector-pane slot's wiring rule from its TypeDesc Flags. A
    Dynamic Dispatch terminal (bit 15) is its own rule: LabVIEW stores it with
    Required on an input and Recommended on an output."""
    if flags & CONPANE_FLAG_DYNAMIC_DISPATCH:
        return ParsedWiringRule.DYNAMIC_DISPATCH
    if flags & CONPANE_FLAG_REQUIRED:
        return ParsedWiringRule.REQUIRED
    if flags & CONPANE_FLAG_RECOMMENDED:
        return ParsedWiringRule.RECOMMENDED
    return ParsedWiringRule.OPTIONAL
