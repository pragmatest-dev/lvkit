"""The text the views print for each construct of ``test_errors_as_values.py``.

Captured from the views as they are; they already show errors faithfully and do
not change in the errors-as-values work."""

from __future__ import annotations

# ruff: noqa: E501

EXPECTED: dict[str, dict[str, str]] = {
    "bundle_error": {
        "lvnet": r"""vi 'Err.vi' with (text-encoding="cp1252"):
  front-panel:
    pattern 4800
    in 'status'#100@0 : Boolean required with (class=Digital, mechanical-action=?, terminal=#101)
    in 'code'#103@1 : I32 required with (class=Digital, terminal=#104)
    in 'source'#106@2 : String required with (class=Digital, terminal=#107)
    out 'error out'#109@3 : Error with (class=Digital, terminal=#110)
  block-diagram:
    function 'Bundle By Name'#112 with (object=[@0, @1], rows=[@2..@4]):
      out 'output cluster'@0 : Error
      in 'input cluster'@1 : Error with (constant=#122) = Error()
      in 'status'@2 : Boolean = front-panel::'status'
      in 'code'@3 : I32 = front-panel::'code'
      in 'source'@4 : String = front-panel::'source'
    front-panel::'error out' = 'Bundle By Name'#112::'output cluster'""",
        "terse": r"""vi 'Err.vi':
  front-panel:
    in 'status'@0 : Boolean required with (mechanical-action=?)
    in 'code'@1 : I32 required
    in 'source'@2 : String required
    out 'error out'@3 : Error
  block-diagram:
    function 'Bundle By Name'#112:
      out 'output cluster' : Error
      in 'input cluster' : Error = Error()
      in 'status' : Boolean = front-panel::'status'
      in 'code' : I32 = front-panel::'code'
      in 'source' : String = front-panel::'source'
    front-panel::'error out' = 'Bundle By Name'#112::'output cluster'""",
        "describe": r"""# Err.vi

  err(status: TF, code: I32, source: String) -> error out: Error

## Properties
  lock_state: unlocked

## Inputs
  status: TF (required)
  code: I32 (required)
  source: String (required)

## Outputs
  error out: Error

## Constants
  (unnamed): Error = {'status': False, 'code': 0, 'source': ''}

## Operations
Bundle By Name""",
        "json": '[{"inputs":[{"index":1,"name":"input cluster","net":{"constant":"122","description":"","type":"Error","value":{"source":""}},"type":"Error"},{"index":2,"name":"status","net":{"control":"status","description":"","terminal_uid":"101"},"type":"Boolean"},{"index":3,"name":"code","net":{"control":"code","description":"","terminal_uid":"104"},"type":"I32"},{"index":4,"name":"source","net":{"control":"source","description":"","terminal_uid":"107"},"type":"String"}],"kind":"function","name":"Bundle By Name","object_terminals":[0,1],"outputs":[{"net":{"description":"","node":"112","terminal":"output cluster"},"read":true,"type":"Error"}],"qualified_name":"Bundle By Name","row_terminals":[2,3,4],"uid":"112"}]',
    },
    "catalog_node_runs_despite_error": {
        "lvnet": r"""vi 'Err.vi' with (text-encoding="cp1252"):
  front-panel:
    pattern 4800
    in 'file'#100@0 : ByteStreamFileRefnum required with (class=Digital, terminal=#101)
    in 'error in'#103@1 : Error with (class=Digital, terminal=#104)
    out 'path'#106@2 : Path with (class=Digital, terminal=#107)
    out 'error out'#109@3 : Error with (class=Digital, terminal=#110)
  block-diagram:
    function 'Close File'#120 with (primitive-id=8052):
      out 'error out'@0 : Error
      out 'path'@3 : Path
      in 'error in'@4 : Error = front-panel::'error in'
      in 'refnum'@7 : ByteStreamFileRefnum = front-panel::'file'
    front-panel::'path' = 'Close File'#120::'path'
    front-panel::'error out' = 'Close File'#120::'error out'""",
        "terse": r"""vi 'Err.vi':
  front-panel:
    in 'file'@0 : ByteStreamFileRefnum required
    in 'error in'@1 : Error
    out 'path'@2 : Path
    out 'error out'@3 : Error
  block-diagram:
    function 'Close File'#120:
      out 'error out' : Error
      out 'path' : Path
      in 'error in' : Error = front-panel::'error in'
      in 'refnum' : ByteStreamFileRefnum = front-panel::'file'
    front-panel::'path' = 'Close File'#120::'path'
    front-panel::'error out' = 'Close File'#120::'error out'""",
        "describe": r"""# Err.vi

  err(file: Byte Stream File refnum, error in: Error) -> path: Path, error out: Error

## Properties
  lock_state: unlocked

## Inputs
  file: Byte Stream File refnum (required)
  error in: Error

## Outputs
  path: Path
  error out: Error

## Operations
Close File [prim 8052]""",
        "json": '[{"inputs":[{"index":4,"name":"error in","net":{"control":"error in","description":"","terminal_uid":"104"},"type":"Error"},{"index":7,"name":"refnum","net":{"control":"file","description":"","terminal_uid":"101"},"type":"ByteStreamFileRefnum"}],"kind":"function","name":"Close File","outputs":[{"net":{"description":"","node":"120","terminal":"error out"},"read":true,"type":"Error"},{"net":{"description":"","index":3,"node":"120","terminal":"path"},"read":true,"type":"Path"}],"primitive_id":8052,"qualified_name":"Close File","uid":"120"}]',
    },
    "catalog_node_skips": {
        "lvnet": r"""vi 'Err.vi' with (text-encoding="cp1252"):
  front-panel:
    pattern 4800
    in 'file'#100@0 : ByteStreamFileRefnum required with (class=Digital, terminal=#101)
    in 'error in'#103@1 : Error with (class=Digital, terminal=#104)
    out 'size'#106@2 : I64 with (class=Digital, terminal=#107)
    out 'error out'#109@3 : Error with (class=Digital, terminal=#110)
  block-diagram:
    function 'Get File Size'#122 with (primitive-id=8063):
      out 'error out'@0 : Error
      out 'size (in bytes)'@2 : I64
      out 'refnum out'@3 : ByteStreamFileRefnum
      in 'error in'@4 : Error = front-panel::'error in'
      in 'file'@7 : ByteStreamFileRefnum = front-panel::'file'
    front-panel::'size' = 'Get File Size'#122::'size (in bytes)'
    front-panel::'error out' = 'Get File Size'#122::'error out'""",
        "terse": r"""vi 'Err.vi':
  front-panel:
    in 'file'@0 : ByteStreamFileRefnum required
    in 'error in'@1 : Error
    out 'size'@2 : I64
    out 'error out'@3 : Error
  block-diagram:
    function 'Get File Size'#122:
      out 'error out' : Error
      out 'size (in bytes)' : I64
      out 'refnum out' : ByteStreamFileRefnum
      in 'error in' : Error = front-panel::'error in'
      in 'file' : ByteStreamFileRefnum = front-panel::'file'
    front-panel::'size' = 'Get File Size'#122::'size (in bytes)'
    front-panel::'error out' = 'Get File Size'#122::'error out'""",
        "describe": r"""# Err.vi

  err(file: Byte Stream File refnum, error in: Error) -> size: I64, error out: Error

## Properties
  lock_state: unlocked

## Inputs
  file: Byte Stream File refnum (required)
  error in: Error

## Outputs
  size: I64
  error out: Error

## Operations
Get File Size [prim 8063]""",
        "json": '[{"inputs":[{"index":4,"name":"error in","net":{"control":"error in","description":"","terminal_uid":"104"},"type":"Error"},{"index":7,"name":"file","net":{"control":"file","description":"","terminal_uid":"101"},"type":"ByteStreamFileRefnum"}],"kind":"function","name":"Get File Size","outputs":[{"net":{"description":"","node":"122","terminal":"error out"},"read":true,"type":"Error"},{"net":{"description":"","index":2,"node":"122","terminal":"size (in bytes)"},"read":true,"type":"I64"},{"net":{"description":"","index":3,"node":"122","terminal":"refnum out"},"type":"ByteStreamFileRefnum"}],"primitive_id":8063,"qualified_name":"Get File Size","uid":"122"}]',
    },
    "clear_errors": {
        "lvnet": r"""vi 'Err.vi' with (text-encoding="cp1252"):
  uses:
    subvi 'Clear Errors.vi' with (path="<vilib>/Utility/error.llb/Clear Errors.vi", missing=True)
    subvi 'Step A.vi' with (path="./Step A.vi")
      in 'x'@0 : I32 required
      in 'error in'@1 : Error
      out 'r'@2 : I32
      out 'error out'@3 : Error
    subvi 'Step B.vi' with (path="./Step B.vi")
      in 'x'@0 : I32 required
      in 'error in'@1 : Error
      out 'r'@2 : I32
      out 'error out'@3 : Error
  front-panel:
    pattern 4800
    in 'x'#100@0 : I32 required with (class=Digital, terminal=#101)
    in 'error in'#103@1 : Error with (class=Digital, terminal=#104)
    out 'result'#106@2 : I32 with (class=Digital, terminal=#107)
    out 'error out'#109@3 : Error with (class=Digital, terminal=#110)
  block-diagram:
    subvi 'Step A.vi'#120:
      in 'x'@0 : I32 = front-panel::'x'
      in 'error in'@1 : Error = front-panel::'error in'
      out 'r'@2 : I32
      out 'error out'@3 : Error
    subvi 'Clear Errors.vi'#138:
      out 'error out'@0 : Error
      out 'specific error cleared?'@3 : Boolean
      in 'error in (no error)'@4 : Error = 'Step A.vi'#120::'error out'
      in 'specific error code to clear (0: all)'@7 : I32 unwired
    subvi 'Step B.vi'#129:
      in 'x'@0 : I32 = front-panel::'x'
      in 'error in'@1 : Error = 'Clear Errors.vi'#138::'error out'
      out 'r'@2 : I32
      out 'error out'@3 : Error
    front-panel::'result' = 'Step B.vi'#129::'r'
    front-panel::'error out' = 'Step B.vi'#129::'error out'""",
        "terse": r"""vi 'Err.vi':
  uses:
    subvi 'Clear Errors.vi' with (path="<vilib>/Utility/error.llb/Clear Errors.vi", missing=True)
    subvi 'Step A.vi' with (path="./Step A.vi")
    subvi 'Step B.vi' with (path="./Step B.vi")
  front-panel:
    in 'x'@0 : I32 required
    in 'error in'@1 : Error
    out 'result'@2 : I32
    out 'error out'@3 : Error
  block-diagram:
    subvi 'Step A.vi'#120:
      in 'x' : I32 = front-panel::'x'
      in 'error in' : Error = front-panel::'error in'
      out 'r' : I32
      out 'error out' : Error
    subvi 'Clear Errors.vi'#138:
      out 'error out' : Error
      out 'specific error cleared?' : Boolean
      in 'error in (no error)' : Error = 'Step A.vi'#120::'error out'
      in 'specific error code to clear (0: all)' : I32 unwired
    subvi 'Step B.vi'#129:
      in 'x' : I32 = front-panel::'x'
      in 'error in' : Error = 'Clear Errors.vi'#138::'error out'
      out 'r' : I32
      out 'error out' : Error
    front-panel::'result' = 'Step B.vi'#129::'r'
    front-panel::'error out' = 'Step B.vi'#129::'error out'""",
        "describe": r"""# Err.vi

  err(x: I32, error in: Error) -> result: I32, error out: Error

## Properties
  lock_state: unlocked

## Inputs
  x: I32 (required)
  error in: Error

## Outputs
  result: I32
  error out: Error

## Dependencies
  Clear Errors.vi: (error in (no error): Error, specific error code to clear (0: all): I32) -> (error out: Error, specific error cleared?: TF) -- Resets the error status to no error, code to 0, and source to an empty string. Use this VI when y...
  Step A.vi: (x: I32, error in: Error) -> (r: I32, error out: Error)
  Step B.vi: (x: I32, error in: Error) -> (r: I32, error out: Error)

## Operations
Step A.vi(x, error in) -> r, error out
Clear Errors.vi
Step B.vi(x, error in) -> r, error out""",
        "json": '[{"inputs":[{"name":"x","net":{"control":"x","description":"","terminal_uid":"101"},"type":"I32"},{"index":1,"name":"error in","net":{"control":"error in","description":"","terminal_uid":"104"},"type":"Error"}],"kind":"subvi","name":"Step A.vi","outputs":[{"net":{"description":"","index":2,"node":"120","terminal":"r"},"type":"I32"},{"net":{"description":"","index":3,"node":"120","terminal":"error out"},"read":true,"type":"Error"}],"qualified_name":"Step A.vi","uid":"120"},{"inputs":[{"index":4,"name":"error in (no error)","net":{"description":"","index":3,"node":"120","terminal":"error out"},"type":"Error"},{"default":{"kind":"value","type":"I32"},"index":7,"name":"specific error code to clear (0: all)","type":"I32"}],"kind":"subvi","name":"Clear Errors.vi","outputs":[{"net":{"description":"","node":"138","terminal":"error out"},"read":true,"type":"Error"},{"net":{"description":"","index":3,"node":"138","terminal":"specific error cleared?"},"type":"Boolean"}],"qualified_name":"Clear Errors.vi","uid":"138"},{"inputs":[{"name":"x","net":{"control":"x","description":"","terminal_uid":"101"},"type":"I32"},{"index":1,"name":"error in","net":{"description":"","node":"138","terminal":"error out"},"type":"Error"}],"kind":"subvi","name":"Step B.vi","outputs":[{"net":{"description":"","index":2,"node":"129","terminal":"r"},"read":true,"type":"I32"},{"net":{"description":"","index":3,"node":"129","terminal":"error out"},"read":true,"type":"Error"}],"qualified_name":"Step B.vi","uid":"129"}]',
    },
    "clear_errors_code": {
        "lvnet": r"""vi 'Err.vi' with (text-encoding="cp1252"):
  uses:
    subvi 'Clear Errors.vi' with (path="<vilib>/Utility/error.llb/Clear Errors.vi", missing=True)
    subvi 'Step A.vi' with (path="./Step A.vi")
      in 'x'@0 : I32 required
      in 'error in'@1 : Error
      out 'r'@2 : I32
      out 'error out'@3 : Error
    subvi 'Step B.vi' with (path="./Step B.vi")
      in 'x'@0 : I32 required
      in 'error in'@1 : Error
      out 'r'@2 : I32
      out 'error out'@3 : Error
  front-panel:
    pattern 4800
    in 'x'#100@0 : I32 required with (class=Digital, terminal=#101)
    in 'error in'#103@1 : Error with (class=Digital, terminal=#104)
    out 'result'#106@2 : I32 with (class=Digital, terminal=#107)
    out 'error out'#109@3 : Error with (class=Digital, terminal=#110)
  block-diagram:
    subvi 'Step A.vi'#120:
      in 'x'@0 : I32 = front-panel::'x'
      in 'error in'@1 : Error = front-panel::'error in'
      out 'r'@2 : I32
      out 'error out'@3 : Error
    subvi 'Clear Errors.vi'#138:
      out 'error out'@0 : Error
      out 'specific error cleared?'@3 : Boolean
      in 'error in (no error)'@4 : Error = 'Step A.vi'#120::'error out'
      in 'specific error code to clear (0: all)'@7 : I32 with (constant=#143) = 7
    subvi 'Step B.vi'#129:
      in 'x'@0 : I32 = front-panel::'x'
      in 'error in'@1 : Error = 'Clear Errors.vi'#138::'error out'
      out 'r'@2 : I32
      out 'error out'@3 : Error
    front-panel::'result' = 'Step B.vi'#129::'r'
    front-panel::'error out' = 'Step B.vi'#129::'error out'""",
        "terse": r"""vi 'Err.vi':
  uses:
    subvi 'Clear Errors.vi' with (path="<vilib>/Utility/error.llb/Clear Errors.vi", missing=True)
    subvi 'Step A.vi' with (path="./Step A.vi")
    subvi 'Step B.vi' with (path="./Step B.vi")
  front-panel:
    in 'x'@0 : I32 required
    in 'error in'@1 : Error
    out 'result'@2 : I32
    out 'error out'@3 : Error
  block-diagram:
    subvi 'Step A.vi'#120:
      in 'x' : I32 = front-panel::'x'
      in 'error in' : Error = front-panel::'error in'
      out 'r' : I32
      out 'error out' : Error
    subvi 'Clear Errors.vi'#138:
      out 'error out' : Error
      out 'specific error cleared?' : Boolean
      in 'error in (no error)' : Error = 'Step A.vi'#120::'error out'
      in 'specific error code to clear (0: all)' : I32 = 7
    subvi 'Step B.vi'#129:
      in 'x' : I32 = front-panel::'x'
      in 'error in' : Error = 'Clear Errors.vi'#138::'error out'
      out 'r' : I32
      out 'error out' : Error
    front-panel::'result' = 'Step B.vi'#129::'r'
    front-panel::'error out' = 'Step B.vi'#129::'error out'""",
        "describe": r"""# Err.vi

  err(x: I32, error in: Error) -> result: I32, error out: Error

## Properties
  lock_state: unlocked

## Inputs
  x: I32 (required)
  error in: Error

## Outputs
  result: I32
  error out: Error

## Constants
  (unnamed): I32 = 7

## Dependencies
  Clear Errors.vi: (error in (no error): Error, specific error code to clear (0: all): I32) -> (error out: Error, specific error cleared?: TF) -- Resets the error status to no error, code to 0, and source to an empty string. Use this VI when y...
  Step A.vi: (x: I32, error in: Error) -> (r: I32, error out: Error)
  Step B.vi: (x: I32, error in: Error) -> (r: I32, error out: Error)

## Operations
Step A.vi(x, error in) -> r, error out
Clear Errors.vi
Step B.vi(x, error in) -> r, error out""",
        "json": '[{"inputs":[{"name":"x","net":{"control":"x","description":"","terminal_uid":"101"},"type":"I32"},{"index":1,"name":"error in","net":{"control":"error in","description":"","terminal_uid":"104"},"type":"Error"}],"kind":"subvi","name":"Step A.vi","outputs":[{"net":{"description":"","index":2,"node":"120","terminal":"r"},"type":"I32"},{"net":{"description":"","index":3,"node":"120","terminal":"error out"},"read":true,"type":"Error"}],"qualified_name":"Step A.vi","uid":"120"},{"inputs":[{"index":4,"name":"error in (no error)","net":{"description":"","index":3,"node":"120","terminal":"error out"},"type":"Error"},{"index":7,"name":"specific error code to clear (0: all)","net":{"constant":"143","description":"","type":"I32","value":7},"type":"I32"}],"kind":"subvi","name":"Clear Errors.vi","outputs":[{"net":{"description":"","node":"138","terminal":"error out"},"read":true,"type":"Error"},{"net":{"description":"","index":3,"node":"138","terminal":"specific error cleared?"},"type":"Boolean"}],"qualified_name":"Clear Errors.vi","uid":"138"},{"inputs":[{"name":"x","net":{"control":"x","description":"","terminal_uid":"101"},"type":"I32"},{"index":1,"name":"error in","net":{"description":"","node":"138","terminal":"error out"},"type":"Error"}],"kind":"subvi","name":"Step B.vi","outputs":[{"net":{"description":"","index":2,"node":"129","terminal":"r"},"read":true,"type":"I32"},{"net":{"description":"","index":3,"node":"129","terminal":"error out"},"read":true,"type":"Error"}],"qualified_name":"Step B.vi","uid":"129"}]',
    },
    "error_case_codes": {
        "lvnet": r"""vi 'Err.vi' with (text-encoding="cp1252"):
  uses:
    subvi 'Step A.vi' with (path="./Step A.vi")
      in 'x'@0 : I32 required
      in 'error in'@1 : Error
      out 'r'@2 : I32
      out 'error out'@3 : Error
  front-panel:
    pattern 4800
    in 'x'#100@0 : I32 required with (class=Digital, terminal=#101)
    in 'error in'#103@1 : Error with (class=Digital, terminal=#104)
    out 'result'#106@2 : I32 with (class=Digital, terminal=#107)
    out 'error out'#109@3 : Error with (class=Digital, terminal=#110)
  block-diagram:
    subvi 'Step A.vi'#120:
      in 'x'@0 : I32 = front-panel::'x'
      in 'error in'@1 : Error = front-panel::'error in'
      out 'r'@2 : I32
      out 'error out'@3 : Error
    case-structure#121:
      in selector : Error = 'Step A.vi'#120::'error out'
      tunnel out0 : I32
      case no-error:
        case-structure#121::out0 with (constant=#138) = 1
      case 7:
        case-structure#121::out0 with (constant=#140) = 100
      case default:
        case-structure#121::out0 with (constant=#142) = 200
    front-panel::'result' = case-structure#121::out0
    front-panel::'error out' = 'Step A.vi'#120::'error out'""",
        "terse": r"""vi 'Err.vi':
  uses:
    subvi 'Step A.vi' with (path="./Step A.vi")
  front-panel:
    in 'x'@0 : I32 required
    in 'error in'@1 : Error
    out 'result'@2 : I32
    out 'error out'@3 : Error
  block-diagram:
    subvi 'Step A.vi'#120:
      in 'x' : I32 = front-panel::'x'
      in 'error in' : Error = front-panel::'error in'
      out 'r' : I32
      out 'error out' : Error
    case-structure#121:
      in selector : Error = 'Step A.vi'#120::'error out'
      tunnel out0 : I32
      case no-error:
        case-structure#121::out0 = 1
      case 7:
        case-structure#121::out0 = 100
      case default:
        case-structure#121::out0 = 200
    front-panel::'result' = case-structure#121::out0
    front-panel::'error out' = 'Step A.vi'#120::'error out'""",
        "describe": r"""# Err.vi

  err(x: I32, error in: Error) -> result: I32, error out: Error

## Properties
  lock_state: unlocked

## Inputs
  x: I32 (required)
  error in: Error

## Outputs
  result: I32
  error out: Error

## Dependencies
  Step A.vi: (x: I32, error in: Error) -> (r: I32, error out: Error)

## Control Flow
  Case structure (3 frames, gated on Step A.vi.error out)

## Operations
Step A.vi(x, error in) -> r, error out
Case Structure (3 frames)
  Frame "No Error":
    (unnamed): I32 = 1
  Frame "Error 7":
    (unnamed): I32 = 100
  Frame "Default":
    (unnamed): I32 = 200""",
        "json": '[{"inputs":[{"name":"x","net":{"control":"x","description":"","terminal_uid":"101"},"type":"I32"},{"index":1,"name":"error in","net":{"control":"error in","description":"","terminal_uid":"104"},"type":"Error"}],"kind":"subvi","name":"Step A.vi","outputs":[{"net":{"description":"","index":2,"node":"120","terminal":"r"},"type":"I32"},{"net":{"description":"","index":3,"node":"120","terminal":"error out"},"read":true,"type":"Error"}],"qualified_name":"Step A.vi","uid":"120"},{"disable_kind":"diagram","frames":[{"error_case":"no_error","passthrough":true},{"matches":[7],"passthrough":true},{"is_default":true,"passthrough":true}],"kind":"case","outputs":[{"cases":[{"source":{"constant":"138","description":"","type":"I32","value":1}},{"position":1,"source":{"constant":"140","description":"","type":"I32","value":100}},{"position":2,"source":{"constant":"142","description":"","type":"I32","value":200}}],"kind":"case-output-tunnel","net":{"description":"","kind":"case output tunnel","structure":"121"},"selector":{"description":"","index":3,"node":"120","terminal":"error out"}}],"sequence_is_flat":true,"settings":{"kind":"case"},"terminals":[{"declared":{"type":"Error"},"depth":1,"direction":"in","net":{"description":"","kind":"case selector terminal","structure":"121"},"source":{"description":"","index":3,"node":"120","terminal":"error out"}},{"declared":{"type":"I32"},"depth":1,"direction":"out","net":{"description":"","kind":"case output tunnel","structure":"121"}}],"uid":"121"}]',
    },
    "error_case_panel_fed": {
        "lvnet": r"""vi 'Err.vi' with (text-encoding="cp1252"):
  front-panel:
    pattern 4800
    in 'x'#100@0 : I32 required with (class=Digital, terminal=#101)
    in 'error in'#103@1 : Error with (class=Digital, terminal=#104)
    out 'result'#106@2 : I32 with (class=Digital, terminal=#107)
    out 'error out'#109@3 : Error with (class=Digital, terminal=#110)
  block-diagram:
    case-structure#112:
      in selector : Error = front-panel::'error in'
      tunnel in0 : I32 = front-panel::'x'
      tunnel out0 : I32
      case no-error:
        function 'Increment'#133 with (primitive-id=1057):
          out 'x+1'@0 : I32
          in 'x'@1 : I32 = case-structure#112::in0
        case-structure#112::out0 = 'Increment'#133::'x+1'
      case default:
        case-structure#112::out0 with (constant=#139) = 100
    front-panel::'result' = case-structure#112::out0
    front-panel::'error out' = front-panel::'error in'""",
        "terse": r"""vi 'Err.vi':
  front-panel:
    in 'x'@0 : I32 required
    in 'error in'@1 : Error
    out 'result'@2 : I32
    out 'error out'@3 : Error
  block-diagram:
    case-structure#112:
      in selector : Error = front-panel::'error in'
      tunnel in0 : I32 = front-panel::'x'
      tunnel out0 : I32
      case no-error:
        function 'Increment'#133:
          out 'x+1' : I32
          in 'x' : I32 = case-structure#112::in0
        case-structure#112::out0 = 'Increment'#133::'x+1'
      case default:
        case-structure#112::out0 = 100
    front-panel::'result' = case-structure#112::out0
    front-panel::'error out' = front-panel::'error in'""",
        "describe": r"""# Err.vi

  err(x: I32, error in: Error) -> result: I32, error out: Error

## Properties
  lock_state: unlocked

## Inputs
  x: I32 (required)
  error in: Error

## Outputs
  result: I32
  error out: Error

## Control Flow
  Case structure (2 frames, gated on error in)

## Operations
Case Structure (2 frames)
  Frame "No Error":
    Increment [prim 1057]
  Frame "Default":
    (unnamed): I32 = 100""",
        "json": '[{"disable_kind":"diagram","frames":[{"body":[{"inputs":[{"index":1,"name":"x","net":{"description":"","kind":"structure input tunnel","structure":"112"},"type":"I32"}],"kind":"function","name":"Increment","outputs":[{"net":{"description":"","node":"133","terminal":"x+1"},"read":true,"type":"I32"}],"primitive_id":1057,"qualified_name":"Increment","uid":"133"}],"error_case":"no_error","passthrough":true},{"is_default":true,"passthrough":true}],"kind":"case","outputs":[{"cases":[{"source":{"description":"","node":"133","terminal":"x+1"}},{"position":1,"source":{"constant":"139","description":"","type":"I32","value":100}}],"kind":"case-output-tunnel","net":{"description":"","kind":"case output tunnel","structure":"112"},"selector":{"control":"error in","description":"","terminal_uid":"104"}}],"sequence_is_flat":true,"settings":{"kind":"case"},"terminals":[{"declared":{"type":"Error"},"depth":1,"direction":"in","net":{"description":"","kind":"case selector terminal","structure":"112"},"source":{"control":"error in","description":"","terminal_uid":"104"}},{"declared":{"type":"I32"},"depth":1,"direction":"in","net":{"description":"","kind":"structure input tunnel","structure":"112"},"source":{"control":"x","description":"","terminal_uid":"101"}},{"declared":{"type":"I32"},"depth":1,"direction":"out","net":{"description":"","kind":"case output tunnel","structure":"112"}}],"uid":"112"}]',
    },
    "error_cluster_from_error_code": {
        "lvnet": r"""vi 'Err.vi' with (text-encoding="cp1252"):
  uses:
    subvi 'Error Cluster From Error Code.vi' with (path="<vilib>/Utility/error.llb/Error Cluster From Error Code.vi", missing=True)
  front-panel:
    pattern 4800
    in 'code'#100@0 : I32 required with (class=Digital, terminal=#101)
    out 'error out'#103@1 : Error with (class=Digital, terminal=#104)
  block-diagram:
    subvi 'Error Cluster From Error Code.vi'#118:
      out 'error out'@0 : Error
      in 'is warning? (False)'@4 : Boolean unwired
      in 'show call chain? (False)'@5 : Boolean unwired
      in 'error in (no error)'@6 : Error unwired
      in 'error message ("")'@8 : String unwired
      in 'error code (0)'@9 : I32 = front-panel::'code'
    front-panel::'error out' = 'Error Cluster From Error Code.vi'#118::'error out'""",
        "terse": r"""vi 'Err.vi':
  uses:
    subvi 'Error Cluster From Error Code.vi' with (path="<vilib>/Utility/error.llb/Error Cluster From Error Code.vi", missing=True)
  front-panel:
    in 'code'@0 : I32 required
    out 'error out'@1 : Error
  block-diagram:
    subvi 'Error Cluster From Error Code.vi'#118:
      out 'error out' : Error
      in 'is warning? (False)' : Boolean unwired
      in 'show call chain? (False)' : Boolean unwired
      in 'error in (no error)' : Error unwired
      in 'error message ("")' : String unwired
      in 'error code (0)' : I32 = front-panel::'code'
    front-panel::'error out' = 'Error Cluster From Error Code.vi'#118::'error out'""",
        "describe": r"""# Err.vi

  err(code: I32) -> error out: Error

## Properties
  lock_state: unlocked

## Inputs
  code: I32 (required)

## Outputs
  error out: Error

## Dependencies
  Error Cluster From Error Code.vi: (is warning? (False): TF, show call chain? (False): TF, error in (no error): Error, error message (""): String, error code (0): I32) -> (error out: Error) -- Converts an error or warning code to an error cluster. This VI is useful when you receive a retur...

## Operations
Error Cluster From Error Code.vi""",
        "json": '[{"inputs":[{"default":{"kind":"value","type":"Boolean"},"index":4,"name":"is warning? (False)","type":"Boolean"},{"default":{"kind":"value","type":"Boolean"},"index":5,"name":"show call chain? (False)","type":"Boolean"},{"default":{"kind":"value","type":"Error","value":{"source":""}},"index":6,"name":"error in (no error)","type":"Error"},{"default":{"kind":"value","type":"String","value":""},"index":8,"name":"error message (\\"\\")","type":"String"},{"index":9,"name":"error code (0)","net":{"control":"code","description":"","terminal_uid":"101"},"type":"I32"}],"kind":"subvi","name":"Error Cluster From Error Code.vi","outputs":[{"net":{"description":"","node":"118","terminal":"error out"},"read":true,"type":"Error"}],"qualified_name":"Error Cluster From Error Code.vi","uid":"118"}]',
    },
    "error_cluster_from_warning_code": {
        "lvnet": r"""vi 'Err.vi' with (text-encoding="cp1252"):
  uses:
    subvi 'Error Cluster From Error Code.vi' with (path="<vilib>/Utility/error.llb/Error Cluster From Error Code.vi", missing=True)
  front-panel:
    pattern 4800
    in 'code'#100@0 : I32 required with (class=Digital, terminal=#101)
    out 'error out'#103@1 : Error with (class=Digital, terminal=#104)
  block-diagram:
    subvi 'Error Cluster From Error Code.vi'#118:
      out 'error out'@0 : Error
      in 'is warning? (False)'@4 : Boolean with (constant=#120) = True
      in 'show call chain? (False)'@5 : Boolean unwired
      in 'error in (no error)'@6 : Error unwired
      in 'error message ("")'@8 : String unwired
      in 'error code (0)'@9 : I32 = front-panel::'code'
    front-panel::'error out' = 'Error Cluster From Error Code.vi'#118::'error out'""",
        "terse": r"""vi 'Err.vi':
  uses:
    subvi 'Error Cluster From Error Code.vi' with (path="<vilib>/Utility/error.llb/Error Cluster From Error Code.vi", missing=True)
  front-panel:
    in 'code'@0 : I32 required
    out 'error out'@1 : Error
  block-diagram:
    subvi 'Error Cluster From Error Code.vi'#118:
      out 'error out' : Error
      in 'is warning? (False)' : Boolean = True
      in 'show call chain? (False)' : Boolean unwired
      in 'error in (no error)' : Error unwired
      in 'error message ("")' : String unwired
      in 'error code (0)' : I32 = front-panel::'code'
    front-panel::'error out' = 'Error Cluster From Error Code.vi'#118::'error out'""",
        "describe": r"""# Err.vi

  err(code: I32) -> error out: Error

## Properties
  lock_state: unlocked

## Inputs
  code: I32 (required)

## Outputs
  error out: Error

## Constants
  (unnamed): TF = True

## Dependencies
  Error Cluster From Error Code.vi: (is warning? (False): TF, show call chain? (False): TF, error in (no error): Error, error message (""): String, error code (0): I32) -> (error out: Error) -- Converts an error or warning code to an error cluster. This VI is useful when you receive a retur...

## Operations
Error Cluster From Error Code.vi""",
        "json": '[{"inputs":[{"index":4,"name":"is warning? (False)","net":{"constant":"120","description":"","type":"Boolean","value":true},"type":"Boolean"},{"default":{"kind":"value","type":"Boolean"},"index":5,"name":"show call chain? (False)","type":"Boolean"},{"default":{"kind":"value","type":"Error","value":{"source":""}},"index":6,"name":"error in (no error)","type":"Error"},{"default":{"kind":"value","type":"String","value":""},"index":8,"name":"error message (\\"\\")","type":"String"},{"index":9,"name":"error code (0)","net":{"control":"code","description":"","terminal_uid":"101"},"type":"I32"}],"kind":"subvi","name":"Error Cluster From Error Code.vi","outputs":[{"net":{"description":"","node":"118","terminal":"error out"},"read":true,"type":"Error"}],"qualified_name":"Error Cluster From Error Code.vi","uid":"118"}]',
    },
    "error_constant_error": {
        "lvnet": r"""vi 'Err.vi' with (text-encoding="cp1252"):
  front-panel:
    pattern 4800
    out 'error out'#100@0 : Error with (class=Digital, terminal=#101)
  block-diagram:
    front-panel::'error out' with (constant=#103) = Error('status'=True, 'code'=5)""",
        "terse": r"""vi 'Err.vi':
  front-panel:
    out 'error out'@0 : Error
  block-diagram:
    front-panel::'error out' = Error('status'=True, 'code'=5)""",
        "describe": r"""# Err.vi

  err() -> error out: Error

## Properties
  lock_state: unlocked

## Inputs
  (none)

## Outputs
  error out: Error

## Constants
  (unnamed): Error = {'status': True, 'code': 5, 'source': ''}

## Operations""",
        "json": '[]',
    },
    "error_constant_none": {
        "lvnet": r"""vi 'Err.vi' with (text-encoding="cp1252"):
  front-panel:
    pattern 4800
    out 'error out'#100@0 : Error with (class=Digital, terminal=#101)
  block-diagram:
    front-panel::'error out' with (constant=#103) = Error()""",
        "terse": r"""vi 'Err.vi':
  front-panel:
    out 'error out'@0 : Error
  block-diagram:
    front-panel::'error out' = Error()""",
        "describe": r"""# Err.vi

  err() -> error out: Error

## Properties
  lock_state: unlocked

## Inputs
  (none)

## Outputs
  error out: Error

## Constants
  (unnamed): Error = {'status': False, 'code': 0, 'source': ''}

## Operations""",
        "json": '[]',
    },
    "error_constant_warning": {
        "lvnet": r"""vi 'Err.vi' with (text-encoding="cp1252"):
  front-panel:
    pattern 4800
    out 'error out'#100@0 : Error with (class=Digital, terminal=#101)
  block-diagram:
    front-panel::'error out' with (constant=#103) = Error('code'=5)""",
        "terse": r"""vi 'Err.vi':
  front-panel:
    out 'error out'@0 : Error
  block-diagram:
    front-panel::'error out' = Error('code'=5)""",
        "describe": r"""# Err.vi

  err() -> error out: Error

## Properties
  lock_state: unlocked

## Inputs
  (none)

## Outputs
  error out: Error

## Constants
  (unnamed): Error = {'status': False, 'code': 5, 'source': ''}

## Operations""",
        "json": '[]',
    },
    "error_local_variable": {
        "lvnet": r"""vi 'Err.vi' with (text-encoding="cp1252"):
  uses:
    subvi 'Step A.vi' with (path="./Step A.vi")
      in 'x'@0 : I32 required
      in 'error in'@1 : Error
      out 'r'@2 : I32
      out 'error out'@3 : Error
  front-panel:
    pattern 4800
    in 'x'#100@0 : I32 required with (class=Digital, terminal=#101)
    in 'error in'#103@1 : Error with (class=Digital, terminal=#104)
    out 'result'#106@2 : I32 with (class=Digital, terminal=#107)
    out 'error out'#109@3 : Error with (class=Digital, terminal=#110)
    out 'saved'#112 : Error with (class=Digital, terminal=#113)
  block-diagram:
    local-variable#115 with (object=front-panel::'saved'):
      in 'saved'@0 : Error = front-panel::'error in'
    local-variable#118 with (object=front-panel::'saved'):
      out 'saved'@0 : Error
    subvi 'Step A.vi'#129:
      in 'x'@0 : I32 = front-panel::'x'
      in 'error in'@1 : Error = local-variable#118::'saved'
      out 'r'@2 : I32
      out 'error out'@3 : Error
    front-panel::'result' = 'Step A.vi'#129::'r'
    front-panel::'error out' = 'Step A.vi'#129::'error out'""",
        "terse": r"""vi 'Err.vi':
  uses:
    subvi 'Step A.vi' with (path="./Step A.vi")
  front-panel:
    in 'x'@0 : I32 required
    in 'error in'@1 : Error
    out 'result'@2 : I32
    out 'error out'@3 : Error
    out 'saved' : Error
  block-diagram:
    local-variable#115 with (object=front-panel::'saved'):
      in 'saved' : Error = front-panel::'error in'
    local-variable#118 with (object=front-panel::'saved'):
      out 'saved' : Error
    subvi 'Step A.vi'#129:
      in 'x' : I32 = front-panel::'x'
      in 'error in' : Error = local-variable#118::'saved'
      out 'r' : I32
      out 'error out' : Error
    front-panel::'result' = 'Step A.vi'#129::'r'
    front-panel::'error out' = 'Step A.vi'#129::'error out'""",
        "describe": r"""# Err.vi

  err(x: I32, error in: Error) -> result: I32, error out: Error

## Properties
  lock_state: unlocked

## Inputs
  x: I32 (required)
  error in: Error

## Outputs
  result: I32
  error out: Error

## Front Panel (not on the connector pane)
  Indicators
    saved: Error

## Dependencies
  Step A.vi: (x: I32, error in: Error) -> (r: I32, error out: Error)

## Operations
Step A.vi(x, error in) -> r, error out""",
        "json": '[{"inputs":[{"name":"saved","net":{"control":"error in","description":"","terminal_uid":"104"},"type":"Error"}],"kind":"local-variable","name":"saved","occurrence":1,"qualified_name":"saved","reference":{"control":{"control":"saved","description":""},"kind":"control"},"uid":"115"},{"kind":"local-variable","name":"saved","occurrence":2,"outputs":[{"net":{"description":"","node":"118","terminal":"saved"},"read":true,"type":"Error"}],"qualified_name":"saved","reference":{"control":{"control":"saved","description":""},"kind":"control"},"uid":"118"},{"inputs":[{"name":"x","net":{"control":"x","description":"","terminal_uid":"101"},"type":"I32"},{"index":1,"name":"error in","net":{"description":"","node":"118","terminal":"saved"},"type":"Error"}],"kind":"subvi","name":"Step A.vi","outputs":[{"net":{"description":"","index":2,"node":"129","terminal":"r"},"read":true,"type":"I32"},{"net":{"description":"","index":3,"node":"129","terminal":"error out"},"read":true,"type":"Error"}],"qualified_name":"Step A.vi","uid":"129"}]',
    },
    "error_loop_tunnel": {
        "lvnet": r"""vi 'Err.vi' with (text-encoding="cp1252"):
  uses:
    subvi 'Step A.vi' with (path="./Step A.vi")
      in 'x'@0 : I32 required
      in 'error in'@1 : Error
      out 'r'@2 : I32
      out 'error out'@3 : Error
  front-panel:
    pattern 4800
    in 'x'#100@0 : I32 required with (class=Digital, terminal=#101)
    in 'error in'#103@1 : Error with (class=Digital, terminal=#104)
    out 'result'#106@2 : I32 with (class=Digital, terminal=#107)
    out 'error out'#109@3 : Error with (class=Digital, terminal=#110)
  block-diagram:
    for-loop#112:
      in N : I32 with (constant=#124) = 1
      out i : I32
      tunnel in0 : Error = front-panel::'error in'
      tunnel out0 : Error
      subvi 'Step A.vi'#134:
        in 'x'@0 : I32 with (constant=#135) = 1
        in 'error in'@1 : Error = for-loop#112::in0
        out 'r'@2 : I32
        out 'error out'@3 : Error
      for-loop#112::out0 = 'Step A.vi'#134::'error out'
    front-panel::'result' = front-panel::'x'
    front-panel::'error out' = for-loop#112::out0""",
        "terse": r"""vi 'Err.vi':
  uses:
    subvi 'Step A.vi' with (path="./Step A.vi")
  front-panel:
    in 'x'@0 : I32 required
    in 'error in'@1 : Error
    out 'result'@2 : I32
    out 'error out'@3 : Error
  block-diagram:
    for-loop#112:
      in N : I32 = 1
      out i : I32
      tunnel in0 : Error = front-panel::'error in'
      tunnel out0 : Error
      subvi 'Step A.vi'#134:
        in 'x' : I32 = 1
        in 'error in' : Error = for-loop#112::in0
        out 'r' : I32
        out 'error out' : Error
      for-loop#112::out0 = 'Step A.vi'#134::'error out'
    front-panel::'result' = front-panel::'x'
    front-panel::'error out' = for-loop#112::out0""",
        "describe": r"""# Err.vi

  err(x: I32, error in: Error) -> result: I32, error out: Error

## Properties
  lock_state: unlocked

## Inputs
  x: I32 (required)
  error in: Error

## Outputs
  result: I32
  error out: Error

## Constants
  (unnamed): I32 = 1

## Dependencies
  Step A.vi: (x: I32, error in: Error) -> (r: I32, error out: Error)

## Control Flow
  For loop

## Operations
For Loop
  Step A.vi(x, error in) -> r, error out
  (unnamed): I32 = 1
  Tunnels:
    in  count terminal
    in  tunnel (error in)
    out last value tunnel (error out)""",
        "json": '[{"disable_kind":"diagram","frames":[{"body":[{"inputs":[{"name":"x","net":{"constant":"135","description":"","type":"I32","value":1},"type":"I32"},{"index":1,"name":"error in","net":{"description":"","kind":"structure input tunnel","structure":"112"},"type":"Error"}],"kind":"subvi","name":"Step A.vi","outputs":[{"net":{"description":"","index":2,"node":"134","terminal":"r"},"type":"I32"},{"net":{"description":"","index":3,"node":"134","terminal":"error out"},"read":true,"type":"Error"}],"qualified_name":"Step A.vi","uid":"134"}],"passthrough":true}],"kind":"for","outputs":[{"kind":"loop-output-tunnel","net":{"description":"","kind":"loop output tunnel","structure":"112"},"value":{"description":"","index":3,"node":"134","terminal":"error out"}}],"sequence_is_flat":true,"settings":{"kind":"for"},"terminals":[{"declared":{"type":"I32"},"depth":1,"direction":"in","net":{"description":"","kind":"For Loop count terminal","structure":"112"},"source":{"constant":"124","description":"","type":"I32","value":1}},{"declared":{"type":"I32"},"depth":1,"direction":"out","net":{"description":"","kind":"iteration terminal","structure":"112"}},{"declared":{"type":"Error"},"depth":1,"direction":"in","mode":"PASSTHROUGH","net":{"description":"","kind":"structure input tunnel","structure":"112"},"source":{"control":"error in","description":"","terminal_uid":"104"}},{"declared":{"type":"Error"},"depth":1,"direction":"out","mode":"LAST_VALUE","net":{"description":"","kind":"loop output tunnel","structure":"112"}}],"uid":"112"}]',
    },
    "error_shift_register": {
        "lvnet": r"""vi 'Err.vi' with (text-encoding="cp1252"):
  uses:
    subvi 'Step A.vi' with (path="./Step A.vi")
      in 'x'@0 : I32 required
      in 'error in'@1 : Error
      out 'r'@2 : I32
      out 'error out'@3 : Error
  front-panel:
    pattern 4800
    in 'x'#100@0 : I32 required with (class=Digital, terminal=#101)
    in 'error in'#103@1 : Error with (class=Digital, terminal=#104)
    out 'result'#106@2 : I32 with (class=Digital, terminal=#107)
    out 'error out'#109@3 : Error with (class=Digital, terminal=#110)
  block-diagram:
    for-loop#112:
      in N : I32 with (constant=#124) = 3
      out i : I32
      shift-register shift0 : Error = front-panel::'error in'
      subvi 'Step A.vi'#134:
        in 'x'@0 : I32 with (constant=#135) = 1
        in 'error in'@1 : Error = for-loop#112::shift0
        out 'r'@2 : I32
        out 'error out'@3 : Error
      for-loop#112::shift0-next = 'Step A.vi'#134::'error out'
    front-panel::'result' = front-panel::'x'
    front-panel::'error out' = for-loop#112::shift0-out""",
        "terse": r"""vi 'Err.vi':
  uses:
    subvi 'Step A.vi' with (path="./Step A.vi")
  front-panel:
    in 'x'@0 : I32 required
    in 'error in'@1 : Error
    out 'result'@2 : I32
    out 'error out'@3 : Error
  block-diagram:
    for-loop#112:
      in N : I32 = 3
      out i : I32
      shift-register shift0 : Error = front-panel::'error in'
      subvi 'Step A.vi'#134:
        in 'x' : I32 = 1
        in 'error in' : Error = for-loop#112::shift0
        out 'r' : I32
        out 'error out' : Error
      for-loop#112::shift0-next = 'Step A.vi'#134::'error out'
    front-panel::'result' = front-panel::'x'
    front-panel::'error out' = for-loop#112::shift0-out""",
        "describe": r"""# Err.vi

  err(x: I32, error in: Error) -> result: I32, error out: Error

## Properties
  lock_state: unlocked

## Inputs
  x: I32 (required)
  error in: Error

## Outputs
  result: I32
  error out: Error

## Constants
  (unnamed): I32 = 3

## Dependencies
  Step A.vi: (x: I32, error in: Error) -> (r: I32, error out: Error)

## Control Flow
  For loop

## Operations
For Loop
  Step A.vi(x, error in) -> r, error out
  (unnamed): I32 = 1
  Tunnels:
    in  count terminal
    in  shift register (error in)
    out shift register (error out)""",
        "json": '[{"disable_kind":"diagram","frames":[{"body":[{"inputs":[{"name":"x","net":{"constant":"135","description":"","type":"I32","value":1},"type":"I32"},{"index":1,"name":"error in","net":{"description":"","kind":"shift register","structure":"112"},"type":"Error"}],"kind":"subvi","name":"Step A.vi","outputs":[{"net":{"description":"","index":2,"node":"134","terminal":"r"},"type":"I32"},{"net":{"description":"","index":3,"node":"134","terminal":"error out"},"read":true,"type":"Error"}],"qualified_name":"Step A.vi","uid":"134"}],"passthrough":true}],"kind":"for","outputs":[{"kind":"shift-register","net":{"description":"","kind":"shift register","structure":"112"},"recur":{"description":"","index":3,"node":"134","terminal":"error out"}}],"sequence_is_flat":true,"settings":{"kind":"for"},"terminals":[{"declared":{"type":"I32"},"depth":1,"direction":"in","net":{"description":"","kind":"For Loop count terminal","structure":"112"},"source":{"constant":"124","description":"","type":"I32","value":3}},{"declared":{"type":"I32"},"depth":1,"direction":"out","net":{"description":"","kind":"iteration terminal","structure":"112"}},{"declared":{"type":"Error"},"depth":1,"direction":"in","net":{"description":"","kind":"shift register","structure":"112"},"source":{"control":"error in","description":"","terminal_uid":"104"}}],"uid":"112"}]',
    },
    "forked_error": {
        "lvnet": r"""vi 'Err.vi' with (text-encoding="cp1252"):
  uses:
    subvi 'Step A.vi' with (path="./Step A.vi")
      in 'x'@0 : I32 required
      in 'error in'@1 : Error
      out 'r'@2 : I32
      out 'error out'@3 : Error
    subvi 'Step B.vi' with (path="./Step B.vi")
      in 'x'@0 : I32 required
      in 'error in'@1 : Error
      out 'r'@2 : I32
      out 'error out'@3 : Error
  front-panel:
    pattern 4800
    in 'x'#100@0 : I32 required with (class=Digital, terminal=#101)
    in 'error in'#103@1 : Error with (class=Digital, terminal=#104)
    out 'result a'#106@2 : I32 with (class=Digital, terminal=#107)
    out 'result b'#112@4 : I32 with (class=Digital, terminal=#113)
    out 'error out a'#109@3 : Error with (class=Digital, terminal=#110)
    out 'error out b'#115@5 : Error with (class=Digital, terminal=#116)
  block-diagram:
    subvi 'Step A.vi'#126:
      in 'x'@0 : I32 = front-panel::'x'
      in 'error in'@1 : Error = front-panel::'error in'
      out 'r'@2 : I32
      out 'error out'@3 : Error
    subvi 'Step B.vi'#135:
      in 'x'@0 : I32 = front-panel::'x'
      in 'error in'@1 : Error = front-panel::'error in'
      out 'r'@2 : I32
      out 'error out'@3 : Error
    front-panel::'result a' = 'Step A.vi'#126::'r'
    front-panel::'result b' = 'Step B.vi'#135::'r'
    front-panel::'error out a' = 'Step A.vi'#126::'error out'
    front-panel::'error out b' = 'Step B.vi'#135::'error out'""",
        "terse": r"""vi 'Err.vi':
  uses:
    subvi 'Step A.vi' with (path="./Step A.vi")
    subvi 'Step B.vi' with (path="./Step B.vi")
  front-panel:
    in 'x'@0 : I32 required
    in 'error in'@1 : Error
    out 'result a'@2 : I32
    out 'result b'@4 : I32
    out 'error out a'@3 : Error
    out 'error out b'@5 : Error
  block-diagram:
    subvi 'Step A.vi'#126:
      in 'x' : I32 = front-panel::'x'
      in 'error in' : Error = front-panel::'error in'
      out 'r' : I32
      out 'error out' : Error
    subvi 'Step B.vi'#135:
      in 'x' : I32 = front-panel::'x'
      in 'error in' : Error = front-panel::'error in'
      out 'r' : I32
      out 'error out' : Error
    front-panel::'result a' = 'Step A.vi'#126::'r'
    front-panel::'result b' = 'Step B.vi'#135::'r'
    front-panel::'error out a' = 'Step A.vi'#126::'error out'
    front-panel::'error out b' = 'Step B.vi'#135::'error out'""",
        "describe": r"""# Err.vi

  err(x: I32, error in: Error) -> result a: I32, result b: I32, error out a: Error, error out b: Error

## Properties
  lock_state: unlocked

## Inputs
  x: I32 (required)
  error in: Error

## Outputs
  result a: I32
  result b: I32
  error out a: Error
  error out b: Error

## Dependencies
  Step A.vi: (x: I32, error in: Error) -> (r: I32, error out: Error)
  Step B.vi: (x: I32, error in: Error) -> (r: I32, error out: Error)

## Operations
Step A.vi(x, error in) -> r, error out
Step B.vi(x, error in) -> r, error out""",
        "json": '[{"inputs":[{"name":"x","net":{"control":"x","description":"","terminal_uid":"101"},"type":"I32"},{"index":1,"name":"error in","net":{"control":"error in","description":"","terminal_uid":"104"},"type":"Error"}],"kind":"subvi","name":"Step A.vi","outputs":[{"net":{"description":"","index":2,"node":"126","terminal":"r"},"read":true,"type":"I32"},{"net":{"description":"","index":3,"node":"126","terminal":"error out"},"read":true,"type":"Error"}],"qualified_name":"Step A.vi","uid":"126"},{"inputs":[{"name":"x","net":{"control":"x","description":"","terminal_uid":"101"},"type":"I32"},{"index":1,"name":"error in","net":{"control":"error in","description":"","terminal_uid":"104"},"type":"Error"}],"kind":"subvi","name":"Step B.vi","outputs":[{"net":{"description":"","index":2,"node":"135","terminal":"r"},"read":true,"type":"I32"},{"net":{"description":"","index":3,"node":"135","terminal":"error out"},"read":true,"type":"Error"}],"qualified_name":"Step B.vi","uid":"135"}]',
    },
    "loop_stops_on_error": {
        "lvnet": r"""vi 'Err.vi' with (text-encoding="cp1252"):
  uses:
    subvi 'Step A.vi' with (path="./Step A.vi")
      in 'x'@0 : I32 required
      in 'error in'@1 : Error
      out 'r'@2 : I32
      out 'error out'@3 : Error
  front-panel:
    pattern 4800
    in 'x'#100@0 : I32 required with (class=Digital, terminal=#101)
    in 'error in'#103@1 : Error with (class=Digital, terminal=#104)
    out 'result'#106@2 : I32 with (class=Digital, terminal=#107)
    out 'error out'#109@3 : Error with (class=Digital, terminal=#110)
  block-diagram:
    while-loop#112 with (stop=if-true):
      in condition : Error
      out i : I32
      tunnel out0 : Error
      subvi 'Step A.vi'#128:
        in 'x'@0 : I32 with (constant=#129) = 1
        in 'error in'@1 : Error unwired
        out 'r'@2 : I32
        out 'error out'@3 : Error
      while-loop#112::condition = 'Step A.vi'#128::'error out'
      while-loop#112::out0 = 'Step A.vi'#128::'error out'
    front-panel::'result' = front-panel::'x'
    front-panel::'error out' = while-loop#112::out0""",
        "terse": r"""vi 'Err.vi':
  uses:
    subvi 'Step A.vi' with (path="./Step A.vi")
  front-panel:
    in 'x'@0 : I32 required
    in 'error in'@1 : Error
    out 'result'@2 : I32
    out 'error out'@3 : Error
  block-diagram:
    while-loop#112 with (stop=if-true):
      in condition : Error
      out i : I32
      tunnel out0 : Error
      subvi 'Step A.vi'#128:
        in 'x' : I32 = 1
        in 'error in' : Error unwired
        out 'r' : I32
        out 'error out' : Error
      while-loop#112::condition = 'Step A.vi'#128::'error out'
      while-loop#112::out0 = 'Step A.vi'#128::'error out'
    front-panel::'result' = front-panel::'x'
    front-panel::'error out' = while-loop#112::out0""",
        "describe": r"""# Err.vi

  err(x: I32, error in: Error) -> result: I32, error out: Error

## Properties
  lock_state: unlocked

## Inputs
  x: I32 (required)
  error in: Error

## Outputs
  result: I32
  error out: Error

## Dependencies
  Step A.vi: (x: I32, error in: Error) -> (r: I32, error out: Error)

## Control Flow
  While loop (stops when Step A.vi.error out)

## Operations
While Loop
  Step A.vi(x, error in) -> r, error out
  (unnamed): I32 = 1
  Tunnels:
    out last value tunnel (error out)""",
        "json": '[{"condition":{"description":"","index":3,"node":"128","terminal":"error out"},"disable_kind":"diagram","frames":[{"body":[{"inputs":[{"name":"x","net":{"constant":"129","description":"","type":"I32","value":1},"type":"I32"},{"default":{"kind":"value","type":"Error","value":{"source":""}},"index":1,"name":"error in","type":"Error"}],"kind":"subvi","name":"Step A.vi","outputs":[{"net":{"description":"","index":2,"node":"128","terminal":"r"},"type":"I32"},{"net":{"description":"","index":3,"node":"128","terminal":"error out"},"read":true,"type":"Error"}],"qualified_name":"Step A.vi","uid":"128"}],"passthrough":true}],"kind":"while","outputs":[{"kind":"loop-output-tunnel","net":{"description":"","kind":"loop output tunnel","structure":"112"},"value":{"description":"","index":3,"node":"128","terminal":"error out"}}],"sequence_is_flat":true,"settings":{"kind":"while","stop":"if-true"},"terminals":[{"declared":{"type":"Error"},"depth":1,"direction":"in","net":{"description":"","kind":"loop conditional terminal","structure":"112"}},{"declared":{"type":"I32"},"depth":1,"direction":"out","net":{"description":"","kind":"iteration terminal","structure":"112"}},{"declared":{"type":"Error"},"depth":1,"direction":"out","mode":"LAST_VALUE","net":{"description":"","kind":"loop output tunnel","structure":"112"}}],"uid":"112"}]',
    },
    "merge_errors": {
        "lvnet": r"""vi 'Err.vi' with (text-encoding="cp1252"):
  uses:
    subvi 'Step A.vi' with (path="./Step A.vi")
      in 'x'@0 : I32 required
      in 'error in'@1 : Error
      out 'r'@2 : I32
      out 'error out'@3 : Error
    subvi 'Step B.vi' with (path="./Step B.vi")
      in 'x'@0 : I32 required
      in 'error in'@1 : Error
      out 'r'@2 : I32
      out 'error out'@3 : Error
    subvi 'Step C.vi' with (path="./Step C.vi")
      in 'x'@0 : I32 required
      in 'error in'@1 : Error
      out 'r'@2 : I32
      out 'error out'@3 : Error
  front-panel:
    pattern 4800
    in 'x'#100@0 : I32 required with (class=Digital, terminal=#101)
    in 'error in'#103@1 : Error with (class=Digital, terminal=#104)
    out 'result'#106@2 : I32 with (class=Digital, terminal=#107)
    out 'error out'#109@3 : Error with (class=Digital, terminal=#110)
  block-diagram:
    subvi 'Step A.vi'#120:
      in 'x'@0 : I32 = front-panel::'x'
      in 'error in'@1 : Error = front-panel::'error in'
      out 'r'@2 : I32
      out 'error out'@3 : Error
    subvi 'Step B.vi'#129:
      in 'x'@0 : I32 = front-panel::'x'
      in 'error in'@1 : Error = front-panel::'error in'
      out 'r'@2 : I32
      out 'error out'@3 : Error
    function 'Merge Errors'#139 with (primitive-id=2147):
      out 'error out'@0 : Error
      in 'error in'@1 : Error = 'Step A.vi'#120::'error out'
      in 'error in'@2 : Error = 'Step B.vi'#129::'error out'
    subvi 'Step C.vi'#138:
      in 'x'@0 : I32 = front-panel::'x'
      in 'error in'@1 : Error = 'Merge Errors'#139::'error out'
      out 'r'@2 : I32
      out 'error out'@3 : Error
    front-panel::'result' = 'Step C.vi'#138::'r'
    front-panel::'error out' = 'Step C.vi'#138::'error out'""",
        "terse": r"""vi 'Err.vi':
  uses:
    subvi 'Step A.vi' with (path="./Step A.vi")
    subvi 'Step B.vi' with (path="./Step B.vi")
    subvi 'Step C.vi' with (path="./Step C.vi")
  front-panel:
    in 'x'@0 : I32 required
    in 'error in'@1 : Error
    out 'result'@2 : I32
    out 'error out'@3 : Error
  block-diagram:
    subvi 'Step A.vi'#120:
      in 'x' : I32 = front-panel::'x'
      in 'error in' : Error = front-panel::'error in'
      out 'r' : I32
      out 'error out' : Error
    subvi 'Step B.vi'#129:
      in 'x' : I32 = front-panel::'x'
      in 'error in' : Error = front-panel::'error in'
      out 'r' : I32
      out 'error out' : Error
    function 'Merge Errors'#139:
      out 'error out' : Error
      in 'error in'@1 : Error = 'Step A.vi'#120::'error out'
      in 'error in'@2 : Error = 'Step B.vi'#129::'error out'
    subvi 'Step C.vi'#138:
      in 'x' : I32 = front-panel::'x'
      in 'error in' : Error = 'Merge Errors'#139::'error out'
      out 'r' : I32
      out 'error out' : Error
    front-panel::'result' = 'Step C.vi'#138::'r'
    front-panel::'error out' = 'Step C.vi'#138::'error out'""",
        "describe": r"""# Err.vi

  err(x: I32, error in: Error) -> result: I32, error out: Error

## Properties
  lock_state: unlocked

## Inputs
  x: I32 (required)
  error in: Error

## Outputs
  result: I32
  error out: Error

## Dependencies
  Step A.vi: (x: I32, error in: Error) -> (r: I32, error out: Error)
  Step B.vi: (x: I32, error in: Error) -> (r: I32, error out: Error)
  Step C.vi: (x: I32, error in: Error) -> (r: I32, error out: Error)

## Operations
Step A.vi(x, error in) -> r, error out
Step B.vi(x, error in) -> r, error out
Merge Errors [prim 2147]
Step C.vi(x, error in) -> r, error out""",
        "json": '[{"inputs":[{"name":"x","net":{"control":"x","description":"","terminal_uid":"101"},"type":"I32"},{"index":1,"name":"error in","net":{"control":"error in","description":"","terminal_uid":"104"},"type":"Error"}],"kind":"subvi","name":"Step A.vi","outputs":[{"net":{"description":"","index":2,"node":"120","terminal":"r"},"type":"I32"},{"net":{"description":"","index":3,"node":"120","terminal":"error out"},"read":true,"type":"Error"}],"qualified_name":"Step A.vi","uid":"120"},{"inputs":[{"name":"x","net":{"control":"x","description":"","terminal_uid":"101"},"type":"I32"},{"index":1,"name":"error in","net":{"control":"error in","description":"","terminal_uid":"104"},"type":"Error"}],"kind":"subvi","name":"Step B.vi","outputs":[{"net":{"description":"","index":2,"node":"129","terminal":"r"},"type":"I32"},{"net":{"description":"","index":3,"node":"129","terminal":"error out"},"read":true,"type":"Error"}],"qualified_name":"Step B.vi","uid":"129"},{"inputs":[{"index":1,"name":"error in","net":{"description":"","index":3,"node":"120","terminal":"error out"},"type":"Error"},{"index":2,"name":"error in","net":{"description":"","index":3,"node":"129","terminal":"error out"},"type":"Error"}],"kind":"function","name":"Merge Errors","outputs":[{"net":{"description":"","node":"139","terminal":"error out"},"read":true,"type":"Error"}],"primitive_id":2147,"qualified_name":"Merge Errors","uid":"139"},{"inputs":[{"name":"x","net":{"control":"x","description":"","terminal_uid":"101"},"type":"I32"},{"index":1,"name":"error in","net":{"description":"","node":"139","terminal":"error out"},"type":"Error"}],"kind":"subvi","name":"Step C.vi","outputs":[{"net":{"description":"","index":2,"node":"138","terminal":"r"},"read":true,"type":"I32"},{"net":{"description":"","index":3,"node":"138","terminal":"error out"},"read":true,"type":"Error"}],"qualified_name":"Step C.vi","uid":"138"}]',
    },
    "native_failure": {
        "lvnet": r"""vi 'Err.vi' with (text-encoding="cp1252"):
  front-panel:
    pattern 4800
    in 'path'#100@0 : Path required with (class=Digital, terminal=#101)
    in 'error in'#103@1 : Error with (class=Digital, terminal=#104)
    out 'refnum'#106@2 : ByteStreamFileRefnum with (class=Digital, terminal=#107)
    out 'error out'#109@3 : Error with (class=Digital, terminal=#110)
  block-diagram:
    function 'Open/Create/Replace File'#122 with (primitive-id=8050):
      out 'error out'@0 : Error
      out 'cancelled'@1 : Boolean
      out 'refnum out'@3 : ByteStreamFileRefnum
      in 'error in'@8 : Error = front-panel::'error in'
      in 'file path (use dialog)'@11 : Path = front-panel::'path'
    front-panel::'refnum' = 'Open/Create/Replace File'#122::'refnum out'
    front-panel::'error out' = 'Open/Create/Replace File'#122::'error out'""",
        "terse": r"""vi 'Err.vi':
  front-panel:
    in 'path'@0 : Path required
    in 'error in'@1 : Error
    out 'refnum'@2 : ByteStreamFileRefnum
    out 'error out'@3 : Error
  block-diagram:
    function 'Open/Create/Replace File'#122:
      out 'error out' : Error
      out 'cancelled' : Boolean
      out 'refnum out' : ByteStreamFileRefnum
      in 'error in' : Error = front-panel::'error in'
      in 'file path (use dialog)' : Path = front-panel::'path'
    front-panel::'refnum' = 'Open/Create/Replace File'#122::'refnum out'
    front-panel::'error out' = 'Open/Create/Replace File'#122::'error out'""",
        "describe": r"""# Err.vi

  err(path: Path, error in: Error) -> refnum: Byte Stream File refnum, error out: Error

## Properties
  lock_state: unlocked

## Inputs
  path: Path (required)
  error in: Error

## Outputs
  refnum: Byte Stream File refnum
  error out: Error

## Operations
Open/Create/Replace File [prim 8050]""",
        "json": '[{"inputs":[{"index":8,"name":"error in","net":{"control":"error in","description":"","terminal_uid":"104"},"type":"Error"},{"index":11,"name":"file path (use dialog)","net":{"control":"path","description":"","terminal_uid":"101"},"type":"Path"}],"kind":"function","name":"Open/Create/Replace File","outputs":[{"net":{"description":"","node":"122","terminal":"error out"},"read":true,"type":"Error"},{"net":{"description":"","index":1,"node":"122","terminal":"cancelled"},"type":"Boolean"},{"net":{"description":"","index":3,"node":"122","terminal":"refnum out"},"read":true,"type":"ByteStreamFileRefnum"}],"primitive_id":8050,"qualified_name":"Open/Create/Replace File","uid":"122"}]',
    },
    "simple_error_handler": {
        "lvnet": r"""vi 'Err.vi' with (text-encoding="cp1252"):
  uses:
    subvi 'Simple Error Handler.vi' with (path="<vilib>/Utility/error.llb/Simple Error Handler.vi", missing=True)
  front-panel:
    pattern 4800
    in 'error in'#100@0 : Error with (class=Digital, terminal=#101)
    out 'failed'#103@1 : Boolean with (class=Digital, mechanical-action=?, terminal=#104)
    out 'code'#106@2 : I32 with (class=Digital, terminal=#107)
    out 'error out'#109@3 : Error with (class=Digital, terminal=#110)
  block-diagram:
    subvi 'Simple Error Handler.vi'#130:
      out 'error?'@0 : Boolean
      out 'code out'@1 : I32
      in 'error code (no error:0)'@3 : I32 unwired
      in 'error source (" ")'@4 : String unwired ; default " "
      out 'source out'@5 : String
      out 'error out'@6 : Error
      out 'message'@7 : String
      in 'type of dialog (OK msg:1)'@8 : I32 unwired ; default 1
      in 'error in (no error)'@9 : Error = front-panel::'error in'
    front-panel::'failed' = 'Simple Error Handler.vi'#130::'error?'
    front-panel::'code' = 'Simple Error Handler.vi'#130::'code out'
    front-panel::'error out' = 'Simple Error Handler.vi'#130::'error out'""",
        "terse": r"""vi 'Err.vi':
  uses:
    subvi 'Simple Error Handler.vi' with (path="<vilib>/Utility/error.llb/Simple Error Handler.vi", missing=True)
  front-panel:
    in 'error in'@0 : Error
    out 'failed'@1 : Boolean with (mechanical-action=?)
    out 'code'@2 : I32
    out 'error out'@3 : Error
  block-diagram:
    subvi 'Simple Error Handler.vi'#130:
      out 'error?' : Boolean
      out 'code out' : I32
      in 'error code (no error:0)' : I32 unwired
      in 'error source (" ")' : String unwired ; default " "
      out 'source out' : String
      out 'error out' : Error
      out 'message' : String
      in 'type of dialog (OK msg:1)' : I32 unwired ; default 1
      in 'error in (no error)' : Error = front-panel::'error in'
    front-panel::'failed' = 'Simple Error Handler.vi'#130::'error?'
    front-panel::'code' = 'Simple Error Handler.vi'#130::'code out'
    front-panel::'error out' = 'Simple Error Handler.vi'#130::'error out'""",
        "describe": r"""# Err.vi

  err(error in: Error) -> failed: TF, code: I32, error out: Error

## Properties
  lock_state: unlocked

## Inputs
  error in: Error

## Outputs
  failed: TF
  code: I32
  error out: Error

## Dependencies
  Simple Error Handler.vi: (error code (no error:0): I32, error source (" "): String, type of dialog (OK msg:1): I32, error in (no error): Error) -> (error?: TF, code out: I32, source out: String, error out: Error, message: String) -- Indicates whether an error occurred. If an error occurred, this VI returns a description of the e...

## Operations
Simple Error Handler.vi""",
        "json": '[{"inputs":[{"default":{"kind":"value","type":"I32"},"index":3,"name":"error code (no error:0)","type":"I32"},{"default":{"kind":"value","type":"String","value":" "},"index":4,"name":"error source (\\" \\")","type":"String"},{"default":{"kind":"value","type":"I32","value":1},"index":8,"name":"type of dialog (OK msg:1)","type":"I32"},{"index":9,"name":"error in (no error)","net":{"control":"error in","description":"","terminal_uid":"101"},"type":"Error"}],"kind":"subvi","name":"Simple Error Handler.vi","outputs":[{"net":{"description":"","node":"130","terminal":"error?"},"read":true,"type":"Boolean"},{"net":{"description":"","index":1,"node":"130","terminal":"code out"},"read":true,"type":"I32"},{"net":{"description":"","index":5,"node":"130","terminal":"source out"},"type":"String"},{"net":{"description":"","index":6,"node":"130","terminal":"error out"},"read":true,"type":"Error"},{"net":{"description":"","index":7,"node":"130","terminal":"message"},"type":"String"}],"qualified_name":"Simple Error Handler.vi","uid":"130"}]',
    },
    "status_selects_case": {
        "lvnet": r"""vi 'Err.vi' with (text-encoding="cp1252"):
  front-panel:
    pattern 4800
    in 'error in'#100@0 : Error with (class=Digital, terminal=#101)
    out 'result'#103@1 : I32 with (class=Digital, terminal=#104)
  block-diagram:
    function 'Unbundle By Name'#106 with (object=[@0], rows=[@1]):
      in 'input cluster'@0 : Error = front-panel::'error in'
      out 'status'@1 : Boolean
    case-structure#111:
      in selector : Boolean = 'Unbundle By Name'#106::'status'
      tunnel out0 : I32
      case False:
        case-structure#111::out0 with (constant=#124) = 1
      case True:
        case-structure#111::out0 with (constant=#126) = 100
    front-panel::'result' = case-structure#111::out0""",
        "terse": r"""vi 'Err.vi':
  front-panel:
    in 'error in'@0 : Error
    out 'result'@1 : I32
  block-diagram:
    function 'Unbundle By Name'#106:
      in 'input cluster' : Error = front-panel::'error in'
      out 'status' : Boolean
    case-structure#111:
      in selector : Boolean = 'Unbundle By Name'#106::'status'
      tunnel out0 : I32
      case False:
        case-structure#111::out0 = 1
      case True:
        case-structure#111::out0 = 100
    front-panel::'result' = case-structure#111::out0""",
        "describe": r"""# Err.vi

  err(error in: Error) -> result: I32

## Properties
  lock_state: unlocked

## Inputs
  error in: Error

## Outputs
  result: I32

## Control Flow
  Case structure (2 frames, gated on Unbundle By Name.status)

## Operations
Unbundle By Name
Case Structure (2 frames)
  Frame "False":
    (unnamed): I32 = 1
  Frame "True":
    (unnamed): I32 = 100""",
        "json": '[{"inputs":[{"name":"input cluster","net":{"control":"error in","description":"","terminal_uid":"101"},"type":"Error"}],"kind":"function","name":"Unbundle By Name","object_terminals":[0],"outputs":[{"net":{"description":"","index":1,"node":"106","terminal":"status"},"read":true,"type":"Boolean"}],"qualified_name":"Unbundle By Name","row_terminals":[1],"uid":"106"},{"disable_kind":"diagram","frames":[{"matches":[false],"passthrough":true},{"matches":[true],"passthrough":true}],"kind":"case","outputs":[{"cases":[{"source":{"constant":"124","description":"","type":"I32","value":1}},{"position":1,"source":{"constant":"126","description":"","type":"I32","value":100}}],"kind":"case-output-tunnel","net":{"description":"","kind":"case output tunnel","structure":"111"},"selector":{"description":"","index":1,"node":"106","terminal":"status"}}],"sequence_is_flat":true,"settings":{"kind":"case"},"terminals":[{"declared":{"type":"Boolean"},"depth":1,"direction":"in","net":{"description":"","kind":"case selector terminal","structure":"111"},"source":{"description":"","index":1,"node":"106","terminal":"status"}},{"declared":{"type":"I32"},"depth":1,"direction":"out","net":{"description":"","kind":"case output tunnel","structure":"111"}}],"uid":"111"}]',
    },
    "subvi_call": {
        "lvnet": r"""vi 'Err.vi' with (text-encoding="cp1252"):
  uses:
    subvi 'Step A.vi' with (path="./Step A.vi")
      in 'x'@0 : I32 required
      in 'error in'@1 : Error
      out 'r'@2 : I32
      out 'error out'@3 : Error
  front-panel:
    pattern 4800
    in 'x'#100@0 : I32 required with (class=Digital, terminal=#101)
    in 'error in'#103@1 : Error with (class=Digital, terminal=#104)
    out 'result'#106@2 : I32 with (class=Digital, terminal=#107)
    out 'error out'#109@3 : Error with (class=Digital, terminal=#110)
  block-diagram:
    subvi 'Step A.vi'#120:
      in 'x'@0 : I32 = front-panel::'x'
      in 'error in'@1 : Error = front-panel::'error in'
      out 'r'@2 : I32
      out 'error out'@3 : Error
    front-panel::'result' = 'Step A.vi'#120::'r'
    front-panel::'error out' = 'Step A.vi'#120::'error out'""",
        "terse": r"""vi 'Err.vi':
  uses:
    subvi 'Step A.vi' with (path="./Step A.vi")
  front-panel:
    in 'x'@0 : I32 required
    in 'error in'@1 : Error
    out 'result'@2 : I32
    out 'error out'@3 : Error
  block-diagram:
    subvi 'Step A.vi'#120:
      in 'x' : I32 = front-panel::'x'
      in 'error in' : Error = front-panel::'error in'
      out 'r' : I32
      out 'error out' : Error
    front-panel::'result' = 'Step A.vi'#120::'r'
    front-panel::'error out' = 'Step A.vi'#120::'error out'""",
        "describe": r"""# Err.vi

  err(x: I32, error in: Error) -> result: I32, error out: Error

## Properties
  lock_state: unlocked

## Inputs
  x: I32 (required)
  error in: Error

## Outputs
  result: I32
  error out: Error

## Dependencies
  Step A.vi: (x: I32, error in: Error) -> (r: I32, error out: Error)

## Operations
Step A.vi(x, error in) -> r, error out""",
        "json": '[{"inputs":[{"name":"x","net":{"control":"x","description":"","terminal_uid":"101"},"type":"I32"},{"index":1,"name":"error in","net":{"control":"error in","description":"","terminal_uid":"104"},"type":"Error"}],"kind":"subvi","name":"Step A.vi","outputs":[{"net":{"description":"","index":2,"node":"120","terminal":"r"},"read":true,"type":"I32"},{"net":{"description":"","index":3,"node":"120","terminal":"error out"},"read":true,"type":"Error"}],"qualified_name":"Step A.vi","uid":"120"}]',
    },
    "subvi_chain": {
        "lvnet": r"""vi 'Err.vi' with (text-encoding="cp1252"):
  uses:
    subvi 'Step A.vi' with (path="./Step A.vi")
      in 'x'@0 : I32 required
      in 'error in'@1 : Error
      out 'r'@2 : I32
      out 'error out'@3 : Error
    subvi 'Step B.vi' with (path="./Step B.vi")
      in 'x'@0 : I32 required
      in 'error in'@1 : Error
      out 'r'@2 : I32
      out 'error out'@3 : Error
  front-panel:
    pattern 4800
    in 'x'#100@0 : I32 required with (class=Digital, terminal=#101)
    in 'error in'#103@1 : Error with (class=Digital, terminal=#104)
    out 'result'#106@2 : I32 with (class=Digital, terminal=#107)
    out 'error out'#109@3 : Error with (class=Digital, terminal=#110)
  block-diagram:
    subvi 'Step A.vi'#120:
      in 'x'@0 : I32 = front-panel::'x'
      in 'error in'@1 : Error = front-panel::'error in'
      out 'r'@2 : I32
      out 'error out'@3 : Error
    subvi 'Step B.vi'#129:
      in 'x'@0 : I32 = 'Step A.vi'#120::'r'
      in 'error in'@1 : Error = 'Step A.vi'#120::'error out'
      out 'r'@2 : I32
      out 'error out'@3 : Error
    front-panel::'result' = 'Step B.vi'#129::'r'
    front-panel::'error out' = 'Step B.vi'#129::'error out'""",
        "terse": r"""vi 'Err.vi':
  uses:
    subvi 'Step A.vi' with (path="./Step A.vi")
    subvi 'Step B.vi' with (path="./Step B.vi")
  front-panel:
    in 'x'@0 : I32 required
    in 'error in'@1 : Error
    out 'result'@2 : I32
    out 'error out'@3 : Error
  block-diagram:
    subvi 'Step A.vi'#120:
      in 'x' : I32 = front-panel::'x'
      in 'error in' : Error = front-panel::'error in'
      out 'r' : I32
      out 'error out' : Error
    subvi 'Step B.vi'#129:
      in 'x' : I32 = 'Step A.vi'#120::'r'
      in 'error in' : Error = 'Step A.vi'#120::'error out'
      out 'r' : I32
      out 'error out' : Error
    front-panel::'result' = 'Step B.vi'#129::'r'
    front-panel::'error out' = 'Step B.vi'#129::'error out'""",
        "describe": r"""# Err.vi

  err(x: I32, error in: Error) -> result: I32, error out: Error

## Properties
  lock_state: unlocked

## Inputs
  x: I32 (required)
  error in: Error

## Outputs
  result: I32
  error out: Error

## Dependencies
  Step A.vi: (x: I32, error in: Error) -> (r: I32, error out: Error)
  Step B.vi: (x: I32, error in: Error) -> (r: I32, error out: Error)

## Operations
Step A.vi(x, error in) -> r, error out
Step B.vi(x, error in) -> r, error out""",
        "json": '[{"inputs":[{"name":"x","net":{"control":"x","description":"","terminal_uid":"101"},"type":"I32"},{"index":1,"name":"error in","net":{"control":"error in","description":"","terminal_uid":"104"},"type":"Error"}],"kind":"subvi","name":"Step A.vi","outputs":[{"net":{"description":"","index":2,"node":"120","terminal":"r"},"read":true,"type":"I32"},{"net":{"description":"","index":3,"node":"120","terminal":"error out"},"read":true,"type":"Error"}],"qualified_name":"Step A.vi","uid":"120"},{"inputs":[{"name":"x","net":{"description":"","index":2,"node":"120","terminal":"r"},"type":"I32"},{"index":1,"name":"error in","net":{"description":"","index":3,"node":"120","terminal":"error out"},"type":"Error"}],"kind":"subvi","name":"Step B.vi","outputs":[{"net":{"description":"","index":2,"node":"129","terminal":"r"},"read":true,"type":"I32"},{"net":{"description":"","index":3,"node":"129","terminal":"error out"},"read":true,"type":"Error"}],"qualified_name":"Step B.vi","uid":"129"}]',
    },
    "unbundle_error": {
        "lvnet": r"""vi 'Err.vi' with (text-encoding="cp1252"):
  front-panel:
    pattern 4800
    in 'error in'#100@0 : Error with (class=Digital, terminal=#101)
    out 'failed'#103@1 : Boolean with (class=Digital, mechanical-action=?, terminal=#104)
    out 'code'#106@2 : I32 with (class=Digital, terminal=#107)
  block-diagram:
    function 'Unbundle By Name'#109 with (object=[@0], rows=[@1, @2]):
      in 'input cluster'@0 : Error = front-panel::'error in'
      out 'status'@1 : Boolean
      out 'code'@2 : I32
    front-panel::'failed' = 'Unbundle By Name'#109::'status'
    front-panel::'code' = 'Unbundle By Name'#109::'code'""",
        "terse": r"""vi 'Err.vi':
  front-panel:
    in 'error in'@0 : Error
    out 'failed'@1 : Boolean with (mechanical-action=?)
    out 'code'@2 : I32
  block-diagram:
    function 'Unbundle By Name'#109:
      in 'input cluster' : Error = front-panel::'error in'
      out 'status' : Boolean
      out 'code' : I32
    front-panel::'failed' = 'Unbundle By Name'#109::'status'
    front-panel::'code' = 'Unbundle By Name'#109::'code'""",
        "describe": r"""# Err.vi

  err(error in: Error) -> failed: TF, code: I32

## Properties
  lock_state: unlocked

## Inputs
  error in: Error

## Outputs
  failed: TF
  code: I32

## Operations
Unbundle By Name""",
        "json": '[{"inputs":[{"name":"input cluster","net":{"control":"error in","description":"","terminal_uid":"101"},"type":"Error"}],"kind":"function","name":"Unbundle By Name","object_terminals":[0],"outputs":[{"net":{"description":"","index":1,"node":"109","terminal":"status"},"read":true,"type":"Boolean"},{"net":{"description":"","index":2,"node":"109","terminal":"code"},"read":true,"type":"I32"}],"qualified_name":"Unbundle By Name","row_terminals":[1,2],"uid":"109"}]',
    },
    "unwired_error_in": {
        "lvnet": r"""vi 'Err.vi' with (text-encoding="cp1252"):
  uses:
    subvi 'Step A.vi' with (path="./Step A.vi")
      in 'x'@0 : I32 required
      in 'error in'@1 : Error
      out 'r'@2 : I32
      out 'error out'@3 : Error
    subvi 'Step B.vi' with (path="./Step B.vi")
      in 'x'@0 : I32 required
      in 'error in'@1 : Error
      out 'r'@2 : I32
      out 'error out'@3 : Error
  front-panel:
    pattern 4800
    in 'x'#100@0 : I32 required with (class=Digital, terminal=#101)
    in 'error in'#103@1 : Error with (class=Digital, terminal=#104)
    out 'result'#106@2 : I32 with (class=Digital, terminal=#107)
    out 'error out'#109@3 : Error with (class=Digital, terminal=#110)
  block-diagram:
    subvi 'Step A.vi'#120:
      in 'x'@0 : I32 = front-panel::'x'
      in 'error in'@1 : Error = front-panel::'error in'
      out 'r'@2 : I32
      out 'error out'@3 : Error
    subvi 'Step B.vi'#129:
      in 'x'@0 : I32 = 'Step A.vi'#120::'r'
      in 'error in'@1 : Error unwired
      out 'r'@2 : I32
      out 'error out'@3 : Error
    front-panel::'result' = 'Step B.vi'#129::'r'
    front-panel::'error out' = 'Step B.vi'#129::'error out'""",
        "terse": r"""vi 'Err.vi':
  uses:
    subvi 'Step A.vi' with (path="./Step A.vi")
    subvi 'Step B.vi' with (path="./Step B.vi")
  front-panel:
    in 'x'@0 : I32 required
    in 'error in'@1 : Error
    out 'result'@2 : I32
    out 'error out'@3 : Error
  block-diagram:
    subvi 'Step A.vi'#120:
      in 'x' : I32 = front-panel::'x'
      in 'error in' : Error = front-panel::'error in'
      out 'r' : I32
      out 'error out' : Error
    subvi 'Step B.vi'#129:
      in 'x' : I32 = 'Step A.vi'#120::'r'
      in 'error in' : Error unwired
      out 'r' : I32
      out 'error out' : Error
    front-panel::'result' = 'Step B.vi'#129::'r'
    front-panel::'error out' = 'Step B.vi'#129::'error out'""",
        "describe": r"""# Err.vi

  err(x: I32, error in: Error) -> result: I32, error out: Error

## Properties
  lock_state: unlocked

## Inputs
  x: I32 (required)
  error in: Error

## Outputs
  result: I32
  error out: Error

## Dependencies
  Step A.vi: (x: I32, error in: Error) -> (r: I32, error out: Error)
  Step B.vi: (x: I32, error in: Error) -> (r: I32, error out: Error)

## Operations
Step A.vi(x, error in) -> r, error out
Step B.vi(x, error in) -> r, error out""",
        "json": '[{"inputs":[{"name":"x","net":{"control":"x","description":"","terminal_uid":"101"},"type":"I32"},{"index":1,"name":"error in","net":{"control":"error in","description":"","terminal_uid":"104"},"type":"Error"}],"kind":"subvi","name":"Step A.vi","outputs":[{"net":{"description":"","index":2,"node":"120","terminal":"r"},"read":true,"type":"I32"},{"net":{"description":"","index":3,"node":"120","terminal":"error out"},"type":"Error"}],"qualified_name":"Step A.vi","uid":"120"},{"inputs":[{"name":"x","net":{"description":"","index":2,"node":"120","terminal":"r"},"type":"I32"},{"default":{"kind":"value","type":"Error","value":{"source":""}},"index":1,"name":"error in","type":"Error"}],"kind":"subvi","name":"Step B.vi","outputs":[{"net":{"description":"","index":2,"node":"129","terminal":"r"},"read":true,"type":"I32"},{"net":{"description":"","index":3,"node":"129","terminal":"error out"},"read":true,"type":"Error"}],"qualified_name":"Step B.vi","uid":"129"}]',
    },
    "vi_error_in_required": {
        "lvnet": r"""vi 'Err.vi' with (text-encoding="cp1252"):
  front-panel:
    pattern 4800
    in 'x'#100@0 : I32 required with (class=Digital, terminal=#101)
    in 'error in'#103@1 : Error required with (class=Digital, terminal=#104)
    out 'result'#106@2 : I32 with (class=Digital, terminal=#107)
    out 'error out'#109@3 : Error with (class=Digital, terminal=#110)
  block-diagram:
    function 'Increment'#116 with (primitive-id=1057):
      out 'x+1'@0 : I32
      in 'x'@1 : I32 = front-panel::'x'
    front-panel::'result' = 'Increment'#116::'x+1'
    front-panel::'error out' = front-panel::'error in'""",
        "terse": r"""vi 'Err.vi':
  front-panel:
    in 'x'@0 : I32 required
    in 'error in'@1 : Error required
    out 'result'@2 : I32
    out 'error out'@3 : Error
  block-diagram:
    function 'Increment'#116:
      out 'x+1' : I32
      in 'x' : I32 = front-panel::'x'
    front-panel::'result' = 'Increment'#116::'x+1'
    front-panel::'error out' = front-panel::'error in'""",
        "describe": r"""# Err.vi

  err(x: I32, error in: Error) -> result: I32, error out: Error

## Properties
  lock_state: unlocked

## Inputs
  x: I32 (required)
  error in: Error (required)

## Outputs
  result: I32
  error out: Error

## Operations
Increment [prim 1057]""",
        "json": '[{"inputs":[{"index":1,"name":"x","net":{"control":"x","description":"","terminal_uid":"101"},"type":"I32"}],"kind":"function","name":"Increment","outputs":[{"net":{"description":"","node":"116","terminal":"x+1"},"read":true,"type":"I32"}],"primitive_id":1057,"qualified_name":"Increment","uid":"116"}]',
    },
    "vi_error_terminals": {
        "lvnet": r"""vi 'Err.vi' with (text-encoding="cp1252"):
  front-panel:
    pattern 4800
    in 'x'#100@0 : I32 required with (class=Digital, terminal=#101)
    in 'error in'#103@1 : Error with (class=Digital, terminal=#104)
    out 'result'#106@2 : I32 with (class=Digital, terminal=#107)
    out 'error out'#109@3 : Error with (class=Digital, terminal=#110)
  block-diagram:
    function 'Increment'#116 with (primitive-id=1057):
      out 'x+1'@0 : I32
      in 'x'@1 : I32 = front-panel::'x'
    front-panel::'result' = 'Increment'#116::'x+1'
    front-panel::'error out' = front-panel::'error in'""",
        "terse": r"""vi 'Err.vi':
  front-panel:
    in 'x'@0 : I32 required
    in 'error in'@1 : Error
    out 'result'@2 : I32
    out 'error out'@3 : Error
  block-diagram:
    function 'Increment'#116:
      out 'x+1' : I32
      in 'x' : I32 = front-panel::'x'
    front-panel::'result' = 'Increment'#116::'x+1'
    front-panel::'error out' = front-panel::'error in'""",
        "describe": r"""# Err.vi

  err(x: I32, error in: Error) -> result: I32, error out: Error

## Properties
  lock_state: unlocked

## Inputs
  x: I32 (required)
  error in: Error

## Outputs
  result: I32
  error out: Error

## Operations
Increment [prim 1057]""",
        "json": '[{"inputs":[{"index":1,"name":"x","net":{"control":"x","description":"","terminal_uid":"101"},"type":"I32"}],"kind":"function","name":"Increment","outputs":[{"net":{"description":"","node":"116","terminal":"x+1"},"read":true,"type":"I32"}],"primitive_id":1057,"qualified_name":"Increment","uid":"116"}]',
    },
}
