from image_fixtures import PNG
import asyncio
import email.utils
import os
import sys
import tempfile
import time
import unittest
from urllib.parse import parse_qs, urlparse
from pathlib import Path
from unittest.mock import AsyncMock, patch

PROJECT_ROOT = Path(__file__).resolve().parent.parent
UPSTREAM_DIR = PROJECT_ROOT / "CivitAI_Image_grabber_upstream"
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))
if str(UPSTREAM_DIR) not in sys.path:
    sys.path.insert(0, str(UPSTREAM_DIR))

import civit_image_downloader as engine  # noqa: E402
from core.api_rate_limiter import ApiRateLimiter, ApiRateLimitPaused, response_retry_seconds  # noqa: E402


class FakeResponse:
    def __init__(self, status_code, headers=None, json_data=None, content=b""):
        self.status_code = status_code
        self.headers = headers or {}
        self._json_data = json_data
        self.content = content
        self.reason_phrase = "Too Many Requests" if status_code == 429 else "OK"

    def json(self):
        if self._json_data is None:
            raise ValueError("No JSON body")
        return self._json_data

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(f"HTTP {self.status_code}")


class FakeApiClient:
    def __init__(self, handler):
        self.handler = handler
        self.calls = []
        self.in_flight = 0
        self.max_in_flight = 0

    async def get(self, url, **kwargs):
        self.in_flight += 1
        self.max_in_flight = max(self.max_in_flight, self.in_flight)
        self.calls.append((url, time.monotonic()))
        try:
            await asyncio.sleep(0.01)
            return self.handler(url, len(self.calls))
        finally:
            self.in_flight -= 1


class FakeStreamResponse:
    def __init__(self, data: bytes):
        self.status_code = 200
        self.reason_phrase = "OK"
        self.headers = {"Content-Type": "image/png", "content-length": str(len(data))}
        self._data = data

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc, tb):
        return False

    def raise_for_status(self):
        return None

    async def aiter_bytes(self):
        yield self._data


class FakeDownloadClient:
    def __init__(self, png_bytes: bytes):
        self.png_bytes = png_bytes
        self.in_flight = 0
        self.max_in_flight = 0

    def stream(self, method, url, **kwargs):
        outer = self

        class _Ctx:
            async def __aenter__(self_inner):
                outer.in_flight += 1
                outer.max_in_flight = max(outer.max_in_flight, outer.in_flight)
                await asyncio.sleep(0.05)
                return FakeStreamResponse(outer.png_bytes)

            async def __aexit__(self_inner, exc_type, exc, tb):
                outer.in_flight -= 1
                return False

        return _Ctx()


def make_downloader(output_dir: str, **extra_args) -> engine.CivitaiDownloader:
    defaults = {
        "mode": 4,
        "model_version_id": "100",
        "output_dir": output_dir,
        "quality": 2,
        "redownload": 2,
        "semaphore_limit": 5,
        "max_images": 0,
        "max_new_images": 0,
        "no_videos": True,
        "videos_only": False,
        "max_path": 240,
        "no_sort": True,
        "no_meta_files": True,
        "retries": 1,
        "timeout": 10,
        "debug": False,
        "gallery_sort": "Most Reactions",
        "gallery_period": "AllTime",
        "gallery_nsfw": "Account",
        "gallery_base_models": None,
        "gallery_tag_ids": None,
        "gallery_username": None,
        "browsing_levels": None,
        "min_width": 0,
        "min_height": 0,
        "orientation": "any",
        "min_reactions": 0,
        "require_meta": False,
        "include_words": None,
        "exclude_words": None,
        "skip_prompt_blacklist": False,
        "gender_filter": "any",
        "folder_name": None,
        "filter_tags": None,
        "disable_prompt_check": "n",
        "username": None,
        "model_id": None,
        "tags": None,
        "max_per_model": None,
        "deep_scan": False,
        "gui_progress": False,
    }
    defaults.update(extra_args)
    args = engine.argparse.Namespace(**defaults)
    with patch.object(engine, "DATABASE_FILENAME", os.path.join(output_dir, "test-tracking.sqlite")):
        return engine.CivitaiDownloader(args)


class BalancedVersionIntegrationTests(unittest.TestCase):
    def test_complete_existing_only_never_starts_primary_scan(self):
        async def run(directory):
            dl = make_downloader(directory, mode=2, model_id="99", complete_existing_only=True)
            dl._verify_local_gallery_posts = AsyncMock(return_value=3)
            dl._run_balanced_model_download = AsyncMock()
            dl._run_model_version_gallery_download = AsyncMock()
            try:
                self.assertEqual(await dl._run_model_id_download("99", directory, "model:99"), 3)
                dl._run_balanced_model_download.assert_not_awaited()
                dl._run_model_version_gallery_download.assert_not_awaited()
            finally:
                dl.db_conn.close()
                dl.db_conn = None
        with tempfile.TemporaryDirectory() as directory:
            asyncio.run(run(directory))

    def test_separate_carousel_quota_counts_only_primary_downloads(self):
        async def run(directory):
            dl = make_downloader(directory, mode=2, separate_carousel_quota=True)
            dl._get_result_entry = lambda *args: None
            dl._item_matches_filters = lambda item: True
            dl.download_image = AsyncMock(return_value=(True, str(Path(directory) / "1.png"), None))
            dl.mark_image_as_downloaded = AsyncMock()
            dl._update_disk_image_indexes = lambda *args: None
            try:
                await dl._handle_single_download({"id": 1}, directory)
                await dl._handle_single_download({"id": 2}, directory, carousel_extra=True)
                await dl._handle_single_download({"id": 3}, directory, carousel_extra=True)
                self.assertEqual(dl.new_images_downloaded_count, 3)
                self.assertEqual(dl._quota_count(), 1)
            finally:
                dl.db_conn.close()
        with tempfile.TemporaryDirectory() as directory:
            asyncio.run(run(directory))

    def test_legacy_index_stops_after_dry_pages_and_remembers_unmatched(self):
        async def run(directory):
            from core.gallery_recovery import GalleryRecoveryStore
            target = Path(directory) / "A [11]"
            target.mkdir()
            (target / "1001.png").write_bytes(b"image")
            dl = make_downloader(directory, mode=2, verify_existing_posts=True)
            dl._fetch_api_page = AsyncMock(return_value={"items": [], "metadata": {}})
            counter = iter(range(1000))
            dl._next_gallery_page = lambda *args: f"https://civitai.com/api/v1/images?cursor={next(counter)}"
            try:
                self.assertTrue(await dl._index_legacy_repair_folder(str(target), {"modelId": "11"}))
                self.assertEqual(dl._fetch_api_page.await_count, 50)
                store = GalleryRecoveryStore(str(target))
                try:
                    self.assertIn('1001', store.state('legacy_unmatched_ids'))
                    self.assertIsNone(store.image('1001'))
                finally:
                    store.close()
                self.assertTrue(await dl._index_legacy_repair_folder(str(target), {"modelId": "11"}))
                self.assertEqual(dl._fetch_api_page.await_count, 50)
            finally:
                dl.db_conn.close()
        with tempfile.TemporaryDirectory() as directory:
            asyncio.run(run(directory))

    def test_legacy_repair_reuses_other_folder_metadata(self):
        async def run(directory):
            from core.gallery_recovery import GalleryRecoveryStore
            first, second = Path(directory) / "first", Path(directory) / "second"
            first.mkdir(); second.mkdir()
            (first / "1001.png").write_bytes(b"image")
            (second / "1001.png").write_bytes(b"image")
            store = GalleryRecoveryStore(str(first))
            store.remember_images([{"id": 1001, "postId": 77, "username": "artist"}])
            store.close()
            dl = make_downloader(directory, mode=2, verify_existing_posts=True)
            dl._fetch_api_page = AsyncMock()
            try:
                dl._repair_shared_metadata = dl._shared_repair_metadata([str(first), str(second)])
                self.assertTrue(await dl._index_legacy_repair_folder(str(second), {"modelId": "22"}))
                dl._fetch_api_page.assert_not_awaited()
                store = GalleryRecoveryStore(str(second))
                try:
                    self.assertEqual(store.image("1001")["postId"], 77)
                finally:
                    store.close()
            finally:
                dl.db_conn.close()
        with tempfile.TemporaryDirectory() as directory:
            asyncio.run(run(directory))

    def test_legacy_repair_indexes_only_existing_image_ids(self):
        async def run(directory):
            from core.gallery_recovery import GalleryRecoveryStore
            target = Path(directory) / "A [11]"
            target.mkdir()
            (target / "1001.png").write_bytes(b"image")
            (target / "1000.png").write_bytes(b"image")
            existing = GalleryRecoveryStore(str(target))
            existing.remember_images([{"id": 1000, "postId": 76}])
            existing.close()
            dl = make_downloader(directory, mode=2, verify_existing_posts=True)
            dl._fetch_api_page = AsyncMock(return_value={"items": [
                {"id": 1001, "postId": 77, "username": "artist"},
                {"id": 1002, "postId": 77, "username": "artist"}], "metadata": {}})
            try:
                self.assertTrue(await dl._index_legacy_repair_folder(str(target), {"modelId": "11"}))
                store = GalleryRecoveryStore(str(target))
                try:
                    self.assertIsNotNone(store.image("1001"))
                    self.assertIsNotNone(store.image("1000"))
                    self.assertIsNone(store.image("1002"))
                    self.assertIsNone(store.state("legacy_index_pending"))
                finally:
                    store.close()
            finally:
                dl.db_conn.close()
        with tempfile.TemporaryDirectory() as directory:
            asyncio.run(run(directory))

    def test_repair_downloads_only_visits_indexed_folders(self):
        async def run(directory):
            root = Path(directory) / "downloads"
            for folder in (root / "Model_ID_Search" / "A [11]", root / "Model_ID_Search" / "B [22]"):
                folder.mkdir(parents=True)
                (folder / ".gallery-recovery.sqlite3").touch()
            (root / "unindexed").mkdir()
            dl = make_downloader(directory, mode=2, verify_existing_posts=True)
            dl.output_dir = str(root)
            dl._verify_local_gallery_posts = AsyncMock(return_value=0)
            dl._run_model_id_download = AsyncMock()
            self.assertTrue(await dl.repair_downloads())
            self.assertEqual(dl._verify_local_gallery_posts.await_count, 2)
            dl._run_model_id_download.assert_not_awaited()
            self.assertEqual([call.args[1] for call in dl._verify_local_gallery_posts.await_args_list],
                             ["model:11", "model:22"])
        with tempfile.TemporaryDirectory() as directory:
            asyncio.run(run(directory))

    def test_local_audit_resumes_after_limit(self):
        async def run(directory):
            from core.gallery_recovery import GalleryRecoveryStore
            target = Path(directory) / "gallery"
            (target / "PG").mkdir(parents=True)
            dl = make_downloader(directory, mode=2, model_id="99", max_new_images=1,
                                 verify_existing_posts=True)
            dl.api_limiter = ApiRateLimiter(interval=0)
            dl.run_results["model:99"] = {"success_count": 0, "skipped_count": 0,
                "no_meta_count": 0, "api_items": 0, "status": "Pending", "reason": None, "sub_details": {}}
            store = GalleryRecoveryStore(str(target))
            store.remember_images([{"id": i, "postId": p, "username": "artist", "browsingLevel": 1}
                                   for i, p in [(1001, 77), (2001, 88)]])
            store.close()
            for i in (1001, 2001):
                path = target / "PG" / f"{i}.png"
                path.write_bytes(PNG)
                await dl.mark_image_as_downloaded(str(i), str(path), dl.quality, context="model:99")
            calls = []
            def handler(url, _):
                pid = int(parse_qs(urlparse(url).query)["postId"][0])
                calls.append(pid)
                base = 1000 if pid == 77 else 2000
                return FakeResponse(200, json_data={"items": [
                    {"id": base + n, "postId": pid, "username": "artist", "browsingLevel": 1,
                     "url": f"https://image.civitai.com/{base+n}.png"} for n in (1, 2)], "metadata": {}})
            api = FakeApiClient(handler)
            downloads = FakeDownloadClient(PNG)
            class HybridClient:
                is_closed = False
                async def get(self, url, **kwargs):
                    return await api.get(url, **kwargs)
                def stream(self, method, url, **kwargs):
                    return downloads.stream(method, url, **kwargs)
            dl._client = HybridClient()
            try:
                self.assertEqual(await dl._verify_local_gallery_posts(str(target), "model:99"), 1)
                dl._audited_targets.clear()
                dl.new_images_downloaded_count = 0
                self.assertEqual(await dl._verify_local_gallery_posts(str(target), "model:99"), 1)
                self.assertEqual(calls, [77, 88])
                self.assertEqual(len(list((target / "Карусель").rglob("*.png"))), 4)
            finally:
                dl.db_conn.close()
        with tempfile.TemporaryDirectory() as directory:
            asyncio.run(run(directory))

    def test_local_audit_finds_old_post_outside_current_gallery(self):
        async def run(directory):
            from core.gallery_recovery import GalleryRecoveryStore
            dl = make_downloader(directory, mode=2, model_id="99", max_new_images=1,
                                 verify_existing_posts=True, restart_scan=True)
            dl.api_limiter = ApiRateLimiter(interval=0)
            dl.run_results["model:99"] = {
                "success_count": 0, "skipped_count": 0, "no_meta_count": 0,
                "api_items": 0, "status": "Pending", "reason": None, "sub_details": {},
            }
            target = Path(directory) / "gallery"
            (target / "PG").mkdir(parents=True)
            original = target / "PG" / "1001.png"
            original.write_bytes(PNG)
            store = GalleryRecoveryStore(str(target))
            store.remember_images([{"id": 1001, "postId": 77, "username": "artist", "browsingLevel": 1}])
            store.close()
            await dl.mark_image_as_downloaded("1001", str(original), dl.quality, context="model:99")
            calls = []
            def handler(url, _):
                self.assertEqual(parse_qs(urlparse(url).query)["postId"], ["77"])
                calls.append(url)
                return FakeResponse(200, json_data={"items": [
                    {"id": n, "postId": 77, "username": "artist", "browsingLevel": 1,
                     "url": f"https://image.civitai.com/{n}.png"} for n in (1001, 1002)
                ], "metadata": {}})
            api = FakeApiClient(handler)
            downloads = FakeDownloadClient(PNG)
            class HybridClient:
                is_closed = False
                async def get(self, url, **kwargs):
                    return await api.get(url, **kwargs)
                def stream(self, method, url, **kwargs):
                    return downloads.stream(method, url, **kwargs)
            dl._client = HybridClient()
            try:
                self.assertEqual(await dl._verify_local_gallery_posts(str(target), "model:99"), 1)
                self.assertFalse(original.exists())
                self.assertEqual(len(list((target / "Карусель").rglob("*.png"))), 2)
                dl._audited_targets.clear()
                dl.max_new_images = None
                self.assertEqual(await dl._verify_local_gallery_posts(str(target), "model:99"), 0)
                self.assertEqual(len(calls), 1)
            finally:
                dl.db_conn.close()
        with tempfile.TemporaryDirectory() as directory:
            asyncio.run(run(directory))

    def test_existing_single_frame_is_opted_in_for_post_verification(self):
        async def run(directory):
            dl = make_downloader(directory, verify_existing_posts=True)
            dl.run_results["model:99"] = {
                "success_count": 0, "skipped_count": 0, "no_meta_count": 0,
                "api_items": 0, "status": "Pending", "reason": None, "sub_details": {},
            }
            path = Path(directory) / "1.png"
            path.write_bytes(b"image")
            try:
                await dl.mark_image_as_downloaded("1", str(path), dl.quality, context="model:99")
                info = {"gallery_items": [], "disk_scan_root": directory}
                await dl._process_api_items([{"id": 1, "postId": 7}], directory, info, "model:99")
                self.assertEqual(info["started_carousel_post_ids"], {"7"})
            finally:
                dl.db_conn.close()
        with tempfile.TemporaryDirectory() as directory:
            asyncio.run(run(directory))

    def test_balanced_turns_redistribute_and_resume_without_duplicates(self):
        async def run(directory):
            dl = make_downloader(directory, mode=2, model_id="99", max_new_images=8, balanced_versions=True)
            dl.api_limiter = ApiRateLimiter(interval=0)
            dl.run_results["model:99"] = {
                "success_count": 0, "skipped_count": 0, "no_meta_count": 0,
                "api_items": 0, "status": "Pending", "reason": None, "sub_details": {},
            }
            dl._get_model_versions = AsyncMock(return_value=[(1, "A"), (2, "B"), (3, "C")])
            counts = {1: 4, 2: 1, 3: 8}
            requests = []
            def handler(url, _):
                query = parse_qs(urlparse(url).query)
                version = int(query["modelVersionId"][0])
                requests.append(version)
                items = [{"id": version * 100 + n, "type": "image", "browsingLevel": 1, "modelVersionIds": [version],
                          "url": f"https://image.civitai.com/{version * 100 + n}.png"}
                         for n in range(1, counts[version] + 1)]
                return FakeResponse(200, json_data={"items": items, "metadata": {}})
            api = FakeApiClient(handler)
            downloads = FakeDownloadClient(PNG)
            class HybridClient:
                is_closed = False
                async def get(self, url, **kwargs):
                    return await api.get(url, **kwargs)
                def stream(self, method, url, **kwargs):
                    return downloads.stream(method, url, **kwargs)
            dl._client = HybridClient()
            target = os.path.join(directory, "gallery")
            try:
                await dl._run_model_id_download("99", target, "model:99")
                files = [p for p in Path(target).rglob("*.png")]
                by_version = {version: sum(int(p.stem) // 100 == version for p in files) for version in counts}
                self.assertEqual(by_version, {1: 4, 2: 1, 3: 3})
                self.assertEqual(dl.new_images_downloaded_count, 8)
                self.assertGreater(requests.count(3), 1)
                dl.db_conn.close()
                resumed = make_downloader(directory, mode=2, model_id="99", max_new_images=4, balanced_versions=True)
                resumed.api_limiter = ApiRateLimiter(interval=0)
                resumed._get_model_versions = dl._get_model_versions
                resumed._client = HybridClient()
                resumed.run_results["model:99"] = {
                    "success_count": 0, "skipped_count": 0, "no_meta_count": 0,
                    "api_items": 0, "status": "Pending", "reason": None, "sub_details": {},
                }
                try:
                    await resumed._run_model_id_download("99", target, "model:99")
                    self.assertEqual(resumed.new_images_downloaded_count, 4)
                    self.assertEqual(len(list(Path(target).rglob("*.png"))), 12)
                finally:
                    resumed.db_conn.close()
            finally:
                dl.db_conn.close()
        with tempfile.TemporaryDirectory() as directory:
            asyncio.run(run(directory))


class TestApiRateLimiter(unittest.TestCase):
    def test_parse_retry_after_priority_and_formats(self):
        # Retry-After numeric takes priority over X-Retry-After and JSON
        resp = FakeResponse(
            429,
            headers={"Retry-After": "12", "X-Retry-After": "30"},
            json_data={"retry_after": 45},
        )
        self.assertEqual(response_retry_seconds(resp), 12.0)

        # X-Retry-After fallback
        resp_x = FakeResponse(429, headers={"X-Retry-After": "7.5"}, json_data={"retry_after": 45})
        self.assertEqual(response_retry_seconds(resp_x), 7.5)

        # JSON retry_after fallback
        resp_json = FakeResponse(429, headers={}, json_data={"retry_after": 9})
        self.assertEqual(response_retry_seconds(resp_json), 9.0)

        # HTTP-date Retry-After
        future_ts = time.time() + 15.0
        http_date = email.utils.formatdate(future_ts, usegmt=True)
        resp_date = FakeResponse(429, headers={"Retry-After": http_date})
        parsed = response_retry_seconds(resp_date)
        self.assertIsNotNone(parsed)
        self.assertAlmostEqual(parsed, 15.0, delta=2.0)

    def test_429_with_retry_after_retries_exact_url_and_recovers(self):
        async def run():
            limiter = ApiRateLimiter(interval=0.02, max_wait=5.0)
            attempts = {"n": 0}

            def handler(url, call_idx):
                attempts["n"] += 1
                if attempts["n"] == 1:
                    return FakeResponse(429, headers={"Retry-After": "0.08"})
                return FakeResponse(200, json_data={"items": [{"id": 1}]})

            client = FakeApiClient(handler)
            t0 = time.monotonic()
            resp = await limiter.get(client, "https://civitai.com/api/v1/images?cursor=abc")
            elapsed = time.monotonic() - t0

            self.assertEqual(resp.status_code, 200)
            self.assertGreaterEqual(elapsed, 0.07)
            self.assertEqual(
                [u for u, _ in client.calls],
                [
                    "https://civitai.com/api/v1/images?cursor=abc",
                    "https://civitai.com/api/v1/images?cursor=abc",
                ],
            )
            self.assertEqual(limiter.rate_hits, 0)

        asyncio.run(run())

    def test_429_without_header_uses_exponential_backoff_and_increases_interval(self):
        async def run():
            limiter = ApiRateLimiter(interval=0.05, max_wait=5.0, max_interval=1.0)
            attempts = {"n": 0}

            def handler(url, call_idx):
                attempts["n"] += 1
                if attempts["n"] <= 2:
                    return FakeResponse(429)
                return FakeResponse(200, json_data={"ok": True})

            client = FakeApiClient(handler)
            paused_delays = []
            orig_sleep = asyncio.sleep

            async def fake_sleep(seconds):
                paused_delays.append(seconds)
                await orig_sleep(0)

            with patch("core.api_rate_limiter.random.uniform", return_value=1.0), \
                 patch("core.api_rate_limiter.asyncio.sleep", side_effect=fake_sleep):
                resp = await limiter.get(client, "https://civitai.com/api/v1/images?cursor=xyz")

            self.assertEqual(resp.status_code, 200)
            # Interval increased twice: 0.05 -> 0.075 -> 0.1125
            self.assertAlmostEqual(limiter.interval, 0.05 * 1.5 * 1.5, places=4)
            # Backoff delays: 2^0=1.0s, 2^1=2.0s (with uniform=1.0)
            self.assertTrue(any(0.9 <= s <= 1.1 for s in paused_delays))
            self.assertTrue(any(1.9 <= s <= 2.1 for s in paused_delays))

        asyncio.run(run())

    def test_parallel_tasks_serialize_api_and_respect_global_pause(self):
        async def run():
            limiter = ApiRateLimiter(interval=0.05, max_wait=5.0)
            hit_429 = {"done": False}

            def handler(url, call_idx):
                if not hit_429["done"] and call_idx == 1:
                    hit_429["done"] = True
                    return FakeResponse(429, headers={"Retry-After": "0.15"})
                return FakeResponse(200, json_data={"url": url})

            client = FakeApiClient(handler)
            t0 = time.monotonic()
            results = await asyncio.gather(
                limiter.get(client, "https://civitai.com/api/v1/images?page=1"),
                limiter.get(client, "https://civitai.com/api/v1/images?page=2"),
                limiter.get(client, "https://civitai.com/api/v1/images?page=3"),
            )
            elapsed = time.monotonic() - t0

            self.assertTrue(all(r.status_code == 200 for r in results))
            self.assertEqual(client.max_in_flight, 1)
            self.assertGreaterEqual(elapsed, 0.14)
            # Verify no request was sent during the 0.15s pause after the first 429
            first_ts = client.calls[0][1]
            second_ts = client.calls[1][1]
            self.assertGreaterEqual(second_ts - first_ts, 0.14)

        asyncio.run(run())

    def test_pause_saves_cursor_and_resumes_carousel_without_duplicate_posts(self):
        async def run():
            with tempfile.TemporaryDirectory() as tmpdir:
                png_bytes = PNG
                dl = make_downloader(tmpdir, max_new_images=2)
                dl.api_limiter = ApiRateLimiter(interval=0.01, max_wait=0.05, max_attempts=2)

                page1_url = dl._image_api_url(
                    modelVersionId="100", sort="Most Reactions", period="AllTime", type="image"
                )
                page2_url = "https://civitai.com/api/v1/images?modelVersionId=100&cursor=page2"
                post10_page1 = dl._image_api_url(postId="10", withMeta=True)
                post10_page2 = "https://civitai.com/api/v1/images?postId=10&cursor=c2"

                requested_urls = []
                mode_state = {"fail_carousel_p2": True}

                def handler(url, call_idx):
                    requested_urls.append(url)
                    if url == page1_url:
                        return FakeResponse(200, json_data={
                            "items": [
                                {"id": 1001, "modelVersionIds": [100], "postId": 10, "url": "https://image.civitai.com/1001.png", "nsfwLevel": 1},
                                {"id": 1002, "modelVersionIds": [100], "postId": 10, "url": "https://image.civitai.com/1002.png", "nsfwLevel": 1},
                                {"id": 1003, "modelVersionIds": [100], "postId": 20, "url": "https://image.civitai.com/1003.png", "nsfwLevel": 1},
                            ],
                            "metadata": {"nextPage": page2_url},
                        })
                    if url == page2_url:
                        return FakeResponse(200, json_data={"items": [], "metadata": {}})
                    if url == post10_page1:
                        return FakeResponse(200, json_data={
                            "items": [
                                {"id": 1001, "modelVersionIds": [100], "postId": 10, "url": "https://image.civitai.com/1001.png", "nsfwLevel": 1},
                                {"id": 1002, "modelVersionIds": [100], "postId": 10, "url": "https://image.civitai.com/1002.png", "nsfwLevel": 1},
                            ],
                            "metadata": {"nextPage": post10_page2},
                        })
                    if url == post10_page2:
                        if mode_state["fail_carousel_p2"]:
                            return FakeResponse(429, headers={"Retry-After": "10"})
                        return FakeResponse(200, json_data={
                            "items": [
                                {"id": 1004, "modelVersionIds": [100], "postId": 10, "url": "https://image.civitai.com/1004.png", "nsfwLevel": 1},
                            ],
                            "metadata": {},
                        })
                    raise AssertionError(f"Unexpected URL: {url}")

                api_client = FakeApiClient(handler)
                dl_client = FakeDownloadClient(png_bytes)

                class HybridClient:
                    is_closed = False

                    async def get(self, url, **kwargs):
                        return await api_client.get(url, **kwargs)

                    def stream(self, method, url, **kwargs):
                        return dl_client.stream(method, url, **kwargs)

                    async def aclose(self):
                        self.is_closed = True

                dl._client = HybridClient()
                target_dir = os.path.join(tmpdir, "Model_Version_ID_Search", "modelVersion_100")
                os.makedirs(target_dir, exist_ok=True)
                dl.run_results["modelVersion:100"] = {
                    "success_count": 0, "skipped_count": 0, "no_meta_count": 0,
                    "api_items": 0, "status": "Pending", "reason": None, "sub_details": {},
                }

                # First run hits 429 on carousel page 2 -> raises ApiRateLimitPaused, preserves 1001 & 1002
                with self.assertRaises(ApiRateLimitPaused):
                    await dl._run_model_version_gallery_download(
                        page1_url, target_dir, None, "modelVersion:100", 100
                    )

                self.assertNotIn(post10_page2, dl.visited_api_urls)
                self.assertNotIn("10", dl._completed_carousel_posts)
                self.assertTrue(await dl.check_if_image_downloaded("1001", dl.quality, context="modelVersion:100"))
                self.assertTrue(await dl.check_if_image_downloaded("1002", dl.quality, context="modelVersion:100"))

                # Resume run: recovers from saved cursor, completes carousel post 10 (downloads 1004)
                mode_state["fail_carousel_p2"] = False
                dl.api_limiter.paused_until = 0.0
                with patch("civit_image_downloader.time.time", return_value=time.time() + 11):
                    await dl._run_model_version_gallery_download(
                        page1_url, target_dir, None, "modelVersion:100", 100
                    )

                self.assertIn("10", dl._completed_carousel_posts)
                self.assertTrue(await dl.check_if_image_downloaded("1004", dl.quality, context="modelVersion:100"))

                # Calling carousel completion again must NOT re-request already processed post 10
                calls_before = len(requested_urls)
                extra = await dl._complete_known_gallery_carousels(
                    target_dir,
                    [
                        {"id": 1001, "modelVersionIds": [100], "postId": 10},
                        {"id": 1002, "modelVersionIds": [100], "postId": 10},
                    ],
                    {"selected_carousel_post_ids": {"10"}},
                    "modelVersion:100",
                )
                self.assertEqual(extra, 0)
                self.assertEqual(len(requested_urls), calls_before)

                if dl.db_conn:
                    dl.db_conn.close()

        asyncio.run(run())

    def test_image_download_concurrency_stays_at_5_independent_of_api_limiter(self):
        async def run():
            with tempfile.TemporaryDirectory() as tmpdir:
                png_bytes = PNG
                dl = make_downloader(tmpdir, semaphore_limit=5)
                # Even if API limiter has a huge interval, CDN image downloads must run 5 in parallel
                dl.api_limiter = ApiRateLimiter(interval=5.0)
                dl_client = FakeDownloadClient(png_bytes)

                class StreamOnlyClient:
                    is_closed = False

                    def stream(self, method, url, **kwargs):
                        return dl_client.stream(method, url, **kwargs)

                    async def aclose(self):
                        self.is_closed = True

                dl._client = StreamOnlyClient()
                items = [{"id": str(2000 + i), "url": f"https://image.civitai.com/{i}.png"} for i in range(5)]

                t0 = time.monotonic()
                results = await asyncio.gather(*(dl.download_image(item, tmpdir) for item in items))
                elapsed = time.monotonic() - t0

                self.assertTrue(all(ok for ok, _, _ in results))
                self.assertEqual(dl_client.max_in_flight, 5)
                self.assertLess(elapsed, 0.5)

                if dl.db_conn:
                    dl.db_conn.close()

        asyncio.run(run())


class GalleryCheckpointTests(unittest.IsolatedAsyncioTestCase):
    async def test_resume_replays_only_interrupted_page(self):
        with tempfile.TemporaryDirectory() as directory:
            dl = make_downloader(directory)
            dl.run_results["model:1"] = {
                "success_count": 0, "skipped_count": 0, "no_meta_count": 0,
                "api_items": 0, "status": "Pending", "reason": None, "sub_details": {},
            }
            first = "https://civitai.com/api/v1/images?modelId=1"
            second = first + "&cursor=abc"
            info = {"gallery_items": [], "selected_carousel_post_ids": set()}

            async def process(items, _target, mode_specific_info, *_args):
                mode_specific_info["gallery_items"].extend(items)

            dl._process_api_items = process
            dl._fetch_api_page = AsyncMock(side_effect=[
                {"items": [{"id": 1}], "metadata": {"nextPage": second}},
                ApiRateLimitPaused(0),
            ])
            try:
                with patch("civit_image_downloader.asyncio.sleep", new_callable=AsyncMock):
                    with self.assertRaises(ApiRateLimitPaused):
                        await dl._run_paginated_download(first, directory, info, "model:1")
                resumed = {"gallery_items": [], "selected_carousel_post_ids": set()}
                dl._fetch_api_page = AsyncMock(return_value={"items": [], "metadata": {}})
                await dl._run_paginated_download(first, directory, resumed, "model:1")
                dl._fetch_api_page.assert_awaited_once_with(second)
                self.assertEqual(resumed["gallery_items"], [{"id": 1}])
            finally:
                dl.db_conn.close()


if __name__ == "__main__":
    unittest.main()

class NewestVersionIntegrationTests(unittest.TestCase):
    def test_publication_order_and_global_unique_quota(self):
        async def run(directory):
            dl = make_downloader(directory, mode=2, model_id="99", max_new_images=3,
                                 newest_versions=True, separate_carousel_quota=True)
            dl.api_limiter = ApiRateLimiter(interval=0)
            dl.run_results["model:99"] = {
                "success_count": 0, "skipped_count": 0, "no_meta_count": 0,
                "api_items": 0, "status": "Pending", "reason": None, "sub_details": {},
            }
            dl._source_model_details = AsyncMock(return_value={"modelVersions": [
                {"id": 1, "publishedAt": "2022-01-01", "updatedAt": "2026-01-01"},
                {"id": 2, "publishedAt": "2024-01-01"},
                {"id": 3, "publishedAt": "2023-01-01"},
            ]})
            requests = []
            def handler(url, _):
                query = parse_qs(urlparse(url).query)
                version = int(query["modelVersionId"][0])
                requests.append(version)
                self.assertEqual(query["sort"], [dl.args.gallery_sort])
                counts = {2: 2, 3: 2, 1: 2}
                items = [{"id": version * 100 + n, "type": "image", "browsingLevel": 1,
                          "modelVersionIds": [version],
                          "url": f"https://image.civitai.com/{version * 100 + n}.png"}
                         for n in range(1, counts[version] + 1)]
                return FakeResponse(200, json_data={"items": items, "metadata": {}})
            api = FakeApiClient(handler)
            downloads = FakeDownloadClient(PNG)
            class HybridClient:
                is_closed = False
                async def get(self, url, **kwargs):
                    return await api.get(url, **kwargs)
                def stream(self, method, url, **kwargs):
                    return downloads.stream(method, url, **kwargs)
            dl._client = HybridClient()
            try:
                target = os.path.join(directory, "gallery")
                await dl._run_model_id_download("99", target, "model:99")
                self.assertEqual(requests[:2], [2, 3])
                self.assertNotIn(1, requests)
                self.assertEqual(dl._quota_count(), 3)
                self.assertEqual(len(list(Path(target).rglob("*.png"))), 3)
            finally:
                dl.db_conn.close()
        with tempfile.TemporaryDirectory() as directory:
            asyncio.run(run(directory))

class GlobalTagIntegrationTests(unittest.TestCase):
    def test_or_queries_share_quota_and_deduplicate(self):
        async def run(directory):
            dl = make_downloader(directory, mode=5, global_tag_ids="2,3", global_tag_mode="or",
                                 max_new_images=3, separate_carousel_quota=True)
            dl.api_limiter = ApiRateLimiter(interval=0)
            dl.run_results["global:test"] = {
                "success_count": 0, "skipped_count": 0, "no_meta_count": 0,
                "api_items": 0, "status": "Pending", "reason": None, "sub_details": {},
            }
            seen = []
            def handler(url, _):
                tag = parse_qs(urlparse(url).query)["tags"][0]
                seen.append(tag)
                ids = [101, 102] if tag == "2" else [102, 103, 104]
                return FakeResponse(200, json_data={"items": [
                    {"id": i, "type": "image", "browsingLevel": 1,
                     "url": f"https://image.civitai.com/{i}.png"} for i in ids
                ], "metadata": {}})
            api = FakeApiClient(handler)
            downloads = FakeDownloadClient(PNG)
            class HybridClient:
                is_closed = False
                async def get(self, url, **kwargs):
                    return await api.get(url, **kwargs)
                def stream(self, method, url, **kwargs):
                    return downloads.stream(method, url, **kwargs)
            dl._client = HybridClient()
            try:
                target = os.path.join(directory, "tags")
                await dl._run_global_tag_download(target, "global:test")
                self.assertEqual(seen, ["2", "3"])
                self.assertEqual(dl._quota_count(), 3)
                self.assertEqual(len(list(Path(target).rglob("*.png"))), 3)
            finally:
                dl.db_conn.close()
        with tempfile.TemporaryDirectory() as directory:
            asyncio.run(run(directory))

class FilterPreviewTests(unittest.TestCase):
    def test_preview_uses_real_filter_without_downloads(self):
        async def run(directory):
            dl = make_downloader(directory, mode=2, gender_filter="female_only", strict_gender=True)
            dl.run_results["model:99"] = {"status": "Pending"}
            dl._fetch_api_page = AsyncMock(return_value={"items": [
                {"id": 1, "meta": {"prompt": "1girl"}, "browsingLevel": 1},
                {"id": 2, "meta": {"prompt": "1boy"}, "browsingLevel": 1},
                {"id": 3, "meta": {}, "browsingLevel": 1},
            ], "metadata": {}})
            try:
                with patch.object(engine, "_emit_gui_event") as emit:
                    dl.args.gui_progress = True
                    await dl._preview_gallery_filters(dl._image_api_url(modelId=99), "model:99")
                    event = emit.call_args.kwargs
                    self.assertEqual(event["passed"], 1)
                    self.assertEqual(event["unknown"], 1)
                    self.assertEqual(event["rejected"]["Gender prompt filter"], 2)
                self.assertEqual(dl.new_images_downloaded_count, 0)
            finally:
                dl.db_conn.close()
        with tempfile.TemporaryDirectory() as directory:
            asyncio.run(run(directory))
