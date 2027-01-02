"""Standalone Civitai model/version display title resolver shared across GUI and CLI helpers."""
from __future__ import annotations

import json
import urllib.request

from core.http_security import CivitaiApiRedirectHandler


def fetch_civitai_folder_title(model_id: str, version_id: str | None, api_key: str = "") -> str:
    """Resolve the display name used for the output folder, returning empty string on fallback."""
    if not str(model_id).isascii() or not str(model_id).isdigit():
        return ""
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
