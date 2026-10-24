"""VI Server: static and dynamic VI references.

Two kinds of case, each on a tiny diagram of just the construct:

- block-diagram XML (the way ``test_disable_graph.py`` does): the parsed nodes,
  what ``describe`` and ``lvnet`` print for them, and the Python that
  ``build_module`` writes;
- a one-node-per-reference VI built from graph nodes, generated into a package
  together with a hand-written callee, then imported and RUN.
"""

from __future__ import annotations

import dataclasses
import importlib
import sys
import threading
from collections.abc import Iterator
from pathlib import Path
from types import ModuleType

import pytest

from lvkit.codegen.builder import build_module
from lvkit.codegen.context import CodeGenContext
from lvkit.codegen.errors import CodeGenError
from lvkit.codegen.nodes import vi_server as vi_server_codegen
from lvkit.codegen.vi_registry import (
    RegisteredVI,
    build_vi_registry,
    write_vi_registry,
)
from lvkit.graph import InMemoryVIGraph
from lvkit.graph.describe import describe_vi
from lvkit.graph.models import Constant, PrimitiveNode, VIContext, VINode, Wire
from lvkit.graph.netlist import build_netlist_from_graph
from lvkit.graph.render_lvnet import render_lvnet
from lvkit.labview_error import LabVIEWError
from lvkit.models import FPTerminal, LVType, LVTypeKind, Terminal
from lvkit.pipeline import create_import_resolver
from lvkit.runtime import vi_server
from tests.helpers import build_graph, make_graph_with_edge

# --- block-diagram XML -------------------------------------------------------


def _label(uid: int, text: str) -> str:
    return (
        f'<label class="label" uid="{uid}"><objFlags>1</objFlags>'
        f'<partID>16</partID><textRec class="textHair"><text>"{text}"</text>'
        "</textRec></label>"
    )


def _static_vi_reference(uid: int, vi_name: str) -> str:
    """Terminal ``uid + 1``."""
    return (
        f'<SL__arrayElement class="statVIRef" uid="{uid}">'
        '<termList elements="1">'
        f'<SL__arrayElement class="term" uid="{uid + 1}"><objFlags>4096</objFlags>'
        f'<dco class="bDDCO" uid="{uid + 2}"><objFlags>9</objFlags></dco>'
        "</SL__arrayElement></termList>"
        f"{_label(uid + 3, vi_name)}</SL__arrayElement>"
    )


def _open_vi_reference(uid: int) -> str:
    """Terminals: ``uid + 1`` the VI reference out, ``uid + 3`` the VI path in."""
    return (
        f'<SL__arrayElement class="prim" uid="{uid}"><primResID>8010</primResID>'
        '<termList elements="2">'
        f'<SL__arrayElement class="term" uid="{uid + 1}">'
        f'<dco class="parm" uid="{uid + 2}"><objFlags>1</objFlags>'
        "<parmIndex>3</parmIndex></dco></SL__arrayElement>"
        f'<SL__arrayElement class="term" uid="{uid + 3}">'
        f'<dco class="parm" uid="{uid + 4}"><parmIndex>10</parmIndex></dco>'
        "</SL__arrayElement></termList></SL__arrayElement>"
    )


def _call_through_reference(uid: int, title: str | None = None) -> str:
    """A node that calls through a VI reference. Terminals: ``uid + 1`` the VI
    reference in, ``uid + 3`` the VI reference out, then error in and out."""
    frame = [
        (uid + 2, 65536),
        (uid + 4, 262145),
        (uid + 6, 131072),
        (uid + 8, 524289),
    ]
    terminals = "".join(
        f'<SL__arrayElement class="term" uid="{dco - 1}">'
        f'<dco class="hGrowCItem" uid="{dco}"><objFlags>{flags}</objFlags></dco>'
        "</SL__arrayElement>"
        for dco, flags in frame
    )
    perm = "".join(f'<SL__arrayElement uid="{dco}" />' for dco, _ in frame)
    label = _label(uid + 9, title) if title else ""
    return (
        f'<SL__arrayElement class="callByRefNode" uid="{uid}">'
        f'<objFlags>640</objFlags><termList elements="4">{terminals}</termList>'
        f'{label}<permDCOList elements="4">{perm}</permDCOList></SL__arrayElement>'
    )


def _wire(uid: int, source: int, dest: int) -> str:
    return (
        f'<SL__arrayElement class="signal" uid="{uid}"><termList elements="2">'
        f'<SL__arrayElement uid="{source}" /><SL__arrayElement uid="{dest}" />'
        "</termList></SL__arrayElement>"
    )


def _diagram(nodes: list[str], wires: list[str]) -> str:
    return (
        "<?xml version='1.0' encoding='utf-8'?>"
        '<SL__rootObject class="oHExt" uid="1"><root class="diag" uid="2">'
        '<zPlaneList elements="0" />'
        f'<nodeList elements="{len(nodes)}">{"".join(nodes)}</nodeList>'
        f'<signalList elements="{len(wires)}">{"".join(wires)}</signalList>'
        "</root></SL__rootObject>"
    )


def _load(
    tmp_path: Path, nodes: list[str], wires: list[str]
) -> tuple[InMemoryVIGraph, str]:
    bd_xml = tmp_path / "Refs_BDHb.xml"
    bd_xml.write_text(_diagram(nodes, wires))
    graph = InMemoryVIGraph()
    graph.load_vi(bd_xml)
    return graph, graph.list_vis()[0]


def _source(graph: InMemoryVIGraph, vi_name: str) -> str:
    return build_module(graph.get_vi_context(vi_name), vi_name, graph=graph)


_STATIC_THEN_CALL = (
    [_static_vi_reference(10, "Callee.vi"), _call_through_reference(30)],
    [_wire(100, 11, 31)],
)
_OPEN_THEN_CALL = (
    [
        _static_vi_reference(10, "Callee.vi"),
        _open_vi_reference(20),
        _call_through_reference(30),
    ],
    [_wire(100, 11, 23), _wire(101, 21, 31)],
)
_OPEN_START_WAIT = (
    [
        _static_vi_reference(10, "Callee.vi"),
        _open_vi_reference(20),
        _call_through_reference(30, "Start Asynchronous Call"),
        _call_through_reference(50, "Wait On Asynchronous Call"),
    ],
    [_wire(100, 11, 23), _wire(101, 21, 31), _wire(102, 33, 51)],
)


def test_call_by_reference_frame_terminals_have_their_own_indices(
    tmp_path: Path,
) -> None:
    graph, vi_name = _load(tmp_path, *_STATIC_THEN_CALL)
    call = next(n for n in graph.iter_nodes(vi_name) if n.node_type == "callByRefNode")
    assert [(t.index, t.direction) for t in call.terminals] == [
        (-4, "output"),
        (-3, "input"),
        (-2, "output"),
        (-1, "input"),
    ]
    wires = [
        (w.source.node_id.split("::")[-1], w.dest.terminal_id.split("::")[-1])
        for w in graph.get_wires(vi_name, include_internal=True)
    ]
    assert wires == [("10", "31")]
    reference_in = next(t for t in call.terminals if t.index == -1)
    assert reference_in.id.endswith("::31")


def test_static_reference_then_call_views(tmp_path: Path) -> None:
    graph, vi_name = _load(tmp_path, *_STATIC_THEN_CALL)
    assert describe_vi(graph, vi_name).endswith(
        "## Constants\n  Callee.vi: VIRefnum = Callee.vi\n\n"
        "## Dependencies\n  Call By Reference\n\n"
        "## Operations\nCall By Reference"
    )
    assert render_lvnet(build_netlist_from_graph(graph, vi_name)).endswith(
        '    constant Callee_10 : VIRefnum = "Callee.vi"\n'
        "    subVI Call_By_Reference_30 : Call By Reference\n"
        "      in   -3 : ?        default\n"
        "      in   -1 : VIRefnum = Callee_10\n"
        "      out  -4 : ?\n"
        "      out  -2 : ?"
    )


def test_static_reference_then_call_is_a_call_of_the_imported_function(
    tmp_path: Path,
) -> None:
    graph, vi_name = _load(tmp_path, *_STATIC_THEN_CALL)
    assert _source(graph, vi_name).endswith(
        "from . import _vi_registry\n"
        "from .callee import callee\n"
        "from lvkit.runtime import vi_server as _vi_server\n\n"
        "def refs():\n"
        "    _vi_server.call_by_reference(_vi_registry, callee, {})"
    )


def test_open_vi_reference_views(tmp_path: Path) -> None:
    graph, vi_name = _load(tmp_path, *_OPEN_THEN_CALL)
    assert describe_vi(graph, vi_name).endswith(
        "## Operations\nOpen VI Reference [prim 8010]\nCall By Reference"
    )
    assert render_lvnet(build_netlist_from_graph(graph, vi_name)).endswith(
        '    constant Callee_10 : VIRefnum = "Callee.vi"\n'
        "    function Open_VI_Reference_20 : Open VI Reference\n"
        "      in   vi_path      : VIRefnum = Callee_10\n"
        "      out  vi_reference : ?\n"
        "    subVI Call_By_Reference_30 : Call By Reference\n"
        "      in   -3 : ? default\n"
        "      in   -1 : ? = Open_VI_Reference_20::vi_reference\n"
        "      out  -4 : ?\n"
        "      out  -2 : ?"
    )


def test_open_vi_reference_then_call_source(tmp_path: Path) -> None:
    graph, vi_name = _load(tmp_path, *_OPEN_THEN_CALL)
    assert _source(graph, vi_name).endswith(
        "from . import _vi_registry\n"
        "from .callee import callee\n"
        "from lvkit.runtime import vi_server as _vi_server\n\n"
        "def refs():\n"
        "    vi_reference = _vi_server.open_vi_reference(_vi_registry, callee)\n"
        "    _vi_server.call_by_reference(_vi_registry, vi_reference, {})"
    )


def test_start_then_wait_source(tmp_path: Path) -> None:
    graph, vi_name = _load(tmp_path, *_OPEN_START_WAIT)
    assert _source(graph, vi_name).endswith(
        "def refs():\n"
        "    vi_reference = _vi_server.open_vi_reference(_vi_registry, callee)\n"
        "    _vi_server.start_async_call(_vi_registry, vi_reference, {})\n"
        "    _vi_server.wait_on_async_call(vi_reference)"
    )


def test_start_then_wait_views(tmp_path: Path) -> None:
    graph, vi_name = _load(tmp_path, *_OPEN_START_WAIT)
    assert describe_vi(graph, vi_name).endswith(
        "## Operations\nOpen VI Reference [prim 8010]\n"
        "Start Asynchronous Call\nWait On Asynchronous Call"
    )
    assert render_lvnet(build_netlist_from_graph(graph, vi_name)).endswith(
        "    subVI Start_Asynchronous_Call_30 : Start Asynchronous Call\n"
        "      in   -3 : ? default\n"
        "      in   -1 : ? = Open_VI_Reference_20::vi_reference\n"
        "      out  -4 : ?\n"
        "      out  -2 : ?\n"
        "    subVI Wait_On_Asynchronous_Call_50 : Wait On Asynchronous Call\n"
        "      in   -3 : ? default\n"
        "      in   -1 : ? = Start_Asynchronous_Call_30::-2\n"
        "      out  -4 : ?\n"
        "      out  -2 : ?"
    )


def test_call_with_no_reference_wired_says_so(tmp_path: Path) -> None:
    graph, vi_name = _load(tmp_path, [_call_through_reference(30)], [])
    with pytest.raises(CodeGenError) as caught:
        _source(graph, vi_name)
    assert str(caught.value) == (
        "'Call By Reference' has no VI reference: its VI reference input is not wired."
    )


def test_call_with_the_reference_of_a_node_without_a_value_says_so() -> None:
    call = _call_node("call", "Start Asynchronous Call")
    graph = make_graph_with_edge("source:out", "call:ref_in", dst_node="call")
    graph._graph.nodes["call"]["node"] = call  # noqa: SLF001
    for terminal in call.terminals:
        graph._term_to_node[terminal.id] = "call"  # noqa: SLF001
    with pytest.raises(CodeGenError) as caught:
        vi_server_codegen.generate_call(call, CodeGenContext(graph=graph))
    assert str(caught.value) == (
        "'Start Asynchronous Call' has no value on its VI reference input: "
        "it is wired from a node whose VI reference is not supported yet."
    )


def test_start_with_no_reference_wired_says_so(tmp_path: Path) -> None:
    graph, vi_name = _load(
        tmp_path, [_call_through_reference(30, "Start Asynchronous Call")], []
    )
    with pytest.raises(CodeGenError) as caught:
        _source(graph, vi_name)
    assert str(caught.value) == (
        "'Start Asynchronous Call' has no VI reference: its VI reference "
        "input is not wired."
    )


def test_open_vi_reference_with_the_path_of_a_node_without_a_value_says_so() -> None:
    node = _open_node()
    graph = make_graph_with_edge("source:out", "open:path", dst_node="open")
    graph._graph.nodes["open"]["node"] = node  # noqa: SLF001
    for terminal in node.terminals:
        graph._term_to_node[terminal.id] = "open"  # noqa: SLF001
    with pytest.raises(CodeGenError) as caught:
        vi_server_codegen.generate_open(node, CodeGenContext(graph=graph))
    assert str(caught.value) == (
        "Open VI Reference has no value on its VI path input: it is wired "
        "from a node whose value is not supported yet."
    )


def test_open_vi_reference_with_no_path_says_so(tmp_path: Path) -> None:
    graph, vi_name = _load(tmp_path, [_open_vi_reference(20)], [])
    with pytest.raises(CodeGenError) as caught:
        _source(graph, vi_name)
    assert str(caught.value) == (
        "Open VI Reference has no VI path: its VI path input is not wired."
    )


@pytest.mark.parametrize(
    ("nodes", "wires", "written"),
    [
        (*_OPEN_THEN_CALL, True),
        (*_STATIC_THEN_CALL, True),
        ([], [], False),
    ],
)
def test_registry_is_written_only_for_a_diagram_that_uses_references(
    tmp_path: Path, nodes: list[str], wires: list[str], written: bool
) -> None:
    graph, vi_name = _load(tmp_path, nodes, wires)
    generated = [(vi_name, tmp_path / "refs.py", "ast")]
    path = write_vi_registry(graph, tmp_path, generated, [vi_name])
    assert (path == tmp_path / "_vi_registry.py") is written
    assert (tmp_path / "_vi_registry.py").exists() is written


def test_registry_source_lists_names_and_paths() -> None:
    source = build_vi_registry(
        [
            RegisteredVI(
                ("A.vi", "Lib.lvlib:A.vi"),
                "/src/a.vi",
                "lib.a",
                "a",
                inputs=(9, 8),
                outputs=(3,),
            ),
            RegisteredVI(("B.vi", "Lib.lvlib:B.vi"), None, "lib.b", "b"),
            RegisteredVI(("B.vi", "Other.lvlib:B.vi"), "/src/b2.vi", "other.b", "b"),
        ]
    )
    assert source == (
        '"""The generated VIs the VI Server nodes use (written by lvkit)."""\n'
        "\n"
        "# Qualified VI name -> (module below this package, function).\n"
        "BY_NAME = {\n"
        "    'A.vi': ('lib.a', 'a'),\n"
        "    'Lib.lvlib:A.vi': ('lib.a', 'a'),\n"
        "    'Lib.lvlib:B.vi': ('lib.b', 'b'),\n"
        "    'Other.lvlib:B.vi': ('other.b', 'b'),\n"
        "}\n"
        "\n"
        "# Source path of the VI -> (module below this package, function).\n"
        "BY_PATH = {\n"
        "    '/src/a.vi': ('lib.a', 'a'),\n"
        "    '/src/b2.vi': ('other.b', 'b'),\n"
        "}\n"
        "\n"
        "# (module below this package, function) -> (connector-pane index of each\n"
        "# parameter, connector-pane index of each result item).\n"
        "LAYOUTS = {\n"
        "    ('lib.a', 'a'): ((9, 8), (3,)),\n"
        "}\n"
    )


# --- generated, imported and run --------------------------------------------

_CALLEE = """\
from __future__ import annotations

import threading
from typing import NamedTuple

gate = threading.Event()
finished = threading.Event()
callers: list[int] = []


class CalleeResult(NamedTuple):
    difference: int
    total: int


def callee(b: int = 0, a: int = 0) -> CalleeResult:
    callers.append(threading.get_ident())
    gate.wait(timeout=5)
    finished.set()
    return CalleeResult(difference=a - b, total=a + b)
"""

# Callee's connector pane: inputs a (8) and b (9), outputs total (0) and
# difference (3). Its function takes b before a and returns the difference
# before the total, which is not the order of the indices.
_CALLEE_VI = RegisteredVI(
    ("Callee.vi",), None, "callee", "callee", inputs=(9, 8), outputs=(3, 0)
)

_INT = LVType(kind=LVTypeKind.PRIMITIVE, underlying_type="NumInt32")
_TEXT = LVType(kind=LVTypeKind.PRIMITIVE, underlying_type="String")
_REF = LVType(kind=LVTypeKind.PRIMITIVE, underlying_type="Refnum")
_VOID = LVType(kind=LVTypeKind.PRIMITIVE, underlying_type="Void")


def _control(name: str, index: int, lv_type: LVType) -> FPTerminal:
    return FPTerminal(
        id=f"fp:{name}",
        index=index,
        direction="input",
        name=name,
        is_public=True,
        is_indicator=False,
        lv_type=lv_type,
    )


def _indicator(name: str, index: int) -> FPTerminal:
    return FPTerminal(
        id=f"fp:{name}",
        index=index,
        direction="output",
        name=name,
        is_public=True,
        is_indicator=True,
        lv_type=_INT,
    )


def _call_node(node_id: str, title: str) -> VINode:
    """A node that calls through a reference to a VI whose connector pane has
    inputs at 8 and 9, outputs at 0 and 3, and unused slots between."""
    frame = [
        (-1, "input", _REF, "ref_in"),
        (-2, "output", _REF, "ref_out"),
        (-3, "input", None, "error in (no error)"),
        (-4, "output", None, "error out"),
    ]
    slots = [
        (0, "output", _INT, "total"),
        (1, "output", _VOID, "unused_1"),
        (3, "output", _INT, "difference"),
        (8, "input", _INT, "a"),
        (9, "input", _INT, "b"),
        (10, "input", _VOID, "unused_10"),
    ]
    return VINode(
        id=node_id,
        vi_path="Caller.vi",
        name=title,
        label=None if title == "Call By Reference" else title,
        node_type="callByRefNode",
        terminals=[
            Terminal(
                id=f"{node_id}:{label}",
                index=index,
                direction=direction,  # type: ignore[arg-type]
                name=None,
                lv_type=lv_type,
            )
            for index, direction, lv_type, label in [*frame, *slots]
        ],
    )


def _open_node() -> PrimitiveNode:
    return PrimitiveNode(
        id="open",
        vi_path="Caller.vi",
        name="Open VI Reference",
        node_type="prim",
        prim_id=8010,
        terminals=[
            Terminal(id="open:options", index=9, direction="input", lv_type=_INT),
            Terminal(id="open:path", index=10, direction="input", lv_type=_TEXT),
            Terminal(id="open:ref", index=3, direction="output", lv_type=_REF),
        ],
    )


@pytest.fixture
def package(tmp_path: Path) -> Iterator[Path]:
    """An empty importable package; its modules are removed afterwards."""
    root = tmp_path / "vsp"
    root.mkdir()
    (root / "__init__.py").write_text("")
    (root / "callee.py").write_text(_CALLEE)
    sys.path.insert(0, str(tmp_path))
    yield root
    sys.path.remove(str(tmp_path))
    for name in [m for m in sys.modules if m == "vsp" or m.startswith("vsp.")]:
        del sys.modules[name]


def _generate(
    package: Path,
    nodes: list,
    wires: list[Wire],
    inputs: list[FPTerminal],
    outputs: list[FPTerminal],
    *,
    constants: list[Constant] | None = None,
    registry: list[RegisteredVI] | None = None,
) -> tuple[ModuleType, str]:
    """Write ``Caller.vi`` (and the registry) into ``package``, import it."""
    context = VIContext(
        name="Caller.vi",
        inputs=inputs,
        outputs=outputs,
        constants=constants or [],
        data_flow=wires,
    )
    graph = build_graph(context, context.name, nodes)
    caller_path = package / "caller.py"
    resolver = create_import_resolver(
        "vsp", package, {"Callee.vi": package / "callee.py"}, caller_path
    )
    source = build_module(context, context.name, import_resolver=resolver, graph=graph)
    caller_path.write_text(source)
    (package / "_vi_registry.py").write_text(
        build_vi_registry([_CALLEE_VI] if registry is None else registry)
    )
    return importlib.import_module("vsp.caller"), source


def _static_constant() -> Constant:
    return Constant(
        id="static",
        value="Callee.vi",
        lv_type=LVType(kind=LVTypeKind.PRIMITIVE, underlying_type="VIRefnum"),
    )


def _wires(*pairs: tuple[str, str]) -> list[Wire]:
    return [Wire.from_terminals(from_terminal_id=a, to_terminal_id=b) for a, b in pairs]


def test_static_reference_call_runs(package: Path) -> None:
    module, source = _generate(
        package,
        [_call_node("call", "Call By Reference")],
        _wires(
            ("static", "call:ref_in"),
            ("fp:a", "call:a"),
            ("fp:b", "call:b"),
            ("call:total", "fp:total"),
            ("call:difference", "fp:difference"),
        ),
        [_control("a", 0, _INT), _control("b", 1, _INT)],
        [_indicator("total", 0), _indicator("difference", 1)],
        constants=[_static_constant()],
    )
    assert "from .callee import callee\n" in source
    sys.modules["vsp.callee"].gate.set()
    result = module.caller(7, 3)
    assert (result.total, result.difference) == (10, 4)


def test_open_by_name_then_call_runs(package: Path) -> None:
    module, source = _generate(
        package,
        [_open_node(), _call_node("call", "Call By Reference")],
        _wires(
            ("fp:name", "open:path"),
            ("open:ref", "call:ref_in"),
            ("fp:a", "call:a"),
            ("fp:b", "call:b"),
            ("call:total", "fp:total"),
        ),
        [_control("name", 0, _TEXT), _control("a", 1, _INT), _control("b", 2, _INT)],
        [_indicator("total", 0)],
        registry=[_CALLEE_VI],
    )
    assert "_vi_server.open_vi_reference(_vi_registry, name)" in source
    importlib.import_module("vsp.callee").gate.set()
    assert module.caller("Callee.vi", 7, 3).total == 10
    with pytest.raises(LabVIEWError, match="no generated VI is named or located"):
        module.caller("Missing.vi", 1, 1)


def test_open_by_path_then_call_runs(package: Path) -> None:
    module, _ = _generate(
        package,
        [_open_node(), _call_node("call", "Call By Reference")],
        _wires(
            ("fp:name", "open:path"),
            ("open:ref", "call:ref_in"),
            ("fp:a", "call:a"),
            ("fp:b", "call:b"),
            ("call:difference", "fp:difference"),
        ),
        [_control("name", 0, _TEXT), _control("a", 1, _INT), _control("b", 2, _INT)],
        [_indicator("difference", 0)],
        registry=[
            dataclasses.replace(
                _CALLEE_VI, source_path=str(Path("/src") / "vis" / "Callee.vi")
            )
        ],
    )
    importlib.import_module("vsp.callee").gate.set()
    through_parent = str(Path("/src") / "other" / ".." / "vis" / "Callee.vi")
    assert module.caller(through_parent, 7, 3).difference == 4


def _start_wait_nodes() -> tuple[list, list[Wire]]:
    nodes = [
        _open_node(),
        _call_node("start", "Start Asynchronous Call"),
        _call_node("wait", "Wait On Asynchronous Call"),
    ]
    wires = _wires(
        ("fp:name", "open:path"),
        ("fp:options", "open:options"),
        ("open:ref", "start:ref_in"),
        ("fp:a", "start:a"),
        ("fp:b", "start:b"),
        ("start:ref_out", "wait:ref_in"),
        ("wait:total", "fp:total"),
        ("wait:difference", "fp:difference"),
    )
    return nodes, wires


def test_start_and_wait_on_a_call_and_collect_reference_run(package: Path) -> None:
    nodes, wires = _start_wait_nodes()
    module, source = _generate(
        package,
        nodes,
        wires,
        [
            _control("name", 0, _TEXT),
            _control("options", 1, _INT),
            _control("a", 2, _INT),
            _control("b", 3, _INT),
        ],
        [_indicator("total", 0), _indicator("difference", 1)],
        registry=[_CALLEE_VI],
    )
    assert (
        "_vi_server.start_async_call(_vi_registry, vi_reference, {8: a, 9: b})"
        in source
    )
    assert "wait_on_async_call(vi_reference)" in source
    callee = importlib.import_module("vsp.callee")
    callee.gate.set()
    result = module.caller("Callee.vi", vi_server.OPTION_CALL_AND_COLLECT, 9, 4)
    assert (result.total, result.difference) == (13, 5)
    assert callee.callers and callee.callers[-1] != threading.get_ident()


def test_start_on_a_call_and_forget_reference_returns_before_the_call_ends(
    package: Path,
) -> None:
    nodes = [_open_node(), _call_node("start", "Start Asynchronous Call")]
    wires = _wires(
        ("fp:name", "open:path"),
        ("fp:options", "open:options"),
        ("open:ref", "start:ref_in"),
        ("fp:a", "start:a"),
        ("fp:b", "start:b"),
    )
    module, source = _generate(
        package,
        nodes,
        wires,
        [
            _control("name", 0, _TEXT),
            _control("options", 1, _INT),
            _control("a", 2, _INT),
            _control("b", 3, _INT),
        ],
        [],
        registry=[_CALLEE_VI],
    )
    assert "wait_on_async_call" not in source
    callee = importlib.import_module("vsp.callee")
    module.caller("Callee.vi", 0x80, 1, 1)
    assert not callee.finished.is_set()
    callee.gate.set()
    assert callee.finished.wait(timeout=5)
    assert not vi_server._started.get(callee.callee)  # noqa: SLF001


def test_a_neighbouring_diagram_without_references_has_no_reference_imports(
    tmp_path: Path,
) -> None:
    graph, vi_name = _load(tmp_path, [], [])
    source = _source(graph, vi_name)
    assert "_vi_server" not in source and "_vi_registry" not in source


def _failing(a: int = 0) -> None:
    raise LabVIEWError(code=42, source="callee", message="boom")


def _registry(**layouts: tuple[tuple[int, ...], tuple[int, ...]]) -> ModuleType:
    """A registry whose functions are those of this module."""
    registry = ModuleType("registry")
    registry.BY_NAME = {}  # type: ignore[attr-defined]
    registry.BY_PATH = {}  # type: ignore[attr-defined]
    registry.LAYOUTS = {  # type: ignore[attr-defined]
        (__name__, name): layout for name, layout in layouts.items()
    }
    return registry


def test_wait_raises_the_error_of_the_call() -> None:
    registry = _registry(_failing=((4,), ()))
    reference = vi_server.open_vi_reference(
        registry, _failing, vi_server.OPTION_CALL_AND_COLLECT
    )
    vi_server.start_async_call(registry, reference, {4: 1})
    with pytest.raises(LabVIEWError, match="boom"):
        vi_server.wait_on_async_call(reference)


def test_a_call_to_a_vi_with_no_known_connector_pane_says_so() -> None:
    with pytest.raises(LookupError, match="connector pane of '_failing' is not known"):
        vi_server.call_by_reference(_registry(), _failing, {})


def test_an_argument_for_an_index_the_vi_has_no_input_at_says_so() -> None:
    registry = _registry(_failing=((4,), ()))
    with pytest.raises(LookupError, match="no input at connector pane index 7"):
        vi_server.call_by_reference(registry, _failing, {7: 1})
