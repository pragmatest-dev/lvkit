# Convert a VI

This converts a VI and everything it calls. Read [What you get](what-you-get.md) first. The example is `TestCase`'s `run.vi` from [JKI VI Tester](https://github.com/JKISoftware/JKI-VI-Tester), run from the folder you cloned it into.

## 1. Convert

```bash
lvkit generate source/Classes/TestCase/run.vi -o out
```

```text
…
  vilib: 0
  ast:   36
Partial: 36 VIs generated, 12 with gaps (13 gaps) — see warnings
…
```

Some of those VIs call OpenG, which is not in the project. Each warning names the VI, the node and the reason.

## 2. Say where the libraries are

```bash
lvkit generate source/Classes/TestCase/run.vi -o out --userlib path/to/user.lib
```

```text
…
  vilib: 0
  ast:   65
Complete: 65 VIs generated, no gaps
Complete
…
```

With the OpenG folder given, all the gaps in this example are gone, and more VIs are converted because OpenG's own come too. `--vilib` and `--instrlib` do the same for the other LabVIEW folders. See [Where LVKit looks for subVIs](../fundamentals/where-lvkit-looks-for-subvis.md).

## 3. Read the exit code

| Exit | Meaning | Output |
|---|---|---|
| `0` | Every VI converted | Complete |
| `3` | Gaps, or a VI that could not be read | Written; finish it |
| `1` | Stopped: a write failure, an LVKit error, or `--fail-fast` | Incomplete |
| `2` | Bad command or input path | None |

Add `--fail-fast` to stop at the first problem instead of waiting for a long run.

## 4. Run what you got

A small VI is the quickest way to see working output:

```bash
lvkit generate "source/Utilities/Convert Relative to Absolute Project Paths.vi" -o out
```

```python
from pathlib import Path
from convert_relative_to_absolute_project_paths.utilities.convert_relative_to_absolute_project_paths import (
    convert_relative_to_absolute_project_paths as convert,
)

result = convert(project_file=Path("/work/demo"), vi_relative_paths=["Tests/a.vi", "b.vi"])
print(result.vi_absolute_paths)
```

Run it with `out` as the current folder:

```text
[PosixPath('/work/demo/Tests/a.vi'), PosixPath('/work/demo/b.vi')]
```

Controls on the connector pane are keyword arguments; indicators are fields of the result.

## Good to know

- **`-o` names the parent folder.** LVKit makes a folder in it named after the input, and **deletes that folder first** on every run. A file you added there is lost.
- **A class member converts with its whole class**, so converting one VI can write many.
- **Copy a finished module out before editing it.**

## Next

[Finish the gaps](finish-the-gaps.md) · [generate reference](../reference/generate.md)
