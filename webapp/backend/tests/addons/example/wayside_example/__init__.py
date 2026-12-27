"""A small add-on for the tests, loaded the way a real one is."""

from pathlib import Path

from fastapi import APIRouter

from app.addons import Addon
from app.addons.api import Page, Pages
from app.version import ADDON_API_VERSION

router = APIRouter()


async def hear(event) -> None:
    """What happened. This one has no use for it."""


@router.get("/hello")
async def hello() -> dict:
    return {"hello": "from the add-on"}


def create() -> Addon:
    return Addon(
        api_version=ADDON_API_VERSION,
        on_event=hear,
        routers=[router],
        task_modules=["wayside_example.jobs"],
        beat_schedule={"addon.tick": {"task": "addon.tick", "schedule": 3600.0}},
        migrations=Path(__file__).parent / "migrations",
        pages=Pages(
            folder=Path(__file__).parent / "ui",
            style="index.css",
            items=[
                Page(slot="account", path="things", label="Your things"),
                Page(slot="admin", path="all-things", label="Everyone’s things"),
            ],
        ),
    )


def wrong_version() -> Addon:
    return Addon(api_version=ADDON_API_VERSION + 1)


def misnamed_schedule() -> Addon:
    return Addon(
        api_version=ADDON_API_VERSION,
        beat_schedule={"addon.tick": {"task": "app.tick", "schedule": 60.0}},
    )


def no_script() -> Addon:
    pages = Pages(folder=Path(__file__).parent, items=[])
    return Addon(api_version=ADDON_API_VERSION, pages=pages)


def misnamed_job() -> Addon:
    return Addon(
        api_version=ADDON_API_VERSION, task_modules=["wayside_example.misnamed"]
    )


def crashes() -> Addon:
    raise KeyError("no key")


def not_an_addon() -> dict:
    return {}
