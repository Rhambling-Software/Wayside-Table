"""The memory in front of the app's routes only makes finding them faster
(#1152): every request is answered by the route that answered it without one."""

import re
import uuid

import pytest
from starlette.routing import Match, Mount, Route

from app.main import app
from app.route_memory import MOST_KEPT, RouteMemory
from tests.test_routes_resolve import _routes


def _scope(method: str, path: str) -> dict:
    return {
        "type": "http",
        "method": method,
        "path": path,
        "root_path": "",
        "headers": [],
    }


def _first(routes, scope):
    for route in routes:
        if route.matches(scope)[0] == Match.FULL:
            return route
    return None


def test_it_is_first_and_there_is_one():
    assert isinstance(app.router.routes[0], RouteMemory)
    assert sum(isinstance(r, RouteMemory) for r in app.router.routes) == 1


def test_every_route_is_found_where_it_was_before():
    memory, *rest = app.router.routes
    seen = 0
    for method, path, _name in _routes(app.routes):
        # Twice, with other ids: found by looking, then remembered.
        for _ in range(2):
            url = re.sub(r"\{[^}]+\}", lambda _m: str(uuid.uuid4()), path)
            scope = _scope(method, url)
            match, _child = memory.matches(scope)
            assert match == Match.FULL, url
            assert scope["wayside.route"] is _first(rest, _scope(method, url)), url
        seen += 1
    assert seen > 600


def _named(name):
    async def answer(request):
        return None

    answer.__name__ = name
    return answer


def test_a_word_is_not_taken_for_an_id():
    page = Route("/lore/{entry_id}", _named("page"))
    names = Route("/lore/names", _named("names"))
    memory = RouteMemory([names, page])
    for url, route in (
        (f"/lore/{uuid.uuid4()}", page),
        ("/lore/names", names),
        (f"/lore/{uuid.uuid4()}", page),
        ("/lore/names", names),
    ):
        scope = _scope("GET", url)
        assert memory.matches(scope)[0] == Match.FULL
        assert scope["wayside.route"] is route


def test_the_method_and_what_is_not_found_are_left_to_the_routes():
    memory = RouteMemory([Route("/a", _named("a"), methods=["GET"])])
    assert memory.matches(_scope("GET", "/a"))[0] == Match.FULL
    assert memory.matches(_scope("POST", "/a"))[0] == Match.NONE
    assert memory.matches(_scope("GET", "/b"))[0] == Match.NONE
    assert memory.matches({"type": "websocket", "path": "/a"})[0] == Match.NONE


def test_the_memory_does_not_grow_without_end():
    memory = RouteMemory([Mount("/media", app=_named("media"))])
    for n in range(MOST_KEPT + 5):
        assert memory.matches(_scope("GET", f"/media/{n}.png"))[0] == Match.FULL
    assert len(memory._kept) == 5


@pytest.mark.asyncio
async def test_answers_are_what_they_were(anon_client):
    for _ in range(2):
        r = await anon_client.get("/api/meta")
        assert r.status_code == 200
        assert r.headers["x-content-type-options"] == "nosniff"
        assert r.headers["x-request-id"]
        assert (await anon_client.post("/api/meta")).status_code == 405
        assert (await anon_client.get("/api/no-such-thing")).status_code == 404
