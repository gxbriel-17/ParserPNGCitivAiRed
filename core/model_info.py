"""Human-readable source information stored beside downloaded galleries."""
from pathlib import Path

INFO_FILENAME = "Информация о модели.txt"


def write_model_info(folder, *, model_id, source_url, model_name=None, version_id=None, version_name=None):
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / INFO_FILENAME
    # Preserve a previously resolved name if the API is temporarily unavailable.
    if not model_name and path.exists():
        return path
    lines = [
        f"Название модели: {model_name or 'Не удалось получить название'}",
        f"Ссылка на модель: https://civitai.com/models/{model_id}",
        f"ID модели: {model_id}",
        f"Исходная ссылка: {source_url}",
    ]
    if version_id:
        lines.extend([f"Версия: {version_name or version_id}", f"ID версии: {version_id}"])
    temporary = path.with_suffix(".txt.tmp")
    temporary.write_text("\n".join(lines) + "\n", encoding="utf-8-sig")
    temporary.replace(path)
    return path
