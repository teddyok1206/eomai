from __future__ import annotations

import io
import json
import struct
import subprocess
import zipfile
from pathlib import Path
from typing import Any, cast

import pytest
from eom_catalog_contracts import (
    OFFICE_DOCUMENT_REVIEW_INTAKE_MANIFEST_MEMBER,
    OfficeDocumentReviewConversionIdentity,
    OfficeDocumentReviewIntakeManifest,
    OfficeDocumentReviewIntakeManifestV3,
    OfficeDocumentReviewIntakeResponseV3,
    validate_contract,
)
from eom_catalog_service.application_server import CatalogApplicationServer
from eom_catalog_service.artifacts import CatalogArtifact
from eom_catalog_service.office_document_converter import OfficeDocumentConversionError
from eom_catalog_service.office_document_review_intake import (
    OfficeDocumentReviewIntakeError,
    OfficeDocumentReviewIntakeService,
    OfficeReviewArtifactCommitter,
)
from eom_catalog_service.settings import CatalogSettings
from eom_identifiers import sha256_file
from eom_orchestrator.artifacts import stage_file_set_artifact
from eom_orchestrator.errors import PlatformError
from eom_protocol import ErrorCode
from sqlalchemy import create_engine


def _png(width: int = 1200, height: int = 1800) -> bytes:
    return b"\x89PNG\r\n\x1a\n" + b"\x00\x00\x00\rIHDR" + struct.pack(">II", width, height)


def _hwpx_bytes() -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        mimetype = zipfile.ZipInfo("mimetype", date_time=(2026, 1, 1, 0, 0, 0))
        mimetype.compress_type = zipfile.ZIP_STORED
        archive.writestr(mimetype, b"application/hwp+zip")
        archive.writestr("Contents/header.xml", b"<header/>")
    return buffer.getvalue()


class _ArtifactRecorder:
    values: dict[str, Any] | None = None
    manifest: OfficeDocumentReviewIntakeManifest | None = None

    def commit_file_set(self, **values: Any) -> CatalogArtifact:
        self.values = values
        files = cast(dict[str, Path], values["files"])
        expected = cast(dict[str, str], values["expected_file_sha256"])
        assert {name: sha256_file(path) for name, path in files.items()} == expected
        raw_manifest: object = json.loads(
            files[OFFICE_DOCUMENT_REVIEW_INTAKE_MANIFEST_MEMBER].read_text(encoding="utf-8")
        )
        self.manifest = OfficeDocumentReviewIntakeManifest.model_validate(raw_manifest)
        stage_file_set_artifact(
            files=files,
            primary_file=values["primary_file"],
            job_id="job_" + "1" * 32,
            logical_artifact_id="artifact_" + "2" * 32,
            revision_id="rev_" + "3" * 32,
            artifact_type=values["artifact_type"],
            staging=files[values["primary_file"]].parent / "real-artifact-stage",
            manifest_version=values["manifest_version"],
            file_metadata=values["file_metadata"],
        )
        return CatalogArtifact(
            job_id="job_" + "1" * 32,
            artifact_id="artifact_" + "2" * 32,
            revision_id="rev_" + "3" * 32,
            content_hash=expected[OFFICE_DOCUMENT_REVIEW_INTAKE_MANIFEST_MEMBER],
            manifest_hash="sha256:" + "4" * 64,
            content_bytes=sum(path.stat().st_size for path in files.values()),
            nas_path="/non-live/document-review",
            manifest={
                "files": [
                    {"file_name": name, "sha256": digest}
                    for name, digest in sorted(expected.items())
                ]
            },
        )


class _FakeOfficeConverter:
    def __init__(self, staging_root: Path) -> None:
        self.root = staging_root / "office-conversion"
        self.root.mkdir(mode=0o700, exist_ok=True)

    def create_workspace(self) -> Path:
        workspace = self.root / ("officeconv_" + "5" * 32)
        workspace.mkdir(mode=0o700)
        return workspace

    def convert(
        self,
        workspace: Path,
        *,
        source_format: str,
    ) -> OfficeDocumentReviewConversionIdentity:
        assert source_format in {"HWP", "HWPX"}
        output = workspace / "converted/original.pdf"
        output.parent.mkdir(mode=0o700)
        output.write_bytes(b"%PDF-1.7\nconverted\n%%EOF\n")
        output.chmod(0o600)
        return OfficeDocumentReviewConversionIdentity(
            conversion_kind="LIBREOFFICE_H2ORESTART_PDF",
            review_pdf_sha256=sha256_file(output),
            libreoffice_version="LibreOffice test",
            libreoffice_sha256="sha256:" + "6" * 64,
            h2orestart_sha256="sha256:" + "7" * 64,
        )


class _MultiArtifactRecorder:
    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []
        self.primary_values: list[dict[str, Any]] = []

    def commit_file_set(self, **values: Any) -> CatalogArtifact:
        self.calls.append(values)
        ordinal = len(self.calls)
        files = cast(dict[str, Path], values["files"])
        expected = cast(dict[str, str], values["expected_file_sha256"])
        primary = cast(str, values["primary_file"])
        assert {name: sha256_file(path) for name, path in files.items()} == expected
        self.primary_values.append(json.loads(files[primary].read_text(encoding="utf-8")))
        stage_file_set_artifact(
            files=files,
            primary_file=primary,
            job_id="job_" + str(ordinal) * 32,
            logical_artifact_id="artifact_" + str(ordinal) * 32,
            revision_id="rev_" + str(ordinal) * 32,
            artifact_type=values["artifact_type"],
            staging=files[primary].parent / f"real-artifact-stage-{ordinal}",
            manifest_version=values["manifest_version"],
            file_metadata=values["file_metadata"],
        )
        return CatalogArtifact(
            job_id="job_" + str(ordinal) * 32,
            artifact_id="artifact_" + str(ordinal) * 32,
            revision_id="rev_" + str(ordinal) * 32,
            content_hash=expected[primary],
            manifest_hash="sha256:" + str(ordinal + 2) * 64,
            content_bytes=sum(path.stat().st_size for path in files.values()),
            nas_path=f"/non-live/document-review/{ordinal}",
            manifest={
                "files": [
                    {"file_name": name, "sha256": digest}
                    for name, digest in sorted(expected.items())
                ]
            },
        )


class _FailOfficeConverter(_FakeOfficeConverter):
    def convert(
        self,
        workspace: Path,
        *,
        source_format: str,
    ) -> OfficeDocumentReviewConversionIdentity:
        del workspace, source_format
        raise OfficeDocumentConversionError(
            "OFFICE_DOCUMENT_CONVERSION_RETURNED_FAILURE",
            "typed converter failure",
        )


class _FailProjectionCommitter(_MultiArtifactRecorder):
    def commit_file_set(self, **values: Any) -> CatalogArtifact:
        if self.calls:
            raise PlatformError(ErrorCode.ARTIFACT_COMMIT_FAILED, "synthetic commit failure")
        return super().commit_file_set(**values)


def _service(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> tuple[OfficeDocumentReviewIntakeService, _ArtifactRecorder]:
    staging_root = tmp_path / "staging"
    staging_root.mkdir(mode=0o700)
    pdfinfo = tmp_path / "pdfinfo"
    pdftoppm = tmp_path / "pdftoppm"
    pdfinfo.write_bytes(b"fixed-pdfinfo")
    pdftoppm.write_bytes(b"fixed-pdftoppm")
    monkeypatch.setattr(
        "eom_catalog_service.office_document_review_intake._require_executable",
        lambda value: value,
    )

    def run(arguments: list[str], *, timeout_seconds: float) -> subprocess.CompletedProcess[bytes]:
        assert timeout_seconds > 0
        Path(arguments[-1] + ".png").write_bytes(_png())
        return subprocess.CompletedProcess(arguments, 0, b"", b"")

    monkeypatch.setattr("eom_catalog_service.office_document_review_intake._run", run)
    monkeypatch.setattr(
        "eom_catalog_service.office_document_review_intake._pdf_page_count",
        lambda _binary, _source: 1,
    )
    settings = CatalogSettings(
        staging_root=staging_root,
        nas_artifact_root=tmp_path / "nas",
        intake_root=tmp_path / "intake",
    )
    service = OfficeDocumentReviewIntakeService(
        create_engine("sqlite+pysqlite:///:memory:"),
        settings,
        converter=cast(Any, _FakeOfficeConverter(staging_root)),
        pdfinfo=pdfinfo,
        pdftoppm=pdftoppm,
    )
    recorder = _ArtifactRecorder()
    service.artifacts = cast(OfficeReviewArtifactCommitter, recorder)
    return service, recorder


@pytest.mark.parametrize(
    ("source_format", "filename", "payload", "expected_source_member", "editable"),
    [
        ("PDF", "검토.pdf", b"%PDF-1.7\nsource\n%%EOF\n", "source/original.pdf", False),
        (
            "HWP",
            "검토.hwp",
            bytes.fromhex("d0cf11e0a1b11ae1") + b"source",
            "source/original.hwp",
            False,
        ),
        ("HWPX", "검토.hwpx", _hwpx_bytes(), "source/original.hwpx", True),
    ],
)
def test_office_intake_preserves_source_and_projects_one_review_pdf(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    source_format: str,
    filename: str,
    payload: bytes,
    expected_source_member: str,
    editable: bool,
) -> None:
    service, recorder = _service(tmp_path, monkeypatch)
    source = tmp_path / filename
    source.write_bytes(payload)

    pointer = service.ingest(
        source,
        original_filename=filename,
        source_format=source_format,
        actor_id="operator_" + "a" * 32,
        idempotency_key=f"api:document-review:{source_format.casefold()}",
    )

    assert source.read_bytes() == payload
    assert pointer.source_format == source_format
    assert pointer.original_source.member_path == expected_source_member
    assert pointer.review_document.source_pdf.member_path == "source/original.pdf"
    assert pointer.review_document.page_count == 1
    assert (pointer.editable_hwpx is not None) is editable
    if pointer.editable_hwpx is not None:
        assert pointer.editable_hwpx == pointer.original_source
    assert recorder.values is not None
    assert recorder.values["protocol_version"] == "catalog/1.17"
    assert recorder.values["artifact_type"] == "document-review-source-v2"
    assert recorder.values["primary_file"] == OFFICE_DOCUMENT_REVIEW_INTAKE_MANIFEST_MEMBER
    expected_files = {
        OFFICE_DOCUMENT_REVIEW_INTAKE_MANIFEST_MEMBER,
        expected_source_member,
        "pages/page-0001.png",
    }
    if source_format != "PDF":
        expected_files.add("source/original.pdf")
    assert set(recorder.values["files"]) == expected_files
    assert recorder.manifest is not None
    assert recorder.manifest.source_format == source_format
    assert recorder.manifest.editable_hwpx is not None if editable else True
    assert list(service.settings.staging_root.rglob("officeconv_*")) == []


def test_office_intake_rejects_declared_format_signature_mismatch(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    service, recorder = _service(tmp_path, monkeypatch)
    source = tmp_path / "forged.hwpx"
    source.write_bytes(b"%PDF-1.7\nnot hwpx\n")

    with pytest.raises(OfficeDocumentReviewIntakeError) as error:
        service.ingest(
            source,
            original_filename="forged.hwpx",
            source_format="HWPX",
            actor_id="operator_" + "a" * 32,
            idempotency_key="api:document-review:forged",
        )

    assert error.value.code == "DOCUMENT_REVIEW_SIGNATURE_INVALID"
    assert recorder.values is None


def test_normalized_hwp_named_hwpx_keeps_source_bytes_and_explicit_submission_name(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    service, recorder = _service(tmp_path, monkeypatch)
    source = tmp_path / "교재.hwp"
    payload = _hwpx_bytes()
    source.write_bytes(payload)
    expected_hash = sha256_file(source)

    pointer = service.ingest(
        source,
        original_filename=source.name + ".hwpx",
        source_format="HWPX",
        actor_id="operator_" + "a" * 32,
        idempotency_key="api:document-review:normalized-filename",
    )

    assert source.name == "교재.hwp"
    assert source.read_bytes() == payload
    assert pointer.original_filename == "교재.hwp.hwpx"
    assert pointer.source_format == "HWPX"
    assert pointer.original_source.member_path == "source/original.hwpx"
    assert pointer.original_source.sha256 == expected_hash
    assert recorder.manifest is not None
    assert recorder.manifest.original_filename == "교재.hwp.hwpx"


def test_normalized_submission_name_does_not_admit_arbitrary_zip(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    service, recorder = _service(tmp_path, monkeypatch)
    source = tmp_path / "not-hwpx.hwp"
    with zipfile.ZipFile(source, "w") as archive:
        archive.writestr("notes.txt", b"not a Hancom package")

    with pytest.raises(OfficeDocumentReviewIntakeError) as failure:
        service.ingest(
            source,
            original_filename=source.name + ".hwpx",
            source_format="HWPX",
            actor_id="operator_" + "a" * 32,
            idempotency_key="api:document-review:normalized-invalid-package",
        )

    assert failure.value.code == "DOCUMENT_REVIEW_SOURCE_INVALID"
    assert recorder.values is None


def test_office_intake_does_not_offer_hwp_correction(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    service, _recorder = _service(tmp_path, monkeypatch)
    source = tmp_path / "legacy.hwp"
    source.write_bytes(bytes.fromhex("d0cf11e0a1b11ae1") + b"source")

    pointer = service.ingest(
        source,
        original_filename="legacy.hwp",
        source_format="HWP",
        actor_id="operator_" + "a" * 32,
        idempotency_key="api:document-review:hwp-no-edit",
    )

    assert pointer.editable_hwpx is None


def test_durable_office_intake_commits_source_before_separate_projection(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    service, _ = _service(tmp_path, monkeypatch)
    recorder = _MultiArtifactRecorder()
    service.artifacts = cast(OfficeReviewArtifactCommitter, recorder)
    source = tmp_path / "durable.hwpx"
    source.write_bytes(_hwpx_bytes())

    pointer = service.ingest(
        source,
        original_filename="durable.hwpx",
        source_format="HWPX",
        actor_id="operator_" + "a" * 32,
        idempotency_key="api:document-review:durable-success",
        durable_source=True,
    )

    assert pointer.original_source.artifact_id == "artifact_" + "1" * 32
    assert pointer.review_document.source_pdf.artifact_id == "artifact_" + "2" * 32
    assert pointer.original_source.artifact_id != pointer.review_document.source_pdf.artifact_id
    assert recorder.calls[0]["artifact_type"] == "document-review-source-upload-v1"
    assert set(recorder.calls[0]["files"]) == {
        "source-upload-manifest.json",
        "source/original.hwpx",
    }
    assert recorder.calls[1]["artifact_type"] == "document-review-projection-v3"
    assert recorder.calls[1]["primary_file"] == OFFICE_DOCUMENT_REVIEW_INTAKE_MANIFEST_MEMBER
    assert "source/original.hwpx" not in recorder.calls[1]["files"]
    manifest = OfficeDocumentReviewIntakeManifestV3.model_validate(recorder.primary_values[1])
    assert manifest.original_source == pointer.original_source
    response = OfficeDocumentReviewIntakeResponseV3(status="OK", document=pointer)
    stream = io.BytesIO()
    CatalogApplicationServer.write_office_document_review_intake_response_v3(stream, response)
    response_payload = json.loads(stream.getvalue())
    validate_contract(
        "document-review-intake-response-v3",
        response_payload,
    )
    assert response_payload["document"]["review_document"]["pages"][0]["text_layer"] is None


def test_durable_office_intake_returns_retained_source_on_conversion_failure(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    service, _ = _service(tmp_path, monkeypatch)
    recorder = _MultiArtifactRecorder()
    service.artifacts = cast(OfficeReviewArtifactCommitter, recorder)
    service.converter = cast(Any, _FailOfficeConverter(service.settings.staging_root))
    source = tmp_path / "durable-failure.hwpx"
    source.write_bytes(_hwpx_bytes())

    with pytest.raises(OfficeDocumentReviewIntakeError) as error:
        service.ingest(
            source,
            original_filename="durable-failure.hwpx",
            source_format="HWPX",
            actor_id="operator_" + "a" * 32,
            idempotency_key="api:document-review:durable-failure",
            durable_source=True,
        )

    assert error.value.code == "OFFICE_DOCUMENT_CONVERSION_RETURNED_FAILURE"
    assert error.value.retained_source is not None
    assert error.value.retained_source.artifact_id == "artifact_" + "1" * 32
    assert len(recorder.calls) == 1
    assert recorder.calls[0]["artifact_type"] == "document-review-source-upload-v1"


def test_durable_office_intake_retains_source_on_projection_failure(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    service, _ = _service(tmp_path, monkeypatch)
    recorder = _MultiArtifactRecorder()
    service.artifacts = cast(OfficeReviewArtifactCommitter, recorder)
    source = tmp_path / "durable-projection-failure.hwpx"
    source.write_bytes(_hwpx_bytes())

    def fail_page_count(_pdfinfo: Path, _source: Path) -> int:
        raise RuntimeError("synthetic projection failure")

    monkeypatch.setattr(
        "eom_catalog_service.office_document_review_intake._pdf_page_count",
        fail_page_count,
    )
    with pytest.raises(OfficeDocumentReviewIntakeError) as error:
        service.ingest(
            source,
            original_filename="durable-projection-failure.hwpx",
            source_format="HWPX",
            actor_id="operator_" + "a" * 32,
            idempotency_key="api:document-review:durable-projection-failure",
            durable_source=True,
        )

    assert error.value.code == "DOCUMENT_REVIEW_PDF_INVALID"
    assert error.value.retained_source is not None
    assert error.value.retained_source.artifact_id == "artifact_" + "1" * 32
    assert len(recorder.calls) == 1
    assert recorder.calls[0]["artifact_type"] == "document-review-source-upload-v1"


def test_durable_office_intake_normalizes_projection_artifact_commit_failure(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    service, _ = _service(tmp_path, monkeypatch)
    recorder = _FailProjectionCommitter()
    service.artifacts = cast(OfficeReviewArtifactCommitter, recorder)
    source = tmp_path / "durable-commit-failure.hwpx"
    source.write_bytes(_hwpx_bytes())

    with pytest.raises(OfficeDocumentReviewIntakeError) as error:
        service.ingest(
            source,
            original_filename="durable-commit-failure.hwpx",
            source_format="HWPX",
            actor_id="operator_" + "a" * 32,
            idempotency_key="api:document-review:durable-commit-failure",
            durable_source=True,
        )

    assert error.value.code == "CATALOG_ARTIFACT_COMMIT_FAILED"
    assert error.value.retained_source is not None
    assert error.value.retained_source.artifact_id == "artifact_" + "1" * 32


def test_durable_office_intake_retains_source_before_converter_dependency_resolution(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    service, _ = _service(tmp_path, monkeypatch)
    recorder = _MultiArtifactRecorder()
    service.artifacts = cast(OfficeReviewArtifactCommitter, recorder)
    service.converter = None
    source = tmp_path / "durable-unavailable.hwpx"
    source.write_bytes(_hwpx_bytes())

    def unavailable_converter(_staging_root: Path, *, profile: object) -> object:
        from eom_catalog_service.office_conversion_profiles import DOCUMENT_REVIEW_OFFICE_PROFILE

        assert profile == DOCUMENT_REVIEW_OFFICE_PROFILE
        raise OfficeDocumentConversionError(
            "OFFICE_DOCUMENT_CONVERTER_UNAVAILABLE",
            "synthetic missing dependency",
        )

    monkeypatch.setattr(
        "eom_catalog_service.office_document_review_intake.SystemdOfficeDocumentConverter",
        unavailable_converter,
    )
    with pytest.raises(OfficeDocumentReviewIntakeError) as error:
        service.ingest(
            source,
            original_filename="durable-unavailable.hwpx",
            source_format="HWPX",
            actor_id="operator_" + "a" * 32,
            idempotency_key="api:document-review:durable-unavailable",
            durable_source=True,
        )

    assert error.value.code == "OFFICE_DOCUMENT_CONVERTER_UNAVAILABLE"
    assert error.value.retained_source is not None
    assert error.value.retained_source.artifact_id == "artifact_" + "1" * 32
    assert len(recorder.calls) == 1
    assert recorder.calls[0]["artifact_type"] == "document-review-source-upload-v1"
