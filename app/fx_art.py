"""Pictures for the Efeitos page: an effect drawn as a pedal or amp (app/looks.py, as on the board) and its screen
as the G3 shows it (the art in the firmware, Zoom RLE 128x64, g3/cabir/zoom_rle.py), also inside a drawing of
the G3's three displays."""
import struct
import sys
from pathlib import Path

import numpy as np
from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QImage, QLinearGradient, QPainter, QPen, QPixmap, QRadialGradient
from PySide6.QtWidgets import QApplication

from . import effects
from .looks import look_for, paint_amp, paint_pedal, size_of

ROOT = Path(__file__).resolve().parent.parent
for _p in (ROOT / "g3", ROOT / "g3" / "cabir", ROOT / "g3" / "library", ROOT / "loader"):
    if str(_p) not in sys.path:
        sys.path.append(str(_p))

LCD_BG, LCD_INK = (150, 200, 220), (25, 35, 45)       # as g3/sim/pedal_sim.py
IMG_SCAN = (0xC0064000, 0xC006A000)                   # build_pedal.IMG_SCAN: the 117 image structs
IMG_TAG = 0x40800001
PAD = 16                                               # room for the drop shadow around a pedal

_pedals = {}
_screens = {}


# ------------------------------------------------------------------ pedal / amp
def pedal_pixmap(e, box_w, box_h, knobs=None):
    """Effect e drawn as on the board (default knobs), scaled to fit box_w x box_h (cached)."""
    key = (e.id, e.name, e.cat, box_w, box_h, tuple(knobs or ()))
    if key in _pedals:
        return _pedals[key]
    look = look_for(e)
    w, h, _z = size_of(look)
    z = min((box_w - 2) / (w + 2 * PAD), (box_h - 2) / (h + 2 * PAD))
    dpr = 2.0
    pm = QPixmap(int(box_w * dpr), int(box_h * dpr))
    pm.setDevicePixelRatio(dpr)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    p.setRenderHint(QPainter.SmoothPixmapTransform)
    p.translate((box_w - (w + 2 * PAD) * z) / 2, (box_h - (h + 2 * PAD) * z) / 2)
    p.scale(z, z)
    p.translate(PAD, PAD)
    vals = list(knobs) if knobs else [d for _, _, d in e.params]
    paint = paint_amp if look[0] == "amp" else paint_pedal
    try:
        paint(p, QApplication.font(), look, e, vals, True, None, effects.shown)
    finally:
        p.end()
    _pedals[key] = pm
    return pm


# ------------------------------------------------------------------ the G3's screen
def _image_structs(mem):
    out = {}
    for a in range(IMG_SCAN[0], IMG_SCAN[1], 4):
        w = mem.raw(a, 8)
        if len(w) == 8:
            i, tag = struct.unpack("<II", w)
            if i < 117 and tag == IMG_TAG and i not in out:
                out[i] = a
    return out


def g3_screen(mem, eid):
    """(pixels 64x128 with 1 = ink, [(x, y) of the value boxes]) of effect eid in the G3 2.10, or None."""
    from zoom_rle import decode, raw_to_pixels
    key = ("g3", id(mem), eid)
    if key in _screens:
        return _screens[key]
    structs = _screens.setdefault(("structs", id(mem)), None) or _image_structs(mem)
    _screens[("structs", id(mem))] = structs
    a = structs.get(eid)
    if a is None:
        return None
    w = struct.unpack("<14I", mem.raw(a, 56))
    raw, _ = decode(mem.raw(w[2], 2048))
    boxes = [(w[k] & 0xFF, (w[k] >> 8) & 0xFF) for k in (6, 9, 12)]
    out = (raw_to_pixels(raw), boxes)
    _screens[key] = out
    return out


def custom_screen(mem, e):
    """The screen of a PedalForge effect: CabIR's, a library pedal's (its screen.png), else None."""
    if e.name == "CabIR" and mem is not None:
        try:
            from make_art import build_art
            return build_art(mem)[1], []
        except Exception:                                    # noqa: BLE001
            return None
    try:
        import pedal_pkg
        from . import settings
        for m, path in pedal_pkg.listing(settings.DIR):
            short = str(m.get("short") or m.get("title") or "")[:7]
            if short and short == e.name:
                _, files = pedal_pkg.read(path)
                if "screen.png" in files:
                    img = QImage.fromData(files["screen.png"])
                    return img, []
    except Exception:                                        # noqa: BLE001
        pass
    return None


# 3x5 digits for the knob values in the boxes
DIG = {"0": "111101101101111", "1": "010110010010111", "2": "111001111100111", "3": "111001111001111",
       "4": "101101111001001", "5": "111100111001111", "6": "111100111101111", "7": "111001001001001",
       "8": "111101111101111", "9": "111101111001111", "-": "000000111000000", "+": "000010111010000"}


def lcd_image(pixels, boxes=(), values=(), scale=3):
    """An LCD picture (QImage) of 64x128 pixels, with values written in the knob boxes."""
    if isinstance(pixels, QImage):                           # a library pedal's screen.png, already drawn
        return pixels.scaled(128 * scale, 64 * scale, Qt.KeepAspectRatio, Qt.FastTransformation)
    p = np.array(pixels, np.uint8, copy=True)
    for (x, y), v in zip(boxes, values):
        s = str(v)
        wpx = 4 * len(s) - 1
        x0 = x + max(0, (20 - wpx) // 2)
        y0 = y + 3
        for ch in s:
            g = DIG.get(ch)
            if g and y0 + 5 <= 64 and x0 + 3 <= 128:
                for k, b in enumerate(g):
                    if b == "1":
                        p[y0 + k // 3, x0 + k % 3] ^= 1      # inverted: readable on dark boxes too
            x0 += 4
    rgb = np.where(p[..., None] == 1, np.array(LCD_INK, np.uint8), np.array(LCD_BG, np.uint8)).astype(np.uint8)
    rgb = np.ascontiguousarray(np.repeat(np.repeat(rgb, scale, 0), scale, 1))
    img = QImage(rgb.data, rgb.shape[1], rgb.shape[0], rgb.shape[1] * 3, QImage.Format_RGB888)
    return img.copy()


def screen_for(mem, e, values=None, scale=3):
    """QImage of effect e's screen with its default (or given) values, None when unknown."""
    if e.custom:
        s = custom_screen(mem, e)
    else:
        s = g3_screen(mem, e.id) if mem is not None else None
    if s is None:
        return None
    pixels, boxes = s
    vals = values if values is not None else [effects.shown(n, d) for n, _, d in e.params[:3]]
    return lcd_image(pixels, boxes, vals, scale)


# ------------------------------------------------------------------ the G3's face with its three displays
def g3_face(screens, chosen=1, width=760):
    """The G3's top as a drawing: three displays (QImage or None) with three knobs and a footswitch under each;
    `chosen` is lit. Returns a QPixmap."""
    W, H = 760.0, 330.0
    k = width / W
    dpr = 2.0
    pm = QPixmap(int(W * k * dpr), int(H * k * dpr))
    pm.setDevicePixelRatio(dpr)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    p.setRenderHint(QPainter.SmoothPixmapTransform, False)
    p.scale(k, k)
    body = QRectF(6, 6, W - 12, H - 12)
    g = QLinearGradient(0, 0, 0, H)
    g.setColorAt(0, QColor("#4a4d53"))
    g.setColorAt(0.08, QColor("#2c2e33"))
    g.setColorAt(1, QColor("#17181b"))
    p.setPen(QPen(QColor("#5d6066"), 1.5))
    p.setBrush(g)
    p.drawRoundedRect(body, 18, 18)
    f = QFont(QApplication.font())
    f.setPixelSize(15)
    f.setBold(True)
    f.setItalic(True)
    p.setFont(f)
    p.setPen(QColor("#d9dbe0"))
    p.drawText(QRectF(28, 16, 200, 24), Qt.AlignLeft | Qt.AlignVCenter, "G3")
    cell = (W - 60) / 3
    for n in range(3):
        x0 = 30 + n * cell
        lcd = QRectF(x0 + (cell - 200) / 2, 50, 200, 100)
        frame = lcd.adjusted(-8, -8, 8, 8)
        p.setPen(QPen(QColor("#0b0c0e"), 2))
        p.setBrush(QColor("#101114"))
        p.drawRoundedRect(frame, 6, 6)
        img = screens[n] if n < len(screens) else None
        if img is not None:
            p.drawImage(lcd, img)
        else:
            p.setBrush(QColor(*LCD_BG).darker(160))
            p.drawRect(lcd)
        if n != chosen:
            p.fillRect(lcd, QColor(0, 0, 0, 70))
        for j in range(3):                                   # knobs
            c = QPointF(lcd.left() + 30 + j * 70, 190)
            rg = QRadialGradient(c - QPointF(5, 6), 26)
            rg.setColorAt(0, QColor("#6a6d73"))
            rg.setColorAt(1, QColor("#1d1e22"))
            p.setPen(QPen(QColor("#0c0d0f"), 2))
            p.setBrush(rg)
            p.drawEllipse(c, 17, 17)
            p.setPen(QPen(QColor("#e8e9ec"), 2.2))
            p.drawLine(c, c + QPointF(0, -12))
        led = QPointF(lcd.center().x(), 232)                 # LED and footswitch
        p.setPen(Qt.NoPen)
        p.setBrush(QColor("#ff3b1f") if n == chosen else QColor("#3a1a16"))
        p.drawEllipse(led, 5, 5)
        sw = QPointF(lcd.center().x(), 276)
        rg = QRadialGradient(sw - QPointF(6, 8), 34)
        rg.setColorAt(0, QColor("#f2f3f5"))
        rg.setColorAt(1, QColor("#7b7f86"))
        p.setPen(QPen(QColor("#2a2c30"), 2))
        p.setBrush(rg)
        p.drawEllipse(sw, 26, 26)
    p.end()
    return pm


def thru_screen(mem):
    """The empty slot's screen (THRU), for the neighbours on g3_face."""
    return screen_for(mem, effects.Effect(effects.THRU, "THRU", 0, [], "thru")) if mem is not None else None
