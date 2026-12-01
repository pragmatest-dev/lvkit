# lvnet — the netlist language (design spec)

> **Status:** originally reconstructed 2026-08-26 from the design conversation
> (session `38451279`) after the original uncommitted draft was lost, and now
> **implemented and shipped** as `render_lvnet` (`src/lvkit/graph/render_lvnet.py`)
> — `lvkit describe --format lvnet [-v]` and the MCP `read_vi` tool's
> `format="lvnet"` both produce exactly this surface (§15); a parser
> (`lvnet_parse.py`) and full-model reconstructor (`lvnet_reconstruct.py`)
> round-trip it back to a `NetlistModule` (§1). The OLD `render_netlist`
> (`gamma`/`mu`/`eta`, `:=`) still exists as the deprecated `--format netlist`
> alias. This is the durable record of the language, kept in sync with the
> shipped renderer as it evolves — sections marked **OPEN** are the genuine
> remaining gaps, not the whole document. Companion durable record:
> `memory/project_netlist_is_a_schematic.md`.
>
> **Last synced 2026-08-29** — captured the name-safety/name-quoting rule (§4),
> complex-constant control-char line-safety (§10), qualified-name whitespace
> normalization (§7a), the In-Place-Element **scope** rendering (§8, no longer
> OPEN), and the terse↔lossless closure note (§11).

## 1. What it is, and why

**Inspired by netlists and hardware description languages**, because LabVIEW is
dataflow: its nodes behave like asynchronous components connected by wires. When a
construct needs syntax, look first at how netlists and HDLs (VHDL, Verilog, FIRRTL)
express it — an unconnected port, a declared port type, a named net.

**Three goals decide every syntax choice** (maintainer, 2026-12-01):
- **Lossless** — verbose always reads back to the same graph; nothing the VI stores
  is dropped, and no form means two things.
- **Clear** — one read of one VI's text makes its logic understandable to a person
  and to an AI, without looking anything up for the common case.
- **Consistent** — reuse an existing form and rule before adding one; the same
  concept is spelled the same way in every type and every structure, inside a
  cluster as on a terminal.
- **Terse and verbose are one syntax at two levels of information.** Verbose adds
  lines, fields and values; it never spells the same thing differently.

A **generated, lossless, textual IR of a VI**. LabVIEW dataflow *is* a schematic
— nodes are parts, wires are nets, everything runs concurrently — so the netlist
represents it as connectivity (parts + named nets), never as sequential `:=`
assignments.

**Prior art: FIRRTL** ("Flexible Intermediate Representation for RTL", UC
Berkeley / Chisel). We borrow its *structure* — typed ports, node instances,
connections, registers, `when`/`else` ≈ case frames, primitive-op nodes — but
write **100% LabVIEW vocabulary**. You do **not** need to know FIRRTL to read an
lvnet file; none of FIRRTL's words survive into the surface. The analogy is
`VHDL : FIRRTL ≈ C : LLVM IR` — our netlist is *generated from* the VI, so an IR
(FIRRTL) is the right model, not a hand-written HDL (VHDL). Rejected alternatives:
SPICE/BLIF (no types/control flow), EDIF (LISP-y, machine-only), gate-level
Verilog (no control flow), Yosys RTLIL (verbose, tool-facing).

**Lossless only if emitted from the graph.** The current emitter builds from the
`Operation` projection — a codegen-oriented *thumbnail* that has already dropped
facts (disable-structure kind, `displayed_frame`, hidden loop terminals, Event
Filter-vs-Data, local-variable read/write, `primResID`-as-data, the `wiring_rule`
tri-state → a bool, structured `LVType` → one opaque string). So a lossless
lvnet **must emit straight from the full `GraphNode` model + `VIContext`
facets** — never `Operation`, never `describe --format json` (which collapses the
tri-state to `required: bool`). "No reason to start lossy — start full and throw
away per format on the way out."

**The gate is GRAPH-IDENTITY round-trip, not merely text stability.** It is not
enough for `render_lvnet(reconstruct_module(parse_lvnet(T)), verbose=True) == T`
(byte-identical re-render — a real, necessary gate, but a proxy: two different
models can render to identical text if a field the renderer never reads happens
to differ). The stronger, decisive gate is that `reconstruct_module(parse_lvnet(
render_lvnet(m, verbose=True)))` recovers the SAME graph identity `m` itself
carried — every node/constant/local-variable's own trailing BD `uid`, every
structure's (case/for-loop/while-loop/flat-sequence/stacked-sequence/diagram-
disable/conditional-disable/type-specialization/event-structure) own `uid`, the
connector pane's `pattern_id`, every connector-pane terminal's own pane `index`
(on-pane and off-pane alike), and every net reference resolving to the SAME
producer by identity — not just a model that happens to re-render to the same
bytes. `tests/test_lvnet_identity.py` is this gate; `tests/test_lvnet_
reconstruct.py`'s byte-identity check is kept alongside it as the weaker,
necessary-but-not-sufficient proof. See §8's `(id <uid>)` structure-header
annotation below for the piece that closes the gap this gate exists to catch:
a structure that drives no output net spelling its own uid (every sequence/
disabled/event structure; a case/loop with no output tunnel or shift register)
otherwise has no way to recover its identity from the text at all.

## 2. Document skeleton

The document mirrors LabVIEW's own two-pane mental model — a `front-panel :`
section (the connector pane's identity + boundary terminals) followed by a
`block-diagram :` section (the body) — rather than spelling the boundary
terminals loose under the `vi :` header:

```
vi <VIName.vi> :
  uses :                                 # dependency manifest (§7a), OPTIONAL -- omitted with no deps
    <kind> <qualified-identity>   [; <stored-path>]   [(missing)] [(found <path>)]   # marks: verbose only
  front-panel :                          # OPTIONAL -- omitted when there is nothing to show at all
    pattern : <conId>                    # ConnectorPane.pattern_id, OMITTED when unknown
    in   <name> : <Type> [<requirement>] [starts-hidden] [starts-disabled|starts-grayed-out] [mech-<action>] [default <value>] [caption [hidden] "<text>"] @<index>   # on-pane boundary terminal (§3)
    out  <name> : <Type>                                   @<index>
    in   <name> : <Type>                                              # OFF-pane terminal -- no `@<index>`
  block-diagram :                        # ALWAYS present
    <keyword> <handle> : <component>       # a node's DECLARATION line (§7)
      in   <name> : <Type> [= <driver> | unwired [; default <value>]]   # its terminal lines (§3)
      out  <name> : <Type>
    <structure> :                          # a structure opens an indented block (§8)
      …
    <out name> = <source-net>            # boundary outputs driven at the end of block-diagram
  types :                                # verbose-only lossless footnote (§10.1), OPTIONAL
    <Name> = <lossless-def>   [; ./path]
```

- **`vi <name> :`** header (top-level VI).
- **`uses :`** dependency manifest (§7a) — a plain reference list of every
  external file this VI directly depends on, right after the header.
  Present in BOTH terse and verbose (it's the first "element" of the
  terse/verbose design — a later, verbose-only element adds each
  dependency's own inline interface/type structure on top). Omitted
  entirely when the VI has no dependencies. LAYOUT IS PROVISIONAL: this
  placement (right after the header) is where it lands until every element
  of the design exists and the maintainer picks final section ordering.
- **`front-panel :`** — the connector pane's own identity (`pattern :
  <conId>`, omitted when unknown) followed by the boundary terminals: `in `
  lines then `out` lines, each carrying a trailing `@<index>` pane-slot
  column (the terminal's `ConnectorPaneTerminal.index` — present in BOTH
  terse and verbose, since pane-slot identity is structural, not a
  lossless-verbosity nicety), then any OFF-pane front-panel controls/
  indicators (a control/indicator that exists on the front panel but was
  never wired onto the connector pane) as their own group, with no
  `@<index>` (they have no pane slot). Omitted entirely — no header at all —
  when there is nothing to show: no pattern, no on-pane terminals, and no
  off-pane terminals (a top-level/main VI with an empty connector pane and
  no front-panel objects). A boundary input whose default is notable
  renders it into the name: `in error in (no error) : Error`.
  A row's trailing clauses, in order, are `[<requirement>]`, the start state (`starts-hidden`, then `starts-disabled` or `starts-grayed-out`, for a control hidden / disabled / disabled and grayed out when the VI starts; verbose), a Boolean's non-default Mechanical Action (`mech-switch-when-released` ... `mech-latch-until-released`; verbose) and
  `default <value>` (verbose; written only when the value is not the type's empty value, §4), then the front-panel caption (verbose), then
  the `@<index>` column. The caption clause is `caption "<text>"` for a
  caption that is shown and `caption hidden "<text>"` for one that is set but
  not shown; it is written for every control/indicator that has a caption
  (on-pane and off-pane alike), and omitted when none is set. `<text>` uses
  the string-literal escaping (§4), so a multi-line caption, or one that
  contains `"` or `\`, stays on one physical line. The label (`<name>`)
  remains the control's identity; the caption is display text only.
- **`block-diagram :`** (always present) — the body, in graph order
  (`_node_order_key`), followed by the indicator-drive lines of the terminals on
  the VI's own diagram at its end: `<out name> = <source-net>`
  (`error out = case_139::out0`). So an indicator is declared once (in
  `front-panel :`) and driven once — follow its net name to connect the two. An
  indicator whose terminal sits inside a loop or a case, event, sequence or
  disable frame has its drive line in that body instead (see "Front-panel
  terminals inside a structure", §8). An off-pane indicator that something drives
  gets a drive line too (after the on-pane outputs'); an off-pane indicator
  nothing drives has none. An off-pane control's net is named by its label, like
  an on-pane one.
- **`types :`** (§10.1, verbose-only) — the bottom lossless-types footnote,
  omitted entirely when the VI has no named types.
- **Indentation is structural** — 2 spaces per scope level; blocks open with a
  `… :` header and nest by indent (enables editor folding for free).

### 2.1 The typedef module (`.ctl`)

(A control is not a `vi`: this section is its module, in place of the `vi <Name> :`
skeleton above. The JSON form of a control is `typedef_to_dict` — §12.)

A `.ctl` control has no block diagram, so its document is a `typedef` module,
not a `vi` one — emitted by `lvkit describe --format lvnet <file.ctl>` and the
MCP `read_ctl(format="lvnet")` (`graph/lvnet_typedef.py`):

```
typedef <Name.ctl> :
  uses :                                 # §7a manifest of the typedefs/classes it references, OPTIONAL
    <kind> <qualified-identity>   [; <stored-path>]   # the path the control stores
  type : <lossless-def>                  # the root type in the §10.1 grammar, ALWAYS present
  default <value>                        # a scalar / enum / ring control's own default, OPTIONAL
  fields :                               # a cluster's fields, OPTIONAL
    <name> : <type-ref> [default <value>]
      <nested field> : …                 # a nested cluster / array-of-cluster indents its own fields
  types :                                # verbose-only §10.1 footnote of the NAMED types the fields reach
    <Name> = <lossless-def>   [; ./path]
```

A field's `<type-ref>` is the §10 reference form (a named type by name, an
anonymous composite in the lossless grammar); its `default` is the value the
control's front panel records — a `String` value as an escaped quoted literal
(`lvnet_literal_token`, the same escaping a VI's defaults use), a number bare, an
enum/ring item name (or other word) as a name token (`lvnet_name_token`: bare when it is
a safe identifier, quoted and escaped otherwise), a saved array as `[a, b]` (each element
by the same rule). Unlike a VI terminal — whose default quotes any string — an enum
item is not quoted as a string: a control's default is an item of its own type. The
`uses :` paths are relative to the control's own directory; `types :` entries carry the
type's own `typedef_path` as recorded (already project-relative). Sections are left out when empty, so a
control loaded alone never shows an empty `uses :`. **Emit only:** no parser or
round-trip gate exists for this module yet.

## 3. The terminal line (core grammar)

A terminal line composes up to four parts:

```
<in |out> <name> : <Type> [<requirement>] [ = <driver> | unwired [; default <value>] ] [; <annotation>]
```

- **`in `/`out`** — 3-char, space-padded keyword on *every* terminal line, at
  the VI boundary and on each node. A node's outputs list `out <name> : <Type>`
  with **no** driver (their value flows out by net name).
- **`: <Type>`** — the faithful LVType on **every** terminal, wired or not
  (§8). Never dropped, never a Python type.
- **`<requirement>`** — the three-state connector `wiring_rule` (§5).
- **wired vs unwired** — the operator (§4).
- **`; <annotation>`** — trailing comment (§6).

The other core line is the **node-declaration line** — the header that names a
node and (for most kinds) owns a block of terminal lines:

```
<kind> <handle> [ : <more-specific-type> ] [ (<settings>) ] [; <annotation>]
```

- **`<kind>`** — the node category (`subVI`/`function`/`constant`/`property-node`/
  `feedback-node`/…), **always present**. It's the invariant discriminator: it
  tells you how to read the rest *before* you read it, it's greppable, and it's the
  only identifier a node with no more-specific-type (a register) has.
- **`<handle>`** — the instance label (§9).
- **`: <more-specific-type>`** — OPTIONAL: *which* one within the kind — the VI a
  `subVI` calls, the primitive an `Add` is, a `constant`'s data type, the object a
  `property-node` acts on (§7). A **state register** (`shift-register`,
  `feedback-node`) has none, so its `:` simply opens the block.
- **`(<settings>)`** — OPTIONAL: the node's or structure's settings, the last thing
  on the header before the block-opening ` :` or a `;` annotation (a verbose
  `(id <uid>)`, §8, sits between the settings and the ` :`). The rule below.

**Settings.** `(<settings>)` is `name=value` items joined by `, `, with NO spaces
around the `=` (the spaced ` = ` stays the binding/driver operator, §4; `enum{m = 2}`
already uses a bare `=`).

- Every item is name plus value (no bare flags). The `=` in every item is what makes
  a trailing group the settings slot BY SHAPE: a reader takes a header's trailing
  parenthesised group (outside quotes, balanced, after a space) as the settings when
  every item has the shape `<lowercase-hyphenated name>=<value>`, and as part of the
  name otherwise (`Wait (ms)`, `Random Number (0-1)`).
- `name` is a lowercase hyphenated word from the settings table of that header's kind.
  A setting is named with NI's own word for it on that node (Compound Arithmetic's
  `mode`, from "Change Mode" and "the default mode is Add"), and one concept keeps
  one word on every node that has it (`initialized` on Feedback Nodes and shift
  registers, `stop` on While and For Loops).
  `value` is a §4 literal: `True`/`False`, a number, a quoted string, a bare enum
  item (name-safety rule, §4), or `?` when the file's value could not be read.
- A setting at its default is omitted and restored by the reader; a setting with no
  default always prints. Order is the table's order.
- An unknown name, a repeated name, or a value of the wrong type is a parse error that
  names the kind's allowed settings. A header name whose bare spelling would END in a
  group of that shape is quoted (§4), so the shape never reads a name as settings.

| Header | Setting | Value (default) | Public NI term |
|---|---|---|---|
| `function` (Compound Arithmetic) | `mode` | `add`/`multiply`/`and`/`or`/`xor`/`?`; no default | Compound Arithmetic modes |
| `while-loop` | `stop` | `if-true` (Stop if True) / `if-false` (Continue if True); no default | While Loop: "Stop if True" / "Continue if True" |
| `for-loop` | `stop` | as a While Loop; set only with a conditional terminal | For Loop conditional terminal |
| | `parallel` | bool (`False`) | "parallel For Loop iterations" |
| | `parallel-instances` | int (unset until the file records one) | "Number of generated parallel loop instances" |
| `case` | `case-insensitive` | bool (`False`) | "Case Insensitive Match", Creating a Case Structure to Execute Conditional Code |
| `feedback-node` | `delay` | int or `?`; no default | Feedback Node: how many iterations the value is held |
| | `initialized` | bool (`True`) | Feedback Node initializer terminal |
| `shift-register` | `initialized` | bool (`True`) | Shift register initialization |
| `shared-variable` | `path` | quoted string (unset for a single-process variable) | Shared Variable Node Properties, "Path" |

Examples: `function Compound_Arithmetic_203 : Compound Arithmetic (mode=or)`,
`while-loop (stop=if-true) :`, `for-loop (parallel=True, parallel-instances=4) :`,
`feedback-node fb0 (delay=1, initialized=False) :`,
`shift-register loop_146::shift0 (initialized=False) :`,
`shared-variable h : Lib::Var : read (path="<path>")`, `case sel (case-insensitive=True) :`.
A problem with a node, `(unreadable "<reason>")`, is not a setting: it comes before the
settings (`shared-variable h : Lib::Var : read (unreadable "<reason>")`).

Its indented `in`/`out` terminal lines (or `init`/`each`) follow.

## 4. The binding operator `=` (the decisive rule)

`=` means **"connected to a driver," and nothing else.** `unwired` means "not
connected," and nothing else, so an unwired input is never disguised as a wire to a
signal named `""`. `default` (outside a case frame header, where it is LabVIEW's own
selector word, §8) always introduces a value that is **not** the type's empty value.

```
in   TestCase in : TestCase.lvclass = listAllTestMethods_1::TestCase out   # net (a signal)
in   methodName  : String           = "runTest"                           # a constant
in   GUID        : String           unwired                               # empty value: nothing more
in   Rate        : DBL              unwired ; default 2.5                 # another known value
in   Timestamp   : Timestamp        unwired ; default (current date and time)  # run-time behaviour
```

- **`= <net>`** — wired to a **signal**. Net names are *identifiers*
  (`loop0::shift0`, `listAllTestMethods_1::TestCase out`).
- **`= <literal>`** — wired to a **constant**. Constants are *literals*
  (`"runTest"`, `5`, `True`). Same `=`, because a constant *is* a driver.
- **`= <constant-node-name>`** — wired to a named `constant` node (`= GUID_1`).
- **`unwired`** — **no wire.** Nothing is connected to the terminal, so there is no
  `=`. The terminal line already has its own `: <Type>` column, so `unwired` never
  repeats the type.
- **`unwired ; default <value>`** — no wire, and the input's value when nothing is
  wired is known and is **not** the type's empty value (`in Rate : DBL unwired ;
  default 2.5`). `default` always introduces such a value; an unwired input whose
  value is the type's empty value, or whose value is not known, is the bare
  `unwired`.
- **`unwired ; default (<behaviour>)`** — no wire, and the input does not take a
  value but a documented run-time behaviour, written in parentheses (`default (current
  date and time)`, `default (rest)`, `default (append)`).
- **The empty value of a type** is written nowhere: `0`, `0.0`, `False`, `""`, `[]`, a
  cluster of empty values (an error cluster with no error included), the empty
  path `Path("/")` (`NotAPath` is a value of its own), Not a Refnum, an enum or ring's item 0, and a class's default
  object are what an unwired input holds when nothing says more. A shift register or
  Feedback Node whose initializer is unwired (`initialized=False`, §8) and a tunnel
  left unwired in a frame (`case_<uid>::out1 unwired`, §8) follow the same rule.
- **Value text.** A value is one of: a literal (`"runTest"`, `5`, `2.5`, `True`,
  `2 (verify)`); a cluster `{'status': False, 'code': 0, 'source': ''}`, an error
  cluster included, so a warning (status False, code non-zero) and an error read
  differently; an array `[1, 2]`; a path `Path("/C/Users")` or `NotAPath`; a named
  type's value `TypeName(<fields>)` (`TestResult.lvclass()`, `LabVIEW Object()`: a
  class object is its class name followed by its fields, never a quoted name); and
  `None` only for the empty picture and Not a Refnum.
- **Terse shortens a default-valued constant of a named cluster type (#273).** A
  constant (inline, or a labeled `constant` line) whose type is a named cluster or
  type definition and whose every field holds its type's default (a scalar zero or
  `False`, an empty string, an empty array, the empty path `Path("/")`, each field of
  a nested cluster likewise) is written `<Type>()` in terse, instead of every
  field's value (a class's private data, one line of thousands of characters).
  Verbose and JSON keep the full value. The terse text reads back to the same graph:
  the `<Type>()` is a constant holding the type's default value. An anonymous
  cluster, an array, a value that is not the default and a type the check does not
  read are written in full. A labeled constant's type column is the type's name alone
  in terse and the expanded `Name{f1, f2}` in verbose.

**Net vs. constant is told apart lexically (the Verilog convention):** a literal
(quoted string / number / boolean) is a constant; an identifier is a net.

**A string literal is double-quoted with standard backslash escapes** —
`\\`, `\"`, `\n`, `\r`, `\t`; any other C0 control char (U+0000–U+001F) as
`\xHH` — so a real LabVIEW string constant carrying a raw CR/LF (a
multi-line UI-status default, a CRLF delimiter) still renders on ONE
physical line, the way every other lvnet construct does (§10, §17 item 5).

**Quoting a NAME (the name-safety rule).** A string *value* is always quoted
(above); a **name** — a terminal name (§3), an enum member or cluster field
(§10/§10.1) — renders **bare by default** and is quoted **only when a bare
spelling would break the parser.** A name renders bare unless it (a) is empty,
carries leading/trailing whitespace, or contains a control character (any C0,
U+0000–U+001F: a line break, a tab…), (b) contains a column-delimiter
**SEQUENCE** — `` : `` / `, ` / ` = ` (the exact tokens the grammar splits a
line on) — or (c) carries an **UNBALANCED** quote or brace/bracket. Crucially,
a bare `:` / `,` / `=` with **no surrounding spaces** stays bare (`error in
(None: Create New)`, `Not::0`), and a name with **BALANCED** embedded quotes or
parens stays bare (`methodName ("runTest")`, `Wait (ms)`, `Random Number (0-1)`); a
name that would END in a group whose every item is `name=value` (`Foo (a=b)`) is
quoted (d), because a reader takes such a trailing group for the header's settings
(§3) — the parser's quote/depth
tracking still lands on the real separator, so quoting there would be noise.
When a name *is* unsafe it is double-quoted and backslash-escaped exactly like a
string literal (same escapes as above), so a control named `Image Parameters :
Image Type` or an enum member `big-endian, network order` round-trips. This is
the single rule `_lvnet_name_is_safe_bare` enforces for every name column; it is
**not** verbose-only — a name that needs quoting to parse is quoted in every
mode. The rule applies to every place a front-panel name appears: its `in`/`out`
row (on-pane and off-pane), the sink side of its boundary-output drive line
(`"x = y?" = <source>`), and a driver that is that control's own net
(`in a : I32 = "x = y?"`). A quoted driver is a literal string unless it spells
a quoted front-panel name declared in `front-panel :`, in which case it is that
control's net.

**Quoting a front-panel control name.** A control or indicator name is also a net
reference (`= Running`, `Running = case_139::out0`), so it is double-quoted, in its
`front-panel :` row, as a source and as a drive-line sink, when its bare spelling
would read as something else there: a Boolean literal (`True`, `False`), the
Not-a-Path literal (`NotAPath`), a number (`5`, `-1.5`), `default`, `?`, a name that
opens with `Path(`, `(`, `read `, `shift-register ` or `tunnel `, a name that spells
a structure net (`case_951::out1`, `loop_146::i`) or a Feedback Node net (`fb0`), or
a name holding `::`. A control named `True` is written `"True"`, so it is never the
Boolean constant. A node terminal's name (`in   0 : DBL`) follows the name-safety rule
above only.

**A Boolean or numeric value is read back by its type.** The text a VI stores for a
`TF` control's default or a `TF` constant (`True`) is written as the literal `True`,
not the string `"True"`; an integer, enum or ring ordinal and a float are written as
numbers. A string value stays a quoted string. This holds for a constant, a
front-panel default and a `uses :` interface default alike.

**A path value.** A Path constant or default is written by the type the file saves
for it, bare (not quoted): an absolute path `Path("/C/Users")` (with no component,
`Path("/")`), a relative path `Path("test.xml")` (with no component, `Path("")`), and
Not a Path `NotAPath`. The components are joined by `/`; an empty component, which
goes up a level, is `..` (`Path("../image.tif")`); a `/`, `\` or `"` inside a
component has a backslash in front of it (`Path("a\/b")`). A saved path of a type
that is none of these is unreadable and keeps its type (`<Path of unknown type 3>`),
like any value the file stores that lvkit cannot read. A control named `NotAPath`
or starting `Path(` is quoted (above). In generated Python a path is `Path('...')`
and Not a Path is `None`, so a path is typed `Path | None`; an absolute path with
no component generates the empty `Path('')`, as Python has no such absolute path.

**What an unwired input of a call shows.** An unwired input is `unwired`, and what it
holds is read from the callee, never from the input's type. A function in the catalog (a
primitive or a vi.lib VI) gives the value NI's public page documents. A value that is
the type's empty value is not written (`in error in : Error unwired`, `in index : I32
unwired`); any other is written after `; default`, as any value of the type is
(`unwired ; default "OK"`, `unwired ; default True`, `unwired ; default 2 (verify)`; an
array, a cluster or the empty Variant is written as a constant of the input's recorded
type: `unwired ; default [1, 2]`, `unwired ; default {'Width': 1, 'Style': 0}`), or a
documented behavior that is no value, in parentheses (`unwired ; default (rest)`,
`unwired ; default (append)`, `unwired ; default (last element)`,
`unwired ; default (unchanged)`, `unwired ; default (application of the calling VI)`,
`unwired ; default (generic VI reference)`, `unwired ; default (current date and
time)`). An Index Array input that repeats shows what the code does for it:
`default (previous index + 1)` in a later set, `default (entire row or column)` in a
later dimension. A call of a project VI shows the callee's saved value, the same
value its `uses :` entry shows. The bare `unwired` stands when nothing records a
value, as for a class or refnum input, which has no literal value. A value is shown
only when it is a value of the input's type at that call: a Boolean on a Boolean
input, a number on a numeric, enum or ring input, a string on a String input, path
text on a Path input. One that is not is reported (a warning naming the function and
the input) and the input shows the bare `unwired`. In generated Python the same value
goes through the conversion a constant of its type goes through, and a documented
behavior is written by the function's own generator. An input the function's code
reads whose default is unknown, or whose behavior has no generator, is an
`unknown_default` gap, one per input; an input the code never reads needs none. An
input the code reads that the call does not have is a `terminal_mapping` gap (the
catalog numbers the function's terminals differently from the call).

**Parse order.** A line with a top-level ` = ` and no top-level ` : ` before it is a
drive line, whatever its first word; a node, constant or variable line carries its
` : ` first.

**A `Void` terminal.** A `Void` terminal nothing is wired to is a dead
connector-pane slot and is not written. One with a wire is a real terminal whose type
the file does not record (a DAQmx Task property's value, say): it keeps its line
(`out  NumChans : Void`) so every net a reader names is declared. A type the file
records but lvnet cannot read is not `Void` either: it keeps its own descriptor
followed by `(unreadable "<reason>")` -- the reason a §4 quoted literal, the same mark a
Shared Variable node whose library link could not be read carries -- in lvnet, describe and JSON alike (the `type`
string, and `lv_type.unreadable` in verbose JSON). That differs from `?`, which is
written where a type is *not loaded* (a VI or type definition that was not read at
all): `(unreadable "…")` says the file was read and this one descriptor could not be.

**An enum or ring value names its item.** A constant of an enum or ring type is a number
followed by the item it selects, `2 (verify)`, the item a §4 name token (`2 ("a, b")`);
a value that is no item is the bare number. The same text is a net on the right of `=`
and in a `constant` line, and describe prints it after `= `. A front-panel control's
`default` takes the same form (`default 2 (verify)`). A control whose label would
read as that form (`2 (verify)`) is quoted. A ring whose values are not 0, 1, 2, ...
lists them in its type, in value order: `ring{verify = 2, commit = 3, reserve = 4}`
(`ring{a, b, c}` otherwise).

**A terminal name in a net reference** follows the same name-safety rule as its
declaration: `Property_Node_1845::"Image Parameters : Image Type"` where the
declaration is `out "Image Parameters : Image Type" : U32`.

**Direction is `sink = source`** — target on the left, source on the right —
because a terminal reads like a named argument (`f(name = "runTest")`), the most
universal target-left pattern in text languages. **Not `<=`** (reads as ≤, HDL
muscle-memory), **not `->`** (target-on-right, reads like a pipe). Tracing does
not depend on the operator: you follow a wire by **searching its net name**,
which is direction-independent.

**Locked rule:** `=` always means "connected to a driver" (net or constant);
`unwired` always means "not connected"; `default` (outside a case frame's header,
where it is LabVIEW's own selector word) always introduces a value that is not the
type's empty value.

## 5. The three-state connector (`wiring_rule`) — an orthogonal axis

A connector-pane terminal's **wiring requirement** — `required` / `recommended`
/ `optional` (and `unknown`) — is a **separate axis** from whether it is wired.
`models.py:294` carries the full tri-state; `describe --format json` collapses it
to a `required` bool (which is exactly *why* the emitter must read the graph).

Rendered as a **bare keyword after `: <Type>`**, composing on the same line with
the wired/unwired part:

```
in   TestLoader in       : TestLoader.lvclass   required
in   TestCase            : TestCase.lvclass     recommended
in   error in (no error) : Error                optional   unwired
```

The two axes are independent: a terminal can be `required` **and** unwired
(`required unwired` = a broken/required wire), or `optional` and wired
(`optional = …`). An unwired *required* input is a broken wire; an unwired
*optional* one just takes its default value — the netlist shows which is which. The
tri-state is part of the lossless surface (verbose); its treatment at subVI call
sites is verbose-only nuance (terse may omit it there).

## 6. Trailing `;` annotations

| Annotation | Meaning |
|---|---|
| `; ./path` | a file-backed node's path. For a `uses :` entry it is the path the VI STORES for the dependency, written as LabVIEW stores it (`stored_path.py`): relative to the VI that records it (`./B.vi` beside it, `../shared/X.vi` one folder up) or a pseudo path (`<vilib>/Utility/error.llb/Clear Errors.vi`, `<userlib>/…`, `<instrlib>/…`), or an absolute path (`/opt/X.vi`, `C:/Program Files/X.vi`); the same on every machine, whether or not the file is on this one. The entry has no path only when the VI records none (a method it names through its class). Verbose ends an entry with `(missing)` when the file was not found and `(found <path>)` when it was found somewhere other than the stored path points (the VI search path), the path from the VI's folder |
| `; inverted` | a Boolean input wired through inversion |
| `; unconnected` | an unwired **node output** — net declared, no reader |
| `; unread` | an unread **control** — a source with no sink |

**`#` begins a comment** — a
line-scope cousin of the trailing `;` annotation, and the marker for an OPEN
construct's `# TODO(lvnet): …` placeholder (§17). `#` is **never** an occurrence
marker: the instance number is `_N` (§7/§9), which reads as a continuation of the
identifier (a variable-like label) and leaves `#` for comments alone.
(`; unconnected`/`; unread` are decided in principle; exact final form not yet
sample-confirmed.)

## 7. Nodes

Every node — even a primitive — presents its own typed terminals wired by nets,
exactly as it appears on the diagram. **There is no separate `component`/interface
block** (that was a rejected FIRRTL import; "component" isn't a LabVIEW word).
Two calls to the same subVI each show their own wiring.

**Instance handles ("labeling copies of an IC").** Each node is *declared* with a
short **instance handle** bound to its faithful component —
`<keyword> <handle> : <component>` — and every net references the **handle**, not
the component (§9). Like reference designators on a schematic (two copies of one
IC → `U1`, `U2`, the part number annotated once per copy), the handle names the
*instance* while the component names the *part*. This is **not** the rejected
component block: each instance still declares itself inline and shows its own
wiring; the handle just gives its copies distinct, variable-like names.

**The handle** is *our* label: the node's display name with its **file extension
stripped** and **spaces replaced by `_`**, suffixed **`_<uid>`** — the node's own
stable BD `uid` (`netlist_build.uid_of`), not a positional occurrence counter —
for every instance, including the first (schematics don't leave `U1` blank).
Because a `uid` is globally unique on its own, every instance carries its
handle regardless of whether its base name repeats elsewhere in the VI, with
no VI-wide grouping/visitation-order bookkeeping needed to stay
collision-free — and, as a side effect, the handle also doubles as the
node's own graph-identity round-trip key (§1). The faithful **component** —
a subVI's fully-qualified `Class.lvclass:Name.vi`, a primitive's LabVIEW
name — is spelled **once**, at the declaration, so the verbose qualifier
never repeats on every wire and the handle carries no `.vi`/class (that is the
declaration's job, and answers "which class/library?" authoritatively). The
faithful identity lives on the declaration line, so the handle is a display
designator only — round-trip reads the component from the `:` clause, never by
parsing the handle.

**Every producing node gets a handle** (§9), CLOSED or OPEN — so a net pointing
at any node is uniform (`propRef_1580::Value`) and a downstream reader never has to
special-case its source. Naming the wire and drawing the node's insides are
separate problems: the handle solves the first for *all* kinds; the second is
designed per kind. `property-node`, `invoke-node`, `feedback-node`,
`local-variable`, `formula-node` and `expression-node` now have a designed
rendering (rows below) — they emit like
any other node (`local-variable`'s own shape is a single `read`/`write` line,
not the generic handle+terminal-block form the others use). `in-place-element`
is a **structure**, not a node — it now renders as a scope (§8), so it is no
longer pending here. No node kind with a node row below is pending.

| Node | keyword | rendering |
|---|---|---|
| SubVI call | `subVI` | `subVI <handle> : <Qualified:Name.vi>` header (+ `; ./path` nav comment), then its `in`/`out` terminal lines. The **handle** (`<despaced-name>_<uid>`, §9) names the instance; the **component** after `:` is **always fully qualified** and spelled only here (e.g. `subVI listAllTestMethods_359 : TestCase.lvclass:listAllTestMethods.vi`). |
| Primitive | `function <handle> : <LabVIEW name>` | Rendered **exactly like a subVI** — `function Add_1 : Add`, `function Index_Array_1 : Index Array`, `function Bundle_By_Name_1 : Bundle By Name` — handle left of `:`, faithful primitive name right of it, then typed terminals wired by nets. Interface from `primitives.json` **plus per-call parsed types** (primitives are polymorphic); variadic ones (Compound Arithmetic, Build Array) show their actual per-call terminals. **No inline operators** — LabVIEW has an `Add` *node*, so we show a node (keeps fidelity and diffs cleanly). |
| Property Node | `property-node <handle> : <ObjectClass>` | a property's value terminal IS a terminal: a **read** renders as an `out` (value flows out), a **write** as an `in` (`= <driver>`), each named by the property; drawer order = line order (top-to-bottom sequential). No special syntax — the standard terminal block carries it. |
| Invoke Node | `invoke-node <handle> : <ObjectClass>.<Method>` | the method IS the node's identity, so it sits in the component; parameters render **by index** (`in  0 : <Type> = <net>`, `out 1 : <Type>`) because LabVIEW stores no param names in the VI (only the VI-server signature does). |
| Feedback Node | `feedback-node <handle> (delay=<N>) :` | a state **register** — no more-specific-type (like a shift register), so the `:` just opens its `init = <src>` (first iteration) / `each = <src>` (fed back next) block. The count — how many iterations back the value is handed — rides in the settings (§3) as `delay=<N>`; an unwired initializer adds `initialized=False`: `(delay=1, initialized=False)`. **Not** `z^-N` (DSP glyph). Handle is its own `fbK` net — a small sequential id, one per feedback node in the VI, unlike every other node's `_<uid>` handle suffix (a feedback node has no separate "declared name" for a base to attach a uid to; the net name doubles as the handle); `delay=?` when the depth did not parse (LabVIEW enforces ≥1). |
| Constant | `constant` | `constant <handle> : <Type> = <value>` (handle `<name>_<uid>`, e.g. `constant GUID_142 : String = "TC-001"`). A one-off literal stays inline on the terminal; a shared/named constant becomes a `constant` node referenced by net (`= GUID_142`). |
| Local Variable | `local-variable` | a TAP on a control/indicator's named net, not a computation — but it still gets its own handle (§9) since a read is a genuine producer. A **read** is a SOURCE: `local-variable <handle> : read`, with no component and no terminal block (the tapped control's own type is already spelled at its `front-panel :` row); a downstream reader references its value as `<handle>::<terminal>`, exactly like any other node-terminal net. A **write** is a SINK: `local-variable <handle> : write = <source>`, terminating its one driven source into the control — no output of its own. The netlist does not resolve which write a given read observes (stateful/runtime); reads and writes are independent access points linked only by tapping the same control. |
| VI Server Reference | `vi-server-reference` | a Control Reference constant (`ctlRefConst`): `vi-server-reference <handle> : <target>`, one line, no terminal block. It is a SOURCE whose single output is the reference itself (a refnum), not the value of a control; a reader references it as `<handle>::<port>` like any node's output, and the consumer's terminal line spells the refnum type. `<target>` is read from decoded fields, never from the constant's label: `This VI` / `This Application` when the reference's type records that VI Server class (`CtlFlags` 0x0002 / 0x0001, `labview-binary-format.md`) and the constant names no control; the referenced control as a §4 control-name token when the constant's `ddo` resolves to a front-panel control (`Tree`; a control named `This VI`, `This Application` or `?` is quoted); `?` when neither is decoded (a VI saved before the type records its class). A reference constant is never a `local-variable`, which taps a control's value. |
| Global Variable | `global-variable` | a TAP on one control of a Global VI, shaped like a local variable but naming its target: a **read** is a SOURCE, `global-variable <handle> : read <Global VI>::<control>`; a **write** is a SINK, `global-variable <handle> : write <Global VI>::<control> = <source>`. The handle base is the control name (`Debug_18698`). `<Global VI>` is the qualified name the calling VI's block-diagram link table records for the VI, `<control>` the control of it that the node's connector cluster names at the node's control index; both halves follow the §4 name-safety rule, and the Global VI half is also quoted when it contains `::`. The Global VI additionally appears under `uses :` as a `global` entry. The node has no wire to any control of the calling VI. |
| Shared Variable | `shared-variable` | a node reading or writing a variable of a project library: `shared-variable <handle> : <library>::<variable name> : read|write`, then the standard terminal block (`Variable` — an output on a read, an input on a write — `error in (no error)`, `error out`, and on a read node that shows it `timestamp`; a terminal whose ID is not a confirmed one shows its number). `<library>` is the qualified name the calling VI's block-diagram link table records for the variable's library (found by the node's uid, never from the node's label text); both halves are §4 name tokens, and a half that contains `::` or opens with a quote is quoted. When the link table holds no record for the node, the `<library>::` half is absent: `shared-variable <handle> : <variable name> : read|write`. The library additionally appears under `uses :` as a `library` entry. After `read`/`write` come an optional `(unreadable "<reason>")` for a node whose link-table record could not be decoded (the library is then absent and the reason is the decoder's, a quoted literal) and the settings (§3): `path="<path>"` for a variable published to the network (the path the link table records, a §4 quoted literal; a single-process variable has none). The first ` : ` outside a quoted name ends the target; `read`/`write`, the mark and the settings follow it. |
| Formula Node | `formula-node` | `formula-node <handle> : "<script>"`, then its terminal block. The script is the node's whole text as ONE §4 quoted literal (the one string-literal rule: `\"`, `\\`, `\n`, `\r`, `\t`, other control characters `\xHH`), so a multi-line script stays on one physical line and reads back to the same text. A node whose VI stores no script has no component: `formula-node <handle>`. Designed 2026-11-10 (maintainer: "Quoted text on the node"). |
| Expression Node | `expression-node` | `expression-node <handle> : "2*x+3"`: the same form as the Formula Node, the formula as one §4 quoted literal, then its terminal block; no component when the VI stores no formula text where lvkit reads it. Designed 2026-11-10. |
| Free label / comment | `comment` | non-executing text. |

**Boundary vs. off-pane front panel:** an FP control/indicator **on** the
connector pane is a `front-panel :` row with a pane slot (`@<index>`); one
**off** the connector pane is a row without one. Neither is a body node: a
control is the net of its label and an indicator is driven by a line (§2, §8).
Local/global variables are extra taps on that net. **Multiple writes to one control = one net, several
drivers** (LabVIEW's race/ordering) — surface it plainly, don't hide it.

## 7a. The `uses :` dependency manifest

The first "element" of the terse/verbose design: a plain reference list of
every external FILE this VI directly depends on — a subVI it calls, a
referenced typedef (`.ctl`), or a referenced class (`.lvclass`) — each once,
right after the `vi <name> :` header (§2; LAYOUT PROVISIONAL — the maintainer
decides final section placement once every element of the design exists).
Present in BOTH terse and verbose. Omitted entirely when the VI has no
dependencies (never an empty `uses :` header).

```
uses :
  <kind> <qualified-identity>   ; <stored-path>
```

- **`<kind>`** — derived from the identity's file extension, never guessed
  independently: `.vi` → `subVI`, `.ctl` → `typedef`, `.lvclass` → `class`; a Global VI that a
  `global-variable` node refers to is `global` (also a `.vi`).
  The project library (`.lvlib`) that a `shared-variable` node refers to is `library`.
  A .NET assembly the VI calls is `assembly`: its identity is the assembly's name,
  version, culture and public key token as .NET spells them
  (`MccDaq, Version=3.0.0.0, Culture=neutral, PublicKeyToken=a37eefcf5c6ca10a`) and
  it has no `; ./path` (no file: it comes from the GAC). A .NET node's terminal type
  is `.NET refnum{MccDaq.ErrorInfo}` (the .NET type name inside braces; an array
  keeps its own `[]`: `.NET refnum{MccDaq.DaqDeviceDescriptor[]}`), or the bare
  type name for a non-refnum parameter such as a .NET enum (`MccDaq.DaqDeviceInterface`).
  A `DNDA`/`DNVA` link record that could not be read is an `assembly` entry with no
  identity and the attribute form the `shared-variable` node uses:
  `assembly (unreadable "<reason>")`, the reason a §4 quoted literal. No view drops it.
- **`<qualified-identity>`** — the SAME fully-qualified identity a `subVI`/
  `class`/`typedef` component spells at its own declaration elsewhere in the
  file (§7/§9) — e.g. `TestCase.lvclass:listAllTestMethods.vi`,
  `TestLoader.lvclass`. Each `class:member` component is **whitespace-stripped
  at the source** (`metadata.py` `LinkSaveQualName` decode): a
  `LinkSaveQualName` string can carry a spurious leading/trailing whitespace
  char from the binary (a real corpus case decoded a member as
  `"\nToTable.vi"`) that a legitimate VI/class name never has — left in, it
  corrupts the `class:member` identity and splits this `uses :` line.
- **`; <stored-path>`** — the path the VI stores for the dependency, as LabVIEW
  stores it (`stored_path.py`): relative to the VI (`./B.vi` beside it,
  `../shared/X.vi` one folder up), a pseudo path (`<vilib>/…`, `<userlib>/…`,
  `<instrlib>/…`) or an absolute path (`/opt/X.vi`, `C:/Program Files/X.vi`).
  It is always written, found or not, so the text is the same on every machine
  (it is also the git diff text). It is omitted only when the VI records none
  (a method it names through its class). Verbose also ends an entry with
  `(missing)` when the file was not found and `(found <path>)` when it was
  found somewhere other than the stored path points (the VI search path), the
  path from the VI's folder; terse writes neither.
- **Sorted by qualified identity** for byte-reproducibility.
- **Verbose-only: each `subVI` entry inlines its own connector-pane
  interface** right under its line — the later element the bullet above used
  to forward-reference, now implemented. Terse omits it (the plain reference
  list only, as above); this is a documented addition — the syntax was not
  pinned by an existing golden example, so it is spelled out here rather than
  guessed:

  ```
  uses :
    subVI <qualified-identity>   ; <stored-path>
      in  <name> : <Type>
      out <name> : <Type>
  ```

  One `in`/`out` line per connector-pane terminal (inputs then outputs, same
  canonical pane order as everywhere else, §3's shape reused verbatim), at one
  indent level deeper than the entry's own line (2 further spaces) — no `=
  <driver>` clause and no §5 requirement keyword: this is the dependency's
  own SIGNATURE, not a call site's wiring (a call site's actual bindings
  still render under its own `subVI <handle> : ...` instance block in the
  body, §7). A `class`/`typedef` entry never gets one (a connector pane is a
  VI-only concept), and an unresolved `subVI` dependency (not reachable in
  the loaded graph) renders with no interface block rather than a fabricated
  one — same "omit, never guess" rule as `; ./path` above. This is exactly
  the payload verbose mode needs to rehydrate the MINIMAL graph's own
  leaf-loaded connector pane for each direct dependency straight from the
  text.

- **A malleable VI (`.vim`) is shown as the copy each call runs.** LabVIEW saves,
  in the calling VI, a copy of the `.vim` adapted to each call: its controls have
  the types wired to the call, and each Type Specialization Structure keeps the
  frame LabVIEW accepted for them. The `uses :` entry of a `.vim` has the
  qualified identity and path of the `.vim`, and (verbose) the connector pane of
  the copy, so two calls whose copies differ in pane or in an accepted frame are
  two entries (same identity, one after the other); copies with one pane and the
  same frames are one entry. Nothing marks the entry as a copy. After the in/out
  lines, verbose adds one line per Type Specialization Structure of the copy, in
  document order, at the interface's indent:

  ```
  uses :
    subVI <qualified-identity>   ; <stored-path>
      in  <name> : <Type>
      out <name> : <Type>
      type-specialization (frame=N) (id <uid>)
  ```

  `N` is the accepted frame, the index the structure's own `frame [i]` header
  numbers (§8); `<uid>` is the structure's `(id <uid>)` (the same id its
  verbose header carries in the copy). Terse shows none of these lines; the
  reader (`lvnet_parse._parse_dependency_interface`) accepts them back, and the
  JSON form carries them as the entry's `settings` (§12).

## 8. Structures

Each structure is a node that presents its outputs on its own header; **each
frame declares what it drives onto the structure's output nets, inside the
frame** (never hoisted to a bottom-of-block merge).

| LabVIEW structure | keyword | frames |
|---|---|---|
| Case Structure | `case <selector-net> :` | `frame "<value>"[, default] :` per case (`default` appended as the header's own comma-list entry when the frame is the default; `frame default :` when it carries no specific value of its own) |
| For Loop | `for-loop :` / `for-loop (stop=if-true) :` / `for-loop (parallel=True, parallel-instances=4) :` | single implicit body (index `i`); the block opens with the wires into the loop that nothing in the body reads (`loop_<uid>::inK = <src>`), then the wire into the count terminal, `loop_<uid>::N = <src>`; a For Loop that shows a conditional terminal carries the setting like a While Loop; a reader of the iteration terminal references `loop_<uid>::i` (§9) |
| While Loop | `while-loop (stop=if-true) :` / `while-loop (stop=if-false) :` | single implicit body; the header's settings always say how the conditional terminal reads its Boolean, and the line `loop_<uid>::condition = <src>` (`?` when unwired) follows the body |
| Flat Sequence | `flat-sequence :` | `frame [0] :`, `frame [1] :`, …; the frame that wires an output tunnel ends with `sequence_<uid>::outK = <source>` (no line in a frame that does not: data leaves each frame as it finishes). A tunnel that hands a value from one frame to the next is the same net: the producing frame ends with `sequence_<uid>::outK = <source>` and a reader in a later frame references `sequence_<uid>::outK`; there is no `sequence_<uid>::inK` line, since the value does not come from outside |
| Stacked Sequence | `stacked-sequence :` | numbered frames, one drawn at a time. A **sequence local** (a value one frame writes and later frames read) is the structure net `sequence_<uid>::localK` (§9); the writing frame ends with the drive line `sequence_<uid>::localK = <source>` (the same `net = source` form a case frame uses for its outputs), and a reader in a later frame references `sequence_<uid>::localK`. A frame that wires an output tunnel ends with `sequence_<uid>::outK = <source>`, as a Flat Sequence does (none in a frame that does not). A local wired in a way LabVIEW does not allow (read but never written, written more than once, read in a frame that does not come after its write) still loads: its drive line, in the first frame where it has a wired terminal, carries an attribute in place of a source, `sequence_<uid>::localK = (sequence local unreadable "<reason>")` (the same attribute-with-reason form as a Shared Variable's `(library unreadable "<reason>")`), and its readers still reference `sequence_<uid>::localK`. |
| Event Structure | `event-structure :` | `frame "<event>" :` per event case; the label is a §4 string literal (`frame "[1] \"stop\": Value Change" :`). Each frame ends with the values it drives onto the structure's output tunnels, `event_<uid>::outK = <source>` (an unwired frame: `event_<uid>::outK unwired`), like a case frame. The dynamic terminal pair is one net, `event_<uid>::dynamic`: readers use it, a block line `event_<uid>::dynamic = <src>` is the wire into the left terminal, and a frame that wires the inside right terminal drives it (`event_<uid>::dynamic = <src>`); a frame that does not passes the left value through, so it is never `unwired`. |
| Diagram Disable | `diagram-disable :` | `frame Enabled/Disabled :` (active frame carries `, default`, e.g. `frame Enabled, default :`); every frame ends with the value it drives onto each output tunnel, `disabled_<uid>::outK = <source>`, or `disabled_<uid>::outK unwired` when it leaves the tunnel unwired (exactly one frame runs, like a case) |
| Conditional Disable | `conditional-disable :` | `frame "<symbol cond>" :` (the label a §4 string literal; matched frame carries `, default`); every frame ends with `disabled_<uid>::outK = <source>` or `disabled_<uid>::outK unwired`, as a Diagram Disable's |
| Type Specialization | `type-specialization :` | `frame [i] :` (active frame carries `, default`); every frame ends with `disabled_<uid>::outK = <source>` or `disabled_<uid>::outK unwired`, as a Diagram Disable's |
| In Place Element | `in-place-element :` | a single implicit body (like a loop, **not** a per-frame family). Its border nodes (Unbundle/Bundle Elements, Array Index/Replace) emit no declaration of their own; their ports are structure-scoped nets (§9). A reader of one of the structure's output ports resolves to `inplace_<uid>::outK`, exactly as the frame-only families resolve their own output tunnels. A reader inside the body of a value a border node supplies (an Unbundle Elements element output) resolves to `inplace_<uid>::getK`. Each value wired into a border node's input — a Bundle Elements element the body supplies, or the cluster/array/index the outside feeds through the structure's In Element port (the port and the border terminal name the same heap DCO) — is a drive line at the end of the body, `inplace_<uid>::putK = <source>`, the same `net = source` form a case frame uses for its output tunnels. Faithful + round-trippable, **not** execution-worthy (an IPES is transparent — mutable references — with no headless-Python analogue, so the scope projects its structure/containment without inventing decompose/recompose semantics the model doesn't carry). |
| Timed Loop / Sequence | `timed-loop` | **PROPOSED — coverage unverified in the model** |

`for-loop`/`while-loop`, **not** bare `for`/`while` — deliberately, so a reader
from text languages doesn't import C's `init; cond; incr` (a LabVIEW For Loop
runs `N` times / auto-indexes; a While Loop checks its condition at the end).

**The structure-identity annotation `(id <uid>)` (verbose-only).** Every
structure header above may carry a trailing `` (id <uid>)`` right before its
block-opening `:` — e.g. `case Params_1480::Params (id 139) :`, `while-loop
(id 42) :`, `flat-sequence (id 7) :` — the structure's own real BD `uid`
(the same identity `case_<uid>::outK`/`loop_<uid>::shiftK` net names already
carry, and `index_module`/the diff renderer key a changed structure by).
Shown in verbose mode only (lvnet §11's render-rehydration axis, exactly
like the `types :` footnote or a `uses :` entry's inlined interface — never
a readability nicety, so terse output is unaffected). Without it, a
structure that never drives an output net spelling its own uid — every
`flat-sequence`/`stacked-sequence`/`diagram-disable`/`conditional-disable`/
`type-specialization`/`event-structure`/`in-place-element` (none of these
carry ANY output merge, so none of them ever get a `case_UID::`/`loop_UID::`-
shaped net at all), or a `case`/`for-loop`/`while-loop` with no output tunnel
or shift register — has no way to recover its own identity from the text at all;
this is the piece that closes that gap (§1's graph-identity round-trip
gate).

**A case frame's `is_default` flag, in the header.** A case frame's header
lists its selector value(s) as a comma list of quoted string literals (§4
escaping), one per value whatever the selector type — integers and enum item
names included — and, mirroring LabVIEW's own `"Error", Default` selector
convention, the bare, unquoted keyword `default` is appended as that list's
**last entry** whenever the frame is the structure's default frame, and is the
list's **sole entry** when the frame matches no value of its own:

- a pure default frame (no value of its own): `frame default :`
- a frame that catches a value AND is the default: `frame "Error", default :`
- a plain value frame: `frame "Error" :`
- a multi-value frame, strings or integers or enum items: `frame "A", "B" :`,
  `frame "0", "43" :`
- an empty-string frame: `frame "" :`

This closes a real gap an earlier pass of this doc flagged as open: an
Error-cluster default frame keeps a real value (it is never a value-less
default), so on a real
corpus VI — `TextTestRunner/run.vi`'s dynamic-dispatch cascade — both the
default frame and an ordinary `"1"`-valued frame are labeled `"Error"`; before
this fix both rendered the identical `frame "Error" :` header with nothing in
the text to tell them apart, breaking §1's graph-identity round trip
(`reconstruct_module` re-attached per-frame output-tunnel sources by label
text and could resolve the wrong frame's source for the other). Scoped to the
case/select structure only — sequence/disabled/event frames keep their plain
`frame <label> :` header; none of them encode a comparable "default" concept
in their own header text.

**Structure inputs no frame reads.** Lines first in a structure's block (before its
first frame, or before the body of a loop): `event_70::timeout = -1`,
`event_1444::dynamic = <src>`, and for every structure kind an input tunnel nothing
inside reads, `sequence_3252::in0 = case_910::out2`. `K` in `inK` counts ALL of the
structure's plain input tunnels, read or not (like `localK`), so adding a reader never
renames another input.

### Front-panel terminals inside a structure

A control or indicator has one terminal on the block diagram. When it sits inside a
loop, or inside a case, event, sequence or disable frame, it belongs to that body,
not to the VI's own diagram: an indicator is written (once per iteration of a loop,
only when its frame runs) and a control is read there.

- An **indicator**'s drive line is a line of the body that holds its terminal,
  after the body's nodes and before the structure's own output lines:
  `Rate = Subtract_3734::difference` in a While Loop body, `Timer =
  High_Resolution_Relative_Seconds_1114::relative seconds` in `frame "No Error"`.
  It is the same `<name> = <source>` line as at the end of the diagram (§2), so
  `Running = True` inside a frame is a wired constant and `Running = ?` an unwired
  indicator. A VI that calls this VI and runs another frame does not get that output
  written -- the line says which frame writes it.
- A **control**'s terminal inside a body is `read <Control>`, a line of that body
  before its nodes (name per §4: `read "read x"`). It reads the value once per run
  of the frame, or on every iteration of a loop. Readers of the control keep
  referencing its net, `Control`. A control on the VI's own diagram has no line.
- A line of either kind is valid only inside a structure: the same text on the VI's
  own diagram is a parse error. An indicator's drive line is told from a structure
  net's drive (`case_951::out1 = …`) by its sink: a structure net is never quoted and
  holds `::`, a control name holding `::` is quoted (§4).
- **Two terminals with one label.** A label does not identify a terminal: two
  indicators (or two controls) may share it. In verbose text each of them carries
  ` (id <uid>)`, the terminal's uid on the block diagram, after its name on its
  `front-panel :` row and on its drive or `read` line (`Rate (id 5020) = 3`,
  `read c (id 5001)`) and wherever a wire reads a control (`in x : I32 = x (id 5020)`), the same suffix a structure header carries. A name that
  itself ends in ` (id <digits>)` is quoted. Reconstruction claims a row by that
  uid. Terse text has no uid, so a label shared by several indicators, one of them
  driven inside a structure, or by several controls, one of them read inside one,
  cannot be read back and is an error that asks for verbose text (a wire reading one of several same-labelled controls is the same error). A `read` names a
  control of the `front-panel :` block and appears once; reads come before a body's
  other lines and indicator drives after them.
- JSON: an `inputs[]` / `outputs[]` entry (and the `connector_pane.terminals` entry
  of a control or an indicator) of a placed terminal carries `"scope": {"uid":
  <structure uid>, "frame": <frame value, null for a loop or In Place Element body>}`;
  an entry on the VI's own diagram has no `scope` key. The body items of JSON do not
  repeat them.

### Tunnel declarations, and a tunnel left unwired

Every tunnel the structure's text names has its type stated once, on the structure's
own header, so the type is not recovered from a reader somewhere else.

- **A case, flat sequence, stacked sequence, event, and diagram, conditional or
  type specialization disable structure** declares each tunnel under its header, one
  line per tunnel in the §3 terminal form, before the block's first line of any other
  kind: `out  out1 : Error` for an output tunnel (`case_3870::out1`), `in   in0 : DBL`
  for an input tunnel no frame reads (`sequence_3252::in0`). The name is the
  tunnel's own `outK` / `inK`, the net minus its structure prefix.
- **A loop** states the type where the tunnel already has a line: `tunnel
  loop_879::out0 : [DBL] auto-indexing = <source>` (the type comes before the mode),
  `shift-register loop_879::shift0 : DBL (initialized=False) :` (the type is the
  register's more-specific-type, §3), and an input tunnel no body reads declares itself like a
  case's, `in   in0 : DBL`.
- **A tunnel left unwired in a frame** (a case, event or disable frame that drives
  nothing onto an output tunnel) is the drive line `case_3870::out1 unwired`, the
  same word as an unwired input: the tunnel holds its type's empty value, so
  nothing more is written. A loop's output tunnel with no wire into it is
  `tunnel loop_879::out0 : T last-value unwired`.
- The reader takes each tunnel's type from its declaration; a tunnel the text names in a
  drive line or a reader but declares nowhere is a parse error that names it.

### Border constructs

An unwired shift-register initializer is written `shift-register loop_146::shift0 : DBL (initialized=False) :` with no `init` line (the register keeps the value it held when the VI last ran); a Feedback Node is `feedback-node fb0 (delay=1, initialized=False) :`. `init` is absent exactly when `initialized=False`; a mismatch is a parse error. Header settings share one parenthesis (§3); a verbose `(id <uid>)` follows it.

```
shift-register loop_879::shift0 : DBL :
  init = <source>          # value on the first iteration
  each = <source>          # value fed to the next iteration
tunnel loop_879::out0 : [DBL] auto-indexing = <source>   # mode: auto-indexing | last-value | concatenating | pass-through
tunnel loop_879::out1 : DBL last-value+conditional :   # a Conditional tunnel is a block
  value = <source>         # the value taken on each iteration
  condition = <source>     # the wire on its condition terminal (omitted when unwired)
case_139::out0 = <source>      # a case output, driven inside each frame
case_139::out1 unwired         # a case output a frame leaves unwired
sequence_100::local0 = <source>  # a sequence local, driven at the end of the stacked-sequence frame that writes it
inplace_2331::put0 = <source>  # a value the body wires into an In Place Element border node's input
```

(`879`/`139` are the loop's/case's own real BD `uid` — see §9.)

## 9. Net naming

**One name per net, spelled identically at its driver and every reader** — follow
a wire by grepping its name and land once (VHDL-like "one name → one
declaration"). No scope-local abbreviation that makes `out0` mean different nets
in different places.

- Node-terminal nets: `<handle>::<terminal>` — the producing node's **instance
  handle** (§7), a `::` (scope resolution, "the terminal *within* this
  instance"), then the faithful terminal name, or the terminal's **index**
  when it is unnamed (`listAllTestMethods_359::test methods`, `Not_212::0`). `::`
  (never `.`) keeps an indexed terminal off the handle's `_<uid>` suffix, so
  `Not_212::0` can't be misread as the float `212.0`, and `::` doesn't pile onto
  the already four-way-overloaded `:` (type, declaration, block header, class
  qualifier).
- Structure nets use the same `::`, keyed by the structure's own real BD `uid`
  (never a small per-structure counter, §1/§8): `case_<uid>::outK` (case
  output), `loop_<uid>::shiftK` (shift register), `loop_<uid>::outK` (loop
  output tunnel), `sequence_<uid>::outK` (flat/stacked-sequence output),
  `disabled_<uid>::outK` (disable-family output), `event_<uid>::outK` (event
  structure output), `sequence_<uid>::localK` (a Stacked Sequence's sequence
  local; `K` is the local's position in the structure's list, written or not,
  so the name does not depend on which locals are wired),
  `inplace_<uid>::outK` (In Place Element output port),
  `inplace_<uid>::getK` (a value an In Place Element border node supplies to
  the body — an Unbundle Elements element output) and `inplace_<uid>::putK`
  (a value wired into a border node's input — a Bundle Elements element the
  body supplies, or the cluster/array/index the outside feeds through the
  In Element port; driven by an `inplace_<uid>::putK = <source>` line at the end
  of the body), `fbK` (feedback — a whole net, no terminal, its own small
  sequential id rather than a uid, §7). For `getK`/`putK`, `K` counts the
  structure's border-node terminals in that direction (outputs for `getK`,
  inputs for `putK`), ordered by border pair, then node uid, then terminal
  index — a name depends only on the structure's border layout, never on which
  terminals are wired. Structure prefixes keep their
  reserved `<kind>_<uid>` form — they are not node handles. `::` is the
  **only** instance→terminal separator, so `.` never appears in a net name
  (it survives only inside a component path at a declaration, §7; the
  MODEL's own internal storage keeps a `.` separator here instead of `::` —
  `_lvnet_net_separator` reformats it for this render only).
- **Instance suffix `_<uid>`:** every node/constant instance carries
  `_<uid>` — the node's own stable BD `uid` (`netlist_build.uid_of`), not a
  positional occurrence counter — the first copy included: the handle's
  uniquifier and the stable diff/round-trip identity. (Replaces the old
  `#n`; `#` is now the comment marker, §6.)
- **Component identity lives at the declaration** (§7), always fully qualified
  there; the net prefix is the **handle**, unique VI-wide by construction — the
  `_<uid>` suffix absorbs both a repeated copy *and* a same-base-name collision
  across classes (`Do.vi` in two `.lvclass`es → `Do_44`, `Do_207`, each declared
  against its own `Lib1.lvclass:Do.vi` / `Lib2.lvclass:Do.vi`) for free, since a
  real BD `uid` is already globally unique — no VI-wide grouping/visitation-order
  bookkeeping needed to stay collision-free. So a net still names exactly one
  instance, spelled identically at its declaration and every reader — grep the
  handle, land once.

## 10. Types

Faithful LVType on every terminal, **never a Python type**:

- Scalars: `DBL`, `I32`, `Boolean`, `String`, `Path`.
- Error cluster: `Error`; its value is a plain cluster, `{'status': False, 'code': 0, 'source': ''}` (§4).
- Array: `[T]` — `[String]`, `[LabVIEW Object]`.
- Cluster: an ANONYMOUS cluster's inline form is field **NAMES only**, lower-case
  `cluster{…}` — `cluster{Source, Type, Time}` — never field types (there is no
  name to hang a `types :` footnote entry off, so this is genuinely the most
  faithful inline form available); a NAMED cluster's inline form is its bare
  `typedef_name` alone (§10's next bullet) — never the generic `Cluster{…}`
  word. `Cluster{…}` (capitalized) is reserved for the verbose `types :`
  footnote's own FULL lossless definition (§10.1), which does show every
  field's type.
- Enum: `enum{a, b, c}`; a ring is `ring{a, b, c}`. One spelling everywhere a type is
  printed, inline or in a `types :` entry; items are written in value order, and an
  item carries its value (`ring{verify = 2, commit = 3}`) only when the values are not
  0, 1, 2, … A name needing quotes is quoted (§4). With no items loaded: `enum{?}`.
- Class: `MyClass.lvclass` (qualified).
- Refnum: `<kind words> refnum{<carried type>}`, or `<kind words> refnum` when it carries no type — `Queue refnum{Error}`, `Notifier refnum{DBL}`, `VI refnum`. The keyword `refnum` (lower case) is always present. The kind words are LabVIEW's own: Application, VI, Control, Occurrence, Menu, DataSocket, Byte Stream File, Data Log File, TCP / UDP / IrDA / Bluetooth Network Connection, .NET, Automation, Event Callback, IMAQ Session, TDMS File, Queue, Notifier, Data Value Reference, User Event, Event Registration, VISA Resource Name and IVI (`refnum_kinds.REFNUM_KINDS`, each row citing the NI page that gives the words). A generic VI Server reference prints by its class (`VI refnum`, `Application refnum`, otherwise `Control refnum`); a reference of no particular kind prints bare `refnum`; a class reference prints its class name alone; a kind NI's public documentation gives no name for prints its binary name (`FIFORef refnum`). Reading back, the words before ` refnum` name the kind; words that are not in the table are kept as written. A **User Event** leads its braces with the event name (the label of its data type), written as a name token and `:` like a cluster field: `User Event refnum{suiteStatusChanged : suiteStatusChanged--Cluster}`, `User Event refnum{"Drive Status" : Network Endpoint}`. The name is quoted by the same name-safety rule as every other name (§4); a user event whose data type is unlabeled has no name part.
- Set and map: `set{T}` and `map{key: value}` — the member types in braces; an unknown member type is `?`.
- A named type expanded (verbose, §11): `Name{f1, f2}`, the type's name and its members' names.
- **Braces.** A type word followed by `{…}` lists what the type contains: its members' names (an anonymous `cluster{…}`, `enum{…}`, `ring{…}`, a named type's expanded `Name{…}`), or the type it carries (`<kind> refnum{…}`, `set{…}`, `map{key: value}`). Arrays are `[T]`. The verbose `types :` entry's `Cluster{…}` lists each field with its type.
- Typedefs referenced by qualified name, never expanded inline (full field
  expansion is verbose-only).
- **A NAMED enum/ring/cluster/typedef renders by name alone in terse** (the
  only mode implemented so far) — `lveventtype`, `LVPoint32TypeDef`, not
  `lveventtype{Mouse Down, Mouse Up, …}` — recursing into a container
  (`[NamedThing]`, `refnum{NamedThing}`) the same way. This is the SAME move
  as a typedef already getting referenced by name instead of inline-expanded
  (previous bullet) applied uniformly to every named type, not just
  typedefs proper — an *anonymous* type (no name to fall back on) still
  renders its full structural form (`cluster{f1, f2}`, `enum{a,b,c}`), since
  there's nothing else faithful to show. Full member expansion for a NAMED
  type is verbose-only (§11); this is what stops one ~300-member named enum
  from padding every sibling terminal line's column out to match it.

Complex-constant literal *values* (a cluster/array/enum/path constant's field
values inline) are **OPEN** — the *types* render, the literal-value syntax was
never pinned. A complex constant still emits its existing opaque
`str(value)` display form, but with its **control characters backslash-escaped**
(`_lvnet_escape_controls` — LF/CR/TAB and any other C0), so a Path/array/cluster
literal carrying an embedded newline or NUL byte (a real corpus case) stays on
ONE physical line and never desyncs the line-oriented parser. This makes the
opaque form **line-safe** (it round-trips as text) without inventing the
structured §10.1 complex-literal grammar (still §17 item 5).

### 10.1 The lossless `types :` footnote

The by-name form above (`lveventtype`, `Cluster{TestSuite, suiteStatus}` — no
field *types*, no enum ordinals) is **intentionally lossy** — it's what makes a
terminal line readable. It is *not* enough to **rehydrate** a type: verbose
needs the FULL structure of every NAMED type, once, somewhere. That's the
`types :` section — a bottom appendix (LAYOUT PROVISIONAL, trivial to move):
one `<Name> = <lossless-def>` line per NAMED enum/ring/cluster/typedef
reachable anywhere in the VI (boundary, every node's own terminals, `uses :`
dependency interfaces), sorted by name, carrying a `; ./path` suffix when
the VI records a path for the typedef (`; <vilib>/...` when it was recorded from
an installation folder, §6). That suffix is the path the VI recorded for the
typedef, kept as recorded so the footnote reads back losslessly
(`LVType.typedef_path`), not where the typedef's file is: its `./` does not mean
the typedef is in the project, and it is not the §6 `; ./path` of a `uses :`
line, which shows where the file is. **Verbose lists every named type reachable in the VI. Terse writes the same section
limited to the named types that appear on a line carrying a value** (a `constant`
line, a connected literal, a `; default <value>` note, a control's default), so a
value is never shown without the structure of the type it is a value of; a named type that
only types a terminal is by name alone in terse. Anonymous
types stay inline everywhere (there's no name to hang a footnote off) — a
named type's *inline* occurrence (a terminal line, a cluster field) still
renders by bare name (§10 above); its footnote entry is the ONE place its
full structure lives.

The lossless def grammar, keyed to the same closed set of `LVType` kinds:

- **enum/ring**: `enum{m0, m1, …}` / `ring{m0 = 2, m1 = 3, …}` — the same text as the
  inline form (§10 above), items in value order.
- **cluster**: `Cluster{ f0 : <type-ref>, f1 : <type-ref>, … }` — every
  field's own faithful type, not just its name. `<type-ref>` is: a NAMED
  sub-type BY NAME (its own footnote entry, never re-inlined — footnotes stay
  FLAT, one entry per name, so a self-referential type can't recurse
  forever); an ANONYMOUS composite expanded fully and recursively (nothing
  else faithful to show); a scalar as its own token.
- **array**: `[<type-ref>]`, nested once per `dimensions` (`[[DBL]]` for a 2D
  array of `DBL`).
- **refnum**: a class refnum shows its class name verbatim; a refnum that
  carries a type shows `<kind words> refnum{ <type-ref> }` (a User Event:
  `User Event refnum{ <name-token> : <type-ref> }`, its event name leading);
  otherwise `<kind words> refnum` / `"refnum"` (the words are §10's).
- **typedef wrapping something with no enum/cluster shape of its own** (e.g.
  a `.ctl` typedef of a bare scalar): falls out of the same dispatch as its
  own underlying kind — there is no separate "typedef" keyword, the footnote
  entry just shows whatever that type's real structure is.
- Never fabricated: a cluster/typedef with no field list loaded, or an
  enum/ring with no member list loaded (an unresolved reference), renders the
  honest `Cluster{ ? }` / `enum{?}` rather than guessing.

**Known lossy corner case — ambiguous same-name types.** A `.ctl` typedef name
is not a global identity: the SAME nominal name can genuinely resolve to
*different* structures at different call sites in one VI (observed on a real
corpus VI, `WaveGen.vi`'s `Event Data.ctl` — its `Value` field is a
Variant-typed User Event data field that resolves to one enum at one
registration site and a different cluster at another). Because a footnote is
ONE entry per name (this section's own rule — never per-occurrence variants),
that single entry cannot be faithful to every occurrence of an ambiguous
name. The round-trip gate treats this honestly rather than either fabricating
a per-occurrence footnote (not part of this design) or silently reporting a
false structural match: a name known (from the real graph) to carry more than
one distinct structure is excluded from the strengthened structural
comparison everywhere it's used, falling back to the same by-name comparison
§10's terse form already provides. This is a genuine, documented information
loss of the flat one-entry-per-name model, not a bug in the comparison logic.
The footnote lists only the named types its entries spell: a type reachable only
through an occurrence whose def the footnote does not print gets no entry, so the
text re-renders byte-identically from its own parse.

**Anonymous cluster field types are spelled inline (closed 2026-08-29, option
a).** An anonymous cluster renders its field TYPES inline in the capital
lossless grammar — `Cluster{ Source : U32, Type : lveventtype, Time : U32 }`
(each field a `<type-ref>`: a named field by name, an anonymous field
structurally, a nested error cluster as `Error`) — not the old names-only
`cluster{Source, Type, Time}`; an anonymous enum/ring is `enum{m0, m1}` inline. So a named type reachable ONLY
through an anonymous cluster's field (e.g. that `Type` field's `lveventtype`)
IS now recoverable from the text and is correctly collected into the footnote
(`iter_named_subtypes` descends every non-error cluster's fields — named or
anonymous — and skips only an error cluster, which stays the opaque `Error`
token). `_lvnet_type_inline` is the single renderer for this; its leaf-vs-
structural split mirrors `_lv_type_comparison_shape`'s exactly, so the
round-trip compares equal.

Because an inline `<Type>` can now carry bare ` : ` / ` = ` tokens inside its
braces, the inline terminal-line parser is **brace-aware**: it finds the
line's own `= <driver>` / `default` / `@index` operators only at brace/bracket
DEPTH ZERO (`_top_level_word_index` / `_find_top_level_sep` in `lvnet_parse`),
so a `ring{m0 = 2}` type's own `=` is never mistaken for a driver. Named
types still render by their bare name (their structure lives once in the
footnote); an error cluster still renders `Error`; a refnum/array wrapper is
byte-unchanged (`Queue refnum{Error}`, `[NamedThing]`). An **ambiguous** named
type (one resolving to more than one structure across the module, §10's flat
one-entry-per-name caveat) still renders and compares by its bare name, never
descended — the footnote can't be trusted to spell it.

## 11. verbose vs terse

Only **lvnet + JSON** have the two modes and are lossless targets. **`text` is
human-only, NOT a lossless target** — its "losses" (no wiring, no locals) are by
design; an agent needing full understanding uses lvnet/JSON.

- **Terse (default) = structurally understandable.** The *complete dataflow
  program* — every node, terminal, wire, type, value, structure, control flow —
  is always present; terse never drops anything that changes what the VI does.
  Plus only consequential VI settings (`inline`-true, non-default reentrancy).
- **Verbose (`-v`) = lossless (round-trips to the graph).** Terse **plus** the
  authoring/cosmetic detail: all VI properties (Window/execution flags,
  `inlinable`, `allow_debugging`, `priority`, reentrancy) + health; node
  labels/captions/descriptions & comment text; positions/decorations; constant
  display formats & raw values; a *wired* terminal's now-unused default; hidden
  loop terminals revealed; full cluster/enum type expansions via the `types :`
  footnote in full (§10.1 — lossless: enum ordinals, cluster field types, one entry
  per NAMED type, the piece that makes verbose actually type-rehydratable; terse writes
  the entries of the named types on value-carrying lines only);
  the `wiring_rule` nuance at call sites; class-context fields/methods;
  property/invoke detail; `poly_variant_name`; `primResID` as data;
  disable-structure `kind`; `displayed_frame`/`active_frame`/`case_insensitive`;
  Event Filter-vs-Data; `VIContext.description`; every structure header's own
  `(id <uid>)` identity annotation (§8 — the piece that makes a structure's
  identity recoverable even when it drives no output net that would
  otherwise spell it). (A local variable's
  `is_write` is NOT verbose-only — it decides the `read`/`write` keyword
  itself, §7, present in every mode.)

Terse is a *documented reduction* of the proven-lossless verbose, never its own
thing. The exact per-construct terse reduction is otherwise **OPEN**.

**Terse↔lossless closure (can you tell a lossless file from a lossy-terse
one?).** The two modes are told apart by the **verbose-only carriers**, not a
mode flag: a lossless (verbose) file has the structure-identity `(id <uid>)`
suffixes (§8), the full `types :` footnote (§10.1), the `uses :` inline interfaces
(§7a), and the tri-state `wiring_rule` keywords (§5); a terse file has none of
them. Reconstruction is therefore **honest about identity**: from terse text a
structure that carries no `(id <uid>)` and drives no uid-spelling net recovers a
**fresh** uid (`lvnet_reconstruct`'s documented fallback), so terse round-trips
the *program* but **not** the graph's original identity — which is exactly why
the §1 gate runs on **verbose** text. A dedicated closure check (reconstruct
*fails loud* on a dangling reference, plus an optional mode banner) is future
work — see §17 item 2 and the deferred terse-mode axis; today the presence or
absence of the verbose carriers is the signal.

## 12. JSON form

(A `.ctl` control's JSON form is not the netlist below: `typedef_to_dict`
(`graph/netlist_json.py`) — `{typedef, path, kind, type, default, fields, uses,
owned_by?}` — returned by `describe --format json` and the MCP `read_ctl`; §2.1
is its lvnet text.)

The same model, serialized. Top level: `vi`, `connector_pane.terminals[]`
(`name`/`type`/`direction`/`index`/`required`/`default`), `body[]`, `outputs[]`
(`name`/`source`), plus `properties`/`health`/`class_context`. A body item's
`kind` is `"instance"` or `"scope"`. An `"instance"` carries `node_kind`
(`subVI`/`function`/`constant`/…), `handle` (the `_N` instance label), the
fully-qualified `component`, and its `inputs[]`/`outputs[]` ports each with a
faithful `type` (plus any per-node annotations). An instance, a scope, a feedback node and a shift register each carry `settings`, an object of the same `name: value` items as the header's `(<settings>)` (§3), every setting by its lvnet name with defaults included (`{}` for a node with none). A scope carries `scope_kind`
(`case`/`for`/`while`/`sequence`/`disabled`/`event`), `selector`, `frames[]`
(`label`, `value` stable key, `is_default`, `passthrough`, `body[]`), and
`outputs[]` carrying the merge syntheses with **internal** `kind` tags —
`"select"` (case output), `"shift"` (shift register), `"collect"` (loop output
tunnel); an In Place Element scope's `outputs[]` carry one `"border_input"`
entry (`net`, `value`) per wired border-node input. **These `select`/`shift`/`collect` names survive only as internal JSON
tags** — they are rendered into the LV-native surface (`shift-register` /
`tunnel` / per-frame `caseN::outK =`) and never appear as words in lvnet text.

Verbose (`-v`/`verbose=True`) adds, on top of everything terse already
carries, the JSON counterparts of lvnet's own verbose-only elements —
**never present, not even as an empty value, in non-verbose output**:

- `connector_pane.terminals[]` gain `wiring_rule` (the tri-state +
  unknown, replacing the always-present terse `required: bool` collapse).
- A top-level `dependencies[]` — the `uses :` manifest: one entry per
  directly-referenced file, `{kind, qualified, path}`
  (`kind` ∈ `subVI`/`typedef`/`class`); a resolved `subVI` entry also
  carries `interface[]` — its own connector pane, ordered inputs then
  outputs, each `{name, type, direction, lv_type?}` (omitted entirely,
  never `[]`, for a `class`/`typedef` dependency or an unresolved `subVI`); the
  entry of a malleable VI's saved copy that has Type Specialization Structures
  also carries `settings`: `[{"frame": N, "id": "<uid>"}, ...]` (§7a).
- Every terminal that carries a structured type — `connector_pane.
  terminals[]`, boundary `inputs[]`/`outputs[]`, a dependency's own
  `interface[]`, and each body instance's wired `inputs[]`/`outputs[]` —
  gains an `lv_type` object alongside its existing flattened `type` string:
  a direct recursive mirror of the `LVType` dataclass itself (`kind`,
  `underlying_type`, `ref_type`, `classname`, `values` — enum/ring members
  keyed by name with explicit ordinals, `fields` — cluster fields with
  their own nested `type`, `element_type`, `dimensions`, `typedef_path`,
  `typedef_name`, `description`, `measure_flavor`). Unlike lvnet's `types :`
  footnote (one entry per NAMED type, referenced by name to stay
  line-length-sane in text), the JSON form nests each type's full structure
  inline at every occurrence — JSON has no whitespace/line-length pressure
  forcing a by-name indirection, so repetition costs nothing and every
  terminal is self-contained. `lv_type` is omitted (never `null`) when the
  underlying type didn't resolve.

## 13. Diff

The diff is a **structured tree on the same netlist model**, not primarily a
gutter-annotated text. Reshape the netlist and you reshape the diff tree — they
are designed together. Named nets + stable node identity (the instance handle /
`_N` designator) make a diff **proportional to the edit**: an added node is one
added block; a rewire is one changed line ("err2 now feeds err_carry instead of
X" = a single tree node); nothing cascades. An explicit `+`/`-`/`~` gutter for
lvnet *text* was not designed — **OPEN** if needed.

## 14. Presentation (a view concern, not a second IR)

One canonical lossless IR; density lives in the viewer.

- **Folding** — the text is block-structured by indentation, so the viewer
  collapses a `subVI`, a `frame`, a whole `case`/`for-loop` for free.
- **Optional compact one-liner** — a viewer toggle, not a different IR: one line
  per node, wired ports inline, unwired-defaults hidden until expanded.
- **Column alignment is capped, not global-max.** A terminal block's `name`/
  `: <Type>` columns align to the widest entry *under* a cap; an entry over
  the cap overflows on its own line (one guaranteed space before its
  trailing part, never zero) instead of stretching every sibling line's
  column out to match it. This is what a 300-member named enum rendered
  anonymously (or just one long name) would otherwise do to a whole block —
  observed as a single VI render line reaching 1267 characters, almost all
  padding, before this fix (alongside §10's named-type collapsing, which
  usually avoids the anonymous case entirely).

Density never costs data.

## 15. `.lvnet` file + syntax coloring

- **`.lvnet`** is the format name and the syntax-highlighting trigger. The
  read-only text view's virtual doc takes a format suffix — `.lvnet` (netlist) /
  `.json` (IR) / `.txt` (description).
- **We ship no colors.** A TextMate grammar (`syntaxes/lvnet.tmLanguage.json`)
  tags tokens with **standard scopes** — `entity.name.function` (node functions),
  `keyword.control`, `variable.other` (nets), `entity.name.class` (callees/
  classes), `string`, `comment`, `keyword.operator` — and the reader's own theme
  paints them.
- Delivered as a **read-only native text tab on a custom URI scheme, opened by a
  command/button** — not a "Reopen With" entry, not a webview (only a
  custom-scheme `TextDocumentContentProvider` doc can carry the `.lvnet` grammar
  and native theme colors). A `language-configuration.json` gives bracket-match +
  folding.

- **CLI**: `lvkit describe --format lvnet [-v]` produces exactly this text
  (terse by default; `-v`/`--verbose` inlines each direct SubVI's
  connector-pane interface plus the trailing `types :` appendix). The MCP
  `read_vi` tool mirrors it via `format="lvnet"` (+ `verbose=True`). The
  older `--format netlist` (old `gamma`/`mu`/`eta` render) still works,
  unchanged, but is deprecated in favor of `lvnet`.

## 16. Golden reference render

`loadTestsFromTestCase.vi`, the canonical example to build against:

This is the ACTUAL, verified output of `render_lvnet(build_netlist_from_graph(...))`
on the real corpus VI (byte-identical to `tests/test_render_lvnet.py`'s
`_GOLDEN_LVNET` fixture -- re-verified against the current renderer, not
hand-typed) in **terse** mode. Notable real facts it locks in: every node
handle carries the node's own real BD `uid` (`listAllTestMethods_359`,
`TestCase_Init_772`, never a small sequential counter, §7/§9); every
structure net is keyed the same way (`loop_879::shift0`, `case_139::out0`);
the document is wrapped in the `front-panel :` (connector-pane `pattern :`
id + boundary terminals, each with its own `@<index>` pane-slot column) /
`block-diagram :` (body + boundary-output-drive lines at the end) section
layout (§2); `testSuiteStatusChanged EventRef`'s refnum collapses to its
inner cluster's NAME (`User Event refnum{suiteStatusChanged : suiteStatusChanged--Cluster}`, §10)
instead of expanding its fields; `TestSuite in`/that same refnum terminal
render the bare word `unwired` (a class or refnum has no literal value to show, §4); and the block's own
column width is capped, so that one refnum type doesn't stretch the
`tests (none)`/`GUID ("")`/`error in (no error)` lines' `: <Type>` column out
to match it (§14). It also carries the §7a `uses :` dependency manifest right
after the header -- this VI's real six direct dependencies (its three SubVI
calls plus the three classes its own connector pane is typed with), sorted
by qualified identity; each line carries the path the VI stores for it
(`listAllTestMethods.vi` is named through its class: no path). This VI has no
`constant` node on its own diagram (see the synthetic example below for that
shape) and no off-pane front-panel controls (see §2/§7's `front-panel :`
description for that shape).

```
vi loadTestsFromTestCase.vi :
  uses :
    class TestCase.lvclass                       ; ../TestCase/TestCase.lvclass
    subVI TestCase.lvclass:TestCase_Init.vi      ; ../TestCase/TestCase_Init.vi
    subVI TestCase.lvclass:listAllTestMethods.vi
    class TestLoader.lvclass                     ; ./TestLoader.lvclass
    class TestSuite.lvclass                      ; ../TestSuite/TestSuite.lvclass
    subVI TestSuite.lvclass:TestSuite_Init.vi    ; ../TestSuite/TestSuite_Init.vi
  front-panel :
    pattern : 4815
    in   TestLoader in       : TestLoader.lvclass @11
    in   TestCase            : TestCase.lvclass   @10
    in   error in (no error) : Error              @8
    out  TestLoader out      : TestLoader.lvclass @3
    out  TestSuite           : TestSuite.lvclass  @2
    out  error out           : Error              @0
  block-diagram :
    case error in (no error) :
      out  out0 : Error
      out  out1 : TestLoader.lvclass
      out  out2 : TestSuite.lvclass
      frame "No Error" :
        subVI listAllTestMethods_359 : TestCase.lvclass:listAllTestMethods.vi
          in   TestCase in         : TestCase.lvclass = TestCase
          in   error in (no error) : Error            = error in (no error)
          out  TestCase out        : TestCase.lvclass
          out  test methods        : [String]
          out  error out           : Error
        for-loop :
          subVI TestCase_Init_772 : TestCase.lvclass:TestCase_Init.vi
            in   TestCase in            : TestCase.lvclass = listAllTestMethods_359::TestCase out
            in   methodName ("runTest") : String           = listAllTestMethods_359::test methods
            in   GUID ("")              : String           unwired
            in   error in (no error)    : Error            = loop_879::shift0
            out  TestCase out           : TestCase.lvclass
            out  error out              : Error
          shift-register loop_879::shift0 : Error :
            init = listAllTestMethods_359::error out
            each = TestCase_Init_772::error out
          tunnel loop_879::out0 : [TestCase.lvclass] auto-indexing = TestCase_Init_772::TestCase out
        subVI TestSuite_Init_115 : TestSuite.lvclass:TestSuite_Init.vi
          in   TestSuite in                    : TestSuite.lvclass unwired
          in   tests (none)                    : [LabVIEW Object]  = loop_879::out0
          in   testSuiteStatusChanged EventRef : User Event refnum{suiteStatusChanged : suiteStatusChanged--Cluster} unwired
          in   GUID ("")                       : String            unwired
          in   error in (no error)             : Error             = loop_879::shift0
          out  TestSuite out                   : TestSuite.lvclass
          out  error out                       : Error
        case_139::out0 = TestSuite_Init_115::error out
        case_139::out1 = TestLoader in
        case_139::out2 = TestSuite_Init_115::TestSuite out
      frame "Error" :
        case_139::out0 = error in (no error)
        case_139::out1 = TestLoader in
        case_139::out2 unwired
    TestLoader out = case_139::out1
    TestSuite = case_139::out2
    error out = case_139::out0
```

A `constant` node (not exercised by this particular VI, which has none on its
own diagram) would declare and read as (`142` illustrative -- the node's own
real BD `uid`, §7/§9):

```
constant GUID_142 : String = "TC-001"
...
in   GUID : String = GUID_142
```

## 17. Open items (never finalized)

1. **VI properties / health / class-context block syntax** in verbose lvnet text
   — required for losslessness, but no concrete block format was rendered.
2. **Per-construct terse reduction** — categories known (§11), not field-by-field.
3. **Auto-indexing input-side marker** — the output tunnel shows `auto-indexing`;
   the array-indexed *input* side still shows the whole-array net and needs a
   matching marker.
4. **Degenerate tunnel collapse** — an all-frames-identical tunnel: collapse to a
   plain wire vs. show faithfully per frame.
5. **Complex constant literal values** (cluster/array/enum/path field values).
   The §4 backslash-escaping rule covers SCALAR string escaping only (a
   plain String constant/default's own text); a cluster/array/enum/path
   constant's field-value syntax remains OPEN.
6. **Concrete line syntax** — DESIGNED for property-node / invoke-node /
   feedback-node / local-variable (§7) and in-place-element (now a scope, §8).
   formula-node and expression-node: DESIGNED (2026-11-10, maintainer) — the
   script is the header's quoted component (§7); the netlist JSON carries
   it as `script`.
7. **Not-yet-modeled constructs** — `timed-loop`, Call By Reference,
   MathScript (proposed keywords, unverified). `global-variable` and
   `shared-variable` are designed (§7).
8. **lvnet text diff gutter** (`+`/`-`/`~`) — the diff was designed as a tree.
9. **`; unconnected` / `; unread`** dangling annotations — decided in principle,
   not sample-confirmed in the final form.

## 18. Implementation notes

- **New renderer, not a rename.** Nothing shipped emits this surface;
  `render_netlist` still produces the old `gamma`/`:=` form. The basis is the
  prototype `.tmp/ir_to_lvnet.py` (JSON → lvnet), which is stale on the operator
  only (`<=` → `=`) and still carries the internal `select`/`shift`/`collect`
  dispatch tags.
- The committed **Phase-1 `build_netlist_from_graph`** builds the *model*; the
  *surface* (this language) is what changes on top of it.
- **Emit from `GraphNode` + `VIContext` facets**, not `Operation`, not
  `describe --format json` — the losslessness gate is `reparse(emit_verbose) ==
  graph`.
- The **same model backs the diff tree**, so the netlist and the diff are
  designed together (stable node uid + net name).
