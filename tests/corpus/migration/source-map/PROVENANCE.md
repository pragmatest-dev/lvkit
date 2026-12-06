# Divide statement source mapping

`real64_divide.vi` was authored in LabVIEW 2020 SP1 64-bit (20.0.1f1).
Two DBL controls feed a single Divide primitive (node UID 43), whose output is
wired to the `quotient` indicator. Contributed under Apache License 2.0.

SHA-256 `e771ed6df3f9932513f423e1c55d7f1b616334be6f3e683651fcf6e0da38ad89`.

Run `uv run pytest -q tests/test_codegen_source_map.py`. The test resolves
the Python statement performing the division back to UID 43.
