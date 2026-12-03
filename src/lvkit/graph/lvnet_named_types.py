"""Which types the ``types :`` footnote names (spec §10.2).

A NAMED type is an enum, ring, cluster or typedef reference with a ``typedef_name``,
or a typedef of a single value; the footnote holds one entry per name. A primitive
and a class identity never have an entry: a class is identified by ``classname``.
"""

from __future__ import annotations

from collections.abc import Iterator

from ..models import LVType, LVTypeKind, _is_error_cluster, _strip_typedef_stem


def lvnet_named_stem(lv_type: LVType) -> str | None:
    """This type's own bare stripped display name IFF it is one of §10's
    NAMED kinds (enum/ring/cluster/typedef_ref/scalar) with a real ``typedef_name``
    -- the SAME check ``LVType.type_descriptor(expand_named=False)`` already
    applies to decide when to collapse to a bare name (mirrored here rather
    than re-derived from that method's return value, since a bare "cluster"
    fallback for an UNNAMED-but-fieldless cluster would otherwise be
    ambiguous with a genuinely named one).

    A typedef of a single value (``LVType.is_named_scalar``) is named too.
    ``None`` for: an anonymous type; an unwrapped PRIMITIVE; a CLASS identity
    (uses ``classname``, never ``typedef_name``);
    and an error cluster (``type_descriptor`` renders ``"Error"`` for one
    unconditionally, never falling through to its ``typedef_name`` either).
    """
    if lv_type.kind in (LVTypeKind.ENUM, LVTypeKind.RING):
        if not lv_type.typedef_name:
            return None
        return _strip_typedef_stem(lv_type.typedef_name)
    if lv_type.kind in (LVTypeKind.CLUSTER, LVTypeKind.TYPEDEF_REF):
        if not lv_type.typedef_name or _is_error_cluster(lv_type):
            return None
        return _strip_typedef_stem(lv_type.typedef_name)
    if lv_type.is_named_scalar():
        return _strip_typedef_stem(lv_type.typedef_name or "")
    return None


def iter_named_subtypes(
    lv_type: LVType,
    _visited: set[int] | None = None,
    *,
    claimed: dict[str, LVType] | None = None,
) -> Iterator[tuple[str, LVType]]:
    """Every NAMED type (§10) reachable from ``lv_type`` -- itself (if
    named) plus every named type nested inside it (an array's element, a
    cluster's field, a parametrized refnum's inner type) -- regardless of
    whether ``lv_type`` ITSELF is named, so a named type nested inside an
    anonymous container is still found. A cluster/typedef_ref's fields are
    descended into whenever the cluster's own field types are TEXT-RECOVERABLE
    -- i.e. any non-error cluster with fields: a NAMED cluster spells them in
    its footnote def, and an ANONYMOUS cluster now spells them INLINE
    (``_lvnet_type_inline`` -> ``Cluster{ f : <type> }``), so a named type
    reachable only through an anonymous cluster's field IS recoverable and is
    correctly collected. Only an ERROR cluster is skipped: it renders as the
    opaque ``"Error"`` token (fields never spelled), so a named type reachable
    only through one would not be re-derivable from the text -- collecting it
    would break render(reconstruct(parse(T))) == T. ``_visited`` (keyed by
    ``id()``, not name) guards a genuinely self-referential ``LVType`` graph
    from infinite recursion; a real cycle already bottoms out at a
    ``Recursive`` PRIMITIVE placeholder in practice (``type_mapping.py``), so
    this is a defensive belt only.

    ``claimed`` (name -> the occurrence the caller keeps for that name) makes the
    walk follow only what the footnote actually spells: a named type another
    occurrence already holds is neither yielded nor descended into, since its own
    def is not what the footnote prints. The caller records each yielded name in
    ``claimed`` before the walk resumes.
    """
    if _visited is None:
        _visited = set()
    if id(lv_type) in _visited:
        return
    _visited.add(id(lv_type))
    name = lvnet_named_stem(lv_type)
    if name is not None:
        if claimed is not None and claimed.get(name, lv_type) is not lv_type:
            return
        yield name, lv_type
    if lv_type.kind == LVTypeKind.ARRAY and lv_type.element_type is not None:
        yield from iter_named_subtypes(lv_type.element_type, _visited, claimed=claimed)
    elif (
        lv_type.kind == LVTypeKind.PRIMITIVE
        and lv_type.underlying_type == "Refnum"
        and lv_type.element_type is not None
    ):
        yield from iter_named_subtypes(lv_type.element_type, _visited, claimed=claimed)
    elif (
        lv_type.kind in (LVTypeKind.CLUSTER, LVTypeKind.TYPEDEF_REF)
        and lv_type.fields
        and not _is_error_cluster(lv_type)
    ):
        for f in lv_type.fields:
            if f.type is not None:
                yield from iter_named_subtypes(f.type, _visited, claimed=claimed)
