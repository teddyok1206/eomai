"""Local download handoff; no execution or source admission authority."""

import json
import re
from functools import lru_cache
from importlib.resources import files
from typing import Literal, Self

from jsonschema import Draft202012Validator, FormatChecker, ValidationError
from pydantic import Field, model_validator
from pydantic import ValidationError as PydanticValidationError
from referencing import Registry, Resource

from .capture import CsvMember
from .kakao_remote import UtcDatetime
from .manual_observation import MAX_OBSERVATION_BYTES, ManualDocument
from .render import FrozenModel, Sha256, canonical_bytes, sha256

OPEN_ROOM_RECEIPT_NAME = "open-room.json"
MAX_OPEN_ROOM_RECEIPT_BYTES = 7 * MAX_OBSERVATION_BYTES + 4096
_SCHEMAS = (
    (
        "open-room-download-v1.schema.json",
        "732d08e28170cab5ea9db16fed28b2c667d58631b0fa87857a224967e95da0ec",
    ),
    (
        "worker-collection-v1.schema.json",
        "9c9cd7cc4438a194acd157775261b4ac846e0b7ab12ee2aa05e79560777746ce",
    ),
    (
        "manual-page-observation-v1.schema.json",
        "d5a0016a7208ea6c7a6c23a0a6cb0cb266c15ace7ceed608dcf4715e52ae559f",
    ),
)
_V2_SCHEMA = (
    "open-room-download-v2.schema.json",
    "b0f1fb79328515eb55b1c1a1c77cab72dfa7f429ceb8b025984f92de292ec09e",
)
_SEGMENT = r"[A-Za-z0-9_-]{1,128}"
_CHANNEL_PATH = re.compile(rf"/space/{_SEGMENT}/channel/({_SEGMENT})/chats(?:/|$)")
_PHOTO_PATH = re.compile(
    rf"/api/profiles/({_SEGMENT})/chats/({_SEGMENT})/{_SEGMENT}/{_SEGMENT}/image"
)


class InvalidOpenRoomDownloadReceipt(ValueError):
    """The supplied bytes fail the receipt contract, not installed schema integrity."""


@lru_cache(maxsize=1)
def _validator() -> Draft202012Validator:
    return _load_validator(_SCHEMAS)


@lru_cache(maxsize=1)
def _validator_v2() -> Draft202012Validator:
    return _load_validator((_V2_SCHEMA, *_SCHEMAS))


def _load_validator(schemas_to_load: tuple[tuple[str, str], ...]) -> Draft202012Validator:
    schemas = files("eom_kakao_archive_contracts").joinpath("schemas")
    resources = []
    for name, digest in schemas_to_load:
        raw = schemas.joinpath(name).read_bytes()
        if sha256(raw) != f"sha256:{digest}":
            raise ValueError("KAKAO_OPEN_ROOM_SCHEMA_MISMATCH")
        resource = Resource.from_contents(json.loads(raw))
        Draft202012Validator.check_schema(resource.contents)
        resources.append(resource)
    return Draft202012Validator(
        resources[0].contents,
        registry=Registry().with_resources(
            (resource.contents["$id"], resource) for resource in resources
        ),
        format_checker=FormatChecker(),
    )


class _PhotoMember(FrozenModel):
    relative_path: str
    sha256: Sha256
    size_bytes: int = Field(strict=True, ge=1, le=32 * 1024 * 1024)


class SameRoomPhotoReceipt(_PhotoMember):
    """Room evidence only; this handoff does not identify a message or selected photo."""

    document: ManualDocument = Field(repr=False)


class RoomPhotoReceipt(_PhotoMember):
    target: str = Field(repr=False)
    document: ManualDocument | None = Field(repr=False)


class _OpenRoomFields(FrozenModel):
    command_sha256: Sha256
    started_at: UtcDatetime
    ended_at: UtcDatetime
    raw_csv: CsvMember
    csv_document: ManualDocument | None = Field(repr=False)
    photos: tuple[RoomPhotoReceipt, ...] = Field(max_length=6, repr=False)
    unresolved_visible_bubbles: int = Field(strict=True, ge=0, le=2048)

    def _validate_members(
        self,
        schema: Draft202012Validator,
        same_room_photos: tuple[SameRoomPhotoReceipt, ...] = (),
    ) -> None:
        photos: tuple[OpenRoomPhotoMember, ...] = (*self.photos, *same_room_photos)
        if (
            self.started_at > self.ended_at
            or len(photos) > 6
            or len(same_room_photos) > self.unresolved_visible_bubbles
            or len({photo.relative_path for photo in photos}) != len(photos)
        ):
            raise ValueError("KAKAO_OPEN_ROOM_RECEIPT_INVALID")
        for document in (self.csv_document, *(photo.document for photo in photos)):
            if (
                document is not None
                and len(canonical_bytes(document.model_dump(mode="json"))) > MAX_OBSERVATION_BYTES
            ):
                raise ValueError("KAKAO_OPEN_ROOM_RECEIPT_TOO_LARGE")
        try:
            schema.validate(self.model_dump(mode="json"))
        except ValidationError:
            raise ValueError("KAKAO_OPEN_ROOM_RECEIPT_INVALID") from None

    def encoded(self) -> bytes:
        return canonical_bytes(self.model_dump(mode="json"))


class OpenRoomDownloadReceipt(_OpenRoomFields):
    schema_version: Literal["kakao-open-room-download/1.0"] = "kakao-open-room-download/1.0"

    @model_validator(mode="after")
    def validate_receipt(self) -> Self:
        self._validate_members(_validator())
        return self

    @classmethod
    def decode(cls, raw: bytes) -> Self:
        if not 0 < len(raw) <= MAX_OPEN_ROOM_RECEIPT_BYTES:
            raise InvalidOpenRoomDownloadReceipt("KAKAO_OPEN_ROOM_RECEIPT_TOO_LARGE")
        _validator()  # Installed schema errors are not attributable to this attempt's bytes.
        try:
            receipt = cls.model_validate_json(raw)
        except PydanticValidationError:
            raise InvalidOpenRoomDownloadReceipt("KAKAO_OPEN_ROOM_RECEIPT_INVALID") from None
        if receipt.encoded() != raw:
            raise InvalidOpenRoomDownloadReceipt("KAKAO_OPEN_ROOM_RECEIPT_INVALID")
        return receipt


class OpenRoomDownloadReceiptV2(_OpenRoomFields):
    schema_version: Literal["kakao-open-room-download/2.0"] = "kakao-open-room-download/2.0"
    same_room_photos: tuple[SameRoomPhotoReceipt, ...] = Field(max_length=1, repr=False)

    @model_validator(mode="after")
    def validate_receipt(self) -> Self:
        self._validate_members(_validator_v2(), self.same_room_photos)
        return self


type OpenRoomReceipt = OpenRoomDownloadReceipt | OpenRoomDownloadReceiptV2
type OpenRoomPhotoMember = RoomPhotoReceipt | SameRoomPhotoReceipt


def decode_open_room_download(raw: bytes) -> OpenRoomReceipt:
    if not 0 < len(raw) <= MAX_OPEN_ROOM_RECEIPT_BYTES:
        raise InvalidOpenRoomDownloadReceipt("KAKAO_OPEN_ROOM_RECEIPT_TOO_LARGE")
    _validator()  # Common installed schema failure is not an invalid staged file.
    try:
        value = json.loads(raw)
    except (ValueError, RecursionError):
        raise InvalidOpenRoomDownloadReceipt("KAKAO_OPEN_ROOM_RECEIPT_INVALID") from None
    if not isinstance(value, dict):
        raise InvalidOpenRoomDownloadReceipt("KAKAO_OPEN_ROOM_RECEIPT_INVALID")
    schema_version = value.get("schema_version")
    contract: type[OpenRoomReceipt]
    if schema_version == "kakao-open-room-download/1.0":
        contract = OpenRoomDownloadReceipt
    elif schema_version == "kakao-open-room-download/2.0":
        _validator_v2()
        contract = OpenRoomDownloadReceiptV2
    else:
        raise InvalidOpenRoomDownloadReceipt("KAKAO_OPEN_ROOM_RECEIPT_INVALID")
    try:
        receipt = contract.model_validate(value)
    except PydanticValidationError:
        raise InvalidOpenRoomDownloadReceipt("KAKAO_OPEN_ROOM_RECEIPT_INVALID") from None
    if receipt.encoded() != raw:
        raise InvalidOpenRoomDownloadReceipt("KAKAO_OPEN_ROOM_RECEIPT_INVALID")
    return receipt


def observes_only_room(
    document: ManualDocument, expected_room: tuple[str, str], *, photo_target: str | None = None
) -> bool:
    """Match a closed observation to one pinned provider room, never a message."""
    channel = _CHANNEL_PATH.match(document.path)
    if document.truncated or channel is None or channel[1] != expected_room[0]:
        return False
    popups = [node for node in document.nodes if "chat_popup" in node.classes]
    if len(popups) != 1:
        return False
    popup = popups[0]
    explicit = popup.identities.data_chat_id
    if explicit is not None and explicit != expected_room[1]:
        return False
    evidence = explicit is not None
    target_observed = photo_target is None
    descendants = {popup.index}
    for node in document.nodes[popup.index + 1 :]:
        if node.parent_index not in descendants:
            continue
        descendants.add(node.index)
        if node.tag == "a" and "btn_save" in node.classes and node.link_path is not None:
            photo = _PHOTO_PATH.fullmatch(node.link_path)
            if photo is None or photo.groups() != expected_room:
                return False
            evidence = True
            target_observed |= node.link_path == photo_target
    return evidence and target_observed
