"""Cluster To Array (primResID 1169).

NI: "Converts a cluster of elements of the same data type to a 1D array ... The
order of the elements in array is the same as the cluster order of the elements."
An anonymous cluster is a tuple and a typedef or class cluster a namespace with
one attribute per element (``type_cast._spec``), so the element order comes from
the cluster's type.

  in  index 1 = cluster
  out index 0 = array
"""

from __future__ import annotations

from lvkit.codegen.errors import CodeGenError
from lvkit.graph.models import PrimitiveNode
from lvkit.primitive_resolver import ResolvedPrimitive

from . import register_op
from .type_cast import _spec


@register_op("CLUSTER_TO_ARRAY")
def cluster_to_array(
    node: PrimitiveNode, resolved: ResolvedPrimitive
) -> dict[str, str]:
    cluster = next(
        (t for t in node.terminals if t.direction == "input" and t.index == 1), None
    )
    spec = _spec(cluster.lv_type if cluster else None)
    if not (isinstance(spec, tuple) and spec[0] == "cluster"):
        raise CodeGenError(
            f"Cluster To Array needs a cluster of known elements, got {spec!r}"
        )
    _, named, members = spec
    if not named:
        return {"array": "list(in_1)"}
    return {"array": "[" + ", ".join(f"in_1.{name}" for name, _ in members) + "]"}
