"""Loop structure (while, for) parsing."""

from __future__ import annotations

import xml.etree.ElementTree as ET

from lvkit.models import LoopKind, Tunnel

from ..border_dco import BORDER_DCO_KIND, border_dco
from ..constants import (
    LOOP_NODE_CLASSES,
    TERMINAL_CLASS,
    TUNNEL_CLASS_INIT_FEEDBACK,
    TUNNEL_CLASS_LEFT_SR,
    TUNNEL_CLASS_LOOP_TUNNEL,
    TUNNEL_CLASS_LOOP_TUNNEL_CONDITION,
    TUNNEL_CLASS_RIGHT_SR,
    TUNNEL_DCO_CLASSES,
)
from ..flags import is_hidden_terminal, is_inverted_terminal
from ..models import ParsedLoopStructure
from ..utils import heap_color, safe_int, safe_text
from .base import extract_tunnel_mapping, frame_inner_node_uids
from .timed import timed_loop_parts


def _hidden_border_terminals(loop_elem: ET.Element) -> frozenset[str]:
    """The loop border-terminal KINDS (``"i"``/``"N"``/``"cond"``) the developer
    HID via Visible Items.

    Each border DCO's on-diagram terminal is an inner ``sRN`` ``<term>`` whose
    ``<objFlags>`` is hidden by ``is_hidden_terminal`` (the bit every node terminal
    uses; across the corpus every visible i/N/stop terminal has it clear, 537 i,
    438 N, 101 stop, while the hidden iteration terminals in issue #34's repro have
    it set); the DCO element (``loopIndexDCO`` etc.) does not carry it. Correlate
    by uid -- the sRN term's child ``<dco uid>`` equals the border DCO's own uid.
    ``.find`` on the loop's own ``diagramList`` never descends into a nested loop,
    so only THIS loop's border terminals are read.
    """
    # dco-uid -> that terminal's sRN-term objFlags (this loop's inner diagram).
    term_flags: dict[str, int] = {}
    diag = loop_elem.find("diagramList/SL__arrayElement[@class='diag']")
    node_list = diag.find("nodeList") if diag is not None else None
    if node_list is not None:
        for srn in node_list.findall("SL__arrayElement[@class='sRN']"):
            term_list = srn.find("termList")
            if term_list is None:
                continue
            for term in term_list.findall("SL__arrayElement[@class='term']"):
                dco = term.find("dco")
                if dco is not None and dco.get("uid"):
                    term_flags[dco.get("uid", "")] = safe_int(term.find("objFlags"))

    hidden: set[str] = set()
    for dco_class, kind in BORDER_DCO_KIND.items():
        dco = border_dco(loop_elem, dco_class)
        uid = dco.get("uid") if dco is not None else None
        if uid and is_hidden_terminal(term_flags.get(uid, 0)):
            hidden.add(kind)
    return frozenset(hidden)


def _wired_terminal_uids(root: ET.Element) -> set[str]:
    """Every terminal uid that appears as a ``<signal>`` endpoint anywhere on
    this VI's block diagram -- i.e. carries an external wire.

    Used to detect an INITIALIZED shift register: an lSR tunnel's outer
    terminal wired from outside the loop (a value feeding the register
    before the loop starts) vs. an uninitialized one (no such wire -- the
    register starts at its data type's default). Terminal uids are unique
    within a VI's BD, so a whole-document scan (rather than tracking the
    loop's specific enclosing diagram) is sufficient and simpler.
    """
    uids: set[str] = set()
    for elem in root.iter("SL__arrayElement"):
        if elem.get("class") != "signal":
            continue
        term_list = elem.find("termList")
        if term_list is None:
            continue
        for e in term_list.findall("SL__arrayElement"):
            u = e.get("uid")
            if u:
                uids.add(u)
    return uids


def _parse_hex_int(text: str | None) -> int | None:
    """Parse a 2-digit hex byte string (e.g. ``ParForNumStaticWorkers``'s
    ``"08"`` -> 8). None when absent, unparseable, or 0 (LabVIEW's "not
    configured" sentinel -- see ParsedLoopStructure.parallel_static_workers)."""
    if not text:
        return None
    try:
        value = int(text, 16)
    except ValueError:
        return None
    return value or None


def _annotate_sr_tunnels(
    tunnels: list[Tunnel],
    dco_class: str,
    dco: ET.Element,
    wired_uids: set[str],
) -> None:
    """Populate the structural (no-bits) shift-register fields on freshly
    extracted lSR/rSR tunnels in place -- see Tunnel.sr_initialized /
    Tunnel.sr_stack_depth. No-op for any other dco_class."""
    if dco_class == TUNNEL_CLASS_LEFT_SR:
        for t in tunnels:
            t.sr_initialized = t.outer_terminal_uid in wired_uids
    elif dco_class == TUNNEL_CLASS_RIGHT_SR:
        lsr_list = dco.find("lsrDCOList")
        depth = (
            len(lsr_list.findall("SL__arrayElement")) if lsr_list is not None else None
        )
        for t in tunnels:
            t.sr_stack_depth = depth


def _term_list_uids(dco: ET.Element) -> list[str]:
    return [
        uid
        for e in dco.findall("termList/SL__arrayElement")
        if (uid := e.get("uid"))
    ]


def _condition_terminals(term_list_elem: ET.Element) -> dict[str, str]:
    """Each Conditional loop tunnel's condition terminal, keyed by the tunnel's
    outer terminal uid. A Conditional ``lpTun`` names its condition dco in
    ``<LpTunConditionDCO uid>``; that dco is another border term of the same
    loop (``class="lpTunConditionDCO"``) whose termList is ``[inner, outer]``
    -- the inner face is the Boolean input wired inside the loop."""
    terms = term_list_elem.findall(f"SL__arrayElement[@class='{TERMINAL_CLASS}']")
    dcos = [dco for term in terms if (dco := term.find("dco")) is not None]
    condition_inner = {
        dco.get("uid"): terms[0]
        for dco in dcos
        if dco.get("class") == TUNNEL_CLASS_LOOP_TUNNEL_CONDITION
        and (terms := _term_list_uids(dco))
    }
    linked: dict[str, str] = {}
    for dco in dcos:
        ref = dco.find("LpTunConditionDCO")
        if dco.get("class") != TUNNEL_CLASS_LOOP_TUNNEL or ref is None:
            continue
        inner = condition_inner.get(ref.get("uid"))
        terms = _term_list_uids(dco)
        if inner is not None and terms:
            linked[terms[-1]] = inner
    return linked


def extract_loops(root: ET.Element) -> list[ParsedLoopStructure]:
    """Extract loop structures (while, for) with tunnel mappings.

    Loops in LabVIEW have:
    - Boundary terminals on the loop border
    - Tunnels that connect outer terminals to inner terminals
    - An inner diagram containing operations

    The tunnel mappings are found in the terminal's dco:
    - dco class="lSR" (left shift register): input tunnel
    - dco class="rSR" (right shift register): output tunnel
    - dco class="lpTun" (loop tunnel): simple pass-through
    - dco class="lMax": the For-loop N (iteration-count) INPUT terminal
      (loopLimitDCO) — NOT an aggregation output; the indexing/accumulator
      output is an lpTun (see Tunnel.mode)
    - The dco's termList contains [inner_uid, outer_uid]

    Args:
        root: XML root element

    Returns:
        List of ParsedLoopStructure with tunnel mappings
    """
    loops: list[ParsedLoopStructure] = []
    # Computed once per VI (terminal uids are unique within a BD) -- see
    # _wired_terminal_uids docstring.
    wired_uids = _wired_terminal_uids(root)

    for loop_class in LOOP_NODE_CLASSES:
        for loop_elem in root.findall(f".//*[@class='{loop_class}']"):
            loop_uid = loop_elem.get("uid")
            if not loop_uid:
                continue

            boundary_terminals: list[str] = []
            tunnels: list[Tunnel] = []
            inner_diagram_uid: str | None = None
            inner_node_uids: list[str] = []
            bg_color: str | None = None

            # A For loop defines its right shift registers once, in
            # ``srDCOList``; the loop's termList terminal for one holds only a
            # ``<dco uid=.../>`` reference to that entry.
            right_sr_defs = {
                entry.get("uid"): entry
                for entry in loop_elem.findall(
                    f"srDCOList/SL__arrayElement[@class='{TUNNEL_CLASS_RIGHT_SR}']"
                )
            }

            # Find boundary terminals in the loop's termList
            term_list_elem = loop_elem.find("termList")
            if term_list_elem is not None:
                for term_elem in term_list_elem.findall(
                    f"SL__arrayElement[@class='{TERMINAL_CLASS}']"
                ):
                    term_uid = term_elem.get("uid")
                    if term_uid:
                        boundary_terminals.append(term_uid)

                    # Check for tunnel dco inside this terminal
                    dco = term_elem.find("dco")
                    if dco is not None and not dco.get("class"):
                        dco = right_sr_defs.pop(dco.get("uid"), dco)
                    if dco is not None:
                        dco_class = dco.get("class", "")
                        if dco_class in TUNNEL_DCO_CLASSES:
                            new_tunnels = extract_tunnel_mapping(dco, dco_class)
                            _annotate_sr_tunnels(
                                new_tunnels, dco_class, dco, wired_uids
                            )
                            tunnels.extend(new_tunnels)
                        # A Feedback Node's initializer terminal, "moved one
                        # loop out" (LabVIEW's own menu item) from the node's
                        # icon onto THIS loop's border -- linked to its
                        # Feedback Node's write/slave side via <rsrDCO>, the
                        # same cross-reference field a shift register's own
                        # lSR->rSR link uses (see parser.node_types.
                        # FeedbackNode). It's still just a wireable INPUT
                        # terminal on the loop border -- a Tunnel like any
                        # other -- EXCEPT there's no real inner-face uid to
                        # pair it with: the actual consumer is the Feedback
                        # Node's own slave terminal (already modeled, and
                        # registering ITS uid again here would collide with
                        # its own term_lookup entry). A synthetic inner uid
                        # (never referenced by any real wire) gets this
                        # terminal a normal TunnelTerminal/type/color through
                        # the existing machinery with no collision risk.
                        elif dco_class == TUNNEL_CLASS_INIT_FEEDBACK and term_uid:
                            link = dco.find("rsrDCO")
                            link_uid = link.get("uid") if link is not None else None
                            tunnels.append(
                                Tunnel(
                                    outer_terminal_uid=term_uid,
                                    inner_terminal_uid=f"{term_uid}$initFeedbackInner",
                                    tunnel_type=TUNNEL_CLASS_INIT_FEEDBACK,
                                    feedback_link_uid=link_uid,
                                )
                            )
                        # A while-loop serializes the RIGHT shift register
                        # NESTED inside the LEFT one (``<rsrDCO class="rSR">``),
                        # not as its own term the way a for-loop does. Extract
                        # the nested rSR too, else the right register's
                        # terminal, border glyph, and wire type never exist —
                        # only the left border renders (task #96). A for-loop's
                        # lSR carries an EMPTY ``<rsrDCO uid=.../>`` ref (no
                        # class, no termList) whose rSR is a standalone term, so
                        # this adds nothing there and never double-counts.
                        if dco_class == TUNNEL_CLASS_LEFT_SR:
                            rsr = dco.find("rsrDCO")
                            if rsr is not None and (
                                rsr.get("class") == TUNNEL_CLASS_RIGHT_SR
                            ):
                                new_rsr_tunnels = extract_tunnel_mapping(
                                    rsr, TUNNEL_CLASS_RIGHT_SR
                                )
                                _annotate_sr_tunnels(
                                    new_rsr_tunnels,
                                    TUNNEL_CLASS_RIGHT_SR,
                                    rsr,
                                    wired_uids,
                                )
                                tunnels.extend(new_rsr_tunnels)

            # Find inner diagram
            diag_list = loop_elem.find("diagramList")
            if diag_list is not None:
                inner_diag = diag_list.find("SL__arrayElement[@class='diag']")
                if inner_diag is not None:
                    inner_diagram_uid = inner_diag.get("uid")
                    bg_color = heap_color(inner_diag.findtext("bgColor"))

                    # Operations inside the inner diagram (direct only, not
                    # recursing into nested case/loop nodeLists) -- same
                    # nodeList-plus-structure-zPlaneList union case.py/
                    # sequence.py already use. A nested FLAT SEQUENCE is
                    # listed by LabVIEW ONLY in zPlaneList, never nodeList
                    # (see frame_inner_node_uids's own docstring); without
                    # the union, that flat sequence's own node.parent is
                    # never stamped to this loop, so it (and everything
                    # inside it) is treated as a ROOT-level structure in the
                    # render paint-order tree -- correctly POSITIONED (its
                    # absolute bounds still thread through the real nesting)
                    # but painted in the wrong z-slot, so the loop's own
                    # opaque background (painted later, as a "sibling") can
                    # cover its entire contents (#107's real cause: not a
                    # missing FPGA node type, a pre-existing gap any nested
                    # flat sequence inside a loop hits).
                    inner_node_uids.extend(frame_inner_node_uids(inner_diag))

            # caseSel tunnels are extracted by the case parser (case.py),
            # not the loop parser — they belong to the case structure.

            # Pair shift registers (lSR <-> rSR)
            _pair_shift_registers(tunnels)

            if term_list_elem is not None:
                conditions = _condition_terminals(term_list_elem)
                for t in tunnels:
                    t.condition_terminal_uid = conditions.get(t.outer_terminal_uid)

            # Find stop condition terminal for while loops (class="lTst")
            stop_condition_uid: str | None = None
            stop_condition_inverted = False
            loop_test_dco = border_dco(loop_elem, "lTst")
            if loop_test_dco is not None:
                # The termList inside has the terminal receiving the stop boolean
                term_list = loop_test_dco.find("termList")
                if term_list is not None:
                    first_term = term_list.find("SL__arrayElement")
                    if first_term is not None:
                        stop_condition_uid = first_term.get("uid")

                # loopTestDCO's own <objFlags> bit 16 encodes the conditional
                # terminal's polarity (Stop-if-True vs Continue-if-True).
                # Data evidence (.tmp/task19_findings.md): bit 16 SET means
                # Stop-if-True (the common case: e.g. a standard "Stop
                # Button" control wired straight in), bit 16 CLEAR means
                # Continue-if-True. This is the opposite sense of
                # TERMINAL_DCO_INVERTED's meaning for cpdArith terminals.
                dco_flags_elem = loop_test_dco.find("objFlags")
                stop_condition_inverted = not is_inverted_terminal(
                    safe_int(dco_flags_elem)
                )

            iteration_uid: str | None = None
            iteration_dco = border_dco(loop_elem, "lCnt")
            if iteration_dco is not None:
                iteration_uids = _term_list_uids(iteration_dco)
                iteration_uid = iteration_uids[0] if iteration_uids else None

            # For-loop parallelism ("Configure Parallelism..."): a direct
            # child <ParForWorkers uid=.../> of the forLoop element itself
            # (never present on a while loop). <ParForIndexDistribution> is
            # deliberately not modeled -- "00" in every corpus occurrence.
            parallel = loop_elem.find("ParForWorkers") is not None
            parallel_static_workers = _parse_hex_int(
                safe_text(loop_elem.find("ParForNumStaticWorkers"))
            )

            loop_kind = LoopKind(loop_class)
            diagram_count = (
                len(diag_list.findall("SL__arrayElement[@class='diag']"))
                if diag_list is not None
                else 0
            )
            loops.append(
                ParsedLoopStructure(
                    uid=loop_uid,
                    loop_type=loop_kind,
                    boundary_terminal_uids=boundary_terminals,
                    tunnels=tunnels,
                    inner_diagram_uid=inner_diagram_uid,
                    inner_node_uids=inner_node_uids,
                    stop_condition_terminal_uid=stop_condition_uid,
                    stop_condition_inverted=stop_condition_inverted,
                    iteration_terminal_uid=iteration_uid,
                    parallel=parallel,
                    parallel_static_workers=parallel_static_workers,
                    hidden_border_terminals=_hidden_border_terminals(loop_elem),
                    bg_color=bg_color,
                    timing=(
                        timed_loop_parts(loop_elem)
                        if loop_kind is LoopKind.TIMED
                        else None
                    ),
                    diagram_count=diagram_count,
                )
            )

    return loops


def _pair_shift_registers(tunnels: list[Tunnel]) -> None:
    """Pair lSR and rSR tunnels that belong together.

    Shift registers in LabVIEW come in pairs:
    - lSR (left) receives initial value and provides value to loop body
    - rSR (right) receives updated value from loop body

    We pair them by matching inner terminal UIDs that appear to be related.
    In practice, the pairing is determined by position in the termList.

    Args:
        tunnels: List of tunnel mappings to modify in place
    """
    lsr_tunnels = [t for t in tunnels if t.tunnel_type == "lSR"]
    rsr_tunnels = [t for t in tunnels if t.tunnel_type == "rSR"]

    # Simple pairing by order (first lSR pairs with first rSR)
    for i, lsr in enumerate(lsr_tunnels):
        if i < len(rsr_tunnels):
            rsr = rsr_tunnels[i]
            lsr.paired_terminal_uid = rsr.outer_terminal_uid
            rsr.paired_terminal_uid = lsr.outer_terminal_uid
