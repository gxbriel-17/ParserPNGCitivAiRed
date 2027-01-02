"""Safe redirect handling for authenticated Civitai API requests."""
from __future__ import annotations

from urllib.error import HTTPError
from urllib.parse import urlparse
from urllib.request import HTTPRedirectHandler, Request

API_HOSTS = frozenset({"civitai.com", "www.civitai.com", "civitai.red", "www.civitai.red"})
CDN_HOSTS = frozenset({"image.civitai.com", "video.civitai.com"})


def trusted_url(raw: str, kind: str) -> bool:
    try:
        url = urlparse(raw)
        return (url.scheme == "https" and "@" not in url.netloc and not url.username and not url.password
                and url.port in (None, 443)
                and (url.hostname in API_HOSTS and url.path.startswith("/api/") if kind == "api"
                     else url.hostname in CDN_HOSTS if kind == "cdn" else False))
    except (ValueError, TypeError):
        return False


class CivitaiApiRedirectHandler(HTTPRedirectHandler):
    """Follow HTTPS API redirects only within Civitai's API host allowlist."""

    allowed_hosts = frozenset({"civitai.com"})

    def redirect_request(self, req: Request, fp, code: int, msg: str, headers, newurl: str):
        try:
            parsed = urlparse(newurl)
            host = (parsed.hostname or "").casefold()
            port = parsed.port
        except ValueError as exc:
            raise HTTPError(newurl, code, "Rejected malformed Civitai API redirect", headers, fp) from exc
        if (
            parsed.scheme.casefold() != "https"
            or host not in self.allowed_hosts
            or port not in (None, 443)
            or parsed.username
            or parsed.password
            or "@" in parsed.netloc
            or not parsed.path.startswith("/api/")
        ):
            raise HTTPError(newurl, code, "Rejected untrusted Civitai API redirect", headers, fp)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def trusted_cdn_redirect(raw: str) -> bool:
    """Allow Civitai media hosts and the public blob storage redirect target."""
    if trusted_url(raw, "cdn"):
        return True
    try:
        url = urlparse(raw)
        return (url.scheme == "https" and url.hostname == "blobs-b2.civitai.com"
                and url.port in (None, 443) and "@" not in url.netloc
                and url.path.startswith("/file/blobs-managed-public/"))
    except (ValueError, TypeError):
        return False
