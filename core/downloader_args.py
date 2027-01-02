"""Translate the immutable GUI job contract into legacy engine CLI arguments."""
from __future__ import annotations

from core.contracts import JobSpec


def build_downloader_args(job: JobSpec, *, folder_name: str, redownload: bool | None = None) -> list[str]:
    """Build deterministic engine arguments without placing secrets on the command line."""
    if job.target_type == "image_tags":
        args = [
            "--mode", "5",
            "--tag_search_ids", ",".join(job.search_tags),
            "--tag_match", job.tag_match,
        ]
        if not job.complete_tag_carousels:
            args.append("--no_tag_carousels")
    elif job.version_id:
        args = ["--mode", "4", "--model_version_id", job.version_id]
    else:
        args = ["--mode", "2", "--model_id", job.model_id]
        if job.version_distribution == "balanced":
            args.append("--balanced_versions")
    args += [
        "--quality", "2" if job.quality == "original" else "1",
        "--redownload", "1" if (job.redownload if redownload is None else redownload) else "2",
        "--no_videos", "--no_sort", "--semaphore_limit", str(job.workers),
        "--gui_progress", "--output_dir", job.output_dir,
        "--gallery_sort", job.sort, "--gallery_period", job.period,
        "--browsing_levels", ",".join(str(level) for level in job.filter_policy.browsing_levels),
        "--folder_name", folder_name,
    ]
    if job.target_type != "image_tags":
        args += ["--source_model_id", job.model_id, "--source_url", job.source_url]
    if job.image_limit:
        args += ["--max_new_images", str(job.image_limit)]
    if job.base_models:
        args += ["--gallery_base_models", ",".join(job.base_models)]
    if job.username:
        args += ["--gallery_username", job.username]
    if job.tag_ids:
        args += ["--gallery_tag_ids", ",".join(job.tag_ids)]
    if job.filter_policy.orientation != "any":
        args += ["--orientation", job.filter_policy.orientation]
    if job.filter_policy.gender != "any":
        args += ["--gender_filter", job.filter_policy.gender]
    if job.filter_policy.min_width:
        args += ["--min_width", str(job.filter_policy.min_width)]
    if job.filter_policy.min_height:
        args += ["--min_height", str(job.filter_policy.min_height)]
    if job.filter_policy.min_reactions:
        args += ["--min_reactions", str(job.filter_policy.min_reactions)]
    if job.filter_policy.require_meta:
        args.append("--require_meta")
    if not job.save_meta:
        args.append("--no_meta_files")
    if job.filter_policy.include_words:
        args += ["--include_words", ",".join(job.filter_policy.include_words)]
    if job.filter_policy.exclude_words:
        args += ["--exclude_words", ",".join(job.filter_policy.exclude_words)]
    if job.restart_scan:
        args.append("--restart_scan")
    if job.verify_existing_posts:
        args.append("--verify_existing_posts")
    if job.filter_policy.skip_prompt_blacklist:
        args.append("--skip_prompt_blacklist")
    if job.filter_policy.blocked_authors:
        args += ["--blocked_authors", ",".join(job.filter_policy.blocked_authors)]
    return args
