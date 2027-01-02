import logging
import sys
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch
from urllib.parse import parse_qs, urlparse

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "CivitAI_Image_grabber_upstream"))
from civit_image_downloader import CivitaiDownloader


class GalleryPaginationTests(unittest.TestCase):
    def setUp(self):
        self.engine = CivitaiDownloader.__new__(CivitaiDownloader)
        self.engine.logger = logging.getLogger(__name__)
        self.engine.args = SimpleNamespace(orientation="portrait")

    def test_cursor_without_next_page(self):
        url = self.engine._next_gallery_page(
            "https://civitai.com/api/v1/images?modelId=1&cursor=old",
            {"nextCursor": "feed:1:42"},
        )
        self.assertEqual(parse_qs(urlparse(url).query), {"modelId": ["1"], "cursor": ["feed:1:42"]})

    def test_end_and_invalid_url(self):
        self.assertIsNone(self.engine._next_gallery_page("https://civitai.com/api/v1/images", {}))
        with self.assertRaises(ValueError):
            self.engine._next_gallery_page("https://civitai.com/api/v1/images", {"nextPage": "https://example.org/api/x"})

    def test_orientation_reason(self):
        self.assertEqual(self.engine._filter_rejection_reason({"width": 100, "height": 50}), "Orientation")
        self.assertIsNone(self.engine._filter_rejection_reason({"width": 50, "height": 100}))

    def test_stage_progress_is_bounded_and_forced_at_boundaries(self):
        self.engine.args.gui_progress = True
        self.engine.new_images_downloaded_count = 12
        with patch.object(self.engine, "_report_stage_progress", wraps=self.engine._report_stage_progress):
            with patch("civit_image_downloader._emit_gui_event") as emit:
                import time
                started = time.monotonic()
                self.engine._report_stage_progress("carousels", 0, 10, started, force=True)
                self.engine._report_stage_progress("carousels", 1, 10, started)
                self.engine._report_stage_progress("carousels", 10, 10, started, force=True)
                self.assertEqual(emit.call_count, 2)
                self.assertEqual(emit.call_args.kwargs["done"], 10)
                self.assertEqual(emit.call_args.kwargs["downloaded"], 12)

    def test_orientation_boundaries_and_invalid_dimensions(self):
        cases = {
            "portrait": [(800, 1200, None), (1200, 800, "Orientation"), (800, 800, "Orientation")],
            "landscape": [(1200, 800, None), (800, 1200, "Orientation"), (800, 800, "Orientation")],
            "square": [(1000, 1000, None), (950, 1000, None), (949, 1000, "Orientation")],
        }
        for orientation, dimensions in cases.items():
            self.engine.args.orientation = orientation
            for width, height, expected in dimensions:
                with self.subTest(orientation=orientation, width=width, height=height):
                    self.assertEqual(self.engine._filter_rejection_reason({"width": width, "height": height}), expected)
            for item in ({}, {"width": -1, "height": 100}, {"width": "bad", "height": 100}):
                with self.subTest(orientation=orientation, item=item):
                    self.assertEqual(self.engine._filter_rejection_reason(item), "Orientation / missing dimensions")
        self.engine.args.orientation = "any"
        self.assertIsNone(self.engine._filter_rejection_reason({}))

    def test_checkpoint_is_atomic_and_scoped_to_filters(self):
        self.engine.quality = "HD"
        url = "https://civitai.com/api/v1/images?modelId=1"
        original = self.engine._gallery_checkpoint_key(url)
        self.engine.args.orientation = "any"
        self.assertNotEqual(original, self.engine._gallery_checkpoint_key(url))
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "checkpoint.json"
            self.engine._save_gallery_checkpoint({
                "_resume_path": str(path), "_resume_url": url,
                "gallery_items": [{"id": 123}], "selected_carousel_post_ids": {"45"},
            })
            saved = json.loads(path.read_text(encoding="utf-8"))
            self.assertEqual(saved["url"], url)
            self.assertEqual(saved["selected"], ["45"])
            self.assertEqual(saved["gallery_items"][0]["id"], 123)
            self.assertFalse(path.with_suffix(".json.tmp").exists())


class ModelGalleryTests(unittest.IsolatedAsyncioTestCase):
    async def test_tag_search_keeps_partial_results_and_marks_pagination_failure(self):
        engine = CivitaiDownloader.__new__(CivitaiDownloader)
        engine.logger = logging.getLogger(__name__)
        engine._get_client = AsyncMock(return_value=object())
        engine._search_models_by_tag_page = AsyncMock(side_effect=[
            {"items": [{"id": 1, "name": "Model", "tags": ["test"],
                        "modelVersions": [{"id": 2}]}],
             "metadata": {"nextPage": "next"}},
            ValueError("bad page"),
        ])
        engine._validate_next_page = lambda url: url
        with patch("civit_image_downloader.asyncio.sleep", new_callable=AsyncMock):
            found = await engine._search_models_by_tag("test")
        self.assertEqual(found[0][:3], (1, "Model", 2))
        self.assertEqual(engine._incomplete_tag_searches["test"], "processing_error_page_2")

    async def test_model_uses_one_gallery_across_versions(self):
        engine = CivitaiDownloader.__new__(CivitaiDownloader)
        engine.base_url = "https://civitai.com/api/v1/images"
        engine.logger = logging.getLogger(__name__)
        engine.args = SimpleNamespace(
            gallery_sort="Most Reactions", gallery_period="AllTime",
            browsing_levels="1,2,4,8", gallery_nsfw="Account",
            gallery_base_models=None, gallery_username=None, gallery_tag_ids="123",
        )
        engine._run_model_version_gallery_download = AsyncMock(return_value=42)
        engine._get_model_versions = AsyncMock(return_value=[(123, "version")])
        result = await engine._run_model_id_download("991328", "target", "model:991328")
        self.assertEqual(result, 42)
        engine._run_model_version_gallery_download.assert_awaited_once()
        url, target, info, context, version = engine._run_model_version_gallery_download.await_args.args
        query = parse_qs(urlparse(url).query)
        self.assertEqual(query["modelId"], ["991328"])
        self.assertEqual(query["withMeta"], ["true"])
        self.assertNotIn("modelVersionId", query)
        self.assertEqual(query["browsingLevel"], ["15"])
        self.assertEqual(query["tags"], ["123"])
        self.assertIsNone(version)
