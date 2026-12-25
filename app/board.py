"""The pedalboard: each slot drawn as a pedal or an amp (looks from the mockup, no brand names
or logos), on wood, with cables between the jacks. Mouse wheel over a knob turns it, the
footswitch (or the amp's jewel light) turns the effect on and off, a click selects the slot."""
import math

from PySide6.QtCore import (QEasingCurve, QParallelAnimationGroup, QPoint, QPointF, QPropertyAnimation, QRect, QRectF,
                            QSize, Qt, Signal)
from PySide6.QtGui import (QBrush, QColor, QFont, QLinearGradient, QPainter, QPainterPath, QPen, QPixmap, QRegion)
from PySide6.QtWidgets import QGraphicsDropShadowEffect, QHBoxLayout, QLabel, QSizePolicy, QWidget

from .i18n import num, t
from . import effect_info, effects, theme

# ------------------------------------------------------------------ looks (app/looks.py, copied from the mockup)
from .looks import draw_knob, drop_shadow, font, lin, look_for, paint_amp, paint_pedal, size_of  # noqa: E402

COL_MIN, GAP, STRIP_H, CABLE_TOP = 144, 22, 50, 46


class SlotWidget(QWidget):
    """One slot of the board. Coordinates: the look is drawn unscaled and scaled by its zoom."""
    selected = Signal(int)
    toggled = Signal(int)
    turned = Signal(int, int, int)                  # slot, knob index, +1/-1
    drag_started = Signal(int, QPoint)              # slot, position in the board
    drag_moved = Signal(QPoint)
    drag_ended = Signal(QPoint)
    move_requested = Signal(int, int)               # keyboard: Ctrl+Left/Right swaps with the neighbour
    menu_requested = Signal(int, QPoint)            # right click: slot, global position
    clip_action = Signal(int, str)                  # keyboard: slot, "copy" | "paste" | "delete"

    def __init__(self, slot):
        super().__init__()
        self.slot = slot
        self.effect = None
        self.knobs = []
        self.on = True
        self.chosen = False
        self.active_knob = None
        self.stage_h = 200
        self.hits = []                              # [(QRectF in widget coords, ("knob", k) | ("switch",))]
        self.look = ("pedal", "std", ("#26272c", "#17181b"), "#f4f4f4", "black", ())
        w, h, z = size_of(self.look)
        self.dims = (w, h, z, w * z, h * z, max(COL_MIN, math.ceil(w * z)))
        self.lifted = False                         # being dragged: an outline stays in its place
        self.drop_target = False                    # a dragged pedal would land here
        self.press = None
        self.dragging = False
        self.setMouseTracking(True)
        self.setCursor(Qt.PointingHandCursor)
        self.setFocusPolicy(Qt.StrongFocus)

    def set_state(self, effect, knobs, on, chosen, active_knob=None):
        self.effect, self.knobs, self.on, self.chosen = effect, list(knobs), on, chosen
        self.active_knob = active_knob
        self.look = look_for(effect)
        w, h, z = size_of(self.look)
        self.dims = (w, h, z, w * z, h * z, max(COL_MIN, math.ceil(w * z)))
        self.setAccessibleName(f"Slot {self.slot + 1}: {effect.name}, {'ligado' if on else 'desligado'}")
        self.updateGeometry()
        self.update()

    def col_width(self):
        return self.dims[5]

    def scaled_height(self):
        return self.dims[4]

    def jacks(self):
        """x of the input and output jacks in widget coords, and their y."""
        w, h, z, bw, bh, col = self.dims
        off = (col - bw) / 2
        return off + 21, off + bw - 21

    def sizeHint(self):
        return QSize(self.dims[5], self.stage_h + STRIP_H + 12)

    def minimumSizeHint(self):
        return self.sizeHint()

    # ------------------------------------------------------------ painting
    def paintEvent(self, e):
        if self.effect is None:
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        w, h, z, bw, bh, col = self.dims
        off = (col - bw) / 2
        self.hits = []
        if self.chosen:
            p.setPen(QPen(QColor(theme.ACCENT), 3))
            p.setBrush(Qt.NoBrush)
            p.drawRoundedRect(QRectF(off - 6, -0 + 1.5, bw + 12, bh + 5), 12, 12)
        if self.lifted:
            p.setPen(QPen(QColor(240, 228, 210, 130), 2, Qt.DashLine))
            p.setBrush(QColor(0, 0, 0, 60))
            p.drawRoundedRect(QRectF(off + 2, 6, bw - 4, bh - 4), 10, 10)
            self._strip(p, col)
            return
        if self.drop_target:
            p.setPen(QPen(QColor(theme.ACCENT), 3, Qt.DashLine))
            p.setBrush(QColor(242, 178, 76, 40))
            p.drawRoundedRect(QRectF(off - 6, 1.5, bw + 12, bh + 5), 12, 12)
        p.save()
        p.translate(off, 4)
        p.scale(z, z)
        if not self.on:
            p.setOpacity(0.65)
        if self.effect.empty:
            self._empty(p, w, h)
        elif self.look[0] == "amp":
            self._amp(p, w, h)
        else:
            self._pedal(p, w, h)
        p.restore()
        self.hits = [(QRectF(off + r.left() * z, 4 + r.top() * z, r.width() * z, r.height() * z), what)
                     for r, what in self.hits]
        self._strip(p, col)

    def _empty(self, p, w, h):
        """Empty slot (THRU): a dashed outline where a pedal can go."""
        pen = QPen(QColor(240, 228, 210, 110), 2, Qt.DashLine)
        p.setPen(pen)
        p.setBrush(QColor(0, 0, 0, 50))
        p.drawRoundedRect(QRectF(4, 4, w - 8, h - 8), 12, 12)
        f = QFont(self.font())
        f.setPixelSize(15)
        f.setBold(True)
        p.setFont(f)
        p.setPen(QColor(240, 228, 210, 170))
        p.drawText(QRectF(0, h / 2 - 34, w, 30), Qt.AlignCenter, "+")
        f.setPixelSize(12)
        p.setFont(f)
        p.drawText(QRectF(0, h / 2 - 6, w, 40), Qt.AlignHCenter | Qt.AlignTop, t("slot vazio\nescolha na biblioteca", "empty slot\npick from the library"))

    def _pedal(self, p, w, h):
        self.hits += paint_pedal(p, self.font(), self.look, self.effect, self.knobs, self.on, self.active_knob,
                                 effects.shown)

    def _amp(self, p, w, h):
        self.hits += paint_amp(p, self.font(), self.look, self.effect, self.knobs, self.on, self.active_knob,
                               effects.shown)

    def _strip(self, p, col):
        r = QRectF(1, self.stage_h + 12, col - 2, STRIP_H - 6)
        p.setOpacity(1)
        p.setPen(QPen(QColor(theme.ACCENT if self.chosen else "#2a2b30"), 1))
        p.setBrush(QColor("#2a2418" if self.chosen else QColor(12, 12, 14, 220)))
        p.drawRoundedRect(r, 6, 6)
        f = QFont(self.font())
        f.setPixelSize(13)
        f.setBold(True)
        p.setFont(f)
        p.setPen(QColor("#f3f4f6"))
        p.drawText(r.adjusted(10, 5, -8, 0), Qt.AlignLeft | Qt.AlignTop,
                   p.fontMetrics().elidedText(self.effect.name, Qt.ElideRight, int(r.width() - 18)))
        f.setPixelSize(11)
        f.setBold(False)
        p.setFont(f)
        p.setPen(QColor("#b4b7bf"))
        cost = num(self.effect.cost) if not self.effect.empty else "0"
        text = f"{self.effect.cat_label} · slot {self.slot + 1} · {cost}"
        p.drawText(r.adjusted(10, 0, -8, -5), Qt.AlignLeft | Qt.AlignBottom,
                   p.fontMetrics().elidedText(text, Qt.ElideMiddle, int(r.width() - 18)))

    # ------------------------------------------------------------ input
    def _hit(self, pos):
        for r, what in self.hits:
            if r.contains(QPointF(pos)):
                return what
        return None

    def pedal_rect(self):
        """Where the pedal itself is drawn (without the label strip), in widget coords."""
        return QRect(0, 0, self.dims[5], int(self.stage_h + 2))

    def mousePressEvent(self, e):
        if e.button() == Qt.RightButton:
            self.setFocus()
            self.selected.emit(self.slot)
            self.menu_requested.emit(self.slot, e.globalPosition().toPoint())
            return
        if e.button() != Qt.LeftButton:
            return
        what = self._hit(e.position())
        self.press = (e.position().toPoint(), what)
        self.dragging = False
        if what and what[0] == "switch":
            self.toggled.emit(self.slot)
        self.selected.emit(self.slot)

    def mouseReleaseEvent(self, e):
        if self.dragging:
            self.dragging = False
            self.drag_ended.emit(self.mapToParent(e.position().toPoint()))
        self.press = None

    def wheelEvent(self, e):
        what = self._hit(e.position())
        if what and what[0] == "knob" and e.angleDelta().y():
            self.turned.emit(self.slot, what[1], 1 if e.angleDelta().y() > 0 else -1)
            e.accept()
        else:
            e.ignore()

    def mouseMoveEvent(self, e):
        if self.press and e.buttons() & Qt.LeftButton:
            pos = e.position().toPoint()
            start, what = self.press
            if self.dragging:
                self.drag_moved.emit(self.mapToParent(pos))
                return
            if (pos - start).manhattanLength() > 8 and not (what and what[0] == "knob"):
                self.dragging = True
                self.setCursor(Qt.ClosedHandCursor)
                self.drag_started.emit(self.slot, self.mapToParent(start))
                self.drag_moved.emit(self.mapToParent(pos))
            return
        what = self._hit(e.position())
        if what and what[0] == "knob" and what[1] < len(self.effect.params):
            name, mx, _ = self.effect.params[what[1]]
            val = self.knobs[what[1]]
            if name == "CAB" and self.effect.cat == "amp" and not self.effect.custom:
                self.setToolTip(f"CAB: {val} · {effects.cab_shown(val)} · " + t("roda do mouse gira", "mouse wheel turns it"))
            else:
                tip = effect_info.knob_tip(self.effect, what[1])
                self.setToolTip(t(f"{name}: {effects.shown(name, val)} (de {effects.shown(name, mx)}) · "
                                "roda do mouse gira", f"{name}: {effects.shown(name, val)} (of {effects.shown(name, mx)}) · mouse wheel turns it")
                                + (f"\n{tip}" if tip else ""))
            self.setCursor(Qt.SizeVerCursor)
        else:
            self.setToolTip(t("Clique para editar · arraste para trocar de lugar", "Click to edit · drag to move it")
                            + (t(" · clique no footswitch para ligar/desligar", " · click the footswitch to turn it on/off") if what else ""))
            self.setCursor(Qt.PointingHandCursor if what else Qt.OpenHandCursor)

    def keyPressEvent(self, e):
        ctrl = bool(e.modifiers() & Qt.ControlModifier)
        if ctrl and e.key() in (Qt.Key_C, Qt.Key_V):
            self.clip_action.emit(self.slot, "copy" if e.key() == Qt.Key_C else "paste")
        elif e.key() == Qt.Key_Delete:
            self.clip_action.emit(self.slot, "delete")
        elif e.key() in (Qt.Key_Space, Qt.Key_Return):
            self.toggled.emit(self.slot)
        elif e.modifiers() & Qt.ControlModifier and e.key() in (Qt.Key_Left, Qt.Key_Right):
            self.move_requested.emit(self.slot, self.slot + (1 if e.key() == Qt.Key_Right else -1))
        else:
            super().keyPressEvent(e)


def plan_drop(x, order, a, spans, fixed=(), pad=GAP / 2):
    """Where slot a, being dragged, lands if let go at x. order: the slots in the order shown (a's own
    place is the gap left open for it); spans[k]: (left, right) where slot k is shown now.
    Over the middle of another slot: ("swap", b). Near its left or right edge: ("order", new order),
    a goes before or after it and the slots between shift one place. Over the gap: ("order", order).
    None: nowhere (keep what was planned). Slots in fixed (the G5's slot 9) never move."""
    for k in order:
        left, right = spans[k]
        if not left - pad <= x <= right + pad:
            continue
        if k == a:
            return ("order", list(order))
        rel = (x - left) / max(1, right - left)
        if k in fixed or a in fixed or 0.3 <= rel <= 0.7:
            return ("swap", k)
        rest = [s for s in order if s != a]
        rest.insert(rest.index(k) + (rel > 0.7), a)
        if any(rest[f] != f for f in fixed if f < len(rest)):
            return None
        return ("order", rest)
    return None


def final_order(n, a, drop):
    """The slots' order after the drop: a swapped with b, or the order planned (None: as it was)."""
    order = list(range(n))
    if drop and drop[0] == "swap":
        order[a], order[drop[1]] = drop[1], a
    elif drop:
        order = list(drop[1])
    return order


class Board(QWidget):
    """Wood board with the slots in a row and the cables between them. While a pedal is dragged the
    others slide to show the new order: dropped between two pedals it moves there and the ones
    between shift one place (moved(a, to)); dropped on the middle of a pedal the two swap places
    (swapped(a, b)). The signals are sent when the animation ends."""
    swapped = Signal(int, int)
    moved = Signal(int, int)                        # slot, the place it gets

    def __init__(self, n=6):
        super().__init__()
        self.slots = [SlotWidget(k) for k in range(n)]
        self.floating = None                        # (slot, QLabel, offset) while dragging
        self.order = None                           # the slots in the order shown while dragging
        self.drop = None                            # plan_drop()'s answer for where the pedal is now
        self.fixed = ()                             # slots that never move (the G5's slot 9)
        self.anim = None
        self.slide = None
        for s in self.slots:
            s.drag_started.connect(self._drag_start)
            s.drag_moved.connect(self._drag_move)
            s.drag_ended.connect(self._drag_end)
            s.move_requested.connect(self._keyboard_move)
        row = QHBoxLayout(self)
        row.setContentsMargins(18, CABLE_TOP, 18, 10)
        row.setSpacing(GAP)
        for s in self.slots:
            row.addWidget(s, 0, Qt.AlignTop)
        self.output = OutputPedal()                 # "Saída": after the slots, never dragged
        row.addWidget(self.output, 0, Qt.AlignTop)
        row.addStretch(1)
        self.setSizePolicy(QSizePolicy.Minimum, QSizePolicy.Fixed)

    def set_count(self, n):
        """Shows only the first n slots (the G3 has 6, the G5 9); the board is built with the most."""
        self.all_slots = getattr(self, "all_slots", self.slots)
        self.slots = self.all_slots[:n]
        for k, s in enumerate(self.all_slots):
            s.setVisible(k < n)
        self.relayout()

    def relayout(self):
        stage = max(s.scaled_height() for s in self.slots) + 8
        for s in self.slots + [self.output]:
            s.stage_h = stage
            s.setFixedSize(s.sizeHint())
        self.setFixedHeight(int(stage + STRIP_H + 12 + CABLE_TOP + 10))
        self.update()

    # ------------------------------------------------------------ drag, swap and move
    def _lift(self, slot):
        """A floating copy of the slot's pedal, above everything, with a shadow."""
        s = self.slots[slot]
        lab = QLabel(self)
        r = s.pedal_rect()
        dpr = s.devicePixelRatioF()
        pm = QPixmap(int(r.width() * dpr), int(r.height() * dpr))
        pm.setDevicePixelRatio(dpr)
        pm.fill(Qt.transparent)                     # grab() would paint a white background
        s.render(pm, QPoint(), QRegion(r), QWidget.RenderFlag.DrawChildren)
        lab.setPixmap(pm)
        lab.setFixedSize(r.size())
        lab.setAttribute(Qt.WA_TranslucentBackground)
        lab.setAttribute(Qt.WA_TransparentForMouseEvents)
        shadow = QGraphicsDropShadowEffect(lab)
        shadow.setBlurRadius(28)
        shadow.setOffset(0, 12)
        shadow.setColor(QColor(0, 0, 0, 170))
        lab.setGraphicsEffect(shadow)
        lab.move(s.pos())
        lab.show()
        lab.raise_()
        s.lifted = True
        s.update()
        return lab

    def _xs(self, order):
        """x of each slot when shown in this order (the columns keep their widths)."""
        xs, x = {}, self.layout().contentsMargins().left()
        for k in order:
            xs[k] = x
            x += self.slots[k].width() + GAP
        return xs

    def _moves(self, order):
        xs = self._xs(order)
        return [(self.slots[k], QPoint(xs[k], self.slots[k].y())) for k in order]

    def _drag_start(self, slot, pos):
        if self.anim is not None or self.floating is not None or self.slots[slot].effect is None:
            return
        lab = self._lift(slot)
        self.floating = (slot, lab, pos - self.slots[slot].pos() + QPoint(0, 8))   # lifted a little
        self.order = list(range(len(self.slots)))
        self.drop = None
        self.update()

    def _mark(self, target):
        for s in self.slots:
            if s.drop_target != (s.slot == target):
                s.drop_target = s.slot == target
                s.update()

    def _drag_move(self, pos):
        if not self.floating:
            return
        slot, lab, off = self.floating
        lab.move(pos - off)
        xs = self._xs(self.order)
        spans = {k: (xs[k], xs[k] + self.slots[k].width()) for k in self.order}
        drop = plan_drop(pos.x(), self.order, slot, spans, self.fixed)
        if drop is None or drop == self.drop:
            return
        self.drop = drop
        self._mark(drop[1] if drop[0] == "swap" else None)
        if drop[0] == "order" and drop[1] != self.order:
            self.order = drop[1]
            self._slide(self._moves(self.order))

    def _slide(self, moves):
        """The pedals not dragged glide to their new places (the open gap goes with them)."""
        if self.slide is not None:
            self.slide.stop()
        self.slide = self._group(moves, 170, QEasingCurve.OutCubic)
        self.slide.start()

    def _drag_end(self, pos):
        if not self.floating:
            return
        slot, lab, _ = self.floating
        self.floating = None
        order = final_order(len(self.slots), slot, self.drop)
        if self.drop and self.drop[0] == "swap":
            self._settle(slot, lab, order, ("swap", slot, self.drop[1]))
        elif order != list(range(len(self.slots))):
            self._settle(slot, lab, order, ("move", slot, order.index(slot)))
        else:                                       # dropped where it was or nowhere: back to its place
            self._settle(slot, lab, order, None)

    def swap_animated(self, a, b):
        """Swap slots a and b with the same animation as a drag on the board (signal chain)."""
        if a != b and self.anim is None and self.floating is None:
            self._settle(a, self._lift(a), final_order(len(self.slots), a, ("swap", b)), ("swap", a, b))

    def move_animated(self, a, to):
        """Slot a goes to place `to` and the ones between shift one place (signal chain)."""
        if a != to and self.anim is None and self.floating is None:
            order = [k for k in range(len(self.slots)) if k != a]
            order.insert(to, a)
            self._settle(a, self._lift(a), order, ("move", a, to))

    def _keyboard_move(self, a, b):
        if 0 <= b < len(self.slots) and self.anim is None and self.floating is None:
            self.swap_animated(a, b)

    def _settle(self, a, lab, order, done):
        """The dragged pedal lands in its new place and the others glide to theirs; then the
        editor is told (done: ("swap", a, b) | ("move", a, to) | None)."""
        if self.slide is not None:
            self.slide.stop()
            self.slide = None
        moves = self._moves(order)
        y = self.slots[a].y()
        if done and done[0] == "swap":
            self.slots[done[2]].raise_()            # the other pedal passes over the ones between
        lab.raise_()
        moves.append((lab, QPoint(self._xs(order)[a], y)))
        ease = QEasingCurve.InOutCubic if done else QEasingCurve.OutBack
        self.anim = self._group(moves, 300 if done else 200, ease)
        self.anim.finished.connect(lambda: self._finish(lab, done))
        self.anim.start()

    def _group(self, moves, ms, ease):
        group = QParallelAnimationGroup(self)
        for w, end in moves:
            an = QPropertyAnimation(w, b"pos", group)
            an.setDuration(ms)
            an.setEndValue(end)
            an.setEasingCurve(ease)
            an.valueChanged.connect(lambda _v: self.update())    # the cables follow the pedals
            group.addAnimation(an)
        return group

    def _finish(self, lab, done):
        self.anim = None
        self.order = self.drop = None
        self._mark(None)
        if done and done[0] == "swap":
            self.swapped.emit(done[1], done[2])     # the editor updates the slots (and relayouts) first
        elif done:
            self.moved.emit(done[1], done[2])
        for s in self.slots:
            if s.lifted:
                s.lifted = False
                s.update()
        lab.hide()
        lab.deleteLater()
        lay = self.layout()                         # every slot back where the layout puts it
        lay.invalidate()
        lay.activate()
        self.update()

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        r = QRectF(self.rect())
        g = QLinearGradient(0, 0, r.width(), 0)
        for stop, c in ((0, "#4f331f"), (0.28, "#6a4429"), (0.55, "#5a3a23"), (0.8, "#6d462a"), (1, "#523520")):
            g.setColorAt(stop, QColor(c))
        p.fillRect(r, QBrush(g))
        p.setPen(QPen(QColor(0, 0, 0, 56), 2))
        for y in range(52, int(r.height()), 52):
            p.drawLine(0, y, int(r.width()), y)
        p.setPen(QPen(QColor(255, 255, 255, 7), 1))
        for x in range(0, int(r.width()), 9):
            p.drawLine(x, 0, x, int(r.height()))
        # cables over the top: from each output jack to the next input jack
        cord = QPen(QColor("#0f0f10"), 5, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)
        jack_pts = []
        for s in sorted(self.slots, key=lambda s: s.x()):     # in the order shown (they slide while dragging)
            if s.effect is None:
                continue
            a, b = s.jacks()
            ox = s.x()
            amp = s.look[0] == "amp"
            y = s.y() + 4 + (9 * s.dims[2] if amp else 0)
            jack_pts.append((ox + a, ox + b, y))
        p.setPen(cord)
        p.setBrush(Qt.NoBrush)
        top = CABLE_TOP - 34
        for i, (ain, aout, y) in enumerate(jack_pts):
            if i == 0:
                path = QPainterPath(QPointF(0, top + 6))
                path.cubicTo(QPointF(ain - 30, top + 6), QPointF(ain, top), QPointF(ain, y - 2))
                p.drawPath(path)
            out = self.output                       # the last cable ends in the "Saída" pedal
            nxt = jack_pts[i + 1][0] if i + 1 < len(jack_pts) else out.x() + out.jack_x()
            ny = jack_pts[i + 1][2] if i + 1 < len(jack_pts) else out.y() + 8
            path = QPainterPath(QPointF(aout, y - 2))
            path.cubicTo(QPointF(aout, top - 4), QPointF(nxt, top - 4), QPointF(nxt, ny - 2))
            p.drawPath(path)
        for ain, aout, y in jack_pts:
            for x in (ain, aout):
                p.setPen(QPen(QColor(0, 0, 0, 140), 1))
                p.setBrush(lin(x - 5, 0, x + 5, 0, [(0, "#7c8087"), (0.45, "#e3e5e8"), (1, "#7c8087")]))
                p.drawRoundedRect(QRectF(x - 5, y - 14, 10, 16), 2, 2)


class LevelKnob(QWidget):
    """Patch level knob behaviour shared by the board's "Saída" pedal and the chain strip's SAÍDA: mouse wheel
    turns it (turned: +1/-1, the editor applies the wheel settings), dragging up/down sets it (if drag is on)
    and a double click puts it back at 100 (level_set). value None: no patch, greyed out."""
    turned = Signal(int)
    level_set = Signal(int)
    DEFAULT = 100

    def __init__(self, mx=120, drag=True):
        super().__init__()
        self.mx, self.value, self.drag = mx, None, drag
        self.press = None                           # (y, value) while dragging the knob
        self.setMouseTracking(True)

    def knob_centre(self):
        raise NotImplementedError

    def knob_size(self):
        raise NotImplementedError

    def set_level(self, value):
        self.value = value
        self.setToolTip(t(f"Nível do patch: {value} (de {self.mx}) · roda do mouse"
                          + (" ou arraste para cima/baixo" if self.drag else "") + " · duplo clique volta a 100 · "
                          "fica gravado com Salvar no pedal",
                          f"Patch level: {value} (of {self.mx}) · mouse wheel" + (" or drag up/down" if self.drag else "")
                          + " · double click goes back to 100 · kept with Save to pedal") if value is not None else
                        t("Nível do patch (sem patch aberto)", "Patch level (no patch open)"))
        self.update()

    def _on_knob(self, pos):
        c = self.knob_centre()
        return math.hypot(pos.x() - c.x(), pos.y() - c.y()) <= self.knob_size() / 2 + 8

    def wheelEvent(self, e):
        if self.value is not None and e.angleDelta().y():
            self.turned.emit(1 if e.angleDelta().y() > 0 else -1)
        e.accept()

    def mousePressEvent(self, e):
        if self.drag and self.value is not None and e.button() == Qt.LeftButton and self._on_knob(e.position()):
            self.press = (e.position().y(), self.value)
            self.update()

    def mouseMoveEvent(self, e):
        if self.press is not None:
            y0, v0 = self.press
            value = max(0, min(self.mx, int(round(v0 + (y0 - e.position().y()) / 2))))   # 2 px per step
            if value != self.value:
                self.level_set.emit(value)
            return
        on = self.value is not None and self._on_knob(e.position())
        self.setCursor((Qt.SizeVerCursor if self.drag else Qt.PointingHandCursor) if on else Qt.ArrowCursor)

    def mouseReleaseEvent(self, e):
        if self.press is not None:
            self.press = None
            self.update()

    def mouseDoubleClickEvent(self, e):
        if self.value is not None and self._on_knob(e.position()):
            self.level_set.emit(self.DEFAULT)


class OutputPedal(LevelKnob):
    """"Saída": the board's last piece, after the slots (it scrolls with them; the chain strip's SAÍDA has the same
    knob always in sight). A graphite pedal with the patch level knob, no footswitch; the last cable ends in its
    jack. It never takes part in dragging the pedals."""
    COL, BW, BH, KNOB = 132, 104, 168, 50

    def __init__(self, mx=120):
        super().__init__(mx, drag=True)
        self.stage_h = 0                            # set by Board.relayout, like the slots
        self.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)

    def sizeHint(self):
        return QSize(self.COL, int(self.stage_h + STRIP_H + 12))

    def minimumSizeHint(self):
        return self.sizeHint()

    def body(self):
        return QRectF((self.COL - self.BW) / 2, 6, self.BW, self.BH)

    def jack_x(self):
        return self.body().left() + 21

    def knob_centre(self):
        return QPointF(self.body().center().x(), self.body().top() + 52)

    def knob_size(self):
        return self.KNOB

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        on = self.value is not None
        r = self.body()
        path = QPainterPath()
        path.addRoundedRect(r, 9, 9)
        drop_shadow(p, path, 6, 10, 0.5)
        p.setPen(QPen(QColor(0, 0, 0, 160), 1))
        p.setBrush(lin(r.left(), r.top(), r.right(), r.bottom(), [(0, "#4a4e57"), (1, "#22242a")]))
        p.drawPath(path)
        p.setPen(QPen(QColor(255, 255, 255, 30), 1))
        p.drawLine(QPointF(r.left() + 8, r.top() + 1.5), QPointF(r.right() - 8, r.top() + 1.5))
        c = self.knob_centre()
        draw_knob(p, c.x(), c.y(), self.KNOB, self.value or 0, self.mx, "silver", self.press is not None)
        p.setFont(font(self.font(), 10, QFont.Bold, 0.6))
        p.setPen(QColor("#d9dbe0"))
        p.drawText(QRectF(r.left(), c.y() + 29, r.width(), 14), Qt.AlignHCenter, t("NÍVEL", "LEVEL"))
        p.setPen(Qt.NoPen)
        p.setBrush(QColor("#ff4d3a" if on else "#4a2a26"))
        p.drawEllipse(QPointF(r.center().x(), r.top() + 108), 3.5, 3.5)
        p.setFont(font(self.font(), 17, QFont.Black, 1.5))
        p.setPen(QColor("#ffffff"))
        p.drawText(QRectF(r.left(), r.top() + 120, r.width(), 22), Qt.AlignHCenter, t("SAÍDA", "OUTPUT"))
        p.setFont(font(self.font(), 8, QFont.Bold, 2))
        p.setPen(QColor("#9ea3ad"))
        p.drawText(QRectF(r.left(), r.top() + 143, r.width(), 12), Qt.AlignHCenter, "PATCH LEVEL")
        x = self.jack_x()
        p.setPen(QPen(QColor(0, 0, 0, 140), 1))
        p.setBrush(lin(x - 5, 0, x + 5, 0, [(0, "#7c8087"), (0.45, "#e3e5e8"), (1, "#7c8087")]))
        p.drawRoundedRect(QRectF(x - 5, r.top() - 10, 10, 16), 2, 2)
        s = QRectF(1, self.stage_h + 12, self.COL - 2, STRIP_H - 6)
        p.setPen(QPen(QColor("#2a2b30"), 1))
        p.setBrush(QColor(12, 12, 14, 220))
        p.drawRoundedRect(s, 6, 6)
        f = QFont(self.font())
        f.setPixelSize(13)
        f.setBold(True)
        p.setFont(f)
        p.setPen(QColor("#f3f4f6"))
        p.drawText(s.adjusted(10, 5, -8, 0), Qt.AlignLeft | Qt.AlignTop, t("Saída", "Output"))
        f.setPixelSize(11)
        f.setBold(False)
        p.setFont(f)
        p.setPen(QColor("#b4b7bf"))
        p.drawText(s.adjusted(10, 0, -8, -5), Qt.AlignLeft | Qt.AlignBottom,
                   t("Nível do patch", "Patch level") + (f" · {self.value}" if on else ""))


class ChainLevel(LevelKnob):
    """SAÍDA at the end of the chain strip: the word, a small knob and the number (wheel and double click)."""
    KNOB = 22

    def __init__(self, mx=120):
        super().__init__(mx, drag=False)
        self.setFixedWidth(118)

    def sizeHint(self):
        return QSize(118, 34)

    def knob_centre(self):
        return QPointF(72, self.height() / 2)

    def knob_size(self):
        return self.KNOB

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        f = QFont(self.font())
        f.setPointSizeF(8)
        f.setBold(True)
        f.setLetterSpacing(QFont.AbsoluteSpacing, 1)
        p.setFont(f)
        p.setPen(QColor("#b4b7bf"))
        p.drawText(QRectF(8, 0, 52, self.height()), Qt.AlignVCenter | Qt.AlignLeft, t("SAÍDA", "OUTPUT"))
        c = self.knob_centre()
        draw_knob(p, c.x(), c.y(), self.KNOB, self.value or 0, self.mx, "black", False)
        p.setFont(QFont(theme.MONO_FAMILY, 10, QFont.Bold))
        p.setPen(QColor("#f3f4f6" if self.value is not None else "#6b6e76"))
        p.drawText(QRectF(86, 0, 32, self.height()), Qt.AlignVCenter | Qt.AlignLeft,
                   "—" if self.value is None else str(self.value))
