from image_fixtures import PNG
import asyncio
import logging
import json
import sqlite3
import sys
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "CivitAI_Image_grabber_upstream"))
from civit_image_downloader import CivitaiDownloader
from core.gallery_recovery import GalleryRecoveryStore


class GalleryRecoveryTests(unittest.TestCase):
    def test_validated_post_cache_reused_across_scopes_and_local_file_check(self):
        async def run(directory):
            root = Path(directory)
            (root / "1.png").write_bytes(b"image")
            (root / "2.png").write_bytes(b"image")
            store = GalleryRecoveryStore(directory)
            try:
                dl = CivitaiDownloader.__new__(CivitaiDownloader)
                dl.logger = logging.getLogger("test")
                dl.args = SimpleNamespace(restart_scan=False, gallery_nsfw="Account")
                dl.allow_redownload = 2
                dl.max_new_images = 0
                dl.max_images = 0
                dl.semaphore_limit = 2
                dl._completed_carousel_posts = set()
                dl._gallery_failed_image_ids = set()
                dl.skipped_reasons_summary = {}
                dl._gallery_browsing_level = lambda: None
                dl._image_api_url = lambda **kw: str(kw["postId"])
                dl._next_gallery_page = lambda *args: None
                dl._report_stage_progress = lambda *args, **kwargs: None
                dl._save_gallery_checkpoint = lambda *args: None
                dl._find_existing_image_path = lambda image_id, *_: str(root / f"{image_id}.png")
                dl._fetch_api_page = AsyncMock(return_value={"items": [
                    {"id": 1, "postId": 7}, {"id": 2, "postId": 7}]})
                dl._process_api_items = AsyncMock()
                frames = [{"id": 1, "postId": 7}, {"id": 2, "postId": 7}]
                def info(scope):
                    return {"selected_carousel_post_ids": {"7"}, "started_carousel_post_ids": {"7"},
                            "_recovery_store": store, "_cache_scope": scope}
                await dl._complete_known_gallery_carousels(directory, frames, info("gallery"), "test")
                audit = info("audit")
                audit.update(_local_audit=True, disk_scan_root=directory)
                await dl._complete_known_gallery_carousels(directory, frames, audit, "test")
                self.assertEqual(dl._fetch_api_page.await_count, 1)
                self.assertEqual(dl._process_api_items.await_count, 1)
                self.assertIn("7", audit["completed_carousel_posts"])
                (root / "2.png").unlink()
                missing = info("audit-again")
                missing.update(_local_audit=True, disk_scan_root=directory)
                await dl._complete_known_gallery_carousels(directory, frames, missing, "test")
                self.assertEqual(dl._fetch_api_page.await_count, 1)
                self.assertEqual(dl._process_api_items.await_count, 2)
            finally:
                store.close()
        with tempfile.TemporaryDirectory() as directory:
            asyncio.run(run(directory))

    def test_single_observed_frame_is_checked_and_invalid_post_remains_retryable(self):
        async def run():
            dl = CivitaiDownloader.__new__(CivitaiDownloader)
            dl.logger = logging.getLogger("test")
            dl.args = SimpleNamespace(restart_scan=False, gallery_nsfw="Account")
            dl._completed_carousel_posts = set()
            dl.skipped_reasons_summary = {}
            dl._gallery_browsing_level = lambda: None
            dl._image_api_url = lambda **kw: str(kw["postId"])
            dl._next_gallery_page = lambda *args: None
            dl._report_stage_progress = lambda *args, **kwargs: None
            dl._fetch_api_page = AsyncMock(return_value={"items": [
                {"id": 1, "postId": 7}, {"id": 2, "postId": 7}, {"id": 3, "postId": 99}
            ]})
            dl._process_api_items = AsyncMock()
            info = {"selected_carousel_post_ids": {"7"}, "started_carousel_post_ids": {"7"}}
            await dl._complete_known_gallery_carousels("unused", [{"id": 1, "postId": 7}], info, "test")
            self.assertEqual([x["id"] for x in dl._process_api_items.await_args.args[0]], [1, 2])
            self.assertNotIn("7", info["completed_carousel_posts"])
            self.assertIn("7", info["post_cursors"])
        asyncio.run(run())

    def test_organizer_uses_only_present_frames_for_rating_and_group(self):
        async def run(directory):
            root = Path(directory)
            incoming = root / ".incoming"
            incoming.mkdir()
            (incoming / "1.png").write_bytes(b"one")
            dl = CivitaiDownloader.__new__(CivitaiDownloader)
            dl.logger = logging.getLogger("test")
            dl._disk_image_indexes = {}
            dl.quality = "HD"
            dl._report_stage_progress = lambda *args, **kwargs: None
            dl.mark_image_as_downloaded = AsyncMock()
            items = [{"id": 1, "postId": 7, "username": "artist", "browsingLevel": 4},
                     {"id": 2, "postId": 7, "username": "artist", "browsingLevel": 8}]
            await dl._organize_model_gallery(directory, items, "model:1")
            self.assertTrue((root / "R" / "1.png").exists())
            (incoming / "2.png").write_bytes(b"two")
            dl._disk_image_indexes.clear()
            await dl._organize_model_gallery(directory, items, "model:1")
            groups = list((root / "Карусель" / "X").iterdir())
            self.assertEqual(len(groups), 1)
            self.assertTrue((groups[0] / "1.png").exists())
            self.assertTrue((groups[0] / "2.png").exists())
        with tempfile.TemporaryDirectory() as directory:
            asyncio.run(run(directory))

    def test_organizer_preserves_conflicting_staged_image(self):
        async def run(directory):
            root = Path(directory)
            incoming = root / ".incoming"
            incoming.mkdir()
            (incoming / "1.png").write_bytes(b"new")
            (root / "R").mkdir()
            (root / "R" / "1.png").write_bytes(b"existing")
            dl = CivitaiDownloader.__new__(CivitaiDownloader)
            dl.logger = logging.getLogger("test")
            dl._disk_image_indexes = {}
            dl.quality = "HD"
            dl._report_stage_progress = lambda *args, **kwargs: None
            dl.mark_image_as_downloaded = AsyncMock()
            await dl._organize_model_gallery(directory, [{"id": 1, "postId": 7, "browsingLevel": 4}], "model:1")
            self.assertEqual((incoming / "1.png").read_bytes(), b"new")
            self.assertEqual((root / "R" / "1.png").read_bytes(), b"existing")
            dl.mark_image_as_downloaded.assert_not_awaited()
        with tempfile.TemporaryDirectory() as directory:
            asyncio.run(run(directory))

    def test_batch_tracking_checks_context_quality_and_disk(self):
        async def run(directory):
            dl = CivitaiDownloader.__new__(CivitaiDownloader)
            dl.db_conn = sqlite3.connect(":memory:")
            dl.tracking_lock = asyncio.Lock()
            dl.logger = logging.getLogger("test")
            dl.db_conn.execute("CREATE TABLE tracked_images (image_key TEXT, path TEXT)")
            existing = Path(directory) / "1.png"
            existing.write_bytes(b"image")
            dl.db_conn.executemany("INSERT INTO tracked_images VALUES (?, ?)", [
                ("model:7_1_HD", str(existing)), ("model:7_2_HD", str(existing) + ".missing"),
                ("model:8_3_HD", str(existing)), ("model:7_4_SD", str(existing)),
            ])
            try:
                found = await dl._tracked_gallery_ids([{"id": n} for n in range(1, 5)], "HD", "model:7")
                self.assertEqual(found, {"1"})
            finally:
                dl.db_conn.close()
        with tempfile.TemporaryDirectory() as directory:
            asyncio.run(run(directory))

    def test_carousel_workers_overlap_and_leave_failed_post_retryable(self):
        async def run():
            dl = CivitaiDownloader.__new__(CivitaiDownloader)
            dl.logger = logging.getLogger("test")
            dl.args = SimpleNamespace(restart_scan=False, gallery_nsfw="Account")
            dl.allow_redownload = 2
            dl.semaphore_limit = 3
            dl._completed_carousel_posts = set()
            dl._gallery_failed_image_ids = set()
            dl.skipped_reasons_summary = {}
            dl._gallery_browsing_level = lambda: None
            dl._image_api_url = lambda **kw: str(kw["postId"])
            dl._next_gallery_page = lambda *args: None
            dl._report_stage_progress = lambda *args, **kwargs: None
            async def fetch(url):
                return {"items": [{"id": int(url), "postId": int(url)}]}
            dl._fetch_api_page = AsyncMock(side_effect=fetch)
            active = peak = 0
            async def process(items, *args):
                nonlocal active, peak
                active += 1
                peak = max(peak, active)
                await asyncio.sleep(0.02)
                if items[0]["id"] == 2:
                    dl._gallery_failed_image_ids.add("2")
                active -= 1
            dl._process_api_items = AsyncMock(side_effect=process)
            gallery = [{"id": n * 10 + offset, "postId": n}
                       for n in range(1, 6) for offset in (0, 1)]
            info = {"selected_carousel_post_ids": {str(n) for n in range(1, 6)}}
            await dl._complete_known_gallery_carousels("unused", gallery, info, "test")
            self.assertGreater(peak, 1)
            self.assertLessEqual(peak, 3)
            self.assertNotIn("2", info["completed_carousel_posts"])
            self.assertEqual(len(info["completed_carousel_posts"]), 4)
        asyncio.run(run())

    def test_scoped_gallery_index_survives_restart(self):
        with tempfile.TemporaryDirectory() as directory:
            store = GalleryRecoveryStore(directory)
            store.remember_images([{"id": 1, "postId": 7}], "a")
            store.remember_images([{"id": 2, "postId": 8}], "b")
            store.close()
            store = GalleryRecoveryStore(directory)
            try:
                self.assertEqual([x["id"] for x in store.gallery_images("a")], [1])
                store.reset_gallery("a")
                self.assertEqual(store.gallery_images("a"), [])
                self.assertEqual([x["id"] for x in store.gallery_images("b")], [2])
            finally:
                store.close()

    def test_legacy_checkpoint_recovery_never_looks_up_unknown_images(self):
        async def run(directory):
            incoming = Path(directory) / ".incoming"
            incoming.mkdir()
            for image_id in (1, 2):
                (incoming / f"{image_id}.png").write_bytes(PNG)
            (incoming / ".api-resume-test.json").write_text(json.dumps({
                "gallery_items": [{"id": 1, "postId": 9, "username": "artist"}]
            }), encoding="utf8")
            store = GalleryRecoveryStore(directory)
            dl = CivitaiDownloader.__new__(CivitaiDownloader)
            dl.logger = logging.getLogger("test")
            dl._organize_model_gallery = AsyncMock()
            dl._fetch_api_page = AsyncMock()
            try:
                await dl._recover_incoming(str(incoming), directory, store, "test")
                self.assertEqual(dl._organize_model_gallery.await_args.args[1][0]["id"], 1)
                dl._fetch_api_page.assert_not_awaited()
                self.assertTrue((incoming / "2.png").exists())
            finally:
                store.close()
        with tempfile.TemporaryDirectory() as directory:
            asyncio.run(run(directory))

    def test_store_survives_restart_and_scopes_expire(self):
        with tempfile.TemporaryDirectory() as directory:
            store = GalleryRecoveryStore(directory)
            items = [{"id": 1, "postId": 7, "username": "artist", "browsingLevel": 4}]
            store.remember_images(items)
            store.remember_post("scope", "7", items)
            store.close()
            store = GalleryRecoveryStore(directory)
            try:
                self.assertEqual(store.image(1)["postId"], 7)
                self.assertEqual(len(store.post_images(7)), 1)
                self.assertEqual(store.post("scope", 7), items)
                self.assertIsNone(store.post("other", 7))
                with patch("core.gallery_recovery.time.time", return_value=time.time() + store.CACHE_TTL + 1):
                    self.assertIsNone(store.post("scope", 7))
            finally:
                store.close()

    def test_recover_only_valid_finished_images_and_keep_partials(self):
        async def run(directory):
            root = Path(directory)
            incoming = root / ".incoming"
            incoming.mkdir()
            (incoming / "1.png").write_bytes(PNG)
            (incoming / "2.png.part").write_bytes(b"partial")
            (incoming / "3.png").write_bytes(b"invalid")
            store = GalleryRecoveryStore(directory)
            store.remember_images([{"id": 1, "postId": 7}, {"id": 4, "postId": 7}])
            dl = CivitaiDownloader.__new__(CivitaiDownloader)
            dl.logger = logging.getLogger("test")
            dl._organize_model_gallery = AsyncMock()
            dl._fetch_api_page = AsyncMock()
            try:
                await dl._recover_incoming(str(incoming), directory, store, "test")
                recovered = dl._organize_model_gallery.await_args.args[1]
                self.assertEqual({str(item["id"]) for item in recovered}, {"1", "4"})
                dl._fetch_api_page.assert_not_awaited()
                self.assertTrue((incoming / "2.png.part").exists())
                self.assertTrue((incoming / "3.png").exists())
            finally:
                store.close()
        with tempfile.TemporaryDirectory() as directory:
            asyncio.run(run(directory))

    def test_cached_posts_avoid_api_and_next_fetch_overlaps_download(self):
        async def run(directory):
            store = GalleryRecoveryStore(directory)
            store.remember_post("scope", "10", [{"id": 1, "postId": 10}])
            dl = CivitaiDownloader.__new__(CivitaiDownloader)
            dl.logger = logging.getLogger("test")
            dl.args = SimpleNamespace(restart_scan=False, gallery_nsfw="Account")
            dl.allow_redownload = 2
            dl._completed_carousel_posts = set()
            dl.skipped_reasons_summary = {}
            dl._gallery_browsing_level = lambda: None
            dl._image_api_url = lambda **kw: str(kw["postId"])
            dl._next_gallery_page = lambda *args: None
            dl._report_stage_progress = lambda *args, **kwargs: None
            dl._save_gallery_checkpoint = lambda *args: None
            fetched = asyncio.Event()
            async def fetch(url):
                self.assertEqual(url, "20")
                fetched.set()
                return {"items": [{"id": 3, "postId": 20}]}
            async def process(items, *args):
                if items[0]["postId"] == 10:
                    await asyncio.wait_for(fetched.wait(), 1)
            dl._fetch_api_page = AsyncMock(side_effect=fetch)
            dl._process_api_items = AsyncMock(side_effect=process)
            info = {"selected_carousel_post_ids": {"10", "20"},
                    "_recovery_store": store, "_cache_scope": "scope"}
            try:
                count = await dl._complete_known_gallery_carousels(
                    directory, [{"id": 1, "postId": 10}, {"id": 2, "postId": 10},
                                {"id": 3, "postId": 20}, {"id": 4, "postId": 20}], info, "test")
                self.assertEqual(count, 2)
                self.assertEqual(dl._fetch_api_page.await_count, 1)
                self.assertEqual(info["completed_carousel_posts"], {"10", "20"})
                self.assertEqual(store.connection.execute(
                    "SELECT COUNT(*) FROM posts WHERE post_id='20' AND scope LIKE 'complete-post-v1:%'"
                ).fetchone()[0], 1)
            finally:
                store.close()
        with tempfile.TemporaryDirectory() as directory:
            asyncio.run(run(directory))
