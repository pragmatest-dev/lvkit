# lvnet

lvnet is the text form of a VI's graph: every terminal, node, wire, structure, constant and type on the front panel and block diagram, one item per line. A line says what an item is; a `=` says where its value comes from. Read the text and you can follow what feeds what, with no LabVIEW and no diagram. [Walk-through](#walk-through-checkforlabview_idevi) at the end reads this VI line by line.

```bash
lvkit describe "samples/JKI-VI-Tester/source/Utilities/CheckForLabVIEW_IDE.vi" --format lvnet
```

```text
vi 'VITesterUtilities.lvlib:CheckForLabVIEW_IDE.vi':
  types:
    type 'Enum 1' : Enum{U32, 'invalid app kind', 'Development System', 'Run Time System', 'Student Edition', 'Embedded LabVIEW', 'Evaluation', 'Custom'}
  uses:
    subvi 'X in Y (Variant)__jki_lib_array -- VI Tester.vi' with (path="../JKI Reuse/X in Y (Variant)__jki_lib_array -- VI Tester.vi")
    subvi 'X in Y__jki_lib_array -- VI Tester.vi' with (path="../JKI Reuse/X in Y__jki_lib_array -- VI Tester.vi")
  front-panel:
    out 'LabVIEW IDE'@0 : Boolean
  block-diagram:
    property-node#68:
      in 'reference' : VIServerRefnum{Application} unwired
      out 'reference out' : VIServerRefnum{Application}
      in 'error in (no error)' : Error unwired
      out 'error out' : Error
      out 'App.Kind' : 'Enum 1'
    subvi 'X in Y__jki_lib_array -- VI Tester.vi'#318 : 'X in Y (Variant)__jki_lib_array -- VI Tester.vi' with (polymorphic='X in Y__jki_lib_array -- VI Tester.vi'):
      in 'array' : Array{Variant} = [1 'Development System', 3 'Student Edition', 5 'Evaluation']
      in 'element' : Variant = property-node#68::'App.Kind'
      out 'element in array?' : Boolean
    front-panel::'LabVIEW IDE' = 'X in Y__jki_lib_array -- VI Tester.vi'#318::'element in array?'
```

## Getting lvnet

```bash
lvkit describe "samples/JKI-VI-Tester/source/Utilities/CheckForLabVIEW_IDE.vi" --format lvnet      # terse
lvkit describe "samples/JKI-VI-Tester/source/Utilities/CheckForLabVIEW_IDE.vi" --format lvnet -v   # verbose
lvkit describe "<file>.ctl" --format lvnet                                                      # a control
```

MCP: `read_vi(vi_path=…, format="lvnet", verbose=False)` returns `{"lvnet": "<text>", "status": …, "problems": […]}` (the run's [problems](problems.md) list); `read_ctl(ctl_path=…, format="lvnet")` does the same for a `.ctl`. Both take the [SubVI resolution](subvi-resolution.md) arguments (`vilib`, `userlib`, `instrlib`, `search_path`, `no_auto_vilib`); see [mcp](mcp.md). `-v` / `verbose=True` selects verbose lvnet ([Terse and verbose](#terse-and-verbose)).

Below, a line such as ``From `samples/…/x.vi` `` names the VI whose `lvkit describe … --format lvnet` output the block is taken from (`-v` where marked); `…` marks lines left out of an excerpt.

A node is named `<kind>#<uid>` or `'<name>'#<uid>`, where the uid is the node's block-diagram uid: `property-node#68`, `'Add'#63`. A type name like `'Enum 1'` is generated for one text and means something only inside it ([Types](#types)).

## Document skeleton

A VI's text has these sections, in this order. A section with no lines is not written.

| Section | Holds |
|---|---|
| `vi '<name>' :` | the header: the VI's qualified name (`VITesterUtilities.lvlib:CheckForLabVIEW_IDE.vi`, `TestCase.lvclass:run.vi`) |
| `description "…"` | the VI's description, first line inside the header |
| `types:` | each named or repeated type written out once ([Types](#types)) |
| `uses:` | every file the VI directly depends on |
| `front-panel:` | the connector pane's terminals, then the other controls and indicators, then free labels |
| `block-diagram:` | the body: nodes, constants, structures, wires |

Indentation (two spaces) is nesting. A line that opens a block ends with `:` (`case no-error:`, `subvi '…'#318 : '…':`); a spaced ` : ` always means "has type" (below).

### `uses:`

One line per directly used file, sorted by identity, each file once:

From `samples/JKI-VI-Tester/source/Classes/TestCase/run.vi`:

```text
  uses:
    subvi 'Clear All Errors__jki_lib_error_handling -- VI Tester.vi' with (path="../../JKI Reuse/Clear All Errors__jki_lib_error_handling -- VI Tester.vi")
    …
    class 'TestCase.lvclass' with (path="./TestCase.lvclass")
    subvi 'TestCase.lvclass:CallTestMethod.vi' with (path="./private/CallTestMethod.vi")
    type-def 'TestCase.lvclass:TestCase.ctl' with (path="./TestCase.lvclass/TestCase.ctl", status=strict-type-def)
```

The kind word is `subvi` (a `.vim` too), `type-def`, `class`, `global`, `library` or `assembly`. `path="…"` is the path as the VI stores it: relative to the VI (`./`, `../`), a pseudo path (`<vilib>/…`, `<userlib>/…`, `<instrlib>/…`), or an absolute path. `missing=True` marks a file lvkit did not find; `found="<path>"` marks one found somewhere other than where the stored path points (on the VI search path), relative to the VI's folder. From `samples/JKI-VI-Tester/source/Utilities/Find Project Test Objects.vi`:

```text
    subvi 'Clear Errors.vi' with (path="<vilib>/Utility/error.llb/Clear Errors.vi", missing=True)
    subvi 'Conditional Auto-Indexing Tunnel (Path)__ogtk.vi' with (path="<userlib>/_OpenG.lib/array/array.llb/Conditional Auto-Indexing Tunnel (Path)__ogtk.vi", missing=True)
    subvi 'Conditional Auto-Indexing Tunnel__ogtk.vi' with (path="<userlib>/_OpenG.lib/array/array.llb/Conditional Auto-Indexing Tunnel__ogtk.vi", missing=True)
```

`status=strict-type-def` marks a strict type definition. A dependency's path is never rewritten to a path on the machine that read it.

### `.ctl` files

A `.ctl` is a `control-file`, not a `vi`. It has its root `type`, then `types:` and `uses:` when it reaches named types:

```bash
lvkit describe "samples/JKI-VI-Tester/source/JKI Reuse/Menu Launch Info - Cluster__jki_lib_application_control -- VI Tester.ctl" --format lvnet
```

```text
control-file 'Menu Launch Info - Cluster__jki_lib_application_control -- VI Tester.ctl' with (status=strict-type-def):
  type : Cluster{'Application' : VIServerRefnum{Application}, 'Selected Project Items' : Array{TypeDef{'Project Item Info - Cluster__jki_lib_application_control -- VI Tester.ctl'}}}
  types:
    type 'Project Item Info - Cluster__jki_lib_application_control -- VI Tester.ctl' : Cluster{'Type' : String, 'Name' : String, 'Path' : Path}
  uses:
    type-def 'Project Item Info - Cluster__jki_lib_application_control -- VI Tester.ctl' with (path="./Project Item Info - Cluster__jki_lib_application_control -- VI Tester.ctl", status=strict-type-def)
```

`status=` is LabVIEW's Type Def. status (`control`, `type-def`, `strict-type-def`). A control whose default differs from its type's default adds `; default <value>` to the `type` line. A `.ctl`'s `types:` section is in terse and verbose alike; for this control verbose text is the same as terse.

## Terminal lines

```text
in|out <terminal> : <type> [required|optional|dynamic-dispatch|?] [with (<settings>)] [= <source> | unwired] [; <clause>]…
```

A terminal line begins with `in` or `out` and declares one terminal of the connector pane, a node or a structure. The type is on every terminal, wired or not.

From `samples/JKI-VI-Tester/source/Classes/TestCase/run.vi`:

```text
  front-panel:
    in 'TestCase in'@11 : Class{'TestCase.lvclass'} required
    in 'TestResult in (None: Create New)'@10 : Class{'TestResult.lvclass'}
    in 'RunGlobalSetup'@7 : Boolean
    in 'RunGlobalTearDown'@5 : Boolean
    in 'error in (no error)'@8 : Error
    out 'TestCase out'@3 : Class{'TestCase.lvclass'}
    out 'TestResult out'@2 : Class{'TestResult.lvclass'}
    out 'error out'@0 : Error
    …
```

- **`<terminal>`** is `'<name>'`, `@k`, or `'<name>'@k`. An unlabelled terminal is `@k` alone (`in @2 : …`).
- **`@k`** is the terminal's 0-based position on its owner. On a front-panel control it is the connector-pane position, and is written only for a control on the connector pane. A control off the connector pane has no `@k` (`samples/measurement-plugin-labview/Source/Example Measurements/Game Of Life/Game Of Life/Measurement UI.vi`):

```text
    in 'width' : U32 with (caption="Board width")
    in 'height' : U32 with (caption="Board height")
    in 'update interval' : U32 with (caption="Update interval (msec)")
    out 'generation' : U32 with (caption="Generation")
    out 'game of life' : 'Cluster 1'
```

- **Requirement word.** `required` and `optional` are the connector-pane assignment; a recommended terminal, LabVIEW's default, has no word. `dynamic-dispatch` marks a Dynamic Dispatch terminal of a class method; it is required on an input and recommended on an output. `?` means the VI does not record one. A node's terminals carry no requirement word.
- **Order.** A node's terminals are in the node's own terminal order across both directions, so an `out` can come before an `in`.
- **`with (<settings>)`** holds terminal facts: `caption="…"`, `class=…`, `mechanical-action=…`, `disabled=…`, `mode=indexing`, `hidden=True`. Terse writes a subset; verbose writes every stored setting ([Terse and verbose](#terse-and-verbose)).
- **`; default <value>`** on a control: its saved default, written when it differs from the type's default.

## The binding `=`

`<terminal> = <source>` means "this terminal is connected to that source". It reads "takes the value of". The terminal is on the left, the source on the right.

```text
in 'element' : Variant = property-node#68::'App.Kind'
```

`in 'element'` of the subVI takes the value of the output `'App.Kind'` of `property-node#68`. A source is also an inline constant:

```text
in 'array' : Array{Variant} = [1 'Development System', 3 'Student Edition', 5 'Evaluation']
in 'y' : DBL = 2.0
in @1 : String = "toolbar-open"
```

`unwired` means "not connected", and nothing else. What LabVIEW then uses is stated after it (`samples/JKI-VI-Tester/source/Classes/TestSuite/countTestCases.vi`):

```text
          function 'Delete From Array'#373:
            out 'deleted portion' : Class{'TestSuite.lvclass'}
            in 'array' : Array{Class{'TestSuite.lvclass'}} = while-loop#761::shift0
            in 'length' : I32 unwired ; default 1
            out 'array w/ subset deleted' : Array{Class{'TestSuite.lvclass'}}
            in 'index' : I32 unwired ; default-behavior "last element"
```

Reading `unwired`:

- Bare `unwired`: the type's default is used, or the terminal has no value without a wire (a For Loop's `N`, a structure input tunnel, a shift register's initializer). A shift register initializer that is `unwired` is not initialized: it keeps the value from the VI's last run.
- `unwired ; default <value>`: the value LabVIEW uses, from the function's documentation or the subVI's saved default (`in timeout : I32 unwired ; default -1`).
- `unwired ; default ?`: lvkit does not know the value.
- `unwired ; default-behavior "<text>"`: documented behavior, not a value (`in 'index' : I32 unwired ; default-behavior "last element"`).

A hidden terminal (verbose only) has a line, a `(hidden=True)` setting, and neither `=` nor `unwired`.

## Nets

A wire is written as the `= <source>` on its destination terminal, and the source names the producing terminal:

| Source form | What it is |
|---|---|
| `'Add'#63::'x+y'` | a node's output: `<node>::<terminal>` |
| `front-panel::'error in (no error)'` | this VI's control, as a source |
| `constant#118::value` | a constant that has its own line |
| `vi-server-reference#3554::value` | a reference constant, one output |
| `case-structure#139::in0` | inside a case: the inner side of input tunnel 0 |
| `case-structure#139::selector` | inside a case: the selector's value |
| `case-structure#139::out0` | outside the structure: output tunnel 0 |
| `for-loop#78::shift0`, `::shift0-out` | a shift register: its value inside the loop, and after the loop |
| `'Compound Arithmetic'#1504::@0` | an unnamed terminal, by position (`samples/JKI-VI-Tester/source/Classes/TestCase/run.vi`) |
| `'<node>'#<uid>::'<name>'@k` | a named terminal whose name does not single it out on its node adds `@k` |

`::` reads "'s": `case-structure#139::in0` is "case-structure 139's in0". A structure terminal is always written with the structure's name, also inside that structure.

A wire whose destination is not a terminal declared on its own line gets a line that starts with the destination:

```text
front-panel::'LabVIEW IDE' = 'X in Y__jki_lib_array -- VI Tester.vi'#318::'element in array?'
for-loop#78::shift0-next = for-loop#78::shift0
case-structure#1663::out1 unwired
```

These cover an indicator, an output tunnel written inside a case, frame or loop body, a loop's `condition`, a shift register's `-next` (and a stacked shift register's `-init-back<j>`), an Event Structure's `dynamic-next`, and a Feedback Node's `init` and `next`. Everything else is wired on its own terminal line. (`case-structure#1663::out1 unwired` is from `samples/measurement-plugin-labview/Source/Example Measurements/Game Of Life/Game Of Life/Measurement UI.vi`.)

## Nodes

```text
<kind> '<name>'#<uid> [: '<identity>'] [with (<settings>)]:
  <terminal lines>
```

A node shows its own typed terminals, wired by `=`. Two calls of one subVI each show their own wiring. The name slot says what the node runs; the uid makes the name unique.

| Kind | Line | Notes |
|---|---|---|
| `subvi` | `subvi 'openMethodViReference.vi'#1994 : 'TestCase.lvclass:openMethodViReference.vi':` | after ` : `, the qualified identity of the VI it runs; for a polymorphic call, the instance it selected, with `polymorphic='<polymorphic VI>'` |
| `function` | `function 'Add'#63:` | a primitive; its name is NI's function name. `function ?#u` is a primitive lvkit cannot name |
| `property-node` | `property-node#68:` | the reference terminal, the error terminals, then one row per property |
| `invoke-node` | `invoke-node 'Ctrl Val.Set'#584:` (`samples/JKI-VI-Tester/source/User Interfaces/EXE Test.vi`) | the method name is the node's name |
| `call-library` | `call-library 'SetCursorPos'#223 with (convention=stdcall, library="user32.dll", thread=ui):` | a Call Library Function Node |
| `constant` | `constant#118 : DBL with (label="Low") = -0.5` | a constant with its own line (a shown label or several wires); otherwise inline on the terminal it feeds |
| `vi-server-reference` | `vi-server-reference#3554 : 'VIServerRefnum 1' with (object=front-panel::'game of life', label="game of life")` | a reference constant |
| `terminal` | `terminal#489 with (object=front-panel::'width')` | a control's terminal placed inside a structure |
| `event-data-node` | `event-data-node#68:` | the event data of the running event case |
| `free-label` | `free-label#1368 with (text="…")` | text on the diagram; executes nothing |

The remaining kinds from the same grammar, none shown by output on this page: `express-vi`, `local-variable`, `global-variable`, `shared-variable`, `feedback-node`, `formula-node`, `expression-node`, `event-filter-node`, `border-node` (the halves of an In Place Element Structure).

A function with options shows each option that differs from a newly placed node as a setting (`regular-expression=True`).

Property Node rows are named by the property, with a stored name per cluster level joined by `.`:

From `samples/measurement-plugin-labview/Source/Example Measurements/Game Of Life/Game Of Life/Measurement UI.vi`:

```text
          property-node#1355:
            in 'reference' : 'VIServerRefnum 1' = vi-server-reference#3554::value
            out 'reference out' : 'VIServerRefnum 1'
            in 'error in (no error)' : Error = case-structure#1663::in0
            out 'error out' : Error
            in 'XScale'.'Minimum' : DBL = constant#1409::value
            in 'XScale'.'Maximum' : DBL = front-panel::'width'
            in 'YScale'.'Minimum' : DBL = constant#1409::value
            in 'YScale'.'Maximum' : DBL = front-panel::'height'
```

The reference input is fed by `vi-server-reference#3554::value`, a reference constant to an XY Graph control.

## Structures

```text
<structure kind>#<uid> [with (<settings>)]:
  <its terminal lines>
  <subdiagram lines, or the body>
```

A structure declares its own terminals on its own lines, with sources for its inputs; each subdiagram wires what it drives onto the structure's output terminals, inside the subdiagram. The kinds are `case-structure`, `event-structure`, `while-loop`, `for-loop`, `flat-sequence`, `stacked-sequence`, `diagram-disable`, `conditional-disable`, `type-specialization` and `in-place-element`.

### Tunnels

`tunnel in<k>` and `tunnel out<k>` count from 0 in the structure's terminal order, separately for inputs and outputs. An input tunnel's type is its outside type and its source is the outside wire. Inside, it is read as `<structure>::in<k>`; an output tunnel is written inside as `<structure>::out<k> = …` and read outside as `<structure>::out<k>`. On a loop, `with (mode=indexing)` marks an auto-indexing tunnel, one element per iteration; `mode=concatenating` marks an output tunnel that joins the arrays of every iteration; `conditional=True` marks an output tunnel with a conditional terminal (it keeps only the iterations whose condition is True). A loop output tunnel with neither passes the last value. Terse declares every tunnel.

### Case structures

From `samples/JKI-VI-Tester/source/Classes/TestCase/run.vi`:

```text
    case-structure#139:
      in selector : Error = front-panel::'error in (no error)'
      tunnel in0 : Class{'TestCase.lvclass'} = front-panel::'TestCase in'
      tunnel in1 : Class{'TestResult.lvclass'} = front-panel::'TestResult in (None: Create New)'
      tunnel in2 : Boolean = front-panel::'RunGlobalSetup'
      tunnel in3 : Boolean = front-panel::'RunGlobalTearDown'
      tunnel out0 : Error
      tunnel out1 : Class{'TestCase.lvclass'}
      tunnel out2 : Class{'TestResult.lvclass'}
      case no-error:
        …
          case "TestCase.lvclass":
            case-structure#1906::out0 = case-structure#1906::in1
            case-structure#1906::out1 = case-structure#1906::in0
          case default:
            subvi 'openMethodViReference.vi'#1994 : 'TestCase.lvclass:openMethodViReference.vi':
              out 'error out' : Error
              out 'TestCase out' : Class{'TestCase.lvclass'}
              in 'error in (no error)' : Error = case-structure#1906::in0
              in 'TestCase in' : Class{'TestCase.lvclass'} = case-structure#1906::in1
            case-structure#1906::out0 = 'openMethodViReference.vi'#1994::'TestCase out'
            case-structure#1906::out1 = 'openMethodViReference.vi'#1994::'error out'
```

The first block is the top of `case-structure#139`: its selector, input tunnels `in0`–`in3`, output tunnels `out0`–`out2`, and its `no-error` case. The second is a nested case on a String selector. `case no-error:` and `case error:` are the two cases of an Error selector. A case line is `case <selector values>:`: `True`, `False`, `"text"`, a number, a range (`1..`), an enum or ring item with its number (`0 'Parser Error'`), and `default` last on the default case. Frames are in stored order. An output tunnel a case does not wire is written `<structure>::out<k> unwired`, which passes the type's default.

### Loops

From `samples/JKI-VI-Tester/source/Utilities/Find Project Test Objects.vi`:

```text
    for-loop#78:
      in N : I32 unwired
      out i : I32
      tunnel in0 : Array{Path} with (mode=indexing) = 'Get All Project Class Paths.vi'#502::'Project Classes'
      tunnel out0 : Array{Path} with (mode=indexing)
      tunnel out1 : Array{Boolean} with (mode=indexing)
      shift-register shift0 : Error = 'Get All Project Class Paths.vi'#502::'error out'
      free-label#98 with (text="Is Test?")
      subvi 'Check if Path Is Test Class.vi'#271 : 'VITesterUtilities.lvlib:Check if Path Is Test Class.vi':
        out 'error out' : Error
        out 'TestType' : String
        out 'IsTestObject' : Boolean
        in 'error in' : Error = for-loop#78::shift0
        in 'Test Class Path' : Path = for-loop#78::in0
      subvi 'Clear Errors.vi'#220:
        out 'error out' : Error
        in 'error in (no error)' : Error = 'Check if Path Is Test Class.vi'#271::'error out'
      for-loop#78::shift0-next = for-loop#78::shift0
      for-loop#78::out0 = for-loop#78::in0
      for-loop#78::out1 = 'Check if Path Is Test Class.vi'#271::'IsTestObject'
```

- A loop declares its own terminals: `in N` (For Loop), `in condition` (While Loop, and a For Loop that shows a conditional terminal), `out i` (iteration). `stop=` says how the condition reads: `stop=if-true` is LabVIEW's Stop if True, `stop=if-false` its Continue if True. `in condition : Boolean` has no `=`; the body wires it with `while-loop#761::condition = …`.
- A shift register is `shift-register shift<k> : <type> = <initializer>`. Inside the loop, `<loop>::shift<k>` is its value, `<loop>::shift<k>-next = …` sets the next iteration's value, and `<loop>::shift<k>-out` is the value after the loop. `unwired` initializer: not initialized.
- `parallel=True` on a For Loop adds `in P`.

A While Loop's shift register, condition and output tunnels are wired the same way inside its body (`while-loop#761::condition = 'Empty Array?'#676::'empty?'`, `while-loop#761::shift0-next = for-loop#399::shift1-out`, from `samples/JKI-VI-Tester/source/Classes/TestSuite/countTestCases.vi`).

### Sequences

A flat or stacked sequence declares its tunnels, then `frame <i>:` per frame. A Stacked Sequence also declares each sequence local, `sequence-local local<k> : <type> with (frame=<i>)` (the frame that writes it), read inside a frame as `<structure>::local<k>`. A Flat Sequence tunnel sits on one frame, written `frame=<i>` (counted from 0). A value passed from one frame to a later one leaves through an output tunnel and comes back in through an input tunnel fed from it (`tunnel in2 : Boolean with (frame=1) = flat-sequence#443::out0`: frame 0's `out0` feeds frame 1):

From `samples/JKI-State-Machine/tests/Test Utilities/Simulate Mouse Click at Position .vi`:

```text
        flat-sequence#443:
          tunnel in0 : Boolean with (frame=0) = case-structure#522::in0
          tunnel in1 : 'Cluster 1' with (frame=0) = case-structure#522::in1
          tunnel in2 : Boolean with (frame=1) = flat-sequence#443::out0
          tunnel in3 : Boolean with (frame=2) = flat-sequence#443::out1
          tunnel in4 : U32 with (frame=2) = case-structure#522::in2
          tunnel in5 : Boolean with (frame=3) = flat-sequence#443::out2
          tunnel out0 : Boolean with (frame=0)
          tunnel out1 : Boolean with (frame=1)
          tunnel out2 : Boolean with (frame=2)
          frame 0:
            …
```

### Event structures

From `samples/ni-labview-icon-editor/resource/plugins/NIIconEditor/Miscellaneous/Icon Editor/Keep IE in Memory.vi`:

```text
vi 'Keep IE in Memory.vi':
  types:
    type 'eventsource.ctl' : U32
    type 'lveventtype.ctl' : Enum{U32, 'Null', 'Timeout', …}
  uses:
    subvi 'lv_icon.lvlib:lv_icon.vi' with (path="../../../lv_icon.vi")
  block-diagram:
    free-label#36 with (text="This VI will stay in memory (and keep the Icon Editor in memory) until the NI.LV.IconEditor context leaves memory. And this will only happen on LabVIEW exit.")
    vi-server-reference#91 : VIServerRefnum{VI} with (object='lv_icon.vi')
    event-structure#30:
      in timeout : I32 unwired ; default -1
      in dynamic : EventRegistrationRefnum{} unwired
      case this-application 'Application Instance Close' with (lock-front-panel=False):
        event-data-node#68:
          out 'Type' : TypeDef{'lveventtype.ctl'}
          out 'Time' : U32
          out 'AppRef' : VIServerRefnum{Application}
```

(The long `lveventtype.ctl` line is shortened.) An event case is `case <event source> '<event name>' [with (…)]:`. The source is `front-panel::'<label>'` for a control (with `#<uid>` when the label is shared), `pane#<uid>` for a front-panel pane, `this-application`, `this-vi`, a registered event `<structure>::dynamic.'<row>'`, or `?(event-source=<n>)` for a stored source lvkit has no word for. `in timeout` is the Event Structure's timeout terminal; unwired, LabVIEW uses -1. `in dynamic` takes the event registration. An Event Data Node lists the running event's data, one `out` terminal per field.

### Disable structures

A Diagram Disable has `subdiagram disabled:` and `subdiagram enabled:`; the enabled one runs. A Conditional Disable has `subdiagram "<condition>":` and `subdiagram default:`; the running one carries `with (active=True)`:

From `samples/JKI-VI-Tester/source/Tests/Static TestSuite/setUp.vi`:

```text
    diagram-disable#154:
      tunnel in0 : Error = front-panel::'Error in (no error)'
      tunnel out0 : Error
      subdiagram disabled:
        subvi 'Error Cluster From Error Code.vi'#330:
          out 'error out' : Error
          in 'is warning? (False)' : Boolean unwired
          in 'show call chain? (False)' : Boolean unwired
          in 'error in (no error)' : Error = diagram-disable#154::in0
          in 'error message ("")' : String = "TestSuite setUp test error."
          in 'error code (0)' : I32 = 42
        diagram-disable#154::out0 = 'Error Cluster From Error Code.vi'#330::'error out'
      subdiagram enabled:
        diagram-disable#154::out0 unwired
    front-panel::'Reference out' = front-panel::'Reference in'
    front-panel::'Error out' = diagram-disable#154::out0
```

From `samples/JKI-VI-Tester/source/LabVIEW Project Plugin/VITester Toolbar Icon Paths.vi`:

```text
    conditional-disable#390:
      tunnel out0 : String
      subdiagram default:
        conditional-disable#390::out0 = "-win"
      subdiagram "TARGET_TYPE==Mac":
        conditional-disable#390::out0 = "-mac"
      subdiagram "TARGET_TYPE==Windows" with (active=True):
        conditional-disable#390::out0 = "-win"
```

`type-specialization` (a malleable VI's Type Specialization Structure) and `in-place-element` follow the same structure form; no output on this page shows them.

## Types

Every terminal and constant has a type word, written with its parts in braces. Numbers: `I8`…`U64`, `SGL`, `DBL`, `EXT`, `CSG`, `CDB`, `CXT`; a number with units is `DBL{unit="m"}`. Others: `Boolean`, `String`, `Path`, `Variant`, `Picture`, `Void`, `Error`, `TimeStamp`.

| Type | Form |
|---|---|
| array | `Array{Path}`, `Array{Variant}`; a 2-D array adds `dimensions=2` |
| cluster | `Cluster{'x_data' : Array{DBL}, 'y_data' : Array{DBL}}` |
| enum / ring | `Enum{U32, 'invalid app kind', 'Development System', …}` |
| typedef | `TypeDef{'lveventtype.ctl'}` |
| class | `Class{'TestCase.lvclass'}` (a class value, not a reference) |
| reference | `VIServerRefnum{Application}`, `VIServerRefnum{VI}`, `QueueRefnum{String}`, `EventRegistrationRefnum{}` |
| unknown | `?`, as in `VIServerRefnum{?}` |

Inside braces, a cluster field or a type's named part is `'<name>' : <type>` or `<keyword>=<value>`; `Map{key : String, value : I32}` is a map. `Error` is an error cluster with `status`, `code`, `source`. A VI Server reference is `VIServerRefnum{<class>}` with NI's class name; a strict one adds `value : <type>` (a control reference) or `connector-pane : <type>` (a VI reference).

Values follow `=`: numbers as stored, `True`, `False`, `"text"`, `Path("../vitester")`, an array `[…]`, `[]`, an enum or ring item `1 'Development System'`, `Cluster('<field>'=<value>, …)`, `Error()` (no error), and `Class{'TestResult.lvclass'}()` (a class object with every field at its default). A field at its type's default is left out. A value that could not be read is `?(reason="…")`.

### `types:`

```text
  types:
    type 'eventsource.ctl' : U32
    type 'lveventtype.ctl' : Enum{U32, 'Null', 'Timeout', …}
    type 'Cluster 1' : Cluster{'x_data' : Array{DBL}, 'y_data' : Array{DBL}}
    type 'VIServerRefnum 1' : VIServerRefnum{XYGraph, value : 'Cluster 1'}
```

(One long line shortened.) A `types:` entry is `type '<name>' : <definition>`:

- A typedef or class-owned `.ctl` is named by its identity: `type 'eventsource.ctl' : U32`. Its use is `TypeDef{'eventsource.ctl'}`.
- An unnamed type that the verbose text writes twice or more (a cluster, enum, ring, `VIServerRefnum` with parts, map) is defined once as `type '<TypeWord> <n>' : …` and written `'<TypeWord> <n>'` at every use (`'Cluster 1'`, `'Enum 1'`), counted from 1 in order of first use. Terse uses the same names, so a terse text can show a name used once (`'Enum 1'` above is also in verbose's `constant-type=`) or skip a number. Such a name is not a LabVIEW type and is valid only inside its own text.
- A bare quoted name in a type position is a `types:` entry. A `uses:` VI after the ` : ` of a call is the VI it runs.

Terse lists the named types its lines use; verbose lists every named type the VI reaches.

## Terse and verbose

One syntax at two levels of information. Verbose adds lines and settings and never spells a line differently.

From `samples/JKI-VI-Tester/source/Utilities/CheckForLabVIEW_IDE.vi` (`-v`):

```text
vi 'VITesterUtilities.lvlib:CheckForLabVIEW_IDE.vi' with (language=0, text-encoding="cp1252"):
  types:
    type 'Enum 1' : Enum{U32, 'invalid app kind', 'Development System', 'Run Time System', 'Student Edition', 'Embedded LabVIEW', 'Evaluation', 'Custom'}
  uses:
    subvi 'X in Y (Variant)__jki_lib_array -- VI Tester.vi' with (path="../JKI Reuse/X in Y (Variant)__jki_lib_array -- VI Tester.vi", pattern=4825)
      in 'array'@1 : Array{Variant} required
      in 'element'@2 : Variant required
      out 'element in array?'@6 : Boolean
    subvi 'X in Y__jki_lib_array -- VI Tester.vi' with (path="../JKI Reuse/X in Y__jki_lib_array -- VI Tester.vi")
  front-panel:
    pattern 4800
    out 'LabVIEW IDE'#123@0 : Boolean with (class=Boolean, terminal=#125)
  block-diagram:
    property-node#68 with (stored-class='App', object-method-id="0005"):
      in 'reference'@0 : VIServerRefnum{Application} unwired
      out 'reference out'@1 : VIServerRefnum{Application}
      in 'error in (no error)'@2 : Error unwired
      out 'error out'@3 : Error
      out 'App.Kind'@4 : 'Enum 1' with (property-code=[3])
    subvi 'X in Y__jki_lib_array -- VI Tester.vi'#318 : 'X in Y (Variant)__jki_lib_array -- VI Tester.vi' with (polymorphic='X in Y__jki_lib_array -- VI Tester.vi', label="X in Y__jki_lib_array -- VI Tester.vi", label-visible=False):
      in 'array'@1 : Array{Variant} with (constant=#262, constant-type=Array{'Enum 1'}) = [1 'Development System', 3 'Student Edition', 5 'Evaluation']
      in 'element'@2 : Variant = property-node#68::'App.Kind'
      out 'element in array?'@6 : Boolean
    front-panel::'LabVIEW IDE' = 'X in Y__jki_lib_array -- VI Tester.vi'#318::'element in array?'
```

Compared with the terse text at the top, verbose adds:

- `with (language=0, text-encoding="cp1252")` on the header: how strings were decoded.
- Under each `subvi` entry in `uses:`, the callee's connector-pane terminals (`in 'array'@1 : Array{Variant} required`) and `pattern=<id>`, the connector-pane pattern the VI recorded for its calls.
- `pattern <n>` under `front-panel:`, and `#<uid>`, `class=`, `terminal=#<uid>` on front-panel terminals.
- `@k` on every node terminal, `label-visible=…`, `primitive-id=` on functions, `property-code=`, `object-method-id=` and `stored-class=` on property and invoke nodes, `constant=#<uid>` and `constant-type=` on an inline constant.
- Hidden terminals' lines, descriptions of controls and wires, and the full `types:`.

`primitive-id` is the primitive's `primResID`:

From `samples/JKI-VI-Tester/source/JKI Reuse/Random String__jki_lib_data_manipulation -- VI Tester.vi` (`-v`):

```text
      free-label#62 with (text="Create Random Byte")
      function 'Subtract'#74 with (primitive-id=1051):
        out 'x-y'@0 : DBL
        in 'y'@1 : DBL = constant#118::value
        in 'x'@2 : DBL = constant#130::value
      function 'Random Number (0-1)'#96 with (primitive-id=1070):
        out 'number: 0 to 1'@0 : DBL
```

The event structure of `Keep IE in Memory.vi` in verbose text adds `'regFlags'=0x80000000` (a stored event field with an undecoded bit), the Event Data Node's `object=`/`rows=` terminal positions, and the hidden event-data cluster terminal `in @0 : Cluster{…} with (hidden=True)`.

Terse is the complete dataflow program: it drops nothing that changes what the VI does.

## Walk-through: CheckForLabVIEW_IDE.vi

The terse text at the top of this page, in order:

1. `vi 'VITesterUtilities.lvlib:CheckForLabVIEW_IDE.vi':` The VI is `CheckForLabVIEW_IDE.vi`, a member of the library `VITesterUtilities.lvlib`.
2. `types:` defines `'Enum 1'`, a U32 enum of LabVIEW application kinds (`'Development System'`, `'Run Time System'`, …).
3. `uses:` lists two subVIs, `X in Y (Variant)…` and `X in Y…`, each with the path it is stored under, `../JKI Reuse/…`. The second is a polymorphic VI; the first is the instance this VI uses.
4. `front-panel:` has one terminal: `out 'LabVIEW IDE'@0 : Boolean`, an indicator on connector pane position 0. There are no inputs.
5. `property-node#68:` is a Property Node on an application reference. Its `reference` input is `unwired` and its reference type is `VIServerRefnum{Application}`, so it reads a property of the application. It outputs `'App.Kind'`, typed `'Enum 1'`: the kind of the running LabVIEW.
6. `subvi 'X in Y__jki_lib_array -- VI Tester.vi'#318 : 'X in Y (Variant)…'` calls the polymorphic VI, selecting its `Variant` instance, with `polymorphic='X in Y__…'`.
   - `in 'array'` is a constant array: the application kinds `1 'Development System'`, `3 'Student Edition'`, `5 'Evaluation'`.
   - `in 'element' = property-node#68::'App.Kind'`: the kind that was read.
   - `out 'element in array?'` is a Boolean: whether the kind is in that array.
7. `front-panel::'LabVIEW IDE' = 'X in Y…'#318::'element in array?'` sets the indicator to that Boolean.

The VI returns True when the running LabVIEW is a Development System, Student Edition or Evaluation: the LabVIEW IDE rather than a run-time engine.

See also [describe](describe.md), [mcp](mcp.md), [subvi-resolution](subvi-resolution.md).
