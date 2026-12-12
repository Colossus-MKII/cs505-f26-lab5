"""Validate RTL/model/PPA agreement and typeset the measured Lab 5 report."""
import csv
import math
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from build import ADDER_VARIANTS, BENCHMARKS, VARIANTS, adder_variant, predicted

POLICY_REFERENCES = ("native", "btfnt")
ADDER_NAMES = {"native": "Native +", "ripple": "Ripple-carry", "brent": "Brent--Kung",
               "kogge": "Kogge--Stone"}
BRANCH_OUTCOMES = ("correct_taken", "correct_not_taken", "miss_pred_taken", "miss_pred_not_taken")


def read_index(name, *keys):
    with (ROOT / "results" / name).open(newline="") as stream:
        records = list(csv.DictReader(stream))
    data = {tuple(row[k] for k in keys): row for row in records}
    if len(data) != len(records):
        raise ValueError(f"Duplicate key in {name}")
    return data


def validate(soc, block, ppa, rtl, model):
    programs = [p.stem for p in (ROOT / "software/images").glob("*.hex")]
    if set(model) != set(rtl) or set(model) != {(v, p) for v in VARIANTS for p in programs}:
        raise ValueError("Model/RTL test coverage is incomplete")
    if set(ppa) != {(v, b) for v in VARIANTS for b in BENCHMARKS}:
        raise ValueError("Missing gate-level workloads")
    if set(soc) != {(v,) for v in VARIANTS} or set(block) != {(v,) for v in ADDER_VARIANTS}:
        raise ValueError("Missing synthesized designs")
    if any(r["equivalence"] != "PASS" for r in block.values()):
        raise ValueError("Unproven jump-target arithmetic")
    for key, row in model.items():
        policy_ref = "btfnt" if predicted(key[0]) else "native"
        policy_row = model[policy_ref, key[1]]
        for field in ("model_cycles", "executed", "branches", "jumps", *BRANCH_OUTCOMES):
            if row[field] != policy_row[field]:
                raise ValueError(f"Functional behavior within fetch policy differs for {key} in {field}")
        counts = {int(row[k]) for k in ("model_cycles", "rtl_cycles", "matching_edges")}
        counts.add(int(rtl[key]["cycles"]))
        if rtl[key]["status"] != "PASS" or len(counts) != 1:
            raise ValueError(f"Simulation mismatch for {key}")
        if key not in ppa:
            continue
        measurement = ppa[key]
        cycles = int(measurement["cycles"])
        if (cycles not in counts or int(row["branches"]) != sum(int(row[c]) for c in BRANCH_OUTCOMES)
                or cycles != int(row["executed"]) + int(row["jumps"])
                             + int(row["miss_pred_taken"]) + int(row["miss_pred_not_taken"]) + 2):
            raise ValueError(f"Wrong benchmark cycle or branch accounting for {key}")
        reference = model["native", key[1]]
        for field in ("executed", "jumps", "branches", "result_byte", "outputs", "exception_vector"):
            if row[field] != reference[field]:
                raise ValueError(f"Architectural result mismatch for {key} in {field}")
        elapsed = cycles * float(soc[key[0],]["period_ns"])
        energy = elapsed * float(measurement["power_mw"]) / 1000
        if not (math.isclose(elapsed, float(measurement["time_ns"])) and
                math.isclose(energy, float(measurement["energy_nj"]))):
            raise ValueError(f"Inconsistent physical estimates for {key}")


def write_table(dest, records):
    body = (" " + r"\\" + "\n").join(" & ".join(map(str, row)) for row in records)
    dest.write_text(body)


def change(new, base):
    return f"{100 * (new / base - 1):+.2f}" + r"\%"


def comparison_plot(pairs, runtime, energy, dest):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.ticker import MultipleLocator, PercentFormatter

    fig, ax = plt.subplots(figsize=(7.2, 2.16))
    for i, (metric, label, color) in enumerate((
            (runtime, "Suite runtime", "#155c68"), (energy, "Suite energy", "#b3572c"))):
        changes = []
        for base, pred in pairs.values():
            changes.append(metric[pred] / metric[base] - 1)
        ax.bar([k + (i - .5) * .29 for k in range(len(pairs))], changes, width=.27,
               color=color, label=label, zorder=3)
    ax.axhline(0, color="#464a4c", lw=.9)
    ax.set_ylabel("Change with BTFNT", fontsize=9)
    ax.set_xticks(range(len(pairs)), [ADDER_NAMES[a].replace("--", "–") for a in pairs], fontsize=9)
    ax.yaxis.set_major_formatter(PercentFormatter(xmax=1, decimals=0))
    ax.yaxis.set_major_locator(MultipleLocator(.04))
    ax.tick_params(axis="y", labelsize=8)
    ax.spines[["top", "right"]].set_visible(False)
    ax.grid(axis="y", alpha=.25)
    fig.legend(loc="upper center", ncol=2, frameon=False, fontsize=9)
    fig.tight_layout(pad=.55, rect=(0, 0, 1, .88))
    fig.savefig(dest)
    plt.close(fig)


def make_data(tmp):
    soc = read_index("ppa/designs.csv", "variant")
    block = read_index("isolated.csv", "variant")
    ppa = read_index("ppa/workloads.csv", "variant", "workload")
    rtl = read_index("rtl_cycles.csv", "variant", "program")
    model = read_index("correlation.csv", "variant", "program")
    validate(soc, block, ppa, rtl, model)

    def suite(data, variant, column, dtype):
        return sum(dtype(data[variant, name][column]) for name in BENCHMARKS)

    cycles = {v: suite(ppa, v, "cycles", int) for v in VARIANTS}
    energy = {v: suite(ppa, v, "energy_nj", float) for v in VARIANTS}
    runtime = {v: suite(ppa, v, "time_ns", float) / 1000 for v in VARIANTS}  # microseconds
    cells = {(adder_variant(v), predicted(v)): v for v in VARIANTS}
    if len(cells) != len(VARIANTS) or set(cells) != {(a, p) for a in ADDER_VARIANTS for p in (False, True)}:
        raise ValueError("The four adders and two fetch policies must each be paired exactly once")
    pairs = {a: (cells[a, False], cells[a, True]) for a in ADDER_VARIANTS}
    summary, deltas = [], []
    for a, (base, pred) in pairs.items():
        for v in (base, pred):
            s = soc[v,]
            summary.append((ADDER_NAMES[a] if v == base else "", "Seq." if v == base else "BTFNT",
                            f"{cycles[v]:,}", f"{float(s['period_ns']):.3f}",
                            f"{float(s['area_um2']):,.1f}", f"{runtime[v]:.2f}",
                            f"{energy[v] / runtime[v]:.3f}", f"{energy[v]:.2f}"))
        sb, sp = soc[base,], soc[pred,]
        deltas.append((ADDER_NAMES[a], f"{float(block[a,]['delay_ps']):.1f}",
                       change(float(sp["period_ns"]), float(sb["period_ns"])),
                       change(float(sp["area_um2"]), float(sb["area_um2"])),
                       change(runtime[pred], runtime[base]), change(energy[pred], energy[base])))
    write_table(tmp / "matrix.tex", summary)
    write_table(tmp / "deltas.tex", deltas)

    comparison = []
    for b in BENCHMARKS:
        m = model["btfnt", b]
        branches = int(m["branches"])
        misses = int(m["miss_pred_taken"]) + int(m["miss_pred_not_taken"])
        changes = [change(float(ppa[pred, b]["time_ns"]), float(ppa[base, b]["time_ns"]))
                   for base, pred in pairs.values()]
        comparison.append((b, f"{branches:,}", f"{misses:,}", f"{int(ppa['native', b]['cycles']):,}",
                           f"{int(m['model_cycles']):,}", *changes))
    write_table(tmp / "workloads.tex", comparison)
    comparison_plot(pairs, runtime, energy, tmp / "paired.pdf")

    counts = []
    for v in POLICY_REFERENCES:
        correct_t, correct_nt, miss_t, miss_nt = [suite(model, v, k, int) for k in BRANCH_OUTCOMES]
        n = correct_t + correct_nt + miss_t + miss_nt
        counts.append(("BTFNT" if predicted(v) else "Sequential", f"{correct_t:,}", f"{correct_nt:,}", f"{miss_t:,}",
                       f"{miss_nt:,}", f"{100*(correct_t+correct_nt)/n:.1f}" + r"\%"))
    write_table(tmp / "directions.tex", counts)

    macros = {
        "predCycles": f"{cycles['btfnt']:,}",
        "savedCycles": f"{cycles['native']-cycles['btfnt']:,}",
        "breakEven": f"{runtime['native']*1000/cycles['btfnt']:.3f}",
        "predPeriod": f"{float(soc['btfnt',]['period_ns']):.3f}",
        "instructions": f"{suite(model,'native','executed',int):,}",
        "branches": f"{suite(model,'native','branches',int):,}",
        "jumps": f"{suite(model,'native','jumps',int):,}",
        "programCount": len({b for _, b in model}), "checks": len(model),
        "edges": f"{sum(int(r['matching_edges']) for r in model.values()):,}",
        "gateRuns": len(ppa),
    }
    (tmp / "numbers.tex").write_text("\n".join("\\newcommand{\\" + k + "}{" + str(v) + "}"
                                             for k, v in macros.items()))


def main():
    with tempfile.TemporaryDirectory(prefix="lab5-report-") as work:
        tmp = Path(work)
        os.environ.setdefault("MPLCONFIGDIR", str(tmp / "matplotlib"))
        make_data(tmp)
        shutil.copyfile(ROOT / "report/report.tex", tmp / "report.tex")
        run = subprocess.run(["pdflatex", "-interaction=nonstopmode", "-halt-on-error", "report.tex"],
                             cwd=tmp, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        if run.returncode:
            raise RuntimeError(run.stdout[-4000:])
        for line in (tmp / "report.log").read_text().splitlines():
            if "Overfull" in line:
                print(line, file=sys.stderr)
        shutil.copyfile(tmp / "report.pdf", ROOT.parent / "report.pdf")
        print(ROOT.parent / "report.pdf")


if __name__ == "__main__":
    main()
