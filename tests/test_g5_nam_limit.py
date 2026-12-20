"""The G5's DSP limit with the NAM in the patch (effects.G5_NAM_LIMIT, measured 14/12/2026): the assistant's check
and the editor (DSP note, library, limit per set of effects). Without the NAM the G5 keeps its 8-amp ceiling."""
import os
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication  # noqa: E402

from app import ai_tone as A  # noqa: E402
from app import editor, i18n, live, settings, start  # noqa: E402
from app import effects as E  # noqa: E402
from app import patch as P  # noqa: E402

HOSTS = {2: ("nam_full", [])}                 # the NAM on Z-Organ's entry, as on Thiago's G5


def slot(effect):
    return {"effect": effect, "on": True, "knobs": [], "why": "w"}


def ctx():
    return A.Context(P.G5, E.catalogue_for_hosts(E.load(pedal="g5"), HOSTS, 14, g5=True), E.G5_DSP_TESTED, HOSTS)


class AssistantTest(unittest.TestCase):
    def test_measured_clean_patch_passes(self):
        r = A.check({"name": "x", "slots": [slot(n) for n in ("T Scream", "NAM", "AnalogDly", "Arena")]}, ctx())
        self.assertTrue(r.ok, r.errors)
        self.assertAlmostEqual(r.dsp, 242.08, places=1)

    def test_crackling_patch_is_refused(self):
        r = A.check({"name": "x", "slots": [slot(n) for n in ("T Scream", "NAM", "AnalogDly", "HD Reverb")]}, ctx())
        self.assertFalse(r.ok)
        self.assertIn("with the NAM", " ".join(r.errors))

    def test_without_nam_the_g5_keeps_its_ceiling(self):
        r = A.check({"name": "x", "slots": [slot("VX JMI"), slot("MS 1959"), slot("DELUXE-R")]}, ctx())
        self.assertTrue(r.ok, r.errors)

    def test_request_tells_the_limit(self):
        msg = A.user_message(ctx(), A.Setup(), "worship crunch")
        self.assertIn(f"with the NAM in the patch: {E.G5_NAM_LIMIT:g}", msg)


class EditorTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.saved = (settings.save, live.Live.connect, start.StartScreen.detect, editor.EditorPage.connect_pedal)
        settings.save = lambda cfg: None
        live.Live.connect = lambda self: None
        start.StartScreen.detect = lambda self: None
        editor.EditorPage.connect_pedal = lambda self: None
        cls.app = QApplication.instance() or QApplication(sys.argv)
        i18n.set_lang("pt")
        from app.window import MainWindow
        cls.win = MainWindow()
        cls.win.cfg["pedal"] = "g5"
        cls.win.cfg["hosts_g5"] = {"2": ["nam_full", []]}

    @classmethod
    def tearDownClass(cls):
        (settings.save, live.Live.connect, start.StartScreen.detect, editor.EditorPage.connect_pedal) = cls.saved

    def test_limit_per_effects(self):
        ed = self.win.editor_page
        self.assertEqual(ed.limit_with([2, 56]), E.G5_NAM_LIMIT)
        self.assertEqual(ed.limit_with([93, 56]), E.G5_DSP_TESTED)

    def test_open_patch_with_nam(self):
        ed = self.win.editor_page
        p = A.blank_patch(P.G5)
        for k, eid in enumerate((73, 2, 56, 64)):       # T Scream, NAM, AnalogDly, Arena
            p.slots[k].effect = eid
        ed.patch, ed.program = p, 294
        ed._refresh_all()
        self.assertEqual(ed.dsp_limit, E.G5_NAM_LIMIT)
        self.assertIn("NAM", ed.dsp_note.text())


if __name__ == "__main__":
    unittest.main()
