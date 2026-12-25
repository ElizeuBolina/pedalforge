"""
g3_rhythm.py - G3 (firmware 2.10) without the rhythm's drum sounds: frees ~87 KB of flash and
keeps the metronome, which plays a click.

The rhythm (RHYTHM PATTERN GUIDE .. Metro) plays 5 one-shot sounds that fill section 17
(0xC0110000, 90,172 B of int16 at 44.1 kHz):
  1 kick, 2 snare, 3 closed hi-hat, 4 open hi-hat / cymbal, 5 a short click (1,384 samples).
Their table lives at 0xC00C8A78 and is filled at boot from the .cinit record at 0xC00D5D50
(size 0x78, address 0xC00C8A78, then 5 entries of 6 words: EDMA channel, PaRAM number,
PaRAM offset, sample address, length in samples, destination). The init at 0xC00393D4 sets up
one EDMA transfer per sound from that table; nothing else in the firmware points into section 17
(checked 22/12/2026: only these 5 words hold addresses of it).

This module:
  * points the 5 entries at the click (address 0xC0110000, 1,384 samples): every pattern,
    the metronome ones included, plays the click;
  * cuts section 17 down to the click alone (--replace-section of g3_rebuild_image.py).
The image must still end at 0xF3000: g3_rebuild_image.py puts the zero padding in a filler
section in the RAM the cut sounds used (from 0xC0110AD0 up), so the new sections keep their
FREE_RAM window. CabIR's own window grows to section 17 (CABIR_LIMIT, 32 KB: 10 IRs of 1024).

Built and checked statically (22/12/2026): images with 5 and 10 IRs of 1024, 372 MHz and the
tuner end at 0xF3000 with the 5 entries on the click. Flashed on a G3 (22-24/12/2026, 5 and 6 IRs
of 1024 with 372 MHz and the tuner): the rhythm plays only the click.
"""
import struct

SEC17 = 0xC0110000
SEC17_SIZE = 90172
CINIT = 0xC00D5D50                                   # .cinit record: size, address, 5 x 6 words
CINIT_HEAD = struct.pack("<II", 0x78, 0xC00C8A78)
SOUNDS = [(0xC0110000, 0x305A), (0xC01160B4, 0x3297), (0xC011C5E2, 0x104C),
          (0xC011E67A, 0x3778), (0xC012556A, 0x568)]  # (address, samples): kick, snare, hats, click
CLICK = SOUNDS[4]
CLICK_BYTES = 2 * CLICK[1]                           # 2,768 B (a multiple of 4)
FREED = SEC17_SIZE - CLICK_BYTES                     # flash given back to new sections
CABIR_LIMIT = SEC17 - 0xC0108000                     # CabIR's RAM window with the room: up to section 17


def entry_addr(k):
    """Address of the (sample address, length) pair of sound k in the .cinit record."""
    return CINIT + 8 + 24 * k + 12


def changes(mem):
    """Patches {addr, before, after, desc} that point the 5 sounds at the click."""
    if mem.raw(CINIT, 8) != CINIT_HEAD:
        raise ValueError(f"{CINIT:#x}: not the 2.10 rhythm sound table")
    out = []
    for k, (addr, n) in enumerate(SOUNDS):
        before = struct.pack("<II", addr, n)
        if mem.raw(entry_addr(k), 8) != before:
            raise ValueError(f"{entry_addr(k):#x}: sound {k + 1} is not where the 2.10 has it")
        out.append(dict(addr=hex(entry_addr(k)), before=before.hex(),
                        after=struct.pack("<II", SEC17, CLICK[1]).hex(),
                        desc=f"rhythm sound {k + 1} -> the click (metronome kept)"))
    return out


def click_section(mem):
    """The new contents of section 17: the click alone, at its start."""
    data = mem.raw(CLICK[0], CLICK_BYTES)
    if len(data) != CLICK_BYTES or CLICK_BYTES % 4:
        raise ValueError("click out of section 17")
    return data
