"""A subVI call's unused connector-pane slots (spec §3, §7a): the ``uses:`` entry of
the callee states ``pattern=<id>``, the pattern the calling VI recorded for its
calls, and the reader rebuilds the unwired ``Void`` input of every slot of that
pattern a call does not write."""

from __future__ import annotations

from pathlib import Path

import pytest

from lvkit.graph import load_vi_by_path
from lvkit.graph.lvnet_parse import LvnetParseError, parse_lvnet
from lvkit.graph.lvnet_reconstruct import LvnetReconstructError, reconstruct_module
from lvkit.graph.models import VINode
from lvkit.graph.netlist import build_netlist_from_graph, render_lvnet
from lvkit.graph.netlist_call_patterns import entry_patterns
from lvkit.graph.netlist_models import NetlistInstance, NetlistModule
from lvkit.load_mode import LoadMode
from tests.lvnet_lossless import assert_lossless
from tests.samples import SAMPLES_ROOT

_LINE_CONFIGURATION = (
    SAMPLES_ROOT / "DCAF-DAQModule/source/editor node/Line Configuration Dialog.vi"
)
_PICO_RUN_BLOCK = (
    SAMPLES_ROOT
    / "picosdk-ni-labview-examples/ps4000/PicoScope4000Lib/PicoScope4000RunBlock.vi"
)


def _verbose(path: Path) -> tuple[NetlistModule, str]:
    graph, vi = load_vi_by_path(path, LoadMode.MINIMAL, layout=False)
    module = build_netlist_from_graph(graph, vi)
    return module, render_lvnet(module, display_name=path.name, verbose=True)


def _entry(text: str, identity: str) -> str:
    return next(
        line.strip()
        for line in text.splitlines()
        if line.strip().startswith(f"subvi '{identity}' with (")
    )


@pytest.mark.needs_samples
def test_a_missing_callee_states_the_pattern_its_calls_record() -> None:
    module, text = _verbose(_LINE_CONFIGURATION)
    assert _entry(text, "Clear Errors.vi") == (
        'subvi \'Clear Errors.vi\' with (path="<vilib>/Utility/error.llb/'
        'Clear Errors.vi", missing=True, pattern=4812)'
    )
    assert _entry(text, "DCAF UI Elements.lvlib:Open VI as Dialog.vi").endswith(
        "missing=True, pattern=4815)"
    )
    rebuilt = reconstruct_module(parse_lvnet(text))
    assert_lossless(module, rebuilt, _LINE_CONFIGURATION.name)
    assert render_lvnet(rebuilt, display_name="x", verbose=True) == render_lvnet(
        module, display_name="x", verbose=True
    )


@pytest.mark.needs_samples
def test_a_found_callee_states_its_pattern_and_its_calls_rebuild() -> None:
    module, text = _verbose(_LINE_CONFIGURATION)
    entry = _entry(
        text, "Daqmx Module editor node.lvclass:Measurement Type to Channel Info.vi"
    )
    assert entry.endswith('path="./Measurement Type to Channel Info.vi", pattern=4829)')
    assert_lossless(module, reconstruct_module(parse_lvnet(text)), "x")


@pytest.mark.needs_samples
def test_a_call_made_before_its_callee_changed_round_trips() -> None:
    """PicoScope4000RunBlock.vi records Void at two slots the callee now uses."""
    module, text = _verbose(_PICO_RUN_BLOCK)
    assert _entry(text, "PicoErrorHandler2.vi").endswith("pattern=4815)")
    assert_lossless(module, reconstruct_module(parse_lvnet(text)), "x")


_DOCUMENT = """vi 'T.vi':
  uses:
    subvi 'Sub.vi' with (path="./Sub.vi", pattern=4812)
  front-panel:
    pattern 4815
  block-diagram:
    subvi 'Sub.vi'#10 with ({settings}):
      out 'y'@0 : I32
      in 'x'@3 : I32 unwired ; default 0
"""


def _call(settings: str = 'label="Sub.vi", label-visible=False') -> NetlistInstance:
    module = reconstruct_module(
        parse_lvnet(_DOCUMENT.format(settings=settings))
    )
    (call,) = [i for i in module.body if isinstance(i, NetlistInstance)]
    return call


def test_the_reader_adds_an_unwired_void_input_at_every_slot_the_call_omits() -> None:
    call = _call()
    assert call.pattern == 4812
    assert [
        (b.index, b.lv_type and b.lv_type.type_descriptor(), b.net, b.name)
        for b in call.inputs
    ] == [
        (1, "Void", None, None),
        (2, "Void", None, None),
        (3, "I32", None, "x"),
        (4, "Void", None, None),
        (5, "Void", None, None),
        (6, "Void", None, None),
        (7, "Void", None, None),
    ]
    assert [o.net.index for o in call.outputs] == [0]


def test_a_call_that_states_its_own_pattern_is_read_against_it() -> None:
    call = _call('label="Sub.vi", label-visible=False, pattern=4804')
    assert call.pattern == 4804
    assert [b.index for b in call.inputs] == [1, 2, 3]


def test_entries_of_one_identity_with_different_patterns_are_ambiguous() -> None:
    text = _DOCUMENT.replace(
        '    subvi \'Sub.vi\' with (path="./Sub.vi", pattern=4812)\n',
        '    subvi \'Sub.vi\' with (path="./Sub.vi", pattern=4812)\n'
        '    subvi \'Sub.vi\' with (path="./Sub.vi", pattern=4815)\n',
    ).format(settings='label="Sub.vi", label-visible=False')
    with pytest.raises(LvnetReconstructError, match="state different patterns"):
        reconstruct_module(parse_lvnet(text))


def test_only_a_subvi_entry_has_a_pattern() -> None:
    text = "vi 'T.vi':\n  uses:\n    type-def 'A.ctl' with (pattern=4812)\n"
    with pytest.raises(LvnetParseError, match="only a subvi entry has a pattern"):
        parse_lvnet(text + "  front-panel:\n    pattern 4815\n  block-diagram:\n")


def test_the_entry_takes_the_pattern_of_the_call_with_the_lowest_uid() -> None:
    calls = [
        VINode(id="T::20", vi_path="T.vi", name="Sub.vi", connector_pattern_id=4815),
        VINode(id="T::3", vi_path="T.vi", name="Sub.vi", connector_pattern_id=4812),
    ]

    class _Graph:
        def iter_nodes(self, vi_name: str) -> list[VINode]:
            return calls

        def call_qualified_name(self, node: VINode) -> str | None:
            return None

    assert entry_patterns(_Graph(), "T.vi") == {"Sub.vi": 4812}  # type: ignore[arg-type]
