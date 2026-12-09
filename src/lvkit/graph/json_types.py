"""A type as a JSON object, and back: the one place ``LVType`` meets JSON.

``kind`` is the type's word, the word lvnet writes for it (``I32``, ``DBL``,
``Boolean``, ``String``, ``Array``, ``Cluster``, ``Enum``, ``QueueRefnum``, ...; the
tables are ``lvnet_type_write``'s and ``refnum_kinds``'). A type writes only the keys
its kind uses, and a type nested in another is written in place: an array's
``element``, a cluster's ``fields``, a reference's ``element``, a Map's ``key`` and
``value``.

``LVTypeJson`` is the annotation a model field carries; pydantic calls the two
functions when it writes and reads the field.
"""

from __future__ import annotations

from typing import Annotated, Any

from pydantic import Field, PlainSerializer, PlainValidator, WithJsonSchema

from ..dotnet_types import DotNetType
from ..lv_type_codes import is_unit_number_name, plain_number_name, unit_number_name
from ..measure_flavors import flavor_of, flavor_type_word
from ..models import (
    ClusterField,
    EnumValue,
    EventRegRow,
    FixedPointFormat,
    LVType,
    LVTypeKind,
    PaneSlot,
    TerminalDirection,
    _is_canonical_error_cluster,
)
from ..parser.models import ParsedWiringRule
from ..refnum_kinds import (
    GENERIC_BINARY,
    GENERIC_TYPE_WORD,
    KIND_BY_TYPE_WORD,
    RefnumParts,
    refnum_kind_for,
)
from ..refnum_tag import TAG_TYPE_NAME, RefnumTag
from ..session_class import SessionClass
from .json_schema import TYPE_REF
from .json_values import decode_typed, encode_typed
from .lvnet_tag_text import IO_NAME_WORD
from .lvnet_unknown import UNKNOWN as UNKNOWN_WORD
from .type_words import (
    ARRAY_WORD,
    CLASS_WORD,
    CLUSTER_WORD,
    DIRECTION_WORDS,
    ENUM_REPRESENTATION,
    ENUM_UNDERLYING_BY_REPRESENTATION,
    ENUM_WORD,
    ERROR_WORD,
    FIXED_POINT_WORD,
    FUNCTION_NAME,
    MAP_WORD,
    MEASURE_WORD,
    PANE_WORD,
    RING_WORD,
    SCALAR_WORDS,
    SET_WORD,
    SUB_ARRAY_NAME,
    SUB_ARRAY_WORD,
    UNDERLYING_BY_WORD,
)

KIND = "kind"
_ERROR_FIELDS = (("status", "Boolean"), ("code", "NumInt32"), ("source", "String"))


def lv_type_to_json(lv_type: LVType | None) -> dict[str, Any] | None:
    """``lv_type`` as the object its kind describes; ``None`` for no type."""
    if lv_type is None:
        return None
    if lv_type.unreadable is not None:
        return {
            KIND: UNKNOWN_WORD,
            "undecoded": [{"path": [], "reason": lv_type.unreadable}],
        }
    written: dict[str, Any] = {KIND: _word(lv_type)}
    _write_identity(lv_type, written)
    _write_parts(lv_type, written)
    return written


def _word(lv_type: LVType) -> str:
    kind = lv_type.kind
    underlying = lv_type.underlying_type
    if kind == LVTypeKind.ARRAY:
        return SUB_ARRAY_WORD if underlying == SUB_ARRAY_NAME else ARRAY_WORD
    if kind in (LVTypeKind.ENUM, LVTypeKind.RING):
        return ENUM_WORD if kind == LVTypeKind.ENUM else RING_WORD
    if kind in (LVTypeKind.CLUSTER, LVTypeKind.TYPEDEF_REF):
        return ERROR_WORD if _is_canonical_error_cluster(lv_type) else CLUSTER_WORD
    if kind == LVTypeKind.CLASS:
        return CLASS_WORD
    if underlying is None:
        return UNKNOWN_WORD
    if underlying == "Refnum":
        return _refnum_word(lv_type)
    if underlying == TAG_TYPE_NAME:
        return IO_NAME_WORD
    if underlying == FUNCTION_NAME:
        return PANE_WORD
    if underlying in ("Set", "Map", "Picture"):
        return {"Set": SET_WORD, "Map": MAP_WORD, "Picture": "Picture"}[underlying]
    if underlying == MEASURE_WORD:
        return _measure_word(lv_type)
    if lv_type.fixed_point is not None:
        return FIXED_POINT_WORD
    if is_unit_number_name(underlying):
        return SCALAR_WORDS[plain_number_name(underlying)]
    return SCALAR_WORDS.get(underlying, underlying)


def _refnum_word(lv_type: LVType) -> str:
    if lv_type.ref_type == "UDClassInst" or lv_type.classname:
        return CLASS_WORD
    kind = refnum_kind_for(lv_type.ref_type)
    return GENERIC_TYPE_WORD if kind is None else kind.type_word


def _measure_word(lv_type: LVType) -> str:
    if lv_type.measure_flavor is None:
        return MEASURE_WORD
    try:
        return flavor_type_word(lv_type.measure_flavor)[0]
    except KeyError:
        return MEASURE_WORD


def _write_identity(lv_type: LVType, written: dict[str, Any]) -> None:
    """The typedef or class file a type is, by the path its file stores."""
    if lv_type.typedef_name:
        written["typedef"] = _named(lv_type.typedef_name, lv_type.typedef_path)
    if lv_type.classname:
        written["class"] = _named(lv_type.classname, lv_type.typedef_path)


def _named(name: str, path: str | None) -> dict[str, Any]:
    return {"name": name} if path is None else {"name": name, "path": path}


def _write_parts(lv_type: LVType, written: dict[str, Any]) -> None:
    underlying = lv_type.underlying_type
    kind = lv_type.kind
    if kind == LVTypeKind.ARRAY:
        _write_array(lv_type, written)
    elif kind in (LVTypeKind.ENUM, LVTypeKind.RING):
        _write_items(lv_type, written)
    elif kind in (LVTypeKind.CLUSTER, LVTypeKind.TYPEDEF_REF):
        if lv_type.fields is not None and written[KIND] == CLUSTER_WORD:
            written["fields"] = [_field_to_json(f) for f in lv_type.fields]
    elif underlying == "Refnum":
        _write_refnum(lv_type, written)
    elif underlying == TAG_TYPE_NAME:
        _put(written, "tag_code", lv_type.tag_code)
        _put(written, "ident", lv_type.tag_ident)
    elif underlying == FUNCTION_NAME:
        _write_pane(lv_type, written)
    elif underlying == "Set":
        written["element"] = lv_type_to_json(lv_type.element_type)
    elif underlying == "Map":
        written["key"] = lv_type_to_json(lv_type.element_type)
        written["value"] = lv_type_to_json(lv_type.value_type)
    elif underlying == MEASURE_WORD:
        _write_measure(lv_type, written)
    elif lv_type.fixed_point is not None:
        fixed = lv_type.fixed_point
        written["signed"] = fixed.signed
        written["word_length"] = fixed.word_bits
        written["integer_word_length"] = fixed.integer_bits
    elif underlying is not None and is_unit_number_name(underlying):
        written["unit"] = [
            {"base_unit": base, "power": power} for base, power in lv_type.unit or ()
        ]
    if lv_type.dotnet_type is not None and underlying != "Refnum":
        written["dotnet_type"] = lv_type.dotnet_type.qualified


def _put(written: dict[str, Any], key: str, value: object) -> None:
    if value is not None:
        written[key] = value


def _write_array(lv_type: LVType, written: dict[str, Any]) -> None:
    written["element"] = lv_type_to_json(lv_type.element_type)
    written["dimensions"] = lv_type.dimensions
    if lv_type.dimension_sizes is not None:
        written["dimension_sizes"] = list(lv_type.dimension_sizes)
    if lv_type.element_default is not None:
        value, undecoded = encode_typed(lv_type.element_default, lv_type.element_type)
        written["element_default"] = value
        if undecoded:
            written["undecoded"] = undecoded


def _field_to_json(field: ClusterField) -> dict[str, Any]:
    shown: dict[str, Any] = {"name": field.name, "type": lv_type_to_json(field.type)}
    if not field.labelled:
        shown["labelled"] = False
    return shown


def _write_items(lv_type: LVType, written: dict[str, Any]) -> None:
    underlying = lv_type.underlying_type
    if underlying is not None:
        words = (
            ENUM_REPRESENTATION if lv_type.kind == LVTypeKind.ENUM else SCALAR_WORDS
        )
        written["representation"] = words.get(underlying, underlying)
    if lv_type.values is not None:
        written["items"] = [_item_to_json(n, v) for n, v in lv_type.values.items()]


def _item_to_json(name: str, item: EnumValue) -> dict[str, Any]:
    shown: dict[str, Any] = {"name": name, "value": item.value}
    if item.description is not None:
        shown["description"] = item.description
    if item.disabled:
        shown["disabled"] = True
    return shown


def _write_refnum(lv_type: LVType, written: dict[str, Any]) -> None:
    kind = refnum_kind_for(lv_type.ref_type)
    if kind is None and lv_type.ref_type not in (None, GENERIC_BINARY, "UDClassInst"):
        written["stored_kind"] = lv_type.ref_type
    _put(written, "server_class", lv_type.server_class)
    _put(written, "class_id", lv_type.class_id)
    _put(written, "event_name", lv_type.user_event_name)
    _put(written, "ref_ident", lv_type.ref_ident)
    _put(written, "ref_type_name", lv_type.ref_type_name)
    if lv_type.element_type is not None:
        written["element"] = lv_type_to_json(lv_type.element_type)
    if lv_type.event_rows is not None:
        written["rows"] = [_row_to_json(r) for r in lv_type.event_rows]
    if lv_type.dotnet_type is not None:
        written["dotnet_type"] = lv_type.dotnet_type.qualified
    if lv_type.refnum_tag is not None:
        written["tag"] = _tag_to_json(lv_type.refnum_tag)
    if kind is not None and kind.parts == RefnumParts.EVENT_ROWS:
        written.setdefault("rows", [])


def _row_to_json(row: EventRegRow) -> dict[str, Any]:
    return {
        "name": row.name,
        "event": row.event_type,
        "type": lv_type_to_json(row.type),
    }


def _tag_to_json(tag: RefnumTag) -> dict[str, Any]:
    shown: dict[str, Any] = {}
    for key, value in (
        ("tag_code", tag.tag_code),
        ("dll_name", tag.dll_name),
        ("dll_path", tag.dll_path),
    ):
        _put(shown, key, value)
    if tag.session_class is not None:
        shown["session"] = {
            "type_class": tag.session_class.type_class,
            "display_filter": tag.session_class.display_filter,
            "class_string": tag.session_class.class_string,
            "sub_type_class": tag.session_class.sub_type_class,
            "is_rt_context": tag.session_class.is_rt_context,
            "project_filter": tag.session_class.project_filter,
            "device": tag.session_class.device,
            "other": [list(pair) for pair in tag.session_class.other],
        }
    return shown


def _write_pane(lv_type: LVType, written: dict[str, Any]) -> None:
    _put(written, "pattern", lv_type.pane_pattern)
    if lv_type.pane is not None:
        written["slots"] = [_slot_to_json(s) for s in lv_type.pane]


def _slot_to_json(slot: PaneSlot) -> dict[str, Any]:
    return {
        "index": slot.index,
        "direction": DIRECTION_WORDS[
            TerminalDirection.OUTPUT if slot.is_output else TerminalDirection.INPUT
        ],
        "name": slot.name,
        "type": lv_type_to_json(slot.type),
        "dynamic_dispatch": slot.dynamic_dispatch,
        "follows": list(slot.follows),
        "wiring_rule": wiring_rule_name(slot.wiring_rule),
    }


def _write_measure(lv_type: LVType, written: dict[str, Any]) -> None:
    flavor = lv_type.measure_flavor
    if flavor is None:
        return
    try:
        _, sample = flavor_type_word(flavor)
    except KeyError:
        written["flavor"] = flavor
        return
    if sample is not None:
        written["element"] = {KIND: SCALAR_WORDS[sample]}


# ---------------------------------------------------------------- reading


def lv_type_from_json(shown: dict[str, Any] | None) -> LVType | None:
    """The type ``lv_type_to_json`` wrote."""
    if shown is None:
        return None
    word = shown[KIND]
    if word == UNKNOWN_WORD:
        made = LVType(
            kind=LVTypeKind.PRIMITIVE, unreadable=shown["undecoded"][0]["reason"]
        )
    else:
        made = _read_word(word, shown)
    typedef = shown.get("typedef")
    if typedef is not None:
        made.typedef_name = typedef["name"]
        made.typedef_path = typedef.get("path")
    named_class = shown.get("class")
    if named_class is not None:
        made.classname = named_class["name"]
        made.typedef_path = named_class.get("path")
    return made


def _read_word(word: str, shown: dict[str, Any]) -> LVType:
    if word in (ARRAY_WORD, SUB_ARRAY_WORD):
        return _read_array(word, shown)
    if word == CLUSTER_WORD:
        fields = shown.get("fields")
        return LVType(
            kind=LVTypeKind.CLUSTER,
            underlying_type="Cluster",
            fields=None if fields is None else [_field_from_json(f) for f in fields],
        )
    if word == ERROR_WORD:
        return LVType(
            kind=LVTypeKind.CLUSTER,
            underlying_type="Cluster",
            fields=[
                ClusterField(name, LVType(LVTypeKind.PRIMITIVE, underlying))
                for name, underlying in _ERROR_FIELDS
            ],
        )
    if word in (ENUM_WORD, RING_WORD):
        return _read_items(word, shown)
    if word == CLASS_WORD:
        return LVType(
            kind=LVTypeKind.PRIMITIVE, underlying_type="Refnum", ref_type="UDClassInst"
        )
    if word == PANE_WORD:
        return _read_pane(shown)
    if word == SET_WORD:
        return LVType(
            LVTypeKind.PRIMITIVE,
            "Set",
            element_type=lv_type_from_json(shown["element"]),
        )
    if word == MAP_WORD:
        return LVType(
            LVTypeKind.PRIMITIVE,
            "Map",
            element_type=lv_type_from_json(shown["key"]),
            value_type=lv_type_from_json(shown["value"]),
        )
    if word == IO_NAME_WORD:
        return LVType(
            LVTypeKind.PRIMITIVE,
            TAG_TYPE_NAME,
            tag_code=shown.get("tag_code"),
            tag_ident=shown.get("ident"),
        )
    if word == FIXED_POINT_WORD:
        return LVType(
            LVTypeKind.PRIMITIVE,
            "FixedPoint",
            fixed_point=FixedPointFormat(
                shown["signed"], shown["word_length"], shown["integer_word_length"]
            ),
        )
    if word == GENERIC_TYPE_WORD or word in KIND_BY_TYPE_WORD:
        return _read_refnum(word, shown)
    if word in UNDERLYING_BY_WORD:
        return _read_scalar(word, shown)
    return _read_measure(word, shown)


def wiring_rule_name(rule: int) -> str:
    """A pane slot's wiring rule in a word (``dynamic-dispatch``)."""
    return ParsedWiringRule(rule).name.lower().replace("_", "-")


def wiring_rule_number(word: str) -> int:
    return int(ParsedWiringRule[word.upper().replace("-", "_")])


def _read_scalar(word: str, shown: dict[str, Any]) -> LVType:
    underlying = UNDERLYING_BY_WORD[word]
    unit = shown.get("unit")
    if unit is not None:
        unit_name = unit_number_name(underlying)
        assert unit_name is not None
        return LVType(
            LVTypeKind.PRIMITIVE,
            unit_name,
            unit=tuple((u["base_unit"], u["power"]) for u in unit),
        )
    made = LVType(LVTypeKind.PRIMITIVE, underlying)
    if "dotnet_type" in shown:
        made.dotnet_type = DotNetType.from_qualified(shown["dotnet_type"])
    return made


def _read_measure(word: str, shown: dict[str, Any]) -> LVType:
    if word == MEASURE_WORD:
        return LVType(LVTypeKind.PRIMITIVE, MEASURE_WORD, measure_flavor=None)
    sample = shown.get("element")
    flavor = shown.get("flavor") or flavor_of(
        word, None if sample is None else UNDERLYING_BY_WORD[sample[KIND]]
    )
    if flavor is None:
        raise ValueError(f"not a type word: {word!r}")
    return LVType(LVTypeKind.PRIMITIVE, MEASURE_WORD, measure_flavor=flavor)


def _read_array(word: str, shown: dict[str, Any]) -> LVType:
    element = lv_type_from_json(shown["element"])
    made = LVType(
        kind=LVTypeKind.ARRAY,
        underlying_type=SUB_ARRAY_NAME if word == SUB_ARRAY_WORD else "Array",
        element_type=element,
        dimensions=shown["dimensions"],
    )
    sizes = shown.get("dimension_sizes")
    if sizes is not None:
        made.dimension_sizes = tuple(sizes)
    if "element_default" in shown:
        made.element_default = decode_typed(
            shown["element_default"], element, shown.get("undecoded", [])
        )
    return made


def _field_from_json(shown: dict[str, Any]) -> ClusterField:
    return ClusterField(
        shown["name"], lv_type_from_json(shown["type"]), shown.get("labelled", True)
    )


def _read_items(word: str, shown: dict[str, Any]) -> LVType:
    is_enum = word == ENUM_WORD
    representation = shown.get("representation")
    underlying: str | None = None
    if representation is not None:
        table = ENUM_UNDERLYING_BY_REPRESENTATION if is_enum else UNDERLYING_BY_WORD
        underlying = table.get(representation, representation)
    items = shown.get("items")
    values = (
        None
        if items is None
        else {
            i["name"]: EnumValue(
                i["value"], i.get("description"), i.get("disabled", False)
            )
            for i in items
        }
    )
    return LVType(
        kind=LVTypeKind.ENUM if is_enum else LVTypeKind.RING,
        underlying_type=underlying,
        values=values,
    )


def _read_refnum(word: str, shown: dict[str, Any]) -> LVType:
    kind = KIND_BY_TYPE_WORD.get(word)
    made = LVType(
        kind=LVTypeKind.PRIMITIVE,
        underlying_type="Refnum",
        ref_type=shown.get(
            "stored_kind", GENERIC_BINARY if kind is None else kind.binary
        ),
        server_class=shown.get("server_class"),
        class_id=shown.get("class_id"),
        user_event_name=shown.get("event_name"),
        ref_ident=shown.get("ref_ident"),
        ref_type_name=shown.get("ref_type_name"),
    )
    if "element" in shown:
        made.element_type = lv_type_from_json(shown["element"])
    if "rows" in shown:
        made.event_rows = tuple(_row_from_json(r) for r in shown["rows"])
    if "dotnet_type" in shown:
        made.dotnet_type = DotNetType.from_qualified(shown["dotnet_type"])
    if "tag" in shown:
        made.refnum_tag = _tag_from_json(shown["tag"])
    return made


def _row_from_json(shown: dict[str, Any]) -> EventRegRow:
    return EventRegRow(shown["name"], shown["event"], lv_type_from_json(shown["type"]))


def _tag_from_json(shown: dict[str, Any]) -> RefnumTag:
    session = shown.get("session")
    return RefnumTag(
        tag_code=shown.get("tag_code"),
        dll_name=shown.get("dll_name"),
        dll_path=shown.get("dll_path"),
        session_class=(
            None
            if session is None
            else SessionClass(
                session["type_class"],
                session["display_filter"],
                session["class_string"],
                session["sub_type_class"],
                session["is_rt_context"],
                session["project_filter"],
                session["device"],
                tuple((a, b) for a, b in session["other"]),
            )
        ),
    )


def _read_pane(shown: dict[str, Any]) -> LVType:
    slots = shown.get("slots")
    return LVType(
        kind=LVTypeKind.PRIMITIVE,
        underlying_type=FUNCTION_NAME,
        pane_pattern=shown.get("pattern"),
        pane=(
            None
            if slots is None
            else tuple(
                PaneSlot(
                    index=s["index"],
                    is_output=(
                        s["direction"] == DIRECTION_WORDS[TerminalDirection.OUTPUT]
                    ),
                    type=lv_type_from_json(s["type"]),  # type: ignore[arg-type]
                    name=s["name"],
                    dynamic_dispatch=s["dynamic_dispatch"],
                    follows=tuple(s["follows"]),
                    wiring_rule=wiring_rule_number(s["wiring_rule"]),
                )
                for s in slots
            )
        ),
    )


LVTypeJson = Annotated[
    LVType,
    PlainSerializer(lv_type_to_json, return_type=dict[str, Any] | None),
    PlainValidator(lv_type_from_json),
    WithJsonSchema(TYPE_REF),
]
"""An ``LVType`` field written as its type object."""

TypeField = Annotated[LVTypeJson | None, Field(alias="type")]
"""A field that holds a terminal's or value's type, written under the key ``type``."""
