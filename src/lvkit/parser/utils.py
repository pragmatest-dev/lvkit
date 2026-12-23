"""Parser utility functions for XML handling."""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET

from ..heap_text import decode_default_data
from .label_flags import label_is_hidden

# Precompiled pattern for XML-encoded control characters (&#xNN;)
_XML_CONTROL_ENTITY_RE = re.compile(r"&#x[0-9a-fA-F]{2};")

# Translation table: strip all control chars except tab (0x09) and newline (0x0A)
_CONTROL_CHAR_TABLE = {c: None for c in range(0x20) if c not in (0x09, 0x0A)}


def clean_labview_string(s: str | None) -> str:
    """Clean a LabVIEW string extracted from XML.

    Handles all common LabVIEW string encoding artifacts:
    - XML-encoded control characters (&#x01;, &#x0D;, etc.)
    - Raw control characters (\\x01, \\x0D, etc.)
    - Surrounding double quotes from label text
    - Null characters (both &#x00; and \\x00)

    Args:
        s: Raw string from XML element, or None

    Returns:
        Cleaned string, or empty string if input is None/empty
    """
    if not s:
        return ""
    s = _XML_CONTROL_ENTITY_RE.sub("", s)
    s = s.translate(_CONTROL_CHAR_TABLE)
    s = s.strip('"')
    return s


def strip_surrounding_quotes(text: str) -> str:
    """Strip ONE layer of surrounding double quotes, if present.

    For ``DefaultData``/``ConstValue`` values that must then be passed to
    :func:`decode_xml_entities_to_bytes`: it removes only the wrapping quotes,
    leaving embedded ``&#xNN;`` byte-entities intact (unlike
    :func:`clean_labview_string`, which DELETES those entities and so destroys
    every non-printable byte — including the null bytes in a string/numeric/
    path default's length prefix)."""
    text = text.strip()
    if len(text) >= 2 and text[0] == '"' and text[-1] == '"':
        return text[1:-1]
    return text


def decode_xml_entities_to_bytes(data: str) -> bytes:
    """Convert a LabVIEW ``DefaultData``/``ConstValue``-style string to raw
    bytes. The value is emitted as a quoted string where printable bytes are
    literal characters and non-printable bytes are ``&#xNN;``/``&#N;``
    entities (already un-escaped once by ElementTree, so ``&amp;#x00;`` in
    the source XML arrives here as the literal text ``&#x00;``).

    NOTE: do not run this string through ``clean_labview_string`` first —
    that function DELETES ``&#xNN;`` sequences (it is meant for display
    text), which would silently drop every encoded byte before this
    function ever sees it.
    """
    compressed = decode_default_data(data)
    if compressed is not None:
        return compressed
    result = bytearray()
    i = 0
    while i < len(data):
        if data[i : i + 3] == "&#x":
            end = data.find(";", i)
            if end != -1:
                hex_val = data[i + 3 : end]
                result.append(int(hex_val, 16))
                i = end + 1
                continue
        elif data[i : i + 2] == "&#":
            end = data.find(";", i)
            if end != -1:
                dec_val = data[i + 2 : end]
                result.append(int(dec_val))
                i = end + 1
                continue
        result.append(ord(data[i]) & 0xFF)
        i += 1
    return bytes(result)


def safe_text(elem: ET.Element | None, default: str = "") -> str:
    """Safely get text content from an XML element.

    Args:
        elem: XML element or None
        default: Default value if element is None or has no text

    Returns:
        Element text or default value
    """
    if elem is not None and elem.text:
        return elem.text
    return default


def safe_int(elem: ET.Element | None, default: int = 0) -> int:
    """Safely get integer from an XML element's text.

    Args:
        elem: XML element or None
        default: Default value if element is None or has no text

    Returns:
        Parsed integer or default value
    """
    if elem is not None and elem.text:
        try:
            return int(elem.text)
        except ValueError:
            return default
    return default


def int_or_none(text: str | None) -> int | None:
    """``text`` as an integer, or None when it is absent or not one."""
    try:
        return int((text or "").strip())
    except ValueError:
        return None


def safe_attr(elem: ET.Element | None, attr: str, default: str = "") -> str:
    """Safely get an attribute from an XML element.

    Args:
        elem: XML element or None
        attr: Attribute name
        default: Default value if element is None or attribute missing

    Returns:
        Attribute value or default
    """
    if elem is not None:
        return elem.get(attr, default)
    return default


def extract_label_strict(elem: ET.Element) -> str | None:
    """The user-visible LABEL (partID=16) ONLY -- never a caption (partID=82,
    a separate, independently-editable DISPLAY alias LabVIEW lets a developer
    set) or any other fallback. ``None`` when ``elem`` genuinely carries no
    partID=16 label part.

    Use this whenever the result must be a MATCHABLE identifier joined
    against another independently-computed list of the SAME names -- e.g. a
    cluster field's name, matched between ``cluster_geom.fields`` (real heap
    geometry) and ``ParsedFPControl.children`` (parsed field controls), see
    ``layout._field_name``/``vi._parse_cluster_fields``. A field can have
    BOTH a label (partID=16) and a caption (partID=82) part in its
    ``partsList``, in either XML order (verified on the real corpus: a
    "Record Length" field carries partID=82 ``"Record Length (10000s)"``
    BEFORE partID=16 ``"Record Length (Samples/Sec)"`` in document order) --
    falling back to "any label-class part" when the strict partID=16 lookup
    fails would silently let the caption stand in for the match key,
    desyncing it from whichever OTHER computation used the real label.
    ``extract_label`` (this module) is the lenient, DISPLAY-oriented version
    built on top of this -- use IT only where no cross-list match is at
    stake and any readable name is acceptable."""
    for xpath in _STRICT_LABEL_XPATHS:
        for label in elem.findall(xpath):
            text = _first_text(label)
            if text and text.lower() != "pane":
                return text
    return None


_STRICT_LABEL_XPATHS = (
    "./partsList/*[@class='label'][partID='16']",
    "./label[partID='16']",
)
_OWN_LABEL_XPATHS = (
    "./partsList/*[@class='label']",
    "./label",
)


# A number with units shows its unit as a label part of this id: the unit label,
# never the object's own label.
UNIT_LABEL_PART_ID = "65"
_UNIT_LABEL_XPATHS = (
    f"./partsList/*[@class='label'][partID='{UNIT_LABEL_PART_ID}']",
    f"./label[partID='{UNIT_LABEL_PART_ID}']",
)


def _own_label_part(elem: ET.Element) -> ET.Element | None:
    """The label part ``extract_label`` reads the text of: the partID=16 label,
    else any label of the object's own other than its unit label, the first with
    text."""
    for xpath in (*_STRICT_LABEL_XPATHS, *_OWN_LABEL_XPATHS):
        for label in elem.findall(xpath):
            if label.findtext("partID") == UNIT_LABEL_PART_ID:
                continue
            text = _first_text(label)
            if text and text.lower() != "pane":
                return label
    return None


def extract_unit_label(elem: ET.Element) -> tuple[str | None, bool]:
    """The unit label of a number with units (``mm``): its text and whether it is
    shown (``label_is_hidden``), from the label part ``UNIT_LABEL_PART_ID`` alone;
    ``(None, False)`` for an object with none."""
    for xpath in _UNIT_LABEL_XPATHS:
        for part in elem.findall(xpath):
            text = _first_text(part)
            if text:
                return text, not label_is_hidden(part.findtext("objFlags"))
    return None, False


def extract_label(elem: ET.Element) -> str | None:
    """Extract label text from an XML element, for DISPLAY purposes -- any
    readable name is acceptable here (unlike ``extract_label_strict``, which
    this delegates to first).

    Searches for label text in the proper location:
    - partID=16 is the user-visible control label in LabVIEW
    - Other partIDs (like 82) are internal and may contain null characters

    Filters out empty strings and "pane" labels.

    Args:
        elem: XML element to search

    Returns:
        Label text or None if not found
    """
    strict = extract_label_strict(elem)
    if strict:
        return strict
    # Object-scoped, grounded in LabVIEW's heap layout: an object's OWN label
    # lives among its own parts -- inside its <partsList> (the grouping of a
    # control's cosmetic parts + label), or, for node types that don't use
    # partsList, as a DIRECT <label> child. A nested object (a cluster field, a
    # loop frame's subVI) keeps its parts under ITSELF, outside this object's
    # partsList -- so we never steal its label, which is the descendant grab
    # that used to force per-caller guards. No partID=16 label (the strict tier
    # above already tried it): fall back to any own label, then a bare textRec /
    # Formula-Node name -- DISPLAY only, never used where a match is at stake.
    part = _own_label_part(elem)
    if part is not None:
        return _first_text(part)
    for xpath in ("./textRec/text", "./vblName/text"):
        el = elem.find(xpath)
        if el is not None and el.text:
            text = clean_labview_string(el.text)
            if text and text.lower() != "pane":
                return text
    return None


def extract_label_shown(elem: ET.Element) -> bool:
    """Whether the label ``extract_label`` reads from ``elem`` is shown: bit 0x8
    of the label part's own ``objFlags`` (``label_is_hidden``). A label with no
    part of its own to carry the flags (a bare textRec name) or no label at all is
    reported shown, as a label that stores no flags is."""
    part = _own_label_part(elem)
    return part is None or not label_is_hidden(part.findtext("objFlags"))


def extract_caption(elem: ET.Element) -> str | None:
    """Extract caption text from an XML element.

    Searches for caption text in the proper location:
    - partID=82 is the user-visible caption in LabVIEW -- a display-only
      alias distinct from the label (partID=16, see extract_label).

    Verified clean-room: pylabview's ``LVparts.PARTID`` enum defines
    ``CAPTION = 82`` (``NAME_LABEL = 16``; partID 17 is unrelated --
    ``SCALE``, a numeric/graph axis part, not a label at all). Confirmed
    against real extracted front-panel XML: a control's own ``partsList``
    carries sibling ``class='label'`` parts for partID 16 (label / code
    identity, e.g. ``"pin_name"``) and partID 82 (caption / display alias,
    e.g. ``"Pin Name"``) with independently-settable text -- when the
    caption hasn't been customized it mirrors the label's text; when unset
    entirely it's a lone null byte.

    Object-scoped like extract_label: only this element's OWN partID=82
    part is read, never a descendant's.

    Args:
        elem: XML element to search

    Returns:
        Caption text or None if not found/unset
    """
    for xpath in (
        "./partsList/*[@class='label'][partID='82']",
        "./label[partID='82']",
    ):
        for label in elem.findall(xpath):
            text = _first_text(label)
            if text and text.lower() != "pane":
                return text
    return None


def decode_hex_ascii(text: str | None) -> str | None:
    """Decode a hex-encoded ASCII string (XNode's own text-encoding
    convention -- ``<englishName>``/``<displayName>``, e.g.
    ``"465047412056492052656665..."`` -> ``"FPGA VI Reference ..."``), or
    ``None`` when absent/unset/undecodable.

    LabVIEW's convention for "unset" is a single null byte, not an empty hex
    string (same convention ``extract_caption``'s own docstring notes for an
    unset partID=82 caption) -- stripped so an unset field reads as no value,
    like any other. (#107)
    """
    if not text:
        return None
    try:
        decoded = bytes.fromhex(text.strip()).decode("ascii")
    except ValueError:
        return None
    return decoded.strip("\x00") or None


def extract_xtunnel_name(elem: ET.Element) -> str | None:
    """Decode a ``dco class="xTunnel"`` terminal's own name from its
    ``<englishName>`` child (see :func:`decode_hex_ascii`).

    An XNode's terminal (FPGA Interface nodes -- Open FPGA VI Reference, I/O
    Read/Write, Wait/Acknowledge IRQ, etc.) carries NO ``<label>``/partsList
    at all, so ``extract_label`` always misses it; this is XNode's own,
    entirely separate terminal-naming mechanism (confirmed corpus-wide:
    ``<englishName>`` appears ONLY as a direct ``xTunnel`` child, never on any
    other dco class, so this is safe to try unconditionally wherever
    present, not just when the caller already knows the class is xTunnel).
    (#107)
    """
    return decode_hex_ascii(elem.findtext("englishName"))


def extract_xtunnel_id(elem: ET.Element) -> str | None:
    """A ``dco class="xTunnel"`` terminal's hex ``<id>``, decoded (an Error
    Ring's ``error out``, ``parameter 0``; a Match Regular Expression XNode's
    ``input string``); ``None`` for another dco or an unset id. Only the XNode
    libraries ``xnode_links`` lists are named by it."""
    if elem.get("class") != "xTunnel":
        return None
    return decode_hex_ascii(elem.findtext("id"))


def numeric_xtunnel_id(elem: ET.Element | None) -> int | None:
    """An xTunnel's ``<id>`` as a number, ``None`` for another dco and for an id that
    is not one (an Error Ring's ``error out``)."""
    text = extract_xtunnel_id(elem) if elem is not None else None
    return int(text) if text is not None and text.isdigit() else None


def _first_text(label: ET.Element) -> str | None:
    """First non-empty cleaned text anywhere inside a label's own subtree."""
    for t in label.iter("text"):
        if t.text:
            cleaned = clean_labview_string(t.text)
            if cleaned:
                return cleaned
    return None


# ``objFlags`` bit 3: the object (a control's own ddo, a part, a free label, a
# decoration, a Subpanel, a grouper) is hidden on the panel; on a control it is how
# the control starts (Visible False). ``parser/flags.py`` holds the other
# front-panel flag bits.
FP_HIDDEN = 0x8


def heap_rect(elem: ET.Element | None) -> tuple[int, int, int, int] | None:
    """A heap rect element's ``(top, left, bottom, right)``, or None when it is
    absent or not four integers."""
    if elem is None or not elem.text:
        return None
    try:
        nums = [int(x.strip()) for x in elem.text.strip().strip("()").split(",")]
    except ValueError:
        return None
    if len(nums) != 4:
        return None
    return (nums[0], nums[1], nums[2], nums[3])


def heap_origin(elem: ET.Element) -> tuple[int, int]:
    """A pane's stored ``origin`` (the offset of its contents) as ``(x, y)``; ``(0, 0)``
    when it is absent or not two integers."""
    text = (elem.findtext("origin") or "").strip().strip("()")
    try:
        nums = [int(x.strip()) for x in text.split(",")]
    except ValueError:
        return (0, 0)
    if len(nums) != 2:
        return (0, 0)
    return (nums[0], nums[1])


def saved_window_bounds(root: ET.Element) -> tuple[int, int, int, int] | None:
    """The front panel window's bounds the file saves, as ``(left, top, right,
    bottom)`` in screen pixels (the order of NI's Window Bounds cluster), from
    the front panel heap's own ``origin`` (the window's ``(x, y)``) and ``pBounds``
    (its extent), as labview-binary-format.md "A VI's saved window bounds"
    records; None when the heap has no ``origin`` or its ``pBounds`` has no
    extent."""
    origin = root.find("origin")
    extent = heap_rect(root.find("pBounds"))
    if origin is None or extent is None:
        return None
    x, y = heap_origin(root)
    top, left, bottom, right = extent
    if right <= left or bottom <= top or not origin.text:
        return None
    return (x, y, x + right - left, y + bottom - top)


def heap_color(text: str | None) -> str | None:
    """A heap ``fgColor``/``bgColor`` (``00RRGGBB`` hex) as ``#RRGGBB``. Only a
    literal color has a ``00`` high byte; any other value (e.g. ``01000000``,
    a default) is not a color to draw with, so it is None."""
    value = (text or "").strip()
    if len(value) != 8 or not value.startswith("00"):
        return None
    try:
        int(value, 16)
    except ValueError:
        return None
    return "#" + value[2:].upper()


# The first LabVIEW ``(major, minor)`` version that stores an object's position
# relative to what holds it (a structure on the block diagram, a tab control or a
# group on the front panel). An older VI stores it in the frame of the whole
# diagram or of the pane. Measured on each side of the VI
# (``labview-binary-format.md``).
RELATIVE_COORDINATES_SINCE = (8, 6)


def saved_version(main_root: ET.Element) -> tuple[int, int] | None:
    """The ``(major, minor)`` LabVIEW version a VI was saved by, from its main
    XML's ``vers`` section; None when the VI records none."""
    version = main_root.find(".//vers/Section/Version")
    if version is None:
        return None
    try:
        return (int(version.get("Major", "")), int(version.get("Minor", "")))
    except ValueError:
        return None
