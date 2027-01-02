from __future__ import annotations

import asyncio
import base64
import tempfile
import unittest
from pathlib import Path

from core.contracts import FilterPolicy, JobSpec
from core.downloader_args import build_downloader_args
from core.settings_store import load_settings, save_settings
from core.strategies import ModelVersionMeta, sort_versions_newest_first
import civit_image_downloader as engine

VALID_1X1_PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII="
)


class DownloadStrategiesTests(unittest.TestCase):
    def test_sort_versions_uses_published_at_desc_never_updated_at_or_id(self):
        versions = [
            {"id": 100, "name": "v1.0", "publishedAt": "2024-01-01T00:00:00Z", "updatedAt": "2026-12-01T00:00:00Z"},
            {"id": 200, "name": "v2.0", "publishedAt": "2025-06-01T00:00:00Z", "updatedAt": "2025-06-01T00:00:00Z"},
            {"id": 300, "name": "v3.0-draft", "publishedAt": "2026-01-01T00:00:00Z", "status": "Draft"},
            {"id": 50, "name": "v0.5-unknown", "publishedAt": None},
            {"id": 60, "name": "v0.6-unknown", "publishedAt": ""},
        ]
        ordered = sort_versions_newest_first(versions)
        self.assertEqual([v.version_id for v in ordered], [200, 100, 60, 50])

    def test_contract_args_and_settings_support_newest_first(self):
        job = JobSpec(
            source="civitai",
            model_id="42",
            output_dir="downloads",
            version_distribution="newest_first",
            filter_policy=FilterPolicy(),
        )
        args = build_downloader_args(job, folder_name="Model [42]")
        self.assertIn("--version_strategy", args)
        self.assertEqual(args[args.index("--version_strategy") + 1], "newest_first")

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "settings.json"
            save_settings(path, {"version_distribution": "newest_first", "batch_version_distribution": "combined"})
            loaded = load_settings(path)
            self.assertEqual(loaded["version_distribution"], "newest_first")
            self.assertEqual(loaded["batch_version_distribution"], "combined")


class NewestFirstIntegrationTests(unittest.IsolatedAsyncioTestCase):
    async def test_newest_first_drains_newest_version_and_stops_at_limit(self):
        with tempfile.TemporaryDirectory() as tmp:
            args = engine.argparse.Namespace(
                mode=2,
                model_id="777",
                output_dir=tmp,
                quality=2,
                redownload=2,
                semaphore_limit=2,
                max_images=0,
                max_new_images=2,
                no_videos=True,
                videos_only=False,
                max_path=240,
                no_sort=True,
                no_meta_files=True,
                retries=1,
                timeout=10,
                debug=False,
                gallery_sort="Most Reactions",
                gallery_period="AllTime",
                gallery_nsfw="Account",
                gallery_base_models=None,
                gallery_tag_ids=None,
                gallery_username=None,
                browsing_levels="1,2,4,8,16",
                min_width=0,
                min_height=0,
                orientation="any",
                min_reactions=0,
                require_meta=False,
                include_words=None,
                exclude_words=None,
                skip_prompt_blacklist=False,
                blocked_authors=None,
                gender_filter="any",
                folder_name=None,
                filter_tags=None,
                disable_prompt_check="n",
                username=None,
                model_version_id=None,
                tags=None,
                max_per_model=None,
                deep_scan=False,
                gui_progress=False,
                verify_existing_posts=False,
                restart_scan=False,
                balanced_versions=False,
                version_strategy="newest_first",
                separate_carousel_quota=True,
                repair_downloads=False,
            )
            dl = engine.CivitaiDownloader(args)
            dl.run_results["model:777"] = {
                "success_count": 0, "skipped_count": 0, "no_meta_count": 0,
                "api_items": 0, "status": "Pending", "reason": None, "sub_details": {},
            }

            async def fake_meta(_model_id):
                return [
                    ModelVersionMeta(version_id=10, name="v1.0", published_at="2024-01-01T00:00:00Z"),
                    ModelVersionMeta(version_id=20, name="v2.0", published_at="2025-05-01T00:00:00Z"),
                    ModelVersionMeta(version_id=30, name="v3.0", published_at="2026-01-01T00:00:00Z"),
                ]

            requested_versions = []

            async def fake_version_download(url, target_dir, info, context, model_version_id):
                requested_versions.append(model_version_id)
                if model_version_id == 30:
                    # Latest version has 0 matching images (exhausted)
                    info["_balance_state"]["exhausted"] = True
                    return 0
                if model_version_id == 20:
                    dl.new_images_downloaded_count = 2
                    dl.primary_images_downloaded_count = 2
                    dl.images_downloaded_count = 2
                    return 2
                raise AssertionError("Older version 10 should not be requested after limit is reached")

            dl._get_model_versions_with_meta = fake_meta
            dl._run_model_version_gallery_download = fake_version_download

            total = await dl._run_newest_first_model_download("777", tmp, "model:777", {})
            self.assertEqual(total, 2)
            self.assertEqual(requested_versions, [30, 20])


if __name__ == "__main__":
    unittest.main()
