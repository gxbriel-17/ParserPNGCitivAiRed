import asyncio
from core.cdn_concurrency import CdnConcurrency


def test_adaptive_concurrency_and_manual_mode():
    async def run():
        gate = CdnConcurrency(6, True)
        assert gate.limit == 4
        await gate.failure()
        assert gate.limit == 2
        for _ in range(12):
            await gate.success()
        assert gate.limit == 3
        async with gate.slot():
            assert gate.active == 1
        assert gate.active == 0
        manual = CdnConcurrency(6)
        await manual.failure(10)
        assert manual.limit == 6 and manual.paused_until == 0
    asyncio.run(run())
