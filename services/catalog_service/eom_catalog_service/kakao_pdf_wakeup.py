"""Durable dispatch pointers in Catalog's private local PDF staging, not Export state."""

import json
import logging
import os
import re
from contextlib import suppress
from datetime import UTC, datetime
from importlib.resources import files
from pathlib import Path
from typing import Literal
from uuid import uuid4

from eom_kakao_archive_contracts import canonical_bytes
from eom_operator_identity import ActorContext, ActorSource, ActorType
from eom_operator_identity.contracts import (
    ApiSessionId,
    FrozenModel,
    OperatorId,
    RequestId,
    UtcDatetime,
)
from eom_orchestrator.kakao_pdf_files import (
    create_directory,
    local_directory,
    read_local,
    require_owner_directory,
    write_local,
)
from jsonschema import Draft202012Validator
from pydantic import Field

from .kakao_archive_authorization import KakaoArchiveError

_LOG = logging.getLogger(__name__)
_FILENAME = re.compile(r"kakaoexport_[a-f0-9]{32}\.json")
_TEMPORARY = re.compile(r"\.wakeup-[a-f0-9]{32}")
_SCHEMA = Draft202012Validator(
    json.loads(
        files("eom_kakao_archive_contracts")
        .joinpath("schemas", "local-pdf-wakeup-v1.schema.json")
        .read_bytes()
    )
)


class KakaoPdfWakeup(FrozenModel):
    schema_version: Literal["kakao-local-pdf-wakeup/1.0"] = "kakao-local-pdf-wakeup/1.0"
    export_id: str = Field(pattern=r"^kakaoexport_[a-f0-9]{32}$")
    source_binding_id: str = Field(pattern=r"^kakaobinding_[a-f0-9]{32}$")
    operator_id: OperatorId
    session_id: ApiSessionId = Field(repr=False)
    request_id: RequestId
    authenticated_at: UtcDatetime
    accepted_at: UtcDatetime

    @classmethod
    def accepted(cls, actor: ActorContext, binding: str, export_id: str) -> "KakaoPdfWakeup":
        if (
            actor.actor_type is not ActorType.OPERATOR
            or actor.source is not ActorSource.APPLICATION_API
            or actor.operator_id is None
            or actor.session_id is None
        ):
            raise KakaoArchiveError("KAKAO_ARCHIVE_PERMISSION_DENIED")
        return cls(
            export_id=export_id,
            source_binding_id=binding,
            operator_id=actor.operator_id,
            session_id=actor.session_id,
            request_id=actor.request_id,
            authenticated_at=actor.authentication_time,
            accepted_at=datetime.now(UTC),
        )

    def originating_context(self) -> ActorContext:
        # Restore only the exact previously admitted identity references. The Export
        # boundary still validates the original session and CURRENT permissions.
        return ActorContext(
            actor_type=ActorType.OPERATOR,
            source=ActorSource.APPLICATION_API,
            operator_id=self.operator_id,
            session_id=self.session_id,
            request_id=self.request_id,
            authentication_time=self.authenticated_at,
            permissions=frozenset(),
        )

    def encode(self) -> bytes:
        body = self.model_dump(mode="json")
        if not _SCHEMA.is_valid(body):
            raise ValueError("KAKAO_PDF_WAKEUP_INVALID")
        return canonical_bytes(body) + b"\n"

    @classmethod
    def decode(cls, raw: bytes) -> "KakaoPdfWakeup":
        result = cls.model_validate_json(raw)
        if result.encode() != raw:
            raise ValueError("KAKAO_PDF_WAKEUP_INVALID")
        return result


class KakaoPdfWakeupStore:
    """Catalog-only filesystem adapter; receipt state and claim remain in Export DB."""

    def __init__(self, input_root: Path) -> None:
        self._uid, self._gid = os.geteuid(), os.getegid()
        require_owner_directory(input_root, self._uid, self._gid)
        self._root = input_root / ".export-wakeups"
        with suppress(FileExistsError):
            create_directory(input_root, self._root.name, gid=self._gid, mode=0o700)
        require_owner_directory(self._root, self._uid, self._gid)

    def load(self) -> tuple[KakaoPdfWakeup, ...]:
        values = []
        with local_directory(self._root) as directory:
            for name in os.listdir(directory):
                if _TEMPORARY.fullmatch(name):
                    # A prior process never published this temporary entry.
                    os.unlink(name, dir_fd=directory)
                elif _FILENAME.fullmatch(name):
                    try:
                        value = KakaoPdfWakeup.decode(
                            read_local(self._root, name, limit=2048, uid=self._uid, gid=self._gid)
                        )
                        if name != value.export_id + ".json":
                            raise ValueError("KAKAO_PDF_WAKEUP_INVALID")
                    except (OSError, ValueError):
                        _LOG.warning("KAKAO_PDF_WAKEUP_INVALID")
                    else:
                        values.append(value)
            os.fsync(directory)
        return tuple(sorted(values, key=lambda value: (value.accepted_at, value.export_id)))

    def save(self, value: KakaoPdfWakeup) -> None:
        temporary = ".wakeup-" + uuid4().hex
        with local_directory(self._root) as directory:
            try:
                write_local(self._root, temporary, value.encode(), gid=self._gid)
                os.replace(
                    temporary, value.export_id + ".json", src_dir_fd=directory, dst_dir_fd=directory
                )
                os.fsync(directory)
            finally:
                with suppress(FileNotFoundError):
                    os.unlink(temporary, dir_fd=directory)

    def remove(self, value: KakaoPdfWakeup) -> None:
        with local_directory(self._root) as directory:
            with suppress(FileNotFoundError):
                os.unlink(value.export_id + ".json", dir_fd=directory)
            os.fsync(directory)
