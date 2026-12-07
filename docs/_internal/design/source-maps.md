# A generated module has a source map: each line of Python names the block-diagram node it came from

APPROVED 2026-12-07 by the maintainer, for PR #346 (`lvkit generate --source-map`). "What the PR has
that changes" lists what was changed from the contributor's first version.

## What LabVIEW represents

- **Who owns a node's identity: the VI file.** Every object on a block diagram (a function, a
  subVI call, a structure, a terminal) has a uid that LabVIEW writes into the saved VI. The uid is one
  numbering per VI, shared by the front panel and the block diagram (`netlist-language.md:155`), so a
  uid is unique inside its VI and is the node's identity in lvnet and in a diff
  (`netlist-language.md:578`).
- **How long it lives: while the VI is saved as it is.** Saving the VI again can renumber the uids
  (LabVIEW decides this, not lvkit). A source map therefore belongs to one saved state of one VI and
  one written module: it records the SHA-256 of the VI file and of the Python file it describes, and a
  reader treats a map whose digests do not match the files it sits beside as stale.
- **How LabVIEW code reaches a node: by position on the diagram, never by name.** A LabVIEW
  programmer finds "the Divide on that diagram"; lvkit's views name that node by its handle
  (`'Divide'#43` in `lvkit describe --format lvnet -v`). The uid after the `#` is the node's identity;
  the map names a node by that uid, so a map entry points at the one lvnet line that carries `#<uid>`.
- **Containment.** A node inside a structure belongs to one frame of that structure (a case, an event
  frame, a disable frame, a sequence frame). The map names the structure and the frame the node sits
  in, as lvnet does.

Purpose: a person or an AI reading a generated module, or a traceback from it, finds the node a
line came from; and from a node of lvnet finds the lines that run it.

## The design

1. **The map is a separate file.** `lvkit generate --source-map` writes `<module>.py.map.json` beside
   each module that holds block-diagram statements. The generated module is byte-identical with and
   without the flag and imports nothing from lvkit (CLAUDE.md `:74`). The conversion is one-way
   (CLAUDE.md `:68`): the generated code never runs with LabVIEW or lvkit, nothing in the module
   refers to the map, and the map is a development aid for the people (or AI) porting the VI.
2. **A node is named by its uid, written as lvnet writes it after `#`.** `origin.node` is `"#43"`,
   `origin.structure` is `"#139"` (or `null`). The name part of a handle (`'Divide'`) is already on the
   lvnet line the uid points to (`netlist-language.md:578`: the uid is unique in the VI), so the map does
   not repeat it; building it would couple `generate` to the lvnet view (ARCHITECTURE.md:16-27: views
   project the graph, none runs through another's code). A reader finds the node with
   `lvkit describe --format lvnet -v` and a search for `#43`.
3. **Only statements with an origin are listed.** A line no entry covers has no origin: imports, class
   scaffolding, the `def` and `return`, the `panel` statements, the `if` of an error guard. No warning is
   printed for it; it is not a conversion gap (CLAUDE.md `:77` governs what generation cannot
   convert). A compound statement that has an origin covers its block; the statements inside it that
   have their own origin nest in it, and the innermost entry covering a line is that line's origin. A
   node the generator writes as an expression inside the statement that reads it (an Unbundle By
   Name, a Build Array feeding a loop output tunnel), or whose statement the optimizer merged into the
   line that reads it, has no entry; the line carries the origin of the statement it sits in. Every
   node whose generated code is a statement has an entry: the one place a node's code is generated
   (`codegen/nodes/__init__.py` `generate`) marks it.
4. **Joined modules are mapped.** A polymorphic VI's module and the module of a `.vim`'s saved copies
   hold the bodies of several VIs. An origin whose VI differs from the map's top-level `vi` carries
   `"vi"`, named as the top-level one is (rule 5); otherwise `vi` is omitted. `vi_sha256` is of the
   top-level VI.
5. **Paths are the stored form.** `vi` is the VI named as every other view names it
   (`InMemoryVIGraph.key_label` -> `RunSettings.label`, `graph/load_problems.py:144`,
   `run_report.py:302`): project-relative, or `<vilib>/...`, `<userlib>/...`, `<instrlib>/...`; a
   VI inside an `.llb` is the archive's label plus its name (`RunSettings.label`, `run_report.py:318-320`;
   `vi_file_path`, `llb_origin.py:41`, is absolute and is not used); never absolute, never a path in the
   extraction cache (CLAUDE.md `:93`).
6. **Modules with no block-diagram statements get no map.** A Global VI, a class module and a
   type-definition module are written from the file's data, not from nodes (`pipeline.py:1373`,
   `codegen/type_module.py`, `codegen/global_module.py`); `docs/reference/generate.md` says so.
7. **The two digests tell a reader what changed.** `python_sha256`: the module was edited after
   generation (generated code is meant to be edited further), so line numbers may have moved.
   `vi_sha256`: when the reader has the VI, a different digest says the VI was saved again and its uids
   may have changed.
8. **Problems go through the one reporter.** A VI that cannot be read is the run's existing problem
   (`UnreadableVIError` -> `problem_for_exception`, `run_report.py:203,236`) and no map is written. The
   check that the written Python has the statements the generator built is an lvkit error recorded
   against the VI through `_record_failure` (`pipeline.py:698`, `LVKIT_ERROR`, hint to report it,
   exit 1), never a bare exception. A map problem never removes the module: the module is complete
   without its map, so it is written first and the map after it. The run continues (CLAUDE.md
   `:86-87`).
9. **One holder for the flag.** `CodeGenContext.map_statements` (`codegen/context.py:122`) is the only
   place the flag lives during building. Hashing the files and writing the map live in
   `codegen/source_map.py`; `pipeline.generate_python` calls one function of it per module and holds
   no hashing or JSON.

## The map's shape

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

- `line` / `end_line`: one-based lines of the written module, inclusive.
- `origin.node`: the node's uid with `#`. `origin.structure`: the uid of the structure the node sits
  in, `null` on the VI's own diagram. `origin.vi`: only in a joined module, for a VI other than the
  top-level one.
- `origin.frame`: the frame's position in its structure, as a string: the graph node's own `frame`
  (`frame_key`, `graph/operations.py:343`: a case, disable or event frame's position, a sequence
  frame's index), the same for every frame kind; `null` when `structure` is `null` or the structure has
  no frames (a loop). It is a position, not the selector value: a case frame's `selector_value` holds
  only its first value or a display token (`models.py:1678-1688`), so it cannot name a multi-value,
  range or Default frame on its lvnet line. To find it in `lvnet -v`: open the block of the structure
  `structure` names; lvnet writes its subdiagrams in stored order (`netlist-language.md:516`), one line
  per frame (`case <values>:`, `frame <i>:`, or an event `case …:` line, one frame per line even
  when it lists several events, `netlist-language.md:534`), so frame `"3"` is the fourth such line.
  A statement that writes an indicator at frame entry has the structure as `node` and as `structure`, and the frame
  (`builder.py:281-283`).
- Spans are sorted by `line`, then larger `end_line` first, so an enclosing statement comes before what
  it contains.

### The real example

`lvkit generate tests/corpus/migration/source-map/real64_divide.vi -o outputs/sm346 --source-map
--no-auto-vilib` (the PR's fixture, authored in LabVIEW 2020 SP1; `PROVENANCE.md`) writes
`real64_divide.py` and its map. Line 12 of the module:

```
quotient = numerator / denominator if denominator else math.nan if numerator == 0 or math.isnan(numerator) else math.copysign(math.inf, numerator) * math.copysign(1.0, denominator)
```

`lvkit describe tests/corpus/migration/source-map/real64_divide.vi --format lvnet -v` (the first
line of that block is line 9 of its output):

```
    function 'Divide'#43 with (primitive-id=1053):
      out 'x/y'@0 : DBL
      in 'y'@1 : DBL = front-panel::'denominator'
      in 'x'@2 : DBL = front-panel::'numerator'
    front-panel::'quotient' = 'Divide'#43::'x/y'
```

The entry's `"node": "#43"` finds `'Divide'#43`: line 12 is the Divide. Every other line of the module
(the imports, the `def`, `return`, the `panel` statement) has no entry.

## Recorded design this touches

| Recorded | Where | Here |
|---|---|---|
| Generated code is native Python, imports nothing from lvkit, no registry or table re-implements LabVIEW | CLAUDE.md `:68`, `:74` | KEPT: the module is byte-identical with and without the flag; the map is a file, not code. No runtime helper (CLAUDE.md `:80` is not engaged). |
| The conversion is one-way: generated code never runs with LabVIEW or lvkit | CLAUDE.md `:68` (native-Python section) | KEPT: the map is a development aid for the people porting the VI; nothing in the module refers to it. |
| The package mirrors the project's folder hierarchy; one module per graph node | CLAUDE.md `:72`; ARCHITECTURE.md `:323` | EXTENDED: the map sits beside its module under the same path, so it moves with the package. |
| One rule for every gap: warn at generation, raise at run time | CLAUDE.md `:77`; ARCHITECTURE.md `:330` (`catch_gap`) | KEPT: a line with no origin is not a gap and prints no warning. A node that is a gap has its `raise` statement marked with the node (`nodes/__init__.py:91`). |
| One rule for problems; one reporter; exit codes 0/1/2/3 | CLAUDE.md `:78`, `:86-87`; ARCHITECTURE.md `:421` | KEPT: through `_record_failure`. |
| A VI that fails in generation writes `<module>.error.py` instead of the module | `pipeline.py:1525-1530` | EXTENDED: a failure of the map alone does not take this path; the module is written first. |
| A path is a field written the way LabVIEW stores it; never the extraction cache; an `.llb` member by its archive | CLAUDE.md `:93-94`; ARCHITECTURE.md (Result paths) | KEPT: `vi` is `key_label(vi_key)`. |
| A node's uid is unique in the VI and is its identity (lvnet handle `'<name>'#<uid>`) | `netlist-language.md:296,578` | KEPT: the map carries the uid after `#`, not the handle. |
| Views are projections of the one graph; none goes through another view's renderer | ARCHITECTURE.md `:16-27` | KEPT: no lvnet code or netlist model is used by `generate` for the map. |
| A node's container and frame come from the graph node (`node.parent`, `node.frame`) | `graph/models.py:70`; `source_map.py:20-30`; the index records the same (`index/build.py:757`) | KEPT: the origin's `structure` and `frame` read those two fields as they are (`frame` is the position, `frame_key`, `graph/operations.py:343`); the PR already stores them so. |
| Codegen is byte-reproducible; sorted order wherever order is observable | `code-style.md:101` | KEPT: spans are sorted by position; fixed key order in the JSON. |
| Types over dicts | `code-style.md:65` | KEPT: `StatementOrigin`, `SourceSpan` frozen dataclasses. |
| The AST optimizer rewrites the module before it is unparsed | `ast_optimizer.py:798` | EXTENDED: the map is read after it, from the surviving statements; the optimizer gets no tracking. |
| `write_instance_module` writes the module of a `.vim`'s saved copies | `pipeline.py:1216` | EXTENDED: it maps (rule 4). |
| The polymorphic module joins variant bodies after re-parsing them | `pipeline.py:~790-915` (`ast.parse(code)` at `:856`, joined text re-parsed and unparsed at `:909-912`) | EXTENDED: origins must survive the join (changes, below). |
| Documentation of `generate` | `docs/reference/generate.md:42-50` | EXTENDED: text changes (below). |
| Parallels an existing mechanism | `_lvkit_origin` on AST statements (`source_map.py:48`) beside `GapLog` | Named: `GapLog` records a report line per gap; the origin records a position per statement; separate jobs. |

## What the PR has that changes under these decisions

- **Node name.** The PR writes `node_uid: "43"` and `parent_uid` (`source_map.py:18-30`, from
  `<vi path>::<uid>`, `graph/core.py:392`). Changes to `node: "#43"` and `structure: "#139"`: the uid
  with `#`, no handle text and nothing from the lvnet code.
- **Frame.** The PR stores `node.frame`, the frame's position as a string, as it is
  (`source_map.py:20-30`); kept as is.
- **Only statements with an origin.** The PR already lists only those (`source_map.py:59-68`); kept.
- **Joined modules.** The PR requests spans only for ordinary VI modules (`pipeline.py:1472-1477`) and
  its docs call joined modules "outside this mapping" (`generate.md:48`). Changes to: the polymorphic
  module and `write_instance_module` map too. The real cost: a variant's body is built by
  `build_module`, then re-parsed from text (`pipeline.py:856`) and its statements are copied into the
  joined text, which is re-parsed and unparsed again (`:909-912`), so the origins that
  `build_module` attached are lost at the first re-parse. They must be kept across the join: each
  variant's statements keep their origin (with the variant's `vi`) as they are moved, the shared
  module parts and dedup (`ModuleParts`, `written`) are handled, and the final lines are read from the
  joined module. The passes run on the joined text (`pipeline.py:909-911`) are
  `remove_duplicate_imports`, `remove_unused_imports`, `merge_variants_imports` and
  `share_type_constants`. The first three only drop or merge import statements, which carry no origin
  (`ast_optimizer.py:155-312,774-797`). `share_type_constants` rewrites expressions inside statements and
  inserts new definitions after the imports (`type_constants.py:83-111`), and moves no statement. So none
  moves a statement that has an origin, and none needs to carry one; what must change is the text
  round trip before them, so the joined module is built from the variants' parsed statements with
  their origins. `write_instance_module` (`pipeline.py:1216`) calls the same joiner,
  `_generate_polymorphic_module` (`:1258`), so one change serves both. This is the largest change
  here.
- **Modules with no node statements.** Not mapped (rule 6); the PR already skips Global VIs
  (written by the ordinary branch, `builder.py:116`, skipped for the map at `pipeline.py:1475`) and
  calls no map code for class and type modules (`pipeline.py:1373`: classes and typedefs only); kept. `generate.md` states it.
- **Flag holder.** `CodeGenContext.map_statements` (`builder.py:132`) stays the one holder;
  `getattr(args, "source_map", False)` (`cli.py:2179`) becomes `args.source_map` (the flag is always
  defined, `cli.py:559`).
- **Hashing and writing.** Inline in `generate_python` (`pipeline.py:1491-1506`). Changes to one function
  of `codegen/source_map.py` taking the module path, the VI's source path and its label; `pipeline.py`
  holds no `sha256_file` and no map `UnreadableVIError`.
- **The error path.** The PR raises `UnreadableVIError` before the module is written (`pipeline.py:1491-1503`)
  and `source_spans` raises a bare `ValueError` inside `build_module` (`source_map.py:58`); both reach
  the branch that writes `<module>.error.py` instead of the module (`pipeline.py:1525-1530`). Changes to:
  module first; a later failure is recorded through `_record_failure` (`UNREADABLE` or `LVKIT_ERROR`),
  no map file is left, the module stays. The check raises a `CodeGenError` (`codegen/errors.py:16`).
- **Kept as the PR has them.** `version`, `vi`, `vi_sha256`, `python_sha256`, `spans[].line` /
  `end_line`; origins attached while building by `mark()` / `mark_origin()` (`nodes/__init__.py:87,91`,
  `error_flow.py:305-307`, `builder.py:281-293`); first mark wins (`source_map.py:47`); locations fixed
  and unparse before lines are read (`builder.py:162-165`).
- **Documentation.** `docs/reference/generate.md:42-50` lists joined modules as outside the mapping and
  describes `spans` without the shape. Changes to: the file shape above, the two digests and what a
  reader does with each, and that Global VI, class and type-definition modules have no map.
- **Tests.** `tests/test_codegen_source_map.py` asserts `"node_uid": "43"` (`:51-52`); it changes to
  `"#43"`, adds the byte-identity check for `real64_divide.vi` (it exists for `SV Sample.vi`, `:77`),
  a case frame's `frame` value, a polymorphic module's origins carrying `vi`, a `.vim` copy's map, no
  map for a Global VI, class and type module, that every node whose generated code is a statement
  has a span, with the optimizer off (this guards a forgotten `mark()`;
  code-style: an unknown node is an error, not silence), and that a failed hash leaves the module and records a
  problem (exit 3, as `:56-59`).

## Open questions

None.
