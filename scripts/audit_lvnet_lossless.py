"""Audit the lvnet round trip field by field on real VIs.

For each VI the model built from the graph is compared with the model rebuilt from
its verbose lvnet text (``lvkit.graph.netlist_compare``). Each VI runs in its own
subprocess so one large VI never holds the memory of another. The parent prints,
per ``Owner.field``, how many VIs and how many places differ, then the keys no
rule explains, then the rules no VI showed.

    audit_lvnet_lossless.py [--list FILE] [--baseline JSON] [--json OUT] [VI ...]

With no VI and no ``--list`` the 33 VIs of
``docs/_internal/design/lvnet-evidence/README.md`` are read from ``--samples``.
Exit 0 when nothing is unexplained and no count rose against ``--baseline``, else 1.
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path

from lvkit.graph import load_vi_by_path
from lvkit.graph.lvnet_named_types import lvnet_ambiguous_named_types
from lvkit.graph.lvnet_parse import parse_lvnet
from lvkit.graph.lvnet_reconstruct import reconstruct_module
from lvkit.graph.netlist import build_netlist_from_graph, render_lvnet
from lvkit.graph.netlist_compare import FIELD_RULES, FieldKind, compare_models
from lvkit.load_mode import LoadMode

REPO = Path(__file__).resolve().parent.parent
EVIDENCE = REPO / "docs" / "_internal" / "design" / "lvnet-evidence" / "README.md"
DEFAULT_SAMPLES = REPO / ".lvkit" / "cache" / "samples"
_EVIDENCE_ROW = re.compile(r"^\| \d+ \| `([^`]+)`")
_TIMEOUT_SECONDS = 900


@dataclass
class KeyTotals:
    vis: set[str] = field(default_factory=set)
    count: int = 0
    kind: str = ""
    phase: str = ""
    example: str = ""
    explained: bool = False


def evidence_vis(samples: Path) -> list[Path]:
    """The VIs the spec's evidence README lists, under ``samples``."""
    rows = (
        _EVIDENCE_ROW.match(line) for line in EVIDENCE.read_text("utf-8").splitlines()
    )
    return [samples / m.group(1) for m in rows if m]


def run_one(vi_path: Path, samples: Path) -> None:
    """Child process: print one JSON line per mismatch of ``vi_path``."""

    userlib = samples / "OpenG" / "extracted" / "File Group 0" / "user.lib"
    graph, vi = load_vi_by_path(
        vi_path, LoadMode.MINIMAL, userlib_root=userlib, layout=False
    )
    module = build_netlist_from_graph(graph, vi)
    text = render_lvnet(module, display_name=vi_path.name, verbose=True)
    rebuilt = reconstruct_module(parse_lvnet(text))
    for m in compare_models(module, rebuilt, lvnet_ambiguous_named_types(module)):
        rule = m.rule
        print(
            json.dumps(
                {
                    "key": m.key,
                    "kind": rule.kind.value if rule else "",
                    "phase": (rule.phase or "") if rule else "",
                    "path": m.path,
                    "detail": m.detail,
                    "original": m.original,
                    "rebuilt": m.rebuilt,
                }
            )
        )


def audit_vi(vi_path: Path, samples: Path) -> list[dict[str, str]] | str:
    """The child's mismatch records, or the text of its failure."""
    done = subprocess.run(
        [sys.executable, __file__, "--one", str(vi_path), "--samples", str(samples)],
        capture_output=True,
        text=True,
        timeout=_TIMEOUT_SECONDS,
        check=False,
    )
    if done.returncode != 0:
        return f"exit {done.returncode}: {done.stderr.strip()[-400:]}"
    return [json.loads(line) for line in done.stdout.splitlines() if line.strip()]


def main() -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").split("\n\n")[0])
    parser.add_argument("vis", nargs="*", type=Path)
    parser.add_argument("--list", type=Path, help="a file with one VI path per line")
    parser.add_argument("--baseline", type=Path, help="a --json file to compare to")
    parser.add_argument("--json", type=Path, dest="json_out", help="write counts here")
    parser.add_argument("--samples", type=Path, default=DEFAULT_SAMPLES)
    parser.add_argument("--one", type=Path, help=argparse.SUPPRESS)
    args = parser.parse_args()

    if args.one is not None:
        run_one(args.one, args.samples)
        return 0

    default_run = not args.vis and args.list is None
    if args.list is not None:
        vis = [Path(p) for p in args.list.read_text("utf-8").split("\n") if p.strip()]
    else:
        vis = args.vis or evidence_vis(args.samples)

    totals: dict[str, KeyTotals] = defaultdict(KeyTotals)
    failures: list[str] = []
    for vi_path in vis:
        result = audit_vi(vi_path, args.samples)
        if isinstance(result, str):
            failures.append(f"{vi_path}: {result}")
            continue
        for rec in result:
            row = totals[rec["key"]]
            row.vis.add(str(vi_path))
            row.count += 1
            row.kind = rec["kind"]
            row.phase = rec["phase"]
            row.explained = bool(rec["kind"])
            if not row.example:
                row.example = (
                    f"{vi_path.name}: {rec['path']} ({rec['detail']}): "
                    f"{rec['original']} vs {rec['rebuilt']}"
                )

    ordered = sorted(totals.items(), key=lambda kv: (-kv[1].count, kv[0]))
    print(f"{len(vis)} VIs, {len(totals)} field keys differ")
    for key, row in ordered:
        if row.explained:
            phase = f" phase {row.phase}" if row.phase else ""
            print(f"{len(row.vis):4d} VIs {row.count:8d}  {key}  [{row.kind}{phase}]")
    bad = [(k, r) for k, r in ordered if not r.explained]
    print(f"\nunexplained: {len(bad)}")
    for key, row in bad:
        print(f"{len(row.vis):4d} VIs {row.count:8d}  {key}  | {row.example}")
    if failures:
        print(f"\nVIs that failed to run: {len(failures)}")
        for line in failures:
            print(f"  {line}")

    stale = sorted(
        key
        for key in (
            f"{owner.__name__}.{name}"
            for (owner, name), rule in FIELD_RULES.items()
            if rule.kind is FieldKind.KNOWN_LOSS
        )
        if key not in totals
    )
    note = "" if default_run else " (not meaningful: not the default VI list)"
    print(f"\nknown-loss rules no VI showed: {len(stale)}{note}")
    for key in stale:
        print(f"  {key}")

    counts = {k: {"vis": len(r.vis), "count": r.count} for k, r in ordered}
    if args.json_out is not None:
        args.json_out.write_text(json.dumps(counts, indent=1, sort_keys=True) + "\n")

    rose: list[str] = []
    if args.baseline is not None:
        before = json.loads(args.baseline.read_text("utf-8"))
        for key, now in sorted(counts.items()):
            was = before.get(key, {"count": 0})["count"]
            if now["count"] > was:
                rose.append(f"{key}: {was} -> {now['count']}")
        print(f"\ncounts that rose against the baseline: {len(rose)}")
        for line in rose:
            print(f"  {line}")
    return 1 if (bad or rose or failures) else 0


if __name__ == "__main__":
    sys.exit(main())
