import asyncio
import os
import sys
import tempfile
import unittest
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
UPSTREAM_DIR = PROJECT_ROOT / "CivitAI_Image_grabber_upstream"
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))
if str(UPSTREAM_DIR) not in sys.path:
    sys.path.insert(0, str(UPSTREAM_DIR))

import civit_image_downloader as engine  # noqa: E402
from core.author_blocklist import AuthorBlocklist, normalize_author_entry, parse_author_entries  # noqa: E402
from core.contracts import FilterPolicy, JobSpec  # noqa: E402
from core.downloader_args import build_downloader_args  # noqa: E402


class FakeJsonResponse:
    def __init__(self, json_data):
        self.status_code = 200
        self._json_data = json_data

    def json(self):
        return self._json_data

    def raise_for_status(self):
        return None


class AuthorBlocklistAndCarouselTests(unittest.TestCase):
    def test_parse_and_manage_author_blocklist(self):
        raw = "username1, username2 https://civitai.com/user/UserName3\nhttps://civitai.red/user/Artist_4 123456"
        entries = parse_author_entries(raw)
        self.assertEqual(entries, ["username1", "username2", "username3", "artist_4", "123456"])
        self.assertIsNone(normalize_author_entry("https://evil.example/user/bad"))

        with tempfile.TemporaryDirectory() as tmpdir:
            cfg_path = Path(tmpdir) / "author_blocklist.json"
            flat_path = Path(tmpdir) / "flat_authors.json"
            bl = AuthorBlocklist()
            added = bl.add_bulk(raw)
            self.assertEqual(added, 5)
            self.assertEqual(bl.search("artist"), ["artist_4"])
            self.assertTrue(bl.remove("https://civitai.com/user/UserName3"))
            self.assertNotIn("username3", bl.authors)

            bl.save(cfg_path)
            bl.sync_flat_list(flat_path)
            loaded = AuthorBlocklist.load(cfg_path)
            self.assertEqual(loaded.authors, bl.authors)
            self.assertEqual(AuthorBlocklist.load(flat_path).authors, bl.authors)

    def test_author_blocklist_safe_skip_when_author_missing(self):
        bl = AuthorBlocklist(["bad_author", "999"])
        self.assertEqual(bl.check_item({"id": 1, "username": "Bad_Author"}), "match")
        self.assertEqual(bl.check_item({"id": 2, "userId": 999}), "match")
        self.assertEqual(bl.check_item({"id": 3, "username": "good_author"}), "missing_author")
        self.assertEqual(bl.check_item({"id": 3, "username": "good_author", "userId": 123}), "no_match")
        self.assertEqual(AuthorBlocklist(["bad_author"]).check_item({"userId": 123}), "missing_author")
        self.assertEqual(AuthorBlocklist(["bad_author"]).check_item({"username": "good_author"}), "no_match")
        self.assertEqual(bl.check_item({"id": 4}), "missing_author")
        self.assertEqual(AuthorBlocklist([]).check_item({"id": 4}), "no_match")

    def test_job_spec_and_cli_args_include_blocked_authors(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            job = JobSpec(
                source="civitai",
                output_dir=tmpdir,
                model_id="991328",
                filter_policy=FilterPolicy(
                    browsing_levels=(1, 2, 4, 8, 16),
                    blocked_authors=("https://civitai.com/user/BadUser", "12345"),
                ),
            )
            self.assertEqual(job.filter_policy.blocked_authors, ("12345", "baduser"))
            args = build_downloader_args(job, folder_name="test_model")
            idx = args.index("--blocked_authors")
            self.assertEqual(args[idx + 1], "12345,baduser")

    def test_carousel_strict_post_id_and_per_frame_author_filter(self):
        async def run():
            with tempfile.TemporaryDirectory() as tmpdir:
                args = engine.argparse.Namespace(
                    mode=4,
                    model_version_id="100",
                    output_dir=tmpdir,
                    quality=2,
                    redownload=2,
                    semaphore_limit=5,
                    max_images=0,
                    max_new_images=0,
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
                    blocked_authors="blocked_artist",
                    gender_filter="any",
                    folder_name=None,
                    filter_tags=None,
                    disable_prompt_check="n",
                    username=None,
                    model_id=None,
                    tags=None,
                    max_per_model=None,
                    deep_scan=False,
                    gui_progress=False,
                )
                dl = engine.CivitaiDownloader(args)
                dl.run_results["modelVersion:100"] = {
                    "success_count": 0, "skipped_count": 0, "no_meta_count": 0,
                    "api_items": 0, "status": "Pending", "reason": None, "sub_details": {},
                }
                scheduled_ids = []

                async def fake_handle_single_download(item, *a, **kw):
                    scheduled_ids.append(item["id"])

                dl._handle_single_download = fake_handle_single_download

                class FakeClient:
                    is_closed = False

                    async def get(self, url, **kwargs):
                        return FakeJsonResponse({
                            "items": [
                                {"id": 1, "postId": 10, "username": "good_artist", "url": "https://image.civitai.com/1.png", "browsingLevel": 1},
                                {"id": 2, "postId": None, "username": "good_artist", "url": "https://image.civitai.com/2.png", "browsingLevel": 1},
                                {"id": 3, "postId": 999, "username": "good_artist", "url": "https://image.civitai.com/3.png", "browsingLevel": 1},
                                {"id": 4, "postId": 10, "username": "blocked_artist", "url": "https://image.civitai.com/4.png", "browsingLevel": 1},
                                {"id": 5, "postId": 10, "url": "https://image.civitai.com/5.png", "browsingLevel": 1},
                            ],
                            "metadata": {},
                        })

                dl._client = FakeClient()
                staging_dir = os.path.join(tmpdir, ".incoming")
                os.makedirs(staging_dir, exist_ok=True)
                gallery_items = [
                    {"id": 101, "postId": 10},
                    {"id": 102, "postId": 10},
                ]
                mode_info = {"selected_carousel_post_ids": {"10"}}
                extra = await dl._complete_known_gallery_carousels(
                    staging_dir, gallery_items, mode_info, "modelVersion:100"
                )

                # 3 items have exact postId=10 (2, 3 rejected for invalid postId); only item 1 passes author filter
                self.assertEqual(extra, 3)
                self.assertEqual(scheduled_ids, [1])
                self.assertEqual(dl.skipped_reasons_summary.get("Invalid carousel postId"), 2)
                self.assertEqual(dl.skipped_reasons_summary.get("Author blacklist"), 1)
                self.assertEqual(dl.skipped_reasons_summary.get("Missing author"), 1)

                if dl.db_conn:
                    dl.db_conn.close()

        asyncio.run(run())

    def test_write_model_info_txt_creates_readable_file(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            target = Path(tmpdir) / "My Cool Model [991328]"
            dl = engine.CivitaiDownloader.__new__(engine.CivitaiDownloader)
            dl._write_model_info_txt(str(target), model_id="991328", title="Anime Hentai Series Style")
            info_file = target / "model_info.txt"
            self.assertTrue(info_file.is_file())
            content = info_file.read_text(encoding="utf-8")
            self.assertIn("Название: Anime Hentai Series Style", content)
            self.assertIn("Ссылка: https://civitai.com/models/991328", content)
            self.assertIn("Model ID: 991328", content)

    def test_verify_local_gallery_posts_batches_and_preserves_audit_cursor(self):
        async def run():
            with tempfile.TemporaryDirectory() as tmpdir:
                import base64
                png_bytes = base64.b64decode(
                    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII="
                )
                model_dir = Path(tmpdir) / "Model_ID_Search" / "TestModel [123]"
                pg_dir = model_dir / "PG"
                pg_dir.mkdir(parents=True, exist_ok=True)
                # Put 1 frame for each of 3 posts on disk
                for img_id in ("101", "201", "301"):
                    (pg_dir / f"{img_id}.png").write_bytes(png_bytes)

                store = engine.GalleryRecoveryStore(str(model_dir))
                store.remember_images([
                    {"id": 101, "postId": 10, "username": "artist1", "browsingLevel": 1, "url": "https://image.civitai.com/101.png"},
                    {"id": 201, "postId": 20, "username": "artist2", "browsingLevel": 1, "url": "https://image.civitai.com/201.png"},
                    {"id": 301, "postId": 30, "username": "artist3", "browsingLevel": 1, "url": "https://image.civitai.com/301.png"},
                ])
                store.close()

                args = engine.argparse.Namespace(
                    mode=2,
                    model_id="123",
                    output_dir=tmpdir,
                    quality=2,
                    redownload=2,
                    semaphore_limit=5,
                    max_images=0,
                    max_new_images=0,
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
                    verify_existing_posts=True,
                    restart_scan=False,
                    balanced_versions=False,
                    repair_downloads=True,
                )
                dl = engine.CivitaiDownloader(args)
                dl.run_results["model:123"] = {
                    "success_count": 0, "skipped_count": 0, "no_meta_count": 0,
                    "api_items": 0, "status": "Pending", "reason": None, "sub_details": {},
                }
                batch_sizes = []
                orig_complete = dl._complete_known_gallery_carousels

                async def spy_complete(staging_dir, gallery_items, mode_specific_info, context):
                    batch_sizes.append(len(mode_specific_info.get("started_carousel_post_ids", set())))
                    return await orig_complete(staging_dir, gallery_items, mode_specific_info, context)

                dl._complete_known_gallery_carousels = spy_complete

                class FakeStreamResp:
                    def __init__(self, url: str = ""):
                        import hashlib, io
                        from PIL import Image
                        h = hashlib.md5(url.encode("utf-8")).digest()
                        buf = io.BytesIO()
                        Image.new("RGB", (1, 1), (h[0], h[1], h[2])).save(buf, format="PNG")
                        self.payload = buf.getvalue()
                        self.status_code = 200
                        self.reason_phrase = "OK"
                        self.headers = {"Content-Type": "image/png", "content-length": str(len(self.payload))}

                    async def __aenter__(self):
                        return self

                    async def __aexit__(self, *a):
                        return False

                    def raise_for_status(self):
                        return None

                    async def aiter_bytes(self):
                        yield self.payload

                class FakeClient:
                    is_closed = False

                    async def get(self, url, **kwargs):
                        if "postId=10" in url:
                            return FakeJsonResponse({"items": [
                                {"id": 101, "postId": 10, "username": "artist1", "browsingLevel": 1, "url": "https://image.civitai.com/101.png"},
                                {"id": 102, "postId": 10, "username": "artist1", "browsingLevel": 1, "url": "https://image.civitai.com/102.png"},
                            ], "metadata": {}})
                        if "postId=20" in url:
                            return FakeJsonResponse({"items": [
                                {"id": 201, "postId": 20, "username": "artist2", "browsingLevel": 1, "url": "https://image.civitai.com/201.png"},
                                {"id": 202, "postId": 20, "username": "artist2", "browsingLevel": 1, "url": "https://image.civitai.com/202.png"},
                            ], "metadata": {}})
                        if "postId=30" in url:
                            return FakeJsonResponse({"items": [
                                {"id": 301, "postId": 30, "username": "artist3", "browsingLevel": 1, "url": "https://image.civitai.com/301.png"},
                                {"id": 302, "postId": 30, "username": "artist3", "browsingLevel": 1, "url": "https://image.civitai.com/302.png"},
                            ], "metadata": {}})
                        raise AssertionError(f"Unexpected URL: {url}")

                    def stream(self, method, url, **kwargs):
                        return FakeStreamResp(url)

                    async def aclose(self):
                        self.is_closed = True

                dl._client = FakeClient()
                added = await dl._verify_local_gallery_posts(str(model_dir), "model:123")

                # All 3 posts processed together in a single pipelined batch
                self.assertEqual(batch_sizes, [3])
                self.assertEqual(added, 3)

                # Verify mid-batch interruption preserves checkpoint strictly before failing post
                dl._audited_targets = set()
                dl._completed_carousel_posts = set()
                store2 = engine.GalleryRecoveryStore(str(model_dir))
                scope2 = dl._local_audit_scope("model:123")
                store2.save_audit_position(scope2, None)
                with store2.connection:
                    store2.connection.execute("DELETE FROM posts")
                store2.close()

                async def fail_on_post20(url, **kwargs):
                    if "postId=10" in url:
                        return FakeJsonResponse({"items": [
                            {"id": 101, "postId": 10, "username": "artist1", "browsingLevel": 1, "url": "https://image.civitai.com/101.png"},
                        ], "metadata": {}})
                    await asyncio.sleep(0.05)
                    raise engine.ApiRateLimitPaused(10.0)

                dl._client.get = fail_on_post20
                with self.assertRaises(engine.ApiRateLimitPaused):
                    await dl._verify_local_gallery_posts(str(model_dir), "model:123")

                store_check = engine.GalleryRecoveryStore(str(model_dir))
                try:
                    self.assertEqual(store_check.audit_position(scope2), "10")
                finally:
                    store_check.close()

                if dl.db_conn:
                    dl.db_conn.close()

        asyncio.run(run())

    def test_write_model_info_txt_creates_readable_file(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            target = Path(tmpdir) / "My Cool Model [991328]"
            dl = engine.CivitaiDownloader.__new__(engine.CivitaiDownloader)
            dl._write_model_info_txt(str(target), model_id="991328", title="Anime Hentai Series Style")
            info_file = target / "model_info.txt"
            self.assertTrue(info_file.is_file())
            content = info_file.read_text(encoding="utf-8")
            self.assertIn("Название: Anime Hentai Series Style", content)
            self.assertIn("Ссылка: https://civitai.com/models/991328", content)
            self.assertIn("Model ID: 991328", content)


if __name__ == "__main__":
    unittest.main()
