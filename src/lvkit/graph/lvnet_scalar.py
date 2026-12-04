"""Typed scalar values for the lvnet text surface.

The parser decodes a control's saved default and a diagram constant's value as
text (``"True"``, ``"-1"``, ``"0.5"``). lvnet spells a Boolean as ``True`` /
``False`` and a number bare, and a string quoted, so a value read back from
its type is the one spelling the text can round-trip.
"""

from __future__ import annotations

import ast

from ..lv_type_codes import (
    INTEGER_TYPE_NAMES,
    REAL_FLOAT_TYPE_NAMES,
    is_string_type_name,
)
from ..models import LVType, LVTypeKind, ScalarValue
from ..string_literal import quote_string


def lvnet_typed_scalar(value: ScalarValue, lv_type: LVType | None) -> ScalarValue:
    """``value`` in the Python type its LabVIEW type names: a Boolean's
    ``"True"``/``"False"`` as a ``bool``, an integer / enum / ring ordinal as an
    ``int``, a float as a ``float``. A value that is not text, a type that is not
    resolved, and text the type cannot read as its own number are returned
    unchanged, so nothing is guessed."""
    if lv_type is None or not isinstance(value, str):
        return value
    underlying = lv_type.underlying_type or ""
    if lv_type.kind == LVTypeKind.PRIMITIVE and underlying == "Boolean":
        if value == "True":
            return True
        if value == "False":
            return False
        return value
    is_integer = lv_type.kind in (LVTypeKind.ENUM, LVTypeKind.RING) or (
        lv_type.kind == LVTypeKind.PRIMITIVE and underlying in INTEGER_TYPE_NAMES
    )
    if is_integer:
        try:
            return int(value)
        except ValueError:
            return value
    if lv_type.kind == LVTypeKind.PRIMITIVE and underlying in REAL_FLOAT_TYPE_NAMES:
        try:
            return float(value)
        except ValueError:
            return value
    return value


def is_string_value_type(lv_type: LVType | None) -> bool:
    return (
        lv_type is not None
        and lv_type.kind == LVTypeKind.PRIMITIVE
        and (
            lv_type.underlying_type == "Tag"
            or is_string_type_name(lv_type.underlying_type)
        )
    )


def string_text_of_literal(value: ScalarValue, lv_type: LVType | None) -> ScalarValue:
    """The text a String value holds, when the graph keeps it as a Python string
    literal (a String constant or a saved control default: ``"'Macro: Exit'"`` holds
    the text ``Macro: Exit``). A value that is not such a literal, and any other
    type, is returned unchanged."""
    if not isinstance(value, str) or not is_string_value_type(lv_type):
        return value
    try:
        text = ast.literal_eval(value)
    except (ValueError, SyntaxError):
        return value
    return text if isinstance(text, str) else value


def lvnet_literal_token(value: ScalarValue) -> str:
    """THE single lvnet §2.2/§10.3 literal-value TOKEN renderer for a raw
    ``ScalarValue`` -- a connector-pane control's own authored default
    (``ConnectorPaneTerminal.default``), a wired-constant driver, or a
    labeled ``constant`` node's own value (see ``_lvnet_const_value_str``,
    which feeds the last two through this for their plain-scalar case).
    A string is escaped (md §2.2/§10.3), so a control character (a CRLF) or a
    ``"`` in its text never spans a physical line of the line-oriented grammar.

    A ``str`` renders double-quoted with standard backslash escapes
    (``\\\\``, ``\\"``, ``\\n``, ``\\r``, ``\\t`` -- ``string_literal.STRING_ESCAPES``);
    any OTHER C0 control char (U+0000-U+001F) as ``\\xHH``. A ``bool`` checks
    FIRST (Python's ``bool`` is an ``int`` subclass) -> ``True``/``False``;
    ``int``/``float`` -> plain ``str()``. Never called with ``None``.
    """
    if isinstance(value, bool):
        return str(value)
    if isinstance(value, str):
        return quote_string(value)
    return str(value)
