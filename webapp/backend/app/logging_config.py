"""Structured JSON logging configuration for Wayside Table.

Sets up python-json-logger so every log record emits a JSON line containing
the standard fields (timestamp, level, logger, message) plus any extras
added by callers or injected via the request-scoped context variable.

Usage in routers/services:
    import logging
    from app.logging_config import request_id_ctx, user_id_ctx

    logger = logging.getLogger(__name__)

    # Request ID and user ID are injected automatically by RequestIDMiddleware.
    # Call logger.info/warning/error as normal; extras appear in JSON output.
    logger.info("session confirmed", extra={"session_id": str(session.id)})
"""

import logging
import logging.config
import re
from contextvars import ContextVar

from pythonjsonlogger.json import JsonFormatter

# ── Per-request context variables ─────────────────────────────────────────────
# RequestIDMiddleware sets these at the start of every request.
request_id_ctx: ContextVar[str] = ContextVar("request_id", default="-")
user_id_ctx: ContextVar[str] = ContextVar("user_id", default="-")


# ── Requests that leave no line in any log (#121, T3) ─────────────────────────
#
# An anonymous submission to Table rules & safety stores no sender, but an
# access log line would store the next best thing: the client's address and the
# second it was sent. On a self-hosted server the GM is often the person who
# reads those logs. So the one path that takes a submission is kept out of
# uvicorn's access log, out of slowapi's "rate limit exceeded" warning (which
# names the address), and — in ``webapp/frontend/nginx.conf`` — out of nginx's.
# ``docs/OPERATIONS.md`` tells an operator with their own reverse proxy to do
# the same there. A path added here needs the same treatment in nginx.
#
# ``/api/bot/safety/submissions`` (`/concern`, #736) is the same submission
# from Discord. It never crosses nginx — the bot talks straight to the
# backend container — so only the uvicorn/slowapi half applies, but it gets
# the same regex treatment for the same reason: the client address and moment
# of an anonymous concern are worth dropping even when the address is the
# bot's own rather than the player's.
UNLOGGED_PATHS: re.Pattern[str] = re.compile(
    r"^/api/campaigns/[^/?#]+/safety/submissions/?(?:[?#].*)?$"
    r"|^/api/bot/safety/submissions/?(?:[?#].*)?$"
)


def _names_an_unlogged_path(args) -> bool:
    return isinstance(args, tuple) and any(
        isinstance(arg, str) and UNLOGGED_PATHS.match(arg) for arg in args
    )


class _DropUnloggedRequests(logging.Filter):
    """Drop uvicorn access lines for ``UNLOGGED_PATHS``.

    uvicorn logs ``'%s - "%s %s HTTP/%s" %d'`` with the args
    ``(client, method, path, http_version, status)``.
    """

    def filter(self, record: logging.LogRecord) -> bool:
        return not _names_an_unlogged_path(record.args)


class _DropUnloggedRateLimits(logging.Filter):
    """Drop slowapi's "ratelimit … (client address) exceeded at endpoint: path"
    warning for ``UNLOGGED_PATHS``."""

    def filter(self, record: logging.LogRecord) -> bool:
        return not _names_an_unlogged_path(record.args)


def install_unlogged_filters() -> None:
    """Attach the two filters above, once. Called by ``configure_logging`` and
    at import of ``app.main``, so they are in place before the first request
    whether or not the lifespan has run."""
    for name, kind in (
        ("uvicorn.access", _DropUnloggedRequests),
        ("slowapi", _DropUnloggedRateLimits),
    ):
        logger = logging.getLogger(name)
        if not any(isinstance(f, kind) for f in logger.filters):
            logger.addFilter(kind())


class _ContextInjectingFormatter(JsonFormatter):
    """Extends JsonFormatter to pull request_id and user_id from context vars."""

    def add_fields(
        self, log_record: dict, record: logging.LogRecord, message_dict: dict
    ) -> None:
        super().add_fields(log_record, record, message_dict)
        log_record["request_id"] = request_id_ctx.get()
        log_record["user_id"] = user_id_ctx.get()


def configure_logging(log_level: str = "INFO") -> None:
    """Configure the root logger to emit structured JSON.

    Call once at application startup (e.g. in the FastAPI lifespan).
    Subsequent calls are idempotent — the root logger is only configured once.
    """
    formatter = _ContextInjectingFormatter(
        fmt="%(asctime)s %(levelname)s %(name)s %(message)s",
        datefmt="%Y-%m-%dT%H:%M:%S",
        rename_fields={"asctime": "timestamp", "levelname": "level", "name": "logger"},
    )

    handler = logging.StreamHandler()
    handler.setFormatter(formatter)

    root = logging.getLogger()
    if root.handlers:
        root.handlers.clear()
    root.addHandler(handler)
    root.setLevel(log_level)

    # Suppress noisy third-party loggers.
    logging.getLogger("uvicorn.access").propagate = False
    logging.getLogger("sqlalchemy.engine").setLevel(logging.WARNING)
    install_unlogged_filters()
