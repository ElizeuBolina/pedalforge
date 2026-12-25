; G3 (2.10) tuner hook. The packet at 0xC0025F80 of the tuner task (jump.asm) branches here
; instead of Zoom's deviation code (0xC0025F80..0xC0025FEC, now dead). State on arrival:
;   A4 = S (sum of periods with calibration), B1:B0 = N * T[note] (MPYLI issued at 0xC0025F78),
;   B2 = octave + 3, B7 = note (0..11), A10 = octave, A11 = N, A12 = the task's loop counter.
; tuner_pos (tuner.c, C ABI) keeps A10-A15/B10-B14; its position goes to B14[93] and the
; task goes on at 0xC0025FF0, where Zoom's code continues after storing B14[93].
        .sect ".tuner_entry"
        .global tuner_entry
        .ref    tuner_pos
tuner_entry:
        MV   .S2  B0, B4             ; nt
||      MV   .L1X B2, A6             ; shift
||      MV   .L2  B7, B6             ; note
||      MV   .D1  A10, A8            ; octave
        CALLP .S2 tuner_pos, B3
        STW  .D2T1 A4, *+B14[93]
        MVKL .S2  0xC0025FF0, B0
        MVKH .S2  0xC0025FF0, B0
        B    .S2  B0
        NOP  5
