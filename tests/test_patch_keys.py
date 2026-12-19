"""Arrow keys in the patch list (app/editor.py PatchList), offscreen: moving with Up/Down/PageUp/PageDown/Home/End
opens the patch it stops on (key_picked, once, after KEY_DELAY), holding the key opens only the last one, and keys
that do not move the selection open nothing."""
import os
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication, QListWidgetItem  # noqa: E402

from app import editor  # noqa: E402

APP = QApplication.instance() or QApplication([])


class PatchKeysTest(unittest.TestCase):
    def setUp(self):
        self.list = editor.PatchList()
        for n in range(10):
            it = QListWidgetItem(f"{n:02d} patch")
            it.setData(Qt.UserRole, n)
            self.list.addItem(it)
        self.list.setCurrentRow(3)
        self.list.show()
        self.list.setFocus()
        self.picked = []
        self.list.key_picked.connect(lambda it: self.picked.append(it.data(Qt.UserRole)))

    def tearDown(self):
        self.list.close()

    def wait(self):
        QTest.qWait(self.list.KEY_DELAY + 100)

    def test_down_and_up_open_the_patch(self):
        QTest.keyClick(self.list, Qt.Key_Down)
        self.wait()
        self.assertEqual(self.picked, [4])
        QTest.keyClick(self.list, Qt.Key_Up)
        self.wait()
        self.assertEqual(self.picked, [4, 3])

    def test_holding_opens_only_the_last(self):
        for _ in range(4):
            QTest.keyClick(self.list, Qt.Key_Down)
        self.assertEqual(self.picked, [])               # nothing yet while the key moves
        self.wait()
        self.assertEqual(self.picked, [7])

    def test_home_and_end(self):
        QTest.keyClick(self.list, Qt.Key_End)
        self.wait()
        QTest.keyClick(self.list, Qt.Key_Home)
        self.wait()
        self.assertEqual(self.picked, [9, 0])

    def test_no_move_opens_nothing(self):
        self.list.setCurrentRow(0)
        QTest.keyClick(self.list, Qt.Key_Up)            # already at the top
        QTest.keyClick(self.list, Qt.Key_Left)
        self.wait()
        self.assertEqual(self.picked, [])


if __name__ == "__main__":
    unittest.main()
