"""Read-only collection duplicate report. Never removes or rewrites images."""
from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from collections import defaultdict
from contextlib import closing
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from core.batch_download import IMAGE_SUFFIXES
from core.content_index import sha256_file
from core import content_index
from core.validator import validate_image_file


def difference_hash(path: Path) -> int:
    from PIL import Image
    with Image.open(path) as image:
        pixels = image.convert("L").resize((9, 8)).tobytes()
    result = 0
    for row in range(8):
        for column in range(8):
            i = row * 9 + column
            result = (result << 1) | (pixels[i] > pixels[i + 1])
    return result


def report_duplicates(root: Path, perceptual=False, pair_limit=1000) -> dict:
    exact = defaultdict(list)
    buckets = defaultdict(list)
    pairs = []
    invalid = []
    checked = 0
    truncated = False
    for path in root.rglob("*"):
        if path.is_symlink() or not path.is_file() or path.suffix.lower() not in IMAGE_SUFFIXES:
            continue
        relative = path.relative_to(root).as_posix()
        valid, reason = validate_image_file(path)
        if not valid:
            invalid.append({"path": relative, "reason": reason})
            continue
        digest = sha256_file(path)
        exact[digest].append(relative)
        checked += 1
        if perceptual and not truncated:
            value = difference_hash(path)
            # Four 16-bit bands find every pair at Hamming distance <= 3.
            keys = [(band, (value >> (16 * band)) & 0xffff) for band in range(4)]
            candidates = {entry for key in keys for entry in buckets[key]}
            for other, other_hash, other_digest in candidates:
                if other_digest == digest:
                    continue
                distance = (value ^ other_hash).bit_count()
                if distance <= 3:
                    if len(pairs) < pair_limit:
                        pairs.append({"a": other, "b": relative, "distance": distance})
                    else:
                        truncated = True
                        break
            for key in keys:
                buckets[key].append((relative, value, digest))
    return {"checked": checked, "invalid": invalid,
            "exact": [{"sha256": digest, "paths": paths} for digest, paths in exact.items() if len(paths) > 1],
            "potential": pairs, "potential_truncated": truncated}


def index_tracked_collection(root: Path, database: Path, quality: str) -> int:
    """Explicit opt-in indexing of verified tracked files; never changes images."""
    if not database.is_file():
        raise FileNotFoundError(database)
    root = root.resolve()
    count = 0
    with closing(sqlite3.connect(database)) as db:
        content_index.ensure_index(db)
        for image_id, raw in db.execute("SELECT image_id, path FROM tracked_images WHERE quality=?", (quality,)):
            if not raw:
                continue
            path = Path(raw).resolve()
            try:
                path.relative_to(root)
            except ValueError:
                continue
            if not validate_image_file(path)[0]:
                continue
            content_index.record(db, root, quality, image_id, sha256_file(path), path.stat().st_size, path)
            count += 1
    return count


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("collection", type=Path)
    parser.add_argument("--output", required=True, type=Path, help="New JSON report file")
    parser.add_argument("--perceptual", action="store_true", help="Also report visually similar candidates")
    parser.add_argument("--index-db", type=Path, help="Opt in to indexing verified tracked files in this existing database")
    parser.add_argument("--quality", choices=("HD", "SD"), default="HD")
    args = parser.parse_args()
    if not args.collection.is_dir():
        parser.error("Collection directory does not exist")
    if args.index_db:
        print("Indexed tracked files:", index_tracked_collection(args.collection, args.index_db, args.quality))
    report = report_duplicates(args.collection, args.perceptual)
    with args.output.open("x", encoding="utf-8") as stream:
        json.dump(report, stream, ensure_ascii=False, indent=2)
    print(f"Checked {report['checked']} images; exact groups {len(report['exact'])}; "
          f"potential pairs {len(report['potential'])}.")


if __name__ == "__main__":
    main()
