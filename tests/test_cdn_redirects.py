import asyncio
import httpx
from core.cdn_http import stream_civitai_media, UnsafeCdnRedirect
from core.http_security import trusted_cdn_redirect


def test_cdn_redirect_follows_public_blob_without_credentials():
    async def run():
        seen = []
        def handler(request):
            seen.append(request)
            if request.url.host == "image.civitai.com":
                return httpx.Response(301, headers={"Location": "https://blobs-b2.civitai.com/file/blobs-managed-public/ABC"})
            return httpx.Response(200, content=b"image")
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            async with stream_civitai_media(client, "https://image.civitai.com/a.png") as response:
                assert await response.aread() == b"image"
        assert len(seen) == 2
        assert all("authorization" not in request.headers for request in seen)
    asyncio.run(run())


def test_cdn_redirect_rejects_external_and_loops():
    async def run():
        for location in ("https://evil.example/file", "http://blobs-b2.civitai.com/file/blobs-managed-public/ABC",
                         "https://blobs-b2.civitai.com/private/ABC", "https://image.civitai.com/a.png"):
            calls = []
            def handler(request):
                calls.append(request)
                return httpx.Response(301, headers={"Location": location})
            async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
                try:
                    async with stream_civitai_media(client, "https://image.civitai.com/a.png", max_redirects=2):
                        assert False
                except UnsafeCdnRedirect:
                    pass
            assert len(calls) <= 3
    asyncio.run(run())
    assert not trusted_cdn_redirect("https://blobs-b2.civitai.com.evil.test/file/blobs-managed-public/ABC")
    assert not trusted_cdn_redirect("https://user@blobs-b2.civitai.com/file/blobs-managed-public/ABC")
