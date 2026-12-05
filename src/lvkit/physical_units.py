"""The unit of a number with units, as text (``m``, ``m s^-1``) and back.

A number with units stores its unit as pairs ``(base unit id, power)``. The bundled
table ``data/physical_units.json`` names the base ids lvkit decoded: in the sample
corpus, id 3 sits beside the unit labels ``mm`` and ``in`` (a length, ``m``) and id
2 beside ``h`` and ``us`` (a time, ``s``); the second number is the power. This is a
leaf module (it imports no lvkit model).

Text: the pairs in stored order joined by a space, each ``<symbol>`` or
``<symbol>^<power>`` (NI's unit syntax: a space multiplies, ``^`` is the power; a
negative power stays ``<symbol>^-1``). A unit with an id the table lacks is not
written as text: ``undecoded_text`` writes its raw pairs.
"""

from __future__ import annotations

import json
import re

from ._data import data_dir
from .string_literal import quote_string

Unit = tuple[tuple[int, int], ...]

UNIT_KEY = "unit"
BASE_UNITS_KEY = "base-units"

_SYMBOLS: dict[int, str] | None = None
_FACTOR = re.compile(r"^(?P<symbol>[^\s^]+)(?:\^(?P<power>-?\d+))?$")
_RAW_PAIR = re.compile(r"^(\d+)\^(-?\d+)$")


def _symbols() -> dict[int, str]:
    global _SYMBOLS
    if _SYMBOLS is None:
        path = data_dir() / "physical_units.json"
        raw = json.loads(path.read_text(encoding="utf-8"))
        _SYMBOLS = {int(base_id): symbol for base_id, symbol in raw.items()}
    return _SYMBOLS


def unit_text(unit: Unit) -> str | None:
    """``unit`` in NI's unit syntax, ``None`` when a base id is not in the table."""
    symbols = _symbols()
    factors = []
    for base_id, power in unit:
        symbol = symbols.get(base_id)
        if symbol is None:
            return None
        factors.append(symbol if power == 1 else f"{symbol}^{power}")
    return " ".join(factors)


def read_unit_text(text: str) -> Unit:
    """The pairs ``unit_text`` wrote as ``text``; ``ValueError`` for a symbol the
    table lacks or a factor that is not ``<symbol>`` or ``<symbol>^<power>``."""
    base_ids = {symbol: base_id for base_id, symbol in _symbols().items()}
    pairs = []
    for factor in text.split():
        found = _FACTOR.match(factor)
        if found is None or found.group("symbol") not in base_ids:
            raise ValueError(f"not a unit: {factor!r}")
        power = 1 if found.group("power") is None else int(found.group("power"))
        pairs.append((base_ids[found.group("symbol")], power))
    return tuple(pairs)


def undecoded_pairs_text(unit: Unit) -> str:
    """The raw pairs as ``[<id>^<power>, ...]``."""
    return "[" + ", ".join(f"{base_id}^{power}" for base_id, power in unit) + "]"


def read_undecoded_pairs(text: str) -> Unit:
    """The pairs ``undecoded_pairs_text`` wrote as ``text``."""
    if not (text.startswith("[") and text.endswith("]")):
        raise ValueError(f"expected [<id>^<power>, ...]: {text!r}")
    pairs = []
    for item in text[1:-1].split(","):
        if not item.strip():
            continue
        found = _RAW_PAIR.match(item.strip())
        if found is None:
            raise ValueError(f"not a base unit: {item!r}")
        pairs.append((int(found.group(1)), int(found.group(2))))
    return tuple(pairs)


def unit_part_text(unit: Unit | None) -> str:
    """The type part of a number with units: ``unit="m s^-1"``;
    ``unit=?(base-units=[3^1, 5^-1])`` with the stored pairs when a base unit is not
    decoded; ``unit=?`` when the file records none."""
    if unit is None:
        return f"{UNIT_KEY}=?"
    text = unit_text(unit)
    if text is None:
        return f"{UNIT_KEY}=?({BASE_UNITS_KEY}={undecoded_pairs_text(unit)})"
    return f"{UNIT_KEY}={quote_string(text)}"
