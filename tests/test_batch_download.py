import io
import queue
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from core.batch_download import (batch_folder, count_images, discover_urls, load_manifest,
                                 parse_urls, rename_legacy_folder, save_manifest,
                                 source_folder_names, validate_destination)
from core.contracts import FilterPolicy, JobSpec


class BatchTests(unittest.TestCase):
    def test_plain_and_markdown_red_links_are_accepted(self):
        url = "https://civitai.red/models/1325426/amanatsu-illustrious"
        plan = parse_urls(f"[{url}]({url})\n{url}")
        self.assertEqual(plan, [("1325426", None, url)])

    def test_named_folder_and_legacy_migration_update_tracking(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source, dest = root / "source", root / "dest"
            (source / "Anime Style [123]").mkdir(parents=True)
            names = source_folder_names(source)
            named = batch_folder(dest, "123", None, names["123"])
            self.assertEqual(named.name, "Anime Style [123]")
            legacy = dest / "Model_ID_Search" / "model_123"
            legacy.mkdir(parents=True)
            image = legacy / "R" / "1.png"
            image.parent.mkdir()
            image.write_bytes(b"image")
            db = sqlite3.connect(dest / ".batch-tracking.sqlite3")
            db.execute("CREATE TABLE tracked_images (image_key TEXT PRIMARY KEY, path TEXT)")
            db.execute("INSERT INTO tracked_images VALUES (?, ?)", ("key", str(image)))
            db.commit()
            db.close()
            self.assertEqual(batch_folder(dest, "123", None, names["123"]), legacy)
            renamed = rename_legacy_folder(dest, "123", names["123"])
            self.assertEqual(renamed, named)
            self.assertTrue((renamed / "R" / "1.png").is_file())
            db = sqlite3.connect(dest / ".batch-tracking.sqlite3")
            try:
                self.assertEqual(Path(db.execute("SELECT path FROM tracked_images").fetchone()[0]),
                                 renamed.resolve() / "R" / "1.png")
            finally:
                db.close()

    def test_discovery_and_destination(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = root / "Model_ID_Search"
            source.mkdir()
            for name in ("Title [123]", "model_456", "unrelated"):
                (source / name).mkdir()
            self.assertEqual(len(discover_urls(source)), 2)
            with self.assertRaises(ValueError):
                validate_destination(source, source / "new")
            validate_destination(source, root / "rebuild")
            self.assertEqual(len(parse_urls("\n".join(discover_urls(source)) * 1)), 2)

    def test_manifest_and_count(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            folder = batch_folder(root, "123", None)
            folder.mkdir(parents=True)
            (folder / "1.png").write_bytes(b"image")
            (folder / "2.png.part").write_bytes(b"partial")
            self.assertEqual(count_images(folder), 1)
            manifest = load_manifest(root)
            manifest["completed"]["key"] = {"files": 1, "url": "https://civitai.com/models/123"}
            save_manifest(root, manifest)
            self.assertEqual(load_manifest(root), manifest)
