# Compare two VIs

`lvkit diff` says what changed between two versions of a VI or `.ctl`: nodes, structures, constants, wiring and front-panel objects. Use it to review a change without opening both in LabVIEW. It compares two versions of one file best; two unrelated VIs mostly show as removed and added.

## Get two versions

This example is a real change in JKI VI Tester: commit `3fb850d` lets a test be skipped from `setUp`.

```bash
git show 3fb850d~1:source/Classes/TestCase/run.vi > before.vi
git show 3fb850d:source/Classes/TestCase/run.vi > after.vi
```

## Read the text

```bash
lvkit diff before.vi after.vi --before-original-path source/Classes/TestCase/run.vi --after-original-path source/Classes/TestCase/run.vi
```

```text
  case (error in (no error)):
    "No Error":
      case (Unbundle By Name#1.isSkipped):
        "False":
          case (startTest.vi.error out):
            "No Error":
+             Unbundle By Name#2(input cluster=CallTestMethod.vi#1.TestCase out) -> isSkipped
              case (CallTestMethod.vi#1.Test Method Error):
+               ▪ tunnel (isSkipped)
                "No Error":
+                 case (Unbundle By Name#2.isSkipped):
                    "True":
+                     addSkipped.vi#2(error in (no error)=case-structure#684.selector, test=CallTestMethod.vi#1.TestCase out, TestResult in=startTest.vi.TestResult in) -> error out, TestResult out
+                     ○ DBL constant
+                 Unbundle By Name#4(input cluster=CallTestMethod.vi#3.TestCase out) -> isSkipped
-                 x = isSkipped
…
```

The two `--…-original-path` options say where each copy came from, so LVKit finds the subVIs that `run.vi` points to. Leave them out when you compare files that are still in their project.

| Mark | Meaning |
|---|---|
| `+` | Added |
| `-` | Removed |
| `~` | Changed in place |
| none | Unchanged; shown so you know where the change sits |

Read it from the outside in: the case structures and frame names lead to the change. Here the new version unbundles `isSkipped` after `setUp`, takes it into the next case structure through a new tunnel, and adds a case that calls `addSkipped.vi` when it is True. `#1`, `#2` tell apart nodes with the same name. `- x = isSkipped` is an old wire into a terminal named `x` that is gone.

Add `-v` for constant values, connector pane changes and a count of unchanged nodes.

## See it on the diagram

```bash
lvkit diff before.vi after.vi --before-original-path source/Classes/TestCase/run.vi --after-original-path source/Classes/TestCase/run.vi --open
```

![The diff viewer showing two versions of run.vi](../_assets/run-diff-viewer.png)

`--open` writes one HTML file and opens it. Use `-o FILE --format html` to write it without opening.

| In the viewer | Does |
|---|---|
| **Split** / **Overlay** | Before above after, or both stacked with a slider |
| Change list, **prev** / **next** (`p`, `n`) | Jumps to a change and switches to its frame |
| **Flat** / **Tree** | A numbered list, or grouped by structure |
| **Hide cosmetic** | Hides front-panel changes that only move, resize or recolour. Shown only when there are some. |
| **Block Diagram** / **Front Panel** | Switches picture, when the panel has a picture to compare |

## Good to know

- **No output about a node means it did not change in a way LVKit reports.** See [What counts as a change](what-counts-as-a-change.md).
- **Two identical VIs print `No changes detected.`** and still exit 0.

## Next

- [Review changes in git](review-changes-in-git.md) · [Diff in CI](diff-in-ci.md)
- All options: [diff](../reference/diff.md)
