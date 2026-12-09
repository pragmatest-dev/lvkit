"""The words of lvnet's type text: the one table of a type's word, shared by
``lvnet_type_write`` and ``lvnet_type_read`` and by the JSON of a type
(``json_types``), so no module keeps a word table of its own."""

from __future__ import annotations

from ..lv_type_codes import BOOLEAN_TYPE_NAMES
from ..models import SCALAR_TYPE_DESCRIPTOR, TerminalDirection
from .border_kind import ScopeTerminalSide

DIRECTION_WORDS = {
    TerminalDirection.INPUT: ScopeTerminalSide.IN.value,
    TerminalDirection.OUTPUT: ScopeTerminalSide.OUT.value,
}
"""The word a terminal's direction is written with: ``in`` or ``out``, as lvnet's
connector-pane lines (``in 'x'``, ``out 'y'``) and a structure's terminals write it."""

SUB_STRING_NAME = "SubString"
SUB_STRING_WORD = "SubString"
SUB_ARRAY_NAME = "SubArray"
SUB_ARRAY_WORD = "SubArray"

# A stored type kind NI does not name -> its type word: the kind's own name spelled
# out.
STORED_KIND_WORDS: dict[str, str] = {
    "AlignmntMarker": "AlignmentMarker",
    "Block": "Block",
    "TypeBlock": "TypeBlock",
    "VoidBlock": "VoidBlock",
    "AlignedBlock": "AlignedBlock",
    "RepeatedBlock": "RepeatedBlock",
    "Ptr": "Pointer",
    "PtrTo": "PointerTo",
    "ExtData": "ExtData",
    "ArrayDataPtr": "ArrayDataPointer",
    "ArrayInterfc": "ArrayInterface",
    "InterfcToData": "InterfaceToData",
}
# Underlying type -> its type word (``I32``, ``DBL``, ``Boolean``, ``String``...).
SCALAR_WORDS: dict[str, str] = {
    **SCALAR_TYPE_DESCRIPTOR,
    **STORED_KIND_WORDS,
    **{name: "Boolean" for name in BOOLEAN_TYPE_NAMES},
    "Picture": "Picture",
    "Void": "Void",
    SUB_STRING_NAME: SUB_STRING_WORD,
}
# Type word -> the underlying type read back. Where several underlying types
# share a word, the one the parser makes most often.
UNDERLYING_BY_WORD: dict[str, str] = {
    **{word: underlying for underlying, word in SCALAR_WORDS.items()},
    "Boolean": "Boolean",
    "String": "String",
    "Variant": "LVVariant",
}
ENUM_REPRESENTATION: dict[str, str] = {
    "UnitUInt8": "U8",
    "UnitUInt16": "U16",
    "UnitUInt32": "U32",
}
ENUM_UNDERLYING_BY_REPRESENTATION: dict[str, str] = {
    word: underlying for underlying, word in ENUM_REPRESENTATION.items()
}
MEASURE_WORD = "MeasureData"

USER_EVENT_CODE = 1000
USER_EVENT_NAME = "User Event"

ARRAY_WORD = "Array"
CLUSTER_WORD = "Cluster"
ENUM_WORD = "Enum"
RING_WORD = "Ring"
SET_WORD = "Set"
MAP_WORD = "Map"
ERROR_WORD = "Error"
TYPEDEF_WORD = "TypeDef"
CLASS_WORD = "Class"
FIXED_POINT_WORD = "FixedPoint"
FIXED_POINT_SIGNED = "signed"
FIXED_POINT_UNSIGNED = "unsigned"

# A connector pane's type word and the stored name of its type.
PANE_WORD = "ConnectorPane"
FUNCTION_NAME = "Function"

# The float a complex number's components are, by the complex type's name.
COMPONENT_TYPE_NAMES = {
    "NumComplex64": "NumFloat32",
    "NumComplex128": "NumFloat64",
    "NumComplexExt": "NumFloatExt",
}
