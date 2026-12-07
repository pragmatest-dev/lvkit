"""Which terminals of a node are the object it acts on and which are its rows
(spec §7), from the roles the file stores on its terminals.

A Bundle or Unbundle By Name, an Event Data or Event Filter Node and the In Place
Element Structure's border nodes store a role, ``agg`` or ``list``, on their
terminals. On a cluster node every terminal has one: ``agg`` is a cluster the node
bundles into or unbundles and ``list`` one of its rows. On an array or map border
node the array or map is the one terminal with no role, and every other terminal
(the element or value, the index or key, …) is one of its rows.
"""

from __future__ import annotations

from collections.abc import Iterable

from ..models import Terminal

_AGG = "agg"
_LIST = "list"


def object_and_rows(
    terminals: Iterable[Terminal],
) -> tuple[tuple[int, ...], tuple[int, ...]] | None:
    """``(object positions, row positions)`` of a node's terminals, each in index
    order, or ``None`` when the roles name no rows or fit neither layout:

    - every terminal has a role: the object is the ``agg`` terminals and the rows
      the ``list`` ones;
    - exactly one terminal has none (the array or map): that one is the object and
      every other terminal is a row.
    """
    by_index = {t.index: t.nmux_role for t in terminals}
    unmarked = sorted(i for i, role in by_index.items() if role is None)
    if not unmarked:
        objects = sorted(i for i, role in by_index.items() if role == _AGG)
        rows = sorted(i for i, role in by_index.items() if role == _LIST)
    elif len(unmarked) == 1:
        objects = unmarked
        rows = sorted(i for i in by_index if i != unmarked[0])
    else:
        return None
    if not rows or not objects:
        return None
    return tuple(objects), tuple(rows)
