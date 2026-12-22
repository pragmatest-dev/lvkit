# Contributing to lvkit

Bug reports, reproduction VIs and pull requests are welcome. For the development
workflow, code style, and how to add primitive or vi.lib mappings, see
[`CLAUDE.md`](CLAUDE.md).

## Submit small VIs

lvkit is built without LabVIEW. Its maintainers don't use LabVIEW to work out
how VIs are stored; everything comes from NI's public documentation and from
VIs people share. A small VI that shows one thing is the most useful
contribution you can make.

- **With an issue:** attach the smallest VI that shows the problem, zipped
  (GitHub does not accept `.vi` files as attachments), with a
  screenshot of its block diagram or front panel as LabVIEW shows it. A VI
  with a screenshot is the most helpful thing you can send: the screenshot
  shows us what lvkit should produce. If you can't take one, describe in words
  what LabVIEW shows and what lvkit got wrong (a description written by your
  AI assistant is fine).
- **With a pull request:** add a small VI that shows the case your change
  handles, as the test for it.
- **Any time:** a VI built to show one construct lvkit gets wrong or doesn't
  read yet (a structure, a node, a type, a setting) is welcome in an issue,
  even without a bug report.

A VI you attach or add is contributed under the Apache License 2.0, the
license of this repository. It is kept in `tests/corpus/issues/` as a test, so
the behaviour it shows stays fixed. Send only VIs you made and can license this
way: not NI's own vi.lib VIs and not code from your employer you can't share.
If you can't license a VI this way, say so and we'll keep it out of the
repository. If you can't share the VI at all, screenshots of it as LabVIEW
shows it still help a lot: attach them to the issue on their own.

## Review hold on pull requests

- **A pull request that fixes a reported issue stays open for at least 24 hours
  before it is merged.** This gives the person who reported the issue time to
  test the fix and comment. The 24 hours restart after any later push you
  should see. Anything found in that time is fixed in the same pull request.
- **A contributed pull request that we change stays open for 24 hours after our
  push**, so the contributor can confirm the changes. The pull request
  description says what we changed.

Other pull requests (our own fixes, features, docs and cleanup) have no hold.
