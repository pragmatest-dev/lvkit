"""Shared netlist-diff text helpers.

The small text helpers ``diff.py``'s node-first text diff needs off a
``NetlistModule``: ``ambiguous_bares`` (bare net names that collide across
instances), ``instance_line`` and ``scope_header`` (one-line renderers for an
instance / a scope header).

This module must NEVER import from ``.netlist`` -- ``netlist.py`` imports these
names back from here for re-export, and a reverse import would be a fragile,
import-order-dependent circular import. ``netlist.py`` re-exports them so every
existing ``from ...graph.netlist import ambiguous_bares`` (etc.) call site --
``diff.py``, tests -- keeps working unchanged.
"""

from __future__ import annotations

from dataclasses import replace

from .border_kind import BorderKind
from .lvnet_settings import settings_items
from .netlist_build import index_module
from .netlist_models import (
    ExpressViSettings,
    NetlistConstant,
    NetlistControlRead,
    NetlistFeedback,
    NetlistIndicatorDrive,
    NetlistInstance,
    NetlistItem,
    NetlistModule,
    NetlistScope,
    NetlistTerminalBinding,
    NetRef,
    NodeSettings,
    XDataNodeSettings,
)
from .netref_text import (
    NetNames,
    binding_terminal_name,
    hop_input_tunnels,
    net_names,
    ref_bare,
    ref_node,
    ref_occurrence,
    ref_render,
    ref_terminal,
)
from .timed_structure import data_node_title


def compared_settings(settings: NodeSettings | None) -> NodeSettings | None:
    """``settings`` without what is not compared as a setting, which a modified
    node's line leaves out too: a configuration is compared field by field
    (``diff.configuration``), and a data node's ``object`` is the handle of its
    structure, whose uid LabVIEW may re-assign."""
    if isinstance(settings, XDataNodeSettings):
        return replace(settings, configuration=None, object=None)
    if isinstance(settings, ExpressViSettings):
        return replace(settings, configuration=None)
    return settings


def _collect_refs(items: list[NetlistItem], names: NetNames) -> list[NetRef]:
    """Every NetRef appearing anywhere in a body (inputs, outputs, and
    scope selectors), for global bare-name disambiguation.

    Deliberately does NOT recurse into any merge's source refs -- neither a
    scope's ``GammaMerge.cases[].source`` / ``MuMerge.init``/``recur`` /
    ``EtaMerge.value``, nor (symmetrically) a standalone ``NetlistFeedback``'s
    ``init``/``recur``. Every one of those sources aliases a producer already
    reachable elsewhere in the walk -- a boundary control (never ambiguous by
    itself) or some instance's own output (collected when THAT instance is
    walked) -- so re-adding the same identity here is redundant, not a
    genuinely new disambiguation source.
    """
    refs: list[NetRef] = []
    for item in items:
        match item:
            case NetlistInstance():
                # Phase A: an unwired input's binding carries no ``net`` (it
                # has a ``default`` instead, see ``NetlistTerminalBinding``) --
                # never a disambiguation source, so skip it here exactly as
                # it was always absent before Phase A (when it was dropped
                # from ``inputs`` entirely).
                refs.extend(
                    hop_input_tunnels(b.net, names)
                    for b in item.inputs
                    if b.net is not None
                )
                refs.extend(o.net for o in item.outputs)
            case NetlistScope():
                refs.extend(
                    hop_input_tunnels(t.source, names)
                    for t in item.terminals
                    if t.net.kind is BorderKind.SELECTOR
                    and isinstance(t.source, NetRef)
                )
                for frame in item.frames:
                    refs.extend(_collect_refs(frame.body, names))
            case NetlistFeedback():
                pass
            case NetlistConstant():
                # A constant's OWN declaration carries no NetRef of its own
                # (its net is a plain identifier built at the point of use,
                # already collected there via a consumer's
                # ``NetlistTerminalBinding.net`` -- see ``_resolve_source_gn``).
                pass
            case NetlistIndicatorDrive() | NetlistControlRead():
                # Like the end-of-diagram drive lines, not a disambiguation
                # source: the indicator's source is a net some node declared.
                pass
    return refs


def ambiguous_bares(module: NetlistModule) -> set[str]:
    """Bare names that map to more than one distinct producing net.

    Disambiguation rule: if two DIFFERENT source terminals would render the
    same ``bare``, both must be qualified wherever referenced (e.g.
    ``startTest.TestCase`` vs ``defaultTestResult.TestCase`` instead of two
    ambiguous ``TestCase``).
    """
    names = diff_net_names(module)
    bare_to_identities: dict[str, set[tuple[str | None, int | None, str]]] = {}
    for ref in _collect_refs(module.body, names):
        identity = (
            ref_node(ref, names.names_by_uid),
            ref_occurrence(ref, names.occurrence_by_uid),
            ref_terminal(ref, names),
        )
        bare = ref_bare(ref, names)
        bare_to_identities.setdefault(bare, set()).add(identity)
    return {bare for bare, ids in bare_to_identities.items() if len(ids) > 1}


def _data_node_title(instance: NetlistInstance) -> str | None:
    """``data_node_title`` of an instance."""
    settings = instance.settings
    role = settings.role if isinstance(settings, XDataNodeSettings) else None
    return data_node_title(role, instance.label)


def diff_net_names(module: NetlistModule) -> NetNames:
    """``net_names`` as a diff writes them: an unlabelled data node is named by its
    role, so node rows and the wire ends naming them agree. Its ``#n`` counts the
    nodes shown under that name, in the module's order; ``None`` when it is the only
    one."""
    names = net_names(module)
    instances, _ = index_module(module)
    titles = {
        uid: title
        for uid, instance in instances.items()
        if (title := _data_node_title(instance)) is not None
    }
    shown = {**names.names_by_uid, **titles}
    counts = dict(names.occurrence_by_uid)
    for title in sorted(set(titles.values())):
        named = [uid for uid, name in shown.items() if name == title]
        for n, uid in enumerate(named, start=1):
            counts[uid] = n if len(named) > 1 else None
    return replace(names, names_by_uid=shown, occurrence_by_uid=counts)


def _bracket_settings(
    instance: NetlistInstance, *, modified: bool
) -> NodeSettings | None:
    """The settings a row's bracket shows: without the role a data node's title
    already says, and in a modified node's row, whose list of changes follows it,
    only the ones compared as settings."""
    settings = compared_settings(instance.settings) if modified else instance.settings
    if (
        isinstance(settings, XDataNodeSettings)
        and _data_node_title(instance) is not None
    ):
        return replace(settings, role=None)
    return settings


def _instance_name_display(
    instance: NetlistInstance, names: NetNames, settings: NodeSettings | None
) -> str:
    """The instance's own header text -- name, ``#n`` occurrence tag, and any
    bracket suffix -- with NO ports/connections (that's ``instance_line``'s
    job). Split out of ``instance_line`` since the header assembly (occurrence
    + operation suffix + object/method suffix) is a self-contained concern.

    The name and ``#n`` tag are the ones ``names`` holds for the instance, and the
    bracket shows ``settings``.

    A global variable's Global VI and access (``[Data.vi read]``) take the same
    slot, naming where the control named by ``name`` lives; a Shared Variable's
    library and access (``[Lib.lvlib write]``) do too.

    A Property Node's ``object_name`` (its target CLASS, e.g. "Bool") gets
    the same bracket-suffix treatment as the settings (``[mode: or]``) -- the two never
    co-occur (a property node is never a primitive node), so one visual slot
    serves both without collision: ``Property Node#1 [Bool]``.

    An Invoke Node's ``method_name`` gets the SAME bracket suffix slot,
    rendered ``object:method`` (``Invoke Node#1 [Library:Open Project]``) --
    ``:`` reads as "the method OF this object", the same idiom the
    qualified-name display already uses elsewhere (``owning_libraries``
    joined with ``:``). When ``object_name`` is absent the bracket holds
    just the method.
    """
    occurrence = names.occurrence_by_uid.get(instance.uid)
    tag = f"#{occurrence}" if occurrence else ""
    shown = ", ".join(f"{name}: {token}" for name, token in settings_items(settings))
    op_suffix = f" [{shown}]" if shown else ""
    if instance.method_name:
        obj = (
            f"{instance.object_name}:{instance.method_name}"
            if instance.object_name
            else instance.method_name
        )
        obj_suffix = f" [{obj}]"
    elif instance.object_name:
        obj_suffix = f" [{instance.object_name}]"
    elif instance.global_vi:
        obj_suffix = f" [{instance.global_vi} {instance.access}]"
    elif instance.library:
        obj_suffix = f" [{instance.library} {instance.access}]"
    elif instance.access:
        obj_suffix = f" [{instance.access}]"
    else:
        obj_suffix = ""
    name = names.names_by_uid.get(instance.uid, instance.name)
    return f"{name}{tag}{op_suffix}{obj_suffix}"


def _ref_text(ref: NetRef, names: NetNames, ambiguous: set[str] | None) -> str:
    """``ref`` as the netlist shows it, naming the producer behind a structure's
    input tunnel: qualified when its short name is in ``ambiguous`` (``None``:
    never qualified)."""
    ref = hop_input_tunnels(ref, names)
    bare = ref_bare(ref, names)
    return ref_render(
        ref,
        names,
        qualified=ambiguous is not None and bare in ambiguous,
    )


def instance_line(
    instance: NetlistInstance,
    ambiguous: set[str],
    names: NetNames,
    *,
    modified: bool = False,
) -> str:
    """NODE-FIRST netlist line: ``"name(ins) -> outs"`` (``"name(ins)"`` when no
    outputs) -- NO indent or gutter; callers own that.

    Node-first is the real netlist convention: SPICE (``R1 n1 n2 1k``) and
    Verilog (``and2 u1 (.a(w1), .b(w2))``) both lead with the COMPONENT, then
    its connections. The node is the subject; wires are its attributes. It also
    makes a VI and each node inside it read the SAME shape (``NAME(ins) -> outs``)
    and keeps a diff node-centric -- the changed node's name sits right after
    the ``+/-/~`` gutter. The
    header itself (``name``/``#n``/bracket suffixes) is ``_instance_name_display``.

    Inputs use NAMED-TERMINAL association (Verilog ``.port(net)`` / VHDL
    ``port => signal`` / Python kwargs), rendered ``terminal=net`` -- each wire
    is tied to the declared input terminal it feeds, not left positional. An
    inverted input (``NetlistTerminalBinding.inverted`` -- the "Not" bubble
    LabVIEW draws directly on that input, negating it before the node's own
    operation runs) renders ``terminal=not(net)``: a function-form wrapper around
    the net, ASCII and arrow-safe (``->`` only, never ``<-``), the same
    convention ``_ascii_arrows`` reserves arrows for elsewhere in a diff.
    A non-inverted input is unchanged from before this flag existed.

    Each accessed property's terminal is already labelled by its real NAME (not
    a numeric index) via the load-time ``op_walk.stamp_property_value_names``
    stamp on its VALUE terminal's ``display_name`` -- a WRITTEN property
    shows as an input binding (``Value=<net>``), a READ property as a named
    output net -- so no further special-casing is needed here; direction is
    unambiguous from which side of ``->`` a property's terminal appears on (see
    ``NetlistInstance.properties`` for the JSON-only structured mirror of
    the same facts).

    Parameter terminal NAMES are never available in the VI file for an Invoke
    Node (they live in the method's VI-server signature) -- ``ins``/``outs``
    below stay numeric for an invoke node; only the node's OWN identity
    (``_instance_name_display``) gains the method it calls.

    ``modified`` is set for the row of a modified node, whose list of changes
    follows the line: its bracket leaves out the configuration (and a data
    node's ``object``), which an added or removed node's row keeps.
    """
    name_disp = _instance_name_display(
        instance, names, _bracket_settings(instance, modified=modified)
    )

    def _bind(b: NetlistTerminalBinding) -> str:
        assert b.net is not None
        net = _ref_text(b.net, names, ambiguous)
        # An inverted input wraps the net in `not(...)` -- a function form that
        # reads clearly and can't be mistaken for the primitive "Not Equal?"
        # the way a bare `NOT `/`!` prefix glued to the name would.
        terminal = binding_terminal_name(b)
        return f"{terminal}={f'not({net})' if b.inverted else net}"

    # Phase A: ``instance.inputs`` now carries EVERY real terminal, wired or
    # not (see ``NetlistTerminalBinding``) -- this renderer only ever shows
    # wired ones, so filter back down to only the wired bindings.
    wired_inputs = [b for b in instance.inputs if b.net is not None]
    ins = ", ".join(_bind(b) for b in wired_inputs)
    base = f"{name_disp}({ins})"
    if instance.outputs:
        outs = ", ".join(_ref_text(o.net, names, None) for o in instance.outputs)
        return f"{base} -> {outs}"
    return base


def scope_header(scope: NetlistScope, ambiguous: set[str], names: NetNames) -> str:
    """``"case (sel):"`` / ``"while (sel):"`` / ``"for (sel):"`` /
    ``"sequence:"`` / ``"disabled:"`` -- NO indent, no frames."""
    if scope.kind == "sequence":
        return "sequence:"
    sel_str = None
    selector = next(
        (
            t.source
            for t in scope.terminals
            if t.net.kind in (BorderKind.SELECTOR, BorderKind.CONDITION)
            and isinstance(t.source, NetRef)
        ),
        None,
    )
    if selector is None and scope.condition is not None:
        selector = scope.condition
    if selector is not None:
        sel_str = _ref_text(selector, names, ambiguous)
    return f"{scope.kind} ({sel_str}):" if sel_str else f"{scope.kind}:"
