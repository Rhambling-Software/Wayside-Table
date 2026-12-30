"""Finds the router that answers a request without trying each one (#1152).

The app mounts about forty routers, and FastAPI tries them in order, each with
all its routes, for every request. That was 2 to 3 ms of processor time a
request, much of what a table page's small, frequent requests cost.

A route here depends on an address only through its segments, and an id is
one segment whatever its value. So two addresses that differ only in their
ids belong to the same router, and the first one's answer is kept.

This sits first in the app's own routes and only chooses: the router it finds
still matches and answers the request itself. When it has nothing to say, the
routes after it are tried in their order, as if it were not there.
"""

import re

from starlette.routing import BaseRoute, Match
from starlette.types import Receive, Scope, Send

_ID = re.compile(
    r"(?<=/)[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}(?=/|$)",
    re.IGNORECASE,
)
#: Addresses kept at once. Those with a name or a code in them are each their
#: own, so the memory is emptied when full rather than left to grow.
MOST_KEPT = 2048
_FOUND = "wayside.route"


class RouteMemory(BaseRoute):
    def __init__(self, routes: list[BaseRoute]) -> None:
        self._routes = routes
        self._kept: dict[tuple[str, str], BaseRoute] = {}

    def matches(self, scope: Scope) -> tuple[Match, Scope]:
        if scope["type"] != "http":
            return Match.NONE, {}
        key = (scope["method"], _ID.sub("*", scope["path"]))
        route = self._kept.get(key)
        if route is not None:
            match, child_scope = route.matches(scope)
            if match == Match.FULL:
                scope[_FOUND] = route
                return match, child_scope
            return Match.NONE, {}
        for route in self._routes:
            if route is self:
                continue
            match, child_scope = route.matches(scope)
            if match == Match.FULL:
                if len(self._kept) >= MOST_KEPT:
                    self._kept.clear()
                self._kept[key] = route
                scope[_FOUND] = route
                return match, child_scope
        return Match.NONE, {}

    async def handle(self, scope: Scope, receive: Receive, send: Send) -> None:
        await scope.pop(_FOUND).handle(scope, receive, send)


def remember_routes(routes: list[BaseRoute]) -> None:
    """Put a memory in front of *routes*, the app's own list."""
    routes.insert(0, RouteMemory(routes))
