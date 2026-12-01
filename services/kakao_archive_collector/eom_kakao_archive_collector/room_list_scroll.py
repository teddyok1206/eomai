"""One fenced MANUAL scroll on the observed unkeyed Kakao list; no roster identity."""

import asyncio
import json
from datetime import UTC, datetime, timedelta
from functools import lru_cache
from importlib.resources import files
from typing import Annotated, Final, Literal, Self, cast

from eom_kakao_archive_contracts.auto_room_command import ProviderKey
from eom_kakao_archive_contracts.kakao_remote import (
    BrowserRunId,
    Epoch,
    ProfileFence,
    ProfileId,
    UtcDatetime,
)
from eom_kakao_archive_contracts.render import FrozenModel, canonical_bytes, sha256
from jsonschema import Draft202012Validator, FormatChecker, ValidationError
from pydantic import Field, model_validator

from .manual_observation import download_page_path
from .room_list_observation import ROOM_LIST_CHANNEL_PATH, RoomListPage

SCROLL_ARM_VERSION: Final = "kakao-room-list-probe-arm/2.0"
SCROLL_ARM_MAX_AGE = timedelta(seconds=30)
_SCHEMA_SHA256 = "sha256:deafb8bf0ec29380ea219796c6800a5e236246156cf93550fcc495136c9173fd"
_STEP_SECONDS = 1.5
RoomListProbeId = Annotated[str, Field(pattern=r"^kakaorosterprobe_[0-9a-f]{32}$")]
_Digest = Annotated[str, Field(pattern=r"^sha256:[a-f0-9]{64}$")]
_Pixel = Annotated[int, Field(strict=True, ge=0, le=33554432)]
_Height = Annotated[int, Field(strict=True, ge=1, le=33554432)]
type ScrollReason = Literal[
    "LOADING",
    "LAYOUT",
    "CONTEXT",
    "DOM_LIMIT",
    "STALE",
    "UNAVAILABLE",
    "BUSY",
    "WITHDRAWN",
    "TAB_UNAVAILABLE",
    "NO_MOVEMENT",
]
type ScrollStatus = Literal[
    "CLAIMED",
    "SCROLLED",
    "AT_VIEWPORT_BOUNDARY",
    "REFUSED",
    "NOT_CONFIRMED",
]


@lru_cache(maxsize=1)
def _validator() -> Draft202012Validator:
    raw = files(__package__).joinpath("schemas/room-list-scroll-v1.schema.json").read_bytes()
    if sha256(raw) != _SCHEMA_SHA256:
        raise ValueError("KAKAO_ROSTER_SCROLL_SCHEMA_MISMATCH")
    schema = json.loads(raw)
    Draft202012Validator.check_schema(schema)
    return Draft202012Validator(schema, format_checker=FormatChecker())


def _document(raw: bytes) -> object:
    value = json.loads(raw)
    if canonical_bytes(value) != raw:
        raise ValueError("KAKAO_ROSTER_SCROLL_INVALID")
    return value


class RoomListScrollArm(FrozenModel):
    schema_version: Literal["kakao-room-list-probe-arm/2.0"]
    probe_id: RoomListProbeId
    action: Literal["SCROLL_ONCE"]
    profile_id: ProfileId
    browser_run_id: BrowserRunId
    fence_epoch: Epoch
    space_key: ProviderKey = Field(repr=False)
    channel_key: ProviderKey = Field(repr=False)
    created_at: UtcDatetime
    expires_at: UtcDatetime

    @model_validator(mode="after")
    def checked(self) -> Self:
        if not timedelta(0) < self.expires_at - self.created_at <= SCROLL_ARM_MAX_AGE:
            raise ValueError("KAKAO_ROSTER_SCROLL_INVALID")
        _validator().validate(self.model_dump(mode="json"))
        return self

    def encoded(self) -> bytes:
        return canonical_bytes(self.model_dump(mode="json"))

    @classmethod
    def decode(cls, raw: bytes) -> Self:
        return cls.model_validate(_document(raw))

    def allows(self, fence: ProfileFence, now: datetime) -> bool:
        return (
            fence.mode == "MANUAL"
            and (self.profile_id, self.browser_run_id, self.fence_epoch)
            == (fence.profile_id, fence.browser_run_id, fence.fence_epoch)
            and self.created_at <= now < self.expires_at
        )

    @property
    def path(self) -> str:
        return f"/space/{self.space_key}/channel/{self.channel_key}/chats"


class ScrollViewport(FrozenModel):
    top: _Pixel
    viewport_height: _Height
    content_height: _Height
    rendered_rows: int = Field(strict=True, ge=2, le=512)

    @model_validator(mode="after")
    def bounded(self) -> Self:
        if not 0 <= self.top <= self.content_height - self.viewport_height:
            raise ValueError("KAKAO_ROSTER_SCROLL_INVALID")
        return self

    @property
    def next_top(self) -> int:
        return min(self.content_height - self.viewport_height, self.top + self.viewport_height // 2)


class RoomListScrollReceipt(FrozenModel):
    schema_version: Literal["kakao-room-list-scroll-receipt/1.0"]
    probe_id: RoomListProbeId
    command_sha256: _Digest
    observed_at: UtcDatetime
    status: ScrollStatus
    reason: ScrollReason | None
    before: ScrollViewport | None
    after: ScrollViewport | None

    @model_validator(mode="after")
    def checked(self) -> Self:
        before, after = self.before, self.after
        match self.status:
            case "SCROLLED":
                valid = (
                    self.reason is None
                    and before is not None
                    and after is not None
                    and before.top < after.top <= before.next_top
                )
            case "AT_VIEWPORT_BOUNDARY":
                valid = (
                    self.reason is None
                    and before is not None
                    and before.next_top == before.top
                    and after is None
                )
            case "REFUSED":
                valid = self.reason is not None and after is None
            case "NOT_CONFIRMED":
                valid = self.reason is not None and before is not None
            case _:
                valid = self.reason is None and before is None and after is None
        if not valid:
            raise ValueError("KAKAO_ROSTER_SCROLL_INVALID")
        _validator().validate(self.model_dump(mode="json"))
        return self

    @classmethod
    def decode(cls, raw: bytes) -> Self:
        return cls.model_validate(_document(raw))

    def encoded(self) -> bytes:
        return canonical_bytes(self.model_dump(mode="json"))


def scroll_receipt(
    arm: RoomListScrollArm,
    status: ScrollStatus,
    *,
    reason: ScrollReason | None = None,
    before: ScrollViewport | None = None,
    after: ScrollViewport | None = None,
) -> RoomListScrollReceipt:
    return RoomListScrollReceipt(
        schema_version="kakao-room-list-scroll-receipt/1.0",
        probe_id=arm.probe_id,
        command_sha256=sha256(arm.encoded()),
        observed_at=datetime.now(UTC),
        status=status,
        reason=reason,
        before=before,
        after=after,
    )


class ListScrollRefusal(RuntimeError):
    def __init__(self, reason: ScrollReason) -> None:
        super().__init__(reason)
        self.reason = reason


# Both phases run in the same exact visible page. Only the off-screen roster's
# scroll container moves; arbitrary selectors or viewer commands never enter here.
_VIEWPORT = r"""async ({ path, url, before, top }) => {
  const context = () => window.top === window && location.origin === 'https://business.kakao.com'
    && location.pathname === path && location.href === url
    && document.visibilityState === 'visible';
  if (!context()) return 'CONTEXT';
  if (!document.body || document.readyState === 'loading') return 'LOADING';
  const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_ELEMENT);
  for (let count = 0; walker.nextNode(); count++) if (count === 8192) return 'DOM_LIMIT';
  const hidden = '[hidden],[inert],[aria-hidden="true"],[contenteditable],form';
  const rendered = node => node instanceof HTMLElement && node.isConnected && !node.closest(hidden)
    && node.checkVisibility({visibilityProperty:true,opacityProperty:true});
  const within = box => box.right > 0 && box.left < innerWidth
    && box.bottom > 0 && box.top < innerHeight;
  const popup = () => Array.from(document.querySelectorAll(
      '.chat_popup,dialog[open],[role="dialog"],[role="alertdialog"]'
    )).some(node => rendered(node) && within(node.getBoundingClientRect()));
  const excluded = 'nav,[role="navigation"],dialog,[role="dialog"],[role="alertdialog"]';
  const term = (node, word) => Array.from(node.classList).slice(0,12).some(value =>
    value.length <= 96 && value.replace(/([a-z])([A-Z])/g,'$1-$2')
      .toUpperCase().split(/[^A-Z]+/).includes(word));
  const grids = Array.from(document.querySelectorAll('div[role="grid"]'));
  const heading = [];
  for (const node of document.querySelectorAll('h1,h2,h3,h4,[role="heading"],strong,span,p,div')) {
    const direct = node.childNodes.length === 1 && node.firstChild.nodeType === Node.TEXT_NODE
      ? node.firstChild.data : '';
    const label = node.getAttribute('aria-label') ?? direct;
    if (label.length > 32 || !rendered(node) || node.closest(excluded)) continue;
    if (!['채팅목록','전체채팅목록'].includes(label.trim().replace(/\s+/g,''))) continue;
    const box = node.getBoundingClientRect();
    if (within(box)) heading.push(box);
    if (heading.length > 16) return 'LAYOUT';
  }
  if (!heading.length || !grids.length || grids.length > 4 || popup()) return 'LAYOUT';
  const candidates = [];
  for (const node of grids) {
    if (!rendered(node) || node.closest(excluded) || !term(node,'LIST') ||
        !['auto','scroll'].includes(getComputedStyle(node).overflowY)) continue;
    const box = node.getBoundingClientRect();
    if (box.width < 96 || box.height < 48 || !within(box) || !heading.some(mark =>
      box.right > mark.left && box.left < mark.right &&
      mark.bottom >= box.top - Math.min(240,box.height) &&
      mark.bottom <= box.top + Math.min(160,box.height / 2))) continue;
    const parents = Array.from(node.querySelectorAll('div[role="row"]'));
    if (parents.length > 64) return 'LAYOUT';
    const groups = parents.filter(parent => rendered(parent) && term(parent,'SCROLL') &&
      parent.closest('div[role="grid"]') === node);
    if (groups.length > 1) return 'LAYOUT';
    if (groups.length === 1) candidates.push({node, rows:groups[0]});
  }
  if (candidates.length !== 1) return 'LAYOUT';
  const {node, rows} = candidates[0];
  const snapshot = () => {
    if (!context()) return 'CONTEXT';
    if (!rendered(node) || !rendered(rows) || !node.contains(rows) || popup()) return 'LAYOUT';
    let previous = -Infinity, rendered_rows = 0;
    for (const row of rows.children) {
      if (row.tagName !== 'LI' || row.getAttribute('role') !== null || !rendered(row)) continue;
      const box = row.getBoundingClientRect();
      if (box.width < Math.max(72,rows.clientWidth * .55) || box.height < 12) continue;
      if (box.top <= previous + 2 || ++rendered_rows > 512) return 'LAYOUT';
      previous = box.top;
    }
    if (rendered_rows < 2) return 'LAYOUT';
    return {top:Math.floor(node.scrollTop), viewport_height:node.clientHeight,
      content_height:node.scrollHeight, rendered_rows};
  };
  if (node.closest('[aria-busy="true"]') ||
      Array.from(node.querySelectorAll('[aria-busy="true"]')).some(rendered)) return 'LOADING';
  const current = snapshot();
  if (typeof current === 'string' || before === null) return current;
  if (Object.keys(current).some(key => current[key] !== before[key]) ||
      !Number.isInteger(top) || top <= current.top ||
      top > Math.min(current.content_height-current.viewport_height,
        current.top+Math.floor(current.viewport_height/2))) return 'STALE';
  node.scrollTo({top,behavior:'instant'});
  await new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)));
  return snapshot();
}"""
_REASONS = frozenset({"LOADING", "LAYOUT", "CONTEXT", "DOM_LIMIT", "STALE"})


async def viewport_step(
    page: RoomListPage,
    *,
    channel_path: str,
    expected_url: str,
    before: ScrollViewport | None = None,
) -> ScrollViewport:
    if (
        not ROOM_LIST_CHANNEL_PATH.fullmatch(channel_path)
        or download_page_path(page) != channel_path
        or page.url != expected_url
    ):
        raise ListScrollRefusal("CONTEXT")
    try:
        result = await asyncio.wait_for(
            page.evaluate(
                _VIEWPORT,
                {
                    "path": channel_path,
                    "url": expected_url,
                    "before": before.model_dump(mode="json") if before is not None else None,
                    "top": before.next_top if before is not None else None,
                },
            ),
            _STEP_SECONDS,
        )
    except Exception:
        raise ListScrollRefusal("UNAVAILABLE") from None
    if page.url != expected_url:
        raise ListScrollRefusal("CONTEXT")
    if isinstance(result, str) and result in _REASONS:
        raise ListScrollRefusal(cast(ScrollReason, result))
    try:
        return ScrollViewport.model_validate(result)
    except (ValidationError, ValueError):
        raise ListScrollRefusal("UNAVAILABLE") from None
