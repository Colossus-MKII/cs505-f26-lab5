.include "software/instruction-tests/test-macros.S"
.section .init, "ax"
.align 2
.global entry
entry:
    /* BNE x0,x0,-2. The predicted address is misaligned and below RAM. */
    .word   0xfe001fe3
    /* BNE x0,x0,-8. This time the wrong-path address is aligned but unmapped. */
    .word   0xfe001ce3
    TEST_PASS
