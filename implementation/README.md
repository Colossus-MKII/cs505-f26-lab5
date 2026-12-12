# CS 505 Lab 5 · Branch prediction in a three-stage RV32I CPU

**Option 4.** Eight builds of the Lab 2 three-stage RV32I processor cross the fetch policy with the adder used for register-indirect jumps. The two policies are sequential fetch and backward-taken, forward-not-taken (BTFNT). Each design runs the same eleven benchmark images with 256-byte SoC RAM and the same synthesis settings. **Option 6.** An independently implemented C++17 pipeline simulator checks all eight Verilog builds cycle by cycle. It has one timing mode per fetch policy because the four adders compute the same address in the same pipeline stage.

| `JALR` adder | Sequential-fetch build | BTFNT build |
| --- | --- | --- |
| Native Verilog `+` | `native` | `btfnt` |
| Ripple-carry | `ripple` | `btfnt-ripple` |
| Brent–Kung | `brent` | `btfnt-brent` |
| Kogge–Stone | `kogge` | `btfnt-kogge` |

## Reproduce on the course Linux machine

From the extracted submission directory, run

```sh
cd implementation
make reproduce
```

This regenerates the results, raw SoC measurements and `../report.pdf`. The 30 input images are included. Run `make images` first to rebuild them from their assembly. To rebuild the report and `../cs505-lab5.zip` for Gradescope from the existing measurements, use `make package`.

| Command from `implementation/` | Output |
| --- | --- |
| `make rtl` | Eight CPU variants × 30 programs in `results/rtl_cycles.csv`, plus independent predictor wait-state checks in `results/predictor_wait.log` |
| `make model` | C++/RTL comparison of 20 fields on each checked cycle, including resolved prediction outcomes and redirects, in `results/correlation.csv` |
| `make isolated` | Four isolated jump-target timing/area measurements and SAT equivalence checks in `results/isolated.csv` |
| `make ppa` | Eight mapped SoCs and 88 gate-level benchmark runs in `results/ppa/` |
| `make report` | Regenerates tables/plot from the CSVs, checks model/RTL/gate cycle accounting, and typesets `report/report.tex` into `../report.pdf` |

For a smaller run, these commands compare the Brent–Kung pair and write separate output files. The default report uses all eight designs.

```sh
python3 simulator/correlate.py --variants brent btfnt-brent --output /tmp/lab5-brent-correlation.csv
python3 scripts/measure.py --variants brent btfnt-brent --output /tmp/lab5-brent-ppa
```

### Tools

Use GNU Make, Python 3, a C++17 compiler, Icarus Verilog (`iverilog`, `vvp`), and the course Yosys/ABC, OpenSTA, Verilator and ASAP7 library bundle under `/common/users/shared/fluxlab-tools`. For an equivalent installation with the same layout, set `FLUXLAB_TOOLS` to its root. The PDF uses Matplotlib and pdfLaTeX with the packages imported at the start of `report/report.tex`. The optional image build uses the course RISC-V cross-toolchain. A different prefix can be specified with `python3 scripts/build_images.py software/images --tool-prefix /path/to/riscv32-unknown-linux-gnu-`.

The PPA flow creates temporary netlists, waveforms and compiled designs. Set `TMPDIR` to local scratch if appropriate. The default builds two designs concurrently with two compiler jobs each. On a suitable host use, for example, `make reproduce JOBS=4 COMPILE_JOBS=3`.

## What changed

- In `src/rv32i-three-stage/cpu.v`, the `BTFNT` sections implement fetch-time prediction and execute-time recovery. The predictor recognizes legal conditional branches with a negative displacement. On an accepted fetch it selects the predicted next PC and saves the prediction alongside the instruction. A misprediction costs one recovery bubble. JAL/JALR continue to resolve in execute. `build.py` selects the matching wrapper and adder source for each of the eight build names.
- `simulator/pipeline.cpp` implements the sequential and BTFNT policies, forwarding, fixed-latency SoC memory, MMIO and traps. `simulator/trace_tb.v` observes the Verilog SoC. `simulator/correlate.py` identifies the first mismatching edge and field and checks that the two policies produce the same ordered architectural side effects.
- The three `software/instruction-tests/btfnt-*.S` tests cover the four direction/outcome combinations, suppression of wrong-path stores and fetch faults, and a real target bus error. `tests/predictor_wait_tb.v` separately exercises delayed instruction and data responses. Five older instruction-test images require a 1 KiB memory for functional checks. Every timed benchmark runs at 256 bytes.
- The original Lab 1 adders are in `src/adder32/`. `isolated/` proves and measures the masked JALR calculation separately. Within each fetch policy, only the JALR addition varies across the four builds. The branch-prediction target uses its own fetch-stage arithmetic. Compare the two builds on the same row of the configuration table to isolate the effect of prediction.

## Reading the data

The submission includes the original PPA logs in `results/ppa/raw.zip`. To inspect those logs in a fresh copy, run `unzip results/ppa/raw.zip -d results/ppa` from `implementation/`. Both the CSV summaries and the report can be read directly. Running `make ppa` generates fresh logs under `results/ppa/raw/`.

- `results/correlation.csv` uses four mutually exclusive conditional-branch counts. `correct_taken` and `correct_not_taken` are hits. `miss_pred_taken` means taken was predicted and the branch fell through. `miss_pred_not_taken` means fall-through was predicted and the branch was taken. `jumps` counts JAL/JALR separately. Accuracy is undefined for workloads with zero conditional branches. `executed` includes the terminal instruction.
- `results/ppa/designs.csv` contains the minimum period in ns, frequency in MHz, mapped cell area in µm² and the longest path's endpoints. In `results/ppa/raw/<variant>/`, `critical.rpt` is the worst whole-design path and `path-cells.v.txt` identifies mapped instances and connected nets. `ex-inst-to-pc.rpt` is a separate query limited to those two register groups. Raw timing from the ASAP7 library uses ps.
- `results/ppa/workloads.csv` contains cycles, total estimated power in mW, elapsed time in ns and energy in nJ for each benchmark. The matching `.sim.log`, `.power.rpt` and `.power.log` files record pass/cycles, component power in watts, and activity normalization. Total suite runtime and energy are sums over one execution per program. Suite power is total energy divided by total time.

The three-stage SoC, eleven benchmark programs, initial testbench and technology-mapping flow come from Lab 2. The structural adders come from Lab 1. The report is an editable technical draft. The Lab 5 handout asks the student to explain their work and learning in their own words.
