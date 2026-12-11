"""Small TrueType and color-bitmap fonts written byte by byte, for text-engine tests that must not depend on the fonts a machine has."""

from __future__ import annotations

import struct
import zlib
from pathlib import Path

UNITS_PER_EM = 1000
ASCENT = 800
DESCENT = 200


def _checksum(data: bytes) -> int:
    padded = data + b"\0" * (-len(data) % 4)
    return sum(struct.unpack(f">{len(padded) // 4}I", padded)) & 0xFFFFFFFF


def _sfnt(tables: dict[bytes, bytes]) -> bytes:
    tags = sorted(tables)
    count = len(tags)
    power = 1
    while power * 2 <= count:
        power *= 2
    header = struct.pack(">IHHHH", 0x00010000, count, power * 16, power.bit_length() - 1, count * 16 - power * 16)
    offset = 12 + 16 * count
    records = b""
    body = b""
    for tag in tags:
        data = tables[tag]
        records += struct.pack(">4sIII", tag, _checksum(data), offset + len(body), len(data))
        body += data + b"\0" * (-len(data) % 4)
    font = bytearray(header + records + body)
    if b"head" in tables:
        at = font.find(b"head", 12, 12 + 16 * count)
        head = struct.unpack_from(">I", font, at + 8)[0]
        struct.pack_into(">I", font, head + 8, (0xB1B0AFBA - _checksum(bytes(font))) & 0xFFFFFFFF)
    return bytes(font)


def _name(family: str) -> bytes:
    strings = [(1, family), (2, "Regular"), (4, f"{family} Regular"), (6, family.replace(" ", ""))]
    storage = b""
    records = b""
    for name_id, text in strings:
        encoded = text.encode("utf-16-be")
        records += struct.pack(">HHHHHH", 3, 1, 0x409, name_id, len(encoded), len(storage))
        storage += encoded
    return struct.pack(">HHH", 0, len(strings), 6 + 12 * len(strings)) + records + storage


def _os2(first: int, last: int) -> bytes:
    return struct.pack(
        ">HhHHHhhhhhhhhhhh10sIIII4sHHHhhhHHIIhhHHH",
        4, 500, 400, 5, 0, 650, 600, 0, 75, 650, 600, 0, 350, 50, 250, 0, b"\0" * 10, 0, 0, 0, 0, b"BTRC",
        64 | 128, min(first, 0xFFFF), min(last, 0xFFFF), ASCENT, -DESCENT, 0, ASCENT, DESCENT, 1, 0, 500, 700, 0, 32, 1,
    )  # fmt: skip


def _head(loca_long: bool) -> bytes:
    return struct.pack(
        ">IIIIHHqqhhhhHHhhh", 0x00010000, 0x00010000, 0, 0x5F0F3CF5, 3, UNITS_PER_EM, 0, 0, 0, -DESCENT, UNITS_PER_EM,
        ASCENT, 0, 8, 2, 1 if loca_long else 0, 0,
    )  # fmt: skip


def _hhea(advance: int, metrics: int) -> bytes:
    return struct.pack(
        ">IhhhHhhhhhhhhhhhH", 0x00010000, ASCENT, -DESCENT, 0, advance, 0, 0, advance, 1, 0, 0, 0, 0, 0, 0, 0, metrics
    )


def _cmap(mapping: dict[int, int]) -> bytes:
    groups = b"".join(struct.pack(">III", cp, cp, glyph) for cp, glyph in sorted(mapping.items()))
    table = struct.pack(">HHIII", 12, 0, 16 + len(groups), 0, len(mapping)) + groups
    return struct.pack(">HHHHI", 0, 1, 3, 10, 12) + table


def _post() -> bytes:
    return struct.pack(">IIhhIIIII", 0x00030000, 0, -100, 50, 0, 0, 0, 0, 0)


def _rectangle(left: int, bottom: int, right: int, top: int) -> bytes:
    """One clockwise contour, every point on the curve, coordinates as 16-bit deltas."""
    points = [(left, bottom), (left, top), (right, top), (right, bottom)]
    xs = b""
    ys = b""
    x = y = 0
    for px, py in points:
        xs += struct.pack(">h", px - x)
        ys += struct.pack(">h", py - y)
        x, y = px, py
    return struct.pack(">hhhhhHH", 1, left, bottom, right, top, 3, 0) + b"\x01" * 4 + xs + ys


def outline_font(path: Path, family: str, glyphs: dict[int, tuple[int, int, int, int]], advance: int = 1000) -> Path:
    """A TrueType font that draws each code point as one filled rectangle (left, bottom, right, top) in font units."""
    order = sorted(glyphs)
    outlines = [b""] + [_rectangle(*glyphs[cp]) for cp in order]
    glyf = b""
    loca = []
    for outline in outlines:
        loca.append(len(glyf))
        glyf += outline + b"\0" * (-len(outline) % 4)
    loca.append(len(glyf))
    count = len(outlines)
    maxp = struct.pack(">IHHHHHHHHHHHHHH", 0x00010000, count, 4, 1, 0, 0, 2, 0, 0, 0, 0, 0, 0, 0, 0)
    hmtx = struct.pack(">HH", advance, 0) + b"".join(struct.pack(">Hh", advance, glyphs[cp][0]) for cp in order)
    tables = {
        b"OS/2": _os2(order[0], order[-1]),
        b"cmap": _cmap({cp: index + 1 for index, cp in enumerate(order)}),
        b"glyf": glyf,
        b"head": _head(True),
        b"hhea": _hhea(advance, count),
        b"hmtx": hmtx,
        b"loca": struct.pack(f">{len(loca)}I", *loca),
        b"maxp": maxp,
        b"name": _name(family),
        b"post": _post(),
    }
    path.write_bytes(_sfnt(tables))
    return path


def _png(width: int, height: int, rgba: tuple[int, int, int, int]) -> bytes:
    def chunk(kind: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)

    rows = b"".join(b"\0" + bytes(rgba) * width for _ in range(height))
    header = struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header) + chunk(b"IDAT", zlib.compress(rows)) + chunk(b"IEND", b"")


def color_font(path: Path, family: str, colors: dict[int, tuple[int, int, int, int]], ppem: int = 32) -> Path:
    """A CBDT font with one strike at `ppem` whose glyph for each code point is a square of one straight-alpha color."""
    order = sorted(colors)
    count = len(order) + 1
    side = ppem
    images = b""
    offsets = []
    for cp in order:
        offsets.append(len(images))
        png = _png(side, side, colors[cp])
        # Format 17: small metrics (height, width, bearingX, bearingY, advance), then the PNG.
        images += (
            struct.pack(">BBbbB", side, side, 0, side * ASCENT // UNITS_PER_EM, side)
            + struct.pack(">I", len(png))
            + png
        )
    offsets.append(len(images))
    cbdt = struct.pack(">I", 0x00030000) + images
    # One index subtable of format 1 (32-bit offsets) for glyphs 1..n, image format 17.
    subtable = struct.pack(">HHI", 1, 17, 4) + b"".join(struct.pack(">I", at) for at in offsets)
    array = struct.pack(">HHI", 1, len(order), 8)
    ascender = side * ASCENT // UNITS_PER_EM
    line = struct.pack(">bbBbbbbbbbbb", ascender, ascender - side, side, 0, 0, 0, 0, 0, 0, 0, 0, 0)
    strike_list = array + subtable
    strike = (
        struct.pack(">IIII", 8 + 48, len(strike_list), 1, 0)
        + line
        + line
        + struct.pack(">HHBBBb", 1, len(order), ppem, ppem, 32, 1)
    )
    cblc = struct.pack(">II", 0x00030000, 1) + strike + strike_list
    maxp = struct.pack(">IH", 0x00005000, count)
    hmtx = struct.pack(">Hh", UNITS_PER_EM, 0) * count
    tables = {
        b"CBDT": cbdt,
        b"CBLC": cblc,
        b"OS/2": _os2(order[0], order[-1]),
        b"cmap": _cmap({cp: index + 1 for index, cp in enumerate(order)}),
        b"head": _head(False),
        b"hhea": _hhea(UNITS_PER_EM, count),
        b"hmtx": hmtx,
        b"maxp": maxp,
        b"name": _name(family),
        b"post": _post(),
    }
    path.write_bytes(_sfnt(tables))
    return path
