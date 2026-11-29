"""One private per-epoch inbox for the existing room and inventory wire schemas."""

import json
from datetime import datetime

from .auto_inventory_command import MAX_INVENTORY_COMMAND_BYTES, AutoInventoryCommand
from .auto_room_command import MAX_AUTO_ROOM_COMMAND_BYTES, AutoRoomInput, decode_auto_room_input
from .kakao_remote import ProfileFence

AUTO_BROWSER_COMMAND_BYTES = max(MAX_INVENTORY_COMMAND_BYTES, MAX_AUTO_ROOM_COMMAND_BYTES)
type AutoBrowserCommand = AutoRoomInput | AutoInventoryCommand


def decode_auto_browser_command(
    raw: bytes, fence: ProfileFence, now: datetime
) -> AutoBrowserCommand:
    if not 0 < len(raw) <= AUTO_BROWSER_COMMAND_BYTES:
        raise ValueError("KAKAO_AUTO_BROWSER_COMMAND_INVALID")
    try:
        header = json.loads(raw)
    except (RecursionError, ValueError):
        raise ValueError("KAKAO_AUTO_BROWSER_COMMAND_INVALID") from None
    if not isinstance(header, dict):
        raise ValueError("KAKAO_AUTO_BROWSER_COMMAND_INVALID")
    if header.get("schema_version") == "kakao-auto-room-inventory-command/1.0":
        return AutoInventoryCommand.decode(raw, fence, now)
    try:
        return decode_auto_room_input(raw, fence)
    except ValueError:
        raise ValueError("KAKAO_AUTO_ROOM_COMMAND_INVALID") from None
