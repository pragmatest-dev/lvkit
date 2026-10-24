"""vi.lib System Exec and Color to RGB.

The indices are the ones corpus callers wire: Read Environment Variable.vi wires
System Exec at 6 (wait until completion), 11 (command line), 8 in and takes the
standard output from 3; the connector pane also has 9 (working directory, the
only Path), 10 (standard input), 5 (the only unsigned number), 7 (run minimized),
2 (standard error) and 1 (return code, the only signed number). Get Grayscale
Value.vi weights Color to RGB outputs 2, 3, 4 with 0.21, 0.72, 0.07 (R, G, B).
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

from tests.vilib_call import call_graph, generate_call

_EXEC_OUTPUTS = {3: ("out", "String"), 2: ("err", "String"), 1: ("code", "NumInt32")}
_COLOR_OUTPUTS = {
    1: ("resolved", "NumUInt32"),
    2: ("r", "NumUInt8"),
    3: ("g", "NumUInt8"),
    4: ("b", "NumUInt8"),
}

posix_only = pytest.mark.skipif(sys.platform == "win32", reason="uses sh")


@posix_only
def test_system_exec_runs_and_captures() -> None:
    call = generate_call(
        "System Exec.vi",
        {
            11: ("command", "String"),
            6: ("wait", "Boolean"),
            10: ("stdin", "String"),
            9: ("directory", "Path"),
        },
        _EXEC_OUTPUTS,
    )
    result = call.function("echo hello; echo oops >&2; exit 3", True, "", None)
    assert (result.out, result.err, result.code) == ("hello\n", "oops\n", 3)
    piped = call.function("cat", True, "from stdin", None)
    assert piped.out == "from stdin"
    assert call.function("true", False, "", None) == ("", "", 0)


@posix_only
def test_system_exec_working_directory(tmp_path: Path) -> None:
    call = generate_call(
        "System Exec.vi",
        {11: ("command", "String"), 9: ("directory", "Path")},
        _EXEC_OUTPUTS,
    )
    assert call.function("pwd", tmp_path).out == f"{tmp_path}\n"


@posix_only
def test_system_exec_unwired_inputs_wait_for_completion() -> None:
    call = generate_call("System Exec.vi", {11: ("command", "String")}, _EXEC_OUTPUTS)
    assert call.function("echo done").out == "done\n"


def test_system_exec_pane(tmp_path: Path) -> None:
    from lvkit.graph.netlist import build_netlist_from_graph
    from lvkit.graph.render_lvnet import render_lvnet

    graph, name = call_graph(
        tmp_path,
        ["<vilib>", "platform", "system.llb", "System Exec.vi"],
        {6: "Boolean", 11: "String", 8: "Cluster"},
        {3: "String", 0: "Cluster"},
    )
    text = render_lvnet(build_netlist_from_graph(graph, name), verbose=True)
    assert 'in   11 : String  default ""' in text
    assert "in   6  : TF" in text
    assert "out  3  : String" in text


def test_color_to_rgb() -> None:
    call = generate_call(
        "Color to RGB.vi",
        {0: ("color", "NumUInt32")},
        _COLOR_OUTPUTS,
    )
    assert call.function(0x4A7DB4) == (0x4A7DB4, 0x4A, 0x7D, 0xB4)
    assert call.function(0) == (0, 0, 0, 0)
    assert call.function(0xFFFFFF) == (0xFFFFFF, 255, 255, 255)


def test_color_to_rgb_rejects_a_system_color() -> None:
    call = generate_call("Color to RGB.vi", {0: ("color", "NumUInt32")}, _COLOR_OUTPUTS)
    with pytest.raises(ValueError, match="system color"):
        call.function(0x01000005)
