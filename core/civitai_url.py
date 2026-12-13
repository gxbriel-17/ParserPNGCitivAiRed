"""Strict parsing for user-supplied Civitai model URLs."""
from __future__ import annotations

import re
from urllib.parse import parse_qs, urlencode, urlsplit, urlunsplit


ALLOWED_CIVITAI_HOSTS = frozenset({"civitai.com", "www.civitai.com", "civitai.red", "www.civitai.red"})


def parse_civitai_model_url(value: str) -> tuple[str, str | None, str]:
    """Return model ID, optional version ID, and a sanitized canonical source URL."""
    try:
        parsed = urlsplit(str(value).strip())
        hostname = (parsed.hostname or "").casefold()
        port = parsed.port
    except ValueError as exc:
        raise ValueError("Некорректная ссылка Civitai.") from exc

    if parsed.scheme.casefold() != "https":
        raise ValueError("Ссылка должна использовать HTTPS.")
    if hostname not in ALLOWED_CIVITAI_HOSTS or parsed.username is not None or parsed.password is not None or "@" in parsed.netloc:
        raise ValueError("Разрешены только точные домены civitai.com и civitai.red.")
    if port not in (None, 443):
        raise ValueError("В ссылке разрешён только стандартный HTTPS-порт.")

    match = re.match(r"^/models/(\d+)(?:/|$)", parsed.path)
    if not match:
        raise ValueError("В ссылке не найден ID модели.")
    model_id = match.group(1)

    query = parse_qs(parsed.query, keep_blank_values=True, strict_parsing=False)
    version_values = query.get("modelVersionId", [])
    if len(version_values) > 1:
        raise ValueError("В ссылке указан повторяющийся modelVersionId.")
    version_id = version_values[0] if version_values else None
    if version_id is not None and not version_id.isdigit():
        raise ValueError("modelVersionId в ссылке должен быть числом.")
    if version_id == "":
        version_id = None

    safe_query = urlencode({"modelVersionId": version_id}) if version_id else ""
    canonical_url = urlunsplit(("https", hostname, parsed.path.rstrip("/") or f"/models/{model_id}", safe_query, ""))
    return model_id, version_id, canonical_url
