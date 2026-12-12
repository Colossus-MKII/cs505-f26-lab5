// Standalone JALR arithmetic with the same architectural operands as the CPU.
module target(input [31:0] base, input [11:0] immediate, output [31:0] target_pc);
    wire [31:0] displacement = {{20{immediate[11]}}, immediate};
    wire [31:0] sum;
`ifdef STRUCTURAL_TARGET
    adder32 add(.a(base), .b(displacement), .cin(1'b0), .sum(sum), .cout());
`else
    assign sum = base + displacement;
`endif
    assign target_pc = {sum[31:1], 1'b0};
endmodule
