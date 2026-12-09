"""The base of every netlist record that is written as JSON by pydantic.

A netlist dataclass inherits ``JsonRecord`` so that ``pydantic.TypeAdapter`` writes
and reads it without a second walk of the model:

- ``json_kind`` (a class constant) tags the record with ``"kind": <word>`` where
  several records share one place (the members of ``ScopeOutput``, an event's
  source, a node's settings); the tag is dropped again on reading;
- a field marked ``metadata={"json": "verbose"}`` is written only when the
  serialization context says ``verbose``; one marked ``"omit"`` is never written; one
  marked ``"omit_default"`` is written only when it differs from its default (the
  reader gives the default back);
- a field with ``metadata=json_for(...)`` is written only on a record whose owner
  (``_written_owner``: a node's kind, a structure's kind) is one of those listed, so
  an object holds only the keys its kind uses;
- a field marked ``reason_field(path)`` holds why lvkit could not read the part of
  the record at ``path`` (``None`` when it could): it is written as an entry
  ``{"path", "reason"}`` of the record's ``undecoded`` list, the one place every
  unread part is listed, and read back from it;
- ``JsonSettings`` is the base of the settings records: its keys are the field
  names and a setting that is not set is an absent key.
"""

from __future__ import annotations

import dataclasses
from collections.abc import Mapping
from enum import Enum
from typing import Any, ClassVar, get_type_hints

from pydantic import (
    BeforeValidator,
    ConfigDict,
    GetJsonSchemaHandler,
    PlainSerializer,
    SerializationInfo,
    SerializerFunctionWrapHandler,
    WithJsonSchema,
    model_serializer,
    model_validator,
)
from pydantic.fields import FieldInfo
from pydantic.json_schema import JsonSchemaValue
from pydantic_core import CoreSchema

from .json_schema import UNDECODED_LIST

JSON_FORMAT = 2
VERBOSE = "verbose"
OMIT = "omit"
OMIT_DEFAULT = "omit_default"
JSON_KEY = "json_key"
JSON_FOR = "json_for"
NAMES = "names"
UNDECODED = "undecoded"
UNDECODED_PATH = "undecoded_path"


class _NoNames:
    structure_word_by_uid: dict[str, str] = {}
    names_by_uid: dict[str, str] = {}


_NO_NAMES = _NoNames()
_KIND_KEY = "kind"


def json_for(*owners: Enum) -> dict[str, Any]:
    """The field metadata of a field only the kinds ``owners`` use."""
    return {JSON_FOR: frozenset(owners)}


def reason_field(path: tuple[str | int, ...] = ()) -> dict[str, Any]:
    """The field metadata of a field that holds why the part of its record at
    ``path`` could not be read (see ``JsonRecord``)."""
    return {"json": UNDECODED, UNDECODED_PATH: path}


def _reason_fields(cls: type) -> list[dataclasses.Field[Any]]:
    return [
        f
        for f in dataclasses.fields(cls)  # type: ignore[arg-type]
        if f.metadata.get("json") == UNDECODED
    ]


def _default_of(f: dataclasses.Field[Any]) -> Any:
    if f.default_factory is not dataclasses.MISSING:
        return f.default_factory()
    return f.default


def unused_keys(
    written: dict[str, Any], cls: type, owner: Enum | None, verbose: bool
) -> dict[str, Any]:
    """``written`` (the JSON object of a ``cls`` record whose owner is ``owner``)
    without the keys that record never writes: the fields marked ``omit``, the
    verbose-only ones in a terse dump, and the ones another kind of owner uses."""
    for f in dataclasses.fields(cls):
        mark = f.metadata.get("json")
        owners = f.metadata.get(JSON_FOR)
        if (
            mark in (OMIT, UNDECODED)
            or (mark == VERBOSE and not verbose)
            or (owners is not None and owner is not None and owner not in owners)
        ):
            written.pop(f.metadata.get(JSON_KEY, f.name), None)
    return written


def word_serializers(words: Mapping[Any, str]) -> tuple[Any, ...]:
    """The annotations that write an enum field as its word in ``words`` and read it
    back: pydantic's serializer, validator and the schema's list of words."""
    by_word = {word: member for member, word in words.items()}

    def read(shown: Any) -> Any:
        return by_word.get(shown, shown) if isinstance(shown, str) else shown

    return (
        PlainSerializer(lambda member: words[member]),
        BeforeValidator(read),
        WithJsonSchema({"enum": sorted(by_word)}),
    )


def names_in(info: SerializationInfo) -> Any:
    """What the module being written says about the nodes and structures its
    references name (``netref_text.NetNames``); empty when the dump was made without
    them."""
    names = info.context.get(NAMES) if info.context else None
    return names if names is not None else _NO_NAMES


def verbose_requested(info: SerializationInfo) -> bool:
    """Whether the serialization context asks for the verbose, lossless form."""
    return bool(info.context and info.context.get(VERBOSE))


class JsonRecord:
    """A dataclass the netlist's JSON writes and reads by pydantic."""

    __pydantic_config__ = ConfigDict(extra="forbid")
    json_kind: ClassVar[str | None] = None
    json_added: ClassVar[dict[str, dict[str, Any]]] = {}

    @model_serializer(mode="wrap")
    def _write_record(
        self, handler: SerializerFunctionWrapHandler, info: SerializationInfo
    ) -> dict[str, Any]:
        written: dict[str, Any] = handler(self)
        written = unused_keys(
            written, type(self), self._written_owner(), verbose_requested(info)
        )
        for f in dataclasses.fields(self):  # type: ignore[arg-type]
            if f.metadata.get("json") == OMIT_DEFAULT:
                if getattr(self, f.name) == _default_of(f):
                    written.pop(f.metadata.get(JSON_KEY, f.name), None)
        unread = [
            {"path": list(f.metadata[UNDECODED_PATH]), "reason": getattr(self, f.name)}
            for f in _reason_fields(type(self))
            if getattr(self, f.name) is not None
        ]
        if unread:
            written[UNDECODED] = unread
        written = self._written_extra(written, info)
        if self.json_kind is not None:
            return {_KIND_KEY: self.json_kind, **written}
        return written

    def _written_owner(self) -> Enum | None:
        """The kind whose keys the record writes (see ``json_for``); the base has
        none."""
        return None

    def _written_extra(
        self, written: dict[str, Any], info: SerializationInfo
    ) -> dict[str, Any]:
        """``written`` with the keys a record adds beyond its fields; the base adds
        none."""
        return written

    @classmethod
    def __get_pydantic_json_schema__(
        cls, core_schema: CoreSchema, handler: GetJsonSchemaHandler
    ) -> JsonSchemaValue:
        """The schema of what the record writes: its fields as the object, less the
        fields a record never writes, with the ``kind`` it is tagged by."""
        inner = {k: v for k, v in core_schema.items() if k != "serialization"}
        schema = handler(inner)  # type: ignore[arg-type]
        written = handler.resolve_ref_schema(schema)
        cls._shape_schema(written)
        return schema

    @classmethod
    def _shape_schema(cls, written: dict[str, Any]) -> None:
        """Make ``written`` (the object schema of this record) what the record
        writes: only the keys it writes (a verbose-only key is optional), each one
        required, and the ``kind`` it is tagged by."""
        properties: dict[str, Any] = written.setdefault("properties", {})
        required: list[str] = []
        for f in dataclasses.fields(cls):  # type: ignore[arg-type]
            key = _json_key(cls, f)
            mark = f.metadata.get("json")
            if mark in (OMIT, UNDECODED) or key not in properties:
                properties.pop(key, None)
            elif mark not in (VERBOSE, OMIT_DEFAULT) and JSON_FOR not in f.metadata:
                required.append(key)
            properties.get(key, {}).pop("title", None)
        if _reason_fields(cls):
            properties[UNDECODED] = UNDECODED_LIST
        for key, shown in cls.json_added.items():
            properties[key] = shown
            required.append(key)
        if cls.json_kind is not None:
            properties = {_KIND_KEY: {"const": cls.json_kind}, **properties}
            written["properties"] = properties
            required.insert(0, _KIND_KEY)
        written["required"] = required
        written["additionalProperties"] = False

    @model_validator(mode="before")
    @classmethod
    def _read_record(cls, data: Any) -> Any:
        if isinstance(data, dict):
            added = set(cls.json_added) | ({_KIND_KEY} if cls.json_kind else set())
            data = {k: v for k, v in data.items() if k not in added}
            data = _read_reasons(cls, data)
        return data


class JsonSettings(JsonRecord):
    """A settings record: each key is the setting's field name, and a setting
    that is not set (``None``) is an absent key; a setting that is set is written
    even when it equals its default."""

    __pydantic_config__ = ConfigDict(extra="forbid")

    def _written_extra(
        self, written: dict[str, Any], info: SerializationInfo
    ) -> dict[str, Any]:
        return {k: v for k, v in written.items() if v is not None}

    @model_validator(mode="before")
    @classmethod
    def _unset_settings(cls, data: Any) -> Any:
        """An absent key is a setting that is not set: ``None`` for a setting the
        record holds without a default."""
        if not isinstance(data, dict):
            return data
        missing = {
            _json_key(cls, f): None
            for f in dataclasses.fields(cls)  # type: ignore[arg-type]
            if f.default is dataclasses.MISSING
            and f.default_factory is dataclasses.MISSING
            and _json_key(cls, f) not in data
            and f.name != _KIND_KEY
        }
        return {**missing, **data}

    @classmethod
    def _shape_schema(cls, written: dict[str, Any]) -> None:
        super()._shape_schema(written)
        written["required"] = [k for k in written["required"] if k == _KIND_KEY]


def _json_key(cls: type, f: dataclasses.Field[Any]) -> str:
    """The key a record writes the field ``f`` under."""
    try:
        hint = get_type_hints(cls, include_extras=True).get(f.name)
    except NameError:
        hint = None
    for meta in getattr(hint, "__metadata__", ()):
        if isinstance(meta, FieldInfo) and meta.alias:
            return meta.alias
    if f.metadata.get(JSON_KEY):
        return str(f.metadata[JSON_KEY])
    config = getattr(cls, "__pydantic_config__", {})
    generator = config.get("alias_generator")
    return generator(f.name) if generator else f.name


def _read_reasons(cls: type, data: dict[str, Any]) -> dict[str, Any]:
    """``data`` with the ``undecoded`` entries of ``cls``'s reason fields moved into
    those fields."""
    fields = _reason_fields(cls)
    if not fields or UNDECODED not in data:
        return data
    entries = list(data[UNDECODED])
    read = {k: v for k, v in data.items() if k != UNDECODED}
    for f in fields:
        path = list(f.metadata[UNDECODED_PATH])
        found = next((e for e in entries if e["path"] == path), None)
        if found is not None:
            entries.remove(found)
            read[f.name] = found["reason"]
    if entries:
        read[UNDECODED] = entries
    return read


def kind_of(value: Any) -> str | None:
    """Which member of a union of tagged records ``value`` is: its ``kind``, read
    from the JSON object or from the record's class."""
    if isinstance(value, dict):
        return value.get(_KIND_KEY)
    return getattr(value, "json_kind", None)
