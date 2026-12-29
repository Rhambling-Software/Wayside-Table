"""Find, check and hold the add-on this server names.

``QB_ADDON`` names it. A server that names one and can't load it doesn't start:
it must never run without the add-on's checks by accident. An installed add-on
that isn't named is ignored.
"""

from __future__ import annotations

import importlib
import logging
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from functools import lru_cache
from importlib.metadata import entry_points
from pathlib import Path
from typing import TYPE_CHECKING, Any

from app.config import settings
from app.addons.pages import Pages
from app.version import ADDON_API_VERSION

if TYPE_CHECKING:
    from celery import Celery
    from fastapi import APIRouter, FastAPI

    from app.addons.events import Listener
    from app.addons.notices import Notices
    from app.addons.policy import Policy
    from app.addons.storage import StorageLimit

logger = logging.getLogger(__name__)

#: The entry point group an add-on's package declares itself in.
GROUP = "wayside_table.addon"
#: Where its routes go, and how the names of its jobs start.
ROUTE_PREFIX = "/api/addon"
JOB_PREFIX = "addon."


class AddonError(RuntimeError):
    """The named add-on can't be used. The message is for whoever runs the server."""


@dataclass(frozen=True)
class Addon:
    """What an add-on's entry point returns when it is called."""

    #: The ``ADDON_API_VERSION`` it was written for.
    api_version: int
    #: Answers what the app asks (``app.addons.policy``). None: always yes.
    policy: Policy | None = None
    #: Told what happened (``app.addons.events``), in order, by a job.
    on_event: Listener | None = None
    #: Mounted under ``/api/addon``. Each route does its own sign-in check, with
    #: the app's dependencies.
    routers: Sequence[APIRouter] = ()
    #: Modules that define Celery tasks, and when Beat runs them. The names of
    #: both start with ``addon.``.
    task_modules: Sequence[str] = ()
    beat_schedule: Mapping[str, Mapping[str, Any]] = field(default_factory=dict)
    #: A folder with a ``versions`` folder of Alembic revisions. No ``env.py``:
    #: the app runs them (``app.addons.migrate``).
    migrations: Path | None = None
    #: What it adds to the account menu and to Admin (``app.addons.pages``).
    pages: Pages | None = None
    #: What it says on the app's own pages (``app.addons.notices``).
    notices: Notices | None = None
    #: How many bytes of files a campaign can store (``app.addons.storage``).
    storage_limit: StorageLimit | None = None


@lru_cache(maxsize=1)
def current() -> Addon | None:
    """The add-on in use, or None. Raises :class:`AddonError` if one is named
    and can't be used."""
    name = settings.addon.strip()
    if not name:
        return None
    addon = _load(name)
    _check(name, addon)
    logger.info("Add-on in use: %s", name)
    return addon


def _load(name: str) -> Addon:
    found = list(entry_points(group=GROUP, name=name))
    if not found:
        raise AddonError(
            f"QB_ADDON is {name!r}, and no installed package has that name."
        )
    if len(found) > 1:
        raise AddonError(
            f"QB_ADDON is {name!r}, and more than one package has that name."
        )
    try:
        addon = found[0].load()()
    except Exception as exc:
        raise AddonError(f"The add-on {name!r} failed to load: {exc!r}") from exc
    if not isinstance(addon, Addon):
        raise AddonError(f"The add-on {name!r} didn't return an app.addons.Addon.")
    return addon


def _check(name: str, addon: Addon) -> None:
    if addon.api_version != ADDON_API_VERSION:
        raise AddonError(
            f"The add-on {name!r} is for add-on version {addon.api_version}, and "
            f"this server has version {ADDON_API_VERSION}. Install the release of "
            "the add-on made for this version of Wayside Table."
        )
    for key, entry in addon.beat_schedule.items():
        if not key.startswith(JOB_PREFIX) or not str(entry.get("task", "")).startswith(
            JOB_PREFIX
        ):
            raise AddonError(
                f"The add-on {name!r} schedules {key!r}. The names of its schedules "
                f"and jobs must start with {JOB_PREFIX!r}."
            )
    if addon.migrations is not None and not (addon.migrations / "versions").is_dir():
        raise AddonError(
            f"The add-on {name!r} has no migrations in {addon.migrations / 'versions'}."
        )
    wrong = addon.pages.wrong() if addon.pages is not None else None
    if wrong:
        raise AddonError(f"The add-on {name!r} has pages that can't be used: {wrong}")


def add_routes(app: FastAPI) -> None:
    from app.addons import events, policy  # noqa: F401 - events listens to the models
    from app.routers import addon as addon_router

    app.add_exception_handler(policy.AddonRefused, policy.refused_handler)
    app.add_exception_handler(policy.AddonUnavailable, policy.unavailable_handler)
    addon = current()
    app.include_router(addon_router.router, prefix=ROUTE_PREFIX, tags=["addon"])
    if addon and addon.pages:
        app.mount(f"{ROUTE_PREFIX}/ui", addon.pages.files(), name="addon-ui")
    for router in addon.routers if addon else ():
        app.include_router(router, prefix=ROUTE_PREFIX, tags=["addon"])


def add_jobs(celery_app: Celery) -> None:
    """Import the add-on's jobs now, so one that is broken or misnamed stops the
    worker, and add its schedule."""
    from app.addons import events  # noqa: F401 - it listens to the models

    addon = current()
    if addon is None:
        return
    for module in addon.task_modules:
        try:
            importlib.import_module(module)
        except Exception as exc:
            raise AddonError(
                f"The add-on's jobs in {module!r} failed to load: {exc!r}"
            ) from exc
    modules = set(addon.task_modules)
    for task_name, task in celery_app.tasks.items():
        if task.__module__ in modules and not task_name.startswith(JOB_PREFIX):
            raise AddonError(
                f"The add-on's job {task_name!r} must have a name that starts with "
                f"{JOB_PREFIX!r}."
            )
    if addon.on_event is not None:
        from app.tasks import addon_tasks

        celery_app.conf.beat_schedule["deliver-addon-events"] = {
            "task": addon_tasks.DELIVER,
            "schedule": addon_tasks.EVERY_SECONDS,
        }
    celery_app.conf.beat_schedule.update(
        {key: dict(entry) for key, entry in addon.beat_schedule.items()}
    )
