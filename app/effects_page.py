"""Efeitos: every effect of the pedal as a card with its drawing (app/fx_art.py, as on the board), grouped by type.
Clicking a card opens its details in a window: the pedal drawn large, its screen as the G3 shows it (also inside a
drawing of the G3's three displays), what it is (full name, the name the pedal shows, type, description, what each
knob does: app/effect_info.py, editable), its DSP cost and, on the G3, how much of the image is its alone
(g3/docs/g3_effect_sizes_2.10.json, g3/g3_effect_sizes.py). Each G3 effect can be marked disabled for the next
image (settings "g3_disabled": [ID]); the header shows the image's extra room in use and what the disabled effects
would free. Nothing here writes to the pedal."""
import json
from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor, QPixmap
from PySide6.QtWidgets import (QComboBox, QDialog, QFrame, QGraphicsOpacityEffect, QGridLayout, QHBoxLayout,
                               QHeaderView, QLabel, QLineEdit, QMessageBox, QPlainTextEdit, QProgressBar,
                               QPushButton, QScrollArea, QSizePolicy, QTableWidget, QTableWidgetItem, QVBoxLayout,
                               QWidget)

from .i18n import num, t
from . import effect_info, effects, fx_art, settings

SIZES = Path(__file__).resolve().parent.parent / "g3" / "docs" / "g3_effect_sizes_2.10.json"
NOT_DISABLED = {effects.THRU, 2}          # the empty slot, and Z-Organ (the template every library pedal copies)
SECTION = 10952                           # the G3 image's extra room (library.py), more without the rhythm drums
RHYTHM_FREE = 87404
ART = 512
CARD_W, CARD_H, THUMB_H = 188, 250, 150


def label(text="", name=None, wrap=False):
    w = QLabel(text)
    if name:
        w.setObjectName(name)
    w.setWordWrap(wrap)
    return w


def kb(n):
    return f"{num(n / 1024, 1)} KB"


_sizes = None


def sizes():
    """{ID: {"code", "art", "total"}} of the G3 2.10 effects ({} if the table is missing)."""
    global _sizes
    if _sizes is None:
        try:
            raw = json.loads(SIZES.read_text(encoding="utf-8"))["effects"]
            _sizes = {int(k): v for k, v in raw.items()}
        except (OSError, ValueError, KeyError):
            _sizes = {}
    return _sizes


def disabled(cfg):
    return {int(i) for i in cfg.get("g3_disabled") or []}


def set_disabled(cfg, eid, off):
    ids = disabled(cfg)
    (ids.add if off else ids.discard)(eid)
    cfg["g3_disabled"] = sorted(ids)


class CardGrid(QWidget):
    """The cards in rows, as many per row as the width takes (re-laid out on resize)."""

    def __init__(self, cards, spacing=12):
        super().__init__()
        self.cards, self.sp, self.cols = cards, spacing, 0
        self.grid = QGridLayout(self)
        self.grid.setContentsMargins(0, 0, 0, 0)
        self.grid.setSpacing(spacing)
        self.grid.setAlignment(Qt.AlignLeft | Qt.AlignTop)
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Minimum)   # the width follows the page, not the cards
        self._lay(6)

    def _lay(self, cols):
        if cols == self.cols:
            return
        self.cols = cols
        for c in self.cards:
            self.grid.removeWidget(c)
        for k, c in enumerate(self.cards):
            self.grid.addWidget(c, k // cols, k % cols)

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self._lay(max(1, (e.size().width() + self.sp) // (CARD_W + self.sp)))

class GroupHeader(QLabel):
    """A type's title: a click opens or closes its group of cards."""
    toggled = Signal(bool)                                  # True: open

    def __init__(self, html, folded):
        super().__init__()
        self.html, self.open_ = html, not folded
        self.setObjectName("h2")
        self.setCursor(Qt.PointingHandCursor)
        self.setToolTip(t("Clique para abrir ou fechar", "Click to open or close"))
        self._draw()

    def _draw(self):
        arrow = "▾" if self.open_ else "▸"
        self.setText(f"<span style='color:#a9acb5'>{arrow}</span>&nbsp; {self.html}")

    def mouseReleaseEvent(self, e):
        if e.button() == Qt.LeftButton:
            self.open_ = not self.open_
            self._draw()
            self.toggled.emit(self.open_)


class EffectCard(QFrame):
    clicked = Signal(int)

    def __init__(self, e, info, size, off):
        super().__init__()
        self.eid = e.id
        self.setObjectName("fxCard")
        self.setFixedSize(CARD_W, CARD_H)
        self.setCursor(Qt.PointingHandCursor)
        colour = effects.CATS[info.type][1]
        self.setStyleSheet(f"QFrame#fxCard {{ border-top: 3px solid {colour}; }}")
        v = QVBoxLayout(self)
        v.setContentsMargins(8, 8, 8, 8)
        v.setSpacing(2)
        pic = QLabel()
        pic.setAlignment(Qt.AlignCenter)
        pic.setPixmap(fx_art.pedal_pixmap(e, CARD_W - 16, THUMB_H))
        pic.setFixedHeight(THUMB_H)
        v.addWidget(pic)
        name = label(e.name, "cardTitle")
        name.setAlignment(Qt.AlignHCenter)
        v.addWidget(name)
        full = QLabel()
        full.setObjectName("muted")
        full.setAlignment(Qt.AlignHCenter)
        full.setText(full.fontMetrics().elidedText(info.name if info.name != e.name else "", Qt.ElideRight, CARD_W - 18))
        v.addWidget(full)
        facts = [kb(size["total"])] if size else []
        if e.cost:
            facts.append(f"DSP {num(e.cost)}")
        v.addWidget(self._center(label(" · ".join(facts), "mono")))
        tag = label(t("DESABILITADO", "DISABLED") if off else t("não gravado", "not flashed") if e.id < 0 else
                    (t("editado", "edited") if info.edited else ""), "error" if off else "muted")
        tag.setAlignment(Qt.AlignHCenter)
        v.addWidget(tag)
        tip = effect_info.effect_tip(e)
        self.setToolTip(tip)
        if off:
            fade = QGraphicsOpacityEffect(pic)
            fade.setOpacity(0.35)
            pic.setGraphicsEffect(fade)

    @staticmethod
    def _center(w):
        w.setAlignment(Qt.AlignHCenter)
        return w

    def mouseReleaseEvent(self, e):
        if e.button() == Qt.LeftButton and self.rect().contains(e.position().toPoint()):
            self.clicked.emit(self.eid)


class EffectDialog(QDialog):
    """An effect's details: the pedal drawn, its screen on the G3, what it is and what each knob does, size and the
    enable/disable button. Only the user's own pedals (Biblioteca) can have their texts edited."""

    def __init__(self, page, e):
        super().__init__(page)
        self.page, self.e = page, e
        self.edit = effect_info.editable(e)
        self.setWindowTitle(e.name)
        self.resize(900, 660)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        scroll = QScrollArea()
        scroll.setObjectName("pageScroll")
        scroll.setWidgetResizable(True)
        outer.addWidget(scroll)
        body = QWidget()
        body.setObjectName("page")
        scroll.setWidget(body)
        v = QVBoxLayout(body)
        v.setContentsMargins(20, 16, 20, 16)
        v.setSpacing(10)

        head = QHBoxLayout()
        self.title = label("", "h2")
        head.addWidget(self.title, 1)
        self.toggle = QPushButton()
        self.toggle.clicked.connect(self._toggle)
        head.addWidget(self.toggle, 0, Qt.AlignTop)
        v.addLayout(head)
        self.facts = label("", "muted", wrap=True)
        v.addWidget(self.facts)

        pics = QHBoxLayout()
        pics.setSpacing(14)
        big = QLabel()
        big.setAlignment(Qt.AlignCenter)
        big.setPixmap(fx_art.pedal_pixmap(e, 250, 210))
        big.setFixedSize(250, 210)
        pics.addWidget(big)
        mem = page.mem()
        screen = fx_art.screen_for(mem, e, scale=3) if page.pedal == "g3" else None
        col = QVBoxLayout()
        col.addWidget(label(t("Na tela da pedaleira", "On the pedal's screen"), "muted"))
        if screen is not None:
            lcd = QLabel()
            lcd.setPixmap(QPixmap.fromImage(screen))
            lcd.setToolTip(t("A tela do efeito como a G3 mostra, com os valores padrão dos 3 primeiros parâmetros.",
                             "The effect's screen as the G3 shows it, with the first 3 knobs at their defaults."))
            col.addWidget(lcd)
        else:
            why = (t("Tela própria do PedalForge: ela é criada quando a imagem é gerada.",
                     "PedalForge's own screen: it is made when the image is built.") if e.custom else
                   t("Para ver a tela, indique o updater oficial da G3 2.10 em Configurações.",
                     "To see the screen, point to the official G3 2.10 updater in Settings.") if page.pedal == "g3" else
                   t("A tela da pedaleira só é mostrada para a G3 por enquanto.",
                     "The pedal's screen is shown for the G3 only, for now."))
            note = label(why, "muted", wrap=True)
            note.setMaximumWidth(384)
            col.addWidget(note)
        col.addStretch(1)
        pics.addLayout(col)
        pics.addStretch(1)
        v.addLayout(pics)

        g = QGridLayout()
        g.setHorizontalSpacing(10)
        g.setVerticalSpacing(6)
        if self.edit:
            g.addWidget(label(t("Nome", "Name"), "muted"), 0, 0)
            self.f_name = QLineEdit()
            self.f_name.setMaximumWidth(360)
            g.addWidget(self.f_name, 0, 1)
            g.addWidget(label(t("Tipo", "Type"), "muted"), 1, 0)
            self.f_type = QComboBox()
            self.f_type.setMaximumWidth(200)
            for c in effect_info.TYPES:
                self.f_type.addItem(effects.CATS[c][0], c)
            g.addWidget(self.f_type, 1, 1)
            g.addWidget(label(t("Descrição", "Description"), "muted"), 2, 0, Qt.AlignTop)
            self.f_desc = QPlainTextEdit()
            self.f_desc.setFixedHeight(54)
            g.addWidget(self.f_desc, 2, 1)
        else:
            self.desc = label("", None, wrap=True)
            g.addWidget(self.desc, 0, 0, 1, 2)
        g.setColumnStretch(1, 1)
        v.addLayout(g)

        v.addWidget(label(t("Parâmetros", "Knobs"), "h2"))
        self.f_params = QTableWidget(0, 4)
        self.f_params.setObjectName("fxParams")
        self.f_params.setAlternatingRowColors(True)
        self.f_params.setHorizontalHeaderLabels([t("Parâmetro", "Knob"), t("Faixa", "Range"), t("Padrão", "Default"),
                                                 t("O que faz (clique duas vezes para editar)", "What it does (double-click to edit)")
                                                 if self.edit else t("O que faz", "What it does")])
        ph = self.f_params.horizontalHeader()
        for c in range(3):
            ph.setSectionResizeMode(c, QHeaderView.ResizeToContents)
        ph.setSectionResizeMode(3, QHeaderView.Stretch)
        self.f_params.verticalHeader().hide()
        self.f_params.verticalHeader().setDefaultSectionSize(24)
        self.f_params.setWordWrap(True)
        self.f_params.setSelectionMode(QTableWidget.NoSelection)
        if not self.edit:
            self.f_params.setEditTriggers(QTableWidget.NoEditTriggers)
        v.addWidget(self.f_params)
        v.addStretch(1)

        btns = QHBoxLayout()
        if self.edit:
            save = QPushButton(t("Salvar", "Save"))
            save.setObjectName("primary")
            save.clicked.connect(self._save)
            btns.addWidget(save)
            reset = QPushButton(t("Restaurar padrão", "Restore defaults"))
            reset.clicked.connect(self._reset)
            btns.addWidget(reset)
        btns.addStretch(1)
        self.saved = label("", "muted")
        btns.addWidget(self.saved)
        close = QPushButton(t("Fechar", "Close"))
        close.clicked.connect(self.accept)
        btns.addWidget(close)
        v.addLayout(btns)
        self._fill()

    def _fill(self):
        e, page = self.e, self.page
        info = effect_info.get(e)
        self.title.setText(info.title)
        facts = [page.type_label(info.type)]
        if e.id >= 0:
            facts.append(f"ID {e.id}")
        facts.append(t(f"custo de DSP {num(e.cost)}", f"DSP cost {num(e.cost)}"))
        s = sizes().get(e.id) if page.pedal == "g3" else None
        if s and not e.custom:
            facts.append(t(f"ocupa {kb(s['total'])} só dele (código {kb(s['code'])}, tela {kb(s['art'])})",
                           f"takes {kb(s['total'])} of its own (code {kb(s['code'])}, screen {kb(s['art'])})"))
            if s["code"] == 0:
                facts.append(t("o código é compartilhado com outros efeitos", "its code is shared with other effects"))
        if e.custom:
            facts.append(t("efeito do PedalForge", "PedalForge effect"))
        if e.id < 0:
            facts.append(t("não está gravado na pedaleira agora (grave pela página Firmware)",
                           "not on the pedal now (flash it from the Firmware page)"))
        if info.edited:
            facts.append(t("editado por você", "edited by you"))
        self.facts.setText(" · ".join(facts))
        can = page.pedal == "g3" and not e.custom and e.id not in NOT_DISABLED and e.id >= 0
        self.toggle.setVisible(can)
        if can:
            off = e.id in disabled(page.win.cfg)
            self.toggle.setText(t("Habilitar", "Enable") if off else t("Desabilitar", "Disable"))
            self.toggle.setObjectName("primary" if off else "danger")
            self.toggle.style().unpolish(self.toggle)
            self.toggle.style().polish(self.toggle)
        if self.edit:
            self.f_name.setText(info.name)
            self.f_type.setCurrentIndex(max(0, self.f_type.findData(info.type)))
            self.f_desc.setPlainText(info.desc)
        else:
            self.desc.setText(info.desc)
        self.f_params.setRowCount(len(e.params))
        for r, (pn, mx, df) in enumerate(e.params):
            for c, val in enumerate((pn, f"0–{mx}", str(df))):
                cell = QTableWidgetItem(val)
                cell.setFlags(cell.flags() & ~Qt.ItemIsEditable)
                self.f_params.setItem(r, c, cell)
            cell = QTableWidgetItem(info.params.get(pn, ""))
            if not self.edit:
                cell.setFlags(cell.flags() & ~Qt.ItemIsEditable)
            self.f_params.setItem(r, 3, cell)
        self.f_params.resizeRowsToContents()
        hgt = self.f_params.horizontalHeader().height() + sum(self.f_params.rowHeight(r) for r in range(len(e.params))) + 4
        self.f_params.setFixedHeight(max(60, hgt))

    def _save(self):
        knobs = {self.f_params.item(r, 0).text(): (self.f_params.item(r, 3).text() if self.f_params.item(r, 3) else "")
                 for r in range(self.f_params.rowCount())}
        try:
            effect_info.save(self.e, self.f_name.text(), self.f_type.currentData(), self.f_desc.toPlainText(), knobs)
        except OSError as err:
            QMessageBox.warning(self, "PedalForge", t(f"Não deu para salvar: {err}", f"Could not save: {err}"))
            return
        self.page.changed()
        self._fill()
        self.saved.setText(t("Salvo.", "Saved."))

    def _reset(self):
        effect_info.reset(self.e)
        self.page.changed()
        self._fill()
        self.saved.setText(t("Padrão restaurado.", "Defaults restored."))

    def _toggle(self):
        cfg = self.page.win.cfg
        off = self.e.id not in disabled(cfg)
        set_disabled(cfg, self.e.id, off)
        settings.save(cfg)
        self.page.refresh()
        self._fill()
        self.saved.setText(t("Desabilitado para a próxima imagem.", "Disabled for the next image.") if off else
                           t("Habilitado de novo.", "Enabled again."))

class EffectsPage(QWidget):
    def __init__(self, win):
        super().__init__()
        self.win = win
        self.setObjectName("page")
        outer = QVBoxLayout(self)
        outer.setContentsMargins(28, 22, 28, 12)
        outer.setSpacing(12)

        top = QHBoxLayout()
        head = QVBoxLayout()
        head.addWidget(label(t("Efeitos da pedaleira", "Pedal effects"), "h1"))
        head.addWidget(label(t("Todos os efeitos, por tipo. Clique num efeito para ver o desenho, a tela na pedaleira e "
                               "o que cada parâmetro faz, e para editar as informações. Na G3, desabilitar marca o efeito "
                               "para sair da próxima imagem e liberar a memória que só ele usa.",
                               "Every effect, by type. Click one to see its drawing, its screen on the pedal and what each "
                               "knob does, and to edit its info. On the G3, disabling marks the effect to leave the next "
                               "image and free the memory only it uses."), "muted", wrap=True))
        top.addLayout(head, 1)
        mem = QVBoxLayout()
        mem.setSpacing(4)
        self.mem_title = label("", "h2")
        mem.addWidget(self.mem_title)
        self.mem_bar = QProgressBar()
        self.mem_bar.setTextVisible(False)
        self.mem_bar.setFixedHeight(10)
        self.mem_bar.setMinimumWidth(320)
        mem.addWidget(self.mem_bar)
        self.mem_text = label("", "muted", wrap=True)
        self.mem_text.setMaximumWidth(420)
        mem.addWidget(self.mem_text)
        top.addLayout(mem)
        outer.addLayout(top)

        self.search = QLineEdit()
        self.search.setObjectName("search")
        self.search.setClearButtonEnabled(True)
        self.search.setPlaceholderText(t("Buscar efeito (nome, tipo ou descrição)", "Search effect (name, type or description)"))
        self.search.textChanged.connect(lambda _t: self.refresh())
        bar = QHBoxLayout()
        bar.addWidget(self.search, 1)
        for text, closed in ((t("Expandir tudo", "Expand all"), False), (t("Recolher tudo", "Collapse all"), True)):
            b = QPushButton(text)
            b.clicked.connect(lambda _c=False, closed=closed: self.fold_all(closed))
            bar.addWidget(b)
        outer.addLayout(bar)

        scroll = QScrollArea()
        scroll.setObjectName("pageScroll")
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        outer.addWidget(scroll, 1)
        self.body = QWidget()
        self.body.setObjectName("page")
        scroll.setWidget(self.body)
        self.col = QVBoxLayout(self.body)
        self.col.setContentsMargins(0, 4, 6, 12)
        self.col.setSpacing(10)
        self._shown_key = None

    # ------------------------------------------------------------ data
    @property
    def pedal(self):
        return self.win.editor_page.spec.pedal

    def mem(self):
        """The G3 firmware (to read the screens), None if no updater was given."""
        fw = getattr(getattr(self.win, "firmware_page", None), "fw", None)
        return fw.mem if fw is not None and getattr(fw.pedal, "id", None) == "g3" else None

    def catalogue(self):
        """The editor's catalogue, plus CabIR and NAM when the pedal does not have them now (negative IDs: they are
        shown with the other IR effects, to be flashed from the Firmware page)."""
        out = {i: e for i, e in self.win.editor_page.catalogue.items() if not e.empty and not e.hidden}
        names = {e.name for e in out.values()}
        base = self.win.editor_page.fx
        if effects.CABIR_ID in base:
            if "CabIR" not in names:
                e = effects.with_cabir(base)[effects.CABIR_ID]
                out[-2] = effects.Effect(-2, e.name, e.cost, e.params, e.cat, custom=True)
            if "NAM" not in names:
                e = effects.with_nam(base, emptied=self.pedal != "g5")[effects.CABIR_ID]
                out[-1] = effects.Effect(-1, e.name, e.cost, e.params, e.cat, custom=True)
        return out

    @staticmethod
    def type_label(typ):
        """The group's title: CabIR and NAM share the IR group."""
        return t("IR + NAM", "IR + NAM") if typ == "cab" else effects.CATS[typ][0]

    def showEvent(self, e):
        super().showEvent(e)
        self.refresh()

    def _used(self):
        """(bytes in use of the image's extra room, its size) for the G3's next image."""
        cfg = self.win.cfg
        fwp = getattr(self.win, "firmware_page", None)
        limit = SECTION + (RHYTHM_FREE if cfg.get("g3_no_rhythm") else 0)
        used = 0
        if fwp is not None:
            try:
                if fwp.pedal.id == "g3" and fwp.project.irs:
                    used += fwp._space()["total"]
                from .library import pedal_bytes
                used += sum((pedal_bytes(m) or 0) + ART + 12 for m, _p, _h in fwp._library())
            except Exception:                              # noqa: BLE001  (no updater yet: nothing to count)
                pass
        return used, limit

    def _refresh_memory(self):
        if self.pedal != "g3":
            self.mem_title.setText(t("Memória", "Memory"))
            self.mem_bar.hide()
            self.mem_text.setText(t("O tamanho de cada efeito e o desabilitar valem só para a G3 por enquanto.",
                                    "Effect sizes and disabling are for the G3 only, for now."))
            return
        used, limit = self._used()
        free_fx = sum(sizes().get(i, {}).get("total", 0) for i in disabled(self.win.cfg))
        self.mem_bar.show()
        self.mem_bar.setRange(0, max(1, limit + free_fx))
        self.mem_bar.setValue(min(used, limit + free_fx))
        self.mem_title.setText(t(f"Memória: {kb(used)} de {kb(limit + free_fx)}", f"Memory: {kb(used)} of {kb(limit + free_fx)}"))
        n = len(disabled(self.win.cfg))
        text = t(f"Espaço extra da próxima imagem (CabIR, afinador, 372 MHz e pedais da biblioteca): {kb(limit)}",
                 f"The next image's extra room (CabIR, tuner, 372 MHz and library pedals): {kb(limit)}")
        text += t(" já sem a bateria do ritmo." if self.win.cfg.get("g3_no_rhythm") else " com a bateria do ritmo.",
                  " with the rhythm drums already out." if self.win.cfg.get("g3_no_rhythm") else " with the rhythm drums.")
        if n:
            text += t(f" {n} efeito(s) desabilitado(s) liberam mais {kb(free_fx)}.",
                      f" {n} disabled effect(s) free {kb(free_fx)} more.")
        self.mem_text.setText(text)

    # ------------------------------------------------------------ cards
    def refresh(self):
        cat = self.catalogue()
        off = disabled(self.win.cfg) if self.pedal == "g3" else set()
        sz = sizes() if self.pedal == "g3" else {}
        query = self.search.text().strip().lower()
        groups = {typ: [] for typ in effect_info.TYPES}
        for e in cat.values():
            info = effect_info.get(e)
            hay = f"{e.name} {info.name} {info.desc} {self.type_label(info.type)}".lower()
            if query and query not in hay:
                continue
            groups.setdefault(info.type, []).append((e, info))
        key = (self.pedal, query, tuple(sorted(off)),
               tuple((typ, tuple((e.id, e.name, e.cat, i.name, i.edited) for e, i in items)) for typ, items in groups.items()))
        self._refresh_memory()
        if key == self._shown_key:
            return
        self._shown_key = key
        while self.col.count():
            it = self.col.takeAt(0)
            w = it.widget()
            if w is not None:
                w.hide()
                w.setParent(None)
                w.deleteLater()
        shown = 0
        for typ, items in groups.items():
            if not items:
                continue
            total = sum(sz.get(e.id, {}).get("total", 0) for e, _ in items if not e.custom)
            colour = effects.CATS[typ][1]
            folded = typ in self.collapsed() and not query        # a search shows every group that matches
            head = GroupHeader(f"<span style='color:{QColor(colour).lighter(150).name()}'>{self.type_label(typ)}</span>"
                               f"<span style='color:#8d909a; font-weight:normal'>  ·  {len(items)} "
                               f"{t('efeito(s)', 'effect(s)')}{'  ·  ' + kb(total) if sz else ''}</span>", folded)
            head.toggled.connect(lambda open_, typ=typ: self._fold(typ, not open_))
            self.col.addWidget(head)
            cards = []
            for e, info in sorted(items, key=lambda x: x[0].name.lower()):
                card = EffectCard(e, info, None if e.custom else sz.get(e.id), e.id in off)
                card.clicked.connect(self.open)
                cards.append(card)
                shown += 1
            box = CardGrid(cards)
            box._lay(max(1, (self.body.width() + 12) // (CARD_W + 12)))
            box.setVisible(not folded)
            head.toggled.connect(box.setVisible)
            self.col.addWidget(box)
        if not shown:
            self.col.addWidget(label(t("Nenhum efeito com essa busca.", "No effect matches the search."), "muted"))
        self.col.addStretch(1)

    def collapsed(self):
        """The types whose group is closed (settings "fx_collapsed")."""
        return set(self.win.cfg.get("fx_collapsed") or [])

    def _fold(self, typ, closed):
        cl = self.collapsed()
        (cl.add if closed else cl.discard)(typ)
        self.win.cfg["fx_collapsed"] = sorted(cl)
        settings.save(self.win.cfg)

    def fold_all(self, closed):
        self.win.cfg["fx_collapsed"] = list(effect_info.TYPES) if closed else []
        settings.save(self.win.cfg)
        self._shown_key = None
        self.refresh()

    def open(self, eid):
        e = self.catalogue().get(eid)
        if e is not None:
            EffectDialog(self, e).exec()

    def changed(self):
        """The editor's catalogue takes the new types (colour, chips) and tips; the cards are redrawn."""
        ed = self.win.editor_page
        ed._cat_key = None
        self._shown_key = None
        self.refresh()
        if ed.patch is not None:
            ed._refresh_all()
