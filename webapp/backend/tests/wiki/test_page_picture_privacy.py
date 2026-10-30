"""A page's picture is as private as the page (#894).

Before #894 every page picture was written to the public media store and
served by nginx's ``/media/`` to anyone with its URL, whatever the page's
audience. Now it is stored under ``private/`` and served only through
``GET /lore/{id}/image``, which checks the reader on every request; a legacy
public picture is served where it is and moved into the private store by a
daily sweep (a GET never writes, #1206), and its old address serves nothing.
"""

from __future__ import annotations

import pytest

from app.services import image_service


def _url(world, path: str = "") -> str:
    return f"/api/campaigns/{world.campaign.id}{path}"


@pytest.fixture
def png(media_root, tiny_png_bytes) -> bytes:
    return tiny_png_bytes


async def _upload(api, world, entry_id, png):
    response = await api(
        "dana",
        "POST",
        _url(world, f"/lore/{entry_id}/image"),
        files={"file": ("bell.png", png, "image/png")},
    )
    assert response.status_code == 200, response.text
    return response.json()["image_url"]


async def test_a_picture_is_stored_privately_and_named_by_its_route(
    api, world, png, media_root
):
    url = await _upload(api, world, world.secret_quest.id, png)

    assert url.startswith(_url(world, f"/lore/{world.secret_quest.id}/image?v="))
    private = media_root / "private" / "campaigns" / str(world.campaign.id) / "lore"
    assert any((private / str(world.secret_quest.id)).iterdir())
    public = media_root / "campaigns"
    assert not public.exists() or not any(public.rglob("*.png"))


async def test_a_gm_only_pages_picture_is_a_404_to_a_player(api, world, png):
    await _upload(api, world, world.secret_quest.id, png)
    path = _url(world, f"/lore/{world.secret_quest.id}/image")

    gm = await api("dana", "GET", path)
    assert gm.status_code == 200
    assert gm.headers["x-accel-redirect"].startswith("/internal-files/campaigns/")
    assert gm.headers["cache-control"] == "private, no-store"

    assert (await api("priya", "GET", path)).status_code == 404
    assert (await api("kit", "GET", path)).status_code in (403, 404)


async def test_a_table_pages_picture_is_served_to_its_readers(api, world, png):
    await _upload(api, world, world.article.id, png)
    response = await api("priya", "GET", _url(world, f"/lore/{world.article.id}/image"))

    assert response.status_code == 200
    assert response.headers["cache-control"] == "private, max-age=3600"


async def test_a_page_with_no_picture_is_a_404(api, world, media_root):
    response = await api("dana", "GET", _url(world, f"/lore/{world.article.id}/image"))
    assert response.status_code == 404


async def test_a_legacy_public_picture_is_served_in_place_and_moved_by_the_sweep(
    api, world, db, png, media_root, same_task_session
):
    """A GET only reads (#1206): the picture is served where it is, nothing is
    moved or rewritten; the daily sweep does that, and is safe to repeat."""
    from app.tasks.reminder_tasks import _sweep_legacy_lore_images_async

    entry = world.secret_quest
    legacy_dir = (
        media_root / "campaigns" / str(world.campaign.id) / "lore" / str(entry.id)
    )
    legacy_dir.mkdir(parents=True)
    (legacy_dir / "image.png").write_bytes(png)
    legacy_url = f"/media/campaigns/{world.campaign.id}/lore/{entry.id}/image.png"
    entry.image_url = legacy_url
    await db.commit()
    private = (
        media_root
        / "private"
        / "campaigns"
        / str(world.campaign.id)
        / "lore"
        / str(entry.id)
    )

    # Read, the page already names the route rather than the dead address.
    page = await api("dana", "GET", _url(world, f"/lore/{entry.id}"))
    assert page.json()["entry"]["image_url"] == _url(
        world, f"/lore/{entry.id}/image?v=1"
    )

    # A player still can't have it, legacy or not.
    assert (
        await api("priya", "GET", _url(world, f"/lore/{entry.id}/image"))
    ).status_code == 404

    served = await api("dana", "GET", _url(world, f"/lore/{entry.id}/image"))
    assert served.status_code == 200
    assert served.content == png
    # The GET moved nothing and rewrote nothing.
    assert (legacy_dir / "image.png").is_file()
    assert not private.exists()
    await db.refresh(entry)
    assert entry.image_url == legacy_url

    # The sweep moves it and rewrites the address.
    assert await _sweep_legacy_lore_images_async() == {"moved": 1, "rewritten": 1}
    assert not (legacy_dir / "image.png").exists()
    assert (private / "image.png").is_file()
    await db.refresh(entry)
    assert entry.image_url == _url(world, f"/lore/{entry.id}/image?v=1")

    # Idempotent, and still served (now through the private store).
    assert await _sweep_legacy_lore_images_async() == {"moved": 0, "rewritten": 0}
    served = await api("dana", "GET", _url(world, f"/lore/{entry.id}/image"))
    assert served.status_code == 200
    assert served.headers["X-Accel-Redirect"].endswith(f"{entry.id}/image.png")


async def test_removing_a_picture_removes_a_legacy_copy_too(
    api, world, db, png, media_root
):
    entry = world.article
    legacy_dir = (
        media_root / "campaigns" / str(world.campaign.id) / "lore" / str(entry.id)
    )
    legacy_dir.mkdir(parents=True)
    (legacy_dir / "image.png").write_bytes(png)

    image_service.delete_image(world.campaign.id, entry.id)

    assert not legacy_dir.exists()


def test_a_web_address_a_gm_typed_is_left_alone():
    import uuid

    url = "https://example.com/bell.png"
    assert image_service.present_image_url(url, uuid.uuid4(), uuid.uuid4()) == url


async def test_the_backends_own_media_mount_refuses_private_and_legacy(tmp_path):
    """The backend serves the media volume itself where nginx isn't in front
    of it (the dev stack). It must refuse what nginx refuses, and still
    serve what is truly public."""
    import httpx
    from starlette.applications import Starlette
    from starlette.routing import Mount

    from app.main import _PublicMedia

    (tmp_path / "private").mkdir()
    (tmp_path / "private" / "handout.pdf").write_bytes(b"%PDF-1.4 secret")
    (tmp_path / "campaigns").mkdir()
    (tmp_path / "campaigns" / "old.png").write_bytes(b"x")
    (tmp_path / "fine.txt").write_bytes(b"public")
    app = Starlette(routes=[Mount("/media", _PublicMedia(directory=str(tmp_path)))])

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://t") as client:
        assert (await client.get("/media/fine.txt")).status_code == 200
        assert (await client.get("/media/private/handout.pdf")).status_code == 404
        assert (await client.get("/media/campaigns/old.png")).status_code == 404
        assert (await client.get("/media/x/../private/handout.pdf")).status_code == 404
