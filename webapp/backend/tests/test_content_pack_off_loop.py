"""Pack parsing never runs on the event loop (#1239).

Two starter packs fetched at once parsed on the loop, both uvicorn workers
missed the healthcheck and were killed. These tests hold the parse to a worker
thread, and show a trivial coroutine still gets scheduled while it runs.
"""

from __future__ import annotations

import asyncio
import threading
import time

from httpx import AsyncClient

from app.reference import import_service
from tests.content_pack_support import AFFIRMED, csv_bytes, upload_files


async def test_import_parses_off_the_loop(
    admin_client: AsyncClient, game_systems, db, monkeypatch
):
    """The import reads the pack in a worker thread, and a concurrent
    coroutine keeps being scheduled while a slow parse is under way."""
    main = threading.get_ident()
    threads: list[int] = []
    real = import_service.read_pack

    def slow_read_pack(*args, **kwargs):
        threads.append(threading.get_ident())
        time.sleep(0.4)
        return real(*args, **kwargs)

    monkeypatch.setattr(import_service, "read_pack", slow_read_pack)

    ticks = 0

    async def ticker():
        nonlocal ticks
        while True:
            await asyncio.sleep(0.01)
            ticks += 1

    task = asyncio.create_task(ticker())
    try:
        resp = await admin_client.post(
            "/api/admin/content-packs",
            data={**AFFIRMED, "system_key": "dnd5e"},
            files=upload_files(csv_bytes(), "pack.csv"),
        )
    finally:
        task.cancel()
    assert resp.status_code == 201, resp.text
    assert threads and all(t != main for t in threads)
    # Two slow reads of 0.4 s each: a blocked loop would manage almost none.
    assert ticks >= 10
