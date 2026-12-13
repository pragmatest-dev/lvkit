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
    LVType,
)
from ..string_literal import quote_name, quote_string
from ..terminal_default import DefaultBehavior
from ..vi_files import strip_vi_extension
from .border_kind import BorderKind, terminal_word
from .lvnet_case_values import case_header, case_line
from .lvnet_drives import (
    VOID_TYPE,
    SourceText,
    drive_line,
    frame_drives,
    terminal_type,
)
from .lvnet_event_write import events_header, registration_rows_of
from .lvnet_front_panel_section import front_panel_section_lines
from .lvnet_grammar import (
    _BLOCK_DIAGRAM_HEADER_LINE,
    _LVNET_ANNOTATION_SEP,
    _LVNET_BLOCK_OPEN,
    _LVNET_DEFAULT_BEHAVIOR_KEYWORD,
    _LVNET_DEFAULT_KEYWORD,
    _LVNET_DRIVER_OP,
    _LVNET_INDENT,
    _LVNET_INSTANCE_KEYWORDS,
    _LVNET_REFERENCE_VALUE,
    _LVNET_SETTINGS_ONLY_KINDS,
    _LVNET_TERMINAL_NODE_KEYWORD,
    _LVNET_TERMINAL_SEP,
    _LVNET_TYPE_SEP,
    _LVNET_UNWIRED_KEYWORD,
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
    opens_kind_handle,
    unmapped_name_handle_text,
)
from .lvnet_named_types import (
    Departing,
    collect_named_types,
    control_view,
    render_lvnet_named_types,
)
from .lvnet_node_settings import node_header_settings
from .lvnet_repeated_types import Naming, naming, record_repeats
from .lvnet_settings import (
    label_settings_as_written,
    lvnet_settings_group,
    settings_before_operator,
    with_inverted,
)
from .lvnet_structure_write import scope_terminal_lines, sink_text
from .lvnet_subdiagram import FRAME_WORD, subdiagram_header
from .lvnet_terminal_line import (
    PlannedTerminal,
    TerminalLine,
    plan_terminals,
    terminal_line_text,
    terminal_names,
    terminal_token,
)
from .lvnet_type_write import (
    Expansion,
    dotnet_type_setting,
    expand_all,
    type_text,
)
from .lvnet_uses_block import render_lvnet_uses
from .lvnet_value_write import value_text
from .lvnet_vi_header import description_line_text, vi_header_text
from .lvnet_wire_description import expand_wire_descriptions, tag_source
from .netlist_call_patterns import stated_patterns
from .netlist_compare import types_equal
from .netlist_models import (
    FEEDBACK_ENABLE_TYPE,
    BorderNodeSettings,
    BoundaryOutput,
    ConstantRef,
    ConstantSettings,
    ControlRef,
    DefaultValue,
    EtaMerge,
    FeedbackRef,
    ForLoopSettings,
    FunctionSettings,
    HandleText,
    MuMerge,
    NetlistConstant,
    NetlistControlRead,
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
    ObjectNodeSettings,
    StructureTerminal,
    TerminalSettings,
    TimedLoopSettings,
    TypeText,
    UidText,
    UnknownDefault,
    UnresolvedRef,
    WhileLoopSettings,
)
from .netref_text import (
    NetNames,
    feedback_ref_text,
    net_names,
    node_terminal_name,
    ref_node,
    structure_handle_text,
    structure_terminal_text,
)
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
    <value>`` (the value, or ``?`` when none is known), or ``unwired ;
    default-behavior "<text>"`` for a documented behaviour."""
    value = dv.value
    keyword = _LVNET_DEFAULT_KEYWORD
    if isinstance(value, UnknownDefault):
        if dv.type_descriptor == VOID_TYPE:
            return _LVNET_UNWIRED_KEYWORD  # a Void terminal holds no value
        shown = value.value
    elif isinstance(value, DefaultBehavior):
        keyword = _LVNET_DEFAULT_BEHAVIOR_KEYWORD
        shown = quote_string(value.value)
    elif holds_default_value(value, dv.lv_type):
        return _LVNET_UNWIRED_KEYWORD
    else:
        shown = value_text(value, dv.lv_type)
    return f"{_LVNET_UNWIRED_KEYWORD}{_LVNET_ANNOTATION_SEP}{keyword} {shown}"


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
    # The front-panel uid of every control and indicator, by its block diagram
    # terminal's uid: the ``#<uid>`` of a reference to a control (spec §9).
    front_panel_uids: dict[str, str] = field(default_factory=dict)
    # The pattern each subVI ``uses:`` entry states, by identity: a call states its
    # own pattern only when it is another.
    entry_patterns: dict[str, int] = field(default_factory=dict)
    # Whether this is verbose text: a constant then shows its settings and its own
    # line.
    show_ids: bool = False
    # Which named types are written by their structure where they stand: those
    # whose copy is not the one the ``types:`` section of verbose text holds.
    expansion: Expansion = expand_all
    # The ``types:`` entries by identity: a constant's own type is the control's,
    # which its position's wire type is read back to (``control_view``).
    entries: dict[str, LVType] = field(default_factory=dict)
    # The same for a position a wire carries, whose copy is compared with the
    # entry's wire view.
    wire_expansion: Expansion = expand_all
    # For every node written with Terminal lines, by uid: the indices of its
    # output terminals whose token carries ``@k``. A node not in it has no
    # Terminal lines, and a reference to it names the terminal by its name.
    output_indices: dict[str, frozenset[int]] = field(default_factory=dict)

    def control_text(self, name: str, front_panel_uid: str | None) -> str:
        """``front-panel::'<label>'``, with the control's front-panel ``#<uid>``
        when the label is shared."""
        return _control_reference(name, front_panel_uid, self)

    def terminal_control_text(self, name: str, terminal_uid: str | None) -> str:
        """The same for the control whose block diagram terminal is
        ``terminal_uid``."""
        return _control_reference(
            name,
            None if terminal_uid is None else self.front_panel_uids.get(terminal_uid),
            self,
        )


def _instance_handle(instance: NetlistInstance) -> str:
    """An instance's handle (§9): ``'<name>'#<uid>`` for a node that calls
    something named, ``<kind>#<uid>`` for a variable, a VI Server reference or a
    formula, else ``<base>_<uid>``."""
    if has_name_handle(instance.kind):
        if instance.kind is NetlistInstanceKind.INVOKE_NODE:
            if instance.method_name is None:
                return kind_handle_text(
                    _LVNET_INSTANCE_KEYWORDS[instance.kind], instance.uid
                )
            return name_handle_text(instance.method_name, instance.uid)
        if (
            isinstance(instance.settings, BorderNodeSettings | FunctionSettings)
            and instance.settings.stored_class is not None
        ):
            return unmapped_name_handle_text(instance.uid)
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


def _collect_output_indices(
    items: list[NetlistItem], *, verbose: bool
) -> dict[str, frozenset[int]]:
    """``_LvnetHandles.output_indices`` of every node under ``items``: the outputs
    whose name is empty or repeats among the node's output lines."""
    found: dict[str, frozenset[int]] = {}
    for item in items:
        match item:
            case NetlistInstance() if item.kind not in _SINGLE_LINE_KINDS:
                outputs = [
                    t
                    for t in plan_terminals(item, verbose=verbose)
                    if t.direction == "out"
                ]
                counts = Counter(terminal_names(t.name, t.path) for t in outputs)
                found[item.uid] = frozenset(
                    t.index
                    for t in outputs
                    if t.index is not None
                    and (
                        not terminal_names(t.name, t.path)
                        or counts[terminal_names(t.name, t.path)] > 1
                    )
                )
            case NetlistScope():
                for frame in item.frames:
                    found.update(_collect_output_indices(frame.body, verbose=verbose))
            case _:
                pass
    return found


def _assign_lvnet_handles(module: NetlistModule, *, verbose: bool) -> _LvnetHandles:
    """Build the ONE handle map for this module (lvnet §7/§9): every CLOSED
    instance/constant gets its handle -- Phase 3: ``uid`` is the
    node's own stable BD uid (``uid_of``), not a positional occurrence
    counter, so every instance carries its handle regardless of whether its
    base name repeats elsewhere in the VI (a uid is globally unique on its
    own, so no VI-wide grouping/visitation-order bookkeeping is needed to
    stay collision-free)."""
    targets = _collect_lvnet_handle_targets(module.body)
    by_uid = dict(targets)
    entries = collect_named_types(module, verbose=verbose)
    return _LvnetHandles(
        by_uid=by_uid,
        names=net_names(module),
        output_indices=_collect_output_indices(module.body, verbose=verbose),
        show_ids=verbose,
        entry_patterns=stated_patterns(module.dependencies),
        expansion=Departing(entries),
        entries=entries,
        wire_expansion=Departing(entries, wire=True),
        shared_names=_shared_labels(module),
        front_panel_uids={
            t.terminal_uid: t.front_panel_uid
            for t in module.connector_pane.terminals
            if t.terminal_uid is not None and t.front_panel_uid is not None
        },
    )


def _shared_labels(module: NetlistModule) -> frozenset[str]:
    """The labels more than one control or indicator of the front panel has."""
    counts = Counter(t.name for t in module.connector_pane.terminals)
    return frozenset(name for name, n in counts.items() if n > 1)


def _control_reference(
    name: str, front_panel_uid: str | None, handles: _LvnetHandles
) -> str:
    """``front-panel::'<label>'``, with the control's front-panel ``#<uid>`` when
    the label is shared."""
    if name not in handles.shared_names or front_panel_uid is None:
        return control_reference_text(name, None)
    return control_reference_text(name, front_panel_uid)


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
            terminal = quote_name(source.terminal)
            return f"{source.node_name}{_LVNET_TERMINAL_SEP}{terminal}"
        case ControlRef():
            return _control_reference(source.name, source.front_panel_uid, handles)
        case StructureTerminal():
            return structure_terminal_text(source, handles.names, _LVNET_TERMINAL_SEP)
        case FeedbackRef():
            return feedback_ref_text(source)
        case ConstantRef():
            uid = source.constant_uid
            if uid is not None and uid in handles.by_uid:
                return constant_reference_text(uid)
            # An inlined (unlabeled) constant's value, written from its type.
            written = value_text(source.value, source.lv_type)
            return f"{written}{_constant_group(source, site_type, handles)}"


def _lvnet_component(instance: NetlistInstance, handles: _LvnetHandles) -> str | None:
    """The ``<what>`` half of a declaration line (§7) -- the faithful identity
    spelled ONLY at the declaration, never repeated on a net reference. Per §7's
    table: a subVI's fully-qualified ``qualified_name`` when it differs from the
    handle's name; a VI Server reference's reference type. Every other kind has none:
    what a node is attached to, a formula's text and a Property or Invoke Node's
    class and method are settings.
    """
    if instance.kind in _LVNET_SETTINGS_ONLY_KINDS or instance.kind in (
        NetlistInstanceKind.FUNCTION,
        NetlistInstanceKind.BORDER_NODE,
    ):
        return None
    if instance.kind in (NetlistInstanceKind.SUBVI, NetlistInstanceKind.EXPRESS_VI):
        identity = instance.qualified_name
        if not identity or identity == instance.name:
            return None
        return quote_name(identity)
    if instance.kind == NetlistInstanceKind.VI_SERVER_REFERENCE:
        (output,) = instance.outputs
        return type_text(output.lv_type, handles.wire_expansion)
    raise AssertionError(f"{instance.kind} has no header component")


def _render_lvnet_instance(
    instance: NetlistInstance,
    indent: str,
    lines: list[str],
    handles: _LvnetHandles,
    *,
    verbose: bool,
) -> None:
    """One ``<kind> <handle> [: <what>] [with (<settings>)] [:]`` node (§7) and its
    Terminal lines, or, for a VI Server reference, its one line.

    ``<handle>`` is looked up in ``handles.by_uid``, built once for the whole
    module by ``_assign_lvnet_handles`` so it is IDENTICAL to the handle every net
    reference to this instance resolves to (§9). A handle that is ``<kind>#<uid>``
    already begins with the keyword. ``<what>`` is computed per kind by
    ``_lvnet_component``; the settings are the label, the caption and the kind's own
    (``node_header_settings``). The closing ``:`` is written when the node has
    Terminal lines.
    """
    header_kw = _LVNET_INSTANCE_KEYWORDS[instance.kind]
    handle = handles.by_uid[instance.uid]
    component = _lvnet_component(instance, handles)
    header = (
        f"{indent}{handle}"
        if opens_kind_handle(header_kw, handle)
        else f"{indent}{header_kw} {handle}"
    )
    if component is not None:
        header += f"{_LVNET_TYPE_SEP}{component}"
    header += lvnet_settings_group(
        node_header_settings(
            instance,
            verbose=verbose,
            control_text=handles.control_text,
            entry_pattern=handles.entry_patterns.get(instance.qualified_name or ""),
        )
    )
    if instance.kind in _SINGLE_LINE_KINDS:
        lines.append(header)
        return
    planned_terminals = plan_terminals(instance, verbose=verbose)
    if planned_terminals:
        header += _LVNET_BLOCK_OPEN
    lines.append(header)

    rows = {_row_key(r.index, r.line_order): r for r in instance.properties}
    for planned in planned_terminals:
        if planned.binding is not None:
            line = _node_input_line(planned.binding, planned, handles)
        else:
            assert planned.output is not None
            line = TerminalLine(
                planned,
                type_text(planned.output.lv_type, handles.wire_expansion),
                dotnet_type=dotnet_type_setting(planned.output.lv_type),
            )
        row = rows.get(_row_key(planned.index, planned.line_order))
        if row is not None and (row.direction == "write") == (
            planned.direction == "in"
        ):
            line = replace(
                line,
                property_code=row.codes if verbose else (),
                class_type=(
                    TypeText(type_text(row.class_type))
                    if verbose and row.class_type is not None
                    else None
                ),
            )
        lines.append(f"{indent}{_LVNET_INDENT}{terminal_line_text(line)}")


def _row_key(index: int | None, line_order: int | None) -> tuple[str, int | None]:
    """What ties a Property Node row to its terminal line: the terminal's index, or
    the position of its line when the node was read from text with no ``@k``."""
    return ("index", index) if index is not None else ("line", line_order)


def _node_input_line(
    b: NetlistTerminalBinding, planned: PlannedTerminal, handles: _LvnetHandles
) -> TerminalLine:
    """The Terminal line of an input: wired (``= <source>``, with ``; inverted``
    for a Boolean wired through inversion, §3) or unwired (§4.1)."""
    type_label = type_text(b.lv_type, handles.wire_expansion)
    dotnet = dotnet_type_setting(b.lv_type)
    if b.net is not None:
        net_str = _render_lvnet_source(b.net, handles, b.lv_type)
        if b.inverted:
            net_str = with_inverted(net_str)
        return TerminalLine(planned, type_label, source=net_str, dotnet_type=dotnet)
    if b.hidden:
        return TerminalLine(planned, type_label, dotnet_type=dotnet)
    assert b.default is not None
    unwired = lvnet_unwired_trailing(b.default)
    return TerminalLine(planned, type_label, unwired=unwired, dotnet_type=dotnet)


def _node_terminal_token(source: NodeTerminal, handles: _LvnetHandles) -> str:
    """The text after ``::`` of a reference to a node's terminal: the token its
    Terminal line declares it with, ``value`` for a node written without Terminal
    lines (a VI Server reference), the terminal's name, or its index when it has
    none."""
    indices = handles.output_indices.get(source.node_uid)
    if indices is None:
        return _LVNET_REFERENCE_VALUE
    if source.index is None:
        if source.path:
            return terminal_token(source.name, source.path, None, False)
        return quote_name(node_terminal_name(source))
    return terminal_token(
        source.name, source.path, source.index, source.index in indices
    )


def _render_lvnet_constant(
    const: NetlistConstant, indent: str, lines: list[str], handles: _LvnetHandles
) -> None:
    """``constant#<uid> : <Type> [with (<settings>)] = <value>`` (lvnet §10.1) -- a
    single line, no column alignment. The settings are its label (a shown label
    in terse text; every stored label, and whether it is shown, in verbose) and, in
    verbose text, its display format and unit label. The value is written from
    ``const.value`` and the type."""
    handle = handles.by_uid[const.uid]
    type_label = type_text(const.lv_type, handles.expansion)
    value = value_text(const.value, const.lv_type)
    shown_label = const.label if const.label_visible else None
    if handles.show_ids:
        settings = ConstantSettings(
            label=const.label,
            label_visible=const.label_visible if const.label is not None else None,
            format=const.display_format,
            unit_label=const.unit_label,
            unit_label_visible=(
                const.unit_label_visible if const.unit_label is not None else True
            ),
        )
    else:
        settings = ConstantSettings(
            label=shown_label,
            unit_label=const.unit_label if const.unit_label_visible else None,
        )
    lines.append(
        f"{indent}{handle}{_LVNET_TYPE_SEP}{type_label}"
        f"{lvnet_settings_group(settings)}{_LVNET_DRIVER_OP}{value}"
    )


def _scope_header(scope: NetlistScope, indent: str, handles: _LvnetHandles) -> str:
    """``<word>#<uid>[ with (<settings>)]:`` -- a structure's header is its handle,
    ``case-structure#487``, ``while-loop#11697`` (§8)."""
    handle = structure_handle_text(scope.uid, handles.names)
    return f"{indent}{handle}{lvnet_settings_group(scope.settings)}{_LVNET_BLOCK_OPEN}"


def _render_terminal_lines(
    scope: NetlistScope,
    indent: str,
    lines: list[str],
    handles: _LvnetHandles,
    *,
    verbose: bool,
) -> None:
    """The Terminal lines a structure's block opens with (§8), each shift register
    followed by its ``init-back`` wires."""
    handle = structure_handle_text(scope.uid, handles.names)
    for line in scope_terminal_lines(
        scope,
        handle,
        lvnet_source_text(handles),
        lvnet_unwired_trailing,
        handles.wire_expansion,
        verbose=verbose,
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
    """``for-loop#<uid>:`` / ``while-loop#<uid> with (stop=if-true):`` (§8) -- a single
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
    _render_terminal_lines(scope, body_indent, lines, handles, verbose=verbose)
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
            site = terminal_type(scope.terminals, merge.net)
            wire = drive_line(f"{sink}-next", source_text(merge.recur, site))
            lines.append(f"{body_indent}{wire}")
        elif isinstance(merge, EtaMerge):
            sink = source_text(merge.net)
            site = terminal_type(scope.terminals, merge.net)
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
        isinstance(
            scope.settings, ForLoopSettings | WhileLoopSettings | TimedLoopSettings
        )
        and scope.settings.stop is not None
    )


def _render_lvnet_case_scope(
    scope: NetlistScope,
    indent: str,
    lines: list[str],
    handles: _LvnetHandles,
    *,
    verbose: bool,
) -> None:
    """``case-structure#<uid>:`` (§8): its Terminal lines (``in selector``, its
    tunnels), then ``case <values>:`` per case, each followed (at the SAME indent
    as its own body items) by that frame's contribution to every case-output
    tunnel, REDISTRIBUTED from the ``GammaMerge``/``GammaCase`` model built once per
    scope into per-frame ``<handle>::outK = <source>`` lines.

    A case frame's header is the comma list of its selector values as the file
    stores them (``case 0, 43:``, ``case 3 'Tool':``, ``case no-error, 43:``);
    ``is_default`` is the bare ``default`` keyword, the list's last entry, and the
    sole entry when the frame matches no value of its own (``case default:``)."""
    lines.append(_scope_header(scope, indent, handles))
    _render_terminal_lines(
        scope, indent + _LVNET_INDENT, lines, handles, verbose=verbose
    )
    body_indent = indent + _LVNET_INDENT * 2
    for pos, frame in enumerate(scope.frames):
        header = case_header(frame.values, frame.is_default)
        lines.append(f"{indent + _LVNET_INDENT}{case_line(header)}")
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
    """``flat-sequence#<uid>:`` / ``stacked-sequence#<uid>:`` (§8): its Terminal
    lines (tunnels, sequence locals), then ``frame <i>:`` per frame. The word comes
    from ``scope.sequence_is_flat``, the flat-or-stacked fact of the file's own
    node class."""
    lines.append(_scope_header(scope, indent, handles))
    body_indent = indent + _LVNET_INDENT
    _render_terminal_lines(scope, body_indent, lines, handles, verbose=verbose)
    for pos, frame in enumerate(scope.frames):
        lines.append(f"{body_indent}{FRAME_WORD} {frame.value}{_LVNET_BLOCK_OPEN}")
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
    """``diagram-disable#<uid>:`` / ``conditional-disable#<uid>:`` /
    ``type-specialization#<uid>:`` (§8), the word from ``scope.disable_kind``: its
    Terminal lines, then ``subdiagram <head>:`` per subdiagram
    (``lvnet_subdiagram``)."""
    lines.append(_scope_header(scope, indent, handles))
    body_indent = indent + _LVNET_INDENT
    _render_terminal_lines(scope, body_indent, lines, handles, verbose=verbose)
    for pos, frame in enumerate(scope.frames):
        header = subdiagram_header(scope.disable_kind, frame)
        lines.append(f"{body_indent}{header}{_LVNET_BLOCK_OPEN}")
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
    """``event-structure#<uid>:`` (§8), ``case <event>, <event>:`` per frame
    (``lvnet_event_write``). Each frame ends with the values it drives onto the
    structure's output tunnels (``event-structure#<uid>::out<K> = ...``) and, when
    it wires the inside right terminal of the dynamic pair,
    ``event-structure#<uid>::dynamic = ...``."""
    lines.append(_scope_header(scope, indent, handles))
    body_indent = indent + _LVNET_INDENT
    _render_terminal_lines(scope, body_indent, lines, handles, verbose=verbose)
    structure = structure_handle_text(scope.uid, handles.names)
    rows = registration_rows_of(scope.terminals)

    control_text = handles.control_text

    for pos, frame in enumerate(scope.frames):
        header = events_header(
            frame.events, structure, rows, control_text, verbose=verbose
        )
        lines.append(f"{body_indent}{case_line(header)}")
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
    """``in-place-element#<uid>:`` (§8): a single implicit body (like a loop). The
    block opens with the structure's ``tunnel out<k>`` terminals (the ports its
    result leaves by), then the body, whose border nodes are ``border-node``
    nodes (§7), then the value the body drives onto each port."""
    lines.append(_scope_header(scope, indent, handles))
    body_indent = indent + _LVNET_INDENT
    _render_terminal_lines(scope, body_indent, lines, handles, verbose=verbose)
    _render_lvnet_items(
        scope.frames[0].body, body_indent, lines, handles, verbose=verbose
    )
    for net, source in frame_drives(scope, 0, lvnet_source_text(handles)):
        lines.append(f"{body_indent}{drive_line(net, source)}")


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
    elif scope.kind in ("for", "while", "timed"):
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
    """``feedback-node#<uid> [: <type>] with (<settings>)`` and its wires (§7): the
    node has no Terminal lines, so its initializer and its next value are Wire
    lines under it, ``feedback-node#<uid>::init = <source>`` (``unwired`` when it
    is not initialized: the value it held when the VI last ran) and
    ``feedback-node#<uid>::next = <source>`` (left out when nothing is written to
    it) and ``feedback-node#<uid>::enable = <source>`` (left out when its enable
    terminal is not wired). A wire from the node reads ``feedback-node#<uid>::value``
    (``feedback_ref_text``).

    ``delay`` is how many ITERATIONS the value is handed back across
    (``feedbackNodeDelay``), ``?`` when the depth was not parsed (LabVIEW enforces a
    delay >= 1, so it is never a fabricated count); ``initializer-on`` names the
    loop whose edge holds the initializer."""
    held = feedback.lv_type
    declared = (
        f"{_LVNET_TYPE_SEP}{type_text(held, handles.wire_expansion)}"
        if held is not None
        else ""
    )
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
    if feedback.enable is not None:
        enable = _render_lvnet_source(feedback.enable, handles, FEEDBACK_ENABLE_TYPE)
        lines.append(
            drive_line(f"{indent}{handle}{_LVNET_TERMINAL_SEP}enable", enable)
        )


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
        f"{indent}{_control_reference(output.name, output.front_panel_uid, handles)}",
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
                assert item.terminal_uid is not None
                handle = kind_handle_text(
                    _LVNET_TERMINAL_NODE_KEYWORD, item.terminal_uid
                )
                control = handles.terminal_control_text(item.name, item.terminal_uid)
                lines.append(
                    f"{indent}{handle}"
                    f"{lvnet_settings_group(ObjectNodeSettings(object=HandleText(control)))}"
                )


def render_lvnet(
    module: NetlistModule,
    *,
    display_name: str | None = None,
    verbose: bool = False,
) -> str:
    """Render a ``NetlistModule`` to lvnet text. A type its verbose text writes
    twice or more is named once (spec §10.2, ``lvnet_repeated_types``); the names
    come from the verbose rendering, so terse text uses the same ones.
    See ``_render_lvnet_document`` for the document."""
    repeats = record_repeats(
        lambda: _render_lvnet_document(module, display_name, verbose=True, repeats=None)
    )
    with naming(repeats) as names:
        return _render_lvnet_document(
            module, display_name, verbose=verbose, repeats=names
        )


def _render_lvnet_document(
    module: NetlistModule,
    display_name: str | None,
    *,
    verbose: bool,
    repeats: Naming | None,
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
    ``front-panel:``/``block-diagram:`` section layout and each boundary
    row's ``@<index>`` pane-slot column -- both structural identity, shown
    in BOTH modes). Verbose additionally shows each BOUNDARY (connector-
    pane) terminal's §5 requirement keyword and its own §3 ``; default
    <value>`` clause when the pane records one (see
    ``front_panel_line_text``) -- wiring_rule at call sites is not
    rendered (§5) -- plus each
    ``subVI`` ``uses:`` entry's own inline connector-pane interface (see
    ``render_lvnet_uses``/``interface_line_text``): enough
    to rehydrate that dependency's MINIMAL-load connector pane from the
    text alone; plus a ``types:`` section (§10, ``render_lvnet_named_types``) giving
    every NAMED type's own FULL lossless structure (enum ordinals, cluster field
    types) -- the piece that makes verbose actually type-REHYDRATABLE, not just
    by-name-referenceable.

    The document's sections are, in order: the ``vi`` header, the description,
    ``types:``, ``uses:``, ``front-panel:`` (the connector pane: ``pattern :`` +
    boundary terminals, see ``_render_lvnet_front_panel``) and ``block-diagram:``
    (the body, with the boundary-output-drive lines nested at ITS end). A section
    refers only to earlier ones. The gate is the round-trip +
    reconstruct-idempotence + the golden.
    """
    handles = _assign_lvnet_handles(module, verbose=verbose)
    header_name = display_name if display_name is not None else module.vi_name
    lines: list[str] = [
        vi_header_text(
            header_name, module.language, module.text_encoding, verbose=verbose
        )
    ]
    if module.description is not None:
        lines.append(description_line_text(module.description))
    types_at = len(lines)
    render_lvnet_uses(
        module.dependencies, lines, verbose=verbose, expansion=handles.expansion
    )
    lines.extend(
        front_panel_section_lines(
            module, _shared_labels(module), handles.expansion, verbose=verbose
        )
    )

    lines.append(_BLOCK_DIAGRAM_HEADER_LINE)
    body_indent = _LVNET_INDENT * 2
    _render_lvnet_items(module.body, body_indent, lines, handles, verbose=verbose)

    # The boundary-output-drive lines live at the END of the
    # ``block-diagram:`` body, at the SAME indent as its own top-level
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

    # The ``types:`` section is written after the others, so a generated name is
    # numbered by its first use in the text before it (``lvnet_repeated_types``),
    # and placed before ``uses:``, whose pane lines name its entries.
    type_lines: list[str] = []
    render_lvnet_named_types(
        collect_named_types(module, verbose=verbose),
        type_lines,
        repeats,
        handles.expansion,
    )
    lines[types_at:types_at] = type_lines

    return "\n".join(
        settings_before_operator(line) for line in expand_wire_descriptions(lines)
    )


def _constant_group(
    net: NetRef, site_type: LVType | None, handles: _LvnetHandles
) -> str:
    """The settings group of an inline constant: in verbose text its display format,
    its unit label and its own type when that is not the type the reader rebuilds
    for the position (the control's type of the position's wire type,
    ``control_view``; every position that declares none); in terse text only a shown
    unit label; empty for any other source."""
    if not isinstance(net, ConstantRef):
        return ""
    if net.constant_uid is not None and net.constant_uid in handles.by_uid:
        return ""
    if not handles.show_ids:
        if not (net.unit_label is not None and net.unit_label_visible):
            return ""
        return lvnet_settings_group(
            TerminalSettings(constant_unit_label=net.unit_label)
        )
    own: TypeText | None = None
    if net.lv_type is not None:
        if site_type is None or not types_equal(
            net.lv_type, control_view(site_type, handles.entries.get)
        ):
            own = TypeText(type_text(net.lv_type, expand=handles.expansion))
    return lvnet_settings_group(
        TerminalSettings(
            constant=UidText(net.constant_uid) if net.constant_uid else None,
            constant_label=net.label,
            constant_format=net.display_format,
            constant_unit_label=net.unit_label,
            constant_unit_label_visible=(
                net.unit_label_visible if net.unit_label is not None else True
            ),
            constant_type=own,
        )
    )
