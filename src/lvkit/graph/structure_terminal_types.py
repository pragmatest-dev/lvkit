"""The types LabVIEW fixes for a structure's own terminals.

A constant wired to one of these terminals states no type of its own unless it
differs from the one the terminal has. The writer (``lvnet_drives``) and the
reader (``lvnet_reconstruct_scopes``) both take the type from here.

``in N : I32``, ``in P : I32``, ``in condition : Boolean``, ``out i : I32`` and
``in timeout : I32`` are the Structure Terminal lines of
``docs/_internal/design/netlist-language.md`` §8; the Event Structure's timeout is
the millisecond count of NI's Event Structure page
(docs-be.ni.com/api/bundle/labview-api-ref/page/structures/event-structure.html).
"""

from __future__ import annotations

from ..models import LVType, LVTypeKind

_I32 = LVType(kind=LVTypeKind.PRIMITIVE, underlying_type="NumInt32")
_BOOLEAN = LVType(kind=LVTypeKind.PRIMITIVE, underlying_type="Boolean")

_FIXED_TERMINAL_TYPES: dict[str, LVType] = {
    "N": _I32,
    "P": _I32,
    "i": _I32,
    "condition": _BOOLEAN,
    "timeout": _I32,
}


def fixed_terminal_type(terminal: str) -> LVType | None:
    """The type LabVIEW gives the structure terminal named ``terminal`` (``N``,
    ``i``, ``condition``, ``timeout``), None for any other terminal."""
    return _FIXED_TERMINAL_TYPES.get(terminal)


# The name a case structure's own selector terminal is declared under (``in selector``)
# when a constant is wired to it: the type of a selector is the type of its wire.
CASE_SELECTOR_TERMINAL = "selector"
