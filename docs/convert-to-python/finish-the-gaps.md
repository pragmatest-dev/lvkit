# Finish the gaps

A gap is a part of a VI that LVKit cannot convert. The rest is still written. Where the node would run, the code raises `NotImplementedError`, so a gap cannot pass unnoticed.

## List them

```bash
lvkit unresolved source/Classes/TestCase/run.vi
```

```text
# Gaps in run.vi

8 distinct gap(s): 0 unknown primitive(s), …, 8 VI(s) not found, 0 VI(s) or module(s) that cannot be converted.

## VIs that were not found
- Format Variant Into String__ogtk.vi — 10x in 4 VI(s)
…
```

With `--userlib path/to/user.lib` the same command prints `No gaps in run.vi.` Add `--format json` for a program to read.

## What to do for each kind

| `unresolved` calls it | What to do |
|---|---|
| VIs that were not found | Give the folder it belongs in (`--userlib`, `--vilib`, `--instrlib`) or put the file where its caller expects it |
| Unknown primitives | Add a mapping in `.lvkit/` |
| Unmapped vi.lib VIs | Name your `vi.lib` folder with `--vilib`, or add a mapping |
| Terminal-mapping gaps | Correct the terminal numbers in the mapping |
| Unwired inputs whose default is not known | Add the default NI documents to the mapping |
| Placeholder primitives | LVKit knows the function but has no Python for it. Write it |
| Nodes, VIs or modules that cannot be converted | Write it by hand |

## Keep a mapping in your project

```bash
lvkit setup . claude
```

This creates `.lvkit/`, which LVKit reads **before** its own mappings, and installs the `lvkit-resolve` [skill](../work-with-ai-agents/agent-skills.md). Ask your assistant to resolve one gap; it writes the mapping, and every later run uses it. You can also write the files by hand.

## Finish by hand

This is from `Create Test GUID.vi` without its OpenG folder. The message is shortened here:

```python
    for i in range(length):
        random_number = None
        {'High (1.00)': 90.0, 'Low (0.00)': 65.0}
        raise NotImplementedError("The VI 'Random Number - Within Range__ogtk.vi' … was not found …\ngap kind: missing_vi\nVI: Create Test GUID.vi\nnode: Random Number - Within Range__ogtk.vi\n…  Terminals the call wires:\n    - input index=0 type=NumFloat64\n    - input index=1 type=NumFloat64\n    - output index=4 type=NumFloat64")
        result = 0 if random_number < 0 else 255 if random_number > 255 else round(random_number)
        values.append(result)
```

Replace the `None` line, the wired values and the `raise` with code that sets `random_number`. Here that is a random number between `Low` and `High`. The message carries the VI, the node, the reason and the wired terminals, so you or an assistant can write it without running LVKit again.

## Good to know

- **Try the folders first.** Missing files are the gaps one flag can fix.
- **Regenerating overwrites hand edits.** Fix everything a mapping or folder can fix, then copy the package out and edit the copy.
- **A node's outputs are `None` before the `raise`**, so the lines after it show what they expect.
- **The dictionary just before the `raise` holds what is wired to the node**, by terminal name, or `input index=N` for a terminal without one. A gap with nothing wired has none.

## Next

[How LabVIEW maps to Python](how-labview-maps-to-python.md) · [SubVI and vi.lib resolution](../reference/subvi-resolution.md)
