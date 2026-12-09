"""The verbose JSON reads back to the model it was written from, field by field.

``validate_json(dump_json(module, verbose))`` must equal ``module``
(``netlist_compare.compare_models``), on the corpus VIs the lvnet round trip uses.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from lvkit.graph.json_record import VERBOSE
from lvkit.graph.netlist import NetlistModule, build_netlist_from_graph
from lvkit.graph.netlist_json import NETLIST, netlist_from_json, netlist_to_dict
from tests.lvnet_lossless import assert_lossless
from tests.test_lvnet_roundtrip import _ROUND_TRIP_CASES, _load


@pytest.mark.needs_samples
@pytest.mark.parametrize("vi_path", _ROUND_TRIP_CASES)
def test_verbose_json_reads_back_to_the_same_model(vi_path: Path) -> None:
    loaded = _load(vi_path)
    if loaded is None:
        pytest.skip(f"sample corpus VI not present: {vi_path}")
    graph, vi_name = loaded
    module: NetlistModule = build_netlist_from_graph(graph, vi_name)
    data = NETLIST.dump_json(module, by_alias=True, context={VERBOSE: True})
    assert_lossless(module, netlist_from_json(data), vi_path.name)


def test_terse_json_is_the_verbose_json_less_its_verbose_only_keys() -> None:
    module = NetlistModule(vi_name="m.vi", inputs=[], outputs=[], body=[])
    terse = netlist_to_dict(module)
    verbose = netlist_to_dict(module, verbose=True)
    assert set(terse) <= set(verbose)
    assert {k: v for k, v in verbose.items() if k in terse} == terse
