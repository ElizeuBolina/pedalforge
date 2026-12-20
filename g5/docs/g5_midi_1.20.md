# Zoom G5 over USB MIDI (firmware 1.20)

**Status:** read from the firmware and from the G5's factory patches (flash backup), then checked on a
G5 (firmware 1.20, model `0x5B`) on 2026-12-06: see "Checked on a G5" at the end. The G3's protocol is in [`../../midi/PROTOCOL.md`](../../midi/PROTOCOL.md);
this file only lists what is different on the G5, and how it was found.

## What is the same as on the G3

The SysEx dispatcher (around `0xC00129C8`) takes the same command bytes as the G3's: `28` / `29`
(patch dump), `31` (parameter), `32`, `33`, `50` / `51` (editor mode), `08` / `09` (memory),
`16`, `2B`, `01`, `04`, `05`, `07`, `0E`. The message frame is the same (`F0 52 00 <model> ... F7`),
with the same 7-bit packing and the same inverted CRC-32 after `08` data. The model is probably
`0x5B` (the G5 updater accepts `55`, `56` and `5B`).

## Patch layout: 138 bytes

| Offset | Size | Field |
|---|---|---|
| 0 | 9 × 12 | slots 0..8, each block as on the G3 (on/off, effect ID, 3 knobs of 13 bits, knobs 4..8 in bytes 6..10) **plus knob 9 in byte 11** |
| 108 | 1 | patch level in bits 0..6 (bit 7 is something else: kept as it is) |
| 108.7 | 18 B | patch settings, packed (see "Checked on a G5 (2026-12-07)", item 4); meaning still unknown |
| 127 | 10 | name, ASCII, padded with spaces |
| 137 | 1 | `00` |

Found in the factory patch area of the flash (`0x1D0000`, records from `+0x400`, 138 bytes apart):
all 297 decode with valid effect IDs, and all 6,823 knob values used by their effects are within
the maximum the firmware gives for that knob. The `08` answer builder (`0xC0011EC4`) sends 138
(`0A 01`) as the size.

## Patch numbers: 297, in banks of 3

Patch `n` (0..296) is **bank `n // 3`, position `n % 3`**; the display shows `01-1` .. `99-3`.

```
-> F0 52 00 5B 09 <bank >> 7> <bank & 7F> <pos> F7                read patch n (handler 0xC00137B8)
<- F0 52 00 5B 08 <bank >> 7> <bank & 7F> <pos> 0A 01 <packed 138 B> <~crc32, 5 bytes> F7
-> the same 08 message                                              write patch n
```

The handler computes `((b1 << 7) + b2) * 3 + b3` and accepts it below 297.

## Patch select

The G5 sends (routine `0xC00139E4`), and should follow:

```
B0 00 <bank >> 7>
B0 20 <bank & 7F>       bank = n // 3
C0 <n % 3>
```

So a Program Change alone only moves inside the current bank.

## Effects

`g5_map_effects.py` writes [`g5_effects_map_1.20.md`](g5_effects_map_1.20.md): 166 IDs in the
firmware (0..106 are the G3's, same names and order; THRU is still 107). Edit&Share offers 147 of
them in each of the 9 units, and 21 of those are Z-Pedal effects (for the expression pedal).
The costs are the G5's own (Z-Organ 27.89 on the G5, 23.28 on the G3).

**DSP limit (first guess):** the firmware has the same `200.0` constant in its code as the G3, whose
measured limit is 210. Of the 297 factory patches, only 3 add up past 210 (258.25, 215.87, 213.68),
and those 3 are exactly the ones with a Z-Pedal effect: without it they add up to 208.55, 182.24 and
174.92. On the G5 itself the 210 did not hold (see "Checked on a G5", item 7): the factory patches
just stay within the G3's limit.

## Checked on a G5 (2026-12-06)

1. Identity: `F0 7E 00 06 02 52 5B 00 00 00 31 2E 32 30 F7` (model `0x5B`, "1.20"). `50` gives no answer.
2. `29` answers a 164-byte `28` (138 bytes packed).
3. `09` / `08` by bank and position: all 297 read; they match the user area of the flash byte for byte
   (stored there from the end, 138 bytes apart). An `08` write answers `F0 52 00 5B 00 00 F7` and
   reads back the same.
4. Bank Select + Program Change select any patch in ~0.15 s; a Program Change alone stays in the bank.
5. `31`: slots 0..8 are the effect units, and knob 9 is parameter 10 (checked with Z-Syn).
   Slot 9 holds the patch settings: parameter 2 there is the patch level (byte 108). Slot 10,
   parameter 2 wrote byte 114 (meaning unknown).
6. **Slot 8 (shown as 9) is the Z pedal's own unit.** It takes only Z-Pedal effects (others come back
   as 165, the empty Z-Pedal choice), and Z-Pedal effects are refused in slots 0..7 (they come back
   as 107). 275 of the factory patches and all 297 user patches have Custom (146) there.
7. **DSP:** slot 8 has DSP of its own (it took FuzzyBack, 64.8, with slots 0..7 at 205.68). Slots
   0..7 have no limit that could be found: the G5 took its 8 heaviest amps (8 x 97.61 = 780.88 in
   the table's units) by `31` and by `28`, all on, and played them. In a loop through a Studio 24c
   (riff in, G5 USB audio out) each amp added changed the sound by 2 to 34 dB against 0.1 to 0.25 dB
   between two takes of the same patch, and there were no more dropouts than with no effect. So the
   editor lets slots 0..7 sum up to 780.88, all they can, unless the patch has the NAM (7a).
7a. **DSP with the NAM** (measured by thgoas on a G5, firmware 1.20, 2026-12-14; PR #35): Full NAM
   (182) on Z-Organ's entry, effects set on the pedal itself.

   | Patch | Declared sum | Result |
   |---|---|---|
   | NAM + AnalogDly + Air | 202.91 | clean |
   | T Scream + NAM + AnalogDly + Arena | 242.08 | clean |
   | T Scream + NAM + AnalogDly + HD Reverb | 250.94 | crackles (the pedal accepted it) |
   | ZNR, M Comp, Delay, AutoWah, M-Filter, BendCho, NAM, Arena | 306 | "DSP Full!", the NAM shows THRU |

   So the editor's limit with the NAM is 242.1 (`effects.G5_NAM_LIMIT`), about 60 for the other effects.
   It is a safe value, not an exact one: declared costs are not real cycles, and HD Reverb also weighed
   more than its cost in the G3 tests. An earlier test (2026-12-07) played the NAM with 7 heavy amps and no
   dropouts, but the patch was loaded over MIDI, where the pedal may not check the sum.
7b. In the Z-Pedal effects the knobs named PDL_L, PDL_R and PDL_V (the pedal's travel) ignore `31`;
   every other knob, Level included, takes it (Echo-Z, HotSpice, FLNG&DLY, VolBoostZ). Of the
   effects the G5 offers, only Z-Pedal ones have 9 knobs, so knob 9 is always one of these: the
   editor shows them read-only.
8. A never-used patch has zeros as its name and slot 8 on; once loaded, slot 8 is off.
9. `32`: see "Checked on a G5 (2026-12-07)".

**Unexplained (see also 2026-12-07, item 3):** during these tests patch 07-3 was once overwritten with the empty patch 99-3 as it
loads (no `08` was sent to it). It happened in a run where the pedal went over 0.8 s without
answering a `29` right after an effect was refused in 99-3. The same steps, repeated on a copy, did
not do it again. It was put back from the backup. The app now keeps a copy of all the G5's patches
on every connection.

## Checked on a G5 (2026-12-07)

All 297 patches were backed up first and compared with the backup at the end (all equal).

1. **`32` stores the patch being edited** (handler `0xC0013308`), unsaved edits included, to any number:

   ```
   -> F0 52 00 5B 32 01 <bank >> 7> <bank & 7F> <pos> 00 00 00 00 00 F7
   <- F0 52 00 5B 00 00 F7                                   after ~2.6 s
   ```

   Checked to the open patch (99-3) and to another one (97-2): what is stored is the `29` dump of the
   edit buffer, byte for byte. The G5 answers nothing for the ~2.6 s it takes to write the flash;
   requests sent meanwhile are **queued** and answered afterwards, in order, so a late `28` or `08`
   can be taken for the answer to a later request. An `08` write answers in ~0.02 s, which is why the
   app keeps writing G5 patches with `08`.
2. **Do not use `32 02`.** It answered `00 00` but stored the edit buffer to the open patch *and* to
   patch 01-1 (a second target the message does not set). 01-1 was put back from the backup.
3. Firmware notes on stores: Program Change (`0xC0012794`) sets the current number (`B14[159]`) before
   loading; the load routine (`0xC00254EC`) then stores a copy of the edit buffer to the **old** number
   when the flag at `0xC010F730` is 0 and the buffer differs from the copy taken on load (480 bytes at
   `0xC010B888` vs `0xC010BA68`). That is AUTO SAVE: with it off on this G5, an edited patch left by
   Program Change was not stored. A never-used patch counts as edited as soon as it loads (slot 9 turns
   off). The patch overwritten on 2026-12-06 (07-3) held 99-3 exactly as loaded in the edit buffer
   (slot 9 off, name in spaces), so it was a store of the edit buffer done by the G5 to the wrong
   number. The whole sequence of that night, run 3 times on spare patches, did not do it again.
4. `31` slots 9 and 10 write into the patch (the edit buffer is 480 bytes, 44 per slot); slot 10,
   parameter `p` is the same field as slot 9, parameter `p + 12`. Fields found (bit positions in the
   138-byte patch, value 1 sent to each parameter):

   | `31` | Bits | Size |
   |---|---|---|
   | slot 9, param 2 | 108.0..108.6 | 7 (patch level) |
   | slot 9, param 3 | 108.7..109.2 | 4 |
   | slot 9, param 5 | 109.6..110.4 | 7 |
   | slot 9, param 14 = slot 10, param 2 | 114.0..114.6 | 7 |
   | slot 9, param 17 = slot 10, param 5 | 118.2..119.0 | 7 |

   Value 1 changed nothing for slot 9 parameters 0, 1, 4, 6..10, 12, 13, 15, 16, 18, 19 and slot 10
   parameters 0..10 apart from 2 and 5.
5. **`31 09 0B` and `31 0A 0B` (slot 9 or 10, parameter 11) freeze the G5**: it stops answering and the
   USB MIDI port fails (`midiOutLongMsg`) until the pedal is turned off and on. The app never sends
   them (`patch.param_allowed`).
6. Tempo is **global**, as on the G3: `31 0C 02 <lo> <hi>` (slot 12, parameter 2, BPM), sent by the G5
   when the tempo is changed on it; the patch dump does not change. The expression pedal settings
   are global too: the G5 sends nothing when they change, and the patch keeps the same bytes.
