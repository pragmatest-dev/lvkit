# Quickstart

Read a VI, draw its block diagram and ask a question about its whole project, without opening LabVIEW. You need git, Python 3.11 or newer and about five minutes.

## Get an example project and install LVKit

```bash
git clone https://github.com/JKISoftware/JKI-VI-Tester
cd JKI-VI-Tester
pip install lvkit
```

For a virtual environment and other ways to install, see [Install](install.md).

## Describe a VI

```bash
lvkit describe source/Classes/TestCase/run.vi
```

```text
# Classes/TestCase/run.vi

  run(TestCase in: TestCase.lvclass, TestResult in (None: Create New): TestResult.lvclass, RunGlobalSetup: TF, RunGlobalTearDown: TF, error in (no error): Error) -> TestCase out: TestCase.lvclass, TestResult out: TestResult.lvclass, error out: Error
…
## Inputs
  TestCase in: TestCase.lvclass (required)
  TestResult in (None: Create New): TestResult.lvclass
  RunGlobalSetup: TF
  RunGlobalTearDown: TF
  error in (no error): Error
…
```

This is the connector pane, with types and which terminals are required. The rest of the report lists the VI's properties, its class, comments, subVIs, case structures and nodes.

## Draw the block diagram

```bash
lvkit render source/Classes/TestCase/run.vi --format html -o run.html
```

```text
Rendered run.html
Complete
1 control(s) record no label and are named control_<uid> (--format json lists them)
```

Open `run.html` in a browser. You can zoom, pan, switch case frames, and switch between the block diagram and the front panel. `Complete` means nothing went wrong. The line under it is a note: one control in this project has no label, so LVKit named it.

## Ask about the whole project

What would you break by changing this VI?

```bash
lvkit blast-radius source/Classes/TestCase/run.vi .
```

```text
20 transitive dependent(s) of source/Classes/TestCase/run.vi:
  source/Classes/TestCase/debug.vi
  source/Classes/TestRunner/run.vi
  source/Classes/TestSuite/run.vi
  source/Classes/TextTestRunner/run.vi
  source/Programmatic API/Programmatic API Tree.vi
…
```

These are the VIs that call `run.vi`, directly or through another VI. The `.` names the project. The first such command reads every VI in it and takes longer (about a minute here); after that only changed files are read again.

## Next

- [View a block diagram](../understand-a-vi/view-a-block-diagram.md) of your own VI
- [Compare two versions of a VI](../review-changes/compare-two-vis.md)
- [Ask questions about a project](../explore-a-project/ask-questions-about-a-project.md)
