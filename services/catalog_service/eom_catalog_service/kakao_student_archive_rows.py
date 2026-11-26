"""Produce one current CSV presentation without inventing message identity or order."""

import csv
import re
from dataclasses import dataclass, field
from io import StringIO
from typing import Self

from eom_catalog_contracts.kakao_archive import KakaoMessageNormalization
from eom_catalog_contracts.kakao_source import KakaoAcceptedSourceResolution
from eom_catalog_contracts.kakao_student_archive import (
    CSV_MAX_BYTES,
    CSV_MAX_ROWS,
    KakaoStudentArchiveCsv,
)
from eom_identifiers import sha256_bytes

_HEADER = (
    "room_id",
    "occurrence_id",
    "last_source_revision_id",
    "source_row",
    "date",
    "sender",
    "role",
    "message",
)
_VERSION = re.compile(r"kakaosourcerev_[0-9a-f]{32}")
_ROOM = re.compile(r"kakaoroom_[0-9a-f]{32}")
_MESSAGE = re.compile(r"kakaomessage_[0-9a-f]{32}")
_FORMULA = "=+-@\t\r\n\uff1d\uff0b\uff0d\uff20"
_ROLES = frozenset({"student", "staff", "system", "unknown"})


def _csv_text(value: str) -> str:
    # A person may open the user-facing CSV in a spreadsheet. Exact original
    # bytes stay in the private Artifact and are never read from this output.
    return "'" + value if value.lstrip(" \ufeff").startswith(tuple(_FORMULA)) else value


@dataclass(frozen=True, slots=True)
class StudentArchiveRow:
    room_id: str
    occurrence_id: str
    last_source_revision_id: str
    source_row: int
    date: str
    sender: str = field(repr=False)
    role: str
    message: str = field(repr=False)

    def csv_cells(self) -> tuple[str, ...]:
        return (
            self.room_id,
            self.occurrence_id,
            self.last_source_revision_id,
            str(self.source_row),
            _csv_text(self.date),
            _csv_text(self.sender),
            self.role,
            _csv_text(self.message),
        )

    @classmethod
    def from_csv(cls, values: list[str]) -> Self:
        if len(values) != len(_HEADER):
            raise ValueError("KAKAO_STUDENT_ARCHIVE_CSV_INVALID")
        room, occurrence, revision, ordinal, date, sender, role, body = values
        if (
            _ROOM.fullmatch(room) is None
            or _MESSAGE.fullmatch(occurrence) is None
            or _VERSION.fullmatch(revision) is None
            or not ordinal.isascii()
            or not ordinal.isdecimal()
            or not 1 <= len(ordinal) <= 6
            or not 1 <= int(ordinal) <= 100_000
            or role not in _ROLES
            or len(date) > 65
            or len(sender) > 513
            or len(body) > 65_537
            or any(_csv_text(cell) != cell for cell in (date, sender, body))
        ):
            raise ValueError("KAKAO_STUDENT_ARCHIVE_CSV_INVALID")
        return cls(room, occurrence, revision, int(ordinal), date, sender, role, body)


def archive_rows_from_source(
    resolution: KakaoAcceptedSourceResolution, normalization: KakaoMessageNormalization
) -> tuple[StudentArchiveRow, ...]:
    """Convert an already authorized, exact source; caller still owns authorization."""
    admission = resolution.admission
    if (
        normalization.source_binding_id,
        normalization.room_id,
        normalization.snapshot_revision_id,
        normalization.normalization_revision_id,
        normalization.source_sha256,
        normalization.observed_at_utc,
    ) != (
        admission.source_binding_id,
        admission.room_id,
        admission.snapshot_revision_id,
        admission.normalization_revision_id,
        admission.source.sha256,
        resolution.observed_at,
    ) or len(normalization.messages) != len(resolution.rows):
        raise ValueError("KAKAO_STUDENT_ARCHIVE_SOURCE_SCOPE_MISMATCH")
    rows: list[StudentArchiveRow] = []
    for occurrence, message in zip(resolution.rows, normalization.messages, strict=True):
        if occurrence.row_ordinal != message.row_ordinal:
            raise ValueError("KAKAO_STUDENT_ARCHIVE_SOURCE_SCOPE_MISMATCH")
        rows.append(
            StudentArchiveRow(
                admission.room_id,
                occurrence.occurrence_id,
                resolution.source_revision_id,
                occurrence.row_ordinal,
                message.raw_date,
                message.raw_sender,
                message.role,
                message.text,
            )
        )
    return tuple(rows)


def merge_student_archive_rows(
    previous: tuple[StudentArchiveRow, ...],
    incoming: tuple[StudentArchiveRow, ...],
    *,
    room_id: str,
    complete_source_order: bool,
) -> tuple[tuple[StudentArchiveRow, ...], bool]:
    """Keep all known occurrences and report whether this room's order is fully known.

    An explicitly complete snapshot that covers all existing IDs has authoritative
    order. Otherwise keep prior order and append only the new observed occurrences;
    never advertise this presentation as a confirmed global chronology.
    """
    if _ROOM.fullmatch(room_id) is None or any(row.room_id != room_id for row in incoming):
        raise ValueError("KAKAO_STUDENT_ARCHIVE_SOURCE_SCOPE_MISMATCH")
    old_room = tuple(item for item in previous if item.room_id == room_id)
    other = tuple(item for item in previous if item.room_id != room_id)
    prior = {row.occurrence_id: row for row in old_room}
    next_rows = {row.occurrence_id: row for row in incoming}
    if len(prior) != len(old_room) or len(next_rows) != len(incoming):
        raise ValueError("KAKAO_STUDENT_ARCHIVE_OCCURRENCE_DUPLICATED")
    exact_order = complete_source_order and prior.keys() <= next_rows.keys()
    if exact_order:
        combined = incoming
    else:
        combined = tuple(next_rows.get(key, stored) for key, stored in prior.items()) + tuple(
            row for key, row in next_rows.items() if key not in prior
        )
    # Group rooms deterministically without falsely sorting their raw provider dates.
    before = tuple(row for row in other if row.room_id < room_id)
    after = tuple(row for row in other if row.room_id > room_id)
    result = before + combined + after
    if len(result) > CSV_MAX_ROWS:
        raise ValueError("KAKAO_STUDENT_ARCHIVE_CSV_LIMIT")
    return result, exact_order


def encode_student_archive_csv(
    rows: tuple[StudentArchiveRow, ...],
) -> tuple[bytes, KakaoStudentArchiveCsv]:
    if len(rows) > CSV_MAX_ROWS:
        raise ValueError("KAKAO_STUDENT_ARCHIVE_CSV_LIMIT")
    sink = StringIO(newline="")
    writer = csv.writer(sink, lineterminator="\r\n", quoting=csv.QUOTE_ALL)
    writer.writerow(_HEADER)
    for row in rows:
        writer.writerow(row.csv_cells())
        if sink.tell() > CSV_MAX_BYTES:
            raise ValueError("KAKAO_STUDENT_ARCHIVE_CSV_LIMIT")
    data = sink.getvalue().encode("utf-8-sig")
    if len(data) > CSV_MAX_BYTES:
        raise ValueError("KAKAO_STUDENT_ARCHIVE_CSV_LIMIT")
    return data, KakaoStudentArchiveCsv(
        sha256=sha256_bytes(data), byte_count=len(data), row_count=len(rows)
    )


def decode_student_archive_csv(
    raw: bytes, *, expected: KakaoStudentArchiveCsv
) -> tuple[StudentArchiveRow, ...]:
    if len(raw) != expected.byte_count or sha256_bytes(raw) != expected.sha256:
        raise ValueError("KAKAO_STUDENT_ARCHIVE_CSV_HASH_MISMATCH")
    try:
        reader = csv.reader(StringIO(raw.decode("utf-8-sig"), newline=""), strict=True)
        if tuple(next(reader, ())) != _HEADER:
            raise ValueError("KAKAO_STUDENT_ARCHIVE_CSV_INVALID")
        rows: list[StudentArchiveRow] = []
        seen: set[tuple[str, str]] = set()
        for cells in reader:
            row = StudentArchiveRow.from_csv(cells)
            key = (row.room_id, row.occurrence_id)
            if (
                len(rows) >= expected.row_count
                or key in seen
                or (rows and rows[-1].room_id > row.room_id)
            ):
                raise ValueError("KAKAO_STUDENT_ARCHIVE_CSV_INVALID")
            rows.append(row)
            seen.add(key)
    except (UnicodeDecodeError, csv.Error):
        raise ValueError("KAKAO_STUDENT_ARCHIVE_CSV_INVALID") from None
    if len(rows) != expected.row_count:
        raise ValueError("KAKAO_STUDENT_ARCHIVE_CSV_INVALID")
    return tuple(rows)
