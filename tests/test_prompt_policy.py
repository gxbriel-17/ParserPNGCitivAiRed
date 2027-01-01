import asyncio
import json
import logging
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "CivitAI_Image_grabber_upstream"))
from civit_image_downloader import CivitaiDownloader
import civit_image_downloader as engine
from core.blocklist import BlocklistConfig, MALE_STRICT_CATEGORY
from core.prompt_filters import gender_state, matching_term
from core.contracts import FilterPolicy, JobSpec
from core.downloader_args import build_downloader_args


def downloader(**options):
    dl = CivitaiDownloader.__new__(CivitaiDownloader)
    dl.args = SimpleNamespace(**dict(skip_prompt_blacklist=False, gender_filter="any",
                                     strict_gender=False) | options)
    return dl


class PromptPolicyTests(unittest.TestCase):
    def test_matching_and_positive_only(self):
        self.assertEqual(matching_term("Ｔ－ＲＥＸ, blue_hair", ["t rex"]), "t rex")
        self.assertEqual(matching_term("blue_hair", ["blue hair"]), "blue hair")
        self.assertIsNone(matching_term("female woman human", ["male", "man"]))
        dl = downloader(skip_prompt_blacklist=True)
        dl.prompt_categories = [{"name": "animals", "words": ["dinosaur", "dragon", "scalie", "furry"]}]
        for term in ("dinosaur", "dragon", "scalie", "furry"):
            self.assertIn("animals", dl._filter_rejection_reason({"meta": {"prompt": term}}))
        for meta in (None, {"prompt": ""}, {"prompt": "portrait", "negativePrompt": "dragon"},
                     {"prompt": "portrait\nNegative prompt: dragon"}):
            self.assertIsNone(dl._filter_rejection_reason({"meta": meta}))
        dl.args.require_meta = True
        self.assertEqual(dl._filter_rejection_reason({"meta": None}), "Missing metadata")

    def test_gender_modes_are_independent_and_symmetric(self):
        self.assertEqual(gender_state("1girl, male_gaze, negative prompt: 1boy"), "female")
        for mode, good, opposite in (("female_only", "1girl", "1boy"), ("male_only", "1boy", "1girl")):
            dl = downloader(gender_filter=mode)
            for strict in (False, True):
                dl.args.strict_gender = strict
                self.assertIsNone(dl._filter_rejection_reason({"meta": {"prompt": good}}))
                self.assertIn("opposite", dl._filter_rejection_reason({"meta": {"prompt": opposite}}))
                self.assertIn("mixed", dl._filter_rejection_reason({"meta": {"prompt": "1girl, 1boy"}}))
                reason = dl._filter_rejection_reason({"meta": {"prompt": "landscape"}})
                self.assertEqual(reason, "Gender filter · unknown" if strict else None)
            self.assertIn("unknown", dl._filter_rejection_reason({"meta": None}))

    def test_category_migration_and_cli_contract(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "categories.json"
            path.write_text(json.dumps({"categories": [{"name": "Mine", "enabled": True, "words": ["custom_tag"]}]}),
                            encoding="utf-8")
            config = BlocklistConfig.load(path)
            strict = next(c for c in config.categories if c.name == MALE_STRICT_CATEGORY)
            self.assertFalse(strict.enabled)
            strict.enabled = True
            config.save(path)
            restored = BlocklistConfig.load(path)
            active = Path(tmp) / "active.json"
            restored.save_active_categories(active)
            cats = json.loads(active.read_text(encoding="utf-8"))["categories"]
            dl = downloader(skip_prompt_blacklist=True)
            dl.prompt_categories = cats
            self.assertIn(MALE_STRICT_CATEGORY, dl._filter_rejection_reason({"meta": {"prompt": "bara"}}))
            strict.enabled = False
            config.save_active_categories(active)
            dl.prompt_categories = json.loads(active.read_text(encoding="utf-8"))["categories"]
            self.assertIsNone(dl._filter_rejection_reason({"meta": {"prompt": "bara"}}))
            self.assertIn("Mine", dl._filter_rejection_reason({"meta": {"prompt": "custom tag"}}))
        policy = FilterPolicy(gender="female_only", strict_gender=True)
        job = JobSpec(source="civitai", output_dir=".", model_id="123", filter_policy=policy)
        self.assertIn("--strict_gender", build_downloader_args(job, folder_name="test"))

    def test_each_carousel_frame_and_exclusive_decision_statistics(self):
        dl = downloader(skip_prompt_blacklist=True, gender_filter="female_only", strict_gender=True)
        dl.prompt_categories = [{"name": "animals", "words": ["dragon"]}]
        dl.max_new_images = dl.max_images = dl.new_images_downloaded_count = 0
        dl.allow_redownload = 1
        dl.deep_scan = dl.skip_videos = dl.videos_only = False
        dl.max_per_model = 0
        dl.quality = "original"
        dl.scheduled_image_keys = set()
        dl.skipped_reasons_summary = {}
        dl.logger = logging.getLogger("test")
        dl._get_result_entry = lambda *args: None
        scheduled = []
        async def download(item, *args):
            scheduled.append(item["id"])
        dl._handle_single_download = download
        items = [{"id": i, "postId": 7, "meta": {"prompt": prompt}}
                 for i, prompt in enumerate(("1girl", "dragon", "1girl, 1boy", "landscape", ""), 1)]
        asyncio.run(dl._process_api_items(items, ".", {"_carousel_completion": True}))
        self.assertEqual(scheduled, [1])
        self.assertEqual(dl.filter_statistics, {"blacklist": {"animals": 1}, "gender": {"mixed": 1, "unknown": 2},
                                                "unknown": 1, "mixed": 1, "empty": 1, "other": 0})
        dl._record_filter_decision(items[1], "Prompt blacklist · animals · dragon", True)
        self.assertEqual(dl.filter_statistics["blacklist"]["animals"], 1)

    def test_legacy_flat_list_and_engine_cli_round_trip(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            legacy = root / "legacy.json"
            legacy.write_text(json.dumps(["bara", "my custom tag"]), encoding="utf-8")
            config = BlocklistConfig.load(root / "missing.json", legacy)
            self.assertIn("bara", config.active_words())
            self.assertIn("my custom tag", config.active_words())
            active = root / "active.json"
            config.save_active_categories(active)
            argv = ["downloader", "--mode", "2", "--model_id", "123", "--quality", "2",
                    "--redownload", "2", "--semaphore_limit", "1", "--output_dir", tmp,
                    "--no_sort", "--no_videos", "--prompt_blocklist_file", str(active),
                    "--skip_prompt_blacklist", "--gender_filter", "female_only", "--strict_gender"]
            with patch.object(sys, "argv", argv), patch.dict("os.environ", {"CIVITAI_TRACKING_DATABASE": str(root / "db.sqlite3")}):
                dl = CivitaiDownloader(engine.parse_arguments())
                try:
                    self.assertIn("Prompt blacklist", dl._filter_rejection_reason({"meta": {"prompt": "bara"}}))
                    self.assertEqual(dl._filter_rejection_reason({"meta": {"prompt": "landscape"}}),
                                     "Gender filter · unknown")
                    self.assertIsNone(dl._filter_rejection_reason({"meta": {"prompt": "1girl"}}))
                finally:
                    dl.db_conn.close()
