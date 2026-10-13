"""A GET handler must not write, unless it is on a list someone chose (#1163).

A GET is the request a browser repeats, prefetches, previews and caches, and
that a link in an email or a wiki page can trigger. If one marks a thread read,
ends a session or spends a token, then something other than the reader decides
when that happens. So a GET that writes is a decision, and this test makes it
a visible one: the allow-list below holds ``(router module, function, reason)``
for each GET handler known to write, and a new writer fails the test until it
is either moved to a POST or added here with a reason.

What it can and cannot see. This is a *static* scan, not a run:

- It walks the source of every ``GET`` endpoint of the app (``app.routes``,
  through included routers), and one
  level into the ``app.*`` functions that endpoint calls by name (``f(...)``
  or ``module.f(...)``, resolved through the endpoint's module globals).
- It looks for the shapes a write takes in this codebase: ``db.commit()``,
  ``db.add()``, ``db.delete()``, ``db.flush()``, ``db.execute(update(...)``
  / ``insert(...)`` / ``delete(...)``, a Redis ``set``/``setex``/``delete``/
  ``xadd``/..., and ``enqueue(`` / ``.delay(`` / ``.apply_async(``.
- Imports made inside the function body (``from app.services import x``) are
  resolved; a call through an alias of an alias is not.
- It CANNOT see a write two helpers down, a write through an object it cannot
  resolve (a method on ``self``, a callback, a dependency's side effect), or a
  receiver with an unusual name. Absence from the list is therefore not proof
  of purity, only that this scan found nothing. A clean result is a floor.
- A write behind a call out to another service (the bot) is not a database
  write and is not flagged; those GETs are in the list anyway when the scan
  sees their cache or database use.

Entries are removed from the list when the handler stops writing; the test
fails on a stale entry so the list cannot rot into a blanket permission.
"""

from __future__ import annotations

import ast
import importlib
import inspect
import textwrap
import types

from fastapi.routing import APIRoute

from app.main import app

# Receivers that are a database session / a Redis client, by the names this
# codebase gives them.
_DB_RECEIVERS = {"db", "session", "sess", "s"}
_DB_WRITES = {"commit", "add", "add_all", "delete", "flush", "merge"}
_REDIS_WRITES = {
    "set",
    "setex",
    "setnx",
    "delete",
    "xadd",
    "hset",
    "hdel",
    "incr",
    "incrby",
    "decr",
    "expire",
    "lpush",
    "rpush",
    "sadd",
    "srem",
    "publish",
}
_QUEUE_WRITES = {"enqueue", "delay", "apply_async", "send_task"}
_STATEMENTS = {"update", "insert", "delete", "pg_insert"}

# (router module, function name) -> why a GET is allowed to write.
_UNREVIEWED = "found by the scan, not yet reviewed"
_ENSURE_BUILTIN = (
    "lazy seed: defs.ensure_builtin() inserts the built-in sheet definitions "
    "if missing, then commits; idempotent, no per-request state (could move to startup)"
)
ALLOWED: dict[tuple[str, str], str] = {
    # Named in #1163 as probably fine, each confirmed by reading the handler.
    ("auth", "callback"): (
        "OIDC callback: protocol-bound, protected by the single-use state value "
        "(PKCE); creates/updates the user and starts the session"
    ),
    ("auth", "discord_link"): (
        "Discord link: protected by the single-use link token from Redis; "
        "creates the platform link"
    ),
    ("campaigns", "download_lore_image"): (
        "lazy migration of a legacy image_url to the private image route on first "
        "read; idempotent, changes no content"
    ),
    ("campaigns", "get_ownership_offer"): (
        "lazy expiry: resolves a stale open offer on read and commits it so the "
        "resolution sticks (could be computed in memory without the commit)"
    ),
    ("sheets", "editable_sheets"): _ENSURE_BUILTIN,
    ("sheets", "campaign_definitions"): _ENSURE_BUILTIN,
    ("sheets", "list_creations"): _ENSURE_BUILTIN,
    ("sheets", "admin_definitions"): _ENSURE_BUILTIN,
    (
        "campaigns",
        "get_cached_name_options",
    ): (
        "planning names: reads the Redis cache, and records a generation_results "
        "row for the set it serves (more than a cache write: a row per call, and "
        "a synchronous LLM run on a cold cache); GM only. Worth a POST"
    ),
    # Found by the scan; not in the issue.
    ("admin", "get_secrets_health"): _UNREVIEWED
    + " (audit_encrypted_settings upgrades plaintext secrets and commits)",
    ("content_packs", "export_campaign_pack"): _UNREVIEWED
    + " (writes a content_pack.export audit row)",
    ("content_packs", "export_pack_admin"): _UNREVIEWED
    + " (writes a content_pack.export audit row)",
    ("users", "get_server_owner"): _UNREVIEWED
    + " (lazy expiry of a server-ownership offer, as for a campaign's)",
}


def _receiver(node: ast.expr) -> str:
    """The dotted name of a call's receiver (``self.db`` -> ``self.db``)."""
    parts: list[str] = []
    while isinstance(node, ast.Attribute):
        parts.append(node.attr)
        node = node.value
    if isinstance(node, ast.Name):
        parts.append(node.id)
    return ".".join(reversed(parts))


def _callee_name(call: ast.Call) -> str:
    fn = call.func
    if isinstance(fn, ast.Name):
        return fn.id
    if isinstance(fn, ast.Attribute):
        return fn.attr
    return ""


def _writes_in(tree: ast.AST) -> set[str]:
    found: set[str] = set()
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        fn = node.func
        if isinstance(fn, ast.Attribute):
            recv = _receiver(fn.value)
            last = recv.rsplit(".", 1)[-1].lower()
            if fn.attr in _DB_WRITES and last in _DB_RECEIVERS:
                found.add(f"{recv}.{fn.attr}()")
            elif fn.attr in _REDIS_WRITES and ("redis" in recv.lower()):
                found.add(f"{recv}.{fn.attr}()")
            elif fn.attr in _QUEUE_WRITES:
                found.add(f"{recv}.{fn.attr}()")
            elif fn.attr == "execute" and node.args:
                first = node.args[0]
                if isinstance(first, ast.Call):
                    # ``insert(...).values(...)`` and friends: unwrap the chain.
                    inner = first
                    while isinstance(inner, ast.Call) and isinstance(
                        inner.func, ast.Attribute
                    ):
                        inner = inner.func.value
                    name = _callee_name(inner if isinstance(inner, ast.Call) else first)
                    if name in _STATEMENTS:
                        found.add(f"{recv}.execute({name}(...))")
        elif isinstance(fn, ast.Name) and fn.id in _QUEUE_WRITES:
            found.add(f"{fn.id}()")
    return found


def _tree(func) -> ast.AST | None:
    try:
        return ast.parse(textwrap.dedent(inspect.getsource(func)))
    except (OSError, TypeError, SyntaxError):
        return None


def _callees(func, tree: ast.AST) -> list:
    """The ``app.*`` functions ``func`` calls by name, resolved one level."""
    scope = dict(getattr(func, "__globals__", {}))
    # ``from app.services import x`` inside the function body is common here,
    # to keep import cycles away; resolve those too.
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module and not node.level:
            if not node.module.startswith("app"):
                continue
            try:
                mod = importlib.import_module(node.module)
            except ImportError:
                continue
            for alias in node.names:
                value = getattr(mod, alias.name, None)
                if value is None:
                    try:
                        value = importlib.import_module(f"{node.module}.{alias.name}")
                    except ImportError:
                        continue
                scope[alias.asname or alias.name] = value
    out = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        fn = node.func
        target = None
        if isinstance(fn, ast.Name):
            target = scope.get(fn.id)
        elif isinstance(fn, ast.Attribute) and isinstance(fn.value, ast.Name):
            holder = scope.get(fn.value.id)
            if isinstance(holder, types.ModuleType):
                target = getattr(holder, fn.attr, None)
        if (
            isinstance(target, types.FunctionType)
            and getattr(target, "__module__", "").startswith("app.")
            and target is not func
        ):
            out.append(target)
    return out


def _get_routes():
    """Every GET path operation, including those inside included routers.

    FastAPI keeps an included router as one entry wrapping the original
    ``APIRouter`` (``original_router``) instead of copying its routes into
    ``app.routes`` (the walk in ``test_commit_before_response``). Paths shown
    are therefore relative to their router's prefix.
    """

    def walk(routes):
        for route in routes:
            inner = getattr(route, "original_router", None)
            if inner is not None:
                yield from walk(inner.routes)
            elif isinstance(route, APIRoute) and "GET" in route.methods:
                yield route

    return list(walk(app.routes))


def _scan() -> dict[tuple[str, str], tuple[str, set[str]]]:
    """``(module, function) -> (path, writes)`` for each GET endpoint that
    writes, itself or one level down."""
    hits: dict[tuple[str, str], tuple[str, set[str]]] = {}
    for route in _get_routes():
        func = route.endpoint
        tree = _tree(func)
        if tree is None:
            continue
        writes = _writes_in(tree)
        for callee in _callees(func, tree):
            sub = _tree(callee)
            if sub is not None:
                writes |= {f"{callee.__name__} -> {w}" for w in _writes_in(sub)}
        if writes:
            key = (func.__module__.removeprefix("app.routers."), func.__name__)
            old = hits.get(key)
            hits[key] = (route.path, writes | (old[1] if old else set()))
    return hits


def test_the_scan_sees_get_routes_and_a_known_write():
    assert len(_get_routes()) > 100
    sample = ast.parse("async def f(db):\n    db.add(1)\n    await db.commit()\n")
    assert _writes_in(sample) == {"db.add()", "db.commit()"}


def test_only_the_listed_get_handlers_write():
    hits = _scan()
    new = {k: v for k, v in hits.items() if k not in ALLOWED}
    assert not new, (
        "A GET handler writes (#1163). Move the write to a POST, or add the "
        "handler to ALLOWED with a reason:\n"
        + "\n".join(
            f"  {k!r}: {path} -> {sorted(w)}" for k, (path, w) in sorted(new.items())
        )
    )


def test_every_allowed_writer_still_writes():
    hits = _scan()
    stale = sorted(k for k in ALLOWED if k not in hits)
    assert not stale, f"No longer a writing GET, remove from ALLOWED: {stale}"
