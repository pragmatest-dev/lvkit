# LabVIEW `.vi` binary-format reference (clean-room)

Reverse-engineered facts about the FIXED LabVIEW `.vi`/heap/dataspace binary
format — connector-pane geometry, wire tables, structure/dataspace layout, class
and type records, primitive discriminators. Every fact here traces to a PUBLIC
source (pylabview's read of the binary, NI's public web docs, labviewwiki, or
algorithm/deduction) per the clean-room rules; ship ZERO NI-derived artwork.

This is a **reference** (facts), companion to `ARCHITECTURE.md` (our code shape).
It was consolidated out of the auto-memory, which is behaviors-only. When you learn
a new format fact, add it HERE, not to memory. `[[slug]]` links point at memory
notes (behaviors) or other sections here.

---

## Property nodes execute sequentially top-to-bottom with stop-on-error; sRN (Self-Reference Node) is loop body mapping, not property nodes
<!-- was memory: feedback_property_nodes -->

**Property Nodes (propNode in XML):**
- Execute each row sequentially from top to bottom — NOT parallel
- If an error occurs, execution stops at that point and returns the error
- "Ignore Errors Inside Node" option forces all properties to execute (error still returned)
- The existing `property_node.py` codegen may need updating to model sequential cascade semantics

**Self-Reference Nodes (sRN in XML):**
- sRN is NOT a property node. It's a Self-Reference Node used in formal verification.
- Splits control structures (loops, sequences) into inner and outer components
- The sRN holds the body of a loop/structure; the outer node handles mapping external variables
- Facilitates formal analysis of graphical code structure
- In lvkit's context: sRN nodes hold inner tunnel terminals that route wires through structure boundaries (e.g., flat sequence frames)
- `constants.py` currently mislabels sRN as "Shift register node" — it's actually "Self-Reference Node"

**Why:** User corrected multiple wrong assumptions about sRN during investigation of DAQmx ordering bug.

**How to apply:** Don't conflate sRN with propNode. sRN is wiring infrastructure for structure boundaries. propNode is the actual property get/set drawer.

## A Property/Invoke Node's own `<ddo>` child (task #51/#55) distinguishes IMPLICIT (bound to a control) from EXPLICIT (wired reference) — draws differently either way

A `propNode` OR `invokeNode` element can carry a DIRECT `<ddo uid="...">`
CHILD — a sibling of its own `<termList>`, never a part of it, never nested
under any part — naming the FRONT-PANEL control it is permanently bound to.
Verified on GTR's "Abort" boolean property node (`_BDHb.xml` uid 16295,
`<ddo uid="10449"/>`, which resolves in `_FPHb.xml` to `<ddo class="stdBool"
uid="10449">`, the "Abort" front-panel control) vs. "Set Front Panel Object
Control Value.vi"'s VI-reference property node (uid 1110), which has NEITHER
a `<ddo>` child NOR a `<label>` at all — and, for invoke nodes, on GTR's
"Test Hierarchy Tree" invoke node (`_BDHb.xml` uid 11387, `<ddo uid="12"/>`,
which resolves in `_FPHb.xml` to `<ddo class="treeControl" uid="12">`) vs.
the same VI's "FP.Open" VI-reference invoke node (uid 982), which has no
`<ddo>` child.

**This is the SOLE discriminator between LabVIEW's two forms of each node**
(never inferred from the label text or from wiring — those only corroborate):
- **IMPLICIT** (`<ddo>` present): created by dragging a control's icon onto
  the diagram, or Right-click control -> Create -> Property/Invoke Node.
  Draws with the BOUND CONTROL's own name as the header (from the node's own
  `<label>` textRec, e.g. "Abort"/"Test Hierarchy Tree" — populated by the
  SAME `extract_label` every node's display name already goes through)
  instead of the object CLASS, and a TYPE-COLOR BAR (the bound control's
  wire color, when its class is reconstructible — see below) under the
  header — no reference (in/out) terminals thread through, since there's
  nothing to wire.
- **EXPLICIT** (no `<ddo>`): identity comes from a wired reference; draws
  the object CLASS in the header (`⚙ <class>`) plus the reference/error
  terminals, unchanged from before this fix.

Independently corroborated by wiring on both verified property-node
instances: the implicit node's reference-IN terminal is UNWIRED (identity
needs no wire); the explicit node's is wired. The heap's own `<ddo>`
presence is used as the primary signal rather than wire state because it's
the direct causal fact (LabVIEW records WHICH control this node is bound
to), not a consequence that could theoretically be absent mid-edit on an
explicit node.

**Resolving the bound control's TYPE (for the color bar) stays entirely
inside `parser/`, never touches `render/`:** `parser.vi.
_resolve_bound_control_types` runs right after block-diagram node extraction
(which already has `fp_xml` in hand — see `extract_fp_terminals`'s
same-signature precedent), parses the FRONT-PANEL heap AT MOST ONCE per VI
(only when some property/invoke node actually has a `bound_control_uid`),
finds that uid's ddo, and reconstructs its `LVType` via the EXISTING
`fp_heap_type.reconstruct_control_lvtype` (the same function the pre-VCTP
fallback front-panel-terminal path already uses) — never a new heap reader.
`render/nodes.py`'s `_property_node_glyph`/`_invoke_node_glyph` then just
read the already-resolved `PrimitiveNode.bound_control_type` and call
`style.wire_style` on it, honoring `layout.py`'s "render never reads heap
XML itself" rule. `reconstruct_control_lvtype` only models ring/cluster/
array/scalar control classes — GTR's "Test Hierarchy Tree" is bound to a
`treeControl`, which it doesn't model, so that node's `bound_control_type`
stays `None` and it draws the target-name header with no color bar (never a
guessed color). See `parser.node_types.PropertyNode`/`InvokeNode`'s class
docstrings for the full field contract (`bound_control_uid`,
`bound_control_type`).

## An unwired Property/Invoke Node reference input uses the default object of the node's class

NI's public Property Node and Invoke Node pages state that when the node's class
is Application or VI the `reference` input need not be wired: the Application
default is the current application instance and the VI default is the VI
containing the node
(`https://docs-be.ni.com/api/bundle/labview-api-ref/page/functions/property-node.html`,
`.../functions/invoke-node.html`). Code generation reads a property of that
default object only when `codegen/default_objects.json` lists it (Application's
`User Name` as `getpass.getuser()` and `Directory Path` as the running program's
folder; the VI's `Name`, `Path` and `Callees' Names` as its own function name,
`Path(__file__)` and the called functions); any other property, a write, or
an Invoke Node on it stops generation naming the class and the property (the
DAQmx System and DAQmx Device nodes in `DCAF-DAQModule`'s `Config.vi` occur
unwired in saved VIs, but the public LabVIEW reference states no default for
them). A WIRED reference with no value is a codegen error.

## `eventRegNode` (Register For Events, task #56) is a growable property-node-style node — its name and row count are BOTH heap-recorded, never hard-coded

`eventRegNode` was previously unhandled (`get_display_name` had no entry,
so it leaked the raw XML class as its label — a plain "eventRegNode" box).
Its heap shape is a direct structural twin of `propNode`/`invokeNode`:

- `<nodeName>` carries this node's OWN display name — verified `"Reg
  Events"` on ALL 23 real corpus instances across 21 files (GTR's "Main
  UI" uid 11756, a 5-row example in DCAF-DAQModule's "Register For
  Events.vi" uid 110, etc.) — no `"Unreg Events"`/other variant found. The
  fix reads this field directly (the SAME mechanism `PropertyNode`/
  `InvokeNode` already use for `object_name`), so an "Unregister For
  Events" node, if the heap ever names one differently, would render
  correctly with ZERO special-casing — never a hard-coded "Register For
  Events" guess.
- `<termList>` holds 4 fixed `hGrowCItem` terms (2 in/out PAIRS, split by
  TYPE, never position: the `Refnum` pair with `ref_type == "EventReg"` is
  the event-registration-refnum in/out; the `Cluster{status,code,source}`
  pair is the standard error in/out) plus N `eventRegItem` terms — ONE per
  registered event source, each a GROWABLE row's own INPUT terminal (the
  source refnum, e.g. `ref_type == "UserEvent"`, to register events on).
- `<dcoList>` lists the `eventRegItem` dco uids in heap/row order — the
  EXACT SAME convention `PropertyNode.dco_terminal_uids`/`InvokeNode.
  row_terminal_uids` already use (see `_dco_list_terminal_uids`), so the
  row COUNT is fully data-driven (GTR's instance: 1 row; DCAF's: 5).

Render draws a property-node-style box: header (gear + the heap-recorded
name) above one "event N" row per registered source (always a LEFT input
arrow — an event source is registered ON, never read back) with a "▼"
grow-handle on the LAST row (reference image #68). The registration-refnum
and error terminals thread the box edges at the header level, placed by the
scene from the node's real heap terminal geometry — not drawn by the glyph,
same as `PropertyNodeGlyph`'s reference/error terminals. See
`parser.node_types.EventRegNode`'s class docstring for the full field
contract (`object_name`, `event_row_terminal_uids`).

## Flat sequence frames execute ALL contained nodes — unwired nodes still run and block frame completion
<!-- was memory: feedback_sequence_frames -->

Flat sequence frames act like implicit subVIs. ALL nodes inside a frame execute (potentially in parallel), and the frame does not complete until every node finishes. The next frame cannot start until the previous frame ends.

**Why:** A Wait(500ms) primitive in the same frame as a Write doesn't need to be wired to the Write. Both run when the frame runs, and the frame takes at least 500ms. Ignoring unwired nodes in a frame loses timing, cleanup, and side effects.

**How to apply:** When generating code for a flat sequence frame, emit code for EVERY node in the frame, not just the ones in the wired dataflow chain. Unwired nodes (like Wait) must still appear in the generated Python for the frame.

## "Pre-LV9 (LV8.2) VIs have no VCTP; the diagram and front-panel type pool is the DTHP block, the connector-pane types are the CONP block (both decoded)"
<!-- was memory: project_pre_lv9_no_vctp_trec -->

**Pre-LV9 VIs (LabVIEW 8.2) have no `<VCTP>` block.** pylabview reads types only
from VCTP, so it resolves nothing for them. But the types ARE recoverable
clean-room. Three sources, by what they cover:

0. **DTHP block = the diagram + front-panel type pool (every `TypeID(N)` a
   terminal, constant or control names).** In an LV9+ VI, `DTHP` holds only a
   `TypeDescSlice` into VCTP. In an LV8.2 VI it IS the pool, laid out like VCTP;
   pylabview misreads it as the LV9 slice and leaves it raw, so the extractor
   writes `*_DTHP.bin` (an LV9+ VI parses to XML and has no sidecar). Layout:
   `u32 count`, `count` TDs (the TD framing of item 1 below), then
   `u16 ntop` + `ntop x u16` TD-index. **Heap `TypeID(N)` = flat TD
   `top[N-1]`** (`parser/heap_types.py`; TD decode shared with CONP in
   `parser/td_pool.py`). Wired into `parse_type_map_rich`, which every view reads,
   so the pool is single-sourced: VCTP first; no VCTP and a `DTHP` sidecar -> this.
   *Evidence:* (a) all 232 `DTHP.bin` sidecars in the corpus (62 distinct VIs --
   exactly the 62 corpus files with no `VCTP` ident, i.e. every LV8.2 VI) satisfy
   `2 + 2*ntop == bytes after the TD list` and every `top` entry `< count`;
   (b) apart from `TypeID(0)`, no diagram or front-panel `TypeID` exceeds `ntop`
   (e.g. `Error Cluster From Error Code`: ids up to 150, `ntop` = 152); (c) all 231
   front-panel terminals of the 62 VIs resolve through DTHP to a type equal to
   the one CONP -- an independent block -- gives (cluster field names, enum
   labels, typedef names, refnum classes included); (d) a by-name Unbundle's
   field wires carry the types of the fields its drawer indices select.
   `TypeID(0)` is "no type" (a local variable), as in LV9+. Measured on the 62
   VIs: untyped diagram terminals 3236 -> 232 of 3440 (the remainder are terminals
   the file itself gives no `typeDesc`, ~6.7% -- 62 LV9+ OpenG VIs measure 5.5%); arrays
   with no element type 16 -> 0.
   Extra TD facts the pool needed (verified on the 232 sidecars): an array body is
   `u16 ndims`, `ndims x u32` size, `u16` element ref, label (the CONP decoder had
   read the element at the wrong offset); an enum's label list is padded to an
   even offset before the terminal label; a typedef (`0xf1`) body is `u32 flag`,
   `u32 n` + `n` pstr qualified name (owning libraries then the `.ctl`), then the
   inner TD as a nested `[u16 len][flags][type][body]` running to the end of the
   body; string, path, picture and substring bodies start with a `u32` before the
   label; `0x53` (variant) is label-only; a Queue/Notifier/User Event/Data Value/
   FIFO/DataLog refnum body is `u16 kind`, `u16 n`, `n x u16` element TD ref.
   A pre-LV9 structure defines its DCOs on itself -- by-name Bundle/Unbundle
   drawers (with their field index `<i>`) in `dcoList`, the aggregate as `dcoAgg`,
   a case selector as `caseSelDCO`, tunnels in `tunnelList` -- and each border
   `<term>` holds a bare `<dco uid/>`; `_inline_dco_definitions` copies the
   definition into the term so every reader sees the LV9+ form. (Without it every
   drawer read as field 0 and every case selector as unwired: 42 `case ? :`
   headers in 27 of the 62 VIs, 0 after.)
   A node such as Delete From Array or Reshape Array does the same with named
   direct children (`delDCO`, `srcDCO`, `lenDCO`, `dcoAgg`, `dcoList`); the same
   copy gives its terminals their direction flags and types.
   `TM80` is NOT this pool: it is the data-space type map (same framing, other
   numbering), which only the case-selector tables read.
1. **CONP block = the connector-pane type pool** (the authoritative source). Same
   bottom-up TypeDesc format as VCTP, sidecarred by the extractor as
   `*_CONP.bin` (pylabview leaves it raw: "we do not know how to parse complex
   form of CONP"). Decoded by `parser/conp_types.py` -> fully-named LVTypes:
   cluster FIELD names (so error clusters are detected), class names, enum item
   labels, refnum sub-kinds (Queue/LVObjCtl/...). Layout: `u32 count`, then TDs
   `[u16 len][u8 flags][u8 TD_FULL_TYPE][body ending in a pstr name]`; a `0xf0`
   TD is the connector-pane slot->TD-index map. LV9+ VIs carry an empty 2-byte
   CONP stub (types moved to VCTP), so the decoder is a no-op there. Wired into
   `extract_fp_terminals` as a slot-correlated overlay (commits 632e509, e7ac326).
   **The `0xf0` TD is the connector pane (a Function descriptor), read in full
   (`parser/function_type.read_function_body`, for CONP and for the `DTHP` heap pool).**
   Body: variable-size slot count; one `u16` TD index per slot; `u16` function flags;
   `u16` pattern (the pane's pattern id less 4800, shifted left 3 bits); one `u16`
   flags word per slot (a pre-LV9 file, so `u16`; LabVIEW 10+ writes `u32`); from
   LabVIEW 8.0 a `u16` `hasThrall`, and when it is not 0, per slot the slots it
   follows (one byte each, a list ended by a 0). The numbers in a list start at 1
   from LabVIEW 8.2 (slot 0 is `1`) and at 0 before (pylabview `LVdatatype.py`,
   `isGreaterOrEqVersion(ver, 8,2,0)`), so the version the file was saved in
   (`td_pool.saved_version_of`) decides both the word and the numbering; the pools
   with no version (a flattened Variant, a flat type, an error ring, a Call Library
   node) are newer than 8.6.1 and read the 8.2 layout. Function flags `0x0800` and
   `0x8000` add fields after the lists (two `u32`, a last sub-type), which are not
   read: such a body is unreadable. The slot flag bits are the VCTP slot Flags (bit
   8 output, bit 11 recommended, bit 12 required, bit 15 Dynamic Dispatch), decoded
   by `get_wiring_rule`. *Evidence:* JKI `Queue TestCase/setUp.vi`, CONP descriptor 8
   (body at offset 0x9c of `setUp_CONP.bin`): count 12, indices
   `3,4,4,5,4,4,4,4,6,4,4,5` (4 = Void), `0300 0078`, then flags
   `0d08 0000 0000 0d0b 0000 0000 0000 0000 0a00 0000 0000 1200`, `hasThrall` `0000`;
   non-zero exactly on the used slots 0, 3, 8, 11 (outputs, error in, reference in
   required). The same VI's `DTHP` descriptor 19 (offset 0x252 of `setUp_DTHP.bin`)
   has `hasThrall` `000d` and the list `0c 00` for slot 3: slot 3 follows slot 11.

   **The pointer-like descriptors of a pre-LV9 pool** read as the plain named kind
   a LabVIEW 9+ file gives them (`td_pool.TdPool`): `PtrTo` (`0x83`) and `VoidBlock`
   (`0x62`) hold a variable-size index of the one type they point at, then the label;
   `ArrayDataPtr` (`0x41`) and `SubArray` (`0x4F`) have the array layout (`u16`
   dimension count, one `u32` per dimension, the element's variable-size index, then
   the label), a `SubArray` keeping the array type with its element; `PolyVI`
   (`0xF2`) holds a `u32` before the label.
2. **CONP is INTERFACE-ONLY.** A front-panel control not wired to the connector
   pane (~37/2192 in JKI) is NOT in CONP -> its type comes from DTHP (item 0); the
   **FP-heap DDO reconstruction**
   (`parser/fp_heap_type.py`, commit 11caa50): structure + enum labels from the
   heap subtree (ring items in a `multiLabel <buf>`, cluster fields via
   `<ddoList>`), and field names from each field's label (an 8.x label's text is
   in a text record, put into the heap as it is read). Precedence: VCTP (LV9+) > DTHP pool (LV8.2 diagram and front panel); a connector-pane
   terminal's CONP type overrides its DTHP type (same structure, plus the terminal's
   name); FP-heap reconstruction only when neither yields a type.

`TRec` blocks are text records (see "A VI saved by LabVIEW 8.x keeps its label texts in text records"). Field names are NOT in the FP heap for
typedef'd clusters (they live in the typedef); CONP carries them. Clean-room only
([[feedback_no_labview_clean_room]]); index freshness via [[project_index_self_invalidates]].

Pre-LV9 terminal NAMES are also recovered from CONP (48efeba + 578434e): fed into
`_recover_or_warn_unresolved_labels` as a slot-keyed source after the (absent)
VCTP flat-type labels, so `control_N` becomes `error out` / `reference in` /
`Version String Out` / `Action`. Result: LV8 PUBLIC terminals are 0 `control_N`.

A class refnum's CONP body is `[class name][terminal label]` (two pstrs); the
label is the pstr AFTER the `.lvclass` name. LabVIEW's DEFAULT label for a
dynamic-dispatch terminal IS its class name, and a SECOND same-class terminal is
disambiguated `<class> 2` (e.g. `Class1.lvclass` / `Class1.lvclass 2`) — that
"2" is a real 16-byte length-prefixed string, NOT garbage (a first wrong guess
in 48efeba treated it as garbled and guarded it out; 578434e corrected this).
Same convention as LV13's `MyClass.lvclass in/out` labels. A developer rename
(`reference in`) sits in the same slot.

Residual: one private class control renders `UDClassInst refnum` (class name not
in CONP, which is interface-only). Remaining `control_N` are all LV9+ globals
(empty CONP), a separate pre-existing label-resolution gap.

## A global variable node is a `gRef` with a `connectorTM`; its Global VI is named by the `IUVI` link-table record

A **global variable** node and a **local variable** node are both `gRef` nodes. A
global variable's `gRef` carries a `<connectorTM>` TypeID that names a cluster
type: the cluster of the Global VI's controls, as the calling VI last saw them.
The node's `paramIdx` indexes that cluster's fields (and the Global VI's own
control order, `ddoList`/`dcoIndex`). A local variable's `gRef` has TypeID 0 in
`<connectorTM>` (no connector type), so TypeID(0) means local.

The node does not name the Global VI itself. The calling VI's block-diagram link
table (`LIbd`) does: one `IUVI` record per referenced VI, carrying the VI's
qualified name and path and a list of the heap uid of EVERY node that uses it,
subVI calls and global variable nodes alike. Look the node's uid up in those
lists to find its Global VI.

Evidence: across the corpus's 159 global variable nodes (the `gRef` nodes with a
`connectorTM`), 159 have their uid in some `IUVI` node-uid list and resolve to a
qualified name; none is left unresolved. `tests/test_global_variable.py::
test_every_global_variable_node_in_the_corpus_resolves_its_global_vi` asserts it.
The record layout is in the `parser/link_table.py` module docstring.

## A heap-to-VI link record holds a u32 after its flag in every LabVIEW version before 8.6 (issue #215)

A heap-to-VI link record (`IUVI`, and the head `HpVL` / `DNDA` records share) reads
name, path, flag, then a u32, then the type id. The u32 is there for LabVIEW 8.2
**and 8.5**; the flag becomes a u32 itself at 8.6.0.1 and the extra u32 is gone by
9.0 (pylabview decodes 9.0 records itself). The 8.6 case is read from files saved by 8.6.0 (release, build 1): in the two labview_book VIs saved by 8.6 whose block-diagram link table stays raw (`随机测试.vi`, `四种子VI调用节点.vi`; 6 `IUVI` records), the layout with the u32 flag and no extra u32 reads the node uid list of all 6 and the 8.5 layout (u8 flag, extra u32) reads none; in 78 further `IUVI` records of 8.6 VIs pylabview decodes the same records to real names and paths (`<vilib>/_xctls/Version To Dotted String.vi`). A file saved by an 8.6 development, alpha or beta stage is not in the corpus, so `at_least(8, 6, 0, 1)` (`parser/link_table.py:490`) is checked only for the release stage.

Evidence, Pico Technology's examples and their shared submodule (ISC; 388 VIs: 54
saved in 8.5, 80 in 9.0, 249 in 10.0, 5 in 12.0). 36 of the 8.5 files leave the
block-diagram link table raw (`_LIbd.bin`); they hold 105 `IUVI` records and none
of the other versions' files do. `shared/PicoStatus.vi` (saved in 8.5.0): the record
for `<vilib>/Utility/error.llb/Merge Errors.vi` ends its first path at byte 106:

    106  00                       flag (u8 in 8.5)
    107  00 00 00 00              the u32
    111  00 00                    type id
    113  00 00 00 01 + 8 bytes    VI link reference: u32 + u64
    125  00 x 12                  u32 + u32 + i32
    137  00 00 00 01              uid count = 1
    141  00 00 01 af              uid 431, a node in the VI's block diagram

With the u32 read, all 105 records decode and each one ends where the next list
item (`00 02` + ident) or the end of the list (`00 03`) starts; the u32 is 0 in all
105. Without it every field after the flag is read 4 bytes early and the uid count
lands on zeros (`unrecognized path class b'\x00\x00\x00\x01'`).
`tests/test_link_table.py::test_real_labview_85_sidecar_reads_the_u32_after_the_flag`
asserts it on the real file. A heap-to-VI record of 8.5 other than `IUVI` was not
seen in either repo, so the `HpVL` and `DNDA` use of the same head is unverified for 8.5.

## A VI saved before LabVIEW 8.6 records every `bounds` and `termBounds` in one diagram frame; a later VI records them relative to the enclosing structure

The block diagram's `bounds` of a nested structure and the `termBounds` of its border terminals (iteration, count, stop) are in the one frame of the diagram in a VI whose `vers` version is before 8.6, and relative to the enclosing structure's own origin from then on. Receipt (single VIs of the Pico corpus; rects are (top, left, bottom, right), read from the `_BDHb.xml` of a loop and the loop it holds):

| VI (saved in) | outer loop `bounds` | inner loop `bounds` | inner `loopIndexDCO` `termBounds` |
|---|---|---|---|
| `PicoScope3000ExampleBlock.vi` (8.5) | (116, 614, 558, 1443) | (257, 833, 390, 994) | (345, 845, 361, 861) |
| `PicoScope5000ExampleStreaming.vi` (8.5) | (446, 1104, 744, 1681) | (516, 1339, 728, 1651) | (702, 1349, 718, 1365) |
| `PicoLogCM3Example.vi` (10.0) | (38, 97, 752, 1619) | (16, 34, 695, 1451) | (280, 16, 296, 32) |

In the 8.5 rows the inner loop lies inside the outer one and the index terminal inside the inner loop, all in the same numbers: one frame. In the 10.0 row the inner loop's top (16) is above the outer loop's top (38) and the index terminal's left (16) is left of the inner loop's left (34), so neither can be in the diagram frame: each is an offset from its container's own corner. A label box, a hot point and a flat sequence frame's tunnels follow the same frame (`parser/layout.py`, `absolute_coordinates`). The version is the `vers` section's `Major`/`Minor` (`parser/utils.py` `saved_version`); `tests/test_layout_absolute_coordinates.py` pins the threshold with 8.2 and 8.5 absolute and 8.6 and 11.0 relative. Files saved by 8.6 itself (labview_book, 8.6.0 release; the heap is read through `_pylabview_heap_format3.py`) are relative: in `主VI.vi` the Event Structure's stored `bounds` (26, 36, 342, 464) have a left (36) left of its While Loop's left (173) (the While Loop's `bounds` are (150, 173, 520, 668)), so it cannot be in the diagram frame, and read relative it lies at (176, 209, 492, 637) inside the loop; `动画窗口.vi` (outer (-113, 239, 162, 680), inner (26, 47, 250, 400)), `用户自定义事件.vi` ((145, 112, 391, 570), (17, 40, 215, 417)) and `Facade.vi` (While Loop (4, 90, 521, 812) holding an Event Structure (118, 48, 495, 689)) show the same; in `Facade.vi` the For Loop (119, 433, 250, 586) in that Event Structure has its iteration terminal's `termBounds` at (102, 3, 118, 19), whose left (3) is left of the loop's own (433), inside the loop's own 153 by 131 box. `absolute_coordinates` is False for the VIs (checked on `主VI.vi` and `Facade.vi`, whose laid-out structures lie inside their parents), so the threshold sits between 8.5 and 8.6 as the parser has it. A development, alpha or beta 8.6 is not in the corpus; the front-panel containers' 8.6 boundary is measured separately ("Front panel structure").

## A Shared Variable node's library is named by the `HpVL` link-table record, found by the node's uid

A **Shared Variable** node (`class="sharedVariable"`) names its variable in its
`<name4>` (hex text) and nothing else: its label text is a project path
(`.\SV Sample.lvlib\Value`), not an identity. The variable's **library** is in
the calling VI's block-diagram link table (`LIbd`), in an `HpVL` record that
lists the heap uid of EVERY Shared Variable node using that variable (one record
per variable). pylabview has no decoder for it (`LinkObj b'HpVL' parsing not
implemented`, which also makes it drop the whole `LIbd` section into the raw
`_LIbd.bin` sidecar), so the sidecar is always where it is read. The VI-level
table (`LIvi`) holds a sibling `VIVl` record with the same name and path but no
node uids; it is not needed and not read.

The record's head is the one an `IUVI` record starts with (qualified name as
parts -- the library's name parts then the variable's name -- an empty path, link
flag, type id, link reference); then the item type (`NI_Variable_Variable`), the
target (`My Computer`), the variable's persistent ID (a braced GUID, the same one
the `.lvproj` records as `varPersistentID:{...}`), the node uid list, a second GUID
(role not established), two u16 values (role not established), then one of two
layouts. **No byte selects the layout**: the decoder reads the single-process
layout first and keeps it only if its type string reads `Global`; otherwise it
reads the network-published layout and keeps it only if its type string reads
`Network`.

- single process: a u8 (seen as `01` in the committed sample and `00` in a
  LabVIEW 2025 project, so it is not a layout flag), a u32 (seen as 1), then the
  type string `Global` (LabVIEW's recorded name for a single-process variable);
- network-published: the **network path** as a u32-length string
  (`\\.\SV Sample\Value`; `\\.\` is the local machine), four u32 (seen as
  `ffffffff 1 2 1`, roles not established), then the type string `Network`.

The two u16 values are not a fixed marker: in a LabVIEW 2025 project the first
differs from record to record within a VI and the second is the same for every
record of that VI (seen as 2, 3, 5 and 6); both committed samples read `2, 3`.
Their meaning, and the meaning of the u8 and the u32, are not established; the
link keeps them as read. A record that fits neither layout is a
`SharedVariableRecordFailure` (offset, reason, the node uids if the failure came
after the uid list) instead of an exception, so the VI still loads and the
affected nodes say their library link is unreadable. Exact layout:
`parser/link_table.py` module docstring.

Evidence: `tests/corpus/issues/149/SV Sample.vi` (LabVIEW 25.0, reporter
metman-oss): one `HpVL` record, library `SV Sample.lvlib`, variable `Value`, type
`Global`, uids 1033, 1112, 977 -- the three `sharedVariable` nodes of the VI.
Terminal `terminal_ID` 3 exists only on the node set to show the timestamp, as an
output of the timestamp type. The persistent ID equals the project's
`varPersistentID`. `tests/corpus/issues/149/network/SV Sample.vi` is the same project with `Value`
switched to Network-Published (no buffering, no binding): its `HpVL` record has
the same head, uids 1112, 977, 1033, the network path `\\.\SV Sample\Value`,
and type `Network`. The reporter also saw an `HpVr` record (a three-part name:
`My Computer`, `SV Sample.lvlib`, `Value`; type `Network`; a network path with the
machine's address, `\\<host>\SV Sample\Value`) for nodes placed after the variable
was already network-published. It is decoded by the same code as `HpVL`; the one
difference is that its first name part is the record's own `target` field, which is
dropped before the library and variable are split (a first part that is not the
target is a `SharedVariableRecordFailure`). **This layout comes from the reporter's
description plus the structure shared with `HpVL`; it has not been checked against a
real `HpVr` file yet.** The link keeps which ident it came from
(`SharedVariableLink.record`); nothing user-facing shows it.

## A .NET assembly is named by a `DNVA` (`LIvi`) and a `DNDA` (`LIbd`) link-table record; each terminal of a .NET node records its .NET type in a `dnetItemInfo` (issue #161)

A VI that calls a .NET assembly records the assembly in both link tables, like
the project library of a Shared Variable: a `DNVA` record in the VI-level table
(`LIvi`) and a `DNDA` record in the block-diagram table (`LIbd`) that also lists
the heap uid of every node using it. pylabview defines both layouts
(`LinkObjVIToAssembly` and `LinkObjHeapToAssembly` in `LVlinkinfo.py`); lvkit reads
the main XML when pylabview decoded the table and the `_LIvi.bin` / `_LIbd.bin`
sidecar otherwise.

The record's qualified name has FOUR parts, not a path: the assembly's name,
version, culture and public key token (`MccDaq`, `3.0.0.0`, `neutral`,
`a37eefcf5c6ca10a`). The path holds only the name -- there is no file, the
assembly comes from the GAC. A `DNVA` record is the basic link head (qualified
name, path, flag) and a second path; a `DNDA` record is the head an `IUVI`
record starts with (adds the type id and link reference), the typed-link flags
(>= 12.0.0.3), the node uids and a second path. The second path is not read.
Exact layout: `parser/link_table.py` module docstring. A record without four name
parts, or that runs past the table, is a `DotNetAssemblyRecordFailure`; the VI
still loads and describe and the JSON say the link is unreadable.

**Evidence and its limits.** Taken from a reported sample, a LabVIEW VI calling
`MccDaq` 3.0.0.0 (`DNDA ... 06 "MccDaq" 07 "3.0.0.0" 07 "neutral" 10
"a37eefcf5c6ca10a" PTH0 ... 06 "MccDaq"`), and pylabview's layouts. The sample's
bytes were reported, not shared: no VI with a `DNDA`/`DNVA` record is in the
corpus, so the decoder is tested on records built from that layout, and the
bytes the report elides (alignment, the counts and lengths) are the ones the
layout implies.

Each terminal of a .NET node is an `invokeItem` DCO whose `privDataList` holds a
`dnetItemInfo` element. Its `DotNetItemType` field is the terminal's .NET type as
an assembly-qualified name, hex-encoded, ending in a NUL byte:
`MccDaq.DaqDeviceDescriptor[], MccDaq, Version=3.0.0.0, Culture=neutral,
PublicKeyToken=a37eefcf5c6ca10a` (the return value of `GetDaqDeviceInventory`,
an array), `MccDaq.DaqDeviceInterface, ...` (a parameter the VI types as I32: a
.NET enum) and `MccDaq.ErrorInfo, ...` (the return value of `IgnoreInstaCal`).
The VI's own type for the terminal stays the generic DotNet refnum (or I32).
Member and parameter names are not stored in the VI. The three types come from the
same report; the element's exact heap shape (whether the `dnetItemInfo` is a tag or
a `class`, and where the DCO is defined) is read both ways in `parser/vi.py`
`_dotnet_item_type`.

## "Compound Arithmetic (cpdArith) operation is in objFlags bits 16-18, NOT dcoFiller — corpus-verified decode that fixed"
<!-- was memory: reference_cpdarith_objflags -->

The LabVIEW **Compound Arithmetic operation** lives in the cpdArith node's
`objFlags`, bits **16-18** = `(objFlags >> 16) & 0x7`. Enum (matches LV's mode
order): **0=add, 1=multiply, 2=and, 3=or, 4=xor**. Bit 19 is a separate flag,
usually but not always set: across 923 cpdArith nodes in 671 cached sample VIs
the values are 0xA0000 (603), 0xB0000 (252), 0x80000 (59), 0x30000 (4),
0xC0000 (3), 0xB1000 (2).

**A missing `objFlags` means 0 = Add with no other flag set.** The heap stores
only non-zero `objFlags`: no cached sample `_BDHb.xml` holds a literal
`<objFlags>0</objFlags>`, across many thousands of elements. Treating "absent"
as "unknown mode" was #116.

`dcoFiller` is **per-terminal invert/type data and does NOT select the op** —
the earlier "operation = dcoFiller low byte (0=add,1=or,2=and), 0x100=flag"
theory was WRONG and caused #60: it collapsed all 72 boolean "…Changed"
detectors into add(→OR) and turned MD5 H (xor) into add. Proof: dcoFiller 256
co-occurs with add/and/or/xor; and MD5-sum/Reshape (genuine add) share
dcoFiller 256 with the AND family. objFlags disambiguates cleanly.

Corpus check (`.tmp/cpd_objflags.py`, glob `samples/**/*_BDHb.xml`): add→Trim/
Reshape/MD5-FGHI; and→all "X Changed"/"X Array Changed"+Boolean Trigger (63 VIs);
or→Create Dir/file-refnum-wait guards (9); xor→MD5 H (H(x,y,z)=x⊕y⊕z).

Fix (#60, DONE): `CpdArithHandler._extract_operation` in
`src/lvkit/parser/node_types.py` reads objFlags; codegen (`compound.py`) already
handled all 5 ops so no codegen logic change. "I32 Changed" now generates
`state != state_updated and (not first_call)` (was `... or ...`); MD5 H now `x^y^z`.
Method: extract-then-grep XML per memory [[feedback_no_corpus_parse_sweep]];
data-not-guess per [[feedback_no_heuristics]]. Also fixes #115-adjacent
operand-inversion checks.

## "LabVIEW connector-pane terminal INDICES run Right→Left, Bottom→Top — why our primitive/vilib terminal indices look \"reversed\" vs doc order"
<!-- was memory: reference_connector_pane_terminal_index -->

**Connector-pane terminal indices must be read per-VI — there is NO shared rule.**
Each VI/primitive carries its own connector-pane pattern AND orientation, so the
index→terminal mapping differs from one to the next. That is what makes these
indices hard, and why the resolver rule "confirm the index from observed wiring,
NEVER from doc order" is non-negotiable (see [[feedback_no_string_matching]]).

Not even a reliable baseline exists: the index **origin corner and direction differ
by pattern**. 4x2x2x4 indexes **Right→Left, Bottom→Top** (idx0=bottom-right; LabVIEW
Wiki "Connector pane" → *Index of Terminals*; VI Scripting `ConnectorPane
Controls[]` order) — the tendency behind our "reversed vs doc order" surprises
(Search 1D Array output=idx0, Split 1D Array numeric=idx2/array=idx3, 1142 To Long
Integer output=idx0 before input=idx1). But **5x2x2x2x5** (misnomer "5x3x3x3x5")
starts idx0 in the **top-left and increments the other way** — same family, opposite
origin (reason unknown). So there is no rule to apply blind; read each VI's indices.

**Caveat: NOT every VI uses the same grid.** There are many patterns (1-terminal,
2x2x2x2, 4x2x2x4, 5x3x3x5, asymmetric ones; each has an ID in the 4800–48xx
"connector pane values" chart), and Rotate/Flip remaps the whole thing. So the
R→L,B→T rule holds only for the **default orientation**; the concrete index is
**pattern- AND orientation-dependent**. Do not assume 4x2x2x4.

Example — 4x2x2x4 in default orientation (cell → terminal index):

```
 col1(L)  col2  col3  col4(R)
   11       7     5      3
   10       6     4      2
    9                    1
    8                    0
```

Index **0 = bottom-right**; count UP each column, then move LEFT. Right side (low
indices) is normally OUTPUTS, left side (high indices) INPUTS.

Consequence: observed heap `termBounds` / wiring stay the **ground truth**; the
wiki rule EXPLAINS the tendency, it does not license a fixed grid. Geometry
derivation (sort terminals R→L, B→T) works for the default orientation of ANY
pattern but must account for rotate/flip — that's the (bounded) basis for #38
(recover ordering for empty/partial panes) and `scripts/audit_terminal_order.py`,
and why [[feedback_no_string_matching]] holds (index from data/geometry, never
doc order). Fetch wiki PNGs via `labviewwiki.org/w/images/...` (MediaWiki is
server-rendered — see [[reference_ni_web_docs_fetch]]).

## "Connector-pane patterns are ALL column-major; conIds 4816-4825 & 4833-4835 increment (index 0 = top-left), all others decrement (0 = bottom-right). Full catalog is src/lvkit/data/connector_pane_patterns.json. Primitives carry NO conId — termBounds are in the XML directly."
<!-- was memory: reference_connector_pane_patterns_catalog -->

**I keep forgetting this; the maintainer has said it multiple times. STOP re-deriving it.**

LabVIEW connector-pane patterns are keyed by **conId** (the pattern number in the
VI's `FPHb <conPane><conId>`). The full catalog lives at
**`src/lvkit/data/connector_pane_patterns.json`** (36 patterns, conIds 4800-4835),
loaded by `src/lvkit/connector_pane_geometry.py`. Authoritative reference:
**https://labviewwiki.org/wiki/Connector_pane_patterns** — use it to navigate,
don't guess from a rendered image.

**The ordering rule (now encoded as the `order` field on every pattern, added
2026-08-19):**
- EVERY pattern is laid out **column-major** — fill each column top→bottom,
  columns left→right.
- `column_major_increment`: index starts at **0 in the top-left** and increases
  along that path. Set = conIds **4816-4825 and 4833-4835**.
- `column_major_decrement`: index **decreases to 0** (0 = bottom-right; R→L,
  B→T). Set = **all other** conIds.

**PRIMITIVES ARE DIFFERENT — the pattern catalog does NOT apply to them.** A
primitive node (`class="prim"`) has **no `<conId>`** (verified: 1540's node
`has_conId=False`). Instead every primitive terminal serializes its real
**`termBounds` (pixel geometry) + `parmIndex` DIRECTLY** in the block-diagram
`<dco>`. So a primitive's per-index geometry is read straight from the XML — no
pattern lookup, ever. The catalog is a VI/subVI-render concern only.

**Consequence for primitive terminal resolution** (the thing I conflated): reading
the pane pattern was never the blocker — `termBounds` is already in the XML.
Ambiguity between **same-typed** terminals (e.g. 1540's delimiter vs format, both
`String`) is resolved by the **caller's wiring** (which control/constant feeds
each parmIndex) + semantic coherence, NOT by geometry or by NI doc order. See
[[reference_connector_pane_terminal_index]], [[feedback_use_resolve_primitive_skill]].

## "Validate a primitive's parmIndex->name against the NI doc connector-pane IMAGE (independent cross-check) — glyph terminal-role detection"
<!-- was memory: reference_glyph_terminal_validation -->

The strongest clean-room check on a primitive's terminal mapping is the NI
**public connector-pane doc image**, not caller wiring alone. The doc figure
draws the real icon at real bounds, so the icon's pixel box maps **1:1 to
`termBounds`**; each wire's **drop-in point** on the icon perimeter gives that
terminal's parmIndex a second, independent way, and the wire's **far-end label**
is NI's actual terminal NAME.

So every primitive's index+name should be validated as a **three-way cross-check**:
`<dco>` parmIndex  vs  image drop-in geometry  vs  image label. Agreement
corroborates; **disagreement is a bug flag** on the `primitives.json` entry (or on
our XML reading). Same-typed terminals (e.g. 1540's delimiter/format/array, all
String) are just where it matters most — types can't order them and no caller may
name them, so the image is the ONLY resolver there; everywhere else it's the
independent check. Caller wiring shows a terminal's *use* (name still inferred);
the image gives the label outright.

Applies to any primitive whose NI page shows a wired connector pane (nearly all
function pages; a few internal resIDs have none). For expanding nodes it validates
the NAMED terminals, not the positional `arg N` leftovers.

Method + validated PIL-only reference prototype (icon = largest non-wire-ink
connected component; error-cluster wire = olive 127,127,0 + sandwiched black core,
must be masked or it bridges the icon):
`docs/_internal/design/glyph-terminal-role-detection.md` (+ `..._prototype.py`).
Cross-referenced from `docs/_internal/maintainers/primitive-terminals.md`.
Prototype-stage; not yet a package module. See [[feedback_use_resolve_primitive_skill]].

## Case selector per-frame values live in the dataspace *.xml DFDS (not the BD heap); how to decode + correlate them to case nodes
<!-- was memory: reference_case_selector_dataspace -->

Case-structure per-frame selector VALUES are NOT in the block-diagram heap
(`*_BDHb.xml`) for the OpenG corpus — the `SelectStringArray`/`SelectRangeArray32`
elements case.py also reads are absent there. The real data is in the **main
dataspace `*.xml`** (DFDS), as `<DataFill>` clusters of shape:

```
{I32 displayed_frame, I32 range_count,
 Array[Cluster{I32 start, I32 end, U8, U8, I16 diagram_idx}],
 Array[String] value_strings, Cluster trailer}
```

- STRING selector: `start`/`end` index `value_strings` (a frame can match
  several, e.g. jpe/jpeg/jpg); numeric/enum: `start`/`end` are literal values.
- The frame in NO range is the implicit **Default**.
- `displayed_frame` (the leading I32) = the frame LabVIEW last showed → answers
  #81 (the saved displayed frame), now on `ParsedCaseStructure.displayed_frame`.
- pylabview emits each table TWICE (edit + run copy) → dedupe by content.

**Correlation (DFDS TypeID ≠ BD VCTP TypeID — two namespaces, don't cross-ref):**
sort case nodes by their `caseSel` `typeDesc TypeID(N)` (VCTP index), sort unique
tables by `DataFill` TypeID, and zip — both indices are assigned in the same
DCO-enumeration pass, so orders agree. Gate: apply only if counts match AND every
pair is kind-consistent (string table ⟺ string case). Boolean cases store no
table (True/False implicit) — exclude them from the zip. Verified on "Draw Image
from File__ogtk.vi" (5 cases): both string nodes zipped to the two string tables,
integers to numeric — kind cross-check confirms the order invariant.

**Case Insensitive Match (#58):** the select node's `objFlags` **bit 24**. Default
string matching is case-SENSITIVE (bit clear); LabVIEW 2015+ draws "A=a" (string
pink) at the case's bottom-left when set. Verified: set only on Draw Image's
file-extension case (must be insensitive — no lowercasing, lowercase-only values),
clear on empty-vs-nonempty string checks. pylabview does NOT decode this bit.

Implemented in `src/lvkit/parser/nodes/case.py`
(`parse_selector_tables` / `_apply_selector_tables`), threaded from `parser/vi.py`
via `main_xml`. Fixed #82 (was fabricating True/False for all non-boolean cases).
Renderer `_selector_label` + codegen `_build_frame_pattern` now emit multi-value
labels / `case "jpe" | "jpeg" | "jpg":` OR-patterns. See [[feedback_no_heuristics]].

### Case selector values in the heap (LabVIEW 2010+)

Verified against the stored label of the displayed frame (`selString/textRec/text`
of the `select`/`caseStruct` element, frame `dIdx`; LabVIEW omits `dIdx` when it
is 0) over a fixed corpus list (`tests/test_case_frame_labels_corpus.py`):

- `SelectRangeArray32` entries are `start`/`end` plus `startRangeType`/
  `endRangeType` (each omitted when 0). **0** = a lone value; **1** = a literal
  end of a range (`0..2` is `(0, 2, 1, 1)`); **3** = an OPEN side, whose number is
  filler (the selector type's limit: `0..` is `(0, 2147483647, 1, 3)`, `..-1` is
  `(-2147483648, -1, 3, 1)`, I16 `126..` is `(126, 32767, 1, 3)`). Both sides open
  is the whole domain: the error cluster's second frame, stored as `Error ..`
  (`Error ` plus the range text) with `SelectDefaultCase` FF, so it is not a
  default frame; one open side whose filler equals the bounded end is its "No
  Error" point.
- A string frame lists `SelectStringArray` indices (a frame can match several);
  the empty string is an element without text.
- Enum selectors are named `UnitUInt8/16/32` by pylabview; the type's kind is
  `ENUM`.
- A heap case's `SelectDefaultCase` is authoritative for its default frame and
  its `dIdx` (absent = 0) for the displayed frame. A dataspace table paired to it
  by order may belong to another case, so tables are applied only to cases
  whose values are not in the heap.
- A pre-2010 case has no `SelectRangeArray32`; its `dIdx` is a global diagram
  ordinal (e.g. 36, 38, 52 on 2-frame cases), not a frame index.
- Stored labels quote enum item names and strings (`"Up", Default`), pad with a
  space, and write a control character as a backslash code.

## Boolean and two-frame error case structures have NO default frame; only an error case with error-code frames has one (`Default`)

- **Boolean:** NI: "You cannot specify a default subdiagram if you wire a Boolean control to the case selector" (labview help, *specifying-a-default-subdiagram-for-case-structures*). Frames are `True`/`False`, never a Default marker.
- **Error, two frames (`No Error` / `Error`):** fully described (status Boolean), so no default. Never infer one (no "first frame without a value" fallback, no frame-0 rule).
- **Error with error-code frames (LV 2019+):** NI: "If you add more error cases without customizing the selector label of the Error case, the Error case changes to Default". The file stores it: `Enumerate Compute Nodes.vi` (measurement-plugin-labview) case uid 496 has `SelectDefaultCase 01`, no range on frame 1, saved label ` Default `. Label that frame `Default`; a frame storing status 1 reads `Error`, never `Error, Default`.
- **The No Error frame can also list codes** (`No Error, Error 18`, NI help *handling-errors-using-case-structures*).
- Rule of thumb: mark a Boolean/error frame default ONLY when the VI stores it.

## An error cluster wired where a Boolean is read means its `status`

Maintainer, 2026-11-12: "an error wired into Boolean uses the status… it's that way for case
structures, etc." The VI records such an input with the error cluster's own type, not Boolean (issue
#243: And 2243 in `PicoScope2000ExampleStreaming.vi` stores FlatTypeID 132, the `error IO` cluster).
lvkit reads it this way in two places: an error case structure's selector
(`codegen/error_path.is_error_selector`), and a catalog Boolean input marked `"error_cluster_status":
true` (And, Or, … in `data/primitives/boolean.json`) when the input itself is recorded with an error
cluster type or the wire into it comes from one (`codegen/error_flow.carries_error_cluster`).

## An Unbundle By Name element stored at -1 with no type carries the input

Issue #243, 10 Pico streaming VIs (LabVIEW 10.0, not saved broken: LVSR `BadNode`, `BadSubVI`,
`BadCompile` all 0): Merge Errors feeds an Unbundle By Name whose aggregate is a cluster with no
elements and whose one element stores `<i>-1</i>` with a Void type; the element feeds an And input
that stores the error cluster type (FlatTypeID 132, the same as Merge Errors' output). LabVIEW's own
recorded types say the element's wire carries the node's input, so in a VI not saved broken such an
element is the input value (`codegen/nodes/nmux._carries_input`; maintainer, 2026-11-13). In a VI saved
broken a -1 element keeps a real type of a field that no longer exists and "selects no field"; a -1
element with a real type in an unbroken VI is not seen in the corpus and stays a gap.

## Event Structure per-frame labels ARE reconstructable from EventSpec (ddoUID->FP caption + type code); only the displayed frame has faithful heap text
<!-- was memory: reference_eventspec_frame_labels -->

An Event Structure's BD heap stores the faithful selector text (`selString`/`textRec`) for the
**displayed frame ONLY**; other frames were showing bare `[N]`. This is NOT undecodable (an earlier
#75 note wrongly said EventSpec "needs an undocumented internal ID scheme"). FIXED in commit
`abf0421` (2026-07-21), `parser/nodes/event.py`.

Each `<SL__arrayElement class="EventSpec">` (under `EventNodeEvents` in the eventStruct heap) fully
specifies one frame's event:
- `diagramIdx` — the 0-based event frame this configures
- `ddoUID` — the SOURCE control's FP-heap DDO uid. Resolve to the control's caption via
  `*_FPHb.xml`: `fp_root.find(".//ddo[@uid='<ddoUID>']")` then the existing `extract_label()`
  (caption at `ddo/partsList/SL__arrayElement[@class='label']/textRec/text`) — the SAME lookup
  `vi.py::_parse_ddo` already uses. `ddoUID=0` = no source control (pane/app/filter/timeout event).
- `type` — event-type code. **Only 2 codes are clean-room confirmed**: `1073741826`=Value Change,
  `1073741825`=Timeout. Others (e.g. `-2147483645`=0x80000003, a filter-event) are NOT named —
  degrade to control-only or bare `[N]`, NEVER fabricate a type name ([[feedback_no_heuristics]]).

- `source` / `type` / `dynIndex` — a dynamic User Event has `source` 1, `type` 1000 and `dynIndex` k >= 1;
  a static event has `dynIndex` 0 (or none). k is the k-th row of the Event Registration refnum on the
  structure's dynamic terminal (`eventDynDCO`). That refnum's type lists one child per row (the u16
  fields `cfield0`, `cfield2`, `cfield4` = the row's event type, then the row's type index: pylabview
  `LVdatatyperef.py` `RefnumEventReg`), and for a user event row the child is a UserEvent refnum
  type whose own label is the row name. Every row takes the next index, whatever it registers (a control row too); a row that is a cluster
  (through its TypeDef) is followed by its elements, recursively, each taking an index, and an array row is one
  index. LabVIEW's stored labels: `<Accessor:Server RPC Methods.MeasurementService GetMetadata gRPC UE>` (cluster
  label, a dot, element label; Measurement Service V2 `Start Async.vi`, rows Server Stop, the cluster, dynIndex 1, 3, 4)
  and `[2] <#1>: User Event` for an array row (`Monitor for Stop.vi`, an unlabelled array: `#` and the row number).
  A cluster of registrations numbers its rows across its fields in
  field order; LabVIEW's stored label for such a frame is `<Field.Label>` (WaveGen's displayed frame:
  `[2] <Action.Event Data>: User Event`, field `Action`, row label `Event Data`). JKI `Results Status
  Update Process__core.vi`: type 104, rows `ResultStatusChanged`, `SuiteStatusChanged`, `Exit`,
  `TestStartedEventRef` (the row label, not the data cluster's own label). `graph/event_registration.py`.

Label format `[N] "Control": EventType` (control+type) / `[N] EventType` (no control) / `[N]`
(neither). Displayed frame's own `selString` still wins for its frame. Verified: VI Tester About.vi
→ Cancel/Website Button/copyrights Value Change; pco 9-frame struct → Timeout + Quit/Image Width
Value Change. To extend: add confirmed type codes to `_CONFIRMED_EVENT_TYPES` as they're verified.
Related: [[reference_case_selector_dataspace]] (case selector values live in dataspace DFDS, a
DIFFERENT mechanism — event labels are in the BD heap EventSpec, not the dataspace).

## A Conditional Disable condition is an expression tree; a node's `Tag0000` is its parent, an operator's `activePlot` its code (`FB` `||`, `FC` `&&`, `FD` `==`, `FE` `!=`)

Each frame of a Conditional Disable structure (`class="commentNode"`) has one
`SelectorInfoElement` in `commentSelInfoArray`, in frame order. Its
`activeDiag class="ExpressionInfo"` holds two lists:

- `Tag0000`: the condition's strings, hex-encoded (`[TARGET_TYPE, Windows]`). An empty
  list is the Default frame.
- `activeDiag`: the tree, one `TreeElt` per node. Frame 0 of an outside tester's VI
  (`Conditional Disable OR.vi`, LabVIEW 2025, condition
  `TARGET_TYPE == Windows OR TARGET_TYPE == Mac`, strings
  `[TARGET_TYPE, Windows, Mac]`):

  | node | `Tag0000` | `activeDiag` | `activeMarker` | `activePlot` |
  |---|---|---|---|---|
  | 0 | `FF` | `03` | `4` | `FB` |
  | 1 | `03` | `FF` | `-1` | `00` |
  | 2 | `03` | `FF` | `-1` | `01` |
  | 3 | `00` | `01` | `2` | `FD` |
  | 4 | `00` | `05` | `6` | `FD` |
  | 5 | `04` | `FF` | `-1` | `00` |
  | 6 | `04` | `FF` | `-1` | `02` |

  Read as: `Tag0000` is the index of the node's PARENT (`FF` for the one root). A node
  with no operands (`activeDiag` `FF`, `activeMarker` `-1`) is a string, and its
  `activePlot` (hex) is its index in the string list. Every other node is an operator:
  its `activeDiag` (hex) and `activeMarker` (decimal) are its two operands' node
  indexes, and its `activePlot` is the operator code. A single comparison is three
  nodes (root `FF`, two strings whose parent is `00`), so reading `Tag0000` as a node
  kind only happens to work there.

Evidence:
- 2026-11-03, a scan of all 5719 extracted `*_BDHb.xml` in the user cache after
  `scripts/extract_corpus.py` over the whole samples corpus: 113 conditions, every one a
  single comparison with code `FD`. **`FD` is `==`** by deduction: structures whose
  frames are `TARGET_TYPE` Unix / Windows / Mac (no Default) only work if each frame
  tests equality, since NI's docs say the first frame whose condition is TRUE is enabled
  (https://docs-be.ni.com/api/bundle/labview/page/configuring-conditions-for-conditional-disable-structures.html).
- 2026-11-04, the outside tester's own VI (shared on PR #241, Apache 2.0) with four
  frames: `TARGET_TYPE == Windows OR TARGET_TYPE == Mac`, `TARGET_TYPE == Unix`,
  `TARGET_BITNESS == 64 AND TARGET_TYPE != Mac`, and Default. **`FB` is `||`, `FC` `&&`,
  `FE` `!=`** from the tester's description of the conditions they entered. The parent
  layout above was checked against that VI's own bytes (lvkit extraction): every tree
  has exactly one node with parent `FF`, every leaf has `FF`/`-1` operands, and each
  operand's `Tag0000` is its operator's index.

`parser/nodes/disable_condition.py` reads the tree from its root by structure and checks
each operand's parent; an unknown code shows as `?` in the label
(`TARGET_TYPE ? Windows`) and is reported as a `value not read` problem on the VI.

## "BD <compressedWireTable> = LabVIEW's real routed wire geometry — DECODED + rendered by default (FAITHFUL_WIRE_TABLE=True, task #84 DONE); auto-router is the fallback"
<!-- was memory: reference_compressed_wire_table -->

Every block-diagram `<signal>` (wire) carries `<compressedWireTable>HEX</...>` =
**LabVIEW's actual routed wire geometry** (the bend points it drew). pylabview
stores it raw only.

**CURRENT STATE (task #84 COMPLETE — verify vs code, but this is what shipped):
lvkit DECODES it and renders LabVIEW's faithful geometry BY DEFAULT.**
- `render/wire_table.py` decodes single-net (`decode_wire_mid`) and fan-out
  (`decode_fanout`) blobs into bend polylines; endpoint-validated +
  orthogonality-checked so a wrong decode can't pass.
- Module constant `FAITHFUL_WIRE_TABLE = True` (in `parser/wire_table.py`,
  imported by `render/scene.py`). `parser/layout.py` pre-decodes each signal,
  keyed by **destination terminal uid** (exact identity lookup, no rounding).
- In `scene.py` (~1282): if the dest-uid has decoded geometry, use it for the
  wire's `mid` points; else fall back to the visibility-graph auto-router
  (~0.2% of wires — clean-orthogonal, just not pixel-faithful). Set
  `FAITHFUL_WIRE_TABLE=False` for the A/B baseline (byte-identical old output).
- **DO NOT remove the auto-router** (user decision): it's the A/B baseline AND
  the fallback for garbled/undecodable tables. See
  [[project_wire_routing_rearchitecture]] / [[reference_wire_lane_assignment]].

**Wire endpoints are ALWAYS the terminal centers, not the decoded geometry.**
scene.py builds each branch as `_compress([src_center, *mid, dst_center])` —
faithful/router only supplies the MIDDLE; the two ends snap to the terminals.
So a wrong terminal-center X (e.g. the Bundle field-terminal mid-box bug,
[[feedback_coercion_dot_placement]] neighbourhood) makes the final leg jerk
off LabVIEW's own path even when the geometry decoded perfectly. Fixing the
anchor (snap mux field terminals to the node edge) makes the endpoint agree
with the faithful geometry — see `_reposition_mux_terminals` in scene.py.

Payoff realized: pixel-faithful wires + ~400× faster than the A* router (decode
≈2µs/wire vs ≈823µs/wire; a full render dropped ~24%).

---
**Decode grammar (hard-won RE, now IN render/wire_table.py + tests — kept here
only because it's near-impossible to re-derive):**

*Single-net (2-endpoint):* `byte[0]=V` vertex count → `V-1` orthogonal segs.
`byte[1]=`seg-0 dir quadrant (`08`E/`04`S/`02`W/`01`N, screen coords y-down).
Next `V-2` bytes = per-bend sign bits (`00`=+axis, `01`=−axis; axes just
alternate H↔V — that's the compression). Next `V-2` bytes = seg lengths (last
seg implied by endpoint). **Length escape:** a length ≥256 is `0xff <hi> <lo>`
(so the blob is NOT always `2V-2` bytes — the old strict guard wrongly fell
back). Handled by `_decode_lengths()`.

*Fan-out (>2 endpoints):* a **linked-list/chain** token stream, NOT counted
splits. Layout `[V][flags][dir0][V-2 tokens][V-1 lengths in DFS order]`.
Tokens: BEND `00/01` (relative, ±axis); BRANCH bit `0x04` set (`05`=+tap,
`06/07`=−tap); `04` = MULTI-WAY junction (stays open across pops); `0x03` =
POP/leaf terminator (resume last junction's other child). `dir0` may be
COMPOUND (`0c=08|04` = source itself branches). `flags b[1]=0x01` = a sink sits
MID-WIRE (collinear tap, extra `0x02` STRAIGHT header byte). Fork direction/role
is UNDER-DETERMINED in the bytes (LabVIEW re-derives from terminal positions it
already has) → resolve the few free bits by validating leaf-ends against known
sink centers from termList; unresolvable ~0.2% fall back to the auto-router.

Fallback tail: dominated by OpenG type-templated copies of the same wire (e.g.
`Slice 1D Array` ×~19); the n=4 Slice shape (branch-token-position ≠ geometric
junction, ~2 segs deeper) resisted every general rule — left on safe fallback.

## "SVG renderer wire separation = post-routing interval-coloring lane pass (lane_pass.py); why router-integrated net-awareness lost the bake-off"
<!-- was memory: reference_wire_lane_assignment -->

Phase B of the lv-renderer wire work (#23 tangential, #25 junction dots). Shipped as `src/lvkit/render/lane_pass.py` (commit 5922e23). See [[project_wire_routing_rearchitecture]].

**The algorithm (USER'S design — interval-graph coloring / left-edge channel routing):**
Route every wire NOMINALLY with the plain router (untouched), then run a POST-routing pass:
1. Snap each branch strictly orthogonal (router endpoint stubs can be ~2px off-axis via `align_tol`; slicing on strict eps otherwise mangles them into diagonals). This also FIXED a latent bug: the plain router was emitting ~93 diagonal segments in one sample.
2. Slice branches into axis-aligned segments (H: track=y, interval=[x_lo,x_hi]; V: track=x, interval=[y]).
3. Per track, a wire's run is an interval bounded by src↔dst distance. Two DIFFERENT-net segments conflict only where their intervals OVERLAP (>~2px) and tracks are within one pitch (`wire_width + 2·casing ≈ 5px`). Union-find into conflict clusters.
4. Left-edge color each cluster: sort by lo, assign each segment the lowest lane whose occupants are same-net OR non-overlapping. SAME-net shares a lane for free (one signal). Lane k → base_track + k·pitch.
5. A segment that overlaps nobody stays on its track → DEAD STRAIGHT. Wires jog ONLY where they genuinely share a span — not to dodge a mere crossing.
6. Obstacle-aware: refuse an offset that would push a segment through a node/structure interior, out of confinement, or swing a tunnel/border face (leave it at nominal track).
7. Junctions: where two SAME-net branches stop sharing a coincident trunk and diverge → a dot (geometric `_last_common` walk, not exact point-prefix). A 3-way string fan-out → 2 dots.
HARD GATE: scan every output segment, assert zero diagonals (both dx,dy nonzero).

**Why this WON a 3-way bake-off (all measured on xml_loop_recursion / stacked_sequence):**
- **Variant A (per-wire HARD reservation — other nets' segments as obstacle rects):** tangential got WORSE (138→217) — a rect blocks CROSSINGS too, so wires kink to dodge perpendicular crossings that were fine; greedy sequential displaces into fresh conflicts. Also ~14s. DEAD END.
- **Variant B (net-aware COST FIELD in the router's Dijkstra — diff-net penalty + same-net bonus):** worked (tangential 34) but flat per-edge penalty on any overlap>1px forces jogs for brief grazes (bends 730 vs baseline 463 = kinky), emergent junctions unreliable, and ~14x slower (per-edge registry scan + grid inflation). Router became heavy/coupled (+217 lines, 6 knobs, weighted adjacency).
- **Hybrid (A's tap + B's diff-net cost):** best of those two (tang 29) but still kinky (730 bends) and ~19s — kinks vs tangential are a FIXED trade-off on any penalty mechanism (one knob slides between them).
- **Lane pass (winner):** tangential 35, bends 633 (baseline-straight; +150 is orthogonalizing the router's own 93 diagonals, a net FIX), 84 reliable dots, 0 diagonals, O(n log n) ~5ms (no perf regression), 936 tests pass, deterministic.

**KEY LESSON (load-bearing for future routing work):** wire separation is a COORDINATION problem — decide all wires' tracks TOGETHER — which belongs in an ORCHESTRATION pass over a GENERIC router, NOT baked into the router's per-edge cost (the layer hardest to make correct AND fast). Interval coloring is exact + O(n log n) because exclusivity is only needed for the span a wire actually occupies (bounded by src↔dst), and only between OVERLAPPING different-net intervals; same-net shares freely and its divergence gives junctions. See [[feedback_delegate_implementation]] (Opus designed/reviewed via rendered images, Sonnet agents implemented in worktrees).

## "LabVIEW Formula Node numeric oracle (issue #8) — source of the locked semantics test + the open ~/negative-bitwise anomaly and still-unsupported funcs"
<!-- was memory: reference_formula_node_oracle_issue8 -->

**Oracle source:** github.com/pragmatest-dev/lvkit **issue #8** — an outside tester ran `docs/formula_semantics_probe.md` (Script 1 main, Script 2 edge) in a real LabVIEW Formula Node and pasted RI (int32) / RF (double) / RX (edge) results in the comments. This is the ground truth the NI docs leave underspecified. The understood, consistent rows are locked as executing assertions in `tests/test_formula_semantics.py`. The repo holds the semantics; this note holds what is deliberately NOT locked (the open questions).

**Open anomaly — needs the maintainer's or the issue #8 tester's interpretation, do NOT guess a fix:** LV returned **2147483647 (INT32_MAX)** for `~0`, `~5`, and `-1 & 255`, while ordinary bitwise is normal (`12&10=8`, `12|10=14`, `12^10=6`, `1<<31=-2147483648` wraps, `-8>>1=-4`). So bitwise-complement and a negative `&` operand behave unlike two's complement (our Python `~` gives -1/-6, `&` gives 255). Inconsistent with both pure-wrap and pure-saturate (since `1<<31` wrapped to MIN, not MAX). Likely a probe/indicator artifact or a real LV quirk — excluded from the locked test until clarified. See [[feedback_no_heuristics]].

**getexp/getman — DONE (2026-06-22):** added `_lv.getexp`/`_lv.getman` (frexp-based, mantissa ∈ [1,2)).

**rand / sizeOfDim / N-D indexing — DONE (2026-06-23):** `rand()`→`_lv.rand` (`random.random()`; runtime-nondeterministic by design, codegen stable). `sizeOfDim`→`_lv.size_of_dim(arr, dim)` (natural nested convention: dim 0 = `len(arr)`, deeper dims descend; oracle `sizeOfDim(A,0)=5` ✓). N-D indexing: AST `Index.name:str`→`Index.base:Expr` + parser chained-subscript loop, so `a[i][j]` reads and writes emit native nested Python indexing. The oracle's apparent 2-D dim *reversal* dissolved — `sizeOfDim(B,0)=3` means the tester's B was entered 3×2, so the natural convention is correct (not a guess). **Still a known divergence (not implemented):** LabVIEW array index OOB → element default (0); lvkit raises `IndexError` for ALL dimensions — orthogonal, would require routing every `a[i]` through a safe-index helper.

Still UNSUPPORTED (fail loud): nothing from the probe remains except the `~`/negative-bitwise anomaly below.

**Script 2 edges (div0 / sqrt(-1) / domain) — DONE (2026-06-22):** the maintainer confirmed the rationale — *a Formula Node has no error terminal, so LV coerces to IEEE `inf`/`nan` instead of trapping*. Implemented non-raising `_lv` wrappers (`div`, `powf`, `sqrt`, `ln`, `log10`, `log2`, `asin`, `acos`, `acosh`, `atanh`; `rem`/`lvmod` guard zero divisor). Emitter routes domain funcs through them; `/` wraps to `_lv.div` unless the divisor is a nonzero literal; `**` wraps to `_lv.powf` unless the base is a non-negative literal (so `2**n` stays the plain operator, no churn). Locked in `tests/test_formula_semantics.py`. Matches oracle: `1/0→inf`, `0/0→nan`, `sqrt(-1)→nan`, `ln(0)→-inf`, `(-8)**(1/3)→nan` (was a Python *complex*, a latent bug), `0**0→1`. See [[project_formula_node_rc1]].

**Pre-existing non-determinism — FIXED (2026-06-23, branch `deterministic-codegen-ordering`, commit `ebc6daa`).** Codegen output varied with `PYTHONHASHSEED`: per-VI node UIDs live in sets, and ordering-sensitive steps iterated them, so independent parallel ops (and their collision-suffix names `output_array_696`↔`_999`) swapped between runs. Root: `get_operation_order` / `_sort_inner_uids` did `add_nodes_from(set)` + `nx.topological_sort` (hash-tied), plus `_get_children_of` and the `get_operations` disconnected-append iterated sets. Fix: shared `_node_order_key` (VI base, then numeric object id) in `graph/core.py`, applied at every order-materializing site + `nx.lexicographical_topological_sort(key=...)`. Regression guard: `tests/test_determinism.py` generates `samples/DAQmx-Digital-IO/In.vi` (a parallel-tier VI) under 3 hash seeds and asserts byte-identical output. See [[project_parallel_execution_gap]].

## "LabVIEW ordered-comparison primitives share ONE identical 2-scalar->bool pane; the operator is resolvable ONLY from logical context, never the pane — and the resIDs were historically complement-mislabeled"
<!-- was memory: reference_comparison_prim_operator_from_context -->

The LabVIEW ordered comparisons (`<`, `>`, `<=`, `>=`) all serialize with an
**identical connector pane**: two polymorphic scalar inputs (idx2 = TOP = `x`,
idx1 = BOTTOM = `y`; codegen emits `in_2 <OP> in_1` = `x OP y`) and one boolean
output. So the pane/terminal types CANNOT distinguish them — the operator is
recoverable ONLY from the surrounding dataflow's logic. Equal?/Not Equal?
(symmetric) are the easy ones; the four ordered ones need a *forcing* context.

**Forcing contexts that actually pin an ordered operator (clean-room):**
- **Assertion fail-frame polarity** — e.g. JKI `failUnlessEqual.vi` tolerance
  branch: idx2 = `|x-y|` (Subtract->Abs), idx1 = `|delta|` (Abs); TRUE frame =
  pass = within-tolerance forces `|x-y| <= |delta|`.
- **Pluralization idiom** — JKI `TextTestRunner run.vi`/`processResult.vi` port
  CPython unittest `"Ran %d test%s"`: a Select gates the `'s'` suffix on the test
  count vs 1 (FALSE at count==1 -> singular, TRUE at count>=2 -> plural), forcing
  `count > 1`.
- **Wait-with-timeout loop** — OpenG `Close Generic Object Refnum`: loop stops on
  `elapsed >= timeout` (`<` would break at entry); forces `>=`.
- Then **bijection** over the six ops closes the last one.

**Trap this caught (fixed 2026-08-18):** three of the six were complement-
mislabeled in `data/primitives.json` — 1104 Greater?->Less Or Equal?, 1110
Less?->Greater?, 1111 Less Or Equal?->Less? (1102/1103/1105 were already right).
Correct pairs: `==`/`!=` (1102/1105), `<=`/`>` (1104/1110), `>=`/`<` (1103/1111).
Lesson: when ONE ordered comparison is proven wrong, DON'T assume a uniform
"complement-swap" — enumerate all permutations and force >=2 of the three
unknowns from independent contexts (the third follows by bijection). My initial
two-hypothesis framing missed the actual (third) permutation.

Operands arrive through case/loop tunnels the raw block-diagram wire table shows
as `?`; resolve them via `get_vi_context` (the codegen layer threads tunnels) or
read the generated Python. See [[feedback_primitive_polymorphism]],
[[feedback_use_resolve_primitive_skill]].

## "LabVIEW BD zPlaneList is FRONT-to-back — document index 0 is the FRONTMOST object (drawn last / occludes), higher index = further back. Verified against issue-35 reference."
<!-- was memory: reference_zplanelist_front_to_back -->

A block-diagram diagram's `zPlaneList` (the geometry walk's iteration order) is
ordered **FRONT-to-back**: the element at document **index 0 is the FRONTMOST**
(it occludes everything behind it); each later element is further back.

To PAINT correctly, draw **back-to-front**: the highest zPlaneList index first,
index 0 LAST (so it lands on top). In render terms, if you capture a paint rank
= document index (`Layout.z_order`), sort a container's siblings **descending**
by that rank before drawing.

**Evidence (clean-room):** issue #35 repro ("Objects not correctly hidden by
structures.vi"). Two overlapping For loops: the big loop `43` is at root
zPlaneList index 0, the small top-left loop `173` at index 4. The reference
screenshot (`ref-labview.png`, zoom the overlap corner) shows the **big loop
`43` IN FRONT**, occluding the small loop's bottom-right corner. So index 0 =
front. The plan had claimed "backmost first" — that was WRONG; do not trust it.

**How to apply:** when consuming zPlaneList order for paint, the FRONT object is
the LOW index and must draw LAST. See
[[feedback_dont_defend_fossilized_decisions]] and
[[feedback_verify_render_against_reference]].

## "Coercion dots sit on the terminal's BORDER on the wire-ENTRY side, never in the middle of a glyph"
<!-- was memory: feedback_coercion_dot_placement -->

Coercion dots must sit on the **border of the destination terminal**, on the
**side the wire actually enters** — never in the middle of the terminal's glyph.

**Why:** a dot at the terminal CENTER lands on top of a big border-terminal
glyph (a For-Loop's **N** count terminal, tunnels) and obscures its label. And
the entry side is geometric (toward the source), not the terminal's role
default — a wire can enter N from any side.

**How to apply:** place the dot at the edge of the terminal's box crossed by the
ray from the terminal center toward the wire's entry stub. In the renderer:
`render/scene.py::_entry_edge_point(center, bounds, toward=dst_in)`; the
terminal's box is `layout.node_bounds[raw_dst]` (heap termBounds, keyed by
terminal uid — NOT only `border_terminals`, which omits N). The arith-primitive
path (`_arith_coercion_dots`) already seats dots on the input edge via
`_wire_edge_point`. Fixed 2026-07-11 on lv-renderer.

**Corollary:** the `i` (iteration) terminal is an OUTPUT — a coercion dot must
NEVER appear there (coercion is on inputs only). See [[project_task_list]] #11.

## "A .lvclass records its parent in the XML <Item Type=\"Parent\" URL=.../> OR the binary ParentClassLinkInfo — not always both; URLs are relative to the .lvclass FILE-as-directory"
<!-- was memory: reference_lvclass_parent_from_xml_item -->

A `.lvclass` records its **parent class** in one of two places, and NOT every
non-root class has both:

1. **Plain XML** `<Item Name="X.lvclass" Type="Parent" URL="../../X/X.lvclass"/>`
   (inside a `Parent Libraries` group) — carries the parent NAME **and a relative
   URL straight to the parent file**. This is the richest source.
2. **Binary** `NI.LVClass.ParentClassLinkInfo` property (LabVIEW-base64) — name
   only, no clean path.

The LabVIEW-Icon-Editor classes (e.g. `Icon Framework.lvclass extends Layer`)
carry ONLY the XML Item — no binary property. So "no `ParentClassLinkInfo` ⇒ root"
is WRONG: it silently drops inheritance, and every method the class calls **by
inheritance** (a dispatch method declared on an ancestor, e.g. `Layer`'s
`GET_LayerData.vi` called on an `Icon Framework` object) becomes unresolvable —
the SubVI renders as a bare box and the web can't stage it. `parse_lvclass` must
read the Item (prefer it; fall back to the binary).

**`.lvclass` URLs are relative to the class FILE treated as a DIRECTORY.** Member
VIs read `../X.vi` and the parent reads `../../X/X.lvclass`; resolve against
`lvclass_path` ITSELF (not its parent dir) so the extra leading `..` is absorbed:
`Path(lvclass_path) / url` → correct. The parent commonly lives in a **sibling
subtree** (`../../Layer/`), so a directory walk up from the child can NOT reach
it — only the URL does.

**A `PTH0` record's path type.** After the tag and a 4-byte length, a `PTH0` record
holds a 2-byte path type, a 2-byte component count and the components (each a
length-prefixed string): `PTH0 <len> <type> <count> <components>`. The type is 0
(absolute), 1 (relative) or 2 (Not a Path) -- NI's public Path Type values (0 absolute,
1 relative, 2 Not A Path); every record in the sample corpus is one of these, and
absolute includes UNC paths. A relative path whose first component is empty goes up a
level (the same empty component the link-table paths use below). lvkit writes a saved
path as `Path("/C/Users")`, `Path("test.xml")` or `NotAPath` (netlist-language.md §10.3);
a record of any other type is unreadable and keeps its type.

**Every dependency has a recorded PATH — in the link tables.** LabVIEW stores a
`PTH0` path record for EVERY file a VI references (it's what it uses to relink /
to prompt "find <this file>" when one is missing), spread across `_LIvi.bin`
(VI-level), `_LIbd.bin` (block diagram), `_LIfp.bin` (front panel). Each `PTH0`'s
components ARE the caller-relative path (leading empty pops a level, like
`ParsedDependencyRef.resolve_against`) and its LAST component is the file leaf
(`.vi`/`.lvclass`/`.ctl`/`.lvlib`). Parse ALL of them into a leaf→path index so
CLASSES and TYPEDEFS resolve by path too, not just SubVIs — then the whole
closure is path-driven and web==desktop (no name-search). Keep the index SEPARATE
from the dep set (only supply a path to an already-collected dep) — unioning
leaf-keyed refs as new deps makes a library-prefixed dep's bare leaf shadow it
into a duplicate node (broke class private-data field resolution). A nested
typedef used only inside another type (e.g. an enum inside a cluster) has NO
`PTH0` link and resolves via the type system inline — that's the one thing not
in the path index, and it needs no file staging.

**Member URLs of a `.lvlib` / `.lvproj` / `.lvclass` are relative to the container FILE treated as a folder (LabVIEW 2010+), to its folder in a LabVIEW 8.x save.** Measured over every container in the sample corpus (member `Item` URLs; `.tmp` scan of which base holds the file): every `.lvlib` member URL (LVVersion 13–21: 2,028 of 2,030 resolve file-as-folder, 2 name absent files), `.lvproj` 10–21 and `.lvclass` 10–21 resolves as `<container>/<url>` (`../X.vi` is X.vi beside the container); the LVVersion 8.2 `.lvclass`/`.lvproj` files (17 + 16 URLs) write `X.vi`, relative to the container's folder. A class's `Class Private Data` URL (`X.ctl`, no `..`) is INSIDE the `.lvclass` (the control is embedded; no file is at that URL for any of the 155 corpus classes that list one).

**A VI records its own class or library in a `VILB` link record ("VI To Lib Object Ref") whose `LinkSaveQualName` is empty** — e.g. `["", "", "TextTestRunner.JUnitXML.lvclass"]` from a method in the class's `protected/` subfolder. When pylabview decodes `LIvi` into the main XML the record is there as XML, not in a `_LIvi.bin` sidecar.

**An absolute `PTH0` (`TpVal="0"`) starts with a drive letter (`C`) or an empty token (the current drive's root: `["", "Program Files", "Pico Technology", ...]`); a `<vilib>`/`<userlib>` path is also `TpVal="0"`, told apart by its symbolic first token.**

**Follow the URL, never rglob.** Ancestor resolution must follow each class's
recorded URL and STOP at the bare name when the file isn't vendored — do NOT fall
back to a climb-and-`rglob` filesystem scan for a URL-declared parent. A class in
a throwaway/tmp tree with an unvendored parent will otherwise rglob a giant
unrelated root (it climbs 6 levels then `rglob`s) — a real hang seen in
`_build_ancestor_chain`. URL-following keeps class/parent resolution fully
path-driven and IDENTICAL on web and desktop (no file scans). Related:
[[feedback_path_is_the_node_key]], [[feedback_no_heuristics]].

## A decoration's positive ``ImageResID`` names a DSIM (embedded-picture) resource section; the top-level `<stem>.xml`'s `<PICC>`/`<DSIM>` blocks map Section Index -> file (issue #82)

A block-diagram decoration (`class="cosm"`, and `class="attachment"` — see
below) carries an `<image><ImageResID>N</ImageResID></image>`. The
Decorations-palette shapes (Flat Frame, Thin/Thick Line, Thin/Thick Line with
Arrow) always use NEGATIVE ids (`-35`, `-233`, `-502`, ...). A **positive** id
is a different thing entirely: a resource **Section Index** into the VI's own
extracted top-level `<stem>.xml` (the sibling of `<stem>_BDHb.xml`), which
records index -> file for two resource kinds:

```xml
<PICC><Section Index="2" File="..._PICC2.bin"/><Section Index="3" File="..._PICC3.bin"/></PICC>
<DSIM><Section Index="4" File="..._DSIM.bin"/></DSIM>
```

- **DSIM** ("Dynamic Size Image") sections hold an embedded PICTURE the
  developer pasted onto the diagram (LabVIEW's Picture decoration / a picture
  control's default, on the BD it's the "cosm" catch-all). The section's raw
  bytes are a small binary preamble (size/scaling fields LabVIEW itself needs)
  followed by a standard PNG. The PNG payload is found by its own signature
  (`\x89PNG\r\n\x1a\n`) and ends at the first `IEND` chunk's CRC (+8 bytes past
  the `IEND` tag) — verified on issue #82's repro: PNG at DSIM offset 46,
  1402x1122 RGB, carving reproduces the embedded picture byte-for-byte.
- **PICC** ("Generic block") sections hold per-instance geometry a decoration's
  `<ImageInternalsResID>` names — see the next entry for the byte layout.

The drawn footprint is the decoration's own on-diagram `<bounds>`, NOT the
PNG's intrinsic size (issue #82's repro: a 1402x1122 PNG scaled into an
803x643 box) — LabVIEW always stretches a pasted picture to whatever box the
developer sized it to. Implementation: `parser/image_resources.py`
(`resource_sections`/`resources_for_heap`, `carve_png`), threaded into
`parser/layout.py`'s `_LayoutBuilder` as an optional `resources` map (default
`None` -> no picture/PICC resolution, today's behavior for every caller that
doesn't pass one) and carried on `Layout.images: dict[uid, bytes]`; rendered by
`render/glyphs/decorations/picture.py`'s `PictureGlyph` (a plain `<image>`,
smooth-scaled — NOT the `.lv-raster`/`pixelated` treatment connector-pane icon
pixel art gets, since this is arbitrary photographic artwork).

## PICC section byte layout: a 4-byte header then BE-int16 `(y, x)` point pairs — absolute LabVIEW pixels, same frame as the owning element's `<bounds>` (issue #82)

A PICC section (see above) named by a decoration's `<ImageInternalsResID>`
decodes as: a 4-byte header (purpose not yet decoded — every sample seen so
far is a distinct 4-byte value, `00 02 01 02` / `00 92 09 02`, so it likely
carries a style/type discriminator, not a length) followed by
`(len(data) - 4) / 4` points, each **two big-endian signed int16 in `(y, x)`
order**. Verified byte-for-byte on issue #82's repro:

- `PICC3 = 00 02 01 02 | 02 3d 06 78 | 03 1c 04 ce` decodes to `(y=573,
  x=1656)` then `(y=796, x=1230)` — i.e. `(x, y)` points `(1656, 573)` and
  `(1230, 796)`, the real endpoints of a Thick-Line-With-Arrow (`cosm`
  `ImageResID -502`) whose own `<bounds>` is `(572, 1230, 797, 1657)`
  (top/left/bottom/right) — the TOP-RIGHT/BOTTOM-LEFT diagonal, not the
  main (top-left/bottom-right) diagonal `line_endpoints()`'s bounds-only
  guess draws.
- `PICC2 = 00 92 09 02 | 01 01 01 7c | 02 5c 02 63` decodes to `(y=257,
  x=380)` then `(y=604, x=611)` — the endpoints of a `class="attachment"`
  label leader, running from the label's own corner to the target picture's
  top edge. Note these points do **not** lie on the attachment element's own
  (small, unrelated) `<bounds>` — an attachment's `<bounds>` is a hit-test
  rect, not the leader's drawn extent; the real line is wherever the PICC
  points say, absolute.

These are ABSOLUTE LabVIEW-pixel coordinates in the SAME frame as the owning
element's own `<bounds>` (`_rect()`'s `(top, left, bottom, right)` ->
`(x1, y1, x2, y2)`) — decode with the identical walk offset (`ox, oy`) the
element's bounds gets in `_LayoutBuilder._visit`, never the element's own
`(ax1, ay1)` (which already has the offset baked in). Implementation:
`parser/image_resources.decode_picc_points`.

**Head/tail convention (inferred from the two samples above, not from the
4-byte header):** in BOTH decoded pairs, the FIRST point sits at the
originating label's edge and the SECOND at the target's edge, and in both
cases LabVIEW draws the arrowhead at the target end (confirmed against the
issue #82 reference image) — so `points[0]` is the tail, `points[-1]` is the
head. This is a positional-order fact read off real data on two independent
decorations, not a "closest to X" geometric heuristic; if a future sample
contradicts it, the 4-byte header is the next place to look for an explicit
head/tail flag.

## `class="attachment"` is a distinct heap element from `class="cosm"` — a label-to-object leader/pushpin, only drawable when it carries an `ImageInternalsResID` (issue #82)

Besides `class="cosm"` (Decorations-palette shapes + embedded pictures, see
above), a diagram's `zPlaneList` can hold `class="attachment"` elements — the
leader LabVIEW draws from a free label to the object it's attached to (the
"pushpin"). Two different roles show up under the same class, distinguished by
which optional children are present:

- **A drawable leader**: carries `<ImageInternalsResID>` (a PICC section, see
  above) and an `<attachedObject uid="..."/>` naming the target node. Decode
  its PICC exactly like a `cosm` arrow's; draw a leader line/arrowhead at the
  decoded absolute endpoints. Issue #82's repro has one (uid 947, `ImageResID
  -770`, internals PICC2, target uid 842 — the embedded picture).
- **A bare marker**: NO `<ImageInternalsResID>` and no `<attachedObject>` — a
  tiny (12x12px in the repro) placeholder with `ImageResID -771`. It has no
  decodable line geometry and (checked against the issue #82 reference image)
  draws NO visible mark at all in the static diagram — it's LabVIEW's
  invisible drag-handle for the label's attachment behavior, not something
  with its own paint. Render as **nothing** (never a `FallbackGlyph` dashed
  box — a box there is pure noise no reference image ever shows).

This is a SEPARATE mechanism from a free label's own `<attachment uid="X"/>`
CHILD element (`ParsedFreeLabel.attach_uid`, `parser/nodes/free_label.py`) —
that's the label pointing AT one of these `class="attachment"` elements by
uid; the `class="attachment"` element itself is the thing this section
describes, with its own bounds/image/internals in `zPlaneList`.

## A cluster constant's `paneHierarchy`/`zPlaneList` carries every field's REAL geometry, in the front-panel typedef-editor's OWN (unrelated-scale) coordinate space — recovered by extent-normalizing, not by the pane's own `<origin>` (issue #45 reopened)

A block-diagram cluster constant's `dco class="bDConstDCO"` → `ddo
class="stdClust"` carries its own `<bounds>` (the real drawn box) and a
`<paneHierarchy class="pane">` child. That pane's OWN `<partsList>` (5-6
entries) is chrome only — a "Pane" caption + scrollbar-corner `cosm` parts —
**not** the fields. The fields live in the pane's `<zPlaneList>`, one
`SL__arrayElement` per field, `class` naming the field's control kind
(`stdString` / `stdRefNum` / `stdBool` / `stdNum` / `stdPath` / `absTime` /
`indArr` / `stdClust` for a NESTED cluster field / …). Each field element has
the exact same shape as any top-level constant DDO: a `<bounds>` (the field's
full box, caption included) and a `<partsList>` whose non-`label` parts union
to the VALUE box (`_const_value_box`) and whose first `class="label"` part is
the name caption (`_const_label_box`) — hidden when its `<objFlags>` bit
`0x8` is set, exactly like `_LayoutBuilder._record_label_hidden`. Verified on
Graphical Test Runner "Main UI" ddo uid 13666 ("SMUI Template App Data", 23
fields): only 6 of 23 fields have a visible caption; the other 17 have their
caption hidden and draw value-only.

**The coordinate trap:** a field's own `<bounds>` are numbered in the
typedef front-panel EDITOR's coordinate space (e.g. `(2000, 1000, 2020,
1040)`, hundreds to thousands) — a completely different scale from the
pane's own `<bounds>` (tens, e.g. `(3, 3, 121, 1028)` relative to the ddo's
own origin) or its `<origin>` (a scroll-position field, `(334, -317)` on the
verified example) — `<origin>` is NOT a translation offset into the field
coordinate space and using it directly misplaces every field. The two
spaces reconcile only through NORMALIZATION: the verified example's 23
fields' COLLECTIVE extent (min/max over every field's value-box AND
label-box rect) is **exactly** `118 × 1025` px — identical, to the pixel, to
the pane's own real inner content area (`<bounds>` inset from the ddo's own
origin: `121-3=118`, `1028-3=1025`). I.e. in a cluster constant the fields' extent fills the pane;
every field is shown, and the extent-to-pane-area ratio is the correct
mapping scale (1.0 in every verified case — pure translation; implemented as
`min(inner_w/extent_l, inner_h/extent_t)` so a future mismatched extent falls
back to a uniform, non-distorting scale rather than a per-axis stretch).

**Extracted geometry is relative, not absolute.** `_cluster_field_geoms`
returns a `ClusterGeom` (`width`, `height` = the cluster's own real
`_const_value_box` size; `fields` = each `ClusterFieldGeom`'s `value_rect`/
`label_rect` relative to that box's OWN `(0, 0)` origin) — never pre-baked
against a specific drawn position. A caller (the glyph, at draw time) fits
this into whatever real box it's ACTUALLY drawing at via ONE uniform scale,
`s = min(box_w / width, box_h / height)`, then translates: a field's
on-screen rect is `(box_x1 + s*x1, box_y1 + s*y1, ...)`. At the top level
(a cluster constant drawn at its own real heap box) `s` is always `1.0` —
pure translation. This composes correctly across recursion levels without
the extractor ever needing to know its caller's target box size.

**Two heap shapes carry a nested cluster that the RENDERER actually
recurses into — `_cluster_shape` finds both, generic over the field's own
class:**

1. **A field directly `class="stdClust"`** — recurse using the field
   itself, into its own `<paneHierarchy>`/`<zPlaneList>` exactly like a
   top-level ddo. Verified two levels deep in one VI (heap-uid chain
   752→769→903: a `typeDef`-wrapped constant's inner `stdClust` PART 769 has
   a field "test error", uid 903, itself `class="stdClust"`, with its own 3
   sub-fields status/code/source).
2. **A cluster used as a named `.ctl` typedef control** — the ddo's own
   class is `"typeDef"`, and the real `stdClust` shape is embedded as ONE
   `partsList` PART (identified by carrying its own `paneHierarchy`, never
   by name/position) — `_cluster_shape` unwraps this transparently, so a
   typedef-wrapped cluster constant gets full real geometry the same as a
   bare one (no special-cased fallback).

See `lvkit.parser.layout._cluster_shape` / `_cluster_field_geoms` for the
implementation and
`tests/test_parser.py::test_cluster_field_geoms_maps_real_field_geometry`
and `test_array_element_cluster_geometry_typedef_wrapped` for fixtures
covering both triggers plus the coordinate mismatch.

**A THIRD heap shape exists: a data-typed refnum's own registered payload.**
A control whose own class is something else entirely (verified:
`class="stdRefNum"`) can carry a nested cluster (or scalar) as its own
DIRECT `<ddo>` CHILD — not inside its `partsList`, a sibling of it — the
SAME convention an array ddo's element control uses (see below). Verified
on GTR's "SMUI Template App Data" cluster: a User Event refnum field
(`ResultChangedRef`, real heap box height 206px) has a nested ddo (uid
14006, `<bounds>(5, 31, 201, 106)` relative to the field's own origin —
bounds `75×196`) that decodes to the SAME cluster type as the field's
graph-level `LVType.element_type` (`kind=CLUSTER`, matching field names).

**The refnum's real per-field heap `<bounds>` is genuine, per-field, and
NEVER a size to compact or re-flow** — cross-checked against the field's
`.ctl` typedef: some User Event refnums are truly EXPANDED in this VI
(`ResultChangedRef` h=206, `SuiteChangedRef`/`TestStartedEventRef` h=83),
others genuinely COMPACT (`AbortEventRef`/`ExitEventReference`/`TextStream`,
h=48 each). The field's box size and position come straight from these
real bounds, same as any other cluster field — `_cluster_field_geoms`,
`ClusterFieldGeom.value_rect`/`label_rect`, and the cluster's
extent-normalize scale are UNCHANGED for a refnum field.

**What DOES vary, and is the actual heap-recorded signal, is whether the
box's CONTENT draws "compact" (a small type-mnemonic badge) or "expanded"
(the registered payload's own REAL per-field elements, dimmed, filling the
box).** This is `_refnum_type_display_expanded` in `parser/layout.py`: the
refnum's own `partsList` carries a `multiCosm` part (drawing the
type-display's background) whose `<index>` is the discriminator — verified
on all 5 `stdRefNum` instances in this VI: every EXPANDED one
(`ResultChangedRef`, `SuiteChangedRef`, `TestStartedEventRef`) has
`<index>1</index>` on that `multiCosm`; every COMPACT one (`AbortEventRef`,
`ExitEventReference`, `TextStream`) omits `<index>` entirely (LabVIEW's own
default, 0). The field's real `<bounds>` height independently agrees with
this bit on every verified instance (expanded ones are taller), but the
renderer reads the `<index>` directly rather than inferring expand/compact
from size. Either state renders the payload as a TYPE, never as editable
VALUE glyphs (F/0/testPass) — a refnum's payload data only ever appears
elsewhere (e.g. an Event Structure's own data node).

**LabVIEW is a visual language: every refnum draws as a clean-room dog-ear
frame (a folded-corner box) + a kind symbol (from `LVType.ref_type`) + a
TERMINAL showing the payload's TYPE — `render.glyphs.nodes.refnum_glyph.
RefnumGlyph`** — never bare wrapped text ("UserEvent Refnum"). For the
COMPACT case the terminal is a small `TypeTerminalGlyph` badge (the
payload's `style.type_repr` mnemonic). For the EXPANDED case the terminal is
the payload's own REAL per-field elements — composed by the SAME recursive
`render.nodes._cluster_value_glyph` a genuine nested cluster field uses,
wrapped `DimmedGlyph` (the established `lv-disabled-mask` wash) — positioned
at the heap's OWN recorded placement within the refnum's box, never
centered or invented: `parser.layout._refnum_payload_layout` reads the
payload `<ddo>`'s own `<bounds>` (verified relative to the REFNUM's raw-
bounds origin, the same "relative to the owning ddo's top-left" convention
every `partsList` part uses) and expresses it as 0..1 FRACTIONS of the
refnum's own native box (`RefnumPayload.offset`) — fractions survive ANY
later uniform rescale of the refnum's drawn box exactly, since every scale
this renderer ever applies is uniform (never per-axis). `RefnumPayload.geom`
is the payload's own self-contained `ClusterGeom` (`_cluster_field_geoms`
applied to the payload `<ddo>`, recursing exactly like a genuine nested
cluster field's `ClusterFieldGeom.nested` does — including a further-nested
GENUINE value cluster inside the payload, e.g. `ResultChangedRef`'s "test
error" field, which still draws real box-in-box VALUE glyphs per rule 6:
only a field whose OWN kind is CLUSTER ever draws editable-looking value
content, dimmed here only because its PARENT terminal is).

A class-typed field (`LVType.classname` set — verified heap ddo class
`udClassDDO`) is NOT a `RefnumGlyph` at all: LabVIEW draws a class as a
CUBE, not a reference frame, so it gets its own `render.glyphs.nodes.
class_glyph.ClassGlyph` (a clean-room isometric-cube outline + the class's
short name) — replacing the earlier bare "LabVIEW Object" text box.

An EARLIER revision of this renderer recursed into the nested `<ddo>` and
composed the field as a fully-expanded nested `ClusterConstantGlyph`
showing VALUE glyphs — wrong regardless of expanded/compact state, since a
refnum's payload is a type, not data. A maintainer review against
reference LabVIEW renders (a compact User Event control and a compact
Queue control) first corrected this toward "always compact, flattened
'name: type' text rows for the expanded case" — also wrong on two counts:
it doesn't match this VI's own heap (which genuinely records some refnums
expanded, confirmed against the `.ctl` typedef), and LabVIEW never draws a
control as spaced text — every element is a real positioned glyph. The
current implementation reads the heap's own recorded bit (`<index>`) AND
the payload's own real per-field geometry, and composes real recursive
element glyphs at every level instead of assuming a fixed answer or
flattening to text.

**Per-kind refnum symbol + terminal chrome are verified against the
maintainer's reference images (57/59 User Event, 58 Queue) AND, for kinds no
reference image covers, against NI's own public docs.** The User Event kind
symbol is a FILLED CIRCLE (`refnum_glyph._kind_user_event`) — an earlier
arc/radar mark was wrong; 57 and 59 both clearly show a solid circle, and
NI's own "Generate User Event" function icon (fetched from
`unofficial-lvdocs.github.io/glang/GenEvent.gif` — a public mirror of the
same NI-published `docs-be.ni.com` content) independently shows a circle
with a small interior mark, confirming the outer shape. The compact
`TypeTerminalGlyph` badge draws a DASHED border in the FIXED
`Theme.refnum_terminal_border` pink, NOT the payload's own wire color — 57
(string payload, "abc") and 59 (class payload, "OBJ") both draw the SAME
dashed pink box, so it's fixed terminal chrome; the payload wire color tints
only the mnemonic TEXT.

For kinds with NO maintainer reference image, the actual LabVIEW pictograph
was fetched from NI's public docs (via the `unofficial-lvdocs.github.io`
mirror of `docs-be.ni.com` content — same clean-room source class the
codebase already cites elsewhere, e.g. `scripts/build_ni_function_catalog.
py`) and re-drawn as a simplified clean-room motif, never traced pixel-for-
pixel:
- **Queue** (`_kind_queue`): a 3-compartment comb with a line entering left
  and an arrow exiting right — from the "Obtain Queue" function icon
  (`glang/creatque.gif`), whose own pictograph is exactly this comb+arrow
  shape (a stack of separate bars, the earlier guess, was wrong).
- **Notifier** (`_kind_notifier`): an exclamation mark in a ring — from the
  "Obtain Notifier" function icon (`glang/creatnot.gif`), a circled "!" (a
  pennant-on-a-pole, the earlier guess, was wrong).
- **Menu** (`_kind_menu`): 3 stacked horizontal bars of decreasing width, no
  enclosing box — from the "Types of Refnum Controls" page's Menu Refnum
  icon (`lvhowto/noloc_env_menuref.gif`), a menu-item list with no border.
- **Generic fallback** (`_kind_generic`, covers `LVObjCtl`/`EventReg`/
  `DataLog`/anything unmapped): a 2x2 grid with one cell filled — from the
  same page's VI Refnum icon (`lvhowto/noloc_env_viref.gif`), a 2x2 grid
  with one cell highlighted (the earlier ring+dot guess is replaced).

Every `noloc_env_*ref.gif` icon on that NI docs page independently confirms
the DOG-EAR (folded top-right corner) shape this renderer already uses for
every refnum, at every kind — cross-validating that choice too.

**No value glyph is ever a blank/typeless rectangle** (a blank box was the
issue-#45 regression). Every leaf field identifies its type even when
empty/unset (`render.nodes._leaf_const_glyph`): an empty STRING draws a
DIMMED "abc" type-placeholder (`ConstantGlyph.dim` → `Theme.disabled_mask`,
never mistaken for real data); a PATH draws a clean-room folder mark
(`render.glyphs.nodes.path_glyph.PathGlyph`) with or without path text; an
unset TIMESTAMP (heap ddo class `absTime` → graph `underlying_type=
"MeasureData"`, `measure_flavor="TimeStamp"`) draws `0.0` (LabVIEW's own
epoch default, matching codegen's) rather than falling through to a blank
box; an ARRAY-typed cluster FIELD composes a real `ArrayConstantGlyph` (index
control + a real default element) instead of the generic leaf's empty box.

**Small refnum/class boxes use a DISTINCT MINI form, not the full glyph
shrunk** — LabVIEW's own small-control behavior. Below
`refnum_glyph._MINI_MAX_W/_H` (`class_glyph._MINI_MAX`) a refnum drops the
dog-ear + terminal and draws just a bordered box holding the kind symbol
scaled up; a class drops the border + name and draws just the cube. Verified
against GTR's real `menubar` field (21×27), too small for the full form.

**An array ddo's ELEMENT control is its own direct `<ddo>` child, at the
array's OWN real coordinate scale — not the field-extraction typedef-canvas
trap.** A block-diagram array CONSTANT's ddo is verified `class="indArr"`
on the corpus (the same class an array-typed field/indicator uses;
`stdArray` is `parser.fp_heap_type`'s established name for the same control
shape, kept as a second recognized class though unverified in this corpus).
Its single visible element control is a DIRECT `<ddo>` child (a sibling of
`indArr`'s own `<partsList>` chrome, never a part of it) — verified on
`TestResult_Init.vi`'s array-of-clusters constant: `indArr` ddo 502
(real box `92×116`) has a direct `<ddo class="typeDef" uid="569">` child
(bounds `(3, 35, 113, 89)` relative to 502's own origin — width/height
`54×110`, at the array's OWN scale) wrapping a `stdClust` shape (uid 573,
own `<bounds>` also `110×54`, i.e. THE SAME size — a plain offset
relationship, confirming this is NOT the typedef-canvas trap). Since an
array is homogeneous (one element type for every value), the array glyph
draws every visible row at this ONE real size (`ArrayConstantGlyph.cell_w`/
`cell_h`) instead of stretching to a synthetic fixed row height — never
scaled, since the cell IS the element's own real size.

## A by-name drawer's field index counts every sub-cluster as its own slot (issue #134)

Bundle/Unbundle By Name (`nMux`, `<i>`), the In Place Element cluster node
(`decomposeClusterNode`, `<index>`) and Event Data/Filter Nodes
(`eventDataNode`, `<i>`) all select a field by an index into the aggregate's
DEPTH-FIRST flatten in which a nested sub-cluster is a slot of its own,
followed by its fields — for class private data, typedefs and event data
alike. An absent index element means 0.

Ground truth needs no field list: each drawer's `typeDesc TypeID(N)` is a
heap TypeID → consolidated TypeID (the XML comments) → VCTP
`TopLevel/TypeDesc[@Index]` FlatTypeID → that flat TypeDesc's `Label` (or its
nested typedef type's `Label`), which is the selected field's name. Across 75
corpus VIs, every drawer whose name differs between a leaf-only and a full
flatten matched the full flatten: nMux 349/349, event data 51/51, decompose
24/24. Example: `MeasurementContext` private data
`[pin map context {pin_map_id, sites}, gRPC server call]` — a drawer with
`<i>`=0 is typed as the whole `pin map context` cluster, `<i>`=3 is `gRPC
server call`.

For a class wire the aggregate is the wire's OWN class's private data only,
never the parent's followed by its own. Decoded by the drawer's TypeID → VCTP
label, in three hierarchies with no contradiction: JKI `TextTestRunner` (own
`stream, descriptions, verbosity`) of `TestRunner` (own `publicEvents, Start
Time, Stop Time`): `Read stream` selects 0 → `stream`, `Read descriptions` 1,
`Read verbosity` 2, `makeResult` 0/1/2 (a parent+own list would put `stream` at
3 or more); JKI `_TextTestResult` (6 own) of `TestResult` (7 fields):
`streamWrite` 0 → `stream` … `printErrorList` 5 → `separator2`; Actor Framework
`Event Source Actor` (own `Registration Map`) of `Actor` (3 fields): seven VIs
select 0 → `Registration Map`.

## A Property Node row is ONE `propItem`; its `propList` holds one `propItemInfo` per path segment, so a nested property (`Label.Text`) is one row, not two

A `class="propNode"`'s rows are its `class="propItem"` elements, and their
document order (`elem.iter()`) is the order of the node's `<dcoList>` — the
i-th row owns the i-th `dcoList` terminal. Across 2,030 Property Nodes in 529
cached corpus VIs (both layouts below) the two orders agree in 2,030/2,030.

A row's property PATH is its `<propList>`: one `<SL__arrayElement
class="propItemInfo">` per segment, each with its own `<PropItemName>` and
`<PropItemCode>`. Of the 2,470 common-layout rows in that survey, 95 have two
segments and none more. Example:
JKI `GetControlRef.vi`, node uid 156 — the row with dco 502 is `Label` (code
104013829) then `Text` (code 103995392), i.e. `Label.Text`; the row with dco
281 is `Indicator`; `<dcoList>` = [502, 281]. Counting every `propItemInfo`
as a row shifts each later row's name by one.

Two layouts carry the same `propItem > propList > propItemInfo` shape. Common:
the `propItem` is the `<dco class="propItem">` inside a `termList` term.
Older: the `propItem` is its own `<SL__arrayElement class="propItem">` inside
the node, the term's `<dco uid=...>` only references it, and its
`propItemInfo` carries no `PropItemName` (the name is empty).

That older layout is what LabVIEW 8.2 saves, and it records NO property identity
at all: in the 78 JKI VI Tester files with a Property Node, all 8 saved in 8.2
(Simulate Button Press, Simulate Control Pressed, List Dynamic Dispatch SubVIs,
Get Project Members from Path, Read VI Hierarchy on Disk Prototype, Test Load
Class, Get LabVIEW Class Hierarchy Prototype, Error Cluster From Error Code)
have a `propItemInfo` of only `omidTDOffset`, `omidTypeDesc` (the class's
reference type), `dataTypeDesc`, `tdOffset` and `objFlags`: no `PropItemName`, no
`PropItemCode`, and no unparsed (`Unknown`) field in the extracted heap XML; the
other 70 (9.0 and later) record a code, or a name for a class property. The
only recorded trace of the property is its data type (`LVPositionTypeDef.ctl`, `LVBoundsTypeDef.ctl`, a path, a string),
which several properties of a class share, so the row is a gap, not a guess.

The `omidTypeDesc` does not tell the properties apart either. In `List Dynamic
Dispatch SubVIs.vi`, whose three `VI` class rows have the `omidTypeDesc` TypeIDs
99, 125 and 115 (and the `SubVI` row 133), the `DTHP` pool (`read_td_list`) holds
the same descriptor for the three: a `VoidBlock` (`0x62`) whose body is one
`u16` client type index (`0x0008`), and a different one (`0x001c`) for the `SubVI`
class. So it is the class's reference and is shared by every property of the class.

## A Property Node row's `propItemInfo` carries `dataTypeDesc`, the property's declared type; a row saved with a `Void` terminal type keeps it there (issue #181)

Each `propItemInfo` of a row's `propList` has a `<dataTypeDesc>` (a
`TypeID(n)` into the VI's type table) next to its `<omidTypeDesc>`, `PropItemName`
and `PropItemCode`. The terminal's own type is the row dco's `<typeDesc>`.
Across the 1,681 `propItem` rows with a `propList` in the pre-extracted corpus
the two types are the same in all but 6:

- 2 rows have a `Void` terminal `typeDesc` while `dataTypeDesc` is `NumUInt32`:
  `NumChans` (code 8577) on a DAQmx Task Property Node in
  `LabVIEW-OOP-Classes/DAQ/Analog Input/AI_class/Setup AI.vi` (terminal
  `TypeID(238)`, `dataTypeDesc` `TypeID(240)`, `omidTypeDesc` `TypeID(239)` =
  `VoidBlock`) and the same row in `.../Digital Input/DI_class/Setup DI.vi`.
  Both VIs are saved broken: their main `.xml` has `<Execution ...
  BadSignal="1" BadNode="1">`. The sibling `.../Digital Output/DO_class/Setup
  DO.vi` has the same property, is saved working (every `Bad*` is `0`), and its
  terminal `typeDesc` is `NumUInt32`. So a `Void` terminal type on a row is not
  the property's type; `dataTypeDesc` is.
- 4 rows have a terminal `UnitUInt8` (the U8 an enum or ring is stored as) and a plain `NumUInt8`
  `dataTypeDesc`. The terminal is the more exact type there.

lvkit types a row's terminal from its own `typeDesc`, and only when that is
`Void` uses `dataTypeDesc` (`parser/vi.py`, `_process_element_terminals`;
`PropertySegment.data_type_desc`). For a two-segment row (`Image Parameters :
Image Type`) the type is the last segment's: of the 52 two-segment rows in the
corpus with a non-`Void` terminal type, the last segment's `dataTypeDesc` equals
the terminal type in 52 and the first segment's in none.

The dco `<objFlags>` of those 2 `Void` rows is 65537: bit 0x10000 is set. No
other of the 1,681 rows has that bit. Its meaning is not decoded; lvkit does not
read it.

## A reentrant VI is recorded with EITHER the `IsReentrant` OR the `SaveParallel` Execution flag; `PooledReentrancy` then picks shared vs preallocated clones (issue #132)

In the main XML's `<LVSR><Section><Execution .../>`, pylabview names two flag
bits that both mean "this VI is reentrant": `IsReentrant` (1<<5) and
`SaveParallel` (1<<24, pylabview's "Save parallel"). A reentrant VI has one or
the other set. lvkit decodes: reentrant if `IsReentrant=1` OR `SaveParallel=1`;
then `PooledReentrancy=1` is a shared clone and `PooledReentrancy=0` is a
preallocated clone. Neither flag set is non-reentrant, and `PooledReentrancy`
is ignored there (a sticky leftover bit). Reading `IsReentrant` alone calls
every `SaveParallel` VI non-reentrant.

Evidence (4,799 corpus files):

- No file has both flags set.
- 206 VIs that NI's public docs say must be reentrant have `SaveParallel` only.
  An inlined subVI must also select Preallocated clone reentrant execution:
  "To inline a subVI ... You must also select Preallocated clone reentrant
  execution"
  (https://docs-be.ni.com/api/bundle/labview/page/vi-execution-speed.html).
- All 23 Actor Framework `Do.vi` overrides agree on reentrancy only when
  reading `IsReentrant` OR `SaveParallel`. NI requires every VI that implements
  a dynamic dispatch method to use the same reentrancy
  (https://docs-be.ni.com/api/bundle/labview-api-ref/page/errors/method-reentrancy-mismatch.html;
  see also
  https://docs-be.ni.com/api/bundle/labview-api-ref/page/errors/dynamic-reentrancy-not-allowed.html).
  Spot checks: `Core/ActorFramework/Message/Do.vi` is a shared clone;
  `Core/ActorFramework/Message Priority Queue/Dequeue Timed Out.vi` is a
  preallocated clone.
- Issue #132's attached `Run.vi` (`tests/corpus/issues/132/`) has
  `IsReentrant=0`, `SaveParallel=1`, `PooledReentrancy=0` -> preallocated clone.

## The `<Instrument Type>` code is the VI KIND, in its own numbering — NOT NI's VI Type property numbering (issue #144)

The LVSR Instrument record stores a 2-byte VI-kind code. pylabview labels it
with its `VI_TYPE` enum (`pylabview/LVinstrument.py`), which is NI's numbering
for the VI Type *property*; the stored field uses a different numbering, so
those labels are wrong (an ordinary VI prints as "Control"). lvkit recovers the
number from pylabview's label with pylabview's own enum
(`VI_TYPE[label].value`; a label that is already a number is used as is) and
maps the number with `lvkit.models.VIKind`:

| Stored code | VI kind | Corpus files |
|---|---|---|
| 2 | ordinary VI | 4,031 |
| 4 | global VI | 12 |
| 6 | control (.ctl: custom control, type definition and strict type definition alike) | 635 |
| 11 | polymorphic VI | 59 |

Each kind was verified by an independent structural test in both directions
(every file with the structure has the code, every file with the code has the
structure), stable across LabVIEW 9–25. Any other code is shown as
`unknown (code N)`, never guessed. Spot checks:
`tests/corpus/issues/39/zorder-not-respected.vi` is an ordinary VI; the icon
editor's `Global Variables/Data.vi` is a global VI; OpenG `Find Focus State__ogtk.ctl`
is a control; OpenG `Reorder Array__ogtk.vi` is a polymorphic VI.

The value exposed as `vi_type` (describe text and `--format json`, the index
`vi_type` column) is the readable kind: `VI`, `Global VI`, `Control`,
`Polymorphic VI`, or `unknown (code N)`.

## A connector-pane terminal's wiring rule is Flags bits 11-12 of the Function TypeDesc that CONP points to (issue #173)

Each connected slot is a child of the VI's own connector-pane Function
`TypeDesc` (`CONP` TypeID -> `VCTP/TopLevel` -> FlatTypeID). Its `Flags`:

| Bit | Meaning |
|---|---|
| 12 (`0x1000`) | Required |
| 11 (`0x0800`) | Recommended (when bit 12 is clear) |
| neither | Optional (`Flags="0x0000"` is a normal Optional input) |
| 8 (`0x0100`) | output |
| 15 (`0x8000`) | Dynamic Dispatch (with bit 12 on an input, bit 11 on an output) |

Evidence: the reporter's scan of 17,514 terminals in 3,890 VIs (LabVIEW 9.0 to
24.0): bit 8 on 7,983 of 7,983 outputs and 0 of 9,531 inputs; bit 12 on 3,987
inputs and 0 outputs; bits 11 and 12 never together. A re-check on a capped
sample (295 VIs, direction from the FP DCO `objFlags` bit 0): bit 8 on 553 of
553 outputs and 0 of 639 inputs; bit 12 on 274 inputs and no output; bit 11 on
360 inputs and 553 outputs; neither on 5 inputs; no slot with both 11 and 12;
bit 15 on 43 inputs and 38 outputs. Labels agree: `custom report message ("")`
is `0x0000`; JKI-EasyXML `Easy Write XML File.vi` has `XML File Path`
`0x1000` (Required), `Overwrite File? (false)` `0x0800` (Recommended),
`Encoding (none)` `0x0000` (Optional). NI's public docs name the dynamic-dispatch
settings "Dynamic Dispatch Input (Required)" / "Dynamic Dispatch Output
(Recommended)". Bits 0-3, 9, 10, 16, 17 are unrelated to the wiring rule
(meaning unknown).

A VCTP lists every type used in the VI, including other VIs' interfaces, so
more than one same-shaped `Function` TypeDesc can exist; only the one CONP
names is the VI's own (JKI-EasyXML `Easy Parse XML.vi`).

## A flattened array stores one 32-bit size per dimension, slowest-varying first, then the elements row-major; a Picture is a 4-byte length plus that many bytes (issues #174, #175)

An array default (front-panel `DefaultData`) or diagram constant (`ConstValue`)
is the flattened form of the value. NI's public "Flattened Data" page, section
"Arrays" (https://docs-be.ni.com/api/bundle/labview/page/flattened-data.html):
"Flattened 32-bit integers that record the size, in elements, of each of the
dimensions of an array precede the data for a flattened array. The slowest
varying dimension is first ... The flattened data follows immediately after
these dimension sizes in the same order in which LabVIEW stores them in
memory." Its example, a 2D array of six 8-bit integers `{{1,2,3},{4,5,6}}`,
flattens to `0000 0002 0000 0003 0102 0304 0506`.

So an N-dimensional array is `4 x N` bytes of sizes, then `product(sizes)`
elements; the dimension count N is the number of `<Dimension>` children of its
VCTP `Array` descriptor. Checked against the corpus (stored byte count =
`4 x N` + elements):

| VI (control) | Type | Sizes | Bytes |
|---|---|---|---|
| OpenG `Index Array Elements (2D) Example 01.vi` (`array`) | `[[U32]]` | 3 x 4 | 56 |
| OpenG `Reverse 2D Array Example 01.vi` (`Array`) | `[[TF]]` | 4 x 6 | 32 |
| measurement-plugin `Next Generation.vi` (`cells in`) | `[[TF]]` | 13 x 16 | 216 |
| OpenG `Write GIF File Example.vi` (`Array`) | `[[[U32]]]` | 75 x 36 x 36 | 388,812 |
| LabVIEW-OOP-Classes `AI_New.vi` (`Data`, a cluster with an empty 0 x 0 `[[DBL]]`) | cluster | 0 x 0 | 62 |

A reader that takes the first size as the whole element count decodes the
second size as an element, and inside a cluster every following field
misaligns.

A **Picture** is not described on that page. In the ni-labview-icon-editor
`Install Glyphs.vi` control `Glyph list` (an array of a cluster
`{Install: TF, Current: Picture, Icon Library: Picture, Subfolder: String,
Name: String}`), the stored default is 565 bytes with one element, which
equals `4 (array size) + 1 (TF) + 2 x (4 + 272) (the two pictures, each a
4-byte length 272 then 272 bytes) + 4 + 4 (the two empty strings)`: a Picture
is a length-prefixed byte run, deduced from the byte count.

That layout was then checked against every Picture-bearing value in the
extracted corpus (130 distinct VI and control files; all but three of the 409
values below come from the ni-labview-icon-editor sample project, the rest from
JKI-VI-Tester and actor-framework): 409 default and constant values in 206
extracts (338 front-panel defaults, 71 diagram constants). 374 of them are
consumed to exactly their stored byte count, so every Picture and every field
after it lines up; those 374 hold 169 Pictures (56 non-empty, in 21 distinct
files; 113 empty). The largest, `LayerList.ctl` `User layers`, is a cluster of
four non-empty Pictures in 12,452 bytes; `lv_icon.vi` `Framework Templates` is
1,172. The 35 that are not exact are not Picture mismatches: 34 are all-zero
diagram constants stored with one extra trailing zero byte (an empty array
`0000000000` is 5 bytes; the same extra byte appears on Picture-free empty
array and cluster constants), and 1 is a front-panel default whose array holds
a LabVIEW class object (`Layer.lvclass`), whose flattened private data (see
"Classes" on the NI page) the decoder does not read yet. Every value holding a
non-empty Picture is exact. Nearly all the evidence comes from one project, so a Picture saved by
another LabVIEW version is lightly tested. An empty Picture (length 0) shows as
`None`; the bytes of a non-empty one are read as records (next paragraph).

**The drawing is a run of records** (deduced from the corpus, 2026-11-18; the
operation numbers and names are the list at labviewwiki.org "Picture data
type", which gives no byte layout). The length-prefixed bytes have no header and
are records of a big-endian `u16` operation number, a `u32` payload length and
the payload. The records of both samples add up exactly to their stored length:
the 3,102 byte Picture of the `Layer` constant of `Create Icon Framework.vi` is
one record (operation 29, copy pixmap, payload 3,096); the 272 byte Picture of
`Install Glyphs.vi`'s `Glyph list` default is eight (operation 31 of 20 bytes,
then operation 18, text box, of 36 bytes, four times; the wiki lists 18 but not
31). Operation 29's payload is 24 header bytes and the pixels: `u32` pixel byte
count (3,072), `u32` 0, `u16` 32, `u16` 32, `u16` 24 (bits per pixel), 10 bytes
(`00 00 00 00 00 ff ff ff 00 00` in the sample) not read, then 32 x 32 x 3 bytes
of red, green, blue, all white. Deduction, one sample: which of the two 32s is
the width (so a non-square pixmap is left undecoded), where the pixmap is placed
(lvkit puts it at the top-left corner), and what the 10 bytes hold. No other
operation's layout is read: a Picture with any other operation, more than one
copy pixmap, or a pixmap that does not fit these rules is shown with its record
list and stays undecoded (a gap naming the operations). Records that do not end
exactly at the Picture's length are `<Picture, N bytes of drawing not decoded>`
and a load warning. A Picture in flattened data (a class field) is the same
length and records; reading one back builds the image, writing a drawn image
raises, as its 10 header bytes are not decoded.

A `TypeDef` descriptor holds the type it wraps as its single `Nested='True'`
child TypeDesc; for an `Array` that child carries the `<Dimension>` children
and the element's `TypeID`, and for a `Refnum` its `RefType` and payload
`TypeID` (child `TypeID`s are FlatTypeIDs like everywhere else in VCTP).

## A LabVIEW class value is a flattened object: level, class name section, version list, private data (issues #174, #175)

A class-typed value (a `Refnum` descriptor with `RefType="UDClassInst"` and an
`<Item>` chain naming the class) in a front-panel default or diagram constant is
not a 4-byte handle but the flattened object. NI's public "Flattened Data" page,
section "Classes" (https://docs-be.ni.com/api/bundle/labview/page/flattened-data.html):

- **level in hierarchy**: 4-byte unsigned integer. 0 is an instance of LabVIEW
  Object and the other three fields are omitted (the value is 4 bytes).
- **class name**: a length byte for the qualified name, then Pascal strings, the
  last of length zero, padded with zero bytes so the whole section is a multiple
  of 4.
- **version list**: one cluster of four 2-byte unsigned integers (8 bytes) per
  level. At level 1 with version 0 the value is the class's default data and the
  remaining field is omitted.
- **private data**: per level, a 4-byte byte count then exactly that many bytes of
  flattened cluster. NI's page says each cluster "ends with enough pad bytes to
  increase the cluster to a multiple of 4"; the stored count already includes
  them, and nothing follows the counted bytes. Decoding those bytes needs the
  class's own private data type, so lvkit skips them and shows the class name.

Evidence: in `Extract Default Icon Data.vi` the `All User Layers` default holds
one `Layer.lvclass` object of 112 bytes: `00000001` (level) + `0f 0d Layer.lvclass
00` (the 16-byte name section, already a multiple of 4) + 8 bytes of version +
`00000049` (73 bytes of private data, nothing after them). The fields after it
then start at the right byte: reading a pad up to 76 leaves the next field's
4-byte length 3 bytes late and the default 12 bytes short of its stored 181, and
without the pad all 181 bytes are consumed (the `Font` string in that cluster,
which had looked like a 1-byte-length string, is an ordinary 4-byte-length one). Across 236 class-bearing defaults and constants in 149
extracts (a deterministic quarter of the 2,302 distinct VIs that name a class;
723 class objects, 714 at level 1 and 9 at level 0), 210 are consumed to exactly
their stored byte count. Of the other 26, 24 are diagram constants
with one extra trailing zero byte (the same extra byte seen on constants with no
class or Picture), and 2 are one `Data` cluster whose last field is a type
descriptor lvkit does not decode (its 4 remaining bytes are zero). No value in
the sample has a level above 1, so the multi-level layout rests on the NI page
alone.


## Every stored default and constant reads to its exact size (audit of 14,914 values, issues #174, #175)

`scripts/audit_default_data.py` decodes every front-panel `DefaultData` and every
diagram constant of every extracted VI/control in the corpus (4,850 distinct
files; 14,914 values in 2,928 of them -- 1,485 front-panel defaults, 13,429
diagram constants) with `_decode_element` and requires each to consume exactly
its stored byte count AND read every field and element its type declares
(`lvkit.parser.audit`). Before the fixes below 10,573 were exact; after, all
14,914. What each group needed:

- **A diagram constant whose flattened value is all zero bytes carries one extra
  trailing zero byte.** 4,139 constants had a surplus of exactly one `00`; in all
  4,139 the value bytes were all zero, and in none of the other 9,290 diagram
  constants was there a surplus. It follows from nothing in NI's pages, so it is
  a stored-form fact of the constant (a front-panel default never has it):
  `lvkit.parser.audit.constant_padding`.
- **Extended-precision numbers are IEEE binary128** (1 sign bit, 15 exponent
  bits, 112 fraction bits, big-endian, 16 bytes; a complex is two). NI: "stores
  flattened extended-precision, floating-point numbers as 16-byte quantities".
  A physical quantity (a number with a unit, `UnitFloat*`/`UnitComplex*`) flattens
  as its plain number; it was being read as an enum. 33 values.
- **Tag refnums store flattened strings, not a 4-byte handle.** NI, "Refnums":
  type codes 0xE (`VisaRef`), 0xF (`IVIRef`) and 0x15 (`UsrDefndTag`) hold "a
  flattened string" (the tag); 0x1D (`UsrDefTagFlt`) holds the tag, a string, a
  string, a 32-bit integer and a string (an IMAQ image's pixels are that last
  string -- values up to 2 MB). Together with waveforms and unit-tagged extended
  numbers below, 46 values.
- **A Variant is `[version][type count][type descriptors][has value]
  [value type index][value][attribute count][attributes]`**, an attribute being a
  name string and another Variant. The type descriptors are those of NI's "Type
  Descriptors" page (`[size][flags][type code][info][name]`; an array names its
  element, a cluster its members, by index into the same list); the value is read
  with the type its descriptor names. Every Variant in the corpus (134) is the
  empty 20-byte form (version, one Void descriptor, has-value 1, type 0, no
  attributes); a Variant that holds a value is read from its descriptors.
- **A waveform is flattened like a cluster** (NI "Waveforms"): t0 (the 16-byte
  timestamp), dt (a double), Y (a 1D array of the sample type), the error
  cluster (Boolean, 32-bit integer, string) and the attributes Variant. Digital
  data is a cluster of the 1D U32 transition array and the 2D U8 data array;
  dynamic data a cluster of an array of waveforms. 57-byte example: 16 + 8 + 4 +
  9 + 20.
- **Set (type code 0x73) and Map (0x74)**: their type descriptors are
  `[header][element index][label]` and `[header][2][key index][value index]
  [label]` (the corpus's own descriptors; 15 values), which pylabview reads as a
  refnum. Their values are a 32-bit count then each element, or each key and
  value (NI "Sets" and "Maps"); the 37-byte Map `{'PinGroup1': ['Pin1', 'Pin2']}`
  is `00000001 00000009 "PinGroup1" 00000002 00000004 "Pin1" 00000004 "Pin2"`.
- **A type definition over a refnum pylabview cannot finish reading** (a refnum
  whose kind has a body pylabview does not read to its end) still names its refnum
  kind: the 16-bit code right after the 4-byte header (15 values).
- **A cluster with no members stores no bytes**, and neither does a Void; a
  cluster may repeat a field name (`Left, Bottom, Right, Bottom`), so values keyed
  by name use `unique_names` (`Bottom`, `Bottom (2)`).
- **An array of more than 4,000,000 elements** (a camera frame of 18,001,000
  pixels is a front-panel default) is read to its end but its values are not kept.

A class object's private data is decoded when its class is loaded: the object
holds one cluster per level of the class hierarchy, oldest ancestor first, and
the graph gives the type's class the private-data fields of each level
(`InMemoryVIGraph.get_class_private_levels`, from the loaded `.lvclass` nodes and
their parent chain; `LVType.class_levels`). Each level's stored bytes are read
with that level's fields and must be consumed exactly; the value then shows as
`Layer.lvclass{'Origin': {...}, 'Data': {...}, 'Type': 2}` (all levels' fields in
one cluster display). In `Extract Default Icon Data.vi` the 73 stored bytes of
`Layer.lvclass` read exactly as its three private-data fields: `Origin` (cluster
`Horizontal`, `Vertical`), `Data` (cluster `LayerIcon` Picture, `LayerName`
`'VI Icon'`, `Opacity` 100, `Visibility?` True) and `Type` (a 16-bit enum, 2).
Where the class is not loaded, the number of levels differs from the object's,
or a level does not read exactly, the private data is skipped by its stored
count and the value shows the class name only; the bytes are still accounted
for. A class held in another class's private data is stamped the same way, down
to any depth; a class already being stamped further up (its private data holds
itself, directly or through another class) is left without levels, so that
inner instance shows its name and keeps its exact extent. The only corpus value with stored private data is that one (every other class object in
the corpus is the class's default, a one-level object at version 0).

## A flattened LabVIEW class object: what the public sources say, and the bytes that confirm it

Sources (public). NI, "Flattened Data" (docs-be.ni.com/api/bundle/labview/page/flattened-data.html), "Classes": **level in hierarchy** is a "4-byte unsigned integer representing the number of levels into the class hierarchy the class occurs. For example, if this value is 2, the class has one ancestor class between itself and LabVIEW Object. Note If level in hierarchy is 0, the object is an instance of LabVIEW Object, and LabVIEW excludes the other three fields from the string"; **class name** is "A sequence of Pascal strings preceded by a single byte that indicates the length of the qualified name of the class ... The last Pascal string is a length byte of zero. This section ... includes enough zero pad bytes to increase the class name section to a multiple of 4 bytes"; **version list** is "A series of clusters in which each cluster is four 2-byte unsigned integers that represent a version number. The first cluster in this list represents the version of class name, the second is the version of its parent, and so on. This list contains one version number for each level in hierarchy. Note If level in hierarchy is 1 and the version is 0, the flattened data represents the default data of the class, and LabVIEW excludes the remaining field from the string"; **private data** is "A series of flattened clusters representing the private data of each level of the hierarchy. In reverse order of the version list, the first cluster in this series corresponds to the oldest ancestor class. Each flattened cluster begins with a 4-byte signed integer that represents the number of bytes in the data that follows. If this initial number is 0, the flattened cluster represents the default data for the corresponding class". labviewwiki.org, "LabVIEW Object" ("Flattened string representation of LabVIEW objects") gives the same four elements (NumLevels, ClassName, VersionList, ClusterData) with two worked strings: `Actor.lvclass` default (`0000 0001 25 15 "Actor Framework.lvlib" 0D "Actor.lvclass" 00` padded to 40 bytes with a zero version and nothing after) and the two-level `Alpha.lvclass` (in `Alpha Actor.lvlib`) with versions 1.0.0.1 and 1.0.0.5, Actor's cluster `00000000` (default) and Alpha's `00000014` + a 32-bit refnum `00000000` + the string `Hello World!` (`0000000C` + 12 bytes). That page says "All data types are always flattened into little endian order", but its own bytes (`0000 0002`, `0000 0014`) and NI's page are big-endian; the corpus agrees (`00000049`). The wiki and NI both say a cluster is padded to a multiple of 4; the corpus does not pad (below), and the worked 20-byte cluster is 4-byte aligned already. Error codes, NI "LabVIEW Object-Oriented Programming Error Codes": 1401 "The version of the class currently in memory is older than the version of the data", 1403 "The data is corrupt. LabVIEW could not interpret the data as any valid flattened LabVIEW class", 1527 "a LabVIEW class that is not currently loaded into LabVIEW".

Bytes (the shared cache). The `LVClassPrivateDataDfltData` value of a VI that holds `History.lvclass` (`lv_icon.lvlib:History.lvlib:History.lvclass`) in a field ends `00000001 | 2d 0d "lv_icon.lvlib" 0d "History.lvlib" 0f "History.lvclass" 00 | 0000 | 0000000000000000 | 00000000 (attribute count)`: level 1, a name section whose length byte 0x2d (45) counts the Pascal strings and the closing zero (1 + 45 = 46, padded to 48 by `0000`), a version of eight zero bytes (the default form), and nothing after, as NI says. 78 of the 105 values with a class field in 400 files have a class object that reads as `<Class>.lvclass`. No corpus value has level above 1 with data, so the version list at level 2 and the order of the clusters rest on the two worked strings of the wiki (checked byte for byte in `tests/test_flat_class.py`) and on NI's text; the version numbers of a level are the class's `NI.Lib.Version` (the `Alpha.lvclass` example's 1.0.0.1 and 1.0.0.5 are its and its parent's), which lvkit writes and, on reading, compares with the class's (a newer data version is error 1401) without mutating the data: LabVIEW's mutation of data of an older version has no Python meaning, a class of the package has the fields it has.

Implementation: `codegen/classes_module.py` (the package's `lv_classes.py`: the header, the walk over the levels and the dict of classes), `class_builder/flatten.py` (each class's own level), `codegen/flat_class.py` (`ClassLayout`); read by `parser.vi.read_class_object`.

## A Call Library Function Node row is ONE `extFuncArg` DCO owned by the input terminal; the output terminal is a bare reference to it (issue #185)

A Call Library Function Node (`class="extFunc"`) stores the path pair and the
error pair as ordinary `hGrowCItem` DCOs (positions 0-3), then one `extFuncArg`
DCO per function row — the return value first, then each parameter. The DCO sits
on the row's LEFT `<term>`; its own `<termList elements="2">` names the row's two
terminals in order (input side, output side), and the right `<term>` holds only
`<dco uid=.../>`, a bare reference to that DCO with no flags of its own. So the
direction of a row terminal comes from its position in that pair list, not from
the DCO's `objFlags` bit 0.

The return-value row is the `extFuncArg` whose `objFlags` has bit 16
(`0x10000`): 46/46 corpus nodes, always the first row, and no other row ever
carries the bit. Its input terminal is never wired (46/46) and the node does not
have it (NI's page for the node: the top terminal is unused).

The node's `<funcTD>` (hex heap TypeID) is a Cluster whose fields are the C
prototype, one per row in the same order (46/46 nodes; same count as
`<paramInfo>`). The field names are the parameter names (`varName`, `hFile`).
The return value's field is sometimes unnamed, sometimes `return`, `return
type` or `error code`. The field TYPES are C-level (`PtrTo`, `ArrayDataPtr`);
the DCO's `typeDesc` is the LabVIEW wire type (`Array`, `NumUInt32`) and is the
one the terminal shows.

The function's name is `<nodeName>`; its library is `<libPath>`, a `PTH0` path
(`kernel32.dll`, or `LabVIEW` for LabVIEW's own functions). A node whose
`libPath` is the empty path (`PTH0` with zero components) takes its library from
the wired path input at run time. Three of the 46 corpus nodes sit inside an
XNode's implementation diagram (Match Regular Expression) and are not on the
VI's own diagram.

Terminal names come from the type each DCO references: heap TypeID -> consolidated
TypeID -> FlatTypeID -> that type descriptor's `Label`. The path and error
terminals reference labelled types (`path in`, `path out`, `error in (no
error)`, `error out`; the two LabVIEW-library nodes with a reference use
`reference` / `reference out`); all 184 path and error terminals of the 46 corpus
nodes carry one. A row's `extFuncArg` DCO references a labelled type for 192 of
its 216 rows (the 24 without are return values); the label differs from the
prototype's field name for 34 of those (`bytesRead` against an unnamed field,
`file path` against `path`).

How the call is recorded. `<callType>` is absent for stdcall and `01` for C (all 27
kernel32 nodes in the corpus have none, which are `__stdcall` functions; the 19 others
have `01`; NI's dialog lists stdcall first and C second). An empty `PTH0` in `<libPath>`
means the library comes from the `path in` terminal. The funcTD cluster's field types are
the C types: `NumInt32`..`NumUInt64`/`NumFloat32`/`NumFloat64` by value (a 64-bit integer
with `Prop1="1"` is the pointer-sized integer), `PtrTo` a number (NI's "pass pointer to
value"), `CString` (a C string pointer), `ArrayDataPtr` with one `Dimension` (a pointer to
the elements), `String` with `Prop1="0xFFFFFFFF"` and `Array` (a LabVIEW string and array
handle), and `Void` (the return value of a function with none, else Adapt to Type: NI
passes a scalar by reference). The `extFuncParam` `Tag0000` byte is 00/01 and does not
change how a parameter is passed. Error in/out: NI says the node does not run when an
error enters it, and reports error 7 for a library path that does not exist and error 1097
for an exception in the called code.

**Absent field = value 0 (2026-10-24):** in extFunc node XML, an optional scalar like `callType` or `threadInfo` is omitted when 0 and written (e.g. `01`) otherwise; read absent as 0, not as "unknown".

`<threadInfo>` is 0 (absent) for "Run in UI thread" and `01` for "Run in any thread"
(28 of the 46 corpus nodes have `01`). LabVIEW draws the node's top band orange for the
UI thread and pale yellow for any thread.

**`Ptr` and `PtrTo` String prototype fields (2026-10-26).** Two more `funcTD` field types
occur in the protobuf/gRPC nodes (`labview_grpc_server.dll`, and the nodes whose library
comes from the path-in terminal), none of them in the sample corpus tree: they were read
from the extracted diagrams of those VIs in the per-user extraction cache, whose source
paths are not recorded, so no corpus VI can be named for them.

- A bare `Ptr` (pylabview `TD_FULL_TYPE.Ptr`, type code `0x80`) has no child type
  descriptor: `<TypeDesc Type="Ptr" Format="inline" Label="data" />`. The only information
  about the pointee is the DCO's wire type, so lvkit reads it as a pointer to the wired
  value's C layout, the same as Adapt to Type (`Void`): a scalar by reference, a cluster
  as a pointer to a structure. Nodes seen: `GetRequestData` param 2 and `SetResponseData`
  param 2 (wire type Cluster, or a unit-tagged `UnitUInt32`), `PackToAny` params 3 and 4
  (Cluster), `UnpackFromAny` param 4 (Cluster), `CompleteClientUnaryCall2` param 4
  (Cluster).
- `PtrTo` (`0x83`) whose child is a `String` with `Prop1="0xFFFFFFFF"` (the same String
  descriptor as a string handle, see above): `<TypeDesc Type="PtrTo" Format="inline">
  <TypeDesc TypeID="N" /></TypeDesc>` with the child flat type `<TypeDesc Type="String"
  Prop1="0xFFFFFFFF" Format="inline" Label="errorMessage" />`. lvkit reads it as a
  pointer to a string handle (one more level of pointer than the `String` field, which
  is the handle itself). Node seen: `CompleteClientUnaryCall2` param 3 (wire type
  String). A `PtrTo` whose child is a number is the existing "pass pointer to value".

## A Call Library Function Node's prototype in a VI saved before LabVIEW 8.6 is a Cluster of the `DTHP` pool, not of the `VCTP`

The node's `<funcTD>` is a heap `TypeID` in every version; before 8.6 there is no `VCTP` (the type descriptors are in the heap type pool, "Pre-LV9 (LV8.2) VIs have no VCTP" above), so the Cluster that lists the prototype rows (the section above) is read from the `DTHP` sidecar (`*_DTHP.bin`). Receipt: Pico's `usbpt104GetValue.vi` (`picosdk-ni-labview-examples/usbpt104/usbpt104Lib/`), `vers` 8.5.0 build 2, no `VCTP` in its main XML, a `vi_DTHP.bin` sidecar beside it, one `extFunc` node (`<nodeName>` `UsbPt104GetValue`) whose `<funcTD>` is `00A8`. The pool's descriptors are the ones the `VCTP` holds in a later VI (type code, flags, body; `td_pool.RawTD`): the heap `TypeID` indexes the pool's `TypeID` list (`pool.top[func_td - 1]`) to a Cluster descriptor whose body is a var-size member count and one var-size descriptor index per row, the return value first. A row's type is read by the same rules as a `VCTP` descriptor: a `PtrTo` body is the index of the type it points at, an `Array` / `ArrayDataPtr` body is a u16 dimension count, one u32 per dimension and the element's index (`parser/extfunc_pool_prototype.py`). The rows of `UsbPt104GetValue(handle, channel, *value, filtered)` read as by-value `int16`, by-value `int32`, a pointer to `int32`, by-value `int16`, after the `uint32` return value (`tests/test_extfunc_pool_prototype.py`, which builds the descriptors from that file's bytes and asserts the kinds on the real VI). Thin evidence: one 8.5 file's prototype is pinned by name; the 8.2 files of the corpus have no Call Library Function Node row checked here.

## A Call Library Function Node's library is named by the `NEXF` link-table record, found by the node's uid; `DSEF` records the same name by data-space offset

A node's `<libPath>` holds the path LabVIEW resolved the library to. The name as
typed in the node's setup (wildcards unresolved) and the recorded path are in the
VI's link records, measured on the corpus extraction cache (39 VIs with an
`extFunc` node, 68 main XMLs with a `DSEF`):

- `NEXF` ("Node To ExtFunc Link"), under `LIbd`/`BDHP` of the main XML. Fields:
  `LinkSaveQualName` (the typed name, `nilvaiu.*`), `LinkSavePathRef` (`PTH0`
  with `TpVal`: 0 absolute, 1 relative; one `<String>` per token, an empty
  `<String />` is an empty token), `LinkOffsetList` (the heap uid of every node
  that calls the function, in hex) and `ExtFuncLinkStr` (the function). In
  `Get Client Machine Details.xml` the offset `0x03AA` is `uid="938"` of the
  `extFunc` node in `_BDHb.xml`. 34 of 34 nodes in the 26 VIs with a `NEXF` record
  and a node matched by uid; no record lacked a node. One record per distinct
  (library, function, path); two nodes calling the same function share it
  (`Write Environment Variable`: one record, uids 538 and 598).
- `DSEF` ("DS To ExtFunc Link"), under `VIDS`: the same fields, but
  `LinkOffsetList` holds data-space offsets, never node uids (0 of 118 offsets
  equal an `extFunc` uid). Where a VI has both, the (name, path, function) of the
  two agree (22 of 22). 24 VIs hold a `DSEF` with no node of their own (the
  data space of a DAQ master file). It identifies a node only by (library,
  function).
- Neither record exists for the 12 VIs whose nodes take the library from the
  `path in` terminal (`libPath` of type 2, not a path).
- When pylabview leaves `LIbd` as the raw `_LIbd.bin` sidecar (`Get User Interface
  Details`, library `LabVIEW`), `NEXF` is read from it: the basic link head (name,
  path, flag), the node uid list (u32 count, uids), the function as a pascal string
  padded to an even length, then two property bytes (and a third from LabVIEW
  11.0.0.3), laid out as pylabview `parseExtFuncLinkSaveInfo` reads it. The record
  for that VI lists uid 3101, the `extFunc` node in its `_BDHb.xml`.

A node's `<nodeName>` is the function name **cut to 31 characters**; the whole
name is the `NEXF` record's `ExtFuncLinkStr` (issue #216). Pico Technology's
examples (ISC; 706 Call Library Function Nodes in 290 VIs) have 74 nodes whose
function is longer than 31 characters (23 VIs): in all 74 `<nodeName>` is exactly the
first 31 characters of `ExtFuncLinkStr`, and no `<nodeName>` is longer than 31.
The other 632 nodes have the same name in both places; four of them are functions
whose real name is exactly 31 characters (`ps6000aGetStreamingLatestValues`). The
cut can merge functions: `ps3000aSetTriggerChannelConditions` and
`...ConditionsV2` are both `ps3000aSetTriggerChannelConditi`. A `DSEF` record has no
node identity, so a 31-character node name that is a prefix of the functions of
several `DSEF` records of one library names none of them. The corpus has no
function name longer than 31 characters.

A recorded path is read by its tokens: a leading empty token is the VI's folder and
each further empty token one folder up (the rule `LinkSavePathRef` has for VIs); a
single token (`kernel32.dll`) is a name the operating system searches for; a path
rooted in a LabVIEW folder (`<resource>`, `lvanlys.*` in the corpus) is not a file on
disk. The corpus records only these two forms (9 distinct records, none a path to a
shipped file; there are no `.dll` files in it).

Wildcards in the typed name (NI LabVIEW User Manual, "Configuring the Call Library
Function Node", docs-be.ni.com/bundle/labview, page 2113332): `.*` is replaced by the
platform's extension (`myshared.dll`, `myshared.so`, `myshared.framework`), `*` by
`32` or `64`, and `**` by nothing on a 32-bit platform and `_64` on a 64-bit one
(`myshared**.*` is `myshared.*` or `myshared_64.*`); the star may sit anywhere left of
the extension. When the replacement happens follows how the name is defined: a library
named in the node's setup is resolved when the VI loads, a library wired to `path in`
when the node runs (maintainer, on the reporter's issue).

## A signal does not always list its source first; a terminal's DCO `objFlags` bit 0 says whether it is an output (Pico examples)

A `signal` lists the terminals it joins in `termList`. Most list the source first,
but not all: in `ps2000/PicoScope2000ExampleStreaming.vi` signal 922 is
`[2264, 478]`, where 2264 is the input of an And (`primResID` 1061, a `parm` DCO with
no `objFlags`) and 478 is the output of an Unbundle (an `nmxDCO` with `objFlags` 1).
Taking the first as the source made the And's input an output and left the node with
one input too few. The DCO's own bit 0 (`parm`, `nmxDCO`, `iUseDCO`: 512 is an input
and 513 an output on a subVI call terminal, where 1022 and 306 of
`lv-flex-channel-examples/DAQ AO SFP/Main.vi` are the output and input of signal 242)
gives the direction, and an absent `objFlags` is an input. That And takes an error
cluster (`TypeID(194)`) and a Boolean and returns a Boolean.

`lv-flex-channel-examples/DAQ AO SFP/Main.vi` (LabVIEW 20, every `Bad*="0"`, no
Feedback Node in its class list) reads as a cycle with these flags. Signal 242 joins
DAQ AO's terminal 1022 (flag 513, output) to Control's 306 (flag 512, input);
signals 372 and 346 join Control's 284 and 276 (513) to DAQ AO's 1027 and 1030
(128); signal 343 joins WaveGen's 398 (513) to DAQ AO's 1001 (512). A saved,
runnable VI cannot hold a cycle without a shift register or Feedback Node, so
either 512/513 do not mean input/output on these terminals or something else breaks
the cycle: **undecoded** (512 alone is not the explanation; 17,853 `iUseDCO` in
the corpus carry it). The generated code makes the three nodes a gap that says so.

## An nMux element with `<i>-1</i>`: no field in the four broken VIs, not decoded in the ten working ones

A Bundle/Unbundle By Name element (`nmxDCO` in the node's `dcoList`) stores the
index of the cluster field it selects in `<i>`; an absent `<i>` is field 0. The value
`-1` appears on 35 elements in 14 VIs; a scan of every extracted block diagram in
the corpus (33,810) finds no other. The 14 are two populations, told apart by the
`Bad*` flags of `<Execution>` in the VI's `vi.xml`:

- **Four VIs saved broken (`BadSignal="1" BadNode="1"`)**: LabVIEW-OOP-Classes
  `Setup Power Supply Chain.vi` (LabVIEW 17) and `testy.vi` (17), actor-framework
  `Read Attributes.vi` (20) and `Dummy Read Attributes.vi` (20). In each the
  element's type is one no field of the node's cluster has: a DBL against fields
  Boolean, U32 and Refnum (`testy.vi`); two `[DBL]` elements against a cluster with
  none, while the node's other three elements carry real indices (`Setup Power
  Supply Chain.vi`); `Void` against `Abstract Message Template.lvclass`, which has
  no fields in the file (the two actor-framework VIs). Here `-1` fits "selects no
  field": the field it named is gone.
- **Ten VIs saved as working (every `Bad*="0"`, LabVIEW 10.0)**: Pico's streaming
  examples (`ps2000`, `ps2000a`, `ps3000a` x2, `ps4000`, `ps4000a`, `ps5000a`,
  `ps6000`, `ps6000a`, `psospa`). The element is `Void` (TypeID 192), the aggregate
  is the anonymous `cluster` (TypeID 191) wired from Merge Errors' `error out`, and
  the element feeds an And whose own input is an error cluster (TypeID 194; the
  And's signal 922 in `PicoScope2000ExampleStreaming.vi` lists that input before
  the Unbundle output). A working VI cannot pass "no value" into an And, so here
  `-1` means something that compiles (the whole cluster, or an element LabVIEW
  resolves when it loads are the candidates). **What it means is not decoded.**

lvkit never indexes the field list with `-1`. Such an element is a gap: in a broken
VI it says the element selects no field; in a working VI it says the index is not
decoded yet.

## Where a diagram constant or a front-panel control keeps its value: next to it, or in the VI's default data (DFDS), by the saving LabVIEW version

Measured over 5,954 unique VIs / 18,662 constants (`fix/default-data-values`, research `.tmp/dfds_constants_findings.md`):

| Saved by | Constant's value | Count |
|---|---|---|
| LabVIEW 10.0+ | `ConstValue` in the block-diagram heap | 15,210 constants |
| LabVIEW 9.0.1 (`vers` Info `9.0.1`) | `DefaultData` in the heap | 453 VIs (all of OpenG) |
| LabVIEW 9.0.0 (`vers` Info `9.0`; `LVSR` reads 9.0.0 for both 9.0 releases) | only in the `DFDS` | 77 VIs |
| LabVIEW 8.2 / 8.5 | only in the `DFDS`, read through the pre-8.6 sections below | 126 VIs |

In a VI, either every constant carries its value next to it or none does (203 VIs have none; no VI mixes the forms).

**The link, for LabVIEW 9.0 VIs:** a `bDConstDCO` (and a front-panel `fPDCO`) carries `<tdOffset>` (hex); the VI's `TM80` section carries `IndexShift`; the object's `DataFill` is the one whose `TypeID` = tdOffset + IndexShift. It is the same link a case structure's selector table uses (above). Evidence: the `TM80` kind at that index equals the object's type kind in 2,678 of 2,678; where a constant has both `DefaultData` and a `DataFill`, the flattened `DataFill` is byte-identical in 1,056 of 1,056 (controls 93 of 93). Example, `PicoScope2000AWG.vi` (LabVIEW 9.0.0): constant "x", `tdOffset` 0x1B = 27, `IndexShift` 2 → `DataFill TypeID="29"` = `<U32>6</U32>`. LabVIEW 10.0+ objects carry no `tdOffset` (0 of 15,210 constants, 0 of 23,893 controls); a VI saved by 10.0+ writes a control's `DefaultData` on its fPDCO only when it differs from the type's default (157 stored values in the 10.0+ sample, 0 equal to the type's default; of the 9.0 VIs with a data space, 410 of 410 controls with no `DefaultData` hold the type's default in their `DataFill`), so a control with neither `tdOffset` nor `DefaultData` holds its type's default (`DefaultDataSpace.control_value` in `parser/data_fill.py`; a type that holds a refnum or a class instance has no value, since a reference is never saved).

**No `DataFill` at that index:** the `TM80` entry has `TMFBit11` (1,108 of 1,108; pylabview writes no `DataFill` for it, `LVblock.py:2464-2467`), and the value is the type's empty value: numeric zero, Boolean false, empty string, an array with every dimension 0, a cluster of those, an empty path (`PTH0 00000004 00000000`, 34 of 34 pairs), an empty variant (45 of 45). A refnum constant that holds a session reference is Not a Refnum: a session reference is never saved (maintainer, 2026-11-07), and the stored form, where both exist, is a 0 handle (24 of 24). A LabVIEW class value (stored with its class name) and a tag refnum (VISA, user-defined tags: a name string) are not session references; with no stored value they stay a gap.

**LabVIEW 8.2 / 8.5 (read by `_pylabview_lv8.py`):** a VI saved before LabVIEW 8.6 has no `VCTP`; its type descriptors are inline in the sections that use them (pylabview itself puts the boundary at 8.6.0.1, `LVdatatype.py:3176`; the corpus holds only 8.2 and 8.5 files, so the boundary is pylabview's claim, untested here). The objects still carry `tdOffset`; the layouts, each consuming its section exactly in 142 of 142 VIs (80 of 8.5, 62 of 8.2):

- `TM80`: a `u32` count of length-prefixed type descriptors (the `VCTP` layout; clusters and arrays name their members by index into this list), then a `u2p2` count of `(type descriptor index, flags)` pairs (`u2p2`: 2 bytes, or 4 with the top bit set). The flags are the `TMFBit` flags of the 9.0 form. A pair's position is the `DataFill` `TypeID`: `IndexShift` is 0 (kind of the pair's type equals the object's heap type in 715 of 715 constants; shifts -1 and +1 match 210 and 212).
- `DTHP`: the same type descriptor list, then a `u2p2` count and one `u2p2` per heap `TypeID` giving its descriptor's index in that list (read by `parser/heap_types.py` from `*_DTHP.bin`, which is still written).
- `DFDS`: zlib data after a 4-byte length, in 8.2 too. Walked as in 9.0 (`LVblock.py:2459-2487`), over the `TM80` pairs in order. `TMFBit11` pairs have no `DataFill`; 459 of 715 constants have one, 256 are `TMFBit11`.
- The 8.2 `LVSR` is shorter than pylabview's layout (112 bytes, `LVblock.py:3541`), so the file version reads 0.0.0; it is taken from `vers` when `LVSR` gives none.

Examples: `Trim Whitespace__JKI_RIGHT_CLICK_BUILD_SUPPORT.vi` (LabVIEW 8.2): the inflated 572 bytes hold `0x0c` + `[\t\n\r\s]*$` (`tdOffset` 12) and `0x0c` + `^[\t\n\r\s]*` (`tdOffset` 15). `PicoScope3000UnitInfo.vi` (8.5): `tdOffset` 0x0F is pair 15 = (descriptor 47, `NumInt16`, `TMFBit13`) → `<I16>256</I16>`; `tdOffset` 0x11 → `<I32>7</I32>`. The Pico examples' shared subVIs (`shared/PicoStatus2.vi`, `PicoErrorString2.vi`, `PicoStatus.vi`) are LabVIEW 8.5.

**A front-panel control's default in an 8.2 / 8.5 VI is the `DataFill` at its fPDCO's own `tdOffset`.** A control carries two `tdOffset`s: the one inside its `ddo` names the range or options cluster (a numeric: `Cluster(I16 -32768, I16 32767, I16 0)`, a `TMFBit13` type), the one on the fPDCO names the value (a `SpecialDSTMCluster` holding it, a `TMFBit2` type), and the `TM80` `IndexShift` is 0. `Errorhandlerusbpt104Close.vi` (8.5): `handle in` is fPDCO `tdOffset` 07 = `DataFill TypeID="7"`, `<I16>0</I16>`; its `ddo` offset 06 is the range cluster. Across the 1,146 pre-8.6 VIs of the cache the entry at the fPDCO offset is of the control's own kind (every control of a VI whose default data is read has one: 485 `stdBool` hold a `Boolean`, 225 `stdString` a `String`, 48 `stdPath` a `Path`, a `stdNum` an `I16`, `I32`, `U32`, `DBL`, ...; none holds another kind) and takes the type's empty value. The front panel keeps no `DefaultData` in these VIs (0 of 6,159 controls with a `tdOffset`), so this entry is the only place the default lives.

**A control with `tdOffset` and no `DataFill` takes the type's empty value, by the rule constants use** (`DefaultDataSpace.constant_value` in `parser/data_fill.py`, which a control's `tdOffset` now goes through too): the `TM80` entry has `TMFBit11`, in any `TM80` section (each section has its own `IndexShift`), and a class value or tag refnum with no stored value stays a gap.

### A LabVIEW 8.6+ control with no `DefaultData` and no `tdOffset` holds the type's default

A VI saved by LabVIEW 10 or later keeps a control's `DefaultData` in the heap only when it is not the type's empty value (numeric zero, Boolean false, empty string, empty array, a cluster of those). Measured over the first 300 extracted VIs saved by LabVIEW 10 or later that have a `DefaultData` in the front-panel heap: 0 of 522 stored defaults equal the type's empty value (54 more are of types with no empty value, class values and tag refnums, and were not counted); an earlier count over the 10.0+ sample found 157 stored values, 0 equal to it. In the 9.0 VIs that have both a `DefaultData` and a `DataFill`, the controls with no `DefaultData` hold the type's default in their `DataFill` in 410 of 410, the empty path included. A control with no `DefaultData` and no `tdOffset` in a VI saved by 8.6 or later therefore holds the empty value (`DefaultDataSpace.control_value`, `unsaved_is_type_default`; the empty value is the one a `TMFBit11` constant holds, `type_default_bytes`; a class value or tag refnum stays without a value, and a type that holds a refnum or a class instance has none, since a reference is never saved). A VI saved before 8.6 (none of its 875 sampled controls lacks a `tdOffset`) and a VI with no data space (its version is not known) have no such rule.

The labels of the 161 main-pane controls that carry no default at all agree where they say what the default is: 16 are `error in (no error)` (the empty error cluster), 1 a class input `(None: Create New)`, 1 an application reference `(This Application)` (a reference is never saved, so its value is a 0 handle). None names a non-empty default. After the rule 34 remain, all class values, Pictures, or in VIs saved by LabVIEW 8.5 and 9.0.

### The table of front-panel DCOs (LabVIEW 10.0+): where it is and what is not decoded

The `DFDS` holds one `DataFill` that is a `RepeatedBlock` of `Cluster`s, one per front-panel control, commented `Table of Front Panel DCOs`. Each cluster starts `dcoIndex` (I16), `ipCon` (U16), `syncDisplay` (U8), `extraUsed` (U8), `flat` (U8), `conNum` (I8; the connector-pane slot, -1 for none), `flagDSO` (I32), `flagTMI` (I32), `defaultDataTMI` (I32), `extraDataTMI` (I32), `dsSz` (I32). 12 of the 33 audited VIs have it (saved by LabVIEW 9.0 to 21); Do.vi (LabVIEW 20, a `DFDS` of one `DataFill`) and shortDescription.vi (LabVIEW 13, no `DFDS`) have none.

- `conNum` links the entry to the pane: in KeyDown.vi (LabVIEW 20) `conNum` 8 is `error in`, 0 is `error out`, 3 is `Data out`.
- Where the control keeps its default in the heap `DefaultData`, `defaultDataTMI` is -1 (162 of 162 controls, over 120 VIs that have both).
- Where it is not -1, the `TypeID` it names is **not** shown to be the control's own slot. The kind the `TM80` entry has at that `TypeID` does not equal the control's kind for most of the 12 VIs' controls that name one (examples): KeyDown.vi's `error out` (a Cluster) names a `TypeID` whose `DataFill` is a lone `<Boolean>1</Boolean>` and `Discard?` (a Boolean) one whose `DataFill` is an Array of four Strings; SimplePackUnpack.vi's three controls (Boolean, I32, Cluster) all name String `DataFill`s. Reading a `DataFill` there gives a partial cluster (`Error('status'=True)`) or a wrong value.

So the table is not used for a control's default. Not decoded: what `defaultDataTMI`, and the `TypeID` it names, identify.

**A front-panel control's default in an 8.2 / 8.5 VI is the `DataFill` at its `tdOffset`, as in 8.6 and later.** Over the 156 decoded 8.x VIs of the corpus (875 controls; `.tmp/r1/`): every control has a `tdOffset` (no two share one) and none has a heap `DefaultData`; the `DataFill` at `TypeID` = `tdOffset` (the 8.x `IndexShift` is 0) is a `SpecialDSTMCluster` with one child (875 of 875), the control's value, whose tag fits the control's class in 784 of the 784 checkable controls (at the offsets -3 to +3 the counts are 132, 137, 38, 784, 38, 137, 131); `flatten_data_fill` reads it (the wrapper adds no bytes). Against a later save of the same VI the value agrees 36 of 36 times, among them JKI VI Tester `Build VI Tester Project Provider.vi` 8.2 (git 367b581) against 17.0: `tdOffset` 05 and 07 hold `<Boolean>1</Boolean>` where the 17.0 save's `DefaultData` is `01`, and 03 and 09 hold `<Boolean>0</Boolean>` where the 17.0 save has none (the type's default). A fill whose tag `flatten_data_fill` does not read (a class instance, `LVObjCtl`, a queue, Dynamic Data, a Variant: 25 of 875) gives no value. `DefaultDataSpace.unsaved_is_type_default` is false for an 8.x VI only for a control with no `tdOffset`, a case with no 8.x example.

## Search and Replace String records its Regular Expression mode in the node's `objFlags` (bit 0x2000000), and then shows the `multiline?` terminal

NI: "To include the multiline? input and enable advanced regular expression searches, right-click the function and select Regular Expression" (labview-api-ref, `functions/search-and-replace-string.html`). A `prim` element with `primResID` 3914 always lists all twelve terminals (`parmIndex` 0 to 5, 7 to 11 and 15). Across 273 such nodes in 32 extracted VIs:

- 267 have no `<objFlags>` of their own and the terminal `parmIndex` 3 (`multiline?`) has `objFlags` `8388608` (0x800000, hidden) or `8392704` (0x800000 | 0x1000).
- 6 (all in `IE_Open Help Link.vi`, ni-labview-icon-editor) have `<objFlags>33554432</objFlags>` (0x2000000) and terminal 3 carries no 0x800000.

So the mode is the node's own 0x2000000 bit, read by `ops/search_and_replace.py` from the node's `obj_flags`; the same node shows the hidden bit clear on `multiline?`. Every other field compared (`primIndex` 406, 425, 441 or 454, `shortCount`, `clumpNum`, the per-terminal `dsw`) varies without tracking the mode. Only one corpus node is in Regular Expression mode, so the bit is the whole evidence for the mode; that node's `search string` is the constant `'nihelplauncher://docs/csh'`.

## Write to Text File records Convert EOL in the node's `objFlags` (bit 0x2000000)

NI: "This function appends platform-dependent, end-of-line (EOL) characters to the elements of an array even if you right-click the function and remove the checkmark next to the Convert EOL shortcut menu item" (labview-api-ref, `functions/write-to-text-file.html`). Across the 15 distinct block diagrams in the extraction cache with a `prim` element of `primResID` 8080:

- 14 have `<objFlags>33555072</objFlags>` (0x2000280).
- 1 (`vi-f5437a9ad902c061`, an add-on installer that writes the constant `'{\n    "AddonName": "labview-icon-editor", ...}'` to `lvaddoninfo.json` through Open/Create/Replace File) has `<objFlags>640</objFlags>` (0x280): the 0x2000000 bit is clear.

The menu item is checked by default, so the bit set is Convert EOL on and a VI that writes a JSON file's line feeds as they are is the one with it off. The same bit is the Regular Expression mode of Search and Replace String (above); `ops/write_to_text_file.py` reads it from the node's `obj_flags`. Only one node has it clear, so this one VI is the whole evidence for the clear state. Read from Text File (8070) nodes carry 33555072 or 100663936 (0x6000280: 0x4000000 also set), another option bit that is not decoded.

## In Range and Coerce records Include Lower/Upper Limit in the node's `objFlags` (bits 0x200000 and 0x100000) — UNVERIFIED

In the 60 `prim` elements of `primResID` 1127 in the extraction cache (the maintainer's count), 34 have `<objFlags>3145728</objFlags>` (0x300000) and 26 have `<objFlags>2097152</objFlags>` (0x200000). Bit 0x200000 is set on all 60; bit 0x100000 varies.

The behaviour is documented outside the file: the node's right-click menu has "Include lower limit" and "Include upper limit"; by default the lower limit is included and the upper limit excluded; the settings affect only `In Range?`, and `coerced(x)` always clamps to the exact limits (forums.ni.com/t5/LabVIEW/Upper-Limit-In-Range-and-Coerce/td-p/1951401 and its page 2; Idea Exchange idi-p/4428096, which asks for include-upper as the default). A third-party scripting tool carries the same two settings as the attributes `includeLow` / `includeHigh` (github.com/Zuehlke/labview-mcp issue 106; there an absent attribute excludes both, unlike the editor default).

Reading 0x200000 as Include Lower Limit and 0x100000 as Include Upper Limit is the maintainer's decision (2026-11-16, from that web search). It fits the default, since 2097152 (only 0x200000) is lower included and upper excluded, but no source states which bit is which, so it stays UNVERIFIED. Checked and not distinguishing: a 2097152 node (`vi-da3f61738cb57879`, SET_ActiveLayer.vi) and a 3145728 node (`vi-dc6fdf7948327a25`, SET_Origin.vi) have the same terminals, the same `dco` flags and the same `primIndex` 118, so `objFlags` is the only record of the setting in the file. In SET_ActiveLayer.vi only `coerced(x)` is wired, so no corpus caller examined shows the effect on `In Range?`. The Compare Elements/Compare Aggregates setting has no bit of its own in these nodes; it is settled by deduction (CLAUDE.md rule 4), not decoded. NI's "Using Comparison Functions" page (docs-be `labview/page/using-comparison-functions.html`) says that in Compare Aggregates mode "Clusters you compare must include the same number of elements, each element … compatible types", and that in Compare Elements mode the functions "compare an array or cluster of a data type to a scalar of the same data type and produce an array or cluster of Boolean values". Three corpus nodes compare a cluster x to scalar limits, which only Compare Elements allows, and all 60 corpus nodes have identical `objFlags` apart from bit 0x100000, so every one is in Compare Elements. lvkit generates Compare Elements for a cluster: In Range? is a cluster of Booleans shaped like x, coerced(x) the cluster with each field clamped, each field against the matching field of a cluster limit or the scalar limit. Compare Aggregates is never generated; a future node with a different `objFlags` bit pattern would need it.

NI's function page (`https://www.ni.com/docs/en-US/bundle/labview-api-ref/page/functions/in-range-and-coerce.html`) states the default: the node includes the lower limit and excludes the upper; the shortcut menu has Include Upper Limit and Include Lower Limit.

`ops/in_range_and_coerce.py` reads the two bits through `data/function_options.json` (`function_options.py`); a node with no `objFlags` takes the default.

## Coerce To Type's input 0 is `x` and input 1 is `type`, in every corpus caller

NI lists `type` first, then `x` (labview-api-ref, `functions/coerce-to-type.html`: "`type` ... wire a constant or control of the desired data type to `type`. LabVIEW ignores any data in the constant or control wired to `type`"), so the page's order is not the pane's. A `prim` element of `primResID` 2402 has the terminals `parmIndex` 0 and 1 (inputs) and 2 (output). In the 17 nodes of the 9 distinct block diagrams in the extraction cache, the terminal that only names a type is always input 1 and the data is always input 0:

- 7 nodes rename a user event registration refnum: input 0 from Read Event or Reg Events, input 1 the refnum constant (`None`).
- 4 nodes coerce the constant `2147483647` (input 0) to the type of a subVI output (input 1), a unit unsigned 8-bit (2) or 16-bit (2) integer; the 4 other unit nodes are fed by loop tunnels on both inputs.
- 1 node takes Increment (input 0) and a field of an Unbundle By Name (input 1), a 64-bit integer; 1 takes CenterRectInBnds.vi (input 0) and a field of an Unbundle By Name (input 1), a cluster of four 16-bit integers.

Receipt: `vi-50a531018d6ea272` (input 0 from Read Event / Reg Events, input 1 the `None` constant), `vi-de8821a85e86ed27` (input 0 the constant `2147483647`, input 1 a subVI output). `ops/coerce_to_type.py` reads input 0 as `x`.

## A User Defined (`RefType` 21) and a User Defined Tag Flatten (`RefType` 29) refnum store a class, a client and a type name

After the 4-byte descriptor header and the 16-bit refnum kind, both kinds store: the class as a length byte and its characters, padded to an even byte count (length + 1); in a file saved by LabVIEW 8.2.0.4 to 8.2.1.0 or 8.5.0.1 or later, a 16-bit first-client flag, and when it is not 0 the client's type index (a 16-bit value, or 32 bits with the high bit set); the type name, in the same length-and-characters form padded to even size; then, in a file saved by 8.5.0.4 to 8.5.1.0 or 8.6.0.1 or later, the Variant. pylabview reads this for kind 21 (`RefnumUsrDefined`, `LVdatatyperef.py:801`) and reads none of the type name for kind 29, whose class stops after the client list (`RefnumUsrDefTagFlt`, `LVdatatyperef.py:1104`); lvkit's patch 14 (`_pylabview_patches.py`) reads kind 29 as kind 21.

Bytes of `pco.camera_Simple_Example_IMAQ.vi` (an IMAQ image control's type, after its 16-bit kind `00 1d`): `09 "IMAQImage"`, `00 01`, `00 9d`, `09 "IMAQImage"`, then the Variant. The class and the type name are both `IMAQImage`; a descriptor of that VI has either no client (`00 00`) or client 157. Kind 29 occurs in 17 VIs of the LabVIEW-DAQ sample (an IMAQ image refnum; counted among the VIs whose type pool had a stub); each of its descriptors is read in full (class, client, type name, Variant).

## A generic VI Server reference (`RefType="LVObjCtl"`) names its class in `CtlFlags`: 0x0001 Application, 0x0002 VI

The type descriptor of a generic VI Server reference carries `CtlFlags` next to `RefType="LVObjCtl"`. Across the extracted corpus, every descriptor labelled `This VI` has `CtlFlags="0x0002"` (217 of 217) and every one labelled `This Application` has `0x0001` (109 of 109); the other descriptors with those values carry labels such as `VIRef`, `IE VI Ref`, `vi reference` (0x0002) and `application reference (local)`, `AppInst` (0x0001). Other values (0x0008, 0x001E, 0x001B, 0x0042 ...) are the control classes of control references (a `Font ComboBox` reference is 0x001D); they are not named here.

The `oMId` of the `ctlRefConst` element does NOT identify the class: the `This VI` constants in the corpus carry `061F`, `002E`, `0049`, `02B4`, `000D`, `0033` and `0010`. lvkit reads `CtlFlags` into `LVType.server_class` (`vi_server_classes.py`, the one reader), so a `This VI` constant is told from `This Application` by its type, not its label. `server_class` is the class name, in this order: 1 Application, 2 VI; 3 to 56 the name NI's Class ID table gives (`data/control_classes.json`, `class_ids`: for example 0x08 Boolean, 0x1E Cluster, 0x2E MCListbox); any other number the row of `data/vi_server_classes.json`; a number in no row is `?0x<8 hex digits>` (0x0042 is `?0x00000042`, never expanded to "Tree" by guess); None when the type stores no `CtlFlags`. The rows outside NI's table are the class in NI's VI Server Class Hierarchy (docs-be.ni.com/api/bundle/labview-api-ref/page/properties-and-methods/vi-server/class-hierarchy.html) that the stored node class names of that number equal exactly (`docs/_internal/design/lvnet-evidence/exact_classes.py` over the Property Node and Invoke Node rows of the corpus); where a number's stored names include an abbreviation that is no hierarchy name, only the exact one is taken (`CaseSel` and `SubPnl` are never read as a class):

| Number | Class | Stored node class names (rows) |
|---|---|---|
| 0x0001 | Application | `This Application` 109 of 109 |
| 0x0002 | VI | `This VI` 217 of 217 |
| 0x0039 | DAQmxName | `DAQmxName` 3 of 3 |
| 0x0041 | SubPanel | `SubPanel` 5, `SubPnl` 2 |
| 0x0049 | Project | `Project` 71 of 71 |
| 0x004A | ProjectItem | `ProjectItem` 195 of 195 |
| 0x004B | Pane | `Pane` 10 of 10 |
| 0x0050 | Library | `Library` 84 of 84 |
| 0x0053 | XYGraph | `XYGraph` 1 of 1 |
| 0x0055 | LVClassLibrary | `LVClassLibrary` 93 of 93 |
| 0x005F | TargetItem | `TargetItem` 41 of 41 |
| 0x4001 | Terminal | `Terminal` 7, `Term` 3 (#364); sample corpus `Term` 48 |
| 0x4005 | NumericConstant | `NumericConstant` 4 of 4 |
| 0x4008 | StringConstant | `StringConstant` 1 (#364); sample corpus `StrCnst` 21 |
| 0x400B | ControlTerminal | `CtrlTerm` 4, `ControlTerminal` 1 (#364); sample corpus `CtrlTerm` 7 |
| 0x4010 | Function | `Function` 10, `Func` 2 (#364); sample corpus `Func` 4 |
| 0x4011 | SubVI | `SubVI` 29 of 29 |
| 0x4017 | Sequence | `Seq` 3, `Sequence` 1 (#364) |
| 0x4018 | CaseStructure | `CaseStructure` 2, `CaseSel` 36 |
| 0x4025 | Node | `Node` 1 of 1 |
| 0x4027 | TopLevelDiagram | `TopLevelDiagram` 11, `TopLvlDiag` 2 (#364); sample corpus `TopLvlDiag` 11 |
| 0x402A | Tunnel | `Tunnel` 1 (#364); sample corpus `Tun` 2 |
| 0x4032 | ForLoop | `ForLoop` 4, `FLoop` 2 (#364); sample corpus `FLoop` 1 |
| 0x4033 | WhileLoop | `WhileLoop` 2, `WLoop` 2 (#364) |
| 0x4037 | Wire | `Wire` 5 of 5 |
| 0x4048 | OuterTerminal | `OuterTerminal` 1 (#364); sample corpus `OutrTerm` 6 |
| 0x4053 | TimedLoop | `TimedLoop` 2 (#364) |
| 0x405C | Bundler | `Bundler` 10 of 10 |
| 0x405D | Unbundler | `Unbundler` 10 of 10 |
| 0x4067 | DisableStructure | `DisableStructure` 2 of 2 |
| 0x4070 | TimedSequence | `TimedSequence` 3 (#364) |

Numbers whose stored names are in no hierarchy spelling stay unknown: 0x0042 (`Tree`, 102 rows), 0x0048 (`RadioBtnsControl`), 0x004D (`BuildSpec`), 0x005A (`Scroll`), 0x005B (`LVTarget`), 0x0065 (`PolyVI`), 0x0066 (`LVClassControl`), 0x4000, 0x4002, 0x4014, 0x401A, 0x404A, 0x404B, 0x405F and 0x406F (no stored name equals a hierarchy name, or none is stored) and the other 0x4000 to 0x4087 diagram classes. The rows for 0x4001 to 0x4070 marked #364 rest on a tally of the stored node class names that a user read from their own VIs (the VI Scripting examples), cited by issue in each row's source (maintainer's decision, 2026-12-14), with the sample corpus's own short names where it has them. The table is keyed by the number alone, so a front-panel reference control, a constant and a Property Node of one number read the same class.

## An Index Array index terminal's DCO `objFlags` bit 0x10000 means indexing is disabled for that dimension (the whole dimension is taken)

Read over every `aIndx` node in the 195 sample VIs plus the Pico set, on the `dco` element of each index terminal (parmIndex above 0):

- All 12 unwired indexes of arrays of rank 2 or more carry 0x10000 (8 on rank 2, 4 on rank 3).
- None of the 65 wired indexes carries it (51 on rank 1, 8 on rank 2, 6 on rank 3).
- None of the 8 unwired rank-1 indexes carries it; they carry 0x80000 instead (for example `objFlags` 6815744).
- Examples: a rank-2 node with the row unwired has dim 0 `0x210000` and dim 1 `0x400000`; with the column unwired, dim 0 `0x200000` and dim 1 `0x410000`; a rank-3 node wired on the first index only has `0x200000`, `0x10000`, `0x410000`; a rank-3 node with all three wired has `0x200000`, none, `0x400000`; a wired rank-1 index is `0x600000`.

The same bit means "inverted" on a compound arithmetic terminal; lvkit reads it as indexing-disabled only for `aIndx` nodes (`Terminal.indexing_disabled`). Caveat: no corpus node is a 2-D (or higher) Index Array with nothing wired, so an index that is enabled but unwired in N-D is never observed; that case follows NI's rule that the first dimension is indexed by default and the others are disabled.

## A method name in a link record is a pascal string wrapping a second one: `[len][0x01][name length][name bytes]`

In the link records of `_LIbd.bin` (the `IUVI`, `DyOM` and `VIPI` name lists), a library or class name is a plain pascal string (`[len][text]`), but a method name is wrapped: the outer length counts the inner two bytes, then `0x01`, then the name's own byte length, then the name's bytes. Example (`Initialize MeasurementLink Session.vi`, 37 bytes): `27 01 25 49 6e 69 74 ...` (outer length 0x27 = 39 = 2 + 37, wrapper `01`, name length 0x25). The inner length is a raw byte, so for a name of 32 bytes or more it is a printable character (0x25 is `%`) and from 128 bytes on it is not ASCII; in the block-diagram XML the wrapper reaches lvkit as text (`&#x01;` then the length as a control-character entity or a character), so the length must be counted in bytes of the text encoding the XML was decoded with (the VI's own `vers` language, `text_encoding.xml_text_encoding`; not the reading machine's), not characters. A name whose inner length does not equal the bytes that follow is not a wrapped name. lvkit unwraps it in one place, `text_encoding.unwrap_pascal_name` (and recognises the empty wrapped name `07 00` in one place, `text_encoding.is_empty_wrapped_name`), used by the binary readers (`parser/link_table.py`, `parse_vipi_from_livi` in `parser/metadata.py`) and, via re-encoding, for the XML text.

## A VI's `LIBN` block is its own owner chain, outermost first; its qualified name is that chain plus its file name (maintainer-confirmed)

The main XML's `<LIBN>` block ("Library Names") lists the libraries and classes that own the VI, outermost first, one `<Library>` per owner. The VI's qualified name is that chain followed by its file name, in every view and every lookup. The name the VI stores for itself (`LVIN`'s `Unk1`, `LVSR`'s `Name`) is not read for it: in the reported corpus VIs it is the bare file name. Confirmed by the maintainer; recorded examples (`LVIN` name → `LIBN` chain):

- AF `Core/AFDebug/Protected Actor Handle/Ping.vi`: `Ping.vi` → `["AF Debug.lvlib", "Protected Actor Handle.lvclass"]`, so `AF Debug.lvlib:Protected Actor Handle.lvclass:Ping.vi`.
- measurement-plugin `Runtime/Measurements/Measurement Service V1/Destroy.vi`: `Destroy.vi` → `["NI Measurement Plug-In SDK.lvlib", "Measurement Service V1.lvclass"]`.
- icon-editor `resource/plugins/NIIconEditor/Body Text/Apply Body Text.vi`: `Apply Body Text.vi` → `["lv_icon.lvlib"]`; the vi.lib `lv_icon/Classes/Icon Framework/Apply Body Text.vi` it calls → `["Icon.lvclass"]`.
- configurable-af `source/Test Launcher AF Configurable.vi`: no `LIBN` (the chain is empty, the name is the file name).
- DCAF `source/editor node/Add New Line.vi`: `["DAQmx Module editor node.lvclass"]`, while the class file is `Daqmx Module editor node.lvclass`: the chain spells the class as the VI saved it; a class or library itself is named by its file (lvkit names a member by the class that lists it when that class is loaded).

The `VILB` record (above) names the VI's own class or library and has an empty `LinkSaveQualName`; that file is the last entry of the `LIBN` chain (compared without regard to case), so the record's qualified name is the chain.

## A class or library is named by its file; `NI.Lib.LocalName` is a localized display name, not its identity

A `.lvclass` or `.lvlib` is named by its file name, and its members' qualified names are built from file names. NI's public sources:

- "Save the class for the first time will change the class name from its given untitled name to the file name." (*Preserving LabVIEW Class Data*, https://www.ni.com/en/support/documentation/supplemental/07/preserving-labview-class-data.html; quoted from a page summary, not a verbatim copy.)
- "A qualified name includes the filename and the qualified name of the owning project library." (*Using Libraries in LabVIEW Projects*, https://docs-be.ni.com/api/bundle/labview/page/using-libraries-in-labview-projects.html.) Classes are namespaces like libraries: "LabVIEW namespaces include project libraries, packed project libraries, and LabVIEW classes." (NI error 19057, https://docs-be.ni.com/api/bundle/ni-package-builder/page/e-19057.html.)
- On renaming a class: "If the VI was not in memory when you renamed the class, the VI loads broken unless it can find a class of the old name." (*Preserving LabVIEW Class Data*, from a page summary.)

The `.lvclass`/`.lvlib` XML may also hold `<Property Name="NI.Lib.LocalName" Type="Str">`. NI's docs do not describe it; labviewwiki's *Library class/Localized Name property* calls it "The localized name of the item" (secondary source). It is not the class's name. In the sample corpus, 221 of 251 class and library files store no `LocalName`, 27 store one equal to the file name, and 3 differ (all in LabVIEW-OOP-Classes): `Temp.lvclass` (`Temperature`), `Power Supply.lvclass` (`PowerSupply`), `Database_UUT.lvclass` (`Database`). In each of the 3, every member VI's `LIBN` names the class by its file (`Temp.lvclass`, `Power Supply.lvclass`, `Database_UUT.lvclass`).

Type descriptors can still carry an old name. Three `Temp.lvclass` files (`utils/Temp_New.vi`, `utils/Temp_GetAttributes.vi`, `protected/ObjectAttributes.ctl`) hold a second pair of class-refnum types (`reference in`/`reference out`) whose `Item Text` is `Temperature.lvclass`, beside the `Temp.lvclass` pair their front panel controls use. That fits types saved before a rename (`Temperature` → `Temp`), but the file records no history, so this is an inference. lvkit names that class `Temp.lvclass` everywhere (the class file, the `LIBN` chains, the loaded callee's pane).

## Membership: a class's or library's file lists its members; a VI's `VILB` record is only its claim

A `.lvclass` or `.lvlib` lists its members by URL (`Item` elements), and a VI records, in its `VILB` link record, the class or library it says it is in. The container's list decides. NI's error page (verbatim, docs-be.ni.com `labview-api-ref/page/errors/library-does-not-claim-vi.html`, under *Project Library Errors*): "This VI claims to be part of a library, but that library does not claim to own this VI. If a project library owns a VI, the VI cannot be executed or edited unless that project library is loaded into memory. LabVIEW cannot load the project library that owns this VI. To correct this error, find and load the project library or select File»Disconnect from Library on the VI." Community sources (LAVA, *Find Items Incorrectly Claimed by a Library*) describe the reverse, a library listing an item that does not claim it back, as broken too.

Measured over the sample corpus (the 916 VIs already extracted whose own record names a class; 162 classes): 15 VIs claim a class whose file does not list them, in any form (the raw class XML and every decoded binary property were searched): 12 are not in the class file at all (JKI-VI-Tester `Classes/TestSuite/New.vi`, `Classes/TextTestRunner/run.vi`, `Prototype/.../MyTestCase/MyNewVI.vi`; LabVIEW-OOP-Classes `Timer_class/wfg.vi`, …) and 3 are stray copies of a file the class lists elsewhere (JKI-EasyXML `EasyXMLTest/testNestedElementWithAttributes.vi`, listed under `testAttributes/`; DCAF `editor node/Read Data Rate.vi`; LabVIEW-OOP-Classes `DI_class/Set DO.vi`, claiming `DO.lvclass`). No class lists a VI whose own record names another owner. lvkit keeps both sides by path (`owns` from the list, `claims_owner` from the `VILB` record, `graph/membership.py`), treats only the listed VI as a member, and reports either one-sided case as a note on the VI (both files are read whole).

## A class records the library chain it is in: `NI.Lib.ContainingLib` and `NI.Lib.ContainingLibPath`

A `.lvclass` in a library carries `<Property Name="NI.Lib.ContainingLib" Type="Str">` with the full library chain, outermost first (`MyParentLibrary.lvlib:MyLibrary.lvlib`), and `NI.Lib.ContainingLibPath` with the path of the library that lists it (`../../Actor Framework.lvlib`, a member URL, so relative per the save version, above). Corpus: 85 of 162 classes carry both; every recorded path names an existing library that lists the class, and the chain's last part is that library's file name. The other 77 carry neither and are in no library. lvkit names a class by this chain plus its file name (`LVClass.containing_library`), never by a caller's spelling of it. (9 of 89 `.lvlib` files carry the pair too.)

The private-data control's URL follows the same version rule: the 6 LabVIEW 8.2 classes write `X.lvclass/X.ctl` (relative to the class's folder), the 149 classes saved by 2010–2021 write `X.ctl` (relative to the class file as a folder); both name the control inside the class (`structure.member_url_base`).

## A link record's name parts end at the file its path names; a record in the caller's own library or class omits that owner

Every link record starts with its name parts then its path (`_read_basic_head`, the same in every saving version), in the raw `_LI*.bin` sidecars as in the decoded `LinkSaveQualName`. The parts up to the one that equals the path's last component (case-insensitive) are the qualified name the record gives that file; parts after it (a method of a class) are not that file's. The `\x07\x00` part that ends the name list of a `VIPI`/`FPPI`/`TCPI`/`DDPI` record (a wrapped name of kind 7 and length 0: it holds no name; as XML text `&#x07;&#x00;`) is in the raw sidecars and the decoded `LinkSaveQualName` alike, and both readers leave it out of a record's names (`text_encoding.is_empty_wrapped_name`); in the corpus every two-byte name part is this one. Examples from the icon-editor `Apply Body Text.vi` (`LIBN` `["lv_icon.lvlib"]`): `FPPI` `["History.lvlib", "History.lvclass", "\x07\x00"]` with path `.../History/History.lvclass` names `History.lvlib:History.lvclass`, which the VI's types spell `lv_icon.lvlib:History.lvlib:History.lvclass` (the caller's own library is left out); `TDCC` `["Font.ctl"]` names `Font.ctl`. A record can name a second file after its own path: a second name list (u32 count, Pascal name parts, no padding) ends exactly where that file's `PTH0` starts. In measurement-plugin `Post-Build Action.vi` (`_LIbd.bin`, offsets 0x1c5–0x207), the `TCPI` record's own path is the VI's class `Measurement Plugin Template.lvclass`; then count 2, `NI Measurement Plug-In SDK.lvlib`, `Measurement Plugin Service.lvclass`, then the absolute path of that class: the record names `NI Measurement Plug-In SDK.lvlib:Measurement Plugin Service.lvclass` (`decode_record_names`). Some records hold only the empty wrapped name (AF Debug `Ping.vi`'s `FPPI`/`DDPI` records of its own class's path); they name no file. Such a record is still the VI's record of that file: a record of the same path that does name it gives the name (Ping.vi's `VILB`), else the file is named by its file name, as LabVIEW names a class.

## A call's connector pane records an unused position as a `Void` slot

The Function type a call's `<connectorTM>` names lists one child per pane position; a position the called VI does not use is `TypeID` of the `Void` type with `Flags="0x0000"`. Example: DCAF-DAQModule `module/execution/output.vi`, the Function type of `DAQmx Write (Analog 1D DBL NChan 1Samp).vi` (pattern `0x108`, 16 positions): positions 2, 3, 5, 6, 8, 12, 13 and 14 are `TypeID="4"` (`Void`), the others are `task/channels in`, `auto start`, `task out`, `data`, `timeout`, `number of samples written per channel`, `error in` and `error out`.

## "Clear indicators when called" is bit 24 of the VI's second flag word (`ClearIndMask`)

pylabview names it in `VI_FLAGS2` (`LVinstrument.py`): `ClearIndMask = 1 << 24  # Clear charts etc on call. in LV14: Execution -> Clear indicators when called`. Every extracted VI's main XML carries it as the attribute `ClearIndMask="0"` or `"1"` (in `<Execution2>`); lvkit parses it into `ExecutionProps.clear_indicators_when_called` (`parser/metadata.py`, `graph/models.py`). About a dozen distinct corpus VIs set it, among them the icon editor's `lv_icon`. What the flag means for generated code is decision 15 of `errors-as-values.md`.

## A class Property Node row names its property by its project-tree path: folders and item, joined by `:`

The row's `PropItemName` is the virtual folders the property sits in, then its Property Definition item, joined with `:` — `"Accessor:Pin Map Context"` in the measurement-plugin VIs that read Measure Call Context (folder `Accessor`, item `Pin Map Context`), `Customize:Properties:Rate` for a DCAF property nested two folders deep. The class file records the same folders and item (`structure.py:_parse_items`), so lvkit records each property's `accessor_path` in that form and matches a row to its accessor VI by it; `NI.ClassItem.Property.LongName` is the display name.

## "Ignore Errors Inside Node" on a Property Node: not decoded

pylabview names no field for it. A tally of the `objFlags` of every `propNode` in 20,000 extracted block diagrams finds about 35 distinct values that differ in several bits (`0x1000`, `0x10000`, `0x40000`, `0x200000`, `0x400000`, `0x2000000`, `0x8000000`, `0x10000000`), and no node is known to have the option set, so no bit can be tied to it. lvkit generates every Property Node with NI's default (stop at the first row's error).

## An Error Ring XNode keeps its code, description, error/warning and call-chain choices in its `<StateData>`; the diagram inside it builds the error from them

An Error Ring is a `class="xNode"` of the XNode library `<vilib>/ErrorRing/Error Ring.xnode`, which the VI's link table names (next section); its `<displayName>` is hex ASCII for `Error Ring` (`4572726F722052696E67`), a display name lvkit does not identify it by. NI's public page (`https://docs-be.ni.com/api/bundle/labview-api-ref/page/vi-lib/errorring/error-ring-xnode.html`) names its parts: an error/warning toggle, an include/exclude call chain toggle, the code and its description; the description takes Format Into String specifiers (`%s`, `%T`), and the ring grows one input per specifier (`https://docs-be.ni.com/api/bundle/labview/page/defining-a-custom-error-code-from-the-error-ring.html`).

`<StateData>` is hex of big-endian fields; a string is a u32 byte count then its bytes (`parser/error_ring.py`):

| Field | Example (`Wire FP Controls to Accessor UnBundler.vi`) |
|---|---|
| string: short label | `6005: Attributes don't match VI prototy...` |
| string: full label | `6005: Attributes don't match VI prototype.` |
| i32: error code | `00001775` = 6005 |
| string: code range | `Custom` (`LabVIEW` for NI's codes, `No Error` for 0) |
| string: description | `Attributes don't match VI prototype.` (empty for a `LabVIEW` code) |
| u8: 1 = error, 0 = warning | `00` |
| u32: format inputs | `00000000` |
| format-input records, in stored order | see below (`ErrorRing.format_input_records`) |
| u8: 1 = include the call chain | `01` |
| u8: 1 = show the explanation text | `01` |

Receipts, all from the actor-framework, configurable-dqmh-example and measurement-plugin-labview samples, 30 distinct rings in 52 cached block diagrams:

- **Error / warning byte:** every ring has `01` except 6005 above, whose inside diagram wires `is warning? (False)` = TRUE into Error Cluster From Error Code. This rests on that one warning sample.
- **Format inputs:** the count equals the node's input terminals (0, 1 or 2: the ring of code 1639 in `Testing Support/Test Launch For Nested Actor Without Caller.vi` has two, `parameter 0` and `parameter 1`, in the order of the description's two `%s`). A record is a u32 head word (`0x14008000`; `0x20008000` on the 1639 ring), a type descriptor list (u32 count 1, then one descriptor: `0008 0030 FFFFFFFF`, a String, or `0014 4030 FFFFFFFF 0A "class name"`, a labelled String whose label is the input's name; `parser/td_pool.py` `read_td_list`), 11 bytes (`00 01` then nine zeros in every sample), a flag byte, and, when the flag is `01`, a string (`wired`). The 1639 ring stores four records for its two inputs: each input's record has the flag set and `wired`, followed by a second record of the same descriptor with the flag clear. `ErrorRing.format_input_records` keeps every stored record in order. Not settled by the samples or NI's pages (kept as stored, `head`, `unsettled`, `string`): the head word, the 11 bytes and what the `wired` string and the second record mean. Evidence: 9 of the 33 distinct rings in the cache have records (`5000` to `5005` and `1`: head `0x14008000`, no flag; `1639`: head `0x20008000`).
- **Call-chain byte:** where it is `00` (codes 6007 and 6011 in `MessageRescripter/Support/Find Target Actor.vi`, 1602 in `Tools/run_diff.vi`) the inside diagram is one error cluster constant, status TRUE, the code, source `<err>` + the description (`"<err>Rescripting failed. ..."`, empty when there is no description); where it is `01` the inside diagram is a call of Error Cluster From Error Code.vi with constants `show call chain? (False)` = TRUE, `error code (0)` = the code, `error message ("")` = the description (absent for a `LabVIEW` code) and `is warning? (False)`; with format inputs the description is the `format string` of a Format Into String node whose result is the error message.
- **Last byte:** NI's "Visible Items » Error Explanation Text" (shown or hidden; `https://docs-be.ni.com/api/bundle/labview-api-ref/page/vi-lib/errorring/error-ring-xnode.html`). It is `00` on exactly the 5 of 33 distinct rings whose short label is the bare code (`20`, `21`, `1003`, `6010`, and code 0 as `0`) and `01` on the other 28, whose label reads `code: text`; the inside diagram is the same either way. `ErrorRing.shows_explanation`.
- **Strings:** the second string is the label uncut (`-61447: LabVIEW FPGA: LabVIEW cannot locate the VI.`; the first is cut with `...` when long) and is the only stored copy of a code's own message, since `description` is empty for one; the string after the code is the range chosen in NI's Select Error dialog (`Custom` 22 of 33, `LabVIEW` 8, `LabVIEW FPGA` 1, `No Error` 1, empty on one code-0 ring). `ErrorRing.full_label`, `ErrorRing.code_range`.
- **Code 0** (`No Error`): the inside diagram is an all-zero error cluster constant.

Codegen (`codegen/nodes/error_ring.py`) writes what the inside diagram computes: with the call chain, `LabVIEWError(code, message=<description, formatted from the inputs; or NI's text for the code>, status)`, as Error Cluster From Error Code is generated; without it, `LabVIEWError(code, source="<err>" + description, status)`; code 0 is `None`. A ring whose blob does not read as these fields, a specifier other than `%s`, a non-string input, or format inputs with the call chain excluded (no sample) is a gap.

## An XNode's library is named by an `XNXI` record of the block-diagram link table, found by the node's uid

Every XNode library a block diagram uses has one `XNXI` ("XNode To XInterface") record in `LIbd` under `BDHP`: `LinkSaveQualName` is the `.xnode` file name, `LinkSavePathRef` its recorded path and `LinkOffsetList` the heap uid of each XNode of it. Receipt: `actor-framework` `vi-8c56194222b659ce/vi.xml` (code 0 ring), `LinkSaveQualName` `Error Ring.xnode`, `LinkSavePathRef` `<vilib>` / `ErrorRing` / `Error Ring.xnode`, `Offset` `0x024E` = uid 590, the ring's uid. pylabview reads it as `LinkObjXNodeToXInterface`: `parseOffsetLinkSaveInfo` (the typed link head an `IUVI` record starts with, then the uid list), then the generic link info (8.6.0.2 and later). For 8 of the 52 ring diagrams the link table stays the raw `_LIbd.bin` sidecar; `link_table.decode_xnode_links` reads the same fields there (e.g. `vi-29d48b8434b61e4c`, uids 497 and 1008). All 52 ring diagrams' rings, and the 8 diagrams with a Match Regular Expression XNode (`<vilib>/regexp/Match Regular Expression.xnode`), are named by their record (`parser/xnode_links.py`). The code generator picks an XNode's generator by this path (`codegen/nodes/xnode.py`).

## An FPGA XNode's `<StateData>` holds its bound resource, its drawn labels, its method list and its item records

`<StateData>` of an FPGA Interface XNode (FIFO, Memory, Register, Handshake and FPGA I/O nodes) is hex of big-endian fields; a string is a u32 byte count then its bytes (`parser/xnode_state.py`). Receipts are the 2002 `class="xNode"` nodes of the cached corpus, 2000 of which hold a `<StateData>`. Seven fields are proven (leading name, label record, interface descriptor, item record, resource record, item list, method record); every other byte is unread (`field_spans` lists the proven spans, `first_unexplained` the first byte outside them).

- **Leading name (offset 0):** the string at offset 0, on 562 of the 2000 nodes: 461 Error Rings (their label), 53 Invoke Methods (the method, below), 21 FIFO Writes, 7 FIFO Reads, 4 FIFO Clears, 2 Memory, 1 Memory Write, 4 Handshake Reads, 4 Handshake Writes and 5 FPGA I/O Property Nodes. On a resource node it is the resource the node is bound to (`Tx Signal FPGA`, `TTL_Handshake2`, `Diode-in.{A117026A-AD51-4C63-8341-085C842E9D22}`). The other 1438 have no string at offset 0, so no leading resource; Register Read and Write, Memory Read, FIFO Get Number of Elements to Read, VI-Defined Memory, Register and FIFO Configuration and FPGA I/O Node (205 nodes) among them have no bound resource, and 181 of those 205 start with `00 00 00 00`.
- **GUID suffix:** 473 strings of the corpus blobs hold `.{`; all 473 end with exactly `.{`, 36 characters (hex digits, hyphens at 8, 13, 18 and 23) and `}`, 39 characters in all, and none holds `.{` elsewhere. The reader cuts the last 39 characters when they have that layout, never by pattern; a name that does not end so is kept whole.
- **Label record:** `u32 length, 4 x u16 rect, u32 2, text`, then an optional `20` and `ff ff ff fe`. 274 records in 158 nodes; 294 byte runs have a head of this shape (printable text, a rectangle with bottom > top and right > left), and all 274 with kind 2 have the tail, the other 20 have neither. The rect is `(top, left, bottom, right)` in the node's own coordinates, the frame of the terminals' `<termBounds>`: on a FIFO Write whose Element, Timeout and Timed Out? terminals sit at tops 35, 50 and 65, the labels `Element`, `Timeout` and `Timed Out?` sit at tops 33, 48 and 63, and the header label at top 2 starts inside the top band of the reference terminals (`(0, 0, 9, 83)`). A label records what the node last drew and can be stale: the same labels (`Generated Signal FPGA`, `Write`, `Element`, `Timeout`, `Timed Out?`) sit on a FIFO Write, a FIFO Read and a FIFO Clear (`vi-f63ea04f0320c387` uid 5836) whose leading names differ (`Tx Signal FPGA`, `Tx reference`), and the label `Replay Memory 0` sits on a VI-Defined Memory whose recorded name is `Directional Gen Memory` (`vi-bc8e6cc0d8730760` uid 2817). No field proves a label is current, so a label names nothing; it is read only so its bytes belong to no other field.
- **Interface descriptor:** `<Interface>...</Interface>` with a u16 byte count before it (562, the XML's length, on `vi-c716b8843bed2d11` uid 866; the XML holds newlines). 295 descriptors in 148 nodes: every `<Interface>` tag of the corpus has a u16 count equal to its XML's length. Its `<MethodSet>` lists the methods of the resource.
- **Item record:** `u32 length, name, [u16], u32 length, id`: an item's name followed by the `<id>` of the terminal it is for. 752 records in 189 nodes: 555 have no bytes between name and id (FIFO Write `vi-bb07bdf47b355910` uid 1493: `Element` then `Write`, `Timed Out?` then `FullEmpty`, `FIFO In` then `ref in`; FIFO, Register, Memory, Handshake, filter and coefficient nodes, and 79 on FPGA I/O Nodes) and 197 have a u16, all on FPGA I/O Nodes (`Connector0/DIO16.{A117...}`, `00 00`, `00 00 00 01 30`: id `0`; `00 01` on an item recorded once, `TTL-out2.{A117...}`, `vi-aee406b773503910` uid 2652). No other gap occurs. The I/O node also lists its items once earlier with other ids (`DIO12` to `DIO17` with ids `8` to `13`, `vi-607aa2dcd61dc66b` uid 25676), so the u16 form wins for a terminal that has one. Two records of the same form that bind one id to different names bind nothing. A string that follows a string equal to a terminal id is a name, not an id (FIFO Write: `Element`, then `Timeout` `Timeout`). The scan is bounded by the length fields: a hit is the id's own counted string, and the name must be the one counted string whose bytes end exactly at the id (or two bytes before it), so no bytes between the two strings are read beyond the u16.
- **Resource record (VI-Defined Memory, Register, FIFO Configuration):** the 8 bytes `45 ff 45 ff 7d ff 01 ff`, then the resource's name as a u32-counted string. All 73 corpus nodes of these kinds (48 Memory, 24 Register, 1 FIFO Configuration) hold the 8 bytes exactly once, and a printable counted string follows. All 85 FIFO, Register, Memory and Handshake resource nodes (21 FIFO Write, 7 FIFO Read, 4 FIFO Clear, 2 FIFO Get Number of Elements to Read, 20 Register Read, 9 Register Write, 7 Memory Read, 2 Memory, 5 Memory Write, 4 Handshake Read, 4 Handshake Write) hold the 8 bytes twice and no string follows them, so the single occurrence anchors the record. The name is cross-checked against two independent sources: the saved value (`DefaultData`, `u32 length, name`) of the node's own `reference` terminal equals it on 70 of 73, and the blob records the string a second time on 59 of 73; together they cover all 73 (the 3 without a saved-value copy are `1.25 MHz Counter` Registers). A drawn label agrees on only 66: seven Memory nodes carry the stale label `Replay Memory 0` while the record and the saved value say `Directional Gen Memory`, `Pattern Gen Memory 0` to `3`. The u32 after the name is 22 on 45 nodes, 11 on 24, 21 on 3 and 19 on 1; what it counts is not decoded.
- **Item list:** `u32 K`, then K items, each the item's name as a counted string, its type, then the same counted string again, the next item starting where that copy ends. K is the number of terminals whose `<id>` is a decimal ordinal, and item i is the terminal whose `<id>` is `i` (the terminals before them are `ref in`/`ref out`). The type between the two copies is not read: the copy is the first later occurrence of the counted name, and the bound is the chain (K items, each next item a counted string starting exactly where the previous copy ends, and exactly one such list in the blob); over the 244 items of the lists the corpus binds, the copy lies up to 9229 bytes after the name (a Read/Write Control's type), so no shorter bound holds. The reader runs on every node. It holds on 5 FPGA I/O Property nodes (K 1, 1, 1, 3, 1), 3 Method nodes (K 1), 39 FPGA I/O Nodes and 31 Read/Write Controls (K 1). On the I/O Nodes the item equals the name the node's own item record binds (`REF-in`, GUID dropped); on the 25 Read/Write Control terminals it binds it equals the terminal's own `<englishName>`; two Read/Write Controls hold two lists and bind none. On the Property and Method nodes each item's stored type matches its terminal: the ring strings stored after `Voltage Range`, `AI Terminal Mode` and `Connector1:2 DIO Logic Family` (`+/- 10 V`..., `DIFF, RSE, NRSE`, `3.3V`...) are the enum values of terminals 2, 3 and 4 (`vi-c716b8843bed2d11` uid 9856 and 115), and each Method node's parameter has a Boolean terminal.
- **Method (every node):** the method is, in this order, the terminal whose `<id>` is a `<Method name>` of the interface descriptor (79 FIFO, Register, Memory and Handshake nodes: 21 FIFO Write, 7 FIFO Read, 20 Register Read, 9 Register Write, 2 Memory, 7 Memory Read, 5 Memory Write, 4 Handshake Read, 4 Handshake Write; a FIFO Clear, ids `ref in` and `ref out`, and a FIFO Get Number of Elements to Read, id `Count`, have none); a u8-counted name at offset 8 (after 8 zero bytes) followed by the same name as a counted string that the descriptor lists (`Set Output Enable`, `Set Output Data`; the 3 Method nodes); or, when the blob holds no interface descriptor, the leading string when it is the first item of the one item list that holds K + 1 items, K being the number of ordinal terminals (all 53 Invoke Method nodes: `Run`, `Host Rx Stream.Read`, `Get FPGA VI Execution Mode`; the 53 blobs hold no descriptor). In that case the leading string is the method and the node has no bound resource. No other kind holds a list of K + 1 items whose first item is its leading string.

Coverage: over the 2000 nodes no kind is accounted for to its last byte. Everything between the proven fields (the bytes before the first record, the type descriptors that start `18 00 80` or `15 00 80`, the property tables, the types between an item's two name copies) is not decoded.

## Delete (8056): input 9 is `confirm`, input 10 is `entire hierarchy`

Both are Boolean inputs, so the type cannot tell them apart and NI's page lists them in reading order only. The callers' wiring does: in measurement-plugin-labview `Source/Generator/Measurement V2 Client Generator Runtime/Cleanup Client If Error.vi` input 10 is fed by a constant whose own label is `entire hierarchy` (LabVIEW's Create Constant labels a constant with its terminal's name), and unattended VIs that delete folders wire TRUE to input 10 and leave 9 unwired (actor-framework `Core/Install Support/Stash Framework.vi`, ni-labview-icon-editor `resource/plugins/NIIconEditor/Delete Icon Editor Source Files.vi`, JKI-VI-Tester `LabVIEW Project Plugin/Build VI Tester Project Provider.vi`): a confirm dialog would defeat an unattended install. 104 cached block diagrams hold a Delete; no caller wires input 9. The other Delete primitive, 1417 (in 2 error in, 3 Path; out 0 error out, 1 Path), has no instance in the corpus; its terminal types name each role.

An XNode's terminal is an `xTunnel` dco named by its `<englishName>` (hex ASCII, #107); when that is unset (a single null byte, as on every Error Ring and Match Regular Expression XNode in the corpus) its hex `<id>` names it: `6572726F72206F7574` = `error out`, `706172616D657465722030` = `parameter 0`, and NI's own terminal names for Match Regular Expression (`input string`, `regular expression`, `whole match`, …). The views name the XNode by its library file's stem (`Error Ring`, `Match Regular Expression`).
## Every link record's head ends path, then a link flag; bit 2 marks a file in the caller's own library or class, and the record omits the owners they share

A link record starts (all versions) with the ident, a name list, and a typed path. The link flag follows the path: a u32 from LabVIEW 8.6, a u8 in 8.5, absent before (`link_table._read_link_flag`; in the XML form `LinkSaveFlag`). A type descriptor stores a class or typedef by name only (its owners, then the file), with no path; the file's own records give the path. Bit value 2 of the flag marks a file in the caller's own library or class, and the record's name then omits the owners the two share, not all of them and not a recorded number:

- `ni-labview-icon-editor/resource/plugins/NIIconEditor/History/Add Data to History.vi` (owners `lv_icon.lvlib`, `History.lvlib`): record `History.lvclass` has flag 2 and the type is `lv_icon.lvlib:History.lvlib:History.lvclass` (both owners left out); record `Global Data.ctl` has flag 3 and the type is `lv_icon.lvlib:Global Data.ctl` (one owner left out).
- `DCAF-DAQModule/source/editor node/Add Channel to Objects.vi`: record `Map.ctl` has `LinkSaveFlag=2` and the type is `DAQmx Module editor node.lvclass:Map.ctl`.

So a type name denotes a record when it equals the record's name, or the record has bit 2 and the name is the caller's first k owners (outermost first, k >= 1) plus `:` and the record's name; names compare without regard to case. The corpus has about 3,600 owner-omitted matches, all with the bit set. A name no record of the file matches is nested in one of the file's dependencies and is found in their records, nearest first. The file's own class is often recorded only by its `VILB` record. Two records of one name at different paths (`GET_LayerData.vi` records `Layer.ctl` as `/Layer.lvclass/Layer.ctl` and as `///Controls/Layer.ctl`) name two files unless only one is on the machine.

## A typedef record's offset list names the heap objects that are its instances

In `IUVI` and `TDCC` records, as in `NEXF` (above), the `LinkOffsetList/Offset` values are heap object uids.

- `IUVI` (subVI call) records in `LIbd` list the block-diagram call node's uid. DCAF `source/editor node/Add Channel to Objects.vi`: `Add Line.vi` 0x040D = 1037 → node `Add_Line_1037`; `Read UID.vi` 0x03B8 = 952; `read engine configuration.vi` 0x024A = 586; `Connect Channels.vi` 0x016F = 367.
- `TDCC` (typedef) records in `LIfp` list front-panel heap objects of class `typeDef`: the typedef's instances. Same VI: `object ref.ctl` 0x005A = 90, the `typeDef` ddo of front-panel terminal `fPDCO` uid 152, whose `typeDesc` is `TypeID(76)` = the type `Table Manager.lvlib:Table Manager.lvclass:object ref.ctl`. `Mappings.ctl` 0x009F = 159, `Map.ctl` 0x02FB = 763, `Line.ctl` 0x00C0 = 192 (a `typeDef` element inside the `Mappings` cluster), `Measurement Type.ctl` 0x0749 = 1865, `Parameters.ctl` 0x076B = 1899 — every one a `class="typeDef"` object in `vi_FPHb.xml`.
- So a typedef type is tied to its record (and so its path) by ids alone: record → object uid → the object's (or its enclosing terminal's) `typeDesc` heap type id. A nested typedef takes its type from its position in the parent cluster type.
- In 3,000 extracted corpus VIs every `TDCC` (3,297) and `IUVI` (4,459) record carries an offset list; `FPPI`, `DDPI`, `VIPI`, `VICC` and `VILB` records carry none, so a class type is tied to its record by the record's qualified name (`graph/type_records.py` `tie_class`), a typedef by these uids (`tie_typedef`, `parser/typedef_ties.py`).

## Front panel structure: the panel's `paneHierarchy` is a tree of panes and splitters; tab pages, groupers, free labels and decorations are objects in it

Counts are over the 5,141 unique front-panel heaps in the corpus. The parser reads this in `parser/fp_structure.py`, every object of a pane in the pane's content frame (the pane / origin bullet below).

- **Pane / splitter tree.** `root/paneHierarchy` has class `pane` in 5,136 files and class `splitter` in 5. A `pane` holds `bounds`, an optional `origin`, and a `zPlaneList`: the panel's object list. A `splitter` holds `bounds`, `splitterFlags`, `ratio`, and two children `topOrLeft` and `botOrRight`, each a `pane` or another `splitter`. The tree is recursive: JKI `Graphical Test Runner - Main UI - .vi` has depth 9 and 12 leaf panes; NI icon editor `Icon Editor/Save Graphic.vi` depth 2, 3 leaves; JKI `Create Unit Tests UI.vi` depth 3, 5 leaves; lv-flex `DAQ AO SFP/Main.vi` depth 1, 2 leaves. Only leaf panes have a `zPlaneList`; the splitter's own `partsList` holds the bar. Panes nested inside a control's ddo (cluster, typedef, graph) are not part of this tree.
- **`ratio` is a big-endian float32 in hex** (`3EEE147B` = 0.4650). The first child's size is `ratio` times the splitter's size along the split: `Main.vi` 0.4650 x 800 = 372 (first pane `(0, 0, 400, 372)`, second `(0, 374, 400, 800)`); `Save Graphic.vi` 0.1105 x 525 = 58; `Create Unit Tests UI.vi` 0.2321 x 168 = 39; the Main UI 0.954 x 500 = 477. The 2 px between the panes is the bar.
- **Orientation is in the children's bounds.** Side by side: the two children share top and bottom (`Main.vi`). Stacked: they share left and right (`Save Graphic.vi`). `splitterFlags` bit 0x01 agrees with this in every splitter of the 5 files (set = side by side); the other bits are not decoded. A root splitter's `bounds` equals the panel's `pBounds`; a nested splitter's and a pane's `bounds` are in the parent splitter's space.
- **A pane's `origin` is its scroll offset `(x, y)`: the saved window shows the pane's content shifted by it. The pane's top-left (`pBounds`, the `paneHierarchy` root's `bounds` and a plain pane's own `bounds` share it: 3,764 of 3,764 non-zero plain panels) is the pane's place in the window's frame.** 2,379 of the 5,136 plain panels have a non-zero `origin`, 55 an explicit `(0, 0)`, 2,702 none. Controls (`fPDCO` → `ddo` `bounds`) are stored in the pane's content frame. Free labels, free decorations, groupers and Subpanels are stored in that frame minus the pane's top-left (content = stored + top-left); the top-left of a leaf of a splitter is the root's top-left plus the leaf's offset down the splitter tree (the sum of the `bounds` top-lefts of the splitter children above it). A grouper's children (LabVIEW 8.6 and later) are stored relative to the grouper and follow it; before 8.6 they are stored like the pane's own objects. Measured on the 11 pairs of saves of one VI whose root top-left changed and that hold a free label, decoration or grouper (`.tmp/m1/pairs_out.txt`), 7 fit (the other four are below): JKI Main UI, 24 of 24 controls the same and 8 of 8 other objects moved by minus the change of top-left; VI Tester About.vi 10 of 10 and 5 of 5 (+92); DAQ `MasterAquisitionFile_FP_NoStim.vi` 27 of 28 and 7 of 7 (+22). With the top-left added, the six window-sized backdrops land on the window within 0 to 5 px, free labels inside the window go from 72% to 92%, decorations from 74% to 86%, groupers from 2 of 8 to 8 of 8, and the splitter decorations are 15 of 15 (with the leaf offset). The four pairs that fit neither rule are ones where the controls themselves also moved or were resized between the two saves: LabVIEW-DAQ `IOS/MasterAquisitionFile_IOS.vi` twice (commits 02c5765d: 8 of 22 controls the same, 12 resized, the 5 other objects not moved by minus the change; d670404d: 7 of 37, 7 resized, 5 other objects not moved), lv-flex `DAQ AO SFP/Main.vi` (151847ff: 0 of 14 controls the same, 3 other objects not moved) and measurement-plugin `Create Measurement Service.vi` (97e6046c: 1 of 4, 1 resized, 1 other object not moved). Four objects in three VIs, all in a splitter leaf, do not land inside the leaf's window with it (`.tmp/m1/split_abs.py`): the free label at stored `(-476, -55, -354, 265)` in a 21 x 561 leaf (`71034329/vi-13e2badca9964fe7`, and the same label in `vi-c345f703821f21fa`: it lands at `(51, -55, 173, 265)`, below the leaf), and a grouper at `(-689, 0, -550, 408)` with its Subpanel child in a 152 x 403 leaf (`cb7937a8/vi-8a1614a158aee160`: it lands at `(1, 0, 140, 408)`, 5 px past the leaf's right edge). The pane's `docBounds` is the scroll extent in content space (the objects' union, padded); with `+origin` the window lies inside `docBounds` in 98.3% of the 1,819 non-zero-origin panels that have one (any other sign or order: 34–52%). The window's size is the pane's `bounds` size (`root/savedSize` is never set, `root/bounds` almost always zero, `pBounds` is `(0, 0, 0, 0)` in 4.3% of 7,239 distinct panels). The window's place in content space is `(0, 0) - origin`: a window-sized backdrop confirms it in JKI `Estimate Test Coverage - Main UI - .vi`: pane `(0, 0, 472, 694)`, `origin (-301, 228)`, backdrop `(-230, 299, 246, 997)` against the window `(-2, -2, 474, 696)` shifted by the origin. A panel can be larger than its window: of 5,027 panels with controls, 83.3% have every control inside the window, 4.1% only hidden ones outside, 8.8% controls outside the window but inside `docBounds`, 3.3% outside both (mostly typedef instances bigger than the window, whose `docBounds` is stale), 0.5% no `docBounds`. `SL__rootObject/origin` (4,920 files) is a different field, not decoded.
- **A cluster's own pane: its free labels and decorations are stored in the frame of the cluster's fields (the panel's), with no shift by the pane's top-left.** A cluster control's `stdClust` holds its own `paneHierarchy` (`bounds`, `zPlaneList`); 26,947 such panes are in the cached heaps (unique by content), 26,888 of them with a non-zero top-left. 128 of them hold a free label or decoration; their top-lefts are (23, 4) in 53, (4, 4) in 44, (0, 0) in 28, and (1, 1), (21, 4), (7, 5) once each (`.tmp/r2/topleft_hist.py`). The cluster's fields in that list are stored in the panel's frame (`3d6f5066/vi-92d27de8e41f53f9`: pane `(23, 4, 75, 104)`, label `(-586, 40, -569, 65)` inside the Boolean `(-620, 22, -574, 110)`). Against the union of the pane's controls, with the object's centre inside it, 189 objects: the stored position alone fits 24, the position plus the pane's top-left fits 0, both fit 153 and neither 12 (`.tmp/f8/cluster_contain.py`). In the one pair of saves where such objects moved (measurement-plugin-labview 878d6501, `Data.ctl`, cluster uid 1425), the free decorations and the fields moved together by -5 in y (cosm 1491 `(-1137, 41, -1131, 45)` to `(-1142, 41, -1136, 45)`, stdString 1480 `(-1164, -7, -1139, 93)` to `(-1169, -7, -1144, 93)`): one frame. No pair of saves in the six history repos changes a cluster pane's top-left (`.tmp/r2/`), so no measurement moves the top-left alone; `_fill_cluster` (`parser/fp_structure.py`) reads these objects as stored.
- **z-order: the first entry of a `zPlaneList` is the topmost.** A free decoration that fully contains a control comes after it in the list 416 times and before it 18 times (the outline-only shapes `-33`, `-35`). In `Main.vi` the three backdrops are the last three entries.
- **Object kinds in a list.** `fPDCO` (a control), `label` (free label: 1,581 in 1,145 files), `cosm` (free decoration: 215 in 105 files), `grouper` (18 in 10 files). A free `label` has `bounds`, `objFlags` (bit 0x8 = hidden), `fgColor`, `bgColor` and `textRec/text`; its `textRec/fr` holds `fontRun` entries with `fontid`, `fontofst` (hex character offset; absent on the first run = 0) and `fontcolor`. A free `cosm` has `bounds`, `image/ImageResID` (which shape; not mapped to names yet), `fgColor`, `bgColor`. Colours are `00RRGGBB` literals or `01xxxxxx` system colours.
- **Grouper.** A `grouper` has `bounds` and a `partsList` of the same object kinds; the children's bounds are grouper-local: Line Configuration Dialog.vi page 2 `grouper (8, 153, 97, 506)` holds an `fPDCO` `stdRing` with `bounds (0, 0, 41, 183)`.
- **Tab control.** 156 tab controls in 85 files; 7 are in a pane's object list (the rest are typedef or cluster interiors with empty pages). Pages are `ddo/pageList/SL__arrayElement[class=page]`, each with `bounds` (tab-local: `tabArray/bounds` is `(0, 0, h, w)` in 156 of 156) and its own `zPlaneList`. The names are `ddo/tabControlPageInfoArray/SL__arrayElement/caption` as hex text bytes (`496E70757473` = "Inputs", `537461747573` = "Status", Create Measurement Client.vi); page `i` is caption `i` (155 of 156 tab controls have equal counts and equal copies in `tabArrayTabInfoArray`; USBDrDAQExampleStreaming.vi records neither list). The list order is the left-to-right tab order (Line Configuration Dialog.vi: Digital, Voltage, Current, RTD, Strain, Thermocouple, PWM).
- **The shown page** has three sources, which agree wherever more than one exists: the fPDCO's `DefaultData` (4 bytes big-endian index; only IconEditorSettings.vi, = 2 with captions Templates, VI, Text Tool), the ddo's `tabControlPageSelValue` (2 files, both `00`), and the text of the `label` in `ddo/partsList/SL__arrayElement[class=tabArray]/partsList` equal to one caption (index 0 in 153 files, index 2 in Line Configuration Dialog.vi "Current" and IconEditorSettings.vi "Text Tool"). In Line Configuration Dialog.vi the label is the only stored text, and the label part's own `bounds` confirm it: it sits at the shown tab's position (left 0 in the 154 first-tab controls; 114 and 104 in the two third-tab ones, the tab offsets summed from `TabInfoItem/textWidth`). `tabArray/frontRow` is the tab row's rectangle, not the selection. LabVIEW 8.5 `USBDrDAQExampleStreaming.vi`: its stored value is page 0 twice over, `tabControlPageSelValue` 00 and the control's default data (the fPDCO's `tdOffset` 0083 holds `00000000`, read as any 8.x control's default), while its tab label (text record 06, "RGB LED") is the last page's name and sits at the right end of the tab row: the last of its seven pages holds the LED controls (`LED Colour`, `Enable`, `LED Apply`; page 0 holds `Mic Wav`, `Temp`, `Mic Level`, `Light`) (`.tmp/tab85b.py`, `.tmp/verify_r1.py`). So the label keeps the page that was in front when the VI was saved, and the value the VI holds is page 0; `_selected_page` (`parser/fp_structure.py`) takes the stored value from the fPDCO's `DefaultData` or `tabControlPageSelValue`, and the label only when neither exists. It does not read the `tdOffset` fill: in the two cached tab controls saved before 10.0 (8.5, 9.0) one of the two fields exists and equals the fill, and the eight saved by 10.0 or later with neither field have no fill and a label naming page 0 (`.tmp/tab_sources.py`).
- **Subpanel.** A `stdSubPanel` (15 cached copies, in two corpus VIs: JKI VI Tester `EXE Test.vi` and actor-framework `Add Attributes to Message.vi`) is an object of a `grouper`'s `partsList` with `bounds` and its own `partsList`; it has no `fPDCO` and no terminal (the block diagram's Invoke Node "Insert VI" points at it by its uid). Its parts, bounds relative to the Subpanel's own top-left: `label` partID 16 (text "Sub Panel", image -9; in one copy it sits above the box, bounds `(-19, 0, -2, 55)`), `cosm` partID 28 (image -239, `fgColor` = `bgColor` = the content area's color, `00B3B3B3` or `00B0B0B0`), `cosm` partIDs 38 and 39 (image -9, zero-width edges), `cosm` partID 9 (the frame; image -412 in 10 copies, -33 in 5) and an `annex` partID 66. `EXE Test.vi` `(0, 0, 617, 936)` holds the frame `(17, 0, 617, 936)` and the content area `(20, 3, 614, 933)`. -412 is the Modern frame of `controls/style.py`; -33 is in no table.
- **A container's children are stored container-local from LabVIEW 8.6, panel-absolute in LabVIEW 8.5.** Tab page controls and grouper children are local to their container in every 9.0+ file (7 tab controls, 233 groupers) and in the parent pane's space in the two 8.5 files that have containers (`USBDrDAQExampleStreaming.vi`'s tab control, six groupers in another VI); no flag marks it, so the rule is the VI's saved version. In 8.6.0 groups that have a non-zero size the children's extent, read as relative, equals the group's size, e.g. group `(8, 13, 519, 377)` with children spanning `(0, 0)` to `(511, 364)`; `(-17, 36, 314, 432)` with one child `(0, 0, 331, 396)`; `(50, 144, 310, 480)` with children reaching `(260, 336)`. A tab page's own `bounds` are the extent of its objects in the tab control's frame, which decides the reading for tab controls: the extent as stored equals the page's `bounds` (within 1 px) in 97 of 99 pages saved by 9.0 or later and in 3 of 3 saved by 8.6.0, and the extent minus the tab control's top-left does in 7 of 7 saved by 8.5. The 8.6.0 `主VI.vi` (`vi-ef439a3af85287a9`) tells the two apart: tab control `(32, 24, 725, 896)`, page `(191, 155, 346, 437)`, objects spanning exactly `(191, 155)` to `(346, 437)`. Thin evidence: no 8.0 / 8.2 file in the corpus has a container. An 8.5 tab control records no page captions; the tab label's `textRec` is text record 06 ("RGB LED", the shown page's name), and its ring's `numLabel` and `multiLabel` are text records 03 and 04 that hold no text (72-byte header only).
- **A tab control's own parts give its page frame and tab row.** Part 28 (`multiCosm`) is the frame of the shown page and part 8018 (`tabArray`) holds the tab row as its sub-part 93 (`cosm`); both are in the control's own space and the row can lie outside the control's `bounds`. Create Measurement Client.vi: frame `(25, 0, 421, 518)`, row `(0, 0, 29, 107)` (the row is 4 px taller than the frame's top edge, the shown tab reaching across it); Line Configuration Dialog.vi (7 tabs): frame `(0, 0, 271, 590)` equal to the control's `bounds` size, row `(-25, 0, 4, 415)` above it; JKI Estimate Test Coverage - Main UI - .vi: frame `(23, 0, 366, 642)`, row `(0, 0, 24, 199)`. The shown tab is the sub-part 90 / label 92 at `(0, 0, 29, 57)`, `(-25, 114, 4, 178)` and `(0, 0, 24, 58)` in the three. Evidence is these three controls; an 8.5 tab and a typedef's tab have no row part. A page's own `bounds` is the client area inside the frame, not the frame (Create Measurement Client.vi page 0 `(52, 26, 397, 400)` inside frame `(25, 0, 421, 518)`).
- **A control's look is carried by the picture ids and colors of its own parts** (counts are over the 5,141 unique front-panel heaps). A control is a `ddo` whose `partsList` entries each have `partID`, `class` (`cosm`, `bigMultiCosm`, `multiCosm`, `numLabel`, `label`, `multiLabel`), `bounds` (control-local), `objFlags`, `fgColor`/`bgColor` and a picture id, stored three ways: `image/ImageResID` (`cosm`, `label`, `numLabel`), one `table/SL__arrayElement[@class="Image"]/ImageResID` per state (`multiCosm`), or one `table/SL__arrayElement[@class="SubCosm"]` per state with its own `Bounds`, `FGColor`, `BGColor` and `Image/ImageResID` (`bigMultiCosm`). A negative id is a built-in shape, a small positive id (2 to 134) a picture embedded in the VI. A `multiLabel`'s `buf` holds its texts (`(1)"STOP"`: one text for every state; a Boolean's button text) and its `textRec/fr/SL__arrayElement/fontcolor` the text color (`00FF0000` red; a `01…` value is a system color). Measured against screenshots of Create Measurement Client.vi (System), Measurement UI.vi (Modern), Run Service.vi (Modern button) and Turner_PCO_CamExample.vi (Silver).
- **Frame ids decide the look.** Part 9 of a `stdNum`: `-412` Modern (27,041 controls in 4,017 files), `-301` System (309 in 122), `-766` Silver (106 in 25), `-9` another look not measured (1,585 in 520). `stdString`: Modern is part 9 `-412` with part 11 `-239` (9,742); System is part 11 `-302` (724); Silver is part 9 `-766`. `stdPath`: Modern part 9 `-412` (1,023), Silver `-766`, System part 9 `-302` (183). `stdRing`: part 9 `-412` with spinner arrows (parts 2 and 3) is the Modern ring; a part 28 of `-466` (1,966) or `-277` (197) is a drop-down. A `listbox` with part 9 `-786` or `-300` is the System listbox (3 + 1 and 69 controls); its frame `fgColor` `00A8ABAE` is the border color, and its column headers, column widths, `listboxFlags`, the `grid` part's `numFrozenRows` / `labelPosRow` and the header fill are in the `ddo` (`columnHeaders`, `attributeList`).
- **Part ids of the other controls (scan of the distinct panels in the cache).** Part 21 is on `stdBool` only (4,873 controls: `bigMultiCosm` 4,689, `multiCosm` 184), always shown: the body. Part 22 is on `stdBool` only (744, every one a `multiLabel` with text; 483 shown, 261 hidden): the Boolean's text. Part 17 (class `scale`) is on `stdSlide` (67) and `stdKnob` (66), with sub-parts 40 and 45 (`cosm`) and 27 (`label`); in all 67 slides part 40 is 5 px long and part 45 3 px, so 40 is the major and 45 the minor tick; a knob also has a hidden `bigMultiCosm` sub-part 69. Part 23 is on `stdSlide` (82), `stdKnob` (66) and `scrollbar` (12), never hidden (0 of 160), its position along the axis varies (31 distinct offsets in 82 slides, 27 in 66 knobs) and it carries `fgColor`/`bgColor`: the moving part, the slider. Part 8001 is on `stdSlide` (82, 48 hidden), `stdKnob` (66, none hidden), `stdGraph` (9, 6 hidden) and `tableControl` (6, all hidden) with a numeric label, frame, label, arrows 2 and 3 and a bevel: the digital display; a `tabControl` holds a hidden copy (161, all hidden, a `stdRing`). On a `stdNum` part 2 is above part 3 in all 16,328 controls that have both: the increment and the decrement button (NI: "Right-click a numeric control and select Visible Items»Increment/Decrement from the shortcut menu to display or hide the increment and decrement buttons", `https://docs-be.ni.com/api/bundle/labview/page/using-the-increment-and-decrement-buttons.html`). The names are in `data/fp_part_names.json`.
- **A Boolean's kind is its body part 21's ids.** `-407` slide switch (2,958 controls, 50 x 21), `-404` round LED (1,199, 17 x 17, bezel part 87 `-411`), `-535` / `-536` modern push button (203), `-272` to `-275` and `-684` System push button (203), `-296` to `-299`, `-685`, `-686` System check box (520, 13 x 13), `-292` to `-295`, `-687`, `-688` radio button (426: body ids `(-292, -293)` sit inside a `radioClust`, a Radio Buttons control, in 304 Booleans of the first 3,000 panels, and on 124 outside one; a 15 x 15 body with ids `(-270, -271)` and no label part is on 740 Booleans in panes and is not named by anything the corpus shows, so it is left unmapped), `-441` square LED (41, 84 x 48). A `bigMultiCosm` body's states are off then on (`001E4B00` and `0064FF00` for the LEDs); the slide switch's thumb is part 86. Whether a System push button is the default button is not stored: the two screenshots show the blue border on buttons whose ddo `objFlags` differ (`393216` and `393856`), so it is the window's focus.
- **A control's own `ddo` `objFlags` bit 0 (0x1) is set for an indicator** (`double in` 393218, `double out` 393219; `string in` none, `string out` 1). The readout part's `bgColor` follows it: `00FAFAFA` for a Modern control (16,556 numerics, 6,751 strings, 1,298 rings), `00D2D2D2` for an indicator (7,598, 6,207, 519), with no exception. A part's `objFlags` bit 0x8 is hidden: all 8,266 Modern indicator numerics have both arrow parts (2 and 3) hidden, 17,672 controls have them shown and 1,103 hid them. A cluster field that is hidden also carries bit 0x8 on its own `objFlags` (every field of Framework Templates.ctl's `Path & Icon` cells); the fields of Turner_PCO_CamExample.vi's "Sampling Rates" cluster carry no hidden bit (see the open question under the cluster frame rule below).
- **The panel's color is the `fgColor` of the pane's `partID` 28 `cosm` whose picture is `-704`** (`paneHierarchy/partsList`): `969696` in 9,060 panes, `B3B3B3` 8,087, `E2E2E2` 2,724, `01000000` 850, `FFFFFF` 469, `A6A6A6` 241, `01000016` 224, `006698` 17 (Turner_PCO_CamExample.vi). A `01…` value is a system color (the System dialogs are `F0F0F0` on screen) and is not read. The alignment grid in the screenshots is the editor's, not stored.
- **A cluster's fields are placed by `pane-local = stored + origin + FT + P`.** A field's stored `bounds` are not in the pane's frame. `origin` is the offset `(x, y)` of the cluster pane's contents, `P` the pane's `bounds` top-left (relative to the cluster's own raw top-left), and `FT` the cluster's frame top-left: its own stored top-left plus the frame its bounds are expressed in. That frame is `(0, 0)` for a cluster directly on the panel and the container's position for one on a tab page or in a group (below); a typedef cluster adds the `typeDef` wrapper's top-left (its inner `stdClust` bounds are local to the wrapper); an array element adds the array's top-left (and its own `typeDef` wrapper's); a refnum's payload adds the refnum's; and a cluster inside another cluster's pane has the parent's `FT + P`, with no parent offset in it (the parent's `origin` moves where the child is shown, never the frame its fields are stored in). Measured by `.tmp/nest4.py` over the 14,947 clusters in the corpus's unique front-panel heaps: the first field lands within 0 to 6 px of the pane's top-left in 13,923; in the other 1,024 the fields have a larger inset (558) or lie partly outside the pane (466); in none is every field outside the pane. By kind (lands / other): cluster in the panel 7,025 / 296, typedef cluster 1,904 / 226, nested in clusters and typedefs only 2,410 / 344, array element in the panel 546 / 30, refnum payload 102 / 110, deeper chains through arrays or refnums 1,936 / 18. Of the 1,024, one (`Map.ctl`'s Cluster: fields 100 px wide in a 92 px pane, stored outside its own `docBounds`) has fields crossing the pane's edge. Every field is drawn where the rule puts it, at scale 1, with no clip, even where that is outside the saved cluster box. The frame of a cluster on a tab page or in a group is the container's position in the pane's content frame (a group's includes the pane's top-left) (`parser/fp_frames.py`); all 66 such clusters in the samples (21 tab page, 45 group) then land at the pane's top-left area; no sample has one saved before 8.6. **Open question:** PCO's `Sampling Rates` cluster is saved 90 px tall and its pane 41 px tall, over four 45 px fields (stored tops 668, 715, 763, 811, `origin (-142, -133)`); by the rule their tops sit at -57, -10, 38 and 86 px from the cluster's top (each 45 px tall, so `Pupil Cam Fs` is fully above the 90 px box, `Whisk Cam Fs` straddles its top, `CBV Cam Fs` lies inside it and `Web Cam Fs` straddles its bottom edge to 131 px). None carries the hidden bit `0x8`. The three that fall outside the box carry `0x1000` on the field's own `objFlags` (`0x40061002`) and the one inside does not (`0x40060002`); `0x1000` is also on 13,035 fields lying fully inside their cluster, so it is not read as hidden. Nothing in the file explains it, and the field is drawn where the rule puts it. A block-diagram constant, whose stored frame is not its own bounds (its `origin` is non-trivial in 1,469 of 1,507 and the rule lands 44), so those fields are fitted by their collective extent, which equals the pane's inner area.
- **A text's font is its first font run's `fontid`, an index (from 0; absent = 0) into `vi.xml` `FTAB/Section/Font`.** A `textRec/fr/SL__arrayElement[class=fontRun]` has `fontid`, `fontofst` (hex, absent = 0) and `fontcolor` (`00RRGGBB` literal, `01......` a system color). Over the first 3,000 unique heaps: 90,735 texts have no run, 36,740 one run, 218 two or more (all but one with different fonts; drawn in the first run's font). Each `Font` row has `Prop2`, `Prop3`, `Prop4`, `Prop6`, `Prop7`, `Prop8` and `Name` (`parser/fp_fonts.py`; pylabview names them only by number, `FTAB` in `LVblock.py`).
  - **`Prop2` is the size, the height of a line of the text in pixels (a label is `Prop2 + 2` px tall, below), `32768` the default size. `Prop4` is `1000` for bold, `0` or `32768` otherwise** (538 unique tables: `0` 1,838 rows, `32768` 1,526, `1000` 382). A bold row's `Prop7` is larger than the same font's non-bold row in 118 of 123 pairs; PCO's title (`fontid 5`, row 5 `Prop2 24`, `Prop4 1000`) is large, bold and white (`fontcolor 00FFFFFF`) in `PCO_FrontPanel.PNG`. `Prop3` (`1024`, `33792` = `1024 | 0x8000`, `1028`, `1026`) is not decoded.
  - **`Name` is a font name, or a digit: the predefined font the row refers to (0 Application, 1 System, 2 Dialog).** The first three rows are those three fonts. Their stored size and weight do not say how they look: in PCO rows 1 and 2 are identical (`Segoe UI`, 15, `Prop4 0`) yet `fontid 1` labels ("Exposure Time [s]") are plain and small and `fontid 2` labels ("Temporary Path for Streamed Data", "Filename", "Time (min)", "Sampling Rates", "CBV Cam Fs") are bold and larger in the screenshot. NI forum posts say the three are a lookup for fonts, not specific fonts (https://forums.ni.com/t5/LabVIEW/Resolve-Font-Name/td-p/3310282), and an older one (LabVIEW 8.2 era) that on Windows the Dialog font is a bold version of the Application font, so a predefined font 2 is bold. One panel (5 labels) shows it.
  - **The index is 0-based.** Of labels with one run and an explicit-size row, the label's height is `Prop2 + 2` in 30,254 (76%) with the index as stored and 29,953 (74%) shifted by one; PCO's title only fits the 0-based row.
  - **Not settled: how large a size draws.** Plain size-15 texts measure about 11 px in the screenshots (15 x 0.75), but PCO's size-24 title is about 30 px (its 18 characters span 297 px), and the Dialog-font headings are about 1.2 times the plain ones. The render scales `Prop2 / 15` from the 11.25 px default, so large fonts draw smaller than the screenshot. Italic and underline are not read. Numeric and string values use their run's font; ring, enum, time stamp, list box and tab texts keep their measured font.

## A front panel's tabbing order is the order of the heap root's `ddoList`

The panel's `Controls[]` is "Array of references to the controls and indicators on the front panel. The array contains the references in tabbing order" (NI, `properties-and-methods/vi-server/generic/gobject/panel/controls.html`), and a Ctrl Val method picks "the first object whose label matches" in the same order (`vi/setctrlvalvariant.html`). A deduction from the front-panel heaps (`*_FPHb.xml`), measured on 2026-11-12 over the corpus (`.tmp/taborder/summary.txt`):

- **The panel's `root/ddoList` lists exactly the controls and indicators, once each, in an order editors rewrite.** `zPlaneList` is the drawing order and also holds labels and decorations, so it is not the tabbing order. A panel's `ddoList` does not follow the connector pane or the controls-then-indicators order: JKI/OpenG VIs list an indicator before a control (`Get Data Name__ogtk.vi`: `error in`, `error out`, `Data`, `Data Name`, `Data dup`).
- **A cluster's own `ddoList` equals the field order of its type in 2,484 of 2,511 clusters,** and 1,903 of 13,376 clusters have a `ddoList` out of uid order that still equals the field order: the order the editor rewrites is the `ddoList` order, which for a cluster is the order of the fields in its data (the maintainer: "clusters have a tabbing order that sets field order in the data struct"). No other order field exists: a scan of the heap's element names and pylabview's `LVheap.py` names finds none.
- **Therefore the panel's `ddoList` is its tabbing order.** The parser keeps it as `ParsedFrontPanel.dco_order`; each front-panel terminal carries its place as `FPTerminal.tab_index`, from which the generated `Panel` is given `order=[...]` (`codegen/panel_description.py`).

## Format Into String with no format string

With the `format string` input unwired, LabVIEW builds the format from each wired value input's own type, one conversion per input, and writes a single space between the values. `codegen/nodes/printf.py` (`_default_format`) reads it this way:

- **Sources.** NI Format Into String: "Defaults match the data type of the input arguments" (docs-be.ni.com/api/bundle/labview-api-ref/page/functions/format-into-string.html); with `%s` a Boolean outputs TRUE or FALSE; "For complex numeric data types, this function converts only the real component." NI Format Specifier Syntax: `%d` "Signed decimal integer", `%f` "Floating-point number with fractional format", with no precision "LabVIEW uses a precision of six digits", `s` interprets Booleans as False and True (docs-be.ni.com/api/bundle/labview/page/format-specifier-syntax.html). The space: NI forum "Feature or Bug: Format Into String Adds Spaces" (2011, forums.ni.com/t5/LabVIEW/Feature-or-Bug-Format-Into-String-Adds-Spaces/m-p/1572944), NI's reply: "I looked into this and it is in fact expected behavior".
- **The code per type** is lvkit's reading of those pages (no NI page lists it), approved by the maintainer 2026-11-13: string, path, enum (its item label) and Boolean `%s`; integer (any width, signed or unsigned, and a ring) `%d`; floating point and complex (its real part) `%f`, six digits (`1.234` is `1.234000`). The values are joined with one space (`"x 3 0.500000 TRUE"`). A timestamp is written as absolute time with NI's own `%T` example, `%<%.3X %x>T` (Format Specifier Syntax: "Formatting a time stamp as anything other than time returns an error"; the example gives "12:00:00.000 AM 01/01/2001"; docs-be.ni.com/api/bundle/labview/page/format-codes-time-format.html: `%X` "Locale-specific time", `%x` "Locale-specific date"); lvkit's format rules do not implement `%T` yet, so it is a gap naming that specifier. Any other type stays a gap naming its kind.

## Value (Signaling) on an indicator fires its Value Change event

Source: the maintainer, 2026-11-13 ("If it says signaling it signals"), and NI's "Value (Signaling)" page: the property writes the value and generates an event "as if the user had interactively changed the value of the object".

An Event Structure can have a Value Change case for an indicator, and writing the indicator's Value (Signaling) fires it exactly as for a control: the event carries the new value and the indicator's value before the write. Value (Signaling) is write only.

## A control's starting Visible and Disabled state is in its ddo objFlags

A front-panel control's own `ddo` `<objFlags>` (the same field whose bit 0 marks an indicator) records how the control starts, read from the extracted `*_FPHb.xml` of the sample corpus. Absent `<objFlags>` is 0 (visible and enabled).

- **Bit 3 (0x8) = hidden (Visible False at start).** The part objects of a control use the same bit for "hidden" (`parser/layout.py`, a label part). Evidence: in OpenG `Dictionary Example.vi` the three controls `Add`, `New Username` and `Cancel` have it (ddo objFlags 0x60008, 0x2000c, 0x60008) and no other of the 14 controls does; the VI's own instructions say they appear after "Add New User" is clicked, and one Event Structure frame writes True to a Property Node on each of the three. Controls the corpus diagrams only read Visible of (`Increment?` in `Count Actors.vi`, 0x0; `Operation` in `Load and Execute Tests Process.vi`, 0x40000) have no 0x8.
- **Bit 9 (0x200) = disabled, bits 9 and 7 (0x200 and 0x80) together = disabled and greyed out.** Evidence: `Apply` and `Revert` of `Dictionary Example.vi` have 0x60280, and the diagram writes DisabledEnum 0 (Enabled) to them when a field is edited and 2 (Disabled and Grayed Out) after Apply/Revert. Over 13,262 distinct extracted VIs no control has 0x80 without 0x200 (79 have both, 53 have 0x200 alone: status string indicators such as JKI's `Last Run:` (0x20201) and the `OK Button` of ActorFramework `Reference Method Dialog.vi` (0x60200), whose diagram writes 2 and 0).
- **0x200 alone = Disabled (1).** Settled 2026-11-16 by three corpus facts and the public value list. (a) The greyed bit never occurs without the disabled bit (0 of the controls with a state bit; 74 have both), so DisabledEnum's three values are the three nested flag combinations: none = Enabled 0, 0x200 = Disabled 1, 0x200 + 0x80 = Disabled and Grayed Out 2. (b) The two states split by kind of control: of 74 controls with both bits, all but a few are interactive controls (buttons, numerics, rings: `Stop Record`, `Trigger`, `Quit`, `Apply`), the ones an author greys out while an action is unavailable; of the 46 with 0x200 alone, 45 are indicators (bit 0 set): JKI's status strings `txtRuns:`, `txtPassed`, `Status`, `Version`, the `Error` cluster of 30 ActorFramework VIs, a progress slider, an icon picture, left readable (disabled so the user cannot select or edit them, not dimmed). (c) The one interactive control with 0x200 alone, `OK Button` of `Reference Method Dialog.vi`, has a diagram that writes only 2 and 0 to it, and its sibling `Path` starts 0x280. NI forum answers give the same value list (Enabled 0, Disabled 1, Disabled and Grayed Out 2: forums.ni.com "Disabled value in Labview 2009 possible error in documentation" and labviewwiki.org `Control_class/Disabled_property`). `parser/flags.starting_enable_state` records 1; the greyed bit without the disabled bit (never seen) stays None, a gap.
- Not decoded: Key Focus (no corpus diagram reads it), the numeric data range (Minimum / Maximum: no corpus diagram reads it, so the read gap it would close does not occur).

`parser/flags.py` decodes the bits; `ParsedFPControl.starts_hidden` / `starting_enable_state` carry them, `FPTerminal.starts_hidden` / `enable_state` the graph.

## A Boolean's mechanical action is in its ddo objFlags: bit 16 until released, bit 17 latch, bit 18 released

A `stdBool` heap object's own `<objFlags>` (the field above) carries three more bits (counted 2026-11-18 over every `*_FPHb.xml` of the project cache, controls only, bit 0 clear: a regex over each `<ddo class="stdBool" ...><objFlags>` and the label text that follows it, no parse). `(objFlags >> 16) & 7` takes five values, never 3, 5 or 7: 0 (6,939 controls), 1 (44), 2 (385), 4 (775), 6 (2,102).

- **Which bit is which (decoded, three independent flags).** Bit 17 (2, 6) is latch: the controls with it are the one-shot buttons `stop` (495 at 6), `Cancel`, `OK Button`, `Help`, `Quit Program`, `Run`, `Apply Settings`, `Software Trigger`, which a loop must see once; the controls without it (4 and 0) are the persistent toggles (`Do not show this dialog again.`, `Ignore reuse libraries`, `Demo Version`, `Use Reference Method`, and 4,465 plain `Boolean`s at 0). Bit 18 (4, 6) is "released" against "pressed": the check boxes are at 4 alone, the `stop`, `Cancel` and `OK Button` buttons at 6 (latch and released). Bit 16 (1) is the rare third trigger, "until released" (44 controls); its latch form, 3 (bits 16 and 17), and the impossible 5 and 7 (released together with until released) never occur, which is what independent flags that exclude each other give. So the six NI values (below) are `3 * latch + {0: pressed, 1: released, 2: until released}`.
- **NI's value list.** Boolean `MechAction` (`properties-and-methods/vi-server/generic/gobject/control/boolean/mechanicalaction.html`): "Mechanical action (0-5) as shown in the shortcut menu from top left to bottom right.", "Settable when the VI is running: No", "Available in Run-Time Engine: No". The corpus VI measurement-plugin `Is Latched Boolean.vi` reads the property (code 104019976, class `Bool`) inside a Diagram Disable structure whose `RUN_TIME_ENGINE==True` frame returns FALSE, compares it `> 2` and carries the comment "greater than / 2 is latched": with the menu's two rows of three (Switch When Pressed, Switch When Released, Switch Until Released, then the three Latch ones), 3, 4 and 5 are latch, as bit 17 says. LabVIEW help ("mechanical action" options): Latch When Released "changes the control value only after you release the mouse button within the graphical boundary of the control", Switch Until Released "changes the control value when you click it and retains the new value until you release the mouse button".
- **Not proved.** Which of bit 16 and bit 18 is "until released" and which "released" rests on the counts above (the persistent check boxes and the latched stop / OK / Cancel buttons are at bit 18; bit 16 is the rare control), and on the Latch When Released default of the Stop, OK and Cancel buttons, which NI forum posts disagree about, so the two flags' meaning is the corpus-consistent decode, not a quoted rule. Flags with 16 and 18 together give None (a read stays a gap).

`parser/flags.mechanical_action` decodes it; `ParsedFPControl.mechanical_action` and `FPTerminal.mechanical_action` carry it for a Boolean control. An array of Booleans keeps it on its element: the nested `<ddo class="stdBool">` inside the `indArr` heap object has its own `<objFlags>` (`ParsedFPControl.element_mechanical_action`).

## A Combo Box's saved drop-down strings are its `comboBoxValues`; every corpus Combo Box stores none

A `stdComboBox` heap object (`ddo class="stdComboBox"`) holds `<comboBoxIndex>` (the selected item, 0 in the corpus) and `<comboBoxValues elements="N">`, the array of its saved strings (pylabview `OBJ_FIELD_TAGS.OF__comboBoxIndex` 505 and `OF__comboBoxValues` 506). Evidence, read from the extracted `*_FPHb.xml` of the cache (`grep -rh '<comboBoxValues' --include=*_FPHb.xml ~/.lvkit/cache`): all 2,067 occurrences (counted 2026-11-18) are `elements="0"` (0 are not), so a Combo Box in the corpus starts with an empty `Strings[]`. The Combo Box's `multiLabel` (the item list of an enum or ring, `parser/vi._enum_labels_of`) is absent. No corpus VI has a Combo Box saved with an item, so the form of an item inside a non-empty `comboBoxValues` is not decoded (it cannot be read from any extracted file); `parser/fp_parts.combo_box_saved_item_count` reads the count and the parser warns (the VI's problem list) when it is not 0 and records it as `FPTerminal.undecoded_strings` (a count, not an empty list): a bound read of `Strings[]` is a gap, and a read through a reference before any write raises `NotImplementedError` naming the control and the count; a write works and a later read returns it. NI's page for the property (`properties-and-methods/vi-server/generic/gobject/control/string/combobox/strings.html`): "Array of the strings from which you can select in the combo box control", Read/Write, "Settable when the VI is running: Yes".

## A node's `<term>` is hidden when its `objFlags` carry bit 0x800000 (Visible Items)

The bit is set on a node's `<term>` element (`termList/SL__arrayElement[@class='term']/objFlags`), not on its `dco`. `parser/flags.py` `is_hidden_terminal` reads it for every node's terminal (`ParsedTerminalInfo.hidden`, `Terminal.hidden`) and for a loop's border terminals (`parser/nodes/loop.py`, the inner `sRN` term whose `dco` uid is the border DCO's: `LoopNode.hidden_border_terminals`). Evidence, read from the extracted `*_BDHb.xml` of the cache (2,500 of the 56,092 block diagrams, taken at an even stride through the sorted paths, so a VI extracted into several cache folders counts each time; a second 2,500 at another offset gives the same classes). Terminals of each owning node class, bit set / bit clear:

| owner `class` | set | clear |
|---|---|---|
| `propNode` | 480 | 3868 |
| `extFunc` | 632 | 4928 |
| `eventDataNode` | 298 | 964 |
| `sRN` (a structure's inner terminals, loop borders among them) | 112 | 54605 |
| `eventStruct` | 52 | 229 |
| `prim` | 43 | 23208 |
| `iUse` (a subVI call) | 36 | 60244 |
| `invokeNode` | 24 | 2692 |
| `callByRefNode` | 14 | 558 |

Every other node class in the sample (`aBuild`, `aIndx`, `cpdArith`, `dynIUse`, `forLoop`, `whileLoop`, `mux`, `nMux`, `polyIUse`, `select`, `sequenceFrame`, `printf`, `scanf`, ...) has the bit clear on all of its terminals. **A set bit is never on a wired terminal**: across the nine classes the 1,691 terminals with the bit set sit on no `<signal>`'s `termList` (each signal's term uids read; the same check finds 130 of 191 terminals wired in one of the VIs above), so the bit means one thing on every node kind, a terminal that is not drawn and cannot be wired. Examples (cache-relative `vi_BDHb.xml`, node uid / terminal uid / `objFlags`): `callByRefNode` `projects/lvkit-c3a6b136/extract/bf5f8077/vi-dac5fe5995fe3f31` 574 / 598 / 8388608; `eventDataNode` `projects/lvkit-c3a6b136/extract/3d6f5066/vi-50a531018d6ea272` 850 / 852 / 8392768 (the event cluster); `eventStruct` `projects/lvkit-c3a6b136/extract/3d6f5066/vi-c8152e1eb6d7972e` 824 / 843 / 8388672; `extFunc` `adhoc/extract/3d6f5066/vi-9064f958bb19d75f` 2200 / 2211 / 8392704; `iUse` `adhoc/extract/bf5f8077/vi-b96b23242521a495` 276 / 291 / 8392704; `invokeNode` `projects/lvkit-c3a6b136/extract/71034329/vi-0c5061b42f8eb83e` 17125 / 18713 / 8392704; `prim` `projects/JKI-EasyXML-2409842e/extract/3d6f5066/vi-0a2d858976d47c99` 234 / 1488 / 8388608; `propNode` `projects/lvkit-c3a6b136/extract/3d6f5066/vi-c8152e1eb6d7972e` 1155 / 1180 / 8388608; `sRN` `adhoc/extract/3d6f5066/vi-255c954d23e4ec47` 652 / 654 / 8520000. The other bits of the same word are not decoded.

## A type definition instance's `partsList` holds its label, its annex and the wrapped control, which is the child with a `<typeDesc>`

A control that is a type definition instance is a `typeDef` element (`ddo` or `SL__arrayElement`). Its `partsList` holds one or two `label` parts, one `annex` part and the type definition's own control; of those children only the control has a `<typeDesc>` (`parser/fp_heap_type._wrapped_control`; `typedef_instance_of` is its inverse). Over 2,500 cached front-panel files, 3,889 typedefs have a `partsList` and every one has exactly one child with a `typeDesc`. The wrapped controls by class: `stdClust` 2798, `stdRing` 457, `stdNum` 366, `stdRefNum` 93, `stdColorNum` 90, `stdBool` 50, `stdComboBox` 16, `indArr` 11, `radioClust` 4, `Class0186` 3, `stdTag` 1. Shapes: Boolean `[label, label, annex, stdBool]` (`projects/lvkit-c3a6b136/extract/671ffc3f/vi-002bdd05caaff4ee` uid 794); Combo Box `[label, label, annex, stdComboBox]` (`.../606cf3ca/vi-c913d123355ef377` uid 1756); cluster `[label, stdClust, annex]` (`adhoc/extract/3d6f5066/vi-0772978a19459a51` uid 164); reference `[label, stdRefNum, annex]` (`.../3d6f5066/vi-192db4d04eaa8b39` uid 1207). The earlier rule (the first descendant whose class is one the type reconstructor models) agreed on 3,865 and was wrong or empty on 28: Combo Box (16, no control), `stdTag` (1, no control), `radioClust` (4, a typedef nested inside it) and `Class0186` (3, the Map control, whose own `partsList` holds an `indArr` part).

The Map and Set controls are the saved classes `Class0186` (Map) and `Class0185` (Set); pylabview names neither (`Class%04X`). NI documents both under Control (`gobject/control/map.html`, `set.html`). Over the 26 distinct cached front-panel files holding either class, every `Class0186` control has a Map type (26 of 26) and every `Class0185` control a Set type (7 of 7). Each has the parts `label` (16), `label` (8028, the "Size: 0" caption), `indArr` (8025), `cosm` (9) and `annex` (66). The inner `indArr` part has a `ddo` child (the key/value row), `arrayIndices` and `arraySelectionStart/End`, so the row display is read through the array code on that part (`parser/vi._row_display`); the control's own value is a dict (Map) or a set (Set), never an array.

## An Event Structure's source control can be inside a type definition instance

`EventSpec.ddoUID` names a control by its heap uid. For a control that is a type definition instance the front-panel heap records a `typeDef` element whose `partsList` holds the instance's label (`partID` 16) and the type definition's own control. The event names that INNER control, an element with a `class` but not the tag `ddo`, so a lookup of `.//ddo[@uid]` misses it, and the inner control's own label is the type definition's (absent on `Refresh`'s Boolean). The instance's label is on the `typeDef` element (`parser/fp_heap_type.typedef_instance_of`). Over the 838 cached block diagrams with an `EventSpec` (a VI extracted into several cache folders counts each time), 239 `EventSpec` controls are a direct child of a `typeDef`'s `partsList`: 119 Booleans, 64 clusters, 32 colour numerics, 16 radio-button clusters and 8 Combo Boxes. Example: `Font`, a Combo Box labelled `Small Fonts` inside it, in `lv_icon.vi`. Three source VIs: `ni-labview-icon-editor/resource/plugins/lv_icon.vi`, `measurement-plugin-labview/Source/Generator/Create Measurement Client.vi` (frame `[3]`, the `Refresh` instance: `[3] Value Change` before the instance's label was read, `[3] "Refresh": Value Change` after), `DCAF-DAQModule/source/editor node/Main Editor UI.vi` (frames `[5]`, `[6]`, `[8]`, `[9]`: `"Add Button"`, `"Import"`, `"Remove Button"`, `"settings"`).

## A control's settable properties start from fields of its ddo (Tip Strip, Doc Max, scale range, Index Values, listbox items and active cell)

`parser/fp_starting_properties.py` reads each field into `ParsedFPControl.starting_properties` (by the property's member name in `control_properties.json`), and the generated panel starts the control in it. Doubles are 16 hex digits, big-endian IEEE 754 (`4069000000000000` = 200.0, `C024000000000000` = -10.0); an absent numeric field reads as 0. Evidence from the cached `*_FPHb.xml` of the corpus (capped scans: 600 projects and class folders for the tag statistics, 88 slide files, 60 scrollbar files, 300 listbox and 150 tree files):

- **Tip Strip** (`TipStrip`): the control's `<description class="cLStrObj">` holds `<strings elements="N">`. Element 0 is the Description (`ParsedFPControl.description`, `FPTerminal.description`), element 1 the Tip; in 2,500 files, 13,153 of the 13,575 control elements with a `description` block (cluster fields too, mostly the error cluster's own text) have a non-empty Description, 110 have an empty one with a Tip; one string (4,076 of 4,104 in 600 files) is a description with no tip, so the Tip is "". Two strings in 28 files, e.g. `stdBool` uid 10489 in `lvkit-238-7f736ff2/extract/71034329/vi-c345f703821f21fa/vi_FPHb.xml`: `[NULL]` then `"Save test report"` (also "Collapse test tree"); the same pattern in every two-string case. `[NULL]` is pylabview's text for a string with no bytes. A typedef instance carries the `description` on the wrapping `typeDef` ddo; the parser takes it from there when it has one.
- **Doc Max** (`DocMax`, NI: "Maximum value of the scrolling range"): the `<scrollbarMax>` child of a ddo of class `scrollbar` (beside `scrollbarMin`, `scrollbarInc`, `scrollbarVis`). Two files with scrollbars agree: `fc48baef/vi-dac2290a9df7b01f` (Min 10.0, Max 200.0, Inc 5.0, Vis 10.0, 54 scrollbars) and `671ffc3f/vi-1d63033c3faaf3df` (Min absent = 0, Max 10.0 = the value NI's own page uses, Inc 3, Vis 3.0). Thin evidence: those two patterns are all the corpus holds.
- **XScale / YScale Minimum and Maximum** (`Range:Minimum`/`Range:Maximum`): the `<scaleDMin>` and `<scaleDMax>` of the `class="scale"` part of a `stdGraph` ddo's `partsList`; `partID` 18 is the horizontal scale (X), 19 the vertical (Y), the pairing the heap's `GraphScaleData` repeats (`partID` 18 flavor 0, 19 flavor 2). `lvkit-fp-6957d822/extract/3d6f5066/vi-1d5f0affba220e7d/vi_FPHb.xml`, graph uid 1187: part 19 (uid 1596) Min `C024...` = -10.0, Max `4024...` = 10.0; part 18 (uid 1590) Max `4059...` = 100.0 and no Min (0). `scaleDMin` values over all scanned files include `C069...` (-200), `3FE0...` (0.5), `C004...` (-2.5). With autoscaling on the run-time range can differ; the saved value is the starting value.
- **Index Values** (`IndexVals`, NI: "Array of indexes (one per dimension) of element displayed in the top left corner of the array"): the `<arrayIndices elements="D">` of an `indArr` ddo, one integer per dimension. Always 0 in the 2,000 files scanned (910+ one-dimensional arrays, two zeros for two dimensions); the layout is decoded, a non-zero value is not in the corpus.
- **Listbox Item Names** (`ItemNames`, NI: "The strings for the selectable items in a two-dimensional array for rows and columns"): `<baseListboxItemStrings>`, `multiDimArraySizes` = `[rows, columns]` and `multiDimArrayElems` the strings row-major. `lvkit-c3a6b136/extract/fc48baef/vi-fb9e34a6e2087890/vi_FPHb.xml:556`: 3 x 2, `"NI-DCPowerMeasureDCVoltage"`, `"Measure Voltage"`, `"NI-DMMMeasureDCVoltage"`, `"measure Voltage"`, `"NI-FGENMeasurement"`, `"measure voltage"` (name, label pairs: row-major); also 9 x 4, 171 x 1 and 10 x 1. A listbox and a multicolumn listbox are one ddo class (`listbox`), so the value is always the list of rows.
- **Listbox Active Cell**: `<activeCell class="StorageRowCol">` with `<row>` and `<col>`; (0, 0) is the most common, (0, 1), (2, 1), (-2, 1), (14, 0) and (-99, 2) also occur. NI's cluster is Row then Column.
- **A Tree's items** (`ddo class="treeControl"`, the listbox's fields plus `treeNodeArray`; the panel's `TreeItems` starts from them): the cell strings are the listbox's `baseListboxItemStrings` (`[rows, columns]`, row-major; one row per item, 357x1 in `JKI-EasyXML-2409842e/.../vi-c019d16690124426`, 8x1 "Line 0".."Line 7" in `lvkit-c3a6b136/extract/f93dae29/vi-e3115349364168e5`); the items' order is the display order and `treeNodeArray` has one `<SL__arrayElement class="TreeNode">` per row, in the same order and count, with `<tag>` (the unique tag; "0".."N" in the 357-item tree, the text in the 8-item one) and `<indentLevel>` (0 to 4 and more): an item's parent is the nearest item above with a smaller indent level, so the flat list is the hierarchy. The cell widths are the `attributeList` `TableAttribute` entries addressed by `cellPosRow`/`cellPosCol` (-2 = all, -1 = the header): the entry with row -2 sets the width of a column (column -2 every column; 35 in both trees above, column 0 176 and column 1 132 in the JKI tree). `columnHeaders` (`<SL__arrayElement>"Cursors:"`, `"X"`, `"Y"` in `adhoc/extract/f93dae29/vi-4b153f9754d9dfb0`) are the column header strings; `activeCell`'s `<col>` is the active column (its `<row>` is one past the last item in the 8-item and the 357-item trees, so the active item is not taken from it: before a write it is the control's value). Not saved: whether an item is open (NI's documented default, FALSE, is used) and `nodeFlags` (0 in 1,467 nodes, 4 in 200, meaning unproven, so it is left out).
- **Edit Position** is not in the file: the only nearby fields (`baseListboxDoubleClickedRow`, `baseListboxClickedColumnHeader`, `baseListboxDragRow`) are interaction bookkeeping. NI's `editposition.html` says "Values of (-2, -2) indicate that no edits are being made to the text of the control", which is the property's starting value (the `default` of its entry).
- **Not decoded** (the properties stay named in a run-time `NotImplementedError`): `Text.Justify` (the `mode` of the value text's `textRec` has the low-bit values 0x4, 0x1 and 0x2, but which is Left, Center or Right cannot be told from the file; the front-panel renderer draws no justification either), a slide's Fill Color (the cosm part with `partID` 31 is a guess, the renderer does not use it), a listbox's Item Symbols (a per-cell `glyphIndex` into NI's symbol table, which is in no public page; the renderer draws no glyph from it) and the tree fields.

## A VI's custom Window title is its `TITL` block; a VI with no such block has the title "Same as VI name"

pylabview names the block `TITL` ("Title of the file", `LVblock.py` class `TITL`, a one-byte-length string). In an extracted VI's main XML it is `<TITL><Section Index="0" Format="inline"><String>...</String></Section></TITL>`. It is a custom title, never the file name: in the JKI EasyXML corpus `Cluster to Array of VData--EasyXML.vi` records `Cluster to Array of VData`, `Is an Error (error cluster)__JKI Error Handling.vi` records `Is an Error`, and in JKI VI Tester `5_b.vi` records `VI Tester - About`, `1_a.vi` records `VI Tester - VIUnit.lvproj`. Most VIs have no `TITL` block (about 4,000 of 43,700 cached extractions carry one). NI: the Window Appearance page's Window title "Displays the title of the VI window. Remove the checkmark from Same as VI Name to edit this title" and "Same as VI name: Uses the VI name for the title of the VI window" (docs-be `dialog-boxes/window-appearance-page-vi-properties-dialog-box.html`); the property is `Front Panel Window:Title` (code 553, `properties-and-methods/vi-server/vi/fpwintitle.html`). NI's pages do not say whether the default name carries the `.vi`; NI's Idea Exchange post "Remove file extension for default window title" says "By default, the window title defined in the VI properties is the name of the VI including '.vi'". lvkit parses the block into `WindowProps.window_title` (`None` for no block) and generates the default as the VI's name with its `.vi` (`codegen/nodes/front_panel_title.py`). That a missing block means "Same as VI name" (rather than the block holding an unused title) is the inference from every sampled block being a deliberate title; the check box itself is not separately recorded in a block lvkit has decoded.

## A VI's saved window bounds are the front panel heap's own `origin` (the window's `(x, y)` on the screen) and `pBounds` (its extent)

NI (`properties-and-methods/vi-server/vi/fpwinbounds.html`, Front Panel Window:Window Bounds, code 536 in all 112 nodes of the corpus that name it): "If the front panel of the VI is not open, LabVIEW returns the window bounds of the VI in the position it was last saved", in "global screen coordinates", the cluster Left, Top, Right, Bottom (the order of the corpus' `LVRectTypeDef.ctl` typedef). The main XML's `<LVSR>` holds no position (`Field28`, `Field2C`, `Field30` are `0` in 42,241 of 42,252 files; `<FPSE>` is "Front Panel Size Estimate"), and the front panel heap's `<root>` has `<bounds>(0, 0, 0, 0)` in all 33,687 files with a root `supC`. The position is in the heap's own last children, after the `<root>` element: `<pBounds>`, `<dBounds>`, `<origin>`, `<instrStyle>`. `origin` is two numbers in 41,505 of the cached front panel heaps: in them the first runs from -3,786 to 3,889 (median 212, 99th percentile 1,280) and the second from -1,078 to 1,041 (median 131, 99th percentile 602), the ranges of a screen's x and y (a multi-monitor desktop to the left of the primary gives the negative x); the most common value is `(25, 94)` (8,595 files). With `pBounds` as the window's size, `origin` as `(left, top)` puts the window inside 1920 x 1200 in 40,339 of 41,210 files and `(top, left)` in 36,473. The window's right and bottom are `origin + (right - left, bottom - top)` of `pBounds` (`(top, left, bottom, right)`; most are `(0, 0, height, width)`, 3,803 of them `(0, 0, 497, 657)`); `pBounds` is `(0, 0, 0, 0)` in 2,494 files, and then the extent is not recorded. A `pBounds` top other than 0 (46 in 4,582 files, -2 in 559, 34 in 198) does not follow the Title Bar, Toolbar and Menu Bar flags of `<FrontPanel>` (46 occurs with all three on and all three off), so only the extent is taken from it. lvkit reads `(left, top, right, bottom) = (x, y, x + width, y + height)` into `WindowProps.window_bounds` (`parser/utils.saved_window_bounds`), None when the heap has no `origin` or `pBounds` has no extent. Not proved: whether LabVIEW's `origin` is the corner of the whole window (title bar and borders) or of its content area, and whether the bottom includes the toolbar and menu bar; no file in the corpus pairs a saved window with a screenshot of it, so the bounds are NI's order and units with that caveat.

## A VI's Window Behavior is four bits of `LVSR/Section/Flags12`: `WndBit0` set is Modal; `WndFloatUnk1` and `WndFloatUnk9` both set is Floating, and Floating/Auto-Hide with `WndBit10` also set; none is Default. A saved Monitor and Edit Mode On Open are in no field of the file.

NI's Front Panel Window:Behavior (`properties-and-methods/vi-server/vi/fpbehavior.html`) lists 1 Default, 2 Floating, 3 Floating/Auto-Hide ("the window is floating and when you switch from LabVIEW to another application, the window does not appear"), 4 Modal; it is "similar to the Window Behavior section in the Customize Window Appearance dialog box". pylabview names the bits `WndBit0` (unknown), `WndFloatUnk1` and `WndFloatUnk9` ("Window is Floating or Hide window when LV not active") and `WndBit10` (unknown). Over the 7,585 distinct VI sources of the project cache (`.tmp/window_survey.py`, one VI counted once, the first extracted copy): `WndFloatUnk1` and `WndFloatUnk9` are equal in every file (both 0 in 7,555 + 18, both 1 in 12); `WndBit0` is set in 18 files, all of them dialogs (JKI `Three Button Dialog CORE - JKI.vi`, Actor Framework `Add Actor.vi`, `Add Interface Dialog.vi`, `Rescript Warning Dialog.vi`, the NI icon editor `Save Graphic.vi`, `Save Graphic Overwrite.vi`, `IconEditorSettings.vi`, measurement-plugin `Create Measurement Service.vi`), and never together with a float bit; every one has Allow user to resize and minimize off (a modal window cannot be minimized or resized). `WndBit10` is set only in files with the float bits: the probes JSONtext `JSONtext Pretty Print.vi`, `JSONtext Pretty Print (Colour).vi`, DCAF `datadictionary.vi`, `datatable.vi` (and DCAF `Line Configuration Dialog.vi`, a dialog) (a probe's window is the one that disappears when LabVIEW is not the active application: NI Community, "Probe watch window lose focus and disappear", forums.ni.com/t5/LabVIEW/Probe-watch-window-lose-focus-and-disappear/td-p/4349351, "Hide when LabVIEW is not active"), while the floating windows without it are JKI `Launch VI Tester.vi`, `VI Tester Menu Launch.vi` and `Create Unit Tests UI.vi`. A file with only one float bit set does not occur, so it is read as Default. lvkit reads it into `WindowProps.behavior` (`parser/metadata._window_behavior`); generated code starts Front Panel Window:Behavior at NI's number (`function.window_behavior`).

**Monitor and Edit Mode On Open have no field.** The front panel heap's children after `<root>` (`pBounds`, `dBounds`, `origin`, `instrStyle`, `blinkList`, `minPanelSize`, `screenRes`, `winFlags`, `pRuntimeType`, `heapFlags`, `pRuntimeWidth`, `pRuntimeHeight`, `pUseStoredSize`, `pRuntimeLeft`, `pRuntimeTop`, `pUseStoredPos`, `Tag0278`, `pctTransparent`) are all of them across 43,718 cached heaps. The Window Run-Time Position page is `pRuntimeType` (1 in 32 distinct sources, 4 in 5; the 4s carry `pRuntimeLeft`, `pRuntimeTop`, `pRuntimeWidth`, `pRuntimeHeight`), and no value, field or `screenRes` (`04380780` is 1920 x 1080, `04B00780` 1920 x 1200) names a monitor. `winFlags` is `01` in 100 sources and `0100` in 2 and `heapFlags` `01000000` in 37; the `<Execution>`, `<Instrument>` and `<FrontPanel>` flags of the files that set `winFlags` match the corpus average (no flag that the VI's Edit Mode On Open would imply), and NI's page describes Edit Mode On Open as how the VI opens ("If TRUE, the VI opens in edit mode. If FALSE, the VI opens in run mode"), a setting made before the panel opens. So both stay at NI's defaults (Monitor 0, the primary monitor on Windows; Edit Mode FALSE).

## A VI's Automatic Error Handling setting is `DefaultErrorHandling="1"` (on) in its `<Execution2>`; a VI whose save record is left unparsed has no `<Execution2>` and the setting is unknown

The attribute is on `LVSR/Section/Execution2` of an extracted VI's main XML, beside `ShouldInline` and `InlinableDiagram` (`parser/metadata.py`), and every extracted VI that has an `<Execution2>` carries it as `"0"` or `"1"` (6,944 of 6,944 `vi.xml` in the shared cache and sample folders; over the whole cache 37,027 `"0"` and 17,906 `"1"`). `"1"` is ON. The VI's bytes do not say so directly, so this is deduced from where the flag is set: the 20 issue-reproduction VIs under `tests/corpus/issues/` are VIs a person made fresh for a bug report, which keep LabVIEW's default for a new VI, and 16 of the 20 have `"1"`, while the library code of the corpus (JKI, OpenG, NI's `vi.lib` copies; by distinct source file 2,000 `"1"` against 4,708 `"0"`) is mostly `"0"`, the setting library authors turn off. NI: new VIs have automatic error handling on by default ("by default LabVIEW automatically handles any error when a VI runs by suspending execution, highlighting the subVI or function where the error occurred, and displaying an error dialog box", NI LabVIEW 101 "Debugging and Handling Errors"; turned off per VI in VI Properties > Execution, NI KB "Prevent LabVIEW Error Dialog Box").

A VI whose `LVSR` block pylabview leaves as raw binary (`<Section ... Format="bin" File="vi_LVSR.bin" />`: 67 distinct sources in the project cache, e.g. JKI EasyXML `Source/Tests/EasyXMLTest/testNestedElementWithAttributes.vi`) has no `<Execution2>`: the setting is unknown, not off: `ExecutionProps.auto_error_handling` is `None` for it (views leave it out), and code generation treats `None` as on, LabVIEW's default.

## A control file records no modification time: Get Type Information's `type definition info` Timestamp has no source in the files

NI: Timestamp "returns the timestamp of the last edit to the .ctl file if the data type stored in Variant is an instance of a strict type definition. Otherwise, Timestamp returns 0". Searched in the corpus control `lv-flex-channel-examples/WaveGen/Gen Action.ctl` (extracted with pylabview, in `.tmp`) and the caller `measurement-plugin-labview/Source/Runtime/Measurements/Helpers/Is Supported Cluster.vi`:
- The control's main XML has `LIBN`, `LVSR` (version 20.0.0, the library's password hash, execution and window flags, `Field28`..`Field90`: a hash, flags and the constant `4294967295`), `RTSG`, `CCST`, `LIvi` (the library link only), `CONP`, `TM80`, `VITS`, `HIST`, the type blocks. No field of any holds a date.
- `HIST` ("Changes History") is 40 raw bytes (pylabview leaves it binary): of the first 600 `HIST` files in the shared cache every one is 40 bytes, a count (`00000002 00000400 000000NN ...`, `NN` 0x0c to 0x28, the rest zero; or `00000500 ... 000000b1013d01b702c3 ...`), no value in the range of a 1904-epoch time.
- `LVSR`'s `Field70` holds values (`2307393598`, `2923946301`, ...) that end in `0x3d`/`0x3e`/`0x3f` and repeat across many files: not a per-file time.
- The caller's `LIvi` link records (`VIVI`, `IUVI`) carry `LinkSaveFlag`, `VILinkLibVersion`, `VILinkField*`, the qualified name and the path, with no time attribute. The `Timestamp` label at `Is Supported Cluster.xml:403` is the `NumUInt32` field of NI's info cluster, a value filled at run time.
So the edit time of a `.ctl` is the file system's, which a VI does not record and the maintainer does not allow as a source; the Timestamp output stays 0.

## Saved tags: a VI's are its `VITS` block, a library's and a class's are the `<Property>` elements of its file

A tag is a name and a Variant. NI: Tag:Get Tag "Returns a tag value associated with the tag. Returns FALSE if the tag does not exist", Tag:Set Tag, Tag:Remove Tag (`properties-and-methods/vi-server/generic/`), Library Tag:Get, Set and Delete (`properties-and-methods/vi-server/projectitem/library/`); Get Lib Tag's Is Persistent is "TRUE if you save the tag when you save the project library". Evidence (read with `lvkit.parser.saved_tags`):

- **A VI.** pylabview names the block `VITS` ("Virtual Instrument Tag Strings", `LVblock.py` class `VITS`) and leaves it as `<VITS><Section Index="0" Format="bin" File="..._VITS.bin"/>` beside the main XML. The file is a 4-byte big-endian tag count, then for each tag its name (a 4-byte length and the bytes) and its value: a 4-byte size and a flattened Variant of that size (`[version][type count][type descriptors][has value][value type index][value][attribute count]`, the form read by `parser.vi._decode_variant`). The `Read Icon Data from VI.vi` of the icon editor (`ni-labview-icon-editor/vi.lib/LabVIEW Icon API/lv_icon/Support/`) is the 126-byte file `00000002 | 00000009 "Localized" | 00000038 <56-byte Variant: String "Don't Localize"> | 00000014 "NI.LV.All.SourceOnly" | 00000015 <21-byte Variant: Boolean TRUE>`: the sizes sum to the file's length. Across the first 3,000 `_VITS.bin` files of the shared cache the tag names read as names to the end of every file (`LVClassPrivateData*`, `NI.LV.ALL.VILastSavedTarget`, `Localized`, `NI.LV.ALL.goodSyntaxTargets`, `_Wizard`, ...). A `LVClassPrivateDataDfltData` value is the Variant of a class's default private data: a cluster (type code `0x50`, labelled with the class's file name) of the class's fields. Its type code `0x70` descriptors are refnums (the kind is the 16-bit number after the code: `0x1E` a class object, `0x05` TCP, ...), not the class itself, which is the cluster. Of the 280 values in the 400 `_VITS.bin` files of the shared cache that name the tag, 273 read (`parser.flat_type` takes refnums and type definitions from the descriptor pool, `td_pool.TdPool`); the other 7 hold a Set or Map (type codes `0x73`, `0x74`, which `TD_FULL_TYPE` does not name) or a `Tag` descriptor (`0x37`). The class refnum descriptor in a Variant of LabVIEW 8.6.1 or later has no 4-byte field after its 2-byte kind and 2-byte field (`001e 0000 15 13 "TBM channel.lvclass" 00 07 "channel"`: a length byte covers the name), where the pool of an older file has it (`td_pool._CLASS_REFNUM_OLD_FIELD_BYTES`).
- **A library or a class.** The root of a `.lvlib` / `.lvclass` file holds `<Property Name="..." Type="...">` elements, the library's own properties (`NI.Lib.Version`, `NI.Lib.Icon`, `NI.LV.All.SourceOnly`, ...) and its tags (`NI_IconEditor`) in one namespace. `Type="Str"` holds a string and `Type="Bool"` `true`/`false`. A string that holds bytes is written as them in decimal separated by spaces (`NI_IconEditor`: `49 49 48 49 56 48 49 53 13 0 0 0 0 1 23 21 "Load & Unload.lvclass" ...`): all 220 `NI_IconEditor` values of the corpus are of that form, and no other `Str` property of the corpus has the shape of one (every one is a plain text such as `1.0.0.2`). `Int`, `UInt`, `Bin` and `Xml` properties record no width or layout the reader can rely on, so those tags stay undecoded.
- **The methods' terminals** (the Invoke Nodes of the icon editor's `Read/Write/Remove Icon Data from VI/Library.vi` and `Reset Layer VI.vi`; a result at 5, then an input and an output terminal for each parameter from 6): Get Tag (`methCode` 1038) Tag Name in 6, Is Persistent out 9, Value out 11, return 5; Set Tag (1037) Tag Name 6, Value 8, Is Persistent 10 (inputs), Old Value out 13, return 5; Remove Tag (1039) Tag Name 6, Old Value out 9, return 5; Get Lib Tag (1292952580) Tag Name 6, Value out 9, Is Persistent out 11, Item Ref in 12 (the Library reference is also terminal 0), return 5 (a Boolean the NI page does not describe); Set Lib Tag (1292952581) Tag Name 6, Value 8, Is Persistent 10, Item Ref 12, no return; Delete Lib Tag (1292952582) Tag Name 6, Item Ref in 8, return 5 (a Boolean).

## A saved copy of an Express VI names the VI it was made from in its `_OriginalInstancePath` tag, not in a `VIVI` link

The caller's `VINS` block holds one embedded VI file for each call of a malleable VI or an Express VI, and the caller's link table names it only `Instance:<n>` with the path `<n>` (so `USBTC08StreamingExample.vi:Instance:8` says nothing of which Express VI the call is).

- **A `.vim` copy.** Its own `LIvi` table opens with an `IVOV` record and a `VIVI` record follows it: the `.vim` (`lvkit.embedded_instances._source_link`).
- **An Express VI's copy.** Its `LIvi` has the `IVOV` record (an empty relative path) and no `VIVI`. Its `VITS` block (the tags of "Saved tags", above) holds the tag `_OriginalInstancePath`, a Path Variant of type absolute: `<vilib>/express/express signal manip/ConverttoDDTBlocks.llb/1D Dbl 1 Channel to DDT.vi` for the nine Convert to Dynamic Data calls of picosdk's `usbtc08/USBTC08StreamingExample.vi`. The tag `_Wizard` beside it is the VI that configures the Express VI (`.../ConverttoDDTConfig.llb/Configure Convert to DDT.vi`). The copy also carries NI's description of the Express VI and its help file (`lvexpress.chm`, `Convert_to_Dynamic_Data.html`). pylabview writes the block's tags into the main XML as `<LVVariant Name="_OriginalInstancePath">` with a `<Path TpVal="0">` of `<String>` components when it reads every tag, else leaves `*_VITS.bin` (the form `lvkit.parser.saved_tags.read_vi_tags` reads); `lvkit.embedded_instances._original_instance_link` reads both.
- **A `.vim` copy carries the tag too**, as a path relative to the copy (`../Add Measurement Annotation.vim`) or `<vilib>/Utility/TypeAssert/Assert Array Dimension Count.vim`, matching its `VIVI`; lvkit reads the `VIVI` first and the tag only for a copy with none.
- **Evidence.** Of the 1,001 distinct embedded VI files in the shared cache's `VINS` sidecars, 21 have an `IVOV` and no `VIVI`; each of them has the tag as an absolute `<vilib>` path, naming five block VIs (`1D Dbl 1 Channel to DDT.vi` 9 copies, `Ex_Inst_Display Message to User.vi` 7, `File Dialog Source.vi` 3, `Ex_Inst_Time Delay.vi` 1, `nirviWait.vi` 1). None has neither.

## An Event Structure's `EventSpec` stores its `source` and its `regFlags` (bit 0x1 is Lock panel); a registration row's `eventRegItem` stores a `code`

- **`source`** is a decimal number: 3 a front-panel object (`ddoUID` names the control), 1 a registered event (`dynIndex` names the row), 4 the application, 5 this VI. 5573 `EventSpec`s of the cache: 3378 / 956 / 649 / 590, no other value. lvkit keeps the stored number (`FrameEvent.source_code`); `event_source.EventSourceKind` names the four values, and any other value has no member.
- **`regFlags`** is a signed 32-bit decimal (`-2147483647` is 0x80000001), read as the unsigned word. Bit 0x1 is the Edit Events option "Lock panel (defer processing of user actions) until the event case completes" (`FrameEvent.lock_panel`); values in the cache: 0x1 on 4169, 0x80000001 on 570, 0x0 on 804, 0x80000000 on 27, 0x104 on 6, 0x80000104 on 3. The other bits (0x80000000, 0x104) have no decoded meaning and are kept as the number they make (`FrameEvent.reg_flags_other`).
- **`eventRegItem`'s `code`** is hex text in the row's `dco` (`<code>03E8</code>`), one per row of a Register For Events node, aligned with the node's `dcoList`. 0x03E8 is on all 570 rows whose wire is a user-event refnum, cluster or array of them; on the 196 rows that register a control (control refnums and arrays of them) it is another number (0x0C663C00 on 133, 0x0C663C09 on 32, 0x0C663C06 on 16, 0x64AFA801 on 8, 0x3903A401 on 7). lvkit keeps the number as stored (`PrimitiveNode.event_row_codes`) and names none of them.

## A Call Library Function Node stores three callback names and a flag on each parameter row

- `<reserveCB>`, `<unreserveCB>` and `<abortCB>` are the Callbacks tab's Reserve, Unreserve and Abort functions (NI, "Configuring the Call Library Function Node": run when the top-level VI starts, stops and aborts). Every node of the cache has all three empty (8551 nodes); a non-empty text is a name, read the way `<nodeName>` is (`ExtFuncCall.reserve_callback`, `unreserve_callback`, `abort_callback`).
- `<paramInfo>` has one `ExtFuncParam` element per `extFuncArg` row, the return value first (268 of 268 nodes of 150 cache files have equal counts); each holds `<Tag0000>` (hex, `00` or `01` in the cache) and `<activeDiag>` (the parameter's name). `Tag0000` is set on 145 of 5855 rows of 1167 nodes and never on a return-value row. NI's page lists no per-parameter option it matches, so lvkit keeps it unnamed (`ExtFuncCall.row_stored_flag_0`, in file order).

## A Control Reference constant stores the object-model class id of its control in `oMId`

`<oMId>` is 4 hex digits, the same id space as the `oMId` of Invoke, Property and Register For Events nodes: 133 distinct values (0046 on 108, 061F on 64, ...). lvkit keeps the text as stored (`LocalVariableNode.object_method_id` on the constant's graph node) and names no class.

## A wire's description is the first string of its signal's `description`

A `signal` element holds `<description class="cLStrObj">` with a `strings` list, the form a control's description is stored in; the first string is the text typed into the wire's Description box (a string wire of Graphical Test Runner's Main UI, `State Syntax: ...`; 21 signals in 21 cache files, all that wire). `[NULL]` is an empty string. A signal with several destinations is several wires in lvkit, each carrying the text (`Wire.description`).

## A Conditional Disable structure stores its default subdiagram in `defaultDiag`

`<defaultDiag>` is a hex frame index like `activeDiag`; the heap leaves it out when it is 0, and `FF` is "none". In a Conditional Disable it is the frame with no condition in 822 of 822 structures that have one (44 have none). In a Type Specialization it equals `activeDiag` in 784 of 784; in a Diagram Disable it equals `activeDiag` in 2527 of 2767 and is `FF` on 41. lvkit keeps the index (`DisableStructureNode.default_frame`; `None` for `FF`).

## A ring's `ringDisabledIndicies` lists its disabled items; a polymorphic VI's instance selector stores the same list

`<ringDisabledIndicies>` is a list of hex heap integers, the 0-based positions of the ring's items that are shown disabled, ascending (in the cache every element is one byte): non-empty on 1446 `stdRing` elements of 496 front panels and 22 elements of 15 block diagrams (a ring constant). The instance selector of a polymorphic VI's call (`polyIUse`'s `instanceSelector class="polySelector"`) holds the same element beside its `menuInstanceUsed` and the item list in its `multiLabel`'s `buf`. lvkit reads the list as a ring's `ringSparseValues` is read (`fp_heap_type.ring_disabled_items`): `EnumValue.disabled` on the ring's items, `VINode.poly_selector_disabled` on a polymorphic call.


## A type-defined control's or constant's `kSLHDefaultValueMatchesCtlVI` says its default is the type definition's

`<kSLHDefaultValueMatchesCtlVI>` is a child of the `typeDef` ddo of a control (front panel) or of a constant (block diagram), beside the wrapped control. Its name says the instance's default value matches the control VI's, which is the type definition's. The file stores it in three states: `True` (`<kSLHDefaultValueMatchesCtlVI>True</...>`, 21,056 files of the cache), `False` (an empty element `<kSLHDefaultValueMatchesCtlVI />`, 4,124 files, written by LabVIEW 15 and later; pylabview writes a heap boolean whose content is False as an empty element, `pylabview/LVheap.py:1536-1540` and `:1572-1578`), and not stored (LabVIEW 8 to 13 files never have the empty form; the element is absent on 29 of 1322 `typeDef` ddos of 400 sampled front panels). lvkit keeps `bool | None`: `ParsedFPControl.default_matches_typedef` (read from the control's `typeDef` ddo, a cluster field's included) and `ParsedConstant.default_matches_typedef` (the constant's own `typeDef` ddo, or an array constant's element's), then `FPTerminal`, `ConstantNode` and `Constant`; `None` is also what a control or constant that is not a type definition has. A type-defined field inside a cluster constant has no record of its own to hold it.

## A reference control's tag part (`stdTag`) holds the kind of name it takes, a DLL and a number

A reference control that names a resource (a VISA resource name, an IVI logical name, a DAQmx task, channel, device or terminal, a user-defined tag) has, in its `stdRefNum`'s `partsList`, a part of class `stdTag` (part id 8017), with these children:

- `<tagType>` is a decimal number, the tag's kind. The sample cache has 3, 4, 5, 9, 10, 11, 12, 13 and 14. pylabview's `TAG_TYPE` names them: 3 IVILogicalName, 4 VISArsrcName, 5 UserDefined, 9 DAQmxTaskName, 10 DAQmxChannel, 11 DAQmxScaleName, 12 DAQmxDeviceName, 13 DAQmxTerminal, 14 DAQmxPhysChannel; the table also names 1, 2, 7, 8 and 16. `refnum_tag.RefnumTagKind` has those members; any other number is kept raw (`RefnumTag.tag_code`, with no member).
- `<variantIndex>` is a decimal number. It is also the `Index` of the VI's `STR` section that annotates the control (next section).
- `<tagDLLName>` is a quoted string, `[NULL]` for none (4415 elements of the cache). A user-defined tag has the name of its DLL: `"imaqcfgc.*"` on 194 elements, `"NiRioIOControl.*"` on one.
- `<tagDLLPath>` is a `PTH0` path as hex text, empty for none. `505448300000000400010000` (194 elements) is an empty relative path; the `NiRioIOControl` tag's is an absolute path of four components, `<nishared>`, `CompactRIO`, `LabVIEW` and `2013`. lvkit keeps the path text (`path_value`).

The same part sits in the reference constants of the block diagram: in a constant's own `stdRefNum` ddo, in the element of an array constant, and in a `stdRefNum` field of a cluster constant (a cluster's fields are the elements of its `ddoList`, in cluster order). lvkit reads the part into `RefnumTag`, held on `LVType.refnum_tag` of the control's or constant's type (for an array, of its element; for a cluster, of the field): `ParsedFPControl.refnum_tag` for a control, a `RefnumTagNode` tree shaped like the constant's type for a constant.

## An `STR` section annotates the reference controls whose tag has its `variantIndex` as `Index`

The main XML's `STR` block holds one `Section` per session annotation. Its `Index` is the `variantIndex` of the tag parts (`stdTag`, above) it belongs to. In the 2248 VIs of the cache that have an `STR` block, the set of tag `variantIndex` values of the VI's front panel and block diagram equals the set of section indices in 2119, and is a subset of it in the other 129; in none is a tag's index missing from the sections.

A non-empty section is a Variant (`LVVariant`, data type Void) whose `Attributes` are named values: `typeClass` (a string: `Instr`, `niFgen`, `niDigital`, `niDCPower`, `niScope`, `niDMM`, `IMAQdx`, `Serial Instr`, `USB Instr`, ...; absent on 826 of 4441 non-empty sections of the cache), `displayFilter` (U32, on all 4441), `classString` (string, e.g. `?*::(INSTR|SOCKET)`, on 1461), `subTypeClass` (string, `Task` on 220), `isRTContext` (U32, on 191), `projectFilter` (U32, on 59) and `device` (a string on 35, a Tag on 24, empty text). 381 sections are empty (no `LVVariant`). lvkit keeps the seven attributes by name and any other attribute as its (name, text): `session_class.SessionClass`, on `RefnumTag.session_class` of the tag whose `variantIndex` equals the section's `Index`.

## A connector-pane slot's `ThrallSources` lists slots of the same pane

A `Function` type descriptor lists its connector-pane slots as `TypeDesc` children. A slot that has a `ThrallSources` element holds slot numbers of the same pane, separated by white space: `<ThrallSources>  11</ThrallSources>` on slot 3 of a 12-slot pane (pattern 0x78), the output class slot, names slot 11, the input class slot. pylabview reads one zero-ended list of bytes per child (stored as the number plus one) in the child's own index space. All 24024 lists of the 11368 VIs of the cache that have one hold a single number smaller than the pane's slot count, and the number equals the low four bits of the slot's own `Flags` (`0x0D0B` and 11) in 23863 of them; slot 3 following slot 11 is 22141 of them (12-slot panes) and slot 14 following slot 0 on a 20-slot pane is 1351. The numbers do not depend on the VI's type numbers, so they are not type ids. lvkit keeps them in file order as `PaneSlot.follows`; the meaning "the type of the slot follows the types of those slots" is the recorded one.

## Front-panel key bindings are the `keyMappingList` of the heap root

`root` (class `supC`) holds `<keyMappingList class="keyMapList">` with `<bindings>`, an `SL__arrayElement class="KeyMappingBinding"` per binding: `VKey` (LabVIEW's own key number), `Action` (0, 1 or 2), `CharCode` and `Mods` (0 in all 307 bindings of the 227 front panels of the cache that have any) and `<Obj uid="...">`. `Obj` names a Boolean: the `ddo` uid of a control (298 bindings), or the `stdBool` a `typeDef` control wraps (9: 8 on a control, 1 on a cluster field whose element is a `typeDef`). `Action` is 1 on 221, 2 on 70 and 0 on 16; which number is the Focus key and which the Toggle key of the Boolean is not recorded by the file. lvkit keeps the two stored numbers on the control, in file order (`FPTerminal.key_bindings`, `key_binding.KeyBinding(action, key)`).

## A class constant's default value stores its class name as a length-prefixed qualified name and one version

In the data space, the `DataFill` of a class (`UDClassInst`) holds `<LibName>` and one `<LibVersion>` per level; the sample cache has no `<LibData>`. Of its 14672 `UDClassInst` elements (3880 VIs), 666 have no `LibName` and no `LibVersion` (no class); every other has exactly one `LibVersion` (`0.0.0.0` on most). The `LibName` text is length-prefixed names ending in a 0 byte (written as `&#x15;Actor Framework.lvlib&#x0F;Message.lvclass&#x00;`): the owning libraries outermost first, then the class: one name on 13607, two on 81, three on 312. On 6 it is the plain text `LabVIEW Object` with no prefix and no ending. lvkit joins the names with `:` (`Lib.lvlib:Class.lvclass`, as a class's qualified name is written; text that is not length-prefixed names, `LabVIEW Object`, is kept as stored) into `ParsedConstant.value_class` of a constant whose `DataFill` is one `UDClassInst`, and keeps the `LibVersion` text as `value_class_version` (`parser/class_default.py`); a class held in a cluster or array constant is not read.

## A VI saved by LabVIEW 8.x keeps its label texts in text records (`TRec`), not in the heap

**What it is.** A heap saved by LabVIEW 8.2 or 8.5 writes a label's text (a control's label, a cluster field's, a constant's, a node's, a free label's, an Expression Node's formula) not as `<textRec><text>"…"</text></textRec>` but as `<textRec>2</textRec>`, the record's number in hex. The text is in the sidecar `<stem>_TRec<n>.bin` (n in decimal) that pylabview leaves beside the heap XML: a 72-byte header, a big-endian 4-byte length at offset 72, then the text, in the VI's text encoding (the one its `vers` language names; lvkit decodes it with that encoding). The front panel and the block diagram of one VI share one numbering. A `multiLabel`'s `<buf>` is a different thing and holds its text inline.

**Example.** `Build VI Tester Project Provider.vi` saved by 8.2 (git 367b581 of JKI VI Tester): the control with `fPDCO uid="761"` has the `label` part `<textRec>02</textRec>`, and `vi_TRec2.bin` ends `00 00 00 1f` + `Remove temp files when finished` (31 bytes). Saved by 17.0 the same part holds `<text>"Remove temp files when finished"</text>`.

**Reading it.** `parser/text_records.py` puts the record's text into the `textRec` as its `<text>` child when `parsed_xml` reads a `*_BDHb.xml` or `*_FPHb.xml`, so every reader of a label reads one place. A record whose sidecar is missing or whose length does not match stays unread.

**Evidence.** Over the unique front-panel heaps in the shared cache: 144 have a `partID` 16 label part whose `textRec` is a bare record number (2,515 labels; the sidecar exists for 2,514).

## A VI saved by LabVIEW 8.6 stores its heaps in "binary format 3" (`BDHc`, `FPHc`): a tree and a separate data block

LabVIEW Wiki, "Heap storage format" (https://labviewwiki.org/wiki/Heap_storage_format). Format 2 (`BDHb`, `FPHb`, LabVIEW 7 and later) writes every value inline in the tree. Format 3 keeps the tree and moves the uids and rects into a data block; `_pylabview_heap_format3.py` decodes it and re-encodes it as a format 2 tree stream, which pylabview's own `HeapVerb` reads, so the heap exports as `_BDHb.xml` / `_FPHb.xml`.

**Layout** of the inflated block: `u32 content_len | tree | data | u32 data_len`. `content_len` is the offset of the trailing `data_len`; the data occupies `[content_len - data_len, content_len)`. The tree is the format 2 node grammar (`pylabview/LVheap.py` `HeapVerb.parseRSRCHeap`: command word, optional tag id, attribute list, content) except that attributes `-3` (uid) and `-8` carry no inline value.

**The data block** is consumed in tree pre-order, one value for each:

- **A uid** (attribute `-3`): an s16 big-endian, where `0x8000` escapes to an s32, holding a delta on one of two chains per heap, both starting at 0. A container node (scope 0, with children) uses chain D and a leaf (scope 1) chain R: `uid = chain_last + 1 + raw`, then `chain_last = uid`. Attribute `-8` stores nothing (`raw = 0`) and takes the next uid of the node's own chain. A reference that stores 0 is the null reference.
- **A rect** (a leaf of a rect tag): four s16, (top, left, height, width). Format 2 stores (top, left, top + height, left + width) in 8 bytes. The rect tags are pylabview's `NODE_RECT_TAGS_LIST`, `sizeRect`, `totalBounds`, `srcRect`, and these (class, tag id) pairs: tag 0 in `SubCosm`, 4 in `textHair`, 3 in `ConpaneConnection`, 87 in `tabArray`.

**A heap TypeID** (`typeDesc`, `histTD`, `connectorTM`, `omidTypeDesc`, `dataTypeDesc`) is not in the data block: its tree content is a signed delta on a third chain per heap, `type_id = last + 1 + raw`, from 0. Stored as 0 for every object whose id follows the previous one, which is why a decode that keeps the raw value reads `TypeID(0)` everywhere and every type of the VI is lost.

**Evidence.**

- 816 of 816 `BDHc` / `FPHc` blocks of the 408 labview_book VIs saved by 8.6 decode, with the data block consumed exactly (`data_len == 2 * uids + 8 * rects`).
- Every uid definition is unique; the `MUID` block equals the largest uid over the block diagram and front panel; all 21,022 typed references resolve.
- Twins saved from one source by 8.6 and 21.0: `Programming_Fundamentals/控件的局部变量和属性/SubVIs/save.vi` (format 3) against `.../SubVIs/InQueue.vi` (format 2), and the pair of `daq.vi` (`Measurement_Applications/“采集、处理、显示”型程序的结构模型/daq.vi` against `Programming_Fundamentals/控件的局部变量和属性/SubVIs/daq.vi`). Their block diagram heaps hold the same (tag, class, uid) sequence; the 21.0 front panel adds objects and keeps every uid of the 8.6 one. In `save.vi` the 30 typed front-panel objects take TypeIDs 1..30 and the 21.0 twin's 31 take 1..31, equal object for object up to the one object only 21.0 adds.
- TypeIDs: in all 408 VIs the ids are unique and cover 1..max in every heap that holds one (a chain over `typeDesc` alone fails that in 4 VIs; the five tags together hold in all of them).
- What differs between the twins is the version, not the decode: the 21.0 file adds objects, stores a connector pane sparsely (`index="8"`) where 8.6 stores every slot with its `TermRect`, and records bounds a pixel or two apart (a different font).
- An Event Structure of a VI saved by 8.x or 9.0 has no `EventNodeEvents` in either heap format (0 of 4 and 0 of 16 sampled VIs, against every sampled VI saved by 10.0 or later) and no other field that holds the event type or source kind; the heap has no unrecognised tag. What it keeps: each frame's own registration node (`sRN`) holds an `fPTerm` for every control the frame handles an event of, and that terminal's `dco` is the control's `fPDCO` in the front panel heap (in a 10.0 or later VI the same `fPDCO` wraps the `ddo` the frame's `EventSpec.ddoUID` names). lvkit reads that control as the event's source and records no event type (`type_code` None); a frame with no such terminal has one event the file does not record (no source, no type code), and generation raises the pre-LabVIEW-10 gap for any structure with such an event. The displayed frame's `selString` label text is read and shown word for word as that frame's label (`parser/nodes/event.py:483-489`); it is not decoded into an event type.
