#!/usr/bin/env python3
"""
g3_effect_sizes.py - how much of the G3 2.10 image belongs to each effect alone.

Reads the disassembly (g3/work/dis_2.10, from the official updater) and the firmware, and estimates, for each
of the 117 effects, the code that only that effect uses: what would leave the image if the effect were
taken out. Code shared with other effects (the Chorus audio routine also plays StereoCho and Vibrato) or
with the rest of the firmware is not counted, so this is a lower bound.

How:
  * functions: their entries are CALLP targets, code addresses loaded with MVK/MVKH (not into B3: those are
    return addresses) and code addresses stored as data words; each function runs to the next entry;
  * references: calls, branches and loaded addresses inside a function, and data words, give edges
    "who refers to what" (a reference lands in the function that contains it);
  * an effect's roots are its init and audio routines (the effects map) and the code pointers in its OnOff
    and knob records (handlers);
  * a function is the effect's alone when every reference to it comes from the effect's records or from
    functions that are the effect's alone (fixpoint, starting from the roots).
Also counted: the effect's display art when no other effect points to the same one (compressed: the gap to
the next art, at most 1024 B). Not counted: data tables (an amp's or drive's model shares the engine's code
and its coefficients live in tables indexed by ID), so amps and drives show little more than their art.

Writes g3/docs/g3_effect_sizes_2.10.json: {"effects": {ID: {"name", "code", "art", "total", "funcs"}}}.

Usage: python g3/g3_effect_sizes.py [--dis g3/work/dis_2.10] [--updater ...]
"""
import argparse
import json
import re
import struct
import sys
from bisect import bisect_right
from collections import defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
for _p in (HERE, HERE / "library", HERE.parent / "loader"):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

OUT = HERE / "docs" / "g3_effect_sizes_2.10.json"
MAP = HERE / "docs" / "g3_effects_map_2.10.md"
INS = re.compile(r"^([0-9a-f]{8})\s+[0-9a-f]{4,8}\s+(\|\|\s+)?(\[\s*!?\s*[AB]\d+\]\s+)?(\S+)\s*(.*)$")
HEX = re.compile(r"0x([0-9a-f]+)")
ART_BYTES = 1024                     # a 128x64 1-bit screen (the image struct's art)


def parse_dis(folder, full=False):
    """[(addr, op, args)] of every code section's disassembly, sorted (instructions in parallel, "||", and
    predicated ones included). full: [(addr, op, args, parallel, predicated)]."""
    out = []
    for f in sorted(Path(folder).glob("sec*.dis")):
        for line in f.read_text(encoding="latin-1").splitlines():
            m = INS.match(line)
            if m:
                row = (int(m[1], 16), m[4].upper(), m[5])
                out.append(row + (bool(m[2]), bool(m[3])) if full else row)
    out.sort()
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dis", default=str(HERE / "work" / "dis_2.10"))
    ap.add_argument("--updater", default=r"C:\Projeto\G3_v2.10_Win_E\G3_v2.10_Win_E\SYSTEM version 2.00 or "
                                         r"later\Zoom G3v2 G3X System v2.10 Updater.exe")
    ap.add_argument("--out", default=str(OUT))
    a = ap.parse_args()

    import core
    import build_pedal as bp
    mem = core.Firmware(a.updater).mem
    full = parse_dis(a.dis, full=True)
    ins = [r[:3] for r in full]
    code_secs = [(addr, addr + len(d)) for i, addr, d in mem.secs if addr < 0xC0064DC0]   # .text sections
    in_code = lambda x: any(lo <= x < hi for lo, hi in code_secs)                        # noqa: E731

    # ---- references from code: (from address, to address, kind)
    refs = []
    last_lo = {}                                         # register -> (addr, low 16 bits) of the last MVK/MVKL
    for addr, op, args in ins:
        base = op.split(".")[0]
        if base in ("CALLP", "B", "BNOP", "CALLNOP", "CALL", "CALLRET"):
            m = HEX.search(args)
            if m and in_code(int(m[1], 16)):
                refs.append((addr, int(m[1], 16), "call" if base.startswith("CALL") else "branch"))
        elif base in ("MVK", "MVKL"):
            m = re.match(r"\s*(-?0x[0-9a-f]+|-?\d+),\s*([AB]\d+)", args)
            if m:
                last_lo[m[2]] = (addr, int(m[1], 0) & 0xFFFF)
        elif base == "MVKH":
            m = re.match(r"\s*(0x[0-9a-f]+),\s*([AB]\d+)", args)
            if m and m[2] in last_lo and addr - last_lo[m[2]][0] < 0x80:
                val = (int(m[1], 16) & 0xFFFF0000) | last_lo[m[2]][1]
                if in_code(val) and m[2] != "B3":
                    refs.append((addr, val, "addr"))
                elif val >= 0x11800000:
                    refs.append((addr, val, "data"))

    # ---- data words that point to code
    data_refs = []
    for idx, base, d in mem.secs:
        if base < 0xC0064DC0 and base != 0x118193E8:     # code sections (and a 16-byte stub) hold no pointers
            continue
        for off in range(0, len(d) - 3, 4):
            v = struct.unpack_from("<I", d, off)[0]
            if in_code(v):
                data_refs.append((base + off, v))

    # ---- functions
    effects = {}
    for line in MAP.read_text(encoding="utf-8").splitlines():
        m = re.match(r"\| (\d+) \| ([^|]+?) \| (0x[0-9a-f]+) \| (0x[0-9a-f]+) \|", line)
        if m:
            effects[int(m[1])] = dict(name=m[2].strip(), roots={int(m[3], 16), int(m[4], 16)})
    h = bp.hosts(mem)
    entries = {t for _, t, k in refs if k in ("call", "addr")} | {v for _, v in data_refs}
    for e in effects.values():
        entries |= e["roots"]
    entries |= {lo for lo, _ in code_secs}
    starts = sorted(x for x in entries if in_code(x))
    ends = {}
    for i, s in enumerate(starts):
        sec_end = next(hi for lo, hi in code_secs if lo <= s < hi)
        nxt = starts[i + 1] if i + 1 < len(starts) else sec_end
        ends[s] = min(nxt, sec_end)

    def func_of(x):
        i = bisect_right(starts, x) - 1
        return starts[i] if i >= 0 and x < ends[starts[i]] else None

    referrers = defaultdict(set)                         # function -> set of ("f", func) / ("d", data addr)
    for frm, to, _k in refs:
        f, g = func_of(frm), func_of(to)
        if f is not None and g is not None and f != g:
            referrers[g].add(("f", f))
    for at, v in data_refs:
        g = func_of(v)
        if g is not None:
            referrers[g].add(("d", at))

    # ---- each effect's records (OnOff + knob records) and the code pointers in them
    for i, e in effects.items():
        on, nk = h[i]["onoff"], h[i]["knobs"]
        e["records"] = (on, on + 80 + 40 * nk)
        for at in range(on, on + 80 + 40 * nk, 4):
            v = mem.u32(at)
            if in_code(v):
                e["roots"].add(v)
        e["roots"] = {func_of(r) for r in e["roots"] if func_of(r) is not None}
    # the descriptor (init, p24) the OnOff record points to: data refs from it count as the effect's too
    desc_of = {}
    for i, e in effects.items():
        lo, hi = e["records"]
        for at in range(lo, hi, 4):
            v = mem.u32(at)
            if 0xC0064DC0 <= v < 0xC0110000 and v not in range(lo, hi):
                desc_of.setdefault(i, []).append((v, v + 64))

    def own_data(i, at):
        lo, hi = effects[i]["records"]
        if lo <= at < hi:
            return True
        return any(a <= at < b for a, b in desc_of.get(i, []))

    # display arts are compressed and stored one after another: an art's size is the gap to the next one,
    # capped at the raw screen (a larger gap holds other data too)
    art_ptrs = sorted({mem.u32(h[i]["img"] + 8) for i in h if h[i]["img"]})
    art_size = {p: min(ART_BYTES, (art_ptrs[k + 1] - p) if k + 1 < len(art_ptrs) else ART_BYTES)
                for k, p in enumerate(art_ptrs)}

    # ---- what can be cut out of the image safely, per function
    from bisect import bisect_left
    addrs = [r[0] for r in full]
    branch_in = defaultdict(set)                          # function -> branch targets inside it
    for frm, to, k in refs:
        f, g = func_of(frm), func_of(to)
        if f is not None and f == g:
            branch_in[f].add(to)

    def is_nop(op, args):
        return op.startswith((".FPHEAD", "NOP", ".WORD")) or (op == "ZERO" and False)

    def cut_end(f):
        """Where f's cut must stop: the first code after an unconditional return that nothing inside f
        branches to (code reached some other way: another function, not detected), else f's end."""
        k = bisect_left(addrs, f)
        end = ends[f]
        skip = 0                                          # execute packets still in a branch's delay slots
        after_ret = False
        while k < len(full) and full[k][0] < end:
            addr, op, args, par, pred = full[k]
            if not par and skip:                          # a new execute packet
                skip -= 1
                if op.startswith("NOP"):
                    m = re.match(r"\s*(\d+)", args)
                    skip = max(0, skip - (int(m[1]) - 1 if m else 0))
                k += 1
                continue
            base = op.split(".")[0]
            if after_ret and not par and not is_nop(op, args):
                if addr not in branch_in[f]:
                    return addr
                after_ret = False
            if base in ("B", "BNOP") and args.split(",")[0].strip() == "B3" and not pred:
                after_ret = True
                if base == "B":
                    skip = 5
                else:
                    m = re.match(r"\s*B3\s*,\s*(\d+)", args)
                    skip = 0 if m else 5
            k += 1
        return end

    def cuts_of(funcs):
        """[[start, end)] of funcs, whole 32-byte fetch packets, adjacent ones merged."""
        spans = sorted((g, cut_end(g)) for g in funcs)
        merged = []
        for s, e in spans:
            if merged and s <= merged[-1][1] and ends.get(merged[-1][2]) == s and merged[-1][1] == ends[merged[-1][2]]:
                merged[-1][1], merged[-1][2] = e, s
            else:
                merged.append([s, e, s])
        out = []
        for s, e, _ in merged:
            s32, e32 = (s + 31) & ~31, e & ~31
            if e32 - s32 >= 64:                            # a cut costs a 12-byte SectionLoad header
                out.append([s32, e32])
        return out

    from g3_disable import _art_cut
    result = {}
    for i, e in sorted(effects.items()):
        mine = set(e["roots"])
        changed = True
        while changed:                                   # grow: functions only this effect's code refers to
            changed = False
            for frm, to, _k in refs:
                f, g = func_of(frm), func_of(to)
                if f in mine and g is not None and g not in mine:
                    mine.add(g)
                    changed = True
        alone = set(mine)
        changed = True
        while changed:                                   # shrink: drop what anything outside refers to
            changed = False
            for g in list(alone):
                for kind, who in referrers[g]:
                    ok = who in alone if kind == "f" else own_data(i, who)
                    if not ok:
                        alone.discard(g)
                        changed = True
                        break
        code = sum(ends[g] - g for g in alone)
        art_ptr = mem.u32(h[i]["img"] + 8) if h[i]["img"] else None
        shared_art = art_ptr is None or sum(1 for j in h if h[j]["img"] and mem.u32(h[j]["img"] + 8) == art_ptr) > 1
        art = 0 if shared_art else art_size[art_ptr]
        cuts = cuts_of(alone) if i not in (2, 107) else []         # Z-Organ is every replacement's template
        art_cut = _art_cut(mem, h, i) if i not in (2, 107) else None
        free = sum(b - a_ for a_, b in cuts + ([art_cut] if art_cut else [])) - 12 * (len(cuts) + bool(art_cut))
        result[i] = dict(name=e["name"], code=code, art=art, total=code + art, free=max(0, free),
                         cuts=[[f"{a_:#x}", f"{b:#x}"] for a_, b in cuts],
                         art_cut=[f"{art_cut[0]:#x}", f"{art_cut[1]:#x}"] if art_cut else None,
                         funcs=[f"{g:#x}+{ends[g] - g}" for g in sorted(alone)])
        print(f"{i:3d} {e['name']:<10} code {code:6d}  art {art:5d}  funcs {len(alone):2d}  cut {free:6d} in {len(cuts)}")
    total = sum(r["total"] for r in result.values())
    print(f"total {total} B ({total / 1024:.1f} KB) of effects' own code and art")
    Path(a.out).write_text(json.dumps({"_about": __doc__.strip().splitlines()[2], "effects": result}, indent=1),
                           encoding="utf-8")


if __name__ == "__main__":
    main()
