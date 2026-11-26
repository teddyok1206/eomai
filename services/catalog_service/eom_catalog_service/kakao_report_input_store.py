"""Publish or reopen one child's exact prepared input through the existing Artifact owner."""

import re
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

from eom_catalog_contracts.kakao_report_evidence import (
    MAX_REPORT_INDEX_BYTES,
    REPORT_EVIDENCE_MEMBER,
    REPORT_EVIDENCE_REF,
    REPORT_INPUT_MEMBER,
    REPORT_INPUT_REF,
    KakaoReportEvidenceIndex,
)
from eom_catalog_contracts.kakao_report_requests import KakaoReportStudentSources
from eom_kakao_archive_contracts.render import canonical_bytes, sha256
from eom_kakao_archive_contracts.report_coupling import (
    MAX_REPORT_INPUT_BYTES,
    KakaoReportCouplingInput,
)
from eom_orchestrator.control_service import ControlPlaneError
from eom_orchestrator.file_set_control_artifacts import (
    ControlFileSetMember,
    ControlFileSetPublisher,
)
from eom_orchestrator.state_machine import JobState
from eom_protocol.artifact_members import ArtifactMemberPointer

from .artifacts import CatalogArtifactService
from .kakao_archive_authorization import KakaoArchiveError
from .kakao_report_evidence import KakaoReportEvidencePreparer
from .kakao_report_sources import KakaoReportPrincipal, KakaoReportSources
from .kakao_source_pointers import resolve_optional_kakao_json_sibling
from .kakao_source_service import KakaoSourceService, source_admission_pointers

_TYPE = "control_kakao_report_input"
_INVALID = "KAKAO_REPORT_INPUT_ARTIFACT_INVALID"


def _publication_key(child_id: str) -> str:
    if (
        not isinstance(child_id, str)
        or re.fullmatch(r"kakaoreportchild_[0-9a-f]{32}", child_id) is None
    ):
        raise KakaoArchiveError(_INVALID)
    return "kakao:report-input:" + child_id


@dataclass(frozen=True, slots=True)
class StoredKakaoReportInput:
    index_pointer: ArtifactMemberPointer
    input_pointer: ArtifactMemberPointer
    index: KakaoReportEvidenceIndex
    work: KakaoReportCouplingInput = field(repr=False)
    input_bytes: int
    source_references: tuple[ArtifactMemberPointer, ...] = field(repr=False)


class KakaoReportInputStore:
    """Only the trusted report application provides the previously reserved child ID."""

    def __init__(
        self,
        scopes: KakaoReportSources,
        sources: KakaoSourceService,
        artifacts: CatalogArtifactService,
        publisher: ControlFileSetPublisher,
        *,
        source_commit: str,
    ) -> None:
        self._scopes, self._sources = scopes, sources
        self._artifacts, self._publisher = artifacts, publisher
        self._source_commit = source_commit
        self._prepare = KakaoReportEvidencePreparer(scopes, sources)

    def _find(self, key: str) -> ArtifactMemberPointer | None:
        try:
            return self._publisher.find_published_primary_member(
                idempotency_key=key, artifact_type=_TYPE
            )
        except ControlPlaneError as error:
            if error.code != "CONTROL_FILE_SET_INCOMPLETE":
                raise
            state = self._publisher.publication_state(idempotency_key=key, artifact_type=_TYPE)
            if state in {None, JobState.SUCCEEDED, JobState.FAILED, JobState.CANCELLED}:
                raise
            return None

    def _source_references(
        self,
        actor: KakaoReportPrincipal,
        index: KakaoReportEvidenceIndex,
    ) -> tuple[ArtifactMemberPointer, ...]:
        self._scopes.reauthorize(actor, index.selection)
        references = dict.fromkeys(index.references())
        for pin in index.selection.sources:
            confirmed = self._sources.get_source(
                actor,
                index.selection.source_binding_id,
                pin.room_id,
                source_revision_id=pin.source_revision_id,
            )
            if confirmed.manifest != pin.resolution:
                raise KakaoArchiveError(_INVALID)
            references.update(
                dict.fromkeys(source_admission_pointers(confirmed.resolution.admission))
            )
        return tuple(references)

    def reauthorize_opened(
        self,
        actor: KakaoReportPrincipal,
        stored: StoredKakaoReportInput,
        extra: tuple[ArtifactMemberPointer, ...] = (),
    ) -> str:
        # The immutable manifests were read and verified during open_exact. Recheck
        # the same pins and access after I/O without reading their bytes again.
        return self._scopes.reauthorize(
            actor,
            stored.index.selection,
            artifact_references=(
                stored.index_pointer,
                stored.input_pointer,
                *stored.source_references,
                *extra,
            ),
        )

    def publish_one(
        self, actor: KakaoReportPrincipal, child_id: str, selection: KakaoReportStudentSources
    ) -> StoredKakaoReportInput:
        key = _publication_key(child_id)
        self._scopes.reauthorize(actor, selection)
        expected = self._find(key)
        if expected is not None:
            return self.open_exact(actor, child_id, selection, expected)
        prepared = self._prepare.prepare(actor, selection)
        body = prepared.worker_input.encoded()
        index = KakaoReportEvidenceIndex(
            child_id=child_id,
            selection=selection,
            input_sha256=sha256(body),
            messages=prepared.messages,
            photos=prepared.photos,
            unplaced_photos=prepared.unplaced_photos,
            media_incomplete=prepared.media_incomplete,
        )
        receipt = canonical_bytes(index.model_dump(mode="json"))
        if len(receipt) > MAX_REPORT_INDEX_BYTES or len(body) > MAX_REPORT_INPUT_BYTES:
            raise KakaoArchiveError("KAKAO_REPORT_INPUT_LIMIT")
        with tempfile.TemporaryDirectory(
            prefix="kakao-report-input.", dir=self._artifacts.settings.staging_root
        ) as directory:

            def member(name: str, payload: bytes, schema: str) -> ControlFileSetMember:
                path = Path(directory) / name
                with path.open("xb") as stream:
                    stream.write(payload)
                return ControlFileSetMember(
                    name, path, sha256(payload), len(payload), schema, "application/json"
                )

            members = (
                member(REPORT_EVIDENCE_MEMBER, receipt, REPORT_EVIDENCE_REF),
                member(REPORT_INPUT_MEMBER, body, REPORT_INPUT_REF),
            )
            references = self._source_references(actor, index)
            self._scopes.reauthorize(actor, index.selection, artifact_references=references)
            published = self._publisher.publish_first_observation(
                members=members,
                primary_file=REPORT_EVIDENCE_MEMBER,
                artifact_type=_TYPE,
                manifest_version="catalog-file-set/1.0",
                idempotency_key=key,
                source_commit=self._source_commit,
            )
        if (
            published.primary_file != REPORT_EVIDENCE_MEMBER
            or published.primary_sha256 != members[0].sha256
        ):
            raise KakaoArchiveError(_INVALID)
        return self.open_exact(
            actor,
            child_id,
            selection,
            ArtifactMemberPointer(
                artifact_id=published.artifact_id,
                artifact_revision_id=published.artifact_revision_id,
                member_path=REPORT_EVIDENCE_MEMBER,
                schema_ref=REPORT_EVIDENCE_REF,
                media_type="application/json",
                sha256=published.primary_sha256,
            ),
        )

    def _read(self, pointer: ArtifactMemberPointer, limit: int) -> bytes:
        opened = self._artifacts.open_verified_member(
            artifact_id=pointer.artifact_id,
            revision_id=pointer.artifact_revision_id,
            member_path=pointer.member_path,
            schema_ref=pointer.schema_ref,
            media_type=pointer.media_type,
            sha256=pointer.sha256,
            max_bytes=limit,
        )
        with opened.stream as stream:
            raw = stream.read(limit + 1)
        if not 0 < len(raw) <= limit or sha256(raw) != pointer.sha256:
            raise KakaoArchiveError(_INVALID)
        return raw

    def open_exact(
        self,
        actor: KakaoReportPrincipal,
        child_id: str,
        selection: KakaoReportStudentSources,
        pointer: ArtifactMemberPointer,
    ) -> StoredKakaoReportInput:
        """No preparation or new slot run on a stored read or completed publication replay."""
        _publication_key(child_id)
        self._scopes.reauthorize(actor, selection)
        if (pointer.member_path, pointer.schema_ref, pointer.media_type) != (
            REPORT_EVIDENCE_MEMBER,
            REPORT_EVIDENCE_REF,
            "application/json",
        ):
            raise KakaoArchiveError(_INVALID)
        try:
            raw = self._read(pointer, MAX_REPORT_INDEX_BYTES)
            index = KakaoReportEvidenceIndex.model_validate_json(raw)
            if raw != canonical_bytes(index.model_dump(mode="json")) or (
                index.child_id,
                index.selection,
            ) != (child_id, selection):
                raise KakaoArchiveError("KAKAO_REPORT_INPUT_SCOPE_MISMATCH")
            with self._scopes.sessions.begin() as session:
                worker = resolve_optional_kakao_json_sibling(
                    session, pointer, member_path=REPORT_INPUT_MEMBER, schema_ref=REPORT_INPUT_REF
                )
            if worker is None or worker.sha256 != index.input_sha256:
                raise KakaoArchiveError(_INVALID)
            encoded = self._read(worker, MAX_REPORT_INPUT_BYTES)
            work = index.verify_input(encoded)
            stored = StoredKakaoReportInput(
                pointer, worker, index, work, len(encoded), self._source_references(actor, index)
            )
            self.reauthorize_opened(actor, stored)
            return stored
        except KakaoArchiveError:
            raise
        except (ValueError, OSError):
            raise KakaoArchiveError(_INVALID) from None
