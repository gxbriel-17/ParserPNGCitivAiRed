from __future__ import annotations

import unittest
from io import BytesIO
from urllib.error import HTTPError
from urllib.request import Request

from core.civitai_url import parse_civitai_model_url
from core.contracts import FilterPolicy, JobSpec
from core.downloader_args import build_downloader_args
from core.http_security import CivitaiApiRedirectHandler


class CivitaiUrlTests(unittest.TestCase):
    def test_accepts_exact_https_hosts_and_removes_tracking_data(self) -> None:
        parsed = parse_civitai_model_url(
            "https://www.civitai.red/models/123/example?modelVersionId=456&utm_source=test#top"
        )
        self.assertEqual(
            parsed,
            ("123", "456", "https://www.civitai.red/models/123/example?modelVersionId=456"),
        )

    def test_accepts_base_model_url(self) -> None:
        self.assertEqual(
            parse_civitai_model_url("https://civitai.com/models/123"),
            ("123", None, "https://civitai.com/models/123"),
        )

    def test_rejects_non_https_and_suffix_lookalikes(self) -> None:
        for value in (
            "http://civitai.com/models/123",
            "https://evilcivitai.com/models/123",
            "https://civitai.com.attacker.test/models/123",
            "https://civitai.com@attacker.test/models/123",
            "https://@civitai.com/models/123",
            "https://civitai.com:444/models/123",
        ):
            with self.subTest(value=value), self.assertRaises(ValueError):
                parse_civitai_model_url(value)

    def test_rejects_bad_path_and_ambiguous_version(self) -> None:
        for value in (
            "https://civitai.com/not-models/123",
            "https://civitai.com/models/nope",
            "https://civitai.com/models/123?modelVersionId=2&modelVersionId=3",
            "https://civitai.com/models/123?modelVersionId=abc",
        ):
            with self.subTest(value=value), self.assertRaises(ValueError):
                parse_civitai_model_url(value)


class JobSpecTests(unittest.TestCase):
    def make_job(self, **overrides) -> JobSpec:
        args = {
            "source": "civitai",
            "source_url": "https://civitai.com/models/123/example?modelVersionId=456",
            "output_dir": "./downloads",
            "model_id": "123",
            "version_id": "456",
            "tag_ids": ("22", "11", "22"),
            "base_models": ("SDXL",),
            "filter_policy": FilterPolicy(
                browsing_levels=(4, 1, 4),
                include_words=("  Girl  ", "GIRL"),
                exclude_words=("foo",),
            ),
        }
        args.update(overrides)
        return JobSpec(**args)

    def test_hash_is_canonical_for_sets_and_case_insensitive_prompt_terms(self) -> None:
        first = self.make_job()
        second = self.make_job(
            tag_ids=("11", "22"),
            filter_policy=FilterPolicy(
                browsing_levels=(1, 4),
                include_words=("girl",),
                exclude_words=("FOO",),
            ),
        )
        self.assertEqual(first.canonical_hash(), second.canonical_hash())
        self.assertEqual(first.filter_policy.include_words, ("girl",))

    def test_credentials_cannot_be_part_of_the_snapshot(self) -> None:
        serialized = str(self.make_job().to_canonical_dict()).casefold()
        self.assertNotIn("authorization", serialized)
        self.assertNotIn("api_key", serialized)

    def test_unknown_rating_policy_fails_closed(self) -> None:
        with self.assertRaises(ValueError):
            FilterPolicy(allow_unknown_rating=True)
        with self.assertRaises(ValueError):
            FilterPolicy(browsing_levels=())

    def test_rejects_mismatched_source_and_ids(self) -> None:
        with self.assertRaises(ValueError):
            self.make_job(source_url="https://civitai.com/models/999")

    def test_hash_changes_when_destination_changes(self) -> None:
        first = self.make_job(target_dir="./downloads/model-a")
        second = self.make_job(target_dir="./downloads/model-b")
        self.assertNotEqual(first.canonical_hash(), second.canonical_hash())

    def test_rejects_invalid_worker_and_limit_values(self) -> None:
        with self.assertRaises(ValueError):
            self.make_job(workers=0)
        with self.assertRaises(ValueError):
            self.make_job(image_limit=-1)

    def test_cli_args_are_derived_from_snapshot_without_secrets(self) -> None:
        job = self.make_job(target_dir="./downloads/model-123", workers=7, image_limit=0)
        args = build_downloader_args(job, folder_name="model-123")
        self.assertIn("--separate_carousel_quota", args)
        pairs = {args[index]: args[index + 1] for index in range(len(args) - 1) if args[index].startswith("--")}
        self.assertEqual(pairs["--mode"], "4")
        self.assertEqual(pairs["--model_version_id"], "456")
        self.assertEqual(pairs["--quality"], "2")
        self.assertEqual(pairs["--browsing_levels"], "1,4")
        self.assertEqual(pairs["--semaphore_limit"], "7")
        self.assertNotIn("--max_new_images", args)
        self.assertIn("--skip_prompt_blacklist", args)
        self.assertNotIn("api_key", " ".join(args).casefold())


class ApiRedirectTests(unittest.TestCase):
    def test_api_redirect_stays_on_https_civitai_api(self) -> None:
        request = Request("https://civitai.com/api/v1/models/123", headers={"Authorization": "Bearer test"})
        result = CivitaiApiRedirectHandler().redirect_request(
            request, BytesIO(), 302, "Found", {}, "https://civitai.com/api/v1/models/123?next=1"
        )
        self.assertEqual(result.full_url, "https://civitai.com/api/v1/models/123?next=1")

    def test_api_redirect_rejects_cdns_and_untrusted_hosts(self) -> None:
        request = Request("https://civitai.com/api/v1/models/123", headers={"Authorization": "Bearer test"})
        for target in (
            "https://image.civitai.com/some-image",
            "https://attacker.example/api/v1/models/123",
            "http://civitai.com/api/v1/models/123",
            "https://www.civitai.com/api/v1/models/123",
            "https://@civitai.com/api/v1/models/123",
        ):
            with self.subTest(target=target), self.assertRaises(HTTPError):
                CivitaiApiRedirectHandler().redirect_request(request, BytesIO(), 302, "Found", {}, target)


if __name__ == "__main__":
    unittest.main()
