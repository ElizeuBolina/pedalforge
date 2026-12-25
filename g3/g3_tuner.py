"""
g3_tuner.py - the G3's improved tuner (firmware 2.10): the "in tune" (green) indication stops
flipping near the right pitch (mostly on low strings), and in chromatic mode the middle display
shows an analog gauge (-50..+50 cents, ticks every 5 cents) with the note, the frequency in Hz
and the cents, instead of the note box.

Zoom's tuner task (0xC0025B6C) averages the period over ~100 ms and maps the deviation to the
needle position B14[93] (0..10, 5 = in tune) with no smoothing and the same 1.7 cent threshold to
enter and to leave the centre. With this mode (tuner/, source tuner.c + tuner_entry.asm):
  * the fetch packet at 0xC0025F80 (Zoom's deviation code) becomes a branch to tuner_entry;
  * tuner_pos turns the measurement into cents, averages it (restarting on a note change or a
    jump of more than 12 cents) and holds the centre from 1.7 cents in to 3.5 cents out; after a
    restart the first reading (the pluck's attack, often sharp) is skipped: no green, no Hz/cents;
  * the other steps of the meter (3.4 / 6.8 / 13.5 / 27 cents) stay Zoom's.
  * the word at 0xC00145EC of the tuner screen (skip display 1 when its redraw bit is clear)
    becomes a CALLP to gauge_entry: gauge.c draws the gauge in chromatic mode, the other types
    (GUITAR, OPEN, DADGAD) keep Zoom's screen; tuner_pos makes the screen redraw when the cents
    shown change.
The new section (tuner/tuner.bin) goes at SECTION (FREE_RAM, between the 372 MHz hook at
0xC0100000 and the NAM/CabIR section at 0xC0108000).

Checked on a G3 (22/12/2026): the steadier green, then the gauge with the note, Hz and cents.
"""
import json
import struct
from pathlib import Path

HERE = Path(__file__).resolve().parent
SECTION_BIN = (HERE / "tuner" / "tuner.bin").read_bytes()
JUMP_BIN = (HERE / "tuner" / "jump.bin").read_bytes()
SECTION = 0xC0105000
SECTION_COST = 12 + len(SECTION_BIN)          # SectionLoad header + the code, in flash
JUMP_ADDR = 0xC0025F80
JUMP_BEFORE = bytes.fromhex("6e4c634c6e0c40982612ba8246624a835aa30001d8000c02274d338a0080e0e9")
RETURN_ADDR = 0xC0025FF0                       # where tuner_entry goes back (Zoom's code after B14[93])
SYMS = {k: int(v, 16) for k, v in json.loads((HERE / "tuner" / "tuner.json").read_text(encoding="utf-8")).items()}
# the tuner screen (display 1): "[!B0] BNOP 0xC00147F0,5" (skip it when its redraw bit is clear)
# becomes "CALLP gauge_entry, B3" (gauge.c draws the gauge in chromatic mode)
GAUGE_ADDR = 0xC00145EC
GAUGE_BEFORE = bytes.fromhex("20a10831")


def changes(mem):
    """The patch for g3_rebuild_image.py --changes (the branch packet). mem: the original 2.10
    firmware; its bytes are checked here and again by the builder."""
    cur = mem.raw(JUMP_ADDR, len(JUMP_BEFORE))
    if cur != JUMP_BEFORE:
        raise ValueError(f"{JUMP_ADDR:#x}: {cur.hex()} is not the 2.10 tuner code")
    if len(JUMP_BIN) != 32 or struct.unpack_from("<I", JUMP_BIN)[0] != branch_word(JUMP_ADDR, SECTION):
        raise ValueError("tuner/jump.bin does not branch to the tuner section")
    cur = mem.raw(GAUGE_ADDR, 4)
    if cur != GAUGE_BEFORE:
        raise ValueError(f"{GAUGE_ADDR:#x}: {cur.hex()} is not the 2.10 tuner screen")
    return [dict(addr=hex(JUMP_ADDR), before=JUMP_BEFORE.hex(), after=JUMP_BIN.hex(),
                 desc="tuner: deviation -> tuner_pos (steadier in-tune indication)"),
            dict(addr=hex(GAUGE_ADDR), before=GAUGE_BEFORE.hex(),
                 after=struct.pack("<I", callp_word(GAUGE_ADDR, SYMS["gauge_entry"])).hex(),
                 desc="tuner screen: display 1 -> gauge_draw (analog gauge in chromatic mode)")]


def callp_word(pc, target):
    """CALLP .S2 target, B3 (21-bit displacement from the fetch packet at pc)."""
    return 0x10000000 | branch_word(pc, target, unit_s2=True)


def branch_word(pc, target, unit_s2=False):
    """B .S1/.S2 with a 21-bit displacement from the fetch packet at pc (C6000 encoding)."""
    disp = (target - (pc & ~31)) // 4
    if not -(1 << 20) <= disp < (1 << 20):
        raise ValueError("branch out of range")
    return ((disp & 0x1FFFFF) << 7) | (0b00100 << 2) | (int(unit_s2) << 1)


def plan(mem, flash_free):
    """(patches, new sections [(addr, bytes)]) for an image with flash_free bytes left before its
    flash limit. Raises ValueError when there is no room."""
    if flash_free < SECTION_COST:
        raise ValueError(f"no room for the tuner ({SECTION_COST} B)")
    return changes(mem), [(SECTION, SECTION_BIN)]
