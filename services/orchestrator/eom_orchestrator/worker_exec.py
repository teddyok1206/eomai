#!/usr/bin/python3 -I
"""Root-installed fixed Codex worker executable for systemd template units.

This module intentionally imports only the Python standard library. Deployment copies the exact
source to ``/usr/local/libexec/eom-worker-exec`` as a root-owned executable, so worker execution
does not trust an ``eom``-writable virtual environment or repository checkout.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import pwd
import re
import stat
import subprocess
import sys
from pathlib import Path
from typing import BinaryIO

MAX_INPUT_BYTES = 4 * 1024 * 1024
MAX_RESULT_BYTES = 1024 * 1024
MAX_IMAGE_INPUTS_V1 = 32
MAX_IMAGE_INPUTS_V2 = 64
MAX_IMAGE_INPUTS_V3 = 128
MAX_IMAGE_INPUTS_V4 = 32
MAX_IMAGE_BYTES = 16 * 1024 * 1024
MAX_IMAGE_TOTAL_BYTES = 128 * 1024 * 1024
MAX_ASSESSMENT_IMAGE_PIXELS = 64_000_000
MAX_ASSESSMENT_IMAGE_TOTAL_PIXELS = 256_000_000
MAX_PAIRED_REVIEW_IMAGE_PIXELS = 64_000_000
MAX_PAIRED_REVIEW_IMAGE_TOTAL_PIXELS = 512_000_000
FINALIZATION_ERROR_EXIT = 74
WORKSPACE_ERROR_EXIT = 78
CODEX_BINARY = Path("/usr/local/bin/codex")
PATH_VALUE = "/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin"
JOB_ID_PATTERN = re.compile(r"\Ajob_[0-9a-f]{32}\Z", re.ASCII)
PLAN_ID_PATTERN = re.compile(r"\Aexecplan_[0-9a-f]{32}\Z", re.ASCII)
STEP_KEY_PATTERN = re.compile(r"\A[a-z][a-z0-9_]{1,63}\Z", re.ASCII)
MODEL_PATTERN = re.compile(r"\A[A-Za-z0-9][A-Za-z0-9._:-]{0,127}\Z", re.ASCII)
SHA256_PATTERN = re.compile(r"\Asha256:[0-9a-f]{64}\Z", re.ASCII)
COMPATIBILITY_RUN_PATTERN = re.compile(r"\Acodexcompat_[0-9a-f]{32}\Z", re.ASCII)
COMPATIBILITY_CASE_PATTERN = re.compile(r"\Acompatcase_[0-9a-f]{32}\Z", re.ASCII)
IMAGE_PATH_PATTERN = re.compile(r"\Asource/document/images/page-([0-9]{6})\.png\Z", re.ASCII)
ASSESSMENT_IMAGE_PATH_PATTERN = re.compile(
    r"\Asource/pages/(assessmentpage_[0-9a-f]{32})\.png\Z", re.ASCII
)
PAIRED_REVIEW_IMAGE_PATH_PATTERN = re.compile(
    r"\Asource/(question|solution)/images/page-([0-9]{6})\.png\Z", re.ASCII
)
CREATIVE_IMAGE_PATH_PATTERN = re.compile(r"\Asource/pages/page-([0-9]{4})\.png\Z", re.ASCII)
CONCEPT_IMAGE_PATH_PATTERN = re.compile(
    r"\Asource/concepts/files/[A-Za-z0-9_-]+(?:[/.][A-Za-z0-9_-]+)*\Z", re.ASCII
)
REPORT_PHOTO_EXTENSIONS = {"image/png": "png", "image/jpeg": "jpg", "image/webp": "webp"}
REASONING_EFFORTS = frozenset({"minimal", "low", "medium", "high", "xhigh"})
SLOT_USERS = {
    "01": "eom-cdx-01",
    "02": "eom-cdx-02",
    "03": "eom-cdx-03",
    "04": "eom-cdx-04",
    "05": "eom-cdx-05",
    "06": "eom-cdx-06",
}


def validate_job_id(value: str) -> str:
    if JOB_ID_PATTERN.fullmatch(value) is None:
        raise ValueError("invalid canonical EOM job ID")
    return value


def expected_workspace(slot_id: str, job_id: str) -> tuple[str, Path, Path]:
    try:
        linux_user = SLOT_USERS[slot_id]
    except KeyError as exc:
        raise ValueError("unknown worker slot") from exc
    validated_job_id = validate_job_id(job_id)
    worker_root = Path("/srv/eom/workspaces") / linux_user
    return linux_user, worker_root, worker_root / validated_job_id


def _validate_runtime_identity(linux_user: str) -> None:
    account = pwd.getpwnam(linux_user)
    if os.geteuid() != account.pw_uid or os.getegid() != account.pw_gid:
        raise ValueError("worker process identity does not match fixed slot")


def _validate_directory(path: Path, *, group_id: int, mode: int) -> None:
    metadata = path.lstat()
    if (
        path.is_symlink()
        or not stat.S_ISDIR(metadata.st_mode)
        or metadata.st_gid != group_id
        or stat.S_IMODE(metadata.st_mode) != mode
    ):
        raise ValueError("worker directory violates the fixed boundary")


def _validate_codex_binary() -> None:
    link_metadata = CODEX_BINARY.lstat()
    resolved = CODEX_BINARY.resolve(strict=True)
    metadata = resolved.stat()
    if (
        link_metadata.st_uid != 0
        or link_metadata.st_gid != 0
        or not stat.S_ISREG(metadata.st_mode)
        or metadata.st_uid != 0
        or metadata.st_gid != 0
        or stat.S_IMODE(metadata.st_mode) & 0o022
        or not os.access(resolved, os.X_OK)
    ):
        raise ValueError("Codex executable violates the fixed boundary")


def _open_input(path: Path, *, workspace: Path, group_id: int) -> BinaryIO:
    if path.parent != workspace:
        raise ValueError("worker input escaped workspace")
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)
    descriptor = os.open(path, flags)
    try:
        metadata = os.fstat(descriptor)
        if (
            not stat.S_ISREG(metadata.st_mode)
            or metadata.st_gid != group_id
            or metadata.st_size > MAX_INPUT_BYTES
            or stat.S_IMODE(metadata.st_mode) != 0o640
        ):
            raise ValueError("worker input violates the file contract")
    except Exception:
        os.close(descriptor)
        raise
    return os.fdopen(descriptor, "rb")


def _write_capture(path: Path, value: bytes, *, workspace: Path) -> None:
    if path.parent != workspace:
        raise ValueError("worker log escaped workspace")
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0)
    descriptor = os.open(path, flags, 0o640)
    try:
        os.write(descriptor, value[-MAX_RESULT_BYTES:])
        os.fchmod(descriptor, 0o640)
    finally:
        os.close(descriptor)


def finalize_result(path: Path, workspace: Path, *, group_id: int) -> None:
    if path.parent != workspace or path.name != "result.json":
        raise ValueError("worker result path escaped workspace")
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)
    descriptor = os.open(path, flags)
    try:
        metadata = os.fstat(descriptor)
        if (
            not stat.S_ISREG(metadata.st_mode)
            or metadata.st_gid != group_id
            or metadata.st_size > MAX_RESULT_BYTES
        ):
            raise ValueError("worker result violates the file contract")
        os.fchmod(descriptor, 0o640)
    finally:
        os.close(descriptor)


def _load_invocation(path: Path, *, workspace: Path, group_id: int) -> dict[str, str]:
    with _open_input(path, workspace=workspace, group_id=group_id) as stream:
        try:
            raw = stream.read(MAX_INPUT_BYTES + 1)
            if len(raw) > MAX_INPUT_BYTES:
                raise ValueError("Codex invocation exceeds size limit")
            document = json.loads(raw.decode("utf-8"))
        except (UnicodeError, json.JSONDecodeError) as exc:
            raise ValueError("Codex invocation is malformed") from exc
    required = {
        "schema_version",
        "plan_id",
        "step_key",
        "model",
        "reasoning_effort",
        "invocation_sha256",
    }
    if not isinstance(document, dict) or set(document) != required:
        raise ValueError("Codex invocation shape is invalid")
    if not all(isinstance(document[key], str) for key in required):
        raise ValueError("Codex invocation values are invalid")
    invocation = {key: document[key] for key in required}
    if (
        invocation["schema_version"] != "codex-invocation/1.0"
        or PLAN_ID_PATTERN.fullmatch(invocation["plan_id"]) is None
        or STEP_KEY_PATTERN.fullmatch(invocation["step_key"]) is None
        or MODEL_PATTERN.fullmatch(invocation["model"]) is None
        or invocation["reasoning_effort"] not in REASONING_EFFORTS
        or SHA256_PATTERN.fullmatch(invocation["invocation_sha256"]) is None
    ):
        raise ValueError("Codex invocation contract is invalid")
    hashed = {key: value for key, value in invocation.items() if key != "invocation_sha256"}
    canonical = json.dumps(
        hashed,
        ensure_ascii=False,
        allow_nan=False,
        separators=(",", ":"),
        sort_keys=True,
    ).encode("utf-8")
    if "sha256:" + hashlib.sha256(canonical).hexdigest() != invocation["invocation_sha256"]:
        raise ValueError("Codex invocation hash differs")
    return invocation


def _load_compatibility_invocation(
    path: Path, *, workspace: Path, group_id: int, job_id: str
) -> tuple[dict[str, str], tuple[Path, ...]]:
    """Separate maintenance authority; never fabricate a resolved production plan."""

    with _open_input(path, workspace=workspace, group_id=group_id) as stream:
        raw = stream.read(MAX_INPUT_BYTES + 1)
    if len(raw) > MAX_INPUT_BYTES:
        raise ValueError("compatibility invocation exceeds size limit")

    def unique_fields(pairs: list[tuple[str, object]]) -> dict[str, object]:
        document: dict[str, object] = {}
        for key, value in pairs:
            if key in document:
                raise ValueError("duplicate compatibility invocation field")
            document[key] = value
        return document

    document = json.loads(raw.decode("utf-8"), object_pairs_hook=unique_fields)
    fields = {
        "schema_version",
        "run_id",
        "case_id",
        "request_sha256",
        "job_id",
        "model",
        "reasoning_effort",
        "image_sha256",
        "invocation_sha256",
    }
    if (
        not isinstance(document, dict)
        or set(document) != fields
        or not all(isinstance(document[key], str) for key in fields)
        or document["schema_version"] != "codex-compatibility-invocation/1.0"
        or COMPATIBILITY_RUN_PATTERN.fullmatch(document["run_id"]) is None
        or COMPATIBILITY_CASE_PATTERN.fullmatch(document["case_id"]) is None
        or document["job_id"] != job_id
        or MODEL_PATTERN.fullmatch(document["model"]) is None
        or document["reasoning_effort"] not in REASONING_EFFORTS
        or any(
            SHA256_PATTERN.fullmatch(document[key]) is None
            for key in ("request_sha256", "image_sha256", "invocation_sha256")
        )
    ):
        raise ValueError("compatibility invocation contract is invalid")
    hashed = {key: value for key, value in document.items() if key != "invocation_sha256"}
    canonical = json.dumps(
        hashed, ensure_ascii=False, allow_nan=False, separators=(",", ":"), sort_keys=True
    ).encode("utf-8")
    if "sha256:" + hashlib.sha256(canonical).hexdigest() != document["invocation_sha256"]:
        raise ValueError("compatibility invocation hash differs")
    image_path = workspace / "compatibility-input.png"
    with _open_input(image_path, workspace=workspace, group_id=group_id) as stream:
        metadata = os.fstat(stream.fileno())
        image = stream.read(MAX_INPUT_BYTES + 1)
    if (
        metadata.st_nlink != 1
        or len(image) > MAX_INPUT_BYTES
        or len(image) < 24
        or image[:8] != b"\x89PNG\r\n\x1a\n"
        or image[12:16] != b"IHDR"
        or int.from_bytes(image[16:20], "big") != 128
        or int.from_bytes(image[20:24], "big") != 96
        or "sha256:" + hashlib.sha256(image).hexdigest() != document["image_sha256"]
    ):
        raise ValueError("compatibility image differs from its pinned input")
    return {key: document[key] for key in fields}, (image_path,)


def _load_image_inputs(
    path: Path,
    *,
    workspace: Path,
    group_id: int,
    expected_plan_id: str,
) -> tuple[Path, ...]:
    """Load and re-hash one exact ordered set of job-local image inputs."""

    with _open_input(path, workspace=workspace, group_id=group_id) as stream:
        try:
            raw = stream.read(MAX_INPUT_BYTES + 1)
            if len(raw) > MAX_INPUT_BYTES:
                raise ValueError("Codex image-input manifest exceeds size limit")
            document = json.loads(raw.decode("utf-8"))
        except (UnicodeError, json.JSONDecodeError) as exc:
            raise ValueError("Codex image-input manifest is malformed") from exc
    required = {"schema_version", "plan_id", "images", "manifest_sha256"}
    if not isinstance(document, dict) or set(document) != required:
        raise ValueError("Codex image-input manifest shape is invalid")
    schema_version = document.get("schema_version")
    if schema_version in {"codex-image-input-manifest/6.0", "codex-image-input-manifest/7.0"}:
        return _load_kakao_image_inputs(
            document, workspace=workspace, group_id=group_id, expected_plan_id=expected_plan_id
        )
    if (
        schema_version
        not in {
            "codex-image-input-manifest/1.0",
            "codex-image-input-manifest/2.0",
            "codex-image-input-manifest/3.0",
            "codex-image-input-manifest/4.0",
            "codex-image-input-manifest/5.0",
        }
        or document.get("plan_id") != expected_plan_id
        or SHA256_PATTERN.fullmatch(str(document.get("manifest_sha256"))) is None
    ):
        raise ValueError("Codex image-input manifest identity is invalid")
    images = document.get("images")
    maximum_images = {
        "codex-image-input-manifest/1.0": MAX_IMAGE_INPUTS_V1,
        "codex-image-input-manifest/2.0": MAX_IMAGE_INPUTS_V2,
        "codex-image-input-manifest/3.0": MAX_IMAGE_INPUTS_V3,
        "codex-image-input-manifest/4.0": MAX_IMAGE_INPUTS_V4,
        "codex-image-input-manifest/5.0": 32,
    }[str(schema_version)]
    if not isinstance(images, list) or not 1 <= len(images) <= maximum_images:
        raise ValueError("Codex image-input manifest count is invalid")
    canonical = json.dumps(
        {key: value for key, value in document.items() if key != "manifest_sha256"},
        ensure_ascii=False,
        allow_nan=False,
        separators=(",", ":"),
        sort_keys=True,
    ).encode("utf-8")
    if "sha256:" + hashlib.sha256(canonical).hexdigest() != document["manifest_sha256"]:
        raise ValueError("Codex image-input manifest hash differs")

    paths: list[Path] = []
    pages: list[int] = []
    page_input_ids: list[str] = []
    source_positions: list[tuple[str, int]] = []
    document_positions: list[tuple[str, int]] = []
    material_indices: list[int] = []
    total_bytes = 0
    total_pixels = 0
    image_keys = {
        "physical_page",
        "relative_path",
        "media_type",
        "sha256",
        "bytes",
        "width_pixels",
        "height_pixels",
    }
    if schema_version == "codex-image-input-manifest/2.0":
        image_keys.update({"page_input_id", "source_role"})
    elif schema_version == "codex-image-input-manifest/3.0":
        image_keys.add("document_role")
    elif schema_version == "codex-image-input-manifest/5.0":
        image_keys.update({"source_role", "input_index"})
    for item in images:
        if not isinstance(item, dict) or set(item) != image_keys:
            raise ValueError("Codex image-input entry shape is invalid")
        page = item.get("physical_page")
        relative_path = item.get("relative_path")
        byte_count = item.get("bytes")
        width = item.get("width_pixels")
        height = item.get("height_pixels")
        maximum_dimension = {
            "codex-image-input-manifest/1.0": 10000,
            "codex-image-input-manifest/2.0": 20000,
            "codex-image-input-manifest/3.0": 16384,
            "codex-image-input-manifest/4.0": 2400,
            "codex-image-input-manifest/5.0": 10000,
        }[str(schema_version)]
        if (
            not isinstance(page, int)
            or not isinstance(relative_path, str)
            or not isinstance(byte_count, int)
            or not isinstance(width, int)
            or not isinstance(height, int)
            or item.get("media_type") != "image/png"
            or SHA256_PATTERN.fullmatch(str(item.get("sha256"))) is None
            or not 1 <= byte_count <= MAX_IMAGE_BYTES
            or not 1 <= width <= maximum_dimension
            or not 1 <= height <= maximum_dimension
            or (
                schema_version
                in {"codex-image-input-manifest/2.0", "codex-image-input-manifest/5.0"}
                and width * height > MAX_ASSESSMENT_IMAGE_PIXELS
            )
            or (
                schema_version == "codex-image-input-manifest/3.0"
                and width * height > MAX_PAIRED_REVIEW_IMAGE_PIXELS
            )
        ):
            raise ValueError("Codex image-input entry values are invalid")
        if schema_version == "codex-image-input-manifest/1.0":
            match = IMAGE_PATH_PATTERN.fullmatch(relative_path)
            if match is None or int(match.group(1)) != page:
                raise ValueError("Codex image-input page path is inconsistent")
        elif schema_version == "codex-image-input-manifest/4.0":
            match = CREATIVE_IMAGE_PATH_PATTERN.fullmatch(relative_path)
            if match is None or not 1 <= page <= 32 or int(match.group(1)) != page:
                raise ValueError("creative image-input page path is inconsistent")
        elif schema_version == "codex-image-input-manifest/5.0":
            source_role = item.get("source_role")
            index = item.get("input_index")
            if (
                source_role not in {"MAIN", "SOLUTIONS"}
                or type(index) is not int
                or not 1 <= index <= 32
                or type(page) is not int
                or not 1 <= page <= 2000
                or relative_path
                != f"source/material/{str(source_role).lower()}/page-{page:06d}.png"
            ):
                raise ValueError("material image-input source identity is inconsistent")
            source_positions.append((str(source_role), page))
            material_indices.append(index)
        elif schema_version == "codex-image-input-manifest/2.0":
            page_input_id = item.get("page_input_id")
            source_role = item.get("source_role")
            match = ASSESSMENT_IMAGE_PATH_PATTERN.fullmatch(relative_path)
            if (
                not isinstance(page_input_id, str)
                or match is None
                or match.group(1) != page_input_id
                or source_role not in {"PROBLEM_DOCUMENT", "ANSWER_EXPLANATION_DOCUMENT"}
            ):
                raise ValueError("assessment image-input identity is inconsistent")
            page_input_ids.append(page_input_id)
            source_positions.append((str(source_role), page))
        else:
            document_role = item.get("document_role")
            match = PAIRED_REVIEW_IMAGE_PATH_PATTERN.fullmatch(relative_path)
            if (
                document_role not in {"QUESTION", "SOLUTION"}
                or match is None
                or match.group(1) != str(document_role).lower()
                or int(match.group(2)) != page
            ):
                raise ValueError("paired review image-input identity is inconsistent")
            document_positions.append((str(document_role), page))
        image_path = workspace.joinpath(*Path(relative_path).parts)
        _verify_image_input(
            image_path,
            workspace=workspace,
            group_id=group_id,
            expected_bytes=byte_count,
            expected_sha256=str(item["sha256"]),
            expected_width=width,
            expected_height=height,
        )
        pages.append(page)
        paths.append(image_path)
        total_bytes += byte_count
        total_pixels += width * height
    if schema_version == "codex-image-input-manifest/1.0":
        expected_pages = list(range(pages[0], pages[-1] + 1))
        identities_valid = pages == expected_pages
    elif schema_version == "codex-image-input-manifest/4.0":
        identities_valid = pages == list(range(1, len(pages) + 1))
    elif schema_version == "codex-image-input-manifest/5.0":
        identities_valid = material_indices == list(range(1, len(images) + 1)) and len(
            source_positions
        ) == len(set(source_positions))
    elif schema_version == "codex-image-input-manifest/2.0":
        identities_valid = len(page_input_ids) == len(set(page_input_ids)) and len(
            source_positions
        ) == len(set(source_positions))
    else:
        expected_positions = sorted(
            document_positions,
            key=lambda value: ({"QUESTION": 0, "SOLUTION": 1}[value[0]], value[1]),
        )
        identities_valid = (
            document_positions == expected_positions
            and len(document_positions) == len(set(document_positions))
            and {role for role, _page in document_positions} == {"QUESTION", "SOLUTION"}
        )
    if (
        not identities_valid
        or total_bytes > MAX_IMAGE_TOTAL_BYTES
        or (
            schema_version in {"codex-image-input-manifest/2.0", "codex-image-input-manifest/5.0"}
            and total_pixels > MAX_ASSESSMENT_IMAGE_TOTAL_PIXELS
        )
        or (
            schema_version == "codex-image-input-manifest/3.0"
            and total_pixels > MAX_PAIRED_REVIEW_IMAGE_TOTAL_PIXELS
        )
    ):
        raise ValueError("Codex image inputs are duplicated, unordered, or oversized")
    return tuple(paths)


def _load_kakao_image_inputs(
    document: dict[str, object], *, workspace: Path, group_id: int, expected_plan_id: str
) -> tuple[Path, ...]:
    """Verify one purpose's exact local photo vocabulary; no invented physical pages."""
    report = document.get("schema_version") == "codex-image-input-manifest/7.0"
    image_limit = 32 if report else 72
    byte_limit = (32 if report else 64) * 1024 * 1024
    pixel_limit = 50_000_000 if report else 64_000_000
    if document.get("plan_id") != expected_plan_id:
        raise ValueError("Codex Kakao image plan differs")
    canonical = json.dumps(
        {key: value for key, value in document.items() if key != "manifest_sha256"},
        ensure_ascii=False,
        allow_nan=False,
        separators=(",", ":"),
        sort_keys=True,
    ).encode("utf-8")
    if "sha256:" + hashlib.sha256(canonical).hexdigest() != document["manifest_sha256"]:
        raise ValueError("Codex Kakao image manifest hash differs")
    images = document.get("images")
    if not isinstance(images, list) or not 1 <= len(images) <= image_limit:
        raise ValueError("Codex Kakao image count is invalid")
    keys = {
        "input_index",
        "relative_path",
        "media_type",
        "sha256",
        "bytes",
        "width_pixels",
        "height_pixels",
    }
    paths: list[Path] = []
    seen: set[str] = set()
    total_bytes = total_pixels = 0
    for index, item in enumerate(images, 1):
        if not isinstance(item, dict) or set(item) != keys:
            raise ValueError("Codex Kakao image shape is invalid")
        relative, media, size, width, height = (
            item.get(key)
            for key in ("relative_path", "media_type", "bytes", "width_pixels", "height_pixels")
        )
        if (
            type(item.get("input_index")) is not int
            or item["input_index"] != index
            or not isinstance(relative, str)
            or len(relative) > 262
            or any(part in {"", ".", ".."} for part in relative.split("/"))
            or relative in seen
            or not isinstance(media, str)
            or media not in REPORT_PHOTO_EXTENSIONS
            or (
                relative != f"source/report/photos/P{index:04d}.{REPORT_PHOTO_EXTENSIONS[media]}"
                if report
                else CONCEPT_IMAGE_PATH_PATTERN.fullmatch(relative) is None
            )
            or type(size) is not int
            or not 1 <= size <= byte_limit
            or type(width) is not int
            or not 1 <= width <= 30_000
            or type(height) is not int
            or not 1 <= height <= 30_000
            or width * height > pixel_limit
            or SHA256_PATTERN.fullmatch(str(item.get("sha256"))) is None
        ):
            raise ValueError("Codex Kakao image values are invalid")
        total_bytes += size
        total_pixels += width * height
        if total_bytes > MAX_IMAGE_TOTAL_BYTES or total_pixels > 256_000_000:
            raise ValueError("Codex Kakao image total exceeds bounds")
        seen.add(relative)
        image_path = workspace.joinpath(*Path(relative).parts)
        _verify_image_input(
            image_path,
            workspace=workspace,
            group_id=group_id,
            expected_bytes=size,
            expected_sha256=str(item["sha256"]),
            expected_width=width,
            expected_height=height,
            media_type=str(media),
        )
        paths.append(image_path)
    return tuple(paths)


def _encoded_image_dimensions(payload: bytes, media_type: str) -> tuple[int, int]:
    """Bounded container-header check only; core performs the full static-image decode."""
    if (
        media_type == "image/png"
        and len(payload) >= 24
        and payload[:8] == b"\x89PNG\r\n\x1a\n"
        and payload[12:16] == b"IHDR"
    ):
        return int.from_bytes(payload[16:20], "big"), int.from_bytes(payload[20:24], "big")
    if media_type == "image/jpeg" and payload[:2] == b"\xff\xd8":
        position = 2
        while position < len(payload):
            if payload[position] != 0xFF:
                break
            while position < len(payload) and payload[position] == 0xFF:
                position += 1
            if position >= len(payload):
                break
            marker = payload[position]
            position += 1
            if (
                marker in {0, 0xD8, 0xD9, 0xDA}
                or 0xD0 <= marker <= 0xD7
                or position + 2 > len(payload)
            ):
                break
            if marker == 1:  # TEM is the only standalone marker allowed here.
                continue
            length = int.from_bytes(payload[position : position + 2], "big")
            if length < 2 or position + length > len(payload):
                break
            if 0xC0 <= marker <= 0xCF and marker not in {0xC4, 0xC8, 0xCC}:
                if length >= 8 and length == 8 + 3 * payload[position + 7]:
                    return int.from_bytes(
                        payload[position + 5 : position + 7], "big"
                    ), int.from_bytes(payload[position + 3 : position + 5], "big")
                break
            position += length
    if (
        media_type == "image/webp"
        and len(payload) >= 20
        and payload[:4] == b"RIFF"
        and payload[8:12] == b"WEBP"
        and int.from_bytes(payload[4:8], "little") == len(payload) - 8
    ):
        position = 12
        canvas: tuple[int, int] | None = None
        dimensions: tuple[int, int] | None = None
        while position + 8 <= len(payload):
            tag = payload[position : position + 4]
            length = int.from_bytes(payload[position + 4 : position + 8], "little")
            position += 8
            if position + length + (length % 2) > len(payload) or tag in {b"ANIM", b"ANMF"}:
                raise ValueError("Codex WebP header is truncated or animated")
            # Only fixed headers are inspected here; do not copy an entire compressed frame.
            chunk = payload[position : position + min(length, 10)]
            if tag == b"VP8X":
                if length != 10 or canvas is not None or chunk[0] & 2:
                    raise ValueError("Codex WebP canvas is invalid")
                canvas = (
                    1 + int.from_bytes(chunk[4:7], "little"),
                    1 + int.from_bytes(chunk[7:10], "little"),
                )
            elif tag in {b"VP8 ", b"VP8L"}:
                if dimensions is not None:
                    raise ValueError("Codex WebP image is duplicated")
                if (
                    tag == b"VP8 "
                    and length >= 10
                    and not chunk[0] & 1
                    and chunk[3:6] == b"\x9d\x01\x2a"
                ):
                    dimensions = (
                        int.from_bytes(chunk[6:8], "little") & 0x3FFF,
                        int.from_bytes(chunk[8:10], "little") & 0x3FFF,
                    )
                elif tag == b"VP8L" and length >= 5 and chunk[0] == 0x2F and not chunk[4] & 0xE0:
                    bits = int.from_bytes(chunk[1:5], "little")
                    dimensions = ((bits & 0x3FFF) + 1, ((bits >> 14) & 0x3FFF) + 1)
                else:
                    raise ValueError("Codex WebP frame header is invalid")
            position += length + (length % 2)
        if (
            position == len(payload)
            and dimensions is not None
            and (canvas is None or canvas == dimensions)
        ):
            return dimensions
    raise ValueError("Codex image format header is invalid")


def _verify_image_input(
    path: Path,
    *,
    workspace: Path,
    group_id: int,
    expected_bytes: int,
    expected_sha256: str,
    expected_width: int,
    expected_height: int,
    media_type: str = "image/png",
) -> None:
    try:
        relative = path.relative_to(workspace)
    except ValueError as exc:
        raise ValueError("Codex image input escaped workspace") from exc
    current = workspace
    for part in relative.parts[:-1]:
        current /= part
        metadata = current.lstat()
        if current.is_symlink() or not stat.S_ISDIR(metadata.st_mode):
            raise ValueError("Codex image input parent is unsafe")
    descriptor = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
    try:
        metadata = os.fstat(descriptor)
        if (
            not stat.S_ISREG(metadata.st_mode)
            or metadata.st_nlink != 1
            or metadata.st_gid != group_id
            or stat.S_IMODE(metadata.st_mode) != 0o640
            or metadata.st_size != expected_bytes
        ):
            raise ValueError("Codex image input violates the file contract")
        digest = hashlib.sha256()
        header = b""
        chunks: list[bytes] = []
        read_bytes = 0
        while chunk := os.read(descriptor, 1024 * 1024):
            read_bytes += len(chunk)
            if read_bytes > expected_bytes:
                raise ValueError("Codex image input grew beyond its pinned length")
            if len(header) < 24:
                header += chunk[: 24 - len(header)]
            digest.update(chunk)
            if media_type != "image/png":
                chunks.append(chunk)
        if (
            read_bytes != expected_bytes
            or "sha256:" + digest.hexdigest() != expected_sha256
            or _encoded_image_dimensions(
                header if media_type == "image/png" else b"".join(chunks), media_type
            )
            != (expected_width, expected_height)
        ):
            raise ValueError("Codex image input content differs from its manifest")
    finally:
        os.close(descriptor)


def codex_command(
    workspace: Path,
    invocation: dict[str, str] | None = None,
    image_paths: tuple[Path, ...] = (),
) -> tuple[str, ...]:
    command = [
        str(CODEX_BINARY),
        "exec",
    ]
    if invocation is not None:
        command.extend(
            (
                "--strict-config",
                "--model",
                invocation["model"],
                "--config",
                f'model_reasoning_effort="{invocation["reasoning_effort"]}"',
            )
        )
    if image_paths:
        command.append("--image")
        command.extend(str(path) for path in image_paths)
    command.extend(
        (
            "--sandbox",
            "read-only",
            "--ephemeral",
            "--ignore-user-config",
            "--skip-git-repo-check",
            "--color",
            "never",
            "--cd",
            str(workspace),
            "--output-schema",
            str(workspace / "worker-result.schema.json"),
            "--output-last-message",
            str(workspace / "result.json"),
            "-",
        )
    )
    return tuple(command)


def execute(slot_id: str, job_id: str) -> int:
    linux_user, worker_root, workspace = expected_workspace(slot_id, job_id)
    _validate_runtime_identity(linux_user)
    group_id = os.getegid()
    _validate_directory(worker_root, group_id=group_id, mode=0o2770)
    _validate_directory(workspace, group_id=group_id, mode=0o2770)
    resolved_root = worker_root.resolve(strict=True)
    resolved_workspace = workspace.resolve(strict=True)
    if resolved_workspace.parent != resolved_root:
        raise ValueError("worker workspace escaped fixed slot root")

    schema_path = workspace / "worker-result.schema.json"
    result_path = workspace / "result.json"
    if result_path.exists() or result_path.is_symlink():
        raise ValueError("worker result already exists")

    home = Path("/srv/eom/worker-homes") / linux_user
    _validate_directory(home, group_id=group_id, mode=0o700)
    _validate_codex_binary()
    environment = {
        "CODEX_HOME": str(home / ".codex"),
        "HOME": str(home),
        "LANG": "C.UTF-8",
        "PATH": PATH_VALUE,
    }
    with _open_input(schema_path, workspace=workspace, group_id=group_id):
        pass
    with _open_input(workspace / "worker-input.json", workspace=workspace, group_id=group_id):
        pass
    invocation_path = workspace / "codex-invocation.json"
    compatibility_path = workspace / "codex-compatibility-invocation.json"
    invocation: dict[str, str] | None = None
    image_paths: tuple[Path, ...] = ()
    has_invocation = invocation_path.exists() or invocation_path.is_symlink()
    has_compatibility = compatibility_path.exists() or compatibility_path.is_symlink()
    if has_invocation and has_compatibility:
        raise ValueError("worker cannot mix production and maintenance invocation authorities")
    if has_compatibility:
        if (workspace / "codex-image-inputs.json").exists() or (
            workspace / "codex-image-inputs.json"
        ).is_symlink():
            raise ValueError("maintenance probe cannot accept production image inputs")
        invocation, image_paths = _load_compatibility_invocation(
            compatibility_path, workspace=workspace, group_id=group_id, job_id=job_id
        )
        with _open_input(workspace / "AGENTS.md", workspace=workspace, group_id=group_id):
            pass
    elif has_invocation:
        invocation = _load_invocation(invocation_path, workspace=workspace, group_id=group_id)
        with _open_input(workspace / "AGENTS.md", workspace=workspace, group_id=group_id):
            pass
        image_manifest_path = workspace / "codex-image-inputs.json"
        if image_manifest_path.exists() or image_manifest_path.is_symlink():
            image_paths = _load_image_inputs(
                image_manifest_path,
                workspace=workspace,
                group_id=group_id,
                expected_plan_id=invocation["plan_id"],
            )
    with _open_input(workspace / "prompt.txt", workspace=workspace, group_id=group_id) as prompt:
        completed = subprocess.run(
            codex_command(workspace, invocation, image_paths),
            stdin=prompt,
            capture_output=True,
            check=False,
            cwd=workspace,
            env=environment,
        )

    try:
        _write_capture(workspace / "worker.stdout.log", completed.stdout, workspace=workspace)
        _write_capture(workspace / "worker.stderr.log", completed.stderr, workspace=workspace)
    except (OSError, ValueError):
        print("worker log finalization failed", file=sys.stderr)
        return FINALIZATION_ERROR_EXIT

    if completed.returncode != 0:
        return completed.returncode if completed.returncode > 0 else 128 - completed.returncode
    try:
        finalize_result(result_path, workspace, group_id=group_id)
    except (OSError, ValueError):
        print("worker result finalization failed", file=sys.stderr)
        return FINALIZATION_ERROR_EXIT
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="eom-worker-exec")
    parser.add_argument("--slot", choices=tuple(SLOT_USERS), required=True)
    parser.add_argument("--job-id", required=True)
    args = parser.parse_args(argv)
    try:
        return execute(args.slot, args.job_id)
    except (KeyError, OSError, ValueError):
        print("worker execution boundary validation failed", file=sys.stderr)
        return WORKSPACE_ERROR_EXIT


if __name__ == "__main__":
    raise SystemExit(main())
