"""Match one accepted capture and mapped student to the private NAS publication owner."""

from __future__ import annotations

import re
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Literal

from eom_catalog_contracts.kakao_student_archive import ArchiveCoverage, KakaoStudentArchiveRoomPin
from eom_operator_identity import PermissionKey
from eom_orchestrator.kakao_student_archive import KakaoStudentArchivePublisher

from .kakao_archive_authorization import KakaoArchiveError
from .kakao_source_access import KakaoSourceAuthorization
from .kakao_source_service import AcceptedKakaoArchiveMaterial, KakaoSourceService
from .kakao_student_archive_plan import plan_student_archive_update
from .kakao_student_archive_rows import archive_rows_from_source
from .kakao_student_archive_updates import (
    KakaoStudentArchiveUpdate,
    KakaoStudentArchiveUpdateStore,
    read_current_archive_label,
)

type Progress = Literal["IDLE", "PUBLISHED", "RETRY", "WITHHELD"]
_WITHHOLD = {
    "KAKAO_ARCHIVE_PERMISSION_DENIED",
    "KAKAO_ARCHIVE_BINDING_RETIRED",
    "KAKAO_ARCHIVE_ROOM_RETIRED",
    "KAKAO_ARCHIVE_PRECONDITION_FAILED",
    "KAKAO_STUDENT_ARCHIVE_SCOPE_CHANGED",
}
_STABLE_CODE = re.compile(r"^KAKAO_[A-Z0-9_]{3,90}$")


def _coverage(material: AcceptedKakaoArchiveMaterial) -> ArchiveCoverage:
    scope = material.snapshot.csv_scope
    if scope == "unknown":
        return "UNKNOWN"
    normalization = material.normalization
    if (
        scope == "full_accessible_history"
        and normalization.source_order != "unknown"
        and normalization.context_start_verified
        and normalization.context_end_verified
    ):
        return "FULL_ACCESSIBLE_HISTORY"
    return "PARTIAL"


class KakaoStudentArchiveProjection:
    def __init__(
        self,
        updates: KakaoStudentArchiveUpdateStore,
        sources: KakaoSourceService,
        access_for_capture: Callable[[str], KakaoSourceAuthorization],
        publisher: KakaoStudentArchivePublisher,
    ) -> None:
        self._updates = updates
        self._sources = sources
        self._access_for_capture = access_for_capture
        self._publisher = publisher

    def advance_once(self, *, now: datetime | None = None) -> Progress:
        """Retry only private publication. Collection and previous originals stay untouched."""
        update = self._updates.next_owed(now or datetime.now(UTC))
        if update is None:
            return "IDLE"
        try:
            self._publish(update)
        except (ValueError, OSError) as error:
            message = error.code if isinstance(error, KakaoArchiveError) else str(error)
            code = (
                message
                if _STABLE_CODE.fullmatch(message)
                else "KAKAO_STUDENT_ARCHIVE_PUBLICATION_UNAVAILABLE"
            )
            withheld = code in _WITHHOLD
            self._updates.mark_outcome(
                update, now or datetime.now(UTC), error_code=code, withheld=withheld
            )
            return "WITHHELD" if withheld else "RETRY"
        self._updates.mark_outcome(update, now or datetime.now(UTC))
        return "PUBLISHED"

    def _publish(self, update: KakaoStudentArchiveUpdate) -> None:
        access = self._access_for_capture(update.capture_attempt_id)

        def label(material: AcceptedKakaoArchiveMaterial | None = None) -> str:
            with self._updates.sessions.begin() as session:
                _, room = access.authorize_room(
                    session,
                    update.source_binding_id,
                    update.room_id,
                    PermissionKey.KAKAO_ARCHIVE_READ,
                    lock=False,
                )
                value = read_current_archive_label(session, room, update)
                if material is not None:
                    self._sources.validate_accepted_source_metadata(
                        session, access, (material.accepted,)
                    )
                return value

        display = label()
        material = self._sources.resolve_archive_material(
            access,
            update.source_binding_id,
            update.room_id,
            source_revision_id=update.source_revision_id,
        )
        resolution = material.accepted.resolution
        if (
            resolution.created_by,
            resolution.resource_version,
            resolution.admission.authority.attempt_id,
        ) != (update.owner_operator_id, update.source_resource_version, update.capture_attempt_id):
            raise KakaoArchiveError("KAKAO_STUDENT_ARCHIVE_SCOPE_CHANGED")
        pin = KakaoStudentArchiveRoomPin(
            source_binding_id=update.source_binding_id,
            room_id=update.room_id,
            mapping_revision_id=update.mapping_revision_id,
            source_revision_id=update.source_revision_id,
            source_resource_version=update.source_resource_version,
            source_resolution=material.accepted.manifest,
            coverage=_coverage(material),
        )

        def authorize() -> None:
            if label(material) != display:
                raise KakaoArchiveError("KAKAO_STUDENT_ARCHIVE_SCOPE_CHANGED")

        if self._publisher.recover_pending(
            update.student_id,
            display,
            label_revision_id=update.label_revision_id,
            room=pin,
            authorize=authorize,
        ):
            return
        previous = self._publisher.read_current(update.student_id, display, authorize=authorize)
        desired = plan_student_archive_update(
            previous,
            student_id=update.student_id,
            label_revision_id=update.label_revision_id,
            room=pin,
            rows=archive_rows_from_source(resolution, material.normalization),
            photos=material.photos,
            updated_at_utc=(
                update.created_at
                if previous is None
                else max(update.created_at, previous.manifest.updated_at_utc)
            ),
        )
        if desired is not previous:  # A crash after the committed view needs only the DB receipt.
            self._publisher.publish(desired, display, authorize=authorize)
