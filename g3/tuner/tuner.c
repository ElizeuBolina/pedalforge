/*
 * tuner.c - G3 (firmware 2.10) tuner: steadier "in tune" (green) indication.
 *
 * Zoom's task (0xC0025B6C) measures the average period over ~100 ms and maps the deviation to
 * the needle position B14[93] (0..10, 5 = in tune) with no smoothing and one threshold (1.7 cent)
 * to enter AND leave the centre: near the right pitch, mostly on low strings, the indication
 * flips between green and red. Here the position comes from:
 *   - the deviation in cents (3462.468 * (E - S) / (E + S) = 1200 * log2(E / S), error < 0.01 cent
 *     inside +-50 cents);
 *   - an exponential average (ALPHA) that restarts on a note change or a jump > JUMP cents;
 *   - hysteresis on the centre: enters below GREEN_IN, leaves only above GREEN_OUT.
 * The other steps (3.4 / 6.8 / 13.5 / 27 cents) are Zoom's own, so the meter looks the same.
 *
 * Called from tuner_entry (tuner_entry.asm); no RTS calls, far data (B14 is the firmware's DP).
 */
#include <c6x.h>
#include "tuner.h"

#define ALPHA      0.3f
#define JUMP       12.0f
#define GREEN_IN   1.7f
#define GREEN_OUT  3.5f
#define SETTLE     1          /* readings (~100 ms each) hidden after a pluck or a note change */

#pragma DATA_SECTION(tuner_state, ".tuner_data")
far volatile TunerState tuner_state = { 0x314E5554u, 0.0f, 0.0f, -1, 0, 5, 0x7FFFFFFF, 0, 0 };

static float ratio(float a, float b)          /* a / b without the RTS */
{
    float x = _rcpsp(b);
    x = x * (2.0f - b * x);
    x = x * (2.0f - b * x);
    return a * x;
}

/* s: sum of the measured periods (calibration applied, B14[100]); nt: count x period of the note
   (table 0xC0099240) before the octave shift; shift: octave + 3; note 0..11; octave.
   Returns the needle position 0..10 (5 = in tune; below = flat). */
int tuner_pos(unsigned s, unsigned nt, unsigned shift, int note, int octave)
{
    unsigned e = nt >> shift;
    float fs = (float)s, fe = (float)e;
    float c, d, g;
    int key = note + 12 * octave, lvl;

    if (e == 0 || s == 0)
        return 5;
    c = 3462.468f * ratio(fe - fs, fe + fs);
    tuner_state.cents = c;
    d = c - tuner_state.smooth;
    if (key != tuner_state.key || d > JUMP || d < -JUMP) {
        tuner_state.key = key;
        tuner_state.smooth = c;
        tuner_state.green = 0;
        tuner_state.settle = SETTLE;         /* the attack of a pluck reads sharp: wait for the next */
    } else if (tuner_state.settle > 0) {
        tuner_state.settle--;                /* two readings within JUMP: start from the newer one */
        tuner_state.smooth = c;
    } else {
        tuner_state.smooth = tuner_state.smooth + ALPHA * d;
    }
    g = tuner_state.smooth;
    if (g < 0.0f)
        g = -g;
    if (tuner_state.settle)
        tuner_state.green = 0;
    else
        tuner_state.green = tuner_state.green ? (g < GREEN_OUT) : (g < GREEN_IN);

    if (tuner_state.green)  lvl = 5;
    else if (g < 3.4f)      lvl = 4;
    else if (g < 6.8f)      lvl = 3;
    else if (g < 13.5f)     lvl = 2;
    else if (g < 27.0f)     lvl = 1;
    else                    lvl = 0;
    tuner_state.pos = tuner_state.smooth < 0.0f ? lvl : 10 - lvl;
    tuner_state.want = gauge_key(tuner_state.smooth, tuner_state.green, tuner_state.settle);
    if (tuner_state.want != tuner_state.drawn)
        DISP_COPY1 = -1;                     /* the gauge must move: make the tuner screen redraw */
    return tuner_state.pos;
}
