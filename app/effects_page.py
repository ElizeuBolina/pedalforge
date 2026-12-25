"""Efeitos: every effect of the pedal, grouped by type. Clicking one shows what it is (full name, the name the pedal
shows, type, description, what each knob does: app/effect_info.py, editable), its DSP cost and, on the G3, how
much of the image is its alone (g3/docs/g3_effect_sizes_2.10.json, g3/g3_effect_sizes.py). Each G3 effect can be
marked disabled for the next image (settings "g3_disabled": [ID]); the header shows the image's extra room in
use and what the disabled effects would free. Nothing here writes to the pedal."""
import json
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QBrush, QColor
from PySide6.QtWidgets import (QAbstractItemView, QComboBox, QFrame, QGridLayout, QHBoxLayout, QHeaderView, QLabel,
                               QLineEdit, QMessageBox, QPlainTextEdit, QProgressBar, QPushButton, QScrollArea,
                               QSplitter, QTableWidget, QTableWidgetItem, QTreeWidget, QTreeWidgetItem, QVBoxLayout,
                               QWidget)

from .i18n import num, t
from . import effect_info, effects, settings

SIZES = Path(__file__).resolve().parent.parent / "g3" / "docs" / "g3_effect_sizes_2.10.json"
NOT_DISABLED = {effects.THRU, 2}          # the empty slot, and Z-Organ (the template every library pedal copies)
SECTION = 10952                           # the G3 image's extra room (library.py), more without the rhythm drums
RHYTHM_FREE = 87404
ART = 512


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


class EffectsPage(QWidget):
    def __init__(self, win):
        super().__init__()
        self.win = win
        self.setObjectName("page")
        self.cur = None                                    # the Effect shown on the right
        outer = QVBoxLayout(self)
        outer.setContentsMargins(28, 22, 28, 22)
        outer.setSpacing(12)

        top = QHBoxLayout()
        head = QVBoxLayout()
        head.addWidget(label(t("Efeitos da pedaleira", "Pedal effects"), "h1"))
        head.addWidget(label(t("Todos os efeitos, por tipo. Clique num efeito para ver e editar o que ele é e o que cada "
                               "parâmetro faz. Na G3, desabilitar marca o efeito para sair da próxima imagem e liberar a "
                               "memória que só ele usa.",
                               "Every effect, by type. Click one to see and edit what it is and what each knob does. On "
                               "the G3, disabling marks the effect to leave the next image and free the memory only it "
                               "uses."), "muted", wrap=True))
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

        split = QSplitter(Qt.Horizontal)
        outer.addWidget(split, 1)

        left = QWidget()
        lv = QVBoxLayout(left)
        lv.setContentsMargins(0, 0, 0, 0)
        self.search = QLineEdit()
        self.search.setObjectName("search")
        self.search.setClearButtonEnabled(True)
        self.search.setPlaceholderText(t("Buscar efeito (nome, tipo ou descrição)", "Search effect (name, type or description)"))
        self.search.textChanged.connect(lambda _t: self.refresh())
        lv.addWidget(self.search)
        self.tree = QTreeWidget()
        self.tree.setObjectName("fxTree")
        self.tree.setColumnCount(4)
        self.tree.setHeaderLabels([t("Efeito", "Effect"), t("Nome", "Name"), t("Tamanho", "Size"), "DSP"])
        self.tree.setSelectionMode(QAbstractItemView.SingleSelection)
        self.tree.setRootIsDecorated(True)
        self.tree.setUniformRowHeights(True)
        hdr = self.tree.header()
        hdr.setSectionResizeMode(0, QHeaderView.ResizeToContents)
        hdr.setSectionResizeMode(1, QHeaderView.Stretch)
        hdr.setSectionResizeMode(2, QHeaderView.ResizeToContents)
        hdr.setSectionResizeMode(3, QHeaderView.ResizeToContents)
        self.tree.currentItemChanged.connect(self._picked)
        lv.addWidget(self.tree, 1)
        split.addWidget(left)

        scroll = QScrollArea()
        scroll.setObjectName("pageScroll")
        scroll.setWidgetResizable(True)
        card = QFrame()
        card.setObjectName("card")
        scroll.setWidget(card)
        rv = QVBoxLayout(card)
        rv.setContentsMargins(18, 14, 18, 14)
        rv.setSpacing(10)
        head = QHBoxLayout()
        self.d_title = label("—", "h2")
        head.addWidget(self.d_title, 1)
        self.d_toggle = QPushButton()
        self.d_toggle.clicked.connect(self._toggle)
        head.addWidget(self.d_toggle)
        rv.addLayout(head)
        self.d_facts = label("", "muted", wrap=True)
        rv.addWidget(self.d_facts)

        g = QGridLayout()
        g.setHorizontalSpacing(12)
        g.setVerticalSpacing(8)
        g.addWidget(label(t("Na pedaleira", "On the pedal")), 0, 0)
        self.f_abbr = QLineEdit()
        self.f_abbr.setReadOnly(True)
        self.f_abbr.setToolTip(t("O nome que a pedaleira mostra (vem do firmware).", "The name the pedal shows (from the firmware)."))
        g.addWidget(self.f_abbr, 0, 1)
        g.addWidget(label(t("Nome", "Name")), 1, 0)
        self.f_name = QLineEdit()
        g.addWidget(self.f_name, 1, 1)
        g.addWidget(label(t("Tipo", "Type")), 2, 0)
        self.f_type = QComboBox()
        for c in effect_info.TYPES:
            self.f_type.addItem(effects.CATS[c][0], c)
        g.addWidget(self.f_type, 2, 1)
        g.addWidget(label(t("Descrição", "Description")), 3, 0, Qt.AlignTop)
        self.f_desc = QPlainTextEdit()
        self.f_desc.setFixedHeight(84)
        g.addWidget(self.f_desc, 3, 1)
        rv.addLayout(g)

        rv.addWidget(label(t("Parâmetros", "Knobs"), "h2"))
        self.f_params = QTableWidget(0, 4)
        self.f_params.setObjectName("fxParams")
        self.f_params.setAlternatingRowColors(True)
        self.f_params.setHorizontalHeaderLabels([t("Parâmetro", "Knob"), t("Faixa", "Range"), t("Padrão", "Default"),
                                                 t("O que faz", "What it does")])
        ph = self.f_params.horizontalHeader()
        for c in range(3):
            ph.setSectionResizeMode(c, QHeaderView.ResizeToContents)
        ph.setSectionResizeMode(3, QHeaderView.Stretch)
        self.f_params.verticalHeader().hide()
        self.f_params.setWordWrap(True)
        rv.addWidget(self.f_params, 1)

        btns = QHBoxLayout()
        self.b_save = QPushButton(t("Salvar", "Save"))
        self.b_save.setObjectName("primary")
        self.b_save.clicked.connect(self._save)
        btns.addWidget(self.b_save)
        self.b_reset = QPushButton(t("Restaurar padrão", "Restore defaults"))
        self.b_reset.clicked.connect(self._reset)
        btns.addWidget(self.b_reset)
        btns.addStretch(1)
        self.d_saved = label("", "muted")
        btns.addWidget(self.d_saved)
        rv.addLayout(btns)
        split.addWidget(scroll)
        split.setStretchFactor(0, 5)
        split.setStretchFactor(1, 6)
        split.setSizes([560, 680])
        self._show(None)

    # ------------------------------------------------------------ data
    @property
    def pedal(self):
        return self.win.editor_page.spec.pedal

    def catalogue(self):
        return {i: e for i, e in self.win.editor_page.catalogue.items() if not e.empty and not e.hidden}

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

    # ------------------------------------------------------------ list
    def refresh(self):
        keep = self.cur.id if self.cur is not None else None
        cat = self.catalogue()
        off = disabled(self.win.cfg) if self.pedal == "g3" else set()
        sz = sizes() if self.pedal == "g3" else {}
        query = self.search.text().strip().lower()
        self.tree.blockSignals(True)
        self.tree.clear()
        groups = {}
        pick = None
        for typ in effect_info.TYPES:
            groups[typ] = []
        for e in cat.values():
            info = effect_info.get(e)
            hay = f"{e.name} {info.name} {info.desc} {effects.CATS[info.type][0]}".lower()
            if query and query not in hay:
                continue
            groups.setdefault(info.type, []).append((e, info))
        for typ, items in groups.items():
            if not items:
                continue
            total = sum(sz.get(e.id, {}).get("total", 0) for e, _ in items)
            top = QTreeWidgetItem([f"{effects.CATS[typ][0]}  ({len(items)})", "", kb(total) if sz else "", ""])
            top.setForeground(0, QBrush(QColor(effects.CATS[typ][1]).lighter(150)))
            f = top.font(0)
            f.setBold(True)
            top.setFont(0, f)
            top.setFlags(top.flags() & ~Qt.ItemIsSelectable)
            self.tree.addTopLevelItem(top)
            for e, info in sorted(items, key=lambda x: x[0].name.lower()):
                s = sz.get(e.id)
                it = QTreeWidgetItem([e.name, info.name, kb(s["total"]) if s else "", num(e.cost) if e.cost else ""])
                it.setData(0, Qt.UserRole, e.id)
                it.setToolTip(1, effect_info.effect_tip(e))
                if e.id in off:
                    for c in range(4):
                        it.setForeground(c, QBrush(QColor("#6b6f78")))
                    it.setText(1, (info.name + "  · " if info.name else "") + t("desabilitado", "disabled"))
                top.addChild(it)
                if e.id == keep:
                    pick = it
            top.setExpanded(True)
        self.tree.blockSignals(False)
        if pick is not None:
            self.tree.setCurrentItem(pick)
        self._show(cat.get(keep) if pick is not None else None)
        self._refresh_memory()

    def _picked(self, item, _prev):
        eid = item.data(0, Qt.UserRole) if item is not None else None
        self._show(self.catalogue().get(eid) if eid is not None else None)

    # ------------------------------------------------------------ detail
    def _show(self, e):
        self.cur = e
        on = e is not None
        for w in (self.f_name, self.f_type, self.f_desc, self.f_params, self.b_save, self.b_reset):
            w.setEnabled(on)
        self.d_saved.setText("")
        if not on:
            self.d_title.setText(t("Escolha um efeito na lista", "Pick an effect in the list"))
            self.d_facts.setText("")
            self.d_toggle.hide()
            for w in (self.f_abbr, self.f_name):
                w.clear()
            self.f_desc.clear()
            self.f_params.setRowCount(0)
            return
        info = effect_info.get(e)
        self.d_title.setText(info.title)
        facts = [f"ID {e.id}", t(f"custo de DSP {num(e.cost)}", f"DSP cost {num(e.cost)}")]
        s = sizes().get(e.id) if self.pedal == "g3" else None
        if s and not e.custom:
            facts.append(t(f"ocupa {kb(s['total'])} só dele (código {kb(s['code'])}, tela {kb(s['art'])})",
                           f"takes {kb(s['total'])} of its own (code {kb(s['code'])}, screen {kb(s['art'])})"))
            if s["code"] == 0:
                facts.append(t("o código é compartilhado com outros efeitos", "its code is shared with other effects"))
        if e.custom:
            facts.append(t("efeito do PedalForge", "PedalForge effect"))
        if info.edited:
            facts.append(t("editado por você", "edited by you"))
        self.d_facts.setText(" · ".join(facts))
        can = self.pedal == "g3" and not e.custom and e.id not in NOT_DISABLED
        self.d_toggle.setVisible(can)
        if can:
            off = e.id in disabled(self.win.cfg)
            self.d_toggle.setText(t("Habilitar", "Enable") if off else t("Desabilitar", "Disable"))
            self.d_toggle.setObjectName("" if off else "danger")
            self.d_toggle.style().unpolish(self.d_toggle)
            self.d_toggle.style().polish(self.d_toggle)
        self.f_abbr.setText(e.name)
        self.f_name.setText(info.name)
        self.f_type.setCurrentIndex(max(0, self.f_type.findData(info.type)))
        self.f_desc.setPlainText(info.desc)
        self.f_params.setRowCount(len(e.params))
        for r, (pn, mx, df) in enumerate(e.params):
            for c, v in enumerate((pn, f"0–{mx}", str(df))):
                cell = QTableWidgetItem(v)
                cell.setFlags(cell.flags() & ~Qt.ItemIsEditable)
                self.f_params.setItem(r, c, cell)
            self.f_params.setItem(r, 3, QTableWidgetItem(info.params.get(pn, "")))
        self.f_params.resizeRowsToContents()

    def _save(self):
        e = self.cur
        if e is None:
            return
        knobs = {self.f_params.item(r, 0).text(): (self.f_params.item(r, 3).text() if self.f_params.item(r, 3) else "")
                 for r in range(self.f_params.rowCount())}
        try:
            effect_info.save(e, self.f_name.text(), self.f_type.currentData(), self.f_desc.toPlainText(), knobs)
        except OSError as err:
            QMessageBox.warning(self, "PedalForge", t(f"Não deu para salvar: {err}", f"Could not save: {err}"))
            return
        self._changed()
        self.d_saved.setText(t("Salvo.", "Saved."))

    def _reset(self):
        if self.cur is None:
            return
        effect_info.reset(self.cur)
        self._changed()
        self.d_saved.setText(t("Padrão restaurado.", "Defaults restored."))

    def _changed(self):
        """The editor's catalogue takes the new types (colour, chips) and tips."""
        ed = self.win.editor_page
        ed._cat_key = None
        msg = self.d_saved.text()
        self.refresh()
        self.d_saved.setText(msg)
        if ed.patch is not None:
            ed._refresh_all()

    def _toggle(self):
        e = self.cur
        if e is None:
            return
        cfg = self.win.cfg
        off = e.id not in disabled(cfg)
        set_disabled(cfg, e.id, off)
        settings.save(cfg)
        self.refresh()
        self.win.statusBar().showMessage(
            t(f"{e.name} desabilitado para a próxima imagem.", f"{e.name} disabled for the next image.") if off else
            t(f"{e.name} habilitado de novo.", f"{e.name} enabled again."), 6000)
