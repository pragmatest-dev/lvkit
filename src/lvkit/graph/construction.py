"""Construction mixin for InMemoryVIGraph.

Methods: _add_vi_to_graph, _build_structure_terminals, _format_lv_type_for_display.
"""

from __future__ import annotations

import dataclasses
import logging
from collections.abc import Callable
from types import SimpleNamespace
from typing import TYPE_CHECKING, Any, NamedTuple

import networkx as nx

from lvkit.models import TerminalDirection

from ..models import (
    CaseFrame,
    FPTerminal,
    LVType,
    LVTypeKind,
    Terminal,
    Tunnel,
    TunnelMode,
    TunnelTerminal,
    UndecodedPicture,
    UnwritableValue,
    ValueNotStored,
    _is_error_cluster,
    _is_error_shape,
    bundle_unbundle_name,
    control_type_to_lvtype,
    enum_values_from_labels,
    find_unwritable,
    inplace_border_name,
)
from ..parser import (
    ParsedBlockDiagram,
    ParsedConnectorPane,
    ParsedFrontPanel,
)
from ..parser.constants import TUNNEL_CLASS_CASE_SEL, TUNNEL_CLASS_INIT_FEEDBACK
from ..parser.front_panel import _lvtype_to_parsed
from ..parser.link_table import SharedVariableLink, SharedVariableRecordFailure
from ..parser.models import (
    ParsedConstant,
    ParsedDependencyRef,
    ParsedFPControl,
    ParsedType,
)
from ..parser.node_types import (
    FeedbackNode,
    SelectNode,
    SubVINode,
)
from ..parser.node_types import (
    PrimitiveNode as ParserPrimitiveNode,
)
from ..parser.vi import _decode_element, variant_is_empty
from ..refnum_tag import RefnumTag, RefnumTagNode
from ..run_report import Problem, ProblemKind, ProblemStage
from ..text_encoding import decode_labview_text
from ..type_defaults import get_default_for_type
from .builders import (
    DEFAULT_NODE_BUILD_HANDLER,
    NODE_BUILD_HANDLERS,
    REF_BUILD_HANDLERS,
    STRUCTURE_BUILD_HANDLERS,
    SUBVI_CALL_NODE_TYPES,
    GraphBuildContext,
)
from .builders.operations import callee_keys
from .control_default import default_for
from .core import _graph_node_to_op_kind, _node_order_key
from .held_values import mark_held_outputs
from .models import (
    AnyGraphNode,
    ConstantNode,
    LabelNode,
    StructureNode,
    VINode,
    WireEnd,
)
from .op_walk import is_void_slot
from .operations import frame_key
from .terminal_layout import array_rank
from .terminal_names import NodeSlot, catalog_terminal_names

logger = logging.getLogger(__name__)


def _array_rank_lookup(
    types_by_index: dict[int, LVType | None],
) -> Callable[[int], int | None]:
    """Dimension count of the array on a node terminal, by terminal index."""
    return lambda index: array_rank(types_by_index.get(index))


# All node types that represent a SubVI call (dynamic or static). Single source
# of truth lives with the SubVI build handler; callByRefNode is included for node
# creation/name resolution but excluded from _connect_subvi_calls (its callee is
# runtime-determined, no static enrichment is possible).
_SUBVI_CALL_NODE_TYPES = SUBVI_CALL_NODE_TYPES

# Subset of _SUBVI_CALL_NODE_TYPES that allow static callee enrichment.
_STATIC_SUBVI_CALL_NODE_TYPES: frozenset[str] = frozenset(
    {
        "iUse",
        "polyIUse",
        "dynIUse",
        "callParentDynIUse",
    }
)


def _string_display_value(raw_bytes: bytes) -> str | None:
    """Codepage-decoded, repr'd DISPLAY form of a length-prefixed String
    constant's bytes (for render/describe), or None if it isn't a well-formed
    string. Kept separate from the byte-faithful latin-1 codegen value so
    CJK/localized text stays readable while binary bytes round-trip in codegen."""
    if len(raw_bytes) < 4:
        return None
    n = int.from_bytes(raw_bytes[:4], "big")
    if len(raw_bytes) < 4 + n:
        return None
    return repr(decode_labview_text(raw_bytes[4 : 4 + n]))


def _ring_type(
    lv_type: LVType | None,
    labels: list[str],
    values: list[int],
    disabled: list[int] | None = None,
) -> LVType | None:
    """A ring control's or constant's type, with its items.

    The VI's type map records a ring as its bare integer (``NumUInt16``,
    ``NumInt32``, ...): unlike an enum's, a ring's items are not part of its
    type, only of its heap ddo (``labels`` from the ``multiLabel``, ``values``
    from ``ringSparseValues``, empty when they are the ordinals; ``disabled``
    from ``ringDisabledIndicies``). This returns
    a RING of that same representation carrying the items, so every view can
    name them -- or, for an array of rings, the array with its element made a
    ring. Anything that isn't an integer (an enum, which already carries its
    items, a combo box's string, ...) comes back unchanged.
    """
    if lv_type is None or not labels:
        return lv_type
    if lv_type.kind == LVTypeKind.ARRAY and lv_type.element_type is not None:
        element = _ring_type(lv_type.element_type, labels, values, disabled)
        if element is lv_type.element_type:
            return lv_type
        return dataclasses.replace(lv_type, element_type=element)
    if lv_type.kind != LVTypeKind.PRIMITIVE or not (
        lv_type.underlying_type or ""
    ).startswith(("NumInt", "NumUInt")):
        return lv_type
    return dataclasses.replace(
        lv_type,
        kind=LVTypeKind.RING,
        values=enum_values_from_labels(labels, values, disabled),
    )


def wire_view(lv_type: LVType) -> LVType:
    """The type a wire carries for ``lv_type``, a control's or constant's type.

    A wire carries a ring's number, not its items, and a reference without the
    record its control stores beside the type (``_ring_type``,
    ``_with_refnum_tag``): the ring becomes its number type and the reference's
    own record goes, reaching into cluster fields, array and reference elements
    and a map's value. A type with neither comes back unchanged (the same
    object)."""
    changes: dict[str, Any] = {}
    if lv_type.kind == LVTypeKind.RING:
        changes.update(kind=LVTypeKind.PRIMITIVE, values=None)
    if lv_type.refnum_tag is not None:
        changes["refnum_tag"] = None
    if lv_type.element_type is not None:
        element = wire_view(lv_type.element_type)
        if element is not lv_type.element_type:
            changes["element_type"] = element
    if lv_type.value_type is not None:
        value = wire_view(lv_type.value_type)
        if value is not lv_type.value_type:
            changes["value_type"] = value
    if lv_type.kind in (LVTypeKind.CLUSTER, LVTypeKind.TYPEDEF_REF) and lv_type.fields:
        fields = [
            f if f.type is None else dataclasses.replace(f, type=wire_view(f.type))
            for f in lv_type.fields
        ]
        if any(new.type is not old.type for new, old in zip(fields, lv_type.fields)):
            changes["fields"] = fields
    return dataclasses.replace(lv_type, **changes) if changes else lv_type


def _with_refnum_tag(lv_type: LVType | None, tag: RefnumTag | None) -> LVType | None:
    """``lv_type`` carrying the tag part of its reference control; for an array,
    its element carries it. Unchanged when there is no tag."""
    return _with_refnum_tags(lv_type, RefnumTagNode(tag=tag) if tag else None)


def _with_refnum_tags(
    lv_type: LVType | None, node: RefnumTagNode | None
) -> LVType | None:
    """``lv_type`` carrying the tags ``node`` holds: a reference's own, an array's
    element's, a cluster's per field (only when the counts agree, else the
    cluster is left as it is rather than paired wrongly)."""
    if lv_type is None or node is None:
        return lv_type
    if lv_type.kind == LVTypeKind.ARRAY and lv_type.element_type is not None:
        element = _with_refnum_tags(lv_type.element_type, node)
        return dataclasses.replace(lv_type, element_type=element)
    if node.tag is not None:
        # A tag that stores nothing its type does not say is no record (one text).
        record = node.tag if node.tag.has_record(lv_type.io_name_code) else None
        return dataclasses.replace(lv_type, refnum_tag=record)
    if lv_type.kind == LVTypeKind.CLUSTER and lv_type.fields:
        if len(lv_type.fields) != len(node.fields):
            return lv_type
        fields = [
            dataclasses.replace(f, type=_with_refnum_tags(f.type, sub))
            for f, sub in zip(lv_type.fields, node.fields)
        ]
        return dataclasses.replace(lv_type, fields=fields)
    return lv_type


def _control_ring_type(lv_type: LVType | None, ctrl: Any) -> LVType | None:
    """``_ring_type`` for a front-panel control, reaching into its cluster
    fields too: a cluster (or an array of clusters) gets each field's ring
    items from the matching field control in ``ctrl.children``. Those come in
    cluster (``ddoList``) order, the same order as the type's fields, so they
    pair by position -- and only when the counts agree, else the cluster is
    left as it is rather than paired wrongly."""
    if lv_type is None or ctrl is None:
        return lv_type
    if (
        lv_type.kind == LVTypeKind.ARRAY
        and lv_type.element_type is not None
        and lv_type.element_type.kind == LVTypeKind.CLUSTER
    ):
        element = _control_ring_type(lv_type.element_type, ctrl)
        if element is lv_type.element_type:
            return lv_type
        return dataclasses.replace(lv_type, element_type=element)
    if lv_type.kind == LVTypeKind.CLUSTER:
        children = ctrl.children or []
        if not lv_type.fields or len(children) != len(lv_type.fields):
            return lv_type
        fields = [
            dataclasses.replace(f, type=_control_ring_type(f.type, child))
            for f, child in zip(lv_type.fields, children)
        ]
        if all(new.type is old.type for new, old in zip(fields, lv_type.fields)):
            return lv_type
        return dataclasses.replace(lv_type, fields=fields)
    return _with_refnum_tag(
        _ring_type(lv_type, ctrl.enum_values, ctrl.ring_values, ctrl.ring_disabled),
        ctrl.refnum_tag,
    )


class DecodedConstant(NamedTuple):
    """A decoded constant: its Python type, its byte-faithful (latin-1) value for
    codegen, the codepage-decoded readable form for a string constant (else None,
    see ``ConstantNode.display_value``), and the array inside it whose values were
    not kept (else None), and whether it is the empty Variant (no value, no
    attributes), which is Python's ``None``."""

    python_type: str
    value: str
    display_value: str | None
    unwritable: UnwritableValue | None
    empty_variant: bool = False
    structured: object = None


def decode_constant(
    const: ParsedConstant,
    lv_type: LVType | None = None,
) -> DecodedConstant:
    """Decode a constant to its ``DecodedConstant``.

    Args:
        const: The constant to decode
        lv_type: LVType from the graph (authoritative type info)
    """
    value = const.value
    if value is None:
        py_type = lv_type.to_python() if lv_type is not None else "raw"
        marker = ValueNotStored(const.value_gap)
        return DecodedConstant(py_type, str(marker), None, marker)

    if lv_type is not None:
        raw_bytes = bytes.fromhex(value)
        underlying = getattr(lv_type, "underlying_type", "")
        if underlying == "Boolean" and len(raw_bytes) > 1:
            return DecodedConstant(
                lv_type.to_python(), "True" if any(raw_bytes) else "False", None, None
            )
        decoded, _, structured = _decode_element(raw_bytes, lv_type)
        display = (
            _string_display_value(raw_bytes)
            if underlying in ("String", "Tag")
            else None
        )
        py_type = lv_type.to_python()
        if decoded is not None:
            return DecodedConstant(
                py_type,
                decoded,
                display,
                find_unwritable(structured, writes_pictures=True),
                underlying in ("LVVariant", "Variant") and variant_is_empty(raw_bytes),
                structured,
            )
        return DecodedConstant(py_type, get_default_for_type(lv_type), display, None)

    return DecodedConstant("raw", value, None, None)


# Type categories for terminal matching
_TYPE_CATEGORIES = {
    # String types
    "string": "string",
    "String": "string",
    "SubString": "string",
    # Path
    "path": "path",
    "Path": "path",
    # Boolean
    "boolean": "boolean",
    "Boolean": "boolean",
    # Integer types
    "numint8": "numeric",
    "NumInt8": "numeric",
    "numint16": "numeric",
    "NumInt16": "numeric",
    "numint32": "numeric",
    "NumInt32": "numeric",
    "numint64": "numeric",
    "NumInt64": "numeric",
    "numuint8": "numeric",
    "NumUInt8": "numeric",
    "numuint16": "numeric",
    "NumUInt16": "numeric",
    "numuint32": "numeric",
    "NumUInt32": "numeric",
    "numuint64": "numeric",
    "NumUInt64": "numeric",
    # Float types
    "numfloat32": "numeric",
    "NumFloat32": "numeric",
    "numfloat64": "numeric",
    "NumFloat64": "numeric",
    "NumFloatExt": "numeric",
    # Complex types
    "NumComplex64": "numeric",
    "NumComplex128": "numeric",
    "NumComplexExt": "numeric",
    # Measurement / unit types
    "MeasureData": "numeric",
    "UnitUInt8": "numeric",
    "UnitUInt16": "numeric",
    "UnitUInt32": "numeric",
    # Array subtypes (kind=primitive but semantically array)
    "SubArray": "array",
    "Array": "array",
    # Variant
    "variant": "variant",
    "Variant": "variant",
    "LVVariant": "variant",
    # Void
    "void": "void",
    "Void": "void",
    # Refnum
    "Refnum": "refnum",
}


def _lv_type_category(underlying: str, kind: LVTypeKind) -> str:
    """Map LV type to a category for matching."""
    if kind == LVTypeKind.CLUSTER:
        return "cluster"
    if kind == LVTypeKind.ARRAY:
        return "array"
    if kind in (LVTypeKind.ENUM, LVTypeKind.RING):
        return "numeric"
    cat = _TYPE_CATEGORIES.get(underlying)
    if cat:
        return cat
    ul = underlying.lower()
    if "refnum" in ul or "ref" in ul:
        return "refnum"
    if ul.startswith("num") or ul.startswith("unit"):
        return "numeric"
    return "unknown"


def _error_identity_taker(
    src_term: Terminal, dst_term: Terminal, declared: set[int]
) -> Terminal | None:
    """The end of a wire that takes the other end's type because that end is
    the error cluster and this one only has its shape (a control whose string
    label was blanked). A terminal on an ordinary subVI call's connector pane
    keeps its declared type."""
    src_type, dst_type = src_term.lv_type, dst_term.lv_type
    if src_type is None or dst_type is None:
        return None
    for taker, taker_type, other_type in (
        (src_term, src_type, dst_type),
        (dst_term, dst_type, src_type),
    ):
        if (
            id(taker) not in declared
            and _is_error_cluster(other_type)
            and not _is_error_cluster(taker_type)
            and _is_error_shape(taker_type)
        ):
            return taker
    return None


if TYPE_CHECKING:
    from ..primitive_resolver import PrimitiveResolver
    from ..primitive_resolver.models import PrimitiveTerminal
    from ..vilib_resolver import VILibResolver
    from ..vilib_resolver.models import VITerminal


class ConstructionMixin:
    """Mixin providing graph construction methods."""

    # These attributes are defined on InMemoryVIGraph in core.py
    _graph: nx.MultiDiGraph
    _vi_nodes: dict[str, set[str]]
    _term_to_node: dict[str, str]
    vilib_catalog: VILibResolver
    primitive_catalog: PrimitiveResolver

    if TYPE_CHECKING:
        # Stubs for methods defined on other mixins / core, resolved via MRO
        @staticmethod
        def _qid(_vi_path: str, _uid: str) -> str: ...
        def _enrich_type(
            self,
            _parsed_type: ParsedType | None,
            _file_key: str,
        ) -> LVType | None: ...
        def catalog_path_of(
            self,
            _interface_key: str | None,
            _qualified_path: str | None,
            _caller: str,
        ) -> str | None: ...
        def with_class_levels(self, _lv_type: LVType | None) -> LVType | None: ...
        def key_label(self, _key: str) -> str: ...
        def record_problem(
            self, _vi_key: str, _problem: Problem, *, may_stop: bool = ...
        ) -> None: ...

    def _record_unread_picture(
        self, vi_key: str, unwritable: UnwritableValue | None, what: str
    ) -> None:
        """A load problem for a Picture of ``what`` whose stored drawing does not
        read as records; the Picture shows as undecoded and generates a gap."""
        if isinstance(unwritable, UndecodedPicture):
            self.record_problem(
                vi_key,
                Problem(
                    vi=self.key_label(vi_key),
                    stage=ProblemStage.LOAD,
                    kind=ProblemKind.VALUE_NOT_READ,
                    reason=f"{what} holds {unwritable.reason()}",
                ),
                may_stop=False,
            )

    @staticmethod
    def _enrich_nmux_terminals(
        node: SelectNode,
        graph_node: AnyGraphNode,
    ) -> None:
        """Mark agg/list roles and field indices on nMux terminals.

        Only nMux (Select) nodes reach this, which are always built as
        primitive graph nodes; the wider type is for the post-dispatch
        call site where the static type is the full node union.
        """
        if not node.dco_agg_uid:
            return
        agg_dco = node.dco_agg_uid
        list_dcos = set(node.dco_list_uids)
        for term in graph_node.terminals:
            raw_tid = term.id.split("::")[-1] if "::" in term.id else term.id
            dco_uid = node.term_to_dco.get(raw_tid)
            if dco_uid == agg_dco:
                term.nmux_role = "agg"
            elif dco_uid in list_dcos:
                term.nmux_role = "list"
                if dco_uid in node.dco_field_index:
                    term.nmux_field_index = node.dco_field_index[dco_uid]

    @staticmethod
    def _format_lv_type_for_display(lv_type: LVType) -> str:
        """Format LVType for human-readable display."""
        if lv_type.kind == LVTypeKind.PRIMITIVE:
            return lv_type.underlying_type or "Any"
        elif lv_type.kind == LVTypeKind.ENUM:
            if lv_type.typedef_name:
                name = lv_type.typedef_name.split(":")[-1].replace(".ctl", "")
                return name
            return "Enum"
        elif lv_type.kind == LVTypeKind.CLUSTER:
            if lv_type.typedef_name:
                name = lv_type.typedef_name.split(":")[-1].replace(".ctl", "")
                return name
            return "Cluster"
        elif lv_type.kind == LVTypeKind.ARRAY:
            if lv_type.element_type:
                elem = ConstructionMixin._format_lv_type_for_display(
                    lv_type.element_type
                )
                return f"Array[{elem}]"
            return "Array"
        elif lv_type.kind == LVTypeKind.RING:
            return "Ring"
        elif lv_type.kind == LVTypeKind.TYPEDEF_REF:
            if lv_type.typedef_name:
                name = lv_type.typedef_name.split(":")[-1].replace(".ctl", "")
                return name
            return "TypeDef"
        else:
            return lv_type.underlying_type or "Any"

    # === Graph Construction ===

    def _add_vi_to_graph(
        self,
        bd: ParsedBlockDiagram,
        fp: ParsedFrontPanel | None,
        conpane: ParsedConnectorPane | None,
        wiring_rules: dict[int, int],
        vi_key: str,
        display_name: str,
        type_map: dict[int, LVType] | None = None,
        iuse_to_qname: dict[str, str] | None = None,
        iuse_to_qpath: dict[str, str] | None = None,
        iuse_to_callee_key: dict[str, str] | None = None,
        instance_call_uids: set[str] | None = None,
        poly_to_callee_key: dict[str, str] | None = None,
        iuse_refs: dict[str, ParsedDependencyRef] | None = None,
        shared_variable_links: dict[str, SharedVariableLink] | None = None,
        shared_variable_failures: list[SharedVariableRecordFailure] | None = None,
    ) -> None:
        """Add a VI's nodes and edges to the unified graph.

        Creates typed graph nodes (VINode, ConstantNode, PrimitiveNode,
        StructureNode) and typed edges (WireEnd source/dest).

        iuse_to_qpath maps an iUse uid to its fully qualified on-disk path
        (e.g. "<vilib>/Utility/error.llb/Foo.vi"). Used to populate
        VINode.qualified_path so resolution diagnostics can point at the
        real source file. iuse_to_callee_key maps an iUse uid to the identity
        of the VI it calls (see VINode.callee_key); poly_to_callee_key maps a
        polymorphic call's uid to its polymorphic VI. iuse_refs maps the uid of
        every node that refers to another VI (a subVI call, a global variable)
        to that VI's recorded
        qualified name and path. shared_variable_links maps the uid of every
        Shared Variable node to the link-table record of its variable;
        shared_variable_failures are the records that could not be decoded.
        """
        if type_map is None:
            type_map = {}
        if iuse_to_qpath is None:
            iuse_to_qpath = {}

        g = self._graph
        vi_node_uids: set[str] = set()

        # term_lookup: terminal_uid -> WireEnd (for wiring)
        term_lookup: dict[str, WireEnd] = {}

        # === 1. Build VINode (FP terminals become terminals on this node) ===

        # Build FP control lookup
        fp_by_uid: dict[str, Any] = {}
        if fp:
            for ctrl in fp.controls:
                fp_by_uid[ctrl.uid] = ctrl

        # Build inner ddo_uid → fPDCO uid mapping for ctlRefConst resolution and
        # for the front-panel object an event names. ctlRefConst.ddo_uid points
        # to the inner ddo element inside an fPDCO; we need to map that back to
        # the fPDCO uid to find the FP terminal. An event names a typedef
        # control by the control it wraps.
        ddo_to_fpdco: dict[str, str] = {}
        for ctrl in fp.controls if fp else []:
            for ddo_uid in (ctrl.ddo_uid, *ctrl.wrapped_ddo_uids):
                if ddo_uid:
                    ddo_to_fpdco[ddo_uid] = ctrl.uid

        # Build connector pane lookup: fp_dco_uid -> slot index
        conpane_slots: dict[str, int] = {}
        if conpane:
            for slot in conpane.slots:
                if slot.fp_dco_uid:
                    conpane_slots[slot.fp_dco_uid] = slot.index

        # fp_dco_uid -> FP terminal WireEnd, for gRef (Local Variable) aliasing
        # below. A local variable references its control by paramIdx, which is
        # the control's dcoIndex: its position in the FP heap's <ddoList>
        # (fp.dco_order), covering every control (NOT the connector-pane slot
        # — non-conpane controls have no slot yet are still referenceable).
        fp_dco_wire_ends: dict[str, WireEnd] = {}

        # Build FP terminals list for the VINode
        vi_terminals: list[Terminal] = []
        for fp_term in bd.fp_terminals:
            slot_index = conpane_slots.get(fp_term.fp_dco_uid)
            # A parsed connector pane decides which controls are on it; with
            # no pane record at all, every front-panel terminal is public.
            is_public = slot_index is not None or conpane is None
            direction = TerminalDirection.of(fp_term.is_indicator)
            ctrl = fp_by_uid.get(fp_term.fp_dco_uid)
            wiring_rule = (
                wiring_rules.get(slot_index, 0) if slot_index is not None else 0
            )

            # Resolve type
            lv_type = None
            control_type_str = ctrl.control_type if ctrl else None

            term_info = bd.terminal_info.get(fp_term.uid)
            if term_info and term_info.parsed_type:
                lv_type = self._enrich_type(term_info.parsed_type, vi_key)

            if not lv_type and control_type_str:
                lv_type = control_type_to_lvtype(control_type_str)

            lv_type = _control_ring_type(lv_type, ctrl)
            lv_type = self.with_class_levels(lv_type)

            if ctrl:
                self._record_unread_picture(
                    vi_key, ctrl.unwritable, f"the control {ctrl.name or fp_term.uid!r}"
                )
            q_term_uid = self._qid(vi_key, fp_term.uid)
            default_value, default_structured = default_for(ctrl, lv_type)
            terminal = FPTerminal(
                id=q_term_uid,
                index=slot_index,
                direction=direction,
                name=ctrl.name if ctrl else fp_term.name,
                lv_type=lv_type,
                wiring_rule=wiring_rule,
                is_indicator=fp_term.is_indicator,
                is_public=is_public,
                caption=ctrl.caption if ctrl else None,
                caption_visible=ctrl.caption_visible if ctrl else False,
                unit_label=ctrl.unit_label if ctrl else None,
                unit_label_visible=ctrl.unit_label_visible if ctrl else False,
                starts_hidden=ctrl.starts_hidden if ctrl else None,
                enable_state=ctrl.starting_enable_state if ctrl else None,
                mechanical_action=ctrl.mechanical_action if ctrl else None,
                default_matches_typedef=(
                    ctrl.default_matches_typedef if ctrl else None
                ),
                key_bindings=ctrl.key_bindings if ctrl else (),
                element_control_type=ctrl.element_control_type if ctrl else None,
                element_mechanical_action=(
                    ctrl.element_mechanical_action if ctrl else None
                ),
                fp_dco_uid=fp_term.fp_dco_uid,
                tab_index=fp.tab_index(fp_term.fp_dco_uid) if fp else None,
                control_type=ctrl.control_type if ctrl else None,
                default_value=default_value,
                default_structured=default_structured,
                default_is_type_default=(
                    ctrl.default_is_type_default if ctrl else False
                ),
                unwritable=ctrl.unwritable if ctrl else None,
                enum_values=ctrl.enum_values if ctrl else [],
                undecoded_strings=ctrl.undecoded_strings if ctrl else 0,
                description=ctrl.description if ctrl else "",
                starting_properties=ctrl.starting_properties if ctrl else {},
            )
            vi_terminals.append(terminal)

            # Register in term_lookup for wire resolution. Owning node is the
            # VI itself (vi_node, built below once all FP terminals are
            # collected) — every VINode maps to "vi" per
            # _graph_node_to_op_kind, so that's used directly rather than
            # deferring until vi_node exists.
            term_lookup[fp_term.uid] = WireEnd(
                terminal_id=q_term_uid,
                node_id=vi_key,
                index=slot_index,
                name=ctrl.name if ctrl else fp_term.name,
                parent_kind="vi",
            )
            fp_dco_wire_ends[fp_term.fp_dco_uid] = term_lookup[fp_term.uid]

        # Every front-panel control the block diagram has no terminal for is an
        # interface terminal too, off the connector pane: a Global VI's controls
        # are exactly these (its block diagram is empty). They follow in the
        # front panel's own control order (``fp.dco_order``).
        if fp:
            bd_dco_uids = {fp_term.fp_dco_uid for fp_term in bd.fp_terminals}
            for dco_uid in fp.dco_order:
                ctrl = fp_by_uid.get(dco_uid)
                if dco_uid in bd_dco_uids or ctrl is None:
                    continue
                vi_terminals.append(
                    self._front_panel_only_terminal(
                        vi_key, ctrl, conpane, fp.tab_index(dco_uid)
                    )
                )

        # paramIdx -> FP terminal WireEnd, indexed by the control's dcoIndex
        # (see ParsedFrontPanel.control_uid_at_param_idx).
        param_wire_ends: dict[int, WireEnd] = {}
        if fp:
            for i in range(len(fp.dco_order or fp.controls)):
                uid = fp.control_uid_at_param_idx(i)
                we = fp_dco_wire_ends.get(uid) if uid else None
                if we is not None:
                    param_wire_ends[i] = we

        # Create the VINode, carrying the VI's own documentation text (parsed
        # into _vi_metadata from STRG/DSTM) so its help panel can show it.
        _meta = getattr(self, "_vi_metadata", {}).get(vi_key)
        vi_node = VINode(
            id=vi_key,
            vi_path=vi_key,
            name=display_name,
            # A VI's OWN qualified identity: its LIBN/LIBH-derived
            # ``Lib.lvlib:VI.vi`` (or the bare filename when it's owned by no
            # library — a loose VI has nothing to qualify with). Read from the
            # VI's own parsed metadata so EVERY node has one; the later call-node
            # resolution passes only touch CALL nodes (id != vi_key), not this.
            qualified_name=(
                _meta.qualified_name if _meta and _meta.qualified_name else display_name
            ),
            terminals=vi_terminals,
            description=_meta.description if _meta else None,
            owning_libraries=list(_meta.owning_libraries) if _meta else [],
            connector_pattern_id=conpane.pattern_id if conpane else None,
            front_panel=fp,
        )
        g.add_node(vi_key, node=vi_node)
        vi_node_uids.add(vi_key)

        # === 2. Add Constants ===
        for const in bd.constants:
            lv_type = None
            term_info = bd.terminal_info.get(const.uid)
            if term_info and term_info.parsed_type:
                lv_type = self._enrich_type(term_info.parsed_type, vi_key)
            lv_type = _ring_type(
                lv_type, const.ring_labels, const.ring_values, const.ring_disabled
            )
            lv_type = _with_refnum_tags(lv_type, const.refnum_tags)
            lv_type = self.with_class_levels(lv_type)

            decoded = decode_constant(const, lv_type=lv_type)
            self._record_unread_picture(
                vi_key, decoded.unwritable, f"the constant (uid {const.uid})"
            )

            q_const_uid = self._qid(vi_key, const.uid)
            # Single output terminal
            const_terminal = Terminal(
                id=q_const_uid,
                index=0,
                direction=TerminalDirection.OUTPUT,
                lv_type=lv_type,
            )

            const_node = ConstantNode(
                id=q_const_uid,
                vi_path=vi_key,
                value=decoded.value,
                lv_type=lv_type,
                raw_value=const.value,
                display_value=decoded.display_value,
                unwritable=decoded.unwritable,
                empty_variant=decoded.empty_variant,
                structured_value=decoded.structured,
                label=const.label,
                label_text=const.label_text,
                label_visible=const.label_visible,
                display_format=const.display_format,
                unit_label=const.unit_label,
                unit_label_visible=const.unit_label_visible,
                collapsed=const.collapsed,
                default_matches_typedef=const.default_matches_typedef,
                value_class=const.value_class,
                value_class_version=const.value_class_version,
                terminals=[const_terminal],
            )
            g.add_node(q_const_uid, node=const_node)
            vi_node_uids.add(q_const_uid)

            term_lookup[const.uid] = WireEnd(
                terminal_id=q_const_uid,
                node_id=q_const_uid,
                index=0,
                name=const.label,
                parent_kind=_graph_node_to_op_kind(const_node),
            )

        # === 2b. Add Free Labels (block-diagram comments) ===
        # No terminals, no dataflow -- never enters term_lookup. Bounds + paint
        # order come for free from Layout (keyed by this same raw uid); see
        # parser/layout.py's zPlaneList walk. Containment (parent/frame) IS
        # stamped by ``_stamp`` below: a label in a structure frame's zPlaneList
        # is listed in that frame's ``inner_node_uids`` (``frame_inner_node_uids``
        # includes the free-label class), so a per-frame comment is owned by its
        # frame and renders/toggles with it; a root-level label stays top-level.
        # (Attachment resolution -- matching a label's anchor point to another
        # node -- needs geometry not threaded into ``_add_vi_to_graph``, so
        # ``attached_to`` is left None as a documented best-effort gap.)
        for lbl in bd.labels:
            q_label_uid = self._qid(vi_key, lbl.uid)
            label_node = LabelNode(
                id=q_label_uid,
                vi_path=vi_key,
                text=lbl.text,
                bg_color=lbl.bg_color,
                attached_to=None,
            )
            g.add_node(q_label_uid, node=label_node)
            vi_node_uids.add(q_label_uid)

        # === 3. Add operations (SubVIs, primitives, structures) ===

        # Collect structure info indexed by UID for later use
        loop_by_uid = {loop.uid: loop for loop in bd.loops}
        case_by_uid = {cs.uid: cs for cs in bd.case_structures}
        flatseq_by_uid = {fs.uid: fs for fs in bd.flat_sequences}
        decompose_by_uid = {ds.uid: ds for ds in bd.decompose_structures}
        disable_by_uid = {ds.uid: ds for ds in bd.disable_structures}
        # Feedback Node masters by the heap link their loop-border initializer
        # names (``FeedbackNode.link_uid``).
        feedback_master_by_link: dict[str, str] = {}
        event_by_uid = {es.uid: es for es in bd.event_structures}

        # Structure nodes (loop/case/sequence/IPES/disable/event) are built by
        # registered per-kind handlers rather than an inlined if/elif — see
        # graph/builders/.
        build_ctx = GraphBuildContext(
            mixin=self,
            bd=bd,
            vi_name=vi_key,
            term_lookup=term_lookup,
            loop_by_uid=loop_by_uid,
            case_by_uid=case_by_uid,
            flatseq_by_uid=flatseq_by_uid,
            decompose_by_uid=decompose_by_uid,
            disable_by_uid=disable_by_uid,
            event_by_uid=event_by_uid,
            iuse_to_qname=iuse_to_qname or {},
            iuse_to_qpath=iuse_to_qpath,
            iuse_to_callee_key=iuse_to_callee_key or {},
            instance_call_uids=instance_call_uids or set(),
            poly_to_callee_key=poly_to_callee_key or {},
            iuse_refs=iuse_refs or {},
            shared_variable_links=shared_variable_links or {},
            shared_variable_failures=shared_variable_failures or [],
            type_map=type_map,
            fp=fp,
            ddo_to_fpdco=ddo_to_fpdco,
            param_wire_ends=param_wire_ends,
            vi_node_uids=vi_node_uids,
        )

        for node in bd.nodes:
            q_node_uid = self._qid(vi_key, node.uid)

            # Reference-style nodes (ctlRefConst / gRef / statVIRef) fully
            # resolve here — aliasing an FP terminal, adding a LocalVariable/
            # Constant node — then the loop skips normal node building. See
            # graph/builders/refs.py.
            ref_handler = REF_BUILD_HANDLERS.get(node.node_type)
            if ref_handler is not None and ref_handler.handle(
                node,
                q_node_uid,
                build_ctx,
            ):
                continue

            # Collect terminals, then resolve unknown indices by elimination
            raw_terms: list[tuple[str, Any, LVType | None]] = []
            for term_uid, t_info in bd.terminal_info.items():
                if t_info.parent_uid == node.uid:
                    lv_type = None
                    if t_info.parsed_type:
                        lv_type = self._enrich_type(t_info.parsed_type, vi_key)
                    raw_terms.append((term_uid, t_info, lv_type))

            # Get known terminal layout for index matching.
            # Same system for all node types: primitives, node_types, vilib SubVIs.
            # Primitive and node-type entries define every terminal of the
            # node; vi.lib entries list only the terminals callers were seen
            # using.
            primitive_terminals: list[PrimitiveTerminal] | None = None
            known_terminals: list[PrimitiveTerminal] | list[VITerminal] | None
            terminals_are_complete = True
            if isinstance(node, ParserPrimitiveNode) and node.prim_res_id:
                prim_resolved = self.primitive_catalog.resolve(
                    prim_id=node.prim_res_id,
                    node_slots={
                        (t_info.index, TerminalDirection.of(t_info.is_output))
                        for _, t_info, _ in raw_terms
                    },
                )
                if prim_resolved and prim_resolved.terminals:
                    primitive_terminals = prim_resolved.terminals
            if not primitive_terminals and node.node_type:
                nt_resolved = self.primitive_catalog.resolve_by_node_type(
                    node.node_type
                )
                if nt_resolved and nt_resolved.terminals:
                    primitive_terminals = nt_resolved.terminals
            known_terminals = primitive_terminals
            if not known_terminals and isinstance(node, SubVINode):
                # SubVI calls: look up vilib terminal layout
                vilib_r = self.vilib_catalog
                callee, variant = callee_keys(
                    node.node_type,
                    node.uid,
                    iuse_to_callee_key or {},
                    poly_to_callee_key or {},
                )
                vilib_vi = vilib_r.resolve_call(
                    self.catalog_path_of(
                        variant or callee, iuse_to_qpath.get(node.uid), vi_key
                    ),
                    node.poly_variant_name,
                    vi_name=node.name,
                )
                if vilib_vi and vilib_vi.terminals:
                    known_terminals = vilib_vi.terminals
                    terminals_are_complete = False

            # Resolve -1 indices by type+direction matching
            if known_terminals:
                self._resolve_terminal_indices(
                    [(t_info, lv_type) for _, t_info, lv_type in raw_terms],
                    known_terminals,
                )

            # Surface the resolved definition's terminal NAMES (primitives.json
            # / node-type / vilib) as a DISPLAY-ONLY label, keyed by the
            # (now-resolved) connector-pane index. Kept separate from ``name``
            # because ``name`` feeds codegen variable naming — this must not
            # change generated code. Feeds the connector-pane hover, the
            # <title> tooltip, and describe (real "x"/"y"/"difference" instead
            # of "terminal N"); the caller almost never labels a primitive's
            # terminals, so without this they are anonymous.
            # Names are used only when every terminal of this node fits the
            # definition (see graph/terminal_names.py); otherwise each terminal
            # keeps its bare index.
            known_names = catalog_terminal_names(
                [
                    NodeSlot(t_info.index, TerminalDirection.of(t_info.is_output))
                    for _, t_info, _ in raw_terms
                ],
                known_terminals or [],
                lists_every_terminal=terminals_are_complete,
                rank_of=_array_rank_lookup(
                    {t_info.index: lv_type for _, t_info, lv_type in raw_terms}
                ),
            )

            # Snapshot of term_lookup keys before this node registers any of
            # its own (raw_terms below, plus — for structures — the tunnel/
            # sRN terminals _build_structure_terminals registers during the
            # handler dispatch further down). Used after graph_node exists to
            # backfill parent_kind on exactly the entries this node added —
            # the node object isn't available yet at either registration site.
            _term_lookup_keys_before = set(term_lookup)

            node_terminals: list[Terminal] = []
            for term_uid, t_info, lv_type in raw_terms:
                q_term_uid = self._qid(vi_key, term_uid)
                terminal = Terminal(
                    id=q_term_uid,
                    index=t_info.index,
                    direction=TerminalDirection.of(t_info.is_output),
                    name=t_info.name,
                    display_name=t_info.name
                    or known_names.get(
                        (t_info.index, TerminalDirection.of(t_info.is_output))
                    ),
                    lv_type=lv_type,
                    inverted=t_info.inverted,
                    indexing_disabled=t_info.indexing_disabled,
                    dco_uid=t_info.dco_uid,
                    hidden=t_info.hidden,
                )
                node_terminals.append(terminal)

                term_lookup[term_uid] = WireEnd(
                    terminal_id=q_term_uid,
                    node_id=q_node_uid,
                    index=t_info.index,
                    name=t_info.name,
                )

            node_terminals.sort(key=lambda t: t.index)

            # Resolve node name. A specialized node_type (subset, aIndx, ...)
            # OWNS its name via its parser handler's display_name; only a
            # generic class="prim" node resolves its name from primResID. This
            # matters because some primResIDs are SHARED across XML classes
            # (e.g. 1516 = both Select for class="prim" and Array Subset for
            # class="subset", 1809 = both Array Size and Index Array), so a
            # prim_id lookup would mislabel the specialized node. Mirrors
            # codegen's node_type-first rule (codegen/nodes/primitive.py).
            node_name = node.name
            if (
                isinstance(node, ParserPrimitiveNode)
                and node.prim_res_id
                and node.node_type == "prim"
            ):
                resolved = self.primitive_catalog.resolve(prim_id=node.prim_res_id)
                if resolved:
                    node_name = resolved.name

            if not node_name and node.node_type:
                resolved_nt = self.primitive_catalog.resolve_by_node_type(
                    node.node_type
                )
                if resolved_nt:
                    node_name = resolved_nt.name

            # For older VIs the node has no label (pylabview cannot decode
            # binary textRec indices), so its name is the node type's generic one.
            # Fall back to the iUse UID → qualified name map from LIbd.
            if node.node_type in _SUBVI_CALL_NODE_TYPES:
                iuse_resolved = (iuse_to_qname or {}).get(node.uid)
                if iuse_resolved and not node.label:
                    node_name = iuse_resolved

            # Get description for SubVIs from vilib
            description = None
            if node.node_type in _SUBVI_CALL_NODE_TYPES and node_name:
                vilib_r = self.vilib_catalog
                callee, variant = callee_keys(
                    node.node_type,
                    node.uid,
                    iuse_to_callee_key or {},
                    poly_to_callee_key or {},
                )
                vi_entry = vilib_r.resolve_recorded(
                    self.catalog_path_of(
                        variant or callee, iuse_to_qpath.get(node.uid), vi_key
                    )
                )
                if vi_entry and vi_entry.description:
                    description = vi_entry.description

            # Determine what kind of graph node to create. SubVI calls, fBox,
            # and primitives/cpdArith/property/invoke all go through the
            # operation registry (subvi + fBox keyed; default = primitive);
            # loop/case/sequence/IPES go through the structure registry.
            graph_node: AnyGraphNode
            if node.node_type in STRUCTURE_BUILD_HANDLERS:
                # Loop / case / sequence / IPES — built by a registered
                # per-kind handler (graph/builders/structures.py). Shared
                # post-dispatch (nMux enrichment, g.add_node) is below.
                graph_node = STRUCTURE_BUILD_HANDLERS[node.node_type].build(
                    node,
                    node_name,
                    q_node_uid,
                    build_ctx,
                )
            else:
                # Non-structure node (formula box, primitive, cpdArith,
                # property/invoke) — built by a registered handler off the
                # ordinary node_terminals, else the default primitive handler.
                op_handler = NODE_BUILD_HANDLERS.get(
                    node.node_type,
                    DEFAULT_NODE_BUILD_HANDLER,
                )
                graph_node = op_handler.build(
                    node,
                    node_name,
                    q_node_uid,
                    node_terminals,
                    description,
                    build_ctx,
                )

            # IPES DVR / array border tiles (plain PrimitiveNodes, no field
            # shape): name each tile by its read/write role from the terminal
            # types -- the same single-source rename seam as the cluster border
            # node below, so "In Place Element" only survives as a fallback.
            border_name = inplace_border_name(
                graph_node.node_type or "",
                graph_node.terminals,
            )
            if border_name is not None:
                graph_node.name = border_name

            # Backfill parent_kind on every term_lookup entry this node just
            # registered for itself (see snapshot above) now that graph_node
            # exists. Covers both the raw per-node terminal loop and, for
            # structures, the tunnel/sRN terminals _build_structure_terminals
            # registered during handler dispatch.
            _new_term_lookup_keys = set(term_lookup) - _term_lookup_keys_before
            if _new_term_lookup_keys:
                _node_kind = _graph_node_to_op_kind(graph_node)
                for _t_uid in _new_term_lookup_keys:
                    _we = term_lookup[_t_uid]
                    if _we.parent_kind is None:
                        term_lookup[_t_uid] = _we.model_copy(
                            update={"parent_kind": _node_kind}
                        )

            # Mark nMux terminal roles (agg vs list) and field indices
            if isinstance(node, SelectNode):
                self._enrich_nmux_terminals(node, graph_node)
            # Outputs a node's input still holds (a field, an array element).
            mark_held_outputs(graph_node, primitive_terminals)
            if isinstance(node, SelectNode):
                if graph_node.node_type in ("decomposeClusterNode", "nMux"):
                    # The In Place Element cluster border node and the
                    # Bundle/Unbundle By Name node — both by name, direction
                    # read off the FIELD terminals just enriched above (same
                    # rule render.nodes.mux_display_name uses). Fixed here, at
                    # the one place every consumer (render header, describe,
                    # netlist) reads ``graph_node.name`` from.
                    renamed = bundle_unbundle_name(
                        graph_node.terminals,
                        by_name=True,
                    )
                    if renamed is not None:
                        graph_node.name = renamed

            # Feedback Node (hiddenFBNode master / slaveFBInputNode write side):
            # stash the master<->slave link + z^-N delay as node attributes so
            # queries/codegen can read feedback identity straight off the
            # graph (feedback_is_master / feedback_partner / feedback_delay /
            # feedback_output_bmps). The graph node itself stays a
            # GraphPrimitiveNode. See parser FeedbackNode.
            if isinstance(node, FeedbackNode):
                if node.link_uid:
                    feedback_master_by_link[node.link_uid] = q_node_uid
                g.add_node(
                    q_node_uid,
                    node=graph_node,
                    feedback_is_master=node.is_master,
                    feedback_partner=(
                        self._qid(vi_key, node.partner_uid)
                        if node.partner_uid
                        else None
                    ),
                    feedback_delay=node.delay_depth,
                    feedback_output_bmps=node.output_bmps,
                    feedback_other_terminals=tuple(node.other_terminals),
                )
                vi_node_uids.add(q_node_uid)
                continue

            if node.poser_uid:
                g.add_node(q_node_uid, node=graph_node, poser_uid=node.poser_uid)
            else:
                g.add_node(q_node_uid, node=graph_node)
            vi_node_uids.add(q_node_uid)

        # === 4. Set parent/frame on inner operation nodes ===
        # After all nodes are created, walk parser structures and stamp
        # containment info on the graph nodes they own.
        #
        # frame_owner maps each structure inner-node UID (operations AND the
        # per-frame sRN boundary nodes) to (structure_id, frame_key). It lets
        # us attribute *constants* to their frame below: a diagram constant
        # nested inside a frame carries an sRN as its terminal's parent_uid,
        # and that sRN is one of the frame's inner_node_uids.
        frame_owner: dict[str, tuple[str, str | int | None]] = {}

        def _stamp(uid: str, struct_id: str, key: str | int | None) -> None:
            frame_owner[uid] = (struct_id, key)
            q_uid = self._qid(vi_key, uid)
            if q_uid in g and "node" in g.nodes[q_uid]:
                inner_node = g.nodes[q_uid]["node"]
                inner_node.parent = struct_id
                inner_node.frame = key

        for loop in bd.loops:
            q_loop_uid = self._qid(vi_key, loop.uid)
            for uid in loop.inner_node_uids:
                _stamp(uid, q_loop_uid, None)
            # A Feedback Node whose initializer was moved onto this loop's
            # border: the master records that tunnel's two faces.
            for tunnel in loop.tunnels:
                master = feedback_master_by_link.get(tunnel.feedback_link_uid or "")
                if tunnel.tunnel_type == TUNNEL_CLASS_INIT_FEEDBACK and master:
                    g.nodes[master]["feedback_init_tunnel"] = (
                        self._qid(vi_key, tunnel.outer_terminal_uid),
                        self._qid(vi_key, tunnel.inner_terminal_uid),
                    )

        for cs in bd.case_structures:
            q_cs_uid = self._qid(vi_key, cs.uid)
            for idx, frame in enumerate(cs.frames):
                for uid in frame.inner_node_uids:
                    _stamp(uid, q_cs_uid, frame_key(frame, idx))

        for fs in bd.flat_sequences:
            q_fs_uid = self._qid(vi_key, fs.uid)
            for idx, frame in enumerate(fs.frames):
                for uid in frame.inner_node_uids:
                    _stamp(uid, q_fs_uid, str(idx))

        for ds in bd.decompose_structures:
            q_ds_uid = self._qid(vi_key, ds.uid)
            for uid in ds.inner_node_uids:
                _stamp(uid, q_ds_uid, None)

        for disable in bd.disable_structures:
            q_disable_uid = self._qid(vi_key, disable.uid)
            for idx, frame in enumerate(disable.frames):
                for uid in frame.inner_node_uids:
                    _stamp(uid, q_disable_uid, frame_key(frame, idx))

        for es in bd.event_structures:
            q_es_uid = self._qid(vi_key, es.uid)
            for idx, frame in enumerate(es.frames):
                for uid in frame.inner_node_uids:
                    _stamp(uid, q_es_uid, frame_key(frame, idx))

        # Attribute constants to the frame that contains them. A constant
        # wired inside a structure is a diagram constant whose output
        # terminal (keyed by the constant UID) is parented to the frame's
        # sRN boundary node. Map: constant -> its terminal's parent -> frame.
        for const in bd.constants:
            ct = bd.terminal_info.get(const.uid)
            if ct is None or ct.parent_uid not in frame_owner:
                continue
            q_const_uid = self._qid(vi_key, const.uid)
            if q_const_uid in g and "node" in g.nodes[q_const_uid]:
                struct_id, key = frame_owner[ct.parent_uid]
                cnode = g.nodes[q_const_uid]["node"]
                cnode.parent = struct_id
                cnode.frame = key

        # Attribute FP terminals (front-panel controls placed on a diagram
        # via an sRN — e.g. an Event Structure's registered event-source
        # control glyph) to the frame that contains THAT placement. Same
        # shape as the constants loop just above: the terminal's own
        # terminal_info.parent_uid points to the owning sRN, already stamped
        # into frame_owner by the loops above. FPTerminal isn't a GraphNode
        # (one FPTerminal is shared VI-wide, not one per placement — a
        # control can be referenced from multiple frames), so the
        # attribution is stamped directly on the Terminal rather than via
        # ``_stamp``. Without this, render/scene.py has no structural
        # signal for these terminals and falls back to inferring frame scope
        # from wire connectivity — which is wrong/absent for a control used
        # purely as an event source (no ordinary data wire into the frame),
        # making its glyph (and any wire touching it) render as always-
        # visible base content instead of scoped to its real frame.
        vi_terminal_by_id = {
            t.id: t for t in vi_node.terminals if isinstance(t, FPTerminal)
        }
        for fp_term in bd.fp_terminals:
            ct = bd.terminal_info.get(fp_term.uid)
            if ct is None or ct.parent_uid not in frame_owner:
                continue
            terminal = vi_terminal_by_id.get(self._qid(vi_key, fp_term.uid))
            if terminal is None:
                continue
            struct_id, key = frame_owner[ct.parent_uid]
            terminal.parent = struct_id
            terminal.frame = key

        # === 5. Register remaining terminal_info entries in term_lookup ===
        # Most tunnel/sRN terminals are already registered by
        # _build_structure_terminals. This catches any stragglers whose
        # parent is not a recognized graph node (e.g., orphan sRN
        # terminals not referenced by any tunnel).
        for term_uid, t_info in bd.terminal_info.items():
            if term_uid not in term_lookup:
                q_term_uid = self._qid(vi_key, term_uid)
                parent_uid = t_info.parent_uid
                q_parent_uid = self._qid(vi_key, parent_uid) if parent_uid else None
                effective_parent = q_parent_uid
                # If parent is not a graph node, find the structure
                # that contains it. Check both terminal lists and
                # parser structure inner_node_uids (catches sRNs
                # not referenced by tunnels).
                if q_parent_uid and q_parent_uid not in g:
                    # First: check structure terminal lists
                    for s_uid in vi_node_uids:
                        if s_uid not in g:
                            continue
                        snode = g.nodes[s_uid].get("node")
                        if isinstance(snode, StructureNode):
                            for st in snode.terminals:
                                if st.id == q_term_uid:
                                    effective_parent = s_uid
                                    break
                            if effective_parent == s_uid:
                                break
                    # Second: check parser structures for containment
                    if effective_parent == q_parent_uid:
                        for cs in bd.case_structures:
                            for frame in cs.frames:
                                if parent_uid in frame.inner_node_uids:
                                    effective_parent = self._qid(vi_key, cs.uid)
                                    break
                            if effective_parent != q_parent_uid:
                                break
                    if effective_parent == q_parent_uid:
                        for loop in bd.loops:
                            if parent_uid in loop.inner_node_uids:
                                effective_parent = self._qid(vi_key, loop.uid)
                                break
                    if effective_parent == q_parent_uid:
                        for fs in bd.flat_sequences:
                            for frame in fs.frames:
                                if parent_uid in frame.inner_node_uids:
                                    effective_parent = self._qid(vi_key, fs.uid)
                                    break
                            if effective_parent != q_parent_uid:
                                break
                    if effective_parent == q_parent_uid:
                        for ds in bd.decompose_structures:
                            if parent_uid in ds.inner_node_uids:
                                effective_parent = self._qid(vi_key, ds.uid)
                                break
                    if effective_parent == q_parent_uid:
                        for disable in bd.disable_structures:
                            for frame in disable.frames:
                                if parent_uid in frame.inner_node_uids:
                                    effective_parent = self._qid(
                                        vi_key,
                                        disable.uid,
                                    )
                                    break
                            if effective_parent != q_parent_uid:
                                break
                    if effective_parent == q_parent_uid:
                        for es in bd.event_structures:
                            for frame in es.frames:
                                if parent_uid in frame.inner_node_uids:
                                    effective_parent = self._qid(vi_key, es.uid)
                                    break
                            if effective_parent != q_parent_uid:
                                break

                owner_node_id = effective_parent or q_term_uid
                owner_node = g.nodes.get(owner_node_id, {}).get("node")
                term_lookup[term_uid] = WireEnd(
                    terminal_id=q_term_uid,
                    node_id=owner_node_id,
                    index=t_info.index,
                    name=t_info.name,
                    parent_kind=(
                        _graph_node_to_op_kind(owner_node) if owner_node else None
                    ),
                )

        # === 6. Add edges (wires) ===
        for wire in bd.wires:
            src_end = term_lookup.get(wire.from_term)
            dst_end = term_lookup.get(wire.to_term)

            if src_end is None:
                q_from = self._qid(vi_key, wire.from_term)
                src_end = WireEnd(
                    terminal_id=q_from,
                    node_id=q_from,
                )
            if dst_end is None:
                q_to = self._qid(vi_key, wire.to_term)
                dst_end = WireEnd(
                    terminal_id=q_to,
                    node_id=q_to,
                )

            g.add_edge(
                src_end.node_id,
                dst_end.node_id,
                source=src_end,
                dest=dst_end,
                vi=vi_key,
                description=wire.description,
            )

        # === 7. Connect SubVI call terminals to callee FP terminals ===
        # Callees are already loaded (topological order), so their FP
        # terminals are in the graph. Create edges so types propagate — and copy
        # each callee's connector-pane control label onto the call terminal so
        # hovers read real names, not "terminal N". Runs whenever there are SubVI
        # call nodes: ``_connect_subvi_calls`` finds each callee by the call
        # node's recorded ``callee_key``.
        self._connect_subvi_calls(vi_key, vi_node_uids)

        # === 8. Propagate types through wires and re-match indices ===
        # Now follows edges ACROSS VI boundaries too.
        self._propagate_types_and_rematch(g, vi_node_uids)

        # === Populate first-class FORWARD containment (children) ===
        # ``parent`` (set in step 4) is the authoritative back-link. Build the
        # forward adjacency ONCE here so consumers read a container's children
        # in O(1) instead of scanning the whole VI's node set every call (see
        # GraphManager._get_children_of). Order by _node_order_key — byte-
        # identical to the order that scan returned, so codegen/netlist output
        # is unchanged. Parent-less nodes are the root diagram's children and
        # hang off the VINode (keyed by vi_key). Pure containment; the render
        # layer applies zPlaneList PAINT order on top (a draw concern that never
        # enters the graph).
        children_by_parent: dict[str, list[str]] = {}
        for uid in vi_node_uids:
            gnode = g.nodes.get(uid, {}).get("node")
            if gnode is None:
                continue
            parent_id = gnode.parent if gnode.parent else vi_key
            if parent_id == uid:
                continue  # never self-parent
            children_by_parent.setdefault(parent_id, []).append(uid)
        for parent_id, kids in children_by_parent.items():
            pnode = g.nodes.get(parent_id, {}).get("node")
            if pnode is not None:
                pnode.children = sorted(kids, key=_node_order_key)

        # Store per-VI node index
        self._vi_nodes[vi_key] = vi_node_uids

        # Populate terminal ownership from term_lookup
        for _raw_tid, wire_end in term_lookup.items():
            self._term_to_node[wire_end.terminal_id] = wire_end.node_id

    def _front_panel_only_terminal(
        self,
        vi_key: str,
        ctrl: ParsedFPControl,
        conpane: ParsedConnectorPane | None,
        tab_index: int | None,
    ) -> FPTerminal:
        """The off-pane interface terminal of a front-panel control that has no
        block-diagram terminal. Its id is the control's own front-panel uid
        (``fp``-prefixed: that numbering is separate from the block diagram's)."""
        lv_type: LVType | None = None
        if ctrl.lv_type is not None and not (
            ctrl.lv_type.underlying_type or ""
        ).startswith("TypeID"):
            lv_type = self._enrich_type(_lvtype_to_parsed(ctrl.lv_type), vi_key)
        if lv_type is None:
            lv_type = control_type_to_lvtype(ctrl.control_type)
        lv_type = _control_ring_type(lv_type, ctrl)
        lv_type = self.with_class_levels(lv_type)
        default_value, default_structured = default_for(ctrl, lv_type)
        return FPTerminal(
            id=self._qid(vi_key, f"fp{ctrl.uid}"),
            index=None,
            direction=TerminalDirection.of(ctrl.is_indicator),
            name=ctrl.name,
            lv_type=lv_type,
            is_indicator=ctrl.is_indicator,
            is_public=False,
            caption=ctrl.caption,
            caption_visible=ctrl.caption_visible,
            unit_label=ctrl.unit_label,
            unit_label_visible=ctrl.unit_label_visible,
            starts_hidden=ctrl.starts_hidden,
            enable_state=ctrl.starting_enable_state,
            mechanical_action=ctrl.mechanical_action,
            default_matches_typedef=ctrl.default_matches_typedef,
            key_bindings=ctrl.key_bindings,
            element_control_type=ctrl.element_control_type,
            element_mechanical_action=ctrl.element_mechanical_action,
            fp_dco_uid=ctrl.uid,
            tab_index=tab_index,
            control_type=ctrl.control_type,
            default_value=default_value,
            default_structured=default_structured,
            default_is_type_default=ctrl.default_is_type_default,
            unwritable=ctrl.unwritable,
            enum_values=ctrl.enum_values,
            undecoded_strings=ctrl.undecoded_strings,
            description=ctrl.description,
            starting_properties=ctrl.starting_properties,
        )

    def _connect_subvi_calls(
        self,
        vi_key: str,
        vi_node_uids: set[str],
    ) -> None:
        """Create dataflow edges from SubVI call terminals to callee FP terminals.

        Callees are already in the graph (topological load order).
        Match by terminal index. Types then propagate across VI boundaries
        through normal wire-following — no special cross-VI logic needed.
        """
        g = self._graph
        for nid in vi_node_uids:
            gnode = g.nodes.get(nid, {}).get("node")
            if not isinstance(gnode, VINode) or gnode.id == vi_key:
                continue
            self._connect_subvi_call(gnode)

    def _connect_subvi_call(self, gnode: VINode) -> None:
        """Connect one SubVI call to the VI it calls (``VINode.interface_key``)
        and copy the callee's description, ownership chain, terminal names and
        types onto the call."""
        g = self._graph
        nid = gnode.id
        # callByRefNode excluded — callee is runtime-determined, no static
        # enrichment possible. Only iUse/polyIUse/dynIUse/callParentDynIUse.
        if gnode.node_type not in _STATIC_SUBVI_CALL_NODE_TYPES:
            return

        # The callee is the VI the caller recorded for this call. A call that
        # records none gets no edge.
        callee_name = gnode.interface_key
        if callee_name is None or callee_name not in g:
            return

        callee_node = g.nodes[callee_name].get("node")
        if not isinstance(callee_node, VINode):
            return

        # A SubVI call node has no documentation of its own — carry the
        # callee VI's description onto it so its hover help panel shows what
        # the SubVI does (same enrich-from-callee pattern as terminal names).
        if not gnode.description and callee_node.description:
            gnode.description = callee_node.description
        # ...and the callee's OWNERSHIP CHAIN (from the callee's own <LIBN>),
        # so a SubVI-CALL label can show ``Class.lvclass:method`` — the whole
        # point of qualifying two classes' same-named methods.
        if not gnode.owning_libraries and callee_node.owning_libraries:
            gnode.owning_libraries = list(callee_node.owning_libraries)

        # Build callee terminal lookup: (index, direction) → Terminal
        callee_term_map: dict[tuple[int, str], Any] = {}
        for t in callee_node.terminals:
            if t.index is not None and t.index >= 0:
                callee_term_map[(t.index, t.direction)] = t

        # Connect matching terminals and enrich caller from callee
        matched_callee: set[str] = set()
        # First pass: match terminals with known indices
        for call_term in gnode.terminals:
            if call_term.index is None or call_term.index < 0:
                continue
            callee_key = (call_term.index, call_term.direction)
            callee_t = callee_term_map.get(callee_key)
            if callee_t:
                matched_callee.add(callee_t.id)

        for call_term in gnode.terminals:
            callee_t = None
            if call_term.index is not None and call_term.index >= 0:
                callee_t = callee_term_map.get((call_term.index, call_term.direction))
            else:
                # idx=-1: match by elimination — find unmatched callee
                # terminal with same direction
                unmatched = [
                    t
                    for (_, d), t in callee_term_map.items()
                    if d == call_term.direction and t.id not in matched_callee
                ]
                if len(unmatched) == 1:
                    callee_t = unmatched[0]
                    call_term.index = callee_t.index

            if not callee_t:
                continue
            matched_callee.add(callee_t.id)

            # Enrich: copy name and type from callee FP terminal
            if not call_term.name and callee_t.name:
                call_term.name = callee_t.name
            if not call_term.lv_type and callee_t.lv_type:
                call_term.lv_type = callee_t.lv_type
            elif (
                call_term.lv_type
                and callee_t.lv_type
                and not is_void_slot(call_term.lv_type)
                and call_term.lv_type.kind == callee_t.lv_type.kind
                and not call_term.lv_type.fields
                and callee_t.lv_type.fields
            ):
                call_term.lv_type.fields = callee_t.lv_type.fields

            # Create dataflow edge
            src_we = WireEnd(
                terminal_id=call_term.id,
                node_id=nid,
                index=call_term.index,
                name=call_term.name,
                parent_kind=_graph_node_to_op_kind(gnode),
            )
            dst_we = WireEnd(
                terminal_id=callee_t.id,
                node_id=callee_name,
                index=call_term.index,
                name=callee_t.name,
                parent_kind=_graph_node_to_op_kind(callee_node),
            )
            if call_term.direction == "input":
                g.add_edge(nid, callee_name, source=src_we, dest=dst_we)
            else:
                g.add_edge(callee_name, nid, source=dst_we, dest=src_we)

    @staticmethod
    def _resolve_terminal_indices(
        raw_terms: list[tuple[Any, LVType | None]],
        known_terminals: list,
    ) -> None:
        """Resolve -1 indices. Direct match by type+direction or bust.

        For each unresolved parser terminal: find the ONE resolver
        terminal with matching direction AND type category. If exactly
        one match, assign. Otherwise leave -1.
        """
        assigned_indices: set[int] = set()
        for t_info, _ in raw_terms:
            if t_info.index >= 0:
                assigned_indices.add(t_info.index)

        for t_info, lv_type in raw_terms:
            if t_info.index >= 0:
                continue
            if not lv_type or not lv_type.underlying_type:
                continue

            prim_dir = TerminalDirection.of(t_info.is_output)
            cat = _lv_type_category(lv_type.underlying_type, lv_type.kind)
            if cat in ("unknown", "void"):
                continue

            # Find resolver terminals: same direction, same type, not taken.
            # "polymorphic" matches any parser category.
            matches = [
                pt
                for pt in known_terminals
                if pt.direction == prim_dir
                and pt.index not in assigned_indices
                and (pt.type == cat or pt.type == "polymorphic")
            ]

            if len(matches) == 1:
                t_info.index = matches[0].index
                assigned_indices.add(matches[0].index)
            else:
                # Check for expandable terminal — all unresolved terminals of
                # matching type map to the expandable slot's index
                expandable = [
                    pt
                    for pt in known_terminals
                    if pt.direction == prim_dir
                    and getattr(pt, "expandable", False)
                    and (pt.type == cat or pt.type == "polymorphic")
                ]
                if len(expandable) == 1:
                    t_info.index = expandable[0].index
                    # Don't add to assigned — expandable can be reused

    def _propagate_types_and_rematch(
        self,
        g: nx.MultiDiGraph,
        vi_node_uids: set[str],
    ) -> None:
        """Propagate types through wires, then re-match -1 index terminals.

        Same pattern as name resolution — follow the graph for types.
        """
        # Resolve each wire's (src_term, dst_term) pair ONCE, via a per-node
        # {terminal_id: terminal} index (O(1)), then run the type-propagation
        # fixpoint over that flat list. The terminal *objects* are stable — only
        # their .lv_type mutates — so resolving once is safe. The old code
        # re-walked g.edges() AND linearly scanned node.terminals on every pass
        # (O(passes x edges x terminals), the profile's ~820K generator calls);
        # this is O(edges) to resolve + O(passes x edges) cheap attribute checks.
        node_terms: dict[str, dict[str, Terminal]] = {}

        def _term(node_id: str, term_id: str) -> Terminal | None:
            idx = node_terms.get(node_id)
            if idx is None:
                node = g.nodes.get(node_id, {}).get("node")
                idx = {t.id: t for t in node.terminals} if node else {}
                node_terms[node_id] = idx
            return idx.get(term_id)

        # Scope to THIS VI's wires (out-edges of its own nodes), not the whole
        # shared graph. The old `g.edges()` rescanned EVERY loaded VI's edges on
        # every per-VI call — O(VIs x total_edges), the super-linear cost that
        # made a 487-VI build 11x a 106-VI one. Intra-VI wires have both ends in
        # vi_node_uids, so out-edges of vi_node_uids cover this VI's wires exactly
        # once; other VIs' wires were already propagated in their own calls.
        # A terminal on an ordinary subVI call's connector pane is the type the
        # called VI declares; a call of an embedded instance (a malleable VI)
        # takes the wired types, so only the ordinary call's terminals are kept.
        declared: set[int] = set()

        def _keeps_declared_type(node_id: str) -> bool:
            node = g.nodes.get(node_id, {}).get("node")
            return (
                isinstance(node, VINode)
                and node.id != node.vi_path
                and not node.is_embedded_instance
            )

        pairs: list[tuple[Terminal, Terminal]] = []
        for nid in vi_node_uids:
            for _u, _v, _k, d in g.out_edges(nid, data=True, keys=True):
                src = d.get("source")
                dst = d.get("dest")
                if not src or not dst:
                    continue
                src_term = _term(src.node_id, src.terminal_id)
                dst_term = _term(dst.node_id, dst.terminal_id)
                if src_term is not None and dst_term is not None:
                    pairs.append((src_term, dst_term))
                    for end, term in ((src, src_term), (dst, dst_term)):
                        if _keeps_declared_type(end.node_id):
                            declared.add(id(term))

        # Propagate: if one side of a wire has lv_type and the other doesn't
        changed = True
        while changed:
            changed = False
            for src_term, dst_term in pairs:
                if src_term.lv_type and not dst_term.lv_type:
                    dst_term.lv_type = src_term.lv_type
                    changed = True
                elif dst_term.lv_type and not src_term.lv_type:
                    src_term.lv_type = dst_term.lv_type
                    changed = True
                # A wire is one value: a cluster of the error cluster's shape
                # joined to the error cluster is the error cluster.
                elif (
                    taker := _error_identity_taker(src_term, dst_term, declared)
                ) is not None:
                    source = dst_term if taker is src_term else src_term
                    taker.lv_type = source.lv_type
                    changed = True
                # Both have type but one has fields and the other doesn't:
                # enrich the incomplete side (same wire = same type)
                elif (
                    src_term.lv_type
                    and dst_term.lv_type
                    and src_term.lv_type.kind
                    == dst_term.lv_type.kind
                    == LVTypeKind.CLUSTER
                ):
                    src_type, dst_type = src_term.lv_type, dst_term.lv_type
                    # A wire is one value: a cluster saved without its typedef
                    # on one end (a Bundle's output, an unlinked copy) is the
                    # typedef the other end names, so both ends write and read
                    # it the same way (an attribute object, not a tuple).
                    if (
                        id(src_term) not in declared
                        and dst_type.typedef_name
                        and not src_type.typedef_name
                        and not src_type.classname
                        and len(src_type.fields or ()) == len(dst_type.fields or ())
                        and src_type.fields
                    ):
                        src_term.lv_type = dst_type
                        changed = True
                    elif (
                        id(dst_term) not in declared
                        and src_type.typedef_name
                        and not dst_type.typedef_name
                        and not dst_type.classname
                        and len(src_type.fields or ()) == len(dst_type.fields or ())
                        and dst_type.fields
                    ):
                        dst_term.lv_type = src_type
                        changed = True
                    elif src_term.lv_type.fields and not dst_term.lv_type.fields:
                        dst_term.lv_type.fields = src_term.lv_type.fields
                        changed = True
                    elif dst_term.lv_type.fields and not src_term.lv_type.fields:
                        src_term.lv_type.fields = dst_term.lv_type.fields
                        changed = True

        # Re-match: for nodes with -1 index terminals, retry elimination
        # now that type propagation has filled in more lv_types
        for nid in vi_node_uids:
            gnode = g.nodes.get(nid, {}).get("node")
            if not gnode:
                continue
            if not any(t.index == -1 for t in gnode.terminals):
                continue

            prim_terminals = None
            if hasattr(gnode, "prim_id") and gnode.prim_id:
                prim_resolved = self.primitive_catalog.resolve(
                    prim_id=gnode.prim_id,
                    node_slots={(t.index, t.direction) for t in gnode.terminals},
                )
                if prim_resolved and prim_resolved.terminals:
                    prim_terminals = prim_resolved.terminals

            if not prim_terminals:
                continue

            # Build fake raw_terms for elimination
            fake_terms = []
            for t in gnode.terminals:
                fake_ti = SimpleNamespace(
                    index=t.index,
                    is_output=t.direction == "output",
                )
                fake_terms.append(("", fake_ti, t.lv_type))

            self._resolve_terminal_indices(fake_terms, prim_terminals)

            # Apply resolved indices back
            for (_, fake_ti, _), t in zip(fake_terms, gnode.terminals):
                if t.index == -1 and fake_ti.index >= 0:
                    t.index = fake_ti.index

    _INPUT_TUNNEL_TYPES = frozenset(
        {
            "lSR",
            "lMax",
            "parForWorkers",
            "lpTun",
            TUNNEL_CLASS_CASE_SEL,
            "seqTun",
            "flatSeqTun",
        }
    )

    def _build_structure_terminals(
        self,
        bd: ParsedBlockDiagram,
        parser_tunnels: list[Tunnel],
        structure_uid: str,
        term_lookup: dict[str, WireEnd],
        vi_key: str = "",
        case_frames: list[CaseFrame] | None = None,
    ) -> list[Terminal]:
        """Build Terminal list for a StructureNode from its tunnels and sRN nodes.

        Each parser tunnel creates TWO Terminal objects:
        - Outer terminal (boundary="outer")
        - Inner terminal (boundary="inner")

        Also maps sRN-owned terminals to the structure and creates
        internal edges (self-loops) on the graph for:
        - Tunnel outer<->inner connections
        - sRN input->output pairings

        For case structures, a single outer tunnel has one inner tunnel
        PER FRAME (parser_tunnels lists them grouped by outer_terminal_uid,
        in frame order — see case.py::_extract_case_tunnels). When
        case_frames is provided, each inner TunnelTerminal is stamped with
        the ``frame_key`` of the frame it belongs to, correlated
        positionally: the Nth tunnel entry sharing an outer_terminal_uid
        belongs to case_frames[N]. This lets renderers exclude tunnel wires
        belonging to hidden frames.

        Returns the complete terminal list for the StructureNode.
        """
        g = self._graph
        structure_terminals: list[Terminal] = []
        seen_uids: set[str] = set()
        # Per-outer-tunnel-uid occurrence counter, used to correlate each
        # case-structure inner tunnel to its owning frame by position.
        outer_tunnel_position: dict[str, int] = {}

        # Collect known parser node UIDs for sRN detection
        known_node_uids = {n.uid for n in bd.nodes}

        # --- 1. Build terminals from tunnel mappings ---
        for tunnel in parser_tunnels:
            outer_uid = tunnel.outer_terminal_uid
            inner_uid = tunnel.inner_terminal_uid
            ttype = tunnel.tunnel_type

            if not outer_uid or not inner_uid:
                continue

            outer_ti = bd.terminal_info.get(outer_uid)
            inner_ti = bd.terminal_info.get(inner_uid)

            # Determine direction from terminal_info, not tunnel type.
            # selTun tunnels are bidirectional — direction depends on instance.
            # If outer is_output=False, data flows IN (outer receives from outside).
            # If outer is_output=True, data flows OUT (outer sends to outside).
            if outer_ti:
                is_input_tunnel = not outer_ti.is_output
            else:
                is_input_tunnel = ttype in self._INPUT_TUNNEL_TYPES

            q_outer_uid = self._qid(vi_key, outer_uid)
            q_inner_uid = self._qid(vi_key, inner_uid)

            # Direction-normalize the loop-tunnel mode now that direction is
            # known (the parser sees only the file's flags, not which way data
            # flows). An INPUT tunnel is auto-index (INDEXING) or no-indexing
            # (PASSTHROUGH) only -- it has no last-value/concatenate/conditional
            # semantics (those are output-only), so re-label its "indexing off"
            # LAST_VALUE as PASSTHROUGH and clear conditional. An OUTPUT tunnel
            # with indexing off is LAST_VALUE however the file spelled it (it
            # may omit the indexing record that tells the parser LAST_VALUE).
            tun_mode = tunnel.mode
            tun_conditional = tunnel.conditional
            tun_condition = tunnel.condition_terminal_uid
            if is_input_tunnel and ttype == "lpTun":
                if tun_mode == TunnelMode.LAST_VALUE:
                    tun_mode = TunnelMode.PASSTHROUGH
                tun_conditional = False
                tun_condition = None
            elif ttype == "lpTun" and tun_mode == TunnelMode.PASSTHROUGH:
                tun_mode = TunnelMode.LAST_VALUE
            q_condition = self._qid(vi_key, tun_condition) if tun_condition else None

            # Outer terminal
            outer_lv_type = None
            if outer_ti and outer_ti.parsed_type:
                outer_lv_type = self._enrich_type(outer_ti.parsed_type, vi_key)

            outer_terminal = TunnelTerminal(
                id=q_outer_uid,
                index=outer_ti.index if outer_ti else 0,
                direction=TerminalDirection.of(not is_input_tunnel),
                name=outer_ti.name if outer_ti else None,
                lv_type=outer_lv_type,
                tunnel_type=ttype,
                boundary="outer",
                paired_id=q_inner_uid,
                mode=tun_mode,
                conditional=tun_conditional,
                condition_terminal=q_condition,
                sr_initialized=tunnel.sr_initialized,
                sr_stack_depth=tunnel.sr_stack_depth,
            )
            if outer_uid not in seen_uids:
                structure_terminals.append(outer_terminal)
                seen_uids.add(outer_uid)

            # Inner terminal
            inner_lv_type = None
            if inner_ti and inner_ti.parsed_type:
                inner_lv_type = self._enrich_type(inner_ti.parsed_type, vi_key)

            # Correlate this inner tunnel to its owning case frame by
            # position: the Nth inner tunnel for a given outer_uid belongs
            # to case_frames[N] (see docstring above).
            inner_frame: str | int | None = None
            if case_frames is not None:
                position = outer_tunnel_position.get(outer_uid, 0)
                outer_tunnel_position[outer_uid] = position + 1
                if position < len(case_frames):
                    inner_frame = frame_key(case_frames[position], position)

            # Inner direction is opposite of outer for data flow
            inner_terminal = TunnelTerminal(
                id=q_inner_uid,
                index=inner_ti.index if inner_ti else 0,
                direction=TerminalDirection.of(is_input_tunnel),
                name=inner_ti.name if inner_ti else None,
                lv_type=inner_lv_type,
                tunnel_type=ttype,
                boundary="inner",
                paired_id=q_outer_uid,
                frame=inner_frame,
                frame_position=tunnel.frame_position,
                mode=tun_mode,
                conditional=tun_conditional,
                condition_terminal=q_condition,
                sr_initialized=tunnel.sr_initialized,
                sr_stack_depth=tunnel.sr_stack_depth,
            )
            if inner_uid not in seen_uids:
                structure_terminals.append(inner_terminal)
                seen_uids.add(inner_uid)

            # Register both in term_lookup pointing to structure node
            outer_end = WireEnd(
                terminal_id=q_outer_uid,
                node_id=structure_uid,
                index=outer_ti.index if outer_ti else None,
                name=outer_ti.name if outer_ti else None,
            )
            inner_end = WireEnd(
                terminal_id=q_inner_uid,
                node_id=structure_uid,
                index=inner_ti.index if inner_ti else None,
                name=inner_ti.name if inner_ti else None,
            )
            term_lookup[outer_uid] = outer_end
            term_lookup[inner_uid] = inner_end

            # Create internal edge (self-loop) outer<->inner
            if is_input_tunnel:
                # Data flows in: outer -> inner
                g.add_edge(
                    structure_uid,
                    structure_uid,
                    source=outer_end,
                    dest=inner_end,
                    tunnel_type=ttype,
                    vi=vi_key,
                )
            else:
                # Data flows out: inner -> outer
                g.add_edge(
                    structure_uid,
                    structure_uid,
                    source=inner_end,
                    dest=outer_end,
                    tunnel_type=ttype,
                    vi=vi_key,
                )

        # --- 2. Register sRN-owned terminals on the structure ---
        # An sRN is an EXECUTION CLUMP (LabVIEW's scheduler grouping), not a
        # tunnel holder — it aggregates unrelated terminals (real tunnel sides,
        # FP control/indicator terminals, constants, event stubs) that merely
        # run together. Terminals not already registered are added so their
        # signal wiring resolves. We deliberately do NOT re-pair clump terminals
        # by index: the exact inner<->outer tunnel pass-throughs were already
        # built from parser_tunnels' explicit uid pairs in section 1, and an
        # sRN's index collisions are meaningless (they fabricated type-mismatched
        # edges — String->Boolean, Refnum->Boolean — that don't exist in the VI).

        # Extract raw UID from qualified UID for srn_to_structure lookup
        raw_structure_uid = (
            structure_uid.split("::")[-1] if "::" in structure_uid else structure_uid
        )

        all_srn_parents: set[str] = set()
        for uid, ti in bd.terminal_info.items():
            if ti.parent_uid and ti.parent_uid not in known_node_uids:
                # Scope to sRNs belonging to THIS structure
                srn_in_scope = (
                    not bd.srn_to_structure
                    or bd.srn_to_structure.get(ti.parent_uid) == raw_structure_uid
                )
                if srn_in_scope:
                    all_srn_parents.add(ti.parent_uid)

        for srn_uid in all_srn_parents:
            # Collect all terminals owned by this sRN
            srn_terms = [
                (uid, ti)
                for uid, ti in bd.terminal_info.items()
                if ti.parent_uid == srn_uid
            ]

            # Add sRN terminals to structure — but skip ones already
            # registered (constants, FP terminals have their own nodes)
            for uid, ti in srn_terms:
                if uid in seen_uids or uid in term_lookup:
                    continue
                seen_uids.add(uid)

                q_uid = self._qid(vi_key, uid)
                lv_type = None
                if ti.parsed_type:
                    lv_type = self._enrich_type(ti.parsed_type, vi_key)

                structure_terminals.append(
                    Terminal(
                        id=q_uid,
                        index=ti.index,
                        direction=TerminalDirection.of(ti.is_output),
                        name=ti.name,
                        lv_type=lv_type,
                        hidden=ti.hidden,
                    )
                )

                term_lookup[uid] = WireEnd(
                    terminal_id=q_uid,
                    node_id=structure_uid,
                    index=ti.index,
                    name=ti.name,
                )

        return structure_terminals
