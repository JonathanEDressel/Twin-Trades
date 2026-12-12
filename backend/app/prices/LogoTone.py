"""Logos are stored ready for the app's square tile. Cutouts (see-through background) are
flattened onto a padded tile: white, or dark for light-on-transparent logos (a white Visa
wordmark, say), which would otherwise vanish.

Pure Python over zlib: only 8-bit, non-interlaced PNGs are decoded, the image is capped at
1024x1024 and the inflated size is fixed up front, so a hostile file can't balloon. Anything
this doesn't understand is served unchanged.
"""
import struct
import zlib
from typing import Optional, Tuple

MAX_SIDE = 1024
DARK_TILE = (0x26, 0x30, 0x41)
_SIG = b"\x89PNG\r\n\x1a\n"
_CHANNELS = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}


def _chunks(data: bytes):
    pos = len(_SIG)
    while pos + 8 <= len(data):
        length, kind = struct.unpack(">I4s", data[pos:pos + 8])
        body = data[pos + 8:pos + 8 + length]
        if len(body) != length:
            return
        yield kind, body
        pos += 12 + length
        if kind == b"IEND":
            return


def decode_rgba(data: bytes) -> Optional[Tuple[int, int, bytearray]]:
    """(width, height, RGBA bytes) for an 8-bit, non-interlaced PNG; None for anything else."""
    if not data.startswith(_SIG):
        return None
    header = palette = trns = None
    idat = []
    for kind, body in _chunks(data):
        if kind == b"IHDR" and len(body) == 13:
            header = struct.unpack(">IIBBBBB", body)
        elif kind == b"PLTE":
            palette = body
        elif kind == b"tRNS":
            trns = body
        elif kind == b"IDAT":
            idat.append(body)
    if header is None:
        return None
    width, height, depth, ctype, _comp, _filter, interlace = header
    if depth != 8 or interlace != 0 or ctype not in _CHANNELS or not (0 < width <= MAX_SIDE and 0 < height <= MAX_SIDE):
        return None
    if ctype == 3 and not palette:
        return None
    bpp = _CHANNELS[ctype]
    stride = width * bpp
    expected = height * (stride + 1)
    try:
        inflater = zlib.decompressobj()
        raw = inflater.decompress(b"".join(idat), expected)
    except zlib.error:
        return None
    if len(raw) != expected:
        return None

    pixels = bytearray(height * stride)
    prev = bytearray(stride)
    for y in range(height):
        f = raw[y * (stride + 1)]
        line = bytearray(raw[y * (stride + 1) + 1:(y + 1) * (stride + 1)])
        if f == 1:
            for i in range(bpp, stride):
                line[i] = (line[i] + line[i - bpp]) & 0xFF
        elif f == 2:
            for i in range(stride):
                line[i] = (line[i] + prev[i]) & 0xFF
        elif f == 3:
            for i in range(stride):
                left = line[i - bpp] if i >= bpp else 0
                line[i] = (line[i] + ((left + prev[i]) >> 1)) & 0xFF
        elif f == 4:
            for i in range(stride):
                a = line[i - bpp] if i >= bpp else 0
                b = prev[i]
                c = prev[i - bpp] if i >= bpp else 0
                p = a + b - c
                pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
                pred = a if pa <= pb and pa <= pc else (b if pb <= pc else c)
                line[i] = (line[i] + pred) & 0xFF
        elif f != 0:
            return None
        pixels[y * stride:(y + 1) * stride] = line
        prev = line

    if ctype == 6:
        return width, height, pixels
    out = bytearray(width * height * 4)
    for i in range(width * height):
        if ctype == 2:
            r, g, b = pixels[i * 3:i * 3 + 3]
            a = 255
        elif ctype == 0:
            r = g = b = pixels[i]
            a = 255
        elif ctype == 4:
            r = g = b = pixels[i * 2]
            a = pixels[i * 2 + 1]
        else:  # palette
            idx = pixels[i]
            r, g, b = palette[idx * 3:idx * 3 + 3] if idx * 3 + 3 <= len(palette) else (0, 0, 0)
            a = trns[idx] if trns and idx < len(trns) else 255
        out[i * 4:i * 4 + 4] = bytes((r, g, b, a))
    return width, height, out


def is_light_on_clear(rgba: bytearray) -> bool:
    """Mostly see-through, and what shows is nearly all white or very light."""
    total = len(rgba) // 4
    visible = light = 0
    for i in range(0, len(rgba), 4):
        if rgba[i + 3] > 40:
            visible += 1
            if min(rgba[i], rgba[i + 1], rgba[i + 2]) > 215:
                light += 1
    if total == 0 or visible == 0 or visible > total * 0.9:
        return False
    return light >= visible * 0.85


def encode_rgb(width: int, height: int, rgb: bytes) -> bytes:
    def chunk(kind: bytes, body: bytes) -> bytes:
        return struct.pack(">I", len(body)) + kind + body + struct.pack(">I", zlib.crc32(kind + body) & 0xFFFFFFFF)

    stride = width * 3
    raw = b"".join(b"\x00" + rgb[y * stride:(y + 1) * stride] for y in range(height))
    return (_SIG + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw, 9)) + chunk(b"IEND", b""))


PAD = 0.14            # a cutout logo gets this much tile around it on each side
WHITE_TILE = (0xFF, 0xFF, 0xFF)


def is_cutout(rgba: bytearray) -> bool:
    """Has a see-through background (rather than its own square of colour)."""
    total = len(rgba) // 4
    clear = sum(1 for i in range(3, len(rgba), 4) if rgba[i] < 128)
    return total > 0 and clear > total * 0.05


def for_tile(data: bytes) -> bytes:
    """A logo ready to fill the app's square tile edge to edge.

    A logo with its own background is served unchanged. A cutout is flattened onto a
    padded tile: white, or dark when the logo is white or very light (it would vanish on
    white). Anything this can't decode is served unchanged."""
    decoded = decode_rgba(data)
    if decoded is None:
        return data
    width, height, rgba = decoded
    if not is_cutout(rgba):
        return data
    br, bg, bb = DARK_TILE if is_light_on_clear(rgba) else WHITE_TILE
    side = int(max(width, height) * (1 + 2 * PAD))
    ox, oy = (side - width) // 2, (side - height) // 2
    rgb = bytearray(bytes((br, bg, bb)) * (side * side))
    for y in range(height):
        for x in range(width):
            r, g, b, a = rgba[(y * width + x) * 4:(y * width + x) * 4 + 4]
            if a == 0:
                continue
            j = ((y + oy) * side + x + ox) * 3
            rgb[j] = (r * a + br * (255 - a)) // 255
            rgb[j + 1] = (g * a + bg * (255 - a)) // 255
            rgb[j + 2] = (b * a + bb * (255 - a)) // 255
    return encode_rgb(side, side, bytes(rgb))
