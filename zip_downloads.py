from __future__ import annotations

import argparse
from contextlib import closing
import hashlib
import json
import sqlite3
import sys
from pathlib import Path
from zipfile import ZIP_STORED, ZipFile

from core.validator import validate_image_file
from core.gallery_integrity import author_rejection, load_authors


def _emit_progress(packed: int, total: int) -> None:
    print("GUI_EVENT " + json.dumps({"version": 1, "type": "zip-progress", "packed": packed, "total": total}), flush=True)


def _tracked_images(database: Path, target_type: str, target_id: str, quality: str):
    if not database.is_file():
        raise FileNotFoundError(f"Tracking database not found: {database}")
    with closing(sqlite3.connect(f"file:{database.resolve().as_posix()}?mode=ro", uri=True)) as connection:
        columns = {row[1] for row in connection.execute("PRAGMA table_info(tracked_images)")}
        required = {"image_id", "quality", "path", "target_type", "target_value"}
        if not required.issubset(columns):
            raise RuntimeError("Tracking database has no supported target-aware manifest columns.")
        if not connection.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='gallery_provenance'").fetchone():
            raise RuntimeError("Нет подтверждённых метаданных Gallery. Повторите обход модели.")
        rows = connection.execute(
            """SELECT t.image_id, t.path, p.payload FROM tracked_images t
            LEFT JOIN gallery_provenance p ON p.image_id=t.image_id AND p.quality=t.quality
              AND p.target_type=t.target_type AND p.target_value=t.target_value
            WHERE t.target_type = ? AND t.target_value = ? AND t.quality = ? ORDER BY t.image_id, t.path""",
            (target_type, target_id, quality),
        ).fetchall()
    return [(str(image_id), Path(path), payload) for image_id, path, payload in rows]


def create_manifest_zip(source: Path, destination: Path, database: Path, target_type: str, target_id: str, quality: str) -> int:
    source = source.resolve()
    rows = _tracked_images(database, target_type, target_id, quality)
    if not rows:
        raise RuntimeError("No tracked image records match this model/version and quality.")

    selected: dict[Path, dict[str, str]] = {}
    authors = load_authors()
    excluded = 0
    for image_id, stored_path, payload in rows:
        proof = json.loads(payload) if payload else {}
        if (not proof.get("membership_confirmed") or proof.get("image_id") != image_id
                or (target_type == "model" and proof.get("model_id") != target_id)
                or (target_type == "modelVersion" and target_id not in proof.get("model_version_ids", []))
                or author_rejection({"username": proof.get("username"), "creatorId": proof.get("creator_id")}, authors)):
            excluded += 1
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
            "provenance": proof,
        }
        previous = selected.get(path)
        if previous is None:
            selected[path] = record
        elif previous["image_id"] != image_id:
            raise RuntimeError(f"Multiple image IDs point to the same file: {path}")

    entries = sorted(selected.items(), key=lambda pair: pair[1]["path"].casefold())
    if excluded:
        print(f"ZIP: пропущено неподтверждённых или заблокированных записей: {excluded}")
    if not entries:
        raise RuntimeError("Нет подтверждённых изображений для ZIP. Повторите обход Gallery.")
    archive_manifest = {
        "schema_version": 2,
        "source": "civitai",
        "target_type": target_type,
        "target_id": target_id,
        "quality": quality,
        "images": [record for _, record in entries],
    }
    destination.parent.mkdir(parents=True, exist_ok=True)
    temporary = destination.with_name(destination.name + ".partial")
    try:
        with ZipFile(temporary, "w", compression=ZIP_STORED, allowZip64=True) as archive:
            for index, (path, record) in enumerate(entries, start=1):
                archive.write(path, arcname=record["path"])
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
