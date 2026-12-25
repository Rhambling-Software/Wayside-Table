"""What a player finds in a page's History (#1644, D409).

GMs keep every version. A player's History starts where the page was last
shared with them, whoever asks and by whichever route.
"""

from __future__ import annotations

import pytest
from sqlalchemy import select, update

from app.models.campaign_character import CampaignCharacter
from app.models.lore_entry import LoreType
from app.models.lore_entry_version import LoreEntryVersion
from app.services import lore_service

SECRET = "The abbot is the thief."
OPEN = "The abbot is a kindly man."

GM = {"kind": "gm"}
TABLE = {"kind": "table"}


def _lore(world, path=""):
    return f"/api/campaigns/{world.campaign.id}/lore/{path}"


@pytest.fixture
async def page(api, world, db):
    """A page of text only the GMs can read yet, open to any player's edits
    once it is shared."""
    await api(
        "dana",
        "PATCH",
        f"/api/campaigns/{world.campaign.id}/wiki/settings",
        json={"edit_mode": "everyone"},
    )
    made = await api(
        "dana",
        "POST",
        _lore(world).rstrip("/"),
        json={
            "entry_type": "npc",
            "title": "Abbot Corvane",
            "body": SECRET,
            "audience": GM,
        },
    )
    assert made.status_code == 201, made.text
    return made.json()["id"]


async def _save(api, world, page, **fields):
    saved = await api("dana", "PATCH", _lore(world, page), json=fields)
    assert saved.status_code == 200, saved.text


async def _history(api, world, page, who):
    response = await api(who, "GET", _lore(world, f"{page}/versions"))
    assert response.status_code == 200, response.text
    return response.json()


async def _recent(api, world, who):
    response = await api(who, "GET", f"/api/campaigns/{world.campaign.id}/wiki/recent")
    # Sorted: one transaction gives every event of a test the same time.
    return sorted(
        i["kind"] for i in response.json()["items"] if "Corvane" in i["title"]
    )


async def test_a_shared_page_starts_a_players_history(api, world, page):
    await _save(api, world, page, body="Not written yet.")
    await _save(api, world, page, body=OPEN)
    await _save(api, world, page, audience=TABLE)
    assert await _history(api, world, page, "ade") == []

    await _save(api, world, page, body="The abbot has gone.")
    assert [v["body"] for v in await _history(api, world, page, "ade")] == [OPEN]
    assert [v["body"] for v in await _history(api, world, page, "dana")] == [
        OPEN,
        "Not written yet.",
        SECRET,
    ]


async def test_text_changed_and_shared_in_one_save(api, world, page):
    """The version that save keeps is the page as it was, for whom it was."""
    await _save(api, world, page, body=OPEN, audience=TABLE)
    assert await _history(api, world, page, "ade") == []
    assert [v["body"] for v in await _history(api, world, page, "dana")] == [SECRET]


async def test_shared_with_some_players(api, world, page):
    ade = {"kind": "chosen", "people": [{"user_id": str(world.id("ade"))}]}
    await _save(api, world, page, body="For Ade.", audience=ade)
    await _save(api, world, page, body=OPEN, audience=TABLE)
    assert [v["body"] for v in await _history(api, world, page, "ade")] == ["For Ade."]
    assert await _history(api, world, page, "marcus") == []


async def test_hidden_and_shared_again(api, world, page):
    await _save(api, world, page, body=OPEN, audience=TABLE)
    await _save(api, world, page, body=SECRET, audience=GM)
    await _save(api, world, page, body="He left.", audience=TABLE)
    assert await _history(api, world, page, "ade") == []


async def test_changes_made_while_hidden_are_not_news(api, world, page):
    await _save(api, world, page, body=OPEN)
    await _save(api, world, page, audience=TABLE)
    assert await _recent(api, world, "ade") == ["created", "revealed"]
    await _save(api, world, page, body="The abbot has gone.")
    assert await _recent(api, world, "ade") == ["created", "revealed", "updated"]


async def test_a_version_with_no_record(api, world, db, page):
    """From before the audience was kept: only for someone who had the page."""
    await _save(api, world, page, body=OPEN, audience=TABLE)
    edited = await api("ade", "PATCH", _lore(world, page), json={"body": "Ade's."})
    assert edited.status_code == 200, edited.text
    await _save(api, world, page, body="Dana's.")
    await db.execute(update(LoreEntryVersion).values(audience=None))
    await db.flush()

    assert [v["body"] for v in await _history(api, world, page, "ade")] == [
        "Ade's.",
        OPEN,
    ]
    assert await _history(api, world, page, "marcus") == []
    assert len(await _history(api, world, page, "dana")) == 3


async def test_the_pages_player_cannot_put_back_what_history_leaves_out(
    api, world, db, page
):
    db.add(
        CampaignCharacter(
            campaign_id=world.campaign.id,
            user_id=world.id("ade"),
            name="Abbot Corvane",
            lore_entry_id=page,
        )
    )
    await db.flush()
    await _save(api, world, page, body=OPEN, audience=TABLE)
    await _save(api, world, page, body="The abbot has gone.")
    rows = {
        v.body: v.id
        for v in (
            await db.execute(
                select(LoreEntryVersion).where(LoreEntryVersion.lore_entry_id == page)
            )
        ).scalars()
    }

    def put_back(body):
        return api("ade", "POST", _lore(world, f"{page}/versions/{rows[body]}/restore"))

    refused = await put_back(SECRET)
    assert refused.status_code == 404
    assert "can't find that version" in refused.json()["detail"]
    allowed = await put_back(OPEN)
    assert allowed.status_code == 200, allowed.text

    # Nor put anything back, and be sent the page, while it isn't theirs to read.
    await _save(api, world, page, audience=GM)
    assert (await put_back(OPEN)).status_code == 403


@pytest.mark.parametrize("kind", ["former", "alias"])
async def test_an_old_name(api, world, page, kind):
    """A former name is the GMs' until they share it; another name isn't."""
    await _save(api, world, page, audience=TABLE, pronouns="he/him")
    await _save(
        api,
        world,
        page,
        title="Abbess Corvane",
        pronouns="she/her",
        body=OPEN,
        rename_kind=kind,
    )
    [seen] = await _history(api, world, page, "ade")
    [kept, *_] = await _history(api, world, page, "dana")
    assert (kept["title"], kept["pronouns"]) == ("Abbot Corvane", "he/him")
    assert seen["title"] == ("Abbess Corvane" if kind == "former" else "Abbot Corvane")
    assert seen["pronouns"] == "she/her"


async def test_a_suggested_page_was_the_gms(world, db):
    entry = await lore_service.create_lore_entry(
        db,
        world.campaign.id,
        world.id("dana"),
        LoreType.npc,
        "Corvane",
        SECRET,
        linked_session_id=None,
    )
    entry.proposed_by_bot = True
    made: dict = {}
    await lore_service.update_lore_entry(db, entry, {"body": OPEN}, made=made)
    version = await db.get(LoreEntryVersion, made["snapshot_id"])
    assert version.audience == GM


async def test_a_rename_is_a_change(api, world, page):
    await _save(api, world, page, audience=TABLE)
    before = await _recent(api, world, "ade")
    await _save(api, world, page, title="Prior Corvane", rename_kind="alias")
    assert await _recent(api, world, "ade") == sorted([*before, "renamed"])
    for who in ("ade", "dana"):
        titles = [v["title"] for v in await _history(api, world, page, who)]
        assert titles[0] == "Abbot Corvane"


async def test_a_change_to_the_timeline_only(api, world, page):
    built = [{"id": "e1", "title": "Built", "details": "By monks."}]
    await _save(api, world, page, audience=TABLE, timeline_events=built)
    before = await _recent(api, world, "ade")
    await _save(api, world, page, timeline_events=[{**built[0], "title": "Burned"}])
    assert await _recent(api, world, "ade") == sorted([*before, "updated"])

    [kept, *_] = await _history(api, world, page, "ade")
    assert [e["title"] for e in kept["timeline_events"]] == ["Built"]
    restored = await api(
        "dana", "POST", _lore(world, f"{page}/versions/{kept['id']}/restore")
    )
    assert restored.status_code == 200, restored.text
    now = await api("ade", "GET", _lore(world, page))
    assert [e["title"] for e in now.json()["entry"]["timeline_events"]] == ["Built"]


@pytest.mark.parametrize(
    "secret",
    [
        {"text": f"{OPEN}\n\n:::gm\n{SECRET}\n:::"},
        {
            "sidebar_fields": [
                {"id": "f1", "label": "Vice", "value": "Theft", "audience": GM}
            ]
        },
    ],
    ids=["block", "fact"],
)
async def test_a_change_only_the_gms_can_see(api, world, page, secret):
    """It is not a player's news, and a later public edit doesn't make it so."""
    await _save(api, world, page, body=OPEN, audience=TABLE)
    before = await _recent(api, world, "ade")
    gms = await _recent(api, world, "dana")
    await _save(api, world, page, **secret)
    assert await _recent(api, world, "ade") == before
    assert await _recent(api, world, "dana") == sorted([*gms, "updated"])
    assert await _history(api, world, page, "ade") == []

    await _save(
        api,
        world,
        page,
        timeline_events=[{"id": "e1", "title": "Built", "details": "By monks."}],
    )
    assert await _recent(api, world, "ade") == sorted([*before, "updated"])
    assert len(await _history(api, world, page, "ade")) == 1
