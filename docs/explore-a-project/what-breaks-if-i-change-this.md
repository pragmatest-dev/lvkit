# What breaks if I change this?

Before you change a connector pane or a subVI's behaviour, find who depends on it. Three commands answer this from the project index. Each takes the VI, then any path in the project.

## Who calls it directly?

```bash
lvkit callers source/Classes/TestCase/run.vi .
```

```text
source/Classes/TestCase/debug.vi
source/Classes/TestRunner/run.vi
source/Classes/TestSuite/run.vi
source/Classes/TextTestRunner/run.vi
```

## Who is affected, however indirectly?

```bash
lvkit blast-radius source/Classes/TestCase/run.vi .
```

```text
20 transitive dependent(s) of source/Classes/TestCase/run.vi:
  source/Classes/TestCase/debug.vi
  source/Classes/TestRunner/run.vi
…
  source/Programmatic API/Run Tests.vi
  source/Tests/Framework Test.vi
  source/User Interfaces/EXE Test.vi
…
```

This is your retest list. `--depth 1` or `--depth 2` limits how far up it goes.

## What does it call?

```bash
lvkit callees source/Classes/TestCase/run.vi .
```

```text
source/Classes/TestCase/closeMethodViReference.vi
source/Classes/TestCase/defaultTestResult.vi
source/Classes/TestCase/globalSetUp.vi
…
source/Utilities/Get LVClass Name from TD.vi
```

## When the name is wrong or shared

A project often has several VIs with one name. LVKit lists them and you pick:

```bash
lvkit callers run.vi .
```

```text
callers: 'run.vi' names 4 VIs in the index; give a path or a qualified name
    source/Classes/TestSuite/run.vi
    source/Classes/TestRunner/run.vi
    source/Classes/TextTestRunner/run.vi
    source/Classes/TestCase/run.vi
```

A qualified name such as `TestCase.lvclass:run.vi` works too. A VI that isn't there is an error (exit code 1):

```text
callers: 'NoSuchVI.vi' was not found in the index
```

A VI that exists but has no callers gives an empty answer and a note (exit code 0):

```text
note: source/build.vi has no callers in the index
```

## Good to know

- **"No callers" does not mean unused.** It may be a top-level VI, or one started by Call By Reference, VI Server or an asynchronous call. Those are not in the call list, so search for them before you delete anything.
- **Callers outside the project are unknown to it.** Test code in another repository is not listed.
- **The first command builds the index** and takes longer. See [Ask questions about a project](ask-questions-about-a-project.md).

## Next

- [Compare two VIs](../review-changes/compare-two-vis.md) after the change
- All options: [callers, callees, blast-radius](../reference/callers.md)
