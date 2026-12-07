"""A reference type prints in LabVIEW's words (``Queue refnum{Error}``, ``VI
refnum``, ``.NET refnum{...}``) in every view, and lvnet reads those words back
to the same type."""

from __future__ import annotations

import pytest

from lvkit.graph.lvnet_type_read import TypeTable
from lvkit.graph.lvnet_type_write import type_text
from lvkit.models import EventRegRow, LVType, LVTypeKind
from lvkit.refnum_kinds import (
    REFNUM_KINDS,
    ServerClass,
    refnum_kind_words,
)


def _refnum(
    ref_type: str | None,
    *,
    server_class: ServerClass | None = None,
    class_id: int | None = None,
    element: LVType | None = None,
    classname: str | None = None,
    event_name: str | None = None,
) -> LVType:
    return LVType(
        kind=LVTypeKind.PRIMITIVE,
        underlying_type="Refnum",
        ref_type=ref_type,
        server_class=server_class,
        class_id=class_id,
        element_type=element,
        classname=classname,
        user_event_name=event_name,
        # An Event Registration lists its events as rows; the parser sets the
        # element only as the one row's type.
        event_rows=(
            (EventRegRow(None, 1, element),)
            if ref_type == "EventReg" and element is not None
            else None
        ),
    )


def _dbl() -> LVType:
    return LVType(kind=LVTypeKind.PRIMITIVE, underlying_type="NumFloat64")


def _string() -> LVType:
    return LVType(kind=LVTypeKind.PRIMITIVE, underlying_type="String")


_KIND_WORDS = {
    "Occurrence": "Occurrence refnum",
    "Menu": "Menu refnum",
    "DataSocket": "DataSocket refnum",
    "ByteStream": "Byte Stream File refnum",
    "DataLog": "Data Log File refnum",
    "TCPNetConn": "TCP Network Connection refnum",
    "UDPNetConn": "UDP Network Connection refnum",
    "IrdaNetConn": "IrDA Network Connection refnum",
    "BluetoothCon": "Bluetooth Network Connection refnum",
    "DotNet": ".NET refnum",
    "AutoRef": "Automation refnum",
    "Callback": "Event Callback refnum",
    "Imaq": "IMAQ Session refnum",
    "TDMSFile": "TDMS File refnum",
    "Queue": "Queue refnum",
    "NotifierRef": "Notifier refnum",
    "DataValueRef": "Data Value Reference refnum",
    "UserEvent": "User Event refnum",
    "EventReg": "Event Registration refnum",
    "VisaRef": "VISA Resource Name refnum",
    "IVIRef": "IVI refnum",
    "UsrDefndTag": "UsrDefndTag refnum",
    "UsrDefined": "UsrDefined refnum",
    "UsrDefTagFlt": "UsrDefTagFlt refnum",
}


_TYPE_WORDS = {
    "Occurrence": "OccurrenceRefnum",
    "Menu": "MenuRefnum",
    "DataSocket": "DataSocketRefnum",
    "ByteStream": "ByteStreamFileRefnum",
    "DataLog": "DataLogFileRefnum",
    "TCPNetConn": "TCPNetworkConnectionRefnum",
    "UDPNetConn": "UDPNetworkConnectionRefnum",
    "IrdaNetConn": "IrDANetworkConnectionRefnum",
    "BluetoothCon": "BluetoothNetworkConnectionRefnum",
    "DotNet": "DotNetRefnum",
    "AutoRef": "AutomationRefnum",
    "Callback": "EventCallbackRefnum",
    "Imaq": "IMAQSessionRefnum",
    "TDMSFile": "TDMSFileRefnum",
    "Queue": "QueueRefnum",
    "NotifierRef": "NotifierRefnum",
    "DataValueRef": "DataValueRefnum",
    "UserEvent": "UserEventRefnum",
    "EventReg": "EventRegistrationRefnum",
    "VisaRef": "VISAResourceNameRefnum",
    "IVIRef": "IVIRefnum",
    "UsrDefndTag": "UserDefinedTagRefnum",
    "UsrDefined": "UserDefinedRefnum",
    "UsrDefTagFlt": "UserDefinedTagFltRefnum",
}


@pytest.mark.parametrize("binary", sorted(_KIND_WORDS))
def test_each_kind_prints_its_words_in_every_type_view(binary: str) -> None:
    lv_type = _refnum(binary)
    expected = _KIND_WORDS[binary]
    assert lv_type.type_descriptor() == expected
    assert lv_type.type_descriptor(expand_named=False) == expected
    assert type_text(lv_type) == _TYPE_WORDS[binary]


def test_the_table_lists_exactly_the_kinds_these_tests_name() -> None:
    plain = {k.binary for k in REFNUM_KINDS if k.binary != "LVObjCtl"}
    assert plain == set(_KIND_WORDS)


def test_a_generic_vi_server_reference_names_its_class() -> None:
    cases = [
        (ServerClass.VI, "VI refnum"),
        (ServerClass.APPLICATION, "Application refnum"),
        ("Project", "Control refnum"),
        (None, "Control refnum"),
    ]
    for server_class, expected in cases:
        lv_type = _refnum("LVObjCtl", server_class=server_class)
        assert lv_type.type_descriptor() == expected
        text = type_text(lv_type)
        assert text == f"VIServerRefnum{{{server_class or '?'}}}"
        assert TypeTable().read(text) == lv_type


def test_a_generic_vi_server_reference_of_no_known_class_keeps_its_number() -> None:
    lv_type = _refnum("LVObjCtl", class_id=66)
    assert lv_type.type_descriptor() == "Control refnum"
    text = type_text(lv_type)
    assert text == "VIServerRefnum{?(class-id=66)}"
    assert TypeTable().read(text) == lv_type
    typed = _refnum("LVObjCtl", class_id=66, element=_dbl())
    assert type_text(typed) == "VIServerRefnum{?(class-id=66), value : DBL}"
    assert TypeTable().read(type_text(typed)) == typed


def test_a_refnum_carries_its_type_in_braces() -> None:
    queue = _refnum("Queue", element=_dbl())
    assert queue.type_descriptor() == "Queue refnum{DBL}"
    assert type_text(queue) == "QueueRefnum{DBL}"
    notifier = _refnum("NotifierRef", element=_string())
    assert notifier.type_descriptor() == "Notifier refnum{String}"


def test_a_user_event_keeps_its_event_name() -> None:
    event = _refnum("UserEvent", element=_dbl(), event_name="stopped")
    assert event.type_descriptor() == "User Event refnum{stopped: DBL}"
    assert type_text(event) == "UserEventRefnum{'stopped' : DBL}"


def test_a_generic_reference_prints_bare_refnum() -> None:
    for ref_type in ("Generic", None):
        lv_type = _refnum(ref_type)
        assert lv_type.type_descriptor() == "refnum"
        assert type_text(lv_type) == "Refnum"


def test_a_class_reference_prints_its_class_name_alone() -> None:
    lv_type = _refnum("UDClassInst", classname="Lib.lvlib:Cls.lvclass")
    assert lv_type.type_descriptor() == "Lib.lvlib:Cls.lvclass"
    assert type_text(lv_type) == "Class{'Lib.lvlib:Cls.lvclass'}"


def test_a_kind_with_no_ni_name_prints_its_binary_name() -> None:
    for binary in ("FIFORef", "UsrDefined", "UsrDefndTag", "UsrDefTagFlt"):
        assert _refnum(binary).type_descriptor() == f"{binary} refnum"


def _rows() -> list[tuple[str, ServerClass | None]]:
    return [(kind.binary, kind.server_class) for kind in REFNUM_KINDS]


@pytest.mark.parametrize(("binary", "server_class"), _rows())
def test_every_row_reads_back_to_the_same_type(
    binary: str, server_class: ServerClass | None
) -> None:
    for element in (None, _dbl()):
        original = _refnum(binary, server_class=server_class, element=element)
        text = type_text(original)
        rebuilt = TypeTable().read(text)
        assert rebuilt is not None
        assert rebuilt.ref_type == binary
        assert rebuilt.server_class == server_class
        assert (rebuilt.element_type is not None) == (element is not None)
        assert type_text(rebuilt) == text
        assert refnum_kind_words(
            rebuilt.ref_type, rebuilt.server_class
        ) == refnum_kind_words(binary, server_class)


def test_an_unknown_kind_reads_back_unchanged() -> None:
    mystery = _refnum("Mystery Thing", element=_dbl())
    assert type_text(mystery) == "Refnum{'Mystery Thing', DBL}"
    rebuilt = TypeTable().read(type_text(mystery))
    assert rebuilt is not None and rebuilt.ref_type == "Mystery Thing"
    bare = _refnum("Mystery Thing")
    assert type_text(bare) == "Refnum{'Mystery Thing'}"
    assert TypeTable().read(type_text(bare)) == bare


def test_the_machine_kind_stays_the_binary_name() -> None:
    lv_type = _refnum("NotifierRef", element=_dbl())
    assert lv_type.ref_type == "NotifierRef"
