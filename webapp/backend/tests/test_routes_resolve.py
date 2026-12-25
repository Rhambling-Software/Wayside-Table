"""Every route can be reached (#1669).

Routes are matched in the order they are mounted, so ``/lore/{entry_id}``
mounted before ``/lore/relationships`` would answer for it, with
"relationships" taken for the id of a page. Nothing else fails when that
happens: the route is still there and still in the API document.
"""

import re

from fastapi.routing import APIRoute
from starlette.routing import compile_path

from app.main import app

AN_ID = "11111111-1111-1111-1111-111111111111"


def _routes(routes, prefix=""):
    """``(method, path, name)`` for each API route, in the order it is matched.
    An included router is kept whole by this FastAPI, with its prefix beside it."""
    for route in routes:
        if isinstance(route, APIRoute):
            for method in sorted(route.methods):
                yield method, prefix + route.path, route.endpoint.__name__
        elif hasattr(route, "original_router"):
            yield from _routes(
                route.original_router.routes, prefix + route.include_context.prefix
            )


def _unreachable(routes) -> list[str]:
    known = [(compile_path(path)[0], method, name) for method, path, name in routes]
    lost = []
    for method, path, name in routes:
        url = re.sub(r"\{[^}]+\}", AN_ID, path)
        first = next(n for rx, m, n in known if m == method and rx.match(url))
        if first != name:
            lost.append(f"{method} {path} ({name}) is answered by {first}")
    return lost


def test_no_route_is_hidden_behind_an_earlier_one():
    routes = list(_routes(app.routes))
    assert len(routes) > 600, "the routes are not being found"
    assert _unreachable(routes) == []


def test_a_hidden_route_is_noticed():
    routes = [("GET", "/lore/{entry_id}", "page"), ("GET", "/lore/names", "names")]
    assert _unreachable(routes) == ["GET /lore/names (names) is answered by page"]
