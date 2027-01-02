from __future__ import annotations

import json
import codecs
import os
import queue
import re
import sqlite3
import subprocess
import threading
import time
import tkinter as tk
import urllib.request
from dataclasses import replace
from pathlib import Path
from tkinter import filedialog, messagebox, scrolledtext, simpledialog, ttk
from urllib.parse import unquote, urlparse

from core.author_blocklist import AuthorBlocklist
from core.batch_download import (batch_folder, count_images, discover_urls, load_manifest,
                                 parse_urls, rename_legacy_folder, save_manifest,
                                 source_folder_names, validate_destination)
from core.civitai_url import parse_civitai_model_url
from core.blocklist import BlocklistConfig, MALE_STRICT_CATEGORY
from core.contracts import FilterPolicy, JobSpec
from core.downloader_args import build_downloader_args
from core.http_security import CivitaiApiRedirectHandler
from core.gui_shortcuts import install_shortcuts
from core.settings_store import load_settings, save_settings
from core.tag_search import TagSearchScope, parse_numeric_tag_ids, parse_tag_tokens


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
VERSION_DISTRIBUTION_LABELS = {"combined": "Общая галерея", "balanced": "Равномерно по версиям"}
VERSION_DISTRIBUTION_VALUES = {label: key for key, label in VERSION_DISTRIBUTION_LABELS.items()}
LEGACY_SETTINGS = APP_DIR / "civitai_gui_settings.json"
IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg", ".webp", ".avif"}


def format_remaining_seconds(seconds: float) -> str:
    seconds = max(0, int(round(seconds)))
    hours, remainder = divmod(seconds, 3600)
    minutes, seconds = divmod(remainder, 60)
    return f"{hours}:{minutes:02d}:{seconds:02d}" if hours else f"{minutes}:{seconds:02d}"


def estimate_index_remaining(matched: int, total: int, initial: int, elapsed: float) -> float | None:
    """Estimate this indexing stage from matches found during this run."""
    if total > 0 and matched >= total:
        return 0.0
    found = matched - initial
    if found < 10 or elapsed < 10 or total <= matched:
        return None
    return (total - matched) * elapsed / found


def _write_model_info_file(folder: Path, url: str, model_id: str | None = None, version_id: str | None = None) -> None:
    lines = [f"Название: {folder.name}", f"Ссылка: {url}"]
    if model_id:
        lines.append(f"Model ID: {model_id}")
    if version_id:
        lines.append(f"Version ID: {version_id}")
    (folder / "model_info.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")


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
        self.root.geometry(f"{min(1440, self.root.winfo_screenwidth() - 40)}x{min(850, window_height)}")
        self.root.minsize(760, min(600, window_height))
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
        self.version_distribution_var = tk.StringVar(value=VERSION_DISTRIBUTION_LABELS.get(
            self.settings.get("version_distribution", "combined"), VERSION_DISTRIBUTION_LABELS["combined"]))
        self.verify_existing_posts_var = tk.BooleanVar(value=bool(self.settings.get("verify_existing_posts", False)))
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
        self.skip_author_blacklist_var = tk.BooleanVar(value=bool(self.settings.get("skip_author_blacklist", True)))
        self.api_key_var = tk.StringVar()
        self.redownload_var = tk.BooleanVar(value=False)
        self.restart_scan_var = tk.BooleanVar(value=False)
        self.status_var = tk.StringVar(value="Вставь ссылку на страницу модели.")
        self.count_var = tk.StringVar(value="Загружено файлов: 0")
        self.progress_text_var = tk.StringVar(value="Ожидание запуска")

        self._build_ui()
        self._log_search_term = ""
        self._log_search_position = "1.0"
        install_shortcuts(self.root, {
            "l": self._focus_url, "o": self._choose_folder, "s": self._save_shortcut,
            "f": self._find_in_log, "return": lambda: self._start() if not self.running else None,
        }, help_action=self._shortcut_help, fallback_actions={"v": self._paste_url})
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
            "version_distribution": VERSION_DISTRIBUTION_VALUES[self.version_distribution_var.get()],
            "verify_existing_posts": self.verify_existing_posts_var.get(),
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
            "skip_author_blacklist": self.skip_author_blacklist_var.get(),
        })
        self.settings.pop("nsfw", None)
        try:
            self.settings = save_settings(SETTINGS, self.settings)
            return True
        except (OSError, TypeError, ValueError) as error:
            messagebox.showwarning("Настройки не сохранены", f"Не удалось безопасно сохранить настройки: {error}")
            return False

    def _build_ui(self) -> None:
        bg, paper, ink = "#eef2f6", "#ffffff", "#18283b"
        muted, accent, border = "#52657a", "#087e83", "#d4dee8"
        self.root.configure(background=bg)
        style = ttk.Style(self.root)
        style.theme_use("clam")
        style.configure(".", font=("Segoe UI", 10), foreground=ink, background=bg)
        style.map(".", foreground=[("disabled", "#657589")])
        style.configure("TFrame", background=bg)
        style.configure("Card.TFrame", background=paper)
        style.configure("Card.TLabel", background=paper, foreground=ink)
        style.configure("Hint.TLabel", background=paper, foreground=muted, font=("Segoe UI", 9))
        style.configure("CardTitle.TLabel", background=paper, foreground=ink, font=("Segoe UI Semibold", 12))
        style.configure("Hero.TFrame", background="#193449")
        style.configure("HeroTitle.TLabel", background="#193449", foreground="#ffffff", font=("Segoe UI Semibold", 18))
        style.configure("HeroHint.TLabel", background="#193449", foreground="#c5dce6", font=("Segoe UI", 10))
        style.configure("TEntry", fieldbackground="#f4f7fa", foreground=ink, bordercolor="#9aabba", padding=5,
                        insertcolor=ink, selectbackground="#087e83", selectforeground="white")
        style.map("TEntry", fieldbackground=[("disabled", "#e1e7ed"), ("readonly", "#f4f7fa")],
                  foreground=[("disabled", "#52657a"), ("!disabled", ink)],
                  bordercolor=[("focus", accent)])
        for name in ("TCombobox", "TSpinbox"):
            style.configure(name, fieldbackground="#f4f7fa", foreground=ink, background="#dbe5ed",
                            bordercolor="#9aabba", arrowcolor=ink, padding=4,
                            selectbackground="#087e83", selectforeground="white")
            style.map(name, fieldbackground=[("disabled", "#e1e7ed"), ("readonly", "#f4f7fa")],
                      foreground=[("disabled", "#52657a"), ("!disabled", ink)],
                      selectbackground=[("readonly", "#f4f7fa")],
                      selectforeground=[("readonly", ink)],
                      background=[("active", "#c7d8e5")], bordercolor=[("focus", accent)])
        self.root.option_add("*TCombobox*Listbox.background", "#f4f7fa")
        self.root.option_add("*TCombobox*Listbox.foreground", ink)
        self.root.option_add("*TCombobox*Listbox.selectBackground", "#087e83")
        self.root.option_add("*TCombobox*Listbox.selectForeground", "white")
        style.configure("Card.TCheckbutton", background=paper, foreground=ink, indicatorsize=17,
                        indicatorbackground="#f4f7fa", indicatorforeground="#ffffff",
                        upperbordercolor="#8295a8", lowerbordercolor="#8295a8", padding=(2, 2))
        style.map("Card.TCheckbutton", background=[("active", paper)],
                  indicatorbackground=[("selected", accent), ("active", "#d5e5e8")],
                  indicatorforeground=[("selected", "#ffffff")],
                  foreground=[("!disabled", ink)])
        style.configure("TButton", padding=(10, 5), background="#e3eaf1", bordercolor=border)
        style.map("TButton", background=[("active", "#c7d8e5")], foreground=[("!disabled", ink)])
        style.configure("Primary.TButton", background=accent, foreground="white", font=("Segoe UI Semibold", 10), padding=(14, 6))
        style.map("Primary.TButton", background=[("disabled", "#a5b9c1"), ("active", "#096b70")],
                  foreground=[("disabled", "#334b58"), ("!disabled", "#ffffff")])
        style.configure("Horizontal.TProgressbar", background=accent, troughcolor="#dce5ec", bordercolor="#dce5ec")

        footer_shell = ttk.Frame(self.root)
        footer_shell.pack(side="bottom", fill="x")
        footer = ttk.Frame(footer_shell, padding=(0, 6))
        footer.pack(fill="x")
        scroll = ttk.Frame(self.root)
        scroll.pack(fill="both", expand=True)
        canvas = tk.Canvas(scroll, background=bg, highlightthickness=0)
        scrollbar = ttk.Scrollbar(scroll, orient="vertical", command=canvas.yview)
        canvas.configure(yscrollcommand=scrollbar.set)
        scrollbar.pack(side="right", fill="y")
        canvas.pack(side="left", fill="both", expand=True)
        outer = ttk.Frame(canvas, padding=(12, 10))
        window = canvas.create_window(0, 0, window=outer, anchor="n")
        outer.bind("<Configure>", lambda _e: canvas.configure(scrollregion=canvas.bbox("all")))

        hero = ttk.Frame(outer, style="Hero.TFrame", padding=(16, 9))
        hero.pack(fill="x", pady=(0, 8))
        ttk.Label(hero, text="Civitai Gallery Downloader", style="HeroTitle.TLabel").pack(side="left")
        ttk.Label(hero, text="Галереи  /  Фильтры  /  Файлы", style="HeroHint.TLabel").pack(side="right", padx=(8, 0))

        def card(parent, title):
            frame = ttk.Frame(parent, style="Card.TFrame", padding=(12, 9))
            ttk.Label(frame, text=title, style="CardTitle.TLabel").pack(anchor="w", pady=(0, 5))
            body = ttk.Frame(frame, style="Card.TFrame")
            body.pack(fill="both", expand=True)
            return frame, body

        def label(parent, title):
            return ttk.Label(parent, text=title, style="Card.TLabel")

        def check(parent, title, var):
            return ttk.Checkbutton(parent, text=title, variable=var, style="Card.TCheckbutton")

        def field(parent, row, title, widget):
            label(parent, title).grid(row=row, column=0, sticky="w", padx=(0, 8), pady=2)
            widget.grid(row=row, column=1, sticky="ew", pady=2)

        source, src = card(outer, "01  Источник и сохранение")
        source.pack(fill="x", pady=(0, 8))
        src.columnconfigure(1, weight=1)
        self.url_entry = ttk.Entry(src, textvariable=self.url_var)
        field(src, 0, "Ссылка на модель", self.url_entry)
        url_btns = ttk.Frame(src, style="Card.TFrame")
        url_btns.grid(row=0, column=2, sticky="ew", padx=(8, 0), pady=4)
        ttk.Button(url_btns, text="Вставить", command=self._paste_url).pack(side="left")
        ttk.Button(url_btns, text="По тегам…", command=self._open_global_tag_search).pack(side="left", padx=(4, 0))
        field(src, 1, "Папка сохранения", ttk.Entry(src, textvariable=self.output_var))
        ttk.Button(src, text="Обзор…", command=self._choose_folder).grid(row=1, column=2, sticky="ew", padx=(8, 0), pady=4)
        self.api_key_entry = ttk.Entry(src, textvariable=self.api_key_var, show="•")
        field(src, 2, "API key", self.api_key_entry)
        self.api_key_visible = False
        self.api_key_toggle_btn = ttk.Button(src, text="Показать", command=self._toggle_api_key)
        self.api_key_toggle_btn.grid(row=2, column=2, sticky="ew", padx=(8, 0), pady=4)
        self.folder_preview_var = tk.StringVar()
        ttk.Label(src, textvariable=self.folder_preview_var, style="Hint.TLabel").grid(row=3, column=1, columnspan=2, sticky="w", pady=(4, 0))
        self.url_var.trace_add("write", self._update_folder_preview)
        self.output_var.trace_add("write", self._update_folder_preview)
        self.create_zip_var.trace_add("write", self._update_folder_preview)
        self._update_folder_preview()

        cards = ttk.Frame(outer)
        cards.pack(fill="x")
        dl, d = card(cards, "02  Параметры загрузки")
        d.columnconfigure(1, weight=1)
        field(d, 0, "Качество", ttk.Combobox(d, textvariable=self.quality_var, values=("Оригинал (HD)", "Быстрее (SD)"), state="readonly"))
        field(d, 1, "Потоков", ttk.Spinbox(d, from_=1, to=16, textvariable=self.workers_var))
        field(d, 2, "Лимит (0 — все)", ttk.Spinbox(d, from_=0, to=100000, textvariable=self.limit_var))
        for row, title, var in ((3, "Скачать заново", self.redownload_var), (4, "Начать просмотр с первой страницы", self.restart_scan_var), (5, "Сохранять .txt метаданные", self.save_meta_var), (6, "Создавать ZIP", self.create_zip_var)):
            check(d, title, var).grid(row=row, column=0, columnspan=2, sticky="w", pady=1)
        ttk.Label(d, text="Лимит может быть превышен для завершения карусели.", style="Hint.TLabel", wraplength=300).grid(row=8, column=0, columnspan=2, sticky="w", pady=(2, 0))
        check(d, "Проверять ранее скачанные посты", self.verify_existing_posts_var).grid(
            row=9, column=0, columnspan=2, sticky="w", pady=3)
        ttk.Label(d, text="Ищет пропущенные кадры. Может потребовать много запросов.",
                  style="Hint.TLabel", wraplength=300).grid(row=10, column=0, columnspan=2, sticky="w")

        gallery, g = card(cards, "03  Галерея")
        g.columnconfigure(1, weight=1)
        field(g, 0, "Сортировка", ttk.Combobox(g, textvariable=self.sort_var, values=("Most Reactions", "Most Comments", "Most Collected", "Newest", "Oldest", "Random"), state="readonly"))
        field(g, 1, "Период", ttk.Combobox(g, textvariable=self.period_var, values=("AllTime", "Year", "Month", "Week", "Day"), state="readonly"))
        field(g, 2, "Base model", ttk.Entry(g, textvariable=self.base_models_var))
        field(g, 3, "Автор", ttk.Entry(g, textvariable=self.username_var))
        field(g, 4, "Tag ID", ttk.Entry(g, textvariable=self.tag_ids_var))
        ttk.Button(g, text="Найти теги…", command=self._open_tag_search).grid(row=5, column=1, sticky="ew", pady=4)
        label(g, "Уровни").grid(row=6, column=0, sticky="w", pady=4)
        ratings = ttk.Frame(g, style="Card.TFrame")
        ratings.grid(row=6, column=1, sticky="w")
        for lvl, title in ((1, "PG"), (2, "PG-13"), (4, "R"), (8, "X"), (16, "XXX")):
            check(ratings, title, self.level_vars[lvl]).pack(side="left")
        presets = ttk.Frame(g, style="Card.TFrame")
        presets.grid(row=7, column=1, sticky="w", pady=4)
        for title, levels in (("SFW", (1, 2)), ("Без XXX", (1, 2, 4, 8)), ("Все", (1, 2, 4, 8, 16))):
            ttk.Button(presets, text=title, command=lambda levels=levels: self._set_rating_preset(levels)).pack(side="left", padx=(0, 4))
        label(g, "Версии").grid(row=8, column=0, sticky="w", pady=4)
        ttk.Combobox(g, textvariable=self.version_distribution_var, state="readonly",
                     values=tuple(VERSION_DISTRIBUTION_LABELS.values())).grid(row=8, column=1, sticky="ew", pady=4)
        ttk.Label(g, text="Для ссылки на всю модель",
                  style="Hint.TLabel").grid(row=9, column=1, sticky="w")

        extra, e = card(cards, "04  Дополнительные фильтры")
        e.columnconfigure(0, weight=1)
        e.columnconfigure(1, weight=1)
        dimensions = ttk.Frame(e, style="Card.TFrame")
        dimensions.grid(row=0, column=0, sticky="nsew", padx=(0, 12))
        dimensions.columnconfigure(1, weight=1)
        rules = ttk.Frame(e, style="Card.TFrame")
        rules.grid(row=0, column=1, sticky="nsew", padx=(12, 0))
        rules.columnconfigure(1, weight=1)
        field(dimensions, 0, "Ориентация", ttk.Combobox(dimensions, textvariable=self.orientation_var, values=("Любая", "Портрет", "Альбом", "Квадрат"), state="readonly"))
        field(dimensions, 1, "Пол", ttk.Combobox(dimensions, textvariable=self.gender_var, values=("Любой", "Только девушки", "Только парни"), state="readonly"))
        limits = ttk.Frame(dimensions, style="Card.TFrame")
        limits.grid(row=2, column=1, sticky="ew", pady=4)
        label(dimensions, "Минимумы").grid(row=2, column=0, sticky="w")
        for col, (title, var) in enumerate((("W", self.min_width_var), ("H", self.min_height_var), ("Реакции", self.min_reactions_var))):
            limits.columnconfigure(col, weight=1)
            ttk.Label(limits, text=title, style="Hint.TLabel").grid(row=0, column=col, sticky="w")
            ttk.Entry(limits, textvariable=var, width=5).grid(row=1, column=col, sticky="ew", padx=(0, 4))
        field(rules, 0, "Есть в промпте", ttk.Entry(rules, textvariable=self.include_words_var))
        field(rules, 1, "Исключить", ttk.Entry(rules, textvariable=self.exclude_words_var))
        check(dimensions, "Только с метаданными генерации", self.require_meta_var).grid(row=3, column=0, columnspan=2, sticky="w", pady=4)
        ttk.Label(dimensions, text="Пол проверяется по словам в промпте. Картинки без промпта тоже могут пройти.",
                  style="Hint.TLabel", wraplength=300).grid(row=4, column=0, columnspan=2, sticky="w", pady=(2, 4))
        for row, title, var, command in ((2, "Список промптов", self.skip_buzz_var, self._open_blocklist_editor), (3, "Список авторов", self.skip_author_blacklist_var, self._open_author_blocklist_editor)):
            check(rules, title, var).grid(row=row, column=0, sticky="w", pady=4)
            ttk.Button(rules, text="Редактор…", command=command).grid(row=row, column=1, sticky="ew", pady=4)

        layout = [None]
        def resize(event):
            width = event.width
            canvas.coords(window, event.width / 2, 0)
            canvas.itemconfigure(window, width=width)
            margin = max(12, (footer_shell.winfo_width() - width) // 2 + 12)
            footer.pack_configure(padx=(margin, margin + scrollbar.winfo_width()))
            status_label.configure(wraplength=max(250, width - 260))
            columns = 3 if width >= 1250 else 2 if width >= 900 else 1
            if layout[0] != columns:
                layout[0] = columns
                dimensions.grid_forget()
                rules.grid_forget()
                e.columnconfigure(0, weight=1)
                e.columnconfigure(1, weight=0)
                if columns == 2:
                    e.columnconfigure(1, weight=1)
                    dimensions.grid(row=0, column=0, sticky="nsew", padx=(0, 8))
                    rules.grid(row=0, column=1, sticky="nsew", padx=(8, 0))
                else:
                    dimensions.grid(row=0, column=0, sticky="ew", padx=0)
                    rules.grid(row=1, column=0, sticky="ew", padx=0, pady=(4, 0))
                for item in (dl, gallery, extra):
                    item.grid_forget()
                for col in range(3):
                    cards.columnconfigure(col, weight=1 if col < columns else 0, uniform="cards" if col < columns else "")
                if columns == 3:
                    for col, item in enumerate((dl, gallery, extra)):
                        item.grid(row=0, column=col, sticky="nsew", padx=(0 if col == 0 else 4, 0 if col == 2 else 4), pady=(0, 8))
                elif columns == 2:
                    dl.grid(row=0, column=0, sticky="nsew", padx=(0, 6), pady=(0, 12))
                    gallery.grid(row=0, column=1, sticky="nsew", padx=(6, 0), pady=(0, 12))
                    extra.grid(row=1, column=0, columnspan=2, sticky="ew", pady=(0, 12))
                else:
                    for row, item in enumerate((dl, gallery, extra)):
                        item.grid(row=row, column=0, sticky="ew", pady=(0, 8))
        canvas.bind("<Configure>", resize)
        def wheel(event):
            if canvas.winfo_ismapped():
                canvas.yview_scroll(-int(event.delta / 120) or (-1 if event.delta > 0 else 1), "units")
        self.root.bind("<MouseWheel>", wheel, add="+")

        def scroll_without_editing(event):
            # Widget bindings run before ttk's class bindings, which otherwise
            # change combobox/spinbox values on Windows when the wheel turns.
            if getattr(event, "num", None) in (4, 5):
                canvas.yview_scroll(-1 if event.num == 4 else 1, "units")
            elif event.delta:
                wheel(event)
            return "break"

        def protect_wheel(widget):
            if isinstance(widget, (ttk.Combobox, ttk.Spinbox)):
                for sequence in ("<MouseWheel>", "<Button-4>", "<Button-5>"):
                    widget.bind(sequence, scroll_without_editing)
            for child in widget.winfo_children():
                protect_wheel(child)

        protect_wheel(outer)

        actions = ttk.Frame(footer)
        actions.pack(fill="x")
        self.start_button = ttk.Button(actions, style="Primary.TButton", command=self._start)
        self.start_button.pack(side="left")
        self.create_zip_var.trace_add("write", self._update_start_button_text)
        self._update_start_button_text()
        self.stop_button = ttk.Button(actions, text="Остановить", command=self._stop, state="disabled")
        self.stop_button.pack(side="left", padx=8)
        self.repair_button = ttk.Button(actions, text="Восстановить все карусели…", command=lambda: self._start(repair=True))
        self.repair_button.pack(side="left", padx=(0, 8))
        self.batch_button = ttk.Button(actions, text="Пакетная загрузка…", command=self._open_batch)
        self.batch_button.pack(side="left", padx=(0, 8))
        ttk.Button(actions, text="Открыть папку", command=self._open_output).pack(side="right")
        ttk.Button(actions, text="Клавиши · F1", command=self._shortcut_help).pack(side="right", padx=(0, 8))
        progress = ttk.Frame(footer)
        progress.pack(fill="x", pady=(8, 4))
        self.progress_bar = ttk.Progressbar(progress, mode="indeterminate")
        self.progress_bar.pack(side="left", fill="x", expand=True)
        ttk.Label(progress, textvariable=self.progress_text_var).pack(side="right", padx=(10, 0))
        info = ttk.Frame(footer)
        info.pack(fill="x", pady=(0, 5))
        status_label = ttk.Label(info, textvariable=self.status_var, anchor="w", justify="left")
        status_label.pack(side="left", fill="x", expand=True)
        ttk.Label(info, textvariable=self.count_var, font=("Segoe UI Semibold", 10)).pack(side="right")
        self.log = scrolledtext.ScrolledText(footer, height=4, state="disabled", wrap="word", font=("Consolas", 9), background="#172b3b", foreground="#dce8f1", relief="flat", padx=10, pady=5)
        self.log.pack(fill="x")
        self.log.tag_configure("error", foreground="#ff9292")
        self.log.tag_configure("skip", foreground="#ffc078")
        self.log.tag_configure("ok", foreground="#7ce0b2")
        self._show_source = lambda: canvas.yview_moveto(0)

    def _focus_url(self) -> None:
        self._show_source()
        self.url_entry.focus_set()
        self.url_entry.selection_range(0, "end")

    def _save_shortcut(self) -> None:
        if self._save_settings():
            self._append_log("Настройки сохранены.")

    def _find_in_log(self) -> None:
        term = simpledialog.askstring("Поиск в журнале", "Текст для поиска", initialvalue=self._log_search_term, parent=self.root)
        if term is None or not term.strip():
            return
        term = term.strip()
        start = self._log_search_position if term == self._log_search_term else "1.0"
        self._log_search_term = term
        position = self.log.search(term, start, stopindex="end", nocase=True)
        if not position:
            position = self.log.search(term, "1.0", stopindex="end", nocase=True)
        self.log.tag_remove("search_hit", "1.0", "end")
        if position:
            end = f"{position}+{len(term)}c"
            self.log.tag_configure("search_hit", background="#f2c66d", foreground="#172b3b")
            self.log.tag_add("search_hit", position, end)
            self.log.see(position)
            self._log_search_position = end
        else:
            self._log_search_position = "1.0"
            messagebox.showinfo("Поиск в журнале", "Совпадений нет.", parent=self.root)

    def _shortcut_help(self) -> None:
        messagebox.showinfo(
            "Горячие клавиши",
            "Ctrl+L — перейти к ссылке\nCtrl+V вне поля — вставить ссылку\nCtrl+O — выбрать папку\nCtrl+S — сохранить настройки или список\n"
            "Ctrl+Enter — начать загрузку / добавить выбранное в редакторе\n"
            "Ctrl+F — поиск в журнале или редакторе\nCtrl+C / X / V / A — копировать / вырезать / вставить / выделить\n"
            "Ctrl+Z / Y — отменить / повторить в многострочном поле\nEsc — закрыть редактор\nF1 — справка",
            parent=self.root,
        )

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

    def _open_batch(self) -> None:
        if self.running:
            return
        win = tk.Toplevel(self.root)
        win.title("Пакетная загрузка моделей")
        win.geometry("650x510")
        win.transient(self.root)
        win.grab_set()
        frame = ttk.Frame(win, padding=14)
        frame.pack(fill="both", expand=True)
        frame.columnconfigure(1, weight=1)
        frame.rowconfigure(3, weight=1)
        base = Path(self.output_var.get().strip() or APP_DIR / "downloads")
        source = tk.StringVar(value=self.settings.get("batch_source", str(base / "Model_ID_Search")))
        destination = tk.StringVar(value=self.settings.get("batch_destination", str(base.parent / "downloads_rebuild")))
        limit = tk.StringVar(value=self.settings.get("batch_limit", "5000"))
        ttk.Label(frame, text="Исходные папки моделей").grid(row=0, column=0, sticky="w", pady=4)
        ttk.Entry(frame, textvariable=source).grid(row=0, column=1, sticky="ew", padx=6)
        def browse(var):
            selected = filedialog.askdirectory(parent=win, initialdir=var.get() or str(base))
            if selected:
                var.set(selected)
        ttk.Button(frame, text="Обзор…", command=lambda: browse(source)).grid(row=0, column=2)
        ttk.Label(frame, text="Новая папка загрузки").grid(row=1, column=0, sticky="w", pady=4)
        ttk.Entry(frame, textvariable=destination).grid(row=1, column=1, sticky="ew", padx=6)
        ttk.Button(frame, text="Обзор…", command=lambda: browse(destination)).grid(row=1, column=2)
        ttk.Label(frame, text="Ссылки моделей, по одной на строку").grid(row=2, column=0, columnspan=2, sticky="w", pady=(10, 4))
        links = scrolledtext.ScrolledText(frame, height=9, wrap="word", font=("Consolas", 10))
        links.grid(row=3, column=0, columnspan=3, sticky="nsew")
        def paste_link():
            try:
                value = win.clipboard_get().strip()
            except tk.TclError:
                messagebox.showinfo("Вставить ссылку", "В буфере обмена нет текста.", parent=win)
                return
            if value:
                if links.get("1.0", "end-1c").strip():
                    links.insert("end-1c", "\n")
                links.insert("end-1c", value)
                links.see("end")
                links.focus_set()
        ttk.Button(frame, text="Добавить из буфера", command=paste_link).grid(row=2, column=2, sticky="e")
        def scan():
            try:
                urls = discover_urls(Path(source.get()).expanduser())
                links.delete("1.0", "end")
                links.insert("1.0", "\n".join(urls))
                note.set(f"Найдено моделей: {len(urls)}")
            except OSError as error:
                messagebox.showerror("Поиск моделей", str(error), parent=win)
        ttk.Button(frame, text="Найти модели в папке", command=scan).grid(row=4, column=0, sticky="w", pady=6)
        note = tk.StringVar(value="Можно вставить ссылки вручную.")
        ttk.Label(frame, textvariable=note).grid(row=4, column=1, columnspan=2, sticky="w")
        ttk.Label(frame, text="Лимит на модель (0 — все)").grid(row=5, column=0, sticky="w")
        ttk.Spinbox(frame, from_=0, to=100000, textvariable=limit, width=12).grid(row=5, column=1, sticky="w", padx=6)
        ttk.Label(frame, text="Используются фильтры главного окна. Карусели завершаются сверх лимита.\nИсходная коллекция сохраняется. ZIP в пакетном режиме отключён.",
                  wraplength=590).grid(row=6, column=0, columnspan=3, sticky="w", pady=8)
        def start_batch():
            try:
                plan = parse_urls(links.get("1.0", "end"))
                if not plan:
                    raise ValueError("Добавь хотя бы одну ссылку.")
                if not source.get().strip() or not destination.get().strip():
                    raise ValueError("Укажи исходную папку и папку назначения.")
                dest = Path(destination.get()).expanduser().resolve()
                validate_destination(Path(source.get()), dest)
                if dest.exists() and any(dest.iterdir()) and not (dest / ".civitai-batch.json").is_file():
                    raise ValueError("Выбери пустую папку или папку с состоянием предыдущей пакетной загрузки.")
                cap = int(limit.get())
                if not 0 <= cap <= 100000:
                    raise ValueError("Лимит должен быть от 0 до 100000.")
                manifest = load_manifest(dest)
                folder_names = source_folder_names(Path(source.get()).expanduser())
                previous = self.url_var.get()
                try:
                    self.url_var.set(plan[0][2])
                    job = self._build_job()
                finally:
                    self.url_var.set(previous)
                job = replace(job, output_dir=str(dest), image_limit=cap, redownload=False,
                              restart_scan=False, verify_existing_posts=False, create_zip=False,
                              version_distribution="balanced")
            except (ValueError, OSError, TypeError) as error:
                messagebox.showerror("Пакетная загрузка", str(error), parent=win)
                return
            self.settings.update(batch_source=source.get(), batch_destination=str(dest), batch_limit=str(cap))
            self._save_settings()
            api_key = self.api_key_var.get().strip()
            self.api_key_var.set("")
            self.running = True
            self.batch_active = True
            self.cancel_requested = False
            self.start_button.configure(state="disabled")
            self.repair_button.configure(state="disabled")
            self.batch_button.configure(state="disabled")
            self.stop_button.configure(state="normal")
            win.destroy()
            threading.Thread(target=self._run_batch, args=(job, plan, dest, manifest, api_key, folder_names), daemon=True).start()

        def rename_existing():
            try:
                src, dest = Path(source.get()).expanduser().resolve(), Path(destination.get()).expanduser().resolve()
                validate_destination(src, dest)
                names = source_folder_names(src)
                candidates = [model_id for model_id in names
                              if (dest / "Model_ID_Search" / f"model_{model_id}").is_dir()]
            except (ValueError, OSError) as error:
                messagebox.showerror("Переименование", str(error), parent=win)
                return
            if not candidates:
                messagebox.showinfo("Переименование", "Папок model_ID для переименования не найдено.", parent=win)
                return
            if not messagebox.askyesno("Переименовать папки",
                    f"Переименовать {len(candidates)} папок в папке назначения по именам исходной коллекции?\n\n"
                    "Сначала останови пакетную загрузку во всех других окнах приложения.", parent=win):
                return
            self.running = True
            self.batch_active = True
            self.cancel_requested = False
            self.start_button.configure(state="disabled")
            self.repair_button.configure(state="disabled")
            self.batch_button.configure(state="disabled")
            self.stop_button.configure(state="normal")
            win.destroy()
            threading.Thread(target=self._migrate_batch_names, args=(dest, names, candidates), daemon=True).start()

        ttk.Button(frame, text="Переименовать старые model_ID…", command=rename_existing).grid(
            row=7, column=0, columnspan=2, sticky="w")
        ttk.Button(frame, text="Запустить / продолжить", command=start_batch, style="Primary.TButton").grid(
            row=7, column=2, sticky="e")
        install_shortcuts(win, {}, close=win.destroy)
        scan()

    def _migrate_batch_names(self, dest, names, candidates) -> None:
        failures = 0
        for number, model_id in enumerate(candidates, 1):
            if self.cancel_requested:
                break
            try:
                folder = rename_legacy_folder(dest, model_id, names[model_id])
                self.events.put(("log", f"Переименовано: {folder}"))
            except (OSError, ValueError, sqlite3.Error) as error:
                failures += 1
                self.events.put(("log", f"Не удалось переименовать {model_id}: {error}"))
            self.events.put(("status", f"Переименование {number}/{len(candidates)}"))
        self.events.put(("cancelled",) if self.cancel_requested else
                        ("done", 1 if failures else 0, None, f"Переименование завершено. Ошибок: {failures}."))

    def _run_batch(self, job, plan, dest, manifest, api_key, folder_names=None) -> None:
        try:
            dest.mkdir(parents=True, exist_ok=True)
            save_manifest(dest, manifest)
            environment = os.environ.copy()
            environment.pop("CIVITAI_API_KEY", None)
            environment.update(PYTHONUTF8="1", PYTHONIOENCODING="utf-8",
                               CIVITAI_BATCH_EXIT_STATUS="1",
                               CIVITAI_TRACKING_DATABASE=str(dest / ".batch-tracking.sqlite3"))
            if api_key:
                environment["CIVITAI_API_KEY"] = api_key
            cat_path, flat_path = self._blocklist_paths()
            if job.filter_policy.skip_prompt_blacklist:
                BlocklistConfig.load(cat_path, fallback_flat_path=flat_path).sync_flat_blocklist(flat_path)
            failures = 0
            for number, (model_id, version_id, url) in enumerate(plan, 1):
                if self.cancel_requested:
                    break
                title = (folder_names or {}).get(model_id)
                folder = batch_folder(dest, model_id, version_id, title)
                if not version_id and not title and not folder.exists():
                    title = fetch_civitai_folder_title(model_id, None, api_key)
                    folder = batch_folder(dest, model_id, version_id, title)
                current = replace(job, model_id=model_id, version_id=version_id, source_url=url)
                key = current.canonical_hash()
                completed = manifest["completed"].get(key)
                if completed and folder.is_dir() and count_images(folder) >= completed["files"]:
                    self.events.put(("log", f"Пакет {number}/{len(plan)} · модель {model_id} уже завершена."))
                    continue
                existing = count_images(folder)
                progress = manifest.setdefault("in_progress", {})
                # Legacy partial downloads have no separate primary-frame count.
                primary_before = int(progress.get(key, {}).get("primary", existing))
                remaining = max(1, job.image_limit - primary_before) if job.image_limit else 0
                current = replace(current, image_limit=remaining)
                folder.mkdir(parents=True, exist_ok=True)
                (folder / "civitai_link.url").write_text(f"[InternetShortcut]\nURL={url}\n", encoding="utf-8")
                _write_model_info_file(folder, url, model_id=model_id)
                args = build_downloader_args(current, folder_name=folder.name)
                args.append("--separate_carousel_quota")
                if job.filter_policy.skip_prompt_blacklist:
                    args += ["--prompt_blocklist_file", str(flat_path)]
                self.events.put(("batch-status", number, len(plan), model_id, existing))
                if self.cancel_requested:
                    break
                progress[key] = {"primary": primary_before}
                save_manifest(dest, manifest)
                last_save = time.monotonic()
                self.process = subprocess.Popen([str(PYTHON), "-u", str(DOWNLOADER), *args],
                    cwd=REPO_DIR, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                    encoding="utf-8", errors="replace", env=environment,
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
                if self.cancel_requested:
                    self.process.terminate()
                assert self.process.stdout is not None
                for line in self.process.stdout:
                    line = line.strip()
                    if line.startswith("GUI_EVENT "):
                        try:
                            event = json.loads(line[len("GUI_EVENT "):])
                            if event.get("type") == "primary-count":
                                progress[key]["primary"] = primary_before + int(event["count"])
                                if time.monotonic() - last_save >= 2:
                                    save_manifest(dest, manifest)
                                    last_save = time.monotonic()
                                continue
                        except (ValueError, KeyError, TypeError):
                            pass
                    if line:
                        self._handle_child_line(line)
                code = self.process.wait()
                self.process = None
                save_manifest(dest, manifest)
                if self.cancel_requested:
                    break
                if code:
                    failures += 1
                    self.events.put(("log", f"Модель {model_id}: код {code}. Продолжаю очередь."))
                    continue
                manifest["completed"][key] = {"files": count_images(folder), "url": url}
                progress.pop(key, None)
                save_manifest(dest, manifest)
            self.events.put(("cancelled",) if self.cancel_requested else
                            ("done", 1 if failures else 0, None, f"Пакет завершён. Ошибок моделей: {failures}."))
        except Exception as error:
            self.events.put(("error", f"Пакетная загрузка: {error}"))

    def _open_global_tag_search(self) -> None:
        if self.running:
            return
        win = tk.Toplevel(self.root)
        win.title("Глобальное скачивание по тегам (Civitai Images API)")
        win.transient(self.root)
        win.grab_set()
        frame = ttk.Frame(win, padding=12)
        frame.pack(fill="both", expand=True)
        frame.columnconfigure(1, weight=1)

        tags_var = tk.StringVar(value=self.settings.get("tag_search_input", ""))
        match_var = tk.StringVar(value=self.settings.get("tag_match", "AND"))
        carousel_var = tk.BooleanVar(value=bool(self.settings.get("tag_complete_carousels", True)))

        ttk.Label(frame, text="Числовые ID тегов\n(напр. 4, 5133 или anime:4):").grid(row=0, column=0, sticky="w", padx=(0, 8), pady=4)
        ttk.Entry(frame, textvariable=tags_var, width=42).grid(row=0, column=1, sticky="ew", pady=4)

        ttk.Label(frame, text="Режим совпадения:").grid(row=1, column=0, sticky="w", pady=4)
        mode_row = ttk.Frame(frame)
        mode_row.grid(row=1, column=1, sticky="w", pady=4)
        ttk.Radiobutton(mode_row, text="AND (все теги)", variable=match_var, value="AND").pack(side="left", padx=(0, 12))
        ttk.Radiobutton(mode_row, text="OR (любой тег)", variable=match_var, value="OR").pack(side="left")

        ttk.Checkbutton(
            frame,
            text="Докачивать все подходящие кадры найденных постов, даже если у них нет выбранных тегов",
            variable=carousel_var,
        ).grid(row=2, column=0, columnspan=2, sticky="w", pady=6)

        ttk.Label(
            frame,
            text="Примечание: публичный API /api/v1/tags не отдаёт числовые ID, поэтому указывайте ID тегов. "
                 "Результаты сохраняются в Tag_Search/ с учётом текущих фильтров, сортировки и лимита.",
            wraplength=540,
        ).grid(row=3, column=0, columnspan=2, sticky="w", pady=4)

        def start_tag_search() -> None:
            tokens = parse_tag_tokens(tags_var.get())
            numeric_ids, unresolved = parse_numeric_tag_ids(tokens)
            if unresolved:
                messagebox.showwarning(
                    "Неразрешённые теги",
                    f"Невозможно определить числовые ID для текстовых тегов: {', '.join(unresolved)}.\n"
                    "Укажите числовые ID (например, 4, 5133).",
                    parent=win,
                )
                return
            try:
                scope = TagSearchScope(tag_ids=tuple(numeric_ids), match_mode=match_var.get())
                base_job = self._build_job(repair=True)
                tag_job = replace(
                    base_job,
                    model_id="",
                    version_id=None,
                    source_url="",
                    target_type="image_tags",
                    search_tags=scope.tag_ids,
                    tag_match=scope.match_mode,
                    complete_tag_carousels=bool(carousel_var.get()),
                    image_limit=int(self.limit_var.get() or 0),
                )
            except (ValueError, OSError) as err:
                messagebox.showerror("Поиск по тегам", str(err), parent=win)
                return

            self.settings.update(
                tag_search_input=tags_var.get().strip(),
                tag_match=scope.match_mode,
                tag_complete_carousels=bool(carousel_var.get()),
            )
            self._save_settings()
            api_key = self.api_key_var.get().strip()
            self.running = True
            self.cancel_requested = False
            self.start_button.configure(state="disabled")
            self.repair_button.configure(state="disabled")
            self.stop_button.configure(state="normal")
            self.progress_bar.configure(mode="indeterminate")
            self.progress_bar.start(12)
            self.status_var.set(f"Глобальный поиск по тегам ({scope.match_mode}): {', '.join(scope.tag_ids)}…")
            win.destroy()
            target_dir = scope.output_dir(Path(tag_job.output_dir))
            args = build_downloader_args(tag_job, folder_name=scope.folder_name)
            if tag_job.filter_policy.skip_prompt_blacklist:
                cat_path, flat_path = self._blocklist_paths()
                BlocklistConfig.load(cat_path, fallback_flat_path=flat_path).sync_flat_blocklist(flat_path)
                args += ["--prompt_blocklist_file", str(flat_path)]
            self.target_key = f"image_tags:{scope.match_mode}:{','.join(scope.tag_ids)}"
            threading.Thread(target=self._run_download, args=(tag_job, target_dir, args, api_key), daemon=True).start()

        ttk.Button(frame, text="Запустить поиск по тегам", command=start_tag_search, style="Primary.TButton").grid(
            row=4, column=1, sticky="e", pady=(8, 0)
        )
        install_shortcuts(win, {}, close=win.destroy)

    def _run_download(self, job, target_dir, args, api_key):
        env = os.environ.copy()
        env.pop("CIVITAI_API_KEY", None)
        env.update(PYTHONUTF8="1", PYTHONIOENCODING="utf-8")
        if api_key:
            env["CIVITAI_API_KEY"] = api_key
        self._launch_child(args, env, str(target_dir), job.source_url or "Tag_Search")

    def _build_job(self, repair: bool = False) -> JobSpec:
        try:
            model_id, version_id, source_url = (("0", None, "") if repair else
                parse_civitai_model_url(self.url_var.get()))
            if not self.output_var.get().strip():
                raise ValueError("Выбери папку для загрузки.")
            if repair and not Path(self.output_var.get().strip()).is_dir():
                raise ValueError("Выбранная папка downloads не существует.")
            if not DOWNLOADER.exists():
                raise ValueError(f"Не найден файл загрузчика приложения: {DOWNLOADER}")
            if not PYTHON.exists():
                raise ValueError("Не найдено Python-окружение. Запусти файл Запустить_приложение.bat.")
            workers = int(self.workers_var.get())
            if not 1 <= workers <= 16:
                raise ValueError("Параллельных загрузок должно быть от 1 до 16.")
            image_limit = 0 if repair else int(self.limit_var.get())
            if not 0 <= image_limit <= 100000:
                raise ValueError("Лимит должен быть числом от 0 до 100000. Укажи 0, чтобы скачать всю галерею.")
            tag_ids = [] if repair else [value.strip() for value in self.tag_ids_var.get().split(",") if value.strip()]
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
            blocked_authors: tuple[str, ...] = ()
            if self.skip_author_blacklist_var.get():
                author_cfg_path, _ = self._author_blocklist_paths()
                blocked_authors = tuple(AuthorBlocklist.load(author_cfg_path).authors)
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
                blocked_authors=blocked_authors,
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
                version_distribution=VERSION_DISTRIBUTION_VALUES[self.version_distribution_var.get()],
                quality="original" if self.quality_var.get().startswith("Оригинал") else "sd",
                image_limit=image_limit,
                workers=workers,
                redownload=self.redownload_var.get(),
                restart_scan=self.restart_scan_var.get(),
                verify_existing_posts=self.verify_existing_posts_var.get(),
                save_meta=self.save_meta_var.get(),
                create_zip=self.create_zip_var.get(),
                filter_policy=filter_policy,
            )
            if repair:
                job = replace(job, image_limit=0, redownload=False, restart_scan=False,
                              verify_existing_posts=True, create_zip=False)
        except (ValueError, OSError):
            raise
        return job


    def _start(self, repair: bool = False) -> None:
        if self.running:
            return
        try:
            job = self._build_job(repair)
        except (ValueError, OSError) as error:
            messagebox.showerror("Не могу начать загрузку", str(error))
            return

        if self.running:
            return
        if repair and not messagebox.askyesno("Восстановить все карусели",
                f"Проверить сохранённые посты во всех моделях в {job.output_dir}?\n\n"
                "Недостающие кадры будут скачаны с учётом текущих фильтров и перемещены в карусели. "
                "Для старых папок без индекса потребуется просмотр метаданных галереи. "
                "Остальная галерея скачиваться не будет.", parent=self.root):
            return
        api_key = self.api_key_var.get().strip()
        self.running = True
        self.cancel_requested = False
        self.start_button.configure(state="disabled")
        self.repair_button.configure(state="disabled")
        if repair:
            self.repair_progress_folder = None
            self.repair_active = True
            try:
                args = build_downloader_args(job, folder_name="repair") + ["--repair_downloads"]
                if job.filter_policy.skip_prompt_blacklist:
                    cat_path, flat_path = self._blocklist_paths()
                    BlocklistConfig.load(cat_path, fallback_flat_path=flat_path).sync_flat_blocklist(flat_path)
                    args += ["--prompt_blocklist_file", str(flat_path)]
            except (OSError, ValueError) as error:
                self.events.put(("error", f"Не удалось подготовить восстановление: {error}"))
                return
            self.progress_bar.configure(mode="indeterminate")
            self.progress_bar.start(12)
            self.stop_button.configure(state="normal")
            self.status_var.set("Ищу сохранённые посты во всех моделях…")
            threading.Thread(target=self._run_repair, args=(args, api_key), daemon=True).start()
            return
        self.status_var.set("Получаю название модели из Civitai…")
        threading.Thread(
            target=self._resolve_folder_title,
            args=(job, api_key),
            daemon=True,
        ).start()

    def _run_repair(self, args: list[str], api_key: str) -> None:
        try:
            environment = os.environ.copy()
            environment.pop("CIVITAI_API_KEY", None)
            environment["PYTHONUTF8"] = "1"
            environment["PYTHONIOENCODING"] = "utf-8"
            if api_key:
                environment["CIVITAI_API_KEY"] = api_key
            self.process = subprocess.Popen([str(PYTHON), "-u", str(DOWNLOADER), *args],
                cwd=REPO_DIR, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                encoding="utf-8", errors="replace", env=environment,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            assert self.process.stdout is not None
            for line in self.process.stdout:
                if line.strip():
                    self._handle_child_line(line.strip())
            code = self.process.wait()
            self.events.put(("cancelled",) if self.cancel_requested else
                            ("done", code, None, "Восстановление каруселей завершено." if code == 0 else None))
        except Exception as error:
            self.events.put(("error", str(error)))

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
        self.download_started_at = time.monotonic()
        self.progress_over_limit = False
        self.active_stage = None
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
        if policy.skip_prompt_blacklist:
            cat_path, flat_path = self._blocklist_paths()
            config = BlocklistConfig.load(cat_path, fallback_flat_path=flat_path)
            config.sync_flat_blocklist(flat_path)
            args += ["--prompt_blocklist_file", str(flat_path)]
            self._append_log(f"Чёрный список промптов: {len(config.active_words())} активных фраз.")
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
            self._run_summary = None
            flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
            environment = os.environ.copy()
            environment.pop("CIVITAI_API_KEY", None)
            environment["PYTHONUTF8"] = "1"
            environment["PYTHONIOENCODING"] = "utf-8"
            if api_key:
                environment["CIVITAI_API_KEY"] = api_key
            image_folder.mkdir(parents=True, exist_ok=True)
            if image_folder.exists():
                if url_text:
                    try:
                        (image_folder / "civitai_link.url").write_text(
                            f"[InternetShortcut]\nURL={url_text}\n", encoding="utf-8"
                        )
                        _write_model_info_file(
                            image_folder,
                            url_text,
                            model_id=target_id if target_type == "model" else None,
                            version_id=target_id if target_type == "modelVersion" else None,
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
                summary = getattr(self, "_run_summary", None)
                if summary and summary.get("limit") and summary["downloaded"] < summary["limit"]:
                    message = (
                        f"Выдача API закончилась. Новых файлов {summary['downloaded']} из запрошенных "
                        f"{summary['limit']}. Причины пропусков см. в журнале."
                    )
                else:
                    message = f"Готово! Изображения сохранены в {final_folder} (ZIP отключён)."
                self.events.put(("done", 0, None, message))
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
        elif self.running and not getattr(self, "batch_active", False):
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
                elif event.get("type") == "stage-progress":
                    stage = event["stage"]
                    if stage not in {"carousels", "organize"}:
                        raise ValueError("unsupported progress stage")
                    self.events.put(("stage-progress", stage, int(event["done"]), int(event["total"]),
                                     float(event["elapsed"]), int(event["downloaded"]),
                                     float(event.get("files_per_second", 0))))
                elif event.get("type") == "repair-folder":
                    self.events.put(("repair-folder", int(event["done"]), int(event["total"]), str(event["folder"])))
                elif event.get("type") == "repair-index":
                    self._publish_progress_event(("repair-index", int(event["matched"]),
                        int(event["total"]), int(event["pages"]), int(event.get("initial_matched", 0)),
                        float(event.get("elapsed", 0))))
                elif event.get("type") == "repair-prepare":
                    self._publish_progress_event(("repair-prepare", str(event["phase"]),
                        int(event["done"]), int(event["total"])))
                elif event.get("type") == "scan-summary":
                    self._run_summary = event
                    labels = {
                        "Already tracked": "Уже учтены в базе",
                        "Already present on disk": "Уже есть на диске",
                        "Orientation": "Ориентация",
                        "Orientation / missing dimensions": "Нет размеров для проверки ориентации",
                        "Rating": "Рейтинг",
                        "Prompt blacklist": "Чёрный список промптов",
                        "Gender prompt filter": "Фильтр пола по промпту",
                    }
                    self.events.put(("log", f"Итог API · получено {event.get('api_items', 0)} · новых {event.get('downloaded', 0)} · пропущено {event.get('skipped', 0)}"))
                    for reason, count in sorted(event.get("reasons", {}).items(), key=lambda item: -item[1]):
                        self.events.put(("log", f"Пропуск · {labels.get(reason, reason)} · {count}"))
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
        if getattr(self, "active_stage", None):
            return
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
            maximum = int(float(self.progress_bar.cget("maximum")))
            elapsed = time.monotonic() - getattr(self, "download_started_at", time.monotonic())
            eta = ""
            if limit and 0 < downloaded < limit and elapsed >= 5:
                eta = f" · ~{format_remaining_seconds(elapsed * (limit - downloaded) / downloaded)} до лимита"
            self.progress_text_var.set(f"{downloaded} / {maximum} новых{eta}")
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

    def _author_blocklist_paths(self) -> tuple[Path, Path]:
        cfg_path = SETTINGS.parent / "author_blocklist.json"
        flat_path = REPO_DIR / "author_blocklist.json"
        return cfg_path, flat_path

    def _open_author_blocklist_editor(self) -> None:
        cfg_path, flat_path = self._author_blocklist_paths()
        config = AuthorBlocklist.load(cfg_path)

        win = tk.Toplevel(self.root)
        win.title("Чёрный список авторов")
        win.geometry("720x500")
        win.transient(self.root)
        win.grab_set()

        top = ttk.Frame(win, padding=10)
        top.pack(fill="both", expand=True)

        count_var = tk.StringVar()
        ttk.Label(top, textvariable=count_var, font=("Segoe UI", 10, "bold")).pack(anchor="w")
        ttk.Label(
            top,
            text="Поддерживаются username, ссылки на профиль и числовые ID. Лучше использовать username: API часто не возвращает ID. Если нужный идентификатор отсутствует, кадр будет пропущен.",
            wraplength=690,
        ).pack(anchor="w", pady=(2, 8))

        ttk.Label(top, text="Массовое добавление (через пробел, запятую или с новой строки):").pack(anchor="w")
        bulk_box = scrolledtext.ScrolledText(top, height=4, wrap="word")
        bulk_box.pack(fill="x", pady=(2, 6))
        bulk_box.insert("1.0", "")

        def persist() -> None:
            config.save(cfg_path)
            config.sync_flat_list(flat_path)

        def refresh_list() -> None:
            count_var.set(f"Заблокировано авторов: {len(config.authors)}")
            listbox.delete(0, "end")
            for entry in config.search(search_var.get()):
                listbox.insert("end", entry)

        def add_bulk() -> None:
            raw = bulk_box.get("1.0", "end").strip()
            if not raw:
                return
            added = config.add_bulk(raw)
            bulk_box.delete("1.0", "end")
            persist()
            refresh_list()
            if added == 0:
                messagebox.showinfo("Чёрный список авторов", "Новых корректных авторов не найдено.", parent=win)

        bulk_btns = ttk.Frame(top)
        bulk_btns.pack(fill="x", pady=(0, 8))
        ttk.Button(bulk_btns, text="Добавить в список", command=add_bulk).pack(side="left")
        ttk.Label(bulk_btns, text="Пример: username1 username2 https://civitai.com/user/username3 123456").pack(side="left", padx=(10, 0))

        search_row = ttk.Frame(top)
        search_row.pack(fill="x", pady=(0, 6))
        ttk.Label(search_row, text="Поиск:").pack(side="left")
        search_var = tk.StringVar()
        search_entry = ttk.Entry(search_row, textvariable=search_var)
        search_entry.pack(side="left", fill="x", expand=True, padx=(6, 0))
        search_var.trace_add("write", lambda *_: refresh_list())

        list_frame = ttk.Frame(top)
        list_frame.pack(fill="both", expand=True)
        listbox = tk.Listbox(list_frame, selectmode="extended")
        scroll = ttk.Scrollbar(list_frame, orient="vertical", command=listbox.yview)
        listbox.configure(yscrollcommand=scroll.set)
        listbox.pack(side="left", fill="both", expand=True)
        scroll.pack(side="right", fill="y")

        def remove_selected() -> None:
            sel = [listbox.get(idx) for idx in listbox.curselection()]
            if not sel:
                return
            for entry in sel:
                config.remove(entry)
            persist()
            refresh_list()

        def import_authors() -> None:
            path = filedialog.askopenfilename(
                parent=win,
                title="Импорт чёрного списка авторов",
                filetypes=[("JSON / Text", "*.json *.txt"), ("All files", "*.*")],
            )
            if not path:
                return
            text = Path(path).read_text(encoding="utf-8")
            try:
                data = json.loads(text)
                entries = data.get("authors", []) if isinstance(data, dict) else data if isinstance(data, list) else []
                config.add_bulk(" ".join(str(x) for x in entries))
            except json.JSONDecodeError:
                config.add_bulk(text)
            persist()
            refresh_list()

        def export_authors() -> None:
            path = filedialog.asksaveasfilename(
                parent=win,
                title="Экспорт чёрного списка авторов",
                defaultextension=".json",
                filetypes=[("JSON", "*.json"), ("Text", "*.txt")],
            )
            if not path:
                return
            target = Path(path)
            if target.suffix.lower() == ".txt":
                target.write_text("\n".join(config.authors) + ("\n" if config.authors else ""), encoding="utf-8")
            else:
                config.save(target)

        bottom = ttk.Frame(top)
        bottom.pack(fill="x", pady=(8, 0))
        ttk.Button(bottom, text="Удалить выбранного", command=remove_selected).pack(side="left")
        ttk.Button(bottom, text="Импорт...", command=import_authors).pack(side="left", padx=(6, 0))
        ttk.Button(bottom, text="Экспорт...", command=export_authors).pack(side="left", padx=(6, 0))
        ttk.Button(bottom, text="Закрыть", command=win.destroy).pack(side="right")

        refresh_list()
        install_shortcuts(win, {
            "f": lambda: (search_entry.focus_set(), search_entry.selection_range(0, "end")),
            "s": lambda: (persist(), win.destroy()), "return": add_bulk,
        }, close=win.destroy, help_action=self._shortcut_help)

    def _open_blocklist_editor(self) -> None:
        cat_path, flat_path = self._blocklist_paths()
        config = BlocklistConfig.load(cat_path, fallback_flat_path=flat_path)
        strict_category = next((c for c in config.categories if c.name == MALE_STRICT_CATEGORY), None)
        if strict_category is None:
            strict_category = config.add_category(MALE_STRICT_CATEGORY)
            strict_category.enabled = False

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

        strict_var = tk.BooleanVar(value=strict_category.enabled)
        def toggle_strict() -> None:
            strict_category.enabled = strict_var.get()
            refresh_categories(current_cat_index() or 0)

        ttk.Checkbutton(top, text="Строгий режим для мужчин (также исключать неоднозначные теги)",
                        variable=strict_var, command=toggle_strict).pack(anchor="w", pady=(0, 8))

        search_row = ttk.Frame(top)
        search_row.pack(fill="x", pady=(0, 8))
        ttk.Label(search_row, text="Поиск:").pack(side="left")
        search_var = tk.StringVar()
        search_entry = ttk.Entry(search_row, textvariable=search_var)
        search_entry.pack(side="left", fill="x", expand=True, padx=(6, 12))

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
            nonlocal strict_category
            strict_category = next((c for c in config.categories if c.name == MALE_STRICT_CATEGORY), None)
            if strict_category is None:
                strict_category = config.add_category(MALE_STRICT_CATEGORY)
                strict_category.enabled = False
            strict_var.set(strict_category.enabled)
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
        install_shortcuts(win, {
            "f": lambda: (search_entry.focus_set(), search_entry.selection_range(0, "end")),
            "s": on_save, "return": on_add_word,
        }, close=win.destroy, help_action=self._shortcut_help)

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
                elif event[0] == "batch-status":
                    _, number, total, model_id, existing = event
                    self.status_var.set(f"Пакет {number}/{total} · модель {model_id} · на диске {existing}")
                    self.progress_text_var.set(f"Модель {number}/{total}")
                elif event[0] == "repair-folder":
                    _, done, total, folder = event
                    self.repair_progress_folder = (done, total, Path(folder).name)
                    self.progress_bar.stop()
                    self.progress_bar.configure(mode="determinate", maximum=max(total, 1), value=done - 1)
                    self.progress_text_var.set(f"Модели {done}/{total}")
                    self.status_var.set(f"Проверяю карусели: {folder}")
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
                        elif kind == "repair-prepare":
                            _, phase, done, total = snapshot
                            self.progress_bar.stop()
                            self.progress_bar.configure(mode="determinate", maximum=max(total, 1), value=done)
                            self.progress_text_var.set(f"Подготовка {done}/{total}")
                            self.status_var.set("Сканирую локальные файлы…" if phase == "files" else
                                                "Переиспользую метаданные из существующих индексов…")
                        elif kind == "repair-index":
                            _, matched, total, pages, initial, elapsed = snapshot
                            self.progress_bar.stop()
                            self.progress_bar.configure(mode="determinate", maximum=max(total, 1), value=min(matched, total))
                            folder = getattr(self, "repair_progress_folder", None)
                            prefix = f"Модель {folder[0]}/{folder[1]}" if folder else "Восстановление"
                            remaining = estimate_index_remaining(matched, total, initial, elapsed)
                            eta = f" · ~{format_remaining_seconds(remaining)}" if remaining is not None else ""
                            self.progress_text_var.set(f"Индекс {matched}/{total} · стр. {pages}{eta}")
                            self.status_var.set(f"{prefix} · поиск постов: {folder[2] if folder else ''}")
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
                    self.active_stage = None
                    self.progress_bar.stop()
                    self.progress_bar.configure(mode=mode, maximum=100, value=0)
                    if mode == "indeterminate":
                        self.progress_bar.start(12)
                    self.progress_text_var.set(label)
                elif event[0] == "stage-progress":
                    _, stage, done, total, elapsed, downloaded, rate = event
                    self.active_stage = stage
                    self.progress_bar.stop()
                    self.progress_bar.configure(mode="determinate", maximum=max(total, 1), value=min(done, total))
                    title = "Карусели" if stage == "carousels" else "Сортировка"
                    eta = ""
                    if 0 < done < total and elapsed >= 3:
                        eta = f" · ~{format_remaining_seconds(elapsed * (total - done) / done)} осталось"
                    percent = int(100 * done / total) if total else 100
                    self.progress_text_var.set(f"{title} {done}/{total} · {percent}%{eta}")
                    folder = getattr(self, "repair_progress_folder", None)
                    if getattr(self, "repair_active", False) and folder:
                        self.status_var.set(f"Модель {folder[0]}/{folder[1]} · {folder[2]} · {title}")
                    speed = f" · {rate:.1f} кадр/с" if stage == "carousels" and rate > 0 else ""
                    self.count_var.set(f"Скачано новых: {downloaded}{speed}")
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
        self.batch_active = False
        self.repair_active = False
        self.repair_progress_folder = None
        self.active_stage = None
        self.process = None
        self.start_button.configure(state="normal")
        self.repair_button.configure(state="normal")
        self.batch_button.configure(state="normal")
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
        search_entry = ttk.Entry(top, textvariable=q_var)
        search_entry.pack(side="left", fill="x", expand=True, padx=(0, 6))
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
        install_shortcuts(win, {
            "f": lambda: (search_entry.focus_set(), search_entry.selection_range(0, "end")),
            "return": add_selected,
        }, close=close_search, help_action=self._shortcut_help)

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
