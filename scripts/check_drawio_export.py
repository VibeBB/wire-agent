"""Opt-in smoke check: drawio-desktop renders the generated mxfile.

Runs ``wire export --drawio png,pdf,xml`` on the example contract and asserts
the canonical artifacts exist and are well-formed — proof that drawio itself
loads the mxfile we generate (stronger than self-asserted XML validity).

Usage: ``uv run python scripts/check_drawio_export.py`` on a host that has
drawio-desktop + xvfb, or — the canonical route — inside the locked image:
``uv run python scripts/run_in_locked_image.py -- python
scripts/check_drawio_export.py`` (``verify_all.py --stage drawio`` does the
same).
"""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
EXAMPLE = ROOT / "examples/sensor-harness/sensor-harness.contract.json"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--require-tools", action="store_true")
    args = parser.parse_args(argv)
    failures: list[str] = []
    if shutil.which("drawio") is None or shutil.which("xvfb-run") is None:
        status = "FAIL" if args.require_tools else "SKIP"
        print(
            f"{status}: drawio-desktop/xvfb not installed; run inside the locked "
            "image via scripts/run_in_locked_image.py"
        )
        return int(args.require_tools)
    with tempfile.TemporaryDirectory(prefix="wire-drawio-check-") as tmp:
        out = Path(tmp) / "out"
        result = subprocess.run(
            [
                sys.executable,
                "-m",
                "wire",
                "export",
                "--contract",
                str(EXAMPLE),
                "--out",
                str(out),
                "--drawio",
                "png,pdf,xml",
            ],
            capture_output=True,
            check=False,
            cwd=ROOT,
        )
        payload = json.loads(result.stdout)
        if result.returncode != 0 or payload.get("verdict") != "pass":
            failures.append(f"export --drawio failed: {result.stderr.decode().strip()}")
        else:
            png = out / "harness-diagram.png"
            if not png.read_bytes().startswith(b"\x89PNG"):
                failures.append("harness-diagram.png missing or not a PNG")
            pdf = out / "harness-diagram.pdf"
            if not pdf.read_bytes().startswith(b"%PDF"):
                failures.append("harness-diagram.pdf missing or not a PDF")
            drawio_xml = out / "harness-diagram.drawio"
            if ET.parse(drawio_xml).getroot().tag != "mxfile":
                failures.append("harness-diagram.drawio missing or not an mxfile")
            svg = out / "harness-diagram.drawio.svg"
            text = svg.read_text(encoding="utf-8")
            if 'content="&lt;mxfile' not in text:
                failures.append(".drawio.svg lacks a drawio-embedded model")
            if (out / "manifest.json").exists() is False:
                failures.append("manifest.json missing")
    if failures:
        for failure in failures:
            print(f"FAIL: {failure}")
        return 1
    print("drawio export check passed: drawio-desktop renders the generated mxfile")
    return 0


if __name__ == "__main__":
    sys.exit(main())
