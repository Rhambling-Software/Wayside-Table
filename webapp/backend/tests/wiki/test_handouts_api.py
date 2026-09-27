"""Handouts, private files, and reveals with audience (lane 8 PR 5, #734,
§3.8, W7, W8).

The same table as the discussions tests (:mod:`tests.discussions.world`).
"""

from __future__ import annotations

import uuid
from unittest.mock import AsyncMock, patch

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
