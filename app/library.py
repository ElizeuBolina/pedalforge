"""Biblioteca: the user's pedals as files (.pfpedal, loader/pedal_pkg.py). Import one, see its screen, knobs,
size and credits, hear its demo, remove it, and choose which Zoom effect it replaces in the next G3 image
(settings "library_g3": [{"id", "host"}]; the Firmware page builds it with g3/library/build_pedal.py).
Nothing here writes to the pedal."""
import os
import sys
import tempfile
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFileDialog, QFrame, QHBoxLayout,
                               QLabel, QMessageBox, QPushButton, QScrollArea, QVBoxLayout, QWidget)

from .i18n import num, t
from . import device, settings  # noqa: F401  (device puts loader/ on sys.path)

import pedal_pkg  # noqa: E402

SECTION = 10952          # G3's new section without the rhythm option (core.py)
RHYTHM_FREE = 87404      # what "rhythm without drums" frees (g3_rhythm.FREED)
ART = 512                # the pedal's screen in the image, about
SUGGESTED = (11, 3, 8, 14, 12, 13)   # MonoSynth, Slicer, BitCrush, WarpPhaser, SeqFilter, RndmFilter


def label(text="", name=None, wrap=False):
    w = QLabel(text)
    if name:
        w.setObjectName(name)
    w.setWordWrap(wrap)
    return w


def kb(n):
    return f"{num(n / 1024, 1)} KB"


def pedal_bytes(m):
    s = m.get("sizes") or {}
    return sum(int(s.get(k) or 0) for k in ("code", "const", "data")) or None


def placed(cfg):
    """{pedal id: host effect ID} set for the next G3 image."""
    out = {}
    for it in cfg.get("library_g3") or []:
        if isinstance(it, dict) and it.get("id"):
            out[it["id"]] = int(it.get("host", -1))
    return out


def set_placed(cfg, pid, host):
    items = [it for it in (cfg.get("library_g3") or []) if isinstance(it, dict) and it.get("id") != pid]
    if host is not None:
        items.append({"id": pid, "host": int(host)})
    cfg["library_g3"] = items


class PlaceDialog(QDialog):
    """Which Zoom effect the pedal replaces in the next G3 image."""

    def __init__(self, page, m):
        super().__init__(page)
        self.page, self.m = page, m
        win = page.win
        self.setWindowTitle(t(f"Colocar {m['name']} na pedaleira", f"Put {m['name']} on the pedal"))
        self.setMinimumWidth(560)
        v = QVBoxLayout(self)
        v.setSpacing(10)
        v.addWidget(label(t("O pedal entra na próxima imagem da G3 no lugar de um efeito da Zoom. Esse efeito some da "
                            "lista da pedaleira, e o pedal aparece com o nome dele. Patches que usavam o efeito passam a "
                            "tocar o pedal. Nada é gravado agora: grave pela página Firmware.",
                            "The pedal goes in the next G3 image in place of a Zoom effect. That effect leaves the pedal's "
                            "list and the pedal shows up with its own name. Patches that used the effect play the pedal "
                            "instead. Nothing is flashed now: flash from the Firmware page."), "muted", wrap=True))
        v.addWidget(label(t("No lugar de:", "In place of:")))
        self.combo = QComboBox()
        v.addWidget(self.combo)
        self.note = label("", "muted", wrap=True)
        v.addWidget(self.note)
        self.rhythm = QCheckBox(t("Ligar \"ritmo sem bateria\" (libera 85 KB; o metrônomo continua com o clique)",
                                  "Turn on \"rhythm without drums\" (frees 85 KB; the metronome keeps its click)"))
        v.addWidget(self.rhythm)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.button(QDialogButtonBox.Ok).setText(t("Colocar", "Put it"))
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        v.addWidget(bb)
        self.ok = bb.button(QDialogButtonBox.Ok)

        fw = getattr(getattr(win, "firmware_page", None), "fw", None)
        if fw is None or fw.pedal.id != "g3":
            self.note.setText(t("Indique o updater oficial da G3 2.10 em Configurações primeiro.",
                                "Point to the official G3 2.10 updater in Settings first."))
            self.combo.setEnabled(False)
            self.rhythm.hide()
            self.ok.setEnabled(False)
            return
        import build_pedal as bp
        from .firmware import effect_names
        names = effect_names("g3")
        h = bp.hosts(fw.mem)
        fwp = win.firmware_page
        taken = {9: "CabIR"} if fwp.project.irs else {}
        for pid, host in placed(win.cfg).items():
            if pid != m["id"]:
                taken[host] = pid
        current = placed(win.cfg).get(m["id"])
        from .effects_page import budget, disabled, freeable
        removed = {i for i in disabled(win.cfg) if freeable(i) > 0}   # Efeitos: marked to leave, first (code goes too)
        allowed = []
        for eid in sorted(h, key=lambda i: (i not in removed, i not in SUGGESTED,
                                            SUGGESTED.index(i) if i in SUGGESTED else 0,
                                            names.get(i, h[i]["name"]).lower())):
            why = bp.host_problem(h, eid, len(m["knobs"]))
            if why or eid in taken:
                continue
            allowed.append(eid)
            tag = (t(f"  (removido: libera {kb(freeable(eid))})", f"  (removed: frees {kb(freeable(eid))})")
                   if eid in removed else t("  (sugestão)", "  (suggested)") if eid in SUGGESTED else "")
            self.combo.addItem(f"{names.get(eid, h[eid]['name'])}  ·  ID {eid}{tag}", eid)
        if current in allowed:
            self.combo.setCurrentIndex(allowed.index(current))

        need = (pedal_bytes(m) or 0) + ART + 12
        b = budget(win)                                 # the next image: room and what takes it (Efeitos page)
        free_now = b["total"] - b["in_use"] + (need if current is not None else 0)
        on = bool(win.cfg.get("g3_no_rhythm"))
        self.needs_rhythm = not on and need > free_now
        fits_with = need <= free_now + (0 if on else RHYTHM_FREE)
        text = t(f"Ocupa cerca de {kb(need)}. Livre agora para pedais: {kb(max(0, free_now))}",
                 f"Takes about {kb(need)}. Free for pedals now: {kb(max(0, free_now))}")
        text += t(" (já sem a bateria do ritmo)." if on else " (com a bateria do ritmo).",
                  " (rhythm drums already off)." if on else " (with the rhythm drums).")
        if not fits_with:
            text += t(" Não cabe nem sem a bateria: tire IRs do CabIR ou outros pedais.",
                      " It does not fit even without the drums: remove CabIR IRs or other pedals.")
        elif self.needs_rhythm:
            text += t(" Para caber, é preciso tirar a bateria do ritmo.", " To fit, the rhythm drums must go.")
        text += t(" Já conta IRs, NAM, outros pedais, afinador, 372 MHz e os efeitos removidos (página Efeitos); a "
                  "conta exata sai ao gerar a imagem.", " It already counts IRs, NAM, other pedals, tuner, 372 MHz and "
                  "the removed effects (Efeitos page); the exact count comes when the image is built.")
        self.note.setText(text)
        self.rhythm_offered = not on
        self.rhythm.setVisible(not on)
        self.rhythm.setChecked(self.needs_rhythm)
        self.rhythm.toggled.connect(lambda c: self.ok.setEnabled(c or not self.needs_rhythm))
        self.ok.setEnabled(bool(allowed) and fits_with)

    def choice(self):
        return self.combo.currentData(), getattr(self, "rhythm_offered", False) and self.rhythm.isChecked()


class PedalCard(QFrame):
    def __init__(self, page, m, path):
        super().__init__()
        self.setObjectName("card")
        self.page, self.m, self.path = page, m, path
        row = QHBoxLayout(self)
        row.setContentsMargins(16, 14, 16, 14)
        row.setSpacing(16)
        _, files = pedal_pkg.read(path)
        shot = QLabel()
        if "screen.png" in files:
            pix = QPixmap()
            pix.loadFromData(files["screen.png"])
            shot.setPixmap(pix.scaled(256, 128, Qt.KeepAspectRatio, Qt.FastTransformation))
        shot.setFixedSize(256, 128)
        row.addWidget(shot)
        col = QVBoxLayout()
        col.setSpacing(4)
        col.addWidget(label(f"{m['name']}  ·  {m.get('category', '')}", "cardTitle"))
        knobs = ", ".join(f"{k['name']} ({k['default']})" for k in m["knobs"]) or "-"
        col.addWidget(label(t("Knobs: ", "Knobs: ") + knobs, "muted", wrap=True))
        size = pedal_bytes(m)
        if size is None:
            col.addWidget(label(t("Tamanho: não medido", "Size: not measured"), "muted"))
        else:
            s = m["sizes"]
            fit = t("cabe na seção nova", "fits the new section") if size <= SECTION else \
                t("precisa da opção \"ritmo sem bateria\"", "needs the \"rhythm without drums\" option") \
                if size <= SECTION + RHYTHM_FREE else t("grande demais para a G3", "too large for the G3")
            col.addWidget(label(t(f"Tamanho: {kb(size)} (código {kb(s['code'])}, dados {kb(s['const'] + s['data'])}): {fit}",
                                  f"Size: {kb(size)} (code {kb(s['code'])}, data {kb(s['const'] + s['data'])}): {fit}"),
                                "muted", wrap=True))
        if m.get("credits"):
            col.addWidget(label(t("Créditos: ", "Credits: ") + m["credits"], "muted", wrap=True))
        if m.get("license"):
            col.addWidget(label(t("Licença: ", "License: ") + m["license"], "muted", wrap=True))
        host = placed(page.win.cfg).get(m["id"])
        if host is not None:
            from .firmware import effect_names
            col.addWidget(label(t(f"Na próxima imagem: no lugar do {effect_names('g3').get(host, host)} (grave pela página Firmware)",
                                  f"In the next image: in place of the {effect_names('g3').get(host, host)} (flash from the Firmware page)"),
                                "ok", wrap=True))
        col.addStretch(1)
        btns = QHBoxLayout()
        place = QPushButton(t("Colocar na pedaleira…", "Put on the pedal…") if host is None else t("Trocar o lugar…", "Change place…"))
        place.setObjectName("primary" if host is None else "")
        place.clicked.connect(self._place)
        btns.addWidget(place)
        if host is not None:
            off = QPushButton(t("Tirar da próxima imagem", "Leave out of the next image"))
            off.clicked.connect(self._unplace)
            btns.addWidget(off)
        if "demo.wav" in files:
            b = QPushButton(t("Ouvir demo", "Play demo"))
            b.setToolTip(t("Sinal de teste sem o efeito e depois com ele, no simulador.",
                           "Test signal without the effect, then with it, in the simulator."))
            b.clicked.connect(lambda: self._play(files["demo.wav"]))
            btns.addWidget(b)
        if "NOTICE.txt" in files:
            b = QPushButton(t("Créditos completos", "Full credits"))
            b.clicked.connect(lambda: QMessageBox.information(self, m["name"], files["NOTICE.txt"].decode("utf-8", "replace")))
            btns.addWidget(b)
        rm = QPushButton(t("Remover", "Remove"))
        rm.setObjectName("danger")
        rm.clicked.connect(self._remove)
        btns.addWidget(rm)
        btns.addStretch(1)
        col.addLayout(btns)
        row.addLayout(col, 1)

    def _place(self):
        d = PlaceDialog(self.page, self.m)
        if d.exec() != QDialog.Accepted:
            return
        host, rhythm = d.choice()
        if host is None:
            return
        cfg = self.page.win.cfg
        set_placed(cfg, self.m["id"], host)
        if rhythm:
            cfg["g3_no_rhythm"] = True
        self.page.saved()

    def _unplace(self):
        set_placed(self.page.win.cfg, self.m["id"], None)
        self.page.saved()

    def _play(self, data):
        f = Path(tempfile.gettempdir()) / f"pedalforge_demo_{self.m['id']}.wav"
        f.write_bytes(data)
        if sys.platform == "win32":
            os.startfile(f)                                    # the system's player
        else:
            import subprocess
            subprocess.Popen(["open" if sys.platform == "darwin" else "xdg-open", str(f)])

    def _remove(self):
        if QMessageBox.question(self, t("Remover pedal", "Remove pedal"),
                                t(f"Remover \"{self.m['name']}\" da biblioteca?", f"Remove \"{self.m['name']}\" from the library?")) \
                != QMessageBox.Yes:
            return
        self.path.unlink(missing_ok=True)
        set_placed(self.page.win.cfg, self.m["id"], None)
        self.page.saved()


class LibraryPage(QWidget):
    def __init__(self, win):
        super().__init__()
        self.win = win
        self.setObjectName("page")
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        scroll = QScrollArea()
        scroll.setObjectName("pageScroll")
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        outer.addWidget(scroll)
        body = QWidget()
        body.setObjectName("page")
        scroll.setWidget(body)
        self.col = QVBoxLayout(body)
        self.col.setContentsMargins(28, 22, 28, 22)
        self.col.setSpacing(12)
        top = QHBoxLayout()
        head = QVBoxLayout()
        head.addWidget(label(t("Biblioteca de pedais", "Pedal library"), "h1"))
        head.addWidget(label(t("Pedais seus, em arquivos .pfpedal (código do efeito, tela, demo e créditos). Importar só "
                               "guarda o arquivo neste computador. \"Colocar na pedaleira\" escolhe o efeito da Zoom que ele "
                               "substitui na próxima imagem; a gravação é na página Firmware.",
                               "Your own pedals, as .pfpedal files (the effect's code, screen, demo and credits). Importing "
                               "only keeps the file on this computer. \"Put on the pedal\" picks the Zoom effect it replaces "
                               "in the next image; flashing is on the Firmware page."), "muted", wrap=True))
        top.addLayout(head, 1)
        imp = QPushButton(t("Importar pedal…", "Import pedal…"))
        imp.setObjectName("primary")
        imp.clicked.connect(self.import_dialog)
        top.addWidget(imp, 0, Qt.AlignTop)
        self.col.addLayout(top)
        self.summary = label("", "muted", wrap=True)
        self.col.addWidget(self.summary)
        self.list = QVBoxLayout()
        self.list.setSpacing(12)
        self.col.addLayout(self.list)
        self.col.addStretch(1)
        self.refresh()

    def base(self):
        return settings.DIR

    def showEvent(self, e):                                    # CabIR IRs or options may have changed elsewhere
        super().showEvent(e)
        self.refresh()

    def saved(self):
        settings.save(self.win.cfg)
        self.refresh()
        fwp = getattr(self.win, "firmware_page", None)
        if fwp is not None:
            fwp._update_all()

    def refresh(self):
        while self.list.count():
            w = self.list.takeAt(0).widget()
            if w:
                w.hide()
                w.setParent(None)
                w.deleteLater()
        items = pedal_pkg.listing(self.base())
        for m, p in items:
            try:
                self.list.addWidget(PedalCard(self, m, p))
            except (pedal_pkg.PedalError, OSError):
                continue
        if not items:
            self.summary.setText(t("Nenhum pedal ainda. Use \"Importar pedal…\" para trazer um arquivo .pfpedal.",
                                   "No pedals yet. Use \"Import pedal…\" to bring in a .pfpedal file."))
        else:
            total = sum(pedal_bytes(m) or 0 for m, _ in items)
            n_on = len([1 for m, _ in items if m["id"] in placed(self.win.cfg)])
            self.summary.setText(t(f"{len(items)} pedal(is), {n_on} na próxima imagem. Espaço na G3: {kb(SECTION)} para tudo "
                                   f"(CabIR, afinador, 372 MHz e pedais), mais {kb(RHYTHM_FREE)} com \"ritmo sem bateria\".",
                                   f"{len(items)} pedal(s), {n_on} in the next image. Room on the G3: {kb(SECTION)} for everything "
                                   f"(CabIR, tuner, 372 MHz and pedals), {kb(RHYTHM_FREE)} more with \"rhythm without drums\"."))

    def import_dialog(self):
        path, _ = QFileDialog.getOpenFileName(self, t("Importar pedal", "Import pedal"), str(Path.home()),
                                              t("Pedal do PedalForge (*.pfpedal)", "PedalForge pedal (*.pfpedal)"))
        if path:
            self.import_file(path)

    def import_file(self, path):
        try:
            gap = pedal_pkg.missing_info(pedal_pkg.read(path)[0])
            if gap:
                raise pedal_pkg.PedalError(t("faltam as descrições em pedal.json \"info\": ",
                                             "descriptions missing in pedal.json \"info\": ") + ", ".join(gap))
            m, _, replaced = pedal_pkg.install(path, self.base())
        except (pedal_pkg.PedalError, OSError) as e:
            QMessageBox.warning(self, t("Importar pedal", "Import pedal"), t(f"Não deu para importar: {e}", f"Could not import: {e}"))
            return None
        self.refresh()
        self.win.statusBar().showMessage(t(f"\"{m['name']}\" {'atualizado' if replaced else 'importado'} na biblioteca.",
                                           f"\"{m['name']}\" {'updated' if replaced else 'imported'} in the library."), 8000)
        return m
