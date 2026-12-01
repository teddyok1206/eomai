"""Fixed on-host operator entry for one authorized MANUAL list scroll."""

import argparse
import json
import os
import pwd
import re
import subprocess
import sys
import time
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import uuid4

from eom_kakao_archive_contracts.kakao_remote import (
    GatewayLeaseGrant,
    ProfileFence,
    gateway_execution_digest,
    validate_remote_contract,
)
from eom_kakao_archive_contracts.render import canonical_bytes, sha256
from jsonschema import ValidationError

from .profile import BrowserRuntimeError, read_protected
from .room_list_probe import ARM_PATH
from .room_list_scroll import SCROLL_ARM_VERSION, RoomListScrollArm, RoomListScrollReceipt
from .supervisor import PRIVATE, REQUEST

_GRANT = Path("/var/lib/eom-kakao-runtime/remote/grant.json")
_BROWSER = "eom-kakao-browser.service"
_GATEWAY = "eom-kakao-remote.service"
_OPERATOR_DEADLINE = timedelta(seconds=12)
_MIN_WINDOW = timedelta(seconds=7)
_PROBE = re.compile(r"kakaorosterprobe_[0-9a-f]{32}")
_INVOCATION = re.compile(r"[a-f0-9]{32}")


class OperatorRefusal(RuntimeError):
    """Only fixed diagnostic codes may cross the local console boundary."""


@dataclass(frozen=True, slots=True)
class ActiveWindow:
    fence: ProfileFence
    grant: GatewayLeaseGrant
    browser_invocation: str
    gateway_invocation: str

    def same_execution(self, other: "ActiveWindow") -> bool:
        return (
            self.fence == other.fence
            and self.browser_invocation == other.browser_invocation
            and self.gateway_invocation == other.gateway_invocation
            and gateway_execution_digest(self.grant) == gateway_execution_digest(other.grant)
        )


def _services() -> dict[str, dict[str, str]]:
    raw = subprocess.run(
        [
            "/usr/bin/systemctl",
            "show",
            "--no-pager",
            "--property=Id,ActiveState,SubState,MainPID,StatusText,InvocationID",
            _BROWSER,
            _GATEWAY,
        ],
        check=True,
        capture_output=True,
        timeout=2,
        text=True,
    ).stdout
    result: dict[str, dict[str, str]] = {}
    for unit in raw.strip().split("\n\n"):
        props = dict(line.split("=", 1) for line in unit.splitlines() if "=" in line)
        identity = props.get("Id", "")
        if identity not in {_BROWSER, _GATEWAY} or identity in result:
            raise OperatorRefusal("KAKAO_SCROLL_SESSION_UNAVAILABLE")
        result[identity] = props
    if result.keys() != {_BROWSER, _GATEWAY}:
        raise OperatorRefusal("KAKAO_SCROLL_SESSION_UNAVAILABLE")
    return result


def _running(service: dict[str, str], status: str) -> str:
    invocation = service.get("InvocationID", "")
    if (
        service.get("ActiveState") != "active"
        or service.get("SubState") != "running"
        or re.fullmatch(r"[1-9][0-9]*", service.get("MainPID", "")) is None
        or service.get("StatusText") != status
        or _INVOCATION.fullmatch(invocation) is None
    ):
        raise OperatorRefusal("KAKAO_SCROLL_SESSION_UNAVAILABLE")
    return invocation


def _current() -> ActiveWindow:
    uid = pwd.getpwnam("eom-catalog-manager").pw_uid
    allowed = frozenset({0, uid})
    browser = read_protected(REQUEST, uid=uid, limit=4096, allowed_uids=allowed)
    grant_raw = read_protected(_GRANT, uid=uid, limit=4096, allowed_uids=allowed)
    fence_value, grant_value = json.loads(browser), json.loads(grant_raw)
    validate_remote_contract("profile", fence_value)
    validate_remote_contract("grant", grant_value)
    fence, grant = (
        ProfileFence.model_validate(fence_value),
        GatewayLeaseGrant.model_validate(grant_value),
    )
    when = datetime.now(UTC)
    if (
        canonical_bytes(fence.model_dump(mode="json")) != browser
        or canonical_bytes(grant.model_dump(mode="json")) != grant_raw
        or fence.mode != "MANUAL"
        or (fence.profile_id, fence.fence_epoch) != (grant.profile_id, grant.fence_epoch)
        or not grant.authorized_at <= when < grant.expires_at
    ):
        raise OperatorRefusal("KAKAO_SCROLL_SESSION_UNAVAILABLE")
    units = _services()
    return ActiveWindow(
        fence,
        grant,
        _running(units[_BROWSER], "KAKAO_BROWSER_STARTED:" + sha256(browser)),
        _running(units[_GATEWAY], "KAKAO_GATEWAY_STARTED:" + gateway_execution_digest(grant)),
    )


def _publish(arm: RoomListScrollArm) -> None:
    staging = ARM_PATH.with_name(arm.probe_id + ".scroll.next")
    gid = pwd.getpwnam("eom-kakao").pw_gid
    with os.fdopen(
        os.open(staging, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600), "wb"
    ) as stream:
        os.fchown(stream.fileno(), 0, gid)
        stream.write(arm.encoded())
        stream.flush()
        os.fchmod(stream.fileno(), 0o640)
        os.fsync(stream.fileno())
    try:
        os.link(staging, ARM_PATH, follow_symlinks=False)
    except FileExistsError:
        raise OperatorRefusal("KAKAO_SCROLL_ANOTHER_ARM_ACTIVE") from None
    finally:
        staging.unlink()


def _withdraw(arm: RoomListScrollArm) -> None:
    try:
        raw = read_protected(
            ARM_PATH, uid=0, limit=2048, allowed_uids=frozenset({0}), required_mode=0o640
        )
    except FileNotFoundError:
        return
    if raw == arm.encoded():
        ARM_PATH.unlink()


def _receipt(probe_id: str, *, claim: bool = False) -> RoomListScrollReceipt | None:
    if _PROBE.fullmatch(probe_id) is None:
        raise OperatorRefusal("KAKAO_SCROLL_REQUEST_ID_INVALID")
    uid = pwd.getpwnam("eom-kakao").pw_uid
    suffix = ".scroll.claim.json" if claim else ".scroll.json"
    try:
        raw = read_protected(
            PRIVATE / (probe_id + suffix),
            uid=uid,
            limit=2048,
            allowed_uids=frozenset({0, uid}),
            required_mode=0o640,
        )
    except FileNotFoundError:
        return None
    result = RoomListScrollReceipt.decode(raw)
    if result.probe_id != probe_id or (result.status == "CLAIMED") != claim:
        raise OperatorRefusal("KAKAO_SCROLL_RECEIPT_MISMATCH")
    return result


def _request(binding: str, space: str, channel: str) -> RoomListScrollReceipt | None:
    original = _current()
    now = datetime.now(UTC)
    deadline = min(now + _OPERATOR_DEADLINE, original.grant.expires_at)
    if binding != original.grant.source_binding_id or deadline - now < _MIN_WINDOW:
        raise OperatorRefusal("KAKAO_SCROLL_SESSION_UNAVAILABLE")
    arm = RoomListScrollArm(
        schema_version=SCROLL_ARM_VERSION,
        probe_id="kakaorosterprobe_" + uuid4().hex,
        action="SCROLL_ONCE",
        profile_id=original.fence.profile_id,
        browser_run_id=original.fence.browser_run_id,
        fence_epoch=original.fence.fence_epoch,
        space_key=space,
        channel_key=channel,
        created_at=now,
        expires_at=deadline,
    )
    _publish(arm)
    print("KAKAO_SCROLL_REQUEST_ID=" + arm.probe_id, flush=True)
    try:
        while datetime.now(UTC) < deadline:
            if not original.same_execution(_current()):
                raise OperatorRefusal("KAKAO_SCROLL_SESSION_CHANGED")
            result = _receipt(arm.probe_id)
            if result is not None:
                if not original.same_execution(_current()):
                    raise OperatorRefusal("KAKAO_SCROLL_SESSION_CHANGED")
                if result.command_sha256 != sha256(arm.encoded()):
                    raise OperatorRefusal("KAKAO_SCROLL_RECEIPT_MISMATCH")
                return result
            time.sleep(0.3)
        return None
    finally:
        _withdraw(arm)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    request = sub.add_parser("request")
    request.add_argument("--binding", required=True)
    request.add_argument("--space", required=True)
    request.add_argument("--channel", required=True)
    sub.add_parser("result").add_argument("request_id")
    args = parser.parse_args()
    if os.geteuid() != 0:
        print("KAKAO_SCROLL_LOCAL_OPERATOR_REQUIRED", file=sys.stderr)
        return 77
    try:
        if args.command == "request":
            result = _request(args.binding, args.space, args.channel)
        else:
            result = _receipt(args.request_id) or _receipt(args.request_id, claim=True)
        if result is None:
            print("KAKAO_SCROLL_RESULT_NOT_CONFIRMED")
            return 2
        print(result.encoded().decode("ascii"))
        return 0 if result.status in {"SCROLLED", "AT_VIEWPORT_BOUNDARY"} else 2
    except OperatorRefusal as error:
        print(str(error), file=sys.stderr)
    except (OSError, BrowserRuntimeError, ValidationError, ValueError, subprocess.SubprocessError):
        print("KAKAO_SCROLL_OPERATOR_NOT_CONFIRMED", file=sys.stderr)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
