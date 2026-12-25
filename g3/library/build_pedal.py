#!/usr/bin/env python3
"""
build_pedal.py - a library pedal (.pfpedal, loader/pedal_pkg.py) in place of a Zoom effect of the G3 2.10.

The pedal's C sources are compiled with TI CGT and linked at a fixed address of the FREE_RAM window
(g3_rebuild_image.py), below the 372 MHz hook: code, constants and its static buffers in one new AIS
section, with the display art after them. The host effect's entry gets the setup CabIR got on Bomber
(build_cabir_section.entry_changes, approved on the pedal since F7):
  * OnOff record = Z-Organ's (same handler);
  * descriptor   = Z-Organ's (init 0xC0048D50 and its declared DSP cost), with the pedal's name and
                   p24 -> the pedal's entry;
  * knob records = Z-Organ's first record (Upper, 0..100 knob with the number on screen) with the
                   pedal's name, max and default; the last one flagged (+0x24 bit 0x04);
  * image struct = Z-Organ's (its knob boxes, at most 3) with the art pointer -> the pedal's art.
The host's own code and data stay as they are (nothing calls them any more). Each "before" is read from
the original firmware, so g3_rebuild_image.py refuses any overlap with the other patches.

Any of the 117 entries can be a host, but: Z-Organ (2) is the template, THRU (107) is the empty slot,
and the host must have at least as many knob records as the pedal (the records are contiguous).

Usage (the loader calls build() directly):
    python g3/library/build_pedal.py PEDAL.pfpedal HOST_ID OUT_DIR [--addr C00D9000] [--updater ...]
"""
import argparse
import json
import os
import shutil
import struct
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
G3 = HERE.parent
for _p in (G3, G3 / "cabir", G3.parent / "loader"):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))
from build_cabir import elf_sections, symbol                 # noqa: E402

ID_TABLE = 0xC00D3870                  # .cinit source of the effect table by ID: -> OnOff record
N_IDS = 117
ZORGAN, THRU = 2, 107
ZORGAN_ONOFF = 0xC008ED08
ZORGAN_INIT = 0xC0048D50
IMG_SCAN = (0xC0064000, 0xC006A000)    # the 117 image structs (56 B: ID, 0x40800001, art, xy, boxes, 3 x box)
IMG_TAG = 0x40800001
LIB_LO, LIB_HI = 0xC00D9000, 0xC0100000   # FREE_RAM below the 372 MHz hook (g3_clock372.HOOK_SECTION)
MAX_KNOBS = 6                          # Z-Organ's record count (the descriptor is its)
SECTION_ALLOWED = (".text", ".const", ".switch", ".fardata", ".neardata", ".rodata", ".far", ".bss")


def find_cgt(arg=None):
    """TI C6000 code generation tools: the argument, C6000_CGT, C:\\ti\\ti-cgt-c6000_*, Downloads."""
    cands = [arg, os.environ.get("C6000_CGT")]
    cands += sorted(Path(r"C:\ti").glob("ti-cgt-c6000_*"), reverse=True) if Path(r"C:\ti").is_dir() else []
    cands += [Path.home() / "Downloads" / "ti-cgt-c6000_8.5.0.LTS"]
    for c in cands:
        if c and (Path(c) / "bin" / "cl6x.exe").exists():
            return Path(c)
    return None


def cstr(mem, addr, n=10):
    return mem.raw(addr, n).split(b"\0")[0].decode("ascii", "replace")


def hosts(mem):
    """{ID: dict(name, onoff, knobs, img)} of the 117 effects, read from the firmware and checked."""
    imgs = {}
    for a in range(IMG_SCAN[0], IMG_SCAN[1], 4):
        w = mem.raw(a, 8)
        if len(w) < 8:
            continue
        i, tag = struct.unpack("<II", w)
        if i < N_IDS and tag == IMG_TAG and i not in imgs:
            imgs[i] = a
    out = {}
    for i in range(N_IDS):
        on = mem.u32(ID_TABLE + 4 * i)
        nk = 0
        while nk < 12:
            nk += 1
            if mem.u32(on + 80 + 40 * (nk - 1) + 0x24) & 4:
                break
        out[i] = dict(name=cstr(mem, on + 40, 10), onoff=on, knobs=nk, img=imgs.get(i))
    if len(imgs) != N_IDS or out[ZORGAN]["onoff"] != ZORGAN_ONOFF or out[ZORGAN]["name"] != "Z-Organ":
        raise ValueError("this is not the G3 2.10 firmware (effect table)")
    return out


def host_problem(h, eid, n_knobs):
    """Why effect eid cannot take a pedal with n_knobs knobs (None: it can)."""
    if eid in (ZORGAN, THRU):
        return "Z-Organ is the template" if eid == ZORGAN else "THRU is the empty slot"
    if h[eid]["img"] is None:
        return "no image struct"
    if h[eid]["knobs"] < n_knobs:
        return f"only {h[eid]['knobs']} knob records"
    return None


def display_name(m):
    """The pedal's name in the effect list (7 ASCII characters, as CabIR's)."""
    name = "".join(c for c in str(m.get("short") or m["title"]) if 32 <= ord(c) < 127)[:7]
    if not name:
        raise ValueError("the pedal has no ASCII name for the effect list")
    return name


def compile_link(src, m, addr, limit, cgt, tmp):
    """Compiles the pedal's sources and links them at addr. Returns (bytes from addr, entry)."""
    cl = cgt / "bin" / "cl6x.exe"
    objs = []
    for s in m["sources"]:
        r = subprocess.run([str(cl), "-mv6740", "--abi=eabi", "-o3", "--opt_for_speed=4", "--mem_model:data=far",
                            "--mem_model:const=far", "--c99", f"--include_path={cgt / 'include'}",
                            f"--include_path={src}", *[f"--define={d}" for d in m.get("defines", [])],
                            f"--obj_directory={tmp}", "-c", str(src / s)], capture_output=True, text=True)
        if r.returncode:
            raise ValueError(f"TI compile of {s} failed:\n{(r.stdout + r.stderr)[-2000:]}")
        objs.append(str(tmp / (Path(s).stem + ".obj")))
    cmd = tmp / "link.cmd"
    cmd.write_text(f"MEMORY {{ PEDAL: o = 0x{addr:08X} l = 0x{limit:X} }}\nSECTIONS {{\n"
                   "  .text > PEDAL, align(32)\n  .const > PEDAL, align(8)\n  .switch > PEDAL, align(8)\n"
                   "  .fardata > PEDAL, align(8)\n  .neardata > PEDAL, align(8)\n  .rodata > PEDAL, align(8)\n"
                   "  .far > PEDAL, align(8)\n  .bss > PEDAL, align(8)\n}\n", encoding="ascii")
    out = tmp / "pedal.out"
    r = subprocess.run([str(cl), "-z", *objs, str(cmd), f"--output_file={out}", f"--map_file={tmp / 'pedal.map'}",
                        f"--entry_point={m['entry']}", "--no_demangle", "--warn_sections"],
                       capture_output=True, text=True)       # no RTS library: anything it would need is an error
    if r.returncode:
        raise ValueError(f"TI link failed (the pedal calls something the G3 does not have?):\n{(r.stdout + r.stderr)[-2000:]}")
    data = out.read_bytes()
    secs = elf_sections(data)
    alloc = [s for s in secs if s["flags"] & 2 and s["size"]]
    bad = [s["name"] for s in alloc if not s["name"].startswith(SECTION_ALLOWED)]
    if bad:
        raise ValueError(f"sections the pedal cannot have (no start-up code runs it): {bad}")
    lo = min(s["addr"] for s in alloc)
    end = max(s["addr"] + s["size"] for s in alloc)
    if lo < addr or end > addr + limit:
        raise ValueError(f"pedal linked outside {addr:#x}..{addr + limit:#x}")
    img = bytearray(end - addr + (-(end - addr) % 8))
    for s in alloc:
        if s["type"] != 8:                                     # NOBITS (.far/.bss) stay zero, loaded as zeros
            img[s["addr"] - addr:s["addr"] - addr + s["size"]] = data[s["off"]:s["off"] + s["size"]]
    if any(s["name"].startswith((".neardata", ".bss", ".rodata")) for s in alloc):
        raise ValueError("near data (B14-relative) in the pedal: compile with --mem_model:data=far")
    return bytes(img), symbol(data, secs, m["entry"]), [(s["name"], s["addr"], s["size"]) for s in alloc]


def build(mem, pedal_file, host_id, addr=LIB_LO, cgt=None, limit=None):
    """(alts, section bytes, info) for a pedal in place of effect host_id at addr."""
    import pedal_pkg
    from make_art import custom_art
    m, files = pedal_pkg.read(pedal_file)
    if m.get("pedal") != "g3":
        raise ValueError("not a G3 pedal")
    cgt = find_cgt(cgt)
    if cgt is None:
        raise ValueError("TI C6000 compiler (CGT) not found: install it in C:\\ti or set C6000_CGT")
    h = hosts(mem)
    knobs = m["knobs"]
    if not 1 <= len(knobs) <= MAX_KNOBS:
        raise ValueError(f"the pedal needs 1 to {MAX_KNOBS} knobs")
    why = host_problem(h, host_id, len(knobs)) if host_id in h else "unknown effect"
    if why:
        raise ValueError(f"effect {host_id} cannot take the pedal: {why}")
    limit = limit or (LIB_HI - addr)
    tmp = Path(tempfile.mkdtemp(prefix="pfpedal_build_"))
    try:
        src = tmp / "src"
        for name, data in files.items():
            if name.startswith("src/"):
                p = src / name[4:]
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_bytes(data)
        code, entry, layout = compile_link(src, m, addr, limit, cgt, tmp)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    labels = tuple((k["name"].upper() for k in knobs[:3]))
    labels += ("",) * (3 - len(labels))
    art, _ = custom_art(mem, m["title"], labels, subtitle=m.get("subtitle"))
    art_addr = addr + len(code)
    sec = code + art + bytes(-len(art) % 4)
    if addr + len(sec) > addr + limit:
        raise ValueError(f"the pedal does not fit: {len(sec)} B for {limit} B")

    alts = []
    def alt(a, new, desc):
        alts.append(dict(addr=hex(a), before=mem.raw(a, len(new)).hex(), after=bytes(new).hex(), desc=desc))
    host = h[host_id]
    on, name = host["onoff"], display_name(m)
    zd = mem.raw(ZORGAN_ONOFF + 40, 40)
    if zd[:8] != b"Z-Organ\0" or struct.unpack_from("<I", zd, 0x14)[0] != ZORGAN_INIT:
        raise ValueError("Z-Organ descriptor does not match")
    alt(on, mem.raw(ZORGAN_ONOFF, 40), f"{host['name']}: OnOff record = Z-Organ's")
    d = bytearray(zd)
    d[0:8] = name.encode("ascii").ljust(8, b"\0")
    struct.pack_into("<I", d, 0x18, entry)
    alt(on + 40, d, f"{host['name']}: descriptor = Z-Organ's, name {name}, p24 -> {m['entry']}={entry:#x}")
    base = mem.raw(ZORGAN_ONOFF + 80, 40)
    for i, k in enumerate(knobs):
        r = bytearray(base)
        r[0:8] = k["name"][:7].encode("ascii", "replace").ljust(8, b"\0")
        struct.pack_into("<HHH", r, 0x0A, k["max"], k["default"], k["max"])
        struct.pack_into("<I", r, 0x24, 0x14 if i == len(knobs) - 1 else 0x10)
        alt(on + 80 + 40 * i, r, f"{host['name']}: knob {i} = {k['name']} (0..{k['max']}, default {k['default']})")
    zi = mem.raw(h[ZORGAN]["img"], 56)
    ni = bytearray(zi[4:56])
    struct.pack_into("<I", ni, 4, art_addr)
    struct.pack_into("<I", ni, 12, min(3, len(knobs)))
    alt(host["img"] + 4, ni, f"{host['name']}: image struct = Z-Organ's boxes, art -> {art_addr:#x}")
    info = dict(id=m["id"], name=m["name"], display=name, host=host_id, host_name=host["name"], addr=addr,
                size=len(sec), code=len(code), art=len(art), entry=entry, knobs=[k["name"] for k in knobs],
                layout=[f"{n} {a:#x} {z} B" for n, a, z in layout])
    return alts, sec, info


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("pedal")
    ap.add_argument("host", type=int)
    ap.add_argument("out", type=Path)
    ap.add_argument("--addr", default=f"{LIB_LO:X}")
    ap.add_argument("--updater", default=os.environ.get("G3_UPDATER"))
    ap.add_argument("--cgt")
    a = ap.parse_args()
    import core
    mem = core.Firmware(a.updater).mem
    alts, sec, info = build(mem, a.pedal, a.host, int(a.addr, 16), a.cgt)
    a.out.mkdir(parents=True, exist_ok=True)
    (a.out / "pedal.json").write_text(json.dumps(alts, indent=1), encoding="utf-8")
    (a.out / "pedal.bin").write_bytes(sec)
    print(json.dumps(info, indent=1))
    print(f"g3_rebuild_image.py ... --changes {a.out / 'pedal.json'} --new-section {info['addr']:X}={a.out / 'pedal.bin'}")


if __name__ == "__main__":
    main()
