"""A dict ``python_code`` is authored in the order of the entry's output
terminals (sorted by connector-pane index): the generator pairs each output with
the expression at the same position, so an entry whose keys are in another order
gives an output the wrong expression."""

from __future__ import annotations

import json
from pathlib import Path

from lvkit.codegen.ast_utils import to_var_name

_DATA = Path(__file__).parent.parent / "src" / "lvkit" / "data" / "primitives"
_DIRECTIVES = ("_body", "_import")


def _dict_entries():
    for path in sorted(_DATA.glob("*.json")):
        for prim_id, entry in (
            json.loads(path.read_text()).get("primitives", {}).items()
        ):
            if isinstance(entry.get("python_code"), dict):
                yield path.name, prim_id, entry


def test_dict_python_code_keys_follow_the_output_order():
    wrong = []
    for file, prim_id, entry in _dict_entries():
        keys = [to_var_name(k) for k in entry["python_code"] if k not in _DIRECTIVES]
        outputs = sorted(
            (t for t in entry["terminals"] if t["direction"] == "out"),
            key=lambda t: t["index"],
        )
        names = [to_var_name(t["name"]) for t in outputs]
        # A key that names an output must sit at that output's position; a key
        # that is only a label (not an output name) cannot be checked.
        if any(key in names and names.index(key) != i for i, key in enumerate(keys)):
            wrong.append(f"{file} {prim_id} {entry['name']}: {keys} vs outputs {names}")
    assert not wrong, "\n".join(wrong)
