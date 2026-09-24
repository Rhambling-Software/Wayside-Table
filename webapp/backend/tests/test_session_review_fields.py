"""What the GM's Review tab reads about approving (SESS-4, lane 4, #730).

Approving a session is one act with several consequences (D95), and its
question names each of them in real numbers — so ``GET /api/sessions/{id}``
carries three more facts, for the GM only:

- ``audio_bin_days`` — "The audio moves to the bin; it can be restored for
  seven days": the trash grace, and only while the audio is ``ready``, the one
  state in which approving bins it.
- ``posts_to_discord`` — whether approving posts the summary to the campaign's
  channel.
- ``wiki_suggestion_count`` — "3 suggested wiki updates ready", counted as the
  bell counts them.

A player gets none of them: the tab is the GM's (D28).
"""

from app.models.campaign import CampaignMember, MemberRole
from app.models.lore_entry import LoreEntry, LoreType
from app.services.settings_service import (
    KEY_AUDIO_TRASH_RETENTION_DAYS,
    set_setting,
)


async def _join(db, campaign, user, role=MemberRole.player):
    db.add(CampaignMember(campaign_id=campaign.id, user_id=user.id, role=role))
    await db.flush()


async def test_the_gm_is_told_how_long_the_bin_keeps_audio_approving_would_bin(
    gm_client, db, ready_audio_session
):
    await set_setting(db, KEY_AUDIO_TRASH_RETENTION_DAYS, {"days": 14})
    await db.flush()

    body = (await gm_client.get(f"/api/sessions/{ready_audio_session.id}")).json()

    assert body["audio_bin_days"] == 14


async def test_no_bin_days_once_approving_would_not_bin_anything(
    gm_client, db, approved_audio_session
):
    body = (await gm_client.get(f"/api/sessions/{approved_audio_session.id}")).json()

    assert body["audio_bin_days"] is None


async def test_a_campaign_with_a_channel_posts_on_approval(
    gm_client, db, campaign, ready_audio_session
):
    campaign.guild_id = "111111111111111111"
    campaign.notification_channel_id = "222222222222222222"
    await db.flush()

    body = (await gm_client.get(f"/api/sessions/{ready_audio_session.id}")).json()

    assert body["posts_to_discord"] is True


async def test_a_campaign_without_a_channel_posts_nothing(
    gm_client, db, campaign, ready_audio_session
):
    campaign.guild_id = "111111111111111111"
    campaign.notification_channel_id = None
    await db.flush()

    body = (await gm_client.get(f"/api/sessions/{ready_audio_session.id}")).json()

    assert body["posts_to_discord"] is False


async def test_the_waiting_wiki_suggestions_are_counted_as_the_bell_counts_them(
    gm_client, db, campaign, ready_audio_session
):
    from datetime import datetime, timezone

    def entry(title, **o):
        fields = {
            "campaign_id": campaign.id,
            "entry_type": LoreType.npc,
            "title": title,
            "body": "Proposed.",
            "linked_session_id": ready_audio_session.id,
            "proposed_by_bot": True,
            **o,
        }
        return LoreEntry(**fields)

    db.add(entry("Sister Quill"))
    db.add(entry("The assay office"))
    # Deleted, and already reviewed: neither is waiting.
    db.add(entry("The ferryman", deleted_at=datetime.now(timezone.utc)))
    db.add(entry("Kettlebridge", proposed_by_bot=False))
    await db.flush()

    body = (await gm_client.get(f"/api/sessions/{ready_audio_session.id}")).json()

    assert body["wiki_suggestion_count"] == 2


async def test_a_player_gets_none_of_the_review_facts(
    player_client, db, campaign, player_user, ready_audio_session
):
    await _join(db, campaign, player_user)

    body = (await player_client.get(f"/api/sessions/{ready_audio_session.id}")).json()

    assert body["audio_bin_days"] is None
    assert body["posts_to_discord"] is None
    assert body["wiki_suggestion_count"] is None
