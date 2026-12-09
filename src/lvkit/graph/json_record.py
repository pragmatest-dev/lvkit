"""The base of every netlist record that is written as JSON by pydantic.

A netlist dataclass inherits ``JsonRecord`` so that ``pydantic.TypeAdapter`` writes
and reads it without a second walk of the model:

- ``json_kind`` (a class constant) tags the record with ``"kind": <word>`` where
  several records share one place (the members of ``ScopeOutput``, an event's
  source, a node's settings); the tag is dropped again on reading;
- a field marked ``metadata={"json": "verbose"}`` is written only when the
  serialization context says ``verbose``; one marked ``"omit"`` is never written;
- ``JsonSettings`` is the base of the settings records: its keys are the setting's
  name in lvnet (the field's name with ``_`` written ``-``) and a setting that is
  not set is an absent key.
"""

from __future__ import annotations

import dataclasses
from typing import Any, ClassVar, get_type_hints

from pydantic import (
    ConfigDict,
    GetJsonSchemaHandler,
    SerializationInfo,
    SerializerFunctionWrapHandler,
    model_serializer,
    model_validator,
)
from pydantic.fields import FieldInfo
from pydantic.json_schema import JsonSchemaValue
from pydantic_core import CoreSchema

JSON_FORMAT = 2
VERBOSE = "verbose"
OMIT = "omit"
JSON_KEY = "json_key"
_KIND_KEY = "kind"


def verbose_requested(info: SerializationInfo) -> bool:
    """Whether the serialization context asks for the verbose, lossless form."""
    return bool(info.context and info.context.get(VERBOSE))


def setting_key(name: str) -> str:
    """A setting's name in lvnet and JSON: ``label_visible`` is ``label-visible``,
    ``object_`` is ``object``."""
    return name.rstrip("_").replace("_", "-")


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
        verbose = verbose_requested(info)
        for f in dataclasses.fields(self):  # type: ignore[arg-type]
            mark = f.metadata.get("json")
            if mark == OMIT or (mark == VERBOSE and not verbose):
                written.pop(f.metadata.get(JSON_KEY, f.name), None)
        written = self._written_extra(written, verbose)
        if self.json_kind is not None:
            return {_KIND_KEY: self.json_kind, **written}
        return written

    def _written_extra(self, written: dict[str, Any], verbose: bool) -> dict[str, Any]:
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
            if mark == OMIT or key not in properties:
                properties.pop(key, None)
            elif mark != VERBOSE:
                required.append(key)
            properties.get(key, {}).pop("title", None)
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
        return data


class JsonSettings(JsonRecord):
    """A settings record: each key is the setting's name in lvnet, and a setting
    that is not set (``None``) is an absent key; a setting that is set is written
    even when it equals its default."""

    __pydantic_config__ = ConfigDict(extra="forbid", alias_generator=setting_key)

    def _written_extra(self, written: dict[str, Any], verbose: bool) -> dict[str, Any]:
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


def kind_of(value: Any) -> str | None:
    """Which member of a union of tagged records ``value`` is: its ``kind``, read
    from the JSON object or from the record's class."""
    if isinstance(value, dict):
        return value.get(_KIND_KEY)
    return getattr(value, "json_kind", None)
