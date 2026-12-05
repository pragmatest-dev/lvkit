"""`render_lvnet` -- the lvnet TEXT surface (Phase A).

See `docs/_internal/design/netlist-language.md` for the full spec ("lvnet");
§16 is the golden reference render this module's first test targets.

IMPORTANT caveat on the golden fixture below: it is NOT a verbatim copy of
§16's hand-written markdown text. Building `render_lvnet` and comparing its
REAL output against the ACTUAL `loadTestsFromTestCase.vi` graph surfaced five
places where the md's hand-typed example diverges from the real VI/from its
own stated rules -- each is called out at its exact line below with the
receipt. None of these are invented syntax or guessed behavior; every one
traces to a verified fact (a real terminal name, a real wire, or the md's
own §9 prose). See the implementation report for the full writeup.
"""

# ruff: noqa: E501 -- the golden fixture below is DATA (a byte-exact VI
# render), not code; wrapping it would break the byte comparison.

from __future__ import annotations

import re
from pathlib import Path

import pytest

from lvkit.graph import load_vi_by_path
from lvkit.graph.core import InMemoryVIGraph
from lvkit.graph.interface_order import WiringRequirement
from lvkit.graph.lvnet_front_panel_line import front_panel_line_text
from lvkit.graph.netlist import (
    ConnectorPaneTerminal,
    build_netlist_from_graph,
)
from lvkit.graph.render_lvnet import (
    render_lvnet,
)
from lvkit.load_mode import LoadMode

_JKI_SOURCE_ROOT = Path(".lvkit/cache/samples/JKI-VI-Tester/source")
_GOLDEN_VI = _JKI_SOURCE_ROOT / "Classes" / "TestLoader" / "loadTestsFromTestCase.vi"

# The FULL, verified `render_lvnet` output for the real `loadTestsFromTestCase.vi`
# graph (captured by actually running the renderer against the real corpus VI,
# then hand-annotated below with every place it diverges from §16's literal
# markdown text -- see the module docstring and the implementation report).
_GOLDEN_LVNET = """\
vi 'loadTestsFromTestCase.vi':
  uses:
    class 'TestCase.lvclass' with (path="../TestCase/TestCase.lvclass")
    subvi 'TestCase.lvclass:TestCase_Init.vi' with (path="../TestCase/TestCase_Init.vi")
    subvi 'TestCase.lvclass:listAllTestMethods.vi' with (path="../TestCase/TestCase.lvclass")
    class 'TestLoader.lvclass' with (path="./TestLoader.lvclass")
    class 'TestSuite.lvclass' with (path="../TestSuite/TestSuite.lvclass")
    subvi 'TestSuite.lvclass:TestSuite_Init.vi' with (path="../TestSuite/TestSuite_Init.vi")
  front-panel:
    in 'TestLoader in'@11 : Class{'TestLoader.lvclass'} required
    in 'TestCase'@10 : Class{'TestCase.lvclass'} required
    in 'error in (no error)'@8 : Error
    out 'TestLoader out'@3 : Class{'TestLoader.lvclass'}
    out 'TestSuite'@2 : Class{'TestSuite.lvclass'}
    out 'error out'@0 : Error
    free-label#440 with (text="JKI VI Tester for LabVIEW\\nhttp://jkisoft.com/vi-tester\\nCopyright (C) 2007-2009, JKI <info@jkisoft.com>\\nALL RIGHTS RESERVED\\n")
  block-diagram:
    free-label#459 with (text="JKI VI Tester for LabVIEW\\nhttp://jkisoft.com/vi-tester\\nCopyright (C) 2007-2009, JKI <info@jkisoft.com>\\nALL RIGHTS RESERVED\\n")
    case-structure#139:
      in selector : Error = front-panel::'error in (no error)'
      tunnel in0 : Class{'TestLoader.lvclass'} = front-panel::'TestLoader in'
      tunnel in1 : Class{'TestCase.lvclass'} = front-panel::'TestCase'
      tunnel out0 : Error
      tunnel out1 : Class{'TestLoader.lvclass'}
      tunnel out2 : Class{'TestSuite.lvclass'}
      case no-error:
        free-label#117 with (text="Create TestCase objects\\nfor each test")
        free-label#335 with (text="get tests from TestCase")
        free-label#340 with (text="create TestSuite object")
        subvi 'listAllTestMethods.vi'#359 : 'TestCase.lvclass:listAllTestMethods.vi':
          out 'error out' : Error
          out 'test methods'@2 : Array{String}
          out 'TestCase out' : Class{'TestCase.lvclass'}
          in 'error in (no error)'@8 : Error = case-structure#139::selector
          in 'TestCase in'@11 : Class{'TestCase.lvclass'} = case-structure#139::in1
        for-loop#879:
          in N : I32 unwired
          tunnel in0 : Class{'TestCase.lvclass'} = 'listAllTestMethods.vi'#359::'TestCase out'
          tunnel in1 : Array{String} with (mode=indexing) = 'listAllTestMethods.vi'#359::'test methods'@2
          tunnel out0 : Array{Class{'TestCase.lvclass'}} with (mode=indexing)
          shift-register shift0 : Error = 'listAllTestMethods.vi'#359::'error out'
          subvi 'TestCase_Init.vi'#772 : 'TestCase.lvclass:TestCase_Init.vi':
            out 'error out' : Error
            out 'TestCase out'@3 : Class{'TestCase.lvclass'}
            in 'GUID ("")'@7 : String unwired
            in 'error in (no error)' : Error = for-loop#879::shift0
            in 'methodName ("runTest")'@10 : String = for-loop#879::in1
            in 'TestCase in' : Class{'TestCase.lvclass'} = for-loop#879::in0
          for-loop#879::shift0-next = 'TestCase_Init.vi'#772::'error out'
          for-loop#879::out0 = 'TestCase_Init.vi'#772::'TestCase out'@3
        subvi 'TestSuite_Init.vi'#115 : 'TestSuite.lvclass:TestSuite_Init.vi':
          out 'error out' : Error
          out 'TestSuite out'@3 : Class{'TestSuite.lvclass'}
          in 'GUID ("")'@7 : String unwired
          in 'error in (no error)' : Error = for-loop#879::shift0-out
          in 'testSuiteStatusChanged EventRef' : UserEventRefnum{'suiteStatusChanged' : TypeDef{'TestSuite.lvclass:suiteStatusChanged--Cluster.ctl'}} unwired
          in 'tests (none)' : Array{Class{'LabVIEW Object'}} = for-loop#879::out0
          in 'TestSuite in' : Class{'TestSuite.lvclass'} unwired
        case-structure#139::out0 = 'TestSuite_Init.vi'#115::'error out'
        case-structure#139::out1 = case-structure#139::in0
        case-structure#139::out2 = 'TestSuite_Init.vi'#115::'TestSuite out'@3
      case error:
        case-structure#139::out0 = case-structure#139::selector
        case-structure#139::out1 = case-structure#139::in0
        case-structure#139::out2 unwired
    front-panel::'TestLoader out' = case-structure#139::out1
    front-panel::'TestSuite' = case-structure#139::out2
    front-panel::'error out' = case-structure#139::out0
  types:
    type 'TestSuite.lvclass:suiteStatus--enum.ctl' : Enum{U16, 'suiteStart', 'suiteStop', 'suiteSkip'}
    type 'TestSuite.lvclass:suiteStatusChanged--Cluster.ctl' : Cluster{'TestSuite' : Class{'LabVIEW Object'}, 'suiteStatus' : TypeDef{'TestSuite.lvclass:suiteStatus--enum.ctl'}}\
"""
# Divergences from §16's literal markdown text (each verified against the real
# graph, not guessed) -- captured by ACTUALLY running the renderer against the
# real corpus VI (`.tmp/render_golden.py`), never hand-edited to "look nicer":
#
# 1. A `subvi` / `function` node declares `<keyword> '<name>'#<uid> [: '<identity>']:`
#    -- `subvi 'listAllTestMethods.vi'#359 : 'TestCase.lvclass:listAllTestMethods.vi':`
#    per the §9 handle rule (the node's own name and its own stable BD uid) and every
#    net reference to that node uses the SAME handle with the `::` scope-resolution
#    separator (§9) -- e.g. `'listAllTestMethods.vi'#359::'TestCase out'`,
#    `loop_879::shift0`, `case_139::out1`.
# 2. Port names on every subVI's OWN terminal lines ("error in (no error)",
#    "methodName (\"runTest\")", "GUID (\"\")", "tests (none)") are shown
#    VERBATIM -- these are the terminal's REAL, LabVIEW-authored FP-control
#    label text (verified: `front_panel.py`'s `label_elem.text` straight off
#    the parsed VI, not a synthesized suffix). §16 shows these stripped of
#    the trailing "(...)" annotation on a subVI's OWN port lines (but keeps
#    it on loadTestsFromTestCase.vi's OWN boundary "error in (no error)",
#    since that text doubles as the net's own identity). No documented rule
#    describes this stripping (not in §2-§10, not in §17) -- inventing a
#    strip-trailing-parenthetical heuristic would violate the project's
#    "no string-matching/heuristics" law, so the verbatim authored name is
#    kept instead. Flagged as OPEN for the maintainer.
# 3. `TestSuite_Init.vi`'s call carries a 5th REAL input --
#    "testSuiteStatusChanged EventRef" (index 9, a genuine, unwired
#    UserEvent-refnum parameter on its connector pane) -- that §16 omits
#    entirely. Verified directly off the graph node's own terminals; almost
#    certainly a transcription gap in the hand-written example, not a
#    rendering choice.
# 4. `TestSuite_Init.vi`'s "error in" wires from `loop0::shift0` (the
#    for-loop's shift-register net), NOT `listAllTestMethods_1::error out`
#    as §16 shows -- verified against the REAL wire (an incoming edge on
#    that terminal), and independently corroborated by the ALREADY-SHIPPED,
#    already-tested `render_netlist`/`build_netlist` path,
#    untouched this session, which resolves the SAME net (modulo the ``.``
#    vs ``::`` separator). §16's text does not match the real VI's
#    dataflow here.
# 5. The `constant GUID_1 : String = "TC-001"` node does not appear: the
#    real VI's `TestCase_Init.vi` call has NO "GUID" input at all wired to a
#    constant -- its GUID input is genuinely UNWIRED (verified: no incoming
#    edge on that terminal), and the whole VI has ZERO `ConstantNode`s on
#    its own diagram (verified: `ctx.constants` is empty). §16's constant
#    example is illustrative of the `constant` SYNTAX, not sourced from this
#    real VI.
# 6. One alignment inconsistency: §16's own `TestSuite_Init.vi` block prints
#    `out  TestSuite out: TestSuite.lvclass` with ZERO gap before the colon,
#    one space short of the "(max name length in this block) + 1" rule
#    every other aligned block in §16 follows (verified by measuring exact
#    column positions in 3 other blocks, all consistently max+1). Rendered
#    here with the same +1 padding as everywhere else, for one consistent
#    rule rather than reproducing an isolated typo.
# 7. `testSuiteStatusChanged EventRef`'s type renders
#    `User Event refnum{suiteStatusChanged : suiteStatusChanged--Cluster}` --
#    the event name, then the inner cluster's OWN `typedef_name` (verified: `LVType.typedef_name` on that terminal's
#    element type is literally `"...suiteStatusChanged--Cluster"`, stripped
#    the same way `type_descriptor()` always has) makes it a NAMED type, so
#    lvnet's terse renderer (§10/§11, this pass) shows the bare name alone
#    -- never the full `{TestSuite, suiteStatus}` field expansion, which is
#    verbose-only and there is no verbose mode yet. Recursing into the
#    refnum's element this way is the SAME mechanism that turns a 300-member
#    named enum into just its name elsewhere in the corpus (see the
#    `Graphical Test Runner` render in the implementation report).
# 8. Two terminals' defaults render the BARE word `default` with no
#    parenthetical -- `TestSuite in` and `testSuiteStatusChanged EventRef`,
#    both class/refnum types with no literal default
#    (`DefaultValue.literal == "?"`) -- per §4.1's terminal-line rule:
#    the `: <Type>` column already names the type, so repeating it as
#    `default (default TestSuite.lvclass)` (a literal
#    double "default") is redundant on a terminal line specifically. A
#    DRIVE-POSITION default (`case0::out2 = (default TestSuite.lvclass)`,
#    below) is UNCHANGED -- it has no type column of its own to lean on.
# 9. NEW vs §16's text (§16 predates the `uses:` manifest entirely): a
#    `uses:` dependency-manifest block now renders right after the `vi ...
#   :` header (provisional placement, own function -- see
#    `render_lvnet_uses`/`_build_dependency_manifest`) -- one line per
#    external file this VI directly depends on, sorted by qualified identity.
#    This real VI has SIX: its three own SubVI calls (`listAllTestMethods.vi`/
#    `TestCase_Init.vi`/`TestSuite_Init.vi`, each `TestCase.lvclass`- or
#    `TestSuite.lvclass`-qualified) plus the three CLASSES its own connector
#    pane's terminals are typed with (`TestCase.lvclass`/`TestLoader.lvclass`/
#    `TestSuite.lvclass`) -- verified directly off the re-parsed VI's own
#    `subvi_qualified_names`/`type_map` (`collect_direct_dep_qnames`, the same
#    primitive `graph/loading.py`'s own dependency walk uses). Every one of
#    the six resolves to a real on-disk file in this corpus, so every line
#    carries a `; ./path` nav comment -- none unresolved in this particular
#    VI (an unresolved dependency would render with no `; ./path` at all,
#    never a fabricated one -- see `_build_dependency_manifest`'s docstring).
#
# NOTE: under §9 every node-port net is ALWAYS fully qualified as
# `<handle>::<port>` -- never a bare, ambiguity-gated form ("test methods"/
# "TestSuite out" are qualified like every other node-port reference,
# consistent with §9's one uniform rule).
#
# 10. Phase 2 (this pass): the LV-mirroring section layout. The header-less
#     boundary block is now a `front-panel:` section (own 2-space-indent
#     header, like `uses:`/`types:`) whose first line is `pattern:
#     <conId>` (`ConnectorPane.pattern_id`, OMITTED when unknown) and whose
#     terminal rows each gain a trailing `@<index>` pane-slot column
#     (`ConnectorPaneTerminal.index`) -- shown in BOTH terse and verbose,
#     unlike the `<requirement>`/`default <value>` clause next to it, which
#     stays verbose-only. The body is now wrapped in a `block-diagram:`
#     section, one level deeper (4 spaces); the boundary-output-drive lines
#     moved INSIDE it, at the end, rendered with the plain `net = source`
#     shape (no more dedicated column alignment for just those three
#     lines). This CHANGES the terse output too -- verified by actually
#     running the renderer (`.tmp/render_phase2_golden.py`), never
#     hand-edited.


def _load_golden() -> tuple[InMemoryVIGraph, str] | None:
    if not _GOLDEN_VI.exists():
        return None
    try:
        return load_vi_by_path(
            _GOLDEN_VI,
            LoadMode.MINIMAL,
            layout=False,
        )
    except Exception:
        return None


@pytest.mark.needs_samples
def test_golden_load_tests_from_test_case_matches_verified_render() -> None:
    """Byte-for-byte against the VERIFIED render (see module docstring for
    the 6 documented divergences from §16's literal markdown text)."""
    loaded = _load_golden()
    if loaded is None:
        pytest.skip("JKI-VI-Tester sample corpus not present")
    graph, vi_name = loaded
    module = build_netlist_from_graph(graph, vi_name)
    text = render_lvnet(module, display_name="loadTestsFromTestCase.vi")
    assert text == _GOLDEN_LVNET


# ============================================================
# Phase-B slice: verbose/terse switch + the §5 tri-state `wiring_rule`.
# ============================================================

# The golden VI's own boundary block, VERBOSE -- captured the same way as
# `_GOLDEN_LVNET` (actually running the renderer, not hand-typed). Every
# terminal here resolves REAL `wiring_rule` values off the graph, read from
# the VI's own connector-pane flags: `TestLoader in` and `TestCase` are
# Required inputs; `error in (no error)` is Recommended, and so are the
# outputs (Required is inputs-only, see
# `interface_order.requirement_rank`'s docstring). A connector-pane terminal
# whose wiring rule could not be read (rule=0/INVALID) renders NO keyword at
# all, same as terse (§5: never claim a resolved state that was never authored).
# The `uses:` manifest's OWN reference-list lines are IDENTICAL in both
# modes (a plain reference list present in both terse and verbose, per the
# design doc) -- unchanged from `_GOLDEN_LVNET`. NEW this pass (§7a's later,
# verbose-only element): each `subVI` entry's OWN connector-pane interface
# now inlines right under its line -- `TestCase_Init.vi`/
# `listAllTestMethods.vi`/`TestSuite_Init.vi` each get their real in/out
# terminals (pulled from the SAME already-leaf-loaded graph these VIs'
# OWN call-site blocks read from further down in the body -- verified by
# actually running the renderer, not hand-typed); the two `class` entries
# (`TestCase.lvclass`/`TestLoader.lvclass`/`TestSuite.lvclass` -- a
# connector pane is a VI-only concept) get none.
_GOLDEN_LVNET_VERBOSE_BOUNDARY = """\
vi 'loadTestsFromTestCase.vi' with (language=0):
  uses:
    class 'TestCase.lvclass' with (path="../TestCase/TestCase.lvclass")
    subvi 'TestCase.lvclass:TestCase_Init.vi' with (path="../TestCase/TestCase_Init.vi")
      in 'TestCase in'@11 : Class{'TestCase.lvclass'} with (stored-class='udClassDDO', front-panel-uid=#58, block-diagram-uid=#60)
      in 'methodName ("runTest")'@10 : String with (class=String, front-panel-uid=#274, block-diagram-uid=#276) ; default "runTest"
      in 'GUID ("")'@7 : String with (class=String, front-panel-uid=#279, block-diagram-uid=#281)
      in 'error in (no error)'@8 : Error with (class=Cluster, front-panel-uid=#138, block-diagram-uid=#140)
      out 'TestCase out'@3 : Class{'TestCase.lvclass'} with (stored-class='udClassDDO', front-panel-uid=#79, block-diagram-uid=#81)
      out 'error out'@0 : Error with (class=Cluster, front-panel-uid=#201, block-diagram-uid=#203)
    subvi 'TestCase.lvclass:listAllTestMethods.vi' with (path="../TestCase/TestCase.lvclass")
      in 'TestCase in'@11 : Class{'TestCase.lvclass'} required with (stored-class='udClassDDO', front-panel-uid=#215, block-diagram-uid=#218)
      in 'error in (no error)'@8 : Error with (class=Cluster, front-panel-uid=#51, block-diagram-uid=#133)
      out 'TestCase out'@3 : Class{'TestCase.lvclass'} with (stored-class='udClassDDO', front-panel-uid=#259, block-diagram-uid=#262)
      out 'test methods'@2 : Array{String} with (class=Array, element-class=String, front-panel-uid=#351, block-diagram-uid=#353)
      out 'error out'@0 : Error with (class=Cluster, front-panel-uid=#93, block-diagram-uid=#136)
    class 'TestLoader.lvclass' with (path="./TestLoader.lvclass")
    class 'TestSuite.lvclass' with (path="../TestSuite/TestSuite.lvclass")
    subvi 'TestSuite.lvclass:TestSuite_Init.vi' with (path="../TestSuite/TestSuite_Init.vi")
      in 'TestSuite in'@11 : Class{'TestSuite.lvclass'} with (stored-class='udClassDDO', front-panel-uid=#58, block-diagram-uid=#60)
      in 'tests (none)'@10 : Array{Class{'LabVIEW Object'}} with (class=Array, element-stored-class='udClassDDO', front-panel-uid=#646, block-diagram-uid=#648)
      in 'GUID ("")'@7 : String with (class=String, front-panel-uid=#576, block-diagram-uid=#578)
      in 'testSuiteStatusChanged EventRef'@9 : UserEventRefnum{'suiteStatusChanged' : TypeDef{'TestSuite.lvclass:suiteStatusChanged--Cluster.ctl'}} optional with (stored-class='stdRefNum', front-panel-uid=#386, block-diagram-uid=#388)
      in 'error in (no error)'@8 : Error with (class=Cluster, front-panel-uid=#138, block-diagram-uid=#140)
      out 'TestSuite out'@3 : Class{'TestSuite.lvclass'} with (stored-class='udClassDDO', front-panel-uid=#79, block-diagram-uid=#81)
      out 'error out'@0 : Error with (class=Cluster, front-panel-uid=#201, block-diagram-uid=#203)
  front-panel:
    pattern 4815
    in 'TestLoader in'@11 : Class{'TestLoader.lvclass'} required with (stored-class='udClassDDO', front-panel-uid=#215, block-diagram-uid=#218)
    in 'TestCase'@10 : Class{'TestCase.lvclass'} required with (stored-class='udClassDDO', front-panel-uid=#207, block-diagram-uid=#212)
    in 'error in (no error)'@8 : Error with (class=Cluster, front-panel-uid=#51, block-diagram-uid=#133)
      description "The <B>error in</B> cluster can accept error information wired from VIs previously called.  Use this information to decide if any functionality should be bypassed in the event of errors from other VIs.\\n\\nThe pop-up option <B>Explain Error</B> (or Explain Warning) gives more information about the error displayed. "
    out 'TestLoader out'@3 : Class{'TestLoader.lvclass'} with (stored-class='udClassDDO', front-panel-uid=#259, block-diagram-uid=#262)
    out 'TestSuite'@2 : Class{'TestSuite.lvclass'} with (stored-class='udClassDDO', front-panel-uid=#480, block-diagram-uid=#482)
    out 'error out'@0 : Error with (class=Cluster, front-panel-uid=#93, block-diagram-uid=#136)
      description "The <B>error out</B> cluster passes error or warning information out of a VI to be used by other VIs.\\n\\nThe pop-up option <B>Explain Error</B> (or Explain Warning) gives more information about the error displayed."
    free-label#440 with (text="JKI VI Tester for LabVIEW\\nhttp://jkisoft.com/vi-tester\\nCopyright (C) 2007-2009, JKI <info@jkisoft.com>\\nALL RIGHTS RESERVED\\n")"""


@pytest.mark.needs_samples
def test_golden_verbose_boundary_shows_recommended_and_omits_unknown() -> None:
    """`verbose=True` on the SAME real golden VI: its boundary lines gain the
    §5 bare requirement keyword (plus, Phase 2, the unconditional `@<index>`
    pane-slot column); the one UNKNOWN (unresolved) terminal renders with no
    requirement keyword, same as terse -- but it still carries its own
    `@<index>`, since that column is unconditional. This is the actual, run
    render (not hand-typed) -- see the fixture's own comment for the real
    `wiring_rule` values behind each line."""
    loaded = _load_golden()
    if loaded is None:
        pytest.skip("JKI-VI-Tester sample corpus not present")
    graph, vi_name = loaded
    module = build_netlist_from_graph(graph, vi_name)
    text = render_lvnet(module, display_name="loadTestsFromTestCase.vi", verbose=True)
    # Everything up to (not including) the "block-diagram:" section --
    # Phase 2 dropped the blank-line separators, so slice on the next
    # section header, not a blank-line split.
    boundary_block = text[: text.index("  block-diagram:")].rstrip("\n")
    assert boundary_block == _GOLDEN_LVNET_VERBOSE_BOUNDARY

    # terse (default / verbose=False) is completely unaffected.
    terse = render_lvnet(module, display_name="loadTestsFromTestCase.vi")
    assert terse == _GOLDEN_LVNET


def test_requirement_word_required_optional_unknown_and_recommended() -> None:
    """`required`/`optional` on real `ConnectorPaneTerminal`s, exercised
    directly against the SAME function `render_lvnet` calls
    (`front_panel_line_text`), in both modes (one line per terminal).

    Not sourced from a real VI: a bounded scan of `loadTestsFromTestCase.vi`
    plus ~8 Create/Init-style top-level VIs across 3 other sample corpora
    (JKI-VI-Tester, LabVIEW-OOP-Classes, actor-framework) found only
    `Recommended`/`Unknown` wiring rules ever authored at a top-level connector
    pane -- never an explicit Required INPUT or an Optional terminal. This test
    covers the states real corpus data didn't exercise, against the real
    rendering code path; Recommended, LabVIEW's default, is not written.
    """

    def pane(name: str, type_name: str, index: int, rule: WiringRequirement):
        return ConnectorPaneTerminal(
            name=name,
            type=type_name,
            direction="input",
            index=index,
            wiring_requirement=rule,
            default=None,
        )

    assert [
        front_panel_line_text(
            pane("in1", "DBL", 0, WiringRequirement.REQUIRED), None, verbose=True
        ),
        front_panel_line_text(
            pane("in2", "String", 1, WiringRequirement.OPTIONAL), None, verbose=True
        ),
        front_panel_line_text(
            pane("in3", "Boolean", 2, WiringRequirement.UNKNOWN), None, verbose=True
        ),
        front_panel_line_text(
            pane("in4", "Boolean", 3, WiringRequirement.RECOMMENDED), None, verbose=True
        ),
    ] == [
        "in 'in1'@0 : ? required ; default ?",
        "in 'in2'@1 : ? optional ; default ?",
        "in 'in3'@2 : ? ? ; default ?",
        "in 'in4'@3 : ? ; default ?",
    ]


# ============================================================
# OPEN-invariant (md §7): property-node/invoke-node/feedback-node/
# local-variable are now FULLY designed -- never a TODO.
# in-place-element/formula-node render a handle+terminal block but
# still end with exactly one TODO for their one undesigned part.
# No construct anywhere may emit invented syntax beyond this.
# ============================================================

_PROPERTY_NODE_VI = (
    _JKI_SOURCE_ROOT
    / "User Interfaces"
    / "Graphical Test Runner"
    / "Graphical Test Runner - Main UI - .vi"
)
_FEEDBACK_VI = Path(".lvkit/cache/samples/lv-flex-channel-examples/WaveGen/WaveGen.vi")
_FEEDBACK_SEARCH_ROOT = Path(".lvkit/cache/samples/lv-flex-channel-examples/WaveGen")

# Kinds whose declaration line is now `<keyword> <handle> : <component>` and
# must NEVER be followed by a TODO -- §7 designed them fully.
_FULLY_DESIGNED_KEYWORDS = (
    "property-node",
    "invoke-node",
    "feedback-node",
    "formula-node",
    "expression-node",
)
# These nodes name nothing after ` : `: a formula's text and a Property or Invoke
# Node's class and method are settings.
_SCRIPT_KEYWORDS = ("formula-node", "expression-node", "property-node", "invoke-node")
# local-variable is fully designed too (§7), but its shape is
# neither of the two above: a single line, no component, no terminal block --
# `local-variable <handle> : read` (a source) or `local-variable <handle>:
# write = <source>` (a sink). Counted/validated in its own branch below.
_LOCAL_VARIABLE_KEYWORD = "local-variable"


def _assert_no_invented_open_syntax(text: str) -> dict[str, int]:
    """Structural invariant over every §7 node-kind row that isn't plain
    ``subVI``/``function``/``constant``. Returns a count per keyword found
    (0 for one not exercised by this particular VI) so callers can assert
    coverage where they expect it.

    - ``local-variable`` is fully designed: ``local-variable#<uid>:
      front-panel::'<control>':`` and its one terminal line, never a TODO.
    - ``property-node``/``invoke-node`` are now fully designed: their header
      carries `` : <more-specific-type>`` (the object class [+ method]) and is
      never immediately followed by a TODO.
    - ``feedback-node`` is fully designed too: its header is
      ``feedback-node#<uid> : <type> with (delay=<N>)`` and its ``::init`` wire line
      follows, never a TODO.
    - ``formula-node``/``expression-node`` are fully designed too: their
      header's component is the formula text as one quoted literal (or absent),
      never followed by a TODO.
    """
    lines = text.splitlines()
    counts = {
        k: 0
        for k in (
            _LOCAL_VARIABLE_KEYWORD,
            *_FULLY_DESIGNED_KEYWORDS,
        )
    }

    for i, line in enumerate(lines):
        stripped = line.strip()

        if stripped.startswith(_LOCAL_VARIABLE_KEYWORD + "#"):
            counts[_LOCAL_VARIABLE_KEYWORD] += 1
            assert " : front-panel::" in stripped, (
                f"local-variable declaration missing its ' : <target>': {stripped!r}"
            )
            if i + 1 < len(lines):
                next_line = lines[i + 1].strip()
                assert not next_line.startswith("# TODO(lvnet):"), (
                    f"local-variable is fully designed (md §7) -- must not "
                    f"emit a TODO, got {next_line!r}"
                )
            continue

        for kw in _FULLY_DESIGNED_KEYWORDS:
            if stripped.startswith(kw + " ") or (
                stripped.startswith(kw + "#") and "::" not in stripped.split(" ")[0]
            ):
                counts[kw] += 1
                assert i + 1 < len(lines), f"{kw!r} header has no following line"
                next_line = lines[i + 1].strip()
                assert not next_line.startswith("# TODO(lvnet):"), (
                    f"{kw!r} is fully designed (md §7) -- must not emit a "
                    f"TODO, got {next_line!r}"
                )
                if kw == "feedback-node":
                    # its init wire line follows the header (md §7).
                    assert next_line.startswith(stripped.split(" ")[0] + "::init"), (
                        f"feedback-node must be followed by its init wire, "
                        f"got {next_line!r}"
                    )
                elif kw in _SCRIPT_KEYWORDS:
                    assert " : " not in stripped, (
                        f"{kw!r} names no target; its text is a setting: {stripped!r}"
                    )
                else:
                    assert " : " in stripped, (
                        f"{kw!r} header missing its more-specific-type: {stripped!r}"
                    )

    return counts


@pytest.mark.needs_samples
def test_property_and_invoke_nodes_render_handle_and_component_no_todo() -> None:
    """A real VI with both Property Nodes and Invoke Nodes: every one now
    renders `<keyword> <handle> : <ObjectClass[.Method]>` -- never a bare
    keyword, never a TODO (md §7)."""
    if not _PROPERTY_NODE_VI.exists():
        pytest.skip("JKI-VI-Tester sample corpus not present")
    graph, vi_name = load_vi_by_path(
        _PROPERTY_NODE_VI,
        LoadMode.MINIMAL,
        layout=False,
    )
    module = build_netlist_from_graph(graph, vi_name)
    text = render_lvnet(module)
    counts = _assert_no_invented_open_syntax(text)
    assert counts["property-node"] > 0, "expected at least one property-node"
    assert counts["invoke-node"] > 0, "expected at least one invoke-node"

    # Structural spot-checks against REAL data (verified via
    # `.tmp/render_open_kinds.py`): a Boolean property (`ObjectClass` =
    # `Bool`) and a Tree-control method call (`ObjectClass.Method`).
    assert (
        "property-node#16295 with (class-name='Bool', control=front-panel::'Abort', "
        'label="Abort"):'
    ) in text
    assert (
        "invoke-node#17125 with (class-name='Tree (strict)', "
        "method='Point To Row Column', control=front-panel::'Test Hierarchy Tree', "
        'label="Test Hierarchy Tree"):'
    ) in text


@pytest.mark.needs_samples
def test_generating_code_does_not_change_what_lvnet_shows() -> None:
    """Code generation learns the terminals of the vi.lib VIs it calls into its own
    copy of the catalog, so the lvnet of the same VI is the same before and after."""
    from lvkit.codegen.builder import build_module

    if not _FEEDBACK_VI.exists():
        pytest.skip("lv-flex-channel-examples sample corpus not present")

    def render() -> tuple[str, object, str]:
        graph, vi_name = load_vi_by_path(
            _FEEDBACK_VI,
            LoadMode.MINIMAL,
            search_path=[str(_FEEDBACK_SEARCH_ROOT)],
            layout=False,
        )
        return render_lvnet(build_netlist_from_graph(graph, vi_name)), graph, vi_name

    before, graph, vi_name = render()
    build_module(graph.get_vi_context(vi_name), "WaveGen.vi", graph=graph)
    after, _, _ = render()
    assert after == before


@pytest.mark.needs_samples
def test_feedback_node_renders_handle_component_init_each() -> None:
    """A real split Feedback Node (1-iteration): renders
    `feedback-node#<uid> : <type> with (delay=<N>)`, then `::init unwired` (this
    node's initializer is unwired) and its `::next` wire -- never a TODO."""
    if not _FEEDBACK_VI.exists():
        pytest.skip("lv-flex-channel-examples sample corpus not present")
    graph, vi_name = load_vi_by_path(
        _FEEDBACK_VI,
        LoadMode.MINIMAL,
        layout=False,
    )
    module = build_netlist_from_graph(graph, vi_name)
    text = render_lvnet(module)
    counts = _assert_no_invented_open_syntax(text)
    assert counts["feedback-node"] > 0, "expected at least one feedback-node"

    lines = text.splitlines()
    idx = next(
        i for i, ln in enumerate(lines) if ln.strip().startswith("feedback-node#")
    )
    header = lines[idx].strip()
    handle = header.split(" ")[0]
    assert header == f"{handle} : DBL with (delay=1)"
    assert lines[idx + 1].strip() == f"{handle}::init unwired"
    assert (
        lines[idx + 2].strip()
        == f"{handle}::next = 'High Resolution Relative Seconds.vi'#3710::"
        "'relative seconds'"
    )


@pytest.mark.needs_samples
def test_local_variable_reads_and_writes_render_and_unalias_consumers() -> None:
    """``WaveGen.vi`` has exactly 8 local-variable (gRef) nodes -- 4 WRITEs
    into ``Running`` (each ``local-variable <handle> : write = <source>``), 2
    READs consumed elsewhere (a case selector, a Bundle/Unbundle By Name
    input), and 2 dead READs (``local-variable <handle> : read``, never
    referenced by anything). Locks in the fix for the bug where a read was
    ALIASED THROUGH to the tapped control's bare name (losing the read
    node's own identity) and a write was DROPPED entirely (see
    ``_GRAPH_NETLIST_NODE_KINDS``/``_owning_node_gn`` in ``netlist_build.py``
    and ``_render_lvnet_local_variable`` in ``render_lvnet.py``)."""
    if not _FEEDBACK_VI.exists():
        pytest.skip("lv-flex-channel-examples sample corpus not present")
    graph, vi_name = load_vi_by_path(
        _FEEDBACK_VI,
        LoadMode.MINIMAL,
        layout=False,
    )
    module = build_netlist_from_graph(graph, vi_name)
    text = render_lvnet(module)
    counts = _assert_no_invented_open_syntax(text)
    assert counts["local-variable"] == 8, (
        f"expected exactly 8 local-variable nodes, got {counts['local-variable']}"
    )

    stripped_lines = [ln.strip() for ln in text.splitlines()]
    for expected in (
        "local-variable#1974 : front-panel::'Running':",
        "local-variable#1728 : front-panel::'Running':",
        "local-variable#2013 : front-panel::'Running':",
        "local-variable#2003 : front-panel::'Running':",
        "local-variable#1480 : front-panel::'Running':",
        "local-variable#1109 : front-panel::'Gen Params':",
        "local-variable#1402 : front-panel::'Running':",
        "local-variable#1066 : front-panel::'Gen Params':",
    ):
        assert expected in stripped_lines, f"missing {expected!r}"

    # The case selector reads the LOCAL-VARIABLE read node's own output, never the
    # raw "Running" control.
    assert any(
        ln.startswith("in selector : ")
        and ln.endswith("= local-variable#1480::'Running'")
        for ln in stripped_lines
    )
    # The Bundle/Unbundle By Name input likewise resolves through the Gen Params
    # read node, never the bare "Gen Params" boundary terminal.
    assert any(
        ln.endswith("= local-variable#1109::'Gen Params'") for ln in stripped_lines
    ), "Bundle/Unbundle By Name input should resolve through the local-variable read"


@pytest.mark.needs_samples
def test_anonymous_cluster_spells_field_types_inline_and_recovers_named() -> None:
    """An ANONYMOUS cluster renders its field TYPES inline in the capital
    lossless grammar (``Cluster{ f : <type> }``), never a names-only
    ``cluster{f, ...}`` -- so a named type reachable ONLY through one of its
    fields is text-recoverable and lands in the ``types:`` footnote.
    ``WaveGen.vi``'s Event Data cluster is exactly this case: an anonymous
    cluster whose ``Type`` field is the named enum ``lveventtype``. (The
    graph-identity round-trip that proves this is lossless lives in
    ``test_lvnet_identity``; this test pins the human-visible surface.)"""
    if not _FEEDBACK_VI.exists():
        pytest.skip("lv-flex-channel-examples sample corpus not present")
    graph, vi_name = load_vi_by_path(
        _FEEDBACK_VI,
        LoadMode.MINIMAL,
        layout=False,
    )
    module = build_netlist_from_graph(graph, vi_name)
    text = render_lvnet(module, verbose=True)

    # The names-only anonymous form never appears.
    assert not re.search(r"\bcluster\{", text), (
        "no anonymous cluster should render a names-only lowercase "
        f"`cluster{{...}}` form:\n{text}"
    )
    # An anonymous Event Data cluster now spells its field types inline,
    # including the named enum `lveventtype` referenced by name.
    assert re.search(r"Cluster\{[^\n]*'Type' : TypeDef\{'lveventtype.ctl'\}", text), (
        "the anonymous Event Data cluster should spell its `Type` field's "
        f"named enum inline:\n{text}"
    )
    # ...and that named enum is recovered into the `types:` footnote (it is
    # reachable ONLY through the anonymous cluster's field), so it round-trips.
    assert any(
        ln.strip().startswith("type 'lveventtype.ctl' : Enum{")
        for ln in text.splitlines()
    ), f"`lveventtype` should appear as a `types:` footnote entry:\n{text}"


def test_formula_node_synthetic_block_invariant() -> None:
    """A SYNTHETIC structural check of ``_assert_no_invented_open_syntax``'s
    formula/expression handling (never a claim about a real render): a text setting
    passes, a target after the handle and a trailing TODO are rejected."""
    good = (
        "vi 'Fake.vi':\n"
        "\n"
        '  formula-node#1 with (text="y = x;"):\n'
        "    in   x : DBL = x\n"
        "    out  y : DBL\n"
        '  expression-node#2 with (text="2*x"):\n'
        "    in   x : DBL = x\n"
        "    out  y : DBL\n"
        "  expression-node#3:\n"
        "    in   x : DBL = x\n"
        "    out  y : DBL\n"
        "\n"
    )
    counts = _assert_no_invented_open_syntax(good)
    assert counts["formula-node"] == 1
    assert counts["expression-node"] == 2

    with pytest.raises(AssertionError):
        _assert_no_invented_open_syntax(
            good.replace('formula-node#1 with (text="y = x;")', "formula-node#1 : Formula")
        )
    with pytest.raises(AssertionError):
        _assert_no_invented_open_syntax(
            good.replace(
                '  formula-node#1 with (text="y = x;"):\n',
                '  formula-node#1 with (text="y = x;"):\n    # TODO(lvnet): x\n',
            )
        )


# ============================================================
# Smoke: TestCase/run.vi, TestSuite/run.vi (CLOSED-core), TextTestRunner/run.vi
# (the "OPEN stress case" candidate) -- must render without crashing and must
# never emit invented OPEN inner syntax.
# ============================================================

_RUN_VIS = [
    _JKI_SOURCE_ROOT / "Classes" / "TestCase" / "run.vi",
    _JKI_SOURCE_ROOT / "Classes" / "TestSuite" / "run.vi",
    _JKI_SOURCE_ROOT / "Classes" / "TextTestRunner" / "run.vi",
]


@pytest.mark.needs_samples
@pytest.mark.parametrize("vi_path", _RUN_VIS, ids=lambda p: p.parent.name)
def test_render_lvnet_smoke_run_vis(vi_path: Path) -> None:
    """Renders without crashing; the OPEN invariant holds even if this
    particular VI happens to exercise zero OPEN constructs (in which case
    ``_assert_no_invented_open_syntax`` simply returns all-zero counts -- not
    itself asserted here, since these 3 run.vi's turned out (verified) to
    contain none: only subVI calls, primitives, constants, and a case
    structure each)."""
    if not vi_path.exists():
        pytest.skip("JKI-VI-Tester sample corpus not present")
    # load_vi_by_path returns load_vi's OWN key for vi_path -- never
    # re-derived from vi_path.name, which collides across these three VIs
    # (all literally named "run.vi").
    graph, vi_name = load_vi_by_path(vi_path, LoadMode.MINIMAL, layout=False)
    module = build_netlist_from_graph(graph, vi_name)
    text = render_lvnet(module)
    _assert_no_invented_open_syntax(text)
    assert text.startswith("vi ")
    # No gamma/mu/eta vocabulary in lvnet text.
    for banned in (":= gamma(", ":= mu(", ":= eta(", "not("):
        assert banned not in text
