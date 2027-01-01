"""Safe redirect handling for authenticated Civitai API requests."""
from __future__ import annotations

from contextlib import asynccontextmanager
from urllib.error import HTTPError
from urllib.parse import urljoin, urlparse
from urllib.request import HTTPRedirectHandler, Request

API_HOSTS = frozenset({"civitai.com", "www.civitai.com", "civitai.red", "www.civitai.red"})
CDN_HOSTS = frozenset({"image.civitai.com", "video.civitai.com", "blobs-b2.civitai.com"})


def trusted_url(raw: str, kind: str) -> bool:
    try:
        url = urlparse(raw)
        return (url.scheme == "https" and "@" not in url.netloc and not url.username and not url.password
                and url.port in (None, 443)
                and (url.hostname in API_HOSTS and url.path.startswith("/api/") if kind == "api"
                     else url.hostname in CDN_HOSTS if kind == "cdn" else False))
    except (ValueError, TypeError):
        return False


class CdnRedirectError(ValueError):
    """A CDN redirect was missing, untrusted, or exceeded the hop limit."""


@asynccontextmanager
async def stream_civitai_cdn(client, url: str, max_redirects: int = 5):
    """Stream a CDN file, validating every redirect before making the next request."""
    if not trusted_url(url, "cdn"):
        raise CdnRedirectError("Untrusted CDN URL")
    for hop in range(max_redirects + 1):
        async with client.stream("GET", url, follow_redirects=False) as response:
            if response.status_code not in (301, 302, 303, 307, 308):
                yield response
                return
            location = response.headers.get("location") or response.headers.get("Location")
            if not location or hop == max_redirects:
                raise CdnRedirectError("Missing CDN redirect location or redirect limit exceeded")
            url = urljoin(url, location)
            if not trusted_url(url, "cdn"):
                raise CdnRedirectError("Rejected untrusted CDN redirect")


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
