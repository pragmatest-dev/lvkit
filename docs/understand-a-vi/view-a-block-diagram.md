# View a block diagram

`lvkit render` draws a VI's block diagram as a page you can open in any browser, to read it on a machine without LabVIEW or to attach it to a review. To compare two versions, use [Compare two VIs](../review-changes/compare-two-vis.md) instead.

![The block diagram of run.vi, drawn by LVKit](../_assets/run-block-diagram.png)

## Draw one VI

```bash
lvkit render source/Classes/TestCase/run.vi --format html -o run.html
```

```text
Rendered run.html
Complete
1 control(s) record no label and are named control_<uid> (--format json lists them)
```

The file is self-contained: no server, no LabVIEW. In it you can:

- zoom and pan,
- switch case and sequence frames with the structure's selector,
- hover a node to see its terminal names and types (a Timed Loop's Input Node also
  lists what it is set to),
- switch to the VI's [front panel](look-at-the-front-panel.md).

| Option | What you get |
|---|---|
| `--format html` | An interactive page |
| `--format svg` (default) | The diagram alone, to embed elsewhere |
| `--theme dark` or `auto` | A dark diagram, or one that follows the viewer's setting |

**Pass `-o`.** Without it, LVKit draws into its cache and only tells you where:

```text
Rendered run → cached (…/vi.svg). Pass -o FILE to write a file.
```

## Draw a folder

Point `render` at a folder to draw every VI and `.ctl` under it. With `-o`, the output folder mirrors the source tree.

```bash
lvkit render source/Classes/TestCase --format html -o diagrams
```

```text
34 files — 33 rendered, 1 already fresh → diagrams
…
```

A file that was already drawn and hasn't changed is not drawn again.

## When a subVI is not found

LVKit looks for a subVI at the path its caller records. If the file is not there, the command still succeeds: the call is drawn as a box with the subVI's name instead of its icon, and LVKit can't tell you its terminals. Copy `run.vi` alone into an empty folder and `describe` shows the same thing, names without signatures:

```text
## Dependencies
  Clear All Errors__jki_lib_error_handling -- VI Tester.vi
  Is an Error (error cluster)__jki_lib_error_handling -- VI Tester.vi
  TestCase.lvclass:CallTestMethod.vi
…
```

Keep the VI inside its project. For subVIs from `vi.lib`, `user.lib` (OpenG and other toolkits) or `instr.lib`, name the folder:

```bash
lvkit render "My VI.vi" --format html --userlib path/to/user.lib -o my-vi.html
```

[Where LVKit looks for subVIs](../fundamentals/where-lvkit-looks-for-subvis.md) explains the search.

## Good to know

- **A node LVKit has no glyph for is still drawn,** as a labelled box.
- **You can draw a VI inside VS Code** by opening it with the [extension](../reference/vscode-extension.md).

## Next

- [Look at the front panel](look-at-the-front-panel.md)
- All options: [render](../reference/render.md)
