#!/usr/bin/env python3
"""Cycle-by-cycle comparison of an independent C++ simulator and the Verilog SoC."""
import argparse
import csv
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from build import BENCHMARKS, TB, VARIANTS, predicted, sources
from scripts.verify_rtl import EXPECTED_EXCEPTIONS

FIELDS = ("fetch_pc", "fetch_req", "ex_valid", "ex_pc", "ex_instruction", "mw_valid",
          "write_register", "write_value", "data_req", "data_address", "data_write",
          "write_lanes", "store_data", "mmio_write", "mmio_byte", "exception",
          "resolved_conditional", "predicted_taken", "actual_taken", "redirect")
HEADER = ("variant", "program", "kind", "model_cycles", "rtl_cycles", "matching_edges",
          "executed", "redirects", "jalr", "exception_vector", "outputs", "result_byte", "ram_bytes",
          "branches", "correct_taken", "correct_not_taken", "miss_pred_taken",
          "miss_pred_not_taken", "jumps")


def run(argv, cwd=ROOT):
    job = subprocess.run(argv, cwd=cwd, text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    if job.returncode:
        raise RuntimeError(f"{argv[0]} failed:\n{job.stdout[-3000:]}")
    return job.stdout


def edges(output):
    result = [tuple(int(v, 16) for v in line.split()[1:])
              for line in output.splitlines() if line.startswith("EDGE ")]
    if not result or any(len(edge) != len(FIELDS) for edge in result):
        raise RuntimeError("Incomplete pipeline monitor output")
    return result


def architecture(trace):
    """Discard timing while preserving the in-order architectural effects."""
    events = []
    for edge in trace:
        _, _, _, _, _, _, rd, value, _, addr, store, lanes, data, out, byte, trap, *_ = edge
        if rd:
            events.append(("register", rd, value))
        if store:
            events.append(("store", addr, lanes, data))
        if out:
            events.append(("output", byte))
        if trap:
            events.append(("exception", trap))
    return events


def prediction_counts(trace):
    # The four direction bins count only resolved, legal conditional branches.
    # JAL and JALR always cause one EX redirect and are outside the denominator.
    outcomes = [[0, 0], [0, 0]]
    jumps = 0
    for edge in trace:
        branch, predicted, taken, redirect = edge[-4:]
        if branch:
            if redirect != (predicted != taken):
                raise RuntimeError("Resolved branch correction disagrees with its direction")
            outcomes[predicted][taken] += 1
        elif redirect:
            if edge[4] & 0x7f not in (0x6f, 0x67):
                raise RuntimeError("Unexpected unconditional redirect")
            jumps += 1
    (correct_not_taken, miss_pred_not_taken), (miss_pred_taken, correct_taken) = outcomes
    branches = sum(outcomes[0]) + sum(outcomes[1])
    return (branches, correct_taken, correct_not_taken, miss_pred_taken, miss_pred_not_taken, jumps)


def compare(model_edges, rtl_edges, program):
    for index, (a, b) in enumerate(zip(model_edges, rtl_edges), 1):
        if a != b:
            differences = ", ".join(f"{field} model={x:#x} rtl={y:#x}"
                                    for field, x, y in zip(FIELDS, a, b) if x != y)
            raise RuntimeError(f"{program} diverged on edge {index}: {differences}")
    if len(model_edges) != len(rtl_edges):
        raise RuntimeError(f"{program} trace lengths: model {len(model_edges)}, RTL {len(rtl_edges)}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--variants", nargs="+", choices=VARIANTS, default=list(VARIANTS))
    parser.add_argument("--output", type=Path, default=ROOT / "results/correlation.csv")
    args = parser.parse_args()
    if len(args.variants) != len(set(args.variants)):
        parser.error("select each hardware configuration only once")
    images = sorted((ROOT / "software/images").glob("*.hex"))
    sizes = {p: 256 if len(p.read_text().split()) * 4 <= 256 else 1024 for p in images}
    if not images or not set(BENCHMARKS).issubset({p.stem for p in images}):
        raise RuntimeError("Packaged benchmark images are missing")
    rows = []
    with tempfile.TemporaryDirectory(prefix="lab5-pipeline-") as temporary:
        scratch = Path(temporary)
        model = scratch / "pipeline_sim"
        run([os.environ.get("CXX", "c++"), "-std=c++17", "-O2", "-Wall", "-Wextra",
             "-pedantic", "simulator/pipeline.cpp", "-o", model])
        references = {}
        policies = (False, True) if any(predicted(v) for v in args.variants) else (False,)
        for image in images:
            for btfnt in policies:
                command = [model, image, "--trace", f"--ram={sizes[image]}"]
                if btfnt:
                    command.append("--btfnt")
                out = run(command)
                summary = tuple(map(int, re.search(r"^SUMMARY (.+)$", out, re.M)[1].split()))
                model_edges = edges(out)
                if len(model_edges) != summary[0]:
                    raise RuntimeError(f"Simulator emitted an incomplete trace for {image.name}")
                if btfnt and architecture(model_edges) != architecture(references[image, False][0]):
                    raise RuntimeError(f"Branch prediction changed architectural effects for {image.name}")
                references[image, btfnt] = (model_edges, summary)
        # Match the functional verification configuration for oversized instruction tests.
        extended = scratch / "extended"
        shutil.copytree(ROOT / "src", extended / "src")
        config = extended / "src/rv32i-memory/config.vh"
        updated, n = re.subn(r"(RAM_SIZE_BYTES\s*=\s*)256;", r"\g<1>1024;", config.read_text())
        if n != 1:
            raise RuntimeError("Failed to select 1 KiB for extended instruction tests")
        config.write_text(updated)
        for variant in args.variants:
            btfnt = predicted(variant)
            binaries = {}
            for size, cwd in ((256, ROOT), (1024, extended)):
                binary = scratch / f"{variant}-{size}.vvp"
                defines = ["-DTRACE_BTFNT"] if btfnt else []
                run(["iverilog", "-g2012", "-s", "trace_tb", "-o", binary, *defines, *sources(variant),
                     TB, ROOT / "simulator/trace_tb.v"], cwd=cwd)
                binaries[size] = binary
            for image in images:
                name = image.stem
                argv = ["vvp", binaries[sizes[image]], f"+hex={image}", "+max_cycles=200000"]
                if name in EXPECTED_EXCEPTIONS:
                    argv.append("+expect_exception=" + EXPECTED_EXCEPTIONS[name])
                out = run(argv)
                passed = re.search(r"^TEST_RESULT PASS cycles=(\d+)$", out, re.M)
                if not passed:
                    raise RuntimeError(f"Verilog test failed: {name}\n{out[-800:]}")
                rtl_cycles = int(passed[1])
                rtl_edges = edges(out)
                model_edges, summary = references[image, btfnt]
                compare(model_edges, rtl_edges, f"{variant}/{name}")
                if len(rtl_edges) != rtl_cycles:
                    raise RuntimeError(f"RTL reported {rtl_cycles} cycles but traced {len(rtl_edges)}")
                cycles, executed, redirects, jalr, exception, outputs, byte = summary
                kind = "benchmark" if name in BENCHMARKS else "directed"
                counts = prediction_counts(rtl_edges)
                _, correct_taken, correct_not_taken, miss_pred_taken, miss_pred_not_taken, jumps = counts
                if btfnt and name == "rv32i-btfnt-directions" and not all(
                        (correct_taken, correct_not_taken, miss_pred_taken, miss_pred_not_taken)):
                    raise RuntimeError("The direction test must exercise all four prediction outcomes")
                if redirects != miss_pred_taken + miss_pred_not_taken + jumps:
                    raise RuntimeError(f"Wrong redirect count for {variant}/{name}")
                if kind == "benchmark" and cycles != executed + redirects + 2:
                    raise RuntimeError(f"Unexplained stall in {variant}/{name}")
                rows.append((variant, name, kind, cycles, rtl_cycles, len(rtl_edges), executed,
                             redirects, jalr, f"0x{exception:02x}", outputs, byte, sizes[image], *counts))
            print(f"{variant}: matched every monitored signal for {len(images)} programs", flush=True)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile("w", dir=args.output.parent, newline="", delete=False) as output:
        writer = csv.writer(output)
        writer.writerow(HEADER)
        writer.writerows(rows)
    Path(output.name).replace(args.output)
    print(f"Compared {sum(r[5] for r in rows):,} edges in {len(rows)} runs; saved {args.output}")


if __name__ == "__main__":
    main()
