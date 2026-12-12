"""Block-diagram link-table decoding (``IUVI`` records of ``_LIbd.bin``)."""

from __future__ import annotations

import struct
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

from lvkit.cache_paths import LibraryRoots
from lvkit.extractor import extract_vi_xml
from lvkit.models import SharedVariableKind
from lvkit.parser.link_table import (
    IUseLink,
    LinkTableError,
    LinkTableVersion,
    SharedVariableLink,
    SharedVariableRecordKind,
    XNodeLink,
    decode_dyn_links,
    decode_iuse_links,
    decode_record_names,
    decode_shared_variable_links,
    decode_xnode_links,
    qualified_link_name,
    read_iuse_links,
    read_shared_variable_links,
)
from lvkit.text_encoding import labview_text_encoding
from tests.samples import SAMPLES_ROOT

SAMPLES = SAMPLES_ROOT
LV_ICON = SAMPLES / "ni-labview-icon-editor/resource/plugins/lv_icon.vi"

V20 = LinkTableVersion(20, 0, 0, 4)
V12 = LinkTableVersion(12, 0, 0, 4)
V86 = LinkTableVersion(8, 6, 0, 4)
V85 = LinkTableVersion(8, 5, 0, 4)
V82 = LinkTableVersion(8, 2, 0, 4)


def _pth0(tokens: list[bytes], tpval: int = 1) -> bytes:
    body = struct.pack(">HH", tpval, len(tokens)) + b"".join(
        bytes([len(t)]) + t for t in tokens
    )
    return b"PTH0" + struct.pack(">I", len(body)) + body


def build_iuvi_record(
    *,
    offset: int,
    name_parts: list[bytes],
    path_tokens: list[bytes],
    node_uids: list[int],
    link_flag: int = 0,
    version: LinkTableVersion = V20,
    ident: bytes = b"IUVI",
) -> bytes:
    """One ``IUVI`` record laid out as pylabview writes it, placed at absolute
    ``offset`` in the sidecar (the alignment steps count from the sidecar's
    start). Returns the bytes from the ``00 02`` item marker through the
    record's end."""
    buf = bytearray(b"\x00\x02" + ident)

    def pad(boundary: int) -> None:
        while (offset + len(buf)) % boundary:
            buf.append(0)

    pad(4)
    buf += struct.pack(">I", len(name_parts))
    for part in name_parts:
        buf += bytes([len(part)]) + part
    pad(2)
    buf += _pth0(path_tokens)
    if version.at_least(8, 6, 0, 1):
        buf += struct.pack(">I", link_flag)
    elif version.at_least(8, 5, 0, 1):
        buf += bytes([link_flag])
    if not version.at_least(8, 6, 0, 1):
        buf += struct.pack(">I", 0)  # held by heap-to-VI records before 8.6
    buf += struct.pack(">H", 0)  # type id
    if version.at_least(14, 0, 0, 3):
        buf += bytes([0x42])
    else:
        buf += struct.pack(">IQ", 1, 0) + b"\x00" * 4 + b"\x00" * 4 + b"\x00" * 4
    if version.at_least(12, 0, 0, 3):
        buf += struct.pack(">I", 0)
    buf += struct.pack(">I", len(node_uids))
    for uid in node_uids:
        buf += struct.pack(">I", uid)
    buf += _pth0([], tpval=0)
    buf += b"\x00"  # empty iuse string
    pad(2)
    return bytes(buf)


def _string32(text: str) -> bytes:
    raw = text.encode("ascii")
    return struct.pack(">I", len(raw)) + raw


def build_hpvl_record(
    *,
    offset: int,
    library: bytes,
    variable: bytes,
    persistent_id: str,
    node_uids: list[int],
    variable_type: str,
    name_parts: list[bytes] | None = None,
    network_path: str | None = None,
    guid_values: tuple[int, int] = (2, 3),
    layout_byte: int = 1,
    raw_tail: bytes | None = None,
    ident: bytes = b"HpVL",
) -> bytes:
    """One ``HpVL`` record laid out as LabVIEW 25.0 writes it (see the
    ``parser/link_table.py`` module docstring), placed at absolute ``offset`` in
    the sidecar. Returns the bytes from the ``00 02`` item marker through the
    record's end. A ``network_path`` gives the network-published layout, none the
    single-process one (opened by ``layout_byte``); ``guid_values`` are the two
    ``u16`` after the second GUID; ``raw_tail`` replaces everything after them
    up to the record's trailer."""
    buf = bytearray(b"\x00\x02" + ident)

    def pad(boundary: int) -> None:
        while (offset + len(buf)) % boundary:
            buf.append(0)

    pad(4)
    names = name_parts if name_parts is not None else [library, variable]
    buf += struct.pack(">I", len(names))
    for part in names:
        buf += bytes([len(part)]) + part
    pad(2)
    buf += _pth0([], tpval=0)
    buf += struct.pack(">I", 0)  # link flag
    buf += struct.pack(">H", 0)  # type id
    buf += bytes([0])  # no link reference follows (>= 14.0.0.3)
    item_type = b"NI_Variable_Variable"
    buf += bytes([len(item_type)]) + item_type
    buf += _string32("My Computer")
    buf += _string32(persistent_id)
    buf += struct.pack(">I", len(node_uids))
    for uid in node_uids:
        buf += struct.pack(">I", uid)
    buf += _string32("{6F4D119C-CAB7-415A-A879-AFA62CFCD56D}")
    buf += struct.pack(">HH", *guid_values)
    if raw_tail is not None:
        buf += raw_tail
    elif network_path is None:
        buf += bytes([layout_byte]) + struct.pack(">I", 1)
        buf += _string32(variable_type)
    else:
        buf += _string32(network_path)
        buf += bytes.fromhex("ffffffff000000010000000200000001")
        buf += _string32(variable_type)
    buf += bytes.fromhex("000000000003")
    return bytes(buf)


def test_decodes_a_one_part_name_with_every_uid() -> None:
    data = b"\x00\x01BDHP" + build_iuvi_record(
        offset=6,
        name_parts=[b"Data.vi"],
        path_tokens=[b"", b"NIIconEditor", b"Global Variables", b"Data.vi"],
        node_uids=[22767, 23163, 18698, 19484],
    )
    assert decode_iuse_links(data, V20) == [
        IUseLink(
            name_parts=("Data.vi",),
            path_tokens=("", "NIIconEditor", "Global Variables", "Data.vi"),
            link_flag=0,
            node_uids=(22767, 23163, 18698, 19484),
            path_type=1,
        )
    ]


def test_a_static_vi_reference_record_lists_the_reference_uid() -> None:
    """An ``SVVI`` record is how a Static VI Reference names its VI; it has an
    ``IUVI`` record's layout."""
    data = b"\x00\x01BDHP" + build_iuvi_record(
        offset=6,
        name_parts=[b"SSR_Write.vi"],
        path_tokens=[b"", b"utils", b"SSR_Write.vi"],
        node_uids=[944],
        link_flag=2,
        ident=b"SVVI",
    )
    assert decode_iuse_links(data, V20) == [
        IUseLink(
            name_parts=("SSR_Write.vi",),
            path_tokens=("", "utils", "SSR_Write.vi"),
            link_flag=2,
            node_uids=(944,),
            path_type=1,
        )
    ]


@pytest.mark.parametrize("name", ["Größe über.vi", "Ä" * 130 + ".vi"])
def test_a_wrapped_method_name_is_read_by_byte_length(name: str) -> None:
    raw = name.encode(labview_text_encoding())
    data = b"\x00\x01BDHP" + build_iuvi_record(
        offset=6,
        name_parts=[b"Cls.lvclass", b"\x01" + bytes([len(raw)]) + raw],
        path_tokens=[b"", b"Cls", b"Cls.lvclass"],
        node_uids=[5],
    )
    (link,) = decode_iuse_links(data, V20)
    assert link.name_parts == ("Cls.lvclass", name)


def test_a_call_by_reference_setup_record_lists_the_node_uid() -> None:
    """An ``SCVI`` record names the VI a Call By Reference or Start Asynchronous
    Call node has chosen in its setup; it has an ``IUVI`` record's layout."""
    data = b"\x00\x01BDHP" + build_iuvi_record(
        offset=6,
        name_parts=[b"niScope Close.vi"],
        path_tokens=[b"<instrlib>", b"niScope", b"niScope Close.vi"],
        node_uids=[121],
        ident=b"SCVI",
    )
    (link,) = decode_iuse_links(data, V20)
    assert link.name_parts == ("niScope Close.vi",)
    assert link.path_tokens == ("<instrlib>", "niScope", "niScope Close.vi")
    assert link.node_uids == (121,)


@pytest.mark.parametrize("version", [V20, V12, V86, V85, V82])
@pytest.mark.parametrize("lead", [0, 1, 2, 3])
def test_follows_alignment_and_version_layout(
    version: LinkTableVersion, lead: int
) -> None:
    prefix = b"\x00" * lead
    first = build_iuvi_record(
        offset=len(prefix),
        name_parts=[b"Lib.lvlib", b"Odd.vi", b"x"],
        path_tokens=[b"", b"a.vi"],
        node_uids=[7],
        link_flag=2,
        version=version,
    )
    second_offset = len(prefix) + len(first)
    second = build_iuvi_record(
        offset=second_offset,
        name_parts=[b"B.vi"],
        path_tokens=[b"", b"", b"B.vi"],
        node_uids=[],
        version=version,
    )
    links = decode_iuse_links(prefix + first + second, version)
    assert [link.name_parts for link in links] == [
        ("Lib.lvlib", "Odd.vi", "x"),
        ("B.vi",),
    ]
    assert [link.node_uids for link in links] == [(7,), ()]
    assert links[0].link_flag == (2 if version.at_least(8, 5, 0, 1) else 0)


def test_a_version_older_than_the_oldest_layout_is_an_error() -> None:
    data = build_iuvi_record(
        offset=0, name_parts=[b"A.vi"], path_tokens=[b"A.vi"], node_uids=[1]
    )
    with pytest.raises(LinkTableError, match="older than the oldest supported"):
        decode_iuse_links(data, LinkTableVersion(8, 0, 0, 4))


def test_a_malformed_record_is_an_error_not_skipped() -> None:
    data = build_iuvi_record(
        offset=0, name_parts=[b"A.vi"], path_tokens=[b"A.vi"], node_uids=[1]
    )
    with pytest.raises(LinkTableError):
        decode_iuse_links(data[:-12], V20)


def test_a_table_without_iuvi_records_is_empty() -> None:
    assert decode_iuse_links(b"\x00\x01BDHP\x00\x00\x00\x00", V20) == []


def test_qualified_link_name_rules() -> None:
    enc = "cp1252"
    assert qualified_link_name(["A.lvclass", "m.vi"], 0, None, enc) == "A.lvclass:m.vi"
    assert qualified_link_name(["\nToTable.vi"], 0, None, enc) == "ToTable.vi"
    assert (
        qualified_link_name(["Data.vi"], 2, "lv_icon.lvlib", enc)
        == "lv_icon.lvlib:Data.vi"
    )
    assert qualified_link_name(["Data.vi"], 0, "lv_icon.lvlib", enc) == "Data.vi"
    assert qualified_link_name(["", " "], 0, None, enc) is None


def _sidecar(vi: Path) -> tuple[Path, LinkTableVersion]:
    _bd, _fp, main_xml = extract_vi_xml(vi, roots=LibraryRoots())
    assert main_xml is not None
    version = ET.parse(main_xml).getroot().find(".//LVSR/Section/Version")
    assert version is not None
    return main_xml.with_name(main_xml.stem + "_LIbd.bin"), LinkTableVersion.from_lvsr(
        version
    )


@pytest.mark.needs_samples
def test_real_sidecar_lists_every_node_using_a_global_vi() -> None:
    libd, version = _sidecar(LV_ICON)
    by_name = {link.name_parts: link for link in read_iuse_links(libd, version)}
    data = by_name[("Data.vi",)]
    assert data.node_uids == (22767, 23163, 18698, 19484)
    assert data.path_tokens == ("", "NIIconEditor", "Global Variables", "Data.vi")


@pytest.mark.needs_samples
def test_real_sidecar_reads_a_node_per_subvi_call_not_just_the_first() -> None:
    libd, version = _sidecar(
        SAMPLES / "ni-labview-icon-editor/resource/plugins/lv_icon.vi"
    )
    links = read_iuse_links(libd, version)
    assert len(links) > 10
    assert any(len(link.node_uids) > 1 for link in links)
    assert all(link.path_tokens[-1].endswith(".vi") for link in links)


PICO_STATUS = SAMPLES / "picosdk-ni-labview-examples/shared/PicoStatus.vi"


@pytest.mark.needs_samples
def test_real_labview_85_sidecar_reads_the_u32_after_the_flag() -> None:
    """``PicoStatus.vi`` (saved in LabVIEW 8.5.0) calls ``Merge Errors.vi`` from
    node 431; its record holds a u32 between the flag and the type id, so
    reading the uid list 4 bytes early finds zeros."""
    libd, version = _sidecar(PICO_STATUS)
    assert version.at_least(8, 5, 0, 1)
    assert not version.at_least(8, 6, 0, 1)
    (link,) = read_iuse_links(libd, version)
    assert link.name_parts == ("Merge Errors.vi",)
    assert link.path_tokens == (
        "<vilib>",
        "Utility",
        "error.llb",
        "Merge Errors.vi",
    )
    assert link.link_flag == 0
    assert link.node_uids == (431,)


SV_SAMPLE = Path(__file__).parent / "corpus" / "issues" / "149" / "SV Sample.vi"
SV_NETWORK_SAMPLE = SV_SAMPLE.parent / "network" / "SV Sample.vi"
SV_PERSISTENT_ID = "{F7E00465-D283-4032-9E36-1D82BDC3CC46}"


def test_decodes_a_shared_variable_record_with_every_uid() -> None:
    data = b"\x00\x01BDHP" + build_hpvl_record(
        offset=6,
        library=b"SV Sample.lvlib",
        variable=b"Value",
        persistent_id=SV_PERSISTENT_ID,
        node_uids=[1033, 1112, 977],
        variable_type="Global",
    )
    assert decode_shared_variable_links(data, V20).links == [
        SharedVariableLink(
            library_parts=("SV Sample.lvlib",),
            variable_name="Value",
            kind=SharedVariableKind.SINGLE_PROCESS,
            persistent_id=SV_PERSISTENT_ID,
            item_type="NI_Variable_Variable",
            target="My Computer",
            node_uids=(1033, 1112, 977),
            second_guid="{6F4D119C-CAB7-415A-A879-AFA62CFCD56D}",
            second_guid_values=(2, 3),
            layout_byte=1,
            layout_values=(1,),
        )
    ]


@pytest.mark.parametrize("lead", [0, 1, 2, 3])
def test_shared_variable_records_follow_each_other(lead: int) -> None:
    prefix = b"\x00" * lead
    first = build_hpvl_record(
        offset=len(prefix),
        library=b"A.lvlib",
        variable=b"One",
        persistent_id="{1}",
        node_uids=[1],
        variable_type="Global",
    )
    second = build_hpvl_record(
        offset=len(prefix) + len(first),
        library=b"Bee.lvlib",
        variable=b"Two",
        persistent_id="{2}",
        node_uids=[2, 3],
        variable_type="Network",
        network_path=r"\\.\Bee\Two",
    )
    links = decode_shared_variable_links(prefix + first + second, V20).links
    assert [(link.library_qualified_name, link.variable_name) for link in links] == [
        ("A.lvlib", "One"),
        ("Bee.lvlib", "Two"),
    ]
    assert [link.kind for link in links] == [
        SharedVariableKind.SINGLE_PROCESS,
        SharedVariableKind.NETWORK,
    ]
    assert [link.node_uids for link in links] == [(1,), (2, 3)]


def test_a_record_of_another_kind_is_skipped_and_its_neighbours_read() -> None:
    hpvl = build_hpvl_record(
        offset=0,
        library=b"A.lvlib",
        variable=b"One",
        persistent_id="{1}",
        node_uids=[1],
        variable_type="Global",
    )
    other = b"\x00\x02VIVl" + b"\x00" * 40
    iuvi = build_iuvi_record(
        offset=len(hpvl) + len(other),
        name_parts=[b"B.vi"],
        path_tokens=[b"B.vi"],
        node_uids=[9],
    )
    data = hpvl + other + iuvi
    table = decode_shared_variable_links(data, V20)
    assert [link.variable_name for link in table.links] == ["One"]
    assert table.failures == []
    assert [link.name_parts for link in decode_iuse_links(data, V20)] == [("B.vi",)]


def _record(**overrides: object) -> bytes:
    args: dict[str, object] = {
        "offset": 0,
        "library": b"A.lvlib",
        "variable": b"One",
        "persistent_id": "{1}",
        "node_uids": [1, 2],
        "variable_type": "Global",
    }
    args.update(overrides)
    return build_hpvl_record(**args)  # type: ignore[arg-type]


def test_a_network_published_record_carries_its_path() -> None:
    data = _record(variable_type="Network", network_path=r"\\.\SV Sample\Value")
    table = decode_shared_variable_links(data, V20)
    assert table.failures == []
    (link,) = table.links
    assert link.kind is SharedVariableKind.NETWORK
    assert link.network_path == r"\\.\SV Sample\Value"
    assert link.layout_values == (0xFFFFFFFF, 1, 2, 1)
    assert link.node_uids == (1, 2)


def test_an_unknown_shared_variable_type_is_a_failure_not_skipped() -> None:
    table = decode_shared_variable_links(_record(variable_type="Elsewhere"), V20)
    assert table.links == []
    (failure,) = table.failures
    assert "fits neither Shared Variable layout" in failure.reason
    assert "'Elsewhere' where 'Global' was expected" in failure.reason
    assert failure.offset == 2
    assert failure.node_uids == (1, 2)


def test_a_type_that_disagrees_with_the_layout_is_a_failure() -> None:
    single_as_network = _record(variable_type="Network")
    network_as_single = _record(network_path="x", variable_type="Global")
    for data in (single_as_network, network_as_single):
        table = decode_shared_variable_links(data, V20)
        assert table.links == []
        assert "fits neither Shared Variable layout" in table.failures[0].reason


# The layout byte and the two u16 after the second GUID, as a LabVIEW 2025 project
# writes them: the first u16 differs per record, the second per VI.
SV_SINGLE_TAIL = bytes.fromhex("0000000001") + _string32("Global")


@pytest.mark.parametrize(
    ("guid_values", "layout_byte"),
    [((3, 2), 0), ((2, 3), 0), ((1, 2), 1), ((11, 6), 0)],
)
def test_a_single_process_record_is_decided_by_its_type_not_its_flag_byte(
    guid_values: tuple[int, int], layout_byte: int
) -> None:
    data = _record(guid_values=guid_values, layout_byte=layout_byte)
    table = decode_shared_variable_links(data, V20)
    assert table.failures == []
    (link,) = table.links
    assert link.kind is SharedVariableKind.SINGLE_PROCESS
    assert link.network_path is None
    assert link.second_guid_values == guid_values
    assert link.layout_byte == layout_byte
    assert link.layout_values == (1,)


def test_a_garbage_tail_is_a_typed_failure() -> None:
    data = _record(raw_tail=b"\x00\x00\x00\x00\x52\x54\x43\x00" * 3)
    table = decode_shared_variable_links(data, V20)
    assert table.links == []
    (failure,) = table.failures
    assert "fits neither Shared Variable layout" in failure.reason
    assert failure.node_uids == (1, 2)


def test_consecutive_records_with_a_flag_byte_of_zero_each_decode() -> None:
    first = _record(offset=0, variable=b"One", guid_values=(1, 3), layout_byte=0)
    second = _record(
        offset=len(first), variable=b"Two", guid_values=(2, 3), layout_byte=0
    )
    next_record = b"\x00\x02VRTC" + b"\x00" * 40
    table = decode_shared_variable_links(first + second + next_record, V20)
    assert table.failures == []
    assert [link.variable_name for link in table.links] == ["One", "Two"]
    assert [link.second_guid_values for link in table.links] == [(1, 3), (2, 3)]


def _splice_fixture_tail(guid_values: bytes, tail: bytes) -> bytes:
    """The committed single-process sidecar with everything after its second GUID
    replaced by ``guid_values`` and ``tail`` (and its trailer kept)."""
    libd, version = _sidecar(SV_SAMPLE)
    data = libd.read_bytes()
    guid = b"{6F4D119C-CAB7-415A-A879-AFA62CFCD56D}"
    head_end = data.index(guid) + len(guid)
    old = bytes.fromhex("000200030100000001") + _string32("Global")
    assert data[head_end : head_end + len(old)] == old
    return data[:head_end] + guid_values + tail + data[head_end + len(old) :]


@pytest.mark.parametrize("guid_values", ["00030002", "00020003"])
def test_the_committed_record_with_a_zero_flag_byte_is_single_process(
    guid_values: str,
) -> None:
    _, version = _sidecar(SV_SAMPLE)
    data = _splice_fixture_tail(bytes.fromhex(guid_values), SV_SINGLE_TAIL)
    table = decode_shared_variable_links(data, version)
    assert table.failures == []
    (link,) = table.links
    assert link.kind is SharedVariableKind.SINGLE_PROCESS
    assert link.library_parts == ("SV Sample.lvlib",)
    assert link.node_uids == (1033, 1112, 977)
    assert link.second_guid_values == tuple(
        struct.unpack(">HH", bytes.fromhex(guid_values))
    )
    assert link.layout_byte == 0


def test_the_committed_record_with_a_garbage_tail_is_a_failure() -> None:
    _, version = _sidecar(SV_SAMPLE)
    data = _splice_fixture_tail(bytes.fromhex("00020003"), b"\xde\xad\xbe\xef" * 6)
    table = decode_shared_variable_links(data, version)
    assert table.links == []
    (failure,) = table.failures
    assert failure.node_uids == (1033, 1112, 977)


def test_a_truncated_shared_variable_record_is_a_failure() -> None:
    data = _record()
    table = decode_shared_variable_links(data[:-20], V20)
    assert table.links == []
    (failure,) = table.failures
    assert failure.node_uids == (1, 2)


def test_a_failure_before_the_uid_list_has_no_uids() -> None:
    table = decode_shared_variable_links(_record()[:30], V20)
    (failure,) = table.failures
    assert failure.node_uids is None


def test_a_failed_record_does_not_stop_its_neighbours() -> None:
    bad = _record(offset=0, variable_type="Elsewhere")
    good = _record(offset=len(bad), variable=b"Two", node_uids=[9])
    table = decode_shared_variable_links(bad + good, V20)
    assert [link.variable_name for link in table.links] == ["Two"]
    assert len(table.failures) == 1


def test_an_unsupported_version_is_a_failure_not_an_exception() -> None:
    table = decode_shared_variable_links(_record(), LinkTableVersion(7, 0, 0, 4))
    assert table.links == []
    assert "older than the oldest supported layout" in table.failures[0].reason


def test_a_name_without_a_library_is_a_failure() -> None:
    data = _record(library=b"", variable=b"", name_parts=[b"One"])
    table = decode_shared_variable_links(data, V20)
    assert table.links == []
    assert "lacks a library and a variable" in table.failures[0].reason


def test_real_sidecar_names_the_library_and_every_node_of_the_variable() -> None:
    libd, version = _sidecar(SV_SAMPLE)
    table = read_shared_variable_links(libd, version)
    assert table.failures == []
    (link,) = table.links
    assert link == SharedVariableLink(
        library_parts=("SV Sample.lvlib",),
        variable_name="Value",
        kind=SharedVariableKind.SINGLE_PROCESS,
        persistent_id=SV_PERSISTENT_ID,
        item_type="NI_Variable_Variable",
        target="My Computer",
        node_uids=(1033, 1112, 977),
        second_guid="{6F4D119C-CAB7-415A-A879-AFA62CFCD56D}",
        second_guid_values=(2, 3),
        layout_byte=1,
        layout_values=(1,),
    )
    # the same ID the project records for the variable
    lvproj = SV_SAMPLE.with_suffix(".lvproj").read_text(encoding="utf-8-sig")
    assert f"varPersistentID:{SV_PERSISTENT_ID}" in lvproj
    assert read_iuse_links(libd, version) == []


def test_real_network_sidecar_names_the_library_and_the_network_path() -> None:
    libd, version = _sidecar(SV_NETWORK_SAMPLE)
    table = read_shared_variable_links(libd, version)
    assert table.failures == []
    (link,) = table.links
    assert link == SharedVariableLink(
        library_parts=("SV Sample.lvlib",),
        variable_name="Value",
        kind=SharedVariableKind.NETWORK,
        persistent_id=SV_PERSISTENT_ID,
        item_type="NI_Variable_Variable",
        target="My Computer",
        node_uids=(1112, 977, 1033),
        network_path=r"\\.\SV Sample\Value",
        second_guid="{A042DD0E-A89E-4630-9BDE-FFF8596DAC40}",
        second_guid_values=(2, 3),
        layout_values=(0xFFFFFFFF, 1, 2, 1),
    )


HPVR_NAME = [b"My Computer", b"SV Sample.lvlib", b"Value"]
HOST_PATH = r"\\host\SV Sample\Value"


def _hpvr(**overrides: object) -> bytes:
    return _record(
        ident=b"HpVr",
        name_parts=HPVR_NAME,
        node_uids=[1033, 1112],
        variable_type="Network",
        network_path=HOST_PATH,
        **overrides,
    )


def test_an_hpvr_record_drops_its_target_from_the_name() -> None:
    table = decode_shared_variable_links(_hpvr(), V20)
    assert table.failures == []
    (link,) = table.links
    assert link.record is SharedVariableRecordKind.HPVR
    assert link.target == "My Computer"
    assert link.library_parts == ("SV Sample.lvlib",)
    assert link.variable_name == "Value"
    assert link.kind is SharedVariableKind.NETWORK
    assert link.network_path == HOST_PATH
    assert link.node_uids == (1033, 1112)


def test_hpvl_and_hpvr_records_are_read_in_file_order() -> None:
    first = _record(offset=0, node_uids=[1])
    second = _hpvr(offset=len(first))
    links = decode_shared_variable_links(first + second, V20).links
    assert [link.record for link in links] == [
        SharedVariableRecordKind.HPVL,
        SharedVariableRecordKind.HPVR,
    ]


def test_an_hpvr_name_not_starting_with_its_target_is_a_failure() -> None:
    data = _record(
        ident=b"HpVr",
        name_parts=[b"Elsewhere", b"SV Sample.lvlib", b"Value"],
        node_uids=[5],
        variable_type="Network",
        network_path=HOST_PATH,
    )
    table = decode_shared_variable_links(data, V20)
    assert table.links == []
    (failure,) = table.failures
    assert failure.reason.startswith("HpVr record at offset 2:")
    assert "does not start with the record's target 'My Computer'" in failure.reason
    assert failure.node_uids == (5,)


def test_an_hpvr_name_without_a_library_after_the_target_is_a_failure() -> None:
    data = _record(
        ident=b"HpVr",
        name_parts=[b"My Computer", b"Value"],
        variable_type="Network",
        network_path=HOST_PATH,
    )
    table = decode_shared_variable_links(data, V20)
    assert "lacks a library and a variable" in table.failures[0].reason


def _dyn_record(extra: int, uids: list[int]) -> bytes:
    """A raw ``DyOM`` record after a list-item marker, then the next item's."""
    buf = bytearray(b"\x00\x02DyOM")

    def align(n: int) -> None:
        while len(buf) % n:
            buf.append(0)

    align(4)
    buf += struct.pack(">I", 2)
    for part in (b"Cls.lvclass", b"\x01\x05id.vi"):
        buf += bytes([len(part)]) + part
    align(2)
    components = [b"", b"Classes", b"Cls.lvclass"]
    body = struct.pack(">HH", 1, len(components)) + b"".join(
        bytes([len(c)]) + c for c in components
    )
    buf += b"PTH0" + struct.pack(">I", len(body)) + body
    buf += struct.pack(">I", 0)  # flag
    align(4)
    buf += struct.pack(">Q", 0x0001000000000009) + bytes([0, 1, 0])
    buf += struct.pack(">I", 2) + b"\x00\x01"  # API content
    align(4)
    buf += b"\x00" * extra
    buf += struct.pack(">I", len(uids)) + b"".join(struct.pack(">I", u) for u in uids)
    buf += b"\x00\x02IUVI"
    return bytes(buf)


@pytest.mark.parametrize(
    ("major", "extra"), [(16, 0), (17, 4), (19, 4), (20, 8), (21, 8)]
)
def test_dyn_link_reads_the_method_class_path_and_call_uids(
    major: int, extra: int
) -> None:
    data = _dyn_record(extra, [365, 1024])
    (link,) = decode_dyn_links(data, LinkTableVersion(major, 0, 0, 4))
    assert link.name_parts == ("Cls.lvclass", "id.vi")
    assert link.path_tokens == ("", "Classes", "Cls.lvclass")
    assert link.node_uids == (365, 1024)


def test_dyn_link_with_the_wrong_version_size_is_an_error() -> None:
    with pytest.raises(LinkTableError):
        decode_dyn_links(_dyn_record(8, [365]), LinkTableVersion(17, 0, 0, 4))


def test_the_saved_version_comes_from_the_save_record_else_the_version_block() -> None:
    release = 'Major="8" Minor="2" Bugfix="0" Stage="release" Build="0"'
    save_record = ET.fromstring(
        f"<VI><LVSR><Section><Version {release} /></Section></LVSR></VI>"
    )
    version_block = ET.fromstring(
        f'<VI><LVSR><Section Format="bin" /></LVSR>'
        f"<vers><Section><Version {release} /></Section></vers></VI>"
    )
    assert LinkTableVersion.of_vi(save_record) == V82
    assert LinkTableVersion.of_vi(version_block) == V82
    assert LinkTableVersion.of_vi(ET.fromstring("<VI />")) is None


@pytest.mark.parametrize("version", [V20, V12, V86], ids=["20", "12", "8.6"])
def test_decodes_an_xnode_record_with_its_library_path_and_uids(
    version: LinkTableVersion,
) -> None:
    """An ``XNXI`` record starts as an ``IUVI`` record does (pylabview
    ``LinkObjXNodeToXInterface``: ``parseOffsetLinkSaveInfo``); the decoder reads
    its library path and the uid of every XNode of the library."""
    record = build_iuvi_record(
        offset=0,
        name_parts=[b"Error Ring.xnode"],
        path_tokens=[b"<vilib>", b"ErrorRing", b"Error Ring.xnode"],
        node_uids=[497, 1008],
        version=version,
        ident=b"XNXI",
    )
    assert decode_xnode_links(record, version) == [
        XNodeLink(
            path_tokens=("<vilib>", "ErrorRing", "Error Ring.xnode"),
            node_uids=(497, 1008),
        )
    ]


# The ``TCPI`` records of two LabVIEW 20 VIs of the actor-framework corpus, cut
# from their ``LIbd`` sidecars (the offset of the first byte is kept: the head's
# alignment counts from the start of the sidecar).
#
# ``Concrete Message Rescripter/Cleanup.vi``, record at offset 392: the name list
# holds only the wrapped empty name ``07 00`` (the class is in the path).
_TCPI_CLEANUP = (
    b"\x00\x02TCPI\x00\x00\x00\x00\x00\x01\x02\x07\x00\x00PTH0\x00\x00\x00)\x00\x01"
    b"\x00\x02\x00#Concrete Message Rescripter.lvclass\x00\x00\x00\x02\x00\x00\x00\x00"
    b"\x01\x00\x00\x00\x00\x00\x03\x01\x01\x00\x00\x00\x00\x02\x00\x00\x00\x00\x00\x00"
    b"\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x01\x00\x00\x01M\x00\x03"
)
# ``Message Enqueuer/Enqueue.vi``, record at offset 614: the class's own name,
# then the wrapped empty name.
_TCPI_ENQUEUE = (
    b"\x00\x02TCPI\x00\x00\x00\x02\x0fMessage.lvclass\x02\x07\x00\x00PTH0\x00\x00\x00"
    b"\x1e\x00\x01\x00\x04\x00\x00\x07Message\x0fMessage.lvclass\x00\x00\x00\x03\x00"
    b"\x00\x00\x01\x00\x00\x00\x00\x00\x00\x00\x01\x00\x00\x00\x00\x02\x00\x00\x00"
    b"\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x01\x00\x00\x01\xb8\x00\x03"
)


@pytest.mark.parametrize(
    ("record", "offset", "names"),
    [
        (_TCPI_CLEANUP, 392, ()),
        (_TCPI_ENQUEUE, 614, ("Message.lvclass",)),
    ],
)
def test_a_tcpi_record_names_only_the_class_not_its_wrapped_empty_name(
    record: bytes, offset: int, names: tuple[str, ...]
) -> None:
    data = bytes(offset) + record
    path = data.index(b"PTH0")
    found = decode_record_names(data, V20)
    assert found[path].ident == "TCPI"
    assert found[path].name_parts == names
