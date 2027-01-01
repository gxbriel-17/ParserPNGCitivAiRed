from __future__ import annotations

from image_fixtures import PNG

import json
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from zipfile import ZipFile

from zip_downloads import create_manifest_zip


class ZipManifestTests(unittest.TestCase):
    def create_db(self, path: Path, rows: list[tuple[str, str, str, str, str]]) -> None:
        with closing(sqlite3.connect(path)) as connection:
            connection.execute(
                "CREATE TABLE tracked_images (image_key TEXT, image_id TEXT, path TEXT, target_type TEXT, target_value TEXT, quality TEXT)"
            )
            connection.execute("CREATE TABLE image_provenance (image_key TEXT, target_type TEXT, target_value TEXT, payload TEXT)")
            for image_id, file, target_type, target_id, quality in rows:
                connection.execute("INSERT INTO tracked_images VALUES (?, ?, ?, ?, ?, ?)",
                                   (image_id, image_id, file, target_type, target_id, quality))
                payload = {"status": "gallery_verified", "target_type": target_type, "target_id": target_id}
                connection.execute("INSERT INTO image_provenance VALUES (?, ?, ?, ?)",
                                   (image_id, target_type, target_id, json.dumps(payload)))
            connection.commit()

    def test_zip_contains_only_validated_tracked_images_and_manifest(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = root / "images"
            source.mkdir()
            image = source / "123.png"
            image.write_bytes(PNG)
            (source / "untracked.png").write_bytes(b"not an image")
            database = root / "tracking.sqlite"
            self.create_db(database, [
                ("123", str(image), "model", "42", "HD"),
                ("555", str(image), "model", "99", "HD"),
            ])
            destination = root / "result.zip"
            self.assertEqual(create_manifest_zip(source, destination, database, "model", "42", "HD"), 1)
            with ZipFile(destination) as archive:
                self.assertEqual(set(archive.namelist()), {"123.png", "manifest.json"})
                manifest = json.loads(archive.read("manifest.json"))
            self.assertEqual(manifest["images"][0]["image_id"], "123")

    def test_zip_fails_instead_of_claiming_invalid_tracked_file_complete(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = root / "images"
            source.mkdir()
            image = source / "bad.png"
            image.write_bytes(b"html response")
            database = root / "tracking.sqlite"
            self.create_db(database, [("1", str(image), "model", "42", "HD")])
            with self.assertRaisesRegex(RuntimeError, "failed validation"):
                create_manifest_zip(source, root / "result.zip", database, "model", "42", "HD")

    def test_zip_rejects_tracked_paths_outside_selected_folder(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = root / "images"
            source.mkdir()
            external = root / "outside.png"
            external.write_bytes(PNG)
            database = root / "tracking.sqlite"
            self.create_db(database, [("1", str(external), "model", "42", "HD")])
            with self.assertRaisesRegex(RuntimeError, "outside the selected output folder"):
                create_manifest_zip(source, root / "result.zip", database, "model", "42", "HD")


if __name__ == "__main__":
    unittest.main()
