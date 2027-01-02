from __future__ import annotations

import base64
import json
import sqlite3
import tempfile
import unittest
from pathlib import Path

from core.collection_audit import (
    audit_collection,
    export_audit_csv,
    export_audit_json,
    repair_collection_issues,
)
from core.gallery_recovery import GalleryRecoveryStore

VALID_1X1_PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII="
)


class CollectionAuditTests(unittest.TestCase):
    def test_read_only_audit_detects_issues_without_modifying_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            model_dir = root / "Model_ID_Search" / "Model [10]"
            pg_dir = model_dir / "PG"
            pg_dir.mkdir(parents=True)

            good1 = pg_dir / "1.png"
            good2 = pg_dir / "2.png"
            corrupt = pg_dir / "3.png"
            orphan = pg_dir / "4.png.part"
            good1.write_bytes(VALID_1X1_PNG)
            good2.write_bytes(VALID_1X1_PNG)  # identical SHA-256 duplicate
            corrupt.write_bytes(b"\x89PNG\r\n\x1a\nbroken")
            orphan.write_bytes(b"partial")

            store = GalleryRecoveryStore(str(model_dir))
            store.remember_images([{"id": 1, "postId": 50, "browsingLevel": 1}])
            store.remember_post("model:10", "50", [{"id": 1}, {"id": 2}, {"id": 3}])
            store.close()

            db_path = root / "tracking.sqlite"
            db = sqlite3.connect(db_path)
            db.execute("CREATE TABLE tracked_images (image_key TEXT PRIMARY KEY, path TEXT)")
            db.execute("INSERT INTO tracked_images VALUES ('k_missing', ?)", (str(pg_dir / "999.png"),))
            db.commit()
            db.close()

            report = audit_collection(root, database_path=db_path)
            counts = report.counts_by_category()
            self.assertEqual(report.sqlite_quick_check, "ok")
            self.assertEqual(counts["corrupt_file"], 1)
            self.assertEqual(counts["orphan_part"], 1)
            self.assertEqual(counts["duplicate_sha256"], 1)
            self.assertEqual(counts["incomplete_carousel"], 1)
            self.assertEqual(counts["missing_metadata"], 1)
            self.assertEqual(counts["missing_tracked"], 1)
            # Read-only guarantee: nothing deleted/moved
            self.assertTrue(corrupt.is_file() and orphan.is_file() and good1.is_file() and good2.is_file())

            json_out = export_audit_json(report, root / "audit.json")
            csv_out = export_audit_csv(report, root / "audit.csv")
            self.assertEqual(json.loads(json_out.read_text(encoding="utf-8"))["scanned_files"], 3)
            self.assertIn("corrupt_file", csv_out.read_text(encoding="utf-8-sig"))

            # Safe opt-in repair moves corrupt to .quarantine and removes only orphan .part; idempotent
            res1 = repair_collection_issues(report, quarantine_corrupt=True, clean_orphan_parts=True)
            self.assertEqual(res1["quarantined"], 1)
            self.assertEqual(res1["removed_parts"], 1)
            self.assertFalse(corrupt.exists())
            self.assertFalse(orphan.exists())
            self.assertTrue(list((root / ".quarantine").glob("3_*.png")))
            self.assertTrue(good1.is_file() and good2.is_file())

            res2 = repair_collection_issues(report, quarantine_corrupt=True, clean_orphan_parts=True)
            self.assertEqual(res2["quarantined"], 0)
            self.assertEqual(res2["removed_parts"], 0)


if __name__ == "__main__":
    unittest.main()
