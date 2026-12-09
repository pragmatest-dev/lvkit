# Array addition migration verification

`array_add_literal.vi` was authored in 64-bit LabVIEW 2020 SP1
(20.0.1f1). It adds a fixed array `[0, -2, -2]` to the input array
`bank`. The two expected cases were captured using LabVIEW's VI Server
with reset, input readback, synchronous Run, and output readback.
Contributed under Apache License 2.0.

SHA-256 `d3be5966ead3d5121b6b16866d44977336ffcec3f75b1de11cf5d92921a06d65`.

Run `uv run lvkit verify tests/corpus/migration/verify/cases.json --run-python`.
This regenerates and executes only the included arithmetic VI. The test
also checks that a wrong expected value returns a nonzero exit code.
