# Review changes in git

Git sees a VI as a binary file: `git diff` only says that it changed. You can see what changed before you commit, in VS Code or in the terminal.

## In VS Code

Install the [LVKit extension](../reference/vscode-extension.md):

```bash
code --install-extension pragmatest.lvkit
```

Right-click a changed VI in Source Control or the Explorer, or right-click the tab of an open VI, and choose **Open Visual Diff**. A working file is compared with the last commit. A version from git history is compared with the commit before it.

## In the terminal: the same diff

```bash
git show HEAD:source/Classes/TestCase/run.vi > before.vi
lvkit diff before.vi source/Classes/TestCase/run.vi --before-original-path source/Classes/TestCase/run.vi
```

With the change from commit `3fb850d` (skip a test from `setUp`) in your working copy:

```text
  case (error in (no error)):
    "No Error":
      case (Unbundle By Name#1.isSkipped):
        "False":
          case (startTest.vi.error out):
            "No Error":
+             Unbundle By Name#2(input cluster=CallTestMethod.vi#1.TestCase out) -> isSkipped
              case (CallTestMethod.vi#1.Test Method Error):
+               ▪ tunnel (isSkipped)
                "No Error":
+                 case (Unbundle By Name#2.isSkipped):
                    "True":
+                     addSkipped.vi#2(error in (no error)=case-structure#684.selector, test=CallTestMethod.vi#1.TestCase out, TestResult in=startTest.vi.TestResult in) -> error out, TestResult out
+                     ○ DBL constant
+                 Unbundle By Name#4(input cluster=CallTestMethod.vi#3.TestCase out) -> isSkipped
-                 x = isSkipped
…
```

[Compare two VIs](compare-two-vis.md) shows how to read it.

## Make git show VIs as text

To get text from `git diff`, `git show` and `git log -p`, run this once in your repository, with `lvkit` on your PATH:

```bash
lvkit setup --git-textconv
```

It does two things, and nothing else:

1. Adds `*.vi diff=lvkit`, `*.vim diff=lvkit` and `*.vit diff=lvkit` to `.gitattributes`.
2. Sets `diff.lvkit.textconv` (to `lvkit describe --format lvnet`) and `diff.lvkit.cachetextconv` in this repository's git config.

```bash
git show 3fb850d -- source/Classes/TestCase/run.vi
```

```text
…
-        function 'Unbundle By Name'#1433:
-          in 'input cluster' : Class{'TestCase.lvclass'} = case-structure#352::out0
-          out 'isSkipped' : Boolean
         subvi 'startTest.vi'#1567 : 'TestResult.lvclass:startTest.vi':
…
+                function 'Unbundle By Name'#4587:
+                  in 'input cluster' : Class{'TestCase.lvclass'} = 'CallTestMethod.vi'#819::'TestCase out'
+                  out 'isSkipped' : Boolean
…
```

This is a line diff of the whole diagram in [lvnet](../reference/lvnet.md), so it is longer than `lvkit diff`.

To undo it, delete the three lines from `.gitattributes`, then:

```bash
git config --remove-section diff.lvkit
git update-ref -d refs/notes/textconv/lvkit
```

The second command removes git's saved copies of the text.

## Good to know

- **Git reads old versions from a temporary file,** where subVIs can't be found. Terminals then show as `@0`, `@8` instead of names.
- **Before a commit, prefer `lvkit diff`.** In a working-copy `git diff`, only the old side loses its subVIs, so every subVI line shows as changed.
- **The git config is yours alone.** Each person runs the setup command.
- **`.ctl` files are not covered.** Use `lvkit diff`.

## Next

- [Diff in CI](diff-in-ci.md)
- [setup](../reference/setup.md)
