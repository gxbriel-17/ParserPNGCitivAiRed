"""Safe redirect handling for authenticated Civitai API requests."""
from __future__ import annotations

from urllib.error import HTTPError
from urllib.parse import urlparse
from urllib.request import HTTPRedirectHandler, Request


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
