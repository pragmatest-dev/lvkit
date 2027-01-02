# What counts as a change

`lvkit diff` reports what was edited, not every byte that differs. Read this when a diff shows more or less than you expected.

## How objects are matched

Each node and structure carries an id that LabVIEW saves with it. LVKit matches the two versions by that id, not by name, so a second `Match Pattern` is never mistaken for the first. If LabVIEW gave a node a new id, LVKit matches it by its wiring.

| You did this | Reported? |
|---|---|
| Added or removed a node, structure, constant or frame | Yes |
| Rewired an input | Yes |
| Made a node show another terminal, or one fewer | Yes, naming the terminal |
| Set an Unbundle By Name, Bundle By Name or Property Node row to another field or property | Yes (`+code, -source`) |
| Renamed a field of a cluster | Not on the nodes that use it |
| Changed a node's settings: a Timed Loop's Input Node, an Express VI, a loop's stop condition | Yes, each changed setting with its old and new value |
| Changed a constant's value | Yes (old and new with `-v`) |
| Another subdiagram of a Conditional Disable structure became active | Yes (`active: False -> True`) |
| LabVIEW changed the diagram inside an XNode, such as an Error Ring | No, an XNode is one node |
| Moved a node on the block diagram, or wrapped it in a new structure, with the same wiring | No |
| Moved, resized or recoloured a front-panel object | Yes, marked cosmetic |
| Changed a free label's text | Yes |
| Changed the connector pane | Yes, in text only with `-v` |

## A label change

Commit `d592374` of JKI VI Tester updates a copyright year. In `VI Tester Menu Launch.vi`:

```text
  Front Panel:
~   ▭ free label "© 2007 - 2019 JKI. All Rights Reserved.": text "© 2007 - 2014 JKI. All Rights Reserved." -> "© 2007 - 2019 JKI. All Rights Reserved."

(36 unchanged nodes)
…
```

## Moves and properties

Commit `5bc7205` updates the splash screen. From `VI Tester About.vi`, with `-v`:

```text
  Properties:
~   ▤ source-only: false -> true
…
~       ○ String constant: 'http://jki.net/vi-tester/' -> 'https://github.com/vipm-io/vi-tester'
…
-   ▭ control Blog Button
…
~   ▭ control Website Button: moved (235, 830) -> (204, 672); resized (153, 38) -> (444, 132)
~   ▭ indicator Version: moved (124, 729) -> (194, 828)
…
```

In `--format json`, every change has a `cosmetic` field. It is true for a front-panel object whose only changes are position, size or colour, such as `Version` above. The diff viewer's **Hide cosmetic** button hides these.

## VI Properties

These are compared:

- locking
- execution priority, execution system and reentrancy
- run when opened
- type definition status
- dynamic dispatch, separate compiled code, instance VI, and whether there is a block diagram

Window appearance, toolbar settings and the LabVIEW version are **not** compared. Neither is whether the VI is broken.

## Good to know

- **A resave can still show changes,** such as separate compiled code being turned on, as above.
- **A clean diff is not a byte comparison.** To know whether a file changed at all, ask git.

## Next

- [Compare two VIs](compare-two-vis.md)
- Every row and JSON field: [diff](../reference/diff.md)
