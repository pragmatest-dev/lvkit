"""The whole-VI golden of spec §16: ``Empty 1D Array (Boolean)__ogtk.vi`` written
in verbose and in terse, line by line (the free label's text is the OpenG licence,
so only its two ends are compared)."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from lvkit.graph import load_vi_by_path
from lvkit.graph.lvnet_parse import parse_lvnet
from lvkit.graph.lvnet_reconstruct import reconstruct_module
from lvkit.graph.netlist import build_netlist_from_graph, render_lvnet
from lvkit.load_mode import LoadMode
from tests.lvnet_lossless import assert_lossless

pytestmark = pytest.mark.usefixtures("pinned_text_encoding")

_VI = Path(
    ".lvkit/cache/samples/OpenG/extracted/File Group 0/user.lib/_OpenG.lib/array/"
    "array.llb/Empty 1D Array (Boolean)__ogtk.vi"
)
_NAME = "Empty 1D Array (Boolean)__ogtk.vi"
_DESCRIPTION = (
    'description "Returns TRUE if Array is empty (any dimension has length equal '
    'zero). Otherwise, this function returns FALSE."'
)
_LABEL_START = (
    '    free-label#42 with (text="Empty Array.vi\\n\\nReturns TRUE if Array is empty'
)
_LABEL_END = '### BSD License End ###")'

_VERBOSE_HEAD = [
    f"vi '{_NAME}' with (language=0, text-encoding=\"cp1252\"):",
    f"  {_DESCRIPTION}",
    "  front-panel:",
    "    pattern 4820",
    "    in 'Array'#12@2 : Array{Boolean} required with (class=Array, element-class=Boolean, "  # noqa: E501
    "terminal=#66)",
    "    out 'Empty Array?'#8@7 : Boolean with (class=Boolean, "
    "terminal=#56)",
]
_TERSE_HEAD = [
    f"vi '{_NAME}':",
    f"  {_DESCRIPTION}",
    "  front-panel:",
    "    in 'Array'@2 : Array{Boolean} required",
    "    out 'Empty Array?'@7 : Boolean",
]
_VERBOSE_DIAGRAM = [
    "  block-diagram:",
    "    function 'Array Size'#73 with (primitive-id=1809):",
    "      out 'size(s)'@0 : I32",
    "      in 'array'@1 : Array{Boolean} = front-panel::'Array'",
    "    function 'Equal To 0?'#59 with (primitive-id=1113):",
    "      out 'x = 0?'@0 : Boolean",
    "      in 'x'@1 : I32 = 'Array Size'#73::'size(s)'",
    "    front-panel::'Empty Array?' = 'Equal To 0?'#59::'x = 0?'",
]
_TERSE_DIAGRAM = [
    re.sub(r"(?<=')@\d+", "", line)
    .replace(" with (primitive-id=1809)", "")
    .replace(" with (primitive-id=1113)", "")
    for line in _VERBOSE_DIAGRAM
]


@pytest.fixture(scope="module")
def module():  # type: ignore[no-untyped-def]
    if not _VI.exists():
        pytest.skip("OpenG sample corpus not present")
    graph, vi_name = load_vi_by_path(_VI, LoadMode.MINIMAL, layout=False)
    return build_netlist_from_graph(graph, vi_name)


def _split(text: str, head_lines: int) -> tuple[list[str], str, list[str]]:
    lines = text.splitlines()
    return lines[:head_lines], lines[head_lines], lines[head_lines + 1 :]


@pytest.mark.needs_samples
def test_verbose_text_is_the_spec_golden(module) -> None:  # type: ignore[no-untyped-def]
    text = render_lvnet(module, display_name=_NAME, verbose=True)
    head, label, rest = _split(text, len(_VERBOSE_HEAD))
    assert head == _VERBOSE_HEAD
    assert label.startswith(_LABEL_START) and label.endswith(_LABEL_END)
    assert rest == _VERBOSE_DIAGRAM


@pytest.mark.needs_samples
def test_terse_text_is_the_spec_golden(module) -> None:  # type: ignore[no-untyped-def]
    text = render_lvnet(module, display_name=_NAME)
    head, label, rest = _split(text, len(_TERSE_HEAD))
    assert head == _TERSE_HEAD
    assert label.startswith(_LABEL_START) and label.endswith(_LABEL_END)
    assert rest == _TERSE_DIAGRAM


@pytest.mark.needs_samples
def test_verbose_text_reads_back_to_the_same_model(module) -> None:  # type: ignore[no-untyped-def]
    text = render_lvnet(module, display_name=_NAME, verbose=True)
    assert_lossless(module, reconstruct_module(parse_lvnet(text)), _NAME)
