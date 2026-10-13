"""Wiki health's "Link it" (D301, #1157): one press makes the link.

The route finds the first bare mention the health report counted and writes a
``[[link]]`` over exactly those characters, as the GM's ordinary edit.
"""

from __future__ import annotations

import time
import uuid

import pytest
from sqlalchemy import select

from app.models.lore_entry import LoreEntryAlias, LoreLink, LoreType
from app.models.lore_entry_version import LoreEntryVersion
from app.models.wiki_event import WikiEvent
from app.services import lore_service, wiki_health


def _camp(world) -> str:
    return f"/api/campaigns/{world.campaign.id}"


async def _page(db, world, title, body="", kind=LoreType.npc, campaign=None):
    return await lore_service.create_lore_entry(
        db,
        (campaign or world.campaign).id,
        world.id("dana"),
        kind,
        title,
        body,
        linked_session_id=None,
    )


async def _link(api, world, mentioner, target, who="dana"):
    return await api(
        who,
        "POST",
        f"{_camp(world)}/lore/{mentioner.id}/link-mention",
        json={"to": str(target.id)},
    )


async def _body(db, page) -> str:
    await db.refresh(page)
    return page.body


async def _listed(api, world, mentioner, target) -> bool:
    report = await api("dana", "GET", f"{_camp(world)}/wiki/health")
    return any(
        r["from"]["id"] == str(mentioner.id) and r["to"]["id"] == str(target.id)
        for r in report.json()["unlinked_mentions"]
    )


async def test_it_links_the_first_mention_only_and_nothing_else_changes(api, world, db):
    odile = await _page(db, world, "Odile Marsh", "A surveyor.")
    body = "Intro line.\r\n\r\nOdile Marsh came.  Odile Marsh left.\r\nEnd\n"
    page = await _page(db, world, "Ledger", body)
    assert await _listed(api, world, page, odile)

    r = await _link(api, world, page, odile)
    assert r.status_code == 200, r.text
    assert r.json()["written"] == "[[Odile Marsh]]"
    after = await _body(db, page)
    assert after == body.replace("Odile Marsh", "[[Odile Marsh]]", 1)
    # The link index has it: the pair is no longer a loose end.
    assert not await _listed(api, world, page, odile)
    row = await db.scalar(select(LoreLink).where(LoreLink.from_entry_id == page.id))
    assert row.to_entry_id == odile.id


@pytest.mark.parametrize(
    ("body", "expected"),
    [
        ("We met odile marsh there.", "We met [[Odile Marsh|odile marsh]] there."),
        ("We met ODILE MARSH.", "We met [[Odile Marsh|ODILE MARSH]]."),
        ("We met Odile Marsh.", "We met [[Odile Marsh]]."),
        ("(Odile Marsh)", "([[Odile Marsh]])"),
        ("the surveyor Odile Marsh", "the surveyor [[Odile Marsh]]"),
    ],
)
async def test_capitalisation_of_the_text_is_kept(api, world, db, body, expected):
    odile = await _page(db, world, "Odile Marsh")
    page = await _page(db, world, "Ledger", body)
    r = await _link(api, world, page, odile)
    assert r.status_code == 200, r.text
    assert await _body(db, page) == expected


async def test_an_alias_links_to_the_title_with_the_alias_as_its_text(api, world, db):
    odile = await _page(db, world, "Odile Marsh")
    db.add(LoreEntryAlias(lore_entry_id=odile.id, alias="the Surveyor"))
    await db.commit()
    page = await _page(db, world, "Ledger", "Ask the surveyor about it.")
    assert await _listed(api, world, page, odile)
    r = await _link(api, world, page, odile)
    assert r.status_code == 200, r.text
    assert await _body(db, page) == "Ask [[Odile Marsh|the surveyor]] about it."


async def test_the_earliest_of_title_and_alias_wins(api, world, db):
    odile = await _page(db, world, "Odile Marsh")
    db.add(LoreEntryAlias(lore_entry_id=odile.id, alias="Marsh"))
    await db.commit()
    page = await _page(db, world, "Ledger", "Marsh spoke; Odile Marsh nodded.")
    await _link(api, world, page, odile)
    assert await _body(db, page) == "[[Odile Marsh|Marsh]] spoke; Odile Marsh nodded."


async def test_a_qualified_title_is_written_in_full(api, world, db):
    town = await _page(db, world, "Kettlebridge (town)", kind=LoreType.settlement)
    page = await _page(db, world, "Ledger", "We rode to Kettlebridge (town) at dusk.")
    r = await _link(api, world, page, town)
    assert r.status_code == 200, r.text
    assert await _body(db, page) == "We rode to [[Kettlebridge (town)]] at dusk."
    row = await db.scalar(select(LoreLink).where(LoreLink.from_entry_id == page.id))
    assert row.to_entry_id == town.id


async def test_a_title_two_pages_share_is_linked_by_the_name_only_this_one_has(
    api, world, db
):
    mine = await _page(db, world, "Marsh", "")
    other = await _page(db, world, "Marsh", "", kind=LoreType.geography)
    db.add(LoreEntryAlias(lore_entry_id=mine.id, alias="Old Marsh"))
    await db.commit()
    page = await _page(db, world, "Ledger", "Marsh was there.")
    # Which page "Marsh" means is the GM's to say; nothing here guesses.
    first = await _link(api, world, page, mine)
    # The title is shared, so the link goes through the name only this page has.
    assert first.status_code == 200, first.text
    assert await _body(db, page) == "[[Old Marsh|Marsh]] was there."
    assert other.id != mine.id


async def test_a_shared_title_with_a_matching_alias_links_through_the_alias(
    api, world, db
):
    mine = await _page(db, world, "Wren", "")
    await _page(db, world, "Wren", "", kind=LoreType.geography)
    db.add(LoreEntryAlias(lore_entry_id=mine.id, alias="Wren the Elder"))
    await db.commit()
    page = await _page(db, world, "Ledger", "Wren the Elder was there.")
    r = await _link(api, world, page, mine)
    assert r.status_code == 200, r.text
    assert await _body(db, page) == "[[Wren the Elder]] was there."
    row = await db.scalar(select(LoreLink).where(LoreLink.from_entry_id == page.id))
    assert row.to_entry_id == mine.id


@pytest.mark.parametrize(
    "body",
    [
        "See [[Odile Marsh]] only.",
        "See [[Odile Marsh|the surveyor]] only.",
        "Embedded ![[Odile Marsh]] only.",
        "Code `Odile Marsh` only.",
        "Code ``Odile Marsh`` only.",
        "```\nOdile Marsh\n```",
        "~~~\nOdile Marsh\n~~~",
        "A [site](https://example.org/Odile Marsh) only.",
        "Read https://example.org/Odile Marsh only.",
        "Footnote[^Odile Marsh] only.",
        "## Heading {#Odile Marsh}",
        ":::for Odile Marsh\n:::",
        "## Odile Marsh",
        "   ### Odile Marsh ##",
        "[^1]: Odile Marsh wrote it",
        "  [^2]: see Odile Marsh",
        "> a `code\n> Odile Marsh` end",
        "> a [x\n> Odile Marsh](https://e.org)",
        "```\ncode\n``` x\nOdile Marsh",
        "     ```\nOdile Marsh\n```",
        "`" + "x " * 1300 + "Odile Marsh`",
        "[a](" + "u" * 1200 + ") Odile Marsh",
        "!Odile Marsh",
        "\\Odile Marsh",
        "Double ``Odile Marsh`` tick.",
        "A [see Odile Marsh](https://example.org) label.",
        "A ![Odile Marsh](/media/map.png) picture.",
        "A [see\nOdile Marsh](https://example.org) label over two lines.",
        "A [[Odile\nMarsh]] and `code Odile\nMarsh` break.",
        "Nested `[[x]] Odile Marsh [[y]]` code.",
        "A [^note] and `Odile Marsh`.",
        "[^1]: https://example.org/Odile Marsh",
        "```\n:::gm\nOdile Marsh\n```",
    ],
)
async def test_it_skips_what_is_not_a_bare_mention(api, world, db, body):
    odile = await _page(db, world, "Odile Marsh")
    page = await _page(db, world, "Ledger", body)
    assert not await _listed(api, world, page, odile)
    r = await _link(api, world, page, odile)
    assert r.status_code == 409
    assert await _body(db, page) == body


@pytest.mark.parametrize(
    ("body", "expected"),
    [
        # An opener that never closes is only text.
        ("An `Odile Marsh tick.", "An `[[Odile Marsh]] tick."),
        ("A [bracket Odile Marsh here.", "A [bracket [[Odile Marsh]] here."),
        ("A [label](javascript) Odile Marsh", "A [label](javascript) [[Odile Marsh]]"),
        ("**Odile Marsh** bold", "**[[Odile Marsh]]** bold"),
        ("a\r\n\r\nOdile Marsh\r\n", "a\r\n\r\n[[Odile Marsh]]\r\n"),
        (":::gm\nX\n:::\nOdile Marsh", ":::gm\nX\n:::\n[[Odile Marsh]]"),
        ("> quote Odile Marsh", "> quote [[Odile Marsh]]"),
    ],
)
async def test_what_the_renderer_draws_as_prose_is_linked(
    api, world, db, body, expected
):
    odile = await _page(db, world, "Odile Marsh")
    page = await _page(db, world, "Ledger", body)
    r = await _link(api, world, page, odile)
    assert r.status_code == 200, r.text
    assert await _body(db, page) == expected


async def test_a_mention_after_a_skipped_one_is_the_one_linked(api, world, db):
    odile = await _page(db, world, "Odile Marsh")
    body = (
        "`Odile Marsh` and [a](https://x.org/Odile Marsh) and\n```\nOdile Marsh\n```\n"
        "then Odile Marsh at last."
    )
    page = await _page(db, world, "Ledger", body)
    r = await _link(api, world, page, odile)
    assert r.status_code == 200, r.text
    assert (await _body(db, page)).endswith("then [[Odile Marsh]] at last.")
    assert (await _body(db, page)).startswith(
        "`Odile Marsh` and [a](https://x.org/Odile Marsh) and"
    )


async def test_a_mention_inside_a_gm_block_is_linked_and_stays_in_it(api, world, db):
    odile = await _page(db, world, "Odile Marsh")
    body = "Open text.\n\n:::gm\nSecretly Odile Marsh is a spy.\n:::\n"
    page = await _page(db, world, "Ledger", body)
    r = await _link(api, world, page, odile)
    assert r.status_code == 200, r.text
    assert (
        await _body(db, page)
        == "Open text.\n\n:::gm\nSecretly [[Odile Marsh]] is a spy.\n:::\n"
    )
    row = await db.scalar(select(LoreLink).where(LoreLink.from_entry_id == page.id))
    assert row.block == ":::gm"


async def test_it_is_the_acting_gms_ordinary_edit(api, world, db):
    odile = await _page(db, world, "Odile Marsh")
    page = await _page(db, world, "Ledger", "Odile Marsh came.")
    before_version = page.version_id
    r = await _link(api, world, page, odile, who="joss")
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["version_id"] != str(before_version)

    snapshot = await db.scalar(
        select(LoreEntryVersion).where(
            LoreEntryVersion.id == uuid.UUID(out["undo_version_id"])
        )
    )
    assert snapshot.body == "Odile Marsh came."
    assert snapshot.edited_by == world.id("joss")
    event = await db.scalar(
        select(WikiEvent).where(
            WikiEvent.lore_entry_id == page.id, WikiEvent.kind == "updated"
        )
    )
    assert event.actor_id == world.id("joss")
    assert event.version_id == snapshot.id

    history = await api("joss", "GET", f"{_camp(world)}/lore/{page.id}/versions")
    assert any(v["id"] == out["undo_version_id"] for v in history.json())


async def test_undo_puts_back_the_version_before_and_is_refused_after_a_change(
    api, world, db
):
    odile = await _page(db, world, "Odile Marsh")
    page = await _page(db, world, "Ledger", "Odile Marsh came.")
    out = (await _link(api, world, page, odile)).json()
    url = f"{_camp(world)}/lore/{page.id}/versions/{out['undo_version_id']}/restore"

    # Another edit lands first: Undo with the page's version is refused.
    patched = await api(
        "dana",
        "PATCH",
        f"{_camp(world)}/lore/{page.id}",
        json={"text": "[[Odile Marsh]] came, and more."},
    )
    assert patched.status_code == 200, patched.text
    refused = await api(
        "dana", "POST", url, params={"if_version_id": out["version_id"]}
    )
    assert refused.status_code == 409
    assert "changed since" in refused.json()["detail"]
    assert await _body(db, page) == "[[Odile Marsh]] came, and more."

    # Undo straight away works.
    page2 = await _page(db, world, "Ledger two", "Odile Marsh went.")
    out2 = (await _link(api, world, page2, odile)).json()
    ok = await api(
        "dana",
        "POST",
        f"{_camp(world)}/lore/{page2.id}/versions/{out2['undo_version_id']}/restore",
        params={"if_version_id": out2["version_id"]},
    )
    assert ok.status_code == 200, ok.text
    assert await _body(db, page2) == "Odile Marsh went."


async def test_a_mention_that_is_gone_is_a_409_and_changes_nothing(api, world, db):
    odile = await _page(db, world, "Odile Marsh")
    page = await _page(db, world, "Ledger", "Nobody here.")
    r = await _link(api, world, page, odile)
    assert r.status_code == 409
    assert r.json() == {"detail": wiki_health.MENTION_GONE}
    assert r.json()["detail"] == "That mention is gone; the page has changed."
    assert await _body(db, page) == "Nobody here."
    versions = (
        (
            await db.execute(
                select(LoreEntryVersion).where(
                    LoreEntryVersion.lore_entry_id == page.id
                )
            )
        )
        .scalars()
        .all()
    )
    assert versions == []


async def test_a_second_press_is_a_409_not_a_second_link(api, world, db):
    odile = await _page(db, world, "Odile Marsh")
    page = await _page(db, world, "Ledger", "Odile Marsh and Odile Marsh.")
    assert (await _link(api, world, page, odile)).status_code == 200
    again = await _link(api, world, page, odile)
    assert again.status_code == 409
    assert await _body(db, page) == "[[Odile Marsh]] and Odile Marsh."


async def test_a_player_is_refused_as_on_the_health_report(api, world, db):
    odile = await _page(db, world, "Odile Marsh")
    page = await _page(db, world, "Ledger", "Odile Marsh came.")
    r = await _link(api, world, page, odile, who="ade")
    health = await api("ade", "GET", f"{_camp(world)}/wiki/health")
    assert r.status_code == health.status_code == 403
    assert r.json() == health.json()
    assert await _body(db, page) == "Odile Marsh came."


async def test_pages_from_another_campaign_are_refused(api, world, db):
    odile = await _page(db, world, "Odile Marsh")
    here = await _page(db, world, "Ledger", "Odile Marsh came.")
    elsewhere = await _page(
        db,
        world,
        "Elsewhere ledger",
        "Odile Marsh came.",
        campaign=world.other_campaign,
    )
    other_odile = await _page(db, world, "Odile Marsh", campaign=world.other_campaign)
    # The mentioning page is another campaign's.
    r = await _link(api, world, elsewhere, odile)
    assert r.status_code == 404
    # The target is another campaign's.
    r = await _link(api, world, here, other_odile)
    assert r.status_code == 404
    assert await _body(db, here) == "Odile Marsh came."
    assert await _body(db, elsewhere) == "Odile Marsh came."


async def test_a_page_cannot_be_linked_to_itself(api, world, db):
    odile = await _page(db, world, "Odile Marsh", "Odile Marsh wrote this.")
    r = await _link(api, world, odile, odile)
    assert r.status_code == 404


# -- Work stays linear on text a member controls ------------------------------

_ADVERSARIAL = {
    "footnote": "[^" * 100_000,
    "anchor": "{#" * 100_000,
    "web": "](" * 100_000,
    "open_links": "[[" * 100_000,
    "backticks": "`" * 200_000,
    "alternating_ticks": "` " * 100_000,
    "many_lines_footnote": ("[^" * 4_000 + "\n") * 25,
    "many_lines_web": ("](" * 4_000 + "\n") * 25,
    "many_lines_ticks": ("`` ` " * 2_000 + "\n") * 25,
}


@pytest.mark.parametrize("shape", sorted(_ADVERSARIAL))
def test_blanking_is_linear_on_a_crafted_line(shape):
    text = _ADVERSARIAL[shape]
    started = time.perf_counter()
    out = wiki_health._bare_text(text)
    found = wiki_health.find_mention(out, ["Odile Marsh", "Marsh"])
    assert time.perf_counter() - started < 1.0
    assert len(out) == len(text)
    assert found == []


@pytest.mark.parametrize("shape", ["footnote", "web", "many_lines_ticks"])
async def test_the_report_and_the_route_finish_over_a_crafted_page(
    api, world, db, shape
):
    odile = await _page(db, world, "Odile Marsh")
    page = await _page(db, world, "Ledger", _ADVERSARIAL[shape] + "\nOdile Marsh.")
    started = time.perf_counter()
    report = await api("dana", "GET", f"{_camp(world)}/wiki/health")
    assert report.status_code == 200
    r = await _link(api, world, page, odile)
    assert time.perf_counter() - started < 3.0
    assert r.status_code in (200, 409, 422)


def test_a_page_over_the_cap_is_not_searched():
    big = "Odile Marsh " * 50_000
    assert len(big) > wiki_health._BODY_SCAN_CAP
    assert wiki_health.find_mention(wiki_health._bare_text(big), ["Odile Marsh"]) == []


# -- What a player can see afterwards -----------------------------------------


async def test_a_page_the_table_cannot_see_is_not_named_in_the_text(api, world, db):
    secret = await api(
        "dana",
        "POST",
        f"{_camp(world)}/lore",
        json={
            "entry_type": "npc",
            "title": "The Hollow King",
            "body": "Hidden.",
            "audience": {"kind": "gm"},
        },
    )
    assert secret.status_code == 201, secret.text
    secret_id = secret.json()["id"]
    page = await _page(db, world, "Ledger", "Beware the hollow king tonight.")
    before = await _body(db, page)
    r = await api(
        "dana",
        "POST",
        f"{_camp(world)}/lore/{page.id}/link-mention",
        json={"to": secret_id},
    )
    assert r.status_code == 422, r.text
    assert "Hollow King" not in r.text
    assert await _body(db, page) == before

    # Nothing of it reaches a player: not the page, not History, not Recent
    # changes (the page was not edited, so there is nothing to show).
    for url in (
        f"{_camp(world)}/lore/{page.id}",
        f"{_camp(world)}/wiki/recent",
        f"{_camp(world)}/lore/{page.id}/versions",
    ):
        seen = await api("ade", "GET", url)
        assert "Hollow King" not in seen.text
        assert secret_id not in seen.text
    versions = (
        (
            await db.execute(
                select(LoreEntryVersion).where(
                    LoreEntryVersion.lore_entry_id == page.id
                )
            )
        )
        .scalars()
        .all()
    )
    assert versions == []


async def test_a_linked_table_page_adds_only_a_plain_update_for_a_player(
    api, world, db
):
    odile = await _page(db, world, "Odile Marsh")
    page = await _page(db, world, "Ledger", "Odile Marsh came.")
    assert (await _link(api, world, page, odile)).status_code == 200
    recent = await api("ade", "GET", f"{_camp(world)}/wiki/recent")
    assert recent.status_code == 200
    assert "Linked" not in recent.text
    events = (
        (await db.execute(select(WikiEvent).where(WikiEvent.lore_entry_id == page.id)))
        .scalars()
        .all()
    )
    assert sorted(e.kind for e in events) == ["created", "updated"]


async def test_a_missing_page_and_another_campaigns_page_answer_alike(api, world, db):
    odile = await _page(db, world, "Odile Marsh")
    here = await _page(db, world, "Ledger", "Odile Marsh came.")
    elsewhere = await _page(db, world, "Elsewhere", "x", campaign=world.other_campaign)

    class Ghost:
        id = uuid.uuid4()

    answers = [
        await _link(api, world, here, Ghost),
        await _link(api, world, here, elsewhere),
        await _link(api, world, Ghost, odile),
        await _link(api, world, elsewhere, odile),
    ]
    assert {a.status_code for a in answers} == {404}
    assert len({a.text for a in answers}) == 1
    assert "Elsewhere" not in answers[1].text


async def test_the_ambiguity_sentence_names_no_page(api, world, db):
    mine = await _page(db, world, "Marsh", "")
    await _page(db, world, "Marsh", "", kind=LoreType.geography)
    page = await _page(db, world, "Ledger", "Marsh was there.")
    r = await _link(api, world, page, mine)
    assert r.status_code == 422
    assert "Marsh" not in r.json()["detail"]


async def test_an_unusable_occurrence_does_not_hide_a_good_one(api, world, db):
    odile = await _page(db, world, "Odile Marsh")
    page = await _page(
        db,
        world,
        "Ledger",
        "## Odile Marsh\n\n!Odile Marsh \\Odile Marsh then Odile Marsh.",
    )
    r = await _link(api, world, page, odile)
    assert r.status_code == 200, r.text
    assert (await _body(db, page)).endswith("then [[Odile Marsh]].")


async def test_a_line_after_a_heading_list_or_quote_is_read_on_its_own(
    api, world, db
):
    odile = await _page(db, world, "Odile Marsh")
    for body, expected in [
        ("# A `\nOdile Marsh `", "# A `\n[[Odile Marsh]] `"),
        ("- item `\nOdile Marsh `", "- item `\n[[Odile Marsh]] `"),
        ("> quoted Odile Marsh", "> quoted [[Odile Marsh]]"),
    ]:
        page = await _page(db, world, f"L {body[:6]}", body)
        r = await _link(api, world, page, odile)
        assert r.status_code == 200, (body, r.text)
        assert await _body(db, page) == expected


async def test_a_title_no_link_can_name_is_left_out_of_the_report(api, world, db):
    odd = await _page(db, world, "Odile #1")
    page = await _page(db, world, "Ledger", "We met Odile #1 there.")
    assert not await _listed(api, world, page, odd)


async def test_a_page_too_long_to_take_the_link_is_refused(api, world, db):
    odile = await _page(db, world, "Odile Marsh")
    body = "Odile Marsh\n\n" + ("x" * 98 + "\n\n") * 999
    body = body + "x" * (99_999 - len(body))
    page = await _page(db, world, "Ledger", body)
    r = await _link(api, world, page, odile)
    assert r.status_code == 422
    assert await _body(db, page) == body


async def test_the_link_is_written_to_the_audit_log(api, world, db):
    from app.models.audit_log import AuditLog

    odile = await _page(db, world, "Odile Marsh")
    page = await _page(db, world, "Ledger", "Odile Marsh came.")
    out = (await _link(api, world, page, odile)).json()
    row = await db.scalar(
        select(AuditLog).where(
            AuditLog.event == "lore.mention_linked",
            AuditLog.target_id == str(page.id),
        )
    )
    assert row is not None
    assert row.actor_id == world.id("dana")
    assert out["undo_version_id"] in str(row.context)
    assert "Odile" not in row.description
