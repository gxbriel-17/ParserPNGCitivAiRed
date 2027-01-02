"""Low-rate, read-only Civitai tag API probes. Optional CIVITAI_API_KEY."""
import json
import os
import time
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, build_opener

from core.http_security import CivitaiApiRedirectHandler

BASE = "https://civitai.com"
OPENER = build_opener(CivitaiApiRedirectHandler())


def probe(path, params, key=""):
    headers = {"Accept": "application/json", "User-Agent": "ParserPNGCitivAiRed/1.0"}
    if key:
        headers["Authorization"] = "Bearer " + key
    try:
        with OPENER.open(Request(BASE + path + "?" + urlencode(params), headers=headers), timeout=20) as response:
            data = json.load(response)
            return response.status, data
    except HTTPError as exc:
        try:
            body = json.load(exc)
        except (ValueError, OSError):
            body = {}
        return exc.code, {"error": body.get("error", {}), "retryAfter": exc.headers.get("Retry-After")}
    except (URLError, OSError, ValueError):
        return 0, {}


def main():
    key = os.environ.get("CIVITAI_API_KEY", "").strip()
    cases = [
        ("getAll partial", "/api/trpc/tag.getAll", {"input": json.dumps({"json": {
            "limit": 10, "entityType": ["Image"], "types": ["UserGenerated", "Label"],
            "query": "anime", "include": ["nsfwLevel"]}})}),
        ("getAll full", "/api/trpc/tag.getAll", {"input": json.dumps({"json": {
            "limit": 10, "entityType": ["Image"], "query": "female"}})}),
        ("getAll categories", "/api/trpc/tag.getAll", {"input": json.dumps({"json": {
            "entityType": ["Image"], "sort": "Most Images", "unlisted": False,
            "categories": True, "limit": 100, "include": ["nsfwLevel"]}})}),
        ("getVotableTags", "/api/trpc/tag.getVotableTags", {"input": json.dumps({"json": {
            "id": 26962948, "type": "image"}})}),
        ("public tags", "/api/v1/tags", {"query": "anime", "limit": 5}),
        ("images with tags", "/api/v1/images", {"withTags": "true", "limit": 3, "browsingLevel": 1}),
        ("images without tags", "/api/v1/images", {"withTags": "false", "limit": 3, "browsingLevel": 1}),
    ]
    for tag in ("4", "66", "4,66"):
        cases.append(("images tags=" + tag, "/api/v1/images", {
            "tags": tag, "withTags": "true", "limit": 10, "sort": "Most Reactions",
            "period": "AllTime", "browsingLevel": 1}))
    for label, path, params in cases:
        for auth in (["", key] if key else [""]):
            status, data = probe(path, params, auth)
            items = data.get("items") or []
            summary = {"keys": list(data), "count": len(items), "metadata": {
                k: v for k, v in (data.get("metadata") or {}).items() if k != "nextPage"}}
            if items:
                first = items[0]
                summary["firstKeys"] = list(first)
                summary["sampleTags"] = (first.get("tags") or [])[:5]
                if path == "/api/v1/tags":
                    summary["sampleNames"] = [i.get("name") for i in items]
                if "tags=" in label:
                    summary["imageIds"] = [i.get("id") for i in items]
            if status != 200:
                summary = data
            print(json.dumps({"case": label, "authenticated": bool(auth), "status": status,
                              "result": summary}, ensure_ascii=True))
            if status == 429:
                return
            time.sleep(1)
    if not key:
        print("Authenticated checks skipped: CIVITAI_API_KEY is unset.")


if __name__ == "__main__":
    main()
