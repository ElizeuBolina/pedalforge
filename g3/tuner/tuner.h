/* tuner.h - state shared by tuner.c (task: measurement -> needle) and gauge.c (display) */
#ifndef TUNER_H
#define TUNER_H

typedef struct {
    unsigned magic;          /* "TUN1", to find the block in RAM */
    float cents;             /* last measurement, cents (+ = sharp) */
    float smooth;            /* averaged, cents: what the meter shows */
    int key;                 /* note + 12 * octave of the average (-1 = none) */
    int green;               /* 1 while in the centre */
    int pos;                 /* last position written to B14[93] */
    int drawn;               /* gauge.c: gauge_key of the last drawing */
    int settle;              /* readings still hidden after a pluck / note change (attack) */
    int want;                /* gauge_key of the last reading: what gauge.c draws */
} TunerState;

extern far volatile TunerState tuner_state;

/* firmware 2.10 addresses */
#define TUNER_TYPE   (*(volatile int *)0xC00C3E04)   /* 0 = chromatic, 1.. = GUITAR, OPEN A/D/E/G, DADGAD */
#define DISP_NOTE    (*(volatile int *)0xC00C0EF0)   /* tuner screen state [0]: note 0..11 (0 = A), 12 = none */
#define DISP_COPY1   (*(volatile int *)0xC00C0F00)   /* copy of state [1]: the screen redraws when they differ */
#define B14_OCTAVE   (*(volatile int *)0xC00D7C74)   /* B14[94]: octave index of the measurement */

#define CAL_VALUE    (*(volatile int *)0xC00C3DF4)   /* TUNER CALIBRATION 0..10: A4 = 435 + n Hz */

static inline int gauge_key(float smooth, int green, int settle)   /* what the gauge shows */
{
    int c = (int)(smooth + (smooth < 0.0f ? -0.5f : 0.5f));
    if (settle)
        return 0x7FFF0000;
    if (c > 50) c = 50;
    if (c < -50) c = -50;
    return c * 2 + (green ? 1 : 0);
}

#endif
