"""Check every CPU variant and confirm cycle equivalence of the adder designs."""
import argparse
import csv
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from build import BENCHMARKS, TB, VARIANTS, predicted, sources

EXPECTED_EXCEPTIONS = {
    "rv32i-btfnt-target-fault": "EXCEPTION_IMEM_BUS_ERROR",
    "rv32i-system-ecall": "EXCEPTION_ECALL",
    "rv32i-illegal": "EXCEPTION_ILLEGAL_INSTRUCTION",
    "rv32i-exception-imem-misaligned": "EXCEPTION_IMEM_MISALIGNMENT",
    "rv32i-exception-imem-bus": "EXCEPTION_IMEM_BUS_ERROR",
    "rv32i-exception-dmem-bus": "EXCEPTION_DMEM_BUS_ERROR",
}


def check_predictor_waits(scratch, variant):
    exe = scratch / (variant + "-waits.vvp")
    subprocess.run(["iverilog", "-g2012", "-s", "predictor_wait_tb", "-o", exe,
                    *sources(variant), "tests/predictor_wait_tb.v"], cwd=ROOT, check=True)
    run = subprocess.run(["vvp", exe], cwd=ROOT, text=True, stdout=subprocess.PIPE,
                         stderr=subprocess.STDOUT, timeout=30)
    if run.returncode or "WAIT_RESULT PASS " not in run.stdout:
        raise RuntimeError(f"{variant} handshake test failed:\n{run.stdout}")
    passed = next(line for line in run.stdout.splitlines() if line.startswith("WAIT_RESULT PASS "))
    return f"{passed} variant={variant}"


def check(output):
    rows = []
    with tempfile.TemporaryDirectory(prefix="jalr-rtl-") as scratch:
        scratch = Path(scratch)
        images = sorted((ROOT / "software/images").glob("*.hex"))
        for size in (256, 1024):
            work = scratch / str(size)
            shutil.copytree(ROOT / "src", work / "src")
            if size != 256:
                header = work / "src/rv32i-memory/config.vh"
                updated, count = re.subn(r"(RAM_SIZE_BYTES\s*=\s*)256;", r"\g<1>1024;",
                                         header.read_text())
                if count != 1:
                    raise RuntimeError("Expected one 256-byte RAM definition")
                header.write_text(updated)
            for variant in VARIANTS:
                exe = work / (variant + ".vvp")
                subprocess.run(["iverilog", "-g2012", "-s", "tb", "-o", exe,
                                *sources(variant), TB], cwd=work, check=True)
                for image in images:
                    image_bytes = len(image.read_text().splitlines()) * 4
                    test_size = 256 if image_bytes <= 256 else 1024
                    if test_size != size:
                        continue
                    args = ["vvp", exe, f"+hex={image}", "+max_cycles=200000"]
                    if image.stem in EXPECTED_EXCEPTIONS:
                        args.append(f"+expect_exception={EXPECTED_EXCEPTIONS[image.stem]}")
                    run = subprocess.run(args, cwd=work, text=True, stdout=subprocess.PIPE,
                                         stderr=subprocess.STDOUT, check=True, timeout=120)
                    match = re.search(r"^TEST_RESULT PASS cycles=(\d+)$", run.stdout, re.M)
                    if not match:
                        raise RuntimeError(f"{variant} {size} B {image.stem}\n{run.stdout}")
                    cycles = int(match[1])
                    kind = "benchmark" if image.stem in BENCHMARKS else "instruction"
                    rows.append((variant, image.stem, kind, "PASS", cycles, size))
        if len(rows) != len(images) * len(VARIANTS) or not set(BENCHMARKS) <= {p.stem for p in images}:
            raise RuntimeError("Incomplete program coverage")
        counts = {(variant, program): cycles for variant, program, _, _, cycles, _ in rows}
        for (variant, program), cycles in counts.items():
            control = "btfnt" if predicted(variant) else "native"
            if cycles != counts[control, program]:
                raise RuntimeError(f"{variant}/{program}: {cycles} cycles, "
                                   f"expected {counts[control, program]} for {control}")
        wait_results = [check_predictor_waits(scratch, variant)
                        for variant in VARIANTS if predicted(variant)]
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile("w", newline="", dir=output.parent, delete=False) as handle:
        writer = csv.writer(handle)
        writer.writerow(("variant", "program", "kind", "status", "cycles", "ram_bytes"))
        writer.writerows(rows)
    Path(handle.name).replace(output)
    (output.parent / "predictor_wait.log").write_text("\n".join(wait_results) + "\n")
    print(f"Passed {len(rows)} program/design checks; all adders match their fetch-policy control.")
    print("\n".join(wait_results))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / "results/rtl_cycles.csv")
    check(parser.parse_args().output)
