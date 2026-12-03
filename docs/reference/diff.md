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

`text` output is a single recursive containment tree, rendered as a
**netlist** — the same node-first, named-port syntax `describe --verbose`'s
`## Netlist` section uses (see [Netlist](netlist.md)). Every change reads
inline as a change tag (`+`/`-`/`~`) in column 0, followed by netlist syntax
at whatever depth its own containment puts it: a structure's own line reads
`case (selector):` (or `while (...):`/`for (...):`/`sequence:`), and a
node's own line reads `name(port=net, ...) -> outNets` — the node leads,
each wired input bound to its source net by port name, never by position. A
structure is a recursion point: its own scope line, then a quoted
sub-header per affected frame (`"Default":`), with that frame's changes
indented beneath it on their own lines, recursing into nested structures. An
unchanged structure that merely CONTAINS a change still prints its own scope
line (with a space gutter, not a change tag), so nested changes always show
their enclosing `case (...):` context. There are no
`Operations:`/`Wiring:`/`Structures:` sections. Siblings inside a container
print in the VI's own dataflow order (the order the current/head version
places them), not grouped by change kind — a genuinely new node can print
before a genuinely removed one, or the reverse, depending on where each one
falls.

```bash
lvkit diff "Convert File Extension (String)__ogtk.vi" "Convert File Extension (Path)__ogtk.vi" \
  --userlib "samples/OpenG/extracted/File Group 0/user.lib"
```

```text
+ Strip Path(path=file name) -> stripped path, name
+ Convert File Extension (String)__ogtk.vi(new ending (none)=new ending (none), file name=name) -> prev ending, new filename
+ Build Path(name or relative path=new filename, base path=stripped path) -> appended path
- Match Pattern#1(string=file name, regular expression='\\.[~\\.]*$') -> before substring, match substring, after substring, offset past match
- case (new ending (none)):
    "Default":
-     Match Pattern#2(string=new ending (none), regular expression='^\\.') -> before substring, match substring, after substring, offset past match
-     Less Than 0?(x=Match Pattern#2.offset past match) -> result
-     Select(f_value='%s', selector=Less Than 0?.result, t_value='.%s') -> result
-     Format String(0=Select.result, 1=Match Pattern#1.before substring, 5=new ending (none)) -> Format String.2, Format String.4
- = (unnamed str) = "'\\\\.[~\\\\.]*$'"
```

The renamed VI now calls the old one as a SubVI (`+ Convert File Extension
(String)__ogtk.vi(new ending (none)=new ending (none), file name=name) ->
prev ending, new filename`) instead of inlining its old `case (new ending
(none)):` logic (`- case (new ending (none)):`) — everything the removed
case used to contain (`Match Pattern#2`, `Less Than 0?`, `Select`, `Format
String`) nests under its `"Default":` frame, indented beneath the
structure's own line. The OTHER `Match Pattern` instance (`Match Pattern#1`)
— the one that lived outside the case and is unrelated to it — sits at the
top level instead, right alongside the genuinely new/removed nodes. Note the
ordering: the three ADDED nodes print first — that's where the renamed VI's
own dataflow places them — then the removed case and the removed `Match
Pattern#1`, last because they exist only in the OLD version and have no
position in the new one's order.

Pass `-v`/`--verbose` (or its back-compat alias `--long`) for the SAME tree,
plus more depth:

```bash
lvkit diff "Convert File Extension (String)__ogtk.vi" "Convert File Extension (Path)__ogtk.vi" \
  --userlib "samples/OpenG/extracted/File Group 0/user.lib" --verbose
```

```text
  Connector pane:
~   ▭ input file name: String -> Path
~   ▭ output new filename: String -> Path
  Block Diagram:
+   Strip Path(path=file name) -> stripped path, name
+   Convert File Extension (String)__ogtk.vi(new ending (none)=new ending (none), file name=name) -> prev ending, new filename
+   Build Path(name or relative path=new filename, base path=stripped path) -> appended path
-   Match Pattern#1(string=file name, regular expression='\\.[~\\.]*$') -> before substring, match substring, after substring, offset past match
-   case (new ending (none)):
      "Default":
-       Match Pattern#2(string=new ending (none), regular expression='^\\.') -> before substring, match substring, after substring, offset past match
-       Less Than 0?(x=Match Pattern#2.offset past match) -> result
-       Select(f_value='%s', selector=Less Than 0?.result, t_value='.%s') -> result
-       Format String(0=Select.result, 1=Match Pattern#1.before substring, 5=new ending (none)) -> Format String.2, Format String.4
-       ○ String constant = '^\\.'
-       ○ String constant = '.%s'
-       ○ String constant = '%s'
~   ▭ indicator new filename: String -> Path
~   ▭ control file name: String -> Path
-   ○ String constant = '\\.[~\\.]*$'
```

When a VI has VI-level changes, the tree reads as three parallel headings,
each present only if it has changes: **`Connector pane:`** (terminal
add/remove/retype), **`Properties:`** (VI Properties settings, ordered to match
the properties popover), then **`Block Diagram:`** (all the node/wire/constant/
structure changes). Their leaves indent one level under the header. A pure
block-diagram diff (no VI-level changes) skips the headings and renders its rows
flush, as before.

`--verbose` doesn't change WHICH changes are reported, or how they're
nested — it's the exact same containment tree either way. It only adds:
`kind="connector_pane"` rows for the VI's own connector-pane interface (a
distinct concern the change map doesn't cover otherwise) — here, the two
retyped connector-pane terminals under the `Connector pane:` heading LEADING
the tree, since the connector pane is the only kind gated to verbose-only
(Properties rows, when present, show in both tiers — see
[Options](#options); VI health is never a diff row at all, in either tier —
see [JSON output](#json-output)); old→new detail on a modified constant's
value instead of just its name; and, when at least one other change is
present, a trailing `(N unchanged nodes)` tally AFTER the tree. This pair
happens to share no unchanged nodes at all, so no tally appears in either
tier.

The `+`/`-`/`~` gutter (column 0) is orthogonal to WHAT changed — the same
tag prefixes a structure's `case (...):` line, a node's `name(port=net, ...)
-> outNets` line, and a constant's `= name = value` line alike. A
`frame`/`value`-kind change (a whole case/sequence frame added, removed, or
reselected) has no line of its own: its tag folds straight onto the quoted
frame header it decorates (e.g. `+ "4":` for a brand-new case value with
content added inside it) instead of appearing as a separate line — that line
already says everything a repeated one would. A wire whose sink is otherwise
unchanged but sits alongside an added/removed node at the same containment
depth is suppressed outright — that node's own `name(port=net, ...) ->
outNets` line already shows the net inline, so a standalone wire line would
just repeat it. A wire change with no such sibling — an unchanged node
losing or gaining a connection, with no node add/remove alongside it — still
renders its own `sink = source` line, and a REMOVED wire always renders even
when nothing else at that containment depth changed; see [Netlist: Diff
annotations](netlist.md#diff-annotations) for a worked example. (A constant
edited IN PLACE — same UID, new value or type — reads as its own instance line like
any other modified node, since it's tracked in the UID-keyed change map by
its stable UID; only an ADDED or REMOVED constant, which has no UID of its
own to key on, goes through the separate name/value-matched list and keeps
the dedicated `=` marker, e.g. `+ = name = value`.)

If the two VIs are identical, `--format text` (both the default and
`--verbose`) prints a single line, `No changes detected.`, instead of an empty
diff/report. `--format json` and `--format html` still produce output when the
VIs are identical — an empty `changes` list, or a viewer with nothing in the
change list to select.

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
element of its own). A property entry's `uid` is `property:{raw_field}` (the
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

## Interactive diff viewer

```bash
lvkit diff "Convert File Extension (String)__ogtk.vi" "Convert File Extension (Path)__ogtk.vi" \
  --userlib "samples/OpenG/extracted/File Group 0/user.lib" --open
```

This writes `outputs/vi-diff/Convert File Extension (String)__ogtk__Convert File Extension (Path)__ogtk.html`
and opens it in the browser. The file is a single self-contained HTML page —
no server, no external JS/CSS — so it works equally well opened locally, sent
in a review, or hosted as a static CI artifact.

- Four view modes, switchable from the toolbar: **overlay** (the default —
  overlays both VIs with an opacity slider), **before**, **after**, and
  **split** (two panes — before above, after below — that pan and zoom
  together).
- A numbered change list in the sidebar covers every added/removed/modified
  node or wire; each entry's number is drawn as a badge on the diagram next to
  the element it correlates with.
- Clicking a change in the list (or its badge on the diagram) jumps to it;
  **prev**/**next** buttons, or the `p`/`n` keys, step through the list in
  order.
- Selecting a change spotlights it — the rest of the diagram dims — and
  zooms/centers on it. If the change lives inside a case or sequence frame
  that isn't the one currently showing, the viewer switches that frame into
  view first, in both panes, so a change never hides behind an unselected
  case.
- Independent zoom (toolbar buttons, `+`/`-` keys, or Ctrl/Cmd+scroll) is
  shared across all four view modes.
- A link into the viewer can open a specific change: the viewer reads the
  change, view mode, change-list mode and frames from the URL fragment
  (`#c=N&view=overlay&list=tree&frame=UID:POSITION`, a frame of the after
  version by its position; the before pane shows the same frame). It reads
  the fragment once when the page opens and does not update it as you click.

### Flat vs. tree change list

A **Flat / Tree** toggle sits above the change list. **Flat** (the default)
is the numbered list in engine order, one row per change. **Tree** regroups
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

`diff` exits `1` when `vi_a` or `vi_b` doesn't exist, when `--open` is
combined with `--format text`/`--format json`, or when either VI cannot be read
(for example, a corrupt or truncated file, or a path that isn't a `.vi` file).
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

- [Netlist](netlist.md) — the node-first, named-port grammar this page's `text` output renders, documented in full (including the diff-specific gutter/suppression rules).
- [describe](describe.md) — a snapshot of a single VI's signature and operations.
- [render](render.md) — a faithful diagram of a single VI, for visual comparison.
- [structure](structure.md) — the same terminal/operation/wiring breakdown for `.lvlib`/`.lvclass` members.
- [SubVI & vi.lib resolution](subvi-resolution.md) — the resolution flags `diff` shares with the other commands.
