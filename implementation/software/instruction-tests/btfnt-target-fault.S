.section .init, "ax"
.align 2
.global entry
entry:
    /* BEQ x0,x0,-4. A correctly predicted backward branch really leaves RAM. */
    .word   0xfe000ee3
    ebreak
