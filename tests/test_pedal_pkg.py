"""Pedal files (.pfpedal): packing, checks on import, the library folder."""
import json
import shutil
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "loader"))
import pedal_pkg as pp  # noqa: E402

DRIVE = ROOT / "g3" / "sim" / "exemplos" / "drive.c"


def manifest(**kw):
    m = dict(format=1, id="test.drive", name="Drive", title="DRIVE", pedal="g3", entry="drive_p24",
             sources=["drive.c"], knobs=[dict(name="Gain", max=100, default=50)])
    m.update(kw)
    return m


class PedalPkg(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        folder = self.tmp / "drive"
        (folder / "src").mkdir(parents=True)
        shutil.copy(DRIVE, folder / "src" / "drive.c")
        (folder / "pedal.json").write_text(json.dumps(manifest()), encoding="utf-8")
        (folder / "NOTICE.txt").write_text("test", encoding="utf-8")
        self.folder = folder

    def zip_with(self, files):
        p = self.tmp / "x.pfpedal"
        with zipfile.ZipFile(p, "w") as z:
            for name, data in files.items():
                z.writestr(name, data)
        return p

    def test_pack_read_install(self):
        out, m = pp.pack(self.folder, self.tmp / "drive.pfpedal")
        m2, files = pp.read(out)
        self.assertEqual(m2["id"], "test.drive")
        self.assertEqual(set(files), {"pedal.json", "src/drive.c", "NOTICE.txt", "README.md"})
        base = self.tmp / "cfg"
        m3, dest, replaced = pp.install(out, base)
        self.assertFalse(replaced)
        self.assertEqual(dest.name, "test.drive.pfpedal")
        self.assertTrue(pp.install(out, base)[2])                   # the same id again replaces it
        self.assertEqual([x["id"] for x, _ in pp.listing(base)], ["test.drive"])

    def test_rejects_unsafe_paths(self):
        for bad in ("../evil.c", "/abs.c", "src/../../x.c", "C:/x.c"):
            p = self.zip_with({"pedal.json": json.dumps(manifest()), "src/drive.c": "x", bad: "x"})
            with self.assertRaises(pp.PedalError, msg=bad):
                pp.read(p)

    def test_rejects_bad_manifests(self):
        cases = [manifest(format=2), manifest(id="../x"), manifest(pedal="g5"), manifest(entry="x; y"),
                 manifest(sources=["missing.c"]), manifest(knobs=[dict(name="K", max=100, default=0)] * 9),
                 manifest(knobs=[dict(name="K", max=100, default=101)]), manifest(defines=["A=1;rm"])]
        for m in cases:
            p = self.zip_with({"pedal.json": json.dumps(m), "src/drive.c": "x"})
            with self.assertRaises(pp.PedalError, msg=str(m)):
                pp.read(p)
        with self.assertRaises(pp.PedalError):
            pp.read(self.zip_with({"src/drive.c": "x"}))
        junk = self.tmp / "junk.pfpedal"
        junk.write_bytes(b"not a zip")
        with self.assertRaises(pp.PedalError):
            pp.read(junk)

    def test_listing_skips_broken_files(self):
        base = self.tmp / "cfg"
        pp.install(pp.pack(self.folder, self.tmp / "drive.pfpedal")[0], base)
        (pp.library_dir(base) / "broken.pfpedal").write_bytes(b"x")
        self.assertEqual(len(pp.listing(base)), 1)


if __name__ == "__main__":
    unittest.main()
