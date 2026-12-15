"""Parse LabVIEW library, class, and project files (``.lvlib`` / ``.lvclass`` /
``.lvproj``) — the single reader of those container files. Extracts what each
file records: a class's methods, inheritance, private-data fields and version,
plus its block-diagram wire appearance (Wire Appearance page). NOT block-diagram
"structures" (while/for/case/sequence) — those are graph nodes parsed elsewhere.
"""

from __future__ import annotations

import os
import posixpath
import re
import sys
import warnings
import xml.etree.ElementTree as ET
from collections.abc import Iterator
from dataclasses import dataclass, field
from dataclasses import replace as dc_replace
from pathlib import Path
from typing import Any

from lvkit.cache_paths import LibraryRoots
from lvkit.extractor import extract_vi_xml
from lvkit.models import (
    _LV_TO_PYTHON_TYPE,
    ClusterField,
    LVType,
    LVTypeKind,
    SavedTag,
    WireLineStyle,
    WireStyle,
)
from lvkit.parser.metadata import _decode_pth0_components
from lvkit.parser.models import ParsedDependencyRef
from lvkit.parser.saved_tags import read_property_tags
from lvkit.recorded_files import locate_recorded

from .type_names import ROOT_CLASS
from .vi_files import (
    VI_EXTENSIONS,
    glob_vi_files,
    is_vi_file,
    rglob_vi_files,
    strip_vi_extension,
)


@dataclass
class LVMethod:
    """A method in a LabVIEW class."""

    name: str
    vi_path: str
    scope: str  # "public", "private", "protected", "community"
    is_static: bool = False
    # The name of the property (``NI.ClassItem.Property.LongName``) whose
    # ``Property Definition`` folder lists this VI; None for an ordinary method.
    property_name: str | None = None
    # That property's path in the class's project tree: the names of the
    # folders it sits in and of its ``Property Definition`` item, joined by
    # ``PROPERTY_PATH_SEPARATOR``. A class Property Node row names the property
    # it reads or writes by this path (``Accessor:Pin Map Context``).
    property_path: str | None = None
    # NI.ClassItem.MustOverride -- a child class MUST provide its own
    # implementation of this dynamic-dispatch method. Default False when the
    # property is absent (the overwhelming common case).
    must_override: bool = False
    # NI.ClassItem.MustCallParent -- an override of this method MUST call its
    # parent implementation. Rare; default False when absent.
    must_call_parent: bool = False


@dataclass
class LVPrivateDataField:
    """A private data field in a LabVIEW class."""

    name: str
    python_type: str = "Any"  # Inferred Python type
    default_value: str | None = None  # Default value expression
    lv_type_name: str = ""  # Raw LV type from VCTP (e.g. "String", "Boolean")
    sub_fields: list[LVPrivateDataField] = field(default_factory=list)
    ref_type: str = ""  # Refnum kind from VCTP (e.g. "DataValueRef"), else ""
    labelled: bool = True  # False when the VI gives no label and ``name`` is invented


@dataclass
class LVClass:
    """A LabVIEW class."""

    name: str
    path: Path
    parent_class: str | None = None
    # The parent's recorded relative URL from the class's ``Parent`` Item
    # (e.g. ``"../../Layer/Layer.lvclass"``) when declared that way — a DIRECT
    # path to the parent file, so the loader follows it directly
    # (the parent often sits in a sibling subtree, not up-tree). None when the
    # parent came only from the binary ``ParentClassLinkInfo`` (no URL there).
    parent_url: str | None = None
    # The parent's recorded PATH from the binary ``NI.LVClass.
    # ParentClassLinkInfo`` property's ``PTH0`` record (issue #84) — path
    # TOKENS, e.g. ``["<vilib>", "ActorFramework", "Actor", "Actor.lvclass"]``
    # for a vi.lib-rooted parent, in the SAME shape ``parser.models.
    # ParsedDependencyRef.path_tokens`` already uses everywhere else, so a
    # loader resolves it with the EXACT SAME ``resolve_against`` machinery a
    # SubVI/type ``<vilib>`` dependency already uses — never a new decoder.
    # None when ``ParentClassLinkInfo`` is absent (a root class) or carries
    # no ``PTH0`` marker. Present even when ``parent_url`` is ALSO set (the
    # plain-XML ``Parent`` Item, still preferred — see ``parent_url``); this
    # is the fallback for a class that has ONLY the binary property.
    parent_link_path: list[str] | None = None
    # The PTH0 path type of ``parent_link_path`` (0 absolute, 1 relative).
    parent_link_path_type: int | None = None
    is_vilib_parent: bool = False
    private_data_ctl: str | None = None
    # The URL the class records for its private-data control.
    private_data_url: str | None = None
    # Where that control is: inside the class (``<X.lvclass>/<ctl>``), at
    # ``private_data_url`` read for the LabVIEW version the class was saved in
    # (``member_url_base``). None when the class records none.
    private_data_path: Path | None = None
    # The qualified name of the library the class is in, as its own
    # ``NI.Lib.ContainingLib`` string property records it
    # (``"MyParentLibrary.lvlib:MyLibrary.lvlib"``); None for a class in no
    # library.
    containing_library: str | None = None
    methods: list[LVMethod] = field(default_factory=list)
    private_data_fields: list[LVPrivateDataField] = field(default_factory=list)
    # NI.Lib.Version, verbatim dotted-quad string (e.g. "1.0.0.7"). Present on
    # ~100% of classes; None if absent.
    version: str | None = None
    # The tags the class file saves: its ``<Property>`` elements, in file order.
    tags: list[SavedTag] = field(default_factory=list)
    # The FULL ancestor chain, nearest-first (immediate parent -> ... ->
    # root) -- built by recursively following parent_class and resolving each
    # ancestor's own .lvclass file on disk (see _build_ancestor_chain). Best
    # effort: stops (without erroring) the moment an ancestor's file can't be
    # located, so it may be a PREFIX of the true chain for a class whose
    # ancestor tree isn't fully present in this checkout.
    ancestors: list[str] = field(default_factory=list)
    # The class's own wire style (Class Properties -> Wire Appearance), decoded
    # from its CoreWirePen/EdgeWirePen properties. None when the class uses the
    # default/inherited look (no pen properties) -- callers then fall back to the
    # parent chain or the generic per-family wire color.
    wire_style: WireStyle | None = None


@dataclass
class LVLibrary:
    """A LabVIEW library."""

    name: str
    path: Path
    version: str | None = None
    members: list[LVLibraryMember] = field(default_factory=list)
    # The tags the library file saves: its ``<Property>`` elements, in file order.
    tags: list[SavedTag] = field(default_factory=list)


@dataclass
class LVProjectItem:
    """An item in a LabVIEW project."""

    name: str
    item_type: str  # "VI", "LVClass", "Library", "Folder", "Document", etc.
    url: str | None  # Relative path to file (None for folders)
    children: list[LVProjectItem] = field(default_factory=list)


@dataclass
class LVProject:
    """A LabVIEW project."""

    name: str
    path: Path
    lv_version: str | None = None
    items: list[LVProjectItem] = field(default_factory=list)


@dataclass
class LVProjectMember:
    """One loadable member declared in a ``.lvproj``, with the tree context a
    flat ``(name, path)`` list loses.

    ``target`` is the nearest build/execution-target ancestor's name (a
    ``.lvproj``'s top-level ``<Item>``s ARE its targets — ``My Computer`` and,
    on real-time/FPGA systems, RT/FPGA targets); every member sits under one.
    ``is_dependency`` is True when the member lives inside the target's auto-
    collected ``Type="Dependencies"`` group (a pulled-in transitive reference,
    mostly vi.lib), False when it's content the developer explicitly placed in
    the project tree. ``path`` is the file the URL names (``resolve_item_url``);
    existence / in-repo classification is the index layer's job.
    """

    member_type: str  # "VI" | "Control" | "LVClass" | "Library"
    name: str
    url: str
    path: Path
    target: str
    is_dependency: bool


@dataclass
class LVLibraryMember:
    """A member (VI, class, or nested library) in a library."""

    name: str
    member_type: str  # "VI", "LVClass", "Library"
    url: str


# Method scope mapping. LabVIEW's four member scopes (NI docs: Public /
# Community / Protected / Private) -- value 4 ("community", a.k.a. "package
# scope" in the UI) was previously missing, so those methods silently
# mislabeled as the SCOPE_MAP.get(..., "public") default. Verified against
# measurement-plugin-labview's Session Reservation.lvclass, which carries real
# MethodScope=4 methods.
SCOPE_MAP = {
    1: "public",
    2: "private",
    3: "protected",
    4: "community",
}


def _same_class(label_text: str, classname: str) -> bool:
    """Case-insensitive class-name match for a private-data owner Label vs.
    a target ``<Name>.lvclass``.

    LabVIEW class names are effectively case-insensitive — a type
    reference's casing (e.g. ``DAQmx Module Runtime.lvclass``, as recorded
    on a TypeDesc) can differ from the casing the class FILE was actually
    saved under (e.g. ``Daqmx Module runtime.lvclass`` on disk). Compares
    only the last ``:``-qualified component (a library-owned class's
    reference may be library-prefixed).
    """

    return _same_name(label_text, classname)


def _same_name(label_text: str, name: str) -> bool:
    """Case-insensitive match of the last ``:``-qualified component."""

    def norm(s: str) -> str:
        return s.rsplit(":", 1)[-1].strip().lower()

    return bool(label_text) and norm(label_text) == norm(name)


def _is_data_value_ref(f: LVPrivateDataField) -> bool:
    """True if a private-data field is a Data Value Reference: the class stores
    its real fields behind that reference (by-reference private data)."""
    return f.ref_type == "DataValueRef"


def _fields_from_xml(
    xml_path: Path,
    expected_classname: str,
    private_data_ctl: str,
) -> list[LVPrivateDataField] | None:
    """Find THIS class's private-data cluster in one main XML.

    A class's private-data cluster is wrapped in a ``TypeDef`` TypeDesc whose
    sibling ``<Label Text="...">`` children name the owning class
    (``"<Class>.lvclass"``) and the control that holds the cluster
    (``"<Class>.ctl"``), after the owning library's label when the class is in
    a library. The wrapping TypeDef is the one whose label chain has
    ``expected_classname`` immediately followed by ``private_data_ctl`` (both
    compared case-insensitively on the last ``:``-qualified component, see
    ``_same_class``). A different class merely
    referenced as a parameter, and the class's member controls (e.g.
    ``"DAQ Tasks.ctl"``), are never returned.

    A cluster holding only Data Value References (a lone one standing in
    for the real fields) is skipped so the class's control file, which
    dereferences it, supplies the fields.

    Returns the resolved fields, or ``None`` if this XML carries no matching
    private-data TypeDesc. ``None`` means "not found here, keep scanning other
    XMLs" - distinct from ``[]`` ("no fields") - which
    ``_parse_private_data_fields`` relies on.
    """
    try:
        tree = ET.parse(xml_path)
    except ET.ParseError:
        return None
    root = tree.getroot()

    for typedef in root.iter("TypeDesc"):
        if typedef.get("Type") != "TypeDef":
            continue
        labels = [lbl.get("Text", "") or "" for lbl in typedef.findall("Label")]
        if not any(
            _same_class(cls, expected_classname) and _same_name(ctl, private_data_ctl)
            for cls, ctl in zip(labels, labels[1:])
        ):
            continue
        nested = typedef.find("TypeDesc[@Nested='True']")
        if nested is None:
            continue
        type_ids = [td.get("TypeID") for td in nested.findall("TypeDesc")]
        fields = _resolve_type_ids(root, type_ids)
        if not fields:
            continue
        if all(_is_data_value_ref(f) for f in fields):
            continue
        return fields
    return None


def _parse_private_data_fields(
    lvclass_path: Path, private_data_ctl: str | None, roots: LibraryRoots
) -> list[LVPrivateDataField]:
    """Parse THIS class's own private data fields from a method VI's XML in
    the class directory.

    Any method VI that uses the class object has the class's private-data
    type definition in its VCTP section - but a VI can also reference OTHER
    classes' private data (e.g. a generic class taken as a parameter), so a
    match must be owned by ``lvclass_path``'s own class AND carry the control
    the class file records (``private_data_ctl``); see ``_fields_from_xml``.
    A class file that records no private-data control has no private data.

    Field names and LV type names are extracted from the same XML's VCTP.

    For user-defined field types (classes, typedefs), the LV type name here
    is bare (e.g. "Refnum"). Full qualification happens at the dep_graph
    level where ownership context is known.

    Prefers already-extracted ``*.xml`` sidecars sitting next to the
    ``.vi`` files (fast path — common when the whole corpus has been run
    through the pipeline before). Falls back to extracting method VIs
    on-demand (one at a time, memory-flat) when no sidecar XML exists yet —
    e.g. a class pulled fresh via ``scripts/pull_samples.sh`` with nothing
    pre-extracted.
    """
    if private_data_ctl is None:
        return []
    class_dir = lvclass_path.parent
    expected_classname = f"{lvclass_path.stem}.lvclass"

    for xml_path in sorted(class_dir.glob("*.xml")):
        if "_BDHb" in xml_path.name or "_FPHb" in xml_path.name:
            continue
        fields = _fields_from_xml(xml_path, expected_classname, private_data_ctl)
        if fields:
            return fields

    for vi_path in glob_vi_files(class_dir):
        try:
            _bd_xml, _fp_xml, main_xml = extract_vi_xml(vi_path, roots=roots)
        except RuntimeError:
            continue
        if main_xml is None:
            continue
        fields = _fields_from_xml(main_xml, expected_classname, private_data_ctl)
        if fields:
            return fields

    return []


def _private_field_lvtype(lv_type_name: str) -> LVType | None:
    """Classify a private-data field's raw LV type name into an ``LVType``.

    Shared by dep_graph class-field population (``graph/loading.py``'s
    ``load_lvclass``) and the render resolver's VI-own-inline-copy fallback
    (``render/nodes.py``'s ``_bundle_by_name_glyph``) so both agree on shape.
    """
    if not lv_type_name:
        return None
    # Leaf component for classification
    leaf = lv_type_name.rsplit(":", 1)[-1]
    if leaf.endswith(".lvclass"):
        return LVType(
            kind=LVTypeKind.CLASS,
            underlying_type=lv_type_name,
            classname=lv_type_name,
        )
    if leaf.endswith(".ctl"):
        return LVType(
            kind=LVTypeKind.TYPEDEF_REF,
            underlying_type=lv_type_name,
            typedef_name=lv_type_name,
        )
    if leaf == "Cluster":
        return LVType(kind=LVTypeKind.CLUSTER, underlying_type=lv_type_name)
    if leaf == "Array":
        return LVType(kind=LVTypeKind.ARRAY, underlying_type=lv_type_name)
    return LVType(kind=LVTypeKind.PRIMITIVE, underlying_type=lv_type_name)


def private_data_field_to_cluster_field(f: LVPrivateDataField) -> ClusterField:
    """Convert a parsed private-data field (with nested ``sub_fields``) to a
    graph ``ClusterField``, preserving the nesting so nMux/IPES-decompose
    flat-index resolution can flatten it consistently in both callers.
    """
    lv_type = _private_field_lvtype(f.lv_type_name)
    if f.sub_fields and lv_type is not None:
        lv_type = dc_replace(
            lv_type,
            fields=[private_data_field_to_cluster_field(sf) for sf in f.sub_fields],
        )
    return ClusterField(name=f.name, type=lv_type, labelled=f.labelled)


def _resolve_type_ids(
    root: ET.Element,
    type_ids: list[str | None],
    type_descs: list[ET.Element] | None = None,
    _visited: frozenset[int] | None = None,
) -> list[LVPrivateDataField]:
    """Resolve TypeID references to field definitions from VCTP.

    Gets field name from Label, LV type name from Type attribute,
    and extracts qualified classname from <Item> elements for class fields.
    Recurses into Cluster fields to capture nested sub-fields (needed for
    nMux flat-index resolution across the full cluster hierarchy).
    """
    fields: list[LVPrivateDataField] = []

    if type_descs is None:
        vctp = root.find(".//VCTP/Section")
        if vctp is None:
            return fields
        type_descs = [elem for elem in vctp if elem.tag == "TypeDesc"]

    if _visited is None:
        _visited = frozenset()

    unlabelled: list[tuple[LVPrivateDataField, int]] = []
    for position, tid in enumerate(type_ids):
        if tid is None:
            continue
        try:
            idx = int(tid)
        except ValueError:
            continue
        if idx >= len(type_descs):
            warnings.warn(
                f"TypeID {idx} is out of bounds (VCTP has {len(type_descs)} entries); "
                "skipping field",
                stacklevel=2,
            )
            continue
        if idx in _visited:
            # Circular TypeID reference in malformed VI — skip to avoid infinite loop
            continue

        type_elem = type_descs[idx]

        # Resolve the actual type element (unwrap TypeDef)
        resolved_elem = type_elem
        lv_type = type_elem.get("Type", "")
        if lv_type == "TypeDef":
            nested = type_elem.find("TypeDesc")
            if nested is not None:
                resolved_elem = nested
                lv_type = nested.get("Type", "")

        # Get label: try the resolved element first, then the outer TypeDef
        # wrapper. A field with neither is named by its position below.
        label = resolved_elem.get("Label", "") or type_elem.get("Label", "")

        # For class refnums, extract qualified classname from <Item> chain
        ref_type = resolved_elem.get("RefType", "")
        if ref_type == "UDClassInst":
            items = type_elem.findall("Item")
            if not items:
                items = resolved_elem.findall("Item")
            if items:
                lv_type = ":".join(it.get("Text", "") for it in items)

        # Recurse into Cluster sub-fields so _flatten_fields works correctly.
        # Guard against malformed circular references by tracking visited indices.
        sub_fields: list[LVPrivateDataField] = []
        if lv_type == "Cluster":
            child_ids = [c.get("TypeID") for c in resolved_elem if c.tag == "TypeDesc"]
            if child_ids:
                sub_fields = _resolve_type_ids(
                    root, child_ids, type_descs, _visited | {idx}
                )

        python_type = _lv_type_to_python(lv_type)
        field_ = LVPrivateDataField(
            name=label,
            python_type=python_type,
            lv_type_name=lv_type,
            sub_fields=sub_fields,
            ref_type=ref_type,
        )
        fields.append(field_)
        if not label:
            unlabelled.append((field_, position))

    # A field with no label is named by its position in the cluster, as every
    # other cluster field without a label is; a position name another field
    # already has gets a number after it.
    taken = {f.name for f in fields if f.name}
    for field_, position in unlabelled:
        name = f"field_{position}"
        copy = 2
        while name in taken:
            name = f"field_{position}_{copy}"
            copy += 1
        taken.add(name)
        field_.name = name
        field_.labelled = False

    return fields


def _lv_type_to_python(lv_type: str) -> str:
    """Convert LabVIEW type to Python type hint.

    Uses the canonical type mapping from graph_types.py.
    """
    # Additional types not in the core mapping
    extra_types = {
        "Refnum": "Any",  # VI references, notifiers, etc.
        "Array": "list",
        "Cluster": "dict",
    }

    return _LV_TO_PYTHON_TYPE.get(lv_type, extra_types.get(lv_type, "Any"))


def parse_lvclass(lvclass_path: Path | str, roots: LibraryRoots) -> LVClass:
    """Parse a .lvclass file to extract class structure.

    Args:
        lvclass_path: Path to the .lvclass file
        roots: The library folders of the run asking (they file the method VIs'
            extractions)

    Returns:
        LVClass with methods, inheritance, and private data info
    """
    lvclass_path = Path(lvclass_path)
    tree = ET.parse(lvclass_path)
    root = tree.getroot()

    class_name = lvclass_path.stem
    private_data_ctl = None
    methods: list[LVMethod] = []

    # Parent class. Two on-disk shapes carry it, and NOT every non-root class
    # has both: the plain-XML ``Parent`` Item carries the name AND a relative
    # URL to the parent file (preferred — a DIRECT path the loader follows with
    # no search); the binary ``NI.LVClass.ParentClassLinkInfo`` property carries
    # only the name (older/other saves). A class with the Item but no property
    # (e.g. the LabVIEW-Icon-Editor classes) would otherwise be mis-read as a
    # root, dropping its whole inherited-method surface.
    parent_url: str | None = None
    # Always decoded (issue #84): even when the plain-XML Item wins for
    # ``parent_class``/``parent_url``, its own recorded PATH is the fallback
    # ``_resolve_parent`` needs when a class has ONLY the binary property
    # (no ``Parent`` Item at all) -- cheap, the same already-parsed tree.
    link_info = _parent_from_link_info(root)
    parent_link_path = link_info[2] if link_info is not None else None
    parent_link_path_type = link_info[3] if link_info is not None else None
    item_parent = _parent_from_item(root)
    if item_parent is not None:
        parent_class, parent_url = item_parent
        is_vilib_parent = "<vilib>" in (parent_url or "")
    else:
        parent_class = link_info[0] if link_info is not None else None
        is_vilib_parent = link_info[1] if link_info is not None else False

    # Full ancestor chain, nearest-first -- best-effort on-disk resolution of
    # each ancestor's own .lvclass file (see _build_ancestor_chain). Never
    # decodes NI.LVClass.Geneology (opaque, leaks siblings).
    ancestors = _build_ancestor_chain(
        lvclass_path, parent_class, parent_url, parent_link_path, parent_link_path_type
    )

    # NI.Lib.Version -- verbatim dotted-quad string, same convention as
    # parse_lvlib's version property below.
    version = None
    containing_library = None
    for prop in root.findall("Property"):
        if prop.get("Name") == "NI.Lib.Version":
            version = prop.text
        elif prop.get("Name") == "NI.Lib.ContainingLib" and prop.text:
            containing_library = prop.text

    # The class's own record of its private-data control
    private_data_url = None
    for item in root.findall(".//Item"):
        if item.get("Type") == "Class Private Data":
            private_data_ctl = item.get("Name")
            private_data_url = item.get("URL")
            break

    # Parse items recursively (methods and private data can be in folders)
    _parse_items(root, methods, private_data_ctl)

    private_data_fields = _parse_private_data_fields(
        lvclass_path, private_data_ctl, roots
    )
    base = member_url_base(lvclass_path, root.get("LVVersion"))
    private_data_path = (
        (base / private_data_url).resolve() if private_data_url else None
    )

    return LVClass(
        name=class_name,
        path=lvclass_path,
        parent_class=parent_class,
        parent_url=parent_url,
        parent_link_path=parent_link_path,
        parent_link_path_type=parent_link_path_type,
        is_vilib_parent=is_vilib_parent,
        private_data_ctl=private_data_ctl,
        private_data_url=private_data_url,
        private_data_path=private_data_path,
        containing_library=containing_library,
        methods=methods,
        private_data_fields=private_data_fields,
        version=version,
        ancestors=ancestors,
        wire_style=_parse_wire_style(root),
        tags=read_property_tags(root),
    )


# What joins the folders and the property in a class property's path: a class
# Property Node row of the property ``Pin Map Context`` in the folder
# ``Accessor`` records ``Accessor:Pin Map Context`` (its ``PropItemName``).
PROPERTY_PATH_SEPARATOR = ":"


@dataclass(frozen=True)
class _Property:
    """The property a ``Property Definition`` folder defines: its long name and
    its path in the class's project tree."""

    name: str
    path: str


def _parse_items(
    parent_elem: ET.Element,
    methods: list[LVMethod],
    private_data_ctl: str | None,
    folders: tuple[str, ...] = (),
    accessed: _Property | None = None,
) -> None:
    """Recursively parse Item elements to find methods.

    Args:
        parent_elem: Parent XML element to search
        methods: List to append methods to
        private_data_ctl: Name of private data control (if found)
        folders: The names of the folders ``parent_elem`` sits in, outermost
            first
        accessed: The property whose folder ``parent_elem`` is, if it is one
    """
    for item in parent_elem.findall("Item"):
        item_name = item.get("Name", "")
        item_type = item.get("Type", "")

        if item_type == "Folder":
            # Recurse into folders (private, protected, etc.)
            _parse_items(
                item, methods, private_data_ctl, (*folders, item_name), accessed
            )
        elif item_type == "Property Definition":
            # The VIs listed in a property's folder are its accessors; the
            # property is named by its long name and found by its path.
            long_name = item.find("Property[@Name='NI.ClassItem.Property.LongName']")
            name = (
                long_name.text
                if long_name is not None and long_name.text
                else item_name
            )
            path = PROPERTY_PATH_SEPARATOR.join((*folders, item_name))
            _parse_items(
                item, methods, private_data_ctl, folders, _Property(name, path)
            )
        elif item_type == "VI" and is_vi_file(item_name):
            methods.append(_parse_method(item, accessed))


def _parse_method(item: ET.Element, accessed: _Property | None) -> LVMethod:
    """The method a class ``Item`` of type VI records."""
    item_name = item.get("Name", "")
    scope_prop = item.find("Property[@Name='NI.ClassItem.MethodScope']")
    static_prop = item.find("Property[@Name='NI.ClassItem.IsStaticMethod']")
    must_override_prop = item.find("Property[@Name='NI.ClassItem.MustOverride']")
    must_call_parent_prop = item.find("Property[@Name='NI.ClassItem.MustCallParent']")

    scope_val = 1  # default public
    if scope_prop is not None and scope_prop.text:
        try:
            scope_val = int(scope_prop.text)
        except ValueError:
            pass

    return LVMethod(
        name=strip_vi_extension(item_name),
        vi_path=item.get("URL", ""),
        scope=SCOPE_MAP.get(scope_val, "public"),
        is_static=_bool_property(static_prop),
        property_name=accessed.name if accessed else None,
        property_path=accessed.path if accessed else None,
        must_override=_bool_property(must_override_prop),
        must_call_parent=_bool_property(must_call_parent_prop),
    )


def _bool_property(prop: ET.Element | None) -> bool:
    """Whether a ``Bool`` class-item property is recorded as true."""
    return prop is not None and bool(prop.text) and (prop.text or "").lower() == "true"


def _lv_base64_decode(text: str) -> bytes:
    """Decode a LabVIEW-flavored base64 string (as used in
    ``NI.LVClass.ParentClassLinkInfo``).

    LabVIEW's variant of base64 uses the same 4-chars-to-3-bytes packing as
    standard base64 but a different alphabet: character codes are taken
    directly as ``ord(c) - 33`` (i.e. the alphabet starts at ``'!'``, code
    point 33) rather than the standard RFC 4648 alphabet. There is no
    padding character; a trailing partial group (fewer than 4 chars) is
    simply dropped, which is fine here since the payload we care about
    (printable path components) sits well before the end of the buffer.
    """
    s = "".join(text.split())
    out = bytearray()
    for i in range(0, len(s) - 3, 4):
        n = 0
        for c in s[i : i + 4]:
            n = (n << 6) | ((ord(c) - 33) & 0x3F)
        out += bytes([(n >> 16) & 0xFF, (n >> 8) & 0xFF, n & 0xFF])
    return bytes(out)


_PRINTABLE_RUN_RE = re.compile(rb"[ -~]{4,}")
_LVCLASS_TOKEN_RE = re.compile(r"([^\\/<>]+\.lvclass)$")


def _lv_color_hex(val: int) -> str:
    """A LabVIEW 24-bit ``0x00RRGGBB`` color int -> ``#RRGGBB``."""
    return f"#{val & 0xFFFFFF:06X}"


def _named_val(cluster: ET.Element, name: str) -> str | None:
    """The ``<Val>`` text of the direct child of ``cluster`` whose ``<Name>`` is
    ``name`` (the wire-pen fragment is a flat ``<Cluster>`` of named scalar
    elements). None if absent."""
    for child in cluster:
        if child.findtext("Name") == name:
            return child.findtext("Val")
    return None


def _pen_fragment(prop_text: str) -> ET.Element | None:
    """The self-describing ``<Cluster>`` XML fragment inside a LabVIEW-base64
    ``CoreWirePen``/``EdgeWirePen`` property (Foreground Color, Width, Style, …).
    None if missing/malformed."""
    decoded = _lv_base64_decode(prop_text)
    start = decoded.find(b"<Cluster>")
    end = decoded.rfind(b"</Cluster>")
    if start == -1 or end == -1:
        return None
    fragment = decoded[start : end + len(b"</Cluster>")].decode("ascii", "replace")
    try:
        return ET.fromstring(fragment)  # noqa: S314 -- our own decoded blob
    except ET.ParseError:
        return None


def _pen_width(frag: ET.Element | None) -> float | None:
    """A pen fragment's ``Width`` in pixels, or None."""
    val = _named_val(frag, "Width") if frag is not None else None
    return float(val) if val is not None else None


def _pen_fill_pattern(frag: ET.Element) -> tuple[int, ...]:
    """A pen fragment's 8-row ``Fill Pattern`` bitmap (one byte per row), or ()
    when absent or solid (all rows 0x00/0xFF — a flat fill, no chain)."""
    for child in frag:
        if child.findtext("Name") != "Fill Pattern":
            continue
        rows: list[int] = []
        for row in child:
            v = row.findtext("Val")
            if v is not None:
                try:
                    rows.append(int(v) & 0xFF)
                except ValueError:
                    return ()
        if all(r == 0x00 for r in rows) or all(r == 0xFF for r in rows):
            return ()  # solid fill
        return tuple(rows)
    return ()


def _parse_wire_style(root: ET.Element) -> WireStyle | None:
    """The class's own wire style from its ``CoreWirePen`` + ``EdgeWirePen``
    properties. Color/line-style come from the core (center) pen; total width and
    the outer band come from the edge pen. When the edge foreground differs from
    the core the wire has a visible two-band border, so ``edge_color`` + the
    narrower ``core_width`` are carried. None when the class sets no custom pen
    (uses the default/inherited look — the properties are absent)."""
    core_text = edge_text = None
    for prop in root.findall("Property"):
        name = prop.get("Name")
        if name == "NI.LVClass.CoreWirePen":
            core_text = "".join(prop.itertext())
        elif name == "NI.LVClass.EdgeWirePen":
            edge_text = "".join(prop.itertext())
    core = _pen_fragment(core_text) if core_text else None
    if core is None:
        return None
    fg = _named_val(core, "Foreground Color")
    if fg is None:
        return None
    edge = _pen_fragment(edge_text) if edge_text else None
    core_w = _pen_width(core)
    total_w = _pen_width(edge) or core_w or 1.0
    style = _named_val(core, "Style")
    try:
        line_style = (
            WireLineStyle(int(style)) if style is not None else WireLineStyle.SOLID
        )
    except ValueError:
        line_style = WireLineStyle.SOLID
    color = _lv_color_hex(int(fg))
    edge_fg = _named_val(edge, "Foreground Color") if edge is not None else None
    edge_color = _lv_color_hex(int(edge_fg)) if edge_fg is not None else None
    has_border = (
        edge_color is not None
        and edge_color != color
        and core_w is not None
        and core_w < total_w
    )
    return WireStyle(
        color=color,
        width=total_w,
        line_style=line_style,
        edge_color=edge_color if has_border else None,
        # Core (center) width is always carried — the fill pattern draws at the
        # CORE band width, not the wider total (edge) width. The two-band solid
        # look still keys off edge_color being present.
        core_width=core_w,
        fill_pattern=_pen_fill_pattern(core),
    )


def _parent_from_item(root: ET.Element) -> tuple[str, str | None] | None:
    """The parent class from the plain-XML ``Parent`` Item, if declared there.

    A ``.lvclass`` records inheritance as
    ``<Item Name="X.lvclass" Type="Parent" URL="../../X/X.lvclass"/>`` (inside a
    ``Parent Libraries`` group). This is the richest source — it carries the
    parent's name AND a relative URL straight to the parent file — so the loader
    follows the URL (the parent commonly lives in a sibling
    subtree, unreachable by an up-tree walk). Returns
    ``(parent_name_without_suffix, url_or_None)`` or ``None`` when absent.
    """
    for item in root.findall(".//Item"):
        if item.get("Type") != "Parent":
            continue
        name = item.get("Name", "")
        if name.endswith(".lvclass"):
            return name[: -len(".lvclass")], item.get("URL")
    return None


def _parent_from_link_info(
    root: ET.Element,
) -> tuple[str, bool, list[str] | None, int | None] | None:
    """Decode the authoritative parent class from
    ``NI.LVClass.ParentClassLinkInfo``.

    Every non-root ``.lvclass`` carries this property; its text is
    LabVIEW-base64 (see ``_lv_base64_decode``) wrapping a binary record
    that contains the parent's ``<Name>.lvclass`` followed by a ``PTH0``
    path marker and the path components leading to that parent file. Two
    shapes are seen in the corpus:

    * **in-repo**: a path RELATIVE to the child class's own directory tree
      (e.g. ``TestRunner\\TestRunner.lvclass``).
    * **vi.lib**: a path containing the literal ``<vilib>`` marker (e.g.
      ``<vilib>\\addons\\_JKI Toolkits\\VI Tester\\TextTestRunner.llb\\
      TextTestRunner.lvclass``).

    Root classes (no parent) carry no ``ParentClassLinkInfo`` property at
    all -- confirmed against all 32 classes in the JKI-VI-Tester corpus
    (every non-root class has the property, every root class lacks it).

    Args:
        root: The parsed ``.lvclass`` XML root element.

    Returns:
        ``(parent_class_name, is_vilib, path_tokens)`` where
        ``parent_class_name`` has no ``.lvclass`` suffix (matching
        ``LVClass.parent_class``'s existing bare-name contract) and
        ``path_tokens`` is the ``PTH0`` record's own decoded path
        components (issue #84 -- e.g. ``["<vilib>", "ActorFramework",
        "Actor", "Actor.lvclass"]``, via ``metadata._decode_pth0_components``
        -- the SAME decoder ``parser.vi._walk_path`` uses, never a new one),
        or ``None`` when the record carries no ``PTH0`` marker (rare; the
        name is still returned via the printable-run scan below). Returns
        ``None`` (the whole tuple) only when the property itself is absent
        (this class is a root).
    """
    raw: str | None = None
    for prop in root.findall("Property"):
        if prop.get("Name") == "NI.LVClass.ParentClassLinkInfo":
            raw = "".join(prop.itertext())
            break
    if not raw or not raw.strip():
        return None

    decoded = _lv_base64_decode(raw)
    printable = [
        m.group().decode("ascii", "replace")
        for m in _PRINTABLE_RUN_RE.finditer(decoded)
    ]
    is_vilib = any("<vilib>" in run for run in printable)

    # The PTH0 record's own path components -- the parent's RECORDED path,
    # dropped entirely by the printable-run scan below (which only ever
    # extracts the trailing ``<Name>.lvclass`` token). Decoded straight from
    # the raw bytes (not the ASCII-replaced printable runs, which would
    # corrupt the record's binary length/count fields) via the same
    # ``_decode_pth0_components`` a Path CONSTANT already uses.
    path_tokens: list[str] | None = None
    path_type: int | None = None
    pth0_idx = decoded.find(b"PTH0")
    if pth0_idx != -1:
        parts, _ = _decode_pth0_components(decoded, pth0_idx, len(decoded))
        path_tokens = parts or None
        # The PTH0 header: tag, total length, path type, component count.
        path_type = int.from_bytes(decoded[pth0_idx + 8 : pth0_idx + 10], "big")

    for run in printable:
        match = _LVCLASS_TOKEN_RE.search(run)
        token = match.group(1) if match else (run if run.endswith(".lvclass") else None)
        if token:
            return (token[: -len(".lvclass")], is_vilib, path_tokens, path_type)

    return None


def _build_ancestor_chain(
    lvclass_path: Path,
    parent_class: str | None,
    parent_url: str | None = None,
    parent_link_path: list[str] | None = None,
    parent_link_path_type: int | None = None,
) -> list[str]:
    """The FULL ancestor chain, nearest-first, by following each class's own
    recorded parent path up from ``lvclass_path``: its ``Parent`` Item URL
    (relative to the class file, which LabVIEW treats as a directory), else the
    path its ``ParentClassLinkInfo`` record carries (``resolve_against`` the
    class file; a ``<vilib>`` path has no folder here). The chain stops at the
    bare name of the first ancestor whose recorded path holds no file — the
    path is authoritative, so a missing file just means the ancestor isn't
    vendored here.

    Deliberately does NOT decode ``NI.LVClass.Geneology`` (an opaque base64
    type-descriptor that also leaks sibling classes).
    """
    ancestors: list[str] = []
    seen = {lvclass_path.stem}
    current_path = lvclass_path
    current_parent = parent_class
    current_url = parent_url
    current_link = parent_link_path
    current_link_type = parent_link_path_type
    while (
        current_parent
        and current_parent != ROOT_CLASS
        and current_parent not in seen
    ):
        ancestors.append(current_parent)
        seen.add(current_parent)
        if current_url:
            parent_file: Path | None = (current_path / current_url).resolve()
        elif current_link:
            ref = ParsedDependencyRef(
                name=current_parent + ".lvclass",
                path_tokens=current_link,
                path_type=current_link_type,
            )
            parent_file = ref.absolute_path() or ref.resolve_against(current_path)
        else:
            parent_file = None
        if parent_file is None or not parent_file.exists():
            break
        try:
            parent_root = ET.parse(parent_file).getroot()
        except ET.ParseError:
            break
        item = _parent_from_item(parent_root)
        link = _parent_from_link_info(parent_root)
        if item is not None:
            current_parent, current_url = item
        else:
            current_parent = link[0] if link is not None else None
            current_url = None
        current_link = link[2] if link is not None else None
        current_link_type = link[3] if link is not None else None
        current_path = parent_file
    return ancestors


_LVLIB_LOADABLE_TYPES = frozenset({"VI", "LVClass", "Library"})


def _collect_lvlib_members(items: list[ET.Element]) -> list[LVLibraryMember]:
    """Flatten ``<Item>`` elements into loadable ``LVLibraryMember``s.

    A real ``.lvlib`` nests members inside ``Type="Folder"`` containers used
    purely for scope grouping (Public/Private/Protected/custom folders) — a
    member's ``URL`` is already the full relative path from the ``.lvlib``,
    independent of that folder nesting, so folders themselves are never
    emitted as members, only recursed into. Other non-loadable item types
    (``Document``, ``Friended Library``, ``Friends List``) are skipped.
    Depth-first / document order, so the result is deterministic.
    """
    members: list[LVLibraryMember] = []
    for item in items:
        item_type = item.get("Type", "")
        if item_type == "Folder":
            members.extend(_collect_lvlib_members(item.findall("Item")))
            continue
        if item_type not in _LVLIB_LOADABLE_TYPES:
            continue
        members.append(
            LVLibraryMember(
                name=item.get("Name", ""),
                member_type=item_type,
                url=item.get("URL", ""),
            )
        )
    return members


def parse_lvlib(lvlib_path: Path | str) -> LVLibrary:
    """Parse a .lvlib file to extract library structure.

    Args:
        lvlib_path: Path to the .lvlib file

    Returns:
        LVLibrary with all member VIs and nested items
    """
    lvlib_path = Path(lvlib_path)
    tree = ET.parse(lvlib_path)
    root = tree.getroot()

    lib_name = lvlib_path.stem
    version = None

    # Get version from properties
    for prop in root.findall("Property"):
        if prop.get("Name") == "NI.Lib.Version":
            version = prop.text

    # Parse items — recursing into Type="Folder" containers so members
    # nested under Public/Private/etc. are recovered too (see
    # _collect_lvlib_members).
    members = _collect_lvlib_members(root.findall("Item"))

    return LVLibrary(
        name=lib_name,
        path=lvlib_path,
        version=version,
        members=members,
        tags=read_property_tags(root),
    )


def member_url_base(container: Path, lv_version: str | None) -> Path:
    """The folder a ``.lvlib`` or ``.lvclass`` saved by LabVIEW ``lv_version``
    (its ``LVVersion``, e.g. ``8208000`` for 8.2, ``13008000`` for 2013) writes
    its member URLs relative to: the container FILE treated as a folder for
    LabVIEW 2010 and later, the container's folder for a LabVIEW 8.x save
    (``docs/_internal/design/labview-binary-format.md``, member URLs). An
    unreadable version is read as 2010 or later, as every corpus container
    but the 8.2 ones is."""
    major = int(lv_version) // 1_000_000 if lv_version and lv_version.isdigit() else 0
    return container.parent if 0 < major < 10 else container


def member_url_paths(container: Path, url: str) -> tuple[Path, Path]:
    """The two paths a ``.lvlib`` or ``.lvclass`` member's recorded URL can
    name, the member's recorded path first. LabVIEW 2010 and later write the
    URL relative to the container FILE treated as a folder (``../X.vi`` is X.vi
    beside it — every library and class in the sample corpus saved by LabVIEW
    2010 to 2021); a LabVIEW 8.x save writes it relative to the container's
    folder (``X.vi``). A URL that does not climb out of the container would
    name a file inside it, which no member is, so it is read the 8.x way
    first."""
    in_file = (container / url).resolve()
    in_folder = (container.parent / url).resolve()
    climbs = url.replace("\\", "/").startswith("../")
    return (in_file, in_folder) if climbs else (in_folder, in_file)


def member_file(container: Path, url: str) -> tuple[Path, Path | None]:
    """The path a library or class records for a member and the member's file
    (None when absent) at the first path its URL can name (``member_url_paths``,
    each through ``locate_recorded``)."""
    recorded, alternate = member_url_paths(container, url)
    for candidate in dict.fromkeys((recorded, alternate)):
        found = locate_recorded(candidate, candidate.name)
        if found is not None:
            return recorded, found
    return recorded, None


def library_member_files(
    lvlib_path: Path, _seen: set[Path] | None = None
) -> Iterator[tuple[LVLibraryMember, Path]]:
    """The members of a ``.lvlib`` whose file is present, each with its path
    (``member_file``), descending into nested
    ``Library`` members. A member with no recorded URL or no file is skipped."""
    seen = _seen if _seen is not None else set()
    lvlib_path = lvlib_path.resolve()
    if lvlib_path in seen:
        return
    seen.add(lvlib_path)
    for member in parse_lvlib(lvlib_path).members:
        if not member.url:
            continue
        _, found = member_file(lvlib_path, member.url)
        if found is None:
            continue
        yield member, found
        if member.member_type == "Library":
            yield from library_member_files(found, seen)


def parse_lvproj(lvproj_path: Path | str) -> LVProject:
    """Parse a .lvproj file to extract project structure.

    Args:
        lvproj_path: Path to the .lvproj file

    Returns:
        LVProject with all items (VIs, classes, libraries) included in the project
    """
    lvproj_path = Path(lvproj_path)
    tree = ET.parse(lvproj_path)
    root = tree.getroot()

    proj_name = lvproj_path.stem
    lv_version = root.get("LVVersion")

    def parse_item(item_elem: ET.Element) -> LVProjectItem:
        """Recursively parse an Item element."""
        name = item_elem.get("Name", "")
        item_type = item_elem.get("Type", "")
        url = item_elem.get("URL")

        children = []
        for child in item_elem.findall("Item"):
            children.append(parse_item(child))

        return LVProjectItem(
            name=name,
            item_type=item_type,
            url=url,
            children=children,
        )

    items = []
    for item in root.findall("Item"):
        items.append(parse_item(item))

    return LVProject(
        name=proj_name,
        path=lvproj_path,
        lv_version=lv_version,
        items=items,
    )


# LabVIEW writes a file that sits on another drive, or outside the project
# folder, as an absolute URL: a leading slash then the drive (``/C:/Users/x.vi``).
_LVPROJ_DRIVE_URL = re.compile(r"^/([A-Za-z]):(/.*)?$")


# ``LVVersion`` values: 10.0 and later write item URLs relative to the project
# file, 8.2 and earlier relative to the project folder; between is unmeasured.
_LVPROJ_FILE_BASE_FROM = 10_000_000
_LVPROJ_FOLDER_BASE_UNTIL = 8_500_000


def resolve_item_url(
    project_path: Path,
    url: str,
    lv_version: str | None = None,
    *,
    windows: bool = sys.platform == "win32",
) -> Path:
    """The file a ``.lvproj`` item's ``URL`` names.

    LabVIEW 10.0 and later write a relative URL relative to the project FILE
    treated as a folder (``../X/y.vi`` is ``<project folder>/X/y.vi``); LabVIEW
    8.2 and earlier write it relative to the project folder; an unreadable
    ``LVVersion`` is read as 10.0 or later (``member_url_base``). The versions
    between (8.5 to 9.0) are not measured: both readings are tried, the file
    reading first, and the one whose file exists is taken (the file reading
    when neither exists). An absolute drive URL (``/C:/Users/x.vi``) names
    ``C:/Users/x.vi`` on Windows; joining it onto the project folder instead
    would build ``C:/C:/Users/x.vi``. Off Windows a drive path cannot exist, so
    it stays a rooted path that simply is not found.
    """
    match = _LVPROJ_DRIVE_URL.match(url)
    if match is not None and windows:
        return Path(f"{match.group(1)}:{match.group(2) or '/'}")
    in_file = Path(os.path.normpath(project_path / url))
    in_folder = Path(os.path.normpath(project_path.parent / url))
    version = int(lv_version) if lv_version and lv_version.isdigit() else None
    if version is None or version >= _LVPROJ_FILE_BASE_FROM:
        return in_file
    if version < _LVPROJ_FOLDER_BASE_UNTIL:
        return in_folder
    return in_folder if not in_file.exists() and in_folder.exists() else in_file


def project_item_path(project: LVProject, url: str) -> Path:
    """The file a ``project`` item's ``URL`` names, read by the project's
    LabVIEW version (``resolve_item_url``)."""
    return resolve_item_url(project.path, url, project.lv_version)


def get_project_vis(project: LVProject) -> list[tuple[str, Path]]:
    """Extract all VI paths from a parsed project.

    Args:
        project: Parsed LVProject

    Returns:
        List of (vi_name, absolute_path) tuples for all VIs in the project
    """
    vis: list[tuple[str, Path]] = []

    def collect_vis(items: list[LVProjectItem]) -> None:
        for item in items:
            if item.item_type == "VI" and item.url:
                vi_path = project_item_path(project, item.url)
                vis.append((item.name, vi_path))
            # Recurse into children (folders, classes with nested VIs, etc.)
            collect_vis(item.children)

    collect_vis(project.items)
    return vis


def get_project_classes(project: LVProject) -> list[tuple[str, Path]]:
    """Extract all lvclass paths from a parsed project.

    Args:
        project: Parsed LVProject

    Returns:
        List of (class_name, absolute_path) tuples for all classes in the project
    """
    classes: list[tuple[str, Path]] = []

    def collect_classes(items: list[LVProjectItem]) -> None:
        for item in items:
            if item.item_type == "LVClass" and item.url:
                class_path = project_item_path(project, item.url)
                classes.append((item.name, class_path))
            collect_classes(item.children)

    collect_classes(project.items)
    return classes


def get_project_libraries(project: LVProject) -> list[tuple[str, Path]]:
    """Extract all lvlib paths from a parsed project.

    Args:
        project: Parsed LVProject

    Returns:
        List of (lib_name, absolute_path) tuples for all libraries in the project
    """
    libs: list[tuple[str, Path]] = []

    def collect_libs(items: list[LVProjectItem]) -> None:
        for item in items:
            if item.item_type == "Library" and item.url:
                lib_path = project_item_path(project, item.url)
                libs.append((item.name, lib_path))
            collect_libs(item.children)

    collect_libs(project.items)
    return libs


# A loadable member's file kind, keyed by its URL extension. LabVIEW tags a
# control member ``Type="VI"`` in the .lvproj XML even though it is a ``.ctl``,
# so the extension — not the XML ``Type`` — is the faithful member kind (this is
# why ``get_project_vis`` overcounts VIs vs. the project's real ``.vi`` list).
_LVPROJ_MEMBER_KINDS = {
    **{ext.lstrip("."): "VI" for ext in VI_EXTENSIONS},
    "ctl": "Control",
    "lvclass": "LVClass",
    "lvlib": "Library",
}

# Organizational containers under a target: descend to reach members, but the
# container itself is never a member. (``Build`` — Build Specifications — is
# skipped entirely: it holds build OUTPUTS like EXEs, not source members.)
_LVPROJ_SKIP_AS_MEMBER = frozenset({"My Computer", "Folder", "Dependencies"})


def get_project_members(project: LVProject) -> list[LVProjectMember]:
    """Every loadable member (VI/Control/class/library) a ``.lvproj`` declares,
    carrying its target + dependency context (see :class:`LVProjectMember`).

    Walks the item tree once, tracking the nearest target ancestor and whether
    any ancestor is the ``Dependencies`` group, so each member records ``target``
    and ``is_dependency`` — the semantic split between the project's OWN content
    and auto-collected transitive refs. ``Build`` subtrees are skipped whole;
    ``Folder``/``Dependencies``/target containers are descended into but never
    emitted as members. Member KIND is the URL extension, not the XML ``Type``
    (see ``_LVPROJ_MEMBER_KINDS``), so a ``.ctl`` tagged ``Type="VI"`` is a
    ``Control``, and the ``VI`` count matches the project's real ``.vi`` list.

    Unlike ``get_project_vis``/``get_project_classes``/``get_project_libraries``
    (which flatten every subtree, Dependencies included, and drop the URL), this
    preserves the URL and the tree context the membership fact needs.
    """
    members: list[LVProjectMember] = []

    def walk(items: list[LVProjectItem], target: str, in_deps: bool) -> None:
        for item in items:
            if item.item_type == "Build":
                continue
            is_dep = in_deps or item.item_type == "Dependencies"
            if item.url and item.item_type not in _LVPROJ_SKIP_AS_MEMBER:
                ext = item.url.rsplit(".", 1)[-1].lower() if "." in item.url else ""
                kind = _LVPROJ_MEMBER_KINDS.get(ext)
                if kind is not None:
                    members.append(
                        LVProjectMember(
                            member_type=kind,
                            name=item.name,
                            url=item.url,
                            path=project_item_path(project, item.url),
                            target=target,
                            is_dependency=is_dep,
                        )
                    )
            walk(item.children, target, is_dep)

    # A .lvproj's top-level <Item>s are its targets; members live beneath one.
    for top in project.items:
        walk(top.children, top.name, top.item_type == "Dependencies")

    return members


def _library_entry(lib: LVLibrary, rel_path: str) -> dict[str, Any]:
    """The structure-dict shape for one library (shared by directory scan and
    .lvproj discovery so both project sources project identically)."""
    return {
        "name": lib.name,
        "path": rel_path,
        "version": lib.version,
        "members": [
            {"name": m.name, "type": m.member_type, "url": m.url} for m in lib.members
        ],
    }


def _class_entry(cls: LVClass, rel_path: str) -> dict[str, Any]:
    """The structure-dict shape for one class (shared by directory scan and
    .lvproj discovery)."""
    return {
        "name": cls.name,
        "path": rel_path,
        "parent_class": cls.parent_class,
        "private_data": cls.private_data_ctl,
        "methods": [
            {
                "name": m.name,
                "scope": m.scope,
                "is_static": m.is_static,
                "vi_path": m.vi_path,
            }
            for m in cls.methods
        ],
    }


def _rel_str(path: Path, root: Path) -> str:
    """`path` relative to `root` with forward slashes, as every view writes a
    path, or the bare name if `path` is not under `root` (a .lvproj may
    reference files above/outside its own dir)."""
    try:
        return path.relative_to(root).as_posix()
    except ValueError:
        return path.name


def _in_path_order(structure: dict[str, list[Any]]) -> dict[str, list[Any]]:
    """``structure`` with its libraries, classes and standalone VIs sorted by
    their shown path, so the order never depends on the filesystem."""
    structure["libraries"].sort(key=lambda entry: entry["path"])
    structure["classes"].sort(key=lambda entry: entry["path"])
    structure["standalone_vis"].sort()
    return structure


def discover_project_structure(
    root_path: Path | str, roots: LibraryRoots
) -> dict[str, Any]:
    """Discover LabVIEW project structure from a directory.

    Scans for .lvlib, .lvclass, and .vi files to build a complete
    picture of the project structure.

    Args:
        root_path: Root directory to scan

    Returns:
        Dict with libraries, classes, and standalone VIs
    """
    root_path = Path(root_path)

    structure: dict[str, list[Any]] = {
        "libraries": [],
        "classes": [],
        "standalone_vis": [],
    }

    # Find all libraries
    for lvlib_path in root_path.rglob("*.lvlib"):
        lib = parse_lvlib(lvlib_path)
        structure["libraries"].append(
            _library_entry(lib, lvlib_path.relative_to(root_path).as_posix())
        )

    # Find all classes
    for lvclass_path in root_path.rglob("*.lvclass"):
        cls = parse_lvclass(lvclass_path, roots)
        structure["classes"].append(
            _class_entry(cls, lvclass_path.relative_to(root_path).as_posix())
        )

    # Find standalone VIs (not in class directories)
    class_dirs = {Path(cls["path"]).parent for cls in structure["classes"]}

    for vi_path in rglob_vi_files(root_path):
        rel_path = vi_path.relative_to(root_path)
        # Check if VI is standalone (not in a class or referenced by library)
        if rel_path.parent not in class_dirs:
            structure["standalone_vis"].append(rel_path.as_posix())

    return _in_path_order(structure)


def discover_structure_from_lvproj(
    lvproj_path: Path | str, roots: LibraryRoots
) -> dict[str, Any]:
    """Discover project structure from a .lvproj's EXPLICIT member list.

    Same output shape as ``discover_project_structure`` (so ``--json`` /
    ``--plan`` / the summary render identically), but membership comes from
    what the project file actually declares rather than a directory scan —
    files on disk that the project doesn't include are correctly excluded,
    and referenced members are resolved via their URLs.

    A library's classes and nested libraries belong to the project. Each path is
    shown relative to the project's folder; a file above that folder (a ``..``
    member) is shown by its bare file name.
    """
    project = parse_lvproj(lvproj_path)
    proj_dir = project.path.parent

    structure: dict[str, list[Any]] = {
        "libraries": [],
        "classes": [],
        "standalone_vis": [],
    }

    # Members referenced via LabVIEW alias URLs (/<vilib>/…, /<userlib>/…)
    # are external dependencies, not project source, and don't resolve to a
    # file on disk. The directory scan can only see on-disk source under the
    # root; mirror that here by skipping members whose file is absent.
    # A library's classes and nested libraries belong to the project, listed or
    # not by the project file itself.
    libraries: dict[Path, Path] = {}
    classes: dict[Path, Path] = {}
    for _name, class_path in get_project_classes(project):
        if class_path.exists():
            classes.setdefault(class_path.resolve(), class_path)
    for _name, lib_path in get_project_libraries(project):
        if not lib_path.exists():
            continue
        libraries.setdefault(lib_path.resolve(), lib_path)
        for member, member_path in library_member_files(lib_path):
            if member.member_type == "Library":
                libraries.setdefault(member_path.resolve(), member_path)
            elif member.member_type == "LVClass":
                classes.setdefault(member_path.resolve(), member_path)

    # A library's members are resolved paths, so every entry is shown relative
    # to the resolved project folder.
    resolved_dir = proj_dir.resolve()
    for resolved, lib_path in libraries.items():
        lib = parse_lvlib(lib_path)
        structure["libraries"].append(
            _library_entry(lib, _rel_str(resolved, resolved_dir))
        )

    for resolved, class_path in classes.items():
        cls = parse_lvclass(class_path, roots)
        structure["classes"].append(_class_entry(cls, _rel_str(resolved, resolved_dir)))

    # Standalone = project VIs that don't live under a class directory (class
    # method VIs are already accounted for above), mirroring the directory scan.
    class_dirs = {Path(cls["path"]).parent for cls in structure["classes"]}
    for _name, vi_path in get_project_vis(project):
        if not vi_path.exists():
            continue
        rel_path = _rel_str(vi_path, proj_dir)
        if Path(rel_path).parent not in class_dirs:
            structure["standalone_vis"].append(rel_path)

    return _in_path_order(structure)


def _structure_path(owner_path: str, member_url: str) -> str:
    """A member's path relative to the project root, normalized: ``member_url``
    is relative to the folder of the library/class file at ``owner_path``."""
    owner_dir = posixpath.dirname(owner_path.replace("\\", "/"))
    return posixpath.normpath(posixpath.join(owner_dir, member_url.replace("\\", "/")))


def structure_vi_paths(structure: dict[str, Any]) -> list[str]:
    """Every distinct VI a discovered structure holds: standalone VIs, library
    member VIs and class method VIs, sorted. Library and class VIs count even
    when the project declares only the library or class file."""
    paths = {
        posixpath.normpath(str(p).replace("\\", "/"))
        for p in structure["standalone_vis"]
    }
    for lib in structure["libraries"]:
        for m in lib["members"]:
            if m["type"] == "VI":
                paths.add(_structure_path(lib["path"], m["url"]))
    for cls in structure["classes"]:
        for method in cls["methods"]:
            paths.add(_structure_path(cls["path"], method["vi_path"]))
    return sorted(paths)


def generate_python_structure_plan(structure: dict[str, Any]) -> str:
    """Generate a plan for Python module/package structure.

    Args:
        structure: Project structure from discover_project_structure()

    Returns:
        Human-readable plan for Python structure mapping
    """
    lines = ["# Python Structure Plan", ""]

    # Plan for libraries -> Python modules
    if structure["libraries"]:
        lines.append("## Libraries -> Python Modules")
        for lib in structure["libraries"]:
            module_name = _to_python_identifier(lib["name"])
            lines.append(f"\n### {lib['name']} -> {module_name}.py")
            lines.append(f"Path: {lib['path']}")
            if lib["members"]:
                lines.append("Functions:")
                for member in lib["members"]:
                    if member["type"] == "VI":
                        name = strip_vi_extension(member["name"])
                        func_name = _to_python_identifier(name)
                        lines.append(f"  - {func_name}()")
        lines.append("")

    # Plan for classes -> Python classes
    if structure["classes"]:
        lines.append("## Classes -> Python Classes")
        for cls in structure["classes"]:
            class_name = _to_python_class_name(cls["name"])
            parent = cls.get("parent_class")
            parent_str = f"({_to_python_class_name(parent)})" if parent else ""

            lines.append(f"\n### {cls['name']} -> class {class_name}{parent_str}:")
            lines.append(f"Path: {cls['path']}")

            if cls["private_data"]:
                lines.append(f"Instance data: {cls['private_data']}")

            if cls["methods"]:
                lines.append("Methods:")
                for method in cls["methods"]:
                    decorator = "@staticmethod " if method["is_static"] else ""
                    scope = method["scope"]
                    # Python's OWN convention: a single leading underscore is
                    # the weak "internal use" marker (protected-ish, still
                    # importable); a DOUBLE leading underscore triggers real
                    # name-mangling inside the class (private). The previous
                    # mapping had these swapped, making "protected" (`__`)
                    # read as MORE private than "private" (`_`) — backwards.
                    # LabVIEW's "community"/"package" scope (SCOPE_MAP's
                    # value 4, see its own comment above) has no Python
                    # equivalent, so it gets its own explicit marker instead
                    # of silently falling into the public (no-prefix) case.
                    if scope == "private":
                        visibility = "__"
                    elif scope == "protected":
                        visibility = "_"
                    elif scope == "community":
                        visibility = "pkg_"
                    else:
                        visibility = ""
                    method_name = visibility + _to_python_identifier(method["name"])
                    lines.append(f"  - {decorator}{method_name}()")
        lines.append("")

    return "\n".join(lines)


def _to_python_identifier(name: str) -> str:
    """Convert a LabVIEW name to a valid Python identifier."""
    # Replace spaces and special chars with underscores
    result = name.lower()
    result = result.replace(" ", "_")
    result = result.replace("-", "_")
    result = result.replace(".", "_")
    result = result.replace("(", "")
    result = result.replace(")", "")
    # Remove leading numbers
    while result and result[0].isdigit():
        result = result[1:]
    # Ensure not empty
    if not result:
        result = "item"
    return result


def _to_python_class_name(name: str) -> str:
    """Convert a LabVIEW class name to Python PascalCase."""
    # Remove spaces and special chars, capitalize words
    words = name.replace("-", " ").replace("_", " ").replace(".", " ").split()
    return "".join(word.capitalize() for word in words)
