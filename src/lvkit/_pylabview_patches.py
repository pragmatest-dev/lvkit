"""In-process monkeypatches for pylabview — all of lvkit's pylabview patches
live HERE, in one place.

pylabview is a bidirectional (``.vi`` <-> XML) tool. Several of its code paths do
work that only matters for *writing* or *validating* VIs — work that is
pathologically slow, or outright crashes, on inputs lvkit only ever READS. Since
lvkit never writes a VI back out, these patches neutralise that work.

There are two kinds of patch.

**Output-identical patches** (everything in :func:`install_pylabview_patches`
below) are verified by gating on the block-diagram XML (``BDHb``/``FPHb``), which
is all render/codegen consume — or, in the crash-guard case, simply prevent an
abort with no change to the emitted XML.

**Read support for files pylabview cannot read** change the output on purpose: a
file pylabview refuses (or leaves as raw ``.bin`` sections) is read, and its XML
gains what the section holds. They live in :mod:`lvkit._pylabview_lv8` (the
sections of a LabVIEW 8.0 - 8.5 VI) and :mod:`lvkit._pylabview_heap_format3`
(the ``BDHc`` / ``FPHc`` heaps of an 8.x VI, written as ``_BDHb.xml`` /
``_FPHb.xml``), and are installed by :func:`install_pylabview_patches` through
``install_lv8_sections`` and ``install_heap_format3``. A file of any other
version extracts to the same XML with or without them.

WRITE WARNING: because these patches neutralise write/round-trip machinery
(the password salt, the integrity-validation pass, type annotations), a patched
pylabview must NOT be used to write ``.vi`` files back out — it would produce
incorrect or corrupt VIs for the affected files. See
:func:`install_pylabview_patches` for the per-patch detail. lvkit is read-only,
so this is safe here. (Several of the crashes these guards prevent would already
stop pylabview writing those VIs anyway.)

Call :func:`install_pylabview_patches` once, early (lvkit's extractor does this on
import). It is idempotent.
"""

from __future__ import annotations

import re
import warnings
from decimal import Decimal, localcontext
from typing import Any
from xml.etree import ElementTree

from .heap_text import encode_default_data

# pylabview's LVheap.py uses invalid escape sequences in plain strings (e.g.
# re.match("^\\(...")), which Python 3.12+ emits as a *compile-time*
# SyntaxWarning — and a future Python turns into a hard SyntaxError. A runtime
# monkeypatch can't touch a compile-time warning; it fires the moment pylabview
# is first compiled, which is the import below (this module is imported ahead of
# pylabview by lvkit.extractor). A ``module=``-scoped filter does NOT catch it —
# a compile-time SyntaxWarning is attributed to the *importer's* frame, not
# "pylabview.LVheap", so only a category filter active during the compile
# matches (verified on Windows: module-scoped passes through, category-only
# suppresses). We scope that category filter to exactly this import with
# catch_warnings, leaving the process-wide filter state untouched. The real fix
# is owning the pylabview source (fork/vendor) and correcting it — task #81.
with warnings.catch_warnings():
    warnings.simplefilter("ignore", SyntaxWarning)
    import pylabview.LVblock as _lv_block  # type: ignore[import-untyped]
    import pylabview.LVdatafill as _lv_datafill  # type: ignore[import-untyped]
    import pylabview.LVdatatype as _lv_datatype  # type: ignore[import-untyped]
    import pylabview.LVdatatyperef as _lv_datatyperef  # type: ignore[import-untyped]
    import pylabview.LVheap as _lv_heap  # type: ignore[import-untyped]
    import pylabview.LVmisc as _lv_misc  # type: ignore[import-untyped]
    import pylabview.LVrsrcontainer as _lv_rsrc  # type: ignore[import-untyped]
    import pylabview.LVxml as _lv_xml  # type: ignore[import-untyped]

    from ._pylabview_heap_format3 import install_heap_format3
    from ._pylabview_lv8 import install_lv8_sections

_installed = False


class _QuadNaN(Decimal):
    """A ``Decimal`` NaN that keeps the 128 bits it was read from (a ``Decimal``
    NaN holds too few digits for the 111 payload bits)."""

    bits: int


def _read_quad_float(bldata):  # type: ignore[no-untyped-def]
    """Read an extended-precision float exactly: a signed zero, a subnormal (no
    leading 1), +/-Infinity and a NaN (keeping its bits) are each themselves; any
    other value has the implicit leading 1."""
    # Imported here: the ``lvkit.parser`` package imports the extractor, which
    # imports this module ahead of pylabview.
    from .parser.extended_float import (
        EXPONENT_MASK,
        binary128_parts,
        binary128_significand,
    )

    raw = int.from_bytes(bldata.read(16), byteorder="big", signed=False)
    negative, exponent, fraction = binary128_parts(raw)
    if exponent == EXPONENT_MASK:
        if fraction == 0:
            return Decimal("-Infinity" if negative else "Infinity")
        nan = _QuadNaN("NaN")
        nan.bits = raw
        return nan
    if exponent == 0 and fraction == 0:
        return Decimal("-0" if negative else "0")
    significand, scale = binary128_significand(exponent, fraction)
    with localcontext() as ctx:
        # 36 digits are held; the rest is margin for the scientific notation.
        ctx.prec = 39
        return (
            Decimal(-1 if negative else 1)
            * Decimal(significand)
            * (Decimal(2) ** scale)
        )


def _special_quad_bits(val: Decimal) -> int | None:
    """The 128 bits of an extended-precision value pylabview's writer cannot
    pack: a NaN, an infinity, a zero or a subnormal. ``None`` for any other."""
    from .parser.extended_float import EXPONENT_BIAS, binary128_bits

    if val.is_nan():
        return getattr(val, "bits", binary128_bits(val))
    smallest_normal = Decimal(2) ** (1 - EXPONENT_BIAS)
    if val.is_finite() and val != 0 and abs(val) >= smallest_normal:
        return None
    return binary128_bits(val)


def install_pylabview_patches() -> None:
    """Apply all pylabview patches. Idempotent — safe to call more than once.

    .. warning::
       **READ-ONLY. These patches make lvkit's parse -> render/transpile path
       robust and fast by neutralising work only the WRITE / round-trip
       (XML -> .vi) direction of pylabview needs. If lvkit ever gains a
       VI-WRITING path, a patched pylabview would emit INCORRECT or CORRUPT VIs
       for the affected files** — a stubbed password salt (#2) breaks the
       block-diagram integrity hash, a skipped validation pass (#3) removes the
       self-check, and dropped type annotations (#4) can't be reconstructed. A
       writer must run against UNPATCHED pylabview (or a dedicated write path).
       (For the VIs that hit #3/#4 this is moot: they crash on parse today, so
       pylabview can't faithfully write them back regardless.) lvkit only reads,
       so this is safe here.

    1. **``frexpQuadFloat``** (perf) — an O(exponent) ``Decimal``-halving loop
       that runs its full 16384-iteration safety cap (~1.2s each) on
       out-of-quad-range EXT constants. Replaced with an O(1) log jump for
       extreme magnitudes; the exact original loop is kept for normal
       magnitudes, so their output is unchanged by construction.
    2. **``BDPW.scanForHashSalt``** (perf) — brute-forces the block-diagram
       password salt over 256**3 MD5s (~30s on LVOOP/interface VIs whose salt
       source lives in an external class). The salt is password/round-trip
       metadata we never read, so it is stubbed to a fixed value; the
       ``BDHb``/``FPHb`` block XML is unaffected. (A re-saved VI would carry a
       wrong salt/hash — write path only.)
    3. **``VI.checkSanity``** (crash guard) — skip the read-time sanity
       VALIDATION pass. ``readRSRC`` discards its result (warnings only), and it
       crashes on under-populated type descriptors from LVOOP VIs parsed without
       their external class context — ``prop1`` / ``flavor`` / ``variobj`` all
       stay ``None`` and the per-type checks compare them (``prop1 & ~1``,
       ``flavor > 127``, ``variobj.expectedRSRCSize()``) with no guard. Write /
       round-trip machinery we don't need; parsed data is unaffected
       (``BDHb``/``FPHb`` byte-identical with it skipped).
    4. **``TypeDescListBase.commentSpecialTypes``** (crash guard) — a cosmetic
       pass that annotates type descriptors with purpose text / comments. It
       assumes probe/hilite tables expose ``getNumRepeats()``; for some LVOOP
       VIs a table is a ``TDObjectCluster`` (no such method) -> ``AttributeError``
       aborts the parse. Contributes NOTHING to the block-diagram XML (verified:
       ``BDHb`` byte-identical with it no-op'd); catch the ``AttributeError``,
       equivalent to the upstream ``hasattr(td, 'getNumRepeats')`` guard.
    13. **``readQuadFloat``** (decode fix) — an extended-precision number is read
       exactly (``parser.extended_float``): a signed zero, a subnormal (no
       implicit leading 1), +/-Infinity and a NaN (with its bits) are each
       themselves, and every other value has the implicit leading 1. The text
       writer prints every zero, infinity, NaN and subnormal with its bits, so
       the XML reads back to the same 16 bytes.
    14. **``RefnumUsrDefTagFlt``** (decode fix) — a User Defined Tag Flatten
       refnum (RefType 29) carries the same padded type-name string after its
       client index as a User Defined refnum (RefType 21), but pylabview's class
       for it stops before that string, so every such descriptor (an IMAQ image
       refnum, ``IMAQImage``) failed its size check and was stubbed. It is
       read as a ``RefnumUsrDefined``, so ``TypeName`` reaches the XML.
    """
    global _installed
    if _installed:
        return

    # (1) frexpQuadFloat — O(1) log jump for extreme magnitudes.
    _orig_frexp = _lv_misc.frexpQuadFloat
    _ln2 = Decimal(2).ln()

    def _fast_frexp(d, e_largest=16384):  # type: ignore[no-untyped-def]
        # Delegate to the exact original loop for zero/NaN and any normal
        # magnitude (|d| within ~1e280), so those results are byte-identical.
        if d == 0 or d != d or -280 < abs(d).adjusted() < 280:
            return _orig_frexp(d, e_largest)
        neg = d < 0
        ad = -d if neg else d
        e = int(ad.ln() / _ln2) + 1
        f = ad / (Decimal(2) ** e)
        while f >= 1:
            f /= 2
            e += 1
        while f < Decimal("0.5"):
            f *= 2
            e -= 1
        return (-f, e) if neg else (f, e)

    _lv_misc.frexpQuadFloat = _fast_frexp

    # (2) BDPW.scanForHashSalt — stub the block-diagram password salt search.
    def _skip_salt_scan(  # type: ignore[no-untyped-def]
        self, section_num, presalt_data=b"", postsalt_data=b""
    ):
        section = self.sections[section_num]
        section.salt_td_flat_idx = None
        section.salt = b"\x00" * 12
        section.salt_source = None
        return section.salt

    _lv_block.BDPW.scanForHashSalt = _skip_salt_scan

    # (3) VI.checkSanity — skip the read-time sanity VALIDATION pass. readRSRC
    # discards its result (it only emits warnings), and the pass crashes on
    # under-populated type descriptors from LVOOP VIs parsed without their
    # external class context — prop1 / flavor / variobj all stay None and the
    # per-type checkSanity methods compare them (``prop1 & ~1``, ``flavor > 127``,
    # ``variobj.expectedRSRCSize()``) with no None guard. It is write/round-trip
    # machinery we don't need for read-only extraction, and the parsed data is
    # unaffected (BDHb/FPHb byte-identical with it skipped). Keep ``parseData()``
    # (the parse side-effect) but skip the crashing per-block sanity checks.
    def _skip_checksanity(self):  # type: ignore[no-untyped-def]
        for block in self.blocks.values():
            block.parseData()
        return True

    _lv_rsrc.VI.checkSanity = _skip_checksanity

    # (4) TypeDescListBase.commentSpecialTypes — a cosmetic pass that annotates
    # type descriptors with purpose text / data-fill comments. It assumes the
    # probe/hilite tables are repeated types exposing ``getNumRepeats()``, but
    # for some LVOOP VIs a table resolves to a ``TDObjectCluster`` (no such
    # method) -> AttributeError aborts the whole parse. The pass contributes
    # NOTHING to the block-diagram XML (verified: BDHb is byte-identical with
    # this method no-op'd), so catching the AttributeError — equivalent to the
    # upstream ``hasattr(td, 'getNumRepeats')`` guard — is output-safe.
    _orig_comment = _lv_block.TypeDescListBase.commentSpecialTypes

    def _safe_comment(self, section_num):  # type: ignore[no-untyped-def]
        try:
            return _orig_comment(self, section_num)
        except AttributeError:
            return None

    _lv_block.TypeDescListBase.commentSpecialTypes = _safe_comment

    # (5) LVxml control-char escaping. pylabview escapes control chars 0-31 as
    # ``&#xNN;``, but that token means two DIFFERENT things by context:
    #   * inside CDATA it is LITERAL TEXT — valid, and recoverable (pylabview's
    #     own ``unescape_cdata_control_chars`` and lvkit's constant-value
    #     decoder both turn it back into the exact byte). So the CDATA path is
    #     already lossless and must be LEFT ALONE — we only split ``]]>`` there.
    #   * inside an ATTRIBUTE it is a genuine ENTITY REFERENCE, and XML 1.0
    #     cannot hold 0x00-0x08 / 0x0B / 0x0C / 0x0E-0x1F even as a reference
    #     (pylabview's own comment admits the parse then fails) — so binary
    #     bytes in object-name attributes produce INVALID XML that aborts the
    #     read (the #75 ParseError). Only the attribute path replaces those
    #     unrepresentable chars with U+FFFD.
    # An earlier version stripped BOTH paths, which silently corrupted binary
    # constant VALUES (they live in CDATA ``DefaultData``) — a hex ``U32 0x02``
    # became ``xFDFDFDFD`` — so the strip is now attribute-only (task #59).
    _xml_invalid = [i for i in range(32) if i not in (9, 10, 13)]

    def _strip_xml_invalid(text):  # type: ignore[no-untyped-def]
        for i in _xml_invalid:
            if chr(i) in text:
                text = text.replace(chr(i), "�")
        return text

    _orig_attr = _lv_xml.escape_attribute_control_chars
    _orig_cdata = _lv_xml.escape_cdata_control_chars

    def _safe_attr(text):  # type: ignore[no-untyped-def]
        return _orig_attr(_strip_xml_invalid(text))

    def _safe_cdata(text):  # type: ignore[no-untyped-def]
        # Split any ``]]>`` so string data containing it (e.g. a constant that is
        # itself an XML document) can't close the CDATA section early — the
        # standard CDATA escape. pylabview omits this, producing mismatched-tag
        # XML for such constants.
        #
        # Do NOT U+FFFD-strip control chars in the CDATA path: pylabview's own
        # ``escape_cdata_control_chars`` (``_orig_cdata``) already renders every
        # control byte as recoverable ``&#xNN;`` LITERAL TEXT, which is valid
        # inside CDATA and round-trips (``unescape_cdata_control_chars`` /
        # lvkit's constant-value decoder both recover the exact bytes). The
        # earlier blanket strip ran BEFORE that escaper, so it clobbered binary
        # constant values before they could be encoded — a hex ``U32 0x02``
        # constant serialized as ``����`` and rendered ``xFDFDFDFD`` instead of
        # ``x2`` (task #59). U+FFFD is only needed on the ATTRIBUTE path, where
        # ``&#xNN;`` is a genuine ENTITY REFERENCE and XML 1.0 rejects it for
        # control chars (the real #75 ParseError).
        text = text.replace("]]>", "]]]]><![CDATA[>")
        return _orig_cdata(text)

    _lv_xml.escape_attribute_control_chars = _safe_attr
    _lv_xml.escape_cdata_control_chars = _safe_cdata

    # (6) VCTP.exportXMLTypeDescList — per-type resilient serialization of the
    # Consolidated Type Pool. A single misaligned/corrupt flat type (e.g. an
    # LVVariant whose garbage 4-byte count 1.36e9 trips ``typedesc_list_limit``,
    # or one that expands to a multi-MB junk DataFill) raises mid-loop; the
    # generic Block section handler (LVblock.exportXMLSection) then catches it at
    # the SECTION level and dumps the ENTIRE VCTP to raw ``.bin`` — so the main
    # XML loses every ``FlatTypeID`` TypeDesc AND the ``<TopLevel>`` map.
    # Downstream, ``parse_type_map_rich`` has nothing to resolve, so every
    # cluster/typedef terminal comes back with no fields — a Bundle/Unbundle By
    # Name on a typedef cluster can't recover its field names. The type that
    # fails to serialize is one whose descriptor is damaged or whose body
    # pylabview's reader for its kind does not fully read.
    #
    # The type STRUCTURE parses fine (each flat type is parsed from its own
    # offset — one bad type doesn't cascade); only serializing that one type
    # blows up. So make the per-type export resilient: a type that fails to
    # serialize becomes a position-preserving ``Void`` stub and the loop
    # continues, so all the VALID types + the ``<TopLevel>`` map still reach the
    # XML. The stub MUST occupy the slot — ``FlatTypeID`` is the ordinal
    # position, and TopLevel maps consolidated->flat by that index.
    #
    # Output-safe: a valid type serializes through the byte-for-byte original
    # code path (same ``exportXML``/``exportXMLFinish`` calls, same fname), so a
    # VI with no corrupt type is byte-identical. ONLY a type that today forces
    # the whole section to unusable ``.bin`` changes — it becomes one stub
    # instead of nuking the pool. (Write caveat as above: a stubbed type can't
    # be written back faithfully — read path only.)
    _orig_tdlist = _lv_block.VCTP.exportXMLTypeDescList

    def _salvaged_refnum(td):  # type: ignore[no-untyped-def]
        """What a reference descriptor says before its body: its refnum kind (the
        16-bit code right after the 4-byte header)."""
        element = _lv_xml.Element("TypeDesc")
        element.set("Type", "Refnum")
        raw = td.raw_data or b""
        if len(raw) >= 6:
            try:
                kind = _lv_datatyperef.refnumEnToName(int.from_bytes(raw[4:6], "big"))
                element.set("RefType", kind)
            except Exception:  # noqa: BLE001 -- an unnamed kind stays unnamed
                pass
        return element

    def _salvaged_type_desc(td):  # type: ignore[no-untyped-def]
        """The part of a descriptor that parsed before its body failed to: a
        reference's kind, inside its type definition's labels. Anything else is a
        Void that holds the position. The refnum's own body (its tag and Variant)
        is not needed to know what kind of value it holds."""
        TD_FULL_TYPE = _lv_datatype.TD_FULL_TYPE
        try:
            td.parseData()
        except Exception:  # noqa: BLE001 -- what parsed before the failure is kept
            pass
        element = _lv_xml.Element("TypeDesc")
        element.set("Format", "corrupt-stub")
        element.set("Type", "Void")
        if td.otype == TD_FULL_TYPE.TypeDef and td.clients:
            inner = td.clients[0].nested
            if inner is not None and inner.otype == TD_FULL_TYPE.Refnum:
                element.set("Type", "TypeDef")
                nested_element = _salvaged_refnum(inner)
                nested_element.set("Nested", "True")
                element.append(nested_element)
                for label in td.labels:
                    text = label.decode("mac_roman", "replace") if label else ""
                    _lv_xml.SubElement(element, "Label").set("Text", text)
        elif td.otype == TD_FULL_TYPE.Refnum:
            element = _salvaged_refnum(td)
            element.set("Format", "corrupt-stub")
        return element

    def _resilient_tdlist(  # type: ignore[no-untyped-def]
        self, section_elem, section_num, section, fname_base
    ):
        TD_FULL_TYPE = _lv_datatype.TD_FULL_TYPE
        TDObject = _lv_datatype.TDObject
        stringFromValEnumOrInt = _lv_datatype.stringFromValEnumOrInt
        for i, clientTD in enumerate(section.content):
            nested = clientTD.nested
            desc = nested.full_name if len(nested.full_name) > 0 else "Type Descriptor"
            if len(nested.purpose) > 0:
                desc += "; " + nested.purpose
            section_elem.append(
                _lv_xml.Comment(f" FlatTypeID {nested.index:d}: {desc} ")
            )
            subelem = _lv_xml.SubElement(section_elem, "TypeDesc")
            try:
                subelem.set(
                    "Type",
                    f"{stringFromValEnumOrInt(TD_FULL_TYPE, nested.otype):s}",
                )
                fname = f"{fname_base:s}_td{i:04d}"
                if not self.po.raw_connectors:
                    nested.exportXML(subelem, fname)
                    nested.exportXMLFinish(subelem)
                else:
                    TDObject.exportXML(nested, subelem, fname)
                    TDObject.exportXMLFinish(nested, subelem)
            except Exception:  # noqa: BLE001 — corrupt type -> position-holding stub
                section_elem.remove(subelem)
                section_elem.append(_salvaged_type_desc(nested))

    _resilient_tdlist.__wrapped__ = _orig_tdlist  # type: ignore[attr-defined]
    _lv_block.VCTP.exportXMLTypeDescList = _resilient_tdlist

    # (7) HeapNodeString.prepareContentXML — byte-EXACT binary DefaultData, with a
    # large value written compressed (see ``heap_text``).
    # pylabview serializes every string heap value by decoding the raw bytes
    # through a text codec (``self.content.decode(self.vi.textEncoding)``). For a
    # binary ``DefaultData`` value — a constant's FLATTENED bytes: a 4-byte
    # big-endian length prefix + content — any byte >= 0x80 is not representable
    # in the mac_roman -> native transcode (``normalize_extracted_xml``) and
    # collapses to U+FFFD, which our ``decode_xml_entities_to_bytes`` recovers as
    # 0xFD. So a 250-byte string whose length prefix is ``00 00 00 FA`` reads back
    # as 253, and the constant decodes to an EMPTY string (the whole 22-line
    # dictionary constant renders as a blank box). LabVIEW display TEXT
    # (labels / node & method names / format strings) legitimately rides the
    # mac_roman + normalize path and must stay literal, so we rewrite ONLY the
    # binary ``OF__DefaultData`` tag: emit each byte as a printable-ASCII literal
    # or an ``&#xNN;`` entity of the byte value — exactly the byte-entity form the
    # constant reader and the text-encoding tests already expect. Entities are
    # ASCII, so ``normalize_extracted_xml`` leaves them untouched and the reader
    # recovers each byte; the value's final code page is then applied by
    # ``decode_labview_text`` (so a CJK string constant still decodes correctly).
    _default_data_tag = _lv_heap.OBJ_FIELD_TAGS.OF__DefaultData
    _orig_prep = _lv_heap.HeapNodeString.prepareContentXML

    def _byte_exact_default_data(self, fname_base):  # type: ignore[no-untyped-def]
        content = self.content
        if (
            self.tagEn != _default_data_tag
            or content is None
            or isinstance(content, bool)
        ):
            return _orig_prep(self, fname_base)
        return encode_default_data(content)

    _lv_heap.HeapNodeString.prepareContentXML = _byte_exact_default_data

    # (9) Set and Map type descriptors. Type codes 0x73 (Set) and 0x74 (Map) are
    # not in pylabview's type table, so they fall into its refnum family, whose
    # body parser reads the descriptor's bytes as a refnum type code and a client
    # list that is not there (a Map came out with no members; a Set with a runaway
    # list of garbage). Their bodies, read from the corpus's own descriptors:
    #
    #   Map  [header][2][key type index][value type index][label]
    #   Set  [header][element type index][label]
    #
    # (a Map's leading 2 is a member count, like a cluster's; a Set's one member
    # is named directly -- its leading word is the element's index, which varies
    # from descriptor to descriptor). The patched classes export each member as a
    # ``<TypeDesc TypeID=n>`` child; the type code is written to the XML as
    # ``115`` / ``116``.
    _orig_new_td = _lv_datatype.newTDObject
    _TDObject = _lv_datatype.TDObject

    class _SetTDObject(_lv_datatype.TDObjectCluster):  # type: ignore[misc]
        def parseRSRCData(self, bldata):  # type: ignore[no-untyped-def]
            self.otype, self.oflags, _obj_len = _TDObject.parseRSRCDataHeader(bldata)
            element, _length = self.parseRSRCIndexedTD(bldata)
            self.clients = [element]
            self.parseRSRCDataFinish(bldata)

    def _new_td_object(vi, blockref, idx, obj_flags, obj_type, po):  # type: ignore[no-untyped-def]
        if obj_type == 0x73:
            return _SetTDObject(vi, blockref, idx, obj_flags, obj_type, po)
        if obj_type == 0x74:
            return _lv_datatype.TDObjectCluster(
                vi, blockref, idx, obj_flags, obj_type, po
            )
        return _orig_new_td(vi, blockref, idx, obj_flags, obj_type, po)

    _new_td_object.__wrapped__ = _orig_new_td  # type: ignore[attr-defined]
    _lv_datatype.newTDObject = _new_td_object
    # The VCTP block reads its descriptors through its own star-imported name.
    _lv_block.newTDObject = _new_td_object

    # (10) Two per-call hot spots on large VIs (perf). Each is called millions
    # of times on a VI with big constant data, and each rebuilt its lookup on
    # every call: ``TDObject.fullType`` built a set of every TD_FULL_TYPE value,
    # and LVxml's ``_escape_cdata`` (installed on ElementTree) scanned the text
    # once per control character. Build the set once; find control characters
    # with one compiled pattern. Same results for every input.
    _full_type_values = frozenset(item.value for item in _lv_datatype.TD_FULL_TYPE)
    _full_type_enum = _lv_datatype.TD_FULL_TYPE

    def _full_type(self):  # type: ignore[no-untyped-def]
        if self.otype not in _full_type_values:
            return self.otype
        return _full_type_enum(self.otype)

    _full_type.__wrapped__ = _lv_datatype.TDObject.fullType  # type: ignore[attr-defined]
    _lv_datatype.TDObject.fullType = _full_type

    # pylabview's version returns ElementTree's own escape for text with no
    # control character (tab and newline excepted); take that path directly and
    # leave every other input to pylabview's version.
    _cdata_controls = re.compile("[\x00-\x08\x0b-\x1f]")
    _et: Any = ElementTree  # its private escaping hooks aren't in the stubs
    _lv_escape_cdata = _et._escape_cdata
    _std_escape_cdata = _et._original_escape_cdata

    def _escape_cdata(text):  # type: ignore[no-untyped-def]
        if isinstance(text, str) and _cdata_controls.search(text) is None:
            return _std_escape_cdata(text)
        return _lv_escape_cdata(text)

    _escape_cdata.__wrapped__ = _lv_escape_cdata  # type: ignore[attr-defined]
    _et._escape_cdata = _escape_cdata

    # (11) ImageBlock.parseRSRCSectionData — read a VI's icon with Pillow's
    # ``Image.load()``. pylabview calls ``Image.getdata()`` only to make Pillow
    # read the image now instead of lazily; Pillow deprecates ``getdata`` (to be
    # removed in Pillow 14), and ``load()`` is its documented way to read the
    # pixel data. The icon PNGs are byte-identical.
    _orig_parse_image = _lv_block.ImageBlock.parseRSRCSectionData

    def _parse_image(self, section_num, bldata):  # type: ignore[no-untyped-def]
        section = self.sections[section_num]
        section.image = None
        image = _lv_block.Image.open(bldata)
        section.image = image
        image.load()

    _parse_image.__wrapped__ = _orig_parse_image  # type: ignore[attr-defined]
    _lv_block.ImageBlock.parseRSRCSectionData = _parse_image

    # (12) Read support for the sections of a LabVIEW 8.0 - 8.5 VI.
    install_lv8_sections()

    # (12b) Read support for the format 3 heaps (``BDHc`` / ``FPHc``) of an 8.6 VI.
    install_heap_format3()

    # (13) Exact extended-precision (EXT) values. ``readQuadFloat`` is imported by
    # name into three pylabview modules (LVdatafill, LVdatatype, LVheap reaches it
    # through LVmisc), so each name is replaced. The text writer's hex-bits form
    # is what lvkit's own DataFill reader takes back: ``0``, ``-0``, ``Infinity``
    # and ``nan (0x...)``. A value the writer packs correctly is passed through.
    _lv_misc.readQuadFloat = _read_quad_float
    _lv_datafill.readQuadFloat = _read_quad_float
    _lv_datatype.readQuadFloat = _read_quad_float

    _orig_unequivocal = _lv_datatype.numericToStringUnequivocal
    _extended_types = frozenset(
        {
            _lv_datatype.TD_FULL_TYPE.NumFloatExt,
            _lv_datatype.TD_FULL_TYPE.UnitFloatExt,
        }
    )

    def _unequivocal(val, tdType):  # type: ignore[no-untyped-def]
        if tdType in _extended_types and isinstance(val, Decimal):
            bits = _special_quad_bits(val)
            if bits is not None:
                text = "nan" if val.is_nan() else f"{val:.39g}"
                return f"{text} (0x{bits:032X})"
        return _orig_unequivocal(val, tdType)

    _unequivocal.__wrapped__ = _orig_unequivocal  # type: ignore[attr-defined]
    _lv_datatype.numericToStringUnequivocal = _unequivocal

    # (14) User Defined Tag Flatten refnum (RefType 29): its body is a User
    # Defined refnum's -- the client list, then the type name as a 1-byte length
    # and the characters, padded to an even size. For ``IMAQImage``:
    #   40 70 00 1d | 09 "IMAQImage" | 00 00 | 09 "IMAQImage" | 19 00 80
    # The refnum factory looks the class up in the module globals on each call,
    # so rebinding the name is enough.
    class _RefnumUsrDefTagFlt(_lv_datatyperef.RefnumUsrDefined):  # type: ignore[misc]
        pass

    _lv_datatyperef.RefnumUsrDefTagFlt = _RefnumUsrDefTagFlt

    _installed = True
