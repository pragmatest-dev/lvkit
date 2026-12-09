"""The JSON Schema of what the netlist and a typedef write.

``vi_schema()`` is the schema of ``describe --format json`` for a VI (the MCP
``read_vi``) and ``ctl_schema()`` that of a ``.ctl`` (``read_ctl``); both are draft
2020-12 and describe the form pydantic writes (``mode="serialization"``). The two
things pydantic cannot derive are written here from the same word tables the writer
uses: a type object (``Type``: its ``kind`` and the keys each kind uses) and the
value a type holds (``Value``, and the JSON type each kind of type allows, which a
record that holds a value beside its type states with ``value_conditions``).
Descriptions come from ``json_descriptions``, in LabVIEW's words.
"""

from __future__ import annotations

from typing import Any

from pydantic import TypeAdapter
from pydantic.json_schema import GenerateJsonSchema, JsonSchemaMode, JsonSchemaValue

from ..lv_type_codes import (
    BOOLEAN_TYPE_NAMES,
    COMPLEX_TYPE_NAMES,
    INTEGER_TYPE_NAMES,
    REAL_FLOAT_TYPE_NAMES,
    STRING_TYPE_NAMES,
)
from ..measure_flavors import VALID_FLAVORS, flavor_type_word
from ..models import TIMESTAMP_FLAVOR
from ..refnum_kinds import GENERIC_TYPE_WORD, KIND_BY_TYPE_WORD
from .json_descriptions import (
    COMMON_DESCRIPTIONS,
    DESCRIPTIONS,
    PROPERTY_DESCRIPTIONS,
)
from .lvnet_tag_text import IO_NAME_WORD
from .lvnet_unknown import UNKNOWN as UNKNOWN_WORD
from .type_words import (
    ARRAY_WORD,
    CLASS_WORD,
    CLUSTER_WORD,
    DIRECTION_WORDS,
    ENUM_REPRESENTATION,
    ENUM_WORD,
    ERROR_WORD,
    FIXED_POINT_WORD,
    MAP_WORD,
    MEASURE_WORD,
    PANE_WORD,
    RING_WORD,
    SCALAR_WORDS,
    SET_WORD,
    SUB_ARRAY_WORD,
)

SCHEMA_DIALECT = "https://json-schema.org/draft/2020-12/schema"
_DEFS = "#/$defs/"
PLACEHOLDER = "x-lvkit-definition"
TYPE_REF = {PLACEHOLDER: "Type"}
VALUE_REF = {PLACEHOLDER: "Value"}
_NULL = {"type": "null"}
_NUMBER_WORDS = ["NaN", "Infinity", "-Infinity"]


def _words(names: frozenset[str]) -> list[str]:
    return sorted({word for name, word in SCALAR_WORDS.items() if name in names})


def type_words() -> list[str]:
    """Every word a type's ``kind`` can be, from the tables the writer uses."""
    words = set(SCALAR_WORDS.values()) | set(KIND_BY_TYPE_WORD)
    words |= set(ENUM_REPRESENTATION.values())
    words |= {
        ARRAY_WORD,
        SUB_ARRAY_WORD,
        CLASS_WORD,
        CLUSTER_WORD,
        ENUM_WORD,
        ERROR_WORD,
        FIXED_POINT_WORD,
        GENERIC_TYPE_WORD,
        IO_NAME_WORD,
        MAP_WORD,
        MEASURE_WORD,
        PANE_WORD,
        RING_WORD,
        SET_WORD,
        UNKNOWN_WORD,
    }
    words |= {flavor_type_word(f)[0] for f in VALID_FLAVORS}
    return sorted(words)


def _object(
    properties: dict[str, Any], required: list[str] | None = None
) -> dict[str, Any]:
    return {
        "type": "object",
        "properties": properties,
        "required": required or [],
        "additionalProperties": False,
    }


def _array(items: dict[str, Any]) -> dict[str, Any]:
    return {"type": "array", "items": items}


def _nullable(schema: dict[str, Any]) -> dict[str, Any]:
    return {"anyOf": [schema, _NULL]}


_INT = {"type": "integer"}
_STR = {"type": "string"}
_BOOL = {"type": "boolean"}
UNDECODED_LIST = _array(
    _object(
        {"path": _array({"type": ["integer", "string"]}), "reason": {"type": "string"}},
        ["path", "reason"],
    )
)
_NAMED = _object({"name": _STR, "path": _STR}, ["name"])


def type_schema() -> dict[str, Any]:
    """The ``Type`` definition: one object whose ``kind`` is the type's word."""
    session = _object(
        {
            "type_class": _nullable(_STR),
            "display_filter": _nullable(_INT),
            "class_string": _nullable(_STR),
            "sub_type_class": _nullable(_STR),
            "is_rt_context": _nullable(_INT),
            "project_filter": _nullable(_INT),
            "device": _nullable(_STR),
            "other": _array(_array(_STR)),
        },
        [
            "type_class",
            "display_filter",
            "class_string",
            "sub_type_class",
            "is_rt_context",
            "project_filter",
            "device",
            "other",
        ],
    )
    tag = _object(
        {
            "tag_code": _INT,
            "dll_name": _STR,
            "dll_path": _STR,
            "session": session,
        }
    )
    slot = _object(
        {
            "index": _INT,
            "direction": {"enum": sorted(DIRECTION_WORDS.values())},
            "name": _nullable(_STR),
            "type": TYPE_REF,
            "dynamic_dispatch": _BOOL,
            "follows": _array(_INT),
            "wiring_rule": {
                "enum": [
                    "invalid",
                    "required",
                    "recommended",
                    "optional",
                    "dynamic-dispatch",
                ]
            },
        },
        [
            "index",
            "direction",
            "name",
            "type",
            "dynamic_dispatch",
            "follows",
            "wiring_rule",
        ],
    )
    properties: dict[str, Any] = {
        "kind": {"enum": type_words()},
        "typedef": _NAMED,
        "class": _NAMED,
        "element": TYPE_REF,
        "key": TYPE_REF,
        "value": TYPE_REF,
        "dimensions": _INT,
        "dimension_sizes": _array({"anyOf": [_INT, _NULL]}),
        "element_default": VALUE_REF,
        "undecoded": UNDECODED_LIST,
        "fields": _array(
            _object(
                {"name": _STR, "type": TYPE_REF, "labelled": _BOOL},
                ["name", "type"],
            )
        ),
        "representation": {
            "enum": sorted(
                set(SCALAR_WORDS.values()) | set(ENUM_REPRESENTATION.values())
            )
        },
        "items": _array(
            _object(
                {
                    "name": _STR,
                    "value": _INT,
                    "description": _STR,
                    "disabled": {"const": True},
                },
                ["name", "value"],
            )
        ),
        "tag_code": _INT,
        "ident": _STR,
        "stored_kind": _STR,
        "server_class": _STR,
        "class_id": _INT,
        "event_name": _STR,
        "ref_ident": _STR,
        "ref_type_name": _STR,
        "rows": _array(
            _object(
                {
                    "name": _nullable(_STR),
                    "event": _nullable(_INT),
                    "type": _nullable(TYPE_REF),
                },
                ["name", "event", "type"],
            )
        ),
        "dotnet_type": _STR,
        "tag": tag,
        "pattern": _INT,
        "slots": _array(slot),
        "flavor": _STR,
        "signed": _BOOL,
        "word_length": _INT,
        "integer_word_length": _INT,
        "unit": _array(
            _object({"base_unit": _STR, "power": _INT}, ["base_unit", "power"])
        ),
    }
    return {
        **_object(properties, ["kind"]),
        "allOf": [
            _requires([ARRAY_WORD, SUB_ARRAY_WORD], ["element", "dimensions"]),
            _requires([SET_WORD], ["element"]),
            _requires([MAP_WORD], ["key", "value"]),
            _requires([UNKNOWN_WORD], ["undecoded"]),
        ],
    }


def _requires(words: list[str], keys: list[str]) -> dict[str, Any]:
    return {
        "if": {"properties": {"kind": {"enum": words}}, "required": ["kind"]},
        "then": {"required": keys},
    }


def variant_schema() -> dict[str, Any]:
    """The ``Variant`` definition: the type and value it holds, and its attributes
    (each a name and another Variant)."""
    return _object(
        {
            "type": _nullable(TYPE_REF),
            "value": VALUE_REF,
            "attributes": _array(
                _object(
                    {"name": _STR, "value": {PLACEHOLDER: "Variant"}},
                    ["name", "value"],
                )
            ),
        },
        ["type", "value", "attributes"],
    )


def saved_tag_schema() -> dict[str, Any]:
    """The ``SavedTag`` definition: a tag a VI saves with its file."""
    return _object(
        {
            "name": _STR,
            "value": _nullable({PLACEHOLDER: "Variant"}),
            "undecoded": UNDECODED_LIST,
        },
        ["name", "value"],
    )


def value_schema() -> dict[str, Any]:
    """The ``Value`` definition: any JSON value. A record that holds a value beside
    its type narrows it by the type (``value_conditions``)."""
    return {
        "anyOf": [
            _NULL,
            _BOOL,
            {"type": "number"},
            _STR,
            _array(VALUE_REF),
            {"type": "object", "additionalProperties": VALUE_REF},
        ]
    }


def value_conditions(value_key: str, type_key: str = "type") -> list[dict[str, Any]]:
    """The JSON type ``value_key`` has for each family of its ``type_key``'s kind:
    a Boolean ``true``, an integer an integer, a float a number or the words
    ``NaN`` / ``Infinity`` / ``-Infinity``, a String its text (or ``{bytes}``), an
    enum the name of its item, an array a list, a cluster an object."""
    timestamp = flavor_type_word(TIMESTAMP_FLAVOR)[0]
    families: list[tuple[list[str], dict[str, Any]]] = [
        (_words(BOOLEAN_TYPE_NAMES), {"type": ["boolean", "null"]}),
        (_words(INTEGER_TYPE_NAMES), {"type": ["integer", "null"]}),
        (
            _words(REAL_FLOAT_TYPE_NAMES),
            {"anyOf": [{"type": "number"}, {"enum": _NUMBER_WORDS}, _NULL]},
        ),
        (
            _words(COMPLEX_TYPE_NAMES),
            {"anyOf": [_complex(), _NULL]},
        ),
        (
            _words(STRING_TYPE_NAMES),
            {"anyOf": [_STR, _object({"bytes": _STR}, ["bytes"]), _NULL]},
        ),
        ([timestamp], {"anyOf": [_STR, _NULL]}),
        ([ENUM_WORD], {"anyOf": [_STR, _INT, _NULL]}),
        ([RING_WORD], {"anyOf": [_INT, _NULL]}),
        (
            [ARRAY_WORD],
            {
                "anyOf": [
                    _array(VALUE_REF),
                    _object(
                        {
                            "dimension_sizes": _array(_INT),
                            "elements": {"type": "array", "maxItems": 0},
                        },
                        ["dimension_sizes", "elements"],
                    ),
                    _NULL,
                ]
            },
        ),
        (
            [CLUSTER_WORD, ERROR_WORD],
            {"anyOf": [{"type": "object", "additionalProperties": VALUE_REF}, _NULL]},
        ),
    ]
    return [
        {
            "if": {
                "properties": {
                    type_key: {
                        "properties": {"kind": {"enum": words}},
                        "required": ["kind"],
                    }
                },
                "required": [type_key],
            },
            "then": {"properties": {value_key: narrowed}},
        }
        for words, narrowed in families
    ]


def _complex() -> dict[str, Any]:
    number = {"anyOf": [{"type": "number"}, {"enum": _NUMBER_WORDS}]}
    return _object({"re": number, "im": number}, ["re", "im"])


# A definition's name in the schema, where it is not its class's name: LabVIEW's
# word for the thing.
PUBLIC_NAMES = {
    "GammaMerge": "CaseOutputTunnel",
    "GammaCase": "CaseOutputSource",
    "MuMerge": "ShiftRegister",
    "EtaMerge": "LoopOutputTunnel",
    "FrameOutputDrive": "FrameOutputTunnel",
    "SequenceLocalDrive": "SequenceLocal",
    "NetlistScope": "Structure",
    "NetlistInstance": "Node",
    "NetlistFrame": "Frame",
    "NetlistConstant": "Constant",
    "NetlistFeedback": "FeedbackNode",
    "NetlistComponent": "Component",
    "NetlistDependency": "Dependency",
    "NetlistEvent": "Event",
    "NetlistBoundaryInput": "Control",
    "BoundaryOutput": "Indicator",
    "NetlistOutput": "NodeOutput",
    "NetlistTerminalBinding": "NodeInput",
    "NetlistIndicatorDrive": "IndicatorWrite",
    "NetlistControlRead": "ControlRead",
    "NetlistPropertyAccess": "PropertyAccess",
    "ScopeTerminal": "StructureBorder",
    "NetlistInstanceKind": "NodeKind",
    "ScopeTerminalSide": "StructureBorderSide",
    "ConstantRef": "ConstantSource",
    "ControlRef": "ControlSource",
    "FeedbackRef": "FeedbackSource",
    "UnresolvedRef": "UnresolvedSource",
    "NodeTerminal": "NodeTerminalSource",
    "StructureTerminal": "StructureTerminalSource",
}


def _renamed(node: Any) -> Any:
    """``node`` with each definition named as ``PUBLIC_NAMES`` says."""
    if isinstance(node, dict):
        shown = {}
        for key, value in node.items():
            if key == "$ref":
                name = value.rsplit("/", 1)[-1]
                shown[key] = f"{_DEFS}{PUBLIC_NAMES.get(name, name)}"
            elif key == "$defs":
                shown[key] = {
                    PUBLIC_NAMES.get(n, n): _renamed(d) for n, d in value.items()
                }
            else:
                shown[key] = _renamed(value)
        return shown
    if isinstance(node, list):
        return [_renamed(v) for v in node]
    return node


class LvkitSchema(GenerateJsonSchema):
    """The generator for the two documents: it adds ``Type`` and ``Value``, writes
    each definition's description from ``json_descriptions``, and drops the class
    docstrings pydantic would otherwise use."""

    def generate(
        self, schema: Any, mode: JsonSchemaMode = "validation"
    ) -> JsonSchemaValue:
        document = super().generate(schema, mode=mode)
        defs = document.setdefault("$defs", {})
        builders = {
            "Type": type_schema,
            "Value": value_schema,
            "Variant": variant_schema,
            "SavedTag": saved_tag_schema,
        }
        wanted = _placeholders(document)
        while wanted - set(defs):
            for name in sorted(wanted - set(defs)):
                defs[name] = builders[name]()
            wanted = _placeholders(document)
        for definition in defs.values():
            definition.pop("description", None)
            definition.pop("title", None)
            for shown in definition.get("properties", {}).values():
                shown.pop("title", None)
                shown.pop("description", None)
        document = _renamed(_resolved(document))
        for name, definition in document["$defs"].items():
            definition["description"] = DESCRIPTIONS[name]
            for key, shown in definition.get("properties", {}).items():
                text = PROPERTY_DESCRIPTIONS.get(
                    f"{name}.{key}", COMMON_DESCRIPTIONS.get(key)
                )
                if text is not None:
                    shown["description"] = text
        document.pop("title", None)
        document["$defs"] = dict(sorted(document["$defs"].items()))
        return dict(sorted(document.items()))


def _placeholders(node: Any) -> set[str]:
    """The definitions ``node`` names by placeholder."""
    if isinstance(node, dict):
        found = {node[PLACEHOLDER]} if PLACEHOLDER in node else set()
        for v in node.values():
            found |= _placeholders(v)
        return found
    if isinstance(node, list):
        return set().union(*(_placeholders(v) for v in node)) if node else set()
    return set()


def _resolved(node: Any) -> Any:
    """``node`` with each placeholder for a definition written as the ``$ref`` to
    it (pydantic cannot know a definition it did not generate)."""
    if isinstance(node, dict):
        if PLACEHOLDER in node:
            return {"$ref": f"{_DEFS}{node[PLACEHOLDER]}"}
        return {k: _resolved(v) for k, v in node.items()}
    if isinstance(node, list):
        return [_resolved(v) for v in node]
    return node


def schema_of(
    adapter: TypeAdapter[Any],
    *,
    title: str,
    description: str,
    schema_id: str,
    properties: dict[str, str],
) -> dict[str, Any]:
    """The draft 2020-12 document for ``adapter``'s form."""
    document = adapter.json_schema(
        by_alias=True, mode="serialization", schema_generator=LvkitSchema
    )
    for key, shown in document["properties"].items():
        shown["description"] = properties[key]
    return {
        "$schema": SCHEMA_DIALECT,
        "$id": schema_id,
        "title": title,
        "description": description,
        **document,
    }
