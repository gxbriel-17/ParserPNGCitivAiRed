"""QAbstractListModel implementations for virtualized QML lists."""
from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from PySide6.QtCore import QAbstractListModel, QModelIndex, Qt, Signal, Slot

_ROOT_INDEX = QModelIndex()

from core.author_blocklist import AuthorBlocklist, parse_author_entries
from core.batch_download import parse_urls
from core.blocklist import MALE_STRICT_CATEGORY, BlocklistCategory, BlocklistConfig


class LogListModel(QAbstractListModel):
    TextRole = Qt.ItemDataRole.UserRole + 1
    LevelRole = Qt.ItemDataRole.UserRole + 2

    countChanged = Signal()

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._all: list[tuple[str, str]] = []
        self._visible: list[tuple[str, str]] = []
        self._original = False
        self._errors_only = False
        self._search = ""

    def roleNames(self) -> dict[int, bytes]:
        return {self.TextRole: b"text", self.LevelRole: b"level"}

    def rowCount(self, parent: QModelIndex = _ROOT_INDEX) -> int:
        return 0 if parent.isValid() else len(self._visible)

    def data(self, index: QModelIndex, role: int = Qt.ItemDataRole.DisplayRole) -> Any:
        if not index.isValid() or not (0 <= index.row() < len(self._visible)):
            return None
        line, level = self._visible[index.row()]
        if role == self.TextRole or role == Qt.ItemDataRole.DisplayRole:
            from core.log_localization import localize_log
            return line if self._original else localize_log(line)
        if role == self.LevelRole:
            return level
        return None

    @staticmethod
    def classify(line: str) -> str:
        low = line.lower()
        # Summary counters such as "errors=0" are informational.
        if (re.search(r"(?:^|\s-\s)(?:error|critical|fatal|ошибка)(?:\s-\s|:|$)", low)
                or "traceback (most recent call last)" in low):
            return "error"
        if any(k in low for k in ("пропущ", "skip", "blocked", "warning")):
            return "skip"
        if any(k in low for k in ("скачан", "готов", "сохранён", "created", "completed")):
            return "ok"
        return "info"

    def _matches(self, line: str, level: str) -> bool:
        if self._errors_only and level not in ("error", "skip"):
            return False
        from core.log_localization import localize_log
        return not (self._search and self._search not in line.lower() and self._search not in localize_log(line).lower())

    def _rebuild(self) -> None:
        self.beginResetModel()
        self._visible = [(l, lv) for l, lv in self._all if self._matches(l, lv)]
        self.endResetModel()
        self.countChanged.emit()

    @Slot(str)
    def append(self, line: str) -> None:
        level = self.classify(line)
        self._all.append((line, level))
        if len(self._all) > 2000:
            self._all = self._all[-1500:]
            self._rebuild()
            return
        if self._matches(line, level):
            pos = len(self._visible)
            self.beginInsertRows(QModelIndex(), pos, pos)
            self._visible.append((line, level))
            self.endInsertRows()
            self.countChanged.emit()

    @Slot(bool)
    def setOriginal(self, enabled):
        if self._original != enabled:
            self._original = enabled
            self._rebuild()

    @Slot(bool)
    def setErrorsOnly(self, enabled: bool) -> None:
        if self._errors_only != enabled:
            self._errors_only = enabled
            self._rebuild()

    @Slot(str)
    def setSearch(self, query: str) -> None:
        norm = query.strip().lower()
        if self._search != norm:
            self._search = norm
            self._rebuild()

    @Slot()
    def clear(self) -> None:
        self.beginResetModel()
        self._all.clear()
        self._visible.clear()
        self.endResetModel()
        self.countChanged.emit()

    def export_text(self) -> str:
        return "\n".join(line for line, _ in self._all)


@dataclass
class BatchItem:
    model_id: str
    version_id: str | None
    url: str
    title: str = ""
    status: str = "pending"  # pending | running | done | failed
    files_count: int = 0
    error_text: str = ""


class BatchQueueModel(QAbstractListModel):
    ModelIdRole = Qt.ItemDataRole.UserRole + 1
    VersionIdRole = Qt.ItemDataRole.UserRole + 2
    UrlRole = Qt.ItemDataRole.UserRole + 3
    TitleRole = Qt.ItemDataRole.UserRole + 4
    StatusRole = Qt.ItemDataRole.UserRole + 5
    FilesCountRole = Qt.ItemDataRole.UserRole + 6
    ErrorTextRole = Qt.ItemDataRole.UserRole + 7

    countChanged = Signal()
    queueChanged = Signal()

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._items: list[BatchItem] = []

    def roleNames(self) -> dict[int, bytes]:
        return {
            self.ModelIdRole: b"modelId",
            self.VersionIdRole: b"versionId",
            self.UrlRole: b"url",
            self.TitleRole: b"title",
            self.StatusRole: b"status",
            self.FilesCountRole: b"filesCount",
            self.ErrorTextRole: b"errorText",
        }

    def rowCount(self, parent: QModelIndex = _ROOT_INDEX) -> int:
        return 0 if parent.isValid() else len(self._items)

    def data(self, index: QModelIndex, role: int = Qt.ItemDataRole.DisplayRole) -> Any:
        if not index.isValid() or not (0 <= index.row() < len(self._items)):
            return None
        item = self._items[index.row()]
        if role == self.ModelIdRole:
            return item.model_id
        if role == self.VersionIdRole:
            return item.version_id or ""
        if role == self.UrlRole:
            return item.url
        if role == self.TitleRole:
            return item.title or (f"Модель {item.model_id}" + (f" · v{item.version_id}" if item.version_id else ""))
        if role == self.StatusRole:
            return item.status
        if role == self.FilesCountRole:
            return item.files_count
        if role == self.ErrorTextRole:
            return item.error_text
        return None

    def items(self) -> list[BatchItem]:
        return list(self._items)

    def restore(self, rows: list[dict]) -> None:
        self.beginResetModel()
        self._items = [BatchItem(**row) for row in rows]
        self.endResetModel()
        self.countChanged.emit()

    @Slot(str, result="QVariantMap")
    def addUrls(self, raw_text: str) -> dict:
        parsed = parse_urls(raw_text)
        existing_keys = {(it.model_id, it.version_id) for it in self._items}
        added = 0
        duplicates = 0
        to_insert: list[BatchItem] = []
        for model_id, version_id, url in parsed:
            key = (model_id, version_id)
            if key in existing_keys:
                duplicates += 1
                continue
            existing_keys.add(key)
            to_insert.append(BatchItem(model_id=model_id, version_id=version_id, url=url))
            added += 1
        if to_insert:
            start = len(self._items)
            self.beginInsertRows(QModelIndex(), start, start + len(to_insert) - 1)
            self._items.extend(to_insert)
            self.endInsertRows()
            self.countChanged.emit()
            self.queueChanged.emit()
        return {"added": added, "duplicates": duplicates}

    @Slot(int)
    def removeAt(self, index: int) -> None:
        if 0 <= index < len(self._items):
            self.beginRemoveRows(QModelIndex(), index, index)
            self._items.pop(index)
            self.endRemoveRows()
            self.countChanged.emit()
            self.queueChanged.emit()

    @Slot()
    def clear(self) -> None:
        self.beginResetModel()
        self._items.clear()
        self.endResetModel()
        self.countChanged.emit()
        self.queueChanged.emit()

    def update_row(self, index: int, *, status: str | None = None, files_count: int | None = None, error_text: str | None = None, title: str | None = None) -> None:
        if not (0 <= index < len(self._items)):
            return
        item = self._items[index]
        if status is not None:
            item.status = status
        if files_count is not None:
            item.files_count = files_count
        if error_text is not None:
            item.error_text = error_text
        if title is not None:
            item.title = title
        idx = self.index(index, 0)
        self.dataChanged.emit(idx, idx)
        self.queueChanged.emit()


class PromptCategoryModel(QAbstractListModel):
    NameRole = Qt.ItemDataRole.UserRole + 1
    EnabledRole = Qt.ItemDataRole.UserRole + 2
    WordCountRole = Qt.ItemDataRole.UserRole + 3
    WordsRole = Qt.ItemDataRole.UserRole + 4
    ExpandedRole = Qt.ItemDataRole.UserRole + 5
    StrictMaleRole = Qt.ItemDataRole.UserRole + 6

    summaryChanged = Signal()

    def __init__(self, config_path: Path, flat_path: Path, parent=None) -> None:
        super().__init__(parent)
        self._config_path = config_path
        self._flat_path = flat_path
        self._config = BlocklistConfig.load(config_path, fallback_flat_path=flat_path)
        self._expanded: set[str] = set()
        self._search = ""
        self._visible_indices: list[int] = []
        self._rebuild_visible()

    def roleNames(self) -> dict[int, bytes]:
        return {
            self.NameRole: b"name",
            self.EnabledRole: b"enabled",
            self.WordCountRole: b"wordCount",
            self.WordsRole: b"words",
            self.ExpandedRole: b"expanded",
            self.StrictMaleRole: b"isStrictMale",
        }

    def _rebuild_visible(self) -> None:
        self.beginResetModel()
        q = self._search
        self._visible_indices = [
            i for i, cat in enumerate(self._config.categories)
            if not q or q in cat.name.lower() or any(q in w.lower() for w in cat.words)
        ]
        self.endResetModel()
        self.summaryChanged.emit()

    def rowCount(self, parent: QModelIndex = _ROOT_INDEX) -> int:
        return 0 if parent.isValid() else len(self._visible_indices)

    def data(self, index: QModelIndex, role: int = Qt.ItemDataRole.DisplayRole) -> Any:
        if not index.isValid() or not (0 <= index.row() < len(self._visible_indices)):
            return None
        cat = self._config.categories[self._visible_indices[index.row()]]
        if role == self.NameRole:
            return cat.name
        if role == self.EnabledRole:
            return cat.enabled
        if role == self.WordCountRole:
            return len(cat.words)
        if role == self.WordsRole:
            return list(cat.words)
        if role == self.ExpandedRole:
            return cat.name in self._expanded
        if role == self.StrictMaleRole:
            return cat.name == MALE_STRICT_CATEGORY
        return None

    def _persist(self) -> None:
        self._config.save(self._config_path)
        self._config.sync_flat_blocklist(self._flat_path)

    def summary_stats(self) -> dict:
        active_cats = sum(1 for c in self._config.categories if c.enabled)
        active_words = len(self._config.active_words())
        return {"activeCategories": active_cats, "totalCategories": len(self._config.categories), "activeWords": active_words}

    @Slot(str)
    def setSearch(self, query: str) -> None:
        norm = query.strip().lower()
        if self._search != norm:
            self._search = norm
            self._rebuild_visible()

    @Slot(int, bool)
    def setCategoryEnabled(self, row: int, enabled: bool) -> None:
        if not (0 <= row < len(self._visible_indices)):
            return
        cat = self._config.categories[self._visible_indices[row]]
        cat.enabled = enabled
        self._persist()
        idx = self.index(row, 0)
        self.dataChanged.emit(idx, idx, [self.EnabledRole])
        self.summaryChanged.emit()

    @Slot(int)
    def toggleExpanded(self, row: int) -> None:
        if not (0 <= row < len(self._visible_indices)):
            return
        cat = self._config.categories[self._visible_indices[row]]
        if cat.name in self._expanded:
            self._expanded.remove(cat.name)
        else:
            self._expanded.add(cat.name)
        idx = self.index(row, 0)
        self.dataChanged.emit(idx, idx, [self.ExpandedRole])

    @Slot(int, str)
    def addWord(self, row: int, word: str) -> None:
        if not (0 <= row < len(self._visible_indices)):
            return
        term = word.strip()
        if not term:
            return
        cat = self._config.categories[self._visible_indices[row]]
        if term.casefold() not in {w.casefold() for w in cat.words}:
            cat.words.append(term)
            self._persist()
            idx = self.index(row, 0)
            self.dataChanged.emit(idx, idx, [self.WordsRole, self.WordCountRole])
            self.summaryChanged.emit()

    @Slot(int, str)
    def removeWord(self, row: int, word: str) -> None:
        if not (0 <= row < len(self._visible_indices)):
            return
        cat = self._config.categories[self._visible_indices[row]]
        if word in cat.words:
            cat.words.remove(word)
            self._persist()
            idx = self.index(row, 0)
            self.dataChanged.emit(idx, idx, [self.WordsRole, self.WordCountRole])
            self.summaryChanged.emit()

    @Slot(str, result=bool)
    def createCategory(self, name: str) -> bool:
        clean = name.strip()
        if not clean or any(c.name.casefold() == clean.casefold() for c in self._config.categories):
            return False
        self._config.categories.append(BlocklistCategory(name=clean, enabled=True, words=[]))
        self._expanded.add(clean)
        self._persist()
        self._rebuild_visible()
        return True

    def import_json(self, path: Path) -> None:
        loaded = BlocklistConfig.load(path)
        self._config = loaded
        self._persist()
        self._rebuild_visible()

    def export_json(self, path: Path) -> None:
        self._config.save(path)


class AuthorBlacklistModel(QAbstractListModel):
    EntryRole = Qt.ItemDataRole.UserRole + 1

    countChanged = Signal()

    def __init__(self, path: Path, bundled_path: Path | None = None, parent=None) -> None:
        super().__init__(parent)
        self._path = path
        if not path.exists() and bundled_path and bundled_path.is_file():
            AuthorBlocklist.load(bundled_path).save(path)
        self._blocklist = AuthorBlocklist.load(path)
        self._search = ""
        self._visible: list[str] = []
        self._rebuild_visible()

    def roleNames(self) -> dict[int, bytes]:
        return {self.EntryRole: b"entry"}

    def _rebuild_visible(self) -> None:
        self.beginResetModel()
        q = self._search
        self._visible = [a for a in self._blocklist.authors if not q or q in a.lower()]
        self.endResetModel()
        self.countChanged.emit()

    def rowCount(self, parent: QModelIndex = _ROOT_INDEX) -> int:
        return 0 if parent.isValid() else len(self._visible)

    def data(self, index: QModelIndex, role: int = Qt.ItemDataRole.DisplayRole) -> Any:
        if not index.isValid() or not (0 <= index.row() < len(self._visible)):
            return None
        if role in (self.EntryRole, Qt.ItemDataRole.DisplayRole):
            return self._visible[index.row()]
        return None

    def blocked_authors(self) -> list[str]:
        return list(self._blocklist.authors)

    def total_count(self) -> int:
        return len(self._blocklist.authors)

    @Slot(str)
    def setSearch(self, query: str) -> None:
        norm = query.strip().lower()
        if self._search != norm:
            self._search = norm
            self._rebuild_visible()

    @Slot(str, result=int)
    def addBulk(self, raw_text: str) -> int:
        entries = parse_author_entries(raw_text)
        before = len(self._blocklist.authors)
        self._blocklist = AuthorBlocklist(self._blocklist.authors + entries)
        added = len(self._blocklist.authors) - before
        if added > 0:
            self._blocklist.save(self._path)
            self._rebuild_visible()
        return added

    @Slot(str)
    def removeEntry(self, entry: str) -> None:
        if entry in self._blocklist.authors:
            self._blocklist = AuthorBlocklist([a for a in self._blocklist.authors if a != entry])
            self._blocklist.save(self._path)
            self._rebuild_visible()

    @Slot()
    def clearAll(self) -> None:
        self._blocklist = AuthorBlocklist([])
        self._blocklist.save(self._path)
        self._rebuild_visible()

    def import_file(self, path: Path) -> int:
        if path.suffix.lower() == ".json":
            imported = AuthorBlocklist.load(path).authors
        else:
            imported = parse_author_entries(path.read_text(encoding="utf-8"))
        before = len(self._blocklist.authors)
        self._blocklist = AuthorBlocklist(self._blocklist.authors + imported)
        self._blocklist.save(self._path)
        self._rebuild_visible()
        return len(self._blocklist.authors) - before

    def export_file(self, path: Path) -> None:
        if path.suffix.lower() == ".json":
            self._blocklist.save(path)
        else:
            path.write_text("\n".join(self._blocklist.authors) + ("\n" if self._blocklist.authors else ""), encoding="utf-8")


class HistoryListModel(QAbstractListModel):
    TimestampRole = Qt.ItemDataRole.UserRole + 1
    ModelNameRole = Qt.ItemDataRole.UserRole + 2
    TargetUrlRole = Qt.ItemDataRole.UserRole + 3
    ApiItemsRole = Qt.ItemDataRole.UserRole + 4
    DownloadedRole = Qt.ItemDataRole.UserRole + 5
    SkippedRole = Qt.ItemDataRole.UserRole + 6
    SkipReasonsRole = Qt.ItemDataRole.UserRole + 7
    ApiErrorsRole = Qt.ItemDataRole.UserRole + 8
    NetworkErrorsRole = Qt.ItemDataRole.UserRole + 9
    RecoveryStatusRole = Qt.ItemDataRole.UserRole + 10
    StatusRole = Qt.ItemDataRole.UserRole + 11

    countChanged = Signal()

    def __init__(self, path: Path, parent=None) -> None:
        super().__init__(parent)
        self._path = path
        self._records: list[dict] = []
        if path.is_file():
            try:
                loaded = json.loads(path.read_text(encoding="utf-8"))
                if isinstance(loaded, list):
                    self._records = [r for r in loaded if isinstance(r, dict)]
            except (OSError, ValueError):
                self._records = []

    def roleNames(self) -> dict[int, bytes]:
        return {
            self.TimestampRole: b"timestamp",
            self.ModelNameRole: b"modelName",
            self.TargetUrlRole: b"targetUrl",
            self.ApiItemsRole: b"apiItems",
            self.DownloadedRole: b"downloaded",
            self.SkippedRole: b"skipped",
            self.SkipReasonsRole: b"skipReasons",
            self.ApiErrorsRole: b"apiErrors",
            self.NetworkErrorsRole: b"networkErrors",
            self.RecoveryStatusRole: b"recoveryStatus",
            self.StatusRole: b"status",
        }

    def rowCount(self, parent: QModelIndex = _ROOT_INDEX) -> int:
        return 0 if parent.isValid() else len(self._records)

    def data(self, index: QModelIndex, role: int = Qt.ItemDataRole.DisplayRole) -> Any:
        if not index.isValid() or not (0 <= index.row() < len(self._records)):
            return None
        rec = self._records[index.row()]
        mapping = {
            self.TimestampRole: "timestamp",
            self.ModelNameRole: "modelName",
            self.TargetUrlRole: "targetUrl",
            self.ApiItemsRole: "apiItems",
            self.DownloadedRole: "downloaded",
            self.SkippedRole: "skipped",
            self.SkipReasonsRole: "skipReasons",
            self.ApiErrorsRole: "apiErrors",
            self.NetworkErrorsRole: "networkErrors",
            self.RecoveryStatusRole: "recoveryStatus",
            self.StatusRole: "status",
        }
        key = mapping.get(role)
        return rec.get(key, "") if key else None

    def add_record(self, record: dict) -> None:
        self.beginInsertRows(QModelIndex(), 0, 0)
        self._records.insert(0, record)
        self._records = self._records[:200]
        self.endInsertRows()
        self._save()
        self.countChanged.emit()

    @Slot()
    def clear(self) -> None:
        self.beginResetModel()
        self._records.clear()
        self.endResetModel()
        self._save()
        self.countChanged.emit()

    def _save(self) -> None:
        self._path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self._path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self._records, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(self._path)
