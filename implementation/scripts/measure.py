#!/usr/bin/env python3
"""Measure ASAP7 SoC timing, area and workload energy across CPU variants."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import csv
import gzip
import math
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from build import BENCHMARKS, SDC, TB, VARIANTS, predicted, sources

FLUX = Path(os.environ.get("FLUXLAB_TOOLS", "/common/users/shared/fluxlab-tools")).resolve()
YOSYS = FLUX / "yosys-0.69/bin/yosys"
STA = FLUX / "opensta-2.2.0/bin/sta"
VERILATOR = FLUX / "verilator-nightly6oct/bin/verilator"
LIB_STEM = "asap7sc7p5t_ALL_LVT_TT_nldm_211120"
LIB = FLUX / "techlibs" / (LIB_STEM + ".lib.gz")
CELLS = FLUX / "techlibs" / (LIB_STEM + ".v")


def run(command, cwd, log, **env):
    with log.open("w") as stream:
        result = subprocess.run(command, cwd=cwd, env={**os.environ, **env},
                                stdout=stream, stderr=subprocess.STDOUT)
    if result.returncode:
        raise RuntimeError(f"{command[0]} failed. See {log}\n" + log.read_text()[-2000:])


def run_sta(script, stage, log, env):
    run([STA, "-no_splash", "-exit", "scripts/" + script], stage, log, **env)
    if "Error:" in log.read_text():
        raise RuntimeError(f"OpenSTA error: {log}")


def map_design(variant, stage, out):
    for directory in ("scripts", "src"):
        (stage / directory).symlink_to(ROOT / directory, target_is_directory=True)
    net = stage / "netlist.v"
    synth_log = stage / "synthesis.log"
    run([YOSYS, "-c", "scripts/yosys.tcl"], stage, synth_log,
        TMPDIR="/tmp", SYNTH_OUTDIR=str(stage), SYNTH_TECHLIB_FILE=str(LIB),
        SYNTH_SOURCE_FILES=" ".join(sources(variant)), SYNTH_TOP_NAME="soc",
        SYNTH_NETLIST_FILE=str(net), SYNTH_FLATTEN_EARLY="1")
    synth = synth_log.read_text()
    area = float(re.findall(r"Chip area for module .*?:\s*([\d.]+)", synth)[-1])
    with gzip.open(out / "synthesis.log.gz", "wb") as compressed:
        compressed.write(synth.encode())
    env = dict(STA_OUTDIR=str(stage), STA_SOURCE_FILES=str(net), STA_TOP_NAME="soc",
               STA_TECHLIB_FILE=str(LIB), STA_SDC_FILE=str(SDC), STA_CLOCK_PERIOD="0")
    run_sta("opensta-timing.tcl", stage, stage / "timing.log",
            {**env, "STA_TIMING_REPORT_NAME": "period.rpt"})
    if not re.search(r"time\s+1ps\b", (stage / "units.log").read_text()):
        raise ValueError("Expected ASAP7 time unit of 1 ps")
    period_ps = float((stage / "period.rpt").read_text())
    path = (stage / "timing-longest-paths.rpt").read_text().split("\n\nStartpoint:", 1)[0]
    if abs(-float(re.search(r"([-\d.]+)\s+slack \(VIOLATED\)", path)[1]) - period_ps) > 0.02:
        raise ValueError("Path report does not match the reported period")
    (out / "critical.rpt").write_text(path.strip() + "\n")
    shutil.copyfile(stage / "ex-inst-to-pc.rpt", out / "ex-inst-to-pc.rpt")
    # Connect the mapped endpoint cell names to the original RTL wire names.
    mapped = net.read_text()
    endpoints = {}
    with (out / "path-cells.v.txt").open("w") as cells_file:
        for label in ("Startpoint", "Endpoint"):
            inst = re.search(r"^" + label + r": (\S+)", path, re.M)[1]
            endpoints[label] = inst
        insts = dict.fromkeys(re.findall(r"[\^v] (\S+?)/\w+ \(", path))
        for inst in insts:
            match = re.search(r"^  \w+ \\?" + re.escape(inst) + r"\s*\(\n.*?^  \);", mapped, re.M | re.S)
            if match:
                cells_file.write(match[0] + "\n")
    desc = dict(variant=variant, area_um2=area, period_ns=period_ps / 1000,
                fmax_mhz=1e6 / period_ps, startpoint=endpoints["Startpoint"], endpoint=endpoints["Endpoint"])
    print(f"{variant}: {area:.3f} um2, {period_ps:.3f} ps", flush=True)
    return desc, {**env, "STA_CLOCK_PERIOD": str(period_ps), "STA_TB_DUT_NAME": "tb"}


def compile_design(stage, jobs):
    run([VERILATOR, "-j", str(jobs), "-Wno-fatal", "--cc", "--binary", "--build",
         "--Mdir", "obj", "--trace", "--trace-depth", "2", "--trace-underscore",
         "-DFUNCTIONAL", "-DUNIT_DELAY", "-MAKEFLAGS", "OPT_FAST=-O1 OPT_SLOW=-O0",
         "netlist.v", TB, CELLS, "scripts/verilator.vlt", "--top-module", "tb"],
        stage, stage / "compile.log")
    return stage / "obj/Vtb"


def workload(name, binary, stage, out, env, desc):
    trace = stage / (name + ".vcd")
    sim_log = out / (name + ".sim.log")
    run([binary, f"+hex={ROOT / 'software/images' / (name + '.hex')}",
         "+max_cycles=200000", f"+vcd={trace}"], stage, sim_log)
    sim = sim_log.read_text()
    matches = re.findall(r"^TEST_RESULT PASS cycles=(\d+)\s*$", sim, re.M)
    if len(matches) != 1 or "TEST_RESULT FAIL" in sim:
        raise RuntimeError(f"Failed benchmark: {sim_log}")
    cycles = int(matches[0])
    log = out / (name + ".power.log")
    power_file = name + ".power.rpt"
    run_sta("opensta-power.tcl", stage, log, {**env, "STA_POWER_TYPE": "1",
            "STA_VCD_FILENAME": str(trace), "STA_POWER_REPORT_NAME": power_file})
    trace.unlink()
    log_text = log.read_text()
    pins = int(re.search(r"Annotated (\d+) pin activities", log_text)[1])
    if pins <= 0 or "VCD activity normalized" not in log_text:
        raise ValueError(f"VCD annotation check failed: {log}")
    shutil.copyfile(stage / power_file, out / power_file)
    power_text = (out / power_file).read_text()
    total = re.search(r"^Total\s+(.+)$", power_text, re.M)[1].split()
    if "Power (Watts)" not in power_text or total[-1] != "100.0%":
        raise ValueError(f"Incomplete power report: {power_file}")
    internal, switching, leakage, watts = map(float, total[:4])
    if watts <= 0 or not math.isclose(internal + switching + leakage, watts, rel_tol=2e-6):
        raise ValueError(f"Invalid power totals: {power_file}")
    time_ns = cycles * desc["period_ns"]
    print(f"{desc['variant']}/{name}: {cycles} cycles, {watts * 1000:.4f} mW", flush=True)
    return dict(variant=desc["variant"], workload=name, cycles=cycles, power_mw=watts * 1000,
                time_ns=time_ns, energy_nj=watts * time_ns, annotated_pins=pins)


def write_csv(file, rows):
    temporary = file.with_suffix(".tmp")
    with temporary.open("w", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=rows[0])
        writer.writeheader()
        writer.writerows(rows)
    temporary.replace(file)


def measure(variant, run_dir, args):
    stage = run_dir / variant
    stage.mkdir()
    out = args.output / "raw" / variant
    out.mkdir(parents=True, exist_ok=True)
    desc, env = map_design(variant, stage, out)
    write_csv(out / "design.csv", [desc])
    binary = compile_design(stage, args.compile_jobs)
    rows = [workload(name, binary, stage, out, env, desc) for name in BENCHMARKS]
    write_csv(out / "workloads.csv", rows)
    return desc, rows


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / "results/ppa")
    parser.add_argument("--scratch", type=Path, help="Parent directory for temporary build products")
    parser.add_argument("--jobs", type=int, default=2, help="Number of simultaneous variants")
    parser.add_argument("--compile-jobs", type=int, default=2, help="Compiler processes per variant")
    parser.add_argument("--variants", nargs="+", choices=VARIANTS, default=list(VARIANTS),
                        help="Designs to measure. Summary CSVs contain only the selected designs.")
    args = parser.parse_args()
    if min(args.jobs, args.compile_jobs) < 1:
        parser.error("job counts must be positive")
    if len(set(args.variants)) != len(args.variants):
        parser.error("select each variant only once")
    args.output = args.output.resolve()
    args.output.mkdir(parents=True, exist_ok=True)
    if args.scratch:
        args.scratch.mkdir(parents=True, exist_ok=True)
    for path in (YOSYS, STA, VERILATOR, LIB, CELLS):
        if not path.is_file():
            parser.error(f"Missing tool or library {path}. Set FLUXLAB_TOOLS to the course tool bundle.")
    stage = Path(tempfile.mkdtemp(prefix="jalr-ppa-", dir=args.scratch))
    print(f"Working directory {stage}", flush=True)
    with ThreadPoolExecutor(max_workers=args.jobs) as executor:
        results = list(executor.map(lambda v: measure(v, stage, args), args.variants))
    designs = [d for d, _ in results]
    rows = [r for _, group in results for r in group]
    # Adder choice can affect cycle time. Only fetch policy affects cycle count.
    counts = {}
    for row in rows:
        key = (predicted(row["variant"]), row["workload"])
        expected = counts.setdefault(key, row["cycles"])
        if row["cycles"] != expected:
            raise ValueError(f"{row['variant']} / {row['workload']}: measured "
                             f"{row['cycles']} cycles, expected {expected} for this fetch policy")
    write_csv(args.output / "designs.csv", designs)
    write_csv(args.output / "workloads.csv", rows)
    shutil.rmtree(stage)
    print(f"Verified {len(rows)} gate-level runs; tables in {args.output}")


if __name__ == "__main__":
    main()
