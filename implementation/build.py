"""Source lists shared by the Lab 5 RTL and synthesis experiments."""

ADDER_VARIANTS = {
    "native": None,
    "ripple": "ripple-carry",
    "brent": "brent-kung",
    "kogge": "kogge-stone",
}
PREDICTED_ADDERS = {
    ("btfnt" if name == "native" else f"btfnt-{name}"): name
    for name in ADDER_VARIANTS
}
VARIANTS = {**ADDER_VARIANTS,
            **{name: ADDER_VARIANTS[adder] for name, adder in PREDICTED_ADDERS.items()}}
BENCHMARKS = (
    "fib", "gcd", "popcount", "crc32", "histogram", "sieve127", "sqrt",
    "low-ilp", "high-ilp", "low-energy", "high-energy",
)
TB = "src/rv32i-three-stage/soc_tb.v"
SDC = "src/rv32i-three-stage/soc.sdc"


def predicted(variant):
    return variant in PREDICTED_ADDERS


def adder_variant(variant):
    return PREDICTED_ADDERS.get(variant, variant)


def sources(variant):
    adder = VARIANTS[variant]
    rtl = [
        "src/rv32i-common/alu.v",
        "src/rv32i-common/branch_comparator.v",
        "src/rv32i-common/immgen.v",
        "src/rv32i-common/mem_aligner.v",
    ]
    cpu = "cpu-btfnt" if predicted(variant) else "cpu"
    if adder is not None:
        rtl.append(f"src/adder32/adder32-{adder}.v")
        cpu += "-structural"
    rtl.append(f"src/rv32i-three-stage/{cpu}.v")
    return rtl + [
        "src/rv32i-three-stage/soc.v",
        "src/rv32i-memory/mem-1r-1rw-asyncr-syncw-4x8bit.v",
        "src/rv32i-memory/mem-1r-1rw-asyncr-syncw-1x8bit.v",
    ]
