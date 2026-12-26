"""Efeitos: every effect of the pedal as a card with its drawing (app/fx_art.py, as on the board), grouped by type.
Clicking a card opens its details in a window: the pedal drawn large, its screen as the G3 shows it (also inside a
drawing of the G3's three displays), what it is (full name, the name the pedal shows, type, description, what each
knob does: app/effect_info.py, editable), its DSP cost and, on the G3, how much of the image is its alone
(g3/docs/g3_effect_sizes_2.10.json, g3/g3_effect_sizes.py). Each G3 effect can be marked to leave the next image
(settings "g3_disabled": [ID]; core.generate removes it with g3/g3_disable.py, EXPERIMENTAL). The header adds up the
next image's flash room (new section, rhythm without drums, removed effects) and what takes it: the Firmware page's
IRs (their real sizes) or NAM capture, the Biblioteca's pedals, tuner and 372 MHz. Nothing here writes to the pedal."""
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
SECTION = 10952                           # the G3 image's extra room (build_cabir_section.SEC_SIZE)
RHYTHM_FREE = 87404                       # g3_rhythm.FREED
CABIR_RAM = 0x8000                        # g3_rhythm.CABIR_LIMIT: CabIR's RAM window
ART = 512
CARD_W, CARD_H, THUMB_H = 188, 250, 150
LIB_BASE = -1000                          # card IDs of the library's pedals (Biblioteca): LIB_BASE - k


def label(text="", name=None, wrap=False):
    w = QLabel(text)
    if name:
        w.setObjectName(name)
    w.setWordWrap(wrap)
    return w


def kb(n):
    return f"{num(n / 1024, 1)} KB"


SIZE_HIGH = 6 * 1024                      # this much of the image (or more) is shown red; the new section is 10.7 KB
DSP_HIGH = 50.0                           # this DSP cost (or more) is red; a G3 patch takes up to 210 (260 at 372 MHz)


def scale_colour(x):
    """Green (little) -> yellow -> red (a lot) for x in 0..1."""
    x = min(1.0, max(0.0, x))
    return QColor.fromHsl(int(120 * (1 - x)), 170, 120).name()


def size_html(n):
    return f"<span style='color:{scale_colour(n / SIZE_HIGH)}'>{kb(n)}</span>"


def dsp_html(cost, prefix="DSP "):
    return f"<span style='color:{scale_colour(cost / DSP_HIGH)}'>{prefix}{num(cost)}</span>"


ORIGINS = {"stock": ("#3a3d46", "#c9ccd4"), "mine": ("#7a4a0e", "#ffd08a"), "pf": ("#164a52", "#9fe3ec")}


def origin_text(origin):
    return {"stock": t("FÁBRICA", "STOCK"), "mine": t("CRIADO", "CREATED"), "pf": "PEDALFORGE"}[origin]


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


def lib_listing(win):
    """[(manifest, path)] of the library's pedals (app/library.py)."""
    try:
        from .library import pedal_pkg
        return pedal_pkg.listing(settings.DIR)
    except Exception:                                        # noqa: BLE001
        return []


def shared_with(eid):
    """IDs of the effects the G3 effect shares code with (g3/g3_effect_audit.py): removing it is blocked."""
    try:
        import g3_disable
        return g3_disable.shared().get(int(eid), [])
    except Exception:                                        # noqa: BLE001
        return []


def freeable(eid, mem=None):
    """Flash removing the G3 effect gives back (its own code in whole fetch packets and, with the firmware,
    its own screen art), less 12 B per cut: g3/g3_disable.py. 0 when it shares code (blocked)."""
    s = sizes().get(eid)
    if not s or eid in NOT_DISABLED or shared_with(eid):
        return 0
    if mem is not None:
        try:
            import g3_disable
            return g3_disable.freed_by([eid], mem)
        except Exception:                                    # noqa: BLE001 - fall back to the table
            pass
    return int(s.get("free", 0))


def budget(win):
    """The G3's next image: the flash its new sections can take and what takes it (the Firmware page's IRs or NAM,
    the Biblioteca's pedals, the Configurações options), with the effects the Efeitos page removes.
    {room: [(label, bytes)], used: [(label, bytes, detail)], total, in_use, removed: [ID], taken: {ID: why}}."""
    cfg = win.cfg
    fwp = getattr(win, "firmware_page", None)
    out = dict(room=[(t("seção nova", "new section"), SECTION)], used=[], removed=[], taken={})
    rhythm = bool(cfg.get("g3_no_rhythm"))
    if rhythm:
        out["room"].append((t("ritmo sem bateria", "rhythm without drums"), RHYTHM_FREE))
    if fwp is None:
        out["total"] = sum(b for _, b in out["room"])
        out["in_use"] = 0
        return out
    mode = getattr(fwp, "mode", "cabir")
    try:
        lib = fwp._library()
    except Exception:                                        # noqa: BLE001
        lib = []
    if mode == "nam":
        import core
        n = len(getattr(fwp.nam, "irs", []) or [])
        sp = core.nam_space(n)
        out["used"].append(("NAM", sp["total"] + 12, t(f"captura + {n} IR(s)", f"capture + {n} IR(s)")))
        for i, why in ((9, "NAM"), (2, t("pesos do NAM", "NAM weights")), (0, t("pesos do NAM", "NAM weights"))):
            out["taken"][i] = why
    elif fwp.project.irs:
        try:
            sp = fwp._space()
            out["used"].append(("CabIR", sp["total"] + 12,
                                t(f"{len(fwp.project.irs)} IR(s): " + ", ".join(kb(b) for b in sp["per_ir"]),
                                  f"{len(fwp.project.irs)} IR(s): " + ", ".join(kb(b) for b in sp["per_ir"]))))
        except Exception:                                    # noqa: BLE001
            pass
        out["taken"][9] = "CabIR"
    if lib:
        from .library import pedal_bytes
        b = sum((pedal_bytes(m) or 0) + ART + 12 for m, _p, _h in lib)
        out["used"].append((t("Biblioteca", "Library"), b, ", ".join(str(m.get("name", "?")) for m, _p, _h in lib)))
        out["hosting"] = {int(h): str(m.get("name", "?")) for m, _p, h in lib}
    try:
        if cfg.get("g3_tuner"):
            import g3_tuner
            out["used"].append((t("afinador", "tuner"), g3_tuner.SECTION_COST, ""))
        if cfg.get("g3_boost"):
            import g3_clock372
            out["used"].append(("372 MHz", g3_clock372.SECTION_COST, ""))
    except Exception:                                        # noqa: BLE001
        pass
    try:
        out["removed"] = fwp.removed_effects(mode)
        freed = fwp.freed_by_disabled(mode) if fwp.fw is not None else \
            sum(freeable(i) for i in out["removed"])
    except Exception:                                        # noqa: BLE001
        freed = 0
    if freed:
        out["room"].append((t(f"{len(out['removed'])} efeito(s) removido(s)", f"{len(out['removed'])} effect(s) removed"),
                            freed))
    out["total"] = sum(b for _, b in out["room"])
    out["in_use"] = sum(b for _, b, _d in out["used"])
    out["mode"] = mode
    return out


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

    def __init__(self, e, info, facts, tag_text, tag_style, faded, origin="stock"):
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
        line = self._center(label(" · ".join(facts), "mono"))
        line.setTextFormat(Qt.RichText)
        v.addWidget(line)
        bg, fg = ORIGINS[origin]
        badge = QLabel(origin_text(origin), self)
        badge.setStyleSheet(f"background:{bg}; color:{fg}; border-radius:6px; padding:1px 6px; font-size:9px; "
                            "font-weight:bold;")
        badge.adjustSize()
        badge.move(8, 8)
        badge.raise_()
        badge.setToolTip({"stock": t("Efeito que vem na pedaleira (Zoom).", "Effect that ships with the pedal (Zoom)."),
                          "mine": t("Efeito criado, importado de um arquivo .pfpedal.", "Created effect, imported from a .pfpedal file."),
                          "pf": t("Efeito do PedalForge (CabIR / NAM).", "PedalForge effect (CabIR / NAM).")}[origin])
        tag = label(tag_text, tag_style)
        tag.setAlignment(Qt.AlignHCenter)
        v.addWidget(tag)
        tip = effect_info.effect_tip(e)
        self.setToolTip(tip)
        if faded:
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
        self.drop = QPushButton(t("Remover da biblioteca", "Remove from the library"))
        self.drop.clicked.connect(self._drop)
        btns.addWidget(self.drop)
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
        facts.append(dsp_html(e.cost, t("custo de DSP ", "DSP cost ")))
        s = sizes().get(e.id) if page.pedal == "g3" else None
        if s and not e.custom:
            facts.append(t(f"ocupa {kb(s['total'])} só dele (código {kb(s['code'])}, tela {kb(s['art'])})",
                           f"takes {kb(s['total'])} of its own (code {kb(s['code'])}, screen {kb(s['art'])})"))
            free = freeable(e.id, page.mem())
            peers = shared_with(e.id)
            if peers:
                names = ", ".join(page.win.editor_page.fx[j].name if j in page.win.editor_page.fx else str(j)
                                  for j in peers)
                facts.append(t(f"não pode ser removido: compartilha código com {names}",
                               f"cannot be removed: it shares code with {names}"))
            elif e.id not in NOT_DISABLED:
                facts.append(t(f"removê-lo libera {size_html(free)} para IRs, NAM e pedais",
                               f"removing it frees {kb(free)} for IRs, NAM and pedals") if free else
                             t("removê-lo não libera espaço (código compartilhado)",
                               "removing it frees no room (shared code)"))
        pk = page.package(e.id)
        got = page.ir_nam(e) if e.name in ("CabIR", "NAM") else None
        if got:
            facts.append(t("ocupa ", "takes ") + " · ".join(got[0]) + " · " + got[1])
        if pk:
            from .library import pedal_bytes
            facts.append(t(f"efeito criado (Biblioteca), usa cerca de {size_html((pedal_bytes(pk[0]) or 0) + ART + 12)}",
                           f"created effect (Library), takes about {size_html((pedal_bytes(pk[0]) or 0) + ART + 12)}"))
            if pk[0].get("credits"):
                facts.append(str(pk[0]["credits"]))
        elif e.custom:
            facts.append(t("efeito do PedalForge", "PedalForge effect"))
        if e.id < 0 and not pk:
            facts.append(t("não está gravado na pedaleira agora (grave pela página Firmware)",
                           "not on the pedal now (flash it from the Firmware page)"))
        if info.edited:
            facts.append(t("editado por você", "edited by you"))
        self.facts.setText(" · ".join(facts))
        off = e.id in disabled(page.win.cfg)
        locked = page.pedal == "g3" and not e.custom and e.id >= 0 and bool(shared_with(e.id))
        can = (page.pedal == "g3" and not e.custom and e.id not in NOT_DISABLED and e.id >= 0
               and (off or freeable(e.id) > 0)) and not locked
        self.toggle.setVisible(can or bool(pk))
        self.drop.setVisible(bool(pk))
        if pk:
            from .library import placed
            on = pk[0]["id"] in placed(page.win.cfg)
            self.toggle.setText(t("Desabilitar", "Disable") if on else t("Habilitar…", "Enable…"))
            self.toggle.setObjectName("danger" if on else "primary")
            self.toggle.setEnabled(True)
            self.toggle.setToolTip(t("Habilitar escolhe no lugar de qual efeito da Zoom ele entra na próxima imagem; "
                                     "aí ele passa a contar na memória.", "Enabling picks which Zoom effect it replaces in "
                                     "the next image; then it counts in the memory."))
            self.toggle.style().unpolish(self.toggle)
            self.toggle.style().polish(self.toggle)
        elif can:
            taken = budget(page.win)["taken"].get(e.id)
            self.toggle.setText(t("Manter na pedaleira", "Keep on the pedal") if off else
                                t("Remover da pedaleira", "Remove from the pedal"))
            self.toggle.setObjectName("primary" if off else "danger")
            self.toggle.setEnabled((off or not taken) and (off or not locked))
            self.toggle.setToolTip(t("Bloqueado: o código é compartilhado com outros efeitos.",
                                     "Locked: its code is shared with other effects.") if locked and not off else
                                   t(f"Em uso na próxima imagem: {taken}", f"In use in the next image: {taken}")
                                   if taken else t("Vale para a próxima imagem gerada na página Firmware. Os patches que "
                                                   "usam o efeito passam a tocar o sinal limpo (\"Vazio\").",
                                                   "Applies to the next image built on the Firmware page. Patches that "
                                                   "use the effect play the clean signal (\"Empty\")."))
            self.toggle.style().unpolish(self.toggle)
            self.toggle.style().polish(self.toggle)
            if off and taken:
                facts.append(t(f"marcado para remover, mas mantido: {taken} usa este efeito",
                               f"marked for removal, but kept: {taken} uses this effect"))
                self.facts.setText(" · ".join(facts))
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

    def _drop(self):
        m, path = self.page.package(self.e.id)
        if QMessageBox.question(self, t("Remover da biblioteca", "Remove from the library"),
                                t(f"Remover \"{m['name']}\" da biblioteca? O arquivo sai deste computador.",
                                  f"Remove \"{m['name']}\" from the library? The file leaves this computer.")) \
                != QMessageBox.Yes:
            return
        from .library import set_placed
        Path(path).unlink(missing_ok=True)
        set_placed(self.page.win.cfg, m["id"], None)
        settings.save(self.page.win.cfg)
        self.page.library_changed()
        self.accept()

    def _toggle_package(self, m):
        from .library import PlaceDialog, placed, set_placed
        cfg = self.page.win.cfg
        if m["id"] in placed(cfg):
            set_placed(cfg, m["id"], None)
            self.page._why = t(f"{self.e.name} desabilitado", f"{self.e.name} disabled")
            msg = t("Desabilitado: fica fora da próxima imagem.", "Disabled: it stays out of the next image.")
        else:
            d = PlaceDialog(self.page, m)
            if d.exec() != QDialog.Accepted:
                return
            host, rhythm = d.choice()
            if host is None:
                return
            set_placed(cfg, m["id"], host)
            if rhythm:
                cfg["g3_no_rhythm"] = True
            self.page._why = t(f"{self.e.name} habilitado", f"{self.e.name} enabled")
            msg = t("Habilitado: entra na próxima imagem (gere e grave pela página Firmware).",
                    "Enabled: it goes in the next image (build and flash it on the Firmware page).")
        settings.save(cfg)
        self.page.library_changed()
        self._fill()
        self.saved.setText(msg)

    def _toggle(self):
        pk = self.page.package(self.e.id)
        if pk:
            self._toggle_package(pk[0])
            return
        cfg = self.page.win.cfg
        off = self.e.id not in disabled(cfg)
        set_disabled(cfg, self.e.id, off)
        settings.save(cfg)
        self.page._why = (t(f"{self.e.name} removido", f"{self.e.name} removed") if off else
                          t(f"{self.e.name} mantido", f"{self.e.name} kept"))
        self.page.refresh()
        self._fill()
        fwp = getattr(self.page.win, "firmware_page", None)
        if fwp is not None:
            fwp._update_all()
        self.saved.setText(t("Sai da próxima imagem (gere e grave pela página Firmware).",
                             "Leaves the next image (build and flash it on the Firmware page).") if off else
                           t("Fica na próxima imagem.", "Stays in the next image."))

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
                               "o que cada parâmetro faz. Na G3, remover um efeito tira da próxima imagem o código e a tela "
                               "que só ele usa, e esse espaço vai para IRs, NAM e pedais da biblioteca (EXPERIMENTAL).",
                               "Every effect, by type. Click one to see its drawing, its screen on the pedal and what each "
                               "knob does. On the G3, removing an effect takes the code and screen only it uses out of the "
                               "next image, and that room goes to IRs, NAM and library pedals (EXPERIMENTAL)."),
                             "muted", wrap=True))
        head.addStretch(1)
        top.addLayout(head, 1)
        top.addSpacing(16)
        top.addWidget(self._memory_panel(), 0, Qt.AlignTop)
        outer.addLayout(top)

        self.search = QLineEdit()
        self.search.setObjectName("search")
        self.search.setClearButtonEnabled(True)
        self.search.setPlaceholderText(t("Buscar efeito (nome, tipo ou descrição)", "Search effect (name, type or description)"))
        self.search.textChanged.connect(lambda _t: self.refresh())
        bar = QHBoxLayout()
        bar.addWidget(self.search, 1)
        imp = QPushButton(t("Importar efeitos…", "Import effects…"))
        imp.setObjectName("primary")
        imp.setToolTip(t("Traz um ou mais arquivos .pfpedal (código, tela e descrições). Eles entram desabilitados.",
                         "Brings one or more .pfpedal files (code, screen and descriptions). They come in disabled."))
        imp.clicked.connect(self.import_dialog)
        bar.addWidget(imp)
        for text, closed in ((t("Expandir tudo", "Expand all"), False), (t("Recolher tudo", "Collapse all"), True)):
            b = QPushButton(text)
            b.clicked.connect(lambda _c=False, closed=closed: self.fold_all(closed))
            bar.addWidget(b)
        outer.addLayout(bar)
        outer.addLayout(self._filter_bar())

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

    # ------------------------------------------------------------ header and filters
    def _memory_panel(self):
        """The next image's flash as a card: what is free (big), a bar coloured by how full it is, tiles with
        where the room comes from and what takes it, the last change and the size/DSP colour legend."""
        panel = QFrame()
        panel.setObjectName("memPanel")
        panel.setStyleSheet("QFrame#memPanel { background: #181a20; border: 1px solid #2a2d36; border-radius: 12px; }"
                            "QFrame#memTile { background: #20232b; border: 1px solid #2c3039; border-radius: 8px; }"
                            "QLabel { background: transparent; border: none; }")
        panel.setMinimumWidth(470)
        panel.setMaximumWidth(560)
        v = QVBoxLayout(panel)
        v.setContentsMargins(16, 12, 16, 12)
        v.setSpacing(8)
        row = QHBoxLayout()
        cap = label(t("MEMÓRIA DA PRÓXIMA IMAGEM", "NEXT IMAGE MEMORY"), "muted")
        cap.setStyleSheet("font-size: 8pt; letter-spacing: 1px; font-weight: bold;")
        row.addWidget(cap)
        row.addStretch(1)
        self.mem_pct = label("", "muted")
        row.addWidget(self.mem_pct)
        v.addLayout(row)
        self.mem_title = label("", "h2")
        self.mem_title.setTextFormat(Qt.RichText)
        v.addWidget(self.mem_title)
        self.mem_bar = QProgressBar()
        self.mem_bar.setTextVisible(False)
        self.mem_bar.setFixedHeight(12)
        v.addWidget(self.mem_bar)
        self.tiles_box = QWidget()
        tiles = QHBoxLayout(self.tiles_box)
        tiles.setContentsMargins(0, 2, 0, 2)
        tiles.setSpacing(6)
        self.tiles = {}
        for key, title in (("section", t("Seção nova", "New section")), ("rhythm", t("Ritmo", "Rhythm")),
                           ("removed", t("Removidos", "Removed")), ("used", t("Em uso", "In use"))):
            tile = QFrame()
            tile.setObjectName("memTile")
            tv = QVBoxLayout(tile)
            tv.setContentsMargins(8, 5, 8, 5)
            tv.setSpacing(0)
            name = label(title, "muted")
            name.setStyleSheet("font-size: 8pt;")
            value = label("")
            value.setStyleSheet("font-weight: bold; font-size: 10pt;")
            tv.addWidget(name)
            tv.addWidget(value)
            tiles.addWidget(tile, 1)
            self.tiles[key] = value
        v.addWidget(self.tiles_box)
        self.mem_text = label("", "muted", wrap=True)
        self.mem_text.setTextFormat(Qt.RichText)
        v.addWidget(self.mem_text)
        legend = QLabel(t("Tamanho e DSP: ", "Size and DSP: ") +
                        f"<span style='color:{scale_colour(0)}'>● {t('pouco', 'little')}</span>  "
                        f"<span style='color:{scale_colour(0.5)}'>● {t('médio', 'medium')}</span>  "
                        f"<span style='color:{scale_colour(1)}'>● {t('muito', 'a lot')}</span>")
        legend.setObjectName("muted")
        legend.setStyleSheet("font-size: 8pt;")
        legend.setToolTip(t(f"Vermelho a partir de {kb(SIZE_HIGH)} (a seção nova tem {kb(SECTION)}) e DSP {num(DSP_HIGH)} "
                            "(um patch da G3 aceita até 210).", f"Red from {kb(SIZE_HIGH)} (the new section has "
                            f"{kb(SECTION)}) and DSP {num(DSP_HIGH)} (a G3 patch takes up to 210)."))
        v.addWidget(legend)
        return panel

    @staticmethod
    def origin_filters():
        return (("all", t("Todos", "All")), ("stock", t("Fábrica", "Stock")), ("mine", t("Criados", "Created")),
                ("pf", "PedalForge"))

    @staticmethod
    def state_filters():
        return (("all", t("Todos", "All")), ("active", t("Ativos", "Active")), ("removed", t("Removidos", "Removed")),
                ("removable", t("Removíveis", "Removable")), ("blocked", t("Bloqueados", "Locked")))

    @staticmethod
    def sorts():
        return (("name", t("Nome", "Name")), ("size", t("Tamanho", "Size")), ("dsp", "DSP"))

    def _filter_bar(self):
        """Chips for origin and state, and the order of the cards; they combine with the search."""
        from PySide6.QtWidgets import QButtonGroup
        row = QHBoxLayout()
        row.setSpacing(6)
        self.filters = {"origin": "all", "state": "all", "sort": "name"}
        self._filter_groups = {}
        for key, title, opts in (("origin", t("Origem", "Origin"), self.origin_filters()),
                                 ("state", t("Estado", "State"), self.state_filters())):
            cap = label(title + ":", "muted")
            row.addWidget(cap)
            group = QButtonGroup(self)
            group.setExclusive(True)
            for i, (val, text) in enumerate(opts):
                b = QPushButton(text)
                b.setObjectName("chip")
                b.setCheckable(True)
                b.setChecked(val == "all")
                b.setProperty("filter", val)
                group.addButton(b, i)
                row.addWidget(b)
            group.idClicked.connect(lambda i, key=key, opts=opts: self.set_filter(key, opts[i][0]))
            self._filter_groups[key] = group
            row.addSpacing(14)
        row.addStretch(1)
        row.addWidget(label(t("Ordenar:", "Sort:"), "muted"))
        self.sort_box = QComboBox()
        for val, text in self.sorts():
            self.sort_box.addItem(text, val)
        self.sort_box.currentIndexChanged.connect(lambda _i: self.set_filter("sort", self.sort_box.currentData()))
        row.addWidget(self.sort_box)
        return row

    def set_filter(self, key, value):
        """Sets a filter ("origin", "state" or "sort") and redraws the cards."""
        self.filters[key] = value
        if key in self._filter_groups:
            for b in self._filter_groups[key].buttons():
                b.setChecked(b.property("filter") == value)
        elif key == "sort":
            i = self.sort_box.findData(value)
            if i >= 0 and i != self.sort_box.currentIndex():
                self.sort_box.setCurrentIndex(i)
        self.refresh()

    def origin_of(self, e):
        return "mine" if self.package(e.id) else "pf" if e.name in ("CabIR", "NAM") or e.custom else "stock"

    def state_of(self, e, off, placements):
        """The state filters the card belongs to: {"active" or "removed", maybe "removable" / "blocked"}."""
        pk = self.package(e.id)
        removed = (pk is not None and placements.get(pk[0]["id"]) is None) or (pk is None and e.id in off)
        out = {"removed" if removed else "active"}
        if self.pedal == "g3" and pk is None and not e.custom and e.id >= 0 and e.id not in NOT_DISABLED:
            if shared_with(e.id):
                out.add("blocked")
            elif freeable(e.id) > 0:
                out.add("removable")
        return out

    def size_of(self, e, b):
        """The size the card shows (for sorting): a library pedal's bytes, CabIR/NAM's use, a stock effect's own."""
        pk = self.package(e.id)
        if pk:
            from .library import pedal_bytes
            return (pedal_bytes(pk[0]) or 0) + ART + 12
        if e.name in ("CabIR", "NAM"):
            return sum(v for n, v, _d in b.get("used", []) if n == e.name)
        return freeable(e.id) if self.pedal == "g3" and not e.custom and e.id >= 0 else 0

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
        base = self.win.editor_page.fx
        self.packages = {}
        if self.pedal == "g3":
            pk = {}                                     # the library's pedals: one card each (LIB_BASE - k)
            for k, (m, path) in enumerate(lib_listing(self.win)):
                eid = LIB_BASE - k
                name = effect_info.short_name(m)
                pk[name] = eid
                self.packages[eid] = (m, path)
                out[eid] = effects.Effect(eid, name, base[2].cost if 2 in base else 0.0,
                                          [(kn["name"], kn["max"], kn["default"]) for kn in m["knobs"]],
                                          effect_info.package_type(m), custom=True)
            for i, (kind, irs) in settings.hosts(self.win.cfg, "g3").items():
                if i in base and (kind == "off" or (kind == "pedal" and irs and irs[0] in pk)):
                    out[i] = base[i]                    # removed, or a library pedal's host: the stock effect
        names = {e.name for e in out.values()}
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

    def package(self, eid):
        """(manifest, path) of a library pedal's card, else None."""
        return getattr(self, "packages", {}).get(eid)

    def card_state(self, e, off, b):
        """(facts, tag, tag style, faded) of a card."""
        facts = []
        if e.name in ("CabIR", "NAM"):
            got = self.ir_nam(e)
            if got:
                return got[0], got[1], "muted", False
        pk = self.package(e.id)
        if pk:
            from .library import placed, pedal_bytes
            m = pk[0]
            facts.append(size_html((pedal_bytes(m) or 0) + ART + 12))
            facts.append(dsp_html(e.cost))
            host = placed(self.win.cfg).get(m["id"])
            if host is None:
                return facts, t("DESABILITADO", "DISABLED"), "error", True
            hname = self.win.editor_page.fx.get(host)
            return facts, t(f"no lugar do {hname.name if hname else host}", f"in place of {hname.name if hname else host}"), \
                "muted", False
        sz = sizes().get(e.id) if self.pedal == "g3" and not e.custom and e.id not in NOT_DISABLED else None
        if sz and sz.get("free") and not shared_with(e.id):
            facts.append(size_html(sz["free"]))
        if e.cost:
            facts.append(dsp_html(e.cost))
        taken = b.get("taken", {}).get(e.id)
        hosting = b.get("hosting", {}).get(e.id)
        if off and taken:
            return facts, t(f"EM USO: {taken}", f"IN USE: {taken}"), "muted", False
        if self.pedal == "g3" and not e.custom and e.id >= 0 and shared_with(e.id):
            return facts, t("compartilhado", "shared"), "muted", False
        if hosting:
            return facts, (t(f"REMOVIDO · {hosting}", f"REMOVED · {hosting}") if off else
                           t(f"dá lugar a {hosting}", f"makes room for {hosting}")), "error" if off else "muted", off
        if off:
            return facts, t("REMOVIDO", "REMOVED"), "error", True
        if e.id < 0:
            return facts, t("não gravado", "not flashed"), "muted", False
        return facts, t("editado", "edited") if effect_info.get(e).edited else "", "muted", False

    def _refresh_memory(self):
        if self.pedal != "g3":
            self.mem_title.setText(t("Memória", "Memory"))
            self.mem_bar.hide()
            self.tiles_box.hide()
            self.mem_pct.setText("")
            self.mem_text.setText(t("O tamanho de cada efeito e o remover valem só para a G3 por enquanto.",
                                    "Effect sizes and removal are for the G3 only, for now."))
            return
        b = budget(self.win)
        total, used = b["total"], b["in_use"]
        self.mem_bar.show()
        self.tiles_box.show()
        self.mem_bar.setRange(0, max(1, total))
        self.mem_bar.setValue(min(used, total))
        fill = used / total if total else 1.0
        self.mem_bar.setStyleSheet("QProgressBar { background: #262932; border: none; border-radius: 6px; }"
                                   f"QProgressBar::chunk {{ background: {scale_colour(fill)}; border-radius: 6px; }}")
        self.mem_pct.setText(t(f"{num(100 * fill, 1)}% ocupado", f"{num(100 * fill, 1)}% in use"))
        room = dict(b["room"])
        removed = sum(v for n, v in b["room"] if n not in (t("seção nova", "new section"),
                                                            t("ritmo sem bateria", "rhythm without drums")))
        self.tiles["section"].setText(kb(room.get(t("seção nova", "new section"), 0)))
        rh = room.get(t("ritmo sem bateria", "rhythm without drums"))
        self.tiles["rhythm"].setText(f"+{kb(rh)}" if rh else t("mantido", "kept"))
        self.tiles["removed"].setText(f"+{kb(removed)}" if removed else "—")
        self.tiles["removed"].setToolTip(t(f"{len(b.get('removed', []))} efeito(s) removido(s)",
                                           f"{len(b.get('removed', []))} effect(s) removed"))
        self.tiles["used"].setText(f"<span style='color:{scale_colour(fill)}'>{kb(used)}</span>")
        self.tiles["used"].setTextFormat(Qt.RichText)
        free = total - used
        last = getattr(self, "_last_free", None)
        if last is not None and last != free:            # what the last change did, shown until the next one
            delta = free - last
            self._change = (f"<span style='color:{'#5fbf6f' if delta > 0 else '#e0705f'}'>"
                            f"{'+' if delta > 0 else '−'}{kb(abs(delta))} {t('livres', 'free')}</span>"
                            + (f" · {self._why}" if getattr(self, "_why", "") else ""))
        self._last_free, self._why = free, ""
        colour = "#5fbf6f" if free >= 0 else "#e0705f"
        self.mem_title.setText(
            f"<span style='font-size:22pt; font-weight:800; color:{colour}'>{kb(abs(free))}</span>"
            f"<span style='color:#8d909a; font-size:11pt'>  {t('livres', 'free') if free >= 0 else t('faltando', 'short')}"
            f" {t('de', 'of')} {kb(total)}</span>")
        rows = []
        if getattr(self, "_change", ""):
            rows.append(t("Última mudança: ", "Last change: ") + self._change)
        if b["used"]:
            rows += [f"<b>{n}</b> {kb(v)}" + (f" <span style='color:#8d909a'>({d})</span>" if d else "")
                     for n, v, d in b["used"]]
        else:
            rows.append(t("Nada na próxima imagem ainda: IRs/NAM na página Firmware, pedais na Biblioteca.",
                          "Nothing in the next image yet: IRs/NAM on the Firmware page, pedals in the Library."))
        if b.get("mode") == "nam":
            import core
            sp = core.nam_space(len(getattr(self.win.firmware_page.nam, "irs", []) or []))
            rows.append(t(f"O NAM tem seção própria de até {kb(sp['limit'])}: os efeitos removidos dão espaço para "
                          "afinador, 372 MHz e o resto.", f"NAM has its own section of up to {kb(sp['limit'])}: removed "
                          "effects make room for the tuner, 372 MHz and the rest."))
        elif self.win.firmware_page.project.irs:
            try:
                lim = self.win.firmware_page._space()["limit"]
                rows.append(t(f"O CabIR cabe até {kb(lim)} (a janela dele na RAM vai até {kb(CABIR_RAM)}).",
                              f"CabIR fits up to {kb(lim)} (its RAM window goes up to {kb(CABIR_RAM)})."))
            except Exception:                                # noqa: BLE001
                pass
        marked = disabled(self.win.cfg) - NOT_DISABLED
        kept = sorted(i for i in marked if i in b["taken"] or shared_with(i))

        if kept:
            rows.append(t(f"{len(kept)} marcado(s) mas mantido(s): a próxima imagem usa ou o código é compartilhado.",
                          f"{len(kept)} marked but kept: the next image uses them or their code is shared."))
        self.mem_text.setText("<br>".join(rows))
    # ------------------------------------------------------------ cards
    def _drop_locked(self):
        """Marks left on effects that cannot be removed (shared code) are dropped."""
        ids = disabled(self.win.cfg)
        keep = {i for i in ids if not shared_with(i) and i not in NOT_DISABLED}
        if keep != ids:
            self.win.cfg["g3_disabled"] = sorted(keep)
            settings.save(self.win.cfg)

    def ir_nam(self, e):
        """(facts, tag) of the CabIR and NAM cards: their size from what the Firmware page has loaded."""
        fwp = getattr(self.win, "firmware_page", None)
        if fwp is None or self.pedal != "g3":
            return None
        mode = getattr(fwp, "mode", "cabir")
        if e.name == "CabIR":
            n = len(fwp.project.irs)
            if not n:
                return [t("sem IRs", "no IRs")], t("IRs: página Firmware", "IRs: Firmware page")
            try:
                sp = fwp._space()
                size = size_html(sp["total"] + 12)
            except Exception:                                # noqa: BLE001
                size = "?"
            return [size, t(f"{n} IR(s)", f"{n} IR(s)")], (t("na próxima imagem", "in the next image")
                                                            if mode != "nam" else t("modo NAM ativo", "NAM mode on"))
        if e.name == "NAM":
            import core
            n = len(getattr(fwp.nam, "irs", []) or [])
            sp = core.nam_space(n)
            has = bool(getattr(fwp.nam, "capture", None))
            return [size_html(sp["total"] + 12), t(f"{n} IR(s)", f"{n} IR(s)")], (
                t("na próxima imagem", "in the next image") if mode == "nam" and has else
                t("captura: página Firmware", "capture: Firmware page") if mode == "nam" else
                t("modo CabIR ativo", "CabIR mode on"))
        return None

    def refresh(self):
        if self.pedal == "g3":
            self._drop_locked()
        cat = self.catalogue()
        off = disabled(self.win.cfg) if self.pedal == "g3" else set()
        sz = sizes() if self.pedal == "g3" else {}
        query = self.search.text().strip().lower()
        b = budget(self.win) if self.pedal == "g3" else {}
        from .library import placed
        places = placed(self.win.cfg)
        fl = getattr(self, "filters", {"origin": "all", "state": "all", "sort": "name"})
        groups = {typ: [] for typ in effect_info.TYPES}
        for e in cat.values():
            info = effect_info.get(e)
            hay = f"{e.name} {info.name} {info.desc} {self.type_label(info.type)}".lower()
            if query and query not in hay:
                continue
            if fl["origin"] != "all" and self.origin_of(e) != fl["origin"]:
                continue
            if fl["state"] != "all" and fl["state"] not in self.state_of(e, off, places):
                continue
            groups.setdefault(info.type, []).append((e, info))
        order = {"name": lambda x: x[0].name.lower(),
                 "size": lambda x: (-self.size_of(x[0], b), x[0].name.lower()),
                 "dsp": lambda x: (-(x[0].cost or 0), x[0].name.lower())}[fl["sort"]]
        for typ in groups:
            groups[typ].sort(key=order)
        filtering = bool(query) or fl["origin"] != "all" or fl["state"] != "all"
        key = (self.pedal, query, tuple(sorted(fl.items())), tuple(sorted(off)), tuple(sorted(b.get("taken", {}).items())),
               tuple(sorted(b.get("hosting", {}).items())), tuple(sorted(placed(self.win.cfg).items())),
               tuple((n, v) for n, v, _d in b.get("used", [])), b.get("mode"),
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
            total = sum(self.size_of(e, b) for e, _ in items)   # what the cards show: own code, pedal, IRs/NAM

            colour = effects.CATS[typ][1]
            folded = typ in self.collapsed() and not filtering    # a search or filter shows every group that matches
            head = GroupHeader(f"<span style='color:{QColor(colour).lighter(150).name()}'>{self.type_label(typ)}</span>"
                               f"<span style='color:#8d909a; font-weight:normal'>  ·  {len(items)} "
                               f"{t('efeito(s)', 'effect(s)')}{'  ·  ' + kb(total) if sz else ''}</span>", folded)
            head.toggled.connect(lambda open_, typ=typ: self._fold(typ, not open_))
            self.col.addWidget(head)
            cards = []
            for e, info in items:
                card = EffectCard(e, info, *self.card_state(e, e.id in off, b), origin=self.origin_of(e))
                card.clicked.connect(self.open)
                cards.append(card)
                shown += 1
            box = CardGrid(cards)
            box._lay(max(1, (self.body.width() + 12) // (CARD_W + 12)))
            self.col.addWidget(box)               # in the page first: shown without a parent it would flash as a window
            box.setVisible(not folded)
            head.toggled.connect(box.setVisible)
        if not shown:
            self.col.addWidget(label(t("Nenhum efeito com essa busca e esses filtros.",
                                       "No effect matches the search and filters."), "muted"))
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

    def import_dialog(self):
        from PySide6.QtWidgets import QFileDialog
        paths, _ = QFileDialog.getOpenFileNames(self, t("Importar efeitos", "Import effects"), str(Path.home()),
                                                t("Efeito do PedalForge (*.pfpedal)", "PedalForge effect (*.pfpedal)"))
        if paths:
            self.import_files(paths)

    def import_files(self, paths):
        """Copies the .pfpedal files into the library (disabled: not placed in the next image). Returns
        (imported names, [(file, error)])."""
        from .library import pedal_pkg
        ok, bad = [], []
        for p in paths:
            try:
                m, _files = pedal_pkg.read(p)
                gap = pedal_pkg.missing_info(m)
                if gap:
                    raise pedal_pkg.PedalError(t("faltam as descrições em pedal.json \"info\": ",
                                                 "descriptions missing in pedal.json \"info\": ") + ", ".join(gap))
                m, _dest, _replaced = pedal_pkg.install(p, settings.DIR)
                ok.append(m["name"])
            except (pedal_pkg.PedalError, OSError) as err:
                bad.append((Path(p).name, str(err)))
        self.library_changed()
        if bad:
            QMessageBox.warning(self, t("Importar efeitos", "Import effects"),
                                t("Não deu para importar:\n", "Could not import:\n") +
                                "\n".join(f"• {n}: {e}" for n, e in bad))
        if ok:
            self.win.statusBar().showMessage(t(f"{len(ok)} efeito(s) importado(s), desabilitado(s): {', '.join(ok)}",
                                               f"{len(ok)} effect(s) imported, disabled: {', '.join(ok)}"), 10000)
        return ok, bad

    def library_changed(self):
        """The library's files or placements changed: texts, cards, Firmware page."""
        effect_info.reload()
        fwp = getattr(self.win, "firmware_page", None)
        if fwp is not None:
            fwp._update_all()
        self.changed()

    def changed(self):
        """The editor's catalogue takes the new types (colour, chips) and tips; the cards are redrawn."""
        ed = self.win.editor_page
        ed._cat_key = None
        self._shown_key = None
        self.refresh()
        if ed.patch is not None:
            ed._refresh_all()
