"""Rebuild the supplied little-endian RV32 program images from their assembly."""
import argparse
import struct
import subprocess
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_PREFIX = "/common/users/shared/fluxlab-tools/rv32ia-ilp32/bin/riscv32-unknown-linux-gnu-"


def build_images(output, prefix):
    def run(tool, *args):
        subprocess.run([prefix + tool, *args], cwd=ROOT, check=True)

    output.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as build:
        build = Path(build)

        def assemble(source):
            obj = build / (source.stem + ".o")
            run("gcc", "-march=rv32ia", "-mabi=ilp32", "-nostdlib", "-nostartfiles",
                "-Wa,-mno-arch-attr", "-c", source, "-o", obj)
            return obj

        entry = assemble(ROOT / "software/main.S")
        for group in ("benchmark", "instruction-tests"):
            for source in sorted((ROOT / "software" / group).glob("*.S")):
                if source.stem == "test-macros":
                    continue
                obj = assemble(source)
                name = source.stem if group == "benchmark" else "rv32i-" + source.stem
                objects = [entry, obj] if group == "benchmark" else [obj]
                elf = build / (name + ".elf")
                binary = build / (name + ".bin")
                run("ld", "--section-start=.init=0x80000000",
                    "--section-ordering-file=scripts/linker.lds", "-e", "entry", "-o", elf, *objects)
                run("objcopy", "-O", "binary", "-j", ".init", "-j", ".text", "-j", ".fini",
                    elf, binary)
                words = struct.iter_unpack("<I", binary.read_bytes())
                (output / (name + ".hex")).write_text("".join(f"{word:08x}\n" for word, in words))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path, help="directory for the regenerated hex images")
    parser.add_argument("--tool-prefix", default=DEFAULT_PREFIX, help="cross-toolchain path and prefix")
    options = parser.parse_args()
    build_images(options.output, options.tool_prefix)
