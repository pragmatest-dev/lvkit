# Control reference versus variable access

`property_write_read_harness.vi` was authored in 64-bit LabVIEW 2020.
Its diagram passes a reference to a Numeric control named `target` into a
subVI. The test reads the harness diagram alone, so the subVI is unnecessary.
The reference at UID 98 must carry no variable read/write access. The positive
read/write regression uses the repository's existing Shared Variable sample
from issue #149. Contributed under Apache License 2.0.

SHA-256 `3669415e863cf17c1870e640aa7713e97954659725b1672d0c08b9aad9e51272`.

Run `uv run pytest -q tests/test_index_sql.py tests/test_shared_variable_library.py`.
