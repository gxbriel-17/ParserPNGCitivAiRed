"""Read-only collection auditing, JSON/CSV reporting, and opt-in safe repair (Issue #17)."""
from __future__ import annotations

import csv
from dataclasses import dataclass, field
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import time
from typing import Callable

from core.validator import validate_image_file

IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg", ".webp", ".avif", ".gif"}
PARTIAL_SUFFIXES = (".part", ".tmp")


@dataclass
class AuditFinding:
    category: str  # corrupt_file, orphan_part, incomplete_carousel, missing_metadata, duplicate_sha256, missing_tracked, sqlite_error
    model_folder: str
    path: str
    detail: str


@dataclass
class CollectionAuditReport:
    root: str
    scanned_files: int = 0
    total_bytes: int = 0
    findings: list[AuditFinding] = field(default_factory=list)
    sqlite_quick_check: str = "not_checked"
    cancelled: bool = False

    def counts_by_category(self) -> dict[str, int]:
        counts: dict[str, int] = {}
        for f in self.findings:
            counts[f.category] = counts.get(f.category, 0) + 1
        return counts


def _stream_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _sqlite_quick_check(db_path: Path) -> str:
    if not db_path.is_file():
        return "missing"
    conn = sqlite3.connect(f"file:{db_path.resolve().as_posix()}?mode=ro", uri=True)
    try:
        rows = conn.execute("PRAGMA quick_check").fetchall()
        result = "; ".join(str(r[0]) for r in rows)
        return result or "ok"
    except sqlite3.Error as exc:
        return f"error: {exc}"
    finally:
        conn.close()


def _iter_collection_folders(root: Path) -> list[Path]:
    folders: list[Path] = []
    for sub in ("Model_ID_Search", "Model_Version_ID_Search", "Tag_Search", "Username_Search"):
        parent = root / sub
        if parent.is_dir():
            for child in sorted(parent.iterdir()):
                if child.is_dir():
                    folders.append(child)
    if not folders and root.is_dir():
        folders.append(root)
    return folders


def audit_collection(
    root: Path,
    *,
    database_path: Path | None = None,
    verify_images: bool = True,
    check_duplicates: bool = True,
    progress_cb: Callable[[int, str], None] | None = None,
    cancel_check: Callable[[], bool] | None = None,
) -> CollectionAuditReport:
    """Perform a read-only audit of *root* without modifying or deleting any user files."""
    root = Path(root)
    report = CollectionAuditReport(root=str(root))
    if database_path is not None:
        report.sqlite_quick_check = _sqlite_quick_check(Path(database_path))
        if report.sqlite_quick_check not in {"ok", "missing"}:
            report.findings.append(
                AuditFinding("sqlite_error", "", str(database_path), report.sqlite_quick_check)
            )
        elif Path(database_path).is_file():
            try:
                conn = sqlite3.connect(f"file:{Path(database_path).resolve().as_posix()}?mode=ro", uri=True)
                try:
                    cols = {r[1] for r in conn.execute("PRAGMA table_info(tracked_images)")}
                    if "path" in cols:
                        for (raw_path,) in conn.execute("SELECT path FROM tracked_images WHERE path IS NOT NULL"):
                            p = Path(raw_path)
                            try:
                                p.resolve().relative_to(root.resolve())
                            except ValueError:
                                continue
                            if not p.is_file():
                                report.findings.append(
                                    AuditFinding("missing_tracked", "", str(p), "Файл из SQLite отсутствует на диске")
                                )
                finally:
                    conn.close()
            except sqlite3.Error as exc:
                report.findings.append(AuditFinding("sqlite_error", "", str(database_path), str(exc)))

    folders = _iter_collection_folders(root)
    for folder in folders:
        if cancel_check and cancel_check():
            report.cancelled = True
            return report
        has_info = (folder / "model_info.txt").is_file() or (folder / "search_info.txt").is_file()
        if not has_info and folder != root:
            report.findings.append(
                AuditFinding("missing_metadata", folder.name, str(folder), "Отсутствует model_info.txt / search_info.txt")
            )

        recovery_db = folder / ".gallery-recovery.sqlite3"
        if recovery_db.is_file():
            rec_check = _sqlite_quick_check(recovery_db)
            if rec_check != "ok":
                report.findings.append(AuditFinding("sqlite_error", folder.name, str(recovery_db), rec_check))
            else:
                try:
                    rconn = sqlite3.connect(f"file:{recovery_db.resolve().as_posix()}?mode=ro", uri=True)
                    try:
                        tables = {r[0] for r in rconn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
                        if {"images", "posts"}.issubset(tables):
                            local_by_post: dict[str, int] = {}
                            for (pid,) in rconn.execute("SELECT post_id FROM images WHERE post_id IS NOT NULL"):
                                local_by_post[str(pid)] = local_by_post.get(str(pid), 0) + 1
                            for post_id, payload in rconn.execute("SELECT post_id, payload FROM posts"):
                                try:
                                    items = json.loads(payload)
                                except (ValueError, TypeError):
                                    continue
                                if isinstance(items, list) and len(items) > local_by_post.get(str(post_id), 0):
                                    report.findings.append(
                                        AuditFinding(
                                            "incomplete_carousel",
                                            folder.name,
                                            str(folder),
                                            f"postId={post_id}: локально {local_by_post.get(str(post_id), 0)} из {len(items)}",
                                        )
                                    )
                    finally:
                        rconn.close()
                except sqlite3.Error:
                    pass

        sha_groups: dict[str, list[Path]] = {}
        for path in folder.rglob("*"):
            if cancel_check and cancel_check():
                report.cancelled = True
                return report
            if not path.is_file():
                continue
            if ".quarantine" in path.parts:
                continue
            name_lower = path.name.casefold()
            if name_lower.endswith(PARTIAL_SUFFIXES):
                report.findings.append(
                    AuditFinding("orphan_part", folder.name, str(path), "Сиротский временный файл")
                )
                continue
            if path.suffix.lower() not in IMAGE_SUFFIXES:
                continue
            report.scanned_files += 1
            try:
                report.total_bytes += path.stat().st_size
            except OSError:
                pass
            if progress_cb and report.scanned_files % 50 == 0:
                progress_cb(report.scanned_files, folder.name)
            if verify_images:
                ok, reason = validate_image_file(path)
                if ok:
                    try:
                        from PIL import Image
                        with Image.open(path) as img:
                            img.verify()
                        with Image.open(path) as img:
                            img.load()
                    except ImportError:
                        pass
                    except (OSError, ValueError, SyntaxError):
                        ok, reason = False, "corrupt_image"
                if not ok:
                    report.findings.append(
                        AuditFinding("corrupt_file", folder.name, str(path), f"Повреждённый файл: {reason}")
                    )
                    continue
            if check_duplicates:
                try:
                    digest = _stream_sha256(path)
                    sha_groups.setdefault(digest, []).append(path)
                except OSError:
                    pass
        for digest, paths in sha_groups.items():
            if len(paths) > 1:
                for dup in paths[1:]:
                    report.findings.append(
                        AuditFinding(
                            "duplicate_sha256",
                            folder.name,
                            str(dup),
                            f"Совпадает SHA-256 ({digest[:12]}) с {paths[0].name}",
                        )
                    )
    return report


def export_audit_json(report: CollectionAuditReport, destination: Path) -> Path:
    destination = Path(destination)
    destination.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "root": report.root,
        "scanned_files": report.scanned_files,
        "total_bytes": report.total_bytes,
        "sqlite_quick_check": report.sqlite_quick_check,
        "cancelled": report.cancelled,
        "summary": report.counts_by_category(),
        "findings": [
            {
                "category": f.category,
                "model_folder": f.model_folder,
                "path": f.path,
                "detail": f.detail,
            }
            for f in report.findings
        ],
    }
    destination.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return destination


def export_audit_csv(report: CollectionAuditReport, destination: Path) -> Path:
    destination = Path(destination)
    destination.parent.mkdir(parents=True, exist_ok=True)
    with destination.open("w", encoding="utf-8-sig", newline="") as fh:
        writer = csv.writer(fh)
        writer.writerow(["category", "model_folder", "path", "detail"])
        for f in report.findings:
            writer.writerow([f.category, f.model_folder, f.path, f.detail])
    return destination


def repair_collection_issues(
    report: CollectionAuditReport,
    *,
    quarantine_corrupt: bool = False,
    clean_orphan_parts: bool = False,
    prune_expired_cache_days: int | None = None,
) -> dict[str, int]:
    """Apply only explicitly requested non-destructive maintenance actions; idempotent on re-run."""
    stats = {"quarantined": 0, "removed_parts": 0, "pruned_cache_rows": 0}
    root = Path(report.root)
    if quarantine_corrupt:
        quarantine_dir = root / ".quarantine"
        for f in report.findings:
            if f.category != "corrupt_file":
                continue
            src = Path(f.path)
            if not src.is_file():
                continue
            quarantine_dir.mkdir(parents=True, exist_ok=True)
            target = quarantine_dir / f"{src.stem}_{int(time.time_ns())}{src.suffix}"
            os.replace(src, target)
            stats["quarantined"] += 1

    if clean_orphan_parts:
        for f in report.findings:
            if f.category != "orphan_part":
                continue
            src = Path(f.path)
            if src.is_file():
                src.unlink(missing_ok=True)
                stats["removed_parts"] += 1

    if prune_expired_cache_days is not None and prune_expired_cache_days > 0:
        cutoff = time.time() - (prune_expired_cache_days * 86400.0)
        for db in root.rglob(".gallery-recovery.sqlite3"):
            try:
                conn = sqlite3.connect(db)
                try:
                    cur = conn.execute("DELETE FROM posts WHERE saved_at < ?", (cutoff,))
                    stats["pruned_cache_rows"] += max(0, cur.rowcount or 0)
                    conn.commit()
                finally:
                    conn.close()
            except sqlite3.Error:
                pass
    return stats
