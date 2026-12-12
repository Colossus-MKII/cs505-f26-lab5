// Read-only monitor around the unmodified SoC workload testbench.
module trace_tb;
    tb bench();
    // Count a control transfer only when the execute instruction can advance.
    wire resolves = bench.dut.cpu.ex_valid && !bench.dut.cpu.halted &&
                    bench.dut.cpu.pipeline_advance && !bench.dut.cpu.ex_exception &&
                    !(bench.dut.cpu.mw_valid && bench.dut.cpu.mw_dmem_req &&
                      bench.dut.cpu_dmem_err);
    wire conditional = resolves && bench.dut.cpu.ex_inst[6:0] == 7'h63;
`ifdef TRACE_BTFNT
    wire predicted_taken = conditional && bench.dut.cpu.ex_pred_taken;
`else
    wire predicted_taken = 1'b0;  // The original core fetches sequentially.
`endif
    // The reset release occurs on a falling edge. The values below are stable
    // before the next rising edge, including the final observed trap.
    always @(negedge bench.clock_i) begin
        #1;
        if (bench.reset_ni) begin : sample
            reg [4:0] wb_rd;
            wb_rd = (bench.dut.cpu.mw_valid && bench.dut.cpu.mw_reg_write &&
                     bench.dut.cpu.mw_load_complete &&
                     !(bench.dut.cpu.mw_dmem_req && bench.dut.cpu_dmem_err)) ?
                     bench.dut.cpu.mw_rd : 0;
            $display("EDGE %h %h %h %h %h %h %h %h %h %h %h %h %h %h %h %h %h %h %h %h",
                bench.dut.cpu_imem_addr,
                bench.dut.cpu_imem_req,
                bench.dut.cpu.ex_valid,
                bench.dut.cpu.ex_valid ? bench.dut.cpu.ex_pc : 32'b0,
                bench.dut.cpu.ex_valid ? bench.dut.cpu.ex_inst : 32'b0,
                bench.dut.cpu.mw_valid,
                wb_rd,
                wb_rd != 0 ? bench.dut.cpu.mw_forward_value : 32'b0,
                bench.dut.cpu_dmem_req,
                bench.dut.cpu_dmem_req ? bench.dut.cpu_dmem_addr : 32'b0,
                bench.dut.cpu_dmem_wen,
                bench.dut.cpu_dmem_wen ? bench.dut.cpu_dmem_wstrb : 4'b0,
                bench.dut.cpu_dmem_wen ? bench.dut.cpu_dmem_wdata : 32'b0,
                bench.io_wen_o,
                bench.io_wen_o ? bench.io_data_o : 8'b0,
                bench.exception_vector,
                conditional,
                predicted_taken,
                conditional && bench.dut.cpu.br_compare_taken,
                resolves && bench.dut.cpu.ex_redirect);
        end
    end
endmodule
