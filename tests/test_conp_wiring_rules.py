"""A pre-LV9 VI's connector-pane wiring rules come from the slot flags of its
``CONP`` Function descriptor (the VI has no ``VCTP``)."""

from __future__ import annotations

import json
import os
import struct
import subprocess
import sys
from pathlib import Path

import pytest

from lvkit.parser.conp_types import decode_conp_terminals
from lvkit.parser.flags import get_wiring_rule
from lvkit.parser.front_panel import parse_connector_pane_types
from lvkit.parser.models import (
    ParsedConnectorPane,
    ParsedConnectorPaneSlot,
    ParsedWiringRule,
)
from tests.samples import SAMPLES_ROOT

_JKI = SAMPLES_ROOT / "JKI-VI-Tester" / "source"
_SETUP_VI = _JKI / "Examples" / "Queue TestCase" / "setUp.vi"
_RUN_VI = _JKI / "Classes" / "TestCase" / "run.vi"

# JKI "Queue TestCase/setUp.vi": 12 slots, TD index 4 = Void (an empty slot).
_SLOT_INDICES = [3, 4, 4, 5, 4, 4, 4, 4, 6, 4, 4, 5]
_SLOT_FLAGS = bytes.fromhex(
    "0d08 0000 0000 0d0b 0000 0000 0000 0000 0a00 0000 0000 1200"
)


def _td(type_code: int, body: bytes, flags: int = 0x40) -> bytes:
    return struct.pack(">HBB", 4 + len(body), flags, type_code) + body


def _function_td(indices: list[int], flags: bytes) -> bytes:
    """A Function descriptor built by its layout: slots, function flags, pattern,
    the per-slot flags and the ``hasThrall`` word (0)."""
    body = struct.pack(f">H{len(indices)}H", len(indices), *indices)
    tail = struct.pack(">HH", 0x0300, 0x0078) + flags + b"\x00\x00"
    return _td(0xF0, body + tail, flags=0)


def _conp(function_td: bytes) -> bytes:
    """A pool of u32 count, Void descriptors 0-2, two ``Boolean`` ones, the
    Function descriptor last (index 5)."""
    void = _td(0x00, b"")
    boolean = _td(0x21, b"\x00\x00\x00")
    tds = [void, void, void, boolean, void, function_td]
    return struct.pack(">I", len(tds)) + b"".join(tds)


def _slot_flags(function_td: bytes) -> dict[int, int]:
    return {
        t.slot: t.flags for t in decode_conp_terminals(_conp(function_td)).terminals
    }


def test_slot_flags_decode_to_wiring_rules() -> None:
    indices = [3, 0, 0, 3, 0, 0, 0, 0, 3, 0, 0, 3]
    flags = _slot_flags(_function_td(indices, _SLOT_FLAGS))
    rules = {slot: get_wiring_rule(f) for slot, f in flags.items() if f is not None}
    assert rules == {
        0: ParsedWiringRule.RECOMMENDED,
        3: ParsedWiringRule.RECOMMENDED,
        8: ParsedWiringRule.RECOMMENDED,
        11: ParsedWiringRule.REQUIRED,
    }


def test_dynamic_dispatch_flag() -> None:
    flags = _slot_flags(_function_td([3], struct.pack(">H", 0x9000)))
    assert flags == {0: 0x9000}
    assert get_wiring_rule(0x9000) == ParsedWiringRule.DYNAMIC_DISPATCH


def test_body_truncated_before_flags_is_unreadable() -> None:
    indices = [3, 0, 3]
    slots = struct.pack(f">H{len(indices)}H", len(indices), *indices)
    head = slots + struct.pack(">HH", 0x0300, 0x0078)
    for cut in (head, head + struct.pack(">HH", 0x1200, 0x0800)):
        conp = decode_conp_terminals(_conp(_td(0xF0, cut, flags=0)))
        assert conp.terminals == []
        assert conp.failure is not None
        assert "shorter than its type's layout" in conp.failure


def test_parse_connector_pane_types_reads_conp_sidecar(tmp_path: Path) -> None:
    main = tmp_path / "x.xml"
    main.write_text("<LVSR/>")
    sidecar = tmp_path / "x_CONP.bin"
    indices = [3, 0, 3]
    sidecar.write_bytes(
        _conp(_function_td(indices, struct.pack(">3H", 0x1200, 0, 0x0800)))
    )
    pane = ParsedConnectorPane(
        pattern_id=1,
        slots=[
            ParsedConnectorPaneSlot(index=0, fp_dco_uid="a"),
            ParsedConnectorPaneSlot(index=2, fp_dco_uid="b"),
        ],
    )
    assert parse_connector_pane_types(main, pane) == {
        0: ParsedWiringRule.REQUIRED,
        2: ParsedWiringRule.RECOMMENDED,
    }


def _describe(vi: Path, *args: str) -> str:
    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "lvkit.cli",
            "describe",
            str(vi),
            "--no-auto-vilib",
            *args,
        ],
        capture_output=True,
        text=True,
        env={**os.environ, "BROWSER": "true"},
        timeout=300,
        check=False,
    )
    return result.stdout


def _front_panel_block(text: str) -> str:
    lines = text.splitlines()
    start = lines.index("  front-panel:")
    end = lines.index("  block-diagram:")
    return "\n".join(lines[start:end])


@pytest.mark.needs_samples
def test_pre_lv9_front_panel_terminals_show_their_rules() -> None:
    block = _front_panel_block(_describe(_SETUP_VI, "--format", "lvnet"))
    assert block == "\n".join(
        [
            "  front-panel:",
            "    in 'reference in'#215@11 : Class{'Queue TestCase.lvclass'} required",
            "    in 'error in (no error)'@8 : Error",
            "    out 'reference in'#259@3 : Class{'Queue TestCase.lvclass'}",
            "    out 'error out'@0 : Error",
        ]
    )


@pytest.mark.needs_samples
def test_pre_lv9_json_has_no_unknown_wiring_rule() -> None:
    data = json.loads(_describe(_SETUP_VI, "--format", "json", "-v"))
    rules = [t["wiring_rule"] for t in data["connector_pane"]["terminals"]]
    assert rules == ["required", "recommended", "recommended", "recommended"]


@pytest.mark.needs_samples
def test_lv9_front_panel_block_is_unchanged() -> None:
    block = _front_panel_block(_describe(_RUN_VI, "--format", "lvnet"))
    assert block == "\n".join(
        [
            "  front-panel:",
            "    in 'TestCase in'@11 : Class{'TestCase.lvclass'} required",
            "    in 'TestResult in (None: Create New)'@10 : "
            "Class{'TestResult.lvclass'}",
            "    in 'RunGlobalSetup'@7 : Boolean",
            "    in 'RunGlobalTearDown'@5 : Boolean",
            "    in 'error in (no error)'@8 : Error",
            "    out 'TestCase out'@3 : Class{'TestCase.lvclass'}",
            "    out 'TestResult out'@2 : Class{'TestResult.lvclass'}",
            "    out 'error out'@0 : Error",
            '    free-label#1365 with (text="JKI VI Tester for LabVIEW\\n'
            "http://jkisoft.com/vi-tester\\n"
            "Copyright (C) 2007-2009, JKI <info@jkisoft.com>\\n"
            'ALL RIGHTS RESERVED\\n")',
        ]
    )
