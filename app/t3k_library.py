"""Firmware > NAM / CabIR > Baixados: what was already downloaded from TONE3000, to use again or delete.

Built from the tone3000.json files in Documents\\PedalForge\\TONE3000 (tone3000.downloads): no network and no
sign-in. Each tone is a row (title, creator, licence, date) with its files under it, each with a tick box.
Usar hands the ticked files back to the page (dialog.chosen); Apagar deletes the ticked downloads, except
the ones the current image uses (in_use)."""
import time
import webbrowser
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QDialog, QHBoxLayout, QLabel, QLineEdit, QMessageBox, QPushButton, QTreeWidget,
                               QTreeWidgetItem, QVBoxLayout)

from . import theme, tone3000
from .i18n import t

QSS = f"""
QTreeWidget#t3kTree {{ background: {theme.PANEL2}; alternate-background-color: #1a1c21; border: 1px solid {theme.BORDER2};
    border-radius: 6px; outline: none; color: {theme.TEXT}; }}
QTreeWidget#t3kTree::item {{ padding: 4px 2px; }}
QTreeWidget#t3kTree::item:selected {{ background: {theme.ACCENT_BG}; color: #ffe0a8; }}
QTreeWidget#t3kTree::item:hover:!selected {{ background: #24262c; }}
QTreeWidget#t3kTree::indicator {{ width: 15px; height: 15px; border: 1px solid #6b6f79; border-radius: 4px;
    background: {theme.PANEL}; }}
QTreeWidget#t3kTree::indicator:hover {{ border-color: {theme.ACCENT}; }}
QTreeWidget#t3kTree::indicator:checked {{ background: {theme.ACCENT}; border-color: {theme.ACCENT}; image: url("{theme.CHECK}"); }}
QTreeWidget#t3kTree QHeaderView::section {{ background: {theme.PANEL}; color: {theme.TEXT2}; border: none;
    border-bottom: 1px solid {theme.BORDER2}; padding: 6px 6px; font-weight: 600; }}
"""

FILE = Qt.UserRole                      # a file row's path
TONE = Qt.UserRole + 1                  # a tone row's page


class Library(QDialog):
    """kinds: the file types the page takes (".nam", ".wav"); in_use: paths the current image uses."""

    def __init__(self, parent, root, kinds, in_use=(), use_text=None):
        super().__init__(parent)
        self.root, self.kinds = Path(root), tuple(kinds)
        self.in_use = {str(Path(p).resolve()).lower() for p in in_use if p}
        self.chosen = []
        self.setWindowTitle(t("Baixados do TONE3000", "Downloaded from TONE3000"))
        self.resize(760, 520)
        v = QVBoxLayout(self)
        v.setSpacing(10)
        intro = QLabel((t("As capturas NAM e os IRs", "The NAM captures and IRs") if ".nam" in self.kinds else
                        t("Os IRs", "The IRs")) + t(" que você já baixou do TONE3000. Marque e clique em Usar (ou dê dois "
                                                    "cliques); não precisa de internet.", " you already downloaded from "
                                                    "TONE3000. Tick them and click Use (or double-click); no internet "
                                                    "needed."))
        intro.setWordWrap(True)
        v.addWidget(intro)
        self.search = QLineEdit()
        self.search.setPlaceholderText(t("Buscar por nome ou criador", "Search by name or creator"))
        self.search.textChanged.connect(self._filter)
        v.addWidget(self.search)
        self.setStyleSheet(QSS)
        self.tree = QTreeWidget()
        self.tree.setObjectName("t3kTree")
        self.tree.setAlternatingRowColors(True)
        self.tree.setHeaderLabels([t("Nome", "Name"), t("Criador", "Creator"), t("Licença", "Licence"),
                                   t("Baixado em", "Downloaded")])
        self.tree.setColumnWidth(0, 320)
        self.tree.setColumnWidth(1, 150)
        self.tree.setColumnWidth(2, 100)
        self.tree.itemDoubleClicked.connect(self._double)
        self.tree.itemChanged.connect(lambda *_: self._buttons())
        self.tree.currentItemChanged.connect(lambda *_: self._buttons())
        v.addWidget(self.tree, 1)
        self.empty = QLabel(t("Nada baixado ainda. Use \"Procurar no TONE3000\".",
                              "Nothing downloaded yet. Use \"Browse TONE3000\"."))
        self.empty.setObjectName("faint")
        v.addWidget(self.empty)
        row = QHBoxLayout()
        self.btn_page = QPushButton(t("Abrir no TONE3000", "Open on TONE3000"))
        self.btn_page.clicked.connect(self._open_page)
        row.addWidget(self.btn_page)
        self.btn_delete = QPushButton(t("Apagar", "Delete"))
        self.btn_delete.setToolTip(t("Apaga do PC os arquivos marcados (dá para baixar de novo)",
                                     "Deletes the ticked files from the PC (they can be downloaded again)"))
        self.btn_delete.clicked.connect(self._delete)
        row.addWidget(self.btn_delete)
        row.addStretch(1)
        close = QPushButton(t("Fechar", "Close"))
        close.clicked.connect(self.reject)
        row.addWidget(close)
        self.btn_use = QPushButton(use_text or t("Usar", "Use"))
        self.btn_use.setObjectName("primary")
        self.btn_use.clicked.connect(self._use)
        row.addWidget(self.btn_use)
        v.addLayout(row)
        self.fill()

    # ------------------------------------------------------------ list
    def fill(self):
        self.tree.blockSignals(True)
        self.tree.clear()
        for d in tone3000.downloads(self.root):
            files = [f for f in d["files"] if f.suffix.lower() in self.kinds]
            if not files:
                continue
            info = d["info"]
            top = QTreeWidgetItem([info.get("title") or d["folder"].name, info.get("creator") or "",
                                   tone3000.LICENSES.get(info.get("license") or "", str(info.get("license") or "").upper()),
                                   time.strftime("%d/%m/%Y", time.localtime(d["date"]))])
            top.setData(0, TONE, info.get("url") or "")
            top.setToolTip(0, str(d["folder"]))
            for f in files:
                used = self.is_used(f)
                kind = "NAM" if f.suffix.lower() == ".nam" else "IR"
                it = QTreeWidgetItem([(t("EM USO · ", "IN USE · ") if used else "") + f"{kind} · {f.name}"])
                it.setData(0, FILE, str(f))
                it.setToolTip(0, str(f))
                it.setFlags(it.flags() | Qt.ItemIsUserCheckable)
                it.setCheckState(0, Qt.Unchecked)
                top.addChild(it)
            self.tree.addTopLevelItem(top)
            top.setExpanded(True)
        self.tree.blockSignals(False)
        self.empty.setVisible(self.tree.topLevelItemCount() == 0)
        self._filter(self.search.text())
        self._buttons()

    def is_used(self, f):
        return str(Path(f).resolve()).lower() in self.in_use

    def files(self, checked=True):
        out = []
        for k in range(self.tree.topLevelItemCount()):
            top = self.tree.topLevelItem(k)
            for j in range(top.childCount()):
                it = top.child(j)
                if not checked or it.checkState(0) == Qt.Checked:
                    out.append(Path(it.data(0, FILE)))
        return out

    def check(self, path, on=True):
        """Ticks a file (for tests and the double click)."""
        for k in range(self.tree.topLevelItemCount()):
            top = self.tree.topLevelItem(k)
            for j in range(top.childCount()):
                if Path(top.child(j).data(0, FILE)) == Path(path):
                    top.child(j).setCheckState(0, Qt.Checked if on else Qt.Unchecked)

    def _filter(self, text):
        text = text.strip().lower()
        for k in range(self.tree.topLevelItemCount()):
            top = self.tree.topLevelItem(k)
            hay = " ".join([top.text(0), top.text(1)] + [top.child(j).text(0) for j in range(top.childCount())]).lower()
            top.setHidden(bool(text) and text not in hay)

    def _buttons(self):
        ticked = self.files()
        self.btn_use.setEnabled(bool(ticked))
        self.btn_delete.setEnabled(bool(ticked))
        cur = self.tree.currentItem()
        top = cur.parent() or cur if cur else None
        self.btn_page.setEnabled(bool(top and top.data(0, TONE)))

    # ------------------------------------------------------------ actions
    def _use(self):
        self.chosen = self.files()
        if self.chosen:
            self.accept()

    def _double(self, item, _col):
        if item.data(0, FILE):
            self.chosen = [Path(item.data(0, FILE))]
            self.accept()

    def _open_page(self):
        cur = self.tree.currentItem()
        top = (cur.parent() or cur) if cur else None
        if top is not None and top.data(0, TONE):
            webbrowser.open(top.data(0, TONE))

    def ask(self, box):
        """Shows a question box; tests replace this. Returns the button clicked."""
        box.exec()
        return box.clickedButton()

    def tell(self, text):
        """An information box; tests replace this."""
        QMessageBox.information(self, "PedalForge", text)

    def _delete(self):
        ticked = self.files()
        used = [f for f in ticked if self.is_used(f)]
        gone = [f for f in ticked if not self.is_used(f)]
        if used:
            self.tell(t("Estes estão em uso na imagem e não foram apagados (tire da imagem antes):\n",
                        "These are in use in the image and were not deleted (take them out first):\n")
                      + "\n".join(f.name for f in used))
        if not gone:
            return
        box = QMessageBox(QMessageBox.Warning, "PedalForge",
                          t(f"Apagar {len(gone)} arquivo(s) baixado(s) do TONE3000?",
                            f"Delete {len(gone)} file(s) downloaded from TONE3000?"), parent=self)
        box.setInformativeText("\n".join(f.name for f in gone[:12]) + ("\n..." if len(gone) > 12 else ""))
        yes = box.addButton(t("Apagar", "Delete"), QMessageBox.DestructiveRole)
        box.addButton(t("Cancelar", "Cancel"), QMessageBox.RejectRole)
        if self.ask(box) is not yes:
            return
        for f in gone:
            tone3000.delete_download(f)
        self.fill()
