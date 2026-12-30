from __future__ import annotations

import json
import codecs
import os
import queue
import re
import subprocess
import threading
import tkinter as tk
import urllib.request
from dataclasses import replace
from pathlib import Path
from tkinter import filedialog, messagebox, scrolledtext, ttk
from urllib.parse import unquote, urlparse

from core.civitai_url import parse_civitai_model_url
from core.blocklist import BlocklistConfig
from core.author_editor import open_author_editor
from core.contracts import FilterPolicy, JobSpec
from core.downloader_args import build_downloader_args
from core.http_security import CivitaiApiRedirectHandler
from core.settings_store import load_settings, save_settings


APP_DIR = Path(__file__).resolve().parent
REPO_DIR = APP_DIR / "CivitAI_Image_grabber_upstream"
DOWNLOADER = REPO_DIR / "civit_image_downloader.py"
ZIPPER = APP_DIR / "zip_downloads.py"
PYTHON = REPO_DIR / ".venv" / "Scripts" / "python.exe"


def _resolve_settings_path() -> Path:
    """Resolve the per-user settings location without touching the filesystem."""
    local_app_data = os.environ.get("LOCALAPPDATA")
    if not local_app_data:
        return APP_DIR / "civitai_gui_settings.json"
    return Path(local_app_data) / "ParserPNGCitivAiRed" / "civitai_gui_settings.json"


SETTINGS = _resolve_settings_path()
LEGACY_SETTINGS = APP_DIR / "civitai_gui_settings.json"
IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg", ".webp", ".avif"}


def fetch_civitai_folder_title(model_id: str, version_id: str | None, api_key: str = "") -> str:
    """Resolve the display name used for the output folder, with URL fallback."""
    try:
        headers = {"User-Agent": "Civitai-Gallery-Downloader/1.0"}
        if api_key:
            headers["Authorization"] = f"Bearer {api_key}"
        request = urllib.request.Request(f"https://civitai.com/api/v1/models/{model_id}", headers=headers)
        with urllib.request.build_opener(CivitaiApiRedirectHandler()).open(request, timeout=8) as response:
            model = json.loads(response.read().decode("utf-8"))
        title = str(model.get("name") or "").strip()
        if version_id:
            for version in model.get("modelVersions", []):
                if str(version.get("id")) == version_id:
                    title = str(version.get("name") or title).strip()
                    break
        if title:
            return title
    except (OSError, ValueError, TypeError, AttributeError):
        pass
    return ""


def parse_model_url(value: str) -> tuple[str, str | None]:
    model_id, version_id, _ = parse_civitai_model_url(value)
    return model_id, version_id


class CivitaiGui:
    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        self.root.title("Civitai Gallery Downloader")
        screen_height = self.root.winfo_screenheight()
        window_height = max(720, min(1030, screen_height - 50))
        self.root.geometry(f"760x{window_height}")
        self.root.minsize(660, min(740, window_height))
        self.events: queue.Queue = queue.Queue(maxsize=5000)
        self.progress_snapshot_lock = threading.Lock()
        self.progress_snapshot: tuple | None = None
        self.progress_marker_pending = False
        self.file_count_scan_active = False
        self.tag_search_generation = 0
        self.process: subprocess.Popen | None = None
        self.running = False
        self.cancel_requested = False
        self.target_key = ""
        self.resolved_folder_titles: dict[tuple[str, str | None], str] = {}
        self.settings = self._load_settings()

        self.url_var = tk.StringVar(value=self.settings.get("url", ""))
        self.output_var = tk.StringVar(value=self.settings.get("output", str(APP_DIR / "downloads")))
        self.quality_var = tk.StringVar(value=self.settings.get("quality", "Оригинал (HD)"))
        self.workers_var = tk.IntVar(value=self.settings.get("workers", 5))
        self.limit_var = tk.StringVar(value=str(self.settings.get("image_limit", 0)))
        self.sort_var = tk.StringVar(value=self.settings.get("sort", "Most Reactions"))
        self.period_var = tk.StringVar(value=self.settings.get("period", "AllTime"))
        self.base_models_var = tk.StringVar(value=self.settings.get("base_models", ""))
        self.username_var = tk.StringVar(value=self.settings.get("username", ""))
        self.tag_ids_var = tk.StringVar(value=self.settings.get("tag_ids", ""))
        saved_levels = self.settings.get("browsing_levels", [1, 2, 4, 8, 16])
        try:
            saved_levels = {int(level) for level in saved_levels}
        except (TypeError, ValueError):
            saved_levels = {1, 2, 4, 8, 16}
        self.level_vars = {
            lvl: tk.BooleanVar(value=(lvl in saved_levels))
            for lvl in (1, 2, 4, 8, 16)
        }
        self.orientation_var = tk.StringVar(value=self.settings.get("orientation", "Любая"))
        self.gender_var = tk.StringVar(value=self.settings.get("gender", "Любой"))
        self.min_width_var = tk.StringVar(value=str(self.settings.get("min_width", 0)))
        self.min_height_var = tk.StringVar(value=str(self.settings.get("min_height", 0)))
        self.min_reactions_var = tk.StringVar(value=str(self.settings.get("min_reactions", 0)))
        self.require_meta_var = tk.BooleanVar(value=bool(self.settings.get("require_meta", False)))
        self.save_meta_var = tk.BooleanVar(value=bool(self.settings.get("save_meta", False)))
        self.create_zip_var = tk.BooleanVar(value=bool(self.settings.get("create_zip", False)))
        self.include_words_var = tk.StringVar(value=self.settings.get("include_words", ""))
        self.exclude_words_var = tk.StringVar(value=self.settings.get("exclude_words", ""))
        self.skip_buzz_var = tk.BooleanVar(value=bool(self.settings.get("skip_buzz", True)))
        self.api_key_var = tk.StringVar()
        self.redownload_var = tk.BooleanVar(value=False)
        self.status_var = tk.StringVar(value="Вставь ссылку на страницу модели.")
        self.count_var = tk.StringVar(value="Загружено файлов: 0")
        self.progress_text_var = tk.StringVar(value="Ожидание запуска")

        self._build_ui()
        self.root.after(150, self._poll_events)
        self.root.after(1200, self._refresh_file_count)
        self.root.protocol("WM_DELETE_WINDOW", self._on_close)

    def _load_settings(self) -> dict:
        legacy_path = LEGACY_SETTINGS if SETTINGS != LEGACY_SETTINGS else None
        return load_settings(SETTINGS, legacy_path)

    def _save_settings(self) -> bool:
        self.settings.update({
            "url": self.url_var.get().strip(),
            "output": self.output_var.get().strip(),
            "quality": self.quality_var.get(),
            "workers": self.workers_var.get(),
            "image_limit": self.limit_var.get(),
            "sort": self.sort_var.get(),
            "period": self.period_var.get(),
            "base_models": self.base_models_var.get().strip(),
            "username": self.username_var.get().strip(),
            "tag_ids": self.tag_ids_var.get().strip(),
            "browsing_levels": [lvl for lvl, var in self.level_vars.items() if var.get()],
            "orientation": self.orientation_var.get(),
            "gender": self.gender_var.get(),
            "min_width": self.min_width_var.get().strip(),
            "min_height": self.min_height_var.get().strip(),
            "min_reactions": self.min_reactions_var.get().strip(),
            "require_meta": self.require_meta_var.get(),
            "save_meta": self.save_meta_var.get(),
            "create_zip": self.create_zip_var.get(),
            "include_words": self.include_words_var.get().strip(),
            "exclude_words": self.exclude_words_var.get().strip(),
            "skip_buzz": self.skip_buzz_var.get(),
        })
        self.settings.pop("nsfw", None)
        try:
            self.settings = save_settings(SETTINGS, self.settings)
            return True
        except (OSError, TypeError, ValueError) as error:
            messagebox.showwarning("Настройки не сохранены", f"Не удалось безопасно сохранить настройки: {error}")
            return False

    def _build_ui(self) -> None:
        self.root.minsize(850, 650)

        bottom_bar = ttk.Frame(self.root, padding=(16, 6, 16, 12))
        bottom_bar.pack(side="bottom", fill="x")

        scroll_container = ttk.Frame(self.root)
        scroll_container.pack(side="top", fill="both", expand=True)

        canvas = tk.Canvas(scroll_container, highlightthickness=0)
        v_scroll = ttk.Scrollbar(scroll_container, orient="vertical", command=canvas.yview)
        canvas.configure(yscrollcommand=v_scroll.set)
        v_scroll.pack(side="right", fill="y")
        canvas.pack(side="left", fill="both", expand=True)

        outer = ttk.Frame(canvas, padding=(16, 12, 16, 12))
        canvas_window = canvas.create_window((0, 0), window=outer, anchor="nw")

        outer.bind("<Configure>", lambda _e: canvas.configure(scrollregion=canvas.bbox("all")))
        canvas.bind("<Configure>", lambda e: canvas.itemconfigure(canvas_window, width=e.width))
        canvas.bind_all("<MouseWheel>", lambda e: canvas.yview_scroll(int(-1 * (e.delta / 120)), "units"))

        ttk.Label(outer, text="Civitai Gallery Downloader", font=("Segoe UI", 17, "bold")).pack(anchor="w")
        ttk.Label(outer, text="Вставь ссылку на модель, выбери фильтры и папку. Изображения сохраняются в исходном качестве; ZIP создаётся по отмеченной галочке.", wraplength=700).pack(anchor="w", pady=(4, 12))

        ttk.Label(outer, text="Ссылка на модель").pack(anchor="w")
        url_row = ttk.Frame(outer)
        url_row.pack(fill="x", pady=(3, 10))
        ttk.Entry(url_row, textvariable=self.url_var).pack(side="left", fill="x", expand=True)
        ttk.Button(url_row, text="Вставить", command=self._paste_url).pack(side="left", padx=(6, 0))

        ttk.Label(outer, text="Папка сохранения").pack(anchor="w")
        path_row = ttk.Frame(outer)
        path_row.pack(fill="x", pady=(3, 10))
        ttk.Entry(path_row, textvariable=self.output_var).pack(side="left", fill="x", expand=True)
        ttk.Button(path_row, text="Обзор…", command=self._choose_folder).pack(side="left", padx=(6, 0))
        self.folder_preview_var = tk.StringVar()
        ttk.Label(outer, textvariable=self.folder_preview_var, wraplength=700).pack(anchor="w", pady=(0, 8))
        self.url_var.trace_add("write", self._update_folder_preview)
        self.output_var.trace_add("write", self._update_folder_preview)
        self.create_zip_var.trace_add("write", self._update_folder_preview)
        self._update_folder_preview()

        ttk.Label(outer, text="API key (необязательно; без него API может ограничить выдачу публичным уровнем)").pack(anchor="w")
        api_row = ttk.Frame(outer)
        api_row.pack(fill="x", pady=(3, 9))
        self.api_key_entry = ttk.Entry(api_row, textvariable=self.api_key_var, show="•")
        self.api_key_entry.pack(side="left", fill="x", expand=True)
        self.api_key_visible = False
        self.api_key_toggle_btn = ttk.Button(api_row, text="Показать", width=10, command=self._toggle_api_key)
        self.api_key_toggle_btn.pack(side="left", padx=(6, 0))

        options = ttk.Frame(outer)
        options.pack(fill="x", pady=(0, 10))
        ttk.Label(options, text="Качество").pack(side="left")
        ttk.Combobox(options, textvariable=self.quality_var, values=("Оригинал (HD)", "Быстрее (SD)"), state="readonly", width=18).pack(side="left", padx=(7, 18))
        ttk.Label(options, text="Параллельных загрузок").pack(side="left")
        ttk.Spinbox(options, from_=1, to=16, textvariable=self.workers_var, width=5).pack(side="left", padx=(7, 18))
        ttk.Checkbutton(options, text="Скачать заново", variable=self.redownload_var).pack(side="left")

        limit_row = ttk.Frame(outer)
        limit_row.pack(fill="x", pady=(0, 10))
        ttk.Label(limit_row, text="Новых изображений за запуск (0 — все)").pack(side="left")
        ttk.Spinbox(limit_row, from_=0, to=100000, textvariable=self.limit_var, width=9).pack(side="left", padx=7)
        ttk.Label(outer, text="При повторном запуске ранее скачанные файлы сохраняются и тоже попадут в ZIP.", wraplength=700).pack(anchor="w", pady=(0, 8))
        ttk.Label(outer, text="Лимит может быть превышен, чтобы докачать все изображения начатой карусели.", wraplength=700).pack(anchor="w", pady=(0, 8))

        filters = ttk.LabelFrame(outer, text="Фильтры галереи", padding=(9, 6))
        filters.pack(fill="x", pady=(0, 9))
        row1 = ttk.Frame(filters)
        row1.pack(fill="x", pady=2)
        ttk.Label(row1, text="Сортировка").pack(side="left")
        ttk.Combobox(row1, textvariable=self.sort_var, values=("Most Reactions", "Most Comments", "Most Collected", "Newest", "Oldest", "Random"), state="readonly", width=19).pack(side="left", padx=(6, 14))
        ttk.Label(row1, text="Период").pack(side="left")
        ttk.Combobox(row1, textvariable=self.period_var, values=("AllTime", "Year", "Month", "Week", "Day"), state="readonly", width=11).pack(side="left", padx=6)
        row2 = ttk.Frame(filters)
        row2.pack(fill="x", pady=2)
        ttk.Label(row2, text="Base model").pack(side="left")
        ttk.Entry(row2, textvariable=self.base_models_var, width=26).pack(side="left", fill="x", expand=True, padx=6)
        row3 = ttk.Frame(filters)
        row3.pack(fill="x", pady=2)
        ttk.Label(row3, text="Автор").pack(side="left")
        ttk.Entry(row3, textvariable=self.username_var, width=24).pack(side="left", fill="x", expand=True, padx=(6, 14))
        ttk.Label(row3, text="Tag ID(s)").pack(side="left")
        ttk.Entry(row3, textvariable=self.tag_ids_var, width=16).pack(side="left", padx=(6, 4))
        ttk.Button(row3, text="Найти", width=7, command=self._open_tag_search).pack(side="left", padx=(0, 4))

        row_rating = ttk.Frame(filters)
        row_rating.pack(fill="x", pady=2)
        ttk.Label(row_rating, text="Уровни:").pack(side="left")
        for lvl, label in ((1, "PG"), (2, "PG-13"), (4, "R"), (8, "X"), (16, "XXX")):
            ttk.Checkbutton(row_rating, text=label, variable=self.level_vars[lvl]).pack(side="left", padx=(6, 2))
        ttk.Button(row_rating, text="SFW", width=5, command=lambda: self._set_rating_preset((1, 2))).pack(side="left", padx=(10, 2))
        ttk.Button(row_rating, text="Без XXX", width=8, command=lambda: self._set_rating_preset((1, 2, 4, 8))).pack(side="left", padx=2)
        ttk.Button(row_rating, text="Все", width=5, command=lambda: self._set_rating_preset((1, 2, 4, 8, 16))).pack(side="left", padx=2)

        ttk.Label(filters, text="Скачиваются изображения именно из Gallery, не превью карточки модели. После загрузки одиночные арты раскладываются по уровню, а изображения одного поста — вместе в папку по максимальному уровню поста.", wraplength=700).pack(anchor="w", pady=(3, 0))

        extra = ttk.LabelFrame(outer, text="Дополнительные фильтры (до скачивания)", padding=(9, 6))
        extra.pack(fill="x", pady=(0, 9))
        erow1 = ttk.Frame(extra)
        erow1.pack(fill="x", pady=2)
        ttk.Label(erow1, text="Ориентация").pack(side="left")
        ttk.Combobox(erow1, textvariable=self.orientation_var, values=("Любая", "Портрет", "Альбом", "Квадрат"), state="readonly", width=11).pack(side="left", padx=(6, 10))
        ttk.Label(erow1, text="Пол").pack(side="left")
        ttk.Combobox(erow1, textvariable=self.gender_var, values=("Любой", "Только девушки", "Только парни"), state="readonly", width=15).pack(side="left", padx=(6, 10))
        ttk.Label(erow1, text="Мин. W").pack(side="left")
        ttk.Entry(erow1, textvariable=self.min_width_var, width=6).pack(side="left", padx=(4, 10))
        ttk.Label(erow1, text="Мин. H").pack(side="left")
        ttk.Entry(erow1, textvariable=self.min_height_var, width=6).pack(side="left", padx=(4, 10))
        ttk.Label(erow1, text="Мин. реакций").pack(side="left")
        ttk.Entry(erow1, textvariable=self.min_reactions_var, width=6).pack(side="left", padx=4)

        erow2 = ttk.Frame(extra)
        erow2.pack(fill="x", pady=2)
        ttk.Label(erow2, text="Есть в промпте").pack(side="left")
        ttk.Entry(erow2, textvariable=self.include_words_var, width=22).pack(side="left", fill="x", expand=True, padx=(6, 12))
        ttk.Label(erow2, text="Исключить слова (через запятую)").pack(side="left")
        ttk.Entry(erow2, textvariable=self.exclude_words_var, width=22).pack(side="left", fill="x", expand=True, padx=6)

        bl_row = ttk.Frame(extra)
        bl_row.pack(fill="x", pady=(2, 0))
        ttk.Checkbutton(
            bl_row,
            text="Пропускать нежелательные промпты (чёрный список)",
            variable=self.skip_buzz_var,
        ).pack(side="left")
        ttk.Button(bl_row, text="Редактор чёрного списка...", command=self._open_blocklist_editor).pack(side="right")
        ttk.Button(extra, text="Чёрный список авторов...", command=lambda: open_author_editor(self.root)).pack(anchor="w", pady=(4, 0))
        ttk.Label(
            extra,
            text="Проверяются известные варианты тегов в промпте каждого кадра; отсутствие промпта само по себе не является причиной пропуска.",
            wraplength=700,
        ).pack(anchor="w", pady=(1, 0))
        ttk.Checkbutton(extra, text="Только с метаданными генерации (пропускать картинки без промпта/параметров)", variable=self.require_meta_var).pack(anchor="w", pady=(2, 0))
        ttk.Checkbutton(extra, text="Сохранять .txt файлы с метаданными рядом с картинками", variable=self.save_meta_var).pack(anchor="w", pady=(2, 0))
        ttk.Checkbutton(extra, text="Создавать ZIP-архив после загрузки", variable=self.create_zip_var).pack(anchor="w", pady=(2, 0))
        ttk.Label(extra, text="Фильтр пола условный: пропускает изображения без явных маркеров пола, но убирает промпты с маркерами противоположного пола.", wraplength=700).pack(anchor="w", pady=(3, 0))

        actions = ttk.Frame(bottom_bar)
        actions.pack(fill="x", pady=(0, 6))
        self.start_button = ttk.Button(actions, command=self._start)
        self.start_button.pack(side="left")
        self.create_zip_var.trace_add("write", self._update_start_button_text)
        self._update_start_button_text()
        self.stop_button = ttk.Button(actions, text="Остановить", command=self._stop, state="disabled")
        self.stop_button.pack(side="left", padx=7)
        ttk.Button(actions, text="Открыть папку", command=self._open_output).pack(side="right")

        progress_row = ttk.Frame(bottom_bar)
        progress_row.pack(fill="x", pady=(2, 3))
        self.progress_bar = ttk.Progressbar(progress_row, mode="indeterminate", length=300)
        self.progress_bar.pack(side="left", fill="x", expand=True)
        ttk.Label(progress_row, textvariable=self.progress_text_var, width=32, anchor="e").pack(side="left", padx=(8, 0))
        ttk.Label(bottom_bar, textvariable=self.status_var, wraplength=640).pack(anchor="w", pady=(0, 3))
        ttk.Label(bottom_bar, textvariable=self.count_var).pack(anchor="w", pady=(0, 5))
        self.log = scrolledtext.ScrolledText(bottom_bar, height=8, state="disabled", wrap="word", font=("Consolas", 9))
        self.log.pack(fill="x", expand=False)
        self.log.tag_configure("error", foreground="#c62828")
        self.log.tag_configure("skip", foreground="#ef6c00")
        self.log.tag_configure("ok", foreground="#2e7d32")

    def _paste_url(self) -> None:
        try:
            self.url_var.set(self.root.clipboard_get().strip())
        except tk.TclError:
            self.status_var.set("Буфер обмена пуст.")

    def _choose_folder(self) -> None:
        path = filedialog.askdirectory(initialdir=self.output_var.get() or str(APP_DIR))
        if path:
            self.output_var.set(path)

    def _folder_name_for_url(self, value: str) -> str:
        try:
            model_id, version_id = parse_model_url(value)
            title = self.resolved_folder_titles.get((model_id, version_id))
            if title:
                safe_title = re.sub(r'[<>:"/\\|?*\t\n\r]+', "_", title).strip(". _")
                safe_title = re.sub(r"\s+", " ", safe_title)
                identifier = version_id if version_id else model_id
                safe_title = safe_title[:140].rstrip(". _")
                if safe_title:
                    return f"{safe_title} [{identifier}]"
            slug = unquote(urlparse(value.strip()).path.rstrip("/").rsplit("/", 1)[-1])
            if not slug or slug.isdigit():
                slug = f"modelVersion_{version_id}" if version_id else f"model_{model_id}"
            slug = re.sub(r'[<>:"/\\|?*\t\n\r]+', "_", slug).strip(". _")
            slug = re.sub(r"_+", "_", slug)[:180].strip("_ ")
            if version_id:
                return f"version-{version_id}-{slug}" if slug else f"version-{version_id}"
            return f"model-{model_id}-{slug}" if slug else f"model-{model_id}"
        except ValueError:
            return "<slug модели из ссылки>"

    def _update_folder_preview(self, *_: object) -> None:
        output = Path(self.output_var.get().strip() or APP_DIR / "downloads").expanduser().resolve()
        folder_name = self._folder_name_for_url(self.url_var.get())
        try:
            model_id, version_id = parse_model_url(self.url_var.get())
            subdir = "Model_Version_ID_Search" if version_id else "Model_ID_Search"
            zip_name = f"civitai-version-{version_id}.zip" if version_id else f"civitai-model-{model_id}.zip"
            zip_status = f"ZIP: {Path(output) / zip_name}" if self.create_zip_var.get() else "ZIP: отключён"
            self.folder_preview_var.set(f"Изображения: {subdir}\\{folder_name}  ·  {zip_status}")
        except ValueError:
            self.folder_preview_var.set(f"Изображения: Model_ID_Search\\{folder_name}")

    def _update_start_button_text(self, *_: object) -> None:
        if hasattr(self, "start_button"):
            label = "Скачать галерею и создать ZIP" if self.create_zip_var.get() else "Скачать галерею"
            self.start_button.configure(text=label)

    def _open_output(self) -> None:
        folder = Path(self.output_var.get().strip() or APP_DIR / "downloads")
        folder.mkdir(parents=True, exist_ok=True)
        subprocess.Popen(["explorer.exe", str(folder)])

    def _target_paths(
        self,
        model_id: str,
        version_id: str | None,
        folder_name: str | None = None,
        output_dir: str | Path | None = None,
    ) -> tuple[Path, Path]:
        output_value = output_dir if output_dir is not None else self.output_var.get().strip()
        output = Path(output_value).expanduser().resolve()
        if version_id:
            folder = folder_name or f"modelVersion_{version_id}"
            return output / "Model_Version_ID_Search" / folder, output / f"civitai-version-{version_id}.zip"
        folder = folder_name or f"model_{model_id}"
        return output / "Model_ID_Search" / folder, output / f"civitai-model-{model_id}.zip"

    def _start(self) -> None:
        if self.running:
            return
        try:
            model_id, version_id, source_url = parse_civitai_model_url(self.url_var.get())
            if not self.output_var.get().strip():
                raise ValueError("Выбери папку для загрузки.")
            if not DOWNLOADER.exists():
                raise ValueError(f"Не найден файл загрузчика приложения: {DOWNLOADER}")
            if not PYTHON.exists():
                raise ValueError("Не найдено Python-окружение. Запусти файл Запустить_приложение.bat.")
            workers = int(self.workers_var.get())
            if not 1 <= workers <= 16:
                raise ValueError("Параллельных загрузок должно быть от 1 до 16.")
            image_limit = int(self.limit_var.get())
            if not 0 <= image_limit <= 100000:
                raise ValueError("Лимит должен быть числом от 0 до 100000. Укажи 0, чтобы скачать всю галерею.")
            tag_ids = [value.strip() for value in self.tag_ids_var.get().split(",") if value.strip()]
            if tag_ids and not all(value.isdigit() for value in tag_ids):
                raise ValueError("Tag ID(s) должен содержать числовые ID, разделённые запятыми.")
            selected_levels = [lvl for lvl, var in self.level_vars.items() if var.get()]
            if not selected_levels:
                raise ValueError("Выбери хотя бы один уровень возрастного рейтинга (PG / PG-13 / R / X / XXX).")
            min_w = int(self.min_width_var.get().strip() or 0)
            min_h = int(self.min_height_var.get().strip() or 0)
            min_react = int(self.min_reactions_var.get().strip() or 0)
            if min_w < 0 or min_h < 0 or min_react < 0:
                raise ValueError("Минимальные ширина, высота и реакции не могут быть отрицательными.")
            orientation_map = {"Любая": "any", "Портрет": "portrait", "Альбом": "landscape", "Квадрат": "square"}
            gender_map = {"Любой": "any", "Только девушки": "female_only", "Только парни": "male_only"}
            if self.orientation_var.get() not in orientation_map:
                raise ValueError("Выбери один из поддерживаемых вариантов ориентации.")
            if self.gender_var.get() not in gender_map:
                raise ValueError("Выбери один из поддерживаемых вариантов фильтра пола.")
            if self.quality_var.get() not in {"Оригинал (HD)", "Быстрее (SD)"}:
                raise ValueError("Выбери поддерживаемое качество изображения.")
            parse_csv = lambda value: tuple(part.strip() for part in value.split(",") if part.strip())
            filter_policy = FilterPolicy(
                browsing_levels=tuple(selected_levels),
                orientation=orientation_map.get(self.orientation_var.get(), "any"),
                min_width=min_w,
                min_height=min_h,
                min_reactions=min_react,
                require_meta=self.require_meta_var.get(),
                include_words=parse_csv(self.include_words_var.get()),
                exclude_words=parse_csv(self.exclude_words_var.get()),
                gender=gender_map.get(self.gender_var.get(), "any"),
                skip_prompt_blacklist=self.skip_buzz_var.get(),
                allow_unknown_rating=False,
            )
            job = JobSpec(
                source="civitai",
                source_url=source_url,
                output_dir=self.output_var.get().strip(),
                model_id=model_id,
                version_id=version_id,
                username=self.username_var.get().strip() or None,
                tag_ids=tuple(tag_ids),
                base_models=parse_csv(self.base_models_var.get()),
                sort=self.sort_var.get(),
                period=self.period_var.get(),
                quality="original" if self.quality_var.get().startswith("Оригинал") else "sd",
                image_limit=image_limit,
                workers=workers,
                redownload=self.redownload_var.get(),
                save_meta=self.save_meta_var.get(),
                create_zip=self.create_zip_var.get(),
                filter_policy=filter_policy,
            )
        except (ValueError, OSError) as error:
            messagebox.showerror("Не могу начать загрузку", str(error))
            return

        if self.running:
            return
        api_key = self.api_key_var.get().strip()
        self.running = True
        self.cancel_requested = False
        self.start_button.configure(state="disabled")
        self.status_var.set("Получаю название модели из Civitai…")
        threading.Thread(
            target=self._resolve_folder_title,
            args=(job, api_key),
            daemon=True,
        ).start()

    def _resolve_folder_title(self, job: JobSpec, api_key: str) -> None:
        title = fetch_civitai_folder_title(job.model_id, job.version_id, api_key)
        if self.cancel_requested:
            self.events.put(("cancelled",))
            return
        try:
            self.root.after(0, self._start_download, job, title, api_key)
        except tk.TclError:
            pass

    def _start_download(self, job: JobSpec, title: str, api_key: str) -> None:
        try:
            self._start_download_impl(job, title, api_key)
        except Exception as error:
            self.events.put(("error", f"Не удалось подготовить загрузку: {error}"))

    def _start_download_impl(self, job: JobSpec, title: str, api_key: str) -> None:
        model_id, version_id = job.model_id, job.version_id
        if title:
            self.resolved_folder_titles[(model_id, version_id)] = title

        target = f"version:{version_id}" if version_id else f"model:{model_id}"
        self.target_key = target
        output = Path(job.output_dir)
        output.mkdir(parents=True, exist_ok=True)
        raw_url = job.source_url
        safe_url_name = self._folder_name_for_url(raw_url)
        image_folder, zip_path = self._target_paths(model_id, version_id, safe_url_name or None, job.output_dir)
        self.current_image_folder = image_folder
        self.download_limit = job.image_limit
        self.progress_over_limit = False
        self.progress_bar.stop()
        if job.image_limit:
            self.progress_bar.configure(mode="determinate", maximum=job.image_limit, value=0)
            self.progress_text_var.set(f"0 / {job.image_limit} новых")
        else:
            self.progress_bar.configure(mode="indeterminate", maximum=100, value=0)
            self.progress_bar.start(12)
            self.progress_text_var.set("Сбор галереи…")
        previous_output = self.settings.get(f"output:{target}")
        changed_output = bool(previous_output and Path(previous_output) != output)
        previous_folder = self.settings.get(f"folder:{target}")
        changed_folder = bool(previous_folder and Path(previous_folder) != image_folder)
        if not previous_folder and previous_output and not image_folder.exists():
            # Upgrade from versions that only remembered the output root and used
            # a different folder name: tracked rows point at files in that folder.
            changed_folder = True
        redownload = job.redownload or changed_output or changed_folder
        self.settings[f"output:{target}"] = str(output)
        self.settings[f"folder:{target}"] = str(image_folder)
        self._save_settings()

        if version_id:
            self.status_var.set(f"Версия {version_id}: получаю список через API…")
        else:
            self.status_var.set(f"Модель {model_id}: получаю список через API…")
        if job.image_limit:
            self.status_var.set(f"Лимит: до {job.image_limit} новых изображений за этот запуск.")
        effective_job = replace(job, target_dir=str(image_folder), redownload=redownload)
        args = build_downloader_args(effective_job, folder_name=safe_url_name)
        policy = effective_job.filter_policy
        if (changed_output or changed_folder) and not job.redownload:
            self._append_log("Папка изменилась: повторно загружаю этот target, иначе SQLite пропустил бы готовые файлы.")
        self._append_log(
            f"Задание {effective_job.canonical_hash()[:12]} · Фильтры API: sort={effective_job.sort}, period={effective_job.period}, "
            f"browsingLevel={sum(policy.browsing_levels)}, baseModel={','.join(effective_job.base_models) or 'all'}, "
            f"creator={effective_job.username or 'all'}, tagIds={','.join(effective_job.tag_ids) or 'all'}, "
            f"skipPromptBlacklist={policy.skip_prompt_blacklist}"
        )
        self._append_log("Запуск: " + " ".join(args[:-2]))
        self.stop_button.configure(state="normal")
        self.api_key_var.set("")
        thread = threading.Thread(
            target=self._run_download,
            args=(args, image_folder, zip_path, api_key, raw_url, job.create_zip,
                  "modelVersion" if version_id else "model", version_id or model_id,
                  "HD" if job.quality == "original" else "SD"),
            daemon=True,
        )
        thread.start()

    def _run_download(
        self, args: list[str], image_folder: Path, zip_path: Path, api_key: str,
        url_text: str, create_zip: bool, target_type: str, target_id: str, quality: str,
    ) -> None:
        try:
            flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
            environment = os.environ.copy()
            environment.pop("CIVITAI_API_KEY", None)
            if api_key:
                environment["CIVITAI_API_KEY"] = api_key
            image_folder.mkdir(parents=True, exist_ok=True)
            if image_folder.exists():
                if url_text:
                    try:
                        (image_folder / "civitai_link.url").write_text(
                            f"[InternetShortcut]\nURL={url_text}\n", encoding="utf-8"
                        )
                    except OSError:
                        pass
            self.process = subprocess.Popen(
                [str(PYTHON), "-u", str(DOWNLOADER), *args],
                cwd=REPO_DIR,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=False,
                env=environment,
                creationflags=flags,
            )
            assert self.process.stdout is not None
            pending = ""
            decoder = codecs.getincrementaldecoder("utf-8")("replace")
            while True:
                chunk = os.read(self.process.stdout.fileno(), 4096)
                if not chunk:
                    break
                pending += decoder.decode(chunk)
                lines = re.split(r"[\r\n]+", pending)
                pending = lines.pop()
                for line in lines:
                    if line.strip():
                        self._handle_child_line(line.strip())
            pending += decoder.decode(b"", final=True)
            if pending.strip():
                self._handle_child_line(pending.strip())
            exit_code = self.process.wait()
            if exit_code != 0:
                if self.cancel_requested:
                    self.events.put(("cancelled",))
                    return
                self.events.put(("done", exit_code, None, None))
                return

            final_folder = image_folder

            if not create_zip:
                self.events.put(("progress-complete",))
                self.events.put(("done", 0, None, f"Готово! Изображения сохранены в {final_folder} (ZIP отключён)."))
                return

            self.events.put(("status", "Скачивание закончено. Собираю ZIP…"))
            self.events.put(("progress-mode", "indeterminate", "Упаковка ZIP…"))
            pack = subprocess.Popen(
                [
                    str(PYTHON), str(ZIPPER), str(final_folder), str(zip_path),
                    "--database", str(REPO_DIR / "tracking_database.sqlite"),
                    "--target-type", target_type, "--target-id", target_id, "--quality", quality,
                ],
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=False,
                cwd=APP_DIR,
                creationflags=flags,
            )
            self.process = pack
            assert pack.stdout is not None
            pending = ""
            decoder = codecs.getincrementaldecoder("utf-8")("replace")
            while True:
                chunk = os.read(pack.stdout.fileno(), 4096)
                if not chunk:
                    break
                pending += decoder.decode(chunk)
                lines = re.split(r"[\r\n]+", pending)
                pending = lines.pop()
                for line in lines:
                    if line.strip():
                        self._handle_zip_line(line.strip())
            pending += decoder.decode(b"", final=True)
            if pending.strip():
                self._handle_zip_line(pending.strip())
            pack_code = pack.wait()
            if self.cancel_requested:
                self.events.put(("cancelled",))
                return
            if pack_code == 0:
                self.events.put(("progress-complete",))
            self.events.put(("done", pack_code, str(zip_path) if pack_code == 0 else None, None))
        except Exception as error:
            self.events.put(("error", str(error)))

    def _stop(self) -> None:
        self.cancel_requested = True
        if self.process and self.process.poll() is None:
            self.status_var.set("Останавливаю. Уже завершённые файлы останутся учтены SQLite.")
            process = self.process
            process.terminate()
            self.root.after(5000, lambda: process.kill() if process.poll() is None else None)
            self.stop_button.configure(state="disabled")
        elif self.running:
            self.events.put(("cancelled",))

    def _handle_child_line(self, line: str) -> None:
        if line.startswith("GUI_EVENT "):
            try:
                event = json.loads(line[len("GUI_EVENT "):])
                if event.get("version") != 1:
                    raise ValueError("unsupported GUI event version")
                if event.get("type") == "download-count":
                    self._publish_progress_event(("download-count", int(event["count"])))
                elif event.get("type") == "page-progress":
                    self._publish_progress_event(("download-progress", int(event["page"]), int(event["downloaded"]), int(event["skipped"]), int(event["api_items"])))
                else:
                    self.events.put(("log", f"Событие загрузчика не поддерживается: {event.get('type')}"))
            except (ValueError, KeyError, TypeError, json.JSONDecodeError) as error:
                self.events.put(("log", f"Некорректное событие загрузчика: {error}"))
            return
        # tqdm refreshes the terminal with carriage returns; keep those transient
        # byte counters out of the persistent application log.
        if re.search(r"\d+%\|.*\|.*\[.*(?:it/s|s/it)\]", line):
            return
        if line.strip():
            self.events.put(("log", line.strip()))

    def _handle_zip_line(self, line: str) -> None:
        if line.startswith("GUI_EVENT "):
            try:
                event = json.loads(line[len("GUI_EVENT "):])
                if event.get("version") != 1 or event.get("type") != "zip-progress":
                    raise ValueError("unsupported ZIP event")
                self._publish_progress_event(("zip-progress", int(event["packed"]), int(event["total"])))
            except (ValueError, KeyError, TypeError, json.JSONDecodeError) as error:
                self.events.put(("log", f"Некорректное событие ZIP: {error}"))
            return
        if line.strip():
            self.events.put(("log", line.strip()))

    def _publish_progress_event(self, event: tuple) -> None:
        with self.progress_snapshot_lock:
            self.progress_snapshot = event
            if self.progress_marker_pending:
                return
            self.progress_marker_pending = True
        self.events.put(("progress-snapshot",))

    def _update_download_progress(self, downloaded: int) -> None:
        limit = getattr(self, "download_limit", 0)
        if limit and downloaded > limit:
            if not getattr(self, "progress_over_limit", False):
                self.progress_bar.stop()
                self.progress_bar.configure(mode="indeterminate", maximum=100, value=0)
                self.progress_bar.start(12)
                self.progress_over_limit = True
            self.progress_text_var.set(f"{downloaded} новых · докачка каруселей (лимит {limit})")
            return
        if self.progress_bar.cget("mode") == "determinate":
            self.progress_bar.configure(value=downloaded)
            self.progress_text_var.set(f"{downloaded} / {int(float(self.progress_bar.cget('maximum')))} новых")
        else:
            self.progress_text_var.set(f"Скачано {downloaded} новых")

    def _toggle_api_key(self) -> None:
        self.api_key_visible = not self.api_key_visible
        self.api_key_entry.configure(show="" if self.api_key_visible else "•")
        self.api_key_toggle_btn.configure(text="Скрыть" if self.api_key_visible else "Показать")

    def _blocklist_paths(self) -> tuple[Path, Path]:
        cat_path = SETTINGS.parent / "prompt_blocklist_categories.json"
        flat_path = REPO_DIR / "prompt_blocklist.json"
        return cat_path, flat_path

    def _open_blocklist_editor(self) -> None:
        cat_path, flat_path = self._blocklist_paths()
        config = BlocklistConfig.load(cat_path, fallback_flat_path=flat_path)

        win = tk.Toplevel(self.root)
        win.title("Редактор чёрного списка промптов")
        win.geometry("760x520")
        win.transient(self.root)
        win.grab_set()

        top = ttk.Frame(win, padding=10)
        top.pack(fill="both", expand=True)

        ttk.Label(
            top,
            text="Категории и слова проверяются по границам слов (учитываются _ , - , пробелы и регистр). Отсутствие промпта не вызывает пропуск.",
            wraplength=720,
        ).pack(anchor="w", pady=(0, 8))

        search_row = ttk.Frame(top)
        search_row.pack(fill="x", pady=(0, 8))
        ttk.Label(search_row, text="Поиск:").pack(side="left")
        search_var = tk.StringVar()
        ttk.Entry(search_row, textvariable=search_var).pack(side="left", fill="x", expand=True, padx=(6, 12))

        body = ttk.Frame(top)
        body.pack(fill="both", expand=True)

        left = ttk.Frame(body, width=240)
        left.pack(side="left", fill="y", padx=(0, 10))
        ttk.Label(left, text="Категории").pack(anchor="w")
        cat_list = tk.Listbox(left, exportselection=False, width=28)
        cat_list.pack(fill="both", expand=True, pady=(4, 6))

        cat_btns = ttk.Frame(left)
        cat_btns.pack(fill="x")
        cat_enabled_var = tk.BooleanVar(value=True)
        cat_chk = ttk.Checkbutton(cat_btns, text="Активна", variable=cat_enabled_var)
        cat_chk.pack(side="left")

        new_cat_row = ttk.Frame(left)
        new_cat_row.pack(fill="x", pady=(6, 0))
        new_cat_var = tk.StringVar()
        ttk.Entry(new_cat_row, textvariable=new_cat_var, width=16).pack(side="left", fill="x", expand=True)

        right = ttk.Frame(body)
        right.pack(side="left", fill="both", expand=True)
        ttk.Label(right, text="Слова в категории").pack(anchor="w")
        word_list = tk.Listbox(right, exportselection=False)
        word_list.pack(fill="both", expand=True, pady=(4, 6))

        word_row = ttk.Frame(right)
        word_row.pack(fill="x")
        new_word_var = tk.StringVar()
        ttk.Entry(word_row, textvariable=new_word_var).pack(side="left", fill="x", expand=True, padx=(0, 6))

        def current_cat_index() -> int | None:
            sel = cat_list.curselection()
            return int(sel[0]) if sel else None

        def refresh_categories(select_idx: int = 0) -> None:
            cat_list.delete(0, "end")
            for c in config.categories:
                prefix = "[✓] " if c.enabled else "[ ] "
                cat_list.insert("end", f"{prefix}{c.name} ({len(c.words)})")
            if config.categories:
                idx = min(select_idx, len(config.categories) - 1)
                cat_list.selection_set(idx)
                refresh_words()

        def refresh_words(*_args) -> None:
            word_list.delete(0, "end")
            idx = current_cat_index()
            if idx is None or idx >= len(config.categories):
                return
            cat = config.categories[idx]
            cat_enabled_var.set(cat.enabled)
            q = search_var.get().strip().lower()
            for w in cat.words:
                if not q or q in w.lower():
                    word_list.insert("end", w)

        def on_toggle_cat() -> None:
            idx = current_cat_index()
            if idx is None:
                return
            config.categories[idx].enabled = cat_enabled_var.get()
            refresh_categories(idx)

        def on_add_cat() -> None:
            name = new_cat_var.get().strip()
            if not name:
                return
            config.add_category(name)
            new_cat_var.set("")
            refresh_categories(len(config.categories) - 1)

        def on_add_word() -> None:
            idx = current_cat_index()
            if idx is None:
                return
            w = new_word_var.get().strip()
            if w and config.add_word(config.categories[idx].name, w):
                new_word_var.set("")
                refresh_categories(idx)

        def on_remove_word() -> None:
            idx = current_cat_index()
            wsel = word_list.curselection()
            if idx is None or not wsel:
                return
            word = word_list.get(wsel[0])
            config.remove_word(config.categories[idx].name, word)
            refresh_categories(idx)

        def on_import() -> None:
            p = filedialog.askopenfilename(title="Импорт чёрного списка", filetypes=[("JSON", "*.json")])
            if not p:
                return
            loaded = BlocklistConfig.load(Path(p))
            config.categories = loaded.categories
            refresh_categories(0)

        def on_export() -> None:
            p = filedialog.asksaveasfilename(title="Экспорт чёрного списка", defaultextension=".json", filetypes=[("JSON", "*.json")])
            if not p:
                return
            config.save(Path(p))

        def on_save() -> None:
            config.save(cat_path)
            config.sync_flat_blocklist(flat_path)
            self._append_log(f"Чёрный список сохранён: {len(config.active_words())} активных слов.")
            win.destroy()

        cat_chk.configure(command=on_toggle_cat)
        cat_list.bind("<<ListboxSelect>>", refresh_words)
        search_var.trace_add("write", refresh_words)
        ttk.Button(new_cat_row, text="+ Категория", command=on_add_cat).pack(side="left", padx=(6, 0))
        ttk.Button(word_row, text="Добавить", command=on_add_word).pack(side="left", padx=(0, 6))
        ttk.Button(word_row, text="Удалить", command=on_remove_word).pack(side="left")

        footer = ttk.Frame(top)
        footer.pack(fill="x", pady=(10, 0))
        ttk.Button(footer, text="Импорт JSON...", command=on_import).pack(side="left")
        ttk.Button(footer, text="Экспорт JSON...", command=on_export).pack(side="left", padx=(6, 0))
        ttk.Button(footer, text="Отмена", command=win.destroy).pack(side="right")
        ttk.Button(footer, text="Сохранить", command=on_save).pack(side="right", padx=(0, 6))

        refresh_categories(0)

    def _append_log(self, line: str) -> None:
        low = line.lower()
        tag = None
        if any(k in low for k in ("ошибка", "error", "traceback", "failed")):
            tag = "error"
        elif any(k in low for k in ("пропущ", "skip", "blocked")):
            tag = "skip"
        elif any(k in low for k in ("скачан", "готов", "сохранён", "created")):
            tag = "ok"
        self.log.configure(state="normal")
        if tag:
            self.log.insert("end", line + "\n", tag)
        else:
            self.log.insert("end", line + "\n")
        line_count = int(self.log.index("end-1c").split(".")[0])
        if line_count > 2000:
            self.log.delete("1.0", f"{line_count - 1500}.0")
        self.log.see("end")
        self.log.configure(state="disabled")

    def _poll_events(self) -> None:
        try:
            while True:
                event = self.events.get_nowait()
                if event[0] == "log":
                    self._append_log(event[1])
                elif event[0] == "status":
                    self.status_var.set(event[1])
                elif event[0] == "download-progress":
                    _, page, downloaded, skipped, api_items = event
                    if self.progress_bar.cget("mode") != "indeterminate":
                        self._update_download_progress(downloaded)
                    elif not getattr(self, "progress_over_limit", False):
                        self.progress_text_var.set(f"Стр. {page} · скачано {downloaded}")
                    self.count_var.set(f"Страница: {page} · пропущено: {skipped} · получено: {api_items}")
                elif event[0] == "download-count":
                    self._update_download_progress(event[1])
                elif event[0] == "progress-snapshot":
                    with self.progress_snapshot_lock:
                        snapshot = self.progress_snapshot
                        self.progress_snapshot = None
                        self.progress_marker_pending = False
                    if snapshot:
                        kind = snapshot[0]
                        if kind == "download-count":
                            self._update_download_progress(snapshot[1])
                        elif kind == "download-progress":
                            _, page, downloaded, skipped, api_items = snapshot
                            if self.progress_bar.cget("mode") != "indeterminate":
                                self._update_download_progress(downloaded)
                            elif not getattr(self, "progress_over_limit", False):
                                self.progress_text_var.set(f"Стр. {page} · скачано {downloaded}")
                            self.count_var.set(f"Страница: {page} · пропущено: {skipped} · получено: {api_items}")
                        elif kind == "zip-progress":
                            _, packed, total = snapshot
                            self.progress_bar.stop()
                            self.progress_bar.configure(mode="determinate", maximum=max(total, 1), value=packed)
                            self.progress_text_var.set(f"ZIP {packed} / {total}")
                elif event[0] == "file-count":
                    self.file_count_scan_active = False
                    self.count_var.set(f"Изображений в папке: {event[1]}")
                elif event[0] == "file-count-error":
                    self.file_count_scan_active = False
                    self._append_log(f"Не удалось обновить число файлов: {event[1]}")
                elif event[0] == "progress-mode":
                    _, mode, label = event
                    self.progress_bar.stop()
                    self.progress_bar.configure(mode=mode, maximum=100, value=0)
                    if mode == "indeterminate":
                        self.progress_bar.start(12)
                    self.progress_text_var.set(label)
                elif event[0] == "zip-progress":
                    _, packed, total = event
                    self.progress_bar.stop()
                    self.progress_bar.configure(mode="determinate", maximum=max(total, 1), value=packed)
                    self.progress_text_var.set(f"ZIP {packed} / {total}")
                elif event[0] == "progress-complete":
                    self.progress_bar.stop()
                    self.progress_bar.configure(mode="determinate", maximum=1, value=1)
                    self.progress_text_var.set("Завершено")
                elif event[0] == "error":
                    self.status_var.set("Ошибка запуска.")
                    self.progress_bar.stop()
                    self.progress_text_var.set("Ошибка")
                    self._append_log(event[1])
                    self._finish_ui()
                elif event[0] == "cancelled":
                    self.status_var.set("Загрузка отменена. Уже завершённые файлы сохранены и учтены.")
                    self.progress_bar.stop()
                    self.progress_text_var.set("Отменено")
                    self._finish_ui()
                elif event[0] == "done":
                    _, code, zip_path, message = event
                    if message:
                        for line in message.splitlines():
                            self._append_log(line)
                    if code == 0 and zip_path:
                        self.status_var.set(f"Готово. ZIP создан: {zip_path}")
                    elif code == 0:
                        self.status_var.set(message.splitlines()[0] if message else "Готово.")
                    else:
                        self.status_var.set(f"Остановлено или завершилось с кодом {code}. Нажми скачать ещё раз для продолжения.")
                        self.progress_bar.stop()
                        self.progress_text_var.set("Остановлено / ошибка")
                    self._finish_ui()
        except queue.Empty:
            pass
        self.root.after(150, self._poll_events)

    def _finish_ui(self) -> None:
        self.running = False
        self.process = None
        self.start_button.configure(state="normal")
        self.stop_button.configure(state="disabled")

    def _refresh_file_count(self) -> None:
        folder = getattr(self, "current_image_folder", None)
        if self.target_key and folder and not self.file_count_scan_active:
            self.file_count_scan_active = True

            def count_files() -> None:
                try:
                    count = 0
                    pending = [Path(folder)]
                    while pending:
                        current = pending.pop()
                        try:
                            with os.scandir(current) as entries:
                                for entry in entries:
                                    if entry.is_dir(follow_symlinks=False):
                                        pending.append(Path(entry.path))
                                    elif entry.is_file(follow_symlinks=False) and Path(entry.name).suffix.lower() in IMAGE_EXTENSIONS:
                                        count += 1
                        except FileNotFoundError:
                            continue
                    self.events.put(("file-count", count))
                except OSError as error:
                    self.events.put(("file-count-error", str(error)))

            threading.Thread(target=count_files, daemon=True).start()
        self.root.after(5000, self._refresh_file_count)

    def _set_rating_preset(self, levels: tuple[int, ...]) -> None:
        for lvl, var in self.level_vars.items():
            var.set(lvl in levels)

    def _open_tag_search(self) -> None:
        import urllib.parse
        import urllib.request

        win = tk.Toplevel(self.root)
        win.title("Поиск тегов Civitai")
        win.geometry("420x320")
        win.transient(self.root)

        top = ttk.Frame(win, padding=8)
        top.pack(fill="x")
        q_var = tk.StringVar()
        ttk.Entry(top, textvariable=q_var).pack(side="left", fill="x", expand=True, padx=(0, 6))
        search_button = ttk.Button(top, text="Найти")
        search_button.pack(side="left")
        listbox = tk.Listbox(win, selectmode="extended")
        listbox.pack(fill="both", expand=True, padx=8, pady=(0, 6))
        found_items: list[tuple[int, str]] = []
        tag_cache: dict[str, list[tuple[int, str]]] = {}
        debounce_handle: str | None = None

        def do_search(*_: object) -> None:
            query = q_var.get().strip()
            if not query:
                return
            self.tag_search_generation += 1
            generation = self.tag_search_generation
            listbox.delete(0, "end")
            found_items.clear()
            cached = tag_cache.get(query.casefold())
            if cached is not None:
                search_button.configure(state="normal")
                found_items[:] = cached
                for tid, name in cached:
                    listbox.insert("end", f"{name} (ID: {tid})")
                return
            search_button.configure(state="disabled")

            def search() -> None:
                try:
                    url = f"https://civitai.com/api/v1/tags?limit=30&query={urllib.parse.quote(query)}"
                    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
                    opener = urllib.request.build_opener(CivitaiApiRedirectHandler())
                    with opener.open(req, timeout=8) as resp:
                        data = json.loads(resp.read().decode("utf-8"))
                    results = [
                        (int(item["id"]), str(item.get("name", "")))
                        for item in data.get("items", [])
                        if item.get("id") is not None
                    ]
                    tag_cache[query.casefold()] = results
                    error_text = ""
                except Exception as exc:
                    results, error_text = [], str(exc)

                def apply_result() -> None:
                    if not win.winfo_exists():
                        return
                    if generation != self.tag_search_generation:
                        return
                    search_button.configure(state="normal")
                    found_items[:] = results
                    if error_text:
                        listbox.insert("end", f"Ошибка: {error_text}")
                    elif not results:
                        listbox.insert("end", "Ничего не найдено")
                    else:
                        for tid, name in results:
                            listbox.insert("end", f"{name} (ID: {tid})")

                self.root.after(0, apply_result)

            threading.Thread(target=search, daemon=True).start()

        def schedule_search(*_: object) -> None:
            nonlocal debounce_handle
            self.tag_search_generation += 1
            generation = self.tag_search_generation
            if debounce_handle:
                try:
                    self.root.after_cancel(debounce_handle)
                except tk.TclError:
                    pass
            if len(q_var.get().strip()) < 2:
                search_button.configure(state="normal")
                listbox.delete(0, "end")
                found_items.clear()
                return

            def start_if_current() -> None:
                if generation == self.tag_search_generation:
                    do_search()

            debounce_handle = self.root.after(350, start_if_current)

        def close_search() -> None:
            self.tag_search_generation += 1
            win.destroy()

        def add_selected() -> None:
            existing = [x.strip() for x in self.tag_ids_var.get().split(",") if x.strip()]
            for idx in listbox.curselection():
                if idx < len(found_items):
                    tid_str = str(found_items[idx][0])
                    if tid_str not in existing:
                        existing.append(tid_str)
            self.tag_ids_var.set(", ".join(existing))
            win.destroy()

        search_button.configure(command=do_search)
        q_var.trace_add("write", schedule_search)
        win.bind("<Return>", do_search)
        win.protocol("WM_DELETE_WINDOW", close_search)
        ttk.Button(win, text="Добавить выбранные ID", command=add_selected).pack(pady=(0, 8))

    def _on_close(self) -> None:
        if self.running and not messagebox.askyesno("Загрузка идёт", "Остановить загрузку и закрыть приложение? Уже сохранённые файлы останутся в папке."):
            return
        if self.running:
            self._stop()
        self._save_settings()
        self.root.destroy()


def main() -> None:
    root = tk.Tk()
    try:
        ttk.Style().theme_use("vista")
    except tk.TclError:
        pass
    CivitaiGui(root)
    root.mainloop()


if __name__ == "__main__":
    main()
