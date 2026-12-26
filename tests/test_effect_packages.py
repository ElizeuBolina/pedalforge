"""Removing G3 effects (g3/g3_disable.py, g3_rebuild_image.py --cut, core.generate disabled=) and effects that bring
their own texts (.pfpedal "info": loader/pedal_pkg.py, app/effect_info.py)."""
import json
import os
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

from app import effect_info, i18n, settings

ROOT = Path(__file__).resolve().parent.parent
for p in (ROOT / "loader", ROOT / "g3", ROOT / "g3" / "library", ROOT / "g3" / "cabir"):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))
import core          # noqa: E402
import pedal_pkg     # noqa: E402

UPDATER = Path(os.environ.get("G3_UPDATER") or r"C:\Projeto\G3_v2.10_Win_E\G3_v2.10_Win_E\SYSTEM version 2.00 or "
               r"later\Zoom G3v2 G3X System v2.10 Updater.exe")

MANIFEST = {"format": 1, "id": "test.bbd", "name": "Chorus BBD", "title": "BBD", "pedal": "g3", "entry": "p24",
            "sources": ["a.c"], "knobs": [{"name": "RATE", "max": 100, "default": 45},
                                          {"name": "LEVEL", "max": 150, "default": 100}],
            "category": "Chorus"}


def make_pedal(folder, **extra):
    path = Path(folder) / "bbd.pfpedal"
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("pedal.json", json.dumps(dict(MANIFEST, **extra)))
        z.writestr("src/a.c", "void p24(void) {}\n")
    return path


class PackageInfoTest(unittest.TestCase):
    def setUp(self):
        self.old_dir = settings.DIR
        settings.DIR = Path(tempfile.mkdtemp())
        i18n.set_lang("pt")
        effect_info.reload()

    def tearDown(self):
        settings.DIR = self.old_dir
        effect_info.reload()

    def test_info_is_checked(self):
        names = {"pedal.json", "src/a.c"}
        ok = pedal_pkg.validate(dict(MANIFEST, info={"type": "mod", "desc": {"pt": "a", "en": "b"},
                                                     "params": {"RATE": "velocidade"}}), names)
        self.assertEqual(ok["info"]["params"], {"RATE": "velocidade"})
        for bad in ({"type": "xyz"}, {"params": {"DEPTH": "x"}}, {"desc": 3}, "texto"):
            with self.assertRaises(pedal_pkg.PedalError):
                pedal_pkg.validate(dict(MANIFEST, info=bad), names)

    def test_pedal_brings_its_texts(self):
        info = {"name": "Chorus BBD (CE-2)", "type": "mod", "desc": {"pt": "chorus analógico", "en": "analog chorus"},
                "params": {"RATE": {"pt": "velocidade", "en": "speed"}}}
        pedal_pkg.install(make_pedal(tempfile.mkdtemp(), info=info), settings.DIR)
        effect_info.reload()
        from app import effects
        fx = effects.load(pedal="g3")
        cat = effects.catalogue_for_hosts(fx, {11: ("pedal", ["BBD", "RATE:100:45", "LEVEL:150:100"])})
        got = effect_info.get(cat[11])
        self.assertEqual((got.name, got.type, got.desc), ("Chorus BBD (CE-2)", "mod", "chorus analógico"))
        self.assertEqual(got.params["RATE"], "velocidade")
        self.assertTrue(got.params["LEVEL"])                    # the generic text for LEVEL
        self.assertFalse(got.edited)
        self.assertEqual(effect_info.apply(cat)[11].cat, "mod")

    def test_import_needs_every_text(self):
        full = dict(MANIFEST, info={"name": "Chorus BBD", "type": "mod", "desc": "chorus",
                                    "params": {"RATE": "velocidade", "LEVEL": "volume"}})
        self.assertEqual(pedal_pkg.missing_info(full), [])
        self.assertEqual(pedal_pkg.missing_info(dict(MANIFEST)), ["name", "type", "desc", "knob RATE", "knob LEVEL"])
        part = dict(MANIFEST, info={"name": "x", "type": "mod", "desc": "y", "params": {"RATE": "z"}})
        self.assertEqual(pedal_pkg.missing_info(part), ["knob LEVEL"])

    def test_standard(self):
        m = dict(MANIFEST, info={"name": "x", "type": "mod", "desc": {"pt": "a", "en": "b"},
                                 "params": {"RATE": {"pt": "r", "en": "r"}, "LEVEL": "só pt"}})
        files = {"pedal.json": b"", "src/fx.c": b'#include "lib.h"\n', "screen.png": b"", "NOTICE.txt": b""}
        probs = pedal_pkg.standard_problems(m, files)
        for want in ('spec "pfpedal-1.1"', "version (1.2.3)", "author", "info knob LEVEL in pt and en",
                     "demo.wav", "README.md", "src/lib.h (included by src/fx.c)"):
            self.assertIn(want, probs)
        full = dict(m, spec=pedal_pkg.SPEC, version="1.0.0", author="a", created="2026-12-25", subtitle="S",
                    category="Chorus", firmware="2.10", credits="c", license="l", defines=[],
                    sizes={"code": 1, "const": 0, "data": 0}, demo={"peak": 0.5, "clipped": 0},
                    info=dict(m["info"], params={"RATE": {"pt": "r", "en": "r"}, "LEVEL": {"pt": "l", "en": "l"}}))
        files.update({"src/lib.h": b"", "demo.wav": b"", "README.md": b""})
        self.assertEqual(pedal_pkg.standard_problems(full, files), [])
        text = pedal_pkg.readme(full)
        self.assertIn("| RATE |", text)
        self.assertIn("## English", text)
    def test_type_from_category(self):
        self.assertEqual(effect_info.package_type({"category": "Chorus"}), "mod")
        self.assertEqual(effect_info.package_type({"category": "Overdrive"}), "drv")
        self.assertEqual(effect_info.package_type({"category": "Tape Echo", "info": {"type": "rev"}}), "rev")


class SpaceTest(unittest.TestCase):
    def test_taken_and_cabir_limit(self):
        self.assertEqual(core.disable_taken("g3", irs=True, library=[("x", 11)]), {9, 11})
        self.assertEqual(core.disable_taken("g3", nam=True), {0, 2, 9})
        self.assertEqual(core.disable_taken("g5", irs=True), set())
        self.assertIsNone(core.cabir_limit("g3", False))
        self.assertEqual(core.cabir_limit("g3", False, 5000), 10952 + 5000)
        self.assertEqual(core.cabir_limit("g3", False, 10 ** 6), 0x8000)       # CabIR's RAM window
        self.assertEqual(core.cabir_limit("g3", True), 0x8000)


@unittest.skipUnless(UPDATER.exists(), "Zoom files not on this machine")
class DisableTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.fw = core.Firmware(UPDATER)

    def test_plan(self):
        import g3_disable as gd
        alts, cuts, freed, info = gd.plan(self.fw.mem, [3, 4])
        self.assertEqual(len(alts), 4)                            # records + image struct, each
        self.assertTrue(all(b > a and a % 4 == 0 for a, b in cuts))
        self.assertTrue(all(b0 <= a1 for (_, b0), (a1, _) in zip(cuts, cuts[1:])))
        self.assertEqual(freed, gd.freed_by([3, 4], self.fw.mem))
        self.assertEqual(freed, gd.freed_by([3, 4]))             # the sizes file agrees with the firmware
        only, cuts2, freed2, _ = gd.plan(self.fw.mem, [3, 4], cut_only={3})
        self.assertEqual(len(only), 2)
        self.assertEqual((cuts2, freed2), (cuts, freed))
        for bad in ([2], [107]):
            with self.assertRaises(ValueError):
                gd.plan(self.fw.mem, bad)
        with self.assertRaises(ValueError):
            gd.plan(self.fw.mem, [9], taken={9})
        for locked in (73, 92, 41, 60):                          # T Scream, FD COMBO, Chorus, Hall: shared code
            self.assertTrue(gd.blocked(locked))
            self.assertEqual(gd.freed_by([locked]), 0)
            with self.assertRaises(ValueError):
                gd.plan(self.fw.mem, [locked])
        self.assertFalse(gd.blocked(3))

    def test_image_without_two_effects(self):
        out = Path(tempfile.mkdtemp()) / "img"
        logs = []
        core.generate(self.fw, core.Project(), out, tuner=True, disabled=[3, 4], log=logs.append)
        rep = json.loads((out / "report.json").read_text(encoding="utf-8"))
        self.assertEqual(rep["flash_end_addr"], "0xf3000")
        self.assertTrue(rep["cut"])
        from g3_map_effects import Mem
        m = Mem.from_ais((out / "bin_resource_mod.bin").read_bytes())
        for a, b in rep["cut"]:
            self.assertIsNone(m.section_of(int(a, 16)))
        self.assertIsNotNone(m.section_of(0xC0000000))
        import build_pedal as bp
        h = bp.hosts(self.fw.mem)
        self.assertEqual(m.raw(h[4]["onoff"] + 40, 6), core.empty_names()[0].encode() + b"\0")
        self.assertTrue(any("6348" in x for x in logs))          # Slicer 2520 + PhaseDly 3828


if __name__ == "__main__":
    unittest.main()

