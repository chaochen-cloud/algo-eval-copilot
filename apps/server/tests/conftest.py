from __future__ import annotations

import os
import tempfile
from pathlib import Path

# Must be configured before importing the app modules.
_TMP = tempfile.mkdtemp(prefix="aec-test-")
os.environ["AEC_WORKSPACE_DIR"] = _TMP
os.environ.pop("AEC_DATABASE_URL", None)

import httpx  # noqa: E402
import pytest_asyncio  # noqa: E402

from app.main import app  # noqa: E402


@pytest_asyncio.fixture
async def client():
    async with app.router.lifespan_context(app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as c:
            yield c


async def wait_until(predicate, timeout: float = 10.0, interval: float = 0.05):
    import asyncio
    import time

    deadline = time.time() + timeout
    last = None
    while time.time() < deadline:
        last = await predicate()
        if last:
            return last
        await asyncio.sleep(interval)
    raise AssertionError(f"condition not met in {timeout}s (last={last!r})")
