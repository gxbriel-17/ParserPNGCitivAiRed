import asyncio

import httpx
import pytest

from core.http_security import CdnRedirectError, stream_civitai_cdn, trusted_url


def test_cdn_redirect_follows_only_validated_hosts():
    async def run():
        requests = []

        def handle(request):
            requests.append(str(request.url))
            if request.url.host == "image.civitai.com":
                return httpx.Response(301, headers={"Location": "https://blobs-b2.civitai.com/file/image.jpeg"})
            return httpx.Response(200, content=b"image")

        async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as client:
            async with stream_civitai_cdn(client, "https://image.civitai.com/image") as response:
                assert await response.aread() == b"image"
        assert len(requests) == 2
        assert trusted_url(requests[1], "cdn")
        assert not trusted_url(requests[1], "api")

    asyncio.run(run())


@pytest.mark.parametrize("location", [
    "https://blobs-b2.civitai.com.evil.example/file",
    "http://blobs-b2.civitai.com/file",
    "https://user@blobs-b2.civitai.com/file",
    "https://blobs-b2.civitai.com:444/file",
    "https://civitai.com/api/v1/models/1",
])
def test_cdn_redirect_rejects_untrusted_targets(location):
    async def run():
        requests = []

        def handle(request):
            requests.append(str(request.url))
            return httpx.Response(302, headers={"Location": location})

        async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as client:
            with pytest.raises(CdnRedirectError):
                async with stream_civitai_cdn(client, "https://image.civitai.com/image"):
                    pass
        assert len(requests) == 1

    asyncio.run(run())


def test_cdn_redirect_loop_is_bounded():
    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(
            lambda request: httpx.Response(307, headers={"Location": "/again"})
        )) as client:
            with pytest.raises(CdnRedirectError):
                async with stream_civitai_cdn(client, "https://image.civitai.com/start", max_redirects=2):
                    pass

    asyncio.run(run())
