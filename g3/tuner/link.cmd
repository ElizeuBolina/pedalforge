/* tuner hook: its new section at 0xC0105000 (FREE_RAM, between the 372 MHz hook at 0xC0100000
   and the NAM/CabIR section at 0xC0108000) and the branch packet at 0xC0025F80 */
MEMORY
{
    JUMP:  o = 0xC0025F80, l = 0x20
    TUNER: o = 0xC0105000, l = 0x1000
}
SECTIONS
{
    .tuner_jump > JUMP
    .tuner > TUNER
    {
        tuner_entry.obj(.tuner_entry)
        gauge_entry.obj(.tuner_entry)
        *(.text)
        *(.const)
        *(.rodata)
        *(.switch)
        *(.fardata)
        *(.far)
        *(.neardata)
        *(.bss)
        *(.tuner_data)
    }
}
