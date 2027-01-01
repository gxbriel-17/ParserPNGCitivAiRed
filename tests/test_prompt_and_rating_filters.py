from __future__ import annotations

import sys
import unittest
import json
import tempfile
from pathlib import Path
from types import SimpleNamespace


ENGINE_DIR = Path(__file__).resolve().parents[1] / "CivitAI_Image_grabber_upstream"
sys.path.insert(0, str(ENGINE_DIR))
import civit_image_downloader as engine  # noqa: E402


class PromptAndRatingFilterTests(unittest.TestCase):
    def downloader(self, **overrides):
        args = {
            "browsing_levels": None,
            "min_width": 0,
            "min_height": 0,
            "orientation": "any",
            "min_reactions": 0,
            "require_meta": False,
            "include_words": "",
            "exclude_words": "",
            "skip_prompt_blacklist": True,
            "gender_filter": "any",
        }
        args.update(overrides)
        instance = engine.CivitaiDownloader.__new__(engine.CivitaiDownloader)
        instance.args = SimpleNamespace(**args)
        return instance

    def test_blocks_male_futa_and_grotesque_words_at_word_boundaries(self):
        downloader = self.downloader()
        for prompt in (
            "1boy, solo",
            "a futanari girl",
            "scalies, anthro wolf",
            "crotch bulge",
            "muscle inflation",
            "dismemberment",
            "need_buzz",
        ):
            with self.subTest(prompt=prompt):
                self.assertFalse(downloader._item_matches_filters({"meta": {"prompt": prompt}}))

    def test_does_not_match_substrings_or_female_as_male(self):
        downloader = self.downloader()
        for prompt in ("1girl, strapless outfit", "female portrait", "beautiful woman"):
            with self.subTest(prompt=prompt):
                self.assertTrue(downloader._item_matches_filters({"meta": {"prompt": prompt}}))

    def test_male_gaze_idiom_and_negative_prompt_do_not_reject_female_art(self):
        downloader = self.downloader(gender_filter="female_only")
        self.assertTrue(downloader._item_matches_filters({"meta": {"prompt": "1girl, male gaze"}}))
        self.assertTrue(
            downloader._item_matches_filters(
                {"meta": {"prompt": "1girl, smiling\nNegative prompt: male, penis, futa"}}
            )
        )

    def test_empty_prompt_stays_allowed_unless_metadata_is_required(self):
        downloader = self.downloader()
        self.assertTrue(downloader._item_matches_filters({"meta": None}))
        strict = self.downloader(require_meta=True)
        self.assertFalse(strict._item_matches_filters({"meta": None}))

    def test_futanari_positive_nested_and_negative_prompts(self):
        downloader = self.downloader()
        self.assertFalse(downloader._item_matches_filters({"meta": {"prompt": "1girl, Futanari"}}))
        self.assertFalse(downloader._item_matches_filters({"meta": {"meta": {"prompt": "futanari, portrait"}}}))
        self.assertTrue(downloader._item_matches_filters(
            {"meta": {"prompt": "1girl", "negativePrompt": "futanari"}}
        ))

    def test_include_terms_use_whole_words_and_require_all_terms(self):
        downloader = self.downloader(include_words="girl, portrait")
        self.assertTrue(downloader._item_matches_filters({"meta": {"prompt": "1girl, portrait"}}))
        self.assertFalse(downloader._item_matches_filters({"meta": {"prompt": "1girl, portraiture"}}))
        self.assertFalse(downloader._item_matches_filters({"meta": {"prompt": "1girl"}}))

    def test_unknown_rating_fails_closed_when_rating_filter_is_active(self):
        downloader = self.downloader(browsing_levels="1,2")
        self.assertFalse(downloader._item_matches_filters({"meta": {"prompt": "1girl"}}))
        self.assertTrue(
            downloader._item_matches_filters(
                {"browsingLevel": 1, "meta": {"prompt": "1girl"}}
            )
        )
        invalid_policy = self.downloader(browsing_levels="invalid")
        self.assertFalse(invalid_policy._item_matches_filters({"browsingLevel": 1}))

    def test_shared_extension_blacklist_contains_requested_terms(self):
        blacklist_path = ENGINE_DIR / "prompt_blocklist.json"
        terms = set(json.loads(blacklist_path.read_text(encoding="utf-8")))
        self.assertTrue({"bara", "muscular male", "male focus", "1boy", "penis"} <= terms)

    def test_custom_prompt_blacklist_replaces_defaults(self):
        downloader = self.downloader()
        downloader.prompt_blocklist = ("custom tag",)
        self.assertFalse(downloader._item_matches_filters({"meta": {"prompt": "custom_tag"}}))
        self.assertTrue(downloader._item_matches_filters({"meta": {"prompt": "bara"}}))

    def test_strict_category_controls_active_terms(self):
        from core.blocklist import BlocklistConfig, MALE_STRICT_CATEGORY
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)
            config = BlocklistConfig()
            config.add_category("Мужчины").words.append("bara")
            strict = config.add_category(MALE_STRICT_CATEGORY)
            strict.words.append("muscular")
            strict.enabled = False
            config.save(path / "categories.json")
            config.sync_flat_blocklist(path / "flat.json")
            self.assertEqual(json.loads((path / "flat.json").read_text(encoding="utf-8")), ["bara"])
            strict.enabled = True
            config.save(path / "categories.json")
            restored = BlocklistConfig.load(path / "categories.json")
            self.assertEqual(restored.active_words(), ["bara", "muscular"])


if __name__ == "__main__":
    unittest.main()
