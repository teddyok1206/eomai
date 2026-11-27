"""Real Chromium, loopback TLS proxy and synthetic input. No live provider/profile."""

import json
import ssl
import subprocess
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

import pytest

from tests.unit.test_kakao_capture_contracts import command, inventory

ROOT = Path(__file__).resolve().parents[2]
PYTHON = Path("/opt/eom/conda/envs/eom-kakao-browser/bin/python")
BROWSERS = Path("/opt/eom/kakao-browser/playwright-1.65.2")
PAGE = "/space/synthetic/channel/p/chats/room"
LIST = "/space/synthetic/channel/p/chats"
POPUP = LIST + "/r"
IMAGE = "/api/profiles/p/chats/r/message/photo/image"
CDN = "https://k.kakaocdn.net/synthetic.png?signature=NEVER_PERSIST_QUERY"
QUERY = "?download=NEVER_PERSIST_QUERY"
GIF = bytes.fromhex(
    "47494638396101000100800000000000ffffff21f90401000000002c00000000010001000002024401003b"
)
HTML = """<!doctype html><html><head><meta charset=utf-8></head><body>
<div class=chat_popup>
 <div class=popup_head><div class=area_util>
   <button class="btn_tooltip btn_util btn_menu"
      onclick="const menu=document.querySelector('#menu');menu.hidden=!menu.hidden">메뉴</button>
 </div></div>
 <div class=txt_chat>first line<br>second line<span contenteditable=true>NEVER_CAPTURE</span></div>
 <div class=txt_time>time <span>01:29</span></div>
 <input value=NEVER_CAPTURE_VALUE><textarea>NEVER_CAPTURE_TEXTAREA</textarea>
 <div contenteditable=true>NEVER_CAPTURE_EDITING</div>
 <form><div>NEVER_CAPTURE_FORM</div></form>
 <div style="display:none">NEVER_CAPTURE_HIDDEN</div>
 <button onclick="window.danger++">send</button>
 <button onclick="window.danger++">block</button>
 <div class=item_chat><div class=set_chat>
  <a class=link_pic><img class=thumb_g alt=photo></a>
  <a id=download class=btn_save href="/api/profiles/p/chats/r/message/photo/image">photo</a>
 </div></div>
</div>
<div id=menu class=menu_side_type2 hidden><div class=inner_menu><div class=info_chat>
 <div class="wrap_write wrap_down">
  <strong class=tit_set>대화 내보내기</strong>
  <button class="btn_g_m btn_save" onclick="saveCsv()">내 PC 저장</button>
 </div>
</div></div></div>
<script>
 window.danger=0;
 function saveCsv() {
  const file=document.createElement('a');
  file.href=URL.createObjectURL(new Blob(['DATE,USER,MESSAGE\\n'],{type:'text/csv'}));
  file.download='fixture.csv'; file.click();
 }
</script></body></html>""".encode()
AUTO_HTML = HTML.replace(
    b"<div class=chat_popup>",
    b"""<ul class=list_chat>
      <li data-chat-id=other><button type=button data-chat-id=other
           onclick="window.danger++">Same name</button></li>
      <li data-chat-id=r><button type=button data-chat-id=r
           onclick="window.roomClicks++; document.querySelector('.chat_popup').hidden=false">
           Same name</button></li>
    </ul><script>window.roomClicks=0;</script><div class=chat_popup hidden>""",
    1,
)
PHOTO_NODE = HTML.split(b"<div class=item_chat>", 1)[1].split(b"<div id=menu", 1)[0]
TEXT_ONLY = AUTO_HTML.replace(
    b"<div class=item_chat>" + PHOTO_NODE,
    b"</div>",
    1,
).replace(b"<div class=chat_popup hidden>", b"<div class=chat_popup data-chat-id=r hidden>")


@pytest.mark.parametrize(
    "receiver",
    [
        "manual",
        "manual-direct-cdn",
        "manual-dom-link",
        "manual-dom-preview",
        "manual-dom-other-query",
        "manual-dom-multiple",
        "scoped",
        "room",
        "room-photo-refused",
        "room-direct-cdn",
        "room-direct-link",
        "room-direct-preview",
        "room-direct-other-query",
        "room-direct-duplicate",
        "auto",
        "auto-persistent",
        "auto-persistent-other-page",
        "auto-persistent-profile-handoff",
        "auto-persistent-profile-session-only",
        "auto-text",
        "auto-popup",
        "auto-popup-direct",
        "auto-popup-direct-other-room",
        "auto-popup-direct-return-list",
        "auto-popup-direct-account",
        "auto-popup-direct-account-list-authenticated",
        "auto-popup-direct-large-dom",
        "auto-popup-direct-delayed-list",
        "auto-popup-direct-delayed-body",
        "auto-wrong-popup",
        "supervised-room",
        "supervised-ambiguous",
        "supervised-source-two-unassigned",
        "supervised-source-wrong-photo-room",
        "supervised-open-menu",
        "supervised-hidden-photo-controls",
        "supervised-hover-photo-control",
        "supervised-hover-preview-obscured",
        "supervised-probe-hover",
        "supervised-probe-query",
        "supervised-probe-fragment",
        "supervised-probe-disappears",
        "supervised-probe-not-rendered",
        "supervised-probe-structure",
        "supervised-probe-duplicate",
        "supervised-probe-click-refused",
        "supervised-probe-unassigned",
        "supervised-probe-stop",
        "supervised-query-original",
        "supervised-query-original-other-query",
        "supervised-query-original-direct",
        "supervised-query-original-hidden-duplicate",
        "supervised-query-compare-identical",
        "supervised-query-compare-different",
        "supervised-query-compare-ignored",
        "supervised-query-compare-not-image",
        "supervised-query-compare-fragment",
        "supervised-download-overlay-clears",
        "supervised-drawer-backdrop",
        "supervised-foreign-overlay",
        "supervised-stop-menu-wait",
        "supervised-menu-stays-open",
        "supervised-photo-unassociated",
        "supervised-csv-button-unavailable",
        "supervised-repeated-window",
        "supervised-wrong-room",
        "supervised-stop",
        "supervised-expired",
    ],
)
def test_real_redirect_event_and_direct_dom_text_with_no_private_subtree(tmp_path, receiver):
    if not PYTHON.is_file() or not BROWSERS.is_dir():
        pytest.skip("explicit installed browser environment is unavailable")
    profile_handoff = receiver.startswith("auto-persistent-profile-")
    supervised = receiver.startswith("supervised-")
    comparing = receiver.startswith("supervised-query-compare-")
    query_photo = receiver.startswith("supervised-query-original") or receiver == (
        "supervised-probe-query"
    )
    if (profile_handoff or supervised) and not Path("/usr/bin/Xtigervnc").is_file():
        pytest.skip("isolated headed Chromium requires the installed X server")
    if supervised and not Path("/usr/bin/tigervncconfig").is_file():
        pytest.skip("isolated headed Chromium requires the installed X input control")
    key, certificate = tmp_path / "fixture.key", tmp_path / "fixture.crt"
    subprocess.run(
        [
            "/usr/bin/openssl",
            "req",
            "-x509",
            "-newkey",
            "rsa:2048",
            "-nodes",
            "-keyout",
            str(key),
            "-out",
            str(certificate),
            "-days",
            "1",
            "-subj",
            "/CN=synthetic-kakao-test",
        ],
        check=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        timeout=20,
    )
    key.chmod(0o600)
    tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    tls.load_cert_chain(certificate, key)
    visited_chat_pages = set()
    comparison_gets = []
    preserved_gets = []

    class Origin(BaseHTTPRequestHandler):
        def do_GET(self):
            host = self.headers.get("Host")
            route = urlsplit(self.path).path
            if host == "business.kakao.com" and route in {PAGE, LIST, POPUP}:
                visited_chat_pages.add(route)
            if host == "business.kakao.com" and route == "/fixture-session" and profile_handoff:
                self.send_response(200)
                age = "; Max-Age=600" if receiver.endswith("handoff") else ""
                self.send_header(
                    "Set-Cookie", f"fixture_session=yes; Secure; HttpOnly; Path=/{age}"
                )
                body = b"<!doctype html><title>Synthetic session</title>"
            elif (
                host == "business.kakao.com"
                and route == LIST
                and (
                    receiver in {"auto-persistent-other-page", "auto-popup-direct-account"}
                    or (profile_handoff and self.headers.get("Cookie") != "fixture_session=yes")
                )
            ):
                self.send_response(302)
                self.send_header(
                    "Location",
                    "https://accounts.kakao.com/synthetic-sign-in"
                    if receiver == "auto-popup-direct-account"
                    else "/synthetic-sign-in",
                )
                body = b""
            elif (
                host == "business.kakao.com"
                and route == POPUP
                and receiver
                in {
                    "auto-popup-direct-other-room",
                    "auto-popup-direct-return-list",
                    "auto-popup-direct-account",
                    "auto-popup-direct-account-list-authenticated",
                }
            ):
                self.send_response(302)
                self.send_header(
                    "Location",
                    {
                        "auto-popup-direct-other-room": PAGE,
                        "auto-popup-direct-return-list": LIST,
                        "auto-popup-direct-account": "https://accounts.kakao.com/synthetic-sign-in",
                        "auto-popup-direct-account-list-authenticated": (
                            "https://accounts.kakao.com/synthetic-sign-in"
                        ),
                    }[receiver],
                )
                body = b""
            elif (
                host in {"business.kakao.com", "accounts.kakao.com"}
                and route == "/synthetic-sign-in"
            ):
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                body = b"<!doctype html><title>Synthetic sign-in page</title>"
            elif host == "business.kakao.com" and route in {PAGE, LIST, POPUP}:
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                body = (
                    (TEXT_ONLY if receiver == "auto-text" else AUTO_HTML) if route == LIST else HTML
                )
                if route == POPUP and receiver == "auto-popup-direct-large-dom":
                    body = body.replace(b"</body>", b"<i></i>" * 8200 + b"</body>")
                if route == POPUP and receiver == "auto-popup-direct-delayed-list":
                    body = (
                        b"<!doctype html><script>setTimeout(()=>location.replace("
                        + json.dumps(LIST).encode()
                        + b"),450)</script><body>Loading</body>"
                    )
                if route == POPUP and receiver == "auto-popup-direct-delayed-body":
                    body = body.replace(
                        b"</body>",
                        b"<script>const savedBody=document.body;savedBody.remove();"
                        b"setTimeout(()=>document.documentElement.append(savedBody),450);"
                        b"</script></body>",
                    )
                if route == LIST and (
                    profile_handoff
                    or receiver
                    in {
                        "auto-popup",
                        "auto-wrong-popup",
                        "auto-persistent",
                    }
                ):
                    opened = PAGE if receiver == "auto-wrong-popup" else POPUP
                    body = body.replace(
                        b"document.querySelector('.chat_popup').hidden=false",
                        f"window.open('{opened}?tracking=fixture','selected')".encode(),
                    )
                if route == PAGE and receiver == "room-photo-refused":
                    body = body.replace(
                        b"<a id=download class=btn_save",
                        b"<a id=download class=btn_save "
                        b"onclick=\"document.querySelector('#expired').remove()\"",
                    ).replace(
                        b"</div></div>\n</div>\n<div id=menu",
                        b"</div></div><div class=item_chat id=expired><div class=set_chat>"
                        b"<a class=link_pic><img class=thumb_g alt=photo></a>"
                        b'<a class=btn_save href="/api/profiles/p/chats/r/message/later/image">'
                        b"photo</a></div></div></div><div id=menu",
                    )
                if (
                    route == PAGE
                    and (receiver == "manual-direct-cdn" or receiver.startswith("room-direct-"))
                ) or (
                    route == POPUP
                    and (
                        receiver.startswith("manual-dom-")
                        or receiver in {"supervised-ambiguous", "supervised-probe-unassigned"}
                    )
                ):
                    body = body.replace(
                        b"window.danger=0;",
                        (
                            "window.danger=0;document.getElementById('download').addEventListener("
                            "'click',e=>{e.preventDefault();location.assign('" + CDN + "');});"
                        ).encode(),
                    )
                if (route == POPUP and receiver.startswith("manual-dom-")) or (
                    route == PAGE
                    and receiver.startswith("room-direct-")
                    and receiver != "room-direct-cdn"
                ):
                    display = CDN + ("&different=1" if receiver.endswith("-other-query") else "")
                    if receiver.endswith("-preview"):
                        body = body.replace(
                            b"<img class=thumb_g alt=photo>",
                            f'<img class=thumb_g alt=photo src="{display}">'.encode(),
                            1,
                        )
                    else:
                        body = body.replace(
                            b"<a class=link_pic>",
                            f'<a class=link_pic href="{display}">'.encode(),
                            1,
                        )
                    if receiver in {"manual-dom-multiple", "room-direct-duplicate"}:
                        body = body.replace(
                            b"</div></div>\n</div>\n<div id=menu",
                            (
                                "</div></div><div class=item_chat><div class=set_chat>"
                                f'<a class=link_pic href="{CDN}">'
                                "<img class=thumb_g alt=photo></a><a class=btn_save "
                                'href="/api/profiles/p/chats/r/elsewhere/another/image">photo</a>'
                                "</div></div></div><div id=menu"
                            ).encode(),
                            1,
                        )
                if route == POPUP and receiver == "supervised-menu-stays-open":
                    body = body.replace(b"menu.hidden=!menu.hidden", b"menu.hidden=false")
                if route == POPUP and receiver == "supervised-hidden-photo-controls":
                    body = body.replace(
                        b"id=download class=btn_save", b"id=download class=btn_save style=opacity:0"
                    )
                if route == POPUP and receiver in {
                    "supervised-hover-photo-control",
                    "supervised-hover-preview-obscured",
                    "supervised-probe-hover",
                }:
                    body = (
                        body.replace(
                            b"</head>",
                            b"<style>.set_chat{position:relative}.link_pic{display:inline-block}"
                            b".thumb_g{width:100px;height:60px}#download{opacity:0}"
                            b".link_pic:hover~#download{opacity:1}"
                            b"#preview-cover{position:absolute;top:0;left:0;width:100px;height:60px}"
                            b"</style></head>",
                        )
                        .replace(
                            b"<a class=link_pic>",
                            b'<a class=link_pic onclick="window.danger++" '
                            b'onpointerenter="window.previewMoves++">',
                            1,
                        )
                        .replace(b"window.danger=0;", b"window.danger=0;window.previewMoves=0;")
                    )
                    if receiver == "supervised-hover-preview-obscured":
                        body = body.replace(
                            b"<a id=download",
                            b'<div id=preview-cover onclick="window.danger++"></div><a id=download',
                        )
                if route == POPUP and receiver == "supervised-csv-button-unavailable":
                    body = body.replace("대화 내보내기".encode(), "다른 메뉴".encode())
                if route == POPUP and receiver == "supervised-photo-unassociated":
                    body = body.replace(
                        b"window.danger=0;",
                        b"window.danger=0;document.getElementById('download').addEventListener("
                        b"'click',event=>{event.preventDefault();"
                        b"location.assign('/synthetic-unrelated-download');});",
                    )
                if route == POPUP and query_photo and receiver != "supervised-probe-query":
                    body = body.replace(IMAGE.encode(), (IMAGE + QUERY).encode(), 1)
                    if receiver.endswith("-other-query"):
                        body = body.replace(
                            b"window.danger=0;",
                            b"window.danger=0;const a=document.getElementById('download');"
                            b"a.onclick=e=>{e.preventDefault();location.assign(a.href+'&other=1');};",
                        )
                    elif receiver.endswith("-direct"):
                        body = body.replace(
                            b"<a class=link_pic>", f'<a class=link_pic href="{CDN}">'.encode(), 1
                        ).replace(
                            b"window.danger=0;",
                            f"window.danger=0;document.getElementById('download').onclick="
                            f"e=>{{e.preventDefault();location.assign('{CDN}');}};".encode(),
                        )
                    elif receiver.endswith("-hidden-duplicate"):
                        body = body.replace(
                            b"window.danger=0;",
                            b"window.danger=0;const bubble=document.querySelector('.item_chat');"
                            b"const twin=bubble.cloneNode(true);twin.hidden=true;"
                            b"const other=twin.querySelector('a.btn_save');"
                            b"other.removeAttribute('id');"
                            b"other.href=other.href.split('?')[0];bubble.after(twin);",
                        )
                if route == POPUP and comparing:
                    body = body.replace(IMAGE.encode(), (IMAGE + QUERY).encode(), 1)
                    if receiver.endswith("-fragment"):
                        body = body.replace(QUERY.encode(), (QUERY + "#blocked").encode(), 1)
                    if receiver.endswith("-ignored"):
                        body = body.replace(
                            b"window.danger=0;",
                            b"window.danger=0;const a=document.getElementById('download');"
                            b"const original=a.href;"
                            b"a.onclick=e=>{e.preventDefault();location.assign(original);};",
                        )
            elif host == "business.kakao.com" and comparing and route == IMAGE:
                original = bool(urlsplit(self.path).query)
                comparison_gets.append(original)
                rendition = "native" if original else "stripped"
                self.send_response(302)
                self.send_header("Location", f"https://k.kakaocdn.net/compare-{rendition}.gif")
                body = b""
            elif host == "k.kakaocdn.net" and comparing and route.startswith("/compare-"):
                self.send_response(200)
                self.send_header("Content-Type", "image/gif")
                self.send_header("Content-Disposition", "attachment; filename=compare.gif")
                body = GIF
                if receiver.endswith("-different") and route == "/compare-native.gif":
                    body = GIF[:13] + b"\x00\x0a\x00" + GIF[16:]
                if receiver.endswith("-not-image"):
                    body = b"<!doctype html>Not a photo"
            elif query_photo and host == "business.kakao.com" and route == IMAGE:
                query = urlsplit(self.path).query
                preserved_gets.append(query)
                # Emulate the critical distinction: the native option is required.
                if query in {QUERY[1:], QUERY[1:] + "&other=1"}:
                    self.send_response(302)
                    self.send_header("Location", CDN)
                else:
                    self.send_response(403)
                body = b""
            elif host == "business.kakao.com" and (
                self.path == IMAGE
                or (
                    receiver == "supervised-open-menu"
                    and route.startswith("/api/profiles/p/chats/r/synthetic-")
                    and route.endswith("/photo/image")
                )
            ):
                self.send_response(302)
                self.send_header("Location", CDN)
                body = b""
            elif (
                host == "k.kakaocdn.net"
                and self.path == "/synthetic.png?signature=NEVER_PERSIST_QUERY"
            ):
                self.send_response(200)
                self.send_header("Content-Type", "application/octet-stream")
                self.send_header("Content-Disposition", "attachment; filename=synthetic.png")
                body = GIF if query_photo else b"synthetic download bytes"
            elif host == "business.kakao.com" and route == "/synthetic-unrelated-download":
                self.send_response(200)
                self.send_header("Content-Type", "application/octet-stream")
                self.send_header("Content-Disposition", "attachment; filename=other.bin")
                body = b"unassociated synthetic bytes"
            else:
                self.send_response(403)
                body = b""
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Connection", "close")
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *_args):
            pass  # URLs and body are never test logs.

    class Proxy(BaseHTTPRequestHandler):
        def do_CONNECT(self):
            if self.path not in {
                "business.kakao.com:443",
                "k.kakaocdn.net:443",
                "accounts.kakao.com:443",
            }:
                self.send_error(403)
                return
            self.connection.settimeout(10)
            self.send_response(200)
            self.end_headers()
            self.wfile.flush()
            try:
                with tls.wrap_socket(self.connection, server_side=True) as secured:
                    Origin(secured, self.client_address, self.server)
            except ssl.SSLError:
                return  # A synthetic browser probe can abandon an optional TLS connection.

        def log_message(self, *_args):
            pass

    script = r"""
import asyncio, json, os, secrets, select, struct, subprocess, sys, tempfile
from contextlib import contextmanager
from datetime import UTC,datetime,timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from playwright.async_api import async_playwright
from eom_kakao_archive_collector import manual_driver
from eom_kakao_archive_collector.auto_room_browser import read_registered_room
from eom_kakao_archive_collector.manual_download import ManualDownloads
from eom_kakao_archive_collector.manual_capture_files import write_capture_receipt
from eom_kakao_archive_collector.open_room_capture import capture_open_room_attempt
from eom_kakao_archive_collector.photo_control_probe import PhotoProbeArm
from eom_kakao_archive_collector.profile import BrowserRuntimeError
from eom_kakao_archive_collector.remote_input import (
    INPUT_OVERRIDE,XvncInputControl,run_input_config)
from eom_kakao_archive_collector.supervised_room import SupervisedRoomDriver
from eom_kakao_archive_collector.room_read_actions import RoomReadAction, trigger_room_read_action
from eom_kakao_archive_collector.room_read_transfer import receive_room_transfer
from eom_kakao_archive_contracts.auto_room_command import AutoRoomCommand,AutoRoomPopupCommand
from eom_kakao_archive_contracts.capture import ROOM_AUTH_REFUSAL_NAME,CaptureCommand,CaptureResult
from eom_kakao_archive_contracts.capture import validate_capture_contract
from eom_kakao_archive_contracts.kakao_remote import ProfileFence
from eom_kakao_archive_contracts.manual_download import ManualDownloadResult
from eom_kakao_archive_contracts.manual_observation import ManualPageObservation
from eom_kakao_archive_contracts.open_room_download import (
    OpenRoomDownloadReceiptV2, decode_open_room_download,
)
from eom_kakao_archive_contracts.render import canonical_bytes, sha256
from eom_kakao_archive_contracts.supervised_room import (
    SupervisedRoomResult,SupervisedRoomStart,SupervisedRoomStop)
from eom_kakao_archive_contracts.supervised_source_evidence import SupervisedSourceEvidence

def isolated_browser_options():
 return dict(proxy={'server':sys.argv[1]},ignore_https_errors=True,
     args=['--disable-quic','--ignore-certificate-errors',
           '--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1'])

@contextmanager
def isolated_display(root):
 # This temporary display has neither an RFB endpoint nor unauthenticated X access.
 auth=root/'fixture-xauth'
 fields=(b'',b'',b'MIT-MAGIC-COOKIE-1',secrets.token_bytes(16))
 auth.write_bytes(struct.pack('!H',65535)+b''.join(struct.pack('!H',len(v))+v for v in fields))
 read,write=os.pipe()
 try:
  display=subprocess.Popen(['/usr/bin/Xtigervnc','-displayfd',str(write),'-nolisten','tcp',
      '-rfbport','-1','-auth',str(auth),'-extension','GLX',
      '-AllowOverride',INPUT_OVERRIDE],pass_fds=(write,),
      stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
  try:
   assert select.select([read],[],[],5)[0], 'fixture display did not start'
   number=os.read(read,8).strip().decode('ascii'); assert number.isdecimal()
   yield manual_driver.setup.browser_environment() | {'DISPLAY':':'+number,'XAUTHORITY':str(auth)}
  finally:
   display.terminate()
   try: display.wait(timeout=5)
   except subprocess.TimeoutExpired:
    display.kill(); display.wait(timeout=2)
 finally:
  os.close(read); os.close(write)

async def seed_headed_profile(profile, root, sdk):
 with isolated_display(root) as environment:
  context=await sdk.chromium.launch_persistent_context(str(profile),headless=False,
      chromium_sandbox=True,env=environment,no_viewport=True,**isolated_browser_options())
  try:
   page=context.pages[0]
   await page.goto('https://business.kakao.com/fixture-session')
   assert await page.title()=='Synthetic session'
   assert (await context.cookies('https://business.kakao.com'))[0]['name']=='fixture_session'
  finally:
   await context.close()

async def visible_manual(sdk, root, manager, fence):
 scenario=sys.argv[2]
 if scenario=='supervised-repeated-window':
  from eom_kakao_archive_collector import manual_download
  manual_download.MAX_FILES=2
  manual_download.MAX_TOTAL_BYTES=48
 armed=scenario.startswith('supervised-probe-')
 comparing=scenario.startswith('supervised-query-compare-')
 with isolated_display(root) as environment:
  native=XvncInputControl(lambda args:run_input_config(args,environment))
  assert (await native.snapshot())==('1','1','1')
  profile=root/'profile'; profile.mkdir(mode=0o700)
  context=await sdk.chromium.launch_persistent_context(str(profile),headless=False,
      chromium_sandbox=True,env=environment|{'HOME':str(profile)},no_viewport=True,accept_downloads=True,
      downloads_path=str(manager.incoming),**isolated_browser_options())
  context.on('page',manager.subscribe)
  page=context.pages[0]
  manager.subscribe(page)
  location='https://business.kakao.com/space/synthetic/channel/p/chats/'
  await page.goto(location+('room' if scenario=='supervised-wrong-room' else 'r'))
  await page.evaluate('window.sameOriginalWindow=17')
  if scenario.startswith('supervised-source-'):
   await page.evaluate('''scenario => {
     const seed=document.querySelector('.item_chat'), popup=seed.closest('.chat_popup');
     const two=seed.cloneNode(true), later=two.querySelector('a.btn_save');
     later.removeAttribute('id'); later.href=later.href.replace('/message/', '/later/');
     popup.append(two); window.photoClicks=0;
     for (const button of [seed.querySelector('a.btn_save'),later]) {
       button.href+='?download=NEVER_PERSIST_QUERY';
       button.addEventListener('click',event=>{
         window.photoClicks++; event.preventDefault();
         if (scenario.endsWith('wrong-photo-room')) popup.dataset.chatId='not-the-room';
         location.assign('https://k.kakaocdn.net/synthetic.png?signature=NEVER_PERSIST_QUERY');
       });
     }
   }''',scenario)
  if armed:
   await page.evaluate('''scenario => {
     const seed=document.querySelector('.item_chat'), selected=seed.querySelector('a.btn_save');
     const menu=document.querySelector('#menu');
     const later=seed.cloneNode(true), second=later.querySelector('a.btn_save');
     second.removeAttribute('id');
     second.href=second.href.replace('/message/', '/synthetic-later/');
     const preview=later.querySelector('a.link_pic');
     preview.removeAttribute('onpointerenter');
     seed.parentElement.append(later);
     window.photoClicks=0;
     for (const button of [selected,second])
       button.addEventListener('click',()=>{window.photoClicks++});
     if (scenario==='supervised-probe-query') selected.href+='?download=NEVER_PERSIST_QUERY';
     if (scenario==='supervised-probe-fragment') selected.href+='#NEVER_PERSIST_QUERY';
     document.querySelector('.btn_menu').addEventListener('click',()=>{
       if (!menu.hidden) return;
       if (scenario==='supervised-probe-disappears') selected.remove();
       if (scenario==='supervised-probe-not-rendered') selected.style.display='contents';
       if (scenario==='supervised-probe-structure') seed.querySelector('img').className='new_thumb';
       if (scenario==='supervised-probe-click-refused')
         selected.setAttribute('aria-disabled','true');
       if (scenario==='supervised-probe-duplicate') {
         const copy=seed.cloneNode(true), link=copy.querySelector('a.btn_save');
         link.removeAttribute('id');
         link.addEventListener('click',()=>{window.danger++});
         seed.parentElement.append(copy);
       }
     });
   }''',scenario)
  if scenario in {'supervised-download-overlay-clears','supervised-drawer-backdrop',
                  'supervised-foreign-overlay','supervised-stop-menu-wait'}:
   await page.evaluate('''scenario => {
     const panel=document.querySelector('#menu'), header=document.querySelector('.btn_menu');
     const layer=document.createElement('div');
     window.backdropClicks=0;
     if (scenario==='supervised-drawer-backdrop') {
       layer.className='dimmed_layer'; layer.hidden=true;
       layer.style='position:fixed;inset:0;z-index:10;background:#0004';
       panel.style='position:fixed;top:0;right:0;bottom:0;width:42%;z-index:20;background:white';
       panel.before(layer);
       header.onclick=()=>{panel.hidden=layer.hidden=false;};
       layer.onclick=()=>{window.backdropClicks++; panel.hidden=layer.hidden=true;};
     } else {
       layer.style='position:fixed;left:0;top:0;width:100%;height:50px;z-index:100';
       layer.onclick=()=>{window.danger++;};
       panel.querySelector('.btn_save').addEventListener('click',()=>{
         document.body.append(layer);
         if (scenario==='supervised-download-overlay-clears') setTimeout(()=>layer.remove(),5100);
       });
       window.fixtureOverlay=layer;
     }
   }''',scenario)
  if scenario=='supervised-open-menu':
   await page.evaluate('''() => {
     const seed=document.querySelector('.item_chat');
     for (let i=1;i<15;i++) {
       const copy=seed.cloneNode(true), link=copy.querySelector('a.btn_save');
       link.removeAttribute('id');
       link.href=link.href.replace('/message/', '/synthetic-'+i+'/');
       seed.parentElement.append(copy);
     }
   }''')
   await page.locator('.btn_menu').click()
   async with page.expect_download(timeout=10000) as pending_csv:
    await page.locator('#menu .btn_save').click()
   await pending_csv.value
   await asyncio.gather(*tuple(manager._tasks)); await asyncio.sleep(0)
   assert len(list(manager.run.glob('kakaodownload_*/result.json')))==1
   assert await page.locator('#menu').is_visible()
  control=root/'control'; control.mkdir(mode=0o750)
  moment=datetime.now(UTC)
  created=moment-timedelta(seconds=26) if scenario=='supervised-expired' else moment
  intent=SupervisedRoomStart(operation_id='kakaosupervised_'+'3'*32,
    lease_id='kakaoremotelease_'+'4'*32,slot=1,fence=fence,
    room_id='kakaoroom_'+'5'*32,source_binding_id='kakaobinding_'+'6'*32,binding_version=1,
    space_key='synthetic',channel_key='p',room_key='r',created_at=created,
    expires_at=created+timedelta(seconds=25))
  writes=[]
  class ObservedControl:
   async def snapshot(self): return await native.snapshot()
   async def block(self):
    await native.block(); writes.append(await native.snapshot())
   async def restore(self,prior):
    await native.restore(prior); writes.append(await native.snapshot())
  if scenario in {'supervised-stop','supervised-stop-menu-wait','supervised-probe-stop'}:
   stop=SupervisedRoomStop(operation_id=intent.operation_id,command_sha256=intent.digest)
   stop_path=control/(intent.file_key+'.stop.json')
   def stop_after_download(_):
    if scenario=='supervised-stop-menu-wait':
     asyncio.get_running_loop().call_later(.6,write_capture_receipt,stop_path,stop.encoded())
    else:
     write_capture_receipt(stop_path,stop.encoded())
   page.once('download',stop_after_download)
  def make_driver():
   def scope():
    return PhotoProbeArm.model_validate({
        'schema_version':'kakao-photo-control-probe-arm/1.0','browser_run_id':fence.browser_run_id,
        'room_id':intent.room_id})
   return SupervisedRoomDriver(fence,context,manager,ObservedControl(),asyncio.Event(),
      control_dir=control,control_uid=os.geteuid(),
      photo_probe_arm=lambda:scope() if armed else None,
      query_trial_arm=lambda:scope() if comparing else None)
  driver=make_driver()
  write_capture_receipt(control/(intent.file_key+'.start.json'),intent.encoded())
  path=manager.run/(intent.file_key+'.result.json')
  detail=manager.run/(intent.file_key+'.diagnostic.txt')
  async with asyncio.timeout(18):
   while not path.is_file():
    driver.advance(); await asyncio.sleep(.01)
  driver.advance()
  receipt=SupervisedRoomResult.decode(path.read_bytes()).verify_command(intent)
  expected_writes=[] if scenario=='supervised-expired' else [('0','0','0'),('1','1','1')]
  assert receipt.control_restored and writes==expected_writes,(receipt,writes)
  assert context.pages==[page] and await page.evaluate('window.sameOriginalWindow')==17
  assert await page.evaluate('window.danger')==0 and manager.failure is None
  records=list(manager.run.glob('kakaodownload_*/result.json'))
  evidence_path=manager.run/(intent.file_key+'.source-evidence.json')
  if scenario.startswith('supervised-source-'):
   raw=evidence_path.read_bytes()
   evidence=SupervisedSourceEvidence.decode(raw).verify_transfer_group(intent,receipt)
   assert receipt.state=='FILES_RECEIVED' and not receipt.photo_capture_ids
   assert receipt.unresolved_photo_count==2 and receipt.csv_capture_id==evidence.csv.capture_id
   assert b'NEVER_PERSIST_QUERY' not in raw and b'/api/' not in raw and b'first line' not in raw
   if scenario.endswith('wrong-photo-room'):
    assert len(records)==2 and not evidence.photos
    assert await page.evaluate('window.photoClicks')==1
   else:
    assert len(records)==3 and await page.evaluate('window.photoClicks')==2
    assert [item.scope for item in evidence.photos]==['ROOM_ONLY','ROOM_ONLY']
    for pin in (evidence.csv, *(item.transfer for item in evidence.photos)):
     folder=manager.run/pin.capture_id
     assert pin.receipt_sha256==sha256((folder/'result.json').read_bytes())
     assert pin.observation_sha256==sha256((folder/'page-observation.json').read_bytes())
    assert len({item.transfer.capture_id for item in evidence.photos})==2
    assert all((manager.run/item.transfer.capture_id/'payload.bin').read_bytes()==
               b'synthetic download bytes' for item in evidence.photos)
    assert all('NEVER_PERSIST_QUERY' in link for link in
               await page.locator('a.btn_save').evaluate_all('nodes=>nodes.map(link=>link.href)'))
   await driver.close(); await manager.close(); await context.close()
   print(json.dumps({'synthetic_real_chromium_redirect':'PASS','supervised':scenario}))
   return
  if comparing:
   raw=(manager.run/(intent.file_key+'.photo-query-trial.json')).read_bytes()
   trial=json.loads(raw)
   assert trial['operation_id']==receipt.operation_id and trial['command_sha256']==intent.digest
   assert trial['control_restored'] and not records and receipt.state=='FAILED'
   assert not receipt.csv_capture_id and not receipt.photo_capture_ids
   assert not evidence_path.exists()
   assert not list(manager.run.glob('.photo-query-trial-*'))
   assert all(word not in raw for word in (b'NEVER_PERSIST_QUERY',b'business.kakao.com',b'/api/'))
   assert 'NEVER_PERSIST_QUERY' in await page.locator('#download').get_attribute('href')
   case=scenario.removeprefix('supervised-query-compare-')
   expected={
      'identical':('VERIFIED','VERIFIED','STRIP_VERIFIED_IDENTICAL'),
      'different':('VERIFIED','VERIFIED','PRESERVE_ORIGINAL'),
      'ignored':('REQUEST_NOT_PROVEN','NOT_ATTEMPTED','PRESERVE_ORIGINAL'),
      'not-image':('NOT_IMAGE','NOT_ATTEMPTED','PRESERVE_ORIGINAL'),
      'fragment':('GUARD_REFUSED','NOT_ATTEMPTED','PRESERVE_ORIGINAL'),
   }[case]
   got=(trial['stripped']['status'],trial['original']['status'],trial['decision'])
   assert got==expected,trial
   if case in {'identical','different'}:
    same=trial['stripped']['content_sha256']==trial['original']['content_sha256']
    assert same==(case=='identical')
   await driver.close(); await manager.close(); await context.close()
   print(json.dumps({'synthetic_real_chromium_redirect':'PASS','supervised':scenario}))
   return
  probe_path=manager.run/(intent.file_key+'.photo-probe.json')
  if armed:
   raw=probe_path.read_bytes()
   report=json.loads(raw)
   checks=report['checks']
   assert report['operation_id']==receipt.operation_id and report['command_sha256']==intent.digest
   assert report['initial_candidates']==2 and report['selected_count']==1,report
   assert report['csv_received'] and report['control_restored']
   csv_path=manager.run/receipt.csv_capture_id/'payload.bin'
   assert csv_path.read_bytes()==b'DATE,USER,MESSAGE'+bytes([10])
   assert all(value not in raw for value in (
      b'NEVER_PERSIST_QUERY',b'business.kakao.com',b'/api/',b'photo_hover',b'first line'))
   assert checks['before_csv']['exact_path']==1
   clicked=scenario in {'supervised-probe-hover','supervised-probe-query',
                        'supervised-probe-unassigned'}
   assert (await page.evaluate('window.photoClicks'))==int(clicked)
   final_refusal=scenario=='supervised-probe-click-refused'
   assert len(records)==(2 if clicked or final_refusal else 1)
   if scenario=='supervised-probe-stop':
    assert receipt.state=='STOPPED' and receipt.reason=='STOP_REQUESTED'
    assert report['transfer']=='NOT_ENTERED' and set(checks)=={'before_csv'}
   else:
    assert checks['before_menu_close']['open_menus']==1
    after=checks['after_menu_close']
    assert after['open_menus']==0
    if clicked:
     assert checks['before_click']['decision']=='TRIGGERED'
     if scenario=='supervised-probe-hover':
      assert after['decision']=='PHOTO_HOVER' and after['thumbnail_hit']
      assert checks['after_hover']['decision']=='PHOTO_READY'
      assert report['transfer']=='RECEIVED_VERIFIED' and len(receipt.photo_capture_ids)==1
      assert receipt.unresolved_photo_count==1
      photo=manager.run/receipt.photo_capture_ids[0]
      assert (photo/'payload.bin').read_bytes()==b'synthetic download bytes'
      assert await page.evaluate('window.previewMoves')==1
     elif scenario=='supervised-probe-query':
      assert after['decision']=='PHOTO_READY'
      assert (after['query'],after['plain_rendered'],after['qualified'])==(1,0,0)
      assert report['transfer']=='RECEIVED_VERIFIED' and len(receipt.photo_capture_ids)==1
      assert (manager.run/receipt.photo_capture_ids[0]/'payload.bin').read_bytes()[:6]==b'GIF89a'
     else:
      assert report['transfer']=='RECEIVED_UNASSIGNED' and not receipt.photo_capture_ids
      assert any((row.parent/'payload.bin').read_bytes()==b'synthetic download bytes'
                 for row in records)
      evidence=SupervisedSourceEvidence.decode(evidence_path.read_bytes()).verify_transfer_group(intent,receipt)
      assert len(evidence.photos)==1 and evidence.photos[0].scope=='ROOM_ONLY'
    elif final_refusal:
     assert after['decision']=='PHOTO_READY' and 'after_hover' not in checks
     assert checks['before_click']['decision']=='CONTROL_DISABLED'
     assert report['transfer']=='GUARD_REFUSED' and not receipt.photo_capture_ids
    else:
     assert report['transfer']=='GUARD_REFUSED' and not receipt.photo_capture_ids
     assert 'after_hover' not in checks and 'before_click' not in checks
     assert after['decision']=='CONTROL_NOT_FOUND'
     expected={
       'supervised-probe-fragment':(1,1,0,1,0,0),
       'supervised-probe-disappears':(0,0,0,0,0,0),
       'supervised-probe-not-rendered':(1,0,0,0,0,0),
       'supervised-probe-structure':(1,1,0,0,1,0),
       'supervised-probe-duplicate':(2,2,0,0,2,2),
     }[scenario]
     keys=('exact_path','rendered','query','fragment','plain_rendered','qualified')
     assert tuple(after[k] for k in keys)==expected,after
   if scenario=='supervised-probe-hover':
    # Replay the existing first intent, then try a distinct later intent in the armed browser.
    replay=make_driver()
    replay.advance()
    assert replay._task is None and probe_path.read_bytes()==raw
    later=SupervisedRoomStart.model_validate(intent.model_dump()|{
       'slot':2,'operation_id':'kakaosupervised_'+'7'*32})
    write_capture_receipt(control/(later.file_key+'.start.json'),later.encoded())
    later_path=manager.run/(later.file_key+'.result.json')
    async with asyncio.timeout(6):
     while not later_path.is_file():
      replay.advance(); await asyncio.sleep(.01)
    later_result=SupervisedRoomResult.decode(later_path.read_bytes()).verify_command(later)
    assert later_result.state=='FAILED' and later_result.reason=='CAPTURE_LIMIT'
    assert not later_result.csv_capture_id and not later_result.photo_capture_ids
    assert await page.evaluate('window.photoClicks')==1 and writes==expected_writes
    assert len(list(manager.run.glob('kakaodownload_*/result.json')))==len(records)
    await replay.close()
   await driver.close(); await manager.close(); await context.close()
   print(json.dumps({'synthetic_real_chromium_redirect':'PASS','supervised':scenario}))
   return
  assert not probe_path.exists()
  if scenario=='supervised-wrong-room':
   assert receipt.state=='FAILED' and receipt.reason=='ROOM_NOT_OPEN' and not records
  elif scenario=='supervised-expired':
   assert receipt.state=='STOPPED' and receipt.reason=='DEADLINE' and not records
  elif scenario in {'supervised-stop','supervised-stop-menu-wait'}:
   assert receipt.state=='STOPPED' and receipt.reason=='STOP_REQUESTED'
   assert receipt.csv_capture_id is not None and len(records)==1 and not receipt.photo_capture_ids
   if scenario=='supervised-stop-menu-wait':
    assert 'phase=PHOTO_MENU code=STOP_REQUESTED' in detail.read_text()
    await page.evaluate('window.fixtureOverlay.remove()')
  elif scenario=='supervised-open-menu':
   failed=sum(ManualDownloadResult.model_validate_json(row.read_bytes()).phase=='FAILED'
          for row in records)
   observed=(receipt.state,bool(receipt.csv_capture_id),len(receipt.photo_capture_ids),
        receipt.unresolved_photo_count,len(records),failed)
   assert observed==('FILES_RECEIVED',True,6,9,8,0),observed
   latest=(manager.run/receipt.csv_capture_id/'payload.bin').read_bytes()
   assert latest==b'DATE,USER,MESSAGE'+bytes([10])
  elif scenario.startswith('supervised-query-original'):
   assert receipt.csv_capture_id is not None
   saved=manager.run/receipt.csv_capture_id/'payload.bin'
   assert saved.read_bytes()==b'DATE,USER,MESSAGE'+bytes([10])
   if scenario.endswith('-other-query'):
    assert receipt.state=='FAILED' and not receipt.photo_capture_ids and len(records)==2
    assert 'code=KAKAO_ROOM_TRANSFER_UNASSOCIATED' in detail.read_text()
    assert not any((row.parent/'payload.bin').is_file() for row in records
                   if row.parent!=saved.parent)
   elif scenario.endswith('-hidden-duplicate'):
    assert receipt.state=='FILES_RECEIVED' and not receipt.photo_capture_ids and len(records)==1
    assert 'photo_guards=KAKAO_GUARD_CONTROL_NOT_FOUND:1' in detail.read_text()
   else:
    assert receipt.state=='FILES_RECEIVED' and len(receipt.photo_capture_ids)==1 and len(records)==2
    photo=manager.run/receipt.photo_capture_ids[0]
    assert (photo/'payload.bin').read_bytes()[:6]==b'GIF89a'
    raw=(photo/'page-observation.json').read_bytes()
    assert b'NEVER_PERSIST_QUERY' not in raw and b'k.kakaocdn.net' not in raw
    verified=ManualPageObservation.model_validate_json(raw)
    assert verified.target.kind=='SAME_ORIGIN_PATH'
    assert verified.target.path=='/api/profiles/p/chats/r/message/photo/image'
   await driver.close(); await manager.close(); await context.close()
   print(json.dumps({'synthetic_real_chromium_redirect':'PASS','supervised':scenario}))
   return
  elif scenario in {'supervised-hidden-photo-controls','supervised-hover-preview-obscured'}:
   outcome=(receipt.state,bool(receipt.csv_capture_id),len(receipt.photo_capture_ids),
            receipt.unresolved_photo_count,len(records))
   assert outcome==('FILES_RECEIVED',True,0,1,1),outcome
   assert 'refused_photos=1' in detail.read_text()
   if scenario=='supervised-hover-preview-obscured':
    assert 'photo_guards=KAKAO_GUARD_PHOTO_PREVIEW_UNAVAILABLE:1' in detail.read_text()
    assert await page.evaluate('window.previewMoves')==0
    await page.locator('#preview-cover').evaluate('(node)=>node.remove()')
   else:
    assert 'photo_guards=KAKAO_GUARD_PHOTO_CONTROL_STILL_HIDDEN:1' in detail.read_text()
   assert await page.locator('#menu').is_hidden()
   assert (manager.run/receipt.csv_capture_id/'payload.bin').is_file()
   await page.locator('#download').evaluate("(node)=>node.style.opacity='1'")
  elif scenario=='supervised-foreign-overlay':
   assert receipt.state=='FAILED' and receipt.reason=='TRANSFER_FAILED'
   assert receipt.csv_capture_id and not receipt.photo_capture_ids and len(records)==1
   assert 'phase=PHOTO_MENU code=KAKAO_GUARD_CONTROL_NOT_FOUND' in detail.read_text()
   await page.evaluate('window.fixtureOverlay.remove()')
  elif scenario in {'supervised-menu-stays-open','supervised-photo-unassociated',
                    'supervised-csv-button-unavailable'}:
   assert receipt.state=='FAILED' and receipt.reason=='TRANSFER_FAILED'
   assert not receipt.photo_capture_ids and receipt.unresolved_photo_count==1
   phase, cause, count, has_csv={
     'supervised-menu-stays-open':('PHOTO_MENU','KAKAO_EXPORT_MENU_NOT_CLOSED',1,True),
     'supervised-photo-unassociated':('PHOTO_DOWNLOAD','KAKAO_ROOM_TRANSFER_UNASSOCIATED',2,True),
     'supervised-csv-button-unavailable':('CSV_DOWNLOAD','KAKAO_GUARD_CONTROL_NOT_FOUND',1,False),
   }[scenario]
   assert detail.read_text()==(
       f'phase={phase} code={cause} refused_photos=0 unassigned_photo=0'+chr(10))
   assert len(records)==count and bool(receipt.csv_capture_id)==has_csv
   if has_csv:
    csv_record=manager.run/receipt.csv_capture_id
    assert (csv_record/'payload.bin').read_bytes()==b'DATE,USER,MESSAGE'+bytes([10])
    saved=ManualDownloadResult.model_validate_json((csv_record/'result.json').read_bytes())
    assert saved.phase=='RECEIVED'
  else:
   assert receipt.state=='FILES_RECEIVED' and len(records)==2,receipt
   csv_path=manager.run/receipt.csv_capture_id
   assert (csv_path/'payload.bin').read_bytes()==b'DATE,USER,MESSAGE'+bytes([10])
   manual=ManualPageObservation.model_validate_json((csv_path/'page-observation.json').read_bytes())
   assert (manual.target.kind,manual.document.path)==('BLOB',intent.room_path)
   if scenario=='supervised-ambiguous':
    assert receipt.unresolved_photo_count==1 and not receipt.photo_capture_ids
    retained=next(row.parent for row in records if row.parent!=csv_path)
    unresolved=ManualPageObservation.model_validate_json((retained/'page-observation.json').read_bytes())
    assert unresolved.target.kind=='UNAVAILABLE' and unresolved.document is not None
    evidence=SupervisedSourceEvidence.decode(evidence_path.read_bytes()).verify_transfer_group(intent,receipt)
    assert len(evidence.photos)==1 and evidence.photos[0].scope=='ROOM_ONLY'
    assert (retained/'payload.bin').read_bytes()==b'synthetic download bytes'
   else:
    assert receipt.unresolved_photo_count==0 and len(receipt.photo_capture_ids)==1
    photo=manager.run/receipt.photo_capture_ids[0]
    assert (photo/'payload.bin').read_bytes()==b'synthetic download bytes'
    manual=ManualPageObservation.model_validate_json((photo/'page-observation.json').read_bytes())
    assert manual.target.path=='/api/profiles/p/chats/r/message/photo/image'
    if scenario=='supervised-drawer-backdrop':
     assert await page.evaluate('window.backdropClicks')==1
     assert await page.locator('#menu').is_hidden()
    if scenario=='supervised-hover-photo-control':
     assert await page.evaluate('window.previewMoves')==1
     await page.locator('#download').evaluate("(node)=>node.style.opacity='1'")
  if scenario=='supervised-repeated-window':
   histories=[path.read_bytes()]
   for number in range(2,7):
    later=SupervisedRoomStart.model_validate(intent.model_dump()|{
       'operation_id':'kakaosupervised_'+f'{number+10:032x}'}).at_slot(number)
    write_capture_receipt(control/(later.file_key+'.start.json'),later.encoded())
    later_path=manager.run/(later.file_key+'.result.json')
    async with asyncio.timeout(5):
     while not later_path.is_file():
      driver.advance(); await asyncio.sleep(.01)
    driver.advance()
    raw=later_path.read_bytes()
    newest=SupervisedRoomResult.decode(raw).verify_command(later)
    assert newest.state=='FILES_RECEIVED' and newest.control_restored
    assert newest.csv_capture_id and len(newest.photo_capture_ids)==1
    assert raw not in histories
    histories.append(raw)
   assert len(writes)==12 and path.read_bytes()==histories[0]
   assert context.pages==[page] and await page.evaluate('window.sameOriginalWindow')==17
   records=list(manager.run.glob('kakaodownload_*/result.json'))
   assert len(records)==12
  # The normal listener accepts the next user-initiated fixture download on the same window.
  await page.evaluate("document.querySelector('#menu').hidden=true")
  async with page.expect_download(timeout=10000) as pending:
   await page.locator('#download').click()
  await pending.value
  await asyncio.gather(*tuple(manager._tasks)); await asyncio.sleep(0)
  assert len(list(manager.run.glob('kakaodownload_*/result.json')))==len(records)+1
  assert await page.evaluate('window.danger')==0
  await driver.close(); await manager.close(); await context.close()
 print(json.dumps({'synthetic_real_chromium_redirect':'PASS','supervised':scenario}))

async def persistent_auto(command, root, incoming, outputs):
 request=AutoRoomCommand(command=command,space_key='synthetic',channel_key='p',room_key='r')
 profile=root/'empty-profile'; profile.mkdir(mode=0o700)
 start=manual_driver._start_playwright
 async def with_loopback_proxy():
  sdk=await start()
  chromium=sdk.chromium
  async def launch(profile_path, **options):
   assert profile_path==str(profile) and options['env']['HOME']==str(profile)
   assert options['headless'] and options['chromium_sandbox'] and options['accept_downloads']
   assert options['executable_path']==chromium.executable_path
   # Only this fixture supplies a proxy/certificate exception. DNS stays isolated.
   return await chromium.launch_persistent_context(
       profile_path, **options,**isolated_browser_options())
  return SimpleNamespace(stop=sdk.stop,chromium=SimpleNamespace(
      executable_path=chromium.executable_path,launch_persistent_context=launch))
 async def fixed_command(fence, stopping):
  assert not stopping.is_set() and fence==command.execution.fence
  return request
 with patch.object(manual_driver,'_start_playwright',with_loopback_proxy), \
      patch.object(manual_driver,'wait_for_room_command',fixed_command), \
      patch.object(manual_driver,'stage_room_workspace',lambda _: (incoming,outputs)), \
      patch.object(manual_driver.setup,'require_supervisor'), \
      patch.object(manual_driver.setup,'PROFILE',profile):
  sdk=await start()
  try:
   digest=manual_driver.setup.hash_executable(Path(sdk.chromium.executable_path))
   if sys.argv[2].startswith('auto-persistent-profile-'):
    await seed_headed_profile(profile,root,sdk)
  finally:
   await sdk.stop()
  config=manual_driver.setup.AutoSetup(command.execution.fence,digest)
  if sys.argv[2] in ('auto-persistent-other-page','auto-persistent-profile-session-only'):
   try:
    await manual_driver.run_auto(config,asyncio.Event())
   except BrowserRuntimeError as error:
    assert error.code=='KAKAO_AUTO_CHANNEL_NOT_CONFIRMED'
   else:
    raise AssertionError('a different page must not be read')
   assert not tuple(outputs.iterdir())
   print(json.dumps({'synthetic_real_chromium_redirect':'PASS','persistent_auto':'REFUSED'}))
   return
  await manual_driver.run_auto(config,asyncio.Event())
 evidence=(outputs/'open-room.json').read_bytes()
 proof=decode_open_room_download(evidence)
 assert proof.command_sha256==sha256(canonical_bytes(command.model_dump(mode='json')))
 assert proof.raw_csv.sha256==sha256((outputs/'source.csv').read_bytes())
 assert len(proof.photos)==1 and proof.unresolved_visible_bubbles==0
 photo=proof.photos[0]
 assert photo.document.path=='/space/synthetic/channel/p/chats/r'
 assert photo.target=='/api/profiles/p/chats/r/message/photo/image'
 assert photo.sha256==sha256((outputs.parent/photo.relative_path).read_bytes())
 assert b'NEVER_PERSIST_QUERY' not in evidence
 print(json.dumps({'synthetic_real_chromium_redirect':'PASS','persistent_auto':'PASS'}))

async def main():
 command=CaptureCommand.model_validate_json(sys.argv[3])
 with tempfile.TemporaryDirectory(prefix='kakao-redirect-test-',dir=Path.home()/'.cache') as folder:
  root=Path(folder); root.chmod(0o2750)
  if sys.argv[2].startswith(('manual','supervised')):
   fence=ProfileFence(schema_version='kakao-profile-fence/1.0',
       profile_id='kakaoprofile_'+'1'*32,browser_run_id='kakaobrowserrun_'+'2'*32,
       fence_epoch=1,mode='MANUAL')
   manager=ManualDownloads(fence,root=root)
   incoming=manager.incoming
  else:
   manager=None
   incoming=root/'incoming'; incoming.mkdir(mode=0o700); incoming.chmod(0o700)
   outputs=root/command.execution.attempt_id/'outputs'; outputs.mkdir(parents=True)
   outputs.chmod(0o750)
  if sys.argv[2].startswith('auto-persistent'):
   await persistent_auto(command,root,incoming,outputs)
   return
  async with async_playwright() as sdk:
   if sys.argv[2].startswith('supervised'):
    await visible_manual(sdk,root,manager,fence)
    return
   browser=await sdk.chromium.launch(headless=True,channel='chromium',
       downloads_path=str(incoming),proxy={'server':sys.argv[1]},
       args=['--disable-quic','--ignore-certificate-errors',
             '--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1'])
   context=await browser.new_context(accept_downloads=True,ignore_https_errors=True)
   page=await context.new_page()
   if manager: manager.subscribe(page)
   if not sys.argv[2].startswith('auto'):
    suffix='r' if sys.argv[2].startswith('manual-dom-') else 'room'
    await page.goto('https://business.kakao.com/space/synthetic/channel/p/chats/'+suffix)
   image_path='/api/profiles/p/chats/r/message/photo/image'
   if manager:
    async with page.expect_download(timeout=10000) as pending:
     assert await trigger_room_read_action(
       page, RoomReadAction.DOWNLOAD_IMAGE, channel_key='p', room_key='r', image_path=image_path)
    await pending.value
    await asyncio.gather(*tuple(manager._tasks)); await asyncio.sleep(0)
    assert manager.failure is None
    paths=list(manager.run.glob('kakaodownload_*/result.json')); assert len(paths)==1
    result=ManualDownloadResult.model_validate_json(paths[0].read_bytes())
    assert result.phase=='RECEIVED', result.error_code
    raw=(paths[0].parent/'page-observation.json').read_bytes()
    value=ManualPageObservation.model_validate_json(raw)
    assert value.status=='OBSERVED'
    if sys.argv[2]=='manual-direct-cdn' or sys.argv[2].startswith('manual-dom-'):
     assert value.target.kind=='UNAVAILABLE' and value.target.path is None
     assert (paths[0].parent/'payload.bin').read_bytes()==b'synthetic download bytes'
     decision=(paths[0].parent/'origin-diagnostic.txt').read_text()
     assert decision==('KAKAO_DOWNLOAD_ORIGIN mode=MANUAL '
        'code=INITIAL_PHOTO_REQUEST_NOT_OBSERVED candidates=0 '
        'source_get=NOT_CONFIRMED final_same_page=1 final_other_page=0'+chr(10))
     expected={'manual-direct-cdn':'UNAVAILABLE','manual-dom-link':'PHOTO_LINK',
               'manual-dom-preview':'DISPLAYED_IMAGE','manual-dom-other-query':'NONE',
               'manual-dom-multiple':'MULTIPLE_CARDS'}
     assert (paths[0].parent/'photo-dom-diagnostic.txt').read_text()==expected[sys.argv[2]]+chr(10)
    else:
     assert value.target.kind=='SAME_ORIGIN_PATH' and value.target.path==image_path
    document=value.document
   elif sys.argv[2] == 'scoped':
    destination=outputs/'photo.png'
    received=await receive_room_transfer(
      page, RoomReadAction.DOWNLOAD_IMAGE, channel_key='p', room_key='r',
      image_path=image_path, incoming=incoming, destination=destination)
    assert destination.read_bytes()==b'synthetic download bytes'
    assert received.payload.size_bytes==len(destination.read_bytes())
    assert (outputs/'photo.started').exists()
    document=received.document
    assert document is not None
    raw=document.model_dump_json().encode()
   elif sys.argv[2].startswith('room-direct-'):
    capture=await capture_open_room_attempt(
      page,command,channel_key='p',room_key='r',incoming=incoming,outputs=outputs)
    assert capture.error_code is None and capture.csv is not None, capture.error_code
    proof=decode_open_room_download((outputs/'open-room.json').read_bytes())
    assert isinstance(proof,OpenRoomDownloadReceiptV2)
    accepted=sys.argv[2] in {'room-direct-link','room-direct-preview'}
    if accepted:
     assert len(capture.photos)==len(proof.photos)==1
     assert capture.unresolved_visible_bubbles==proof.unresolved_visible_bubbles==0
     photo=proof.photos[0]
     assert photo.target==image_path
     assert (outputs.parent/photo.relative_path).read_bytes()==b'synthetic download bytes'
     assert photo.sha256==sha256((outputs.parent/photo.relative_path).read_bytes())
    else:
     missing=2 if sys.argv[2]=='room-direct-duplicate' else 1
     assert not capture.photos and not proof.photos
     assert capture.unresolved_visible_bubbles==proof.unresolved_visible_bubbles==missing
     assert len(proof.same_room_photos)==1
     unassigned=proof.same_room_photos[0]
     assert unassigned.relative_path=='outputs/photo-1.bin'
     assert (outputs/'photo-1.bin').read_bytes()==b'synthetic download bytes'
     assert unassigned.sha256==sha256((outputs/'photo-1.bin').read_bytes())
     assert 'target' not in unassigned.model_dump() and not (outputs/'photo-2.bin').exists()
    assert b'NEVER_PERSIST_QUERY' not in (outputs/'open-room.json').read_bytes()
    assert (outputs/'source.csv').read_bytes()==b'DATE,USER,MESSAGE'+bytes([10])
    assert proof.raw_csv.sha256==sha256((outputs/'source.csv').read_bytes())
    assert await page.evaluate('window.danger')==0
    await context.close(); await browser.close()
    print(json.dumps({'synthetic_real_chromium_redirect':'PASS',
        'direct_cdn':'MATCHED' if accepted else 'UNRESOLVED'}))
    return
   else:
    if sys.argv[2].startswith('auto'):
     direct=sys.argv[2].startswith('auto-popup-direct')
     wire=AutoRoomPopupCommand if direct else AutoRoomCommand
     request=wire(command=command,space_key='synthetic',channel_key='p',room_key='r')
     refusals={
       'auto-wrong-popup':'KAKAO_AUTO_ROOM_SELECTOR_UNVERIFIED',
       'auto-popup-direct-other-room':'KAKAO_AUTO_POPUP_TO_OTHER_DESTINATION',
       'auto-popup-direct-return-list':'KAKAO_AUTO_POPUP_TO_LIST_TARGET_VERIFIED',
       'auto-popup-direct-account':'KAKAO_AUTO_POPUP_AND_LIST_TO_ACCOUNT_ORIGIN',
       'auto-popup-direct-account-list-authenticated':'KAKAO_AUTO_POPUP_ACCOUNT_REDIRECT_WITH_VERIFIED_LIST',
       'auto-popup-direct-large-dom':'KAKAO_AUTO_ROOM_DOM_LIMIT',
       'auto-popup-direct-delayed-list':'KAKAO_AUTO_POPUP_TO_LIST_TARGET_VERIFIED',
     }
     if sys.argv[2] in refusals:
      try:
       await read_registered_room(page,request,incoming=incoming,outputs=outputs)
      except BrowserRuntimeError as error:
       assert error.code==refusals[sys.argv[2]],error.code
      else:
       raise AssertionError('wrong popup must not be read')
      redirected_to_list=sys.argv[2] in (
          'auto-popup-direct-return-list','auto-popup-direct-delayed-list',
          'auto-popup-direct-account-list-authenticated')
      clicks=0 if redirected_to_list else None if direct else 1
      assert await page.evaluate('window.roomClicks')==clicks
      assert (await page.evaluate('window.danger')) in (None,0)
      if sys.argv[2]=='auto-popup-direct-account':
       assert {p.name for p in outputs.iterdir()}=={ROOM_AUTH_REFUSAL_NAME}
       raw=(outputs/ROOM_AUTH_REFUSAL_NAME).read_bytes()
       result=CaptureResult.model_validate_json(raw)
       validate_capture_contract('result',result.model_dump(mode='json'))
       assert raw==canonical_bytes(result.model_dump(mode='json'))
       assert (result.execution,result.run_id,result.room_id)==(
           command.execution,command.run_id,command.room_id)
       assert result.command_sha256==sha256(canonical_bytes(command.model_dump(mode='json')))
       assert (result.status,result.error_code,result.report)==('FAILED','AUTH_REQUIRED',None)
      else:
       assert not tuple(outputs.iterdir())
      await context.close(); await browser.close()
      print(json.dumps({'synthetic_real_chromium_redirect':'PASS','wrong_popup':'REFUSED'}))
      return
     await read_registered_room(page,request,incoming=incoming,outputs=outputs)
     assert await page.evaluate('window.roomClicks')==(None if direct else 1)
    else:
     capture=await capture_open_room_attempt(
       page,command,channel_key='p',room_key='r',incoming=incoming,outputs=outputs)
     assert capture.error_code is None and capture.csv and len(capture.photos)==1
     assert capture.unresolved_visible_bubbles==int(sys.argv[2]=='room-photo-refused')
    evidence=(outputs/'open-room.json').read_bytes()
    proof=decode_open_room_download(evidence)
    assert (outputs/'source.csv').read_bytes()==b'DATE,USER,MESSAGE'+bytes([10])
    if sys.argv[2]=='room-photo-refused':
     assert proof.unresolved_visible_bubbles==1
     assert (outputs/'photo-2.started').is_file() and not (outputs/'photo-2.bin').exists()
    if sys.argv[2]=='auto-text':
     assert not proof.photos and not (outputs/'photo-1.bin').exists()
     document=proof.csv_document
    else:
     photo=proof.photos[0]
     assert (outputs.parent/photo.relative_path).read_bytes()==b'synthetic download bytes'
     assert photo.target==image_path
     assert photo.sha256==sha256((outputs.parent/photo.relative_path).read_bytes())
     document=photo.document
    assert document is not None
    if sys.argv[2] in ('auto-popup','auto-popup-direct'):
     assert document.path=='/space/synthetic/channel/p/chats/r'
    raw=document.model_dump_json().encode()
    assert proof.command_sha256==sha256(canonical_bytes(command.model_dump(mode='json')))
    assert proof.raw_csv.sha256==sha256((outputs/'source.csv').read_bytes())
    attempt_page=page if sys.argv[2]!='auto-popup' else context.pages[-1]
    try:
     await capture_open_room_attempt(
       attempt_page,command,channel_key='p',room_key='r',incoming=incoming,outputs=outputs)
    except BrowserRuntimeError as e:
     assert e.code=='KAKAO_ROOM_TRANSFER_ALREADY_STARTED'
    else:
     raise AssertionError('a prior attempt cannot run twice')
    assert (outputs/'open-room.json').read_bytes()==evidence
   assert document and not document.truncated
   assert all(word not in raw for word in (
       b'NEVER_CAPTURE',b'NEVER_PERSIST_QUERY',b'k.kakaocdn.net'))
   body=[n.text for n in document.nodes if 'txt_chat' in n.classes]
   assert body==['first line'+chr(10)+'second line'], repr(body)
   assert any(n.text=='01:29' for n in document.nodes)
   assert any(n.text=='time ' for n in document.nodes)
   assert await page.evaluate('window.danger')==0
   if manager: await manager.close()
   await context.close(); await browser.close()
   print(json.dumps({'synthetic_real_chromium_redirect':'PASS','direct_text':'PASS',
       'private_subtrees':'EXCLUDED','dangerous_clicks':0,'live_provider':'NOT_USED'}))
asyncio.run(main())
"""
    with ThreadingHTTPServer(("127.0.0.1", 0), Proxy) as server:
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            process = subprocess.run(
                [
                    str(PYTHON),
                    "-B",
                    "-c",
                    script,
                    f"http://127.0.0.1:{server.server_port}",
                    receiver,
                    command(inventory=inventory()).model_dump_json(),
                ],
                cwd=tmp_path,
                env={
                    "PATH": "/usr/bin:/bin",
                    "HOME": str(Path.home()),
                    "LANG": "C.UTF-8",
                    "TZ": "UTC",
                    "PYTHONNOUSERSITE": "1",
                    "PLAYWRIGHT_BROWSERS_PATH": str(BROWSERS),
                    "PYTHONPATH": ":".join(
                        str(ROOT / name)
                        for name in (
                            "packages/kakao_archive_contracts",
                            "services/kakao_archive_collector",
                        )
                    ),
                },
                capture_output=True,
                text=True,
                timeout=45,
                check=False,
                umask=0o077,
            )
        finally:
            server.shutdown()
            thread.join(timeout=3)
    assert process.returncode == 0, process.stderr
    if comparing:
        expected = {
            "identical": [False, True],
            "different": [False, True],
            "ignored": [True],
            "not-image": [False],
            "fragment": [],
        }
        assert comparison_gets == expected[receiver.removeprefix("supervised-query-compare-")]
    if query_photo:
        if receiver.endswith(("-direct", "-hidden-duplicate")):
            assert preserved_gets == []
        else:
            expected_query = QUERY[1:] + ("&other=1" if receiver.endswith("-other-query") else "")
            assert preserved_gets == [expected_query]
    result = json.loads(process.stdout)
    assert result["synthetic_real_chromium_redirect"] == "PASS"
    if receiver in {"auto-persistent", "auto-persistent-profile-handoff"}:
        assert result["persistent_auto"] == "PASS"
    elif receiver in {"auto-persistent-other-page", "auto-persistent-profile-session-only"}:
        assert result["persistent_auto"] == "REFUSED"
    elif receiver.startswith("auto-popup-direct"):
        assert POPUP in visited_chat_pages
        assert (LIST in visited_chat_pages) == (
            receiver
            in {
                "auto-popup-direct-return-list",
                "auto-popup-direct-delayed-list",
                "auto-popup-direct-account",
                "auto-popup-direct-account-list-authenticated",
            }
        )
