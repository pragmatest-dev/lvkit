"""The scalar type tables list the type names that come from one name set
(``BOOLEAN_TYPE_NAMES``, ``STRING_TYPE_NAMES``, ...) in sorted order, so a
reader that takes the first name for a descriptor (``TF``, ``String``) gets the
same one in every process, whatever the hash seed."""

from __future__ import annotations

import pytest

from lvkit.graph.lvnet_parse import ParsedTypeDef
from lvkit.graph.lvnet_reconstruct import _scalar_named_type
from lvkit.lv_type_codes import (
    BOOLEAN_TYPE_NAMES,
    COMPLEX_TYPE_NAMES,
    REAL_FLOAT_TYPE_NAMES,
    STRING_TYPE_NAMES,
)
from lvkit.models import _LV_TO_PYTHON_TYPE, SCALAR_TYPE_DESCRIPTOR

_SETS = (
    BOOLEAN_TYPE_NAMES,
    STRING_TYPE_NAMES,
    REAL_FLOAT_TYPE_NAMES,
    COMPLEX_TYPE_NAMES,
)


@pytest.mark.parametrize("table", [SCALAR_TYPE_DESCRIPTOR, _LV_TO_PYTHON_TYPE])
def test_a_name_sets_entries_are_in_sorted_order(table: dict[str, str]) -> None:
    """Names of one set that share one descriptor are listed in sorted order."""
    for names in _SETS:
        for descriptor in {table[name] for name in names if name in table}:
            listed = [n for n in table if n in names and table[n] == descriptor]
            assert listed == sorted(listed)


def test_a_boolean_typedef_reads_back_as_boolean() -> None:
    lv_type = _scalar_named_type("Flag", ParsedTypeDef(def_text="TF"))
    assert lv_type is not None
    assert lv_type.underlying_type == "Boolean"
