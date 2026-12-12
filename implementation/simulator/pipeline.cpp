// Independent, rising-edge model of the three-stage Lab 2 SoC and its dual-ported RAM.
#include <array>
#include <cstdint>
#include <fstream>
#include <iomanip>
#include <iostream>
#include <stdexcept>
#include <string>
#include <vector>

using Word = std::uint32_t;
constexpr Word ram_base = 0x80000000u;
constexpr Word input_port = 0x100, output_port = 0x104;
enum Exception : Word {
    ecall = 1, ebreak = 2, illegal = 4, misaligned_fetch = 8,
    invalid_fetch = 16, invalid_data = 32
};

Word sign_extend(Word value, unsigned width) {
    const Word sign = 1u << (width - 1);
    return (value ^ sign) - sign;
}

Word branch_offset(Word inst) {
    const Word encoded = ((inst >> 31) << 12) | (((inst >> 7) & 1) << 11) |
                         (((inst >> 25) & 63) << 5) | (((inst >> 8) & 15) << 1);
    return sign_extend(encoded, 13);
}

bool predict_taken(Word inst) {
    const Word condition = (inst >> 12) & 7;
    return (inst & 127) == 0x63 && condition != 2 && condition != 3 && (inst >> 31);
}

bool signed_less(Word left, Word right) {
    return (left ^ 0x80000000u) < (right ^ 0x80000000u);
}

Word shift_right(Word value, Word amount, bool arithmetic) {
    const unsigned shift = amount & 31;
    return arithmetic && (value >> 31) ? ~(~value >> shift) : value >> shift;
}

class Memory {
    std::vector<Word> words;
public:
    Memory(const std::string& path, unsigned size) : words(size / 4) {
        std::ifstream stream(path);
        if (!stream) throw std::runtime_error("Cannot open " + path);
        std::string token;
        std::size_t count = 0;
        while (stream >> token) {
            if (token.size() != 8 || token.find_first_not_of("0123456789abcdefABCDEF") != std::string::npos ||
                count == words.size()) throw std::runtime_error("Image is malformed or exceeds configured RAM: " + path);
            words[count++] = static_cast<Word>(std::stoul(token, nullptr, 16));
        }
        if (count == 0) throw std::runtime_error("Empty RAM image");
    }

    bool mapped(Word address) const { return address - ram_base < words.size() * 4; }
    Word read(Word address) const { return words.at((address - ram_base) / 4); }
    void write(Word address, Word data, Word lanes) {
        Word& word = words.at((address - ram_base) / 4);
        for (unsigned i = 0; i < 4; ++i) {
            const Word mask = 0xffu << (8 * i);
            if (lanes & (1u << i)) word = (word & ~mask) | (data & mask);
        }
    }
};

struct Execute {
    bool valid = false;
    Word pc = 0, inst = 0;
    bool predicted_taken = false;
};

struct Writeback {
    bool valid = false;
    Word rd = 0, value = 0;
    bool load = false, store = false;
    Word address = 0, store_value = 0, width = 0;
};

struct Decoded {
    Writeback next;
    bool taken = false, conditional = false, jalr = false;
    Word target = 0, trap = 0;
};

Decoded execute(const Execute& stage, const std::array<Word, 32>& regs) {
    Decoded decoded;
    if (!stage.valid) return decoded;
    const Word inst = stage.inst;
    const Word op = inst & 127, f3 = (inst >> 12) & 7, f7 = inst >> 25;
    const Word a = regs[(inst >> 15) & 31], b = regs[(inst >> 20) & 31];
    const Word imm = sign_extend(inst >> 20, 12);
    auto& w = decoded.next;
    w.valid = true;
    w.rd = (inst >> 7) & 31;
    switch (op) {
    case 0x37: w.value = inst & 0xfffff000; break;  // LUI
    case 0x17: w.value = stage.pc + (inst & 0xfffff000); break;  // AUIPC
    case 0x6f: {  // JAL
        const Word offset = ((inst >> 31) << 20) | (inst & 0xff000) |
                            (((inst >> 20) & 1) << 11) | (((inst >> 21) & 1023) << 1);
        w.value = stage.pc + 4;
        decoded.taken = true;
        decoded.target = stage.pc + sign_extend(offset, 21);
        break;
    }
    case 0x67:  // JALR
        if (f3) { decoded.trap = illegal; break; }
        w.value = stage.pc + 4;
        decoded.jalr = decoded.taken = true;
        decoded.target = (a + imm) & ~Word{1};
        break;
    case 0x63: {
        w.rd = 0;
        decoded.target = stage.pc + branch_offset(inst);
        switch (f3) {
        case 0: decoded.taken = a == b; break;
        case 1: decoded.taken = a != b; break;
        case 4: decoded.taken = signed_less(a, b); break;
        case 5: decoded.taken = !signed_less(a, b); break;
        case 6: decoded.taken = a < b; break;
        case 7: decoded.taken = a >= b; break;
        default: decoded.trap = illegal;
        }
        decoded.conditional = !decoded.trap;
        break;
    }
    case 0x03:
        if (f3 > 5 || f3 == 3) { decoded.trap = illegal; break; }
        w.load = true; w.width = f3; w.address = a + imm;
        break;
    case 0x23:
        if (f3 > 2) { decoded.trap = illegal; break; }
        w.store = true; w.width = f3; w.rd = 0; w.store_value = b;
        w.address = a + sign_extend(((inst >> 25) << 5) | ((inst >> 7) & 31), 12);
        break;
    case 0x13: case 0x33: {  // ALU immediate or register source
        const bool immediate = op == 0x13;
        const Word rhs = immediate ? imm : b;
        const bool alt = f7 == 0x20;
        const bool op_ok = f7 == 0 || (alt && (f3 == 0 || f3 == 5));
        const bool imm_ok = (f3 != 1 && f3 != 5) || f7 == 0 || (alt && f3 == 5);
        if (!(immediate ? imm_ok : op_ok)) { decoded.trap = illegal; break; }
        switch (f3) {
        case 0: w.value = !immediate && alt ? a - b : a + rhs; break;
        case 1: w.value = a << (rhs & 31); break;
        case 2: w.value = signed_less(a, rhs); break;
        case 3: w.value = a < rhs; break;
        case 4: w.value = a ^ rhs; break;
        case 5: w.value = shift_right(a, rhs, alt); break;
        case 6: w.value = a | rhs; break;
        case 7: w.value = a & rhs; break;
        }
        break;
    }
    case 0x73:
        decoded.trap = inst == 0x73 ? ecall : inst == 0x100073 ? ebreak : illegal;
        break;
    default: decoded.trap = illegal;
    }
    if (decoded.trap) w = {};
    return decoded;
}

struct DataAccess {
    Word aligned = 0, result = 0, lanes = 0, data = 0;
    bool error = false;
};

DataAccess memory_access(const Memory& ram, const Writeback& w) {
    DataAccess access;
    if (!w.load && !w.store) return access;
    access.aligned = w.address & ~Word{3};
    const unsigned lane = w.address & 3;
    const bool in_ram = ram.mapped(access.aligned);
    access.error = !in_ram && access.aligned != input_port && access.aligned != output_port;
    if (w.load) {
        const Word raw = in_ram ? ram.read(access.aligned) : 0x21u;
        const Word shifted = raw >> (lane * 8);
        switch (w.width) {
        case 0: access.result = sign_extend(shifted & 0xff, 8); break;
        case 1: access.result = sign_extend(shifted & 0xffff, 16); break;
        case 2: access.result = shifted; break;
        case 4: access.result = shifted & 0xff; break;
        case 5: access.result = shifted & 0xffff; break;
        }
    } else {
        switch (w.width) {
        case 0: access.lanes = 1u << lane; access.data = (w.store_value & 0xff) * 0x01010101u; break;
        case 1: access.lanes = lane >= 2 ? 12 : 3; access.data = (w.store_value & 0xffff) * 0x00010001u; break;
        case 2: access.lanes = 15; access.data = w.store_value; break;
        }
    }
    return access;
}

// The monitor samples just before the active edge, as the unmodified SoC testbench does.
void trace_edge(Word pc, bool fetch, const Execute& ex, const Writeback& mw,
                Word rd, Word write_value, const DataAccess& access, bool output, Word exception,
                bool conditional, bool taken, bool redirect) {
    const std::array<Word, 20> values = {
        pc, fetch, ex.valid, ex.valid ? ex.pc : 0, ex.valid ? ex.inst : 0, mw.valid,
        rd, rd ? write_value : 0, mw.load || mw.store, (mw.load || mw.store) ? access.aligned : 0,
        mw.store, mw.store ? access.lanes : 0, mw.store ? access.data : 0,
        output, output ? access.data & 0xff : 0, exception,
        conditional, conditional && ex.predicted_taken, conditional && taken, redirect
    };
    std::cout << "EDGE" << std::hex;
    for (Word value : values) std::cout << ' ' << value;
    std::cout << std::dec << '\n';
}

void simulate(const std::string& image, unsigned ram_bytes, bool trace, bool btfnt) {
    Memory ram(image, ram_bytes);
    std::array<Word, 32> regs{};
    Word pc = ram_base, exception = 0, pending = 0;
    Execute ex;
    Writeback mw;
    unsigned executed = 0, redirects = 0, jalr_count = 0, outputs = 0, last_output = 0;
    for (unsigned cycle = 1; cycle <= 200000; ++cycle) {
        const DataAccess access = memory_access(ram, mw);
        const Word rd = mw.valid && !access.error ? mw.rd : 0;
        const Word wb = mw.load ? access.result : mw.value;
        // MW bypass supplies this edge's operands before EX computes its result.
        if (rd) regs[rd] = wb;
        const Decoded decoded = execute(ex, regs);
        // A conditional direction mismatch costs one bubble, even for a target of PC+4.
        // Jumps use the same EX correction as the baseline (never predicted).
        const bool redirect = decoded.taken != ex.predicted_taken;
        const bool fetch = !exception && !pending && !decoded.trap && !redirect;
        const bool older_data_fault = mw.valid && access.error;
        const bool resolves = ex.valid && !decoded.trap && !older_data_fault && !exception;
        const bool output = mw.store && access.aligned == output_port && !exception;
        if (trace) trace_edge(pc, fetch, ex, mw, rd, wb, access, output, exception,
                              resolves && decoded.conditional, decoded.taken, resolves && redirect);
        if (exception) {
            std::cout << "SUMMARY " << cycle << ' ' << executed << ' ' << redirects << ' '
                      << jalr_count << ' ' << exception << ' ' << outputs << ' ' << last_output << '\n';
            return;
        }
        if (output) { ++outputs; last_output = access.data & 0xff; }
        if (ex.valid && !older_data_fault) {
            ++executed;  // includes EX ECALL/EBREAK/illegal traps
            redirects += redirect;
            jalr_count += decoded.jalr;
        }
        Execute next;
        if (pending && !ex.valid) { exception = pending; pending = 0; }
        else if (older_data_fault) exception = invalid_data;
        else if (decoded.trap) exception = decoded.trap;
        else if (redirect) pc = decoded.taken ? decoded.target : ex.pc + 4;
        else if (fetch) {
            if ((pc & 3) != 0) pending = misaligned_fetch;
            else if (!ram.mapped(pc)) pending = invalid_fetch;
            else {
                const Word inst = ram.read(pc);
                const bool predict = btfnt && predict_taken(inst);
                next = {true, pc, inst, predict};
                pc += predict ? branch_offset(inst) : 4u;
            }
        }
        // Both RAM ports read old contents before the synchronous store takes effect.
        if (mw.store && ram.mapped(access.aligned))
            ram.write(access.aligned, access.data, access.lanes);
        mw = older_data_fault ? Writeback{} : decoded.next;
        ex = next;
    }
    throw std::runtime_error("Execution exceeded 200000 cycles");
}

int main(int argc, char** argv) {
    if (argc < 2 || argc > 5) {
        std::cerr << "Usage: pipeline_sim PROGRAM.hex [--trace] [--btfnt] [--ram=256|--ram=1024]\n";
        return 2;
    }
    try {
        bool trace = false, btfnt = false;
        unsigned ram_bytes = 256;
        for (int i = 2; i < argc; ++i) {
            const std::string option = argv[i];
            if (option == "--trace") trace = true;
            else if (option == "--btfnt") btfnt = true;
            else if (option == "--ram=256") ram_bytes = 256;
            else if (option == "--ram=1024") ram_bytes = 1024;
            else throw std::runtime_error("Unknown option: " + option);
        }
        simulate(argv[1], ram_bytes, trace, btfnt);
    }
    catch (const std::exception& e) { std::cerr << e.what() << '\n'; return 1; }
}
