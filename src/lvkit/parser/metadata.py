"""VI metadata parsing - SubVI refs, polymorphic detection, etc."""

from __future__ import annotations

import re
import struct
import xml.etree.ElementTree as ET
from collections.abc import Sequence
from dataclasses import replace
from pathlib import Path
from typing import Any

from pylabview.LVinstrument import VI_TYPE  # type: ignore[import-untyped]

from lvkit.models import vi_kind_label
from lvkit.parser.xml_trees import parsed_xml
from lvkit.text_encoding import (
    decode_labview_text,
    unwrap_pascal_name,
    vers_language_of,
    xml_text_encoding,
)
from lvkit.vi_files import is_vi_file

from .link_table import (
    LinkTableVersion,
    class_owned_name,
    decode_record_names,
    leading_library,
    qualified_link_name,
    unwrap_link_names,
)
from .models import ParsedDependencyRef
from .td_pool import block_sidecar_path
from .type_resolution import parse_typedef_refs
from .utils import clean_labview_string

# lock_state string values -- MUST mirror graph.models.LockState.value exactly
# (parser/ never imports graph/, per graph/models.py's module docstring, so the
# graph layer re-wraps these plain strings into the LockState enum).
LOCK_UNLOCKED = "unlocked"
LOCK_LOCKED = "locked"
LOCK_PASSWORD_PROTECTED = "password_protected"

# priority string values -- MUST mirror graph.models.Priority.value exactly
# (same parser/graph split as LOCK_* above).
PRIORITY_BACKGROUND = "background"
PRIORITY_NORMAL = "normal"
PRIORITY_ABOVE_NORMAL = "above_normal"
PRIORITY_HIGH = "high"
PRIORITY_TIME_CRITICAL = "time_critical"
PRIORITY_SUBROUTINE = "subroutine"

# window behavior string values -- MUST mirror graph.models.WindowBehavior.value
# exactly.
WINDOW_BEHAVIOR_DEFAULT = "default"
WINDOW_BEHAVIOR_FLOATING = "floating"
WINDOW_BEHAVIOR_FLOATING_AUTO_HIDE = "floating_auto_hide"
WINDOW_BEHAVIOR_MODAL = "modal"

# reentrancy string values -- MUST mirror graph.models.Reentrancy.value exactly.
REENTRANCY_NON_REENTRANT = "non_reentrant"
REENTRANCY_SHARED_CLONE = "shared_clone"
REENTRANCY_PREALLOCATED_CLONE = "preallocated_clone"

# exec_system string values -- MUST mirror graph.models.ExecSystem.value exactly.
EXEC_SYSTEM_SAME_AS_CALLER = "same_as_caller"
EXEC_SYSTEM_USER_INTERFACE = "user_interface"
EXEC_SYSTEM_STANDARD = "standard"
EXEC_SYSTEM_INSTRUMENT_IO = "instrument_io"
EXEC_SYSTEM_DATA_ACQUISITION = "data_acquisition"
EXEC_SYSTEM_OTHER_1 = "other_1"
EXEC_SYSTEM_OTHER_2 = "other_2"

# typedef_status string values -- MUST mirror graph.models.TypedefStatus.value
# exactly.
TYPEDEF_STATUS_NOT_A_TYPEDEF = "not_a_typedef"
TYPEDEF_STATUS_TYPEDEF = "typedef"
TYPEDEF_STATUS_STRICT_TYPEDEF = "strict_typedef"

# Priority: LVSR ``Priority`` is a 0-indexed FILE FORMAT code -- NOT the
# VI-Server scripting enum -- NI-doc + corpus verified (e.g. JKI-EasyXML's
# "Fast Parser/Get Children.vi" has Priority="5" alongside IsSubroutine="1").
_PRIORITY_BY_CODE: dict[int, str] = {
    0: PRIORITY_BACKGROUND,
    1: PRIORITY_NORMAL,
    2: PRIORITY_ABOVE_NORMAL,
    3: PRIORITY_HIGH,
    4: PRIORITY_TIME_CRITICAL,
    5: PRIORITY_SUBROUTINE,
}

# ExecSystem: LVSR ``PrefExecSyst`` -- NI-doc + corpus verified (e.g.
# LabVIEW-OOP-Classes' "DAQ/Digital Input/DI_class/Update All.vi" has
# PrefExecSyst="3" -> data_acquisition).
_EXEC_SYSTEM_BY_CODE: dict[int, str] = {
    -1: EXEC_SYSTEM_SAME_AS_CALLER,
    0: EXEC_SYSTEM_USER_INTERFACE,
    1: EXEC_SYSTEM_STANDARD,
    2: EXEC_SYSTEM_INSTRUMENT_IO,
    3: EXEC_SYSTEM_DATA_ACQUISITION,
    4: EXEC_SYSTEM_OTHER_1,
    5: EXEC_SYSTEM_OTHER_2,
}


def _priority_from_code(code: int | None) -> str:
    """0-indexed LVSR ``Priority`` code -> faithful string value. Unknown or
    absent codes fall back to the dataclass default (normal)."""
    if code is None:
        return PRIORITY_NORMAL
    return _PRIORITY_BY_CODE.get(code, PRIORITY_NORMAL)


def _reentrancy(is_reentrant: bool, save_parallel: bool, pooled: bool) -> str:
    """``IsReentrant``/``SaveParallel``/``PooledReentrancy`` -> faithful string
    value. LabVIEW records a reentrant VI with EITHER of the first two flags
    (never both -- corpus-verified, see ``docs/_internal/design/
    labview-binary-format.md``), so the VI is reentrant when either is set.
    ``pooled`` then picks shared (set) or preallocated (clear) clones. A VI with
    neither flag set is non-reentrant and ignores ``pooled`` entirely -- a
    sticky leftover bit, not a real pooling choice."""
    if not (is_reentrant or save_parallel):
        return REENTRANCY_NON_REENTRANT
    return REENTRANCY_SHARED_CLONE if pooled else REENTRANCY_PREALLOCATED_CLONE


def _window_behavior(flags12: ET.Element | None) -> str:
    """The Window Behavior of the VI's front panel window from its ``<Flags12>``
    bits (NI's Front Panel Window:Behavior: Default, Floating, Floating/Auto-Hide,
    Modal): ``WndBit0`` set is Modal; else ``WndFloatUnk1`` and ``WndFloatUnk9``
    set is Floating, and Floating/Auto-Hide with ``WndBit10`` also set; else
    Default. The corpus evidence for each bit is in
    ``docs/_internal/design/labview-binary-format.md``."""
    if _bool_attr(flags12, "WndBit0"):
        return WINDOW_BEHAVIOR_MODAL
    if _bool_attr(flags12, "WndFloatUnk1") and _bool_attr(flags12, "WndFloatUnk9"):
        if _bool_attr(flags12, "WndBit10"):
            return WINDOW_BEHAVIOR_FLOATING_AUTO_HIDE
        return WINDOW_BEHAVIOR_FLOATING
    return WINDOW_BEHAVIOR_DEFAULT


def _exec_system_from_code(code: int | None) -> str:
    """LVSR ``PrefExecSyst`` code -> faithful string value. Unknown or absent
    codes fall back to the dataclass default (same_as_caller)."""
    if code is None:
        return EXEC_SYSTEM_SAME_AS_CALLER
    return _EXEC_SYSTEM_BY_CODE.get(code, EXEC_SYSTEM_SAME_AS_CALLER)


def _typedef_status(is_typedef: bool, is_strict: bool) -> str:
    """``TypeDefVI``/``StrictTypeDefVI`` -> faithful string value: (0, 0) ->
    not_a_typedef, (1, 0) -> typedef, (1, 1) -> strict_typedef. (0, 1) never
    occurs."""
    if is_strict:
        return TYPEDEF_STATUS_STRICT_TYPEDEF
    if is_typedef:
        return TYPEDEF_STATUS_TYPEDEF
    return TYPEDEF_STATUS_NOT_A_TYPEDEF


# A BD ``<Password Hash>`` this shallow (empty-string, all-zero, or the MD5 of
# the empty string) is a stubbed/no-password placeholder, not a real password.
_EMPTY_PASSWORD_HASHES = frozenset(
    {
        "",
        "0" * 32,
        "d41d8cd98f00b204e9800998ecf8427e",
    }
)


def _string_piece(elem: ET.Element, encoding: str) -> str:
    """One piece of a resource string as pylabview writes it: text, or bytes
    in hex (``Storage="hex"``) decoded in the VI's text encoding."""
    if elem.get("Storage") == "hex":
        return decode_labview_text(bytes.fromhex(elem.text or ""), encoding)
    return elem.text or ""


def _resource_string(string: ET.Element, root: ET.Element) -> str:
    """The text of a resource string element (``STRG``, ``DSTM``). pylabview
    writes a one-line string as the element's text and a string of several lines
    as one ``Chunk`` child per line, with the line ending in ``EOLN``
    (``LF``, ``CR``, ``CRLF``)."""
    encoding = xml_text_encoding(root)
    chunks = string.findall("Chunk")
    if not chunks:
        return _string_piece(string, encoding)
    eoln = (string.get("EOLN") or "LF").replace("CR", "\r").replace("LF", "\n")
    return eoln.join(_string_piece(chunk, encoding) for chunk in chunks)


def parse_vi_metadata(xml_path: Path | str) -> dict[str, Any]:
    """Parse the main VI XML file for metadata and SubVI references.

    Args:
        xml_path: Path to the main .xml file (not BDHb)

    Returns:
        Dict with version info, SubVI names, type descriptors, library info, etc.
    """
    root = parsed_xml(xml_path)

    metadata: dict[str, Any] = {}

    # The VI's filename is its identity fallback — a VI outside any library IS
    # just its filename, and the binary may carry no explicit LVSR name. NEVER
    # the literal "unknown" (which collapsed distinct VIs onto one key).
    filename = Path(xml_path).stem + ".vi"

    # Get VI name from LVSR section (its own filename when absent).
    lvsr = root.find(".//LVSR/Section")
    metadata["name"] = (lvsr.get("Name") if lvsr is not None else None) or filename

    # Get library name(s) from LIBN section. ``library`` stays the OUTERMOST
    # (the owning .lvlib) as before; ``owning_libraries`` is the full ownership
    # chain (.lvlib -> .lvclass, outermost first) used to build a DISPLAY
    # class-qualified name — the VI is self-describing, so this is present even
    # for an isolated .vi (no class load).
    lib_elems = [e.text for e in root.findall(".//LIBN/Section/Library") if e.text]
    if lib_elems:
        metadata["library"] = lib_elems[0]
        metadata["owning_libraries"] = lib_elems

    # Get qualified name from LIvi section
    lvin = root.find(".//LIvi/Section/LVIN")
    if lvin is not None:
        qualified = lvin.get("Unk1")
        if qualified:
            metadata["qualified_name"] = qualified

    # Get SubVI references from LIvi section
    subvi_refs = []
    for vivi in root.findall(".//LIvi//VIVI/LinkSaveQualName/String"):
        if vivi.text:
            subvi_refs.append(vivi.text)
    metadata["subvi_refs"] = subvi_refs

    # No explicit qualified name in the binary: fall back to the (now always
    # populated) bare name. qualified_name stays the BARE resolution key BY
    # DESIGN — the DISPLAY layer composes the class-qualified form from
    # owning_libraries (see VINode). Never the "unknown" placeholder (which
    # collapsed distinct VIs onto one key).
    if "qualified_name" not in metadata:
        metadata["qualified_name"] = metadata["name"]

    # The ``Language`` the VI's own ``vers`` resource stores.
    metadata["language"] = vers_language_of(root)

    # Get help/documentation data
    for block in ("STRG", "DSTM"):
        string = root.find(f".//{block}/Section/String")
        text = None if string is None else _resource_string(string, root)
        if text:
            metadata["description"] = text

    hlpt = root.find(".//HLPT/Section/String")
    if hlpt is not None and hlpt.text:
        metadata["help_tag"] = hlpt.text

    metadata["help_url"] = _help_url(root, xml_path)

    # User-settable VI Properties (Protection/Execution/…) from <LVSR>.
    metadata.update(_parse_lvsr_properties(root))

    # Parse typedef references
    metadata["typedef_refs"] = parse_typedef_refs(root)

    # Check if this is a polymorphic VI
    poly_info = parse_polymorphic_info(root)
    if poly_info["is_polymorphic"]:
        metadata["is_polymorphic"] = True
        metadata["poly_variants"] = poly_info["variants"]
        metadata["poly_selectors"] = poly_info["selectors"]

    return metadata


def _help_url(root: ET.Element, xml_path: Path | str) -> str:
    """The VI's Help Website URL (the Documentation page's web address for its
    help), the ``HLPW`` block: a 4-byte big-endian length and that many bytes of
    text, in the raw ``*_HLPW.bin`` sidecar beside the main XML (a block pylabview
    leaves undecoded). A VI that records none has an empty block, and gives ''."""
    sidecar = block_sidecar_path(xml_path, "HLPW")
    if not sidecar.exists():
        return ""
    data = sidecar.read_bytes()
    if len(data) < 4:
        return ""
    (length,) = struct.unpack(">I", data[:4])
    return decode_labview_text(data[4 : 4 + length], xml_text_encoding(root))


def _bool_attr(elem: ET.Element | None, attr: str) -> bool:
    """``element.get(attr) == "1"`` -- False (default) if elem is None or
    the attribute is absent, exactly as the VI Properties dialog's own
    unset-flag default."""
    return elem is not None and elem.get(attr) == "1"


def _vi_kind_code(pylabview_label: str) -> int:
    """The stored VI-kind code behind pylabview's ``<Instrument Type>`` text.

    pylabview writes the code as the member name of its own ``VI_TYPE`` enum when
    the code is in that enum, else as the bare number; this recovers the number
    from either form using pylabview's own enum."""
    if pylabview_label.lstrip("-").isdigit():
        return int(pylabview_label)
    return int(VI_TYPE[pylabview_label].value)


def _int_attr(elem: ET.Element | None, attr: str) -> int | None:
    if elem is None:
        return None
    value = elem.get(attr)
    return int(value) if value is not None else None


def _parse_lvsr_properties(root: ET.Element) -> dict[str, Any]:
    """Parse the VI Properties dialog settings lvkit tracks, from ``<LVSR>``.

    Returns PLAIN nested data (dict-of-dicts, never a dataclass/``Enum`` --
    the parser cannot import ``graph.models``) keyed exactly like
    ``graph.models.VIProperties``'s sub-structs: ``lv_version``/``vi_type``/
    ``lock_state`` at the top level, plus nested ``execution``/``window``/
    ``toolbar``/``instance``/``kind`` dicts (``kind`` feeds
    ``VIProperties.kind``), plus a separate ``health`` dict (feeds the
    sibling ``VIHealth`` facet). The graph layer (``graph.loading``) builds
    the typed dataclasses from this, wrapping ``lock_state`` (and
    ``execution["priority"]``/``["reentrancy"]``/``["exec_system"]``/
    ``kind["typedef_status"]``) into their matching ``graph.models`` Enum.

    ``lock_state`` derivation (VI Properties -> Protection, a tri-state):
    read the LVSR ``<Library Protected="0|1">`` (NOT the ``<LIBN>`` owning-
    library name, a *different* ``<Library>`` element with no ``Protected``
    attribute) plus whether a real BD ``<Password Hash>`` is present.
    ``Protected=0`` -> unlocked; ``Protected=1`` + no real password ->
    locked; ``Protected=1`` + real password -> password_protected. There is
    no unlocked-with-password state.

    ``vi_type`` is the VI kind in LabVIEW's words ("VI", "Global VI", "Control",
    "Polymorphic VI", or "unknown (code N)"), decoded from the stored code by
    ``models.VIKind``.

    ``priority``/``reentrancy``/``exec_system``/``typedef_status`` are
    derived FAITHFUL enum string values (see ``_priority_from_code``/
    ``_reentrancy``/``_exec_system_from_code``/``_typedef_status`` above) --
    NI-doc + corpus verified. ``reentrancy`` reads both the ``IsReentrant`` and
    ``SaveParallel`` flags. The legacy ``IsSubroutine`` flag is redundant
    with ``priority == "subroutine"`` and is no longer read.

    Element paths (verified against a real extracted main .xml -- see
    ``tests/test_vi_properties.py``): ``Execution``/``Execution2``/
    ``Instrument``/``FrontPanel``/``ButtonsHidden``/``Flags0C``/``Flags12``
    are all direct children of ``LVSR/Section``.
    """
    result: dict[str, Any] = {
        "lv_version": None,
        "vi_type": None,
        "lock_state": LOCK_UNLOCKED,
        "execution": {},
        "window": {},
        "toolbar": {},
        "instance": {},
        "kind": {},
        "health": {},
    }

    version = root.find(".//LVSR/Section/Version")
    if version is not None:
        major = version.get("Major")
        minor = version.get("Minor")
        bugfix = version.get("Bugfix")
        if major is not None and minor is not None and bugfix is not None:
            result["lv_version"] = f"{major}.{minor}.{bugfix}"

    instrument = root.find(".//LVSR/Section/Instrument")
    if instrument is not None:
        vi_type = instrument.get("Type")
        if vi_type:
            result["vi_type"] = vi_kind_label(_vi_kind_code(vi_type))

    # The LVSR <Library> carries Protected= — distinct from the <LIBN>
    # <Library> (bare owning-library name text, no Protected attribute).
    protected = False
    for lib in root.findall(".//LVSR//Library"):
        if "Protected" in lib.attrib:
            protected = lib.get("Protected") == "1"
            break

    has_real_password = False
    for pw in root.findall(".//Password"):
        pw_hash = pw.get("Hash")
        if pw_hash and pw_hash.lower() not in _EMPTY_PASSWORD_HASHES:
            has_real_password = True
            break

    if not protected:
        result["lock_state"] = LOCK_UNLOCKED
    elif has_real_password:
        result["lock_state"] = LOCK_PASSWORD_PROTECTED
    else:
        result["lock_state"] = LOCK_LOCKED

    execution = root.find(".//LVSR/Section/Execution")
    execution2 = root.find(".//LVSR/Section/Execution2")
    instrument = root.find(".//LVSR/Section/Instrument")
    result["execution"] = {
        "priority": _priority_from_code(_int_attr(execution, "Priority")),
        "reentrancy": _reentrancy(
            _bool_attr(execution, "IsReentrant"),
            _bool_attr(execution, "SaveParallel"),
            _bool_attr(execution, "PooledReentrancy"),
        ),
        "exec_system": _exec_system_from_code(_int_attr(execution, "PrefExecSyst")),
        "run_when_opened": _bool_attr(execution, "RunOnOpen"),
        "show_fp_when_loaded": _bool_attr(execution, "ShowFPOnLoad"),
        "show_fp_when_called": _bool_attr(execution, "ShowFPOnCall"),
        "close_fp_after_call": _bool_attr(execution, "CloseAfterCall"),
        "auto_preallocate_arrays": _bool_attr(execution, "AllowAutoPrealloc"),
        "inline": _bool_attr(execution2, "ShouldInline"),
        "inlinable": _bool_attr(execution2, "InlinableDiagram"),
        # A VI whose save record pylabview leaves unparsed has no <Execution2>:
        # the setting is unknown (None), not off.
        "auto_error_handling": None
        if execution2 is None
        else _bool_attr(execution2, "DefaultErrorHandling"),
        "allow_debugging": _bool_attr(instrument, "DebugCapable"),
        "always_calls_parent": _bool_attr(execution2, "AlwaysCallsParent"),
        "clear_indicators_when_called": _bool_attr(execution2, "ClearIndMask"),
        "print_after_exec": _bool_attr(instrument, "PrintAfterExec"),
    }

    front_panel = root.find(".//LVSR/Section/FrontPanel")
    flags0c = root.find(".//LVSR/Section/Flags0C")
    flags12 = root.find(".//LVSR/Section/Flags12")
    title = root.find(".//TITL/Section/String")
    result["window"] = {
        # The custom Window title (<TITL>); a VI with no such block uses its own
        # name ("Same as VI name"), which is None here.
        "window_title": None if title is None else (title.text or ""),
        "show_title_bar": _bool_attr(front_panel, "ShowTitleBar"),
        "show_menu_bar": _bool_attr(front_panel, "ShowMenuBar"),
        "show_toolbar": _bool_attr(front_panel, "ToolBarVisible"),
        "show_scrollbar": _int_attr(front_panel, "ShowScrollBar"),
        "auto_center": _bool_attr(front_panel, "AutoCenter"),
        "size_to_screen": _bool_attr(front_panel, "SizeToScreen"),
        "no_runtime_popup_menu": _bool_attr(front_panel, "NoRuntimePopUp"),
        "scale_with_window": _bool_attr(front_panel, "ScaleProportn"),
        "mark_return_button": _bool_attr(front_panel, "MarkReturnBtn"),
        "auto_handle_menus": _bool_attr(flags0c, "AutoHndlMenus"),
        "can_close": _bool_attr(flags12, "WndCanClose"),
        "can_resize": _bool_attr(flags12, "WndCanResize"),
        "can_minimize": _bool_attr(flags12, "WndCanMinimize"),
        "transparent": _bool_attr(flags12, "WndTransparent"),
        "behavior": _window_behavior(flags12),
    }

    buttons_hidden = root.find(".//LVSR/Section/ButtonsHidden")
    result["toolbar"] = {
        "hide_run_button": _bool_attr(buttons_hidden, "RunButton"),
        "hide_abort_button": _bool_attr(buttons_hidden, "AbortButton"),
        "hide_free_run_button": _bool_attr(buttons_hidden, "FreeRunButton"),
    }

    result["instance"] = {
        "is_system_vi": _bool_attr(execution2, "SystemVI"),
        "show_poly_selector": _bool_attr(execution2, "ShowPolySelector"),
        "hide_instance_caption": _bool_attr(execution2, "HideInstanceVICaption"),
        "draw_instance_icon": _bool_attr(execution2, "DrawInstanceIcon"),
        "remote_panel": _bool_attr(execution2, "RemotePanel"),
    }

    result["kind"] = {
        "typedef_status": _typedef_status(
            _bool_attr(execution, "TypeDefVI"),
            _bool_attr(execution, "StrictTypeDefVI"),
        ),
        "dynamic_dispatch": _bool_attr(execution, "DynamicDispatch"),
        "source_only": _bool_attr(execution2, "SourceOnly"),
        "has_no_block_diagram": _bool_attr(execution, "HasNoBD"),
        "is_instance_vi": _bool_attr(execution2, "InstanceVI"),
    }

    result["health"] = {
        "bad_node": _bool_attr(execution, "BadNode"),
        "bad_subvi": _bool_attr(execution, "BadSubVI"),
        "bad_subvi_link": _bool_attr(execution, "BadSubVILink"),
        "bad_compile": _bool_attr(execution, "BadCompile"),
        "broken_poly": _bool_attr(execution, "BrokenPolyVI"),
    }

    return result


def parse_polymorphic_info(root: ET.Element) -> dict[str, Any]:
    """Parse polymorphic VI information from VCTP and CPST sections.

    A polymorphic VI has:
    - Type="PolyVI" in VCTP section
    - CPST section with variant selector strings
    - Multiple SubVI references (variants) in LIvi section

    Args:
        root: Root element of the main VI XML

    Returns:
        Dict with:
        - is_polymorphic: bool
        - variants: list of variant VI names
        - selectors: list of selector strings
    """
    result: dict[str, Any] = {
        "is_polymorphic": False,
        "variants": [],
        "selectors": [],
    }

    # Check for AllowPolyTypeAdapt flag - this indicates a polymorphic wrapper
    # VIs that call polymorphic VIs have PolyVI TypeDesc but AllowPolyTypeAdapt="0"
    exec2 = root.find(".//LVSR/Section/Execution2")
    if exec2 is None or exec2.get("AllowPolyTypeAdapt") != "1":
        # Also check for selector-based polymorphic (ShowPolySelector)
        if exec2 is None or exec2.get("ShowPolySelector") != "1":
            return result

    # Extract selector strings from CPST section (optional - adapt-to-type has none)
    cpst_section = root.find(".//CPST/Section")
    if cpst_section is not None:
        for string_elem in cpst_section.findall("String"):
            if string_elem.text and string_elem.text.strip():
                result["selectors"].append(string_elem.text.strip())

    # Extract variant VI names from LIvi VIVI elements, qualified as the calls of
    # the variants name them (a same-library record holds the file name alone).
    lvin = root.find(".//LIvi/Section/LVIN")
    library = leading_library(lvin.get("Unk1") if lvin is not None else None)
    encoding = xml_text_encoding(root)
    for vivi in root.findall(".//LIvi//VIVI"):
        parts = [s.text for s in vivi.findall("LinkSaveQualName/String") if s.text]
        name = qualified_link_name(
            parts, int(vivi.get("LinkSaveFlag", "0")), library, encoding
        )
        if name:
            tokens = [s.text or "" for s in vivi.findall("LinkSavePathRef/String")]
            result["variants"].append(class_owned_name(name, tokens))

    # A VI is polymorphic if it has the flag AND variant references
    if result["variants"]:
        result["is_polymorphic"] = True

    return result


def _decode_pth0_components(
    data: bytes | memoryview, pth0_offset: int, end: int
) -> tuple[list[str], int]:
    """Decode one ``PTH0`` record's pascal-string path components ->
    ``(tokens, next_idx)``.

    ``pth0_offset`` is the byte offset of the ``b"PTH0"`` tag within ``data``;
    ``end`` bounds how far the decode may read (exclusive) -- either
    ``len(data)`` for a whole-file scan or a caller-defined record boundary.
    Reads the component count at ``pth0_offset+10:+12`` (guarded to
    ``0 <= ncomp <= 64`` -- a sanity bound against a garbage length; ``0`` is
    a REAL, legitimate value -- LabVIEW's own encoding for an empty/unset
    Path, e.g. ``PTH0 00 00 00 04 00 00 00 00`` -- never rejected as
    "truncated": see issue #91, where treating ncomp==0 as an error made
    ``_walk_path`` return ``consumed=0`` for a genuinely empty path, which
    left the CALLER's byte offset stuck. For a cluster field, every
    subsequent field then decoded from that stale offset -- e.g. GTR's SMUI
    cluster's ``TestMethods``/``TestProjectClasses`` arrays (variable-size,
    confirmed by their type descriptor's ``FixedSize="0xFFFFFF"`` sentinel,
    never a fixed bound) read a residual `"PTH0"` tag as their 4-byte
    element count once an earlier empty ``Open Path``/``Test Project``
    field desynced them -- a real leading count IS present and correct once
    alignment holds), then decodes each component as a pascal string
    (1-byte length prefix + native text). Returns ``([], pth0_offset)`` if
    the record is truncated (would read past ``end``) or the count is out
    of range -- a partial token list is never returned, so a truncated
    record reads as "no components" to every caller. An empty path
    (``ncomp==0``) is NOT truncated -- it returns ``([], pth0_offset + 12)``,
    the byte offset just past its magic+length+ncomp fields (see the
    12-byte-record math above), so the caller's alignment stays correct.
    ``next_idx`` is the byte offset just past the last decoded component --
    the single source of both the decoded tokens AND the consumed-byte count,
    shared by every caller that needs to keep reading past this record (e.g.
    ``vi.py``'s ``_walk_path``, which uses it to stay aligned with a
    following cluster field).
    """
    if pth0_offset + 12 > end:
        return [], pth0_offset
    ncomp = int.from_bytes(data[pth0_offset + 10 : pth0_offset + 12], "big")
    if not (0 <= ncomp <= 64):
        return [], pth0_offset
    if ncomp == 0:
        return [], pth0_offset + 12
    idx = pth0_offset + 12
    tokens: list[str] = []
    for _ in range(ncomp):
        if idx >= end:
            return [], pth0_offset
        ln = data[idx]
        idx += 1
        if idx + ln > end:
            return [], pth0_offset
        tokens.append(decode_labview_text(bytes(data[idx : idx + ln])))
        idx += ln
    return tokens, idx


def pth0_path_type(data: bytes | memoryview, pth0_offset: int) -> int:
    """The path type a ``PTH0`` record saves (bytes 8-9 after the tag offset):
    0 absolute, 1 relative, 2 Not a Path."""
    return int.from_bytes(data[pth0_offset + 8 : pth0_offset + 10], "big")


def parse_instance_files(root: ET.Element) -> list[str]:
    """The sidecar file of each ``VINS`` section of a VI's main XML, in section
    order (empty when the VI has no ``VINS`` block)."""
    sections = sorted(
        root.findall("VINS/Section"), key=lambda s: int(s.get("Index", "0"))
    )
    return [f for s in sections if (f := s.get("File"))]


def recorded_file_name(
    ident: str, name_parts: Sequence[str], leaf: str, owners: Sequence[str]
) -> str | None:
    """The qualified name a link record gives the file its path names
    (``leaf``): its name parts up to the one that is that file, as the record
    spells them (a record in the caller's own library or class omits that
    owner). The ``VILB`` record is the VI's link to its own class or library and
    names none: that file is the last of the VI's own ``LIBN`` chain
    (``owners``), so its name is that chain. None when the record does not
    name the file its path ends in. Names compare without regard to
    case, as LabVIEW's do."""
    if ident == "VILB":
        own = owners[-1].casefold() == leaf.casefold() if owners else False
        return ":".join(owners) if own else None
    cleaned = [clean_labview_string(part).strip() for part in name_parts]
    for i in range(len(cleaned) - 1, -1, -1):
        if cleaned[i].casefold() == leaf.casefold():
            return ":".join(part for part in cleaned[: i + 1] if part)
    return None


def recorded_path_key(ref: ParsedDependencyRef) -> tuple[str, ...]:
    """A recorded path compared without regard to case."""
    return tuple(token.casefold() for token in ref.path_tokens)


def own_container_chain(
    owners: Sequence[str], refs: list[ParsedDependencyRef]
) -> list[str]:
    """The VI's owner chain (``LIBN``, ``owners``) with its own class or
    library spelled as that file is named: the file name the VI's ``VILB``
    record's path gives (``recorded_file_name``), which can differ from the
    ``LIBN`` spelling in case. ``owners`` as they are when no record names
    that file."""
    if not owners:
        return list(owners)
    chain = ":".join(owners).casefold()
    for ref in refs:
        if (
            ref.qualified_name is not None
            and ref.qualified_name.casefold() == chain
            and ref.name.casefold() == owners[-1].casefold()
        ):
            return [*owners[:-1], ref.name]
    return list(owners)


def name_records_by_path(
    refs: list[ParsedDependencyRef],
) -> list[ParsedDependencyRef]:
    """``refs`` with each record that gives its file no qualified name named
    like another record of the same recorded path that does: both are links to
    one file (the ``FPPI`` record of a VI's own class has the ``VILB`` record's
    path). A record no other names stays unnamed: it is named by its file."""
    names: dict[tuple[str, ...], str] = {}
    for ref in refs:
        if ref.qualified_name is not None:
            names.setdefault(recorded_path_key(ref), ref.qualified_name)
    named: list[ParsedDependencyRef] = []
    for ref in refs:
        name = names.get(recorded_path_key(ref))
        if ref.qualified_name is None and name is not None:
            ref = replace(ref, qualified_name=name)
        named.append(ref)
    return named


def parse_link_path_refs(
    link_bin: Path,
    owners: Sequence[str] = (),
    version: LinkTableVersion | None = None,
) -> list[ParsedDependencyRef]:
    """A recorded PATH for EVERY file a link binary references, from its ``PTH0``
    path records. LabVIEW stores a ``PTH0`` for each dependency it tracks (it is
    what LabVIEW uses to relink / to prompt "find <this file>" when one is
    missing) across ``_LIvi.bin`` (VI-level), ``_LIbd.bin`` (block diagram) and
    ``_LIfp.bin`` (front panel). Each ``PTH0``'s components ARE the path
    (caller-relative; a leading empty pops one level, per
    ``ParsedDependencyRef.resolve_against``) and its LAST component is the
    referenced file's leaf (``*.vi`` / ``*.vim`` / ``*.vit`` / ``*.lvclass`` /
    ``*.ctl`` / ``*.lvlib``).

    Recovering these gives the loader a recorded path for the referenced CLASSES
    and TYPEDEFS too — not just SubVIs — so the whole dependency closure resolves
    by PATH with no name-search, identically on web and desktop. Each ref's
    qualified name is the one its record gives that file
    (``recorded_file_name``; ``owners`` is the VI's own ``LIBN`` chain), None
    when the record names none (it is then named by its file). Each ref carries
    its record's link flag when the table's ``version`` is given.
    """
    try:
        data = link_bin.read_bytes()
    except OSError:
        return []

    record_names = decode_record_names(data, version)
    section = link_bin.stem.rsplit("_", 1)[-1]  # LIvi, LIbd or LIfp
    refs: list[ParsedDependencyRef] = []
    seen: set[tuple[str, ...]] = set()
    for m in re.finditer(b"PTH0", data):
        tokens, _next_idx = _decode_pth0_components(data, m.start(), len(data))
        if not tokens:
            continue
        leaf = tokens[-1]
        if not _names_a_dependency_file(leaf):
            continue
        record = record_names.get(m.start())
        key = (record.ident if record is not None else "", leaf, *tokens)
        if key in seen:
            continue
        seen.add(key)
        # The ``PTH0`` header is the tag, the total length, the path type, the
        # component count.
        path_type = int.from_bytes(data[m.start() + 8 : m.start() + 10], "big")
        refs.append(
            ParsedDependencyRef(
                name=leaf,
                path_tokens=tokens,
                qualified_name=(
                    recorded_file_name(record.ident, record.name_parts, leaf, owners)
                    if record is not None
                    else None
                ),
                path_type=path_type,
                record=record.ident if record is not None else None,
                link_flag=record.link_flag if record is not None else None,
                uids=record.uids if record is not None else (),
                section=section,
            )
        )
    return refs


def _names_a_dependency_file(leaf: str) -> bool:
    """Whether a recorded path's last component is a file a VI depends on."""
    return is_vi_file(leaf) or leaf.endswith((".lvclass", ".ctl", ".lvlib"))


# The decoded link-table sections whose ``LinkSavePathRef`` records
# ``parse_xml_link_path_refs`` reads: the XML form of ``_LIvi.bin``,
# ``_LIbd.bin`` and ``_LIfp.bin``.
_LINK_TABLE_SECTIONS = ("LIvi", "LIbd", "LIfp")


def parse_xml_link_path_refs(
    main_root: ET.Element, owners: Sequence[str] = ()
) -> list[ParsedDependencyRef]:
    """The recorded PATH of every file the DECODED link tables reference — the
    XML counterpart of :func:`parse_link_path_refs`, for a VI whose link tables
    pylabview decoded into its main XML (no ``_LI*.bin`` sidecar). Every
    ``LinkSavePathRef`` counts, also one whose record names no qualified name
    (``VILB``, the VI's link to its own class or library), so the loader finds
    that file by the path the VI records for it. Each ref's qualified name is
    the one its record gives that file (``recorded_file_name``, from the
    record's ``LinkSaveQualName``). In document order."""
    encoding = xml_text_encoding(main_root)
    refs: list[ParsedDependencyRef] = []
    for section in _LINK_TABLE_SECTIONS:
        for table in main_root.findall(section):
            for record in table.iter():
                name_parts = unwrap_link_names(
                    [s.text or "" for s in record.findall("LinkSaveQualName/String")],
                    encoding,
                )
                for path_ref in record.findall("LinkSavePathRef"):
                    # <String /> (self-closing) is an empty token: one '..' step.
                    tokens = [
                        s.text if s.text is not None else ""
                        for s in path_ref.findall("String")
                    ]
                    if not tokens or not _names_a_dependency_file(tokens[-1]):
                        continue
                    tp_val = path_ref.get("TpVal")
                    flag = record.get("LinkSaveFlag")
                    refs.append(
                        ParsedDependencyRef(
                            name=tokens[-1],
                            path_tokens=tokens,
                            qualified_name=recorded_file_name(
                                record.tag, name_parts, tokens[-1], owners
                            ),
                            path_type=int(tp_val) if tp_val is not None else None,
                            record=record.tag,
                            link_flag=int(flag) if flag is not None else None,
                            uids=tuple(
                                int(o.text, 16)
                                for o in record.findall("LinkOffsetList/Offset")
                                if o.text
                            ),
                            section=section,
                        )
                    )
    return refs


def parse_vipi_from_livi(livi_path: Path) -> list[ParsedDependencyRef]:
    """Parse the callees of a ``_LIvi.bin`` (VI-level link identity) as
    dependency refs, each with the owner chain and path its ``VIPI`` record
    carries.

    ``_LIvi.bin`` is LabVIEW's VI-LEVEL link table — distinct from the
    ``_LIbd.bin`` block-diagram table read by ``link_table.read_iuse_links``. It
    carries a ``VIPI`` record for EVERY subVI the diagram calls, including the
    dynamic-dispatch (``dynIUse``) calls that leave NO ``IUVI`` in ``_LIbd.bin``
    — so it is the only record that names those callees. Each record:

        VIPI [uint32 count] [count name strings] [PTH0 path] [trailer]

    ``count`` name strings: 0 = the VI's own class-context record (no callee,
    skipped); otherwise the owner chain of the called method, outermost first —
    ``[<Library>.lvlib,] [<Class>.lvclass,] <Method>.vi``. A method name is a
    wrapped pascal string ``[len][0x01][inner_len][text]``; a library or class
    name is a plain ``[len][text]`` (its text never starts with ``0x01``, so the
    wrapper is detected by the first byte).

    The record's ``PTH0`` is the path of the file the chain's owner is: the class
    for a class method (the method file itself sits in that class's member list,
    possibly in a subfolder or an ancestor class — not assumed to sit beside the
    class file). A record naming only the method gets the ``PTH0`` class's name
    as its owner. A record with no path gives no ref. Each ref's qualified name is the
    owner chain joined with ``:`` (as the block-diagram records name it).
    """
    try:
        data = livi_path.read_bytes()
    except OSError:
        return []

    refs: list[ParsedDependencyRef] = []
    starts = [m.start() for m in re.finditer(b"VIPI", data)]
    starts.append(len(data))

    for i in range(len(starts) - 1):
        rec_start, rec_end = starts[i], starts[i + 1]
        p = rec_start + 4  # past the 'VIPI' tag
        if p + 4 > rec_end:
            continue
        count = struct.unpack(">I", data[p : p + 4])[0]
        p += 4
        if count == 0 or count > 4:  # 0 = own-context record; >4 = misparse
            continue

        names: list[str] = []
        for _ in range(count):
            if p >= rec_end:
                break
            slen = data[p]
            p += 1
            if slen == 0 or p + slen > rec_end:
                break
            raw = data[p : p + slen]
            p += slen
            text = decode_labview_text(unwrap_pascal_name(raw))
            names.append(text.strip())

        if not names or not is_vi_file(names[-1]):
            continue
        pth0 = data.find(b"PTH0", p, rec_end)
        if pth0 < 0:
            continue
        tokens, _next = _decode_pth0_components(data, pth0, rec_end)
        if not tokens:
            continue
        method = names[-1]
        if len(names) == 1 and tokens[-1].lower().endswith(".lvclass"):
            names = [tokens[-1], method]
        refs.append(
            ParsedDependencyRef(
                name=method,
                path_tokens=tokens,
                qualified_name=":".join(names),
                path_type=int.from_bytes(data[pth0 + 8 : pth0 + 10], "big"),
            )
        )

    return refs
