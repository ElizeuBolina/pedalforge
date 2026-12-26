#!/usr/bin/env python3
"""
g3_effect_audit.py - double-checks the ranges g3_disable.py cuts out of the G3 2.10 image, with tests wider than
g3_effect_sizes.py's, and lists the code effects share.

For each removable effect (docs/g3_effect_sizes_2.10.json "cuts" and "art_cut"), it looks for anything OUTSIDE the
effect that could still reach a cut range:
  A. calls and branches (every instruction, parallel and predicated included) landing in a cut range;
  B. 32-bit words anywhere in the image (data AND code sections: jump tables can live in .text) whose value falls in
     a cut range, except in the effect's own OnOff/knob records and its descriptor;
  C. addresses built with MVKL/MVKH: any MVKH whose high half matches a cut range paired with ANY MVKL of the same
     register in the 64 instructions before it (no window limit on the pairing distance as in the sizes script);
  D. fall-through: the execute packet right before a cut range is not an unconditional branch/return, so the code
     before could run on into the cut;
  E. AIS boot: FunctionExecute / JumpClose targets inside a cut range.
Each hit is "definite" (A, B in data, E) or "check" (B in code: it may just be an instruction word; C; D).

It also prints, for each effect, the functions it reaches that other effects reach too (shared code: kept in the
image), and the groups of effects that share code.

Writes docs/g3_effect_audit_2.10.json and prints a table.
Usage: python g3/g3_effect_audit.py [--dis g3/work/dis_2.10] [--updater ...]
"""
import argparse
import json
import re
import struct
import sys
from bisect import bisect_left, bisect_right
from collections import defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
for _p in (HERE, HERE / "library", HERE.parent / "loader"):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

from g3_effect_sizes import HEX, MAP, parse_dis   # noqa: E402

OUT = HERE / "docs" / "g3_effect_audit_2.10.json"
# __c6xabi_pop_rts (restores the saved registers and returns to the caller's caller) and its IRAM trampoline
POP_RTS = ("0xc00646e0", "0x11812de0")
SIZES = HERE / "docs" / "g3_effect_sizes_2.10.json"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dis", default=str(HERE / "work" / "dis_2.10"))
    ap.add_argument("--updater", default=r"C:\Projeto\G3_v2.10_Win_E\G3_v2.10_Win_E\SYSTEM version 2.00 or "
                                         r"later\Zoom G3v2 G3X System v2.10 Updater.exe")
    ap.add_argument("--out", default=str(OUT))
    a = ap.parse_args()

    import core
    import build_pedal as bp
    fw = core.Firmware(a.updater)
    mem = fw.mem
    h = bp.hosts(mem)
    sizes = {int(k): v for k, v in json.loads(SIZES.read_text(encoding="utf-8"))["effects"].items()}
    full = parse_dis(a.dis, full=True)
    addrs = [r[0] for r in full]
    code_secs = [(addr, addr + len(d)) for _, addr, d in mem.secs if addr < 0xC0064DC0]
    in_code = lambda x: any(lo <= x < hi for lo, hi in code_secs)          # noqa: E731

    # every cut range -> owner
    ranges = []
    for i, s in sizes.items():
        for lo, hi in s.get("cuts", []):
            ranges.append((int(lo, 16), int(hi, 16), i, "code"))
        if s.get("art_cut"):
            ranges.append((int(s["art_cut"][0], 16), int(s["art_cut"][1], 16), i, "art"))
    ranges.sort()
    starts = [r[0] for r in ranges]

    def owner(x):
        k = bisect_right(starts, x) - 1
        if k >= 0 and x < ranges[k][1]:
            return ranges[k]
        return None

    own_cut = lambda i, x: (lambda r: r is not None and r[2] == i)(owner(x))   # noqa: E731

    # the effect's own records and descriptor (where pointers into its code are expected)
    own_area = {}
    for i in sizes:
        if i not in h:
            continue
        on, nk = h[i]["onoff"], h[i]["knobs"]
        areas = [(on, on + 80 + 40 * nk)]
        if h[i]["img"]:
            areas.append((h[i]["img"], h[i]["img"] + 56))
        for at in range(on, on + 80 + 40 * nk, 4):
            v = mem.u32(at)
            if 0xC0064DC0 <= v < 0xC0110000 and not on <= v < on + 80 + 40 * nk:
                areas.append((v, v + 64))
        own_area[i] = areas

    # the effect's exclusive functions (sizes "funcs": "0xADDR+LEN"): a reference from inside them is the effect's
    # own (the head or tail of a function the 32-byte trimming or the return search left in the image)
    funcs = {i: [(int(x.split("+")[0], 16), int(x.split("+")[0], 16) + int(x.split("+")[1])) for x in s.get("funcs", [])]
             for i, s in sizes.items()}
    inside_own = lambda i, x: any(lo <= x < hi for lo, hi in funcs.get(i, []))   # noqa: E731

    hits = defaultdict(list)                          # effect -> [(kind, level, text)]

    def hit(i, kind, level, text, src=None):
        if src is not None and not in_code(src):     # "code" disassembled out of a data section: not code
            return
        if src is not None and inside_own(i, src):
            level = "own"
        if len(hits[i]) < 400:
            hits[i].append((kind, level, text))

    # A. branches and calls
    for addr, op, args, _par, _pred in full:
        base = op.split(".")[0]
        if base in ("CALLP", "B", "BNOP", "CALLNOP", "CALL", "CALLRET"):
            m = HEX.search(args)
            if not m:
                continue
            to = int(m[1], 16)
            r = owner(to)
            if r and r[3] == "code" and not own_cut(r[2], addr):
                hit(r[2], "A", "definite", f"{op} at {addr:#x} -> {to:#x}", src=addr)

    # B. words anywhere
    for _, base, d in mem.secs:
        is_code = base < 0xC0064DC0
        for off in range(0, len(d) - 3, 4):
            v = struct.unpack_from("<I", d, off)[0]
            r = owner(v)
            if not r:
                continue
            at = base + off
            i = r[2]
            if own_cut(i, at) or any(lo <= at < hi for lo, hi in own_area.get(i, [])):
                continue
            if is_code and inside_own(i, at):
                continue
            hit(i, "B", "check" if is_code else "definite",
                f"word {v:#x} at {at:#x} ({'code' if is_code else 'data'} section)")

    # C. MVKL/MVKH pairs, wide
    for k, (addr, op, args, _par, _pred) in enumerate(full):
        if op.split(".")[0] != "MVKH":
            continue
        m = re.match(r"\s*(0x[0-9a-f]+),\s*([AB]\d+)", args)
        if not m:
            continue
        hi16, reg = int(m[1], 16) & 0xFFFF0000, m[2]
        if not any(lo <= (hi16 | 0xFFFF) and hi16 < hi_ for lo, hi_, _i, _k in ranges):
            continue
        for j in range(k - 1, max(-1, k - 65), -1):      # the nearest MVK/MVKL of the register, however far
            a2, op2, args2 = full[j][:3]
            if op2.split(".")[0] in ("MVK", "MVKL"):
                m2 = re.match(r"\s*(-?0x[0-9a-f]+|-?\d+),\s*([AB]\d+)", args2)
                if m2 and m2[2] == reg:
                    v = hi16 | (int(m2[1], 0) & 0xFFFF)
                    r = owner(v)
                    if r and not own_cut(r[2], addr) and reg != "B3":
                        hit(r[2], "C", "check", f"MVKL/MVKH {reg}={v:#x} at {a2:#x}/{addr:#x}", src=addr)
                    break

    # D. fall-through into a cut start
    for lo, hi_, i, kind in ranges:
        if kind != "code":
            continue
        k = bisect_left(addrs, lo) - 1
        prev = None                                   # the last real instruction before lo
        while k >= 0 and addrs[k] >= lo - 64:
            _a, op, args, _par, pred = full[k]
            if not op.startswith(("NOP", ".FPHEAD", ".WORD")):
                prev = full[k]
                break
            k -= 1
        if prev is None:
            continue
        if own_cut(i, prev[0]):
            continue
        # a branch within the last 6 packets ends the flow (delay slots)
        ended = False
        for j in range(max(0, k - 12), k + 1):
            _a, op, args, _par, pred = full[j]
            if op.split(".")[0] in ("B", "BNOP", "CALLRET") and not pred:
                ended = True
            if op.split(".")[0] in ("B", "BNOP") and args.strip().startswith("B3") and all(
                    full[x][1].startswith(("NOP", ".FPHEAD")) or full[x][0] - _a < 24 for x in range(j + 1, k + 1)):
                ended = True                          # a predicated return whose delay slots end the function
            if op.split(".")[0] == "CALLP" and any(x in args for x in POP_RTS) and not pred:
                ended = True                          # the compiler's "restore and return": it does not come back
        if not ended:
            hit(i, "D", "check", f"code at {prev[0]:#x} ({prev[1]} {prev[2].strip()}) may run on into {lo:#x}",
                src=prev[0])

    # E. AIS boot targets
    blob = fw.blob if hasattr(fw, "blob") else None
    if blob:
        p = 4
        while p + 8 <= len(blob):
            opc = struct.unpack_from("<I", blob, p)[0]
            if opc == 0x58535901:
                size = struct.unpack_from("<I", blob, p + 8)[0]
                p += 12 + ((size + 3) & ~3)
            elif opc == 0x5853590D:
                n = struct.unpack_from("<I", blob, p + 4)[0] >> 16
                for w in struct.unpack_from(f"<{n}I", blob, p + 8):
                    r = owner(w)
                    if r:
                        hit(r[2], "E", "definite", f"AIS FunctionExecute argument {w:#x}")
                p += 8 + 4 * n
            elif opc == 0x58535907:
                p += 20
            elif opc == 0x58535906:
                w = struct.unpack_from("<I", blob, p + 4)[0]
                r = owner(w)
                if r:
                    hit(r[2], "E", "definite", f"AIS JumpClose entry {w:#x}")
                break
            else:
                p += 4

    # shared code: functions each effect reaches that are not its alone (from the sizes file's funcs + map roots)
    effects = {}
    for line in MAP.read_text(encoding="utf-8").splitlines():
        m = re.match(r"\| (\d+) \| ([^|]+?) \| (0x[0-9a-f]+) \| (0x[0-9a-f]+) \|", line)
        if m:
            effects[int(m[1])] = dict(name=m[2].strip(), roots=(int(m[3], 16), int(m[4], 16)))
    by_root = defaultdict(set)                     # init/p24 routine -> effects using it
    for i, e in effects.items():
        for r in e["roots"]:
            by_root[r].add(i)
    shared = defaultdict(set)
    for r, ids in by_root.items():
        if len(ids) > 1:
            for i in ids:
                shared[i] |= ids - {i}

    result = {}
    print(f"{'ID':>3} {'efeito':<10} {'libera':>7}  {'definite':>8} {'check':>6}  compartilha rotina com")
    for i, s in sorted(sizes.items()):
        hits[i] = [x for x in hits[i] if x[1] != "own"]
        defi = [x for x in hits[i] if x[1] == "definite"]
        chk = [x for x in hits[i] if x[1] == "check"]
        status = "PERIGO" if defi else ("conferir" if chk else "ok")
        if not s.get("free"):
            status = "nada a cortar"
        names = ", ".join(effects[j]["name"] for j in sorted(shared.get(i, ())) if j in effects)
        result[i] = dict(name=s["name"], free=s.get("free", 0), status=status, shares_with=sorted(shared.get(i, ())),
                         hits=[f"{k} {lv}: {txt}" for k, lv, txt in hits[i]])
        print(f"{i:3d} {s['name']:<10} {s.get('free', 0):7d}  {len(defi):8d} {len(chk):6d}  {status:<13} {names}")
    Path(a.out).write_text(json.dumps({"effects": result}, indent=1, ensure_ascii=False), encoding="utf-8")


if __name__ == "__main__":
    main()
