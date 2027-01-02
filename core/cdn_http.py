"""Bounded, allowlisted redirects for Civitai media streams."""
from contextlib import asynccontextmanager
from urllib.parse import urljoin

from core.http_security import trusted_url, trusted_cdn_redirect


class UnsafeCdnRedirect(ValueError):
    pass


@asynccontextmanager
async def stream_civitai_media(client, url, max_redirects=5):
    if not trusted_url(url, "cdn"):
        raise UnsafeCdnRedirect("Недоверенный адрес CDN")
    for hop in range(max_redirects + 1):
        # The shared client contains only public headers. API credentials are
        # supplied per API request and never to this media stream.
        async with client.stream("GET", url, follow_redirects=False) as response:
            if response.status_code not in (301, 302, 303, 307, 308):
                yield response
                return
            location = response.headers.get("location") or response.headers.get("Location")
            if not location or hop == max_redirects:
                raise UnsafeCdnRedirect("Отсутствует адрес или превышен лимит перенаправлений")
            target = urljoin(url, location)
            if not trusted_cdn_redirect(target):
                raise UnsafeCdnRedirect("Недоверенный адрес перенаправления CDN")
        url = target
