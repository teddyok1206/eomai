"""Temporarily suspend RFB input without stopping the private X server or viewer."""

import asyncio
from collections.abc import Awaitable, Callable, Mapping
from pathlib import Path

from .profile import BrowserRuntimeError

INPUT_PARAMETERS = ("AcceptKeyEvents", "AcceptPointerEvents", "AcceptCutText")
# Preserve the original default X extension controls; only keyboard is newly overridable.
INPUT_OVERRIDE = ",".join(
    ("desktop", *INPUT_PARAMETERS, "SendCutText", "SendPrimary", "SetPrimary")
)
CONFIG = Path("/usr/bin/tigervncconfig")
_BLOCKED = ("0", "0", "0")
type InputSnapshot = tuple[str, str, str]
type ConfigCommand = Callable[[tuple[str, ...]], Awaitable[str]]


async def run_input_config(arguments: tuple[str, ...], environment: Mapping[str, str]) -> str:
    process = await asyncio.create_subprocess_exec(
        str(CONFIG),
        *arguments,
        env=environment,
        stdin=asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    try:
        output, error = await asyncio.wait_for(process.communicate(), timeout=1.0)
    except (TimeoutError, asyncio.CancelledError):
        if process.returncode is None:
            process.kill()
            await process.wait()
        raise
    if process.returncode != 0 or error or len(output) > 8:
        raise BrowserRuntimeError("KAKAO_SUPERVISED_INPUT_UNAVAILABLE")
    return output.decode("ascii").strip()


class XvncInputControl:
    """Verify all three parameters; an unverified restoration is not handback."""

    def __init__(self, run: ConfigCommand) -> None:
        self._run = run

    async def _read(self, name: str) -> str:
        value = await self._run(("-get", name))
        if value not in {"0", "1"}:
            raise BrowserRuntimeError("KAKAO_SUPERVISED_INPUT_UNAVAILABLE")
        return value

    async def snapshot(self) -> InputSnapshot:
        try:
            keyboard, pointer, clipboard = INPUT_PARAMETERS
            return (
                await self._read(keyboard),
                await self._read(pointer),
                await self._read(clipboard),
            )
        except (OSError, TimeoutError, UnicodeError):
            raise BrowserRuntimeError("KAKAO_SUPERVISED_INPUT_UNAVAILABLE") from None

    async def _apply(self, values: InputSnapshot) -> None:
        try:
            for name, value in zip(INPUT_PARAMETERS, values, strict=True):
                # TigerVNC's set call can fail with exit status zero. Check stderr and
                # round-trip each value; do not pass a batch with ambiguous results.
                await self._run(("-set", f"{name}={value}"))
        except (OSError, TimeoutError, UnicodeError):
            raise BrowserRuntimeError("KAKAO_SUPERVISED_INPUT_UNAVAILABLE") from None
        if await self.snapshot() != values:
            raise BrowserRuntimeError("KAKAO_SUPERVISED_INPUT_UNAVAILABLE")

    async def block(self) -> None:
        await self._apply(_BLOCKED)

    async def restore(self, values: InputSnapshot) -> None:
        try:
            await self._apply(values)
        except BrowserRuntimeError:
            raise BrowserRuntimeError("KAKAO_SUPERVISED_INPUT_RESTORE_UNCERTAIN") from None
