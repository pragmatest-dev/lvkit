"""Reconstruct a renderable ``NetlistModule`` from parsed lvnet text.

This is the REVERSE of ``render_lvnet``: ``lvnet_parse.parse_lvnet`` turns
text into a ``ParsedLvnet`` tree; this module turns that tree back into a
``NetlistModule`` such that re-rendering it (``render_lvnet(module,
verbose=True)``) reproduces the SAME text byte-for-byte -- the "Element 4"
losslessness gate:

    render_lvnet(reconstruct_module(parse_lvnet(T)), verbose=True) == T

The model rebuilt this way is compared with the original field by field
(``netlist_compare.compare_models``): the verbose text must be enough to
rebuild a full, RENDER-EQUIVALENT model. Fields ``render_lvnet`` never reads (a scope's
``NetlistFeedback.uid``, ...) do NOT need to match the original model --
this module is free to invent any value for those. Phase 3 changes this for
the fields that DO drive the text: ``NetlistInstance.uid``/
``NetlistConstant.uid``/``NetlistScope.uid`` (a local-variable instance's own
``uid`` included, now that its ``read``/``write`` declaration carries a real
``<handle>`` too) are now recovered FROM the handle/net text (the node's real
BD uid), not minted fresh -- see "Handles" below.

See ``docs/_internal/design/netlist-language.md`` §9 (handle/net
derivation) and §10 (types) for the grammar this reverses, and
``netlist.py``'s ``render_lvnet``/``_assign_lvnet_handles``/
``_render_lvnet_types`` for exactly what must be re-derived:

- **Handles**: a ``subvi`` / ``function`` HANDLE is its name and the node's own
  stable BD uid, ``'<name>'#<uid>`` (``lvnet_handles``). Every other kind's is its
  display ``name`` (extension stripped, despaced) plus that uid
  (``<base>_<uid>``, ``_assign_lvnet_handles``). We already
  HAVE the handle text in every
  declaration (``ParsedNode.handle`` / ``ParsedConstant.handle``), so
  instead of trying to re-derive a name that happens to hash to the same
  handle, we go the other way: recover ``name``/``uid`` FROM the handle
  text (see ``_derive_instance_name``/``_handle_base_and_suffix``), then
  thread that identity through a handle -> identity map (``HandleTarget``,
  built by ``_index_handles`` in one pass over the WHOLE body before any
  terminal is resolved) so every ``<handle>::<terminal>`` reference
  elsewhere resolves to the identical ``uid`` the declaration itself
  carries (via ``NodeTerminal.node_uid``) -- which is all
  ``_assign_lvnet_handles``/``_render_lvnet_source`` need to re-derive the
  SAME handle string on the way back out. This also recovers the node's
  REAL identity: the reconstructed ``NetlistInstance.uid`` is the same BD
  uid the original graph carried, not a fresh mint.
- **Structural nets** (``case-structure#UID::outK``, ``while-loop#UID::shiftK``,
  ``for-loop#UID::outK``, ``flat-sequence#UID::outK``, ...): read into a
  ``StructureTerminal`` (the structure's uid, the kind of border and its
  ordinal); a Feedback Node's ``fbK`` is its handle, resolved through
  ``HandleTarget.is_feedback``.
- **Structure identity**: a structure's own real BD ``uid`` (``NetlistScope.uid``)
  is the uid of its header's handle (``ParsedScope.uid``).
- **Types**: a real ``LVType`` is reconstructed for a terminal's type text
  ONLY when doing so is both possible (the text is a bare name resolvable
  through the ``types:`` section, an array/refnum wrapper around one, or an
  anonymous ``Cluster{ f : <type> }`` / ``enum{m = 2}`` spelled inline) and
  SELF-CONSISTENT (``_lvnet_type_inline`` of the rebuilt type reproduces the
  exact text) -- see ``_maybe_attach_lvtype``. This
  seeds ``_collect_lvnet_named_types`` so the ``types:`` section re-renders; every
  other terminal keeps ``lv_type=None`` and renders straight from its
  captured text, which is already byte-correct on its own.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Mapping
from dataclasses import replace

from ..dotnet_types import DotNetType
from ..models import (
    DisableStructureKind,
    LVType,
    LVTypeKind,
)
from ..parser.constants import (
    FREE_LABEL_CLASS,
    NODE_CLASS_CTL_REF_CONST,
    NODE_CLASS_EVENT_DATA_NODE,
    NODE_CLASS_EXPRESSION,
    NODE_CLASS_FORMULA,
    NODE_CLASS_GREF,
    NODE_CLASS_INVOKE_NODE,
    NODE_CLASS_PROP_NODE,
)
from ..parser.node_types import get_display_name
from .border_kind import BorderKind
from .interface_order import WiringRequirement
from .lvnet_drives import terminal_type
from .lvnet_event_write import registration_rows_of
from .lvnet_front_panel_line import PaneFields, pane_fields
from .lvnet_front_panel_section import ParsedBoundaryTerminal
from .lvnet_grammar import (
    _LVNET_INSTANCE_KEYWORDS,
    _LVNET_SETTINGS_ONLY_KINDS,
    _LVNET_UNWIRED_KEYWORD,
    _LVNET_VARIABLE_KINDS,
)
from .lvnet_handles import (
    control_reference_text,
    feedback_handle_text,
    opens_kind_handle,
    read_constant_handle,
    read_kind_handle,
    read_structure_handle,
    require_name_handle,
)
from .lvnet_node_settings import (
    instance_fields,
    reference_input_type,
    stored_class_read,
)
from .lvnet_node_target import (
    read_control_target,
    read_global_target,
    read_shared_target,
)
from .lvnet_parse import (
    _KIND_HANDLE_KEYWORDS,
    _NAME_HANDLE_KEYWORDS,
    ParsedBodyItem,
    ParsedConstant,
    ParsedControlRead,
    ParsedFeedback,
    ParsedIndicatorDrive,
    ParsedLvnet,
    ParsedNode,
    ParsedScope,
)
from .lvnet_reconstruct_common import (
    DESCRIPTIONS_KEY,
    TYPES_KEY,
    HandleTarget,
    LvnetReconstructError,
    check_shared_references,
    control_terminal_uid,
    parse_pane_default,
    parse_source_token,
    read_declared_value,
    referenced_terminals,
    require_netref,
    structure_terminal,
    unwired_default,
)
from .lvnet_reconstruct_events import read_event
from .lvnet_reconstruct_front_panel import (
    check_control_reads,
    claim_indicator_drives,
    control_reads,
    indicator_drive_output,
    indicator_type_key,
    mark_read_outputs,
    placed_drives,
)
from .lvnet_reconstruct_scopes import (
    case_outputs,
    check_outputs_declared,
    check_sequence_local_frames,
    declared_tunnel_types,
    event_outputs,
    loop_outputs,
    scope_terminals,
    selector_source,
    sequence_outputs,
)
from .lvnet_reconstruct_slots import unused_slots, uses_entry_patterns
from .lvnet_subdiagram import disable_frame_fields
from .lvnet_terminal_line import terminal_names
from .lvnet_type_read import TypeTable, typedef_paths
from .lvnet_uses_block import ParsedDependency
from .netlist import (
    BoundaryOutput,
    ConnectorPane,
    ConnectorPaneTerminal,
    DefaultValue,
    DependencyKind,
    NetlistBoundaryInput,
    NetlistConstant,
    NetlistDependency,
    NetlistFeedback,
    NetlistFrame,
    NetlistInstance,
    NetlistInstanceKind,
    NetlistItem,
    NetlistModule,
    NetlistOutput,
    NetlistScope,
    NetlistTerminalBinding,
)
from .netlist_models import (
    FEEDBACK_ENABLE_TYPE,
    ExpressViSettings,
    ForLoopSettings,
    FrameOutputDrive,
    InvokeNodeSettings,
    NetlistControlRead,
    NetlistIndicatorDrive,
    NetlistPropertyAccess,
    NetRef,
    NodeTerminal,
    PropertyNodeSettings,
    ReferenceTarget,
    SubviSettings,
    TimedLoopSettings,
    WhileLoopSettings,
)
from .structure_words import (
    CASE_WORD,
    DISABLE_WORDS,
    EVENT_WORD,
    IN_PLACE_WORD,
    LOOP_SCOPE_KIND_OF_WORD,
    LOOP_WORDS,
    SEQUENCE_KIND_OF_WORD,
    SEQUENCE_WORDS,
)

# ============================================================
# Pass 1: handle -> (name, uid) identity map
# ============================================================


def _handle_base_and_suffix(handle: str) -> tuple[str, str]:
    """Split a rendered ``<base>_<uid>`` handle (lvnet §9) into its base
    and its trailing uid -- Phase 3: that suffix is the node's own stable BD
    uid (see ``uid_of``), not a positional occurrence counter. Every real
    uid is a decimal-digit string, so a non-digit (or missing) suffix is a
    genuine grammar violation, raised rather than guessed at."""
    base, sep, suffix = handle.rpartition("_")
    if not sep or not suffix.isdigit():
        raise LvnetReconstructError(
            f"handle {handle!r} does not end in the mandatory '_<uid>' "
            f"suffix (lvnet §9)"
        )
    return base, suffix


_DEFAULT_NAME_CLASS: dict[NetlistInstanceKind, str] = {
    NetlistInstanceKind.LOCAL_VARIABLE: NODE_CLASS_GREF,
    NetlistInstanceKind.VI_SERVER_REFERENCE: NODE_CLASS_CTL_REF_CONST,
    NetlistInstanceKind.FORMULA_NODE: NODE_CLASS_FORMULA,
    NetlistInstanceKind.EXPRESSION_NODE: NODE_CLASS_EXPRESSION,
    NetlistInstanceKind.FREE_LABEL: FREE_LABEL_CLASS,
    NetlistInstanceKind.EVENT_DATA_NODE: NODE_CLASS_EVENT_DATA_NODE,
    NetlistInstanceKind.EVENT_FILTER_NODE: NODE_CLASS_EVENT_DATA_NODE,
    NetlistInstanceKind.PROPERTY_NODE: NODE_CLASS_PROP_NODE,
    NetlistInstanceKind.INVOKE_NODE: NODE_CLASS_INVOKE_NODE,
}


def _derive_instance_name(item: ParsedNode) -> str:
    """The display ``name`` of the instance a node line declares.

    - ``subvi``/``function``: the name the handle ``'<name>'#<uid>`` writes (an
      Invoke Node's is its method, kept in ``method_name``).
    - a variable: the label of the control its target names (the target of a
      variable whose control is not known has none, and the node keeps its default
      name); a Shared Variable: the variable's name.
    - a Property Node, an Invoke Node, a VI Server reference or a formula: its
      label, else the node's default name.
    """
    assert item.handle is not None
    kind = _REVERSE_INSTANCE_KEYWORDS[item.kind]
    where = f"node {item.handle!r}"
    if _is_named(item) and kind is not NetlistInstanceKind.INVOKE_NODE:
        return require_name_handle(item.handle, "a node handle").name
    if kind == NetlistInstanceKind.SHARED_VARIABLE:
        assert item.component is not None
        return read_shared_target(item.component, where).variable
    if kind == NetlistInstanceKind.GLOBAL_VARIABLE:
        assert item.component is not None
        return read_global_target(item.component, where)[1]
    if kind == NetlistInstanceKind.LOCAL_VARIABLE:
        assert item.component is not None
        target = read_control_target(item.component, where)
        if target.control is not None:
            return target.control.name
    if kind in _DEFAULT_NAME_CLASS:
        label = item.settings.label if item.settings is not None else None
        default = get_display_name(_DEFAULT_NAME_CLASS[kind])
        return label if label is not None else default
    base, _ = _handle_base_and_suffix(item.handle)
    return base


def _is_named(item: ParsedNode) -> bool:
    """Whether a node line's handle is ``'<name>'#<uid>``: its kind has one and it is
    not the ``<kind>#<uid>`` an Invoke Node with no stored method has."""
    assert item.handle is not None
    return item.kind in _NAME_HANDLE_KEYWORDS and not opens_kind_handle(
        item.kind, item.handle
    )


def _handle_uid(item: ParsedNode) -> str:
    """The block-diagram uid a node line's handle ends in."""
    assert item.handle is not None
    if _is_named(item):
        return require_name_handle(item.handle, "a node handle").uid
    if item.kind in _KIND_HANDLE_KEYWORDS:
        uid = read_kind_handle(item.kind, item.handle)
        assert uid is not None
        return uid
    return _handle_base_and_suffix(item.handle)[1]


def _index_handles(
    items: tuple[ParsedBodyItem, ...],
    registry: dict[str, HandleTarget],
    types: TypeTable,
) -> None:
    """Walk the parsed body ONCE, in the SAME order ``_collect_lvnet_handle_
    targets`` walks the real model, registering every declared handle's
    identity before any terminal/net-reference text is resolved (pass 2,
    ``_reconstruct_items``) -- so a reference can never race its own
    declaration regardless of where in the body it sits."""
    for item in items:
        if isinstance(item, ParsedNode):
            assert item.handle is not None
            name = _derive_instance_name(item)
            uid = _handle_uid(item)
            registry[item.handle] = HandleTarget(
                name=name,
                uid=uid,
                is_constant=False,
                outputs=tuple(
                    NodeTerminal(
                        node_uid=uid,
                        name=line.name,
                        index=line.index,
                        path=line.path,
                    )
                    for line in item.terminals
                    if line.direction == "out"
                ),
                input_terminals=tuple(
                    NodeTerminal(
                        node_uid=uid,
                        name=line.name,
                        index=line.index,
                        path=line.path,
                    )
                    for line in item.terminals
                    if line.direction == "in"
                ),
                value_terminal=(
                    NodeTerminal(node_uid=uid, name=name, index=0)
                    if item.kind
                    == _LVNET_INSTANCE_KEYWORDS[NetlistInstanceKind.VI_SERVER_REFERENCE]
                    else None
                ),
            )
        elif isinstance(item, ParsedConstant):
            uid = read_constant_handle(item.handle)
            assert uid is not None
            const_type = types.read(item.type)
            registry[item.handle] = HandleTarget(
                name=item.handle,
                uid=uid,
                is_constant=True,
                constant_value=read_declared_value(item.value, const_type),
                lv_type=const_type,
                display_format=item.format,
                label=item.label,
                label_visible=_label_is_shown(item),
                unit_label=item.unit_label,
                unit_label_visible=(
                    item.unit_label is not None and item.unit_label_visible
                ),
            )
        elif isinstance(item, ParsedFeedback):
            handle = feedback_handle_text(item.uid)
            registry[handle] = HandleTarget(
                name=handle, uid=item.uid, is_constant=False, is_feedback=True
            )
        elif isinstance(item, ParsedScope):
            if item.frames:
                for frame in item.frames:
                    _index_handles(frame.body, registry, types)
            else:  # a loop, an In Place Element -- single implicit body
                _index_handles(item.body, registry, types)


# ============================================================
# Net / literal token parsing (the reverse of _render_lvnet_source /
# lvnet_literal_token)
# ============================================================


# ============================================================
# Pass 2: build the NetlistItem tree
# ============================================================

_REVERSE_INSTANCE_KEYWORDS: dict[str, NetlistInstanceKind] = {
    word: kind for kind, word in _LVNET_INSTANCE_KEYWORDS.items()
}
_REVERSE_DISABLE_KEYWORD: dict[str, DisableStructureKind] = {
    word: kind for kind, word in DISABLE_WORDS.items()
}


def _reconstruct_instance(
    item: ParsedNode,
    registry: dict[str, HandleTarget],
    types: TypeTable,
    fresh_uid: _UidSource,
    entry_patterns: Mapping[str, int],
) -> NetlistInstance:
    assert item.handle is not None
    target = registry[item.handle]
    kind_enum = _REVERSE_INSTANCE_KEYWORDS.get(item.kind)
    if kind_enum is None:
        raise LvnetReconstructError(f"unrecognized node keyword: {item.kind!r}")

    # A subVI call is known by its callee's identity; every other kind by its name.
    qualified_name: str | None = target.name
    global_vi: str | None = None
    library: str | None = None
    library_unreadable: str | None = None
    reference: ReferenceTarget | None = None
    component = item.component
    where = f"node {item.handle!r}"
    lines = item.terminals
    # A variable's value terminal is its index 0, else its first line (terse text
    # has no ``@k`` and writes the lines in terminal order); it is an input when the
    # node writes it.
    value_line = next((t for t in lines if t.index == 0), lines[0] if lines else None)
    writes = value_line is not None and value_line.direction == "in"
    # A node whose lines do not all carry ``@k`` keeps the order they were written in.
    ordered = any(t.index is None for t in lines)
    if kind_enum in _LVNET_SETTINGS_ONLY_KINDS - _LVNET_VARIABLE_KINDS:
        target_object = getattr(item.settings, "object", None)
        if target_object is not None and kind_enum in (
            NetlistInstanceKind.PROPERTY_NODE,
            NetlistInstanceKind.INVOKE_NODE,
        ):
            reference = read_control_target(str(target_object), where)
    elif kind_enum in (
        NetlistInstanceKind.FUNCTION,
        NetlistInstanceKind.BORDER_NODE,
        NetlistInstanceKind.CALL_LIBRARY,
    ):
        pass
    elif kind_enum in (NetlistInstanceKind.SUBVI, NetlistInstanceKind.EXPRESS_VI):
        qualified_name = target.name if component is None else component
    elif component is None:
        raise LvnetReconstructError(
            f"node {item.handle!r} names what it is attached to: with (object=…) (§7)"
        )
    elif kind_enum is NetlistInstanceKind.SHARED_VARIABLE:
        shared = read_shared_target(component, where)
        library, library_unreadable = shared.library, shared.library_unreadable
    elif kind_enum is NetlistInstanceKind.GLOBAL_VARIABLE:
        global_vi = read_global_target(component, where)[0]
    elif kind_enum in (
        NetlistInstanceKind.LOCAL_VARIABLE,
        NetlistInstanceKind.VI_SERVER_REFERENCE,
    ):
        reference = read_control_target(component, where)
        if reference.control is not None and (
            kind_enum is NetlistInstanceKind.VI_SERVER_REFERENCE
            or reference.control.front_panel_uid is not None
        ):
            reference = replace(
                reference,
                control=replace(
                    reference.control,
                    terminal_uid=control_terminal_uid(
                        reference.control.name,
                        reference.control.front_panel_uid,
                        registry,
                    ),
                ),
            )
    access = (
        ("write" if writes else "read")
        if kind_enum
        in (NetlistInstanceKind.GLOBAL_VARIABLE, NetlistInstanceKind.SHARED_VARIABLE)
        else None
    )

    inputs: list[NetlistTerminalBinding] = []
    outputs: list[NetlistOutput] = []
    properties: list[NetlistPropertyAccess] = []
    for position, t in enumerate(lines):
        line_order = position if ordered else None
        lv_type = types.read_wire(t.type)
        terminal_type = lv_type
        if t.dotnet_type is not None:
            if lv_type is None:
                raise LvnetReconstructError(
                    f"terminal {t.name!r} on {item.handle!r} has a dotnet-type "
                    f"and no type"
                )
            terminal_type = replace(
                lv_type, dotnet_type=DotNetType.from_qualified(t.dotnet_type)
            )
        row_net: NetRef | None = None
        if t.direction == "in":
            if t.driver is not None:
                net = require_netref(parse_source_token(t.driver, registry, lv_type))
                default = None
            elif t.default is not None:
                net = None
                default = unwired_default(t.default, terminal_type)
            elif t.hidden:
                net = None
                default = None
            else:
                raise LvnetReconstructError(
                    f"input terminal {t.name!r} on {item.handle!r} has "
                    f"neither a driver nor a default"
                )
            inputs.append(
                NetlistTerminalBinding(
                    name=t.name,
                    type=t.type,
                    net=net,
                    default=default,
                    inverted=t.inverted,
                    lv_type=terminal_type,
                    index=t.index,
                    path=t.path,
                    hidden=t.hidden,
                    line_order=line_order,
                )
            )
            row_net = net
        else:
            ref = NodeTerminal(
                node_uid=target.uid,
                name=t.name,
                index=t.index,
                path=t.path,
            )
            outputs.append(
                NetlistOutput(
                    net=ref,
                    type=t.type,
                    lv_type=terminal_type,
                    hidden=t.hidden,
                    line_order=line_order,
                )
            )
            row_net = ref
        if t.property_code:
            segments = terminal_names(t.name, t.path)
            properties.append(
                NetlistPropertyAccess(
                    name=".".join(segments),
                    direction="write" if t.direction == "in" else "read",
                    net=row_net,
                    index=t.index,
                    line_order=line_order,
                    segments=segments,
                    codes=t.property_code,
                    class_type=(
                        None if t.class_type is None else types.read(t.class_type)
                    ),
                )
            )

    assert item.settings is not None
    fields = instance_fields(item.settings)
    if isinstance(item.settings, SubviSettings | ExpressViSettings):
        pattern = item.settings.pattern
        if pattern is None:
            pattern = entry_patterns.get(qualified_name or "")
        if pattern is not None:
            inputs = unused_slots(pattern, (t.index for t in lines), inputs, types)
        fields["pattern"] = pattern

    if kind_enum is NetlistInstanceKind.VI_SERVER_REFERENCE:
        assert target.value_terminal is not None
        reference_type = item.reference_type or "?"
        outputs.append(
            NetlistOutput(
                net=target.value_terminal,
                type=reference_type,
                lv_type=types.read_wire(reference_type),
            )
        )
    assert item.settings is not None
    object_name: str | None = None
    if isinstance(item.settings, PropertyNodeSettings | InvokeNodeSettings):
        object_name = stored_class_read(item.settings, reference_input_type(inputs))
    return NetlistInstance(
        uid=target.uid,
        name=target.name,
        occurrence=None,
        inputs=inputs,
        outputs=outputs,
        kind=kind_enum,
        object_name=object_name,
        qualified_name=qualified_name,
        properties=properties,
        global_vi=global_vi,
        access=access,
        library=library,
        library_unreadable=library_unreadable,
        reference=reference,
        method_name=(
            require_name_handle(item.handle, "a node handle").name
            if kind_enum is NetlistInstanceKind.INVOKE_NODE and _is_named(item)
            else None
        ),
        **fields,
    )


def _label_is_shown(item: ParsedConstant) -> bool:
    """Whether a constant line's label is shown: as its line says, else shown (terse
    text writes shown labels only)."""
    if item.label is None:
        return False
    return item.label_visible is None or item.label_visible


def _reconstruct_constant(
    item: ParsedConstant,
    registry: dict[str, HandleTarget],
    types: TypeTable,
) -> NetlistConstant:
    target = registry[item.handle]
    return NetlistConstant(
        uid=target.uid,
        type=item.type,
        value=target.constant_value,
        label=target.label,
        label_visible=target.label_visible,
        lv_type=target.lv_type,
        display_format=target.display_format,
        unit_label=target.unit_label,
        unit_label_visible=target.unit_label_visible,
    )


def _uninitialized_register(lv_type: LVType | None) -> DefaultValue:
    """The ``init`` of a register whose initializer is unwired: it takes the
    value it held when the VI last ran, so the text names no value."""
    return unwired_default(_LVNET_UNWIRED_KEYWORD, lv_type)


def _initializer_type(held: LVType | None, delay: int | None) -> LVType | None:
    """The type of a Feedback Node's initializer: the held value, and for a delay of
    more than one iteration an array of that many of them."""
    if held is None or delay is None or delay <= 1:
        return held
    return LVType(
        kind=LVTypeKind.ARRAY,
        underlying_type="Array",
        element_type=held,
        dimensions=1,
        dimension_sizes=(delay,),
    )


def _reconstruct_feedback(
    item: ParsedFeedback, registry: dict[str, HandleTarget], types: TypeTable
) -> NetlistFeedback:
    held = types.read_wire(item.type) if item.type is not None else None
    init = (
        _uninitialized_register(_initializer_type(held, item.settings.delay))
        if item.init == _LVNET_UNWIRED_KEYWORD
        else require_netref(parse_source_token(item.init, registry, held))
    )
    recur = (
        require_netref(parse_source_token(item.next, registry, held))
        if item.next is not None
        else None
    )
    enable = (
        require_netref(parse_source_token(item.enable, registry, FEEDBACK_ENABLE_TYPE))
        if item.enable is not None
        else None
    )
    settings = item.settings
    initializer_on: str | None = None
    if settings.initializer_on is not None:
        initializer_on = read_structure_handle(str(settings.initializer_on))
        if initializer_on is None:
            raise LvnetReconstructError(
                f"initializer-on={settings.initializer_on} is not a loop handle"
            )
        settings = replace(settings, initializer_on=None)
    return NetlistFeedback(
        uid=item.uid,
        init=init,
        recur=recur,
        settings=settings,
        lv_type=held,
        initializer_on=initializer_on,
        enable=enable,
    )


def _reconstruct_scope(
    item: ParsedScope,
    registry: dict[str, HandleTarget],
    types: TypeTable,
    fresh_uid: _UidSource,
    entry_patterns: Mapping[str, int],
) -> NetlistScope:
    """The structure ``item`` says: its Terminal lines, frames and wires."""

    def body_of(parsed_body: tuple[ParsedBodyItem, ...]) -> list[NetlistItem]:
        return _reconstruct_items(
            parsed_body, registry, types, fresh_uid, entry_patterns
        )

    tunnels = declared_tunnel_types(item, types.read_wire)
    terminals = scope_terminals(item, registry, types.read_wire)
    check_outputs_declared(item)

    if item.kind == CASE_WORD:
        frames = [
            NetlistFrame(
                label=f.label,
                value=f.label,
                is_default=f.is_default,
                body=body_of(f.body),
                values=f.values,
            )
            for f in item.frames
        ]
        outputs = case_outputs(
            item.frames,
            [f.output_key for f in frames],
            registry,
            tunnels,
            selector_source(terminals),
        )
        return NetlistScope(
            uid=item.uid,
            kind="case",
            frames=frames,
            outputs=outputs,
            terminals=terminals,
            settings=item.settings,
        )

    if item.kind in LOOP_WORDS:
        frame = NetlistFrame(
            label="", value="", is_default=False, body=body_of(item.body)
        )
        outputs, condition, has_condition = loop_outputs(item, terminals, registry)
        condition_mode = (
            item.settings.stop
            if isinstance(
                item.settings, ForLoopSettings | WhileLoopSettings | TimedLoopSettings
            )
            else None
        )
        if (condition_mode is not None) != has_condition:
            raise LvnetReconstructError(
                f"a {item.kind} with a conditional terminal needs exactly one "
                f"'{item.kind}#{item.uid}::condition' line, and one without has none"
            )
        declares_p = any(
            t.net.kind is BorderKind.PARALLEL_INSTANCES for t in terminals
        )
        says_parallel = (
            isinstance(item.settings, ForLoopSettings) and item.settings.parallel
        )
        if declares_p != says_parallel:
            raise LvnetReconstructError(
                f"{item.kind}#{item.uid}: 'parallel=True' and 'in P' go together; "
                f"this loop has {'only in P' if declares_p else 'only parallel=True'}"
            )
        return NetlistScope(
            uid=item.uid,
            kind=LOOP_SCOPE_KIND_OF_WORD[item.kind],
            frames=[frame],
            outputs=outputs,
            terminals=terminals,
            condition=condition,
            settings=item.settings,
        )

    if item.kind in SEQUENCE_WORDS:
        values = [_sequence_frame_value(f.label, item.uid) for f in item.frames]
        frames = [
            NetlistFrame(label=v, value=v, is_default=False, body=body_of(f.body))
            for f, v in zip(item.frames, values, strict=True)
        ]
        outputs = sequence_outputs(item.frames, values, registry, tunnels)
        check_sequence_local_frames(item.uid, terminals, outputs)
        return NetlistScope(
            uid=item.uid,
            kind="sequence",
            frames=frames,
            outputs=outputs,
            sequence_kind=SEQUENCE_KIND_OF_WORD[item.kind],
            terminals=terminals,
        )

    if item.kind in _REVERSE_DISABLE_KEYWORD:
        disable_kind = _REVERSE_DISABLE_KEYWORD[item.kind]
        fields = [
            disable_frame_fields(
                disable_kind,
                f.label,
                f.active,
                position,
                f"{item.kind}#{item.uid}",
            )
            for position, f in enumerate(item.frames)
        ]
        frames = [
            NetlistFrame(
                label=value,
                value=value,
                is_default=is_default,
                active=active,
                body=body_of(f.body),
            )
            for f, (value, is_default, active) in zip(item.frames, fields, strict=True)
        ]
        return NetlistScope(
            uid=item.uid,
            kind="disabled",
            frames=frames,
            disable_kind=disable_kind,
            outputs=case_outputs(
                item.frames,
                [f.output_key for f in frames],
                registry,
                tunnels,
            ),
            terminals=terminals,
        )

    if item.kind == EVENT_WORD:
        rows = registration_rows_of(terminals)
        keys = [str(position) for position in range(len(item.frames))]
        frames = [
            NetlistFrame(
                label=key,
                value=key,
                is_default=False,
                body=body_of(f.body),
                events=[
                    read_event(text, item.uid, rows, registry) for text in f.events
                ],
            )
            for f, key in zip(item.frames, keys, strict=True)
        ]
        return NetlistScope(
            uid=item.uid,
            kind="event",
            frames=frames,
            outputs=event_outputs(item.frames, keys, registry, tunnels),
            terminals=terminals,
        )

    if item.kind == IN_PLACE_WORD:
        # A single implicit body, like a loop, plus one drive per
        # ``<handle>::out<k> = <source>`` line.
        frame = NetlistFrame(
            label="", value="", is_default=False, body=body_of(item.body)
        )
        port_drives = [
            FrameOutputDrive(
                net=structure_terminal(d.net),
                frame="",
                value=require_netref(
                    parse_source_token(
                        d.source,
                        registry,
                        terminal_type(terminals, structure_terminal(d.net)),
                    )
                ),
                position=0,
            )
            for d in item.drives
        ]
        return NetlistScope(
            uid=item.uid,
            kind="inplace",
            frames=[frame],
            outputs=[*port_drives],
            terminals=terminals,
        )

    raise LvnetReconstructError(f"unrecognized scope kind: {item.kind!r}")


def _sequence_frame_value(label: str, uid: str) -> str:
    """A Sequence frame's value: the index its ``frame <i>:`` line gives."""
    if not (label.isascii() and label.isdigit()):
        raise LvnetReconstructError(
            f"a sequence frame of #{uid} is 'frame <index>:', got 'frame {label}'"
        )
    return label


def _check_terminal_line_order(items: tuple[ParsedBodyItem, ...]) -> None:
    """A body writes its ``terminal`` nodes before everything else and its indicator
    drive lines after everything else."""
    stage = 0  # 0: reads, 1: the rest, 2: indicator drives
    for item in items:
        here = (
            0
            if isinstance(item, ParsedControlRead)
            else 2
            if isinstance(item, ParsedIndicatorDrive)
            else 1
        )
        if here < stage:
            line = "a 'terminal' node" if here == 0 else "an item"
            after = "an indicator drive" if stage == 2 else "another item"
            raise LvnetReconstructError(
                f"{line} comes after {after}: a body writes its 'terminal' nodes "
                f"first and its indicator drives last"
            )
        stage = max(stage, here)


def _reconstruct_items(
    items: tuple[ParsedBodyItem, ...],
    registry: dict[str, HandleTarget],
    types: TypeTable,
    fresh_uid: _UidSource,
    entry_patterns: Mapping[str, int],
) -> list[NetlistItem]:
    out: list[NetlistItem] = []
    for item in items:
        if isinstance(item, ParsedNode):
            out.append(
                _reconstruct_instance(item, registry, types, fresh_uid, entry_patterns)
            )
        elif isinstance(item, ParsedConstant):
            out.append(_reconstruct_constant(item, registry, types))
        elif isinstance(item, ParsedFeedback):
            out.append(_reconstruct_feedback(item, registry, types))
        elif isinstance(item, ParsedScope):
            out.append(
                _reconstruct_scope(item, registry, types, fresh_uid, entry_patterns)
            )
        elif isinstance(item, ParsedIndicatorDrive):
            out.append(
                NetlistIndicatorDrive(
                    indicator_drive_output(item, registry, placed=True)
                )
            )
        elif isinstance(item, ParsedControlRead):
            out.append(NetlistControlRead(item.name, item.terminal_uid))
        else:  # pragma: no cover -- exhaustive over ParsedBodyItem
            raise LvnetReconstructError(f"unrecognized parsed body item: {item!r}")
    _check_terminal_line_order(items)
    return out


class _UidSource:
    """A trivial unique-string generator for body items whose ``uid`` is
    never looked up by anything (a scope, a feedback node) -- only needs to
    be distinct within one module, never to match the original graph's real
    trailing-node uid. A local-variable instance's ``uid`` is NOT one of
    these -- it is recovered from its own handle (``_reconstruct_local_
    variable``), since a later ``<handle>::<port>`` reference must resolve
    through it."""

    def __init__(self) -> None:
        self._n = 0

    def next(self, tag: str) -> str:
        self._n += 1
        return f"{tag}_{self._n}"


# ============================================================
# Boundary / dependencies / top level
# ============================================================


def _pane_terminal(
    *,
    name: str,
    type_text: str,
    direction: str,
    index: int | None,
    requirement: WiringRequirement,
    default_text: str | None,
    fields: PaneFields,
    types: TypeTable,
    description: str = "",
) -> ConnectorPaneTerminal:
    """The connector-pane terminal a front-panel line (a row of ``front-panel:``
    or a ``uses:`` entry's connector-pane line) says."""
    lv_type = types.read(type_text)
    return ConnectorPaneTerminal(
        name=name,
        type=type_text,
        direction=direction,
        index=index,
        wiring_requirement=requirement,
        default=parse_pane_default(default_text, lv_type),
        lv_type=lv_type,
        caption=fields.caption,
        caption_visible=fields.caption_visible,
        unit_label=fields.unit_label,
        unit_label_visible=fields.unit_label_visible,
        starts_hidden=fields.starts_hidden,
        enable_state=fields.enable_state,
        mechanical_action=fields.mechanical_action,
        terminal_uid=fields.terminal_uid,
        control_class=fields.control_class,
        stored_class=fields.stored_class,
        element_control_class=fields.element_control_class,
        element_stored_class=fields.element_stored_class,
        front_panel_uid=fields.front_panel_uid,
        description=description,
    )


def _reconstruct_dependency(
    d: ParsedDependency,
    types: TypeTable,
) -> NetlistDependency:
    interface = [
        _pane_terminal(
            name=t.name,
            type_text=t.type,
            direction=t.direction,
            index=t.index,
            requirement=t.requirement,
            default_text=t.default,
            fields=pane_fields(t.settings, None, None),
            types=types,
        )
        for t in d.interface
    ]
    return NetlistDependency(
        kind=DependencyKind.from_lvnet_word(d.kind),
        qualified=d.qualified,
        path=d.path,
        interface=interface,
        unreadable=d.unreadable,
        missing=d.missing,
        found=d.found,
        strict=d.strict,
        type_specializations=list(d.type_specializations),
        pattern=d.pattern,
    )


def _pane_terminal_of_row(
    t: ParsedBoundaryTerminal,
    types: TypeTable,
) -> ConnectorPaneTerminal:
    """The connector-pane terminal one ``front-panel:`` row says."""
    return _pane_terminal(
        name=t.name,
        type_text=t.type,
        direction="input" if t.direction == "in" else "output",
        index=t.index,
        requirement=t.requirement,
        default_text=t.default,
        fields=pane_fields(t.settings, t.uid, t.terminal_uid),
        types=types,
        description=t.description,
    )


def reconstruct_module(parsed: ParsedLvnet) -> NetlistModule:
    """Build a ``NetlistModule`` from ``parse_lvnet``'s output such that
    ``render_lvnet(reconstruct_module(parsed), verbose=True)`` reproduces
    the ORIGINAL text byte-for-byte (assuming ``parsed`` was itself parsed
    from a real ``render_lvnet`` output) -- see the module docstring for
    the handle/net/type re-derivation strategy.
    """
    types = TypeTable(parsed.types, paths=typedef_paths(parsed.uses))
    fresh_uid = _UidSource()

    registry: dict[str, HandleTarget] = {}
    registry[TYPES_KEY] = HandleTarget(name="", uid="", is_constant=False, types=types)
    registry[DESCRIPTIONS_KEY] = HandleTarget(
        name="", uid="", is_constant=False, descriptions=parsed.wire_descriptions
    )
    _index_handles(parsed.body, registry, types)

    boundary = parsed.boundary
    label_counts = Counter(t.name for t in boundary)
    for terminal in boundary:
        target = HandleTarget(
            name=terminal.name,
            uid=terminal.terminal_uid or "",
            is_constant=False,
            is_boundary=True,
            front_panel_uid=terminal.uid,
        )
        registry.setdefault(
            control_reference_text(terminal.name, None),
            target
            if label_counts[terminal.name] == 1
            else replace(target, uid="", front_panel_uid=None),
        )
        if terminal.uid is not None:
            registry[control_reference_text(terminal.name, terminal.uid)] = target
        if terminal.direction == "out":
            registry.setdefault(
                indicator_type_key(terminal.name),
                HandleTarget(
                    name=terminal.name,
                    uid=terminal.terminal_uid or "",
                    is_constant=False,
                    lv_type=types.read(terminal.type),
                ),
            )

    check_shared_references(parsed, registry)
    body = _reconstruct_items(
        parsed.body, registry, types, fresh_uid, uses_entry_patterns(parsed.uses)
    )
    mark_read_outputs(body, referenced_terminals(parsed, registry))

    # A boundary line with NO ``@<index>`` is an OFF-PANE front-panel
    # control/indicator: a ``connector_pane.terminals`` entry only (an off-pane
    # indicator something drives also has an indicator drive line).
    panes = [(t, _pane_terminal_of_row(t, types)) for t in boundary]

    def rows_of(
        direction: str, *, on_pane: bool
    ) -> list[tuple[ParsedBoundaryTerminal, ConnectorPaneTerminal]]:
        return [
            (t, p)
            for t, p in panes
            if t.direction == direction and (t.index is not None) == on_pane
        ]

    on_pane_inputs = rows_of("in", on_pane=True)
    on_pane_outputs = rows_of("out", on_pane=True)
    off_pane_outputs_rows = rows_of("out", on_pane=False)

    check_control_reads(
        [t for t in parsed.boundary if t.direction == "in"], control_reads(body)
    )
    # Every indicator drive line, in document order: the ones inside a
    # structure, then the ones at the end of the diagram.
    drives = [
        *placed_drives(body),
        *(
            indicator_drive_output(d, registry, placed=False)
            for d in parsed.output_drives
        ),
    ]
    claimed = claim_indicator_drives(
        [t for t, _ in (*on_pane_outputs, *off_pane_outputs_rows)], drives
    )
    on_pane_claims = claimed[: len(on_pane_outputs)]
    off_pane_claims = claimed[len(on_pane_outputs) :]

    outputs: list[BoundaryOutput] = []
    for (t, pane), drive in zip(on_pane_outputs, on_pane_claims, strict=True):
        if drive is None:
            raise LvnetReconstructError(
                f"output {t.name!r} has no drive line (§2): write "
                f"'{control_reference_text(t.name, t.uid)} = <source>' or "
                f"'{control_reference_text(t.name, t.uid)} unwired'"
            )
        outputs.append(_complete_indicator(drive, pane))
    off_pane_outputs = [
        _complete_indicator(drive, pane)
        for (t, pane), drive in zip(off_pane_outputs_rows, off_pane_claims, strict=True)
        if drive is not None
    ]
    # A shared label is only unambiguous when every holder has its drive line.
    row_counts = Counter(t.name for t, _ in off_pane_outputs_rows)
    claimed_counts = Counter(out.name for out in off_pane_outputs)
    for name, rows in row_counts.items():
        if rows > 1 and claimed_counts[name] != rows:
            raise LvnetReconstructError(
                f"{rows} off-pane indicators are labelled {name!r} but "
                f"{claimed_counts[name]} drive line(s) name it: a drive line "
                f"cannot be matched to one of them"
            )

    inputs = [
        NetlistBoundaryInput(
            name=pane.name,
            type_descriptor=pane.type,
            lv_type=pane.lv_type,
            caption=pane.caption,
            caption_visible=pane.caption_visible,
            terminal_uid=pane.terminal_uid,
        )
        for _, pane in on_pane_inputs
    ]
    dependencies = [_reconstruct_dependency(d, types) for d in parsed.uses]

    return NetlistModule(
        vi_name=parsed.vi_name,
        inputs=inputs,
        outputs=outputs,
        off_pane_outputs=off_pane_outputs,
        body=body,
        connector_pane=ConnectorPane(
            pattern_id=parsed.pattern_id, terminals=[p for _, p in panes]
        ),
        dependencies=dependencies,
        language=parsed.language,
        text_encoding=parsed.text_encoding,
        description=parsed.description,
        panes=list(parsed.panes),
        front_panel_labels=list(parsed.front_panel_labels),
    )


def _complete_indicator(
    drive: BoundaryOutput, pane: ConnectorPaneTerminal
) -> BoundaryOutput:
    """The drive line's indicator with the type and caption of its row."""
    drive.type_descriptor = pane.type
    drive.lv_type = pane.lv_type
    drive.caption = pane.caption
    drive.caption_visible = pane.caption_visible
    drive.terminal_uid = pane.terminal_uid
    return drive
