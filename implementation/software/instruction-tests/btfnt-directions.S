.include "software/instruction-tests/test-macros.S"
.option norelax
.section .init, "ax"
.align 2
.global entry
entry:
    li      t0, 0x104            /* MMIO result port. */
    li      t1, 99
    li      t2, 0x800000f8       /* Scratch word outside the program. */
    sw      zero, 0(t2)
    li      t3, 3
    li      t4, 0
    j       count
wrong_mmio:
    sw      t1, 0(t0)
    ebreak
count:
    addi    t4, t4, 1
    blt     t4, t3, count        /* Backward taken twice, then fall through. */
    bne     t4, t3, wrong_mmio   /* Backward not taken. Suppress the MMIO write. */
    beq     t4, t3, verify       /* Forward taken. Suppress the RAM write. */
    sw      t1, 0(t2)
verify:
    lw      t5, 0(t2)
    bne     t5, zero, fail       /* Forward not taken, uses the forwarded load. */
    TEST_PASS
fail:
    TEST_FAIL 620
