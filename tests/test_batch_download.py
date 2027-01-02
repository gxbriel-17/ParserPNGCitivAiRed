import io
import queue
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from core.batch_download import (batch_folder, batch_job_fingerprint, count_images,
                                 discover_urls, load_manifest, load_manifest_with_recovery,
                                 parse_urls, rename_legacy_folder, save_manifest,
                                 source_folder_names, validate_destination)
from core.contracts import FilterPolicy, JobSpec
from civitai_gui import CivitaiGui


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
            manifest["completed"]["key"] = {"files": 1}
            save_manifest(root, manifest)
            self.assertEqual(load_manifest(root), manifest)

    def test_queue_retries_failed_model_and_skips_completed(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            gui = CivitaiGui.__new__(CivitaiGui)
            gui.events = queue.Queue()
            gui.cancel_requested = False
            gui.process = None
            gui._blocklist_paths = lambda: (root / "a", root / "b")
            gui._handle_child_line = lambda line: None
            job = JobSpec(source="civitai", model_id="1", output_dir=tmp,
                          filter_policy=FilterPolicy(skip_prompt_blacklist=False), image_limit=5)
            plan = parse_urls("https://civitai.com/models/1 https://civitai.com/models/2")
            class Process:
                def __init__(self, code):
                    self.code = code
                    self.stdout = io.StringIO("")
                def wait(self):
                    return self.code
            with patch("civitai_gui.subprocess.Popen", side_effect=[Process(0), Process(1)]) as spawn:
                gui._run_batch(job, plan, root, load_manifest(root), "")
                self.assertEqual(spawn.call_count, 2)
                self.assertEqual(len(load_manifest(root)["completed"]), 1)
                self.assertIn("CIVITAI_TRACKING_DATABASE", spawn.call_args.kwargs["env"])
            with patch("civitai_gui.subprocess.Popen", return_value=Process(0)) as spawn:
                gui._run_batch(job, plan, root, load_manifest(root), "")
                self.assertEqual(spawn.call_count, 1)
                self.assertIn("--max_new_images", spawn.call_args.args[0])

    def test_corrupt_manifest_recovers_from_bak_and_preserves_corrupt(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            save_manifest(root, {"version": 2, "completed": {"model:1": {"files": 3}}, "in_progress": {}})
            save_manifest(root, {"version": 2, "completed": {"model:1": {"files": 3}, "model:2": {"files": 4}}, "in_progress": {}})
            (root / ".civitai-batch.json").write_text("{corrupt", encoding="utf-8")
            recovered, warning = load_manifest_with_recovery(root)
            self.assertEqual(list(recovered["completed"].keys()), ["model:1"])
            self.assertIsNotNone(warning)
            self.assertTrue(list(root.glob(".civitai-batch.corrupt.*.json")))

    def test_corrupt_manifest_and_bak_reconstructs_in_progress_from_sqlite(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            folder = batch_folder(root, "555", None, "My Model")
            (folder / "PG").mkdir(parents=True)
            img = folder / "PG" / "10.png"
            img.write_bytes(b"pngdata")
            db = sqlite3.connect(root / ".batch-tracking.sqlite3")
            db.execute("CREATE TABLE tracked_images (image_key TEXT PRIMARY KEY, image_id TEXT, quality TEXT, path TEXT, target_type TEXT, target_value TEXT)")
            db.execute("INSERT INTO tracked_images VALUES ('k1', '10', 'HD', ?, 'model', '555')", (str(img),))
            db.commit()
            db.close()
            (root / ".civitai-batch.json").write_text("{corrupt", encoding="utf-8")
            (root / ".civitai-batch.json.bak").write_text("{corrupt-bak", encoding="utf-8")
            recovered, warning = load_manifest_with_recovery(root)
            self.assertEqual(recovered["completed"], {})
            self.assertIn("model:555", recovered["in_progress"])
            self.assertTrue(recovered["in_progress"]["model:555"]["reconstructed"])
            self.assertIsNotNone(warning)

    def test_batch_job_fingerprint_changes_on_param_change(self):
        plan = parse_urls("https://civitai.com/models/1")
        job1 = JobSpec(source="civitai", model_id="1", output_dir="out", image_limit=10)
        job2 = JobSpec(source="civitai", model_id="1", output_dir="out", image_limit=20)
        self.assertNotEqual(batch_job_fingerprint(job1, plan), batch_job_fingerprint(job2, plan))
