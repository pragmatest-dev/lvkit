"""Tests for constant attribution to structure frames.

LabVIEW diagram constants wired inside a case/sequence frame carry an sRN
boundary node as their terminal parent. Graph construction stamps the
constant graph node with the containing structure + frame so describe and
diff can position it (instead of reporting an "(empty)" frame and a flat,
position-less "a constant appeared").
"""

from __future__ import annotations

import pytest

from lvkit.graph.core import InMemoryVIGraph
from lvkit.graph.describe import (
    _const_type_str,
    _describe_constant_line,
)
from lvkit.graph.loading import LoadMode
from lvkit.graph.lvnet_object_values import error_cluster_text
from lvkit.graph.models import Constant
from lvkit.graph.op_walk import _const_value_str
from lvkit.models import LVType
from tests.helpers import error_cluster_type, vi_key
from tests.samples import SAMPLES_ROOT

IN_VI = SAMPLES_ROOT.joinpath("lv-flex-channel-examples/DAQmx AO/DAQ AO.vi")


def _error_cluster_type() -> LVType:
    return error_cluster_type()


def _error_const(
    *,
    parent: str | None = None,
    frame: str | None = None,
    value: str = "{'status': True, 'code': 17, 'source': 'bad'}",
) -> Constant:
    return Constant(
        id="vi::261",
        value=value,
        lv_type=_error_cluster_type(),
        parent=parent,
        frame=frame,
    )


# ── Error-cluster formatting ─────────────────────────────────────────────


class TestErrorClusterFormatting:
    def test_type_label_is_error_cluster(self):
        assert _const_type_str(_error_const()) == "Error"

    def test_value_renders_code_and_source(self):
        out = _const_value_str(
            _error_const(value="{'status': True, 'code': 17, 'source': 'Mean'}")
        )
        assert out == "{'status': True, 'code': 17, 'source': 'Mean'}"

    def test_value_accepts_dict(self):
        out = error_cluster_text({"status": True, "code": 42, "source": "boom"})
        assert out == "{'status': True, 'code': 42, 'source': 'boom'}"

    def test_no_error_value(self):
        out = error_cluster_text({"status": False, "code": 0, "source": ""})
        assert out == "{'status': False, 'code': 0, 'source': ''}"

    def test_constant_line_shows_the_cluster(self):
        line = _describe_constant_line(_error_const())
        assert "Error" in line
        assert "{'status': True, 'code': 17, 'source': 'bad'}" in line


# ── Real-VI construction: constants get attributed to frames ─────────────


class TestConstructionAttribution:
    @pytest.mark.needs_samples
    def test_in_vi_has_frame_attributed_constants(self):
        graph = InMemoryVIGraph()
        graph.load_vi(str(IN_VI), mode=LoadMode.NONE)
        vi_name = vi_key(graph, IN_VI.name)

        consts = graph.get_constants(vi_name)
        attributed = [c for c in consts if c.parent is not None]

        assert attributed, "expected at least one frame-nested constant in In.vi"
        # Every attributed constant must name both a parent structure and a
        # frame key (so position is recoverable).
        for c in attributed:
            assert c.parent
            assert c.frame is not None
