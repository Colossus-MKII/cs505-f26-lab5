.include "software/instruction-tests/test-macros.S"

.option norelax
.section .init, "ax"
.align 2
.global entry
entry:
    /* 0x7fffffff + 34 = 0x80000021. JALR clears bit 0 and goes to +0x20. */
    li      t0, 0x7fffffff
    jalr    t1, 34(t0)
bad_link:
    ebreak

    .org 0x20
    la      t2, bad_link
    bne     t1, t2, failed

    /* A sign-extended negative displacement must reach an earlier address. */
    j       backward_jump
backward_target:
    TEST_PASS
backward_jump:
    la      t0, backward_target
    addi    t0, t0, 127
    jalr    zero, -126(t0)
failed:
    TEST_FAIL 610
