"""Check that every XML element of the 33 sample VIs is named in the coverage table.

Spec ``docs/_internal/design/netlist-language.md`` section 18 item 3. The table
``tests/data/xml_coverage.tsv`` has one row per (file, owner, tag): ``file`` is BD, FP
or VI (the extracted ``vi_BDHb.xml``, ``vi_FPHb.xml`` and ``vi.xml``), ``owner`` the
element that holds the tag (``tag[class]`` when it has a ``class`` attribute, else its
tag), ``tag`` the element name, ``status`` READ (the parser reads it, ``cite`` is the
``file:line``), EXCLUDED (``reason`` says why the VI's facts do not lose anything)
or GAP (a fact the parser drops, ``reason`` says what is known) or UNSURE (the evidence
does not decide).

This script tallies the samples again, lists the rows the table does not name (the
check fails on any) and the table rows no sample shows any more.

    audit_xml_coverage.py [--samples DIR] [--table TSV] [--write-tally TSV]

Exit 0 when every tallied row is in the table and well formed, else 1.
"""

from __future__ import annotations

import argparse
import csv
import re
import sys
import xml.etree.ElementTree as ET
from collections import Counter, defaultdict
from pathlib import Path

from lvkit.cache_paths import LibraryRoots
from lvkit.extractor import resolve_extracted

REPO = Path(__file__).resolve().parent.parent
EVIDENCE = REPO / "docs" / "_internal" / "design" / "lvnet-evidence" / "README.md"
DEFAULT_SAMPLES = REPO / ".lvkit" / "cache" / "samples"
DEFAULT_TABLE = REPO / "tests" / "data" / "xml_coverage.tsv"
_EVIDENCE_ROW = re.compile(r"^\| \d+ \| `([^`]+)`")
STATUSES = ("READ", "EXCLUDED", "GAP", "UNSURE")

Key = tuple[str, str, str]


def sample_paths(samples: Path) -> list[Path]:
    """The 33 VIs of the evidence README, under ``samples``."""
    rows = EVIDENCE.read_text(encoding="utf-8").splitlines()
    return [samples / m.group(1) for line in rows if (m := _EVIDENCE_ROW.match(line))]


def tally(paths: list[Path]) -> tuple[Counter[Key], dict[Key, set[int]]]:
    """Count the (file, owner, tag) of every element of every VI's extracted files.

    The owner is the ``tag[class]`` of the parent element when it has a ``class``
    attribute, else its tag. One file at a time with ``iterparse`` and ``clear``, so
    memory stays flat.
    """
    count: Counter[Key] = Counter()
    vis: defaultdict[Key, set[int]] = defaultdict(set)
    for n, vi in enumerate(paths, 1):
        bd, fp, main = resolve_extracted(vi, roots=LibraryRoots())
        for kind, xml in (("BD", bd), ("FP", fp), ("VI", main)):
            if xml is None or not Path(xml).exists():
                continue
            stack: list[str] = []
            for event, el in ET.iterparse(xml, events=("start", "end")):
                if event == "start":
                    key = (kind, stack[-1] if stack else "-", el.tag)
                    count[key] += 1
                    vis[key].add(n)
                    cls = el.get("class")
                    stack.append(f"{el.tag}[{cls}]" if cls else el.tag)
                else:
                    stack.pop()
                    el.clear()
    return count, vis


def read_table(path: Path) -> tuple[dict[Key, dict[str, str]], list[str]]:
    """The table rows by key, and a message for each malformed or duplicate row."""
    rows: dict[Key, dict[str, str]] = {}
    problems: list[str] = []
    with path.open(encoding="utf-8", newline="") as fh:
        for r in csv.DictReader(fh, delimiter="\t", quoting=csv.QUOTE_NONE):
            key = (r["file"], r["owner"], r["tag"])
            if key in rows:
                problems.append(f"duplicate row {key}")
            rows[key] = r
            if r["status"] not in STATUSES:
                problems.append(
                    f"{key}: status {r['status']!r} is not one of {STATUSES}"
                )
            if not r["reason"].strip():
                problems.append(f"{key}: no reason")
            if r["status"] == "READ" and not r["cite"].strip():
                problems.append(f"{key}: READ without a cite")
    return rows, problems


def main() -> int:
    ap = argparse.ArgumentParser(description=(__doc__ or "").split("\n\n")[0])
    ap.add_argument("--samples", type=Path, default=DEFAULT_SAMPLES)
    ap.add_argument("--table", type=Path, default=DEFAULT_TABLE)
    ap.add_argument("--write-tally", type=Path, help="also write the tally as TSV")
    args = ap.parse_args()

    paths = sample_paths(args.samples)
    missing_files = [p for p in paths if not p.exists()]
    if missing_files:
        print(
            f"{len(missing_files)} sample VIs not found under {args.samples}",
            file=sys.stderr,
        )
        return 1
    count, vis = tally(paths)
    if args.write_tally:
        with args.write_tally.open("w", encoding="utf-8") as fh:
            fh.write("file\towner\ttag\tvis\tcount\n")
            for key in sorted(count):
                fh.write("\t".join(key) + f"\t{len(vis[key])}\t{count[key]}\n")
    table, problems = read_table(args.table)

    missing = sorted(set(count) - set(table))
    stale = sorted(set(table) - set(count))
    for key in missing:
        print(
            f"MISSING  {key[0]}\t{key[1]}\t{key[2]}\t{len(vis[key])} VIs\t{count[key]}"
        )
    for key in stale:
        print(f"STALE    {key[0]}\t{key[1]}\t{key[2]}")
    for p in problems:
        print(f"MALFORMED  {p}")
    by_status = Counter(r["status"] for r in table.values())
    print(
        f"{len(count)} tallied rows, {len(table)} table rows "
        + ", ".join(f"{s} {by_status[s]}" for s in STATUSES)
        + f"; {len(missing)} missing, {len(stale)} stale, {len(problems)} malformed"
    )
    return 1 if missing or problems else 0


if __name__ == "__main__":
    sys.exit(main())
