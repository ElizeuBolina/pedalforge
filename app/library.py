"""Biblioteca: the user's pedals as files (.pfpedal, loader/pedal_pkg.py). Import one, see its screen, knobs,
size and credits, hear its demo, remove it. The pedals are kept in <settings dir>/biblioteca; nothing here
writes to the pedal (putting a pedal in a firmware image is a later step)."""
import os
import sys
import tempfile
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (QFileDialog, QFrame, QHBoxLayout, QLabel, QMessageBox, QPushButton, QScrollArea,
                               QVBoxLayout, QWidget)

from .i18n import num, t
from . import device, settings  # noqa: F401  (device puts loader/ on sys.path)

import pedal_pkg  # noqa: E402

SECTION = 10952          # G3's new section without the rhythm option (core.py)
RHYTHM_FREE = 87404      # what "rhythm without drums" frees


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
        col.addStretch(1)
        btns = QHBoxLayout()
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
        self.page.refresh()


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
        head.addWidget(label(t("Pedais seus, em arquivos .pfpedal (código do efeito, tela, demo e créditos). "
                               "Importar só guarda o arquivo neste computador: nada vai para a pedaleira.",
                               "Your own pedals, as .pfpedal files (the effect's code, screen, demo and credits). "
                               "Importing only keeps the file on this computer: nothing goes to the pedal."), "muted", wrap=True))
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

    def refresh(self):
        while self.list.count():
            w = self.list.takeAt(0).widget()
            if w:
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
            self.summary.setText(t(f"{len(items)} pedal(is), {kb(total)} se todos fossem para a pedaleira. "
                                   f"Espaço na G3: {kb(SECTION)} na seção nova, mais {kb(RHYTHM_FREE)} com \"ritmo sem bateria\".",
                                   f"{len(items)} pedal(s), {kb(total)} if all went to the pedal. "
                                   f"Room on the G3: {kb(SECTION)} in the new section, {kb(RHYTHM_FREE)} more with \"rhythm without drums\"."))

    def import_dialog(self):
        path, _ = QFileDialog.getOpenFileName(self, t("Importar pedal", "Import pedal"), str(Path.home()),
                                              t("Pedal do PedalForge (*.pfpedal)", "PedalForge pedal (*.pfpedal)"))
        if path:
            self.import_file(path)

    def import_file(self, path):
        try:
            m, _, replaced = pedal_pkg.install(path, self.base())
        except (pedal_pkg.PedalError, OSError) as e:
            QMessageBox.warning(self, t("Importar pedal", "Import pedal"), t(f"Não deu para importar: {e}", f"Could not import: {e}"))
            return None
        self.refresh()
        self.win.statusBar().showMessage(t(f"\"{m['name']}\" {'atualizado' if replaced else 'importado'} na biblioteca.",
                                           f"\"{m['name']}\" {'updated' if replaced else 'imported'} in the library."), 8000)
        return m
