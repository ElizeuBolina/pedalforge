"""Efeitos page data (app/effect_info.py): every G3 effect and knob has a default text, the user's changes are kept
apart (only what differs), and a changed type becomes the effect's category in the editor's catalogue."""
import json
import tempfile
import unittest
from pathlib import Path

from app import effect_info, effects, i18n, settings


class EffectInfoTest(unittest.TestCase):
    def setUp(self):
        self.old_dir = settings.DIR
        settings.DIR = Path(tempfile.mkdtemp())
        i18n.set_lang("pt")
        effect_info.reload()
        self.fx = effects.load(pedal="g3")

    def tearDown(self):
        settings.DIR = self.old_dir
        effect_info.reload()

    def test_g3_defaults_cover_everything(self):
        for e in self.fx.values():
            if e.empty:
                continue
            info = effect_info.get(e)
            self.assertTrue(info.desc, e.name)
            for k, _mx, _df in e.params:
                self.assertTrue(info.params[k], f"{e.name} {k}")
            self.assertEqual(info.type, e.cat)

    def test_save_keeps_only_changes_and_reset(self):
        e = self.fx[73]                                        # T Scream
        base = effect_info.get(e)
        effect_info.save(e, base.name, "amp", base.desc, dict(base.params, Gain="meu"))
        saved = json.loads(effect_info.user_file().read_text(encoding="utf-8"))["effects"]["T Scream"]
        self.assertEqual(saved, {"type": "amp", "params": {"Gain": "meu"}})
        info = effect_info.get(e)
        self.assertTrue(info.edited)
        self.assertEqual(info.params["Gain"], "meu")
        self.assertEqual(effect_info.apply(self.fx)[73].cat, "amp")
        self.assertEqual(self.fx[73].cat, "drv")               # the loaded catalogue is not changed
        effect_info.reset(e)
        self.assertFalse(effect_info.get(e).edited)
        self.assertNotIn("T Scream", json.loads(effect_info.user_file().read_text(encoding="utf-8"))["effects"])

    def test_language_dict(self):
        self.assertEqual(effect_info.text({"pt": "a", "en": "b"}), "a")
        i18n.set_lang("en")
        self.assertEqual(effect_info.text({"pt": "a", "en": "b"}), "b")
        self.assertEqual(effect_info.text({"pt": "a"}), "a")


if __name__ == "__main__":
    unittest.main()
