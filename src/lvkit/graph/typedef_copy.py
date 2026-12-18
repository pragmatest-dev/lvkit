"""How a VI's saved copy of a typedef maps onto the loaded typedef.

LabVIEW updates every VI's copy of a typedef to the loaded one, so a VI saved
against an older typedef reads the loaded typedef's field names. The saved copy
keeps its own fields in its own order; each maps to a loaded field:

1. every saved field name exists in the loaded typedef: each saved field is the
   loaded field of the same name (covers fields reordered), and a loaded field
   the copy lacks (one appended to the typedef) follows them at its default
   value;
2. else, the saved copy and the loaded typedef have as many fields: each saved
   field is the loaded field at its position (covers a renamed field: NI forum
   reports say a Bundle/Unbundle By Name relinks to the element at its saved
   position when the typedef changes, forums.ni.com/t5/LabVIEW/Unbundle-by-name-
   nodes-incorrectly-re-link-when-defining-type-is/td-p/116039 and
   forums.ni.com/t5/LabVIEW/Wrong-linking-of-cluster-elements-after-deleting-
   elements-from/td-p/3242009);
3. else no saved field names the loaded field it meant: a gap that names the
   typedef and both field lists.
"""

from __future__ import annotations

import dataclasses

from ..models import ClusterField, LVType, LVTypeKind, unique_names


def saved_as_loaded(
    saved: list[ClusterField], loaded: list[ClusterField]
) -> list[ClusterField] | None:
    """The loaded typedef's field names at the saved copy's positions (each keeps
    the saved copy's type, the type its wire carries); None when the two do not
    correspond."""
    loaded_names = {field.name for field in loaded}
    if all(field.name in loaded_names for field in saved):
        saved_names = {field.name for field in saved}
        appended = [field for field in loaded if field.name not in saved_names]
        return [*saved, *appended]
    if len(saved) == len(loaded):
        return [
            dataclasses.replace(s, name=n.name, labelled=n.labelled)
            for s, n in zip(saved, loaded, strict=True)
        ]
    return None


def value_named_as(value: object, saved: LVType | None, named: LVType | None) -> object:
    """A decoded value of the type ``saved`` with each cluster field, at any depth,
    under the name ``named`` has at its position: a wire end saved without its
    typedef takes the typedef of the other end, and its value keeps the names it
    was saved with. A part whose two types do not correspond is unchanged."""
    if saved is None or named is None or saved is named or saved.kind != named.kind:
        return value
    if isinstance(value, list) and saved.kind == LVTypeKind.ARRAY:
        # A list in a list is another dimension of the same array.
        return [
            value_named_as(item, saved, named)
            if isinstance(item, list)
            else value_named_as(item, saved.element_type, named.element_type)
            for item in value
        ]
    if not isinstance(value, dict) or saved.kind != LVTypeKind.CLUSTER:
        return value
    was, now = saved.fields or [], named.fields or []
    if len(was) != len(now):
        return value
    return {
        new: value_named_as(value[old], s.type, n.type)
        for s, n, old, new in zip(
            was,
            now,
            unique_names(f.name for f in was),
            unique_names(f.name for f in now),
            strict=True,
        )
        if old in value
    }


def incompatible_copy_message(
    typedef_name: str, saved: list[ClusterField], loaded: list[ClusterField]
) -> str:
    """The gap for a saved copy that maps to no loaded field set."""
    was = ", ".join(f.name for f in saved)
    now = ", ".join(f.name for f in loaded)
    return (
        f"the VI is saved with an older copy of the typedef {typedef_name}: its "
        f"fields were [{was}], the loaded typedef's are [{now}]"
    )
