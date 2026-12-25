#!/usr/bin/env python3
"""
build_tuner.py - builds the G3 tuner hook (tuner.bin + jump.bin) with TI C6000 CGT.

The app only uses the prebuilt .bin files (g3_tuner.py); this script rebuilds them:
    python build_tuner.py [--cgt C:\\ti\\ti-cgt-c6000_8.3.12]
Outputs, next to this script:
    tuner.bin   the new section at 0xC0105000 (tuner_entry, tuner_pos, tuner_state)
    jump.bin    the 32-byte packet that replaces 0xC0025F80 (branch to tuner_entry)
    tuner.map   the linker map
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
SECTION_ADDR = 0xC0105000
JUMP_ADDR = 0xC0025F80


def elf_sections(data):
    """{name: (addr, bytes)} of the loadable (SHT_PROGBITS) sections of an ELF32 LE file."""
    shoff, = struct.unpack_from("<I", data, 0x20)
    shentsize, shnum, shstrndx = struct.unpack_from("<HHH", data, 0x2E)
    hdr = [struct.unpack_from("<10I", data, shoff + k * shentsize) for k in range(shnum)]
    str_off = hdr[shstrndx][4]
    out = {}
    for name, typ, _flags, addr, off, size, *_ in hdr:
        end = data.index(b"\0", str_off + name)
        nm = data[str_off + name:end].decode()
        if typ == 1 and addr:
            out[nm] = (addr, data[off:off + size])
    return out


def elf_symbols(data, names):
    """{name: value} of the given global symbols (ELF32 LE .symtab)."""
    shoff, = struct.unpack_from("<I", data, 0x20)
    shentsize, shnum, _ = struct.unpack_from("<HHH", data, 0x2E)
    hdr = [struct.unpack_from("<10I", data, shoff + k * shentsize) for k in range(shnum)]
    out = {}
    for _name, typ, _f, _a, off, size, link, _i, _al, entsize in hdr:
        if typ != 2:                                   # SHT_SYMTAB
            continue
        stroff = hdr[link][4]
        for k in range(size // entsize):
            st_name, value = struct.unpack_from("<II", data, off + k * entsize)
            end = data.index(b"\0", stroff + st_name)
            nm = data[stroff + st_name:end].decode()
            if nm in names:
                out[nm] = value
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--cgt", type=Path, default=Path(os.environ.get("C6X_CGT", r"C:\ti\ti-cgt-c6000_8.3.12")))
    a = ap.parse_args()
    cl6x = a.cgt / "bin" / ("cl6x.exe" if os.name == "nt" else "cl6x")
    if not cl6x.exists():
        sys.exit(f"cl6x not found in {a.cgt}")
    work = Path(tempfile.mkdtemp(prefix="g3tuner_"))
    try:
        srcs = [HERE / "tuner.c", HERE / "gauge.c", HERE / "tuner_entry.asm", HERE / "gauge_entry.asm", HERE / "jump.asm"]
        subprocess.run([str(cl6x), "-mv6740", "--abi=eabi", "-o3", "--opt_for_speed=0",
                        "--mem_model:data=far", f"-I{a.cgt / 'include'}", f"-I{HERE}", "-k", "-c", *map(str, srcs)],
                       cwd=work, check=True)
        subprocess.run([str(cl6x), "-z", "tuner.obj", "gauge.obj", "tuner_entry.obj", "gauge_entry.obj", "jump.obj", str(HERE / "link.cmd"),
                        "-o", "tuner.out", "-m", "tuner.map", "--entry_point=tuner_entry"],
                       cwd=work, check=True)
        secs = elf_sections((work / "tuner.out").read_bytes())
        addr, sec = secs[".tuner"]
        jaddr, jump = secs[".tuner_jump"]
        if addr != SECTION_ADDR or jaddr != JUMP_ADDR or len(jump) != 32:
            sys.exit(f"unexpected layout: .tuner {addr:#x}, .tuner_jump {jaddr:#x} ({len(jump)} B)")
        sec += bytes(-len(sec) % 4)
        syms = elf_symbols((work / "tuner.out").read_bytes(), {"tuner_entry", "gauge_entry", "tuner_state"})
        if syms.get("tuner_entry") != SECTION_ADDR or len(syms) != 3:
            sys.exit(f"unexpected symbols: {syms}")
        (HERE / "tuner.json").write_text(json.dumps({k: hex(v) for k, v in sorted(syms.items())}, indent=1) + "\n",
                                         encoding="utf-8")
        (HERE / "tuner.bin").write_bytes(sec)
        (HERE / "jump.bin").write_bytes(jump)
        shutil.copy(work / "tuner.map", HERE / "tuner.map")
        print(f"tuner.bin: {len(sec)} B at {addr:#x}; jump.bin: {len(jump)} B at {jaddr:#x}")
    finally:
        shutil.rmtree(work, ignore_errors=True)


if __name__ == "__main__":
    main()
