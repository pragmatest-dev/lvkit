"""A Shared Variable is a module-level name in the package's
``shared_variables`` module; the VIs that name it read and write that name."""

from __future__ import annotations

import importlib
import sys
from pathlib import Path

import pytest

from lvkit.codegen.builder import build_module
from lvkit.codegen.errors import CodeGenError
from lvkit.codegen.package_modules import PackageModules
from lvkit.graph.models import (
    SharedVariableLibrary,
    SharedVariableNode,
    VIContext,
    Wire,
)
from lvkit.models import FPTerminal, LVType, LVTypeKind, SharedVariableKind, Terminal
from lvkit.pipeline import create_import_resolver
from tests.helpers import build_graph

INT = LVType(kind=LVTypeKind.PRIMITIVE, underlying_type="NumInt32")
LIBRARY = SharedVariableLibrary(
    qualified_name="Shared.lvlib",
    kind=SharedVariableKind.SINGLE_PROCESS,
    persistent_id="1",
)


def _fp(tid: str, index: int, name: str, direction: str) -> FPTerminal:
    return FPTerminal(
        id=tid,
        index=index,
        direction=direction,
        name=name,
        is_public=True,
        is_indicator=direction == "output",
        lv_type=INT,
    )


def _node(vi: str, write: bool, library: SharedVariableLibrary | None = LIBRARY):
    value = Terminal(
        id="sv:value", index=0, direction="input" if write else "output", lv_type=INT
    )
    stamp = Terminal(id="sv:stamp", index=3, direction="output")
    return SharedVariableNode(
        id="sv",
        vi_path=vi,
        name="Shared Variable",
        variable_name="Counter",
        library=library,
        is_write=write,
        terminals=[value] if write else [value, stamp],
    )


def writer() -> tuple[str, VIContext, SharedVariableNode]:
    name = "Writer.vi"
    context = VIContext(
        name=name,
        inputs=[_fp("in:value", 0, "value", "input")],
        data_flow=[
            Wire.from_terminals(from_terminal_id="in:value", to_terminal_id="sv:value")
        ],
    )
    return name, context, _node(name, write=True)


def reader() -> tuple[str, VIContext, SharedVariableNode]:
    name = "Reader.vi"
    context = VIContext(
        name=name,
        outputs=[
            _fp("out:value", 0, "value", "output"),
            _fp("out:stamp", 1, "stamp", "output"),
        ],
        data_flow=[
            Wire.from_terminals(
                from_terminal_id="sv:value", to_terminal_id="out:value"
            ),
            Wire.from_terminals(
                from_terminal_id="sv:stamp", to_terminal_id="out:stamp"
            ),
        ],
    )
    return name, context, _node(name, write=False)


def generate(vi, resolver=None) -> str:
    name, context, node = vi
    graph = build_graph(context, name, [node])
    return build_module(context, name, import_resolver=resolver, graph=graph)


@pytest.fixture
def imported(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.syspath_prepend(str(tmp_path))
    yield importlib.import_module
    for name in [m for m in sys.modules if m == "pkg" or m.startswith("pkg.")]:
        del sys.modules[name]


def test_a_write_in_one_vi_is_read_in_another(tmp_path: Path, imported) -> None:
    root = tmp_path / "pkg"
    root.mkdir()
    (root / "__init__.py").write_text("")
    modules = PackageModules()
    paths = {"Writer.vi": root / "writer.py", "Reader.vi": root / "reader.py"}
    sources = {}
    for module, vi in (("writer", writer()), ("reader", reader())):
        resolver = create_import_resolver(
            "pkg", root, paths, root / f"{module}.py", package_modules=modules
        )
        sources[module] = generate(vi, resolver)
        (root / f"{module}.py").write_text(sources[module])
    assert [p.name for p in modules.write(root)] == ["shared_variables.py"]
    assert (root / "shared_variables.py").read_text() == (
        "from __future__ import annotations\n"
        "from typing import Any\n"
        "sharedlvlib_counter: Any = 0\n"
        "sharedlvlib_counter_timestamp: float = 0.0"
    )
    assert (
        "from . import shared_variables as shared_variables_module\n"
        in sources["writer"]
    )
    assert "shared_variables_module.sharedlvlib_counter = value\n" in sources["writer"]
    assert (
        "shared_variables_module.sharedlvlib_counter_timestamp = time.time()"
        in sources["writer"]
    )
    assert (
        "counter = shared_variables_module.sharedlvlib_counter\n" in sources["reader"]
    )
    assert "lvkit" not in sources["writer"] + sources["reader"]

    before = imported("pkg.reader").reader()
    assert (before.value, before.stamp) == (0, 0.0)
    imported("pkg.writer").writer(5)
    after = imported("pkg.reader").reader()
    assert after.value == 5
    assert after.stamp > 0.0


def test_a_variable_with_no_library_stops_generation() -> None:
    name, context, _ = writer()
    with pytest.raises(CodeGenError, match="records no library"):
        generate((name, context, _node(name, write=True, library=None)))


def test_a_variable_needs_a_package() -> None:
    with pytest.raises(CodeGenError, match="no generated package"):
        generate(writer())
