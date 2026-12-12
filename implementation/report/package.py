"""Build the Gradescope ZIP from the PDF, implementation, and measured data."""
from pathlib import Path
import tempfile
import zipfile


def validate_zip(path):
    with zipfile.ZipFile(path) as archive:
        failed = archive.testzip()
        if failed:
            raise ValueError(f"ZIP validation failed for {path.name}: {failed}")


def pack_raw_measurements(ppa, scratch):
    previous = ppa / "raw.zip"
    loose = {file.relative_to(ppa).as_posix(): file
             for file in sorted((ppa / "raw").rglob("*")) if file.is_file()}
    if not loose:
        return previous

    packed = scratch / "raw.zip"
    with zipfile.ZipFile(packed, "w", zipfile.ZIP_DEFLATED) as out:
        if previous.is_file():
            # Keep bundled measurements for any variants that were not rerun.
            with zipfile.ZipFile(previous) as old:
                for entry in old.infolist():
                    if entry.filename not in loose:
                        out.writestr(entry, old.read(entry))
        for name, file in loose.items():
            out.write(file, name)
    return packed


def main():
    implementation = Path(__file__).resolve().parents[1]
    root = implementation.parent
    archive = root / "cs505-lab5.zip"
    ppa = implementation / "results/ppa"
    with tempfile.TemporaryDirectory(dir=root) as scratch:
        pending = Path(scratch) / archive.name
        packed = pack_raw_measurements(ppa, Path(scratch))
        validate_zip(packed)
        with zipfile.ZipFile(pending, "w", zipfile.ZIP_DEFLATED) as out:
            out.write(root / "report.pdf", "report.pdf")
            for file in sorted(implementation.rglob("*")):
                if ppa / "raw" in file.parents or file == ppa / "raw.zip":
                    continue
                if file.is_file() and "__pycache__" not in file.parts and file.suffix != ".pyc":
                    out.write(file, file.relative_to(root))
            out.write(packed, (ppa / "raw.zip").relative_to(root), zipfile.ZIP_STORED)
        validate_zip(pending)
        pending.replace(archive)
    print(archive)


if __name__ == "__main__":
    main()
