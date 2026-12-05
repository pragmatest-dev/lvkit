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
    CompoundMode,
    ControlRef,
    FeedbackSettings,
    FunctionSettings,
    NodeTerminal,
    ScopeTerminal,
    StructureTerminal,
)
from lvkit.graph.op_walk import ComponentPort
from lvkit.models import ClusterField, EnumValue, LVType, LVTypeKind, TunnelMode

_I32 = LVType(kind=LVTypeKind.PRIMITIVE, underlying_type="NumInt32")
_DBL = LVType(kind=LVTypeKind.PRIMITIVE, underlying_type="NumFloat64")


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
    return NetlistOutput(net=_ref(node_uid, terminal), type="?")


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
        inputs=[NetlistTerminalBinding(name="x", type="I32", net=_control("n"))],
        outputs=[_out("7", "out")],
    )
    scope = NetlistScope(
        uid="3",
        kind="case",
        terminals=[
            ScopeTerminal(
                net=StructureTerminal("3", BorderKind.SELECTOR, None),
                direction="in",
                source=_ref("Sel", "sel"),
            )
        ],
        frames=[
            NetlistFrame(
                label="True",
                value="1",
                is_default=False,
                body=[inner],
                passthrough=False,
            ),
            NetlistFrame(
                label="Default",
                value="0",
                is_default=True,
                body=[],
                passthrough=True,
            ),
        ],
    )
    module = NetlistModule(
        vi_name="m.vi",
        inputs=[
            NetlistBoundaryInput(name="x", type_descriptor="I32"),
            NetlistBoundaryInput(name="err in", type_descriptor="Error"),
        ],
        outputs=[
            BoundaryOutput(
                name="y",
                type_descriptor="DBL",
                source=_ref("7", "out"),
            )
        ],
        body=[inner, scope, _producer("Sel", "Sel")],
        components=[
            NetlistComponent(
                name="Increment",
                inputs=[ComponentPort(name="x", type="I32")],
                outputs=[ComponentPort(name="out", type="I32")],
            )
        ],
    )

    d = netlist_to_dict(module)

    assert d["vi"] == "m.vi"
    assert d["inputs"] == [
        {"name": "x", "type": "I32", "caption": None, "caption_visible": False},
        # error-cluster type descriptor
        {"name": "err in", "type": "Error", "caption": None, "caption_visible": False},
    ]
    assert d["outputs"] == [
        {
            "name": "y",
            "type": "DBL",
            "source": {
                "node": "Increment",
                "terminal": "out",
                "occurrence": None,
                "bare": "out",
            },
            "caption": None,
            "caption_visible": False,
        }
    ]
    assert d["components"][0]["name"] == "Increment"
    assert d["components"][0]["inputs"] == [{"name": "x", "type": "I32"}]

    # The union is discriminated by `kind`.
    assert [item["kind"] for item in d["body"]] == ["instance", "scope", "instance"]

    inst = d["body"][0]
    assert inst["name"] == "Increment"
    assert inst["inputs"][0]["terminal"] == "x"
    assert inst["inputs"][0]["net"]["bare"] == "n"
    assert inst["outputs"][0]["bare"] == "out"
    # An instance with no settings carries an empty `settings` -- the key is present
    # (stable shape).
    assert inst["settings"] == {
        "primitive-id": None,
        "mode": None,
        "unit-label": None,
        "regular-expression": None,
        "convert-eol": None,
        "read-lines": None,
        "include-lower-limit": None,
        "include-upper-limit": None,
        "label": None,
        "label-visible": None,
        "caption": None,
    }

    sc = d["body"][1]
    assert sc["scope_kind"] == "case"
    assert [(t["net"], t["direction"]) for t in sc["terminals"]] == [
        ("case-structure#3.selector", "in")
    ]
    assert sc["terminals"][0]["source"]["bare"] == "sel"
    # Frames nest their body recursively, also kind-tagged.
    assert sc["frames"][0]["label"] == "True"
    assert sc["frames"][0]["body"][0]["kind"] == "instance"
    assert sc["frames"][1]["is_default"] is True
    assert sc["frames"][1]["passthrough"] is True
    assert sc["frames"][1]["body"] == []


def test_feedback_item_is_kind_tagged_with_shift_register_shape():
    """A Feedback Node body item is discriminated by ``kind="feedback"`` and
    carries the text of a wire from it, the delay, and -- like a shift register -- its
    ``initial_value`` (a merge source that may be a type default) and
    ``next_value`` (a NetRef or null)."""
    fb = NetlistFeedback(
        uid="3719",
        init=DefaultValue(value="0.0", type_descriptor="DBL", lv_type=_DBL),
        recur=_ref("now", "0"),
        settings=FeedbackSettings(delay=1),
    )
    module = NetlistModule(
        vi_name="m.vi", inputs=[], outputs=[], body=[fb, _producer("now", "now")]
    )

    d = netlist_to_dict(module)
    assert [item["kind"] for item in d["body"]] == ["feedback", "instance"]
    item = d["body"][0]
    assert item["uid"] == "3719"
    assert item["net"] == "feedback-node#3719::value"
    assert item["settings"] == {
        "delay": 1,
        "initializer-on": None,
        "label": None, "label-visible": None, "caption": None,
    }
    # The initial value is a type-default merge source (never a fabricated wire).
    assert item["initial_value"] == {
        "kind": "default",
        "type": "DBL",
        "literal": "0.0",
    }
    assert item["next_value"]["bare"] == "now.0"

    # A never-written Feedback Node's next value serializes as null, not omitted.
    fb2 = NetlistFeedback(
        uid="9",
        init=_control("seed"),
        recur=None,
        settings=FeedbackSettings(delay=None),
    )
    d2 = netlist_to_dict(
        NetlistModule(vi_name="m.vi", inputs=[], outputs=[], body=[fb2])
    )
    assert d2["body"][0]["next_value"] is None
    assert d2["body"][0]["settings"] == {
        "delay": None,
        "initializer-on": None,
        "label": None, "label-visible": None, "caption": None,
    }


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
        kind="case",
        frames=[
            NetlistFrame(
                label="True",
                value="1",
                is_default=False,
                body=[],
                passthrough=True,
            ),
            NetlistFrame(
                label="Default",
                value="Default",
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
                        frame_key="True",
                        source=_ref("Subtract", "difference"),
                        position=0,
                    ),
                    GammaCase(
                        frame_key="default",
                        source=DefaultValue(
                            value="0", type_descriptor="I32", lv_type=_I32
                        ),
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
    assert sc["scope_kind"] == "case"
    assert len(sc["outputs"]) == 1

    tunnel = sc["outputs"][0]
    assert tunnel["net"] == "case-structure#9.out0"
    assert tunnel["kind"] == "tunnel"
    assert tunnel["selector"]["bare"] == "sel2"
    assert len(tunnel["cases"]) == 2

    wired = tunnel["cases"][0]
    assert wired["frame"] == "True"
    assert wired["source"]["bare"] == "difference"
    assert "kind" not in wired["source"]

    unwired = tunnel["cases"][1]
    assert unwired["frame"] == "default"
    assert unwired["source"] == {"kind": "default", "type": "I32", "literal": "0"}


def test_loop_scope_outputs_carries_shift_register_and_tunnel_shape():
    """A loop scope's ``outputs`` carries one ``{"kind": "shift_register",
    ...}`` entry per shift register and one ``{"kind": "tunnel", ...}`` entry
    per output tunnel -- a Conditional one naming the net wired to its
    condition terminal."""
    scope = NetlistScope(
        uid="12",
        kind="for",
        terminals=[
            ScopeTerminal(
                net=StructureTerminal("12", BorderKind.SHIFT_REGISTER, 0),
                direction="in",
                source=DefaultValue(value="0", type_descriptor="I32", lv_type=_I32),
            ),
            ScopeTerminal(
                net=StructureTerminal("12", BorderKind.SHIFT_REGISTER, 1),
                direction="in",
                source=_ref("Seed", "seed_net"),
            ),
            ScopeTerminal(
                net=StructureTerminal("12", BorderKind.LOOP_OUTPUT, 0),
                direction="out",
                mode=TunnelMode.INDEXING,
            ),
            ScopeTerminal(
                net=StructureTerminal("12", BorderKind.LOOP_OUTPUT, 1),
                direction="out",
                mode=TunnelMode.LAST_VALUE,
                conditional=True,
            ),
        ],
        frames=[NetlistFrame(label="", value="", is_default=False, body=[])],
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
    assert sc["scope_kind"] == "for"
    assert len(sc["outputs"]) == 4

    sr0 = sc["outputs"][0]
    assert sr0["net"] == "for-loop#12.shift0"
    assert sr0["kind"] == "shift_register"
    assert sr0["next_value"]["bare"] == "result"
    assert "kind" not in sr0["next_value"]

    sr1 = sc["outputs"][1]
    assert sr1["kind"] == "shift_register"
    initial = {t["net"]: t["source"] for t in sc["terminals"]}
    assert initial["for-loop#12.shift0"] == {
        "kind": "default",
        "type": "I32",
        "literal": "0",
    }
    assert initial["for-loop#12.shift1"]["bare"] == "seed_net"
    assert "kind" not in initial["for-loop#12.shift1"]
    # A shift register genuinely never written to has a null next value -- not
    # an unresolved placeholder.
    assert sr1["next_value"] is None

    out0 = sc["outputs"][2]
    assert out0["net"] == "for-loop#12.out0"
    assert out0["kind"] == "tunnel"
    modes = {t["net"]: (t["mode"], t["conditional"]) for t in sc["terminals"]}
    assert modes["for-loop#12.out0"] == ("indexing", False)
    assert modes["for-loop#12.out1"] == ("last_value", True)
    assert out0["condition"] is None
    assert out0["value"]["bare"] == "result"
    assert "kind" not in out0["value"]

    out1 = sc["outputs"][3]
    assert out1["condition"]["bare"] == "not_x"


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
                name="1", type="Boolean", net=_ref("Not Equal?", "result")
            ),
            NetlistTerminalBinding(
                name="2", type="Boolean", net=_ref("Not Equal?", "result")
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
    assert body_inst["kind"] == "instance"
    assert body_inst["name"] == "Compound Arithmetic"
    assert body_inst["settings"] == {
        "primitive-id": None,
        "mode": "and",
        "unit-label": None,
        "regular-expression": None,
        "convert-eol": None,
        "read-lines": None,
        "include-lower-limit": None,
        "include-upper-limit": None,
        "label": None, "label-visible": None, "caption": None,
    }
    # The operator annotation must not perturb the net identity fields.
    assert body_inst["occurrence"] == 1
    assert body_inst["outputs"][0]["bare"] == "Compound Arithmetic#1.0"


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
                type="Boolean",
                net=_ref("Less?", "result"),
            ),
            NetlistTerminalBinding(
                name="2",
                type="Boolean",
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
    assert inputs[0]["terminal"] == "1"
    assert inputs[0]["inverted"] is False
    assert inputs[1]["terminal"] == "2"
    assert inputs[1]["inverted"] is True
    # Net identity is untouched by the flag.
    assert inputs[1]["net"] == {
        "node": "Equal?",
        "terminal": "equal",
        "occurrence": 2,
        "bare": "equal",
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
                type="refnum",
                net=_ref("Bundle/Unbundle By Name", "ref"),
            ),
            NetlistTerminalBinding(
                name="Disabled", type="Boolean", net=_control("True")
            ),
        ],
        outputs=[
            _out("99", "1"),
            _out("99", "Enabled"),
        ],
        object_name="Bool",
        properties=[
            NetlistPropertyAccess(
                name="Disabled",
                direction="write",
                net=_control("True"),
            ),
            NetlistPropertyAccess(
                name="Enabled",
                direction="read",
                net=_ref("99", "Enabled"),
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
    assert body_inst["object"] == "Bool"
    assert body_inst["properties"] == [
        {
            "name": "Disabled",
            "direction": "write",
            "net": {
                "node": None,
                "terminal": "True",
                "occurrence": None,
                "bare": "True",
            },
        },
        {
            "name": "Enabled",
            "direction": "read",
            "net": {
                "node": "Property Node",
                "terminal": "Enabled",
                "occurrence": 1,
                "bare": "Enabled",
            },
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
        object_name="Bool",
        properties=[
            NetlistPropertyAccess(name="Disabled", direction="write", net=None),
        ],
    )
    module = NetlistModule(vi_name="p.vi", inputs=[], outputs=[], body=[inst])

    d = netlist_to_dict(module)
    assert d["body"][0]["properties"] == [
        {"name": "Disabled", "direction": "write", "net": None},
    ]


def test_non_property_instance_has_no_object_and_empty_properties():
    """Regression: an ordinary instance (not a Property Node) must serialize
    exactly as before -- ``object`` is ``None``, ``properties`` is empty."""
    inst = NetlistInstance(
        uid="1",
        name="Not Equal?",
        occurrence=None,
        inputs=[NetlistTerminalBinding(name="x", type="I32", net=_control("n"))],
        outputs=[_out("1", "result")],
    )
    module = NetlistModule(vi_name="p.vi", inputs=[], outputs=[], body=[inst])

    d = netlist_to_dict(module)
    body_inst = d["body"][0]
    assert body_inst["object"] is None
    assert body_inst["properties"] == []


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
                type="refnum",
                net=_ref("30", "3"),
            ),
            NetlistTerminalBinding(
                name="6",
                type="refnum",
                net=_ref("30", "4"),
            ),
        ],
        outputs=[_out("6753", "1")],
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
    assert body_inst["method"] == "Point To Row Column"
    assert body_inst["object"] == "Tree (strict)"
    assert [b["terminal"] for b in body_inst["inputs"]] == ["0", "6"]
    assert body_inst["outputs"][0]["bare"] == "Invoke Node#1.1"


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
        method_name="Some Method",
    )
    module = NetlistModule(vi_name="p.vi", inputs=[], outputs=[], body=[inst])

    d = netlist_to_dict(module)
    body_inst = d["body"][0]
    assert body_inst["method"] == "Some Method"
    assert body_inst["object"] is None


def test_non_invoke_instance_has_no_method():
    """Regression: an ordinary instance (not an Invoke Node) must serialize
    exactly as before plus the new key -- ``method`` is ``None``."""
    inst = NetlistInstance(
        uid="1",
        name="Not Equal?",
        occurrence=None,
        inputs=[NetlistTerminalBinding(name="x", type="I32", net=_control("n"))],
        outputs=[_out("1", "result")],
    )
    module = NetlistModule(vi_name="p.vi", inputs=[], outputs=[], body=[inst])

    d = netlist_to_dict(module)
    assert d["body"][0]["method"] is None


def test_non_case_scope_outputs_is_empty_list():
    """``outputs`` is always present (never omitted) but empty for every
    non-case scope kind -- loops/sequences/disabled/event structures don't
    have gamma merges."""
    scope = NetlistScope(
        uid="2",
        kind="sequence",
        frames=[NetlistFrame(label="0", value="0", is_default=False, body=[])],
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
                kind="sequence",
                frames=[
                    NetlistFrame(
                        label="0",
                        value="0",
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
                type="I32",
                direction="input",
                index=0,
                wiring_requirement=WiringRequirement.REQUIRED,
                default=None,
                lv_type=count_i32,
            ),
            ConnectorPaneTerminal(
                name="out1",
                type="Mode",
                direction="output",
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
                type="Config",
                net=ControlRef(name="cfg", terminal_uid=None),
                lv_type=config_cluster,
            )
        ],
        outputs=[
            NetlistOutput(
                net=NodeTerminal(node_uid="1", name="out1", index=1),
                type="Mode",
                lv_type=mode_enum,
            )
        ],
    )
    return NetlistModule(
        vi_name="m.vi",
        inputs=[
            NetlistBoundaryInput(
                name="cfg", type_descriptor="Config", lv_type=config_cluster
            )
        ],
        outputs=[
            BoundaryOutput(
                name="out",
                type_descriptor="Mode",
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
                    type="Config",
                    direction="input",
                    index=0,
                    wiring_requirement=WiringRequirement.REQUIRED,
                    default=None,
                    lv_type=config_cluster,
                ),
                ConnectorPaneTerminal(
                    name="out",
                    type="Mode",
                    direction="output",
                    index=1,
                    wiring_requirement=WiringRequirement.RECOMMENDED,
                    default=None,
                    lv_type=mode_enum,
                ),
            ],
        ),
        dependencies=[dependency],
    )


def test_verbose_adds_dependencies_manifest_with_interface():
    module = _verbose_fixture_module()
    d = netlist_to_dict(module, verbose=True)

    assert d["dependencies"] == [
        {
            "kind": "subVI",
            "qualified": "Lib.lvlib:Sub.vi",
            "path": "./Lib.lvlib/Sub.vi",
            "interface": [
                {
                    "name": "in1",
                    "type": "I32",
                    "direction": "input",
                    "lv_type": {
                        "kind": "primitive",
                        "underlying_type": "I32",
                        "ref_type": None,
                        "classname": None,
                        "values": None,
                        "fields": None,
                        "element_type": None,
                        "dimensions": None,
                        "typedef_path": None,
                        "typedef_name": None,
                        "description": None,
                        "measure_flavor": None,
                        "user_event_name": None,
                    },
                },
                {
                    "name": "out1",
                    "type": "Mode",
                    "direction": "output",
                    "lv_type": {
                        "kind": "enum",
                        "underlying_type": None,
                        "ref_type": None,
                        "classname": None,
                        "values": {
                            "Idle": {"value": 0, "description": None},
                            "Run": {"value": 1, "description": None},
                        },
                        "fields": None,
                        "element_type": None,
                        "dimensions": None,
                        "typedef_path": "Mode.ctl",
                        "typedef_name": "Mode.ctl",
                        "description": None,
                        "measure_flavor": None,
                        "user_event_name": None,
                    },
                },
            ],
        }
    ]


def test_verbose_adds_structured_type_with_enum_ordinals_and_cluster_fields():
    module = _verbose_fixture_module()
    d = netlist_to_dict(module, verbose=True)

    # Boundary input: the NAMED cluster, fields recursively typed.
    cfg_type = d["inputs"][0]["lv_type"]
    assert cfg_type["kind"] == "cluster"
    assert cfg_type["typedef_name"] == "Config.ctl"
    assert cfg_type["fields"] == [
        {
            "name": "mode",
            "type": {
                "kind": "enum",
                "underlying_type": None,
                "ref_type": None,
                "classname": None,
                "values": {
                    "Idle": {"value": 0, "description": None},
                    "Run": {"value": 1, "description": None},
                },
                "fields": None,
                "element_type": None,
                "dimensions": None,
                "typedef_path": "Mode.ctl",
                "typedef_name": "Mode.ctl",
                "description": None,
                "measure_flavor": None,
                "user_event_name": None,
            },
        },
        {
            "name": "count",
            "type": {
                "kind": "primitive",
                "underlying_type": "I32",
                "ref_type": None,
                "classname": None,
                "values": None,
                "fields": None,
                "element_type": None,
                "dimensions": None,
                "typedef_path": None,
                "typedef_name": None,
                "description": None,
                "measure_flavor": None,
                "user_event_name": None,
            },
        },
    ]

    # Boundary output + connector pane: the NAMED enum, ordinals explicit.
    out_type = d["outputs"][0]["lv_type"]
    assert out_type["kind"] == "enum"
    assert out_type["values"] == {
        "Idle": {"value": 0, "description": None},
        "Run": {"value": 1, "description": None},
    }
    pane_types = {t["name"]: t.get("lv_type") for t in d["connector_pane"]["terminals"]}
    assert pane_types["cfg"]["kind"] == "cluster"
    assert pane_types["out"]["kind"] == "enum"

    # Body instance: wired input + output ports also carry the structure.
    instance = d["body"][0]
    assert instance["inputs"][0]["lv_type"]["kind"] == "cluster"
    assert instance["outputs"][0]["lv_type"]["kind"] == "enum"


def test_non_verbose_output_omits_all_new_verbose_fields():
    module = _verbose_fixture_module()
    d = netlist_to_dict(module)

    assert "dependencies" not in d
    for t in d["connector_pane"]["terminals"]:
        assert "lv_type" not in t
        assert "wiring_rule" not in t
    for inp in d["inputs"]:
        assert "lv_type" not in inp
    for out in d["outputs"]:
        assert "lv_type" not in out
    instance = d["body"][0]
    assert "lv_type" not in instance["inputs"][0]
    assert "lv_type" not in instance["outputs"][0]

    # Non-verbose stays exactly the pre-existing shape (Element 6 must not
    # regress the byte/JSON-identical parity guard -- see
    # tests/test_netlist_from_graph_parity.py).
    assert d["inputs"] == [
        {"name": "cfg", "type": "Config", "caption": None, "caption_visible": False}
    ]
    assert d["outputs"][0]["type"] == "Mode"
    assert d["connector_pane"]["terminals"][0] == {
        "name": "cfg",
        "type": "Config",
        "direction": "input",
        "index": 0,
        "required": True,
        "default": None,
        "caption": None,
        "caption_visible": False,
        "unit_label": None,
        "unit_label_visible": False,
        "starts_hidden": False,
        "enable_state": 0,
        "mechanical_action": 0,
    }


def test_is_json_serializable():
    import json

    module = NetlistModule(vi_name="e.vi", inputs=[], outputs=[], body=[])
    # Must round-trip through json with no custom encoder.
    assert json.loads(json.dumps(netlist_to_dict(module)))["vi"] == "e.vi"
