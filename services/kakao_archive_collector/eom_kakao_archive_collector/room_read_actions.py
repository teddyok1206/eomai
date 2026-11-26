"""Closed read-side actions for an already opened and independently pinned Kakao room."""

import asyncio
import re
from contextlib import suppress
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Protocol

from .photo_control_probe import PhotoControlSample, PhotoObserver
from .profile import BrowserRuntimeError

_KEY = re.compile(r"[A-Za-z0-9_-]{1,128}")
_IMAGE = re.compile(
    r"/api/profiles/[A-Za-z0-9_-]{1,128}/chats/[A-Za-z0-9_-]{1,128}/"
    r"[A-Za-z0-9_-]{1,128}/[A-Za-z0-9_-]{1,128}/image"
)
_ACTION_SECONDS = 2.0
_SHA256_HEX = re.compile(r"[0-9a-f]{64}")
_GUARD_REFUSALS = frozenset(
    {
        "PAGE_CONTEXT",
        "ROOM_CONTEXT",
        "ROOM_EVIDENCE",
        "DOM_LIMIT",
        "MENU_STATE",
        "CONTROL_NOT_FOUND",
        "CONTROL_DISABLED",
        "CONTROL_OBSCURED",
        "PHOTO_PREVIEW_UNAVAILABLE",
        "PHOTO_CONTROL_STILL_HIDDEN",
    }
)


class RoomReadAction(StrEnum):
    OPEN_EXPORT_MENU = "OPEN_EXPORT_MENU"
    CLOSE_EXPORT_MENU = "CLOSE_EXPORT_MENU"
    CLOSE_EXPORT_BACKDROP = "CLOSE_EXPORT_BACKDROP"
    EXPORT_CSV = "EXPORT_CSV"
    OBSERVE_IMAGE = "OBSERVE_IMAGE"
    PREPARE_IMAGE = "PREPARE_IMAGE"
    DOWNLOAD_IMAGE = "DOWNLOAD_IMAGE"


class PhotoQueryVariant(StrEnum):
    STRIPPED = "STRIPPED"
    ORIGINAL = "ORIGINAL"


_PHOTO_ACTIONS = frozenset(
    {RoomReadAction.OBSERVE_IMAGE, RoomReadAction.PREPARE_IMAGE, RoomReadAction.DOWNLOAD_IMAGE}
)


class RoomActionPage(Protocol):
    async def evaluate(self, expression: str, arg: object) -> object: ...


class RoomReadActionRefused(BrowserRuntimeError):
    """The fixed evaluator explicitly returned before it clicked."""

    def __init__(self, code: str, *, guard: str | None = None) -> None:
        super().__init__(code)
        self.guard = guard if guard in _GUARD_REFUSALS else None
        self.guard_code = f"KAKAO_GUARD_{self.guard}" if self.guard else None


@dataclass(frozen=True, slots=True)
class RoomReadActivation:
    triggered: bool
    photo_url_digests: frozenset[str] = field(default_factory=frozenset, repr=False)
    photo_hover: tuple[float, float] | None = field(default=None, repr=False)
    query_trial_hashes: tuple[str, str] | None = field(default=None, repr=False)
    photo_request_digest: str | None = field(default=None, repr=False)


# Provider structure actually observed on a real popup. There is no click by a
# free-form selector, label, point, href or script supplied by a caller.
_ROOM_ACTION = r"""async ({action, channel, room, image, expectedPath, queryTrial}, counts) => {
  if (location.origin !== 'https://business.kakao.com' || !document.body ||
      window.top !== window || document.designMode === 'on' ||
      (expectedPath != null && location.pathname !== expectedPath)) return 'PAGE_CONTEXT';
  const route = /^\/space\/[A-Za-z0-9_-]{1,128}\/channel\/([A-Za-z0-9_-]{1,128})\/chats(?:\/|$)/;
  if (route.exec(location.pathname)?.[1] !== channel) return 'ROOM_CONTEXT';

  const rendered = node => node instanceof HTMLElement && node.isConnected &&
    !node.closest('[hidden],[inert],[aria-hidden="true"],[contenteditable],form') &&
    node.checkVisibility({visibilityProperty:true});
  const visible = node => rendered(node) &&
    node.checkVisibility({visibilityProperty:true, opacityProperty:true});
  const unique = (root, selector) => {
    const matches = Array.from(root.querySelectorAll(selector)).filter(visible);
    return matches.length === 1 ? matches[0] : null;
  };
  const popup = unique(document, '.chat_popup');
  if (!popup) return 'ROOM_CONTEXT';
  const walker = document.createTreeWalker(popup, NodeFilter.SHOW_ELEMENT);
  for (let count = 0; walker.nextNode(); count++)
    if (count === 8192) return 'DOM_LIMIT';
  const shownRoom = popup.getAttribute('data-chat-id');
  if (shownRoom !== null && shownRoom !== room) return 'ROOM_CONTEXT';
  const key = /^[A-Za-z0-9_-]{1,128}$/;
  const photoAction = ['DOWNLOAD_IMAGE', 'PREPARE_IMAGE', 'OBSERVE_IMAGE'].includes(action);
  const links = [];
  let verifiedLinks = 0;
  let matchingPhotoPaths = 0;
  for (const link of popup.querySelectorAll('.item_chat .set_chat a.btn_save')) {
    const isRendered = rendered(link);
    if (!isRendered && !photoAction) continue;
    const bubble = link.closest('.set_chat');
    if (isRendered && (!bubble || bubble.closest('.chat_popup') !== popup)) return 'ROOM_CONTEXT';
    let url;
    try { url = new URL(link.href); } catch { continue; }
    const exact = photoAction && url.pathname === image &&
      url.origin === location.origin && !url.username && !url.password;
    const hasFragment = url.href.includes('#');
    if (exact) matchingPhotoPaths++;
    if (counts && exact) {
      counts.exact_path++;
      if (url.search) counts.query++;
      if (hasFragment) counts.fragment++;
      if (isRendered) {
        counts.rendered++;
        if (!url.search && !hasFragment) counts.plain_rendered++;
      }
    }
    if (!isRendered) continue; // Observation never makes an otherwise ignored link eligible.
    const segments = url.pathname.slice(1).split('/');
    const [api, profiles, sourceChannel, chats, sourceRoom, message, file, kind] = segments;
    if (segments.length !== 8 || api !== 'api' || profiles !== 'profiles' ||
        chats !== 'chats' || kind !== 'image' || !key.test(message) || !key.test(file) ||
        url.origin !== location.origin || url.username || url.password) continue;
    if (sourceChannel !== channel || sourceRoom !== room) return 'ROOM_CONTEXT';
    // The room witness is a typed path in the rendered bubble, not whether its
    // download button happens to be transparent while the mouse is away.
    verifiedLinks++;
    if (exact && (!queryTrial || url.search) && url.href.length <= 8192 && !hasFragment &&
        !bubble.querySelector('.box_package, .link_pic_temp') &&
        bubble.querySelectorAll('a.link_pic').length === 1 &&
        bubble.querySelectorAll('a.btn_save').length === 1 &&
        bubble.querySelectorAll('a.link_pic img.thumb_g').length === 1) {
      links.push({link, href:url.href, preview:bubble.querySelector('a.link_pic')});
      // The versioned probe retains its original query-free comparison counters.
      if (counts && !url.search) {
        counts.qualified++;
        if (visible(link)) counts.visible++;
      }
    }
  }
  if (!verifiedLinks && shownRoom === null) return 'ROOM_EVIDENCE';
  const menus = () => Array.from(document.querySelectorAll('.menu_side_type2')).filter(visible);
  const exportButton = menu => {
    const section = unique(menu, '.inner_menu .info_chat .wrap_write.wrap_down');
    if (!section) return null;
    const title = unique(section, ':scope > strong.tit_set');
    const button = unique(section, ':scope > button.btn_g_m.btn_save');
    return title?.textContent.trim() === '대화 내보내기' &&
      button?.textContent.trim() === '내 PC 저장' ? button : null;
  };
  const headerMenu = () => unique(popup,
    '.popup_head .area_util button.btn_tooltip.btn_util.btn_menu');
  const allMenus = menus();
  if (counts) counts.open_menus = allMenus.length;
  const hitCenter = node => {
    const box = node.getBoundingClientRect();
    if (!box.width || !box.height) return null;
    const x = box.left + box.width/2, y = box.top + box.height/2;
    const hit = document.elementFromPoint(x, y);
    return hit && node.contains(hit) ? [x, y] : null;
  };
  const backdropClose = action === 'CLOSE_EXPORT_BACKDROP';
  const closing = action === 'CLOSE_EXPORT_MENU' || backdropClose;
  let target = null;
  let photoHref = null;
  if (action === 'OPEN_EXPORT_MENU') {
    if (allMenus.length === 1 && exportButton(allMenus[0])) return 'ALREADY_OPEN';
    if (allMenus.length !== 0) return 'MENU_STATE';
    target = headerMenu();
  } else if (closing) {
    if (!allMenus.length) return 'ALREADY_CLOSED';
    if (allMenus.length !== 1 || !exportButton(allMenus[0])) return 'MENU_STATE';
    target = headerMenu();
    if (backdropClose) {
      const dim = unique(document, 'div.dimmed_layer');
      if (!dim || dim.nextElementSibling !== allMenus[0] ||
          dim.childElementCount !== 0 || dim.textContent.trim()) return 'CONTROL_NOT_FOUND';
      target = dim;
    }
  } else if (action === 'EXPORT_CSV') {
    if (allMenus.length !== 1) return 'MENU_STATE';
    target = exportButton(allMenus[0]);
  } else if (photoAction) {
    if (allMenus.length !== 0) return 'MENU_STATE';
    if (links.length !== 1 || matchingPhotoPaths !== 1) return 'CONTROL_NOT_FOUND';
    const photo = links[0];
    if (action === 'OBSERVE_IMAGE') {
      const {link, preview} = photo;
      if (counts) counts.thumbnail_hit = visible(preview) && Boolean(hitCenter(preview));
      return visible(link) ? 'PHOTO_READY' : 'PHOTO_HIDDEN';
    }
    if (action === 'PREPARE_IMAGE') {
      if (visible(photo.link)) return 'PHOTO_READY';
      const preview = photo.preview;
      if (!visible(preview)) {
        if (counts) counts.thumbnail_hit = false;
        return 'PHOTO_PREVIEW_UNAVAILABLE';
      }
      preview.scrollIntoView({block:'center', inline:'nearest', behavior:'instant'});
      const point = hitCenter(preview);
      const hit = visible(preview) && Boolean(point);
      if (counts) counts.thumbnail_hit = hit;
      if (!hit) return 'PHOTO_PREVIEW_UNAVAILABLE';
      return ['PHOTO_HOVER', ...point];
    }
    target = photo.link;
    photoHref = photo.href;
  } else return 'UNAVAILABLE';

  if (!visible(target)) return 'CONTROL_NOT_FOUND';
  if (target.getAttribute('aria-disabled') === 'true' ||
      (target instanceof HTMLButtonElement &&
       (target.disabled || target.form || target.type === 'reset')))
    return 'CONTROL_DISABLED';
  // Keep the photo preview under the pointer if the revealed control is already reachable.
  if (!backdropClose && !(photoAction && hitCenter(target)))
    target.scrollIntoView({block:'center', inline:'nearest', behavior:'instant'});
  const box = target.getBoundingClientRect();
  if (!box.width || !box.height || !visible(target)) return 'CONTROL_OBSCURED';
  if (backdropClose) {
    const panel = allMenus[0].getBoundingClientRect();
    const l = Math.max(0, box.left), t = Math.max(0, box.top);
    const r = Math.min(window.innerWidth, box.right), b = Math.min(window.innerHeight, box.bottom);
    // Check exposed strips around the drawer. These points only prove the element
    // is unobstructed; nothing sends a coordinate click.
    const strips = [[l, t, Math.min(r, panel.left), b], [Math.max(l, panel.right), t, r, b],
      [l, t, r, Math.min(b, panel.top)], [l, Math.max(t, panel.bottom), r, b]];
    if (!strips.some(([x1,y1,x2,y2]) => x2 > x1 && y2 > y1 &&
        document.elementFromPoint((x1+x2)/2, (y1+y2)/2) === target)) return 'CONTROL_OBSCURED';
  } else if (!hitCenter(target)) return 'CONTROL_OBSCURED';
  if (photoHref !== null && target.href !== photoHref) return 'CONTROL_NOT_FOUND';
  const photoUrls = () => {
    if (action !== 'DOWNLOAD_IMAGE' || !globalThis.crypto?.subtle) return [];
    const selected = target.closest('.set_chat')?.querySelector('a.link_pic');
    if (!selected || !visible(selected)) return [];
    const candidates = Array.from(
      popup.querySelectorAll('.item_chat a.link_pic, .item_chat a.link_pic_temp'));
    if (candidates.length > 64 || !candidates.includes(selected)) return [];
    const clean = value => {
      if (!value || value.length > 8192) return null;
      try {
        const url = new URL(value);
        return url.origin === 'https://k.kakaocdn.net' &&
          !url.username && !url.password && !url.hash ? url.href : null;
      } catch { return null; }
    };
    const urls = new Set(), usedElsewhere = new Set();
    for (const preview of candidates) {
      const images = preview.querySelectorAll('img');
      if (images.length > 16 || (preview === selected && images.length !== 1)) return [];
      const seen = preview === selected ? urls : usedElsewhere;
      const fields = [preview.hasAttribute('href') && preview.href,
        ...Array.from(images, node => node.currentSrc)];
      if (preview !== selected) fields.push(...Array.from(images, node => node.src));
      for (const field of fields) {
        const value = clean(field);
        if (value) seen.add(value);
      }
    }
    return [...urls].filter(url => !usedElsewhere.has(url));
  };
  const hashUrls = urls => {
    const encoder = new TextEncoder();
    return Promise.all(urls.map(async url => {
      const hash = await crypto.subtle.digest('SHA-256', encoder.encode(url));
      return Array.from(new Uint8Array(hash), n => n.toString(16).padStart(2, '0')).join('');
    }));
  };
  if (queryTrial) {
    if (action !== 'DOWNLOAD_IMAGE' || !globalThis.crypto?.subtle) return 'UNAVAILABLE';
    const attribute = target.getAttribute('href');
    const original = photoHref;
    const requested = new URL(original);
    if (queryTrial === 'STRIPPED') requested.search = '';
    // Test only the verified anchor, in the same synchronous guard/click. If a
    // page handler ignores href, the actual request proof will reject the trial.
    if (queryTrial === 'STRIPPED') target.setAttribute('href', requested.href);
    try { target.click(); }
    finally {
      if (queryTrial === 'STRIPPED' && target.getAttribute('href') === requested.href)
        target.setAttribute('href', attribute);
    }
    return ['PHOTO_QUERY_CLICK', ...await hashUrls([original, requested.href])];
  }
  // Keep provider options intact. For a query-bearing anchor, bind the observed
  // initial request to the entire address, not just its shared photo path.
  const requested = photoHref !== null && new URL(photoHref).search ? photoHref : null;
  if (requested !== null && !globalThis.crypto?.subtle) return 'UNAVAILABLE';
  const observed = photoUrls();
  const path = location.pathname;
  // Select and activate the same DOM node atomically; no mouse coordinate fallback.
  target.click();
  if (closing) {
    for (let attempt=0; attempt<12; attempt++) {
      if (location.pathname !== path || !popup.isConnected) return 'MENU_CONTEXT_CHANGED';
      if (!menus().length) return 'TRIGGERED';
      await new Promise(resolve => setTimeout(resolve, 25));
    }
    return 'MENU_STILL_OPEN';
  }
  if (requested !== null) {
    return ['PHOTO_CLICK_WITH_QUERY', ...await hashUrls([requested, ...observed])];
  }
  if (observed.length) {
    try {
      return await hashUrls(observed);
    } catch { return 'TRIGGERED'; }
  }
  return 'TRIGGERED';
}"""


ROOM_READ_EXPRESSION = (
    r"""async args => {
  const counts = args.observePhoto ? {exact_path:0, rendered:0, query:0, fragment:0,
    plain_rendered:0, qualified:0, visible:0, open_menus:null, thumbnail_hit:null} : null;
  const result = await ("""
    + _ROOM_ACTION
    + r""")(args, counts);
  return counts === null ? result : {result, counts};
}"""
)


def _record_photo_check(response: object, observer: PhotoObserver) -> object:
    if not isinstance(response, dict) or set(response) != {"result", "counts"}:
        # Missing the authoritative action result is not proof that a click didn't happen.
        raise BrowserRuntimeError("KAKAO_ROOM_READ_ACTION_UNCERTAIN")
    result, counts = response["result"], response["counts"]
    if isinstance(counts, dict) and "decision" not in counts:
        decision = result if isinstance(result, str) else None
        if isinstance(result, list) and result:
            if result[0] == "PHOTO_HOVER":
                decision = "PHOTO_HOVER"
            elif result[0] == "PHOTO_CLICK_WITH_QUERY" or (
                len(result) <= 2
                and all(isinstance(value, str) and _SHA256_HEX.fullmatch(value) for value in result)
            ):
                decision = "TRIGGERED"
        try:
            sample = PhotoControlSample.model_validate(counts | {"decision": decision})
        except ValueError:
            pass  # Only the diagnostic is absent. Do not reinterpret a known action outcome.
        else:
            with suppress(OSError, ValueError):
                observer(sample)
    return result


async def activate_room_read_action(
    page: RoomActionPage,
    action: RoomReadAction,
    *,
    channel_key: str,
    room_key: str,
    image_path: str | None = None,
    expected_path: str | None = None,
    photo_observer: PhotoObserver | None = None,
    query_trial: PhotoQueryVariant | None = None,
) -> RoomReadActivation:
    """Run one fixed interaction and return ephemeral selected-photo evidence."""
    if (
        not isinstance(action, RoomReadAction)
        or not isinstance(channel_key, str)
        or not isinstance(room_key, str)
        or _KEY.fullmatch(channel_key) is None
        or _KEY.fullmatch(room_key) is None
        or (action in _PHOTO_ACTIONS) != (image_path is not None)
        or (photo_observer is not None and action not in _PHOTO_ACTIONS)
        or (
            query_trial is not None
            and (
                not isinstance(query_trial, PhotoQueryVariant)
                or action not in {RoomReadAction.PREPARE_IMAGE, RoomReadAction.DOWNLOAD_IMAGE}
                or photo_observer is not None
            )
        )
        or (
            image_path is not None
            and (not isinstance(image_path, str) or _IMAGE.fullmatch(image_path) is None)
        )
    ):
        raise BrowserRuntimeError("KAKAO_ROOM_READ_ACTION_INVALID")
    arguments: dict[str, object] = {
        "action": action.value,
        "channel": channel_key,
        "room": room_key,
        "image": image_path,
    }
    if expected_path is not None:
        arguments["expectedPath"] = expected_path
    if photo_observer is not None:
        arguments["observePhoto"] = True
    if query_trial is not None:
        arguments["queryTrial"] = query_trial.value
    try:
        response = await asyncio.wait_for(
            page.evaluate(
                ROOM_READ_EXPRESSION,
                arguments,
            ),
            timeout=_ACTION_SECONDS,
        )
    except Exception:
        # The remote evaluation may have reached the click before transport failure.
        raise BrowserRuntimeError("KAKAO_ROOM_READ_ACTION_UNCERTAIN") from None
    if photo_observer is not None:
        response = _record_photo_check(response, photo_observer)
    if action is RoomReadAction.OBSERVE_IMAGE and response in ("PHOTO_READY", "PHOTO_HIDDEN"):
        return RoomReadActivation(False)
    if response == "TRIGGERED" and action not in {
        RoomReadAction.PREPARE_IMAGE,
        RoomReadAction.OBSERVE_IMAGE,
    }:
        return RoomReadActivation(True)
    if isinstance(response, str) and (response == "UNAVAILABLE" or response in _GUARD_REFUSALS):
        raise RoomReadActionRefused("KAKAO_ROOM_READ_ACTION_UNAVAILABLE", guard=response)
    if response == "ALREADY_OPEN" and action is RoomReadAction.OPEN_EXPORT_MENU:
        return RoomReadActivation(False)
    if action is RoomReadAction.PREPARE_IMAGE:
        if response == "PHOTO_READY":
            return RoomReadActivation(False)
        if (
            isinstance(response, list)
            and len(response) == 3
            and response[0] == "PHOTO_HOVER"
            and all(type(value) in {int, float} and 0 <= value < 32768 for value in response[1:])
        ):
            return RoomReadActivation(False, photo_hover=(response[1], response[2]))
    if action in {RoomReadAction.CLOSE_EXPORT_MENU, RoomReadAction.CLOSE_EXPORT_BACKDROP}:
        if response == "ALREADY_CLOSED":
            return RoomReadActivation(False)
        if response == "MENU_STILL_OPEN":
            raise BrowserRuntimeError("KAKAO_EXPORT_MENU_NOT_CLOSED")
        if response == "MENU_CONTEXT_CHANGED":
            raise BrowserRuntimeError("KAKAO_ROOM_READ_ACTION_UNCERTAIN")
    if (
        action is RoomReadAction.DOWNLOAD_IMAGE
        and query_trial is not None
        and isinstance(response, list)
        and len(response) == 3
        and response[0] == "PHOTO_QUERY_CLICK"
        and all(isinstance(value, str) and _SHA256_HEX.fullmatch(value) for value in response[1:])
    ):
        return RoomReadActivation(True, query_trial_hashes=(response[1], response[2]))
    if (
        action is RoomReadAction.DOWNLOAD_IMAGE
        and query_trial is None
        and isinstance(response, list)
        and response
        and response[0] == "PHOTO_CLICK_WITH_QUERY"
    ):
        if not 2 <= len(response) <= 4 or not all(
            isinstance(value, str) and _SHA256_HEX.fullmatch(value) for value in response[1:]
        ):
            raise BrowserRuntimeError("KAKAO_ROOM_READ_ACTION_UNCERTAIN")
        return RoomReadActivation(True, frozenset(response[2:]), photo_request_digest=response[1])
    if (
        action is RoomReadAction.DOWNLOAD_IMAGE
        and query_trial is None
        and isinstance(response, list)
        and 1 <= len(response) <= 2
        and all(isinstance(value, str) and _SHA256_HEX.fullmatch(value) for value in response)
    ):
        return RoomReadActivation(True, frozenset(response))
    raise BrowserRuntimeError("KAKAO_ROOM_READ_ACTION_UNAVAILABLE")


async def trigger_room_read_action(
    page: RoomActionPage,
    action: RoomReadAction,
    *,
    channel_key: str,
    room_key: str,
    image_path: str | None = None,
    expected_path: str | None = None,
) -> bool:
    """True is one requested click; False is an already satisfied menu action."""
    activation = await activate_room_read_action(
        page,
        action,
        channel_key=channel_key,
        room_key=room_key,
        image_path=image_path,
        expected_path=expected_path,
    )
    return activation.triggered
