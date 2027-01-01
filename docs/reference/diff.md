# diff

Compare two versions of a VI: added/removed terminals, changed operations, and
rewired connections. `diff` never requires primitive or vi.lib mappings, so it
works on any two VIs out of the box. Useful in code review and CI to see what
actually changed in a binary `.vi` file, not just that it changed.

Output is picked along two independent axes: `--format` selects the
serialization (`text`, `json`, or `html`), and `-v`/`--verbose` selects the
detail level within `text`. They compose independently — `--format` never
implies a detail level, and `--verbose` has no effect on `json` or `html`.

Both `text` tiers, and `json`/`html`, project the SAME UID-keyed change map —
`diff` matches nodes and structures by their stable LabVIEW UID (not by name),
so an added or removed instance of a repeated node name is never confused with
a rewire of an unrelated one, and a node merely wrapped in a new structure or
handed a fresh UID never shows up as a phantom change. `-v`/`--verbose` only
adds DEPTH to the same set of changes — it never shows a different diff.

## Synopsis

```bash
lvkit diff <vi_a> <vi_b> [options]
```

## Arguments

| Argument | Description |
|----------|-------------|
| `vi_a` | Path to the first `.vi` or `.ctl` file. |
| `vi_b` | Path to the second file: a `.vi` when the first is, else a `.ctl`. |

## Options

| Option | Description |
|--------|-------------|
| `--format {text,json,html}` | Output serialization. `text` (default) is a concise, logical change summary — node/structure add/remove, wire connectivity, constant value changes — printed to stdout. `json` serializes the diff engine's UID-correlated change map (`ChangeMap.to_dict()`) — for scripts, CI, or an AI agent reading the diff. `html` writes a self-contained [interactive diff viewer](#interactive-diff-viewer) to a file. |
| `-v`, `--verbose` | Show the change summary in full depth: the VI's own connector-pane changes (a connector-pane terminal added/removed/retyped — verbose-only, unlike Properties, which always show; a control's front-panel changes, such as moved or resized, show in both), old→new detail on modified values, and a trailing unchanged-node tally. Both tiers already show the full recursive containment tree — `--verbose` adds depth, never a different shape. Only affects `--format text` — a detail level, not a format. |
| `--long` | Back-compat alias for `--verbose`. |
| `-o FILE`, `--output FILE` | Output file path. Used by `--format html` (default `outputs/vi-diff/<stemA>__<stemB>.html` when omitted) and `--format json` (prints to stdout instead when omitted). Has no effect on `--format text`, which always goes to stdout. |
| `--open` | Render `--format html` and open it in a browser. With no explicit `--format`, `--open` resolves the format to `html`; combined with `--format text` or `--format json` it's an error (`Error: --open requires --format html`, exit `2`, a usage error). |
| `--load-mode {none,minimal,full}` | How deep to load dependencies when resolving SubVI signatures. Default `minimal` — enough to compare the diagram accurately without walking the full SubVI tree. |
| SubVI resolution flags | `--vilib`, `--userlib`, `--instrlib`, `--project-root`, `--no-auto-vilib` — see [SubVI & vi.lib resolution](subvi-resolution.md). |

`--format` is becoming lvkit's house convention for output selection across
subcommands (a single flag for mutually exclusive output projections, rather
than one boolean per format); other commands' existing `--json` booleans will
migrate to it over time, with `--json` kept as an alias.

## Example

```bash
lvkit diff "Convert File Extension (String)__ogtk.vi" "Convert File Extension (Path)__ogtk.vi" \
  --userlib "samples/OpenG/extracted/File Group 0/user.lib"
```

```text
  Block Diagram:
+   Strip Path(path=file name) -> stripped path, name
+   Convert File Extension (String)__ogtk.vi(new ending (none)=new ending (none), file name=name) -> prev ending, new filename
+   Build Path(name or relative path=new filename, base path=stripped path) -> appended path
-   Match Pattern#1(string=file name, regular expression="\\.[~\\.]*$") -> before substring, match substring, after substring, offset past match
-   case (new ending (none)):
      "Default":
-       Match Pattern#2(string=case-structure#60.selector, regular expression="^\\.") -> before substring, match substring, after substring, offset past match
-       Less Than 0?(x=Match Pattern#2.offset past match) -> x < 0?
-       Select(f="%s", s=x < 0?, t=".%s") -> s? t:f
-       Format String(0=s? t:f, 1=Match Pattern#1.before substring, 5=case-structure#60.selector) -> Format String.2, Format String.4
-       ○ String constant
-       ○ String constant
-       ○ String constant
~   ▭ indicator new filename: part 3 foreground colour #FFFFFF -> default; part 3 state 1 foreground colour default -> #000000; part 3 state 1 background colour default -> #B3B3B3; part 3 state 2 foreground colour #FFFFFF -> #000000; part 5 > body foreground colour default -> #B3B3B3; part 5 > body background colour default -> #B3B3B3
~   ▭ control file name: moved (21, 63) -> (14, 63); resized (100, 38) -> (130, 38); part 3 background colour default -> #B3B3B3; part 3 state 1 foreground colour default -> #000000; part 3 state 2 foreground colour #FFFFFF -> #000000; part 5 > body foreground colour default -> #B3B3B3; part 5 > body background colour default -> #B3B3B3
-   ○ String constant
  Front Panel:
~   ▭ control new ending (none): moved (22, 118) -> (14, 118)
~   ▭ free label "…": moved (24, 189) -> (16, 202)
```

(The free label's text, a long licence notice, is shortened to `…`.)

`text` output is a tree of change lines. It is a change list with its own line
forms, not [lvnet](lvnet.md) (the text `describe --format lvnet` prints). Each row
starts with a change tag (`+` added, `-` removed, `~` modified) in column 0; a row
that carries no change of its own, such as a structure that only contains
changes, has a space there. Indentation shows containment.

| Row | Form |
|-----|------|
| Node | `name(port=net, ...) -> outNets`: each wired input bound to its source net by port name, then the nets it produces. `Match Pattern#2` is the second `Match Pattern` in the diagram; a net inside a structure may be named by the structure's terminal (`case-structure#60.selector`). A modified node ends with what changed, in parentheses: a terminal it gained or lost (`+field`, `-param`), the variable it now reads or writes (`old -> new`) and each changed setting (`Mode: 3 -> 2`). A rewired input has its own row (`~ Period = b.vi (was a.vi)`). |
| Structure | `case (selector):`, `while (...):`, `for (...):` or `sequence:`, then a quoted sub-header per affected frame (`"Default":`) with that frame's rows indented beneath it. A structure that is unchanged but contains a change prints its own line with a space in column 0. |
| Constant | `○ String constant`. Terse text shows no value; `--verbose` appends ` = <value>` for an added or removed constant and `: old -> new` for a modified one. A string constant inside a node line is written in double quotes (`regular expression="^\\."`). |
| Control or indicator | `▭ control <name>` or `▭ indicator <name>`, then `: ` and the facts that changed: `moved (x, y) -> (x, y)`, `resized (w, h) -> (w, h)`, a part's colour (`part 3 state 1 foreground colour default -> #000000`). |
| Tunnel | `▪ <kind>`, a loop or case tunnel, shift register or count terminal, named in LabVIEW's words. |
| Property | `▤ <property>: old -> new`, under `Properties:`. |

The renamed VI calls the old one as a subVI (`+ Convert File Extension
(String)__ogtk.vi(new ending (none)=new ending (none), file name=name) ->
prev ending, new filename`) instead of containing its logic. The removed `case
(new ending (none)):` holds everything it used to contain (`Match Pattern#2`,
`Less Than 0?`, `Select`, `Format String` and three string constants) under its
`"Default":` frame. `Match Pattern#1`, which sat outside the case, is listed at the
top level beside the added nodes. Siblings print in the VI's own dataflow order,
the order of the second VI: the three added nodes come first, then the removed
`Match Pattern#1` and the removed case, which exist only in the first VI and have
no position in the second's order. Not grouped by change kind: a new node can
print before a removed one, or after.

A control or indicator is a terminal on the diagram, so its `▭` rows sit under
`Block Diagram:`; the `Front Panel:` group lists the other panel changes (see
[Front panel](#front-panel)). When the diff has a `Front Panel:`, `Connector pane:`
or `Properties:` group, the diagram changes sit under a `Block Diagram:` heading. A
diff with only diagram changes prints its rows flush at column 0, with no heading.
Two `Measurement UI.vi` files that differ only in their controls and indicators:

```bash
lvkit diff "VISA Measurement/VISA Measurement/Measurement UI.vi" \
  "NI-DMM Measurement/NIDmmMeasurement/Measurement UI.vi" --no-auto-vilib
```

```text
+ ▭ control Resolution in Digits
+ ▭ control pin_name
- ▭ control read byte count
- ▭ control end read on term char
+ ▭ control Range
+ ▭ indicator Signal Out of Range
+ ▭ indicator Measurement
+ ▭ indicator Absolute Resolution
+ ▭ control Measurement Type
- ▭ control end write on term char
- ▭ control pin name
- ▭ control command
- ▭ control baud rate
- ▭ control data bits
- ▭ control parity
- ▭ control stop bits
- ▭ control flow control
- ▭ indicator response
```

Pass `-v`/`--verbose` (or its alias `--long`) for the same tree, plus more depth:

```bash
lvkit diff "Convert File Extension (String)__ogtk.vi" "Convert File Extension (Path)__ogtk.vi" \
  --userlib "samples/OpenG/extracted/File Group 0/user.lib" --verbose
```

```text
  Connector pane:
~   ▭ input file name: String -> Path; default '' -> default Path("/")
~   ▭ output new filename: String -> Path; default '' -> default Path("/")
  Block Diagram:
+   Strip Path(path=file name) -> stripped path, name
+   Convert File Extension (String)__ogtk.vi(new ending (none)=new ending (none), file name=name) -> prev ending, new filename
+   Build Path(name or relative path=new filename, base path=stripped path) -> appended path
-   Match Pattern#1(string=file name, regular expression="\\.[~\\.]*$") -> before substring, match substring, after substring, offset past match
-   case (new ending (none)):
      "Default":
-       Match Pattern#2(string=case-structure#60.selector, regular expression="^\\.") -> before substring, match substring, after substring, offset past match
-       Less Than 0?(x=Match Pattern#2.offset past match) -> x < 0?
-       Select(f="%s", s=x < 0?, t=".%s") -> s? t:f
-       Format String(0=s? t:f, 1=Match Pattern#1.before substring, 5=case-structure#60.selector) -> Format String.2, Format String.4
-       ○ String constant = '^\\.'
-       ○ String constant = '.%s'
-       ○ String constant = '%s'
~   ▭ indicator new filename: String -> Path; part 3 foreground colour #FFFFFF -> default; part 3 state 1 foreground colour default -> #000000; part 3 state 1 background colour default -> #B3B3B3; part 3 state 2 foreground colour #FFFFFF -> #000000; part 5 > body foreground colour default -> #B3B3B3; part 5 > body background colour default -> #B3B3B3
~   ▭ control file name: String -> Path; moved (21, 63) -> (14, 63); resized (100, 38) -> (130, 38); part 3 background colour default -> #B3B3B3; part 3 state 1 foreground colour default -> #000000; part 3 state 2 foreground colour #FFFFFF -> #000000; part 5 > body foreground colour default -> #B3B3B3; part 5 > body background colour default -> #B3B3B3
-   ○ String constant = '\\.[~\\.]*$'
  Front Panel:
~   ▭ control new ending (none): moved (22, 118) -> (14, 118)
~   ▭ free label "…": moved (24, 189) -> (16, 202)
```

`--verbose` reports the same changes in the same nesting. It adds:

- the `Connector pane:` group (a connector-pane terminal added, removed or retyped), here the two retyped terminals `String -> Path` with their defaults. The connector pane is the one group that only `--verbose` shows; `Properties:` shows in both tiers.
- the retype and default (`String -> Path; default '' -> default Path("/")`) on a control or indicator row. Terse shows only the panel facts (`moved`, `resized`, colours).
- the value of an added or removed constant (`○ String constant = '^\\.'`), or `old -> new` for a modified one.
- a trailing `(N unchanged nodes)` line after the tree when there is at least one other change. This pair prints no tally.

VI health is never a diff row in either tier (see [JSON output](#json-output)).

A `frame` or `value` change (a whole case or sequence frame added, removed or
reselected) has no line of its own: its tag is on the quoted frame header, such as
`+ "4":` for a new case value with content inside it; an added or removed
subdiagram of a Conditional Disable structure that is the active one says so
(`+ "SYM==C": active: True`). A wire change prints as its own line: the sink and
the source it is wired to. The wires of an added or removed node have no line of
their own, because that node's `name(port=net, ...) -> outNets` line already
shows them. A constant edited in place (same uid, new value or type) is an ordinary `~`
row.

If the two VIs are identical, `--format text` (default and `--verbose`) prints a
single line, `No changes detected.` `--format json` and `--format html` still
produce output: an empty `changes` list, or a viewer with nothing in the change
list to select.

## Front panel

A VI's front panel is compared as well as its block diagram. Its changes are listed under a
**`Front Panel:`** group beside `Connector pane:`, `Properties:` and `Block Diagram:`:

```text
  Front Panel:
+   ▭ free label "Notes"
~   ▭ control Time (min): default 16.0 -> default 15.0; moved (-1740, -1524) -> (-1768, -1652); resized (245, 293) -> (224, 292); slider foreground colour #FF0000 -> #64FF00
~   ▭ cluster field Notes:.Session ID: default 'Imaging Session' -> default 'Imaging Session One'; moved (160, 96) -> (160, 92)
```

A control, indicator, cluster field, free label, decoration, group, tab page or Subpanel
that was added, removed or changed is one change; a change reads as the facts that
differ: name, type, caption, default value, starts hidden, the tab page it is on,
position, size and the colour of each named part (`slider foreground colour`,
`scale > major tick foreground colour`). A control that is also a Connector pane
terminal is one change, not two: its panel facts join the terminal's change, and
its default value is the Connector pane's. A position is compared in the
frame the object is stored in (the pane's content, or the group or tab page that
holds it), so a group that moved is one change, not one per object in it. A
window's place or size and a pane's scroll are not changes: the pictures draw the
content in one frame and the window as a box over it.

A `.ctl` has only a front panel, so its diff is this group alone; a `.vi` and a
`.ctl` cannot be compared with each other (exit 2).

## JSON output

```bash
lvkit diff "Convert File Extension (String)__ogtk.vi" "Convert File Extension (Path)__ogtk.vi" \
  --userlib "samples/OpenG/extracted/File Group 0/user.lib" --format json
```

Prints the diff engine's `ChangeMap` as JSON: `{"changes": [...], "common_nodes":
N, "frame_pairs": [...], "before": {...}, "after": {...}}` (`before`/`after` name
and locate the two VIs), plus `fp_frame_pairs` when the front panel has a tab control (below) — no other top-level keys. `changes` has one entry per added/removed/
modified node, wire, structure, constant, FP control/indicator (`kind:
"terminal"`), or VI-level facet (`kind: "property"`/`"connector_pane"` — the
VI's own Properties/connector-pane interface, rendered as ordinary entries
here too, unlike the text report where the connector pane is verbose-only).
Each entry has `uid`, `full_id`, `kind`, `change` (`added`/`removed`/
`modified`), `label`, `detail`, `element`, `pictures` and diagram geometry (`bounds`, `path`, and
for a modified element the prior-version `bounds_before`/`path_before` —
always `null` for a property/connector_pane entry, which has no diagram
element of its own). A modified node's `detail` lists only what changed: a
Timed Loop's Input Node or an Express VI has one part per changed setting
(`Period: 100 → 200; Mode: 3 → 2`), not its whole configuration. A setting whose
input is wired says so (`Period: 100 (wired, not used) → 200`), because LabVIEW
then takes the wire's value. When a version's settings can't be read, the part is
`configuration not compared (before: …)` with the reason; an Express VI that can't
be read in either version has no such part, only a warning for each. A Bundle By Name,
Unbundle By Name or Property Node row set to another field or property is
one gained and one lost (`+code, -source`). A wire's sink
terminal, which the rendered diagram tags its drawn wire with (`data-sink`), is its entry's `uid`; `path_before_sink` is the same for
`path_before` and `chain_sinks` has one per `chain_paths` entry. A property entry's `uid` is `property:{raw_field}` (the
underlying `VIProperties`/`KindProps` field name, e.g. `property:lock_state`
— not its curated `label`, e.g. `"lock"`); `common_nodes` is the count of
nodes matched unchanged across both VIs. An entry inside a case, Diagram
Disable, event or stacked-sequence frame says where it is in each version:
`location_after` and `location_before` list, outermost first, every frame it
is inside as `{"structure": "<uid>", "frame": <position>, "value": ...}` —
`frame` is the frame's position in its structure (0 for the first), `value`
the list of values the frame shows. `[]` as the location means the VI's own
diagram, including inside a loop or flat sequence there; `null` means the
element is not in that version (an added element
has no `location_before`, a removed one no `location_after`). `frame_pairs` is a
list with one `{"before": "<uid>", "after": "<uid>", "pairs": [...]}` per
structure matched across the versions (its uid in each version; they differ
when LabVIEW gave the structure a new uid and the diff matched it by its
wiring);
`pairs` lists the frames that are
the same frame in both versions, as `[before position, after position]` —
matched by value, then by contents; an added or removed frame has no pair. **VI health is never diffed** — it's
an emergent characteristic, not an authored change (`describe`/the index
still surface it) — so no `kind: "health"` entry, and no `health:`-prefixed
`uid`, ever appears in this JSON. This is the same change map `--format html`
renders into the viewer below, and what an editor integration or AI agent
should parse instead of scraping `text` output.

A front-panel entry names its picture or pictures in `pictures` (`"block-diagram"`,
`"front-panel"`; a control that is a Connector pane terminal is in both) and carries
`fp_uid` (the object's own uid), `fp_bounds` and `fp_bounds_before` (its rectangle in the
panel picture, after and before) and, for an object on a tab page that is not the one
shown, `fp_location_after`/`fp_location_before` (the tab control's uid and the page, as
`location_after` does for a frame). Its `kind` is `control`, `indicator`, `field`,
`free_label`, `decoration`, `group`, `tab_page` or `subpanel` (`terminal` when the
control is a Connector pane terminal). `fp_frame_pairs` is `frame_pairs` for the tab
controls: one entry per tab control matched across the versions, its pairs the pages that
are the same page in both. It is absent when the panel has no tab control.

Each entry also has `cosmetic`: `true` when the only changes to a panel object are that
it moved, was resized or was recoloured, `false` otherwise. A cluster field's `fp_bounds`
is the field's own rectangle. It is the whole array's when the cluster is an array element,
the whole refnum's for a field of a refnum's data, and the cluster's when the VI stores no
position for one of its fields.

## Interactive diff viewer

```bash
lvkit diff "Convert File Extension (String)__ogtk.vi" "Convert File Extension (Path)__ogtk.vi" \
  --userlib "samples/OpenG/extracted/File Group 0/user.lib" --open
```

This writes `outputs/vi-diff/Convert File Extension (String)__ogtk__Convert File Extension (Path)__ogtk.html`
and opens it in the browser. The file is a single self-contained HTML page —
no server, no external JS/CSS — so it works equally well opened locally, sent
in a review, or hosted as a static CI artifact.

- Two view modes, switchable from the toolbar: **Split** (the default — before
  above, after below, panning and zooming together) and **Overlay** (both
  versions stacked, with an opacity slider).
- A numbered change list in the sidebar covers every added/removed/modified
  node or wire; each entry's number is drawn as a badge on the diagram next to
  the element it correlates with.
- Clicking a change in the list (or its badge on the diagram) jumps to it;
  **prev**/**next** buttons, or the `p`/`n` keys, step through the list in
  order.
- A **Hide cosmetic** button hides the front-panel changes that only move, resize
  or recolour an object: their list rows, their highlights, and their stops in
  **prev**/**next**. The button is shown only when the diff has such a change, and
  is off when the page opens.
- Selecting a change spotlights it — the rest of the diagram dims — and
  zooms/centers on it. If the change lives inside a case or sequence frame
  that isn't the one currently showing, the viewer switches that frame into
  view first, in both panes, so a change never hides behind an unselected
  case.
- Zoom (toolbar buttons, `+`/`-` keys, or Ctrl/Cmd+scroll) is shared across
  both view modes.
- A link into the viewer can open a specific change: the viewer reads the
  change, view mode, change-list mode and frames from the URL fragment
  (`#c=N&view=overlay&list=tree&frame=UID:POSITION`, a frame of the after
  version by its position; the before pane shows the same frame). It reads
  the fragment once when the page opens and does not update it as you click.

### Flat vs. tree change list

A **Flat / Tree** toggle sits above the change list. **Flat** (the default)
is the numbered list in engine order, one row per change, each cut at the
panel's width; the selected row scrolls into view and shows its full text (a very
long one scrolls inside the row). **Tree** regroups
the SAME list by containment into exactly the structure the `text`
containment tree above prints (the same rows, computed with it):
a structure is a recursion point, its frames are quoted sub-headers, and
contained changes nest beneath them. Every row keeps its number badge and
click-to-select behavior in either mode — switching modes only changes how
the list is grouped, never which change a click selects or what it does.

## Exit codes

`diff` exits `0` whenever it successfully compares the two VIs — **including
when they're identical**. The exit code does not tell you whether the VIs
differ; a CI step that needs to gate on "did this VI change" has to check the
printed output (`No changes detected.` vs. a diff/report), or parse the
`json`/`html` output, rather than the exit code.

`diff` exits `2` when `vi_a` or `vi_b` doesn't exist or when `--open` is combined
with `--format text`/`--format json`, and `1` when either VI cannot
be read (for example, a corrupt or truncated file).
An unreadable VI is reported as a warning naming it plus a `Stopped` summary on
stderr, with no traceback. A SubVI that cannot be read does not stop the diff: it
is reported and `diff` exits `3`. See [problems](problems.md).

## Notes

- `diff` compares two individual `.vi` files. To cover a change set in CI,
  invoke it once per changed VI from your pipeline.
- `diff` runs without a `.lvkit/` resolution store — pass `--project-root` if
  one exists, but `diff` doesn't require [`setup`](setup.md) to have been run
  first.
- If a SubVI referenced by either VI isn't at the path its caller records, `diff`
  doesn't fail: that SubVI is recorded as an unresolved dependency and the
  comparison proceeds with what could be loaded.
- Because `vi.lib` auto-detection uses whatever LabVIEW is installed on the
  machine (see [SubVI & vi.lib resolution](subvi-resolution.md)), pass
  `--no-auto-vilib` for a diff that's identical across machines and in CI.
- Also available one-click, with no CLI, as the [VS Code extension](vscode-extension.md)'s
  Open Visual Diff command.

## See also

- [lvnet](lvnet.md) — the text form `describe --format lvnet` prints for a single VI or `.ctl`.
- [describe](describe.md) — a snapshot of a single VI's signature and operations.
- [render](render.md) — a faithful diagram of a single VI, for visual comparison.
- [structure](structure.md) — the same terminal/operation/wiring breakdown for `.lvlib`/`.lvclass` members.
- [SubVI & vi.lib resolution](subvi-resolution.md) — the resolution flags `diff` shares with the other commands.
