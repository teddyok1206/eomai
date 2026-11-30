"""Observe or scroll one exact-channel list. A window is not coverage proof."""

import asyncio
import json
import re
from enum import StrEnum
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
_RowPosition = Annotated[int, Field(strict=True, ge=1, le=50000)]
type _ControlClue = Literal[
    "IN_PROGRESS",
    "UNREAD",
    "UNANSWERED",
    "ANSWERED",
    "COMPLETED",
    "LABEL",
    "ASSIGNEE",
    "PERIOD",
    "PREVIOUS_PAGE",
    "NEXT_PAGE",
]


class RoomListLayoutIssue(StrEnum):
    """Fixed probe-only reasons, not claims about what a person sees."""

    POPUP_MARKER_RENDERED = "POPUP_MARKER_RENDERED"
    LIST_MARKER_MISSING = "LIST_MARKER_MISSING"
    LIST_MARKER_NOT_RENDERED = "LIST_MARKER_NOT_RENDERED"
    LIST_MARKER_MULTIPLE_RENDERED = "LIST_MARKER_MULTIPLE_RENDERED"
    SCROLL_VIEWPORT_UNAVAILABLE = "SCROLL_VIEWPORT_UNAVAILABLE"


# Only the row shape used by the exact single-room navigator is supported.
# No link addresses, message text, click, keyboard or form operations.
# Diagnostics compare fixed UI labels locally and return only the enum, never the text.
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
  const diagnostic = typeof request !== 'string' && request.mode === 'diagnostic';
  const layoutError = issue => diagnostic ? issue : 'LAYOUT';
  if (Array.from(document.querySelectorAll('.chat_popup')).some(rendered))
    return layoutError('POPUP_MARKER_RENDERED');
  const markers = Array.from(document.querySelectorAll('.list_chat'));
  const lists = markers.filter(rendered);
  if (lists.length === 0)
    return layoutError(markers.length ? 'LIST_MARKER_NOT_RENDERED' : 'LIST_MARKER_MISSING');
  if (lists.length > 1) return layoutError('LIST_MARKER_MULTIPLE_RENDERED');
  const list = lists[0];
  const diagnosticRows = diagnostic ? [] : null;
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
    diagnosticRows?.push(row);
  }
  let scroller = document.scrollingElement;
  for (let node = list; node && node !== document.body; node = node.parentElement) {
    if (['auto', 'scroll'].includes(getComputedStyle(node).overflowY)) {
      scroller = node;
      break;
    }
  }
  if (!scroller || scroller.clientHeight <= 0) return layoutError('SCROLL_VIEWPORT_UNAVAILABLE');
  const view = {schema_version: 'kakao-room-list-window/1.0', room_keys: [...keys],
    scroll: {top: Math.max(0, Math.floor(scroller.scrollTop)),
      viewport_height: scroller.clientHeight, content_height: scroller.scrollHeight},
    loading_marked: Boolean(list.closest('[aria-busy="true"]') ||
      list.querySelector('[aria-busy="true"]'))};
  if (typeof request === 'string') return view;
  if (diagnosticRows !== null) {
    const controlLabels = new Map([
      ['진행 중 상담','IN_PROGRESS'], ['읽지 않은 상담','UNREAD'],
      ['답변하지 않은 상담','UNANSWERED'], ['답변한 상담','ANSWERED'],
      ['완료된 상담','COMPLETED'], ['채팅방 라벨','LABEL'],
      ['채팅 담당자','ASSIGNEE'], ['담당자','ASSIGNEE'], ['기간','PERIOD'],
      ['이전 페이지','PREVIOUS_PAGE'], ['다음 페이지','NEXT_PAGE'],
    ]);
    const knownLabel = node => {
      let label = node.getAttribute('aria-label');
      if (label === null) {
        label = '';
        for (const part of node.childNodes) {
          const text = part.nodeType === Node.TEXT_NODE ? part.data :
            (part instanceof HTMLElement && part.matches('span,strong') &&
              part.childNodes.length === 1 && part.firstChild.nodeType === Node.TEXT_NODE ?
                part.firstChild.data : '');
          if (label.length + text.length > 48) return undefined;
          label += text;
        }
      }
      return label.length <= 48 ? controlLabels.get(label.trim().replace(/\s+/g,' ')) : undefined;
    };
    const visible = new Set(), marked = new Set();
    const controls = 'button,[role="combobox"],[role="option"],[role="tab"],[role="radio"],' +
      '[role="menuitemradio"],[role="menuitemcheckbox"],[role="menuitem"],a[aria-label]';
    const outsideScope = '.list_chat,.chat_popup,li[data-chat-id],dialog,' +
      '[role="dialog"],[role="alertdialog"]';
    for (const node of document.querySelectorAll(controls)) {
      if (node.closest(outsideScope) || !rendered(node)) continue;
      const label = knownLabel(node);
      if (label === undefined) continue;
      visible.add(label);
      const state = ['aria-checked','aria-selected','aria-pressed'];
      if (state.some(x => node.getAttribute(x) === 'true')) marked.add(label);
    }
    const list_announcement_marked = Array.from(list.querySelectorAll(
      '[role="status"],[aria-live="polite"],[aria-live="assertive"]'
    )).some(node => !node.closest('li[data-chat-id]') && rendered(node));
    const positive = value => /^[1-9][0-9]{0,4}$/.test(value) ? Number(value) : 0;
    let advertised_rows = null;
    for (const row of diagnosticRows) {
      const position = positive(row.getAttribute('aria-posinset'));
      const size = positive(row.getAttribute('aria-setsize'));
      if (!position || position > size || size > 50000 ||
          (advertised_rows && (size !== advertised_rows.size ||
            position !== advertised_rows.last + 1))) {
        advertised_rows = null;
        break;
      }
      if (advertised_rows) advertised_rows.last = position;
      else advertised_rows = {first:position,last:position,size};
    }
    return {window:view, clues:{visible_controls:[...visible].sort(),
      marked_controls:[...marked].sort(), list_announcement_marked, advertised_rows}};
  }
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


class _AdvertisedRows(FrozenModel):
    first: _RowPosition
    last: _RowPosition
    size: _RowPosition

    @model_validator(mode="after")
    def ordered(self) -> Self:
        if not self.first <= self.last <= self.size:
            raise ValueError("KAKAO_ROSTER_WINDOW_INVALID")
        return self


class RoomListClues(FrozenModel):
    visible_controls: tuple[_ControlClue, ...] = Field(max_length=10)
    marked_controls: tuple[_ControlClue, ...] = Field(max_length=10)
    list_announcement_marked: bool = Field(strict=True)
    advertised_rows: _AdvertisedRows | None

    @model_validator(mode="after")
    def consistent_controls(self) -> Self:
        visible, marked = set(self.visible_controls), set(self.marked_controls)
        if (
            len(visible) != len(self.visible_controls)
            or len(marked) != len(self.marked_controls)
            or not marked <= visible
        ):
            raise ValueError("KAKAO_ROSTER_WINDOW_INVALID")
        return self


class RoomListProbeView(FrozenModel):
    window: RoomListWindow
    clues: RoomListClues

    @model_validator(mode="after")
    def covers_window(self) -> Self:
        advertised = self.clues.advertised_rows
        if advertised is not None and advertised.last - advertised.first + 1 != len(
            self.window.room_keys
        ):
            raise ValueError("KAKAO_ROSTER_WINDOW_INVALID")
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
    diagnostic = isinstance(request, dict) and request.get("mode") == "diagnostic"
    if isinstance(result, str) and (
        result in _REFUSALS or (diagnostic and result in RoomListLayoutIssue)
    ):
        raise BrowserRuntimeError(f"KAKAO_ROSTER_WINDOW_{result}")
    return result


async def observe_room_list(page: RoomListPage, *, channel_path: str) -> RoomListWindow:
    """Read against a preauthorized exact route; never selects a filter or opens a room."""
    result = await _evaluate(page, channel_path, channel_path)
    try:
        return RoomListWindow.model_validate(result)
    except (ValidationError, ValueError):
        raise BrowserRuntimeError("KAKAO_ROSTER_WINDOW_INVALID") from None


async def observe_room_list_for_probe(
    page: RoomListPage, *, channel_path: str
) -> RoomListProbeView:
    result = await _evaluate(page, channel_path, {"path": channel_path, "mode": "diagnostic"})
    try:
        return RoomListProbeView.model_validate(result)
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
