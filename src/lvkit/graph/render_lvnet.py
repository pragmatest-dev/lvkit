"""The lvnet text-surface RENDERER -- graph/NetlistModule IR -> lvnet text.

Split out of ``netlist.py`` (the facade that still re-exports the IR build
and ``netlist_to_dict``). This module owns ONLY ``render_lvnet`` and
everything it exclusively depends on: see
``docs/_internal/design/netlist-language.md`` §2-§10 for the CLOSED grammar
every character here traces to.

A frame label that is text (an event, a Conditional Disable condition) is a §2.2
string literal (``lvnet_literal_token``), written and read back one way.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field, replace

from ..models import (
    DisableStructureKind,
    LVType,
)
from ..string_literal import quote_name
from ..terminal_default import DefaultBehavior
from ..vi_files import strip_vi_extension
from .border_kind import BorderKind, terminal_word
from .lvnet_drives import (
    SourceText,
    drive_line,
    frame_drives,
    terminal_type,
)
from .lvnet_front_panel_line import dependency_line_text, front_panel_line_text
from .lvnet_grammar import (
    _BLOCK_DIAGRAM_HEADER_LINE,
    _FRONT_PANEL_HEADER_LINE,
    _LVNET_ANNOTATION_SEP,
    _LVNET_BLOCK_OPEN,
    _LVNET_DEFAULT_CONSTRUCTOR_SUFFIX,
    _LVNET_DEFAULT_KEYWORD,
    _LVNET_DEP_INTERFACE_INDENT,
    _LVNET_DRIVER_OP,
    _LVNET_INDENT,
    _LVNET_INSTANCE_KEYWORDS,
    _LVNET_PATTERN_KEYWORD,
    _LVNET_READ_KEYWORD,
    _LVNET_REFERENCE_VALUE,
    _LVNET_REQUIRED_KEYWORD,
    _LVNET_SCRIPT_KINDS,
    _LVNET_TERMINAL_SEP,
    _LVNET_TYPE_SEP,
    _LVNET_UNWIRED_KEYWORD,
    _USES_HEADER_LINE,
    lvnet_type_specialization_line,
)
from .lvnet_handles import (
    constant_handle_text,
    constant_reference_text,
    control_reference_text,
    feedback_handle_text,
    has_kind_handle,
    has_name_handle,
    kind_handle_text,
    name_handle_text,
)
from .lvnet_name_token import lvnet_name_token
from .lvnet_named_types import (
    collect_named_types,
    iter_named_subtypes,
    render_lvnet_named_types,
)
from .lvnet_node_settings import node_header_settings
from .lvnet_node_target import (
    control_target_text,
    global_target_text,
    shared_target_text,
)
from .lvnet_scalar import (
    lvnet_literal_token,
)
from .lvnet_settings import (
    label_settings_as_written,
    lvnet_settings_group,
    settings_before_operator,
    with_inverted,
)
from .lvnet_structure_write import scope_terminal_lines, sink_text
from .lvnet_terminal_line import (
    PlannedTerminal,
    TerminalLine,
    plan_terminals,
    terminal_line_text,
    terminal_token,
)
from .lvnet_type_write import definition_text, type_text
from .lvnet_uses_entry import uses_entry_text
from .lvnet_value_write import value_text
from .lvnet_wire_description import expand_wire_descriptions, tag_source
from .netlist_models import (
    BoundaryOutput,
    ConnectorPaneTerminal,
    ConstantRef,
    ConstantSettings,
    ControlRef,
    DefaultValue,
    EtaMerge,
    FeedbackRef,
    ForLoopSettings,
    HandleText,
    InPlaceBorderDrive,
    MuMerge,
    NetlistConstant,
    NetlistControlRead,
    NetlistDependency,
    NetlistFeedback,
    NetlistIndicatorDrive,
    NetlistInstance,
    NetlistInstanceKind,
    NetlistItem,
    NetlistModule,
    NetlistScope,
    NetlistTerminalBinding,
    NetRef,
    NodeTerminal,
    StructureTerminal,
    TerminalSettings,
    TypeText,
    UidText,
    UnknownDefault,
    UnresolvedRef,
    WhileLoopSettings,
)
from .netlist_value import default_type_label
from .netref_text import (
    NetNames,
    feedback_ref_text,
    net_names,
    node_terminal_name,
    ref_node,
    structure_handle_text,
    structure_terminal_text,
)
from .selector_text import quote_selector_value
from .structure_terminal_types import fixed_terminal_type
from .type_default_value import holds_default_value

# ============================================================
# render_lvnet -- the lvnet surface (docs/_internal/design/netlist-language.md)
#
# Emits ONLY the §2-§10 CLOSED grammar; every character traces to a rule in
# that spec.
# ============================================================


def lvnet_unwired_trailing(dv: DefaultValue) -> str:
    """The trailing text of an unwired input line (lvnet §4.1): ``unwired`` alone
    when the input holds the type's default value, else ``unwired ; default
    <value>`` (the value, ``?`` when none is known, or a documented behaviour in
    parentheses)."""
    value = dv.value
    if isinstance(value, UnknownDefault):
        shown = value.value
    elif isinstance(value, DefaultBehavior):
        shown = f"({value.value})"
    elif holds_default_value(value, dv.lv_type):
        return _LVNET_UNWIRED_KEYWORD
    else:
        shown = value_text(value, dv.lv_type)
    return (
        f"{_LVNET_UNWIRED_KEYWORD}{_LVNET_ANNOTATION_SEP}"
        f"{_LVNET_DEFAULT_KEYWORD} {shown}"
    )


def _lvnet_handle_base(name: str) -> str:
    """The un-suffixed base of an instance/constant's HANDLE (lvnet §9): the
    display name with a trailing ``.vi``/``.ctl`` file extension stripped,
    then spaces replaced by ``_``. The uniquifying suffix -- Phase 3: the
    instance/constant's own stable BD uid (``NetlistInstance.uid``/
    ``NetlistConstant.uid``), never a positional counter -- is appended
    separately (see ``_assign_lvnet_handles``); since a uid is globally
    unique, two different display names that collide only AFTER this
    transform (e.g. ``"Foo Bar.vi"`` and literal ``"Foo_Bar"``) still get
    distinct handles with no shared numbering group needed.
    """
    base = strip_vi_extension(name)
    if base == name and base.endswith(".ctl"):
        base = base[: -len(".ctl")]
    # Every WHITESPACE character -- a space, and crucially a NEWLINE/tab/CR that
    # a multi-line String constant's own display value can carry -- becomes
    # ``_``, so the handle is always a single-line grammar-safe token. A raw
    # newline would otherwise split the declaration line and break
    # ``parse_lvnet`` (``constant App_Data:_Initialize\nProject: Open...``).
    # Per-character (never run-collapsing), so it is idempotent and unchanged
    # for an ordinary name; the ``_<uid>`` suffix still uniquifies.
    return "".join("_" if ch.isspace() else ch for ch in base)


@dataclass(frozen=True)
class _LvnetHandles:
    """The ONE handle map ``render_lvnet`` builds once per module (via
    ``_assign_lvnet_handles``) and threads through every ``_render_lvnet_*``
    helper -- lvnet §9's "the handle at a node's DECLARATION must be
    identical to the handle used in every net that references that node".

    ``by_uid`` (keyed by ``NetlistInstance.uid``/``NetlistConstant.uid`` --
    the node's own stable BD uid) serves BOTH a declaration line directly
    AND every net reference back to it: a labeled-constant reference
    (``ConstantRef.constant_uid``) and a node-terminal reference
    (``NodeTerminal.node_uid``) -- the SAME id, see ``NetlistConstant``'s and
    ``NetlistInstance``'s docstrings. A ``constant_uid`` NOT present here is a
    one-off/unlabeled constant, rendered as its inlined literal instead (see
    ``_render_lvnet_source``) -- every PRODUCING node, including a
    local-variable READ, gets an entry (see ``_collect_lvnet_handle_targets``).
    """

    by_uid: dict[str, str]
    # The display name of every instance (what a reference to a node with no
    # handle is written under), the word of every structure and the net of every
    # Feedback Node, by uid.
    names: NetNames = NetNames({}, {})
    # The labels more than one front-panel terminal has, in either direction: the
    # ones whose rows and references carry ``#<uid>`` (spec §9).
    shared_names: frozenset[str] = frozenset()
    # Whether this is verbose text: a constant then shows its settings and its own
    # line.
    show_ids: bool = False
    # The definition the ``types :`` section of verbose text holds under each
    # named type's identity.
    named_definitions: dict[str, str] = field(default_factory=dict)
    # For every node written with Terminal lines, by uid: the indices of its
    # output terminals whose token carries ``@k``. A node not in it has no
    # Terminal lines, and a reference to it names the terminal by its name.
    output_indices: dict[str, frozenset[int]] = field(default_factory=dict)


def _instance_handle(instance: NetlistInstance) -> str:
    """An instance's handle (§9): ``'<name>'#<uid>`` for a node that calls
    something named, ``<kind>#<uid>`` for a variable, a VI Server reference or a
    formula, else ``<base>_<uid>``."""
    if has_name_handle(instance.kind):
        return name_handle_text(instance.name, instance.uid)
    if has_kind_handle(instance.kind):
        return kind_handle_text(_LVNET_INSTANCE_KEYWORDS[instance.kind], instance.uid)
    return f"{_lvnet_handle_base(instance.name)}_{instance.uid}"


def _collect_lvnet_handle_targets(items: list[NetlistItem]) -> list[tuple[str, str]]:
    """Every PRODUCING instance and every ``constant`` body item under
    ``items``, as ``(uid, handle)`` pairs: ``uid`` (Phase 3) is the node's own
    stable BD uid -- globally unique, so
    this needs no VI-wide grouping or visitation order to stay
    collision-free. §9: every producing node gets a handle, CLOSED or OPEN
    -- so every
    ``NetlistInstanceKind`` gets one here, ``LOCAL_VARIABLE`` included: a
    local-variable READ is a genuine producer (its tapped control's current
    value flows out onto a net a downstream node references as
    ``<handle>::<port>``, see ``_render_lvnet_local_variable``) -- a WRITE
    (no output terminal) still gets a handle entry here too, harmlessly
    unused since nothing ever references a write's own net. A
    ``NetlistFeedback`` is NOT collected here: its handle IS its own ``net``
    string (already a globally-unique ``fbK``, assigned elsewhere) -- see
    ``_render_lvnet_items``'s own ``NetlistFeedback`` case, which needs no
    map lookup at all.
    """
    found: list[tuple[str, str]] = []
    for item in items:
        match item:
            case NetlistInstance():
                found.append((item.uid, _instance_handle(item)))
            case NetlistConstant():
                found.append((item.uid, constant_handle_text(item.uid)))
            case NetlistScope():
                for frame in item.frames:
                    found.extend(_collect_lvnet_handle_targets(frame.body))
            case NetlistFeedback() | NetlistIndicatorDrive() | NetlistControlRead():
                pass
    return found


# The kinds written on one line, with no Terminal lines: a VI Server reference's one
# output is read as ``<handle>::value``.
_SINGLE_LINE_KINDS = frozenset({NetlistInstanceKind.VI_SERVER_REFERENCE})


def _collect_output_indices(items: list[NetlistItem]) -> dict[str, frozenset[int]]:
    """``_LvnetHandles.output_indices`` of every node under ``items``."""
    found: dict[str, frozenset[int]] = {}
    for item in items:
        match item:
            case NetlistInstance() if item.kind not in _SINGLE_LINE_KINDS:
                found[item.uid] = frozenset(
                    t.index
                    for t in plan_terminals(item)
                    if t.direction == "out" and t.at_index
                )
            case NetlistScope():
                for frame in item.frames:
                    found.update(_collect_output_indices(frame.body))
            case _:
                pass
    return found


def _assign_lvnet_handles(module: NetlistModule) -> _LvnetHandles:
    """Build the ONE handle map for this module (lvnet §7/§9): every CLOSED
    instance/constant gets its handle -- Phase 3: ``uid`` is the
    node's own stable BD uid (``uid_of``), not a positional occurrence
    counter, so every instance carries its handle regardless of whether its
    base name repeats elsewhere in the VI (a uid is globally unique on its
    own, so no VI-wide grouping/visitation-order bookkeeping is needed to
    stay collision-free)."""
    targets = _collect_lvnet_handle_targets(module.body)
    by_uid = dict(targets)
    return _LvnetHandles(
        by_uid=by_uid,
        names=net_names(module),
        output_indices=_collect_output_indices(module.body),
        named_definitions={
            identity: definition_text(named)
            for identity, named in collect_named_types(module, verbose=True).items()
        },
        shared_names=_shared_labels(module),
    )


def _shared_labels(module: NetlistModule) -> frozenset[str]:
    """The labels more than one control or indicator of the front panel has."""
    counts = Counter(t.name for t in module.connector_pane.terminals)
    return frozenset(name for name, n in counts.items() if n > 1)


def _control_reference(name: str, uid: str | None, handles: _LvnetHandles) -> str:
    """``front-panel::'<label>'``, with ``#<uid>`` when the label is shared."""
    return control_reference_text(name, uid if name in handles.shared_names else None)


def lvnet_source_text(handles: _LvnetHandles) -> SourceText:
    """``_render_lvnet_source`` bound to ``handles``: how the drive helpers of
    ``lvnet_drives`` spell a source."""

    def render(source: NetRef | DefaultValue, site_type: LVType | None = None) -> str:
        return _render_lvnet_source(source, handles, site_type)

    return render


def _render_lvnet_source(
    source: NetRef | DefaultValue,
    handles: _LvnetHandles,
    site_type: LVType | None = None,
) -> str:
    """``_source_text`` of a source, tagged with the wire's description when verbose
    writes it (``lvnet_wire_description``)."""
    text = _source_text(source, handles, site_type)
    if handles.show_ids and not isinstance(source, DefaultValue):
        return tag_source(text, source.description)
    return text


def _source_text(
    source: NetRef | DefaultValue,
    handles: _LvnetHandles,
    site_type: LVType | None = None,
) -> str:
    """The VALUE half of a ``= <driver>`` / bare merge-source reference
    (lvnet §4, §9).

    - An unwired tunnel's ``DefaultValue`` renders as the word ``unwired``.
    - A constant (``ConstantRef.constant_uid`` resolves in ``handles.by_uid``) that
      is LABELED renders its own ``<handle>`` (e.g. ``GUID_1``) -- lvnet §10.1's
      "a shared/named constant becomes a constant node referenced by net". A
      ``constant_uid`` that does NOT resolve is a one-off/unlabeled constant --
      it renders as its inlined literal value (``lvnet_value``, the
      lvnet-escaped text).
    - A node terminal (``NodeTerminal``) ALWAYS renders fully qualified as
      ``<handle>::<terminal>`` (never a bare, unqualified form, regardless of
      ambiguity -- lvnet §9 names every node-terminal net this one way):
      ``node_uid`` resolves straight to the producer's handle via
      ``handles.by_uid``.
    - A reference to a producer the module does not hold (``UnresolvedRef``) has
      no handle: it renders under the raw name the wire carries, with the SAME
      ``::`` terminal separator.
    - A control is its plain name, a structure's border (``case_UID::outK``/
      ``loop_UID::shiftK``/``loop_UID::outK``/``sequence_UID::outK``/
      ``disabled_UID::outK``/``event_UID::outK``/``fbK``) is written by
      ``structure_terminal_text`` with the ``::`` separator.
    """
    if isinstance(source, DefaultValue):
        return _LVNET_UNWIRED_KEYWORD
    match source:
        case NodeTerminal():
            handle = handles.by_uid.get(source.node_uid)
            terminal = _node_terminal_token(source, handles)
            if handle is not None:
                return f"{handle}{_LVNET_TERMINAL_SEP}{terminal}"
            node = ref_node(source, handles.names.names_by_uid)
            return f"{node}{_LVNET_TERMINAL_SEP}{terminal}"
        case UnresolvedRef():
            terminal = lvnet_name_token(source.terminal)
            return f"{source.node_name}{_LVNET_TERMINAL_SEP}{terminal}"
        case ControlRef():
            return _control_reference(source.name, source.terminal_uid, handles)
        case StructureTerminal():
            return structure_terminal_text(source, handles.names, _LVNET_TERMINAL_SEP)
        case FeedbackRef():
            return feedback_ref_text(source)
        case ConstantRef():
            uid = source.constant_uid
            if uid is not None and uid in handles.by_uid:
                return constant_reference_text(uid)
            default_label = default_type_label(source.value, source.lv_type)
            if default_label is not None and not handles.show_ids:
                return f"{default_label}{_LVNET_DEFAULT_CONSTRUCTOR_SUFFIX}"
            # An inlined (unlabeled) constant's value, written from its type.
            written = value_text(source.value, source.lv_type)
            return f"{written}{_constant_group(source, site_type, handles)}"


def _lvnet_component(
    instance: NetlistInstance, shared_names: frozenset[str]
) -> str | None:
    """The ``<what>`` half of a declaration line (§7) -- the faithful identity
    spelled ONLY at the declaration, never repeated on a net reference. Per §7's
    table: a subVI's fully-qualified ``qualified_name`` when it differs from the
    handle's name; a Property Node's target object class (``object_name``, e.g.
    ``Bool``, ``Tree (strict)``); an Invoke Node's ``<ObjectClass>.<Method>`` (the
    method IS the node's identity, since LabVIEW stores no per-call param names to
    distinguish it otherwise); the control a variable or VI Server reference taps;
    the Global VI and control of a global variable; the library and variable of a
    Shared Variable. A ``function`` and a Formula or Expression Node (whose text is
    a setting) have none.
    """
    if instance.kind in _LVNET_SCRIPT_KINDS or instance.kind == (
        NetlistInstanceKind.FUNCTION
    ):
        return None
    if instance.kind == NetlistInstanceKind.SUBVI:
        identity = instance.qualified_name
        if not identity or identity == instance.name:
            return None
        return quote_name(identity)
    if instance.kind == NetlistInstanceKind.PROPERTY_NODE:
        return instance.object_name or "?"
    if instance.kind == NetlistInstanceKind.INVOKE_NODE:
        return f"{instance.object_name or '?'}.{instance.method_name or '?'}"
    if instance.kind in (
        NetlistInstanceKind.LOCAL_VARIABLE,
        NetlistInstanceKind.VI_SERVER_REFERENCE,
    ):
        assert instance.reference is not None
        return control_target_text(instance.reference, shared_names)
    if instance.kind == NetlistInstanceKind.GLOBAL_VARIABLE:
        assert instance.global_vi is not None
        return global_target_text(instance.global_vi, instance.name)
    if instance.kind == NetlistInstanceKind.SHARED_VARIABLE:
        return shared_target_text(
            instance.library, instance.library_unreadable, instance.name
        )
    raise AssertionError(f"{instance.kind} has no header component")


def _render_lvnet_instance(
    instance: NetlistInstance,
    indent: str,
    lines: list[str],
    handles: _LvnetHandles,
    *,
    verbose: bool,
) -> None:
    """One ``<kind> <handle> [: <what>] [(<settings>)] [:]`` node (§7) and its
    Terminal lines, or, for a VI Server reference, its one line.

    ``<handle>`` is looked up in ``handles.by_uid``, built once for the whole
    module by ``_assign_lvnet_handles`` so it is IDENTICAL to the handle every net
    reference to this instance resolves to (§9). A handle that is ``<kind>#<uid>``
    already begins with the keyword. ``<what>`` is computed per kind by
    ``_lvnet_component``; the settings are the label, the caption and the kind's own
    (``node_header_settings``). The closing `` :`` is written when the node has
    Terminal lines.
    """
    header_kw = _LVNET_INSTANCE_KEYWORDS[instance.kind]
    handle = handles.by_uid[instance.uid]
    component = _lvnet_component(instance, handles.shared_names)
    header = (
        f"{indent}{handle}"
        if has_kind_handle(instance.kind)
        else f"{indent}{header_kw} {handle}"
    )
    if component is not None:
        header += f"{_LVNET_TYPE_SEP}{component}"
    header += lvnet_settings_group(node_header_settings(instance, verbose=verbose))
    if instance.kind in _SINGLE_LINE_KINDS:
        lines.append(header)
        return
    planned_terminals = plan_terminals(instance, verbose=verbose)
    if planned_terminals:
        header += _LVNET_BLOCK_OPEN
    lines.append(header)

    inputs = {b.index: b for b in instance.inputs}
    outputs = {o.net.index: o for o in instance.outputs}
    for planned in planned_terminals:
        if planned.direction == "in":
            b = inputs[planned.index]
            line = _node_input_line(b, planned, handles)
        else:
            o = outputs[planned.index]
            line = TerminalLine(planned, type_text(o.lv_type))
        lines.append(f"{indent}{_LVNET_INDENT}{terminal_line_text(line)}")


def _node_input_line(
    b: NetlistTerminalBinding, planned: PlannedTerminal, handles: _LvnetHandles
) -> TerminalLine:
    """The Terminal line of an input: wired (``= <source>``, with ``; inverted``
    for a Boolean wired through inversion, §3) or unwired (§4.1)."""
    type_label = type_text(b.lv_type)
    if b.net is not None:
        net_str = _render_lvnet_source(b.net, handles, b.lv_type)
        if b.inverted:
            net_str = with_inverted(net_str)
        return TerminalLine(planned, type_label, source=net_str)
    if b.hidden:
        return TerminalLine(planned, type_label)
    assert b.default is not None
    unwired = lvnet_unwired_trailing(b.default)
    if b.required:
        unwired = f"{_LVNET_REQUIRED_KEYWORD} {unwired}"
    return TerminalLine(planned, type_label, unwired=unwired)


def _node_terminal_token(source: NodeTerminal, handles: _LvnetHandles) -> str:
    """The text after ``::`` of a reference to a node's terminal: the token its
    Terminal line declares it with, ``value`` for a node written without Terminal
    lines (a VI Server reference), the terminal's name, or its index when it has
    none."""
    indices = handles.output_indices.get(source.node_uid)
    if indices is None:
        return _LVNET_REFERENCE_VALUE
    if source.index is None:
        return lvnet_name_token(node_terminal_name(source))
    return terminal_token(
        source.name, source.path, source.index, source.index in indices
    )


def _render_lvnet_constant(
    const: NetlistConstant, indent: str, lines: list[str], handles: _LvnetHandles
) -> None:
    """``constant#<uid> : <Type> [(<settings>)] = <value>`` (lvnet §10.1) -- a
    single line, no column alignment. The settings are its label (a shown label
    in terse text; every stored label, and whether it is shown, in verbose) and, in
    verbose text, its display format. The value is written from ``const.value``
    and the type."""
    handle = handles.by_uid[const.uid]
    type_label = type_text(const.lv_type)
    value = value_text(const.value, const.lv_type)
    shown_label = const.label if const.label_visible else None
    if handles.show_ids:
        settings = ConstantSettings(
            label=const.label,
            label_visible=const.label_visible if const.label is not None else None,
            format=const.display_format,
        )
    else:
        settings = ConstantSettings(label=shown_label)
    default_label = default_type_label(const.value, const.lv_type)
    if not handles.show_ids and default_label is not None:
        value = f"{default_label}{_LVNET_DEFAULT_CONSTRUCTOR_SUFFIX}"
    lines.append(
        f"{indent}{handle}{_LVNET_TYPE_SEP}{type_label}"
        f"{lvnet_settings_group(settings)}{_LVNET_DRIVER_OP}{value}"
    )


def _scope_header(scope: NetlistScope, indent: str, handles: _LvnetHandles) -> str:
    """``<word>#<uid>[ (<settings>)] :`` -- a structure's header is its handle,
    ``case-structure#487``, ``while-loop#11697`` (§8)."""
    handle = structure_handle_text(scope.uid, handles.names)
    return f"{indent}{handle}{lvnet_settings_group(scope.settings)}{_LVNET_BLOCK_OPEN}"


def _render_terminal_lines(
    scope: NetlistScope, indent: str, lines: list[str], handles: _LvnetHandles
) -> None:
    """The Terminal lines a structure's block opens with (§8), each shift register
    followed by its ``init-back`` wires."""
    handle = structure_handle_text(scope.uid, handles.names)
    for line in scope_terminal_lines(
        scope, handle, lvnet_source_text(handles), lvnet_unwired_trailing
    ):
        lines.append(f"{indent}{line}")


def _render_lvnet_loop_scope(
    scope: NetlistScope,
    indent: str,
    lines: list[str],
    handles: _LvnetHandles,
    *,
    verbose: bool,
) -> None:
    """``for-loop#<uid> :`` / ``while-loop#<uid> (stop=if-true) :`` (§8) -- a single
    implicit body. The block opens with the loop's Terminal lines (``in N``,
    ``in condition``, ``out i``, its tunnels and shift registers). The wires that
    leave the body follow it: the conditional terminal
    (``<handle>::condition = <source>``), each register's next value
    (``<handle>::shift0-next``) and each output tunnel (``<handle>::out0`` with its
    ``out0-condition`` when Conditional). The header's settings say how the
    conditional terminal reads its Boolean and, on a For Loop, its parallel
    options."""
    lines.append(_scope_header(scope, indent, handles))
    body_indent = indent + _LVNET_INDENT
    _render_terminal_lines(scope, body_indent, lines, handles)
    _render_lvnet_items(
        scope.frames[0].body, body_indent, lines, handles, verbose=verbose
    )
    handle = structure_handle_text(scope.uid, handles.names)
    source_text = lvnet_source_text(handles)
    if scope.condition is not None or _loop_has_condition(scope):
        sink = sink_text(handle, terminal_word(BorderKind.CONDITION, None))
        if scope.condition is None:
            lines.append(f"{body_indent}{sink} {_LVNET_UNWIRED_KEYWORD}")
        else:
            site = fixed_terminal_type("condition")
            lines.append(
                f"{body_indent}{drive_line(sink, source_text(scope.condition, site))}"
            )
    for merge in scope.outputs:
        if isinstance(merge, MuMerge):
            if merge.recur is None:
                continue
            sink = sink_text(handle, terminal_word(merge.net.kind, merge.net.ordinal))
            site = terminal_type(scope, merge.net)
            wire = drive_line(f"{sink}-next", source_text(merge.recur, site))
            lines.append(f"{body_indent}{wire}")
        elif isinstance(merge, EtaMerge):
            sink = source_text(merge.net)
            site = terminal_type(scope, merge.net)
            value = (
                _LVNET_UNWIRED_KEYWORD
                if isinstance(merge.value, DefaultValue)
                else source_text(merge.value, site)
            )
            lines.append(f"{body_indent}{drive_line(sink, value)}")
            if merge.condition is not None:
                wire = drive_line(f"{sink}-condition", source_text(merge.condition))
                lines.append(f"{body_indent}{wire}")


def _loop_has_condition(scope: NetlistScope) -> bool:
    """Whether the loop has a conditional terminal (its ``stop`` setting)."""
    return (
        isinstance(scope.settings, ForLoopSettings | WhileLoopSettings)
        and scope.settings.stop is not None
    )


def _lvnet_case_header(values: tuple[str, ...], is_default: bool) -> str:
    """A case frame's header text, between ``frame `` and `` :`` (§8): the
    quoted selector values, then the bare ``default`` keyword when the frame is
    the structure's default (the sole entry when it has no values)."""
    entries = [quote_selector_value(v, lvnet_literal_token) for v in values]
    if is_default:
        entries.append(_LVNET_DEFAULT_KEYWORD)
    return ", ".join(entries)


def _render_lvnet_case_scope(
    scope: NetlistScope,
    indent: str,
    lines: list[str],
    handles: _LvnetHandles,
    *,
    verbose: bool,
) -> None:
    """``case-structure#<uid> :`` (§8): its Terminal lines (``in selector``, its
    tunnels), then ``frame "<value>" :`` per case, each followed (at the SAME indent
    as its own body items) by that frame's contribution to every case-output
    tunnel, REDISTRIBUTED from the ``GammaMerge``/``GammaCase`` model built once per
    scope into per-frame ``<handle>::outK = <source>`` lines.

    A case frame's header is the comma list of its selector values, each a
    quoted literal (``frame "0", "43" :``). ``is_default`` is encoded IN that
    list, mirroring LabVIEW's own ``"Error", Default`` selector convention: the
    bare ``_LVNET_DEFAULT_KEYWORD`` is appended as the list's last entry when
    ``frame.is_default``, and is the SOLE entry when the frame matches no value of
    its own (``frame default :``). An Error-cluster default frame keeps its value
    (``frame "Error", default :``), so two frames both labeled ``"Error"`` stay
    distinguishable."""
    lines.append(_scope_header(scope, indent, handles))
    _render_terminal_lines(scope, indent + _LVNET_INDENT, lines, handles)
    body_indent = indent + _LVNET_INDENT * 2
    for pos, frame in enumerate(scope.frames):
        header = _lvnet_case_header(frame.values, frame.is_default)
        lines.append(f"{indent + _LVNET_INDENT}frame {header}{_LVNET_BLOCK_OPEN}")
        _render_lvnet_items(frame.body, body_indent, lines, handles, verbose=verbose)
        for net, source_str in frame_drives(scope, pos, lvnet_source_text(handles)):
            lines.append(f"{body_indent}{drive_line(net, source_str)}")


def _render_lvnet_sequence_scope(
    scope: NetlistScope,
    indent: str,
    lines: list[str],
    handles: _LvnetHandles,
    *,
    verbose: bool,
) -> None:
    """``flat-sequence :`` / ``stacked-sequence :`` (§8), ``frame [i] :`` per
    frame -- picked from ``scope.sequence_is_flat``, the EXPLICIT
    flat-vs-stacked discriminator surfaced from the parser's own XML class
    (``SequenceNode.is_flat``), never inferred from the ambiguous
    ``displayed_frame`` proxy (None for both a flat sequence and an
    out-of-range legacy stacked one)."""
    lines.append(_scope_header(scope, indent, handles))
    body_indent = indent + _LVNET_INDENT
    _render_terminal_lines(scope, body_indent, lines, handles)
    for pos, frame in enumerate(scope.frames):
        lines.append(f"{body_indent}frame [{frame.value}]{_LVNET_BLOCK_OPEN}")
        _render_lvnet_items(
            frame.body, body_indent + _LVNET_INDENT, lines, handles, verbose=verbose
        )
        for net, source_str in frame_drives(scope, pos, lvnet_source_text(handles)):
            lines.append(f"{body_indent + _LVNET_INDENT}{drive_line(net, source_str)}")


def _render_lvnet_disabled_scope(
    scope: NetlistScope,
    indent: str,
    lines: list[str],
    handles: _LvnetHandles,
    *,
    verbose: bool,
) -> None:
    """``diagram-disable :`` / ``conditional-disable :`` / ``type-
    specialization :`` (§8) -- picked from ``scope.disable_kind``, sourced
    from ``DisableStructureNode.kind`` (never a hard-coded default).
    Frame-label quoting also
    follows §8's own table: a Diagram Disable frame (``Enabled``/
    ``Disabled``) and a Type Specialization frame (``[i]``) render BARE (no
    quotes -- ``_frame_labels`` in parser/nodes/disable.py already produces
    those exact tokens); a Conditional Disable frame's decoded symbol
    condition (``SYMBOL==VALUE`` / ``Default``) is quoted, matching §8's
    ``frame "<symbol cond>" :``."""
    lines.append(_scope_header(scope, indent, handles))
    body_indent = indent + _LVNET_INDENT
    quote_labels = scope.disable_kind is DisableStructureKind.CONDITIONAL
    _render_terminal_lines(scope, body_indent, lines, handles)
    for pos, frame in enumerate(scope.frames):
        label = lvnet_literal_token(frame.label) if quote_labels else frame.label
        # A disable structure's ACTIVE frame (the enabled diagram-disable
        # frame, the matched conditional-disable/type-spec frame) carries
        # ``is_default`` -- encoded with the SAME ``, default`` marker as a
        # case frame (§8), so it round-trips. The specific label is always
        # kept explicit (never collapsed to a bare ``default``): unlike a
        # case scope's synthetic "Default" sentinel, a disable frame's label
        # (``Enabled``/a symbol condition/``[i]``) is real, load-bearing text.
        if frame.is_default:
            label = f"{label}, {_LVNET_DEFAULT_KEYWORD}"
        lines.append(f"{body_indent}frame {label}{_LVNET_BLOCK_OPEN}")
        _render_lvnet_items(
            frame.body, body_indent + _LVNET_INDENT, lines, handles, verbose=verbose
        )
        for net, source_str in frame_drives(scope, pos, lvnet_source_text(handles)):
            lines.append(f"{body_indent + _LVNET_INDENT}{drive_line(net, source_str)}")


def _render_lvnet_event_scope(
    scope: NetlistScope,
    indent: str,
    lines: list[str],
    handles: _LvnetHandles,
    *,
    verbose: bool,
) -> None:
    """``event-structure :`` (§8), ``frame "<event>" :`` per event case. The
    label is a §4 string literal (``frame "[1] \\"stop\\": Value Change" :``). Each
    frame ends with the values it drives onto the structure's output tunnels
    (``event_<uid>::out<K> = ...``) and, when it wires the inside right terminal
    of the dynamic pair, ``event_<uid>::dynamic = ...``."""
    lines.append(_scope_header(scope, indent, handles))
    body_indent = indent + _LVNET_INDENT
    _render_terminal_lines(scope, body_indent, lines, handles)
    for pos, frame in enumerate(scope.frames):
        label = lvnet_literal_token(frame.label)
        lines.append(f"{body_indent}frame {label}{_LVNET_BLOCK_OPEN}")
        _render_lvnet_items(
            frame.body, body_indent + _LVNET_INDENT, lines, handles, verbose=verbose
        )
        for net, source_str in frame_drives(scope, pos, lvnet_source_text(handles)):
            lines.append(f"{body_indent + _LVNET_INDENT}{drive_line(net, source_str)}")


def _render_lvnet_inplace_scope(
    scope: NetlistScope,
    indent: str,
    lines: list[str],
    handles: _LvnetHandles,
    *,
    verbose: bool,
) -> None:
    """``in-place-element :`` (§8) -- a single implicit body (like a loop, not
    a per-frame family), rendered directly under the header with no ``frame``
    sub-headers. A downstream reader of one of its output ports resolves
    straight to the ``inplace_<uid>::out<k>`` structure-scoped net (see
    ``netlist_build._is_inplace_output_gn``), and a reader inside the body of
    a value a border node supplies (an Unbundle Elements element) to
    ``inplace_<uid>::get<k>``, so neither needs a line of its own. Each value
    the body wires into a border node's input (a Bundle Elements element) is
    one ``inplace_<uid>::put<k> = <source>`` drive line at the end of the body
    (the same drive-line form a case frame uses for its output tunnels). The
    ``(id <uid>)`` header suffix (verbose-only) is what lets
    ``lvnet_reconstruct`` recover ``NetlistScope.uid`` when no drive line
    spells it."""
    lines.append(_scope_header(scope, indent, handles))
    body_indent = indent + _LVNET_INDENT
    _render_lvnet_items(
        scope.frames[0].body, body_indent, lines, handles, verbose=verbose
    )
    for drive in scope.outputs:
        if isinstance(drive, InPlaceBorderDrive):
            net = _render_lvnet_source(drive.net, handles)
            source_str = _render_lvnet_source(drive.value, handles)
            lines.append(f"{body_indent}{net}{_LVNET_DRIVER_OP}{source_str}")


def _render_lvnet_scope(
    scope: NetlistScope,
    indent: str,
    lines: list[str],
    handles: _LvnetHandles,
    *,
    verbose: bool,
) -> None:
    if scope.kind == "case":
        _render_lvnet_case_scope(scope, indent, lines, handles, verbose=verbose)
    elif scope.kind in ("for", "while"):
        _render_lvnet_loop_scope(scope, indent, lines, handles, verbose=verbose)
    elif scope.kind == "sequence":
        _render_lvnet_sequence_scope(scope, indent, lines, handles, verbose=verbose)
    elif scope.kind == "disabled":
        _render_lvnet_disabled_scope(scope, indent, lines, handles, verbose=verbose)
    elif scope.kind == "event":
        _render_lvnet_event_scope(scope, indent, lines, handles, verbose=verbose)
    elif scope.kind == "inplace":
        _render_lvnet_inplace_scope(scope, indent, lines, handles, verbose=verbose)


def _render_lvnet_feedback(
    feedback: NetlistFeedback, indent: str, lines: list[str], handles: _LvnetHandles
) -> None:
    """``feedback-node#<uid> [: <type>] (<settings>)`` and its wires (§7): the
    node has no Terminal lines, so its initializer and its next value are Wire
    lines under it, ``feedback-node#<uid>::init = <source>`` (``unwired`` when it
    is not initialized: the value it held when the VI last ran) and
    ``feedback-node#<uid>::next = <source>`` (left out when nothing is written to
    it). A wire from the node reads ``feedback-node#<uid>::value``
    (``feedback_ref_text``).

    ``delay`` is how many ITERATIONS the value is handed back across
    (``feedbackNodeDelay``), ``?`` when the depth was not parsed (LabVIEW enforces a
    delay >= 1, so it is never a fabricated count); ``initializer-on`` names the
    loop whose edge holds the initializer."""
    held = feedback.lv_type
    declared = f"{_LVNET_TYPE_SEP}{type_text(held)}" if held is not None else ""
    settings = label_settings_as_written(feedback.settings, verbose=handles.show_ids)
    if feedback.initializer_on is not None:
        settings = replace(
            settings,
            initializer_on=HandleText(
                structure_handle_text(feedback.initializer_on, handles.names)
            ),
        )
    handle = feedback_handle_text(feedback.uid)
    lines.append(f"{indent}{handle}{declared}{lvnet_settings_group(settings)}")
    init = (
        _LVNET_UNWIRED_KEYWORD
        if isinstance(feedback.init, DefaultValue)
        else _render_lvnet_source(feedback.init, handles, held)
    )
    lines.append(drive_line(f"{indent}{handle}{_LVNET_TERMINAL_SEP}init", init))
    if feedback.recur is not None:
        recur = _render_lvnet_source(feedback.recur, handles, held)
        lines.append(drive_line(f"{indent}{handle}{_LVNET_TERMINAL_SEP}next", recur))


def _lvnet_indicator_drive_line(
    output: BoundaryOutput, indent: str, handles: _LvnetHandles
) -> str:
    """``front-panel::'<label>' = <source>`` (``unwired`` when nothing drives it): at
    the end of the diagram, or in the structure that holds the indicator's
    terminal."""
    source = (
        _render_lvnet_source(output.source, handles, output.lv_type)
        if output.source is not None
        else _LVNET_UNWIRED_KEYWORD
    )
    return drive_line(
        f"{indent}{_control_reference(output.name, output.terminal_uid, handles)}",
        source,
    )


def _render_lvnet_items(
    items: list[NetlistItem],
    indent: str,
    lines: list[str],
    handles: _LvnetHandles,
    *,
    verbose: bool,
) -> None:
    for item in items:
        match item:
            case NetlistInstance():
                _render_lvnet_instance(item, indent, lines, handles, verbose=verbose)
            case NetlistScope():
                _render_lvnet_scope(item, indent, lines, handles, verbose=verbose)
            case NetlistConstant():
                _render_lvnet_constant(item, indent, lines, handles)
            case NetlistFeedback():
                _render_lvnet_feedback(item, indent, lines, handles)
            case NetlistIndicatorDrive():
                lines.append(_lvnet_indicator_drive_line(item.output, indent, handles))
            case NetlistControlRead():
                lines.append(
                    f"{indent}{_LVNET_READ_KEYWORD} "
                    f"{_control_reference(item.name, item.terminal_uid, handles)}"
                )


def _render_lvnet_front_panel(
    module: NetlistModule, lines: list[str], *, verbose: bool
) -> None:
    """Render the ``front-panel :`` section: the VI's wiring ``pattern :`` (§2's
    ``ConnectorPane.pattern_id``, the conId, left out when unknown) and one line per
    control and indicator (§3, ``front_panel_line_text``): the connector-pane inputs,
    then its outputs, then every control and indicator that is not on the pane
    (``ConnectorPaneTerminal.index is None``). Omitted entirely (no header, no
    lines) when there is nothing to show -- same convention as ``uses :``/``types :``.
    """
    panes = module.connector_pane.terminals
    pattern_id = module.connector_pane.pattern_id
    if pattern_id is None and not panes:
        return
    shared = _shared_labels(module)
    lines.append(_FRONT_PANEL_HEADER_LINE)
    content_indent = _LVNET_INDENT * 2
    if pattern_id is not None:
        lines.append(
            f"{content_indent}{_LVNET_PATTERN_KEYWORD}{_LVNET_TYPE_SEP}{pattern_id}"
        )
    for pane in panes:
        uid = pane.terminal_uid if verbose or pane.name in shared else None
        lines.append(f"{content_indent}{front_panel_line_text(pane, uid)}")


def _render_lvnet_dependency_interface(
    interface: list[ConnectorPaneTerminal], lines: list[str]
) -> None:
    """Render a ``subvi`` dependency's inline connector-pane interface (lvnet §7a,
    verbose-only): one terminal line per pane terminal (``dependency_line_text``,
    the front-panel line without its settings), indented under the
    dependency's ``uses :`` entry. It is the dependency's signature, so no line
    has a source: a call site's own wiring is under its ``subvi`` node in the body.
    """
    lines.extend(
        f"{_LVNET_DEP_INTERFACE_INDENT}{dependency_line_text(t)}" for t in interface
    )


def render_lvnet_uses(
    dependencies: list[NetlistDependency], lines: list[str], *, verbose: bool
) -> None:
    """Render the lvnet ``uses :`` dependency manifest (§7a,
    ``docs/_internal/design/netlist-language.md``): a plain reference list of
    every external file this document directly depends on, in both modes. Appends
    to ``lines`` after the header; nothing is appended (no empty ``uses :``) when
    there are no dependencies.

    Each entry is ``uses_entry_text``: the stored path in both modes, ``missing``
    and ``found`` in verbose. ``verbose`` also writes each ``subvi`` entry's own
    connector-pane interface (``_render_lvnet_dependency_interface``) indented right
    under its line.
    """
    if not verbose:
        # Terse shows no connector pane, so the copies of one file read alike.
        first: dict[tuple[object, ...], NetlistDependency] = {}
        for d in dependencies:
            first.setdefault((d.kind, d.qualified, d.path, d.unreadable), d)
        dependencies = list(first.values())
    if not dependencies:
        return
    lines.append(_USES_HEADER_LINE)
    for dep in dependencies:
        lines.append(f"    {uses_entry_text(dep, verbose=verbose)}")
        if verbose and dep.unreadable is None:
            _render_lvnet_dependency_interface(dep.interface, lines)
            lines.extend(
                f"{_LVNET_DEP_INTERFACE_INDENT}"
                f"{lvnet_type_specialization_line(s.frame, s.uid)}"
                for s in dep.type_specializations
            )


def render_lvnet(
    module: NetlistModule,
    *,
    display_name: str | None = None,
    verbose: bool = False,
) -> str:
    """Render a ``NetlistModule`` to the lvnet text surface -- see
    ``docs/_internal/design/netlist-language.md`` §2-§10 (CLOSED grammar
    only).

    ``display_name`` exists because ``module.vi_name`` is the resolved
    ``vi_key`` -- a source-path identity, not fit for display, per
    ``NetlistModule.vi_name``'s own docstring. Defaults to ``module.vi_name``
    when omitted.

    ``verbose`` (default ``False``, lvnet §11) is the terse/lossless switch:
    terse (default) renders the §16 golden, plus Phase 2's own unconditional
    additions (the
    ``front-panel :``/``block-diagram :`` section layout and each boundary
    row's ``@<index>`` pane-slot column -- both structural identity, shown
    in BOTH modes). Verbose additionally shows each BOUNDARY (connector-
    pane) terminal's §5 requirement keyword and its own §3 ``; default
    <value>`` clause when the pane records one (see
    ``front_panel_line_text``) -- wiring_rule at call sites is not
    rendered (§5) -- plus each
    ``subVI`` ``uses :`` entry's own inline connector-pane interface (see
    ``render_lvnet_uses``/``interface_line_text``): enough
    to rehydrate that dependency's MINIMAL-load connector pane from the
    text alone; plus a bottom-appendix ``types :`` section (§10,
    ``_render_lvnet_types``) giving every NAMED type's own FULL lossless
    structure (enum ordinals, cluster field types) -- the piece that makes
    verbose actually type-REHYDRATABLE, not just by-name-referenceable; plus
    (Phase 4) every STRUCTURE's own header line (``case``/``for-loop``/
    ``while-loop``/``flat-sequence``/``stacked-sequence``/``diagram-
    disable``/``conditional-disable``/``type-specialization``/``event-
    structure``) gains a trailing `` (id <uid>)`` annotation
    (``_lvnet_scope_id_suffix``) -- the structure's own real BD ``uid``
    (``NetlistScope.uid``), the piece that makes ``lvnet_reconstruct.py``
    able to recover a structure's identity even when it drives no output
    net that would otherwise spell it (a sequence/disabled/event structure
    with no output tunnel; a case/loop with no output tunnel or shift
    register).

    Phase 2 (this pass) restructures the document into the LV-mirroring
    section layout: ``uses :`` -> ``front-panel :`` (the connector pane:
    ``pattern :`` + boundary terminals, see ``_render_lvnet_front_panel``)
    -> ``block-diagram :`` (the body, with the boundary-output-drive lines
    nested at ITS end) ->
    ``types :``. The gate is the round-trip + reconstruct-idempotence +
    the golden.
    """
    handles = replace(_assign_lvnet_handles(module), show_ids=verbose)
    header_name = display_name if display_name is not None else module.vi_name
    lines: list[str] = [f"vi {header_name}{_LVNET_BLOCK_OPEN}"]
    render_lvnet_uses(module.dependencies, lines, verbose=verbose)
    _render_lvnet_front_panel(module, lines, verbose=verbose)

    lines.append(_BLOCK_DIAGRAM_HEADER_LINE)
    body_indent = _LVNET_INDENT * 2
    _render_lvnet_items(module.body, body_indent, lines, handles, verbose=verbose)

    # The boundary-output-drive lines live at the END of the
    # ``block-diagram :`` body, at the SAME indent as its own top-level
    # items -- the VI's own diagram is, in this respect, just like a case
    # frame: it may declare what it drives onto its own (boundary) outputs
    # alongside its nodes. Plain ``net = source`` (``_LVNET_DRIVER_OP``,
    # unchanged from a structure-scoped drive line's own format -- no
    # separate column-alignment scheme), so this parses through the SAME
    # generic bare-drive path every other scope's own drives use (see
    # ``lvnet_parse._parse_items``/``_parse_one_item_or_drive``).
    for o in (*module.outputs, *module.off_pane_outputs):
        if not o.placed:
            lines.append(_lvnet_indicator_drive_line(o, body_indent, handles))

    render_lvnet_named_types(collect_named_types(module, verbose=verbose), lines)

    return "\n".join(
        settings_before_operator(line) for line in expand_wire_descriptions(lines)
    )


def _departs_from_types_section(lv_type: LVType, handles: _LvnetHandles) -> bool:
    """Whether some named type in ``lv_type`` differs from the definition the
    ``types :`` section holds under its name, so that reading the name would give
    another type."""
    return any(
        definition_text(named) != handles.named_definitions.get(identity)
        for identity, named in iter_named_subtypes(lv_type)
    )


def _constant_group(
    net: NetRef, site_type: LVType | None, handles: _LvnetHandles
) -> str:
    """The settings group of an inline constant in verbose text: its display format,
    and its own type when that is not the type of the position that reads it (every
    position that declares none) or when a name in it would read as another type;
    empty for any other source and in terse text."""
    if not handles.show_ids or not isinstance(net, ConstantRef):
        return ""
    if net.constant_uid is not None and net.constant_uid in handles.by_uid:
        return ""
    own: TypeText | None = None
    if net.lv_type is not None:
        departs = _departs_from_types_section(net.lv_type, handles)
        if (
            departs
            or site_type is None
            or definition_text(net.lv_type) != definition_text(site_type)
        ):
            own = TypeText(type_text(net.lv_type, expand=departs))
    return lvnet_settings_group(
        TerminalSettings(
            constant=UidText(net.constant_uid) if net.constant_uid else None,
            constant_label=net.label,
            constant_format=net.display_format,
            constant_type=own,
        )
    )
