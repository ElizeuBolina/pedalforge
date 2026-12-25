#!/usr/bin/env python3
"""
pedal_sim.py - tries a G3 effect on the PC before it goes into an image: the effect's own C code
(the same file the TI compiler builds for the pedal) runs on a WAV, 8 samples per call, with the
knobs and the on/off as the firmware gives them (sim_host.c, sim_mem.h). Optional: the effect's
screen as a PNG (its art, from the firmware's Z-Organ art, like CabIR's).

Needs a C compiler for the PC: Zig (portable, https://ziglang.org; ZIG=path, or zig on the PATH,
or %LOCALAPPDATA%\\Programs\\zig\\zig.exe). The simulator is built 32-bit so the firmware's tables
keep their layout.

What it shows: the sound (WAV), clipping and NaN, the screen. What it does not: the DSP's cost
(the PC's time is printed only to compare versions of the same effect; the pedal's DSP budget
is measured on the pedal, see nam/nam_g3.c NAM_PROBE).

Audio scale: full-scale WAV = +-1.0 in the effect's buffers (as NAM captures expect).

Examples:
    python g3/sim/pedal_sim.py g3/sim/exemplos/drive.c --out drive.wav --knob 0=60 --knob 1=50 --knob 2=100
    python g3/sim/pedal_sim.py g3/cabir/cabir_f14.c --in guitar.wav --out cab.wav --ir V30.wav --knob 3=100 --knob 2=10
    python g3/sim/pedal_sim.py g3/sim/exemplos/drive.c --event 2.0:off --event 3.0:on --event 4.0:knob:0:100
    python g3/sim/pedal_sim.py g3/sim/exemplos/drive.c --tela drive.png --title Drive --labels GAIN,TONE,LEVEL
"""
import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
G3 = HERE.parent
ROOT = G3.parent
for p in (G3 / "nam", G3 / "cabir", G3, ROOT / "loader"):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

FS = 44100
CABIR_NIR_MAX, CABIR_MAGIC = 10, 0xCAB1BA53           # the loader's CabIR build (compile_model.py)
LCD_BG, LCD_INK = (150, 200, 220), (25, 35, 45)


# ---------------------------------------------------------------- compiler
def find_zig():
    for c in (os.environ.get("ZIG"), shutil.which("zig"),
              Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "zig" / "zig.exe"):
        if c and Path(c).is_file():
            return str(c)
    raise SystemExit("Zig not found: install it (https://ziglang.org/download) or set ZIG=path\\zig.exe")


def entry_of(src):
    """The effect's audio routine: the first 'void <name>_p24(void)'."""
    m = re.search(r"^\s*void\s+(\w+_p24)\s*\(\s*void\s*\)", Path(src).read_text(encoding="utf-8", errors="replace"),
                  re.M)
    if not m:
        raise SystemExit(f"{src}: no 'void <name>_p24(void)' routine; give --entry")
    return m.group(1)


def build(effect, entry, defines=(), extra_src=(), includes=(), zig=None, out_dir=None):
    """Compiles sim_host.c + the effect (+ extra sources) into a 32-bit exe; cached by content."""
    zig = zig or find_zig()
    srcs = [HERE / "sim_host.c", Path(effect)] + [Path(x) for x in extra_src]
    flags = ["-target", "x86-windows-gnu", "-O2", "-std=gnu99", "-ffp-contract=off",
             "-Wno-unknown-pragmas", "-Wno-pragma-pack", "-include", str(HERE / "sim_mem.h"),
             "-I", str(HERE), "-I", str(Path(effect).resolve().parent), f"-DSIM_P24={entry}"]
    flags += [x for d in includes for x in ("-I", str(d))] + [f"-D{d}" for d in defines]
    h = hashlib.sha256(json.dumps(flags).encode())
    deps = {Path(s).resolve() for s in srcs + [HERE / "sim_mem.h"]}
    for d in [Path(effect).resolve().parent, *map(Path, includes)]:        # headers the effect may include
        deps |= {p.resolve() for p in Path(d).glob("*") if p.suffix in (".h", ".c", ".inc")}
    for s in sorted(deps):
        h.update(str(s).encode() + Path(s).read_bytes())
    out_dir = Path(out_dir or Path(tempfile.gettempdir()) / "pedalforge_sim")
    out_dir.mkdir(parents=True, exist_ok=True)
    exe = out_dir / f"{Path(effect).stem}-{h.hexdigest()[:12]}.exe"
    if not exe.exists():
        r = subprocess.run([zig, "cc", *flags, *map(str, srcs), "-o", str(exe)], capture_output=True, text=True)
        if r.returncode:
            raise SystemExit(f"build failed:\n{r.stderr}")
        for x in out_dir.glob(exe.stem + ".pdb"):
            x.unlink(missing_ok=True)
    return exe


# ---------------------------------------------------------------- CabIR bank
def cabir_bank(irs, taps, out_dir):
    """bank.c with the IRs as the loader converts them (core.process), for cabir_f14.c."""
    import core
    if len(irs) > CABIR_NIR_MAX:
        raise SystemExit(f"CabIR takes up to {CABIR_NIR_MAX} IRs")
    rows, names, samples = [], [], []
    for path in irs:
        ir = core.IR(path=str(path), lines=core.fit_lines(core.suggested_name(path)), taps=taps)
        r = core.process(ir)
        q = np.asarray(r["q"], dtype=np.int16)
        rows.append((r["scl"], int(np.sum(q, dtype=np.int64)), sum(len(x) for x in samples), len(q)))
        names.append(ir.lines)
        samples.append(q)
    pad = CABIR_NIR_MAX - len(rows)

    def arr(vals, fmt):
        return "{" + ", ".join(fmt(v) for v in list(vals) + [0] * pad) + "}"
    allq = np.concatenate(samples) if samples else np.zeros(8, np.int16)
    name_c = ", ".join("{" + ", ".join(json.dumps(x) for x in lin) + "}" for lin in names) or "{\"\"}"
    c = ['#include "cabir_bank2.h"',
         f"const cabir_bank_t cabir_bank = {{0x{CABIR_MAGIC:X}u, {len(rows)}u, "
         f"{arr([r[0] for r in rows], lambda v: repr(float(np.float32(v))) + 'f')}, "
         f"{arr([r[1] for r in rows], str)}, {arr([r[2] for r in rows], lambda v: f'{v}u')}, "
         f"{arr([r[3] for r in rows], lambda v: f'{v}u')}}};",
         "const short cabir_bank_samples[] = {" + ",".join(map(str, allq.tolist())) + "};",
         f"const char cabir_bank_name[CABIR_NIR_MAX][3][12] = {{{name_c}}};"]
    out = Path(out_dir) / "cabir_bank_sim.c"
    out.write_text("\n".join(c) + "\n", encoding="utf-8")
    return out, [f"CABIR_NIR_MAX={CABIR_NIR_MAX}", f"CABIR_BANK_MAGIC=0x{CABIR_MAGIC:X}u"]


# ---------------------------------------------------------------- audio
def test_signal(seconds=6.0, seed=1):
    """Plucked strings (Karplus-Strong): an E2-A2-D3 riff, then a chord, at about -6 dBFS."""
    rng = np.random.default_rng(seed)
    out = np.zeros(int(seconds * FS))
    notes = [(0.0, 82.41), (0.5, 110.0), (1.0, 146.83), (1.5, 110.0), (2.0, 82.41),
             (3.0, 82.41), (3.0, 123.47), (3.0, 164.81), (3.0, 207.65), (3.0, 329.63)]
    for t0, f in notes:
        n = int(FS / f)
        buf = rng.uniform(-1, 1, n)
        start = int(t0 * FS)
        length = min(len(out) - start, int(2.5 * FS))
        y = np.empty(length)
        for i in range(length):
            y[i] = buf[i % n]
            buf[i % n] = 0.996 * 0.5 * (buf[i % n] + buf[(i + 1) % n])
        out[start:start + length] += y
    return 0.5 * out / (np.max(np.abs(out)) or 1)


def read_input(path, gain_db):
    import core
    if path is None:
        x = test_signal()
        x = np.stack([x, x], axis=1)
    else:
        fs, ch, x = core.read_wav(path)
        if fs != FS:
            from math import gcd
            from scipy.signal import resample_poly
            g = gcd(FS, fs)
            x = resample_poly(x, FS // g, fs // g, axis=0)
        x = x[:, :2] if ch >= 2 else np.repeat(x[:, :1], 2, axis=1)
    x = x * 10 ** (gain_db / 20)
    x = np.concatenate([x, np.zeros((-len(x) % 8, 2))])
    return x.astype(np.float32)


def control_lines(knobs, events):
    """knobs {k: v} at sample 0, events ['t:on', 't:off', 't:knob:k:v'] (t in seconds)."""
    out = [f"0 knob {k} {v}" for k, v in sorted(knobs.items())]
    timed = []
    for e in events:
        p = e.split(":")
        n = int(round(float(p[0]) * FS))
        if p[1] in ("on", "off") and len(p) == 2:
            timed.append((n, f"{n} {p[1]}"))
        elif p[1] == "knob" and len(p) == 4:
            timed.append((n, f"{n} knob {int(p[2])} {int(p[3])}"))
        else:
            raise SystemExit(f"--event {e}: use t:on, t:off or t:knob:k:value")
    return out + [x for _, x in sorted(timed, key=lambda z: z[0])]


def run(exe, x, knobs=None, events=(), work_dir=None):
    """Runs the built simulator on x (float32 [n, 2]). Returns (y, stats)."""
    work_dir = Path(work_dir or tempfile.mkdtemp(prefix="pedal_sim_"))
    fi, fo, fc = work_dir / "in.f32", work_dir / "out.f32", work_dir / "control.txt"
    np.ascontiguousarray(x, dtype="<f4").tofile(fi)
    fc.write_text("\n".join(control_lines(knobs or {}, events)) + "\n", encoding="ascii")
    r = subprocess.run([str(exe), str(fi), str(fo), str(fc)], capture_output=True, text=True)
    if r.returncode:
        raise SystemExit(f"simulator failed ({r.returncode}):\n{r.stderr}")
    stats = json.loads(r.stdout.strip().splitlines()[-1])
    y = np.fromfile(fo, dtype="<f4").reshape(-1, 2)
    return y, stats


# ---------------------------------------------------------------- screen
def screen(title, labels, out_png, updater=None, subtitle=None, scale=4):
    """The effect's art as the pedal shows it (custom_art from the firmware's Z-Organ art)."""
    import core
    from make_art import custom_art
    from PIL import Image
    if updater is None:
        updater = os.environ.get("G3_UPDATER")
    if updater is None:
        cfg = Path(os.environ.get("APPDATA", "")) / "pedalforge" / "app.json"
        if cfg.is_file():
            updater = json.loads(cfg.read_text(encoding="utf-8")).get("updater", {}).get("g3")
    if not updater or not Path(updater).is_file():
        raise SystemExit("--tela needs the Zoom G3 2.10 updater: --updater, G3_UPDATER or PedalForge's settings")
    m = core.Firmware(Path(updater)).mem
    _, p = custom_art(m, title, labels, subtitle=subtitle)
    rgb = np.where(p[..., None] == 1, np.array(LCD_INK, np.uint8), np.array(LCD_BG, np.uint8))
    img = Image.fromarray(rgb.astype(np.uint8)).resize((128 * scale, 64 * scale), Image.NEAREST)
    img.save(out_png)
    return out_png


# ---------------------------------------------------------------- main
def main():
    ap = argparse.ArgumentParser(description="Tries a G3 effect's C code on the PC.")
    ap.add_argument("effect", help="the effect's .c (e.g. g3/sim/exemplos/drive.c or g3/cabir/cabir_f14.c)")
    ap.add_argument("--in", dest="inp", help="input WAV (default: a plucked-string test signal)")
    ap.add_argument("--out", help="output WAV (float 32-bit, 44.1 kHz, stereo)")
    ap.add_argument("--knob", action="append", default=[], help="k=value: raw knob value from the start")
    ap.add_argument("--event", action="append", default=[], help="t:on | t:off | t:knob:k:value (t in seconds)")
    ap.add_argument("--off", action="store_true", help="the effect starts off (bypass)")
    ap.add_argument("--gain-db", type=float, default=0.0, help="input gain in dB")
    ap.add_argument("--ir", action="append", default=[], help="IR .wav for CabIR's bank (up to 10)")
    ap.add_argument("--taps", type=int, default=1024, help="CabIR taps per IR (256, 512, 1024)")
    ap.add_argument("--entry", help="the audio routine (default: the first <name>_p24)")
    ap.add_argument("-D", dest="defines", action="append", default=[], help="extra define for the effect")
    ap.add_argument("--tela", help="PNG of the effect's screen (needs --title)")
    ap.add_argument("--title", help="screen title (up to 66 px: ~5 letters at 2x)")
    ap.add_argument("--subtitle", help="second line under the title (upper case)")
    ap.add_argument("--labels", default="", help="up to 3 knob names on the screen, comma separated")
    ap.add_argument("--updater", help="Zoom G3 2.10 updater (for --tela)")
    a = ap.parse_args()

    if a.tela:
        if not a.title:
            raise SystemExit("--tela needs --title")
        labels = tuple((a.labels.split(",") + ["", "", ""])[:3]) if a.labels else ("", "", "")
        print("tela:", screen(a.title, labels, a.tela, a.updater, a.subtitle))
        if not a.out:
            return

    work = Path(tempfile.mkdtemp(prefix="pedal_sim_"))
    extra, defines, includes = [], list(a.defines), []
    if a.ir or Path(a.effect).name.startswith("cabir"):
        if not a.ir:
            raise SystemExit("CabIR needs at least one --ir")
        bank, d = cabir_bank(a.ir, a.taps, work)
        extra.append(bank)
        defines += d
        includes.append(G3 / "cabir")
    exe = build(a.effect, a.entry or entry_of(a.effect), defines, extra, includes)
    x = read_input(a.inp, a.gain_db)
    knobs = {}
    for kv in a.knob:
        k, v = kv.split("=")
        knobs[int(k)] = int(v)
    events = (["0:off"] if a.off else []) + a.event
    y, st = run(exe, x, knobs, events, work)
    shutil.rmtree(work, ignore_errors=True)
    secs = st["samples"] / FS
    st["audio_seconds"] = round(secs, 3)
    st["pc_realtime_x"] = round(secs / st["seconds_pc"], 1) if st["seconds_pc"] > 0 else None
    print(json.dumps(st))
    if st["not_finite"]:
        print(f"WARNING: {st['not_finite']} calls gave NaN/inf (the pedal would play noise or silence)")
    if st["clipped"]:
        print(f"WARNING: {st['clipped']} samples above full scale (the pedal clips them)")
    if a.out:
        import soundfile as sf
        sf.write(a.out, y, FS, subtype="FLOAT")
        print("saida:", a.out)


if __name__ == "__main__":
    main()
