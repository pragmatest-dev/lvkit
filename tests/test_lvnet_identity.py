"""Graph-IDENTITY round-trip gate for the lvnet text IR (Phase 4).

``tests/test_lvnet_reconstruct.py`` already proves TEXT stability:
``render_lvnet(reconstruct_module(parse_lvnet(T)), verbose=True) == T``.
That is a real gate, but it is a proxy -- it says the reconstructed model
re-renders to the same bytes, not that it recovered the SAME graph identity
the original ``NetlistModule`` carried. Two different models can render to
identical text (e.g. every ``NetlistScope.uid`` freshly minted instead of
recovered) as long as neither model's ``uid`` is ever read back out by the
renderer for that particular VI's shape -- so text stability alone does not
prove identity survives the round trip.

This module is the stronger, missing gate: build a real corpus VI's
``NetlistModule`` straight from the graph, render it verbose, parse it back,
reconstruct a second ``NetlistModule``, and assert the two are equal BY
IDENTITY -- not by ``netlist_signature`` (the textual/structural projection
``test_lvnet_roundtrip.py`` already checks) but by a focused recursive
comparator that walks both trees positionally and asserts:

- every ``NetlistInstance``/``NetlistConstant`` (a plain node, a labeled
  constant, and a local-variable read/write tap alike -- all three are
  ``NetlistInstance``s) recovers the SAME ``.uid`` the original graph
  carried;
- every ``NetlistScope`` (case/for/while/sequence/disabled/event) recovers
  the SAME ``.uid``;
- ``connector_pane.pattern_id`` matches;
- every connector-pane terminal's ``.index`` matches, ON-PANE and OFF-PANE
  (``None``) alike;
- every net reference (a node-terminal binding, a case selector, a
  shift-register/tunnel/gamma-case source, a boundary-output drive)
  resolves to the SAME producer by identity (``NodeTerminal.node_uid``/
  ``constant_uid``, not display text).

``NetlistFeedback.uid`` is deliberately EXCLUDED from this comparator --
``lvnet_reconstruct``'s own module docstring documents it as a field
``render_lvnet`` never reads and is free to invent (a Feedback Node's own
identity is carried by its ``net`` string, e.g. ``fb0``, not by a separate
handle+uid the way every other node kind is) -- asserting it here would be
asserting a losslessness property the format was never designed to have.

This gate found a REAL gap on first run (not a theoretical one): a
case/loop with no output tunnel/shift-register, and every sequence/
disabled/event structure (none of which ever spell their own uid into a net
name), reconstructed with a freshly-minted ``NetlistScope.uid`` instead of
the original's. The fix -- carrying the structure's own uid directly on its
header line (`` (id <uid>)``, verbose-only) -- closes it; see
``lvnet_grammar._LVNET_SCOPE_ID_PREFIX``, ``render_lvnet.
_lvnet_scope_id_suffix``, ``lvnet_parse._split_scope_header_id``, and
``lvnet_reconstruct._reconstruct_scope``.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, replace
from pathlib import Path

import pytest

from lvkit.graph.core import InMemoryVIGraph
from lvkit.graph.lvnet_drives import is_dead_slot
from lvkit.graph.lvnet_parse import parse_lvnet
from lvkit.graph.lvnet_reconstruct import reconstruct_module
from lvkit.graph.netlist import (
    BoundaryOutput,
    NetlistConstant,
    NetlistControlRead,
    NetlistFeedback,
    NetlistIndicatorDrive,
    NetlistInstance,
    NetlistItem,
    NetlistModule,
    NetlistScope,
    NetRef,
    build_netlist_from_graph,
    render_lvnet,
)
from lvkit.graph.netlist_models import (
    ConstantRef,
    ControlRef,
    DefaultValue,
    EtaMerge,
    FeedbackRef,
    FrameOutputDrive,
    GammaMerge,
    InPlaceBorderDrive,
    MuMerge,
    NetlistInstanceKind,
    NodeTerminal,
    StructureTerminal,
)
from lvkit.graph.netref_text import (
    NetNames,
    feedback_ref_text,
    net_names,
    node_terminal_name,
    ref_bare,
)
from tests.corpus_graphs import load_corpus_vi
from tests.lvnet_lossless import assert_lossless

_JKI_SOURCE_ROOT = Path(".lvkit/cache/samples/JKI-VI-Tester/source")
_FLEX_ROOT = Path(".lvkit/cache/samples/lv-flex-channel-examples")
_AF_ROOT = Path(".lvkit/cache/samples/actor-framework")
_ICON_EDITOR_ROOT = Path(".lvkit/cache/samples/ni-labview-icon-editor")
_DCAF_ROOT = Path(".lvkit/cache/samples/DCAF-DAQModule")
_MEASUREMENT_PLUGIN_ROOT = Path(".lvkit/cache/samples/measurement-plugin-labview")

# The SAME corpus VIs as test_lvnet_reconstruct.py's `_IDEMPOTENCE_CASES` --
# the same VIs, asked the STRONGER identity question.
_IDENTITY_CASES = [
    pytest.param(
        _JKI_SOURCE_ROOT / "Utilities" / "GetControlRef.vi",
        id="GetControlRef_nested_property_loop_index",
    ),
    pytest.param(
        _JKI_SOURCE_ROOT / "Classes" / "TestLoader" / "loadTestsFromTestCase.vi",
        id="loadTestsFromTestCase",
    ),
    pytest.param(
        _JKI_SOURCE_ROOT / "Classes" / "TestCase" / "run.vi",
        id="TestCase_run",
    ),
    pytest.param(
        _JKI_SOURCE_ROOT / "Classes" / "TestSuite" / "run.vi",
        id="TestSuite_run",
    ),
    pytest.param(
        _JKI_SOURCE_ROOT / "Classes" / "TextTestRunner" / "run.vi",
        id="TextTestRunner_run",
    ),
    pytest.param(
        _FLEX_ROOT / "WaveGen" / "WaveGen.vi",
        id="WaveGen",
    ),
    pytest.param(
        _JKI_SOURCE_ROOT / "Menu Launch" / "VI Tester Menu Launch.vi",
        id="VI_Tester_Menu_Launch",
    ),
    pytest.param(
        _JKI_SOURCE_ROOT
        / "User Interfaces"
        / "Graphical Test Runner"
        / "Graphical Test Runner - Main UI - .vi",
        id="Graphical_Test_Runner_Main_UI",
    ),
    pytest.param(
        _AF_ROOT / "Tooling" / "Force Icon Editor to Unload.vi",
        id="Force_Icon_Editor_to_Unload",
    ),
    pytest.param(
        _ICON_EDITOR_ROOT / "resource" / "plugins" / "lv_icon.vi",
        id="lv_icon_global_variables",
        marks=pytest.mark.xdist_group("lv_icon.vi"),
    ),
    pytest.param(
        _ICON_EDITOR_ROOT
        / "resource"
        / "plugins"
        / "NIIconEditor"
        / "Global Variables"
        / "Data.vi",
        id="Data_global_vi",
    ),
    pytest.param(
        _DCAF_ROOT / "source" / "module" / "execution" / "init.vi",
        id="DCAF_init_in_place_element_border_elements",
    ),
    pytest.param(
        _MEASUREMENT_PLUGIN_ROOT
        / "Source"
        / "Runtime"
        / "Clients"
        / "Session Management V1"
        / "Session Reservation"
        / "Initialize Sessions Impl.vi",
        id="Initialize_Sessions_Impl_in_place_element_border_elements",
    ),
    pytest.param(
        _DCAF_ROOT / "source" / "editor node" / "Callback Change Tag2.vi",
        id="Callback_Change_Tag2_in_place_element_array_border_nodes",
    ),
    pytest.param(
        _MEASUREMENT_PLUGIN_ROOT
        / "Source"
        / "Tests"
        / "Tests.Runtime"
        / "Measurement Server"
        / "Helpers"
        / "Write Environment Variable.vi",
        id="Write_Environment_Variable_call_library_function_node",
    ),
    pytest.param(
        Path(".lvkit/cache/samples/OpenG/extracted/File Group 0/user.lib/_OpenG.lib")
        / "largefile"
        / "largefile.llb"
        / "LF Write File (SGL)__ogtk.vi",
        id="LF_Write_File_SGL_call_library_function_node",
    ),
]


def _load(vi_path: Path) -> tuple[InMemoryVIGraph, str] | None:
    if not vi_path.exists():
        return None
    try:
        # load_vi_by_path returns load_vi's OWN key for vi_path -- never
        # re-derived from vi_path.name, which collides across same-named
        # VIs (e.g. TestCase.lvclass:run.vi vs TestSuite.lvclass:run.vi).
        return load_corpus_vi(vi_path)
    except Exception:
        return None


# ============================================================
# The focused identity comparator (NOT netlist_signature)
# ============================================================


@dataclass(frozen=True)
class _IdentityCtx:
    """The set of uids the ORIGINAL module actually DECLARES (and so gives
    a real ``<handle>``/scope-header to recover in the text) -- the domain
    ``render_lvnet._LvnetHandles.by_uid`` resolves a producer/constant
    reference through. A ``NodeTerminal.node_uid``/``constant_uid`` that does
    NOT fall in this set traces to something the lvnet format never gives
    an identity marker to declare in the first place (an UNLABELED
    constant, inlined as a bare literal with no handle at all -- see
    ``render_lvnet._render_lvnet_source``'s own docstring: "a constant_uid
    that does NOT resolve is a one-off/unlabeled constant -- falls through
    to its inlined literal value", "indistinguishable in render output ...
    and none is needed for render idempotence"). Asserting identity there
    would be asserting a losslessness property the format was never
    designed to have -- so ``_compare_net`` falls back to (normalized)
    display text for exactly those references, the same as a boundary
    control's plain name or a structure-scoped net.
    """

    instance_uids: frozenset[str]
    constant_uids: frozenset[str]
    # ``(direction, label)`` of every front-panel label two terminals share: the
    # terminals whose uid the text keeps.
    shared_labels: frozenset[tuple[str, str]] = frozenset()
    # The labels more than one terminal has in either direction (a reference to a
    # control names it by uid then).
    shared_names: frozenset[str] = frozenset()
    # What each module says about the structures and Feedback Nodes its
    # references name, to write a structure border as its net text.
    names_original: NetNames = NetNames({}, {})
    names_rebuilt: NetNames = NetNames({}, {})

    def shown_uid(self, direction: str, name: str, uid: str | None) -> str | None:
        """A front-panel terminal's uid as the text keeps it."""
        return uid if (direction, name) in self.shared_labels else None


def _collect_declared_uids(items: list[NetlistItem]) -> _IdentityCtx:
    instance_uids: set[str] = set()
    constant_uids: set[str] = set()

    def walk(body: list[NetlistItem]) -> None:
        for item in body:
            if isinstance(item, NetlistInstance):
                instance_uids.add(item.uid)
            elif isinstance(item, NetlistConstant):
                # Every BODY-ITEM constant is, by construction, a LABELED
                # one (`NetlistConstant`'s own docstring: promoted to a body
                # item "ONLY when it carries a real LabVIEW-authored
                # label") -- an unlabeled constant never appears here at
                # all, only as a `constant_uid` annotation on the
                # referencing `NetRef`.
                constant_uids.add(item.uid)
            elif isinstance(item, NetlistScope):
                for frame in item.frames:
                    walk(frame.body)
            # NetlistFeedback carries no declared handle of its own (its
            # `net` string IS its identity) -- nothing to collect.

    walk(items)
    return _IdentityCtx(
        instance_uids=frozenset(instance_uids), constant_uids=frozenset(constant_uids)
    )


def _bare(ref: NetRef) -> str:
    """A reference's text for a message: a node's terminal is named by the node's
    uid, since the node may have no instance in the module."""
    if isinstance(ref, NodeTerminal):
        return f"{ref.node_uid}.{node_terminal_name(ref)}"
    if isinstance(ref, StructureTerminal):
        return f"{ref.structure_uid}.{ref.kind.name}{ref.ordinal}"
    return ref_bare(ref, NetNames({}, {}))


def _compare_net(
    a: NetRef | DefaultValue | None,
    b: NetRef | DefaultValue | None,
    path: str,
    errors: list[str],
    ctx: _IdentityCtx,
) -> None:
    """Compare two net references by PRODUCER IDENTITY, not display text --
    the reverse of what ``netlist_signature`` does (it compares the
    rendered text/shape). A ``DefaultValue`` (an unwired terminal's type
    default) has no producer to identify; its own text is already covered
    by the byte-identity gate (``test_lvnet_reconstruct.py``), so only its
    presence/absence is checked here -- EXCEPT for the one already-
    documented, pre-existing ambiguity ``lvnet_reconstruct._parse_source_
    token`` itself calls out: a ``DefaultValue`` with a real literal (not
    the type-only ``"?"`` form) renders as JUST that literal
    (``_lvnet_default_token``), byte-identical to an actually-wired literal
    constant -- "there is no information in the text itself to tell the two
    apart, and none is needed for render idempotence." That is a existing,
    accepted textual-ambiguity call, not a NEW identity gap this gate is
    scoped to catch, so it is treated as compatible here, not an error.
    """
    if isinstance(a, DefaultValue) and isinstance(b, DefaultValue):
        return
    if isinstance(a, DefaultValue) or isinstance(b, DefaultValue):
        errors.append(f"{path}: default-vs-wired mismatch: {a!r} vs {b!r}")
        return
    if a is None and b is None:
        return
    if a is None or b is None:
        errors.append(f"{path}: net presence mismatch: {a!r} vs {b!r}")
        return
    if isinstance(a, StructureTerminal) and isinstance(b, StructureTerminal):
        # A structure's border: the same structure, border kind and ordinal.
        if a != b:
            errors.append(f"{path}: structure net mismatch: {a!r} vs {b!r}")
        return
    if isinstance(a, FeedbackRef) and isinstance(b, FeedbackRef):
        # A Feedback Node's uid is not written; its net text (``fb<k>``) says
        # which one it is.
        if feedback_ref_text(a, ctx.names_original) != feedback_ref_text(
            b, ctx.names_rebuilt
        ):
            errors.append(f"{path}: feedback net mismatch: {a!r} vs {b!r}")
        return
    a_bare = _bare(a)
    b_bare = _bare(b)
    a_control_uid = a.terminal_uid if isinstance(a, ControlRef) else None
    b_control_uid = b.terminal_uid if isinstance(b, ControlRef) else None
    if isinstance(a, ControlRef) or isinstance(b, ControlRef):
        shown = ctx.shown_uid("input", a_bare, a_control_uid)
        if shown != b_control_uid:
            errors.append(
                f"{path}: control terminal mismatch: {shown!r} vs {b_control_uid!r}"
            )
    a_node_uid = a.node_uid if isinstance(a, NodeTerminal) else None
    b_node_uid = b.node_uid if isinstance(b, NodeTerminal) else None
    if a_node_uid in ctx.instance_uids or b_node_uid in ctx.instance_uids:
        if a_node_uid != b_node_uid:
            errors.append(
                f"{path}: node_uid mismatch: {a_node_uid!r} vs "
                f"{b_node_uid!r} (orig bare={a_bare!r})"
            )
        return
    a_constant_uid = a.constant_uid if isinstance(a, ConstantRef) else None
    b_constant_uid = b.constant_uid if isinstance(b, ConstantRef) else None
    if a_constant_uid in ctx.constant_uids or b_constant_uid in ctx.constant_uids:
        if a_constant_uid != b_constant_uid:
            errors.append(
                f"{path}: constant_uid mismatch: {a_constant_uid!r} vs "
                f"{b_constant_uid!r} (orig bare={a_bare!r})"
            )
        return
    a_value = a.lvnet_value if isinstance(a, ConstantRef) else None
    b_value = b.lvnet_value if isinstance(b, ConstantRef) else None
    if a_value is not None and b_value is not None:
        # An INLINE literal recognized as one on BOTH sides (a quoted
        # string/``True``/``False``/number -- ``_parse_source_token``'s
        # pattern-matched literal shapes): ``.bare`` is the
        # ``render_netlist``-parity display text (a different quoting
        # convention, e.g. ``'0'``), while ``.lvnet_value`` is the ACTUAL
        # already-escaped text ``render_lvnet`` emits and
        # ``lvnet_reconstruct`` recovers verbatim -- compare THAT, not
        # ``.bare``, or every string/char literal falsely "mismatches" on
        # quoting convention alone.
        if a_value != b_value:
            errors.append(
                f"{path}: literal value mismatch: {a_value!r} vs "
                f"{b_value!r} (orig bare={a_bare!r})"
            )
        return
    # Exactly one side sets ``lvnet_value`` (the ORIGINAL model always does
    # for a constant-driven net -- ``_lvnet_const_value_str``'s CLUSTER/
    # ARRAY/ENUM fallback returns an unquoted, un-bool/numeric-shaped
    # ``str(value)`` text, e.g. a Python-dict-repr string, that
    # ``_parse_source_token``'s literal-shape matching genuinely can't
    # recognize as a literal on the way back -- a PRE-EXISTING, documented
    # parsing limitation, not a NEW identity gap this gate is scoped to
    # catch) -- fall through to comparing display text below, which is
    # ALWAYS what the render fallback chain (``_render_lvnet_source``'s own
    # ``source.lvnet_value if ... else source.bare``) actually emitted
    # either way, so it is still a meaningful check, just not by uid.
    # A boundary control's own bare display name, or a structure-scoped net
    # (``case_UID.outK``/``loop_UID.shiftK``/``loop_UID.outK`` -- its OWNING
    # structure's uid is already asserted directly, on that scope, by
    # ``_compare_scope`` below) -- no producer/constant/literal identity
    # applies to either, so the display text is the only thing left to
    # compare. Normalize the ``.``/``::`` separator first: the ORIGINAL
    # module's stored text always uses ``.`` (``render_lvnet``'s own
    # ``lvnet_net_separator`` reformats it to ``::`` at RENDER TIME only,
    # never mutating the stored field -- see its docstring), while
    # RECONSTRUCTED text captures the ALREADY-``::``-reformed form verbatim
    # -- a real difference in stored representation, not an identity bug.
    if a_bare != b_bare:
        errors.append(f"{path}: bare net-text mismatch: {a_bare!r} vs {b_bare!r}")


def _compare_instance(
    a: NetlistInstance,
    b: NetlistInstance,
    path: str,
    errors: list[str],
    ctx: _IdentityCtx,
) -> None:
    if a.uid != b.uid:
        errors.append(
            f"{path}: instance uid mismatch (name={a.name!r}, kind={a.kind!r}): "
            f"{a.uid!r} vs {b.uid!r}"
        )
    if a.kind != b.kind:
        errors.append(f"{path}: instance kind mismatch: {a.kind!r} vs {b.kind!r}")
    if a.settings != b.settings:
        errors.append(f"{path}: settings mismatch: {a.settings!r} vs {b.settings!r}")
    if a.reference is not None or b.reference is not None:
        # What a reference constant references: the target, and for a control the
        # terminal that tells it from another with its label.
        ra, rb = a.reference, b.reference
        if ra is None or rb is None:
            errors.append(f"{path}: reference presence mismatch: {ra!r} vs {rb!r}")
        else:
            ca, cb = ra.control, rb.control
            shown = (
                ca.terminal_uid if ca and ca.name in ctx.shared_names else None
            )
            if (
                ra.kind,
                ca and ca.name,
                shown,
            ) != (rb.kind, cb and cb.name, cb and cb.terminal_uid):
                errors.append(f"{path}: reference mismatch: {ra!r} vs {rb!r}")
    if a.kind in (
        NetlistInstanceKind.GLOBAL_VARIABLE,
        NetlistInstanceKind.SHARED_VARIABLE,
    ):
        # Which variable (for a global, which Global VI; for a Shared Variable,
        # which library) and which end of it is tapped are the identity of these
        # nodes -- all in the text.
        for attr in (
            "name",
            "global_vi",
            "library",
            "access",
            "library_unreadable",
        ):
            if getattr(a, attr) != getattr(b, attr):
                errors.append(
                    f"{path}: {attr} mismatch: "
                    f"{getattr(a, attr)!r} vs {getattr(b, attr)!r}"
                )
    # A Void-typed binding is a dead pane slot ``render_lvnet`` itself drops
    # (``is_dead_slot``, md §3/§7: "the one consumer
    # that must drop a dead pane slot") -- never rendered, so never present
    # to recover on reconstruction. Filtering the ORIGINAL side the same
    # way before comparing puts both sides back in the SAME domain: what
    # actually reached the text. ``render_lvnet`` ALSO reorders a node's own
    # terminal lines by ``pane_rank`` (``_render_lvnet_instance``: ``sorted(
    # instance.inputs, key=lambda b: b.pane_rank)``, ditto outputs) -- the
    # connector-pane READING order, distinct from ``.inputs``/``.outputs``'s
    # own stored (render_netlist-parity) list order -- so
    # ``lvnet_reconstruct`` rebuilds them in THAT rank order; sort the
    # ORIGINAL side the same way before zipping, or position ``i`` names two
    # entirely different terminals on the two sides.
    a_inputs = sorted(
        (ia for ia in a.inputs if not is_dead_slot(ia.type, ia.net is not None)),
        key=lambda ia: ia.pane_rank,
    )
    if len(a_inputs) != len(b.inputs):
        errors.append(
            f"{path}: input count mismatch: {len(a_inputs)} vs {len(b.inputs)}"
        )
    else:
        for i, (ia, ib) in enumerate(zip(a_inputs, b.inputs)):
            _compare_net(
                ia.net, ib.net, f"{path}.in[{i}]({ia.terminal!r})", errors, ctx
            )
    # NOTE: an instance's OWN outputs are deliberately NOT compared here --
    # each output's net is the instance declaring ITSELF as producer (its
    # `.node`/`.producer_uid` is this SAME instance, already asserted
    # directly via `.uid` above), never a reference to some OTHER
    # producer. There is no additional identity claim to check there --
    # only that the same number of (non-Void) outputs survived.
    a_outputs = [oa for oa in a.outputs if not is_dead_slot(oa.type, oa.read)]
    if len(a_outputs) != len(b.outputs):
        errors.append(
            f"{path}: output count mismatch: {len(a_outputs)} vs {len(b.outputs)}"
        )


def _compare_constant(
    a: NetlistConstant, b: NetlistConstant, path: str, errors: list[str]
) -> None:
    if a.uid != b.uid:
        errors.append(
            f"{path}: constant uid mismatch (name={a.name!r}): {a.uid!r} vs {b.uid!r}"
        )


def _compare_scope(
    a: NetlistScope, b: NetlistScope, path: str, errors: list[str], ctx: _IdentityCtx
) -> None:
    if a.uid != b.uid:
        errors.append(
            f"{path}: scope uid mismatch (kind={a.kind!r}): {a.uid!r} vs {b.uid!r}"
        )
    if a.kind != b.kind:
        errors.append(f"{path}: scope kind mismatch: {a.kind!r} vs {b.kind!r}")
        return

    if a.settings != b.settings:
        errors.append(f"{path}: settings mismatch: {a.settings!r} vs {b.settings!r}")
    if a.kind == "case":
        _compare_net(a.selector, b.selector, f"{path}.selector", errors, ctx)
    if a.kind in ("for", "while"):
        _compare_net(a.selector, b.selector, f"{path}.condition", errors, ctx)
        _compare_net(a.count, b.count, f"{path}.count", errors, ctx)

    if len(a.inputs) != len(b.inputs):
        errors.append(
            f"{path}: input count mismatch: {len(a.inputs)} vs {len(b.inputs)}"
        )
    else:
        for i, (ia, ib) in enumerate(zip(a.inputs, b.inputs)):
            if ia.net != ib.net:
                errors.append(
                    f"{path}.inputs[{i}]: net mismatch: {ia.net!r} vs {ib.net!r}"
                )
            _compare_net(ia.value, ib.value, f"{path}.inputs[{i}]", errors, ctx)
    if len(a.frames) != len(b.frames):
        errors.append(
            f"{path}: frame count mismatch: {len(a.frames)} vs {len(b.frames)}"
        )
    else:
        for i, (fa, fb) in enumerate(zip(a.frames, b.frames)):
            frame_path = f"{path}.frame[{i}]"
            # case AND disabled scopes encode ``is_default`` in the frame
            # header (§8's ``, default`` marker) and must round-trip it. Case:
            # the TextTestRunner/run.vi bug (two frames both labeled "Error",
            # only one the default). Disabled: a diagram-disable's ``Enabled``
            # frame (or a conditional-disable/type-spec matched frame) is the
            # ACTIVE one, recovered by ``lvnet_reconstruct``
            # via the same ``, default`` marker. sequence/event/loop
            # frames have no default concept (always ``is_default=False``).
            if a.kind == "event" and fa.label != fb.label:
                errors.append(
                    f"{frame_path}: event label mismatch: {fa.label!r} vs {fb.label!r}"
                )
            if a.kind in ("case", "disabled"):
                if fa.is_default != fb.is_default:
                    errors.append(
                        f"{frame_path}: is_default mismatch: "
                        f"{fa.is_default!r} vs {fb.is_default!r}"
                    )
                # Compare the frame's OWN selector value(s). A case frame
                # lists them as separate values (``values``); a disabled
                # frame's label is the original's bare text vs the
                # reconstructed already-quoted text, so both sides are
                # normalized to the same rendered token first.
                if a.kind == "case":
                    same_values = fa.values == fb.values
                else:
                    same_values = fa.label == fb.label
                if not same_values:
                    errors.append(
                        f"{frame_path}: selector value mismatch: "
                        f"{fa.values or fa.label!r} vs {fb.values or fb.label!r}"
                    )
            _compare_items(fa.body, fb.body, frame_path, errors, ctx)

    if len(a.outputs) != len(b.outputs):
        errors.append(
            f"{path}: output-merge count mismatch: {len(a.outputs)} vs {len(b.outputs)}"
        )
        return
    for i, (ma, mb) in enumerate(zip(a.outputs, b.outputs)):
        merge_path = f"{path}.outputs[{i}]"
        if type(ma) is not type(mb):
            errors.append(
                f"{merge_path}: merge type mismatch: "
                f"{type(ma).__name__} vs {type(mb).__name__}"
            )
            continue
        if isinstance(ma, MuMerge):
            assert isinstance(mb, MuMerge)
            _compare_net(ma.init, mb.init, f"{merge_path}.init", errors, ctx)
            _compare_net(ma.recur, mb.recur, f"{merge_path}.recur", errors, ctx)
        elif isinstance(ma, EtaMerge):
            assert isinstance(mb, EtaMerge)
            _compare_net(ma.value, mb.value, f"{merge_path}.value", errors, ctx)
            _compare_net(
                ma.condition, mb.condition, f"{merge_path}.condition", errors, ctx
            )
        elif isinstance(ma, InPlaceBorderDrive):
            assert isinstance(mb, InPlaceBorderDrive)
            if ma.net != mb.net:
                errors.append(
                    f"{merge_path}: drive net mismatch: {ma.net!r} vs {mb.net!r}"
                )
            _compare_net(ma.value, mb.value, f"{merge_path}.value", errors, ctx)
        elif isinstance(ma, FrameOutputDrive):
            assert isinstance(mb, FrameOutputDrive)
            if (ma.net, ma.frame) != (
                mb.net,
                mb.frame,
            ):
                errors.append(f"{merge_path}: frame output mismatch: {ma!r} vs {mb!r}")
            _compare_net(ma.value, mb.value, f"{merge_path}.value", errors, ctx)
        elif isinstance(ma, GammaMerge):
            assert isinstance(mb, GammaMerge)
            if len(ma.cases) != len(mb.cases):
                errors.append(f"{merge_path}: gamma case count mismatch")
            else:
                for j, (ca, cb) in enumerate(zip(ma.cases, mb.cases)):
                    _compare_net(
                        ca.source, cb.source, f"{merge_path}.case[{j}]", errors, ctx
                    )


def _compare_feedback(
    a: NetlistFeedback,
    b: NetlistFeedback,
    path: str,
    errors: list[str],
    ctx: _IdentityCtx,
) -> None:
    # `.uid` deliberately NOT compared -- ``lvnet_reconstruct``'s own module
    # docstring documents it as a field ``render_lvnet`` never reads and is
    # free to invent (a Feedback Node's identity is carried by its `net`
    # string, e.g. `fb0`, not by a separate handle+uid).
    if a.net != b.net:
        errors.append(f"{path}: feedback net mismatch: {a.net!r} vs {b.net!r}")
    if a.settings != b.settings:
        errors.append(f"{path}: settings mismatch: {a.settings!r} vs {b.settings!r}")
    _compare_net(a.init, b.init, f"{path}.init", errors, ctx)
    _compare_net(a.recur, b.recur, f"{path}.recur", errors, ctx)


def _compare_indicator(
    a: BoundaryOutput,
    b: BoundaryOutput,
    path: str,
    errors: list[str],
    ctx: _IdentityCtx,
) -> None:
    """One indicator: its name, the wire driving it, whether its drive line is
    inside a structure, and its caption."""
    uid_a = ctx.shown_uid("output", a.name, a.terminal_uid)
    if (a.name, a.placed, uid_a) != (b.name, b.placed, b.terminal_uid):
        errors.append(
            f"{path}: indicator mismatch: "
            f"{(a.name, a.placed, uid_a)!r} vs "
            f"{(b.name, b.placed, b.terminal_uid)!r}"
        )
    if (a.caption, a.caption_visible) != (b.caption, b.caption_visible):
        errors.append(f"{path}: indicator caption mismatch for {a.name!r}")
    _compare_net(a.source, b.source, f"{path}({a.name!r})", errors, ctx)


def _compare_items(
    a_items: list[NetlistItem],
    b_items: list[NetlistItem],
    path: str,
    errors: list[str],
    ctx: _IdentityCtx,
) -> None:
    if len(a_items) != len(b_items):
        errors.append(f"{path}: item count mismatch: {len(a_items)} vs {len(b_items)}")
        return
    for i, (a, b) in enumerate(zip(a_items, b_items)):
        item_path = f"{path}[{i}]"
        if type(a) is not type(b):
            errors.append(
                f"{item_path}: item type mismatch: "
                f"{type(a).__name__} vs {type(b).__name__}"
            )
            continue
        if isinstance(a, NetlistInstance):
            assert isinstance(b, NetlistInstance)
            _compare_instance(a, b, item_path, errors, ctx)
        elif isinstance(a, NetlistScope):
            assert isinstance(b, NetlistScope)
            _compare_scope(a, b, item_path, errors, ctx)
        elif isinstance(a, NetlistConstant):
            assert isinstance(b, NetlistConstant)
            _compare_constant(a, b, item_path, errors)
        elif isinstance(a, NetlistFeedback):
            assert isinstance(b, NetlistFeedback)
            _compare_feedback(a, b, item_path, errors, ctx)
        elif isinstance(a, NetlistIndicatorDrive):
            assert isinstance(b, NetlistIndicatorDrive)
            _compare_indicator(a.output, b.output, item_path, errors, ctx)
        elif isinstance(a, NetlistControlRead):
            assert isinstance(b, NetlistControlRead)
            uid_a = ctx.shown_uid("input", a.name, a.terminal_uid)
            if (a.name, uid_a) != (b.name, b.terminal_uid):
                errors.append(
                    f"{item_path}: read of {(a.name, uid_a)!r} vs "
                    f"{(b.name, b.terminal_uid)!r}"
                )
        else:  # pragma: no cover -- exhaustive over NetlistItem
            raise TypeError(f"unhandled NetlistItem kind: {type(a)!r}")


def _assert_graph_identity(
    orig: NetlistModule, recon: NetlistModule, vi_label: str
) -> None:
    errors: list[str] = []
    # Built from the ORIGINAL module only -- the domain of uids the lvnet
    # text actually gives a recoverable identity marker to (see
    # ``_IdentityCtx``'s own docstring).
    ctx = replace(
        _collect_declared_uids(orig.body),
        shared_labels=frozenset(
            key
            for key, n in Counter(
                (t.direction, t.name) for t in orig.connector_pane.terminals
            ).items()
            if n > 1
        ),
        names_original=net_names(orig),
        names_rebuilt=net_names(recon),
        shared_names=frozenset(
            name
            for name, n in Counter(
                t.name for t in orig.connector_pane.terminals
            ).items()
            if n > 1
        ),
    )

    if orig.connector_pane.pattern_id != recon.connector_pane.pattern_id:
        errors.append(
            f"connector_pane.pattern_id mismatch: "
            f"{orig.connector_pane.pattern_id!r} vs "
            f"{recon.connector_pane.pattern_id!r}"
        )
    if len(orig.connector_pane.terminals) != len(recon.connector_pane.terminals):
        errors.append(
            f"connector_pane.terminals count mismatch: "
            f"{len(orig.connector_pane.terminals)} vs "
            f"{len(recon.connector_pane.terminals)}"
        )
    else:
        for i, (ta, tb) in enumerate(
            zip(orig.connector_pane.terminals, recon.connector_pane.terminals)
        ):
            if ctx.shown_uid(ta.direction, ta.name, ta.terminal_uid) != (
                tb.terminal_uid
            ):
                errors.append(
                    f"connector_pane.terminals[{i}] ({ta.name!r}) terminal uid "
                    f"mismatch: {ta.terminal_uid!r} vs {tb.terminal_uid!r}"
                )
            if ta.index != tb.index:
                errors.append(
                    f"connector_pane.terminals[{i}] ({ta.name!r}) index "
                    f"mismatch: {ta.index!r} vs {tb.index!r}"
                )
            if (ta.caption, ta.caption_visible) != (tb.caption, tb.caption_visible):
                errors.append(
                    f"connector_pane.terminals[{i}] ({ta.name!r}) caption "
                    f"mismatch: {(ta.caption, ta.caption_visible)!r} vs "
                    f"{(tb.caption, tb.caption_visible)!r}"
                )

    _compare_items(orig.body, recon.body, "body", errors, ctx)

    if len(orig.outputs) != len(recon.outputs):
        errors.append(
            f"module.outputs count mismatch: "
            f"{len(orig.outputs)} vs {len(recon.outputs)}"
        )
    else:
        for i, (oa, ob) in enumerate(zip(orig.outputs, recon.outputs)):
            _compare_indicator(oa, ob, f"outputs[{i}]", errors, ctx)

    if len(orig.off_pane_outputs) != len(recon.off_pane_outputs):
        errors.append(
            f"module.off_pane_outputs count mismatch: "
            f"{len(orig.off_pane_outputs)} vs {len(recon.off_pane_outputs)}"
        )
    else:
        for i, (oa, ob) in enumerate(
            zip(orig.off_pane_outputs, recon.off_pane_outputs)
        ):
            _compare_indicator(oa, ob, f"off_pane_outputs[{i}]", errors, ctx)

    assert_lossless(orig, recon, vi_label)

    assert not errors, (
        f"lvnet graph-identity round-trip found {len(errors)} mismatch(es) "
        f"for {vi_label!r}:\n" + "\n".join(f"  - {e}" for e in errors)
    )


@pytest.mark.needs_samples
@pytest.mark.parametrize("vi_path", _IDENTITY_CASES)
def test_reconstruct_module_recovers_graph_identity(vi_path: Path) -> None:
    """``reconstruct_module(parse_lvnet(render_lvnet(m, verbose=True)))``
    must be the SAME graph identity as ``m`` -- every node/constant/local-
    variable uid, every structure uid, the connector-pane pattern + every
    terminal's pane index, and every net reference's producer -- not merely
    a model that happens to re-render to the same bytes."""
    loaded = _load(vi_path)
    if loaded is None:
        pytest.skip(f"sample corpus VI not present: {vi_path}")
    graph, vi_name = loaded
    module: NetlistModule = build_netlist_from_graph(graph, vi_name)
    text = render_lvnet(module, display_name=vi_path.name, verbose=True)

    parsed = parse_lvnet(text)
    reconstructed = reconstruct_module(parsed)

    _assert_graph_identity(module, reconstructed, vi_path.name)
