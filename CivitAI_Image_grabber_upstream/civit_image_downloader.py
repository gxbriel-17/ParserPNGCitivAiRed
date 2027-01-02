#!/usr/bin/env python
import httpx
import os
import sys
import asyncio
import aiofiles
import json
import hashlib
import time
from tqdm import tqdm
import shutil
import tempfile
import filecmp
import re
from datetime import datetime
from pathlib import Path
import logging
import csv
import sqlite3
import unicodedata
from asyncio import Lock, Semaphore
import argparse
from email.utils import parsedate_to_datetime
from urllib.parse import quote, urlencode, urlparse, parse_qsl, urlunparse
from typing import Optional, Tuple, List, Dict, Any, AsyncGenerator, Union

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)
from core.validator import validate_image_file, validate_video_file
from core.disk_budget import DiskBudget, DiskSpaceError, MAX_IMAGE_BYTES, MAX_VIDEO_BYTES, is_disk_full
from core import content_index
from core.http_security import trusted_url
from core.cdn_http import stream_civitai_media, UnsafeCdnRedirect
from core.gallery_policy import item_matches_gallery_scope
from core.api_rate_limiter import ApiRateLimiter, ApiRateLimitPaused
from core.author_blocklist import AuthorBlocklist, parse_author_entries
from core.gallery_recovery import GalleryRecoveryStore
from core.model_info import write_model_info

# Color Code
RED = "\033[91m"
GREEN = "\033[92m"
RESET = "\033[0m"

# --- Tenacity for Retries ---
try:
    from tenacity import retry, stop_after_attempt, wait_random_exponential, retry_if_exception, before_sleep_log, RetryError
    from tenacity.stop import stop_base
    from tenacity.wait import wait_base
except ImportError:
    print("Error: 'tenacity' library not found. Please install it using: pip install tenacity")
    sys.exit(1)

# --- anext compatibility ---
try:
    from asyncio import anext # Python 3.10+
except ImportError:
    _MISSING = object()
    async def anext(ait: AsyncGenerator, default: Any = _MISSING) -> Any:
        try: return await ait.__anext__()
        except StopAsyncIteration:
            if default is _MISSING: raise
            return default

# ===================
# --- Constants ---
# ===================
def _emit_gui_event(event_type: str, **payload: Any) -> None:
    """Write a versioned machine-readable event for the desktop GUI adapter."""
    print("GUI_EVENT " + json.dumps({"version": 1, "type": event_type, **payload}, ensure_ascii=False), flush=True)


BASE_API_URL: str = "https://civitai.com/api/v1/images"
MODELS_API_URL: str = "https://civitai.com/api/v1/models"
CIVITAI_WEB_URL: str = "https://civitai.red"
ALLOWED_API_HOSTS: frozenset = frozenset({"civitai.com", "www.civitai.com", "civitai.red", "www.civitai.red"})
DEFAULT_HEADERS: Dict[str, str] = {
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64; rv:124.0) Gecko/20100101 Firefox/124.0", 
    "Content-Type": "application/json"
}
DEFAULT_SEMAPHORE_LIMIT: int = 5
DEFAULT_OUTPUT_DIR: str = "image_downloads"
DATABASE_FILENAME: str = "tracking_database.sqlite"
LOG_FILENAME_TEMPLATE: str = "civit_image_downloader_log_{version}.txt"
SCRIPT_VERSION: str = "2.2"
DEFAULT_TIMEOUT: int = 60
DEFAULT_RETRIES: int = 5
DEFAULT_MAX_PATH_LENGTH: int = 240
IMAGE_API_LIMIT: int = 200
DEFAULT_API_RETRIES: int = 10
DEFAULT_API_RETRY_MAX_WAIT: int = 60
OPTIONAL_API_KEY: str = os.environ.get("CIVITAI_API_KEY", "").strip()
DEFAULT_PROMPT_BLOCKLIST: Tuple[str, ...] = (
    # Buzz and similar unwanted prompt tags.
    "buzz", "need_buzz", "buzzing",
    # Explicit male-character, male romance, and male-role markers.
    "male", "males", "man", "men", "boy", "boys", "guy", "guys",
    "1boy", "2boys", "3boys", "4boys", "5boys", "6+boys", "multiple boys",
    "male focus", "male only", "solo male", "solo man", "mature male", "adult male",
    "muscular male", "muscular man", "muscular guy", "bara", "gay", "yaoi", "boys love",
    "bishounen", "bishonen", "shounen ai", "handsome man", "masculine male", "hunk",
    "muscle daddy", "male model", "male character", "male protagonist", "male anatomy",
    "male portrait", "male humanoid", "gentleman", "boyfriend", "husband", "father", "dad",
    "brother", "son", "uncle", "grandfather", "stepfather", "step father", "stepbrother",
    "step brother", "stepson", "grandson", "nephew",
    # Futanari, traps, and related gender/character tags.
    "futanari", "futa", "futanari girl", "futanari female", "futa girl", "futa on female",
    "futa with futa", "dickgirl", "dick girl", "girl dick", "girl with penis",
    "female with penis", "woman with penis", "penis on female", "penis girl",
    "girl with a penis", "female penis", "shemale", "hermaphrodite", "newhalf", "new half",
    "trap", "traps", "reverse trap", "otokonoko", "otoko no ko", "femboy", "femboys",
    "fem boy", "femboy cock", "crossdresser", "crossdressing", "cross dressing",
    "genderbend", "gender bender", "gender bend", "gender swap", "genderswap",
    "gender transformation", "rule 63", "male to female", "mtf", "ladyboy",
    "feminine male", "feminine man", "feminine boy", "androgynous male",
    "male wearing female clothes",
    # Furry and anthropomorphic animal content (intentionally excludes female furry prompts too).
    "furry", "furries", "anthro", "anthropomorphic", "anthropomorphic animal", "furry male",
    "furry female", "male furry", "female furry", "furry art", "furry character",
    "furry humanoid", "fursona", "scalie", "scalies", "feral", "feral furry", "furry anthro",
    "kemono", "beastman", "beastwoman", "beastfolk", "animal humanoid", "animal face",
    "animal head", "animal snout", "wolf humanoid", "canine humanoid", "feline humanoid",
    "anthro wolf", "anthro fox", "anthro cat", "anthro dog", "zoophilia", "bestiality",
    # Male anatomy and bulge markers.
    "penis", "penises", "dick", "dicks", "cock", "cocks", "phallus", "male genitalia",
    "male genitals", "testicles", "scrotum", "erection", "erect penis", "veiny penis",
    "huge penis", "large penis", "bulging penis", "bulge", "male bulge", "crotch bulge",
    # Hyper-exaggerated anatomy and body-size fetish terms.
    "hyper muscular", "hypermuscular", "muscle growth", "muscle inflation", "muscle fetish",
    "hyper muscle", "hyper anatomy", "hyper proportions", "extreme proportions",
    "exaggerated anatomy", "oversized muscles", "gigantic muscles", "hyper belly",
    "belly inflation", "body inflation", "extreme obesity", "morbidly obese", "fat fetish",
    "weight gain fetish", "vore", "macro fetish", "gigantic nipples", "enormous nipples",
    "oversized nipples", "hyper nipples",
    # Grotesque content.
    "gore", "extreme gore", "guro", "dismemberment", "mutilation", "body horror", "scat",
    "coprophilia", "feces", "defecation", "urination", "watersports", "vomit", "vomiting",
    "necrophilia", "corpse fetish", "parasitic infestation",
)


def _prompt_contains_any_term(prompt: str, terms: List[str]) -> bool:
    """Match whole prompt terms/phrases without false positives inside other words."""
    normalized_prompt = re.sub(r"[_-]+", " ", unicodedata.normalize("NFKC", str(prompt or "")).casefold())
    for term in terms:
        normalized_term = re.sub(r"[_-]+", " ", unicodedata.normalize("NFKC", str(term or "")).strip().casefold())
        words = [word for word in normalized_term.split() if word]
        if not words:
            continue
        # A leading count is part of common tags like 1girl/2boys, so allow a
        # numeric prefix while still rejecting matches inside ordinary words.
        pattern = r"(?:(?<!\w)|(?<=\d))" + r"[\W_]+".join(re.escape(word) for word in words) + r"(?!\w)"
        if re.search(pattern, normalized_prompt):
            return True
    return False

def _optional_api_headers() -> Optional[Dict[str, str]]:
    """Auth headers for API requests only; never attach these to image CDN downloads."""
    return {"Authorization": f"Bearer {OPTIONAL_API_KEY}"} if OPTIONAL_API_KEY else None

# Global retry counts (set before creating downloader instance)
CURRENT_RETRY_COUNT: int = DEFAULT_RETRIES
CURRENT_API_RETRY_COUNT: int = DEFAULT_API_RETRIES

# =======================
# --- Logging Setup ---
# =======================
# Configure logging globally for the script
script_dir: str = os.path.dirname(os.path.abspath(__file__))
log_file_path: str = os.environ.get("CIVITAI_LOG_FILE") or os.path.join(
    script_dir, LOG_FILENAME_TEMPLATE.format(version=SCRIPT_VERSION))
logger: logging.Logger = logging.getLogger('CivitaiDownloader')
logger.setLevel(logging.INFO)
if not logger.handlers:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(encoding="utf-8", errors="replace")
            except (OSError, ValueError):
                pass
    # File Handler
    file_handler = logging.FileHandler(log_file_path, encoding='utf-8')
    file_handler.setLevel(logging.INFO)
    # Console Handler
    console_handler = logging.StreamHandler()
    console_handler.setLevel(logging.INFO)
    # Formatter
    log_formatter = logging.Formatter('%(asctime)s - %(levelname)s - %(message)s')
    file_handler.setFormatter(log_formatter)
    console_handler.setFormatter(log_formatter)
    # Add Handlers
    logger.addHandler(file_handler)
    logger.addHandler(console_handler)

# =============================
# --- Retry Configuration ---
# =============================
# Configure the conditions under which tenacity should retry operations.
retry_logger: logging.Logger = logging.getLogger('CivitaiDownloader')
RETRYABLE_EXCEPTIONS: Tuple[type[Exception], ...] = ( httpx.TimeoutException, httpx.ConnectError, httpx.RemoteProtocolError, httpx.ReadError, ConnectionResetError )
RETRYABLE_STATUS_CODES: set[int] = { 429, 500, 502, 503, 504 }  # Added 429 for rate limiting

class InvalidDownloadedImage(ValueError):
    """A bounded retry may recover a truncated or corrupt CDN response."""

def is_retryable_http_status(exception: BaseException) -> bool:
    return isinstance(exception, httpx.HTTPStatusError) and exception.response.status_code in RETRYABLE_STATUS_CODES

def should_retry_exception(exception: BaseException) -> bool:
    return isinstance(exception, (*RETRYABLE_EXCEPTIONS, InvalidDownloadedImage)) or is_retryable_http_status(exception)

def return_none_after_retry(retry_state):
    self_obj = retry_state.args[0] if retry_state.args else None
    url_or_id = retry_state.args[1] if len(retry_state.args) > 1 else None
    exception = retry_state.outcome.exception() if retry_state.outcome else None
    fn_name = getattr(retry_state.fn, "__name__", "")
    if self_obj is not None and url_or_id is not None:
        logger_obj = getattr(self_obj, "logger", retry_logger)
        logger_obj.error(f"{fn_name} failed after retries for {url_or_id}: {exception}")
        if fn_name == "_fetch_api_page" and hasattr(self_obj, "failed_urls"):
            self_obj.failed_urls.append(url_or_id)
        elif fn_name == "_search_models_by_tag_page" and hasattr(self_obj, "failed_search_requests"):
            self_obj.failed_search_requests.append(url_or_id)
    return None

def download_failed_after_retry(retry_state):
    exception = retry_state.outcome.exception() if retry_state.outcome else None
    reason = f"Max retries exceeded: {exception}" if exception else "Max retries exceeded"
    return False, None, reason

def _parse_retry_after(value: Optional[str]) -> Optional[float]:
    """Return seconds from a Retry-After header, capped to avoid unbounded sleeps."""
    if not value:
        return None
    try:
        seconds = float(value.strip())
    except ValueError:
        try:
            retry_at = parsedate_to_datetime(value)
            now = datetime.now(retry_at.tzinfo) if retry_at.tzinfo else datetime.now()
            seconds = (retry_at - now).total_seconds()
        except (TypeError, ValueError, OverflowError):
            return None
    return min(max(seconds, 0), DEFAULT_API_RETRY_MAX_WAIT)

# Custom stop condition that uses global retry count
class stop_after_dynamic_attempt(stop_base):
    """Stop after a dynamically determined number of attempts."""
    def __call__(self, retry_state):
        return retry_state.attempt_number > (1 + CURRENT_RETRY_COUNT)

class stop_after_dynamic_api_attempt(stop_base):
    """Stop API calls after the API retry count, while still honoring higher --retries values."""
    def __call__(self, retry_state):
        return retry_state.attempt_number > (1 + max(CURRENT_RETRY_COUNT, CURRENT_API_RETRY_COUNT))

class wait_retry_after_or_exponential(wait_base):
    """Use Retry-After for 429 responses, otherwise use exponential backoff."""
    def __init__(self, multiplier: float = 1, max_wait: float = 10):
        self.fallback_wait = wait_random_exponential(multiplier=multiplier, max=max_wait)

    def __call__(self, retry_state):
        exception = retry_state.outcome.exception() if retry_state.outcome else None
        if isinstance(exception, httpx.HTTPStatusError) and exception.response.status_code == 429:
            retry_after = _parse_retry_after(exception.response.headers.get("Retry-After"))
            if retry_after is not None:
                return retry_after
        return self.fallback_wait(retry_state)

# ===========================
# --- Argument Parser ---
# ===========================
def parse_arguments() -> argparse.Namespace:
    """Parses command-line arguments."""
    parser = argparse.ArgumentParser(description="CivitAI Image Downloader (SQLite Version)", formatter_class=argparse.ArgumentDefaultsHelpFormatter)
    parser.add_argument("--debug", action='store_true', help="Enable verbose debug logging.")
    parser.add_argument("--timeout", type=int, default=DEFAULT_TIMEOUT, help="HTTP request timeout (seconds).")
    parser.add_argument("--quality", type=int, choices=[1, 2], help="Image quality: 1=SD, 2=HD.")
    parser.add_argument("--redownload", type=int, choices=[1, 2], default=2, help="Allow re-downloading tracked images: 1=Yes, 2=No.")
    parser.add_argument("--restart_scan", action="store_true", help="Scan from the first gallery page while keeping downloaded files.")
    parser.add_argument("--mode", type=int, choices=[1, 2, 3, 4, 5], help="Download mode (required if not interactive).")
    parser.add_argument("--preview_filters", action="store_true", help="Evaluate a sample without downloading images.")
    parser.add_argument("--preview_sample_size", type=int, choices=range(1, 101), default=50,
                        metavar="1-100", help="Number of preview candidates.")
    parser.add_argument("--global_tag_ids", help="Numeric image-feed tag IDs, comma separated.")
    parser.add_argument("--global_tag_mode", choices=["and", "or"], default="and")
    parser.add_argument("--tags", help="Tag(s) for Mode 3 (comma-separated).")
    parser.add_argument("--disable_prompt_check", choices=['y', 'n'], default='n', help="Disable prompt check in Mode 1 (with filter_tags), Mode 3, and Mode 4 (y/n).")
    parser.add_argument("--username", help="Username(s) for Mode 1 (comma-separated).")
    parser.add_argument("--model_id", help="Model ID(s) for Mode 2 (comma-separated, numeric).")
    parser.add_argument("--model_version_id", help="Model Version ID(s) for Mode 4 (comma-separated, numeric).")
    parser.add_argument("--gallery_sort", choices=["Most Reactions", "Most Comments", "Most Collected", "Newest", "Oldest", "Random"], default="Most Reactions", help="Sort order for model galleries.")
    parser.add_argument("--gallery_period", choices=["AllTime", "Year", "Month", "Week", "Day"], default="AllTime", help="Time period for gallery sort metrics.")
    parser.add_argument("--gallery_nsfw", choices=["Account", "None", "Soft", "Mature", "X"], default="Account", help="Rating filter; Account respects the API account/public browsing level.")
    parser.add_argument("--gallery_base_models", help="Optional comma-separated base model filter.")
    parser.add_argument("--gallery_tag_ids", help="Optional comma-separated numeric Civitai tag IDs.")
    parser.add_argument("--gallery_username", help="Optional uploader username filter.")
    parser.add_argument("--browsing_levels", help="Comma-separated Civitai browsing level flags (1=PG, 2=PG-13, 4=R, 8=X, 16=XXX); used by API and local filtering.")
    parser.add_argument("--min_width", type=int, default=0, help="Minimum image width in pixels.")
    parser.add_argument("--min_height", type=int, default=0, help="Minimum image height in pixels.")
    parser.add_argument("--orientation", choices=["any", "portrait", "landscape", "square"], default="any", help="Image orientation filter.")
    parser.add_argument("--min_reactions", type=int, default=0, help="Minimum total reactions count.")
    parser.add_argument("--require_meta", action="store_true", help="Skip images without generation metadata.")
    parser.add_argument("--no_meta_files", action="store_true", help="Do not write .txt metadata or _no_meta.txt files.")
    parser.add_argument("--include_words", help="Comma-separated words that must appear in prompt.")
    parser.add_argument("--exclude_words", help="Comma-separated words to exclude from prompt.")
    parser.add_argument("--skip_prompt_blacklist", action="store_true", help="Skip prompts containing common unwanted tags such as buzz, futanari, or trap.")
    parser.add_argument("--prompt_blocklist_file", help="JSON array of active prompt blacklist terms.")
    parser.add_argument("--blocked_authors", help="Comma/whitespace-separated blocked author usernames, profile URLs, or numeric IDs.")
    parser.add_argument("--strict_gender", action="store_true", help="Reject unknown gender prompts when filtering.")
    parser.add_argument("--gender_filter", choices=["any", "female_only", "male_only"], default="any", help="Filter by gender keywords in positive prompt.")
    parser.add_argument("--folder_name", help="Optional custom subfolder name instead of model_<id> or modelVersion_<id>.")
    parser.add_argument("--source_model_id", help="Parent model ID for source information.")
    parser.add_argument("--source_url", help="Original model or version URL for source information.")
    parser.add_argument("--filter_tags", help="Filter by tag(s) in Mode 1 and Mode 4 (comma-separated). Only downloads images matching these tags.")
    parser.add_argument("--output_dir", default=DEFAULT_OUTPUT_DIR, help="Base directory for downloads.")
    parser.add_argument("--adaptive_workers", action="store_true", help="Adapt CDN concurrency to transfer errors.")
    parser.add_argument("--semaphore_limit", type=int, default=DEFAULT_SEMAPHORE_LIMIT, help="Max concurrent downloads/API calls.")
    parser.add_argument("--no_sort", action='store_true', help="Disable sorting images into model subfolders.")
    parser.add_argument("--max_path", type=int, default=DEFAULT_MAX_PATH_LENGTH, help="Approximate max length for file paths.")
    parser.add_argument("--retries", type=int, default=DEFAULT_RETRIES, help="Number of retries for failures.")
    parser.add_argument("--max_images", type=int, default=None, help="Maximum number of images to download (default: unlimited).")
    parser.add_argument("--max_new_images", type=int, default=None, help="Maximum number of newly downloaded images, excluding already tracked images.")
    strategy = parser.add_mutually_exclusive_group()
    strategy.add_argument("--newest_versions", action="store_true", help="Download versions by publication date, newest first.")
    strategy.add_argument("--balanced_versions", action="store_true", help="Distribute new downloads across model versions.")
    parser.add_argument("--separate_carousel_quota", action="store_true",
                        help="Count carousel completion frames separately from the new-image quota.")
    parser.add_argument("--verify_existing_posts", action="store_true", help="Check previously downloaded posts for missing frames.")
    parser.add_argument("--complete_existing_only", action="store_true", help="Verify existing posts without scanning for new primary images.")
    parser.add_argument("--repair_downloads", action="store_true", help="Repair indexed posts under output_dir without scanning model galleries.")
    parser.add_argument("--repair_post_ids", help="Limit carousel repair to these comma-separated numeric post IDs.")
    parser.add_argument("--gui_progress", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--max_per_model", type=int, default=None, help="Maximum images per model during tag searches (default: unlimited).")
    parser.add_argument("--no_videos", action='store_true', help="Skip video files, download images only.")
    parser.add_argument("--videos_only", action='store_true', help="Skip images, download video files only.")
    parser.add_argument("--deep_scan", action='store_true', help="Enable deep scan for users exceeding the 50K API pagination cap. Uses bi-directional pagination and per-model-version queries to retrieve all images.")
    args = parser.parse_args()
    if args.newest_versions:
        args.separate_carousel_quota = True
    if args.complete_existing_only:
        args.verify_existing_posts = True
        args.redownload = 2
        args.max_new_images = None
        args.max_images = None
    if args.repair_downloads:
        args.mode = 2
        args.model_id = "0"
        args.verify_existing_posts = True
        args.redownload = 2
        args.max_new_images = None
        args.max_images = None
        if args.repair_post_ids and not all(x.strip().isdigit() for x in args.repair_post_ids.split(",")):
            parser.error("--repair_post_ids must contain numeric post IDs.")
    elif args.mode is None and not sys.stdin.isatty():
        parser.error("--mode is required unless --repair_downloads is used.")
    if args.no_videos and args.videos_only:
        parser.error("--no_videos and --videos_only cannot be used together.")
    return args

def configure_logging(debug: bool = False) -> None:
    """Adjust logger and handler levels after CLI arguments are known."""
    level = logging.DEBUG if debug else logging.INFO
    logger.setLevel(level)
    retry_logger.setLevel(level)
    for handler in logger.handlers:
        if debug and isinstance(handler, logging.StreamHandler) and not isinstance(handler, logging.FileHandler):
            handler.setLevel(logging.INFO)
        else:
            handler.setLevel(level)

# ==========================
# --- Helper Functions ---
# ==========================
def detect_extension(data: bytes) -> Optional[str]:
    """Detects file extension from magic numbers."""
    if data.startswith(b'\x89PNG\r\n\x1a\n'): return ".png"
    if data.startswith(b'\xff\xd8\xff'): return ".jpeg"
    if data.startswith(b'RIFF') and data[8:12] == b'WEBP': return ".webp"
    if len(data) >= 12 and data[4:8] == b'ftyp' and data[8:12] in (b'avif', b'avis'): return ".avif"
    if data.startswith((b'GIF87a', b'GIF89a')): return ".gif"
    if len(data) >= 8 and data[4:8] == b'ftyp': return ".mp4"
    if data.startswith(b'\x1A\x45\xDF\xA3'): return ".webm"
    return None

def extract_image_meta(item: Dict[str, Any]) -> Dict[str, Any]:
    """Extracts the actual metadata dict from an API item, handling nested structure.
    
    CivitAI API changed structure from:
        item["meta"] = {"prompt": "...", "Model": "..."}
    To:
        item["meta"] = {"id": 123, "meta": {"prompt": "...", "Model": "..."}}
    
    This function handles both old and new structures.
    """
    meta_field = item.get("meta")
    if not meta_field or not isinstance(meta_field, dict):
        return {}
    
    # Check for new nested structure: meta.meta exists and contains generation params
    nested_meta = meta_field.get("meta")
    if nested_meta and isinstance(nested_meta, dict):
        # New structure: actual metadata is in meta.meta
        return nested_meta
    
    # Old structure or meta doesn't have nested meta: check if prompt/Model exists at top level
    if "prompt" in meta_field or "Model" in meta_field or "seed" in meta_field:
        return meta_field
    
    # Fallback: return empty dict if no recognizable structure
    return {}

# ============================
# --- The Downloader Class ---
# ============================
class CivitaiDownloader:
    """Handles downloading images and metadata from Civitai using SQLite tracking."""

    def __init__(self, args: argparse.Namespace):
        """Initializes the downloader with configuration and database connection."""
        self.args = args
        self.logger = logging.getLogger('CivitaiDownloader')
        self.prompt_blocklist = DEFAULT_PROMPT_BLOCKLIST
        if getattr(args, "prompt_blocklist_file", None):
            with open(args.prompt_blocklist_file, encoding="utf-8") as stream:
                terms = json.load(stream)
            if not isinstance(terms, list) or not all(isinstance(term, str) for term in terms):
                raise ValueError("Prompt blocklist must be a JSON array of strings.")
            self.prompt_blocklist = tuple(term.strip() for term in terms if term.strip())
        self._interactive_mode_flag = self.args.mode is None

        # --- Configuration ---
        self.timeout: int = self._get_timeout_value()
        self.quality: str = self._get_quality()
        self.allow_redownload: int = self._get_redownload_option()
        self.mode: Optional[str] = self._get_mode_choice()
        self.output_dir: str = os.path.abspath(args.output_dir)
        self.semaphore_limit: int = self._get_semaphore_limit()
        self.disable_sorting: bool = args.no_sort
        self.skip_videos: bool = self._get_skip_videos()
        self.videos_only: bool = args.videos_only
        self.max_path_length: int = args.max_path
        self.num_retries: int = args.retries
        self.api_retries: int = max(CURRENT_RETRY_COUNT, CURRENT_API_RETRY_COUNT)

        # --- Database Setup ---
        self.script_dir: str = os.path.dirname(os.path.abspath(__file__))
        self.db_path: str = os.environ.get("CIVITAI_TRACKING_DATABASE") or os.path.join(self.script_dir, DATABASE_FILENAME)
        self.db_conn: Optional[sqlite3.Connection] = None
        if getattr(args, "preview_filters", False):
            if os.path.isfile(self.db_path):
                try:
                    self.db_conn = sqlite3.connect(Path(self.db_path).resolve().as_uri() + "?mode=ro", uri=True)
                except sqlite3.Error:
                    self.logger.warning("Preview could not open tracking database read-only")
        else:
            self._init_db()

        # --- API and Resources ---
        self.base_url: str = BASE_API_URL
        self.headers: Dict[str, str] = DEFAULT_HEADERS
        from core.cdn_concurrency import CdnConcurrency
        self.cdn_concurrency = CdnConcurrency(self.semaphore_limit, getattr(args, "adaptive_workers", False))
        self.semaphore: Semaphore = Semaphore(self.semaphore_limit)
        # Repair is dominated by metadata pagination. Keep one shared API
        # request in flight and retain the limiter's 429 backoff/recovery.
        self.api_limiter = ApiRateLimiter(interval=0.4) if getattr(args, "repair_downloads", False) else ApiRateLimiter()
        self._completed_carousel_posts: set[str] = set()
        self._gallery_failed_image_ids: set[str] = set()
        self.author_blocklist = AuthorBlocklist(
            parse_author_entries(getattr(self.args, "blocked_authors", None) or "")
        )
        self._client: Optional[httpx.AsyncClient] = None

        # --- State and Tracking ---
        self.tracking_lock: Lock = Lock() # Lock for database write operations
        self.tag_model_mapping: Dict[str, List[Tuple[int, str]]] = {}
        self.tag_model_mapping_lock: Lock = Lock()
        self.visited_api_urls: set[str] = set()
        self.scheduled_image_keys: set[str] = set()
        self._disk_image_indexes: Dict[str, Dict[str, str]] = {}
        self.run_results: Dict[str, Dict[str, Any]] = {}
        self.skipped_reasons_summary: Dict[str, int] = {}
        self.failed_urls: List[str] = []

        # --- Image Limit Tracking (Issue #8) ---
        self.max_images: Optional[int] = self._get_max_images()
        self.max_new_images: Optional[int] = args.max_new_images
        self.max_per_model: Optional[int] = args.max_per_model
        self.new_images_downloaded_count: int = 0
        self.primary_images_downloaded_count = 0
        self.images_downloaded_count: int = 0
        self.per_model_counts: Dict[int, int] = {}  # {model_version_id: count}
        self.failed_search_requests: List[str] = []

        # --- Deep Scan (Bug #52) ---
        self.deep_scan: bool = args.deep_scan
        self.discovered_model_version_ids: Dict[str, set] = {}  # {username: set of modelVersionIds}
        self.deep_scan_stats: Dict[str, Dict[str, int]] = {}  # {username: {pass_name: new_images_count}}

        # --- Log Initialized Config ---
        try:
            if not getattr(args, "preview_filters", False):
                os.makedirs(self.output_dir, exist_ok=True)
        except OSError as e:
            self.logger.critical(f"Failed to create output directory '{self.output_dir}': {e}. Exiting.")
            print(f"CRITICAL ERROR: Cannot create output directory '{self.output_dir}'.")
            sys.exit(1)
        self.logger.info(f"--- Initializing Downloader ---")
        self.logger.info(f"Mode: {self.mode}, Quality: {self.quality}, Redownload: {'Yes' if self.allow_redownload == 1 else 'No'}")
        self.logger.info(f"Output Directory: {self.output_dir}")
        self.logger.info(f"Semaphore Limit: {self.semaphore_limit}, Timeout: {self.timeout}s, Download Retries: {self.num_retries}, API Retries: {self.api_retries}")
        self.logger.info(f"Sorting Disabled: {self.disable_sorting}, Max Path Length: {self.max_path_length}")
        self.logger.info(f"Deep Scan: {'Enabled' if self.deep_scan else 'Disabled'}")
        self.logger.info(f"Tracking Database: {self.db_path}")
        self.logger.info(f"-------------------------------")

    # --- Database Initialization ---
    def _init_db(self) -> None:
        """Initializes the SQLite DB connection and creates tables if needed."""
        try:
            self.db_conn = sqlite3.connect(self.db_path, timeout=10)
            self.logger.info(f"Connected to tracking database: {self.db_path}")
            cursor = self.db_conn.cursor()
            cursor.execute("PRAGMA foreign_keys = ON;") # Enable FK constraints
            # Create tracked_images table
            cursor.execute('''
                CREATE TABLE IF NOT EXISTS tracked_images (
                    image_key TEXT PRIMARY KEY, image_id TEXT NOT NULL, quality TEXT NOT NULL,
                    path TEXT NOT NULL, download_date TEXT NOT NULL, url TEXT, checkpoint_name TEXT
                )
            ''')
            cursor.execute('CREATE INDEX IF NOT EXISTS idx_tracked_images_key ON tracked_images (image_key)')
            cursor.execute("""
                CREATE TABLE IF NOT EXISTS image_provenance (
                    image_key TEXT NOT NULL, target_type TEXT NOT NULL, target_value TEXT NOT NULL,
                    payload TEXT NOT NULL, PRIMARY KEY(image_key, target_type, target_value)
                )
            """)
            # Create image_tags table
            cursor.execute('''
                CREATE TABLE IF NOT EXISTS image_tags (
                    image_key TEXT NOT NULL, tag TEXT NOT NULL,
                    PRIMARY KEY (image_key, tag),
                    FOREIGN KEY(image_key) REFERENCES tracked_images(image_key) ON DELETE CASCADE
                ) WITHOUT ROWID;
            ''')
            cursor.execute('CREATE INDEX IF NOT EXISTS idx_image_tags_tag ON image_tags (tag)')
            cursor.execute('CREATE INDEX IF NOT EXISTS idx_image_tags_key ON image_tags (image_key)')

            # Issue #58: Migrate database to add target tracking
            self._migrate_database_add_target_tracking(cursor)

            self.db_conn.commit()
            self.logger.debug("Database schema initialized successfully (Relational Tags).")
        except sqlite3.Error as e:
            self.logger.critical(f"Database error during initialization: {e}", exc_info=True)
            print(f"CRITICAL ERROR: Failed to initialize tracking database '{self.db_path}'.")
            if self.db_conn:
                 try: self.db_conn.close()
                 except sqlite3.Error: pass
            sys.exit(1)

    def _migrate_database_add_target_tracking(self, cursor) -> None:
        """Issue #58: Add target_type and target_value columns for per-target DB management."""
        try:
            # Check if migration is needed
            cursor.execute("PRAGMA table_info(tracked_images)")
            columns = [col[1] for col in cursor.fetchall()]

            if 'target_type' not in columns:
                self.logger.info("Migrating database: adding target tracking columns...")
                cursor.execute("ALTER TABLE tracked_images ADD COLUMN target_type TEXT")
                cursor.execute("ALTER TABLE tracked_images ADD COLUMN target_value TEXT")
                cursor.execute("CREATE INDEX IF NOT EXISTS idx_tracked_images_target ON tracked_images (target_type, target_value)")
                self.logger.info(" Database migration complete: target tracking added")
            else:
                self.logger.debug("Target tracking columns already exist, skipping migration")
        except sqlite3.Error as e:
            self.logger.warning(f"Database migration failed (non-critical): {e}")

    def _report_cdn_stats(self):
        if not getattr(getattr(self, "args", None), "gui_progress", False):
            return
        now = time.monotonic()
        if now - getattr(self, "_last_cdn_stats", 0) < 1:
            return
        self._last_cdn_stats = now
        _emit_gui_event("cdn-stats", **self.cdn_concurrency.snapshot())

    async def _get_client(self) -> httpx.AsyncClient:
        """Lazily creates and returns the shared httpx.AsyncClient instance."""
        if self._client is None or self._client.is_closed:
             self._client = httpx.AsyncClient(headers=self.headers, timeout=self.timeout, follow_redirects=False)
             self.logger.debug("Created new httpx.AsyncClient")
        return self._client

    # --- Configuration Helper Methods ---
    def _is_interactive_mode(self) -> bool:
        return self._interactive_mode_flag

    def _get_timeout_value(self) -> int:
        """Gets the timeout value from args or interactive prompt."""

        # Check if a value was provided via the command line
        cli_value_provided = self.args.timeout is not None and self.args.timeout != DEFAULT_TIMEOUT

        # Check if the *provided* CLI value is valid (>0)
        cli_value_is_valid = cli_value_provided and self.args.timeout > 0

        if cli_value_provided:
            if cli_value_is_valid:
                # A valid value (potentially non-default or the default itself) was explicitly given
                self.logger.warning(f"Timeout set via CLI argument: {self.args.timeout}")
                return self.args.timeout
            else:
                # An invalid value was given via CLI, log error and use default
                self.logger.warning(f"Invalid --timeout value '{self.args.timeout}' provided via CLI. Using default: {DEFAULT_TIMEOUT}s.")
                return DEFAULT_TIMEOUT
        # ---- If NO value was provided via CLI ----
        elif self._is_interactive_mode():
             # Only prompt if interactive AND no CLI value was given
             self.logger.debug("Interactive mode detected for timeout, prompting user...")
             while True:
                try:
                    timeout_input = input(f"Enter timeout value in seconds [default: {DEFAULT_TIMEOUT}]: ").strip()
                    if not timeout_input: # User hit Enter for default
                        self.logger.warning(f"User selected default timeout: {DEFAULT_TIMEOUT}")
                        return DEFAULT_TIMEOUT
                    val = int(timeout_input)
                    if val > 0:
                        self.logger.debug(f"User selected timeout: {val}s")
                        return val
                    else:
                        print("Timeout must be a positive number.")
                except ValueError:
                    print("Invalid input. Please enter a whole number.")
        else:
            # Not interactive mode, and no value provided via CLI. Use default.
            self.logger.debug(f"Non-interactive mode, using default timeout: {DEFAULT_TIMEOUT}")
            return DEFAULT_TIMEOUT

    def _get_quality(self) -> str:
        if self.args.quality == 2: return 'HD'
        if self.args.quality == 1: return 'SD'
        elif self._is_interactive_mode():
            while True:
                inp = input("Choose quality (1=SD, 2=HD) [default: 1]: ").strip()
                if inp == '2': return 'HD'
                if inp == '1' or inp == '': return 'SD'
                print("Invalid choice.")
        else: return 'SD' 

    def _get_skip_videos(self) -> bool:
        if self.args.videos_only:
            return False
        if self.args.no_videos: return True
        elif self._is_interactive_mode():
            inp = input("Skip video files? (y/n) [default: n]: ").strip().lower()
            return inp == 'y'
        return False

    def _get_redownload_option(self) -> int:
        if self.args.redownload == 1: return 1 
        elif self._is_interactive_mode():
            self.logger.debug("Prompting user for redownload option...")
            while True:
                inp = input("Allow re-downloading tracked items? (1=Yes, 2=No) [default: 2]: ").strip()
                self.logger.debug(f"User input for redownload: '{inp}'")
                if inp == '1': self.logger.debug("User selected redownload: Yes"); return 1
                if inp == '2' or inp == '': self.logger.debug("User selected redownload: No"); return 2
                print("Invalid choice.")
        else: return self.args.redownload # Use default (2) if not interactive and not explicitly 1

    def _get_mode_choice(self) -> Optional[str]:
        if self.args.mode in [1, 2, 3, 4, 5]: return str(self.args.mode)
        elif self._is_interactive_mode():
            while True:
                inp = input("Choose mode (1=user, 2=model ID, 3=tag search, 4=model version ID): ").strip()
                if inp in ['1', '2', '3', '4']: return inp
                print("Invalid choice.")
        else: 
            self.logger.error("Operation mode (--mode) is required in non-interactive mode.")
            print("Error: Operation mode (--mode) is required.")
            return None

    def _get_semaphore_limit(self) -> int:
        is_cli_non_default = (self.args.semaphore_limit is not None and
                              self.args.semaphore_limit != DEFAULT_SEMAPHORE_LIMIT and
                              self.args.semaphore_limit > 0)
        if is_cli_non_default: return self.args.semaphore_limit
        elif self._is_interactive_mode():
             self.logger.debug("Prompting user for semaphore limit...")
             while True:
                try:
                    inp = input(f"Enter max concurrent downloads [default: {DEFAULT_SEMAPHORE_LIMIT}]: ").strip()
                    if not inp: self.logger.info(f"Using default semaphore: {DEFAULT_SEMAPHORE_LIMIT}"); return DEFAULT_SEMAPHORE_LIMIT
                    val = int(inp); assert val > 0; self.logger.info(f"User set semaphore limit: {val}"); return val
                except (ValueError, AssertionError): print("Invalid input. Must be positive number.")
        else: # Not interactive, use default or validated arg value
            valid_val = self.args.semaphore_limit if self.args.semaphore_limit is not None and self.args.semaphore_limit > 0 else DEFAULT_SEMAPHORE_LIMIT
            self.logger.debug(f"Using default/parsed semaphore limit: {valid_val}")
            return valid_val

    def _get_max_images(self) -> Optional[int]:
        """Get maximum images limit, prompting in interactive mode if not set via CLI."""
        if self.args.max_images is not None:
            return self.args.max_images
        elif self._is_interactive_mode():
            self.logger.debug("Prompting user for image limit...")
            while True:
                try:
                    inp = input("Limit number of images? (Enter number or press Enter for unlimited): ").strip()
                    if not inp:
                        self.logger.info("No image limit set (unlimited)")
                        return None
                    val = int(inp)
                    if val <= 0:
                        print("Invalid input. Must be positive number.")
                        continue
                    self.logger.info(f"Image limit set to: {val}")
                    print(f" Will download maximum of {val} images")
                    return val
                except ValueError:
                    print("Invalid input. Must be a number.")
        else:
            return None  # Not interactive, no limit

    # --- Result Dictionary Access Helper ---
    def _get_result_entry(self, parent_key: Optional[str], model_id: Optional[int] = None) -> Optional[Dict]:
         """Helper to get the correct dictionary entry in run_results to update stats."""
         if not parent_key: return None # Cannot update if no key provided
         if parent_key not in self.run_results:
              self.logger.error(f"Attempted to get result entry for non-existent key: {parent_key}")
              return None
         if model_id is not None: # Tag mode sub-detail
              model_key = f"model:{model_id}"
              if 'sub_details' not in self.run_results[parent_key]: self.run_results[parent_key]['sub_details'] = {}
              if model_key not in self.run_results[parent_key]['sub_details']:
                   self.run_results[parent_key]['sub_details'][model_key] = { 'success_count': 0, 'skipped_count': 0, 'no_meta_count': 0, 'api_items': 0, 'status': 'Pending', 'reason': None }
              return self.run_results[parent_key]['sub_details'][model_key]
         else: # Direct identifier mode
              return self.run_results[parent_key]

    # --- Basic Client-Side Validation ---
    async def _validate_identifier_basic(self, identifier: str, id_type: str) -> Tuple[bool, Optional[str]]:
        """Performs basic client-side validation. Returns (is_valid, reason_if_invalid)."""
        if id_type in ['model', 'modelVersion']:
            if not identifier.isdigit() or int(identifier) <= 0:
                return False, f"Identifier '{identifier}' must be a positive number for type '{id_type}'."
        elif id_type == 'username':
            if not identifier or identifier.isspace(): return False, "Username cannot be empty."
        elif id_type == 'tag':
            if not identifier or identifier.isspace(): return False, "Tag cannot be empty."
        return True, None

    def _validate_next_page(self, url: Optional[str]) -> Optional[str]:
        """Validates a pagination URL from the API to prevent SSRF attacks.

        Ensures the URL uses HTTPS, belongs to an allowed CivitAI API host
        (.com or .red), and points to an /api/ path before following it.
        Rejects anything else.
        """
        if not url:
            return None
        try:
            p = urlparse(url)
            if p.scheme != "https":
                self.logger.warning(f"Rejected non-HTTPS nextPage URL (scheme: {p.scheme!r})")
                return None
            if p.netloc not in ALLOWED_API_HOSTS:
                self.logger.warning(f"Rejected nextPage URL with unexpected host: {p.netloc!r}")
                return None
            if not p.path.startswith("/api/"):
                self.logger.warning(f"Rejected nextPage URL with unexpected path: {p.path!r}")
                return None
            return url
        except Exception as e:
            self.logger.warning(f"Failed to parse nextPage URL: {e}")
            return None

    def _image_api_url(self, **params: Any) -> str:
        """Builds CivitAI image API URLs with an explicit max page size.

        The API default is smaller than the documented maximum. Using 200 items
        per page reduces the number of pagination requests and therefore the
        chance that transient 50x/DNS failures stop long username runs early.
        """
        query_params = {"limit": IMAGE_API_LIMIT}
        query_params.update({key: str(value).lower() if isinstance(value, bool) else value
                             for key, value in params.items() if value is not None})
        return f"{self.base_url}?{urlencode(query_params)}"

    def _next_gallery_page(self, current_url, metadata):
        """Accept either pagination form returned by the public API."""
        if not isinstance(metadata, dict):
            raise ValueError("Invalid API pagination metadata")
        next_page = metadata.get("nextPage")
        if not next_page and metadata.get("nextCursor") is not None:
            parsed = urlparse(current_url)
            query = [(k, v) for k, v in parse_qsl(parsed.query, keep_blank_values=True) if k != "cursor"]
            query.append(("cursor", str(metadata["nextCursor"])))
            next_page = urlunparse(parsed._replace(query=urlencode(query)))
        if next_page:
            validated = self._validate_next_page(next_page)
            if not validated:
                raise ValueError("API returned an invalid nextPage")
            current = dict(parse_qsl(urlparse(current_url).query))
            parsed = urlparse(validated)
            query = dict(parse_qsl(parsed.query))
            for key in ("modelId", "modelVersionId", "postId", "username"):
                if key in current:
                    if key in query and query[key] != current[key]:
                        raise ValueError("API changed pagination scope")
                    query[key] = current[key]
            return urlunparse(parsed._replace(query=urlencode(query)))
        return None

    def _gallery_browsing_level(self) -> Optional[int]:
        """Combine selected Civitai level flags into the API browsingLevel bitmask."""
        raw_levels = getattr(self.args, "browsing_levels", None)
        if not raw_levels:
            return None
        mask = 0
        for raw_level in raw_levels.split(","):
            try:
                level = int(raw_level.strip())
            except ValueError:
                continue
            if level in {1, 2, 4, 8, 16}:
                mask |= level
        return mask or None

    # --- SQLite Tracking Methods ---
    async def check_if_image_downloaded(self, image_id: str, quality: str, context: Optional[str] = None) -> bool:
        """Checks if an image exists in the tracking database.

        Args:
            image_id: The image ID
            quality: Image quality (SD/HD)
            context: Optional context string in format "type:identifier" (e.g., "username:Exorvious")
                     to prevent cross-contamination between different query types.
        """
        if not self.db_conn: return False # Assume not downloaded if DB error
        # Include context in key to prevent cross-contamination (Bug #47 fix)
        if context:
            image_key = f"{context}_{str(image_id)}_{quality}"
        else:
            # Fallback for backwards compatibility
            image_key = f"{str(image_id)}_{quality}"
        query = "SELECT path FROM tracked_images WHERE image_key = ? LIMIT 1"
        try:
            # Use lock to prevent TOCTOU race conditions with concurrent checks
            async with self.tracking_lock:
                cursor = self.db_conn.cursor()
                cursor.execute(query, (image_key,))
                row = cursor.fetchone()
                return bool(row and row[0] and os.path.isfile(row[0]))
        except sqlite3.Error as e:
            self.logger.error(f"DB error checking if image {image_key} downloaded: {e}", exc_info=True)
            return False # Assume not downloaded on error

    async def _tracked_gallery_ids(self, items, quality, context):
        """Batch lookup with the same on-disk verification as the single-item check."""
        if not self.db_conn:
            return None
        keys = {}
        for item in items:
            if item.get("id"):
                image_id = str(item["id"])
                key = f"{context}_{image_id}_{quality}" if context else f"{image_id}_{quality}"
                keys[key] = image_id
        found = set()
        key_list = list(keys)
        try:
            async with self.tracking_lock:
                for start in range(0, len(key_list), 400):
                    batch = key_list[start:start + 400]
                    placeholders = ",".join("?" for _ in batch)
                    rows = self.db_conn.execute(
                        f"SELECT image_key, path FROM tracked_images WHERE image_key IN ({placeholders})", batch
                    ).fetchall()
                    for key, path in rows:
                        if path and os.path.isfile(path):
                            found.add(keys[key])
            return found
        except sqlite3.Error:
            self.logger.exception("Batch tracking lookup failed; falling back to individual checks.")
            return None

    def _item_rating(self, item: Dict[str, Any]) -> Tuple[int, str]:
        raw_level = item.get("browsingLevel", item.get("nsfwLevel"))
        labels = {1: "PG", 2: "PG-13", 4: "R", 8: "X", 16: "XXX"}
        if isinstance(raw_level, int):
            level = next((value for value in (16, 8, 4, 2, 1) if raw_level & value), 0)
        elif isinstance(raw_level, str):
            normalized = raw_level.strip().lower()
            string_levels = {
                "none": 1, "pg": 1,
                "soft": 2, "pg-13": 2, "pg13": 2,
                "mature": 4, "r": 4,
                "x": 8, "xxx": 16,
            }
            level = int(normalized) if normalized.isdigit() else string_levels.get(normalized, 0)
        else:
            level = 0
        return level, labels.get(level, "Без рейтинга")

    def _find_existing_image_path(self, image_id: str, target_dir: str) -> Optional[str]:
        """Find a numeric Civitai image file already present anywhere in this target folder."""
        root = os.path.abspath(target_dir)
        cache_key = os.path.normcase(root)
        index = self._disk_image_indexes.get(cache_key)
        cached_path = index.get(str(image_id)) if index is not None else None
        if cached_path and not os.path.isfile(cached_path):
            # Files may have been moved or removed since this directory index was built.
            self._disk_image_indexes.pop(cache_key, None)
            index = None
        if index is None:
            index = {}
            supported_extensions = {".png", ".jpg", ".jpeg", ".webp", ".avif", ".gif"}
            if os.path.isdir(root):
                for current_root, _, filenames in os.walk(root):
                    for filename in filenames:
                        stem, extension = os.path.splitext(filename)
                        if stem.isdigit() and extension.lower() in supported_extensions:
                            index.setdefault(stem, os.path.join(current_root, filename))
            self._disk_image_indexes[cache_key] = index
        return index.get(str(image_id))

    def _update_disk_image_indexes(self, image_id: str, old_path: Optional[str], new_path: str) -> None:
        new_absolute = os.path.abspath(new_path)
        for root, index in self._disk_image_indexes.items():
            old = index.get(str(image_id))
            if old_path and old and os.path.normcase(os.path.abspath(old)) == os.path.normcase(os.path.abspath(old_path)):
                index.pop(str(image_id), None)
            try:
                if os.path.commonpath((root, os.path.normcase(new_absolute))) == root:
                    index[str(image_id)] = new_path
            except ValueError:
                continue

    async def _organize_model_gallery(self, target_dir: str, gallery_items: List[Dict[str, Any]], context: Optional[str]) -> None:
        """Arrange Gallery files after pagination, keeping multi-image posts together."""
        unique_items: Dict[str, Dict[str, Any]] = {}
        for item in gallery_items:
            image_id = str(item.get("id") or "")
            if image_id:
                unique_items[image_id] = item
        posts: Dict[str, List[Dict[str, Any]]] = {}
        for item in unique_items.values():
            post_id = item.get("postId")
            if post_id is not None:
                posts.setdefault(str(post_id), []).append(item)

        staging_dir = os.path.join(target_dir, ".incoming")
        sources = {}
        for image_id in unique_items:
            source = self._find_existing_image_path(image_id, staging_dir)
            if not source:
                source = self._find_existing_image_path(image_id, target_dir)
            if source:
                sources[image_id] = source
        # Only files actually present determine grouping and the group's
        # rating. Rejected or failed frames must not create a carousel folder
        # or raise its rating.
        posts = {post_id: [item for item in items if str(item["id"]) in sources]
                 for post_id, items in posts.items()}
        posts = {post_id: items for post_id, items in posts.items() if items}
        carousel_post_ids = {post_id for post_id, items in posts.items() if len(items) > 1}
        post_ratings = {
            post_id: max((self._item_rating(item)[0] for item in items), default=0)
            for post_id, items in posts.items()
        }
        rating_labels = {1: "PG", 2: "PG-13", 4: "R", 8: "X", 16: "XXX"}
        moved = 0
        stage_started = time.monotonic()
        self._report_stage_progress("organize", 0, len(unique_items), stage_started, force=True)
        for index, (image_id, item) in enumerate(unique_items.items()):
            self._report_stage_progress("organize", index, len(unique_items), stage_started)
            # Prefer this run's completed download over an older organized copy.
            source = sources.get(image_id)
            if not source:
                continue
            try:
                source_is_staged = os.path.commonpath((
                    os.path.normcase(os.path.abspath(staging_dir)),
                    os.path.normcase(os.path.abspath(source)),
                )) == os.path.normcase(os.path.abspath(staging_dir))
            except ValueError:
                source_is_staged = False
            level, _ = self._item_rating(item)
            post_id = item.get("postId")
            if post_id is not None and str(post_id) in carousel_post_ids:
                level = post_ratings.get(str(post_id), level)
            rating_label = rating_labels.get(level, "Без рейтинга")
            rating_dir = rating_label if level else "Без рейтинга"
            if post_id is not None and str(post_id) in carousel_post_ids:
                author = self._clean_path_component(str(item.get("username") or "Автор неизвестен"), max_length=80)
                group_name = self._clean_path_component(f"{author} [пост {post_id}]", max_length=120)
                destination_dir = os.path.join(target_dir, "Карусель", rating_dir, group_name)
            else:
                destination_dir = os.path.join(target_dir, rating_dir)
            os.makedirs(destination_dir, exist_ok=True)
            destination = os.path.join(destination_dir, os.path.basename(source))
            source_absolute = os.path.normcase(os.path.abspath(source))
            destination_absolute = os.path.normcase(os.path.abspath(destination))
            if source_absolute != destination_absolute:
                if os.path.exists(destination):
                    if filecmp.cmp(source, destination, shallow=False):
                        os.remove(source)
                    else:
                        self.logger.warning(
                            "Cannot organize Gallery image %s: different file already exists at %s; keeping %s",
                            image_id, destination, source,
                        )
                        continue
                else:
                    os.replace(source, destination)
                old_stem = os.path.splitext(source)[0]
                new_stem = os.path.splitext(destination)[0]
                for suffix in ("_meta.txt", "_no_meta.txt"):
                    old_meta = old_stem + suffix
                    if os.path.isfile(old_meta):
                        new_meta = new_stem + suffix
                        if os.path.exists(new_meta):
                            if filecmp.cmp(old_meta, new_meta, shallow=False):
                                os.remove(old_meta)
                            else:
                                self.logger.warning("Keeping conflicting metadata %s", old_meta)
                        else:
                            os.replace(old_meta, new_meta)
                self._update_disk_image_indexes(image_id, source, destination)
                moved += 1
            await self.mark_image_as_downloaded(
                image_id,
                destination if os.path.isfile(destination) else source,
                self.quality,
                url=item.get("url"),
                context=context,
            )
        self._report_stage_progress("organize", len(unique_items), len(unique_items), stage_started, force=True)
        self.logger.info(
            f"Gallery organization complete: {moved} files moved; "
            f"{len(carousel_post_ids)} multi-image posts grouped by highest included rating."
        )

    def _report_stage_progress(self, stage: str, done: int, total: int, started: float, *, force: bool = False) -> None:
        """Send bounded-rate progress events without changing CLI output."""
        if not getattr(self.args, "gui_progress", False):
            return
        now = time.monotonic()
        stage_key = (stage, started)
        if getattr(self, "_stage_rate_key", None) != stage_key:
            self._stage_rate_key = stage_key
            self._stage_rate_start_count = self.new_images_downloaded_count
        last = getattr(self, "_last_stage_event", None)
        if not force and last and last[0] == stage and now - last[1] < 1:
            return
        self._last_stage_event = (stage, now)
        elapsed = max(0, now - started)
        rate = (self.new_images_downloaded_count - self._stage_rate_start_count) / elapsed if elapsed else 0
        _emit_gui_event("stage-progress", stage=stage, done=done, total=total,
                        elapsed=elapsed, downloaded=self.new_images_downloaded_count, files_per_second=rate)

    async def _complete_known_gallery_carousels(
        self,
        staging_dir: str,
        gallery_items: List[Dict[str, Any]],
        mode_specific_info: Dict[str, Any],
        context: Optional[str],
    ) -> int:
        """Fetch missing frames for confirmed carousels after a gallery limit is reached."""
        selected_post_ids = mode_specific_info.setdefault("selected_carousel_post_ids", set())
        started_post_ids = mode_specific_info.get("started_carousel_post_ids", set())
        post_image_ids: Dict[str, set[str]] = {}
        for item in gallery_items:
            post_id = item.get("postId")
            image_id = item.get("id")
            if post_id is not None and image_id:
                post_image_ids.setdefault(str(post_id), set()).add(str(image_id))

        known_carousels = sorted(
            post_id for post_id, image_ids in post_image_ids.items()
            if post_id in selected_post_ids and (len(image_ids) > 1 or post_id in started_post_ids)
        )
        if not known_carousels:
            return 0

        self.logger.info("Checking %s selected posts for remaining carousel frames.", len(known_carousels))
        stage_started = time.monotonic()
        report_progress = not mode_specific_info.get("_local_audit")
        if report_progress:
            self._report_stage_progress("carousels", 0, len(known_carousels), stage_started, force=True)
        extra_api_items = 0
        completed_posts = mode_specific_info.setdefault("completed_carousel_posts", set())
        store = mode_specific_info.get("_recovery_store")
        if not store:
            completed_posts.update(self._completed_carousel_posts)
        scope = mode_specific_info.get("_cache_scope")
        cursors = mode_specific_info.setdefault("post_cursors", {})
        invalid_posts = set()
        audit_known_ids = {}
        if mode_specific_info.get("_local_audit"):
            mode_specific_info.setdefault("_gallery_ids", {str(item["id"]) for item in gallery_items if item.get("id")})
            for item in gallery_items:
                if item.get("postId") is not None and item.get("id"):
                    audit_known_ids.setdefault(str(item["postId"]), set()).add(str(item["id"]))
        # The postId endpoint has the same parameters in gallery completion
        # and local audits. Reuse its validated response across those scopes.
        post_scope = "complete-post-v1:" + hashlib.sha256(json.dumps([
            self._gallery_browsing_level(), getattr(self.args, "gallery_nsfw", "Account"),
            os.environ.get("CIVITAI_API_KEY", ""),
        ]).encode()).hexdigest()

        async def load_post(post_id):
            if store and scope and (mode_specific_info.get("_local_audit") or not getattr(self.args, "restart_scan", False)) and self.allow_redownload != 1:
                cached = store.post(post_scope, post_id)
                if cached is None:
                    cached = store.post(scope, post_id)
                    if cached and all(str(item.get("postId")) == post_id and item.get("id") for item in cached):
                        store.remember_post(post_scope, post_id, cached)
                if cached and all(str(item.get("postId")) == post_id and item.get("id") for item in cached):
                    return cached
            params: Dict[str, Any] = {"postId": post_id, "withMeta": "true"}
            browsing_level = self._gallery_browsing_level()
            if browsing_level is not None:
                params["browsingLevel"] = browsing_level
            elif self.args.gallery_nsfw != "Account":
                params["nsfw"] = self.args.gallery_nsfw

            # Replay the post from its first page after interruption. Its full
            # metadata is cached only once every page has been retrieved.
            first_url = self._image_api_url(**params)
            url = first_url
            seen_pages = set()
            result = []
            valid = True
            while url:
                cursors[post_id] = first_url
                if url in seen_pages:
                    raise RuntimeError(f"Carousel cursor loop: {post_id}")
                seen_pages.add(url)
                try:
                    page = await self._fetch_api_page(url)
                except ApiRateLimitPaused as error:
                    self._save_api_pause(mode_specific_info, error)
                    raise
                if page is None:
                    raise RuntimeError(f"Could not inspect carousel post {post_id}; download incomplete.")
                post_items = []
                invalid_post_items = 0
                for item in page.get("items", []):
                    if item.get("type") == "video":
                        continue
                    item_post_id = item.get("postId")
                    if item_post_id is not None and str(item_post_id) == post_id:
                        if mode_specific_info.get("_scope_versions") is not None:
                            ok, _ = item_matches_gallery_scope(
                                item, model_id=mode_specific_info.get("_scope_model"),
                                version_id=mode_specific_info.get("_scope_version"),
                                known_version_ids=mode_specific_info["_scope_versions"],
                                expected_post_id=post_id,
                            )
                            if not ok:
                                invalid_post_items += 1
                                continue
                        post_items.append(item)
                    else:
                        invalid_post_items += 1
                if invalid_post_items:
                    valid = False
                    self.skipped_reasons_summary["Invalid carousel postId"] = (
                        self.skipped_reasons_summary.get("Invalid carousel postId", 0) + invalid_post_items
                    )
                    self.logger.warning(
                        f"Skipped {invalid_post_items} item(s) with missing or mismatched postId while fetching carousel {post_id}."
                    )
                result.extend(post_items)
                url = self._next_gallery_page(url, page.get("metadata", {}))
            if store and scope and valid and result:
                store.remember_post(post_scope, post_id, result)
            if not valid or not result:
                invalid_posts.add(post_id)
            return result

        mode_specific_info.setdefault("_gallery_ids", {str(item["id"]) for item in gallery_items if item.get("id")})
        pending = [post_id for post_id in known_carousels if post_id not in completed_posts]
        # Metadata is fetched by one producer. Several posts can have active
        # downloads at once; the existing CDN semaphore still limits transfers.
        worker_count = max(1, min(32, getattr(self, "semaphore_limit", 5)))
        queue = asyncio.Queue(maxsize=worker_count * 2)
        completed_this_run = 0
        processed_count = len(set(known_carousels) & completed_posts)
        self._carousel_progress_state = (
            {"done": processed_count, "total": len(known_carousels), "started": stage_started} if pending and report_progress else None
        )

        async def produce():
            nonlocal extra_api_items
            max_new = getattr(self, "max_new_images", 0)
            max_tot = getattr(self, "max_images", 0)
            for post_id in pending:
                if mode_specific_info.get("_local_audit"):
                    if max_new and self._quota_count() >= max_new:
                        break
                    if max_tot and self.images_downloaded_count >= max_tot:
                        break
                post_items = await load_post(post_id)
                extra_api_items += len(post_items)
                await queue.put((post_id, post_items))
            for _ in range(worker_count):
                await queue.put(None)

        async def consume():
            nonlocal completed_this_run, processed_count
            max_new = getattr(self, "max_new_images", 0)
            max_tot = getattr(self, "max_images", 0)
            while True:
                entry = await queue.get()
                if entry is None:
                    return
                post_id, post_items = entry
                if mode_specific_info.get("_local_audit"):
                    if ((max_new and self._quota_count() >= max_new)
                            or (max_tot and self.images_downloaded_count >= max_tot)):
                        continue
                # Download failures are recorded per image. A failed post
                # remains retryable even if another worker finishes first.
                already_organized = False
                if mode_specific_info.get("_local_audit") and self.allow_redownload != 1 and post_id not in invalid_posts:
                    root = mode_specific_info.get("disk_scan_root")
                    known_ids = audit_known_ids.get(post_id, set())
                    if root and post_items and all(
                        item.get("id") and str(item["id"]) in known_ids
                        and (path := self._find_existing_image_path(str(item["id"]), root))
                        and os.path.isfile(path) for item in post_items
                    ):
                        already_organized = True
                if mode_specific_info.get("_scope_versions") is not None:
                    checked = []
                    for item in post_items:
                        ok, _ = item_matches_gallery_scope(
                            item, model_id=mode_specific_info.get("_scope_model"),
                            version_id=mode_specific_info.get("_scope_version"),
                            known_version_ids=mode_specific_info["_scope_versions"], expected_post_id=post_id,
                        )
                        if not ok:
                            invalid_posts.add(post_id)
                            continue
                        item = dict(item)
                        if context and ":" in context:
                            target_type, target_id = context.split(":", 1)
                            if target_type in ("model", "modelVersion") and target_id.isdigit():
                                item["_provenance"] = {
                                    "status": "gallery_verified", "source": "civitai_images_api_post",
                                    "target_type": target_type, "target_id": target_id,
                                    "post_id": post_id, "username": item.get("username"),
                                    "user_id": item.get("userId"), "model_version_ids": item.get("modelVersionIds"),
                                    "browsing_level": item.get("browsingLevel", item.get("nsfwLevel")),
                                }
                        checked.append(item)
                    post_items = checked
                if not already_organized:
                    await self._process_api_items(post_items, staging_dir,
                        dict(mode_specific_info, _carousel_completion=True), context)
                failed_ids = getattr(self, "_gallery_failed_image_ids", set())
                if post_id in invalid_posts or any(str(item.get("id")) in failed_ids for item in post_items):
                    mode_specific_info["_incomplete_carousel_post"] = post_id
                    mode_specific_info.setdefault("_incomplete_carousel_posts", set()).add(post_id)
                if post_id not in invalid_posts and not any(str(item.get("id")) in failed_ids for item in post_items):
                    completed_posts.add(post_id)
                    self._completed_carousel_posts.add(post_id)
                    cursors.pop(post_id, None)
                completed_this_run += 1
                processed_count += 1
                if self._carousel_progress_state:
                    self._carousel_progress_state["done"] = processed_count
                if report_progress:
                    self._report_stage_progress("carousels", processed_count, len(known_carousels), stage_started)
                if store and completed_this_run % 50 == 0:
                    self._save_gallery_checkpoint(mode_specific_info)

        if pending:
            tasks = [asyncio.create_task(produce())]
            tasks.extend(asyncio.create_task(consume()) for _ in range(worker_count))
            try:
                await asyncio.gather(*tasks)
            finally:
                for task in tasks:
                    if not task.done():
                        task.cancel()
                await asyncio.gather(*tasks, return_exceptions=True)
                self._carousel_progress_state = None
            if store:
                self._save_gallery_checkpoint(mode_specific_info)
        if report_progress:
            self._report_stage_progress("carousels", processed_count, len(known_carousels), stage_started, force=True)
        self.logger.info("Carousel check finished: %s posts, %s image metadata records inspected.",
                         processed_count, extra_api_items)
        return extra_api_items

    async def _move_legacy_model_previews(self, target_dir: str) -> None:
        """Move previews from the old misleading Карусель/Версия path out of Gallery folders."""
        legacy_root = os.path.join(target_dir, "Карусель")
        if not os.path.isdir(legacy_root):
            return
        moved = 0
        for rating_name in os.listdir(legacy_root):
            rating_dir = os.path.join(legacy_root, rating_name)
            if not os.path.isdir(rating_dir):
                continue
            for version_name in os.listdir(rating_dir):
                if not version_name.startswith("Версия "):
                    continue
                source_dir = os.path.join(rating_dir, version_name)
                destination_dir = os.path.join(target_dir, "Превью модели", rating_name, version_name)
                for current_root, _, filenames in os.walk(source_dir, topdown=False):
                    relative_root = os.path.relpath(current_root, source_dir)
                    final_root = destination_dir if relative_root == "." else os.path.join(destination_dir, relative_root)
                    os.makedirs(final_root, exist_ok=True)
                    for filename in filenames:
                        old_path = os.path.join(current_root, filename)
                        new_path = os.path.join(final_root, filename)
                        try:
                            image_id, extension = os.path.splitext(filename)
                            supported_image = image_id.isdigit() and extension.lower() in {".png", ".jpg", ".jpeg", ".webp", ".avif", ".gif"}
                            if supported_image:
                                existing_image = self._find_existing_image_path(image_id, target_dir)
                                if existing_image and os.path.normcase(os.path.abspath(existing_image)) != os.path.normcase(os.path.abspath(old_path)):
                                    if filecmp.cmp(old_path, existing_image, shallow=False):
                                        os.remove(old_path)
                                        old_stem = os.path.splitext(old_path)[0]
                                        existing_stem = os.path.splitext(existing_image)[0]
                                        for suffix in ("_meta.txt", "_no_meta.txt"):
                                            old_meta = old_stem + suffix
                                            existing_meta = existing_stem + suffix
                                            if os.path.isfile(old_meta):
                                                if os.path.exists(existing_meta):
                                                    os.remove(old_meta)
                                                else:
                                                    os.replace(old_meta, existing_meta)
                                        if self.db_conn:
                                            async with self.tracking_lock:
                                                cursor = self.db_conn.cursor()
                                                cursor.execute("UPDATE tracked_images SET path = ? WHERE path = ?", (existing_image, old_path))
                                                self.db_conn.commit()
                                        self._update_disk_image_indexes(image_id, old_path, existing_image)
                                        moved += 1
                                        continue
                            if os.path.exists(new_path):
                                if filecmp.cmp(old_path, new_path, shallow=False):
                                    os.remove(old_path)
                                else:
                                    self.logger.warning(f"Cannot move legacy preview {old_path}: destination already contains different data")
                                    continue
                            else:
                                os.replace(old_path, new_path)
                            if supported_image:
                                self._update_disk_image_indexes(image_id, old_path, new_path)
                                if self.db_conn:
                                    async with self.tracking_lock:
                                        cursor = self.db_conn.cursor()
                                        cursor.execute("UPDATE tracked_images SET path = ? WHERE path = ?", (new_path, old_path))
                                        self.db_conn.commit()
                            moved += 1
                        except OSError as error:
                            self.logger.warning(f"Could not move legacy model preview {old_path}: {error}")
                    try:
                        os.rmdir(current_root)
                    except OSError:
                        pass
                try:
                    os.rmdir(rating_dir)
                except OSError:
                    pass
        try:
            os.rmdir(legacy_root)
        except OSError:
            pass
        if moved:
            self.logger.info(f"Moved {moved} legacy model preview files into Превью модели.")

    async def _adopt_existing_image(self, item: Dict[str, Any], quality: str, context: Optional[str], target_dir: str, search_root: Optional[str] = None) -> bool:
        """Register a matching image in place; the Gallery organizer moves it later."""
        image_id = str(item.get("id") or "")
        search_root = search_root or target_dir
        source = self._find_existing_image_path(image_id, search_root)
        if not source:
            return False
        if not os.path.isfile(source):
            # A cached path can become stale while another operation moves a file.
            self._disk_image_indexes.pop(os.path.normcase(os.path.abspath(search_root)), None)
            source = self._find_existing_image_path(image_id, search_root)
            if not source:
                return False
        if not validate_image_file(Path(source))[0]:
            return False
        await self.mark_image_as_downloaded(
            image_id,
            source,
            quality,
            url=item.get("url"),
            context=context,
            provenance=item.get("_provenance"),
        )
        return True

    async def mark_image_as_downloaded(self, image_id: str, image_path: str, quality: str, tags: Optional[List[str]] = None, url: Optional[str] = None, checkpoint_name: Optional[str] = None, context: Optional[str] = None, provenance: Optional[Dict] = None) -> None:
        """Marks image as downloaded in DB (INSERT OR REPLACE image, DELETE/INSERT tags).

        Args:
            image_id: The image ID
            image_path: Path where the image was saved
            quality: Image quality (SD/HD)
            tags: Optional list of tags
            url: Optional source URL
            checkpoint_name: Optional model/checkpoint name
            context: Optional context string in format "type:identifier" (e.g., "username:Exorvious")
                     to prevent cross-contamination between different query types.
        """
        if not self.db_conn: return
        image_id_str = str(image_id)
        # Include context in key to prevent cross-contamination (Bug #47 fix)
        if context:
            image_key = f"{context}_{image_id_str}_{quality}"
        else:
            # Fallback for backwards compatibility
            image_key = f"{image_id_str}_{quality}"
        current_date = datetime.now().strftime("%Y-%m-%d - %H:%M")
        tags = tags or []
        unique_tags = sorted(list(set(t for t in tags if t))) # Ensure unique, non-empty

        # Issue #58: Extract target type and value from context
        target_type, target_value = None, None
        if context and ':' in context:
            parts = context.split(':', 1)
            target_type, target_value = parts[0], parts[1]

        async with self.tracking_lock: # Lock for the entire transaction
             cursor = self.db_conn.cursor()
             try:
                 # 1. Upsert main image data (Issue #58: Added target tracking)
                 cursor.execute('''
                     INSERT OR REPLACE INTO tracked_images
                     (image_key, image_id, quality, path, download_date, url, checkpoint_name, target_type, target_value)
                     VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                 ''', (image_key, image_id_str, quality, image_path, current_date, url, checkpoint_name, target_type, target_value))
                 if provenance and target_type in ("model", "modelVersion") and target_value:
                     cursor.execute(
                         "INSERT OR REPLACE INTO image_provenance VALUES (?, ?, ?, ?)",
                         (image_key, target_type, target_value, json.dumps(provenance, ensure_ascii=False)),
                     )
                 # 2. Delete existing tags for this image
                 cursor.execute('DELETE FROM image_tags WHERE image_key = ?', (image_key,))
                 # 3. Insert new tags if any
                 if unique_tags:
                      tag_insert_data = [(image_key, tag) for tag in unique_tags]
                      cursor.executemany('INSERT INTO image_tags (image_key, tag) VALUES (?, ?)', tag_insert_data)
                 # 4. Commit
                 self.db_conn.commit()
                 if getattr(self, "output_dir", None):
                     try:
                         content_index.relocate(self.db_conn, self.output_dir, quality, image_id_str, image_path)
                     except (sqlite3.Error, OSError, ValueError) as error:
                         self.logger.warning("Content index relocation failed: %s", error)
                 self.logger.debug(f"Marked downloaded (in DB): {image_id_str} ({quality}) -> {image_path} (Tags: {len(unique_tags)})")
             except sqlite3.Error as e:
                 self.logger.error(f"Database error marking image {image_key} as downloaded: {e}", exc_info=True)
                 try: self.db_conn.rollback()
                 except sqlite3.Error as rb_e: self.logger.error(f"Rollback failed: {rb_e}")

    def clear_target_history(self, target_type: str, target_value: str) -> int:
        """Issue #58: Clear all tracked images for a specific target.

        Args:
            target_type: Type of target ('username', 'model', 'tag', 'modelVersion')
            target_value: The actual username, model ID, tag name, or version ID

        Returns:
            Number of records deleted

        Example:
            downloader.clear_target_history('username', 'artist1')
        """
        if not self.db_conn:
            self.logger.warning("Cannot clear target history: No database connection")
            return 0

        try:
            cursor = self.db_conn.cursor()
            cursor.execute(
                "DELETE FROM tracked_images WHERE target_type = ? AND target_value = ?",
                (target_type, target_value)
            )
            count = cursor.rowcount
            self.db_conn.commit()
            self.logger.info(f"Cleared {count} tracked images for {target_type}={target_value}")
            return count
        except sqlite3.Error as e:
            self.logger.error(f"Error clearing target history for {target_type}={target_value}: {e}")
            try:
                self.db_conn.rollback()
            except sqlite3.Error:
                pass
            return 0

        # ===================================
        # --- Core Download/File Methods ---
        # ===================================
    @retry(
        stop=stop_after_dynamic_attempt(),
        wait=wait_retry_after_or_exponential(multiplier=1, max_wait=10),
        retry=retry_if_exception(should_retry_exception),
        before_sleep=before_sleep_log(retry_logger, logging.WARNING),
        retry_error_callback=download_failed_after_retry
    )
    async def download_image(self, image_api_item: Dict[str, Any], base_output_path: str) -> Tuple[bool, Optional[str], Optional[str]]:
        """Downloads a single image or video, detects extension, saves, with retries."""
        image_url = image_api_item.get('url')
        image_id = image_api_item.get('id')
        is_video = image_api_item.get('type') == 'video'
        # Basic validation
        if not image_url or not image_id: return False, None, "Missing URL or ID in API data"
        if not base_output_path or not os.path.isdir(base_output_path): return False, None, f"Invalid target directory '{base_output_path}'"

        # Prepare URL — videos already have original=true in their path, skip rewrite
        target_url = image_url
        if self.quality == 'HD' and not is_video:
             target_url = re.sub(r"width=\d{3,4}", "original=true", image_url)
             if target_url == image_url: target_url += ('&' if '?' in target_url else '?') + "original=true"
             self.logger.debug(f"HD URL: {target_url}")
        if not trusted_url(target_url, "cdn"):
            return False, None, "Untrusted CDN URL"
        final_image_path = None
        part_path = None

        try:
            async with self.cdn_concurrency.slot():
                if getattr(self, "_disk_write_error", None):
                    return False, None, self._disk_write_error
                client = await self._get_client()
                async with stream_civitai_media(client, target_url) as response:
                    if 400 <= response.status_code < 500 and response.status_code not in RETRYABLE_STATUS_CODES:
                        return False, None, f"HTTP Client Error {response.status_code} {response.reason_phrase}" # Not retryable
                    response.raise_for_status() # Raises for >=400. Retry logic catches 5xx.

                    # Extension Detection
                    try:
                        total_size = max(0, int(response.headers.get('content-length', 0)))
                    except (TypeError, ValueError):
                        total_size = 0
                    maximum = MAX_VIDEO_BYTES if is_video else MAX_IMAGE_BYTES
                    if total_size > maximum:
                        return False, None, "Response exceeds size limit"
                    content_type = response.headers.get("Content-Type", "").split(";")[0].strip().lower()
                    mapping = { "image/png": ".png", "image/jpeg": ".jpeg", "image/jpg": ".jpeg", "image/webp": ".webp", "image/avif": ".avif", "image/gif": ".gif", "video/mp4": ".mp4", "video/webm": ".webm" }
                    file_extension = mapping.get(content_type)
                    byte_iter = response.aiter_bytes()
                    first_chunks = []
                    header = b""
                    while len(header) < 16:
                        chunk = await anext(byte_iter, None)
                        if chunk is None:
                            break
                        first_chunks.append(chunk)
                        header += chunk
                    if not header: return False, None, "Downloaded empty file"
                    detected_extension = detect_extension(header)
                    if not is_video:
                        if detected_extension not in {".png", ".jpeg", ".webp", ".avif", ".gif"}:
                            return False, None, "Response is not a recognized image format"
                        if file_extension != detected_extension:
                            self.logger.warning(f"Image MIME/extension did not match bytes for image {image_id}; using detected {detected_extension}")
                        file_extension = detected_extension
                    elif file_extension is None:
                        file_extension = detected_extension
                    if file_extension is None:
                        # URL-based fallback for videos (e.g. URL ends with .mp4)
                        url_lower = target_url.lower().split('?')[0]
                        if url_lower.endswith('.mp4'): file_extension = '.mp4'
                        elif url_lower.endswith('.webm'): file_extension = '.webm'
                        elif is_video: file_extension = '.mp4'  # generic video fallback
                        else: file_extension = ".png" if self.quality == 'HD' else ".jpeg"

                    # Path Construction
                    filename_base = self._clean_path_component(str(image_id))
                    potential_final_path = os.path.join(base_output_path, filename_base + file_extension)
                    if len(potential_final_path) > self.max_path_length:
                        allowed_len = self.max_path_length - len(base_output_path) - 1
                        if allowed_len < 10: return False, None, "Path too long, cannot shorten"
                        shortened_filename = self._clean_path_component(filename_base + file_extension, max_length=allowed_len)
                        final_image_path = os.path.join(base_output_path, shortened_filename)
                    else: final_image_path = potential_final_path
                    final_dir = os.path.dirname(final_image_path)
                    if not final_dir: return False, None, "Invalid final path structure"

                    # Write to a same-volume temporary file, validate it, then expose it atomically.
                    progress_bar = tqdm(total=total_size, unit='B', unit_scale=True, desc=f"DL {os.path.basename(final_image_path)}", leave=False, dynamic_ncols=True)
                    downloaded_size = 0
                    try:
                        os.makedirs(final_dir, exist_ok=True)
                        if not hasattr(self, "_disk_budget"):
                            self._disk_budget = DiskBudget()
                        folder = Path(final_dir)
                        with self._disk_budget.allocation(folder, total_size):
                            with tempfile.NamedTemporaryFile(dir=folder, prefix=f".{filename_base}.",
                                                             suffix=".part", delete=False) as temporary:
                                part_path = temporary.name
                            async with aiofiles.open(part_path, "wb") as file:
                                next_space_check = 0
                                async def write_chunk(chunk):
                                    nonlocal downloaded_size, next_space_check
                                    if downloaded_size + len(chunk) > maximum:
                                        raise ValueError("Response exceeds size limit")
                                    if downloaded_size >= next_space_check:
                                        self._disk_budget.check_write(folder, len(chunk))
                                        next_space_check = downloaded_size + 8 * 1024 * 1024
                                    await file.write(chunk)
                                    progress_bar.update(len(chunk))
                                    downloaded_size += len(chunk)
                                for chunk in first_chunks:
                                    await write_chunk(chunk)
                                async for chunk in byte_iter:
                                    await write_chunk(chunk)
                    finally: progress_bar.close()

                    # Final Checks
                    if total_size != 0 and downloaded_size != total_size:
                         try: os.remove(part_path)
                         except OSError: pass
                         raise InvalidDownloadedImage("Incomplete download")
                    valid_image, validation_reason = (
                        validate_video_file(Path(part_path)) if is_video else validate_image_file(Path(part_path))
                    )
                    if not valid_image:
                         try: os.remove(part_path)
                         except OSError: pass
                         raise InvalidDownloadedImage(f"Image validation failed: {validation_reason}")
                    db = getattr(self, "db_conn", None)
                    root = getattr(self, "output_dir", None)
                    digest = None
                    if db and root and not is_video:
                        digest = await asyncio.to_thread(content_index.sha256_file, Path(part_path))
                        try:
                            matches = list(content_index.candidates(db, root, self.quality, digest, downloaded_size))
                            for candidate in matches:
                                if await asyncio.to_thread(content_index.sha256_file, candidate) != digest:
                                    continue
                                link = part_path + ".link"
                                linked = False
                                try:
                                    os.link(candidate, link)
                                    linked = True
                                    os.replace(link, part_path)
                                except OSError:
                                    if linked:
                                        Path(link).unlink(missing_ok=True)
                                break
                        except (sqlite3.Error, OSError) as error:
                            self.logger.warning("Content deduplication unavailable: %s", error)
                    os.replace(part_path, final_image_path)
                    if digest:
                        try:
                            content_index.record(db, root, self.quality, image_id, digest, downloaded_size, final_image_path)
                        except (sqlite3.Error, ValueError, OSError) as error:
                            self.logger.warning("Content index update failed: %s", error)
                    await self.cdn_concurrency.success()
                    self._report_cdn_stats()
                    self.logger.debug(f"Successfully downloaded: {final_image_path}")
                    return True, final_image_path, None

        # Exception Handling (Final/Non-Retryable)
        except UnsafeCdnRedirect as e:
            self.logger.warning("CDN redirect rejected: %s", e)
            return False, None, str(e)

        except InvalidDownloadedImage:
            raise

        except RetryError as e:
            reason = f"Max retries exceeded: {e}"
            self.logger.error(f"Download failed for {target_url} after retries: {e}")
            return False, None, reason

        except httpx.RequestError as e:
            if isinstance(e, RETRYABLE_EXCEPTIONS):
                await self.cdn_concurrency.failure()
                self._report_cdn_stats()
                raise
            reason = f"Network error: {e.__class__.__name__}"
            self.logger.error(f"Network error DL {target_url} (final): {e}")
            return False, None, reason

        except httpx.HTTPStatusError as e:
            if is_retryable_http_status(e):
                from core.api_rate_limiter import response_retry_seconds
                await self.cdn_concurrency.failure(response_retry_seconds(e.response))
                self._report_cdn_stats()
                raise
            reason = f"HTTP Error {e.response.status_code}"
            self.logger.error(f"HTTP error DL {target_url} (final): {e}")
            return False, None, reason

        except OSError as e:
            reason = ("Недостаточно места. Освободите место и продолжите загрузку."
                      if is_disk_full(e) else f"Ошибка записи: {e.__class__.__name__}")
            self._disk_write_error = reason
            self.logger.error(f"FS error DL/write {target_url}: {e}", exc_info=True)
            return False, None, reason

        except Exception as e:
            reason = f"Unexpected error: {e.__class__.__name__}"
            self.logger.critical(f"Unexpected error DL {target_url}: {e}", exc_info=True)

            return False, None, reason

        finally:
            if part_path and os.path.exists(part_path):
                try:
                    os.remove(part_path)
                except OSError:
                    pass
                      
    async def _write_meta_data(self, meta: Optional[Dict[str, Any]], base_output_path_no_ext: str, image_id: str, username: Optional[str], base_model: Optional[str] = None) -> Tuple[bool, Optional[str]]:
        """Writes metadata to a .txt file.

        Args:
            meta: Metadata dictionary extracted from API response
            base_output_path_no_ext: Base path for output file (without extension)
            image_id: Image ID
            username: Username associated with the image
            base_model: Optional baseModel from API (e.g., "Flux.1 D", "SDXL 1.0") to use
                        when Model field is missing in metadata (Bug #38 fix)
        """
        username = username or 'unknown_user'; meta = meta or {}
        content_lines = []; meta_filename_suffix = ""
        if not meta or all(str(v).strip() == '' for v in meta.values()):
             meta_filename_suffix = "_no_meta.txt"
             content_lines = ["No metadata available.", f"URL: {CIVITAI_WEB_URL}/images/{image_id}?username={username}"]
        else:
             meta_filename_suffix = "_meta.txt"
             # Bug #38 fix: Add Model field from baseModel if missing
             if base_model and 'Model' not in meta:
                 # Insert Model at the beginning for consistency with old metadata format
                 content_lines = [f"Model: {base_model}"]
                 content_lines.extend([f"{k}: {str(v) if v is not None else ''}" for k, v in meta.items()])
             else:
                 content_lines = [f"{k}: {str(v) if v is not None else ''}" for k, v in meta.items()]

        directory = os.path.dirname(base_output_path_no_ext)
        base_filename = os.path.basename(base_output_path_no_ext)
        meta_filename = base_filename + meta_filename_suffix
        try:
             max_fname_len = self.max_path_length - len(directory) - 1
             if max_fname_len < 10: raise ValueError("Base directory path too long")
             cleaned_meta_filename = self._clean_path_component(meta_filename, max_length=max_fname_len)
             output_path_final = os.path.join(directory, cleaned_meta_filename)
        except Exception as path_e:
             self.logger.error(f"Error constructing metadata path for {base_filename}: {path_e}"); return False, None

        try:
             if not directory: raise ValueError("Cannot determine directory")
             os.makedirs(directory, exist_ok=True)
             async with aiofiles.open(output_path_final, "w", encoding='utf-8') as f: await f.write("\n".join(content_lines)); await f.flush()
             self.logger.debug(f"Wrote metadata: {output_path_final}"); return True, output_path_final
        except (OSError, ValueError, Exception) as e:
             self.logger.error(f"Error writing metadata to {output_path_final}: {e}", exc_info=True); return False, None

    # --- API Fetching Method ---
    @retry(
        stop=stop_after_dynamic_api_attempt(),
        wait=wait_retry_after_or_exponential(multiplier=1, max_wait=10),
        retry=retry_if_exception(should_retry_exception),
        before_sleep=before_sleep_log(retry_logger, logging.WARNING),
        retry_error_callback=return_none_after_retry
    )
    async def _fetch_api_page(self, url: str) -> Optional[Dict[str, Any]]:
        """Fetches a single page from the Civitai images API, with retries."""
        client = await self._get_client(); self.logger.debug(f"Fetching API page: {url}")
        try:
            response = await self.api_limiter.get(client, url, headers=_optional_api_headers())

            # Handle non-retryable client errors (4xx)
            if 400 <= response.status_code < 500 and response.status_code not in RETRYABLE_STATUS_CODES:
                self.visited_api_urls.add(url)
                if response.status_code == 404: self.logger.warning(f"API request returned 404 Not Found for {url}"); return None
                else: self.logger.error(f"API Client Error {response.status_code} for {url} (No Retry)"); self.failed_urls.append(url); return None

            # --- Specific Handling for 500 Errors ---
            if response.status_code == 500:
                 try:
                     data = response.json()
                     # Check for specific error messages that indicate identifier not found
                     error_msg = data.get('error', '').lower()
                     message_msg = data.get('message', '').lower() # Some errors might be in 'message'
                     if 'user not found' in error_msg:
                          self.logger.warning(f"API reported 'User not found' for {url} (Status 500)")
                          self.visited_api_urls.add(url)
                          return data # <-- Return the data containing the error message
                     if 'model not found' in error_msg or 'model not found' in message_msg:
                          self.logger.warning(f"API reported 'Model not found' for {url} (Status 500)")
                          self.visited_api_urls.add(url)
                          return data # <-- Return data for model not found
                     if 'version not found' in error_msg or 'version not found' in message_msg:
                          self.logger.warning(f"API reported 'Version not found' for {url} (Status 500)")
                          self.visited_api_urls.add(url)
                          return data # <-- Return data for version not found

                     # If it's a 500 but not a known "not found" error, raise for retry
                     self.logger.warning(f"API returned generic 500 Server Error for {url}. Raising for potential retry.")
                     response.raise_for_status() # Raise the 500 error to trigger tenacity retry

                 except json.JSONDecodeError:
                      # If 500 response isn't valid JSON, raise for retry
                      self.logger.warning(f"API returned 500 with invalid JSON for {url}. Raising for potential retry.")
                      response.raise_for_status() # Raise the original 500 error

            # --- End Specific Handling for 500 ---

            # Raise for other retryable (5xx not handled above) or unexpected status codes
            response.raise_for_status()

            # Success (2xx)
            try:
                data = response.json()
                self.visited_api_urls.add(url)
                return data
            except json.JSONDecodeError as e: self.logger.error(f"JSON Decode Error {url} (Status {response.status_code}): {e}"); self.failed_urls.append(url); return None

        # --- Exception Handling (Final/Non-Retryable) ---
        except ApiRateLimitPaused:
            raise
        except RetryError as e:
            self.logger.error(f"API fetch failed after retries {url}: {e}")
            self.failed_urls.append(url)
            return None
        
        except httpx.RequestError as e:
            if isinstance(e, RETRYABLE_EXCEPTIONS):
                raise
            self.logger.error(f"Network error fetch {url} (final): {e}")
            self.failed_urls.append(url)
            return None
        
        except httpx.HTTPStatusError as e: # Catches final 5xx or non-retryable HTTP errors raised above
            if is_retryable_http_status(e):
                raise
            self.logger.error(f"HTTP error fetch {url} (final): Status {e.response.status_code}")
            self.failed_urls.append(url)
            return None
        
        except Exception as e:
            self.logger.critical(f"Unexpected error fetch {url}: {e}", exc_info=True)
            self.failed_urls.append(url)
            return None

    @retry(
        stop=stop_after_dynamic_api_attempt(),
        wait=wait_retry_after_or_exponential(multiplier=1, max_wait=10),
        retry=retry_if_exception(should_retry_exception),
        before_sleep=before_sleep_log(retry_logger, logging.WARNING),
        retry_error_callback=return_none_after_retry
    )
    async def _fetch_model_details(self, model_id: str) -> Optional[Dict[str, Any]]:
        """Fetches one model record so modelId can be resolved to modelVersionIds."""
        url = f"{MODELS_API_URL}/{quote(str(model_id), safe='')}"
        client = await self._get_client()
        try:
            response = await self.api_limiter.get(client, url, headers=_optional_api_headers())
            if 400 <= response.status_code < 500 and response.status_code not in RETRYABLE_STATUS_CODES:
                if response.status_code == 404:
                    self.logger.warning(f"Model not found: {model_id}")
                    return {"error": "model not found"}
                self.logger.error(f"Model details Client Error {response.status_code} for {url}")
                return None
            response.raise_for_status()
            return response.json()
        except ApiRateLimitPaused:
            raise
        except json.JSONDecodeError as e:
            self.logger.error(f"JSON Decode Error model details {url}: {e}")
            return None
        except httpx.HTTPStatusError as e:
            if is_retryable_http_status(e):
                raise
            self.logger.error(f"HTTP error model details {url}: Status {e.response.status_code}")
            return None
        except httpx.RequestError as e:
            if isinstance(e, RETRYABLE_EXCEPTIONS):
                raise
            self.logger.error(f"Network error model details {url}: {e}")
            return None

    async def _source_model_details(self, model_id):
        cache = self.__dict__.setdefault("_source_details_cache", {})
        if model_id not in cache:
            data = await self._fetch_model_details(model_id)
            if data and not data.get("error"):
                cache[model_id] = data
            return data
        return cache[model_id]

    async def _save_source_info(self, target_dir, identifier, kind):
        model_id = str(identifier) if kind == "model" else getattr(self.args, "source_model_id", None)
        version_id = str(identifier) if kind == "modelVersion" else None
        if not model_id and version_id:
            client = await self._get_client()
            response = await self.api_limiter.get(
                client, f"https://civitai.com/api/v1/model-versions/{version_id}", headers=_optional_api_headers())
            if response.status_code == 200:
                model_id = response.json().get("modelId")
        if not model_id or not str(model_id).isdigit():
            self.logger.warning("Could not resolve parent model for source information: %s", identifier)
            return
        model_id = str(model_id)
        data = await self._source_model_details(model_id) or {}
        version_name = next((v.get("name") for v in data.get("modelVersions", [])
                             if str(v.get("id")) == version_id), None) if version_id else None
        url = getattr(self.args, "source_url", None) or (
            f"https://civitai.com/models/{model_id}" +
            (f"?modelVersionId={version_id}" if version_id else ""))
        try:
            write_model_info(target_dir, model_id=model_id, source_url=url, model_name=data.get("name"),
                             version_id=version_id, version_name=version_name)
        except OSError:
            self.logger.warning("Could not write model information to %s", target_dir, exc_info=True)

    async def _get_model_versions(self, model_id: str) -> List[Tuple[int, str]]:
        """Returns modelVersionId and version name for a model ID."""
        data = await self._source_model_details(model_id)
        if not data:
            return []
        if 'error' in data:
            return []
        versions = []
        for version in data.get('modelVersions', []):
            version_id = version.get('id')
            if isinstance(version_id, int):
                versions.append((version_id, version.get('name') or f"version_{version_id}"))
        return versions
        
    # --- Mode Execution Logic ---
    async def _process_api_items(self, items: List[Dict[str, Any]], target_dir: str, mode_specific_info: Optional[Dict] = None, parent_result_key: Optional[str] = None, model_id: Optional[int] = None) -> None:
        """Processes image items: checks skip conditions, creates download tasks."""
        tasks = []; mode_specific_info = mode_specific_info or {}
        new_limit = 0 if mode_specific_info.get("_carousel_completion") else mode_specific_info.get("_new_limit", self.max_new_images)
        scheduled_per_model: Dict[int, int] = {}
        tag_to_check = mode_specific_info.get('tag_to_check'); disable_prompt_check = mode_specific_info.get('disable_prompt_check', False); current_tag = mode_specific_info.get('current_tag')
        # DEBUG: Log first item structure to understand API response (only if debug enabled)
        if self.logger.isEnabledFor(logging.DEBUG) and items and len(items) > 0:
            first_item = items[0]
            self.logger.debug(f"DEBUG - First item keys: {list(first_item.keys())}")
            raw_meta = first_item.get("meta")
            self.logger.debug(f"DEBUG - Raw meta field type: {type(raw_meta)}")
            extracted_meta = extract_image_meta(first_item)
            self.logger.debug(f"DEBUG - Extracted meta keys: {list(extracted_meta.keys()) if extracted_meta else 'None'}")
            if extracted_meta:
                prompt_preview = extracted_meta.get("prompt", "")[:100]
                self.logger.debug(f"DEBUG - Prompt preview: {prompt_preview}...")
        gallery_items = mode_specific_info.get("gallery_items")
        if gallery_items is not None:
            # Keep metadata for the whole API page, even when the download limit
            # stops scheduling partway through it. That lets the organizer know
            # that a downloaded image belongs to a multi-image post and use the
            # post's highest rating.
            existing_ids = mode_specific_info.get("_gallery_ids")
            if existing_ids is None:
                existing_ids = mode_specific_info["_gallery_ids"] = {str(item["id"]) for item in gallery_items}
            for item in items:
                image_id = str(item.get("id") or "")
                if not image_id or item.get("type") == "video" or image_id in existing_ids:
                    continue
                existing_ids.add(image_id)
                gallery_items.append({
                    "id": item.get("id"), "postId": item.get("postId"), "username": item.get("username"),
                    "browsingLevel": item.get("browsingLevel", item.get("nsfwLevel")), "url": item.get("url"),
                })
            store = mode_specific_info.get("_recovery_store")
            if store:
                store.remember_images(items, mode_specific_info.get("_cache_scope"))
        selected_carousel_post_ids = mode_specific_info.setdefault("selected_carousel_post_ids", set())
        new_limit_logged = False
        batch_success_before = self.new_images_downloaded_count
        batch_skipped_before = self._get_result_entry(parent_result_key, model_id).get('skipped_count', 0) if self._get_result_entry(parent_result_key, model_id) else 0
        tracked_ids = None
        if gallery_items is not None and self.allow_redownload == 2 and getattr(self, "db_conn", None):
            tracked_ids = await self._tracked_gallery_ids(items, self.quality, parent_result_key)
        for item in items:
            # Bug #52: Collect modelVersionIds for deep scan (only when enabled)
            if self.deep_scan and parent_result_key and parent_result_key.startswith('username:'):
                username_key = parent_result_key.split(':', 1)[1]
                for mvid in item.get('modelVersionIds', []):
                    self.discovered_model_version_ids.setdefault(username_key, set()).add(mvid)

            image_id = item.get('id');
            if not image_id: continue
            should_skip, skip_reason = False, None
            item_target_dir = target_dir
            # Skip videos if --no_videos flag is set
            if self.skip_videos and item.get('type') == 'video':
                skip_reason = "Video skipped (--no_videos)"; should_skip = True
            # Skip images when --videos_only flag is set
            if not should_skip and self.videos_only and item.get('type') != 'video':
                skip_reason = "Image skipped (--videos_only)"; should_skip = True
            result_entry = self._get_result_entry(parent_result_key, model_id)
            # Redownload Check
            already_tracked = False
            if self.allow_redownload == 2:
                if tracked_ids is not None:
                    already_tracked = str(image_id) in tracked_ids
                else:
                    already_tracked = await self.check_if_image_downloaded(str(image_id), self.quality, context=parent_result_key)
            if already_tracked:
                if item.get("_provenance"):
                    await self._adopt_existing_image(
                        item, self.quality, parent_result_key, item_target_dir,
                        search_root=mode_specific_info.get("disk_scan_root", target_dir),
                    )
                skip_reason = "Already tracked"; should_skip = True
                if current_tag: # Update tags in DB if needed? Requires SELECT+UPDATE - skip for now. Pass.
                    pass # Simpler: Don't update tags on skipped items via this path.
            # Apply local filters before reserving a slot in the new-download limit.
            filter_reason = self._filter_rejection_reason(item) if not should_skip else None
            if not should_skip and filter_reason:
                skip_reason = filter_reason
                should_skip = True
            if not should_skip and self.allow_redownload == 2:
                if await self._adopt_existing_image(
                    item,
                    self.quality,
                    parent_result_key,
                    item_target_dir,
                    search_root=mode_specific_info.get('disk_scan_root', target_dir),
                ):
                    skip_reason = "Already present on disk"
                    should_skip = True
            # Issue #8: Per-model limit check (tag search mode only)
            if not should_skip and self.max_per_model and self.mode == '3':  # Tag search mode
                if model_id is not None:
                    current_count = self.per_model_counts.get(model_id, 0) + scheduled_per_model.get(model_id, 0)
                    if current_count >= self.max_per_model:
                        skip_reason = f"Per-model limit reached (model {model_id})"; should_skip = True
                else:
                    model_version_ids = item.get('modelVersionIds', [])
                    # Check if any of the models for this image have reached their limit
                    for mv_id in model_version_ids:
                        current_count = self.per_model_counts.get(mv_id, 0) + scheduled_per_model.get(mv_id, 0)
                        if current_count >= self.max_per_model:
                            skip_reason = f"Per-model limit reached (model {mv_id})"; should_skip = True
                            break
            # Tag Prompt Check
            if not should_skip and tag_to_check and not disable_prompt_check:
                 meta = extract_image_meta(item)
                 prompt = meta.get("prompt", "").lower()
                 if not all(word in prompt for word in tag_to_check.lower().split("_") if word):
                     skip_reason = f"Prompt check failed: {tag_to_check}"; should_skip = True
            # Prevent duplicate API rows from scheduling concurrent downloads in this run.
            # Include target context and quality to match the persistent SQLite key.
            if not should_skip:
                image_key = f"{parent_result_key}_{image_id}_{self.quality}" if parent_result_key else f"{image_id}_{self.quality}"
                if image_key in self.scheduled_image_keys:
                    skip_reason = "Duplicate image ID in this run"; should_skip = True
            # The image limit is a soft boundary for a multi-image Gallery post:
            # once a post has an image within the limit, finish the other images
            # from that same post on this API page, even if that adds a few files.
            if not should_skip and new_limit and (self._quota_count() + len(tasks)) >= new_limit:
                post_id = item.get("postId")
                post_key = str(post_id) if post_id is not None else ""
                if post_key not in selected_carousel_post_ids:
                    if not new_limit_logged:
                        self.logger.info(
                            f"New-image limit ({new_limit}) reached; "
                            "finishing any carousel posts already selected from this API page."
                        )
                        new_limit_logged = True
                    continue
            # Preserve the upstream total-download limit as a hard limit.
            if not should_skip and self.max_images and (self.images_downloaded_count + len(tasks)) >= self.max_images:
                self.logger.info(f"Reached maximum image limit ({self.max_images}). Stopping download.")
                break
            # Update stats if skipped
            if should_skip:
                post_id = item.get("postId")
                if skip_reason in {"Already tracked", "Already present on disk"} and post_id is not None:
                    # Existing files count as a post already present in the run.
                    # If this is a carousel, its other frames may occur later.
                    selected_carousel_post_ids.add(str(post_id))
                    if getattr(self.args, "verify_existing_posts", False):
                        mode_specific_info.setdefault("started_carousel_post_ids", set()).add(str(post_id))
                if result_entry: result_entry['skipped_count'] += 1
                if skip_reason: self.skipped_reasons_summary[skip_reason] = self.skipped_reasons_summary.get(skip_reason, 0) + 1
                continue
            # Create Download Task if not skipped
            self.scheduled_image_keys.add(image_key)
            tasks.append(self._handle_single_download(item, item_target_dir, current_tag, parent_result_key, model_id,
                                                   bool(mode_specific_info.get("_carousel_completion"))))
            post_id = item.get("postId")
            if post_id is not None:
                selected_carousel_post_ids.add(str(post_id))
                mode_specific_info.setdefault("started_carousel_post_ids", set()).add(str(post_id))
            if self.max_per_model and self.mode == '3':
                if model_id is not None:
                    scheduled_per_model[model_id] = scheduled_per_model.get(model_id, 0) + 1
                else:
                    for mv_id in item.get('modelVersionIds', []):
                        scheduled_per_model[mv_id] = scheduled_per_model.get(mv_id, 0) + 1
        if tasks:
            if "_resume_path" in mode_specific_info and not getattr(self, "_carousel_progress_state", None):
                self._save_gallery_checkpoint(mode_specific_info)
            self.logger.info(f"Scheduled {len(tasks)} image downloads from this API page.")
            await asyncio.gather(*tasks) # Run downloads for this batch
        if getattr(self, "_disk_write_error", None):
            raise DiskSpaceError(self._disk_write_error)
        result_entry = self._get_result_entry(parent_result_key, model_id)
        success_delta = self.new_images_downloaded_count - batch_success_before
        skipped_delta = (result_entry.get('skipped_count', 0) if result_entry else 0) - batch_skipped_before
        self.logger.info(f"API page batch result: downloaded={success_delta}, skipped={skipped_delta}, scheduled={len(tasks)}")

    def _item_matches_filters(self, item: Dict[str, Any]) -> bool:
        return self._filter_rejection_reason(item) is None

    def _filter_rejection_reason(self, item: Dict[str, Any]) -> Optional[str]:
        """Apply local filters (author blacklist, browsing_levels, resolution, orientation, reactions, meta, prompt words)."""
        author_blocklist = getattr(self, "author_blocklist", None)
        if author_blocklist is not None:
            author_status = author_blocklist.check_item(item)
            if author_status == "match":
                return "Author blacklist"
            if author_status == "missing_author":
                return "Missing author"

        browsing_levels_raw = getattr(self.args, "browsing_levels", None)
        if browsing_levels_raw:
            allowed_level_mask = self._gallery_browsing_level() or 0
            if not allowed_level_mask:
                return "Rating"
            raw_level = item.get("browsingLevel", item.get("nsfwLevel"))
            level_map = {
                "none": 1, "pg": 1,
                "pg-13": 2, "pg13": 2, "soft": 2,
                "r": 4, "mature": 4,
                "x": 8,
                "xxx": 16,
            }
            if isinstance(raw_level, int):
                item_level = raw_level
            elif isinstance(raw_level, str):
                s = raw_level.strip().lower()
                item_level = int(s) if s.isdigit() else level_map.get(s)
            else:
                item_level = None
            if allowed_level_mask and (item_level is None or not (item_level & allowed_level_mask)):
                return "Rating"

        try:
            width = int(item.get("width") or 0)
        except (TypeError, ValueError):
            width = 0
        try:
            height = int(item.get("height") or 0)
        except (TypeError, ValueError):
            height = 0
        min_w = getattr(self.args, "min_width", 0) or 0
        min_h = getattr(self.args, "min_height", 0) or 0
        if min_w and width < min_w:
            return "Width"
        if min_h and height < min_h:
            return "Height"

        orientation = getattr(self.args, "orientation", "any") or "any"
        if orientation != "any":
            if width <= 0 or height <= 0:
                return "Orientation / missing dimensions"
            if orientation == "portrait" and not (height > width):
                return "Orientation"
            elif orientation == "landscape" and not (width > height):
                return "Orientation"
            elif orientation == "square" and abs(width - height) > max(width, height) * 0.05:
                return "Orientation"

        min_reactions = getattr(self.args, "min_reactions", 0) or 0
        if min_reactions > 0:
            stats = item.get("stats") or {}
            if not isinstance(stats, dict):
                stats = {}
            total_reactions = 0
            for key in ("likeCount", "heartCount", "laughCount", "cryCount"):
                try:
                    total_reactions += int(stats.get(key, 0) or 0)
                except (TypeError, ValueError):
                    continue
            if total_reactions < min_reactions:
                return "Reactions"

        require_meta = getattr(self.args, "require_meta", False)
        include_raw = getattr(self.args, "include_words", None) or ""
        exclude_raw = getattr(self.args, "exclude_words", None) or ""
        skip_prompt_blacklist = getattr(self.args, "skip_prompt_blacklist", False)
        gender_filter = getattr(self.args, "gender_filter", "any") or "any"
        if require_meta or include_raw.strip() or exclude_raw.strip() or skip_prompt_blacklist or gender_filter != "any":
            meta = extract_image_meta(item)
            if require_meta and (not meta or all(str(v).strip() == "" for v in meta.values())):
                return "Missing metadata"
            prompt_text = str(meta.get("prompt", "") or "")
            # Some metadata exporters append the negative prompt to the prompt text.
            # Never reject an image just because a forbidden word is listed as something to avoid.
            prompt_text = re.split(r"(?im)\bnegative\s+prompt\s*:", prompt_text, maxsplit=1)[0]
            prompt_lower = unicodedata.normalize("NFKC", prompt_text).casefold()
            if include_raw.strip():
                inc_words = [w.strip() for w in include_raw.split(",") if w.strip()]
                if inc_words and not all(_prompt_contains_any_term(prompt_lower, [word]) for word in inc_words):
                    return "Required prompt words"
            exclude_terms = [w.strip() for w in exclude_raw.split(",") if w.strip()]
            if exclude_terms and _prompt_contains_any_term(prompt_lower, exclude_terms):
                return "Excluded prompt words"
            # "male gaze" describes a viewpoint/style and often appears on female-only art.
            # Remove that idiom before checking character-gender markers; other explicit male
            # markers (for example "1boy" or "male focus") still reject the image.
            character_prompt = re.sub(r"(?<!\w)male[\W_]+gaze(?!\w)", " ", prompt_lower)
            if skip_prompt_blacklist and _prompt_contains_any_term(character_prompt, getattr(self, "prompt_blocklist", DEFAULT_PROMPT_BLOCKLIST)):
                return "Prompt blacklist"
            from core.prompt_filters import gender_state, gender_rejection
            if gender_rejection(gender_state(prompt_text), gender_filter, getattr(self.args, "strict_gender", False)):
                return "Gender prompt filter"

        return None

    def _quota_count(self):
        if getattr(getattr(self, "args", None), "separate_carousel_quota", False):
            return getattr(self, "primary_images_downloaded_count", 0)
        return self.new_images_downloaded_count

    async def _handle_single_download(self, item: Dict[str, Any], target_dir: str, current_tag: Optional[str] = None, parent_result_key: Optional[str] = None, model_id: Optional[int] = None, carousel_extra: bool = False) -> None:
        """Handles download, meta write, tracking, stats update for one item."""
        image_id = item.get('id'); 
        if not image_id: return
        result_entry = self._get_result_entry(parent_result_key, model_id)
        if not self._item_matches_filters(item):
            if result_entry: result_entry['skipped_count'] += 1
            return
        base_path_no_ext = os.path.join(target_dir, self._clean_path_component(str(image_id)))
        success, final_image_path, reason = await self.download_image(item, target_dir)
        if success and final_image_path:
             getattr(self, "_gallery_failed_image_ids", set()).discard(str(image_id))
             meta = extract_image_meta(item); username = item.get("username")
             # Bug #38 fix: Extract model name from civitaiResources or baseModel
             model_name_for_meta = None
             checkpoint_name = str(meta.get("Model", "")).strip() if meta and meta.get("Model") else None

             # Bug #42 fix: Detect and skip URN-format Model names (e.g., "urn_air_sdxl_checkpoint_civitai_101055@128078")
             # These are ComfyUI-style resource identifiers, not human-readable model names
             if checkpoint_name and checkpoint_name.lower().startswith("urn") and ("civitai" in checkpoint_name.lower() or "@" in checkpoint_name):
                 self.logger.debug(f"Model field contains URN format ({checkpoint_name[:50]}...), will extract from civitaiResources instead")
                 checkpoint_name = None  # Force extraction from civitaiResources

             # If no Model in meta (or was URN format), try to extract from civitaiResources
             if not checkpoint_name and meta:
                 civitai_resources = meta.get("civitaiResources", [])
                 if isinstance(civitai_resources, list):
                     # Look for checkpoint type resource
                     for resource in civitai_resources:
                         if isinstance(resource, dict) and resource.get("type") == "checkpoint":
                             model_name_for_meta = resource.get("modelVersionName")
                             checkpoint_name = model_name_for_meta
                             break

                 # Fallback to baseModel only if no checkpoint found in civitaiResources
                 if not model_name_for_meta:
                     base_model = item.get("baseModel")
                     if base_model:
                         model_name_for_meta = base_model
                         checkpoint_name = base_model
             if result_entry: result_entry['success_count'] += 1

             # Issue #8: Increment download counters
             self.images_downloaded_count += 1
             self.new_images_downloaded_count += 1
             if not carousel_extra:
                 self.primary_images_downloaded_count = getattr(self, "primary_images_downloaded_count", 0) + 1
                 if getattr(self.args, "separate_carousel_quota", False) and getattr(self.args, "gui_progress", False):
                     _emit_gui_event("primary-count", count=self.primary_images_downloaded_count)
             progress = getattr(self, "_carousel_progress_state", None)
             if progress:
                 self._report_stage_progress("carousels", progress["done"], progress["total"], progress["started"])
             if getattr(self.args, "gui_progress", False):
                 _emit_gui_event("download-count", count=self.new_images_downloaded_count)
             if self.mode == '3':  # Tag search mode - track per-model counts
                 if model_id is not None:
                     self.per_model_counts[model_id] = self.per_model_counts.get(model_id, 0) + 1
                 else:
                     model_version_ids = item.get('modelVersionIds', [])
                     for mv_id in model_version_ids:
                         self.per_model_counts[mv_id] = self.per_model_counts.get(mv_id, 0) + 1

             tags_to_mark = [current_tag] if current_tag else []
             await self.mark_image_as_downloaded(str(image_id), final_image_path, self.quality, tags=tags_to_mark, url=item.get('url'), checkpoint_name=checkpoint_name, context=parent_result_key, provenance=item.get('_provenance'))
             self._update_disk_image_indexes(str(image_id), None, final_image_path)
             if getattr(self.args, "gui_progress", False):
                 _emit_gui_event("file-detail", image_id=str(image_id), post_id=item.get("postId"),
                                 path=final_image_path, carousel_extra=bool(carousel_extra))
             if not getattr(self.args, "no_meta_files", False):
                 await self._write_meta_data(meta, base_path_no_ext, str(image_id), username, base_model=model_name_for_meta)
             if not meta or all(str(v).strip() == '' for v in meta.values()):
                 if result_entry: result_entry['no_meta_count'] += 1
        elif not success:
             if result_entry: result_entry['skipped_count'] += 1
             fail_reason = reason or "Download failed"
             getattr(self, "_gallery_failed_image_ids", set()).add(str(image_id))
             self._gallery_download_failures = getattr(self, "_gallery_download_failures", 0) + 1
             self.skipped_reasons_summary[fail_reason] = self.skipped_reasons_summary.get(fail_reason, 0) + 1
             self.logger.warning(f"Gallery image {image_id} was not saved: {fail_reason}")

    def _save_gallery_checkpoint(self, info, until=0):
        path = info.get("_resume_path")
        if not path:
            return
        indexed = bool(info.get("_recovery_store") and info.get("_cache_scope"))
        data = {
            "url": info["_resume_url"],
            "until": until,
            "selected": sorted(info.get("selected_carousel_post_ids", set())),
            "started": sorted(info.get("started_carousel_post_ids", set())),
            "completed": sorted(info.get("completed_carousel_posts", set())),
            "post_cursors": info.get("post_cursors", {}),
        }
        if indexed:
            data["gallery_index_version"] = 1
        else:
            data["gallery_items"] = info.get("gallery_items", [])
        os.makedirs(os.path.dirname(path), exist_ok=True)
        temporary = path + ".tmp"
        with open(temporary, "w", encoding="utf-8") as stream:
            json.dump(data, stream, ensure_ascii=False)
        os.replace(temporary, path)

    def _save_api_pause(self, info, error):
        self._save_gallery_checkpoint(info, time.time() + error.delay)

    def _gallery_checkpoint_key(self, initial_url):
        # Local filters are absent from the API URL and must also match on resume.
        names = ("orientation", "gender_filter", "strict_gender", "min_width", "min_height", "min_reactions",
                 "require_meta", "include_words", "exclude_words", "skip_prompt_blacklist")
        policy = {name: getattr(self.args, name, None) for name in names}
        payload = [initial_url, self.quality, policy, getattr(self, "prompt_blocklist", DEFAULT_PROMPT_BLOCKLIST)]
        authors = getattr(getattr(self, "author_blocklist", None), "authors", [])
        if authors:
            payload.append(sorted(authors))
        if getattr(self.args, "verify_existing_posts", False):
            payload.append("verify_existing_posts")
        return hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()[:20]

    async def _run_paginated_download(self, initial_url: str, target_dir: str, mode_specific_info: Optional[Dict] = None, parent_result_key: Optional[str] = None, model_id: Optional[int] = None, deep_scan_pass: Optional[str] = None, continuation_pass: Optional[str] = None) -> int:
        """Handles pagination and processing for an identifier, checking for 'Not Found' errors.

        Args:
            deep_scan_pass: If set, this is a continuation pass for deep scan (e.g., 'oldest', 'mvid:12345').
                           Skips redownload clearing, adjusts status handling, and skips sorting.
            continuation_pass: If set, this is a non-deep-scan continuation pass (for example one
                               model version inside a Model ID download).

        Returns:
            Number of API items encountered during this pagination pass.
        """
        info = mode_specific_info if mode_specific_info is not None else {}
        new_limit = info.get("_new_limit", self.max_new_images)
        url: Optional[str] = initial_url; page_count: int = 0; identifier_status: str = 'Pending'
        store, scope = info.get("_recovery_store"), info.get("_cache_scope")
        balanced = info.get("_balanced", False)
        balance_resume = info.get("_balance_resume", False)
        restart = getattr(self.args, "restart_scan", False) and not balance_resume
        if store and scope:
            checkpoint = os.path.join(target_dir, f".api-resume-{scope}.json")
            if (self.allow_redownload == 1 and not balance_resume) or restart or not os.path.isfile(checkpoint):
                store.reset_gallery(scope)
        if "gallery_items" in info and (self.allow_redownload != 1 or balanced):
            digest = self._gallery_checkpoint_key(initial_url)
            path = os.path.join(target_dir, f".api-resume-{digest}.json")
            info["_resume_path"] = path
            info.setdefault("_resume_paths", set()).add(path)
            if os.path.isfile(path) and not restart and (self.allow_redownload != 1 or balance_resume):
                with open(path, encoding="utf-8") as stream:
                    saved = json.load(stream)
                url = self._validate_next_page(saved["url"])
                if not url:
                    raise ValueError("Invalid saved API cursor")
                if saved.get("gallery_index_version") == 1 and store and scope:
                    info["gallery_items"][:] = store.gallery_images(scope)
                else:
                    info["gallery_items"][:] = saved.get("gallery_items", [])
                    if store and scope:
                        store.remember_images(info["gallery_items"], scope)
                info["selected_carousel_post_ids"] = set(saved.get("selected", []))
                info["started_carousel_post_ids"] = set(saved.get("started", []))
                info["completed_carousel_posts"] = set(saved.get("completed", []))
                info["post_cursors"] = saved.get("post_cursors", {})
                remaining = max(0, saved.get("until", 0) - time.time())
                self.api_limiter.paused_until = max(
                    self.api_limiter.paused_until, asyncio.get_running_loop().time() + remaining
                )
                self.logger.info("Resuming gallery from saved cursor (%s cached records)", len(info["gallery_items"]))
        seen_pages = set()
        identifier_reason: Optional[str] = None; identifier_api_items: int = 0
        result_entry = self._get_result_entry(parent_result_key, model_id)
        if not result_entry: self.logger.error(f"Result entry missing for {parent_result_key}/{model_id}"); return 0
        pass_label = deep_scan_pass or continuation_pass
        is_continuation_pass = pass_label is not None

        # Bug #50 enhancement: Print status message when starting to process an identifier
        identifier_display = parent_result_key if not model_id else f"{parent_result_key} -> model_{model_id}"
        if deep_scan_pass:
            print(f"\n{'-'*60}\nDeep scan pass [{deep_scan_pass}]: {identifier_display}\n{'-'*60}")
        elif continuation_pass:
            print(f"\n{'-'*60}\nPass [{continuation_pass}]: {identifier_display}\n{'-'*60}")
        else:
            print(f"\n{'='*60}\nStarting: {identifier_display}\n{'='*60}")

        # Issue #58: Clear target history if re-downloading (only on initial pass, not deep scan)
        if not balanced and not is_continuation_pass and self.allow_redownload == 1 and parent_result_key and ':' in parent_result_key:
            target_type, target_value = parent_result_key.split(':', 1)
            cleared_count = self.clear_target_history(target_type, target_value)
            if cleared_count > 0:
                print(f"Cleared {cleared_count} previous downloads for {target_type}: {target_value}")
                self.logger.info(f"Cleared {cleared_count} tracked images before re-downloading {parent_result_key}")

        while url:
             if url in seen_pages:
                 raise RuntimeError("API cursor loop detected")
             seen_pages.add(url)
             info["_resume_url"] = url
             # Save the page before fetching it. A crash during downloads replays
             # this page; the existing file/SQLite checks prevent duplicates.
             if "_resume_path" in info:
                 self._save_gallery_checkpoint(info)
             page_count += 1
             self.logger.info(f"Requesting API page {page_count} for {os.path.basename(target_dir)}{f' [{pass_label}]' if pass_label else ''}")
             try:
                 page_data = await self._fetch_api_page(url)
             except ApiRateLimitPaused as error:
                 self._save_api_pause(info, error)
                 raise

             # --- Add Check for Specific "Not Found" Errors on First Page ---
             if page_count == 1 and page_data and isinstance(page_data, dict):
                 error_msg = page_data.get('error', '').lower()
                 message_msg = page_data.get('message', '').lower()
                 not_found = False
                 if 'user not found' in error_msg:
                      identifier_reason = "User not found (API Error)"
                      not_found = True
                 elif 'model not found' in error_msg or 'model not found' in message_msg:
                      identifier_reason = "Model not found (API Error)"
                      not_found = True
                 elif 'version not found' in error_msg or 'version not found' in message_msg:
                       identifier_reason = "Model Version not found (API Error)"
                       not_found = True

                 if not_found:
                      self.logger.warning(f"Identifier not found for {parent_result_key}: {identifier_reason}")
                      if not is_continuation_pass:
                          identifier_status = 'Failed (Not Found)'
                          result_entry['status'] = identifier_status
                          result_entry['reason'] = identifier_reason
                          print(f"Error for '{parent_result_key}': {identifier_reason}. Please check the identifier.")
                      else:
                          self.logger.info(f"Continuation pass [{pass_label}]: Not found")
                      return 0 # Stop processing this pass
             # --- End "Not Found" Check ---

             if page_data is not None: # Process page if fetch succeeded and wasn't a "Not Found" error handled above
                 items = page_data.get('items', [])
                 metadata = page_data.get('metadata', {})
                 item_count = len(items); identifier_api_items += item_count
                 self.logger.info(f"Processing {item_count} items from page {page_count}")

                 if items:
                      if info.get("_scope_versions") is not None:
                          accepted = []
                          for item in items:
                              ok, reason = item_matches_gallery_scope(
                                  item, model_id=info.get("_scope_model"),
                                  version_id=info.get("_scope_version"),
                                  known_version_ids=info["_scope_versions"],
                              )
                              if ok:
                                  accepted.append(item)
                              else:
                                  self.skipped_reasons_summary[reason] = self.skipped_reasons_summary.get(reason, 0) + 1
                          items = accepted
                      if "gallery_items" in info and parent_result_key and info.get("_scope_versions") is not None:
                          items = [dict(item) for item in items]
                          target_type, _, target_value = parent_result_key.partition(":")
                          target_query = dict(parse_qsl(urlparse(initial_url).query))
                          target_param = "modelId" if target_type == "model" else "modelVersionId"
                          if (target_type in ("model", "modelVersion") and target_value.isdigit()
                                  and (target_query.get(target_param) == target_value or
                                       (target_type == "model" and info.get("_scope_model") == target_value
                                        and str(target_query.get("modelVersionId")) in
                                        {str(v) for v in info.get("_scope_versions", [])}))):
                              for item in items:
                                  item["_provenance"] = {
                                      "status": "gallery_verified", "source": "civitai_images_api",
                                      "target_type": target_type, "target_id": target_value,
                                      "post_id": item.get("postId"), "username": item.get("username"),
                                      "user_id": item.get("userId"), "model_version_ids": item.get("modelVersionIds"),
                                      "browsing_level": item.get("browsingLevel", item.get("nsfwLevel")),
                                  }
                      if identifier_status == 'Pending': identifier_status = 'Processing'
                      await self._process_api_items(items, target_dir, mode_specific_info, parent_result_key, model_id)

                      # Bug #50 enhancement: Print progress update after processing each page
                      current_downloads = result_entry.get('success_count', 0)
                      current_skipped = result_entry.get('skipped_count', 0)
                      display_pass_label = f" [{pass_label}]" if pass_label else ""
                      if getattr(self.args, "gui_progress", False):
                          _emit_gui_event(
                              "page-progress", page=page_count, downloaded=current_downloads,
                              skipped=current_skipped, api_items=identifier_api_items,
                          )
                      else:
                          print(f"[{identifier_display}{display_pass_label}] Page {page_count}: Downloaded {current_downloads} | Skipped {current_skipped} | API items processed: {identifier_api_items}")

                     # Issue #8: Check if image limit reached, stop pagination if so
                      if ((self.max_images and self.images_downloaded_count >= self.max_images)
                              or (new_limit and self._quota_count() >= new_limit)):
                          reached_limit = new_limit if new_limit and self._quota_count() >= new_limit else self.max_images
                          self.logger.info(f"Global image limit ({reached_limit}) reached. Stopping pagination.")
                          print(f"\nReached image limit of {reached_limit}. Stopping download.")
                          identifier_status = 'Completed (Limit Reached)'
                          info["_limit_reached"] = True
                          break  # Exit pagination loop

                 elif page_count == 1: # No items on the first page (and not a "Not Found" error)
                      identifier_status = 'Completed (No Items Found)'
                      self.logger.warning(f"No items found for {os.path.basename(target_dir)} (User/Model/Version may have no images).")
                      if not deep_scan_pass:
                          print(f"Info for '{parent_result_key}': Identifier found, but no images associated with it.")


                 url = self._next_gallery_page(url, metadata) if "gallery_items" in info else self._validate_next_page(metadata.get('nextPage'))
                 if not url: # No more pages
                      if identifier_status != 'Failed (Not Found)': # Avoid overwriting specific failure
                         if identifier_status == 'Processing': identifier_status = 'Completed'
                         elif identifier_status == 'Pending': identifier_status = 'Completed (No Items Found)'
                      self.logger.debug(f"No next page found for {os.path.basename(target_dir)}."); break
                 elif balanced and info.get("_page_budget") and page_count >= info["_page_budget"]:
                      # Yield even when a version contains many already-seen
                      # images. Resume at the next page on its next turn.
                      info["_resume_url"] = url
                      info["_limit_reached"] = True
                      self._save_gallery_checkpoint(info)
                      break
                 elif "gallery_items" not in info:
                      await asyncio.sleep(1)
             else: # Fetch failed or returned 404 etc.
                 fetch_fail_reason = f"Failed to fetch API page {page_count}"
                 if "gallery_items" in info:
                     raise RuntimeError(fetch_fail_reason)
                 if url in self.failed_urls: fetch_fail_reason += " (check logs for specific URL error)"
                 if page_count == 1: identifier_status = 'Failed'; identifier_reason = fetch_fail_reason
                 else: identifier_status = 'Failed (Incomplete pagination)'; identifier_reason = fetch_fail_reason
                 self.logger.warning(f"Stopping pagination for {os.path.basename(target_dir)}: {fetch_fail_reason}."); break

        # Update final status
        if is_continuation_pass:
            # For continuation passes, accumulate api_items without overwriting status
            result_entry['api_items'] = result_entry.get('api_items', 0) + identifier_api_items
            if model_id is not None and parent_result_key in self.run_results:
                self.run_results[parent_result_key]['api_items'] += identifier_api_items
        else:
            # Standard pass: set status and api_items directly
            if result_entry and identifier_status != 'Failed (Not Found)':
                result_entry['status'] = identifier_status
                if identifier_reason and not result_entry.get('reason'): result_entry['reason'] = identifier_reason
                result_entry['api_items'] = identifier_api_items
                if model_id is not None and parent_result_key in self.run_results:
                    self.run_results[parent_result_key]['api_items'] += identifier_api_items

        # Sorting (skip for deep scan passes - sorting happens once at the end)
        if not is_continuation_pass and not self.disable_sorting and identifier_status.startswith('Completed'):
            self.logger.info(f"Running sorting for: {target_dir}"); await self._sort_images_by_model_name(target_dir)

        # Bug #50 enhancement: Print completion message with summary
        total_downloads = result_entry.get('success_count', 0)
        total_skipped = result_entry.get('skipped_count', 0)
        total_api_items = result_entry.get('api_items', 0)
        if deep_scan_pass:
            print(f"{'-'*60}\nDeep scan pass [{deep_scan_pass}] done: +{identifier_api_items} API items | Total: {total_downloads} downloaded, {total_skipped} skipped\n{'-'*60}")
        elif continuation_pass:
            print(f"{'-'*60}\nPass [{continuation_pass}] done: +{identifier_api_items} API items | Total: {total_downloads} downloaded, {total_skipped} skipped\n{'-'*60}")
        else:
            heading = "Completed" if identifier_status.startswith("Completed") else "Incomplete"
            print(f"\n{'='*60}\n{heading}: {identifier_display}")
            print(f"Status: {identifier_status}")
            print(f"Downloaded: {total_downloads} | Skipped: {total_skipped} | API items: {total_api_items}")
            print(f"{'='*60}\n")

        return identifier_api_items

    async def _recover_incoming(self, staging_dir, target_dir, store, context):
        """Organize completed staged images; leave partial and unidentified files intact."""
        extensions = {".png", ".jpg", ".jpeg", ".webp", ".avif", ".gif"}
        ids = []
        for entry in os.scandir(staging_dir):
            stem, ext = os.path.splitext(entry.name)
            if entry.is_file() and stem.isdigit() and ext.lower() in extensions:
                valid, reason = validate_image_file(Path(entry.path))
                if valid:
                    ids.append(stem)
                else:
                    self.logger.warning("Leaving invalid staged file %s untouched: %s", entry.path, reason)
        ids = list(dict.fromkeys(ids))
        if not ids:
            return
        # Older runs already recorded gallery metadata in their checkpoints.
        # Import it locally before recovery; one API request per orphan can
        # otherwise stall startup for hours on a large staging folder.
        for name in os.listdir(staging_dir):
            if not (name.startswith(".api-resume-") and name.endswith(".json")):
                continue
            try:
                with open(os.path.join(staging_dir, name), encoding="utf-8") as stream:
                    checkpoint = json.load(stream)
                records = checkpoint.get("gallery_items", [])
                if isinstance(records, list):
                    store.remember_images(item for item in records if isinstance(item, dict))
            except (OSError, ValueError, TypeError):
                self.logger.warning("Could not import recovery checkpoint %s", name, exc_info=True)
        items = []
        missing = []
        for image_id in ids:
            item = store.image(image_id)
            if item:
                items.append(item)
            else:
                missing.append(image_id)
        # Unknown files are matched against ordinary gallery pages as the
        # download resumes. Do not issue thousands of individual API lookups.
        if items:
            self.logger.info("Recovering %s completed images from .incoming", len(items))
            # Include known siblings so a partially staged carousel retains
            # its grouping and highest known rating.
            organized = {str(item["id"]): item for item in items}
            for post_id in {str(item["postId"]) for item in items if item.get("postId") is not None}:
                for sibling in store.post_images(post_id):
                    organized.setdefault(str(sibling["id"]), sibling)
            await self._organize_model_gallery(target_dir, list(organized.values()), context)
        if missing:
            self.logger.info(
                "Keeping %s unidentified images in .incoming until matching gallery metadata is found.", len(missing)
            )

    def _mark_gallery_limit_reached(self, result_key):
        entry = self.run_results.get(result_key)
        if entry is not None:
            entry.update(status="Completed (Limit Reached)", reason="New-image limit reached during local post audit.")

    @staticmethod
    def _local_repair_image_ids(target):
        return {os.path.splitext(name)[0] for directory, _, files in os.walk(target)
                     for name in files if os.path.splitext(name)[1].lower() in
                     (".png", ".jpg", ".jpeg", ".webp", ".avif", ".gif")
                     and os.path.splitext(name)[0].isdigit()}

    def _shared_repair_metadata(self, targets):
        """Reuse globally unique image IDs already indexed in other model folders."""
        needed = set()
        def report(phase, number):
            if getattr(self.args, "gui_progress", False):
                _emit_gui_event("repair-prepare", phase=phase, done=number, total=len(targets))
        for number, target in enumerate(targets, 1):
            report("files", number - 1)
            needed.update(self._local_repair_image_ids(target))
        shared = {}
        for number, target in enumerate(targets, 1):
            report("indexes", number - 1)
            index = os.path.join(target, ".gallery-recovery.sqlite3")
            if not os.path.isfile(index):
                continue
            try:
                uri = Path(index).resolve().as_uri() + "?mode=ro"
                connection = sqlite3.connect(uri, uri=True, timeout=10)
                try:
                    for image_id, payload in connection.execute("SELECT image_id, payload FROM images WHERE post_id IS NOT NULL"):
                        if image_id in needed and image_id not in shared:
                            shared[image_id] = json.loads(payload)
                finally:
                    connection.close()
            except (sqlite3.Error, ValueError):
                self.logger.warning("Could not read shared image metadata from %s", index, exc_info=True)
        report("indexes", len(targets))
        return shared

    async def _index_legacy_repair_folder(self, target, query):
        """Find post IDs for legacy files using gallery metadata only."""
        image_ids = self._local_repair_image_ids(target)
        total_images = len(image_ids)
        if not image_ids:
            return True
        store = GalleryRecoveryStore(target)
        try:
            indexed = {str(row[0]) for row in store.connection.execute("SELECT image_id FROM images WHERE post_id IS NOT NULL")}
            image_ids -= indexed
            shared = getattr(self, "_repair_shared_metadata", {})
            reused = [shared[image_id] for image_id in image_ids if image_id in shared]
            if reused:
                store.remember_images(reused)
                image_ids.difference_update(str(item["id"]) for item in reused)
                self.logger.info("Reused %s indexed image records for %s", len(reused), target)
            index_started = time.monotonic()
            initial_matched = total_images - len(image_ids)
            def report_index(pages):
                if getattr(self.args, "gui_progress", False):
                    _emit_gui_event("repair-index", matched=total_images - len(image_ids),
                                    total=total_images, pages=pages, initial_matched=initial_matched,
                                    elapsed=time.monotonic() - index_started)
                if pages and pages % 50 == 0:
                    self.logger.info("Legacy index %s: %s pages, %s/%s local images matched.",
                                     target, pages, total_images - len(image_ids), total_images)
            unmatched_raw = store.state("legacy_unmatched_ids")
            if unmatched_raw:
                try:
                    image_ids -= {str(x) for x in json.loads(unmatched_raw)}
                except (ValueError, TypeError):
                    pass
            pages = 0
            report_index(pages)
            if not image_ids:
                store.save_state("legacy_next_url", None)
                store.save_state("legacy_index_pending", None)
                return True
            params = dict(query, sort="Oldest", period="AllTime", type="image", withMeta="false", browsingLevel=31)
            first_url = self._image_api_url(**params)
            saved_url = store.state("legacy_next_url")
            url = first_url
            if saved_url and self._validate_next_page(saved_url):
                parsed = urlparse(saved_url)
                saved_params = dict(parse_qsl(parsed.query))
                expected = dict(parse_qsl(urlparse(first_url).query))
                if parsed.path == urlparse(first_url).path and all(
                    saved_params.get(key) == value for key, value in expected.items()
                ):
                    url = saved_url
            store.save_state("legacy_index_pending", "1")
            seen = set()
            dry_pages = 0
            max_dry_pages = 50
            while url:
                if url in seen:
                    raise RuntimeError("Legacy gallery cursor loop")
                seen.add(url)
                page = await self._fetch_api_page(url)
                if page is None:
                    raise RuntimeError("Could not index legacy gallery page")
                matches = [item for item in page.get("items", [])
                           if str(item.get("id")) in image_ids and item.get("postId") is not None]
                image_ids.difference_update(str(item["id"]) for item in matches)
                if matches:
                    dry_pages = 0
                else:
                    dry_pages += 1
                pages += 1
                next_url = self._next_gallery_page(url, page.get("metadata", {}))
                # Commit matched records and the cursor together. Empty pages
                # need only a periodic checkpoint; replaying them is harmless.
                if matches or pages % 10 == 0 or not next_url:
                    store.remember_images(matches, legacy_checkpoint=next_url)
                shared.update({str(item["id"]): item for item in matches})
                report_index(pages)
                if not image_ids:
                    store.save_state("legacy_next_url", None)
                    store.save_state("legacy_index_pending", None)
                    return True
                if next_url and dry_pages >= max_dry_pages:
                    self.logger.info(
                        "Legacy index %s: stopping after %s consecutive pages with no new local matches (%s unmatched remain).",
                        target, dry_pages, len(image_ids),
                    )
                    break
                url = next_url
            missing = len(image_ids)
            if missing:
                self.logger.warning("Legacy folder %s: %s files could not be matched to published posts.", target, missing)
                existing_unmatched = set()
                if unmatched_raw:
                    try:
                        existing_unmatched = {str(x) for x in json.loads(unmatched_raw)}
                    except (ValueError, TypeError):
                        existing_unmatched = set()
                store.save_state("legacy_unmatched_ids", json.dumps(sorted(existing_unmatched | image_ids)))
            store.save_state("legacy_next_url", None)
            store.save_state("legacy_index_pending", None)
            return True
        finally:
            store.close()

    async def repair_downloads(self):
        """Repair local posts; legacy folders may require a metadata-only gallery scan."""
        root = self.output_dir
        if not os.path.isdir(root):
            raise ValueError(f"Downloads directory does not exist: {root}")
        targets = []
        unindexed = []
        for directory, children, files in os.walk(root):
            children[:] = [name for name in children if name not in (".incoming", "Карусель")]
            if ".gallery-recovery.sqlite3" in files:
                targets.append(directory)
                children[:] = []
            elif os.path.basename(os.path.dirname(directory)) in ("Model_ID_Search", "Model_Version_ID_Search"):
                unindexed.append(directory)
                children[:] = []
        targets.extend(unindexed)
        self.logger.info("Carousel repair: %s folders under %s (%s need metadata indexing)", len(targets), root, len(unindexed))
        failures = 0
        try:
            self._repair_shared_metadata = self._shared_repair_metadata(targets)
            for number, target in enumerate(sorted(targets), 1):
                name = os.path.basename(target)
                match = re.search(r"\[(\d+)\]$", name)
                plain_model = re.fullmatch(r"model_(\d+)", name, re.IGNORECASE)
                is_version = os.path.basename(os.path.dirname(target)) == "Model_Version_ID_Search"
                version_match = re.search(r"(?:\[(\d+)\]|modelVersion_(\d+))$", name, re.IGNORECASE) if is_version else None
                if version_match:
                    version_id = next(value for value in version_match.groups() if value)
                    context = "modelVersion:" + version_id
                elif match:
                    context = "model:" + match.group(1)
                elif plain_model:
                    context = "model:" + plain_model.group(1)
                else:
                    version = re.fullmatch(r"modelVersion_(\d+)", name, re.IGNORECASE)
                    context = ("modelVersion:" + version.group(1) if version else
                               "repair:" + hashlib.sha256(os.path.normcase(target).encode()).hexdigest()[:16])
                self.logger.info("Carousel repair folder %s/%s: %s", number, len(targets), target)
                self.run_results.setdefault(context, {
                    "success_count": 0, "skipped_count": 0, "no_meta_count": 0,
                    "api_items": 0, "status": "Processing", "reason": None, "sub_details": {},
                })
                _emit_gui_event("repair-folder", done=number, total=len(targets), folder=target)
                try:
                    index = os.path.join(target, ".gallery-recovery.sqlite3")
                    pending = False
                    if os.path.isfile(index):
                        store = GalleryRecoveryStore(target)
                        try:
                            pending = bool(store.state("legacy_index_pending"))
                            indexed_ids = {str(row[0]) for row in store.connection.execute(
                                "SELECT image_id FROM images WHERE post_id IS NOT NULL")}
                            unmatched_raw = store.state("legacy_unmatched_ids")
                            if unmatched_raw:
                                try:
                                    indexed_ids.update(str(x) for x in json.loads(unmatched_raw))
                                except (ValueError, TypeError):
                                    pass
                            pending = pending or bool(self._local_repair_image_ids(target) - indexed_ids)
                            if getattr(self.args, "repair_post_ids", None):
                                pending = False
                        finally:
                            store.close()
                    if not os.path.isfile(index) or pending:
                        if version_match:
                            query = {"modelVersionId": version_id}
                        elif match and not is_version:
                            query = {"modelId": match.group(1)}
                        elif plain_model and not is_version:
                            query = {"modelId": plain_model.group(1)}
                        else:
                            self.logger.warning("Cannot resolve model ID for legacy folder %s", target)
                            failures += 1
                            if os.path.isfile(index):
                                await self._verify_local_gallery_posts(target, context)
                            continue
                        self.logger.info("Indexing legacy files using gallery metadata: %s", target)
                        if not await self._index_legacy_repair_folder(target, query):
                            failures += 1
                    self.run_results.setdefault(context, {
                        "success_count": 0, "skipped_count": 0, "no_meta_count": 0,
                        "api_items": 0, "status": "Processing", "reason": None, "sub_details": {},
                    })
                    await self._verify_local_gallery_posts(target, context)
                    if os.path.normcase(os.path.abspath(target)) not in getattr(self, "_incomplete_audit_targets", set()):
                        self.run_results[context]["status"] = "Completed"
                    if os.path.normcase(os.path.abspath(target)) in getattr(self, "_incomplete_audit_targets", set()):
                        self.logger.warning("Carousel repair incomplete for %s; rerun to retry failed posts.", target)
                        failures += 1
                except ApiRateLimitPaused:
                    self.logger.warning("Carousel repair paused by API rate limit; rerun to resume.")
                    return False
                except Exception:
                    failures += 1
                    self.logger.exception("Carousel repair failed for %s; continuing.", target)
            self.logger.info("Carousel repair finished: %s indexed folders, %s without index, %s failures, %s new images.",
                             len(targets), len(unindexed), failures, self.new_images_downloaded_count)
            return failures == 0
        finally:
            if self._client and not self._client.is_closed:
                await self._client.aclose()
            if self.db_conn:
                self.db_conn.close()

    def _local_audit_scope(self, context):
        return self._gallery_checkpoint_key(
            "local-post-audit:" + str(context) + ":levels=" + str(self._gallery_browsing_level())
            + ":nsfw=" + str(getattr(self.args, "gallery_nsfw", "Account"))
        )

    async def _verify_local_gallery_posts(self, target_dir, context):
        """Audit indexed local posts before the normal gallery cursor or quotas."""
        if not getattr(self.args, "verify_existing_posts", False) or self.allow_redownload == 1:
            return 0
        audited = getattr(self, "_audited_targets", set())
        target_key = os.path.normcase(os.path.abspath(target_dir))
        if target_key in audited:
            return 0
        os.makedirs(target_dir, exist_ok=True)
        staging = os.path.join(target_dir, ".incoming")
        os.makedirs(staging, exist_ok=True)
        store = GalleryRecoveryStore(target_dir)
        organized = {}
        before = self.new_images_downloaded_count
        audit_scope = None
        last_completed = None
        audit_finished = False
        cursor_blocked = False
        try:
            selected_ids = {x.strip() for x in (getattr(self.args, "repair_post_ids", "") or "").split(",") if x.strip()}
            if not selected_ids:
                await self._recover_incoming(staging, target_dir, store, context)
            groups = store.indexed_posts()
            local = {}
            for post_id, items in groups.items():
                if selected_ids and str(post_id) not in selected_ids:
                    continue
                present = [item for item in items if self._find_existing_image_path(str(item["id"]), target_dir)]
                if present:
                    local[post_id] = present
            self.logger.info("Checking %s locally indexed posts before gallery download.", len(local))
            scope = self._local_audit_scope(context)
            if selected_ids:
                scope += ":selected=" + ",".join(sorted(selected_ids))
            audit_scope = scope
            position = store.audit_position(scope)
            ordered = sorted(local.items(), key=lambda pair: pair[0])
            remaining = [(post_id, items) for post_id, items in ordered if position is None or post_id > position]
            last_completed = position
            if position:
                self.logger.info("Resuming local post audit after post %s (%s remaining).", position, len(remaining))
            audit_started = time.monotonic()
            self._report_stage_progress("carousels", len(local) - len(remaining), len(local), audit_started, force=True)
            idx = 0
            completed_before = len(local) - len(remaining)
            while idx < len(remaining):
                if self.max_new_images and self._quota_count() >= self.max_new_images:
                    self.logger.info("Local post audit paused at the new-image limit; rerun to continue.")
                    break
                if self.max_images and self.images_downloaded_count >= self.max_images:
                    break
                batch_limit = 20
                if self.max_new_images:
                    rem_new = max(1, self.max_new_images - self._quota_count())
                    batch_limit = min(batch_limit, max(1, rem_new // 4))
                if self.max_images:
                    rem_total = max(1, self.max_images - self.images_downloaded_count)
                    batch_limit = min(batch_limit, max(1, rem_total // 4))
                batch = remaining[idx:idx + batch_limit]
                idx += len(batch)
                batch_post_ids = [pid for pid, _ in batch]
                frames = [item for _, items in batch for item in items]
                info = {
                    "disk_scan_root": target_dir,
                    "gallery_items": frames,
                    "selected_carousel_post_ids": set(batch_post_ids),
                    "started_carousel_post_ids": set(batch_post_ids),
                    "_recovery_store": store,
                    "_cache_scope": scope,
                    "_local_audit": True,
                }
                try:
                    await self._complete_known_gallery_carousels(staging, frames, info, context)
                finally:
                    organized.update({str(item["id"]): item for item in frames})
                    batch_completed = info.get("completed_carousel_posts", set())
                    incomplete_posts = info.get("_incomplete_carousel_posts", set())
                    if info.get("_incomplete_carousel_post"):
                        incomplete_posts = set(incomplete_posts) | {info["_incomplete_carousel_post"]}
                    limit_reached_now = (
                        (self.max_new_images and self._quota_count() >= self.max_new_images)
                        or (self.max_images and self.images_downloaded_count >= self.max_images)
                    )
                    for pid in batch_post_ids:
                        if pid in incomplete_posts:
                            cursor_blocked = True
                            break
                        if pid not in batch_completed:
                            if not limit_reached_now:
                                cursor_blocked = True
                            break
                        if not cursor_blocked:
                            last_completed = pid
                    if incomplete_posts:
                        cursor_blocked = True
                number = completed_before + idx
                self._report_stage_progress("carousels", number, len(local), audit_started)
                if number % 50 < len(batch) or number == len(local):
                    self.logger.info("Local post audit: %s/%s checked.", number, len(local))
            else:
                audit_finished = not cursor_blocked
            if cursor_blocked:
                incomplete = getattr(self, "_incomplete_audit_targets", set())
                incomplete.add(target_key)
                self._incomplete_audit_targets = incomplete
            audited.add(target_key)
            self._audited_targets = audited
        finally:
            try:
                if organized:
                    await self._organize_model_gallery(target_dir, list(organized.values()), context)
                # Commit the checkpoint only after the files have been organized.
                if audit_scope:
                    store.save_audit_position(audit_scope, None if audit_finished else last_completed)
            finally:
                store.close()
        return self.new_images_downloaded_count - before

    def _write_model_info_txt(
        self,
        target_dir: str,
        *,
        model_id: Optional[Any] = None,
        model_version_id: Optional[Any] = None,
        title: Optional[str] = None,
        url: Optional[str] = None,
    ) -> None:
        """Write a human-readable model_info.txt with full title and Civitai URL."""
        if not target_dir:
            return
        os.makedirs(target_dir, exist_ok=True)
        info_path = os.path.join(target_dir, "model_info.txt")
        if os.path.isfile(info_path):
            return
        resolved_title = (title or "").strip() or os.path.basename(os.path.abspath(target_dir))
        resolved_url = (url or "").strip()
        if not resolved_url:
            if model_id and model_version_id:
                resolved_url = f"https://civitai.com/models/{model_id}?modelVersionId={model_version_id}"
            elif model_id:
                resolved_url = f"https://civitai.com/models/{model_id}"
            elif model_version_id:
                resolved_url = f"https://civitai.com/model-versions/{model_version_id}"
        lines = [f"Название: {resolved_title}"]
        if resolved_url:
            lines.append(f"Ссылка: {resolved_url}")
        if model_id:
            lines.append(f"Model ID: {model_id}")
        if model_version_id:
            lines.append(f"Version ID: {model_version_id}")
        try:
            tmp_path = info_path + ".tmp"
            with open(tmp_path, "w", encoding="utf-8") as stream:
                stream.write("\n".join(lines) + "\n")
            os.replace(tmp_path, info_path)
        except OSError as exc:
            self.logger.warning("Could not write model_info.txt in %s: %s", target_dir, exc)

    async def _run_model_version_gallery_download(
        self, url: str, target_dir: str, mode_specific_info: Optional[Dict[str, Any]],
        parent_result_key: str, model_version_id: Optional[int],
    ) -> int:
        if getattr(self.args, "preview_filters", False):
            return await self._preview_gallery_filters(url, parent_result_key)
        os.makedirs(target_dir, exist_ok=True)
        if model_version_id is not None and not (mode_specific_info or {}).get("_balanced"):
            self._write_model_info_txt(target_dir, model_version_id=model_version_id)
        audit_count = 0
        if model_version_id is not None and not (mode_specific_info or {}).get("_balanced"):
            audit_count = await self._verify_local_gallery_posts(target_dir, parent_result_key)
            if getattr(self.args, "complete_existing_only", False):
                return audit_count
            if audit_count and self.max_new_images and self._quota_count() >= self.max_new_images:
                self._mark_gallery_limit_reached(parent_result_key)
                return audit_count
        store = GalleryRecoveryStore(target_dir)
        try:
            return audit_count + await self._run_model_version_gallery_download_with_store(
                url, target_dir, mode_specific_info, parent_result_key, model_version_id, store
            )
        finally:
            store.close()

    async def _run_model_version_gallery_download_with_store(
        self,
        url: str,
        target_dir: str,
        mode_specific_info: Optional[Dict[str, Any]],
        parent_result_key: str,
        model_version_id: Optional[int],
        store: GalleryRecoveryStore,
    ) -> int:
        info = dict(mode_specific_info or {})
        if model_version_id is not None and "_scope_versions" not in info:
            info["_scope_version"] = model_version_id
            info["_scope_versions"] = [model_version_id]
        gallery_items: List[Dict[str, Any]] = []
        balance_state = info.get("_balance_state")
        if balance_state is not None:
            balance_state["gallery_items"] = gallery_items
        failures_before = getattr(self, "_gallery_download_failures", 0)
        staging_dir = os.path.join(target_dir, ".incoming")
        os.makedirs(staging_dir, exist_ok=True)
        if not info.get("_balanced"):
            await self._recover_incoming(staging_dir, target_dir, store, parent_result_key)
        info.update({
            "disk_scan_root": target_dir,
            "gallery_items": gallery_items,
            "selected_carousel_post_ids": set(),
            "started_carousel_post_ids": set(),
            "model_version_id": model_version_id,
            "_recovery_store": store,
            "_cache_scope": self._gallery_checkpoint_key(url),
        })
        try:
            total = await self._run_paginated_download(
                url,
                staging_dir,
                mode_specific_info=info,
                parent_result_key=parent_result_key,
            )
        except Exception:
            self.logger.exception("Gallery download failed; organizing files completed before the failure.")
            try:
                await self._organize_model_gallery(target_dir, gallery_items, parent_result_key)
                await self._move_legacy_model_previews(target_dir)
            except Exception:
                self.logger.exception("Could not fully organize Gallery files after the download failure.")
            try:
                os.rmdir(staging_dir)
            except OSError:
                pass
            raise
        new_limit = info.get("_new_limit", self.max_new_images)
        if ((self.max_images and self.images_downloaded_count >= self.max_images)
                or (new_limit and self._quota_count() >= new_limit)
                or info.get("post_cursors") or info.get("started_carousel_post_ids")
                or (info.get("_balanced") and info.get("_limit_reached"))):
            try:
                extra_api_items = await self._complete_known_gallery_carousels(
                    staging_dir, gallery_items, info, parent_result_key
                )
            except Exception:
                self.logger.exception("Carousel completion interrupted; organizing completed files.")
                try:
                    await self._organize_model_gallery(target_dir, gallery_items, parent_result_key)
                except Exception:
                    self.logger.exception("Remaining files will be recovered from .incoming on the next run.")
                raise
            total += extra_api_items
            result_entry = self._get_result_entry(parent_result_key)
            if result_entry:
                result_entry["api_items"] = result_entry.get("api_items", 0) + extra_api_items
        if balance_state is not None:
            balance_state["exhausted"] = not info.get("_limit_reached", False)
        if not info.get("_balanced"):
            await self._organize_model_gallery(target_dir, gallery_items, parent_result_key)
            await self._move_legacy_model_previews(target_dir)
        if getattr(self, "_gallery_download_failures", 0) != failures_before:
            self._save_gallery_checkpoint(info)
            self.logger.warning("Some downloads failed; the gallery checkpoint was retained for retry.")
        elif info.get("post_cursors"):
            self._save_gallery_checkpoint(info)
            self.logger.warning("Some posts could not be verified completely; checkpoint retained for retry.")
        elif not info.get("_limit_reached"):
            for path in info.get("_resume_paths", set()):
                if os.path.isfile(path):
                    os.remove(path)
        try:
            os.rmdir(staging_dir)
        except OSError:
            self.logger.info(f"Gallery staging folder retained for recovery: {staging_dir}")
        if info.get("_strict_version") and (info.get("post_cursors") or
                getattr(self, "_gallery_download_failures", 0) != failures_before):
            raise RuntimeError("Version has incomplete downloads; resume before advancing.")
        return total

    async def _run_model_id_download(self, model_id: str, target_dir: str, parent_result_key: str) -> int:
        """Traverse the model gallery once, across all versions in API sort order."""
        from core.gallery_query import gallery_query
        params = gallery_query(self.args, model_id=model_id, browsing_level=self._gallery_browsing_level())
        if getattr(self.args, "preview_filters", False):
            return await self._preview_gallery_filters(self._image_api_url(**params), parent_result_key)
        audit_count = await self._verify_local_gallery_posts(target_dir, parent_result_key)
        if getattr(self.args, "complete_existing_only", False):
            return audit_count
        if audit_count and self.max_new_images and self._quota_count() >= self.max_new_images:
            self._mark_gallery_limit_reached(parent_result_key)
            return audit_count
        if getattr(self.args, "newest_versions", False):
            self._write_model_info_txt(target_dir, model_id=model_id)
            return audit_count + await self._run_newest_model_download(model_id, target_dir, parent_result_key, params)
        if getattr(self.args, "balanced_versions", False):
            self._write_model_info_txt(target_dir, model_id=model_id)
            return audit_count + await self._run_balanced_model_download(model_id, target_dir, parent_result_key, params)
        if not os.path.isfile(os.path.join(target_dir, "model_info.txt")):
            model_title = None
            base_name = os.path.basename(os.path.abspath(target_dir))
            if base_name and not re.fullmatch(r"model_\d+", base_name, re.IGNORECASE):
                model_title = base_name
            else:
                details = await self._fetch_model_details(model_id)
                if isinstance(details, dict) and details.get("name"):
                    model_title = str(details["name"]).strip()
            self._write_model_info_txt(target_dir, model_id=model_id, title=model_title)
        self.logger.info("Scanning combined gallery for model %s", model_id)
        versions = await self._get_model_versions(model_id)
        if not versions:
            raise RuntimeError("Cannot verify model versions")
        return audit_count + await self._run_model_version_gallery_download(
            self._image_api_url(**params), target_dir,
            {"_scope_model": str(model_id), "_scope_versions": [v[0] for v in versions]}, parent_result_key, None
        )

    async def _preview_gallery_filters(self, url, context, sample_size=50):
        sample_size = min(100, max(1, getattr(self.args, "preview_sample_size", sample_size)))
        from collections import Counter
        counts = Counter()
        examined = passed = unknown = 0
        seen = set()
        while url and examined < sample_size and len(seen) < 10:
            if url in seen:
                raise RuntimeError("Preview cursor loop")
            seen.add(url)
            page = await self._fetch_api_page(url)
            if page is None:
                raise RuntimeError("Could not fetch preview sample")
            for item in page.get("items", []):
                if examined >= sample_size:
                    break
                if item.get("type") == "video":
                    continue
                examined += 1
                meta = extract_image_meta(item)
                if not meta or not str(meta.get("prompt") or "").strip():
                    unknown += 1
                reason = self._filter_rejection_reason(item)
                if not reason and self.allow_redownload == 2 and item.get("id"):
                    if await self.check_if_image_downloaded(str(item["id"]), self.quality, context=context):
                        reason = "Already tracked"
                if reason:
                    counts[reason] += 1
                else:
                    passed += 1
            url = self._next_gallery_page(url, page.get("metadata", {}))
        result = {"examined": examined, "passed": passed, "unknown": unknown, "rejected": dict(counts)}
        self.logger.info("Filter preview: %s", json.dumps(result, ensure_ascii=False))
        if getattr(self.args, "gui_progress", False):
            _emit_gui_event("filter-preview", **result)
        entry = self._get_result_entry(context)
        if entry is not None:
            entry.update(status="Completed", api_items=examined)
        return examined

    async def _run_global_tag_download(self, target_dir, context):
        from core.tag_search import tag_queries
        queries = tag_queries(self.args.global_tag_ids, self.args.global_tag_mode)
        params = {"sort": self.args.gallery_sort, "period": self.args.gallery_period,
                  "type": "image", "withMeta": "true"}
        level = self._gallery_browsing_level()
        if level is not None:
            params["browsingLevel"] = level
        elif self.args.gallery_nsfw != "Account":
            params["nsfw"] = self.args.gallery_nsfw
        if self.args.gallery_base_models:
            params["baseModels"] = self.args.gallery_base_models
        if self.args.gallery_username:
            params["username"] = self.args.gallery_username
        if len(queries) == 1 and "," in queries[0] and self.args.gallery_sort == "Random":
            raise ValueError("AND requires cursor pagination; select a non-random sort.")
        total = 0
        for query in queries:
            if self.max_new_images and self._quota_count() >= self.max_new_images:
                break
            url = self._image_api_url(**dict(params, tags=query))
            total += await self._run_model_version_gallery_download(
                url, target_dir, {"_strict_version": True}, context, None)
        return total

    async def _run_newest_model_download(self, model_id, target_dir, context, common_params):
        from core.version_strategy import publication_order
        data = await self._source_model_details(model_id)
        versions = publication_order((data or {}).get("modelVersions") or [])
        if not versions:
            raise RuntimeError(f"Could not resolve versions for model {model_id}.")
        total = 0
        for position, version in enumerate(versions, 1):
            if self.max_new_images and self._quota_count() >= self.max_new_images:
                break
            if self.max_images and self.images_downloaded_count >= self.max_images:
                break
            version_id = version["id"]
            self.logger.info("Version %s/%s: %s (%s), published %s", position, len(versions),
                             version_id, version.get("name", ""), version.get("publishedAt") or "unknown")
            if getattr(self.args, "gui_progress", False):
                _emit_gui_event("version-progress", position=position, total=len(versions),
                                version_id=version_id, name=version.get("name") or str(version_id))
            params = dict(common_params)
            params.pop("modelId", None)
            params["modelVersionId"] = version_id
            failures = getattr(self, "_gallery_download_failures", 0)
            total += await self._run_model_version_gallery_download(
                self._image_api_url(**params), target_dir,
                {"_scope_model": str(model_id), "_scope_versions": [version_id],
                 "_scope_version": version_id, "_strict_version": True}, context, None)
            if getattr(self, "_gallery_download_failures", 0) != failures:
                raise RuntimeError(f"Version {version_id} has failed downloads; retry before advancing.")
        return total

    async def _run_balanced_model_download(self, model_id, target_dir, context, common_params):
        """Round-robin version cursors, redistributing unused new-image quota."""
        versions = await self._get_model_versions(model_id)
        versions = list(dict(versions).items())
        if not versions:
            raise RuntimeError(f"Could not resolve versions for model {model_id}.")
        os.makedirs(target_dir, exist_ok=True)
        store = GalleryRecoveryStore(target_dir)
        try:
            incoming = os.path.join(target_dir, ".incoming")
            os.makedirs(incoming, exist_ok=True)
            await self._recover_incoming(incoming, target_dir, store, context)
        finally:
            store.close()
        if self.allow_redownload == 1 and ":" in context:
            target_type, target_value = context.split(":", 1)
            self.clear_target_history(target_type, target_value)

        states = {version_id: {"name": name, "exhausted": False, "visited": False, "gallery_items": []}
                  for version_id, name in versions}
        active = list(states)
        total = 0
        limit = self.max_new_images
        self.logger.info("Balanced gallery: %s versions, new-image limit %s", len(active), limit or "unlimited")
        try:
            while active:
                if limit and self._quota_count() >= limit:
                    break
                if self.max_images and self.images_downloaded_count >= self.max_images:
                    break
                remaining = max(0, limit - self._quota_count()) if limit else None
                # Small turns give every version a chance early in the run.
                share = max(1, min(200, remaining // len(active))) if remaining is not None else None
                for version_id in list(active):
                    if limit and self._quota_count() >= limit:
                        break
                    if self.max_images and self.images_downloaded_count >= self.max_images:
                        break
                    state = states[version_id]
                    params = dict(common_params)
                    params.pop("modelId", None)
                    params["modelVersionId"] = version_id
                    new_limit = self._quota_count() + share if share is not None else None
                    if limit and new_limit:
                        new_limit = min(limit, new_limit)
                    before = self.new_images_downloaded_count
                    self.logger.info("Balanced version %s (%s), turn limit %s", version_id, state["name"], share or "unlimited")
                    total += await self._run_model_version_gallery_download(
                        self._image_api_url(**params), target_dir,
                        {"_balanced": True, "_balance_resume": state["visited"],
                         "_scope_model": str(model_id), "_scope_versions": [v[0] for v in versions],
                         "_scope_version": version_id,
                         "_new_limit": new_limit, "_balance_state": state,
                         "_page_budget": 3 if limit else None},
                        context, version_id,
                    )
                    state["visited"] = True
                    self.logger.info("Balanced version %s: %s new files this turn; exhausted=%s",
                                     version_id, self.new_images_downloaded_count - before, state["exhausted"])
                    if state["exhausted"]:
                        active.remove(version_id)
                # Unlimited runs traverse each version once.
                if not limit:
                    break
        finally:
            # Organize once after all turns, retaining the shared image-ID deduplication.
            items = {str(item["id"]): item for state in states.values()
                     for item in state["gallery_items"] if item.get("id")}
            if items:
                await self._organize_model_gallery(target_dir, list(items.values()), context)
                await self._move_legacy_model_previews(target_dir)
        return total

    # --- Deep Scan Methods (Bug #52) ---
    CAP_THRESHOLD: int = 49000  # If API returns this many items, we likely hit the 50K pagination cap

    async def _run_deep_scan(self, username: str, target_dir: str, mode_specific_info: Optional[Dict],
                             parent_result_key: str, initial_api_items: int) -> None:
        """Performs deep scan passes to retrieve images beyond the 50K API pagination cap.

        Strategy:
        1. sort=Oldest pass: Paginates from the oldest images (covers the other 50K end)
        2. Per-modelVersionId fill: For each unique modelVersionId discovered during all passes,
           queries with username+modelVersionId to fill any remaining gaps in the middle.
        SQLite dedup prevents re-downloading across all passes.
        """
        result_entry = self.run_results.get(parent_result_key)
        if not result_entry:
            return

        downloads_before = result_entry.get('success_count', 0)
        self.deep_scan_stats.setdefault(username, {})

        print(f"\n{'#'*60}")
        print(f"DEEP SCAN: {username}")
        print(f"Initial pass returned {initial_api_items} API items (cap threshold: {self.CAP_THRESHOLD})")
        print(f"Discovered {len(self.discovered_model_version_ids.get(username, set()))} unique model versions so far")
        print(f"{'#'*60}")

        # --- Pass 2: sort=Oldest (NSFW) ---
        downloads_before_oldest = result_entry.get('success_count', 0)
        oldest_url = self._image_api_url(username=username, nsfw="X", sort="Oldest")
        self.logger.info(f"Deep scan: Starting sort=Oldest (NSFW) pass for {username}")
        oldest_items = await self._run_paginated_download(
            oldest_url, target_dir, mode_specific_info, parent_result_key,
            deep_scan_pass="sort=Oldest (NSFW)"
        )
        downloads_after_oldest = result_entry.get('success_count', 0)
        new_from_oldest = downloads_after_oldest - downloads_before_oldest
        self.deep_scan_stats[username]['sort=Oldest (NSFW)'] = new_from_oldest
        self.logger.info(f"Deep scan sort=Oldest (NSFW): {oldest_items} API items, {new_from_oldest} new downloads")

        # --- Pass 3: sort=Newest (SFW) ---
        # The nsfw=X parameter filters to NSFW content. Without it, the API returns SFW content.
        # Both streams have independent 50K caps, so we must scan both to get all images.
        downloads_before_sfw = result_entry.get('success_count', 0)
        sfw_newest_url = self._image_api_url(username=username, sort="Newest")
        self.logger.info(f"Deep scan: Starting sort=Newest (SFW) pass for {username}")
        sfw_newest_items = await self._run_paginated_download(
            sfw_newest_url, target_dir, mode_specific_info, parent_result_key,
            deep_scan_pass="sort=Newest (SFW)"
        )
        downloads_after_sfw = result_entry.get('success_count', 0)
        new_from_sfw_newest = downloads_after_sfw - downloads_before_sfw
        self.deep_scan_stats[username]['sort=Newest (SFW)'] = new_from_sfw_newest
        self.logger.info(f"Deep scan sort=Newest (SFW): {sfw_newest_items} API items, {new_from_sfw_newest} new downloads")

        # --- Pass 4: sort=Oldest (SFW) ---
        downloads_before_sfw_oldest = result_entry.get('success_count', 0)
        sfw_oldest_url = self._image_api_url(username=username, sort="Oldest")
        self.logger.info(f"Deep scan: Starting sort=Oldest (SFW) pass for {username}")
        sfw_oldest_items = await self._run_paginated_download(
            sfw_oldest_url, target_dir, mode_specific_info, parent_result_key,
            deep_scan_pass="sort=Oldest (SFW)"
        )
        downloads_after_sfw_oldest = result_entry.get('success_count', 0)
        new_from_sfw_oldest = downloads_after_sfw_oldest - downloads_before_sfw_oldest
        self.deep_scan_stats[username]['sort=Oldest (SFW)'] = new_from_sfw_oldest
        self.logger.info(f"Deep scan sort=Oldest (SFW): {sfw_oldest_items} API items, {new_from_sfw_oldest} new downloads")

        # --- Pass 5: Per-modelVersionId fill ---
        # Snapshot the discovered set (it may grow during iteration, but we use a frozen list)
        discovered_mvids = sorted(self.discovered_model_version_ids.get(username, set()))
        if discovered_mvids:
            print(f"\nDeep scan: Querying {len(discovered_mvids)} unique model versions for {username}...")
            self.logger.info(f"Deep scan: Starting modelVersionId fill for {username} ({len(discovered_mvids)} versions)")

            mvid_new_total = 0
            consecutive_zero_new = 0  # Early termination: stop if many consecutive queries yield nothing
            EARLY_STOP_THRESHOLD = 50  # Stop if last N mvid queries all returned 0 new downloads
            for i, mvid in enumerate(discovered_mvids, 1):
                downloads_before_mv = result_entry.get('success_count', 0)
                # Query WITHOUT nsfw param to get both SFW and NSFW per model version
                mv_url = self._image_api_url(username=username, modelVersionId=mvid, sort="Newest")
                mv_items = await self._run_paginated_download(
                    mv_url, target_dir, mode_specific_info, parent_result_key,
                    deep_scan_pass=f"mvid:{mvid} ({i}/{len(discovered_mvids)})"
                )
                downloads_after_mv = result_entry.get('success_count', 0)
                new_from_mv = downloads_after_mv - downloads_before_mv
                mvid_new_total += new_from_mv
                if new_from_mv > 0:
                    self.logger.info(f"Deep scan mvid:{mvid}: {new_from_mv} new downloads")
                    consecutive_zero_new = 0
                else:
                    consecutive_zero_new += 1

                # Early termination: if we've checked many model versions with no new images,
                # remaining versions are likely fully covered by the bi-directional passes
                if consecutive_zero_new >= EARLY_STOP_THRESHOLD and i > EARLY_STOP_THRESHOLD:
                    remaining = len(discovered_mvids) - i
                    print(f"\nDeep scan: No new images in last {EARLY_STOP_THRESHOLD} model version queries. "
                          f"Skipping remaining {remaining} versions.")
                    self.logger.info(f"Deep scan: Early termination after {i} mvid queries "
                                     f"({consecutive_zero_new} consecutive zero-new). Skipping {remaining} remaining.")
                    break

            self.deep_scan_stats[username]['modelVersionId_fill'] = mvid_new_total
            self.logger.info(f"Deep scan modelVersionId fill complete: {mvid_new_total} new downloads total")

        # --- Deep scan sorting (run once at the end) ---
        if not self.disable_sorting:
            self.logger.info(f"Running sorting after deep scan for: {target_dir}")
            await self._sort_images_by_model_name(target_dir)

        # --- Deep scan summary ---
        total_new = result_entry.get('success_count', 0) - downloads_before
        print(f"\n{'#'*60}")
        print(f"DEEP SCAN COMPLETE: {username}")
        print(f"New images from deep scan: {total_new}")
        for pass_name, count in self.deep_scan_stats.get(username, {}).items():
            print(f"  {pass_name}: {count} new downloads")
        print(f"Total downloaded (all passes): {result_entry.get('success_count', 0)}")
        print(f"Total API items (all passes): {result_entry.get('api_items', 0)}")
        print(f"{'#'*60}\n")

        # Update status to reflect deep scan completion
        result_entry['status'] = 'Completed (Deep Scan)'

    def _run_verification(self, username: str, parent_result_key: str) -> None:
        """Compares downloaded image count against known website counts for verification.

        Loads website_image_counts.json and prints a completeness report.
        """
        result_entry = self.run_results.get(parent_result_key)
        if not result_entry:
            return

        # Load website counts data
        counts_file = os.path.join(self.script_dir, 'website_image_counts.json')
        if not os.path.exists(counts_file):
            self.logger.debug(f"No website_image_counts.json found at {counts_file}, skipping verification")
            return

        try:
            with open(counts_file, 'r') as f:
                website_counts = json.load(f)
        except (json.JSONDecodeError, OSError) as e:
            self.logger.warning(f"Could not load website_image_counts.json: {e}")
            return

        if username not in website_counts:
            return  # No reference data for this user

        user_data = website_counts[username]
        website_count = user_data.get('website_count', 0)
        downloaded_count = result_entry.get('success_count', 0) + result_entry.get('skipped_count', 0)
        api_items = result_entry.get('api_items', 0)

        if website_count == 0:
            return

        completeness = (api_items / website_count) * 100 if website_count > 0 else 0
        gap = website_count - api_items

        print(f"\n--- Verification Report: {username} ---")
        print(f"Website count:  {website_count:>10,}")
        print(f"API items seen: {api_items:>10,} ({completeness:.1f}%)")
        print(f"Downloaded:     {downloaded_count:>10,}")
        print(f"Gap:            {gap:>10,} images")
        if gap > 0 and completeness < 95:
            print(f"WARNING: Significant gap detected ({100 - completeness:.1f}% missing).")
            print(f"         Some images may be inaccessible via any API path.")
        elif gap > 0:
            print(f"NOTE: Small gap remaining - images may have been deleted or are private.")
        else:
            print(f"SUCCESS: API items meet or exceed website count.")
        print(f"{'---'*15}\n")

    # --- Tag Search Methods ---
    @retry(stop=stop_after_dynamic_api_attempt(), wait=wait_retry_after_or_exponential(multiplier=1, max_wait=10), retry=retry_if_exception(should_retry_exception), before_sleep=before_sleep_log(retry_logger, logging.WARNING), retry_error_callback=return_none_after_retry)
    async def _search_models_by_tag_page(self, url: str, client: httpx.AsyncClient) -> Optional[Dict[str, Any]]:
        """Helper: Fetches one page of model search results, with retries."""
        self.logger.debug(f"Fetching models page: {url}")
        response = await self.api_limiter.get(client, url, headers=_optional_api_headers())
        if 400 <= response.status_code < 500 and response.status_code not in RETRYABLE_STATUS_CODES:
            self.logger.error(f"Model search Client Error {response.status_code} for {url}"); self.failed_search_requests.append(url); return None
        response.raise_for_status()
        try: return response.json()
        except ApiRateLimitPaused:
            raise
        except json.JSONDecodeError as e: self.logger.error(f"JSON Decode Error model search {url}: {e}"); self.failed_search_requests.append(url); return None

    async def _search_models_by_tag(self, tag_query: str) -> List[Tuple[int, str, int, str]]:
        """
        Searches for model version IDs by tag, handling pagination and adding
        validation based on first page results and a maximum page limit.
        """
        url: Optional[str] = f"{MODELS_API_URL}?tag={quote(tag_query, safe='')}&nsfw=True"
        versions_found: List[Tuple[int, str, int, str]] = []
        version_ids_seen: set[int] = set()
        MAX_SEARCH_PAGES = 500 # Define the limit as a constant (or make configurable?)

        self.logger.info(f"Searching for models with tag: '{tag_query}' (Max pages: {MAX_SEARCH_PAGES})")
        client = await self._get_client()
        visited_search_urls: set[str] = set()
        page_count: int = 0
        first_page_validated = False # Flag for Idea #2 implementation (keep for now)

        while url:
             page_count += 1
             
             if page_count >= MAX_SEARCH_PAGES:
                 # Improved logging and console message
                 limit_msg = f"Tag search for '{tag_query}' reached maximum page limit ({MAX_SEARCH_PAGES})."
                 warn_msg = f"{limit_msg} This usually indicates an invalid tag returning too many results. Aborting search for this tag."
                 self.logger.warning(warn_msg)
                 # Print clearer message to console
                 print(f"\nWARNING: {limit_msg}")
                 print(f"         Skipping tag '{tag_query}' - likely invalid.")
                 if not hasattr(self, "_incomplete_tag_searches"):
                     self._incomplete_tag_searches = {}
                 self._incomplete_tag_searches[tag_query] = "page_limit"
                 break # Preserve partial results at the page limit

             if url in visited_search_urls: self.logger.warning(f"Model search loop detected: {url}"); break
             visited_search_urls.add(url)

             try:
                 data = await self._search_models_by_tag_page(url, client) # Retries inside helper

                 if data:
                     items = data.get('items', [])
                     metadata = data.get('metadata', {})

                     if not items and page_count == 1:
                         self.logger.warning(f"No models found for tag '{tag_query}' on page 1.")
                         return [] # Exit early, valid case

                     elif items:
                         # --- First Page Validation ---
                         if page_count == 1:
                              tag_found_in_results = False
                              for model in items:
                                   model_tags = {tag.lower() for tag in model.get('tags', []) if isinstance(tag, str)}
                                   if tag_query.lower() in model_tags: tag_found_in_results = True; break
                              if not tag_found_in_results:
                                   msg = f"Tag '{tag_query}' not found in model tags on page 1. Aborting search (likely invalid tag)."
                                   self.logger.warning(msg); 
                                   return [] # Abort
                              else: self.logger.debug(f"Tag '{tag_query}' validated via first page."); first_page_validated = True
                         # --- End First Page Validation ---

                         # Process items
                         new_versions = 0
                         for model in items:
                             mid = model.get('id'); mname = model.get('name') or f"Unnamed {mid or '?'}"
                             if not isinstance(mid, int):
                                 continue
                             for version in model.get('modelVersions', []):
                                 version_id = version.get('id')
                                 if isinstance(version_id, int) and version_id not in version_ids_seen:
                                     version_name = version.get('name') or f"version_{version_id}"
                                     versions_found.append((mid, mname, version_id, version_name))
                                     version_ids_seen.add(version_id)
                                     new_versions += 1
                         self.logger.debug(f"Found {new_versions} new model versions for '{tag_query}' on page {page_count}.")

                     # Pagination
                     url = self._validate_next_page(metadata.get('nextPage'))
                     if url: await asyncio.sleep(1);
                     else: break
                 else: # Fetch helper failed
                     self.logger.warning(f"Stopping model search pagination for '{tag_query}' due to fetch failure page {page_count}."); url = None
                     if not hasattr(self, "_incomplete_tag_searches"):
                         self._incomplete_tag_searches = {}
                     self._incomplete_tag_searches[tag_query] = f"fetch_error_page_{page_count}"
                     break

             except ApiRateLimitPaused:
                 raise
             except Exception as e: # Catch final exceptions from helper
                 self.logger.error(f"Error processing model search page {url} for '{tag_query}': {e}"); url = None; break

        # Return results only if validation passed (implicitly, because we return [] early if it fails)
        self.logger.info(f"Found {len(versions_found)} unique model versions for tag '{tag_query}' after {page_count} pages.")
        return versions_found # Return whatever was found before limit/error/end

    # --- Main Execution Method ---
    async def run(self) -> bool:
        """
        Main entry point to run the downloader based on initialized configuration.
        Collects identifiers, initializes results, dispatches tasks, and handles finalization.
        """
        self.logger.info(f"Starting Civitai Downloader run (Version {SCRIPT_VERSION})...")
        start_time = time.time()
        if not self.mode: # Check if mode failed to initialize in __init__
             self.logger.critical("No valid mode selected or initialized. Aborting run.")
             return

        self._check_mismatched_arguments() # Log warnings about unused args
        overall_success = True # Flag to track if any critical errors occurred
        tasks = [] # List to hold asyncio tasks for concurrent execution
        identifiers_to_process: List[Tuple[str, str]] = [] # Stores (id_type, identifier_value)
        # Map mode number/type to the base folder name
        option_folder_map: Dict[str, str] = {
            'username': 'Username_Search',
            'model': 'Model_ID_Search',
            'modelVersion': 'Model_Version_ID_Search',
            'tag': 'Model_Tag_Search',
            'global': 'Tag_Search'
        }

        try:
            # --- 1. Collect Identifiers based on Mode ---
            identifiers_raw: List[str] = []
            id_type: str = "" # The type corresponding to the mode ('username', 'model', etc.)

            if self.mode == '1':
                 id_type = 'username'
                 identifiers_raw = self._get_usernames()
            elif self.mode == '2':
                 id_type = 'model'
                 identifiers_raw = self._get_model_ids()
            elif self.mode == '3':
                 id_type = 'tag'
                 identifiers_raw = self._get_tags()
            elif self.mode == '5':
                 from core.tag_search import tag_ids, tag_folder
                 ids = tag_ids(self.args.global_tag_ids or "")
                 id_type = 'global'
                 identifiers_raw = [tag_folder(ids, self.args.global_tag_mode)]
            elif self.mode == '4':
                 id_type = 'modelVersion'
                 identifiers_raw = self._get_model_version_ids()
            else:
                 # This case should ideally not be reached if _get_mode_choice worked
                 raise ValueError(f"Internal Error: Invalid mode '{self.mode}' reached identifier collection.")

            # Populate identifiers_to_process list and perform basic validation
            if identifiers_raw and id_type:
                 for ident_raw in identifiers_raw:
                      ident_clean = ident_raw.strip()
                      if ident_clean: # Ensure identifier is not just whitespace
                           identifiers_to_process.append((id_type, ident_clean))
                 if not identifiers_to_process:
                      raise ValueError(f"No valid identifiers found after processing input for mode {self.mode}.")
            else:
                 # Handle case where identifier getter returned empty list or id_type missing
                 raise ValueError(f"Failed to retrieve valid identifiers for mode {self.mode}.")
            # --- End Identifier Collection ---

            # Bug #50 enhancement: Print summary of what will be processed
            identifier_names = [ident for _, ident in identifiers_to_process]
            print(f"\n{'='*60}")
            print(f"Processing {len(identifiers_to_process)} {id_type}(s): {', '.join(identifier_names)}")
            print(f"Downloads will run concurrently (in parallel)")
            print(f"{'='*60}\n")

            # --- 2. Initialize Results Structure ---
            for idt, ident in identifiers_to_process:
                 result_key = f"{idt}:{ident}"
                 # Initialize entry for this identifier
                 self.run_results[result_key] = {
                     'success_count': 0, 'skipped_count': 0, 'no_meta_count': 0,
                     'api_items': 0, 'status': 'Pending', 'reason': None,
                     'sub_details': {} # Used only for tag mode's model breakdown
                 }
            # --- End Results Initialization ---


            # --- 3. Process Identifiers (Dispatch based on mode) ---
            option_folder = self._create_option_folder(option_folder_map[id_type]) # Create main mode folder once

            if self.mode == '3': # Tag Search Special Handling
                 disable_prompt_check = self._get_disable_prompt_check()
                 # Use the map to get the base folder name for this mode
                 option_folder = self._create_option_folder(option_folder_map['tag'])
                 self.logger.info(f"--- Starting Tag Search Mode ---")
                 # Get just the tag names from the collected identifiers list for logging
                 tag_names_list = [ident for idt, ident in identifiers_to_process if idt == 'tag']
                 self.logger.info(f"Tags: {tag_names_list}, Prompt Check: {'Disabled' if disable_prompt_check else 'Enabled'}")

                 # Loop through each tag identifier collected earlier
                 for id_type, tag in identifiers_to_process:
                     if id_type != 'tag': continue # Safety check, should only have tags here

                     result_key = f"{id_type}:{tag}" # e.g., "tag:your_tag"
                     self.logger.info(f"--- Processing Tag: {tag} ---")
                     tag_query = tag.replace("_", " ") # Use space for API query
                     sanitized_tag_dir_name = self._clean_path_component(tag) # Use underscore version for dir name
                     tag_dir = os.path.join(option_folder, sanitized_tag_dir_name)
                     os.makedirs(tag_dir, exist_ok=True) # Ensure specific tag dir exists

                     # Initialize list to hold tasks specifically for models under THIS tag
                     tag_tasks = []

                     try:
                         # 1. Search for models matching the tag query
                         # This function now returns List[Tuple[int, str]] or []
                         found_versions = await self._search_models_by_tag(tag_query) # Retries handled inside

                         # 2. Handle case where no models are found (or search aborted)
                         if not found_versions:
                             self.logger.warning(f"No models found or processed for tag '{tag}'.")
                             # Update status if not already set (e.g., by validation failure in _search..)
                             if self.run_results[result_key]['status'] == 'Pending':                                 
                                 self.run_results[result_key]['status'] = 'Completed (No Models Found or Invalid Tag)' # <-- Use this string
                             continue # Skip to the next tag in the list

                         # 3. Store model mapping for CSV summary
                         async with self.tag_model_mapping_lock:
                             # Ensure list exists for tag, then extend with found models
                             self.tag_model_mapping.setdefault(tag, []).extend([(model_id, model_name) for model_id, model_name, _, _ in found_versions])

                         # 4. Prepare download tasks for found models
                         self.run_results[result_key]['status'] = 'Processing Models'
                         unique_model_count = len({model_id for model_id, _, _, _ in found_versions})
                         self.logger.info(f"Found {len(found_versions)} model versions across {unique_model_count} models for '{tag}'. Queueing downloads...")
                         tag_to_check = tag if not disable_prompt_check else None # Tag name (with _) for prompt check

                         for model_id, model_name, version_id, version_name in found_versions: # Unpack model and version details
                             self.logger.debug(f"Queueing task for model ID: {model_id} ('{model_name}'), version ID: {version_id} ('{version_name}') under tag '{tag}'")
                             model_target_dir = os.path.join(tag_dir, f"model_{model_id}")
                             os.makedirs(model_target_dir, exist_ok=True) # Ensure model-specific dir exists
                             self._write_model_info_txt(
                                 model_target_dir,
                                 model_id=model_id,
                                 title=model_name,
                             )
                             url = self._image_api_url(modelVersionId=version_id, nsfw="X") # Image API endpoint for model version
                             # Prepare info needed by download/processing steps
                             mode_info = {'tag_to_check': tag_to_check, 'disable_prompt_check': disable_prompt_check, 'current_tag': tag }
                             # Append the task (which calls _run_paginated_download) to the list for this tag
                             tag_tasks.append(self._run_paginated_download(url, model_target_dir, mode_info, parent_result_key=result_key, model_id=model_id, continuation_pass=f"modelVersion:{version_id} ({version_name})"))

                         # --- 5. Execute Download Tasks for THIS Tag ---
                         self.logger.info(f"Prepared {len(tag_tasks)} download tasks for tag '{tag}'.") # Log count BEFORE gather
                         if tag_tasks:
                             if self.max_images or self.max_new_images or self.max_per_model:
                                 self.logger.info(f"Executing {len(tag_tasks)} tag tasks sequentially because image limits are active (tag '{tag}').")
                                 results = []
                                 stopped_early = False
                                 for task in tag_tasks:
                                     if ((self.max_images and self.images_downloaded_count >= self.max_images)
                                             or (self.max_new_images and self._quota_count() >= self.max_new_images)):
                                         task.close()
                                         stopped_early = True
                                         continue
                                     try:
                                         results.append(await task)
                                     except ApiRateLimitPaused:
                                         raise
                                     except Exception as task_err:
                                         results.append(task_err)
                                 if stopped_early:
                                     self.logger.info(f"Stopped remaining tag tasks for '{tag}' after reaching global image limit.")
                             else:
                                 self.logger.info(f"Executing asyncio.gather for {len(tag_tasks)} tasks (tag '{tag}')...")
                                 # Use return_exceptions=True to catch errors within tasks
                                 results = await asyncio.gather(*tag_tasks, return_exceptions=True)
                             self.logger.info(f"Finished executing tag tasks for '{tag}'.")
                             # Check results for exceptions
                             for i, result in enumerate(results):
                                 if isinstance(result, ApiRateLimitPaused):
                                     raise result
                                 if isinstance(result, Exception):
                                     # Log details about the task that failed if possible
                                     # We might need more context passed back from _run_paginated_download
                                     # or infer from the index 'i' which model it might relate to (less reliable).
                                     self.logger.error(f"Task {i} for tag '{tag}' failed within gather: {result}", exc_info=result)
                                     # Mark overall success as False if any task failed internally
                                     overall_success = False
                                     # Optionally update the status of the specific sub-model in run_results here?
                                     # This requires knowing which task corresponds to which model_id.
                         else:
                              self.logger.warning(f"No tasks generated for tag '{tag}', skipping gather.")
                         # --- End Execution Block ---

                         # Mark the overall tag processing as completed ONLY IF no critical error occurred within this try block
                         # Individual model statuses are updated within _run_paginated_download
                         if self.run_results[result_key]['status'] == 'Processing Models': # Avoid overwriting Failed status
                            self.run_results[result_key]['status'] = 'Completed'

                     except ApiRateLimitPaused:
                         raise
                     except Exception as tag_proc_err: # Catch errors during the processing of a single tag (e.g., search failure)
                          self.logger.error(f"Error processing tag {tag}: {tag_proc_err}", exc_info=True)
                          if result_key in self.run_results: # Update status if entry exists
                             self.run_results[result_key]['status'] = 'Failed'
                             # Store the specific error message
                             self.run_results[result_key]['reason'] = f"{type(tag_proc_err).__name__}: {tag_proc_err}"
                          overall_success = False # Mark run as having errors
                 # --- End Tag Processing Loop ---
                 self.logger.info(f"--- Finished Tag Search Mode ---")
            

            else: # Modes 1, 2, 4 (Username, ModelID, ModelVersionID)
                # Issue #41: Get filter tags and prompt check option for Mode 1 and Mode 4
                filter_tags = None
                disable_prompt_check = False
                if self.mode in ['1', '4']:
                    filter_tags = self._get_filter_tags()
                    if filter_tags:
                        disable_prompt_check = self._get_disable_prompt_check()
                        mode_name = "Mode 1" if self.mode == '1' else "Mode 4"
                        self.logger.info(f"{mode_name} Tag Filtering: {filter_tags}, Prompt Check: {'Disabled' if disable_prompt_check else 'Enabled'}")

                # Bug #52: Track username download contexts for deep scan
                username_download_ctx: Dict[str, Dict[str, Any]] = {}  # {username: {target_dir, mode_info, result_key}}

                for idt, ident in identifiers_to_process:
                     result_key = f"{idt}:{ident}"
                     if idt == 'global':
                         target_dir = os.path.join(option_folder, ident)
                         tasks.append(self._run_global_tag_download(target_dir, result_key))
                         continue
                     valid, reason = await self._validate_identifier_basic(ident, idt)
                     if not valid: self.run_results[result_key].update({'status':'Failed (Validation)', 'reason': reason}); continue
                     target_dir, url, mode_info = "", "", None
                     if idt == 'username':
                         target_dir = os.path.join(option_folder, self._clean_path_component(ident))
                         url = self._image_api_url(username=ident, nsfw="X", sort="Newest")
                         # Issue #41: Apply filter tags for Mode 1 if provided
                         if filter_tags:
                             tag_to_check = "_".join(filter_tags)
                             mode_info = {'tag_to_check': tag_to_check, 'disable_prompt_check': disable_prompt_check, 'current_tag': None}
                         # Bug #52: Store context for potential deep scan
                         username_download_ctx[ident] = {'target_dir': target_dir, 'mode_info': mode_info, 'result_key': result_key}
                     elif idt == 'model':
                         custom_name = self._clean_path_component(self.args.folder_name) if getattr(self.args, "folder_name", None) else f"model_{ident}"
                         target_dir = os.path.join(option_folder, custom_name)
                         url = None
                     elif idt == 'modelVersion':
                         custom_name = self._clean_path_component(self.args.folder_name) if getattr(self.args, "folder_name", None) else f"modelVersion_{ident}"
                         target_dir = os.path.join(option_folder, custom_name)
                         from core.gallery_query import gallery_query
                         gallery_params = gallery_query(self.args, version_id=ident,
                                                        browsing_level=self._gallery_browsing_level())
                         url = self._image_api_url(**gallery_params)
                         # Apply filter tags for Mode 4 if provided
                         if filter_tags:
                             # Use first filter tag as the tag to check (combine if multiple)
                             tag_to_check = "_".join(filter_tags)
                             mode_info = {'tag_to_check': tag_to_check, 'disable_prompt_check': disable_prompt_check, 'current_tag': None}
                     if target_dir and idt == 'model':
                         if not getattr(self.args, "preview_filters", False):
                             os.makedirs(target_dir, exist_ok=True)
                             await self._save_source_info(target_dir, ident, idt)
                         tasks.append(self._run_model_id_download(ident, target_dir, result_key))
                     elif target_dir and url:
                         if not getattr(self.args, "preview_filters", False):
                             os.makedirs(target_dir, exist_ok=True)
                         if idt == 'modelVersion':
                             if not getattr(self.args, "preview_filters", False):
                                 await self._save_source_info(target_dir, ident, idt)
                             tasks.append(self._run_model_version_gallery_download(url, target_dir, mode_info, result_key, int(ident)))
                         else:
                             tasks.append(self._run_paginated_download(url, target_dir, mode_info, parent_result_key=result_key))
                     else: self.run_results[result_key].update({'status':'Failed', 'reason':'Internal setup error'})
                # --- Execute all collected tasks for modes 1, 2, 4 ---
                if tasks:
                    self.logger.info(f"Executing {len(tasks)} download tasks (Modes 1, 2, 4)...")
                    await asyncio.gather(*tasks)
                    self.logger.info("Finished gathering non-tag download tasks.")
                else:
                    self.logger.info("No download tasks were generated for modes 1, 2, or 4.")

                # --- Bug #52: Deep scan for capped username downloads ---
                if self.mode == '1' and username_download_ctx:
                    for username, ctx in username_download_ctx.items():
                        result_entry = self.run_results.get(ctx['result_key'], {})
                        api_items = result_entry.get('api_items', 0)
                        status = str(result_entry.get('status', ''))
                        fetch_error = status.startswith('Completed (Fetch Error')

                        if api_items >= self.CAP_THRESHOLD or fetch_error:
                            if self.deep_scan:
                                reason = "pagination fetch error" if fetch_error else "50K pagination cap"
                                self.logger.info(f"Deep scan recovery for {username}: {reason} detected after {api_items} API items.")
                                await self._run_deep_scan(
                                    username, ctx['target_dir'], ctx['mode_info'],
                                    ctx['result_key'], api_items
                                )
                                if fetch_error:
                                    result_entry['status'] = 'Completed (Fetch Error; Deep Scan Recovery Run)'
                            else:
                                if fetch_error:
                                    print(f"\nWARNING: {username} stopped early after an API page fetch error ({api_items} items processed).")
                                    print("         Use --deep_scan to run additional recovery passes, or rerun later when the API is stable.")
                                    self.logger.warning(f"Pagination fetch error for {username} after {api_items} items. Use --deep_scan for recovery passes.")
                                else:
                                    print(f"\nWARNING: {username} appears to have hit the 50K API pagination cap ({api_items} items).")
                                    print(f"         Use --deep_scan to retrieve additional images beyond this limit.")
                                    self.logger.warning(f"Bug #52: Cap detected for {username} ({api_items} items). Use --deep_scan to bypass.")

                        # Bug #52: Run verification for users with known website counts
                        self._run_verification(username, ctx['result_key'])

        except ApiRateLimitPaused as rate_err:
            self.logger.warning(f"Run paused due to API rate limiting: {rate_err}")
            print(f"\n--- API RATE LIMIT PAUSE ---")
            print(f"{rate_err}")
            print("----------------------------")
            overall_success = False
            for key, data in self.run_results.items():
                if data.get('status') in ('Pending', 'Processing', 'Processing Models'):
                    data.update({'status': 'Paused (Rate Limited)', 'reason': str(rate_err)})
        except ValueError as ve: # Catch explicit ValueErrors raised during setup
            self.logger.critical(f"Run setup error: {ve}", exc_info=False) # Log as critical, no need for full traceback
            print(f"\nSETUP ERROR: {ve}")
            overall_success = False
        except Exception as e: # Catch unexpected errors during setup/dispatch
             self.logger.critical(f"Critical error during run setup/dispatch: {e}", exc_info=True)
             print(f"\n--- CRITICAL ERROR ---")
             print(f"An unexpected error stopped the process: {e}")
             print(f"Please check the log file for details: {log_file_path}")
             print(f"----------------------")
             overall_success = False
             # Mark any remaining pending results as failed due to the critical error
             for key, data in self.run_results.items():
                 if data.get('status') == 'Pending':
                     data.update({'status':'Failed', 'reason':f'Run interrupted by critical error: {e}'})
        finally:
             # --- 5. Finalization ---
             self.logger.info("Run finalization steps...")
             mode_folder_map: Dict[str, str] = {
                 '1': option_folder_map['username'],
                 '2': option_folder_map['model'],
                 '3': option_folder_map['tag'],
                 '4': option_folder_map['modelVersion'],
                 '5': option_folder_map['global'],
             }
             final_option_folder = os.path.join(self.output_dir, mode_folder_map[self.mode]) if self.mode in mode_folder_map else ""

             # Close HTTP client if open
             if self._client and not self._client.is_closed:
                 await self._client.aclose(); self.logger.info("HTTP Client closed.")

             # Write summaries (only if Mode 3 was run and folder path is valid)
             if self.mode == '3' and final_option_folder:
                 await self._write_tag_summaries(final_option_folder)

             # Close DB connection if open
             if self.db_conn:
                 try: self.db_conn.close(); self.logger.info("Database connection closed.")
                 except sqlite3.Error as e: self.logger.error(f"Error closing database connection: {e}")

             # Print final statistics report
             self._print_download_statistics()

             # Report specific identifier failures/errors to console
             failed_items = {k:v for k,v in self.run_results.items() if not str(v.get('status','')).startswith('Completed')}
             if failed_items:
                  self.logger.warning("Some identifiers failed processing or completed with errors:")
                  print("\nWarning: Some identifiers had issues:")
                  # Sort failed items for consistent reporting
                  for key in sorted(failed_items.keys()):
                       data = failed_items[key]
                       reason = data.get('reason', 'N/A')
                       self.logger.warning(f"- {key}: Status={data['status']}, Reason={reason}")
                       print(f"- {key}: {data['status']} (Reason: {reason})")

             # Report raw URL failures for debugging (counts only to console)
             if self.failed_urls:
                 unique_failed_urls = set(self.failed_urls)
                 msg = f"Failed to fetch {len(unique_failed_urls)} unique API page URLs after retries."
                 self.logger.warning(msg + " Check DEBUG logs for specific URLs.")
                 print(f"\nWarning: {msg} (see log for details).")
             if self.failed_search_requests:
                  unique_failed_searches = set(self.failed_search_requests)
                  msg = f"Failed to fetch {len(unique_failed_searches)} unique model search URLs after retries."
                  self.logger.warning(msg + " Check DEBUG logs for specific URLs.")
                  print(f"Warning: {msg} (see log for details).")

            # This block executes regardless of whether exceptions occurred in the try block.
             self.logger.info("--- Starting Run Finalization ---")
             run_duration = time.time() - start_time
             self.logger.info(f"Total run duration: {run_duration:.2f} seconds")

             # Final status message based on overall success and specific failures
             run_status_msg = 'successfully' if overall_success and not failed_items else 'with errors'
             self.logger.info(f"Run finished {run_status_msg}.")

        return (overall_success and not failed_items and not self.failed_urls
                and not self.failed_search_requests
                and not any("Fetch Error" in str(item.get("status", "")) for item in self.run_results.values()))

    # --- Input Gathering Methods ---
    def _get_usernames(self) -> List[str]:
        """Gets usernames from args or interactive prompt."""
        if self.args.username: return [n.strip() for n in self.args.username.split(",") if n.strip()]
        elif self._is_interactive_mode():
             while True: # Loop should already be correct here
                names = input("Enter username(s) (comma-separated): ").strip()
                if names: return [n.strip() for n in names.split(",") if n.strip()]
                else: print("Please enter at least one username.") # Loop continues
        else: self.logger.error("Username (--username) required for Mode 1 in non-interactive mode."); print("Error: Username required."); sys.exit(1)

    def _get_model_ids(self) -> List[str]:
        """Gets model IDs from args or interactive prompt, validating numeric."""
        if self.args.model_id: # Check CLI arg first
            ids_str = str(self.args.model_id) # Ensure it's treated as a string
            ids = [i.strip() for i in ids_str.split(',') if i.strip()]
            if ids and all(i.isdigit() for i in ids): return ids # Return if valid CLI input
            # If CLI input is invalid, log error and exit (non-interactive shouldn't re-prompt)
            self.logger.error(f"Invalid Model ID provided via --model_id: '{self.args.model_id}'. Must be numeric, comma-separated.");
            print(f"Error: Invalid Model ID provided via --model_id: '{self.args.model_id}'. Must be numeric.");
            sys.exit(1)
        elif self._is_interactive_mode(): # Interactive mode
            while True: # Loop until valid input is given
                ids_in = input("Enter model ID(s) (numeric, comma-separated): ").strip()
                ids = [i.strip() for i in ids_in.split(',') if i.strip()]
                if not ids: # Check if input was empty after stripping
                     print("Please enter at least one model ID.")
                     continue # Ask again
                if all(i.isdigit() for i in ids):
                    return ids # Valid input, return the list
                else:
                    # Invalid input, print message and loop continues automatically
                    print("Invalid input. Please enter numeric IDs only, separated by commas.")
        else: # Non-interactive mode, but --model_id was missing
            self.logger.error("Model ID (--model_id) required for Mode 2 in non-interactive mode.");
            print("Error: Model ID required for Mode 2.");
            sys.exit(1) # Exit if required and not provided

    def _get_tags(self) -> List[str]:
        """Gets tags from args or interactive prompt, replacing spaces with underscores."""
        tags_raw = None
        if self.args.tags: tags_raw = self.args.tags
        elif self._is_interactive_mode():
            while True: # Loop should already be correct here
                tags_in = input("Enter tags (comma-separated): ").strip()
                if tags_in: tags_raw = tags_in; break # Exit loop on non-empty input
                else: print("Please enter at least one tag.") # Loop continues
        else: self.logger.error("Tags (--tags) required for Mode 3 in non-interactive mode."); print("Error: Tags required."); sys.exit(1)
        # Process raw tags
        tags = [t.strip().replace(" ", "_") for t in tags_raw.split(',') if t.strip()]
        if not tags: self.logger.error("No valid tags found after processing input."); print("Error: No valid tags provided."); sys.exit(1)
        return tags

    def _get_disable_prompt_check(self) -> bool:
        """Gets the disable_prompt_check option (True/False) from args or interactive prompt."""
        val_map = {'y': True, 'n': False}
        argparse_default = 'n' # The default specified in argparse

        # Check if user explicitly provided a value DIFFERENT from the default via CLI
        cli_value_provided = self.args.disable_prompt_check is not None
        cli_value_is_non_default = cli_value_provided and self.args.disable_prompt_check.lower() != argparse_default

        if cli_value_provided and cli_value_is_non_default:
            # User provided 'y' explicitly
            self.logger.debug(f"Disable prompt check explicitly set via CLI: {self.args.disable_prompt_check}")
            return val_map.get(self.args.disable_prompt_check.lower(), False) # Return True if 'y', False otherwise (should be 'y' here)
        elif self._is_interactive_mode():
            # Only prompt if interactive mode AND the value wasn't explicitly 'y'
            self.logger.debug("Interactive mode detected for disable_prompt_check, prompting user...")
            while True:
                 # Default in prompt text is 'n' (meaning check is enabled by default)
                 resp = input("Disable prompt check? (y/n) [default: n]: ").lower().strip()
                 self.logger.debug(f"User input for disable_prompt_check: '{resp}'")
                 if resp == 'y':
                     self.logger.info("User selected disable prompt check: Yes (y)")
                     return True
                 elif resp == 'n' or resp == '': # Empty input means default 'n'
                     self.logger.info(f"User selected disable prompt check: No (n) (Selected: '{resp}')")
                     return False
                 else:
                     print("Invalid input. Please enter 'y' or 'n'.")
        else:
            # Not interactive mode. Use the value from args (which is the default 'n' unless explicitly set to 'y').
            final_value = val_map.get(self.args.disable_prompt_check.lower(), val_map[argparse_default]) # Default to 'n' -> False if invalid
            self.logger.debug(f"Non-interactive mode, using default/parsed disable_prompt_check value: {final_value}")
            return final_value

    def _get_model_version_ids(self) -> List[str]:
        """Gets model version IDs from args or interactive prompt, validating numeric."""
        if self.args.model_version_id: # Check CLI arg first
            ids_str = str(self.args.model_version_id) # Ensure string
            ids = [i.strip() for i in ids_str.split(',') if i.strip()]
            if ids and all(i.isdigit() for i in ids): return ids # Return if valid CLI input
            # Invalid CLI input
            self.logger.error(f"Invalid Model Version ID provided via --model_version_id: '{self.args.model_version_id}'. Must be numeric.");
            print(f"Error: Invalid Model Version ID provided via --model_version_id: '{self.args.model_version_id}'.");
            sys.exit(1)
        elif self._is_interactive_mode(): # Interactive mode
            while True: # Loop until valid input
                ids_in = input("Enter model version ID(s) (numeric, comma-separated): ").strip()
                ids = [i.strip() for i in ids_in.split(',') if i.strip()]
                if not ids: # Check for empty input
                     print("Please enter at least one model version ID.")
                     continue # Ask again
                if all(i.isdigit() for i in ids):
                    return ids # Valid input
                else:
                    # Invalid input, loop continues
                    print("Invalid input. Please enter numeric IDs only, separated by commas.")
        else: # Non-interactive, arg missing
            self.logger.error("Model Version ID (--model_version_id) required for Mode 4 in non-interactive mode.");
            print("Error: Model Version ID required for Mode 4.");
            sys.exit(1)

    def _get_filter_tags(self) -> Optional[List[str]]:
        """Gets filter tags for Mode 4 from args or interactive prompt. Returns None if not specified."""
        tags_raw = None
        if self.args.filter_tags:
            tags_raw = self.args.filter_tags
        elif self._is_interactive_mode():
            tags_in = input("Enter filter tag(s) (comma-separated, optional, press Enter to skip): ").strip()
            if tags_in:
                tags_raw = tags_in
            else:
                return None  # User chose not to filter
        else:
            return None  # No filter tags in non-interactive mode without --filter_tags

        # Process raw tags
        if tags_raw:
            tags = [t.strip().replace(" ", "_") for t in tags_raw.split(',') if t.strip()]
            if tags:
                return tags
        return None

    # --- Utility and Reporting Methods ---
    def _create_option_folder(self, option_name: str) -> str:
        """Creates mode-specific subfolder within output directory."""
        option_dir = os.path.join(self.output_dir, option_name)
        try: os.makedirs(option_dir, exist_ok=True); self.logger.debug(f"Ensured folder: {option_dir}"); return option_dir
        except OSError as e: self.logger.error(f"Failed create folder '{option_dir}': {e}"); return self.output_dir

        
    def _clean_path_component(self, path_part: str, max_length: Optional[int] = None) -> str:
        """Cleans/shortens a filename or directory name component using simple replacement."""
        self.logger.debug(f"Cleaning path component (max: {max_length}): INPUT='{path_part}'")
        if max_length is None: max_length = self.max_path_length

        # Define the set of characters considered invalid
        invalid_char_set = set('<>:"/\\|?*\t\n\r') | {chr(i) for i in range(32)}

        # Step 1: Decode common URL encodings first
        cleaned = path_part.replace("%20", " ").replace("%2B", "+").replace("%26", "&")

        # Step 2: Replace invalid characters with underscore using a loop
        cleaned_list = []
        for char in cleaned:
            if char in invalid_char_set:
                cleaned_list.append('_')
            else:
                cleaned_list.append(char)
        cleaned = "".join(cleaned_list)
        self.logger.debug(f"After invalid char replace loop: '{cleaned}'")

        # Step 3: Strip leading/trailing problematic chars and consolidate underscores
        cleaned = cleaned.strip('. _') # Strip spaces, dots, and underscores from ends
        cleaned = re.sub(r'_+', '_', cleaned) # Consolidate underscores
        self.logger.debug(f"After strip/consolidate: '{cleaned}'")

        # Step 4: Shorten if necessary
        original_len = len(cleaned)
        if original_len > max_length:
             self.logger.debug(f"Shortening component (len {original_len} > max {max_length})")
             base, dot, ext = cleaned.rpartition('.')
             if dot and len(ext) < 10: # Simple check for a likely extension
                  allowed_base_len = max_length - len(dot) - len(ext)
                  allowed_base_len = max(1, allowed_base_len)
                  new_base = base[:allowed_base_len].strip('_')
                  cleaned = new_base + dot + ext
                  self.logger.debug(f"Shortened preserving extension: '{cleaned}' (Base: '{new_base}', Ext: '{ext}')")
             else: # No extension or very long one, just truncate
                  cleaned = cleaned[:max_length].strip('_')
                  self.logger.debug(f"Shortened via simple truncate: '{cleaned}'")

        # Step 5: Ensure result is not empty
        final_cleaned = cleaned if cleaned else "_"
        self.logger.debug(f"Cleaning result: OUTPUT='{final_cleaned}'")
        return final_cleaned

    def _safe_move(self, src: str, dst: str, max_retries: int = 5, delay: float = 0.5) -> bool:
        """Robust file moving with retries and logging, checking actual outcome."""
        # Ensure source and destination paths are absolute for clarity
        abs_src = os.path.abspath(src)
        abs_dst = os.path.abspath(dst)
        src_basename = os.path.basename(abs_src) # For logging

        self.logger.debug(f"Safe move requested for '{src_basename}':")
        self.logger.debug(f"  Source Abs: {abs_src}")
        self.logger.debug(f"  Dest Abs:   {abs_dst}")

        # Ensure destination directory exists
        dst_dir = os.path.dirname(abs_dst)
        try:
             if not os.path.exists(dst_dir):
                  os.makedirs(dst_dir)
                  self.logger.debug(f"Created destination directory: {dst_dir}")
        except OSError as e:
             self.logger.error(f"Failed to create destination directory '{dst_dir}' for move: {e}")
             return False

        # Check if source exists before starting retries
        if not os.path.exists(abs_src):
            self.logger.warning(f"Source file does not exist at start of safe_move: {abs_src}")
            return False # Cannot move a non-existent file

        move_succeeded_flag = False
        for attempt in range(1, max_retries + 1):
            try:
                # Double-check source existence right before move within loop
                if not os.path.exists(abs_src):
                    self.logger.warning(f"Source file vanished before move attempt {attempt}: {abs_src}")
                    return False # Already gone

                # --- Perform the move ---
                self.logger.debug(f"Attempting shutil.move (Attempt {attempt}/{max_retries})...")
                shutil.move(abs_src, abs_dst)
                # --- Move command completed without raising OS/Permission error ---

                # --- Verify Outcome ---
                # Check if destination exists AFTER the move command
                if os.path.exists(abs_dst):
                    # Check if source STILL exists after the move command
                    if not os.path.exists(abs_src):
                        # This is the expected outcome: destination exists, source is gone.
                        move_succeeded_flag = True
                        self.logger.debug(f"Move successful (dest exists, src gone): '{src_basename}' -> '{os.path.relpath(abs_dst, self.output_dir)}'")
                        return True # Definite success
                    else:
                        # PROBLEM: Dest exists, but source ALSO still exists. shutil.move performed a copy?
                        self.logger.warning(f"shutil.move completed for '{src_basename}', BUT source file still exists at '{abs_src}'. Destination is '{abs_dst}'. Treating as copy, not move.")
                        # Decide how to handle this. For sorting, we WANT the source gone.
                        # Try explicitly removing the source? Risky if it was a cross-fs copy failure.
                        # Let's return False to indicate the 'move' wasn't a true move.
                        move_succeeded_flag = False # Not a true move
                        # Should we delete the source? For sorting, probably yes if dest exists.
                        try:
                             self.logger.warning(f"Attempting to remove source '{abs_src}' after copy-like behavior.")
                             os.remove(abs_src)
                             if not os.path.exists(abs_src):
                                  self.logger.info(f"Successfully removed source '{abs_src}' after copy-like move.")
                                  move_succeeded_flag = True # Now it's effectively moved
                                  return True
                             else:
                                  self.logger.error(f"Failed to remove source '{abs_src}' after copy-like move.")
                                  return False # Failed to clean up
                        except OSError as rm_err:
                             self.logger.error(f"Error removing source '{abs_src}' after copy-like move: {rm_err}")
                             return False # Failed to clean up

                else:
                    # PROBLEM: shutil.move didn't error, but destination doesn't exist? Very weird.
                    self.logger.error(f"shutil.move completed for '{src_basename}' without error, BUT destination file '{abs_dst}' does NOT exist. Source exists: {os.path.exists(abs_src)}")
                    move_succeeded_flag = False
                    return False # Treat as failure

            except (PermissionError, OSError) as e:
                # Move failed with an expected error
                if attempt < max_retries:
                    self.logger.debug(f"Move attempt {attempt}/{max_retries} failed for '{src_basename}' ({e}), retrying in {delay * attempt:.1f}s...")
                    time.sleep(delay * attempt)
                else: # Final attempt failed
                    self.logger.error(f"Failed to move '{src_basename}' after {max_retries} attempts: {e}")
                    return False # Indicate final failure
            except Exception as e_unexp: # Catch any other unexpected error during move/checks
                 self.logger.error(f"Unexpected error during safe_move for '{src_basename}' attempt {attempt}: {e_unexp}", exc_info=True)
                 if attempt < max_retries:
                     time.sleep(delay * attempt) # Still retry on unexpected error? Maybe.
                 else:
                     return False # Fail after retries on unexpected error too.


        # If loop finishes without returning True (shouldn't happen normally)
        self.logger.error(f"safe_move loop finished unexpectedly for '{src_basename}'. Final status uncertain.")
        return move_succeeded_flag # Return status based on checks inside loop

        
    def _print_download_statistics(self) -> None:
        """Prints the final download statistics summary, including per-identifier results and warnings."""
        print("\n--- Download Statistics Summary ---")

        if not self.run_results: # Handle case where no identifiers were processed at all
             print("No identifiers processed in this run.")
             print("---------------------------------\n")
             self.logger.info("Run Stats Aggregated: Success=0, Skipped=0, NoMeta=0, API Items=0")
             return

        # --- Stage 1: Calculate Final Aggregated Counts Per Identifier ---
        identifier_final_counts = {}
        no_models_processed_identifiers = []
        no_process_statuses = {
            'Completed (No Models Found)',
            'Completed (No Models Found or Invalid Tag)', 
            'Completed (No Items Found)',
            'Failed (Validation)',
            'Failed (Not Found)'
        }

        for key, data in self.run_results.items():
            # Calculate final aggregated counts for this identifier
            agg_api = data.get('api_items', 0)
            agg_dl = data.get('success_count', 0)
            agg_skip = data.get('skipped_count', 0)
            agg_nometa = data.get('no_meta_count', 0)

            # Add sub-details if it's a tag
            if key.startswith('tag:') and 'sub_details' in data:
                 agg_api = sum(sd.get('api_items', 0) for sd in data['sub_details'].values())
                 agg_dl = sum(sd.get('success_count', 0) for sd in data['sub_details'].values())
                 agg_skip = sum(sd.get('skipped_count', 0) for sd in data['sub_details'].values())
                 agg_nometa = sum(sd.get('no_meta_count', 0) for sd in data['sub_details'].values())

            identifier_final_counts[key] = {
                'api': agg_api, 'dl': agg_dl, 'skip': agg_skip, 'nometa': agg_nometa
            }

            # Check if this identifier resulted in no processing using aggregated counts
            current_status = data.get('status', 'Unknown')
            is_no_process_status = current_status in no_process_statuses
            all_counts_zero = (agg_api == 0 and agg_dl == 0 and agg_skip == 0 and agg_nometa == 0)

            # --- DETAILED DEBUG LOG ---
            self.logger.debug(f"Checking no-process for '{key}':")
            self.logger.debug(f"  Status = '{current_status}'")
            self.logger.debug(f"  Is Status in no_process_set? {is_no_process_status} (Set: {no_process_statuses})")
            self.logger.debug(f"  Are all counts zero? {all_counts_zero} (A={agg_api},D={agg_dl},S={agg_skip},N={agg_nometa})")
            # --- END DETAILED DEBUG LOG ---

            if is_no_process_status and all_counts_zero:
                 self.logger.debug(f"  -> Adding '{key}' to no-process list.")
                 no_models_processed_identifiers.append(key)
        # --- End Calculation ---

        # --- Stage 2: Calculate Overall Totals ---
        total_api_items = sum(counts['api'] for counts in identifier_final_counts.values())
        total_downloaded = sum(counts['dl'] for counts in identifier_final_counts.values())
        total_skipped = sum(counts['skip'] for counts in identifier_final_counts.values())
        total_no_meta = sum(counts['nometa'] for counts in identifier_final_counts.values())

        # --- Print Overall Aggregates ---
        print(f"Total API items processed (approx): {total_api_items}")
        print(f"Total successful downloads this run: {total_downloaded}")
        print(f"Total images without metadata: {total_no_meta}")
        print(f"Total skipped/failed items: {total_skipped}")

        # Print aggregated skip/fail reasons
        if self.skipped_reasons_summary:
            print("\nReasons for skipping/failing items across run:")
            sorted_reasons = sorted(self.skipped_reasons_summary.items(), key=lambda item: item[1], reverse=True)
            for reason, count in sorted_reasons: print(f"- {reason}: {count} times")
            summary_line = ", ".join(f"{reason}={count}" for reason, count in sorted_reasons)
            self.logger.info(f"Skip/Fail Reasons: {summary_line}")

        # Issue #8: Print image limit information
        if self.max_images or self.max_per_model:
            print("\n--- Image Limits ---")
            if self.max_images:
                status = "REACHED" if self.images_downloaded_count >= self.max_images else "NOT REACHED"
                print(f"Global limit: {self.images_downloaded_count}/{self.max_images} images [{status}]")
            if self.max_per_model and self.mode == '3':
                print(f"Per-model limit: {self.max_per_model} images per model")
                if self.per_model_counts:
                    print("  Per-model breakdown:")
                    sorted_models = sorted(self.per_model_counts.items(), key=lambda x: x[1], reverse=True)
                    for mv_id, count in sorted_models[:10]:  # Show top 10 models
                        status_icon = "⚠️" if count >= self.max_per_model else "✓"
                        print(f"    {status_icon} Model {mv_id}: {count} images")
                    if len(sorted_models) > 10:
                        print(f"    ... and {len(sorted_models) - 10} more models")

        # --- Stage 3: Print Per-Identifier Breakdown (using calculated counts) ---
        print("\n--- Results per Identifier ---")
        sorted_keys = sorted(self.run_results.keys())
        for key in sorted_keys:
             data = self.run_results[key]
             counts = identifier_final_counts[key] # Get pre-calculated aggregates
             try: id_type, identifier = key.split(":", 1)
             except ValueError: identifier, id_type = key, "Unknown"

             print(f"Identifier: {identifier} (Type: {id_type})")
             print(f"  Status: {GREEN if data.get('status', 'Unknown') == 'Completed' else RED if data.get('status', 'Unknown') == 'Failed' else RESET}{data.get('status', 'Unknown')}{RESET}")
             if data.get('reason'): print(f"  Reason: {data['reason']}")
             # Print the final aggregated counts for this identifier
             print(f"  API Items: {counts['api']}")
             print(f"  Downloaded: {counts['dl']}")
             print(f"  Skipped/Failed: {counts['skip']}")
             print(f"  No Metadata: {counts['nometa']}")
             print("-" * 10)
        # --- End Per-Identifier Breakdown ---

        # --- Stage 4: Print Summary Warning for Unprocessed Identifiers ---
        self.logger.debug(f"Final list of no-process identifiers: {no_models_processed_identifiers}")
        if no_models_processed_identifiers:  
             print("\nNOTE: The following identifiers resulted in zero models/images being processed:")
             self.logger.debug("NOTE: The following identifiers resulted in zero models/images being processed:")
             for key in sorted(no_models_processed_identifiers):
                  status = self.run_results[key].get('status', 'Unknown')
                  reason = self.run_results[key].get('reason')
                  reason_str = f" (Reason: {reason})" if reason else ""
                  msg = f"- {key} (Status: {status}{reason_str})"
                  print(msg) 
                  self.logger.debug(msg) # Log detail as warning too
        # --- End Summary Warning ---

        print("---------------------------------\n")
        self.logger.info(f"Run Stats Aggregated: Success={total_downloaded}, Skipped={total_skipped}, NoMeta={total_no_meta}, API Items={total_api_items}")
        if total_no_meta and getattr(self.args, "gender_filter", "any") != "any":
            self.logger.warning(
                "Gender filtering uses prompt keywords. %s downloaded image(s) had no metadata "
                "and could not be checked for gender.", total_no_meta
            )
        if getattr(self.args, "gui_progress", False):
            _emit_gui_event(
                "scan-summary", downloaded=self.new_images_downloaded_count,
                api_items=total_api_items, skipped=total_skipped,
                limit=self.max_new_images, reasons=self.skipped_reasons_summary,
            )

    def _check_mismatched_arguments(self) -> None:
        """Logs warnings if CLI arguments conflict with the selected mode."""
        if not self.mode or self.mode not in ['1', '2', '3', '4']: return
        mode = int(self.mode); relevant_args = []; unused_args = []
        if mode == 1: relevant_args = ['username', 'filter_tags', 'disable_prompt_check', 'deep_scan']
        elif mode == 2: relevant_args = ['model_id', 'gallery_sort', 'gallery_period', 'gallery_nsfw', 'browsing_levels', 'gallery_base_models', 'gallery_tag_ids', 'gallery_username']
        elif mode == 3: relevant_args = ['tags', 'disable_prompt_check']
        elif mode == 4: relevant_args = ['model_version_id', 'filter_tags', 'disable_prompt_check', 'gallery_sort', 'gallery_period', 'gallery_nsfw', 'browsing_levels', 'gallery_base_models', 'gallery_tag_ids', 'gallery_username']
        all_mode_args = ['username', 'model_id', 'model_version_id', 'tags', 'filter_tags', 'disable_prompt_check', 'gallery_sort', 'gallery_period', 'gallery_nsfw', 'browsing_levels', 'gallery_base_models', 'gallery_tag_ids', 'gallery_username']
        for argn in all_mode_args:
            argval = getattr(self.args, argn, None)
            is_default = False
            if argn == 'disable_prompt_check': is_default = (argval == 'n') # Check default specifically for disable_prompt_check
            if argn == 'gallery_sort': is_default = (argval == 'Most Reactions')
            if argn == 'gallery_period': is_default = (argval == 'AllTime')
            if argn == 'gallery_nsfw': is_default = (argval == 'Account')
            if argval is not None and not is_default and argn not in relevant_args: unused_args.append(f"--{argn.replace('_', '-')}")
        if unused_args: msg = f"Warning: Arguments potentially unused in mode {mode}: {', '.join(unused_args)}"; self.logger.warning(msg); print(msg)

     
    # ============================
    # --- Sorting Logic ---
    # ============================
    async def _sort_images_by_model_name(self, base_dir: str) -> None:
        """
        Sorts downloaded images and metadata files within a directory (base_dir)
        into subfolders based on the 'Model' field found in the metadata files.
        Handles files with no or invalid metadata separately.
        Args:
            base_dir: The directory containing the mixed downloads for one identifier.
        """
        self.logger.info(f"Starting sort process in: {base_dir}")
        if not os.path.isdir(base_dir):
             self.logger.warning(f"Sort directory does not exist: {base_dir}")
             return

        no_meta_dir = os.path.join(base_dir, 'no_metadata')
        invalid_meta_dir = os.path.join(base_dir, 'invalid_metadata')
        # Set to keep track of filenames (not full paths) that have been successfully moved
        processed_filenames: set[str] = set()

        try: # List files safely
             all_entries = list(os.scandir(base_dir))
             all_files_in_basedir = {entry.name for entry in all_entries if entry.is_file()} # Use a set for faster lookups
        except OSError as e:
             self.logger.error(f"Cannot list files in sort directory {base_dir}: {e}")
             return

        meta_files = [f for f in all_files_in_basedir if f.endswith(('_meta.txt', '_no_meta.txt'))]

        if not meta_files:
            self.logger.info(f"No metadata files found to process in {base_dir}")
            return # No sorting needed if no meta files

        # Ensure destination directories exist
        os.makedirs(no_meta_dir, exist_ok=True)
        os.makedirs(invalid_meta_dir, exist_ok=True)
        self.logger.debug(f"Found {len(meta_files)} meta files to process in {base_dir}")

        for meta_file in meta_files:
            # Check if this meta file itself was already moved (e.g., as part of processing a previous file pair)
            if meta_file in processed_filenames:
                self.logger.debug(f"Skipping already processed file: {meta_file}")
                continue

            meta_path = os.path.join(base_dir, meta_file)
            base_name: Optional[str] = None

            # Extract base name correctly using rsplit
            if meta_file.endswith('_no_meta.txt'):
                 base_name = meta_file.rsplit('_no_meta.txt', 1)[0]
            elif meta_file.endswith('_meta.txt'):
                 base_name = meta_file.rsplit('_meta.txt', 1)[0]

            if not base_name:
                 self.logger.warning(f"Could not extract base name from meta file: {meta_file}. Skipping.")
                 continue

            target_dir_for_pair: Optional[str] = None
            self.logger.debug(f"Processing pair based on meta file: {meta_file} (base name: {base_name})")

            try:
                # 1. Determine Target Directory based on meta file type and content
                if meta_file.endswith('_no_meta.txt'):
                    # Videos with no metadata go to videos/ instead of no_metadata/
                    is_video_pair = any(
                        (base_name + ext) in all_files_in_basedir
                        for ext in ('.mp4', '.webm')
                    )
                    if is_video_pair:
                        videos_dir = os.path.join(base_dir, 'videos')
                        os.makedirs(videos_dir, exist_ok=True)
                        target_dir_for_pair = videos_dir
                        self.logger.debug(f"Target for '{meta_file}' is videos/ folder.")
                    else:
                        target_dir_for_pair = no_meta_dir
                        self.logger.debug(f"Target for '{meta_file}' is no_metadata folder.")
                elif meta_file.endswith('_meta.txt'):
                    model_name = None
                    try:
                        # Read meta file content (sync read okay here)
                        with open(meta_path, 'r', encoding='utf-8') as f: content = f.read()
                        match = re.search(r"^Model:\s*(.+?)\s*$", content, re.IGNORECASE | re.MULTILINE)
                        if match: model_name = match.group(1).strip()
                        self.logger.debug(f"Read '{meta_file}'. Found model: {model_name}")
                    except FileNotFoundError: # Handle case where meta file vanished between listing and reading
                         self.logger.warning(f"Meta file vanished before reading: {meta_path}. Skipping.")
                         continue
                    except Exception as read_e:
                        self.logger.error(f"Failed to read metadata file {meta_path}: {read_e}")
                        model_name = None # Treat as invalid if read fails

                    # Assign target based on model name found
                    if model_name and model_name != 'unknown':
                         # Clean and shorten the model name for use as a directory name
                         model_subdir_name = self._clean_path_component(model_name, max_length=60)
                         target_dir_for_pair = os.path.join(base_dir, model_subdir_name)
                         os.makedirs(target_dir_for_pair, exist_ok=True) # Ensure model subdir exists
                         self.logger.debug(f"Target for '{meta_file}' is model folder: '{model_subdir_name}'")
                    else:
                         # Check if corresponding file is a video — route to videos/ instead of invalid_metadata/
                         is_video_pair = any(
                             (base_name + ext) in all_files_in_basedir
                             for ext in ('.mp4', '.webm')
                         )
                         if is_video_pair:
                             videos_dir = os.path.join(base_dir, 'videos')
                             os.makedirs(videos_dir, exist_ok=True)
                             target_dir_for_pair = videos_dir
                             self.logger.debug(f"Target for '{meta_file}' is videos/ folder.")
                         else:
                             target_dir_for_pair = invalid_meta_dir
                             self.logger.debug(f"Target for '{meta_file}' is invalid_metadata folder.")

                if not target_dir_for_pair: # Safety check
                    self.logger.error(f"Logic error: Could not determine target directory for {meta_file}. Skipping.")
                    continue

                # 2. Move Meta File
                target_meta_path = os.path.join(target_dir_for_pair, meta_file)
                self.logger.debug(f"Attempting move: {meta_path} -> {target_meta_path}")
                if self._safe_move(meta_path, target_meta_path):
                    processed_filenames.add(meta_file) # Mark meta file as successfully processed
                    self.logger.debug(f"Meta move successful for {meta_file}")

                    # 3. Move Corresponding Image File (only if meta moved successfully)
                    possible_image_found = False
                    image_moved = False
                    image_extensions = ['.jpeg', '.png', '.webp', '.mp4', '.webm']
                    for ext in image_extensions:
                        image_file = base_name + ext # Use the correctly extracted base name
                        # Check if image exists in original dir AND hasn't been moved yet
                        if image_file in all_files_in_basedir and image_file not in processed_filenames:
                            possible_image_found = True
                            image_path = os.path.join(base_dir, image_file)
                            target_image_path = os.path.join(target_dir_for_pair, image_file)
                            self.logger.debug(f"Found potential image '{image_file}'. Attempting move to: {target_dir_for_pair}")
                            if self._safe_move(image_path, target_image_path):
                                processed_filenames.add(image_file) # Mark image as processed
                                image_moved = True
                                self.logger.debug(f"Image move successful for {image_file}")
                            else:
                                self.logger.warning(f"Failed to move image file {image_file} for meta {meta_file}")
                            break # Found the corresponding image, stop checking extensions
                    if not possible_image_found:
                         self.logger.debug(f"No corresponding image found in {base_dir} for base name '{base_name}' (checked: {image_extensions})")
                    elif not image_moved:
                         self.logger.warning(f"Image file found for {meta_file} but failed to move.")

                else: # Meta move failed
                    self.logger.warning(f"Failed to move meta file {meta_file}, skipping associated image move.")
                    # Do not add meta_file to processed_filenames if move failed

            except Exception as e: # Catch errors during the processing of a single meta file
                 self.logger.error(f"Unexpected error during sort processing for {meta_file}: {e}", exc_info=True)
                 # Continue to the next meta file

        
        # =====================
        # --- Orphan Check ---
        # =====================
        self.logger.debug("Checking for orphaned files after sorting...")
        try:
             # Rescan base directory files after potential moves
             current_files_after_sort = {f for f in os.listdir(base_dir) if os.path.isfile(os.path.join(base_dir, f))}
             # Find files remaining in base dir that weren't successfully moved and aren't CSVs
             remaining_files = current_files_after_sort - processed_filenames - {f for f in current_files_after_sort if f.lower().endswith('.csv')}

             orphaned_images = []
             image_extensions_set = {'.jpeg', '.png', '.webp', '.mp4', '.webm'}
             for fname in remaining_files:
                 base_name_orphan, ext_orphan = os.path.splitext(fname)
                 # Check if it looks like one of our images/videos and has a numeric ID name
                 if ext_orphan.lower() in image_extensions_set and base_name_orphan.isdigit():
                      # Check if a corresponding meta file exists anywhere plausible
                      meta_exists = False
                      for meta_suffix in ['_meta.txt', '_no_meta.txt']:
                           possible_meta = base_name_orphan + meta_suffix
                           locations_to_check = [base_dir, no_meta_dir, invalid_meta_dir]
                           try: # Add model subdirs if they exist
                               potential_model_dirs = [d.path for d in os.scandir(base_dir) if d.is_dir() and d.name not in ['no_metadata', 'invalid_metadata']]
                               locations_to_check.extend(potential_model_dirs)
                           except OSError: pass # Ignore errors listing dirs (e.g., permission denied)

                           for loc in locations_to_check:
                               try: # Check existence safely
                                   if os.path.exists(os.path.join(loc, possible_meta)):
                                       meta_exists = True; break
                               except OSError: continue # Ignore errors checking specific paths
                           if meta_exists: break # Found meta for this orphan base name

                      if not meta_exists: # If no meta found anywhere after checking all locations
                           orphaned_images.append(fname)

             if orphaned_images:
                  # Only log warning about potential orphans
                  self.logger.warning(f"Found potential orphaned image files in {base_dir}: {orphaned_images}")

        except OSError as e:
            self.logger.warning(f"Could not perform orphan check in {base_dir}: {e}")

        self.logger.info(f"Finished sort process in: {base_dir}")

    
    # ============================
    # --- Tag Summary CSV ---
    # ============================
    async def _write_tag_summaries(self, option_folder: str) -> None:
        """Writes CSV summaries for tags using SQLite data."""
        self.logger.info("Generating tag summary CSV files...");
        if not self.db_conn: self.logger.error("DB connection unavailable."); return
        async with self.tag_model_mapping_lock: tags_processed = list(self.tag_model_mapping.keys())
        if not tags_processed: self.logger.info("No tags processed, skipping CSV."); return
        for tag in tags_processed:
             sanitized_tag = self._clean_path_component(tag); tag_dir = os.path.join(option_folder, sanitized_tag)
             try: os.makedirs(tag_dir, exist_ok=True)
             except OSError as e: self.logger.error(f"Failed create CSV dir '{tag_dir}': {e}"); continue
             csv_path = os.path.join(tag_dir, f"summary_{sanitized_tag}_{datetime.now().strftime('%Y%m%d')}.csv"); csv_data = []
             try: # Query DB
                 async with self.tracking_lock: # Read lock needed? Maybe not.
                    cursor = self.db_conn.cursor()
                    cursor.execute('''SELECT T1.path, T1.url, T1.checkpoint_name, T2_All.tag FROM tracked_images T1 JOIN image_tags T_Current ON T1.image_key = T_Current.image_key AND T_Current.tag = ? LEFT JOIN image_tags T2_All ON T1.image_key = T2_All.image_key AND T2_All.tag != ?''', (tag, tag))
                    rows = cursor.fetchall()
                 processed = {} # path -> {data}
                 for path, url, cp_name, other_tag in rows:
                     if path not in processed: processed[path] = {"cp": cp_name or "Unknown", "url": url or "N/A", "others": set()}
                     if other_tag: processed[path]["others"].add(other_tag)
                 # Build CSV rows
                 for img_path, data in processed.items():
                     rel_path = img_path; # Default
                     if img_path and os.path.exists(tag_dir) and os.path.exists(img_path):
                          try: rel_path = os.path.relpath(img_path, tag_dir)
                          except ValueError: pass # Keep abs path if different drives
                     others_list = sorted(list(data["others"]))
                     if others_list: csv_data.extend([[tag, ot, data["cp"], rel_path, data["url"]] for ot in others_list])
                     else: csv_data.append([tag, "", data["cp"], rel_path, data["url"]])
             except sqlite3.Error as e: self.logger.error(f"DB query error for tag '{tag}': {e}"); continue
             if not csv_data: self.logger.info(f"No images found for tag '{tag}' summary."); continue
             # Write CSV
             try:
                 with open(csv_path, "w", newline="", encoding='utf-8') as f:
                     w = csv.writer(f); w.writerow(["Current Tag", "Previously Downloaded Tag", "Checkpoint Name", "Relative Image Path", "Download URL"]); w.writerows(csv_data)
                 self.logger.info(f"Wrote summary CSV: {csv_path}")
             except Exception as e: self.logger.error(f"Failed write CSV for '{tag}': {e}", exc_info=True)

# ===================
# --- Entry Point ---
# ===================
def main():
    cli_args = parse_arguments()
    configure_logging(cli_args.debug)
    # Set global retry counts from args before creating downloader.
    # API page fetches get a higher floor because one failed page breaks cursor pagination.
    CURRENT_RETRY_COUNT = cli_args.retries
    CURRENT_API_RETRY_COUNT = max(cli_args.retries, DEFAULT_API_RETRIES)
    is_cli = cli_args.mode is not None
    print(f"--- Civitai Downloader v{SCRIPT_VERSION} ---")
    print(f"Running in {'command-line' if is_cli else 'interactive'} mode.")
    logger.info(f"Running in {'command-line' if is_cli else 'interactive'} mode.")
    try:
        downloader = CivitaiDownloader(cli_args)
        if cli_args.repair_downloads:
            sys.exit(0 if asyncio.run(downloader.repair_downloads()) else 1)
        success = asyncio.run(downloader.run())
        if os.environ.get("CIVITAI_BATCH_EXIT_STATUS") and not success:
            sys.exit(1)
    except SystemExit:
        raise
    except KeyboardInterrupt: logger.warning("Process interrupted by user (Ctrl+C)."); print("\nProcess interrupted.")
    except Exception as main_err:
        logger.critical(f"Unhandled exception at main level: {main_err}", exc_info=True)
        print(f"\n--- UNHANDLED CRITICAL ERROR ---\nError: {main_err}\nCheck log: {log_file_path}\n----------------------")
        if cli_args.repair_downloads or os.environ.get("CIVITAI_BATCH_EXIT_STATUS"):
            sys.exit(1)
    logger.info("Script finished.")
    print("\nDownload process complete.")


if __name__ == "__main__":
    main()
