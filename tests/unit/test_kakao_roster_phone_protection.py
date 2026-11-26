"""Exercise the actual optional crypto wheel with synthetic values only."""

from secrets import token_bytes

import pytest
from eom_catalog_service.kakao_archive_authorization import KakaoArchiveError
from eom_catalog_service.kakao_roster_phone_protection import EncryptedKakaoRosterPhoneProtector
from eom_catalog_service.kakao_student_roster_service import SealedKakaoRosterPhone

pytest.importorskip("cryptography")


def test_sealed_phone_is_bound_to_the_exact_student_and_tamper_fails() -> None:
    protector = EncryptedKakaoRosterPhoneProtector(
        encryption_keys={"active": token_bytes(32)},
        active_key_id="active",
        replay_key=token_bytes(32),
    )
    scope = b"synthetic owner/binding/student"
    raw = "+821000000000"
    a = protector.seal(raw, binding=scope)
    b = protector.seal("010-0000-0000", binding=scope)
    assert a != b and raw.encode() not in a.payload
    assert protector.open(a, binding=scope) == protector.open(b, binding=scope) == raw
    tampered = SealedKakaoRosterPhone(a.key_id, a.payload[:-1] + bytes([a.payload[-1] ^ 1]))
    for receipt, selected in ((a, b"another student"), (tampered, scope)):
        with pytest.raises(KakaoArchiveError, match="PHONE_PROTECTION_UNAVAILABLE"):
            protector.open(receipt, binding=selected)


def test_rotation_preserves_old_receipts_and_the_separate_replay_key() -> None:
    prior, current, replay = token_bytes(32), token_bytes(32), token_bytes(32)
    old = EncryptedKakaoRosterPhoneProtector(
        encryption_keys={"prior": prior}, active_key_id="prior", replay_key=replay
    )
    new = EncryptedKakaoRosterPhoneProtector(
        encryption_keys={"prior": prior, "current": current},
        active_key_id="current",
        replay_key=replay,
    )
    sample = b"canonical synthetic command"
    scope = b"synthetic student"
    assert new.replay_digest(sample) == old.replay_digest(sample)
    receipt = old.seal("010-0000-0000", binding=scope)
    assert new.open(receipt, binding=scope) == "+821000000000"
    assert new.seal("010-0000-0000", binding=scope).key_id == "current"
    with pytest.raises(KakaoArchiveError, match="PHONE_PROTECTION_UNAVAILABLE"):
        EncryptedKakaoRosterPhoneProtector(
            encryption_keys={"current": current}, active_key_id="current", replay_key=current
        )
