"""The configuration of an Error Ring XNode, decoded from its ``<StateData>``.

An Error Ring (an XNode whose recorded library, ``parser/xnode_links.py``, is
``ERROR_RING_PATH``) keeps its configuration as one blob of big-endian fields
(``docs/_internal/design/labview-binary-format.md``, "Error Ring"):

    string  the ring's short label         ("6005: Attributes don't match ...")
    string  the ring's full label          ("6005: Attributes don't match VI ...")
    int32   error code
    string  the code's range               ("LabVIEW", "Custom", "No Error")
    string  the description typed for it  ("" for a code with NI's own text)
    uint8   1 = error, 0 = warning
    uint32  how many format inputs the description takes
    ...     format-input records, in stored order (a ring can store more
            records than it has format inputs)
    uint8   1 = include the call chain
    uint8   1 = show the error explanation text in the ring's label

A string is a uint32 byte count and that many bytes. A format-input record is:

    uint32  a head word                    (0x14008000 or 0x20008000)
    ...     a type descriptor list         (uint32 count, then that many
            descriptors: ``td_pool.read_td_list``)
    11 B    bytes that are ``00 01`` then nine zeros in every sample
    uint8   1 = a string follows
    string  (only when the flag is 1)      ("wired")

A ring without format inputs must end right after its count and two closing
bytes. A blob that does not read as these fields gives no configuration; the code
generator reports that ring as a gap.
"""

from __future__ import annotations

from dataclasses import dataclass

from ..text_encoding import decode_labview_text
from .td_pool import RawTD, TdPool, read_td_list

# The recorded path of the Error Ring's XNode library.
ERROR_RING_PATH = "<vilib>/ErrorRing/Error Ring.xnode"


@dataclass(frozen=True)
class ErrorRingFormatInput:
    """One stored format-input record. ``descriptor`` is the type of the input
    (a String; its label names the input: ``class name``). ``head`` (0x14008000
    or 0x20008000), ``unsettled`` (the 11 bytes between the descriptor and the
    string flag) and ``string`` (the text after a set flag: ``wired``) are kept as
    stored; their meaning is not settled by the samples or NI's pages."""

    head: int
    descriptor: RawTD
    unsettled: bytes
    string: str | None

    @property
    def name(self) -> str | None:
        """The descriptor's label (the input's name), read by the one descriptor
        decoder (``TdPool``), so any descriptor kind reads its label from its own
        layout; None when it has none or does not decode."""
        pool = TdPool([self.descriptor], class_refnum_old_field=False)
        return None if pool.failures else pool.names[0]


@dataclass(frozen=True)
class ErrorRing:
    """What an Error Ring's error out holds: ``code``; ``description`` (the
    custom text, a Format Into String format when ``format_inputs`` > 0, or ""
    for a code whose text is NI's own); ``is_warning``; ``include_call_chain``;
    and ``label``, the text the ring shows."""

    code: int
    description: str
    is_warning: bool
    include_call_chain: bool
    format_inputs: int
    # The text the ring shows, as LabVIEW stores it (cut with "..." when long):
    # "6005: Attributes don't match VI prototy...".
    label: str = ""
    # The same text uncut: "6005: Attributes don't match VI prototype." (the
    # only stored copy of a code's own message when ``description`` is "").
    full_label: str = ""
    # The Error Code Range the code was chosen from: "Custom", "LabVIEW",
    # "LabVIEW FPGA", "No Error" ("" on a code-0 ring that never chose one).
    code_range: str = ""
    # Every stored format-input record, in stored order.
    format_input_records: tuple[ErrorRingFormatInput, ...] = ()
    # The flag after ``include_call_chain``: NI's "Visible Items » Error
    # Explanation Text" (shown or hidden). Stored 0 on exactly the 5 of 33
    # distinct rings whose short label is the bare code ("20"), 1 on the 28
    # whose label reads "code: text"; the inside diagram is the same either way.
    shows_explanation: bool = True


class _Reader:
    def __init__(self, data: bytes) -> None:
        self.data = data
        self.pos = 0

    def take(self, size: int) -> bytes:
        if self.pos + size > len(self.data):
            raise ValueError("past the end")
        chunk = self.data[self.pos : self.pos + size]
        self.pos += size
        return chunk

    def uint(self, size: int) -> int:
        return int.from_bytes(self.take(size), "big")

    def flag(self) -> bool:
        value = self.uint(1)
        if value > 1:
            raise ValueError(f"flag byte {value}")
        return value == 1

    def string(self) -> str:
        return decode_labview_text(self.take(self.uint(4)))

    def remaining(self) -> int:
        return len(self.data) - self.pos


def _format_input(reader: _Reader) -> ErrorRingFormatInput:
    head = reader.uint(4)
    listed = read_td_list(reader.data, reader.pos)
    if listed.failure or len(listed.tds) != 1:
        raise ValueError("format input type descriptor")
    reader.pos = listed.end
    unsettled = reader.take(11)
    string = reader.string() if reader.flag() else None
    return ErrorRingFormatInput(head, listed.tds[0], unsettled, string)


def decode_error_ring(state_data_hex: str | None) -> ErrorRing | None:
    """The configuration in an Error Ring's ``<StateData>``, or ``None`` when the
    blob does not read as its fields (see the module docstring)."""
    if not state_data_hex:
        return None
    try:
        reader = _Reader(bytes.fromhex(state_data_hex))
        label = reader.string()
        full_label = reader.string()
        code = int.from_bytes(reader.take(4), "big", signed=True)
        code_range = reader.string()
        description = reader.string()
        is_error = reader.flag()
        format_inputs = reader.uint(4)
        records: list[ErrorRingFormatInput] = []
        while reader.remaining() > 2:
            records.append(_format_input(reader))
        include_call_chain = reader.flag()
        shows_explanation = reader.flag()
    except (ValueError, IndexError):
        return None
    # Each format input has a record; with none, the two closing flags follow
    # the count directly.
    if len(records) < format_inputs or (format_inputs == 0 and records):
        return None
    if reader.remaining():
        return None
    return ErrorRing(
        code=code,
        description=description,
        is_warning=not is_error,
        include_call_chain=include_call_chain,
        format_inputs=format_inputs,
        label=label,
        full_label=full_label,
        code_range=code_range,
        format_input_records=tuple(records),
        shows_explanation=shows_explanation,
    )
