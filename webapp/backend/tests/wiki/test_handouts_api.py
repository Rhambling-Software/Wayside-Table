"""Handouts, private files, and reveals with audience (lane 8 PR 5, #734,
§3.8, W7, W8).

The same table as the discussions tests (:mod:`tests.discussions.world`).
"""

from __future__ import annotations

import uuid
from unittest.mock import AsyncMock, patch

import pytest
from sqlalchemy import select

from app.models.lore_entry import LoreAttachment, LoreEntry, LoreType
from app.models.notification import Notification, NotificationKind
from app.models.shelf_reveal import ShelfReveal

#: The same minimal, real PDF ``test_files_service.py`` uses — pypdf parses
#: it cleanly, unlike a hand-shortened one with no valid xref/startxref.
_MINIMAL_PDF = b"""%PDF-1.1
%\xc2\xa5\xc2\xb1\xc3\xab

1 0 obj
  << /Type /Catalog
     /Pages 2 0 R
  >>
endobj

2 0 obj
  << /Type /Pages
     /Kids [3 0 R]
     /Count 1
     /MediaBox [0 0 300 144]
  >>
endobj

3 0 obj
  <<  /Type /Page
      /Parent 2 0 R
      /Resources
       << /Font
           << /F1
               << /Type /Font
                  /Subtype /Type1
                  /BaseFont /Times-Roman
               >>
           >>
       >>
      /Contents 4 0 R
  >>
endobj

4 0 obj
  << /Length 55 >>
stream
  BT
    /F1 18 Tf
    0 0 Td
    (Hello World) Tj
  ET
endstream
endobj

xref
0 5
0000000000 65535 f
0000000018 00000 n
0000000077 00000 n
0000000178 00000 n
0000000457 00000 n
trailer
  <<  /Root 1 0 R
      /Size 5
  >>
startxref
565
%%EOF
"""


async def _handout(db, world, *, audience_kind="gm") -> LoreEntry:
    entry = LoreEntry(
        campaign_id=world.campaign.id,
        entry_type=LoreType.document,
        title="A torn letter",
        body="",
        audience_kind=audience_kind,
    )
    db.add(entry)
    await db.flush()
    return entry


async def _attachment(db, entry: LoreEntry) -> LoreAttachment:
    a = LoreAttachment(
        lore_entry_id=entry.id,
        kind="pdf",
        path=f"campaigns/{entry.campaign_id}/files/{uuid.uuid4()}.pdf",
        bytes=1024,
        pages=1,
    )
    db.add(a)
    await db.flush()
    return a


def _files_url(cid, attachment_id) -> str:
    return f"/api/campaigns/{cid}/files/{attachment_id}"


# ── Uploading ────────────────────────────────────────────────────────────────


async def test_a_gm_can_attach_a_pdf_to_a_page(api, world, db):
    entry = await _handout(db, world)
    await db.commit()

    response = await api(
        "dana",
        "POST",
        f"/api/campaigns/{world.campaign.id}/lore/{entry.id}/attachments",
        files={"file": ("letter.pdf", _MINIMAL_PDF, "application/pdf")},
    )
    assert response.status_code == 201, response.text
    body = response.json()
    assert body["kind"] == "pdf"
    assert body["lore_entry_id"] == str(entry.id)


async def test_a_player_who_may_not_edit_the_page_cannot_attach_a_file(api, world, db):
    entry = await _handout(db, world, audience_kind="table")
    await db.commit()

    response = await api(
        "priya",
        "POST",
        f"/api/campaigns/{world.campaign.id}/lore/{entry.id}/attachments",
        files={"file": ("letter.pdf", _MINIMAL_PDF, "application/pdf")},
    )
    assert response.status_code == 403


# ── The private files route (W7) ────────────────────────────────────────────


async def test_the_gm_can_always_download(api, world, db):
    entry = await _handout(db, world, audience_kind="gm")
    attachment = await _attachment(db, entry)
    await db.commit()

    response = await api("dana", "GET", _files_url(world.campaign.id, attachment.id))
    assert response.status_code == 200
    assert response.headers["x-accel-redirect"] == (
        f"/internal-files/{attachment.path}"
    )
    assert response.headers["cache-control"] == "private, no-store"


async def test_a_player_outside_the_page_and_every_reveal_gets_404(api, world, db):
    entry = await _handout(db, world, audience_kind="gm")
    attachment = await _attachment(db, entry)
    await db.commit()

    response = await api("priya", "GET", _files_url(world.campaign.id, attachment.id))
    assert response.status_code == 404


async def test_revealing_it_to_the_table_opens_it_for_everyone(api, world, db):
    entry = await _handout(db, world, audience_kind="gm")
    attachment = await _attachment(db, entry)
    await db.commit()

    reveal_resp = await api(
        "dana",
        "POST",
        f"/api/campaigns/{world.campaign.id}/lore/{entry.id}/reveals",
        json={"audience": {"kind": "table"}},
    )
    assert reveal_resp.status_code == 201, reveal_resp.text

    response = await api("priya", "GET", _files_url(world.campaign.id, attachment.id))
    assert response.status_code == 200

    # And the bell told her (D61).
    row = (
        await db.execute(
            select(Notification).where(
                Notification.user_id == world.id("priya"),
                Notification.kind == NotificationKind.handout_shown.value,
            )
        )
    ).scalar_one()
    assert row.subject_type == "lore_entry"
    assert row.subject_id == entry.id


async def test_revealing_it_to_the_whole_table_publishes_exactly_one_bot_event(
    api, world, db
):
    """One post to the channel, however many players the table has (#123)."""
    entry = await _handout(db, world, audience_kind="gm")
    world.campaign.guild_id = "guild-1"
    world.campaign.notification_channel_id = "chan-1"
    await db.commit()

    with patch(
        "app.services.bot_pubsub.publish_bot_event_async", new_callable=AsyncMock
    ) as mock_publish:
        response = await api(
            "dana",
            "POST",
            f"/api/campaigns/{world.campaign.id}/lore/{entry.id}/reveals",
            json={"audience": {"kind": "table"}, "discord": True},
        )
    assert response.status_code == 201, response.text
    mock_publish.assert_awaited_once()
    payload = mock_publish.await_args.args[0]
    assert payload["event_type"] == "handout_shown"
    assert payload["channel_id"] == "chan-1"
    assert payload["extra"]["to"] == "channel"


async def test_revoking_it_closes_it_again(api, world, db):
    entry = await _handout(db, world, audience_kind="gm")
    attachment = await _attachment(db, entry)
    await db.commit()

    reveal_resp = await api(
        "dana",
        "POST",
        f"/api/campaigns/{world.campaign.id}/lore/{entry.id}/reveals",
        json={"audience": {"kind": "table"}},
    )
    reveal_id = reveal_resp.json()["id"]
    assert (
        await api("priya", "GET", _files_url(world.campaign.id, attachment.id))
    ).status_code == 200

    revoke_resp = await api(
        "dana",
        "POST",
        f"/api/campaigns/{world.campaign.id}/reveals/{reveal_id}/revoke",
        json={},
    )
    assert revoke_resp.status_code == 200, revoke_resp.text

    response = await api("priya", "GET", _files_url(world.campaign.id, attachment.id))
    assert response.status_code == 404


async def test_revoking_deletes_the_bots_channel_post(api, world, db):
    """D157, #896: a handout shown to the table is one channel post, taken
    back the same way lane 10's shelf card is."""
    entry = await _handout(db, world, audience_kind="gm")
    await db.commit()

    reveal_resp = await api(
        "dana",
        "POST",
        f"/api/campaigns/{world.campaign.id}/lore/{entry.id}/reveals",
        json={"audience": {"kind": "table"}},
    )
    reveal_id = reveal_resp.json()["id"]
    # As if the bot had already reported back where it posted the embed
    # (``POST /api/bot/reveals/{id}/message``).
    reveal = await db.get(ShelfReveal, uuid.UUID(reveal_id))
    reveal.discord_channel_id = "456"
    reveal.discord_message_id = "999"
    world.campaign.guild_id = "123"
    await db.flush()

    with patch(
        "app.services.bot_pubsub.publish_bot_event_async", new_callable=AsyncMock
    ) as publish:
        response = await api(
            "dana",
            "POST",
            f"/api/campaigns/{world.campaign.id}/reveals/{reveal_id}/revoke",
            json={},
        )
    assert response.status_code == 200, response.text

    publish.assert_awaited_once()
    payload = publish.await_args.args[0]
    # One event for every reveal (lane 10's shape, plus the list): an older
    # bot reads ``channel_id``/``message_id``, a current one ``messages``.
    assert payload["event_type"] == "reveal_taken_back"
    assert payload["channel_id"] == "456"
    assert payload["extra"] == {
        "message_id": "999",
        "messages": [{"channel_id": "456", "message_id": "999"}],
    }


async def test_revoking_deletes_every_dm_the_bot_sent(api, world, db):
    """A chosen audience gets one DM per person; taking it back deletes each."""
    from app.models.shelf_reveal import ShelfRevealMessage

    entry = await _handout(db, world, audience_kind="gm")
    await db.commit()

    reveal_resp = await api(
        "dana",
        "POST",
        f"/api/campaigns/{world.campaign.id}/lore/{entry.id}/reveals",
        json={
            "audience": {
                "kind": "chosen",
                "people": [
                    {"user_id": str(world.id("priya"))},
                    {"user_id": str(world.id("marcus"))},
                ],
            }
        },
    )
    reveal_id = reveal_resp.json()["id"]
    # As if the bot had reported each DM back
    # (``POST /api/bot/reveals/{id}/dm-message``).
    db.add_all(
        [
            ShelfRevealMessage(
                reveal_id=uuid.UUID(reveal_id), channel_id="111", message_id="222"
            ),
            ShelfRevealMessage(
                reveal_id=uuid.UUID(reveal_id), channel_id="333", message_id="444"
            ),
        ]
    )
    world.campaign.guild_id = "123"
    await db.flush()

    with patch(
        "app.services.bot_pubsub.publish_bot_event_async", new_callable=AsyncMock
    ) as publish:
        response = await api(
            "dana",
            "POST",
            f"/api/campaigns/{world.campaign.id}/reveals/{reveal_id}/revoke",
            json={},
        )
    assert response.status_code == 200, response.text

    publish.assert_awaited_once()
    payload = publish.await_args.args[0]
    assert payload["event_type"] == "reveal_taken_back"
    # No channel post, so no single-post shape: DMs are only in the list.
    assert payload["channel_id"] == ""
    assert payload["extra"] == {
        "messages": [
            {"channel_id": "111", "message_id": "222"},
            {"channel_id": "333", "message_id": "444"},
        ]
    }


async def test_revoking_tells_the_other_gms_but_not_the_one_who_did_it(api, world, db):
    """D238: the same rule O10 already applies to a shelf card's take-back."""
    entry = await _handout(db, world, audience_kind="gm")
    await db.commit()

    reveal_resp = await api(
        "dana",
        "POST",
        f"/api/campaigns/{world.campaign.id}/lore/{entry.id}/reveals",
        json={"audience": {"kind": "table"}},
    )
    reveal_id = reveal_resp.json()["id"]

    response = await api(
        "dana",
        "POST",
        f"/api/campaigns/{world.campaign.id}/reveals/{reveal_id}/revoke",
        json={},
    )
    assert response.status_code == 200, response.text

    rows = (
        (
            await db.execute(
                select(Notification).where(
                    Notification.kind == NotificationKind.reveal_taken_back.value,
                    Notification.subject_type == "lore_entry",
                    Notification.subject_id == entry.id,
                )
            )
        )
        .scalars()
        .all()
    )
    assert {r.user_id for r in rows} == {world.id("joss")}


async def test_a_reveal_to_one_named_player_does_not_open_it_for_another(
    api, world, db
):
    entry = await _handout(db, world, audience_kind="gm")
    attachment = await _attachment(db, entry)
    await db.commit()

    reveal_resp = await api(
        "dana",
        "POST",
        f"/api/campaigns/{world.campaign.id}/lore/{entry.id}/reveals",
        json={
            "audience": {
                "kind": "chosen",
                "people": [{"user_id": str(world.id("priya"))}],
            }
        },
    )
    assert reveal_resp.status_code == 201, reveal_resp.text

    priya_resp = await api("priya", "GET", _files_url(world.campaign.id, attachment.id))
    assert priya_resp.status_code == 200

    marcus_resp = await api(
        "marcus", "GET", _files_url(world.campaign.id, attachment.id)
    )
    assert marcus_resp.status_code == 404


async def test_a_reveal_outside_play_has_no_session(api, world, db):
    """W8: a handout may be shown between sessions."""
    entry = await _handout(db, world, audience_kind="gm")
    await db.commit()

    response = await api(
        "dana",
        "POST",
        f"/api/campaigns/{world.campaign.id}/lore/{entry.id}/reveals",
        json={"audience": {"kind": "table"}},
    )
    assert response.status_code == 201, response.text
    assert response.json()["session_id"] is None

    reveal = await db.get(ShelfReveal, uuid.UUID(response.json()["id"]))
    assert reveal.session_id is None


async def test_a_player_cannot_reveal_a_handout(api, world, db):
    entry = await _handout(db, world, audience_kind="gm")
    await db.commit()

    response = await api(
        "priya",
        "POST",
        f"/api/campaigns/{world.campaign.id}/lore/{entry.id}/reveals",
        json={"audience": {"kind": "table"}},
    )
    assert response.status_code == 403


async def test_the_discord_checkbox_dms_a_chosen_audience_instead_of_the_channel(
    api, world, db
):
    from app.models.platform_link import PlatformLink, PlatformType

    entry = await _handout(db, world, audience_kind="gm")
    db.add(
        PlatformLink(
            user_id=world.id("priya"),
            platform=PlatformType.discord,
            platform_user_id="555",
            verified_at=__import__("datetime").datetime.now(
                __import__("datetime").timezone.utc
            ),
        )
    )
    await db.commit()

    with patch(
        "app.services.bot_pubsub.publish_bot_event_async", new_callable=AsyncMock
    ) as mock_publish:
        response = await api(
            "dana",
            "POST",
            f"/api/campaigns/{world.campaign.id}/lore/{entry.id}/reveals",
            json={
                "audience": {
                    "kind": "chosen",
                    "people": [{"user_id": str(world.id("priya"))}],
                },
                "discord": True,
            },
        )
    assert response.status_code == 201, response.text
    mock_publish.assert_awaited_once()
    payload = mock_publish.await_args.args[0]
    assert payload["event_type"] == "handout_shown"
    assert payload["extra"]["to"] == ["555"]
    assert payload["channel_id"] == ""


# ── The session's reveal list (TABLE-1) respects a handout reveal's audience ──


async def _reveal_in_session(api, world, entry, audience: dict) -> str:
    response = await api(
        "dana",
        "POST",
        f"/api/campaigns/{world.campaign.id}/lore/{entry.id}/reveals",
        json={"audience": audience, "session_id": str(world.played.id)},
    )
    assert response.status_code == 201, response.text
    return response.json()["id"]


async def _session_reveal_ids(api, world, who: str) -> set[str]:
    response = await api(who, "GET", f"/api/sessions/{world.played.id}/revealed")
    assert response.status_code == 200, response.text
    return {r["id"] for r in response.json()}


async def test_a_handout_shown_to_one_player_in_a_session_is_listed_for_them_alone(
    api, world, db
):
    """A handout reveal made in a session sits on ``shelf_reveals`` beside the
    shelf's card reveals, and ``GET /sessions/{id}/revealed`` is readable by
    every member — so it must apply the reveal's own audience (the rule
    ``handout_service.may_download`` uses), or its title reaches the whole
    table."""
    entry = await _handout(db, world, audience_kind="gm")
    await db.commit()
    reveal_id = await _reveal_in_session(
        api,
        world,
        entry,
        {"kind": "chosen", "people": [{"user_id": str(world.id("priya"))}]},
    )

    assert reveal_id in await _session_reveal_ids(api, world, "priya")
    assert reveal_id in await _session_reveal_ids(api, world, "dana")
    assert reveal_id in await _session_reveal_ids(api, world, "joss")
    assert reveal_id not in await _session_reveal_ids(api, world, "marcus")
    assert reveal_id not in await _session_reveal_ids(api, world, "tomas")


async def test_a_handout_shown_to_the_gms_only_is_not_listed_for_a_player(
    api, world, db
):
    entry = await _handout(db, world, audience_kind="gm")
    await db.commit()
    reveal_id = await _reveal_in_session(api, world, entry, {"kind": "gm"})

    assert reveal_id in await _session_reveal_ids(api, world, "joss")
    assert reveal_id not in await _session_reveal_ids(api, world, "priya")


async def test_a_handout_shown_to_the_table_in_a_session_is_listed_for_everyone(
    api, world, db
):
    entry = await _handout(db, world, audience_kind="gm")
    await db.commit()
    reveal_id = await _reveal_in_session(api, world, entry, {"kind": "table"})

    for who in ("priya", "marcus", "tomas", "dana"):
        assert reveal_id in await _session_reveal_ids(api, world, who)


async def test_a_handout_cannot_be_shown_in_another_campaigns_session(api, world, db):
    """The session a reveal names is where it is listed, so it must be this
    campaign's: otherwise a GM could put a title on another table's page."""
    entry = await _handout(db, world, audience_kind="gm")
    await db.commit()

    response = await api(
        "dana",
        "POST",
        f"/api/campaigns/{world.campaign.id}/lore/{entry.id}/reveals",
        json={
            "audience": {"kind": "table"},
            "session_id": str(world.other_session.id),
        },
    )
    assert response.status_code == 422, response.text


# ── A refusal means nobody was shown it (#1699, #1700) ─────────────────────


async def _nothing_was_shown(db, entry) -> None:
    live = await db.execute(
        select(ShelfReveal).where(
            ShelfReveal.lore_entry_id == entry.id, ShelfReveal.revoked_at.is_(None)
        )
    )
    assert live.scalars().all() == []
    told = await db.execute(
        select(Notification).where(Notification.kind == NotificationKind.handout_shown)
    )
    assert told.scalars().all() == []


@pytest.mark.parametrize("kind", ["table", "party"])
async def test_without_a_channel_a_post_is_refused_and_nothing_is_shown(
    api, world, db, kind
):
    entry = await _handout(db, world, audience_kind="gm")
    world.campaign.guild_id = "guild-1"
    world.campaign.notification_channel_id = None
    await db.commit()

    response = await api(
        "dana",
        "POST",
        f"/api/campaigns/{world.campaign.id}/lore/{entry.id}/reveals",
        json={"audience": {"kind": kind}, "discord": True},
    )
    assert response.status_code == 422, response.text
    assert "no Discord channel" in response.json()["detail"]
    await _nothing_was_shown(db, entry)


@pytest.mark.parametrize("discord", [True, False])
@pytest.mark.parametrize("whose", ["another page's", "another campaign's", "nobody's"])
async def test_only_the_pages_own_file_can_be_shown(api, world, db, whose, discord):
    entry = await _handout(db, world, audience_kind="gm")
    other = await _handout(db, world, audience_kind="gm")
    if whose == "another campaign's":
        other.campaign_id = world.other_campaign.id
    attachment = await _attachment(db, other)
    file_id = uuid.uuid4() if whose == "nobody's" else attachment.id
    world.campaign.guild_id = "guild-1"
    world.campaign.notification_channel_id = "chan-1"
    await db.commit()

    with patch(
        "app.services.bot_pubsub.publish_bot_event_async", new_callable=AsyncMock
    ) as mock_publish:
        response = await api(
            "dana",
            "POST",
            f"/api/campaigns/{world.campaign.id}/lore/{entry.id}/reveals",
            json={
                "audience": {"kind": "table"},
                "discord": discord,
                "attachment_id": str(file_id),
            },
        )
    assert response.status_code == 422, response.text
    assert response.json()["detail"] == "That file isn't one of this page's."
    mock_publish.assert_not_awaited()
    await _nothing_was_shown(db, entry)


async def test_the_pages_own_file_is_posted(api, world, db):
    entry = await _handout(db, world, audience_kind="gm")
    attachment = await _attachment(db, entry)
    world.campaign.guild_id = "guild-1"
    world.campaign.notification_channel_id = "chan-1"
    await db.commit()

    with patch(
        "app.services.bot_pubsub.publish_bot_event_async", new_callable=AsyncMock
    ) as mock_publish:
        response = await api(
            "dana",
            "POST",
            f"/api/campaigns/{world.campaign.id}/lore/{entry.id}/reveals",
            json={
                "audience": {"kind": "table"},
                "discord": True,
                "attachment_id": str(attachment.id),
            },
        )
    assert response.status_code == 201, response.text
    assert mock_publish.await_args.args[0]["extra"]["file_id"] == str(attachment.id)


async def test_a_handout_the_bot_was_never_told_of_is_taken_back(api, world, db):
    entry = await _handout(db, world, audience_kind="gm")
    world.campaign.guild_id = "guild-1"
    world.campaign.notification_channel_id = "chan-1"
    await db.commit()

    with patch(
        "app.services.bot_pubsub.publish_bot_event_async",
        new=AsyncMock(side_effect=ConnectionError("redis is away")),
    ):
        response = await api(
            "dana",
            "POST",
            f"/api/campaigns/{world.campaign.id}/lore/{entry.id}/reveals",
            json={"audience": {"kind": "table"}, "discord": True},
        )
    assert response.status_code == 503, response.text
    assert "nothing was shown" in response.json()["detail"]
    await _nothing_was_shown(db, entry)
