"""Plan public Civitai image-feed tag queries."""
import hashlib


def tag_ids(values):
    if isinstance(values, str):
        values = values.replace(",", " ").split()
    result = []
    for value in values:
        value = str(value).strip().lstrip("#")
        if not value.isascii() or not value.isdigit() or int(value) <= 0:
            raise ValueError("Укажите числовые ID тегов.")
        value = str(int(value))
        if value not in result:
            result.append(value)
    if not result:
        raise ValueError("Укажите хотя бы один ID тега.")
    return result


def tag_queries(values, mode):
    ids = tag_ids(values)
    if mode == "and":
        return [",".join(ids)]
    if mode == "or":
        return ids
    raise ValueError("Выберите AND или OR.")


def tag_folder(values, mode):
    ids = sorted(tag_ids(values), key=int)
    digest = hashlib.sha256((mode + ":" + ",".join(ids)).encode()).hexdigest()[:12]
    return f"{mode}-{digest}"
