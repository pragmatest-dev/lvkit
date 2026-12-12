"""CONP connector-pane type-pool decoding — the authoritative, fully-named type
source for pre-LV9 VIs (``conp_types``).

Hermetic tests hand-build CONP byte streams (pinning the binary format); the
``needs_samples`` tests prove end-to-end recovery on real LabVIEW 8.2 VIs.
"""

from __future__ import annotations

import struct
from pathlib import Path

import pytest

from lvkit.parser.conp_types import ConpTerminals, decode_conp_terminals
from tests.samples import SAMPLES_ROOT


def _td(type_code: int, body: bytes, flags: int = 0x40) -> bytes:
    """One TypeDesc: u16 total_len (incl. these 2 bytes), u8 flags, u8 type."""
    return struct.pack(">HBB", 4 + len(body), flags, type_code) + body


def _class_names(*names: str) -> bytes:
    """A class refnum's name section: a length byte covering the length-prefixed
    parts and their zero terminator, padded to an even size."""
    parts = b"".join(bytes([len(n)]) + n.encode("latin1") for n in names) + b"\x00"
    total = len(parts)
    return bytes([total]) + parts + (b"\x00" if (total + 1) % 2 else b"")


def _pstr(s: str) -> bytes:
    return bytes([len(s)]) + s.encode("latin1")


def _function(*slots: int) -> bytes:
    """A connector-pane (Function) descriptor built by its layout: the slots, a
    zero function flags word and pattern, a zero flags word per slot and a zero
    ``hasThrall``."""
    count = len(slots)
    body = struct.pack(f">H{count}H", count, *slots)
    body += struct.pack(f">HH{count}HH", 0, 0, *([0] * count), 0)
    return _td(0xF0, body, flags=0)


def _conp(*tds: bytes) -> bytes:
    return struct.pack(">I", len(tds)) + b"".join(tds)


def test_error_cluster_fields_and_terminal_recovered():
    """A cluster names its fields by index into earlier TDs; the connector-pane
    map (0xf0) names the terminal slots."""
    tds = [
        _td(0x21, _pstr("status")),  # [0] Boolean
        _td(0x03, _pstr("code")),  # [1] I32
        _td(0x30, b"\xff\xff\xff\xff" + _pstr("source")),  # [2] String
        _td(
            0x50,
            struct.pack(">HHHH", 3, 0, 1, 2)  # [3] Cluster refs 0,1,2
            + _pstr("error out"),
        ),
        _function(3),  # [4] conpane: slot0->TD3
    ]
    terms = decode_conp_terminals(_conp(*tds)).terminals
    assert len(terms) == 1
    t = terms[0]
    assert t.slot == 0 and t.name == "error out"
    assert t.lv_type is not None and t.lv_type.kind == "cluster"
    assert [f.name for f in (t.lv_type.fields or [])] == ["status", "code", "source"]
    # Named status/code/source -> the shared error-cluster detector fires.
    assert t.lv_type.type_descriptor() == "Error"


def test_empty_conp_returns_no_terminals():
    """An LV9+ VI carries a 2-byte empty CONP stub (types are in VCTP)."""
    assert decode_conp_terminals(b"\x00\x00") == ConpTerminals()
    assert decode_conp_terminals(struct.pack(">I", 0)) == ConpTerminals()


def test_void_slots_are_skipped():
    """Empty connector-pane slots point at a Void (0x00) TD and yield no
    terminal."""
    tds = [
        _td(0x00, b"", flags=0),  # [0] Void
        _td(0x0A, _pstr("x")),  # [1] DBL
        _function(0, 1),  # slots: void, TD1
    ]
    terms = decode_conp_terminals(_conp(*tds)).terminals
    assert [t.slot for t in terms] == [1]
    assert terms[0].lv_type is not None
    assert terms[0].lv_type.type_descriptor() == "DBL"


def test_refnum_kind_and_class_name():
    """A refnum's u16 sub-kind maps to a RefType (``Queue refnum``); a class
    refnum (UDClassInst) additionally carries its ``.lvclass`` name."""
    queue = _td(0x70, struct.pack(">HH", 18, 0) + _pstr("queue"))
    cls = _td(
        0x70,
        struct.pack(">H", 30)
        + b"\x00" * 6
        + _class_names("Foo.lvclass")
        + _pstr("obj in"),
    )
    tds = [queue, cls, _function(0, 1)]
    terms = decode_conp_terminals(_conp(*tds)).terminals
    by_slot = {t.slot: t for t in terms}
    assert by_slot[0].lv_type is not None
    assert by_slot[0].lv_type.type_descriptor() == "Queue refnum"
    assert by_slot[1].lv_type is not None
    assert by_slot[1].lv_type.type_descriptor() == "Foo.lvclass"


def test_class_refnum_label_follows_class_name():
    """A class refnum is ``[class name][terminal label]``. The class name is the
    TYPE; the label follows it. LabVIEW's default label for a dynamic-dispatch
    terminal is its class name, disambiguated ``<class> 2`` for a second
    same-class terminal -- that IS the label, not garbled."""
    cls = _td(
        0x70,
        struct.pack(">H", 30)
        + b"\x00" * 6
        + _class_names("Class1.lvclass")
        + _pstr("Class1.lvclass 2"),
    )
    terms = decode_conp_terminals(_conp(cls, _function(0))).terminals
    assert len(terms) == 1
    assert terms[0].lv_type is not None
    assert terms[0].lv_type.classname == "Class1.lvclass"  # the TYPE
    assert terms[0].lv_type.class_file == "Class1.lvclass"
    assert terms[0].name == "Class1.lvclass 2"  # the LABEL

    # A developer-renamed terminal sits in the same slot.
    renamed = _td(
        0x70,
        struct.pack(">H", 30)
        + b"\x00" * 6
        + _class_names("Class1.lvclass")
        + _pstr("reference in"),
    )
    t = decode_conp_terminals(_conp(renamed, _function(0))).terminals[0]
    assert t.name == "reference in"


def test_a_library_qualified_class_name_keeps_its_parts():
    cls = _td(
        0x70,
        struct.pack(">H", 30)
        + b"\x00" * 6
        + _class_names("Lib.lvlib", "Class1.lvclass")
        + _pstr("obj in"),
    )
    terms = decode_conp_terminals(_conp(cls, _function(0))).terminals
    lv_type = terms[0].lv_type
    assert lv_type.classname == "Lib.lvlib:Class1.lvclass"
    assert lv_type.class_file == "Class1.lvclass"
    assert terms[0].name == "obj in"


def test_a_refnum_without_a_label_flag_has_no_name():
    queue = _td(0x70, struct.pack(">HH", 18, 0), flags=0)
    terms = decode_conp_terminals(_conp(queue, _function(0))).terminals
    assert terms[0].name is None


def test_malformed_conp_says_why():
    conp = decode_conp_terminals(b"\xff\xff\xff\xff\x00\x0c")
    assert conp.terminals == []
    assert conp.failure is not None and "ends inside descriptor 0" in conp.failure


# --- end-to-end on real LabVIEW 8.2 VIs -------------------------------------

_SAMPLES = SAMPLES_ROOT


def _labels(vi_path: Path) -> set[str]:
    from lvkit.mcp.server import _load_one

    g, name = _load_one(str(vi_path))
    terms = [
        *g.get_inputs(name, public_only=False),
        *g.get_outputs(name, public_only=False),
    ]
    return {t.type_descriptor() for t in terms}


_NEW_VI = _SAMPLES / "JKI-VI-Tester" / "source" / "Classes" / "TestSuite" / "New.vi"


@pytest.mark.needs_samples
@pytest.mark.skipif(not _NEW_VI.exists(), reason="JKI-VI-Tester sample absent")
def test_lv82_class_refnum_resolves_to_class_name():
    """A pre-LV9 class method's dynamic-dispatch terminal resolves to its class
    name via CONP (the class name isn't in the FP heap)."""
    labels = _labels(_NEW_VI)
    assert "TestSuite.lvclass" in labels, labels
    assert "class" not in labels, labels  # no bare family word left


_LV82_VI = (
    _SAMPLES
    / "JKI-VI-Tester"
    / "source"
    / "Build Support"
    / "Package Builder Utilities"
    / "Auto Increment Package Version__JKI_RIGHT_CLICK_BUILD_SUPPORT.vi"
)


@pytest.mark.needs_samples
@pytest.mark.skipif(not _LV82_VI.exists(), reason="JKI-VI-Tester sample absent")
def test_lv82_terminal_names_recovered_from_conp():
    """Pre-LV9 controls have no resolvable FP-heap label (they fall back to
    ``control_<uid>``); CONP carries the real connector-pane terminal names."""
    from lvkit.mcp.server import _load_one

    g, name = _load_one(str(_LV82_VI))
    terms = [
        *g.get_inputs(name, public_only=False),
        *g.get_outputs(name, public_only=False),
    ]
    names = {t.name for t in terms}
    assert {"error out", "Version String In", "Version String Out"} <= names, names
    assert not any((n or "").startswith("control_") for n in names), names


@pytest.mark.needs_samples
@pytest.mark.skipif(not _LV82_VI.exists(), reason="JKI-VI-Tester sample absent")
def test_conp_slot_alignment_agrees_with_control_type():
    """The whole CONP overlay rests on CONP slot order == FPHb conpane order. A
    misalignment would land (say) a cluster type on a string control while still
    producing plausible-looking output. Cross-check: each resolved terminal's
    FP-heap control_type family must agree with its CONP-resolved type kind."""
    from lvkit.mcp.server import _load_one

    # control_type -> predicate the faithful label must satisfy if aligned.
    agrees = {
        "stdClust": lambda lbl: (
            lbl == "Error" or lbl.startswith(("cluster", "cluster{"))
        ),
        # A typedef'd ring renders as ``<Name>{items}``; an anonymous one as
        # ``enum{items}``.
        "stdRing": lambda lbl: lbl.startswith("enum{") or lbl.endswith("}"),
        "stdString": lambda lbl: lbl == "String",
    }
    g, name = _load_one(str(_LV82_VI))
    terms = [
        *g.get_inputs(name, public_only=False),
        *g.get_outputs(name, public_only=False),
    ]
    checked = 0
    for t in terms:
        control_type = getattr(t, "control_type", None) or ""
        pred = agrees.get(control_type)
        if pred is None:
            continue
        checked += 1
        assert pred(t.type_descriptor()), (
            f"slot misalignment? {control_type} control resolved to "
            f"{t.type_descriptor()!r}"
        )
    assert checked >= 3  # this VI has clusters, a ring, and strings
