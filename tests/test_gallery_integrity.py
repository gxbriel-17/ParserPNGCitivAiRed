import json
import logging
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

from core.gallery_integrity import author_config, author_rejection, gallery_rejection, parse_authors

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "CivitAI_Image_grabber_upstream"))
import civit_image_downloader as engine


class GalleryPolicyTests(unittest.TestCase):
    def test_shared_policy_cases(self):
        fixture = json.loads((ROOT / "tests/fixtures/gallery-policy.json").read_text(encoding="utf-8"))
        entries = parse_authors(fixture["input"])
        self.assertEqual([{k: e[k] for k in ("kind", "value")} for e in entries], fixture["entries"])
        policy = author_config({"entries": entries})
        for case in fixture["cases"]:
            reason = gallery_rejection(case["item"], [42], 7) or author_rejection(case["item"], policy)
            self.assertEqual(reason, case["reason"])


class DesktopEnqueueTests(unittest.IsolatedAsyncioTestCase):
    async def test_mixed_carousel_only_schedules_verified_allowed_once(self):
        fixture = json.loads((ROOT / "tests/fixtures/gallery-policy.json").read_text(encoding="utf-8"))
        dl = engine.CivitaiDownloader.__new__(engine.CivitaiDownloader)
        dl.logger = logging.getLogger(__name__)
        dl.args = SimpleNamespace()
        dl.author_config = author_config({"entries": parse_authors(fixture["input"])})
        dl.db_conn = None
        dl.deep_scan = dl.skip_videos = dl.videos_only = False
        dl.allow_redownload = 1
        dl.max_images = dl.max_new_images = dl.max_per_model = None
        dl.new_images_downloaded_count = 0
        dl.scheduled_image_keys = set()
        dl.skipped_reasons_summary = {}
        dl.quality = "HD"
        dl.mode = "4"
        result = {"skipped_count": 0}
        dl._get_result_entry = lambda *_: result
        dl._handle_single_download = AsyncMock()
        items = [case["item"] for case in fixture["cases"]]
        info = {"gallery_items": [], "model_version_id": 42, "_requested_post_id": "7"}
        await dl._process_api_items(items + [items[-1]], ".", info, "modelVersion:42")
        self.assertEqual(dl._handle_single_download.await_count, 1)
        self.assertEqual(dl._handle_single_download.await_args.args[0]["id"], 7)
        self.assertEqual(dl.skipped_reasons_summary["Duplicate gallery image"], 1)
        self.assertEqual(dl.skipped_reasons_summary["Invalid postId"], 2)

        dl._handle_single_download.reset_mock()
        dl.max_new_images = 1
        dl.scheduled_image_keys.clear()
        allowed = items[-1]
        frames = [allowed, {**allowed, "id": 8}, {**allowed, "id": 9, "postId": 8}]
        await dl._process_api_items(frames, ".", {"gallery_items": [], "model_version_id": 42}, "modelVersion:42")
        self.assertEqual(dl._handle_single_download.await_count, 2)


if __name__ == "__main__":
    unittest.main()
