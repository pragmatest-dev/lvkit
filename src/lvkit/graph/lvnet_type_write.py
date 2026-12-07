"""A type as lvnet text (spec §10.2): ``LVType`` to ``Array{I32, dimensions=2}``,
``Cluster{'x' : I16}``, ``TypeDef{'<identity>'}``, ``QueueRefnum{DBL}``.

``type_text`` is a type in a type position (a terminal, a field, an element): a
type with an identity is named, never re-inlined. ``definition_text`` is a
``types:`` definition: the structure of a type, one level, its identity left
off. The tables of words are shared with ``lvnet_type_read``.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Protocol

from ..lv_type_codes import BOOLEAN_TYPE_NAMES, is_unit_number_name, plain_number_name
from ..measure_flavors import flavor_type_word
from ..models import (
    SCALAR_TYPE_DESCRIPTOR,
    EventRegRow,
    FixedPointFormat,
    LVType,
    LVTypeKind,
    _is_canonical_error_cluster,
)
from ..physical_units import unit_part_text
from ..refnum_kinds import (
    GENERIC_TYPE_WORD,
    RefnumParts,
    refnum_kind_for,
)
from ..refnum_tag import TAG_TYPE_NAME
from ..string_literal import quote_name, quote_string
from .lvnet_pane_type import FUNCTION_NAME, PANE_WORD, pane_text
from .lvnet_repeated_types import plain_types, written_type
from .lvnet_tag_text import TYPE_NAME_KEY, io_name_text, record_parts
from .lvnet_unknown import (
    CLASS_ID_KEY,
    REASON_KEY,
    UNKNOWN,
    unknown_event_type_text,
    unknown_text,
)
from .netlist_models import NameText

SUB_STRING_NAME = "SubString"
SUB_STRING_WORD = "SubString"
SUB_ARRAY_NAME = "SubArray"
SUB_ARRAY_WORD = "SubArray"

# A stored type kind NI does not name -> its type word: the kind's own name spelled
# out.
STORED_KIND_WORDS: dict[str, str] = {
    "AlignmntMarker": "AlignmentMarker",
    "Block": "Block",
    "TypeBlock": "TypeBlock",
    "VoidBlock": "VoidBlock",
    "AlignedBlock": "AlignedBlock",
    "RepeatedBlock": "RepeatedBlock",
    "Ptr": "Pointer",
    "PtrTo": "PointerTo",
    "ExtData": "ExtData",
    "ArrayDataPtr": "ArrayDataPointer",
    "ArrayInterfc": "ArrayInterface",
    "InterfcToData": "InterfaceToData",
}
# Underlying type -> its type word (``I32``, ``DBL``, ``Boolean``, ``String``...).
SCALAR_WORDS: dict[str, str] = {
    **SCALAR_TYPE_DESCRIPTOR,
    **STORED_KIND_WORDS,
    **{name: "Boolean" for name in BOOLEAN_TYPE_NAMES},
    "Picture": "Picture",
    "Void": "Void",
    SUB_STRING_NAME: SUB_STRING_WORD,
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
# Writes a value of a type (``lvnet_value_write.value_text``): handed to the type
# writer, as values hold types and types hold values.
ValueWriter = Callable[[object, LVType | None], str]


class Expansion(Protocol):
    """Says whether a named type is written by its structure where it stands.
    ``control`` is the same rule for the type of a control, which is how a type that
    is written more than once is defined (spec §10.2): one definition for every
    position that writes it."""

    def __call__(self, named: LVType) -> bool: ...

    @property
    def control(self) -> Expansion: ...


# The keywords that name a part of a type (spec §2.3).
DIMENSIONS_KEY = "dimensions"
DIMENSION_SIZES_KEY = "dimension-sizes"
ELEMENT_DEFAULT_KEY = "element-default"
DISABLED_ITEMS_KEY = "disabled-items"
VARIABLE_SIZE = "variable"
WORD_LENGTH_KEY = "word-length"
INTEGER_WORD_LENGTH_KEY = "integer-word-length"
MAP_KEY = "key"
MAP_VALUE = "value"
# A strict reference names the type it refers to: a control reference its data
# (``value``, as a Map's value), a VI reference its connector pane
# (``connector-pane``).
STRICT_VALUE_KEY = MAP_VALUE
STRICT_PANE_KEY = "connector-pane"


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
    return unknown_event_type_text(code)


class _ExpandAll:
    """The ``Expansion`` that writes every named type by its structure."""

    def __call__(self, named: LVType) -> bool:
        return True

    @property
    def control(self) -> Expansion:
        return self


expand_all: Expansion = _ExpandAll()


def type_text(
    lv_type: LVType | None,
    expand: Expansion | None = None,
    values: ValueWriter | None = None,
) -> str:
    """``lv_type`` in a type position: ``?`` for no type, a named type by its
    identity, anything else by its structure. ``expand`` says which named types
    (itself and every one nested in it) are written by their structure too:
    ``TypeDef{'<identity>' : <structure>}``."""
    if lv_type is None:
        return UNKNOWN
    if lv_type.typedef_name:
        if expand is None or not expand(lv_type):
            return _braced(TYPEDEF_WORD, quote_name(lv_type.typedef_name))
        structure = written_type(
            _definition_word(lv_type),
            lambda: definition_text(lv_type, expand, values),
            lambda: definition_text(lv_type, expand.control, values),
        )
        identity = quote_name(lv_type.typedef_name)
        return _braced(TYPEDEF_WORD, f"{identity} : {structure}")
    control = None if expand is None else expand.control
    return written_type(
        naming_word(lv_type),
        lambda: definition_text(lv_type, expand, values),
        lambda: definition_text(lv_type, control, values),
    )


def structure_text(lv_type: LVType) -> str:
    """``definition_text`` of ``lv_type`` with every type in it written in full, for
    comparing two structures."""
    with plain_types():
        return definition_text(lv_type)


def naming_word(lv_type: LVType) -> str | None:
    """The type word of a type whose braces carry a list: the types spec §10.2
    defines once in ``types:`` when a VI's text writes one twice. None for every
    other type (a wrapper of one type, a typedef, a class, an error cluster, a
    scalar)."""
    if lv_type.typedef_name:
        return None
    return _definition_word(lv_type)


def _definition_word(lv_type: LVType) -> str | None:
    """``naming_word`` of the structure of ``lv_type``, whether or not it is a
    typedef: the word of the definition a typedef written in full names."""
    if lv_type.unreadable is not None:
        return None
    kind = lv_type.kind
    if kind in (LVTypeKind.ENUM, LVTypeKind.RING):
        if not lv_type.values:
            return None
        return ENUM_WORD if kind == LVTypeKind.ENUM else RING_WORD
    if kind in (LVTypeKind.CLUSTER, LVTypeKind.TYPEDEF_REF):
        if _is_canonical_error_cluster(lv_type) or not lv_type.fields:
            return None
        return CLUSTER_WORD
    if kind != LVTypeKind.PRIMITIVE:
        return None
    underlying = lv_type.underlying_type
    if underlying == FUNCTION_NAME:
        return PANE_WORD if lv_type.pane else None
    if underlying == "Map":
        return MAP_WORD
    if underlying == "Refnum":
        return _refnum_naming_word(lv_type)
    return None


def _refnum_naming_word(lv_type: LVType) -> str | None:
    """The word of a reference whose braces hold a list of parts beyond its class:
    a strict VI Server reference, a user event with its data, a registration with
    its rows."""
    if lv_type.ref_type == "UDClassInst" or lv_type.classname:
        return None
    kind = refnum_kind_for(lv_type.ref_type)
    if kind is None:
        return None
    if kind.parts == RefnumParts.CLASS:
        has_parts = lv_type.element_type is not None
    elif kind.parts == RefnumParts.EVENT_NAME:
        has_parts = lv_type.element_type is not None or bool(lv_type.user_event_name)
    elif kind.parts == RefnumParts.EVENT_ROWS:
        has_parts = bool(lv_type.event_rows)
    else:
        return None
    return kind.type_word if has_parts else None


def definition_text(
    lv_type: LVType, expand: Expansion | None = None, values: ValueWriter | None = None
) -> str:
    """The structure of ``lv_type``, without its own typedef identity (what a
    ``types:`` entry holds); nested types are written by ``type_text``."""
    if lv_type.unreadable is not None:
        return unknown_text(REASON_KEY, quote_string(lv_type.unreadable))
    kind = lv_type.kind
    if kind == LVTypeKind.ARRAY:
        return _array_text(lv_type, expand, values)
    if kind in (LVTypeKind.ENUM, LVTypeKind.RING):
        return _item_list_text(lv_type, expand, values)
    if kind in (LVTypeKind.CLUSTER, LVTypeKind.TYPEDEF_REF):
        return _cluster_text(lv_type, expand, values)
    if kind == LVTypeKind.CLASS:
        return _class_text(lv_type.classname)
    return _primitive_text(lv_type, expand, values)


def _class_text(classname: str | None) -> str:
    if not classname:
        return UNKNOWN
    return _braced(CLASS_WORD, quote_name(classname))


def _array_text(
    lv_type: LVType, expand: Expansion | None = None, values: ValueWriter | None = None
) -> str:
    parts = [type_text(lv_type.element_type, expand, values)]
    dims = lv_type.dimensions
    if dims is None:
        parts.append(_named(DIMENSIONS_KEY, UNKNOWN))
    elif dims != 1:
        parts.append(_named(DIMENSIONS_KEY, str(dims)))
    sizes = lv_type.dimension_sizes
    if sizes is not None and any(size is not None for size in sizes):
        shown = ", ".join(VARIABLE_SIZE if s is None else str(s) for s in sizes)
        parts.append(_named(DIMENSION_SIZES_KEY, f"[{shown}]"))
    if lv_type.element_default is not None and lv_type.element_type is not None:
        if values is None:
            raise ValueError(
                "an array's element default is written with a value writer"
            )
        parts.append(
            _named(
                ELEMENT_DEFAULT_KEY,
                values(lv_type.element_default, lv_type.element_type),
            )
        )
    word = SUB_ARRAY_WORD if lv_type.underlying_type == SUB_ARRAY_NAME else ARRAY_WORD
    return _braced(word, *parts)


def _item_list_text(
    lv_type: LVType, expand: Expansion | None = None, values: ValueWriter | None = None
) -> str:
    is_enum = lv_type.kind == LVTypeKind.ENUM
    word = ENUM_WORD if is_enum else RING_WORD
    underlying = lv_type.underlying_type
    if underlying is None:
        rep = UNKNOWN
    elif is_enum:
        rep = ENUM_REPRESENTATION.get(underlying) or quote_name(underlying)
    else:
        rep = SCALAR_WORDS.get(underlying) or quote_name(underlying)
    if lv_type.values is None:
        if underlying is None:
            return _braced(word, UNKNOWN)
        return _braced(word, rep, UNKNOWN)
    if not lv_type.values:
        return _braced(word, rep)
    items = list(lv_type.values.items())
    ordinal = [ev.value for _, ev in items] == list(range(len(items)))
    parts = [rep]
    for name, ev in items:
        if is_enum and ordinal:
            parts.append(quote_name(name))
        else:
            parts.append(f"{quote_name(name)}={ev.value}")
    disabled = [quote_name(name) for name, ev in items if ev.disabled]
    if disabled:
        parts.append(_named(DISABLED_ITEMS_KEY, f"[{', '.join(disabled)}]"))
    return _braced(word, *parts)


def _cluster_text(
    lv_type: LVType, expand: Expansion | None = None, values: ValueWriter | None = None
) -> str:
    if _is_canonical_error_cluster(lv_type):
        return ERROR_WORD
    if lv_type.fields is None:
        return _braced(CLUSTER_WORD, UNKNOWN)
    parts = []
    for position, f in enumerate(lv_type.fields):
        label = quote_name(f.name) if f.labelled else f"@{position}"
        parts.append(f"{label} : {type_text(f.type, expand, values)}")
    return _braced(CLUSTER_WORD, *parts)


def _primitive_text(
    lv_type: LVType, expand: Expansion | None = None, values: ValueWriter | None = None
) -> str:
    underlying = lv_type.underlying_type
    if underlying is None:
        return UNKNOWN
    if underlying == "Refnum":
        return _tagged(_refnum_text(lv_type, expand, values), lv_type)
    if underlying == TAG_TYPE_NAME:
        return io_name_text(lv_type.tag_code, lv_type.tag_ident)
    if underlying == FUNCTION_NAME:
        return pane_text(lv_type, lambda t: type_text(t, expand, values))
    if underlying == "Set":
        return _braced(SET_WORD, type_text(lv_type.element_type, expand, values))
    if underlying == "Map":
        return _braced(
            MAP_WORD,
            f"{MAP_KEY} : {type_text(lv_type.element_type, expand, values)}",
            f"{MAP_VALUE} : {type_text(lv_type.value_type, expand, values)}",
        )
    if underlying == MEASURE_WORD:
        return _measure_text(lv_type.measure_flavor)
    if lv_type.fixed_point is not None:
        return fixed_point_text(lv_type.fixed_point)
    if is_unit_number_name(underlying):
        number = SCALAR_WORDS[plain_number_name(underlying)]
        return _braced(number, unit_part_text(lv_type.unit))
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


def dotnet_type_setting(lv_type: LVType | None) -> NameText | None:
    """The ``dotnet-type=`` of a .NET node's terminal: the .NET type its type
    text does not name, which is every type but a .NET reference (spec §7a)."""
    if lv_type is None or lv_type.dotnet_type is None:
        return None
    kind = refnum_kind_for(lv_type.ref_type)
    if (
        lv_type.kind == LVTypeKind.PRIMITIVE
        and lv_type.underlying_type == "Refnum"
        and kind is not None
        and kind.parts == RefnumParts.DOTNET
    ):
        return None
    return NameText(lv_type.dotnet_type.qualified)


def _dotnet_text(lv_type: LVType) -> str:
    assert lv_type.dotnet_type is not None
    kind = refnum_kind_for("DotNet")
    assert kind is not None
    return _braced(kind.type_word, quote_name(lv_type.dotnet_type.qualified))


def _row_text(
    position: int,
    row: EventRegRow,
    expand: Expansion | None = None,
    values: ValueWriter | None = None,
) -> str:
    label = quote_name(row.name) if row.name is not None else f"@{position}"
    shown = type_text(row.type, expand, values)
    return f"{label} {event_code_text(row.event_type)} : {shown}"


def _tagged(text: str, lv_type: LVType) -> str:
    """``text``, a reference type's text, extended with its control's own record."""
    if lv_type.refnum_tag is None:
        return text
    parts = record_parts(lv_type.refnum_tag, lv_type.io_name_code)
    if not parts:
        return text
    if text.endswith("}"):
        return f"{text[:-1]}, {', '.join(parts)}}}"
    return _braced(text, *parts)


def _driver_text(
    word: str, lv_type: LVType, expand: Expansion | None, values: ValueWriter | None
) -> str:
    """A reference that names a driver resource: its stored class, its I/O name
    type, then its library (``UserDefinedTagRefnum{'Task', IOName{daqmx-task-name},
    type-name='NIDAQ'}``); each part the file does not store is left out."""
    parts = []
    if lv_type.ref_ident is not None:
        parts.append(quote_name(lv_type.ref_ident))
    if lv_type.element_type is not None:
        parts.append(type_text(lv_type.element_type, expand, values))
    if lv_type.ref_type_name is not None:
        parts.append(_named(TYPE_NAME_KEY, quote_name(lv_type.ref_type_name)))
    return _braced(word, *parts) if parts else word


def _unknown_class_text(lv_type: LVType) -> str:
    """The class of a generic reference no row names: ``?(class-id=<n>)`` with the
    stored number, else ``?``."""
    if lv_type.class_id is None:
        return UNKNOWN
    return unknown_text(CLASS_ID_KEY, str(lv_type.class_id))


def _refnum_text(
    lv_type: LVType, expand: Expansion | None = None, values: ValueWriter | None = None
) -> str:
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
        return _braced(GENERIC_TYPE_WORD, name, type_text(element, expand, values))
    word = kind.type_word
    if kind.parts == RefnumParts.DRIVER:
        return _driver_text(word, lv_type, expand, values)
    if kind.parts == RefnumParts.CLASS:
        server = lv_type.server_class or _unknown_class_text(lv_type)
        if element is None:
            return _braced(word, server)
        key = (
            STRICT_PANE_KEY
            if element.underlying_type == FUNCTION_NAME
            else STRICT_VALUE_KEY
        )
        return _braced(word, server, f"{key} : {type_text(element, expand, values)}")
    if kind.parts == RefnumParts.DOTNET:
        if lv_type.dotnet_type is None:
            return (
                word
                if element is None
                else _braced(word, type_text(element, expand, values))
            )
        return _dotnet_text(lv_type)
    if kind.parts == RefnumParts.EVENT_NAME:
        if element is None and not lv_type.user_event_name:
            return word
        inner = type_text(element, expand, values)
        if lv_type.user_event_name:
            inner = f"{quote_name(lv_type.user_event_name)} : {inner}"
        return _braced(word, inner)
    if kind.parts == RefnumParts.EVENT_ROWS:
        if lv_type.event_rows is None:
            return word
        return _braced(
            word,
            *(
                _row_text(i, row, expand, values)
                for i, row in enumerate(lv_type.event_rows)
            ),
        )
    if element is None:
        return word
    return _braced(word, type_text(element, expand, values))
