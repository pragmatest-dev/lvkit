# Direct dependency provenance

These two small VIs were authored in 64-bit LabVIEW 2020 for an earlier
contribution. The harness wires a Numeric control reference and a U32 value to
the subVI. The subVI writes and reads the Numeric control's Value property.
This fixture is contributed under Apache License 2.0.

| File | SHA-256 |
|---|---|
| `property_write_read_harness.vi` | `3669415e863cf17c1870e640aa7713e97954659725b1672d0c08b9aad9e51272` |
| `property_write_read.vi` | `896b63fabfac6d64c982eb9b93e03a59c8cffdb8c145e1f578665893023821e3` |

Run `uv run pytest -q tests/test_cli_stored_path.py -k dependency_provenance`.
The harness records `./property_write_read.vi`. The test moves the subVI to a
test search path and checks both the saved reference and the actual file's hash.
