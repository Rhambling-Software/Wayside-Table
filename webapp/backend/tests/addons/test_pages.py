"""What an add-on adds to the app's menus (#1143, step 5)."""

import pytest

from app.addons import Addon, loader
from app.addons.api import Page, Pages
from app.version import ADDON_API_VERSION

THINGS = Page(slot="account", path="things", label="Your things")
ALL = Page(slot="admin", path="all-things", label="Everyone’s things")


@pytest.fixture
def folder(tmp_path):
    (tmp_path / "index.js").write_text("export function mount() {}")
    (tmp_path / "index.css").write_text("p {}")
    return tmp_path


@pytest.fixture
def addon(monkeypatch, folder):
    pages = Pages(folder=folder, items=[THINGS, ALL], style="index.css")
    addon = Addon(api_version=ADDON_API_VERSION, pages=pages)
    monkeypatch.setattr("app.routers.addon.current", lambda: addon)
    return addon


NOTHING = {"pages": [], "script": None, "style": None, "notices": False}


async def test_a_server_without_an_add_on_has_no_pages(admin_client):
    assert (await admin_client.get("/api/addon")).json() == NOTHING


async def test_each_person_sees_their_own(addon, admin_client):
    answer = (await admin_client.get("/api/addon")).json()
    assert [page["path"] for page in answer["pages"]] == ["things", "all-things"]
    assert answer["script"].startswith("/api/addon/ui/index.js?v=")
    assert answer["style"].startswith("/api/addon/ui/index.css?v=")


async def test_an_admin_page_is_an_administrators(addon, player_client):
    answer = (await player_client.get("/api/addon")).json()
    assert answer["pages"] == [
        {"slot": "account", "path": "things", "label": "Your things"}
    ]


async def test_nobody_signed_out_is_told(addon, anon_client):
    assert (await anon_client.get("/api/addon")).status_code == 401


async def test_nothing_to_show_loads_no_script(monkeypatch, folder, player_client):
    only = Addon(ADDON_API_VERSION, pages=Pages(folder=folder, items=[ALL]))
    monkeypatch.setattr("app.routers.addon.current", lambda: only)
    assert (await player_client.get("/api/addon")).json() == NOTHING


@pytest.mark.parametrize(
    ("items", "says"),
    [
        ([Page("menu", "a", "A")], "isn't a place"),
        ([Page("account", "a/b", "A")], "isn't a path"),
        ([Page("account", "../a", "A")], "isn't a path"),
        ([Page("account", "", "A")], "isn't a path"),
        ([THINGS, Page("admin", "things", "A")], "two pages"),
        ([Page("account", "a", " ")], "no label"),
    ],
)
def test_pages_that_cant_be_used_stop_the_server(folder, items, says):
    pages = Pages(folder=folder, items=items)
    with pytest.raises(loader.AddonError, match=says):
        loader._check("example", Addon(ADDON_API_VERSION, pages=pages))
