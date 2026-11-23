"""Private Unix-socket streaming boundary for validated HWPX artifacts."""

from __future__ import annotations

import grp
import json
import os
import pwd
import socket
import socketserver
import stat
import struct
from pathlib import Path
from typing import Any, Protocol, cast

from eom_hwpx_contracts import (
    HwpxManagerDownloadRequest,
    HwpxManagerDownloadResponse,
    validate_contract,
)
from eom_hwpx_contracts.curated_download import (
    CuratedManagerDownloadRequest,
    CuratedManagerDownloadResponse,
)
from eom_hwpx_contracts.variation_merge import (
    MERGE_PROTOCOL,
    VariationHwpxDownloadRequest,
    VariationHwpxMergeOrder,
    VariationHwpxMergeReceipt,
)
from jsonschema import ValidationError as JsonSchemaValidationError

from eom_hwpx_manager.application_service import SecureHwpxDownload
from eom_hwpx_manager.errors import HwpxManagerError

MANAGER_SOCKET = Path("/run/eom-hwpx-api/manager.sock")
MAX_HEADER_BYTES = 4096
MAX_MERGE_REQUEST_BYTES = 32 * 1024
SOCKET_MODE = 0o660
RUNTIME_DIRECTORY_MODE = 0o750


class SecureDownloadResolver(Protocol):
    """Resolve a validated download without exposing storage details to the socket server."""

    def secure_download(self, build_id: str) -> SecureHwpxDownload: ...

    def secure_curated_download(self, build_id: str) -> SecureHwpxDownload: ...

    def secure_variation_download(
        self, request: VariationHwpxDownloadRequest
    ) -> SecureHwpxDownload: ...

    def request_variation_merge(self, order: VariationHwpxMergeOrder) -> str: ...


class _ThreadingUnixServer(socketserver.ThreadingMixIn, socketserver.UnixStreamServer):
    daemon_threads = True
    block_on_close = True


class _DownloadHandler(socketserver.StreamRequestHandler):
    server: HwpxDownloadServer

    def handle(self) -> None:
        if not self.server.peer_is_allowed(self.request):
            return
        raw = self.rfile.readline(MAX_MERGE_REQUEST_BYTES + 1)
        if not raw.endswith(b"\n") or len(raw) > MAX_MERGE_REQUEST_BYTES:
            self.server.write_error(self.wfile, "HWPX_DOWNLOAD_REQUEST_INVALID")
            return
        try:
            value: Any = json.loads(raw)
            if not isinstance(value, dict):
                raise ValueError
            if value.get("schema_version") == MERGE_PROTOCOL:
                self._merge(value)
                return
            if len(raw) > MAX_HEADER_BYTES:
                raise ValueError
            request: (
                HwpxManagerDownloadRequest
                | CuratedManagerDownloadRequest
                | VariationHwpxDownloadRequest
            )
            if value.get("schema_version") == "3.0":
                request = VariationHwpxDownloadRequest.model_validate(value)
            elif value.get("schema_version") == "2.0":
                validate_contract("manager-download-v2", value, definition="request")
                request = CuratedManagerDownloadRequest.model_validate(value)
            else:
                validate_contract("manager-download", value, definition="request")
                request = HwpxManagerDownloadRequest.model_validate(value)
        except (UnicodeError, ValueError, json.JSONDecodeError, JsonSchemaValidationError):
            self.server.write_error(self.wfile, "HWPX_DOWNLOAD_REQUEST_INVALID")
            return
        try:
            if isinstance(request, VariationHwpxDownloadRequest):
                download = self.server.service.secure_variation_download(request)
            elif isinstance(request, CuratedManagerDownloadRequest):
                download = self.server.service.secure_curated_download(request.build_id)
            else:
                download = self.server.service.secure_download(request.build_id)
        except HwpxManagerError as exc:
            self.server.write_error(
                self.wfile,
                exc.code.value,
                response_type=CuratedManagerDownloadResponse
                if isinstance(
                    request, (CuratedManagerDownloadRequest, VariationHwpxDownloadRequest)
                )
                else HwpxManagerDownloadResponse,
            )
            return
        response_type = (
            CuratedManagerDownloadResponse
            if isinstance(request, (CuratedManagerDownloadRequest, VariationHwpxDownloadRequest))
            else HwpxManagerDownloadResponse
        )
        header = response_type(
            status="OK",
            filename=download.filename,
            content_length=download.content_length,
            sha256=download.sha256,
        )
        self.server.write_header(self.wfile, header)
        chunks = download.iter_chunks()
        try:
            for chunk in chunks:
                self.wfile.write(chunk)
        finally:
            chunks.close()

    def _merge(self, payload: dict[str, Any]) -> None:
        try:
            order = VariationHwpxMergeOrder.model_validate(payload)
            receipt = VariationHwpxMergeReceipt(
                status="ACCEPTED", job_id=self.server.service.request_variation_merge(order)
            )
        except HwpxManagerError as exc:
            receipt = VariationHwpxMergeReceipt(status="ERROR", error_code=exc.code.value)
        except ValueError:
            receipt = VariationHwpxMergeReceipt(status="ERROR", error_code="HWPX_RESULT_INVALID")
        self.server.write_bounded_header(
            self.wfile, receipt.model_dump(mode="json", exclude_none=True)
        )


class HwpxDownloadServer(_ThreadingUnixServer):
    """Closed-protocol server; only the fixed Application API UID may connect."""

    def __init__(
        self,
        service: SecureDownloadResolver,
        *,
        socket_path: Path = MANAGER_SOCKET,
        allowed_uid: int | None = None,
        expected_gid: int | None = None,
    ) -> None:
        self.service = service
        self.socket_path = socket_path
        self.allowed_uid = pwd.getpwnam("eom-api").pw_uid if allowed_uid is None else allowed_uid
        self.expected_gid = grp.getgrnam("eom-api").gr_gid if expected_gid is None else expected_gid
        self._validate_runtime_directory()
        if socket_path.exists() or socket_path.is_symlink():
            raise RuntimeError("HWPX manager socket path is not fresh")
        super().__init__(str(socket_path), _DownloadHandler)
        socket_path.chmod(SOCKET_MODE)
        metadata = socket_path.lstat()
        if (
            not stat.S_ISSOCK(metadata.st_mode)
            or metadata.st_uid != os.geteuid()
            or metadata.st_gid != self.expected_gid
            or stat.S_IMODE(metadata.st_mode) != SOCKET_MODE
        ):
            self.server_close()
            raise RuntimeError("HWPX manager socket metadata mismatch")

    def _validate_runtime_directory(self) -> None:
        parent = self.socket_path.parent
        metadata = parent.lstat()
        if (
            not stat.S_ISDIR(metadata.st_mode)
            or parent.is_symlink()
            or metadata.st_uid != os.geteuid()
            or metadata.st_gid != self.expected_gid
            or stat.S_IMODE(metadata.st_mode) != RUNTIME_DIRECTORY_MODE
        ):
            raise RuntimeError("HWPX manager runtime directory contract mismatch")

    def peer_is_allowed(self, connection: socket.socket) -> bool:
        try:
            raw = connection.getsockopt(
                socket.SOL_SOCKET, socket.SO_PEERCRED, struct.calcsize("3i")
            )
            if not isinstance(raw, bytes):
                return False
            _pid, uid, _gid = cast(tuple[int, int, int], struct.unpack("3i", raw))
        except (OSError, struct.error):
            return False
        return uid == self.allowed_uid

    def handle_error(self, _request: object, _client_address: object) -> None:
        # A disconnected local client must not emit paths, payloads, or a traceback to the journal.
        return

    @staticmethod
    def write_header(stream: Any, value: HwpxManagerDownloadResponse) -> None:
        payload = value.model_dump(mode="json", exclude_none=True)
        validate_contract(
            "manager-download-v2"
            if isinstance(value, CuratedManagerDownloadResponse)
            else "manager-download",
            payload,
            definition="response",
        )
        HwpxDownloadServer.write_bounded_header(stream, payload)

    @staticmethod
    def write_bounded_header(stream: Any, payload: dict[str, Any]) -> None:
        encoded = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("ascii")
        if len(encoded) + 1 > MAX_HEADER_BYTES:
            raise RuntimeError("HWPX manager response header exceeded its fixed bound")
        stream.write(encoded + b"\n")

    @classmethod
    def write_error(
        cls,
        stream: Any,
        error_code: str,
        *,
        response_type: type[HwpxManagerDownloadResponse] = HwpxManagerDownloadResponse,
    ) -> None:
        cls.write_header(
            stream,
            response_type(status="ERROR", error_code=error_code),
        )

    def server_close(self) -> None:
        super().server_close()
        try:
            metadata = self.socket_path.lstat()
        except OSError:
            return
        if (
            stat.S_ISSOCK(metadata.st_mode)
            and metadata.st_uid == os.geteuid()
            and metadata.st_gid == self.expected_gid
        ):
            self.socket_path.unlink()
