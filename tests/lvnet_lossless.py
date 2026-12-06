"""The strict losslessness check: the model rebuilt from the verbose lvnet text
equals the model built from the graph, field by field, except where
``FIELD_RULES`` explains the difference."""

from __future__ import annotations

from lvkit.graph.lvnet_named_types import lvnet_ambiguous_named_types
from lvkit.graph.netlist_compare import compare_models, unexplained
from lvkit.graph.netlist_models import NetlistModule


def assert_lossless(
    original: NetlistModule, rebuilt: NetlistModule, vi_label: str
) -> None:
    """Fail listing every difference no rule in ``FIELD_RULES`` explains."""
    errors = unexplained(
        compare_models(original, rebuilt, lvnet_ambiguous_named_types(original))
    )
    assert not errors, (
        f"lvnet round-trip found {len(errors)} unexplained field mismatch(es) "
        f"for {vi_label!r}:\n"
        + "\n".join(
            f"  - {m.path}: {m.key} ({m.detail}): {m.original} vs {m.rebuilt}"
            for m in errors
        )
    )
