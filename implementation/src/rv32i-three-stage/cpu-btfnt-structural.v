// Combine the fetch policy from cpu-btfnt.v with the selected Lab 1 JALR adder.
`define STRUCTURAL_JALR
`include "src/rv32i-three-stage/cpu-btfnt.v"
`undef STRUCTURAL_JALR
