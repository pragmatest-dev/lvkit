"""A type as lvnet text (spec §10.2): ``LVType`` to ``Array{I32, dimensions=2}``,
``Cluster{'x' : I16}``, ``TypeDef{'<identity>'}``, ``QueueRefnum{DBL}``.

``type_text`` is a type in a type position (a terminal, a field, an element): a
type with an identity is named, never re-inlined. ``definition_text`` is a
``types :`` definition: the structure of a type, one level, its identity left
off. The tables of words are shared with ``lvnet_type_read``.
"""

from __future__ import annotations

from ..lv_type_codes import BOOLEAN_TYPE_NAMES
from ..measure_flavors import flavor_type_word
from ..models import (
    SCALAR_TYPE_DESCRIPTOR,
    EventRegRow,
    FixedPointFormat,
    LVType,
    LVTypeKind,
    _is_error_cluster,
)
from ..refnum_kinds import (
    GENERIC_TYPE_WORD,
    RefnumParts,
    refnum_kind_for,
)
from ..string_literal import quote_name, quote_string

# Underlying type -> its type word (``I32``, ``DBL``, ``Boolean``, ``String``...).
SCALAR_WORDS: dict[str, str] = {
    **SCALAR_TYPE_DESCRIPTOR,
    **{name: "Boolean" for name in BOOLEAN_TYPE_NAMES},
    "Picture": "Picture",
    "Void": "Void",
}
# Type word -> the underlying type read back. Where several underlying types
# share a word, the one the parser makes most often.
UNDERLYING_BY_WORD: dict[str, str] = {
    **{word: underlying for underlying, word in SCALAR_WORDS.items()},
    "Boolean": "Boolean",
    "String": "String",
    "Variant": "LVVariant",
}
ENUM_REPRESENTATION: dict[str, str] = {
    "UnitUInt8": "U8",
    "UnitUInt16": "U16",
    "UnitUInt32": "U32",
}
ENUM_UNDERLYING_BY_REPRESENTATION: dict[str, str] = {
    word: underlying for underlying, word in ENUM_REPRESENTATION.items()
}
MEASURE_WORD = "MeasureData"

USER_EVENT_CODE = 1000
USER_EVENT_NAME = "User Event"

ARRAY_WORD = "Array"
CLUSTER_WORD = "Cluster"
ENUM_WORD = "Enum"
RING_WORD = "Ring"
SET_WORD = "Set"
MAP_WORD = "Map"
ERROR_WORD = "Error"
TYPEDEF_WORD = "TypeDef"
CLASS_WORD = "Class"
FIXED_POINT_WORD = "FixedPoint"
FIXED_POINT_SIGNED = "signed"
FIXED_POINT_UNSIGNED = "unsigned"
UNKNOWN = "?"
# The keywords that name a part of a type (spec §2.3).
DIMENSIONS_KEY = "dimensions"
DIMENSION_SIZES_KEY = "dimension-sizes"
VARIABLE_SIZE = "variable"
WORD_LENGTH_KEY = "word-length"
INTEGER_WORD_LENGTH_KEY = "integer-word-length"
MAP_KEY = "key"
MAP_VALUE = "value"


def _braced(word: str, *parts: str) -> str:
    return f"{word}{{{', '.join(parts)}}}"


def _named(key: str, value: str) -> str:
    """A part that stands by its keyword: ``dimensions=2``."""
    return f"{key}={value}"


def event_code_text(code: int | None) -> str:
    """An event registration row's event: its name, or its stored code."""
    if code == USER_EVENT_CODE:
        return quote_name(USER_EVENT_NAME)
    if code is None:
        return UNKNOWN
    return f"?0x{code & 0xFFFFFFFF:08X}"


def type_text(lv_type: LVType | None, expand: bool = False) -> str:
    """``lv_type`` in a type position: ``?`` for no type, a named type by its
    identity, anything else by its structure; ``expand`` writes every named type
    nested in it by its structure too."""
    if lv_type is None:
        return UNKNOWN
    if lv_type.typedef_name:
        if not expand:
            return _braced(TYPEDEF_WORD, quote_name(lv_type.typedef_name))
        written = (
            f"{quote_name(lv_type.typedef_name)} : {definition_text(lv_type, True)}"
        )
        return _braced(TYPEDEF_WORD, written)
    return definition_text(lv_type, expand)


def definition_text(lv_type: LVType, expand: bool = False) -> str:
    """The structure of ``lv_type``, without its own typedef identity (what a
    ``types :`` entry holds); nested types are written by ``type_text``."""
    if lv_type.unreadable is not None:
        return f"{UNKNOWN}(reason={quote_string(lv_type.unreadable)})"
    kind = lv_type.kind
    if kind == LVTypeKind.ARRAY:
        return _array_text(lv_type, expand)
    if kind in (LVTypeKind.ENUM, LVTypeKind.RING):
        return _item_list_text(lv_type, expand)
    if kind in (LVTypeKind.CLUSTER, LVTypeKind.TYPEDEF_REF):
        return _cluster_text(lv_type, expand)
    if kind == LVTypeKind.CLASS:
        return _class_text(lv_type.classname)
    return _primitive_text(lv_type, expand)


def _class_text(classname: str | None) -> str:
    if not classname:
        return UNKNOWN
    return _braced(CLASS_WORD, quote_name(classname))


def _array_text(lv_type: LVType, expand: bool = False) -> str:
    if lv_type.dotnet_type is not None:
        return _dotnet_text(lv_type)
    parts = [type_text(lv_type.element_type, expand)]
    dims = lv_type.dimensions
    if dims is None:
        parts.append(_named(DIMENSIONS_KEY, UNKNOWN))
    elif dims != 1:
        parts.append(_named(DIMENSIONS_KEY, str(dims)))
    sizes = lv_type.dimension_sizes
    if sizes is not None and any(size is not None for size in sizes):
        shown = ", ".join(VARIABLE_SIZE if s is None else str(s) for s in sizes)
        parts.append(_named(DIMENSION_SIZES_KEY, f"[{shown}]"))
    return _braced(ARRAY_WORD, *parts)


def _item_list_text(lv_type: LVType, expand: bool = False) -> str:
    is_enum = lv_type.kind == LVTypeKind.ENUM
    word = ENUM_WORD if is_enum else RING_WORD
    if not lv_type.values:
        return _braced(word, UNKNOWN)
    underlying = lv_type.underlying_type
    if underlying is None:
        rep = UNKNOWN
    elif is_enum:
        rep = ENUM_REPRESENTATION.get(underlying) or quote_name(underlying)
    else:
        rep = SCALAR_WORDS.get(underlying) or quote_name(underlying)
    items = list(lv_type.values.items())
    ordinal = [ev.value for _, ev in items] == list(range(len(items)))
    parts = [rep]
    for name, ev in items:
        if is_enum and ordinal:
            parts.append(quote_name(name))
        else:
            parts.append(f"{quote_name(name)}={ev.value}")
    return _braced(word, *parts)


def _cluster_text(lv_type: LVType, expand: bool = False) -> str:
    if _is_error_cluster(lv_type):
        return ERROR_WORD
    if lv_type.fields is None:
        return _braced(CLUSTER_WORD, UNKNOWN)
    parts = []
    for position, f in enumerate(lv_type.fields):
        label = quote_name(f.name) if f.labelled else f"@{position}"
        parts.append(f"{label} : {type_text(f.type, expand)}")
    return _braced(CLUSTER_WORD, *parts)


def _primitive_text(lv_type: LVType, expand: bool = False) -> str:
    underlying = lv_type.underlying_type
    if underlying is None:
        return UNKNOWN
    if underlying == "Refnum":
        return _refnum_text(lv_type, expand)
    if underlying == "Set":
        return _braced(SET_WORD, type_text(lv_type.element_type, expand))
    if underlying == "Map":
        return _braced(
            MAP_WORD,
            f"{MAP_KEY} : {type_text(lv_type.element_type, expand)}",
            f"{MAP_VALUE} : {type_text(lv_type.value_type, expand)}",
        )
    if underlying == MEASURE_WORD:
        return _measure_text(lv_type.measure_flavor)
    if lv_type.fixed_point is not None:
        return fixed_point_text(lv_type.fixed_point)
    word = SCALAR_WORDS.get(underlying)
    return word if word is not None else quote_name(underlying)


def fixed_point_text(fixed: FixedPointFormat) -> str:
    """``FixedPoint{signed, word-length=32, integer-word-length=16}``."""
    sign = FIXED_POINT_SIGNED if fixed.signed else FIXED_POINT_UNSIGNED
    return _braced(
        FIXED_POINT_WORD,
        sign,
        _named(WORD_LENGTH_KEY, str(fixed.word_bits)),
        _named(INTEGER_WORD_LENGTH_KEY, str(fixed.integer_bits)),
    )


def _measure_text(flavor: str | None) -> str:
    if flavor is None:
        return MEASURE_WORD
    try:
        word, sample = flavor_type_word(flavor)
    except KeyError:
        return _braced(MEASURE_WORD, flavor)
    if sample is None:
        return word
    sample_word = SCALAR_WORDS.get(sample)
    return _braced(word, sample_word if sample_word else quote_name(sample))


def _dotnet_text(lv_type: LVType) -> str:
    assert lv_type.dotnet_type is not None
    kind = refnum_kind_for("DotNet")
    assert kind is not None
    return _braced(kind.type_word, quote_name(lv_type.dotnet_type.qualified))


def _row_text(position: int, row: EventRegRow, expand: bool = False) -> str:
    label = quote_name(row.name) if row.name is not None else f"@{position}"
    return f"{label} {event_code_text(row.event_type)} : {type_text(row.type, expand)}"


def _refnum_text(lv_type: LVType, expand: bool = False) -> str:
    if lv_type.ref_type == "UDClassInst" or lv_type.classname:
        return (
            _class_text(lv_type.classname)
            if lv_type.classname
            else (_braced(GENERIC_TYPE_WORD, quote_name("UDClassInst")))
        )
    kind = refnum_kind_for(lv_type.ref_type)
    element = lv_type.element_type
    if kind is None:
        if lv_type.ref_type in (None, "Generic"):
            return GENERIC_TYPE_WORD
        name = quote_name(lv_type.ref_type or "")
        if element is None:
            return _braced(GENERIC_TYPE_WORD, name)
        return _braced(GENERIC_TYPE_WORD, f"{name} : {type_text(element, expand)}")
    word = kind.type_word
    if kind.parts == RefnumParts.CLASS:
        server = lv_type.server_class or UNKNOWN
        if element is None:
            return _braced(word, server)
        return _braced(word, f"{server} : {type_text(element, expand)}")
    if kind.parts == RefnumParts.DOTNET:
        if lv_type.dotnet_type is None:
            return (
                word if element is None else _braced(word, type_text(element, expand))
            )
        return _dotnet_text(lv_type)
    if kind.parts == RefnumParts.EVENT_NAME:
        if element is None and not lv_type.user_event_name:
            return word
        inner = type_text(element, expand)
        if lv_type.user_event_name:
            inner = f"{quote_name(lv_type.user_event_name)} : {inner}"
        return _braced(word, inner)
    if kind.parts == RefnumParts.EVENT_ROWS:
        if lv_type.event_rows is None:
            return word
        return _braced(
            word,
            *(_row_text(i, row, expand) for i, row in enumerate(lv_type.event_rows)),
        )
    if element is None:
        return word
    return _braced(word, type_text(element, expand))
