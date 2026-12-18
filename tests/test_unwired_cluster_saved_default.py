"""An unwired cluster input takes the cluster's saved default, not its type's:
a ``Maximum Time`` field saved as 10000 stays 10000 when the caller omits the
cluster."""

from __future__ import annotations

import ast
import types

from lvkit.codegen.input_default import build_input_defaults
from lvkit.models import ClusterField, FPTerminal, LVType, LVTypeKind

_I32 = LVType(kind=LVTypeKind.PRIMITIVE, underlying_type="NumInt32")
_CLUSTER = LVType(
    kind=LVTypeKind.CLUSTER,
    fields=[ClusterField(name="Maximum Time (10000ms)", type=_I32)],
)


def test_an_unwired_cluster_input_uses_its_saved_default() -> None:
    inp = FPTerminal(
        default_structured=[10000],
        id="fp_d0",
        index=0,
        direction="input",
        name="Waveform Fetch",
        lv_type=_CLUSTER,
        default_value="(10000)",
        is_public=True,
        fp_dco_uid="d0",
    )
    ctx = types.SimpleNamespace(
        constant_expression=lambda constant: "(10000,)", gaps=[]
    )
    (stmt,) = build_input_defaults(
        [inp],
        {"fp_d0": "waveform_fetch"},
        ctx,  # type: ignore[arg-type]
    )
    assert ast.unparse(ast.fix_missing_locations(stmt)) == (
        "if waveform_fetch is None:\n    waveform_fetch = (10000,)"
    )
