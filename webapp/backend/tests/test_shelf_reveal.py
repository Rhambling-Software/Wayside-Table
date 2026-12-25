"""Tests for shelf reveal-to-table (#245).

Covers the player-safe layer (explicit text, the conservative server-derived
default, and the refusal when nothing is safe), the target registry (players,
Discord, unknown, and the all-or-nothing dispatch), the members-can-read /
GM-only-can-write boundary, revoking, and the reveal outliving its card.
"""

import uuid
from unittest.mock import AsyncMock, patch

from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.campaign import Campaign, CampaignMember, MemberRole
from app.models.lore_entry import LoreEntry, LoreType
from app.models.notification import Notification, NotificationKind
from app.models.session import Session
from app.models.shelf_card import ShelfCard
from app.models.shelf_reveal import ShelfReveal
from app.models.user import User
from app.schemas.shelf import ShelfCardCreate, ShelfRevealCreate
from app.services import generation_result_service as results_svc
from app.services import shelf_service, wiki_text

_PUBLISH = "app.services.bot_pubsub.publish_bot_event_async"


async def _lore_card(
    gm_client: AsyncClient,
    session: Session,
    campaign: Campaign,
    db: AsyncSession,
    gm_user: User,
    *,
    title: str = "The Whispering Lantern",
    summary: str = "A supply store on the harbour road.",
    gm_notes: str = "The owner is an informant for the Crown.",
) -> str:
    """A wiki card whose entry has both a public summary and GM-only notes."""
    entry = LoreEntry(
        campaign_id=campaign.id,
        entry_type=LoreType.business,
        title=title,
        summary=summary,
        body=wiki_text.compose_legacy(gm_notes, summary),
        created_by=gm_user.id,
    )
    db.add(entry)
    await db.flush()
    resp = await gm_client.post(
        f"/api/sessions/{session.id}/shelf",
        json={"card_kind": "lore", "lore_entry_id": str(entry.id)},
    )
    return resp.json()["id"]


async def _generation_card(
    gm_client: AsyncClient,
    session: Session,
    campaign: Campaign,
    db: AsyncSession,
    gm_user: User,
    output: dict,
) -> str:
    gen = await results_svc.create_result(
        db,
        campaign_id=campaign.id,
        tool_id="description",
        params={},
        created_by=gm_user.id,
        session_id=session.id,
    )
    await results_svc.mark_ready(db, gen.id, output=output, token_usage={})
    resp = await gm_client.post(
        f"/api/sessions/{session.id}/shelf",
        json={"card_kind": "generation", "generation_result_id": str(gen.id)},
    )
    return resp.json()["id"]


# ── The player-safe layer ────────────────────────────────────────────────────


async def test_reveal_uses_explicit_player_text_and_saves_it_to_the_card(
    gm_client: AsyncClient,
    confirmed_session: Session,
    campaign: Campaign,
    db: AsyncSession,
    gm_user: User,
):
    card_id = await _lore_card(gm_client, confirmed_session, campaign, db, gm_user)

    resp = await gm_client.post(
        f"/api/sessions/{confirmed_session.id}/shelf/{card_id}/reveal",
        json={"player_text": "A lantern swings over the door.", "targets": ["players"]},
    )
    assert resp.status_code == 201
    assert resp.json()["player_text"] == "A lantern swings over the door."

    # Authored once, reused: it is saved back onto the card.
    shelf = await gm_client.get(f"/api/sessions/{confirmed_session.id}/shelf")
    card = next(c for c in shelf.json() if c["id"] == card_id)
    assert card["player_text"] == "A lantern swings over the door."
    assert card["revealed"] is True


async def test_lore_default_uses_summary_never_gm_notes(
    gm_client: AsyncClient,
    confirmed_session: Session,
    campaign: Campaign,
    db: AsyncSession,
    gm_user: User,
):
    """The derived default must not leak the GM-only side of the entry."""
    card_id = await _lore_card(gm_client, confirmed_session, campaign, db, gm_user)

    resp = await gm_client.post(
        f"/api/sessions/{confirmed_session.id}/shelf/{card_id}/reveal",
        json={"targets": ["players"]},
    )
    assert resp.status_code == 201
    shown = resp.json()["player_text"]
    assert shown == "A supply store on the harbour road."
    assert "informant" not in shown


async def test_a_page_with_no_summary_seeds_the_tables_view_of_its_text(
    gm_client: AsyncClient,
    confirmed_session: Session,
    campaign: Campaign,
    db: AsyncSession,
    gm_user: User,
):
    """With no summary yet the card's face is the text — as the table reads
    it, with the GM block gone (lane 8)."""
    entry = LoreEntry(
        campaign_id=campaign.id,
        entry_type=LoreType.business,
        title="The Whispering Lantern",
        body=wiki_text.compose_legacy(
            "The owner is an informant for the Crown.",
            "A supply store on the harbour road.",
        ),
        created_by=gm_user.id,
    )
    db.add(entry)
    await db.flush()
    added = await gm_client.post(
        f"/api/sessions/{confirmed_session.id}/shelf",
        json={"card_kind": "lore", "lore_entry_id": str(entry.id)},
    )
    resp = await gm_client.post(
        f"/api/sessions/{confirmed_session.id}/shelf/{added.json()['id']}/reveal",
        json={"targets": ["players"]},
    )
    assert resp.status_code == 201
    assert resp.json()["player_text"] == "A supply store on the harbour road."


async def _hide_the_vampire(gm_client, campaign, db, card_id: str) -> None:
    card = await db.get(ShelfCard, uuid.UUID(card_id))
    resp = await gm_client.patch(
        f"/api/campaigns/{campaign.id}/lore/{card.lore_entry_id}",
        json={
            "title": "Lady Vex",
            "body": "A noblewoman.\n\n:::gm\nShe is secretly a vampire.\n:::",
        },
    )
    assert resp.status_code == 200, resp.text


async def _card(gm_client, session, card_id: str) -> dict:
    shelf = await gm_client.get(f"/api/sessions/{session.id}/shelf")
    return next(c for c in shelf.json() if c["id"] == card_id)


async def test_a_wiki_card_shows_the_page_as_it_is_now(
    gm_client: AsyncClient,
    confirmed_session: Session,
    campaign: Campaign,
    db: AsyncSession,
    gm_user: User,
):
    """What the page hid after the card was added stays hidden, on the first
    showing and on the next (#1658)."""
    card_id = await _lore_card(
        gm_client,
        confirmed_session,
        campaign,
        db,
        gm_user,
        title="Lady Vex, the vampire",
        summary="A vampire noblewoman.",
        gm_notes="",
    )
    url = f"/api/sessions/{confirmed_session.id}/shelf/{card_id}/reveal"

    # Shown once before the page changes: its summary isn't kept as the GM's.
    first = await gm_client.post(url, json={"targets": ["players"]})
    assert first.json()["player_text"] == "A vampire noblewoman."
    card = await _card(gm_client, confirmed_session, card_id)
    assert card["player_text"] is None
    assert card["default_player_text"] == "A vampire noblewoman."

    await _hide_the_vampire(gm_client, campaign, db, card_id)

    card = await _card(gm_client, confirmed_session, card_id)
    assert card["default_player_text"] == "A noblewoman."
    second = await gm_client.post(url, json={"targets": ["players"]})
    assert second.status_code == 201, second.text
    assert second.json()["title"] == "Lady Vex"
    assert second.json()["player_text"] == "A noblewoman."


async def test_a_summary_an_older_version_saved_on_the_card_is_not_the_gms_text(
    gm_client: AsyncClient,
    confirmed_session: Session,
    campaign: Campaign,
    db: AsyncSession,
    gm_user: User,
):
    """Cards shown before #1658 carry the page's summary as ``player_text``."""
    card_id = await _lore_card(
        gm_client,
        confirmed_session,
        campaign,
        db,
        gm_user,
        title="Lady Vex, the vampire",
        summary="A vampire noblewoman.",
        gm_notes="",
    )
    row = await db.get(ShelfCard, uuid.UUID(card_id))
    row.player_text = "A vampire noblewoman."
    await db.flush()
    await _hide_the_vampire(gm_client, campaign, db, card_id)

    resp = await gm_client.post(
        f"/api/sessions/{confirmed_session.id}/shelf/{card_id}/reveal",
        json={"targets": ["players"]},
    )
    assert resp.json()["player_text"] == "A noblewoman."
    printed = await gm_client.get(
        f"/api/sessions/{confirmed_session.id}/handouts/print?card={card_id}"
    )
    assert printed.status_code == 409


async def test_the_gms_own_text_prints_under_the_pages_name_now(
    gm_client: AsyncClient,
    confirmed_session: Session,
    campaign: Campaign,
    db: AsyncSession,
    gm_user: User,
):
    card_id = await _lore_card(
        gm_client,
        confirmed_session,
        campaign,
        db,
        gm_user,
        title="Lady Vex, the vampire",
        summary="A vampire noblewoman.",
        gm_notes="",
    )
    await gm_client.patch(
        f"/api/sessions/{confirmed_session.id}/shelf/{card_id}",
        json={"player_text": "A pale guest."},
    )
    await _hide_the_vampire(gm_client, campaign, db, card_id)
    printed = await gm_client.get(
        f"/api/sessions/{confirmed_session.id}/handouts/print?card={card_id}"
    )
    assert printed.status_code == 200, printed.text
    handout = printed.json()["handouts"][0]
    assert handout["title"] == "Lady Vex"
    assert handout["player_text"] == "A pale guest."


async def test_generation_default_takes_read_aloud_fields_only(
    gm_client: AsyncClient,
    confirmed_session: Session,
    campaign: Campaign,
    db: AsyncSession,
    gm_user: User,
):
    """An allowlist: read-aloud prose is shown, the secret is not."""
    card_id = await _generation_card(
        gm_client,
        confirmed_session,
        campaign,
        db,
        gm_user,
        {
            "one_liner": "Salt air and rope.",
            "paragraph": "The dock stretches into fog.",
            "secret": "A smuggler's hatch lies beneath the third plank.",
            "want": "To be left alone.",
        },
    )

    resp = await gm_client.post(
        f"/api/sessions/{confirmed_session.id}/shelf/{card_id}/reveal",
        json={"targets": ["players"]},
    )
    assert resp.status_code == 201
    shown = resp.json()["player_text"]
    assert "Salt air and rope." in shown
    assert "The dock stretches into fog." in shown
    assert "smuggler" not in shown
    assert "left alone" not in shown


async def test_reveal_refuses_when_nothing_is_safe_to_show(
    gm_client: AsyncClient,
    confirmed_session: Session,
    campaign: Campaign,
    db: AsyncSession,
    gm_user: User,
):
    """A card of purely GM-only fields refuses rather than guessing."""
    card_id = await _generation_card(
        gm_client,
        confirmed_session,
        campaign,
        db,
        gm_user,
        {"secret": "The mayor is a doppelganger.", "want": "Power."},
    )

    resp = await gm_client.post(
        f"/api/sessions/{confirmed_session.id}/shelf/{card_id}/reveal",
        json={"targets": ["players"]},
    )
    assert resp.status_code == 422
    assert "player-safe text" in resp.json()["detail"]


# ── Target registry ──────────────────────────────────────────────────────────


async def test_discord_target_publishes_player_text_only(
    gm_client: AsyncClient,
    confirmed_session: Session,
    campaign: Campaign,
    db: AsyncSession,
    gm_user: User,
):
    campaign.guild_id = "123"
    campaign.notification_channel_id = "456"
    await db.flush()
    card_id = await _lore_card(gm_client, confirmed_session, campaign, db, gm_user)

    with patch(_PUBLISH, new=AsyncMock()) as publish:
        resp = await gm_client.post(
            f"/api/sessions/{confirmed_session.id}/shelf/{card_id}/reveal",
            json={"targets": ["discord", "players"]},
        )
    assert resp.status_code == 201

    payload = publish.await_args.args[0]
    assert payload["event_type"] == "shelf_reveal"
    assert payload["channel_id"] == "456"
    assert payload["extra"]["player_text"] == "A supply store on the harbour road."
    # The GM-only side of the card must never reach the bot.
    assert "informant" not in str(payload)


async def test_discord_target_without_a_channel_is_422_and_reveals_nothing(
    gm_client: AsyncClient,
    confirmed_session: Session,
    campaign: Campaign,
    db: AsyncSession,
    gm_user: User,
):
    """Dispatch is all-or-nothing — no row claiming it was shown where it wasn't."""
    campaign.guild_id = None
    campaign.notification_channel_id = None
    await db.flush()
    card_id = await _lore_card(gm_client, confirmed_session, campaign, db, gm_user)

    resp = await gm_client.post(
        f"/api/sessions/{confirmed_session.id}/shelf/{card_id}/reveal",
        json={"targets": ["discord"]},
    )
    assert resp.status_code == 422

    listed = await gm_client.get(f"/api/sessions/{confirmed_session.id}/revealed")
    assert listed.json() == []


async def test_a_reveal_is_saved_before_discord_hears_of_it(
    gm_client: AsyncClient,
    confirmed_session: Session,
    campaign: Campaign,
    db: AsyncSession,
    gm_user: User,
):
    """A post with no reveal behind it could never be taken back (#1660)."""
    campaign.guild_id = "123"
    campaign.notification_channel_id = "456"
    await db.flush()
    card_id = await _lore_card(gm_client, confirmed_session, campaign, db, gm_user)
    saved = []

    async def publish(payload):
        found = await db.scalar(
            select(ShelfReveal.id).where(ShelfReveal.session_id == confirmed_session.id)
        )
        saved.append(found)

    with patch(_PUBLISH, new=publish):
        resp = await gm_client.post(
            f"/api/sessions/{confirmed_session.id}/shelf/{card_id}/reveal",
            json={"targets": ["discord"]},
        )
    assert resp.status_code == 201
    assert [str(i) for i in saved] == [resp.json()["id"]]


async def test_a_reveal_discord_never_heard_of_is_taken_back(
    gm_client: AsyncClient,
    confirmed_session: Session,
    campaign: Campaign,
    db: AsyncSession,
    gm_user: User,
):
    campaign.guild_id = "123"
    campaign.notification_channel_id = "456"
    await db.flush()
    card_id = await _lore_card(gm_client, confirmed_session, campaign, db, gm_user)

    with patch(_PUBLISH, new=AsyncMock(side_effect=ConnectionError("no redis"))):
        resp = await gm_client.post(
            f"/api/sessions/{confirmed_session.id}/shelf/{card_id}/reveal",
            json={"targets": ["discord", "players"]},
        )
    assert resp.status_code == 503
    assert "nothing was shown" in resp.json()["detail"]

    listed = await gm_client.get(f"/api/sessions/{confirmed_session.id}/revealed")
    assert listed.json() == []


async def test_unknown_target_is_rejected(
    gm_client: AsyncClient,
    confirmed_session: Session,
    campaign: Campaign,
    db: AsyncSession,
    gm_user: User,
):
    card_id = await _lore_card(gm_client, confirmed_session, campaign, db, gm_user)
    resp = await gm_client.post(
        f"/api/sessions/{confirmed_session.id}/shelf/{card_id}/reveal",
        json={"targets": ["foundry"]},
    )
    assert resp.status_code == 422


# ── Reading, revoking, and boundaries ────────────────────────────────────────


async def _seed_reveal(
    db: AsyncSession, session: Session, campaign: Campaign, gm_user: User
):
    """Card + reveal built through the service layer, for player-side tests.

    `gm_client` and `player_client` both write into the same
    `app.dependency_overrides`, so requesting both in one test leaves only the
    last-created one's identity in effect. Player-perspective tests therefore
    seed the GM's side directly instead of driving it over HTTP.
    """
    entry = LoreEntry(
        campaign_id=campaign.id,
        entry_type=LoreType.business,
        title="The Whispering Lantern",
        summary="A supply store on the harbour road.",
        body=wiki_text.compose_legacy(
            "The owner is an informant for the Crown.",
            "A supply store on the harbour road.",
        ),
        created_by=gm_user.id,
    )
    db.add(entry)
    await db.flush()

    card = await shelf_service.add_card(
        db,
        session,
        ShelfCardCreate(card_kind="lore", lore_entry_id=entry.id),
        gm_user.id,
    )
    reveal = await shelf_service.reveal_card(
        db, session, card.id, ShelfRevealCreate(targets=["players"]), gm_user.id
    )
    return card, reveal


async def test_players_can_read_reveals_but_not_the_shelf(
    player_client: AsyncClient,
    campaign_with_player: Campaign,
    confirmed_session: Session,
    db: AsyncSession,
    gm_user: User,
):
    await _seed_reveal(db, confirmed_session, campaign_with_player, gm_user)

    listed = await player_client.get(f"/api/sessions/{confirmed_session.id}/revealed")
    assert listed.status_code == 200
    assert [r["title"] for r in listed.json()] == ["The Whispering Lantern"]
    # Only the player-safe layer crosses over.
    assert "informant" not in str(listed.json())

    # The board itself stays GM-only.
    assert (
        await player_client.get(f"/api/sessions/{confirmed_session.id}/shelf")
    ).status_code == 403


async def test_players_cannot_reveal_or_revoke(
    player_client: AsyncClient,
    campaign_with_player: Campaign,
    confirmed_session: Session,
    db: AsyncSession,
    gm_user: User,
):
    card, reveal = await _seed_reveal(
        db, confirmed_session, campaign_with_player, gm_user
    )

    assert (
        await player_client.post(
            f"/api/sessions/{confirmed_session.id}/shelf/{card.id}/reveal",
            json={"targets": ["players"]},
        )
    ).status_code == 403
    assert (
        await player_client.post(
            f"/api/sessions/{confirmed_session.id}/revealed/{reveal.id}/revoke"
        )
    ).status_code == 403


async def test_revoking_takes_it_down_and_is_idempotent(
    gm_client: AsyncClient,
    confirmed_session: Session,
    campaign: Campaign,
    db: AsyncSession,
    gm_user: User,
):
    card_id = await _lore_card(gm_client, confirmed_session, campaign, db, gm_user)
    created = await gm_client.post(
        f"/api/sessions/{confirmed_session.id}/shelf/{card_id}/reveal",
        json={"targets": ["players"]},
    )
    reveal_id = created.json()["id"]

    first = await gm_client.post(
        f"/api/sessions/{confirmed_session.id}/revealed/{reveal_id}/revoke"
    )
    assert first.status_code == 200
    assert first.json()["revoked_at"] is not None

    second = await gm_client.post(
        f"/api/sessions/{confirmed_session.id}/revealed/{reveal_id}/revoke"
    )
    assert second.json()["revoked_at"] == first.json()["revoked_at"]

    assert (
        await gm_client.get(f"/api/sessions/{confirmed_session.id}/revealed")
    ).json() == []

    shelf = await gm_client.get(f"/api/sessions/{confirmed_session.id}/shelf")
    assert next(c for c in shelf.json() if c["id"] == card_id)["revealed"] is False


async def test_reveal_survives_discarding_its_card(
    gm_client: AsyncClient,
    confirmed_session: Session,
    campaign: Campaign,
    db: AsyncSession,
    gm_user: User,
):
    """The end-of-session sweep must not erase what the table was shown."""
    card_id = await _lore_card(gm_client, confirmed_session, campaign, db, gm_user)
    await gm_client.post(
        f"/api/sessions/{confirmed_session.id}/shelf/{card_id}/reveal",
        json={"targets": ["players"]},
    )

    assert (
        await gm_client.delete(f"/api/sessions/{confirmed_session.id}/shelf/{card_id}")
    ).status_code == 204

    listed = (
        await gm_client.get(f"/api/sessions/{confirmed_session.id}/revealed")
    ).json()
    assert len(listed) == 1
    assert listed[0]["title"] == "The Whispering Lantern"
    # Taking a card off the shelf keeps the card (D12, lane 5), so the reveal
    # still names it, and the undo brings the card back still marked shown.
    assert listed[0]["shelf_card_id"] == card_id


async def test_reveal_text_is_frozen_against_later_card_edits(
    gm_client: AsyncClient,
    confirmed_session: Session,
    campaign: Campaign,
    db: AsyncSession,
    gm_user: User,
):
    card_id = await _lore_card(gm_client, confirmed_session, campaign, db, gm_user)
    await gm_client.post(
        f"/api/sessions/{confirmed_session.id}/shelf/{card_id}/reveal",
        json={"player_text": "As first read to the table.", "targets": ["players"]},
    )

    await gm_client.patch(
        f"/api/sessions/{confirmed_session.id}/shelf/{card_id}",
        json={"player_text": "Rewritten after the fact."},
    )

    listed = (
        await gm_client.get(f"/api/sessions/{confirmed_session.id}/revealed")
    ).json()
    assert listed[0]["player_text"] == "As first read to the table."


async def test_reveal_unknown_card_is_404(
    gm_client: AsyncClient,
    confirmed_session: Session,
):
    resp = await gm_client.post(
        f"/api/sessions/{confirmed_session.id}/shelf/{uuid.uuid4()}/reveal",
        json={"targets": ["players"]},
    )
    assert resp.status_code == 404


# ── Taking it back down reaches Discord too (O10, lane 10 PR 4b) ────────────


async def test_revoking_deletes_the_bots_own_post(
    gm_client: AsyncClient,
    confirmed_session: Session,
    campaign: Campaign,
    db: AsyncSession,
    gm_user: User,
):
    card_id = await _lore_card(gm_client, confirmed_session, campaign, db, gm_user)
    created = await gm_client.post(
        f"/api/sessions/{confirmed_session.id}/shelf/{card_id}/reveal",
        json={"targets": ["players"]},
    )
    reveal_id = created.json()["id"]
    # As if the bot had already reported back where it posted the embed
    # (``POST /api/bot/reveals/{id}/message``).
    reveal = await db.get(ShelfReveal, uuid.UUID(reveal_id))
    reveal.discord_channel_id = "456"
    reveal.discord_message_id = "999"
    campaign.guild_id = "123"
    await db.flush()

    with patch(_PUBLISH, new=AsyncMock()) as publish:
        resp = await gm_client.post(
            f"/api/sessions/{confirmed_session.id}/revealed/{reveal_id}/revoke"
        )
    assert resp.status_code == 200

    publish.assert_awaited_once()
    payload = publish.await_args.args[0]
    assert payload["event_type"] == "reveal_taken_back"
    assert payload["channel_id"] == "456"
    # Lane 10's single-post shape, unchanged for an older bot, plus the list
    # a current bot reads — the one shape a handout's take-back uses too (#896).
    assert payload["extra"] == {
        "message_id": "999",
        "messages": [{"channel_id": "456", "message_id": "999"}],
    }


async def test_revoking_a_reveal_with_no_discord_message_publishes_nothing(
    gm_client: AsyncClient,
    confirmed_session: Session,
    campaign: Campaign,
    db: AsyncSession,
    gm_user: User,
):
    """A reveal shown only in Wayside Table has nothing in Discord to take back."""
    card_id = await _lore_card(gm_client, confirmed_session, campaign, db, gm_user)
    created = await gm_client.post(
        f"/api/sessions/{confirmed_session.id}/shelf/{card_id}/reveal",
        json={"targets": ["players"]},
    )
    reveal_id = created.json()["id"]

    with patch(_PUBLISH, new=AsyncMock()) as publish:
        resp = await gm_client.post(
            f"/api/sessions/{confirmed_session.id}/revealed/{reveal_id}/revoke"
        )
    assert resp.status_code == 200
    publish.assert_not_awaited()


async def test_revoking_tells_the_other_gms_but_not_the_one_who_did_it(
    gm_client: AsyncClient,
    confirmed_session: Session,
    campaign: Campaign,
    db: AsyncSession,
    gm_user: User,
):
    other_gm = User(
        oidc_sub=f"gm-{uuid.uuid4()}",
        oidc_issuer="http://test-issuer",
        display_name="Second GM",
        email="second-gm@test.example",
    )
    db.add(other_gm)
    await db.flush()
    db.add(
        CampaignMember(campaign_id=campaign.id, user_id=other_gm.id, role=MemberRole.gm)
    )
    await db.flush()

    card_id = await _lore_card(gm_client, confirmed_session, campaign, db, gm_user)
    created = await gm_client.post(
        f"/api/sessions/{confirmed_session.id}/shelf/{card_id}/reveal",
        json={"targets": ["players"]},
    )
    reveal_id = created.json()["id"]

    resp = await gm_client.post(
        f"/api/sessions/{confirmed_session.id}/revealed/{reveal_id}/revoke"
    )
    assert resp.status_code == 200

    rows = (
        (
            await db.execute(
                select(Notification).where(
                    Notification.kind == NotificationKind.reveal_taken_back.value
                )
            )
        )
        .scalars()
        .all()
    )
    assert {r.user_id for r in rows} == {other_gm.id}


async def test_revoking_is_idempotent_about_its_side_effects(
    gm_client: AsyncClient,
    confirmed_session: Session,
    campaign: Campaign,
    db: AsyncSession,
    gm_user: User,
):
    """A second revoke of the same reveal fires neither side effect again."""
    card_id = await _lore_card(gm_client, confirmed_session, campaign, db, gm_user)
    created = await gm_client.post(
        f"/api/sessions/{confirmed_session.id}/shelf/{card_id}/reveal",
        json={"targets": ["players"]},
    )
    reveal_id = created.json()["id"]
    reveal = await db.get(ShelfReveal, uuid.UUID(reveal_id))
    reveal.discord_channel_id = "456"
    reveal.discord_message_id = "999"
    campaign.guild_id = "123"
    await db.flush()

    with patch(_PUBLISH, new=AsyncMock()) as publish:
        await gm_client.post(
            f"/api/sessions/{confirmed_session.id}/revealed/{reveal_id}/revoke"
        )
        publish.assert_awaited_once()

        second = await gm_client.post(
            f"/api/sessions/{confirmed_session.id}/revealed/{reveal_id}/revoke"
        )
        assert second.status_code == 200
        publish.assert_awaited_once()  # still once — the second revoke fired nothing
