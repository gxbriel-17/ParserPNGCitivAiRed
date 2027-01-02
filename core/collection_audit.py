"""Read-only collection inspection. Findings never modify collection files."""
from __future__ import annotations

import json
import os
import sqlite3
from collections import Counter, defaultdict
from contextlib import closing
from pathlib import Path

from core.content_index import sha256_file
from core.validator import validate_image_file

EXTENSIONS = {".png", ".jpg", ".jpeg", ".webp", ".avif", ".gif"}


def _read_index(path):
    uri = path.resolve().as_uri() + "?mode=ro"
    return sqlite3.connect(uri, uri=True, timeout=5)


def audit_collection(root: Path, tracking: Path | None = None):
    root = root.resolve(strict=True)
    if not root.is_dir():
        raise ValueError("Collection must be a directory")
    findings = []
    files = {}
    hashes = defaultdict(list)
    posts = defaultdict(set)
    indexed = set()
    def finding(kind, path, detail=""):
        findings.append({"kind": kind, "path": str(path), "detail": str(detail)})

    for directory, dirs, names in os.walk(root, followlinks=False):
        base = Path(directory)
        dirs[:] = [name for name in dirs if not (base / name).is_symlink()]
        for name in names:
            path = base / name
            if path.is_symlink():
                continue
            if name.endswith((".part", ".tmp")):
                finding("temporary", path)
                continue
            if path.suffix.lower() not in EXTENSIONS:
                continue
            try:
                valid, reason = validate_image_file(path)
                if not valid:
                    finding("corrupt", path, reason)
                    continue
                digest = sha256_file(path)
                hashes[digest].append(path)
                files.setdefault(path.stem, []).append(path)
            except OSError as exc:
                finding("unreadable", path, exc)
        db_path = base / ".gallery-recovery.sqlite3"
        if db_path.is_file():
            try:
                with closing(_read_index(db_path)) as db:
                    check = db.execute("PRAGMA quick_check(1)").fetchone()
                    if not check or check[0] != "ok":
                        finding("sqlite", db_path, check)
                        continue
                    for image_id, payload, post_id in db.execute("SELECT image_id,payload,post_id FROM images"):
                        try:
                            data = json.loads(payload)
                            if str(data.get("id")) != str(image_id):
                                finding("sqlite", db_path, f"ID mismatch: {image_id}")
                                continue
                        except (ValueError, AttributeError):
                            finding("sqlite", db_path, f"Invalid metadata: {image_id}")
                            continue
                        indexed.add(str(image_id))
                        if post_id:
                            posts[(base, str(post_id))].add(str(image_id))
            except sqlite3.Error as exc:
                finding("sqlite", db_path, exc)
    for digest, paths in hashes.items():
        if len(paths) > 1:
            finding("duplicate", paths[0], json.dumps([str(p) for p in paths[1:]], ensure_ascii=False))
    for image_id, paths in files.items():
        if image_id.isdigit() and image_id not in indexed:
            finding("missing_metadata", paths[0], image_id)
    for (base, post_id), ids in posts.items():
        if not any(image_id in files for image_id in ids):
            continue
        for image_id in sorted(ids):
            if image_id not in files:
                finding("possibly_incomplete_post", base, f"post {post_id}, image {image_id}")
    if tracking and tracking.is_file():
        try:
            with closing(_read_index(tracking)) as db:
                check = db.execute("PRAGMA quick_check(1)").fetchone()
                if not check or check[0] != "ok":
                    finding("sqlite", tracking, check)
                else:
                    for image_id, raw in db.execute("SELECT image_id,path FROM tracked_images"):
                        path = Path(raw).resolve()
                        try:
                            path.relative_to(root)
                        except ValueError:
                            continue
                        if not path.is_file():
                            finding("missing_file", path, image_id)
        except (OSError, sqlite3.Error, TypeError) as exc:
            finding("sqlite", tracking, exc)
    return {"root": str(root), "images": sum(map(len, files.values())),
            "counts": dict(Counter(f["kind"] for f in findings)), "findings": findings}


def export_audit_report(report, destination, format="json"):
    """Export a report outside the audited collection."""
    import csv
    destination = Path(destination).resolve()
    if destination.is_relative_to(Path(report["root"]).resolve()):
        raise ValueError("Отчёт должен находиться вне проверяемой коллекции.")
    destination.parent.mkdir(parents=True, exist_ok=True)
    if format == "json":
        destination.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    elif format == "csv":
        def cell(value):
            value = str(value)
            return "'" + value if value.lstrip().startswith(("=", "+", "-", "@")) else value
        with destination.open("w", encoding="utf-8-sig", newline="") as stream:
            writer = csv.writer(stream)
            writer.writerow(("kind", "path", "detail"))
            writer.writerows([cell(row.get(key, "")) for key in ("kind", "path", "detail")]
                             for row in report.get("findings", []))
    else:
        raise ValueError("Неизвестный формат отчёта.")
