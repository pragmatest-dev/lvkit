"""The ``vi`` line's ``language``, the VI's ``description``, a control's
description, a pane an event names, a free label and a ``type-specialization``
line of a ``uses:`` entry (spec §2, §7a, §11.2): each is written as the spec's
text says and reads back to the model it was written from."""

from __future__ import annotations

from dataclasses import replace

from lvkit.graph.lvnet_parse import parse_lvnet
from lvkit.graph.lvnet_reconstruct import reconstruct_module
from lvkit.graph.lvnet_uses_block import render_lvnet_uses
from lvkit.graph.models import FrontPanelFreeLabel, FrontPanelPane
from lvkit.graph.netlist import render_lvnet
from lvkit.graph.netlist_models import (
    ConnectorPaneTerminal,
    DependencyKind,
    NetlistDependency,
    NetlistModule,
    TypeSpecialization,
)
from tests.lvnet_lossless import assert_lossless
from tests.test_lvnet_front_panel_lines import _module, _pane
from tests.test_lvnet_uses_interface import _read


def _with(module: NetlistModule, **fields: object) -> NetlistModule:
    return replace(module, **fields)  # type: ignore[arg-type]


def _round_trip(module: NetlistModule, *, verbose: bool) -> tuple[str, NetlistModule]:
    text = render_lvnet(module, display_name="T.vi", verbose=verbose)
    rebuilt = reconstruct_module(parse_lvnet(text))
    assert render_lvnet(rebuilt, display_name="T.vi", verbose=verbose) == text
    return text, rebuilt


def test_the_language_is_a_verbose_setting_and_the_description_a_line() -> None:
    module = _with(
        _module([_pane("Out", "output", 0)]),
        language=0,
        description="Returns TRUE.\nSecond line.",
    )
    terse, _ = _round_trip(module, verbose=False)
    verbose, rebuilt = _round_trip(module, verbose=True)
    assert terse.splitlines()[:2] == [
        "vi 'T.vi':",
        '  description "Returns TRUE.\\nSecond line."',
    ]
    assert verbose.splitlines()[0] == "vi 'T.vi' with (language=0):"
    assert (rebuilt.language, rebuilt.description) == (0, "Returns TRUE.\nSecond line.")
    assert_lossless(module, rebuilt, "T.vi")


def test_a_vi_with_neither_writes_a_bare_vi_line() -> None:
    text, rebuilt = _round_trip(_module([_pane("Out", "output", 0)]), verbose=True)
    assert text.splitlines()[0] == "vi 'T.vi':"
    assert (rebuilt.language, rebuilt.description) == (None, None)


def test_a_control_description_is_a_verbose_line_under_its_terminal() -> None:
    pane = replace(_pane("Out", "output", 0), description="Shows <B>it</B>.")
    module = _module([pane])
    terse, _ = _round_trip(module, verbose=False)
    verbose, rebuilt = _round_trip(module, verbose=True)
    assert "description" not in terse
    assert verbose.splitlines()[2:4] == [
        "    out 'Out'@0 : I32",
        '      description "Shows <B>it</B>."',
    ]
    assert rebuilt.connector_pane.terminals[0].description == "Shows <B>it</B>."


def test_a_pane_and_a_free_label_close_the_front_panel_section() -> None:
    module = _with(
        _module([_pane("Out", "output", 0)]),
        panes=[FrontPanelPane("7", "Tabs"), FrontPanelPane("9", None)],
        front_panel_labels=[FrontPanelFreeLabel("42", 'Say "hi"\nbye')],
    )
    for verbose in (False, True):
        text, rebuilt = _round_trip(module, verbose=verbose)
        assert '    pane#7 with (label="Tabs")' in text
        assert "    pane#9" in text
        assert '    free-label#42 with (text="Say \\"hi\\"\\nbye")' in text
        assert rebuilt.panes == module.panes
        assert rebuilt.front_panel_labels == module.front_panel_labels


def test_a_type_specialization_line_is_written_under_its_entry_and_read_back() -> None:
    dep = NetlistDependency(
        kind=DependencyKind.SUBVI,
        qualified="Sub.vim",
        path="./Sub.vim",
        interface=[],
        type_specializations=[TypeSpecialization(1, "88"), TypeSpecialization(0, "91")],
    )
    lines: list[str] = []
    render_lvnet_uses([dep], lines, verbose=True)
    assert lines[1:] == [
        "    subvi 'Sub.vim' with (path=\"./Sub.vim\")",
        "      type-specialization#88 with (subdiagram=1)",
        "      type-specialization#91 with (subdiagram=0)",
    ]
    assert _read(lines[1:]).type_specializations == dep.type_specializations
    terse: list[str] = []
    render_lvnet_uses([dep], terse, verbose=False)
    assert terse[1:] == ["    subvi 'Sub.vim' with (path=\"./Sub.vim\")"]


def test_a_uses_line_carries_the_settings_of_a_front_panel_line() -> None:
    pane: ConnectorPaneTerminal = replace(
        _pane("x", "input", 0),
        caption="X",
        caption_visible=True,
        control_class="Digital",
        front_panel_uid="12",
        terminal_uid="14",
    )
    dep = NetlistDependency(
        kind=DependencyKind.SUBVI,
        qualified="Sub.vi",
        path="./Sub.vi",
        interface=[pane],
    )
    lines: list[str] = []
    render_lvnet_uses([dep], lines, verbose=True)
    assert lines[2] == (
        "      in 'x'@0 : I32 "
        'with (class=Digital, caption="X", '
        "front-panel-uid=#12, block-diagram-uid=#14)"
    )
    (rebuilt,) = _read(lines[1:]).interface
    assert (
        rebuilt.caption,
        rebuilt.caption_visible,
        rebuilt.control_class,
        rebuilt.front_panel_uid,
        rebuilt.terminal_uid,
    ) == ("X", True, "Digital", "12", "14")
