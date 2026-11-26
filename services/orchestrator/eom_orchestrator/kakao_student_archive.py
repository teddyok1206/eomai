"""Private NAS materialization of an authorized student archive, never its authority."""

import os
import re
import stat
import unicodedata
from collections.abc import Callable, Iterator
from contextlib import AbstractContextManager, ExitStack, contextmanager, suppress
from fcntl import LOCK_EX, flock
from hashlib import sha256
from pathlib import Path
from typing import BinaryIO
from uuid import uuid4

from eom_catalog_contracts.kakao_student_archive import (
    CSV_MAX_BYTES,
    KakaoStudentArchiveManifest,
    KakaoStudentArchivePhoto,
    KakaoStudentArchiveRoomPin,
    StudentArchiveView,
)
from eom_identifiers import canonical_json_bytes, sha256_bytes
from eom_protocol.artifact_members import ArtifactMemberPointer

_CSV = "대화.csv"
_PHOTOS = "사진"
_MANIFEST = "manifest.json"
_PENDING = ".pending-manifest.json"
_PENDING_CSV = ".pending-conversation.csv"
_LOCK = ".archive.lock"
_MANIFEST_LIMIT = 16 * 1024 * 1024
_FLAGS = os.O_NOFOLLOW | os.O_CLOEXEC
_PREFIX = re.compile(r"kakaostudent_([0-9a-f]{32})")
_SUFFIX = {"image/png": "png", "image/jpeg": "jpg", "image/webp": "webp"}
type OpenArchivePhoto = Callable[[ArtifactMemberPointer, int], AbstractContextManager[BinaryIO]]


def student_archive_folder(student_id: str, initial_display_name: str) -> str:
    """Use the first directory-verified display revision, not a mutable current name."""
    key = _PREFIX.fullmatch(student_id)
    if key is None or not 1 <= len(initial_display_name) <= 128:
        raise ValueError("KAKAO_STUDENT_ARCHIVE_LABEL_INVALID")
    safe = "".join(
        char if char.isalnum() or char in "-_" else "_"
        for char in unicodedata.normalize("NFC", initial_display_name)
    )
    prefix = re.sub(r"_+", "_", safe).strip("_-")
    prefix = prefix.encode("utf-8")[:80].decode("utf-8", errors="ignore").rstrip("_-")
    return f"{prefix or '학생'}_{key[1]}"


def _encode(manifest: KakaoStudentArchiveManifest) -> bytes:
    raw = canonical_json_bytes(manifest.model_dump(mode="json"))
    if len(raw) > _MANIFEST_LIMIT:
        raise ValueError("KAKAO_STUDENT_ARCHIVE_MANIFEST_LIMIT")
    return raw


def _regular(fd: int, limit: int) -> int:
    metadata = os.fstat(fd)
    if (
        not stat.S_ISREG(metadata.st_mode)
        or metadata.st_nlink != 1
        or metadata.st_mode & 0o002
        or not 0 <= metadata.st_size <= limit
    ):
        raise ValueError("KAKAO_STUDENT_ARCHIVE_FILE_UNSAFE")
    return metadata.st_size


def _read(directory: int, name: str, limit: int) -> bytes:
    descriptor = os.open(name, os.O_RDONLY | os.O_NONBLOCK | _FLAGS, dir_fd=directory)
    with os.fdopen(descriptor, "rb") as stream:
        size = _regular(descriptor, limit)
        raw = stream.read(size + 1)
        if len(raw) != size:
            raise ValueError("KAKAO_STUDENT_ARCHIVE_FILE_CHANGED")
        return raw


def _matches(directory: int, name: str, size: int, digest: str) -> bool:
    try:
        descriptor = os.open(name, os.O_RDONLY | os.O_NONBLOCK | _FLAGS, dir_fd=directory)
    except FileNotFoundError:
        return False
    with os.fdopen(descriptor, "rb") as stream:
        if _regular(descriptor, size) != size:
            return False
        checksum = sha256()
        remaining = size
        while remaining and (chunk := stream.read(min(remaining, 1024 * 1024))):
            checksum.update(chunk)
            remaining -= len(chunk)
        return not remaining and not stream.read(1) and "sha256:" + checksum.hexdigest() == digest


def _manifest(directory: int, name: str) -> KakaoStudentArchiveManifest | None:
    try:
        raw = _read(directory, name, _MANIFEST_LIMIT)
    except FileNotFoundError:
        return None
    value = KakaoStudentArchiveManifest.model_validate_json(raw)
    if _encode(value) != raw:
        raise ValueError("KAKAO_STUDENT_ARCHIVE_MANIFEST_NONCANONICAL")
    return value


def _read_csv(directory: int, manifest: KakaoStudentArchiveManifest) -> bytes:
    raw = _read(directory, _CSV, CSV_MAX_BYTES)
    if len(raw) != manifest.csv.byte_count or sha256_bytes(raw) != manifest.csv.sha256:
        raise ValueError("KAKAO_STUDENT_ARCHIVE_CSV_HASH_MISMATCH")
    return raw


@contextmanager
def _directory(parent: int, name: str, *, create: bool) -> Iterator[int]:
    if create:
        with suppress(FileExistsError):
            os.mkdir(name, 0o750, dir_fd=parent)
            os.fsync(parent)
    descriptor = os.open(name, os.O_DIRECTORY | os.O_RDONLY | _FLAGS, dir_fd=parent)
    try:
        if os.fstat(descriptor).st_mode & 0o002:
            raise ValueError("KAKAO_STUDENT_ARCHIVE_DIRECTORY_UNSAFE")
        yield descriptor
    finally:
        os.close(descriptor)


@contextmanager
def _staged_file(directory: int, write: Callable[[BinaryIO], None]) -> Iterator[str]:
    staged = ".stage-" + uuid4().hex
    descriptor = os.open(
        staged, os.O_WRONLY | os.O_CREAT | os.O_EXCL | _FLAGS, 0o640, dir_fd=directory
    )
    try:
        with os.fdopen(descriptor, "wb") as stream:
            write(stream)
            stream.flush()
            os.fsync(stream.fileno())
        yield staged
    finally:
        with suppress(FileNotFoundError):
            os.unlink(staged, dir_fd=directory)


def _atomic_file(directory: int, name: str, write: Callable[[BinaryIO], None]) -> None:
    with _staged_file(directory, write) as staged:
        os.replace(staged, name, src_dir_fd=directory, dst_dir_fd=directory)
        os.fsync(directory)


def _write_bytes(directory: int, name: str, payload: bytes) -> None:
    def write(stream: BinaryIO) -> None:
        stream.write(payload)

    _atomic_file(directory, name, write)


def _photo_name(photo: KakaoStudentArchivePhoto) -> str:
    return photo.original.sha256.removeprefix("sha256:") + "." + _SUFFIX[photo.original.media_type]


@contextmanager
def _stage_photo(
    directory: int, photo: KakaoStudentArchivePhoto, reader: OpenArchivePhoto
) -> Iterator[tuple[str, str] | None]:
    name, size, digest = _photo_name(photo), photo.byte_count, photo.original.sha256
    if _matches(directory, name, size, digest):
        # Exact bytes may have been promoted by an interrupted attempt.
        yield None
        return
    try:
        os.stat(name, dir_fd=directory, follow_symlinks=False)
    except FileNotFoundError:
        pass
    else:
        raise ValueError("KAKAO_STUDENT_ARCHIVE_PHOTO_HASH_MISMATCH")

    def write(destination: BinaryIO) -> None:
        remaining = size
        checksum = sha256()
        with reader(photo.original, size) as source:
            while remaining and (chunk := source.read(min(remaining, 1024 * 1024))):
                destination.write(chunk)
                remaining -= len(chunk)
                checksum.update(chunk)
            if remaining or source.read(1) or "sha256:" + checksum.hexdigest() != digest:
                raise ValueError("KAKAO_STUDENT_ARCHIVE_PHOTO_HASH_MISMATCH")

    with _staged_file(directory, write) as staged:
        yield staged, name


def _successor(
    current: KakaoStudentArchiveManifest | None, proposed: KakaoStudentArchiveManifest
) -> dict[str, KakaoStudentArchivePhoto]:
    if current is None:
        if proposed.generation != 1:
            raise ValueError("KAKAO_STUDENT_ARCHIVE_PRECONDITION_FAILED")
        return {}
    if (
        current.student_id != proposed.student_id
        or current.label_revision_id != proposed.label_revision_id
        or proposed.generation != current.generation + 1
        or proposed.updated_at_utc < current.updated_at_utc
    ):
        raise ValueError("KAKAO_STUDENT_ARCHIVE_PRECONDITION_FAILED")
    new_rooms = {pin.room_id: pin for pin in proposed.rooms}
    for old in current.rooms:
        new = new_rooms.get(old.room_id)
        if new is None or new.source_binding_id != old.source_binding_id:
            raise ValueError("KAKAO_STUDENT_ARCHIVE_SCOPE_CHANGED")
        if new != old and (
            new.source_resource_version <= old.source_resource_version
            or new.source_revision_id == old.source_revision_id
        ):
            raise ValueError("KAKAO_STUDENT_ARCHIVE_PRECONDITION_FAILED")
    old_photos = {photo.original.sha256: photo for photo in current.photos}
    new_photos = {photo.original.sha256: photo for photo in proposed.photos}
    if any(new_photos.get(key) != photo for key, photo in old_photos.items()):
        raise ValueError("KAKAO_STUDENT_ARCHIVE_PHOTO_HISTORY_CHANGED")
    return old_photos


def _commit_pending(
    directory: int, manifest: KakaoStudentArchiveManifest, authorize: Callable[[], None]
) -> None:
    size, digest = manifest.csv.byte_count, manifest.csv.sha256
    if _matches(directory, _PENDING_CSV, size, digest):
        authorize()
        os.replace(_PENDING_CSV, _CSV, src_dir_fd=directory, dst_dir_fd=directory)
        os.fsync(directory)
    elif _matches(directory, _CSV, size, digest):
        authorize()
    else:
        raise ValueError("KAKAO_STUDENT_ARCHIVE_PENDING_CSV_INVALID")
    os.replace(_PENDING, _MANIFEST, src_dir_fd=directory, dst_dir_fd=directory)
    os.fsync(directory)


class KakaoStudentArchivePublisher:
    """A bounded derived view. Only a source owner supplies the authorization and photo reader."""

    def __init__(self, root: Path, open_original: OpenArchivePhoto) -> None:
        self._root = root
        self._open_original = open_original

    @contextmanager
    def _folder(self, name: str, *, create: bool) -> Iterator[int]:
        if not self._root.is_absolute() or not self._root.is_dir():
            raise ValueError("KAKAO_STUDENT_ARCHIVE_ROOT_UNAVAILABLE")
        if self._root.resolve(strict=True) != self._root:
            raise ValueError("KAKAO_STUDENT_ARCHIVE_ROOT_UNSAFE")
        root = os.open(self._root, os.O_RDONLY | os.O_DIRECTORY | _FLAGS)
        try:
            if os.fstat(root).st_mode & 0o002:
                raise ValueError("KAKAO_STUDENT_ARCHIVE_ROOT_UNSAFE")
            with _directory(root, name, create=create) as directory:
                flags = os.O_RDWR | _FLAGS | os.O_NONBLOCK
                lock = os.open(
                    _LOCK, flags | (os.O_CREAT if create else 0), 0o640, dir_fd=directory
                )
                try:
                    _regular(lock, 0)
                    flock(lock, LOCK_EX)
                    yield directory
                finally:
                    os.close(lock)
        finally:
            os.close(root)

    def read_current(
        self, student_id: str, initial_display_name: str, *, authorize: Callable[[], None]
    ) -> StudentArchiveView | None:
        authorize()
        name = student_archive_folder(student_id, initial_display_name)
        try:
            with self._folder(name, create=False) as directory:
                if _manifest(directory, _PENDING) is not None:
                    raise ValueError("KAKAO_STUDENT_ARCHIVE_RECOVERY_REQUIRED")
                current = _manifest(directory, _MANIFEST)
                if current is None:
                    return None
                if current.student_id != student_id:
                    raise ValueError("KAKAO_STUDENT_ARCHIVE_SCOPE_CHANGED")
                raw = _read_csv(directory, current)
                authorize()
                return StudentArchiveView(current, raw)
        except FileNotFoundError:
            # Absence of a folder is normal; a missing member of an existing view isn't.
            folder = self._root / name
            if folder.exists() or folder.is_symlink():
                raise ValueError("KAKAO_STUDENT_ARCHIVE_FILE_MISSING") from None
            return None

    def publish(
        self,
        view: StudentArchiveView,
        initial_display_name: str,
        *,
        authorize: Callable[[], None],
    ) -> None:
        """File-boundary side effects: append new images and atomically replace the derived CSV.

        The generic Artifact photo is never rewritten or opened through a user-facing copy.
        Recovery must replay the same pinned generation, not build a new one from stale state.
        """
        proposed = KakaoStudentArchiveManifest.model_validate(view.manifest.model_dump(mode="json"))
        if (
            len(view.csv) != proposed.csv.byte_count
            or sha256_bytes(view.csv) != proposed.csv.sha256
        ):
            raise ValueError("KAKAO_STUDENT_ARCHIVE_CSV_HASH_MISMATCH")
        raw = _encode(proposed)
        name = student_archive_folder(proposed.student_id, initial_display_name)
        authorize()
        with self._folder(name, create=True) as directory:
            pending = _manifest(directory, _PENDING)
            if pending is not None and pending != proposed:
                raise ValueError("KAKAO_STUDENT_ARCHIVE_RECOVERY_REQUIRED")
            current = _manifest(directory, _MANIFEST)
            if current == proposed:
                # The manifest is the final commit marker. A crashed process may have left pending.
                _read_csv(directory, proposed)
                authorize()
                if pending is not None:
                    os.unlink(_PENDING, dir_fd=directory)
                    os.fsync(directory)
                return
            previous_photos = _successor(current, proposed)
            if pending is not None:
                _commit_pending(directory, pending, authorize)
                return
            if current is not None:
                _read_csv(directory, current)
            with _directory(directory, _PHOTOS, create=True) as photos, ExitStack() as staged:
                promotions: list[tuple[str, str]] = []
                for photo in proposed.photos:
                    if photo.original.sha256 not in previous_photos:
                        prepared = staged.enter_context(
                            _stage_photo(photos, photo, self._open_original)
                        )
                        if prepared is not None:
                            promotions.append(prepared)
                # Never publish the final photo names on the basis of a permission
                # check from before opening and verifying the originals.
                authorize()
                for temporary, name in promotions:
                    os.replace(temporary, name, src_dir_fd=photos, dst_dir_fd=photos)
                if promotions:
                    os.fsync(photos)
            authorize()
            _write_bytes(directory, _PENDING_CSV, view.csv)
            _write_bytes(directory, _PENDING, raw)
            _commit_pending(directory, proposed, authorize)

    def recover_pending(
        self,
        student_id: str,
        initial_display_name: str,
        *,
        label_revision_id: str,
        room: KakaoStudentArchiveRoomPin,
        authorize: Callable[[], None],
    ) -> bool:
        """Finish an exact previously prepared generation, with no re-download or re-plan."""
        authorize()
        name = student_archive_folder(student_id, initial_display_name)
        try:
            with self._folder(name, create=False) as directory:
                pending = _manifest(directory, _PENDING)
                if pending is None:
                    return False
                current = _manifest(directory, _MANIFEST)
                _successor(current, pending)
                expected = {pin.room_id: pin for pin in (() if current is None else current.rooms)}
                updated = next((pin for pin in pending.rooms if pin.room_id == room.room_id), None)
                if (
                    (pending.student_id, pending.label_revision_id)
                    != (student_id, label_revision_id)
                    or updated is None
                    or updated != room.model_copy(update={"coverage": updated.coverage})
                    or expected.get(room.room_id) == updated
                ):
                    raise ValueError("KAKAO_STUDENT_ARCHIVE_RECOVERY_SCOPE_MISMATCH")
                expected[room.room_id] = updated
                if tuple(expected[key] for key in sorted(expected)) != pending.rooms:
                    raise ValueError("KAKAO_STUDENT_ARCHIVE_RECOVERY_SCOPE_MISMATCH")
                _commit_pending(directory, pending, authorize)
                return True
        except FileNotFoundError:
            folder = self._root / name
            if folder.exists() or folder.is_symlink():
                raise ValueError("KAKAO_STUDENT_ARCHIVE_FILE_MISSING") from None
            return False
