"""The recovery request can reference confirmation, not assert authentication."""

from importlib.resources import files
from pathlib import Path

import pytest
from eom_catalog_contracts.kakao_periodic_resume import (
    KakaoPeriodicResume,
    KakaoRosterScheduleResume,
)
from eom_catalog_contracts.validation import load_schema

VALID = dict(
    schema_version="kakao-periodic-resume/1.0",
    source_binding_id="kakaobinding_" + "a" * 32,
    window_key="sha256:" + "b" * 64,
    expected_window_version=3,
    confirmation_idempotency_key="synthetic-known-confirmation-key",
)


def test_resume_schema_has_only_owned_resource_references_and_exact_version():
    request = KakaoPeriodicResume.model_validate(VALID)
    assert request.model_dump(mode="json") == VALID
    assert VALID["confirmation_idempotency_key"] not in repr(request)
    name = "periodic-resume-v1.schema.json"
    root = Path(__file__).resolve().parents[2]
    installed = files("eom_catalog_contracts").joinpath("resources", "kakao-archive", name)
    assert installed.read_bytes() == (root / "schemas" / "kakao-archive" / name).read_bytes()
    assert load_schema("kakao-periodic-resume-v1")["$id"].endswith("/periodic-resume/1.0")


@pytest.mark.parametrize(
    "override",
    [
        {"expected_window_version": True},
        {"expected_window_version": "3"},
        {"expected_window_version": 2147483647},
        {"confirmation_idempotency_key": "not enough"},
        {"window_key": "latest"},
        {"authenticated": True},
        {"profile_id": "invented"},
        {"source_artifact_path": "/alternative"},
    ],
)
def test_rejects_unpinned_or_caller_asserted_resume_authority(override):
    with pytest.raises(ValueError):
        KakaoPeriodicResume.model_validate(VALID | override)


def test_schedule_recovery_only_names_an_owned_failed_run_and_confirmation():
    data = dict(
        schema_version="kakao-roster-schedule-resume/1.0",
        source_binding_id=VALID["source_binding_id"],
        failed_roster_run_id="kakaorun_" + "f" * 32,
        confirmation_idempotency_key=VALID["confirmation_idempotency_key"],
    )
    request = KakaoRosterScheduleResume.model_validate(data)
    assert request.model_dump(mode="json") == data
    assert data["confirmation_idempotency_key"] not in repr(request)
    name = "roster-schedule-resume-v1.schema.json"
    installed = files("eom_catalog_contracts").joinpath("resources", "kakao-archive", name)
    assert (
        installed.read_bytes()
        == (Path(__file__).resolve().parents[2] / "schemas" / "kakao-archive" / name).read_bytes()
    )
    for extra in ("approval", "browser_session", "scope", "authenticated", "retry_past_window"):
        with pytest.raises(ValueError):
            KakaoRosterScheduleResume.model_validate(data | {extra: True})
    with pytest.raises(ValueError):
        KakaoRosterScheduleResume.model_validate(data | {"failed_roster_run_id": "latest"})
