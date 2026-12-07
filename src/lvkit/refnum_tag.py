"""The tag a reference control carries (a ``stdTag`` part of its ``stdRefNum``).

A refnum control that names a resource (a VISA resource name, an IVI logical
name, a DAQmx task, channel or device, a user-defined tag) stores in its tag
part which kind of name it is, and for a user-defined tag the DLL that lists the
names. The kind is the number the file stores; the names below are those of
pylabview's ``TAG_TYPE`` table. A stored number that table does not name is kept
raw (``RefnumTag.tag_code``) and has no ``RefnumTagKind`` member.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import IntEnum

from .lv_type_codes import TAG_TYPE, TD_FULL_TYPE
from .session_class import SessionClass


class RefnumTagKind(IntEnum):
    """A refnum tag's kind (``tagType``)."""

    SHARED_VARIABLE_CONTROL = 1
    DAQ_CHANNEL_OLD = 2
    IVI_LOGICAL_NAME = 3
    VISA_RESOURCE_NAME = 4
    USER_DEFINED = 5
    FIELD_POINT_IO_POINT = 7
    MOTION_RESOURCE = 8
    DAQMX_TASK_NAME = 9
    DAQMX_CHANNEL = 10
    DAQMX_SCALE_NAME = 11
    DAQMX_DEVICE_NAME = 12
    DAQMX_TERMINAL = 13
    DAQMX_PHYSICAL_CHANNEL = 14
    DAQMX_SWITCH = 16


def refnum_tag_kind(code: int | None) -> RefnumTagKind | None:
    """The member for a stored ``tagType``; None when it is absent or is not
    one of the values above."""
    if code is None:
        return None
    try:
        return RefnumTagKind(code)
    except ValueError:
        return None


# The ``underlying_type`` of an I/O name type (a type descriptor of type Tag).
TAG_TYPE_NAME = TD_FULL_TYPE.Tag.name

_CODE_BY_STORED_NAME = {member.name: member.value for member in TAG_TYPE}


def tag_code_from_stored(stored: str | None) -> int | None:
    """The ``tagType`` number of a Tag type's stored ``TagType`` text: the name of
    a pylabview ``TAG_TYPE`` member (``DAQmxTaskName``), or the number itself for
    a value that table does not name. None when the text is absent."""
    if not stored:
        return None
    code = _CODE_BY_STORED_NAME.get(stored)
    if code is not None:
        return code
    try:
        return int(stored, 0)
    except ValueError:
        return None


@dataclass(frozen=True)
class RefnumTag:
    """The tag part of a reference control, as the file stores it.

    ``tag_code`` is ``tagType`` (None when absent); ``dll_name`` is
    ``tagDLLName`` (None for ``[NULL]``); ``dll_path`` is ``tagDLLPath`` as the
    path text (``path_value``), None when empty; ``session_class`` is the VI's
    ``STR`` section annotating the session, the one the file's ``variantIndex``
    names (None when the VI has no such section)."""

    tag_code: int | None = None
    dll_name: str | None = None
    dll_path: str | None = None
    session_class: SessionClass | None = None

    def has_record(self, io_name_code: int | None) -> bool:
        """Whether the tag stores something the type does not already say: a kind
        other than the kind of the reference's nested I/O name type
        (``io_name_code``), a DLL name or path, or a session annotation."""
        return (
            (self.tag_code is not None and self.tag_code != io_name_code)
            or self.dll_name is not None
            or self.dll_path is not None
            or self.session_class is not None
        )

    @property
    def tag_type(self) -> RefnumTagKind | None:
        """``tag_code`` as a member; None for an absent or unlisted value."""
        return refnum_tag_kind(self.tag_code)


@dataclass(frozen=True)
class RefnumTagNode:
    """The tag parts found in a constant's display object, shaped like its type: a
    reference's own ``tag``, or, for a cluster, one node per field in the
    cluster's field order (an array's node is its element's)."""

    tag: RefnumTag | None = None
    fields: tuple[RefnumTagNode, ...] = ()
