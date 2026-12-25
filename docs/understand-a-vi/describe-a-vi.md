# Describe a VI

`lvkit describe` turns one VI into text: its connector pane, properties, subVIs, structures and nodes. Use it to search a VI, paste it into a ticket, or hand it to a program. To see the wiring as a picture, [view the block diagram](view-a-block-diagram.md).

## Pick a format

| You want | Use |
|---|---|
| To read a summary | `--format text` (default) |
| Every node, terminal and wire, as text you can search or compare | `--format lvnet` |
| Fields for a script to read | `--format json` |

## Text: the summary

```bash
lvkit describe source/Classes/TestCase/run.vi
```

```text
…
## Outputs
  TestCase out: TestCase.lvclass
  TestResult out: TestResult.lvclass
  error out: Error
…
## Control Flow
  Case structure (2 frames, gated on error in (no error))
…
## Operations
Case Structure (2 frames)
  Frame "No Error":
    Equal? [prim 1102]
    VITesterUtilities.lvlib:Get LVClass Name from TD.vi(error in, Variant) -> error out, LVClass Name
…
```

The operations show what is inside each frame. `[prim 1102]` is LabVIEW's internal number for a built-in function (its `primResID`).

## lvnet: the whole diagram

```bash
lvkit describe --format lvnet source/Classes/TestCase/run.vi
```

```text
…
subvi 'addSkipped.vi'#607 : 'TestResult.lvclass:addSkipped.vi':
  out 'error out' : Error
  out 'TestResult out' : Class{'TestResult.lvclass'}
  in 'error in (no error)' : Error = case-structure#1703::in0
  in 'test' : Class{'LabVIEW Object'} = case-structure#1703::in2
  in 'TestResult in' : Class{'TestResult.lvclass'} = case-structure#1703::in1
…
```

lvnet is LVKit's text form of a VI. Every input says what feeds it, so you can follow a wire by reading. This excerpt is shown without its indentation. The [lvnet guide](../reference/lvnet.md) explains how to read it.

## JSON: for programs

```bash
lvkit describe --format json source/Classes/TestCase/run.vi
```

The top-level fields are `vi`, `connector_pane`, `inputs`, `outputs`, `components`, `body`, `properties`, `health`, `class_context` and `front_panel_labels`.

## More detail, and control files

Add `-v` for more: all VI Properties and terminal positions in text, every setting and named type in lvnet.

A `.ctl` works too:

```bash
lvkit describe "source/Classes/TestCase/private/method--Enum.ctl"
```

```text
# method--Enum.ctl

  Type: enum{setUp, testMethod, tearDown}
  Default = setUp

## Values
  0: setUp
  1: testMethod
  2: tearDown
```

## Good to know

- **A missing subVI is not an error.** It is listed under Dependencies without a signature. See [Where LVKit looks for subVIs](../fundamentals/where-lvkit-looks-for-subvis.md).
- **A class or library is not a VI.** `describe` rejects a `.lvclass`; [explore it](explore-a-class-or-library.md) instead.

## Next

- [Make documentation](make-documentation.md) for a whole class
- All options: [describe](../reference/describe.md)
