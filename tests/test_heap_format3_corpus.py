"""Format 3 heaps (``BDHc`` / ``FPHc``) on the corpus: twin VIs saved by LabVIEW
8.6 and 21.0 from one source read to the same uids."""

from __future__ import annotations

from pathlib import Path
from xml.etree import ElementTree

import pytest

from lvkit.cache_paths import LibraryRoots
from lvkit.extractor import extract_vi_xml
from lvkit.parser.vi import parse_vi
from tests.samples import sample

pytestmark = [pytest.mark.slow, pytest.mark.needs_samples]

_CODE = Path("labview_book/code")
_FUNDAMENTALS = _CODE / "Programming_Fundamentals/控件的局部变量和属性/SubVIs"

# (8.6 VI with format 3 heaps, 21.0 twin with format 2 heaps)
_TWINS = [
    (_FUNDAMENTALS / "save.vi", _FUNDAMENTALS / "InQueue.vi"),
    (
        _CODE / "Measurement_Applications/“采集、处理、显示”型程序的结构模型/daq.vi",
        _FUNDAMENTALS / "daq.vi",
    ),
]


_Identity = tuple[str, str | None, str]


def _identities(xml_path: Path) -> list[_Identity]:
    """``(tag, class, uid)`` of every heap element that has a uid, in order."""
    return [
        (element.tag, element.get("class"), uid)
        for element in ElementTree.parse(xml_path).iter()
        if (uid := element.get("uid")) is not None
    ]


def _is_subsequence(part: list[_Identity], whole: list[_Identity]) -> bool:
    remaining = iter(whole)
    return all(item in remaining for item in part)


@pytest.mark.parametrize("format3, format2", _TWINS, ids=lambda p: p.name)
def test_twin_has_the_same_uids(format3: Path, format2: Path) -> None:
    roots = LibraryRoots()
    bd3, fp3, main3 = extract_vi_xml(sample(format3), roots=roots)
    bd2, fp2, main2 = extract_vi_xml(sample(format2), roots=roots)
    assert fp3 is not None and fp2 is not None
    # The block diagram is the same to the uid.
    assert _identities(bd3) == _identities(bd2)
    # The 21.0 front panel adds objects the 8.6 one lacks, and keeps every uid.
    assert _is_subsequence(_identities(fp3), _identities(fp2))
    parsed3 = parse_vi(bd_xml=bd3, fp_xml=fp3, main_xml=main3)
    parsed2 = parse_vi(bd_xml=bd2, fp_xml=fp2, main_xml=main2)
    assert [(n.uid, n.node_type) for n in parsed3.block_diagram.nodes] == [
        (n.uid, n.node_type) for n in parsed2.block_diagram.nodes
    ]
    assert [t.uid for t in parsed3.block_diagram.fp_terminals] == [
        t.uid for t in parsed2.block_diagram.fp_terminals
    ]
