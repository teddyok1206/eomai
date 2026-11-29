"""Observe or scroll one exact-channel list. A window is not coverage proof."""

import asyncio
import json
import re
from functools import lru_cache
from importlib.resources import files
from typing import Annotated, Literal, Protocol, Self

from eom_kakao_archive_contracts.auto_room_command import ProviderKey
from eom_kakao_archive_contracts.render import FrozenModel, sha256
from jsonschema import Draft202012Validator, ValidationError
from pydantic import Field, model_validator

from .manual_observation import PageLocation, download_page_path
from .profile import BrowserRuntimeError

_SCHEMA_SHA256 = "sha256:bec1d4eaa3f4170f849558a3ca43c3fbe540c44df9e8d266cd85b6a5fb1f05b8"
_CHANNEL_LIST = re.compile(r"/space/[A-Za-z0-9_-]{1,128}/channel/[A-Za-z0-9_-]{1,128}/chats")
_REFUSALS = frozenset({"CONTEXT", "LOADING", "DOM_LIMIT", "LAYOUT", "IDENTITY", "STALE"})
_OBSERVE_SECONDS = 1.5
_ScrollPixel = Annotated[int, Field(strict=True, ge=0, le=33554432)]
_ScrollHeight = Annotated[int, Field(strict=True, ge=1, le=33554432)]

# Only the row shape used by the exact single-room navigator is supported.
# No labels, link addresses, message text, click, keyboard or form operations.
_LIST_WINDOW = r"""async (request) => {
  const path = typeof request === 'string' ? request : request.path;
  if (window.top !== window || location.origin !== 'https://business.kakao.com' ||
      location.pathname !== path) return 'CONTEXT';
  if (!document.body || document.readyState === 'loading') return 'LOADING';
  const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_ELEMENT);
  for (let count = 0; walker.nextNode(); count++)
    if (count === 8192) return 'DOM_LIMIT';
  const rendered = node => node instanceof HTMLElement && node.isConnected &&
    !node.closest('[hidden],[inert],[aria-hidden="true"],[contenteditable],form') &&
    node.checkVisibility({visibilityProperty:true,opacityProperty:true});
  if (Array.from(document.querySelectorAll('.chat_popup')).some(rendered)) return 'LAYOUT';
  const lists = Array.from(document.querySelectorAll('.list_chat')).filter(rendered);
  if (lists.length !== 1) return 'LAYOUT';
  const list = lists[0];
  const keys = new Set();
  for (const row of list.querySelectorAll('li[data-chat-id]')) {
    if (!rendered(row)) continue;
    if (keys.size >= 512) return 'DOM_LIMIT';
    const key = row.getAttribute('data-chat-id');
    if (!/^[A-Za-z0-9_-]{1,128}$/.test(key) || keys.has(key)) return 'IDENTITY';
    const buttons = Array.from(row.querySelectorAll(':scope > button[type="button"]'))
      .filter(rendered);
    if (buttons.length !== 1 || buttons[0].getAttribute('data-chat-id') !== key ||
        buttons[0].disabled || buttons[0].form ||
        buttons[0].getAttribute('aria-disabled') === 'true')
      return 'IDENTITY';
    keys.add(key);
  }
  let scroller = document.scrollingElement;
  for (let node = list; node && node !== document.body; node = node.parentElement) {
    if (['auto', 'scroll'].includes(getComputedStyle(node).overflowY)) {
      scroller = node;
      break;
    }
  }
  if (!scroller || scroller.clientHeight <= 0) return 'LAYOUT';
  const view = {schema_version: 'kakao-room-list-window/1.0', room_keys: [...keys],
    scroll: {top: Math.max(0, Math.floor(scroller.scrollTop)),
      viewport_height: scroller.clientHeight, content_height: scroller.scrollHeight},
    loading_marked: Boolean(list.closest('[aria-busy="true"]') ||
      list.querySelector('[aria-busy="true"]'))};
  if (typeof request === 'string') return view;
  const {top, viewport_height, content_height} = view.scroll;
  const forward_limit = top + Math.max(1, Math.floor(viewport_height/2));
  const observed = request.before;
  if (view.loading_marked || observed.loading_marked ||
      observed.scroll.top !== top || observed.scroll.viewport_height !== viewport_height ||
      observed.scroll.content_height !== content_height ||
      observed.room_keys.length !== view.room_keys.length ||
      view.room_keys.some((key,index) => observed.room_keys[index] !== key) ||
      !Number.isInteger(request.top) || request.top <= top ||
      request.top > Math.min(content_height - viewport_height, forward_limit))
    return 'STALE';
  scroller.scrollTo({top:request.top,behavior:'instant'});
  // Flush the scroll event and the corresponding virtual list render before reading it.
  await new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)));
  return 'SCROLLED';
}"""


class RoomListPage(PageLocation, Protocol):
    async def evaluate(self, expression: str, arg: str | dict[str, object]) -> object: ...


class _Scroll(FrozenModel):
    top: _ScrollPixel
    viewport_height: _ScrollHeight
    content_height: _ScrollHeight


@lru_cache(maxsize=1)
def _validator() -> Draft202012Validator:
    raw = files(__package__).joinpath("schemas", "room-list-window-v1.schema.json").read_bytes()
    if sha256(raw) != _SCHEMA_SHA256:
        raise ValueError("KAKAO_ROSTER_WINDOW_SCHEMA_MISMATCH")
    schema = json.loads(raw)
    Draft202012Validator.check_schema(schema)
    return Draft202012Validator(schema)


class RoomListWindow(FrozenModel):
    schema_version: Literal["kakao-room-list-window/1.0"]
    room_keys: tuple[ProviderKey, ...] = Field(max_length=512, repr=False)
    scroll: _Scroll
    # False means marker absent, not confirmation that lazy loading is complete.
    loading_marked: bool = Field(strict=True)

    @model_validator(mode="after")
    def validate_schema(self) -> Self:
        _validator().validate(self.model_dump(mode="json"))
        return self


async def _evaluate(
    page: RoomListPage, channel_path: str, request: str | dict[str, object]
) -> object:
    if not _CHANNEL_LIST.fullmatch(channel_path) or download_page_path(page) != channel_path:
        raise BrowserRuntimeError("KAKAO_ROSTER_WINDOW_CONTEXT")
    original = page.url
    try:
        result = await asyncio.wait_for(page.evaluate(_LIST_WINDOW, request), _OBSERVE_SECONDS)
    except Exception:
        raise BrowserRuntimeError("KAKAO_ROSTER_WINDOW_UNAVAILABLE") from None
    if page.url != original:
        raise BrowserRuntimeError("KAKAO_ROSTER_WINDOW_CONTEXT")
    if isinstance(result, str) and result in _REFUSALS:
        raise BrowserRuntimeError(f"KAKAO_ROSTER_WINDOW_{result}")
    return result


async def observe_room_list(page: RoomListPage, *, channel_path: str) -> RoomListWindow:
    """Read against a preauthorized exact route; never selects a filter or opens a room."""
    result = await _evaluate(page, channel_path, channel_path)
    try:
        return RoomListWindow.model_validate(result)
    except (ValidationError, ValueError):
        raise BrowserRuntimeError("KAKAO_ROSTER_WINDOW_INVALID") from None


async def scroll_room_list(
    page: RoomListPage, *, channel_path: str, before: RoomListWindow, top: int
) -> None:
    """Move only the verified list scroller, one bounded step after an exact recheck."""
    metrics = before.scroll
    if type(top) is not int or not metrics.top < top <= min(
        metrics.content_height - metrics.viewport_height,
        metrics.top + max(1, metrics.viewport_height // 2),
    ):
        raise BrowserRuntimeError("KAKAO_ROSTER_WINDOW_STALE")
    result = await _evaluate(
        page,
        channel_path,
        {"path": channel_path, "before": before.model_dump(mode="json"), "top": top},
    )
    if result != "SCROLLED":
        raise BrowserRuntimeError("KAKAO_ROSTER_WINDOW_INVALID")
