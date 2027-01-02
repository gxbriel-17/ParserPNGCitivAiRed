"""Python Controller bridging PySide6/QML UI with existing Core & QProcess engine."""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import weakref
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import (
    Property,
    QObject,
    QProcess,
    QProcessEnvironment,
    QTimer,
    Signal,
    Slot,
)
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QFileDialog, QMessageBox

from core.batch_download import (
    batch_folder,
    batch_record_valid,
    discover_urls,
    image_snapshot,
    load_manifest,
    quarantine_corrupt_manifest,
    save_manifest,
)
from core.batch_queue_store import load_batch_queue, save_batch_queue
from core.civitai_url import parse_civitai_model_url
from core.contracts import FilterPolicy, JobSpec
from core.downloader_args import build_downloader_args
from core.filter_profiles import valid_profile_name, validate_profile, validated_profiles
from core.download_presets import load_presets, validate_preset
from core.settings_store import load_settings, save_settings
from core.runtime_paths import tracking_database
from ui_qml.models import (
    AuthorBlacklistModel,
    BatchQueueModel,
    HistoryListModel,
    LogListModel,
    PromptCategoryModel,
)

APP_DIR = Path(__file__).resolve().parent.parent
REPO_DIR = APP_DIR / "CivitAI_Image_grabber_upstream"
DOWNLOADER = REPO_DIR / "civit_image_downloader.py"
ZIPPER = APP_DIR / "zip_downloads.py"
TRACKING_DATABASE = tracking_database(REPO_DIR, getattr(sys, "_parser_compiled", False))
LEGACY_SETTINGS = APP_DIR / "civitai_gui_settings.json"
IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg", ".webp", ".avif", ".gif"}

QUALITY_UI_TO_CORE = {"Оригинал (HD)": "original", "Быстрее (SD)": "sd"}
ORIENTATION_UI_TO_CORE = {"Любая": "any", "Портрет": "portrait", "Альбом": "landscape", "Квадрат": "square"}
GENDER_UI_TO_CORE = {"Любой": "any", "Только девушки": "female_only", "Только парни": "male_only"}
VERSION_DIST_LABELS = {"combined": "Общая галерея", "balanced": "Равномерно по версиям", "newest": "Сначала новые версии"}
VERSION_DIST_VALUES = {v: k for k, v in VERSION_DIST_LABELS.items()}


def resolve_settings_path() -> Path:
    local_app_data = os.environ.get("LOCALAPPDATA")
    if not local_app_data:
        return APP_DIR / "civitai_gui_settings.json"
    return Path(local_app_data) / "ParserPNGCitivAiRed" / "civitai_gui_settings.json"


def _format_eta(seconds: float) -> str:
    sec = max(0, round(seconds))
    h, rem = divmod(sec, 3600)
    m, s = divmod(rem, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"


class AppController(QObject):
    tagCatalogChanged = Signal()
    tagCatalogReady = Signal(object)
    collectionsChanged = Signal()
    collectionsReady = Signal(object)
    storageChanged = Signal()
    storageResult = Signal(str, str)
    batchStorageChanged = Signal()
    settingsChanged = Signal()
    urlStateChanged = Signal()
    modelTitleFetched = Signal(str, str)  # key, title
    runStateChanged = Signal()
    toastRequested = Signal(str, str)  # message, level

    def __init__(self, settings_path: Path | None = None, parent=None) -> None:
        super().__init__(parent)
        self._settings_path = settings_path or resolve_settings_path()
        legacy = LEGACY_SETTINGS if self._settings_path != LEGACY_SETTINGS else None
        self._settings = load_settings(self._settings_path, legacy)
        from core.tag_catalog import load_catalog
        self._tag_catalog_path = self._settings_path.parent / "image_tag_catalog.json"
        self._tag_catalog = load_catalog(self._tag_catalog_path)
        self._tag_catalog_busy = False
        self._tag_catalog_status = f"В справочнике: {len(self._tag_catalog)} тегов (пополняется из публичных галерей)"
        self.tagCatalogReady.connect(self._on_tag_catalog_ready)
        self._cdn_stats = {}
        self._last_audit_report = None
        self._collections = []
        self._collections_generation = 0
        self.collectionsReady.connect(self._on_collections_ready)
        self._storage_info = {}
        self._storage_pending = set()
        self._storage_revision = 0
        self.storageResult.connect(self._on_storage_result)
        raw_profiles = self._settings.get("filter_profiles", {})
        self._filter_profiles = validated_profiles(raw_profiles)
        self._download_presets = load_presets(self._settings.get("download_presets", {}))

        # Sub-models exposed to QML
        cfg_dir = self._settings_path.parent
        self._log_model = LogListModel(self)
        self._batch_model = BatchQueueModel(self)
        self._batch_queue_path = cfg_dir / "batch_queue.json"
        self._batch_storage_error = ""
        self._batch_storage_writable = True
        try:
            self._batch_model.restore(load_batch_queue(self._batch_queue_path))
        except (OSError, ValueError, UnicodeError) as exc:
            self._batch_storage_writable = False
            self._batch_storage_error = f"Не удалось прочитать очередь: {exc}"
            self._log_model.append(self._batch_storage_error)
        self._batch_model.queueChanged.connect(self._save_batch_queue)
        self._prompt_model = PromptCategoryModel(
            cfg_dir / "prompt_blocklist_categories.json",
            cfg_dir / "prompt_blocklist_active.json",
            self,
        )
        self._author_model = AuthorBlacklistModel(
            cfg_dir / "author_blocklist.json",
            REPO_DIR / "author_blocklist.json",
            self,
        )
        self._history_model = HistoryListModel(cfg_dir / "run_history.json", self)

        # UI / Job state
        self._url = str(self._settings.get("url", ""))
        self._output_dir = str(self._settings.get("output", str(APP_DIR / "downloads")))
        self._batch_destination = str(self._settings.get("batch_destination", "") or "")
        self._batch_source_dir = str(self._settings.get("batch_source", "") or "")
        self._api_key = ""
        self._quality = str(self._settings.get("quality", "Оригинал (HD)"))
        self._workers = int(self._settings.get("workers", 5))
        self._adaptive_workers = bool(self._settings.get("adaptive_workers", False))
        self._image_limit = str(self._settings.get("image_limit", "0"))
        self._sort = str(self._settings.get("sort", "Most Reactions"))
        self._period = str(self._settings.get("period", "AllTime"))
        self._preview_sample_size = 50
        self._global_tags = str(self._settings.get("global_tags", ""))
        raw_queries = self._settings.get("global_tag_queries", {})
        self._tag_queries = {}
        if isinstance(raw_queries, dict):
            from core.tag_search import tag_ids
            for name, query in list(raw_queries.items())[:50]:
                try:
                    if valid_profile_name(name) and query.get("mode") in ("and", "or"):
                        self._tag_queries[name] = {"ids": ", ".join(tag_ids(query["ids"])), "mode": query["mode"]}
                except (ValueError, KeyError, TypeError, AttributeError):
                    pass
        self._global_tag_mode = str(self._settings.get("global_tag_mode", "and"))
        if self._global_tag_mode not in ("and", "or"):
            self._global_tag_mode = "and"
        self._version_distribution = VERSION_DIST_LABELS.get(
            str(self._settings.get("version_distribution", "combined")),
            "Общая галерея",
        )
        self._batch_version_distribution = VERSION_DIST_LABELS.get(
            str(self._settings.get("batch_version_distribution", "combined")), "Общая галерея")
        self._base_models = str(self._settings.get("base_models", ""))
        self._username = str(self._settings.get("username", ""))
        self._tag_ids = str(self._settings.get("tag_ids", ""))
        levels = self._settings.get("browsing_levels", [1, 2, 4, 8, 16])
        self._browsing_levels = {int(x) for x in levels} if isinstance(levels, list) else {1, 2, 4, 8, 16}

        self._redownload = False
        self._restart_scan = False
        self._verify_existing_posts = bool(self._settings.get("verify_existing_posts", False))
        self._save_meta = bool(self._settings.get("save_meta", False))
        self._create_zip = bool(self._settings.get("create_zip", False))

        self._orientation = str(self._settings.get("orientation", "Любая"))
        self._gender = str(self._settings.get("gender", "Любой"))
        self._strict_gender = bool(self._settings.get("strict_gender", False))
        self._min_width = str(self._settings.get("min_width", "0"))
        self._min_height = str(self._settings.get("min_height", "0"))
        self._min_reactions = str(self._settings.get("min_reactions", "0"))
        self._require_meta = bool(self._settings.get("require_meta", False))
        self._include_words = str(self._settings.get("include_words", ""))
        self._exclude_words = str(self._settings.get("exclude_words", ""))
        self._skip_prompt_blacklist = bool(self._settings.get("skip_buzz", True))
        self._skip_author_blacklist = bool(self._settings.get("skip_author_blacklist", True))

        self._dark_mode = bool(self._settings.get("dark_mode", False))
        self._animations_enabled = bool(self._settings.get("animations_enabled", True))

        # URL parsed state
        self._url_valid = False
        self._detected_model_id = ""
        self._detected_version_id = ""
        self._model_title = ""
        self._resolved_titles: dict[tuple[str, str], str] = {}
        self._lookup_seq = 0
        self.modelTitleFetched.connect(self._on_model_title_fetched)

        # Runtime process state
        self._process: QProcess | None = None
        self._stdout_buf = ""
        self._running = False
        self._cancel_requested = False
        self._current_operation = "Ожидание"
        self._status_text = "Вставьте ссылку на модель Civitai для начала."
        self._progress_value = 0.0
        self._progress_max = 100.0
        self._progress_indeterminate = False
        self._downloaded_count = 0
        self._skipped_count = 0
        self._error_count = 0
        self._api_items_count = 0
        self._stage_name = "Подготовка"
        self._stage_done = 0
        self._stage_total = 0
        self._stage_rate = 0.0
        self._primary_count = 0
        self._page_count = 0
        self._primary_limit = 0
        self._filter_stats = {"blacklist": {}, "gender": {}, "unknown": 0, "mixed": 0, "empty": 0, "other": 0}
        self._filter_summary_received = False
        self._eta_text = ""
        self._run_started_at = 0.0
        self._finished_at = 0.0
        self._run_mode = ""  # "single" | "repair" | "batch" | "zip"
        self._pending_zip_args: list[str] | None = None
        self._current_run_meta: dict = {}

        # Batch execution state
        self._batch_dest: Path | None = None
        self._batch_manifest: dict | None = None
        self._batch_indices: list[int] = []
        self._batch_updating = False
        self._batch_pos = 0
        self._batch_job: JobSpec | None = None
        self._batch_active_row = -1
        self._batch_active_folder: Path | None = None
        self._batch_active_key = ""
        self._batch_primary_before = 0

        self._parse_url_now(trigger_lookup=False)
        self._autosave_timer = QTimer(self)
        self._autosave_timer.setSingleShot(True)
        self._autosave_timer.setInterval(300)
        self._autosave_timer.timeout.connect(self.saveSettings)
        self.settingsChanged.connect(self._schedule_autosave)
        self.urlStateChanged.connect(self._schedule_autosave)
        app = QGuiApplication.instance()
        if app is not None:
            app.aboutToQuit.connect(self.saveSettings)

    @Slot()
    def _schedule_autosave(self) -> None:
        self._autosave_timer.start()

    @Property(str, notify=batchStorageChanged)
    def batchStorageStatus(self) -> str:
        return self._batch_storage_error or "Список сохраняется автоматически"

    @Slot()
    def _save_batch_queue(self) -> None:
        if not self._batch_storage_writable:
            return
        try:
            rows = [{"url": item.url, "title": item.title, "status": item.status,
                     "files_count": item.files_count} for item in self._batch_model.items()]
            save_batch_queue(self._batch_queue_path, rows)
            if self._batch_storage_error:
                self._batch_storage_error = ""
                self.batchStorageChanged.emit()
        except (OSError, ValueError, UnicodeError) as exc:
            self._batch_storage_error = f"Не удалось сохранить очередь: {exc}"
            self._log_model.append(self._batch_storage_error)
            self.batchStorageChanged.emit()

    # ---- Properties ----
    @Property(QObject, constant=True)
    def logModel(self) -> LogListModel:
        return self._log_model

    @Property(QObject, constant=True)
    def batchModel(self) -> BatchQueueModel:
        return self._batch_model

    @Property(QObject, constant=True)
    def promptModel(self) -> PromptCategoryModel:
        return self._prompt_model

    @Property(QObject, constant=True)
    def authorModel(self) -> AuthorBlacklistModel:
        return self._author_model

    @Property(QObject, constant=True)
    def historyModel(self) -> HistoryListModel:
        return self._history_model

    @Property(bool, notify=settingsChanged)
    def darkMode(self) -> bool:
        return self._dark_mode

    @darkMode.setter
    def darkMode(self, val: bool) -> None:
        if self._dark_mode != bool(val):
            self._dark_mode = bool(val)
            self.settingsChanged.emit()
            self.saveSettings()

    @Property(bool, notify=settingsChanged)
    def animationsEnabled(self) -> bool:
        return self._animations_enabled

    @animationsEnabled.setter
    def animationsEnabled(self, val: bool) -> None:
        if self._animations_enabled != bool(val):
            self._animations_enabled = bool(val)
            self.settingsChanged.emit()
            self.saveSettings()

    @Property(str, notify=urlStateChanged)
    def url(self) -> str:
        return self._url

    @url.setter
    def url(self, val: str) -> None:
        if self._url != val:
            self._url = val
            self._parse_url_now(trigger_lookup=True)
            self.urlStateChanged.emit()
            self._schedule_autosave()

    @Property(bool, notify=urlStateChanged)
    def urlValid(self) -> bool:
        return self._url_valid

    @Property(str, notify=urlStateChanged)
    def detectedModelId(self) -> str:
        return self._detected_model_id

    @Property(str, notify=urlStateChanged)
    def detectedVersionId(self) -> str:
        return self._detected_version_id

    @Property(str, notify=urlStateChanged)
    def modelTitle(self) -> str:
        return self._model_title

    @Property(str, notify=settingsChanged)
    def outputDir(self) -> str:
        return self._output_dir

    @outputDir.setter
    def outputDir(self, val: str) -> None:
        if self._output_dir != val:
            self._output_dir = val
            self.settingsChanged.emit()

    @Slot()
    def openBatchOutputFolder(self) -> None:
        folder = Path(self.batchOutputDir.strip() or APP_DIR / "downloads")
        folder.mkdir(parents=True, exist_ok=True)
        if sys.platform == "win32":
            os.startfile(str(folder))
        else:
            subprocess.Popen(["xdg-open", str(folder)])

    @Slot()
    def browseBatchSourceFolder(self) -> None:
        chosen = QFileDialog.getExistingDirectory(None, "Выберите папку с моделями для поиска", self.batchSourceDir or str(APP_DIR))
        if chosen:
            self._batch_source_dir = chosen
            self.settingsChanged.emit()

    @Property(str, notify=settingsChanged)
    def batchOutputDir(self) -> str:
        return self._batch_destination or self._output_dir

    @Property(bool, notify=settingsChanged)
    def batchUsesMainFolder(self) -> bool:
        return not bool(self._batch_destination)

    @Property(str, notify=settingsChanged)
    def batchSourceDir(self) -> str:
        return self._batch_source_dir or str(Path(self._output_dir.strip() or APP_DIR / "downloads") / "Model_ID_Search")

    @Slot(str)
    def setBatchOutputDir(self, path: str) -> None:
        self._batch_destination = path.strip()
        self.settingsChanged.emit()

    @Slot()
    def useMainBatchFolder(self) -> None:
        self._batch_destination = ""
        self.settingsChanged.emit()

    @Slot()
    def browseBatchFolder(self) -> None:
        chosen = QFileDialog.getExistingDirectory(None, "Папка назначения пакетной загрузки", self.batchOutputDir or str(APP_DIR))
        if chosen:
            self.setBatchOutputDir(chosen)

    @Property(str, notify=settingsChanged)
    def apiKey(self) -> str:
        return self._api_key

    @apiKey.setter
    def apiKey(self, val: str) -> None:
        if self._api_key != val:
            self._api_key = val
            self.settingsChanged.emit()

    @Property(bool, notify=settingsChanged)
    def hasApiKey(self) -> bool:
        return bool(self._api_key.strip())

    @Property(str, notify=settingsChanged)
    def quality(self) -> str:
        return self._quality

    @quality.setter
    def quality(self, val: str) -> None:
        if self._quality != val:
            self._quality = val
            self.settingsChanged.emit()

    @Property(bool, notify=settingsChanged)
    def adaptiveWorkers(self):
        return self._adaptive_workers

    @adaptiveWorkers.setter
    def adaptiveWorkers(self, value):
        if self._adaptive_workers != bool(value):
            self._adaptive_workers = bool(value)
            self.settingsChanged.emit()

    @Property(int, notify=settingsChanged)
    def workers(self) -> int:
        return self._workers

    @workers.setter
    def workers(self, val: int) -> None:
        v = max(1, min(16, int(val)))
        if self._workers != v:
            self._workers = v
            self.settingsChanged.emit()

    @Property(str, notify=settingsChanged)
    def imageLimit(self) -> str:
        return self._image_limit

    @imageLimit.setter
    def imageLimit(self, val: str) -> None:
        if self._image_limit != val:
            self._image_limit = val
            self.settingsChanged.emit()

    @Property(str, notify=settingsChanged)
    def sort(self) -> str:
        return self._sort

    @sort.setter
    def sort(self, val: str) -> None:
        if self._sort != val:
            self._sort = val
            self.settingsChanged.emit()

    @Property(str, notify=settingsChanged)
    def period(self) -> str:
        return self._period

    @period.setter
    def period(self, val: str) -> None:
        if self._period != val:
            self._period = val
            self.settingsChanged.emit()

    @Property(str, notify=settingsChanged)
    def globalTags(self):
        return self._global_tags

    @globalTags.setter
    def globalTags(self, value):
        if self._global_tags != value:
            self._global_tags = value
            self.settingsChanged.emit()

    @Property(str, notify=settingsChanged)
    def globalTagMode(self):
        return self._global_tag_mode

    @globalTagMode.setter
    def globalTagMode(self, value):
        if value in ("and", "or") and self._global_tag_mode != value:
            self._global_tag_mode = value
            self.settingsChanged.emit()

    @Property(str, notify=settingsChanged)
    def batchVersionDistribution(self):
        return self._batch_version_distribution

    @batchVersionDistribution.setter
    def batchVersionDistribution(self, value):
        if value in VERSION_DIST_VALUES and value != self._batch_version_distribution:
            self._batch_version_distribution = value
            self.settingsChanged.emit()

    @Property(str, notify=settingsChanged)
    def versionDistribution(self) -> str:
        return self._version_distribution

    @versionDistribution.setter
    def versionDistribution(self, val: str) -> None:
        if self._version_distribution != val:
            self._version_distribution = val
            self.settingsChanged.emit()

    @Property(str, notify=settingsChanged)
    def baseModels(self) -> str:
        return self._base_models

    @baseModels.setter
    def baseModels(self, val: str) -> None:
        if self._base_models != val:
            self._base_models = val
            self.settingsChanged.emit()

    @Property(str, notify=settingsChanged)
    def username(self) -> str:
        return self._username

    @username.setter
    def username(self, val: str) -> None:
        if self._username != val:
            self._username = val
            self.settingsChanged.emit()

    @Property(str, notify=settingsChanged)
    def tagIds(self) -> str:
        return self._tag_ids

    @tagIds.setter
    def tagIds(self, val: str) -> None:
        if self._tag_ids != val:
            self._tag_ids = val
            self.settingsChanged.emit()

    @Property(bool, notify=settingsChanged)
    def redownload(self) -> bool:
        return self._redownload

    @redownload.setter
    def redownload(self, val: bool) -> None:
        if self._redownload != bool(val):
            self._redownload = bool(val)
            self.settingsChanged.emit()

    @Property(bool, notify=settingsChanged)
    def restartScan(self) -> bool:
        return self._restart_scan

    @restartScan.setter
    def restartScan(self, val: bool) -> None:
        if self._restart_scan != bool(val):
            self._restart_scan = bool(val)
            self.settingsChanged.emit()

    @Property(bool, notify=settingsChanged)
    def verifyExistingPosts(self) -> bool:
        return self._verify_existing_posts

    @verifyExistingPosts.setter
    def verifyExistingPosts(self, val: bool) -> None:
        if self._verify_existing_posts != bool(val):
            self._verify_existing_posts = bool(val)
            self.settingsChanged.emit()

    @Property(bool, notify=settingsChanged)
    def saveMeta(self) -> bool:
        return self._save_meta

    @saveMeta.setter
    def saveMeta(self, val: bool) -> None:
        if self._save_meta != bool(val):
            self._save_meta = bool(val)
            self.settingsChanged.emit()

    @Property(bool, notify=settingsChanged)
    def createZip(self) -> bool:
        return self._create_zip

    @createZip.setter
    def createZip(self, val: bool) -> None:
        if self._create_zip != bool(val):
            self._create_zip = bool(val)
            self.settingsChanged.emit()

    @Property(str, notify=settingsChanged)
    def orientation(self) -> str:
        return self._orientation

    @orientation.setter
    def orientation(self, val: str) -> None:
        if self._orientation != val:
            self._orientation = val
            self.settingsChanged.emit()

    @Property(str, notify=settingsChanged)
    def gender(self) -> str:
        return self._gender

    @gender.setter
    def gender(self, val: str) -> None:
        if self._gender != val:
            self._gender = val
            self.settingsChanged.emit()

    @Property(bool, notify=settingsChanged)
    def strictGender(self) -> bool:
        return self._strict_gender

    @strictGender.setter
    def strictGender(self, val: bool) -> None:
        if self._strict_gender != bool(val):
            self._strict_gender = bool(val)
            self.settingsChanged.emit()

    @Property(str, notify=settingsChanged)
    def minWidth(self) -> str:
        return self._min_width

    @minWidth.setter
    def minWidth(self, val: str) -> None:
        if self._min_width != val:
            self._min_width = val
            self.settingsChanged.emit()

    @Property(str, notify=settingsChanged)
    def minHeight(self) -> str:
        return self._min_height

    @minHeight.setter
    def minHeight(self, val: str) -> None:
        if self._min_height != val:
            self._min_height = val
            self.settingsChanged.emit()

    @Property(str, notify=settingsChanged)
    def minReactions(self) -> str:
        return self._min_reactions

    @minReactions.setter
    def minReactions(self, val: str) -> None:
        if self._min_reactions != val:
            self._min_reactions = val
            self.settingsChanged.emit()

    @Property(bool, notify=settingsChanged)
    def requireMeta(self) -> bool:
        return self._require_meta

    @requireMeta.setter
    def requireMeta(self, val: bool) -> None:
        if self._require_meta != bool(val):
            self._require_meta = bool(val)
            self.settingsChanged.emit()

    @Property(str, notify=settingsChanged)
    def includeWords(self) -> str:
        return self._include_words

    @includeWords.setter
    def includeWords(self, val: str) -> None:
        if self._include_words != val:
            self._include_words = val
            self.settingsChanged.emit()

    @Property(str, notify=settingsChanged)
    def excludeWords(self) -> str:
        return self._exclude_words

    @excludeWords.setter
    def excludeWords(self, val: str) -> None:
        if self._exclude_words != val:
            self._exclude_words = val
            self.settingsChanged.emit()

    @Property(bool, notify=settingsChanged)
    def skipPromptBlacklist(self) -> bool:
        return self._skip_prompt_blacklist

    @skipPromptBlacklist.setter
    def skipPromptBlacklist(self, val: bool) -> None:
        if self._skip_prompt_blacklist != bool(val):
            self._skip_prompt_blacklist = bool(val)
            self.settingsChanged.emit()

    @Property(bool, notify=settingsChanged)
    def skipAuthorBlacklist(self) -> bool:
        return self._skip_author_blacklist

    @skipAuthorBlacklist.setter
    def skipAuthorBlacklist(self, val: bool) -> None:
        if self._skip_author_blacklist != bool(val):
            self._skip_author_blacklist = bool(val)
            self.settingsChanged.emit()

    # Run state properties
    @Property(bool, notify=runStateChanged)
    def running(self) -> bool:
        return self._running

    @Property(str, notify=runStateChanged)
    def currentOperation(self) -> str:
        return self._current_operation

    @Property(str, notify=runStateChanged)
    def statusText(self) -> str:
        return self._status_text

    @Property(float, notify=runStateChanged)
    def progressValue(self) -> float:
        return self._progress_value

    @Property(float, notify=runStateChanged)
    def progressMax(self) -> float:
        return self._progress_max

    @Property(bool, notify=runStateChanged)
    def progressIndeterminate(self) -> bool:
        return self._progress_indeterminate

    @Property(int, notify=runStateChanged)
    def downloadedCount(self) -> int:
        return self._downloaded_count

    @Property(int, notify=runStateChanged)
    def skippedCount(self) -> int:
        return self._skipped_count

    @Property(str, notify=runStateChanged)
    def filterSummary(self) -> str:
        stats = self._filter_stats
        parts = []
        for key, label in (("blacklist", "Промпты"), ("gender", "Пол")):
            for name, count in stats[key].items():
                parts.append(f"{label} · {name}: {count}")
        for key, label in (("unknown", "Пол неизвестен"), ("mixed", "Смешанные маркеры"),
                           ("empty", "Пустой промпт"), ("other", "Другие фильтры")):
            if stats[key]:
                parts.append(f"{label}: {stats[key]}")
        return "  ·  ".join(parts) if parts else ""

    def _merge_filter_summary(self, raw) -> None:
        if self._filter_summary_received or not isinstance(raw, dict):
            return
        self._filter_summary_received = True
        for key in ("blacklist", "gender"):
            values = raw.get(key)
            if isinstance(values, dict):
                for name, count in values.items():
                    if isinstance(name, str) and type(count) is int and count > 0:
                        label = name[:80]
                        self._filter_stats[key][label] = self._filter_stats[key].get(label, 0) + count
        for key in ("unknown", "mixed", "empty", "other"):
            count = raw.get(key)
            if type(count) is int and count > 0:
                self._filter_stats[key] += count

    @Property(int, notify=runStateChanged)
    def errorCount(self) -> int:
        return self._error_count

    @Property(str, notify=runStateChanged)
    def etaText(self) -> str:
        return self._eta_text

    @Property(str, notify=runStateChanged)
    def stageName(self) -> str:
        return self._stage_name

    @Property(int, notify=runStateChanged)
    def stageDone(self) -> int:
        return self._stage_done

    @Property(int, notify=runStateChanged)
    def stageTotal(self) -> int:
        return self._stage_total

    @Property(float, notify=runStateChanged)
    def stageRate(self) -> float:
        return self._stage_rate

    @Property(int, notify=runStateChanged)
    def apiItemsCount(self) -> int:
        return self._api_items_count

    @Property(int, notify=runStateChanged)
    def pageCount(self) -> int:
        return self._page_count

    @Property(int, notify=runStateChanged)
    def primaryCount(self) -> int:
        return self._primary_count

    @Property(int, notify=runStateChanged)
    def primaryLimit(self) -> int:
        return self._primary_limit

    @Property(int, notify=runStateChanged)
    def carouselExtraCount(self) -> int:
        return max(0, self._downloaded_count - self._primary_count)

    @Property(int, notify=runStateChanged)
    def batchDone(self) -> int:
        return self._batch_pos if self._run_mode == "batch" else 0

    @Property(int, notify=runStateChanged)
    def batchTotal(self) -> int:
        return len(self._batch_indices) if self._run_mode == "batch" else 0

    @Property(int, notify=runStateChanged)
    def elapsedSeconds(self) -> int:
        end = self._finished_at or time.monotonic()
        return max(0, int(end - self._run_started_at)) if self._run_started_at else 0

    @Property(float, notify=runStateChanged)
    def downloadRate(self) -> float:
        return self._downloaded_count / max(1, self.elapsedSeconds)

    @Slot()
    def refreshRunClock(self) -> None:
        if self._running:
            self.runStateChanged.emit()

    @Property(str, notify=runStateChanged)
    def progressPercentText(self) -> str:
        if self._progress_indeterminate and self._running:
            return "…"
        if self._progress_max <= 0:
            return "0%"
        pct = max(0, min(100, round(self._progress_value * 100.0 / self._progress_max)))
        return f"{pct}%"

    @Property(str, notify=runStateChanged)
    def elapsedText(self) -> str:
        if self._run_started_at <= 0 or (not self._running and self._downloaded_count == 0 and self._error_count == 0):
            return ""
        return _format_eta(time.monotonic() - self._run_started_at)

    @Property(str, notify=settingsChanged)
    def settingsFilePath(self) -> str:
        return str(self._settings_path)

    # ---- Browsing level helpers ----
    @Slot(int, result=bool)
    def hasLevel(self, level: int) -> bool:
        return level in self._browsing_levels

    @Slot(int, bool)
    def setLevel(self, level: int, enabled: bool) -> None:
        if enabled:
            self._browsing_levels.add(level)
        else:
            self._browsing_levels.discard(level)
        self.settingsChanged.emit()

    @Slot("QVariantList")
    def setLevelPreset(self, levels: list) -> None:
        self._browsing_levels = {int(x) for x in levels}
        self.settingsChanged.emit()

    @Property("QStringList", notify=settingsChanged)
    def downloadPresets(self):
        return sorted(self._download_presets, key=str.casefold)

    @Slot(str, result=bool)
    def saveDownloadPreset(self, name):
        try:
            if not valid_profile_name(name) or (name not in self._download_presets and len(self._download_presets) >= 30):
                raise ValueError("Некорректное имя или достигнут предел пресетов.")
            self.saveSettings()
            snapshot = {**self._settings, **self._profile_snapshot()}
            self._download_presets[name.strip()] = validate_preset(snapshot)
            self.saveSettings()
            self.settingsChanged.emit()
            return True
        except (ValueError, TypeError) as exc:
            self.toastRequested.emit(str(exc), "error")
            return False

    @Slot(str, result=bool)
    def applyDownloadPreset(self, name):
        preset = self._download_presets.get(name)
        if not preset:
            return False
        self.setLevelPreset(preset["browsing_levels"])
        mapping = {"orientation": "orientation", "gender": "gender", "strict_gender": "strictGender",
                   "min_width": "minWidth", "min_height": "minHeight", "min_reactions": "minReactions",
                   "require_meta": "requireMeta", "skip_buzz": "skipPromptBlacklist",
                   "skip_author_blacklist": "skipAuthorBlacklist", "verify_existing_posts": "verifyExistingPosts",
                   "include_words": "includeWords", "exclude_words": "excludeWords", "quality": "quality",
                   "sort": "sort", "period": "period", "image_limit": "imageLimit",
                   "base_models": "baseModels", "username": "username", "tag_ids": "tagIds",
                   "workers": "workers", "adaptive_workers": "adaptiveWorkers",
                   "save_meta": "saveMeta", "create_zip": "createZip"}
        for key, prop in mapping.items():
            if key in preset:
                setattr(self, prop, preset[key])
        if "version_distribution" in preset:
            self.versionDistribution = VERSION_DIST_LABELS[preset["version_distribution"]]
        self.saveSettings()
        return True

    @Slot(str, result=bool)
    def deleteDownloadPreset(self, name):
        if name not in self._download_presets:
            return False
        del self._download_presets[name]
        self.saveSettings()
        self.settingsChanged.emit()
        return True

    @Slot(str, str, result=bool)
    def renameDownloadPreset(self, old, new):
        new = new.strip()
        if old not in self._download_presets or not valid_profile_name(new) or new in self._download_presets:
            return False
        self._download_presets[new] = self._download_presets.pop(old)
        self.saveSettings()
        self.settingsChanged.emit()
        return True

    @Slot(str)
    def exportDownloadPreset(self, name):
        if name not in self._download_presets:
            return
        path, _ = QFileDialog.getSaveFileName(None, "Экспорт пресета", name + ".json", "JSON (*.json)")
        if path:
            try:
                Path(path).write_text(json.dumps({"name": name, "settings": self._download_presets[name]},
                                                 ensure_ascii=False, indent=2), encoding="utf-8")
            except OSError as exc:
                self.toastRequested.emit(str(exc), "error")

    @Slot()
    def importDownloadPreset(self):
        path, _ = QFileDialog.getOpenFileName(None, "Импорт пресета", "", "JSON (*.json)")
        if not path:
            return
        try:
            source = Path(path)
            if source.stat().st_size > 100000:
                raise ValueError("Файл пресета слишком большой.")
            raw = json.loads(source.read_text(encoding="utf-8"))
            name = raw["name"]
            if not valid_profile_name(name) or name in self._download_presets or len(self._download_presets) >= 30:
                raise ValueError("Имя пресета занято или недопустимо.")
            self._download_presets[name.strip()] = validate_preset(raw["settings"])
            self.saveSettings()
            self.settingsChanged.emit()
        except (OSError, ValueError, TypeError, KeyError) as exc:
            self.toastRequested.emit(str(exc), "error")

    @Property("QStringList", notify=settingsChanged)
    def filterProfiles(self) -> list[str]:
        return sorted(self._filter_profiles, key=str.casefold)

    def _profile_snapshot(self) -> dict:
        return {
            "browsing_levels": sorted(self._browsing_levels),
            "orientation": self.orientation, "gender": self.gender, "strict_gender": self.strictGender,
            "min_width": self.minWidth, "min_height": self.minHeight, "min_reactions": self.minReactions,
            "require_meta": self.requireMeta, "include_words": self.includeWords, "exclude_words": self.excludeWords,
            "skip_buzz": self.skipPromptBlacklist, "skip_author_blacklist": self.skipAuthorBlacklist,
            "verify_existing_posts": self.verifyExistingPosts,
        }

    def _profile_name(self, name: str) -> str:
        return next((key for key in self._filter_profiles if key.casefold() == name.strip().casefold()), "")

    @Slot(str, result=bool)
    def saveFilterProfile(self, name: str) -> bool:
        name = name.strip()
        existing = self._profile_name(name)
        try:
            if not valid_profile_name(name) or (not existing and len(self._filter_profiles) >= 30):
                raise ValueError("Укажите допустимое имя до 60 символов. Максимум 30 профилей.")
            profile = validate_profile(self._profile_snapshot())
        except (TypeError, ValueError) as exc:
            self.toastRequested.emit(str(exc), "warning")
            return False
        previous = dict(self._filter_profiles)
        self._filter_profiles[existing or name] = profile
        if not self.saveSettings():
            self._filter_profiles = previous
            return False
        self.settingsChanged.emit()
        return True

    @Slot(str, result=bool)
    def deleteFilterProfile(self, name: str) -> bool:
        key = self._profile_name(name)
        if not key:
            return False
        previous = self._filter_profiles.pop(key)
        if not self.saveSettings():
            self._filter_profiles[key] = previous
            return False
        self.settingsChanged.emit()
        return True

    @Slot(str, result=bool)
    def applyFilterProfile(self, name: str) -> bool:
        profile = self._filter_profiles.get(self._profile_name(name))
        if not profile:
            return False
        self.setLevelPreset(profile["browsing_levels"])
        for key, prop in {
            "orientation": "orientation", "gender": "gender", "strict_gender": "strictGender",
            "min_width": "minWidth", "min_height": "minHeight", "min_reactions": "minReactions",
            "require_meta": "requireMeta", "include_words": "includeWords", "exclude_words": "excludeWords",
            "skip_buzz": "skipPromptBlacklist", "skip_author_blacklist": "skipAuthorBlacklist",
            "verify_existing_posts": "verifyExistingPosts",
        }.items():
            setattr(self, prop, profile[key])
        return self.saveSettings()

    @Slot()
    def resetAdditionalFilters(self) -> None:
        self.minWidth = self.minHeight = self.minReactions = "0"
        self.requireMeta = False
        self.includeWords = self.excludeWords = ""
        self.saveSettings()

    @Property(int, notify=storageChanged)
    def storageRevision(self) -> int:
        return self._storage_revision

    @Slot(str, result=str)
    def storageInfo(self, path: str) -> str:
        path = path.strip()
        if path in self._storage_pending:
            return "Проверяем свободное место…"
        return self._storage_info.get(path, "Свободное место ещё не проверено")

    @Slot(str, result=str)
    def outputPathPreview(self, path: str) -> str:
        return os.path.abspath(os.path.expanduser(path.strip() or str(APP_DIR / "downloads")))

    @Slot(str)
    def inspectStorage(self, path: str) -> None:
        path = path.strip()
        if not path or path in self._storage_pending:
            return
        self._storage_pending.add(path)
        self._storage_revision += 1
        self.storageChanged.emit()
        ref = weakref.ref(self)
        try:
            primary = max(0, int(self._image_limit or "0"))
        except (TypeError, ValueError):
            primary = 0
        workers, zip_enabled = self._workers, self._create_zip

        def worker():
            try:
                import sqlite3
                from core.disk_budget import estimate_space
                folder = Path(path).expanduser().absolute()
                while not folder.exists() and folder.parent != folder:
                    folder = folder.parent
                if not folder.is_dir():
                    raise OSError("Путь не является папкой")
                batch_db = Path(path).expanduser().absolute() / ".batch-tracking.sqlite3"
                database = batch_db if batch_db.is_file() else TRACKING_DATABASE
                estimate = estimate_space(folder, primary, workers, zip_enabled, database)
                def size(value):
                    return f"{value / (1024 ** 3):.2f} ГиБ" if value is not None else "неизвестно"
                message = (f"Свободно {size(estimate['free'])} · Основные {size(estimate['primary'])} · "
                           f"Временные {size(estimate['temporary'])} · Карусели неизвестны")
                if zip_enabled:
                    message += f" · ZIP {size(estimate['zip'])}"
                message += f" · По {estimate['sample']} файлам"
            except (OSError, ValueError, sqlite3.Error) as exc:
                message = f"Не удалось проверить место: {exc}"
            target = ref()
            if target is not None:
                try:
                    target.storageResult.emit(path, message)
                except RuntimeError:
                    pass

        threading.Thread(target=worker, daemon=True).start()

    @Slot(str, str)
    def _on_storage_result(self, path: str, message: str) -> None:
        self._storage_pending.discard(path)
        if len(self._storage_info) >= 32:
            self._storage_info.clear()
        self._storage_info[path] = message
        self._storage_revision += 1
        self.storageChanged.emit()

    @Slot(str)
    def copyText(self, text: str) -> None:
        clipboard = QGuiApplication.clipboard()
        if clipboard:
            clipboard.setText(text)
            self.toastRequested.emit("Путь скопирован", "info")

    # ---- URL parsing & async model title lookup ----
    def _parse_url_now(self, *, trigger_lookup: bool) -> None:
        raw = self._url.strip()
        if not raw:
            self._url_valid = False
            self._detected_model_id = ""
            self._detected_version_id = ""
            self._model_title = ""
            return
        try:
            model_id, version_id, _ = parse_civitai_model_url(raw)
        except ValueError:
            self._url_valid = False
            self._detected_model_id = ""
            self._detected_version_id = ""
            self._model_title = ""
            return
        self._url_valid = True
        self._detected_model_id = model_id
        self._detected_version_id = version_id or ""
        cached = self._resolved_titles.get((model_id, self._detected_version_id))
        if cached:
            self._model_title = cached
        elif trigger_lookup:
            self._model_title = ""
            self._lookup_seq += 1
            seq = self._lookup_seq
            api_key = self._api_key.strip()
            self_ref = weakref.ref(self)
            threading.Thread(
                target=self._fetch_title_worker,
                args=(self_ref, seq, model_id, version_id, api_key),
                daemon=True,
            ).start()

    @staticmethod
    def _fetch_title_worker(self_ref: weakref.ref[AppController], seq: int, model_id: str, version_id: str | None, api_key: str) -> None:
        try:
            from core.model_title import fetch_civitai_folder_title
            title = fetch_civitai_folder_title(model_id, version_id, api_key)
            target = self_ref()
            if target is not None and title and seq == target._lookup_seq:
                target.modelTitleFetched.emit(f"{model_id}:{version_id or ''}", title)
        except (OSError, ValueError, TypeError, AttributeError, RuntimeError):
            pass

    @Slot(str, str)
    def _on_model_title_fetched(self, key: str, title: str) -> None:
        mid, _, vid = key.partition(":")
        self._resolved_titles[(mid, vid)] = title
        if self._detected_model_id == mid and self._detected_version_id == vid:
            self._model_title = title
            self.urlStateChanged.emit()

    # ---- Settings persistence ----
    @Slot(result=bool)
    def saveSettings(self) -> bool:
        self._autosave_timer.stop()

        def numeric(value: str, key: str, maximum: int | None = None) -> str:
            # An empty editor means zero. Preserve the last valid value while
            # an incomplete or out-of-range value is being edited.
            try:
                number = int(value.strip() or "0")
                if number < 0 or (maximum is not None and number > maximum):
                    raise ValueError
                return str(number)
            except ValueError:
                return str(self._settings.get(key, "0"))

        candidate = {**self._settings,
            "filter_profiles": self._filter_profiles,
            "download_presets": self._download_presets,
            "url": self._url.strip(),
            "output": self._output_dir.strip(),
            "batch_destination": self._batch_destination,
            "batch_source": self._batch_source_dir,
            "quality": self._quality,
            "workers": self._workers,
            "adaptive_workers": self._adaptive_workers,
            "image_limit": numeric(self._image_limit, "image_limit", 100000),
            "sort": self._sort,
            "period": self._period,
            "version_distribution": VERSION_DIST_VALUES.get(self._version_distribution, "combined"),
            "batch_version_distribution": VERSION_DIST_VALUES.get(self._batch_version_distribution, "combined"),
            "global_tags": self._global_tags,
            "global_tag_queries": self._tag_queries,
            "global_tag_mode": self._global_tag_mode,
            "verify_existing_posts": self._verify_existing_posts,
            "base_models": self._base_models.strip(),
            "username": self._username.strip(),
            "tag_ids": self._tag_ids.strip(),
            "browsing_levels": sorted(self._browsing_levels) or [1],
            "orientation": self._orientation,
            "gender": self._gender,
            "strict_gender": self._strict_gender,
            "min_width": numeric(self._min_width, "min_width"),
            "min_height": numeric(self._min_height, "min_height"),
            "min_reactions": numeric(self._min_reactions, "min_reactions"),
            "require_meta": self._require_meta,
            "save_meta": self._save_meta,
            "create_zip": self._create_zip,
            "include_words": self._include_words.strip(),
            "exclude_words": self._exclude_words.strip(),
            "skip_buzz": self._skip_prompt_blacklist,
            "skip_author_blacklist": self._skip_author_blacklist,
            "dark_mode": self._dark_mode,
            "animations_enabled": self._animations_enabled,
        }
        try:
            self._settings = save_settings(self._settings_path, candidate)
            return True
        except (OSError, ValueError, TypeError) as exc:
            self.toastRequested.emit(f"Ошибка сохранения настроек: {exc}", "error")
            return False

    def loadWindowGeometry(self) -> str:
        return str(self._settings.get("window_geometry", "")).strip()

    @Slot(str)
    def saveWindowGeometry(self, geom: str) -> None:
        if re.fullmatch(r"\d{3,4}x\d{3,4}(?:[+-]\d+[+-]\d+)?", geom.strip()):
            try:
                self._settings = save_settings(self._settings_path, {**self._settings, "window_geometry": geom.strip()})
            except (OSError, ValueError, TypeError):
                pass

    # ---- Utilities / Dialogs ----
    @Slot(result=str)
    def pasteUrlFromClipboard(self) -> str:
        cb = QGuiApplication.clipboard()
        text = cb.text().strip() if cb else ""
        if text:
            self.url = text
        return text

    @Slot(result=str)
    def clipboardText(self) -> str:
        cb = QGuiApplication.clipboard()
        return cb.text() if cb else ""

    @Slot()
    def browseOutputFolder(self) -> None:
        chosen = QFileDialog.getExistingDirectory(None, "Выберите папку сохранения", self._output_dir or str(APP_DIR))
        if chosen:
            self.outputDir = chosen
            self.saveSettings()

    @Slot()
    def openOutputFolder(self) -> None:
        folder = Path(self._output_dir.strip() or APP_DIR / "downloads")
        folder.mkdir(parents=True, exist_ok=True)
        if sys.platform == "win32":
            os.startfile(str(folder))
        else:
            subprocess.Popen(["xdg-open", str(folder)])

    @Slot()
    def exportLogDialog(self) -> None:
        path, _ = QFileDialog.getSaveFileName(None, "Экспорт журнала", "civitai_log.log", "Log (*.log);;Text (*.txt)")
        if path:
            Path(path).write_text(self.logModel.export_text(), encoding="utf-8")
            self.toastRequested.emit(f"Журнал сохранён: {Path(path).name}", "success")

    @Slot()
    def importPromptBlacklistDialog(self) -> None:
        path, _ = QFileDialog.getOpenFileName(None, "Импорт категорий промптов", "", "JSON (*.json)")
        if path:
            try:
                self.promptModel.import_json(Path(path))
                self.toastRequested.emit("Чёрный список промптов импортирован.", "success")
            except (OSError, ValueError, TypeError, KeyError, RuntimeError) as exc:
                self.toastRequested.emit(f"Ошибка импорта: {exc}", "error")

    @Slot()
    def exportPromptBlacklistDialog(self) -> None:
        path, _ = QFileDialog.getSaveFileName(None, "Экспорт категорий промптов", "prompt_blocklist_categories.json", "JSON (*.json)")
        if path:
            try:
                self.promptModel.export_json(Path(path))
                self.toastRequested.emit("Чёрный список промптов экспортирован.", "success")
            except (OSError, ValueError, TypeError, KeyError, RuntimeError) as exc:
                self.toastRequested.emit(f"Ошибка экспорта: {exc}", "error")

    @Slot()
    def importAuthorBlacklistDialog(self) -> None:
        path, _ = QFileDialog.getOpenFileName(None, "Импорт чёрного списка авторов", "", "JSON или TXT (*.json *.txt)")
        if path:
            try:
                added = self.authorModel.import_file(Path(path))
                self.toastRequested.emit(f"Импортировано авторов: +{added}", "success")
            except (OSError, ValueError, TypeError, KeyError, RuntimeError) as exc:
                self.toastRequested.emit(f"Ошибка импорта: {exc}", "error")

    @Slot()
    def exportAuthorBlacklistDialog(self) -> None:
        path, _ = QFileDialog.getSaveFileName(None, "Экспорт чёрного списка авторов", "author_blocklist.json", "JSON (*.json);;Text (*.txt)")
        if path:
            try:
                self.authorModel.export_file(Path(path))
                self.toastRequested.emit("Чёрный список авторов экспортирован.", "success")
            except (OSError, ValueError, TypeError, KeyError, RuntimeError) as exc:
                self.toastRequested.emit(f"Ошибка экспорта: {exc}", "error")

    @Slot()
    def discoverBatchFromOutput(self) -> None:
        src = Path(self.batchSourceDir)
        urls = discover_urls(src)
        if not urls:
            self.toastRequested.emit("В папке загрузок модели не найдены.", "warning")
            return
        res = self.batchModel.addUrls("\n".join(urls))
        self.toastRequested.emit(f"Найдено моделей: +{res['added']} (дубликатов: {res['duplicates']})", "info")

    # ---- JobSpec builder ----
    def _build_job(self, *, override_url: str | None = None, override_output: str | None = None) -> JobSpec:
        if not self._browsing_levels:
            raise ValueError("Выберите хотя бы один уровень рейтинга (PG..XXX).")
        url = (override_url if override_url is not None else self._url).strip()
        model_id, version_id, clean_url = parse_civitai_model_url(url)
        output_path = str(Path(override_output or self._output_dir.strip() or APP_DIR / "downloads").expanduser().resolve())
        limit = int(self._image_limit.strip() or "0")
        min_w = int(self._min_width.strip() or "0")
        min_h = int(self._min_height.strip() or "0")
        min_r = int(self._min_reactions.strip() or "0")
        blocked_authors = tuple(self.authorModel.blocked_authors()) if self._skip_author_blacklist else ()
        policy = FilterPolicy(
            browsing_levels=tuple(sorted(self._browsing_levels)),
            orientation=ORIENTATION_UI_TO_CORE.get(self._orientation, "any"),
            min_width=min_w,
            min_height=min_h,
            min_reactions=min_r,
            require_meta=self._require_meta,
            include_words=tuple(w.strip() for w in self._include_words.split(",") if w.strip()),
            exclude_words=tuple(w.strip() for w in self._exclude_words.split(",") if w.strip()),
            gender=GENDER_UI_TO_CORE.get(self._gender, "any"),
            strict_gender=self._strict_gender,
            skip_prompt_blacklist=self._skip_prompt_blacklist,
            blocked_authors=blocked_authors,
        )
        return JobSpec(
            source="civitai",
            output_dir=output_path,
            model_id=model_id,
            version_id=version_id,
            source_url=clean_url,
            username=self._username.strip() or None,
            tag_ids=tuple(t.strip() for t in self._tag_ids.split(",") if t.strip()),
            base_models=tuple(b.strip() for b in self._base_models.split(",") if b.strip()),
            sort=self._sort,
            period=self._period,
            version_distribution=VERSION_DIST_VALUES.get(self._version_distribution, "combined"),
            quality=QUALITY_UI_TO_CORE.get(self._quality, "original"),
            image_limit=limit,
            workers=self._workers,
            adaptive_workers=self._adaptive_workers,
            redownload=self._redownload,
            restart_scan=self._restart_scan,
            verify_existing_posts=self._verify_existing_posts,
            save_meta=self._save_meta,
            create_zip=self._create_zip,
            filter_policy=policy,
        )

    def _folder_name_for_job(self, job: JobSpec) -> str:
        title = self._resolved_titles.get((job.model_id, job.version_id or ""))
        if title:
            safe = re.sub(r'[<>:"/\\|?*\t\n\r]+', "_", title).strip(". _")
            safe = re.sub(r"\s+", " ", safe)[:140].rstrip(". _")
            ident = job.version_id or job.model_id
            if safe:
                return f"{safe} [{ident}]"
        return f"modelVersion_{job.version_id}" if job.version_id else f"model_{job.model_id}"

    # ---- QProcess runner ----
    def _start_qprocess(self, program: str, args: list[str], *, env_extra: dict[str, str] | None = None) -> None:
        self._filter_summary_received = False
        if getattr(sys, "_parser_compiled", False):
            worker_args = list(args)
            if worker_args and worker_args[0] == "-u":
                worker_args.pop(0)
            workers = {str(DOWNLOADER): "download", str(ZIPPER): "zip",
                       str(APP_DIR / "tools" / "audit_collection.py"): "audit"}
            if worker_args and worker_args[0] in workers:
                args = ["--worker", workers[worker_args[0]], *worker_args[1:]]
        proc = QProcess(self)
        proc.setWorkingDirectory(str(REPO_DIR))
        proc.setProcessChannelMode(QProcess.ProcessChannelMode.MergedChannels)
        env = QProcessEnvironment.systemEnvironment()
        env.remove("CIVITAI_API_KEY")
        env.insert("PYTHONUTF8", "1")
        env.insert("PYTHONIOENCODING", "utf-8")
        if self._api_key.strip():
            env.insert("CIVITAI_API_KEY", self._api_key.strip())
        if env_extra:
            for k, v in env_extra.items():
                env.insert(k, v)
        proc.setProcessEnvironment(env)
        proc.readyReadStandardOutput.connect(self._on_process_output)
        proc.finished.connect(self._on_process_finished)
        proc.errorOccurred.connect(self._on_process_error)
        self._stdout_buf = ""
        self._process = proc
        proc.start(program, args)

    @Property(bool, notify=tagCatalogChanged)
    def tagCatalogBusy(self):
        return self._tag_catalog_busy

    @Property("QVariantList", notify=settingsChanged)
    def tagQueryNames(self):
        return sorted(self._tag_queries, key=str.casefold)

    @Slot(str)
    def saveTagQuery(self, name):
        from core.tag_search import tag_ids
        name = name.strip()
        try:
            if not valid_profile_name(name) or (name not in self._tag_queries and len(self._tag_queries) >= 50):
                raise ValueError("Некорректное имя запроса или достигнут лимит.")
            ids = tag_ids(self._global_tags)
            self._tag_queries[name] = {"ids": ", ".join(ids), "mode": self._global_tag_mode}
            self.settingsChanged.emit()
            self.saveSettings()
        except ValueError as exc:
            self.toastRequested.emit(str(exc), "error")

    @Slot(str)
    def applyTagQuery(self, name):
        query = self._tag_queries.get(name)
        if query:
            self.globalTags = query["ids"]
            self.globalTagMode = query["mode"]

    @Slot(str)
    def removeTagQuery(self, name):
        if self._tag_queries.pop(name, None):
            self.settingsChanged.emit()
            self.saveSettings()

    @Property(str, notify=runStateChanged)
    def cdnStatus(self):
        stats = self._cdn_stats
        if not stats:
            return ""
        return (f"CDN · потоков {stats.get('workers', 0)} · ошибок сети {stats.get('failures', 0)}"
                + (f" · пауза {stats['pause_seconds']} с" if stats.get("pause_seconds") else ""))

    @Property(int, notify=tagCatalogChanged)
    def tagCatalogCount(self):
        return len(self._tag_catalog)

    @Slot(str, result=str)
    def addImageTagText(self, text):
        from core.tag_catalog import resolve_tag_text
        from core.tag_search import tag_ids
        found, unresolved = resolve_tag_text(self._tag_catalog, text)
        if unresolved:
            return "Неоднозначные или неизвестные теги: " + ", ".join(unresolved)
        try:
            existing = tag_ids(self._global_tags) if self._global_tags.strip() else []
        except ValueError:
            return "Исправьте список ID."
        if found:
            self.globalTags = ", ".join(dict.fromkeys(existing + found))
        return ""

    @Property(str, notify=tagCatalogChanged)
    def tagCatalogStatus(self):
        return self._tag_catalog_status

    @Slot(str, result="QVariantList")
    def findImageTags(self, query):
        from core.tag_catalog import search_catalog
        return search_catalog(self._tag_catalog, query.split("#")[-1].strip())

    @Property("QVariantList", notify=settingsChanged)
    def selectedImageTags(self):
        from core.tag_search import tag_ids
        try:
            ids = tag_ids(self._global_tags)
        except ValueError:
            return []
        return [{"id": ident, "name": self._tag_catalog.get(ident, "Тег")} for ident in ids]

    @Slot(str)
    def removeImageTag(self, ident):
        from core.tag_search import tag_ids
        try:
            ids = tag_ids(self._global_tags)
        except ValueError:
            return
        self.globalTags = ", ".join(value for value in ids if value != ident)

    @Slot(str)
    def addImageTag(self, ident):
        from core.tag_search import tag_ids
        if ident not in self._tag_catalog:
            return
        try:
            ids = tag_ids(self._global_tags) if self._global_tags.strip() else []
        except ValueError:
            self.toastRequested.emit("Сначала исправьте список ID тегов.", "error")
            return
        if ident not in ids:
            self.globalTags = ", ".join(ids + [ident])

    @Slot()
    def refreshImageTags(self):
        if self._tag_catalog_busy:
            return
        from core.tag_catalog import load_cursor, fetch_tag_sample
        level = sum(self._browsing_levels) or 1
        cursor = load_cursor(self._tag_catalog_path, level)
        self._tag_catalog_level = level
        key = self._api_key.strip()
        self._tag_catalog_busy = True
        self._tag_catalog_status = "Обновляю справочник тегов…"
        self.tagCatalogChanged.emit()

        def worker():
            try:
                result = fetch_tag_sample(cursor, key, browsing_level=level)
            except Exception:
                result = ({}, cursor, "Не удалось обновить справочник тегов.")
            self.tagCatalogReady.emit(result)

        threading.Thread(target=worker, daemon=True).start()

    @Slot(object)
    def _on_tag_catalog_ready(self, result):
        from core.tag_catalog import save_catalog
        found, cursor, error = result
        self._tag_catalog_busy = False
        self._tag_catalog.update(found)
        try:
            save_catalog(self._tag_catalog_path, self._tag_catalog, cursor, getattr(self, "_tag_catalog_level", 1))
        except OSError:
            error = "Не удалось сохранить справочник на диск."
        self.tagCatalogChanged.emit()
        self.settingsChanged.emit()
        self._tag_catalog_status = (
            error if error
            else f"В справочнике: {len(self._tag_catalog)} тегов (+{len(found)} за обновление)"
        )
        self.tagCatalogChanged.emit()
        self.toastRequested.emit(error or f"Справочник дополнен. Всего тегов: {len(self._tag_catalog)}.",
                                 "error" if error else "success")

    @Slot()
    def startGlobalTagSearch(self):
        if self._running:
            return
        from core.tag_search import tag_ids
        try:
            ids = tag_ids(self._global_tags)
            # The model URL is only used to construct the shared filter policy.
            job = self._build_job(override_url="https://civitai.com/models/1")
            args = build_downloader_args(job, folder_name="tags")
            args[args.index("--mode") + 1] = "5"
            for option in ("--model_id", "--source_model_id", "--source_url", "--folder_name"):
                if option in args:
                    i = args.index(option)
                    del args[i:i+2]
            args = [a for a in args if a not in ("--balanced_versions", "--newest_versions")]
            args += ["--global_tag_ids", ",".join(ids), "--global_tag_mode", self._global_tag_mode]
            if job.filter_policy.skip_prompt_blacklist:
                flat_path = self._settings_path.parent / "prompt_blocklist_active.json"
                self.promptModel._persist()
                args += ["--prompt_blocklist_file", str(flat_path)]
        except (OSError, ValueError, TypeError, KeyError, RuntimeError) as exc:
            self.toastRequested.emit(str(exc), "error")
            return
        self.saveSettings()
        self._pending_zip_args = None
        self._reset_run_metrics("Поиск по тегам", ", ".join(ids), bool(job.image_limit), float(job.image_limit or 100))
        self._primary_limit = job.image_limit
        self._run_mode = "single"
        self._current_run_meta = {"modelName": "Теги " + ", ".join(ids), "targetUrl": "", "recoveryStatus": "Поиск по тегам"}
        self._start_qprocess(sys.executable, ["-u", str(DOWNLOADER), *args])

    @Property(int, notify=settingsChanged)
    def previewSampleSize(self):
        return self._preview_sample_size

    @previewSampleSize.setter
    def previewSampleSize(self, value):
        value = min(100, max(1, int(value)))
        if value != self._preview_sample_size:
            self._preview_sample_size = value
            self.settingsChanged.emit()

    @Slot()
    def previewFilters(self):
        if self._running:
            return
        try:
            job = self._build_job()
            args = build_downloader_args(job, folder_name=self._folder_name_for_job(job))
            # Preview the whole model regardless of the selected version strategy.
            args = [arg for arg in args if arg not in ("--balanced_versions", "--newest_versions")]
            args += ["--preview_filters", "--preview_sample_size", str(self._preview_sample_size)]
            if job.filter_policy.skip_prompt_blacklist:
                flat_path = self._settings_path.parent / "prompt_blocklist_active.json"
                self.promptModel._persist()
                args += ["--prompt_blocklist_file", str(flat_path)]
        except (OSError, ValueError, TypeError, KeyError, RuntimeError) as exc:
            self.toastRequested.emit(str(exc), "error")
            return
        self._pending_zip_args = None
        self._current_run_meta = {}
        self._reset_run_metrics("Проверка фильтров", "Получение выборки без скачивания", False, 100.0)
        self._run_mode = "preview"
        self._start_qprocess(sys.executable, ["-u", str(DOWNLOADER), *args])

    @Slot()
    def startCollectionUpdate(self):
        self._start_download(updating=True)

    @Slot()
    def startDownload(self) -> None:
        self._start_download(updating=False)

    def _start_download(self, *, updating=False):
        if self._running:
            return
        try:
            job = self._build_job()
        except (OSError, ValueError, TypeError, KeyError, RuntimeError) as exc:
            self.toastRequested.emit(str(exc), "error")
            return
        self.saveSettings()
        folder_name = self._folder_name_for_job(job)
        if updating:
            from core.batch_download import batch_folder
            folder = batch_folder(Path(job.output_dir), job.model_id, job.version_id)
            if not folder.is_dir():
                self.toastRequested.emit("Коллекция не найдена в выбранной папке.", "warning")
                return
            folder_name = folder.name
        args = ["-u", str(DOWNLOADER), *build_downloader_args(job, folder_name=folder_name)]
        if updating:
            args = [a for a in args if a not in ("--restart_scan", "--verify_existing_posts")]
            args[args.index("--redownload") + 1] = "2"
            # Completed galleries start at the first page; interrupted ones resume their cursor.
        if job.filter_policy.skip_prompt_blacklist:
            flat_path = self._settings_path.parent / "prompt_blocklist_active.json"
            self.promptModel._persist()
            args += ["--prompt_blocklist_file", str(flat_path)]

        self._reset_run_metrics("Загрузка галереи", f"Модель {job.model_id}", job.image_limit > 0, float(job.image_limit or 100))
        self._run_mode = "single"
        self._current_run_meta = {
            "modelName": self._model_title or folder_name,
            "targetUrl": job.source_url,
            "recoveryStatus": "Проверяется" if job.verify_existing_posts else "Стандартный запуск",
        }
        if job.create_zip and not updating:
            out_dir = Path(job.output_dir)
            subdir = "Model_Version_ID_Search" if job.version_id else "Model_ID_Search"
            zip_name = f"civitai-version-{job.version_id}.zip" if job.version_id else f"civitai-model-{job.model_id}.zip"
            self._pending_zip_args = [
                "-u", str(ZIPPER),
                str(out_dir / subdir / folder_name),
                str(out_dir / zip_name),
                "--database", str(TRACKING_DATABASE),
                "--target-type", "modelVersion" if job.version_id else "model",
                "--target-id", job.version_id or job.model_id,
                "--quality", "HD" if job.quality == "original" else "SD",
            ]
        else:
            self._pending_zip_args = None

        self.logModel.append(f"Запуск: {job.source_url}")
        self._start_qprocess(sys.executable, args)

    @Property("QVariantList", notify=collectionsChanged)
    def collections(self):
        return self._collections

    @Slot()
    def refreshCollections(self):
        from core.collection_catalog import discover_collections
        root = Path(self._output_dir.strip() or APP_DIR / "downloads").expanduser().resolve()
        self._collections_generation += 1
        generation = self._collections_generation
        def scan():
            try:
                rows = discover_collections(root)
            except OSError:
                rows = []
            self.collectionsReady.emit((generation, rows))
        threading.Thread(target=scan, daemon=True).start()

    @Slot(object)
    def _on_collections_ready(self, payload):
        generation, rows = payload
        if generation == self._collections_generation:
            self._collections = rows
            self.collectionsChanged.emit()

    @Slot(int)
    def auditCollectionAt(self, index):
        if 0 <= index < len(self._collections):
            self._start_collection_audit(Path(self._collections[index]["path"]))

    @Slot(int)
    def openCollectionAt(self, index):
        if 0 <= index < len(self._collections):
            from PySide6.QtCore import QUrl
            from PySide6.QtGui import QDesktopServices
            QDesktopServices.openUrl(QUrl.fromLocalFile(self._collections[index]["path"]))

    @Slot(int)
    def updateCollectionAt(self, index):
        if 0 <= index < len(self._collections):
            url = self._collections[index]["url"]
            try:
                parse_civitai_model_url(url)
            except ValueError:
                self.toastRequested.emit("Для этой коллекции нет ссылки модели.", "warning")
                return
            self.url = url
            self.startCollectionUpdate()

    @Slot()
    def startCollectionAudit(self):
        root = Path(self._output_dir.strip() or APP_DIR / "downloads").expanduser().resolve()
        self._start_collection_audit(root)

    def _start_collection_audit(self, root):
        if self._running:
            return
        if not root.is_dir():
            self.toastRequested.emit("Папка коллекции не найдена.", "error")
            return
        report = self._settings_path.parent / "audit-reports" / (datetime.now().strftime("%Y%m%d-%H%M%S-%f") + ".json")
        self._last_audit_report = report
        self._pending_zip_args = None
        self._reset_run_metrics("Аудит коллекции", "Проверка без изменения файлов", False, 100.0)
        self._run_mode = "audit"
        self._current_run_meta = {"modelName": "Аудит коллекции", "targetUrl": str(root), "recoveryStatus": "Проверка"}
        self.logModel.append(f"Проверка: {root} · отчёт: {report}")
        args = ["-u", str(APP_DIR / "tools" / "audit_collection.py"), str(root),
                "--report", str(report)]
        tracking = TRACKING_DATABASE
        if tracking.is_file():
            args += ["--tracking", str(tracking)]
        self._start_qprocess(sys.executable, args)

    @Property(bool, notify=runStateChanged)
    def auditReportAvailable(self):
        return bool(self._last_audit_report and self._last_audit_report.is_file() and not self._running)

    @Slot(str)
    def exportAuditReport(self, format):
        if not self.auditReportAvailable or format not in ("json", "csv"):
            return
        from core.collection_audit import export_audit_report
        path, _ = QFileDialog.getSaveFileName(None, "Экспорт аудита", f"audit.{format}", f"*.{format}")
        if not path:
            return
        try:
            report = json.loads(self._last_audit_report.read_text(encoding="utf-8"))
            export_audit_report(report, path, format)
            self.toastRequested.emit("Отчёт сохранён.", "success")
        except (OSError, ValueError, TypeError) as exc:
            self.toastRequested.emit(str(exc), "error")

    @Slot(result="QVariantList")
    def auditQuarantineCandidates(self):
        if not self.auditReportAvailable:
            return []
        try:
            report = json.loads(self._last_audit_report.read_text(encoding="utf-8"))
            return [row["path"] for row in report.get("findings", [])
                    if row.get("kind") == "corrupt" and isinstance(row.get("path"), str)]
        except (OSError, ValueError, TypeError):
            return []

    @Slot(result="QVariantList")
    def auditPostCandidates(self):
        if not self.auditReportAvailable:
            return []
        try:
            report = json.loads(self._last_audit_report.read_text(encoding="utf-8"))
            root = Path(report["root"]).resolve(strict=True)
            candidates = []
            for row in report.get("findings", []):
                match = re.fullmatch(r"post (\d+), image (\d+)", str(row.get("detail", "")))
                if row.get("kind") != "possibly_incomplete_post" or not match:
                    continue
                path = Path(row["path"]).resolve(strict=True)
                if path.is_relative_to(root) and (path / ".gallery-recovery.sqlite3").is_file():
                    item = {"path": str(path), "postId": match.group(1)}
                    if item not in candidates:
                        candidates.append(item)
            return candidates
        except (OSError, ValueError, TypeError, KeyError):
            return []

    @Slot(str, str)
    def repairAuditPost(self, raw_path, post_id):
        if self._running or {"path": raw_path, "postId": post_id} not in self.auditPostCandidates():
            return
        if QMessageBox.question(None, "Восстановление карусели",
                                f"Проверить и докачать кадры поста {post_id}?\n{raw_path}",
                                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                                QMessageBox.StandardButton.No) != QMessageBox.StandardButton.Yes:
            return
        self.saveSettings()
        args = self._repair_args(raw_path)
        if args is None:
            return
        args += ["--repair_post_ids", post_id]
        self._reset_run_metrics("Восстановление карусели", "Проверка выбранного поста", False, 100.0)
        self._run_mode = "repair"
        self._current_run_meta = {"modelName": f"Пост {post_id}", "targetUrl": raw_path}
        self._start_qprocess(sys.executable, args)

    @Slot(str)
    def quarantineAuditFile(self, raw):
        if raw not in self.auditQuarantineCandidates():
            return
        from core.validator import validate_image_file
        import uuid
        try:
            report = json.loads(self._last_audit_report.read_text(encoding="utf-8"))
            root = Path(report["root"]).resolve(strict=True)
            original = Path(raw)
            if original.is_symlink():
                raise ValueError("Ссылки нельзя перемещать.")
            path = original.resolve(strict=True)
            path.relative_to(root)
            if not path.is_file() or validate_image_file(path)[0]:
                raise ValueError("Файл отсутствует или больше не повреждён.")
            if QMessageBox.question(None, "Карантин", f"Переместить повреждённый файл в карантин?\n{path}",
                                    QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                                    QMessageBox.StandardButton.No) != QMessageBox.StandardButton.Yes:
                return
            quarantine = root / ".quarantine"
            if quarantine.is_symlink():
                raise ValueError("Недопустимая папка карантина.")
            quarantine.mkdir(exist_ok=True)
            destination = quarantine / (uuid.uuid4().hex + "-" + path.name)
            path.rename(destination)
            self.logModel.append(f"Карантин: {path} → {destination}")
            self.toastRequested.emit("Файл перемещён в карантин.", "success")
        except (OSError, ValueError, KeyError) as exc:
            self.toastRequested.emit(str(exc), "error")

    def _repair_args(self, output_dir):
        try:
            job = self._build_job(override_url="https://civitai.com/models/1", override_output=output_dir)
            shared = build_downloader_args(job, folder_name="repair")
        except ValueError as exc:
            self.toastRequested.emit(str(exc), "error")
            return None
        args = ["-u", str(DOWNLOADER), "--repair_downloads", "--output_dir", output_dir, "--gui_progress"]
        valued = {"--semaphore_limit", "--browsing_levels", "--orientation", "--gender_filter",
                  "--min_width", "--min_height", "--min_reactions", "--include_words",
                  "--exclude_words", "--blocked_authors"}
        flags = {"--strict_gender", "--require_meta", "--skip_prompt_blacklist", "--adaptive_workers"}
        for index, value in enumerate(shared):
            if value in valued:
                args.extend(shared[index:index + 2])
            elif value in flags:
                args.append(value)
        return args

    @Slot()
    def startCarouselRepair(self) -> None:
        if self._running:
            return
        self.saveSettings()
        out_dir = str(Path(self._output_dir.strip() or APP_DIR / "downloads").expanduser().resolve())
        args = self._repair_args(out_dir)
        if args is None:
            return
        self._reset_run_metrics("Восстановление каруселей", "Сканирование локальной папки downloads", False, 100.0)
        self._run_mode = "repair"
        self._current_run_meta = {"modelName": "Восстановление каруселей", "targetUrl": out_dir, "recoveryStatus": "В процессе"}
        self.logModel.append(f"Запуск восстановления каруселей: {out_dir}")
        self._start_qprocess(sys.executable, args)

    @Slot()
    def updateBatch(self):
        self._start_batch(False, updating=True)

    @Slot(bool)
    def startBatch(self, failed_only: bool = False) -> None:
        self._start_batch(failed_only, updating=False)

    def _start_batch(self, failed_only=False, *, updating=False):
        if self._running:
            return
        items = self.batchModel.items()
        if not items:
            self.toastRequested.emit("Очередь пакетной загрузки пуста.", "warning")
            return
        indices = [i for i, it in enumerate(items) if not failed_only or it.status == "failed"]
        if not indices:
            self.toastRequested.emit("Нет неудачных заданий для повтора.", "info")
            return
        self.saveSettings()
        dest = Path(self.batchOutputDir.strip() or APP_DIR / "downloads").expanduser().resolve()
        dest.mkdir(parents=True, exist_ok=True)
        try:
            manifest = load_manifest(dest)
        except (OSError, ValueError, TypeError, KeyError, RuntimeError):
            quarantine_corrupt_manifest(dest)
            manifest = {"version": 1, "completed": {}}
            self.toastRequested.emit("Повреждённый batch manifest перенесён в резерв.", "warning")
        save_manifest(dest, manifest)

        self._batch_updating = updating
        self._batch_dest = dest
        self._batch_manifest = manifest
        self._batch_indices = indices
        self._batch_pos = 0
        self._run_mode = "batch"
        self._reset_run_metrics("Пакетная загрузка", f"Заданий: {len(indices)}", True, float(len(indices)))
        self._launch_next_batch_item()

    def _launch_next_batch_item(self) -> None:
        assert self._batch_dest is not None and self._batch_manifest is not None
        while self._batch_pos < len(self._batch_indices) and not self._cancel_requested:
            row = self._batch_indices[self._batch_pos]
            item = self.batchModel.items()[row]
            try:
                from dataclasses import replace
                job = replace(self._build_job(override_url=item.url, override_output=str(self._batch_dest)),
                              version_distribution=VERSION_DIST_VALUES.get(self._batch_version_distribution, "combined"))
            except (OSError, ValueError, TypeError, KeyError, RuntimeError) as exc:
                self.batchModel.update_row(row, status="failed", error_text=str(exc))
                self._error_count += 1
                self._batch_pos += 1
                continue
            folder = batch_folder(self._batch_dest, item.model_id, item.version_id, item.title or None)
            key = job.canonical_hash()
            completed = self._batch_manifest["completed"].get(key)
            if not self._batch_updating and completed and batch_record_valid(folder, completed):
                self.batchModel.update_row(row, status="done", files_count=completed.get("files", 0), error_text="")
                self._batch_pos += 1
                self._progress_value = float(self._batch_pos)
                self.runStateChanged.emit()
                continue
            folder.mkdir(parents=True, exist_ok=True)
            self._batch_active_row = row
            self._batch_active_folder = folder
            self._batch_active_key = key
            self._batch_job = job
            self._downloaded_count = self._skipped_count = self._api_items_count = 0
            self._primary_count = self._page_count = self._stage_done = self._stage_total = 0
            self._stage_name = "Подготовка модели"
            self._primary_limit = job.image_limit
            self._eta_text = ""
            self.batchModel.update_row(row, status="running", error_text="")
            self._current_operation = f"Пакет {self._batch_pos + 1}/{len(self._batch_indices)} · {item.model_id}"
            self._status_text = item.url
            self.runStateChanged.emit()

            args = ["-u", str(DOWNLOADER), *build_downloader_args(job, folder_name=folder.name)]
            if self._batch_updating:
                args[args.index("--redownload") + 1] = "2"
                args = [a for a in args if a != "--restart_scan"]
            if job.filter_policy.skip_prompt_blacklist:
                flat_path = self._settings_path.parent / "prompt_blocklist_active.json"
                self.promptModel._persist()
                args += ["--prompt_blocklist_file", str(flat_path)]
            self._start_qprocess(
                sys.executable,
                args,
                env_extra={
                    "CIVITAI_BATCH_EXIT_STATUS": "1",
                    "CIVITAI_TRACKING_DATABASE": str(self._batch_dest / ".batch-tracking.sqlite3"),
                },
            )
            return

        # Batch finished
        self._running = False
        self._finished_at = time.monotonic()
        self._current_operation = "Пакет завершён"
        self._status_text = "Очередь пакетной загрузки обработана."
        self._progress_indeterminate = False
        self._progress_value = self._progress_max
        self.runStateChanged.emit()
        self.toastRequested.emit("Пакетная загрузка завершена.", "success")

    @Slot()
    def stopProcess(self) -> None:
        if not self._running:
            return
        self._cancel_requested = True
        self._current_operation = "Остановка…"
        self._status_text = "Останавливаем процесс загрузки…"
        self.runStateChanged.emit()
        if self._process and self._process.state() != QProcess.ProcessState.NotRunning:
            self._process.terminate()
            QTimer.singleShot(2500, self._kill_if_still_running)

    def _kill_if_still_running(self) -> None:
        if self._process and self._process.state() != QProcess.ProcessState.NotRunning:
            self._process.kill()

    def _reset_run_metrics(self, op: str, status: str, determinate: bool, max_val: float) -> None:
        self._filter_stats = {"blacklist": {}, "gender": {}, "unknown": 0, "mixed": 0, "empty": 0, "other": 0}
        self._filter_summary_received = False
        self._cdn_stats = {}
        self._running = True
        self._cancel_requested = False
        self._current_operation = op
        self._status_text = status
        self._progress_indeterminate = not determinate
        self._progress_value = 0.0
        self._progress_max = max(1.0, max_val)
        self._downloaded_count = 0
        self._skipped_count = 0
        self._error_count = 0
        self._api_items_count = 0
        self._stage_name = "Подготовка"
        self._stage_done = self._stage_total = self._primary_count = self._page_count = 0
        self._stage_rate = 0.0
        self._primary_limit = int(max_val) if op == "Загрузка галереи" and determinate else 0
        self._eta_text = ""
        self._run_started_at = time.monotonic()
        self._finished_at = 0.0
        self.runStateChanged.emit()

    @Slot()
    def _on_process_output(self) -> None:
        if not self._process:
            return
        chunk = bytes(self._process.readAllStandardOutput()).decode("utf-8", errors="replace")
        self._stdout_buf += chunk.replace("\r\n", "\n").replace("\r", "\n")
        while "\n" in self._stdout_buf:
            line, self._stdout_buf = self._stdout_buf.split("\n", 1)
            clean = re.sub(r"\x1b\[[0-9;?]*[A-Za-z]", "", line).strip()
            if clean:
                self._handle_line(clean)

    def _format_operation_label(self, stage: str) -> str:
        if self._run_mode == "batch" and self._batch_indices:
            return f"Пакет {self._batch_pos + 1}/{len(self._batch_indices)} · {stage}"
        return stage

    def _update_stage_from_log(self, line: str) -> bool:
        low = line.lower()
        if "ограничил запросы" in low or "http 429" in low or "rate limit" in low:
            self._current_operation = self._format_operation_label("Пауза API (429)")
            self._status_text = line
            return True
        if "indexing legacy files" in low:
            self._current_operation = self._format_operation_label("Индексация старых файлов")
            self._status_text = "Сопоставляем локальные файлы с галереей…"
            return True
        if "checking" in low and "locally indexed posts" in low:
            self._current_operation = self._format_operation_label("Аудит старых постов")
            self._status_text = "Проверяем ранее скачанные посты на пропущенные кадры каруселей…"
            return True
        if "checking" in low and "remaining carousel frames" in low:
            self._current_operation = self._format_operation_label("Докачка каруселей")
            self._status_text = "Докачиваем оставшиеся кадры начатых каруселей…"
            return True
        if "running sorting for:" in low:
            self._current_operation = self._format_operation_label("Сортировка по папкам")
            self._status_text = "Раскладываем одиночные арты по рейтингу и объединяем карусели…"
            return True
        if "gallery organization complete:" in low:
            self._current_operation = self._format_operation_label("Сортировка завершена")
            self._status_text = line.split("INFO - ")[-1] if "INFO - " in line else line
            return True
        return False

    def _handle_line(self, line: str) -> None:
        if not line:
            return
        event = None
        if line.startswith("GUI_EVENT "):
            try:
                parsed = json.loads(line[len("GUI_EVENT "):])
                if isinstance(parsed, dict):
                    event = parsed
            except ValueError:
                event = None
        if event:
            etype = event.get("type")
            if etype == "file-detail":
                stamp = datetime.now().strftime("%H:%M:%S")
                kind = "Докачан кадр" if event.get("carousel_extra") else "Скачано"
                post = f" · пост {event['post_id']}" if event.get("post_id") is not None else ""
                self.logModel.append(f"{stamp} · {kind} {event.get('image_id', '?')}{post} · {event.get('path', '')}")
                return
            if etype == "cdn-stats":
                self._cdn_stats = event
                self.runStateChanged.emit()
                return
            if etype == "filter-preview":
                reasons = ", ".join(f"{key}: {value}" for key, value in event.get("rejected", {}).items()) or "нет"
                self._status_text = (f"Выборка {event.get('examined', 0)} · прошло {event.get('passed', 0)} · "
                                     f"без промпта {event.get('unknown', 0)}")
                self.logModel.append(self._status_text + " · Отсеяно: " + reasons)
                self.toastRequested.emit(self._status_text + " · " + reasons, "info")
                self.runStateChanged.emit()
                return
            if etype in ("download-count", "primary-count", "page-progress", "stage-progress", "repair-folder", "repair-prepare", "repair-index", "scan-summary", "version-progress"):
                if etype == "download-count":
                    self._downloaded_count = int(event.get("count", self._downloaded_count))
                    if self._run_mode == "single" and self._primary_limit:
                        self._progress_value = min(self._primary_limit, self._primary_count)
                    if not self._stage_total:
                        self._stage_name = "Загрузка изображений"
                elif etype == "primary-count":
                    self._primary_count = int(event.get("count", 0))
                    if self._run_mode == "single" and self._primary_limit:
                        self._progress_value = min(self._primary_limit, self._primary_count)
                    if self._stage_name == "Аудит локальных постов":
                        self._stage_name = "Загрузка изображений"
                        self._stage_done = self._stage_total = 0
                        self._stage_rate = 0.0
                elif etype in ("page-progress", "scan-summary"):
                    # Page totals may include previously tracked files or a different
                    # version's result entry. Only download-count counts new files.
                    if etype == "scan-summary":
                        self._downloaded_count = int(event.get("downloaded", self._downloaded_count))
                        self._merge_filter_summary(event.get("filter_statistics"))
                    self._skipped_count = max(self._skipped_count, int(event.get("skipped", self._skipped_count)))
                    self._api_items_count = int(event.get("api_items", self._api_items_count))
                    self._page_count = int(event.get("page", self._page_count))
                    self._stage_name = "Сканирование галереи"
                    self._stage_done = self._stage_total = 0
                    if self._run_mode == "single" and self._primary_limit:
                        self._progress_value = min(self._primary_limit, self._primary_count)
                elif etype == "version-progress":
                    self._stage_name = f"Версия {event.get('position')}/{event.get('total')} · {event.get('name', '')}"
                    self._stage_done = self._stage_total = 0
                    self._stage_rate = 0.0
                elif etype == "stage-progress":
                    self._stage_name = {"carousels": "Проверка каруселей", "audit": "Аудит локальных постов", "organize": "Организация файлов"}.get(event.get("stage"), "Обработка")
                    self._stage_done = int(event.get("done", 0))
                    self._stage_total = int(event.get("total", 0))
                    self._stage_rate = float(event.get("files_per_second", 0))
                elif etype == "repair-index":
                    self._stage_name = "Индексация старых файлов"
                    self._stage_done = int(event.get("matched", 0))
                    self._stage_total = int(event.get("total", 0))
                    self._stage_rate = 0.0
                else:
                    self._stage_name = "Восстановление каруселей"
                    self._stage_done = max(0, int(event.get("done", 0)) - (1 if etype == "repair-folder" else 0))
                    self._stage_total = int(event.get("total", 0))
                    self._stage_rate = 0.0
                stage_label = self._stage_name
                if self._stage_total:
                    stage_label += f" ({self._stage_done}/{self._stage_total})"
                elif self._page_count:
                    stage_label += f" · стр. {self._page_count}"
                self._current_operation = self._format_operation_label(stage_label)
                if etype == "version-progress":
                    self._status_text = self._stage_name
                elif etype == "stage-progress" and self._stage_total:
                    self._status_text = f"{self._stage_name}: {self._stage_done} из {self._stage_total}"
                else:
                    carousel_extra = max(0, self._downloaded_count - self._primary_count) if self._primary_count else 0
                    quota_str = (
                        f"Основные {self._primary_count}/{self._primary_limit}"
                        if self._primary_limit and self._primary_count
                        else f"Скачано {self._downloaded_count}"
                    )
                    extra_str = f" · Докачка каруселей +{carousel_extra}" if carousel_extra else ""
                    self._status_text = f"Страница {self._page_count or 1} · {quota_str}{extra_str} · пропущено {self._skipped_count}"
                if self._primary_limit and self._primary_count >= 5 and self._run_mode == "single":
                    remaining = max(0, self._primary_limit - self._primary_count)
                    self._eta_text = f"~{_format_eta(remaining * (time.monotonic() - self._run_started_at) / self._primary_count)}" if remaining else ""
                self.runStateChanged.emit()
            elif etype == "run-progress":
                self._downloaded_count = int(event.get("downloaded", self._downloaded_count))
                self._skipped_count = int(event.get("skipped", self._skipped_count))
                self._api_items_count = int(event.get("api_items", self._api_items_count))
                if not self._progress_indeterminate and self._run_mode == "single":
                    self._progress_value = float(self._downloaded_count)
                self._status_text = f"Скачано: {self._downloaded_count} · Пропущено: {self._skipped_count}"
                elapsed = time.monotonic() - self._run_started_at
                if not self._progress_indeterminate and self._downloaded_count >= 5 and elapsed >= 5 and self._progress_max > self._downloaded_count:
                    rem = (self._progress_max - self._downloaded_count) * elapsed / self._downloaded_count
                    self._eta_text = f"~{_format_eta(rem)}"
                self.runStateChanged.emit()
            elif etype == "zip-progress":
                self._progress_indeterminate = False
                self._progress_max = max(1.0, float(event.get("total", 1)))
                self._progress_value = float(event.get("packed", 0))
                self._stage_name = "Упаковка ZIP"
                self._stage_done = int(self._progress_value)
                self._stage_total = int(self._progress_max)
                self._status_text = f"Упаковка ZIP: {int(self._progress_value)}/{int(self._progress_max)}"
                self.runStateChanged.emit()
            return
        self.logModel.append(line)
        changed = self._update_stage_from_log(line)
        if changed and not (self._stage_name == "Аудит локальных постов" and "remaining carousel frames" in line.lower()):
            self._stage_name = self._current_operation.split(" · ")[-1]
            self._stage_done = self._stage_total = 0
            self._stage_rate = 0.0
        if self.logModel.classify(line) == "error":
            self._error_count += 1
            changed = True
        if changed:
            self.runStateChanged.emit()

    @Slot(int, QProcess.ExitStatus)
    def _on_process_finished(self, exit_code: int, _exit_status: QProcess.ExitStatus) -> None:
        if self._stdout_buf.strip():
            self._handle_line(self._stdout_buf.strip())
            self._stdout_buf = ""

        if self._run_mode == "batch" and self._batch_manifest is not None and self._batch_dest is not None:
            row = self._batch_active_row
            folder = self._batch_active_folder
            if exit_code == 0 and folder and not self._cancel_requested:
                try:
                    snap = image_snapshot(folder)
                    self._batch_manifest["completed"][self._batch_active_key] = {
                        "url": self._batch_job.source_url if self._batch_job else "",
                        "files": len(snap),
                        "images": snap,
                    }
                    save_manifest(self._batch_dest, self._batch_manifest)
                    self.batchModel.update_row(row, status="done", files_count=len(snap), error_text="")
                except (OSError, ValueError, TypeError, KeyError, RuntimeError) as exc:
                    self.batchModel.update_row(row, status="failed", error_text=str(exc))
            else:
                self.batchModel.update_row(row, status="failed" if not self._cancel_requested else "pending", error_text=f"Код выхода {exit_code}")
            self._batch_pos += 1
            self._progress_value = float(self._batch_pos)
            self._launch_next_batch_item()
            return

        if exit_code == 0 and not self._cancel_requested and self._pending_zip_args:
            zip_args = self._pending_zip_args
            self._pending_zip_args = None
            self._current_operation = "Создание ZIP"
            self._status_text = "Проверка и упаковка изображений…"
            self._run_mode = "zip"
            self.runStateChanged.emit()
            self._start_qprocess(sys.executable, zip_args)
            return

        self._running = False
        self._finished_at = time.monotonic()
        self._progress_indeterminate = False
        if self._cancel_requested:
            status_label = "Остановлено пользователем"
        elif exit_code == 0:
            status_label = "Завершено"
            self._progress_value = self._progress_max
        else:
            status_label = f"Ошибка (код {exit_code})"

        self._current_operation = status_label
        self._status_text = f"{status_label}: скачано {self._downloaded_count}, пропущено {self._skipped_count}"
        self._eta_text = ""
        self.runStateChanged.emit()

        if self._current_run_meta:
            self.historyModel.add_record({
                "timestamp": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                "modelName": self._current_run_meta.get("modelName", ""),
                "targetUrl": self._current_run_meta.get("targetUrl", ""),
                "apiItems": self._api_items_count,
                "downloaded": self._downloaded_count,
                "skipped": self._skipped_count,
                "skipReasons": "Фильтры рейтинга / промпта / автора" if self._skipped_count else "Нет",
                "apiErrors": self._error_count,
                "networkErrors": 0,
                "recoveryStatus": self._current_run_meta.get("recoveryStatus", ""),
                "status": status_label,
            })
            self._current_run_meta = {}

    @Slot(QProcess.ProcessError)
    def _on_process_error(self, error: QProcess.ProcessError) -> None:
        self._error_count += 1
        self.logModel.append(f"Ошибка процесса QProcess: {error}")
        self._running = False
        self._progress_indeterminate = False
        self._current_operation = "Ошибка запуска"
        self._status_text = "Не удалось запустить процесс загрузчика."
        self.runStateChanged.emit()
