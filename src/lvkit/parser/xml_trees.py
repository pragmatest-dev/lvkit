"""Parse each of a VI's XML files once while that VI is being parsed.

A VI's block diagram, front panel and main XML are each read by several parser
steps. Inside ``xml_scope()`` (``parse_vi`` opens one per VI) ``parsed_xml``
parses a file the first time it is asked for and hands every later step the
same root; outside a scope it parses the file every time. A root handed out
here is shared, so callers only read it.
"""

from __future__ import annotations

import xml.etree.ElementTree as ET
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from pathlib import Path

from ..text_encoding import xml_text_encoding
from .constants import main_xml_of
from .text_records import inline_text_records

_roots: ContextVar[dict[Path, ET.Element] | None] = ContextVar(
    "lvkit_xml_roots", default=None
)


@contextmanager
def xml_scope() -> Iterator[None]:
    """Share each XML file's parse for the duration of the block. A nested scope
    reuses the outer one's parses."""
    if _roots.get() is not None:
        yield
        return
    token = _roots.set({})
    try:
        yield
    finally:
        _roots.reset(token)


def parsed_xml(path: Path | str) -> ET.Element:
    """The root element of the XML file at ``path``."""
    roots = _roots.get()
    if roots is None:
        return _read(Path(path))
    key = Path(path).resolve()
    root = roots.get(key)
    if root is None:
        root = roots[key] = _read(key)
    return root


def _read(path: Path) -> ET.Element:
    root = ET.parse(path).getroot()
    inline_text_records(root, path, lambda: _vi_encoding(path))
    return root


def _vi_encoding(heap_xml: Path) -> str | None:
    """The text encoding of the VI whose heap XML is ``heap_xml``, from its main
    XML's ``vers`` language; None (the platform's) when that file is missing."""
    main_xml = main_xml_of(heap_xml)
    if main_xml is None or not main_xml.is_file():
        return None
    return xml_text_encoding(parsed_xml(main_xml))
