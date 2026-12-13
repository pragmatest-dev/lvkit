# lvnet — the netlist language (design spec)

lvnet is the text form of a VI's graph: a generated, lossless, line-oriented description that people and AI agents read and that lvkit parses back into the same graph. `src/lvkit/graph/render_lvnet.py` produces it from the graph, `src/lvkit/graph/lvnet_parse.py` parses it, and `src/lvkit/graph/lvnet_reconstruct.py` rebuilds the model from the parse. `lvkit describe --format lvnet [-v]` and the MCP `read_vi` tool with `format="lvnet"` print it. Every rule below cites the code or the stored VI data that supports it; the reason for a rule follows the rule.

**Receipts.** `VI N` is sample VI N of the table in `lvnet-evidence/README.md`; `N.verbose.txt` / `N.terse.txt` is lvkit's `describe --format lvnet` output for it at the commit that README names. `EX/<root>/vi-<hash>` is that VI's folder in lvkit's extraction cache, and `BD XML :n`, `FP XML :n` and `vi.xml :n` are lines of its extracted XML (README). A bare `*.py` name is a tally script in `lvnet-evidence/`.

## 1. What it is, and why

**Inspired by netlists and hardware description languages**, because LabVIEW is dataflow: its nodes behave like asynchronous components connected by wires. When a construct needs syntax, look first at how netlists and HDLs (VHDL, Verilog, FIRRTL) express it: an unconnected port, a declared port type, a named net.

**Three goals decide every syntax choice** (maintainer, 2026-12-01):
- **Lossless**: verbose always reads back to the same graph; nothing the VI stores is dropped, and no form means two things. A token's kind is decided by its form, never by looking a word up.
- **Clear**: one read of one VI's text makes its logic understandable to a person and to an AI. Clarity is understanding, not verbosity (maintainer, 2026-12-05): something used more than once is defined once and named (`uses:`, `types:`), and a use refers to it by name. The test is "what does this read as" (maintainer, 2026-12-05): read aloud with the fixed meaning of each symbol (§2.3: `Word{…}` "a Word of …, with …", ` : ` "has type", `=` "takes the value of"), every form says something true and says one thing. A class followed by ` : I32` would read "the class has type I32", which is untrue; so a strict reference names its type: `VIServerRefnum{MCListbox, value : I32}`.
- **Consistent**: reuse an existing form and rule before adding one; the same concept is spelled the same way in every type and every structure, inside a cluster as on a terminal.
- **Terse and verbose are one syntax at two levels of information.** Verbose adds lines, settings and values; it never spells the same thing differently (§11).

A choice the goals justify is made, with its reason. Only a real conflict between goals is a fork.

LabVIEW dataflow is a schematic: nodes are parts, wires are nets, everything runs concurrently. The netlist represents it as connectivity (parts plus named wire ends), never as sequential assignments.

**Prior art: FIRRTL** ("Flexible Intermediate Representation for RTL", UC Berkeley / Chisel). lvnet borrows its structure: typed ports, node instances, connections, registers, `when`/`else` for case subdiagrams, primitive-operation nodes. It is written in 100% LabVIEW vocabulary; none of FIRRTL's words appear in the surface. The analogy is `VHDL : FIRRTL ≈ C : LLVM IR`: the netlist is generated from the VI, so an IR is the right model, not a hand-written HDL. Other formats fit less: SPICE and BLIF have no types or control flow, EDIF is LISP-like and machine-only, gate-level Verilog has no control flow, Yosys RTLIL is verbose and tool-facing.

**Lossless only if emitted from the graph.** lvnet is emitted from the full graph (`GraphNode` and `VIContext` facets), and never from `describe --format json`, which collapses the three-state requirement to `required: bool` (`graph/netlist_json.py:520`). Start from everything and drop per format on the way out.

The check that verbose is lossless is in §18.

## 2. Line kinds, tokens and sections

A VI's text is a list of lines. Each line has one of these kinds:

| Line | Describes | Form (§) |
|---|---|---|
| Section | the VI or `.ctl` file; `uses`, `front-panel`, `block-diagram`, `types`; `pattern` | §2 |
| Description | a stored description of the VI, a control, or a wire | §11.2 |
| Terminal | a terminal of the connector pane, a node, or a structure | §3, §5, §8 |
| Wire | a wire into a terminal declared on another line | §4 |
| Node | a block-diagram node (including a free label) | §7 |
| Constant | a block-diagram constant with its own line | §10 |
| Structure | case, event, loop, sequence, disable, In Place Element | §8 |
| Subdiagram | one subdiagram of a structure | §8.2 |
| Shift register | a loop's shift register (a structure Terminal line with its own word) | §8.3 |
| Type | a named type's definition | §10.2 |

### The sections of a VI

```
vi '<qualified name>' [with (language=<n>[, text-encoding="<encoding>"])]:     verbose settings
  description "<text>"
  types:
    <Type lines>
  uses:
    <uses kind> '<identity>' [with (path="<stored path>"[, <settings>])]
      <connector-pane Terminal lines>                            verbose
      type-specialization#u with (subdiagram=<i>)                     verbose, a malleable VI
    <uses kind> ?(reason="…")
  front-panel:
    pattern <n>                                                  verbose
    <Terminal lines>                                             a label is '<label>'#<front-panel uid>[@k]
    pane#<uid> with (label="<label>")                                 a pane an event names
    free-label#u with (text="<text>")
  block-diagram:
    <Node, Constant, Structure and Wire lines>
```

The document mirrors LabVIEW's two panes: a `front-panel:` section (the connector pane's identity and boundary terminals, then the controls and indicators off the pane) and a `block-diagram:` section (the body). Indentation (two spaces per level) is nesting, which gives editors folding for free. A section with no lines is not written. The sections come in this order, each referring only to earlier ones (§2.3): the types first, then the files, then the VI.

- **`types:`** (§10.2) names each named type's structure once; every later section writes the type by name.
- **`uses:`** lists every external file the VI directly depends on (§7a), in both modes.
- **`pattern <n>`** (verbose) is the connector pane's pattern id, written only when known.
- **`pane#<uid> with (label="<label>")`** is declared when an event names the pane (`paneHierarchy class="pane"`). A pane is referenced by its handle `pane#<uid>`, the `<kind>#<uid>` shape of every handle; its uid is the front-panel object's uid, the same uid space as the `#u` on a front-panel label (the block-diagram terminal's uid is the setting `terminal=#u`, §3). `front-panel::'<label>'#u` names a control's terminal only. One unique event in the tally names a pane (§8.2): `lv_icon.vi` frame 3 is `case pane#12 'Mouse Up':`.
- **Front-panel free labels** are `free-label#u with (text="<text>")` lines in `front-panel:`, in both modes. Their uid is the front-panel object's uid, the same space as `pane#<uid>`.
- **`language=<n>`** (verbose) is the `Language` value of the VI's own `vers` resource, as stored (`EX/f93dae29/vi-bae81b3572ca61c0/vi.xml:309`, `Language="0"`; read by `text_encoding.vers_language_of`). A non-zero stored language decodes string values with the codepage that value names in a fixed table (`text_encoding.py:41-47`: 1 and 3 cp1252, 14 cp932, 23 cp949, 33 cp936), and cp1252 for any other non-zero value. A file whose stored language is 0 (every LabVIEW 20+ file) is decoded with the reading machine's text encoding: the Windows ANSI code page, Mac Roman on macOS, cp1252 on Linux. The `LVKIT_TEXT_ENCODING` environment variable, when set, overrides every one of these (`src/lvkit/text_encoding.py`). The `Encoding` attribute in the extracted `vi.xml` (`mac_roman`, `:2`) is the extractor's own setting, not a stored fact, and is not written. Verbose writes the encoding used on the `vi` line, `vi '<name>' with (language=0, text-encoding="cp1252"):`, so the text says how its strings were decoded; one VI's text may differ by machine.
- **`uses:` entry settings:** `missing=True` or `found="<path>"` (exclusive, `graph/netlist_models.py:1051-1054`); a `subvi` entry has `pattern=<id>` in verbose text (below, §7a); a `type-def` entry has `status=strict-type-def` when strict. There is no `#u` on a `uses:` entry.

**The block-opening `:`** belongs to the line kind, never to the mode: it is attached to the line's last token and the line ends right after it (`case no-error:`, `uses:`, `subvi 'X.vi'#189 : 'Lib:X.vi':`). It ends every Section line (`vi`, `control-file`, `uses`, `front-panel`, `block-diagram`, `types`), every Structure and Subdiagram line, and every Node line of a kind that has Terminal lines (every kind in §7 except `vi-server-reference`, `feedback-node`, `terminal` and `free-label`), and it is written even when the block is empty. No other line ends with `:`. A spaced ` : ` only binds a type or the VI a call runs, so the two never read alike. Verbose-only lines nested under a Terminal line, a Wire line or a `uses:` entry (descriptions, a callee's connector-pane lines) are nested by indentation alone, so the line above them reads the same in both modes.

### 2.1 The typedef module (`.ctl`)

A control is not a `vi`: a `.ctl` has no block diagram, so its document is a `control-file` module (`graph/lvnet_typedef.py`), emitted by `lvkit describe --format lvnet <file.ctl>` and the MCP `read_ctl(format="lvnet")`. The JSON form of a control is `typedef_to_dict` (§12).

```
control-file '<identity>' with (status=control|type-def|strict-type-def):
  type : <definition> [; default <value>]     the root type (§10)
  types:                                the named types its definition reaches (§10.2)
  uses:                                 the manifest (§7a) of the typedefs and classes it references
    <uses kind> '<identity>' [with (path="<stored path>")]
```

`status` takes LabVIEW's Type Def. Status words. `; default <value>` is the control's own default, written when it differs from the type's default (§4.1, §10.3). A cluster's fields, with their types and defaults, are in the `Cluster{…}` definition. The `uses:` stored paths are relative to the control's own directory; a `types:` entry carries no path (a typedef's path is its `uses:` entry's). A section with no lines is left out, so a control loaded alone never shows an empty `uses:`.

### 2.2 Tokens

A token's kind is decided by its form; where two kinds share a form, by its position. Nothing is classified by looking a word up.

**Casing: one look per role, never per origin.** Who coined a word does not decide its look. Three looks:
- `like-this`: a word of lvnet's grammar: line words, node and structure kinds, terminal ids, setting names, and each setting's closed choices (`disabled-and-grayed-out`, `latch-when-released`, `if-true`), including the case words `no-error` / `error` of an error case. Many follow an NI option name; their role is still a grammar choice, not a data value.
- `LikeThis`: a data type (`I32`, `VIServerRefnum`), a VI Server class (`Boolean`, `MCListbox`) or a data value (`True`, `NaN`, `NotAPath`, `PictureBytes`). `True` and `False` are Boolean values wherever they stand, settings included (`hidden=True`). Formed from NI's words with spaces and other non-letters removed, each word starting with a capital and the rest as NI writes it: NI's "Time Stamp" is `TimeStamp`, "Type Def." is `TypeDef`, "Data Value Refnum" is `DataValueRefnum`, ".NET Refnum" is `DotNetRefnum` (NI's refnum table, docs-be.ni.com/api/bundle/labview/page/types-of-refnum-controls.html, `refnum_kinds.py:25-27`: Table 14 ".NET Refnum", Table 15 "Data Value Refnum"; "Time Stamp": `data/control_classes.json:176-177`). Where lvnet needs a value word NI has no word for, it is formed the same way (`PictureBytes`, §10.3); its role decides the look.
- quoted: a name: anything the VI stores, and any NI name outside those closed lists (a function, an event, a property, a stored class name: `'Abort'`, `'Value Change'`, `'Bool'`). Text is in double quotes.

The cost is runs of capitals (`VISAResourceNameRefnum`, `TCPNetworkConnectionRefnum`).

| Kind | Form | Examples |
|---|---|---|
| Name | `'…'`: anything named in the VI, and any NI name outside the closed word lists (terminal, control, field, enum or ring item, function, VI, LabVIEW class, library, typedef, event, property, method, a stored class name) | `'Cell String'`, `'Bool'`, `'Value Change'` |
| String | `"…"`: a string value or a text setting | `"Aborting ..."` |
| Keyword | a lowercase letter, then lowercase letters, digits, `-` (closed list, §11.4) | `case-structure`, `unwired`, `no-error` |
| Terminal id | after `::`, or the id on a structure Terminal line (closed list, §8); `i` and `N` are LabVIEW's letters | `in0`, `selector`, `shift0-back2`, `N` |
| Type word | a capital letter, then letters and digits; in a type position (closed list, §10) | `I32`, `Boolean`, `Array`, `QueueRefnum`, `DotNetRefnum` |
| Class word | the same form; NI's name for a VI Server class exactly as NI's Class ID table spells it (§10; NI's class hierarchy page spells some differently, `MulticolumnListbox` for `MCListbox`, and is used only for a number outside the table, by an exact match of the stored class name), in a class position: the first part of `VIServerRefnum{…}`, the value of `class=` / `element-class=` | `Boolean`, `MCListbox`, `TabControl` |
| Value word | the same form, in a value position; `-Inf` (closed list, §10.3) | `True`, `NaN`, `NotAPath`, `PictureBytes` |
| `?` | not known; `?(<items>)` carries what is known, each item named by its fact: `reason="…"` (why lvkit does not know), `class-id=<decimal>` (NI's Class ID of a VI Server class the table does not name), `event-type=0x<8 hex digits>` (a stored event type code, as an unsigned 32-bit number; the top bits mark filter and notify events, §8.2), `tag-kind=<n>` (a stored tag kind that names none) | `; default ?`, `?(reason="…")`, `VIServerRefnum{?(class-id=66)}`, `?(event-type=0x8000000A)` |
| Stored field | a settings item named by the file's own field name, quoted (a name the VI stores, §2.2 casing): `'<field>'=0x<8 hex digits>`, the stored number as an unsigned 32-bit hex code; written only when a set bit is not decoded; verbose only (§8.2, §18) | `(lock-front-panel=False, 'regFlags'=0x00000104)` |
| Number | a digit, or `-` then a digit; decimal as stored; exponent `1e-5` | `42`, `-0.0`, `1e-5` |
| Range | `<value>..<value>`, `<value>..`, `..<value>` | `2..`, `"a".."c"`, `1 'a'..3 'c'` |
| Uid | `#<digits>`, attached to a handle or a front-panel label, or a uid setting's value (`constant=`, `pair=`, `terminal=`) | `#13975` |
| Index | `@<digits>`: a terminal's 0-based position on its owner: the connector pane for a front-panel control or a `uses:` callee line, the node for a node terminal (§3) | `@4` |

- **A stored bit field** is written as one setting per decoded bit, in LabVIEW's words, LabVIEW's default not written (`hidden=True`, `inverted=True`, `visible=False`, `label-visible=` and `mechanical-action=` are this rule). The raw field is never split: when every set bit is decoded only the settings are written; when any set bit is not decoded, the whole stored value is written as well, as the settings item `'<field>'=0x<8 hex>` (maintainer 2026-12-03: "Just store it when there's a bit you don't understand"), and the reader takes it as the stored value (the settings beside it must agree).
- **Escapes** in names and strings: `\\`, `\n`, `\r`, `\t`, `\'` (name), `\"` (string), `\xHH`. `\xHH` always means one stored byte: a byte that does not decode in the VI's text encoding, and every other byte below 0x20. A string value is otherwise the text decoded with the VI's text encoding (`graph/models.py:492-497`). That encoding follows from the language the file stores (`language=` on the `vi` line): a non-zero language by the fixed table, language 0 by the reading machine's text encoding (§2); the `vi` line's `text-encoding=` names the one used. A stored multi-line string stays on one physical line.
- Spaces separate tokens; padding means nothing. Indentation (two spaces per level) is nesting.
- **Parentheses, three uses, decided by what is directly before `(`, a constructor's attached `(` or the word `with`:**
  1. **A value constructor**: `(` attached to a type word, a value word, `}` or `?`: `Error('code'=2)`, `Class{'X.lvclass'}('a'=1)`, `Path("…")`, `Operation(code=29, …)`, `?(reason="…")`. Inside: a comma list of items (§10.3 lists each constructor's items).
  2. **Settings**: `(` after `with`, in the slot of the settings (§2.3): `case-structure#470 with (label="UI Opened?")`. Inside: `name=value` items (a keyword name).
  3. Nothing else. The enum and ring item after a number is a name, not parenthesized: `3 'Tool'` (the same pattern as `<event source> '<event name>'`).
- **Inside any brackets** (`{}`, `()`, `[]`) items are separated by commas at that bracket's own depth; a value may itself hold brackets, whose commas belong to it (`constant-type=Ring{U8, 'enabled'=0, 'disabled'=1}` is one setting). `=` inside brackets has no spaces round it (`'code'=2`, `'enabled'=0`, `label="x"`); ` = ` with spaces appears only at line level, before a line's source or value. `:` inside braces (`Cluster{'x' : I16}`) has spaces, as at line level.
- No comment mark: lvnet is generated. `#` is only the uid mark.
- `..` is never inside a number: case selectors are never floating point (`models.py:1387-1402`).
- A LabVIEW word used in several places means the same thing in each: `default`, `error` / `no-error` (Error case) versus the type `Error`, `timeout`.

### 2.3 The rules every construct follows

Every section after this one applies these rules; a form that breaks one is a defect in that form.

**Lines**
- **A line starts with its kind**: a keyword (`in`, `out`, `case`, `while-loop`, `type`, `description`, …) or, for a Wire line, the wire end it wires. A line that opens a block (a section, structure, subdiagram, or a node with Terminal lines) ends with `:` attached to its last token (`case no-error:`), written even when the block is empty, and its children are indented two spaces (§2); an indented `description` line under a line does not make it a block.
- **A section refers only to earlier sections**: `types:` comes first; a file identity (`TypeDef{'X.ctl'}`, `Class{'X.lvclass'}`, a VI) is a name, not a reference, so `types:` needs nothing from `uses:`; `uses:` pane lines (verbose) use `types:` names.
- **One fact, one place on every line kind**: the subject (handle or terminal), then ` : <type>`, then the requirement word, then `with (<settings>)`, then `= <source>` or `unwired`, then `; <clause>`s, then the block-opening `:` attached to the last token (§2, §3, §4).
- **Every reference carries its owner's handle**, also inside that owner (§4): one form per wire end.
- **A number stands alone only directly after its kind word**, as that kind's index or value: `frame 1`, `pattern 2`, `case 3 'Tool'`. Anywhere else a number is named.

**Names and words** (§2.2)
- Quoted `'…'`: a name the VI stores or an NI name outside lvnet's closed lists. `like-this`: a word of lvnet's grammar (line kinds, setting names, their closed choices). `LikeThis`: a type word or value word. `"…"`: text.
- A word means one thing everywhere; one concept has one word (NI's "Type Def." is `type-def` in every grammar role).
- **One operator per role**: ` : ` binds a type ("has type"; for a call, the VI it runs: `'x' : I16`, `Map{key : String, value : I32}`, `subvi 'X.vi'#189 : 'Lib:X.vi'`); the object a node is attached to is the setting `object=` (§7), and on a node whose terminals the file marks, `object=` names the node's own terminals it acts on and `rows=` its rows, each a list of positions `[@0, @2..@4]` (§7); `=` binds a value (spaced at line level, unspaced inside brackets); `::` reaches into an owner; `.` joins a name path; `..` makes a range; `@k` is a position; `#u` is a uid.
- **What each form reads as** (the "what does this read as" test, §1): every form, read aloud with these meanings, says one true thing.

  | Form | Reads as |
  |---|---|
  | `Word{…}` | "a Word of <its unnamed first part>, with <its named parts>" |
  | ` : ` | "has type" (for a call, "runs") |
  | `=` | "takes the value of", at line level and inside brackets |
  | `::` | "'s": `case-structure#470::in0` is "case-structure 470's in0" |
  | `.` | a path inside one name: `'Cluster'.'field'` |
  | `@k` | "at position k of its owner" |
  | `#u` | "uid u"; one numbering per VI, shared by the front panel and the block diagram |
  | `'Name'` alone in a type position | the type or VI defined under that name in this text: a `types:` entry, or a `uses:` VI as a call's type |
  | `; default v` | "when nothing is wired, v" (for a control off the connector pane: its starting value) |
  | `^` | "to the power", inside a unit's text: `unit="m s^-1"` |

  `VIServerRefnum{MCListbox, value : I32}` is a VI Server reference of class `MCListbox`, with `value` of type `I32`; `UserDefinedTagRefnum{'Task', type-name='NIDAQ'}` is a user-defined tag reference of class `'Task'`, with `type-name` being `'NIDAQ'`.
- **A uid always carries its kind**: `<kind>#u` as a handle, `<kind>=#u` as a setting, whose name is the kind (`constant=#16859`, `pair=#496`, `terminal=#15619`).
- **An object's own properties are settings; only its identity is a quoted name**: a label, text or path that is not how the object is referenced is `label="…"`, `text="…"`, `path="…"` (`pane#12 with (label="Pane")`, `free-label#42 with (text="…")`).
- **A repeated name keeps the name**: `'Exit'@1`, on a terminal and in a value alike.

**Parts: by position only when the part says what it is**
- Inside any brackets, a part stands by position only when it says what it is by itself: a type, a quoted name or item, a self-naming word (`signed`, `NotARefnum`), a constructor (`PictureBytes("…")`), or one element of a list whose order is its meaning (array elements, set members, enum items). A type word's one unnamed part is what the word is "of": the element (`Array{DBL}`), the representation (`Enum{U16, …}`), the referent (`QueueRefnum{I32}`), the class (`VIServerRefnum{Boolean}`); a second part of the same kind is named. Every other part is named, `name=value` (`name : <type>` when it binds a type), no spaces round `=`: a name the VI stores quoted (`'code'=2`, `'enabled'=0`), a name lvnet or NI defines as a keyword (`dimensions=2`, `word-length=32`). The same keyword means the same fact in a type, a value and a setting. A terminal's position is `@k` (§3): on a node terminal declaration verbose always, terse only where the name is empty or repeated; on a wire end only where the name cannot identify the terminal.
- **A type** is a type word, followed by its parts in braces when it has any (§10.2); braces appear in types only, and a type's own facts live inside them (types nest where no settings reach).
- **A value** follows `=`, `default`, or a constructor's `=`. A value with parts is a constructor (§10.3).
- **Settings** are `(name=value, …)` after a space, at the place the Lines rule gives.

**What is written**
- **A part, field or setting at its default is not written when the type is known**, in types, values and settings alike; the default is the data type's (or LabVIEW's, for a setting, §11.4); `Error()` is the default error.
- **A stored bit field** is one setting per decoded bit; the whole raw field is added as the settings item `'<field>'=0x…` only when a set bit is not decoded (§2.2).
- **Unknown is `?`**, with `?(<items>)` for what is known (`reason="…"`, `class-id=<decimal>`, `event-type=0x<8 hex>`, `tag-kind=<n>`, §2.2); never a guessed value.
- **Terse and verbose are one syntax**: verbose adds lines, settings and values and never spells anything differently (§11).

## 3. The terminal line (core grammar)

```
in|out <terminal> : <type> [<requirement>] [with (<settings>)] [= <source> | unwired] [; <clause>]…
```

A Terminal line declares one terminal of the connector pane, of a node, or of a structure, and begins with `in` or `out`. A tunnel or shift register is not a terminal but an object on the structure's border, declared by its own kind (`tunnel in0`, §8.1). The type is written on every terminal, wired or not, as a type word with its parts (§10), never a Python type. `<requirement>` is §5, `= <source>` and `unwired` are §4, clauses are §6.

- **`<terminal>`** is `'<name>'`, `@k`, or `'<name>'@k`; on a front-panel terminal also `'<name>'#u` / `'<name>'#u@k`. A Bundle By Name / Unbundle By Name element (and an In Place Element Unbundle / Bundle Elements border node's element) inside a nested cluster is named by its path, one quoted name per cluster level, joined by `.`: `'Support'.'Action'@4` (the graph flattens the path per element, `graph/op_walk.py:138-158`). A Property Node row is named by its property's stored segments the same way (§7).
- **`@k`** is a terminal's 0-based position on its owner. On a front-panel control and on a `uses:` callee line the owner is the connector pane: `@k` is the pane slot, written exactly when the control is on the pane (an off-pane control has no `@k` and no requirement word, `models.py:1124-1133`; absent = not on the pane). On a node terminal declaration the owner is the node: verbose writes `@k` on every line; terse writes it only when the name is empty or repeats among the node's terminals. A call's terminal `@k` is the callee's connector-pane slot. On a wire end (both modes) `@k` is written only when the name cannot identify the terminal (empty or repeated), so a wire end reads the same in terse and verbose.
- **`#u`** on a front-panel label is the control's front-panel object uid (its block-diagram terminal's uid is the setting `terminal=#u`, below): verbose writes it on every front-panel terminal line and the reader keeps it (a front-panel-only control has no `terminal=`); terse writes it only when another control or indicator has the same label.
- **Order.** A node's terminals are in the node's terminal order: index order across both directions, so an output can come before an input (`graph/render_lvnet.py:1189-1211`); Front-panel terminals: connector-pane inputs, then connector-pane outputs, then the controls and indicators that are not on the pane (`graph/render_lvnet.py:2122-2166`). Front-panel order carries no information (lossless is graph identity, not position); tabbing order is excluded (§11.3).
- **A hidden terminal** is a node terminal whose objFlags carry 0x800000, LabVIEW's hidden-terminal bit (`docs/_internal/design/labview-binary-format.md:1979`); for example the reference terminals of a Property Node linked to a control (VI 33 BD XML :2908, :2916). It cannot be wired: verbose writes its line with `(hidden=True)` and no `= …` or `unwired`; terse leaves the line out (a line removed, never respelled). The one hidden terminal that is wired is a Timed Loop or Timed Sequence's timing chain (the Input Node's `Timing` output, the structure's two timing terminals, the Output Node's `Timing` input; all 146 stored structures wire it): those lines carry no `= …` in either mode, and the reader joins them from the structure's `object=` and each data node's `role=` (§7, §8); the writer fails with an lvkit error when a file wires a hidden data node terminal otherwise. A hidden loop terminal (`i`, `N`, `condition`, `graph/models.py:353-357`) is the same: its structure Terminal line (§8) takes `(hidden=True)` in verbose and is left out in terse.
- A subVI call's unwired `Void` terminal is not written (`graph/lvnet_drives.py`): the calling VI records the callee's connector pane on every call (its `<connectorTM>` Function type: the pattern and a type for each used slot, `Void` for the others), and the `uses:` entry of the callee states that pattern as `pattern=<id>` (§7a), which gives every slot, so the reader rebuilds each slot the call does not write as an unwired `Void` input. A call with no recorded pattern, and a hidden `Void` terminal (`with (hidden=True)`), keep their lines. Every other node's unwired `Void` terminal (the unused half of an Invoke Node parameter, an empty return slot, a Call Library Function Node's spare slot) is written in verbose text with the usual lines, `in @8 : Void unwired` and `out @5 : Void`: nothing outside the text holds it. Terse text never writes an unwired `Void` terminal; these slots are not drawn on the node. A `Void` terminal with a wire is a real terminal whose type the file does not record, so it keeps its line and every wire end a reader names is declared. A type the file records but lvnet cannot read is `?(reason="…")` (`models.py:431-433`), not `Void`; `?` stands where a type is not loaded at all.

**Front-panel terminal settings:**
- `class=<class word>`: NI's VI Server class name (§2.2) when lvkit's table maps the stored front-panel class (`data/control_classes.json`, keyed by front-panel class and type kind, so the stored class is recovered from the two); `stored-class='<stored front-panel class>'` when it does not (`'stdRefNum'`, `'stdColorNum'`): the stored object class tag, in place of `class=`. Never `?`. `stored-class=` is one setting for every stored class name, a front-panel object's and a Property / Invoke Node's (§7). Terse writes `class=` only when it is not the usual class for the type: Digital (numbers), Boolean, String, Path, Cluster (including `Error`), Array, Enum, Ring, Picture; terse never writes `stored-class=`. So terse shows a ListBox, Table, Tab Control, Combo Box, Slide or Knob; verbose shows every class (`control_classes.json` rows 59-136).
- `element-class=` / `element-stored-class=`: an array control's element (`models.py:1151`); `element-mechanical-action=` (`models.py:1152`). The same terse rule.
- `caption="…"`, `caption-visible=False`.
- `unit-label="mm"`, `unit-label-visible=False`: the unit a number with units is shown with (the label part of id 65 of the control; the value stays in SI, §10.2); not written when the control has none; `unit-label-visible=False` is written only when the unit label is hidden, in verbose text; terse writes `unit-label=` only when the unit label is shown, as it writes a shown `label=`.
- `visible=False|?`, `disabled=disabled|disabled-and-grayed-out|?`: the starting values of LabVIEW's Visible and Disabled properties (`parser/flags.py:66-70`); `?` means the file does not record it (`models.py:1138-1143`).
- `mechanical-action=switch-when-released|switch-until-released|latch-when-pressed|latch-when-released|latch-until-released|?`; Switch When Pressed is not written (`graph/netlist_models.py:965-967`); `?` means the flags name none (`models.py:1144-1146`).
- `; default <value>` on a control or indicator whose stored default differs from its data type's default; a default equal to the data type's default is not written, which loses nothing (VI 16's stored `[]` and `False`, `fp_classes.py`); a control that saves no value holds its type's default (a LabVIEW 8.6+ control with no `DefaultData`, an 8.2/8.5 control whose `tdOffset` has no `DataFill`; `labview-binary-format.md` "A LabVIEW 8.6+ control with no `DefaultData` and no `tdOffset` holds the type's default"), and a type that holds a reference anywhere (a cluster or array of them) is its default in every version, since a reference is never saved (`graph/type_default_value.py` `unstored_default`); `; default ?` only when the file records a default lvkit cannot read.
- `terminal=#<n>` (verbose): the control's block-diagram terminal's uid (the terminal `id`; `models.py:1153-1160`). The control's front-panel object uid (`FPTerminal.fp_dco_uid`, the key `graph/diff.py` uses to follow a renamed control) is the `#u` on its label: written in verbose always, in terse when the label repeats.

```
verbose in 'Abort'#15616 : Boolean with (class=Boolean, disabled=disabled-and-grayed-out, mechanical-action=latch-when-released, terminal=#15619)
terse   in 'Abort' : Boolean with (disabled=disabled-and-grayed-out, mechanical-action=latch-when-released)

verbose out 'Simple Status'#2499 : String with (class=String, disabled=disabled, terminal=#2501) ; default "Initializing ..."
terse   out 'Simple Status' : String with (disabled=disabled) ; default "Initializing ..."
```
[VI 33 (33.verbose.txt:191, :214). Abort: `stdBool`, enable_state 2, mechanical_action 4, off the pane, `fp_dco_uid` 15616, terminal 15619. Simple Status: `stdString`, enable_state 1, default 'Initializing ...', `fp_dco_uid` 2499, terminal 2501 (`fp_classes.py`).]

**Node terminal settings:** `inverted=True`; `hidden=True`; `constant=#<uid>` and, for that inline constant, `constant-label="…"` (its label is always hidden: a shown label gives the constant its own line), `constant-format="…"`, `constant-unit-label="…"` (the unit a constant that is a number with units is shown with; written in terse text too when shown) and `constant-unit-label-visible=False` (verbose only, §10.1), `constant-type=<type>` (only when the constant's type differs from the terminal's, for example a ring constant's items), all verbose only (§10.1); `property-code=[<n>, …]` (Property Node rows, verbose); `dotnet-type='<.NET type name>'` (a .NET node's terminal that is not a .NET reference, §7a).

## 4. Wires and the binding operator `=`

```
<handle>::<terminal> [with (<settings>)] = <source>
<handle>::<terminal> [with (<settings>)] unwired
front-panel::'<label>'[#u] [with (<settings>)] = <source>   an indicator
front-panel::'<label>'[#u] [with (<settings>)] unwired      an indicator left unwired
```

`=` means "connected to a source" and nothing else; `unwired` means "not connected" and nothing else, so an unwired input is never disguised as a wire from a signal named `""`. Settings on a Wire line are the same node-terminal settings as on a Terminal line (§3): an inline constant's `constant=#<uid>` and its `constant-…` settings, `hidden=True`.

A Wire line wires a terminal whose source is not where the terminal is declared, or that has no Terminal line: an output tunnel or sequence local inside a subdiagram, a loop's `condition`, a conditional tunnel's condition, a shift register's `next`, a stacked shift register's `init-back<j>` (its extra left elements, which have no line of their own, §8.3), the `dynamic-next` terminal, a Feedback Node's `init`, `next` and `enable` (it has no Terminal lines, §7), an indicator. Every other input is wired on its own Terminal line, node terminals and structure terminals alike. A value on a Wire line is an inline constant (§10.1); verbose writes its uid there. From VI 33: `event-structure#12153::out0 = True` and `case-structure#11204::out2 = "Panel: Open"` (the same wires at `33.verbose.txt:324` and `:721`); VI 33 has 17 such lines.

| Source | Form |
|---|---|
| a node's output | `<node handle>::<terminal>` |
| a structure terminal | `<structure handle>::<terminal id>` |
| a node with one output and no Terminal lines: Constant line, Feedback Node, VI Server reference | `<handle>::value` |
| this VI's control | `front-panel::'<label>'[#u]` |

A field is read only through an Unbundle By Name node (or an Unbundle / Bundle Elements border node), as that node's terminal: `'Unbundle By Name'#453::'Node Ref'@1`. There is no `<source>.'<field>'` form: one form for one concept. `.` joins quoted names inside one terminal name (a Bundle/Unbundle By Name element path), and after `::dynamic` then between quoted names in a registration row path (§3, §8.2).

- **A structure's terminal is always written with its handle**, `case-structure#470::in0`, also inside that structure. One form per wire end; a shorthand `::in0` would make the reader find the nearest enclosing structure. The cost in VI 33: one case structure's output tunnel is read on 53 lines (grep of `33.verbose.txt`).
- A global variable is always a node (§7); `'<global VI>'::front-panel::'<label>'[#u]` is only its target.
- **A wire description** (verbose) is a `description "…"` line indented under the first line, in text order, that reads that wire's source; the line above it is unchanged (no `:`, §2, §11.2).
- **Direction is `sink = source`**: target on the left, source on the right, because a terminal reads like a named argument (`f(name = "runTest")`), the most universal target-left pattern in text languages. `<=` reads as less-or-equal, and `->` puts the target on the right like a pipe. Tracing does not depend on the operator: follow a wire by searching its handle and terminal, which is direction-independent.

### 4.1 Unwired

`unwired` means nothing is wired. Where LabVIEW then uses a value, the clause after it says which; bare means the data type's default:
- **bare:** the value used is the data type's default, except on the terminals the last bullets below name. This covers a node input whose default lvkit knows to be the data type's default, and an output tunnel of a case or event structure left unwired in one case, which passes the data type's default ("use default if unwired", `graph/netlist_models.py:490-499`).
- **`; default <value>`:** the callee's control stores this default, or LabVIEW defines this value for an unwired structure terminal. The Event Structure's timeout is `; default -1`: "The default is -1, which indicates never to time out" (NI's Event Structure page, docs-be.ni.com/api/bundle/labview-api-ref/page/structures/event-structure.html, fetched 2026-12-01).
- **`; default ?`:** lvkit does not know the default (callee not found, a function with no default record, a stored default it could not read; `graph/render_lvnet.py:245-252`).
- **`; default-behavior "<text>"`:** NI documents a behavior instead of a value.
- A terminal where LabVIEW uses no value when nothing is wired (`N`, `condition`, `dynamic`, an input tunnel, the selector) takes bare `unwired`; there is no value for the clause to name, so bare `unwired` there is never read as a value.
- A shift register's initializer and a Feedback Node's `init` take bare `unwired` for not initialized: the value is the one held from the last run, not a default (§8.3, §7).
- A hidden terminal takes no `unwired` at all (§3).

**What an unwired input of a call holds is read from the callee, never from the input's type.** A function in the catalog (a primitive or a vi.lib VI) gives the value NI's public page documents. A call of a project VI shows the callee's saved value, the same value its `uses:` entry shows. Where the type itself fixes the value, bare `unwired` stands: a reference input is Not a Refnum (a reference is never saved) and an error cluster input is no error. Where nothing records a value and the type does not fix one, `unwired ; default ?` says lvkit does not know it. A value is shown only when it is a value of the input's type at that call: a Boolean on a Boolean input, a number on a numeric, enum or ring input, a string on a String input, path text on a Path input. One that is not is reported (a warning naming the function and the input) and the input shows the bare `unwired`. An Index Array input that repeats shows what the code does for it: `default-behavior` names a later set's previous index plus one, or a later dimension's entire row or column. In generated Python a documented value goes through the conversion a constant of its type goes through, and a documented behavior is written by the function's own generator. An input the function's code reads whose default is unknown, or whose behavior has no generator, is an `unknown_default` gap, one per input; an input the code never reads needs none. An input the code reads that the call does not have is a `terminal_mapping` gap (the catalog numbers the function's terminals differently from the call).

```
in timeout : I32 unwired ; default -1
```
[An Event Structure whose timeout terminal is unwired (event structure 200 in the sample outputs); the value is the one NI documents.]

**Parse order.** A line with a top-level ` = ` and no top-level ` : ` before it is a drive line, whatever its first word; a node, constant or variable line carries its ` : ` first.

## 5. The three-state connector (`wiring_rule`): an orthogonal axis

A connector-pane terminal's **wiring requirement** is a separate axis from whether it is wired. `Terminal.wiring_rule` (`models.py:937`) carries the full three-state value plus unknown; `describe --format json` collapses it to a `required` bool, which is why the emitter reads the graph.

`<requirement>` (front-panel terminals, both modes; a `uses:` entry's connector-pane lines, verbose) is one of `required`, `optional`, `dynamic-dispatch`, `?`. Recommended, LabVIEW's default, is not written; `dynamic-dispatch` implies required (input) / recommended (output), because the bit is always stored with them (`parser/flags.py:75-77`), so the reader restores those. NI's words: "Dynamic Dispatch Input (Required)" / "Output (Recommended)".

```
in 'Array'#12@2 : Array{Boolean} required with (class=Array, element-class=Boolean, terminal=#66)
out 'Empty Array?'#8@7 : Boolean with (class=Boolean, terminal=#56)
```
[VI 16 (16.verbose.txt:1-13): `Array` is required, `Empty Array?` recommended and so unwritten.]

The two axes are independent. The requirement word is written only on connector-pane lines (the VI's own front panel and `uses:` lines), never on a node's terminal lines.

## 6. Clauses

`;` separates clauses on a line; it is not a comment. Every clause opens with a word:

| Clause | Meaning |
|---|---|
| `; default <value>` | a control's stored default (§3), or the value an unwired input holds (§4.1) |
| `; default ?` | the default is not known (§4.1) |
| `; default-behavior "<text>"` | a documented behavior instead of a value (§4.1) |
| `; note "<text>"` | a remark lvkit makes about the line, not a stored fact; the parser keeps nothing from it. Which remarks lvkit writes is open (§17) |

An inverted Boolean terminal is the setting `inverted=True` (§3), not a clause.

## 7. Nodes

Every node, even a primitive, presents its own typed terminals wired by handles, exactly as it appears on the diagram. There is no separate component or interface block, and two calls to the same subVI each show their own wiring.

```
<kind> '<name>'#u [: '<identity>'] [with (<settings>)][:]     named by what it runs
<kind>#u [: <what>] [with (<settings>)][:]                    every other node
```

followed by its Terminal lines when it has any. `'<name>'#u` is for `subvi` (file name), `function` (NI's name), `call-library` (C function), `express-vi`, `border-node` (NI's border node name) and `invoke-node` (the stored method name); `<kind>#u` otherwise, an `invoke-node` with no stored method included. The name slot says what the node runs; `object=` says what it is attached to or, on a node whose terminals the file marks, which of its terminals it acts on. The handle is the node's own name, never its label, and the uid is the node's block-diagram uid (§9).

| Kind | `<what>` after `:` | Settings |
|---|---|---|
| `subvi` | the identity, when it differs from the file name | `polymorphic='<polymorphic VI>'`; `pattern=<id>` (verbose, only when the call's pattern is not the one its `uses:` entry states, or it has no entry: a Call By Reference) |
| `function` | none | `primitive-id=<n>` (verbose, always); `mode=add\|multiply\|and\|or\|xor\|?` (Compound Arithmetic, `graph/netlist_models.py:234-238`); `unit-label="<unit>"` (Convert Unit: the unit it converts to, as drawn on the node, both modes: `function 'Convert Unit'#729 with (unit-label="h")`); the function's right-click options, one boolean setting each, NI's menu word in lowercase with hyphens, both modes: `regular-expression` (Search and Replace String, default `False`), `convert-eol` (Write to Text File and Read from Text File, default `True`), `read-lines` (Read from Text File, default `False`), `include-lower-limit` (In Range and Coerce, default `True`), `include-upper-limit` (In Range and Coerce, default `False`) |
| `call-library` | none | `library="<stored path>"` (a string), `library-name="<name>"` (the name typed in the node's setup, written only when it is not the last part of the path), `convention=stdcall\|c`, `thread=ui\|any` |
| `express-vi` | the identity, when it differs from the file name (as `subvi`) | `configuration=Cluster('<control>'=<value>, …)`; `pattern=<id>` (as `subvi`) |
| `property-node` | none (the class: below) | `object=front-panel::'<label>'[#u]` (linked to a control); `stored-class='<stored class name>'`, `object-method-id="<stored>"` (verbose) |
| `invoke-node` | none (the same) | `object=…` (as `property-node`); `stored-class='…'`, `method-code=<n>`, `object-method-id="<stored>"` (verbose); the method is the handle's name: `invoke-node 'Point To Row Column'#17125` |
| `function` with `role=` (a Timed Loop or Timed Sequence data node, named by its library: `function 'XDataNode'#2047`) | none | `role=input\|left-data\|right-data\|output` (which of the structure's four data nodes it is, from the structure's own tags); `object=timed-loop#<uid>\|timed-sequence#<uid>` (the structure it belongs to; Input and Output Nodes are written in the structure's parent block, Left and Right Data Nodes in its frame); `configuration=Cluster(…)` (an Input Node's stored state, every field not at its type's default; the node's unwired shown input takes its configured value: `unwired ; default "Default FPGA Clock"`) |
| `event-data-node`, `event-filter-node` | none | `object=[@k, …]`, `rows=[@k, …]` (verbose, below; the event data cluster is a hidden terminal, §3) |
| `formula-node`, `expression-node` | none | `text="<formula>"` |
| `border-node` | none (name: NI's, below) | `side=read\|write`, `pair=#<uid>`; `object=[@k, …]`, `rows=[@k, …]` (verbose, below) |
| `vi-server-reference` | its reference type (`: VIServerRefnum{<class>[, value : <type>]}`, §10.2) | `object=front-panel::'<label>'[#u] \| this-vi \| this-application \| '<VI identity>' \| ?` (`'<VI identity>'` is a Static VI Reference) |
| `feedback-node` | its type | `delay=<n>\|?`, `initializer-on=<loop handle>` |
| `local-variable` | none | `object=front-panel::'<label>'[#u]` |
| `global-variable` | none | `object='<global VI>'::front-panel::'<label>'[#u]` |
| `shared-variable` | none | `object='<library>'::'<variable>'` (`?::'<variable>'` when the library is not stored), `path="<stored path>"` |
| `terminal` | none | `object=front-panel::'<label>'[#u]`: a control's terminal inside a structure (`graph/netlist_models.py:847-856`) |
| `free-label` | `free-label#u with (text="<text>")` | none |

- **Express VI:** LabVIEW saves each Express VI call as a private copy of the VI in the calling file, an embedded instance like a malleable VI's (`embedded_instances.py`: the call is a `class="iUse"` node; the copy records the VI it was made from in its `_OriginalInstancePath` tag, `embedded_instances.py:41`). The file extension of that original tells them apart, the rule of §7a: a `.vim` is a malleable VI (`subvi`), any other original makes the copy an Express VI (`express-vi`). The dialog's settings are the values the copy's input controls hold, so `configuration` is one cluster value (§10.3) of those controls by name, written by each control's own type; a control at its type's default is left out, and with every control at its default the setting is not written. A copy lvkit cannot read is `configuration=?(reason="…")`. The values are the copy's front panel (`graph/express_vi.py`), the same ones that give an unwired input of the call its default (§4.1).

- **Label settings on every kind:** verbose `with (label="…", label-visible=True|False)` for every stored label; terse `with (label="…")` for shown labels only. LabVIEW stores per node no label, a label's text, or whether it is shown (bit 0x8 of the label's objFlags is hidden). A node's caption: `caption="…"` (`graph/models.py:62`), both modes.
- **A function's options** are the right-click options it stores as bits of its own object flags. One table, `data/function_options.json`, lists by primitive id each option's bit, setting word, NI's menu word, the value of a newly placed node and NI's page. A setting is written when the option differs from that value (`function 'Search and Replace String'#1468 with (primitive-id=3914, regular-expression=True)`; `convert-eol=False` when the bit is clear), in both modes; a set bit is the option on. A word on a function that has no such option is a read error. JSON carries the same words among the node's settings with the option's value, the default included; a function without the option has no key for it.
- **A function lvkit cannot name:** `function ?#u with (primitive-id=<n>):`.
- **A node of a class lvkit does not read:** `function ?#u with (stored-class='<class>')` (a Script Node is `function ?#600 with (stored-class='scriptNode')`). The stored class is the node's own class tag, the same `stored-class=` setting as a border node's (§7); verbose only, terse is `function ?#u`. JSON carries it as the node's `stored-class` setting, with the name `?`.
- **Unwired `Void`:** a subVI call's unwired `Void` terminal is not written when the call records its connector-pane pattern (`pattern=`, §7a), which gives the slot; every other node writes it in verbose text (`in @8 : Void unwired`, `out @5 : Void`), none in terse (§3).
- **Local, global and shared variables:** the node's `in` terminal is a write, its `out` terminal a read; the terminal's name is the target's label. One form for every node. Several writes to one control are several drivers (LabVIEW's race and ordering), and the text shows each plainly.
- **Bundle By Name / Unbundle By Name:** `function 'Bundle By Name'#u` when its element terminals are inputs, `'Unbundle By Name'` when they are outputs.
- **Feedback Node:** wired `feedback-node#u::init = <source> | unwired`, `feedback-node#u::next = <source>`, `feedback-node#u::enable = <source>` (written only when its enable terminal is wired; NI: "You can enable or disable the feedback loop using the enable terminal", docs-be.ni.com/api/bundle/labview-api-ref/page/functions/feedback-node.html, fetched 2026-12-13; the terminal is the heap class `conditionalFeedbackDCO` on the write side, `APU Counters.vi` #1950 `overflow?` into #1311), read `feedback-node#u::value`. When its initializer sits on an enclosing loop's edge (`models.py:1332-1336`), `initializer-on=` names that loop and `::init` is still wired on the Feedback Node's handle. An unwired `init` means not initialized, as for a shift register (§4.1, §8.3). `delay=<n>` is how many iterations back the value is handed; it is not drawn as `z^-N`, a DSP glyph. `delay=?` when the delay did not parse.
- **`object=` and `rows=` on a node's own terminals** (verbose only; the terminal lines, terse text and every wire reference are unchanged): a Bundle / Unbundle By Name (`function`), an Event Data or Event Filter Node, and the In Place Element border nodes for a cluster, an array and a map mark each terminal in the file (`dcoAgg`, `dcoList`; `Terminal.nmux_role`). `object=` lists the positions of the terminals the node acts on and `rows=` the positions of its rows (a field of a cluster, an element, index, key, value, found flag or action). A node with no unmarked terminal has the `dcoAgg` terminals as `object=` (a Bundle has two clusters, so two) and the `dcoList` terminals as `rows=`; an array or map border node has one unmarked terminal, the array or the map, as `object=` and every other terminal as `rows=`. A node that fits neither, or has no rows, writes neither setting. Other nodes that store the same tags (Property and Invoke Nodes, Format Into String, Index Array, loop tunnels) write neither. Positions are `@k` (§3); a run of three or more consecutive positions is written `@a..@b`.

  ```
  function 'Unbundle By Name'#414 with (object=[@0], rows=[@1, @2]):
  function 'Bundle By Name'#16809 with (object=[@0, @1], rows=[@2]):
  event-data-node#23213 with (object=[@0], rows=[@1..@5]):
  border-node 'Array Index / Replace Elements'#1164 with (side=read, pair=#1218, object=[@0], rows=[@1, @2]):
  border-node 'Unbundle / Bundle Elements'#1132 with (side=read, pair=#1163, object=[@0], rows=[@1]):
  border-node 'Map Get / Replace Value'#1195 with (side=read, pair=#1241, object=[@0], rows=[@1..@4]):
  ```
- **VI Server reference constant:** one line, no terminal block: a source whose single output is the reference itself, read as `<handle>::value`. Its type is the reference type, `vi-server-reference#u : VIServerRefnum{<class>[, value : <type>]}`, so the class is the class word in that type, never a separate slot. The setting `object=` is read from decoded fields, never from the constant's label: `this-vi` / `this-application` when the reference's type records that VI Server class (`CtlFlags` 0x0002 / 0x0001, `labview-binary-format.md`) and the constant names no control; `front-panel::'<label>'[#u]` when the constant's `ddo` resolves to a front-panel control; `'<VI identity>'` for a Static VI Reference; `?` when none is decoded (a VI saved before the type records its class). It is never a `local-variable`, which taps a control's value.
- **Global Variable:** a tap on one control of a Global VI. `<global VI>` is the qualified name the calling VI's block-diagram link table records for the VI, the label the control of it that the node's connector cluster names at the node's control index. The Global VI also appears under `uses:` as a `global` entry. It is the setting `object='<global VI>'::front-panel::'<label>'[#u]`. The node has no wire to any control of the calling VI.
- **Shared Variable:** a node reading or writing a variable of a project library, with the standard terminal block (`Variable`, an output on a read and an input on a write; `error in (no error)`; `error out`; and on a read node that shows it, `timestamp`; a terminal whose id is not a confirmed one shows its number). The setting `object='<library>'::'<variable>'` names it: `<library>` is the qualified name the calling VI's block-diagram link table records for the variable's library, found by the node's uid, never from the node's label text. A record that could not be decoded has no library, and carries its reason as `?(reason="…")`. `path="<stored path>"` is the path the link table records for a variable published to the network; a single-process variable has none. The library also appears under `uses:` as a `library` entry.
- **Formula Node and Expression Node:** the node's whole text is the setting `text="<formula>"`, one string, so a multi-line script stays on one physical line (§2.2 escapes) and reads back to the same text. A node whose VI stores no formula has no `text=`.
- **Free label:** non-executing text. A free label is in both modes. It sits in the subdiagram that owns it, and in `front-panel:` for a front-panel label. No attachment to a node is written until the attachment's link to a node is decoded from the bytes (`attach_uid` points at an attachment object, read only at `parser/nodes/free_label.py:96`).

### Local variable

```
verbose local-variable#16271 with (object=front-panel::'Simple Status', label="Graphical Test Runner - Main UI - .vi", label-visible=False):
          in 'Simple Status'@0 : String with (constant=#16616, constant-label="Simple Status") = "Aborting ..."
terse   local-variable#16271 with (object=front-panel::'Simple Status'):
          in 'Simple Status' : String = "Aborting ..."
```
[VI 33 (33.verbose.txt:370). `LocalVariableNode` 16271, input terminal `Simple Status` fed by 16616 (probe); 16616 is a string constant whose label "Simple Status" is hidden (objFlags 1511754 = 0x17114A); the node's own label (uid 16280) is hidden (398667 = 0x6154B): BD XML lines 2996-3028, 3326-3346. An `in` terminal is a write, an `out` terminal a read.]

### The Property Node and Invoke Node class

The file stores the class three ways:

1. **The reference's class**, in the reference terminal's type: a `Refnum` TypeDesc with `RefType="LVObjCtl"` and `CtlFlags` = the VI Server class number, plus a nested data type when the reference is strict (VI 33 #16295: `CtlFlags="0x0008"`, `vi.xml:8302`). The number is NI's Class ID: every number in NI's table (3–56) that occurs in the corpus pairs with the matching stored class name (`pn_tally.py`: 0x08 Bool, 0x0C LstBox, 0x12 DigNum, 0x1B Str, 0x1E Clust, 0x2E MCListbox, 0x37 TabCtl, 0x38 ConPane, …), and 1 / 2 are Application / VI (`parser/type_mapping.py:31-36`). lvnet writes it as the reference terminal's type (§10): `VIServerRefnum{Boolean}`, strict `VIServerRefnum{MCListbox, value : I32}`, `VIServerRefnum{Application}`, `VIServerRefnum{VI}`, `Class{'…'}` for a LabVIEW class, and, for a number NI's table does not list (0x39 and up, for example 0x49 on every "Project" node, 0x41 on "SubPanel", 0x4018 on "CaseSel"), the exact hierarchy name its stored class name gives (`VIServerRefnum{Project}`) or else `?(class-id=<n>)` (§10).
2. **Each property row's class**, `<omidTypeDesc>` on the row's `propItemInfo`: a `VoidBlock` around a reference type (VI 33 #16295's "Disabled" row: flat 397 around flat 324, `CtlFlags="0x0008"`, `vi.xml:7993`, `:8307-8309`). Over the same corpus 3,143 rows carry the reference's own type and 28 a different one: 23 DAQmx rows ("DAQmx Timing", "DAQmx Write", … on a `Ident="Task"` reference, for example #1044 below) and 5 rows reading a LabVIEW class through a Data Value Reference (`refvsrow.py`). lvnet writes it only when it differs, as the row's verbose setting `class-type=<type>`, like `constant-type=`: the type of this part when it differs from the terminal's; equal, it is restored from the reference. Invoke Node rows store none (952 of 952 Invoke Nodes, `omid.py --tally`). lvkit does not read it yet (§18).
3. **The node's stored class name**, `<nodeName>` (VI 33 BD XML :2991, `"Bool"`; at most 31 characters, for example "Engine Parent Editor Node.lvcla", `pn_rows.tsv`). Neither 1 nor 2 determines it: over 933 distinct block diagrams and 3,569 Property and Invoke Nodes, 10 of the 346 traced (node kind, reference type) groups store more than one name: 0x08 as "Bool" and "Boolean" (all 10 "Boolean" and 5 "Bool" nodes are in one file, `EX/3d6f5066/vi-94bed930e7477e14`, so not a version difference), 0x1B "Str" / "String", 0x4018 Invoke Nodes "CaseSel" 11 / "CaseStructure" 2, 0x41 "SubPanel" 5 / "SubPnl" 2, one strict VI reference type as "VI Interface Type 2" / "VI (strict)", and the DAQmx pairs that 2 explains; keyed by the row classes of 2 instead, "Bool"/"Boolean", "Str"/"String" and "Clust (strict)"/"Cluster (strict)" still differ (`omid.py --tally`). A LabVIEW class node stores a name that is neither the class file nor the reference's label (VI 28 #205, `EX/671ffc3f/vi-4cf4d38748a6e024`: `nodeName "Mod Admin"` BD :1893; reference TypeID(149) BD :1784 → flat 10, `RefType="UDClassInst"`, `Label="Module Admin in"`, `Item Text="Delacor_lib_QMH_Cloneable Module Admin.lvclass"`, vi.xml :1026-1028; `pn_tally.py`, 28 nodes in files saved by LabVIEW 8, whose type ids the script could not follow, are left out of the groups). So it is carried whole and quoted as `stored-class='Bool'`, in verbose, written only when the class word does not give it: for about 923 of 3,404 VI Server nodes the class number is one NI's table lacks, so the type says `?(class-id=<n>)`; Invoke Nodes have no row class; ActiveX, XML and LabVIEW class nodes have no class word at all. The stored class name is then the only readable class. It is the same setting as a front-panel object's stored class tag (`'stdRefNum'`, §3).

NI's Property Node page calls this "the Property Node class": the node "adapts to the class automatically" when a reference is wired, "You also can right-click the node and select a class from the shortcut menu", and "Downcast to Class" can "typecast a reference to a more specific class" (docs-be.ni.com/api/bundle/labview-api-ref/page/functions/property-node.html, fetched 2026-12-02). The node line carries no unnamed class slot: each stored class field is named by its setting or its type.

- **`object-method-id="<stored>"`** (verbose) on both node kinds: the stored `<oMId>` (#16295: `"0045"`, BD :2992), which the graph keeps for both (`graph/builders/operations.py:187-189`, `graph/models.py:212`, `parser/node_types.py:1060`, `:1089`). Within one file every node of one class shares it (`omid.py`); it is carried as stored, not decoded.
- **`stored-class=`** (verbose) is written when the stored class name is not the class word of the node's reference type: `stored-class='Bool'` on `VIServerRefnum{Boolean}`, `stored-class='Tree (strict)'` on `VIServerRefnum{?(class-id=66), value : String}`; nothing on #9, whose stored `'VI'` is the class word of `VIServerRefnum{VI}`. Terse never writes it, as on the front panel (§3).
- **Stored names are written whole:** the stored class name (`stored-class='MCListbox (strict)'`, with its stored ` (strict)` suffix, which the nested type decides in every node), the invoke method as stored (`invoke-node 'FP.Open'#6373`, one string, `parser/node_types.py:1090`). A property row's name is stored as segments (`PropertySegment`, `models.py:1339-1359`), so it is written as names joined by `.`: `'Label'.'Text'@4`, with one code per segment in `property-code=[…]`. A Bundle By Name / Unbundle By Name element is named by its cluster path the same way (`'Support'.'Action'@4`, §3).
- **Fixed terminals** carry NI's names: `'reference'`, `'reference out'`, `'error in (no error)'`, `'error out'` (NI's Property Node page, fetched 2026-12-01), with `@k` in verbose. On a Property Node linked to a control the two reference terminals are hidden (§3).

```
verbose property-node#16295 with (object=front-panel::'Abort', stored-class='Bool', label="Abort", label-visible=True, object-method-id="0045"):
          in 'reference'@0 : VIServerRefnum{Boolean} with (hidden=True)
          out 'reference out'@1 : VIServerRefnum{Boolean} with (hidden=True)
          in 'error in (no error)'@2 : Error unwired
          out 'error out'@3 : Error
          in 'Disabled'@4 : U8 with (property-code=[104013825], constant=#16859, constant-format="%.0f", constant-type=Enum{U16, 'enabled', 'disabled', 'grayed out'}) = 2 'grayed out'
terse   property-node#16295 with (object=front-panel::'Abort', label="Abort"):
          in 'error in (no error)' : Error unwired
          out 'error out' : Error
          in 'Disabled' : U8 = 2 'grayed out'

verbose property-node#699 with (object=front-panel::'Available Measurements', stored-class='MCListbox (strict)', …):
          in 'reference'@0 : VIServerRefnum{MCListbox, value : I32} with (hidden=True)
verbose property-node#8148 with (stored-class='Project'):
          in 'reference'@0 : VIServerRefnum{Project} = …
          out 'reference out'@1 : VIServerRefnum{Project}
          …
          out 'Path'@4 : Path
verbose property-node#1044 with (stored-class='DAQmx Timing'):
          in 'reference'@0 : UserDefinedTagRefnum{'Task', IOName{daqmx-task-name}, type-name='NIDAQ'} = …
          …
          out 'SampClk.Rate'@4 : DBL with (class-type=UserDefinedTagRefnum{'DAQmx Timing', type-name='NIDAQ'})
```
[VI 33 #16295 (33.verbose.txt:364-369): termList order 16328 … 16346, `propItem` "Disabled" fifth, `PropItemCode 104013825`, `nodeName "Bool"`, linked `ddo uid="10449"`, label "Abort" shown (1511746): BD XML lines 2904-2995. Class: the reference terminal's `TypeID(220)` (:2911) is flat type 394 of the VI's type table (`flat_id.py`), `<TypeDesc Type="Refnum" RefType="LVObjCtl" CtlFlags="0x0008" …/>` (`EX/f93dae29/vi-0c5061b42f8eb83e/vi.xml:8302`; `reference out`, TypeID(221), the same, `:8304`); 8 is Boolean in NI's Class ID table (docs-be.ni.com/api/bundle/labview-api-ref/page/properties-and-methods/vi-server/generic/classid.html; `data/control_classes.json:10`); no nested type, so not strict. On #16295 the row's `omidTypeDesc` TypeID(225) → flat 397, a `VoidBlock` around flat 324, `CtlFlags="0x0008"` (vi.xml :7993, :8307-8309): the same type as the reference, so no `class-type=`. The two reference terminals 16328 / 16331 carry objFlags 8392704 = 0x801000: bit 0x800000 is LabVIEW's hidden-terminal bit (`labview-binary-format.md:1979`, the hidden `multiline?` terminal); the error terminals carry 4096 (shown). A hidden terminal cannot be wired, so it has no `unwired`; terse leaves it out (§3). The constant 16859 is an enum constant, representation U16 (stored value `0002`, :3529; graph kind enum, `UnitUInt16`), drawn with the `stdRing` control class (:3430), items `"enabled""disabled""grayed out"`, format `"%.0f"` (:3472).
Node #699 (VI 7, `EX/3d6f5066/vi-4219542fee58fa99`; 7.verbose.txt:110): reference terminal objFlags 8392704 (hidden; BD XML :406), TypeID(59) → flat 108, `CtlFlags="0x002E"` (46, MCListbox) with a nested `TypeDesc TypeID="8"`, flat type 8 `NumInt32` (vi.xml :2194-2195, :2806-2809; a nested TypeID indexes the flat types, `parser/type_mapping.py:477-479`); linked: `<ddo uid="564" />` (BD XML :506), the FP `listbox` ddo 564 whose label text is "Available Measurements" (FP XML :862, :967); `nodeName "MCListbox (strict)"` (BD :504).
Node #8148 (VI 7; 7.verbose.txt:317): no label element, reference terminal objFlags 36864 (shown, BD XML :5326), TypeID(417) → flat 7, `CtlFlags="0x0049"` (73; vi.xml :2193), a number NI's Class ID table does not list (it lists 3–56); the class word comes from the stored node class name `"Project"`, which exactly equals the root class Project in NI's VI Server Class Hierarchy, on 71 of 71 nodes with 0x49 (`exact_classes.py`; §10); its fifth terminal 8176 is the `propItem` "Path", `PropItemCode 655397890`, TypeID(421) → flat 171, a Path (:5357-5370; vi.xml :3172); `nodeName "Project"` (:5387). Its reference's source (a tunnel of for-loop#2031) is elided, `…`.
Node #1044 (BD XML `EX/3d6f5066/vi-6cb931c07ddb8e66/vi_BDHb.xml:9770-9836`): reference TypeID(949) → flat 14, `RefType="UsrDefndTag" Ident="Task" TypeName="NIDAQ"` (vi.xml :8953); its fifth terminal 1110 is the one-segment property `"SampClk.Rate"` (`PropItemCode 4932`, data TypeID(955) → flat 319, `NumFloat64`), whose `omidTypeDesc` TypeID(954) → flat 717, a `VoidBlock` around flat 716, `RefType="UsrDefndTag" Ident="DAQmx Timing"` (vi.xml :12574): a different type from the reference's; read direction: its `propItem` carries objFlags 1, as #8148's read row does (:5360), while #16295's written row carries none (an inference from two rows, §17); `nodeName "DAQmx Timing"` (:9836).]

### Event Data Node and Event Filter Node

The cluster of this case's event data (the node's own cluster terminal; the filter node's pair `in 1` / `out 0`) is a hidden terminal (objFlags bit 0x800000, for example 0x801040 on #12194's terminal 12202, VI 33 BD XML :2128-2129), so §3's hidden-terminal rule applies: verbose writes it as a Terminal line with `(hidden=True)`, terse leaves it out. The other rows are the item terminals: Event Data Node `out`, Event Filter Node `in` (the value to replace) and `out`. Whether the filter node's pair carries the hidden bit is not verified (§17). Unlabelled fields are `@k` (`out @4 : AlignmentMarker`, `33.verbose.txt:357`). The parser reads an Event Filter Node as an Event Data Node (§18).

```
verbose event-data-node#12194:
          in @0 : Cluster{'Source' : 'eventsource', 'Type' : 'lveventtype', 'Time' : U32} with (hidden=True)
          out 'Type'@1 : 'lveventtype'
          out 'Time'@2 : U32
terse   event-data-node#12194:
          out 'Type' : 'lveventtype'
          out 'Time' : U32
```
[VI 33 (33.verbose.txt:426-433); the cluster terminal 12202 carries the hidden bit (objFlags 0x801040, BD XML :2128-2129).]

### Border nodes (In Place Element)

NI's In Place Element page lists nine border nodes (docs-be.ni.com/api/bundle/labview-api-ref/page/structures/in-place-element-structure.html, fetched 2026-12-01): Array Index / Replace Elements, Array Split / Replace Subarrays, Unbundle / Bundle Elements, Waveform Unbundle / Bundle Elements, Variant To / From Element, In Place In / Out Element, Data Value Reference Read / Write Element, Variant Attribute Get / Replace, Map Get / Replace Value. The handle name is NI's name without "border node": `border-node 'Array Index / Replace Elements'#u`. Each half is its own node (`side=read` the left half, `side=write` the right), and both name the pair object the file stores them in, `pair=#<uid>` (`dataValRefPoserInterface uid="496"` holds #511 and #522, `EX/f93dae29/vi-61aefbc9bf2c2e5c/vi_BDHb.xml:785-793`; pair classes in the samples: `arrayPoserInterface`, `clusterPoserInterface`, `dataValRefPoserInterface`, `matchPoserInterface`). Stored node classes lvkit maps to these names: `decomposeDataValRefNode`, `decomposeArrayNode` (`models.py:1094-1114`), `Class018D` (Map, `models.py:1027`), `decomposeMatchNode` (In Place In / Out Element, `parser/node_types.py:1903-1906`), `decomposeClusterNode` (Unbundle / Bundle Elements: "a cluster into its fields inside an In Place Element Structure", with `<poser uid>` linking the pair, `parser/node_types.py:1805-1809`). A border node class lvkit does not map: `border-node ?#u with (stored-class='<class>', …)`. NI's page also names a Mark As Modifier option on these nodes; whether and where the file stores it is not read (§17, §18).

```
border-node 'Data Value Reference Read / Write Element'#511 with (side=read, pair=#496):
  in @0 : DataValueRefnum{Class{'PL Framework Configuration Tool.lvlib:module editor node.lvclass'}} = 'Unbundle By Name'#453::'Node Ref'@1
  out @1 : Class{'PL Framework Configuration Tool.lvlib:module editor node.lvclass'}
  out @2 : Error
```
[VI 13 (13.verbose.txt:19-22). Side: `InPlaceBorderSide.READ`, `models.py:1028-1033`; pair: `dataValRefPoserInterface uid="496"` holds #511 and #522 (BD XML :785-793). Source: signal 576 joins term 490 (#453's terminal 1, the `Node Ref` field, `13.verbose.txt:16`) to the structure's outer terminal 536 (`:903-906`), which `:505-511` links to #511's input. `out 1` is a class value, not a reference.]

## 7a. The `uses:` dependency manifest

A plain reference list of every external file this VI directly depends on, each once, in the `uses:` section after the `vi` line (§2). It is in both terse and verbose. It is omitted when the VI has no dependencies.

```
<uses kind> '<identity>' [with (path="<stored path>"[, <settings>])]
```

- **`<uses kind>`** is derived from the identity's file extension, never guessed independently: `.vi` is `subvi` (a `.vim` too), `.ctl` is `type-def`, `.lvclass` is `class`; a Global VI that a `global-variable` node refers to is `global` (also a `.vi`). The project library (`.lvlib`) that a `shared-variable` node refers to is `library`. A .NET assembly the VI calls is `assembly`: its identity is the assembly's name, version, culture and public key token as .NET spells them, and it has no file (it comes from the GAC). A .NET node's terminal that is a .NET reference has the type `DotNetRefnum{'<.NET type name>'}`; any other terminal of a .NET node (an enum shown as `I32`, an array of .NET objects) keeps its own type and names its .NET type in the setting `dotnet-type='<.NET type name>'`, the assembly-qualified name as .NET spells it, written in terse and verbose text: `in 'Error'@3 : I32 with (dotnet-type='MccDaq.ErrorInfo, MccDaq, Version=3.0.0.0, Culture=neutral, PublicKeyToken=a37eefcf5c6ca10a')`. A `DNDA`/`DNVA` link record that could not be read is `assembly ?(reason="…")`. No view drops it. The closed list is `graph/netlist_models.py:1002-1007`.
- **`'<identity>'`** is the same fully qualified identity a `subvi`, `class` or `type-def` node spells at its own declaration elsewhere in the file, for example `'MeasurementServerTests.lvlib:Create Connection Cluster.vim'`. A qualified identity is one quoted name. Each `class:member` component is whitespace-stripped at the source (`metadata.py` `LinkSaveQualName` decode): the string can carry a spurious leading or trailing whitespace character from the binary (a corpus case decoded a member as `"\nToTable.vi"`) that a legitimate VI or class name never has, and left in it corrupts the `class:member` identity.
- **`path="<stored path>"`** is the path the VI stores for the dependency, as LabVIEW stores it (`stored_path.py`): relative to the VI that records it (`./B.vi` beside it, `../shared/X.vi` one folder up), a pseudo path (`<vilib>/Utility/error.llb/Clear Errors.vi`, `<userlib>/…`, `<instrlib>/…`), or an absolute path (`/opt/X.vi`, `C:/Program Files/X.vi`). It is the same on every machine, whether or not the file is on this one, and it is the text git diffs. It is always written, found or not, and omitted only when the VI records none (a method it names through its class).
- **`missing=True`** is set when the file was not found, and **`found="<path>"`** when it was found somewhere other than the stored path points (the VI search path), the path from the VI's folder (exclusive, `graph/netlist_models.py:1051-1054`). **`pattern=<id>`** (verbose, a `subvi` entry) is the connector-pane pattern id the calling VI recorded for its calls of the callee, whether or not the callee is found: each call stores the callee's pane as a Function type in the calling VI's type table (`<connectorTM>`, `Pattern` 4800 + the stored value shifted right 3 bits, `parser/flags.py:96-106`), with a `Void` slot type for each slot the callee does not use. The pattern's slot set is `data/connector_pane_patterns.json` (`connector_pane_geometry.py`); a call's terminals are exactly those slots, so the reader rebuilds every slot a call does not write as an unwired `Void` input. The entry takes the pattern of its callee's first call in uid order; a call that recorded another (or a Call By Reference, which has no entry) writes its own `pattern=<id>` on its node line (§7). Entries of one identity (the saved copies of a `.vim`) state the same pattern; a document whose entries of one identity differ is an error. JSON `dependencies[].pattern` and each call's `settings.pattern` (always the call's own) carry it. A `type-def` entry has `status=strict-type-def` when strict.
- **Sorted by identity**, for byte-reproducibility.
- **Verbose: each `subvi` entry inlines its own connector-pane interface** right under its line, one Terminal line per connector-pane terminal (inputs then outputs, the same pane order as everywhere else, §3's shape reused), indented one level, with the requirement word (§5) but no `= <source>`: this is the dependency's own signature, not a call site's wiring (a call site's bindings render under its own `subvi` node in the body, §7). A `class` or `type-def` entry never gets one (a connector pane is VI-only), and an unresolved `subvi` dependency (not reachable in the loaded graph) renders with no interface rather than a fabricated one: the interface is the callee's own signature (its names, types and defaults), read from its file; the pane the calling VI recorded is the entry's `pattern=`, which a missing callee has too. This is the payload verbose needs to rebuild the loaded graph's own leaf connector pane for each direct dependency from the text. An interface line states what a caller sees of the callee's pane: the terminal's name, `@k`, type, requirement and default. It has no `#<uid>` and no settings group; the control's caption, class, starting state and uids are the callee's own and are read from its file.
- **A malleable VI (`.vim`) is shown as the copy each call runs.** LabVIEW saves, in the calling VI, a copy of the `.vim` adapted to each call: its controls have the types wired to the call, and each Type Specialization Structure keeps the subdiagram LabVIEW accepted for them. The entry of a `.vim` has the identity and path of the `.vim`, and (verbose) the connector pane of the copy, so two calls whose copies differ in pane or in an accepted subdiagram are two entries (same identity, one after the other); copies with one pane and the same subdiagrams are one entry. Nothing marks the entry as a copy. After the Terminal lines, verbose adds one `type-specialization#u with (subdiagram=<i>)` line per Type Specialization Structure of the copy, in document order, at the interface's indent: `<i>` is the accepted subdiagram (§8.2) and `#u` the structure's handle uid. Terse shows none of these lines; the JSON form carries them as the entry's `settings` (§12).

```
subvi 'MeasurementServerTests.lvlib:Create Connection Cluster.vim' with (path="../Helpers/Create Connection Cluster.vim")
```
[VI 8 (8.verbose.txt:12). Verbose adds the callee's connector-pane Terminal lines indented under the entry; the entry line itself is the same in both modes, with no closing `:` (§2).]

## 8. Structures

```
<structure kind>#u [with (<settings>)]:
  <structure Terminal lines>     every structure terminal, declared, inputs with their source
  <Shift register lines>         loops
  <Subdiagram lines>             case, event, sequence, disable structures
  <items, Wire lines>            loops and In Place Element: the body directly
```

A structure is a node that declares its own terminals on its own lines, and each subdiagram wires what it drives onto the structure's output terminals inside the subdiagram, never in a merge hoisted to the bottom of the block.

Kinds (closed): `case-structure` (`case-insensitive=True`), `event-structure`, `while-loop` (`stop=if-true|if-false`), `timed-loop` (`stop=if-true|if-false`, as a While Loop), `timed-sequence` (as a Flat Sequence), `for-loop` (`stop=…` when it has a conditional terminal, `parallel=True`, `parallel-instances=<n>`), `flat-sequence`, `stacked-sequence`, `diagram-disable`, `conditional-disable`, `type-specialization`, `in-place-element`. All take the label settings (§7). `for-loop` and `while-loop`, not bare `for` and `while`, so a reader from text languages does not import C's `init; cond; incr`: a LabVIEW For Loop runs `N` times and auto-indexes, and a While Loop checks its condition at the end.

Structure Terminal lines (closed):
```
in selector : <type> [= <source> | unwired]
in N : I32 [with (hidden=True)] [= <source> | unwired]
in P : I32 [with (hidden=True)] = <source> | unwired                         (a For Loop with `parallel=True`)
in timing : <type> [with (hidden=True)]                                      (a Timed Loop or Timed Sequence)
in condition : Boolean [with (hidden=True)]
out i : I32 [with (hidden=True)]
in timeout : I32 = <source> | unwired ; default -1
in dynamic : <type> [= <source> | unwired]
tunnel in<k> : <outside type> [with (mode=indexing, frame=<i>)] [= <source> | unwired]
tunnel out<k> : <outside type> [with (mode=indexing|concatenating, conditional=True, frame=<i>)]
shift-register shift<k> : <type> [with (depth=<n>)] [= <source> | unwired]          (§8.3)
sequence-local local<k> : <type> with (frame=<i>)
tunnel out<k> : <type>                                                           (In Place Element)
```

Terminal ids (closed): `selector`, `N`, `P`, `i` (read only), `condition`, `timing`, `timeout`, `dynamic`, `dynamic-next`, `dynamic-out`, `in<k>`, `out<k>`, `out<k>-condition`, `shift<k>`, `shift<k>-back<j>`, `shift<k>-init-back<j>`, `shift<k>-next`, `shift<k>-out`, `local<k>`; on nodes `init`, `next`, `value`.

- **`<k>`** counts each kind from 0 in the structure's terminal order: `in<k>` over input tunnels, `out<k>` over output tunnels, `shift<k>` over shift registers, `local<k>` over sequence locals. `selector`, `N`, `P`, `timeout`, `dynamic` and `condition` are not counted. [VI 2 #470: terminals 1 (input), 2 (output), 3 (input) are `in0`, `out0`, `in1`.]
- Inside a subdiagram, a tunnel's inner face is read `<handle>::in<k>`; the selector's inner face `<handle>::selector` (VI 2: `case-structure#487::selector` feeds `error in (no error)`).
- **A loop's own terminals** are declared in its block like every structure terminal: `in N` (For Loop), `in P` (a parallel For Loop: the parallel instances terminal, wired or `unwired`, written right after `in N`), `in condition` (While Loop, and a For Loop with a conditional terminal), `out i` (both; declared whether or not the body reads it). `condition` is wired inside the body by a Wire line, `while-loop#u::condition = <source>`, the way an output tunnel is; `i` and `P` are read inside the body as `<loop handle>::i` and `<loop handle>::P` (NI: the P terminal output is the number of instances the loop uses). A For Loop with `parallel=True` declares `in P`, and one that declares `in P` has `parallel=True`; text with one and not the other is a read error naming the loop. `parallel-instances=<n>` is the dialog's count, written whenever the file stores a nonzero one, parallel or not. A hidden one takes `(hidden=True)` in verbose and is left out in terse (§3). Read back, a loop without its `N` (For Loop), `i`, `P` (`parallel=True`) or `condition` (a `stop` setting) has that terminal, hidden. VI 33's While Loop #11697 declares `in condition` and `out i` in its block and wires `while-loop#11697::condition = event-structure#12153::out0` in its body (`33.verbose.txt:373` has the same wire).
- **A Timed Loop's or Timed Sequence's timing terminal** is declared first in its block, `in timing : <type> with (hidden=True)`, with no `= …`: the file wires it from the Input Node's `Timing` output and wires its second face into the Output Node's `Timing` input, and the reader joins both from `object=` and `role=` (§3). Terse leaves the line out.
- **The Event Structure's dynamic event terminals** are four faces of one terminal: `dynamic` outside left (declared, wired from the registration), `::dynamic` inside left (read in a case; its rows name the events, §8.2), `::dynamic-next` inside right (wired in a case by a Wire line; what the registration is after this case), `::dynamic-out` outside right (read after the structure).
- **Flat Sequence tunnels** sit on one frame: `frame=<i>` (`parser/nodes/sequence.py:141-165`, `Tunnel.frame_position`). Event structure tunnels have an inner face per case; no setting.
- **A sequence local** is declared on the Stacked Sequence with its type and `frame=<i>`, the frame whose Wire line writes it; a local no frame wires has no `frame`. It is read inside a frame as `<handle>::local<k>`.
- **In Place Element terminals:** the structure declares each result port as `tunnel out<k>` with its type; the body's value for it is a Wire line `<handle>::out<k> = <source>`. The values its border nodes supply and take are the border nodes' own Terminal lines (§7).
- **In Place Element, border nodes as nodes:** its border nodes are `border-node` nodes in its body (§7), each with its Terminal lines; outside sources wire onto the border node's input terminals; outside readers read `'<NI name>'#u::<terminal>`. Which terminals face outward follows from `side` (`read`: the input faces out; `write`: the output faces out).

### 8.1 Tunnels, and terse declares every one

`tunnel` is LabVIEW's word. A tunnel's declared type is its outside type; `mode=indexing` means the inside reads (input) or builds (output) one element per iteration. Indexing disabled is not written: on an input that is LabVIEW's plain tunnel, on an output Last Value (`models.py:1236-1258`: `PASSTHROUGH` and `LAST_VALUE` are the two disabled cases, told apart by direction). `mode` exists on loop tunnels only (`models.py:1286`). A subdiagram that leaves an output tunnel unwired writes `<structure>::out<k> unwired`: the tunnel passes the data type's default (§4.1).

Terse declares every tunnel, the same as verbose. Goal 3 decides it, not a fork: if terse left out an input tunnel that only passes a value in, the line that reads it would name the outside source in terse (`= front-panel::'application reference (This Application)'`) and the tunnel in verbose (`= case-structure#487::in0`), the same line spelled two ways, which §11 forbids. Terse would also get two forms for one concept, since indexing tunnels, unwired tunnels and shift registers must still be declared. Goal 1 does not decide it (leaving a plain tunnel out changes no meaning); goal 3 does.

```
terse
    case-structure#487:
      in selector : Error = front-panel::'error in (no error)'
      tunnel in0 : VIServerRefnum{Application} = front-panel::'application reference (This Application)'
      tunnel out0 : Error
      case no-error:
        subvi 'Launch VI Tester.vi'#189 : 'VI Tester Project API.lvlib:Launch VI Tester.vi':
          …
          in 'application reference' : VIServerRefnum{Application} = case-structure#487::in0
```
[VI 2 (2.terse.txt:10-14); tunnels checked with `tunnel_sources.py`.]

Cost of declaring every tunnel in terse, measured with `tunnel_cost.py` (upper bounds: unnamed outer inputs include `N` and shift-register left terminals):

| VI | Terse lines without tunnel declarations | Added lines | Growth |
|---|---|---|---|
| 2 | 30 | about 3 | 10% |
| 7 | 752 | 49 (42 inputs + 7 selectors) | 6.5% |
| 15 | 187 | 14 | 7.5% |
| 31 | 331 | 45 (34 + 11) | 13.6% |

### 8.2 Subdiagrams

```
case <case values> [with (<settings>)]:                Case Structure
case <event>, … [with (<settings>)]:                   Event Structure
frame <i>:                                        Flat and Stacked Sequence
subdiagram enabled | disabled:                    Diagram Disable
subdiagram "<condition>" | default [with (active=True)]:   Conditional Disable
subdiagram <i> [with (active=True)]:                   Type Specialization
```

In these forms `[…]` marks an optional part; brackets are never written literally here. A frame or subdiagram index is a bare number after the word, as `pattern 4820` (a bracket would read like an array value).

- **`<case values>`:** values and ranges, comma-separated, `default` last on the Default case, `default` alone when it has no values. Enum: `case 3 'Tool', default:`. String ranges `"a".."c"` (`models.py:1387-1402`). Error-cluster selector: `no-error` (with any listed codes: `no-error, 5, 7..9`) and `error`, the whole error domain, which the file stores as a range open at both ends (`parser/nodes/case.py:172-178`). Subdiagrams are written in stored order; a frame index only for sequences and Type Specialization (`models.py:1513`). `case-structure#487 … case no-error:` is the error case of VI 2 (§16).
- **The running subdiagram:** Diagram Disable's `enabled`; Conditional Disable and Type Specialization `(active=True)` (`parser/nodes/disable.py:27-29`, `:45-50`).
- **`<event>`** is `<event source> '<event name>'`, or `<event source> ?(event-type=0x<8 hex digits>)` when lvkit has no name for the type code; an event carries its stored `regFlags` as the setting `lock-front-panel=` and, when a set bit is not decoded, as the settings item `'regFlags'=0x…` in verbose (below). One form for every event: the Timeout event is `this-application 'Timeout'`, because the file stores every Timeout event with source 4, the application (119 of 119 unique, `event_tally2.py`), and lvkit names type 0x40000001 "Timeout" (`parser/nodes/event.py:95`). The source comes from the event's stored `<source>` (§18: `parser/nodes/event.py:275-290` reads only diagramIdx, ddoUID, type, dynIndex). Tally, de-duplicated by block-diagram content (`event_tally2.py`: 856 files, 155 unique, 156 Event Structures, 895 events):

| Stored `source` | Source | lvnet | Unique events |
|---|---|---|---|
| 3 | a front-panel object by `ddoUID` | `front-panel::'<label>'[#u]`, or `pane#<uid>` for a pane (§2) | 476 (1 pane) |
| 4 | the application | `this-application` | 121 (119 Timeout, 2 Application Instance Close) |
| 5 | this VI | `this-vi` | 87 |
| 1 | a registered event, row `dynIndex` | `<structure>::dynamic.'<row>'` | 211 (185 user events, 25 control, 1 VI) |
| other | not decoded | `?` | none |

  **The other stored fields of an event** (`regflags_tally.py` over 151 unique block diagrams, the same 895 events):
  - `eFlags` follows the source in every entry (3→4, 4→1, 5→2, 1→0 for user events and 4/2 for registered control/VI events): restored, not written.
  - `eSource` is 25 on every User Event (185 of 185: source 1, type 1000) and 0 on every other event: restored, not written.
  - `menuTag` is empty in every entry: not written; a non-empty one would be a parser gap.
  - `regFlags` takes 0x00000000 (187: 110 Timeout, 74 User Event, 3 control), 0x00000001 (609), 0x80000001 (87), 0x80000000 (3: 2 Application Instance Close, 1 Value Change), 0x00000104 (6) and 0x80000104 (3) (the last two only on Value Change, in three VIs, for example `EX/cb7937a8/vi-e3af6ff917fbab8a/vi_BDHb.xml:1722`). No bit is fixed by the source, the type or any other stored field (bit 0x1 is clear on 110 of 115 Timeout events but set on 5, and split on User Events 74 / 111). It is a stored bit field (§2.2). Bit 0x1 is NI's Edit Events option "Lock front panel until the event case for this event completes" (NI, "Ensure That Event Structures Handle Events Whenever Events Occur", https://docs-be.ni.com/api/bundle/labview/page/ensure-that-event-structures-handle-events-whenever-events-occur.html: "By default, LabVIEW locks the front panel of a VI that generates an event"; "You cannot turn off front panel locking for filter events"): written `lock-front-panel=False` when clear, nothing when set. Bits 0x80000000, 0x100 and 0x4 are not decoded, so an event whose value has any of them set also carries `'regFlags'=0x…` with the whole value, after its settings. Examples: `0x00000001` is nothing; `0x00000000` is `(lock-front-panel=False)`; `0x80000001` is `'regFlags'=0x80000001`; `0x00000104` is `(lock-front-panel=False, 'regFlags'=0x00000104)`. The meaning of the other bits is §18.
- **An event the file does not record.** A VI saved before LabVIEW 10 stores no event types: each frame's registration node holds only a terminal for the control the frame handles an event of (`labview-binary-format.md`, "A VI saved by LabVIEW 8.6 stores its heaps in binary format 3"). A frame with that control is `<event source> ?`, as `case front-panel::'Estimate' ?:`; `?` stands for the type, as `?` does for an unstored source. A frame with no control, whose event the file records neither as source nor as type, is `? ?`: `case ? ?:`. Every event frame of such a structure is one of these two forms, so a bare `case:` is a frame of a structure that stores its events and lists none for the frame.
- **Registered events:** a registration row is named by its name in the registration type (`graph/event_registration.py:50-66, 127-148`, a row inside a cluster of registrations `'<cluster row>.<row>'`, one quoted name), `event-structure#<u>::dynamic.'<row>'` (VI 33's #12153 has a single row, `event-structure#12153::dynamic.'Exit'`). The row's position, `@k`, is the stored `dynIndex` minus 1, counted across every row of the registration: it follows the name when the registration has another row of that name (`'Exit'@1`) and stands alone for a row with no name (`event-structure#<u>::dynamic@2`, an array row `#k`). A User Event: `<row> 'User Event'`. A registered event whose `dynIndex` is not stored is `event-structure#<u>::dynamic`.
- **Typedef-instance controls as sources:** the label of a control inside a type definition is read from that control (`parser/nodes/event.py:326-334`; 38 of 476 unique control events are stored this way). lv_icon's frame `[16] Value Change, Value Change` (`lv_icon:1196`) is `case front-panel::'Fill Color' 'Value Change', front-panel::'Line Color' 'Value Change':` (uids 15339 / 15303).
- **Unknown codes** are hex, because the top bits carry meaning: 0x8… filter events such as Panel Close? 0x80000003, 0x4… notify events such as Value Change 0x40000002. Hex appears in exactly two places: the `event-type=0x…` item of an unknown event and a stored bit-field item `'<stored name>'=0x…`; no value is ever spelled in hex.
- Inside a subdiagram: its items, then its Wire lines to the structure's terminals in declaration order.

```
verbose tunnel in2 : I32 with (constant=#12336, constant-format="%.0f") = 100        (in while-loop#11697's block)
terse   tunnel in2 : I32 = 100
        in timeout : I32 = while-loop#11697::in2                                (in event-structure#12153's block, both modes)

        in timeout : I32 unwired ; default -1                                   (event structure 200)

case event-structure#12153::dynamic.'Exit' 'User Event':                  (regFlags 0x00000001)
case front-panel::'Abort' 'Value Change':                                 (regFlags 0x00000001)
case this-vi ?(event-type=0x8000000A), this-vi ?(event-type=0x8000000B):                            (regFlags 0x00000001 each)
case front-panel::'Preview' 'Mouse Down' with (lock-front-panel=False), …:   (regFlags 0x00000000)

verbose case <event> with ('regFlags'=0x80000001):                            (form, regFlags 0x80000001)
verbose case <event> with (lock-front-panel=False, 'regFlags'=0x00000104):  (form, regFlags 0x00000104)
```
[lv_icon frame 11 (`ni-labview-icon-editor/resource/plugins/lv_icon.vi`): its three Mouse Down events store regFlags 0, the lock bit clear; frames 0–10 store 1 (parsed `FrameEvent.lock_panel`, `reg_flags_other`).]
[VI 33 events (33.verbose.txt:258-262, 277-280, 316, 326; lv_icon:878): `EX/f93dae29/vi-0c5061b42f8eb83e/vi_BDHb.xml:3808-3830`. Abort: diagramIdx 2, source 3, ddoUID 10449, type 0x40000002, regFlags 1. Exit: diagramIdx 1, source 1, dynIndex 1, type 1000, eSource 25, regFlags 1. lv_icon frame 4: both entries `source` 5 (This VI), types -2147483638 / -2147483637 = 0x8000000A / 0x8000000B, regFlags 1 and 1, BD XML lines 48115-48124, 48588-48596. Timeout: signal 12340 joins term 4143 to the timeout terminal 12190 (:3905-3909, :1070-1072); 4143 is the inner face of loop tunnel 4140, outer 4150 (:957-968), the loop's third input tunnel (`in2`; inputs 12212, 13298, 4150, 16740, 12448, :887-1000), fed by I32 constant #12336, `ConstValue 00000064`, format `"%.0f"`, no label (:78669-78746).]

### 8.3 Shift registers

```
shift-register shift<k> : <type> [with (depth=<n>)] [= <source> | unwired]
```

In the loop's block. `= <source>` is the initializer; `unwired` means not initialized (`ShiftRegisterSettings.initialized`, `graph/netlist_models.py:300-304`), and the register keeps the value it held when the VI last ran. A stacked shift register (`depth=<n>`): its extra left elements are wired by Wire lines right after the declaration, `<loop>::shift<k>-init-back<j> = <source> | unwired`. Body: `<loop>::shift<k>-next = <source>`. Read `<loop>::shift<k>`, `<loop>::shift<k>-back<j>`; after the loop `<loop>::shift<k>-out`.

```
shift-register shift0 : Error = 'Set Busy.vi'#3792::'error out'          (in for-loop#2031's block)
for-loop#2031::shift0-next = 'Handle Error in Client Generation.vi'#8397::'error out'
```
[VI 7 (7.verbose.txt:336-338). `tunnel_sources.py` on 2031: the one shift register's outer left comes from #3792 `error out`, inner right from #8397 `error out`.]

### 8.4 Front-panel terminals inside a structure

A control or indicator has one terminal on the block diagram. When it sits inside a loop, or inside a case, event, sequence or disable subdiagram, it belongs to that body, not to the VI's own diagram: an indicator is written (once per iteration of a loop, only when its subdiagram runs) and a control is read there. A control's terminal in a body is a `terminal` node (§7); an indicator in a body is wired by a Wire line in that body, `front-panel::'<label>'[#u] = <source>` (§4). A label does not identify a terminal: two indicators or two controls may share one, so a front-panel label carries `#u` whenever another control or indicator has the same label (§3), in both modes. JSON: an `inputs[]` / `outputs[]` entry (and the `connector_pane.terminals` entry of a control or an indicator) of a placed terminal carries `"scope": {"uid": <structure uid>, "frame": <frame value, null for a loop or In Place Element body>}`; an entry on the VI's own diagram has no `scope` key. The body items of JSON do not repeat them.

## 9. Handles and references

**One name per wire end, spelled identically where it is declared and wherever it is read**: follow a wire by searching its handle and terminal and land once.

- **Node handle:** `'<node name>'#<uid>` for a node that runs one named thing (`'Array Size'#73`; an Invoke Node by its method, `'Point To Row Column'#17125`), `<kind>#<uid>` for every other node and structure (`property-node#13975`, `constant#993`, `local-variable#16271`, `case-structure#139`, `feedback-node#7`). The uid is the node's own block-diagram uid. Because a uid is unique in the VI, every handle is unique with no bookkeeping, a repeated copy of one subVI and two same-named VIs in different classes included, and the handle is also the node's identity in a diff (§13). The node's name is its own name, never its label; the author's label is the `label=` setting (§7).
- **Terminal reference:** `<handle>::<terminal>`. The kind is told by form: `::` after `#uid` is a node terminal; after a structure handle a tunnel or other structure terminal (§8); after `front-panel` a control (`front-panel::'<label>'[#u]`, the section's own word). `::` is scope resolution, "the terminal within this instance", and keeps an indexed terminal off the handle's uid, so an index is never read as a decimal fraction of the uid.
- **`@k`** is a terminal's position on its owner (§3), written on a wire end only when the name cannot identify the terminal (empty or repeated), the same in terse and verbose: `'Unbundle By Name'#453::'Node Ref'@1` (§3). An unnamed terminal is `@k` alone.
- **`#<uid>` on a control or indicator label** is its front-panel object uid (its block-diagram terminal's uid is the setting `terminal=#<uid>`, §3): verbose writes it on every front-panel terminal line (a front-panel-only control has no `terminal=`), and the reader keeps it; terse writes it only when the label is not unique on the whole front panel (§3).
- **A component's identity is spelled once, at the declaration:** a subVI's fully qualified `'Class.lvclass:Name.vi'`, a primitive's LabVIEW name. A reference names the handle, never the component.

## 10. Constants, types and values

### 10.1 Constant

```
constant#u : <type> [with (<settings>)] = <value>
```

Settings: `format="…"` (verbose), `unit-label="…"` (the unit a number with units is shown with, §10.2: terse writes it when it is shown, as a shown label; verbose writes every stored one, with `unit-label-visible=False` when hidden) and the label settings. A constant is written inline (`= <value>` on the Terminal line it feeds) in both modes when it has one wire and no shown label; otherwise it has a Constant line, read `constant#u::value`. An inline constant's uid, hidden label, format, unit label and (when different from the terminal's) type are verbose settings on that Terminal or Wire line: `(constant=#1246, constant-label="millisecond multiple")` (§3, §4). So terse and verbose spell the line the same way and verbose only adds settings (§11).

```
verbose constant#16725 : Boolean with (label="return elements?", label-visible=True) = True
terse   constant#16725 : Boolean with (label="return elements?") = True

verbose in 'millisecond multiple'@1 : U32 with (constant=#1246, constant-label="millisecond multiple", constant-format="%.0f") = 100
terse   in 'millisecond multiple' : U32 = 100
```
[VI 33 (33.verbose.txt:289) and VI 15 (15.verbose.txt:150). #16725's label is shown, objFlags 0x171142; #1217's input is fed by term 1246, a `bDConstDCO` whose label "millisecond multiple" is hidden (objFlags 1511754 = 0x17114A): BD XML lines 2950-2972 of VI 15 (`EX/fc48baef/vi-cfb95de895e19b71`); its stored `<format>"%.0f"</format>` at :3001. `constant-format=` is written whenever the file stores a format; checked on #1246, #16859 and #12336, not yet on #356 and #16616 (§17).]

```
verbose in 'number'@1 : EXT{unit="m"} with (constant=#312, constant-format="%#_13g", constant-unit-label="mm") = 0.0009999999999999999999584953855845393
```
[testNumericEXTPQ.vi (JKI-EasyXML): the constant's label parts hold one part of id 65, text "mm" and objFlags 0x371142 (bit 0x8 clear: shown), `vi_BDHb.xml:593-605`; its type descriptor is `UnitFloatExt` with `PhysUnit Val1="3" Val2="1"`. The unit label is not the constant's own label: the constant stores no other label, so it has none.]

### 10.2 Types and the `types:` entries (closed list, with the parts of each)

- Numbers: `I8` … `U64`, `SGL`, `DBL`, `EXT`, `CSG`, `CDB`, `CXT` (`models.py:1532-1546`); a floating-point or complex number with units is its word with the type part `unit="<unit>"`, NI's unit syntax (a space multiplies, `^` is the power, never `/`): `EXT{unit="m"}`, `DBL{unit="m s^-1"}`, `SGL{unit="s"}`. The stored type is `UnitFloat32|UnitFloat64|UnitFloatExt|UnitComplex64|UnitComplex128|UnitComplexExt` with one `PhysUnit` per factor, `Val1` the base unit id and `Val2` its power, written in stored order. `data/physical_units.json` names the base ids lvkit decoded (3 `m`, 2 `s`: id 3 sits beside the unit labels `mm` and `in`, id 2 beside `h` and `us`, in the sample corpus); a unit with another id keeps its stored pairs, `unit=?(base-units=[5^1])`, and a unit the file does not record is `unit=?`. A unit symbol the table lacks is a read error. The value itself is stored in SI; the unit a constant or control is shown with is the setting `unit-label` (§3, §10.1); `FixedPoint{signed|unsigned, word-length=<bits>, integer-word-length=<bits>}`, NI's "Encoding", "Word length" and "Integer word length" (docs-be.ni.com/bundle/labview/page/configuring-fixed-point-numbers.html): `FixedPoint{signed, word-length=32, integer-word-length=16}`.
- `Boolean`, `String`, `Path`, `Variant`, `Picture`, `Void`, `Error`, `LabVIEWObject`, `TimeStamp`; `SubString`, the string a primitive such as Search/Split String returns that points into another string, and `SubArray{<element type>[, dimensions=<n>]}`, the array view of Reverse 1D Array, Rotate and Split, written exactly as `Array{…}` is.
- A stored type kind NI does not name is a plain descriptive word of lvkit's own, unquoted like `U32`: the kind's own name spelled out: `AlignmentMarker`, `Block`, `TypeBlock`, `VoidBlock`, `AlignedBlock`, `RepeatedBlock`, `Pointer`, `PointerTo`, `ExtData`, `ArrayDataPointer`, `ArrayInterface`, `InterfaceToData`. What a pointer holds is not written (the graph does not keep it). `?` stays for what lvkit cannot identify.
- Waveforms (`data/measure_data.json`): `Waveform{<number type>}`, `DigitalWaveform`, `DigitalData`, `DynamicData`.
- `Array{<element type>[, dimensions=<n>][, dimension-sizes=[…]][, element-default=<value>]}`: `dimensions=` written when more than 1, `dimensions=?` when the file stores none (`models.py:407`); `dimension-sizes=` written only when a dimension has a fixed length (`LVType.dimension_sizes`), one item per dimension in dimension order, a length or `variable` (NI's "dimension size", Initialize Array): `Array{DBL, dimensions=2}`, `Array{I32, dimension-sizes=[2]}` (Array Size's output on a 2-D array, Merge Diff Images.vi), `Array{DBL, dimensions=2, dimension-sizes=[1024, variable]}`. `element-default=` is written on an array of clusters in a control file when the cluster a new element holds (the array control's template) differs from the cluster's own default; its value is that cluster, written as a cluster value (§10.3): `Array{TypeDef{'Message Element Metadata.ctl'}, element-default=Cluster('Protobuf Index'=1, 'MessageElementType'=4 'StringValue')}`. Without it a new element holds the cluster's default.
- `Cluster{'<field>' : <type>, …}`; an unlabelled field `@k : <type>` (`models.py:805`). An anonymous cluster inline lists its fields' types the same way, so a named type reachable only through an anonymous cluster's field is recoverable from the text; an error cluster stays the opaque `Error`.
- `Enum{<representation>, '<item>', …}`; `Ring{<representation>, '<item>'=<n>, …}`: the representation is the first part (`U8`, `U16`, `U32`, …), both modes. A ring's items belong to the control or constant, not the wire (`graph/construction.py:148-156`): a ring control or constant has the `Ring{…}` type, a wire from it the plain number type. With no items loaded: `Enum{<representation>, ?}`, or `Enum{?}` when the representation is not stored either. A ring item shown disabled is named in `disabled-items=['<item>', …]`, the last part of the braces: `Ring{U16, 'DC'=0, 'AC'=1, disabled-items=['AC']}`; an enum has none.
- **Type parts come from the type table, except that a control's own items (a ring's) and its reference record extend its type; labels stay settings.** A reference's stored class, I/O name type and library are part of its type (the type table stores them); a reference control's own record (what the control's file stores beside the type) extends the type's braces, flat, after the type parts, as a ring's items do: `[dll-name='<name>'][, dll-path="<path>"][, session-class=Session(…)]`, a part the file does not store not written; a record that stores nothing beyond the nested `IOName{…}`'s kind writes nothing. The file's `variantIndex` is the `Index` of the VI's own `STR` section that annotates the session, a number of that file: it is joined to the section's `session-class=` when the VI is read and is not written. `out 'DO Task'#1431@16 : UserDefinedTagRefnum{'Task', IOName{daqmx-task-name}, type-name='NIDAQ', session-class=Session(display-filter=4104)}`. The record's kind is the nested `IOName{…}`'s (a control's `tagType` equals its own Tag type's kind in 1,829 of 1,829 controls); a control whose reference stores no I/O name type (`VISAResourceNameRefnum{'Instr'}`, `FirstClient=0`) writes it as the named part `io-name : IOName{<kind>}` first: `constant#331 : VISAResourceNameRefnum{'Instr', io-name : IOName{visa-resource-name}, session-class=Session(…)}`. Not written, because they are derived: `FirstClient` (the I/O name type is nested or it is not), the Tag's `Prop1` (always `0xFFFFFFFF`) and its Void variant. `Session(…)` writes the session annotation's attributes: `type-class`, `class-string`, `sub-type-class`, `device` (names), `display-filter`, `is-rt-context`, `project-filter` (numbers), `other=['<name>'="<text>", …]`.
- `IOName{<kind>[, '<name>']}` is the I/O name type (a Tag type), nested in a reference or alone (`Array{IOName{daqmx-device-name}}`): `kind` is the stored tag kind in pylabview's words, lowercase with dashes (`daqmx-task-name`, `ivi-logical-name`, `visa-resource-name`, `user-defined`, …), `?(tag-kind=<n>)` for a number that names none (`IOName{?(tag-kind=15)}`); a user-defined kind also writes the name it carries (`IOName{user-defined, 'IMAQdx'}`, the Tag's own `Ident`).
- `Set{<type>}`, `Map{key : <type>, value : <type>}` (NI's "key" and "value", Insert Into Map; ` : ` binds a type): `Map{key : String, value : I32}`; an unknown member type is `?`.
- File-backed named types: `TypeDef{'<identity>'}`, `Class{'<identity>'}`: the full identity, one spelling everywhere; every class a type names gets a `uses:` entry. A LabVIEW class value is `Class{…}` (`parser/td_pool.py:423-425`, `RefType="UDClassInst"`): a class value, not a reference.
- A typedef instance whose definition differs from its `types:` entry is written `TypeDef{'<identity>' : <definition>}`, the definition spelled as `type '<identity>' : <definition>` spells it; a `constant-type=` value, a `uses:` connector-pane line and a node's or structure's terminal do so ("One typedef, one copy per VI file", below). In Add Remove Test.vi (DCAF-DAQModule) the constant on `input cluster` holds a `Line.ctl` instance whose `Parameters.ctl` has `'in terminal configuration (V)' : I32` where the `types:` entry of `Parameters.ctl` has a `Ring{I32, …}`, so the setting reads `constant-type=TypeDef{'DAQmx Module Configuration.lvclass:Line.ctl' : Cluster{…, 'Parameters' : TypeDef{'DAQmx Module Configuration.lvclass:Parameters.ctl' : Cluster{…}}, …}}`.
- **A bare quoted name in a type position names a type defined in this text**: a `types:` entry, or a `uses:` VI as a call's type (`subvi 'X.vi'#189 : 'Lib:X.vi':`). A file-backed named type is never bare: `TypeDef{'<identity>'}`, `Class{'<identity>'}`.
- An error cluster: `Error`, when its three fields are labelled exactly `status`, `code` and `source`; one that labels them otherwise (`Status`, `Code`, `Source`) is the plain `Cluster{'Status' : Boolean, …}`. An error cluster that is a typedef instance is `TypeDef{'…'}` in both modes, whose `types:` entry reads `type '…' : Error` (`models.py:809-811`): the same spelling in both modes; terse lists that `types:` entry because its lines use the name.
- **A repeated unnamed type is defined once.** A type whose braces carry a list (`Cluster`, `Enum`, `Ring`, `ConnectorPane`, `UserEventRefnum` and `EventRegistrationRefnum` with parts, a `VIServerRefnum` with parts beyond its class, `Map`) that one VI's verbose text writes 2 or more times is a `types:` entry `type '<TypeWord> <n>' : <definition>`, written `'<TypeWord> <n>'` at every use, nested positions included: `in 'App Data'@9 : 'Cluster 1'`, `Array{'Cluster 1'}`, `VIServerRefnum{VI, connector-pane : 'ConnectorPane 1'}`. `<TypeWord>` is the word the definition starts with; `<n>` counts that word from 1 in the order of first use in the verbose text. Two uses are one type when their definitions (a control's view, each typedef in it written by its structure when its copy is not its `types:` entry) are the same text, whatever view their positions write, so a type on a wire and in a `types:` entry has one name, and the entry defines it in that control view. A wrapper of one type (`Array`, `SubArray`, `Set`, `QueueRefnum`, `DataValueRefnum`, `DataLogFileRefnum`, `VIServerRefnum{VI}`), `Error`, `TypeDef{…}`, `Class{…}` and `?(…)` are never named, and a type written once is written where it is read. Outer types are named first; a type inside a repeated outer type is written once, in the outer's definition, so it is counted again after the outer is named (20.vi's six Rings stay inline once their `Cluster` is named; 33.vi's `UserEventRefnum{'resultStatusChanged', …}` is still written outside its 98-use cluster and is named). Terse text uses the names the verbose text gets and lists the entries its lines use, so its numbers may skip. `types:` lists the typedef identities first, then these entries by type word and number (`'Cluster 2'` before `'Cluster 10'`). The reader reads a bare name that is such an entry as that entry's definition, a new type at each use with no typedef identity, so the names exist in the text only and never reach a diff or a compare. A generated name holds only inside its own text: it is not a LabVIEW type, and another VI's text numbers its own. describe, JSON and MCP results write the types in full.
- A type lvkit could not read: `?(reason="…")` (`models.py:431-433`): the reason is all the text says of it, so a round trip compares such a type by its reason.
- References (`refnum_kinds.py:51-76`), with what each part is:

| Type word | Parts |
|---|---|
| `OccurrenceRefnum`, `MenuRefnum`, `DataSocketRefnum`, `ByteStreamFileRefnum`, `TCPNetworkConnectionRefnum`, `UDPNetworkConnectionRefnum`, `IrDANetworkConnectionRefnum`, `BluetoothNetworkConnectionRefnum`, `AutomationRefnum`, `EventCallbackRefnum`, `IMAQSessionRefnum`, `TDMSFileRefnum` | none |
| `VIServerRefnum` | the reference's VI Server class (every VI Server reference, `RefType="LVObjCtl"`, 3,404 of 3,404 nodes; NI's phrase "VI Server refnums", `data/vilib/application-control.json:507`; maintainer 2026-12-02: "Project is the same level as VI and Application" — NI's VI Server Class Hierarchy has seven roots, Application, Generic, Project, ProjectItem, Scene, Variable, VI, https://docs-be.ni.com/api/bundle/labview-api-ref/page/properties-and-methods/vi-server/class-hierarchy.html). The class word, in this order: (1) 1 Application, 2 VI (`parser/type_mapping.py:33-36`); numbers 3–56 NI's Class ID table name as the table spells it (`data/control_classes.json`); (2) any other number, its row in one fixed table lvkit ships (§18): the class name in NI's hierarchy that the stored node class names of that number equal exactly in the corpus (`exact_classes.py`: 0x49 Project, 71 of 71 rows; 0x4A ProjectItem, 0x50 Library, 0x4018 CaseStructure, …). The table is keyed by the number alone, so a front-panel reference control, a constant and a Property Node of one number read the same class word, whether or not that object stores a class name; 0x41 is `SubPanel` on every reference, including the 2 rows whose node stores `'SubPnl'` (kept as `stored-class='SubPnl'`, §7); (3) a number not in the table is `?(class-id=<decimal>)` (§2.2), never an abbreviation expanded by guess (0x42 "Tree" stays `?(class-id=66)`): `VIServerRefnum{?(class-id=66), value : String}`. Then, when strict (a nested data type is stored), a named part, `name : type` as a Map's `value : <type>`: `value : <type>` for a control reference, `connector-pane : <type>` for a VI reference, whose connector pane is a Function type written `ConnectorPane{pattern=<id>, <item>, …}` (below): `VIServerRefnum{Application}`, `VIServerRefnum{VI}`, `VIServerRefnum{Project}`, `VIServerRefnum{Boolean}`, `VIServerRefnum{MCListbox, value : I32}`, `VIServerRefnum{VI, connector-pane : ConnectorPane{pattern=4815, in 'error in (no error)'@8 : Error, out 'error out'@0 : Error}}`. `pattern=<id>` is the pane's pattern id (4800 + the stored `Pattern` shifted right 3 bits, `parser/flags.py`; 4815 on 2,980 of 3,500 own panes). Each item is the `uses:` connector-pane line's own form (§7a, `in|out '<label>'@k : <type> [required|optional|dynamic-dispatch]`, recommended unwritten, §5; an unlabelled slot `in @3 : String`) in the order `uses:` lists a callee's pane (inputs, then outputs, each in `interface_order.ordered_interface`'s order); a slot whose type follows other slots' types ends with ` with (follows=[@11, @12])`, always a position list (§11.4). An unused (Void) slot is not written; the slot count and `HasThrall` are derived (the slots of `pattern=<id>` are the cells of `data/connector_pane_patterns.json`, `connector_pane_geometry.get_pattern`, as for a call's unused slots, §7a; `HasThrall` is set exactly when a slot follows another). The reader restores the slots in slot order; a `dynamic-dispatch` slot restores required (input) or recommended (output). `ConnectorPane` with no braces is a Function type whose pane was not read; `ConnectorPane{}` is a pane with no used slot. A named type a slot uses has its `types:` entry like any other. The pane stands in a reference, not by a callee's path: a reference stores a pane, and one pane equals the own pane of many VIs. One word, because a word per class would collide: the VISAResourceName control class and the VISA refnum would both be `VISAResourceNameRefnum`. A class word keeps NI's spelling, so `VIServerRefnum{VIRefNum}` (a reference to a VI refnum control; no corpus node) differs from `VIServerRefnum{VI}`. |
| `DataLogFileRefnum`, `QueueRefnum`, `NotifierRefnum`, `DataValueRefnum` | one type |
| `VISAResourceNameRefnum`, `IVIRefnum`, `UserDefinedTagRefnum`, `UserDefinedRefnum`, `UserDefinedTagFltRefnum` | the stored class (the reference type's `Ident`, quoted: `'Task'`, `'Instr'`, `'niDCPower'`, `'XML_Node'`), the I/O name type (`IOName{…}`, nested in the reference), then `type-name='<library>'` (the type's `TypeName`: `'NIDAQ'`, `'IMAQdx'`, `'DOMUserDefRef'`); each part the file does not store is left out, so a reference with none is the bare word: `UserDefinedTagRefnum{'Task', IOName{daqmx-task-name}, type-name='NIDAQ'}`, `UserDefinedTagRefnum{'DAQmx System', type-name='NIDAQ'}`, `VISAResourceNameRefnum{'Instr', IOName{visa-resource-name}}`, `IVIRefnum{'niDCPower', IOName{ivi-logical-name}}`, `UserDefinedRefnum{type-name='FPGA Interface Dynamic'}`, `UserDefinedTagFltRefnum` |
| `DotNetRefnum` | the .NET class, a name. NI calls it ".NET Refnum"; a type word starts with a capital letter (§2), so the `.` is written `Dot` (`DotNet` is also the word the VI file stores) |
| `UserEventRefnum` | `'<event name>' : <type>` |
| `EventRegistrationRefnum` | rows `<row> <event> : <type>`, row a name path or `@k` (§8.2), event a name or `?(event-type=0x<8 hex digits>)` |
| `Refnum` | none for a reference of no particular kind (stored `Generic`, `refnum_kinds.py:79`); the stored kind, a name, then its type when it has one, for a kind lvkit cannot name: `Refnum{'FIFORef', I32}` (`refnum_kinds.py`) |

**`types:` entries**

```
type '<identity or name>' : <definition>
```

A named type's full structure is written once, in `types:`, so a terminal line stays readable and every named type can be rebuilt from the text. Verbose lists every named type reachable anywhere in the VI (the boundary, every node's terminals, `uses:` dependency interfaces), sorted by identity; terse lists the named types its lines use. The section is flat: one entry per identity, a named sub-type by name (never re-inlined, so a self-referential type cannot recurse forever), an anonymous composite expanded fully, a scalar as its own word. A type with no field list loaded, or an enum or ring with no member list loaded (an unresolved reference), is the honest `Cluster{?}` / `Enum{?}`, never a guess. A `types:` entry carries no path: a typedef's path, as the file that uses it stores it, is the `path` setting of the `uses:` entry of the same identity (§7a), and reading restores each typedef's path from that entry.

```
type 'SupportClass_Action.ctl' : Enum{U16, 'Default', 'Move Selection', 'Glyph Library', 'Tool'}
type 'NI Session Management V1 Client.lvlib:Session Reservation.lvclass:Connection.ctl' : Cluster{'pin or relay name' : String, 'site' : I32, 'instrument type id' : String, 'channel' : String}
```
[VI 11 (11.verbose.txt:157, :313) and VI 8 (8.verbose.txt:75). `term_type.py` on #396: kind enum, `UnitUInt16`, typedef `SupportClass_Action.ctl`.]

**One typedef, one copy per VI file.** Each VI file stores its own copy of every typedef it uses, and a copy stays as it was until the VI is re-saved against the changed `.ctl`, so two files can hold two versions of one identity (DCAF `Write Lines.vi`'s `Line.ctl` has one `channel` where its callee `Get Line Name.vi`'s has `Channel Array`). The `types:` entry of an identity is the copy of the VI the text is of: its connector pane, then its block diagram, and a dependency's copy only for an identity the VI does not use itself. The entry is a control's type. A position a wire carries (a node's terminal, a structure's terminal, a feedback node's held value) reads the entry as its wire view: a ring is its number type (its items belong to the control) and a reference has no record of its control (`session-class=…`), reaching into cluster fields, array and reference elements and a map's value, so `access mode : TypeDef{'VISA Open Access Mode.ctl'}` on the connector pane is a `Ring{U32, …}` and the same `TypeDef{'VISA Open Access Mode.ctl'}` on a Bundle By Name input is `U32`. A copy that differs from the entry in its position's view (a `uses:` connector-pane line holds the dependency's copy; a node's terminal can hold another) is written `TypeDef{'<identity>' : <definition>}`, naming only the nested typedefs whose own copy differs in that way by their structure and the others by name, and its definition is a repeated unnamed type when written twice: `in 'Line in'@11 : TypeDef{'DAQmx Module Configuration.lvclass:Line.ctl' : 'Cluster 3'}`. "Differs" is the inequality of the two types as the round trip compares them (`netlist_compare.types_equal`). A value written for a position (a default, a constant) is read as a value of that position's type. A constant is a control's value, so its own type is the control view of its position's wire type: each typedef in it that is the wire view of its `types:` entry is that entry, with its ring items and reference record, and the reader rebuilds it the same way (`lvnet_named_types.control_view`); `constant-type=` is written only when the constant's copy is not that, and then with its structure, so a ring typedef's constant on a terminal that says `TypeDef{'VISA Open Access Mode.ctl'}` has no `constant-type=`.

### 10.3 Values (closed list, with each constructor's items)

- Numbers as stored, decimal, fewest digits that read back at the type's width; `-0.0`, `NaN`, `Inf`, `-Inf`. Complex: `CDB(x=<number>, y=<number>)`, NI's x and y of "x + iy" (Re/Im To Complex): `CDB(x=1.5, y=-2.0)`. Fixed-point: decimal.
- `True`, `False`; `"string"`; `NotAPath`; `NotARefnum`.
- `Path("<text>")`: components joined by `/`; an absolute path starts with `/` (`parser/metadata.py:591-595`: path type 0 absolute, 1 relative). The empty path is `Path("")` (`metadata.py:545-546`). An empty component, which goes up a level, is `..`; a `/`, `\` or `"` inside a component has a backslash in front of it. A saved path of a type that is none of these is unreadable and is `?(reason="…")`, like any value the file stores that lvkit cannot read.
- `TimeStamp("<ISO 8601 UTC>")` (fewest fraction digits that read back to the stored fraction).
- Enum and ring: `<n> '<item>'`, also inside clusters, arrays and case values; a value that is no item is the bare number.
- Array: `[<value>, …]`, nested one level per dimension. An empty array is `[]`; an empty array whose stored sizes are not all 0, which the brackets cannot show, is `Array(dimension-sizes=[0, 3])`, the same keyword as the type's (`models.py` `EmptyArray`).
- Cluster: `Cluster('<field>'=<value>, …)`, an unnamed field `@k=<value>`, a repeated one `'<field>'@k=<value>` (the name kept, as on a terminal), for every cluster, anonymous or typedef (the line gives the type). `Error()`, `Error('status'=True, 'code'=2, 'source'="msg")`. A field at its data type's default is left out when the type is known, in both modes, so a class's private data at its defaults is `Cluster()`; every field is written when the type is missing.
- A class object: `Class{'<the object's own class>'}('<field>'=<value>, …)`: the object's class, which can be a child of the wire's class or sit on a `LabVIEWObject` wire (`33.verbose.txt:222`).
- `Variant()`, `Variant(value : <type> = <value>, '<attribute>'=<variant>, …)` (the data's type and value first, then named attributes, each another variant: `Variant(value : I32 = 5, 'units'=Variant(value : String = "V"))`; `models.py:163-172`). Read: "a Variant of a value, which has type I32 and is 5, with attribute units".
- `Set(<value>, …)`; `Map(<key value>=<value>, …)`.
- `Waveform{DBL}('t0'=…, 'dt'=…, 'Y'=[…])` (`measure_data.py:10-14`).
- `Picture()` empty; a picture with content: `Picture(Operation(code=<n>, PictureBytes("<base64 of its payload>")), …)`, one `Operation` per stored record, the operation number only: no file stores a name for it (the Picture type is a header, a size and a label, pylabview `LVdatatype.py:1506-1527`; a record is a u16 code, a length and the payload, `picture_records.py`).
- Not decoded: `?(reason="…")`, including an array whose values are not kept (`ValuesNotKept`, `models.py:61-82`).

```
verbose in 'Support'.'Action'@4 : TypeDef{'SupportClass_Action.ctl'} with (constant=#356, constant-label="Action") = 3 'Tool'
terse   in 'Support'.'Action' : TypeDef{'SupportClass_Action.ctl'} = 3 'Tool'
```
[VI 11 (11.verbose.txt:157). `node_terms.py` on #396: Bundle By Name, terminal 4 `field_path='Support.Action'`, fed by constant #356; the element sits in the cluster field `Support`, so its name is the path `'Support'.'Action'` (§3). #356's label "Action" is hidden (objFlags 1507662 = 0x17014E, `EX/671ffc3f/vi-c06bd86ef214c2ac/vi_BDHb.xml:1922-1946`). Its handle is `function 'Bundle By Name'#396` (element terminals are inputs).]

## 11. Terse and verbose

Only **lvnet and JSON** have the two modes and are lossless targets. `text` is human-only, not a lossless target: its omissions (no wiring, no locals) are by design; an agent needing full understanding uses lvnet or JSON.

**One syntax.** Verbose adds lines, settings and the `?(…)` stored-field items, and never respells a line; the closing `:` belongs to the line kind, not the mode (§2). Terse is the complete dataflow program (every node, terminal, wire, type, value, structure and control flow) and never drops anything that changes what the VI does.

### 11.1 What verbose adds

The `language=` / `text-encoding=` settings, `pattern`, `uses:` connector-pane lines and `type-specialization` lines, `label-visible=` and hidden labels, hidden terminals' lines (§3; a hidden loop `N`, `condition` or `i` too), control and wire descriptions, `primitive-id=`, `property-code=`, `method-code=`, `object-method-id=`, `class-type=`, every stored-field item `'<field>'=0x…`, the `constant…=` settings, `terminal=`, `class=` where terse leaves it out (§3), every `stored-class=` (front-panel controls, border nodes, Property and Invoke Nodes), and the full `types:` (terse lists the named types its lines use). Both modes carry everything else.

The parser reads both modes by one rule and never needs to know which one it reads: it rebuilds what the text writes, and a setting the text does not write takes the value of §11.4's "Not written when" column. Terse leaves out the facts listed above, so a model rebuilt from terse lacks them (a hidden label, a control's stored class); verbose leaves nothing out, so only verbose rebuilds the whole graph, and the checks of §18 run on verbose text.

### 11.2 Descriptions and labels

`description "<text>"` lines.
- **VI description:** the first line inside `vi '…':`, both modes. A multi-line one is stored as `<Chunk>` children (VI 28 `vi.xml:323-330`) and is a parser gap (§18: `parser/metadata.py:227-229` reads it as whitespace).
- **Control description:** verbose, indented under the front-panel Terminal line, which is unchanged (§2). Stored (`vi_FPHb.xml` `<description>`, VI 29 `:585-591`); a parser gap (§18: `parser/fp_starting_properties.py:68-73` reads only the tip strip). Control descriptions are mostly NI's error-cluster text, about 300 characters on nearly every VI, which is why they are verbose only.
- **Wire description:** verbose, §4 (stored on a `signal`, VI 33 BD `:84679`; read by `parser/wire_description.py`, carried on `NetRef.description`, written and read by `graph/lvnet_wire_description.py`).
- **Never** the "node description" lvkit copies onto a call from its catalogue or the callee (`graph/construction.py:969-985`, `:1446-1449`): it is not stored in this VI.
- **Labels** are settings on the node or structure (§7).

### 11.3 What verbose does not carry

So "lossless" has a stated boundary: everything else on the graph is carried, and the check of §18 enforces it.

| Fact | Where lvkit holds it | Why not carried |
|---|---|---|
| VI properties, health, tags, class context | `graph/netlist_models.py:1107-1124` | deferred by the maintainer |
| tabbing position, combo strings, other starting properties | `models.py:1147-1172` | with VI properties |
| the case LabVIEW last displayed | `graph/models.py:331-335` | editor state |
| structure / frame background colour, free label colour, constant shown as icon | `graph/models.py:322`, `models.py:1417`, `graph/models.py:512-515`, `:531-536` | appearance |
| free label attachment | `graph/models.py:531-536` | until its link to a node is decoded |
| enum item descriptions, a type's description and descriptor label | `models.py:780`, `:430-438` | with VI properties |
| a type's position in the VI's type table | `LVType.type_id`, `models.py:415-418` | where the file keeps the type descriptor; it ties a typedef instance to its file (`graph/type_records.py:139-140`), which lvnet names by its identity, `TypeDef{'<identity>'}`, and its `uses:` entry (§7a, §10.2) |
| a node terminal's own uid | the terminal `id` in the graph | a node terminal is identified by its node's uid and its index (`@k`, §3); the check in §18 compares terminals by (node uid, index). A front-panel terminal's uids are carried (§3) |
| layout: bounds, positions, sizes, wire routes | `graph/models.py` bounds fields, render layout | appearance |
| a subVI call's unwired `Void` terminal | the call's terminal list | the `pattern=` of its `uses:` entry (or its own) gives the slot, so the reader rebuilds it (§3, §7a, `graph/lvnet_reconstruct_slots.py`). Every other node's is written in verbose text (§3) |
| `eFlags`, `eSource` of an event | the event's stored fields | restored: fixed by the source and the event type in every unique event (§8.2) |

### 11.4 Keywords and settings (closed lists)

Section words: `vi`, `control-file`, `uses`, `front-panel`, `block-diagram`, `types`, `type`, `pattern`, `pane`, `description`. `uses:` kinds (`graph/netlist_models.py:1002-1007`): `subvi` (a `.vim` too), `type-def`, `class`, `global`, `library`, `assembly`. Line words: `in`, `out`, `with`, `tunnel`, `shift-register`, `sequence-local`, `case`, `frame`, `subdiagram`, `unwired`, `default`, `default-behavior`, `note`, `no-error`, `error`, `enabled`, `disabled`, `this-vi`, `this-application`, `required`, `optional`, `dynamic-dispatch`; node and structure kinds (§7, §8). `timeout` is a terminal id only (§8); the Timeout event is `this-application 'Timeout'` (§8.2).

| Setting | Value | Not written when |
|---|---|---|
| `stop` | `if-true`, `if-false` | — |
| `mode` (loop tunnel) | `indexing`, `concatenating` | indexing disabled |
| `mode` (Compound Arithmetic) | `add`, `multiply`, `and`, `or`, `xor`, `?` | — |
| `convention`, `thread`, `side` | `stdcall`/`c`, `ui`/`any`, `read`/`write` | — |
| `disabled` | `disabled`, `disabled-and-grayed-out`, `?` | enabled |
| `visible` | `False`, `?` | `True` |
| `mechanical-action`, `element-mechanical-action` | `switch-when-released`, `switch-until-released`, `latch-when-pressed`, `latch-when-released`, `latch-until-released`, `?` | Switch When Pressed |
| `status` (`control-file`, `type-def`) | `control`, `type-def`, `strict-type-def` (LabVIEW's Type Def. Status words) | `type-def` entries: `type-def` |
| `regular-expression`, `convert-eol`, `read-lines`, `include-lower-limit`, `include-upper-limit` | `True`, `False` | the value of a newly placed node: `False`, except `convert-eol` and `include-lower-limit`: `True` |
| `parallel`, `conditional`, `case-insensitive`, `inverted`, `caption-visible`, `unit-label-visible`, `constant-unit-label-visible`, `missing`, `active`, `hidden` | `True`, `False` | `False` (`caption-visible`, `unit-label-visible`, `constant-unit-label-visible`: `True`) |
| `label-visible` | `True`, `False` | verbose always writes it with `label` |
| `delay`, `depth`, `parallel-instances`, `subdiagram`, `primitive-id`, `method-code`, `frame`, `language`, `pattern` (on `subvi`, `express-vi` and their `uses:` entry) | number or `?` | — |
| `property-code` | `[<number>, …]` | — |
| `dotnet-type` | a quoted assembly-qualified .NET type name | not a .NET node's terminal, or a `DotNetRefnum{…}` terminal |
| `object` (on `function`, `border-node`, `event-data-node`, `event-filter-node`), `rows`, `follows` | a position list: `[@0, @2..@4, @7]`, each `@k` a terminal position, a run of three or more consecutive positions `@a..@b` | verbose only (`object`, `rows`); a node with no rows |
| `class`, `element-class` | a class word (§2) | in terse: §3 |
| `polymorphic`, `stored-class`, `element-stored-class` | name | `stored-class`, `element-stored-class` in terse (never written) |
| `label`, `caption`, `text`, `configuration`, `format`, `found`, `path`, `reason`, `library`, `object-method-id`, `text-encoding`, `constant-label`, `constant-format`, `unit-label`, `constant-unit-label` | string | — |
| `role` (on `function`) | `input`, `left-data`, `right-data`, `output` | — |
| `object` (on `function` with `role`) | `timed-loop#<uid>`, `timed-sequence#<uid>` | — |
| `object` | `front-panel::'<label>'[#u]`, `this-vi`, `this-application`, `'<VI identity>'`, `'<global VI>'::front-panel::'<label>'[#u]`, `'<library>'::'<variable>'`, `?` | — |
| `initializer-on` | a loop handle | — |
| `constant`, `pair`, `terminal` | `#<uid>` | — |
| `constant-type`, `class-type` | a type | not written when equal to the terminal's type (`constant-type`) or the reference's type (`class-type`) |

A setting's value is one of these kinds; brackets inside it nest (§2.2).

## 12. JSON form

(A `.ctl` control's JSON form is not the netlist below: `typedef_to_dict` (`graph/netlist_json.py`) is `{typedef, path, kind, type, default, fields, uses, owned_by?}`, returned by `describe --format json` and the MCP `read_ctl`; §2.1 is its lvnet text.)

The same model, serialized. Top level: `vi`, `connector_pane.terminals[]` (`name`/`type`/`direction`/`index`/`required`/`default`), `body[]`, `outputs[]` (`name`/`source`), plus `properties`/`health`/`class_context`. A body item's `kind` is `"instance"` or `"scope"`. An `"instance"` carries `node_kind` (the node's kind, §7), `handle` (the node's handle, §9), the fully qualified `component`, and its `inputs[]`/`outputs[]` ports, each with its terminal's `index` on the node (§3) and a faithful `type` (plus any per-node annotations). A Formula Node or Expression Node carries its text as `script`. An instance, a scope, a feedback node and a shift register each carry `settings`, an object of the same `name: value` items as the header's `(<settings>)` (§2.2), every setting by its lvnet name with defaults included (`{}` for a node with none). A scope carries `scope_kind` (the structure kind of §8: `case-structure`, `for-loop`, `while-loop`, …), `selector`, `frames[]` (`label`, `value` stable key, `is_default`, `passthrough`, `body[]`, and for an Event Structure's frame `events[]`: `source` (`kind` and its fields), `type_code`, `lock_front_panel`, `reg_flags_other`), and `outputs[]`, one per structure terminal that a subdiagram wires, its `kind` the lvnet word for it: `"tunnel"` (a case or loop output tunnel), `"shift-register"`; an In Place Element scope's `outputs[]` carry one `"tunnel"` entry per result port. JSON keys and values use lvnet's words, and verbose JSON carries everything verbose lvnet carries; §18 lists where the form above does not yet (the `"instance"` / `"scope"` kinds and `script` among them).

Verbose (`-v`/`verbose=True`) adds, on top of everything terse carries, the JSON counterparts of lvnet's own verbose-only elements, **never present, not even as an empty value, in non-verbose output**:

- `connector_pane.terminals[]` gain `wiring_rule` (`required`, `recommended`, `optional`, `dynamic-dispatch` or `unknown`, §5, in place of the always-present terse `required: bool` collapse).
- A top-level `dependencies[]`, the `uses:` manifest: one entry per directly referenced file, `{kind, qualified, path}` (`kind` is the `uses:` kind, §7a), plus `pattern` on a `subvi` entry whose calls record one; a resolved `subvi` entry also carries `interface[]`, its own connector pane, ordered inputs then outputs, each `{name, type, direction, lv_type?}` (omitted entirely, never `[]`, for a `class`/`type-def` dependency or an unresolved `subvi`); the entry of a malleable VI's saved copy that has Type Specialization Structures also carries `settings`: `[{"subdiagram": N, "uid": "<uid>"}, ...]`, the `subdiagram=` setting and `#u` of each `type-specialization` line (§7a).
- Every terminal that carries a structured type (`connector_pane.terminals[]`, boundary `inputs[]`/`outputs[]`, a dependency's own `interface[]`, and each body instance's wired `inputs[]`/`outputs[]`) gains an `lv_type` object alongside its existing flattened `type` string: a direct recursive mirror of the `LVType` dataclass itself (`kind`, `underlying_type`, `ref_type`, `classname`, `values` (enum/ring members keyed by name with explicit ordinals), `fields` (cluster fields with their own nested `type`), `element_type`, `dimensions`, `typedef_path`, `typedef_name`, `description`, `measure_flavor`). Unlike lvnet's `types:` section (one entry per named type, referenced by name to stay line-length-sane in text), the JSON form nests each type's full structure inline at every occurrence: JSON has no line-length pressure forcing a by-name indirection, so repetition costs nothing and every terminal is self-contained. `lv_type` is omitted (never `null`) when the underlying type did not resolve.

## 13. Diff

The diff is a **structured tree on the same netlist model**, not primarily a gutter-annotated text. Reshape the netlist and you reshape the diff tree; they are designed together. Named handles and stable node identity (the handle's uid, §9) make a diff **proportional to the edit**: an added node is one added block; a rewire is one changed line; nothing cascades. A `+`/`-`/`~` gutter for lvnet text is not designed (§17).

## 14. Presentation (a view concern, not a second text form)

One lossless text form; density lives in the viewer.

- **Folding:** the text is block-structured by indentation, so the viewer collapses a `subvi`, a subdiagram, a whole `case-structure` or `for-loop` for free.
- **Optional compact one-liner:** a viewer toggle, not a different text form: one line per node, wired terminals inline, unwired defaults hidden until expanded.
- **Column alignment** is a viewer choice, because padding means nothing (§2.2). A viewer aligning a terminal block's name and type columns should cap the width, so one long type (a 300-member named enum rendered anonymously, or just one long name) does not stretch every sibling line's column out to match it. Naming a type once in `types:` (§10.2) usually avoids the long case entirely.

Density never costs data.

## 15. `.lvnet` file and syntax coloring

- **`.lvnet`** is the format name and the syntax-highlighting trigger.
- **No colors are shipped.** A highlighter tags tokens with standard TextMate scopes (`entity.name.function` for node functions, `keyword.control`, `variable.other`, `entity.name.class` for callees and classes, `string`, `keyword.operator`) and the reader's own theme paints them. The tokens it tells apart are §2.2's kinds: `like-this` words, `LikeThis` words, quoted names and strings.
- **CLI:** `lvkit describe --format lvnet [-v]` produces exactly this text (terse by default; `-v` / `--verbose` adds everything §11.1 lists). The MCP `read_vi` tool mirrors it via `format="lvnet"` (plus `verbose=True`).

## 16. Golden reference render

The two examples to build against are real renders of corpus VIs, each line checked against the VI's XML or graph.

### A whole small VI: Empty 1D Array (Boolean)__ogtk.vi (16.verbose.txt:1-13)

Verbose:
```
vi 'Empty 1D Array (Boolean)__ogtk.vi' with (language=0):
  description "Returns TRUE if Array is empty (any dimension has length equal zero). Otherwise, this function returns FALSE."
  front-panel:
    pattern 4820
    in 'Array'#12@2 : Array{Boolean} required with (class=Array, element-class=Boolean, terminal=#66)
    out 'Empty Array?'#8@7 : Boolean with (class=Boolean, terminal=#56)
    free-label#42 with (text="Empty Array.vi\n\nReturns TRUE if Array is empty (any dimension has length equal zero). Otherwise, this function returns FALSE.\n\nPlease visit http://www.OpenG.org …")
  block-diagram:
    function 'Array Size'#73 with (primitive-id=1809):
      out 'size(s)'@0 : I32
      in 'array'@1 : Array{Boolean} = front-panel::'Array'
    function 'Equal To 0?'#59 with (primitive-id=1113):
      out 'x = 0?'@0 : Boolean
      in 'x'@1 : I32 = 'Array Size'#73::'size(s)'
    front-panel::'Empty Array?' = 'Equal To 0?'#59::'x = 0?'
```

Terse is the same without `with (language=0)`, `pattern 4820`, the `#u` on the front-panel labels (neither label repeats), and the `class=`, `element-class=`, `terminal=` and `primitive-id=` settings, and the `@k` of every node terminal line whose name is unique on the node (a line left with no settings has no `with`):
```
vi 'Empty 1D Array (Boolean)__ogtk.vi':
  description "Returns TRUE if Array is empty (any dimension has length equal zero). Otherwise, this function returns FALSE."
  front-panel:
    in 'Array'@2 : Array{Boolean} required
    out 'Empty Array?'@7 : Boolean
    free-label#42 with (text="Empty Array.vi\n\nReturns TRUE if Array is empty (any dimension has length equal zero). Otherwise, this function returns FALSE.\n\nPlease visit http://www.OpenG.org …")
  block-diagram:
    function 'Array Size'#73:
      out 'size(s)' : I32
      in 'array' : Array{Boolean} = front-panel::'Array'
    function 'Equal To 0?'#59:
      out 'x = 0?' : Boolean
      in 'x' : I32 = 'Array Size'#73::'size(s)'
    front-panel::'Empty Array?' = 'Equal To 0?'#59::'x = 0?'
```
The free label is in both modes; the `…` here only shortens the page: the line holds the whole stored text (the OpenG licence).

[description: `vi.xml:352` of that VI; `language=0`: its `vers` resource, `Language="0"` (`EX/f93dae29/vi-bae81b3572ca61c0/vi.xml:309`); classes: FP XML `indArr`, `stdBool` ×2 → Array, Boolean (`data/control_classes.json:77-80, 97-100`); uids: `fp_classes.py` (`fp_dco_uid` 12 / 8, terminal id 66 / 56); free label: FP XML `:85-125`, `class="label" uid="42"`, objFlags 0x160007 (shown); primResID 1809 / 1113: BD XML lines 30, 57; terminal order output 0, input 1 on both nodes: probe on #73 and #59. Rows follow the node's terminal order, so a function's output can come first (§3). No `; default` on either control: their stored defaults `[]` and `False` (`fp_classes.py`) are the data type's defaults (§3).]

### Structures, tunnels, labels, a subVI call: Project Open VI Tester.vi (2.verbose.txt:14-34)

Verbose:
```
case-structure#487:
  in selector : Error = front-panel::'error in (no error)'
  tunnel in0 : VIServerRefnum{Application} = front-panel::'application reference (This Application)'
  tunnel out0 : Error
  case no-error:
    subvi 'Launch VI Tester.vi'#189 : 'VI Tester Project API.lvlib:Launch VI Tester.vi' with (label="Launch VI Tester.vi", label-visible=False):
      out 'error out'@0 : Error
      out 'Opened UI?'@2 : Boolean
      out 'VI Tester Ref'@3 : VIServerRefnum{VI}
      in 'error in (no error)'@8 : Error = case-structure#487::selector
      in 'application reference'@11 : VIServerRefnum{Application} = case-structure#487::in0
    case-structure#470 with (label="UI Opened?", label-visible=True):
      in selector : Boolean = 'Launch VI Tester.vi'#189::'Opened UI?'
      tunnel in0 : Error = 'Launch VI Tester.vi'#189::'error out'
      tunnel out0 : Error
      tunnel in1 : VIServerRefnum{VI} = 'Launch VI Tester.vi'#189::'VI Tester Ref'
      case False:
        free-label#473 with (text="UI Already open or error")
        case-structure#470::out0 = case-structure#470::in0
      case True:
        case-structure#470::out0 = case-structure#470::in0
    case-structure#487::out0 = case-structure#470::out0
  case error:
    case-structure#487::out0 = case-structure#487::selector
front-panel::'error out' = case-structure#487::out0
```

Terse is the same, except `subvi 'Launch VI Tester.vi'#189 : '…'` has no label settings (its label is hidden) and has no `@k` (names unique on the node), and the inner structure's line is `case-structure#470 with (label="UI Opened?"):`.

[#470: selector ← #189 `Opened UI?`; terminal 1 ← `error out` (→ `in0`), terminal 2 output (→ `out0`), terminal 3 ← `VI Tester Ref` (→ `in1`): `tunnel_sources.py` on 470. #487: selector ← `error in (no error)`, terminal 1 ← `application reference (This Application)`: same script. #189's inputs 8 and 11 are fed from #487's inner terminals (same script); its outputs are terminals 0, 2 and 3 (terminal 2's wire, signal 758, ends at #470's terminal 690, the selector); its other slots are unwired `Void` (not written, §3), so `@2`, `@8` and `@11` follow a slot with no line (`EX/f93dae29/vi-49e8e9455f57863c/vi_BDHb.xml:297-420`, `:491`). Labels: #189 hidden (objFlags 0x26154B), #470 shown (0x171142), #487 none: BD XML. Free label #473 "UI Already open or error" sits in diagram 674, the first subdiagram (False) of #470 (`EX/cb7937a8/vi-49e8e9455f57863c/vi_BDHb.xml:150-163`, objFlags 0x170002, shown).]

## 17. Not verified, and open

- `constant-format=` on #356 and #16616 (checked only on #1246, #16859 and #12336).
- Whether the Event Filter Node's cluster pair carries the hidden bit.
- A real nested registration-row example (`dynamic.'<cluster row>'.'<row>'`).
- VI 16's free label: whether its stored line breaks are `\n` or `\r\n`, and its size in terse (one licence label per OpenG VI, written whole in both modes).
- The meaning of `regFlags` bits 0x80000000, 0x100 and 0x4 (carried as `'regFlags'=0x…`, §8.2).
- The empty relative path (no sample checked).
- Border node classes for Array Split / Replace Subarrays, Waveform Unbundle / Bundle Elements, Variant To / From Element and Variant Attribute Get / Replace (no class mapped in lvkit; the sample pair classes are `arrayPoserInterface`, `clusterPoserInterface`, `dataValRefPoserInterface`, `matchPoserInterface`); where Mark As Modifier is stored.
- That a hidden loop `condition` occurs (only `i`, `N`, `cond` kinds are named in `graph/models.py:353-357`; not counted in the samples).
- `language` values other than 0 in the samples (the table is lvkit's, `text_encoding.py:41-47`).
- A property row's read / write direction from its `propItem` objFlags 1 (§7, #1044): inferred from two rows, not tallied.
- The 5 rows reading a LabVIEW class through a Data Value Reference (`refvsrow.py`): no example traced in §7.
- **Undecoded stored bits of a strict VI reference's connector pane** (not written, as D14's list above): a slot's flags other than `0x100` (output), `0x800` (recommended), `0x1000` (required) and `0x8000` (dynamic dispatch): `0x200` on inputs and `0x400` on outputs, the low nibble `0x1`-`0xF` on outputs (a per-pattern terminal number: `8 + slot` on pattern `0x78`), `0x20`, `0x10000`, `0x20000` (414 strict references, 2,068 used slots; the same type holds different values, so they are not derived from the type); the pane's `FuncFlags` (`0x300` on 397 references, `0x200` on 16, `0x0` on 1; it differs between a VI's own pane and a reference to it); the low 3 bits of `Pattern` (0 or 2; 2 on 22 of 414 references; the pattern id carries only the high bits). Evidence: `.tmp/holistic/d16_review.md`. No strict reference in the corpus stores `0x8000`, so `dynamic-dispatch` on a reference is tested on a tiny diagram only.
- **Undecoded stored bits of a function's own object flags.** Only the options `data/function_options.json` lists are written (§7); a bit no option explains is not written until a public source or an algorithm proves it: `0x80` / `0x200` / `0x280` on functions and subVI calls, `0x1000`, the `0x10000` family on comparison and arithmetic functions (`0x20000`, `0x40000`, `0x80000`), `0x1000000` on string and array functions (and on File Dialog, beside `0x2000000`).
- **Timed Loop and Timed Sequence, not decoded or not exercised:** the Single-Cycle bit of a Timed Loop; the meaning of the data nodes' own shown-state flag (0x1000; every node is drawn at its stored bounds, nothing is guessed about which state is hidden); a structure that does not wire its timing chain (0 of 146 stored structures: the writer fails with an lvkit error, so no text exists for one); a Timed Loop with more than one diagram and a Timed Sequence with more than one frame (a load problem and a gap; every stored one has exactly one); a structure whose data node tags are incomplete (its data nodes get no `role=`).
- **A data node's `object=` in JSON is a handle string**, like `initializer-on`; it converts with the other lvnet text held in JSON strings (below).
- **Not exercised: a hidden `P`.** `in P` takes `(hidden=True)` like `in N` (bit 0x800000 of the inner terminal's flags); no corpus loop hides its P (all 38 P terminals are shown), so the form is untested on real data.
- Not designed: VI properties, health and class-context lines (§11.3); a `+`/`-`/`~` gutter for lvnet text (§13); which remarks lvkit writes as `; note "…"` (§6; the candidates are an output nothing reads and a control nothing reads) and their text; constructs lvkit does not model yet (Call By Reference, MathScript); collapsing a tunnel whose subdiagrams are all identical to one plain wire versus showing it per subdiagram.

- **Open: JSON values JSON cannot hold exactly** (NaN, Inf, EXT digits, integers past 2^53, Path, TimeStamp, an enum item, Not a Refnum). The rest are JSON's own types (`true`, `0`, `"abc"`, arrays, objects; maintainer 2026-12-03: "why would we use \"True\" for a bool instead of how a bool is stored in json?").
- **Open: the JSON form (§12).** Decision E5 (keys and values in lvnet's words, each port's terminal index, the same losslessness check) and the maintainer's 2026-12-04 "plain structured data … lvnet words for keys": no lvnet text inside a JSON string (`'Launch VI Tester.vi'#189`, `case-structure#487.out0`); `lv_type` today uses internal names (`underlying_type`, `NumInt32`, `type_id`).
- **Open: wording.** The spec's word "handle" (§9 and 34 other places) is replaced by what the line shows: the kind, the name, the uid.

## 18. Implementation work

The implementation writes and reads the language above, and closes these gaps in the parser and model.

**The losslessness check.** Verbose is lossless only if the graph can be rebuilt from it, and comparing text to text cannot show that: a rebuilder can invent a field the renderer never reads (`lvnet_reconstruct.py:14-16`) (`tests/test_lvnet_reconstruct.py:157-165` compares text to text). The check is deterministic: generate, parse, compare graphs.
1. model → verbose text → parse → rebuilt model, compared field by field to the original model, excluding only §11.3's list; run on tiny-XML tests per construct and on the 33 samples. The same check runs on verbose JSON (§12), the other lossless form: model → JSON → load → rebuilt model.
2. graph → model, field by field (this catches the repeated-terminal-name loss at `netlist_build.py:231-254`).
3. file → parser coverage: tally XML element names per object class over the extracted sample XML against the elements the parser reads; every unread element is read or listed as excluded with a reason (this catches the event `<source>`, `event.py:275-290`, and array dimension sizes, `td_pool.py:327`).

**Parser and model gaps to close:**
- Event Filter Node printed as Event Data Node; `regFlags` bits 0x80000000, 0x100 and 0x4 not decoded (carried as `'regFlags'=…`, §8.2).
- Front-panel free labels reach the front-panel renderer (`ParsedFPLabel`, `parser/models.py:859`, read in `parser/fp_structure.py`) but not the graph lvnet is built from: the block-diagram parse reads free labels from the block diagram only (`parser/vi.py:578-587`), and no `graph/` module refers to them (grep). VI 16 FP XML `:85-96`, uid 42.
- Border node pairs (`<poser uid>`, `…PoserInterface`) are not kept in the graph (no `Flange` / `poser` read in `parser/nodes/`).
- A Bundle / Unbundle By Name element's cluster path is kept as one `.`-joined string (`graph/op_walk.py:157`, `models.py:928-932`): keep the segments, so a field name holding `.` is not split (§3).
- Whether the file stores an In Place Element node's Mark As Modifier option, and where, is not read (NI's In Place Element page names it).
- Descriptions: multi-line VI description, control descriptions (§11.2).
- Static VI Reference target is not in the netlist model (`graph/models.py:490-492`; no use in `netlist_build.py` / `render_lvnet.py`, grep).
- Array dimension sizes are skipped (`parser/td_pool.py:327`); `dimensions=ndims or 1` turns a stored 0 into 1 (`:336`); empty multi-dimensional array shapes.
- Repeated terminal names collapse in the netlist model (`netlist_build.py:231-254`).
- In Place Element: the outside wire into a border node is lost (`13.verbose.txt:19-20`), and so is the pairing of its two halves.
- VI Server reference classes: only Application and VI are read from `CtlFlags` (`parser/type_mapping.py:31-36`, `labview-binary-format.md:2015`); every other number is read as no class. The implementation reads all of them, by the rule of §10.2: 1 and 2 are Application and VI; 3–56 are NI's Class ID table spelling (`data/control_classes.json:4-58`); any other number by one fixed table lvkit ships, keyed by the number, each row the NI hierarchy class name that the stored node class names of that number equal exactly, with its corpus count (generated by `lvnet-evidence/exact_classes.py`; the table's rows and their evidence go into `labview-binary-format.md`'s `CtlFlags` section); a number not in the table is `?(class-id=<n>)`. NI's class hierarchy page names classes above 56 (Project, ProjectItem, Library, SubPanel, …) but gives no numbers.
- The JSON form (§12) is not yet lossless or in lvnet's words, and nothing reads it back:
  - a node terminal's index is not in its ports (VI 2's `Launch VI Tester.vi` #189 wires terminals 0, 2, 3, 8 and 11 of 12; its JSON `inputs[]` / `outputs[]` carry names only);
  - it has no place for hidden terminals, descriptions, `label-visible`, an inline constant's `constant=` settings or `regFlags`;
  - its words are not lvnet's: `kind` `"instance"` / `"scope"`, `scope_kind` `case` / `for` / …, output `kind` `"select"` / `"shift"` / `"collect"`, `script` (lvnet `text=`), `is_default` / `passthrough`, terse `required: bool` (lvnet's requirement words, §5), and the type-specialization `settings` keys `frame` / `id`;
  - `graph/netlist_json.py` only writes (`netlist_to_dict`, `:507`); the check of item 1 above needs a loader that reads verbose JSON back into the model.
- A loop's `condition` and `i` are declared in its block (§8); today's renderer wires `loop_<uid>::condition` with no declaration (`33.verbose.txt:373`).
- A property row's class type, `<omidTypeDesc>` on `propItemInfo`, is not read (no hit for `omidTypeDesc` in `src/lvkit`, grep); it is needed for `class-type=` (§7).
- A reference kind lvkit cannot name keeps its kind and its type (`Refnum{'<RefType>', <type>}`, `refnum_kinds.py`).
- Waveform, Timestamp and Dynamic Data flavors print `MeasureData`; EXT values read into 64-bit floats (`parser/vi.py:2827-2841`); complex printed `(1+2j)` (`parser/vi.py:3148-3158`); fixed-point not decoded.
- A label element with no text read (VI 21 Call Library Function Node #230).
- The `control-file` module (§2.1) is emitted only: no parser or round-trip check reads it.
- The VS Code text view highlights the first word of each line from a fixed word set (`editors/vscode/extension.js:447-470`); it follows §11.4's closed list.

The same model backs the diff tree (§13), so the netlist and the diff are designed together: stable node uid and handle.
