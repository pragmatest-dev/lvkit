"""Unified VI parsing - single entry point for all VI components.

Architecture:
- parse_vi() is the single entry point
- Returns ParsedVI containing all components
- Pure XML extraction, no external lookups
- Resolution/enrichment happens in lvkit.graph (InMemoryVIGraph)
"""

from __future__ import annotations

import logging
import math
import struct
import warnings
import xml.etree.ElementTree as ET
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

from lvkit.cache_paths import LibraryRoots
from lvkit.dotnet_types import DotNetType, DotNetTypeError
from lvkit.extractor import extract_vi_xml
from lvkit.lv_type_codes import (
    FLOAT_BYTE_WIDTHS,
    INTEGER_BYTE_WIDTHS,
    SIGNED_INTEGER_TYPE_NAMES,
    TD_FULL_TYPE,
    is_float_type_name,
    is_integer_type_name,
    plain_number_name,
)
from lvkit.measure_data import measure_data_value_type
from lvkit.models import (
    ClusterField,
    ComplexValue,
    EmptyArray,
    LVType,
    LVTypeKind,
    UndecodedPicture,
    UnreadPath,
    UnreadPrivateData,
    ValuesNotKept,
    VariantData,
    find_unwritable,
    keeps_default_bytes,
    leading_element,
    plain_structured,
    unique_names,
)
from lvkit.path_value import format_path
from lvkit.picture_records import PictureData, walk_picture
from lvkit.session_class import SessionClass
from lvkit.text_encoding import xml_text_encoding
from lvkit.timestamp_value import (
    TIMESTAMP_FLAVOR,
    timestamp_from_parts,
    timestamp_text,
)

from .conp_types import conp_sidecar_path, decode_conp_terminals
from .constants import (
    FP_TERMINAL_CLASS,
    MULTI_LABEL_CLASS,
    NODE_CLASS_ARRAY_INDEX,
    NODE_CLASS_COMMENT,
    NODE_CLASS_CPD_ARITH,
    NODE_CLASS_PROP_NODE,
    NODE_CLASS_SCANF,
    NODE_CLASS_SHIFT_REG,
    OPAQUE_NODE_CLASSES,
    OPERATION_NODE_CLASSES,
    STRUCTURE_NODE_CLASSES,
    TERMINAL_CLASS,
    TERMINAL_CONTAINER_CLASSES,
    TUNNEL_CLASS_CASE_SEL,
)
from .data_fill import (
    DefaultDataSpace,
    holds_type_default,
    read_default_data_space,
)
from .extended_float import format_extended
from .extfunc import NODE_CLASS_EXT_FUNC, extfunc_terminal_roles
from .extfunc_resolve import resolve_ext_func_calls
from .fixed_point import decode_fixed_point
from .flags import (
    is_hidden_terminal,
    is_indexing_disabled,
    is_indicator,
    is_inverted_terminal,
    is_method_row_input,
    is_output_terminal,
    mechanical_action,
    starting_enable_state,
    starts_hidden,
)
from .flat_type import descriptor_type, read_descriptors, read_var_size
from .fp_fonts import read_font_table
from .fp_frames import control_frames
from .fp_heap_type import (
    _direct_fields,
    _wrapped_control,
    fpdco_ddo,
    reconstruct_control_lvtype,
    ring_disabled_items,
    ring_item_values,
    typedef_default_matches,
    wrapped_control_uids,
)
from .fp_listbox import read_listbox
from .fp_parts import (
    combo_box_saved_item_count,
    parse_bounds,
    parse_fp_parts_list,
    parse_multi_label_buf,
)
from .fp_pictures import attach_panel_pictures
from .fp_starting_properties import (
    control_description,
    read_starting_properties,
    tip_strip,
)
from .fp_structure import read_panel_layout
from .front_panel import (
    _lvtype_to_parsed,
    extract_fp_terminals,
    parse_connector_pane,
    parse_connector_pane_labels,
    parse_connector_pane_types,
)
from .image_resources import resource_sections, resources_for_heap
from .key_bindings import attach_key_bindings
from .layout import (
    Layout,
    _cluster_field_geoms,
    _icon_for_heap,
    _part_shown,
    absolute_coordinates,
    build_layout_from_root,
    cluster_child_frame,
    stored_top_left,
)
from .link_table import (
    DotNetAssemblyLink,
    DotNetAssemblyRecordFailure,
    DotNetAssemblyRecordKind,
    DotNetAssemblyTable,
    DynamicDispatchLink,
    IUseLink,
    LinkTableError,
    LinkTableVersion,
    SharedVariableLink,
    SharedVariableTable,
    class_owned_name,
    decode_dotnet_assemblies,
    dotnet_assembly_from_name_parts,
    leading_library,
    qualified_link_name,
    read_dyn_links,
    read_iuse_links,
    read_shared_variable_links,
)
from .metadata import (
    _decode_pth0_components,
    name_records_by_path,
    parse_instance_files,
    parse_link_path_refs,
    parse_vi_metadata,
    parse_vipi_from_livi,
    parse_xml_link_path_refs,
    pth0_path_type,
)
from .models import (
    ParsedBlockDiagram,
    ParsedConnectorPane,
    ParsedConstant,
    ParsedDependencyRef,
    ParsedFPControl,
    ParsedFPFont,
    ParsedFPPart,
    ParsedFPTerminal,
    ParsedFrontPanel,
    ParsedNode,
    ParsedTerminalInfo,
    ParsedVI,
    ParsedVIMetadata,
    ParsedWire,
    SelectorTable,
    children_in_container_space,
)
from .node_types import (
    InvokeNode,
    PropertyNode,
    declared_property_type_desc,
    parse_node,
)
from .nodes import (
    extract_case_structures,
    extract_constants,
    extract_decompose_structures,
    extract_disable_structures,
    extract_event_structures,
    extract_flat_sequences,
    extract_free_labels,
    extract_loops,
    is_disable_structure,
    parse_selector_tables,
)
from .nodes.unhandled import extract_generic_nodes
from .property_class_types import resolve_property_class_types
from .refnum_tag_reader import read_refnum_tag
from .refnum_value import TAG_FLATTENED_REFNUM_TYPE, TAG_REFNUM_TYPES, handle_text
from .scanf_dcos import mark_paired_output
from .session_class import read_session_classes
from .signal_sources import declared_outputs, source_first
from .td_pool import saved_version_of
from .type_mapping import parse_type_map_rich
from .type_resolution import recorded_call_pane, resolve_type_rich, type_id_number
from .typedef_ties import tie_typedef_records
from .utils import (
    decode_xml_entities_to_bytes,
    extract_caption,
    extract_label,
    extract_label_strict,
    extract_unit_label,
    extract_xtunnel_name,
    heap_rect,
    numeric_xtunnel_id,
    safe_int,
    saved_window_bounds,
    strip_surrounding_quotes,
)
from .wire_description import wire_description
from .xml_trees import parsed_xml, xml_scope
from .xnode_links import (
    name_terminals_by_id,
    resolve_xnode_libraries,
    resolve_xnode_state_types,
)

# A single corrupt VI can export a front-panel heap that balloons past 1 GB (a
# bad LVVariant DataFill); parsing that into an ElementTree can OOM the host.
# The FP heap only feeds the OPTIONAL connector pane / front panel, so above
# this cap we skip it and degrade rather than crash. Real FP heaps are well
# under this.
_MAX_FP_HEAP_BYTES = 256 * 1024 * 1024

logger = logging.getLogger(__name__)


def _load_node_dco_maps() -> dict[str, dict[str, int]]:
    """Load DCO maps from primitives.json node_types terminals.

    Builds {node_class: {dco_ref_tag: terminal_index}} from terminals
    that have a dco_ref field. Same terminal structure as primitives.

    Returns: {node_class: {dco_ref_tag: terminal_index}}
    """
    from .._data import load_primitives

    data = load_primitives()
    result = {}
    for node_type, info in data.get("node_types", {}).items():
        dco_map = {}
        for t in info.get("terminals", []):
            ref = t.get("dco_ref")
            if ref:
                dco_map[ref] = t["index"]
        if dco_map:
            result[node_type] = dco_map
    return result


# Loaded once at import time
_NODE_DCO_MAP: dict[str, dict[str, int]] = _load_node_dco_maps()


@xml_scope()
def parse_vi(
    vi_path: Path | str | None = None,
    *,
    bd_xml: Path | str | None = None,
    fp_xml: Path | str | None = None,
    main_xml: Path | str | None = None,
    source_override: Path | str | None = None,
    layout: bool = False,
    roots: LibraryRoots | None = None,
) -> ParsedVI:
    """Parse a VI file into all components.

    This is the single entry point for VI parsing. Returns a ParsedVI
    containing metadata, block diagram, front panel, and connector pane.

    Args:
        vi_path: Path to .vi file (extracts XML automatically; needs ``roots``)
        bd_xml: Path to *_BDHb.xml (for direct XML parsing)
        fp_xml: Path to *_FPHb.xml (optional)
        main_xml: Path to main *.xml (optional)
        source_override: the VI's real source path, when the caller already
            knows it and ``bd_xml`` lives under a fixed cache name (e.g.
            ``vi_BDHb.xml``) that can't itself supply it. Pins the parsed VI's
            name/``source_path``/warnings to this path instead of deriving them
            from ``bd_xml``'s filename. Takes precedence over ``vi_path``.
        roots: the library folders of the run asking; they choose the VI's cache
            slot when ``vi_path`` is extracted. Required with ``vi_path``.
        layout: also decode block-diagram GEOMETRY (node/terminal/wire bounds)
            from the same parsed heap and attach it as ``ParsedVI.layout``. Off
            by default — codegen needs no positions. Rendering passes True so
            geometry comes from this one read instead of a second heap parse.

    Returns:
        ParsedVI with all components
    """
    # Extract XML from VI file if needed
    if vi_path is not None and bd_xml is None:
        if roots is None:
            raise ValueError("roots must be provided with vi_path")
        bd_xml, fp_xml, main_xml = extract_vi_xml(vi_path, roots=roots)

    if bd_xml is None:
        raise ValueError("Either vi_path or bd_xml must be provided")

    bd_xml = Path(bd_xml)

    # Guard: skip a pathologically-large front-panel heap so one corrupt VI
    # can't OOM the host (see _MAX_FP_HEAP_BYTES). Dropping fp_xml here makes the
    # block-diagram, front-panel, and connector-pane parses below all skip it.
    if fp_xml is not None:
        try:
            fp_size = Path(fp_xml).stat().st_size
        except OSError:
            fp_size = 0
        if fp_size > _MAX_FP_HEAP_BYTES:
            warnings.warn(
                f"{bd_xml.name}: front-panel heap is {fp_size // (1024 * 1024)} MB "
                f"(> {_MAX_FP_HEAP_BYTES // (1024 * 1024)} MB cap, likely a corrupt "
                "LVVariant DataFill) — skipping it; connector pane unavailable.",
                stacklevel=2,
            )
            fp_xml = None

    # Derive source .vi path. Prefer an explicit real source path — the caller
    # passes ``source_override`` (the graph loader / parallel pre-parse) or
    # ``vi_path`` — because the BD XML now lives in the managed cache under a
    # bounded FIXED name (``vi_BDHb.xml``; see ``extractor.extract_vi_xml``).
    # Deriving identity from that filename would mislabel every VI ``vi.vi`` (its
    # name, ``metadata.source_path``, and every warning), so the source path is
    # authoritative. ``source_override`` is NOT ``.exists()``-gated: the real .vi
    # need not sit beside the cached XML.
    if source_override is not None:
        source_path_str = str(Path(source_override).resolve())
    elif vi_path is not None:
        source_path_str = str(Path(vi_path).resolve())
    else:
        source_path = bd_xml.with_name(bd_xml.name.replace("_BDHb.xml", ".vi"))
        source_path_str = str(source_path) if source_path.exists() else None

    # Parse metadata from main XML
    metadata = _parse_metadata(main_xml, source_path_str)

    # Parse case-structure selector-value tables from the dataspace XML. These
    # carry the real per-frame selector labels, which the block-diagram heap
    # does not (see parse_selector_tables / _apply_selector_tables). The same read
    # gives the default data that constants and controls keep their values in.
    selector_tables, default_space = _parse_dataspace(main_xml)
    sessions = (
        read_session_classes(parsed_xml(main_xml))
        if main_xml is not None and Path(main_xml).exists()
        else {}
    )

    # Parse block diagram (+ optional geometry from the SAME parsed heap)
    block_diagram, bd_layout = _parse_block_diagram(
        bd_xml,
        fp_xml,
        metadata.type_map,
        selector_tables,
        want_layout=layout,
        main_xml=main_xml,
        table_index_shift=default_space.index_shift or 0,
        default_space=default_space,
        sessions=sessions,
    )

    # Parse front panel
    unresolved_uids: set[str] = set()
    fonts = (
        read_font_table(parsed_xml(main_xml))
        if main_xml is not None and Path(main_xml).exists()
        else ()
    )
    main_path = Path(main_xml) if main_xml is not None else None
    file_metadata = None
    if main_path is not None and main_path.exists():
        file_metadata = parse_vi_metadata(main_path)
    lv_version = file_metadata.get("lv_version") if file_metadata else None
    front_panel = _parse_front_panel(
        fp_xml,
        block_diagram,
        metadata.type_map,
        unresolved_uids=unresolved_uids,
        default_space=default_space,
        fonts=fonts,
        container_local=children_in_container_space(lv_version),
        sessions=sessions,
    )

    # Parse connector pane
    connector_pane = None
    if fp_xml:
        fp_xml_path = Path(fp_xml)
        if fp_xml_path.exists():
            connector_pane = parse_connector_pane(fp_xml_path)

    # A control whose own FP-heap label didn't resolve gets one more chance:
    # the VCTP flat type table (in the main XML) records a Label
    # independently of the FP heap, and sometimes survives when the FP
    # copy doesn't -- see _recover_or_warn_unresolved_labels. Only settles
    # on the control_<uid> placeholder (with a warning) once that also
    # comes up empty.
    if unresolved_uids:
        front_panel.unlabeled_controls = _recover_unresolved_labels(
            front_panel,
            connector_pane,
            main_xml,
            unresolved_uids,
        )

    # Both read the main XML this scope already holds.
    wiring_rules: dict[int, int] = {}
    if main_path is not None and main_path.exists() and file_metadata is not None:
        front_panel.lv_version = lv_version
        file_metadata.setdefault("window", {})["window_bounds"] = (
            front_panel.window_bounds
        )
        if connector_pane:
            wiring_rules = parse_connector_pane_types(main_path, connector_pane)
    return ParsedVI(
        metadata=metadata,
        block_diagram=block_diagram,
        front_panel=front_panel,
        connector_pane=connector_pane,
        layout=bd_layout,
        wiring_rules=wiring_rules,
        file_metadata=file_metadata,
    )


def _parse_metadata(
    main_xml_path: Path | str | None,
    source_path: str | None,
) -> ParsedVIMetadata:
    """Parse VI metadata from main XML."""
    if main_xml_path is None:
        return ParsedVIMetadata(source_path=source_path)

    main_xml = Path(main_xml_path)
    if not main_xml.exists():
        return ParsedVIMetadata(source_path=source_path)

    main_root = parsed_xml(main_xml)

    # Extract qualified name from LVIN or LVSR
    qualified_name: str | None = None
    lvin = main_root.find(".//LIvi/Section/LVIN")
    if lvin is not None:
        qualified_name = lvin.get("Unk1")
    if not qualified_name:
        lvsr = main_root.find(".//LVSR/Section")
        if lvsr is not None:
            qualified_name = lvsr.get("Name")

    # The VI's OWN ownership chain (``<LIBN>`` "Library Names") — the owning
    # .lvlib/.lvclass, outermost first. Self-described in the VI's binary, so a
    # class member .vi carries it even in isolation. A loaded VI's qualified
    # name is this chain plus its file name (``file_qualified_name``), in every
    # view and every lookup; the name the VI stores for itself above is not.
    owning_libraries = [
        e.text for e in main_root.findall(".//LIBN/Section/Library") if e.text
    ]

    # Extract SubVI info. A VI whose main XML carries no decoded BDHP/IUVI
    # elements (pylabview could not decode its LIbd section) keeps its
    # block-diagram link table only as the raw ``_LIbd.bin`` sidecar -- read
    # that instead.
    libd_links: list[IUseLink] = []
    dyn_links: list[DynamicDispatchLink] = []
    shared_variable_table = SharedVariableTable(links=[], failures=[])
    libd_bin = main_xml.with_name(main_xml.stem + "_LIbd.bin")
    link_version = LinkTableVersion.of_vi(main_root)
    dotnet_table = _read_dotnet_assemblies(main_root, main_xml)
    if libd_bin.exists() and link_version is not None:
        if main_root.find(".//LIbd//BDHP/IUVI") is None:
            libd_links = read_iuse_links(libd_bin, link_version)
        if main_root.find(".//LIbd//BDHP/DyOM") is None:
            dyn_links = read_dyn_links(libd_bin, link_version)
        # pylabview has no decoder for the Shared Variable records, so they are
        # only ever in the sidecar.
        shared_variable_table = read_shared_variable_links(libd_bin, link_version)
    (
        subvi_qualified_names,
        iuse_refs,
        dependency_refs,
    ) = _extract_subvi_info(
        main_root,
        qualified_name,
        libd_links,
        shared_variable_table.links,
        dyn_links,
    )
    iuse_to_qualified_name = {
        uid: ref.qualified_name for uid, ref in iuse_refs.items() if ref.qualified_name
    }

    # Recover the FULL subVI callee list from the VI-level _LIvi.bin link table.
    # It records EVERY callee -- including the dynamic-dispatch (dynIUse) methods
    # that leave no IUVI in _LIbd.bin -- each with its owner chain and the path of
    # the class that owns it; they are dependencies like the block-diagram ones.
    livi_bin = main_xml.with_name(main_xml.stem + "_LIvi.bin")
    if livi_bin.exists():
        recorded = {(r.qualified_name, tuple(r.path_tokens)) for r in dependency_refs}
        for vipi_ref in parse_vipi_from_livi(livi_bin):
            key = (vipi_ref.qualified_name, tuple(vipi_ref.path_tokens))
            if key not in recorded:
                recorded.add(key)
                dependency_refs.append(vipi_ref)

    # Recover a recorded PATH for EVERY referenced file (classes + typedefs + VIs)
    # from LabVIEW's link tables (the decoded LIvi/LIbd/LIfp records and the
    # _LIvi/_LIbd/_LIfp PTH0 records pylabview left raw), each with its record
    # kind: the loader takes the VI's class and typedef dependencies from these
    # records, by path, identically on web and desktop.
    link_path_refs: list[ParsedDependencyRef] = []
    # One ref per record kind and name the records give a recorded path: two
    # records of one file can name it differently (one omitting the caller's
    # own owner).
    seen_refs: set[tuple[str | None, ...]] = set()
    recorded_refs = parse_xml_link_path_refs(main_root, owning_libraries)
    for suffix in ("_LIvi.bin", "_LIbd.bin", "_LIfp.bin"):
        link_bin = main_xml.with_name(main_xml.stem + suffix)
        if link_bin.exists():
            recorded_refs.extend(
                parse_link_path_refs(link_bin, owning_libraries, link_version)
            )
    for ref in name_records_by_path(recorded_refs):
        key = (ref.record, ref.qualified_name, ref.name, *ref.path_tokens)
        if key not in seen_refs:
            seen_refs.add(key)
            link_path_refs.append(ref)

    # Parse type map
    type_map = parse_type_map_rich(main_xml)
    link_path_refs = tie_typedef_records(
        link_path_refs, main_xml, getattr(type_map, "flat_ids", {})
    )

    return ParsedVIMetadata(
        qualified_name=qualified_name,
        owning_libraries=owning_libraries,
        source_path=source_path,
        type_map=type_map or {},
        subvi_qualified_names=subvi_qualified_names,
        iuse_to_qualified_name=iuse_to_qualified_name,
        iuse_refs=iuse_refs,
        self_call_uids=_extract_self_call_uids(main_root, libd_links),
        dyn_refs=_extract_dyn_refs(
            main_root, leading_library(qualified_name), dyn_links
        ),
        poly_refs=_extract_poly_refs(main_root, leading_library(qualified_name)),
        shared_variable_links={
            str(uid): link
            for link in shared_variable_table.links
            for uid in link.node_uids
        },
        shared_variable_failures=shared_variable_table.failures,
        dotnet_assemblies=sorted({link.assembly for link in dotnet_table.links}),
        dotnet_assembly_failures=dotnet_table.failures,
        dependency_refs=dependency_refs,
        link_path_refs=link_path_refs,
        instance_files=parse_instance_files(main_root),
    )


def _parse_dataspace(
    main_xml_path: Path | str | None,
) -> tuple[list[SelectorTable], DefaultDataSpace]:
    """Parse case selector-value tables and the default data space from the main
    dataspace XML. The space's TM80 ``index_shift`` converts an object's
    ``tdOffset`` (a TM80 client index) to its absolute DataFill TypeID (see
    _apply_selector_tables)."""
    if main_xml_path is None:
        return [], DefaultDataSpace(unsaved_is_type_default=False)
    main_xml = Path(main_xml_path)
    if not main_xml.exists():
        return [], DefaultDataSpace(unsaved_is_type_default=False)
    root = parsed_xml(main_xml)
    return parse_selector_tables(root), read_default_data_space(root)


def _parse_block_diagram(
    bd_xml: Path,
    fp_xml: Path | str | None,
    type_map: dict[int, LVType] | None,
    selector_tables: list[SelectorTable] | None = None,
    *,
    want_layout: bool = False,
    main_xml: Path | str | None = None,
    table_index_shift: int = 0,
    default_space: DefaultDataSpace | None = None,
    sessions: Mapping[int, SessionClass] | None = None,
) -> tuple[ParsedBlockDiagram, Layout | None]:
    """Parse block diagram from BD XML.

    When ``want_layout`` is set, also decode the diagram's geometry from the
    SAME parsed ``root`` (no second read) and return it alongside — the parser
    owning both semantics and positions from one pass.
    """
    root = parsed_xml(bd_xml)
    _inline_dco_definitions(root)

    nodes = _extract_nodes(root)
    _resolve_bound_control_types(nodes, fp_xml)
    resolve_ext_func_calls(nodes, main_xml, type_map)
    resolve_property_class_types(nodes, type_map)
    resolve_xnode_libraries(nodes, main_xml)
    resolve_xnode_state_types(nodes, type_map)
    constants = extract_constants(root, default_space, type_map, sessions)
    labels = extract_free_labels(root)
    wires = _extract_wires(root)
    fp_terminals = extract_fp_terminals(root, fp_xml, type_map)
    enum_labels = _extract_enum_labels(root)
    srn_to_structure: dict[str, str] = {}
    terminal_info = _extract_terminal_info(
        root,
        constants,
        fp_terminals,
        wires,
        type_map,
        srn_to_structure=srn_to_structure,
    )
    name_terminals_by_id(root, nodes, terminal_info)
    loops = extract_loops(root)
    case_structures = extract_case_structures(
        root,
        terminal_info,
        selector_tables,
        table_index_shift,
    )
    flat_sequences = extract_flat_sequences(root)
    decompose_structures = extract_decompose_structures(root)
    disable_structures = extract_disable_structures(root)
    event_structures = extract_event_structures(root, fp_xml)
    generic_nodes = extract_generic_nodes(nodes)

    bd = ParsedBlockDiagram(
        nodes=nodes,
        constants=constants,
        wires=wires,
        labels=labels,
        fp_terminals=fp_terminals,
        enum_labels=enum_labels,
        terminal_info=terminal_info,
        loops=loops,
        case_structures=case_structures,
        flat_sequences=flat_sequences,
        decompose_structures=decompose_structures,
        disable_structures=disable_structures,
        event_structures=event_structures,
        generic_nodes=generic_nodes,
        srn_to_structure=srn_to_structure,
    )
    layout = (
        build_layout_from_root(
            root,
            icon_png=_icon_for_heap(Path(bd_xml)),
            resources=(
                resource_sections(Path(main_xml))
                if main_xml is not None
                else resources_for_heap(Path(bd_xml))
            ),
            absolute_coordinates=absolute_coordinates(
                main_xml
                if main_xml is not None
                else Path(bd_xml).parent
                / f"{Path(bd_xml).stem.replace('_BDHb', '')}.xml"
            ),
        )
        if want_layout
        else None
    )
    return bd, layout


def _parse_front_panel(
    fp_xml: Path | str | None,
    block_diagram: ParsedBlockDiagram,
    type_map: dict[int, LVType] | None = None,
    unresolved_uids: set[str] | None = None,
    default_space: DefaultDataSpace | None = None,
    fonts: Sequence[ParsedFPFont] = (),
    container_local: bool = True,
    sessions: Mapping[int, SessionClass] | None = None,
) -> ParsedFrontPanel:
    """Parse front panel from FP XML.

    A control with no ``DefaultData`` takes its default from ``default_space``,
    the VI's default data, when it has been read.

    ``unresolved_uids``, if given, collects the uid of every control whose
    own label didn't resolve (see ``_placeholder_control_name``) so a caller
    can attempt a second-source recovery once the connector pane is also
    parsed.
    """
    if unresolved_uids is None:
        unresolved_uids = set()
    if fp_xml is None:
        return ParsedFrontPanel(controls=[], panel_bounds=(0, 0, 400, 600))

    fp_xml_path = Path(fp_xml)
    if not fp_xml_path.exists():
        return ParsedFrontPanel(controls=[], panel_bounds=(0, 0, 400, 600))

    root = parsed_xml(fp_xml_path)

    # Build indicator UIDs from block diagram for accurate is_indicator detection
    indicator_dco_uids: set[str] = set()
    for fp_term in block_diagram.fp_terminals:
        if fp_term.is_indicator:
            indicator_dco_uids.add(fp_term.fp_dco_uid)

    controls = []

    # Get panel bounds
    pbounds_elem = root.find("pBounds")
    if pbounds_elem is not None and pbounds_elem.text:
        panel_bounds = parse_bounds(pbounds_elem.text)
    else:
        panel_bounds = (0, 0, 400, 600)

    frames = control_frames(root, container_local)

    # Find all front panel data control objects (fPDCO)
    for fpdco in root.findall(".//*[@class='fPDCO']"):
        uid = fpdco.get("uid", "")

        # Get the data display object (ddo) which has the control type
        ddo = fpdco_ddo(fpdco)
        if ddo is None:
            continue

        # This control's own resolved type -- unconditional on a <DefaultData>
        # existing (a refnum's own type resolves even though it has no
        # serializable default), unlike the decode below which only runs when
        # there IS one. The heap places <typeDesc> in one of two spots
        # (verified against real corpus bytes): a SIBLING of <ddo> within this
        # <fPDCO> for a control with no nested payload (e.g. an unbound VI
        # refnum), or -- when the ddo nests its own inner ddo (a refnum's
        # REGISTERED payload, e.g. a Queue of String) -- a CHILD of the outer
        # ddo itself, after that nested payload. Try the ddo's own child
        # first (the more specific of the two). ``.find("typeDesc")`` (a bare
        # tag) matches DIRECT children ONLY, never descendants -- load-bearing
        # for a payload that itself nests another ddo (a Queue of Queues):
        # a recursive `.//typeDesc` search would find the INNER payload's
        # typeDesc instead of this control's own. Do not "simplify" this.
        lv_type = None
        type_desc_elem = ddo.find("typeDesc")
        if type_desc_elem is None:
            type_desc_elem = fpdco.find("typeDesc")
        if type_desc_elem is not None and type_desc_elem.text and type_map:
            lv_type = resolve_type_rich(type_desc_elem.text, type_map)

        # Extract default data
        default_value = None
        field_defaults = None
        default_raw: bytes | None = None
        # The bytes the control's default is read from, whichever way it is saved.
        default_bytes: bytes | None = None
        default_elem = fpdco.find("DefaultData")
        if default_elem is not None and default_elem.text:
            # Strip only the wrapping quotes — NOT clean_labview_string, which
            # deletes &#xNN; byte-entities (including the null bytes in a
            # string/numeric/path default's length prefix) before
            # _decode_default_data's decode_xml_entities_to_bytes ever sees
            # them, corrupting the value (task #78).
            raw_data = strip_surrounding_quotes(default_elem.text)
            control_type = ddo.get("class", "unknown")

            # field_defaults is this control's own STRUCTURED per-field
            # breakdown (a dict by field name, recursively, for a cluster;
            # None for a scalar or when lv_type wasn't resolved) -- threaded
            # into _parse_ddo so a cluster's OWN fields get their real decoded
            # value instead of None (see _parse_cluster_fields).
            default_value, field_defaults = _decode_default_data(
                raw_data, control_type, lv_type
            )
            default_bytes = decode_xml_entities_to_bytes(raw_data)
        elif default_space is not None:
            # No heap value: the default is in the VI's default data under the
            # control's tdOffset, or is the type's empty value (see
            # ``DefaultDataSpace.control_value``).
            stored = default_space.control_value(fpdco.findtext("tdOffset"), lv_type)
            if stored.value_hex is not None:
                stored_bytes = bytes.fromhex(stored.value_hex)
                default_bytes = stored_bytes
                default_value, field_defaults = _decode_default_bytes(
                    stored_bytes, ddo.get("class", "unknown"), lv_type
                )
                if keeps_default_bytes(lv_type):
                    default_raw = stored_bytes

        control = _parse_ddo(
            ddo,
            uid,
            indicator_dco_uids,
            default_value,
            unresolved_uids=unresolved_uids,
            field_defaults=field_defaults,
            type_map=type_map,
            own_lv_type=lv_type,
            frame=frames.get(uid, (0.0, 0.0)),
            fonts=fonts,
            default_space=default_space,
            sessions=sessions,
        )
        if control:
            control.ddo_uid = ddo.get("uid")
            control.wrapped_ddo_uids = wrapped_control_uids(ddo)
            if (
                default_elem is not None
                and default_elem.text
                and keeps_default_bytes(lv_type)
            ):
                default_raw = decode_xml_entities_to_bytes(raw_data)
            control.default_raw = default_raw
            control.default_is_type_default = holds_type_default(default_bytes, lv_type)
            controls.append(control)

    # The heap root's <ddoList> names every fPDCO in DCO-table order -- the
    # dcoIndex a local variable's paramIdx refers to. The fPDCO walk above
    # follows z-order instead, which only matches for a panel whose controls
    # were never reordered (verified against a LabVIEW 25 VI where 29 of 30
    # positions differed).
    dco_order = [
        uid
        for elem in root.findall("root/ddoList/SL__arrayElement")
        if (uid := elem.get("uid"))
    ]

    layout, unread_objects = read_panel_layout(
        root, {c.uid: c for c in controls}, fonts, container_local
    )
    unread_objects += attach_key_bindings(root, controls)
    attach_panel_pictures(fp_xml_path, controls)
    return ParsedFrontPanel(
        controls=controls,
        panel_bounds=panel_bounds,
        dco_order=dco_order,
        layout=layout,
        unread_objects=unread_objects,
        fonts=tuple(fonts),
        window_bounds=saved_window_bounds(root),
    )


# === Helper functions ===


# Node-SHAPED heap elements (they carry a class + bounds + termList) that are
# NOT dataflow operation nodes, so the generic "unknown node" capture below must
# skip them: shift-register nodes (handled via their structure), sequence frames
# (flat and Timed Sequence: structure frames, not nodes), and free-label comment
# nodes.
_NON_OPERATION_NODE_CLASSES = frozenset(
    {
        NODE_CLASS_SHIFT_REG,
        "sequenceFrame",
        "timeFlatSequenceFrame",
        "commentNode",
    }
)


def _is_generic_operation_node(elem: ET.Element) -> bool:
    """An unhandled but node-shaped block-diagram element — has a ``class``, a
    ``bounds``, and a ``termList``, and its class is neither in the handled
    allowlist nor a known non-operation node. Captured generically so it renders
    as a labelled box with its terminals (and its wires connect) instead of
    being silently dropped — codegen still fails loudly on it."""
    cls = elem.get("class")
    return bool(
        cls
        and cls not in OPERATION_NODE_CLASSES
        and cls not in _NON_OPERATION_NODE_CLASSES
        and elem.find("bounds") is not None
        and elem.find("termList") is not None
    )


# Direct children of a node or structure whose items define terminal DCOs (a
# loop lists its right shift registers in `srDCOList`; a node saved in the older
# form lists its fixed terminals in `permDCOList`).
_DCO_LIST_TAGS = ("tunnelList", "dcoList", "srDCOList", "permDCOList")


def _is_named_dco_definition(child: ET.Element) -> bool:
    """Whether a direct child of a node is one DCO defined under its own tag
    (``delDCO``, ``caseSelDCO``, ``dcoAgg`` ...), as opposed to the terminal
    list or a list item (``SL__arrayElement``)."""
    return (
        child.tag not in ("termList", "SL__arrayElement")
        and bool(child.get("uid"))
        and bool(child.get("class"))
    )


def _inline_dco_definitions(root: ET.Element) -> None:
    """Give a node's or structure's terminals their DCO definition inline.

    A node normally defines each DCO (tunnel, case selector, by-name
    Bundle/Unbundle aggregate, drawer, Delete From Array's array/length/index
    ...) as the ``<dco class=...>`` of its ``<term>``. A VI saved in the older
    form instead defines them on the node itself -- as direct children under
    names such as ``delDCO``, ``srcDCO``, ``caseSelDCO`` or ``dcoAgg``, or as
    items of its ``<tunnelList>`` / ``<dcoList>`` -- and leaves each ``<term>``
    a bare ``<dco uid=.../>`` back-reference. Replace such a back-reference with
    a ``<dco>`` carrying the definition's class and content (its flags, and so
    the terminal's direction, its type), so every reader of the diagram sees one
    form."""
    for node in root.iter():
        term_list = node.find("termList")
        if term_list is None:
            continue
        definitions: dict[str | None, ET.Element] = {}
        for list_tag in _DCO_LIST_TAGS:
            listed = node.find(list_tag)
            if listed is not None:
                for item in listed.findall("SL__arrayElement"):
                    if item.get("class"):
                        definitions[item.get("uid")] = item
        for child in node:
            if _is_named_dco_definition(child):
                definitions[child.get("uid")] = child
        for term in term_list.findall("SL__arrayElement"):
            dco = term.find("dco")
            if dco is None or dco.get("class") is not None:
                continue
            definition = definitions.get(dco.get("uid"))
            if definition is None or not definition.get("class"):
                continue
            dco.set("class", definition.get("class", ""))
            dco.extend(definition)
            if node.get("class") == NODE_CLASS_SCANF:
                mark_paired_output(dco, term, definition)


def _iter_diagram_elements(root: ET.Element) -> Iterator[ET.Element]:
    """Every element under ``root`` in document order, except what lies inside an
    XNode (``class="xNode"``, e.g. Error Ring, or ``class="xDataNode"``, a Timed
    Loop's data node): an XNode is one node on the block diagram, and the
    implementation diagram it stores internally (its own Format String,
    shift-register node, ...) is not part of the VI's diagram. The XNode element
    itself is yielded; its subtree is not."""
    stack = [root]
    while stack:
        elem = stack.pop()
        yield elem
        if elem.get("class") not in OPAQUE_NODE_CLASSES:
            stack.extend(reversed(elem))


def _extract_nodes(root: ET.Element) -> list[ParsedNode]:
    """Extract nodes from the block diagram using node type factory.

    Single tree walk: bucket every element by its ``class`` and collect the
    generic-sweep candidates in one pass, then emit in ``OPERATION_NODE_CLASSES``
    order. This replaces a per-class ``.//*[@class=X]`` findall (one full
    descendant scan *per allowlisted class*) — identical nodes and order, but one
    tree traversal instead of ~len(OPERATION_NODE_CLASSES).
    """
    allowed = frozenset(OPERATION_NODE_CLASSES)
    by_class: dict[str, list[ET.Element]] = {}
    generic: list[ET.Element] = []
    disable_elems: list[ET.Element] = []
    for elem in _iter_diagram_elements(root):
        # `.//*[@class=X]` matches descendants only — exclude root from buckets.
        if elem is not root:
            cls = elem.get("class")
            if cls is not None and cls in allowed:
                by_class.setdefault(cls, []).append(elem)
            elif cls == NODE_CLASS_COMMENT and is_disable_structure(elem):
                disable_elems.append(elem)
        # matches `root.iter("SL__arrayElement")` (includes root if it matched).
        if elem.tag == "SL__arrayElement":
            generic.append(elem)

    nodes: list[ParsedNode] = []
    seen_uids: set[str] = set()

    for cls in OPERATION_NODE_CLASSES:
        for elem in by_class.get(cls, ()):
            node = parse_node(elem)
            nodes.append(node)
            if node.uid:
                seen_uids.add(node.uid)

    # Disable structures (class="commentNode" with subdiagrams) — same
    # tree-shaped-node treatment as case/loop/sequence structures. Gated by
    # is_disable_structure above since a plain free-text comment never
    # carries a diagramList and must stay a no-op (SKIP_NODE_CLASSES).
    for elem in disable_elems:
        node = parse_node(elem)
        nodes.append(node)
        if node.uid:
            seen_uids.add(node.uid)

    # Generic capture: node-shaped elements the allowlist above misses (e.g.
    # decimate, interLeave, extFunc, exprNode). parse_node falls back to
    # GenericHandler for unknown classes, so they become real ParsedNodes that
    # render as boxes with wired terminals rather than vanishing.
    for elem in generic:
        uid = elem.get("uid")
        if uid and uid not in seen_uids and _is_generic_operation_node(elem):
            nodes.append(parse_node(elem))
            seen_uids.add(uid)

    return nodes


def _resolve_bound_control_types(
    nodes: list[ParsedNode], fp_xml: Path | str | None
) -> None:
    """Resolve each IMPLICIT ``PropertyNode``/``InvokeNode``'s
    ``bound_control_type`` from the FRONT-PANEL heap (see each class's own
    docstring for the ``bound_control_uid`` discriminator -- the SAME direct
    ``<ddo>``-child convention for both node kinds) -- in-place, mutating
    ``nodes``.

    This is the one place render's "implicit vs explicit" node-identity
    distinction touches the front-panel heap: done here at PARSE time (this
    module owns both heaps), never in ``render/``, which only ever reads the
    already-decoded graph/``Layout`` (see ``layout.py``'s own module
    docstring). The FP root is parsed at most ONCE per VI, only when at
    least one node actually needs it."""
    bound: list[PropertyNode | InvokeNode] = [
        n
        for n in nodes
        if isinstance(n, (PropertyNode, InvokeNode)) and n.bound_control_uid
    ]
    if not bound or not fp_xml:
        return
    fp_path = Path(fp_xml)
    if not fp_path.exists():
        return
    fp_root = parsed_xml(fp_path)
    parents = {child: parent for parent in fp_root.iter() for child in parent}
    for bound_node in bound:
        ddo = fp_root.find(f".//*[@uid='{bound_node.bound_control_uid}']")
        if ddo is not None:
            bound_node.bound_control_type = reconstruct_control_lvtype(ddo)
            holder: ET.Element | None = ddo
            while holder is not None and holder.get("class") != "fPDCO":
                holder = parents.get(holder)
            if holder is not None:
                bound_node.bound_control_dco_uid = holder.get("uid", "")


def _extract_wires(root: ET.Element) -> list[ParsedWire]:
    """Extract wires (signals) from the block diagram (``_iter_diagram_elements``: a
    wire of an XNode's implementation diagram is not one)."""
    wires = []
    declared = declared_outputs(root)
    signals = (
        sig
        for elem in _iter_diagram_elements(root)
        if elem.tag == "signalList"
        for sig in elem.findall("SL__arrayElement[@class='signal']")
    )

    for sig in signals:
        uid = sig.get("uid") or ""
        terms: list[str] = [
            t_uid
            for t in sig.findall("termList/SL__arrayElement")
            if (t_uid := t.get("uid"))
        ]

        if len(terms) >= 2:
            terms = source_first(terms, declared)
            source = terms[0]
            for i, dest in enumerate(terms[1:]):
                wires.append(
                    ParsedWire(
                        uid=f"{uid}_{i}" if i > 0 else uid,
                        from_term=source,
                        to_term=dest,
                        description=wire_description(sig),
                    )
                )

    return wires


def _extract_enum_labels(root: ET.Element) -> dict[str, list[str]]:
    """Extract enum/ring labels from the XML.

    Parses multi-label buffers like '(10)"Label1""Label2""Label3"'
    where labels are quoted strings.
    """
    enums: dict[str, list[str]] = {}
    for multi_label in root.findall(f".//*[@class='{MULTI_LABEL_CLASS}']"):
        buf = multi_label.find("buf")
        if buf is not None and buf.text:
            labels = parse_multi_label_buf(buf.text)
            if labels:
                uid = multi_label.get("uid")
                if uid:
                    enums[uid] = labels
    return enums


# Case/select tunnel dco classes: pass-through (no array<->element transform),
# so every face shares the dco's own <typeDesc> -- unlike an lpTun, whose inner
# face has a DISTINCT type in <innerLpTunDCO>.
_CASE_TUNNEL_DCO_CLASSES = frozenset({"selTun", "csTun", TUNNEL_CLASS_CASE_SEL})


def _build_tunnel_inner_type_map(root: ET.Element) -> dict[str, str]:
    """Map each tunnel dco uid -> the typeDesc text for its INNER face(s).

    A tunnel dco is defined ONCE, on the boundary ``<term>`` (its direct
    ``<typeDesc>`` is that boundary face's type). Its INNER face(s) are separate
    ``<term>`` elements -- on the loop body, or one per case/select frame --
    that carry only a BARE ``<dco uid=.../>`` back-reference with NO type of
    their own. Left unresolved, the graph fills them by racing wire propagation
    (nondeterministic across processes; for a case tunnel it can flip a
    cluster's typedef identity, for an lpTun it flipped element<->array). Read
    the inner type straight from the file instead, keyed by the shared dco uid
    (see the fallback in ``_process_element_terminals``):

    - ``lpTun``: the inner face is the loop-body per-iteration value, whose type
      DIFFERS from the outer for an auto-index tunnel (element vs array). It
      lives in the dco's nested ``<innerLpTunDCO>``'s ``<typeDesc>``.
    - case/select tunnels (``selTun``/``csTun``/``caseSel``): pass-through --
      no nested inner dco; every face (outer + each frame's inner) shares the
      dco's own ``<typeDesc>``.
    - sequence locals (``sLoc``): every frame's terminal shares the local's
      ``<typeDesc>``.
    """
    inner_types: dict[str, str] = {}
    for dco in root.iter("dco"):
        cls = dco.get("class")
        uid = dco.get("uid")
        if not uid:
            continue
        if cls == "lpTun":
            inner_dco = dco.find("innerLpTunDCO")
            type_desc = inner_dco.find("typeDesc") if inner_dco is not None else None
        elif cls in _CASE_TUNNEL_DCO_CLASSES:
            type_desc = dco.find("typeDesc")
        else:
            continue
        if type_desc is not None and type_desc.text:
            inner_types[uid] = type_desc.text
    # A sequence local's terminals (one per frame, each a bare ``<dco uid=.../>``)
    # take the type of the local's own ``<typeDesc>``.
    for local in root.iter("SL__arrayElement"):
        if local.get("class") != "sLoc":
            continue
        type_desc = local.find("typeDesc")
        if local.get("uid") and type_desc is not None and type_desc.text:
            inner_types[local.get("uid", "")] = type_desc.text
    return inner_types


def _process_element_terminals(
    elem: ET.Element,
    wire_sources: set[str],
    wire_sinks: set[str],
    type_map: dict[int, LVType] | None,
    terminal_info: dict[str, ParsedTerminalInfo],
    tunnel_inner_types: dict[str, str],
    fp_term_parent: dict[str, str] | None = None,
) -> None:
    """Extract terminals from a single TERMINAL_CONTAINER_CLASSES element.

    ``fp_term_parent`` (optional — record-only, doesn't affect ``term_list``
    processing below) records the REAL containing element for any
    ``class="fPTerm"`` child of this element's ``termList`` — e.g. an sRN
    (shift-register/border-terminal group; ``NODE_CLASS_SHIFT_REG`` is one of
    ``TERMINAL_CONTAINER_CLASSES``) holds an event structure's registered
    event-source control this way. An ``fPTerm`` isn't a wireable ``"term"``
    (it's a whole front-panel control's on-diagram GLYPH), so it's excluded
    from ``term_list`` below and gets no ``ParsedTerminalInfo`` here — but
    without this, ``_extract_terminal_info``'s later FP-terminal fallback has
    no real container to attribute it to and stamps a bogus self-referential
    ``parent_uid`` (the terminal's own uid), silently losing this control's
    structure/frame containment for good (task: VI Tester About.vi frame-gating).
    """
    elem_uid = elem.get("uid") or ""
    elem_class = elem.get("class", "")

    if fp_term_parent is not None:
        for fp_term in elem.findall(
            f"./termList/SL__arrayElement[@class='{FP_TERMINAL_CLASS}']",
        ):
            fp_uid = fp_term.get("uid")
            if fp_uid and elem_uid:
                fp_term_parent.setdefault(fp_uid, elem_uid)

    term_list = elem.findall(
        f"./termList/SL__arrayElement[@class='{TERMINAL_CLASS}']",
    )

    ext_func_roles = (
        extfunc_terminal_roles(elem, type_map)
        if elem_class == NODE_CLASS_EXT_FUNC
        else {}
    )

    call_slot_names = (
        _recorded_slot_names(elem, type_map)
        if elem_class in _SUBVI_CALL_CLASSES
        else {}
    )

    for list_position, term in enumerate(term_list):
        term_uid = term.get("uid")
        if not term_uid:
            continue

        ext_func_role = ext_func_roles.get(term_uid)
        if ext_func_role is not None and ext_func_role.dropped:
            continue

        dco = term.find("dco")
        dco_uid = dco.get("uid") if dco is not None else None
        dco_class = dco.get("class", "") if dco is not None else ""

        # Get terminal index from dco.
        # Primitives use "parmIndex", SubVIs use "paramIdx".
        # Missing paramIdx = 0 (XML omits the default value).
        # Missing parmIndex on primitives = genuinely unknown (-1).
        parm_index = -1
        if dco is not None:
            for idx_field in ("parmIndex", "paramIdx"):
                idx_elem = dco.find(idx_field)
                if idx_elem is not None and idx_elem.text:
                    parm_index = int(idx_elem.text)
                    break
            else:
                # No index field found. XML omits parmIndex when it's 0.
                # Applies to SubVI calls AND primitives.
                if elem_class in (
                    "iUse",
                    "polyIUse",
                    "dynIUse",
                    "callParentDynIUse",
                    "callByRefNode",
                    "prim",
                ):
                    parm_index = 0

        # callByRefNode frame terminals (hGrowCItem DCOs: error in/out,
        # VI ref in/out) have no paramIdx and get negative indices so they
        # don't collide with the callee iUseDCO terminals' paramIdx values.
        is_call_frame_terminal = (
            elem_class == "callByRefNode" and dco_class == "hGrowCItem"
        )
        if is_call_frame_terminal:
            parm_index = -(list_position + 1)

        # For specialized node classes (aDelete, aIndx, etc.),
        # resolve index from named DCO references on the parent node.
        if parm_index == -1 and dco_uid and elem_class in _NODE_DCO_MAP:
            dco_map = _NODE_DCO_MAP[elem_class]
            for ref_tag, ref_index in dco_map.items():
                ref_elem = elem.find(ref_tag)
                if ref_elem is not None:
                    # Direct ref: element has uid matching dco
                    if ref_elem.get("uid") == dco_uid:
                        parm_index = ref_index
                        break
                    # List ref (dcoList, lengthDCOList): children
                    # have uids. Position in list = dimension.
                    # Stride by number of list-type refs to interleave.
                    for pos, child in enumerate(ref_elem):
                        if child.get("uid") == dco_uid:
                            # Count how many list-type refs exist
                            # to determine stride for interleaving
                            n_lists = sum(
                                1
                                for rt in dco_map
                                if (rt_elem := elem.find(rt)) is not None
                                and len(rt_elem) > 0
                            )
                            parm_index = ref_index + (pos * max(n_lists, 1))
                            break
                if parm_index >= 0:
                    break

        # Last resort: use list position as index.
        # Covers sRN terminals, printf expandable terminals, and any
        # other terminal type without explicit parmIndex in the XML.
        # The termList order IS the natural index. A call frame terminal's
        # index (-1 for the first) is already final.
        if parm_index == -1 and not is_call_frame_terminal:
            parm_index = list_position

        # Determine direction from wire connectivity
        if ext_func_role is not None:
            is_output = ext_func_role.is_output
        elif term_uid in wire_sources:
            is_output = True
        elif term_uid in wire_sinks:
            is_output = False
        else:
            # Unwired terminal — direction from the DCO's objFlags bit 0 ONLY
            # when a DCO is present. The term-level <objFlags> bit 0 is
            # overloaded/unreliable for direction; a corpus study over 992
            # unwired ground-truth terminals (scripts/study_unwired_direction.py)
            # scored dco_only 100% vs the old `term_flags | dco_flags` 99.8%
            # (wrong exactly on the noisy bit-0 case, e.g. Search/Split String)
            # vs term_only ~40%. With NO DCO there is no authoritative signal
            # (all 992 studied terminals had one), so fall back to the term-level
            # flags — consulting the available data beats silently defaulting to
            # input (safe_int(None) == 0 == input).
            if dco is not None:
                dco_flags = safe_int(dco.find("objFlags"))
                if is_method_row_input(dco.get("class"), dco_flags):
                    continue
                is_output = is_output_terminal(dco_flags)
            else:
                is_output = is_output_terminal(safe_int(term.find("objFlags")))

        # Resolve TypeID to ParsedType. The terminal's own type is the typeDesc
        # directly under its dco, else directly under the term. A descendant
        # search would be wrong: a block-diagram constant's dco holds a ddo
        # whose nested controls carry typeDescs BEFORE the dco's own, so a
        # cluster constant would take the type of its first field.
        type_desc_elem = None
        if dco is not None:
            type_desc_elem = dco.find("typeDesc")
        if type_desc_elem is None or not type_desc_elem.text:
            type_desc_elem = term.find("typeDesc")
        type_desc_str = type_desc_elem.text if type_desc_elem is not None else None
        if not type_desc_str and dco_uid:
            # Some node classes (e.g. aReshape) declare the terminal's real
            # dco definition (with its own typeDesc) at the *node* level
            # under named tags (srcDCO, dcoAgg, dcoList/...), and the
            # termList entry's <dco> is a bare uid reference with no
            # embedded type of its own. Resolve by following the uid to
            # wherever the real definition lives in the node's subtree.
            for candidate in elem.iter():
                if candidate is dco or candidate.get("uid") != dco_uid:
                    continue
                candidate_type_desc = candidate.find("typeDesc")
                if candidate_type_desc is not None and candidate_type_desc.text:
                    type_desc_str = candidate_type_desc.text
                    break
        if not type_desc_str and dco_uid and dco_uid in tunnel_inner_types:
            # Loop-tunnel INNER face: its <term> (on the loop-body diagram)
            # holds only a bare <dco uid=.../> back-ref to the lpTun dco defined
            # on the OUTER boundary term — so the search above (scoped to this
            # element's own subtree) can't find it. The inner face's real type
            # lives in that dco's <innerLpTunDCO><typeDesc>, indexed by dco uid.
            # This types the inner face directly from the file (the ELEMENT type
            # for an indexing tunnel), so the graph never guesses it by racing
            # wire propagation. See _build_tunnel_inner_type_map.
            type_desc_str = tunnel_inner_types[dco_uid]
        parsed_type = None
        dotnet_type_unreadable = None
        if type_desc_str and type_map:
            lv_type = resolve_type_rich(type_desc_str, type_map)
            if (
                elem_class == NODE_CLASS_PROP_NODE
                and dco_uid
                and lv_type.underlying_type == "Void"
            ):
                # A Property Node row saved with a Void terminal type keeps the
                # property's declared type on its ``propItemInfo``.
                declared = declared_property_type_desc(elem, dco_uid)
                if declared:
                    lv_type = resolve_type_rich(declared, type_map)
            dotnet_type, dotnet_type_unreadable = _dotnet_item_type(elem, dco, dco_uid)
            if dotnet_type is not None:
                lv_type = replace(lv_type, dotnet_type=dotnet_type)
            parsed_type = _lvtype_to_parsed(lv_type)

        # Extract terminal label from dco or terminal element. An XNode's
        # terminal (FPGA Interface nodes) carries no <label>/partsList at
        # all -- its name lives in its xTunnel dco's own <englishName>, a
        # completely separate, hex-encoded naming mechanism (#107).
        term_name = None
        if dco is not None:
            term_name = extract_label(dco)
        if not term_name:
            term_name = extract_label(term)
        if not term_name and dco is not None:
            term_name = extract_xtunnel_name(dco)
        if ext_func_role is not None and ext_func_role.name:
            term_name = ext_func_role.name
        if not term_name:
            term_name = call_slot_names.get(parm_index)

        # Per-terminal "Not" flag: bit 16 (0x00010000) set in the
        # terminal's DCO objFlags. This bit only means "invert" for
        # Compound Arithmetic nodes; other primitives (e.g. Increment)
        # reuse the same bit for an unrelated purpose, so only extract
        # it when the containing element is cpdArith.
        inverted = False
        indexing_disabled = False
        dco_flags_elem = dco.find("objFlags") if dco is not None else None
        if elem_class == NODE_CLASS_CPD_ARITH:
            inverted = is_inverted_terminal(safe_int(dco_flags_elem))
        elif elem_class == NODE_CLASS_ARRAY_INDEX:
            indexing_disabled = is_indexing_disabled(safe_int(dco_flags_elem))

        terminal_info[term_uid] = ParsedTerminalInfo(
            uid=term_uid,
            parent_uid=elem_uid,
            index=parm_index,
            is_output=is_output,
            parsed_type=parsed_type,
            name=term_name,
            inverted=inverted,
            indexing_disabled=indexing_disabled,
            dco_uid=dco_uid or None,
            dotnet_type_unreadable=dotnet_type_unreadable,
            hidden=is_hidden_terminal(safe_int(term.find("objFlags"))),
            xtunnel_id=numeric_xtunnel_id(dco),
        )


_SUBVI_CALL_CLASSES = ("iUse", "polyIUse")


def _recorded_slot_names(
    elem: ET.Element, type_map: dict[int, LVType] | None
) -> dict[int, str]:
    """The label of each connector-pane slot of the VI a call node calls, as the
    calling VI records it: the Function type its ``<connectorTM>`` names (or the
    one Function a cluster there holds), by slot."""
    recorded = recorded_call_pane(
        type_map, type_id_number(elem.findtext("connectorTM"))
    )
    pane = recorded.pane if recorded is not None else None
    return {slot.index: slot.name for slot in pane or () if slot.name}


def _walk_and_extract_terminals(
    elem: ET.Element,
    wire_sources: set[str],
    wire_sinks: set[str],
    type_map: dict[int, LVType] | None,
    terminal_info: dict[str, ParsedTerminalInfo],
    srn_to_structure: dict[str, str],
    current_structure_uid: str | None,
    tunnel_inner_types: dict[str, str],
    fp_term_parent: dict[str, str] | None = None,
) -> None:
    """Walk XML tree, extracting terminals and tracking sRN containment. An XNode's
    own terminals are read; its implementation diagram is not part of the VI's
    (``_iter_diagram_elements``)."""
    elem_uid = elem.get("uid")
    elem_class = elem.get("class", "")

    # A Disable structure's own boundary terminals (commentTun) live in its
    # DIRECT termList, exactly like a case structure's csTun/selTun — but
    # commentNode isn't in TERMINAL_CONTAINER_CLASSES (a plain comment has no
    # terminals worth extracting), so it needs its own is_disable_structure
    # gate here, same as the structure-context check below.
    is_disable_elem = elem_class == NODE_CLASS_COMMENT and is_disable_structure(elem)

    # Extract terminals from this element if it's a terminal container — known
    # operation nodes, a Disable structure's own boundary terminals, or a
    # generically-captured unknown node (so its wires still connect through
    # the placeholder box).
    if elem_uid and (
        elem_class in TERMINAL_CONTAINER_CLASSES
        or is_disable_elem
        or _is_generic_operation_node(elem)
    ):
        _process_element_terminals(
            elem,
            wire_sources,
            wire_sinks,
            type_map,
            terminal_info,
            tunnel_inner_types,
            fp_term_parent,
        )

    if elem_class in OPAQUE_NODE_CLASSES:
        return

    # Record sRN → structure containment
    if elem_uid and elem_class == NODE_CLASS_SHIFT_REG and current_structure_uid:
        srn_to_structure[elem_uid] = current_structure_uid

    # Update structure context for children
    if elem_uid and (elem_class in STRUCTURE_NODE_CLASSES or is_disable_elem):
        next_structure_uid = elem_uid
    else:
        next_structure_uid = current_structure_uid

    # Recurse into children
    for child in elem:
        _walk_and_extract_terminals(
            child,
            wire_sources,
            wire_sinks,
            type_map,
            terminal_info,
            srn_to_structure,
            next_structure_uid,
            tunnel_inner_types,
            fp_term_parent,
        )


def _extract_terminal_info(
    root: ET.Element,
    constants: list[ParsedConstant],
    fp_terminals: list[ParsedFPTerminal],
    wires: list[ParsedWire],
    type_map: dict[int, LVType] | None = None,
    srn_to_structure: dict[str, str] | None = None,
) -> dict[str, ParsedTerminalInfo]:
    """Extract detailed terminal info for graph-native representation.

    Walks the XML tree hierarchically to preserve structure containment.
    Populates srn_to_structure (if provided) mapping sRN UIDs to their
    containing structure UIDs.
    """
    terminal_info: dict[str, ParsedTerminalInfo] = {}
    if srn_to_structure is None:
        srn_to_structure = {}
    # FP terminal (control-on-diagram-glyph) uid -> its REAL containing
    # element's uid (typically an sRN — see _process_element_terminals).
    # Used below so an FP terminal placed inside a structure frame (e.g. an
    # Event Structure's registered event-source control) gets a real
    # parent_uid instead of a bogus self-reference.
    fp_term_parent: dict[str, str] = {}

    # Build wire connectivity maps for direction inference
    wire_sources: set[str] = {w.from_term for w in wires}
    wire_sinks: set[str] = {w.to_term for w in wires}

    # Loop-tunnel dco uid -> inner-face typeDesc, so a tunnel's inner <term>
    # (a bare dco back-ref, typeless on its own) can resolve its real type.
    tunnel_inner_types = _build_tunnel_inner_type_map(root)

    # Walk XML hierarchically — preserves structure containment for sRN nodes
    _walk_and_extract_terminals(
        root,
        wire_sources,
        wire_sinks,
        type_map,
        terminal_info,
        srn_to_structure,
        None,
        tunnel_inner_types,
        fp_term_parent,
    )

    # Constants have a single output terminal
    for const in constants:
        if const.uid not in terminal_info:
            parsed_type = None
            if const.type_desc and type_map:
                lv_type = resolve_type_rich(const.type_desc, type_map)
                parsed_type = _lvtype_to_parsed(lv_type)

            terminal_info[const.uid] = ParsedTerminalInfo(
                uid=const.uid,
                parent_uid=const.uid,
                index=0,
                is_output=True,
                parsed_type=parsed_type,
            )

    # Front panel terminals. parent_uid is the REAL containing element
    # (an sRN, when this control's glyph is placed inside a structure frame
    # — see fp_term_parent above) — falling back to the terminal's own uid
    # (the previous, self-referential behavior) only when it was never found
    # nested in any terminal container's termList.
    for fp_term in fp_terminals:
        if fp_term.uid not in terminal_info:
            terminal_info[fp_term.uid] = ParsedTerminalInfo(
                uid=fp_term.uid,
                parent_uid=fp_term_parent.get(fp_term.uid, fp_term.uid),
                index=0,
                is_output=not fp_term.is_indicator,
                parsed_type=fp_term.parsed_type,
                name=fp_term.name,
            )

    return terminal_info


def _resolve_qualified_name(
    elem: ET.Element,
    caller_library: str | None,
    encoding: str,
) -> str | None:
    """Resolve qualified name from an element with LinkSaveQualName.

    Handles LinkSaveFlag to determine if same-library qualification is needed.

    Args:
        elem: Element with LinkSaveQualName and LinkSaveFlag attributes
        caller_library: Library name of the calling VI, for same-library refs
        encoding: Text encoding the XML was decoded with

    Returns:
        Qualified name string, or None if no name found
    """
    strings = [s.text for s in elem.findall("LinkSaveQualName/String") if s.text]
    qname = qualified_link_name(
        strings, int(elem.get("LinkSaveFlag", "0")), caller_library, encoding
    )
    if qname is None:
        return None
    tokens = [s.text or "" for s in elem.findall("LinkSavePathRef/String")]
    return class_owned_name(qname, tokens)


_DOTNET_ITEM_INFO = "dnetItemInfo"


def _private_data_holders(elem: ET.Element) -> dict[str, ET.Element]:
    """The uid -> element of every DCO a node's own lists define with a
    ``privDataList`` (the node's children and their children, not the sub-diagrams
    nested under it)."""
    return {
        c.get("uid", ""): c
        for child in elem
        for c in (child, *child)
        if c.get("uid") and c.find("privDataList") is not None
    }


def _dotnet_item_type(
    elem: ET.Element, dco: ET.Element | None, dco_uid: str | None
) -> tuple[DotNetType | None, str | None]:
    """The .NET type a .NET node's terminal passes: the ``DotNetItemType`` of the
    ``dnetItemInfo`` in the ``privDataList`` of the terminal's DCO. The DCO is
    defined either in the terminal's own ``<dco>`` or, when that is a bare uid
    reference, in one of the node's lists. ``(None, None)`` for a terminal of any
    other node; ``(None, reason)`` when the recorded name is not readable."""
    holder = dco if dco is not None and dco.find("privDataList") is not None else None
    if holder is None and dco_uid and dco is not None and len(dco) == 0:
        holder = _private_data_holders(elem).get(dco_uid)
    if holder is None:
        return None, None
    for info in holder.iterfind("privDataList//*"):
        if _DOTNET_ITEM_INFO not in (info.tag, info.get("class")):
            continue
        item_type = info.find("DotNetItemType")
        if item_type is None or not item_type.text:
            continue
        try:
            return DotNetType.from_item_type(item_type.text), None
        except DotNetTypeError as exc:
            return None, f"the .NET type of a node terminal is unreadable: {exc}"
    return None, None


def _xml_dotnet_assembly(
    elem: ET.Element, record: DotNetAssemblyRecordKind
) -> DotNetAssemblyLink:
    """The assembly a decoded ``DNDA`` / ``DNVA`` element names, in the same shape
    the raw sidecar decoder yields."""
    parts = [s.text or "" for s in elem.findall("LinkSaveQualName/String")]
    return DotNetAssemblyLink(
        assembly=dotnet_assembly_from_name_parts(parts),
        node_uids=tuple(
            int(o.text, 16) for o in elem.findall("LinkOffsetList/Offset") if o.text
        ),
        record=record,
    )


def _read_dotnet_assemblies(
    main_root: ET.Element, main_xml: Path
) -> DotNetAssemblyTable:
    """Every .NET assembly record of the VI: those pylabview decoded into the main
    XML, and those left in the ``_LIbd.bin`` / ``_LIvi.bin`` sidecars."""
    table = DotNetAssemblyTable(links=[], failures=[])
    for record in DotNetAssemblyRecordKind:
        for elem in main_root.iter(record.value):
            try:
                table.links.append(_xml_dotnet_assembly(elem, record))
            except LinkTableError as exc:
                table.failures.append(
                    DotNetAssemblyRecordFailure(f"{record.value} record: {exc}")
                )
    link_version = LinkTableVersion.of_vi(main_root)
    for suffix in ("_LIbd.bin", "_LIvi.bin"):
        sidecar = main_xml.with_name(main_xml.stem + suffix)
        if not sidecar.exists():
            continue
        data = sidecar.read_bytes()
        if link_version is None:
            if any(record.ident in data for record in DotNetAssemblyRecordKind):
                table.failures.append(
                    DotNetAssemblyRecordFailure(
                        "the VI holds a .NET assembly record but records no "
                        "version to read it with"
                    )
                )
            continue
        sidecar_table = decode_dotnet_assemblies(data, link_version)
        table.links.extend(sidecar_table.links)
        table.failures.extend(sidecar_table.failures)
    return table


def _xml_iuse_link(elem: ET.Element) -> IUseLink | None:
    """The link record a decoded ``BDHP`` element (``IUVI``/``PUPV``) holds, in
    the same shape the raw ``_LIbd.bin`` decoder yields. ``None`` when it has no
    ``LinkSavePathRef``, or a path with a name but no tokens. A record with
    neither name nor path is kept: it is the VI's link to itself."""
    path_ref = elem.find("LinkSavePathRef")
    if path_ref is None:
        return None
    # Preserve empty strings — they are '..' navigation markers.
    # <String /> (self-closing) has .text = None; map to "".
    path_tokens = tuple(
        s.text if s.text is not None else "" for s in path_ref.findall("String")
    )
    name_parts = tuple(
        s.text for s in elem.findall("LinkSaveQualName/String") if s.text
    )
    if not path_tokens and name_parts:
        return None
    tp_val = path_ref.get("TpVal")
    return IUseLink(
        name_parts=name_parts,
        path_tokens=path_tokens,
        path_type=int(tp_val) if tp_val is not None else None,
        link_flag=int(elem.get("LinkSaveFlag", "0")),
        node_uids=tuple(
            int(o.text, 16) for o in elem.findall("LinkOffsetList/Offset") if o.text
        ),
    )


def _link_dependency_ref(
    link: IUseLink | DynamicDispatchLink, caller_library: str | None, encoding: str
) -> ParsedDependencyRef | None:
    """The VI a block-diagram link record refers to, with the path it records;
    None when the record names no VI."""
    qname = qualified_link_name(
        list(link.name_parts), link.link_flag, caller_library, encoding
    )
    if not qname:
        return None
    qname = class_owned_name(qname, link.path_tokens)
    return ParsedDependencyRef(
        name=qname.rsplit(":", 1)[-1],
        path_tokens=list(link.path_tokens),
        qualified_name=qname,
        path_type=link.path_type,
    )


def _extract_self_call_uids(
    main_root: ET.Element, libd_links: Sequence[IUseLink]
) -> list[str]:
    """Heap uid of every node that calls the VI itself: the nodes the VI's
    block-diagram link table lists under a record that names no VI and has no path
    (the link to itself a recursive call carries)."""
    links = [
        link
        for elem in main_root.findall(".//LIbd//BDHP/IUVI")
        if (link := _xml_iuse_link(elem)) is not None
    ]
    links.extend(libd_links)
    return sorted(
        str(uid)
        for link in links
        if not link.name_parts and not link.path_tokens
        for uid in link.node_uids
    )


def _extract_dyn_refs(
    main_root: ET.Element,
    caller_library: str | None,
    dyn_links: Sequence[DynamicDispatchLink] = (),
) -> dict[str, ParsedDependencyRef]:
    """``dynLink`` uid of every dynamic-dispatch call -> the class method its
    ``DyOM`` record names (qualified ``Class.lvclass:method.vi``) with the path
    of the class file the method sits beside. The record lists the calls it
    belongs to in ``APILinkCacheList``."""
    dyn_refs: dict[str, ParsedDependencyRef] = {}
    encoding = xml_text_encoding(main_root)
    for elem in main_root.findall(".//LIbd//BDHP/DyOM"):
        link = _xml_iuse_link(elem)
        ref = _link_dependency_ref(link, caller_library, encoding) if link else None
        if ref is None:
            continue
        for offset in elem.findall("APILinkCacheList/Offset"):
            if offset.text:
                dyn_refs[str(int(offset.text, 16))] = ref
    for raw in dyn_links:
        ref = _link_dependency_ref(raw, caller_library, encoding)
        for uid in raw.node_uids:
            if ref is not None:
                dyn_refs[str(uid)] = ref
    return dyn_refs


def _extract_poly_refs(
    main_root: ET.Element, caller_library: str | None
) -> dict[str, ParsedDependencyRef]:
    """Heap uid of every polymorphic call -> the polymorphic VI the call's
    ``PUPV`` record names. The same uid's ``IUVI`` record names the variant the
    call resolves to (``_extract_subvi_info``'s ``iuse_refs``)."""
    poly_refs: dict[str, ParsedDependencyRef] = {}
    encoding = xml_text_encoding(main_root)
    for elem in main_root.findall(".//LIbd//BDHP/PUPV"):
        link = _xml_iuse_link(elem)
        ref = _link_dependency_ref(link, caller_library, encoding) if link else None
        if link is None or ref is None:
            continue
        for uid in link.node_uids:
            poly_refs[str(uid)] = ref
    return poly_refs


def _extract_subvi_info(
    main_root: ET.Element,
    caller_qualified_name: str | None,
    libd_links: Sequence[IUseLink] = (),
    shared_variable_links: Sequence[SharedVariableLink] = (),
    dyn_links: Sequence[DynamicDispatchLink] = (),
) -> tuple[list[str], dict[str, ParsedDependencyRef], list[ParsedDependencyRef]]:
    """Extract SubVI qualified names, iUse uid -> referenced VI, and dependency
    path refs.

    ``libd_links`` are the block-diagram link records decoded from the raw
    ``_LIbd.bin`` sidecar, for a VI whose main XML does not carry the decoded
    ``LIbd//BDHP/IUVI`` elements; they are read exactly like the decoded ones.
    ``shared_variable_links`` are the Shared Variable records of that sidecar: each
    one's library is a dependency of the VI. The record holds no path for the
    library (its path component list is empty), so the dependency carries none
    and resolves by name.
    """
    subvi_qualified_names: list[str] = []
    iuse_refs: dict[str, ParsedDependencyRef] = {}
    dependency_refs: list[ParsedDependencyRef] = []

    # Get caller's library for qualifying same-library references
    caller_library = leading_library(caller_qualified_name)
    encoding = xml_text_encoding(main_root)

    # --- Collect dependency path refs from ALL link element types ---
    # Every element that carries both LinkSaveQualName + LinkSavePathRef uses
    # the identical schema. Two scopes carry these:
    #   - LIvi/...   : VIVI/VIPI/VICC/etc. — saved-by-LV reference table
    #   - LIbd/BDHP/ : IUVI/PUPV — block-diagram iUse instance records
    # Some VIs only emit one or the other (e.g., DAQmx callers carry path
    # refs under LIbd/BDHP/IUVI with nothing in LIvi). Walk both.
    _LIVI_LINK_TAGS = (
        "VIVI",
        "VIPI",
        "VIPV",
        "VILB",
        "FPPI",
        "DDPI",
        "VICC",
        "DDPC",
        "FPPC",
        "IUVI",
        "BSVR",
        "SVVI",  # statVIRef link types
    )
    _BDHP_LINK_TAGS = ("IUVI", "PUPV", "DyOM", "SVVI", "SCVI")  # diagram path refs
    scopes: list[tuple[str, tuple[str, ...]]] = [
        (".//LIvi//{tag}", _LIVI_LINK_TAGS),
        (".//LIbd//BDHP/{tag}", _BDHP_LINK_TAGS),
    ]
    seen_deps: set[tuple[str, tuple[str, ...]]] = set()

    def _add_dependency(
        qname: str, path_tokens: Sequence[str], path_type: int | None = None
    ) -> None:
        qname = class_owned_name(qname, path_tokens)
        key: tuple[str, tuple[str, ...]] = (qname, tuple(path_tokens))
        if key in seen_deps:
            return
        seen_deps.add(key)
        dependency_refs.append(
            ParsedDependencyRef(
                name=qname.rsplit(":", 1)[-1],
                path_tokens=list(path_tokens),
                qualified_name=qname,
                path_type=path_type,
            )
        )

    for xpath_template, tags in scopes:
        for tag in tags:
            for elem in main_root.findall(xpath_template.format(tag=tag)):
                qname = _resolve_qualified_name(elem, caller_library, encoding)
                if not qname:
                    continue
                link = _xml_iuse_link(elem)
                if link is None:
                    continue
                _add_dependency(qname, link.path_tokens, link.path_type)

    # The sidecar's records name the same dependencies the decoded elements do.
    for link in libd_links:
        qname = qualified_link_name(
            list(link.name_parts), link.link_flag, caller_library, encoding
        )
        if qname:
            _add_dependency(qname, link.path_tokens, link.path_type)

    # The class method each raw dynamic-dispatch record names is a dependency.
    for dyn in dyn_links:
        qname = qualified_link_name(
            list(dyn.name_parts), dyn.link_flag, caller_library, encoding
        )
        if qname:
            _add_dependency(qname, dyn.path_tokens, dyn.path_type)

    # The project library each Shared Variable belongs to.
    for sv_link in shared_variable_links:
        _add_dependency(sv_link.library_qualified_name, ())

    # --- SubVI qualified names (for the dep loading loop in graph/loading.py) ---
    # VIVI/VIPI/DyOM/VIPV: SubVI calls. BSVR: statVIRef targets.
    for tag in ("VIVI", "VIPI", "DyOM", "VIPV", "BSVR"):
        for elem in main_root.findall(f".//LIvi//{tag}"):
            qname = _resolve_qualified_name(elem, caller_library, encoding)
            if qname:
                subvi_qualified_names.append(qname)

    # --- iUse uid -> referenced VI from the BDHP section ---
    # PUPV first (polymorphic wrapper), IUVI overwrites (resolved variant).
    bdhp_links: list[IUseLink] = []
    for tag in ("PUPV", "IUVI", "SVVI", "SCVI"):
        for elem in main_root.findall(f".//LIbd//BDHP/{tag}"):
            link = _xml_iuse_link(elem)
            if link is not None:
                bdhp_links.append(link)
    bdhp_links.extend(libd_links)
    for link in bdhp_links:
        ref = _link_dependency_ref(link, caller_library, encoding)
        if ref is None:
            continue
        for uid in link.node_uids:
            iuse_refs[str(uid)] = ref

    return subvi_qualified_names, iuse_refs, dependency_refs


# === Front panel parsing helpers ===


def _placeholder_control_name(uid: str, unresolved_uids: set[str]) -> str:
    """Placeholder name for a front-panel control whose own label didn't
    resolve (e.g. a build/repackaging step nulled the label string but left
    the rest of the heap intact — see
    docs/_internal/design/error-indicator-handoff.md).

    ``extract_label`` is object-scoped (never steals a nested object's label,
    e.g. a cluster field's name like "source"), so a miss here means the
    control's OWN label text is genuinely gone, not merely mis-scoped.
    Records ``uid`` so a later pass (once the connector pane is parsed) can
    try the VCTP flat-type-table ``Label`` as a second, independent source
    before settling on this placeholder — see
    ``_recover_or_warn_unresolved_labels``.
    """
    unresolved_uids.add(uid)
    return f"control_{uid}"


def _uid_to_control_map(
    controls: list[ParsedFPControl],
) -> dict[str, ParsedFPControl]:
    """Flatten a front panel's controls (including cluster children,
    recursively) into a uid -> control lookup."""
    result: dict[str, ParsedFPControl] = {}
    for ctrl in controls:
        result[ctrl.uid] = ctrl
        result.update(_uid_to_control_map(ctrl.children))
    return result


def _conp_names_by_slot(main_xml: Path | str | None) -> dict[int, str]:
    """Connector-pane terminal names from the CONP sidecar, keyed by slot.

    The pre-LV9 name source (``*_CONP.bin`` beside the main XML); empty for an
    LV9+ VI (empty CONP) or when the sidecar is absent."""
    if not main_xml:
        return {}
    conp_bin = conp_sidecar_path(main_xml)
    if not conp_bin.exists():
        return {}
    return {
        t.slot: t.name
        for t in decode_conp_terminals(
            conp_bin.read_bytes(), saved_version_of(main_xml)
        ).terminals
        if t.name
    }


def _recover_unresolved_labels(
    front_panel: ParsedFrontPanel,
    connector_pane: ParsedConnectorPane | None,
    main_xml: Path | str | None,
    unresolved_uids: set[str],
) -> list[str]:
    """Second chance for a control whose own FP-heap label didn't resolve:
    if it's wired to a connector-pane slot, try that slot's VCTP flat-type
    ``Label`` (an independent copy of the name -- see
    ``front_panel.parse_connector_pane_labels``). Only controls that are
    STILL unresolved after that fall back to the ``control_<uid>``
    placeholder; their uids are returned, sorted, so the loader reports each
    as a note on the VI (never silently, never printed from here).
    """
    slot_by_uid: dict[str, int] = {}
    if connector_pane:
        for slot in connector_pane.slots:
            if slot.fp_dco_uid:
                slot_by_uid[slot.fp_dco_uid] = slot.index

    labels_by_slot: dict[int, str] = {}
    if main_xml and slot_by_uid:
        labels_by_slot = parse_connector_pane_labels(main_xml)

    # Pre-LV9 VIs have no VCTP flat-type labels (no VCTP at all); their
    # connector-pane terminal names live in CONP — the same block that carries
    # their types (see conp_types). Keyed by the same connector-pane slot, so it
    # is only useful (and only worth decoding) when there IS a connector pane.
    conp_names_by_slot: dict[int, str] = {}
    if main_xml and slot_by_uid:
        conp_names_by_slot = _conp_names_by_slot(main_xml)

    uid_to_control = _uid_to_control_map(front_panel.controls)

    unlabeled: list[str] = []
    for uid in sorted(unresolved_uids):
        control = uid_to_control.get(uid)
        if control is None:
            continue

        slot_index = slot_by_uid.get(uid)
        recovered = (
            (labels_by_slot.get(slot_index) or conp_names_by_slot.get(slot_index))
            if slot_index is not None
            else None
        )
        if recovered:
            control.name = recovered
            continue
        unlabeled.append(uid)
    return unlabeled


def _parse_fp_parts(
    ddo: ET.Element, fonts: Sequence[ParsedFPFont] = ()
) -> list[ParsedFPPart]:
    """Collect a control's constituent parts with their control-local geometry
    from the ddo's DIRECT children (the FPHb heap records these; we used to keep
    only the outer box). For an array (``indArr``):

    - the frame parts live under ``<partsList>`` as ``SL__arrayElement`` entries,
      each with a ``partID`` + local ``bounds`` -- the index display (``partID``
      8002), caption (16), and cosmetics;
    - the array's element type/cell is a direct ``<ddo>`` child -- recorded with
      ``part_id=None`` and its element control class (``stdNum`` etc.), its own
      ``objFlags`` and its own parts (relative to the element's top-left).

    A plain (non-array) ddo has no ``<partsList>`` frame parts / nested element
    ddo of that shape, but it still records its OWN scalar-text PROPERTIES
    (``StdNumMin``/``StdNumMax``/``StdNumInc`` for a numeric, etc.) as direct
    children -- carried below as a ``part_id=None`` "self" part, the same shape
    the array-element branch uses, so a numeric field's data range is reachable
    the same way (``next(p for p in control.parts if p.part_id is None)``)
    whether the control is a top-level scalar or a cluster field (standalone or
    inside an array-of-clusters).
    """
    parts = parse_fp_parts_list(ddo, fonts)
    # The array element type/cell: the direct <ddo> child (its class is the
    # element control type; its bounds one cell's real geometry; its scalar-text
    # children are the element's PROPERTIES -- representation/range/increment for
    # a numeric, etc. -- carried so a view renders the control accurately).
    element = ddo.find("ddo")
    if element is not None:
        eb = element.find("bounds")
        if eb is not None and eb.text:
            props = {
                child.tag: child.text.strip()
                for child in element
                if child.tag != "bounds"
                and len(child) == 0
                and child.text
                and child.text.strip()
            }
            parts.append(
                ParsedFPPart(
                    None,
                    element.get("class", ""),
                    parse_bounds(eb.text),
                    props,
                    parts=parse_fp_parts_list(element, fonts),
                    flags=safe_int(element.find("objFlags")),
                )
            )
    else:
        # A leaf ddo (no nested element): expose ITS OWN scalar-text properties
        # the same way, keyed on itself rather than a nested element.
        own_bounds = ddo.find("bounds")
        if own_bounds is not None and own_bounds.text:
            props = {
                child.tag: child.text.strip()
                for child in ddo
                if child.tag not in ("bounds", "partsList")
                and len(child) == 0
                and child.text
                and child.text.strip()
            }
            if props:
                parts.append(
                    ParsedFPPart(
                        None,
                        ddo.get("class", ""),
                        parse_bounds(own_bounds.text),
                        props,
                    )
                )
    return parts


def _enum_labels_of(ddo: ET.Element) -> list[str]:
    """The enum/ring option labels for a control, read from its own ``multiLabel``
    buffer in the FP heap (e.g. ``(3)"No Op""Increment""Reset"``). Empty when the
    control carries none. An enum IS a fixed value set, so a view renders it as a
    dropdown of exactly these."""
    ml = ddo.find(f".//*[@class='{MULTI_LABEL_CLASS}']")
    if ml is not None:
        buf = ml.find("buf")
        if buf is not None and buf.text:
            return parse_multi_label_buf(buf.text)
    return []


def _is_cluster_ddo(ddo: ET.Element | None) -> bool:
    return ddo is not None and ddo.get("class") == "stdClust"


def _shift_frame(
    frame: tuple[float, float] | None, by: tuple[float, float]
) -> tuple[float, float] | None:
    return None if frame is None else (frame[0] + by[0], frame[1] + by[1])


def _parse_cluster_fields(
    cluster_ddo: ET.Element,
    unresolved_uids: set[str],
    field_defaults: dict[str, object] | None = None,
    type_map: dict[int, LVType] | None = None,
    frame: tuple[float, float] | None = None,
    fonts: Sequence[ParsedFPFont] = (),
    default_space: DefaultDataSpace | None = None,
    sessions: Mapping[int, SessionClass] | None = None,
) -> list[ParsedFPControl]:
    """Parse a cluster's DIRECT field controls, in cluster (``ddoList``) order,
    each by its own type -- so a nested cluster field recurses (via ``_parse_ddo``)
    into ITS OWN children instead of leaking them up into this cluster. Reuses
    ``fp_heap_type._direct_fields`` (the ``ddoList``/``zPlaneList`` uid match),
    the same traversal that keeps nesting intact for type reconstruction. Used for
    a standalone stdClust and for an array's stdClust element alike.

    A stdClust in a real FPHb heap always carries a ``ddoList``/``zPlaneList``,
    so ``direct`` is never empty for one.

    ``field_defaults`` is this cluster's own STRUCTURED default value (see
    ``_decode_element``'s docstring) -- a ``dict`` from field NAME to that
    field's own real decoded value, ``None`` for a field whose own value
    couldn't be decoded, or itself a nested ``dict``/``list`` when the field
    is a cluster/array (recursed one more level by the field's own
    ``_parse_ddo`` call). Looked up BY NAME, via ``extract_label_strict`` --
    the field's LABEL (partID 16) ONLY, NEVER its caption (partID 82, a
    separate developer-set DISPLAY alias, see ``ParsedFPControl.caption``) --
    the exact same strict lookup ``cluster_geom.fields`` is built from
    (``layout._field_name``), so the two can never disagree the way a field's
    label and caption can (verified on the real corpus: "Record Length" 's
    label and caption differ). The LABEL is always the identity; a caption,
    when a developer has set one, is display-only and never part of a match.

    Each field also gets its own resolved type (``ParsedFPControl.lv_type``,
    see there) from its own ``<typeDesc>`` child -- ``_parse_ddo`` never
    resolves this itself, only a caller that already has ``type_map`` does.

    ``frame`` is the cluster's own frame (``layout._cluster_field_geoms``); its
    fields are parsed in the frame the cluster's pane gives them.
    """
    direct = _direct_fields(cluster_ddo)
    child_frame = cluster_child_frame(cluster_ddo, frame) if frame is not None else None

    fields: list[ParsedFPControl] = []
    labels = [extract_label_strict(field_elem) for field_elem in direct]
    keys = unique_names(label or "" for label in labels)
    for field_elem, field_name, key in zip(direct, labels, keys):
        value = field_defaults.get(key) if field_defaults and field_name else None
        # A field's own type -- there is no wrapping fPDCO here (unlike a
        # top-level control), so the ONLY spot is the field ddo's own
        # <typeDesc> child (the same "carries its own child when it nests a
        # payload" heap convention the top-level/array-element lookups use;
        # note() is intentionally non-recursive -- see the top-level lookup's
        # comment for why that matters).
        field_type_desc = field_elem.find("typeDesc")
        field_lv_type = (
            resolve_type_rich(field_type_desc.text, type_map)
            if field_type_desc is not None and field_type_desc.text and type_map
            else None
        )
        child = _parse_ddo(
            field_elem,
            field_elem.get("uid", ""),
            set(),
            (
                str(value)
                if isinstance(
                    value, (str, ValuesNotKept, UndecodedPicture, PictureData)
                )
                else None
            ),
            unresolved_uids=unresolved_uids,
            field_defaults=(
                value
                if isinstance(
                    value,
                    (dict, list, ValuesNotKept, UndecodedPicture, PictureData),
                )
                else None
            ),
            type_map=type_map,
            own_lv_type=field_lv_type,
            frame=child_frame,
            fonts=fonts,
            default_space=default_space,
            sessions=sessions,
        )
        if child:
            # Force the child's own identity to the SAME strict label used for
            # the field_defaults lookup above (when one exists) -- guarantees
            # ParsedFPControl.name always matches cluster_geom.fields' name
            # by construction, rather than relying on _parse_ddo's own (more
            # lenient, display-oriented) extract_label call to happen to agree.
            if field_name:
                child.name = field_name
            fields.append(child)
    return fields


def _row_display(ddo: ET.Element, control_type: str) -> ET.Element | None:
    """The part that holds a control's saved row display: an array's own ddo, or,
    for a control that shows its entries as rows (a Map or a Set), the ``indArr``
    part in its ``partsList``; None for any other control."""
    if control_type == "indArr":
        return ddo
    return ddo.find("partsList/SL__arrayElement[@class='indArr']")


def _starting_properties(
    ddo: ET.Element, control_type: str, row_display: ET.Element | None
) -> dict[str, Any]:
    """The control's starting properties; a control that shows rows in an inner
    ``indArr`` part also has that part's index values."""
    found = read_starting_properties(ddo, control_type)
    if row_display is not None and row_display is not ddo:
        found["index_values"] = read_starting_properties(row_display, "indArr")[
            "index_values"
        ]
    return found


def _parse_ddo(
    ddo: ET.Element,
    uid: str,
    indicator_dco_uids: set[str],
    default_data: str | None = None,
    unresolved_uids: set[str] | None = None,
    field_defaults: object | None = None,
    type_map: dict[int, LVType] | None = None,
    own_lv_type: LVType | None = None,
    frame: tuple[float, float] | None = None,
    fonts: Sequence[ParsedFPFont] = (),
    default_space: DefaultDataSpace | None = None,
    sessions: Mapping[int, SessionClass] | None = None,
) -> ParsedFPControl | None:
    """Parse a data display object (ddo) into a ParsedFPControl.

    ``frame`` is the frame this ddo's stored bounds are expressed in (see
    ``layout._cluster_field_geoms``): (0, 0) for a control directly on the
    panel, the container's position for one on a tab page or in a group, None
    when unknown. It places a cluster's fields.

    ``own_lv_type`` is this control's own resolved type (the caller's
    ``fPDCO/typeDesc`` already resolved against the VCTP ``type_map``) --
    carried straight onto the result as ``ParsedFPControl.lv_type``; a control
    with no serializable default (a refnum has none) still gets one, since
    resolving it never depended on ``<DefaultData>`` existing.

    ``field_defaults`` is THIS ddo's own structured default value when it's a
    container (a ``dict`` by field name for a ``stdClust``, a ``list`` of
    per-element dicts for an ``indArr`` of clusters) -- threaded down from
    ``_decode_element``'s structured decode (see its docstring) so
    ``_parse_cluster_fields`` can give each field its own real value instead
    of ``None``. ``None`` for a scalar leaf, or when the type-aware decode
    path didn't run.

    ``type_map`` is the VI's VCTP type table (``type_mapping.parse_type_map_rich``)
    -- threaded down so an ``indArr``'s own representative-row ``<DefaultData>``
    (see the ``indArr`` branch below) can resolve its element's real type and
    get decoded, the same VCTP table the top-level fPDCO type already resolves
    against.
    """
    control_type = ddo.get("class", "unknown")
    if unresolved_uids is None:
        unresolved_uids = set()

    # For typeDef, look inside for the actual control -- reuses
    # fp_heap_type._wrapped_control (the same typeDef-unwrap the pre-LV9
    # LVType reconstructor already needed), rather than a second, looser
    # re-derivation of the same "first known-class descendant" search.
    if control_type == "typeDef":
        inner_ddo = _wrapped_control(ddo)
        if inner_ddo is not None:
            name = extract_label(ddo) or _placeholder_control_name(
                uid,
                unresolved_uids,
            )
            inner_control = _parse_ddo(
                inner_ddo,
                uid,
                indicator_dco_uids,
                default_data,
                unresolved_uids=unresolved_uids,
                field_defaults=field_defaults,
                type_map=type_map,
                own_lv_type=own_lv_type,
                frame=_shift_frame(frame, stored_top_left(ddo)),
                fonts=fonts,
                default_space=default_space,
                sessions=sessions,
            )
            if inner_control:
                # The wrapped control's bounds are local to the typeDef: it sits
                # at the typeDef's top-left plus its own bounds (3,133 of the
                # corpus's 3,164 top-level typeDef controls fit only that way,
                # none only as panel-absolute).
                wrapper = heap_rect(ddo.find("bounds"))
                if wrapper is not None:
                    top, left, bottom, right = inner_control.bounds
                    inner_control.bounds = (
                        wrapper[0] + top,
                        wrapper[1] + left,
                        wrapper[0] + bottom,
                        wrapper[1] + right,
                    )
                inner_control.starts_hidden = starts_hidden(
                    safe_int(ddo.find("objFlags"))
                )
                inner_control.default_matches_typedef = typedef_default_matches(ddo)
                inner_control.name = name
                inner_control.caption = extract_caption(ddo)
                if ddo.find("description") is not None:
                    inner_control.description = control_description(ddo)
                    inner_control.starting_properties["tip_strip"] = tip_strip(ddo)
                inner_control.label_visible = _part_shown(ddo, 16) is not None
                inner_control.caption_visible = _part_shown(
                    ddo, 82
                ) is not None and bool(inner_control.caption)
                return inner_control
        return None

    # Get bounds
    bounds_elem = ddo.find("bounds")
    if bounds_elem is not None and bounds_elem.text:
        bounds = parse_bounds(bounds_elem.text)
    else:
        bounds = (0, 0, 100, 200)

    # Get label/name (the IDENTITY -- see ParsedFPControl.caption for the
    # separate, optional, display-only caption text; never used for identity
    # or matching).
    name = extract_label(ddo) or _placeholder_control_name(uid, unresolved_uids)
    caption = extract_caption(ddo)
    unit_label, unit_label_visible = extract_unit_label(ddo)

    # Determine if indicator
    if indicator_dco_uids:
        control_is_indicator = uid in indicator_dco_uids
    else:
        flags = safe_int(ddo.find("objFlags"))
        control_is_indicator = is_indicator(flags)

    # Enum/ring options: this control's own value set, or -- for an array whose
    # element is an enum -- the element's, so a view renders a dropdown of them.
    # A Combo Box shares the SAME multiLabel item-list convention (it draws the
    # identical selLabel+dropdown-arrow shape) when a developer set one, though
    # unlike a ring it can also hold free-typed text with no fixed list at all
    # (no real corpus instance found with one).
    enum_values: list[str] = []
    ring_values: list[int] = []
    ring_disabled: list[int] = []
    refnum_tag = read_refnum_tag(ddo, sessions)
    if control_type in ("stdEnum", "stdRing", "stdComboBox"):
        enum_values = _enum_labels_of(ddo)
    undecoded_strings = (
        combo_box_saved_item_count(ddo) if control_type == "stdComboBox" else 0
    )
    if undecoded_strings:
        warnings.warn(
            f"the Combo Box {name!r} is saved with {undecoded_strings} strings in "
            "its drop-down list, which no corpus VI has, so their form is not "
            "read: a read of its Strings[] before any write raises "
            "NotImplementedError",
            stacklevel=2,
        )
    if control_type == "stdRing":
        ring_values = ring_item_values(ddo, default_space)
        ring_disabled = ring_disabled_items(ddo)

    # A Slide's own recorded range, straight off its ddo (no VCTP needed).
    slide_min = slide_max = None
    if control_type == "stdSlide":
        slide_min = _std_num_bound(ddo.find("StdNumMin"))
        slide_max = _std_num_bound(ddo.find("StdNumMax"))

    # Cluster fields: a stdClust's own fields, or -- for an array OF clusters
    # (indArr whose element ddo is a stdClust) -- the element cluster's fields,
    # so a view can render one typed column per field. Same extraction either way.
    # cluster_geom carries the SAME cluster's real field placement (heap-decoded
    # via layout._cluster_field_geoms, the same routine already proven on
    # block-diagram cluster constants -- verified to work unmodified here too,
    # since a front-panel stdClust ddo carries the identical paneHierarchy/
    # zPlaneList shape). For an array of clusters this describes one visible
    # row's layout, not the array's own bounds.
    children = []
    cluster_geom = None
    element_default_value = None
    element_lv_type: LVType | None = None
    element_control_type: str | None = None
    element_mechanical_action: int | None = None
    row_display = _row_display(ddo, control_type)
    if control_type == "stdClust":
        clust_defaults = field_defaults if isinstance(field_defaults, dict) else None
        children = _parse_cluster_fields(
            ddo,
            unresolved_uids,
            clust_defaults,
            type_map,
            frame,
            fonts,
            default_space,
            sessions,
        )
        cluster_geom = _cluster_field_geoms(ddo, frame)
    elif control_type == "stdRefNum" and _is_cluster_ddo(ddo.find("ddo")):
        # A data-typed refnum (a User Event, a Queue, ...) holds its registered
        # data's cluster as a direct ``ddo`` child: its fields are read the way a
        # cluster's own are, placed inside the cluster's own pane (the geometry a
        # refnum's payload has on the block diagram).
        payload = ddo.find("ddo")
        assert payload is not None
        children = _parse_cluster_fields(
            payload,
            unresolved_uids,
            None,
            type_map,
            None,
            fonts,
            default_space,
            sessions,
        )
        cluster_geom = _cluster_field_geoms(payload)
    elif row_display is not None:
        element = row_display.find("ddo")
        # field_defaults for an array is a list of PER-ELEMENT structured
        # values (see _decode_element's docstring) -- children here describes
        # one representative (the first encoded) row's fields, so its own
        # field defaults come from field_defaults[0], the same "one visible
        # row" convention cluster_geom already documents for array geometry.
        # None for an array saved with zero elements (field_defaults == []);
        # a multi-dimensional array's is nested lists, whose first row's first
        # element is that representative row.
        elem_defaults = (
            leading_element(field_defaults) if control_type == "indArr" else None
        )
        # The element ddo may itself be typeDef-wrapped (an array of a NAMED
        # cluster/enum typedef, e.g. an array element typed as a `.ctl` --
        # "Scope Time/Div Settings"'s TIMECONTROL.ctl element, verified on the
        # real corpus) -- unwrap it the same way a top-level typeDef control
        # is unwrapped above, so its real class (stdClust/stdEnum/stdRing)
        # is what gets checked, not the "typeDef" wrapper's own class.
        element_frame = _shift_frame(frame, stored_top_left(ddo))
        if row_display is not ddo:
            element_frame = _shift_frame(element_frame, stored_top_left(row_display))
        if element is not None and element.get("class") == "typeDef":
            element_frame = _shift_frame(element_frame, stored_top_left(element))
            element = _wrapped_control(element)

        # The element's own resolved type (its RefnumKind, an lvVariant's
        # `Any`, ...) -- real per-element identity a render view needs but
        # `parts`/`control_type` alone don't carry. Unconditional: unlike the
        # default-value fallback below, this doesn't need a <DefaultData> to
        # exist (a refnum element never has one). The element ddo carries its
        # OWN <typeDesc> child when it nests a payload (same two-spot heap
        # convention as the top-level lookup above); with no payload, the
        # ARRAY's own already-resolved type (`own_lv_type`) carries the
        # element type directly (VCTP decodes an array's element type as part
        # of the array descriptor). Non-recursive ``find()`` here too -- see
        # the top-level lookup's comment; a payload nested inside the element
        # must not leak through as the element's own type.
        if element is not None and type_map:
            elem_own_type_desc = element.find("typeDesc")
            if elem_own_type_desc is not None and elem_own_type_desc.text:
                element_lv_type = resolve_type_rich(elem_own_type_desc.text, type_map)
            elif own_lv_type is not None:
                element_lv_type = own_lv_type.element_type

        # When the array's OWN combined default has no first element (it was
        # saved with zero elements), LabVIEW separately stores a
        # REPRESENTATIVE-ROW default: a <DefaultData> SIBLING of this indArr's
        # own <ddo> (i.e. ANOTHER direct child of `ddo` itself, alongside the
        # `element` var above) -- one raw instance of the ELEMENT type, with
        # NO array-length prefix (unlike the array's own combined blob decoded
        # into `field_defaults` above). This is what LabVIEW's front panel
        # actually shows in an empty array's disabled/unset rows -- verified
        # byte-exact against issue #101's real .ctl: every disabled-row value
        # on its reference screenshot (numeric AND enum-index alike, e.g.
        # Vertical Offset=200.0, Bandwidth-as-enum-index=3) decodes from here,
        # not from a generic 0/False/first-enum type default. Only consulted
        # as a fallback -- a real first element from the array's own decode
        # always wins.
        if elem_defaults is None and element is not None and type_map:
            row_default_elem = row_display.find("DefaultData")
            elem_type_desc = element.find("typeDesc")
            if (
                row_default_elem is not None
                and row_default_elem.text
                and elem_type_desc is not None
                and elem_type_desc.text
            ):
                elem_lv_type = resolve_type_rich(elem_type_desc.text, type_map)
                if elem_lv_type is not None:
                    try:
                        row_bytes = decode_xml_entities_to_bytes(
                            strip_surrounding_quotes(row_default_elem.text)
                        )
                        elem_defaults = plain_structured(
                            _decode_element(row_bytes, elem_lv_type)[2]
                        )
                    except (ValueError, UnicodeError):
                        pass

        if element is not None:
            element_class = element.get("class")
            element_control_type = element_class
            if element_class == "stdBool":
                element_mechanical_action = mechanical_action(
                    safe_int(element.find("objFlags"))
                )
            if element_class == "stdClust":
                elem_clust_defaults = (
                    elem_defaults if isinstance(elem_defaults, dict) else None
                )
                children = _parse_cluster_fields(
                    element,
                    unresolved_uids,
                    elem_clust_defaults,
                    type_map,
                    element_frame,
                    fonts,
                    default_space,
                    sessions,
                )
                cluster_geom = _cluster_field_geoms(element, element_frame)
            else:
                if element_class in ("stdEnum", "stdRing"):
                    enum_values = _enum_labels_of(element)
                if element_class == "stdRing":
                    ring_values = ring_item_values(element, default_space)
                    ring_disabled = ring_disabled_items(element)
                refnum_tag = read_refnum_tag(element, sessions)
                element_default_value = (
                    elem_defaults if isinstance(elem_defaults, str) else None
                )

    return ParsedFPControl(
        uid=uid,
        name=name,
        control_type=control_type,
        bounds=bounds,
        is_indicator=control_is_indicator,
        shows_as_indicator=is_indicator(safe_int(ddo.find("objFlags"))),
        starts_hidden=starts_hidden(safe_int(ddo.find("objFlags"))),
        starting_enable_state=starting_enable_state(safe_int(ddo.find("objFlags"))),
        mechanical_action=(
            mechanical_action(safe_int(ddo.find("objFlags")))
            if control_type == "stdBool"
            else None
        ),
        element_control_type=element_control_type,
        element_mechanical_action=element_mechanical_action,
        lv_type=own_lv_type,
        default_value=default_data,
        unwritable=find_unwritable(field_defaults),
        caption=caption,
        label_visible=_part_shown(ddo, 16) is not None,
        caption_visible=_part_shown(ddo, 82) is not None and bool(caption),
        unit_label=unit_label,
        unit_label_visible=unit_label_visible,
        children=children,
        parts=_parse_fp_parts(ddo, fonts),
        enum_values=enum_values,
        undecoded_strings=undecoded_strings,
        description=control_description(ddo),
        starting_properties=_starting_properties(ddo, control_type, row_display),
        ring_values=ring_values,
        ring_disabled=ring_disabled,
        refnum_tag=refnum_tag,
        cluster_geom=cluster_geom,
        element_default_value=element_default_value,
        element_lv_type=element_lv_type,
        element_values=(
            list(field_defaults)
            if control_type == "indArr" and isinstance(field_defaults, list)
            else []
        ),
        number_format=_numeric_format(
            row_display.find("ddo") if row_display is not None else ddo
        ),
        slide_min=slide_min,
        slide_max=slide_max,
        listbox=read_listbox(ddo) if control_type == "listbox" else None,
    )


def _numeric_format(ddo: ET.Element | None) -> str | None:
    """A numeric ddo's own display-format spec: the ``<format>`` of its
    ``numLabel`` part (partsList entry), quotes stripped."""
    if ddo is None:
        return None
    label = ddo.find("partsList/SL__arrayElement[@class='numLabel']/format")
    if label is None or not label.text:
        return None
    return strip_surrounding_quotes(label.text) or None


def _std_num_bound(elem: ET.Element | None) -> float | None:
    """A ``<StdNumMin>``/``<StdNumMax>`` element's value. Two real heap shapes
    (verified against corpus bytes): a plain decimal, decorated with a
    parenthesised hex echo the parser ignores (``100 (0x4059...)`` --
    including LabVIEW's own ``-inf``/``inf`` "no bound set" sentinel,
    ``-inf (0xFFF0...)``); or a RAW bit pattern with no decimal echo at all,
    flagged by ``Format="hex"`` (e.g. a signed 32-bit min recorded as
    ``80000000`` = INT32_MIN) -- see ``_hex_std_num_bound``. Reading only
    ``.text`` and running it through ``float()`` unconditionally (an earlier
    version of this function did) is unsound: ``float("80000000")`` succeeds
    and silently returns the wrong number, since every character in a hex
    bit pattern can also be a valid decimal digit."""
    if elem is None or not elem.text:
        return None
    if elem.get("Format") == "hex":
        return _hex_std_num_bound(elem.text.strip())
    try:
        return float(elem.text.split(None, 1)[0])
    except ValueError:
        return None


def _hex_std_num_bound(hex_text: str) -> float | None:
    """A ``Format="hex"`` bit pattern, decoded by byte width -- the only two
    widths seen on real corpus controls: 4 bytes (a signed 32-bit integer,
    e.g. ``80000000`` = INT32_MIN) or 8 bytes (an IEEE-754 double, e.g. the
    ``-inf``/``inf`` sentinel's own bit pattern). Any other width is
    unrecognized and returns None rather than guess."""
    try:
        raw = bytes.fromhex(hex_text)
    except ValueError:
        return None
    if len(raw) == 4:
        return float(int.from_bytes(raw, "big", signed=True))
    if len(raw) == 8:
        return struct.unpack(">d", raw)[0]
    return None


def _decode_default_data(
    raw_data: str,
    control_type: str,
    lv_type: LVType | None = None,
) -> tuple[str | None, object]:
    """Decode DefaultData from FPHb XML to a Python literal.

    Uses _decode_element (the single type-aware decoder) when lv_type
    is available. Falls back to control_type dispatch only when no
    type info exists.

    Returns ``(decoded, structured)``. ``structured`` is ``_decode_element``'s
    own structured breakdown (see its docstring) -- a per-field ``dict``, by
    name, when ``lv_type`` is a cluster (recursively, so a nested cluster's
    fields carry their own dict too); ``None`` whenever the type-aware path
    didn't run (no ``lv_type``, or a control_type-string fallback, which has
    no field-level type info to break down). Callers that only want the
    flattened display string (most of them) can ignore the second element.
    """
    if not raw_data:
        return None, None

    try:
        raw_bytes = decode_xml_entities_to_bytes(raw_data)
    except (ValueError, UnicodeError):
        return None, None

    return _decode_default_bytes(raw_bytes, control_type, lv_type)


def _decode_default_bytes(
    raw_bytes: bytes,
    control_type: str,
    lv_type: LVType | None = None,
) -> tuple[str | None, object]:
    """Decode the stored bytes of a control's default to a Python literal; the
    return value is that of ``_decode_default_data``."""
    # Use the type-aware decoder when we have type info
    if lv_type is not None:
        decoded, _, structured = _decode_element(raw_bytes, lv_type)
        if decoded is not None:
            return decoded, plain_structured(structured)

    # Fallback: dispatch by control_type string (no type info)
    if raw_bytes.startswith(b"PTH0"):
        return _decode_path_default(raw_bytes), None
    if control_type == "stdString" and len(raw_bytes) >= 4:
        return _decode_string_default(raw_bytes), None
    if control_type in ("stdNumeric", "stdNum", "stdColorNum"):
        return _decode_numeric_default(raw_bytes), None
    if control_type == "stdBool" and len(raw_bytes) == 1:
        return ("True" if raw_bytes[0] else "False"), None

    return None, None


def _walk_path(data: bytes | memoryview) -> tuple[str | UnreadPath | None, int]:
    """Walk a ``PTH0`` path DefaultData blob ONCE -> ``(value, bytes_consumed)``.

    Delegates the pascal-string component decode to
    ``metadata._decode_pth0_components`` (the single source of the ``PTH0``
    component walk, shared with the link-table ``PTH0`` scan) and the path text
    to ``path_value.format_path`` -- so a path field inside a cluster stays
    aligned with the following field. The value is ``UnreadPath`` when the
    record's path type is not one NI documents, and ``(None, 0)`` when ``data``
    is not a ``PTH0`` blob or is cut short.
    """
    # An equality slice (not ``.startswith``, which memoryview lacks) works for
    # both ``bytes`` and ``memoryview`` callers.
    if data[:4] != b"PTH0":
        return None, 0
    parts, idx = _decode_pth0_components(data, 0, len(data))
    if idx == 0:
        return None, 0
    path_type = pth0_path_type(data, 0)
    text = format_path(path_type, parts)
    return (UnreadPath(path_type) if text is None else text), idx


def _decode_path_default(data: bytes) -> str | None:
    """Decode a LabVIEW path from DefaultData bytes (value only)."""
    value = _walk_path(data)[0]
    return None if isinstance(value, UnreadPath) else value


def _decode_string_default(data: bytes) -> str | None:
    """Decode a LabVIEW string from DefaultData bytes."""
    try:
        if len(data) < 4:
            return None
        length = int.from_bytes(data[:4], "big")
        if len(data) >= 4 + length:
            # Byte-preserving latin-1 (see _decode_element): a String is a byte
            # array, so a text codec would corrupt binary data bytes to U+FFFD.
            string_val = data[4 : 4 + length].decode("latin-1")
            escaped = string_val.replace("\\", "\\\\").replace('"', '\\"')
            return f'"{escaped}"'
    except ValueError:
        pass
    return None


def _decode_numeric_default(data: bytes) -> str | None:
    """Decode a numeric value from DefaultData bytes (no type info -> width is
    inferred from the byte count: 1/2/4 -> integer, 8 -> float-or-integer)."""
    try:
        if len(data) in (1, 2, 4):
            return str(int.from_bytes(data, "big", signed=True))
        elif len(data) == 8:
            try:
                float_val = struct.unpack(">d", data)[0]
                if float_val == int(float_val):
                    return str(int(float_val))
                return str(float_val)
            except struct.error:
                return str(int.from_bytes(data, "big", signed=True))
    except ValueError:
        pass
    return None


def _decode_collection(
    data: bytes | memoryview, member_types: list[LVType | None], empty: str
) -> tuple[str | None, int, object]:
    """A Set (one member type per entry) or a Map (key type, value type): the
    entry count, then each entry's members in turn. Shown as a Python set or dict
    literal; the structured value is the list of entries (each a list of its
    members' values for a Map)."""
    if len(data) < 4 or any(t is None for t in member_types):
        return None, 0, None
    count = int.from_bytes(data[:4], "big")
    pos = 4
    entries: list[list[str]] = []
    structured: list[object] = []
    for _ in range(count):
        shown: list[str] = []
        members: list[object] = []
        for member_type in member_types:
            value, consumed, member = _decode_element(data[pos:], member_type)
            if consumed == 0 and value is None:
                return None, 0, None
            shown.append("None" if value is None else value)
            members.append(member)
            pos += consumed
        entries.append(shown)
        structured.append(members[0] if len(members) == 1 else members)
    if not entries:
        return empty, pos, structured
    if len(member_types) == 1:
        return "{" + ", ".join(e[0] for e in entries) + "}", pos, structured
    return "{" + ", ".join(f"{e[0]}: {e[1]}" for e in entries) + "}", pos, structured


def _variant_head(
    data: bytes | memoryview,
) -> tuple[LVType | None, bool, int] | None:
    """The start of a flattened Variant: the type its value has (None when it
    holds no value), whether the value is Void, and the offset after the value
    (the attribute count). None for a Variant saved by LabVIEW 7 or older (it
    stores a byte count where the version is), one whose descriptors do not
    read, or whose value has a type this does not read."""
    if len(data) < 8 or (data[0] >> 4) * 10 + (data[0] & 0xF) < 8:
        return None
    count = int.from_bytes(data[4:8], "big")
    # The version is BCD: 0x08610000 is LabVIEW 8.6.1.
    old_class_field = int.from_bytes(data[:4], "big") < 0x08610000
    read = read_descriptors(data, 8, count, old_class_field)
    if read is None:
        return None
    descriptors, pos = read
    has_value = read_var_size(data, pos)
    if has_value is None:
        return None
    present, pos = has_value
    if not present:
        return None, True, pos
    typed = read_var_size(data, pos)
    if typed is None:
        return None
    index, pos = typed
    value_type = descriptor_type(descriptors, index)
    if value_type is None:
        return None
    return value_type, value_type.underlying_type == "Void", pos


def variant_is_empty(data: bytes | memoryview) -> bool:
    """Whether a flattened Variant holds no value (type Void) and no attributes:
    the empty Variant, which is Python's ``None``."""
    head = _variant_head(data)
    if head is None or not head[1]:
        return False
    pos = head[2]
    return len(data) >= pos + 4 and int.from_bytes(data[pos : pos + 4], "big") == 0


def _decode_variant(data: bytes | memoryview) -> tuple[str | None, int, object]:
    """One flattened Variant: ``[version][type count][type descriptors]
    [has value][value type index][value][attribute count][attributes]``, each
    attribute being ``[name length][name]`` and another flattened Variant (NI
    "Flattened Data" for Variants and "Type Descriptors" for the descriptor
    format). The value is read with the type its descriptor names; a Variant with
    no value (type Void) shows as ``Variant()``.

    Returns ``(None, 0, None)`` for a Variant saved by LabVIEW 7 or older (it
    stores a byte count where the version is) or whose value has a type this
    does not read."""
    head = _variant_head(data)
    if head is None:
        return None, 0, None
    value_type, is_void, pos = head
    shown = "Variant()"
    held = VariantData(None, None)
    if value_type is not None and not is_void:
        value, consumed, structured = _decode_element(data[pos:], value_type)
        if value is None and consumed == 0:
            return None, 0, None
        pos += consumed
        shown = f"Variant({value})"
        held = VariantData(value_type, structured)
    if pos + 4 > len(data):
        return None, 0, None
    attribute_count = int.from_bytes(data[pos : pos + 4], "big")
    pos += 4
    attributes = []
    held_attributes = []
    for _ in range(attribute_count):
        name_end = _read_string(data, pos)
        if name_end is None:
            return None, 0, None
        attribute, consumed, structured_attribute = _decode_variant(data[name_end:])
        if attribute is None or consumed == 0:
            return None, 0, None
        name = bytes(data[pos + 4 : name_end]).decode("latin-1")
        attributes.append(f"{name!r}: {attribute}")
        assert isinstance(structured_attribute, VariantData)
        held_attributes.append((name, structured_attribute))
        pos = name_end + consumed
    held = replace(held, attributes=tuple(held_attributes))
    if attributes:
        listed = "{" + ", ".join(attributes) + "}"
        inner = shown[len("Variant(") : -1]
        shown = f"Variant({inner + ', ' if inner else ''}attributes={listed})"
    return shown, pos, held


# An array with more elements than this is read to its end but its values are not
# kept: a value that large (a camera frame, a recording) as per-element Python
# objects and display text runs to gigabytes, and nothing downstream draws or
# generates it.
MAX_STORED_ARRAY_ELEMENTS = 4_000_000


# The unit-tagged unsigned integers an enum, ring or class field is stored as,
# and the bytes each takes.
_UNIT_INTEGER_BYTE_WIDTHS: dict[str, int] = {
    TD_FULL_TYPE.UnitUInt8.name: 1,
    TD_FULL_TYPE.UnitUInt16.name: 2,
    TD_FULL_TYPE.UnitUInt32.name: 4,
}
_UNIT_INTEGER_TYPES = frozenset(_UNIT_INTEGER_BYTE_WIDTHS)


def _decode_complex(underlying: str, data: bytes | memoryview) -> ComplexValue:
    """The complex number a flattened ``underlying`` (``NumComplex64``,
    ``NumComplex128`` or ``NumComplexExt``) at the start of ``data`` holds: its two
    components, real first, each as text."""
    if underlying == "NumComplex64":
        real, imag = struct.unpack(">ff", data[:8])
        return ComplexValue(str(real), str(imag))
    if underlying == "NumComplex128":
        real, imag = struct.unpack(">dd", data[:16])
        return ComplexValue(str(real), str(imag))
    return ComplexValue(format_extended(data[:16]), format_extended(data[16:32]))


def _read_string(data: bytes | memoryview, idx: int) -> int | None:
    """The offset just past the flattened string at ``idx``, else None."""
    if idx + 4 > len(data):
        return None
    end = idx + 4 + int.from_bytes(data[idx : idx + 4], "big")
    return end if end <= len(data) else None


def _decode_tag_refnum(
    data: bytes | memoryview, ref_type: str
) -> tuple[str | None, int, object]:
    """A tag refnum: the tag string, and for ``UsrDefTagFlt`` the string, string,
    32-bit integer and string that follow it. Shown as the tag text."""
    tag_end = _read_string(data, 0)
    if tag_end is None:
        return None, 0, None
    end = tag_end
    if ref_type == TAG_FLATTENED_REFNUM_TYPE:
        for part in ("string", "string", "int", "string"):
            if part == "int":
                end += 4
                if end > len(data):
                    return None, 0, None
                continue
            string_end = _read_string(data, end)
            if string_end is None:
                return None, 0, None
            end = string_end
    value = repr(bytes(data[4:tag_end]).decode("latin-1"))
    return value, end, value


@dataclass(frozen=True)
class ClassObject:
    """One flattened class object: its total size and, per level of its hierarchy
    (oldest ancestor first), the ``(start, end)`` of that level's private-data
    bytes. A level of a default object has none."""

    size: int
    private: tuple[tuple[int, int], ...]

    @property
    def level(self) -> int:
        return len(self.private)


def read_class_object(data: bytes | memoryview) -> ClassObject | None:
    """One flattened LabVIEW class object at the start of ``data``, or None when
    ``data`` is too short for its own layout. NI's "Flattened Data", "Classes":
    https://docs-be.ni.com/api/bundle/labview/page/flattened-data.html

    - ``level in hierarchy``: 4 bytes; 0 is an instance of LabVIEW Object and
      nothing follows.
    - ``class name``: a length byte (of the Pascal-string run that follows,
      ending in a zero length byte), padded with zero bytes so the whole
      section is a multiple of 4.
    - ``version list``: one 8-byte version (four 2-byte integers) per level. A
      one-level object whose version is 0 is the class's default data and
      nothing follows.
    - ``private data``: per level, a 4-byte byte count and that many bytes of
      flattened cluster. The stored count already includes any padding: the bytes
      after the count are exactly ``count`` long (a 73-byte cluster is followed
      directly by the next field; see labview-binary-format.md).
    """
    if len(data) < 4:
        return None
    level = int.from_bytes(data[:4], "big")
    if level == 0:
        return ClassObject(4, ())
    if len(data) < 5:
        return None
    idx = 4 + _padded_to_4(1 + data[4])
    versions_end = idx + 8 * level
    if versions_end > len(data):
        return None
    if level == 1 and not any(data[idx:versions_end]):
        return ClassObject(versions_end, ((versions_end, versions_end),))
    idx = versions_end
    private = []
    for _ in range(level):
        if idx + 4 > len(data):
            return None
        count = int.from_bytes(data[idx : idx + 4], "big")
        private.append((idx + 4, idx + 4 + count))
        idx += 4 + count
        if idx > len(data):
            return None
    return ClassObject(idx, tuple(private))


def _decode_class_object(
    data: bytes | memoryview, elem_type: LVType
) -> tuple[str | None, int, object]:
    """A class instance: shown as its class name, followed by its private data
    (the fields of every level of the hierarchy, as a cluster is shown) when the
    class is loaded and its private-data types read the stored bytes exactly.
    Otherwise the private data is skipped by its stored count and the value says
    it was not read."""
    name = elem_type.class_file or elem_type.classname or ""
    obj = read_class_object(data)
    if obj is None:
        return None, 0, None
    private = _decode_private_data(data, obj, elem_type.class_levels)
    if private is None:
        unread = UnreadPrivateData(name)
        return str(unread), obj.size, unread
    return f"{name}{private}", obj.size, name


def _decode_private_data(
    data: bytes | memoryview,
    obj: ClassObject,
    levels: list[list[ClusterField]] | None,
) -> str | None:
    """The cluster display of every level's private data, joined into one, ``""``
    for a default object (no stored private data), or None when the class's
    levels are unknown, differ in number from the object's, or a level's bytes
    are not read exactly by its fields."""
    if all(start == end for start, end in obj.private):
        return ""
    if levels is None or len(levels) != obj.level:
        return None
    items = []
    for level_fields, (start, end) in zip(levels, obj.private):
        if start == end:
            return None
        level_type = LVType(
            kind=LVTypeKind.CLUSTER, underlying_type="Cluster", fields=level_fields
        )
        value, consumed, _ = _decode_element(data[start:end], level_type)
        if value is None or consumed != end - start:
            return None
        if len(value) > 2:
            items.append(value[1:-1])
    return "{" + ", ".join(items) + "}"


def _padded_to_4(size: int) -> int:
    """``size`` rounded up to a multiple of 4."""
    return (size + 3) & ~3


def _nest_by_dimension(
    flat: list[Any], sizes: list[int], *, keep_shape: bool = False
) -> list[Any] | EmptyArray:
    """``flat`` (row-major, one entry per element) as lists nested by ``sizes``,
    slowest-varying dimension outermost: ``[3, 4]`` gives 3 rows of 4. A
    one-dimension array is ``flat`` itself. With ``keep_shape``, a part with no rows
    whose dimensions after the first are not all zero (a 0 x 3 array) is an
    ``EmptyArray`` that keeps those sizes, which an empty list would lose."""
    if len(sizes) == 1:
        return flat
    if keep_shape and sizes[0] == 0 and any(sizes[1:]):
        return EmptyArray(tuple(sizes))
    row_len = math.prod(sizes[1:])
    return [
        _nest_by_dimension(
            flat[row * row_len : (row + 1) * row_len], sizes[1:], keep_shape=keep_shape
        )
        for row in range(sizes[0])
    ]


def _list_display(items: list[Any]) -> str:
    """A decoded array's display string: its elements' display strings
    (``str``), or nested lists of them for a multi-dimensional array."""
    return (
        "["
        + ", ".join(_list_display(i) if isinstance(i, list) else i for i in items)
        + "]"
    )


def _decode_element(
    data: bytes | memoryview, elem_type: LVType | None
) -> tuple[str | None, int, object]:
    """Decode a single element and return (value, bytes_consumed, structured).

    Handles all LabVIEW types recursively: primitives, enums,
    arrays (with element_type), and clusters (with fields).

    Args:
        data: Bytes starting at this element
        elem_type: Type of the element

    Returns:
        Tuple of (decoded value string, number of bytes consumed, structured
        value). ``structured`` is the SAME decoded value for a scalar leaf; for
        an array it's ``list[structured]`` (one per element); for a cluster
        it's ``dict[str, structured]`` BY FIELD NAME, recursively -- the exact
        per-field breakdown the CLUSTER branch below already computes as
        ``field_values`` before flattening it into the single display string
        ``value`` -- kept instead of discarded so a caller (see
        ``_parse_cluster_fields``) can thread each field's own real value down
        to its own control, not just the aggregate string.
    """
    if not elem_type:
        return None, 0, None

    # Types that store no bytes read nothing, even at the end of the data.
    if elem_type.underlying_type == "Void":
        return "None", 0, None
    if elem_type.kind == LVTypeKind.CLUSTER and elem_type.fields == []:
        return "{}", 0, {}

    if len(data) == 0:
        return None, 0, None

    # A memoryview instead of bytes so the ARRAY/CLUSTER branches' recursive
    # ``data[idx:]`` slices below are non-copying subviews -- an array/cluster
    # element decode used to re-copy the whole remaining payload bytes object
    # on every recursive call, making a large array's decode O(N^2) (a
    # 65,160,056-byte NumInt32 array default effectively hung parse_vi()).
    if isinstance(data, bytes):
        data = memoryview(data)

    underlying = elem_type.underlying_type or ""
    kind = elem_type.kind

    # String (and Tag, which is string-encoded): 4-byte length prefix + data
    if underlying in ("String", "Tag"):
        if len(data) < 4:
            return None, 0, None
        str_len = int.from_bytes(data[:4], "big")
        if len(data) < 4 + str_len:
            return None, 0, None
        # A LabVIEW String is a BYTE array; decode it byte-preserving (latin-1:
        # 0-255 <-> U+0000-U+00FF) so binary bytes survive losslessly into the
        # generated code. A text codec (locale/UTF-8, errors="replace") corrupts
        # non-ASCII data bytes to U+FFFD irreversibly -- e.g. the 0x80 pad byte in
        # MD5's string constants. Generated flatten / Type Cast code encodes str as
        # latin-1 bytes too, so this keeps parse and codegen consistent. Human-
        # readable codepage text for DISPLAY is a separate value: ConstantNode
        # carries display_value (see graph/construction.py decode_constant).
        string_val = bytes(data[4 : 4 + str_len]).decode("latin-1")
        # repr() yields a valid Python string literal with ALL escaping applied
        # (quotes, backslashes, and control bytes like \r\n\t). Manual quote-only
        # escaping left raw control bytes in the literal, which broke literal_eval
        # both for scalar string constants and for arrays of strings.
        value = repr(string_val)
        return value, 4 + str_len, value

    # Picture: a 4-byte length then that many bytes of drawing data (the stored
    # size of a Glyph-list default is exactly 4 + 1 + 2 x (4 + len) + 4 + 4),
    # which read as records (``picture_records``). Its bytes are consumed either
    # way so a cluster's following fields stay aligned. A Picture with no drawing
    # is empty; drawing whose records do not end at its length stays undecoded.
    if underlying == "Picture":
        if len(data) < 4:
            return None, 0, None
        picture_len = int.from_bytes(data[:4], "big")
        if len(data) < 4 + picture_len:
            return None, 0, None
        if picture_len == 0:
            return "None", 4, None
        picture: PictureData | UndecodedPicture | None = walk_picture(
            bytes(data[4 : 4 + picture_len])
        )
        if picture is None:
            picture = UndecodedPicture(picture_len)
        return str(picture), 4 + picture_len, picture

    # Boolean: 1 byte in binary data
    if underlying == "Boolean":
        value = "True" if data[0] else "False"
        return value, 1, value

    # Enum: decode as its underlying integer type
    if kind == LVTypeKind.ENUM or underlying in _UNIT_INTEGER_TYPES:
        size = _get_numeric_size(underlying)
        if size is None or len(data) < size:
            return None, 0, None
        val = int.from_bytes(data[:size], "big")
        return str(val), size, str(val)

    # Numeric integer types
    if is_integer_type_name(underlying):
        size = _get_numeric_size(underlying)
        if size is None or len(data) < size:
            return None, 0, None
        signed = underlying in SIGNED_INTEGER_TYPE_NAMES
        val = int.from_bytes(data[:size], "big", signed=signed)
        return str(val), size, str(val)

    # Float and complex types. Widths are load-bearing: a complex is TWO
    # components (NumComplex64 = 2x f32 = 8 bytes, NumComplex128 = 2x f64 = 16),
    # and extended floats are 16/32 — under-reading them (the old code read every
    # non-f32 as 8) desyncs the following cluster field.
    if is_float_type_name(underlying):
        # A physical quantity (a number with a unit) flattens as its plain number.
        underlying = plain_number_name(underlying)
        width = {
            "NumFloat32": 4,
            "NumFloat64": 8,
            "NumFloatExt": 16,
            "NumComplex64": 8,
            "NumComplex128": 16,
            "NumComplexExt": 32,
        }.get(underlying)
        if width is None or len(data) < width:
            return None, 0, None
        try:
            if underlying == "NumFloat32":
                val = str(struct.unpack(">f", data[:4])[0])
            elif underlying == "NumFloat64":
                val = str(struct.unpack(">d", data[:8])[0])
            elif underlying == "NumFloatExt":
                val = format_extended(data[:16])
            else:
                number = _decode_complex(underlying, data)
                return str(number), width, number
        except struct.error:
            return None, 0, None
        return val, width, val

    # Fixed-point: one 8-byte integer scaled by the type's format.
    if elem_type.fixed_point is not None:
        return decode_fixed_point(data, elem_type.fixed_point)

    # Path: PTH0 prefix — one walk yields both the value and the byte count.
    if underlying == "Path":
        value, consumed = _walk_path(data)
        if value is None:
            return None, 0, None
        if isinstance(value, UnreadPath):
            return str(value), consumed, value
        return value, consumed, value

    # Array: one 4-byte size per dimension (slowest-varying first), then the
    # elements in row-major order.
    if kind == LVTypeKind.ARRAY and elem_type.element_type:
        dims = elem_type.dimensions or 1
        header = 4 * dims
        if len(data) < header:
            return None, 0, None
        sizes = [int.from_bytes(data[4 * d : 4 * d + 4], "big") for d in range(dims)]
        array_len = math.prod(sizes)
        idx = header
        elements = []
        keep_values = array_len <= MAX_STORED_ARRAY_ELEMENTS
        element_width = _fixed_element_width(elem_type.element_type)
        # The STRUCTURED per-element values (see the docstring) -- kept
        # alongside ``elements``'s display strings so a caller can thread each
        # element's own real value down to its own control (see
        # _parse_cluster_fields), the same reason the CLUSTER branch below
        # keeps ``field_structured``.
        elements_structured: list[object] = []
        if (
            not keep_values
            and element_width is not None
            and header + element_width * array_len <= len(data)
        ):
            # Fixed-width elements: the extent is known without reading each one.
            idx = header + element_width * array_len
            array_len = 0
        for _ in range(array_len):
            if idx >= len(data):
                break
            elem_val, consumed, elem_structured = _decode_element(
                data[idx:],
                elem_type.element_type,
            )
            if elem_val is None and consumed <= 0:
                break
            # No forward progress (e.g. an undecodable element that returns
            # consumed=0, like a non-PTH0 Path) means the remaining elements
            # can never be decoded either — stop instead of spinning array_len
            # times over the same offset (a misparsed length made this a
            # 290M-iteration runaway that dominated whole-repo index builds).
            # Logged so we can measure how often this fires and fix the ROOT
            # parse cause (why the length/element type is wrong).
            if consumed <= 0:
                logger.warning(
                    "constant-array decode truncated: %d of a claimed %d "
                    "elements decoded before an element (type %r) consumed 0 "
                    "bytes at offset %d — likely a misparsed array length or "
                    "element type; the root parse cause is worth fixing.",
                    len(elements),
                    array_len,
                    getattr(elem_type.element_type, "underlying_type", None)
                    or getattr(elem_type.element_type, "kind", "?"),
                    idx,
                )
                break
            # An element read past but with no value shows as None.
            if keep_values:
                elements.append("None" if elem_val is None else elem_val)
                elements_structured.append(elem_structured)
            idx += consumed
        if not keep_values:
            # Every element was read (so the extent is exact), none kept.
            not_kept = ValuesNotKept(
                math.prod(sizes),
                tuple(sizes),
                bytes(data[header:idx]),
                elem_type.element_type,
            )
            return str(not_kept), idx, not_kept
        if len(elements) < array_len:
            # Truncated: the elements read so far, flat.
            return _list_display(elements), idx, elements_structured
        rows = _nest_by_dimension(elements, sizes)
        assert isinstance(rows, list)  # no ``keep_shape``: never an EmptyArray
        return (
            _list_display(rows),
            idx,
            _nest_by_dimension(elements_structured, sizes, keep_shape=True),
        )

    # Cluster: sequential fields
    if kind == LVTypeKind.CLUSTER and elem_type.fields is not None:
        idx = 0
        field_values = {}
        # By field NAME, recursively -- see the docstring and
        # _parse_cluster_fields (the reason this is kept instead of only the
        # flattened ``field_values`` display string below). A name a cluster
        # repeats is made unique (``unique_names``) so no field's value is lost.
        field_structured: dict[str, object] = {}
        keys = unique_names(f.name for f in elem_type.fields)
        for field, key in zip(elem_type.fields, keys):
            field_val, consumed, field_val_structured = _decode_element(
                data[idx:],
                field.type,
            )
            # An unreadable field (no value, no bytes) leaves the later fields'
            # positions unknown: stop rather than read them from its bytes.
            if field_val is None and consumed <= 0:
                break
            if field_val is None:
                field_values[key] = "None"
                field_structured[key] = None
            else:
                field_values[key] = field_val
                field_structured[key] = field_val_structured
            idx += consumed
        items = [f"{k!r}: {v}" for k, v in field_values.items()]
        return "{" + ", ".join(items) + "}", idx, field_structured

    # Refnum: a 4-byte opaque handle, except a CLASS value (a typed refnum
    # with a ``classname``), which is a flattened object (see
    # ``read_class_object``) and reads as its CLASS NAME from the resolved
    # type, followed by its private data when the class is loaded. A plain typed
    # refnum keeps its handle token. Same class-name rule as
    # render.style.lv_type_label.
    if underlying == "Refnum":
        if elem_type.classname:
            return _decode_class_object(data, elem_type)
        if elem_type.ref_type in TAG_REFNUM_TYPES:
            return _decode_tag_refnum(data, elem_type.ref_type)
        size = min(4, len(data))
        value = handle_text(int.from_bytes(data[:size], "big"))
        return value, size, value

    # Set and Map: a 32-bit count, then each element (a Set) or each key and
    # value (a Map) in the collection's own order -- NI "Flattened Data", "Sets"
    # and "Maps".
    if underlying == "Set":
        return _decode_collection(data, [elem_type.element_type], "set()")
    if underlying == "Map":
        return _decode_collection(
            data, [elem_type.element_type, elem_type.value_type], "{}"
        )

    # LVVariant: its type descriptors, the value, and its attributes.
    if underlying in ("LVVariant", "Variant"):
        return _decode_variant(data)

    # MeasureData (timestamp): 16 bytes -- an i64 whole-second count
    # (data[:8]) plus a u64 fraction of a second in units of 2**-64 s
    # (data[8:16]). The structured value is the exact UTC ``hightime.datetime``
    # (see ``timestamp_value``); the display text shows the fraction rounded to
    # microseconds.
    if underlying == "MeasureData":
        if elem_type.measure_flavor == TIMESTAMP_FLAVOR:
            if len(data) < 16:
                return None, 0, None
            secs = int.from_bytes(data[:8], "big", signed=True)
            frac_u64 = int.from_bytes(data[8:16], "big", signed=False)
            return (
                timestamp_text(secs, frac_u64),
                16,
                timestamp_from_parts(secs, frac_u64),
            )
        parts = measure_data_value_type(elem_type.measure_flavor)
        if parts is None:
            return None, 0, None
        return _decode_element(data, parts)

    return None, 0, None


def _fixed_element_width(lv_type: LVType | None) -> int | None:
    """The bytes each element of ``lv_type`` takes when flattened, for the types
    that always take the same number (integers, floats, Booleans); else None."""
    if lv_type is None or lv_type.kind != LVTypeKind.PRIMITIVE:
        return None
    name = lv_type.underlying_type or ""
    if name in INTEGER_BYTE_WIDTHS:
        return INTEGER_BYTE_WIDTHS[name]
    if name in FLOAT_BYTE_WIDTHS:
        return FLOAT_BYTE_WIDTHS[name]
    if name == TD_FULL_TYPE.Boolean.name:
        return 1
    return None


def _get_numeric_size(type_name: str) -> int | None:
    """Byte size of an integer / enum type name, from the width tables; None
    (with a warning) for a name that has no entry."""
    size = INTEGER_BYTE_WIDTHS.get(type_name) or _UNIT_INTEGER_BYTE_WIDTHS.get(
        type_name
    )
    if size is None:
        logger.warning(
            "no byte width known for numeric/enum type %r — its default data "
            "is not decoded",
            type_name,
        )
    return size
