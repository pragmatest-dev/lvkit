"""The shortest decimal text that reads back to the number a file stores.

A stored number has a fixed set of representable values (an IEEE binary128 for an
extended-precision float, a multiple of ``2**-n`` for a fixed-point number). Its
text is the decimal with the fewest significant digits that, read back into that
set, is the stored value: exact, and no longer than it has to be.
"""

from __future__ import annotations

from collections.abc import Callable
from decimal import Decimal, localcontext
from fractions import Fraction


def shortest_decimal(
    value: Fraction, snap: Callable[[Fraction], Fraction], max_digits: int
) -> str:
    """The text of non-negative ``value``, a value ``snap`` returns unchanged: the
    fewest significant digits whose number ``snap`` takes back to ``value``, written
    the way Python writes a float (``1.0``, ``0.0001``, ``1e-05``, ``1.5e+16``).
    ``snap`` rounds any number to the nearest stored value. Raises ``ValueError``
    when no text of up to ``max_digits`` digits reads back."""
    if value == 0:
        return "0.0"
    for digits in range(1, max_digits + 1):
        with localcontext() as context:
            context.prec = digits
            rounded = +(Decimal(value.numerator) / Decimal(value.denominator))
        if snap(Fraction(rounded)) == value:
            return _python_float_text(rounded)
    raise ValueError(f"no decimal of {max_digits} digits reads back to {value}")


def _python_float_text(number: Decimal) -> str:
    """``number`` (positive, finite) spelled as ``repr(float)`` spells a float:
    positional from 1e-4 up to 1e16, else a mantissa and a two-digit exponent."""
    _, digit_tuple, exponent = number.as_tuple()
    assert isinstance(exponent, int)
    digits = "".join(str(d) for d in digit_tuple)
    stripped = digits.rstrip("0")
    exponent += len(digits) - len(stripped)
    digits = stripped
    point = len(digits) + exponent
    adjusted = point - 1
    if -4 <= adjusted < 16:
        if point <= 0:
            return "0." + "0" * -point + digits
        if point >= len(digits):
            return digits + "0" * (point - len(digits)) + ".0"
        return digits[:point] + "." + digits[point:]
    mantissa = digits[0] + ("." + digits[1:] if len(digits) > 1 else "")
    sign = "-" if adjusted < 0 else "+"
    return f"{mantissa}e{sign}{abs(adjusted):02d}"


def round_to_grid(value: Fraction, step: Fraction) -> Fraction:
    """``value`` rounded to the nearest multiple of ``step``, a tie to the even
    multiple."""
    quotient = value / step
    whole = quotient.numerator // quotient.denominator
    remainder = quotient - whole
    if remainder > Fraction(1, 2) or (remainder == Fraction(1, 2) and whole % 2):
        whole += 1
    return whole * step
