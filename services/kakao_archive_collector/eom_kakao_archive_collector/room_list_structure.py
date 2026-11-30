"""An anonymous shape of an unrecognized room list, never an identity adapter."""

from typing import Annotated, Literal

from eom_kakao_archive_contracts.render import FrozenModel
from pydantic import Field

type _Tag = Literal[
    "DIV",
    "SECTION",
    "ASIDE",
    "MAIN",
    "UL",
    "OL",
    "LI",
    "BUTTON",
    "A",
    "TABLE",
    "TBODY",
    "TR",
    "SPAN",
    "OTHER",
]
type _Role = Literal[
    "NONE",
    "LIST",
    "LISTBOX",
    "FEED",
    "GRID",
    "TABLE",
    "ROWGROUP",
    "LISTITEM",
    "OPTION",
    "ROW",
    "LINK",
    "BUTTON",
    "REGION",
    "OTHER",
]
type _ClassTerm = Literal[
    "CHAT",
    "ROOM",
    "TALK",
    "LIST",
    "ITEM",
    "ROW",
    "SCROLL",
    "PANEL",
    "WRAP",
    "VIRTUAL",
    "CONTENT",
    "CONVERSATION",
    "CONSULT",
    "CHANNEL",
]
type _Marker = Literal[
    "CHAT_ID",
    "ROOM_ID",
    "CHATROOM_ID",
    "CONVERSATION_ID",
    "DATA_ID",
    "DATA_KEY",
    "DOM_ID",
    "POSITION",
    "SIZE",
]
type _Control = Literal["BUTTON", "LINK", "NAVIGABLE_LINK", "FOCUSABLE", "POINTER"]


class _NodeShape(FrozenModel):
    tag: _Tag
    role: _Role
    class_terms: tuple[_ClassTerm, ...] = Field(max_length=8)


class _RowGroup(FrozenModel):
    parent: _NodeShape
    row: _NodeShape
    repeated: Annotated[int, Field(strict=True, ge=2, le=512)]
    controls: tuple[_Control, ...] = Field(max_length=5)
    marker_fields: tuple[_Marker, ...] = Field(max_length=9)


class _Panel(FrozenModel):
    panel: _NodeShape
    near_heading: bool = Field(strict=True)
    overflowed: bool = Field(strict=True)
    group: _RowGroup | None


class UnknownRoomListLayout(FrozenModel):
    heading_markers: Annotated[int, Field(strict=True, ge=0, le=16)]
    candidates: tuple[_Panel, ...] = Field(max_length=4)


# Evaluated only in the exact-channel, DOM-bounded probe. No document string leaves
# this function; the returned terms and attribute names are finite vocabulary.
ROOM_LIST_SHAPE_JS = r"""(rendered) => {
  const tags = new Set(['DIV','SECTION','ASIDE','MAIN','UL','OL','LI','BUTTON','A',
    'TABLE','TBODY','TR','SPAN']);
  const roles = new Set(['LIST','LISTBOX','FEED','GRID','TABLE','ROWGROUP','LISTITEM',
    'OPTION','ROW','LINK','BUTTON','REGION']);
  const terms = new Set(['CHAT','ROOM','TALK','LIST','ITEM','ROW','SCROLL','PANEL',
    'WRAP','VIRTUAL','CONTENT','CONVERSATION','CONSULT','CHANNEL']);
  const fieldNames = new Map([['data-chat-id','CHAT_ID'],['data-room-id','ROOM_ID'],
    ['data-chatroom-id','CHATROOM_ID'],['data-conversation-id','CONVERSATION_ID'],
    ['data-id','DATA_ID'],['data-key','DATA_KEY'],['id','DOM_ID'],
    ['aria-posinset','POSITION'],['aria-setsize','SIZE']]);
  const elsewhere = 'nav,[role="navigation"],dialog,[role="dialog"],[role="alertdialog"]';
  const eligible = node => !node.closest(elsewhere) && rendered(node);
  const tag = node => tags.has(node.tagName) ? node.tagName : 'OTHER';
  const role = node => {
    const value = node.getAttribute('role');
    if (!value) return 'NONE';
    const token = value.length <= 20 ? value.toUpperCase() : '';
    return roles.has(token) ? token : 'OTHER';
  };
  const describe = node => {
    const words = new Set();
    for (const name of Array.from(node.classList).slice(0,12)) {
      if (name.length > 96) continue;
      for (const part of name.replace(/([a-z])([A-Z])/g,'$1-$2').toUpperCase().split(/[^A-Z]+/)) {
        if (terms.has(part)) words.add(part);
      }
    }
    return {tag:tag(node),role:role(node),class_terms:[...words].sort().slice(0,8)};
  };
  const headers = [];
  for (const node of document.querySelectorAll('h1,h2,h3,h4,[role="heading"],strong,span,p,div')) {
    const direct = node.childNodes.length === 1 && node.firstChild.nodeType === Node.TEXT_NODE ?
      node.firstChild.data : '';
    const label = node.getAttribute('aria-label') ?? direct;
    if (label.length <= 32 && label.trim().replace(/\s+/g,'') === '채팅목록' && eligible(node)) {
      headers.push(node);
      if (headers.length === 16) break;
    }
  }
  const heading = headers.length === 1 ? headers[0] : null;
  const headingBounds = heading?.getBoundingClientRect();
  const inViewport = box => box.right > 0 && box.left < innerWidth &&
    box.bottom > 0 && box.top < innerHeight;
  const panels = [];
  for (const node of document.querySelectorAll('main,section,aside,div,ul,ol,[role]')) {
    if (!eligible(node)) continue;
    const box = node.getBoundingClientRect();
    if (box.width < 96 || box.height < 48 || !inViewport(box)) continue;
    const scrollMarked = ['auto','scroll'].includes(getComputedStyle(node).overflowY);
    const semantic = node.matches(
      'ul,ol,[role="list"],[role="listbox"],[role="feed"],[role="grid"]');
    if (!scrollMarked && !semantic) continue;
    const overflowed = scrollMarked && node.scrollHeight > node.clientHeight + 1;
    const near = headingBounds && (node.contains(heading) || (
      box.right > headingBounds.left && box.left < headingBounds.right &&
      box.bottom > headingBounds.bottom &&
      Math.abs(box.top - headingBounds.bottom) <= Math.max(80,box.height * 0.7)
    ));
    panels.push({node,near:Boolean(near),overflowed});
  }
  panels.sort((a,b) => Number(b.near)-Number(a.near) || Number(b.overflowed)-Number(a.overflowed));

  const rowTraits = rows => {
    const controls = new Set(), markers = new Set();
    for (const row of rows) {
      const queue = [[row,0]];
      for (let i=0; i<queue.length && i<18; i++) {
        const [node,depth] = queue[i];
        if (!eligible(node)) continue;
        if (node.matches('button,[role="button"]')) controls.add('BUTTON');
        if (node.matches('a,[role="link"]')) controls.add('LINK');
        if (node.matches('a[href]')) controls.add('NAVIGABLE_LINK');
        if (node.tabIndex >= 0) controls.add('FOCUSABLE');
        if (node === row && getComputedStyle(node).cursor === 'pointer') controls.add('POINTER');
        for (const [name,marker] of fieldNames) if (node.hasAttribute(name)) markers.add(marker);
        for (let child=node.firstElementChild; child && depth<2 && queue.length<18;
             child=child.nextElementSibling) queue.push([child,depth+1]);
      }
    }
    return {controls:[...controls].sort(),marker_fields:[...markers].sort()};
  };
  const rowGroup = panel => {
    const groups = new Map();
    for (const row of panel.querySelectorAll('li,div,a,button,tr,[role]')) {
      const parent = row.parentElement;
      if (!parent || !eligible(row) || !eligible(parent)) continue;
      const box = row.getBoundingClientRect();
      if (box.width < Math.max(72,parent.clientWidth * .55) || box.height < 12) continue;
      let siblings = groups.get(parent);
      if (!siblings) groups.set(parent,siblings=new Map());
      const kind = tag(row)+':'+role(row);
      const earlier = siblings.get(kind);
      if (!earlier) siblings.set(kind,{parent,rows:[row],count:1,lastTop:box.top});
      else if (box.top > earlier.lastTop+2 && earlier.count<512) {
        if (earlier.rows.length < 2) earlier.rows.push(row);
        earlier.count++;
        earlier.lastTop = box.top;
      }
    }
    let best = null;
    for (const siblings of groups.values()) for (const group of siblings.values())
      if (group.count > 1 && (!best || group.count > best.count)) best = group;
    if (!best) return null;
    return {parent:describe(best.parent),row:describe(best.rows[0]),repeated:best.count,
      ...rowTraits(best.rows)};
  };
  return {heading_markers:headers.length,candidates:panels.slice(0,4).map(
    ({node,near,overflowed}) =>
      ({panel:describe(node),near_heading:near,overflowed,group:rowGroup(node)})
  )};
}"""
