"""An unwired input line is ``unwired`` (the type's empty value or no known value)
or ``unwired ; default <value>``; ``=`` always means connected (lvnet §4). The
neighbours (a connected line, a malformed clause) read as before."""

from __future__ import annotations

import pytest

from lvkit.graph.lvnet_parse import LvnetParseError, parse_lvnet
from lvkit.graph.netlist_models import DefaultValue, UnknownDefault
from lvkit.graph.render_lvnet import lvnet_unwired_trailing
from lvkit.models import LVType, LVTypeKind
from lvkit.terminal_default import DefaultBehavior

_I32 = LVType(kind=LVTypeKind.PRIMITIVE, underlying_type="NumInt32")
_STRING = LVType(kind=LVTypeKind.PRIMITIVE, underlying_type="String")

_TEXT = """vi 'T.vi':
  block-diagram:
    function 'Add'#1:
      in 'x' : I32 {clause}
      out 'sum' : I32
"""


def _terminal(clause: str):
    parsed = parse_lvnet(_TEXT.format(clause=clause))
    return parsed.body[0].terminals[0]


def test_the_empty_value_is_bare_and_an_unknown_value_is_a_question_mark() -> None:
    assert lvnet_unwired_trailing(DefaultValue("0", "I32", _I32)) == "unwired"
    unknown = DefaultValue(UnknownDefault.UNKNOWN, "TestCase.lvclass")
    assert lvnet_unwired_trailing(unknown) == "unwired ; default ?"


def test_another_value_and_a_behaviour_follow_default() -> None:
    assert (
        lvnet_unwired_trailing(DefaultValue("7", "I32", _I32)) == "unwired ; default 7"
    )
    rest = DefaultValue(DefaultBehavior.REST, "String", _STRING)
    assert lvnet_unwired_trailing(rest) == 'unwired ; default-behavior "rest"'


@pytest.mark.parametrize(
    "clause",
    [
        "unwired",
        "unwired ; default 7",
        'unwired ; default-behavior "rest"',
        "unwired ; default ?",
    ],
)
def test_the_clause_reads_back_as_written(clause: str) -> None:
    line = _terminal(clause)
    assert line.driver is None
    assert line.default == clause


def test_a_connected_line_is_not_unwired() -> None:
    line = _terminal("= a")
    assert line.driver == "a"
    assert line.default is None


@pytest.mark.parametrize("clause", ["unwired = a", "unwired ; inverted x", "unwired 7"])
def test_text_after_unwired_other_than_a_default_note_is_an_error(clause: str) -> None:
    with pytest.raises(LvnetParseError):
        _terminal(clause)
