# Provenance — issue #376 repro

- **Source:** https://github.com/pragmatest-dev/lvkit/issues/376
- **Reporter:** an lvkit user, attached as a bug reproduction.
- **License:** Apache License 2.0 — contributed as a reproduction attached to the
  issue, included here as a regression fixture under the repo's license (see
  `tests/corpus/issues/README.md`). The reporter was told on the issue that the
  files stay in the repository under this license unless they object
  (https://github.com/pragmatest-dev/lvkit/issues/376#issuecomment-7819443751).
- **Files:**
  - `A/case.vi` (unmodified bytes), the version before the change.
    sha256:
    `de3d2c890bace5990964779f8f56787b8e24482cfc0415cabe8adf594de65c53`
  - `B/case.vi` (unmodified bytes), the version after it.
    sha256:
    `36718f69ccd5a59bbabc6e65acf1c3e7844cc1a8a8a7951902846ec9ee2eab00`

## What it reproduces

Two versions of one VI whose only change is the wire into a case output tunnel
in frame "1" of a Case Structure: `x+1` in `A`, `x-1` in `B`. `lvkit diff`
reported no changes. Fixed by comparing wires on the terminals they connect,
including each frame's tunnel face, so the diff shows the rewire under frame
"1". See `tests/test_diff_frame_tunnels.py`, `tests/test_render_wire_sink.py`
and the case.vi test in `tests/test_diff_viewer_browser.py`.
