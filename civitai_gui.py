from __future__ import annotations

import json
import os
import queue
import re
import subprocess
import threading
import tkinter as tk
import urllib.request
from pathlib import Path
from tkinter import filedialog, messagebox, scrolledtext, ttk
from urllib.parse import parse_qs, unquote, urlparse


APP_DIR = Path(__file__).resolve().parent
REPO_DIR = APP_DIR / "CivitAI_Image_grabber_upstream"
DOWNLOADER = REPO_DIR / "civit_image_downloader.py"
ZIPPER = APP_DIR / "zip_downloads.py"
PYTHON = REPO_DIR / ".venv" / "Scripts" / "python.exe"


def _resolve_settings_path() -> Path:
    """Resolve user settings path in LocalAppData, migrating from legacy APP_DIR if needed."""
    local_app_data = os.environ.get("LOCALAPPDATA")
    if not local_app_data:
        return APP_DIR / "civitai_gui_settings.json"
    target_dir = Path(local_app_data) / "ParserPNGCitivAiRed"
    target_dir.mkdir(parents=True, exist_ok=True)
    target = target_dir / "civitai_gui_settings.json"
    legacy = APP_DIR / "civitai_gui_settings.json"
    if not target.exists() and legacy.exists():
        import shutil
        shutil.copy2(legacy, target)
    return target


SETTINGS = _resolve_settings_path()
IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg", ".webp", ".avif"}


def fetch_civitai_folder_title(model_id: str, version_id: str | None, api_key: str = "") -> str:
    """Resolve the display name used for the output folder, with URL fallback."""
    try:
        headers = {"User-Agent": "Civitai-Gallery-Downloader/1.0"}
        if api_key:
            headers["Authorization"] = f"Bearer {api_key}"
        request = urllib.request.Request(f"https://civitai.com/api/v1/models/{model_id}", headers=headers)
        with urllib.request.urlopen(request, timeout=8) as response:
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
    parsed = urlparse(value.strip())
    host = (parsed.hostname or "").lower()
    if not (host.endswith("civitai.com") or host.endswith("civitai.red")):
        raise ValueError("Вставь ссылку на civitai.com или civitai.red.")
    match = re.search(r"/models/(\d+)(?:/|$)", parsed.path)
    if not match:
        raise ValueError("В ссылке не найден ID модели. Открой страницу модели и скопируй её адрес.")
    version = parse_qs(parsed.query).get("modelVersionId", [None])[0]
    if version and not version.isdigit():
        raise ValueError("modelVersionId в ссылке должен быть числом.")
    return match.group(1), version


class CivitaiGui:
    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        self.root.title("Civitai Gallery Downloader")
        screen_height = self.root.winfo_screenheight()
        window_height = max(720, min(1030, screen_height - 50))
        self.root.geometry(f"760x{window_height}")
        self.root.minsize(660, min(740, window_height))
        self.events: queue.Queue = queue.Queue()
        self.process: subprocess.Popen | None = None
        self.running = False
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
        try:
            return json.loads(SETTINGS.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return {}

    def _save_settings(self) -> None:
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
        SETTINGS.write_text(json.dumps(self.settings, ensure_ascii=False, indent=2), encoding="utf-8")

    def _build_ui(self) -> None:
        outer = ttk.Frame(self.root, padding=16)
        outer.pack(fill="both", expand=True)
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
        ttk.Entry(outer, textvariable=self.api_key_var, show="•").pack(fill="x", pady=(3, 9))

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
        ttk.Label(erow2, text="Исключить слова").pack(side="left")
        ttk.Entry(erow2, textvariable=self.exclude_words_var, width=22).pack(side="left", fill="x", expand=True, padx=6)

        ttk.Checkbutton(
            extra,
            text="Пропускать нежелательные промпты: buzz, мужчины, futa/trap, furry, анатомия, гротеск",
            variable=self.skip_buzz_var,
        ).pack(anchor="w", pady=(2, 0))
        ttk.Label(
            extra,
            text="Проверяются известные варианты тегов в промпте каждого кадра; отсутствие промпта само по себе не является причиной пропуска.",
            wraplength=700,
        ).pack(anchor="w", pady=(1, 0))
        ttk.Checkbutton(extra, text="Только с метаданными генерации (пропускать картинки без промпта/параметров)", variable=self.require_meta_var).pack(anchor="w", pady=(2, 0))
        ttk.Checkbutton(extra, text="Сохранять .txt файлы с метаданными рядом с картинками", variable=self.save_meta_var).pack(anchor="w", pady=(2, 0))
        ttk.Checkbutton(extra, text="Создавать ZIP-архив после загрузки", variable=self.create_zip_var).pack(anchor="w", pady=(2, 0))
        ttk.Label(extra, text="Фильтр пола условный: пропускает изображения без явных маркеров пола, но убирает промпты с маркерами противоположного пола.", wraplength=700).pack(anchor="w", pady=(3, 0))

        actions = ttk.Frame(outer)
        actions.pack(fill="x", pady=(0, 8))
        self.start_button = ttk.Button(actions, command=self._start)
        self.start_button.pack(side="left")
        self.create_zip_var.trace_add("write", self._update_start_button_text)
        self._update_start_button_text()
        self.stop_button = ttk.Button(actions, text="Остановить", command=self._stop, state="disabled")
        self.stop_button.pack(side="left", padx=7)
        ttk.Button(actions, text="Открыть папку", command=self._open_output).pack(side="right")

        progress_row = ttk.Frame(outer)
        progress_row.pack(fill="x", pady=(2, 3))
        self.progress_bar = ttk.Progressbar(progress_row, mode="indeterminate", length=300)
        self.progress_bar.pack(side="left", fill="x", expand=True)
        ttk.Label(progress_row, textvariable=self.progress_text_var, width=32, anchor="e").pack(side="left", padx=(8, 0))
        ttk.Label(outer, textvariable=self.status_var, wraplength=640).pack(anchor="w", pady=(0, 3))
        ttk.Label(outer, textvariable=self.count_var).pack(anchor="w", pady=(0, 5))
        self.log = scrolledtext.ScrolledText(outer, height=16, state="disabled", wrap="word", font=("Consolas", 9))
        self.log.pack(fill="both", expand=True)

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

    def _target_paths(self, model_id: str, version_id: str | None, folder_name: str | None = None) -> tuple[Path, Path]:
        output = Path(self.output_var.get().strip()).expanduser().resolve()
        if version_id:
            folder = folder_name or f"modelVersion_{version_id}"
            return output / "Model_Version_ID_Search" / folder, output / f"civitai-version-{version_id}.zip"
        folder = folder_name or f"model_{model_id}"
        return output / "Model_ID_Search" / folder, output / f"civitai-model-{model_id}.zip"

    def _start(self) -> None:
        if self.running:
            return
        try:
            model_id, version_id = parse_model_url(self.url_var.get())
            if not self.output_var.get().strip():
                raise ValueError("Выбери папку для загрузки.")
            if not DOWNLOADER.exists():
                raise ValueError(f"Не найден файл загрузчика приложения: {DOWNLOADER}")
            if not PYTHON.exists():
                raise ValueError("Не найдено Python-окружение. Запусти файл Запустить_приложение.bat.")
            workers = max(1, min(16, int(self.workers_var.get())))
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
        except (ValueError, OSError) as error:
            messagebox.showerror("Не могу начать загрузку", str(error))
            return

        if self.running:
            return
        options = {
            "workers": workers,
            "image_limit": image_limit,
            "tag_ids": tag_ids,
            "selected_levels": selected_levels,
            "min_w": min_w,
            "min_h": min_h,
            "min_react": min_react,
            "url": self.url_var.get().strip(),
            "output": self.output_var.get().strip(),
            "quality": self.quality_var.get(),
            "redownload": self.redownload_var.get(),
            "sort": self.sort_var.get(),
            "period": self.period_var.get(),
            "base_models": self.base_models_var.get().strip(),
            "username": self.username_var.get().strip(),
            "orientation": self.orientation_var.get(),
            "gender": self.gender_var.get(),
            "require_meta": self.require_meta_var.get(),
            "save_meta": self.save_meta_var.get(),
            "include_words": self.include_words_var.get().strip(),
            "exclude_words": self.exclude_words_var.get().strip(),
            "skip_buzz": self.skip_buzz_var.get(),
            "api_key": self.api_key_var.get().strip(),
            "create_zip": self.create_zip_var.get(),
        }
        self.running = True
        self.start_button.configure(state="disabled")
        self.status_var.set("Получаю название модели из Civitai…")
        threading.Thread(
            target=self._resolve_folder_title,
            args=(model_id, version_id, options),
            daemon=True,
        ).start()

    def _resolve_folder_title(self, model_id: str, version_id: str | None, options: dict) -> None:
        title = fetch_civitai_folder_title(model_id, version_id, options["api_key"])
        self.root.after(0, self._start_download, model_id, version_id, title, options)

    def _start_download(self, model_id: str, version_id: str | None, title: str, options: dict) -> None:
        try:
            current_model_id, current_version_id = parse_model_url(self.url_var.get())
        except ValueError:
            current_model_id, current_version_id = None, None
        if (current_model_id, current_version_id) != (model_id, version_id):
            self.running = False
            self.start_button.configure(state="normal")
            self.status_var.set("Ссылка изменилась во время запроса. Нажми «Скачать галерею» ещё раз.")
            return
        if title:
            self.resolved_folder_titles[(model_id, version_id)] = title
        self._update_folder_preview()

        workers = options["workers"]
        image_limit = options["image_limit"]
        tag_ids = options["tag_ids"]
        selected_levels = options["selected_levels"]
        min_w, min_h, min_react = options["min_w"], options["min_h"], options["min_react"]

        target = f"version:{version_id}" if version_id else f"model:{model_id}"
        self.target_key = target
        output = Path(options["output"]).expanduser().resolve()
        output.mkdir(parents=True, exist_ok=True)
        raw_url = options["url"]
        safe_url_name = self._folder_name_for_url(raw_url)
        image_folder, zip_path = self._target_paths(model_id, version_id, safe_url_name or None)
        self.current_image_folder = image_folder
        self.download_limit = image_limit
        self.progress_over_limit = False
        self.progress_bar.stop()
        if image_limit:
            self.progress_bar.configure(mode="determinate", maximum=image_limit, value=0)
            self.progress_text_var.set(f"0 / {image_limit} новых")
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
        redownload = options["redownload"] or changed_output or changed_folder
        self.settings[f"output:{target}"] = str(output)
        self.settings[f"folder:{target}"] = str(image_folder)
        self._save_settings()

        if version_id:
            args = ["--mode", "4", "--model_version_id", version_id]
            self.status_var.set(f"Версия {version_id}: получаю список через API…")
        else:
            args = ["--mode", "2", "--model_id", model_id]
            self.status_var.set(f"Модель {model_id}: получаю список через API…")
        args += [
            "--quality", "2" if options["quality"].startswith("Оригинал") else "1",
            "--redownload", "1" if redownload else "2",
            "--no_videos", "--no_sort", "--semaphore_limit", str(workers),
            "--gui_progress",
            "--output_dir", str(output),
            "--gallery_sort", options["sort"],
            "--gallery_period", options["period"],
        ]
        if image_limit:
            args += ["--max_new_images", str(image_limit)]
            self.status_var.set(f"Лимит: до {image_limit} новых изображений за этот запуск.")
        if options["base_models"]: args += ["--gallery_base_models", options["base_models"]]
        if options["username"]: args += ["--gallery_username", options["username"]]
        if tag_ids: args += ["--gallery_tag_ids", ",".join(tag_ids)]
        args += ["--browsing_levels", ",".join(str(x) for x in selected_levels)]
        orientation_map = {"Любая": "any", "Портрет": "portrait", "Альбом": "landscape", "Квадрат": "square"}
        orient = orientation_map.get(options["orientation"], "any")
        if orient != "any": args += ["--orientation", orient]
        gender_map = {"Любой": "any", "Только девушки": "female_only", "Только парни": "male_only"}
        gender = gender_map.get(options["gender"], "any")
        if gender != "any": args += ["--gender_filter", gender]
        if safe_url_name: args += ["--folder_name", safe_url_name]
        if min_w > 0: args += ["--min_width", str(min_w)]
        if min_h > 0: args += ["--min_height", str(min_h)]
        if min_react > 0: args += ["--min_reactions", str(min_react)]
        if options["require_meta"]: args += ["--require_meta"]
        if not options["save_meta"]: args += ["--no_meta_files"]
        if options["include_words"]: args += ["--include_words", options["include_words"]]
        exclusions = [word.strip() for word in options["exclude_words"].split(",") if word.strip()]
        if options["skip_buzz"]:
            args += ["--skip_prompt_blacklist"]
        if exclusions:
            args += ["--exclude_words", ",".join(dict.fromkeys(exclusions))]
        if (changed_output or changed_folder) and not options["redownload"]:
            self._append_log("Папка изменилась: повторно загружаю этот target, иначе SQLite пропустил бы готовые файлы.")
        self._append_log(
            f"Фильтры API: sort={options['sort']}, period={options['period']}, "
            f"browsingLevel={sum(selected_levels)}, baseModel={options['base_models'] or 'all'}, "
            f"creator={options['username'] or 'all'}, tagIds={','.join(tag_ids) or 'all'}, "
            f"skipPromptBlacklist={options['skip_buzz']}"
        )
        self._append_log("Запуск: " + " ".join(args[:-2]))
        self.stop_button.configure(state="normal")
        api_key = options["api_key"]
        url_text = options["url"]
        create_zip = options["create_zip"]
        self.api_key_var.set("")
        thread = threading.Thread(target=self._run_download, args=(args, image_folder, zip_path, api_key, url_text, create_zip), daemon=True)
        thread.start()

    def _run_download(self, args: list[str], image_folder: Path, zip_path: Path, api_key: str, url_text: str, create_zip: bool) -> None:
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
            while True:
                chunk = os.read(self.process.stdout.fileno(), 4096)
                if not chunk:
                    break
                pending += chunk.decode("utf-8", errors="replace")
                lines = re.split(r"[\r\n]+", pending)
                pending = lines.pop()
                for line in lines:
                    if line.strip():
                        self._handle_child_line(line.strip())
            if pending.strip():
                self._handle_child_line(pending.strip())
            exit_code = self.process.wait()
            if exit_code != 0:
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
                [str(PYTHON), str(ZIPPER), str(final_folder), str(zip_path)],
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=False,
                cwd=APP_DIR,
                creationflags=flags,
            )
            self.process = pack
            assert pack.stdout is not None
            pending = ""
            while True:
                chunk = os.read(pack.stdout.fileno(), 4096)
                if not chunk:
                    break
                pending += chunk.decode("utf-8", errors="replace")
                lines = re.split(r"[\r\n]+", pending)
                pending = lines.pop()
                for line in lines:
                    if line.strip():
                        self._handle_zip_line(line.strip())
            if pending.strip():
                self._handle_zip_line(pending.strip())
            pack_code = pack.wait()
            if pack_code == 0:
                self.events.put(("progress-complete",))
            self.events.put(("done", pack_code, str(zip_path) if pack_code == 0 else None, None))
        except Exception as error:
            self.events.put(("error", str(error)))

    def _stop(self) -> None:
        if self.process and self.process.poll() is None:
            self.status_var.set("Останавливаю. Уже завершённые файлы останутся учтены SQLite.")
            self.process.terminate()
            self.stop_button.configure(state="disabled")

    def _handle_child_line(self, line: str) -> None:
        progress = re.search(r"^GUI_PROGRESS (\d+)$", line)
        if progress:
            self.events.put(("download-count", int(progress.group(1))))
            return
        match = re.search(r"Page (\d+): Downloaded (\d+) \| Skipped (\d+) \| API items processed: (\d+)", line)
        if match:
            page, downloaded, skipped, api_items = map(int, match.groups())
            self.events.put(("download-progress", page, downloaded, skipped, api_items))
            return
        # tqdm refreshes the terminal with carriage returns; keep those transient
        # byte counters out of the persistent application log.
        if re.search(r"\d+%\|.*\|.*\[.*(?:it/s|s/it)\]", line):
            return
        if line.strip():
            self.events.put(("log", line.strip()))

    def _handle_zip_line(self, line: str) -> None:
        match = re.search(r"Packed (\d+)/(\d+) images", line)
        if match:
            packed, total = map(int, match.groups())
            self.events.put(("zip-progress", packed, total))
        elif line.strip():
            self.events.put(("log", line.strip()))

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

    def _append_log(self, line: str) -> None:
        self.log.configure(state="normal")
        self.log.insert("end", line + "\n")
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
        try:
            if self.target_key:
                folder = getattr(self, "current_image_folder", None)
                if folder is None:
                    folder = Path(self.output_var.get().strip()).expanduser()
                count = sum(1 for item in folder.rglob("*") if item.is_file() and item.suffix.lower() in IMAGE_EXTENSIONS) if folder.exists() else 0
                self.count_var.set(f"Изображений в папке: {count}")
        except OSError:
            pass
        self.root.after(1200, self._refresh_file_count)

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
        listbox = tk.Listbox(win, selectmode="extended")
        listbox.pack(fill="both", expand=True, padx=8, pady=(0, 6))
        found_items: list[tuple[int, str]] = []

        def do_search(*_: object) -> None:
            query = q_var.get().strip()
            if not query:
                return
            listbox.delete(0, "end")
            found_items.clear()
            try:
                url = f"https://civitai.com/api/v1/tags?limit=30&query={urllib.parse.quote(query)}"
                req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
                with urllib.request.urlopen(req, timeout=8) as resp:
                    data = json.loads(resp.read().decode("utf-8"))
                for item in data.get("items", []):
                    tid = item.get("id")
                    name = item.get("name", "")
                    if tid is not None:
                        found_items.append((int(tid), name))
                        listbox.insert("end", f"{name} (ID: {tid})")
                if not found_items:
                    listbox.insert("end", "Ничего не найдено")
            except Exception as exc:
                listbox.insert("end", f"Ошибка: {exc}")

        def add_selected() -> None:
            existing = [x.strip() for x in self.tag_ids_var.get().split(",") if x.strip()]
            for idx in listbox.curselection():
                if idx < len(found_items):
                    tid_str = str(found_items[idx][0])
                    if tid_str not in existing:
                        existing.append(tid_str)
            self.tag_ids_var.set(", ".join(existing))
            win.destroy()

        ttk.Button(top, text="Найти", command=do_search).pack(side="left")
        win.bind("<Return>", do_search)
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
