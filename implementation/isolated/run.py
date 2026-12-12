"""Prove the structural JALR targets and time the four isolated blocks."""
import csv
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from build import ADDER_VARIANTS


def run(argv, env, log):
    with log.open("w") as out:
        subprocess.run(argv, cwd=ROOT, env={**os.environ, **env}, stdout=out,
                       stderr=subprocess.STDOUT, check=True)
    result = log.read_text()
    if re.search(r"^Error:", result, re.M):
        raise RuntimeError(result[-1500:])
    return result


def measure(variant, adder, work, tools):
    yosys = tools / "yosys-0.69/bin/yosys"
    sta = tools / "opensta-2.2.0/bin/sta"
    library = tools / "techlibs/asap7sc7p5t_ALL_LVT_TT_nldm_211120.lib.gz"
    files = "isolated/target.v"
    if adder:
        files = f"src/adder32/adder32-{adder}.v isolated/structural.v"
    proof = (f"read_verilog -sv {files} isolated/check.v; "
             "prep -top check_target -flatten; sat -verify -prove mismatch 0")
    run([yosys, "-p", proof], {}, work / "proof.log")
    netlist = str(work / "netlist.v")
    env = dict(TMPDIR="/tmp", SYNTH_OUTDIR=str(work), SYNTH_TECHLIB_FILE=str(library),
               SYNTH_SOURCE_FILES=files, SYNTH_TOP_NAME="target",
               SYNTH_NETLIST_FILE=netlist, SYNTH_FLATTEN_EARLY="1")
    synth = run([yosys, "-c", "scripts/yosys.tcl"], env, work / "synth.log")
    area = re.findall(r"Chip area for module .*?:\s*([0-9.]+)", synth)
    if not area:
        raise RuntimeError(f"Missing {variant} area")
    env = dict(STA_OUTDIR=str(work), STA_SOURCE_FILES=netlist, STA_TOP_NAME="target",
               STA_TECHLIB_FILE=str(library), STA_SDC_FILE="isolated/target.sdc",
               STA_CLOCK_PERIOD="0.0", STA_TIMING_REPORT_NAME="period.rpt")
    run([sta, "-no_splash", "-exit", "scripts/opensta-timing.tcl"], env, work / "sta.log")
    if not re.search(r"\b1ps\b", (work / "units.log").read_text()):
        raise RuntimeError("Expected ASAP7 timing in ps")
    delay = float((work / "period.rpt").read_text())
    if delay <= 0:
        raise RuntimeError("Expected a positive constrained path delay")
    return variant, float(area[-1]), delay, "PASS"


def main():
    tools = Path(os.environ.get("FLUXLAB_TOOLS", "/common/users/shared/fluxlab-tools"))
    rows = []
    with tempfile.TemporaryDirectory(prefix="lab5-iso-") as tmp:
        for variant, adder in ADDER_VARIANTS.items():
            work = Path(tmp) / variant
            work.mkdir()
            rows.append(measure(variant, adder, work, tools))
    dest = ROOT / "results/isolated.csv"
    dest.parent.mkdir(parents=True, exist_ok=True)
    with dest.open("w", newline="") as f:
        w = csv.writer(f)
        w.writerow(("variant", "area_um2", "delay_ps", "equivalence"))
        w.writerows(rows)
    print(dest)


if __name__ == "__main__":
    main()
