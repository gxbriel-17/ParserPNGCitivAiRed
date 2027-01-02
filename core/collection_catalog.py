"""Discover existing collection folders without modifying them."""
import os
from pathlib import Path

IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg", ".webp", ".avif", ".gif"}


def discover_collections(root):
    root = Path(root).resolve()
    result = []
    for category in ("Model_ID_Search", "Model_Version_ID_Search", "Tag_Search"):
        parent = root / category
        if not parent.is_dir() or parent.is_symlink():
            continue
        for folder in sorted(parent.iterdir(), key=lambda p: p.name.casefold()):
            if not folder.is_dir() or folder.is_symlink():
                continue
            count = size = 0
            latest = 0.0
            for directory, dirs, names in os.walk(folder, followlinks=False):
                base = Path(directory)
                dirs[:] = [d for d in dirs if not (base / d).is_symlink() and d != ".incoming"]
                for name in names:
                    path = base / name
                    if path.suffix.lower() not in IMAGE_EXTENSIONS or path.is_symlink():
                        continue
                    try:
                        stat = path.stat()
                    except OSError:
                        continue
                    count += 1
                    size += stat.st_size
                    latest = max(latest, stat.st_mtime)
            url = ""
            link = folder / "civitai_link.url"
            if link.is_file():
                try:
                    for line in link.read_text(encoding="utf-8-sig").splitlines():
                        if line.startswith("URL="):
                            url = line[4:].strip()
                            break
                except (OSError, UnicodeError):
                    pass
            if not url and category == "Model_ID_Search":
                import re
                match = re.search(r"(?:^model_|\[)(\d+)(?:\]|$)", folder.name)
                if match:
                    url = "https://civitai.com/models/" + match.group(1)
            result.append({"name": folder.name, "path": str(folder), "url": url, "count": count,
                           "bytes": size, "latest": latest, "category": category,
                           "state": "Есть изображения" if count else "Пустая папка"})
    return result
