import sqlite3
import tempfile
import unittest
from pathlib import Path

from PIL import Image
from image_fixtures import PNG
from core import content_index
from core.validator import validate_image_file
from tools.collection_duplicates import index_tracked_collection, report_duplicates


class ContentIntegrityTests(unittest.TestCase):
    def test_corruption_and_duplicate_report_are_read_only(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "1.png").write_bytes(PNG)
            (root / "2.png").write_bytes(PNG)
            (root / "broken.png").write_bytes(PNG[:20])
            Image.new("RGB", (20, 20), "red").save(root / "bad.jpg")
            jpeg = root / "bad.jpg"
            jpeg.write_bytes(jpeg.read_bytes()[:30])
            self.assertFalse(validate_image_file(root / "broken.png")[0])
            self.assertFalse(validate_image_file(jpeg)[0])
            report = report_duplicates(root, perceptual=True)
            self.assertEqual(len(report["exact"]), 1)
            self.assertEqual(set(report["exact"][0]["paths"]), {"1.png", "2.png"})
            self.assertEqual(len(report["invalid"]), 2)
            self.assertEqual((root / "1.png").read_bytes(), PNG)

    def test_explicit_index_only_accepts_tracked_files_in_collection(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "collection"
            root.mkdir()
            image = root / "1.png"
            image.write_bytes(PNG)
            outside = Path(tmp) / "other.png"
            outside.write_bytes(PNG)
            database = Path(tmp) / "tracking.sqlite3"
            db = sqlite3.connect(database)
            db.execute("CREATE TABLE tracked_images (image_id TEXT, path TEXT, quality TEXT)")
            db.executemany("INSERT INTO tracked_images VALUES (?, ?, 'HD')",
                           [("1", str(image)), ("2", str(outside))])
            db.commit()
            db.close()
            self.assertEqual(index_tracked_collection(root, database, "HD"), 1)
            db = sqlite3.connect(database)
            try:
                digest = content_index.sha256_file(image)
                self.assertEqual(list(content_index.candidates(db, root, "HD", digest, len(PNG))), [image.resolve()])
                self.assertEqual(list(content_index.candidates(db, root, "SD", digest, len(PNG))), [])
            finally:
                db.close()
