"""One armed photo, at most two proven native downloads, no canonical intake."""

import json
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from functools import lru_cache
from importlib.resources import files
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Literal

from eom_kakao_archive_contracts.render import canonical_bytes, sha256
from eom_kakao_archive_contracts.supervised_room import SupervisedRoomResult
from jsonschema import Draft202012Validator, ValidationError

from .manual_capture_files import DownloadedFile, create_capture_directory
from .photo_control_probe import PhotoProbeArm, read_photo_probe_arm
from .profile import BrowserRuntimeError
from .room_read_actions import PhotoQueryVariant, RoomReadAction, RoomReadActionRefused
from .room_read_transfer import RoomTransferPage, receive_room_transfer

QUERY_ARM_PATH = Path("/etc/eom/kakao-photo-query-trial.json")
_SCHEMA_SHA = "sha256:36e4d134c9c34e48c7256e50daf7861686b00def5624a46244d622a626ba8480"
type _Status = Literal[
    "NOT_ATTEMPTED",
    "STARTED_UNCONFIRMED",
    "GUARD_REFUSED",
    "REQUEST_NOT_PROVEN",
    "NOT_IMAGE",
    "VERIFIED",
]


def read_query_trial_arm() -> PhotoProbeArm | None:
    return read_photo_probe_arm(QUERY_ARM_PATH)


@lru_cache(maxsize=1)
def query_comparison_validator() -> Draft202012Validator:
    raw = (
        files(__package__).joinpath("schemas", "photo-query-comparison-v1.schema.json").read_bytes()
    )
    if sha256(raw) != _SCHEMA_SHA:
        raise ValueError("KAKAO_QUERY_TRIAL_SCHEMA_MISMATCH")
    document = json.loads(raw)
    Draft202012Validator.check_schema(document)
    return Draft202012Validator(document)


def _image_signature(path: Path) -> bool:
    with path.open("rb") as stream:
        header = stream.read(16)
    return (
        header.startswith((b"\xff\xd8\xff", b"GIF87a", b"GIF89a"))
        or (header.startswith(b"\x89PNG\r\n\x1a\n") and header[12:16] == b"IHDR")
        or (header[:4] == b"RIFF" and header[8:12] == b"WEBP")
    )


@dataclass(frozen=True, slots=True)
class _Proof:
    file: DownloadedFile
    original_url_hash: str = field(repr=False)


@dataclass(slots=True)
class PhotoQueryComparison:
    status: dict[PhotoQueryVariant, _Status] = field(default_factory=dict)
    proofs: dict[PhotoQueryVariant, _Proof] = field(default_factory=dict, repr=False)

    async def run(
        self,
        page: RoomTransferPage,
        *,
        channel: str,
        room: str,
        page_path: str,
        image_path: str,
        run_dir: Path,
        incoming: Path,
        prepare: Callable[[PhotoQueryVariant], Awaitable[None]],
        check: Callable[[], None],
    ) -> None:
        with TemporaryDirectory(prefix=".photo-query-trial-", dir=run_dir) as temp:
            for variant in (PhotoQueryVariant.STRIPPED, PhotoQueryVariant.ORIGINAL):
                check()
                self.status[variant] = "STARTED_UNCONFIRMED"
                directory = Path(temp) / variant.value.lower()
                create_capture_directory(directory)
                destination = directory / "candidate.bin"
                try:
                    await prepare(variant)
                    check()
                    received = await receive_room_transfer(
                        page,
                        RoomReadAction.DOWNLOAD_IMAGE,
                        channel_key=channel,
                        room_key=room,
                        incoming=incoming,
                        destination=destination,
                        image_path=image_path,
                        expected_path=page_path,
                        query_trial=variant,
                    )
                except RoomReadActionRefused:
                    self.status[variant] = "GUARD_REFUSED"
                    return
                except BrowserRuntimeError as error:
                    if error.code != "KAKAO_ROOM_QUERY_REQUEST_UNPROVEN":
                        raise  # Keep the existing uncertain-transfer/handback boundary.
                    self.status[variant] = "REQUEST_NOT_PROVEN"
                    return
                if not received.trial_original_url_hash or not received.photo_target_verified:
                    self.status[variant] = "REQUEST_NOT_PROVEN"
                    return
                if not _image_signature(destination):
                    self.status[variant] = "NOT_IMAGE"
                    return
                self.proofs[variant] = _Proof(received.payload, received.trial_original_url_hash)
                self.status[variant] = "VERIFIED"
                check()

    def encoded(self, result: SupervisedRoomResult) -> bytes:
        def public_variant(variant: PhotoQueryVariant) -> dict[str, object]:
            value: dict[str, object] = {"status": self.status.get(variant, "NOT_ATTEMPTED")}
            if variant in self.proofs:
                file = self.proofs[variant].file
                value.update(size_bytes=file.size_bytes, content_sha256=file.sha256)
            return value

        stripped = self.proofs.get(PhotoQueryVariant.STRIPPED)
        original = self.proofs.get(PhotoQueryVariant.ORIGINAL)
        body = {
            "schema_version": "kakao-photo-query-comparison/1.0",
            "operation_id": result.operation_id,
            "command_sha256": result.command_sha256,
            "stripped": public_variant(PhotoQueryVariant.STRIPPED),
            "original": public_variant(PhotoQueryVariant.ORIGINAL),
            "decision": (
                "STRIP_VERIFIED_IDENTICAL"
                if stripped is not None and stripped == original and result.control_restored
                else "PRESERVE_ORIGINAL"
            ),
            "control_restored": result.control_restored,
        }
        try:
            query_comparison_validator().validate(body)
        except ValidationError:
            raise ValueError("KAKAO_QUERY_TRIAL_REPORT_INVALID") from None
        return canonical_bytes(body)
