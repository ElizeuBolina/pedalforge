"""Patches page: the patch loaded on the pedal, live. Every change goes to the pedal at once
(editor mode); it is kept only with "Salvar no pedal" (store)."""
import copy
import re
import time
import unicodedata
from pathlib import Path

from PySide6.QtCore import (QEasingCurve, QParallelAnimationGroup, QPropertyAnimation, QRegularExpression, QPoint, QPointF,
                            QRectF, QSize, Qt, QTimer, QVariantAnimation, Signal)
from PySide6.QtGui import QColor, QFont, QIcon, QKeySequence, QPainter, QPen, QPixmap, QRegularExpressionValidator
from PySide6.QtWidgets import (QButtonGroup, QFileDialog, QFrame, QGraphicsDropShadowEffect, QGridLayout, QHBoxLayout, QLabel, QLineEdit, QListWidget,
                               QListWidgetItem, QMenu, QMessageBox, QPushButton, QScrollArea, QSizePolicy, QSlider, QStyledItemDelegate, QStyleOptionViewItem,
                               QVBoxLayout, QWidget)

from .i18n import num, t
from . import effect_info, effects, patch, settings, theme
from .ai_panel import AiPanel
from .board import Board, ChainLevel, final_order, plan_drop
from .widgets import Toggle
from .patch import MAX_SLOTS, NAME_LEN

CHIPS = [("all", t("Todos", "All")), ("amp", "Amp"), ("cab", "IR"), ("drv", "Drive"), ("dyn", t("Dinâmica", "Dynamics")), ("flt", t("Filtro", "Filter")),
         ("mod", t("Modulação", "Modulation")), ("dly", "Delay"), ("rev", "Reverb")]


def fold(text):
    """Lower case, no accents: "Modulação" and "modulacao" match."""
    return "".join(c for c in unicodedata.normalize("NFD", text.lower()) if unicodedata.category(c) != "Mn")


def matches(query, e):
    """True if every word of the query is in the effect's name or category; also without spaces
    and dashes, so "tscream" finds "TS Scream" and "z wild" finds "ZWild". A word of 3 letters or more
    also finds the effect when one of its search words starts with it (effects.search_words):
    "distorção" finds the drives, "eco" the delays, "marshall" the Marshall amps."""
    q = fold(query).split()
    if not q:
        return True
    hay = fold(f"{e.name} {e.cat_label}")
    flat = re.sub(r"[\s\-_.]", "", hay)
    if "".join(q) in flat:
        return True
    extra = effects.search_words(e)
    return all(w in hay or re.sub(r"[\-_.]", "", w) in flat or (len(w) >= 3 and any(x.startswith(w) for x in extra))
               for w in q)


def label(text="", name=None, wrap=False):
    w = QLabel(text)
    if name:
        w.setObjectName(name)
    w.setWordWrap(wrap)
    return w


def restyle(w, name):
    w.setObjectName(name)
    w.style().unpolish(w)
    w.style().polish(w)


def fmt(x):
    return num(x)


COST_ROLE = Qt.UserRole + 1
OVER_ROLE = Qt.UserRole + 2            # library: the effect would take the patch past the DSP limit


def swatch(colour, on=True):
    """8 px rounded square in a category colour (dimmed when the effect is off)."""
    pm = QPixmap(10, 10)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    p.setPen(Qt.NoPen)
    c = QColor(colour)
    if not on:
        c.setAlpha(100)
    p.setBrush(c)
    p.drawRoundedRect(QRectF(1, 1, 8, 8), 2, 2)
    p.end()
    return pm


class CostDelegate(QStyledItemDelegate):
    """Library row: the normal item, plus the DSP cost right-aligned in a monospaced font. An effect
    that does not fit the patch's DSP is drawn faded, with its cost in red (it can still be chosen)."""

    def paint(self, p, option, index):
        over = bool(index.data(OVER_ROLE))
        p.save()
        if over:
            p.setOpacity(0.35)
        super().paint(p, option, index)
        p.restore()
        cost = index.data(COST_ROLE)
        if cost:
            p.save()
            f = QFont(theme.MONO_FAMILY)
            f.setPointSizeF(9.5)
            p.setFont(f)
            if over:
                p.setOpacity(0.75)
            p.setPen(QColor(theme.ERROR) if over else QColor(theme.TEXT2))
            p.drawText(option.rect.adjusted(0, 0, -10, 0), Qt.AlignRight | Qt.AlignVCenter, cost)
            p.restore()


def step_of(mx):
    """1, or about 1% of the range for long ones (delay times)."""
    return 1 if mx <= 150 else max(1, round(mx / 100))


GAP_ROLE = Qt.UserRole + 3          # (pixels, "top"|"bottom"): space opened for a move
TARGET_ROLE = Qt.UserRole + 2       # ("swap"|"copy", number of the dragged patch): outline + what happens


class PatchList(QListWidget):
    """Patch list with three drops: between two patches, the patch moves there and the others shift
    (move_requested(a, to)); on a patch, the two swap places (swap_requested); with Ctrl held, the
    patch under the drop becomes a copy (copy_requested)."""
    swap_requested = Signal(int, int)
    move_requested = Signal(int, int)               # patch, the number it gets
    copy_requested = Signal(int, int)               # from, onto
    menu_requested = Signal(int, QPoint)            # right click: patch, global position
    clip_action = Signal(int, str)                  # keyboard on the selected patch: "copy" | "paste" | "delete" | "rename"
    rename_requested = Signal(int, str)             # the name typed in edit_name()
    key_picked = Signal(object)                     # the item reached with the arrow keys, once they stop
    NAV_KEYS = (Qt.Key_Up, Qt.Key_Down, Qt.Key_PageUp, Qt.Key_PageDown, Qt.Key_Home, Qt.Key_End)
    KEY_DELAY = 250                                 # ms: holding an arrow opens only the patch it stops on

    def __init__(self):
        super().__init__()
        self.key_timer = QTimer(self)
        self.key_timer.setSingleShot(True)
        self.key_timer.setInterval(self.KEY_DELAY)
        self.key_timer.timeout.connect(self._key_stopped)
        self.press = None
        self.floating = None
        self.drop = None                            # ("move", to, gap row, side) | ("swap"|"copy", row)
        self.anims = {}
        self.drag_enabled = False
        self.setMouseTracking(True)

    # ---------------------------------------------------------------- dragging
    def mousePressEvent(self, e):
        super().mousePressEvent(e)
        it = self.itemAt(e.position().toPoint())
        self.press = (e.position().toPoint(), it) if e.button() == Qt.LeftButton and it else None

    def mouseMoveEvent(self, e):
        pos = e.position().toPoint()
        if self.press and e.buttons() & Qt.LeftButton and self.drag_enabled:
            start, it = self.press
            if self.floating is None and (pos - start).manhattanLength() > 8:
                lab = QLabel(it.text(), self.viewport())
                lab.setObjectName("patchFloat")
                lab.setFixedSize(self.viewport().width() - 12, self.visualItemRect(it).height())
                shadow = QGraphicsDropShadowEffect(lab)
                shadow.setBlurRadius(18)
                shadow.setOffset(0, 6)
                shadow.setColor(QColor(0, 0, 0, 180))
                lab.setGraphicsEffect(shadow)
                lab.show()
                self.floating = (lab, it, start.y() - self.visualItemRect(it).top())
                self.row_h = self.visualItemRect(it).height()
                self.setFocus()
            if self.floating:
                self.last_y = pos.y()
                self._track(pos.y(), e.modifiers())
                self._autoscroll(pos.y())
                return
        super().mouseMoveEvent(e)

    def keyPressEvent(self, e):                     # Ctrl pressed or let go without moving the mouse
        if self.floating and e.key() == Qt.Key_Control:      # (the press itself may not carry the flag)
            self._track(self.last_y, e.modifiers() | Qt.ControlModifier)
            return
        it = self.currentItem()
        if it is not None and not self.floating:
            if e.modifiers() & Qt.ControlModifier and e.key() in (Qt.Key_C, Qt.Key_V):
                self.clip_action.emit(it.data(Qt.UserRole), "copy" if e.key() == Qt.Key_C else "paste")
                return
            if e.key() == Qt.Key_Delete:
                self.clip_action.emit(it.data(Qt.UserRole), "delete")
                return
            if e.key() == Qt.Key_F2:
                self.clip_action.emit(it.data(Qt.UserRole), "rename")
                return
        super().keyPressEvent(e)
        if (e.key() in self.NAV_KEYS and not self.floating and not e.modifiers() & Qt.ShiftModifier
                and self.currentItem() is not None and self.currentItem() is not it):
            self.key_timer.start()

    def _key_stopped(self):
        it = self.currentItem()
        if it is not None and not it.isHidden():
            self.key_picked.emit(it)

    def contextMenuEvent(self, e):
        it = self.itemAt(e.pos())
        if it is not None and not self.floating:
            self.menu_requested.emit(it.data(Qt.UserRole), e.globalPos())

    def edit_name(self, row, name, prefix):
        """A field over the row, after its number (prefix), to type the new name: Enter sends
        rename_requested(row, name); Esc or clicking elsewhere cancels."""
        it = self.item(row)
        if it is None:
            return
        self.scrollToItem(it)
        self.setCurrentItem(it)
        old = getattr(self, "name_edit", None)
        if old is not None:
            old.deleteLater()
        ed = QLineEdit(name, self.viewport())
        ed.setObjectName("patchRename")
        ed.setMaxLength(NAME_LEN)
        ed.setValidator(QRegularExpressionValidator(QRegularExpression(r'[ !#-\[\]-~]*'), ed))
        ed.setToolTip(t("Até 10 caracteres. Enter grava na pedaleira; Esc cancela.",
                        "Up to 10 characters. Enter writes it to the pedal; Esc cancels."))
        rect = self.visualItemRect(it)
        x = 8 + self.fontMetrics().horizontalAdvance(prefix)
        h = max(rect.height() - 4, self.fontMetrics().height() + 8)
        ed.setGeometry(x, rect.top() + (rect.height() - h) // 2, max(60, rect.width() - x - 4), h)
        self.name_edit = ed
        done = []

        def finish(ok):
            if done:
                return
            done.append(1)
            text = ed.text().rstrip()
            self.name_edit = None
            ed.deleteLater()
            self.setFocus()
            if ok and text != name:
                self.rename_requested.emit(row, text)
        self.name_cancel = lambda: finish(False)
        ed.returnPressed.connect(lambda: finish(True))
        ed.editingFinished.connect(lambda: finish(False))   # focus lost (Enter already finished it)
        ed.installEventFilter(self)
        ed.show()
        ed.setFocus()
        ed.selectAll()

    def eventFilter(self, obj, e):
        if obj is getattr(self, "name_edit", None) and e.type() == e.Type.KeyPress and e.key() == Qt.Key_Escape:
            self.name_cancel()
            return True
        return super().eventFilter(obj, e)

    def keyReleaseEvent(self, e):
        if self.floating and e.key() == Qt.Key_Control:
            self._track(self.last_y, e.modifiers() & ~Qt.ControlModifier)
            return
        super().keyReleaseEvent(e)

    def _zone(self, y, ctrl):
        lab, it, dy = self.floating
        a = self.row(it)
        t = self.itemAt(QPoint(20, y))
        if t is None:
            last = self.item(self.count() - 1)
            if last is not None and y > self.visualItemRect(last).bottom() and not ctrl:
                to = self.count() - 1
                return ("move", to, self.count() - 1, "bottom") if to != a else None
            return None
        r = self.row(t)
        if ctrl:
            return ("copy", r) if r != a else None
        rect = self.visualItemRect(t)
        g, side = t.data(GAP_ROLE) or (0, "top")
        top = rect.top() + (g if side == "top" else 0)
        rel = (y - top) / max(1, rect.height() - g)
        if 0.28 <= rel <= 0.72:
            return ("swap", r) if r != a else None
        k = r if rel < 0.28 else r + 1               # the line goes above row k
        to = k - 1 if k > a else k
        if to == a:
            return None
        if k < self.count():
            return ("move", to, k, "top")
        return ("move", to, self.count() - 1, "bottom")

    def _track(self, y, mods):
        lab, it, dy = self.floating
        self.cursor_y = y
        ctrl = bool(mods & Qt.ControlModifier)
        drop = self._zone(y, ctrl)
        copying = bool(drop and drop[0] == "copy")
        self.setCursor(Qt.DragCopyCursor if copying else Qt.ClosedHandCursor)
        if drop == self.drop:
            self._place()
            return
        old, self.drop = self.drop, drop
        if old and old[0] in ("swap", "copy") and self.item(old[1]):
            self.item(old[1]).setData(TARGET_ROLE, None)
        if old and old[0] == "move" and (not drop or drop[0] != "move" or drop[2:] != old[2:]):
            self._gap(old[2], old[3], 0)
        if drop and drop[0] in ("swap", "copy"):
            self.item(drop[1]).setData(TARGET_ROLE, (drop[0], it.text().split()[0]))
        if drop and drop[0] == "move" and (not old or old[0] != "move" or old[2:] != drop[2:]):
            self._gap(drop[2], drop[3], self.row_h)
        self._place()
        self.viewport().update()

    def _place(self):
        """The dragged patch: in the space opened for a move, hidden over a swap/copy target (the target
        says what happens), else under the cursor."""
        if not self.floating:
            return
        lab, it, dy = self.floating
        drop = self.drop
        if drop and drop[0] in ("swap", "copy"):
            lab.hide()
            return
        lab.show()
        if drop and drop[0] == "move" and self.item(drop[2]) is not None:
            rect = self.visualItemRect(self.item(drop[2]))
            g = (self.item(drop[2]).data(GAP_ROLE) or (0,))[0]
            top = rect.top() if drop[3] == "top" else rect.bottom() + 1 - g
            lab.move(6, int(top + (g - lab.height()) / 2))
        else:
            lab.move(6, self.cursor_y - dy)
    def _gap(self, row, side, end):
        """Opens (end=GAP) or closes (0) the space above/below row, animated."""
        it = self.item(row)
        if it is None:
            return
        if row in self.anims:
            self.anims.pop(row).stop()
        base = self.row_h
        anim = QVariantAnimation(self)
        anim.setDuration(140)
        anim.setEasingCurve(QEasingCurve.OutCubic)
        anim.setStartValue((it.data(GAP_ROLE) or (0,))[0])
        anim.setEndValue(end)

        def step(v, it=it, base=base, side=side):
            it.setData(GAP_ROLE, (int(v), side) if v else None)
            it.setSizeHint(QSize(self.viewport().width(), base + int(v)) if v else QSize())
            self.doItemsLayout()                    # a size hint change alone does not relayout the list
            self._place()
        anim.valueChanged.connect(step)
        anim.finished.connect(lambda: self.anims.pop(row, None))
        self.anims[row] = anim
        anim.start()

    def _autoscroll(self, y):
        bar = self.verticalScrollBar()
        if y < 24:
            bar.setValue(bar.value() - 1)
        elif y > self.viewport().height() - 24:
            bar.setValue(bar.value() + 1)

    def mouseReleaseEvent(self, e):
        if self.floating:
            lab, it, _ = self.floating
            self.floating = None
            lab.deleteLater()
            self.unsetCursor()
            drop, self.drop = self.drop, None
            a = self.row(it)
            if drop and drop[0] == "move":
                self._gap(drop[2], drop[3], 0)
                self.move_requested.emit(a, drop[1])
            elif drop:
                self.item(drop[1]).setData(TARGET_ROLE, None)
                (self.swap_requested if drop[0] == "swap" else self.copy_requested).emit(a, drop[1])
            self.press = None
            self.viewport().update()
            return
        self.press = None
        super().mouseReleaseEvent(e)

    # ---------------------------------------------------------------- after the pedal did it
    def flash(self, rows, colour=(242, 178, 76), start=150, duration=1400, stagger=0):
        """Briefly highlights rows; with stagger (ms) they light one after the other, as a wave."""
        rows = list(rows)
        total = duration + stagger * max(0, len(rows) - 1)
        anim = QVariantAnimation(self)
        anim.setDuration(total)
        anim.setStartValue(0.0)
        anim.setEndValue(float(total))

        def paint(t):
            for i, r in enumerate(rows):
                it = self.item(r)
                if it is None:
                    continue
                local = (t - i * stagger) / duration
                a = 0 if local < 0 or local > 1 else start * (1 - local) ** 2
                it.setBackground(QColor(*colour, int(a)))
        anim.valueChanged.connect(paint)
        anim.finished.connect(lambda: paint(-1e9))
        anim.start(QVariantAnimation.DeleteWhenStopped)


class DropDelegate(QStyledItemDelegate):
    """PatchList's drop feedback: the dashed outline of a swap or copy target (copy says so) and
    the amber line in the space opened for a move."""

    def paint(self, p, option, index):
        gap = index.data(GAP_ROLE)
        if gap:
            g, side = gap
            line_y = option.rect.top() + g / 2 if side == "top" else option.rect.bottom() - g / 2
            option = QStyleOptionViewItem(option)
            option.rect = option.rect.adjusted(0, g, 0, 0) if side == "top" else option.rect.adjusted(0, 0, 0, -g)
            p.save()
            p.setRenderHint(QPainter.Antialiasing)
            p.setPen(QPen(QColor(theme.ACCENT), 2.5, Qt.SolidLine, Qt.RoundCap))
            p.drawLine(QPointF(option.rect.left() + 14, line_y), QPointF(option.rect.right() - 8, line_y))
            p.setBrush(QColor(theme.ACCENT))
            p.drawEllipse(QPointF(option.rect.left() + 10, line_y), 3.5, 3.5)
            p.restore()
        super().paint(p, option, index)
        target = index.data(TARGET_ROLE)
        if target:
            mode, src = target
            p.save()
            p.setRenderHint(QPainter.Antialiasing)
            p.setPen(QPen(QColor(theme.ACCENT), 2, Qt.DashLine))
            p.setBrush(QColor(242, 178, 76, 70 if mode == "copy" else 40))
            p.drawRoundedRect(QRectF(option.rect).adjusted(1, 1, -1, -1), 7, 7)
            f = QFont(option.font)
            f.setPointSizeF(max(7.0, f.pointSizeF() - 1))
            f.setBold(True)
            p.setFont(f)
            p.setPen(QColor(theme.ACCENT))
            text = t(f"+ substituir por {src}", f"+ replace with {src}") if mode == "copy" else t(f"⇄ trocar com {src}", f"⇄ swap with {src}")
            p.drawText(option.rect.adjusted(0, 0, -10, 0), Qt.AlignRight | Qt.AlignVCenter, text)
            p.restore()


class ChainItem(QPushButton):
    """A slot in the signal chain under the board: click selects it, drag moves it (ChainStrip)."""

    def __init__(self, k, strip):
        super().__init__()
        self.k, self.strip = k, strip
        self.press = None
        self.dragging = False
        self.setObjectName("chainItem")
        self.setCursor(Qt.OpenHandCursor)

    def mousePressEvent(self, e):
        self.press = e.position().toPoint() if e.button() == Qt.LeftButton else None
        self.dragging = False
        super().mousePressEvent(e)

    def mouseMoveEvent(self, e):
        if self.press is not None and e.buttons() & Qt.LeftButton and self.strip.drag_enabled:
            pos = e.position().toPoint()
            if not self.dragging and (pos - self.press).manhattanLength() > 6:
                self.dragging = True
                self.setDown(False)
                self.strip.start(self, self.press)
            if self.dragging:
                self.strip.move_to(self.mapTo(self.strip, pos))
                return
        super().mouseMoveEvent(e)

    def mouseReleaseEvent(self, e):
        if self.dragging:
            self.dragging = False
            self.press = None
            self.strip.drop()
            return
        self.press = None
        super().mouseReleaseEvent(e)


class ChainStrip(QFrame):
    """ENTRADA -> slots -> SAÍDA. While an item is dragged the others slide to show the new order:
    dropped on the middle of another, swap_requested(a, b); between two, move_requested(a, to)."""
    swap_requested = Signal(int, int)
    move_requested = Signal(int, int)               # slot, the place it gets

    def __init__(self, n, on_select):
        super().__init__()
        self.setObjectName("chain")
        self.drag_enabled = False
        self.floating = None
        self.target = None
        self.fixed = ()                             # items that never move (the G5's slot 9)
        self.order = self.plan = self.slide = None
        row = QHBoxLayout(self)
        row.setContentsMargins(14, 8, 14, 8)
        row.setSpacing(0)
        end = QLabel(t("ENTRADA", "INPUT"))
        end.setObjectName("chainEnd")
        row.addWidget(end)
        self.items, self.wires = [], []
        for k in range(n):
            w = self._wire()
            row.addWidget(w, 1)
            b = ChainItem(k, self)
            b.clicked.connect(lambda _=False, k=k: on_select(k))
            row.addWidget(b)
            self.items.append(b)
            self.wires.append(w)
        row.addWidget(self._wire(), 1)
        self.all_items = list(self.items)
        self.level = ChainLevel(patch.LEVEL_MAX)     # SAÍDA with the patch level knob
        row.addWidget(self.level)

    def set_count(self, n):
        """Shows only the first n slots (the strip is built with the most any pedal has)."""
        self.items = self.all_items[:n]
        for k, (b, w) in enumerate(zip(self.all_items, self.wires)):
            b.setVisible(k < n)
            w.setVisible(k < n)

    @staticmethod
    def _wire():
        w = QFrame()
        w.setObjectName("wire")
        w.setFixedHeight(2)
        w.setMinimumWidth(14)
        w.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        return w

    def start(self, item, press):
        lab = QLabel(self)
        lab.setPixmap(item.grab())
        lab.setFixedSize(item.size())
        lab.setAttribute(Qt.WA_TransparentForMouseEvents)
        shadow = QGraphicsDropShadowEffect(lab)
        shadow.setBlurRadius(16)
        shadow.setOffset(0, 5)
        shadow.setColor(QColor(0, 0, 0, 200))
        lab.setGraphicsEffect(shadow)
        lab.move(item.pos() - QPoint(0, 3))
        lab.show()
        item.setProperty("lifted", True)
        self._polish(item)
        self.floating = (item, lab, press.x())
        self.centres = [b.x() + b.width() / 2 for b in self.items]     # the places, between the wires
        self.order = list(range(len(self.items)))
        self.plan = None

    def _xs(self, order):
        """x of each item when shown in this order: each one centred on its new place."""
        return {k: int(self.centres[p] - self.items[k].width() / 2) for p, k in enumerate(order)}

    def move_to(self, pos):
        item, lab, dx = self.floating
        x = max(0, min(self.width() - lab.width(), pos.x() - dx))
        lab.move(x, item.y() - 3)
        xs = self._xs(self.order)
        spans = {k: (xs[k], xs[k] + self.items[k].width()) for k in self.order}
        plan = plan_drop(pos.x(), self.order, item.k, spans, self.fixed, pad=7)
        if plan is None or plan == self.plan:
            return
        self.plan = plan
        self._mark(self.items[plan[1]] if plan[0] == "swap" else None)
        if plan[0] == "order" and plan[1] != self.order:
            self.order = plan[1]
            if self.slide is not None:
                self.slide.stop()
            self.slide = QParallelAnimationGroup(self)
            for k, x in self._xs(self.order).items():
                an = QPropertyAnimation(self.items[k], b"pos", self.slide)
                an.setDuration(160)
                an.setEndValue(QPoint(x, self.items[k].y()))
                an.setEasingCurve(QEasingCurve.OutCubic)
                self.slide.addAnimation(an)
            self.slide.start()

    def _mark(self, t):
        if t is self.target:
            return
        if self.target is not None:
            self.target.setProperty("drop", False)
            self._polish(self.target)
        self.target = t
        if t is not None:
            t.setProperty("drop", True)
            self._polish(t)

    def drop(self):
        if not self.floating:
            return
        item, lab, _ = self.floating
        self.floating = None
        if self.slide is not None:
            self.slide.stop()
            self.slide = None
        lab.hide()
        lab.deleteLater()
        item.setProperty("lifted", False)
        self._polish(item)
        self._mark(None)
        plan, self.plan = self.plan, None
        order = final_order(len(self.items), item.k, plan)
        self.order = None
        lay = self.layout()                         # the items back where the layout puts them: the
        lay.invalidate()                            # board shows the change and the strip follows it
        lay.activate()
        if plan and plan[0] == "swap":
            self.swap_requested.emit(item.k, plan[1])
        elif order != list(range(len(self.items))):
            self.move_requested.emit(item.k, order.index(item.k))

    @staticmethod
    def _polish(w):
        w.style().unpolish(w)
        w.style().polish(w)


class WheelSlider(QSlider):
    """One step per wheel notch (Qt's default is 3), the same step as the knobs on the board."""
    invert = False                                   # Configurações: scrolling down raises

    def __init__(self):
        super().__init__(Qt.Horizontal)

    def wheelEvent(self, e):
        if e.angleDelta().y():
            d = 1 if e.angleDelta().y() > 0 else -1
            self.setValue(self.value() + (-d if WheelSlider.invert else d) * self.singleStep())
        e.accept()


class DspMeter(QWidget):
    def __init__(self):
        super().__init__()
        self.parts = []                     # [(cost, colour, label)]
        self.limit, self.scale = effects.DSP_LIMIT, effects.DSP_SCALE
        self.setFixedHeight(18)

    def set_parts(self, parts):
        self.parts = parts
        self.setToolTip("\n".join(f"{t}: {fmt(c)}" for c, _, t in parts))
        self.update()

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        r = QRectF(self.rect())
        p.setPen(Qt.NoPen)
        p.setBrush(QColor("#23252b"))
        p.drawRoundedRect(r, 6, 6)
        p.save()
        x = 0.0
        for cost, colour, _ in self.parts:
            w = r.width() * cost / self.scale
            p.fillRect(QRectF(x, 0, max(0.0, w - 2), r.height()), QColor(colour))
            x += w
        p.restore()
        lim = r.width() * self.limit / self.scale
        p.fillRect(QRectF(lim - 1, 0, 2, r.height()), QColor("#ffffff"))


class EditorPage(QWidget):
    def __init__(self, win):
        super().__init__()
        self.win = win
        self.live = win.live
        self.setObjectName("page")
        self.patch = None
        self.program = -1
        self.sel = 0
        self.active = None                  # (slot, knob) last turned: its value shows on the board
        self.filter = "all"
        self._fx = {}                        # pedal -> its effect catalogue, read when first needed
        self._cat_key, self._cat = None, None
        self.filling = False

        outer = QHBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        self.t_side = self._patch_list()           # t_*: the parts the first-run tour points at
        outer.addWidget(self.t_side)
        main = QWidget()
        main.setObjectName("page")
        mv = QVBoxLayout(main)
        mv.setContentsMargins(22, 16, 22, 12)
        mv.setSpacing(14)
        mv.addWidget(self._banner())
        mv.addLayout(self._header())
        self.t_dsp = self._dsp()
        mv.addWidget(self.t_dsp)
        self.t_board = self._board()
        mv.addWidget(self.t_board)
        bottom = QHBoxLayout()
        bottom.setSpacing(16)
        self.t_knobs = self._knobs_card()
        bottom.addWidget(self.t_knobs, 3)
        self.t_library = self._library_card()
        bottom.addWidget(self.t_library, 2)
        self.ai = AiPanel(self)                    # the tone assistant takes the library's place while open
        self.ai.hide()
        self.ai.closed.connect(lambda: self._ai_open(False))
        bottom.addWidget(self.ai, 2)
        mv.addLayout(bottom, 1)
        self.foot = label("", "faint")
        mv.addWidget(self.foot)
        self._refresh_foot()
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setWidget(main)
        outer.addWidget(scroll, 1)

        self.live.connected.connect(self._connected)
        self.live.disconnected.connect(self._disconnected)
        self.live.patch_loaded.connect(self._patch_loaded)
        self.live.param_changed.connect(self._pedal_param)
        self.live.program_changed.connect(self._pedal_program)
        self.live.stored.connect(self._stored)
        self.live.busy.connect(self._busy)
        self.live.patches_swapped.connect(self._patches_swapped)
        self.live.patches_moved.connect(self._patches_moved)
        self.live.patch_copied.connect(self._patch_copied)
        self.live.patch_named.connect(self._named)
        self.live.read_all_done.connect(self._read_all_done)
        self.live.written.connect(self._written)
        self.live.failed.connect(lambda msg: QMessageBox.critical(self, "PedalForge", msg))
        self._set_enabled(False)
        self.board.set_count(self.spec.slots)
        self.chain.set_count(self.spec.slots)
        self._fix_slots()
        self._fill_patches()

    # ------------------------------------------------------------ layout
    def _patch_list(self):
        side = QFrame()
        side.setObjectName("side")
        side.setFixedWidth(240)
        v = QVBoxLayout(side)
        v.setContentsMargins(14, 16, 14, 14)
        v.setSpacing(10)
        v.addWidget(label("PATCHES", "caps"))
        self.search = QLineEdit()
        self.search.setObjectName("search")
        self.search.setPlaceholderText(t("Buscar patch", "Search patch"))
        self.search.textChanged.connect(self._filter_patches)
        v.addWidget(self.search)
        self.patches = PatchList()
        self.patches.setItemDelegate(DropDelegate(self.patches))
        self.patches.swap_requested.connect(self._swap_patches)
        self.patches.move_requested.connect(self._move_patch)
        self.patches.copy_requested.connect(self._copy_patch)
        self.patches.menu_requested.connect(self._patch_menu)
        self.patches.clip_action.connect(self._patch_clip)
        self.patches.rename_requested.connect(self._rename_patch)
        self.patches.setObjectName("patchList")
        self.patches.itemClicked.connect(self._pick_patch)
        self.patches.key_picked.connect(self._pick_patch)
        v.addWidget(self.patches, 1)
        self.btn_read_all = QPushButton(t("Backup de todos os patches...", "Back up all patches..."))
        self.btn_read_all.setToolTip(t("Lê os 100 patches da memória da pedaleira (cerca de 1 segundo, sem trocar de "
                                     "patch) e guarda todos num arquivo .syx, onde você escolher.", "Reads the pedal's 100 patches from memory (about 1 second, without changing patch) and keeps them all in a .syx file, wherever you choose."))
        self.btn_read_all.clicked.connect(self._read_all)
        v.addWidget(self.btn_read_all)
        self.btn_restore = QPushButton(t("Restaurar backup...", "Restore backup..."))
        self.btn_restore.setToolTip(t("Abre um backup .syx e grava de volta na pedaleira os patches que ele tem "
                                    "(antes, guarda um backup de como está agora)", "Opens a .syx backup and writes its patches back to the pedal (first it keeps a backup of how things are now)"))
        self.btn_restore.clicked.connect(self._restore)
        v.addWidget(self.btn_restore)
        row = QHBoxLayout()
        row.setSpacing(6)
        self.btn_export = QPushButton(t("Exportar...", "Export..."))
        self.btn_export.setToolTip(t("Salva o patch aberto (como está na tela) num arquivo .syx", "Saves the open patch (as it is on screen) to a .syx file"))
        self.btn_export.clicked.connect(self._export)
        row.addWidget(self.btn_export)
        self.btn_import = QPushButton(t("Importar...", "Import..."))
        self.btn_import.setToolTip(t("Abre um .syx: um patch vai para o patch aberto; um backup restaura os patches "
                                   "que ele tem", "Opens a .syx: a single patch goes into the open patch; a backup restores the patches it has"))
        self.btn_import.clicked.connect(self._import)
        row.addWidget(self.btn_import)
        v.addLayout(row)
        v.addWidget(label(t("Arraste um patch: entre dois, ele muda de posição; em cima de outro, os dois trocam de lugar; "
                          "com Ctrl, o de baixo vira uma cópia.", "Drag a patch: between two, it moves; onto another, the two swap places; with Ctrl, the one below becomes a copy."), "faint", wrap=True))
        return side

    def _banner(self):
        self.banner = QFrame()
        self.banner.setObjectName("banner")
        row = QHBoxLayout(self.banner)
        row.setContentsMargins(14, 10, 14, 10)
        self.banner_text = label(t("Conectando à pedaleira...", "Connecting to the pedal..."), "muted", wrap=True)
        row.addWidget(self.banner_text, 1)
        self.btn_connect = QPushButton(t("Conectar", "Connect"))
        self.btn_connect.setObjectName("primary")
        self.btn_connect.clicked.connect(self.connect_pedal)
        row.addWidget(self.btn_connect)
        self.btn_cancel_read = QPushButton("Parar")
        self.btn_cancel_read.clicked.connect(lambda: setattr(self.live, "cancel_read", True))
        self.btn_cancel_read.hide()
        row.addWidget(self.btn_cancel_read)
        return self.banner

    def _header(self):
        row = QHBoxLayout()
        row.setSpacing(18)
        col = QVBoxLayout()
        col.setSpacing(2)
        self.patch_no = label("Patch --", "muted")
        col.addWidget(self.patch_no)
        self.patch_name = QLineEdit()
        self.patch_name.setObjectName("patchName")
        self.patch_name.setMaxLength(NAME_LEN)
        self.patch_name.setValidator(QRegularExpressionValidator(QRegularExpression(r'[ !#-\[\]-~]*'), self))
        self.patch_name.setToolTip(t("Nome do patch (até 10 caracteres). Enter manda para a pedaleira; "
                                   "fica gravado com Salvar no pedal.", "Patch name (up to 10 characters). Enter sends it to the pedal; it is kept with Save to pedal."))
        self.patch_name.editingFinished.connect(self._rename)
        col.addWidget(self.patch_name)
        row.addLayout(col)
        row.addStretch(1)
        self.btn_ai = QPushButton(t("✨ Criar timbre com IA", "✨ Make a tone with AI"))
        self.btn_ai.setCheckable(True)
        self.btn_ai.setToolTip(t("Descreva o som e o seu equipamento: o Claude propõe um patch, que toca na hora "
                                 "como prévia.", "Describe the sound and your gear: Claude proposes a patch, which "
                                 "plays right away as a preview."))
        self.btn_ai.toggled.connect(self._ai_open)
        row.addWidget(self.btn_ai)
        self.auto_save = Toggle(t("Salvar automaticamente", "Auto save"))
        self.auto_save.setChecked(settings.auto_save(self.win.cfg, self.spec.pedal))
        self.auto_save.setToolTip(
            t("Ligado: ao trocar de patch (no app ou na chave da pedaleira) as mudanças do patch que você deixou "
            "ficam gravadas.\nDesligado: ao trocar pelo app ele pergunta se grava; trocando pela chave, as "
            "mudanças são descartadas.\nVale com o AUTO SAVE da pedaleira ligado ou desligado. Cada pedaleira guarda o seu "
            "(na G5 começa desligado).", "On: when you change patch (in the app or on the pedal's switch) the changes to the patch you left are kept.\nOff: changing from the app asks whether to save; changing on the switch discards the changes.\nWorks with the pedal's AUTO SAVE on or off. Each pedal keeps its own (off at first on the G5)."))
        self.auto_save.toggled.connect(self._set_auto_save)
        row.addWidget(self.auto_save)
        self.btn_reload = QPushButton(t("Ler de novo", "Read again"))
        self.btn_reload.setToolTip(t("Lê o patch atual da pedaleira", "Reads the current patch from the pedal"))
        self.btn_reload.clicked.connect(self.live.reload)
        row.addWidget(self.btn_reload)
        self.btn_discard = QPushButton(t("Descartar mudanças", "Discard changes"))
        self.btn_discard.setToolTip(t("Recarrega o patch como está salvo na pedaleira", "Reloads the patch as it is saved on the pedal"))
        self.btn_discard.clicked.connect(self._discard)
        row.addWidget(self.btn_discard)
        self.btn_store = QPushButton(t("Salvar no pedal", "Save to pedal"))
        self.btn_store.setObjectName("primary")
        self.btn_store.clicked.connect(self._store)
        row.addWidget(self.btn_store)
        return row

    def _dsp(self):
        f = QFrame()
        f.setObjectName("card")
        v = QVBoxLayout(f)
        v.setContentsMargins(16, 12, 16, 12)
        v.setSpacing(8)
        row = QHBoxLayout()
        row.addWidget(label(t("DSP do patch", "Patch DSP"), "strong"))
        self.dsp_total = label("—", "dspNum")
        row.addWidget(self.dsp_total)
        self.dsp_free = label("", "muted")
        row.addWidget(self.dsp_free)
        row.addStretch(1)
        self.dsp_note = label("", "faint")
        row.addWidget(self.dsp_note)
        v.addLayout(row)
        self.dsp_meter = DspMeter()
        v.addWidget(self.dsp_meter)
        return f

    def _board(self):
        wrap = QFrame()
        wrap.setObjectName("boardWrap")
        v = QVBoxLayout(wrap)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(0)
        head = QHBoxLayout()
        head.setContentsMargins(16, 10, 16, 0)
        title = label(t("PEDALEIRA", "PEDALBOARD"), "boardTitle")
        head.addWidget(title)
        head.addStretch(1)
        head.addWidget(label(t("Clique num pedal para editar · arraste: entre dois, ele vai para lá; sobre outro, trocam de lugar · "
                             "roda do mouse gira os knobs · footswitch liga/desliga", "Click a pedal to edit · drag it: between two, it goes there; onto another, they swap places · mouse wheel turns the knobs · footswitch turns it on/off"),
                             "boardHint"))
        v.addLayout(head)
        self.board = Board(MAX_SLOTS)
        self.board.swapped.connect(self._swap)
        self.board.moved.connect(self._move_slot)
        for s in self.board.slots:
            s.selected.connect(self._select)
            s.toggled.connect(self._toggle)
            s.turned.connect(self._turn)
            s.menu_requested.connect(self._pedal_menu)
            s.clip_action.connect(self._pedal_clip)
        self.board_scroll = QScrollArea()
        self.board_scroll.setObjectName("boardScroll")
        self.board_scroll.setWidget(self.board)
        self.board_scroll.setWidgetResizable(True)
        self.board_scroll.setFrameShape(QFrame.NoFrame)
        self.board_scroll.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.board_scroll.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        v.addWidget(self.board_scroll)
        v.addWidget(self._chain())
        self.levels = (self.board.output, self.chain.level)   # "Saída" pedal (scrolls) and the chain's SAÍDA (always seen)
        for k in self.levels:
            k.turned.connect(self._turn_level)
            k.level_set.connect(self._set_level)
        return wrap

    def _chain(self):
        """Signal chain under the board: a click selects the slot, dragging moves it like on the board."""
        outer = QWidget()
        ov = QVBoxLayout(outer)
        ov.setContentsMargins(16, 0, 16, 14)
        self.chain = ChainStrip(MAX_SLOTS, self._select)
        self.chain.swap_requested.connect(self.board.swap_animated)
        self.chain.move_requested.connect(self.board.move_animated)
        ov.addWidget(self.chain)
        return outer

    def _refresh_chain(self):
        for k, b in enumerate(self.chain.items):
            s = self.patch.slots[k]
            e = self.catalogue[s.effect]
            b.setText(e.name)
            b.setIcon(QIcon(swatch(e.colour, s.on)))
            b.setProperty("sel", k == self.sel)
            b.setProperty("off", not s.on or e.empty)
            f = b.font()
            f.setStrikeOut(not s.on and not e.empty)
            b.setFont(f)
            b.setToolTip(f"Slot {k + 1}: {e.name}" + ("" if s.on else " (desligado)")
                         + t(" · clique seleciona · arraste: entre dois, vai para lá; sobre outro, trocam de lugar", " · click selects · drag it: between two, it goes there; onto another, they swap places"))
            b.style().unpolish(b)
            b.style().polish(b)

    def _knobs_card(self):
        f = QFrame()
        f.setObjectName("card")
        v = QVBoxLayout(f)
        v.setContentsMargins(18, 14, 18, 14)
        v.setSpacing(12)
        head = QHBoxLayout()
        self.k_title = label("—", "h2")
        head.addWidget(self.k_title)
        self.k_sub = label("", "muted")
        head.addWidget(self.k_sub)
        head.addStretch(1)
        self.k_toggle = QPushButton(t("Desligar", "Turn off"))
        self.k_toggle.clicked.connect(lambda: self._toggle(self.sel))
        head.addWidget(self.k_toggle)
        v.addLayout(head)
        g = QGridLayout()
        g.setHorizontalSpacing(28)
        g.setVerticalSpacing(10)
        self.k_rows = []
        for k in range(max(sp.knobs for sp in patch.SPECS.values())):
            cell = QWidget()
            cv = QVBoxLayout(cell)
            cv.setContentsMargins(0, 0, 0, 0)
            cv.setSpacing(3)
            top = QHBoxLayout()
            name = label("", "knobName")
            val = label("", "mono")
            top.addWidget(name)
            top.addStretch(1)
            top.addWidget(val)
            cv.addLayout(top)
            s = WheelSlider()
            s.valueChanged.connect(lambda value, k=k: self._slider(k, value))
            cv.addWidget(s)
            g.addWidget(cell, k // 2, k % 2)
            self.k_rows.append((cell, name, val, s))
        v.addLayout(g)
        v.addStretch(1)
        return f

    def _library_card(self):
        f = QFrame()
        f.setObjectName("card")
        v = QVBoxLayout(f)
        v.setContentsMargins(18, 14, 18, 14)
        v.setSpacing(10)
        v.addWidget(label(t("Biblioteca de efeitos", "Effect library"), "h2"))
        self.fx_search = QLineEdit()
        self.fx_search.setObjectName("search")
        self.fx_search.setPlaceholderText(t("Buscar efeito (nome, tipo ou equipamento)", "Search effect (name, type or gear)"))
        self.fx_search.setClearButtonEnabled(True)
        self.fx_search.setToolTip(t("Enter coloca o primeiro resultado no slot selecionado · ↓ vai para a lista · Esc limpa", "Enter puts the first result in the selected slot · ↓ goes to the list · Esc clears"))
        self.fx_search.textChanged.connect(lambda _t: self._refresh_library())
        self.fx_search.returnPressed.connect(self._use_first_effect)
        self.fx_search.installEventFilter(self)
        v.addWidget(self.fx_search)
        chips = QHBoxLayout()
        chips.setSpacing(6)
        self.chip_group = QButtonGroup(self)
        for i, (cid, text) in enumerate(CHIPS):
            b = QPushButton(text)
            b.setObjectName("chip")
            b.setCheckable(True)
            b.setChecked(cid == "all")
            self.chip_group.addButton(b, i)
            chips.addWidget(b)
        chips.addStretch(1)
        self.chip_group.idClicked.connect(lambda i: self._set_filter(CHIPS[i][0]))
        v.addLayout(chips)
        self.fit_only = Toggle(t("Só os disponíveis", "Available only"))
        self.fit_only.setChecked(bool(self.win.cfg["library_fit_only"]))
        self.fit_only.setToolTip(t("Ligado: a lista mostra só os efeitos que cabem no DSP que sobra neste patch, "
                                   "para o slot selecionado.", "On: the list shows only the effects that fit the DSP "
                                   "left in this patch, for the selected slot."))
        self.fit_only.toggled.connect(self._set_fit_only)
        v.addWidget(self.fit_only)
        self.library = QListWidget()
        self.library.setObjectName("library")
        self.library.setItemDelegate(CostDelegate(self.library))
        self.library.setIconSize(QSize(10, 10))
        self.library.itemActivated.connect(self._use_effect)
        self.library.itemClicked.connect(self._use_effect)
        v.addWidget(self.library, 1)
        self.fx_none = label("", "faint", wrap=True)
        self.fx_none.hide()
        v.addWidget(self.fx_none)
        self.fx_hint = label("", "faint", wrap=True)
        v.addWidget(self.fx_hint)
        self._hint_library()
        return f

    # ------------------------------------------------------------ connection
    @property
    def spec(self):
        """The layout of the pedal: the connected one, else the one chosen at the start (patch.G3 / G5)."""
        if self.live.is_connected:
            return self.live.spec
        return patch.SPECS.get(self.win.cfg.get("pedal") or "g3", patch.G3)

    @property
    def fx(self):
        pedal = self.spec.pedal
        if pedal not in self._fx:
            self._fx[pedal] = effects.load(pedal=pedal)
        return self._fx[pedal]

    @property
    def catalogue(self):
        hosts = settings.hosts(self.win.cfg, self.spec.pedal)    # each pedal has its own (G5: NAM/CabIR in chosen effects)
        ck = (self.spec.pedal, tuple(sorted((k, kind, tuple(irs) if irs is not None else None)
                                            for k, (kind, irs) in hosts.items())))
        if ck != self._cat_key:                 # IRs not known: the G5's CabIR takes up to 14, the IR knob goes that far
            self._cat_key, self._cat = ck, effect_info.apply(effects.catalogue_for_hosts(
                self.fx, hosts, 14 if self.spec is patch.G5 else 10, g5=self.spec is patch.G5))   # types set on Efeitos
        return self._cat

    @property
    def dsp_limit(self):
        """What slots 1-8 of the open patch may add up to (limit_with)."""
        return self.limit_with(s.effect for s in self.patch.slots) if self.patch is not None else self.limit_with(())

    def limit_with(self, ids):
        """What a patch with these effect IDs may add up to: the G3's measured 210 (Configurações); on the G5 the
        most its slots can sum (it ran all 8 at the heaviest without trouble), but G5_NAM_LIMIT with the NAM in it
        (past that the NAM crackles)."""
        if self.spec is not patch.G5:
            return effects.g3_limit()
        if any(effects.is_nam(self.catalogue.get(i)) for i in ids):
            return effects.G5_NAM_LIMIT
        return effects.G5_DSP_TESTED

    def _pedal_slot(self, slot):
        """The G5's slot 9: the Z-Pedal's own unit. It takes only Z-Pedal effects, and they go nowhere else
        (the pedal puts THRU/Vazio instead; G5, 06/12/2026)."""
        return self.spec is patch.G5 and slot == self.spec.slots - 1

    def _fits(self, slot, eid):
        e = self.catalogue.get(eid)
        if self.spec is not patch.G5 or e is None or e.empty:
            return True
        return e.zpedal == self._pedal_slot(slot)

    def _empty_id(self, slot):
        return effects.G5_EMPTY if self._pedal_slot(slot) else effects.THRU

    def _fit_why(self, slot):
        if self._pedal_slot(slot):
            return t("O slot 9 da G5 é do pedal Z: ele só aceita efeitos Z-Pedal.",
                     "The G5's slot 9 belongs to the Z pedal: it takes only Z-Pedal effects.")
        return t("Efeitos Z-Pedal só vão no slot 9 da G5.", "Z-Pedal effects go only in the G5's slot 9.")

    def _shown(self, eid, name, value):
        """A knob's value as the pedal shows it; ID 9's IR knob by the IR's name, when known."""
        host = settings.hosts(self.win.cfg, self.spec.pedal).get(eid)
        if host and name == "IR":
            text = effects.ir_shown(host[0], host[1], value)
            if text:
                return text
        e = self.catalogue.get(eid)
        if name == "CAB" and e is not None and e.cat == "amp" and not e.custom:
            return effects.cab_shown(value)
        return str(effects.shown(name, value))

    def connect_pedal(self):
        self.banner_text.setText(t("Conectando à pedaleira...", "Connecting to the pedal..."))
        restyle(self.banner_text, "muted")
        self.btn_connect.setEnabled(False)
        self.banner.show()
        self.live.connect_backup = settings.backups(self.win.cfg)
        self.live.connect()

    def _connected(self, found):
        switched = self.win.adopt_pedal(found)        # another pedal than the chosen one: the app follows it
        self.win.set_found(found)
        if found.update_mode:
            return
        if found.pedal not in patch.SPECS:
            self.banner_text.setText(t(f"{found.name} conectada. O editor só conhece o protocolo da G3 e da G5.", f"{found.name} connected. The editor only knows the G3's and the G5's protocol."))
            restyle(self.banner_text, "error")
            return
        if found.pedal == "g5":
            self.win.statusBar().showMessage(t("G5: editor novo. A cada conexão o PedalForge guarda uma cópia de todos "
                                               "os patches na pasta de backups.",
                                               "G5: new editor. On every connection PedalForge keeps a copy of all "
                                               "patches in the backups folder."), 15000)
        if switched or self.patches.count() != self.spec.patches:
            self._fill_patches()                      # each pedal has its own patch names and labels
        self._sync_auto_save()
        self.banner.hide()

    def _disconnected(self, reason):
        self.win.set_found(None)
        self._set_enabled(False)
        self.banner.show()
        self.btn_connect.setEnabled(True)
        self.banner_text.setText(reason or t("Pedaleira desconectada.", "Pedal disconnected."))
        restyle(self.banner_text, "error" if reason else "muted")

    def _set_enabled(self, on):
        for w in (self.btn_reload, self.btn_discard, self.board_scroll, self.library):
            w.setEnabled(on)
        self.btn_store.setEnabled(on and self.program >= 0)
        self.patches.drag_enabled = on
        self.chain.drag_enabled = on
        self.btn_read_all.setEnabled(on)
        self.btn_restore.setEnabled(on)
        self.btn_export.setEnabled(on)
        self.btn_import.setEnabled(on)
        self.patch_name.setEnabled(on)
        for cell, *_ in self.k_rows:
            cell.setEnabled(on)
        self.k_toggle.setEnabled(on)

    # ------------------------------------------------------------ patch list
    def lb(self, n):
        """Patch number as the pedal shows it (A0..J9 on the G3)."""
        return patch.label(n, self.win.cfg.get("pedal") or "g3")

    def _names(self):
        return self.win.cfg.setdefault("patch_names", {}).setdefault(self.win.cfg.get("pedal") or "g3", {})

    def _fill_patches(self):
        if hasattr(self, "auto_save"):          # the pedal may have changed: its own auto save
            self._sync_auto_save()
        names = self._names()
        self.patches.clear()
        for n in range(self.spec.patches):
            name = names.get(str(n), "")
            it = QListWidgetItem(f"{self.lb(n)}   {name or '—'}")
            it.setData(Qt.UserRole, n)
            if not name:
                it.setForeground(QColor(theme.TEXT3))
            self.patches.addItem(it)
        self._mark_current()
        self._filter_patches(self.search.text())

    def _filter_patches(self, text):
        text = text.strip().lower()
        for i in range(self.patches.count()):
            it = self.patches.item(i)
            it.setHidden(bool(text) and text not in it.text().lower())

    def _mark_current(self):
        if 0 <= self.program < self.patches.count():
            self.patches.setCurrentRow(self.program)
            self.patches.scrollToItem(self.patches.item(self.program))
        else:
            self.patches.clearSelection()

    def _pick_patch(self, item):
        n = item.data(Qt.UserRole)
        if not self.live.is_connected or n == self.program:
            return
        old, keep = self.program, None
        if self.edited:
            keep = self._leave(ask=True)
            if keep is None:                                    # cancelled: stay on this patch
                self._mark_current()
                return
        self.patch_no.setText(t(f"Patch {self.lb(n)} · carregando...", f"Patch {self.lb(n)} · loading..."))
        self.live.select_patch(n)
        if keep is not None:
            self.live.put_memory(old, keep)

    # ------------------------------------------------------------ leaving an edited patch
    @property
    def stored_copy(self):
        """The open patch as it is stored in the pedal's memory (read on connection), or None."""
        mem = getattr(self.live, "memory", None) or {}
        return mem.get(self.program) if self.program >= 0 else None

    @property
    def edited(self):
        orig = self.stored_copy
        return self.patch is not None and orig is not None and not self.patch.same_content(orig)

    def _leave(self, ask):
        """What patch self.program must stay as in memory once left: the screen (save) or the stored
        copy (discard), or None if the user cancelled. The pedal's own AUTO SAVE may store the changes
        when the patch changes, or not; writing the answer afterwards (08) gives the same result either way."""
        save = self.auto_saving
        if not save and ask:
            box = QMessageBox(QMessageBox.Question, "PedalForge",
                              t(f"O patch {self.lb(self.program)} ({self.patch.name}) tem mudanças que não foram salvas.", f"Patch {self.lb(self.program)} ({self.patch.name}) has changes that were not saved."),
                              parent=self)
            b_save = box.addButton(t("Salvar", "Save"), QMessageBox.AcceptRole)
            b_drop = box.addButton("Descartar", QMessageBox.DestructiveRole)
            box.addButton(t("Cancelar", "Cancel"), QMessageBox.RejectRole)
            box.setDefaultButton(b_save)
            box.exec()
            if box.clickedButton() not in (b_save, b_drop):
                return None
            save = box.clickedButton() is b_save
        self.held = False
        return copy.deepcopy(self.patch if save else self.stored_copy)

    def before_disconnect(self):
        """Closing the app or changing pedal with changes not saved: with auto save they are stored,
        otherwise the pedal gets the stored patch back (or its AUTO SAVE would keep the changes later)."""
        if not self.live.is_connected or not self.edited:
            return
        if self.auto_saving:
            self.live.put_memory(self.program, copy.deepcopy(self.patch))
        else:
            self.live.send_patch(copy.deepcopy(self.stored_copy))

    @property
    def auto_saving(self):
        """The "Salvar automaticamente" of the pedal in use."""
        return settings.auto_save(self.win.cfg, self.spec.pedal)

    def _set_auto_save(self, on):
        settings.set_auto_save(self.win.cfg, self.spec.pedal, on)
        settings.save(self.win.cfg)
        self._refresh_foot()

    def _sync_auto_save(self):
        """The toggle shows the setting of the pedal in use (each pedal keeps its own)."""
        self.auto_save.blockSignals(True)
        self.auto_save.setChecked(self.auto_saving)
        self.auto_save.blockSignals(False)
        self._refresh_foot()

    def _refresh_foot(self):
        if self.auto_saving:
            text = t("Salvar automaticamente: ao trocar de patch as mudanças ficam gravadas", "Auto save: changing patch keeps the changes")
        else:
            text = t("Sem salvar automaticamente: só fica gravado com Salvar no pedal (ao trocar, o app pergunta)", "No auto save: changes are kept only with Save to pedal (when changing, the app asks)")
        live = t("as mudanças tocam na hora", "changes play right away") if self.playing else t("as mudanças ficam só na tela até salvar", "changes stay on screen until saved")
        self.foot.setText(t(f"Modo editor ligado: {live} · {text} · custos: mapa de efeitos do firmware 2.10", f"Editor mode on: {live} · {text} · costs: firmware 2.10 effect map"))

    # ------------------------------------------------------------ messages from the pedal
    def _patch_loaded(self, n, p):
        self.patch = p
        self.held = False
        names = self._names()
        if n < 0:                                               # number unknown: guess it from the names seen
            match = [int(k) for k, v in names.items() if v == p.name]
            n = match[0] if len(match) == 1 else -1
        self.program = n
        if n >= 0 and p.name and names.get(str(n)) != p.name:
            names[str(n)] = p.name
            settings.save(self.win.cfg)
            it = self.patches.item(n)
            it.setText(f"{self.lb(n)}   {p.name}")
            it.setForeground(QColor(theme.TEXT))
        self._mark_current()
        self.active = None
        self._set_enabled(True)
        self._refresh_all()
        self.ai.patch_left()

    # ------------------------------------------------------------ tone assistant
    def _ai_open(self, on):
        if not on and not self.ai.isHidden() and not self.ai.ask_close():    # an unused tone: Cancelar keeps it open
            self.btn_ai.blockSignals(True)
            self.btn_ai.setChecked(True)
            self.btn_ai.blockSignals(False)
            return
        if not on:
            self.ai.release()                           # a request running is dropped, a preview undone
        self.ai.setVisible(on)
        self.t_library.setVisible(not on)
        if self.btn_ai.isChecked() != on:
            self.btn_ai.setChecked(on)

    def ai_context(self):
        from . import ai_tone
        hosts, rig = settings.ai_rig(self.win.cfg, self.spec.pedal)     # with what was told by hand in Configurações
        files = {}
        for k, v in (rig.get("ir_files") or {}).items():
            try:
                files[int(k)] = [str(x) for x in v]
            except (TypeError, ValueError):
                continue
        return ai_tone.Context(self.spec, self.catalogue, self.limit_with(()), hosts,
                               nam_name=str(rig.get("nam") or ""), ir_files=files, nam_label=str(rig.get("label") or ""),
                               nam_meta=dict(rig.get("meta") or {}), downloads=self.ai_downloads(rig, files))

    def ai_downloads(self, rig, files):
        """Captures and IRs downloaded from TONE3000 (Baixados) that are not on the pedal, for the assistant."""
        from . import tone3000
        page = getattr(self.win, "firmware_page", None)
        if page is None:
            return []
        on_pedal = {str(rig.get("nam") or "").lower()} | {n.lower() for v in files.values() for n in v}
        out = []
        try:
            found = tone3000.downloads(page.t3k_root())
        except OSError:
            return []
        for d in found:
            for f in d["files"]:
                kind = "nam" if f.suffix.lower() == ".nam" else "ir" if f.suffix.lower() == ".wav" else ""
                if not kind or f.name.lower() in on_pedal or f.stem.lower() in on_pedal:
                    continue
                out.append({"file": f.name, "kind": kind, "title": d["info"].get("title") or "",
                            "gear": d["info"].get("gear") or "", "path": str(f)})
        return out

    def ai_show(self, p):
        """The assistant's preview (or the patch it gives back) as the open patch: plays now with live edit."""
        self.patch = p
        self.active = None
        self._refresh_all()
        if self.playing and self.live.is_connected:
            self.live.send_patch(p)
        else:
            self.held = True

    def _pedal_program(self, n):
        """Patch changed on the pedal (footswitch): the patch left gets its changes kept or dropped."""
        if self.program >= 0 and n != self.program and self.edited:
            old, keep = self.program, self._leave(ask=False)
            self.live.put_memory(old, keep)
            what = t("gravadas", "kept") if self.auto_saving else t("descartadas", "discarded")
            self.win.statusBar().showMessage(t(f"Mudanças do patch {self.lb(old)} {what}.", f"Changes to patch {self.lb(old)} {what}."), 6000)
        self.patch_no.setText(t(f"Patch {self.lb(n)} · carregando...", f"Patch {self.lb(n)} · loading..."))

    def _show_level(self):
        for k in self.levels:
            k.set_level(self.patch.level if self.patch is not None else None)

    def _turn_level(self, direction):
        if self.patch is not None:
            self._set_level(self.patch.level + (-direction if self.win.cfg["wheel_invert"] else direction))

    def _set_level(self, value):
        """Patch level set in the app: 31 <slot after the effects> 02 (6 on the G3, 9 on the G5)."""
        value = max(0, min(patch.LEVEL_MAX, int(value)))
        if self.patch is None or value == self.patch.level:
            return
        self.patch.level = value
        self._show_level()
        self._param(patch.level_slot(self.spec), patch.LEVEL_PARAM, value)

    def _pedal_param(self, slot, prm, value):
        if self.patch is not None and slot == patch.level_slot(self.spec) and prm == patch.LEVEL_PARAM:
            self.patch.level = value                            # patch level turned on the pedal
            self._show_level()
            return
        if self.patch is None or not 0 <= slot < len(self.patch.slots):
            return
        s = self.patch.slots[slot]
        if prm == 0:
            s.on = bool(value)
        elif prm == 1:
            s.effect = value
            self.live.reload()                                  # the pedal set the new effect's defaults
        elif 2 <= prm <= 9:
            s.knobs[prm - 2] = value
            self.active = (slot, prm - 2)
        self._refresh_slot(slot)
        if slot == self.sel:
            self._refresh_knobs()
        self._refresh_dsp()

    def _stored(self, n):
        self.win.statusBar().showMessage(t(f"Patch {self.lb(n)} salvo na pedaleira.", f"Patch {self.lb(n)} saved to the pedal."), 5000)
        if self.patch is not None and n == self.program:
            self._set_name(n, self.patch.name)

    def _set_name(self, n, name, save=True):
        names = self._names()
        names[str(n)] = name
        if save:
            settings.save(self.win.cfg)
        it = self.patches.item(n)
        it.setText(f"{self.lb(n)}   {name or '—'}")
        it.setForeground(QColor(theme.TEXT if name else theme.TEXT3))

    def _rename(self):
        if self.patch is None or not self.live.is_connected:
            return
        name = self.patch_name.text().rstrip()
        if name == self.patch.name:
            return
        self.patch.name = name
        if not self.playing:
            self.held = True
            return
        self.live.send_patch(self.patch)
        self.win.statusBar().showMessage(t("Nome trocado na pedaleira. Use Salvar no pedal para gravar.", "Name changed on the pedal. Use Save to pedal to keep it."), 6000)

    def _nm(self, n):
        return self._names().get(str(n), "") or t("sem nome lido", "no name read")

    def _settle(self, affected):
        """Before patches are rewritten in memory: unsaved changes of the open patch, if it is one of
        them, are stored or dropped first (auto save, or the user's answer). False: cancelled."""
        if self.program not in affected or not self.edited:
            return True
        keep = self._leave(ask=True)
        if keep is None:
            return False
        self.live.put_memory(self.program, keep)
        return True

    def _ask(self, text):
        return QMessageBox.question(self, "PedalForge", text) == QMessageBox.Yes

    def _swap_patches(self, a, b):
        if not self.live.is_connected or a == b:
            return
        if not self._ask(t(f"Trocar de lugar os patches {self.lb(a)} ({self._nm(a)}) e {self.lb(b)} ({self._nm(b)})?"
                         f"\n\nIsso grava os dois na memória da pedaleira. Antes, o PedalForge guarda uma cópia dos "
                         f"dois em {settings.backups(self.win.cfg)}.", f"Swap patches {self.lb(a)} ({self._nm(a)}) and {self.lb(b)} ({self._nm(b)})?\n\nThis writes both to the pedal's memory. First, PedalForge keeps a copy of both in {settings.backups(self.win.cfg)}.")) or not self._settle({a, b}):
            return
        self.live.swap_patches(a, b, settings.backups(self.win.cfg))

    def _move_patch(self, a, to):
        if not self.live.is_connected or a == to:
            return
        lo, hi = min(a, to), max(a, to)
        if hi - lo == 1:
            others = t(f"O {self.lb(to)} ({self._nm(to)}) vai para {self.lb(a)}", f"{self.lb(to)} ({self._nm(to)}) goes to {self.lb(a)}")
        elif to > a:
            others = t(f"Os patches de {self.lb(a + 1)} a {self.lb(to)} sobem uma posição", f"Patches {self.lb(a + 1)} to {self.lb(to)} move up one place")
        else:
            others = t(f"Os patches de {self.lb(to)} a {self.lb(a - 1)} descem uma posição", f"Patches {self.lb(to)} to {self.lb(a - 1)} move down one place")
        if not self._ask(t(f"Mover o patch {self.lb(a)} ({self._nm(a)}) para {self.lb(to)}?\n\n{others}. Isso grava "
                         f"{hi - lo + 1} patches na memória da pedaleira. Antes, o PedalForge guarda uma cópia deles "
                         f"em {settings.backups(self.win.cfg)}.", f"Move patch {self.lb(a)} ({self._nm(a)}) to {self.lb(to)}?\n\n{others}. This writes {hi - lo + 1} patches to the pedal's memory. First, PedalForge keeps a copy of them in {settings.backups(self.win.cfg)}.")) or not self._settle(set(range(lo, hi + 1))):
            return
        self.live.move_patch(a, to, settings.backups(self.win.cfg))

    def _copy_patch(self, a, b):
        if not self.live.is_connected or a == b:
            return
        if not self._ask(t(f"Substituir o patch {self.lb(b)} ({self._nm(b)}) por uma cópia de {self.lb(a)} "
                         f"({self._nm(a)})?\n\nO {self.lb(b)} de agora é apagado. Antes, o PedalForge guarda uma "
                         f"cópia dele em {settings.backups(self.win.cfg)}.", f"Replace patch {self.lb(b)} ({self._nm(b)}) with a copy of {self.lb(a)} ({self._nm(a)})?\n\nThe current {self.lb(b)} is deleted. First, PedalForge keeps a copy of it in {settings.backups(self.win.cfg)}.")) or not self._settle({a}):
            return
        if self.program == b:                                   # replaced anyway: its changes go too
            self.held = False
        self.live.copy_patch(a, b, settings.backups(self.win.cfg))

    def _read_all(self):
        if not self.live.is_connected:
            return
        folder = settings.backups(self.win.cfg)
        name = t(f"{time.strftime('%Y-%m-%d %H%M')} {self.live.found.name} todos os patches.syx", f"{time.strftime('%Y-%m-%d %H%M')} {self.live.found.name} all patches.syx")
        path, _ = QFileDialog.getSaveFileName(self, t("Salvar backup de todos os patches", "Save a backup of all patches"), str(folder / name),
                                              "SysEx (*.syx)")
        if not path:
            return
        path = Path(path)
        if path.suffix.lower() != ".syx":
            path = path.with_name(path.name + ".syx")
        self.reading_all = True
        self.live.read_all(path)

    def _restore(self):
        if not self.live.is_connected:
            return
        folder = settings.backups(self.win.cfg)
        path, _ = QFileDialog.getOpenFileName(self, t("Restaurar backup", "Restore backup"), str(folder if folder.exists() else Path.home()),
                                              t("SysEx (*.syx);;Todos os arquivos (*)", "SysEx (*.syx);;All files (*)"))
        if path:
            self._import(path, restore=True)

    def _named(self, n, name):
        self._set_name(n, name, save=False)

    def _export(self):
        if self.patch is None or not self.live.is_connected:
            return
        n = f"{self.lb(self.program)} " if self.program >= 0 else ""
        safe = "".join(c if c.isalnum() or c in " -_.+" else "_" for c in self.patch.name).strip() or "patch"
        start = Path(self.win.cfg.get("syx_folder") or Path.home()) / f"{n}{safe}.syx"
        path, _ = QFileDialog.getSaveFileName(self, t("Exportar patch", "Export patch"), str(start), "SysEx (*.syx)")
        if not path:
            return
        Path(path).write_bytes(self.patch.to_message(self.live.model))
        self.win.cfg["syx_folder"] = str(Path(path).parent)
        settings.save(self.win.cfg)
        self.win.statusBar().showMessage(t(f"Patch exportado: {path}", f"Patch exported: {path}"), 8000)

    def _import(self, path=None, restore=False):
        if not self.live.is_connected:
            return
        if not path:
            path, _ = QFileDialog.getOpenFileName(self, t("Importar .syx", "Import .syx"), self.win.cfg.get("syx_folder", ""),
                                                  t("SysEx (*.syx);;Todos os arquivos (*)", "SysEx (*.syx);;All files (*)"))
            if not path:
                return
            self.win.cfg["syx_folder"] = str(Path(path).parent)
            settings.save(self.win.cfg)
        items, other = patch.read_syx(Path(path).read_bytes(), self.live.model)
        if not items:
            QMessageBox.warning(self, "PedalForge", t(f"Nenhum patch da {self.live.found.name} neste arquivo", f"No {self.live.found.name} patch in this file")
                                + (t(f" ({other} mensagem(ns) de outra pedaleira ou com erro).", f" ({other} message(s) from another pedal or with errors).") if other else "."))
            return
        if restore and (len(items) == 1 or any(n is None for n, _ in items)):
            QMessageBox.warning(self, "PedalForge", t("Este arquivo não é um backup de patches (tem um patch avulso ou "
                                "patches sem número). Para carregar um patch avulso, use \"Importar...\".", "This file is not a patch backup (it has a single patch or patches without a number). To load a single patch, use \"Import...\"."))
            return
        if len(items) == 1:
            p = items[0][1]
            where = f"patch {self.lb(self.program)}" if self.program >= 0 else t("patch aberto", "the open patch")
            if QMessageBox.question(self, "PedalForge", t(f"Carregar \"{p.name}\" no {where}?\n\nEle toca na hora, mas "
                                    "só fica gravado na pedaleira quando você clicar em \"Salvar no pedal\".", f"Load \"{p.name}\" into {where}?\n\nIt plays right away, but it is only kept on the pedal when you click \"Save to pedal\".")) \
                    != QMessageBox.Yes:
                return
            self.live.send_patch(p)
            return
        if any(n is None for n, _ in items):
            QMessageBox.warning(self, "PedalForge", t("Este arquivo tem vários patches sem número; não sei onde gravar "
                                "cada um.", "This file has several patches without a number; I don't know where to write each one."))
            return
        nums = sorted(n for n, _ in items)
        names = ", ".join(f"{self.lb(n)} {p.name}" for n, p in items[:6]) + (" ..." if len(items) > 6 else "")
        if QMessageBox.question(self, "PedalForge", t(f"Restaurar {len(items)} patches ({self.lb(nums[0])} a {self.lb(nums[-1])}) "
                                f"deste arquivo na pedaleira?\n\n{names}\n\nOs patches com esses números são "
                                f"substituídos. Antes, o PedalForge guarda um backup de todos em "
                                f"{settings.backups(self.win.cfg)}.", f"Restore {len(items)} patches ({self.lb(nums[0])} to {self.lb(nums[-1])}) from this file to the pedal?\n\n{names}\n\nThe patches with these numbers are replaced. First, PedalForge keeps a backup of all of them in {settings.backups(self.win.cfg)}.")) != QMessageBox.Yes:
            return
        self.live.write_patches(items, settings.backups(self.win.cfg))

    def _written(self, count, path):
        settings.save(self.win.cfg)
        QMessageBox.information(self, "PedalForge", t(f"{count} patch(es) gravado(s) na pedaleira.\n\nBackup de antes: "
                                f"{path}", f"{count} patch(es) written to the pedal.\n\nBackup from before: {path}"))

    def _read_all_done(self, path, cancelled):
        self.reading_all = False
        settings.save(self.win.cfg)
        if path is not None:
            self.win.statusBar().showMessage((t("Leitura incompleta. ", "Read incomplete. ") if cancelled else t("Todos os patches lidos. ", "All patches read. "))
                                             + f"Backup: {path}", 10000)
            QMessageBox.information(self, "PedalForge", t(f"Backup dos patches salvo em:\n{path}", f"Patch backup saved to:\n{path}"))
        elif self.live.auto_backup is not None:
            self.win.statusBar().showMessage(t(f"G5: cópia dos patches salva em {self.live.auto_backup}",
                                               f"G5: patches copied to {self.live.auto_backup}"), 10000)
            self.live.auto_backup = None

    def _busy(self, text):
        self.patches.drag_enabled = not text and self.live.is_connected
        if text:
            self.banner_text.setText(text)
            restyle(self.banner_text, "muted")
            self.btn_connect.hide()
            self.btn_cancel_read.setVisible(getattr(self, "reading_all", False))
            self.banner.show()
        else:
            self.btn_connect.show()
            self.btn_cancel_read.hide()
            if self.live.is_connected:
                self.banner.hide()
        for w in (self.board_scroll, self.library, self.btn_store, self.btn_discard, self.btn_reload, self.patches,
                  self.btn_read_all, self.btn_restore, self.chain, self.patch_name, self.btn_export,
                  self.btn_import):
            w.setEnabled(not text)

    # ------------------------------------------------------------ copy, paste, delete
    def _menu(self, pos, items):
        """items: (text, shortcut, enabled, action)."""
        m = QMenu(self)
        for text, keys, on, fn in items:
            act = m.addAction(text)
            act.setShortcut(QKeySequence(keys))
            act.setShortcutVisibleInContextMenu(True)
            act.setEnabled(bool(on))
            act.triggered.connect(fn)
        m.exec(pos)

    def _pedal_menu(self, slot, pos):
        if self.patch is None:
            return
        full = not effects.is_empty(self.patch.slots[slot].effect)
        clip = getattr(self, "pedal_clip", None)
        self._menu(pos, [
            (t("Copiar pedal", "Copy pedal"), "Ctrl+C", full, lambda: self._pedal_clip(slot, "copy")),
            (t("Colar ", "Paste ") + (self.catalogue[clip[0]].name if clip else "pedal"), "Ctrl+V", clip and self.live.is_connected,
             lambda: self._pedal_clip(slot, "paste")),
            (t("Apagar pedal", "Delete pedal"), "Del", full and self.live.is_connected, lambda: self._pedal_clip(slot, "delete")),
        ])

    def _pedal_clip(self, slot, kind):
        if self.patch is None:
            return
        s = self.patch.slots[slot]
        if kind == "copy":
            if not effects.is_empty(s.effect):
                self.pedal_clip = (s.effect, list(s.knobs), s.on)
                self.win.statusBar().showMessage(f"{self.catalogue[s.effect].name} copiado.", 4000)
            return
        if not self.live.is_connected:
            return
        if kind == "paste":
            clip = getattr(self, "pedal_clip", None)
            if clip is None:
                return
            eid, knobs, on = clip
            if not self._fits(slot, eid):
                self.win.statusBar().showMessage(self._fit_why(slot), 6000)
                return
            cost = lambda e: 0 if effects.is_empty(e) else self.catalogue[e].budget    # noqa: E731
            total = sum(cost(x.effect) for x in self.patch.slots) - cost(s.effect) + cost(eid)
            lim = self.limit_with([x.effect for x in self.patch.slots if x is not s] + [eid])
            if total > lim and QMessageBox.question(
                    self, "PedalForge", t(f"Com o {self.catalogue[eid].name} aqui o patch passa do limite de DSP "
                    f"({fmt(total)} de ~{lim:.0f}) e a pedaleira pode mostrar \"DSP Full!\" ou estalar. "
                    "Colar mesmo assim?", f"With {self.catalogue[eid].name} here the patch goes past the DSP limit ({fmt(total)} of ~{lim:.0f}) and the pedal may show \"DSP Full!\" or crackle. Paste anyway?")) != QMessageBox.Yes:
                return
        else:
            eid, knobs, on = self._empty_id(slot), [0] * self.spec.knobs, False
        s.effect, s.knobs, s.on = eid, list(knobs), on
        seq = [(slot, 1, eid)]
        if not effects.is_empty(eid):
            seq += [(slot, 2 + i, knobs[i]) for i in range(len(self.catalogue[eid].params))]
        seq.append((slot, 0, int(on)))
        if self.playing:
            self.live.send_sequence(seq)
            self.live.reload()                                  # read back what the pedal really has
        else:
            self.held = True
        self.active = None
        self._refresh_all()

    def _patch_menu(self, n, pos):
        clip = getattr(self, "patch_clip", None)
        on = self.live.is_connected
        self._menu(pos, [
            (t("Copiar patch", "Copy patch"), "Ctrl+C", True, lambda: self._patch_clip(n, "copy")),
            (t("Colar ", "Paste ") + (self.lb(clip) if clip is not None else "patch") + " aqui", "Ctrl+V",
             on and clip is not None and clip != n, lambda: self._patch_clip(n, "paste")),
            (t("Renomear patch", "Rename patch"), "F2", on, lambda: self._patch_clip(n, "rename")),
            (t("Apagar patch", "Delete patch"), "Del", on, lambda: self._patch_clip(n, "delete")),
        ])

    def _patch_clip(self, n, kind):
        if kind == "copy":
            self.patch_clip = n
            self.win.statusBar().showMessage(t(f"Patch {self.lb(n)} ({self._nm(n)}) copiado. Escolha outro e use "
                                             "Ctrl+V (ou o botão direito) para colar.", f"Patch {self.lb(n)} ({self._nm(n)}) copied. Choose another one and use Ctrl+V (or right-click) to paste."), 6000)
        elif kind == "paste" and getattr(self, "patch_clip", None) is not None:
            self._copy_patch(self.patch_clip, n)
        elif kind == "delete":
            self._delete_patch(n)
        elif kind == "rename":
            mem = getattr(self.live, "memory", None) or {}
            if self.live.is_connected and n in mem:
                self.patches.edit_name(n, mem[n].name, f"{self.lb(n)}   ")

    def _rename_patch(self, n, name):
        """Patch n gets the name: written straight to memory (08, backup first). The open patch with
        changes not saved only changes on the pedal, like the name field: it is kept with the rest."""
        mem = getattr(self.live, "memory", None) or {}
        if not self.live.is_connected or n not in mem:
            return
        if n == self.program and self.edited:
            self.patch_name.setText(name)
            self._rename()
            return
        renamed = copy.deepcopy(mem[n])
        renamed.name = name
        self.renaming = n
        self.live.replace_patch(n, renamed, settings.backups(self.win.cfg), "renomear")

    def _delete_patch(self, n):
        mem = getattr(self.live, "memory", None) or {}
        if not self.live.is_connected or n not in mem:
            return
        if not self._ask(t(f"Apagar o patch {self.lb(n)} ({self._nm(n)})?\n\nEle fica vazio: sem pedais e com o nome "
                         f"\"Vazio\". Antes, o PedalForge guarda uma cópia dele em {settings.backups(self.win.cfg)}.", f"Delete patch {self.lb(n)} ({self._nm(n)})?\n\nIt becomes empty: no pedals and the name \"Vazio\". First, PedalForge keeps a copy of it in {settings.backups(self.win.cfg)}.")):
            return
        if self.program == n:                                   # erased anyway: its changes go too
            self.held = False
        empty = copy.deepcopy(mem[n])
        empty.slots = [patch.Slot(False, self._empty_id(k), [0] * empty.spec.knobs) for k in range(len(empty.slots))]
        empty.name = "Vazio"
        empty.level = 100
        self.live.replace_patch(n, empty, settings.backups(self.win.cfg), "apagar")

    def _patches_moved(self, a, to, lo, hi, names):
        for k, name in enumerate(names):
            self._set_name(lo + k, name, save=(k == len(names) - 1))
        rows = list(range(lo, hi + 1))
        if to < a:
            rows.reverse()                                      # the wave runs the way the patch went
        self.patches.flash([to], start=190, duration=1600)
        self.patches.flash([r for r in rows if r != to], start=90, duration=700,
                           stagger=max(12, min(60, 600 // max(1, len(rows)))))
        self.win.statusBar().showMessage(t(f"Patch {self.lb(a)} movido para {self.lb(to)}.", f"Patch {self.lb(a)} moved to {self.lb(to)}."), 6000)

    def _patch_copied(self, a, b, name):
        self._set_name(b, name)
        if a < 0 and getattr(self, "renaming", None) == b:
            self.renaming = None
            self.patches.flash([b], colour=(127, 224, 163), start=170, duration=1400)
            self.win.statusBar().showMessage(t(f"Patch {self.lb(b)} renomeado para {name}.", f"Patch {self.lb(b)} renamed to {name}."), 6000)
            return
        if a < 0:                                               # erased
            self.patches.flash([b], colour=(255, 138, 122), start=170, duration=1400)
            self.win.statusBar().showMessage(f"Patch {self.lb(b)} apagado.", 6000)
            return
        self.patches.flash([b], colour=(127, 224, 163), start=200, duration=1600)
        self.patches.flash([a], start=90, duration=900)
        self.win.statusBar().showMessage(t(f"Patch {self.lb(b)} agora é uma cópia de {self.lb(a)}.", f"Patch {self.lb(b)} is now a copy of {self.lb(a)}."), 6000)

    def _patches_swapped(self, a, b, name_a, name_b):
        self._set_name(a, name_a)
        self._set_name(b, name_b)
        self.patches.flash([a, b])
        self.win.statusBar().showMessage(t(f"Patches {self.lb(a)} e {self.lb(b)} trocados de lugar.", f"Patches {self.lb(a)} and {self.lb(b)} swapped places."), 6000)

    # ------------------------------------------------------------ edits
    def _select(self, slot):
        if self.sel != slot:
            self.sel = slot
            self._refresh_board()
            self._refresh_knobs()
            self._refresh_library()

    # ------------------------------------------------------------ settings
    @property
    def playing(self):
        """Configurações > "Mudanças tocam na hora": off, changes stay on screen until stored."""
        return bool(self.win.cfg["live_edit"])

    def _step(self, mx):
        return 1 if self.win.cfg["wheel_step"] == "fine" else step_of(mx)

    def _param(self, slot, p, value):
        if self.playing:
            self.live.set_param(slot, p, value)
        else:
            self.held = True

    def _toggle(self, slot):
        if self.patch is None:
            return
        s = self.patch.slots[slot]
        s.on = not s.on
        self._param(slot, 0, int(s.on))
        self._refresh_slot(slot)
        if slot == self.sel:
            self._refresh_knobs()

    def _set_knob(self, slot, k, value):
        s = self.patch.slots[slot]
        e = self.catalogue[s.effect]
        if k >= len(e.params):
            return
        value = max(0, min(e.params[k][1], value))
        if value == s.knobs[k]:
            return
        s.knobs[k] = value
        self._param(slot, 2 + k, value)
        self.active = (slot, k)
        self._refresh_slot(slot)

    def _turn(self, slot, k, direction):
        if self.patch is None:
            return
        e = self.catalogue[self.patch.slots[slot].effect]
        if self.win.cfg["wheel_invert"]:
            direction = -direction
        if k < len(e.params):
            self._set_knob(slot, k, self.patch.slots[slot].knobs[k] + direction * self._step(e.params[k][1]))
            if slot != self.sel:
                self._select(slot)
            else:
                self._refresh_knobs()

    def _slider(self, k, value):
        eid = self.patch.slots[self.sel].effect if self.patch is not None else None
        if self.filling or eid is None or k >= len(self.catalogue[eid].params):    # a hidden row: not a knob
            return
        if effects.pedal_param(self.catalogue[eid].params[k][0]):
            return
        self._set_knob(self.sel, k, value)
        name = self.catalogue[eid].params[k][0]
        self.k_rows[k][2].setText(self._shown(eid, name, value))

    def _use_effect(self, item):
        if self.patch is None:
            return
        eid = item.data(Qt.UserRole)
        s = self.patch.slots[self.sel]
        if s.effect == eid:
            return
        e = self.catalogue[eid]
        s.effect = eid
        s.knobs = [d for _, _, d in e.params] + [0] * (self.spec.knobs - len(e.params))
        self._param(self.sel, 1, eid)
        self.active = None
        self._refresh_all()

    def _fix_slots(self):
        """The G5's slot 9 (pedal Z) stays put when the others are dragged."""
        fixed = tuple(k for k in range(self.spec.slots) if self._pedal_slot(k))
        self.board.fixed = self.chain.fixed = fixed

    def _swap(self, a, b):
        """Pedal a and pedal b change places. The pedal has no move command: each slot gets the
        other's effect, knobs and on/off (_send_slots)."""
        if self.patch is None or a == b:
            return
        if self._pedal_slot(a) != self._pedal_slot(b):         # G5: slot 9 has its own kind of effects
            self.win.statusBar().showMessage(self._fit_why(b if self._pedal_slot(b) else a), 6000)
            self._refresh_all()
            return
        old = list(self.patch.slots)
        self.patch.slots[a], self.patch.slots[b] = old[b], old[a]
        if self.sel in (a, b):
            self.sel = b if self.sel == a else a
        self._send_slots(old, [a, b])

    def _move_slot(self, a, to):
        """Pedal a goes to place `to` and the ones between shift one place toward where it was."""
        if self.patch is None or a == to:
            return
        lo, hi = min(a, to), max(a, to)
        pz = next((k for k in range(lo, hi + 1) if self._pedal_slot(k)), None)
        if pz is not None:                                      # G5: slot 9 never moves
            self.win.statusBar().showMessage(self._fit_why(pz), 6000)
            self._refresh_all()
            return
        old = list(self.patch.slots)
        self.patch.slots.insert(to, self.patch.slots.pop(a))
        if self.sel == a:
            self.sel = to
        elif lo <= self.sel <= hi:
            self.sel += -1 if a < to else 1
        self._send_slots(old, range(lo, hi + 1))

    def _send_slots(self, old, ks):
        """Sends slots ks, whose effects changed from old[k]: effect, knobs and on/off of each one.
        The slots that get cheaper go first, so the DSP never goes past the patch's total in
        between (no "DSP Full!")."""
        cost = lambda s: 0 if effects.is_empty(s.effect) else self.catalogue[s.effect].budget  # noqa: E731
        order = sorted(ks, key=lambda k: cost(self.patch.slots[k]) - cost(old[k]))
        seq = []
        for k in order:
            s = self.patch.slots[k]
            if s is old[k]:
                continue
            e = self.catalogue[s.effect]
            seq.append((k, 1, s.effect))
            seq += [(k, 2 + i, s.knobs[i]) for i in range(len(e.params))]
            seq.append((k, 0, int(s.on)))
        if self.playing:
            self.live.send_sequence(seq)
            self.live.reload()                                  # read back what the pedal really has
        else:
            self.held = True
        self.active = None
        self._refresh_all()

    def _discard(self):
        orig = self.stored_copy
        if orig is not None:                                    # selecting the patch again would let the
            self.held = False                                   # pedal's AUTO SAVE store the changes
            self.live.send_patch(copy.deepcopy(orig))
        elif self.program >= 0:
            self.live.select_patch(self.program)
            self.live.program = self.program
        else:
            QMessageBox.information(self, "PedalForge", t("Não sei qual é o número do patch atual. Escolha o patch "
                                    "na lista para recarregá-lo.", "I don't know the current patch's number. Choose the patch in the list to reload it."))

    def _store(self):
        if self.program < 0 or self.patch is None:
            return
        if self.win.cfg["confirm_store"] and QMessageBox.question(
                self, "PedalForge", t(f"Salvar as mudanças no patch {self.lb(self.program)} ({self.patch.name}) da "
                "pedaleira? O patch salvo antes é substituído.", f"Save the changes to patch {self.lb(self.program)} ({self.patch.name}) on the pedal? The patch saved before is replaced.")) != QMessageBox.Yes:
            return
        if getattr(self, "held", False):                        # changes kept on screen: send them first
            self.live.send_patch(self.patch)
            self.held = False
        self.live.store(self.program)

    def eventFilter(self, obj, e):
        if obj is getattr(self, "fx_search", None) and e.type() == e.Type.KeyPress:
            if e.key() == Qt.Key_Escape and obj.text():
                obj.clear()
                return True
            if e.key() == Qt.Key_Down and self.library.count():
                self.library.setFocus()
                self.library.setCurrentRow(0)
                return True
        return super().eventFilter(obj, e)

    def _use_first_effect(self):
        if self.library.count() and self.library.isEnabled():
            self._use_effect(self.library.item(0))

    def _hint_library(self):
        self.fx_hint.setText(t("Clique num efeito para colocá-lo no slot selecionado. ", "Click an effect to put it in the selected slot. ")
                             + (t("Os que não cabem no DSP que sobra neste patch estão escondidos.",
                                  "The ones that do not fit the DSP left in this patch are hidden.")
                                if self.fit_only.isChecked() else
                                t("Os apagados, com o custo em vermelho, não cabem no DSP que sobra neste patch.",
                                  "The faded ones, with the cost in red, do not fit the DSP left in this patch.")))

    def _set_fit_only(self, on):
        self.win.cfg["library_fit_only"] = bool(on)
        settings.save(self.win.cfg)
        self._hint_library()
        self._refresh_library()

    def _set_filter(self, cid):
        self.filter = cid
        self._refresh_library()

    # ------------------------------------------------------------ views
    def _refresh_all(self):
        p = self.patch
        self.patch_no.setText(f"Patch {self.lb(self.program)}" if self.program >= 0 else t("Patch (número desconhecido)", "Patch (unknown number)"))
        if not self.patch_name.hasFocus():
            self.patch_name.setText(p.name)
        self._show_level()
        self.btn_store.setEnabled(self.live.is_connected and self.program >= 0)
        self.btn_store.setToolTip("" if self.program >= 0 else t("Escolha o patch na lista para saber o número dele", "Choose the patch in the list to know its number"))
        self._refresh_board()
        self._refresh_knobs()
        self._refresh_library()
        self._refresh_dsp()
        self._refresh_foot()

    def _refresh_slot(self, k):
        s = self.patch.slots[k]
        act = self.active[1] if self.active and self.active[0] == k else None
        self.board.slots[k].set_state(self.catalogue[s.effect], s.knobs, s.on, k == self.sel, act)

    def _refresh_board(self):
        if self.patch is None:
            return
        n = len(self.patch.slots)
        if len(self.board.slots) != n:                      # G3 6 slots, G5 9
            self.board.set_count(n)
            self.chain.set_count(n)
            self._fix_slots()
            self.sel = min(self.sel, n - 1)
        for k in range(n):
            self._refresh_slot(k)
        self.board.relayout()
        self._refresh_chain()

    def _refresh_dsp(self):
        parts = [(self.catalogue[s.effect].budget, self.catalogue[s.effect].colour, self.catalogue[s.effect].name)
                 for s in self.patch.slots if not effects.is_empty(s.effect)]
        total = sum(c for c, _, _ in parts)
        self.dsp_total.setText(fmt(total))
        lim = self.dsp_limit
        k = lim / effects.DSP_LIMIT                             # the warning colours scale with the pedal's limit
        name = "dspBad" if total >= effects.DSP_BAD * k else "dspWarn" if total >= effects.DSP_WARN * k else "dspNum"
        nam = any(effects.is_nam(self.catalogue.get(s.effect)) for s in self.patch.slots)
        self.dsp_note.setText(t(f"G5 com NAM: limite {lim:.0f} (medido; acima disso a captura estala)",
                                f"G5 with NAM: limit {lim:.0f} (measured; past it the capture crackles)") if self.spec is patch.G5 and nam
                              else t("G5: nenhum limite achado (os 8 amps mais pesados juntos funcionam)",
                                "G5: no limit found (its 8 heaviest amps work together)") if self.spec is patch.G5
                              else t(f"Limite da G3: {lim:.0f} (processamento liberado, 372 MHz)", f"G3 limit: {lim:.0f} (unlocked processing, 372 MHz)")
                              if effects.G3_BOOST else t(f"Limite da G3: {lim:.0f} (medido no pedal)", f"G3 limit: {lim:.0f} (measured on the pedal)"))
        self.dsp_meter.limit, self.dsp_meter.scale = lim, effects.DSP_SCALE * k
        restyle(self.dsp_total, name)
        self.dsp_free.setText(t(f"de ~{self.dsp_limit:.0f} · ", f"of ~{self.dsp_limit:.0f} · ") + (t(f"passa {fmt(total - self.dsp_limit)}", f"over by {fmt(total - self.dsp_limit)}")
                              if total > self.dsp_limit else t(f"sobram {fmt(self.dsp_limit - total)}", f"{fmt(self.dsp_limit - total)} left")))
        self.dsp_meter.set_parts(parts)
        self._dsp_total = total

    def _refresh_knobs(self):
        if self.patch is None:
            return
        s = self.patch.slots[self.sel]
        e = self.catalogue[s.effect]
        self.k_title.setText(e.name)
        self.k_title.setToolTip(effect_info.effect_tip(e))
        cost = fmt(e.cost) if not e.empty else "0"
        self.k_sub.setText(t(f"{e.cat_label} · slot {self.sel + 1} · custo {cost}", f"{e.cat_label} · slot {self.sel + 1} · cost {cost}") + ("" if s.on else " · desligado"))
        self.k_toggle.setText(t("Desligar", "Turn off") if s.on else t("Ligar", "Turn on"))
        self.k_toggle.setVisible(not e.empty)
        self.filling = True
        for k, (cell, name, val, slider) in enumerate(self.k_rows):
            if k < len(e.params):
                pn, mx, _ = e.params[k]
                name.setText(pn)
                slider.setRange(0, mx)
                slider.setSingleStep(self._step(mx))
                slider.setPageStep(max(step_of(mx), mx // 10))
                slider.setValue(min(s.knobs[k], mx))
                slider.setAccessibleName(pn)
                val.setText(self._shown(s.effect, pn, s.knobs[k]))
                fixed = effects.pedal_param(pn)                # the pedal's own: MIDI cannot change it
                slider.setEnabled(not fixed)
                cell.setToolTip(t("Ajuste do curso do pedal Z: a G5 não aceita mudá-lo pelo USB, só na pedaleira.",
                                  "Z pedal travel setting: the G5 does not take it over USB, only on the pedal.") if fixed
                                else effect_info.knob_tip(e, k))
                cell.show()
            else:
                cell.hide()
        self.filling = False

    def _refresh_library(self):
        if self.patch is None:
            return
        cur = self.patch.slots[self.sel]
        base = sum(self.catalogue[s.effect].budget for k, s in enumerate(self.patch.slots)   # the others' DSP
                   if k != self.sel and not effects.is_empty(s.effect))
        others = [s.effect for k, s in enumerate(self.patch.slots) if k != self.sel]
        lim = lambda e: self.limit_with(others + [e.id])        # noqa: E731  (the NAM lowers the G5's limit)
        self.library.clear()
        query = self.fx_search.text().strip()
        items = sorted((e for e in self.catalogue.values()
                        if not e.empty and not e.hidden and self._fits(self.sel, e.id) and (self.filter == "all" or e.cat == self.filter) and matches(query, e)),
                       key=lambda e: (list(effects.CATS).index(e.cat), e.name.lower()))
        hidden = 0
        if self.fit_only.isChecked():                # the slot's own effect stays, even past the limit
            fit = [e for e in items if e.id == cur.effect or base + e.budget <= lim(e)]
            hidden, items = len(items) - len(fit), fit
        empty = self.catalogue[self._empty_id(self.sel)]
        show_empty = self.filter == "all" and (not query or matches(query, empty))
        chip = next(text for c, text in CHIPS if c == self.filter)
        where, where_en = (f" em {chip}", f" in {chip}") if self.filter != "all" else ("", "")
        msg = ""
        if hidden and (query or not items):          # the filter hid what was asked for
            free = fmt(max(0.0, self.limit_with(others) - base))
            msg = t(f"{hidden} efeito(s){where} não cabem no DSP que sobra (livre: {free}). "
                    "Desligue “Só os disponíveis” para ver todos.",
                    f"{hidden} effect(s){where_en} do not fit the DSP left (free: {free}). "
                    "Turn off “Available only” to see them all.")
        elif query and not items and not show_empty:
            msg = t(f"Nenhum efeito com “{query}”{where}.", f"No effect with “{query}”{where_en}.")
        self.fx_none.setText(msg)
        self.fx_none.setVisible(bool(msg))
        for e in [empty] + items if show_empty else items:
            over = not e.empty and base + e.budget > lim(e)
            cost = "" if e.empty else fmt(e.cost)
            tag = "  · PedalForge" if e.custom else ""
            it = QListWidgetItem(f"{e.name}{tag}")
            it.setData(Qt.DecorationRole, QColor(e.colour))
            it.setData(COST_ROLE, cost)
            it.setData(Qt.UserRole, e.id)
            it.setData(OVER_ROLE, over)
            it.setForeground(QColor(theme.TEXT))
            tip = effect_info.effect_tip(e)
            it.setToolTip((tip + "\n" if tip else "") + t(f"{e.cat_label} · custo {cost or '0'}", f"{e.cat_label} · cost {cost or '0'}")
                          + (t(" · Z-Pedal: fica no slot 9, que tem DSP próprio",
                               " · Z-Pedal: goes in slot 9, which has DSP of its own") if e.zpedal and not e.empty else "")
                          + (t(f" · não cabe: passaria do limite de DSP em {fmt(base + e.budget - lim(e))}", f" · does not fit: it would go past the DSP limit by {fmt(base + e.budget - lim(e))}")
                             if over else ""))
            if e.id == cur.effect:
                it.setBackground(QColor(theme.ACCENT_BG))
            self.library.addItem(it)

