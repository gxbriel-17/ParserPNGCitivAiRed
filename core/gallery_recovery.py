"""Durable gallery metadata and completed-post cache for crash recovery."""
from __future__ import annotations

import json
import sqlite3
import time
from pathlib import Path


def _filter_metadata(item):
    """Keep only the generation fields used by local filters and metadata checks."""
    meta = item.get("meta")
    if isinstance(meta, dict) and isinstance(meta.get("meta"), dict):
        meta = meta["meta"]
    if isinstance(meta, dict):
        kept = {key: meta[key] for key in ("prompt", "Model", "seed")
                if key in meta and isinstance(meta[key], (str, int, float))}
        if kept:
            yield "meta", kept
    stats = item.get("stats")
    if isinstance(stats, dict):
        kept = {key: stats[key] for key in ("likeCount", "heartCount", "laughCount", "cryCount")
                if type(stats.get(key)) is int and stats[key] >= 0}
        if kept:
            yield "stats", kept


class GalleryRecoveryStore:
    CACHE_TTL = 24 * 60 * 60

    def __init__(self, target: str):
        self.connection = sqlite3.connect(Path(target) / ".gallery-recovery.sqlite3", timeout=30)
        self.connection.execute("PRAGMA journal_mode=WAL")
        self.connection.execute("PRAGMA synchronous=FULL")
        self.connection.executescript("""
            CREATE TABLE IF NOT EXISTS images (
                image_id TEXT PRIMARY KEY, payload TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS posts (
                scope TEXT NOT NULL, post_id TEXT NOT NULL, saved_at REAL NOT NULL,
                payload TEXT NOT NULL, PRIMARY KEY (scope, post_id)
            );
            CREATE TABLE IF NOT EXISTS gallery_members (
                scope TEXT NOT NULL, image_id TEXT NOT NULL, PRIMARY KEY (scope, image_id)
            );
            CREATE TABLE IF NOT EXISTS audit_positions (
                scope TEXT PRIMARY KEY, last_post_id TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS recovery_state (
                key TEXT PRIMARY KEY, value TEXT NOT NULL
            );
        """)
        columns = {row[1] for row in self.connection.execute("PRAGMA table_info(images)")}
        if "post_id" not in columns:
            self.connection.execute("ALTER TABLE images ADD COLUMN post_id TEXT")
        self.connection.execute("CREATE INDEX IF NOT EXISTS images_post ON images(post_id)")
        self.connection.execute("CREATE INDEX IF NOT EXISTS posts_saved_at ON posts(saved_at)")
        check = self.connection.execute("PRAGMA quick_check(1)").fetchone()
        if not check or check[0] != "ok":
            raise sqlite3.DatabaseError(f"Gallery recovery database integrity check failed: {check}")
        self.cleanup_expired()

    def cleanup_expired(self) -> int:
        with self.connection:
            cur = self.connection.execute("DELETE FROM posts WHERE saved_at < ?", (time.time() - self.CACHE_TTL,))
            return cur.rowcount

    def close(self):
        self.connection.close()

    def remember_images(self, items, scope=None, *, legacy_checkpoint=...):
        rows = []
        for item in items:
            if not item.get("id") or item.get("type") == "video":
                continue
            data = {key: item.get(key) for key in (
                "id", "postId", "username", "userId", "modelId", "modelVersionIds", "modelVersionId", "browsingLevel", "nsfwLevel", "url", "type", "width", "height", "provenance"
            ) if item.get(key) is not None}
            data.update(_filter_metadata(item))
            post_id = str(item["postId"]) if item.get("postId") is not None else None
            rows.append((str(item["id"]), json.dumps(data, ensure_ascii=False), post_id))
        with self.connection:
            for image_id, payload, post_id in rows:
                existing = self.connection.execute("SELECT payload FROM images WHERE image_id=?", (image_id,)).fetchone()
                merged = json.loads(existing[0]) if existing else {}
                for key, value in json.loads(payload).items():
                    if value is None or value == "" or value == []:
                        continue
                    if key in ("meta", "stats") and isinstance(value, dict):
                        previous = merged.get(key)
                        previous = previous if isinstance(previous, dict) else {}
                        merged[key] = {**previous, **{k: v for k, v in value.items() if v != ""}}
                    else:
                        merged[key] = value
                post_id = str(merged["postId"]) if merged.get("postId") is not None else post_id
                self.connection.execute(
                    "INSERT INTO images (image_id,payload,post_id) VALUES (?,?,?) "
                    "ON CONFLICT(image_id) DO UPDATE SET payload=excluded.payload, post_id=excluded.post_id",
                    (image_id, json.dumps(merged, ensure_ascii=False), post_id),
                )
            if scope:
                self.connection.executemany(
                    "INSERT OR IGNORE INTO gallery_members VALUES (?, ?)",
                    ((scope, row[0]) for row in rows),
                )
            if legacy_checkpoint is not ...:
                if legacy_checkpoint is None:
                    self.connection.execute("DELETE FROM recovery_state WHERE key='legacy_next_url'")
                else:
                    self.connection.execute("INSERT OR REPLACE INTO recovery_state VALUES ('legacy_next_url', ?)",
                                            (legacy_checkpoint,))

    def gallery_images(self, scope):
        return [json.loads(row[0]) for row in self.connection.execute(
            "SELECT i.payload FROM gallery_members m JOIN images i ON i.image_id=m.image_id WHERE m.scope=?",
            (scope,),
        )]

    def reset_gallery(self, scope):
        with self.connection:
            self.connection.execute("DELETE FROM gallery_members WHERE scope=?", (scope,))

    def image(self, image_id):
        row = self.connection.execute("SELECT payload FROM images WHERE image_id=?", (str(image_id),)).fetchone()
        return json.loads(row[0]) if row else None

    def post_images(self, post_id):
        return [json.loads(row[0]) for row in self.connection.execute(
            "SELECT payload FROM images WHERE post_id=?", (str(post_id),)
        )]

    def indexed_posts(self):
        """Metadata for locally indexed posts, grouped by their exact post ID."""
        groups = {}
        for (payload,) in self.connection.execute("SELECT payload FROM images WHERE post_id IS NOT NULL"):
            item = json.loads(payload)
            groups.setdefault(str(item["postId"]), []).append(item)
        return groups

    def audit_position(self, scope):
        row = self.connection.execute(
            "SELECT last_post_id FROM audit_positions WHERE scope=?", (scope,)
        ).fetchone()
        return row[0] if row else None

    def state(self, key):
        row = self.connection.execute("SELECT value FROM recovery_state WHERE key=?", (key,)).fetchone()
        return row[0] if row else None

    def save_state(self, key, value):
        with self.connection:
            if value is None:
                self.connection.execute("DELETE FROM recovery_state WHERE key=?", (key,))
            else:
                self.connection.execute("INSERT OR REPLACE INTO recovery_state VALUES (?, ?)", (key, value))

    def save_audit_position(self, scope, post_id):
        with self.connection:
            if post_id is None:
                self.connection.execute("DELETE FROM audit_positions WHERE scope=?", (scope,))
            else:
                self.connection.execute(
                    "INSERT OR REPLACE INTO audit_positions VALUES (?, ?)", (scope, str(post_id))
                )

    def post(self, scope, post_id):
        row = self.connection.execute(
            "SELECT saved_at, payload FROM posts WHERE scope=? AND post_id=?", (scope, str(post_id))
        ).fetchone()
        if not row:
            return None
        if time.time() - row[0] > self.CACHE_TTL:
            with self.connection:
                self.connection.execute("DELETE FROM posts WHERE scope=? AND post_id=?", (scope, str(post_id)))
            return None
        return json.loads(row[1])

    def remember_post(self, scope, post_id, items):
        with self.connection:
            self.connection.execute(
                "INSERT OR REPLACE INTO posts VALUES (?, ?, ?, ?)",
                (scope, str(post_id), time.time(), json.dumps(items, ensure_ascii=False)),
            )
