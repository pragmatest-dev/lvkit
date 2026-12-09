"""Netlist IR -> JSON projection.

Extracted from ``netlist.py`` (see that module's docstring for the overall
graph -> netlist pipeline). This module holds the ``to_dict`` cluster: the
structured, JSON-able counterpart to ``render_lvnet``'s text projection.
Self-contained -- it only calls model types and its own helpers, never
``netlist.py``'s render/build machinery.
"""

from __future__ import annotations

from dataclasses import asdict as _dataclass_asdict
from typing import Any

from ..models import LVType, TunnelMode, keeps_default_bytes
from .lvnet_front_panel_line import stored_disabled_state, stored_mechanical_action
from .lvnet_grammar import _LVNET_SCRIPT_KINDS
from .lvnet_node_settings import (
    feedback_header_settings,
    instance_settings_to_json,
)
from .lvnet_settings import settings_to_json
from .lvnet_value_write import value_text
from .models import (
    vi_health_to_dict,
    vi_properties_to_dict,
)
from .netlist_events import NetlistEvent
from .netlist_fp_placement import placed_scopes
from .netlist_frame_text import frame_key_text, frame_label_text, frame_value_text
from .netlist_models import (
    ConnectorPaneTerminal,
    DefaultValue,
    EtaMerge,
    FeedbackRef,
    FrameOutputDrive,
    GammaCase,
    GammaMerge,
    MuMerge,
    NetlistComponent,
    NetlistConstant,
    NetlistControlRead,
    NetlistDependency,
    NetlistFeedback,
    NetlistIndicatorDrive,
    NetlistInstance,
    NetlistInstanceKind,
    NetlistItem,
    NetlistModule,
    NetlistOutput,
    NetlistPropertyAccess,
    NetlistScope,
    NetlistTerminalBinding,
    NetRef,
    ReferenceTargetKind,
    ScopeOutput,
    ScopeTerminal,
    SequenceLocalDrive,
    SequenceLocalUnreadable,
)
from .netlist_value import default_value_text
from .netref_text import (
    NetNames,
    binding_terminal_name,
    feedback_ref_text,
    net_names,
    ref_bare,
    ref_node,
    ref_occurrence,
    ref_terminal,
    structure_terminal_text,
)
from .op_walk import ComponentPort, port_type_text
from .typedef import (
    TypedefField,
    TypedefInfo,
    TypedefRef,
    field_default,
    field_elements,
    info_default,
    info_elements,
)


def _netref_to_dict(ref: NetRef, names: NetNames) -> dict[str, Any]:
    return {
        "node": ref_node(ref, names.names_by_uid),
        "terminal": ref_terminal(ref, names),
        "occurrence": ref_occurrence(ref, names.occurrence_by_uid),
        "bare": ref_bare(ref, names),
    }


def _event_to_dict(event: NetlistEvent) -> dict[str, Any]:
    source = {"kind": type(event.source).__name__, **_dataclass_asdict(event.source)}
    return {
        "source": source,
        "type_code": event.type_code,
        "lock_front_panel": event.lock_front_panel,
        "reg_flags_other": event.reg_flags_other,
    }


def _frame_to_dict(
    scope: NetlistScope, position: int, names: NetNames, *, verbose: bool = False
) -> dict[str, Any]:
    frame = scope.frames[position]
    shown: dict[str, Any] = {
        "label": frame_label_text(scope, position),
        "value": frame_value_text(scope, position),
        "is_default": frame.is_default,
        "active": frame.active,
        "passthrough": frame.passthrough,
        # ``_item_to_dict`` returns ``None`` for a Phase A ``NetlistConstant``
        # -- not part of the JSON shape (see ``_item_to_dict``'s
        # docstring) -- filtered here so
        # the JSON output never shows one.
        "body": [
            d
            for i in frame.body
            if (d := _item_to_dict(i, names, verbose=verbose)) is not None
        ],
    }
    if frame.events:
        shown["events"] = [_event_to_dict(e) for e in frame.events]
    return shown


def _merge_source_to_dict(
    source: NetRef | DefaultValue, names: NetNames
) -> dict[str, Any]:
    if isinstance(source, DefaultValue):
        return {
            "kind": "default",
            "type": _type_text(source.lv_type, "?"),
            "literal": default_value_text(source),
        }
    return _netref_to_dict(source, names)


def _gamma_case_to_dict(
    case: GammaCase, scope: NetlistScope, names: NetNames
) -> dict[str, Any]:
    return {
        "frame": frame_key_text(scope, case.position),
        "source": _merge_source_to_dict(case.source, names),
    }


def _mode_to_json(mode: TunnelMode | None) -> str | None:
    """A loop tunnel's mode as a lower-case token (``indexing``,
    ``last_value``, ``concatenating``, ``passthrough``)."""
    return mode.value.lower() if mode is not None else None


def _gamma_to_dict(
    gamma: GammaMerge, scope: NetlistScope, names: NetNames
) -> dict[str, Any]:
    return {
        "net": structure_terminal_text(gamma.net, names),
        "kind": "tunnel",
        "selector": (
            _netref_to_dict(gamma.selector, names) if gamma.selector else None
        ),
        "cases": [_gamma_case_to_dict(c, scope, names) for c in gamma.cases],
    }


def _mu_to_dict(mu: MuMerge, names: NetNames) -> dict[str, Any]:
    return {
        "net": structure_terminal_text(mu.net, names),
        "kind": "shift_register",
        "next_value": (
            _netref_to_dict(mu.recur, names) if mu.recur is not None else None
        ),
    }


def _eta_to_dict(eta: EtaMerge, names: NetNames) -> dict[str, Any]:
    return {
        "net": structure_terminal_text(eta.net, names),
        "kind": "tunnel",
        "condition": (
            _netref_to_dict(eta.condition, names) if eta.condition is not None else None
        ),
        "value": _merge_source_to_dict(eta.value, names),
    }


def _sequence_local_drive_to_dict(
    drive: SequenceLocalDrive, scope: NetlistScope, names: NetNames
) -> dict[str, Any]:
    return {
        "net": structure_terminal_text(drive.net, names),
        "kind": "sequence_local",
        "frame": frame_value_text(scope, drive.position),
        "value": _netref_to_dict(drive.value, names),
    }


def _sequence_local_unreadable_to_dict(
    unreadable: SequenceLocalUnreadable, scope: NetlistScope, names: NetNames
) -> dict[str, Any]:
    return {
        "net": structure_terminal_text(unreadable.net, names),
        "kind": "sequence_local",
        "frame": frame_value_text(scope, unreadable.position),
        "unreadable": unreadable.reason,
    }


def _frame_output_drive_to_dict(
    drive: FrameOutputDrive, scope: NetlistScope, names: NetNames
) -> dict[str, Any]:
    return {
        "net": structure_terminal_text(drive.net, names),
        "kind": "frame_output",
        "frame": frame_value_text(scope, drive.position),
        "value": _netref_to_dict(drive.value, names),
    }


def _terminal_to_dict(terminal: ScopeTerminal, names: NetNames) -> dict[str, Any]:
    """A Terminal line of a structure: its net, direction, declared type, hidden
    flag, the wire into it (the type default when unwired; absent for an output) and
    a loop tunnel's mode, a shift register's depth and extra initializers and the
    frame that wires a sequence local."""
    return {
        "net": structure_terminal_text(terminal.net, names),
        "direction": terminal.direction,
        "type": _type_text(terminal.declared.lv_type, "?"),
        "hidden": terminal.hidden,
        "source": (
            _merge_source_to_dict(terminal.source, names)
            if terminal.source is not None
            else None
        ),
        "mode": _mode_to_json(terminal.mode),
        "conditional": terminal.conditional,
        "depth": terminal.depth,
        "frame": terminal.frame,
        "initial_values_back": [_merge_source_to_dict(b, names) for b in terminal.back],
    }


def _merge_to_dict(
    merge: ScopeOutput, scope: NetlistScope, names: NetNames
) -> dict[str, Any]:
    if isinstance(merge, GammaMerge):
        return _gamma_to_dict(merge, scope, names)
    if isinstance(merge, MuMerge):
        return _mu_to_dict(merge, names)
    if isinstance(merge, SequenceLocalDrive):
        return _sequence_local_drive_to_dict(merge, scope, names)
    if isinstance(merge, SequenceLocalUnreadable):
        return _sequence_local_unreadable_to_dict(merge, scope, names)
    if isinstance(merge, FrameOutputDrive):
        return _frame_output_drive_to_dict(merge, scope, names)
    return _eta_to_dict(merge, names)


def _component_to_dict(comp: NetlistComponent) -> dict[str, Any]:
    return {
        "name": comp.name,
        "inputs": [{"name": p.name, "type": _port_type_text(p)} for p in comp.inputs],
        "outputs": [
            {"name": p.name, "type": _port_type_text(p)} for p in comp.outputs
        ],
    }


def _property_access_to_dict(
    access: NetlistPropertyAccess, names: NetNames
) -> dict[str, Any]:
    return {
        "name": ".".join(access.segments).strip(),
        "direction": access.direction,
        "net": (_netref_to_dict(access.net, names) if access.net is not None else None),
    }


def _feedback_to_dict(fb: NetlistFeedback, names: NetNames) -> dict[str, Any]:
    """A standalone Feedback Node body item -- the JSON counterpart of
    ``render_lvnet``'s ``feedback-node#<uid>`` lines (see
    ``_render_lvnet_feedback``). ``net`` leads (matching ``_gamma_to_dict`` /
    ``_mu_to_dict`` / ``_eta_to_dict``'s key order): the text of a wire from the
    node, then the ``kind`` discriminator (here always ``"feedback"``,
    distinguishing this from the ``instance``/``scope`` body-item kinds
    ``_item_to_dict`` also tags)."""
    return {
        "net": feedback_ref_text(FeedbackRef(fb.uid)),
        "kind": "feedback",
        "uid": fb.uid,
        "settings": settings_to_json(feedback_header_settings(fb.settings, None)),
        "initializer_on": fb.initializer_on,
        "initial_value": _merge_source_to_dict(fb.init, names),
        "next_value": (
            _netref_to_dict(fb.recur, names) if fb.recur is not None else None
        ),
    }


def _type_text(lv_type: LVType | None, unknown: str) -> str:
    """The JSON text of a type: its descriptor, or ``unknown`` when none is
    recorded."""
    return (lv_type.type_descriptor() if lv_type is not None else "") or unknown


def _port_type_text(port: ComponentPort) -> str | None:
    """The JSON text of a component port's type: ``None`` when the port records
    none."""
    return port_type_text(port) if port.recorded else None


def _lv_type_to_dict(lv_type: LVType) -> dict[str, Any]:
    """The FULL lossless structured type -- JSON's counterpart to lvnet's
    verbose-only ``types:`` section body (``lvnet_type_lossless_def``),
    but shaped as a direct recursive mirror of the ``LVType`` dataclass
    itself (every field, unflattened) rather than lvnet's by-name-
    deduplicated ``types:`` section: JSON has none of lvnet's line-length/whitespace
    pressure forcing a by-name indirection, so each terminal's own
    ``lv_type`` just nests its own full structure inline (repeated verbatim
    at every occurrence of the same named type -- still lossless, since a
    JSON reader pays no textual-length cost for the repetition, unlike
    lvnet's rendered text). ``verbose``-only caller (``netlist_to_dict``);
    never called for the default (non-verbose) output.

    - ``values``: ``{member_name: {"value": ordinal, "description": ...}}``,
      sorted by ordinal (mirrors ``lvnet_type_lossless_def``'s enum/ring
      ordinal order) -- ``None`` when the type has none loaded (an
      unresolved enum/ring, or any non-enum/ring kind).
    - ``fields``: ``[{"name": ..., "type": <recursive dict or None>}, ...]``
      in declared order -- ``None`` when the type has none loaded (an
      unresolved cluster/typedef_ref, or any non-cluster kind).
    - ``element_type``: the recursive dict for an array's element or a
      parametrized refnum's inner type -- ``None`` when absent.
    - every other ``LVType`` field carried through verbatim.
    - ``dotnet_type``: the full assembly-qualified .NET type of a .NET node's
      terminal; the key is absent for every other type.
    - ``unreadable``: why a type's descriptor could not be read; the key is
      absent for every type that read.
    """
    result: dict[str, Any] = {
        "kind": lv_type.kind.value,
        "underlying_type": lv_type.underlying_type,
        "ref_type": lv_type.ref_type,
        "classname": lv_type.classname,
        "values": (
            {
                name: {"value": ev.value, "description": ev.description}
                for name, ev in lv_type.values.items()
            }
            if lv_type.values is not None
            else None
        ),
        "fields": (
            [
                {
                    "name": f.name,
                    "type": _lv_type_to_dict(f.type) if f.type is not None else None,
                }
                for f in lv_type.fields
            ]
            if lv_type.fields is not None
            else None
        ),
        "element_type": (
            _lv_type_to_dict(lv_type.element_type)
            if lv_type.element_type is not None
            else None
        ),
        "dimensions": lv_type.dimensions,
        "typedef_path": lv_type.typedef_path,
        "typedef_name": lv_type.typedef_name,
        "description": lv_type.description,
        "measure_flavor": lv_type.measure_flavor,
        "user_event_name": lv_type.user_event_name,
    }
    if lv_type.event_rows is not None:
        # Only an Event Registration refnum has rows: the event each registers.
        result["event_rows"] = [
            {"name": row.name, "event_type": row.event_type}
            for row in lv_type.event_rows
        ]
    if lv_type.dotnet_type is not None:
        # Only a .NET node's terminal has one: the assembly-qualified name.
        result["dotnet_type"] = lv_type.dotnet_type.qualified
    # Only a driver reference stores a class and a library; only an I/O name type
    # stores a kind (the number the file stores) and, for a user-defined one, its
    # own name.
    for key, stored in (
        ("ref_ident", lv_type.ref_ident),
        ("ref_type_name", lv_type.ref_type_name),
        ("tag_code", lv_type.tag_code),
        ("tag_ident", lv_type.tag_ident),
    ):
        if stored is not None:
            result[key] = stored
    if lv_type.unreadable is not None:
        # Only a type whose descriptor could not be read has one: why.
        result["unreadable"] = lv_type.unreadable
    return result


def _pane_identity_to_dict(t: ConnectorPaneTerminal) -> dict[str, Any]:
    """A front-panel terminal's class, stored class and uids, each only when the
    file records it (the JSON counterpart of the verbose settings of its
    front-panel line)."""
    fields = {
        "class": t.control_class,
        "element_class": t.element_control_class,
        "stored_class": t.stored_class,
        "element_stored_class": t.element_stored_class,
        "front_panel_uid": t.front_panel_uid,
        "block_diagram_uid": t.terminal_uid,
    }
    return {key: value for key, value in fields.items() if value is not None}


def _dependency_terminal_to_dict(t: ConnectorPaneTerminal) -> dict[str, Any]:
    """One ``uses:`` dependency's own interface terminal -- the JSON
    counterpart of its ``uses:`` connector-pane line (``interface_line_text``):
    name, type and direction. ``verbose``-only caller (``_dependency_to_dict``)."""
    d: dict[str, Any] = {
        "name": t.name,
        "type": t.type_label(),
        "direction": t.direction,
    }
    if t.lv_type is not None:
        d["lv_type"] = _lv_type_to_dict(t.lv_type)
    return d


def _dependency_to_dict(dep: NetlistDependency) -> dict[str, Any]:
    """One ``uses:`` manifest entry -- the JSON counterpart of
    ``render_lvnet_uses``'s rendered line (+ its verbose-only nested
    interface). ``verbose``-only caller (``netlist_to_dict``); ``interface``
    is omitted entirely (never an empty list) when this dependency has none
    loaded -- a ``class``/``typedef`` dependency, or an unresolved ``subVI``
    (see ``NetlistDependency.interface`` docstring)."""
    d: dict[str, Any] = {
        "kind": dep.kind.value,
        "qualified": dep.qualified,
        "path": dep.path,
    }
    if dep.unreadable is not None:
        d["unreadable"] = dep.unreadable
    if dep.missing:
        d["missing"] = True
    if dep.found is not None:
        d["found"] = dep.found
    if dep.sha256 is not None:
        d["sha256"] = dep.sha256
    if dep.pattern is not None:
        d["pattern"] = dep.pattern
    if dep.interface:
        d["interface"] = [_dependency_terminal_to_dict(t) for t in dep.interface]
    if dep.type_specializations:
        d["settings"] = [
            {"frame": s.frame, "id": s.uid} for s in dep.type_specializations
        ]
    return d


def _instance_input_to_dict(
    b: NetlistTerminalBinding, names: NetNames, *, verbose: bool
) -> dict[str, Any]:
    d: dict[str, Any] = {
        "terminal": binding_terminal_name(b),
        "net": _netref_to_dict(b.net, names),  # type: ignore[arg-type]
        "inverted": b.inverted,
    }
    if verbose and b.lv_type is not None:
        d["lv_type"] = _lv_type_to_dict(b.lv_type)
    return d


def _instance_output_to_dict(
    o: NetlistOutput, names: NetNames, *, verbose: bool
) -> dict[str, Any]:
    d = _netref_to_dict(o.net, names)
    if verbose and o.lv_type is not None:
        d["lv_type"] = _lv_type_to_dict(o.lv_type)
    return d


def _item_to_dict(
    item: NetlistItem, names: NetNames, *, verbose: bool = False
) -> dict[str, Any] | None:
    """One body item, tagged with a ``kind`` discriminator so the
    ``instance``/``scope``/``feedback`` union survives JSON (``asdict`` would
    erase it). Returns ``None`` for a Phase A ``NetlistConstant`` -- the JSON
    shape does not surface a constant (only ``render_lvnet`` does); callers
    filter the ``None`` out (see
    ``_frame_to_dict``/``netlist_to_dict``) so the JSON output never shows
    one.

    ``verbose`` (default ``False``, threaded from ``netlist_to_dict``)
    additionally nests each wired input/output's own structured ``lv_type``
    (see ``_instance_input_to_dict``/``_instance_output_to_dict``) -- terse
    output is completely unaffected."""
    if isinstance(item, NetlistConstant | NetlistIndicatorDrive | NetlistControlRead):
        # A placed terminal's line is the ``scope`` of its own ``inputs`` /
        # ``outputs`` entry (``_scope_entry``), not a body item.
        return None
    if isinstance(item, NetlistInstance):
        # Phase A: ``item.inputs`` now carries EVERY real terminal, wired or
        # not (see ``NetlistTerminalBinding``) -- the JSON shape shows only
        # wired ones, so filter down to the wired bindings.
        wired_inputs = [b for b in item.inputs if b.net is not None]
        instance: dict[str, Any] = {
            "kind": "instance",
            "uid": item.uid,
            "name": item.name,
            # The callee's class/lib-qualified identity (bare ``name`` stays the
            # lookup key); a dynamic-dispatch call reports its declaring parent.
            "qualified_name": item.qualified_name,
            "occurrence": item.occurrence,
            # Every setting of the node's header, as verbose lvnet writes them.
            "settings": instance_settings_to_json(item),
            # Property Node / Invoke Node only (see NetlistInstance
            # docstring) -- ``None``/``[]`` for every other instance kind.
            "object": item.object_name,
            # Invoke Node only -- the method it calls. ``None`` otherwise.
            "method": item.method_name,
            "properties": [_property_access_to_dict(p, names) for p in item.properties],
            "inputs": [
                _instance_input_to_dict(b, names, verbose=verbose) for b in wired_inputs
            ],
            "outputs": [
                _instance_output_to_dict(o, names, verbose=verbose)
                for o in item.outputs
            ],
        }
        if item.kind in _LVNET_SCRIPT_KINDS:
            # A Formula Node / Expression Node: its formula text (``null`` when
            # the VI stores none where lvkit reads it).
            instance["script"] = item.script
        if item.kind == NetlistInstanceKind.GLOBAL_VARIABLE:
            # A global variable names the Global VI and the control of it that
            # it reads or writes -- it has no ``qualified_name`` of a callee.
            instance["kind"] = "global_variable"
            instance["global_vi"] = item.global_vi
            instance["control"] = item.name
            instance["access"] = item.access
        elif item.kind == NetlistInstanceKind.VI_SERVER_REFERENCE:
            # A Control Reference constant: what it references -- ``target`` is
            # "This VI", "This Application" or "control" (then ``control`` names
            # it); ``null`` when the reference's type does not say.
            assert item.reference is not None
            instance["kind"] = "vi_server_reference"
            instance["target"] = (
                None
                if item.reference.kind is ReferenceTargetKind.UNKNOWN
                else item.reference.kind.value
            )
            control = item.reference.control
            instance["control"] = control.name if control else None
            instance["control_uid"] = control.terminal_uid if control else None
        elif item.kind == NetlistInstanceKind.SHARED_VARIABLE:
            instance["kind"] = "shared_variable"
            instance["library"] = item.library
            instance["variable"] = item.name
            instance["access"] = item.access
            instance["library_unreadable"] = item.library_unreadable
        return instance
    if isinstance(item, NetlistFeedback):
        return _feedback_to_dict(item, names)
    d: dict[str, Any] = {
        "kind": "scope",
        "uid": item.uid,
        "scope_kind": item.kind,
        "settings": settings_to_json(item.settings),
        "terminals": [_terminal_to_dict(t, names) for t in item.terminals],
        "frames": [
            _frame_to_dict(item, position, names, verbose=verbose)
            for position in range(len(item.frames))
        ],
        # Always present (empty for sequence/disabled/event scopes) -- see
        # NetlistScope.outputs docstring: a case scope's GammaMerge, or a
        # loop scope's MuMerge/EtaMerge, tagged-union by "kind".
        "outputs": [_merge_to_dict(m, item, names) for m in item.outputs],
    }
    # Loop-only facts (see NetlistScope docstring) -- omitted for non-loop
    # scope kinds rather than always-present-but-empty, to keep the JSON
    # shape for case/sequence/disabled/event scopes unchanged.
    if item.kind in ("for", "while"):
        d["condition"] = (
            _netref_to_dict(item.condition, names) if item.condition else None
        )
    return d


def _scope_entry(where: tuple[str, str | None] | None) -> dict[str, Any]:
    """``{"scope": {"uid": <structure uid>, "frame": <frame value>}}`` for a
    front-panel terminal that sits inside a structure (a loop or In Place
    Element body has ``"frame": null``); empty for one on the VI's own diagram,
    so those entries keep their shape."""
    if where is None:
        return {}
    uid, frame = where
    return {"scope": {"uid": uid, "frame": frame}}


def netlist_to_dict(module: NetlistModule, *, verbose: bool = False) -> dict[str, Any]:
    """The netlist IR as a faithful JSON-able tree — the STRUCTURED counterpart
    to :func:`render_lvnet`'s text projection.

    One canonical structure for every ``format="json"`` surface (describe, diff,
    the MCP tools) so they never drift into per-command ad-hoc shapes. Lossless
    against the IR: boundary ``inputs``/``outputs`` carry the FAITHFUL LabVIEW
    type label (not a Python annotation), the ``instance``/``scope`` union is
    ``kind``-tagged, and scopes nest their frames' bodies recursively.

    ``verbose`` (default ``False``, lvnet §11/§12) additionally surfaces:

    - each connector-pane terminal's full ``wiring_rule`` tri-state
      (+ unknown) -- non-verbose keeps the plain ``required: bool`` exactly
      as before;
    - a top-level ``dependencies`` array -- the JSON counterpart of lvnet's
      ``uses:`` manifest (each entry's own ``interface`` when it's a
      resolved ``subVI`` dependency), see ``_dependency_to_dict``;
    - each terminal's own structured ``lv_type`` (connector pane, boundary
      inputs/outputs, dependency interfaces, and every instance's wired
      input/output throughout ``body``) alongside the existing flattened
      ``type`` string -- the JSON counterpart of lvnet's ``types:``
      section, see ``_lv_type_to_dict``.

    Non-verbose keeps every one of these OMITTED entirely, so default output
    (and the netlist-from-graph parity test, which compares non-verbose
    output) is byte/JSON-identical to pre-verbose output.
    """
    placed = placed_scopes(module)
    names = net_names(module)
    result: dict[str, Any] = {
        "vi": module.vi_name,
        # Authored connector pane (pattern + canonically-ordered terminals), a
        # sibling to the connectivity inputs/outputs below.
        "connector_pane": {
            "pattern": module.connector_pane.pattern_id,
            "terminals": [
                {
                    "name": p.name,
                    "type": p.type_label(),
                    "direction": p.direction,
                    "index": p.index,
                    "required": p.is_required,
                    "default": (
                        value_text(p.default, p.lv_type)
                        if p.default is not None
                        and (
                            keeps_default_bytes(p.lv_type)
                            or not isinstance(p.default, str | int | float)
                        )
                        else p.default
                    ),
                    "caption": p.caption,
                    "caption_visible": p.caption_visible,
                    "unit_label": p.unit_label,
                    "unit_label_visible": p.unit_label_visible,
                    "starts_hidden": p.starts_hidden,
                    "enable_state": stored_disabled_state(p.enable_state),
                    "mechanical_action": stored_mechanical_action(p.mechanical_action),
                    **_scope_entry(
                        (placed.reads if p.direction == "input" else placed.drives).get(
                            p.terminal_uid or p.name
                        )
                    ),
                    **({"wiring_rule": p.wiring_requirement.value} if verbose else {}),
                    **(_pane_identity_to_dict(p) if verbose else {}),
                    **(
                        {"description": p.description}
                        if verbose and p.description
                        else {}
                    ),
                    **(
                        {"lv_type": _lv_type_to_dict(p.lv_type)}
                        if verbose and p.lv_type is not None
                        else {}
                    ),
                }
                for p in module.connector_pane.terminals
            ],
        },
        "inputs": [
            {
                "name": inp.name,
                "type": _type_text(inp.lv_type, "Any"),
                "caption": inp.caption,
                "caption_visible": inp.caption_visible,
                **_scope_entry(placed.reads.get(inp.terminal_uid or inp.name)),
                **(
                    {"lv_type": _lv_type_to_dict(inp.lv_type)}
                    if verbose and inp.lv_type is not None
                    else {}
                ),
            }
            for inp in module.inputs
        ],
        "outputs": [
            {
                "name": o.name,
                "type": _type_text(o.lv_type, "Any"),
                "source": _netref_to_dict(o.source, names) if o.source else None,
                "caption": o.caption,
                "caption_visible": o.caption_visible,
                **_scope_entry(placed.drives_by_output.get(id(o))),
                **(
                    {"lv_type": _lv_type_to_dict(o.lv_type)}
                    if verbose and o.lv_type is not None
                    else {}
                ),
            }
            for o in (*module.outputs, *module.off_pane_outputs)
        ],
        "components": [_component_to_dict(c) for c in module.components],
        # ``_item_to_dict`` returns ``None`` for a Phase A ``NetlistConstant``
        # -- filtered out, see its docstring.
        "body": [
            item_d
            for i in module.body
            if (item_d := _item_to_dict(i, names, verbose=verbose)) is not None
        ],
        "properties": vi_properties_to_dict(module.properties),
        "health": vi_health_to_dict(module.health),
        "class_context": (
            _dataclass_asdict(module.class_context)
            if module.class_context is not None
            else None
        ),
    }
    if module.description is not None:
        result["description"] = module.description
    if module.panes:
        result["panes"] = [{"uid": p.uid, "label": p.label} for p in module.panes]
    if module.front_panel_labels:
        result["front_panel_labels"] = [
            {"uid": label.uid, "text": label.text}
            for label in module.front_panel_labels
        ]
    if module.tags:
        result["tags"] = [
            {
                "name": tag.name,
                "type": tag.type_text(),
                "value": tag.value_text(),
                "undecoded": tag.undecoded,
            }
            for tag in module.tags
        ]
    if verbose and module.language is not None:
        result["language"] = module.language
    if verbose:
        # The lvnet §7a ``uses:`` dependency manifest -- populated by
        # ``build_netlist_from_graph`` (``NetlistModule.dependencies``
        # docstring); gated on ``verbose`` so non-verbose output stays
        # unaffected.
        result["dependencies"] = [
            _dependency_to_dict(dep) for dep in module.dependencies
        ]
    return result


def _typedef_ref_to_dict(ref: TypedefRef) -> dict[str, Any]:
    return {"kind": ref.node_type.value, "qualified": ref.qualified, "path": ref.path}


def _typedef_field_to_dict(f: TypedefField, verbose: bool) -> dict[str, Any]:
    out: dict[str, Any] = {
        "name": f.name,
        "type": f.lv_type.type_descriptor() if f.lv_type is not None else None,
        "default": field_default(f),
    }
    if field_elements(f):
        out["elements"] = list(field_elements(f))
    if f.fields:
        out["fields"] = [_typedef_field_to_dict(n, verbose) for n in f.fields]
    if verbose and f.lv_type is not None:
        out["lv_type"] = _lv_type_to_dict(f.lv_type)
    return out


def typedef_to_dict(info: TypedefInfo, *, verbose: bool = False) -> dict[str, Any]:
    """A ``.ctl`` typedef as JSON -- the one shape ``describe --format json`` and
    the MCP ``read_ctl`` tool both return. ``verbose`` adds every type's full
    structure (:func:`_lv_type_to_dict`) beside its descriptor string. It never
    carries ``used_by``, and carries ``owned_by`` only when there is an owner: a
    standalone control load has no users or owners, and an empty list would read
    as "nothing uses / owns this". ``uses`` is always present -- the control's own
    references are complete in any load, so ``[]`` really means it uses nothing."""
    result: dict[str, Any] = {
        "typedef": info.name,
        "path": info.key,
        "kind": info.root_type.kind.value,
        "type": info.root_type.type_descriptor(),
        "default": info_default(info),
        "fields": [_typedef_field_to_dict(f, verbose) for f in info.fields],
        "uses": [_typedef_ref_to_dict(r) for r in info.uses],
    }
    if info_elements(info):
        result["elements"] = list(info_elements(info))
    if info.owned_by:
        result["owned_by"] = [_typedef_ref_to_dict(r) for r in info.owned_by]
    if verbose:
        result["root_type"] = _lv_type_to_dict(info.root_type)
    return result
