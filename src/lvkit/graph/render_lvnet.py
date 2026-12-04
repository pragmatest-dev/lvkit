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
    ScalarValue,
)
from ..string_literal import quote_name
from ..terminal_default import DefaultBehavior
from ..vi_files import strip_vi_extension
from .interface_order import WiringRequirement
from .lvnet_drives import (
    SourceText,
    drive_line,
    frame_drives,
    loop_condition_drives,
    loop_count_drives,
    structure_input_drives,
    structure_tunnel_declarations,
)
from .lvnet_grammar import (
    _BLOCK_DIAGRAM_HEADER_LINE,
    _FRONT_PANEL_HEADER_LINE,
    _LVNET_ANNOTATION_SEP,
    _LVNET_BLOCK_OPEN,
    _LVNET_CAPTION_HIDDEN_KEYWORD,
    _LVNET_CAPTION_KEYWORD,
    _LVNET_DEFAULT_CONSTRUCTOR_SUFFIX,
    _LVNET_DEFAULT_KEYWORD,
    _LVNET_DEP_FOUND_OPEN,
    _LVNET_DEP_INTERFACE_INDENT,
    _LVNET_DEP_KIND_CAP,
    _LVNET_DEP_MISSING,
    _LVNET_DEP_PATH_SEP,
    _LVNET_DEP_QUALIFIED_CAP,
    _LVNET_DISABLE_KEYWORD,
    _LVNET_DRIVER_OP,
    _LVNET_ID_SUFFIX_RE,
    _LVNET_INDENT,
    _LVNET_INPLACE_SCOPE_KEYWORD,
    _LVNET_INSTANCE_KEYWORDS,
    _LVNET_MECH_ACTION_WORDS,
    _LVNET_NAME_CAP,
    _LVNET_PANE_INDEX_PREFIX,
    _LVNET_PATTERN_KEYWORD,
    _LVNET_READ_KEYWORD,
    _LVNET_REFERENCE_KEYWORD,
    _LVNET_REFERENCE_TARGET_WORDS,
    _LVNET_RESERVED_CONTROL_NAMES,
    _LVNET_RESERVED_CONTROL_PREFIXES,
    _LVNET_SCOPE_ID_PREFIX,
    _LVNET_SCRIPT_KINDS,
    _LVNET_STARTS_ENABLE_WORDS,
    _LVNET_STARTS_HIDDEN_WORD,
    _LVNET_STRUCTURE_NET_TEXT_RE,
    _LVNET_TERMINAL_SEP,
    _LVNET_TYPE_CAP,
    _LVNET_TYPE_SEP,
    _LVNET_UNREADABLE_MARK,
    _LVNET_UNWIRED_KEYWORD,
    _USES_HEADER_LINE,
    _lvnet_tunnel_mode_word,
    lvnet_id_suffix,
    lvnet_type_specialization_line,
)
from .lvnet_handles import has_name_handle, name_handle_text
from .lvnet_named_types import (
    collect_named_types,
    iter_named_subtypes,
    render_lvnet_named_types,
)
from .lvnet_scalar import (
    lvnet_literal_token,
)
from .lvnet_settings import (
    ends_in_settings_group,
    lvnet_settings_group,
    settings_before_operator,
)
from .lvnet_terminal_line import (
    PlannedTerminal,
    TerminalLine,
    plan_terminals,
    terminal_line_text,
    terminal_token,
)
from .lvnet_type_write import definition_text, type_text
from .lvnet_value_read import is_scalar_value_text
from .lvnet_value_write import opens_value_constructor, pane_default_text, value_text
from .netlist_models import (
    BoundaryOutput,
    ConnectorPaneTerminal,
    ConstantRef,
    ConstantSettings,
    ControlRef,
    DefaultValue,
    EtaMerge,
    FeedbackRef,
    InlineConstantSettings,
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
    ReferenceTarget,
    StructureTerminal,
    TunnelType,
    TypeText,
    UnknownDefault,
    UnresolvedRef,
)
from .netlist_value import default_type_label
from .netref_text import (
    NetNames,
    feedback_ref_text,
    net_names,
    node_terminal_name,
    ref_node,
    structure_terminal_text,
)
from .selector_text import quote_selector_value
from .type_default_value import holds_default_value
from .typed_default import is_empty_default

# ============================================================
# render_lvnet -- the lvnet surface (docs/_internal/design/netlist-language.md)
#
# Emits ONLY the §2-§10 CLOSED grammar; every character traces to a rule in
# that spec.
# ============================================================


@dataclass(frozen=True)
class _TermLine:
    """One terminal-line's pre-render facts, for ``_render_term_group``'s
    shared column-alignment pass -- direction/name/type are always present
    (lvnet §3: never dropped, wired or not); ``trailing`` is the already-
    rendered ``"= <driver>"``/``"default <value>"`` text for an INPUT line,
    or ``None`` for an OUTPUT line (never a driver -- §3: "with NO driver").
    """

    direction: str  # "in " or "out" -- already the 3-char padded keyword
    name: str
    type: str
    trailing: str | None
    # A front-panel control/indicator row: its name is also read as a net
    # reference, so it is quoted when it would read as a literal (§2.2).
    control: bool = False
    # The terminal's identity, written ` (id <uid>)` after the name when two
    # terminals of a direction share the label (verbose only).
    uid: str | None = None


def _lvnet_capped_pad(text: str, width: int, cap: int) -> str:
    """Left-justify ``text`` to ``width`` -- UNLESS it exceeds ``cap``, in
    which case it renders as-is plus exactly ONE trailing space (never
    zero -- the guard against a column's next part touching it) instead of
    stretching to ``width``. ``width`` itself is computed by the caller
    from only the entries that fit under the cap (see
    ``_render_term_group``), so an overflowing entry never influences its
    siblings' alignment either.
    """
    if len(text) > cap:
        return text + " "
    return text.ljust(width)


def _render_term_group(entries: list[_TermLine], indent: str) -> list[str]:
    """Render one column-aligned GROUP of terminal lines -- a VI's own
    boundary block, or one node's own in/out lines -- matching §16's golden
    whitespace: ``<indent><in |out>  <name (padded)>: <type (padded)><trailing>``.

    Column widths are computed PER GROUP (never globally across the whole
    VI -- confirmed empirically: ``loadTestsFromTestCase.vi``'s own boundary
    block aligns to width 20, while each subVI CALL's own terminal block
    aligns to its own, narrower width) -- AND, since this pass, only over
    the entries whose name/type fits under ``_LVNET_NAME_CAP``/
    ``_LVNET_TYPE_CAP`` (§14): ``max(length) + 1`` of just those, never the
    group's true global max. An entry over its cap doesn't stretch the
    column at all -- it renders via ``_lvnet_capped_pad``, which gives it
    exactly one space before the next column instead of the padded amount.
    The ``+1`` on an in-cap width keeps at least one space before the next
    column even when a name/type fills the whole (capped) field; confirmed
    against 3 of the golden's 4 aligned blocks (the fourth --
    ``TestSuite_Init.vi``'s ``out  TestSuite out: TestSuite.lvclass`` line,
    with ZERO gap before ``:`` -- is 1 space short of this same rule; likely
    a hand-transcription slip in the md's hand-written example, not a
    distinct rule, since that VI has no other line whose name reaches the
    group's own max length to cross-check against; see this module's Phase
    A investigation notes in the implementation report).
    """
    if not entries:
        return []
    # A terminal NAME carrying a grammar delimiter (a control literally named
    # ``Image Parameters : Image Type`` -- a real corpus case) is quoted +
    # escaped, exactly like an enum member / cluster field, so the
    # ``<name> : <type>`` split can't be fooled by a ``:`` inside the name.
    # Alignment uses the SAME display form (widths from the quoted name), so
    # render and reconstruct-render stay byte-identical. An ordinary name has
    # no unsafe char and renders bare, unchanged.
    display = [
        (
            e,
            (
                lvnet_control_name_token(e.name)
                if e.control
                else lvnet_name_token(e.name)
            )
            + lvnet_id_suffix(e.uid),
        )
        for e in entries
    ]
    under_cap_names = [len(n) for _e, n in display if len(n) <= _LVNET_NAME_CAP]
    name_width = (max(under_cap_names) if under_cap_names else 0) + 1
    needs_type_pad = any(e.trailing is not None for e in entries)
    type_width = 0
    if needs_type_pad:
        under_cap_types = [
            len(e.type) for e in entries if len(e.type) <= _LVNET_TYPE_CAP
        ]
        type_width = (max(under_cap_types) if under_cap_types else 0) + 1
    lines: list[str] = []
    for e, name in display:
        name_part = _lvnet_capped_pad(name, name_width, _LVNET_NAME_CAP)
        if e.trailing is not None:
            type_part = _lvnet_capped_pad(e.type, type_width, _LVNET_TYPE_CAP)
            lines.append(f"{indent}{e.direction}  {name_part}: {type_part}{e.trailing}")
        else:
            lines.append(f"{indent}{e.direction}  {name_part}: {e.type}")
    return lines


def lvnet_unwired_trailing(dv: DefaultValue) -> str:
    """The trailing text of an unwired input line (lvnet §4.1): ``unwired`` alone
    when the input holds the type's default value or no value is known, else
    ``unwired ; default <value>`` (the value, or a documented behaviour in
    parentheses)."""
    value = dv.value
    if isinstance(value, UnknownDefault):
        return _LVNET_UNWIRED_KEYWORD
    if isinstance(value, DefaultBehavior):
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
    # ``(direction, label)`` of every front-panel label two terminals share: the
    # ones whose rows, drive lines and ``read`` lines carry ` (id <uid>)`.
    shared_labels: frozenset[tuple[str, str]] = frozenset()
    # The labels more than one front-panel terminal has, in either direction.
    shared_names: frozenset[str] = frozenset()
    # Whether a front-panel terminal is named by its uid where its label is shared
    # (verbose text).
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
    something named, else ``<base>_<uid>``."""
    if has_name_handle(instance.kind):
        return name_handle_text(instance.name, instance.uid)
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
                found.append((item.uid, f"{_lvnet_handle_base(item.name)}_{item.uid}"))
            case NetlistScope():
                for frame in item.frames:
                    found.extend(_collect_lvnet_handle_targets(frame.body))
            case NetlistFeedback() | NetlistIndicatorDrive() | NetlistControlRead():
                pass
    return found


# The kinds written on one line, with no Terminal lines.
_SINGLE_LINE_KINDS = frozenset(
    {
        NetlistInstanceKind.LOCAL_VARIABLE,
        NetlistInstanceKind.GLOBAL_VARIABLE,
        NetlistInstanceKind.VI_SERVER_REFERENCE,
    }
)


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
    shared = _shared_labels(module)
    return _LvnetHandles(
        by_uid=by_uid,
        names=net_names(module),
        output_indices=_collect_output_indices(module.body),
        named_definitions={
            identity: definition_text(named)
            for identity, named in collect_named_types(module, verbose=True).items()
        },
        shared_labels=shared,
        shared_names=frozenset(
            name
            for name, n in Counter(
                t.name for t in module.connector_pane.terminals
            ).items()
            if n > 1
        ),
    )


def _shared_labels(module: NetlistModule) -> frozenset[tuple[str, str]]:
    """The ``(direction, label)`` pairs more than one front-panel terminal has."""
    counts = Counter((t.direction, t.name) for t in module.connector_pane.terminals)
    return frozenset(key for key, n in counts.items() if n > 1)


def _shared_terminal_uid(
    shared: frozenset[tuple[str, str]],
    direction: str,
    name: str,
    uid: str | None,
    *,
    verbose: bool,
) -> str | None:
    """The uid a front-panel terminal's line carries: only in verbose text, and
    only when another terminal of that direction has the same label."""
    return uid if verbose and (direction, name) in shared else None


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
            uid = _shared_terminal_uid(
                handles.shared_labels,
                "input",
                source.name,
                source.terminal_uid,
                verbose=handles.show_ids,
            )
            return lvnet_control_name_token(source.name) + lvnet_id_suffix(uid)
        case StructureTerminal():
            return structure_terminal_text(source, handles.names, _LVNET_TERMINAL_SEP)
        case FeedbackRef():
            return feedback_ref_text(source, handles.names)
        case ConstantRef():
            if source.constant_uid is not None:
                handle = handles.by_uid.get(source.constant_uid)
                if handle is not None:
                    return handle
            default_label = default_type_label(source.value, source.lv_type)
            if default_label is not None and not handles.show_ids:
                return f"{default_label}{_LVNET_DEFAULT_CONSTRUCTOR_SUFFIX}"
            # An inlined (unlabeled) constant's value, written from its type.
            written = value_text(source.value, source.lv_type)
            return f"{written}{_constant_group(source, site_type, handles)}"


def _lvnet_component(instance: NetlistInstance) -> str | None:
    """The ``<component>`` half of a declaration line (§3/§7) -- the
    faithful identity spelled ONLY at the declaration, never repeated on a
    net reference. Per §7's table: a subVI's fully-qualified
    ``qualified_name``; a Property Node's target object class
    (``object_name``, e.g. ``Bool``, ``Tree (strict)``); an Invoke Node's
    ``<ObjectClass>.<Method>`` (the method IS the node's identity, since
    LabVIEW stores no per-call param names to distinguish it otherwise);
    a Formula Node's / Expression Node's formula text as one quoted literal
    (``None`` when the VI stores none, so the header has no component). A
    ``function`` has none: its name is its handle. A subVI writes its identity
    only when that differs from the handle's name.
    """
    if instance.kind in _LVNET_SCRIPT_KINDS:
        return None if instance.script is None else lvnet_literal_token(instance.script)
    if instance.kind == NetlistInstanceKind.SUBVI:
        identity = instance.qualified_name
        if not identity or identity == instance.name:
            return None
        return quote_name(identity)
    if instance.kind == NetlistInstanceKind.FUNCTION:
        return None
    if instance.kind == NetlistInstanceKind.PROPERTY_NODE:
        return instance.object_name or "?"
    if instance.kind == NetlistInstanceKind.INVOKE_NODE:
        return f"{instance.object_name or '?'}.{instance.method_name or '?'}"
    if instance.kind == NetlistInstanceKind.SHARED_VARIABLE:
        mark = (
            ""
            if instance.library_unreadable is None
            else f" ({_LVNET_UNREADABLE_MARK} "
            f"{lvnet_literal_token(instance.library_unreadable)})"
        )
        return (
            f"{lvnet_shared_variable_target(instance.library, instance.name)}"
            f"{_LVNET_TYPE_SEP}{instance.access or '?'}{mark}"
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
    """One ``<keyword> <handle> : <component>`` node (§3/§7) -- EVERY
    instance kind except Local/Global Variable, which renders its own
    dedicated ``read``/``write`` tap shape instead (see
    ``_render_lvnet_local_variable``): it has no ``<component>`` identity of
    its own (the tapped control's ``front-panel :`` row already names its
    type) and no terminal block.

    ``<handle>`` (left of ``:``) is OUR label -- looked up in
    ``handles.by_uid``, built once for the whole module by
    ``_assign_lvnet_handles`` so it is IDENTICAL to the handle every net
    reference to this instance resolves to (§9's declaration/reference
    identity rule -- now true of every declaring kind, CLOSED or OPEN).
    ``<component>`` (right of ``:``) is computed per kind by
    ``_lvnet_component``. The ``; ./path`` nav annotation is OMITTED on a
    subVI header -- ``NetlistInstance`` carries no path field to source it
    from, and §7 does not fabricate one ("if not, omit it and note that").

    Property Node / Invoke Node terminals need NO special-case code here:
    the model already names a property's value terminal by the property
    (stamped at load, ``_component_terminal_name``) and an Invoke Node's
    parameter terminals by their raw index (LabVIEW stores no param names)
    -- the SAME generic terminal-rendering loop below (shared with
    subVI/function) already reads ``b.terminal``/``o.net.terminal`` faithfully
    either way. A Formula/Expression Node renders that same terminal block.
    """
    if instance.kind == NetlistInstanceKind.LOCAL_VARIABLE:
        _render_lvnet_local_variable(instance, indent, lines, handles)
        return
    if instance.kind == NetlistInstanceKind.GLOBAL_VARIABLE:
        _render_lvnet_global_variable(instance, indent, lines, handles)
        return
    if instance.kind == NetlistInstanceKind.VI_SERVER_REFERENCE:
        _render_lvnet_vi_server_reference(
            instance, indent, lines, handles, verbose=verbose
        )
        return

    header_kw = _LVNET_INSTANCE_KEYWORDS[instance.kind]
    handle = handles.by_uid[instance.uid]
    component = _lvnet_component(instance)
    header = f"{indent}{header_kw} {handle}"
    if component is not None:
        header += f"{_LVNET_TYPE_SEP}{component}"
    header += lvnet_settings_group(instance.settings)
    planned_terminals = plan_terminals(instance)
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
        lines.append(
            f"{indent}{_LVNET_INDENT}{terminal_line_text(line, _LVNET_ANNOTATION_SEP)}"
        )


def _node_input_line(
    b: NetlistTerminalBinding, planned: PlannedTerminal, handles: _LvnetHandles
) -> TerminalLine:
    """The Terminal line of an input: wired (``= <source>``, with ``; inverted``
    for a Boolean wired through inversion, §3) or unwired (§4.1)."""
    type_label = type_text(b.lv_type)
    if b.net is not None:
        net_str = _render_lvnet_source(b.net, handles, b.lv_type)
        return TerminalLine(planned, type_label, source=net_str, inverted=b.inverted)
    assert b.default is not None
    return TerminalLine(planned, type_label, unwired=lvnet_unwired_trailing(b.default))


def _node_terminal_token(source: NodeTerminal, handles: _LvnetHandles) -> str:
    """The text after ``::`` of a reference to a node's terminal: the token its
    Terminal line declares it with, else (a node written without Terminal lines)
    its name, or its index when it has none."""
    indices = handles.output_indices.get(source.node_uid)
    if indices is None or source.index is None:
        return lvnet_name_token(node_terminal_name(source))
    return terminal_token(
        source.name, source.path, source.index, source.index in indices
    )


def _lvnet_global_part_token(name: str, *, may_hold_separator: bool) -> str:
    """One half of a ``<Global VI>::<control>`` target: the NAME token
    (``lvnet_name_token``), quoted also when it opens with a quote (it would read
    back as a quoted token) or -- for the Global VI half, which ends at the first
    ``::`` -- when it holds the ``::`` separator itself."""
    if name.startswith('"') or (may_hold_separator and _LVNET_TERMINAL_SEP in name):
        return lvnet_literal_token(name)
    return lvnet_name_token(name)


def _lvnet_global_target(global_vi: str, control: str) -> str:
    """``<Global VI>::<control>`` -- the control of a Global VI a global
    variable node reads or writes (the name-safety rule of §4 applies to both
    halves)."""
    return (
        f"{_lvnet_global_part_token(global_vi, may_hold_separator=True)}"
        f"{_LVNET_TERMINAL_SEP}"
        f"{_lvnet_global_part_token(control, may_hold_separator=False)}"
    )


def lvnet_shared_variable_target(library: str | None, variable: str) -> str:
    """The Shared Variable a ``shared-variable`` header names: ``<library>::
    <variable>``, or the bare ``<variable>`` when the VI records no library for
    the node. A library name, and a variable name read without a library, are
    quoted when they hold the ``::`` separator or open with a quote."""
    variable_token = _lvnet_global_part_token(
        variable, may_hold_separator=library is None
    )
    if library is None:
        return variable_token
    return (
        f"{_lvnet_global_part_token(library, may_hold_separator=True)}"
        f"{_LVNET_TERMINAL_SEP}{variable_token}"
    )


def _render_lvnet_global_variable(
    instance: NetlistInstance,
    indent: str,
    lines: list[str],
    handles: _LvnetHandles,
) -> None:
    """``global-variable <handle> : read <Global VI>::<control>`` / ``global-
    variable <handle> : write <Global VI>::<control> = <source>`` (§7) -- the
    same read/write tap shape as a local variable, naming the control of the
    Global VI it taps. Like a local variable, a read is a SOURCE
    (``<handle>::<control>`` references its value) and a write a SINK; the
    Global VI also appears under ``uses :``.
    """
    assert instance.global_vi is not None
    handle = handles.by_uid[instance.uid]
    target = _lvnet_global_target(instance.global_vi, instance.name)
    head = f"{indent}{instance.kind.value} {handle}{_LVNET_TYPE_SEP}"
    if instance.access == "write":
        binding = instance.inputs[0]
        if binding.net is not None:
            source_str = _render_lvnet_source(binding.net, handles)
        else:
            assert binding.default is not None
            source_str = _LVNET_UNWIRED_KEYWORD
        lines.append(drive_line(f"{head}write {target}", source_str))
        return
    lines.append(f"{head}read {target}")


def _render_lvnet_local_variable(
    instance: NetlistInstance,
    indent: str,
    lines: list[str],
    handles: _LvnetHandles,
) -> None:
    """``local-variable <handle> : read`` / ``local-variable <handle> :
    write = <source>`` (§7) -- a TAP on a front-panel
    control/indicator's own net, not a computation: a **read** is a SOURCE
    (the control's current value flows OUT; a downstream node references it
    as ``<handle>::<port>``, resolved the SAME way as any other node-terminal
    reference -- see ``_render_lvnet_source``'s ``NodeTerminal`` branch), a
    **write** is a SINK (terminates its one driven source INTO the control,
    no output of its own). The netlist does not resolve which write a given
    read observes (that is stateful/runtime) -- reads and writes are
    independent access points linked only by tapping the same control.

    ``instance.inputs``/``.outputs`` already encode which shape this is (a
    ``LocalVariableNode`` always carries exactly one terminal -- see
    ``graph/builders/refs.py`` -- so the two never coexist): non-empty
    ``inputs`` is a write, empty is a read (including a DEAD read, consumed
    by nobody -- it still declares itself, per lvnet's "every producing node
    gets a handle" rule). Neither shape shows a component or a terminal
    block: the tapped control's own type is already spelled at its
    ``front-panel :`` declaration (resolved there by name), so repeating it
    here would be redundant.
    """
    handle = handles.by_uid[instance.uid]
    if instance.inputs:
        binding = instance.inputs[0]
        if binding.net is not None:
            source_str = _render_lvnet_source(
                binding.net,
                handles,
                None,
            )
        else:
            assert binding.default is not None
            source_str = _LVNET_UNWIRED_KEYWORD
        lines.append(
            drive_line(
                f"{indent}{instance.kind.value} {handle}{_LVNET_TYPE_SEP}write",
                source_str,
            )
        )
        return
    lines.append(f"{indent}{instance.kind.value} {handle}{_LVNET_TYPE_SEP}read")


def lvnet_reference_target_token(
    target: ReferenceTarget, *, show_uid: bool = False
) -> str:
    """The target of a ``vi-server-reference`` line: ``This VI``, ``This
    Application`` or ``?``, else the referenced control as a §4 control-name
    token (quoted when it is spelled like one of those words), followed by
    ` (id <uid>)` when ``show_uid`` (its label is shared)."""
    word = _LVNET_REFERENCE_TARGET_WORDS.get(target.kind)
    if word is not None:
        return word
    control = target.control
    assert control is not None
    if control.name in _LVNET_REFERENCE_TARGET_WORDS.values():
        token = lvnet_literal_token(control.name)
    else:
        token = lvnet_control_name_token(control.name)
    return token + lvnet_id_suffix(control.terminal_uid if show_uid else None)


def _render_lvnet_vi_server_reference(
    instance: NetlistInstance,
    indent: str,
    lines: list[str],
    handles: _LvnetHandles,
    *,
    verbose: bool,
) -> None:
    """``vi-server-reference <handle> : <target>`` (§7): a Control Reference
    constant -- a source whose single output is the reference itself, not the
    value of the control it names (a reader references it as
    ``<handle>::<port>`` like any node's output). No terminal block: the
    consumer's terminal line spells the refnum type."""
    assert instance.reference is not None
    target = lvnet_reference_target_token(
        instance.reference,
        show_uid=verbose
        and instance.reference.control is not None
        and instance.reference.control.name in handles.shared_names,
    )
    lines.append(
        f"{indent}{_LVNET_REFERENCE_KEYWORD} {handles.by_uid[instance.uid]}"
        f"{_LVNET_TYPE_SEP}{target}"
    )


def _render_lvnet_constant(
    const: NetlistConstant, indent: str, lines: list[str], handles: _LvnetHandles
) -> None:
    """``constant <handle> : <Type> = <value>`` (lvnet §10.1) -- a single line,
    no column alignment (unlike a node's own in/out block; the golden shows
    exactly one, so there's no evidence a peer group of constants aligns
    with each other). ``<handle>`` is the constant's handle (§9; this code
    spells a repeated name with a ``_N`` suffix, e.g. ``GUID_1``). The value is
    written from ``const.value`` and the type."""
    handle = handles.by_uid[const.uid]
    type_label = type_text(const.lv_type)
    value = value_text(const.value, const.lv_type)
    settings = (
        lvnet_settings_group(ConstantSettings(format=const.display_format))
        if handles.show_ids
        else ""
    )
    default_label = default_type_label(const.value, const.lv_type)
    if not handles.show_ids and default_label is not None:
        value = f"{default_label}{_LVNET_DEFAULT_CONSTRUCTOR_SUFFIX}"
    lines.append(
        f"{indent}constant {handle}{_LVNET_TYPE_SEP}{type_label}{settings}"
        f"{_LVNET_DRIVER_OP}{value}"
    )


def _lvnet_scope_id_suffix(uid: str, *, verbose: bool) -> str:
    """The OPTIONAL trailing `` (id <uid>)`` annotation on a scope header
    line (§8) -- the structure's own real BD ``uid`` (``NetlistScope.uid``),
    the SAME identity ``index_module``/``diff.py`` key a case/loop/sequence/
    disabled/event structure by. VERBOSE-ONLY: this is the render-
    rehydration axis (md §11), exactly like the ``types :`` footnote or a
    ``uses :`` entry's inlined interface -- never a readability nicety, so
    terse output stays byte-identical to before this helper existed.

    Without this, a structure that never spells its own uid into a net name
    (a case/loop with no output tunnel/shift register; every sequence/
    disabled/event structure, which never carries ANY ``case_UID::``/
    ``loop_UID::``-shaped net at all) has no way for
    ``lvnet_reconstruct.py`` to recover ``NetlistScope.uid`` from the text
    alone -- verified against the real corpus, not a theoretical gap: see
    ``_LVNET_SCOPE_ID_PREFIX``'s own docstring in ``lvnet_grammar.py``.
    """
    return f"{_LVNET_SCOPE_ID_PREFIX}{uid})" if verbose else ""


def _lvnet_loop_keyword(scope: NetlistScope) -> str:
    return "while-loop" if scope.kind == "while" else "for-loop"


def _render_lvnet_loop_scope(
    scope: NetlistScope,
    indent: str,
    lines: list[str],
    handles: _LvnetHandles,
    *,
    verbose: bool,
) -> None:
    """``for-loop :`` / ``while-loop (stop=if-true) :`` (§8) -- a single implicit
    body, followed by its border constructs (``shift-register``/``tunnel``, §8) at
    the SAME indent as the body's own items (the golden shows
    ``shift-register loop_42::shift0 :`` as a sibling of ``subVI
    TestCase_Init_1``, not nested deeper).

    A loop's own wires are drive lines in its block: the For Loop's count wire
    first (``loop_<uid>::N = <source>``, an input of the loop), the wire on the
    conditional terminal after the body (``loop_<uid>::condition = <source>``).
    The header's settings say how the conditional terminal reads its Boolean
    (``stop=if-true`` / ``stop=if-false``, absent on a For Loop with no conditional
    terminal) and, on a For Loop, its parallel options.

    ``merge.net`` (``MuMerge``/``EtaMerge``) is a ``StructureTerminal``, written
    with lvnet's ``::`` separator by ``_render_lvnet_source`` (§9).
    """
    id_suffix = _lvnet_scope_id_suffix(scope.uid, verbose=verbose)
    header = _lvnet_loop_keyword(scope) + lvnet_settings_group(scope.settings)
    lines.append(f"{indent}{header}{id_suffix}{_LVNET_BLOCK_OPEN}")
    body_indent = indent + _LVNET_INDENT
    _render_tunnel_declarations(scope, body_indent, lines)
    _render_structure_input_lines(scope, body_indent, lines, handles)
    for net, source in loop_count_drives(scope, lvnet_source_text(handles)):
        lines.append(f"{body_indent}{net}{_LVNET_DRIVER_OP}{source}")
    _render_lvnet_items(
        scope.frames[0].body, body_indent, lines, handles, verbose=verbose
    )
    for net, source in loop_condition_drives(scope, lvnet_source_text(handles)):
        lines.append(f"{body_indent}{net}{_LVNET_DRIVER_OP}{source}")
    for merge in scope.outputs:
        if isinstance(merge, MuMerge):
            net = _render_lvnet_source(merge.net, handles)
            attribute = lvnet_settings_group(merge.settings)
            lines.append(
                f"{body_indent}shift-register {net}"
                f"{_tunnel_type_clause(merge.tunnel_type)}{attribute}"
                f"{_LVNET_BLOCK_OPEN}"
            )
            kv_indent = body_indent + _LVNET_INDENT
            if not isinstance(merge.init, DefaultValue):
                init_str = _render_lvnet_source(
                    merge.init, handles, merge.tunnel_type.lv_type
                )
                lines.append(f"{kv_indent}init{_LVNET_DRIVER_OP}{init_str}")
            if merge.recur is not None:
                recur_str = _render_lvnet_source(
                    merge.recur, handles, merge.tunnel_type.lv_type
                )
                lines.append(f"{kv_indent}each{_LVNET_DRIVER_OP}{recur_str}")
        elif isinstance(merge, EtaMerge):
            mode_word = _lvnet_tunnel_mode_word(merge.mode)
            value_str = _render_lvnet_source(
                merge.value, handles, merge.tunnel_type.lv_type
            )
            net = _render_lvnet_source(merge.net, handles)
            header = (
                f"{body_indent}tunnel {net}{_LVNET_TYPE_SEP}"
                f"{_tunnel_type_label(merge.tunnel_type)} {mode_word}"
            )
            if not merge.conditional:
                lines.append(drive_line(header, value_str))
                continue
            # A Conditional tunnel is a block (§8): its value, then the wire
            # on its condition terminal (omitted when that is unwired).
            lines.append(f"{header}+conditional{_LVNET_BLOCK_OPEN}")
            kv_indent = body_indent + _LVNET_INDENT
            lines.append(drive_line(f"{kv_indent}value", value_str))
            if merge.condition is not None:
                condition_str = _render_lvnet_source(merge.condition, handles)
                lines.append(f"{kv_indent}condition{_LVNET_DRIVER_OP}{condition_str}")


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
    """``case <selector-net> :`` (§8) -- ``frame "<value>" :`` per case, each
    followed (at the SAME indent as its own body items -- the golden shows
    ``case_7::out0 = ...`` as a sibling of ``subVI TestSuite_Init_1``, not
    nested deeper) by that frame's contribution to every case-output tunnel,
    REDISTRIBUTED from the ``GammaMerge``/``GammaCase`` model built once per
    scope into per-frame ``case_UID::outK = <source>`` lines (§8's "each frame
    declares what it drives onto the structure's output nets, INSIDE the
    frame", not in one line at the bottom of the scope). ``gamma.net`` is written
    with ``::`` the same way as the loop scope's ``merge.net`` above.

    A case frame's header is the comma list of its selector values, each a
    quoted literal (``frame "0", "43" :``). ``is_default`` is encoded IN that
    list, mirroring LabVIEW's own ``"Error", Default`` selector convention -- it
    is NOT a separate keyword line, and it does NOT apply to the frame-only
    families below (sequence/disabled/event keep their plain ``frame <label> :``
    header): ``default`` (the bare, unquoted ``_LVNET_DEFAULT_KEYWORD``) is
    appended as the list's last entry when ``frame.is_default``, and is the
    SOLE entry when the frame matches no value of its own (``frame default :``).
    An Error-cluster default frame keeps its value (``frame "Error", default :``),
    so two frames both labeled ``"Error"`` stay distinguishable."""
    sel_str = (
        _render_lvnet_source(
            scope.selector,
            handles,
            scope.selector.lv_type if isinstance(scope.selector, ConstantRef) else None,
        )
        if scope.selector is not None
        else "?"
    )
    id_suffix = _lvnet_scope_id_suffix(scope.uid, verbose=verbose)
    settings = lvnet_settings_group(scope.settings)
    lines.append(f"{indent}case {sel_str}{settings}{id_suffix}{_LVNET_BLOCK_OPEN}")
    _render_tunnel_declarations(scope, indent + _LVNET_INDENT, lines)
    _render_structure_input_lines(scope, indent + _LVNET_INDENT, lines, handles)
    body_indent = indent + _LVNET_INDENT * 2
    for pos, frame in enumerate(scope.frames):
        header = _lvnet_case_header(frame.values, frame.is_default)
        lines.append(f"{indent + _LVNET_INDENT}frame {header}{_LVNET_BLOCK_OPEN}")
        _render_lvnet_items(frame.body, body_indent, lines, handles, verbose=verbose)
        for net, source_str in frame_drives(scope, pos, lvnet_source_text(handles)):
            lines.append(f"{body_indent}{drive_line(net, source_str)}")


def _tunnel_type_label(tunnel_type: TunnelType) -> str:
    """The type a tunnel is declared with, as a terminal line writes it."""
    return type_text(tunnel_type.lv_type)


def _tunnel_type_clause(tunnel_type: TunnelType) -> str:
    """`` : <Type>``, the type a register or tunnel header states."""
    return f"{_LVNET_TYPE_SEP}{_tunnel_type_label(tunnel_type)}"


def _render_tunnel_declarations(
    scope: NetlistScope, indent: str, lines: list[str]
) -> None:
    entries = [
        _TermLine(
            "in " if direction == "in" else "out",
            name,
            _tunnel_type_label(tt),
            None,
        )
        for direction, name, tt in structure_tunnel_declarations(scope)
    ]
    lines.extend(_render_term_group(entries, indent))


def _render_structure_input_lines(
    scope: NetlistScope, indent: str, lines: list[str], handles: _LvnetHandles
) -> None:
    for net, source in structure_input_drives(scope, lvnet_source_text(handles)):
        lines.append(f"{indent}{net}{_LVNET_DRIVER_OP}{source}")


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
    keyword = "flat-sequence" if scope.sequence_is_flat else "stacked-sequence"
    id_suffix = _lvnet_scope_id_suffix(scope.uid, verbose=verbose)
    lines.append(f"{indent}{keyword}{id_suffix}{_LVNET_BLOCK_OPEN}")
    body_indent = indent + _LVNET_INDENT
    _render_tunnel_declarations(scope, body_indent, lines)
    _render_structure_input_lines(scope, body_indent, lines, handles)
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
    keyword = _LVNET_DISABLE_KEYWORD[scope.disable_kind]
    id_suffix = _lvnet_scope_id_suffix(scope.uid, verbose=verbose)
    lines.append(f"{indent}{keyword}{id_suffix}{_LVNET_BLOCK_OPEN}")
    body_indent = indent + _LVNET_INDENT
    quote_labels = scope.disable_kind is DisableStructureKind.CONDITIONAL
    _render_tunnel_declarations(scope, body_indent, lines)
    _render_structure_input_lines(scope, body_indent, lines, handles)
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
    id_suffix = _lvnet_scope_id_suffix(scope.uid, verbose=verbose)
    lines.append(f"{indent}event-structure{id_suffix}{_LVNET_BLOCK_OPEN}")
    body_indent = indent + _LVNET_INDENT
    _render_tunnel_declarations(scope, body_indent, lines)
    _render_structure_input_lines(scope, body_indent, lines, handles)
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
    id_suffix = _lvnet_scope_id_suffix(scope.uid, verbose=verbose)
    lines.append(
        f"{indent}{_LVNET_INPLACE_SCOPE_KEYWORD}{id_suffix}{_LVNET_BLOCK_OPEN}"
    )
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
    """``feedback-node <handle> (delay=<N>) :`` (§7) --
    the SAME ``init``/``each`` shape as a loop's own ``shift-register`` border
    construct (§8), since a Feedback Node holds a value across iterations
    exactly like a shift register (see ``NetlistFeedback``'s own docstring).

    The handle IS the Feedback Node's own ``net`` (e.g. ``fb0``) -- already
    a globally-unique id assigned elsewhere (``_assign_sequential_ids_gn``),
    so unlike every other kind this needs NO lookup in ``_LvnetHandles`` at
    all: every downstream reference to it is a ``StructureTerminal`` of kind
    ``FEEDBACK``, which ``structure_terminal_text`` writes as this same ``net``.

    A Feedback Node is a state REGISTER, not a computation, so (like a
    ``shift-register``) it has no component after the keyword -- the ``:`` opens
    its ``init``/``each`` block. Its settings -- the number of
    ITERATIONS it hands the value back across (``delay``, ``feedbackNodeDelay``) and
    ``initialized`` -- ride in the header's ``(<settings>)`` group, ``delay`` always
    (``?`` when the depth was not parsed; LabVIEW enforces a delay >= 1, so it is
    never a fabricated count). ``each`` is omitted when ``recur`` is ``None``
    (never written to -- a real, faithful state per the model's own docstring),
    mirroring ``shift-register``'s optional ``each`` line. A Feedback Node whose
    initializer is unwired is ``(delay=1, initialized=False)`` and has no ``init``
    line: it starts from the value it held when the VI last ran. A header states
    the type of the value it holds when its initializer is a constant or unwired
    (``feedback-node fb0 : DBL (...) :``), as a ``shift-register``'s does; that
    type is the one a constant on ``init`` or ``each`` is read as.
    """
    attr = lvnet_settings_group(feedback.settings)
    held = (
        feedback.init.lv_type
        if isinstance(feedback.init, DefaultValue | ConstantRef)
        else None
    )
    declared = f"{_LVNET_TYPE_SEP}{type_text(held)}" if held is not None else ""
    lines.append(
        f"{indent}feedback-node {feedback.net}{declared}{attr}{_LVNET_BLOCK_OPEN}"
    )
    if not isinstance(feedback.init, DefaultValue):
        init_str = _render_lvnet_source(feedback.init, handles, held)
        lines.append(f"{indent + _LVNET_INDENT}init{_LVNET_DRIVER_OP}{init_str}")
    if feedback.recur is not None:
        recur_str = _render_lvnet_source(feedback.recur, handles, held)
        lines.append(f"{indent + _LVNET_INDENT}each{_LVNET_DRIVER_OP}{recur_str}")


def _lvnet_indicator_drive_line(
    output: BoundaryOutput, indent: str, handles: _LvnetHandles, *, verbose: bool
) -> str:
    """``<Indicator> = <source>`` (``?`` when nothing drives it): at the end of
    the diagram, or in the structure that holds the indicator's terminal."""
    source = (
        _render_lvnet_source(output.source, handles, output.lv_type)
        if output.source is not None
        else "?"
    )
    uid = _shared_terminal_uid(
        handles.shared_labels,
        "output",
        output.name,
        output.terminal_uid,
        verbose=verbose,
    )
    return (
        f"{indent}{lvnet_control_name_token(output.name)}{lvnet_id_suffix(uid)}"
        f"{_LVNET_DRIVER_OP}{source}"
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
                lines.append(
                    _lvnet_indicator_drive_line(
                        item.output, indent, handles, verbose=verbose
                    )
                )
            case NetlistControlRead():
                name = lvnet_control_name_token(item.name)
                uid = _shared_terminal_uid(
                    handles.shared_labels,
                    "input",
                    item.name,
                    item.terminal_uid,
                    verbose=verbose,
                )
                lines.append(
                    f"{indent}{_LVNET_READ_KEYWORD} {name}{lvnet_id_suffix(uid)}"
                )


def _lvnet_requirement_trailing(term: ConnectorPaneTerminal) -> str | None:
    """The §5 bare requirement keyword (``required``/``recommended``/
    ``optional``) for a boundary terminal line, verbose-only. ``None`` for
    an UNKNOWN (unresolved) wiring rule -- §5: terse omits the keyword, and
    an unresolved rule has no keyword to show even in verbose, so it
    renders exactly like terse there.
    """
    if term.wiring_requirement == WiringRequirement.UNKNOWN:
        return None
    return term.wiring_requirement.value


# What makes a NAME (a terminal, enum/ring member, or cluster field) unsafe to
# render BARE in the lvnet grammar. The real collisions are the delimiter
# SEQUENCES that separate the surrounding columns -- `` : `` (name/type,
# name/ordinal), ``, `` (member/field), `` = `` (ordinal), `` ; `` (a
# ``types :`` entry's file) -- NOT a bare
# ``:``/``,``/``=`` a name may legitimately carry with no surrounding spaces
# (``TestResult in (None: Create New)``, ``getData(a,b)``): keying on the
# sequences avoids needlessly quoting those. A structural brace/bracket or the
# quote/escape chars themselves are always unsafe, as is any leading/trailing
# whitespace. An unsafe name is quoted + backslash-escaped exactly like a
# string literal, so e.g. ``big-endian, network order`` and a control named
# ``Image Parameters : Image Type`` round-trip.
_LVNET_NAME_UNSAFE_SEQS = (" : ", ", ", " = ", " ; ")


def _lvnet_name_is_safe_bare(name: str) -> bool:
    """Whether a NAME can render BARE without breaking the parser. It is safe
    unless it (a) is empty, has leading/trailing whitespace or contains a
    control character (U+0000-U+001F, e.g. a line break), (b) contains a
    column-delimiter SEQUENCE (`` : `` / ``, `` / `` = `` / `` ; ``) at all -- a bare
    ``:``/``,``/``=`` with no surrounding spaces is fine, e.g. ``(None: Create
    New)`` -- or (c) carries an UNBALANCED quote or brace/bracket, which would
    desync ``_find_first_top_level`` / ``split_top_level_commas``'s quote/depth
    tracking. A name with BALANCED embedded quotes/parens (``methodName
    ("runTest")``) stays bare, since the tracking still lands on the real
    separator. A name that OPENS with a quote would read as a quoted token, and
    one that ENDS with `` (id <digits>)`` as a terminal's identity suffix, so both
    are quoted; so is one that ENDS in a parenthesised group of ``name=value`` items
    (`` (a=b)``), which a reader would take for a header's settings (a group such as
    ``(ms)`` has no ``=`` and stays bare). A delimiter is looked for with the spaces
    the columns around the name add (``Sort devices by :`` ends in one), a backslash
    would read as an escape, and a run of spaces would read back as one."""
    padded = f" {name} "
    return bool(
        name
        and name == name.strip()
        and not name.startswith('"')
        and not _LVNET_ID_SUFFIX_RE.search(name)
        and not ends_in_settings_group(name)
        and not any(ord(ch) < 0x20 for ch in name)
        and not any(seq in padded for seq in _LVNET_NAME_UNSAFE_SEQS)
        and "\\" not in name
        and "  " not in name
        and name.count('"') % 2 == 0
        and name.count("{") == name.count("}")
        and name.count("[") == name.count("]")
    )


def lvnet_name_token(name: str) -> str:
    """One terminal / enum-member / cluster-field NAME in the lvnet grammar:
    bare when grammar-safe (``_lvnet_name_is_safe_bare``), else quoted +
    escaped (reusing ``lvnet_literal_token``'s string escaping) so a name
    carrying a column delimiter or an unbalanced quote/brace round-trips."""
    if _lvnet_name_is_safe_bare(name):
        return name
    return lvnet_literal_token(name)


def _lvnet_name_reads_as_literal(name: str) -> bool:
    """Whether a front-panel control NAME would read as something other than
    a net where a net is expected (§2.2): a Boolean / Not-a-Path / number
    literal, the ``default`` keyword, the ``?`` unwired mark, a ``Path(...)``
    or parenthesised form, a ``read <control>`` line, a rendered structure or
    Feedback Node net, or any name holding the ``::`` terminal separator."""
    if name in _LVNET_RESERVED_CONTROL_NAMES:
        return True
    if name.startswith(_LVNET_RESERVED_CONTROL_PREFIXES):
        return True
    if name.endswith(_LVNET_DEFAULT_CONSTRUCTOR_SUFFIX):
        return True
    if is_scalar_value_text(name) or opens_value_constructor(name):
        return True
    if _LVNET_TERMINAL_SEP in name:
        return True
    if _LVNET_STRUCTURE_NET_TEXT_RE.match(name):
        return True
    try:
        float(name)
    except ValueError:
        return False
    return True


def lvnet_control_name_token(name: str) -> str:
    """One front-panel control / indicator NAME in the lvnet grammar. It is a
    ``lvnet_name_token`` that is also quoted when the bare spelling would read
    as a literal or reserved form wherever the control's net is referenced
    (``_lvnet_name_reads_as_literal``) -- so a control literally named
    ``True`` renders ``"True"`` and is never read as the Boolean constant."""
    if _lvnet_name_reads_as_literal(name):
        return lvnet_literal_token(name)
    return lvnet_name_token(name)


def pane_default_is_written(default: ScalarValue, lv_type: LVType | None) -> bool:
    """Whether a front-panel control's saved default is written: only a value that
    is not the type's empty value."""
    return default is not None and not is_empty_default(default, lv_type)


def _lvnet_pane_index_suffix(pane: ConnectorPaneTerminal) -> str | None:
    """The Phase 2 ``@<index>`` trailing column (the connector-pane identity
    surfacing this pass adds) for an ON-PANE boundary terminal row --
    rendered in BOTH terse and verbose, unlike the requirement/default
    clause ``_lvnet_boundary_trailing`` composes below: the pane SLOT index
    is structural identity (the same fact ``front-panel : / pattern :``
    names), not a lossless-verbosity nicety.

    ``None`` only when ``ConnectorPaneTerminal.index`` is genuinely
    unassigned -- never fabricated. This is also the seam an OFF-PANE
    terminal (a front-panel control/indicator not on the connector pane)
    uses: ``build_netlist_from_graph`` appends those after the on-pane
    terminals with ``index`` forced ``None`` (``netlist_build._pane_terminal``'s
    ``off_pane=True``), so this same helper renders their row with no ``@``
    at all -- see ``_render_lvnet_front_panel``, which emits them as a
    second, separate term-group right after the on-pane block.
    """
    if pane.index is None:
        return None
    return f"{_LVNET_PANE_INDEX_PREFIX}{pane.index}"


def _lvnet_caption_trailing(pane: ConnectorPaneTerminal) -> str | None:
    """The verbose ``caption "<text>"`` clause of a boundary row (``caption
    hidden "<text>"`` when the caption is set but not shown), or ``None`` when
    the control has no caption. The text uses the string-literal escaping, so
    a multi-line caption stays on one physical line."""
    if pane.caption is None:
        return None
    text = lvnet_literal_token(pane.caption)
    if pane.caption_visible:
        return f"{_LVNET_CAPTION_KEYWORD} {text}"
    return f"{_LVNET_CAPTION_KEYWORD} {_LVNET_CAPTION_HIDDEN_KEYWORD} {text}"


def _lvnet_boundary_trailing(
    pane: ConnectorPaneTerminal, *, verbose: bool
) -> str | None:
    """The trailing text for a BOUNDARY (connector-pane) terminal line: the
    §5 requirement keyword, the control's own §4 ``default <value>``
    clause and its front-panel ``caption`` clause (all VERBOSE-only,
    space-joined in that order -- §5's own worked
    example composes exactly this way: ``error in (no error) : Error
    optional default``), followed by the Phase 2 ``@<index>``
    column (``_lvnet_pane_index_suffix``, unconditional -- present in terse
    too). Terse (``verbose=False``) renders ONLY the index column.

    Closes the round-trip harness's Gap #1 (see
    ``lvkit.graph.lvnet_parse``'s module docstring / the round-trip report):
    until an earlier pass, a boundary line NEVER rendered
    ``ConnectorPaneTerminal.default`` at all, even in verbose mode -- a
    connector-pane control's authored default (e.g. a real ``U16`` output
    defaulting to ``"1"`` in ``Graphical Test Runner - Main UI - .vi``) was
    silently dropped from the lossless surface.
    """
    parts: list[str] = []
    if verbose:
        requirement = _lvnet_requirement_trailing(pane)
        if requirement is not None:
            parts.append(requirement)
        if pane.starts_hidden:
            parts.append(_LVNET_STARTS_HIDDEN_WORD)
        if pane.enable_state in _LVNET_STARTS_ENABLE_WORDS:
            parts.append(_LVNET_STARTS_ENABLE_WORDS[pane.enable_state])
        if pane.mechanical_action in _LVNET_MECH_ACTION_WORDS:
            parts.append(_LVNET_MECH_ACTION_WORDS[pane.mechanical_action])
        if pane.default_structured is not None:
            if not holds_default_value(pane.default_structured, pane.lv_type):
                shown = value_text(pane.default_structured, pane.lv_type)
                parts.append(f"{_LVNET_DEFAULT_KEYWORD} {shown}")
        elif pane_default_is_written(pane.default, pane.lv_type):
            shown = pane_default_text(pane.default, pane.lv_type)
            parts.append(f"{_LVNET_DEFAULT_KEYWORD} {shown}")
        caption = _lvnet_caption_trailing(pane)
        if caption is not None:
            parts.append(caption)
    index_suffix = _lvnet_pane_index_suffix(pane)
    if index_suffix is not None:
        parts.append(index_suffix)
    return " ".join(parts) if parts else None


def _render_lvnet_front_panel(
    module: NetlistModule, lines: list[str], *, verbose: bool
) -> None:
    """Render the Phase 2 ``front-panel :`` section: the LV-mirroring home
    for the VI's own connector pane -- its wiring ``pattern :`` (§2's
    ``ConnectorPane.pattern_id``, the conId, OMITTED entirely when unknown)
    followed by the boundary ``in``/``out`` terminal block, each row now
    carrying a trailing ``@<index>`` pane-slot column
    (``_lvnet_pane_index_suffix``). Omitted entirely (no header, no lines)
    when there is NOTHING to show -- no pattern AND no boundary terminals
    AND no off-pane terminals (a top-level/main VI) -- never an empty
    header, same convention as ``uses :``/``types :``.

    ``connector_pane.terminals`` is built (by ``build_netlist_from_graph``)
    as on-pane inputs, then on-pane outputs -- walked over the SAME
    ``ctx.inputs``/``ctx.outputs`` lists used to build
    ``module.inputs``/``module.outputs``, so it lines up POSITIONALLY, 1:1,
    with the on-pane boundary entries below -- followed by every OFF-PANE
    front-panel control/indicator (a control/indicator that exists on the
    front panel but was never wired onto the connector pane,
    ``ConnectorPaneTerminal.index is None`` -- ``netlist_build.
    _pane_terminal``'s ``off_pane=True``), which has no counterpart in
    ``module.inputs``/``.outputs`` (a wired off-pane indicator is also in
    ``module.off_pane_outputs``, for its drive line). Rendered as its OWN
    ``_render_term_group`` call, after the on-pane block: a separate column-
    alignment group (§16's "per group, never globally" rule) so an off-pane
    name/type never widens or narrows the on-pane block's own columns --
    on-pane rows stay byte-identical whether or not this VI has any
    off-pane controls at all.
    """
    pane_terminals = module.connector_pane.terminals
    n_in = len(module.inputs)
    n_out = len(module.outputs)
    input_panes = pane_terminals[:n_in]
    output_panes = pane_terminals[n_in : n_in + n_out]
    off_pane_panes = pane_terminals[n_in + n_out :]

    shared = _shared_labels(module)

    def row(keyword: str, name: str, pane: ConnectorPaneTerminal) -> _TermLine:
        return _TermLine(
            keyword,
            name,
            type_text(pane.lv_type),
            _lvnet_boundary_trailing(pane, verbose=verbose),
            control=True,
            uid=_shared_terminal_uid(
                shared, pane.direction, pane.name, pane.terminal_uid, verbose=verbose
            ),
        )

    boundary_entries: list[_TermLine] = [
        row("in ", inp.name, pane)
        for inp, pane in zip(module.inputs, input_panes, strict=True)
    ] + [
        row("out", o.name, pane)
        for o, pane in zip(module.outputs, output_panes, strict=True)
    ]

    # An off-pane row shares the exact same terminal-line shape as an
    # on-pane one (name/type/§5 requirement/§4 default) minus the ``@<index>``
    # column -- `_lvnet_boundary_trailing` already renders that correctly
    # with no extra branching, since `pane.index` is `None` here.
    off_pane_entries: list[_TermLine] = [
        row("in " if pane.direction == "input" else "out", pane.name, pane)
        for pane in off_pane_panes
    ]

    pattern_id = module.connector_pane.pattern_id
    if pattern_id is None and not boundary_entries and not off_pane_entries:
        return
    lines.append(_FRONT_PANEL_HEADER_LINE)
    content_indent = _LVNET_INDENT * 2
    if pattern_id is not None:
        lines.append(
            f"{content_indent}{_LVNET_PATTERN_KEYWORD}{_LVNET_TYPE_SEP}{pattern_id}"
        )
    if boundary_entries:
        lines.extend(_render_term_group(boundary_entries, content_indent))
    if off_pane_entries:
        lines.extend(_render_term_group(off_pane_entries, content_indent))


def _render_lvnet_dependency_interface(
    interface: list[ConnectorPaneTerminal], lines: list[str]
) -> None:
    """Render a ``subVI`` dependency's inline connector-pane interface (lvnet
    §7a, verbose-only) -- enough to rehydrate the MINIMAL graph's own leaf-
    loaded connector pane for this dependency, without a second parse.
    Indented under the dependency's own ``uses :`` entry line (LAYOUT
    PROVISIONAL, like the manifest itself -- trivial to move once the
    maintainer settles final placement).

    No requirement keyword, no driver (``_TermLine.trailing`` stays ``None``
    for both directions) -- this is the dependency's SIGNATURE, not a call
    site's own bindings; a call site's own wiring already renders under its
    own ``subVI <handle> : ...`` instance block elsewhere in the body (§7).
    Reuses ``_render_term_group``/``_lvnet_type_label`` directly -- the SAME
    column-alignment and named-type-collapsing rules every other terminal
    block in this renderer follows, never a second formatting path.
    """
    if not interface:
        return
    entries = [
        _TermLine(
            "in " if t.direction == "input" else "out",
            t.name,
            type_text(t.lv_type),
            None,
        )
        for t in interface
    ]
    lines.extend(_render_term_group(entries, _LVNET_DEP_INTERFACE_INDENT))


def _lvnet_dependency_marks(dep: NetlistDependency) -> str:
    """The verbose-only ending of a ``uses :`` entry: ``(missing)`` and
    ``(found <path>)``."""
    marks = _LVNET_DEP_MISSING if dep.missing else ""
    if dep.found is not None:
        marks += f"{_LVNET_DEP_FOUND_OPEN}{dep.found})"
    return marks


def render_lvnet_uses(
    dependencies: list[NetlistDependency], lines: list[str], *, verbose: bool
) -> None:
    """Render the lvnet ``uses :`` dependency manifest (§7a,
    ``docs/_internal/design/netlist-language.md``) -- the first "element" of
    the terse/verbose design: a plain reference list of every external file
    this VI directly depends on, present in BOTH modes. Appends directly to
    ``lines`` immediately after the ``vi <name> :`` header -- LAYOUT IS
    PROVISIONAL (the maintainer decides final section placement once every
    element exists), so this is its own small function, trivial to move.
    Omitted entirely (no lines appended) when the VI has no dependencies --
    never an empty ``uses :`` header.

    Every entry spells the path the VI stores for the dependency
    (``stored_path``). ``verbose`` also ends an entry with ``(missing)`` and
    ``(found <path>)``; terse is the documented reduction without them.

    ``verbose`` gates the SECOND, later element §7a documents: each ``subVI``
    entry's own inline connector-pane interface
    (``_render_lvnet_dependency_interface``), indented right under that
    entry's line. Terse (``verbose=False``) renders the plain reference list
    only -- byte-identical to before this element existed.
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
    under_cap_kinds = [
        len(d.kind.lvnet_word)
        for d in dependencies
        if len(d.kind.lvnet_word) <= _LVNET_DEP_KIND_CAP
    ]
    kind_width = (max(under_cap_kinds) if under_cap_kinds else 0) + 1
    needs_path_pad = any(d.path is not None for d in dependencies)
    qualified_width = 0
    if needs_path_pad:
        under_cap_q = [
            len(d.qualified)
            for d in dependencies
            if len(d.qualified) <= _LVNET_DEP_QUALIFIED_CAP
        ]
        qualified_width = (max(under_cap_q) if under_cap_q else 0) + 1
    for dep in dependencies:
        kind_part = _lvnet_capped_pad(
            dep.kind.lvnet_word, kind_width, _LVNET_DEP_KIND_CAP
        )
        if dep.unreadable is not None:
            lines.append(
                f"    {kind_part}({_LVNET_UNREADABLE_MARK} "
                f"{lvnet_literal_token(dep.unreadable)})"
            )
            continue
        marks = _lvnet_dependency_marks(dep) if verbose else ""
        if dep.path is not None:
            qualified_part = _lvnet_capped_pad(
                dep.qualified, qualified_width, _LVNET_DEP_QUALIFIED_CAP
            )
            lines.append(
                f"    {kind_part}{qualified_part}{_LVNET_DEP_PATH_SEP}{dep.path}{marks}"
            )
        else:
            lines.append(f"    {kind_part}{dep.qualified}{marks}")
        if verbose:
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
    ``_lvnet_boundary_trailing``) -- wiring_rule at call sites is not
    rendered (§5) -- plus each
    ``subVI`` ``uses :`` entry's own inline connector-pane interface (see
    ``render_lvnet_uses``/``_render_lvnet_dependency_interface``): enough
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
            lines.append(
                _lvnet_indicator_drive_line(o, body_indent, handles, verbose=verbose)
            )

    render_lvnet_named_types(collect_named_types(module, verbose=verbose), lines)

    return "\n".join(settings_before_operator(line) for line in lines)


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
        InlineConstantSettings(constant_format=net.display_format, constant_type=own)
    )
