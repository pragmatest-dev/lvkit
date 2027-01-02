"""Run trusted generated Python in a separate interpreter for one VI."""

from __future__ import annotations

import dataclasses
import importlib
import json
import math
import sys
from contextlib import redirect_stdout
from enum import Enum
from pathlib import Path
from typing import Any


def decode(value: Any) -> Any:
    if isinstance(value, list):
        return [decode(item) for item in value]
    if isinstance(value, dict):
        if value.keys() == {"$tuple"}:
            return tuple(decode(item) for item in value["$tuple"])
        if value.keys() == {"$float"} and value["$float"] in ("nan", "inf", "-inf"):
            return float(value["$float"])
        return {key: decode(item) for key, item in value.items()}
    return value


def encode(value: Any) -> Any:
    if isinstance(value, Enum):
        return encode(value.value)
    if dataclasses.is_dataclass(value) and not isinstance(value, type):
        return {
            field.name: encode(getattr(value, field.name))
            for field in dataclasses.fields(value)
        }
    if isinstance(value, tuple):
        return {"$tuple": [encode(item) for item in value]}
    if isinstance(value, list):
        return [encode(item) for item in value]
    if isinstance(value, dict):
        return {key: encode(item) for key, item in value.items()}
    if isinstance(value, float) and not math.isfinite(value):
        return {"$float": str(value)}
    return value


def main() -> None:
    request = json.load(sys.stdin)
    package_root = Path(request["package_root"])
    sys.path.insert(0, str(package_root.parent))
    cases = []
    with redirect_stdout(sys.stderr):
        module = importlib.import_module(request["module"])
        function = getattr(module, request["function"])
        for case in request["cases"]:
            inputs = {key: decode(value) for key, value in case["inputs"].items()}
            writes: list[list[Any]] = []
            if case["record_writes"]:
                live_io = importlib.import_module(f"{package_root.name}.live_io")

                class Recorder(live_io.LiveIO):
                    def write(self, name, value):
                        writes.append([encode(name), encode(value)])

                inputs["live_io"] = Recorder()
            cases.append({"output": encode(function(**inputs)), "writes": writes})
    print(json.dumps(cases, allow_nan=False))


if __name__ == "__main__":
    main()
