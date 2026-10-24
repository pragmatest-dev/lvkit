"""NI Mean VI, as NI's public page describes it (labview-api-ref,
``vi-lib/analysis/baseanly-llb/mean-dbl-vi.html``)."""

from __future__ import annotations

import math
from collections.abc import Sequence


def mean(x: Sequence[float] | Sequence[complex]) -> float | complex:
    """The mean of the values in the input sequence ``x``: their sum divided by
    how many there are. An empty sequence has a mean of NaN."""
    if len(x) == 0:
        return math.nan
    return sum(x) / len(x)
