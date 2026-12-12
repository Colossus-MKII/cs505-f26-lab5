`timescale 1ns/1ps
// A CPU-port fixture with independent instruction and data response delays.
module predictor_wait_tb;
    localparam [31:0] BASE = 32'h8000_0000;
    localparam [31:0] BACKWARD_BRANCH = 32'hfe01_1ee3; // bne x2,x0,-4
    reg clock = 0;
    always #5 clock = !clock;
    reg reset_n = 0;
    initial begin
        repeat (2) @(negedge clock);
        reset_n = 1;
    end

    integer cycles = 0, if_waits = 0, data_waits = 0, age = 0;
    integer loads = 0, stores = 0, resolved = 0, corrections = 0;
    wire [31:0] fetch_pc, data_addr, write_data, exception;
    wire fetch_req, data_req, data_write;
    wire [3:0] byte_en;
    wire fetch_valid = fetch_req && ((fetch_pc != BASE) || (if_waits == 3));
    wire data_valid = data_req && (data_write || (age == 3));
    // Until each load responds, drive the opposite value to the eventual reply.
    wire [31:0] load_result = (loads == 0) ? 32'd1 : 32'd0;
    wire [31:0] read_data = data_valid ? load_result : (load_result ^ 32'd1);
    reg [31:0] instruction;
    always @* begin
        if (!fetch_valid)
            instruction = BACKWARD_BRANCH; // tempting direction and target on invalid data
        else case (fetch_pc - BASE)
            0:  instruction = 32'h1000_0093; // addi x1,x0,0x100
            4:  instruction = 32'h0000_a103; // lw x2,0(x1)
            8:  instruction = BACKWARD_BRANCH;
            12: instruction = 32'h0010_0193; // addi x3,x0,1
            16: instruction = 32'h0030_a223; // sw x3,4(x1)
            20: instruction = 32'h0010_0073; // ebreak
            default: instruction = 32'hffff_ffff;
        endcase
    end

    rv32i_three_stage dut (
        .clock_i(clock), .reset_ni(reset_n), .exception_vector_o(exception),
        .ex_valid(), .mw_is_load(),
        .imem_addr_o(fetch_pc), .imem_req_o(fetch_req),
        .imem_valid_i(fetch_valid), .imem_data_i(instruction), .imem_err_i(1'b0),
        .dmem_addr_o(data_addr), .dmem_req_o(data_req), .dmem_wen_o(data_write),
        .dmem_wstrb_o(byte_en), .dmem_wdata_o(write_data),
        .dmem_valid_i(data_valid), .dmem_rdata_i(read_data), .dmem_err_i(1'b0)
    );

    always @(posedge clock) if (reset_n) begin
        cycles <= cycles + 1;
        if (cycles > 50) $fatal(1, "timeout");
        if (fetch_req && !fetch_valid) begin
            if (fetch_pc !== BASE || dut.ex_valid !== 0 || dut.ex_pred_taken !== 0)
                $fatal(1, "invalid instruction response modified predictor state");
            if_waits <= if_waits + 1;
        end
        if (data_req && !data_write) begin
            // The younger branch must stay in EX until its older load can forward.
            if (data_addr !== 32'h100 || fetch_pc !== BASE + 4 ||
                dut.ex_pc !== BASE + 8 || dut.ex_valid !== 1 || dut.ex_pred_taken !== 1)
                $fatal(1, "lost load, speculative PC, or held branch prediction");
            if (!data_valid) begin
                if (fetch_req !== 0) $fatal(1, "fetched during a data stall");
                data_waits <= data_waits + 1;
                age <= age + 1;
            end else begin
                // First backward branch is taken. The second must recover to PC+4.
                if (loads >= 2 || dut.ex_redirect !== (loads == 1) ||
                    fetch_req !== (loads == 0))
                    $fatal(1, "incorrect recovery on a forwarded load");
                loads <= loads + 1;
                resolved <= resolved + 1;
                corrections <= corrections + dut.ex_redirect;
                age <= 0;
            end
        end
        if (data_req && data_write && data_valid) begin
            if (data_addr !== 32'h104 || byte_en !== 4'hf || write_data !== 32'd1)
                $fatal(1, "wrong result store");
            stores <= stores + 1;
        end
        if (exception != 0) begin
            if (exception !== 32'h2 || if_waits != 3 || data_waits != 6 ||
                loads != 2 || stores != 1 || resolved != 2 || corrections != 1)
                $fatal(1, "unexpected trap, results or handshake counts");
            $display("WAIT_RESULT PASS if_waits=%0d data_waits=%0d loads=%0d stores=%0d resolved=%0d corrections=%0d",
                     if_waits, data_waits, loads, stores, resolved, corrections);
            $finish;
        end
    end
endmodule
