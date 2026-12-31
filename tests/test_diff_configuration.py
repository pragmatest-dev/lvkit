"""The diff of a node's stored configuration: an Input Node's settings and an Express
VI call's control values are compared one by one, and the node's row and JSON detail
say only what changed."""

# ruff: noqa: F811

from __future__ import annotations

from collections.abc import Callable

import pytest

from lvkit.diff.configuration import configuration_changes
from lvkit.graph.diff import diff_to_dict, format_diff
from lvkit.graph.express_vi import ExpressConfiguration, ExpressControl
from lvkit.graph.models import VINode
from lvkit.graph.node_configuration import (
    ConfiguredField,
    NodeConfiguration,
    node_configuration,
)
from lvkit.graph.timed_structure import DataNodeState
from lvkit.models import ClusterField, LVType, LVTypeKind, TimingField
from tests.error_diagrams import ErrorViews, Project, Vi, project  # noqa: F401
from tests.timed_codegen_diagrams import (
    I32,
    F,
    shown,
    states_by_vi,
    timed_loop,
    timing_state,
)

_BEFORE, _AFTER = "Before.vi", "After.vi"

_TERMINAL = '<SL__arrayElement class="term"'

Edit = Callable[[Vi], None]


def _views(project: Project, name: str, build: Edit) -> ErrorViews:
    vi = Vi(name)
    build(vi)
    project.add(vi)
    return project.views(name)


def _loop(*specs: tuple) -> Edit:
    return lambda vi: timed_loop(vi, input=list(specs)) and None


def _loop_hiding_period(vi: Vi) -> None:
    """The loop of ``_loop(shown(F.PERIOD, I32))``, with the same uids, whose Input
    Node does not show Period."""
    timed_loop(vi, input=[shown(F.PERIOD, I32)])
    node = vi.root.nodes[0]
    start = node.rindex('<SL__arrayElement class="term"')
    end = node.index("</termList>")
    vi.root.nodes[0] = (node[:start] + node[end:]).replace(
        '<termList elements="2">', '<termList elements="1">'
    )


def _hex(text: str) -> str:
    return text.encode().hex().upper()


def _named(vi: Vi, *fields: TimingField) -> None:
    """Give every terminal that shows one of ``fields`` its name."""
    for field in fields:
        shown_field = f"<id>{_hex(str(int(field)))}</id>"
        name = f"<englishName>{_hex(field.name)}</englishName>"
        vi.root.nodes[:] = [
            node.replace(shown_field, shown_field + name) for node in vi.root.nodes
        ]


def _loop_with_a_setting_shown_above(is_shown: bool) -> Edit:
    """An Input Node with Period wired from ``a.vi`` and Mode from ``b.vi``, and with
    ``is_shown`` Source Name above them; the uids are the same either way."""

    def build(vi: Vi) -> None:
        values = {n: vi.subvi(n, v=(0, I32, True))["v"] for n in ("a.vi", "b.vi")}
        fields = (F.SOURCE_NAME, F.PERIOD, F.MODE)
        timed = timed_loop(vi, input=[shown(field, I32) for field in fields])
        vi.wire(values["a.vi"], timed.input[int(F.PERIOD)])
        vi.wire(values["b.vi"], timed.input[int(F.MODE)])
        _named(vi, *fields)
        if not is_shown:
            (at,) = [i for i, n in enumerate(vi.root.nodes) if _hex("MODE") in n]
            head, _timing, _source, *rest = vi.root.nodes[at].split(_TERMINAL)
            vi.root.nodes[at] = _TERMINAL.join([head, _timing, *rest]).replace(
                '<termList elements="4">', '<termList elements="3">'
            )

    return build


def _wired_loops(
    field: TimingField, source: str | None = "a.vi", *, loops: int = 1
) -> Edit:
    """``loops`` Timed Loops whose Input Node shows ``field``, wired from the subVI
    ``source`` (``None``: not wired); the uids are the same for every field and
    source."""

    def build(vi: Vi) -> None:
        values = {n: vi.subvi(n, v=(0, I32, True))["v"] for n in ("a.vi", "b.vi")}
        for _ in range(loops):
            timed = timed_loop(vi, input=[shown(field, I32)])
            if source is not None:
                vi.wire(values[source], timed.input[int(field)])
        _named(vi, field)

    return build


@pytest.fixture
def sources(project: Project) -> Project:
    """``project`` with the subVIs ``_wired_loops`` calls."""
    for name in ("a.vi", "b.vi"):
        project.add(Vi(name))
    return project


def _diff(
    project: Project, before: Edit, after: Edit
) -> tuple[list[tuple[str, str, str | None]], list[str]]:
    """The ``(change, label, detail)`` of each change and the text report's rows."""
    x, y = _views(project, _BEFORE, before), _views(project, _AFTER, after)
    data = diff_to_dict(x.graph, y.graph, x.vi, y.vi)
    text = format_diff(x.graph, y.graph, x.vi, y.vi)
    verbose = format_diff(x.graph, y.graph, x.vi, y.vi, verbose=True)
    assert _rows(verbose) == _rows(text)
    changes = [(c["change"], c["label"], c["detail"]) for c in data["changes"]]
    return changes, _rows(text)


def _rows(text: str) -> list[str]:
    return [line for line in text.splitlines() if line.startswith(("~", "+"))]


def _states(
    monkeypatch: pytest.MonkeyPatch, before: DataNodeState, after: DataNodeState
) -> None:
    states_by_vi(monkeypatch, {_BEFORE: before, _AFTER: after})


def test_changed_settings_are_listed_one_by_one(
    project: Project, monkeypatch: pytest.MonkeyPatch
) -> None:
    _states(
        monkeypatch,
        timing_state(listed=(F.PERIOD, F.MODE), period=100, mode=3),
        timing_state(listed=(F.PERIOD, F.MODE), period=200, mode=2),
    )
    x, y = _views(project, _BEFORE, _loop()), _views(project, _AFTER, _loop())
    data = diff_to_dict(x.graph, y.graph, x.vi, y.vi)
    (change,) = data["changes"]
    assert (change["change"], change["label"], change["detail"]) == (
        "modified",
        "Input Node",
        "Period: 100 → 200; Mode: 3 → 2",
    )
    for verbose in (False, True):
        text = format_diff(x.graph, y.graph, x.vi, y.vi, verbose=verbose)
        assert text.splitlines()[0] == (
            "~ Input Node() -> Input Node.0 (Period: 100 -> 200; Mode: 3 -> 2)"
        )
        assert "configuration" not in text and "Cluster(" not in text
    # lvnet names the node as it always does.
    assert "function 'XDataNode'#" in y.terse


def test_identical_settings_are_no_change(
    project: Project, monkeypatch: pytest.MonkeyPatch
) -> None:
    state = timing_state(listed=(F.PERIOD,), period=100)
    _states(monkeypatch, state, state)
    assert _diff(project, _loop(), _loop()) == ([], [])


def test_a_setting_going_to_its_default_is_written_as_a_value(
    project: Project, monkeypatch: pytest.MonkeyPatch
) -> None:
    _states(monkeypatch, timing_state(priority=100), timing_state())
    changes, _ = _diff(project, _loop(), _loop())
    assert changes == [("modified", "Input Node", "Priority: 100 → 0")]


def test_a_value_holding_a_quote_and_an_arrow(
    project: Project, monkeypatch: pytest.MonkeyPatch
) -> None:
    _states(
        monkeypatch,
        timing_state(source_name='a "b" → c'),
        timing_state(source_name="x"),
    )
    changes, rows = _diff(project, _loop(), _loop())
    assert changes == [("modified", "Input Node", 'Source Name: "a \\"b\\" → c" → "x"')]
    assert rows == [
        '~ Input Node() -> Input Node.0 (Source Name: "a \\"b\\" -> c" -> "x")'
    ]


def test_an_input_newly_shown_with_a_changed_setting_is_one_change(
    project: Project, monkeypatch: pytest.MonkeyPatch
) -> None:
    _states(monkeypatch, timing_state(mode=3), timing_state(mode=2))
    changes, rows = _diff(project, _loop_hiding_period, _loop(shown(F.PERIOD, I32)))
    assert changes == [("modified", "Input Node", "+input[1]; Mode: 3 → 2")]
    assert rows == ["~ Input Node() -> Input Node.0 (+input[1]; Mode: 3 -> 2)"]


def test_an_input_newly_shown_alone_reports_only_the_terminal(
    project: Project, monkeypatch: pytest.MonkeyPatch
) -> None:
    _states(monkeypatch, timing_state(), timing_state(listed=(F.PERIOD,)))
    changes, rows = _diff(project, _loop_hiding_period, _loop(shown(F.PERIOD, I32)))
    assert changes == [("modified", "Input Node", "+input[1]")]
    assert rows == ["~ Input Node() -> Input Node.0 (+input[1])"]


def test_an_input_switched_to_another_setting_is_reported(
    sources: Project, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The terminal keeps its place and its wire, and shows another setting."""
    state = timing_state()
    _states(monkeypatch, state, state)
    changes, rows = _diff(sources, _wired_loops(F.PERIOD), _wired_loops(F.PRIORITY))
    assert changes == [("modified", "Input Node", "+PRIORITY, -PERIOD")]
    assert rows == [
        "~ Input Node(PRIORITY=a.vi.0) -> Input Node.0 (+PRIORITY, -PERIOD)"
    ]


@pytest.mark.parametrize("in_before", [False, True])
def test_showing_or_hiding_an_input_above_others_rewires_nothing(
    sources: Project, monkeypatch: pytest.MonkeyPatch, in_before: bool
) -> None:
    state = timing_state()
    _states(monkeypatch, state, state)
    changes, rows = _diff(
        sources,
        _loop_with_a_setting_shown_above(in_before),
        _loop_with_a_setting_shown_above(not in_before),
    )
    detail = "-SOURCE_NAME" if in_before else "+SOURCE_NAME"
    assert changes == [("modified", "Input Node", detail)]
    assert rows == [
        f"~ Input Node(PERIOD=a.vi.0, MODE=b.vi.0) -> Input Node.0 ({detail})"
    ]


def test_a_stored_value_says_its_input_is_wired_in_both_versions(
    sources: Project, monkeypatch: pytest.MonkeyPatch
) -> None:
    _states(monkeypatch, timing_state(period=100), timing_state(period=200))
    changes, _ = _diff(sources, _wired_loops(F.PERIOD), _wired_loops(F.PERIOD))
    detail = "Period: 100 (wired, not used) → 200 (wired, not used)"
    assert changes == [("modified", "Input Node", detail)]


def test_a_stored_value_says_its_input_is_wired_in_one_version(
    sources: Project, monkeypatch: pytest.MonkeyPatch
) -> None:
    _states(monkeypatch, timing_state(period=100), timing_state(period=200))
    changes, _ = _diff(sources, _wired_loops(F.PERIOD, None), _wired_loops(F.PERIOD))
    assert changes == [
        ("modified", "Input Node", "Period: 100 → 200 (wired, not used)"),
        ("added", "PERIOD", "← a.vi"),
    ]


def test_wiring_an_input_changes_no_setting(
    sources: Project, monkeypatch: pytest.MonkeyPatch
) -> None:
    state = timing_state(period=100)
    _states(monkeypatch, state, state)
    changes, _ = _diff(
        sources, _wired_loops(F.PERIOD, None), _wired_loops(F.PERIOD)
    )
    assert changes == [("added", "PERIOD", "← a.vi")]


def test_a_setting_kept_beside_the_timing_cluster_is_compared(
    project: Project, monkeypatch: pytest.MonkeyPatch
) -> None:
    _states(
        monkeypatch,
        timing_state(target_data="old"),
        timing_state(target_data="new"),
    )
    changes, _ = _diff(project, _loop(), _loop())
    assert changes == [
        ("modified", "Input Node", 'Target Specific Data: "old" → "new"')
    ]


def _left(vi: Vi, field: TimingField) -> None:
    timed_loop(vi, left=[shown(field, I32, output=True)])


def _right(vi: Vi, field: TimingField) -> None:
    timed_loop(vi, right=[shown(field, I32)])


def _output(vi: Vi, field: TimingField) -> None:
    timed_loop(vi, output=[shown(field, I32, output=True)])


@pytest.mark.parametrize(
    ("loop", "title", "detail"),
    [
        (_left, "Left Data Node", "+output[1], -output[1]"),
        (_right, "Right Data Node", "+input[1], -input[1]"),
        (_output, "Output Node", "+output[1], -output[1]"),
    ],
)
def test_a_data_node_switched_to_another_field_is_reported(
    project: Project,
    monkeypatch: pytest.MonkeyPatch,
    loop: Callable[[Vi, TimingField], None],
    title: str,
    detail: str,
) -> None:
    """The terminals have no name in this file, so their places are named."""
    _states(monkeypatch, timing_state(), timing_state())
    changes, _ = _diff(
        project, lambda vi: loop(vi, F.PERIOD), lambda vi: loop(vi, F.PRIORITY)
    )
    assert changes == [("modified", title, detail)]


def test_a_rewired_input_of_a_changed_node_has_its_own_row(
    sources: Project, monkeypatch: pytest.MonkeyPatch
) -> None:
    _states(monkeypatch, timing_state(mode=3), timing_state(mode=2))
    changes, rows = _diff(
        sources, _wired_loops(F.PERIOD), _wired_loops(F.PERIOD, "b.vi")
    )
    assert changes == [
        ("modified", "Input Node", "Mode: 3 → 2"),
        ("modified", "PERIOD", "← b.vi (was a.vi)"),
    ]
    assert rows == [
        "~ Input Node(PERIOD=b.vi.0) -> Input Node.0 (Mode: 3 -> 2)",
        "~ PERIOD = b.vi (was a.vi)",
    ]


def test_data_nodes_are_numbered_by_the_name_the_row_shows(
    sources: Project, monkeypatch: pytest.MonkeyPatch
) -> None:
    """``#n`` only when the name repeats, counting the nodes of that name."""
    _states(monkeypatch, timing_state(mode=3), timing_state(mode=2))
    _, rows = _diff(sources, _wired_loops(F.PERIOD), _wired_loops(F.PERIOD, loops=2))
    assert rows[0] == "~ Input Node#1(PERIOD=a.vi.0) -> Input Node#1.0 (Mode: 3 -> 2)"
    names = [row[2:].split(" [")[0] for row in rows[1:]]
    assert names == [
        "Input Node#2",
        "timed:",
        "Left Data Node#2",
        "Right Data Node#2",
        "Output Node#2",
    ]


def test_a_subvi_call_row_names_its_new_terminal(project: Project) -> None:
    project.add(Vi("sub.vi"))

    def one_input(vi: Vi) -> None:
        vi.call("sub.vi", [("a", 0, I32, False)])

    def two_inputs(vi: Vi) -> None:
        vi.call("sub.vi", [("a", 0, I32, False), ("b", 1, I32, False)])

    changes, rows = _diff(project, one_input, two_inputs)
    assert [detail for _, _, detail in changes] == ["+input[1]"]
    assert rows == ["~ sub.vi() (+input[1])"]


@pytest.mark.parametrize(
    ("before", "after", "detail"),
    [
        (
            DataNodeState(unreadable="no type", stored="01"),
            timing_state(mode=2),
            "configuration not compared (before: no type)",
        ),
        (
            timing_state(mode=2),
            DataNodeState(unreadable="no type", stored="01"),
            "configuration not compared (after: no type)",
        ),
        (
            DataNodeState(unreadable="no type", stored="01"),
            DataNodeState(unreadable="no type", stored="02"),
            "configuration not compared (before: no type; after: no type)",
        ),
        (
            DataNodeState(unreadable="no type", stored="01"),
            DataNodeState(unreadable="no type", stored="01"),
            None,
        ),
    ],
)
def test_unreadable_states(
    project: Project,
    monkeypatch: pytest.MonkeyPatch,
    before: DataNodeState,
    after: DataNodeState,
    detail: str | None,
) -> None:
    """Two states that do not decode are compared by the bytes the file holds."""
    _states(monkeypatch, before, after)
    changes, _ = _diff(project, _loop(), _loop())
    assert changes == ([("modified", "Input Node", detail)] if detail else [])


def test_a_labelled_data_node_keeps_its_label(
    project: Project, monkeypatch: pytest.MonkeyPatch
) -> None:
    _states(monkeypatch, timing_state(mode=3), timing_state(mode=2))

    def labelled(vi: Vi) -> None:
        timed_loop(vi)
        vi.root.nodes[0] = vi.root.nodes[0].replace(
            "<bounds>", '<label><textRec><text>"Mine"</text></textRec></label><bounds>'
        )

    changes, rows = _diff(project, labelled, labelled)
    assert changes == [("modified", "Mine", "Mode: 3 → 2")]
    assert rows == ["~ Mine [role: input]() -> Mine.0 (Mode: 3 -> 2)"]


def test_an_added_input_node_row_keeps_its_configuration(
    project: Project, monkeypatch: pytest.MonkeyPatch
) -> None:
    _states(monkeypatch, DataNodeState(), timing_state(mode=2))
    _, rows = _diff(project, lambda _vi: None, _loop())
    (row,) = [line for line in rows if line.startswith("+ Input Node")]
    assert "object: timed-loop#100, configuration: Cluster('Timing'=" in row
    assert "role" not in row


def _express(*controls: ExpressControl) -> ExpressConfiguration:
    return ExpressConfiguration(controls)


_NUMBER = LVType(kind=LVTypeKind.PRIMITIVE, underlying_type="NumInt32")
_TEXT = LVType(kind=LVTypeKind.PRIMITIVE, underlying_type="String")


def _call_sub(vi: Vi) -> None:
    vi.call("sub.vi", [])


def _call_node(views: ErrorViews) -> VINode:
    (node,) = [n for n in views.graph.iter_nodes(views.vi) if n.id != views.vi]
    assert isinstance(node, VINode)
    return node


def test_an_express_vi_row_lists_its_changed_controls(project: Project) -> None:
    sub = Vi("sub.vi")
    project.add(sub)

    def call(value: object) -> Callable[[str], ErrorViews]:
        def load(name: str) -> ErrorViews:
            views = _views(project, name, _call_sub)
            node = _call_node(views)
            node.express_vi = _express(
                ExpressControl("Count", _NUMBER, value),
                ExpressControl("Unit", _TEXT, None),
            )
            return views

        return load

    x, y = call("1")(_BEFORE), call("2")(_AFTER)
    (change,) = diff_to_dict(x.graph, y.graph, x.vi, y.vi)["changes"]
    assert change["detail"] == "Count: 1 → 2"
    text = format_diff(x.graph, y.graph, x.vi, y.vi)
    assert text.splitlines()[0] == "~ sub.vi() (Count: 1 -> 2)"
    assert "configuration" not in text


def _changes(before: list[ConfiguredField], after: list[ConfiguredField]) -> list[str]:
    return configuration_changes(
        NodeConfiguration(tuple(before)), NodeConfiguration(tuple(after))
    )


def _cluster(*fields: tuple[str, LVType]) -> LVType:
    return LVType(
        kind=LVTypeKind.CLUSTER,
        underlying_type="Cluster",
        fields=[ClusterField(name=n, type=t) for n, t in fields],
    )


def test_a_nested_cluster_is_compared_by_field() -> None:
    lv_type = _cluster(("Inner", _cluster(("a", _NUMBER), ("", _NUMBER))))
    before = ConfiguredField("Outer", lv_type, {"Inner": {"a": "1", "": "5"}})
    after = ConfiguredField("Outer", lv_type, {"Inner": {"a": "2", "": "6"}})
    assert _changes([before], [after]) == [
        "Outer.Inner.a: 1 → 2",
        "Outer.Inner.(no label): 5 → 6",
    ]


def test_an_array_of_clusters_is_compared_by_size_and_element() -> None:
    lv_type = LVType(
        kind=LVTypeKind.ARRAY,
        underlying_type="Array",
        element_type=_cluster(("a", _NUMBER)),
    )
    before = ConfiguredField("List", lv_type, [{"a": "1"}])
    after = ConfiguredField("List", lv_type, [{"a": "3"}, {"a": "0"}, {"a": "4"}])
    assert _changes([before], [after]) == [
        "List size: 1 → 3",
        "List[0].a: 1 → 3",
        "List[2].a: (none) → 4",
    ]


def test_an_array_size_is_not_mistaken_for_a_field_of_that_name() -> None:
    lv_type = LVType(
        kind=LVTypeKind.ARRAY,
        underlying_type="Array",
        element_type=_cluster(("a", _NUMBER)),
    )
    size = ConfiguredField("List size", _NUMBER, "9")
    before = ConfiguredField("List", lv_type, [])
    after = ConfiguredField("List", lv_type, [{"a": "0"}])
    assert _changes([before, size], [after, size]) == ["List size: 0 → 1"]


def test_an_empty_array_on_one_side_only_is_its_default() -> None:
    lv_type = LVType(
        kind=LVTypeKind.ARRAY,
        underlying_type="Array",
        element_type=_cluster(("a", _NUMBER)),
    )
    assert _changes([], [ConfiguredField("List", lv_type, [])]) == []


def test_a_setting_on_one_side_only() -> None:
    old = ConfiguredField("Old", _NUMBER, "7")
    zero = ConfiguredField("Zero", _NUMBER, "0")
    new = ConfiguredField("New", _NUMBER, "8")
    assert _changes([old, zero], [new]) == ["New: (none) → 8", "Old: 7 → (none)"]


def test_a_retyped_field_is_compared_by_its_text() -> None:
    assert _changes(
        [ConfiguredField("x", _NUMBER, "1")], [ConfiguredField("x", _TEXT, "1")]
    ) == ['x: 1 → "1"']


def test_an_express_control_that_saves_no_value_holds_the_type_default(
    project: Project,
) -> None:
    project.add(Vi("sub.vi"))
    views = _views(project, _BEFORE, _call_sub)
    node = _call_node(views)
    configurations = []
    for value in (None, "0"):
        node.express_vi = _express(ExpressControl("Count", _NUMBER, value))
        configurations.append(node_configuration(node, None, ()))
    assert configuration_changes(*configurations) == []
