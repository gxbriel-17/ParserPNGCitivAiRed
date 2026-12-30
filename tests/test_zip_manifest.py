from __future__ import annotations

import json
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from zipfile import ZipFile
from unittest.mock import patch

from zip_downloads import create_manifest_zip
from core.gallery_integrity import init_provenance


class ZipManifestTests(unittest.TestCase):
    def setUp(self):
        policy = patch("zip_downloads.load_authors", return_value={"enabled": False})
        policy.start()
        self.addCleanup(policy.stop)

    def create_db(self, path: Path, rows: list[tuple[str, str, str, str, str]]) -> None:
        with closing(sqlite3.connect(path)) as connection:
            connection.execute(
                "CREATE TABLE tracked_images (image_id TEXT, path TEXT, target_type TEXT, target_value TEXT, quality TEXT)"
            )
            connection.executemany("INSERT INTO tracked_images VALUES (?, ?, ?, ?, ?)", rows)
            init_provenance(connection)
            for image_id, _path, target_type, target_id, quality in rows:
                proof = {"image_id": image_id, "model_id": target_id if target_type == "model" else None,
                         "model_version_ids": [target_id], "username": "test-author",
                         "post_id": "123", "membership_confirmed": True, "source": "/api/v1/images"}
                connection.execute("INSERT INTO gallery_provenance VALUES (?, ?, ?, ?, ?)",
                                   (target_type, target_id, image_id, quality, json.dumps(proof)))
            connection.commit()

    def test_zip_contains_only_validated_tracked_images_and_manifest(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = root / "images"
            source.mkdir()
            image = source / "123.png"
            image.write_bytes(b"\x89PNG\r\n\x1a\nsynthetic")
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
            external.write_bytes(b"\x89PNG\r\n\x1a\nsynthetic")
            database = root / "tracking.sqlite"
            self.create_db(database, [("1", str(external), "model", "42", "HD")])
            with self.assertRaisesRegex(RuntimeError, "outside the selected output folder"):
                create_manifest_zip(source, root / "result.zip", database, "model", "42", "HD")

    def test_zip_rejects_legacy_unconfirmed_records(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            image = root / "123.png"
            image.write_bytes(b"\x89PNG\r\n\x1a\nsynthetic")
            database = root / "tracking.sqlite"
            self.create_db(database, [("123", str(image), "model", "42", "HD")])
            with closing(sqlite3.connect(database)) as connection:
                connection.execute("DELETE FROM gallery_provenance")
                connection.commit()
            with self.assertRaisesRegex(RuntimeError, "Нет подтверждённых"):
                create_manifest_zip(root, root / "result.zip", database, "model", "42", "HD")


if __name__ == "__main__":
    unittest.main()
