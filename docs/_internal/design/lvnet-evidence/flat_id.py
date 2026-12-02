"""flat_id.py: print the FlatTypeID (position of the type descriptor in the VCTP) of
heap TypeIDs, so the raw TypeDesc (and its CtlFlags) can be read from vi.xml.

Usage: flat_id.py <vi.xml> <heap type id> [...]
"""

import sys

from lvkit.parser.type_mapping import parse_type_map_rich

tm = parse_type_map_rich(sys.argv[1])
for raw in sys.argv[2:]:
    tid = int(raw)
    lt = tm.get(tid)
    print(
        tid,
        "flat",
        tm.flat_ids.get(tid),
        "kind",
        getattr(lt, "kind", None),
        "ref_type",
        getattr(lt, "ref_type", None),
        "server_class",
        getattr(lt, "server_class", None),
    )
