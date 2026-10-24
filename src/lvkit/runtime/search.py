"""NI vi.lib Search Unsorted 1D Array, as NI's public page describes it
(labview-api-ref, ``vi-lib/array/search-unsorted-1d-array-vim.html``)."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from typing import Any


def search_unsorted_1d_array(
    array: Sequence[Any],
    element: Any,
    start_index: int = 0,
    equals_function: Callable[[Any, Any], bool] | None = None,
) -> int:
    """The index of the first item of ``array`` at or after ``start_index`` that
    equals ``element``, or -1 when none does. The search is linear and stops at
    the first match. A negative ``start_index`` starts at 0. Items compare with
    ``==`` unless ``equals_function`` is given."""
    for index in range(max(start_index, 0), len(array)):
        item = array[index]
        same = (
            item == element
            if equals_function is None
            else equals_function(item, element)
        )
        if same:
            return index
    return -1
