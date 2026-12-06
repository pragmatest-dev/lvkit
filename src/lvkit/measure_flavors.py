"""The type word of each MeasureData flavor, and the inverse.

A MeasureData type is stored as ``Type="MeasureData"`` plus a ``Flavor`` (pylabview's
``MEASURE_DATA_FLAVOR`` member name). Views write the type as LabVIEW's type word
(``Waveform``, ``DigitalWaveform``, ``DigitalData``, ``DynamicData``, ``TimeStamp``)
with the type of the samples in braces for an analog waveform. Both come from the
bundled table ``data/measure_data.json``: the ``"word"`` of each flavor and, for a
flavor whose value is a waveform of samples, the sample type its value layout names.

This is a leaf module (it imports no lvkit model) so the type model and the views
all read the one table; ``measure_data`` builds its component and value tables from
the same loaded file.
"""

from __future__ import annotations

import json

import pylabview.LVdatatype as _lv_datatype  # type: ignore[import-untyped]

from ._data import data_dir as _bundled_data_dir

# The closed set of flavor names pylabview can emit as <Flavor> (it writes the
# enum MEMBER NAME). Every key of the data file's "flavors" map must be one.
VALID_FLAVORS: frozenset[str] = frozenset(
    m.name for m in _lv_datatype.MEASURE_DATA_FLAVOR
)

# The loaded data file, read once; None until first use.
_RAW: dict | None = None

# flavor -> (type word, sample underlying type name | None), and the inverse.
_WORDS: dict[str, tuple[str, str | None]] | None = None
_FLAVORS: dict[tuple[str, str | None], str] | None = None


def measure_json() -> dict:
    """The parsed ``measure_data.json`` (read once); an empty object when the
    file is missing. A present file must be an object with ``layouts``,
    ``value_layouts`` and ``flavors`` objects."""
    global _RAW
    if _RAW is not None:
        return _RAW
    path = _bundled_data_dir() / "measure_data.json"
    if not path.exists():
        _RAW = {}
        return _RAW
    raw = json.loads(path.read_text(encoding="utf-8"))
    if (
        not isinstance(raw, dict)
        or not isinstance(raw.get("layouts"), dict)
        or not isinstance(raw.get("value_layouts"), dict)
        or not isinstance(raw.get("flavors"), dict)
    ):
        raise ValueError(
            "measure_data.json: expected a top-level object with 'layouts', "
            "'value_layouts' and 'flavors' objects"
        )
    _RAW = raw
    return _RAW


def _sample_underlying(entry: dict) -> str | None:
    """The type name of the samples a flavor's value layout is given, when it is
    an array of one primitive (``{"layout": "waveform", "samples": {"array":
    "NumFloat64"}}``); None for a flavor with another or no value layout."""
    value = entry.get("value")
    if not isinstance(value, dict):
        return None
    samples = value.get("samples")
    if not isinstance(samples, dict):
        return None
    element = samples.get("array")
    return element if isinstance(element, str) else None


def _load_words() -> dict[str, tuple[str, str | None]]:
    global _WORDS, _FLAVORS
    if _WORDS is not None:
        return _WORDS
    words: dict[str, tuple[str, str | None]] = {}
    flavors: dict[tuple[str, str | None], str] = {}
    for flavor, entry in measure_json().get("flavors", {}).items():
        if flavor not in VALID_FLAVORS:
            raise ValueError(
                f"measure_data.json: unknown flavor {flavor!r} -- not a "
                f"MEASURE_DATA_FLAVOR member ({sorted(VALID_FLAVORS)})"
            )
        word = entry.get("word") if isinstance(entry, dict) else None
        if not isinstance(word, str):
            raise ValueError(f"measure_data.json: flavor {flavor!r} has no 'word'")
        key = (word, _sample_underlying(entry))
        if key in flavors:
            raise ValueError(
                f"measure_data.json: flavors {flavors[key]!r} and {flavor!r} "
                f"both read as {key!r}"
            )
        words[flavor] = key
        flavors[key] = flavor
    _WORDS = words
    _FLAVORS = flavors
    return words


def flavor_type_word(flavor: str) -> tuple[str, str | None]:
    """The type word of ``flavor`` and the underlying type name of its samples
    (``("Waveform", "NumFloat64")`` for ``Float64Waveform``, ``("TimeStamp",
    None)`` for ``TimeStamp``). Raises ``KeyError`` for a flavor the table does
    not name (an unnamed code is ``str(code)``)."""
    return _load_words()[flavor]


def flavor_of(word: str, sample_underlying: str | None) -> str | None:
    """The flavor whose type word and sample type are these: the inverse of
    ``flavor_type_word``; None when none is."""
    _load_words()
    assert _FLAVORS is not None
    return _FLAVORS.get((word, sample_underlying))
