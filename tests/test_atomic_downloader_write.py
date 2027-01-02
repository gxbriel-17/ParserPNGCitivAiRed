from __future__ import annotations

import asyncio
import errno
import logging
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from types import MethodType
from unittest.mock import patch


ENGINE_DIR = Path(__file__).resolve().parents[1] / "CivitAI_Image_grabber_upstream"
sys.path.insert(0, str(ENGINE_DIR))
import civit_image_downloader as engine  # noqa: E402


class _Response:
    status_code = 200
    reason_phrase = "OK"

    def __init__(self, body: bytes, content_type: str):
        self.body = body
        self.headers = {"content-length": str(len(body)), "Content-Type": content_type}

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_):
        return False

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(f"HTTP {self.status_code}")

    async def _chunks(self):
        for offset in range(0, len(self.body), 4):
            yield self.body[offset:offset + 4]

    def aiter_bytes(self):
        return self._chunks()


class _Client:
    def __init__(self, response):
        self.response = response

    def stream(self, *_args, **_kwargs):
        return self.response


class AtomicDownloaderWriteTests(unittest.IsolatedAsyncioTestCase):
    def make_downloader(self, response):
        downloader = engine.CivitaiDownloader.__new__(engine.CivitaiDownloader)
        downloader.quality = "HD"
        downloader.semaphore = asyncio.Semaphore(1)
        downloader.logger = logging.getLogger("atomic-downloader-test")
        downloader.max_path_length = 240
        downloader._clean_path_component = lambda value, max_length=None: str(value)[:max_length] if max_length else str(value)

        async def get_client(_self):
            return _Client(response)

        downloader._get_client = MethodType(get_client, downloader)
        return downloader

    async def test_valid_image_is_promoted_atomically_from_part_file(self):
        from image_fixtures import PNG
        body = PNG
        downloader = self.make_downloader(_Response(body, "image/png"))
        with tempfile.TemporaryDirectory() as tmp:
            success, path, reason = await downloader.download_image({"id": 41, "url": "https://image.civitai.com/test.png", "type": "image"}, tmp)
            self.assertTrue(success, reason)
            saved = Path(path)
            self.assertEqual(saved.read_bytes(), body)
            self.assertFalse(Path(str(saved) + ".part").exists())

    async def test_html_response_is_rejected_without_final_or_partial_file(self):
        body = b"<html>not an image</html>"
        downloader = self.make_downloader(_Response(body, "image/png"))
        with tempfile.TemporaryDirectory() as tmp:
            success, path, reason = await downloader.download_image({"id": 42, "url": "https://image.civitai.com/test.png", "type": "image"}, tmp)
            self.assertFalse(success)
            self.assertIn("recognized image format", reason)
            self.assertIsNone(path)
            self.assertEqual(list(Path(tmp).iterdir()), [])

    async def test_disk_full_preserves_existing_files_and_stops_new_writes(self):
        from image_fixtures import PNG
        downloader = self.make_downloader(_Response(PNG, "image/png"))
        with tempfile.TemporaryDirectory() as tmp:
            old = Path(tmp) / "41.png.part"
            old.write_bytes(b"user file")
            with patch("civit_image_downloader.aiofiles.open", side_effect=OSError(errno.ENOSPC, "full")):
                success, _, reason = await downloader.download_image(
                    {"id": 41, "url": "https://image.civitai.com/test.png"}, tmp)
            self.assertFalse(success)
            self.assertIn("места", reason)
            self.assertEqual(old.read_bytes(), b"user file")
            self.assertEqual(list(Path(tmp).iterdir()), [old])
            success, _, _ = await downloader.download_image(
                {"id": 42, "url": "https://image.civitai.com/test.png"}, tmp)
            self.assertFalse(success)


if __name__ == "__main__":
    unittest.main()
