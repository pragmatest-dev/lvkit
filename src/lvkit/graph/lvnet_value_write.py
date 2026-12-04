"""The lvnet text of a value, written from its type (spec §10.3).

``value_text`` writes a decoded value (``StructuredValue``): a scalar by its type (a
number, a Boolean, a string, an enum or ring ``<n> '<item>'``, a Path, Not a Refnum,
a fixed-point decimal), and the constructors: ``[...]`` for an array,
``Cluster('<field>'=<value>, ...)`` (fields at their default left out), ``Error(...)``,
``Class{'<class>'}()``, ``TimeStamp("<ISO 8601>")``, ``CDB(x=<re>, y=<im>)``,
``Waveform{DBL}(...)``, ``Set(...)``, ``Map(...)``, ``Variant()``, ``Picture(...)`` and
``?(reason="...")``. The type decides the form, never the text.
"""

from __future__ import annotations

from collections import Counter
from fractions import Fraction

import hightime

from ..lv_type_codes import INTEGER_TYPE_NAMES, REAL_FLOAT_TYPE_NAMES, plain_number_name
from ..measure_data import measure_data_value_type
from ..models import (
    ComplexValue,
    EmptyArray,
    LVType,
    LVTypeKind,
    ScalarValue,
    StructuredValue,
    UndecodedValue,
    UntypedValue,
    VariantData,
    unique_names,
)
from ..parser.refnum_value import NULL_REFNUM, holds_handle
from ..path_value import is_path_text
from ..picture_records import PictureData
from ..string_literal import quote_name, quote_string
from .lvnet_number import number_text
from .lvnet_scalar import (
    DisplayText,
    escape_control_chars,
    is_display_text_type,
    lvnet_literal_token,
    lvnet_typed_scalar,
    string_text_of_literal,
)
from .lvnet_timestamp_text import timestamp_iso
from .lvnet_type_write import (
    ARRAY_WORD,
    CLASS_WORD,
    CLUSTER_WORD,
    DIMENSION_SIZES_KEY,
    ERROR_WORD,
    MAP_WORD,
    SCALAR_WORDS,
    SET_WORD,
    UNKNOWN,
    type_text,
)
from .lvnet_value_kind import ValueKind, value_kind
from .lvnet_value_picture import PICTURE_WORD, picture_text
from .lvnet_value_special import VARIANT_WORD, variant_text
from .type_default_value import (
    EMPTY_PICTURE_TEXT,
    holds_default_value,
)

NOT_A_REFNUM = "NotARefnum"
TIMESTAMP_WORD = "TimeStamp"
REASON_KEY = "reason"
REAL_KEY = "x"
IMAGINARY_KEY = "y"
ITEM_SEP = ", "
KEY_ASSIGN = "="
POSITION_MARK = "@"

# The float a complex number's components are, by the complex type's name.
COMPONENT_TYPE_NAMES = {
    "NumComplex64": "NumFloat32",
    "NumComplex128": "NumFloat64",
    "NumComplexExt": "NumFloatExt",
}


def pane_default_text(value: ScalarValue, lv_type: LVType | None) -> str:
    """The text of a front-panel control's saved default, which the pane holds as a
    typed scalar, or as the display text of an array or cluster value (the type's
    ``is_display_text_type``)."""
    if isinstance(value, DisplayText) or (
        isinstance(value, str) and is_display_text_type(lv_type)
    ):
        return escape_control_chars(value)
    return scalar_text(value, lv_type)


_WAVEFORM_WORD = "Waveform"
_CONSTRUCTOR_HEADS = frozenset(
    {
        ARRAY_WORD,
        CLUSTER_WORD,
        ERROR_WORD,
        CLASS_WORD,
        TIMESTAMP_WORD,
        VARIANT_WORD,
        PICTURE_WORD,
        SET_WORD,
        MAP_WORD,
        _WAVEFORM_WORD,
        *(SCALAR_WORDS[name] for name in COMPONENT_TYPE_NAMES),
    }
)
_ARRAY_OPEN = "["


def opens_value_constructor(text: str) -> bool:
    """Whether ``text`` opens a value constructor of §10.3: ``[``, or a constructor
    word then ``(`` or ``{``. A name that does is quoted where a net is expected."""
    if text.startswith(_ARRAY_OPEN):
        return True
    for at, char in enumerate(text):
        if char in "({":
            return text[:at] in _CONSTRUCTOR_HEADS
    return False


def empty_array_text(value: EmptyArray) -> str:
    """An empty array whose stored sizes are not all 0 is
    ``Array(dimension-sizes=[<size>, ...])``, every stored size slowest-varying
    first; any other empty array is ``[]``."""
    if not any(value.dimension_sizes):
        return "[]"
    sizes = ITEM_SEP.join(str(size) for size in value.dimension_sizes)
    return _constructor(ARRAY_WORD, [f"{DIMENSION_SIZES_KEY}{KEY_ASSIGN}[{sizes}]"])


def undecoded_text(reason: str) -> str:
    """``?(reason="...")``: a value lvkit does not decode, with why."""
    return f"{UNKNOWN}({REASON_KEY}{KEY_ASSIGN}{quote_string(reason)})"


def value_text(value: object, lv_type: LVType | None) -> str:
    """The lvnet text of ``value``, a decoded value of ``lv_type``; ``lv_type`` is
    None when the value's type is not known, which writes every part as it is."""
    if isinstance(value, UntypedValue):
        return value.text
    if isinstance(value, UndecodedValue):
        return undecoded_text(value.reason)
    if isinstance(value, PictureData):
        return picture_text(value)
    if value is None:
        return UNKNOWN
    if lv_type is None:
        return _untyped_text(value)
    return _WRITERS[value_kind(lv_type)](value, lv_type)


def scalar_text(value: ScalarValue, lv_type: LVType | None) -> str:
    """The lvnet text of a scalar ``value`` of ``lv_type``: a number, a Boolean, a
    string, an enum or ring, a Path, Not a Refnum. ``value`` is the parser's leaf
    text or the typed Python value; a string is the text it holds. A value the type
    does not read is written as the literal it is (a quoted string)."""
    if lv_type is not None:
        text = _typed_text(value, lv_type)
        if text is not None:
            return text
    return lvnet_literal_token(lvnet_typed_scalar(value, lv_type))


def enum_item_suffix(value: ScalarValue, lv_type: LVType | None) -> str:
    """`` '<item>'`` after the number of an enum or ring value that names an item,
    else ``""``."""
    item = lv_type.item_for(value) if lv_type is not None else None
    return "" if item is None else f" {quote_name(item)}"


def _typed_text(value: ScalarValue, lv_type: LVType) -> str | None:
    """``value`` written by its type, or None when the type reads no such value."""
    if holds_handle(lv_type) and value == NULL_REFNUM:
        return NOT_A_REFNUM
    underlying = lv_type.underlying_type or ""
    if underlying == "Path":
        return value if isinstance(value, str) and is_path_text(value) else None
    ordinal = ordinal_text(value, lv_type)
    if ordinal is not None:
        return ordinal
    if lv_type.kind != LVTypeKind.PRIMITIVE:
        return None
    if underlying in INTEGER_TYPE_NAMES:
        return _integer_text(value)
    if underlying in REAL_FLOAT_TYPE_NAMES:
        return _float_text(value, underlying)
    return None


def ordinal_text(value: ScalarValue, lv_type: LVType) -> str | None:
    """``<n> '<item>'`` for the value of an enum or ring (a type that has items),
    the bare number when it is no item; None for any other type or a value that is
    no whole number."""
    if lv_type.kind not in (LVTypeKind.ENUM, LVTypeKind.RING) and not lv_type.values:
        return None
    integer = _integer_text(value)
    if integer is None:
        return None
    return integer + enum_item_suffix(value, lv_type)


def _integer_text(value: ScalarValue) -> str | None:
    if isinstance(value, (bool, float)) or not isinstance(value, (int, str)):
        return None
    try:
        return str(int(value))
    except ValueError:
        return None


def _float_text(value: ScalarValue, underlying: str) -> str | None:
    if isinstance(value, bool) or not isinstance(value, (int, float, str)):
        return None
    leaf = repr(value) if isinstance(value, float) else str(value)
    try:
        float(leaf)
    except ValueError:
        return None
    return number_text(leaf, underlying)


def _constructor(head: str, items: list[str]) -> str:
    return f"{head}({ITEM_SEP.join(items)})"


def _leaf_text(value: object, lv_type: LVType) -> str:
    """A scalar leaf of ``lv_type``: its text as the parser holds it (a string is the
    ``repr`` of its text)."""
    if not isinstance(value, (str, int, float)):
        return _untyped_text(value)
    return scalar_text(string_text_of_literal(value, lv_type), lv_type)


def _fixed_point_text(value: object, lv_type: LVType) -> str:
    """A fixed-point number is its decimal text."""
    if isinstance(value, str):
        try:
            Fraction(value)
        except ValueError:
            return _untyped_text(value)
        return value
    return _untyped_text(value)


def _array_text(value: object, lv_type: LVType) -> str:
    element = lv_type.element_type
    if isinstance(value, EmptyArray):
        return empty_array_text(value)
    if not isinstance(value, list):
        return _untyped_text(value)
    return _nested_array(value, element, lv_type.dimensions or 1)


def _nested_array(
    items: list[StructuredValue], element: LVType | None, depth: int
) -> str:
    if depth > 1:
        parts = [
            _nested_array(item, element, depth - 1)
            if isinstance(item, list)
            else value_text(item, None)
            for item in items
        ]
    else:
        parts = [value_text(item, element) for item in items]
    return f"[{ITEM_SEP.join(parts)}]"


def _field_items(value: dict[str, StructuredValue], lv_type: LVType) -> list[str]:
    """``'<field>'=<value>`` of each field of a cluster that is not at its default,
    ``@<k>=<value>`` for a field with no label or a label another field has."""
    fields = lv_type.fields or []
    shared = Counter(f.name for f in fields)
    items: list[str] = []
    for position, (field, key) in enumerate(
        zip(fields, unique_names(f.name for f in fields), strict=True)
    ):
        if key not in value or holds_default_value(value[key], field.type):
            continue
        if not field.labelled:
            label = f"{POSITION_MARK}{position}"
        elif shared[field.name] > 1:
            label = f"{quote_name(field.name)}{POSITION_MARK}{position}"
        else:
            label = quote_name(field.name)
        items.append(f"{label}{KEY_ASSIGN}{value_text(value[key], field.type)}")
    return items


def _cluster_text(value: object, lv_type: LVType) -> str:
    if not isinstance(value, dict):
        return _untyped_text(value)
    head = ERROR_WORD if value_kind(lv_type) is ValueKind.ERROR else CLUSTER_WORD
    return _constructor(head, _field_items(value, lv_type))


def _waveform_text(value: object, lv_type: LVType) -> str:
    parts = measure_data_value_type(lv_type.measure_flavor)
    if not isinstance(value, dict) or parts is None:
        return _untyped_text(value)
    return _constructor(type_text(lv_type), _field_items(value, parts))


def _class_text(value: object, lv_type: LVType) -> str:
    identity = value if isinstance(value, str) and value else lv_type.classname
    return _constructor(f"{CLASS_WORD}{{{quote_name(identity or '')}}}", [])


def _timestamp_text(value: object, lv_type: LVType) -> str:
    if not isinstance(value, hightime.datetime):
        return _untyped_text(value)
    return _constructor(TIMESTAMP_WORD, [quote_string(timestamp_iso(value))])


def _complex_text(value: object, lv_type: LVType) -> str:
    if not isinstance(value, ComplexValue):
        return _untyped_text(value)
    underlying = plain_number_name(lv_type.underlying_type or "")
    return _complex_constructor(SCALAR_WORDS[underlying], value, underlying)


def _complex_constructor(word: str, value: ComplexValue, underlying: str) -> str:
    component = COMPONENT_TYPE_NAMES[underlying]
    return _constructor(
        word,
        [
            f"{REAL_KEY}{KEY_ASSIGN}{number_text(value.real, component)}",
            f"{IMAGINARY_KEY}{KEY_ASSIGN}{number_text(value.imag, component)}",
        ],
    )


def _variant_text(value: object, lv_type: LVType) -> str:
    if not isinstance(value, VariantData):
        return _untyped_text(value)
    return variant_text(value, value_text)


def _picture_text(value: object, lv_type: LVType) -> str:
    if value == EMPTY_PICTURE_TEXT:
        return _constructor(PICTURE_WORD, [])
    return _untyped_text(value)


def _collection_items(value: object, lv_type: LVType) -> list[str] | None:
    if not isinstance(value, list):
        return None
    if lv_type.underlying_type == "Set":
        return [value_text(item, lv_type.element_type) for item in value]
    keyed = [
        f"{value_text(entry[0], lv_type.element_type)}{KEY_ASSIGN}"
        f"{value_text(entry[1], lv_type.value_type)}"
        for entry in value
        if isinstance(entry, list) and len(entry) == 2
    ]
    return keyed if len(keyed) == len(value) else None


def _collection_text(value: object, lv_type: LVType) -> str:
    items = _collection_items(value, lv_type)
    if items is None:
        return _untyped_text(value)
    word = SET_WORD if lv_type.underlying_type == "Set" else MAP_WORD
    return _constructor(word, items)


def _untyped_text(value: object) -> str:
    """``value`` written without a type: every part as it is."""
    if isinstance(value, dict):
        return _constructor(
            CLUSTER_WORD,
            [
                f"{quote_name(key)}{KEY_ASSIGN}{value_text(item, None)}"
                for key, item in value.items()
            ],
        )
    if isinstance(value, list):
        return f"[{ITEM_SEP.join(value_text(item, None) for item in value)}]"
    if isinstance(value, hightime.datetime):
        return _constructor(TIMESTAMP_WORD, [quote_string(timestamp_iso(value))])
    if isinstance(value, EmptyArray):
        return empty_array_text(value)
    if isinstance(value, ComplexValue):
        return _complex_constructor("CDB", value, "NumComplex128")
    if isinstance(value, (str, int, float, bool)):
        return scalar_text(value, None)
    return undecoded_text(f"a value of {type(value).__name__}")


_WRITERS = {
    ValueKind.CLASS_OBJECT: _class_text,
    ValueKind.PICTURE: _picture_text,
    ValueKind.VARIANT: _variant_text,
    ValueKind.TIMESTAMP: _timestamp_text,
    ValueKind.WAVEFORM: _waveform_text,
    ValueKind.ERROR: _cluster_text,
    ValueKind.CLUSTER: _cluster_text,
    ValueKind.ARRAY: _array_text,
    ValueKind.SET: _collection_text,
    ValueKind.MAP: _collection_text,
    ValueKind.FIXED_POINT: _fixed_point_text,
    ValueKind.COMPLEX: _complex_text,
    ValueKind.ENUM: _leaf_text,
    ValueKind.SCALAR: _leaf_text,
}
