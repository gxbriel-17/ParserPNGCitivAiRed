"""Content hashes scoped to a collection and quality; image identities stay separate."""
from __future__ import annotations

import hashlib
import os
import sqlite3
from pathlib import Path


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def ensure_index(db: sqlite3.Connection) -> None:
    db.executescript("""
        CREATE TABLE IF NOT EXISTS content_index (
            root TEXT NOT NULL, quality TEXT NOT NULL, image_id TEXT NOT NULL,
            sha256 TEXT NOT NULL, size INTEGER NOT NULL, path TEXT NOT NULL,
            PRIMARY KEY(root, quality, image_id)
        );
        CREATE INDEX IF NOT EXISTS content_digest ON content_index(root, quality, sha256, size);
    """)


def _root(path) -> str:
    return os.path.normcase(str(Path(path).resolve()))


def candidates(db, root, quality, digest, size):
    ensure_index(db)
    base = Path(root).resolve()
    rows = db.execute("SELECT path FROM content_index WHERE root=? AND quality=? AND sha256=? AND size=?",
                      (_root(root), quality, digest, size))
    for (raw,) in rows:
        try:
            path = Path(raw).resolve()
            path.relative_to(base)
            if path.is_file() and path.stat().st_size == size:
                yield path
        except (OSError, ValueError):
            continue


def record(db, root, quality, image_id, digest, size, path):
    ensure_index(db)
    target = Path(path).resolve()
    target.relative_to(Path(root).resolve())
    with db:
        db.execute("INSERT OR REPLACE INTO content_index VALUES (?,?,?,?,?,?)",
                   (_root(root), quality, str(image_id), digest, size, str(target)))


def relocate(db, root, quality, image_id, path):
    ensure_index(db)
    target = Path(path).resolve()
    try:
        target.relative_to(Path(root).resolve())
    except ValueError:
        return
    with db:
        db.execute("UPDATE content_index SET path=? WHERE root=? AND quality=? AND image_id=?",
                   (str(target), _root(root), quality, str(image_id)))
