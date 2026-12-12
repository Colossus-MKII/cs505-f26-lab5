// The miter compares complete jump destinations for every base and immediate.
module check_target(input [31:0] base, input [11:0] immediate, output mismatch);
    wire [31:0] actual;
    wire [31:0] expected = (base + {{20{immediate[11]}}, immediate}) & 32'hffff_fffe;
    target dut(.base(base), .immediate(immediate), .target_pc(actual));
    assign mismatch = |(expected ^ actual);
endmodule
