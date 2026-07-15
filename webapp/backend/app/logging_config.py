"""Structured JSON logging configuration for Quest Board.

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
from contextvars import ContextVar

from pythonjsonlogger.json import JsonFormatter

# ── Per-request context variables ─────────────────────────────────────────────
# RequestIDMiddleware sets these at the start of every request.
request_id_ctx: ContextVar[str] = ContextVar("request_id", default="-")
user_id_ctx: ContextVar[str] = ContextVar("user_id", default="-")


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
