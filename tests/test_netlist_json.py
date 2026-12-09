"""`netlist_to_dict` — the canonical STRUCTURED (JSON) projection of the netlist
IR, the shared shape every `format="json"` surface returns.

Hand-built IR so the serializer is pinned independently of graph construction:
the instance/scope union must stay `kind`-tagged and scopes must nest their
frames' bodies recursively (the parts `dataclasses.asdict` would get wrong).
"""

from __future__ import annotations

from lvkit.graph.border_kind import BorderKind
from lvkit.graph.interface_order import WiringRequirement
from lvkit.graph.netlist import (
    BoundaryOutput,
    CaseMatch,
    ConnectorPane,
    ConnectorPaneTerminal,
    DefaultValue,
    DependencyKind,
    EtaMerge,
    GammaCase,
    GammaMerge,
    MuMerge,
    NetlistBoundaryInput,
    NetlistComponent,
    NetlistDependency,
    NetlistFeedback,
    NetlistFrame,
    NetlistInstance,
    NetlistModule,
    NetlistOutput,
    NetlistPropertyAccess,
    NetlistScope,
    NetlistTerminalBinding,
    netlist_to_dict,
)
from lvkit.graph.netlist_models import (
    AccessMode,
    CompoundMode,
    ControlRef,
    FeedbackSettings,
    FunctionSettings,
    NetlistInstanceKind,
    NodeTerminal,
    ScopeKind,
    ScopeTerminal,
    ScopeTerminalSide,
    StructureTerminal,
)
from lvkit.graph.op_walk import ComponentPort
from lvkit.models import (
    ClusterField,
    EnumValue,
    LVType,
    LVTypeKind,
    TerminalDirection,
    TunnelMode,
)

_I32 = LVType(kind=LVTypeKind.PRIMITIVE, underlying_type="NumInt32")
_DBL = LVType(kind=LVTypeKind.PRIMITIVE, underlying_type="NumFloat64")
_ERROR = LVType(kind=LVTypeKind.PRIMITIVE, underlying_type="Error")


def _control(name):
    return ControlRef(name=name, terminal_uid=None)


def _ref(node_uid, terminal):
    """A terminal of the node ``node_uid``; an unnamed one (its text is its index)
    carries that index."""
    index = int(terminal) if terminal.isdigit() else None
    return NodeTerminal(
        node_uid=node_uid, name=None if index is not None else terminal, index=index
    )


def _out(node_uid, terminal):
    """A ``NetlistOutput`` for ``_ref(...)`` -- these hand-built fixtures don't
    exercise the ``type`` field, so a placeholder is fine."""
    return NetlistOutput(net=_ref(node_uid, terminal))


def _producer(uid, name, occurrence=None):
    """An instance a reference points at, so the module names it."""
    return NetlistInstance(
        uid=uid, name=name, occurrence=occurrence, inputs=[], outputs=[]
    )


def test_instance_and_scope_are_kind_tagged_and_nested():
    inner = NetlistInstance(
        uid="7",
        name="Increment",
        occurrence=None,
        inputs=[NetlistTerminalBinding(name="x", net=_control("n"))],
        outputs=[_out("7", "out")],
    )
    scope = NetlistScope(
        uid="3",
        kind=ScopeKind.CASE,
        terminals=[
            ScopeTerminal(
                net=StructureTerminal("3", BorderKind.SELECTOR, None),
                direction=ScopeTerminalSide.IN,
                source=_ref("Sel", "sel"),
            )
        ],
        frames=[
            NetlistFrame(
                matches=(CaseMatch(True),),
                is_default=False,
                body=[inner],
                passthrough=False,
            ),
            NetlistFrame(
                is_default=True,
                body=[],
                passthrough=True,
            ),
        ],
    )
    module = NetlistModule(
        vi_name="m.vi",
        inputs=[
            NetlistBoundaryInput(name="x", lv_type=_I32),
            NetlistBoundaryInput(name="err in", lv_type=_ERROR),
        ],
        outputs=[
            BoundaryOutput(
                name="y",
                lv_type=_DBL,
                source=_ref("7", "out"),
            )
        ],
        body=[inner, scope, _producer("Sel", "Sel")],
        components=[
            NetlistComponent(
                name="Increment",
                inputs=[ComponentPort(name="x", lv_type=_I32)],
                outputs=[ComponentPort(name="out", lv_type=_I32)],
            )
        ],
    )

    d = netlist_to_dict(module)

    assert d["vi"] == "m.vi"
    assert d["inputs"] == [
        {
            "name": "x",
            "type": {"kind": "I32"},
            "caption": None,
            "caption_visible": False,
            "terminal_uid": None,
        },
        {
            "name": "err in",
            "type": {"kind": "Error"},
            "caption": None,
            "caption_visible": False,
            "terminal_uid": None,
        },
    ]
    assert d["outputs"] == [
        {
            "name": "y",
            "type": {"kind": "DBL"},
            "source": {
                "node": "7",
                "name": "Increment",
                "terminal": "out",
                "index": None,
            },
            "caption": None,
            "caption_visible": False,
            "placed": False,
            "terminal_uid": None,
            "front_panel_uid": None,
        }
    ]
    assert d["components"][0]["name"] == "Increment"
    assert d["components"][0]["inputs"] == [
        {"name": "x", "type": {"kind": "I32"}, "recorded": True}
    ]

    # A node's `kind` is its kind, a structure's the structure kind.
    assert [item["kind"] for item in d["body"]] == [
        "function",
        "case-structure",
        "function",
    ]

    inst = d["body"][0]
    assert inst["name"] == "Increment"
    assert inst["inputs"][0]["name"] == "x"
    assert inst["inputs"][0]["net"] == {
        "control": "n",
        "terminal_uid": None,
        "front_panel_uid": None,
    }
    assert inst["outputs"][0]["net"]["terminal"] == "out"
    # An instance with no settings has none.
    assert inst["settings"] is None

    sc = d["body"][1]
    assert [(t["net"]["kind"], t["direction"]) for t in sc["terminals"]] == [
        ("selector", "in")
    ]
    assert sc["terminals"][0]["net"] == {
        "structure": "3",
        "structure_kind": "case-structure",
        "kind": "selector",
    }
    assert sc["terminals"][0]["source"]["terminal"] == "sel"
    # Frames nest their body recursively, each item tagged by its kind.
    assert sc["frames"][0]["matches"] == [True]
    assert sc["frames"][0]["body"][0]["kind"] == "function"
    assert sc["frames"][1] == {"body": [], "is_default": True, "matches": []}


def test_feedback_item_is_kind_tagged_with_shift_register_shape():
    """A Feedback Node body item is tagged ``kind="feedback-node"`` and carries the
    delay, its initial value (a source that may be a type default) and its recurring
    value (a source or null)."""
    fb = NetlistFeedback(
        uid="3719",
        init=DefaultValue(value="0.0", lv_type=_DBL),
        recur=_ref("now", "0"),
        settings=FeedbackSettings(delay=1),
    )
    module = NetlistModule(
        vi_name="m.vi", inputs=[], outputs=[], body=[fb, _producer("now", "now")]
    )

    d = netlist_to_dict(module)
    assert [item["kind"] for item in d["body"]] == ["feedback-node", "function"]
    item = d["body"][0]
    assert item["uid"] == "3719"
    assert item["settings"] == {"delay": 1}
    # The initial value is a type-default source (never a fabricated wire).
    assert item["init"] == {"kind": "value", "type": {"kind": "DBL"}, "value": 0.0}
    assert item["recur"] == {
        "node": "now",
        "name": "now",
        "terminal": None,
        "index": 0,
    }

    # A never-written Feedback Node's recurring value serializes as null, not omitted.
    fb2 = NetlistFeedback(
        uid="9",
        init=_control("seed"),
        recur=None,
        settings=FeedbackSettings(delay=None),
    )
    d2 = netlist_to_dict(
        NetlistModule(vi_name="m.vi", inputs=[], outputs=[], body=[fb2])
    )
    assert d2["body"][0]["recur"] is None
    assert d2["body"][0]["settings"] == {}


def test_case_scope_outputs_carries_output_tunnel_shape():
    """A case scope's ``outputs`` -- one per case output tunnel -- carries the
    full net name, a "tunnel" kind tag, the selector NetRef, and one
    {frame, source} pair per frame. A
    wired frame's ``source`` is a plain NetRef dict (no "kind" key, same as
    every other net reference in this IR); an unwired frame's is a
    discriminated ``{"kind": "default", ...}`` DefaultValue -- the two must
    stay distinguishable without inspecting anything but the dict itself."""
    scope = NetlistScope(
        uid="9",
        kind=ScopeKind.CASE,
        frames=[
            NetlistFrame(
                matches=(CaseMatch(True),),
                is_default=False,
                body=[],
                passthrough=True,
            ),
            NetlistFrame(
                is_default=True,
                body=[],
                passthrough=True,
            ),
        ],
        outputs=[
            GammaMerge(
                net=StructureTerminal("9", BorderKind.CASE_OUTPUT, 0),
                selector=_ref("Sel2", "sel2"),
                cases=[
                    GammaCase(
                        source=_ref("Subtract", "difference"),
                        position=0,
                    ),
                    GammaCase(
                        source=DefaultValue(value="0", lv_type=_I32),
                        position=1,
                    ),
                ],
            )
        ],
    )
    module = NetlistModule(
        vi_name="g.vi",
        inputs=[],
        outputs=[],
        body=[scope, _producer("Sel2", "Sel2"), _producer("Subtract", "Subtract")],
    )

    d = netlist_to_dict(module)
    sc = d["body"][0]
    assert sc["kind"] == "case-structure"
    assert len(sc["outputs"]) == 1

    tunnel = sc["outputs"][0]
    assert tunnel["kind"] == "tunnel"
    assert tunnel["net"] == {
        "structure": "9",
        "structure_kind": "case-structure",
        "kind": "tunnel",
        "direction": "out",
        "ordinal": 0,
    }
    assert tunnel["selector"]["terminal"] == "sel2"
    assert len(tunnel["cases"]) == 2

    wired = tunnel["cases"][0]
    assert wired["position"] == 0
    assert wired["source"]["terminal"] == "difference"
    assert "kind" not in wired["source"]

    unwired = tunnel["cases"][1]
    assert unwired["position"] == 1
    assert unwired["source"] == {"kind": "value", "type": {"kind": "I32"}, "value": 0}


def test_loop_scope_outputs_carries_shift_register_and_tunnel_shape():
    """A loop scope's ``outputs`` carries one ``{"kind": "shift_register",
    ...}`` entry per shift register and one ``{"kind": "tunnel", ...}`` entry
    per output tunnel -- a Conditional one naming the net wired to its
    condition terminal."""
    scope = NetlistScope(
        uid="12",
        kind=ScopeKind.FOR,
        terminals=[
            ScopeTerminal(
                net=StructureTerminal("12", BorderKind.SHIFT_REGISTER, 0),
                direction=ScopeTerminalSide.IN,
                source=DefaultValue(value="0", lv_type=_I32),
            ),
            ScopeTerminal(
                net=StructureTerminal("12", BorderKind.SHIFT_REGISTER, 1),
                direction=ScopeTerminalSide.IN,
                source=_ref("Seed", "seed_net"),
            ),
            ScopeTerminal(
                net=StructureTerminal("12", BorderKind.LOOP_OUTPUT, 0),
                direction=ScopeTerminalSide.OUT,
                mode=TunnelMode.INDEXING,
            ),
            ScopeTerminal(
                net=StructureTerminal("12", BorderKind.LOOP_OUTPUT, 1),
                direction=ScopeTerminalSide.OUT,
                mode=TunnelMode.LAST_VALUE,
                conditional=True,
            ),
        ],
        frames=[NetlistFrame(is_default=False, body=[])],
        outputs=[
            MuMerge(
                net=StructureTerminal("12", BorderKind.SHIFT_REGISTER, 0),
                recur=_ref("Increment", "result"),
            ),
            MuMerge(
                net=StructureTerminal("12", BorderKind.SHIFT_REGISTER, 1),
                recur=None,
            ),
            EtaMerge(
                net=StructureTerminal("12", BorderKind.LOOP_OUTPUT, 0),
                value=_ref("Accumulate", "result"),
            ),
            EtaMerge(
                net=StructureTerminal("12", BorderKind.LOOP_OUTPUT, 1),
                value=_ref("Accumulate", "result"),
                condition=_ref("Not", "not_x"),
            ),
        ],
    )
    module = NetlistModule(
        vi_name="l.vi",
        inputs=[],
        outputs=[],
        body=[scope]
        + [_producer(n, n) for n in ("Increment", "Seed", "Accumulate", "Not")],
    )

    d = netlist_to_dict(module)
    sc = d["body"][0]
    assert sc["kind"] == "for-loop"
    assert [o["kind"] for o in sc["outputs"]] == [
        "shift-register",
        "shift-register",
        "tunnel",
        "tunnel",
    ]

    sr0 = sc["outputs"][0]
    assert (sr0["net"]["kind"], sr0["net"]["direction"], sr0["net"]["ordinal"]) == (
        "shift-register",
        "in",
        0,
    )
    assert sr0["recur"]["terminal"] == "result"
    assert "kind" not in sr0["recur"]

    initial = {
        (t["net"]["kind"], t["net"]["ordinal"]): t["source"]
        for t in sc["terminals"]
        if "source" in t
    }
    assert initial[("shift-register", 0)] == {
        "kind": "value",
        "type": {"kind": "I32"},
        "value": 0,
    }
    assert initial[("shift-register", 1)]["terminal"] == "seed_net"
    assert "kind" not in initial[("shift-register", 1)]
    # A shift register genuinely never written to has a null recurring value -- not
    # an unresolved placeholder.
    assert sc["outputs"][1]["recur"] is None

    out0 = sc["outputs"][2]
    assert (out0["net"]["kind"], out0["net"]["direction"], out0["net"]["ordinal"]) == (
        "tunnel",
        "out",
        0,
    )
    outputs = {
        t["net"]["ordinal"]: t for t in sc["terminals"] if t["net"]["kind"] == "tunnel"
    }
    # Indexing is the word ``indexing``; Last Value is indexing disabled, no mode.
    assert outputs[0]["mode"] == "indexing"
    assert "conditional" not in outputs[0]
    assert "mode" not in outputs[1]
    assert outputs[1]["conditional"] is True
    assert "condition" not in out0
    assert out0["value"]["terminal"] == "result"

def test_instance_carries_cpdarith_operation():
    """Audit finding: a Compound Arithmetic (``cpdArith``) instance's mode
    (add/multiply/and/or/xor) must be readable straight off the JSON
    instance dict -- a program can't tell an AND from an OR from the
    display ``name`` alone (both render "Compound Arithmetic")."""
    inst = NetlistInstance(
        uid="12",
        name="Compound Arithmetic",
        occurrence=1,
        inputs=[
            NetlistTerminalBinding(
                name="1", net=_ref("Not Equal?", "result")
            ),
            NetlistTerminalBinding(
                name="2", net=_ref("Not Equal?", "result")
            ),
        ],
        outputs=[_out("12", "0")],
        settings=FunctionSettings(mode=CompoundMode.AND),
    )
    module = NetlistModule(
        vi_name="c.vi",
        inputs=[],
        outputs=[],
        body=[inst, _producer("Not Equal?", "Not Equal?")],
    )

    d = netlist_to_dict(module)
    body_inst = d["body"][0]
    assert body_inst["kind"] == "function"
    assert body_inst["name"] == "Compound Arithmetic"
    assert body_inst["settings"] == {"kind": "function", "mode": "and"}
    # The operator annotation must not perturb the net identity fields.
    assert body_inst["occurrence"] == 1
    assert body_inst["outputs"][0]["net"]["node"] == "12"


def test_input_binding_carries_inverted_flag():
    """Audit finding: an INPUT terminal's "Not" bubble
    (``NetlistTerminalBinding.inverted``, mirroring ``Terminal.inverted``) must be
    readable straight off the JSON binding -- a program can't tell
    ``x AND NOT y`` from ``x AND y`` by parsing rendered text. The inverted
    binding's own net identity (``bare``/``occurrence``) is UNCHANGED --
    ``inverted`` is an annotation on the binding, never on the net."""
    inst = NetlistInstance(
        uid="12",
        name="Compound Arithmetic",
        occurrence=2,
        inputs=[
            NetlistTerminalBinding(
                name="1",
                net=_ref("Less?", "result"),
            ),
            NetlistTerminalBinding(
                name="2",
                net=_ref("20", "equal"),
                inverted=True,
            ),
        ],
        outputs=[_out("12", "0")],
        settings=FunctionSettings(mode=CompoundMode.AND),
    )
    module = NetlistModule(
        vi_name="c.vi",
        inputs=[],
        outputs=[],
        body=[inst, _producer("20", "Equal?", 2), _producer("Less?", "Less?")],
    )

    d = netlist_to_dict(module)
    inputs = d["body"][0]["inputs"]
    assert inputs[0]["name"] == "1"
    assert inputs[0]["inverted"] is False
    assert inputs[1]["name"] == "2"
    assert inputs[1]["inverted"] is True
    # Net identity is untouched by the flag.
    assert inputs[1]["net"] == {
        "node": "20",
        "name": "Equal?",
        "terminal": "equal",
        "index": None,
    }


def test_property_node_instance_carries_structured_properties_and_object():
    """Audit finding: a Property Node used to be a black box in the JSON IR --
    which properties it accesses, and whether each is a read or a write, was
    completely lost (every value terminal rendered as a bare numeric index). The
    instance dict must now carry a structured ``properties`` list (name +
    direction + the net read from/written to) and the target object CLASS
    under ``object`` -- a program reads which properties without parsing
    text. Mirrors a real corpus Property Node with one write property
    (``Disabled``) and one read property (``Enabled``, e.g. a downstream
    query), targeting a "Bool" control -- shaped like the JKI-VI-Tester
    "Graphical Test Runner - Main UI" VI's own Property Nodes (see
    test_netlist.py's real-VI coverage)."""
    inst = NetlistInstance(
        uid="99",
        name="Property Node",
        occurrence=1,
        inputs=[
            NetlistTerminalBinding(
                name="0",
                net=_ref("Bundle/Unbundle By Name", "ref"),
            ),
            NetlistTerminalBinding(
                name="Disabled", net=_control("True")
            ),
        ],
        outputs=[
            _out("99", "1"),
            _out("99", "Enabled"),
        ],
        kind=NetlistInstanceKind.PROPERTY_NODE,
        object_name="Bool",
        properties=[
            NetlistPropertyAccess(
                direction=AccessMode.WRITE,
                net=_control("True"),
                segments=("Disabled",),
            ),
            NetlistPropertyAccess(
                direction=AccessMode.READ,
                net=_ref("99", "Enabled"),
                segments=("Enabled",),
            ),
        ],
    )
    module = NetlistModule(
        vi_name="p.vi",
        inputs=[],
        outputs=[],
        body=[inst, _producer("Bundle/Unbundle By Name", "Bundle/Unbundle By Name")],
    )

    d = netlist_to_dict(module)
    body_inst = d["body"][0]
    assert body_inst["object_name"] == "Bool"
    assert body_inst["properties"] == [
        {
            "direction": "write",
            "net": {
                "control": "True",
                "terminal_uid": None,
                "front_panel_uid": None,
            },
            "index": 0,
            "segments": ["Disabled"],
            "codes": [],
            "class_type": None,
        },
        {
            "direction": "read",
            "net": {
                "node": "99",
                "name": "Property Node",
                "terminal": "Enabled",
                "index": None,
            },
            "index": 0,
            "segments": ["Enabled"],
            "codes": [],
            "class_type": None,
        },
    ]


def test_property_node_write_property_with_unwired_value_serializes_null_net():
    """A write property whose value terminal is genuinely unwired has no
    source net -- ``net`` must serialize as ``null``, never a fabricated
    reference (mirrors ``BoundaryOutput.source``'s None convention)."""
    inst = NetlistInstance(
        uid="100",
        name="Property Node",
        occurrence=None,
        inputs=[],
        outputs=[],
        kind=NetlistInstanceKind.PROPERTY_NODE,
        object_name="Bool",
        properties=[
            NetlistPropertyAccess(
                direction=AccessMode.WRITE, net=None, segments=("Disabled",)
            ),
        ],
    )
    module = NetlistModule(vi_name="p.vi", inputs=[], outputs=[], body=[inst])

    d = netlist_to_dict(module)
    assert d["body"][0]["properties"] == [
        {
            "direction": "write",
            "net": None,
            "index": 0,
            "segments": ["Disabled"],
            "codes": [],
            "class_type": None,
        },
    ]


def test_non_property_instance_has_no_object_and_empty_properties():
    """An ordinary instance (not a Property Node) writes no ``object_name`` and no
    ``properties``."""
    inst = NetlistInstance(
        uid="1",
        name="Not Equal?",
        occurrence=None,
        inputs=[NetlistTerminalBinding(name="x", net=_control("n"))],
        outputs=[_out("1", "result")],
    )
    module = NetlistModule(vi_name="p.vi", inputs=[], outputs=[], body=[inst])

    d = netlist_to_dict(module)
    body_inst = d["body"][0]
    assert "object_name" not in body_inst
    assert "properties" not in body_inst


def test_invoke_node_instance_carries_method_and_object():
    """Audit finding mirror for Invoke Node: the JSON instance dict must
    carry the invoked method -- the entire meaning of the node -- under
    ``method``, and the target object CLASS under ``object`` (the SAME key
    the Property Node work already added -- a program tells the two apart by
    whether ``method`` is null), so a program reads which method is called
    without parsing text. Mirrors uid 6753 of the real JKI-VI-Tester
    "Graphical Test Runner - Main UI" VI (Invoke Node#1, "Point To Row
    Column" on a "Tree (strict)" reference -- see test_netlist.py's real-VI
    coverage). Parameter terminals are never named (unrecoverable from the VI
    file) and stay numeric."""
    inst = NetlistInstance(
        uid="6753",
        name="Invoke Node",
        occurrence=1,
        inputs=[
            NetlistTerminalBinding(
                name="0",
                net=_ref("30", "3"),
            ),
            NetlistTerminalBinding(
                name="6",
                net=_ref("30", "4"),
            ),
        ],
        outputs=[_out("6753", "1")],
        kind=NetlistInstanceKind.INVOKE_NODE,
        object_name="Tree (strict)",
        method_name="Point To Row Column",
    )
    module = NetlistModule(
        vi_name="p.vi",
        inputs=[],
        outputs=[],
        body=[inst, _producer("30", "Event Data Node", 12)],
    )

    d = netlist_to_dict(module)
    body_inst = d["body"][0]
    assert body_inst["method_name"] == "Point To Row Column"
    assert body_inst["object_name"] == "Tree (strict)"
    assert [b["name"] for b in body_inst["inputs"]] == ["0", "6"]
    assert body_inst["outputs"][0]["net"]["node"] == "6753"


def test_invoke_node_without_object_name_has_null_object_but_keeps_method():
    """Faithfulness: when ``object_name`` genuinely isn't resolvable, the
    JSON must keep ``object`` null while ``method`` is still populated --
    never fabricate an object class that wasn't in the file."""
    inst = NetlistInstance(
        uid="1",
        name="Invoke Node",
        occurrence=None,
        inputs=[],
        outputs=[],
        kind=NetlistInstanceKind.INVOKE_NODE,
        method_name="Some Method",
    )
    module = NetlistModule(vi_name="p.vi", inputs=[], outputs=[], body=[inst])

    d = netlist_to_dict(module)
    body_inst = d["body"][0]
    assert body_inst["method_name"] == "Some Method"
    assert body_inst["object_name"] is None


def test_non_invoke_instance_has_no_method():
    """Regression: an ordinary instance (not an Invoke Node) writes no
    ``method_name``."""
    inst = NetlistInstance(
        uid="1",
        name="Not Equal?",
        occurrence=None,
        inputs=[NetlistTerminalBinding(name="x", net=_control("n"))],
        outputs=[_out("1", "result")],
    )
    module = NetlistModule(vi_name="p.vi", inputs=[], outputs=[], body=[inst])

    d = netlist_to_dict(module)
    assert "method_name" not in d["body"][0]


def test_non_case_scope_outputs_is_empty_list():
    """``outputs`` is always present (never omitted) but empty for every
    non-case scope kind -- loops/sequences/disabled/event structures don't
    have gamma merges."""
    scope = NetlistScope(
        uid="2",
        kind=ScopeKind.SEQUENCE,
        frames=[NetlistFrame(index=0, is_default=False, body=[])],
    )
    module = NetlistModule(vi_name="s2.vi", inputs=[], outputs=[], body=[scope])
    d = netlist_to_dict(module)
    assert d["body"][0]["outputs"] == []


def test_scope_without_terminals_serializes_an_empty_list():
    module = NetlistModule(
        vi_name="s.vi",
        inputs=[],
        outputs=[],
        body=[
            NetlistScope(
                uid="1",
                kind=ScopeKind.SEQUENCE,
                frames=[
                    NetlistFrame(
                        index=0,
                        is_default=False,
                        body=[],
                    )
                ],
            )
        ],
    )
    d = netlist_to_dict(module)
    assert d["body"][0]["terminals"] == []


# ============================================================
# verbose ``netlist_to_dict``: ``dependencies`` + structured ``lv_type``
# (Element 6 -- JSON content parity with verbose lvnet)
# ============================================================


def _verbose_fixture_module() -> NetlistModule:
    """One module exercising every verbose-only JSON addition: a NAMED enum
    and a NAMED cluster (whose own field is that enum), reachable from a
    connector-pane terminal, a boundary input/output, a resolved ``subVI``
    dependency's own interface, AND a body instance's wired input/output --
    every ``lv_type`` site ``netlist_to_dict``'s docstring lists."""
    mode_enum = LVType(
        kind=LVTypeKind.ENUM,
        typedef_name="Mode.ctl",
        typedef_path="Mode.ctl",
        values={"Idle": EnumValue(value=0), "Run": EnumValue(value=1)},
    )
    count_i32 = LVType(kind=LVTypeKind.PRIMITIVE, underlying_type="I32")
    config_cluster = LVType(
        kind=LVTypeKind.CLUSTER,
        typedef_name="Config.ctl",
        typedef_path="Config.ctl",
        fields=[
            ClusterField(name="mode", type=mode_enum),
            ClusterField(name="count", type=count_i32),
        ],
    )
    dependency = NetlistDependency(
        kind=DependencyKind.SUBVI,
        qualified="Lib.lvlib:Sub.vi",
        path="./Lib.lvlib/Sub.vi",
        interface=[
            ConnectorPaneTerminal(
                name="in1",
                direction=TerminalDirection.INPUT,
                index=0,
                wiring_requirement=WiringRequirement.REQUIRED,
                default=None,
                lv_type=count_i32,
            ),
            ConnectorPaneTerminal(
                name="out1",
                direction=TerminalDirection.OUTPUT,
                index=1,
                wiring_requirement=WiringRequirement.RECOMMENDED,
                default=None,
                lv_type=mode_enum,
            ),
        ],
    )
    instance = NetlistInstance(
        uid="1",
        name="Sub",
        occurrence=None,
        inputs=[
            NetlistTerminalBinding(
                name="cfg",
                net=ControlRef(name="cfg", terminal_uid=None),
                lv_type=config_cluster,
            )
        ],
        outputs=[
            NetlistOutput(
                net=NodeTerminal(node_uid="1", name="out1", index=1),
                lv_type=mode_enum,
            )
        ],
    )
    return NetlistModule(
        vi_name="m.vi",
        inputs=[
            NetlistBoundaryInput(
                name="cfg", lv_type=config_cluster
            )
        ],
        outputs=[
            BoundaryOutput(
                name="out",
                source=NodeTerminal(node_uid="1", name="out1", index=1),
                lv_type=mode_enum,
            )
        ],
        body=[instance],
        connector_pane=ConnectorPane(
            pattern_id=1,
            terminals=[
                ConnectorPaneTerminal(
                    name="cfg",
                    direction=TerminalDirection.INPUT,
                    index=0,
                    wiring_requirement=WiringRequirement.REQUIRED,
                    default=None,
                    lv_type=config_cluster,
                ),
                ConnectorPaneTerminal(
                    name="out",
                    direction=TerminalDirection.OUTPUT,
                    index=1,
                    wiring_requirement=WiringRequirement.RECOMMENDED,
                    default=None,
                    lv_type=mode_enum,
                ),
            ],
        ),
        dependencies=[dependency],
    )


_MODE = {
    "kind": "Enum",
    "typedef": {"name": "Mode.ctl", "path": "Mode.ctl"},
    "items": [{"name": "Idle", "value": 0}, {"name": "Run", "value": 1}],
}
_CONFIG = {
    "kind": "Cluster",
    "typedef": {"name": "Config.ctl", "path": "Config.ctl"},
    "fields": [
        {"name": "mode", "type": _MODE},
        {"name": "count", "type": {"kind": "I32"}},
    ],
}


def test_verbose_adds_dependencies_manifest_with_interface():
    d = netlist_to_dict(_verbose_fixture_module(), verbose=True)

    (dependency,) = d["dependencies"]
    assert dependency["kind"] == "subvi"
    assert dependency["qualified"] == "Lib.lvlib:Sub.vi"
    assert dependency["path"] == "./Lib.lvlib/Sub.vi"
    assert [
        (t["name"], t["direction"], t["type"]) for t in dependency["interface"]
    ] == [
        ("in1", "input", {"kind": "I32"}),
        ("out1", "output", _MODE),
    ]


def test_types_are_structured_objects_with_enum_ordinals_and_cluster_fields():
    d = netlist_to_dict(_verbose_fixture_module(), verbose=True)

    # Boundary input: the NAMED cluster, fields recursively typed.
    assert d["inputs"][0]["type"] == _CONFIG
    # Boundary output + connector pane: the NAMED enum, ordinals explicit.
    assert d["outputs"][0]["type"] == _MODE
    pane_types = {t["name"]: t["type"] for t in d["connector_pane"]["terminals"]}
    assert pane_types == {"cfg": _CONFIG, "out": _MODE}

    # Body instance: wired input + output ports also carry the structure.
    instance = d["body"][0]
    assert instance["inputs"][0]["type"] == _CONFIG
    assert instance["outputs"][0]["type"] == _MODE


def test_non_verbose_output_omits_the_verbose_only_fields():
    module = _verbose_fixture_module()
    d = netlist_to_dict(module)
    v = netlist_to_dict(module, verbose=True)

    assert "dependencies" not in d
    assert "dependencies" in v
    for t in d["connector_pane"]["terminals"]:
        assert "wiring_rule" not in t
        assert "block_diagram_uid" not in t
    assert d["inputs"][0]["type"] == _CONFIG
    assert d["outputs"][0]["type"] == _MODE
    assert d["connector_pane"]["terminals"][0]["required"] is True


def test_is_json_serializable():
    import json

    module = NetlistModule(vi_name="e.vi", inputs=[], outputs=[], body=[])
    # Must round-trip through json with no custom encoder.
    assert json.loads(json.dumps(netlist_to_dict(module)))["vi"] == "e.vi"
