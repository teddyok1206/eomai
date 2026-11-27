"""Exercise the actual optional crypto wheel with synthetic values only."""

import base64
import json
import os
import stat
from pathlib import Path
from secrets import token_bytes

import pytest
from eom_catalog_service.kakao_archive_authorization import KakaoArchiveError
from eom_catalog_service.kakao_roster_composition import (
    _protected_systemd_copy,
    build_configured_kakao_roster,
)
from eom_catalog_service.kakao_roster_phone_protection import EncryptedKakaoRosterPhoneProtector
from eom_catalog_service.kakao_student_roster_service import (
    KakaoStudentRosterService,
    SealedKakaoRosterPhone,
)
from sqlalchemy import create_engine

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


def test_roster_requires_a_private_catalog_runtime_credential(tmp_path: Path) -> None:
    vault = tmp_path / "kakao-roster-keys.json"
    engine = create_engine("sqlite://")
    try:
        assert build_configured_kakao_roster(engine, credentials_directory=None) is None
        assert build_configured_kakao_roster(engine, credentials_directory=str(tmp_path)) is None
        vault.write_text(
            json.dumps(
                {
                    "active": "test",
                    "keys": {"test": base64.b64encode(token_bytes(32)).decode()},
                    "replay": base64.b64encode(token_bytes(32)).decode(),
                }
            )
        )
        vault.chmod(0o640)
        with pytest.raises(KakaoArchiveError, match="PHONE_PROTECTION_UNAVAILABLE"):
            build_configured_kakao_roster(engine, credentials_directory=str(tmp_path))
        vault.chmod(0o400)
        assert isinstance(
            build_configured_kakao_roster(engine, credentials_directory=str(tmp_path)),
            KakaoStudentRosterService,
        )
        source = tmp_path / "same-material"
        vault.rename(source)
        vault.symlink_to(source)
        with pytest.raises(KakaoArchiveError, match="PHONE_PROTECTION_UNAVAILABLE"):
            build_configured_kakao_roster(engine, credentials_directory=str(tmp_path))
    finally:
        engine.dispose()


@pytest.mark.parametrize(
    ("path", "directory_mode", "file_mode", "group", "read_only", "accepted"),
    [
        ("/run/credentials/kakao.service", 0o550, 0o440, 0, True, True),
        ("/run/credentials/kakao.service", 0o550, 0o440, 0, False, False),
        ("/run/credentials/kakao.service", 0o750, 0o440, 0, True, False),
        ("/run/credentials/kakao.service", 0o550, 0o440, 42, True, False),
        ("/run/credentials/kakao.service", 0o550, 0o444, 0, True, False),
        ("/tmp/kakao.service", 0o550, 0o440, 0, True, False),
    ],
)
def test_only_private_systemd_copy_allows_group_read_bits(
    path: str,
    directory_mode: int,
    file_mode: int,
    group: int,
    read_only: bool,
    accepted: bool,
) -> None:
    directory = os.stat_result((stat.S_IFDIR | directory_mode, 1, 1, 1, 0, 0, 0, 0, 0, 0))
    credential = os.stat_result((stat.S_IFREG | file_mode, 2, 1, 1, 0, group, 100, 0, 0, 0))
    assert (
        _protected_systemd_copy(Path(path), directory, credential, read_only=read_only) is accepted
    )
