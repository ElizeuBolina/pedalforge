/*
 * gauge.c - G3 (firmware 2.10) tuner: an analog gauge on the middle display (chromatic mode).
 *
 * The tuner screen (0xC00144xx) draws display 1 (note box, big note, arrows) when its redraw bit
 * is set; the word at 0xC00145EC (the test of that bit) now calls gauge_entry, and in chromatic
 * mode gauge_draw draws instead of Zoom a VU-meter style gauge:
 *   - a solid arc from -50 to +50 cents with marks every 5 (longer every 10 and 25), labels
 *     -50 / 0 / +50, and a tapered needle from a hub at the bottom (averaged cents of tuner.c,
 *     1 cent steps);
 *   - the note (own glyphs, gauge_font.h) with its octave bottom left; in tune: inverted box;
 *   - the cents, large, bottom right; the frequency (Hz) top left;
 *   - after a pluck or a note change (tuner_state.settle) no needle, cents or Hz until the
 *     reading settles.
 * Other tuner types (GUITAR, OPEN, DADGAD) keep Zoom's screen.
 *
 * Framebuffer (from the bitmap routine 0xC0001438): 0x1181E800 + 1024 * display; 128 bytes per
 * 8-pixel page, bit (y & 7) of byte x, bit set = pixel on.
 */
#include "tuner.h"
#include "gauge_font.h"

#define FB          ((volatile unsigned char *)0x1181EC00)      /* display 1 */
#define PIVOT_X     64.0f
#define PIVOT_Y     62.0f
#define R_ARC       49.0f
#define RAD_PER_C   (1.0471976f / 50.0f)                        /* 60 degrees at 50 cents */
#define NOTE_Y      44

static const unsigned char letter_of[12] = { 0, 0, 1, 2, 2, 3, 3, 4, 5, 5, 6, 6 };   /* A A# B C C# ... */
static const unsigned char sharp_of[12]  = { 0, 1, 0, 0, 1, 0, 1, 0, 0, 1, 0, 1 };

static const int pow10[5] = { 10000, 1000, 100, 10, 1 };
static const unsigned char labels[7][3] = {                     /* x, y, char */
    { 4, 26, 10 }, { 8, 26, 5 }, { 12, 26, 0 }, { 62, 5, 0 }, { 113, 26, 11 }, { 117, 26, 5 }, { 121, 26, 0 } };

static float sn, cs;                                             /* sin / cos of the last angle() */

#pragma FUNC_CANNOT_INLINE(pix)
#pragma FUNC_CANNOT_INLINE(line)
#pragma FUNC_CANNOT_INLINE(angle)
#pragma FUNC_CANNOT_INLINE(rx)
#pragma FUNC_CANNOT_INLINE(ry)
#pragma FUNC_CANNOT_INLINE(bitmap16)
#pragma FUNC_CANNOT_INLINE(chr)
#pragma FUNC_CANNOT_INLINE(fill)

static void pix(int x, int y, int on)
{
    volatile unsigned char *p;
    if ((unsigned)x >= 128u || (unsigned)y >= 64u)
        return;
    p = FB + ((y >> 3) << 7) + x;
    if (on)
        *p |= (unsigned char)(1 << (y & 7));
    else
        *p &= (unsigned char)~(1 << (y & 7));
}

static void line(int x0, int y0, int x1, int y1)
{
    int dx = x1 > x0 ? x1 - x0 : x0 - x1, dy = y1 > y0 ? y0 - y1 : y1 - y0;
    int sx = x0 < x1 ? 1 : -1, sy = y0 < y1 ? 1 : -1, err = dx + dy, e2;
    for (;;) {
        pix(x0, y0, 1);
        if (x0 == x1 && y0 == y1)
            break;
        e2 = 2 * err;
        if (e2 >= dy) { err += dy; x0 += sx; }
        if (e2 <= dx) { err += dx; y0 += sy; }
    }
}

static void angle(float cents)                                   /* sin/cos by Taylor, |a| <= 1.05 */
{
    float a = cents * RAD_PER_C, a2 = a * a;
    sn = a * (1.0f - a2 * (1.0f / 6.0f) * (1.0f - a2 * (1.0f / 20.0f) * (1.0f - a2 * (1.0f / 42.0f))));
    cs = 1.0f - a2 * 0.5f * (1.0f - a2 * (1.0f / 12.0f) * (1.0f - a2 * (1.0f / 30.0f)));
}

static int rx(float r) { return (int)(PIVOT_X + r * sn + 0.5f); }   /* point at radius r on the angle */
static int ry(float r) { return (int)(PIVOT_Y - r * cs + 0.5f); }

static void bitmap16(int x, int y, const unsigned short *rows, int h, int w, int on)
{
    int i, j;
    for (j = 0; j < h; j++)
        for (i = 0; i < w; i++)
            if (rows[j] & (0x8000u >> i))
                pix(x + i, y + j, on);
}

/* k: 0..9, 10 '-', 11 '+', 12 'c', 13 '.', 14 'H', 15 'z'; sc: 1 or 2 (pixel size) */
static void fill(int x0, int y0, int x1, int y1, int on)        /* rectangle, inclusive */
{
    int x, y;
    for (y = y0; y <= y1; y++)
        for (x = x0; x <= x1; x++)
            pix(x, y, on);
}

static void chr(int x, int y, int k, int on, int sc)
{
    int i, j, bits = small_chr[k];
    for (j = 0; j < 5; j++)
        for (i = 0; i < 3; i++)
            if (bits & (0x4000 >> (j * 3 + i)))
                fill(x + i * sc, y + j * sc, x + i * sc + sc - 1, y + j * sc + sc - 1, on);
}


/* dirty: Zoom's redraw bit of display 1. Returns 1 to let Zoom's code draw (other tuner types),
   0 to skip it (nothing to draw, or the gauge was drawn). */
int gauge_draw(int dirty)
{
    int c, i, j, d, v, x, y, note, green, settle, key, letter, sharp, w, oct, n, k[10];
    float hz, f;

    if (!dirty)
        return 0;
    if (TUNER_TYPE != 0)
        return 1;
    for (i = 0; i < 256; i++)
        ((volatile unsigned *)FB)[i] = 0;

    for (i = -125; i <= 125; i++) {                              /* solid arc, 0.4 cent steps */
        angle((float)i * 0.4f);
        pix(rx(R_ARC), ry(R_ARC), 1);
    }
    for (c = -50, n = 0; c <= 50; c += 5, n = n == 4 ? 0 : n + 1) {   /* marks; n == 0 every 25 cents */
        angle((float)c);
        f = n == 0 ? R_ARC - 7.0f : (c & 1) ? R_ARC - 2.0f : R_ARC - 4.0f;   /* c odd: a 5, not a 10 */
        line(rx(f), ry(f), rx(R_ARC), ry(R_ARC));
    }
    for (i = 0; i < 7; i++)
        chr(labels[i][0], labels[i][1], labels[i][2], 1, 1);
    fill(60, 58, 68, 63, 1);                                     /* hub */


    note = DISP_NOTE;
    green = tuner_state.green;
    settle = tuner_state.settle;
    key = tuner_state.want;
    tuner_state.drawn = key;
    if ((unsigned)note >= 12u) {                                 /* no note: a dash */
        fill(6, 51, 22, 52, 1);

        return 0;
    }

    c = key >> 1;
    if (!settle) {                                               /* tapered needle: hub to tip */
        angle((float)c);
        x = rx(R_ARC - 3.0f);
        y = ry(R_ARC - 3.0f);
        for (f = -3.0f; f <= 3.0f; f += 0.5f)
            line((int)(PIVOT_X + f * cs + 0.5f), (int)(PIVOT_Y + f * sn + 0.5f), x, y);
    }

    if (green)                                                   /* in tune: inverted box */
        fill(0, 40, 32, 63, 1);

    letter = letter_of[note];
    sharp = sharp_of[note];
    w = big_w[letter] + (sharp ? SHARP_W + 1 : 0);
    x = 15 - w / 2;
    bitmap16(x, NOTE_Y, big_rows[letter], BIG_H, big_w[letter], !green);
    if (sharp)
        bitmap16(x + big_w[letter] + 1, NOTE_Y, sharp_rows, SHARP_H, SHARP_W, !green);
    oct = B14_OCTAVE;
    d = oct + (note >= 3 ? 1 : 0);                               /* octave changes at C (index 3) */
    if (d >= 0 && d <= 9)
        chr(x + w + 2, NOTE_Y + BIG_H - 5, d, !green, 1);
    if (settle)
        return 0;

    /* frequency, top left: A4 = 435 + calibration, note and octave of the reading, averaged cents */
    hz = (float)(435 + CAL_VALUE) * 0.0625f;                    /* A0 = A4 / 16 */
    for (i = 0; i < oct; i++)                                    /* A of the reading's octave */
        hz *= 2.0f;
    for (i = 0; i < note; i++)                                   /* up a semitone at a time */
        hz *= 1.0594631f;
    hz *= 1.0f + tuner_state.smooth * (5.776227e-4f + tuner_state.smooth * 1.668240e-7f);   /* 2^(cents/1200) */
    v = (int)(hz * 10.0f + 0.5f);                                /* tenths of Hz, < 10000.0 Hz */
    {
        n = 0;
        for (j = 0; j < 5; j++) {
            for (d = 0; v >= pow10[j]; d++)
                v -= pow10[j];
            if (d || n || j >= 3)
                k[n++] = d;
            if (j == 3)
                k[n++] = 13;                                     /* '.' */
        }
        for (i = 0; i < n; i++)
            chr(1 + 8 * i, 1, k[i], 1, 2);
        chr(2 + 8 * n, 6, 14, 1, 1);                             /* "Hz" */
        chr(6 + 8 * n, 6, 15, 1, 1);
    }

    n = 0;                                                       /* cents, large, bottom right */
    i = c < 0 ? -c : c;
    if (i)
        k[n++] = c < 0 ? 10 : 11;
    x = (i * 205) >> 11;                                         /* i / 10 for i <= 50, no RTS division */
    if (x)
        k[n++] = x;
    k[n++] = i - 10 * x;
    k[n++] = 12;
    x = 128 - 8 * n;
    for (i = 0; i < n; i++)
        chr(x + 8 * i, 52, k[i], 1, 2);
    return 0;
}
