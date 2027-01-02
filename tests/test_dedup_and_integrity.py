from __future__ import annotations

import base64
import io
import sqlite3
import tempfile
import unittest
from pathlib import Path

from PIL import Image

from core.dedup import (
    compute_file_sha256,
    find_existing_by_sha256,
    find_visual_duplicate_candidates,
    index_legacy_collection_hashes,
    migrate_tracked_images_dedup_schema,
)
from core.validator import validate_image_file

VALID_1X1_PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII="
)


def _make_jpeg_bytes(color: tuple[int, int, int]) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (16, 16), color).save(buf, format="JPEG", quality=90)
    return buf.getvalue()


class IntegrityAndDedupTests(unittest.TestCase):
    def test_corrupt_png_with_valid_signature_and_truncated_jpeg_are_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            corrupt_png = root / "corrupt.png"
            corrupt_png.write_bytes(b"\x89PNG\r\n\x1a\n" + b"corrupted-payload")
            ok, reason = validate_image_file(corrupt_png)
            self.assertFalse(ok)
            self.assertEqual(reason, "corrupt_image")

            full_jpeg = _make_jpeg_bytes((200, 40, 20))
            truncated_jpeg = root / "truncated.jpg"
            truncated_jpeg.write_bytes(full_jpeg[: len(full_jpeg) // 2])
            ok_jpg, reason_jpg = validate_image_file(truncated_jpeg)
            self.assertFalse(ok_jpg)
            self.assertEqual(reason_jpg, "corrupt_image")

            valid_png = root / "ok.png"
            valid_png.write_bytes(VALID_1X1_PNG)
            self.assertEqual(validate_image_file(valid_png), (True, "png"))

    def test_sha256_dedup_links_identical_content_and_indexes_legacy_rows(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            collection = root / "Model_ID_Search" / "Test [1]"
            collection.mkdir(parents=True)
            f1 = collection / "101.png"
            f1.write_bytes(VALID_1X1_PNG)
            legacy_file = collection / "102.jpg"
            legacy_file.write_bytes(_make_jpeg_bytes((10, 120, 200)))

            db = sqlite3.connect(root / "tracking.sqlite")
            db.execute(
                "CREATE TABLE tracked_images ("
                "image_key TEXT PRIMARY KEY, image_id TEXT, quality TEXT, path TEXT, "
                "download_date TEXT, url TEXT, checkpoint_name TEXT, target_type TEXT, target_value TEXT)"
            )
            migrate_tracked_images_dedup_schema(db.cursor())
            sha1 = compute_file_sha256(f1)
            db.execute(
                "INSERT INTO tracked_images (image_key, image_id, quality, path, download_date, sha256, post_id, canonical_path, role) "
                "VALUES ('k101', '101', 'HD', ?, '2027-01-02', ?, '55', ?, 'primary')",
                (str(f1), sha1, str(f1)),
            )
            db.execute(
                "INSERT INTO tracked_images (image_key, image_id, quality, path, download_date) "
                "VALUES ('k102', '102', 'HD', ?, '2027-01-02')",
                (str(legacy_file),),
            )
            db.commit()

            match = find_existing_by_sha256(db, sha1, "HD", scope_dir=collection)
            self.assertEqual(match, ("101", str(f1)))

            indexed = index_legacy_collection_hashes(db, batch_limit=50)
            self.assertEqual(indexed, 1)
            stored_sha = db.execute("SELECT sha256 FROM tracked_images WHERE image_id='102'").fetchone()[0]
            self.assertEqual(stored_sha, compute_file_sha256(legacy_file))
            db.close()

    def test_visual_duplicate_report_does_not_delete_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            a = root / "a.jpg"
            b = root / "b.jpg"
            a.write_bytes(_make_jpeg_bytes((120, 120, 120)))
            b.write_bytes(_make_jpeg_bytes((121, 120, 120)))
            candidates = find_visual_duplicate_candidates([a, b], max_hamming_distance=4)
            self.assertEqual(len(candidates), 1)
            self.assertTrue(a.is_file() and b.is_file())


if __name__ == "__main__":
    unittest.main()
