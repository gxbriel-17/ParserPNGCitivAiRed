from __future__ import annotations

import argparse
from contextlib import closing
import hashlib
import json
import sqlite3
import sys
from pathlib import Path
from zipfile import ZIP_STORED, ZipFile

from core.disk_space import DiskSpaceGuard, DiskSpacePausedError, classify_fs_error, format_bytes_human
from core.validator import validate_image_file


def _emit_progress(packed: int, total: int) -> None:
    print("GUI_EVENT " + json.dumps({"version": 1, "type": "zip-progress", "packed": packed, "total": total}), flush=True)


def _tracked_images(database: Path, target_type: str, target_id: str, quality: str) -> list[tuple[str, Path]]:
    if not database.is_file():
        raise FileNotFoundError(f"Tracking database not found: {database}")
    with closing(sqlite3.connect(f"file:{database.resolve().as_posix()}?mode=ro", uri=True)) as connection:
        columns = {row[1] for row in connection.execute("PRAGMA table_info(tracked_images)")}
        required = {"image_id", "quality", "path", "target_type", "target_value"}
        if not required.issubset(columns):
            raise RuntimeError("Tracking database has no supported target-aware manifest columns.")
        rows = connection.execute(
            "SELECT image_id, path FROM tracked_images WHERE target_type = ? AND target_value = ? AND quality = ? ORDER BY image_id, path",
            (target_type, target_id, quality),
        ).fetchall()
    return [(str(image_id), Path(path)) for image_id, path in rows]


def create_manifest_zip(source: Path, destination: Path, database: Path, target_type: str, target_id: str, quality: str) -> int:
    source = source.resolve()
    rows = _tracked_images(database, target_type, target_id, quality)
    if not rows:
        raise RuntimeError("No tracked image records match this model/version and quality.")

    selected: dict[Path, dict[str, str]] = {}
    for image_id, stored_path in rows:
        path = stored_path.resolve()
        try:
            relative = path.relative_to(source)
        except ValueError as exc:
            raise RuntimeError(f"Tracked image {image_id} is outside the selected output folder: {path}") from exc
        valid, detected_format = validate_image_file(path)
        if not valid:
            raise RuntimeError(f"Tracked image {image_id} failed validation ({detected_format}): {path}")
        digest = hashlib.sha256()
        with path.open("rb") as image_file:
            for block in iter(lambda: image_file.read(1024 * 1024), b""):
                digest.update(block)
        record = {
            "image_id": image_id,
            "path": relative.as_posix(),
            "sha256": digest.hexdigest(),
            "format": detected_format,
        }
        previous = selected.get(path)
        if previous is None:
            selected[path] = record
        elif previous["image_id"] != image_id:
            raise RuntimeError(f"Multiple image IDs point to the same file: {path}")

    entries = sorted(selected.items(), key=lambda pair: pair[1]["path"].casefold())
    archive_manifest = {
        "schema_version": 1,
        "source": "civitai",
        "target_type": target_type,
        "target_id": target_id,
        "quality": quality,
        "images": [record for _, record in entries],
    }
    destination.parent.mkdir(parents=True, exist_ok=True)
    estimated_zip_bytes = sum(path.stat().st_size for path, _ in entries) + 16 * 1024 * 1024
    disk_guard = DiskSpaceGuard(safety_reserve_bytes=16 * 1024 * 1024)
    ok, avail, req = disk_guard.check_capacity(destination.parent, estimated_zip_bytes, include_reservations=False)
    if not ok:
        raise DiskSpacePausedError(
            f"Недостаточно места для создания ZIP: доступно {format_bytes_human(avail)}, "
            f"требуется примерно {format_bytes_human(req)}."
        )
    temporary = destination.with_name(destination.name + ".partial")
    try:
        with ZipFile(temporary, "w", compression=ZIP_STORED, allowZip64=True) as archive:
            for index, (path, record) in enumerate(entries, start=1):
                archive.write(path, arcname=record["path"])
                if index % 100 == 0 or index == len(entries):
                    _emit_progress(index, len(entries))
            archive.writestr("manifest.json", json.dumps(archive_manifest, ensure_ascii=False, indent=2, sort_keys=True))
        temporary.replace(destination)
    except OSError as error:
        _, message = classify_fs_error(error, destination)
        raise RuntimeError(message) from error
    finally:
        temporary.unlink(missing_ok=True)
    print(f"Created {destination} ({len(entries)} validated tracked images)")
    return len(entries)


def main() -> int:
    parser = argparse.ArgumentParser(description="Create a ZIP from validated files in the Civitai tracking manifest.")
    parser.add_argument("source", type=Path)
    parser.add_argument("destination", type=Path)
    parser.add_argument("--database", required=True, type=Path)
    parser.add_argument("--target-type", choices=("model", "modelVersion"), required=True)
    parser.add_argument("--target-id", required=True)
    parser.add_argument("--quality", choices=("HD", "SD"), required=True)
    args = parser.parse_args()
    try:
        create_manifest_zip(args.source, args.destination, args.database, args.target_type, args.target_id, args.quality)
    except Exception as error:
        print(f"ZIP failed: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
