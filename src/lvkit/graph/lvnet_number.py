"""The lvnet spelling of a number (spec §2.2, §10.3) and its inverse.

The parser holds a number as the text of its leaf: ``repr(float)`` for a double
(``1e-05``, ``inf``), that double widened from a single (``1234.56005859375``), the
shortest decimal that reads back at 113 bits for an extended-precision float, the
digits of an integer. lvnet writes the value as stored with the fewest digits at the
type's width, ``Inf`` / ``-Inf`` / ``NaN`` for the special values and the exponent
as ``1e-5``. A float keeps its ``.0`` (``42.0``).
"""

from __future__ import annotations

import math
from fractions import Fraction

from ..lv_type_codes import INTEGER_TYPE_NAMES, REAL_FLOAT_TYPE_NAMES
from ..parser.shortest_decimal import round_to_grid, shortest_decimal

_SINGLE_TYPE_NAMES = frozenset({"NumFloat32", "UnitFloat32"})
_DOUBLE_TYPE_NAMES = frozenset({"NumFloat64", "UnitFloat64"})

_INFINITY = "Inf"
_NEGATIVE_INFINITY = "-Inf"
_NOT_A_NUMBER = "NaN"
_PYTHON_INFINITY = "inf"
_PYTHON_NEGATIVE_INFINITY = "-inf"
_PYTHON_NOT_A_NUMBER = "nan"

_SINGLE_FRACTION_BITS = 23
_SINGLE_LOWEST_STEP_EXPONENT = -149
# 9 significant digits always read back to a single.
_SINGLE_MAX_DIGITS = 9
_EXPONENT_MARK = "e"


def _snap_to_single(value: Fraction) -> Fraction:
    """``value`` (positive) rounded to the nearest single-precision number; a number
    past the largest single comes back as 2**128, which no stored value equals."""
    exponent = value.numerator.bit_length() - value.denominator.bit_length()
    if Fraction(2) ** exponent > value:
        exponent -= 1
    step_exponent = max(exponent - _SINGLE_FRACTION_BITS, _SINGLE_LOWEST_STEP_EXPONENT)
    snapped = round_to_grid(value, Fraction(2) ** step_exponent)
    return min(snapped, Fraction(2) ** 128)


def _written_exponent(python_text: str) -> str:
    """``python_text`` with the exponent of ``repr(float)`` (``e-05``, ``e+16``)
    written without its plus sign and leading zeros (``e-5``, ``e16``)."""
    mantissa, mark, exponent = python_text.partition(_EXPONENT_MARK)
    if not mark:
        return python_text
    sign = "-" if exponent.startswith("-") else ""
    return f"{mantissa}{_EXPONENT_MARK}{sign}{exponent.lstrip('+-').lstrip('0')}"


def _python_exponent(text: str) -> str:
    """The inverse of ``_written_exponent``: the exponent as ``repr(float)`` spells
    it (a sign and at least two digits)."""
    mantissa, mark, exponent = text.partition(_EXPONENT_MARK)
    if not mark:
        return text
    sign = "-" if exponent.startswith("-") else "+"
    return f"{mantissa}{_EXPONENT_MARK}{sign}{exponent.lstrip('+-').zfill(2)}"


def _single_text(leaf: str) -> str:
    """The fewest digits that read back to the single-precision number ``leaf``
    holds; ``leaf`` itself when it is not one."""
    value = float(leaf)
    if value == 0 or not math.isfinite(value):
        return leaf
    try:
        digits = shortest_decimal(
            Fraction(abs(value)), _snap_to_single, _SINGLE_MAX_DIGITS
        )
    except ValueError:
        return leaf
    return f"-{digits}" if value < 0 else digits


def number_text(leaf: str, underlying: str) -> str:
    """The lvnet text of the number whose parser text is ``leaf``, of the type
    ``underlying`` names. An integer is its digits; a float is as stored, written
    with ``Inf``, ``-Inf``, ``NaN`` and the exponent ``1e-5``, a single at its fewest
    digits at 32-bit width."""
    if underlying not in REAL_FLOAT_TYPE_NAMES:
        return leaf
    if leaf == _PYTHON_INFINITY:
        return _INFINITY
    if leaf == _PYTHON_NEGATIVE_INFINITY:
        return _NEGATIVE_INFINITY
    if leaf == _PYTHON_NOT_A_NUMBER:
        return _NOT_A_NUMBER
    if underlying in _SINGLE_TYPE_NAMES:
        leaf = _single_text(leaf)
    return _written_exponent(leaf)


def read_number(text: str, underlying: str) -> str:
    """The parser's leaf text for the number ``text`` writes, of the type
    ``underlying`` names: the inverse of ``number_text``. Raises ``ValueError`` when
    ``text`` is no number of that type."""
    if underlying in INTEGER_TYPE_NAMES:
        return str(int(text))
    if underlying not in REAL_FLOAT_TYPE_NAMES:
        raise ValueError(f"{underlying!r} is not a number type")
    if text == _INFINITY:
        return _PYTHON_INFINITY
    if text == _NEGATIVE_INFINITY:
        return _PYTHON_NEGATIVE_INFINITY
    if text == _NOT_A_NUMBER:
        return _PYTHON_NOT_A_NUMBER
    if not math.isfinite(float(text)):
        raise ValueError(f"{text!r} is not a number")
    if underlying in _SINGLE_TYPE_NAMES:
        value = Fraction(text)
        if value == 0:
            return repr(float(text))
        widened = float(_snap_to_single(abs(value)))
        return repr(-widened if value < 0 else widened)
    if underlying in _DOUBLE_TYPE_NAMES:
        return repr(float(text))
    return _python_exponent(text)
