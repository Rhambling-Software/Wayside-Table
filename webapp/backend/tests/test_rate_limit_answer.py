"""A limited route's refusal, in the shape of every other error (#1577)."""

from httpx import AsyncClient


async def test_too_many_tries_is_a_sentence_and_says_when(anon_client: AsyncClient):
    for _ in range(200):
        r = await anon_client.get("/public/analytics/none")
        if r.status_code == 429:
            break
    assert r.status_code == 429
    assert set(r.json()) == {"detail"}
    assert r.json()["detail"].startswith("Too many tries. Try again in ")
    assert 1 <= int(r.headers["retry-after"]) <= 3600
