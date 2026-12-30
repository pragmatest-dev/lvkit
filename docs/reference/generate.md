# generate

**Experimental.** Deterministically convert a VI, library, or class to Python
source. The same VI always produces the same Python — there's no LLM in this
path.

Like every lvkit command, `generate` is **read-only** on the VI: it parses the
source and writes the Python to a *separate* output path. The `.vi` is never
modified, re-saved, or edited.

## Synopsis

```bash
lvkit generate <input_path> [options]
```

## Arguments

| Argument | Description |
|----------|-------------|
| `input_path` | Path to a `.vi`, `.lvlib`, `.lvclass`, or a directory. A `.lvlib`/`.lvclass`/directory generates every VI it contains, in dependency order. The path may be written as lvkit prints it (`<userlib>/…`, `<vilib>/…`, `<instrlib>/…`, or a VI inside an `.llb` through its archive): it is found in the folders given by `--vilib`, `--userlib` and `--instrlib`. |

## Options

| Option | Description |
|--------|-------------|
| `-o OUTPUT`, `--output OUTPUT` | Output directory. Default: `outputs`. Generated files land in a VI-named subfolder beneath it (see [Output layout](#output-layout)). |
| `--load-mode MODE` | How deep to load dependencies: `full` (default), `minimal`, or `none`. Codegen defaults to `full` — it compiles the whole SubVI/class-method tree. `--load-mode none` generates only the top-level VI, not the [SubVIs](subvi-resolution.md) it calls: the SubVI calls still appear in the output, but no module is generated for them. |
| `--fail-fast` | End the run at the first problem (a gap or a VI that cannot be read): its warning is printed, nothing more is generated, and the exit code is `1` because the output is incomplete. What a gap generates is unchanged; use it to avoid waiting for a long run. |
| SubVI resolution flags | `--vilib`, `--userlib`, `--instrlib`, `--project-root`, `--no-auto-vilib` — see [SubVI & vi.lib resolution](subvi-resolution.md). |

## Example

```bash
lvkit generate "Convert File Extension (String).vi" \
  --userlib "samples/OpenG/extracted/File Group 0/user.lib" \
  -o outputs
```

This writes the generated Python to `outputs/convert_file_extension_string/`.

Add `--source-map` to write a source map beside each module that holds
block-diagram statements: `<module>.py.map.json`, which says which node of the
block diagram each line of the module came from. The module is the same with
and without the flag, and it never refers to the map.

```json
{
  "version": 1,
  "vi": "tests/corpus/migration/source-map/real64_divide.vi",
  "vi_sha256": "e771ed6df3f9932513f423e1c55d7f1b616334be6f3e683651fcf6e0da38ad89",
  "python_sha256": "<SHA-256 of real64_divide.py as written>",
  "spans": [
    {"line": 12, "end_line": 12,
     "origin": {"node": "#43", "structure": null, "frame": null}}
  ]
}
```

- `vi` is the VI named as every other view names it: relative to the project, or
  `<vilib>/...`, `<userlib>/...`, `<instrlib>/...`.
- `line` and `end_line` are one-based lines of the written module, inclusive.
  Spans are sorted by `line`, then the longer span first, so a statement comes
  before the statements inside it; the innermost span covering a line is that
  line's origin. A line no span covers has no node: imports, the `def`, `return`,
  the `panel` statements.
- `origin.node` is the node's uid written as lvnet writes it after `#`: find it
  with `lvkit describe --format lvnet -v` and a search for `#43`, which lands on
  `'Divide'#43`. `origin.structure` is the uid of the structure the node sits
  in, `null` on the VI's own diagram. `origin.frame` is the frame's position in
  that structure (a case, event or disable frame's place in the structure's
  stored order, a sequence frame's index), `null` when `structure` is `null` or
  the structure has no frames (a loop). Open the block of the structure in
  lvnet: its frames follow in stored order, one line each, so frame `"3"` is the
  fourth. A statement that writes an indicator when a frame is entered has the
  structure as its `node` and as its `structure`, and the frame.
- `vi_sha256` is the SHA-256 of the VI file and `python_sha256` that of the module
  as written. When the VI you hold hashes differently, the VI was saved again and
  its uids may have changed. When the module on disk hashes differently, it was
  edited after generation and the line numbers may have moved. Treat the map as
  stale in either case.

A polymorphic VI's module and the module of a `.vim`'s saved copies hold the
bodies of several VIs: an origin from a VI other than the map's own carries `vi`,
named the same way. Global VI, class and type-definition modules are written
from the file's data, not from nodes, so they have no map. A problem writing the
map is recorded for the VI like any other problem (a VI that cannot be read ends the run
with exit code 3, an lvkit error with 1); the module stays written and no map file is left.

## Output layout

`generate` creates one subfolder per input, directly under `-o`: the package,
named after the input's stem the same way every module is named (lowercased,
spaces and hyphens to `_`, other characters dropped, `var_` before a leading
digit, `_` after a Python keyword). A name Python already has as a top-level
module gets `_` after it, so importing the package never hides that module:
`Numbers.vi` is the package `numbers_`. So `-o outputs` on `MyVI.vi` writes to
`outputs/myvi/`. **That subfolder is wiped
and recreated on each run**, so point `-o` at a throwaway directory, not one
holding hand-written code. A `.lvlib`, `.lvclass`, or directory input generates
every VI it contains into that one subfolder, in dependency order.

Inside that subfolder the modules mirror the project's folders: each folder is a
package and each VI file is a module named from its file name, lowercased. A
`.vim` (malleable VI) module ends in `_vim` and a `.vit` (VI template) module in
`_vit`, so `lv_icon.vi` and `lv_icon.vit` in one folder are the modules
`lv_icon` and `lv_icon_vit`. The function inside a module keeps the name
without the suffix.

If `input_path` doesn't exist, `generate` prints `Error: Path not found` and
exits non-zero without writing anything.

## Gaps

Coverage is incremental. A **gap** is anything `generate` cannot convert: an
unknown primitive or vi.lib VI, a primitive entered as a placeholder, a property
with no Python meaning, a Call Library Function Node whose library file is not
there, a VI reference with nothing to resolve to, an Event Structure, a VI that
was not found. `generate` handles every gap the same way:

- It prints `warning: <VI path>: generate: <node>: <reason> [<gap kind>]` and
  counts the gaps in its summary.
- The generated code raises `NotImplementedError("<reason>")` where the node
  would run, and the node's outputs are set to `None`, so the code after it is
  still there for you to finish. The line before the `raise` lists what is wired
  to the node, by terminal name: `{'reference': vi_refnum, 'error in (no error)':
  error_in}`. A gap that belongs to no node (a class whose
  parent is not loaded, a constant with no value to write) makes the module
  raise where that definition runs.

Every warning and every generated `raise` carries what is needed to finish the
conversion without running lvkit again: the reason, the gap kind, the VI and the
node, and the diagnostic of the gap (for an unknown primitive its full connector
pane with each terminal's type; for a missing library the paths tried).

A run with gaps is a **partial** success, and `generate` says so: its summary
reads `Partial: 87 VIs generated, 12 with gaps (31 gaps) — see warnings`, never
a bare success line.

| Exit code | Meaning |
|-----------|---------|
| `0` | Every VI converted, no gaps. |
| `3` | Partial: the output was written, but some nodes could not be converted or a VI could not be read (see [problems](problems.md)). |
| `1` | A VI could not be written (it has no file and no recorded path; the summary reads `Stopped: … VI(s) could not be written`), lvkit itself failed on a VI (the summary names `VI(s) failed with an lvkit error`, and the run goes on to the other VIs), or two VIs would be written to the same module — the message is printed and nothing is written for the collision. A run with both of these and gaps exits `1`, and so does a `--fail-fast` run that reached a problem. |

`lvkit unresolved <input-path> [--format json]` lists the same gaps, grouped by kind
with the VIs each occurs in.

Resolving a primitive or vi.lib VI is a one-time step: lvkit saves the mapping
into your project's `.lvkit/` resolution store, and every future `generate` run
reuses it. `generate` runs fine without a store — it resolves fresh each time;
the store only caches results. Run [`setup`](setup.md) to create the store and
install the AI-agent skills that fill in unknowns for you.

## Notes

- Determinism holds for a fixed set of resolutions. Because `vi.lib`
  auto-detection uses whatever LabVIEW is installed on the machine (see
  [SubVI & vi.lib resolution](subvi-resolution.md)), pass `--no-auto-vilib` for
  output that's identical across machines and in CI.
- Generate with Python 3.11, or 3.12.9 or later, when the package must run on
  Python 3.11. Python 3.12.0 to 3.12.8 write a string inside an f-string's
  braces with the f-string's own quote, which Python 3.11 cannot read;
  `generate` then prints `warning: Python 3.12.8 wrote N generated modules
  with an f-string Python 3.11 cannot read (the first is …)`. Those modules
  run on Python 3.12 and later.

## See also

- [describe](describe.md) — preview a VI's would-be Python signature without generating code.
- [setup](setup.md) — install the `.lvkit/` resolution store and AI-agent skills that assist with gaps from unknown primitives and vi.lib VIs.
- [SubVI & vi.lib resolution](subvi-resolution.md) — the resolution flags `generate` shares with the other commands.
