# Explore a class or library

`lvkit structure` lists what is in a `.lvclass`, `.lvlib`, `.lvproj` or folder, so you know where to look before reading VIs. It lists members; it does not read block diagrams. For who calls what, [ask about the project](../explore-a-project/ask-questions-about-a-project.md).

## A class

```bash
lvkit structure source/Classes/TestCase/TestCase.lvclass
```

```text
Class: TestCase
  Private Data: TestCase.ctl
  Methods:
    - testMethod (private) [static]
    - openMethodViReference (private) [static]
…
    - globalSetUp (public)
    - TestCase_Init (public) [static]
…
```

You get each method's access scope, and `[static]` for methods that are not dynamic dispatch. A child class also shows an `Inherits:` line.

## A library

```bash
lvkit structure source/Libraries/VITesterUtilities.lvlib
```

```text
Library: VITesterUtilities
  Version: 1.0.0.0
  Members (46):
    - Get LVClass Name from TD.vi [VI]
    - Load Test Case from File.vi [VI]
…
```

## A project or folder

```bash
lvkit structure source/VIUnit.lvproj
```

```text
Project Structure: source/VIUnit.lvproj
  Libraries: 6 (97 VIs)
  Classes: 22 (188 VIs)
  Standalone VIs: 88
  Total VIs: 310

Classes:
  - TestCase (31 methods)
  - TestLoader (10 methods)
…
```

A `.lvproj` lists what the project declares. A folder lists what is on disk, so the counts differ: `lvkit structure source` finds 536 VIs.

Add `--json` to any of these for a script.

## Draw the dependencies

`lvkit visualize` draws which VIs depend on which, as an interactive graph. It needs an extra package:

```bash
pip install "lvkit[visualize]"
lvkit visualize source/Classes/TestCase/TestCase.lvclass --mode deps --open
```

The graph is written to `outputs/graph.html`; `-o` changes that. Without the extra you see this, and the exit code is 1:

```text
warning: Classes/TestCase/TestCase.lvclass: visualize: pyvis is not installed; run: pip install pyvis
…
```

`--mode dataflow`, the other mode, graphs the inside of one VI. Given a class or folder it graphs only the first VI loaded.

## Next

- [Make documentation](make-documentation.md) with a page per VI
- All options: [structure](../reference/structure.md), [visualize](../reference/visualize.md)
