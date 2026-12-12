"""Build the Gradescope ZIP from the PDF, implementation, and measured data."""
from pathlib import Path
import tempfile
import zipfile


def main():
    implementation = Path(__file__).resolve().parents[1]
    root = implementation.parent
    archive = root / "submission.zip"
    with tempfile.TemporaryDirectory(dir=root) as scratch:
        pending = Path(scratch) / archive.name
        with zipfile.ZipFile(pending, "w", zipfile.ZIP_DEFLATED) as out:
            out.write(root / "report.pdf", "report.pdf")
            for file in sorted(implementation.rglob("*")):
                if file.is_file() and "__pycache__" not in file.parts and file.suffix != ".pyc":
                    out.write(file, file.relative_to(root))
        with zipfile.ZipFile(pending) as check:
            failed = check.testzip()
            if failed:
                raise ValueError(f"ZIP validation failed for {failed}")
        pending.replace(archive)
    print(archive)


if __name__ == "__main__":
    main()
