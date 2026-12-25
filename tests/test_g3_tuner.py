"""G3 steadier tuner: g3/g3_tuner.py (branch packet, new section) and its place in core.generate."""
import os
import shutil
import struct
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
for p in ("g3/nam", "g3/cabir", "g3", "loader"):
    sys.path.insert(0, str(ROOT / p))

import g3_tuner as tu  # noqa: E402
import g3_clock372 as ck  # noqa: E402
from g3_map_effects import Mem  # noqa: E402

UPDATER = Path(os.environ.get("G3_UPDATER", ""))
IRS = ROOT.parent / "IRs"


class TunerUnitTest(unittest.TestCase):
    def test_layout(self):
        self.assertEqual(len(tu.JUMP_BIN), 32)
        self.assertEqual(struct.unpack_from("<I", tu.JUMP_BIN)[0], tu.branch_word(tu.JUMP_ADDR, tu.SECTION))
        self.assertEqual(tu.branch_word(0xC0025F80, 0xC0105000), 0x01BE1010)       # dis6x: B.S1 0xc0105000
        self.assertEqual(tu.SECTION_BIN[:4], bytes.fromhex("4f8046d1"))            # tuner_entry: MV B0,B4 || ...
        self.assertIn(struct.pack("<I", 0x314E5554), tu.SECTION_BIN)               # state block "TUN1"
        self.assertTrue(ck.HOOK_SECTION + 11000 <= tu.SECTION)                       # padded 372 MHz hook stays below
        self.assertTrue(tu.SECTION + 10952 < 0xC0108000)                             # padded tuner below NAM/CabIR
        self.assertEqual(tu.SECTION % 32, 0)
        self.assertEqual(tu.callp_word(0xC0025FF0, 0xC00649C0), 0x107D3C12)          # Zoom's own CALLP
        self.assertEqual(tu.SYMS["tuner_entry"], tu.SECTION)
        g = tu.SYMS["gauge_entry"] - tu.SECTION
        self.assertEqual(tu.SECTION_BIN[g:g + 4], bytes.fromhex("52d4ff07"))         # ADDK -88,B15

    def test_changes_check_the_firmware(self):
        class Fake:
            def __init__(self, data):
                self.data = data

            def raw(self, addr, n):
                return self.data if addr == tu.JUMP_ADDR else tu.GAUGE_BEFORE if addr == tu.GAUGE_ADDR else bytes(n)
        alts = tu.changes(Fake(tu.JUMP_BEFORE))
        self.assertEqual(alts[0]["after"], tu.JUMP_BIN.hex())
        self.assertEqual(alts[1]["after"], "124ce111")                                # CALLP.S2 0xc0105040,B3
        with self.assertRaises(ValueError):
            tu.changes(Fake(bytes(32)))
        with self.assertRaises(ValueError):
            tu.plan(Fake(tu.JUMP_BEFORE), tu.SECTION_COST - 1)

    def test_defaults(self):
        sys.path.insert(0, str(ROOT / "app"))
        import settings
        self.assertIs(settings.DEFAULTS["g3_tuner"], False)


@unittest.skipUnless(UPDATER.is_file() and (IRS / "RECT-V30-1.wav").exists(), "Zoom updater (G3_UPDATER) or IRs not here")
class TunerImageTest(unittest.TestCase):
    def test_cabir_boost_tuner(self):
        import core
        fw = core.Firmware(UPDATER)
        project = core.Project(irs=[core.IR(path=str(IRS / "RECT-V30-1.wav"), lines=["RECT", "V30", "1"])])
        out = Path(tempfile.mkdtemp(prefix="g3_tuner_"))
        try:
            path = core.generate(fw, project, out, log=lambda *_: None, boost=True, tuner=True)
            mem = Mem.from_ais(path.read_bytes())
            self.assertEqual(mem.raw(tu.JUMP_ADDR, 32), tu.JUMP_BIN)
            self.assertEqual(mem.raw(tu.SECTION, len(tu.SECTION_BIN)), tu.SECTION_BIN)
            self.assertEqual(mem.raw(ck.HOOK_SECTION, len(ck.HOOK)), ck.HOOK)
        finally:
            shutil.rmtree(out, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
