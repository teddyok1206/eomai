"""Admission of bounded, nonanimated PNG bytes for a native HWPX picture."""

from __future__ import annotations

import struct
import zlib
from collections.abc import Iterator

_PNG = b"\x89PNG\r\n\x1a\n"
_SAMPLES = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}
_ANCILLARY = {b"pHYs", b"gAMA", b"sRGB", b"bKGD", b"cHRM", b"sBIT", b"tIME", b"tRNS"}
_DECODE_CHUNK = 65536


def _chunks(payload: bytes) -> Iterator[tuple[bytes, memoryview]]:
    view = memoryview(payload)
    offset = len(_PNG)
    while offset < len(payload):
        if offset + 12 > len(payload):
            raise ValueError("PNG chunk truncated")
        length, kind = struct.unpack_from(">I4s", view, offset)
        end = offset + 12 + length
        if end > len(payload) or (
            zlib.crc32(view[offset + 4 : end - 4]) != struct.unpack_from(">I", view, end - 4)[0]
        ):
            raise ValueError("PNG chunk length or CRC differs")
        yield kind, view[offset + 8 : end - 4]
        offset = end


def read_external_ai_png_dimensions(payload: bytes) -> tuple[int, int]:
    """Check the entire bounded 8-bit raster without allocating decoded image bytes."""
    if not 45 <= len(payload) <= 5 * 1024**2 or not payload.startswith(_PNG):
        raise ValueError("PNG signature or byte limit differs")
    chunks = _chunks(payload)
    first, header = next(chunks, (b"", memoryview(b"")))
    if first != b"IHDR" or len(header) != 13:
        raise ValueError("PNG header missing")
    width, height, depth, color, compression, filtering, interlace = struct.unpack(
        ">IIBBBBB", header
    )
    if (
        not 1 <= width <= 5000
        or not 1 <= height <= 5000
        or width * height > 12_000_000
        or depth != 8
        or color not in _SAMPLES
        or any((compression, filtering, interlace))
    ):
        raise ValueError("PNG raster profile unsupported")
    stride = 1 + width * _SAMPLES[color]
    maximum = stride * height
    decoder = zlib.decompressobj()
    raster = 0
    has_palette, has_idat, ended = False, False, False
    for kind, data in chunks:
        if ended:
            raise ValueError("PNG data after IEND")
        if kind == b"IDAT":
            if decoder.eof or (color == 3 and not has_palette):
                raise ValueError("PNG data sequence invalid")
            has_idat = True
            for offset in range(0, len(data), _DECODE_CHUNK):
                remaining: bytes | memoryview = data[offset : offset + _DECODE_CHUNK]
                while remaining:
                    output = decoder.decompress(remaining, _DECODE_CHUNK)
                    remaining = decoder.unconsumed_tail
                    if (
                        decoder.unused_data
                        or raster + len(output) > maximum
                        or any(
                            output[index] > 4
                            for index in range((-raster) % stride, len(output), stride)
                        )
                    ):
                        raise ValueError("PNG raster size or filter differs")
                    raster += len(output)
        elif kind == b"PLTE":
            if (
                has_palette
                or has_idat
                or color in {0, 4}
                or not 3 <= len(data) <= 768
                or len(data) % 3
            ):
                raise ValueError("PNG palette invalid")
            has_palette = True
        elif kind == b"IEND":
            if data or not has_idat or not decoder.eof or raster != maximum:
                raise ValueError("PNG raster incomplete")
            ended = True
        elif has_idat or kind not in _ANCILLARY or len(data) > 256:
            raise ValueError("PNG auxiliary chunk unsupported")
    if not ended:
        raise ValueError("PNG end missing")
    return width, height
