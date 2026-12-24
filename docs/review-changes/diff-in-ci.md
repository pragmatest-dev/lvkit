# Diff in CI

Have your build report what changed in each VI and keep the pictures, so reviewers can read a pull request without LabVIEW.

## One VI

```bash
git show 3fb850d~1:source/Classes/TestCase/run.vi > before.vi
git show 3fb850d:source/Classes/TestCase/run.vi > after.vi
lvkit diff before.vi after.vi --before-original-path source/Classes/TestCase/run.vi --after-original-path source/Classes/TestCase/run.vi --no-auto-vilib
```

```text
…
+                 case (Unbundle By Name#2.isSkipped):
                    "True":
+                     addSkipped.vi#2(error in (no error)=case-structure#684.selector, test=CallTestMethod.vi#1.TestCase out, TestResult in=startTest.vi.TestResult in) -> error out, TestResult out
…
```
`--no-auto-vilib` stops LVKit using a LabVIEW install it finds on the machine, so every build server gives the same result.

## Exit codes

| Code | Meaning |
|---|---|
| 0 | Compared. **The VIs may or may not differ.** |
| 1 | Could not compare, for example a damaged file |
| 2 | Bad arguments or a missing path |
| 3 | Compared, but something, such as a subVI, could not be read |

## Did the VI change?

Check the JSON. Its `changes` list is empty when nothing is reported:

```bash
lvkit diff before.vi after.vi --before-original-path source/Classes/TestCase/run.vi --after-original-path source/Classes/TestCase/run.vi --format json | python3 -c 'import json,sys; sys.exit(1 if json.load(sys.stdin)["changes"] else 0)'
```

This exits 1 when there are changes. Don't test for the text `No changes detected.`: the short text leaves out connector pane changes, which need `-v`.

## Keep the pictures

This GitHub Actions workflow prints the changes and saves an HTML diff for each modified VI. The `lvkit` and `git` commands in its script were run locally; **the workflow itself has not been run**.

```yaml
name: vi-diff
on: pull_request
jobs:
  diff:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
        with:
          fetch-depth: 0
      - uses: actions/setup-python@v5
        with:
          python-version: "3.12"
      - run: pip install lvkit
      - name: Diff changed VIs
        env:
          BASE: ${{ github.event.pull_request.base.sha }}
        run: |
          before_dir=$(mktemp -d)
          mkdir -p vi-diff
          git diff --name-only -z --diff-filter=M "$BASE" HEAD -- '*.vi' '*.vim' '*.vit' '*.ctl' |
          while IFS= read -r -d '' vi; do
            before="$before_dir/before.${vi##*.}"
            git show "$BASE:$vi" > "$before"
            name=$(printf '%s' "$vi" | tr '/ ' '__')
            echo "== $vi"
            lvkit diff "$before" "$vi" --before-original-path "$vi" --no-auto-vilib
            lvkit diff "$before" "$vi" --before-original-path "$vi" --no-auto-vilib \
              --format html -o "vi-diff/$name.html"
          done
      - uses: actions/upload-artifact@v4
        with:
          name: vi-diff
          path: vi-diff
```

The job fails on any non-zero exit, including 3.

## Good to know

- **Only modified files are compared.** Added and deleted VIs have no second version.
- **The HTML files are self-contained.** Download and open them.

## Next

- [What counts as a change](what-counts-as-a-change.md)
- All options: [diff](../reference/diff.md)
