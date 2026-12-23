# SPDX-License-Identifier: GPL-3.0-or-later
"""Build the flight OSD fonts that n3_osd_font.h gives to the goggles.

    python tools/build_osd_fonts.py [preview folder]

Reads device/analog-sdr/osd_font_inav.png, the HD font of INAV Configurator (GPL-3.0,
resources/osd/digital/default/36x54 at commit 95504dc) with its cells put in one picture:
16 cells of 36x54 a row, cell number = INAV's character number. Writes the four files to
device/prebuilt/analog; afterwards update SHA256SUMS.txt there.

Betaflight numbers its characters differently, so BETAFLIGHT says which INAV cell shows
the same thing. What INAV's font does not have is drawn here, and so is
the artificial horizon. The home arrow gets its colour here. Nothing comes from DJI's font.
Needs Pillow.
"""

from __future__ import annotations

from pathlib import Path
import struct
import sys
import zlib

from PIL import Image, ImageChops, ImageDraw, ImageFilter

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "device" / "analog-sdr" / "osd_font_inav.png"
OUT = ROOT / "device" / "prebuilt" / "analog"
W, H, COLUMNS = 36, 54, 16
FINE = 8  # drawn this much larger, then reduced

# Betaflight character -> INAV character. Betaflight: src/main/drivers/osd_symbols.h,
# INAV: src/main/drivers/osd_symbols.h and its own getDJICharacter() table.
BETAFLIGHT = {
    0x01: 0x01,  # RSSI
    # The names are swapped: Betaflight's AH_RIGHT stands at the right side and points left.
    0x02: 0x12C, 0x03: 0x12D,
    0x04: 0x95, 0x05: 0x0A, 0x06: 0x1F, 0x07: 0x99,  # throttle, over home, volt, mAh
    0x0C: 0x82, 0x0D: 0x96, 0x0E: 0x97, 0x0F: 0x74,  # m, F, C, ft
    0x10: 0xFE, 0x11: 0x10,  # blackbox, home distance
    0x12: 0x8B,  # RPM, as in DJI's font. Newer Betaflight uses it for the headset signal.
    0x13: 0x131, 0x14: 0xAE, 0x15: 0xB0,  # sidebar, roll, pitch
    0x18: 0xC8, 0x19: 0xC9, 0x1A: 0xCA, 0x1B: 0xCB, 0x1C: 0xCC, 0x1D: 0xCD,  # compass bar
    0x1E: 0x08, 0x1F: 0x09,  # satellite
    0x24: 0xCE,  # MAX, as in DJI's font. Newer Betaflight uses it for a chequered flag.
    0x71: 0x75, 0x75: 0x15, 0x76: 0x16, 0x77: 0x19, 0x78: 0x1D,  # total distance, small arrows
    0x7A: 0xC2, 0x7B: 0x02, 0x7D: 0x83, 0x7E: 0x84, 0x7F: 0x159,  # temperature, LQ, km, miles, altitude
    0x89: 0x03, 0x98: 0x04, 0x99: 0x8D, 0x9A: 0x6A,  # latitude, longitude, ft/s, ampere
    0x9B: 0x9E, 0x9C: 0x9F, 0x9D: 0x91, 0x9E: 0x90, 0x9F: 0x8F,  # on time, fly time, mph, km/h, m/s
}
# Text has the same numbers, but INAV shows units at these four: drawn below.
BETAFLIGHT.update({c: c for c in range(0x20, 0x60) if c not in (0x22, 0x24, 0x27, 0x3F)})
# Home arrow: Betaflight starts at down and turns anticlockwise, INAV starts at up and turns clockwise.
BETAFLIGHT.update({0x60 + i: 0x13C + (8 - i) % 16 for i in range(16)})
BETAFLIGHT.update({0x90 + i: 0x63 + i for i in range(7)})  # battery, full to empty
BETAFLIGHT_CELLS = 160


def drawn(shapes, outline=1.5):
    """White shapes with a black outline. ``shapes`` gets a drawing function in cell pixels."""
    mask = Image.new("L", (W * FINE, H * FINE))
    pen = ImageDraw.Draw(mask)

    def shape(kind, points, **options):
        options = {k: round(v * FINE) if k in ("width", "radius") else v for k, v in options.items()}
        # Pillow's boxes include their last pixel.
        getattr(pen, kind)([round(v * FINE) - (i >= 2 and kind != "line") for i, v in enumerate(points)], **options)

    shapes(shape)
    dark = mask.filter(ImageFilter.MaxFilter(2 * round(outline * FINE) + 1))
    white, alpha = (m.resize((W, H), Image.Resampling.BOX) for m in (mask, ImageChops.lighter(mask, dark)))
    colour = Image.new("L", (W, H))
    colour.putdata([255 * w // a if a else 0 for w, a in zip(white.getdata(), alpha.getdata())])
    return Image.merge("RGBA", (colour, colour, colour, alpha))


def box(*points):
    return drawn(lambda s: s("rectangle", points, fill=255))


def horizon():
    """The artificial horizon at its nine heights, 6 pixels apart, so that the step to the next cell is the same.

    INAV's own is 6 pixels wide and was hardly visible on the goggles."""
    return [box(4, 1 + 6 * i, 32, 5 + 6 * i) for i in range(9)]


def home_arrows(source):
    """The 16 direction arrows. Straight ahead is green, and up to 45 degrees to each side a paler green."""
    cells = {}
    for i in range(16):
        green = {0: 1.0, 1: 0.6, 2: 0.3}.get(min(i, 16 - i), 0.0)
        r, g, b, a = cell(source, 0x13C + i).split()
        tinted = (c.point([round(v * (1 - green * (1 - part))) for v in range(256)])
                  for c, part in ((r, 0.0), (g, 0.92), (b, 0.2)))
        cells[0x13C + i] = Image.merge("RGBA", (*tinted, a))
    return cells


def inav_extras(source):
    cells = home_arrows(source)
    cells.update({0x14C + i: picture for i, picture in enumerate(horizon())})
    # The same line when the aircraft is banked more than 45 degrees: six places from left to right.
    cells.update({0x15A + i: box(1 + 6 * i, 7, 5 + 6 * i, 47) for i in range(6)})
    return cells


def betaflight_extras():
    cells = {0x80 + i: picture for i, picture in enumerate(horizon())}

    def ring(y, x=18, r=5):
        return drawn(lambda s: s("ellipse", (x - r, y - r, x + r, y + r), outline=255, width=2.5))

    # Stick overlay: the stick's place high, middle and low in a cell. The high one is also the degree sign.
    cells[0x08], cells[0x09], cells[0x0A] = ring(9), ring(27), ring(45)
    cells[0x16], cells[0x17] = box(17, -4, 19, H + 4), box(-4, 26, W + 4, 28)
    cells[0x0B] = drawn(lambda s: (s("rectangle", (17, -4, 19, H + 4), fill=255),
                                   s("rectangle", (-4, 26, W + 4, 28), fill=255)))
    cells[0x22] = drawn(lambda s: (s("rectangle", (11, 13, 15, 22), fill=255), s("rectangle", (21, 13, 25, 22), fill=255)))
    cells[0x27] = box(16, 13, 20, 22)
    cells[0x3F] = drawn(lambda s: (s("arc", (9, 14, 27, 32), start=180, end=450, fill=255, width=5),
                                   s("rectangle", (15.5, 27, 20.5, 35), fill=255),
                                   s("rectangle", (15.5, 38, 20.5, 43), fill=255)))
    cells[0x7C] = box(16, 9, 20, 45)
    # Speed: a dial with a needle.
    cells[0x70] = drawn(lambda s: (s("arc", (4, 17, 32, 45), start=170, end=370, fill=255, width=3.5),
                                   s("line", (18, 33, 25, 23), fill=255, width=3),
                                   s("ellipse", (15, 30, 21, 36), fill=255)))
    # Crosshair: three cells side by side.
    cells[0x72], cells[0x74] = box(14, 26, 24, 28), box(12, 26, 22, 28)
    cells[0x73] = drawn(lambda s: (s("ellipse", (10, 19, 26, 35), outline=255, width=2.5),
                                   s("rectangle", (1, 26, 7, 28), fill=255), s("rectangle", (29, 26, 35, 28), fill=255),
                                   s("rectangle", (17, 9, 19, 16), fill=255), s("rectangle", (17, 38, 19, 45), fill=255)))

    # Battery use bar: one frame across all cells.
    def bar(fill=0.0, left=False, x0=-4.0, x1=W + 4.0, wall=None):
        def shapes(s):
            for y in (14, 38):
                s("rectangle", (x0, y, x1, y + 2), fill=255)
            if fill:
                s("rectangle", (-4, 18, fill, 36), fill=255)
            for x in ([0] if left else []) + ([wall] if wall is not None else []):
                s("rectangle", (x, 14, x + 2, 40), fill=255)
        return drawn(shapes, 1)

    cells[0x8A], cells[0x8F] = bar(x0=30, wall=30), bar(x1=6, wall=4)
    cells[0x8B], cells[0x8C], cells[0x8D] = bar(W + 4), bar(W / 2), bar()
    cells[0x8E] = bar(left=True)
    # Main battery: an empty one with an exclamation mark.
    cells[0x97] = drawn(lambda s: (s("rounded_rectangle", (8, 8, 28, 50), radius=2, outline=255, width=2.5),
                                   s("rectangle", (14, 4, 22, 9), fill=255),
                                   s("rectangle", (16, 17, 20, 33), fill=255), s("rectangle", (16, 37, 20, 42), fill=255)))
    return cells


def cell(sheet, code):
    x, y = code % COLUMNS * W, code // COLUMNS * H
    return sheet.crop((x, y, x + W, y + H))


def sheet_of(cells, count, size):
    """One picture of ``count`` cells at the wanted size. Each cell is scaled alone, so none leaks into the next."""
    w, h = size[0] // COLUMNS, size[1] // (count // COLUMNS)
    out = Image.new("RGBA", size)
    for code, picture in cells.items():
        if picture.size != (w, h):
            picture = picture.convert("RGBa").resize((w, h), Image.Resampling.LANCZOS).convert("RGBA")
        out.paste(picture, (code % COLUMNS * w, code // COLUMNS * h))
    return out


def pack(data):
    """The engine's compression: LZW, 9 to 12 bits, low bits first, 0x100 clears, 0x101 ends."""
    out = bytearray()
    acc = bits = 0
    width, reader, started = 9, 0x102, False  # reader: how far the reader's table is

    def put(code):
        nonlocal acc, bits, width, reader, started
        acc |= code << bits
        bits += width
        while bits >= 8:
            out.append(acc & 255)
            acc >>= 8
            bits -= 8
        if started:
            reader += 1
            if reader == 1 << width and width < 12:
                width += 1
        started = True

    put(0x100)
    started = False
    table, free, current = {}, 0x102, data[0]
    for byte in data[1:]:
        code = table.get(current << 8 | byte)
        if code is not None:
            current = code
            continue
        put(current)
        table[current << 8 | byte] = free
        free += 1
        current = byte
        if free == 4094:  # before the reader's table is full
            put(0x100)
            width, reader, started = 9, 0x102, False
            table, free = {}, 0x102
    put(current)
    put(0x101)
    if bits:
        out.append(acc & 255)
    return bytes(out) + bytes(-len(out) % 4 + 4)


def fonts():
    with Image.open(SOURCE) as im:
        source = im.convert("RGBA")
    inav = {c: cell(source, c) for c in range(512)} | inav_extras(source)
    betaflight = {c: inav[n] for c, n in BETAFLIGHT.items()}
    extras = betaflight_extras()
    assert not extras.keys() & betaflight.keys()
    betaflight.update(extras)
    return {
        "n3_osd_inav_hd.n3f": sheet_of(inav, 512, (576, 1728)),
        "n3_osd_inav_auto.n3f": sheet_of(inav, 512, (704, 2112)),
        "n3_osd_bf_hd.n3f": sheet_of(betaflight, BETAFLIGHT_CELLS, (576, 540)),
        "n3_osd_bf_auto.n3f": sheet_of(betaflight, BETAFLIGHT_CELLS, (704, 660)),
    }


def main():
    for name, sheet in fonts().items():
        stream = pack(sheet.tobytes())
        head = struct.pack("<4s5I", b"N3OF", 1, *sheet.size, len(stream), zlib.crc32(stream))
        (OUT / name).write_bytes(head + stream)
        print(f"{name}: {len(head + stream)} bytes")
        if len(sys.argv) > 1:
            shown = Image.new("RGBA", sheet.size, (60, 85, 110, 255))
            shown.alpha_composite(sheet)
            shown.convert("RGB").save(Path(sys.argv[1]) / f"{name}.png")


if __name__ == "__main__":
    main()
