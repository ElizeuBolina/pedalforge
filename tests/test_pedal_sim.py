"""g3/sim/pedal_sim.py: an effect's C code run on the PC as the G3 runs it (needs Zig)."""
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "g3" / "sim"))
import pedal_sim as ps  # noqa: E402

try:
    ZIG = ps.find_zig()
except SystemExit:
    ZIG = None

FS = ps.FS


@unittest.skipUnless(ZIG, "Zig (C compiler for the PC) not on this machine")
class PedalSimTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp(prefix="pedal_sim_test_"))
        rng = np.random.default_rng(7)
        x = rng.uniform(-0.3, 0.3, (FS // 2, 2)).astype(np.float32)
        cls.x = np.concatenate([x, np.zeros((-len(x) % 8, 2), np.float32)])

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def test_entry_of(self):
        self.assertEqual(ps.entry_of(ROOT / "g3" / "sim" / "exemplos" / "drive.c"), "drive_p24")
        self.assertEqual(ps.entry_of(ROOT / "g3" / "cabir" / "cabir_f14.c"), "cabir_p24")

    def test_control_lines(self):
        lines = ps.control_lines({2: 100, 0: 60}, ["1.0:off", "0.5:knob:1:30"])
        self.assertEqual(lines, ["0 knob 0 60", "0 knob 2 100", "22050 knob 1 30", "44100 off"])

    def test_drive_bypass_and_ramp(self):
        exe = ps.build(ROOT / "g3" / "sim" / "exemplos" / "drive.c", "drive_p24", out_dir=self.tmp)
        y, st = ps.run(exe, self.x, {0: 60, 1: 50, 2: 100}, ["0.2:off"], self.tmp)
        self.assertEqual(st["not_finite"], 0)
        self.assertEqual(st["samples"], len(self.x))
        a = int(0.2 * FS)
        self.assertGreater(np.max(np.abs(y[:a] - self.x[:a])), 0.01)          # on: changes the sound
        b = a + 8 * 90                                                          # after the 16 ms ramp
        np.testing.assert_array_equal(y[b:], self.x[b:])                        # off: the dry signal
        mid = y[a + 8 * 44] - self.x[a + 8 * 44]                                # half way: both
        self.assertGreater(np.max(np.abs(mid)), 0.0)

    def test_cabir_matches_a_plain_convolution(self):
        """CabIR's own C code (cabir_f14.c) = the IR convolved in numpy, to float rounding."""
        import core
        import soundfile as sf
        n = np.arange(2000)
        ir = (np.random.default_rng(3).standard_normal(len(n)) * np.exp(-n / 150.0)).astype(np.float32)
        ir_path = self.tmp / "test_ir.wav"
        sf.write(ir_path, ir, FS, subtype="FLOAT")
        bank, defines = ps.cabir_bank([ir_path], 1024, self.tmp)
        exe = ps.build(ROOT / "g3" / "cabir" / "cabir_f14.c", "cabir_p24", defines, [bank],
                       [ROOT / "g3" / "cabir"], out_dir=self.tmp)
        y, st = ps.run(exe, self.x, {0: 0, 1: 0, 2: 10, 3: 100}, [], self.tmp)
        r = core.process(core.IR(path=str(ir_path), taps=1024))
        h = np.asarray(r["q"], np.float64) * np.float32(r["scl"])
        mono = (self.x[:, 0].astype(np.float64) + self.x[:, 1]) * 0.5
        ref = np.convolve(mono, h)[:len(mono)]
        self.assertLess(np.max(np.abs(y[:, 0] - ref)), 1e-5)
        np.testing.assert_array_equal(y[:, 0], y[:, 1])                         # mono to L and R

    def test_screen_fonts(self):
        """New effects' titles and knob names have glyphs (make_art.custom_art checks them)."""
        sys.path.insert(0, str(ROOT / "g3" / "cabir"))
        import make_art
        for ch in "ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789 -+./":
            self.assertIn(ch, make_art.F35)
        title = {**make_art.F57U, **make_art.F57}
        for ch in "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789":
            self.assertIn(ch, title)
        for g in make_art.F35.values():
            self.assertEqual(len(g), 5)
        for g in make_art.F57.values():
            self.assertEqual(len(g), 7)


if __name__ == "__main__":
    unittest.main()
