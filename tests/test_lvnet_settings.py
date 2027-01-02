"""The ``(<settings>)`` group of a node or structure header (lvnet spec §3).

One writer and one reader serve every header kind: each setting of each kind
round-trips (defaults omitted, restored by the reader), a name that would end in a
settings-shaped group is quoted, a bad group is an error naming the allowed settings,
and the JSON and diff views show the same settings.
"""

from __future__ import annotations

import pytest

from lvkit.graph.border_kind import BorderKind
from lvkit.graph.diff_settings import settings_changes
from lvkit.graph.lvnet_grammar import LVNET_SETTINGS_BY_KEYWORD
from lvkit.graph.lvnet_parse import (
    LvnetParseError,
    parse_lvnet,
)
from lvkit.graph.lvnet_reconstruct_common import unwired_default
from lvkit.graph.lvnet_settings import (
    ends_in_settings_group,
    lvnet_settings_group,
    read_header_settings,
    settings_absent,
    settings_to_json,
)
from lvkit.graph.netlist import (
    DefaultValue,
    NetlistFeedback,
    NetlistFrame,
    NetlistInstance,
    NetlistInstanceKind,
    NetlistModule,
    NetlistOutput,
    NetlistScope,
    NetlistTerminalBinding,
    netlist_to_dict,
    render_lvnet,
)
from lvkit.graph.netlist_diff_helpers import instance_line
from lvkit.graph.netlist_models import (
    BorderNodeSettings,
    CallingConvention,
    CallLibrarySettings,
    CallThread,
    CaseSettings,
    CompoundMode,
    EventNodeSettings,
    ExpressViSettings,
    FeedbackSettings,
    ForLoopSettings,
    FormulaSettings,
    FunctionSettings,
    HandleText,
    InvokeNodeSettings,
    LoopCondition,
    MuMerge,
    NameText,
    NodeSettings,
    NodeTerminal,
    ObjectNodeSettings,
    PropertyNodeSettings,
    ScopeTerminal,
    SharedVariableSettings,
    ShiftRegisterSettings,
    StructureTerminal,
    StructureTerminalSettings,
    SubdiagramSettings,
    SubviSettings,
    TimedLoopSettings,
    TunnelModeSetting,
    TunnelType,
    UidText,
    ValueText,
    WhileLoopSettings,
)
from lvkit.graph.netref_text import net_names
from lvkit.models import InPlaceBorderSide, LVType, LVTypeKind

from .test_lvnet_identity import _assert_graph_identity
from .test_lvnet_structure_syntax import (
    _BOOLEAN,
    _DBL,
    _I32,
    _control_ref,
    _frames,
    _iteration,
    _module,
    _round_trip,
)

_STRING = LVType(kind=LVTypeKind.PRIMITIVE, underlying_type="String")

# ---------------------------------------------------------------------------
# The writer and the reader, one kind at a time
# ---------------------------------------------------------------------------

_SETTING_CASES: list[tuple[str, NodeSettings, str]] = [
    ("function", FunctionSettings(mode=CompoundMode.ADD), " with (mode=add)"),
    ("function", FunctionSettings(mode=CompoundMode.MULTIPLY), " with (mode=multiply)"),
    ("function", FunctionSettings(mode=CompoundMode.AND), " with (mode=and)"),
    ("function", FunctionSettings(mode=CompoundMode.OR), " with (mode=or)"),
    ("function", FunctionSettings(mode=CompoundMode.XOR), " with (mode=xor)"),
    ("function", FunctionSettings(mode=CompoundMode.UNREAD), " with (mode=?)"),
    (
        "while-loop",
        WhileLoopSettings(stop=LoopCondition.STOP_IF_TRUE),
        " with (stop=if-true)",
    ),
    (
        "while-loop",
        WhileLoopSettings(stop=LoopCondition.CONTINUE_IF_TRUE),
        " with (stop=if-false)",
    ),
    (
        "timed-loop",
        TimedLoopSettings(stop=LoopCondition.STOP_IF_TRUE),
        " with (stop=if-true)",
    ),
    ("for-loop", ForLoopSettings(), ""),
    ("for-loop", ForLoopSettings(stop=LoopCondition.STOP_IF_TRUE), " with (stop=if-true)"),  # noqa: E501
    ("for-loop", ForLoopSettings(parallel=True), " with (parallel=True)"),
    (
        "for-loop",
        ForLoopSettings(parallel_instances=4),
        " with (parallel-instances=4)",
    ),
    (
        "for-loop",
        ForLoopSettings(
            stop=LoopCondition.CONTINUE_IF_TRUE, parallel=True, parallel_instances=4
        ),
        " with (stop=if-false, parallel=True, parallel-instances=4)",
    ),
    ("case-structure", CaseSettings(), ""),
    (
        "case-structure",
        CaseSettings(case_insensitive=True),
        " with (case-insensitive=True)",
    ),
    ("feedback-node", FeedbackSettings(delay=1), " with (delay=1)"),
    ("feedback-node", FeedbackSettings(delay=3), " with (delay=3)"),
    ("feedback-node", FeedbackSettings(delay=None), " with (delay=?)"),
    (
        "feedback-node",
        FeedbackSettings(delay=1, initializer_on=HandleText("for-loop#7")),
        " with (delay=1, initializer-on=for-loop#7)",
    ),
    ("shift-register", StructureTerminalSettings(), ""),
    ("shift-register", StructureTerminalSettings(depth=2), " with (depth=2)"),
    (
        "tunnel",
        StructureTerminalSettings(mode=TunnelModeSetting.INDEXING),
        " with (mode=indexing)",
    ),
    (
        "tunnel",
        StructureTerminalSettings(
            mode=TunnelModeSetting.CONCATENATING, conditional=True
        ),
        " with (mode=concatenating, conditional=True)",
    ),
    ("in", StructureTerminalSettings(hidden=True), " with (hidden=True)"),
    ("out", StructureTerminalSettings(), ""),
    ("sequence-local", StructureTerminalSettings(), ""),
    ("sequence-local", StructureTerminalSettings(frame=2), " with (frame=2)"),
    ("subdiagram", SubdiagramSettings(), ""),
    ("subdiagram", SubdiagramSettings(active=True), " with (active=True)"),
    ("shared-variable", SharedVariableSettings(), ""),
    (
        "shared-variable",
        SharedVariableSettings(path="\\\\host\\SV Sample\\Value"),
        ' with (path="\\\\\\\\host\\\\SV Sample\\\\Value")',
    ),
    ("subvi", SubviSettings(), ""),
    (
        "subvi",
        SubviSettings(polymorphic=NameText("Data Changed.vi")),
        " with (polymorphic='Data Changed.vi')",
    ),
    ("function", FunctionSettings(primitive_id=1057), " with (primitive-id=1057)"),
    (
        "property-node",
        PropertyNodeSettings(
            stored_class=NameText("Bool"),
            object=HandleText("front-panel::'Abort'"),
            label="Abort",
            label_visible=True,
            caption="Stop",
            object_method_id="0045",
        ),
        " with (object=front-panel::'Abort', stored-class='Bool', label=\"Abort\", "
        'label-visible=True, caption="Stop", object-method-id="0045")',
    ),
    (
        "invoke-node",
        InvokeNodeSettings(
            stored_class=NameText("Tree (strict)"),
            label="Tree",
            label_visible=False,
            method_code=7,
            object_method_id="0046",
        ),
        " with (stored-class='Tree (strict)', "
        'label="Tree", label-visible=False, method-code=7, object-method-id="0046")',
    ),
    ("formula-node", FormulaSettings(text="c = a + b;"), ' with (text="c = a + b;")'),
    ("expression-node", FormulaSettings(text="a+b"), ' with (text="a+b")'),
    ("local-variable", ObjectNodeSettings(), ""),
    ("global-variable", ObjectNodeSettings(), ""),
    ("vi-server-reference", ObjectNodeSettings(), ""),
    ("terminal", ObjectNodeSettings(), ""),
    (
        "border-node",
        BorderNodeSettings(side=InPlaceBorderSide.READ, pair=UidText("4855")),
        " with (side=read, pair=#4855)",
    ),
    (
        "express-vi",
        ExpressViSettings(
            configuration=ValueText("Cluster('Auto Reset'=True, 'Time Target (s)'=5)")
        ),
        " with (configuration=Cluster('Auto Reset'=True, 'Time Target (s)'=5))",
    ),
    ("event-data-node", EventNodeSettings(), ""),
    ("event-filter-node", EventNodeSettings(), ""),
    ("free-label", FormulaSettings(text="Notes"), ' with (text="Notes")'),
    (
        "call-library",
        CallLibrarySettings(
            convention=CallingConvention.C,
            library="./lib.dll",
            thread=CallThread.ANY,
        ),
        ' with (convention=c, library="./lib.dll", thread=any)',
    ),
]


def test_every_header_kind_with_settings_has_its_class_in_the_table() -> None:
    assert sorted(LVNET_SETTINGS_BY_KEYWORD) == sorted(
        {keyword for keyword, _, _ in _SETTING_CASES}
    )
    for keyword, settings, _ in _SETTING_CASES:
        assert issubclass(type(settings), LVNET_SETTINGS_BY_KEYWORD[keyword])


@pytest.mark.parametrize(("keyword", "settings", "group"), _SETTING_CASES)
def test_a_setting_is_written_and_read_back(
    keyword: str, settings: NodeSettings, group: str
) -> None:
    assert lvnet_settings_group(settings) == group
    head, read = read_header_settings(keyword, f"Name{group}", "header")
    assert head == "Name"
    if group:
        assert read == settings
    else:
        assert read is None
        assert settings_absent(type(settings)) == settings


def test_a_kind_with_a_setting_that_has_no_default_has_no_absent_settings() -> None:
    assert settings_absent(WhileLoopSettings) is None
    assert settings_absent(FeedbackSettings) is None


@pytest.mark.parametrize(
    ("keyword", "group", "message"),
    [
        ("function", "with (speed=3)", "unknown setting 'speed'"),
        ("function", "with (mode=or, mode=and)", "'mode' given twice"),
        ("function", "with (mode=sometimes)", "'mode' cannot be 'sometimes'"),
        ("while-loop", "with (stop=True)", "'stop' cannot be 'True'"),
        ("for-loop", "with (parallel=yes)", "'parallel' cannot be 'yes'"),
        ("for-loop", "with (parallel-instances=many)", "cannot be 'many'"),
        ("for-loop", "with (parallel-instances=?)", "cannot be '?'"),
        ("feedback-node", "with (delay=many)", "'delay' cannot be 'many'"),
        (
            "feedback-node",
            "with (initializer-on=for-loop#7)",
            "a required setting is missing",
        ),
        ("shared-variable", "with (path=x)", "'path' cannot be 'x'"),
        ("case-structure", "with (case-insensitive=maybe)", "cannot be 'maybe'"),
    ],
)
def test_a_bad_settings_group_is_an_error_naming_the_allowed_settings(
    keyword: str, group: str, message: str
) -> None:
    with pytest.raises(LvnetParseError, match=message) as error:
        read_header_settings(keyword, f"Name {group}", "line 3: 'Name'")
    allowed = [
        field
        for field in (
            "mode",
            "stop",
            "parallel",
            "parallel-instances",
            "case-insensitive",
            "delay",
            "initialized",
            "path",
        )
        if field in str(error.value).split("allows: ")[-1].split(", ")
    ]
    assert allowed, str(error.value)


def test_the_error_lists_exactly_the_settings_of_the_kind() -> None:
    with pytest.raises(LvnetParseError) as error:
        read_header_settings("for-loop", "for-loop with (nope=1)", "line 1")
    assert str(error.value).endswith(
        "this header allows: stop, parallel, parallel-instances"
    )


# ---------------------------------------------------------------------------
# A trailing group is the settings slot by SHAPE
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "name",
    [
        "Tick Count (ms)",
        "Wait (ms)",
        "Random Number (0-1)",
        "TDMS Read (Data Ref)",
        "error in (no error)",
        "Value (x = 2)",
        "Empty ()",
        "Mixed with (a=b, Mixed)",
    ],
)
def test_a_name_ending_in_an_ordinary_group_stays_bare(name: str) -> None:
    assert not ends_in_settings_group(name)
    assert read_header_settings("function", name, "header") == (name, None)


@pytest.mark.parametrize(
    "name", ["Foo with (a=b)", "Foo with (a=b, c-d=1)", 'Foo with (path="a) (b")', "Foo with (x=)"]  # noqa: E501
)
def test_a_name_ending_in_a_settings_shaped_group_would_be_read_as_settings(
    name: str,
) -> None:
    assert ends_in_settings_group(name)


def test_a_settings_group_after_a_quoted_name_is_found_outside_the_quotes() -> None:
    head, settings = read_header_settings("function", '"Foo with (a=b)" with (mode=or)', "header")  # noqa: E501
    assert head == '"Foo with (a=b)"'
    assert settings == FunctionSettings(mode=CompoundMode.OR)


def test_a_path_with_parentheses_in_its_quotes_is_one_value() -> None:
    settings = SharedVariableSettings(path="a) with (b=c")
    group = lvnet_settings_group(settings)
    assert read_header_settings("shared-variable", f"V{group}", "header") == (
        "V",
        settings,
    )


# ---------------------------------------------------------------------------
# Whole documents: render -> parse -> reconstruct -> render
# ---------------------------------------------------------------------------


def _function(name: str, settings: FunctionSettings | None, uid: str = "12"):
    ref = NodeTerminal(node_uid=uid, name=None, index=0)
    return NetlistInstance(
        uid=uid,
        name=name,
        occurrence=None,
        inputs=[
            NetlistTerminalBinding(
                name=None, type="TF", net=_control_ref("a"), lv_type=_BOOLEAN, index=1
            )
        ],
        outputs=[NetlistOutput(net=ref, type="TF", lv_type=_BOOLEAN)],
        kind=NetlistInstanceKind.FUNCTION,
        settings=settings,
    )


@pytest.mark.parametrize("mode", [*CompoundMode], ids=lambda m: m.name.lower())
def test_compound_arithmetic_mode_round_trips(mode: CompoundMode) -> None:
    function = _function("Compound Arithmetic", FunctionSettings(mode=mode))
    module = _module(["a"], [function])
    text, rebuilt = _round_trip(module)
    assert f"function 'Compound Arithmetic'#12 with (mode={mode.value}):\n" in text
    instance = rebuilt.body[0]
    assert isinstance(instance, NetlistInstance)
    assert instance.settings == FunctionSettings(mode=mode)
    _assert_graph_identity(module, rebuilt, "synthetic")


def test_a_function_without_settings_has_no_group() -> None:
    module = _module(["a"], [_function("Not", None)])
    text, rebuilt = _round_trip(module)
    assert "function 'Not'#12:\n" in text
    instance = rebuilt.body[0]
    assert isinstance(instance, NetlistInstance) and instance.settings is None


def test_a_function_named_with_an_ordinary_group_stays_bare_and_round_trips() -> None:
    module = _module(["a"], [_function("Tick Count (ms)", None)])
    text, rebuilt = _round_trip(module)
    assert "function 'Tick Count (ms)'#12:\n" in text
    _assert_graph_identity(module, rebuilt, "synthetic")


def test_a_function_named_with_a_settings_shaped_group_is_one_quoted_name() -> None:
    module = _module(
        ["a"],
        [
            _function("Foo with (a=b)", None, "12"),
            _function("Bar with (a=b)", FunctionSettings(mode=CompoundMode.OR), "13"),
        ],
    )
    text, rebuilt = _round_trip(module)
    assert "function 'Foo with (a=b)'#12:\n" in text
    assert "function 'Bar with (a=b)'#13 with (mode=or):\n" in text
    parsed = parse_lvnet(text)
    assert [getattr(item, "handle") for item in parsed.body] == [
        "'Foo with (a=b)'#12",
        "'Bar with (a=b)'#13",
    ]
    assert [
        item.settings for item in rebuilt.body if isinstance(item, NetlistInstance)
    ] == [
        None,
        FunctionSettings(mode=CompoundMode.OR),
    ]


def _loop(uid: str, kind: str, settings, outputs=None, count=None, selector=None):
    terminals = []
    if kind == "for":
        terminals.append(
            ScopeTerminal(
                net=StructureTerminal(uid, BorderKind.COUNT, None),
                direction="in",
                declared=TunnelType("I32", _I32),
                source=count or unwired_default("unwired", _I32),
            )
        )
    if getattr(settings, "parallel", False):
        terminals.append(
            ScopeTerminal(
                net=StructureTerminal(uid, BorderKind.PARALLEL_INSTANCES, None),
                direction="in",
                declared=TunnelType("I32", _I32),
                source=_control_ref("n"),
            )
        )
    if kind == "while" or selector is not None:
        terminals.append(
            ScopeTerminal(
                net=StructureTerminal(uid, BorderKind.CONDITION, None),
                direction="in",
                declared=TunnelType("TF", _BOOLEAN),
            )
        )
    terminals.append(_iteration(uid))
    return NetlistScope(
        uid=uid,
        kind=kind,
        terminals=terminals,
        condition=selector,
        frames=[NetlistFrame(label="", value="", is_default=False, body=[])],
        outputs=outputs or [],
        settings=settings,
    )


@pytest.mark.parametrize(
    "stop", [LoopCondition.STOP_IF_TRUE, LoopCondition.CONTINUE_IF_TRUE]
)
def test_while_loop_stop_round_trips(stop: LoopCondition) -> None:
    loop = _loop("43", "while", WhileLoopSettings(stop), selector=_control_ref("s"))
    module = _module(["s"], [loop])
    text, rebuilt = _round_trip(module)
    assert f"while-loop#43 with (stop={stop.value}):" in text
    assert rebuilt.body[0].settings == WhileLoopSettings(stop)  # type: ignore[union-attr]
    _assert_graph_identity(module, rebuilt, "synthetic")


@pytest.mark.parametrize(
    ("settings", "header"),
    [
        (ForLoopSettings(), "for-loop#7:"),
        (ForLoopSettings(parallel=True), "for-loop#7 with (parallel=True):"),
        (
            ForLoopSettings(parallel=True, parallel_instances=4),
            "for-loop#7 with (parallel=True, parallel-instances=4):",
        ),
        (
            ForLoopSettings(parallel_instances=8),
            "for-loop#7 with (parallel-instances=8):",
        ),
    ],
)
def test_for_loop_parallel_options_round_trip(
    settings: ForLoopSettings, header: str
) -> None:
    loop = _loop("7", "for", settings, count=_control_ref("n"))
    module = _module(["n"], [loop])
    text, rebuilt = _round_trip(module)
    assert header in text
    assert rebuilt.body[0].settings == settings  # type: ignore[union-attr]
    _assert_graph_identity(module, rebuilt, "synthetic")


def test_a_terse_for_loop_keeps_its_settings_and_its_handle() -> None:
    loop = _loop(
        "7",
        "for",
        ForLoopSettings(parallel=True, parallel_instances=4),
        count=_control_ref("n"),
    )
    text = render_lvnet(_module(["n"], [loop]))
    assert "for-loop#7 with (parallel=True, parallel-instances=4):" in text


@pytest.mark.parametrize("insensitive", [False, True])
def test_case_insensitive_round_trips(insensitive: bool) -> None:
    frames = _frames("A", "B")
    for frame in frames:
        frame.values = (frame.label,)
    scope = NetlistScope(
        uid="5",
        kind="case",
        settings=CaseSettings(case_insensitive=insensitive),
        terminals=[
            ScopeTerminal(
                net=StructureTerminal("5", BorderKind.SELECTOR, None),
                direction="in",
                declared=TunnelType("String", _STRING),
                source=_control_ref("sel"),
            )
        ],
        frames=frames,
    )
    module = _module(["sel"], [scope])
    text, rebuilt = _round_trip(module)
    header = (
        "case-structure#5 with (case-insensitive=True):"
        if insensitive
        else "case-structure#5:"
    )
    assert header in text
    assert rebuilt.body[0].settings == CaseSettings(insensitive)  # type: ignore[union-attr]
    _assert_graph_identity(module, rebuilt, "synthetic")


@pytest.mark.parametrize(
    ("delay", "initialized", "header"),
    [
        (1, True, "feedback-node#12 : DBL with (delay=1)"),
        (3, True, "feedback-node#12 : DBL with (delay=3)"),
        (None, True, "feedback-node#12 : DBL with (delay=?)"),
        (1, False, "feedback-node#12 : DBL with (delay=1)"),
    ],
)
def test_feedback_node_settings_round_trip(
    delay: int | None, initialized: bool, header: str
) -> None:
    feedback = NetlistFeedback(
        uid="12",
        init=_control_ref("seed") if initialized else DefaultValue("0.0", "DBL", _DBL),
        recur=_control_ref("x"),
        settings=FeedbackSettings(delay=delay),
        lv_type=_DBL,
    )
    module = _module(["seed", "x"], [feedback])
    text, rebuilt = _round_trip(module)
    assert header in text
    assert ("feedback-node#12::init = front-panel::'seed'" in text) is initialized
    assert ("feedback-node#12::init unwired" in text) is not initialized
    assert rebuilt.body[0].settings == FeedbackSettings(delay)  # type: ignore[union-attr]
    _assert_graph_identity(module, rebuilt, "synthetic")


def test_a_delayed_feedback_node_with_no_initializer_holds_an_array_of_its_delay() -> (
    None
):
    array = LVType(
        kind=LVTypeKind.ARRAY,
        underlying_type="Array",
        element_type=_DBL,
        dimensions=1,
        dimension_sizes=(3,),
    )
    feedback = NetlistFeedback(
        uid="12",
        init=DefaultValue([], "[DBL]", array),
        recur=_control_ref("x"),
        settings=FeedbackSettings(delay=3),
        lv_type=_DBL,
    )
    module = _module(["x"], [feedback])
    text, rebuilt = _round_trip(module)
    assert "feedback-node#12::init unwired" in text
    _assert_graph_identity(module, rebuilt, "synthetic")


@pytest.mark.parametrize("initialized", [True, False])
def test_shift_register_initialized_round_trips(initialized: bool) -> None:
    init = _control_ref("seed") if initialized else DefaultValue("0", "TF", _BOOLEAN)
    net = StructureTerminal("5", BorderKind.SHIFT_REGISTER, 0)
    register = ScopeTerminal(
        net=net, direction="in", declared=TunnelType("TF", _BOOLEAN), source=init
    )
    loop = _loop(
        "5",
        "while",
        WhileLoopSettings(LoopCondition.STOP_IF_TRUE),
        outputs=[MuMerge(net=net, recur=_control_ref("x"))],
    )
    loop.terminals.append(register)
    module = _module(["seed", "x"], [loop])
    text, rebuilt = _round_trip(module)
    scope = rebuilt.body[0]
    assert isinstance(scope, NetlistScope)
    (read,) = [t for t in scope.terminals if t.net.kind is BorderKind.SHIFT_REGISTER]
    assert read.shift_state == ShiftRegisterSettings(initialized)
    assert (
        "shift-register shift0 : Boolean = front-panel::'seed'" in text
    ) is (initialized)
    assert ("shift-register shift0 : Boolean unwired" in text) is (
        not initialized
    )


_NO_LABEL = {"label": None, "label-visible": None, "caption": None}
_NO_OPTIONS = {
    "primitive-id": None,
    "unit-label": None,
    "regular-expression": None,
    "convert-eol": None,
    "read-lines": None,
    "include-lower-limit": None,
    "include-upper-limit": None,
}


def _shared_variable(settings: SharedVariableSettings, unreadable: str | None = None):
    ref = NodeTerminal(node_uid="9", name="Variable", index=0)
    return NetlistInstance(
        uid="9",
        name="Value",
        occurrence=None,
        inputs=[],
        outputs=[NetlistOutput(net=ref, type="TF", lv_type=_BOOLEAN)],
        kind=NetlistInstanceKind.SHARED_VARIABLE,
        library=None if unreadable else "SV.lvlib",
        access="read",
        library_unreadable=unreadable,
        settings=settings,
    )


@pytest.mark.parametrize(
    ("settings", "unreadable", "tail"),
    [
        (
            SharedVariableSettings(),
            None,
            "shared-variable#9 with (object='SV.lvlib'::'Value'):\n",
        ),
        (
            SharedVariableSettings(path="\\\\host\\SV\\Value"),
            None,
            "shared-variable#9 with (object='SV.lvlib'::'Value', "
            'path="\\\\\\\\host\\\\SV\\\\Value"):\n',
        ),
        (
            SharedVariableSettings(),
            "bad record",
            "shared-variable#9 with (object=?(reason=\"bad record\")::'Value'):\n",
        ),
    ],
)
def test_shared_variable_path_and_unreadable_mark_round_trip(
    settings: SharedVariableSettings, unreadable: str | None, tail: str
) -> None:
    module = _module([], [_shared_variable(settings, unreadable)])
    text, rebuilt = _round_trip(module)
    assert text.count(tail) == 1
    instance = rebuilt.body[0]
    assert isinstance(instance, NetlistInstance)
    assert instance.settings == settings
    assert instance.library_unreadable == unreadable
    _assert_graph_identity(module, rebuilt, "synthetic")


# ---------------------------------------------------------------------------
# The views that are not text
# ---------------------------------------------------------------------------


def test_json_carries_every_setting_by_its_lvnet_name() -> None:
    feedback = NetlistFeedback(
        uid="12",
        init=_control_ref("seed"),
        recur=None,
        settings=FeedbackSettings(delay=2),
    )
    loop = _loop(
        "7", "for", ForLoopSettings(parallel=True, parallel_instances=4), count=None
    )
    module = _module(
        ["seed"],
        [
            _function("Compound Arithmetic", FunctionSettings(mode=CompoundMode.XOR)),
            _function("Not", None, "13"),
            _shared_variable(SharedVariableSettings(path="p")),
            feedback,
            loop,
        ],
    )
    body = netlist_to_dict(module)["body"]
    assert [item["settings"] for item in body] == [
        {"primitive-id": None, "mode": "xor", "unit-label": None, **_NO_LABEL},
        {"primitive-id": None, "mode": None, "unit-label": None, **_NO_LABEL},
        {"object": "'SV.lvlib'::'Value'", "path": "p", **_NO_LABEL},
        {"delay": 2, "initializer-on": None, **_NO_LABEL},
        {"stop": None, "parallel": True, "parallel-instances": 4},
    ]
    assert settings_to_json(None) == {}
    assert settings_to_json(CaseSettings()) == {"case-insensitive": False}
    assert settings_to_json(FunctionSettings(mode=CompoundMode.UNREAD)) == {
        **_NO_OPTIONS,
        "mode": "?",
        "stored-class": None,
        "object": None,
        "rows": None,
        **_NO_LABEL,
    }


def test_a_shift_register_in_json_carries_its_state() -> None:
    net = StructureTerminal("5", BorderKind.SHIFT_REGISTER, 0)
    loop = _loop(
        "5",
        "while",
        WhileLoopSettings(LoopCondition.STOP_IF_TRUE),
        [MuMerge(net=net, recur=_control_ref("x"))],
    )
    loop.terminals.append(
        ScopeTerminal(
            net=net,
            direction="in",
            declared=TunnelType("TF", _BOOLEAN),
            source=DefaultValue("0", "TF", _BOOLEAN),
        )
    )
    scope = netlist_to_dict(_module(["x"], [loop]))["body"][0]
    assert scope["settings"] == {"stop": "if-true"}
    register = next(t for t in scope["terminals"] if t["net"].endswith("shift0"))
    assert register["source"]["kind"] == "default"
    assert register["depth"] == 1


def test_the_diff_shows_the_settings_and_what_changed() -> None:
    before = FunctionSettings(mode=CompoundMode.AND)
    after = FunctionSettings(mode=CompoundMode.OR)
    instance = _function("Compound Arithmetic", after)
    module = NetlistModule(vi_name="m.vi", inputs=[], outputs=[], body=[instance])
    names = net_names(module)
    line = instance_line(instance, set(), names)
    assert line.startswith("Compound Arithmetic [mode: or](1=a)")
    assert settings_changes(before, after) == ["mode: and → or"]
    assert settings_changes(after, after) == []
    assert settings_changes(
        ForLoopSettings(), ForLoopSettings(parallel=True, parallel_instances=4)
    ) == ["parallel: False → True", "parallel-instances: ? → 4"]
