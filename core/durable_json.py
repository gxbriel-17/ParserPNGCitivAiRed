"""Atomic JSON writes and validated backup recovery for local state."""
from __future__ import annotations

import json
import os
import shutil
import time
from pathlib import Path
from tempfile import NamedTemporaryFile


def write_json(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        with NamedTemporaryFile(mode="w", encoding="utf-8", newline="\n", dir=path.parent,
                                prefix=f".{path.name}.", suffix=".tmp", delete=False) as stream:
            temporary = Path(stream.name)
            json.dump(data, stream, ensure_ascii=False, indent=2)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def read_validated(path: Path, validate):
    return validate(json.loads(path.read_text(encoding="utf-8")))


def save_with_backup(path: Path, data, validate) -> None:
    validated = validate(data)
    if path.exists():
        try:
            previous = read_validated(path, validate)
        except (OSError, ValueError, TypeError, UnicodeError):
            previous = None
        if previous is not None:
            write_json(path.with_name(path.name + ".bak"), previous)
    write_json(path, validated)


def recover_json(path: Path, validate, warnings: list[str]):
    """Return validated primary or restore backup. Preserve corrupt originals."""
    backup = path.with_name(path.name + ".bak")
    if not path.exists() and not backup.exists():
        return None
    try:
        return read_validated(path, validate)
    except (OSError, ValueError, TypeError, UnicodeError) as error:
        if path.exists():
            preserved = path.with_name(f"{path.name}.corrupt-{time.time_ns()}")
            try:
                shutil.copy2(path, preserved)
            except OSError:
                warnings.append(f"Не удалось сохранить копию повреждённого файла {path.name}.")
                raise
        else:
            preserved = None
        try:
            recovered = read_validated(backup, validate)
        except (OSError, ValueError, TypeError, UnicodeError):
            warnings.append(f"Не удалось восстановить {path.name} из резервной копии. Исходные файлы сохранены.")
            raise ValueError(f"Повреждён {path.name}; рабочая резервная копия отсутствует.") from error
        write_json(path, recovered)
        warnings.append(f"{path.name} восстановлен из .bak." + (f" Исходник сохранён: {preserved.name}" if preserved else ""))
        return recovered
