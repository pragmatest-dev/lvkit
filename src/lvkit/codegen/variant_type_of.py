"""``to_type_of``: Variant To Data whose data type is known only when the code runs,
that a generated package's ``variants`` module holds.

NI's Variant To Data page: the ``type`` input decides the data type. A node whose
``type`` terminal is saved as a Variant has no data type to check at generation
time: in a malleable VI the type arrives with the caller's value (a call of a
malleable VI passes each value as it is). So the converter takes the value that
arrives at ``type`` (the ``sample``) and gives the variant the shape of it:

* a sample that is a ``Variant``: the variant as it is;
* a cluster (a tuple, a named tuple or a dataclass): a cluster of the same form,
  each member converted by the matching member of the sample (a member that is a
  nested ``Variant`` is unwrapped by it);
* an array (a list): a list, each element converted by the sample's first
  element; an empty sample array leaves the elements as they are;
* a number, a Boolean or a string: the value, checked and coerced as the
  generated check of a static data type is (a number of any representation
  converts to the sample's: an integer or an enum rounded to the nearest integer,
  ties to even, as LabVIEW coerces a floating-point number to an integer; a
  Boolean is not a number);
* any other sample: the value, which must be an instance of the sample's class.

A value that does not fit is the ``TypeError`` of NI's general error 91 that the
node maps to its error out. A variant that holds no type fails every non-Variant
sample.
"""

from __future__ import annotations

INCOMPATIBLE_VARIANT_MESSAGE = (
    "The data type of the variant is not compatible with the data type wired to "
    "the type input."
)

_SOURCE = '''

# Variant To Data where the data type is the value that arrives at ``type``.
_INCOMPATIBLE = $MESSAGE


def _held_kind(held: Any) -> str:
    """The kind of a variant (by the type it records) or of a plain member value
    (by its Python class): number, boolean, string, array, cluster or other."""
    if isinstance(held, Variant):
        if held.type is None:
            raise TypeError(_INCOMPATIBLE)
        kind = _kind_of(held.type.code)
        return "number" if kind == "enum" else kind
    if isinstance(held, bool):
        return "boolean"
    if isinstance(held, (int, float, complex)):
        return "number"
    if isinstance(held, str):
        return "string"
    if isinstance(held, list):
        return "array"
    if isinstance(held, tuple) or is_dataclass(held):
        return "cluster"
    return "other"


def _sample_kind(sample: Any) -> str:
    if isinstance(sample, bool):
        return "boolean"
    if isinstance(sample, (int, float, complex)):
        return "number"
    if isinstance(sample, str):
        return "string"
    if isinstance(sample, list):
        return "array"
    if isinstance(sample, tuple) or is_dataclass(sample):
        return "cluster"
    return "other"


def _members_of(value: Any) -> list:
    if is_dataclass(value) and not isinstance(value, type):
        return [getattr(value, f.name) for f in dataclass_fields(value)]
    return cluster_members(value)


def _convert_as(held: Any, sample: Any) -> Any:
    """``held`` (a variant, or a plain member value) in the shape of ``sample``."""
    if isinstance(sample, Variant):
        return held if isinstance(held, Variant) else Variant(held)
    if sample is None:
        return held.value if isinstance(held, Variant) else held
    kind = _sample_kind(sample)
    if kind != "other" and _held_kind(held) != kind:
        raise TypeError(_INCOMPATIBLE)
    value = held.value if isinstance(held, Variant) else held
    if kind == "number":
        if isinstance(sample, int):
            return round(value)
        return complex(value) if isinstance(sample, complex) else float(value)
    if kind in ("boolean", "string"):
        return value
    if kind == "array":
        if not isinstance(value, (list, tuple)):
            raise TypeError(_INCOMPATIBLE)
        if not sample:
            return list(value)
        return [_convert_as(element, sample[0]) for element in value]
    if kind == "cluster":
        members = _members_of(value)
        samples = _members_of(sample)
        if len(members) != len(samples):
            raise TypeError(_INCOMPATIBLE)
        items = [_convert_as(m, s) for m, s in zip(members, samples)]
        if is_dataclass(sample):
            return type(sample)(*items)
        if hasattr(sample, "_fields"):
            return type(sample)(*items)
        return tuple(items)
    if not isinstance(value, type(sample)):
        raise TypeError(_INCOMPATIBLE)
    return value


def to_type_of(variant: Variant, sample: Any) -> Any:
    """The data of ``variant`` of the type of ``sample``, the value that arrives at
    the ``type`` input of Variant To Data: a ``Variant`` sample gives the variant
    as it is; any other gives the value in the sample's shape (a cluster's members
    each converted by the sample's, an array's elements by its first element, a
    number, Boolean or string checked and coerced), or raises the ``TypeError``
    of error 91 when it does not fit."""
    if isinstance(sample, Variant):
        return variant
    return _convert_as(variant, sample)
'''


def variant_type_of_source() -> str:
    """The converter's source, to append to the ``variants`` module."""
    return _SOURCE.replace("$MESSAGE", repr(INCOMPATIBLE_VARIANT_MESSAGE))
