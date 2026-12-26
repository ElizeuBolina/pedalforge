#!/usr/bin/env python3
"""
g3_disable.py - removes stock effects from a Zoom G3 (2.10) image to free flash for new sections
(CabIR, NAM, library pedals). EXPERIMENTAL: not yet tested on a pedal.

For each disabled effect ID:
  * its OnOff record and descriptor become THRU's (OnOff handler 0xC0063780, init 0xC006378C,
    p24 0xC0062B60: the dry signal with THRU's gain, DSP cost 0, no knobs: the descriptor carries the
    "last record" flag), with the name given (default "Vazio");
  * its image struct becomes THRU's (THRU's art, no knob boxes);
  * its own code (docs/g3_effect_sizes_2.10.json, "cuts": whole fetch packets of functions nothing
    but the effect refers to) and its own display art leave the image: g3_rebuild_image.py --cut
    splits the SectionLoad around each range, so the flash they took goes to the new sections.
    The RAM under a cut range keeps whatever was there at boot: nothing runs it, nothing reads it.

Not disabled: Z-Organ (2, every replacement's template), THRU (107), and the effects other parts of
the image use (the caller passes them as `taken`).
An art is cut only when its compressed length is exact (decoded up to the next art) and the image
struct is the only word in the firmware that points at it.
"""
import json
import struct
from pathlib import Path

HERE = Path(__file__).resolve().parent
SIZES = HERE / "docs" / "g3_effect_sizes_2.10.json"
THRU, ZORGAN = 107, 2
NOT_DISABLED = {THRU, ZORGAN}
CUT_COST = 12                       # a cut splits a SectionLoad: one more header in the flash


AUDIT = HERE / "docs" / "g3_effect_audit_2.10.json"
_shared = None


def shared():
    """{ID: [IDs]} of the effects that share code with others (g3_effect_audit.py): they cannot be removed."""
    global _shared
    if _shared is None:
        try:
            raw = json.loads(AUDIT.read_text(encoding="utf-8"))["effects"]
            _shared = {int(k): v["shares_with"] for k, v in raw.items() if v.get("shares_with")}
        except (OSError, ValueError, KeyError):
            _shared = {}
    return _shared


def blocked(eid):
    """Why the effect cannot be removed ("" if it can)."""
    eid = int(eid)
    if eid in NOT_DISABLED:
        return "template" if eid == ZORGAN else "empty slot"
    if eid in shared():
        return "shares code with " + ", ".join(map(str, shared()[eid]))
    return ""


def sizes():
    return {int(k): v for k, v in json.loads(SIZES.read_text(encoding="utf-8"))["effects"].items()}


def _art_cut(mem, hosts, eid):
    """[lo, hi) of the effect's own display art, or None when it is not safe to cut."""
    import zoom_rle
    img = hosts[eid]["img"]
    if not img:
        return None
    p = mem.u32(img + 8)
    others = [mem.u32(hosts[j]["img"] + 8) for j in hosts if j != eid and hosts[j]["img"]]
    if p in others:
        return None
    raw, used = zoom_rle.decode(mem.raw(p, 1100))
    if len(raw) != 1024:
        return None
    hi = (p + used + 3) & ~3
    later = [q for q in others if q > p]
    if later and min(later) < hi:
        return None
    refs = 0                        # data words pointing anywhere inside the art: only the image struct may
    for _, base, d in mem.secs:
        if base < 0xC0064DC0 and base >= 0xC0000000:
            continue                # .text: instruction words, not pointers
        for v in struct.unpack_from(f"<{len(d) // 4}I", d, (-base) % 4):
            if p <= v < hi:
                refs += 1
    if refs != 1:                   # e.g. Delay's and Lead's arts: a table points into the middle of them
        return None
    lo = p & ~3
    return (lo, hi) if hi - lo >= 64 else None


def plan(mem, ids, name="Vazio", taken=(), cut_only=()):
    """(alts, cuts [(lo, hi)], freed flash bytes, info) for disabling the effects in ids. cut_only: IDs (in ids)
    whose records another part of the image rewrites whole (a library pedal in their place, build_pedal.py: Z-Organ's
    records, its own entry and art), so only their code and art are cut."""
    import build_pedal as bp
    h = bp.hosts(mem)
    sz = sizes()
    if mem.raw(h[THRU]["onoff"] + 40, 5) != b"THRU\0":
        raise ValueError("THRU's descriptor does not match")
    t_on = mem.raw(h[THRU]["onoff"], 80)
    t_img = mem.raw(h[THRU]["img"] + 4, 52)
    nm = name.encode("ascii")
    if not 0 < len(nm) <= 7:
        raise ValueError("name with 1 to 7 characters")
    alts, cuts, info = [], [], []

    def alt(a, new, desc):
        alts.append(dict(addr=hex(a), before=mem.raw(a, len(new)).hex(), after=bytes(new).hex(), desc=desc))

    for eid in sorted(set(int(i) for i in ids)):
        if blocked(eid):
            raise ValueError(f"effect {eid} cannot be disabled: {blocked(eid)}")
        if eid in taken:
            raise ValueError(f"effect {eid} is used by another part of the image")
        if eid not in h or eid not in sz:
            raise ValueError(f"unknown effect {eid}")
        on = h[eid]["onoff"]
        old = h[eid]["name"]
        if eid not in cut_only:
            d = bytearray(t_on)
            d[40:48] = nm.ljust(8, b"\0")
            alt(on, d, f"{old} ({eid}): OnOff record and descriptor = THRU's, name {name}")
            if h[eid]["img"]:
                alt(h[eid]["img"] + 4, t_img, f"{old} ({eid}): image struct = THRU's")
        mine = [(int(a, 16), int(b, 16)) for a, b in sz[eid].get("cuts", [])]
        art = _art_cut(mem, h, eid)
        if art:
            mine.append(art)
        cuts += mine
        freed = sum(b - a for a, b in mine) - CUT_COST * len(mine)
        info.append(dict(id=eid, name=old, cuts=len(mine), freed=freed))
    cuts.sort()
    for (a0, b0), (a1, b1) in zip(cuts, cuts[1:]):
        if a1 < b0:
            raise ValueError(f"cut ranges overlap: {a0:#x}..{b0:#x} and {a1:#x}..{b1:#x}")
    for a in alts:                                        # nothing patched inside a cut
        lo = int(a["addr"], 16)
        hi = lo + len(a["after"]) // 2
        if any(lo < b and a_ < hi for a_, b in cuts):
            raise ValueError(f"patch {a['desc']} inside a cut range")
    freed = sum(i["freed"] for i in info)
    return alts, cuts, freed, info


def freed_by(ids, mem=None):
    """Flash the effects in ids give back: the sizes file's "free" (code and art cuts), or, with the
    firmware, the code cuts plus the art cut checked again on it."""
    sz = sizes()
    total = 0
    h = None
    if mem is not None:
        import build_pedal as bp
        h = bp.hosts(mem)
    for eid in ids:
        e = sz.get(int(eid))
        if not e or blocked(eid):
            continue
        if h is None:
            total += int(e.get("free", 0))
            continue
        cuts = [(int(a, 16), int(b, 16)) for a, b in e.get("cuts", [])]
        art = _art_cut(mem, h, int(eid))
        if art:
            cuts.append(art)
        total += sum(b - a for a, b in cuts) - CUT_COST * len(cuts)
    return total
