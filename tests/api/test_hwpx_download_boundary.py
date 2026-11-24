from __future__ import annotations

import os
import socket
import threading
from pathlib import Path
from uuid import uuid4

import pytest
from eom_api.services.hwpx_download_client import HwpxDownloadClient
from eom_hwpx_contracts.variation_merge import (
    VariationHwpxDocument,
    VariationHwpxDownloadRequest,
    VariationHwpxMergeOrder,
)
from eom_hwpx_manager.application_service import SecureHwpxDownload
from eom_hwpx_manager.download_server import HwpxDownloadServer
from eom_hwpx_manager.errors import HwpxManagerError, HwpxManagerErrorCode
from eom_identifiers import sha256_file

BUILD_ID = "hwpxbuild_" + "a" * 32


class FixtureDownloadService:
    def __init__(self, output: Path) -> None:
        self.output = output
        self.requested: list[str] = []
        self.merge: VariationHwpxMergeOrder | None = None

    def secure_download(self, build_id: str) -> SecureHwpxDownload:
        self.requested.append(build_id)
        if not self.output.is_file():
            raise HwpxManagerError(
                HwpxManagerErrorCode.HWPX_APPLICATION_BUILD_NOT_FOUND, "fixture output missing"
            )
        return SecureHwpxDownload(
            fd=os.open(self.output, os.O_RDONLY | os.O_CLOEXEC),
            filename="eom-fixture.hwpx",
            content_length=self.output.stat().st_size,
            sha256=sha256_file(self.output),
        )

    def secure_curated_download(self, build_id: str) -> SecureHwpxDownload:
        return self.secure_download(build_id)

    def secure_variation_download(
        self, request: VariationHwpxDownloadRequest
    ) -> SecureHwpxDownload:
        return self.secure_download(request.build_id)

    def request_variation_merge(self, order: VariationHwpxMergeOrder) -> str:
        if self.merge is not None and self.merge != order:
            raise HwpxManagerError(
                HwpxManagerErrorCode.HWPX_RESULT_INVALID, "fixture order changed"
            )
        self.merge = order
        return "job_" + "a" * 32


@pytest.mark.parametrize("kind", ["single", "curated", "variation"])
@pytest.mark.parametrize("exists", [True, False], ids=["output", "not-found"])
def test_download_contracts_through_private_manager_socket(
    tmp_path: Path, kind: str, exists: bool
) -> None:
    runtime = tmp_path / "run"
    runtime.mkdir(mode=0o750)
    runtime.chmod(0o750)
    socket_path = runtime / "manager.sock"
    output = tmp_path / "fixture.hwpx"
    if exists:
        output.write_bytes(b"TEST_ONLY_VALIDATED_HWPX")
    service = FixtureDownloadService(output)
    server = HwpxDownloadServer(
        service,
        socket_path=socket_path,
        allowed_uid=os.geteuid(),
        expected_gid=os.getegid(),
    )
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        client = HwpxDownloadClient(socket_path)

        def fetch():
            if kind == "variation":
                return client.download_variation(
                    VariationHwpxDownloadRequest(
                        build_id=BUILD_ID,
                        run_id="variationrun_" + "b" * 32,
                        operator_id="operator_" + "c" * 32,
                    )
                )
            if kind == "curated":
                return client.download_curated(BUILD_ID)
            return client.download(BUILD_ID)

        if exists:
            download = fetch()
            assert b"".join(download.iter_chunks()) == output.read_bytes()
            assert download.sha256 == sha256_file(output)
        else:
            with pytest.raises(HwpxManagerError) as error:
                fetch()
            assert error.value.code is HwpxManagerErrorCode.HWPX_APPLICATION_BUILD_NOT_FOUND
        assert service.requested == [BUILD_ID]
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)
    assert not socket_path.exists()


def test_download_boundary_has_no_nas_path_or_arbitrary_request_surface() -> None:
    api_unit = Path("infra/systemd/eom-api.service").read_text(encoding="utf-8")
    router = Path("apps/application_api/eom_api/routers/hwpx.py").read_text(encoding="utf-8")
    client = Path("apps/application_api/eom_api/services/hwpx_download_client.py").read_text(
        encoding="utf-8"
    )
    assert "InaccessiblePaths=/mnt/nas" in api_unit
    assert "hwpx_downloads.download(build_id)" in router
    assert "/mnt/nas" not in client
    assert "shell=True" not in client
    assert "command" not in client


def test_manager_rejects_non_protocol_request_without_file_access(tmp_path: Path) -> None:
    runtime = tmp_path / "run"
    runtime.mkdir(mode=0o750)
    runtime.chmod(0o750)
    output = tmp_path / "fixture.hwpx"
    output.write_bytes(b"TEST_ONLY_VALIDATED_HWPX")
    service = FixtureDownloadService(output)
    server = HwpxDownloadServer(
        service,
        socket_path=runtime / "manager.sock",
        allowed_uid=os.geteuid(),
        expected_gid=os.getegid(),
    )
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        connection = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        connection.settimeout(2)
        connection.connect(str(runtime / "manager.sock"))
        connection.sendall(b'{"operation":"download","path":"/etc/shadow"}\n')
        header = connection.recv(4096)
        connection.close()
        assert b"HWPX_DOWNLOAD_REQUEST_INVALID" in header
        assert service.requested == []
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


@pytest.mark.parametrize("allowed", [True, False])
def test_variation_merge_transfers_only_exact_order_to_matching_peer(
    tmp_path: Path, allowed: bool
) -> None:
    runtime = tmp_path / "run"
    runtime.mkdir()
    runtime.chmod(0o750)
    socket_path = runtime / "manager.sock"
    service = FixtureDownloadService(tmp_path / "unused.hwpx")
    server = HwpxDownloadServer(
        service,
        socket_path=socket_path,
        allowed_uid=os.geteuid() if allowed else os.geteuid() + 1,
        expected_gid=os.getegid(),
    )
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        request = VariationHwpxMergeOrder(
            run_id="variationrun_" + uuid4().hex,
            operator_id="operator_" + uuid4().hex,
            sources=tuple(
                VariationHwpxDocument(
                    build_id="hwpxbuild_" + uuid4().hex,
                    item_revision_id="itemrev_" + uuid4().hex,
                    artifact_id="artifact_" + uuid4().hex,
                    artifact_revision_id="rev_" + uuid4().hex,
                    sha256="sha256:" + "a" * 64,
                )
                for _ in range(50)
            ),
        )
        client = HwpxDownloadClient(socket_path)
        if not allowed:
            with pytest.raises(HwpxManagerError) as denied:
                client.request_variation_merge(request)
            assert denied.value.code is HwpxManagerErrorCode.HWPX_BUILDER_UNAVAILABLE
            assert service.merge is None
            return
        job = client.request_variation_merge(request)
        assert service.merge == request
        assert client.request_variation_merge(request) == job
        with pytest.raises(HwpxManagerError) as conflict:
            client.request_variation_merge(
                request.model_copy(update={"sources": request.sources[::-1]})
            )
        assert conflict.value.code is HwpxManagerErrorCode.HWPX_RESULT_INVALID
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)
