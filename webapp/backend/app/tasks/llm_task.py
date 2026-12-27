"""Decorators absorbing the Celery task-body preamble duplicated across
the tasks (issue #294).

Every LLM-backed task body used to repeat the same five steps by hand: parse
the incoming id, open a ``task_session()``, load the row (or not), resolve
the LLM config, and branch on whether one is configured. The parsing/loading
steps are pulled out here as ``task_body``; ``llm_task`` layers the LLM
resolution on top of it.

``LlmPolicy`` names three of the four policies documented in the module
docstring of ``app.services.settings_service`` (read that first — it is the
source of truth for what each policy means and when to choose it). The
fourth policy, "report configuration status", treats an unconfigured LLM as
data rather than a failure; that is what an endpoint does when its whole job
is to *describe* configuration (``/api/bot/meta``, the admin connectivity
test). A Celery task never does that — it either needs the LLM to do its
job or it doesn't — so there is deliberately no ``LlmPolicy`` member for it.

Why the resolver is a callable, not a value
--------------------------------------------
``llm_task`` does not resolve the LLM config itself and hand the body a
value; it hands the body a zero-argument async function (``llm``) that the
body calls (``llm_cfg = await llm()``) at the moment *it* chooses.

That is load-bearing, not stylistic. The converted tasks each have their own
set of cheap, task-specific guards (row not found, empty body, a note that
already exists, a feature flag) and the LLM check has to be interleaved with
them in a task-specific order — sometimes before all of them, sometimes
before some and after others (the journal entry, before D98 retired it,
checked "no summary" and "note already exists" before touching the LLM, but
the campaign's ``journal_entry_enabled`` flag after). If the decorator
resolved the config eagerly and passed it in as a plain argument, that
order would be fixed by the decorator instead of the body, and preserving
each task's existing guard order — which is exactly what this refactor is
not allowed to change — would be impossible. Deferring resolution behind a
callable lets every body keep its own ordering while still sharing the
"what happens when there is no LLM" logic.
"""

import functools
import logging
import uuid
from collections.abc import Awaitable, Callable
from enum import Enum
from typing import Any

from app.addons import policy
from app.services import ai_use


class LlmPolicy(Enum):
    """Which of settings_service's LLM-missing policies a task follows.

    See ``app.services.settings_service``'s module docstring for the full
    rationale behind each policy; the names here are shorthand for it.
    """

    REQUIRE = "require"  # policy 1 — the feature cannot work without an LLM
    RECORD_ON_ROW = "record_on_row"  # policy 2 — write the reason onto the row
    SKIP = "skip"  # policy 3 — optional enrichment, log and do nothing
    # Policy 4 ("report configuration status") is deliberately absent — it is
    # an endpoint concern (treating None as data to describe), not a task
    # one. See the module docstring above.


class _LlmNotAvailable(Exception):
    """Internal control-flow sentinel — never a real error.

    Raised by the resolver a task body calls as ``await llm()`` when
    ``settings_service.get_llm_config`` returns ``None``. ``llm_task`` catches
    this exact type around the body call and dispatches on the task's
    ``LlmPolicy`` — never a bare ``except Exception``, so a body's own
    ``try/except Exception`` wrapped around its LLM work cannot accidentally
    swallow this and mask the policy from ever running.
    """


AsyncBody = Callable[..., Awaitable[None]]


def _campaign_scope(subject: str, obj: Any) -> Any:
    """Which campaign's AI providers this task's work belongs to (#128).

    Derived from the decorator's own ``subject``/``obj`` rather than asked of
    each body, so every task converted to ``llm_task`` — including ones written
    after this — resolves the campaign's providers without doing anything, and
    a body cannot forget to. The four shapes that exist are the four this
    handles: a campaign id, a loaded ``Campaign``, or a row that carries a
    ``campaign_id`` (a ``Session``, a ``LoreEntry``).

    Returns ``None`` for anything else, which is the instance default — the
    correct answer for a task with no campaign in scope, and the safe one for a
    shape nobody has written yet.
    """
    if subject == "campaign":
        return obj if isinstance(obj, uuid.UUID) else getattr(obj, "id", None)
    return getattr(obj, "campaign_id", None)


def task_body(
    *, task_name: str, subject: str, loads: Any | None = None
) -> Callable[[AsyncBody], AsyncBody]:
    """Turn ``async def _body(db, obj, **kwargs) -> None`` into a Celery-ready
    ``async def wrapper(raw_id: str, **kwargs) -> None``.

    Handles, in order: parsing ``raw_id`` as a UUID (logging and returning on
    failure), opening a ``task_session()``, and — if ``loads`` is given —
    loading that model by the parsed id (logging and returning if the row
    does not exist). If ``loads`` is ``None``, ``obj`` is the parsed UUID
    itself rather than a loaded row.
    """
    id_field = f"{subject}_id"

    def decorator(func: AsyncBody) -> AsyncBody:
        @functools.wraps(func)
        async def wrapper(raw_id: str, **kwargs: Any) -> None:
            # Logged through the wrapped function's own module logger (not
            # this module's) so existing log-filtering by logger name keeps
            # working after the conversion.
            logger = logging.getLogger(func.__module__)

            try:
                parsed_uuid = uuid.UUID(raw_id)
            except ValueError:
                logger.error("%s: invalid %s %s", task_name, id_field, raw_id)
                return

            # Imported here, not at module level: tests patch
            # `app.database.task_session` to reuse the test's own
            # transactional session, and a module-level import would bind
            # the original function at import time, before any patch applies.
            from app.database import task_session

            async with task_session() as db:
                if loads is not None:
                    obj = await db.get(loads, parsed_uuid)
                    if obj is None:
                        logger.warning(
                            "%s: %s %s not found", task_name, subject, raw_id
                        )
                        return
                else:
                    obj = parsed_uuid

                await func(db, obj, **kwargs)

        return wrapper

    return decorator


def llm_task(
    *,
    task_name: str,
    subject: str,
    loads: Any | None = None,
    llm: LlmPolicy,
    feature: ai_use.Feature,
    skip_level: int = logging.WARNING,
    on_missing: Callable[[Any, Any], Awaitable[None]] | None = None,
) -> Callable[[AsyncBody], AsyncBody]:
    """Like ``task_body``, plus a deferred LLM-config resolver for the body.

    The wrapped function's signature becomes
    ``async def _body(db, obj, llm) -> None``, where ``llm`` is a
    zero-argument async callable the body invokes as ``llm_cfg = await
    llm()`` at whatever point it currently resolves the config (see the
    module docstring for why that point matters).

    When the config is unavailable, the resolver raises the private
    ``_LlmNotAvailable`` sentinel, which this decorator catches specifically
    (never via a bare ``except Exception``) and handles per ``llm``:

    - ``SKIP``: log at ``skip_level`` and return.
    - ``REQUIRE``: raise ``settings_service.LlmNotConfiguredError``.
    - ``RECORD_ON_ROW``: await ``on_missing(db, obj)`` and return. Requires
      ``on_missing`` — raises ``ValueError`` at decoration time otherwise.

    ``llm`` has no default on purpose. #287's finding was that one condition
    had grown eight behaviours because nobody had to state which one they
    meant; a decorator that handed out policy 3 to anyone who left the
    argument off would reintroduce exactly that, just one level up. Choosing
    is the point, so the choice is mandatory.
    """
    if llm is LlmPolicy.RECORD_ON_ROW and on_missing is None:
        raise ValueError(
            f"llm_task({task_name!r}): llm=LlmPolicy.RECORD_ON_ROW requires "
            "an on_missing callback"
        )

    def decorator(func: AsyncBody) -> AsyncBody:
        @functools.wraps(func)
        async def wrapper(raw_id: str, **kwargs: Any) -> None:
            logger = logging.getLogger(func.__module__)

            @functools.wraps(func)
            async def body(db: Any, obj: Any, **body_kwargs: Any) -> None:
                async def resolve_llm() -> Any:
                    from app.services import settings_service

                    campaign_id = _campaign_scope(subject, obj)
                    cfg = await settings_service.get_llm_config(
                        db, campaign_id=campaign_id
                    )
                    if cfg is None:
                        raise _LlmNotAvailable()
                    await ai_use.ask(db, campaign_id, feature, cfg)
                    return cfg

                try:
                    await func(db, obj, llm=resolve_llm, **body_kwargs)
                except policy.AddonRefused:
                    # Nobody waits for these; whoever pressed a button was
                    # told there. A policy that must be heard re-raises.
                    if llm is not LlmPolicy.SKIP:
                        raise
                    logger.info(
                        "%s: the add-on said no, skipping %s %s",
                        task_name,
                        subject,
                        raw_id,
                    )
                except _LlmNotAvailable:
                    if llm is LlmPolicy.REQUIRE:
                        from app.services import settings_service

                        raise settings_service.LlmNotConfiguredError(
                            f"{task_name}: LLM endpoint not configured. Set "
                            "it in Admin → AI models."
                        ) from None
                    if llm is LlmPolicy.RECORD_ON_ROW:
                        assert on_missing is not None  # enforced above
                        await on_missing(db, obj)
                        return
                    # SKIP
                    logger.log(
                        skip_level,
                        "%s: LLM not configured, skipping %s %s",
                        task_name,
                        subject,
                        raw_id,
                    )

            await task_body(task_name=task_name, subject=subject, loads=loads)(body)(
                raw_id, **kwargs
            )

        return wrapper

    return decorator
