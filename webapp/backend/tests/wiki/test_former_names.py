"""A renamed page can keep its old name as a *former name* (#1377, slice 1).

An alias is another name for the same thing and is linked, searched and
offered. A former name is the old name of a thing that changed its name: it
matters to the story, so the model and the speech recogniser know it, but a
reader never finds the page by it unless a GM said they may (no audience is
the GMs' only), and nothing writes it into the text.

Every name here is invented for these tests.
"""

from __future__ import annotations

import io
import json
import uuid
import zipfile

from httpx import AsyncClient
from sqlalchemy import inspect as sa_inspect, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.campaign import Campaign
from app.models.lore_entry import (
    ALIAS_KIND,
    FORMER_KIND,
    LoreEntry,
    LoreEntryAlias,
    LoreType,
)
from app.models.user import User
from app.services import lore_service, pronoun_context, wiki_links
from app.services.vocabulary_service import campaign_vocabulary
from tests.import_answer import import_answer
from tests.test_campaigns import _export_zip


async def _page(
    db: AsyncSession, campaign: Campaign, gm_user: User, title: str = "Wren Halloway"
) -> LoreEntry:
    entry = LoreEntry(
        campaign_id=campaign.id,
        entry_type=LoreType.npc,
        title=title,
        body="A ferry pilot on the drowned coast.",
        created_by=gm_user.id,
    )
    db.add(entry)
    await db.flush()
    return entry


async def _aliases(db: AsyncSession, entry: LoreEntry) -> list[LoreEntryAlias]:
    # The id first: after expire_all, reading it would be a load outside await.
    entry_id = sa_inspect(entry).identity[0]
    db.expire_all()
    return list(
        (
            await db.execute(
                select(LoreEntryAlias)
                .where(LoreEntryAlias.lore_entry_id == entry_id)
                .order_by(LoreEntryAlias.alias)
            )
        )
        .scalars()
        .all()
    )


async def _former(
    db: AsyncSession, entry: LoreEntry, name: str, audience: dict | None = None
) -> LoreEntryAlias:
    row = LoreEntryAlias(
        lore_entry_id=entry.id, alias=name, kind=FORMER_KIND, audience=audience
    )
    db.add(row)
    await db.flush()
    return row


def _as(db: AsyncSession, user: User, client: AsyncClient) -> AsyncClient:
    """One client, signed in as *user* from here on. Two client fixtures in one
    test would share the last one's sign-in, so the switch is explicit."""
    from app.main import app
    from tests.conftest import _build_overrides

    app.dependency_overrides.update(_build_overrides(db, auth_user=user))
    return client


def _url(campaign: Campaign, entry: LoreEntry) -> str:
    entry_id = sa_inspect(entry).identity[0]
    campaign_id = sa_inspect(campaign).identity[0]
    return f"/api/campaigns/{campaign_id}/lore/{entry_id}"


# ── The rename ───────────────────────────────────────────────────────────────


async def test_a_rename_as_a_former_name_keeps_it_as_one(
    db: AsyncSession, campaign: Campaign, gm_user: User
):
    entry = await _page(db, campaign, gm_user)
    await lore_service.update_lore_entry(
        db, entry, {"title": "Wren Vale"}, rename_kind="former"
    )
    rows = await _aliases(db, entry)
    assert [(r.alias, r.kind, r.audience) for r in rows] == [
        ("Wren Halloway", FORMER_KIND, None)
    ]


async def test_a_rename_as_an_alias_or_by_default_keeps_an_alias(
    db: AsyncSession, campaign: Campaign, gm_user: User
):
    first = await _page(db, campaign, gm_user)
    await lore_service.update_lore_entry(
        db, first, {"title": "Wren Vale"}, rename_kind="alias"
    )
    second = await _page(db, campaign, gm_user, "Ilse Marrow")
    await lore_service.update_lore_entry(db, second, {"title": "Ilse Quill"})
    assert [r.kind for r in await _aliases(db, first)] == [ALIAS_KIND]
    assert [r.kind for r in await _aliases(db, second)] == [ALIAS_KIND]


async def test_a_rename_that_drops_the_old_name_keeps_nothing(
    db: AsyncSession, campaign: Campaign, gm_user: User
):
    first = await _page(db, campaign, gm_user)
    await lore_service.update_lore_entry(
        db, first, {"title": "Wren Vale"}, rename_kind="none"
    )
    second = await _page(db, campaign, gm_user, "Ilse Marrow")
    await lore_service.update_lore_entry(
        db, second, {"title": "Ilse Quill"}, keep_old_title=False
    )
    assert await _aliases(db, first) == []
    assert await _aliases(db, second) == []


async def test_renaming_back_to_an_old_name_removes_that_row(
    db: AsyncSession, campaign: Campaign, gm_user: User
):
    entry = await _page(db, campaign, gm_user)
    await lore_service.update_lore_entry(
        db, entry, {"title": "Wren Vale"}, rename_kind="former"
    )
    await lore_service.update_lore_entry(
        db, entry, {"title": "wren halloway"}, rename_kind="none"
    )
    assert await _aliases(db, entry) == []


async def test_a_rename_never_turns_a_former_name_back_into_an_alias(
    db: AsyncSession, campaign: Campaign, gm_user: User
):
    """Only the GM's route on the name itself publishes a former name: a
    rename asking for an alias leaves a matching former name as it is."""
    entry = await _page(db, campaign, gm_user)
    await _former(db, entry, "Wren Halloway", audience={"kind": "party"})
    await db.refresh(entry)
    await lore_service.update_lore_entry(
        db, entry, {"title": "Wren Vale"}, rename_kind="alias"
    )
    rows = await _aliases(db, entry)
    assert [(r.alias, r.kind, r.audience) for r in rows] == [
        ("Wren Halloway", FORMER_KIND, {"kind": "party"})
    ]


async def test_a_title_with_wildcards_matches_only_itself(
    db: AsyncSession, campaign: Campaign, gm_user: User
):
    entry = await _page(db, campaign, gm_user, "Wren_Halloway")
    await lore_service.update_lore_entry(
        db, entry, {"title": "Wren Vale"}, rename_kind="former"
    )
    await db.refresh(entry)
    await lore_service.update_lore_entry(
        db, entry, {"title": "Wren% Quill"}, rename_kind="alias"
    )
    kinds = {r.alias: r.kind for r in await _aliases(db, entry)}
    assert kinds == {"Wren_Halloway": FORMER_KIND, "Wren Vale": ALIAS_KIND}


async def test_a_second_rename_turns_an_old_alias_into_a_former_name(
    db: AsyncSession, campaign: Campaign, gm_user: User
):
    entry = await _page(db, campaign, gm_user)
    await lore_service.update_lore_entry(db, entry, {"title": "Wren Vale"})
    await lore_service.update_lore_entry(db, entry, {"title": "Wren Halloway"})
    # Back to the first name: Wren Vale is now the old one, as a former name.
    await lore_service.update_lore_entry(
        db, entry, {"title": "Wren Vale"}, rename_kind="former"
    )
    rows = await _aliases(db, entry)
    assert [(r.alias, r.kind) for r in rows] == [("Wren Halloway", FORMER_KIND)]


async def test_the_patch_route_takes_rename_kind(
    gm_client: AsyncClient, db: AsyncSession, campaign: Campaign, gm_user: User
):
    entry = await _page(db, campaign, gm_user)
    resp = await gm_client.patch(
        _url(campaign, entry),
        json={"title": "Wren Vale", "rename_kind": "former"},
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["aliases"] == []
    assert [f["name"] for f in body["former_names"]] == ["Wren Halloway"]
    assert body["former_names"][0]["audience"] is None

    bad = await gm_client.patch(
        _url(campaign, entry), json={"title": "X Y", "rename_kind": "gone"}
    )
    assert bad.status_code == 422


# ── Who sees a former name ───────────────────────────────────────────────────


async def test_a_former_name_is_shown_to_a_gm_and_not_to_a_player(
    gm_client: AsyncClient,
    db: AsyncSession,
    campaign_with_player: Campaign,
    gm_user: User,
    player_user: User,
):
    entry = await _page(db, campaign_with_player, gm_user, "Wren Vale")
    await _former(db, entry, "Wren Halloway")
    db.add(LoreEntryAlias(lore_entry_id=entry.id, alias="The Ferryman"))
    await db.flush()
    await db.commit()

    gm = (
        await _as(db, gm_user, gm_client).get(_url(campaign_with_player, entry))
    ).json()["entry"]
    assert [f["name"] for f in gm["former_names"]] == ["Wren Halloway"]
    assert "audience" in gm["former_names"][0]
    assert [a["alias"] for a in gm["aliases"]] == ["The Ferryman"]

    player = (
        await _as(db, player_user, gm_client).get(_url(campaign_with_player, entry))
    ).json()["entry"]
    assert player["former_names"] == []
    assert [a["alias"] for a in player["aliases"]] == ["The Ferryman"]


async def test_a_widened_audience_shows_the_name_to_that_player(
    gm_client: AsyncClient,
    db: AsyncSession,
    campaign_with_player: Campaign,
    gm_user: User,
    player_user: User,
):
    entry = await _page(db, campaign_with_player, gm_user, "Wren Vale")
    row = await _former(db, entry, "Wren Halloway")
    await db.commit()

    audience = {"kind": "chosen", "people": [{"user_id": str(player_user.id)}]}
    resp = await _as(db, gm_user, gm_client).patch(
        f"{_url(campaign_with_player, entry)}/aliases/{row.id}",
        json={"audience": audience},
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["audience"]["kind"] == "chosen"

    player = (
        await _as(db, player_user, gm_client).get(_url(campaign_with_player, entry))
    ).json()["entry"]
    assert [f["name"] for f in player["former_names"]] == ["Wren Halloway"]
    # The audience itself is for GMs.
    assert "audience" not in player["former_names"][0]

    # Back to the GMs only.
    resp = await _as(db, gm_user, gm_client).patch(
        f"{_url(campaign_with_player, entry)}/aliases/{row.id}",
        json={"audience": None},
    )
    assert resp.status_code == 200
    player = (
        await _as(db, player_user, gm_client).get(_url(campaign_with_player, entry))
    ).json()["entry"]
    assert player["former_names"] == []


async def test_the_alias_routes_are_the_gms_and_scoped_to_the_page(
    gm_client: AsyncClient,
    db: AsyncSession,
    campaign_with_player: Campaign,
    gm_user: User,
    player_user: User,
):
    entry = await _page(db, campaign_with_player, gm_user, "Wren Vale")
    other = await _page(db, campaign_with_player, gm_user, "Ilse Quill")
    row = await _former(db, entry, "Wren Halloway")
    await db.commit()
    base = _url(campaign_with_player, entry)

    assert (
        await _as(db, player_user, gm_client).patch(
            f"{base}/aliases/{row.id}", json={"audience": None}
        )
    ).status_code == 403
    assert (
        await _as(db, player_user, gm_client).delete(f"{base}/aliases/{row.id}")
    ).status_code == 403

    wrong = _url(campaign_with_player, other)
    assert (
        await _as(db, gm_user, gm_client).patch(
            f"{wrong}/aliases/{row.id}", json={"audience": None}
        )
    ).status_code == 404
    assert (
        await _as(db, gm_user, gm_client).delete(f"{wrong}/aliases/{row.id}")
    ).status_code == 404
    missing = uuid.uuid4()
    assert (
        await _as(db, gm_user, gm_client).delete(f"{base}/aliases/{missing}")
    ).status_code == 404

    # An alias can be made a former name, and dropped.
    resp = await _as(db, gm_user, gm_client).patch(
        f"{base}/aliases/{row.id}", json={"kind": "alias"}
    )
    assert resp.status_code == 200
    assert resp.json()["kind"] == "alias" and resp.json()["audience"] is None
    assert (
        await _as(db, gm_user, gm_client).delete(f"{base}/aliases/{row.id}")
    ).status_code == 204
    assert await _aliases(db, entry) == []


# ── What reads other names ───────────────────────────────────────────────────


async def test_a_former_name_is_never_linked(
    db: AsyncSession, campaign: Campaign, gm_user: User
):
    entry = await _page(db, campaign, gm_user, "Wren Vale")
    await _former(db, entry, "Wren Halloway")
    db.add(LoreEntryAlias(lore_entry_id=entry.id, alias="The Ferryman"))
    await db.flush()

    names = await wiki_links.load_names(db, campaign.id)
    assert wiki_links.key("The Ferryman") in names.others
    assert wiki_links.key("Wren Halloway") not in names.others
    assert wiki_links.key("Wren Halloway") not in names.titles


async def test_the_wiki_list_finds_a_former_name_for_a_gm_only(
    gm_client: AsyncClient,
    db: AsyncSession,
    campaign_with_player: Campaign,
    gm_user: User,
    player_user: User,
):
    entry = await _page(db, campaign_with_player, gm_user, "Wren Vale")
    row = await _former(db, entry, "Halloway of the Reach")
    await db.commit()
    url = f"/api/campaigns/{campaign_with_player.id}/lore"

    found = (
        await _as(db, gm_user, gm_client).get(
            url, params={"search": "Halloway of the Reach"}
        )
    ).json()
    assert [e["id"] for e in found] == [str(entry.id)]
    found = (
        await _as(db, player_user, gm_client).get(
            url, params={"search": "Halloway of the Reach"}
        )
    ).json()
    assert found == []

    row.audience = {"kind": "chosen", "people": [{"user_id": str(player_user.id)}]}
    await db.commit()
    found = (
        await _as(db, player_user, gm_client).get(
            url, params={"search": "Halloway of the Reach"}
        )
    ).json()
    assert [e["id"] for e in found] == [str(entry.id)]


async def test_campaign_search_finds_a_former_name_for_a_gm_only(
    gm_client: AsyncClient,
    db: AsyncSession,
    campaign_with_player: Campaign,
    gm_user: User,
    player_user: User,
):
    entry = await _page(db, campaign_with_player, gm_user, "Wren Vale")
    await _former(db, entry, "Halloway of the Reach")
    await db.commit()
    url = f"/api/campaigns/{campaign_with_player.id}/search-all"
    params = {"q": "Halloway of the Reach", "kinds": "wiki"}

    gm = (await _as(db, gm_user, gm_client).get(url, params=params)).json()
    assert "Wren Vale" in str(gm)
    player = (await _as(db, player_user, gm_client).get(url, params=params)).json()
    assert "Wren Vale" not in str(player)


async def test_the_speech_vocabulary_still_knows_a_former_name(
    db: AsyncSession, campaign: Campaign, gm_user: User
):
    entry = await _page(db, campaign, gm_user, "Wren Vale")
    await _former(db, entry, "Wren Halloway")
    terms = await campaign_vocabulary(db, campaign.id, limit=50)
    assert "Wren Halloway" in terms


async def test_the_model_is_told_a_pages_former_name_when_the_text_says_it(
    db: AsyncSession, campaign: Campaign, gm_user: User
):
    entry = await _page(db, campaign, gm_user, "Wren Vale")
    await _former(db, entry, "Wren Halloway")  # the GMs' only name

    said = "[00:00:10] GM: Wren Halloway waves from the ferry."
    block = await pronoun_context.notes(
        db, campaign.id, players=False, characters=False, world_text=said
    )
    assert pronoun_context.FORMER_HEADING in block
    assert (
        "Wren Vale was formerly called Wren Halloway: write Wren Vale, "
        "except inside a direct quote." in block
    )
    # No pronouns were given, so there is no pronoun block around it.
    assert pronoun_context.HEADING not in block

    by_title = "[00:00:10] GM: Wren Vale waves from the ferry."
    block = await pronoun_context.notes(
        db, campaign.id, players=False, characters=False, world_text=by_title
    )
    assert "was formerly called Wren Halloway" in block

    other = "[00:00:10] GM: The harbourmaster shrugs."
    assert (
        await pronoun_context.notes(
            db, campaign.id, players=False, characters=False, world_text=other
        )
        == ""
    )


# ── Export and import ────────────────────────────────────────────────────────


async def test_export_and_import_keep_kind_and_audience(
    gm_client: AsyncClient,
    db: AsyncSession,
    campaign: Campaign,
    gm_user: User,
):
    entry = await _page(db, campaign, gm_user, "Wren Vale")
    audience = {"kind": "gm"}
    await _former(db, entry, "Wren Halloway", audience)
    db.add(LoreEntryAlias(lore_entry_id=entry.id, alias="The Ferryman"))
    await db.flush()

    content = await _export_zip(gm_client, campaign)
    archive = zipfile.ZipFile(io.BytesIO(content))
    data = json.loads(archive.read("data.json"))
    exported = {
        a["alias"]: a for page in data["lore_entries"] for a in page.get("aliases", [])
    }
    assert exported["Wren Halloway"]["kind"] == FORMER_KIND
    assert exported["Wren Halloway"]["audience"] == audience
    assert exported["The Ferryman"]["kind"] == ALIAS_KIND
    # The markdown page lists only the alias.
    markdown = "\n".join(
        archive.read(n).decode()
        for n in archive.namelist()
        if n.startswith("wiki/") and n.endswith(".md")
    )
    assert "**Also known as:** The Ferryman" in markdown
    assert "Wren Halloway" not in markdown

    resp = import_answer(
        await gm_client.post(
            "/api/campaigns/import",
            files={"file": ("export.zip", content, "application/zip")},
        )
    )
    assert resp.status_code == 201, resp.text
    imported = await db.scalar(
        select(LoreEntry).where(
            LoreEntry.campaign_id == resp.json()["id"], LoreEntry.title == "Wren Vale"
        )
    )
    rows = {r.alias: r for r in await _aliases(db, imported)}
    assert rows["Wren Halloway"].kind == FORMER_KIND
    assert rows["Wren Halloway"].audience == audience
    assert rows["The Ferryman"].kind == ALIAS_KIND
    assert rows["The Ferryman"].audience is None


def test_an_old_export_with_no_kind_or_audience_reads_as_an_alias_with_none():
    from app.services import import_service

    assert import_service._alias_audience(None) is None
    assert import_service._alias_audience({"kind": "nonsense"}) is None
    assert import_service._alias_audience({"kind": "gm"}) == {"kind": "gm"}
