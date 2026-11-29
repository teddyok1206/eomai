"""Execute the exact inventory command in an already fenced browser, without downloads."""

import asyncio
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Protocol

from eom_kakao_archive_contracts.auto_inventory_command import AutoInventoryCommand
from eom_kakao_archive_contracts.auto_room_command import AutoRosterRoomCommand
from eom_kakao_archive_contracts.kakao_remote import ProfileFence

from .auto_room_browser import kakao_account_origin, write_auto_auth_refusal
from .manual_observation import download_page_path
from .profile import BrowserRuntimeError
from .room_list_observation import RoomListPage
from .room_list_traversal import VerifiedRosterList, collect_roster_observation

_ORIGIN = "https://business.kakao.com"
_LOAD_SECONDS = 10.0


class InventoryBrowserPage(RoomListPage, Protocol):
    async def goto(self, url: str, *, wait_until: str, timeout: float) -> object: ...


type InventoryAdapterFactory = Callable[[InventoryBrowserPage], VerifiedRosterList]


def verified_roster_adapter(
    command: AutoInventoryCommand | AutoRosterRoomCommand,
) -> InventoryAdapterFactory:
    """The installed collector selects the reviewed adapter, never a script from the inbox."""
    # No actual Kakao filter/readback or terminal signal has been verified yet.
    # Synthetic test adapters are not installed through this release selector.
    raise BrowserRuntimeError(
        "KAKAO_AUTO_INVENTORY_ADAPTER_UNVERIFIED"
        if isinstance(command, AutoInventoryCommand)
        else "KAKAO_AUTO_ROSTER_ADAPTER_UNVERIFIED"
    )


async def read_roster_inventory(
    page: InventoryBrowserPage,
    command: AutoInventoryCommand,
    *,
    fence: ProfileFence,
    stopping: asyncio.Event,
    build_adapter: InventoryAdapterFactory,
    outputs: Path,
) -> None:
    def require_current() -> None:
        if stopping.is_set():
            raise BrowserRuntimeError("KAKAO_ROSTER_STOPPED")
        try:
            command.require_current(fence, datetime.now(UTC))
        except ValueError as error:
            raise BrowserRuntimeError(str(error)) from None

    path = command.channel_path

    def require_route() -> None:
        require_current()
        if download_page_path(page) != path:
            if kakao_account_origin(page.url):
                write_auto_auth_refusal(command.command, outputs)
                raise BrowserRuntimeError("KAKAO_AUTO_INVENTORY_AUTH_REQUIRED")
            raise BrowserRuntimeError("KAKAO_AUTO_INVENTORY_ROUTE_UNCONFIRMED")

    require_current()
    try:
        await page.goto(_ORIGIN + path, wait_until="domcontentloaded", timeout=_LOAD_SECONDS * 1000)
    except Exception:
        raise BrowserRuntimeError("KAKAO_AUTO_CHANNEL_NAVIGATION_FAILED") from None
    require_route()
    await collect_roster_observation(
        command,
        fence=fence,
        driver=build_adapter(page),
        stopping=stopping,
        outputs=outputs,
        require_live_scope=require_route,
    )
