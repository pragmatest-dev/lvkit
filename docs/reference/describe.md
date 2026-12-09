# describe

Print a human-readable description of a VI: its signature, inputs and outputs,
constants, control flow, and the operations on its block diagram — without
opening LabVIEW. `describe` never requires primitive or [vi.lib](subvi-resolution.md)
mappings, so it works on any VI out of the box.

## Synopsis

```bash
lvkit describe <input_path> [options]
```

## Arguments

| Argument | Description |
|----------|-------------|
| `input_path` | Path to a `.vi` file. The path may be written as lvkit prints it (`<userlib>/…`, `<vilib>/…`, `<instrlib>/…`, or a VI inside an `.llb` through its archive): it is found in the folders given by `--vilib`, `--userlib` and `--instrlib`. |

## Options

| Option | Description |
|--------|-------------|
| `--format {text,lvnet,json}` | Output serialization. `text` (default) is the report shown in the [example](#example). `lvnet` prints the VI as [lvnet](lvnet.md), the text form of its graph (terse by default); for a `.ctl` it prints the control's `control-file` document. `json` prints the VI's structure as plain JSON (`"format": 2`), the same payload the MCP [`read_vi`](mcp.md) tool returns (for a `.ctl`, the `read_ctl` payload). Every terminal and value has one `type` object whose `kind` is LabVIEW's type word, and every constant and default is the JSON value of its type; every other word (a structure's, a tunnel's, a dependency's `kind`, a tunnel's `mode`) is the word [lvnet](lvnet.md) writes for it, and an object holds only the keys its kind uses (a case frame has `matches`, a sequence frame an `index`); its JSON Schema is [`schemas/vi.schema.json`](schemas/vi.schema.json) (for a `.ctl`, [`schemas/ctl.schema.json`](schemas/ctl.schema.json)). |
| `-v`, `--verbose` | More detail within the chosen `--format`. `text`: every VI Property and Health flag, the connector-pane pattern (`## Inputs (pattern 4800)`) and each terminal's slot (`[idx 0]`). `lvnet`: each direct subVI's connector-pane terminals under `uses:`, every stored setting, and every named type the VI reaches in `types:` ([Terse and verbose](lvnet.md#terse-and-verbose)). `json`: makes the JSON lossless, so reading it back gives the same model: adds `language` and `dependencies` at the top level, and each connector-pane terminal's `wiring_rule`, `class`, uids and `description`. For a `.ctl`, `-v` adds file paths (`text`). |
| SubVI resolution flags | `--vilib`, `--userlib`, `--instrlib`, `--project-root`, `--no-auto-vilib` — see [SubVI & vi.lib resolution](subvi-resolution.md). |
| `--dependency-hashes` | Needs `--format json -v`. Adds `sha256` to each entry of `dependencies`: the SHA-256 of that dependency's file (a file inside an `.llb`: the bytes of that member). A file that cannot be read has no `sha256` and is a problem in the run (exit 3); a missing dependency has none. |

## Example

```bash
lvkit describe "Convert File Extension (String).vi" --userlib libraries/extracted/user.lib
```

```text
# Convert File Extension (String)__ogtk.vi

  convert_file_extension_(string)__ogtk(file name: str, new ending (none): str) -> new filename: str, prev ending: str

## Inputs
  file name: str (unknown)
  new ending (none): str (unknown)

## Outputs
  new filename: str
  prev ending: str

## Constants
  (unnamed): str = '\\.[~\\.]*$'

## Control Flow
  Case structure (2 frames, gated on new ending (none))

## Operations
Match Pattern [prim 1535]
Case Structure (2 frames)
  Frame "Default" (default):
    Match Pattern [prim 1535]
    Less Than 0? [prim 1118]
    Select [prim 1516]
    Format String
    (unnamed): str = '^\\.'
    (unnamed): str = '.%s'
    (unnamed): str = '%s'
  Frame "":
    (pass-through)
```

## Notes

- The generated Python-style signature (`convert_file_extension_(string)__ogtk(...)`)
  is a preview of the name and parameters [`generate`](generate.md) would use — it
  does not require code generation to succeed.
- The `(unknown)` after an input (e.g. `file name: str (unknown)`) is the
  terminal's **connection requirement**, not its type — the type is the `str`
  before it. The connector-pane rule prints as `required`, `recommended`, or
  `optional`; `unknown` means the VI doesn't record one for that terminal.
- A control's saved default value is written ` = <value>` after its type only
  when it differs from the type's default (0, `False`, the empty string or array,
  a cluster of defaults, no error): a control that holds its type's default
  prints no default, as a connector-pane line of [`lvnet`](lvnet.md) writes
  `default <value>` only for a default that is not the type's. A control that holds a refnum or a class, alone
  or in a cluster or array, has no literal value and prints none. In `--format
  json` every terminal's `default` is the JSON value of its type: `true`, `5`,
  `"text"`, an enum item's name, an object by field name for a cluster, the class's
  name for a class.
- `[prim N]` after an operation (e.g. `Match Pattern [prim 1535]`) is the
  primitive's `primResID`, LabVIEW's internal ID for that built-in node.
- A For or While Loop ends with a `Tunnels:` list, inputs first: each
  tunnel, shift register, or count terminal in LabVIEW's words, with what it
  carries in parentheses. A Conditional tunnel also names what drives its
  condition, e.g. `out conditional indexing tunnel (BusType), condition ← True`.
- An unresolved [SubVI](subvi-resolution.md) is not an error. If a call's
  target isn't at the path its caller records, `describe` still lists it under
  `## Dependencies` — just without a signature or description, since those
  come from the target VI.

## Errors

If `input_path` doesn't exist, `describe` prints `Error: Path not found: <path>`
and exits `2` (a usage error). If it isn't a `.vi`, `.vim`, `.vit`, `.ctl` or a
block-diagram `_BDHb.xml` (a `.lvlib`, `.lvclass`, or directory), it prints
`Error: expected a VI file (...), a .ctl or a block-diagram _BDHb.xml: <name>`
and exits `2` — use [`structure`](structure.md) for those instead. A VI that exists but cannot be read is a problem, not a usage error: see
[problems](problems.md) (`Stopped`, exit `1`).

## See also

- [generate](generate.md) — the Python code this VI's signature previews, once you're ready to convert it.
- [render](render.md) — a faithful, interactive block-diagram SVG instead of text.
- [structure](structure.md) — for `.lvlib`/`.lvclass` members rather than a single VI.
