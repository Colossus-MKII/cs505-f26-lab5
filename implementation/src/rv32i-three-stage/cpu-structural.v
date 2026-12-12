// Use the same CPU source for each technology-mapped JALR adder.
`define STRUCTURAL_JALR
`include "src/rv32i-three-stage/cpu.v"
`undef STRUCTURAL_JALR
