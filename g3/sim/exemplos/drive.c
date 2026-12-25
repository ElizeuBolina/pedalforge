/*
 * drive.c - example effect for the G3 (2.10) in the same contract as cabir_f14.c: a simple
 * overdrive to start a new pedal from and to try in the simulator (pedal_sim.py) before it goes
 * into an image. It is not wired into the loader: making it an effect on the pedal is another step
 * (entry, descriptors and art, like CabIR's).
 *
 * Contract (work diary, Phases 1-4): p24 takes no arguments, 8 samples per call at 44.1 kHz;
 * slot at FW_CURRENT_SLOT; float audio in place (L FW_BUF_L, R +0x20); raw knobs at
 * FW_KNOBS + slot*44 + 4*k; slot state (L1D, 0xCC bytes, zeroed by init on every load) at
 * *(FW_STATE + 4*slot). On/off: output = effect*coef[0] + dry*coef[1] (the firmware ramps them).
 * The pedal has no run-time library: no division, no math.h, no printf.
 *
 * Knobs:
 *   0 Gain  : 0..100, x1 .. x41 before the clipper
 *   1 Tone  : 0..100, low-pass from ~1 kHz (0) to open (100)
 *   2 Level : 0..150, 100 = 0 dB, smoothed
 * Mono: (L+R)/2 -> pre-emphasis -> gain -> soft clip -> tone -> level -> L and R.
 */
#ifndef FW_CURRENT_SLOT
#define FW_CURRENT_SLOT 0xC00D7DD8u
#endif
#ifndef FW_KNOBS
#define FW_KNOBS        0xC00C3728u
#endif
#ifndef FW_COEF
#define FW_COEF         0xC00C87F0u
#endif
#ifndef FW_STATE
#define FW_STATE        0xC00C8808u
#endif
#ifndef FW_BUF_L
#define FW_BUF_L        0x11F00140u
#endif

#define CURRENT_SLOT (*(volatile unsigned int *)FW_CURRENT_SLOT)
#define KNOB(s, k)   (*(volatile int *)(FW_KNOBS + (s) * 44u + 4u * (k)))
#define COEF(s)      (*(volatile float **)(FW_COEF + 4u * (s)))
#define STATE(s)     (*(unsigned int **)(FW_STATE + 4u * (s)))
#define BUF_L        ((float *)FW_BUF_L)
#define BUF_R        ((float *)(FW_BUF_L + 0x20u))

#define MAGIC  0xD21FE000u
#define SLOTS  6u

typedef struct { unsigned int mag; float g, hp_x, hp_y, lp; } state_t;   /* fits in 0xCC bytes */

static int clampi(int v, int lo, int hi)
{
    return v < lo ? lo : v > hi ? hi : v;
}

/* soft clip: x - x^3/3 up to |x| = 1, flat (2/3) above; no division */
static float soft(float x)
{
    if (x > 1.0f) return 0.6666667f;
    if (x < -1.0f) return -0.6666667f;
    return x - x * x * x * 0.3333333f;
}

void drive_p24(void)
{
    unsigned int s = CURRENT_SLOT;
    state_t *st;
    volatile float *cf;
    float *L = BUF_L, *R = BUF_R;
    float gain, a, target, g, cw, cd;
    int i;

    if (s >= SLOTS)
        return;
    st = (state_t *)STATE(s);
    cf = COEF(s);
    cw = cf[0];
    cd = cf[1];
    gain = 1.0f + 0.4f * (float)clampi(KNOB(s, 0), 0, 100);
    a = 0.13f + 0.0087f * (float)clampi(KNOB(s, 1), 0, 100);       /* one-pole coefficient, 0.13..1 */
    target = 0.01f * (float)clampi(KNOB(s, 2), 0, 150);
    if (st->mag != MAGIC) {                                          /* first call after a load */
        st->mag = MAGIC;
        st->g = target;
        st->hp_x = st->hp_y = st->lp = 0.0f;
    }
    g = st->g;
    for (i = 0; i < 8; i++) {
        float x = (L[i] + R[i]) * 0.5f, y;
        y = x - st->hp_x + 0.995f * st->hp_y;                          /* DC block / tighter lows */
        st->hp_x = x;
        st->hp_y = y;
        y = soft(y * gain) * 1.5f;                                     /* back to about full scale */
        st->lp += a * (y - st->lp);
        g += (target - g) * 0.002f;
        y = st->lp * g * 0.5f;                                         /* 0 dB of a clipped signal is loud */
        L[i] = y * cw + L[i] * cd;
        R[i] = y * cw + R[i] * cd;
    }
    st->g = g;
}
