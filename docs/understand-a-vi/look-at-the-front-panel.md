# Look at the front panel

`lvkit render` also draws the front panel as it was saved, with its controls, labels and decorations. Use it to see what an operator sees, or what a `.ctl` type definition looks like. For names and types only, [describe the VI](describe-a-vi.md).

![A front panel drawn by LVKit](../_assets/front-panel.png)

## Draw it

```bash
lvkit render source/Classes/TestCase/run.vi --view front-panel -o panel.svg
```

```text
Rendered panel.svg
Complete
1 control(s) record no label and are named control_<uid> (--format json lists them)
```

| `--view` | What you get |
|---|---|
| `block-diagram` | The block diagram. Default for SVG. |
| `front-panel` | The front panel. |
| `combined` | Both in one file with a tab for each. Default for `--format html`. |
| `both` | Two files. |

```bash
lvkit render source/Classes/TestCase/run.vi --view both -o out/run.svg
```

```text
Rendered out/run.block-diagram.svg
Rendered out/run.front-panel.svg
…
```

## Draw a control file

A `.ctl` has only a front panel, so it needs no `--view`:

```bash
lvkit render "source/Classes/TestCase/private/method--Enum.ctl" -o method.svg
```

Asking for its block diagram is an error (exit code 2):

```text
Error: method--Enum.ctl is a control, which has only a front panel (use --view front-panel)
```

## Hidden objects, tabs and the window

- The saved window is a dashed outline, and objects outside it are drawn too.
- Objects that were hidden when the VI was saved are not shown until you click **Show hidden**.
- A tab control opens on the page that was showing at save time. Click another tab to see its page.

## What is not drawn

The picture is the saved panel, not a running one. Some content is missing:

| Object | What you see |
|---|---|
| Graph or chart | The plot area. No traces or axis scales. |
| Listbox | The grid. No row text or check boxes. |
| Picture control | A placeholder icon, not the drawing. |
| A control type LVKit doesn't draw | A dashed, labelled box. |

## Next

- [View a block diagram](view-a-block-diagram.md)
- All options: [render](../reference/render.md)
