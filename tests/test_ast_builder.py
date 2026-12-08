"""Tests for the new AST-based code generation builder."""

from __future__ import annotations

import ast
from types import SimpleNamespace
from typing import cast

import pytest

from lvkit.graph.models import (
    Constant,
    LoopNode,
    PrimitiveNode,
    StructureNode,
    VIContext,
    VINode,
    Wire,
)
from lvkit.models import (
    FPTerminal,
    LVType,
    LVTypeKind,
    Terminal,
    Tunnel,
    TunnelMode,
)
from tests.corpus_graphs import OPENG_USERLIB
from tests.helpers import build_graph, error_cluster_type, tunnel_terminals
from tests.samples import SAMPLES_ROOT


def test_build_module_minimal():
    """Test build_module with minimal VI context."""
    from lvkit.codegen import build_module

    vi_context = VIContext(
        name="Simple Add.vi",
        inputs=[
            FPTerminal(
                id="inp:1",
                index=0,
                direction="input",
                name="A",
                is_indicator=False,
                is_public=True,
                lv_type=LVType(kind=LVTypeKind.PRIMITIVE, underlying_type="NumInt32"),
            ),
            FPTerminal(
                id="inp:2",
                index=0,
                direction="input",
                name="B",
                is_indicator=False,
                is_public=True,
                lv_type=LVType(kind=LVTypeKind.PRIMITIVE, underlying_type="NumInt32"),
            ),
        ],
        outputs=[
            FPTerminal(
                id="out:1",
                index=0,
                direction="output",
                name="Sum",
                is_indicator=True,
                is_public=True,
                lv_type=LVType(kind=LVTypeKind.PRIMITIVE, underlying_type="NumInt32"),
            ),
        ],
    )

    result = build_module(vi_context, "Simple Add.vi")

    # Should be valid Python
    ast.parse(result)

    # Should have expected structure
    assert "def simple_add(" in result
    assert "class SimpleAddResult" in result
    assert "from __future__ import annotations" in result


def test_build_module_with_constant():
    """Test build_module with constants."""
    from lvkit.codegen import build_module

    vi_context = VIContext(
        name="Constant Test.vi",
        outputs=[
            FPTerminal(
                id="out:1",
                index=0,
                direction="output",
                name="Value",
                is_indicator=True,
                is_public=True,
                lv_type=LVType(kind=LVTypeKind.PRIMITIVE, underlying_type="NumInt32"),
            ),
        ],
        constants=[
            Constant(id="const:1", value=42, label="MyConst"),
        ],
        data_flow=[
            Wire.from_terminals(
                from_terminal_id="const:1",
                to_terminal_id="out:1",
                from_parent_kind="constant",
                to_parent_kind="vi",
            ),
        ],
    )

    result = build_module(vi_context, "Constant Test.vi")

    # Should be valid Python
    ast.parse(result)
    assert "def constant_test(" in result


def test_build_module_with_primitive():
    """Test build_module with a primitive operation."""
    from lvkit.codegen import build_module

    vi_context = VIContext(
        name="Add Numbers.vi",
        inputs=[
            FPTerminal(
                id="inp:1",
                index=0,
                direction="input",
                name="X",
                is_indicator=False,
                is_public=True,
                lv_type=LVType(kind=LVTypeKind.PRIMITIVE, underlying_type="NumFloat64"),
            ),
            FPTerminal(
                id="inp:2",
                index=0,
                direction="input",
                name="Y",
                is_indicator=False,
                is_public=True,
                lv_type=LVType(kind=LVTypeKind.PRIMITIVE, underlying_type="NumFloat64"),
            ),
        ],
        outputs=[
            FPTerminal(
                id="out:1",
                index=0,
                direction="output",
                name="Result",
                is_indicator=True,
                is_public=True,
                lv_type=LVType(kind=LVTypeKind.PRIMITIVE, underlying_type="NumFloat64"),
            ),
        ],
        data_flow=[
            Wire.from_terminals(
                from_terminal_id="inp:1",
                to_terminal_id="term:1",
                from_parent_kind="vi",
                to_parent_kind="primitive",
            ),
            Wire.from_terminals(
                from_terminal_id="inp:2",
                to_terminal_id="term:2",
                from_parent_kind="vi",
                to_parent_kind="primitive",
            ),
            Wire.from_terminals(
                from_terminal_id="term:3",
                to_terminal_id="out:1",
                from_parent_kind="primitive",
                to_parent_kind="vi",
            ),
        ],
    )

    prim_node = PrimitiveNode(
        id="op:1",
        vi_path="Add Numbers.vi",
        name="Add",
        prim_id=1050,
        terminals=[
            Terminal(id="term:1", index=1, direction="input", name="x"),
            Terminal(id="term:2", index=2, direction="input", name="y"),
            Terminal(id="term:3", index=0, direction="output", name="result"),
        ],
    )
    graph = build_graph(vi_context, "Add Numbers.vi", [prim_node])
    result = build_module(vi_context, "Add Numbers.vi", graph=graph)

    # Should be valid Python
    ast.parse(result)
    assert "def add_numbers(" in result


def test_build_module_with_subvi():
    """Test build_module with a SubVI call."""
    from lvkit.codegen import build_module

    vi_context = VIContext(
        name="Call Helper.vi",
        inputs=[
            FPTerminal(
                id="inp:1",
                index=0,
                direction="input",
                name="Input Value",
                is_indicator=False,
                is_public=True,
                lv_type=LVType(kind=LVTypeKind.PRIMITIVE, underlying_type="String"),
            ),
        ],
        outputs=[
            FPTerminal(
                id="out:1",
                index=0,
                direction="output",
                name="Output Value",
                is_indicator=True,
                is_public=True,
                lv_type=LVType(kind=LVTypeKind.PRIMITIVE, underlying_type="String"),
            ),
        ],
        data_flow=[
            Wire.from_terminals(
                from_terminal_id="inp:1",
                to_terminal_id="term:1",
                from_parent_kind="vi",
                to_parent_kind="vi",
            ),
            Wire.from_terminals(
                from_terminal_id="term:2",
                to_terminal_id="out:1",
                from_parent_kind="vi",
                to_parent_kind="vi",
            ),
        ],
    )

    subvi_node = VINode(
        id="op:1",
        vi_path="Call Helper.vi",
        name="Helper VI.vi",
        terminals=[
            Terminal(id="term:1", index=0, direction="input", name="input"),
            Terminal(id="term:2", index=1, direction="output", name="output"),
        ],
    )
    graph = build_graph(vi_context, "Call Helper.vi", [subvi_node])
    result = build_module(vi_context, "Call Helper.vi", graph=graph)

    # Should be valid Python
    ast.parse(result)
    assert "def call_helper(" in result
    assert "helper_vi" in result  # SubVI call


def test_code_fragment_creation():
    """Test CodeFragment creation and merging."""
    from lvkit.codegen import CodeFragment

    _frag1 = CodeFragment(
        statements=[],
        bindings={"a": "x"},
        imports={"import foo"},
    )

    _frag2 = CodeFragment(
        statements=[],
        bindings={"b": "y"},
        imports={"import bar"},
    )

    # Test empty
    empty = CodeFragment.empty()
    assert len(empty.statements) == 0
    assert len(empty.bindings) == 0


def test_context_resolution():
    """Test CodeGenContext variable resolution."""
    from lvkit.codegen import CodeGenContext
    from lvkit.graph import InMemoryVIGraph
    from lvkit.graph.models import PrimitiveNode
    from lvkit.models import Terminal

    # Build a graph with terminals for bind/resolve to work
    graph = InMemoryVIGraph()
    node = PrimitiveNode(
        id="n1",
        vi_path="test.vi",
        name="n1",
        terminals=[
            Terminal(id="term:1", index=0, direction="output"),
            Terminal(id="term:2", index=1, direction="output"),
        ],
    )
    graph._graph.add_node("n1", node=node)
    graph._term_to_node["term:1"] = "n1"
    graph._term_to_node["term:2"] = "n1"

    ctx = CodeGenContext(graph=graph)
    ctx.bind("term:1", "my_var")

    # Direct binding
    assert ctx.resolve("term:1") == "my_var"

    # Unknown terminal
    assert ctx.resolve("term:unknown") is None

    # Child context — shares the same graph
    child = ctx.child()
    child.bind("term:2", "child_var")

    # Child can resolve parent bindings (same graph)
    assert child.resolve("term:1") == "my_var"
    assert child.resolve("term:2") == "child_var"


def test_context_from_vi_context():
    """Test CodeGenContext.from_vi_context initialization."""
    from lvkit.codegen import CodeGenContext
    from tests.helpers import make_graph_with_terminals

    graph = make_graph_with_terminals("inp:1", "inp:2", "const:1", "term:1")

    vi_context = VIContext(
        name="test.vi",
        inputs=[
            FPTerminal(
                id="inp:1",
                index=0,
                direction="input",
                name="Path In",
                is_indicator=False,
                is_public=True,
            ),
            FPTerminal(
                id="inp:2",
                index=0,
                direction="input",
                name="Count",
                is_indicator=False,
                is_public=True,
            ),
        ],
        constants=[
            Constant(id="const:1", value=42),
        ],
        data_flow=[
            Wire.from_terminals(from_terminal_id="inp:1", to_terminal_id="term:1"),
        ],
    )

    ctx = CodeGenContext.from_vi_context(vi_context, graph=graph)

    # Inputs should be bound
    assert ctx.resolve("inp:1") == "path_in"
    assert ctx.resolve("inp:2") == "count"

    # Constants should be bound
    assert ctx.resolve("const:1") is not None


def test_build_module_with_while_loop():
    """Test build_module with a while loop structure."""
    from lvkit.codegen import build_module

    vi_context = VIContext(
        name="Loop Counter.vi",
        inputs=[
            FPTerminal(
                id="inp:1",
                index=0,
                direction="input",
                name="Max Count",
                is_indicator=False,
                is_public=True,
            ),
        ],
        outputs=[
            FPTerminal(
                id="out:1",
                index=0,
                direction="output",
                name="Final Count",
                is_indicator=True,
                is_public=True,
            ),
        ],
        data_flow=[
            Wire.from_terminals(
                from_terminal_id="inp:1",
                to_terminal_id="tun:outer1",
                from_parent_kind="vi",
                to_parent_kind="loop",
            ),
            Wire.from_terminals(
                from_terminal_id="tun:inner1",
                to_terminal_id="tun:inner2",
                from_parent_kind="loop",
                to_parent_kind="loop",
            ),
            Wire.from_terminals(
                from_terminal_id="tun:outer2",
                to_terminal_id="out:1",
                from_parent_kind="loop",
                to_parent_kind="vi",
            ),
        ],
    )

    loop_node = LoopNode(
        id="loop:1",
        vi_path="Loop Counter.vi",
        name="While Loop",
        loop_type="whileLoop",
        terminals=tunnel_terminals(
            [
                Tunnel(
                    tunnel_type="lpTun",
                    outer_terminal_uid="tun:outer1",
                    inner_terminal_uid="tun:inner1",
                ),
                Tunnel(
                    tunnel_type="lpTun",
                    mode=TunnelMode.LAST_VALUE,
                    outer_terminal_uid="tun:outer2",
                    inner_terminal_uid="tun:inner2",
                ),
            ]
        ),
    )
    graph = build_graph(vi_context, "Loop Counter.vi", [loop_node])
    result = build_module(vi_context, "Loop Counter.vi", graph=graph)

    # Should be valid Python
    ast.parse(result)

    assert "def loop_counter(" in result
    assert "while" in result


def test_build_module_with_for_loop():
    """Test build_module with a for loop structure."""
    from lvkit.codegen import build_module

    vi_context = VIContext(
        name="Iterate Array.vi",
    )

    loop_node = LoopNode(
        id="loop:1",
        vi_path="Iterate Array.vi",
        name="For Loop",
        loop_type="forLoop",
    )
    graph = build_graph(vi_context, "Iterate Array.vi", [loop_node])
    result = build_module(vi_context, "Iterate Array.vi", graph=graph)

    # Should be valid Python
    ast.parse(result)

    assert "def iterate_array(" in result
    assert "for " in result
    assert "range" in result


@pytest.mark.needs_samples
def test_build_module_real_vi():
    """Integration test with a real VI from samples."""

    from lvkit.codegen import build_module
    from lvkit.graph import InMemoryVIGraph

    vi_path = SAMPLES_ROOT.joinpath(
        "JKI-VI-Tester/source/User Interfaces/"
        "Graphical Test Runner/Graphical Test Runner Support/Get Settings Path.vi"
    )
    if not vi_path.exists():
        pytest.skip("Sample VI not available")

    graph = InMemoryVIGraph()
    graph.set_library_roots(userlib_root=OPENG_USERLIB)
    vi_name = graph.load_vi(vi_path)
    assert vi_name is not None
    ctx = graph.get_vi_context(vi_name)

    # Should have operations
    assert len(graph.top_level_nodes(vi_name)) > 0

    # Build module (terminal names are now on Terminal objects directly)
    result = build_module(ctx, vi_name, graph=graph)

    # Should be valid Python
    ast.parse(result)

    # Should have expected structure
    assert "def get_settings_path(" in result
    assert "GetSettingsPathResult" in result
    assert "from __future__ import annotations" in result


def test_unknown_primitive_raises_at_runtime():
    """An unknown primitive is a gap: the function raises where it would run."""
    from lvkit.codegen import build_module

    vi_context = VIContext(
        name="Unknown Prim.vi",
    )

    prim_node = PrimitiveNode(
        id="op:1",
        vi_path="Unknown Prim.vi",
        name="Mystery Primitive",
        prim_id=99999,
    )

    _g = build_graph(vi_context, "Unknown Prim.vi", [prim_node])
    gaps = []
    source = build_module(vi_context, "Unknown Prim.vi", graph=_g, gaps=gaps)

    assert (
        "raise NotImplementedError('primitive 99999 (Mystery Primitive) is not known\\n"
        "gap kind: unknown_primitive\\nVI: Unknown Prim.vi\\nnode: Mystery Primitive\\n"
    ) in source
    assert "Fix: add primitive 99999 to .lvkit/primitives.json" in source
    assert [(g.kind, g.identifier, g.name) for g in gaps] == [
        ("unknown_primitive", "99999", "Mystery Primitive")
    ]


def test_unknown_node_type_raises_where_it_would_run():
    """An unknown node type is a gap."""
    from lvkit.codegen import build_module

    vi_context = VIContext(
        name="Unknown Node.vi",
    )

    weird_node = StructureNode(
        id="op:1",
        vi_path="Unknown Node.vi",
        name="Weird Node",
        node_type="SomethingWeird",
    )
    graph = build_graph(vi_context, "Unknown Node.vi", [weird_node])
    result = build_module(vi_context, "Unknown Node.vi", graph=graph)

    # Should be valid Python
    ast.parse(result)

    # An unknown node type is a gap: the function raises where it would run
    assert "raise NotImplementedError('Unknown node type" in result


# === CodeFragment Tests ===


def test_code_fragment_empty():
    """Test creating an empty CodeFragment."""
    from lvkit.codegen import CodeFragment

    frag = CodeFragment.empty()
    assert len(frag.statements) == 0
    assert len(frag.bindings) == 0
    assert len(frag.imports) == 0


def test_code_fragment_from_statement():
    """Test creating a CodeFragment from a single statement."""
    from lvkit.codegen import CodeFragment

    stmt = ast.Assign(
        targets=[ast.Name(id="x", ctx=ast.Store())],
        value=ast.Constant(value=42),
    )
    frag = CodeFragment.from_statement(stmt, {"term:1": "x"}, {"import foo"})

    assert len(frag.statements) == 1
    assert frag.bindings == {"term:1": "x"}
    assert "import foo" in frag.imports


def test_code_fragment_extend():
    """Test extending a CodeFragment with another."""
    from lvkit.codegen import CodeFragment

    frag1 = CodeFragment(
        statements=[],
        bindings={"a": "x"},
        imports={"import foo"},
    )
    frag2 = CodeFragment(
        statements=[],
        bindings={"b": "y"},
        imports={"import bar"},
    )

    frag1.extend(frag2)

    assert frag1.bindings == {"a": "x", "b": "y"}
    assert frag1.imports == {"import foo", "import bar"}


def test_code_fragment_add():
    """Test adding two CodeFragments."""
    from lvkit.codegen import CodeFragment

    frag1 = CodeFragment(bindings={"a": "x"}, imports={"import foo"})
    frag2 = CodeFragment(bindings={"b": "y"}, imports={"import bar"})

    combined = frag1 + frag2

    assert combined.bindings == {"a": "x", "b": "y"}
    assert combined.imports == {"import foo", "import bar"}
    # Original frags should be unchanged
    assert frag1.bindings == {"a": "x"}


# === CodeGenContext Additional Tests ===


def test_context_add_import():
    """Test adding imports to context."""
    from lvkit.codegen import CodeGenContext

    ctx = CodeGenContext()
    ctx.add_import("import os")
    ctx.add_import("from pathlib import Path")

    assert "import os" in ctx.imports
    assert "from pathlib import Path" in ctx.imports


def test_context_merge_bindings():
    """Test merging bindings into context."""
    from tests.helpers import make_ctx

    ctx = make_ctx("t1", "t2", "t3")
    ctx.bind("t1", "x")

    ctx.merge({"t2": "y", "t3": "z"})

    assert ctx.resolve("t1") == "x"
    assert ctx.resolve("t2") == "y"
    assert ctx.resolve("t3") == "z"


def test_context_flow_map_tracing():
    """Test that context traces through data flow via graph."""
    from lvkit.codegen import CodeGenContext
    from tests.helpers import make_graph_with_edge

    graph = make_graph_with_edge("source", "dest")

    ctx = CodeGenContext(graph=graph)
    ctx.bind("source", "my_var")

    resolved = ctx.resolve("dest")
    assert resolved == "my_var"


def test_context_cycle_detection():
    """Test that context handles cycles in data flow."""
    from lvkit.codegen import CodeGenContext
    from lvkit.graph import InMemoryVIGraph
    from lvkit.graph.models import WireEnd

    graph = InMemoryVIGraph()
    graph._graph.add_node("p1", node=None)
    graph._graph.add_node("p2", node=None)
    graph._graph.add_edge(
        "p1",
        "p2",
        source=WireEnd(terminal_id="a", node_id="p1"),
        dest=WireEnd(terminal_id="b", node_id="p2"),
    )
    graph._graph.add_edge(
        "p2",
        "p1",
        source=WireEnd(terminal_id="b", node_id="p2"),
        dest=WireEnd(terminal_id="a", node_id="p1"),
    )
    graph._term_to_node["a"] = "p1"
    graph._term_to_node["b"] = "p2"

    ctx = CodeGenContext(graph=graph)
    result = ctx.resolve("a")
    assert result is None


def test_context_callee_lookup_removed():
    """Verify callee lookup methods have been removed from CodeGenContext.

    Terminal names are now populated directly on Terminal objects
    via callee_param_name, so the context no longer needs these lookups.
    """
    from lvkit.codegen import CodeGenContext

    ctx = CodeGenContext()
    assert not hasattr(ctx, "get_callee_param_name")
    assert not hasattr(ctx, "get_callee_output_name")
    assert not hasattr(ctx, "vi_context_lookup")


# === DataFlowTracer Tests ===


def test_dataflow_tracer_basic():
    """Test basic DataFlowTracer functionality."""
    from lvkit.codegen import DataFlowTracer

    vi_context = {
        "terminals": [
            Terminal(id="t1", index=0, direction="input"),
            Terminal(id="t2", index=1, direction="output"),
        ],
        "operations": [],
        "data_flow": [
            Wire.from_terminals(
                from_terminal_id="source",
                to_terminal_id="t1",
                from_parent_id="input1",
            ),
        ],
    }

    tracer = DataFlowTracer(vi_context)

    # Test is_wired
    assert tracer.is_wired("source") is True
    assert tracer.is_wired("t1") is True
    assert tracer.is_wired("unknown") is False

    # Test get_terminal
    term = tracer.get_terminal("t1")
    assert term is not None
    assert term.direction == "input"


def test_dataflow_tracer_variable_registration():
    """Test registering and retrieving variables."""
    from lvkit.codegen import DataFlowTracer

    vi_context = {"terminals": [], "operations": [], "data_flow": []}
    tracer = DataFlowTracer(vi_context)

    tracer.register_variable("t1", "my_var")
    assert tracer.get_variable("t1") == "my_var"
    assert tracer.get_variable("unknown") is None


def test_dataflow_tracer_resolve_source():
    """Test resolving source variable for a terminal."""
    from lvkit.codegen import DataFlowTracer

    vi_context = {
        "terminals": [
            Terminal(id="t1", index=0, direction="input"),
        ],
        "operations": [],
        "data_flow": [
            Wire.from_terminals(
                from_terminal_id="source",
                to_terminal_id="t1",
                from_parent_id="input1",
            ),
        ],
    }

    tracer = DataFlowTracer(vi_context)
    tracer.register_variable("source", "x")

    resolved = tracer.resolve_source("t1")
    assert resolved == "x"


def test_dataflow_tracer_wired_inputs():
    """Test getting wired inputs for an operation."""
    from lvkit.codegen import DataFlowTracer

    vi_context = {
        "terminals": [],
        "operations": [
            SimpleNamespace(
                id="op1",
                name="Test Op",
                kind="operation",
                terminals=[
                    Terminal(id="t1", index=0, direction="input"),
                    Terminal(id="t2", index=1, direction="input"),
                    Terminal(id="t3", index=2, direction="output"),
                ],
            ),
        ],
        "data_flow": [
            Wire.from_terminals(
                from_terminal_id="src1",
                to_terminal_id="t1",
                from_parent_id="p1",
                to_parent_id="op1",
            ),
            Wire.from_terminals(
                from_terminal_id="src2",
                to_terminal_id="t2",
                from_parent_id="p2",
                to_parent_id="op1",
            ),
        ],
    }

    tracer = DataFlowTracer(vi_context)
    tracer.register_variable("src1", "x")
    tracer.register_variable("src2", "y")

    inputs = tracer.get_wired_inputs("op1")
    assert len(inputs) == 2
    assert inputs[0] == (0, "t1", "x")
    assert inputs[1] == (1, "t2", "y")


def test_dataflow_tracer_wired_outputs():
    """Test getting wired outputs for an operation."""
    from lvkit.codegen import DataFlowTracer

    vi_context = {
        "terminals": [],
        "operations": [
            SimpleNamespace(
                id="op1",
                name="Test Op",
                kind="operation",
                terminals=[
                    Terminal(id="t1", index=0, direction="input"),
                    Terminal(id="t2", index=1, direction="output"),
                ],
            ),
        ],
        "data_flow": [
            Wire.from_terminals(
                from_terminal_id="t2",
                to_terminal_id="dest",
                from_parent_id="op1",
            ),
        ],
    }

    tracer = DataFlowTracer(vi_context)

    outputs = tracer.get_wired_outputs("op1")
    assert len(outputs) == 1
    assert outputs[0] == (1, "t2")


# === ExpressionBuilder Tests ===


def test_expression_builder_string_hint():
    """Test building expression from string hint."""
    from lvkit.codegen import DataFlowTracer

    vi_context = {"terminals": [], "operations": [], "data_flow": []}
    tracer = DataFlowTracer(vi_context)

    from lvkit.codegen.expressions import ExpressionBuilder

    builder = ExpressionBuilder(tracer)

    expr = builder.build_primitive(
        python_hint="x + y",
        input_values=["a", "b"],
        input_names=["x", "y"],
        wired_outputs=[(0, "out1", "result")],
    )

    assert expr.code == "a + b"
    assert expr.output_vars == ["result"]


def test_expression_builder_dict_hint():
    """Test building expression from dict hint."""
    from lvkit.codegen import DataFlowTracer

    vi_context = {"terminals": [], "operations": [], "data_flow": []}
    tracer = DataFlowTracer(vi_context)

    from lvkit.codegen.expressions import ExpressionBuilder

    builder = ExpressionBuilder(tracer)

    expr = builder.build_primitive(
        python_hint={"sum": "x + y", "diff": "x - y"},
        input_values=["a", "b"],
        input_names=["x", "y"],
        wired_outputs=[
            (0, "out1", "sum"),
            (1, "out2", "diff"),
        ],
    )

    assert "a + b" in expr.code
    assert "a - b" in expr.code
    assert len(expr.output_vars) == 2


def test_expression_builder_subvi_call():
    """Test building SubVI call expression."""
    from lvkit.codegen import DataFlowTracer

    vi_context = {"terminals": [], "operations": [], "data_flow": []}
    tracer = DataFlowTracer(vi_context)

    from lvkit.codegen.expressions import ExpressionBuilder

    builder = ExpressionBuilder(tracer)

    expr = builder.build_subvi_call(
        function_name="my_helper",
        input_values=["x", "y", "z"],
        result_var="result",
    )

    assert expr.code == "my_helper(x, y, z)"
    assert expr.output_vars == ["result"]


def test_expression_builder_with_assignment():
    """Test that assignments are stripped from hints."""
    from lvkit.codegen import DataFlowTracer

    vi_context = {"terminals": [], "operations": [], "data_flow": []}
    tracer = DataFlowTracer(vi_context)

    from lvkit.codegen.expressions import ExpressionBuilder

    builder = ExpressionBuilder(tracer)

    expr = builder.build_primitive(
        python_hint="result = x + y",  # Has assignment
        input_values=["a", "b"],
        input_names=["x", "y"],
        wired_outputs=[(0, "out1", "result")],
    )

    # Assignment should be stripped
    assert expr.code == "a + b"


def test_expression_builder_with_comment():
    """Test that comments are stripped from hints."""
    from lvkit.codegen import DataFlowTracer

    vi_context = {"terminals": [], "operations": [], "data_flow": []}
    tracer = DataFlowTracer(vi_context)

    from lvkit.codegen.expressions import ExpressionBuilder

    builder = ExpressionBuilder(tracer)

    expr = builder.build_primitive(
        python_hint="x + y  # Add two numbers",  # Has comment
        input_values=["a", "b"],
        input_names=["x", "y"],
        wired_outputs=[(0, "out1", "result")],
    )

    # Comment should be stripped
    assert "#" not in expr.code
    assert expr.code == "a + b"


# === Build Module Edge Cases ===


def test_build_module_with_case_structure():
    """Test build_module with a case structure."""
    from lvkit.codegen import build_module

    vi_context = VIContext(
        name="Case Test.vi",
        inputs=[
            FPTerminal(
                id="inp:1",
                index=0,
                direction="input",
                name="Selector",
                is_indicator=False,
                is_public=True,
            ),
        ],
        outputs=[
            FPTerminal(
                id="out:1",
                index=0,
                direction="output",
                name="Result",
                is_indicator=True,
                is_public=True,
            ),
        ],
    )

    result = build_module(vi_context, "Case Test.vi")

    # Should be valid Python
    ast.parse(result)
    assert "def case_test(" in result


def test_build_module_with_multiple_outputs():
    """Test build_module with multiple outputs."""
    from lvkit.codegen import build_module

    vi_context = VIContext(
        name="Multi Output.vi",
        inputs=[
            FPTerminal(
                id="inp:1",
                index=0,
                direction="input",
                name="Input",
                is_indicator=False,
                is_public=True,
            ),
        ],
        outputs=[
            FPTerminal(
                id="out:1",
                index=0,
                direction="output",
                name="Output A",
                is_indicator=True,
                is_public=True,
            ),
            FPTerminal(
                id="out:2",
                index=0,
                direction="output",
                name="Output B",
                is_indicator=True,
                is_public=True,
            ),
            FPTerminal(
                id="out:3",
                index=0,
                direction="output",
                name="Output C",
                is_indicator=True,
                is_public=True,
            ),
        ],
    )

    result = build_module(vi_context, "Multi Output.vi")

    # Should be valid Python
    ast.parse(result)
    assert "class MultiOutputResult" in result
    assert "output_a" in result
    assert "output_b" in result
    assert "output_c" in result


def test_build_module_with_enum_input():
    """Test build_module with an enum input."""
    from lvkit.codegen import build_module

    vi_context = VIContext(
        name="Enum Input.vi",
        inputs=cast(
            list[Terminal],
            [
                FPTerminal(
                    id="inp:1",
                    index=0,
                    direction="input",
                    name="Mode",
                    is_indicator=False,
                    is_public=True,
                    enum_values=["Read", "Write", "Append"],
                ),
            ],
        ),
    )

    result = build_module(vi_context, "Enum Input.vi")

    # Should be valid Python
    ast.parse(result)
    assert "def enum_input(" in result


def test_build_module_empty_vi():
    """Test build_module with an empty VI (no inputs, outputs, or operations)."""
    from lvkit.codegen import build_module

    vi_context = VIContext(
        name="Empty.vi",
    )

    result = build_module(vi_context, "Empty.vi")

    # Should be valid Python
    ast.parse(result)
    assert "def empty(" in result


def test_build_module_with_nested_loops():
    """Test build_module with nested loop structures."""
    from lvkit.codegen import build_module

    vi_context = VIContext(
        name="Nested Loops.vi",
    )

    outer_loop = LoopNode(
        id="outer:1",
        vi_path="Nested Loops.vi",
        name="Outer For",
        loop_type="forLoop",
    )
    inner_loop = LoopNode(
        id="inner:1",
        vi_path="Nested Loops.vi",
        name="Inner While",
        loop_type="whileLoop",
        parent="outer:1",
    )
    graph = build_graph(vi_context, "Nested Loops.vi", [outer_loop, inner_loop])
    result = build_module(vi_context, "Nested Loops.vi", graph=graph)

    # Should be valid Python
    ast.parse(result)
    assert "for " in result
    assert "while " in result


def test_build_module_special_characters_in_name():
    """Test build_module handles special characters in VI name."""
    from lvkit.codegen import build_module

    vi_context = VIContext(
        name="Test-VI (Copy).vi",
    )

    result = build_module(vi_context, "Test-VI (Copy).vi")

    # Should be valid Python
    ast.parse(result)
    # Function name should be sanitized
    assert "def test_vi_copy(" in result or "def testvi_copy(" in result


# === LVType Tests ===


class TestLVTypeToPython:
    """Tests for LVType.to_python() type annotation generation."""

    def test_primitive_int_types(self):
        """Test primitive integer types map to int."""
        from lvkit.models import LVType

        for int_type in [
            "NumInt8",
            "NumInt16",
            "NumInt32",
            "NumInt64",
            "NumUInt8",
            "NumUInt16",
            "NumUInt32",
            "NumUInt64",
        ]:
            lv_type = LVType(kind=LVTypeKind.PRIMITIVE, underlying_type=int_type)
            assert lv_type.to_python() == "int"

    def test_primitive_float_types(self):
        """Test primitive float types map to float."""
        from lvkit.models import LVType

        for float_type in ["NumFloat32", "NumFloat64"]:
            lv_type = LVType(kind=LVTypeKind.PRIMITIVE, underlying_type=float_type)
            assert lv_type.to_python() == "float"

    def test_primitive_string(self):
        """Test String maps to str."""
        from lvkit.models import LVType

        lv_type = LVType(kind=LVTypeKind.PRIMITIVE, underlying_type="String")
        assert lv_type.to_python() == "str"

    def test_primitive_boolean(self):
        """Test Boolean maps to bool."""
        from lvkit.models import LVType

        lv_type = LVType(kind=LVTypeKind.PRIMITIVE, underlying_type="Boolean")
        assert lv_type.to_python() == "bool"

    def test_primitive_path(self):
        """Test Path maps to Path."""
        from lvkit.models import LVType

        lv_type = LVType(kind=LVTypeKind.PRIMITIVE, underlying_type="Path")
        assert lv_type.to_python() == "Path | None"

    def test_primitive_variant(self):
        """Test Variant maps to Any."""
        from lvkit.models import LVType

        lv_type = LVType(kind=LVTypeKind.PRIMITIVE, underlying_type="Variant")
        assert lv_type.to_python() == "Any"

    def test_primitive_void(self):
        """Test Void maps to None."""
        from lvkit.models import LVType

        lv_type = LVType(kind=LVTypeKind.PRIMITIVE, underlying_type="Void")
        assert lv_type.to_python() == "None"

    def test_primitive_unknown(self):
        """Test unknown primitive type maps to Any."""
        from lvkit.models import LVType

        lv_type = LVType(kind=LVTypeKind.PRIMITIVE, underlying_type="UnknownType")
        assert lv_type.to_python() == "Any"

    def test_array_1d(self):
        """Test 1D array type annotation."""
        from lvkit.models import LVType

        element = LVType(kind=LVTypeKind.PRIMITIVE, underlying_type="NumInt32")
        arr = LVType(kind=LVTypeKind.ARRAY, element_type=element, dimensions=1)
        assert arr.to_python() == "list[int]"

    def test_array_2d(self):
        """Test 2D array type annotation."""
        from lvkit.models import LVType

        element = LVType(kind=LVTypeKind.PRIMITIVE, underlying_type="NumFloat64")
        arr = LVType(kind=LVTypeKind.ARRAY, element_type=element, dimensions=2)
        assert arr.to_python() == "list[list[float]]"

    def test_array_no_element_type(self):
        """Test array with no element type defaults to Any."""
        from lvkit.models import LVType

        arr = LVType(kind=LVTypeKind.ARRAY)
        assert arr.to_python() == "list[Any]"

    def test_cluster_with_typedef_name(self):
        """Test cluster with typedef name uses class name."""
        from lvkit.models import LVType

        cluster = LVType(
            kind=LVTypeKind.CLUSTER, typedef_name="error.ctl:Error Cluster.ctl"
        )
        assert cluster.to_python() == "ErrorCluster"

    def test_cluster_without_typedef_name(self):
        """An anonymous cluster is generated as a positional tuple."""
        from lvkit.models import LVType

        cluster = LVType(kind=LVTypeKind.CLUSTER)
        assert cluster.to_python() == "tuple"

    def test_enum_with_typedef_name(self):
        """Test enum with typedef name uses class name."""
        from lvkit.models import LVType

        enum = LVType(kind=LVTypeKind.ENUM, typedef_name="lib:FileMode.ctl")
        assert enum.to_python() == "FileMode"

    def test_enum_without_typedef_name(self):
        """Test enum without typedef name uses int."""
        from lvkit.models import LVType

        enum = LVType(kind=LVTypeKind.ENUM)
        assert enum.to_python() == "int"

    def test_ring_with_typedef_name(self):
        """Test ring with typedef name uses class name."""
        from lvkit.models import LVType

        ring = LVType(kind=LVTypeKind.RING, typedef_name="option.ctl:OptionRing.ctl")
        assert ring.to_python() == "OptionRing"

    def test_ring_without_typedef_name(self):
        """Test ring without typedef name uses int."""
        from lvkit.models import LVType

        ring = LVType(kind=LVTypeKind.RING)
        assert ring.to_python() == "int"

    def test_typedef_ref_with_name(self):
        """Test typedef_ref with name uses class name."""
        from lvkit.models import LVType

        # typedef_name uses ":" format like other typedef names
        ref = LVType(
            kind=LVTypeKind.TYPEDEF_REF, typedef_name="vi.lib/Utility:TypeDef.ctl"
        )
        assert ref.to_python() == "TypeDef"

    def test_typedef_ref_without_name(self):
        """Test typedef_ref without name uses Any."""
        from lvkit.models import LVType

        ref = LVType(kind=LVTypeKind.TYPEDEF_REF)
        assert ref.to_python() == "Any"

    def test_unknown_kind(self):
        """Test unknown kind returns Any."""
        from lvkit.models import LVType

        # Deliberately out-of-enum: exercises to_python's defensive fallback
        # (unreachable with the closed LVTypeKind, kept as a guard).
        lv_type = LVType(kind="unknown_kind")  # type: ignore[arg-type]
        assert lv_type.to_python() == "Any"


class TestLVTypeLvLabel:
    """Tests for LVType.type_descriptor() — the FAITHFUL counterpart to
    to_python(), used by every non-codegen surface (describe/netlist/diff/
    queries/docs). Unlike to_python(), it must never collapse an enum's
    members, a cluster's fields, or a refnum's kind down to a bare Python
    annotation."""

    def test_enum_with_typedef_shows_members_in_item_order(self):
        from lvkit.models import EnumValue, LVType

        enum = LVType(
            kind=LVTypeKind.ENUM,
            typedef_name="lib:MethodEnum.ctl",
            values={
                "setUp": EnumValue(value=0),
                "testMethod": EnumValue(value=1),
                "tearDown": EnumValue(value=2),
            },
        )
        assert enum.type_descriptor() == "MethodEnum{setUp, testMethod, tearDown}"

    def test_ring_without_typedef_uses_base_word(self):
        from lvkit.models import EnumValue, LVType

        ring = LVType(
            kind=LVTypeKind.RING,
            values={"b": EnumValue(value=1), "a": EnumValue(value=0)},
        )
        assert ring.type_descriptor() == "ring{b = 1, a = 0}"

    def test_enum_with_no_values_is_empty_braces(self):
        from lvkit.models import LVType

        enum = LVType(kind=LVTypeKind.ENUM)
        assert enum.type_descriptor() == "enum{}"

    def test_error_cluster_reads_error_cluster(self):
        from lvkit.models import ClusterField, LVType

        err = LVType(
            kind=LVTypeKind.CLUSTER,
            typedef_name="lib:Error Cluster.ctl",
            fields=[
                ClusterField(
                    name="status",
                    type=LVType(kind=LVTypeKind.PRIMITIVE, underlying_type="Boolean"),
                ),
                ClusterField(
                    name="code",
                    type=LVType(kind=LVTypeKind.PRIMITIVE, underlying_type="NumInt32"),
                ),
                ClusterField(
                    name="source",
                    type=LVType(kind=LVTypeKind.PRIMITIVE, underlying_type="String"),
                ),
            ],
        )
        assert err.type_descriptor() == "Error"

    def test_named_cluster_shows_name_and_fields(self):
        from lvkit.models import ClusterField, LVType

        cluster = LVType(
            kind=LVTypeKind.CLUSTER,
            typedef_name="lib:TestResult.ctl",
            fields=[ClusterField(name="passed"), ClusterField(name="message")],
        )
        assert cluster.type_descriptor() == "TestResult{passed, message}"

    def test_anonymous_cluster_with_fields(self):
        from lvkit.models import ClusterField, LVType

        cluster = LVType(kind=LVTypeKind.CLUSTER, fields=[ClusterField(name="x")])
        assert cluster.type_descriptor() == "cluster{x}"

    def test_anonymous_cluster_without_fields(self):
        from lvkit.models import LVType

        cluster = LVType(kind=LVTypeKind.CLUSTER)
        assert cluster.type_descriptor() == "cluster"

    def test_nested_array_brackets_per_dimension(self):
        from lvkit.models import LVType

        inner = LVType(kind=LVTypeKind.PRIMITIVE, underlying_type="NumInt32")
        outer = LVType(kind=LVTypeKind.ARRAY, element_type=inner, dimensions=2)
        assert outer.type_descriptor() == "[[I32]]"

    def test_array_with_unresolved_element(self):
        from lvkit.models import LVType

        arr = LVType(kind=LVTypeKind.ARRAY, dimensions=1)
        assert arr.type_descriptor() == "[?]"

    def test_refnum_with_class_shows_class_verbatim(self):
        from lvkit.models import LVType

        ref = LVType(
            kind=LVTypeKind.PRIMITIVE,
            underlying_type="Refnum",
            classname="TestCase.lvclass",
        )
        assert ref.type_descriptor() == "TestCase.lvclass"

    def test_refnum_with_ref_type_no_class(self):
        from lvkit.models import LVType

        ref = LVType(
            kind=LVTypeKind.PRIMITIVE, underlying_type="Refnum", ref_type="Queue"
        )
        assert ref.type_descriptor() == "Queue refnum"

    def test_generic_refnum_no_class_no_ref_type(self):
        from lvkit.models import LVType

        ref = LVType(kind=LVTypeKind.PRIMITIVE, underlying_type="Refnum")
        assert ref.type_descriptor() == "refnum"

    def test_plain_numeric_scalars(self):
        from lvkit.models import LVType

        cases = {
            "NumFloat64": "DBL",
            "NumInt32": "I32",
            "Boolean": "TF",
            "String": "String",
            "Path": "Path",
        }
        for underlying, expected in cases.items():
            lv_type = LVType(kind=LVTypeKind.PRIMITIVE, underlying_type=underlying)
            assert lv_type.type_descriptor() == expected

    def test_unmapped_underlying_type_falls_back_to_raw_string(self):
        from lvkit.models import LVType

        lv_type = LVType(kind=LVTypeKind.PRIMITIVE, underlying_type="SomeExoticType")
        assert lv_type.type_descriptor() == "SomeExoticType"


class TestWireSlotIndex:
    """Tests for Wire slot_index fields."""

    def test_wire_from_slot_index_stored(self):
        """Test that from_slot_index is stored on Wire."""
        wire = Wire.from_terminals(
            from_terminal_id="src",
            to_terminal_id="dest",
            from_slot_index=3,
        )
        assert wire.from_slot_index == 3

    def test_wire_to_slot_index_stored(self):
        """Test that to_slot_index is stored on Wire."""
        wire = Wire.from_terminals(
            from_terminal_id="src",
            to_terminal_id="dest",
            to_slot_index=5,
        )
        assert wire.to_slot_index == 5

    def test_wire_slot_indices_default_none(self):
        """Test that slot indices default to None."""
        wire = Wire.from_terminals(
            from_terminal_id="src",
            to_terminal_id="dest",
        )
        assert wire.from_slot_index is None
        assert wire.to_slot_index is None

    def test_wire_with_both_slot_indices(self):
        """Test Wire with both slot indices set."""
        wire = Wire.from_terminals(
            from_terminal_id="src",
            to_terminal_id="dest",
            from_slot_index=0,
            to_slot_index=2,
        )
        assert wire.from_slot_index == 0
        assert wire.to_slot_index == 2

    def test_wire_slot_index_in_graph_query(self):
        """Test that slot indices are accessible via graph edge queries."""
        from lvkit.codegen.context import CodeGenContext
        from lvkit.graph import InMemoryVIGraph
        from lvkit.graph.models import WireEnd

        graph = InMemoryVIGraph()
        graph._graph.add_node("p1", node=None)
        graph._graph.add_node("p2", node=None)
        src = WireEnd(terminal_id="src", node_id="p1", index=1)
        dst = WireEnd(terminal_id="dest", node_id="p2", index=3)
        graph._graph.add_edge("p1", "p2", source=src, dest=dst)
        graph._term_to_node["src"] = "p1"
        graph._term_to_node["dest"] = "p2"

        ctx = CodeGenContext(graph=graph)
        source_info = ctx.get_source("dest")
        assert source_info is not None
        assert source_info.src_slot_index == 1


# === to_var_name Tests ===


class TestToVarName:
    """Tests for to_var_name variable name conversion."""

    # Note: Null character handling was removed from to_var_name.
    # Labels are now properly extracted using partID=16 in the parser,
    # so null characters should never reach to_var_name.

    def test_empty_string(self):
        """Test that empty string becomes 'var'."""
        from lvkit.codegen.ast_utils import to_var_name

        assert to_var_name("") == "var"

    def test_none_equivalent(self):
        """Test that None-ish values become 'var'."""
        from lvkit.codegen.ast_utils import to_var_name

        assert to_var_name(None) == "var"  # type: ignore

    def test_normal_name(self):
        """Test that normal names are converted correctly."""
        from lvkit.codegen.ast_utils import to_var_name

        assert to_var_name("Input Value") == "input_value"
        assert to_var_name("error in") == "error_in"
        assert to_var_name("My-Variable") == "my_variable"

    def test_keyword_escaping(self):
        """Test that Python keywords get underscore suffix."""
        from lvkit.codegen.ast_utils import to_var_name

        assert to_var_name("pass") == "pass_"
        assert to_var_name("class") == "class_"
        assert to_var_name("for") == "for_"

    def test_numeric_prefix(self):
        """Test that names starting with numbers get 'var_' prefix."""
        from lvkit.codegen.ast_utils import to_var_name

        assert to_var_name("123abc") == "var_123abc"
        assert to_var_name("1st value") == "var_1st_value"


class TestToModuleName:
    """Tests for to_module_name -- a VI's on-disk module filename must be a
    valid Python identifier (used both as a file stem and, wherever a caller
    or a package build imports it, as the target of ``from <name> import``),
    the same leading-digit constraint to_var_name already guards against."""

    def test_numeric_prefix(self):
        """A VI name starting with a digit (e.g. '1D Boolean Array Changed')
        must not produce a module name Python can't import: bare
        'from 1d_boolean_array_changed import x' is a SyntaxError ('invalid
        decimal literal') because the parser tries to read '1d' as a number."""
        from lvkit.codegen.ast_utils import to_module_name

        assert to_module_name("1D Boolean Array Changed.vi") == (
            "var_1d_boolean_array_changed"
        )
        assert to_module_name("123abc") == "var_123abc"

    def test_normal_name_unchanged(self):
        from lvkit.codegen.ast_utils import to_module_name

        assert to_module_name("Get Settings Path.vi") == "get_settings_path"
        assert to_module_name("GraphicalTestRunner.lvlib:Run.vi") == "run"

    def test_generated_import_is_syntactically_valid(self):
        """Regression guard for the real bug: build the exact import
        statement a caller emits and confirm it PARSES."""
        import ast

        from lvkit.codegen.ast_utils import to_function_name, to_module_name

        vi_name = "1D Boolean Array Changed.vi"
        module = to_module_name(vi_name)
        func = to_function_name(vi_name)
        ast.parse(f"from {module} import {func}")


# === Error Cluster Terminals ===


class TestErrorClusterTerminals:
    """An error cluster is a parameter and a result field like any other."""

    def test_error_cluster_inputs_are_parameters(self):
        """Error cluster inputs are parameters, annotated as an error value."""
        from lvkit.codegen.builder import build_args
        from lvkit.models import FPTerminal, Terminal

        inputs = cast(
            list[Terminal],
            [
                FPTerminal(
                    id="1",
                    index=0,
                    direction="input",
                    name="error in (no error)",
                    lv_type=error_cluster_type(),
                    is_indicator=False,
                    is_public=True,
                ),
                FPTerminal(
                    id="2",
                    index=0,
                    direction="input",
                    name="value",
                    is_indicator=False,
                    is_public=True,
                ),
                FPTerminal(
                    id="3",
                    index=0,
                    direction="input",
                    name="error out",
                    lv_type=error_cluster_type(),
                    is_indicator=False,
                    is_public=True,
                ),
            ],
        )

        args = build_args(inputs)

        # No wiring rule is known, so none is Required: all keyword-only.
        assert args.args == []
        assert [a.arg for a in args.kwonlyargs] == [
            "error_in",
            "value",
            "error_out",
        ]
        assert ast.unparse(args.kwonlyargs[0].annotation) == "LabVIEWError | None"

    def test_error_cluster_output_is_a_result_field(self):
        """An error cluster output is a field of the result class."""
        from lvkit.codegen.builder import build_result_class
        from lvkit.models import FPTerminal

        vi_context = VIContext(
            name="Test.vi",
            outputs=[
                FPTerminal(
                    id="1",
                    index=0,
                    direction="output",
                    name="error out",
                    lv_type=error_cluster_type(),
                    is_indicator=True,
                    is_public=True,
                ),
                FPTerminal(
                    id="2",
                    index=0,
                    direction="output",
                    name="result",
                    is_indicator=True,
                    is_public=True,
                ),
            ],
        )

        result_class = build_result_class(vi_context)

        assert result_class is not None
        field_names = [
            stmt.target.id
            for stmt in result_class.body
            if isinstance(stmt, ast.AnnAssign) and isinstance(stmt.target, ast.Name)
        ]
        assert field_names == ["error_out", "result"]

    def test_an_error_out_alone_is_a_result_class(self):
        """A VI whose only output is an error cluster returns it in its result."""
        from lvkit.codegen.builder import build_result_class
        from lvkit.models import FPTerminal

        vi_context = VIContext(
            name="Test.vi",
            outputs=[
                FPTerminal(
                    id="1",
                    index=0,
                    direction="output",
                    name="error out",
                    lv_type=error_cluster_type(),
                    is_indicator=True,
                    is_public=True,
                ),
            ],
        )

        result_class = build_result_class(vi_context)

        assert result_class is not None
        assert [ast.unparse(stmt) for stmt in result_class.body] == [
            "error_out: LabVIEWError | None"
        ]
