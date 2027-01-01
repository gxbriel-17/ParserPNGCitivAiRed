"""Build a clean Chrome extension archive without workspace or user data."""
from __future__ import annotations

import argparse
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

ROOT = Path(__file__).resolve().parents[1]
FILES = (
    "manifest.json", "background.js", "content.js", "popup.html", "popup.js",
    "gallery-policy.js", "CivitAI_Image_grabber_upstream/author_blocklist.json",
    "CivitAI_Image_grabber_upstream/prompt_blocklist.json",
)


def stage_extension(destination: Path) -> None:
    destination.mkdir(parents=True, exist_ok=True)
    for name in FILES:
        target = destination / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes((ROOT / name).read_bytes())


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    with ZipFile(args.output, "x", compression=ZIP_DEFLATED) as archive:
        for name in FILES:
            archive.write(ROOT / name, name)


if __name__ == "__main__":
    main()
