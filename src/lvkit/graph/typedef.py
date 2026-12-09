"""A ``.ctl`` typedef as a graph read model.

``load_typedef`` (``loading.py``) registers each control as a path-keyed
``typedef`` node; this module is what every view reads it through:
``get_typedef`` -> :class:`TypedefInfo` (identity, root type, fields with their
front-panel defaults, what it uses / is owned by / is used by),
``list_typedefs`` and ``get_typedef_front_panel``. ``load_ctl_by_path``
(``load_ctl.py``) is the single-control counterpart of ``load_vi_by_path``.

``used_by`` is whatever loaded VIs / classes / typedefs point at the control in
THIS graph, so it is only complete over a graph that loaded its users -- a
standalone control load has none.
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Iterator, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Annotated, Any, ClassVar, NamedTuple, cast

import networkx as nx
from pydantic import Field, SerializationInfo

from ..models import ClusterField, LVType, LVTypeKind, ScalarValue
from ..parser.models import ParsedFrontPanel
from ..project_folders import project_relative, project_root
from .dependency_path import DependencyPath, dependency_path
from .json_record import JSON_FORMAT, OMIT, JsonRecord
from .json_types import LVTypeJson
from .json_values import ScalarOrStructuredField, TypedValueRecord
from .lvnet_scalar import is_string_value_type
from .models import TypedefStatus, VIProperties
from .node_kinds import OWNERSHIP_RELS, NodeType, node_type_of
from .type_default_value import default_structured_value

logger = logging.getLogger(__name__)

if TYPE_CHECKING:
    from .core import InMemoryVIGraph


@dataclass(frozen=True)
class TypedefField:
    """One cluster field of a typedef: its LabVIEW type, ``saved`` -- the part of
    the control's saved default that is this field's -- and, for a nested cluster
    or an array of clusters, the element's own ``fields``. :func:`field_default`
    and :func:`field_elements` are its display text."""

    name: str
    lv_type: LVType | None
    saved: object
    fields: tuple[TypedefField, ...]


class FieldWalk(NamedTuple):
    """One field met by :func:`walk_typedef_fields`: its ``seq`` in the whole tree
    (depth-first order), its containing field's ``parent_seq`` (None at the top),
    and its ``depth`` below the starting level."""

    field: TypedefField
    seq: int
    parent_seq: int | None
    depth: int


def walk_typedef_fields(
    fields: tuple[TypedefField, ...], depth: int = 0
) -> Iterator[FieldWalk]:
    """Every field of ``fields`` and of the clusters nested in them, depth-first."""
    seq = 0

    def visit(
        level: tuple[TypedefField, ...], parent: int | None, d: int
    ) -> Iterator[FieldWalk]:
        nonlocal seq
        for f in level:
            here = seq
            seq += 1
            yield FieldWalk(f, here, parent, d)
            yield from visit(f.fields, here, d + 1)

    yield from visit(fields, None, depth)


@dataclass(frozen=True)
class TypedefRef(JsonRecord):
    """A file this typedef uses, is owned by, or is used by. ``node_type`` is
    the kind of node it is in the graph (a VI, a class, a library, a typedef);
    ``path`` is None for a stub (a file that isn't on disk) -- never a guessed
    path; ``library`` is its library path (``library_location``: ``<vilib>``,
    ``<userlib>``, ... and the parts below) when it is a library file;
    ``stored`` is the path the typedef stores for it (a ``uses`` entry only);
    ``strict`` is whether the file is a strict type definition."""

    node_type: Annotated[NodeType, Field(alias="kind")]
    qualified: str
    path: str | None = field(metadata={"json": "omit"})
    library: tuple[str, ...] | None = field(default=None, metadata={"json": "omit"})
    stored: DependencyPath | None = field(default=None, metadata={"json": "omit"})
    strict: bool = False

    json_added: ClassVar[dict[str, dict[str, Any]]] = {
        "path": {"type": ["string", "null"]}
    }

    def _written_extra(
        self, written: dict[str, Any], info: SerializationInfo
    ) -> dict[str, Any]:
        """The path the typedef stores for the file."""
        stored = None if self.stored is None else self.stored.stored
        return {**written, "path": stored}


@dataclass(frozen=True)
class TypedefInfo(TypedValueRecord):
    """One loaded ``.ctl`` typedef. ``root_type`` is the control's own type -- a
    cluster (``fields``), an enum/ring (``values``), a scalar, ... --
    ``saved_default`` is the control's saved default as a typed value
    (``control_default.saved_default``), the one value lvnet writes; the display
    text of a default is :func:`info_default` / :func:`info_elements` and
    :func:`field_default` / :func:`field_elements`. ``status`` is what
    the control's file records as its Type Def. Status (None when the graph holds
    no properties for it)."""

    key: str = field(metadata={"json": OMIT})
    name: str = field(metadata={"json": OMIT})
    root_type: Annotated[LVTypeJson, Field(alias="type")]
    fields: tuple[TypedefField, ...] = field(metadata={"json": "omit"})
    uses: tuple[TypedefRef, ...]
    owned_by: tuple[TypedefRef, ...]
    used_by: tuple[TypedefRef, ...] = field(metadata={"json": "omit"})
    status: TypedefStatus | None = None
    saved_default: Annotated[ScalarOrStructuredField, Field(alias="default")] = None

    type_field: ClassVar[str] = "root_type"
    value_field: ClassVar[str] = "saved_default"
    value_key: ClassVar[str | None] = "default"
    typed_top: ClassVar[bool] = True
    json_added: ClassVar[dict[str, dict[str, Any]]] = {
        "format": {"const": JSON_FORMAT},
        "typedef": {
            "type": "object",
            "properties": {"name": {"type": "string"}, "path": {"type": "string"}},
            "required": ["name", "path"],
            "additionalProperties": False,
        },
    }

    def _written_extra(
        self, written: dict[str, Any], info: SerializationInfo
    ) -> dict[str, Any]:
        """``format``, and the control named by its file name and its path from its
        project's folder."""
        shown = super()._written_extra(written, info)
        return {
            "format": JSON_FORMAT,
            "typedef": {
                "name": self.name,
                "path": project_relative(self.key, project_root(self.key)),
            },
            **shown,
        }


def _plain_quote(text: str) -> str:
    return f'"{text}"'


def _is_number(text: str) -> bool:
    try:
        float(text)
    except ValueError:
        return False
    return True


def _value_literal(
    value: str,
    lv_type: LVType | None,
    quote: Callable[[str], str],
    word: Callable[[str], str],
) -> str:
    """One recorded value as text: a ``String`` value through ``quote``; a number
    bare; anything else (an enum / ring item name, a path) through ``word``."""
    if lv_type is not None and lv_type.underlying_type == "String":
        return quote(value)
    return value if _is_number(value) else word(value)


def default_literal(
    default: ScalarValue,
    lv_type: LVType | None,
    elements: tuple[ScalarValue, ...] = (),
    quote: Callable[[str], str] = _plain_quote,
    word: Callable[[str], str] = str,
) -> str | None:
    """A recorded default as text: saved ``elements`` as ``[a, b]`` (each by the
    element type's rule); a ``String`` value through ``quote``; a number bare; any
    other value -- an enum / ring item name -- through ``word``. None when there is
    none. The one rule every surface shares; each supplies its own ``quote`` /
    ``word`` (lvnet escapes both; ``describe`` and the docs page do not) and its own
    prefix. NOTE it renders an enum item BARE where a VI terminal's default quotes
    any string: a control's default is an item of its own type, not a string value.
    """
    if elements:
        element_type = lv_type.element_type if lv_type is not None else None
        return (
            "["
            + ", ".join(
                _value_literal(str(e), element_type, quote, word) for e in elements
            )
            + "]"
        )
    if default is None:
        return None
    return _value_literal(str(default), lv_type, quote, word)


def field_default(f: TypedefField) -> ScalarValue:
    """A field's default as display text (see :func:`display_default`)."""
    return display_default(f.lv_type, f.saved)


def field_elements(f: TypedefField) -> tuple[ScalarValue, ...]:
    """A field's saved array elements as display text."""
    return saved_elements(f.lv_type, f.saved)


def info_default(info: TypedefInfo) -> ScalarValue:
    """A control's own default as display text."""
    return display_default(info.root_type, info.saved_default, typed=True)


def info_elements(info: TypedefInfo) -> tuple[ScalarValue, ...]:
    """A control's saved array elements as display text."""
    return saved_elements(info.root_type, info.saved_default)


def field_default_literal(
    f: TypedefField,
    quote: Callable[[str], str] = _plain_quote,
    word: Callable[[str], str] = str,
) -> str | None:
    """A field's recorded default as text (see :func:`default_literal`)."""
    return default_literal(
        field_default(f), f.lv_type, field_elements(f), quote, word
    )


def _element_type(lv_type: LVType | None) -> LVType | None:
    """An array's element type; the type itself for anything else."""
    if lv_type is not None and lv_type.kind == LVTypeKind.ARRAY:
        return lv_type.element_type
    return lv_type


def display_default(
    lv_type: LVType | None, saved: object, typed: bool = False
) -> ScalarValue:
    """The display text of a saved default ``saved`` (the saved default, or a part
    of it) of ``lv_type``: an enum/ring ordinal as its item name, a scalar as
    recorded, None for a cluster, an array or a value not recorded. A part of a
    cluster's default keeps a string as its literal; ``typed`` is a top-level
    typed value, whose string is written as that literal."""
    if lv_type is None or lv_type.kind in (LVTypeKind.CLUSTER, LVTypeKind.ARRAY):
        return None
    if not isinstance(saved, (str, int, float, bool)):
        return None
    if lv_type.values:
        return lv_type.item_for(saved) or saved
    if typed and isinstance(saved, str) and is_string_value_type(lv_type):
        return repr(saved)
    return saved if isinstance(saved, str) else str(saved)


def saved_elements(lv_type: LVType | None, saved: object) -> tuple[ScalarValue, ...]:
    """The display text of an array's saved elements, an enum/ring element as its
    item name. Empty when there are none or the elements are not text."""
    if lv_type is None or lv_type.kind != LVTypeKind.ARRAY:
        return ()
    if not isinstance(saved, list) or not all(isinstance(v, str) for v in saved):
        return ()
    element = lv_type.element_type
    return tuple(
        (element.item_for(v) if element is not None and element.values else None) or v
        for v in saved
    )


def _nested_default(lv_type: LVType | None, part: object) -> object:
    """The cluster that the fields under a field of ``lv_type`` show their defaults
    from: the field's own value for a cluster, the cluster a new element holds for
    an array of clusters (its template, else the cluster's default)."""
    if lv_type is None:
        return None
    if lv_type.kind == LVTypeKind.CLUSTER:
        return part
    inner = lv_type.element_type
    if lv_type.kind == LVTypeKind.ARRAY and inner is not None:
        if lv_type.element_default is not None:
            return lv_type.element_default
        return default_structured_value(inner)
    return None


def typedef_fields(
    fields: list[ClusterField] | None, saved: object
) -> tuple[TypedefField, ...]:
    """``fields`` with each field's default shown from ``saved``, the cluster's
    saved default (by field name)."""
    result = []
    for f in fields or []:
        part = saved.get(f.name) if isinstance(saved, dict) else None
        inner = _element_type(f.type)
        result.append(
            TypedefField(
                f.name,
                f.type,
                part,
                typedef_fields(
                    inner.fields if inner is not None else None,
                    _nested_default(f.type, part),
                ),
            )
        )
    return tuple(result)


def _sorted_refs(refs: list[TypedefRef]) -> tuple[TypedefRef, ...]:
    return tuple(sorted(refs, key=lambda r: (r.qualified, r.path or "")))


class TypedefMixin:
    """The typedef queries of ``InMemoryVIGraph``."""

    # Defined on InMemoryVIGraph in core.py.
    _dep_graph: nx.DiGraph

    if TYPE_CHECKING:
        # Resolved via MRO from QueryMixin.
        def is_stub(self, key: str) -> bool: ...
        def recorded_path(self, key: str) -> str | None: ...
        def library_location(
            self, path: Path | str | None, recorded: str | None = None
        ) -> tuple[str, ...] | None: ...
        def _owner_key(self, key: str, owner_type: NodeType) -> str | None: ...

    _vi_properties: dict[str, VIProperties]

    def _typedef_node(self, key: str) -> Mapping[str, Any]:
        """The dep-graph node data of the loaded (non-stub) typedef ``key``;
        ValueError when ``key`` isn't one."""
        if not self.is_typedef(key) or self.is_stub(key):
            raise ValueError(f"Not a loaded typedef: {key}")
        return self._dep_graph.nodes[key]

    def typedef_name(self, key: str) -> str:
        """The name of the typedef at path ``key`` -- loaded or a stub: its file
        name, qualified by the library that owns it (the same whichever way it was
        loaded). A class's private-data control is named by its file alone; its
        class is in ``owned_by``. ValueError when ``key`` isn't a typedef."""
        if not self.is_typedef(key):
            raise ValueError(f"Not a typedef: {key}")
        leaf = Path(key).name
        library = self._owner_key(key, NodeType.LIBRARY)
        if library is None:
            return leaf
        return f"{self._dep_graph.nodes[library].get('qname', library)}:{leaf}"

    def typedef_status(self, key: str) -> TypedefStatus | None:
        """The Type Def. Status the control at path ``key`` records, None when the
        graph holds no properties for ``key`` (a stub, or not a loaded control)."""
        properties = self._vi_properties.get(key)
        return None if properties is None else properties.kind.typedef_status

    def _typedef_ref(self, other: str, stored_by: str | None = None) -> TypedefRef:
        data = self._dep_graph.nodes[other]
        path = None if self.is_stub(other) else other
        return TypedefRef(
            node_type_of(data),
            data.get("qname") or Path(other).name,
            path,
            self.library_location(path, self.recorded_path(other)),
            None
            if stored_by is None
            else dependency_path(cast("InMemoryVIGraph", self), other, stored_by),
            self.typedef_status(other) is TypedefStatus.STRICT_TYPEDEF,
        )

    def is_typedef(self, key: str) -> bool:
        """True when ``key`` is a typedef node, loaded or a stub."""
        return (
            key in self._dep_graph
            and self._dep_graph.nodes[key].get("node_type") == NodeType.TYPEDEF
        )

    def typedef_definition(self, lv_type: LVType) -> LVType | None:
        """The type a loaded typedef file defines, for a type that names that file
        (``LVType.file_key``); ``None`` for a type that names no loaded typedef.
        A VI and a reference keep the copy of the type from when each was saved;
        the typedef file holds the current definition."""
        key = lv_type.file_key
        if key is None or not self.is_typedef(key) or self.is_stub(key):
            return None
        root: LVType | None = self._dep_graph.nodes[key].get("root_type")
        return root

    def list_typedefs(self) -> list[str]:
        """The path keys of every loaded (non-stub) typedef, ordered by display
        name then path."""
        keys = [
            n
            for n in self._dep_graph.nodes
            if self.is_typedef(n) and not self.is_stub(n)
        ]
        return sorted(keys, key=lambda k: (self.typedef_name(k), k))

    def get_typedef(self, key: str) -> TypedefInfo:
        """The loaded typedef at path ``key``. Raises ValueError when it isn't a
        loaded typedef (unlike ``get_class_hierarchy``, which returns None for a
        miss: a caller holding a path key asked for a typedef that must be there),
        or when a hand-built node has no root type (``load_typedef`` never stores
        one)."""
        node = self._typedef_node(key)
        root = node.get("root_type")
        if root is None:
            raise ValueError(f"Typedef has no resolvable root type: {key}")
        saved = node.get("saved_default")

        # A control that points at itself is neither its own user nor its own
        # dependency.
        preds = [p for p in self._dep_graph.predecessors(key) if p != key]
        succs = [s for s in self._dep_graph.successors(key) if s != key]
        owners = [
            p
            for p in preds
            if (self._dep_graph.get_edge_data(p, key) or {}).get("rel")
            in OWNERSHIP_RELS
        ]
        return TypedefInfo(
            key=key,
            name=self.typedef_name(key),
            root_type=root,
            status=self.typedef_status(key),
            saved_default=saved,
            fields=typedef_fields(node.get("fields"), saved),
            uses=_sorted_refs([self._typedef_ref(s, key) for s in succs]),
            owned_by=_sorted_refs([self._typedef_ref(p) for p in owners]),
            used_by=_sorted_refs(
                [self._typedef_ref(p) for p in preds if p not in owners]
            ),
        )

    def get_typedef_front_panel(self, key: str) -> ParsedFrontPanel | None:
        """The typedef's own front-panel layout, or None when it carries none.
        ValueError when ``key`` isn't a loaded typedef."""
        return self._typedef_node(key).get("front_panel")
