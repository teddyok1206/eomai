"""Readiness uses the IAM contract, including every built-in Q&A key."""

from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
from eom_api import health
from eom_operator_identity import PermissionKey, RoleKey


@pytest.mark.parametrize(
    ("roles_changed", "permissions_changed", "expected"),
    [
        (False, False, True),
        (True, False, False),
        (False, True, False),
    ],
)
def test_readiness_requires_exact_identity_keys(
    monkeypatch: pytest.MonkeyPatch,
    roles_changed: bool,
    permissions_changed: bool,
    expected: bool,
) -> None:
    roles = {role.value for role in RoleKey}
    permissions = {permission.value for permission in PermissionKey}
    assert "QNA" in roles
    if roles_changed:
        roles.remove("QNA")
        roles.add("UNKNOWN_ROLE")
    if permissions_changed:
        permissions.remove(PermissionKey.KAKAO_ARCHIVE_QA.value)
        permissions.add("unknown:permission")

    connection = MagicMock()
    connection.scalar.return_value = health.EXPECTED_MIGRATION_HEAD
    connection.scalars.side_effect = [iter(roles), iter(permissions)]
    engine = MagicMock()
    engine.connect.return_value.__enter__.return_value = connection
    settings = SimpleNamespace(server=SimpleNamespace(host="127.0.0.1"))
    monkeypatch.setattr(health, "runtime_table_privileges_ready", lambda conn: conn is connection)

    assert health.readiness(SimpleNamespace(engine=engine, settings=settings)) is expected
