/*
 * sim_host.c - runs an effect's audio routine (p24) on the PC as the G3 runs it: no arguments,
 * 8 samples per call at 44.1 kHz, float audio in place (L then R), knobs, on/off gains, slot
 * state and work memory in the arrays of sim_mem.h. pedal_sim.py builds it with the effect
 * (SIM_P24 = the routine's name) and drives it:
 *
 *   sim.exe in.f32 out.f32 control.txt
 *
 * in/out: float32 stereo interleaved, a multiple of 8 frames. control.txt, one event per line,
 * in increasing sample order (a sample is applied at the start of the call holding it):
 *   <sample> knob <k> <value>      raw knob value, as the pedal stores it
 *   <sample> on | off              effect on/off, with the firmware's 16 ms ramp of the gains
 * Prints a JSON line with the run's statistics (the PC's time, not the DSP's).
 */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <math.h>
#include "sim_mem.h"

#ifndef SIM_P24
#error "build with -DSIM_P24=<the effect's p24 routine>"
#endif
void SIM_P24(void);

volatile unsigned int sim_slot;
volatile int sim_knobs[SIM_SLOTS * SIM_KNOB_WORDS];
float *volatile sim_coef[SIM_SLOTS];
unsigned int *sim_state[SIM_SLOTS];
unsigned int sim_work[SIM_SLOTS * 3u];
volatile int sim_edit[SIM_SLOTS * SIM_KNOB_WORDS];
float sim_buf[16];

static float coef_mem[SIM_SLOTS][4];
static unsigned int state_mem[SIM_SLOTS][(SIM_STATE_BYTES + 3u) / 4u];

#define RAMP_CALLS 88                 /* 16 ms at 44.1 kHz / 8 samples per call */
#define MAX_EVENTS 100000

typedef struct { long sample; int kind, k, v; } event_t;   /* kind: 0 knob, 1 on, 2 off */

static int read_events(const char *path, event_t *ev)
{
    FILE *f = fopen(path, "r");
    char line[128], what[16];
    int n = 0;
    if (!f) {
        perror(path);
        exit(2);
    }
    while (n < MAX_EVENTS && fgets(line, sizeof line, f)) {
        event_t e = {0, 0, 0, 0};
        if (sscanf(line, "%ld %15s %d %d", &e.sample, what, &e.k, &e.v) < 2)
            continue;
        if (!strcmp(what, "knob")) e.kind = 0;
        else if (!strcmp(what, "on")) e.kind = 1;
        else if (!strcmp(what, "off")) e.kind = 2;
        else continue;
        ev[n++] = e;
    }
    fclose(f);
    return n;
}

int main(int argc, char **argv)
{
    FILE *fi, *fo;
    static event_t ev[MAX_EVENTS];
    float frame[16];
    int nev, e = 0, i, on = 1, ramp = 0, nan_out = 0;
    long sample = 0, calls = 0, clipped = 0;
    float peak = 0.0f, target_w = 1.0f, target_d = 0.0f, step_w = 0.0f, step_d = 0.0f;
    double ticks = 0.0;
    unsigned char *work;
    unsigned int s;

    if (argc != 4) {
        fprintf(stderr, "usage: %s in.f32 out.f32 control.txt\n", argv[0]);
        return 2;
    }
    nev = read_events(argv[3], ev);
    fi = fopen(argv[1], "rb");
    fo = fopen(argv[2], "wb");
    if (!fi || !fo) {
        perror("in/out");
        return 2;
    }

    /* the effect plays in slot 0; the firmware's init zeroes the state on every load */
    for (s = 0; s < SIM_SLOTS; s++) {
        sim_coef[s] = coef_mem[s];
        sim_state[s] = state_mem[s];
    }
    work = (unsigned char *)calloc(SIM_WORK_BYTES + 8u, 1);
    if (!work) return 3;
    work += -(unsigned int)work & 7u;                 /* 8-aligned, as the firmware gives it */
    sim_work[0] = (unsigned int)work;
    sim_work[1] = (unsigned int)work + SIM_WORK_BYTES;
    sim_work[2] = SIM_WORK_BYTES;
    sim_slot = 0;
    coef_mem[0][0] = 1.0f;                            /* on: effect gain 1, dry gain 0 */
    coef_mem[0][1] = 0.0f;

    while (fread(frame, sizeof(float), 16, fi) == 16) {
        clock_t t0;
        while (e < nev && ev[e].sample < sample + 8) {
            if (ev[e].kind == 0) {
                if (ev[e].k >= 0 && ev[e].k < (int)SIM_KNOB_WORDS)
                    sim_knobs[ev[e].k] = ev[e].v;
            } else if ((ev[e].kind == 1) != on) {
                on = ev[e].kind == 1;
                target_w = on ? 1.0f : 0.0f;
                target_d = on ? 0.0f : 1.0f;
                step_w = (target_w - coef_mem[0][0]) * (1.0f / RAMP_CALLS);
                step_d = (target_d - coef_mem[0][1]) * (1.0f / RAMP_CALLS);
                ramp = RAMP_CALLS;
            }
            e++;
        }
        if (ramp > 0) {
            ramp--;
            coef_mem[0][0] = ramp ? coef_mem[0][0] + step_w : target_w;
            coef_mem[0][1] = ramp ? coef_mem[0][1] + step_d : target_d;
        }
        for (i = 0; i < 8; i++) {
            sim_buf[i] = frame[2 * i];
            sim_buf[8 + i] = frame[2 * i + 1];
        }
        t0 = clock();
        SIM_P24();
        ticks += (double)(clock() - t0);
        for (i = 0; i < 8; i++) {
            float l = sim_buf[i], r = sim_buf[8 + i];
            frame[2 * i] = l;
            frame[2 * i + 1] = r;
            if (!isfinite(l) || !isfinite(r)) {
                nan_out++;
                continue;
            }
            if (fabsf(l) > peak) peak = fabsf(l);
            if (fabsf(r) > peak) peak = fabsf(r);
            if (fabsf(l) > 1.0f || fabsf(r) > 1.0f) clipped++;
        }
        fwrite(frame, sizeof(float), 16, fo);
        sample += 8;
        calls++;
    }
    fclose(fi);
    fclose(fo);
    printf("{\"samples\": %ld, \"calls\": %ld, \"seconds_pc\": %.6f, \"peak\": %.6f, "
           "\"clipped\": %ld, \"not_finite\": %d}\n",
           sample, calls, ticks / CLOCKS_PER_SEC, peak, clipped, nan_out);
    return 0;
}
