import base64
import json
import tempfile
import unittest
from pathlib import Path

from core.organizer import GroupManifest, ManifestItem, post_group_dir, sanitize_segment
from core.validator import atomic_write_bytes, detect_image_format, validate_image_file, validate_video_file

VALID_1X1_PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII="
)


class TestOrganizerAndValidator(unittest.TestCase):
    def test_detect_image_format(self):
        self.assertEqual(detect_image_format(b"\x89PNG\r\n\x1a\nxxxx"), "png")
        self.assertEqual(detect_image_format(b"\xff\xd8\xff\xe0xxxx"), "jpeg")
        self.assertEqual(detect_image_format(b"RIFF1234WEBP"), "webp")
        self.assertEqual(detect_image_format(b"\x00\x00\x00\x1cftypavif"), "avif")
        self.assertEqual(detect_image_format(b"GIF89a"), "gif")
        self.assertIsNone(detect_image_format(b"<html>error</html>"))

    def test_atomic_write_and_validate(self):
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "img.png"
            digest = atomic_write_bytes(target, VALID_1X1_PNG)
            self.assertEqual(len(digest), 64)
            ok, fmt = validate_image_file(target)
            self.assertTrue(ok)
            self.assertEqual(fmt, "png")

            bad = Path(tmp) / "bad.png"
            bad.write_bytes(b"not an image")
            ok_bad, reason = validate_image_file(bad)
            self.assertFalse(ok_bad)
            self.assertEqual(reason, "invalid_magic_bytes")

    def test_video_container_signature(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "clip.mp4"
            path.write_bytes(b"\x00\x00\x00\x18ftypisom")
            self.assertEqual(validate_video_file(path), (True, "mp4"))

    def test_post_group_dir_and_manifest(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            d1 = post_group_dir(base, "civitai", "12345")
            d2 = post_group_dir(base, "reddit", "12345")
            self.assertNotEqual(d1, d2)
            self.assertEqual(sanitize_segment('bad<>:"/\\|?*name.'), "bad_________name")

            manifest = GroupManifest(source="civitai", post_id="12345")
            manifest.add_item(ManifestItem(index=1, image_id="b", filename="02.png", sha256="222", format="png"))
            manifest.add_item(ManifestItem(index=0, image_id="a", filename="01.png", sha256="111", format="png"))
            mpath = manifest.save(d1)
            data = json.loads(mpath.read_text(encoding="utf-8"))
            self.assertEqual([i["index"] for i in data["items"]], [0, 1])


if __name__ == "__main__":
    unittest.main()
