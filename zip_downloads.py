from __future__ import annotations

import argparse
from contextlib import closing
import hashlib
import json
import sqlite3
import sys
import tempfile
from pathlib import Path
from zipfile import ZIP_STORED, ZipFile

from core.validator import validate_image_file
from core.disk_budget import DiskBudget


def _emit_progress(packed: int, total: int) -> None:
    print("GUI_EVENT " + json.dumps({"version": 1, "type": "zip-progress", "packed": packed, "total": total}), flush=True)


def _tracked_images(database: Path, target_type: str, target_id: str, quality: str) -> list[tuple[str, Path, dict]]:
    if not database.is_file():
        raise FileNotFoundError(f"Tracking database not found: {database}")
    with closing(sqlite3.connect(f"file:{database.resolve().as_posix()}?mode=ro", uri=True)) as connection:
        columns = {row[1] for row in connection.execute("PRAGMA table_info(tracked_images)")}
        required = {"image_id", "quality", "path", "target_type", "target_value"}
        if not required.issubset(columns):
            raise RuntimeError("Tracking database has no supported target-aware manifest columns.")
        has_provenance = bool(
            connection.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='image_provenance'").fetchone()
        )
        if not has_provenance:
            rows = connection.execute(
                "SELECT t.image_id, t.path, NULL FROM tracked_images t "
                "WHERE t.target_type = ? AND t.target_value = ? AND t.quality = ? ORDER BY t.image_id, t.path",
                (target_type, target_id, quality),
            ).fetchall()
        else:
            rows = connection.execute(
                "SELECT t.image_id, t.path, p.payload FROM tracked_images t LEFT JOIN image_provenance p "
                "ON t.image_key=p.image_key AND t.target_type=p.target_type AND t.target_value=p.target_value "
                "WHERE t.target_type = ? AND t.target_value = ? AND t.quality = ? ORDER BY t.image_id, t.path",
                (target_type, target_id, quality),
            ).fetchall()
    return [
        (str(image_id), Path(path), json.loads(payload) if payload else {"status": "legacy_unverified"})
        for image_id, path, payload in rows
    ]


def create_manifest_zip(source: Path, destination: Path, database: Path, target_type: str, target_id: str, quality: str) -> int:
    source = source.resolve()
    rows = _tracked_images(database, target_type, target_id, quality)
    if not rows:
        raise RuntimeError("No tracked image records match this model/version and quality.")

    selected: dict[Path, dict] = {}
    seen_ids = set()
    legacy_unverified_count = 0
    for image_id, stored_path, provenance in rows:
        if provenance.get("status") == "legacy_unverified":
            legacy_unverified_count += 1
            continue
        if (provenance.get("status") != "gallery_verified"
                or provenance.get("target_type") != target_type or provenance.get("target_id") != target_id):
            continue
        if image_id in seen_ids:
            continue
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
            "size": path.stat().st_size,
            "provenance": provenance,
        }
        previous = selected.get(path)
        if previous is None:
            selected[path] = record
            seen_ids.add(image_id)
        elif previous["image_id"] != image_id:
            raise RuntimeError(f"Multiple image IDs point to the same file: {path}")

    if not selected:
        if legacy_unverified_count:
            raise RuntimeError(
                f"Legacy files have no verified Gallery provenance ({legacy_unverified_count} legacy_unverified); recheck the gallery first."
            )
        raise RuntimeError("No verified Gallery images match this target.")
    entries = sorted(selected.items(), key=lambda pair: pair[1]["path"].casefold())
    archive_manifest = {
        "schema_version": 2,
        "source": "civitai",
        "target_type": target_type,
        "target_id": target_id,
        "quality": quality,
        "images": [record for _, record in entries],
    }
    destination.parent.mkdir(parents=True, exist_ok=True)
    # ZIP_STORED keeps source sizes; include headers and the JSON manifest.
    estimated = sum(record["size"] + 1024 + len(record["path"].encode("utf-8"))
                    for _, record in entries) + len(json.dumps(archive_manifest).encode("utf-8"))
    DiskBudget().check_write(destination.parent, estimated)
    with tempfile.NamedTemporaryFile(dir=destination.parent, prefix=destination.name + ".", suffix=".partial", delete=False) as file:
        temporary = Path(file.name)
    try:
        with ZipFile(temporary, "w", compression=ZIP_STORED, allowZip64=True) as archive:
            for index, (path, record) in enumerate(entries, start=1):
                digest = hashlib.sha256()
                with path.open("rb") as source_file, archive.open(record["path"], "w", force_zip64=True) as output:
                    for block in iter(lambda: source_file.read(1024 * 1024), b""):
                        digest.update(block)
                        output.write(block)
                if digest.hexdigest() != record["sha256"]:
                    raise RuntimeError(f"Image changed during archive creation: {path}")
                if index % 100 == 0 or index == len(entries):
                    _emit_progress(index, len(entries))
            archive.writestr("manifest.json", json.dumps(archive_manifest, ensure_ascii=False, indent=2, sort_keys=True))
        temporary.replace(destination)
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
