"""Library pedals in a G3 image: settings round trip, the editor's catalogue, and (with the TI compiler and the
G3 2.10 updater on this machine) the host table and the build of the example drive."""
import json
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "loader"))
from app import effects, settings  # noqa: E402

UPDATER = os.environ.get("G3_UPDATER")


class Settings(unittest.TestCase):
    def test_hosts_round_trip(self):
        cfg = {}
        entry = ("pedal", ["TS808", "LEVEL:100:50", "DRIVE:100:73"])
        settings.set_hosts(cfg, "g3", {9: ("cabir", ["A", "B"]), 11: entry})
        h = settings.hosts(cfg, "g3")
        self.assertEqual(h[9][0], "cabir")
        self.assertEqual(h[11], entry)
        settings.set_hosts(cfg, "g3", {11: entry})               # no CabIR: ID 9 back to the Bomber
        self.assertEqual(set(settings.hosts(cfg, "g3")), {11})

    def test_catalogue(self):
        base = effects.load(pedal="g3")
        cat = effects.catalogue_for_hosts(base, {11: ("pedal", ["TS808", "LEVEL:100:50", "TONE:100:50"])})
        self.assertEqual(cat[11].name, "TS808")
        self.assertEqual(cat[11].params, [("LEVEL", 100, 50), ("TONE", 100, 50)])
        self.assertEqual(cat[11].cost, base[2].cost)             # Z-Organ's declared cost
        self.assertEqual(cat[3].name, base[3].name)


@unittest.skipUnless(UPDATER and Path(UPDATER).is_file(), "G3_UPDATER not set")
class Build(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import core
        cls.mem = core.Firmware(UPDATER).mem
        sys.path.insert(0, str(ROOT / "g3" / "library"))
        import build_pedal
        cls.bp = build_pedal

    def test_hosts(self):
        h = self.bp.hosts(self.mem)
        self.assertEqual(len(h), 117)
        self.assertEqual((h[9]["name"], h[9]["knobs"]), ("Bomber", 7))
        self.assertEqual((h[11]["name"], h[11]["knobs"]), ("MonoSynth", 6))
        self.assertIsNotNone(self.bp.host_problem(h, 2, 3))      # the template
        self.assertIsNotNone(self.bp.host_problem(h, 107, 3))    # THRU
        self.assertIsNotNone(self.bp.host_problem(h, 28, 3))     # NoiseGate has 2 knob records
        self.assertIsNone(self.bp.host_problem(h, 11, 3))

    @unittest.skipUnless(shutil.which("cl6x") or any(Path(r"C:\ti").glob("ti-cgt-c6000_*")), "no TI CGT")
    def test_build_drive(self):
        import pedal_pkg
        tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, tmp, True)
        (tmp / "d" / "src").mkdir(parents=True)
        shutil.copy(ROOT / "g3" / "sim" / "exemplos" / "drive.c", tmp / "d" / "src" / "drive.c")
        (tmp / "d" / "pedal.json").write_text(json.dumps(dict(
            format=1, id="test.drive", name="Drive", title="DRIVE", pedal="g3", entry="drive_p24", sources=["drive.c"],
            knobs=[dict(name="Gain", max=100, default=50), dict(name="Tone", max=100, default=50),
                   dict(name="Level", max=100, default=70)])), encoding="utf-8")
        f, _ = pedal_pkg.pack(tmp / "d", tmp / "drive.pfpedal")
        alts, sec, info = self.bp.build(self.mem, f, 11)
        self.assertEqual(info["host_name"], "MonoSynth")
        self.assertEqual(len(sec) % 4, 0)
        self.assertTrue(self.bp.LIB_LO <= info["entry"] < self.bp.LIB_LO + info["code"])
        for a in alts:                                           # each "before" is the original firmware
            self.assertEqual(self.mem.raw(int(a["addr"], 16), len(a["before"]) // 2).hex(), a["before"])
        with self.assertRaises(ValueError):
            self.bp.build(self.mem, f, 28)                       # 2 knob records only


if __name__ == "__main__":
    unittest.main()
