; Replaces the fetch packet at 0xC0025F80 (tuner task, deviation -> B14[93]) with a branch to
; tuner_entry. The MPYLI issued at 0xC0025F78 (N * T) lands in B1:B0 during the NOP 5.
        .sect ".tuner_jump"
        .retain
        .ref    tuner_entry
        B    .S1  tuner_entry
        NOP  5
        NOP
        NOP
        NOP
        NOP
        NOP
        NOP
