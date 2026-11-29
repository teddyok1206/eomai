"""Materialize one immutable periodic plan with the existing control Artifact owner."""

import tempfile
from collections.abc import Callable
from pathlib import Path

from eom_catalog_contracts.kakao_periodic import PERIODIC_PLAN_REF, KakaoPeriodicPlan
from eom_orchestrator.file_set_control_artifacts import (
    ControlFileSetMember,
    ControlFileSetPublisher,
)
from eom_protocol.artifact_members import ArtifactMemberPointer
from jsonschema import ValidationError

from .artifacts import CatalogArtifactService
from .kakao_archive_authorization import KakaoArchiveError
from .kakao_periodic_plan import PeriodicCollectionPlan

PERIODIC_PLAN_MEMBER_NAME = "plan.json"
PERIODIC_PLAN_ARTIFACT_TYPE = "control_kakao_periodic_plan"
_MEDIA = "application/json"
_MAX_PLAN_BYTES = 4 * 1024 * 1024
_INVALID = "KAKAO_ARCHIVE_PERIODIC_PLAN_INVALID"


def publish_periodic_plan(
    plan: PeriodicCollectionPlan,
    *,
    publisher: ControlFileSetPublisher,
    source_commit: str,
    authorize: Callable[[], None],
) -> ArtifactMemberPointer:
    """Same-window repeats recover the exact plan; a different plan conflicts."""
    authorize()
    raw = plan.encoded()
    if not 0 < len(raw) <= _MAX_PLAN_BYTES:
        raise KakaoArchiveError(_INVALID)
    with tempfile.TemporaryDirectory(
        prefix="kakao-periodic-plan.", dir=publisher.settings.staging_root
    ) as workspace:
        path = Path(workspace) / PERIODIC_PLAN_MEMBER_NAME
        with path.open("xb") as stream:
            stream.write(raw)
        authorize()
        stored = publisher.publish_first_observation(
            members=(
                ControlFileSetMember(
                    PERIODIC_PLAN_MEMBER_NAME,
                    path,
                    plan.plan_sha256,
                    len(raw),
                    PERIODIC_PLAN_REF,
                    _MEDIA,
                ),
            ),
            primary_file=PERIODIC_PLAN_MEMBER_NAME,
            artifact_type=PERIODIC_PLAN_ARTIFACT_TYPE,
            manifest_version="catalog-file-set/1.0",
            idempotency_key="kakao:periodic-plan:" + plan.window_key.removeprefix("sha256:"),
            source_commit=source_commit,
        )
    authorize()
    if (stored.primary_file, stored.primary_sha256) != (
        PERIODIC_PLAN_MEMBER_NAME,
        plan.plan_sha256,
    ):
        raise KakaoArchiveError(_INVALID)
    return ArtifactMemberPointer(
        artifact_id=stored.artifact_id,
        artifact_revision_id=stored.artifact_revision_id,
        member_path=stored.primary_file,
        schema_ref=PERIODIC_PLAN_REF,
        media_type=_MEDIA,
        sha256=stored.primary_sha256,
    )


def read_periodic_plan(
    pointer: ArtifactMemberPointer,
    *,
    expected_binding_id: str,
    expected_window_key: str,
    artifacts: CatalogArtifactService,
    authorize: Callable[[], None],
) -> PeriodicCollectionPlan:
    """Restore one exact revision; caller supplies current Catalog authorization."""
    authorize()
    if (pointer.member_path, pointer.schema_ref, pointer.media_type) != (
        PERIODIC_PLAN_MEMBER_NAME,
        PERIODIC_PLAN_REF,
        _MEDIA,
    ):
        raise KakaoArchiveError(_INVALID)
    try:
        opened = artifacts.open_verified_member(
            artifact_id=pointer.artifact_id,
            revision_id=pointer.artifact_revision_id,
            member_path=pointer.member_path,
            sha256=pointer.sha256,
            schema_ref=pointer.schema_ref,
            media_type=pointer.media_type,
            max_bytes=_MAX_PLAN_BYTES,
        )
        with opened.stream as stream:
            raw = stream.read(_MAX_PLAN_BYTES + 1)
        if len(raw) != opened.content_length or len(raw) > _MAX_PLAN_BYTES:
            raise ValueError(_INVALID)
        plan = PeriodicCollectionPlan(KakaoPeriodicPlan.model_validate_json(raw))
        if (plan.spec.source_binding_id, plan.window_key) != (
            expected_binding_id,
            expected_window_key,
        ) or plan.plan_sha256 != pointer.sha256:
            raise ValueError(_INVALID)
    except (OSError, ValueError, ValidationError):
        raise KakaoArchiveError(_INVALID) from None
    authorize()
    return plan
