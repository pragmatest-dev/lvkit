"""The text the views print for each construct of ``test_errors_as_values.py``.

Captured from the views as they are; they already show errors faithfully and do
not change in the errors-as-values work."""

from __future__ import annotations

# ruff: noqa: E501

EXPECTED: dict[str, dict[str, str]] = {
    "bundle_error": {
        "lvnet": r"""vi 'Err.vi':
  front-panel:
    pattern 4800
    in 'status'@0 : Boolean required with (class=Digital, mechanical-action=?, front-panel-uid=#100, block-diagram-uid=#101) ; default ?
    in 'code'@1 : I32 required with (class=Digital, front-panel-uid=#103, block-diagram-uid=#104) ; default ?
    in 'source'@2 : String required with (class=Digital, front-panel-uid=#106, block-diagram-uid=#107) ; default ?
    out 'error out'@3 : Error with (class=Digital, front-panel-uid=#109, block-diagram-uid=#110)
  block-diagram:
    function 'Bundle By Name'#112:
      out 'output cluster' : Error
      in 'input cluster' : Error with (constant=#122) = Error()
      in 'status'@2 : Boolean = front-panel::'status'
      in 'code'@3 : I32 = front-panel::'code'
      in 'source'@4 : String = front-panel::'source'
    front-panel::'error out' = 'Bundle By Name'#112::'output cluster'""",
        "terse": r"""vi 'Err.vi':
  front-panel:
    in 'status'@0 : Boolean required with (mechanical-action=?) ; default ?
    in 'code'@1 : I32 required ; default ?
    in 'source'@2 : String required ; default ?
    out 'error out'@3 : Error
  block-diagram:
    function 'Bundle By Name'#112:
      out 'output cluster' : Error
      in 'input cluster' : Error = Error()
      in 'status'@2 : Boolean = front-panel::'status'
      in 'code'@3 : I32 = front-panel::'code'
      in 'source'@4 : String = front-panel::'source'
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
        "json": '[{"inputs":[{"net":{"bare":"Error()","terminal":"Error()"},"terminal":"input cluster"},{"net":{"bare":"status","terminal":"status"},"terminal":"status"},{"net":{"bare":"code","terminal":"code"},"terminal":"code"},{"net":{"bare":"source","terminal":"source"},"terminal":"source"}],"kind":"instance","name":"Bundle By Name","outputs":[{"bare":"output cluster","node":"Bundle By Name","terminal":"output cluster"}],"qualified_name":"Bundle By Name","uid":"112"}]',
    },
    "catalog_node_runs_despite_error": {
        "lvnet": r"""vi 'Err.vi':
  front-panel:
    pattern 4800
    in 'file'@0 : ByteStreamFileRefnum required with (class=Digital, front-panel-uid=#100, block-diagram-uid=#101)
    in 'error in'@1 : Error with (class=Digital, front-panel-uid=#103, block-diagram-uid=#104)
    out 'path'@2 : Path with (class=Digital, front-panel-uid=#106, block-diagram-uid=#107) ; default ?
    out 'error out'@3 : Error with (class=Digital, front-panel-uid=#109, block-diagram-uid=#110)
  block-diagram:
    function 'Close File'#120 with (primitive-id=8052):
      out 'error out' : Error
      out 'path'@3 : Path
      in 'error in' : Error = front-panel::'error in'
      in 'refnum'@7 : ByteStreamFileRefnum = front-panel::'file'
    front-panel::'path' = 'Close File'#120::'path'@3
    front-panel::'error out' = 'Close File'#120::'error out'""",
        "terse": r"""vi 'Err.vi':
  front-panel:
    in 'file'@0 : ByteStreamFileRefnum required
    in 'error in'@1 : Error
    out 'path'@2 : Path ; default ?
    out 'error out'@3 : Error
  block-diagram:
    function 'Close File'#120:
      out 'error out' : Error
      out 'path'@3 : Path
      in 'error in' : Error = front-panel::'error in'
      in 'refnum'@7 : ByteStreamFileRefnum = front-panel::'file'
    front-panel::'path' = 'Close File'#120::'path'@3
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
        "json": '[{"inputs":[{"net":{"bare":"error in","terminal":"error in"},"terminal":"error in"},{"net":{"bare":"file","terminal":"file"},"terminal":"refnum"}],"kind":"instance","name":"Close File","outputs":[{"bare":"error out","node":"Close File","terminal":"error out"},{"bare":"path","node":"Close File","terminal":"path"}],"qualified_name":"Close File","settings":{"primitive-id":8052},"uid":"120"}]',
    },
    "catalog_node_skips": {
        "lvnet": r"""vi 'Err.vi':
  front-panel:
    pattern 4800
    in 'file'@0 : ByteStreamFileRefnum required with (class=Digital, front-panel-uid=#100, block-diagram-uid=#101)
    in 'error in'@1 : Error with (class=Digital, front-panel-uid=#103, block-diagram-uid=#104)
    out 'size'@2 : I64 with (class=Digital, front-panel-uid=#106, block-diagram-uid=#107) ; default ?
    out 'error out'@3 : Error with (class=Digital, front-panel-uid=#109, block-diagram-uid=#110)
  block-diagram:
    function 'Get File Size'#122 with (primitive-id=8063):
      out 'error out' : Error
      out 'size (in bytes)'@2 : I64
      out 'refnum out' : ByteStreamFileRefnum
      in 'error in' : Error = front-panel::'error in'
      in 'file'@7 : ByteStreamFileRefnum = front-panel::'file'
    front-panel::'size' = 'Get File Size'#122::'size (in bytes)'@2
    front-panel::'error out' = 'Get File Size'#122::'error out'""",
        "terse": r"""vi 'Err.vi':
  front-panel:
    in 'file'@0 : ByteStreamFileRefnum required
    in 'error in'@1 : Error
    out 'size'@2 : I64 ; default ?
    out 'error out'@3 : Error
  block-diagram:
    function 'Get File Size'#122:
      out 'error out' : Error
      out 'size (in bytes)'@2 : I64
      out 'refnum out' : ByteStreamFileRefnum
      in 'error in' : Error = front-panel::'error in'
      in 'file'@7 : ByteStreamFileRefnum = front-panel::'file'
    front-panel::'size' = 'Get File Size'#122::'size (in bytes)'@2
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
        "json": '[{"inputs":[{"net":{"bare":"error in","terminal":"error in"},"terminal":"error in"},{"net":{"bare":"file","terminal":"file"},"terminal":"file"}],"kind":"instance","name":"Get File Size","outputs":[{"bare":"error out","node":"Get File Size","terminal":"error out"},{"bare":"size (in bytes)","node":"Get File Size","terminal":"size (in bytes)"},{"bare":"refnum out","node":"Get File Size","terminal":"refnum out"}],"qualified_name":"Get File Size","settings":{"primitive-id":8063},"uid":"122"}]',
    },
    "clear_errors": {
        "lvnet": r"""vi 'Err.vi':
  uses:
    subvi 'Clear Errors.vi' with (path="<vilib>/Utility/error.llb/Clear Errors.vi", missing=True)
    subvi 'Step A.vi' with (path="./Step A.vi")
      in 'x'@0 : I32 required with (class=Digital, front-panel-uid=#100, block-diagram-uid=#101) ; default ?
      in 'error in'@1 : Error with (class=Digital, front-panel-uid=#103, block-diagram-uid=#104)
      out 'r'@2 : I32 with (class=Digital, front-panel-uid=#106, block-diagram-uid=#107) ; default ?
      out 'error out'@3 : Error with (class=Digital, front-panel-uid=#109, block-diagram-uid=#110)
    subvi 'Step B.vi' with (path="./Step B.vi")
      in 'x'@0 : I32 required with (class=Digital, front-panel-uid=#100, block-diagram-uid=#101) ; default ?
      in 'error in'@1 : Error with (class=Digital, front-panel-uid=#103, block-diagram-uid=#104)
      out 'r'@2 : I32 with (class=Digital, front-panel-uid=#106, block-diagram-uid=#107) ; default ?
      out 'error out'@3 : Error with (class=Digital, front-panel-uid=#109, block-diagram-uid=#110)
  front-panel:
    pattern 4800
    in 'x'@0 : I32 required with (class=Digital, front-panel-uid=#100, block-diagram-uid=#101) ; default ?
    in 'error in'@1 : Error with (class=Digital, front-panel-uid=#103, block-diagram-uid=#104)
    out 'result'@2 : I32 with (class=Digital, front-panel-uid=#106, block-diagram-uid=#107) ; default ?
    out 'error out'@3 : Error with (class=Digital, front-panel-uid=#109, block-diagram-uid=#110)
  block-diagram:
    subvi 'Step A.vi'#120:
      in 'x' : I32 = front-panel::'x'
      in 'error in' : Error = front-panel::'error in'
      out 'r' : I32
      out 'error out' : Error
    subvi 'Clear Errors.vi'#138:
      out 'error out' : Error
      out 'specific error cleared?'@3 : Boolean
      in 'error in (no error)' : Error = 'Step A.vi'#120::'error out'
      in 'specific error code to clear (0: all)'@7 : I32 unwired
    subvi 'Step B.vi'#129:
      in 'x' : I32 = front-panel::'x'
      in 'error in' : Error = 'Clear Errors.vi'#138::'error out'
      out 'r' : I32
      out 'error out' : Error
    front-panel::'result' = 'Step B.vi'#129::'r'
    front-panel::'error out' = 'Step B.vi'#129::'error out'""",
        "terse": r"""vi 'Err.vi':
  uses:
    subvi 'Clear Errors.vi' with (path="<vilib>/Utility/error.llb/Clear Errors.vi")
    subvi 'Step A.vi' with (path="./Step A.vi")
    subvi 'Step B.vi' with (path="./Step B.vi")
  front-panel:
    in 'x'@0 : I32 required ; default ?
    in 'error in'@1 : Error
    out 'result'@2 : I32 ; default ?
    out 'error out'@3 : Error
  block-diagram:
    subvi 'Step A.vi'#120:
      in 'x' : I32 = front-panel::'x'
      in 'error in' : Error = front-panel::'error in'
      out 'r' : I32
      out 'error out' : Error
    subvi 'Clear Errors.vi'#138:
      out 'error out' : Error
      out 'specific error cleared?'@3 : Boolean
      in 'error in (no error)' : Error = 'Step A.vi'#120::'error out'
      in 'specific error code to clear (0: all)'@7 : I32 unwired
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
        "json": '[{"inputs":[{"net":{"bare":"x","terminal":"x"},"terminal":"x"},{"net":{"bare":"error in","terminal":"error in"},"terminal":"error in"}],"kind":"instance","name":"Step A.vi","outputs":[{"bare":"r","node":"Step A.vi","terminal":"r"},{"bare":"error out","node":"Step A.vi","terminal":"error out"}],"qualified_name":"Step A.vi","uid":"120"},{"inputs":[{"net":{"bare":"error out","node":"Step A.vi","terminal":"error out"},"terminal":"error in (no error)"}],"kind":"instance","name":"Clear Errors.vi","outputs":[{"bare":"error out","node":"Clear Errors.vi","terminal":"error out"},{"bare":"specific error cleared?","node":"Clear Errors.vi","terminal":"specific error cleared?"}],"qualified_name":"Clear Errors.vi","uid":"138"},{"inputs":[{"net":{"bare":"x","terminal":"x"},"terminal":"x"},{"net":{"bare":"error out","node":"Clear Errors.vi","terminal":"error out"},"terminal":"error in"}],"kind":"instance","name":"Step B.vi","outputs":[{"bare":"r","node":"Step B.vi","terminal":"r"},{"bare":"error out","node":"Step B.vi","terminal":"error out"}],"qualified_name":"Step B.vi","uid":"129"}]',
    },
    "clear_errors_code": {
        "lvnet": r"""vi 'Err.vi':
  uses:
    subvi 'Clear Errors.vi' with (path="<vilib>/Utility/error.llb/Clear Errors.vi", missing=True)
    subvi 'Step A.vi' with (path="./Step A.vi")
      in 'x'@0 : I32 required with (class=Digital, front-panel-uid=#100, block-diagram-uid=#101) ; default ?
      in 'error in'@1 : Error with (class=Digital, front-panel-uid=#103, block-diagram-uid=#104)
      out 'r'@2 : I32 with (class=Digital, front-panel-uid=#106, block-diagram-uid=#107) ; default ?
      out 'error out'@3 : Error with (class=Digital, front-panel-uid=#109, block-diagram-uid=#110)
    subvi 'Step B.vi' with (path="./Step B.vi")
      in 'x'@0 : I32 required with (class=Digital, front-panel-uid=#100, block-diagram-uid=#101) ; default ?
      in 'error in'@1 : Error with (class=Digital, front-panel-uid=#103, block-diagram-uid=#104)
      out 'r'@2 : I32 with (class=Digital, front-panel-uid=#106, block-diagram-uid=#107) ; default ?
      out 'error out'@3 : Error with (class=Digital, front-panel-uid=#109, block-diagram-uid=#110)
  front-panel:
    pattern 4800
    in 'x'@0 : I32 required with (class=Digital, front-panel-uid=#100, block-diagram-uid=#101) ; default ?
    in 'error in'@1 : Error with (class=Digital, front-panel-uid=#103, block-diagram-uid=#104)
    out 'result'@2 : I32 with (class=Digital, front-panel-uid=#106, block-diagram-uid=#107) ; default ?
    out 'error out'@3 : Error with (class=Digital, front-panel-uid=#109, block-diagram-uid=#110)
  block-diagram:
    subvi 'Step A.vi'#120:
      in 'x' : I32 = front-panel::'x'
      in 'error in' : Error = front-panel::'error in'
      out 'r' : I32
      out 'error out' : Error
    subvi 'Clear Errors.vi'#138:
      out 'error out' : Error
      out 'specific error cleared?'@3 : Boolean
      in 'error in (no error)' : Error = 'Step A.vi'#120::'error out'
      in 'specific error code to clear (0: all)'@7 : I32 with (constant=#143) = 7
    subvi 'Step B.vi'#129:
      in 'x' : I32 = front-panel::'x'
      in 'error in' : Error = 'Clear Errors.vi'#138::'error out'
      out 'r' : I32
      out 'error out' : Error
    front-panel::'result' = 'Step B.vi'#129::'r'
    front-panel::'error out' = 'Step B.vi'#129::'error out'""",
        "terse": r"""vi 'Err.vi':
  uses:
    subvi 'Clear Errors.vi' with (path="<vilib>/Utility/error.llb/Clear Errors.vi")
    subvi 'Step A.vi' with (path="./Step A.vi")
    subvi 'Step B.vi' with (path="./Step B.vi")
  front-panel:
    in 'x'@0 : I32 required ; default ?
    in 'error in'@1 : Error
    out 'result'@2 : I32 ; default ?
    out 'error out'@3 : Error
  block-diagram:
    subvi 'Step A.vi'#120:
      in 'x' : I32 = front-panel::'x'
      in 'error in' : Error = front-panel::'error in'
      out 'r' : I32
      out 'error out' : Error
    subvi 'Clear Errors.vi'#138:
      out 'error out' : Error
      out 'specific error cleared?'@3 : Boolean
      in 'error in (no error)' : Error = 'Step A.vi'#120::'error out'
      in 'specific error code to clear (0: all)'@7 : I32 = 7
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
        "json": '[{"inputs":[{"net":{"bare":"x","terminal":"x"},"terminal":"x"},{"net":{"bare":"error in","terminal":"error in"},"terminal":"error in"}],"kind":"instance","name":"Step A.vi","outputs":[{"bare":"r","node":"Step A.vi","terminal":"r"},{"bare":"error out","node":"Step A.vi","terminal":"error out"}],"qualified_name":"Step A.vi","uid":"120"},{"inputs":[{"net":{"bare":"error out","node":"Step A.vi","terminal":"error out"},"terminal":"error in (no error)"},{"net":{"bare":"7","terminal":"7"},"terminal":"specific error code to clear (0: all)"}],"kind":"instance","name":"Clear Errors.vi","outputs":[{"bare":"error out","node":"Clear Errors.vi","terminal":"error out"},{"bare":"specific error cleared?","node":"Clear Errors.vi","terminal":"specific error cleared?"}],"qualified_name":"Clear Errors.vi","uid":"138"},{"inputs":[{"net":{"bare":"x","terminal":"x"},"terminal":"x"},{"net":{"bare":"error out","node":"Clear Errors.vi","terminal":"error out"},"terminal":"error in"}],"kind":"instance","name":"Step B.vi","outputs":[{"bare":"r","node":"Step B.vi","terminal":"r"},{"bare":"error out","node":"Step B.vi","terminal":"error out"}],"qualified_name":"Step B.vi","uid":"129"}]',
    },
    "error_case_codes": {
        "lvnet": r"""vi 'Err.vi':
  uses:
    subvi 'Step A.vi' with (path="./Step A.vi")
      in 'x'@0 : I32 required with (class=Digital, front-panel-uid=#100, block-diagram-uid=#101) ; default ?
      in 'error in'@1 : Error with (class=Digital, front-panel-uid=#103, block-diagram-uid=#104)
      out 'r'@2 : I32 with (class=Digital, front-panel-uid=#106, block-diagram-uid=#107) ; default ?
      out 'error out'@3 : Error with (class=Digital, front-panel-uid=#109, block-diagram-uid=#110)
  front-panel:
    pattern 4800
    in 'x'@0 : I32 required with (class=Digital, front-panel-uid=#100, block-diagram-uid=#101) ; default ?
    in 'error in'@1 : Error with (class=Digital, front-panel-uid=#103, block-diagram-uid=#104)
    out 'result'@2 : I32 with (class=Digital, front-panel-uid=#106, block-diagram-uid=#107) ; default ?
    out 'error out'@3 : Error with (class=Digital, front-panel-uid=#109, block-diagram-uid=#110)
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
    in 'x'@0 : I32 required ; default ?
    in 'error in'@1 : Error
    out 'result'@2 : I32 ; default ?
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
        "json": '[{"inputs":[{"net":{"bare":"x","terminal":"x"},"terminal":"x"},{"net":{"bare":"error in","terminal":"error in"},"terminal":"error in"}],"kind":"instance","name":"Step A.vi","outputs":[{"bare":"r","node":"Step A.vi","terminal":"r"},{"bare":"error out","node":"Step A.vi","terminal":"error out"}],"qualified_name":"Step A.vi","uid":"120"},{"frames":[{"label":"No Error","passthrough":true,"value":"no-error"},{"label":"Error 7","passthrough":true,"value":"7"},{"is_default":true,"label":"Default","passthrough":true,"value":""}],"kind":"scope","outputs":[{"cases":[{"frame":"no-error","source":{"bare":"1","terminal":"1"}},{"frame":"7","source":{"bare":"100","terminal":"100"}},{"frame":"default","source":{"bare":"200","terminal":"200"}}],"kind":"tunnel","net":"case-structure#121.out0","selector":{"bare":"error out","node":"Step A.vi","terminal":"error out"}}],"scope_kind":"case","terminals":[{"depth":1,"direction":"in","net":"case-structure#121.selector","source":{"bare":"error out","node":"Step A.vi","terminal":"error out"},"type":"Error"},{"depth":1,"direction":"out","net":"case-structure#121.out0","type":"I32"}],"uid":"121"}]',
    },
    "error_case_panel_fed": {
        "lvnet": r"""vi 'Err.vi':
  front-panel:
    pattern 4800
    in 'x'@0 : I32 required with (class=Digital, front-panel-uid=#100, block-diagram-uid=#101) ; default ?
    in 'error in'@1 : Error with (class=Digital, front-panel-uid=#103, block-diagram-uid=#104)
    out 'result'@2 : I32 with (class=Digital, front-panel-uid=#106, block-diagram-uid=#107) ; default ?
    out 'error out'@3 : Error with (class=Digital, front-panel-uid=#109, block-diagram-uid=#110)
  block-diagram:
    case-structure#112:
      in selector : Error = front-panel::'error in'
      tunnel in0 : I32 = front-panel::'x'
      tunnel out0 : I32
      case no-error:
        function 'Increment'#133 with (primitive-id=1057):
          out 'x+1' : I32
          in 'x' : I32 = case-structure#112::in0
        case-structure#112::out0 = 'Increment'#133::'x+1'
      case default:
        case-structure#112::out0 with (constant=#139) = 100
    front-panel::'result' = case-structure#112::out0
    front-panel::'error out' = front-panel::'error in'""",
        "terse": r"""vi 'Err.vi':
  front-panel:
    in 'x'@0 : I32 required ; default ?
    in 'error in'@1 : Error
    out 'result'@2 : I32 ; default ?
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
        "json": '[{"frames":[{"body":[{"inputs":[{"net":{"bare":"case-structure#112.in0","terminal":"case-structure#112.in0"},"terminal":"x"}],"kind":"instance","name":"Increment","outputs":[{"bare":"x+1","node":"Increment","terminal":"x+1"}],"qualified_name":"Increment","settings":{"primitive-id":1057},"uid":"133"}],"label":"No Error","passthrough":true,"value":"no-error"},{"is_default":true,"label":"Default","passthrough":true,"value":""}],"kind":"scope","outputs":[{"cases":[{"frame":"no-error","source":{"bare":"x+1","node":"Increment","terminal":"x+1"}},{"frame":"default","source":{"bare":"100","terminal":"100"}}],"kind":"tunnel","net":"case-structure#112.out0","selector":{"bare":"error in","terminal":"error in"}}],"scope_kind":"case","terminals":[{"depth":1,"direction":"in","net":"case-structure#112.selector","source":{"bare":"error in","terminal":"error in"},"type":"Error"},{"depth":1,"direction":"in","net":"case-structure#112.in0","source":{"bare":"x","terminal":"x"},"type":"I32"},{"depth":1,"direction":"out","net":"case-structure#112.out0","type":"I32"}],"uid":"112"}]',
    },
    "error_cluster_from_error_code": {
        "lvnet": r"""vi 'Err.vi':
  uses:
    subvi 'Error Cluster From Error Code.vi' with (path="<vilib>/Utility/error.llb/Error Cluster From Error Code.vi", missing=True)
  front-panel:
    pattern 4800
    in 'code'@0 : I32 required with (class=Digital, front-panel-uid=#100, block-diagram-uid=#101) ; default ?
    out 'error out'@1 : Error with (class=Digital, front-panel-uid=#103, block-diagram-uid=#104)
  block-diagram:
    subvi 'Error Cluster From Error Code.vi'#118:
      out 'error out' : Error
      in 'is warning? (False)'@4 : Boolean unwired
      in 'show call chain? (False)' : Boolean unwired
      in 'error in (no error)' : Error unwired
      in 'error message ("")'@8 : String unwired
      in 'error code (0)' : I32 = front-panel::'code'
    front-panel::'error out' = 'Error Cluster From Error Code.vi'#118::'error out'""",
        "terse": r"""vi 'Err.vi':
  uses:
    subvi 'Error Cluster From Error Code.vi' with (path="<vilib>/Utility/error.llb/Error Cluster From Error Code.vi")
  front-panel:
    in 'code'@0 : I32 required ; default ?
    out 'error out'@1 : Error
  block-diagram:
    subvi 'Error Cluster From Error Code.vi'#118:
      out 'error out' : Error
      in 'is warning? (False)'@4 : Boolean unwired
      in 'show call chain? (False)' : Boolean unwired
      in 'error in (no error)' : Error unwired
      in 'error message ("")'@8 : String unwired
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
        "json": '[{"inputs":[{"net":{"bare":"code","terminal":"code"},"terminal":"error code (0)"}],"kind":"instance","name":"Error Cluster From Error Code.vi","outputs":[{"bare":"error out","node":"Error Cluster From Error Code.vi","terminal":"error out"}],"qualified_name":"Error Cluster From Error Code.vi","uid":"118"}]',
    },
    "error_cluster_from_warning_code": {
        "lvnet": r"""vi 'Err.vi':
  uses:
    subvi 'Error Cluster From Error Code.vi' with (path="<vilib>/Utility/error.llb/Error Cluster From Error Code.vi", missing=True)
  front-panel:
    pattern 4800
    in 'code'@0 : I32 required with (class=Digital, front-panel-uid=#100, block-diagram-uid=#101) ; default ?
    out 'error out'@1 : Error with (class=Digital, front-panel-uid=#103, block-diagram-uid=#104)
  block-diagram:
    subvi 'Error Cluster From Error Code.vi'#118:
      out 'error out' : Error
      in 'is warning? (False)'@4 : Boolean with (constant=#120) = True
      in 'show call chain? (False)' : Boolean unwired
      in 'error in (no error)' : Error unwired
      in 'error message ("")'@8 : String unwired
      in 'error code (0)' : I32 = front-panel::'code'
    front-panel::'error out' = 'Error Cluster From Error Code.vi'#118::'error out'""",
        "terse": r"""vi 'Err.vi':
  uses:
    subvi 'Error Cluster From Error Code.vi' with (path="<vilib>/Utility/error.llb/Error Cluster From Error Code.vi")
  front-panel:
    in 'code'@0 : I32 required ; default ?
    out 'error out'@1 : Error
  block-diagram:
    subvi 'Error Cluster From Error Code.vi'#118:
      out 'error out' : Error
      in 'is warning? (False)'@4 : Boolean = True
      in 'show call chain? (False)' : Boolean unwired
      in 'error in (no error)' : Error unwired
      in 'error message ("")'@8 : String unwired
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
        "json": '[{"inputs":[{"net":{"bare":"True","terminal":"True"},"terminal":"is warning? (False)"},{"net":{"bare":"code","terminal":"code"},"terminal":"error code (0)"}],"kind":"instance","name":"Error Cluster From Error Code.vi","outputs":[{"bare":"error out","node":"Error Cluster From Error Code.vi","terminal":"error out"}],"qualified_name":"Error Cluster From Error Code.vi","uid":"118"}]',
    },
    "error_constant_error": {
        "lvnet": r"""vi 'Err.vi':
  front-panel:
    pattern 4800
    out 'error out'@0 : Error with (class=Digital, front-panel-uid=#100, block-diagram-uid=#101)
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
        "lvnet": r"""vi 'Err.vi':
  front-panel:
    pattern 4800
    out 'error out'@0 : Error with (class=Digital, front-panel-uid=#100, block-diagram-uid=#101)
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
        "lvnet": r"""vi 'Err.vi':
  front-panel:
    pattern 4800
    out 'error out'@0 : Error with (class=Digital, front-panel-uid=#100, block-diagram-uid=#101)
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
        "lvnet": r"""vi 'Err.vi':
  uses:
    subvi 'Step A.vi' with (path="./Step A.vi")
      in 'x'@0 : I32 required with (class=Digital, front-panel-uid=#100, block-diagram-uid=#101) ; default ?
      in 'error in'@1 : Error with (class=Digital, front-panel-uid=#103, block-diagram-uid=#104)
      out 'r'@2 : I32 with (class=Digital, front-panel-uid=#106, block-diagram-uid=#107) ; default ?
      out 'error out'@3 : Error with (class=Digital, front-panel-uid=#109, block-diagram-uid=#110)
  front-panel:
    pattern 4800
    in 'x'@0 : I32 required with (class=Digital, front-panel-uid=#100, block-diagram-uid=#101) ; default ?
    in 'error in'@1 : Error with (class=Digital, front-panel-uid=#103, block-diagram-uid=#104)
    out 'result'@2 : I32 with (class=Digital, front-panel-uid=#106, block-diagram-uid=#107) ; default ?
    out 'error out'@3 : Error with (class=Digital, front-panel-uid=#109, block-diagram-uid=#110)
    out 'saved' : Error with (class=Digital, front-panel-uid=#112, block-diagram-uid=#113)
  block-diagram:
    local-variable#115 : front-panel::'saved':
      in 'saved' : Error = front-panel::'error in'
    local-variable#118 : front-panel::'saved':
      out 'saved' : Error
    subvi 'Step A.vi'#129:
      in 'x' : I32 = front-panel::'x'
      in 'error in' : Error = local-variable#118::'saved'
      out 'r' : I32
      out 'error out' : Error
    front-panel::'result' = 'Step A.vi'#129::'r'
    front-panel::'error out' = 'Step A.vi'#129::'error out'""",
        "terse": r"""vi 'Err.vi':
  uses:
    subvi 'Step A.vi' with (path="./Step A.vi")
  front-panel:
    in 'x'@0 : I32 required ; default ?
    in 'error in'@1 : Error
    out 'result'@2 : I32 ; default ?
    out 'error out'@3 : Error
    out 'saved' : Error
  block-diagram:
    local-variable#115 : front-panel::'saved':
      in 'saved' : Error = front-panel::'error in'
    local-variable#118 : front-panel::'saved':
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
        "json": '[{"inputs":[{"net":{"bare":"error in","terminal":"error in"},"terminal":"saved"}],"kind":"instance","name":"saved","occurrence":1,"qualified_name":"saved","uid":"115"},{"kind":"instance","name":"saved","occurrence":2,"outputs":[{"bare":"saved","node":"saved","occurrence":2,"terminal":"saved"}],"qualified_name":"saved","uid":"118"},{"inputs":[{"net":{"bare":"x","terminal":"x"},"terminal":"x"},{"net":{"bare":"saved","node":"saved","occurrence":2,"terminal":"saved"},"terminal":"error in"}],"kind":"instance","name":"Step A.vi","outputs":[{"bare":"r","node":"Step A.vi","terminal":"r"},{"bare":"error out","node":"Step A.vi","terminal":"error out"}],"qualified_name":"Step A.vi","uid":"129"}]',
    },
    "error_loop_tunnel": {
        "lvnet": r"""vi 'Err.vi':
  uses:
    subvi 'Step A.vi' with (path="./Step A.vi")
      in 'x'@0 : I32 required with (class=Digital, front-panel-uid=#100, block-diagram-uid=#101) ; default ?
      in 'error in'@1 : Error with (class=Digital, front-panel-uid=#103, block-diagram-uid=#104)
      out 'r'@2 : I32 with (class=Digital, front-panel-uid=#106, block-diagram-uid=#107) ; default ?
      out 'error out'@3 : Error with (class=Digital, front-panel-uid=#109, block-diagram-uid=#110)
  front-panel:
    pattern 4800
    in 'x'@0 : I32 required with (class=Digital, front-panel-uid=#100, block-diagram-uid=#101) ; default ?
    in 'error in'@1 : Error with (class=Digital, front-panel-uid=#103, block-diagram-uid=#104)
    out 'result'@2 : I32 with (class=Digital, front-panel-uid=#106, block-diagram-uid=#107) ; default ?
    out 'error out'@3 : Error with (class=Digital, front-panel-uid=#109, block-diagram-uid=#110)
  block-diagram:
    for-loop#112:
      in N : I32 with (constant=#124) = 1
      tunnel in0 : Error = front-panel::'error in'
      tunnel out0 : Error
      subvi 'Step A.vi'#134:
        in 'x' : I32 with (constant=#135) = 1
        in 'error in' : Error = for-loop#112::in0
        out 'r' : I32
        out 'error out' : Error
      for-loop#112::out0 = 'Step A.vi'#134::'error out'
    front-panel::'result' = front-panel::'x'
    front-panel::'error out' = for-loop#112::out0""",
        "terse": r"""vi 'Err.vi':
  uses:
    subvi 'Step A.vi' with (path="./Step A.vi")
  front-panel:
    in 'x'@0 : I32 required ; default ?
    in 'error in'@1 : Error
    out 'result'@2 : I32 ; default ?
    out 'error out'@3 : Error
  block-diagram:
    for-loop#112:
      in N : I32 = 1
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
        "json": '[{"frames":[{"body":[{"inputs":[{"net":{"bare":"1","terminal":"1"},"terminal":"x"},{"net":{"bare":"for-loop#112.in0","terminal":"for-loop#112.in0"},"terminal":"error in"}],"kind":"instance","name":"Step A.vi","outputs":[{"bare":"r","node":"Step A.vi","terminal":"r"},{"bare":"error out","node":"Step A.vi","terminal":"error out"}],"qualified_name":"Step A.vi","uid":"134"}],"label":"","passthrough":true,"value":""}],"kind":"scope","outputs":[{"kind":"tunnel","net":"for-loop#112.out0","value":{"bare":"error out","node":"Step A.vi","terminal":"error out"}}],"scope_kind":"for","terminals":[{"depth":1,"direction":"in","net":"for-loop#112.N","source":{"bare":"1","terminal":"1"},"type":"I32"},{"depth":1,"direction":"in","mode":"passthrough","net":"for-loop#112.in0","source":{"bare":"error in","terminal":"error in"},"type":"Error"},{"depth":1,"direction":"out","mode":"last_value","net":"for-loop#112.out0","type":"Error"}],"uid":"112"}]',
    },
    "error_shift_register": {
        "lvnet": r"""vi 'Err.vi':
  uses:
    subvi 'Step A.vi' with (path="./Step A.vi")
      in 'x'@0 : I32 required with (class=Digital, front-panel-uid=#100, block-diagram-uid=#101) ; default ?
      in 'error in'@1 : Error with (class=Digital, front-panel-uid=#103, block-diagram-uid=#104)
      out 'r'@2 : I32 with (class=Digital, front-panel-uid=#106, block-diagram-uid=#107) ; default ?
      out 'error out'@3 : Error with (class=Digital, front-panel-uid=#109, block-diagram-uid=#110)
  front-panel:
    pattern 4800
    in 'x'@0 : I32 required with (class=Digital, front-panel-uid=#100, block-diagram-uid=#101) ; default ?
    in 'error in'@1 : Error with (class=Digital, front-panel-uid=#103, block-diagram-uid=#104)
    out 'result'@2 : I32 with (class=Digital, front-panel-uid=#106, block-diagram-uid=#107) ; default ?
    out 'error out'@3 : Error with (class=Digital, front-panel-uid=#109, block-diagram-uid=#110)
  block-diagram:
    for-loop#112:
      in N : I32 with (constant=#124) = 3
      shift-register shift0 : Error = front-panel::'error in'
      subvi 'Step A.vi'#134:
        in 'x' : I32 with (constant=#135) = 1
        in 'error in' : Error = for-loop#112::shift0
        out 'r' : I32
        out 'error out' : Error
      for-loop#112::shift0-next = 'Step A.vi'#134::'error out'
    front-panel::'result' = front-panel::'x'
    front-panel::'error out' = for-loop#112::shift0-out""",
        "terse": r"""vi 'Err.vi':
  uses:
    subvi 'Step A.vi' with (path="./Step A.vi")
  front-panel:
    in 'x'@0 : I32 required ; default ?
    in 'error in'@1 : Error
    out 'result'@2 : I32 ; default ?
    out 'error out'@3 : Error
  block-diagram:
    for-loop#112:
      in N : I32 = 3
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
        "json": '[{"frames":[{"body":[{"inputs":[{"net":{"bare":"1","terminal":"1"},"terminal":"x"},{"net":{"bare":"for-loop#112.shift0","terminal":"for-loop#112.shift0"},"terminal":"error in"}],"kind":"instance","name":"Step A.vi","outputs":[{"bare":"r","node":"Step A.vi","terminal":"r"},{"bare":"error out","node":"Step A.vi","terminal":"error out"}],"qualified_name":"Step A.vi","uid":"134"}],"label":"","passthrough":true,"value":""}],"kind":"scope","outputs":[{"kind":"shift_register","net":"for-loop#112.shift0","next_value":{"bare":"error out","node":"Step A.vi","terminal":"error out"}}],"scope_kind":"for","terminals":[{"depth":1,"direction":"in","net":"for-loop#112.N","source":{"bare":"3","terminal":"3"},"type":"I32"},{"depth":1,"direction":"in","net":"for-loop#112.shift0","source":{"bare":"error in","terminal":"error in"},"type":"Error"}],"uid":"112"}]',
    },
    "forked_error": {
        "lvnet": r"""vi 'Err.vi':
  uses:
    subvi 'Step A.vi' with (path="./Step A.vi")
      in 'x'@0 : I32 required with (class=Digital, front-panel-uid=#100, block-diagram-uid=#101) ; default ?
      in 'error in'@1 : Error with (class=Digital, front-panel-uid=#103, block-diagram-uid=#104)
      out 'r'@2 : I32 with (class=Digital, front-panel-uid=#106, block-diagram-uid=#107) ; default ?
      out 'error out'@3 : Error with (class=Digital, front-panel-uid=#109, block-diagram-uid=#110)
    subvi 'Step B.vi' with (path="./Step B.vi")
      in 'x'@0 : I32 required with (class=Digital, front-panel-uid=#100, block-diagram-uid=#101) ; default ?
      in 'error in'@1 : Error with (class=Digital, front-panel-uid=#103, block-diagram-uid=#104)
      out 'r'@2 : I32 with (class=Digital, front-panel-uid=#106, block-diagram-uid=#107) ; default ?
      out 'error out'@3 : Error with (class=Digital, front-panel-uid=#109, block-diagram-uid=#110)
  front-panel:
    pattern 4800
    in 'x'@0 : I32 required with (class=Digital, front-panel-uid=#100, block-diagram-uid=#101) ; default ?
    in 'error in'@1 : Error with (class=Digital, front-panel-uid=#103, block-diagram-uid=#104)
    out 'result a'@2 : I32 with (class=Digital, front-panel-uid=#106, block-diagram-uid=#107) ; default ?
    out 'result b'@4 : I32 with (class=Digital, front-panel-uid=#112, block-diagram-uid=#113) ; default ?
    out 'error out a'@3 : Error with (class=Digital, front-panel-uid=#109, block-diagram-uid=#110)
    out 'error out b'@5 : Error with (class=Digital, front-panel-uid=#115, block-diagram-uid=#116)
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
        "terse": r"""vi 'Err.vi':
  uses:
    subvi 'Step A.vi' with (path="./Step A.vi")
    subvi 'Step B.vi' with (path="./Step B.vi")
  front-panel:
    in 'x'@0 : I32 required ; default ?
    in 'error in'@1 : Error
    out 'result a'@2 : I32 ; default ?
    out 'result b'@4 : I32 ; default ?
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
        "json": '[{"inputs":[{"net":{"bare":"x","terminal":"x"},"terminal":"x"},{"net":{"bare":"error in","terminal":"error in"},"terminal":"error in"}],"kind":"instance","name":"Step A.vi","outputs":[{"bare":"r","node":"Step A.vi","terminal":"r"},{"bare":"error out","node":"Step A.vi","terminal":"error out"}],"qualified_name":"Step A.vi","uid":"126"},{"inputs":[{"net":{"bare":"x","terminal":"x"},"terminal":"x"},{"net":{"bare":"error in","terminal":"error in"},"terminal":"error in"}],"kind":"instance","name":"Step B.vi","outputs":[{"bare":"r","node":"Step B.vi","terminal":"r"},{"bare":"error out","node":"Step B.vi","terminal":"error out"}],"qualified_name":"Step B.vi","uid":"135"}]',
    },
    "loop_stops_on_error": {
        "lvnet": r"""vi 'Err.vi':
  uses:
    subvi 'Step A.vi' with (path="./Step A.vi")
      in 'x'@0 : I32 required with (class=Digital, front-panel-uid=#100, block-diagram-uid=#101) ; default ?
      in 'error in'@1 : Error with (class=Digital, front-panel-uid=#103, block-diagram-uid=#104)
      out 'r'@2 : I32 with (class=Digital, front-panel-uid=#106, block-diagram-uid=#107) ; default ?
      out 'error out'@3 : Error with (class=Digital, front-panel-uid=#109, block-diagram-uid=#110)
  front-panel:
    pattern 4800
    in 'x'@0 : I32 required with (class=Digital, front-panel-uid=#100, block-diagram-uid=#101) ; default ?
    in 'error in'@1 : Error with (class=Digital, front-panel-uid=#103, block-diagram-uid=#104)
    out 'result'@2 : I32 with (class=Digital, front-panel-uid=#106, block-diagram-uid=#107) ; default ?
    out 'error out'@3 : Error with (class=Digital, front-panel-uid=#109, block-diagram-uid=#110)
  block-diagram:
    while-loop#112 with (stop=if-true):
      in condition : Error
      tunnel out0 : Error
      subvi 'Step A.vi'#128:
        in 'x' : I32 with (constant=#129) = 1
        in 'error in' : Error unwired
        out 'r' : I32
        out 'error out' : Error
      while-loop#112::condition = 'Step A.vi'#128::'error out'
      while-loop#112::out0 = 'Step A.vi'#128::'error out'
    front-panel::'result' = front-panel::'x'
    front-panel::'error out' = while-loop#112::out0""",
        "terse": r"""vi 'Err.vi':
  uses:
    subvi 'Step A.vi' with (path="./Step A.vi")
  front-panel:
    in 'x'@0 : I32 required ; default ?
    in 'error in'@1 : Error
    out 'result'@2 : I32 ; default ?
    out 'error out'@3 : Error
  block-diagram:
    while-loop#112 with (stop=if-true):
      in condition : Error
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
        "json": '[{"condition":{"bare":"error out","node":"Step A.vi","terminal":"error out"},"frames":[{"body":[{"inputs":[{"net":{"bare":"1","terminal":"1"},"terminal":"x"}],"kind":"instance","name":"Step A.vi","outputs":[{"bare":"r","node":"Step A.vi","terminal":"r"},{"bare":"error out","node":"Step A.vi","terminal":"error out"}],"qualified_name":"Step A.vi","uid":"128"}],"label":"","passthrough":true,"value":""}],"kind":"scope","outputs":[{"kind":"tunnel","net":"while-loop#112.out0","value":{"bare":"error out","node":"Step A.vi","terminal":"error out"}}],"scope_kind":"while","settings":{"stop":"if-true"},"terminals":[{"depth":1,"direction":"in","net":"while-loop#112.condition","type":"Error"},{"depth":1,"direction":"out","mode":"last_value","net":"while-loop#112.out0","type":"Error"}],"uid":"112"}]',
    },
    "merge_errors": {
        "lvnet": r"""vi 'Err.vi':
  uses:
    subvi 'Step A.vi' with (path="./Step A.vi")
      in 'x'@0 : I32 required with (class=Digital, front-panel-uid=#100, block-diagram-uid=#101) ; default ?
      in 'error in'@1 : Error with (class=Digital, front-panel-uid=#103, block-diagram-uid=#104)
      out 'r'@2 : I32 with (class=Digital, front-panel-uid=#106, block-diagram-uid=#107) ; default ?
      out 'error out'@3 : Error with (class=Digital, front-panel-uid=#109, block-diagram-uid=#110)
    subvi 'Step B.vi' with (path="./Step B.vi")
      in 'x'@0 : I32 required with (class=Digital, front-panel-uid=#100, block-diagram-uid=#101) ; default ?
      in 'error in'@1 : Error with (class=Digital, front-panel-uid=#103, block-diagram-uid=#104)
      out 'r'@2 : I32 with (class=Digital, front-panel-uid=#106, block-diagram-uid=#107) ; default ?
      out 'error out'@3 : Error with (class=Digital, front-panel-uid=#109, block-diagram-uid=#110)
    subvi 'Step C.vi' with (path="./Step C.vi")
      in 'x'@0 : I32 required with (class=Digital, front-panel-uid=#100, block-diagram-uid=#101) ; default ?
      in 'error in'@1 : Error with (class=Digital, front-panel-uid=#103, block-diagram-uid=#104)
      out 'r'@2 : I32 with (class=Digital, front-panel-uid=#106, block-diagram-uid=#107) ; default ?
      out 'error out'@3 : Error with (class=Digital, front-panel-uid=#109, block-diagram-uid=#110)
  front-panel:
    pattern 4800
    in 'x'@0 : I32 required with (class=Digital, front-panel-uid=#100, block-diagram-uid=#101) ; default ?
    in 'error in'@1 : Error with (class=Digital, front-panel-uid=#103, block-diagram-uid=#104)
    out 'result'@2 : I32 with (class=Digital, front-panel-uid=#106, block-diagram-uid=#107) ; default ?
    out 'error out'@3 : Error with (class=Digital, front-panel-uid=#109, block-diagram-uid=#110)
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
    function 'Merge Errors'#139 with (primitive-id=2147):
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
        "terse": r"""vi 'Err.vi':
  uses:
    subvi 'Step A.vi' with (path="./Step A.vi")
    subvi 'Step B.vi' with (path="./Step B.vi")
    subvi 'Step C.vi' with (path="./Step C.vi")
  front-panel:
    in 'x'@0 : I32 required ; default ?
    in 'error in'@1 : Error
    out 'result'@2 : I32 ; default ?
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
        "json": '[{"inputs":[{"net":{"bare":"x","terminal":"x"},"terminal":"x"},{"net":{"bare":"error in","terminal":"error in"},"terminal":"error in"}],"kind":"instance","name":"Step A.vi","outputs":[{"bare":"r","node":"Step A.vi","terminal":"r"},{"bare":"error out","node":"Step A.vi","terminal":"error out"}],"qualified_name":"Step A.vi","uid":"120"},{"inputs":[{"net":{"bare":"x","terminal":"x"},"terminal":"x"},{"net":{"bare":"error in","terminal":"error in"},"terminal":"error in"}],"kind":"instance","name":"Step B.vi","outputs":[{"bare":"r","node":"Step B.vi","terminal":"r"},{"bare":"error out","node":"Step B.vi","terminal":"error out"}],"qualified_name":"Step B.vi","uid":"129"},{"inputs":[{"net":{"bare":"error out","node":"Step A.vi","terminal":"error out"},"terminal":"error in"},{"net":{"bare":"error out","node":"Step B.vi","terminal":"error out"},"terminal":"error in"}],"kind":"instance","name":"Merge Errors","outputs":[{"bare":"error out","node":"Merge Errors","terminal":"error out"}],"qualified_name":"Merge Errors","settings":{"primitive-id":2147},"uid":"139"},{"inputs":[{"net":{"bare":"x","terminal":"x"},"terminal":"x"},{"net":{"bare":"error out","node":"Merge Errors","terminal":"error out"},"terminal":"error in"}],"kind":"instance","name":"Step C.vi","outputs":[{"bare":"r","node":"Step C.vi","terminal":"r"},{"bare":"error out","node":"Step C.vi","terminal":"error out"}],"qualified_name":"Step C.vi","uid":"138"}]',
    },
    "native_failure": {
        "lvnet": r"""vi 'Err.vi':
  front-panel:
    pattern 4800
    in 'path'@0 : Path required with (class=Digital, front-panel-uid=#100, block-diagram-uid=#101) ; default ?
    in 'error in'@1 : Error with (class=Digital, front-panel-uid=#103, block-diagram-uid=#104)
    out 'refnum'@2 : ByteStreamFileRefnum with (class=Digital, front-panel-uid=#106, block-diagram-uid=#107)
    out 'error out'@3 : Error with (class=Digital, front-panel-uid=#109, block-diagram-uid=#110)
  block-diagram:
    function 'Open/Create/Replace File'#122 with (primitive-id=8050):
      out 'error out' : Error
      out 'cancelled' : Boolean
      out 'refnum out'@3 : ByteStreamFileRefnum
      in 'error in'@8 : Error = front-panel::'error in'
      in 'file path (use dialog)'@11 : Path = front-panel::'path'
    front-panel::'refnum' = 'Open/Create/Replace File'#122::'refnum out'@3
    front-panel::'error out' = 'Open/Create/Replace File'#122::'error out'""",
        "terse": r"""vi 'Err.vi':
  front-panel:
    in 'path'@0 : Path required ; default ?
    in 'error in'@1 : Error
    out 'refnum'@2 : ByteStreamFileRefnum
    out 'error out'@3 : Error
  block-diagram:
    function 'Open/Create/Replace File'#122:
      out 'error out' : Error
      out 'cancelled' : Boolean
      out 'refnum out'@3 : ByteStreamFileRefnum
      in 'error in'@8 : Error = front-panel::'error in'
      in 'file path (use dialog)'@11 : Path = front-panel::'path'
    front-panel::'refnum' = 'Open/Create/Replace File'#122::'refnum out'@3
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
        "json": '[{"inputs":[{"net":{"bare":"error in","terminal":"error in"},"terminal":"error in"},{"net":{"bare":"path","terminal":"path"},"terminal":"file path (use dialog)"}],"kind":"instance","name":"Open/Create/Replace File","outputs":[{"bare":"error out","node":"Open/Create/Replace File","terminal":"error out"},{"bare":"cancelled","node":"Open/Create/Replace File","terminal":"cancelled"},{"bare":"refnum out","node":"Open/Create/Replace File","terminal":"refnum out"}],"qualified_name":"Open/Create/Replace File","settings":{"primitive-id":8050},"uid":"122"}]',
    },
    "simple_error_handler": {
        "lvnet": r"""vi 'Err.vi':
  uses:
    subvi 'Simple Error Handler.vi' with (path="<vilib>/Utility/error.llb/Simple Error Handler.vi", missing=True)
  front-panel:
    pattern 4800
    in 'error in'@0 : Error with (class=Digital, front-panel-uid=#100, block-diagram-uid=#101)
    out 'failed'@1 : Boolean with (class=Digital, mechanical-action=?, front-panel-uid=#103, block-diagram-uid=#104) ; default ?
    out 'code'@2 : I32 with (class=Digital, front-panel-uid=#106, block-diagram-uid=#107) ; default ?
    out 'error out'@3 : Error with (class=Digital, front-panel-uid=#109, block-diagram-uid=#110)
  block-diagram:
    subvi 'Simple Error Handler.vi'#130:
      out 'error?' : Boolean
      out 'code out' : I32
      in 'error code (no error:0)'@3 : I32 unwired
      in 'error source (" ")' : String unwired ; default " "
      out 'source out' : String
      out 'error out' : Error
      out 'message' : String
      in 'type of dialog (OK msg:1)' : I32 unwired ; default 1
      in 'error in (no error)' : Error = front-panel::'error in'
    front-panel::'failed' = 'Simple Error Handler.vi'#130::'error?'
    front-panel::'code' = 'Simple Error Handler.vi'#130::'code out'
    front-panel::'error out' = 'Simple Error Handler.vi'#130::'error out'""",
        "terse": r"""vi 'Err.vi':
  uses:
    subvi 'Simple Error Handler.vi' with (path="<vilib>/Utility/error.llb/Simple Error Handler.vi")
  front-panel:
    in 'error in'@0 : Error
    out 'failed'@1 : Boolean with (mechanical-action=?) ; default ?
    out 'code'@2 : I32 ; default ?
    out 'error out'@3 : Error
  block-diagram:
    subvi 'Simple Error Handler.vi'#130:
      out 'error?' : Boolean
      out 'code out' : I32
      in 'error code (no error:0)'@3 : I32 unwired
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
        "json": '[{"inputs":[{"net":{"bare":"error in","terminal":"error in"},"terminal":"error in (no error)"}],"kind":"instance","name":"Simple Error Handler.vi","outputs":[{"bare":"error?","node":"Simple Error Handler.vi","terminal":"error?"},{"bare":"code out","node":"Simple Error Handler.vi","terminal":"code out"},{"bare":"source out","node":"Simple Error Handler.vi","terminal":"source out"},{"bare":"error out","node":"Simple Error Handler.vi","terminal":"error out"},{"bare":"message","node":"Simple Error Handler.vi","terminal":"message"}],"qualified_name":"Simple Error Handler.vi","uid":"130"}]',
    },
    "status_selects_case": {
        "lvnet": r"""vi 'Err.vi':
  front-panel:
    pattern 4800
    in 'error in'@0 : Error with (class=Digital, front-panel-uid=#100, block-diagram-uid=#101)
    out 'result'@1 : I32 with (class=Digital, front-panel-uid=#103, block-diagram-uid=#104) ; default ?
  block-diagram:
    function 'Unbundle By Name'#106:
      in 'input cluster' : Error = front-panel::'error in'
      out 'status'@1 : Boolean
    case-structure#111:
      in selector : Boolean = 'Unbundle By Name'#106::'status'@1
      tunnel out0 : I32
      case False:
        case-structure#111::out0 with (constant=#124) = 1
      case True:
        case-structure#111::out0 with (constant=#126) = 100
    front-panel::'result' = case-structure#111::out0""",
        "terse": r"""vi 'Err.vi':
  front-panel:
    in 'error in'@0 : Error
    out 'result'@1 : I32 ; default ?
  block-diagram:
    function 'Unbundle By Name'#106:
      in 'input cluster' : Error = front-panel::'error in'
      out 'status'@1 : Boolean
    case-structure#111:
      in selector : Boolean = 'Unbundle By Name'#106::'status'@1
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
        "json": '[{"inputs":[{"net":{"bare":"error in","terminal":"error in"},"terminal":"input cluster"}],"kind":"instance","name":"Unbundle By Name","outputs":[{"bare":"status","node":"Unbundle By Name","terminal":"status"}],"qualified_name":"Unbundle By Name","uid":"106"},{"frames":[{"label":"False","passthrough":true,"value":"False"},{"label":"True","passthrough":true,"value":"True"}],"kind":"scope","outputs":[{"cases":[{"frame":"False","source":{"bare":"1","terminal":"1"}},{"frame":"True","source":{"bare":"100","terminal":"100"}}],"kind":"tunnel","net":"case-structure#111.out0","selector":{"bare":"status","node":"Unbundle By Name","terminal":"status"}}],"scope_kind":"case","terminals":[{"depth":1,"direction":"in","net":"case-structure#111.selector","source":{"bare":"status","node":"Unbundle By Name","terminal":"status"},"type":"TF"},{"depth":1,"direction":"out","net":"case-structure#111.out0","type":"I32"}],"uid":"111"}]',
    },
    "subvi_call": {
        "lvnet": r"""vi 'Err.vi':
  uses:
    subvi 'Step A.vi' with (path="./Step A.vi")
      in 'x'@0 : I32 required with (class=Digital, front-panel-uid=#100, block-diagram-uid=#101) ; default ?
      in 'error in'@1 : Error with (class=Digital, front-panel-uid=#103, block-diagram-uid=#104)
      out 'r'@2 : I32 with (class=Digital, front-panel-uid=#106, block-diagram-uid=#107) ; default ?
      out 'error out'@3 : Error with (class=Digital, front-panel-uid=#109, block-diagram-uid=#110)
  front-panel:
    pattern 4800
    in 'x'@0 : I32 required with (class=Digital, front-panel-uid=#100, block-diagram-uid=#101) ; default ?
    in 'error in'@1 : Error with (class=Digital, front-panel-uid=#103, block-diagram-uid=#104)
    out 'result'@2 : I32 with (class=Digital, front-panel-uid=#106, block-diagram-uid=#107) ; default ?
    out 'error out'@3 : Error with (class=Digital, front-panel-uid=#109, block-diagram-uid=#110)
  block-diagram:
    subvi 'Step A.vi'#120:
      in 'x' : I32 = front-panel::'x'
      in 'error in' : Error = front-panel::'error in'
      out 'r' : I32
      out 'error out' : Error
    front-panel::'result' = 'Step A.vi'#120::'r'
    front-panel::'error out' = 'Step A.vi'#120::'error out'""",
        "terse": r"""vi 'Err.vi':
  uses:
    subvi 'Step A.vi' with (path="./Step A.vi")
  front-panel:
    in 'x'@0 : I32 required ; default ?
    in 'error in'@1 : Error
    out 'result'@2 : I32 ; default ?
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
        "json": '[{"inputs":[{"net":{"bare":"x","terminal":"x"},"terminal":"x"},{"net":{"bare":"error in","terminal":"error in"},"terminal":"error in"}],"kind":"instance","name":"Step A.vi","outputs":[{"bare":"r","node":"Step A.vi","terminal":"r"},{"bare":"error out","node":"Step A.vi","terminal":"error out"}],"qualified_name":"Step A.vi","uid":"120"}]',
    },
    "subvi_chain": {
        "lvnet": r"""vi 'Err.vi':
  uses:
    subvi 'Step A.vi' with (path="./Step A.vi")
      in 'x'@0 : I32 required with (class=Digital, front-panel-uid=#100, block-diagram-uid=#101) ; default ?
      in 'error in'@1 : Error with (class=Digital, front-panel-uid=#103, block-diagram-uid=#104)
      out 'r'@2 : I32 with (class=Digital, front-panel-uid=#106, block-diagram-uid=#107) ; default ?
      out 'error out'@3 : Error with (class=Digital, front-panel-uid=#109, block-diagram-uid=#110)
    subvi 'Step B.vi' with (path="./Step B.vi")
      in 'x'@0 : I32 required with (class=Digital, front-panel-uid=#100, block-diagram-uid=#101) ; default ?
      in 'error in'@1 : Error with (class=Digital, front-panel-uid=#103, block-diagram-uid=#104)
      out 'r'@2 : I32 with (class=Digital, front-panel-uid=#106, block-diagram-uid=#107) ; default ?
      out 'error out'@3 : Error with (class=Digital, front-panel-uid=#109, block-diagram-uid=#110)
  front-panel:
    pattern 4800
    in 'x'@0 : I32 required with (class=Digital, front-panel-uid=#100, block-diagram-uid=#101) ; default ?
    in 'error in'@1 : Error with (class=Digital, front-panel-uid=#103, block-diagram-uid=#104)
    out 'result'@2 : I32 with (class=Digital, front-panel-uid=#106, block-diagram-uid=#107) ; default ?
    out 'error out'@3 : Error with (class=Digital, front-panel-uid=#109, block-diagram-uid=#110)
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
        "terse": r"""vi 'Err.vi':
  uses:
    subvi 'Step A.vi' with (path="./Step A.vi")
    subvi 'Step B.vi' with (path="./Step B.vi")
  front-panel:
    in 'x'@0 : I32 required ; default ?
    in 'error in'@1 : Error
    out 'result'@2 : I32 ; default ?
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
        "json": '[{"inputs":[{"net":{"bare":"x","terminal":"x"},"terminal":"x"},{"net":{"bare":"error in","terminal":"error in"},"terminal":"error in"}],"kind":"instance","name":"Step A.vi","outputs":[{"bare":"r","node":"Step A.vi","terminal":"r"},{"bare":"error out","node":"Step A.vi","terminal":"error out"}],"qualified_name":"Step A.vi","uid":"120"},{"inputs":[{"net":{"bare":"r","node":"Step A.vi","terminal":"r"},"terminal":"x"},{"net":{"bare":"error out","node":"Step A.vi","terminal":"error out"},"terminal":"error in"}],"kind":"instance","name":"Step B.vi","outputs":[{"bare":"r","node":"Step B.vi","terminal":"r"},{"bare":"error out","node":"Step B.vi","terminal":"error out"}],"qualified_name":"Step B.vi","uid":"129"}]',
    },
    "unbundle_error": {
        "lvnet": r"""vi 'Err.vi':
  front-panel:
    pattern 4800
    in 'error in'@0 : Error with (class=Digital, front-panel-uid=#100, block-diagram-uid=#101)
    out 'failed'@1 : Boolean with (class=Digital, mechanical-action=?, front-panel-uid=#103, block-diagram-uid=#104) ; default ?
    out 'code'@2 : I32 with (class=Digital, front-panel-uid=#106, block-diagram-uid=#107) ; default ?
  block-diagram:
    function 'Unbundle By Name'#109:
      in 'input cluster' : Error = front-panel::'error in'
      out 'status'@1 : Boolean
      out 'code'@2 : I32
    front-panel::'failed' = 'Unbundle By Name'#109::'status'@1
    front-panel::'code' = 'Unbundle By Name'#109::'code'@2""",
        "terse": r"""vi 'Err.vi':
  front-panel:
    in 'error in'@0 : Error
    out 'failed'@1 : Boolean with (mechanical-action=?) ; default ?
    out 'code'@2 : I32 ; default ?
  block-diagram:
    function 'Unbundle By Name'#109:
      in 'input cluster' : Error = front-panel::'error in'
      out 'status'@1 : Boolean
      out 'code'@2 : I32
    front-panel::'failed' = 'Unbundle By Name'#109::'status'@1
    front-panel::'code' = 'Unbundle By Name'#109::'code'@2""",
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
        "json": '[{"inputs":[{"net":{"bare":"error in","terminal":"error in"},"terminal":"input cluster"}],"kind":"instance","name":"Unbundle By Name","outputs":[{"bare":"status","node":"Unbundle By Name","terminal":"status"},{"bare":"code","node":"Unbundle By Name","terminal":"code"}],"qualified_name":"Unbundle By Name","uid":"109"}]',
    },
    "unwired_error_in": {
        "lvnet": r"""vi 'Err.vi':
  uses:
    subvi 'Step A.vi' with (path="./Step A.vi")
      in 'x'@0 : I32 required with (class=Digital, front-panel-uid=#100, block-diagram-uid=#101) ; default ?
      in 'error in'@1 : Error with (class=Digital, front-panel-uid=#103, block-diagram-uid=#104)
      out 'r'@2 : I32 with (class=Digital, front-panel-uid=#106, block-diagram-uid=#107) ; default ?
      out 'error out'@3 : Error with (class=Digital, front-panel-uid=#109, block-diagram-uid=#110)
    subvi 'Step B.vi' with (path="./Step B.vi")
      in 'x'@0 : I32 required with (class=Digital, front-panel-uid=#100, block-diagram-uid=#101) ; default ?
      in 'error in'@1 : Error with (class=Digital, front-panel-uid=#103, block-diagram-uid=#104)
      out 'r'@2 : I32 with (class=Digital, front-panel-uid=#106, block-diagram-uid=#107) ; default ?
      out 'error out'@3 : Error with (class=Digital, front-panel-uid=#109, block-diagram-uid=#110)
  front-panel:
    pattern 4800
    in 'x'@0 : I32 required with (class=Digital, front-panel-uid=#100, block-diagram-uid=#101) ; default ?
    in 'error in'@1 : Error with (class=Digital, front-panel-uid=#103, block-diagram-uid=#104)
    out 'result'@2 : I32 with (class=Digital, front-panel-uid=#106, block-diagram-uid=#107) ; default ?
    out 'error out'@3 : Error with (class=Digital, front-panel-uid=#109, block-diagram-uid=#110)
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
        "terse": r"""vi 'Err.vi':
  uses:
    subvi 'Step A.vi' with (path="./Step A.vi")
    subvi 'Step B.vi' with (path="./Step B.vi")
  front-panel:
    in 'x'@0 : I32 required ; default ?
    in 'error in'@1 : Error
    out 'result'@2 : I32 ; default ?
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
        "json": '[{"inputs":[{"net":{"bare":"x","terminal":"x"},"terminal":"x"},{"net":{"bare":"error in","terminal":"error in"},"terminal":"error in"}],"kind":"instance","name":"Step A.vi","outputs":[{"bare":"r","node":"Step A.vi","terminal":"r"},{"bare":"error out","node":"Step A.vi","terminal":"error out"}],"qualified_name":"Step A.vi","uid":"120"},{"inputs":[{"net":{"bare":"r","node":"Step A.vi","terminal":"r"},"terminal":"x"}],"kind":"instance","name":"Step B.vi","outputs":[{"bare":"r","node":"Step B.vi","terminal":"r"},{"bare":"error out","node":"Step B.vi","terminal":"error out"}],"qualified_name":"Step B.vi","uid":"129"}]',
    },
    "vi_error_in_required": {
        "lvnet": r"""vi 'Err.vi':
  front-panel:
    pattern 4800
    in 'x'@0 : I32 required with (class=Digital, front-panel-uid=#100, block-diagram-uid=#101) ; default ?
    in 'error in'@1 : Error required with (class=Digital, front-panel-uid=#103, block-diagram-uid=#104)
    out 'result'@2 : I32 with (class=Digital, front-panel-uid=#106, block-diagram-uid=#107) ; default ?
    out 'error out'@3 : Error with (class=Digital, front-panel-uid=#109, block-diagram-uid=#110)
  block-diagram:
    function 'Increment'#116 with (primitive-id=1057):
      out 'x+1' : I32
      in 'x' : I32 = front-panel::'x'
    front-panel::'result' = 'Increment'#116::'x+1'
    front-panel::'error out' = front-panel::'error in'""",
        "terse": r"""vi 'Err.vi':
  front-panel:
    in 'x'@0 : I32 required ; default ?
    in 'error in'@1 : Error required
    out 'result'@2 : I32 ; default ?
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
        "json": '[{"inputs":[{"net":{"bare":"x","terminal":"x"},"terminal":"x"}],"kind":"instance","name":"Increment","outputs":[{"bare":"x+1","node":"Increment","terminal":"x+1"}],"qualified_name":"Increment","settings":{"primitive-id":1057},"uid":"116"}]',
    },
    "vi_error_terminals": {
        "lvnet": r"""vi 'Err.vi':
  front-panel:
    pattern 4800
    in 'x'@0 : I32 required with (class=Digital, front-panel-uid=#100, block-diagram-uid=#101) ; default ?
    in 'error in'@1 : Error with (class=Digital, front-panel-uid=#103, block-diagram-uid=#104)
    out 'result'@2 : I32 with (class=Digital, front-panel-uid=#106, block-diagram-uid=#107) ; default ?
    out 'error out'@3 : Error with (class=Digital, front-panel-uid=#109, block-diagram-uid=#110)
  block-diagram:
    function 'Increment'#116 with (primitive-id=1057):
      out 'x+1' : I32
      in 'x' : I32 = front-panel::'x'
    front-panel::'result' = 'Increment'#116::'x+1'
    front-panel::'error out' = front-panel::'error in'""",
        "terse": r"""vi 'Err.vi':
  front-panel:
    in 'x'@0 : I32 required ; default ?
    in 'error in'@1 : Error
    out 'result'@2 : I32 ; default ?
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
        "json": '[{"inputs":[{"net":{"bare":"x","terminal":"x"},"terminal":"x"}],"kind":"instance","name":"Increment","outputs":[{"bare":"x+1","node":"Increment","terminal":"x+1"}],"qualified_name":"Increment","settings":{"primitive-id":1057},"uid":"116"}]',
    },
}
