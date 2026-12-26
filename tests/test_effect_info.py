"""Efeitos page data (app/effect_info.py): every G3 effect and knob has a default text, and no effect is edited in
the app (a hand-written change is not applied)."""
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

    def pedal(self):
        """A library pedal in place of MonoSynth (11), as catalogue_for_hosts makes it."""
        return effects.catalogue_for_hosts(self.fx, {11: ("pedal", ["BBD", "RATE:100:45", "LEVEL:150:100"])})

    def test_nothing_is_editable(self):
        self.assertFalse(effect_info.editable(self.fx[73]))
        cab = effects.with_cabir(self.fx)[effects.CABIR_ID]
        nam = effects.with_nam(self.fx)[effects.CABIR_ID]
        self.assertFalse(effect_info.editable(cab))
        self.assertFalse(effect_info.editable(nam))
        self.assertFalse(effect_info.editable(self.pedal()[11]))   # a library pedal brings its texts in the file
        self.assertEqual(effect_info.get(nam).type, "cab")     # listed with the IRs
        # a change written by hand for a stock effect is not applied
        effect_info.user()["effects"]["T Scream"] = {"type": "amp", "desc": "x"}
        self.assertEqual(effect_info.get(self.fx[73]).type, "drv")
        self.assertEqual(effect_info.apply(self.fx)[73].cat, "drv")

    def test_language_dict(self):
        self.assertEqual(effect_info.text({"pt": "a", "en": "b"}), "a")
        i18n.set_lang("en")
        self.assertEqual(effect_info.text({"pt": "a", "en": "b"}), "b")
        self.assertEqual(effect_info.text({"pt": "a"}), "a")


if __name__ == "__main__":
    unittest.main()
