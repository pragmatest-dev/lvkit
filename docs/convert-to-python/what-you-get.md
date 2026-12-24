# What you get from a conversion

`lvkit generate` writes Python from a VI, class, library or folder. It is **experimental**, and coverage is incremental. Use it to start a port of logic you want to stop running in LabVIEW. It is one-way: the Python does not go back into a VI.

The output is ordinary Python. It does not import `lvkit` and LabVIEW never runs it. The same input, with the same dependency folders, gives the same code; no AI writes it.

## The package

Converting `Get Platform Path Separator.vi` from [JKI VI Tester](https://github.com/JKISoftware/JKI-VI-Tester) gives a folder named after the VI:

```text
get_platform_path_separator/
  __init__.py
  errors.py
  live_io.py
  panels.py
  variants.py
  utilities/
    __init__.py
    get_platform_path_separator.py
```

Below it, the folders follow your project's folders, and each VI is a function. The other files are support code the modules share. Where Python's standard library has no equivalent, the package lists third-party packages in `requirements.txt` at its root.

It runs like any Python:

```python
from get_platform_path_separator.utilities.get_platform_path_separator import (
    get_platform_path_separator,
)

print(get_platform_path_separator().platform_path_separator)
```

On Linux this prints `/`.

## What to expect

| Result | Meaning |
|---|---|
| `Complete: … no gaps` | Every node has Python. It does **not** mean the code has been tested |
| `Partial: … with gaps` | Some nodes raise `NotImplementedError` when reached |

A **gap** is anything LVKit cannot convert: an unknown primitive, a missing subVI, a property with no Python meaning and so on. See [Finish the gaps](finish-the-gaps.md).

## When not to convert

- You only need to read, review or diff the VI. [Describe it](../understand-a-vi/describe-a-vi.md) or [compare two versions](../review-changes/compare-two-vis.md) instead.
- You need the front panel to look and behave as it does in LabVIEW.
- The result must be trusted without tests. Test it against what the VI does.

## Good to know

- **Generated code follows LabVIEW's behaviour, not Python habit.** Errors are values passed along, and a VI returns a result object. Tidying that up is your job afterwards.
- **The output folder for an input is deleted and written again on every run.** Do not edit there and regenerate.
- **The code does what your VIs do.** A VI that deletes a file converts to Python that deletes a file. Read it before you run it.

## Next

[Convert a VI](convert-a-vi.md) · [How LabVIEW maps to Python](how-labview-maps-to-python.md)
