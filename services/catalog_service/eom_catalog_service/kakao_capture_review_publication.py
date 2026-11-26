"""Convert private room-only downloads to validated original Artifact pointers."""

import re
from collections.abc import Callable

from eom_catalog_contracts.kakao_capture_review_photos import (
    KakaoCaptureReviewPhoto,
    KakaoCaptureReviewPhotos,
)
from eom_identifiers import sha256_bytes
from eom_kakao_archive_contracts.capture import CaptureRoomReport
from eom_kakao_archive_contracts.open_room_download import OpenRoomPhotoMember

from .artifacts import CatalogArtifactService
from .kakao_capture_proposal import CaptureReviewDownloads, InvalidKakaoCaptureBytes
from .kakao_media_publication import InvalidKakaoMedia, KakaoMediaPublication, publish_kakao_media


def publish_capture_review_photos(
    artifacts: CatalogArtifactService,
    *,
    downloads: CaptureReviewDownloads,
    report: CaptureRoomReport,
    command_sha256: str,
    read_photo: Callable[[OpenRoomPhotoMember], bytes],
    authorize: Callable[[], None],
) -> KakaoCaptureReviewPhotos:
    photos: list[KakaoCaptureReviewPhoto] = []
    published: dict[str, KakaoMediaPublication] = {}
    rejected = 0
    for entry in downloads.downloads:
        photo = entry.member
        match = re.fullmatch(r"outputs/photo-([1-6])\.bin", photo.relative_path)
        if match is None:
            raise InvalidKakaoCaptureBytes("KAKAO_ARCHIVE_CAPTURE_DOWNLOAD_INVALID")
        authorize()
        raw = read_photo(photo)
        if (
            type(raw) is not bytes
            or len(raw) != photo.size_bytes
            or sha256_bytes(raw) != photo.sha256
        ):
            raise InvalidKakaoCaptureBytes("KAKAO_ARCHIVE_CAPTURE_DOWNLOAD_MISMATCH")
        publication = published.get(photo.sha256)
        if publication is None:
            try:
                publication = publish_kakao_media(
                    artifacts,
                    source_binding_id=report.source_binding_id,
                    source=raw,
                    authorize=authorize,
                )
            except InvalidKakaoMedia:
                rejected += 1
                continue
            published[photo.sha256] = publication
        photos.append(
            KakaoCaptureReviewPhoto(
                ordinal=int(match[1]),
                reason=entry.reason,
                original=publication.original,
                media_receipt=publication.manifest,
                byte_count=publication.receipt.source_bytes,
            )
        )
    authorize()
    return KakaoCaptureReviewPhotos(
        source_binding_id=report.source_binding_id,
        room_id=report.room_id,
        attempt_id=report.execution.attempt_id,
        command_sha256=command_sha256,
        csv_sha256=report.raw_csv.sha256,
        handoff_sha256=downloads.handoff_sha256,
        photos=tuple(sorted(photos, key=lambda photo: photo.ordinal)),
        rejected_count=rejected,
    )
