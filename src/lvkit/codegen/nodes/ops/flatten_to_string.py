"""Flatten To String (primResID 1164).

NI: converts the ``anything`` input to a flattened data string; "prepend array or
string size?" (default TRUE) controls only the top-level size, and "byte order"
(0 big-endian, 1 native, 2 little-endian; default 0) the endian format. The type
of ``anything`` (index 11) is passed to the runtime as a spec
(``lvkit.runtime.flat``). The ``type string`` output (index 2) is NI's "7.x only"
encoded type description, which the runtime does not produce, so using it raises.

  in  index  9 = byte order
  in  index 10 = prepend array or string size?
  in  index 11 = anything
  out index  2 = type string (7.x only)
  out index  3 = data string
"""

from __future__ import annotations

from lvkit.graph.models import PrimitiveNode
from lvkit.primitive_resolver import ResolvedPrimitive

from . import register_op
from .type_cast import _spec


@register_op("FLATTEN_TO_STRING")
def flatten_to_string(
    node: PrimitiveNode, resolved: ResolvedPrimitive
) -> dict[str, str]:
    anything = next(
        (t for t in node.terminals if t.direction == "input" and t.index == 11), None
    )
    spec = _spec(anything.lv_type if anything else None)
    return {
        "error_out": "None",
        "type_string": "_lv.unsupported('Flatten To String type string output')",
        "data_string": f"_lv.flatten_to_string(in_11, {spec!r}, in_9, in_10)",
    }
