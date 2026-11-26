"""Optional Catalog adapter for scoped confidential student contacts."""

import re
from collections.abc import Mapping
from hmac import digest
from secrets import token_bytes

from eom_catalog_contracts.kakao_student_roster import normalize_kakao_roster_phone

from .kakao_archive_authorization import KakaoArchiveError
from .kakao_student_roster_service import SealedKakaoRosterPhone

_KEY_ID = re.compile(r"[A-Za-z0-9_-]{1,32}")
_FORMAT = b"\x01"
_DOMAIN = b"eom:kakao-roster:phone:v1\x00"
_REPLAY = b"eom:kakao-roster:replay:v1\x00"
_UNAVAILABLE = "KAKAO_ROSTER_PHONE_PROTECTION_UNAVAILABLE"


def _context(binding: bytes, key_id: str) -> bytes:
    if not 1 <= len(binding) <= 2048 or _KEY_ID.fullmatch(key_id) is None:
        raise KakaoArchiveError(_UNAVAILABLE)
    return _DOMAIN + key_id.encode("ascii") + b"\x00" + binding


class EncryptedKakaoRosterPhoneProtector:
    """Keep decryption keys independent of the stable replay fingerprint key."""

    def __init__(
        self, *, encryption_keys: Mapping[str, bytes], active_key_id: str, replay_key: bytes
    ) -> None:
        if (
            active_key_id not in encryption_keys
            or not 1 <= len(encryption_keys) <= 8
            or any(_KEY_ID.fullmatch(key) is None for key in encryption_keys)
            or any(len(value) != 32 for value in encryption_keys.values())
            or len(replay_key) != 32
            or len({replay_key, *encryption_keys.values()}) != 1 + len(encryption_keys)
        ):
            raise KakaoArchiveError(_UNAVAILABLE)
        try:
            # This is a separately installed Catalog add-on, not a base-runtime import.
            from cryptography.hazmat.primitives.ciphers.aead import AESGCM
        except ImportError:
            raise KakaoArchiveError(_UNAVAILABLE) from None
        self._ciphers = {key: AESGCM(secret) for key, secret in encryption_keys.items()}
        self._active_key_id = active_key_id
        self._replay_key = replay_key

    def seal(self, phone: str, *, binding: bytes) -> SealedKakaoRosterPhone:
        value = normalize_kakao_roster_phone(phone)
        key = self._active_key_id
        nonce = token_bytes(12)
        sealed = self._ciphers[key].encrypt(nonce, value.encode("ascii"), _context(binding, key))
        return SealedKakaoRosterPhone(key, _FORMAT + nonce + sealed)

    def open(self, receipt: SealedKakaoRosterPhone, *, binding: bytes) -> str:
        """An internal adapter method; caller must separately authorize full-phone access."""
        from cryptography.exceptions import InvalidTag

        cipher = self._ciphers.get(receipt.key_id)
        if (
            cipher is None
            or not 38 <= len(receipt.payload) <= 45
            or not receipt.payload.startswith(_FORMAT)
        ):
            raise KakaoArchiveError(_UNAVAILABLE)
        try:
            raw = cipher.decrypt(
                receipt.payload[1:13], receipt.payload[13:], _context(binding, receipt.key_id)
            ).decode("ascii")
            if normalize_kakao_roster_phone(raw) != raw:
                raise ValueError("noncanonical roster number")
        except (InvalidTag, ValueError):
            raise KakaoArchiveError(_UNAVAILABLE) from None
        return raw

    def replay_digest(self, request: bytes) -> str:
        if not 1 <= len(request) <= 8192:
            raise KakaoArchiveError(_UNAVAILABLE)
        return "sha256:" + digest(self._replay_key, _REPLAY + request, "sha256").hex()
