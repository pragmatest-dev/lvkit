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
    is_boolean_type_name,
    is_string_type_name,
)
from ..models import LVType, LVTypeKind, ScalarValue
from ..path_value import is_path_text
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


def _is_string_value_type(lv_type: LVType | None) -> bool:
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
    if not isinstance(value, str) or not _is_string_value_type(lv_type):
        return value
    try:
        text = ast.literal_eval(value)
    except (ValueError, SyntaxError):
        return value
    return text if isinstance(text, str) else value


def is_display_text_type(lv_type: LVType | None) -> bool:
    """Whether a value of this type is written as its display text, unquoted
    (``[]``, ``{'a': 1}``, ``None``, ``Timestamp(0.000000)``), the way it is written
    inside a cluster: an array, cluster or primitive that is no Boolean, number,
    string, path or refnum (a refnum holds its target's name). A class, an enum, a
    ring and an unresolved type keep a quoted string."""
    if (
        lv_type is None
        or lv_type.classname is not None
        or lv_type.kind
        in (
            LVTypeKind.CLASS,
            LVTypeKind.ENUM,
            LVTypeKind.RING,
            LVTypeKind.TYPEDEF_REF,
        )
    ):
        return False
    if lv_type.kind != LVTypeKind.PRIMITIVE:
        return True
    underlying = lv_type.underlying_type or ""
    return not (
        underlying in ("Path", "Tag", "Refnum", "VIRefnum")
        or is_boolean_type_name(underlying)
        or is_string_type_name(underlying)
        or underlying in INTEGER_TYPE_NAMES
        or underlying in REAL_FLOAT_TYPE_NAMES
    )


class DisplayText(str):
    """A value read back from lvnet that was written as display text (``[]``,
    ``{'a': 1}``, ``None``): its type is not resolved from the text, so the value
    itself says to write it unquoted again."""

def escape_control_chars(text: str) -> str:
    """Backslash-escape ONLY the control characters (LF/CR/TAB and any other
    C0) in a complex value's display text, so it stays on ONE physical line.
    Quotes, backslashes and brackets pass through verbatim."""
    out: list[str] = []
    for ch in text:
        if ch == "\n":
            out.append("\\n")
        elif ch == "\r":
            out.append("\\r")
        elif ch == "\t":
            out.append("\\t")
        elif ord(ch) < 0x20:
            out.append(f"\\x{ord(ch):02X}")
        else:
            out.append(ch)
    return "".join(out)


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


def lvnet_value_token(value: ScalarValue, lv_type: LVType | None) -> str:
    """The lvnet literal for ``value`` of ``lv_type``: its typed scalar, a
    Path's text (``Path("/C/Users")``, ``NotAPath``) bare, and the display text of
    an array, cluster or other non-scalar value bare (``is_display_text_type``)."""
    if (
        lv_type is not None
        and lv_type.underlying_type == "Path"
        and isinstance(value, str)
        and is_path_text(value)
    ):
        return value
    if isinstance(value, str) and (
        isinstance(value, DisplayText) or is_display_text_type(lv_type)
    ):
        return escape_control_chars(value)
    return lvnet_literal_token(lvnet_typed_scalar(value, lv_type))
