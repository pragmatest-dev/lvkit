"""Pico Technology's LabVIEW examples (ISC license): VIs saved in LabVIEW 8.5, 9.0
and 10.0 with Call Library Function Nodes, loaded with the shared VIs of their
submodule."""

from __future__ import annotations

from pathlib import Path

import pytest

from lvkit.graph.models import ConstantNode
from lvkit.pipeline import generate_python
from tests.corpus_graphs import load_corpus_vi
from tests.samples import SAMPLES_ROOT

pytestmark = pytest.mark.needs_samples

ROOT = SAMPLES_ROOT.joinpath("picosdk-ni-labview-examples")
TRIGGER = ROOT / "ps2000a/PicoScope2000aLib/PicoScope2000aAdvancedTriggerSettings.vi"
GET_READINGS = ROOT / "usbtc08/USBTC08Lib/GetReadings.vi"
ERROR_HANDLER = ROOT / "ps2000/PicoScope2000Lib/PicoScope2000Errorhandler.vi"
STATUS = ROOT / "shared/PicoStatus.vi"


def _written(vi: Path, tmp_path: Path) -> Path:
    result = generate_python(vi, tmp_path)
    return Path(result["vi_paths"][str(vi.resolve())])


def test_a_vi_saved_in_labview_85_loads_with_the_vi_it_calls() -> None:
    graph, key = load_corpus_vi(STATUS)
    names = {node.name for node in graph.iter_nodes(key)}
    assert "Merge Errors.vi" in names, names


def test_call_library_nodes_call_the_whole_function_name() -> None:
    graph, key = load_corpus_vi(TRIGGER)
    functions = {
        node.ext_func.function
        for node in graph.iter_nodes(key)
        if getattr(node, "ext_func", None) is not None
    }
    assert "ps2000aSetTriggerChannelDirections" in functions
    assert "ps2000aSetTriggerChannelDirecti" not in functions


def test_index_array_of_a_gap_constant_generates(tmp_path: Path) -> None:
    written = _written(GET_READINGS, tmp_path)
    assert not written.name.endswith(".error.py"), written.read_text(encoding="utf-8")[
        :300
    ]


def test_an_error_codes_typedef_unbundles_into_its_fields(tmp_path: Path) -> None:
    written = _written(ERROR_HANDLER, tmp_path)
    source = written.read_text(encoding="utf-8")
    assert not written.name.endswith(".error.py"), source[:300]
    assert "len(None)" not in source


STREAMING = ROOT / "ps2000/PicoScope2000ExampleStreaming.vi"
WRITE_TDMS = ROOT / "shared/PicoWriteTDMS.vi"


def test_an_unbundle_element_stored_as_minus_one_carries_the_error_the_and_reads(
    tmp_path: Path,
) -> None:
    """Issue #243: the element names no field and has no type, so it carries the
    merged error; the And's input is recorded as an error cluster, so it reads
    the error's status."""
    source = _written(STREAMING, tmp_path).read_text(encoding="utf-8")
    assert "stores its field index as -1" not in source
    assert (
        " = (merged_error is not None and merged_error.status) and greater_or_equal\n"
    ) in source
    assert "'' and" not in source


def test_a_bundle_into_a_waveform_builds_the_value(tmp_path: Path) -> None:
    source = _written(WRITE_TDMS, tmp_path).read_text(encoding="utf-8")
    # A waveform is a nitypes AnalogWaveform.
    assert "nitypes.waveform.AnalogWaveform.from_array_1d(" in source
    assert "SimpleNamespace(t0=" not in source
    assert "A Bundle into" not in source


WRITE_BUFFER = ROOT / "shared/WriteBuffer.vi"
READ_BUFFER = ROOT / "shared/ReadBuffer.vi"
SET_ETS = ROOT / "ps5000a/PicoScope5000aLib/PicoScope5000aSetEtsTimeBuffer.vi"


def test_move_block_in_the_buffer_vis_copies_bytes_between_blocks(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import ctypes
    import importlib

    written = _written(WRITE_BUFFER, tmp_path)
    assert "ctypes.memmove" in written.read_text(encoding="utf-8")
    monkeypatch.syspath_prepend(str(written.parent.parent))
    module = importlib.import_module(f"{written.parent.name}.{written.stem}")
    block = (ctypes.c_int16 * 4)(0, 0, 0, 0)
    # three 16-bit elements of 5 copied; the size is the smaller of 6 and 8 bytes
    result = module.writebuffer([ctypes.addressof(block), 8], 3, element=5)
    assert list(block) == [5, 5, 5, 0]
    assert result.pointer_and_buffersize_out[1] == 6


def test_move_block_callers_no_longer_gap_on_it(tmp_path: Path) -> None:
    for vi in (WRITE_BUFFER, READ_BUFFER, SET_ETS):
        source = _written(vi, tmp_path).read_text(encoding="utf-8")
        assert "LabVIEW:MoveBlock" not in source, vi.name
        assert "ctypes.memmove" in source, vi.name


ADVANCED_TRIGGER_4000 = (
    ROOT / "ps4000/PicoScope4000Lib/PicoScope4000AdvancedTriggerSettings.vi"
)


def test_a_two_dimensional_array_constant_is_read_from_the_default_data() -> None:
    graph, key = load_corpus_vi(ADVANCED_TRIGGER_4000)
    rows = [[0, 0], [1, 0], [2, 0], [3, 0], [4, 0], [5, 0], [268435456, 0]]
    found = [
        node
        for node in graph.iter_nodes(key)
        if isinstance(node, ConstantNode) and node.value == str(rows)
    ]
    assert len(found) == 1
