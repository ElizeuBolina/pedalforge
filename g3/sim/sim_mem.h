/*
 * sim_mem.h - the G3's memory as an effect sees it, on the PC (pedal_sim.py includes it in front
 * of the effect with -include). The simulator is built 32-bit, so a pointer is 4 bytes as on the
 * C674x and the firmware's tables (knobs every 44 B, pointers every 4 B, work every 12 B) keep
 * their layout. The effect's FW_* macros point at these arrays instead of the pedal's addresses;
 * the effect's code is compiled as it is.
 */
#ifndef SIM_MEM_H
#define SIM_MEM_H

#define SIM_SLOTS       6u
#define SIM_KNOB_WORDS  11u                 /* 44 B per slot */
#define SIM_STATE_BYTES 0xCCu               /* slot state in L1D, zeroed by init on every load */
#define SIM_WORK_BYTES  441000u             /* work memory in SDRAM */

extern volatile unsigned int sim_slot;                      /* FW_CURRENT_SLOT */
extern volatile int sim_knobs[SIM_SLOTS * SIM_KNOB_WORDS];  /* FW_KNOBS: + slot*44 + 4*k */
extern float *volatile sim_coef[SIM_SLOTS];                 /* FW_COEF: on/off gains of each slot */
extern unsigned int *sim_state[SIM_SLOTS];                  /* FW_STATE */
extern unsigned int sim_work[SIM_SLOTS * 3u];               /* FW_WORK: {start, end, size} */
extern volatile int sim_edit[SIM_SLOTS * SIM_KNOB_WORDS];   /* FW_EDIT: the patch being edited */
extern float sim_buf[16];                                    /* FW_BUF_L: L[8], then R[8] (+0x20) */

#define FW_CURRENT_SLOT ((unsigned int)&sim_slot)
#define FW_KNOBS        ((unsigned int)sim_knobs)
#define FW_COEF         ((unsigned int)sim_coef)
#define FW_STATE        ((unsigned int)sim_state)
#define FW_WORK         ((unsigned int)sim_work)
#define FW_EDIT         ((unsigned int)sim_edit)
#define FW_BUF_L        ((unsigned int)sim_buf)

/* TI compiler intrinsics that only give the optimizer hints */
#define _nassert(x)     ((void)0)

#endif
