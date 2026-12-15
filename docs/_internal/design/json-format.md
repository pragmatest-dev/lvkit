# JSON: the JSON form of a VI (design spec)

The JSON form of a VI is the second lossless view of one VI's graph, beside [lvnet](netlist-language.md). A person's tool, an AI agent or another converter reads it with an ordinary JSON parser and gets the VI's parts as data: no lvnet text and no Python text inside a string. `lvkit describe --format json [-v]`, `lvkit structure --json`, the MCP `read_vi` and `read_ctl` tools and the diff's JSON print one of its documents. This page states what a document holds, one rule per construct, and the checks an implementation passes. It is a design: no code follows it until the maintainer approves it.

**Receipts.** `VI N` is a sample VI of `lvnet-evidence/README.md`. "Today" is the output of `lvkit describe` on main `f7fd5b0d`, run on the corpus VIs named at each example (`.lvkit/cache/samples`), trimmed where marked `…`. `file:line` cites read on main `f7fd5b0d`. A `.tmp/` name is a working file of the session that wrote this page, not a receipt.

## 1. What LabVIEW represents

A document is a view of what a LabVIEW file stores. Each part below says who owns it, how long it lives and how LabVIEW code reaches it.

| Part | Owner and life | How LabVIEW code reaches it |
|---|---|---|
| **VI** | A `.vi` file: one identity, the file's path (`ARCHITECTURE.md:34`, "Identity is the file path"). Lives as long as the file. | A caller's link record (the stored path, below), a VI reference, or the project. |
| **Connector pane** | The VI. Its pattern and its terminal slots, each slot holding one control or indicator. | A caller wires a call node's terminal to a slot by its index. |
| **Front panel** | The VI. Its controls and indicators, panes, free labels and decorations. | A control's terminal on the block diagram; a Property Node or Invoke Node on a control; the event an Event Structure registers for it. |
| **Block diagram** | The VI. Nodes, constants, structures and wires. | Nothing outside the VI reaches into it. |
| **Node** | The block diagram, or a structure's subdiagram. Has terminals, an identity inside the VI (its uid), a label that may be hidden. | A wire from or to one of its terminals. |
| **Structure and frame** | The block diagram. A structure owns its border terminals (tunnels, shift registers, selector, count, condition) and its subdiagrams (frames); a frame owns its nodes. | The structure's border terminals, from the diagram around it and from each frame inside it. |
| **Constant** | The block diagram (or a front-panel control's saved default). A typed value with one terminal. | A wire from its terminal. |
| **Wire** | The block diagram. Joins one source terminal to one or more sink terminals. A wire may carry a description. | It is the reach: a node is reached only through a wire. |
| **Type** | Its owner is the terminal, constant or control that has it. A type may name a file: a typedef (`.ctl`) or a class (`.lvclass`), which owns the type's structure and lives in its own file. | A terminal's type; the file's stored link record. |
| **VI properties** | The VI: execution, window, toolbar, protection, kind, plus health (broken or not). | A VI reference's property nodes. |
| **Dependency** | A file the VI records a link to (`ARCHITECTURE.md:87`, "LabVIEW records, in each file, the path of every file it uses"). Owned by the VI that records it. Its path is stored relative to the recording file or as a pseudo path (`<vilib>/…`, `<userlib>/…`, `<instrlib>/…`) (`CLAUDE.md:94`). | The call node, the type, or the reference that names it; resolved by the loader against the calling file and the configured library folders. |
| **Problem** | A VI in a run: a part lvkit could not read, a file it could not find, a gap. Recorded on the VI's node (`ARCHITECTURE.md:419`, `graph/load_problems.py:235`). | The run's one report (`run_report.py`). |
| **Project** | A folder: the VIs, classes, libraries and typedefs a command was run on, found by `project_root` (`project_folders.py:19`). Calls link a caller's node to the callee's file (`VINode.callee_key`, `graph/models.py:147`). | A `.lvproj`, a folder, a library or class file the command names. |

Three file kinds beside the VI have a document of their own: a **typedef** (`.ctl`, loaded as a graph citizen, `ARCHITECTURE.md:144`), a **class** (`.lvclass`: its private data control, its parent, its methods with their access scope) and a **library** (`.lvlib`: its version and members). A class's private data and a typedef's type are the same data as a type inside a VI (§6.3), written once.

## 2. Goals

Settled by the maintainer (dates are the day it was said):

- **JSON is JSON.** "JSON should be JSON and make sense for JSON parsers. DO NOT MIX THE STREAMS." (2026-12-08.) No lvnet syntax and no Python text inside a string that is not the user's own text: `case-structure#139.selector`, `Class{'TestResult.lvclass'}()` and `Cluster('Auto Reset'=True, …)` are lvnet text; `"''"`, `"[]"` and `Path("/")` are Python text. Each is data in a document.
- **Understood as data without a description.** "JSON is supposed to be understood by agents as data without further description." (2026-12-08.) The schema carries a `description` on every field, and a reference names what it points at beside its id (a node's uid and its name).
- **Verbose is lossless.** "Verbose is supposed to be lossless." (2026-12-08.) Verbose JSON reads back to an equal graph (§8); terse is verbose minus the fields marked verbose-only (§7).
- **Readers keep working and need no special parser.** (2026-12-08.) A document is read with the language's own JSON parser and ordinary key access; `obj.key` works in Python and JavaScript because every key is a snake_case identifier. (Whether today's shape also stays is decision 4.)
- **A direct dump of pydantic models.** "JSON should be closer to direct" / "Pydantic models!!!" (2026-12-08.) A document is `model_dump_json()` of one pydantic model, its schema `model_json_schema()`, every description a `Field(description=…)`, every union a `kind` discriminator. Nothing translates between the model and the JSON.
- **Design from the VI's parts.** "What data are you representing???" (2026-12-08.) The model is the VI of §1, not lvkit's classes.
- **One form per concept; LabVIEW's words.** "We need a consistent json strategy as a format. Lvnet has one, json needs one." (2026-12-09, the approved approach: this spec first, then one model built to it.) The words are lvnet's (decision E5, 2026-12-04, "lvnet words for keys", extended 2026-12-09 to the underscore spelling: "Yes", one key style, no aliases).
- **Approved approach (2026-12-09):** spec first, adversarial review, one batched decision list to the maintainer, then the model. No implementation before the maintainer approves this page.

Proposed, not yet decided (each is a numbered decision in §10):

- **(a) An interchange contract (PROPOSED).** Every document carries `schema_version`, and a compatibility policy says what a reader may rely on: additive changes (a new optional key, a new `kind` word in an open position) within a major version; any rename, removal or meaning change bumps it. Other converters can then build on lvkit's JSON. Decision 1.
- **(b) A project document (PROPOSED).** One document names many files at once and links each subVI call to its callee's file by path. Decision 2.

lvkit's own rules this page keeps whole: no jargon (`CLAUDE.md:100`), no tombstones (`CLAUDE.md:104`), one rule for problems (`CLAUDE.md:83`), a path is written the way LabVIEW stores it (`CLAUDE.md:94`), a timestamp is exact to 2^-64 s (`CLAUDE.md:73`) and a variant is a value, a type and attributes (`CLAUDE.md:76`).

## 3. Recorded design this touches

Grep terms: `json`, `--format json`, `schema`, `netlist`, `GraphNode`, `VIContext`, `ParsedVI`, `read_vi`, `to_json` over `CLAUDE.md`, `ARCHITECTURE.md`, `docs/_internal/design/*`, `docs/reference/*` and the code. Each row is a recorded decision or an existing mechanism; the last column says what this page does with it.

| Recorded decision or mechanism | Where | This page |
|---|---|---|
| lvnet is a projection of the one graph, via `build_netlist_from_graph` to `NetlistModule` | `ARCHITECTURE.md:758-785`; `graph/netlist_build.py:2902`, `graph/netlist_models.py:1581` | **Extended.** The same builder fills the VI model; JSON is a second projection of it (§4). |
| "Lossless forms: lvnet and JSON … Lossless means the graph rebuilds" (model, verbose, parse, rebuilt model, compared field by field) | `ARCHITECTURE.md:779`; `netlist-language.md` §11 and §18 item 1 | **Kept.** §8 is that check for JSON. |
| Lossless round trip needs a forward table and a reverse table tied by one key | `god-module-decomposition.md:102-107` | **Kept.** The JSON reader and the lvnet reader fill the same model. |
| The diff tree is on the same netlist model | `netlist-language.md` §13; `ARCHITECTURE.md:786` | **Kept.** The diff document reuses this page's node, terminal and type shapes (§6.15). |
| JSON form §12: top level `vi`, `connector_pane`, `body[]` of `"instance"` / `"scope"`, `node_kind`, `handle`, `component`, `script`; types nested inline at every occurrence ("repetition costs nothing") | `netlist-language.md:764-774` | **Replaced** by this page (decision 6). §12's own text names keys the writer does not write (§9). |
| Open items: "the JSON form (§12)" is not lossless or in lvnet's words; `graph/netlist_json.py` only writes | `netlist-language.md:898`, `:922` | **Replaced.** Closed by §6 and §8. |
| lvnet words for keys and values (decision E5); no lvnet text inside a JSON string | `netlist-language.md:898` | **Kept and extended** to the underscore key spelling. |
| `describe --format json`, the MCP `read_vi` and `read_ctl` all call one writer | `cli.py:1467`, `mcp/server/vi_tools.py:200`, `:316`, `graph/netlist_json.py:566`, `:744` | **Kept.** One model, three surfaces. |
| An MCP result is the result plus `status` and `problems` | `mcp/server/problems.py:31-35`; `run_report.py:440-449` | **Extended** to every JSON surface (§6.14). |
| `Problem.to_json` keys: `vi`, `stage`, `kind`, `reason`, `node`, `detail`, `hint`, `code` | `run_report.py:181-191` | **Kept** as the one problem record. |
| One label rule, never an absolute path | `RunSettings.label`, `run_report.py:316-322`; `CLAUDE.md:94` | **Extended** to `path` in every document (§6.1). |
| A dependency path is written the way LabVIEW stores it, accepted back as input | `CLAUDE.md:94-98`; `ARCHITECTURE.md:93` | **Kept.** `dependencies[].path` (§6.12). |
| A VI's identity is its file path; a call names its callee by path, never by name | `ARCHITECTURE.md:34`, `:73-83` | **Kept.** A call's `callee` is a path (§6.15). |
| Timestamp is a UTC `hightime.datetime` exact to 2^-64 s; Variant is value, type, attributes | `CLAUDE.md:73`, `:76`; `variant-values.md` | **Kept.** A timestamp value is an ISO 8601 UTC string with as many fraction digits as the stored fraction needs; a Variant value is §6.5. |
| `lvkit structure --json` is a third shape (`name`, `path`, `parent_class`, `private_data`, `methods[]`) | `cli.py:948`; output of `lvkit structure TestCase.lvclass --json` | **Replaced** by the class and library documents (§6.13). |
| `describe` takes no `.lvclass`; its class facts are `class_context` on a method VI | `cli_input.py:68` (`DESCRIBE_INPUTS`), `cli.py:1416`, `graph/queries.py:1934` | **Extended.** A class has a document (§6.13). |
| `components`: one declaration per distinct callee | `netlist_json.py:241`, `NetlistComponent` `netlist_models.py:1303` | **Replaced.** lvnet §7 states "there is no separate component or interface block"; a call's terminals and `dependencies[].connector_pane` carry the same data. |
| `describe.md` says a terminal's `default_is_type_default` is in the JSON | `docs/reference/describe.md:84` | **Replaced** by "absent `default` is the type's default" (§6.6); the writer does not emit the flag (§9). |
| `--json` on `structure` and `unresolved`, `--format json` elsewhere | `cli.py:348`, `:796`, `:503` | **Kept** (a flag spelling, not a document shape). |
| Mechanism parallel to an existing one: a pydantic VI model beside `NetlistModule` | §4 | **Not created.** The recommendation is that `NetlistModule` becomes the pydantic VI model. |

## 4. The first decision: which model is the VI model

The model is what `build_*` fills and every writer dumps. Four candidates, measured against the parts of §1. A cell is where the model holds the part, or "missing".

| Part | Netlist model (`graph/netlist_models.py`, dataclasses) | Graph (`graph/models.py`, `models.py`; pydantic nodes + a multi-graph) | `ParsedVI` (`parser/models.py:1361`, dataclasses) | New pydantic model |
|---|---|---|---|---|
| VI identity, description, language, encoding | `NetlistModule.vi_name`, `language`, `description`, `text_encoding` `:1584-1635` (`vi_name` holds the graph key, an absolute path) | `VIContext.name`, `qualified_name`, `description`, `language` `graph/models.py:1278-1306` | `ParsedVIMetadata.qualified_name`, `source_path` `parser/models.py:1171-1186` | to build |
| Connector pane and its terminals | `ConnectorPane` `:1441`, `ConnectorPaneTerminal` `:1371` (name, type, index, requirement, default, caption, hidden, mechanical action, uids) | `VIContext.inputs/outputs`, `connector_pattern_id` `graph/models.py:1281-1301`; `FPTerminal` `models.py:1390` | `ParsedConnectorPane` `:520`, `ParsedVI.wiring_rules` `:1377` | to build |
| Front-panel controls, indicators | `NetlistBoundaryInput` `:1350`, `BoundaryOutput` `:1321` (no bounds, fonts, parts) | `FPTerminal` `models.py:1390` | `ParsedFPControl` `:780` (bounds, parts, fonts), `ParsedFrontPanel` `:1110` | to build |
| Front-panel layout, panes, decorations | `FrontPanelPane`, `FrontPanelFreeLabel` only; layout is excluded by `netlist-language.md` §11.3 | the same two `graph/models.py:1257-1266`; the panel tree sits on the VI node (`VINode.front_panel`, `graph/models.py:191`) | `ParsedFrontPanel.layout`, `ParsedFPPane` `:1063` | to build |
| Nodes and their terminals | `NetlistInstance` `:791`, `NodeTerminal` `:43` | `GraphNode` `graph/models.py:47` with `PrimitiveNode` `:217`, `VINode` `:114`, `FormulaNode` `:513`, `LocalVariableNode` `:606`, … | `ParsedNode` `:126` (+ per-class parse records) | to build |
| Structures, frames, tunnels, shift registers | `NetlistScope` `:1156`, `NetlistFrame` `:909`, `ScopeTerminal` `:1113`, `NetlistFeedback` `:1211` | `StructureNode` `:317`, `CaseStructureNode` `:345`, `LoopNode` `:361`, `EventStructureNode` `:488`, `Frame` `models.py:1850`, `Tunnel` `models.py:1737` | `ParsedCaseStructure` `:384`, `ParsedLoopStructure` `:274`, `ParsedEventStructure` `:484` | to build |
| Constants | `NetlistConstant` `:1240` (own line) and `ConstantRef` `:102` (copied onto each wire end) | `ConstantNode` `graph/models.py:525`, `Constant` `:832` | `ParsedConstant` `:146` | to build |
| Wires, terminal to terminal | `NetRef` forms `:134`; a sink holds its source; descriptions on each | `Wire`, `WireEnd` `graph/models.py:728-740` (edges of the graph) | `ParsedWire` `:204` | to build |
| Types | `LVType` on each binding (`models.py:533`, one flat dataclass of about 40 optional keys), plus text copies (below) | `Terminal.lv_type` `models.py:1193` | `ParsedType` `:80` | to build (one class per kind) |
| VI properties, health, class context | `NetlistModule.properties`, `health`, `class_context` `:1603-1616` (carried to JSON only) | `VIContext.properties`, `health` `graph/models.py:1295-1298`; `ClassHierarchyInfo` `:1433` | `ParsedVI.file_metadata` `:1380` (a dict) | to build |
| Dependencies and their stored paths | `NetlistDependency` `:1525` (kind, qualified name, stored path, missing, found, interface, pattern) | `dependency_path` `graph/dependency_path.py`; `VINode.callee_key` `graph/models.py:147` | `ParsedDependencyRef` `parser/models.py:554` (raw tokens) | to build |
| Problems on a VI | missing (only `SavedTag.undecoded`, `netlist_json.py:708`) | `LoadProblemsMixin.record_problem` `graph/load_problems.py:235` (on the node, not on `VIContext`) | missing | to build |
| Events and their names | `NetlistEvent` `netlist_events.py:78` (type code, lock flag) | `EventStructureNode` `graph/models.py:488` | `ParsedEventStructure` `:484` | to build |
| Project (many VIs, calls linked) | missing | `InMemoryVIGraph` `graph/core.py:181` (`list_vis`, `callee_key`, `owns` edges) | missing (one VI) | to build |

What the table shows:

- `ParsedVI` is one file's raw parse. It holds no resolved callee, no resolved dependency path, no problem and no project; its layout is present only when asked for (`parser/models.py:1371-1374`). It is the input of the graph, not a view of the VI.
- The graph holds every part and the project, but as a multi-graph of nodes and edges: node ids are VI-qualified, containment is a `children` list plus a `parent` field, wires are edges. A graph node holds state that is not the VI's (`var_name` "set during codegen", `models.py:1194`). A document that dumped graph nodes would hand the reader a graph to assemble, and would not fix the types (`LVType` is the same flat bag).
- The netlist model is already one VI as one tree: each sink terminal holds its source, structures hold their frames, a dependency holds its stored path. It is what lvnet writes and `lvnet_reconstruct` rebuilds, so the lossless gate exists for it (`netlist-language.md` §18). Its gaps are in the table: no problems, no project, constants copied onto wire ends, no front-panel layout (excluded for lvnet by §11.3), and text in the model (below).

**Stage 1 of `fix/json-native-values` (`144f794f..cb0b7aed`, "the netlist model holds data, no lvnet text") is still needed on main.** Text the model holds today, each read on main `f7fd5b0d`:

- Six text wrappers whose only job is to print as lvnet text: `TypeText`, `PositionList`, `NameText`, `UidText`, `HandleText`, `ValueText` (`netlist_models.py:288-312`), used in the settings classes (`:633`, `:641`, `:676`, `:677`).
- A type held beside its `LVType` as a text label: `NetlistTerminalBinding.type` `:180`, `NetlistOutput.type` `:242`, `NetlistFrame.value` `:924`, `DefaultValue.type_descriptor` `:975`, `TunnelType.label` `:984`, `NetlistConstant.type` `:1255` and `terse_type` `:1261`, `BoundaryOutput.type_descriptor` `:1331`, `NetlistBoundaryInput.type_descriptor` `:1359`, `ConnectorPaneTerminal.type` `:1381`.
- Value text in `SavedTag.type_text()` / `value_text()` (`models.py:235-241`, written into JSON at `netlist_json.py:706-707`).

The five commits do not apply to main unchanged: `git merge-tree` of `cb0b7aed` onto `f7fd5b0d` conflicts in `graph/netlist_build.py`, `graph/netlist_models.py`, `graph/render_lvnet.py` and `tests/test_lvnet_structure_syntax.py` (78 commits separate the base `58bed4f7` from main). The work is the same; it is redone on main's code.

**Recommendation: the netlist model is the VI model, rebuilt as pydantic.** `NetlistModule` and the classes under it become pydantic models in the same builder seam; `build_netlist_from_graph` fills them (it is the one graph-to-model step), and both writers dump or print the same object. Reasons, from the goals:

1. *One model, no translation* (goal "a direct dump"): the netlist model is the one whose shape is a tree of the VI's own parts. The graph is a store; `ParsedVI` is an input; a fourth model beside the netlist model would be a second holder of the same VI that lvnet, the diff and the lossless check would have to be kept equal to (`ARCHITECTURE.md:481`, the CORE DIRECTIVE against parallel structures).
2. *Lossless is already a gate here*: the netlist model has a text writer, a text reader and a field-by-field comparison (`graph/netlist_compare.py`). JSON adds a second reader to the same model; it does not start a new proof.
3. *Same words*: the model's kinds, settings and terminals are lvnet's, which is what goal "LabVIEW's words" asks.

What the rebuild changes in the model, each a consequence of §6 and not a choice of convenience: types become a tagged union with one class per kind (`LVType` stays the parser's and the graph's type; the builder makes the model's `Type` from it, once, where it makes every other field), values are typed JSON values, text fields and wrappers are removed, every constant is a body item referenced by uid, and the model gains `problems`, `dependencies` of a project and the front-panel facts §6.2 lists. This is the largest change in the plan; decision 6 asks for the maintainer's yes on it by name.

**Placement (a few lines, for approval).** The model lives in a new package `src/lvkit/vi_model/` (`types.py`, `values.py`, `nodes.py`, `structures.py`, `document.py`, `project.py`), because `graph/netlist_models.py` is already 1,639 lines. The builder stays `graph/netlist_build.py`'s seam. The schema is written by `scripts/write_schemas.py` into `docs/reference/schemas/` and a test regenerates it and compares. One writer: the dump of the model; `netlist_to_dict` and `typedef_to_dict` are not part of the implementation.

## 5. Conventions every construct follows

Each rule applies to the whole class it names. A form that breaks one is a defect in that form.

**Keys.** Every key lvkit writes is a snake_case identifier equal to its model field (`label_visible`, `primitive_id`, `front_panel`); a closed set per object (the schema sets `additionalProperties: false`); one spelling per concept across the whole document (§8, the word census). Maintainer, 2026-12-09: "Yes" to equal-to-field keys, so no alias and `obj.key` works.

**Two namespaces, never mixed.** An object's keys are either lvkit's (above) or names the VI or the file stores, and the two never share an object:
- a cluster value's field keys, a Variant's attribute names, and a stored field of the file (`stored_fields`, §6.7) are the user's or the file's names, written as they are (never case-changed);
- an object that holds them holds nothing else. A cluster value is `{"status": true, "code": 2}` with no lvkit key beside the fields; a class value keeps its fields under `fields`; a Variant keeps its attributes under `attributes`.

**Words.** A word value (a node kind, a structure kind, a requirement, a direction) is lvnet's word as lvnet writes it: lowercase, multi-word values hyphenated (`case-structure`, `shift-register`, `if-true`, `latch-when-released`). A type word is lvnet's type word as written (`I32`, `Cluster`, `TypeDef`, `QueueRefnum`), because lvnet casing is by role, not by origin (`netlist-language.md` §2.2). `true` and `false` are JSON booleans wherever a setting or a value is a Boolean, never `"True"` (maintainer, 2026-12-03: "why would we use "True" for a bool instead of how a bool is stored in json?"). A direction is `in` or `out`.

**Absent key means the default.** A key is written when its value differs from the model's default for it, and a reader treats an absent key as that default. A key is never `null` to say "none": the key is left out. The only `null`s are a value that is Not a Refnum and the empty place of an undecoded part (§6.14), and each is told apart by the `undecoded` list. The default of every optional key is written in its schema `description`. (lvnet leaves a setting at its default unwritten for the same reason, `netlist-language.md` §11.4, "Not written when".)

**Identity.** A uid is the string of digits LabVIEW stores (`"2050"`), unique inside one VI, written by its owner as `uid` and referred to by that same word. A reference names what it points at beside its id: a node's `name`, a control's `label`, a callee's `identity`. A terminal is told by its `index` on its node (the connector pane slot for a control). Ids are VI-local; nothing across VIs is an id (§6.15 uses paths).

**Paths.** A VI's own `path` is its label by the one rule (`RunSettings.label`, `run_report.py:316`: the installation path its callers recorded, else the path below a library folder, else the path from its project folder, an `.llb` member by its archive; "never an absolute path"). A dependency's `path` is the path the VI records for it, as LabVIEW stores it (`./B.vi`, `../shared/X.vi`, `<vilib>/…`), and a dependency lvkit did not find keeps that stored path with `missing: true` (`CLAUDE.md:94-98`). No document holds a machine path: a path outside the project and every library folder is `external/<its project folder's name>/…` (`project_folders.outside_place`, `ARCHITECTURE.md:107`).

**Numbers.** A JSON number is the value's exact decimal: integers are written in full (a U64 above 2^53 is a JSON integer, and a reader that needs it exact parses integers as integers), a floating-point value with the fewest digits that read back at its type's width, an extended-precision value with all its digits (`0.0009999999999999999999584953855845393`). A reader that needs an extended value exact parses numbers as decimals. A value no JSON number can hold is the string `"NaN"`, `"Infinity"` or `"-Infinity"`, told from a String by the number type beside it.

**Undecoded.** A part lvkit cannot read is listed, never invented: §6.14.

**Size.** A document is not written to be short; it is written to be complete in verbose and to be the whole dataflow program in terse. A rule that makes a document larger is justified by a loss it prevents.

## 6. One rule per construct

Each subsection gives the shape, its keys and, from real output, today's and the proposed form. "Today" is the writer on main (`graph/netlist_json.py`); lvnet verbose is shown where it states the same fact. The example VIs: `Classes/TestCase/run.vi` of JKI VI Tester (the main example, VI 31), `Project Item Info - Cluster__… .ctl` (a typedef), `TestCase.lvclass`, `Graphical Test Runner - Main UI - .vi` (an Event Structure, VI 33), `Kill Service.vi` of measurement-plugin-labview (an Express VI), `WaveformAveraging.vi` of picosdk-ni-labview-examples (a Feedback Node and arrays), and `Coerce I32 to Variant Intger.vi` of JSONtext (a Variant and a typedef enum).

### 6.1 The document and its envelope

Every document is one object. These keys are in every document, whatever its `document` word:

| Key | Value | Mode |
|---|---|---|
| `schema_version` | `"<major>.<minor>"`, PROPOSED (decision 1) | both |
| `document` | `vi`, `control`, `class`, `library`, `project` (lvnet's section words: `vi`, `control-file`) | both |
| `status` | `Complete`, `Partial` or `Stopped` (`RunReport.outcome`, `run_report.py:400`) | both |
| `problems` | the run's problems (§6.14); `[]` when none | both |

A `vi` document then has `name`, `path`, `description`, `language`, `text_encoding` (verbose), `connector_pattern` (verbose), `front_panel`, `block_diagram`, `dependencies`, `properties`, `health`, `class_context`, `tags`.

Today (`Classes/TestCase/run.vi`, `describe --format json -v`):

```
{
  "vi": "/home/ryanf/repos/lvkit/.lvkit/cache/samples/JKI-VI-Tester/source/Classes/TestCase/run.vi",
  "connector_pane": {"pattern": 4815, "terminals": […]},
  "inputs": […], "outputs": […], "components": […], "body": […],
  "properties": {…}, "health": {…}, "class_context": {…},
  "front_panel_labels": […], "language": 0, "dependencies": […]
}
```

Proposed:

```
{
  "schema_version": "1.0",
  "document": "vi",
  "name": "TestCase.lvclass:run.vi",
  "path": "Classes/TestCase/run.vi",
  "language": 0,
  "text_encoding": "cp1252",
  "connector_pattern": 4815,
  "front_panel": {…},
  "block_diagram": {…},
  "dependencies": […],
  "properties": {…}, "health": {…}, "class_context": {…},
  "status": "Complete",
  "problems": []
}
```

Why: today's `vi` is a machine path (the writer puts the graph key into it, `graph/netlist_json.py:597`, `NetlistModule.vi_name` from `cli.py:1464`), which `CLAUDE.md:94` and the maintainer's "never a machine path" forbid; lvnet's `vi` line writes the qualified name (`vi 'TestCase.lvclass:run.vi'`). `name` is that qualified name and `path` is the label. `inputs`, `outputs` and `connector_pane.terminals` hold the same controls three times today; they are one list, `front_panel.controls` (§6.2). `components` is not carried (§3). `status` and `problems` are written by `describe --format json` too: today `cli.py:1467` prints the dictionary alone, while the MCP tool adds them (`mcp/server/problems.py:35`), against "`--format json` gives the same list" (`CLAUDE.md:89`).

### 6.2 Connector pane and front panel

`front_panel` holds `controls` (every control and indicator, on the connector pane or not), `panes` (a pane an event names) and `free_labels`. A control's key set:

| Key | Meaning |
|---|---|
| `uid` | the control's object uid on the front panel (lvnet's `#u`) |
| `label` | the control's label: the identity a diagram wire names |
| `direction` | `in` for a control, `out` for an indicator |
| `index` | the connector pane slot; absent for a control off the pane |
| `requirement` | `required`, `recommended`, `optional`, `dynamic-dispatch` (lvnet §5 writes the same words); terse writes only the word `required` |
| `type` | the control's type (§6.3) |
| `default` | the saved default value; absent when it is the type's default (§6.6) |
| `caption`, `caption_visible`, `unit_label`, `unit_label_visible`, `starts_hidden`, `disabled`, `mechanical_action` | settings of lvnet §11.4, each written when not its default |
| `class`, `element_class`, `stored_class`, `element_stored_class` | the VI Server class word (`Boolean`, `Cluster`, `Array`, …) and the stored front-panel class (`udClassDDO`); `class` is written where lvnet's terse writes it (`netlist-language.md` §3) and the stored forms are verbose |
| `terminal` | the block-diagram terminal's uid (verbose) |
| `description` | the text typed in the control's Description box (verbose) |
| `source` | an indicator's driving wire (§6.8); absent for a control or an undriven indicator |

Today (`run.vi`, verbose, one pane terminal; `…` is the 13-key `lv_type` object):

```
{"name": "TestCase in", "type": "TestCase.lvclass", "direction": "input", "index": 11,
 "required": true, "default": "Class{'TestCase.lvclass'}()",
 "caption": null, "caption_visible": false, "unit_label": null, "unit_label_visible": false,
 "starts_hidden": false, "enable_state": 0, "mechanical_action": 0,
 "wiring_rule": "required", "stored_class": "udClassDDO",
 "front_panel_uid": "215", "block_diagram_uid": "218", "lv_type": {…}}
```

lvnet verbose, the same fact:

```
in 'TestCase in'#215@11 : Class{'TestCase.lvclass'} required with (stored-class='udClassDDO', terminal=#218)
```

Proposed:

```
{"uid": "215", "label": "TestCase in", "direction": "in", "index": 11,
 "requirement": "required", "type": {"kind": "Class", "name": "TestCase.lvclass"},
 "stored_class": "udClassDDO", "terminal": "218"}
```

Why each change: `name` becomes `label` (the control's label is not the terminal's name); `type: "TestCase.lvclass"` was a display string and `lv_type` the data, so the type is one object; `required` and `wiring_rule` are two spellings of one fact; `default` is the text `Class{'TestCase.lvclass'}()`, which is the class's own default and so is absent; `caption: null` and the other always-null keys are left out (§5; the survey in `schema_review.md` §5 found each written null on every control). `front_panel_uid` and `block_diagram_uid` are `uid` and `terminal`: one word each.

A free label is `{"uid": "1365", "text": "JKI VI Tester for LabVIEW\n…"}` (today the same under `front_panel_labels`, `netlist_json.py:698`). A pane is `{"uid": …, "label": …}` (today `panes`, `netlist_json.py:696`).

The layout of the panel (bounds, fonts, colours, the tree of splitters) is appearance and is not carried, as lvnet leaves it out (`netlist-language.md` §11.3); the renderer reads it from the graph (`ARCHITECTURE.md:193`).

### 6.3 Types

A type is one object: `kind` (lvnet's type word) plus the parts lvnet writes inside that word's braces, each part its own key. The model has one class per kind, so the schema says which keys a kind may have. The closed list (`netlist-language.md` §10.2) as keys:

| `kind` | Keys besides `kind` |
|---|---|
| `I8` `I16` `I32` `I64` `U8` `U16` `U32` `U64`, `SGL` `DBL` `EXT`, `CSG` `CDB` `CXT` | `unit`, a string in NI's unit syntax (`"m"`, `"m s^-1"`), on floating-point and complex numbers |
| `Boolean` `String` `Path` `Variant` `Picture` `Void` `Error` `LabVIEWObject` `TimeStamp` `SubString` | none |
| `Waveform` | `element` (the number type) |
| `DigitalWaveform` `DigitalData` `DynamicData` | none |
| `Array` `SubArray` | `element`, `dimensions` (when more than 1), `dimension_sizes` (each an integer or `"variable"`), `element_default` (a value of the element type) |
| `Cluster` | `fields`: `[{"key", "index", "label"?, "type"}]` |
| `Enum` `Ring` | `representation` (`U8`, `U16`, `U32`), `items`: `[{"name", "value", "disabled"?}]` |
| `Set` | `element` |
| `Map` | `key`, `value` (each a type) |
| `FixedPoint` | `signed`, `word_length`, `integer_length` (the stored format) |
| `TypeDef` `Class` | `name` (the identity); its path is the dependency's (§6.12) |
| `QueueRefnum` `NotifierRefnum` `DataLogFileRefnum` `DataValueRefnum` | `element` |
| `VIServerRefnum` | `class` (NI's class word: `VI`, `Application`, `Boolean`, `MCListbox`, …), `value` (a type, on strict references), `connector_pane` (the terminals of §6.12, on strict VI references) |
| `UserEventRefnum` | `name` (the event name), `element` |
| `EventRegistrationRefnum` | `rows`: `[{"name": […], "event", "type"}]` |
| `VISAResourceNameRefnum` `IVIRefnum` `UserDefinedTagRefnum` `UserDefinedRefnum` `UserDefinedTagFltRefnum` | `stored_class`, `io_name` (`{"tag_kind": "daqmx-task-name", "name"?}`), `type_name` |
| `DotNetRefnum` | `class` (the .NET class name) |
| `Refnum` | `stored_kind`, `element`, for a reference lvkit cannot name |
| `OccurrenceRefnum` `MenuRefnum` `DataSocketRefnum` `ByteStreamFileRefnum` `TCPNetworkConnectionRefnum` `UDPNetworkConnectionRefnum` `IrDANetworkConnectionRefnum` `BluetoothNetworkConnectionRefnum` `AutomationRefnum` `EventCallbackRefnum` `IMAQSessionRefnum` `TDMSFileRefnum` | none |
| a stored kind NI does not name (`AlignmentMarker`, `Block`, `Pointer`, …) | none |

A cluster field's `key` is the key a value of this cluster uses for it: its label when that label is unique in the cluster, not blank and not starting with `@`; otherwise `@<index>` (lvnet's own index mark, `netlist-language.md` §2.2). `index` is the field's position. A type lvkit could not read is `null` where it stands, and its owner lists it in `undecoded` (§6.14).

Today (`Coerce I32 to Variant Intger.vi`, the control `Default in : Variant`, verbose; 13 keys, 11 of them null):

```
"lv_type": {"kind": "primitive", "underlying_type": "LVVariant", "ref_type": null,
            "classname": null, "values": null, "fields": null, "element_type": null,
            "dimensions": null, "typedef_path": null, "typedef_name": null,
            "description": null, "measure_flavor": null, "user_event_name": null}
```

Beside it the same writer gives `"type": "[DBL]"` for `Array{DBL}` (`WaveformAveraging.vi`, pane terminal `Array Input`) and `"type": "Event Registration refnum{User Event refnum{Exit: TF}}"` for the `dynamic` terminal of VI 33's Event Structure: display text that is neither lvnet's nor parseable.

Proposed (`Array Input : Array{DBL}`; the typedef `Data Type.ctl`; an error cluster):

```
{"kind": "Array", "element": {"kind": "DBL"}}
{"kind": "TypeDef", "name": "NI_Data Type.lvlib:Data Type.ctl"}
{"kind": "Error"}
```

`Error` is the opaque error cluster when its fields are labelled exactly `status`, `code`, `source`; a cluster that labels them otherwise is a `Cluster` (`netlist-language.md` §10.2).

**The type of a control and the type on its wire.** A ring control has the type `Ring{…}` and the wire out of it has its number type (`netlist-language.md` §10.2: "a ring's items belong to the control"). The model holds both, and each terminal writes its own.

### 6.4 Named types: where a typedef's structure is written

A `TypeDef` or `Class` type is written as `{"kind": "TypeDef", "name": …}` where it is used. Its structure is written once, in the document's `types`, a list of `{"name", "status"?, "type"}` (the definition, one level: a named part inside it is a `TypeDef` use), sorted by name, as lvnet's `types:` section is (`netlist-language.md` §10.2). An anonymous composite (a `Cluster` or `Enum` that is not a typedef) is written inline where it is used.

This is the form this page recommends. It contradicts the settled "types inline at each use" and the statement in `netlist-language.md:774` that repetition "costs nothing"; decision 3 gives the measure (inline types are 60 percent of `run.vi`'s verbose JSON and 92 percent of one DCAF VI's).

Today the enum behind `Type` in `Coerce I32 to Variant Intger.vi` is stated once by lvnet,

```
type 'NI_Data Type.lvlib:Data Type.ctl' : Enum{U8, 'Invalid Type', 'Void', 'I8', 'I16', 'I32', 'I64', …}
```

and by JSON in full inside every terminal that has the type.

### 6.5 Values

A value is native JSON, shaped by its type, which is always beside it (a terminal's, a constant's or a control's `type`). The closed list (`netlist-language.md` §10.3):

| Type | JSON value | Example |
|---|---|---|
| `Boolean` | `true`, `false` | `true` |
| integers | a JSON integer | `100` |
| floating-point, extended | a JSON number (§5); `"NaN"`, `"Infinity"`, `"-Infinity"` | `5.0`, `"NaN"` |
| complex | `{"x": …, "y": …}` (NI's x and y of x + iy) | `{"x": 1.5, "y": -2.0}` |
| fixed-point | a JSON number: the exact decimal | `0.75` |
| `String` | a JSON string; a string whose bytes do not decode in the VI's text encoding is `{"bytes": "<base64>"}` | `"Aborting ..."` |
| `Path` | `{"kind": "absolute" or "relative" or "not-a-path", "components": […]}`; a stored empty component (a step up) is `".."`; the empty path is `{"kind": "relative", "components": []}` | `{"kind": "relative", "components": ["resource", "JKI", "VI Tester"]}` |
| `TimeStamp` | an ISO 8601 UTC string with as many fraction digits as the stored fraction needs | `"1904-01-01T00:00:00Z"` |
| `Enum` | the item's name; the integer when the number is no item, or when two items of the type share a name (decision 5) | `"setUp"` |
| `Ring` | the integer | `2` |
| `Array` | a JSON array, one level per dimension; an empty array whose stored sizes are not all 0 is `{"dimension_sizes": [0, 3]}` | `[]` |
| `Cluster` | an object keyed by each field's `key` (§6.3); a field at its type's default is left out when the type is known, as lvnet leaves it out | `{"horizontal": "center"}` |
| `Error` | the cluster object `{"status", "code", "source"}` | `{"status": true, "code": 2, "source": "x"}` |
| a class object | `{"class": "<the object's own class>", "fields": {…}}` (a child of the wire's class on a `LabVIEWObject` wire) | `{"class": "TestResult.lvclass", "fields": {}}` |
| `Variant` | `{"type": <type>, "value": <value>, "attributes": {"<name>": <Variant>, …}}`, each key present only when set; the empty Variant is `{}` | `{"type": {"kind": "I32"}, "value": 5}` |
| `Waveform` | `{"t0": <TimeStamp>, "dt": <number>, "y": […], "attributes": {…}}` | `{"dt": 1.1, "y": [1.0, 2.0]}` |
| `Picture` | `{"operations": [{"code": 29, "bytes": "<base64>"}, …]}` | |
| `Set` | an array of values | |
| `Map` | an array of `{"key": …, "value": …}` | |
| a refnum | `null` for Not a Refnum | `null` |

Real values of the corpus, as lvnet verbose writes them and as the JSON writes them. The first five are in the example VIs (`Graphical Test Runner - Main UI - .vi`, `run.vi`, `Create Bar Graph.vi`); no example VI holds a Variant or a waveform constant, so the waveform is the test fixture's value (`tests/test_lvnet_values.py:532`).

```
lvnet  Path("resource/JKI/VI Tester")                  JSON  {"kind": "relative", "components": ["resource", "JKI", "VI Tester"]}
lvnet  TimeStamp("1904-01-01T00:00:00Z")               JSON  "1904-01-01T00:00:00Z"
lvnet  0 'setUp'                                       JSON  "setUp"
lvnet  Cluster('horizontal'=1 'center')                JSON  {"horizontal": "center"}
lvnet  Class{'TestResult.lvclass'}()                   JSON  {"class": "TestResult.lvclass", "fields": {}}
lvnet  Waveform{DBL}('dt'=1.1, 'Y'=[1.0, 2.0])         JSON  {"dt": 1.1, "y": [1.0, 2.0]}
```

Today's JSON holds none of these as data: a constant's value is lvnet text inside a wire's `terminal` string. Today, `run.vi`'s `Equal?` node input `x` (a class constant) and `WaveformAveraging.vi`'s Feedback Node initial value `-1`:

```
"net": {"node": null, "terminal": "Class{'TestResult.lvclass'}()", "occurrence": null, "bare": "Class{'TestResult.lvclass'}()"}
"initial_value": {"node": null, "terminal": "-1", "occurrence": null, "bare": "-1"}
```

The key `y` is lvkit's key for LabVIEW's waveform component Y (snake_case, §5); `t0` and `dt` are NI's names as they are.

### 6.6 Defaults

An input, a tunnel or a control holds a default when nothing is wired. One rule: the key `default` holds a value of the terminal's type, written as §6.5 writes a value; `default_behavior` holds NI's documented text when the callee documents a behaviour instead of a value; both are absent when the default is the type's own (a class control, a plain number). A default lvkit cannot read is an `undecoded` entry with path `["default"]` (§6.14), never the string `?`.

Today (`run.vi`, a pane terminal; `docs/reference/describe.md:84` documents a `default_is_type_default` key the writer does not emit):

```
"default": "Class{'TestCase.lvclass'}()"
```

Proposed: no `default` key (it is the class's own default). A value, from lvnet's `in timeout : I32 unwired ; default -1` of an Event Structure:

```
{"terminal": "timeout", "direction": "in", "type": {"kind": "I32"}, "default": -1}
```

### 6.7 Nodes

`block_diagram.nodes` lists the diagram's top-level nodes, in the order lvnet writes them; a structure's frames list theirs. A node is one object whose `kind` is lvnet's node word (`netlist-language.md` §7, closed): `subvi`, `express-vi`, `function`, `property-node`, `invoke-node`, `local-variable`, `global-variable`, `shared-variable`, `vi-server-reference`, `call-library`, `event-data-node`, `event-filter-node`, `formula-node`, `expression-node`, `border-node`, `free-label`, `feedback-node`, `constant`, `terminal` (a front-panel terminal inside a structure, §8.4 of lvnet), and the structure words of §6.10. A node holds only the keys its kind uses (one class per kind):

| Key | Meaning | Kinds |
|---|---|---|
| `uid` | the node's uid | all |
| `name` | the name lvnet writes in the quoted slot: the file name of a `subvi`, NI's name of a `function`, the C function of a `call-library`, the stored method of an `invoke-node` | those kinds |
| `identity` | the callee's identity, as the dependency names it (§6.12) | `subvi`, `express-vi` |
| `label`, `label_visible`, `caption` | the node's label (shown or hidden) and caption | all, when set |
| `terminals` | the node's terminals (§6.8), in the order lvnet writes their lines | all with terminals |
| `settings` | the settings of `netlist-language.md` §11.4 for this kind, each by its name with `-` written `_`, each value its JSON type, each written when not its default | all |
| `text` | the formula | `formula-node`, `expression-node` |
| `description` | the text of the node's description, when the VI stores one for this node (verbose) | all |

The settings of a kind are lvnet's closed list for it: `primitive_id`, `mode`, `unit_label`, `polymorphic`, `pattern`, `configuration`, `library`, `library_name`, `convention`, `thread`, `role`, `side`, `pair`, `method_code`, `object_method_id`, `property_code`, `class_type`, `stored_class`, `dotnet_type`, `regular_expression`, `convert_eol`, … (the full list is the table of §11.4; the schema lists each kind's). Four settings of lvnet are renamed so one word means one thing: a node's target reference (`object=front-panel::'x'`, `object=this-vi`, `object='<VI>'`, on a Property Node, an Invoke Node, a VI Server reference) is `target`, a reference object (§6.8); the two position lists that share the word `object` and `rows` (`object=[@0]`, `rows=[@1]` on Unbundle By Name, border nodes and event data nodes) are `object_terminals` and `row_terminals`, arrays of terminal indices. A setting of lvnet with the value `?` (not known) is left out and listed in `undecoded`.

Today (`run.vi`, the call `Get LVClass Name from TD.vi`; `…` is a 13-key `lv_type`, and `net` is a four-key object):

```
{"kind": "instance", "uid": "2050", "name": "Get LVClass Name from TD.vi",
 "qualified_name": "VITesterUtilities.lvlib:Get LVClass Name from TD.vi", "occurrence": null,
 "settings": {"polymorphic": null, "pattern": 4815, "label": "Get LVClass Name from TD.vi",
              "label-visible": false, "caption": null},
 "object": null, "method": null, "properties": [],
 "inputs": [{"terminal": "error in", "net": {"node": null, "terminal": "case-structure#139.selector", …},
             "inverted": false, "lv_type": {…}}, …],
 "outputs": [{"node": "Get LVClass Name from TD.vi", "terminal": "error out", "occurrence": null,
              "bare": "error out", "lv_type": {…}}, …]}
```

lvnet verbose, the same call:

```
subvi 'Get LVClass Name from TD.vi'#2050 : 'VITesterUtilities.lvlib:Get LVClass Name from TD.vi' with (label="Get LVClass Name from TD.vi", label-visible=False):
  out 'error out'@0 : Error
  out 'LVClass Name'@2 : String
  in 'error in'@8 : Error = case-structure#139::selector
  in 'Variant'@10 : Variant = case-structure#139::in0
```

Proposed:

```
{"kind": "subvi", "uid": "2050", "name": "Get LVClass Name from TD.vi",
 "identity": "VITesterUtilities.lvlib:Get LVClass Name from TD.vi",
 "label": "Get LVClass Name from TD.vi", "label_visible": false,
 "terminals": [
   {"index": 0, "name": "error out", "direction": "out", "type": {"kind": "Error"}},
   {"index": 2, "name": "LVClass Name", "direction": "out", "type": {"kind": "String"}},
   {"index": 8, "name": "error in", "direction": "in", "type": {"kind": "Error"},
    "source": {"kind": "structure", "structure": "139", "structure_kind": "case-structure", "terminal": "selector"}},
   {"index": 10, "name": "Variant", "direction": "in", "type": {"kind": "Variant"},
    "source": {"kind": "structure", "structure": "139", "structure_kind": "case-structure", "terminal": "in", "ordinal": 0}}]}
```

What changes: `kind: "instance"` is lvnet's `subvi` (an Express VI call, today also `"instance"`, is `express-vi`); `qualified_name` is `identity` (one word with the dependency's); `occurrence` and `bare` were counters lvnet uses to disambiguate printed names and have no data meaning; `object`, `method`, `properties` were written null or empty on a node that has none, and are keys of the kinds that use them; each terminal's own entry carries its `index` and its type once (today an input names its terminal by name only).

An **Express VI** call is `express-vi`. Its `configuration` setting is today the text `Cluster('Auto Reset'=True, 'Time Target (s)'=5.0)` (`Kill Service.vi`, node 1100); lvnet writes each value without its type and cannot read it back without the callee's. The JSON states the configuration as data with its types: `{"controls": [{"label": "Auto Reset", "type": {"kind": "Boolean"}, "value": true}, {"label": "Time Target (s)", "type": {"kind": "DBL"}, "value": 5.0}]}`. This closes one of the two lvnet losses found (§9, item C9); the lvnet form is a separate change.

### 6.8 Terminals and sources

A terminal of a node, structure or control is an object:

| Key | Meaning |
|---|---|
| `index` | the terminal's index on its node (absent on a structure's border terminal, which has `terminal`/`ordinal`) |
| `name` | the terminal's name |
| `path` | the cluster-level names down to a nested Bundle or Unbundle By Name element (an array of names; absent for any other terminal) |
| `direction` | `in` or `out` |
| `type` | the terminal's own type (§6.3) |
| `source` | what the wire into this terminal comes from: a reference (below); absent for an unwired input, a hidden terminal and an output |
| `default`, `default_behavior` | what an unwired input holds (§6.6) |
| `inverted` | the Not bubble of a Compound Arithmetic input |
| `hidden` | the terminal is hidden (verbose) |
| `description` | the wire's description (verbose) |
| `settings` | `constant`-style settings of lvnet that belong to the terminal (`class`, `element_class`, `dotnet_type`; verbose) |

A wire is the pair of a `source` and the sink terminal that holds it: LabVIEW's wire joins one source terminal to one or more sinks, and each sink holds the one source, so a fan-out is several sinks naming one source and nothing names a wire (lvnet's `sink = source`, `netlist-language.md` §4). A **reference** names a source; its `kind` is one of four words:

| `kind` | Keys | Names |
|---|---|---|
| `node` | `node` (uid), `name`, `terminal` (the terminal's name), `index` | a terminal of a node of this VI. A node with one output (a constant, a Feedback Node's value) has no `terminal` or `index`. |
| `structure` | `structure` (uid), `structure_kind`, `terminal`, `ordinal`, `direction`, `back` | a border terminal of a structure: `terminal` is lvnet's stem (`selector`, `N`, `P`, `condition`, `i`, `timing`, `timeout`, `dynamic`, `in`, `out`, `shift`, `shift-next`, `shift-out`, `shift-init`, `local`), `ordinal` its number (`in0` is `in` with `ordinal: 0`), `back` the stacked shift register's earlier element (`shift0-back2`) |
| `front-panel` | `name` (the label), `uid` | a control or indicator of this VI |
| `unresolved` | `node` (a name), `terminal` | a producer the VI names that the document does not hold (an `undecoded` entry of the VI says why) |

Today a source is four keys with lvnet text in `terminal` and a duplicate name in `bare`: `{"node": null, "terminal": "case-structure#139.selector", "occurrence": null, "bare": "case-structure#139.selector"}`, and the two-segment `.` where lvnet writes `::`. The proposed `{"kind": "structure", "structure": "139", "structure_kind": "case-structure", "terminal": "selector"}` has the structure's uid, its lvnet kind word and the stem of the id, each a plain value.

### 6.9 Constants

A constant is a node: `kind` `constant`, `uid`, `type`, `value` (§6.5), and when set `label`, `label_visible`, `unit_label`, `unit_label_visible`, `display_format` (the printf string the constant is shown with), `terminal` (verbose: the constant's terminal uid when it differs). A constant is written once, in the owner's node list (the diagram or the frame it sits in), and each sink it feeds names it as a `node` reference. Whether lvnet prints a constant inline or on a line of its own is how lvnet writes it, not a difference in the VI. Today's JSON drops a constant that has a line of its own (`graph/netlist_json.py:451-465`: "the JSON shape does not surface a constant") and copies an inline constant's value onto each wire that reads it, as text.

Today (`run.vi`, `Equal?`'s input `x`, constant 315; see §6.5 for the `net` text):

```
lvnet:  in 'x'@2 : Class{'TestResult.lvclass'} with (constant=#315, constant-label="result (None: Create New)") = Class{'TestResult.lvclass'}()
JSON:   "net": {"node": null, "terminal": "Class{'TestResult.lvclass'}()", …}
```

Proposed:

```
{"kind": "constant", "uid": "315", "label": "result (None: Create New)", "label_visible": false,
 "type": {"kind": "Class", "name": "TestResult.lvclass"},
 "value": {"class": "TestResult.lvclass", "fields": {}}}
```

and in the `Equal?` node's terminal `{"index": 2, "name": "x", "direction": "in", "type": {"kind": "Class", "name": "TestResult.lvclass"}, "source": {"kind": "node", "node": "315", "name": "result (None: Create New)"}}`.

### 6.10 Structures and frames

A structure is a node: `kind` is one of `case-structure`, `event-structure`, `while-loop`, `timed-loop`, `timed-sequence`, `for-loop`, `flat-sequence`, `stacked-sequence`, `diagram-disable`, `conditional-disable`, `type-specialization`, `in-place-element` (lvnet §8, closed). Keys: `uid`, `label`, `label_visible`, `settings` (`stop`, `parallel`, `parallel_instances`, `case_insensitive`, … §11.4), `terminals`, `frames`.

`terminals` are the structure's own border terminals, in the order lvnet declares them: each has `terminal` (the stem of §6.8), `ordinal`, `direction`, `type`, `source` for an input, and its own settings (`mode`: `indexing` or `concatenating`, `hidden`, `frame`, `depth` for a stacked shift register, `conditional`). A shift register is two terminals of one declaration: `{"terminal": "shift", "ordinal": 0, "type": …, "source": <the initializer>, "depth": n}`, read inside the body as the `shift` reference and written by the body's `shift-next` wire.

`frames` are the subdiagrams: one per case, event, sequence or disable frame, and exactly one, with no `label`, for a loop and an In Place Element. A frame is `{"label"?, "matches"?, "default"?, "error"?, "events"?, "nodes": […], "wires": […]}`. `wires` holds what the frame drives onto the structure's output terminals and a loop's `condition`, `shift-next` and stacked initializers: lvnet's Wire lines (`netlist-language.md` §8.2), each `{"sink": <a structure reference>, "source": <a reference>}`, a sink with no source (`out0 unwired`) written with no `source`.

Today (`Create Bar Graph.vi`, For Loop 44; the shift register is an entry of the scope's `outputs`, with a kind spelled `shift_register`):

```
{"kind": "scope", "uid": "44", "scope_kind": "for",
 "settings": {"stop": null, "parallel": false, "parallel-instances": null},
 "terminals": [{"net": "for-loop#44.N", "direction": "in", "type": "I32", "hidden": false, "source": {…},
                "mode": null, "conditional": false, "depth": 1, "frame": null, "initial_values_back": []}, …],
 "frames": [{"label": "", "value": "", "is_default": false, "active": false, "passthrough": true, "body": […]}],
 "outputs": [{"net": "for-loop#44.shift0", "kind": "shift_register", "next_value": {…}}]}
```

lvnet verbose:

```
for-loop#44:
  in N : I32 unwired
  out i : I32
  tunnel in0 : Array{DBL} with (mode=indexing) = front-panel::'values'
  shift-register shift0 : Picture with (constant=#811, constant-label="new picture") = Picture()
```

Proposed:

```
{"kind": "for-loop", "uid": "44",
 "terminals": [
   {"terminal": "N", "direction": "in", "type": {"kind": "I32"}},
   {"terminal": "i", "direction": "out", "type": {"kind": "I32"}},
   {"terminal": "in", "ordinal": 0, "direction": "in", "type": {"kind": "Array", "element": {"kind": "DBL"}},
    "mode": "indexing", "source": {"kind": "front-panel", "name": "values", "uid": "…"}},
   {"terminal": "shift", "ordinal": 0, "direction": "in", "type": {"kind": "Picture"},
    "source": {"kind": "node", "node": "811", "name": "new picture"}}],
 "frames": [{"nodes": […], "wires": [{"sink": {"kind": "structure", "structure": "44", "structure_kind": "for-loop", "terminal": "shift-next", "ordinal": 0}, "source": {…}}]}]}
```

What changes: `scope_kind: "for"` and the `kind: "scope"` wrapper become the one structure word `for-loop` (the settled lvnet word, `netlist-language.md` §8); `shift_register` (underscore) is a terminal of the loop in lvnet's hyphenated words; `net: "for-loop#44.N"` text is `terminal: "N"` with the structure's uid on the node it belongs to; a loop's one frame is a frame like any other (`label: ""` is absent); `active` (the case LabVIEW last displayed) is editor state, not carried (`netlist-language.md` §11.3); `passthrough` is a model field with no documented LabVIEW meaning, not carried until one is recorded (§9, item C8); `initial_values_back` becomes the stacked register's `depth` and its `shift-init` wires.

**Case selector values.** A `case-structure` frame's `matches` is the list of selector values and ranges that frame takes, each a value of the selector's type (§6.5) or a range `{"from": <value>, "to": <value>}` with either end absent when the range is open (`45..` is `{"from": 45}`); `default: true` marks the default frame. An error-cluster selector's frames say which case they are: `error: "no-error"` or `error: "error"`, with `codes` (ranges of error codes) when the frame lists some. The catch-all frame LabVIEW labels `Error ..` is `{"error": "error", "codes": [{}]}` (a range open on both ends), and a frame that stores status 1 alone is `{"error": "error"}`: the two are told apart (§9, item C9).

Today (`run.vi`, case structure 1906, selector String): `{"label": "\"TestCase.lvclass\"", "value": "\"TestCase.lvclass\"", "is_default": false, …}` and `{"label": "default", "value": "default", "is_default": true, …}`, with `"frame": "\"TestCase.lvclass\""` inside the tunnel's `cases` (lvnet's quotes inside a JSON string). Proposed: `{"matches": ["TestCase.lvclass"], "nodes": […], "wires": […]}` and `{"default": true, "nodes": […], "wires": […]}`.

### 6.11 Events

An Event Structure frame's `events` lists the events it handles, each:

| Key | Meaning |
|---|---|
| `source` | `{"kind": "this-application"}`, `{"kind": "this-vi"}`, `{"kind": "front-panel", "name", "uid"}`, `{"kind": "pane", "uid", "label"}`, or `{"kind": "dynamic", "row": ["Exit"], "index": 1}` (a registered event; `row` is the registration's name path) |
| `event` | the event's name (`Timeout`, `Value Change`, `User Event`) |
| `event_type` | the stored event type code, an unsigned integer (beside the name, so an event whose name lvkit does not know still has it) |
| `lock_front_panel` | Edit Events' lock, written when false |
| `stored_fields` | the stored bits lvkit does not decode, `{"regFlags": 260}` (names the file stores, §5) |

Today (VI 33, Event Structure 12153, frame 1):

```
{"source": {"kind": "RegisteredEventSource", "row": "Exit", "dyn_index": 1},
 "type_code": 1000, "lock_front_panel": true, "reg_flags_other": 0}
```

lvnet: `case event-structure#12153::dynamic.'Exit' 'User Event':`. Proposed:

```
{"source": {"kind": "dynamic", "row": ["Exit"], "index": 1}, "event": "User Event", "event_type": 1000}
```

`kind: "RegisteredEventSource"` is a class name; `type_code` is the number alone where lvnet gives the name; `reg_flags_other: 0` is a stored field written when it is zero.

### 6.12 Dependencies

`dependencies` lists what the VI calls or uses, in lvnet's `uses:` order. Each is `{"kind", "name", "path", …}`:

| Key | Meaning |
|---|---|
| `kind` | lvnet's word: `subvi`, `type-def`, `class`, `global`, `library`, `assembly` |
| `name` | the qualified name, the identity a node's `identity` and a type's `name` refer to |
| `path` | the path the VI records for it, in LabVIEW's stored form (§5) |
| `missing` | `true` when lvkit did not find the file (absent otherwise) |
| `status` | for a `type-def`, `strict-type-def` or `type-def` (the stored link kind) |
| `pattern` | the connector pane pattern id (a `subvi`) |
| `connector_pane` | the callee's terminals: `[{"index", "name", "direction", "type", "requirement"?}]` (verbose) |
| `type_specializations` | the specialisations a polymorphic callee holds (verbose) |
| `sha256` | only with `--dependency-hashes` |

Today (`run.vi`): `{"kind": "subVI", "name": "Get LVClass Name from TD.vi", "path": "../../Utilities/…", "interface": [{…, "lv_type": {…}}]}` with `kind` in the camel spellings `subVI`, `typedef`, `class` (`netlist_models.py:1448`). lvnet: `subvi 'X.vi' with (path="…", pattern=4810)`, `type-def 'Y.ctl' with (path="…", status=strict-type-def)`. Proposed: lvnet's words, `interface` named `connector_pane` (the one word for the pane, §6.2).

### 6.13 Class, library and typedef documents

A `.ctl` is a `document: "control"`: `name`, `path`, `status_kind` (`strict-type-def`, `type-def`, `auto-update`), `type` (the type with its structure, §6.4), `default`, and the `status` and `problems` of the envelope. Today it carries `path` (a machine path) and `"type": "cluster{Type, Name, Path}"` (display text), and the default as text (`"''"`, `"Path(\"/\")"`).

A `.lvclass` is `document: "class"`: `name`, `path`, `parent` (a class name, absent for the root), `private_data` (a `Cluster` type), `methods`: `[{"name", "scope", "static", "path", "must_override", "must_call_parent"}]` and the class's `members` where lvkit has them. `lvkit structure X.lvclass --json` writes this today with the keys `name, path, parent_class, private_data, methods[{name, scope, is_static, vi_path}]` (`cli.py:948`); `describe` rejects a class (exit 2), so the class has no other JSON. Proposed: the same fields under the shared envelope and words (`parent`, `static`, `path` relative to the document's folder as LabVIEW stores a member).

A `.lvlib` is `document: "library"`: `name`, `path`, `members`: `[{"kind", "name", "path", "scope"}]`.

### 6.14 Problems, `status` and what lvkit could not read

`problems` is the run's list, one record per problem, exactly the keys `Problem.to_json` writes (`run_report.py:181`): `vi`, `stage`, `kind`, `reason`, `node`, `detail`, `hint`, `code`, each written when set. A problem's `vi` is the label of §5. `status` is the run's `Complete`, `Partial` or `Stopped`. Every command's JSON carries both (CLAUDE.md, "One rule for problems"), so a document is never a bare answer.

`undecoded` is the one place a part lvkit could not read is named: an owner (a terminal, a constant, a setting set, a control) carries `undecoded: [{"path": [<keys and array indexes inside the owner>], "reason": "<one sentence>"}]`, and the place holds `null`. The reason is for a person or an AI finishing the decode; it carries the stored class and the byte count, never a guess. `undecoded` is the JSON for lvnet's `?` and for a problem that is about one value; a problem about a whole VI stays in `problems`.

Today a value lvkit could not read is the string `?` in a value's place (a Feedback Node `initializer-on`, an unknown default), and a type lvkit could not read has `"kind": "unknown"` beside a display string.

### 6.15 Project and the other commands

A `project` document is a manifest: `name`, `path` (the project folder's label), `files`: `[{"kind": "vi" or "control" or "class" or "library", "path", "name"}]`, `calls`: `[{"caller", "node", "callee", "missing"?}]` where `caller` is a file path, `node` the calling node's uid, and `callee` a project-relative path or the stored pseudo path (`<vilib>/…`); it embeds no VI document (decision 2). `diff`, `index`/`query`, `callers`/`callees`/`blast-radius` and `unresolved` take the envelope of §6.1, the words of §5 and the paths of §5; their bodies follow in a change of their own, each with its schema in `docs/reference/schemas/`. A diff's tree uses the document's model (`ARCHITECTURE.md:786`), so its entries name keys of this page.

## 7. Terse and verbose

Verbose is the whole VI and is lossless: loading it back gives an equal graph (§8). Terse is verbose minus the fields listed here, the same rule as lvnet (`netlist-language.md` §11.1): terse leaves out every key marked "verbose" in §6 (`description`, `terminal` uid of a control, `stored_class`, `hidden` terminals, `connector_pane` of a dependency, `language`, `text_encoding`, `connector_pattern`) and writes `requirement` only as `required`. A terse document is still a complete dataflow program: every terminal, source, constant, frame and type needed to run the VI is present. No key means two things in the two modes.

## 8. Checks the implementation must pass

1. **Schema.** `docs/reference/schemas/` holds one JSON Schema (Draft 2020-12) per document word, written by `scripts/write_schemas.py` from the model and compared by a test that regenerates them. `jsonschema` is a dev dependency. A test validates real output of every example VI of §6, terse and verbose, against its schema. Every field has a `description`, and each optional key's description names its default.
2. **Round trip.** The model's verbose JSON, loaded back, builds a model equal to the one written; compared by graph identity (uids, sources, types, values), not by position. A test runs it on the example VIs.
3. **Word census.** A test collects every word value and every key in the JSON of the example VIs and fails when one concept has two spellings (`subVI`/`subvi`, `required`/`wiring_rule`, `name`/`label` for one thing). The census list is written into the test.
4. **Keys.** Every lvkit key is snake_case (a regex over the schema); the only keys that are not are the user's or the file's (§5).
5. **No embedded syntax.** No non-user string value matches lvnet or Python text: `Variant(`, `Path(`, `Cluster{`, `Class{`, `#<digits>::`, `::` between a node and a terminal. A test scans the example VIs' output.
6. **Paths.** No document holds a path that starts with `/` or a drive letter.
7. **Every view.** A test per construct of §6 on a tiny diagram (as `tests/test_disable_graph.py` does) asserts the exact JSON, beside the lvnet text for the same fact.

## 9. Contradictions and findings

C1. **Types inline versus named once.** The settled rule (inline at each use) and `netlist-language.md` §10.2 (a named type written once in `types:`) disagree, and the size measure sides with the second (decision 3).

C2. **Enum value.** The handoff states "Enum = item name; 318 scanned, none repeats"; `schema_review.md` found repeated `<unknown>` item names. The rule in §6.5 uses the name when it is unique in the type and the integer otherwise (decision 5).

C3. **`netlist-language.md` §12 and the JSON bullets.** §12 (`:764-774`), `:897-898` and `:922` describe a JSON form this page replaces. §12 also names keys the writer does not write (`node_kind`, `handle`, `component`; `graph/netlist_json.py:566-700`). Replacing them needs the maintainer's yes by name (decision 6).

C4. **"Keep working" versus a new shape.** Today's shape cannot be kept by a writer of the model without a second writer (decision 4).

C5. **Machine paths.** `describe`'s `vi` and a `.ctl`'s `path` are machine paths (§6.1, §6.13); the rule of §5 closes them.

C6. **`describe --format json` has no `status` or `problems`** while the MCP tool has (`cli.py:1467`, `mcp/server/vi_tools.py:200`). §6.14 gives every document both.

C7. **`default_is_type_default`** is documented (`docs/reference/describe.md:84`) and not written. §6.6 makes an absent `default` mean it.

C8. **`passthrough`** on a frame is a model field (`netlist_models.py:934`) that no recorded LabVIEW meaning explains; it is left out until one is recorded.

C9. **Two lvnet verbose losses** are lossless in JSON by this page: an Express VI's `configuration` values carry no types in lvnet (§6.7), and an error case's "Error" frame and catch-all "Error .." frame are both written `error` (`parser/nodes/case.py:168-180`, `graph/op_walk.py:473-496`; §6.10). The lvnet forms are a separate change.

C10. **`ARCHITECTURE.md` line cites for lvnet are stale** (`render_lvnet.py:2309`, `lvnet_parse.py:2405`, `lvnet_reconstruct.py:1272` exceed the file lengths; the writer and builder moved to `graph/netlist_build.py:2902` and `graph/netlist_json.py:566`). They are corrected when the implementation lands.

## 10. Open items: decisions for the maintainer

Each item is a real conflict between recorded goals. Measures are from this session's dumps of the example VIs.

**1. Interchange contract: `schema_version` and a compatibility policy (PROPOSED goal a).**
- Options: (A) every document has `schema_version` `"<major>.<minor>"`; a minor adds optional keys only, a major changes or removes a key; the schema file for each version stays in `docs/reference/schemas/`; the reader of lvkit's own JSON refuses a newer major. (B) none: the schema is the contract and changes with the code.
- On `run.vi` both give the same body; A adds one line at its top. Both lossless.
- Recommend A: "Things that read JSON need to keep working" needs a way to say what changed.

**2. A project document (PROPOSED goal b).**
- Options: (A) none; (B) a manifest of files and calls (§6.15); (C) a project document that embeds each VI's document.
- On JKI VI Tester: (B) lists each VI once and each call once; (C) holds every VI whole (`run.vi` alone is 215,897 bytes verbose, the Main UI 2.3 MB).
- Recommend B. A and B lose nothing a VI document holds; C repeats it.

**3. Named types: written once, or inline at each use.**
- Options: (A) inline at every use (settled; `netlist-language.md:774`); (B) a typedef or class written once in `types`, referred to by `{"kind": "TypeDef", "name"}`, an anonymous composite inline.
- Measure (verbose JSON, share of bytes that are inline type objects): `run.vi` 60 percent of 215,897; Kill Service 32 percent of 91,684; Main UI 75 percent of 2,300,674; DCAF Runtime test 92 percent of 680,518. One typedef-expanded type is 86,669 bytes in one place of the last.
- Both are lossless (B holds the structure once). Recommend B: lvnet already does it (`types:`), and a reader of one terminal still gets its kind and name.

**4. Break or keep today's JSON.**
- Options: (A) the model's shape is the only shape and `schema_version` major 1 begins it; today's shape ends, with a migration table in the changelog; (B) keep a writer of today's shape beside the model.
- On `run.vi`, (A) removes `inputs`, `outputs`, `components`, `lv_type`'s 13 keys and the machine path; (B) keeps both and a second mechanism to maintain. A repository search finds no reader of `describe` JSON beyond tests, docs and agent skills.
- Both lossless as of today; A has one source of truth. Recommend A.

**5. The value of an Enum whose item names repeat.**
- Options: (A) always the integer; (B) the item name when unique in the type, else the integer; (C) always the name.
- On `Coerce I32 to Variant Intger.vi`'s `Type` enum (unique names) B writes `"I32"`; on a type with two `<unknown>` items B writes the integer. A reads back exactly but not by name; C cannot tell two `<unknown>` apart (loses).
- Recommend B.

**6. Approve the VI model and replace the netlist spec's JSON form.**
- The model: the netlist model rebuilt as pydantic in `src/lvkit/vi_model/` (§4), the builder at `graph/netlist_build.py` filling it, the JSON its dump; the schema written from it. `netlist-language.md` §12, `:897-898`, `:922` replaced by this page.
- Options: (A) approve; (B) keep the dataclass model and write the JSON by hand (today's writer) with schema checks added.
- (A) lets the schema, the writer and the loader come from one class per construct; (B) keeps the 4 text-holding fields (`netlist_models.py:180`, `:242`, `:1255`, `:1381`) that put syntax inside JSON strings. Both can be lossless; only (A) is checked by a loader.
- Recommend A. This also needs the maintainer's yes for §12 by name.
