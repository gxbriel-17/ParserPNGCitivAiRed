from __future__ import annotations

import base64
import tempfile
import unittest
from pathlib import Path

from core.contracts import FilterPolicy, JobSpec
from core.downloader_args import build_downloader_args
from core.tag_search import (
    TagSearchScope,
    cache_tag_lookup,
    get_cached_tag_lookup,
    parse_numeric_tag_ids,
    parse_tag_tokens,
    write_tag_search_info,
)
import civit_image_downloader as engine

VALID_1X1_PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII="
)


class TagSearchUnitTests(unittest.TestCase):
    def test_parse_tokens_and_numeric_ids_never_guess_names(self):
        tokens = parse_tag_tokens("#anime #illustration 5133, anime:4")
        self.assertEqual(tokens, ["anime", "illustration", "5133", "anime:4"])
        ids, unresolved = parse_numeric_tag_ids(tokens)
        self.assertEqual(ids, ["5133", "4"])
        self.assertEqual(unresolved, ["anime", "illustration"])

    def test_tag_lookup_cache_ttl(self):
        cache_tag_lookup("anime", [("4", "anime")], now=100.0)
        self.assertEqual(get_cached_tag_lookup("anime", now=110.0), [("4", "anime")])
        self.assertIsNone(get_cached_tag_lookup("anime", now=5000.0))

    def test_scope_contract_and_args(self):
        scope = TagSearchScope(tag_ids=("5133", "4"), match_mode="AND", labels=("anime", "illustration"))
        self.assertEqual(scope.tag_ids, ("4", "5133"))
        self.assertIn("anime + illustration", scope.folder_name)

        job = JobSpec(
            source="civitai",
            output_dir="downloads",
            target_type="image_tags",
            search_tags=scope.tag_ids,
            tag_match="AND",
            complete_tag_carousels=True,
            filter_policy=FilterPolicy(),
        )
        args = build_downloader_args(job, folder_name=scope.folder_name)
        self.assertIn("--mode", args)
        self.assertEqual(args[args.index("--mode") + 1], "5")
        self.assertEqual(args[args.index("--tag_search_ids") + 1], "4,5133")
        self.assertEqual(args[args.index("--tag_match") + 1], "AND")

        with tempfile.TemporaryDirectory() as tmp:
            info = write_tag_search_info(Path(tmp), scope, sort="Most Reactions", period="Week")
            text = info.read_text(encoding="utf-8")
            self.assertIn("Tag IDs: 4, 5133", text)
            self.assertIn("Match Mode: AND", text)


class GlobalTagSearchIntegrationTests(unittest.IsolatedAsyncioTestCase):
    async def test_and_intersection_and_carousel_completion_without_tag_on_extra_frame(self):
        with tempfile.TemporaryDirectory() as tmp:
            args = engine.argparse.Namespace(
                mode=5,
                tag_search_ids="4,5133",
                tag_match="AND",
                no_tag_carousels=False,
                model_id=None,
                model_version_id=None,
                tags=None,
                output_dir=tmp,
                quality=2,
                redownload=2,
                semaphore_limit=2,
                max_images=0,
                max_new_images=1,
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
                max_per_model=None,
                deep_scan=False,
                gui_progress=False,
                verify_existing_posts=False,
                restart_scan=False,
                balanced_versions=False,
                separate_carousel_quota=True,
                repair_downloads=False,
            )
            dl = engine.CivitaiDownloader(args)
            dl.run_results["image_tags:AND:4,5133"] = {
                "success_count": 0, "skipped_count": 0, "no_meta_count": 0,
                "api_items": 0, "status": "Pending", "reason": None, "sub_details": {},
            }

            async def fake_fetch_page(url: str):
                if "tags=4" in url:
                    return {
                        "items": [
                            {"id": 100, "postId": 70, "username": "u1", "browsingLevel": 1, "url": "https://image.civitai.com/100.png"},
                            {"id": 200, "postId": 71, "username": "u2", "browsingLevel": 1, "url": "https://image.civitai.com/200.png"},
                        ],
                        "metadata": {},
                    }
                if "tags=5133" in url:
                    return {
                        "items": [
                            {"id": 200, "postId": 71, "username": "u2", "browsingLevel": 1, "url": "https://image.civitai.com/200.png"},
                            {"id": 300, "postId": 72, "username": "u3", "browsingLevel": 1, "url": "https://image.civitai.com/300.png"},
                        ],
                        "metadata": {},
                    }
                if "postId=71" in url:
                    return {
                        "items": [
                            {"id": 200, "postId": 71, "username": "u2", "browsingLevel": 1, "url": "https://image.civitai.com/200.png"},
                            {"id": 201, "postId": 71, "username": "u2", "browsingLevel": 1, "url": "https://image.civitai.com/201.png"},
                            {"id": 999, "postId": 88, "username": "other", "browsingLevel": 1, "url": "https://image.civitai.com/999.png"},
                        ],
                        "metadata": {},
                    }
                return {"items": [], "metadata": {}}

            scheduled = []

            async def fake_single(item, *a, **kw):
                is_extra = bool(a[4]) if len(a) > 4 else bool(kw.get("carousel_extra", False))
                scheduled.append((str(item["id"]), is_extra))
                if not is_extra:
                    dl.primary_images_downloaded_count += 1
                dl.new_images_downloaded_count += 1

            dl._fetch_api_page = fake_fetch_page
            dl._handle_single_download = fake_single

            scope = TagSearchScope(tag_ids=("4", "5133"), match_mode="AND")
            target_dir = scope.output_dir(Path(tmp))
            await dl._run_global_tag_search(scope, str(target_dir), "image_tags:AND:4,5133", complete_carousels=True)

            # Only 200 intersected both tags, and 201 was fetched as carousel_extra (999 rejected for mismatched postId)
            self.assertEqual(scheduled, [("200", False), ("201", True)])
            self.assertTrue((target_dir / "search_info.txt").is_file())


if __name__ == "__main__":
    unittest.main()
