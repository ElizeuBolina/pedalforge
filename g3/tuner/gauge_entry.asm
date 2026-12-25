; G3 (2.10) tuner gauge hook. The word at 0xC00145EC of the tuner screen ("[!B0] BNOP 0xC00147F0,5":
; skip display 1 when its redraw bit is clear) becomes "CALLP gauge_entry, B3" (g3_tuner.py), so
; B0 = that bit and B3 = 0xC00145F0 (Zoom's drawing of display 1). gauge_draw (gauge.c) returns
; 1 to go on with Zoom's drawing, 0 to skip it (to 0xC00147F0, display 2). All the caller-saved
; registers are kept, so the screen function goes on exactly as before.
        .sect ".tuner_entry"
        .retain
        .global gauge_entry
        .ref    gauge_draw
gauge_entry:
        ADDK .S2  -88, B15
        STDW .D2T1 A1:A0, *+B15[1]
        STDW .D2T1 A3:A2, *+B15[2]
        STDW .D2T1 A5:A4, *+B15[3]
        STDW .D2T1 A7:A6, *+B15[4]
        STDW .D2T1 A9:A8, *+B15[5]
        STDW .D2T2 B1:B0, *+B15[6]
        STDW .D2T2 B3:B2, *+B15[7]
        STDW .D2T2 B5:B4, *+B15[8]
        STDW .D2T2 B7:B6, *+B15[9]
        STDW .D2T2 B9:B8, *+B15[10]
        MV   .L1X B0, A4
        CALLP .S2 gauge_draw, B3
        MV   .L1  A4, A1
        MVKL .S2  0xC00147F0, B0
        MVKH .S2  0xC00147F0, B0
 [!A1]  STW  .D2T2 B0, *+B15[15]     ; saved B3 (high word of the B3:B2 slot) -> skip Zoom's drawing
        LDDW .D2T1 *+B15[1], A1:A0
        LDDW .D2T1 *+B15[2], A3:A2
        LDDW .D2T1 *+B15[3], A5:A4
        LDDW .D2T1 *+B15[4], A7:A6
        LDDW .D2T1 *+B15[5], A9:A8
        LDDW .D2T2 *+B15[6], B1:B0
        LDDW .D2T2 *+B15[7], B3:B2
        LDDW .D2T2 *+B15[8], B5:B4
        LDDW .D2T2 *+B15[9], B7:B6
        LDDW .D2T2 *+B15[10], B9:B8
        NOP  4
        B    .S2  B3
        ADDK .S2  88, B15
        NOP  4
