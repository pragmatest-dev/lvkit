"""The lvnet type word of a MeasureData flavor, from ``data/measure_data.json``.

Each flavor names its type word (``Waveform``, ``DigitalWaveform``, ``DigitalData``,
``DynamicData``, ``TimeStamp``); an analog waveform also holds the underlying type
of its samples (``value.samples.array``), which the text writes inside braces.
"""

from __future__ import annotations

import json
from functools import cache

from ._data import data_dir


@cache
def _entries() -> dict[str, dict]:
    raw = json.loads((data_dir() / "measure_data.json").read_text("utf-8"))
    return raw["flavors"]


def flavor_type_word(flavor: str) -> tuple[str, str | None]:
    """``(type word, the sample element's underlying type name or None)`` of a
    flavor. Raises ``KeyError`` for a flavor with no type word."""
    entry = _entries()[flavor]
    word = entry["word"]
    samples = entry.get("value", {}).get("samples")
    element = samples.get("array") if isinstance(samples, dict) else None
    return word, element


def flavor_of(word: str, sample_underlying: str | None) -> str | None:
    """The flavor of a type word and sample type: the inverse of
    ``flavor_type_word``. None when no flavor has them."""
    for flavor in sorted(_entries()):
        try:
            if flavor_type_word(flavor) == (word, sample_underlying):
                return flavor
        except KeyError:
            continue
    return None
