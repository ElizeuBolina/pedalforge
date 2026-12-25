"""g3_rhythm.py: the G3 without the rhythm's drum sounds (metronome kept as a click)."""
import os
import struct
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
for p in ("g3/nam", "g3/cabir", "g3", "loader"):
    sys.path.insert(0, str(ROOT / p))

import g3_rhythm as rh  # noqa: E402


class Fake:
    def __init__(self, table):
        self.table = table

    def raw(self, addr, n):
        if addr == rh.CINIT:
            return rh.CINIT_HEAD
        k = (addr - rh.CINIT - 20) // 24
        return self.table[k]


class TestRhythm(unittest.TestCase):
    def test_layout(self):
        self.assertEqual(sum(2 * n for _, n in rh.SOUNDS), rh.SEC17_SIZE - 2)     # 5 sounds fill section 17
        self.assertEqual(rh.SOUNDS[0][0], rh.SEC17)
        for (a, n), (b, _) in zip(rh.SOUNDS, rh.SOUNDS[1:]):
            self.assertEqual(a + 2 * n, b)
        self.assertEqual(rh.CLICK_BYTES % 4, 0)
        self.assertEqual(rh.FREED, 87404)
        self.assertEqual(rh.CABIR_LIMIT, 0x8000)

    def test_changes(self):
        orig = [struct.pack("<II", a, n) for a, n in rh.SOUNDS]
        alts = rh.changes(Fake(orig))
        self.assertEqual(len(alts), 5)
        for k, alt in enumerate(alts):
            self.assertEqual(int(alt["addr"], 16), rh.CINIT + 20 + 24 * k)
            self.assertEqual(alt["before"], orig[k].hex())
            self.assertEqual(bytes.fromhex(alt["after"]), struct.pack("<II", rh.SEC17, 0x568))
        bad = list(orig)
        bad[2] = bytes(8)
        with self.assertRaises(ValueError):
            rh.changes(Fake(bad))

    def test_defaults_off(self):
        """Both G3 options start off: in the app's settings and in core's generate / generate_nam."""
        import inspect
        sys.path.insert(0, str(ROOT / "app"))
        import core
        import settings
        self.assertIs(settings.DEFAULTS["g3_tuner"], False)
        self.assertIs(settings.DEFAULTS["g3_no_rhythm"], False)
        for fn in (core.generate, core.generate_nam):
            params = inspect.signature(fn).parameters
            self.assertIs(params["tuner"].default, False)
            self.assertIs(params["rhythm"].default, False)

    @unittest.skipUnless(os.environ.get("G3_UPDATER"), "needs G3_UPDATER (the official 2.10 updater)")
    def test_firmware(self):
        import core
        fw = core.Firmware(Path(os.environ["G3_UPDATER"]))
        self.assertEqual(len(rh.changes(fw.mem)), 5)
        sec = next(d for _, a, d in fw.mem.secs if a == rh.SEC17)
        self.assertEqual(len(sec), rh.SEC17_SIZE)
        self.assertEqual(rh.click_section(fw.mem), sec[-2 - rh.CLICK_BYTES:-2])


if __name__ == "__main__":
    unittest.main()
