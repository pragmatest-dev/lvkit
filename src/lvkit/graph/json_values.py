"""A value as JSON, and back: the one place a decoded value meets JSON.

The type of a value decides how it is written, as in ``lvnet_value_write``: a
Boolean is ``true`` / ``false``, an integer an integer, a float a number (``NaN``,
``Infinity`` and ``-Infinity`` the strings of those names), a String its text
(non-text bytes ``{"bytes": <base64>}``), a Path ``{"kind", "components"}``, an enum
the name of its item, a ring its number, Not a Refnum ``null``, a time its ISO 8601
text, a complex number ``{"re", "im"}``, an array nested lists, a cluster an object
keyed by field name (the position for a field with no name), a Variant ``{"type",
"value", "attributes"}``. A part lvkit does not decode is ``null`` in its place and a
``{"path", "reason"}`` entry in the owner's ``undecoded`` list.

``TypedValueRecord`` is the base of a record that holds a value beside its type
(``value`` and ``lv_type``): it writes the value by the type and reads it back.
"""

from __future__ import annotations

import ast
import base64
import math
from typing import TYPE_CHECKING, Annotated, Any, ClassVar

import hightime
from pydantic import (
    Field,
    GetPydanticSchema,
    PlainSerializer,
    PlainValidator,
    SerializationInfo,
    WithJsonSchema,
    model_validator,
)
from pydantic_core import core_schema

from ..lv_type_codes import (
    BOOLEAN_TYPE_NAMES,
    INTEGER_TYPE_NAMES,
    REAL_FLOAT_TYPE_NAMES,
    plain_number_name,
)
from ..measure_data import measure_data_value_type
from ..models import (
    ComplexValue,
    EmptyArray,
    LVType,
    LVTypeKind,
    SavedTag,
    ScalarValue,
    StructuredValue,
    UndecodedValue,
    VariantData,
    unique_names,
)
from ..parser.refnum_value import NULL_REFNUM, holds_handle
from ..path_value import PathType, format_path, parse_path
from ..picture_records import PictureData, PictureRecord
from .json_record import JsonRecord
from .lvnet_number import read_number
from .lvnet_scalar import is_string_value_type
from .lvnet_timestamp_text import read_timestamp_iso, timestamp_iso
from .lvnet_value_kind import ValueKind, value_kind
from .type_default_value import EMPTY_PICTURE_TEXT
from .type_words import COMPONENT_TYPE_NAMES

Undecoded = list[dict[str, Any]]
_NUMBER_WORDS = {"NaN": math.nan, "Infinity": math.inf, "-Infinity": -math.inf}
_UNDECODED = "undecoded"


def _number(leaf: str | int | float) -> int | float | str:
    """A number as JSON holds it: an int, a float, or the word of a value JSON has
    no number for."""
    if isinstance(leaf, int | float) and not isinstance(leaf, bool):
        number = leaf
    else:
        try:
            number = int(leaf)
        except ValueError:
            number = float(leaf)
    if isinstance(number, float):
        if math.isnan(number):
            return "NaN"
        if math.isinf(number):
            return "Infinity" if number > 0 else "-Infinity"
    return number


def _number_of(shown: int | float | str) -> int | float:
    if isinstance(shown, str):
        return _NUMBER_WORDS[shown]
    return shown


# ------------------------------------------------------------------ writing


def encode_typed(
    value: object, lv_type: LVType | None, *, typed_top: bool = False
) -> tuple[Any, Undecoded]:
    """``value`` of ``lv_type`` as JSON, and the parts not decoded. ``typed_top`` is
    set when a scalar at the top is a Python Boolean, int or float rather than the
    parser's text (a control's saved default)."""
    undecoded: Undecoded = []
    return _write(value, lv_type, [], undecoded, typed_top), undecoded


def _write(
    value: object,
    lv_type: LVType | None,
    path: list[object],
    undecoded: Undecoded,
    typed_top: bool = False,
) -> Any:
    if isinstance(value, UndecodedValue):
        undecoded.append({"path": list(path), "reason": value.reason})
        return None
    if value is None:
        return None
    if isinstance(value, VariantData):
        return _write_variant(value, path, undecoded)
    if isinstance(value, PictureData):
        return [
            {"opcode": r.opcode, "payload": base64.b64encode(r.payload).decode()}
            for r in value.records
        ]
    if lv_type is None:
        return _write_untyped(value, path, undecoded)
    writer = _WRITERS[value_kind(lv_type)]
    return writer(value, lv_type, path, undecoded, typed_top)


def _write_untyped(value: object, path: list[object], undecoded: Undecoded) -> Any:
    if isinstance(value, dict):
        return {
            key: _write(item, None, [*path, key], undecoded)
            for key, item in value.items()
        }
    if isinstance(value, list):
        return [
            _write(item, None, [*path, i], undecoded) for i, item in enumerate(value)
        ]
    if isinstance(value, hightime.datetime):
        return timestamp_iso(value)
    if isinstance(value, EmptyArray):
        return {"dimension_sizes": list(value.dimension_sizes), "elements": []}
    if isinstance(value, ComplexValue):
        return {"re": _number(float(value.real)), "im": _number(float(value.imag))}
    if isinstance(value, float):
        return _number(value)
    if isinstance(value, str | int | bool):
        return value
    reason = f"a value of {type(value).__name__}"
    undecoded.append({"path": list(path), "reason": reason})
    return None


def _write_variant(
    value: VariantData, path: list[object], undecoded: Undecoded
) -> dict[str, Any]:
    from .json_types import lv_type_to_json  # json_types writes values too

    held = _write(value.value, value.value_type, [*path, "value"], undecoded)
    return {
        "type": lv_type_to_json(value.value_type),
        "value": held,
        "attributes": [
            {
                "name": name,
                "value": _write_variant(
                    attribute, [*path, "attributes", i, "value"], undecoded
                ),
            }
            for i, (name, attribute) in enumerate(value.attributes)
        ],
    }


def _write_leaf(
    value: object,
    lv_type: LVType,
    path: list[object],
    undecoded: Undecoded,
    typed_top: bool,
) -> Any:
    if not isinstance(value, str | int | float):
        return _write_untyped(value, path, undecoded)
    if holds_handle(lv_type) and value == NULL_REFNUM:
        return None
    underlying = lv_type.underlying_type or ""
    if underlying == "Path" and isinstance(value, str):
        parsed = parse_path(value)
        if parsed is not None:
            return {"kind": parsed[0].name.lower(), "components": parsed[1]}
        return value
    if lv_type.kind in (LVTypeKind.ENUM, LVTypeKind.RING) or lv_type.values:
        return _write_item(value, lv_type)
    if underlying in BOOLEAN_TYPE_NAMES and value in ("True", "False", True, False):
        return value is True or value == "True"
    if underlying in INTEGER_TYPE_NAMES:
        return _typed_number(value, int)
    if underlying in REAL_FLOAT_TYPE_NAMES:
        return _typed_number(value, float)
    if is_string_value_type(lv_type) and isinstance(value, str):
        return value if typed_top else _write_string(value)
    return value


def _typed_number(value: str | int | float, kind: type) -> Any:
    try:
        return _number(kind(value))
    except ValueError:
        return value


def _write_string(leaf: str) -> Any:
    """The text a String value holds: the leaf is a Python literal of it."""
    try:
        text = ast.literal_eval(leaf)
    except (ValueError, SyntaxError):
        return leaf
    if isinstance(text, bytes):
        return {"bytes": base64.b64encode(text).decode()}
    return text if isinstance(text, str) else leaf


def _write_item(value: str | int | float, lv_type: LVType) -> Any:
    try:
        number = int(value)
    except ValueError:
        return value
    if lv_type.kind == LVTypeKind.ENUM:
        item = lv_type.item_for(number)
        if item is not None:
            return item
    return number


def _write_array(
    value: object,
    lv_type: LVType,
    path: list[object],
    undecoded: Undecoded,
    typed_top: bool,
) -> Any:
    if isinstance(value, EmptyArray):
        return _write_untyped(value, path, undecoded)
    if not isinstance(value, list):
        return _write_untyped(value, path, undecoded)
    return _write_dimension(
        value, lv_type.element_type, lv_type.dimensions or 1, path, undecoded
    )


def _write_dimension(
    items: list[Any],
    element: LVType | None,
    depth: int,
    path: list[object],
    undecoded: Undecoded,
) -> list[Any]:
    shown = []
    for i, item in enumerate(items):
        here = [*path, i]
        if depth > 1 and isinstance(item, list):
            shown.append(_write_dimension(item, element, depth - 1, here, undecoded))
        else:
            shown.append(_write(item, element if depth == 1 else None, here, undecoded))
    return shown


def _field_keys(lv_type: LVType) -> list[str]:
    fields = lv_type.fields or []
    return [
        name if f.labelled else str(position)
        for position, (f, name) in enumerate(
            zip(fields, unique_names(f.name for f in fields), strict=True)
        )
    ]


def _write_cluster(
    value: object,
    lv_type: LVType,
    path: list[object],
    undecoded: Undecoded,
    typed_top: bool,
) -> Any:
    if not isinstance(value, dict):
        return _write_untyped(value, path, undecoded)
    fields = lv_type.fields or []
    names = unique_names(f.name for f in fields)
    if set(value) != set(names):
        return _write_untyped(value, path, undecoded)
    keys = _field_keys(lv_type)
    return {
        key: _write(value[name], f.type, [*path, key], undecoded)
        for key, name, f in zip(keys, names, fields, strict=True)
    }


def _write_waveform(
    value: object,
    lv_type: LVType,
    path: list[object],
    undecoded: Undecoded,
    typed_top: bool,
) -> Any:
    parts = measure_data_value_type(lv_type.measure_flavor)
    if parts is None:
        return _write_untyped(value, path, undecoded)
    return _write_cluster(value, parts, path, undecoded, typed_top)


def _write_timestamp(
    value: object,
    lv_type: LVType,
    path: list[object],
    undecoded: Undecoded,
    typed_top: bool,
) -> Any:
    if isinstance(value, hightime.datetime):
        return timestamp_iso(value)
    return _write_untyped(value, path, undecoded)


def _write_complex(
    value: object,
    lv_type: LVType,
    path: list[object],
    undecoded: Undecoded,
    typed_top: bool,
) -> Any:
    return _write_untyped(value, path, undecoded)


def _write_collection(
    value: object,
    lv_type: LVType,
    path: list[object],
    undecoded: Undecoded,
    typed_top: bool,
) -> Any:
    if not isinstance(value, list):
        return _write_untyped(value, path, undecoded)
    if lv_type.underlying_type == "Set":
        return [
            _write(item, lv_type.element_type, [*path, i], undecoded)
            for i, item in enumerate(value)
        ]
    return [
        {
            "key": _write(entry[0], lv_type.element_type, [*path, i, "key"], undecoded),
            "value": _write(
                entry[1], lv_type.value_type, [*path, i, "value"], undecoded
            ),
        }
        for i, entry in enumerate(value)
    ]


def _write_picture(
    value: object,
    lv_type: LVType,
    path: list[object],
    undecoded: Undecoded,
    typed_top: bool,
) -> Any:
    if value == EMPTY_PICTURE_TEXT:
        return []
    return _write_untyped(value, path, undecoded)


def _write_class(
    value: object,
    lv_type: LVType,
    path: list[object],
    undecoded: Undecoded,
    typed_top: bool,
) -> Any:
    return value if isinstance(value, str) else _write_untyped(value, path, undecoded)


def _write_variant_kind(
    value: object,
    lv_type: LVType,
    path: list[object],
    undecoded: Undecoded,
    typed_top: bool,
) -> Any:
    return _write_untyped(value, path, undecoded)


_WRITERS = {
    ValueKind.CLASS_OBJECT: _write_class,
    ValueKind.PICTURE: _write_picture,
    ValueKind.VARIANT: _write_variant_kind,
    ValueKind.TIMESTAMP: _write_timestamp,
    ValueKind.WAVEFORM: _write_waveform,
    ValueKind.ERROR: _write_cluster,
    ValueKind.CLUSTER: _write_cluster,
    ValueKind.ARRAY: _write_array,
    ValueKind.SET: _write_collection,
    ValueKind.MAP: _write_collection,
    ValueKind.FIXED_POINT: lambda v, t, p, u, top: _write_untyped(v, p, u),
    ValueKind.COMPLEX: _write_complex,
    ValueKind.ENUM: _write_leaf,
    ValueKind.SCALAR: _write_leaf,
}


# ------------------------------------------------------------------ reading


class _Undecoded:
    """Marks the place a JSON document holds an undecoded part."""

    def __init__(self, reason: str) -> None:
        self.reason = reason


def decode_typed(
    shown: Any,
    lv_type: LVType | None,
    undecoded: Undecoded,
    *,
    typed_top: bool = False,
) -> StructuredValue:
    """The value ``encode_typed`` wrote."""
    for entry in undecoded:
        shown = _mark(shown, entry["path"], _Undecoded(entry["reason"]))
    return _read(shown, lv_type, typed_top)  # type: ignore[no-any-return]


def _mark(shown: Any, path: list[object], marker: _Undecoded) -> Any:
    if not path:
        return marker
    if isinstance(shown, list):
        shown = list(shown)
    elif isinstance(shown, dict):
        shown = dict(shown)
    head = path[0]
    shown[head] = _mark(shown[head], path[1:], marker)
    return shown


def _read(shown: Any, lv_type: LVType | None, typed_top: bool = False) -> Any:
    if isinstance(shown, _Undecoded):
        return UndecodedValue(shown.reason)
    if shown is None:
        if lv_type is not None and holds_handle(lv_type):
            return NULL_REFNUM
        return None
    if lv_type is None:
        return _read_untyped(shown)
    return _READERS[value_kind(lv_type)](shown, lv_type, typed_top)


def _read_untyped(shown: Any) -> Any:
    if isinstance(shown, dict):
        if set(shown) == {"dimension_sizes", "elements"}:
            return EmptyArray(tuple(shown["dimension_sizes"]))
        if set(shown) == {"re", "im"}:
            return ComplexValue(
                repr(float(_number_of(shown["re"]))),
                repr(float(_number_of(shown["im"]))),
            )
        if set(shown) == {"type", "value", "attributes"}:
            return _read_variant(shown)
        return {key: _read(item, None) for key, item in shown.items()}
    if isinstance(shown, list):
        if shown and all(
            isinstance(r, dict) and set(r) == {"opcode", "payload"} for r in shown
        ):
            return PictureData(
                tuple(
                    PictureRecord(r["opcode"], base64.b64decode(r["payload"]))
                    for r in shown
                )
            )
        return [_read(item, None) for item in shown]
    return shown


def _read_variant(shown: dict[str, Any]) -> VariantData:
    from .json_types import lv_type_from_json  # json_types reads values too

    held_type = lv_type_from_json(shown["type"])
    return VariantData(
        held_type,
        _read(shown["value"], held_type),
        tuple((a["name"], _read_variant(a["value"])) for a in shown["attributes"]),
    )


def _read_leaf(shown: Any, lv_type: LVType, typed_top: bool) -> Any:
    underlying = lv_type.underlying_type or ""
    if isinstance(shown, dict) and underlying == "Path":
        return format_path(PathType[shown["kind"].upper()], shown["components"])
    if lv_type.kind in (LVTypeKind.ENUM, LVTypeKind.RING) or lv_type.values:
        return _read_item(shown, lv_type, typed_top)
    if isinstance(shown, bool):
        return shown if typed_top else str(shown)
    if underlying in INTEGER_TYPE_NAMES and isinstance(shown, int):
        return shown if typed_top else str(shown)
    if underlying in REAL_FLOAT_TYPE_NAMES and isinstance(shown, int | float | str):
        number = _number_of(shown)
        if typed_top:
            return float(number)
        return read_number(_float_word(number), underlying)
    if isinstance(shown, dict) and "bytes" in shown:
        return repr(base64.b64decode(shown["bytes"]))
    if isinstance(shown, str) and is_string_value_type(lv_type):
        return shown if typed_top else repr(shown)
    return shown


def _float_word(number: int | float) -> str:
    if isinstance(number, float) and math.isnan(number):
        return "NaN"
    if isinstance(number, float) and math.isinf(number):
        return "Inf" if number > 0 else "-Inf"
    return repr(float(number))


def _read_item(shown: Any, lv_type: LVType, typed_top: bool) -> Any:
    if isinstance(shown, str) and lv_type.values is not None:
        number = lv_type.values[shown].value
    else:
        number = shown
    if not isinstance(number, int):
        return shown
    return number if typed_top else str(number)


def _read_array(shown: Any, lv_type: LVType, typed_top: bool) -> Any:
    if isinstance(shown, dict):
        return _read_untyped(shown)
    return _read_dimension(shown, lv_type.element_type, lv_type.dimensions or 1)


def _read_dimension(items: list[Any], element: LVType | None, depth: int) -> list[Any]:
    if depth > 1:
        return [
            _read_dimension(item, element, depth - 1)
            if isinstance(item, list)
            else _read(item, None)
            for item in items
        ]
    return [_read(item, element) for item in items]


def _read_cluster(shown: Any, lv_type: LVType, typed_top: bool) -> Any:
    fields = lv_type.fields or []
    names = unique_names(f.name for f in fields)
    keys = _field_keys(lv_type)
    if not isinstance(shown, dict) or set(shown) != set(keys):
        return _read_untyped(shown)
    return {
        name: _read(shown[key], f.type)
        for key, name, f in zip(keys, names, fields, strict=True)
    }


def _read_waveform(shown: Any, lv_type: LVType, typed_top: bool) -> Any:
    parts = measure_data_value_type(lv_type.measure_flavor)
    if parts is None:
        return _read_untyped(shown)
    return _read_cluster(shown, parts, typed_top)


def _read_timestamp(shown: Any, lv_type: LVType, typed_top: bool) -> Any:
    return read_timestamp_iso(shown) if isinstance(shown, str) else shown


def _read_complex(shown: Any, lv_type: LVType, typed_top: bool) -> Any:
    if not isinstance(shown, dict) or set(shown) != {"re", "im"}:
        return _read_untyped(shown)
    component = COMPONENT_TYPE_NAMES[plain_number_name(lv_type.underlying_type or "")]
    return ComplexValue(
        read_number(_float_word(_number_of(shown["re"])), component),
        read_number(_float_word(_number_of(shown["im"])), component),
    )


def _read_collection(shown: Any, lv_type: LVType, typed_top: bool) -> Any:
    if lv_type.underlying_type == "Set":
        return [_read(item, lv_type.element_type) for item in shown]
    return [
        [
            _read(entry["key"], lv_type.element_type),
            _read(entry["value"], lv_type.value_type),
        ]
        for entry in shown
    ]


def _read_picture(shown: Any, lv_type: LVType, typed_top: bool) -> Any:
    if shown == []:
        return EMPTY_PICTURE_TEXT
    return _read_untyped(shown)


def _read_text(shown: Any, lv_type: LVType, typed_top: bool) -> Any:
    return _read_untyped(shown)


_READERS = {
    ValueKind.CLASS_OBJECT: _read_text,
    ValueKind.PICTURE: _read_picture,
    ValueKind.VARIANT: lambda s, t, top: _read_untyped(s),
    ValueKind.TIMESTAMP: _read_timestamp,
    ValueKind.WAVEFORM: _read_waveform,
    ValueKind.ERROR: _read_cluster,
    ValueKind.CLUSTER: _read_cluster,
    ValueKind.ARRAY: _read_array,
    ValueKind.SET: _read_collection,
    ValueKind.MAP: _read_collection,
    ValueKind.FIXED_POINT: _read_text,
    ValueKind.COMPLEX: _read_complex,
    ValueKind.ENUM: _read_leaf,
    ValueKind.SCALAR: _read_leaf,
}


# ------------------------------------------------------------ the field and record

_HELD = Annotated[
    Any,
    GetPydanticSchema(lambda _tp, _handler: core_schema.any_schema()),
    Field(exclude=True),
]
if TYPE_CHECKING:
    ValueField = StructuredValue
    ScalarOrStructuredField = ScalarValue | StructuredValue
else:
    ValueField = ScalarOrStructuredField = _HELD
"""A field that holds a value: its schema accepts the decoded value as it is. The
owner (``TypedValueRecord``) writes and reads it by its type. The second form is
for a value that may also be a typed scalar (a control's saved default)."""


class TypedValueRecord(JsonRecord):
    """A record with a value beside its type. ``value_field`` names the field of the
    value, ``type_field`` that of its type; ``typed_top`` is set where a scalar value
    is a Python Boolean, int or float (a control's saved default)."""

    value_field: ClassVar[str] = "value"
    value_key: ClassVar[str | None] = None
    type_field: ClassVar[str] = "lv_type"
    type_key: ClassVar[str] = "type"
    typed_top: ClassVar[bool] = False

    def _written_extra(
        self, written: dict[str, Any], info: SerializationInfo
    ) -> dict[str, Any]:
        value, undecoded = encode_typed(
            getattr(self, self.value_field),
            getattr(self, self.type_field),
            typed_top=self.typed_top,
        )
        written = {**written, self.value_key or self.value_field: value}
        if undecoded:
            written[_UNDECODED] = undecoded
        return written

    @classmethod
    def _shape_schema(cls, written: dict[str, Any]) -> None:
        from .json_schema import (  # json_schema reads the type words
            UNDECODED_LIST,
            VALUE_REF,
            value_conditions,
        )

        super()._shape_schema(written)
        key = cls.value_key or cls.value_field
        written["properties"][key] = VALUE_REF
        written["properties"][_UNDECODED] = UNDECODED_LIST
        written["required"].append(key)
        written["allOf"] = value_conditions(key, cls.type_key)

    @model_validator(mode="before")
    @classmethod
    def _read_typed_value(cls, data: Any) -> Any:
        key = cls.value_key or cls.value_field
        if not isinstance(data, dict) or key not in data:
            return data
        from .json_types import lv_type_from_json  # json_types reads values too

        read = {k: v for k, v in data.items() if k != _UNDECODED}
        read[key] = decode_typed(
            data[key],
            lv_type_from_json(data.get(cls.type_key)),
            data.get(_UNDECODED, []),
            typed_top=cls.typed_top,
        )
        return read


def saved_tag_to_json(tag: SavedTag) -> dict[str, Any]:
    """A tag a VI saves: its ``name`` and its ``value`` as a Variant (``null`` for a
    value lvkit does not decode, which ``undecoded`` then explains with an entry of
    the empty path); the parts of the Variant not decoded follow in ``undecoded``."""
    parts: Undecoded = []
    held = None if tag.value is None else _write_variant(tag.value, [], parts)
    shown: dict[str, Any] = {"name": tag.name, "value": held}
    unread = parts
    if tag.undecoded is not None:
        unread = [{"path": [], "reason": tag.undecoded}, *parts]
    if unread:
        shown[_UNDECODED] = unread
    return shown


def saved_tag_from_json(shown: Any) -> SavedTag:
    if isinstance(shown, SavedTag):
        return shown
    held = shown["value"]
    reason = None
    for entry in shown.get(_UNDECODED, []):
        if entry["path"] == []:
            reason = entry["reason"]
        else:
            held = _mark(held, entry["path"], _Undecoded(entry["reason"]))
    return SavedTag(
        shown["name"], None if held is None else _read_variant(held), reason
    )


SavedTagJson = Annotated[
    SavedTag,
    PlainSerializer(saved_tag_to_json),
    PlainValidator(saved_tag_from_json),
    WithJsonSchema({"x-lvkit-definition": "SavedTag"}),
]
"""A ``SavedTag`` field written as its JSON object."""
