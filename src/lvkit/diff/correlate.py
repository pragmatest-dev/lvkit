"""Correlate the same object across two versions by a ladder of keys: the shared
skeleton of the diff's "match by exact identity, then a weaker key, then add or
remove" passes (terminals, front-panel objects)."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Callable, Sequence
from typing import TypeVar

_T = TypeVar("_T")


def correlate_by_keys(
    items_a: list[_T],
    items_b: list[_T],
    key_fns: Sequence[Callable[[_T], object | None]],
) -> tuple[list[tuple[_T, _T]], list[_T], list[_T]]:
    """Correlate two item lists by a LADDER of key functions. For each key in
    order: bucket the still-unmatched B items by that key, then pop a 1:1 match
    for each still-unmatched A item sharing the key (a ``None`` key never
    matches). Later keys only see what earlier ones left. Returns
    ``(pairs, leftover_a, leftover_b)`` — the shared skeleton of every "match by
    exact identity, then fall back to a weaker key, then treat the rest as
    add/remove" pass (e.g. terminals: FP-DCO-uid then name)."""
    pairs: list[tuple[_T, _T]] = []
    rem_a, rem_b = list(items_a), list(items_b)
    for key_fn in key_fns:
        buckets: dict[object, list[_T]] = defaultdict(list)
        for tb in rem_b:
            k = key_fn(tb)
            if k is not None:
                buckets[k].append(tb)
        next_a, matched_b = [], set()
        for ta in rem_a:
            k = key_fn(ta)
            bucket = buckets.get(k) if k is not None else None
            if bucket:
                tb = bucket.pop(0)
                pairs.append((ta, tb))
                matched_b.add(id(tb))
            else:
                next_a.append(ta)
        rem_a = next_a
        rem_b = [tb for tb in rem_b if id(tb) not in matched_b]
    return pairs, rem_a, rem_b
