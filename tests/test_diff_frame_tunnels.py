"""Diffing two versions where a wire on a structure's border moved: the wires of
a case output tunnel are each frame's own, so a rewired or unwired frame shows
under its frame (#376). A wire is compared on the terminals it really connects
(a tunnel's outer terminal, a frame's inner face, a selector, a count or a stop
terminal); a structure that exists in one version only is looked through, so
wrapping or unwrapping code stays silent."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from lvkit.graph.diff import diff_to_dict, format_diff
from lvkit.vi_diff import diff_vi_files
from tests.diff_frame_tunnel_diagrams import (
    DEC,
    FLAG_B,
    INC,
    INPUT,
    NUMBER_A,
    NUMBER_B,
    bare_xml,
    case_xml,
    conditional_loop_xml,
    loop_xml,
    register_loop_xml,
    two_tunnel_case_xml,
    wrapped_case_xml,
    wrapped_loop_xml,
)
from tests.structure_diagrams import load

DATA = Path(__file__).parent / "corpus" / "issues" / "376"

CASE_HEAD = "  case (Increment#1.x+1):"


def _diff(tmp_path: Path, before: str, after: str) -> tuple[str, list[dict[str, Any]]]:
    """The text diff and the changes of the JSON diff of two diagrams."""
    views = []
    for side, xml in (("before", before), ("after", after)):
        folder = tmp_path / side
        folder.mkdir()
        views.append(load(folder, xml))
    b, a = views
    text = format_diff(b.graph, a.graph, b.vi, a.vi)
    return text, diff_to_dict(b.graph, a.graph, b.vi, a.vi)["changes"]


def _frame(structure: str, frame: int, *value: str) -> list[dict[str, Any]]:
    return [{"structure": structure, "frame": frame, "value": list(value)}]


def _wire_view(change: dict[str, Any]) -> tuple[Any, ...]:
    return (
        change["kind"],
        change["change"],
        change["label"],
        change["detail"],
        change["container_uid"],
        change["location_before"],
        change["location_after"],
    )


class TestIssue376Repro:
    """The reporter's two files: inside the Case Structure, frame "1" is rewired
    from Increment to Decrement."""

    A = DATA / "A" / "case.vi"
    B = DATA / "B" / "case.vi"

    def test_the_frame_change_shows_under_its_frame(self) -> None:
        assert diff_vi_files(self.A, self.B, fmt="text", warm_index=False).body == (
            '  case (selector):\n    "1":\n~     result = x-1 (was x+1)'
        )

    def test_the_reverse_change_shows_under_its_frame(self) -> None:
        assert diff_vi_files(self.B, self.A, fmt="text", warm_index=False).body == (
            '  case (selector):\n    "1":\n~     result = x+1 (was x-1)'
        )

    def test_files_named_differently_show_the_same_change(self, tmp_path: Path) -> None:
        old, new = tmp_path / "old.vi", tmp_path / "new.vi"
        old.write_bytes(self.A.read_bytes())
        new.write_bytes(self.B.read_bytes())
        assert diff_vi_files(old, new, fmt="text", warm_index=False).body == (
            '  case (selector):\n    "1":\n~     result = x-1 (was x+1)'
        )

    def test_json_places_the_change_in_the_frame(self) -> None:
        body = diff_vi_files(self.A, self.B, fmt="json", warm_index=False).body
        (change,) = json.loads(body)["changes"]
        assert _wire_view(change) == (
            "wire",
            "modified",
            "result",
            "← x-1 (was x+1)",
            "20",
            _frame("20", 1, "1"),
            _frame("20", 1, "1"),
        )

    def test_the_viewer_addresses_the_change_by_its_frame(self) -> None:
        html = diff_vi_files(self.A, self.B, fmt="html", warm_index=False).body
        found = re.search(r"const CHANGES = (\[.*?\]);\n", html, re.DOTALL)
        assert found is not None
        (change,) = json.loads(found[1])
        # The viewer opens `#frame=<structure uid>:<position>` from these.
        assert change["location_after"][-1]["structure"] == "20"
        assert change["location_after"][-1]["frame"] == 1
        assert 'data-lv-struct="20"' in html


class TestFrameWires:
    def test_one_frame_rewired(self, tmp_path: Path) -> None:
        text, changes = _diff(tmp_path, case_xml(INC, INC), case_xml(INC, DEC))
        assert text == f'{CASE_HEAD}\n    "1":\n~     x = x-1 (was x+1)'
        assert [_wire_view(c) for c in changes] == [
            (
                "wire",
                "modified",
                "x",
                "← x-1 (was x+1)",
                "600",
                _frame("600", 1, "1"),
                _frame("600", 1, "1"),
            )
        ]

    def test_two_frames_rewired_are_two_changes(self, tmp_path: Path) -> None:
        text, changes = _diff(tmp_path, case_xml(INC, INC), case_xml(DEC, INPUT))
        assert text == (
            f'{CASE_HEAD}\n    "0, Default":\n~     x = x-1 (was x+1)\n'
            '    "1":\n~     x = x-1 (was x+1)'
        )
        assert [(c["uid"], c["location_after"][0]["frame"]) for c in changes] == [
            ("632", 0),
            ("633", 1),
        ]

    def test_a_frame_left_unwired_is_removed_in_that_frame(
        self, tmp_path: Path
    ) -> None:
        text, changes = _diff(tmp_path, case_xml(INC, INC), case_xml(INC, None))
        assert text == f'{CASE_HEAD}\n    "1":\n-     x = x+1'
        assert [_wire_view(c) for c in changes] == [
            (
                "wire",
                "removed",
                "x",
                "← x+1",
                "600",
                _frame("600", 1, "1"),
                None,
            )
        ]

    def test_a_frame_newly_wired_is_added_in_that_frame(self, tmp_path: Path) -> None:
        text, changes = _diff(tmp_path, case_xml(INC, None), case_xml(INC, INC))
        assert text == f'{CASE_HEAD}\n    "1":\n+     x = x+1'
        assert [_wire_view(c) for c in changes] == [
            (
                "wire",
                "added",
                "x",
                "← x+1",
                "600",
                None,
                _frame("600", 1, "1"),
            )
        ]

    def test_the_same_source_through_two_frames_changes_only_the_unwired_one(
        self, tmp_path: Path
    ) -> None:
        text, changes = _diff(tmp_path, case_xml(INPUT, INPUT), case_xml(INPUT, None))
        assert text == f'{CASE_HEAD}\n    "1":\n-     x = x-1'
        assert [(c["change"], c["location_before"][0]["frame"]) for c in changes] == [
            ("removed", 1)
        ]

    def test_a_rekeyed_output_tunnel_keeps_its_wires(self, tmp_path: Path) -> None:
        text, changes = _diff(
            tmp_path, case_xml(INC, DEC), case_xml(INC, DEC, rekey_output=True)
        )
        assert text == ""
        assert changes == []

    def test_an_unchanged_case_reports_nothing(self, tmp_path: Path) -> None:
        text, changes = _diff(tmp_path, case_xml(INC, DEC), case_xml(INC, DEC))
        assert text == ""
        assert changes == []


class TestWrapping:
    """A structure that exists in one version only is looked through: wrapping
    code in it, or unwrapping it, is the structure's change alone."""

    def test_wrapping_in_a_case_adds_only_the_structure(self, tmp_path: Path) -> None:
        text, changes = _diff(tmp_path, bare_xml(), wrapped_case_xml())
        assert text == "+ case (x-1):"
        assert [(c["kind"], c["change"], c["uid"]) for c in changes] == [
            ("structure", "added", "500")
        ]

    def test_unwrapping_a_case_removes_only_the_structure(self, tmp_path: Path) -> None:
        text, changes = _diff(tmp_path, wrapped_case_xml(), bare_xml())
        assert text == "- case (x-1):"
        assert [(c["kind"], c["change"], c["uid"]) for c in changes] == [
            ("structure", "removed", "500")
        ]

    def test_wrapping_in_a_for_loop_adds_only_the_structure(
        self, tmp_path: Path
    ) -> None:
        text, changes = _diff(tmp_path, bare_xml(), wrapped_loop_xml())
        assert text == "+ for:"
        assert [(c["kind"], c["change"], c["uid"]) for c in changes] == [
            ("structure", "added", "400")
        ]

    def test_unwrapping_a_for_loop_removes_only_the_structure(
        self, tmp_path: Path
    ) -> None:
        text, changes = _diff(tmp_path, wrapped_loop_xml(), bare_xml())
        assert text == "- for:"
        assert [(c["kind"], c["change"], c["uid"]) for c in changes] == [
            ("structure", "removed", "400")
        ]


class TestBorderTerminals:
    def test_a_rewired_case_selector(self, tmp_path: Path) -> None:
        text, changes = _diff(tmp_path, case_xml(), case_xml(selector_from=NUMBER_B))
        assert text == "~ case selector terminal = x-1 (was x+1)"
        assert [_wire_view(c) for c in changes] == [
            (
                "wire",
                "modified",
                "case selector terminal",
                "← x-1 (was x+1)",
                None,
                [],
                [],
            )
        ]

    def test_a_rewired_for_loop_count(self, tmp_path: Path) -> None:
        text, changes = _diff(
            tmp_path, loop_xml("forLoop"), loop_xml("forLoop", control_from=NUMBER_B)
        )
        assert text == "~ count terminal = x-1 (was x+1)"
        assert [_wire_view(c) for c in changes] == [
            (
                "wire",
                "modified",
                "count terminal",
                "← x-1 (was x+1)",
                None,
                [],
                [],
            )
        ]

    def test_a_rewired_while_loop_stop_condition_is_inside_the_loop(
        self, tmp_path: Path
    ) -> None:
        text, changes = _diff(
            tmp_path,
            loop_xml("whileLoop"),
            loop_xml("whileLoop", control_from=FLAG_B),
        )
        assert text == (
            "~ loop conditional terminal = Not#2..not. x? (was Not#1..not. x?)"
        )
        assert [_wire_view(c) for c in changes] == [
            (
                "wire",
                "modified",
                "loop conditional terminal",
                "← Not#2..not. x? (was Not#1..not. x?)",
                "400",
                [],
                [],
            )
        ]

    def test_a_rewired_while_loop_output_tunnel_is_inside_the_loop(
        self, tmp_path: Path
    ) -> None:
        text, changes = _diff(
            tmp_path, loop_xml("whileLoop"), loop_xml("whileLoop", out_from=INPUT)
        )
        assert text == "~ x = iteration terminal (was x+1)"
        assert [_wire_view(c) for c in changes] == [
            (
                "wire",
                "modified",
                "x",
                "← iteration terminal (was x+1)",
                "400",
                [],
                [],
            )
        ]

    def test_a_tunnel_turned_shift_register_is_only_the_tunnel_change(
        self, tmp_path: Path
    ) -> None:
        text, changes = _diff(
            tmp_path, register_loop_xml(False), register_loop_xml(True)
        )
        assert text == (
            "  for:\n"
            "~   ▪ shift register (x+1): tunnel -> shift register\n"
            "~   ▪ shift register (x): last value tunnel -> shift register"
        )
        assert [(c["kind"], c["change"]) for c in changes] == [
            ("tunnel", "modified"),
            ("tunnel", "modified"),
        ]

    def test_a_rewired_condition_is_the_tunnels_own_detail(
        self, tmp_path: Path
    ) -> None:
        text, changes = _diff(
            tmp_path, conditional_loop_xml(81), conditional_loop_xml(91)
        )
        assert text == (
            "  for:\n"
            "~   ▪ conditional last value tunnel (x): condition = .not. x? "
            "(was .not. x?)"
        )
        assert [(c["kind"], c["change"], c["detail"]) for c in changes] == [
            ("tunnel", "modified", "condition ← .not. x? (was .not. x?)")
        ]


class TestTunnelIdentity:
    """Tunnels that LabVIEW re-keyed are paired by what they connect, not by
    their order."""

    def test_two_rekeyed_tunnels_from_one_wire_keep_their_wires(
        self, tmp_path: Path
    ) -> None:
        text, changes = _diff(
            tmp_path, two_tunnel_case_xml(), two_tunnel_case_xml(swapped=True)
        )
        assert text == ""
        assert changes == []


class TestEndLabels:
    """A wire end is named by its owner, as the node lines name it, where the bare
    names would read the same."""

    def test_two_tunnels_that_trade_wires_are_told_apart(self, tmp_path: Path) -> None:
        text, changes = _diff(
            tmp_path, two_tunnel_case_xml(), two_tunnel_case_xml(crossed=True)
        )
        wire_lines = [line for line in text.splitlines() if line.startswith("~")]
        assert (
            wire_lines
            == [
                "~     x = case-structure#600.in1 (was case-structure#600.in0)",
                "~     x = case-structure#600.in0 (was case-structure#600.in1)",
            ]
            * 2
        )
        assert {c["label"] for c in changes} == {"x"}

    def test_an_input_tunnel_is_named_by_its_structure(self, tmp_path: Path) -> None:
        text, changes = _diff(tmp_path, case_xml(), case_xml(input_from=NUMBER_A))
        assert text == "~ case-structure#600.in0 = x+1 (was x-1)"
        assert [c["label"] for c in changes] == ["case-structure#600.in0"]
