#!/usr/bin/env python3
"""
make_font.py - writes gauge_font.h: the tuner gauge's glyphs (DejaVu Sans Bold, Bitstream Vera
license, the copy matplotlib ships), 1 bit per pixel, one uint16 per row (bit 15 = left column).

    python make_font.py
"""
from pathlib import Path

import matplotlib
from PIL import Image, ImageDraw, ImageFont

HERE = Path(__file__).resolve().parent
FONT = Path(matplotlib.get_data_path()) / "fonts" / "ttf" / "DejaVuSans-Bold.ttf"
LETTERS = "ABCDEFG"

# 3x5 characters (cents, octave)
SMALL = "0123456789-+c.Hz"
SMALL_ROWS = {
    "0": ["111", "101", "101", "101", "111"], "1": ["010", "110", "010", "010", "111"],
    "2": ["111", "001", "111", "100", "111"], "3": ["111", "001", "111", "001", "111"],
    "4": ["101", "101", "111", "001", "001"], "5": ["111", "100", "111", "001", "111"],
    "6": ["111", "100", "111", "101", "111"], "7": ["111", "001", "010", "010", "010"],
    "8": ["111", "101", "111", "101", "111"], "9": ["111", "101", "111", "001", "111"],
    "-": ["000", "000", "111", "000", "000"], "+": ["000", "010", "111", "010", "000"],
    "c": ["000", "111", "100", "100", "111"], ".": ["000", "000", "000", "000", "010"],
    "H": ["101", "101", "111", "101", "101"], "z": ["000", "111", "001", "010", "111"],
}


def glyphs(chars, size):
    """{char: rows (list of str of '0'/'1')} cropped to the ink, all with the same height
    (from the top of the tallest)."""
    f = ImageFont.truetype(str(FONT), size)
    img = Image.new("1", (64, 64), 0)
    out, top, bot = {}, 99, 0
    for ch in chars:
        d = ImageDraw.Draw(img)
        d.rectangle((0, 0, 63, 63), fill=0)
        d.text((4, 4), ch, font=f, fill=1)
        box = img.getbbox()
        top, bot = min(top, box[1]), max(bot, box[3])
        out[ch] = (img.copy(), box[0], box[2])
    return {ch: ["".join("1" if im.getpixel((x, y)) else "0" for x in range(x0, x1)) for y in range(top, bot)]
            for ch, (im, x0, x1) in out.items()}


def fit(chars, max_w):
    for size in range(30, 8, -1):
        g = glyphs(chars, size)
        if max(len(r[0]) for r in g.values()) <= max_w:
            return size, g
    raise SystemExit("no size fits")


def rows16(rows):
    return [int(r.ljust(16, "0"), 2) for r in rows]


def main():
    size, big = fit(LETTERS, 16)
    _, sharp = fit("#", 10)
    sharp = sharp["#"]
    h = len(next(iter(big.values())))
    lines = [f"/* gauge_font.h - written by make_font.py (DejaVu Sans Bold {size} px; '#' smaller) */",
             f"#define BIG_H {h}", f"#define SHARP_H {len(sharp)}", f"#define SHARP_W {len(sharp[0])}",
             "static const unsigned char big_w[7] = {" + ", ".join(str(len(big[c][0])) for c in LETTERS) + "};",
             f"static const unsigned short big_rows[7][BIG_H] = {{"]
    for c in LETTERS:
        lines.append("    {" + ", ".join(f"0x{v:04X}" for v in rows16(big[c])) + "},   /* " + c + " */")
    lines.append("};")
    lines.append("static const unsigned short sharp_rows[SHARP_H] = {" +
                 ", ".join(f"0x{v:04X}" for v in rows16(sharp)) + "};")
    small = [int("".join(SMALL_ROWS[c]), 2) for c in SMALL]
    lines.append(f"/* 3x5, 15 bits: row 0 in bits 14..12; order \"{SMALL}\" */")
    lines.append("static const unsigned short small_chr[16] = {" + ", ".join(f"0x{v:04X}" for v in small) + "};")
    (HERE / "gauge_font.h").write_text("\n".join(lines) + "\n", encoding="ascii")
    print(f"size {size}, height {h}, widths", {c: len(big[c][0]) for c in LETTERS}, "sharp", len(sharp[0]), "x", len(sharp))


if __name__ == "__main__":
    main()
