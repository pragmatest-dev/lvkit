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
- **Structural nets** (``case_UID::outK``, ``loop_UID::shiftK``,
  ``loop_UID::outK``, ``sequence_UID::outK``, ``disabled_UID::outK``,
  ``event_UID::outK``, ``fbK``): read into a ``StructureTerminal`` (the
  structure's uid, the kind of border and its ordinal); a Feedback Node's
  ``fbK`` is its handle, resolved through ``HandleTarget.is_feedback``.
- **Structure identity** (Phase 4, the graph-IDENTITY round-trip gate,
  stronger still than Phase 3's byte-identity re-render): a case/loop/
  sequence/disabled/event structure's own real BD ``uid``
  (``NetlistScope.uid``) is recovered from its header's own OPTIONAL
  trailing ``(id <uid>)`` annotation (``ParsedScope.uid``, set by
  ``lvnet_parse._split_scope_header_id``) -- preferred over the uid its
  first output net names (``_first_structure_uid``; a structure that drives
  NO output tunnel or shift register has no such net) in every
  ``_reconstruct_*_scope`` branch below. This closes a real gap verified
  against the corpus: WITHOUT the header annotation, a case/loop with no such
  output net, and a sequence/disabled/event structure that likewise drives no
  output tunnel, reconstructed with a freshly-minted uid instead of the
  original's.
- **Types**: a real ``LVType`` is reconstructed for a terminal's type text
  ONLY when doing so is both possible (the text is a bare name resolvable
  through the ``types :`` footnote, an array/refnum wrapper around one, or an
  anonymous ``Cluster{ f : <type> }`` / ``enum{m = 2}`` spelled inline) and
  SELF-CONSISTENT (``_lvnet_type_inline`` of the rebuilt type reproduces the
  exact text) -- see ``_maybe_attach_lvtype``. This
  seeds ``_collect_lvnet_named_types`` so the footnote re-renders; every
  other terminal keeps ``lv_type=None`` and renders straight from its
  captured text, which is already byte-correct on its own.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Sequence
from dataclasses import replace

from ..models import (
    DisableStructureKind,
    LVType,
    TunnelMode,
)
from .lvnet_front_panel_line import pane_values
from .lvnet_grammar import (
    _LVNET_DISABLE_KEYWORD,
    _LVNET_INPLACE_SCOPE_KEYWORD,
    _LVNET_INSTANCE_KEYWORDS,
    _LVNET_LOOP_CONDITION_TERMINAL,
    _LVNET_SCRIPT_KINDS,
    _LVNET_TUNNEL_MODE_WORD,
    _LVNET_UNWIRED_KEYWORD,
)
from .lvnet_handles import (
    control_reference_text,
    feedback_handle_text,
    read_constant_handle,
    read_structure_handle,
    require_name_handle,
)
from .lvnet_parse import (
    _FRAME_ONLY_SCOPE_KINDS,
    _NAME_HANDLE_KEYWORDS,
    ParsedBodyItem,
    ParsedBoundaryTerminal,
    ParsedConstant,
    ParsedControlRead,
    ParsedDependency,
    ParsedFeedback,
    ParsedGlobalVariable,
    ParsedIndicatorDrive,
    ParsedLocalVariable,
    ParsedLvnet,
    ParsedNode,
    ParsedScope,
    ParsedShiftRegister,
    ParsedTerminalLine,
    ParsedTunnel,
    ParsedVIServerReference,
    split_shared_variable_component,
)
from .lvnet_quoted import unescape_lvnet_string
from .lvnet_reconstruct_common import (
    DESCRIPTIONS_KEY,
    TYPES_KEY,
    HandleTarget,
    LvnetReconstructError,
    check_shared_references,
    node_terminal,
    parse_pane_default,
    parse_source_token,
    read_declared_value,
    referenced_terminals,
    require_netref,
    structure_terminal,
    unwired_default,
)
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
    LoopWires,
    case_outputs,
    declared_tunnel_types,
    disabled_frame_value,
    event_outputs,
    sequence_outputs,
    structure_input,
    with_declared_types,
)
from .lvnet_terminal_line import is_row_kind
from .lvnet_terminal_line_read import (
    TerminalToken,
    WrittenTerminal,
    written_terminals,
)
from .lvnet_type_read import TypeTable
from .netlist import (
    BoundaryOutput,
    ConnectorPane,
    ConnectorPaneTerminal,
    DefaultValue,
    DependencyKind,
    EtaMerge,
    InPlaceBorderDrive,
    MuMerge,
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
    NetRef,
)
from .netlist_models import (
    ForLoopSettings,
    NetlistControlRead,
    NetlistIndicatorDrive,
    NodeTerminal,
    ScopeOutput,
    StructureInput,
    TunnelType,
    WhileLoopSettings,
)
from .structure_terminal_types import CASE_SELECTOR_TERMINAL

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


def _derive_instance_name(kind: str, handle: str, component: str | None) -> str:
    """The display ``name`` to give a reconstructed ``NetlistInstance`` so
    ``_lvnet_handle_base(name)`` reproduces the SAME base ``_assign_lvnet_
    handles`` would have used to mint this handle (see module docstring).

    - ``subvi``/``function``: the name the handle ``'<name>'#<uid>`` writes.
    - ``property-node``/``invoke-node``/``formula-node``/``expression-node``:
      ``.name`` is never read by ``_lvnet_component`` for these (it reads
      ``object_name``/``method_name``/``script`` instead), so the handle's own
      base (the part before its final ``_<uid>``) is used directly as ``.name``;
      it already has no extension/spaces to strip, and since ``.name`` is
      invisible to rendering for these kinds, this always reproduces the
      identical handle with no loss.
    """
    if kind in _NAME_HANDLE_KEYWORDS:
        return require_name_handle(handle, "a node handle").name
    if kind == NetlistInstanceKind.SHARED_VARIABLE.value:
        assert component is not None
        # The component is ``<library>::<variable name> : <read|write>``; the
        # variable name is the instance's name, exactly (``_lvnet_component``
        # renders it).
        return split_shared_variable_component(component).variable
    base, _ = _handle_base_and_suffix(handle)
    return base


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
            name = _derive_instance_name(item.kind, item.handle, item.component)
            if item.kind in _NAME_HANDLE_KEYWORDS:
                uid = require_name_handle(item.handle, "a node handle").uid
            else:
                _, uid = _handle_base_and_suffix(item.handle)
            registry[item.handle] = HandleTarget(
                name=name,
                uid=uid,
                is_constant=False,
                outputs=tuple(
                    NodeTerminal(
                        node_uid=uid,
                        name=line.name,
                        index=written.index,
                        path=line.path,
                        element=written.element,
                    )
                    for line, written in _written_lines(item)
                    if line.direction == "out"
                ),
            )
        elif isinstance(item, ParsedVIServerReference):
            base, uid = _handle_base_and_suffix(item.handle)
            registry[item.handle] = HandleTarget(name=base, uid=uid, is_constant=False)
        elif isinstance(item, ParsedLocalVariable):
            # Same base+uid derivation as a plain node (no ``component`` to
            # feed ``_derive_instance_name`` with -- a local-variable's own
            # handle base already IS the tapped control's display name, see
            # ``_render_lvnet_local_variable``, so the handle's own text is
            # enough).
            base, uid = _handle_base_and_suffix(item.handle)
            registry[item.handle] = HandleTarget(name=base, uid=uid, is_constant=False)
        elif isinstance(item, ParsedGlobalVariable):
            # The handle's base is a despaced form of the control's name, so
            # the name comes from the line's own ``<Global VI>::<control>``.
            _, uid = _handle_base_and_suffix(item.handle)
            registry[item.handle] = HandleTarget(
                name=item.control, uid=uid, is_constant=False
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
            )
        elif isinstance(item, ParsedFeedback):
            handle = feedback_handle_text(item.uid)
            registry[handle] = HandleTarget(
                name=handle, uid=item.uid, is_constant=False, is_feedback=True
            )
        elif isinstance(item, ParsedScope):
            if item.kind == "case" or item.kind in _FRAME_ONLY_SCOPE_KINDS:
                for frame in item.frames:
                    _index_handles(frame.body, registry, types)
            else:  # for-loop / while-loop -- single implicit body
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
_REVERSE_TUNNEL_MODE_WORD: dict[str, TunnelMode] = {
    word: mode for mode, word in _LVNET_TUNNEL_MODE_WORD.items()
}
_REVERSE_DISABLE_KEYWORD: dict[str, DisableStructureKind] = {
    word: kind for kind, word in _LVNET_DISABLE_KEYWORD.items()
}


def _reconstruct_local_variable(
    item: ParsedLocalVariable, registry: dict[str, HandleTarget]
) -> NetlistInstance:
    """The reverse of ``_render_lvnet_local_variable`` (§7): a
    ``read`` becomes a SOURCE (one output, no inputs) so a LATER
    ``<handle>::<port>`` reference elsewhere resolves through
    ``node_uid`` exactly like any other node's; a ``write`` becomes a
    SINK (one input driven by the parsed ``source``, no outputs). Neither
    shape carries a real terminal name or type (§7's local-variable syntax
    renders none) -- ``target.name`` (the tapped control's own display name,
    recovered from the handle) doubles as the placeholder terminal name,
    never read back out by ``render_lvnet`` either way; ``type`` is the
    honest ``"?"`` (unobservable from text alone).
    """
    target = registry[item.handle]
    if item.is_write:
        assert item.source is not None
        source = parse_source_token(item.source, registry)
        net = source if isinstance(source, NetRef) else None
        default = source if isinstance(source, DefaultValue) else None
        binding = NetlistTerminalBinding(
            name=target.name,
            type="?",
            net=net,
            default=default,
            inverted=False,
            lv_type=None,
        )
        return NetlistInstance(
            uid=target.uid,
            name=target.name,
            occurrence=None,
            inputs=[binding],
            outputs=[],
            kind=NetlistInstanceKind.LOCAL_VARIABLE,
        )
    ref = node_terminal(target.uid, target.name)
    return NetlistInstance(
        uid=target.uid,
        name=target.name,
        occurrence=None,
        inputs=[],
        outputs=[NetlistOutput(net=ref, type="?", lv_type=None)],
        kind=NetlistInstanceKind.LOCAL_VARIABLE,
    )


def _reconstruct_vi_server_reference(
    item: ParsedVIServerReference, registry: dict[str, HandleTarget]
) -> NetlistInstance:
    """The reverse of ``_render_lvnet_vi_server_reference``: a SOURCE with one
    output, like a local-variable read, that a later ``<handle>::<port>``
    reference resolves through ``node_uid``."""
    target = registry[item.handle]
    ref = node_terminal(target.uid, target.name)
    return NetlistInstance(
        uid=target.uid,
        name=target.name,
        occurrence=None,
        inputs=[],
        outputs=[NetlistOutput(net=ref, type="?", lv_type=None)],
        kind=NetlistInstanceKind.VI_SERVER_REFERENCE,
        reference=item.target,
    )


def _reconstruct_global_variable(
    item: ParsedGlobalVariable, registry: dict[str, HandleTarget]
) -> NetlistInstance:
    """The reverse of ``_render_lvnet_global_variable``: a ``read`` becomes a
    SOURCE (one output, no inputs), a ``write`` a SINK (one input driven by the
    parsed ``source``, no outputs) -- exactly as ``_reconstruct_local_variable``,
    plus the Global VI and control the line names. The terminal type is the
    honest ``"?"`` (not in the text)."""
    target = registry[item.handle]
    if item.is_write:
        assert item.source is not None
        source = parse_source_token(item.source, registry)
        net = source if isinstance(source, NetRef) else None
        default = source if isinstance(source, DefaultValue) else None
        binding = NetlistTerminalBinding(
            name=item.control,
            type="?",
            net=net,
            default=default,
            inverted=False,
            lv_type=None,
        )
        return NetlistInstance(
            uid=target.uid,
            name=item.control,
            occurrence=None,
            inputs=[binding],
            outputs=[],
            kind=NetlistInstanceKind.GLOBAL_VARIABLE,
            global_vi=item.global_vi,
            access="write",
        )
    ref = node_terminal(target.uid, item.control)
    return NetlistInstance(
        uid=target.uid,
        name=item.control,
        occurrence=None,
        inputs=[],
        outputs=[NetlistOutput(net=ref, type="?", lv_type=None)],
        kind=NetlistInstanceKind.GLOBAL_VARIABLE,
        global_vi=item.global_vi,
        access="read",
    )


def _written_lines(
    item: ParsedNode,
) -> list[tuple[ParsedTerminalLine, WrittenTerminal]]:
    """Each Terminal line of ``item`` with the index and element flag the text
    gives it."""
    kind = _REVERSE_INSTANCE_KEYWORDS.get(item.kind)
    row = kind is not None and is_row_kind(kind)
    written = written_terminals(
        [
            (t.direction, TerminalToken(t.name, t.path, t.index), t.hidden)
            for t in item.terminals
        ],
        row=row,
    )
    return list(zip(item.terminals, written, strict=True))


def _reconstruct_instance(
    item: ParsedNode,
    registry: dict[str, HandleTarget],
    types: TypeTable,
    fresh_uid: _UidSource,
) -> NetlistInstance:
    assert item.handle is not None
    target = registry[item.handle]
    kind_enum = _REVERSE_INSTANCE_KEYWORDS.get(item.kind)
    if kind_enum is None:
        raise LvnetReconstructError(f"unrecognized node keyword: {item.kind!r}")

    qualified_name: str | None = None
    object_name: str | None = None
    method_name: str | None = None
    access: str | None = None
    library: str | None = None
    library_unreadable: str | None = None
    script: str | None = None
    component = item.component
    if kind_enum in _LVNET_SCRIPT_KINDS:
        script = None if component is None else unescape_lvnet_string(component)
    elif kind_enum is NetlistInstanceKind.FUNCTION:
        qualified_name = target.name
    elif kind_enum is NetlistInstanceKind.SUBVI:
        qualified_name = target.name if component is None else component
    elif component is None:
        raise LvnetReconstructError(
            f"node {item.handle!r} has no ' : <component>' (§7)"
        )
    elif kind_enum is NetlistInstanceKind.SHARED_VARIABLE:
        shared = split_shared_variable_component(component)
        library, access = shared.library, shared.access
        library_unreadable = shared.library_unreadable
    elif kind_enum is NetlistInstanceKind.PROPERTY_NODE:
        object_name = component
    elif kind_enum is NetlistInstanceKind.INVOKE_NODE:
        object_name, sep, method_name = component.rpartition(".")
        if not sep:
            object_name, method_name = component, "?"

    inputs: list[NetlistTerminalBinding] = []
    outputs: list[NetlistOutput] = []
    for t, written in _written_lines(item):
        lv_type = types.read(t.type)
        if t.direction == "in":
            if t.driver is not None:
                net = require_netref(parse_source_token(t.driver, registry, lv_type))
                default = None
            elif t.default is not None:
                net = None
                default = unwired_default(t.default, lv_type)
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
                    required=t.required,
                    lv_type=lv_type,
                    index=written.index,
                    path=t.path,
                    element=written.element,
                    hidden=t.hidden,
                )
            )
        else:
            ref = NodeTerminal(
                node_uid=target.uid,
                name=t.name,
                index=written.index,
                path=t.path,
                element=written.element,
            )
            outputs.append(
                NetlistOutput(net=ref, type=t.type, lv_type=lv_type, hidden=t.hidden)
            )

    return NetlistInstance(
        uid=target.uid,
        name=target.name,
        occurrence=None,
        inputs=inputs,
        outputs=outputs,
        kind=kind_enum,
        qualified_name=qualified_name,
        object_name=object_name,
        method_name=method_name,
        access=access,
        library=library,
        library_unreadable=library_unreadable,
        settings=item.settings,
        script=script,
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
    )


def _uninitialized_register(lv_type: LVType | None) -> DefaultValue:
    """The ``init`` of a register whose initializer is unwired: it takes the
    value it held when the VI last ran, so the text names no value."""
    return unwired_default(_LVNET_UNWIRED_KEYWORD, lv_type)


def _reconstruct_feedback(
    item: ParsedFeedback, registry: dict[str, HandleTarget], types: TypeTable
) -> NetlistFeedback:
    held = types.read(item.type) if item.type is not None else None
    init = (
        _uninitialized_register(held)
        if item.init == _LVNET_UNWIRED_KEYWORD
        else require_netref(parse_source_token(item.init, registry, held))
    )
    recur = (
        require_netref(parse_source_token(item.next, registry, held))
        if item.next is not None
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
    )


def _declared_type(
    text: str | None,
    types: TypeTable,
) -> TunnelType:
    """The type a register or tunnel header states (``?`` when it states none)."""
    if text is None:
        return TunnelType()
    return TunnelType(text, types.read(text))


def _reconstruct_shift_register(
    sr: ParsedShiftRegister,
    registry: dict[str, HandleTarget],
    types: TypeTable,
) -> MuMerge:
    lv_type = types.read(sr.type) if sr.type is not None else None
    init = (
        _uninitialized_register(lv_type)
        if sr.init is None
        else require_netref(parse_source_token(sr.init, registry, lv_type))
    )
    recur = (
        require_netref(parse_source_token(sr.each, registry, lv_type))
        if sr.each is not None
        else None
    )
    return MuMerge(
        net=structure_terminal(sr.net),
        init=init,
        recur=recur,
        tunnel_type=_declared_type(sr.type, types),
    )


def _reconstruct_tunnel(
    t: ParsedTunnel,
    registry: dict[str, HandleTarget],
    types: TypeTable,
) -> EtaMerge:
    mode_text = t.mode
    conditional = False
    if mode_text.endswith("+conditional"):
        conditional = True
        mode_text = mode_text[: -len("+conditional")]
    mode = _REVERSE_TUNNEL_MODE_WORD.get(mode_text)
    if mode is None:
        raise LvnetReconstructError(f"unrecognized tunnel mode word: {t.mode!r}")
    value = parse_source_token(
        t.source, registry, types.read(t.type) if t.type is not None else None
    )
    condition = (
        require_netref(parse_source_token(t.condition, registry))
        if t.condition is not None
        else None
    )
    return EtaMerge(
        net=structure_terminal(t.net),
        mode=mode,
        conditional=conditional,
        value=value,
        condition=condition,
        tunnel_type=_declared_type(t.type, types),
    )


def _reconstruct_scope_untyped(
    item: ParsedScope,
    registry: dict[str, HandleTarget],
    types: TypeTable,
    fresh_uid: _UidSource,
) -> NetlistScope:
    def body_of(parsed_body: tuple[ParsedBodyItem, ...]) -> list[NetlistItem]:
        return _reconstruct_items(parsed_body, registry, types, fresh_uid)

    tunnels = declared_tunnel_types(item, types.read)
    inputs = [structure_input(d, registry, tunnels) for d in item.inputs]

    if item.kind == "case":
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
        # The builder keys a frame's output by "default" if is_default else its
        # label: both sides must agree, or a default frame's case is dropped
        # (two frames both labeled "Error", only one the default).
        outputs = case_outputs(
            item.frames,
            ["default" if f.is_default else f.label for f in frames],
            registry,
            tunnels,
        )
        selector = None
        declared_selector = tunnels.get(("in", CASE_SELECTOR_TERMINAL))
        selector_type = declared_selector.lv_type if declared_selector else None
        if item.selector is not None and item.selector != "?":
            selector = require_netref(
                parse_source_token(
                    item.selector,
                    registry,
                    selector_type,
                )
            )
        case_uid = item.uid
        if case_uid is None:
            case_uid = _first_structure_uid(outputs)
        return NetlistScope(
            uid=case_uid if case_uid is not None else fresh_uid.next("case"),
            kind="case",
            selector=selector,
            frames=frames,
            outputs=outputs,
            inputs=inputs,
            settings=item.settings,
        )

    if item.kind in ("for-loop", "while-loop"):
        kind = "while" if item.kind == "while-loop" else "for"
        frame = NetlistFrame(
            label="", value="", is_default=False, body=body_of(item.body)
        )
        mu_list = [
            _reconstruct_shift_register(sr, registry, types)
            for sr in item.shift_registers
        ]
        eta_list = [_reconstruct_tunnel(t, registry, types) for t in item.tunnels]
        condition_mode = (
            item.settings.stop
            if isinstance(item.settings, ForLoopSettings | WhileLoopSettings)
            else None
        )
        wires = LoopWires(item, registry, tunnels)
        if (condition_mode is not None) != wires.has_condition:
            raise LvnetReconstructError(
                f"a {item.kind} with a conditional terminal needs exactly one "
                f"'{_LVNET_LOOP_CONDITION_TERMINAL}' line, and one without has none"
            )
        loop_uid = item.uid
        if loop_uid is None:
            loop_uid = (
                _first_structure_uid([*mu_list, *eta_list]) or wires.structure_uid
            )
        return NetlistScope(
            uid=loop_uid if loop_uid is not None else fresh_uid.next("loop"),
            kind=kind,
            selector=wires.selector,
            frames=[frame],
            outputs=[*mu_list, *eta_list],
            inputs=wires.inputs,
            settings=item.settings,
            count=wires.count,
        )

    if item.kind in ("flat-sequence", "stacked-sequence"):
        values = [_sequence_frame_value(f.label) for f in item.frames]
        frames = [
            NetlistFrame(label=v, value=v, is_default=False, body=body_of(f.body))
            for f, v in zip(item.frames, values, strict=True)
        ]
        outputs = sequence_outputs(item.frames, values, registry, tunnels)
        sequence_uid = item.uid or _first_structure_uid([*outputs, *inputs])
        return NetlistScope(
            uid=sequence_uid
            if sequence_uid is not None
            else fresh_uid.next("sequence"),
            kind="sequence",
            selector=None,
            frames=frames,
            outputs=outputs,
            sequence_is_flat=(item.kind == "flat-sequence"),
            inputs=inputs,
        )

    if item.kind in ("diagram-disable", "conditional-disable", "type-specialization"):
        disable_kind = _REVERSE_DISABLE_KEYWORD.get(item.kind)
        if disable_kind is None:
            raise LvnetReconstructError(f"unrecognized disable kind: {item.kind!r}")
        labels = [disabled_frame_value(f.label, disable_kind) for f in item.frames]
        frames = [
            NetlistFrame(
                label=label,
                value=label,
                is_default=f.is_default,
                body=body_of(f.body),
            )
            for f, label in zip(item.frames, labels, strict=True)
        ]
        disabled_outputs = case_outputs(
            item.frames,
            ["default" if f.is_default else f.label for f in frames],
            registry,
            tunnels,
        )
        disabled_uid = item.uid or _first_structure_uid([*disabled_outputs, *inputs])
        return NetlistScope(
            uid=disabled_uid
            if disabled_uid is not None
            else fresh_uid.next("disabled"),
            kind="disabled",
            selector=None,
            frames=frames,
            disable_kind=disable_kind,
            outputs=disabled_outputs,
            inputs=inputs,
        )

    if item.kind == "event-structure":
        labels = [unescape_lvnet_string(f.label) for f in item.frames]
        frames = [
            NetlistFrame(
                label=label, value=label, is_default=False, body=body_of(f.body)
            )
            for f, label in zip(item.frames, labels, strict=True)
        ]
        event_outs = event_outputs(item.frames, labels, registry, tunnels)
        event_uid = item.uid or _first_structure_uid([*event_outs, *inputs])
        return NetlistScope(
            uid=event_uid if event_uid is not None else fresh_uid.next("event"),
            kind="event",
            selector=None,
            frames=frames,
            outputs=event_outs,
            inputs=inputs,
        )

    if item.kind == _LVNET_INPLACE_SCOPE_KEYWORD:
        # A single implicit body (like a loop) plus one drive per
        # ``inplace_<uid>::put<k> = <source>`` line. The header's verbose
        # ``(id <uid>)`` suffix is the preferred uid source; a drive net
        # spells it too, and a fresh uid is the honest fallback when the text
        # was terse and drove nothing.
        frame = NetlistFrame(
            label="", value="", is_default=False, body=body_of(item.body)
        )
        border_drives = [
            InPlaceBorderDrive(
                net=structure_terminal(d.net),
                value=require_netref(parse_source_token(d.source, registry)),
            )
            for d in item.drives
        ]
        inplace_uid = item.uid or _first_structure_uid(border_drives)
        return NetlistScope(
            uid=inplace_uid if inplace_uid is not None else fresh_uid.next("inplace"),
            kind="inplace",
            selector=None,
            frames=[frame],
            outputs=[*border_drives],
        )

    raise LvnetReconstructError(f"unrecognized scope kind: {item.kind!r}")


def _reconstruct_scope(
    item: ParsedScope,
    registry: dict[str, HandleTarget],
    types: TypeTable,
    fresh_uid: _UidSource,
) -> NetlistScope:
    """The structure ``item`` says, each tunnel typed as its header declares it."""
    scope = _reconstruct_scope_untyped(item, registry, types, fresh_uid)
    declared = declared_tunnel_types(item, types.read)
    scope.outputs, scope.inputs = with_declared_types(
        scope.outputs, scope.inputs, declared
    )
    return scope


def _sequence_frame_value(label: str) -> str:
    """A Sequence frame's value from its ``[i]`` header label."""
    if label.startswith("[") and label.endswith("]"):
        return label[1:-1]
    return label


def _first_structure_uid(
    nets: Sequence[ScopeOutput | StructureInput],
) -> str | None:
    """The structure uid the first of a structure's own nets names: terse text
    writes no ``(id <uid>)`` on the header, but every net of the structure
    (``event_<uid>::out0``, ``sequence_<uid>::in1``) spells it."""
    return nets[0].net.structure_uid if nets else None


def _check_terminal_line_order(items: tuple[ParsedBodyItem, ...]) -> None:
    """A body writes its ``read`` lines before everything else and its indicator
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
            line = "'read front-panel::<label>'" if here == 0 else "an item"
            after = "an indicator drive" if stage == 2 else "another item"
            raise LvnetReconstructError(
                f"{line} comes after {after}: a body writes its 'read' lines "
                f"first and its indicator drives last"
            )
        stage = max(stage, here)


def _reconstruct_items(
    items: tuple[ParsedBodyItem, ...],
    registry: dict[str, HandleTarget],
    types: TypeTable,
    fresh_uid: _UidSource,
) -> list[NetlistItem]:
    out: list[NetlistItem] = []
    for item in items:
        if isinstance(item, ParsedNode):
            out.append(_reconstruct_instance(item, registry, types, fresh_uid))
        elif isinstance(item, ParsedLocalVariable):
            out.append(_reconstruct_local_variable(item, registry))
        elif isinstance(item, ParsedVIServerReference):
            out.append(_reconstruct_vi_server_reference(item, registry))
        elif isinstance(item, ParsedGlobalVariable):
            out.append(_reconstruct_global_variable(item, registry))
        elif isinstance(item, ParsedConstant):
            out.append(_reconstruct_constant(item, registry, types))
        elif isinstance(item, ParsedFeedback):
            out.append(_reconstruct_feedback(item, registry, types))
        elif isinstance(item, ParsedScope):
            out.append(_reconstruct_scope(item, registry, types, fresh_uid))
        elif isinstance(item, ParsedIndicatorDrive):
            out.append(
                NetlistIndicatorDrive(
                    indicator_drive_output(item, registry, placed=True)
                )
            )
        elif isinstance(item, ParsedControlRead):
            out.append(NetlistControlRead(item.name, item.uid))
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


def _reconstruct_dependency(
    d: ParsedDependency,
    types: TypeTable,
) -> NetlistDependency:
    interface = []
    for t in d.interface:
        lv_type = types.read(t.type)
        interface.append(
            ConnectorPaneTerminal(
                name=t.name,
                type=t.type,
                direction=t.direction,
                index=t.index,
                wiring_requirement=t.requirement,
                default=parse_pane_default(t.default, lv_type),
                lv_type=lv_type,
                starts_hidden=None,
                enable_state=None,
                mechanical_action=None,
            )
        )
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
    )


def _pane_terminal_of_row(
    t: ParsedBoundaryTerminal,
    types: TypeTable,
) -> ConnectorPaneTerminal:
    """The connector-pane terminal one ``front-panel :`` row says."""
    lv_type = types.read(t.type)
    default = parse_pane_default(t.default, lv_type)
    caption, caption_visible, starts_hidden, enable_state, mechanical_action = (
        pane_values(t.settings)
    )
    return ConnectorPaneTerminal(
        name=t.name,
        type=t.type,
        direction="input" if t.direction == "in" else "output",
        index=t.index,
        wiring_requirement=t.requirement,
        default=default,
        lv_type=lv_type,
        caption=caption,
        caption_visible=caption_visible,
        starts_hidden=starts_hidden,
        enable_state=enable_state,
        mechanical_action=mechanical_action,
        terminal_uid=t.uid,
    )


def reconstruct_module(parsed: ParsedLvnet) -> NetlistModule:
    """Build a ``NetlistModule`` from ``parse_lvnet``'s output such that
    ``render_lvnet(reconstruct_module(parsed), verbose=True)`` reproduces
    the ORIGINAL text byte-for-byte (assuming ``parsed`` was itself parsed
    from a real ``render_lvnet`` output) -- see the module docstring for
    the handle/net/type re-derivation strategy.
    """
    types = TypeTable({k: (v.def_text, v.path) for k, v in parsed.types.items()})
    fresh_uid = _UidSource()

    registry: dict[str, HandleTarget] = {}
    registry[TYPES_KEY] = HandleTarget(name="", uid="", is_constant=False, types=types)
    registry[DESCRIPTIONS_KEY] = HandleTarget(
        name="", uid="", is_constant=False, descriptions=parsed.wire_descriptions
    )
    _index_handles(parsed.body, registry, types)

    for terminal in parsed.boundary:
        target = HandleTarget(
            name=terminal.name,
            uid=terminal.uid or "",
            is_constant=False,
            is_boundary=True,
        )
        registry.setdefault(control_reference_text(terminal.name, None), target)
        if terminal.uid is not None:
            registry[control_reference_text(terminal.name, terminal.uid)] = target
        if terminal.direction == "out":
            registry.setdefault(
                indicator_type_key(terminal.name),
                HandleTarget(
                    name=terminal.name,
                    uid=terminal.uid or "",
                    is_constant=False,
                    lv_type=types.read(terminal.type),
                ),
            )

    check_shared_references(parsed, registry)
    body = _reconstruct_items(parsed.body, registry, types, fresh_uid)
    mark_read_outputs(body, referenced_terminals(parsed, registry))

    # A boundary line with NO ``@<index>`` is an OFF-PANE front-panel
    # control/indicator: a ``connector_pane.terminals`` entry only (an off-pane
    # indicator something drives also has an indicator drive line).
    panes = [(t, _pane_terminal_of_row(t, types)) for t in parsed.boundary]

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
