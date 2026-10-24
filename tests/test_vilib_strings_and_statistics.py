"""vi.lib 1D String Array to Delimited String, Space Constant and Mean.

Indices are the ones corpus callers wire: Validate Get Connections Inputs.vi wires
1D String Array to Delimited String at 11 (array) and 10 (delimiter) in, 3 out;
Create Build Specification.vi takes Space Constant from 0; Filter - Moving Point
Average.vi wires Mean at 0 (X) in, 1 (mean) and 2 (error code) out.
"""

from __future__ import annotations

import math

from tests.vilib_call import generate_call


def test_string_array_to_delimited_string() -> None:
    call = generate_call(
        "1D String Array to Delimited String.vi",
        {11: ("strings", "String[]"), 10: ("delimiter", "String")},
        {3: ("joined", "String")},
    )
    assert call.function(["a", "b", "c"], ",").joined == "a,b,c"
    assert call.function([], ",").joined == ""


def test_string_array_to_delimited_string_default_delimiter_is_tab() -> None:
    call = generate_call(
        "1D String Array to Delimited String.vi",
        {11: ("strings", "String[]")},
        {3: ("joined", "String")},
    )
    assert call.function(["a", "b"]).joined == "a\tb"


def test_space_constant() -> None:
    call = generate_call("Space Constant.vi", {}, {0: ("space", "String")})
    assert call.function().space == " "


def test_mean() -> None:
    call = generate_call(
        "Mean.vi",
        {0: ("values", "NumFloat64[]")},
        {1: ("mean", "NumFloat64"), 2: ("error", "NumInt32")},
    )
    assert call.function([1.0, 2.0, 6.0]) == (3.0, 0)
    assert math.isnan(call.function([]).mean)
