"""The style sheets hold the install folder (the tick image's path), which can have any character a Windows
folder name takes. Unquoted in url(), an accent or an apostrophe ended the parsing there and everything after
it lost its style: white lists, fields and tick boxes (issue #30)."""
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import qInstallMessageHandler  # noqa: E402
from PySide6.QtWidgets import QApplication, QCheckBox, QTreeWidget, QVBoxLayout, QWidget  # noqa: E402

from app import t3k_library, theme  # noqa: E402

APP = QApplication.instance() or QApplication([])
FOLDERS = ["Loader Zoom", "Loader Zoom (1)", "José Conceição", "O'Brien", "a#b%20", "a,b & c=[1]", "a;b{c}"]


class StylesheetPathTest(unittest.TestCase):
    def setUp(self):
        self.messages = []
        previous = qInstallMessageHandler(lambda kind, context, text: self.messages.append(text))
        self.addCleanup(qInstallMessageHandler, previous)
        self.root = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.root, ignore_errors=True)

    def check_sheet(self, qss):
        self.assertIn(theme.CHECK, qss)
        for name in FOLDERS:
            with self.subTest(folder=name):
                folder = self.root / name
                folder.mkdir()
                image = shutil.copy(theme.CHECK, folder / "check.svg")
                self.messages.clear()
                w = QWidget()
                box = QCheckBox("x")
                box.setChecked(True)
                tree = QTreeWidget()
                tree.setObjectName("t3kTree")
                lay = QVBoxLayout(w)
                lay.addWidget(box)
                lay.addWidget(tree)
                w.setStyleSheet(qss.replace(theme.CHECK, Path(image).as_posix()))
                w.grab()                                        # polishes and paints: the sheet is parsed
                bad = [m for m in self.messages if "parse" in m.lower() or "check.svg" in m]
                self.assertEqual(bad, [])

    def test_app(self):
        self.check_sheet(theme.QSS)

    def test_t3k_library(self):
        self.check_sheet(t3k_library.QSS)


if __name__ == "__main__":
    unittest.main()
