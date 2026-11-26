"""Install optional roster intake using one fixed Catalog-only systemd credential."""

import base64
import json
import os
import stat
from pathlib import Path

from sqlalchemy import Engine

from .kakao_archive_authorization import KakaoArchiveError
from .kakao_roster_phone_protection import EncryptedKakaoRosterPhoneProtector
from .kakao_student_roster_service import KakaoStudentRosterService

_FILE = "kakao-roster-keys.json"
_LIMIT = 2048
_UNAVAILABLE = "KAKAO_ROSTER_PHONE_PROTECTION_UNAVAILABLE"


def _key(value: object) -> bytes:
    if not isinstance(value, str):
        raise ValueError
    decoded = base64.b64decode(value, validate=True)
    if len(decoded) != 32 or base64.b64encode(decoded).decode("ascii") != value:
        raise ValueError
    return decoded


def build_configured_kakao_roster(
    engine: Engine, *, credentials_directory: str | None
) -> KakaoStudentRosterService | None:
    if credentials_directory is None:
        return None
    root = Path(credentials_directory)
    if not root.is_absolute():
        raise KakaoArchiveError(_UNAVAILABLE)
    try:
        descriptor = os.open(root / _FILE, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except FileNotFoundError:
        return None
    except OSError:
        raise KakaoArchiveError(_UNAVAILABLE) from None
    try:
        with os.fdopen(descriptor, "rb") as secret:
            metadata = os.fstat(secret.fileno())
            if (
                not stat.S_ISREG(metadata.st_mode)
                or metadata.st_uid not in {0, os.geteuid()}
                or metadata.st_mode & 0o077
                or not 1 <= metadata.st_size <= _LIMIT
            ):
                raise ValueError
            value = json.loads(secret.read(_LIMIT + 1))
        if not isinstance(value, dict) or set(value) != {"active", "keys", "replay"}:
            raise ValueError
        active = value["active"]
        keys = value["keys"]
        if not isinstance(active, str) or not isinstance(keys, dict) or not 1 <= len(keys) <= 8:
            raise ValueError
        protector = EncryptedKakaoRosterPhoneProtector(
            encryption_keys={label: _key(data) for label, data in keys.items()},
            active_key_id=active,
            replay_key=_key(value["replay"]),
        )
    except (ValueError, OSError):
        raise KakaoArchiveError(_UNAVAILABLE) from None
    return KakaoStudentRosterService(engine, protector)
