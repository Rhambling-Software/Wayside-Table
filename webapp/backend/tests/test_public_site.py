"""`GET /public/site` and `GET /public/policies` — the public pages' server
reads (#728, PUB-11, PUB-12, PUB-6).

Both are unauthenticated by design (D62, D63): the front door and the privacy
page are what a stranger meets before an account exists, so the whole point is
that they answer with no session cookie at all.
"""

from datetime import date, datetime, timezone

from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.campaign import Campaign
from app.models.session import SchedulingMode, Session, SessionStatus
from app.models.user import User
from app.services import settings_service
from tests.retention_defaults import set_audio_retention

# ── GET /public/site ─────────────────────────────────────────────────────────


async def test_reachable_with_no_session_cookie(anon_client: AsyncClient):
    resp = await anon_client.get("/public/site")
    assert resp.status_code == 200


async def test_nothing_configured_is_every_string_null_and_numbers_zeroed(
    anon_client: AsyncClient,
):
    """Default `show_numbers` is True, and a server with no accounts yet still
    reports zeros rather than hiding the block (only the switch does that)."""
    resp = await anon_client.get("/public/site")

    assert resp.status_code == 200
    body = resp.json()
    assert body["server_name"] is None
    assert body["operator_name"] is None
    assert body["contact_email"] is None
    assert body["contact_url"] is None
    assert body["blurb"] is None
    assert body["numbers"] == {
        "campaigns_running": 0,
        "sessions_played": 0,
        "running_since": None,
    }


async def test_show_numbers_false_hides_the_block_entirely(
    anon_client: AsyncClient, db: AsyncSession
):
    await settings_service.set_site_about(
        db, settings_service.SiteAbout(show_numbers=False)
    )

    resp = await anon_client.get("/public/site")

    assert resp.json()["numbers"] is None


async def test_strings_are_null_not_empty_when_unset(
    anon_client: AsyncClient, db: AsyncSession
):
    """The page draws "not said how to reach them yet" off a null, not "" (IS-388)."""
    await settings_service.set_site_about(
        db, settings_service.SiteAbout(server_name="Amberwake")
    )

    body = (await anon_client.get("/public/site")).json()

    assert body["server_name"] == "Amberwake"
    assert body["operator_name"] is None
    assert body["contact_email"] is None
    assert body["contact_url"] is None
    assert body["blurb"] is None


async def test_blurb_passes_through_the_administrators_own_words(
    anon_client: AsyncClient, db: AsyncSession
):
    """One line of the administrator's own words — nothing the product
    invents on their behalf (#728: the drawing's "for a few groups of
    friends" used to be hard-coded copy with no field behind it)."""
    await settings_service.set_site_about(
        db, settings_service.SiteAbout(blurb="for a few groups of friends")
    )

    body = (await anon_client.get("/public/site")).json()

    assert body["blurb"] == "for a few groups of friends"


async def test_real_data_counts_exclude_archived_and_trashed_campaigns(
    anon_client: AsyncClient, db: AsyncSession, gm_user: User
):
    """campaigns_running excludes both an archived and a soft-deleted campaign."""
    running = Campaign(name="Running Table", owner_id=gm_user.id)
    archived = Campaign(name="Archived Table", owner_id=gm_user.id, is_archived=True)
    trashed = Campaign(
        name="Trashed Table",
        owner_id=gm_user.id,
        deleted_at=datetime.now(timezone.utc),
    )
    db.add_all([running, archived, trashed])
    await db.flush()

    resp = await anon_client.get("/public/site")

    numbers = resp.json()["numbers"]
    assert numbers["campaigns_running"] == 1


async def test_sessions_played_counts_completed_and_excludes_trashed_campaigns(
    anon_client: AsyncClient, db: AsyncSession, gm_user: User
):
    """Only `SessionStatus.completed` counts, and only when the campaign is not
    soft-deleted — an archived campaign's completed session still counts,
    because sessions_played only checks `deleted_at` (contract §2)."""
    running = Campaign(name="Running Table", owner_id=gm_user.id)
    archived = Campaign(name="Archived Table", owner_id=gm_user.id, is_archived=True)
    trashed = Campaign(
        name="Trashed Table",
        owner_id=gm_user.id,
        deleted_at=datetime.now(timezone.utc),
    )
    db.add_all([running, archived, trashed])
    await db.flush()

    def _session(campaign, status):
        return Session(
            campaign_id=campaign.id,
            title="s",
            scheduling_mode=SchedulingMode.direct,
            status=status,
            created_by=gm_user.id,
        )

    db.add_all(
        [
            _session(running, SessionStatus.completed),
            _session(running, SessionStatus.proposed),
            _session(archived, SessionStatus.completed),
            _session(trashed, SessionStatus.completed),
        ]
    )
    await db.flush()

    resp = await anon_client.get("/public/site")

    numbers = resp.json()["numbers"]
    # running's completed session + archived's completed session; the
    # proposed session and the trashed campaign's session are excluded.
    assert numbers["sessions_played"] == 2


async def test_running_since_is_the_earliest_account(
    anon_client: AsyncClient, db: AsyncSession, gm_user: User
):
    resp = await anon_client.get("/public/site")

    running_since = resp.json()["numbers"]["running_since"]
    assert running_since == date.today().isoformat()


async def test_numbers_are_cached_for_a_minute(
    anon_client: AsyncClient, db: AsyncSession, gm_user: User
):
    """The whole point of the TTL: a campaign created after the first hit does
    not show up until the cache expires."""
    first = (await anon_client.get("/public/site")).json()
    assert first["numbers"]["campaigns_running"] == 0

    db.add(Campaign(name="New Table", owner_id=gm_user.id))
    await db.flush()

    second = (await anon_client.get("/public/site")).json()
    assert second["numbers"]["campaigns_running"] == 0


# ── GET /public/policies ─────────────────────────────────────────────────────


async def test_policies_reachable_with_no_session_cookie(anon_client: AsyncClient):
    resp = await anon_client.get("/public/policies")
    assert resp.status_code == 200


async def test_retention_follows_a_changed_setting(
    anon_client: AsyncClient, db: AsyncSession
):
    """The whole point of IS-387: the page reads settings live, so it cannot
    lie the day they change."""
    await set_audio_retention(db, settings_service.AUDIO_RETENTION_RETAIN_DAYS, 30)

    body = (await anon_client.get("/public/policies")).json()

    assert body["retention"]["audio_mode"] == "retain_days"
    assert body["retention"]["audio_days"] == 30


async def test_retention_carries_the_cap_so_the_page_can_say_nobody_keeps_more(
    anon_client: AsyncClient, db: AsyncSession
):
    """PUB-12's guarantee is about the cap, so the cap has to be readable (D24).

    "A GM can keep less than this. Nobody can keep more." is true only where
    the cap is the default — on a server with none, a campaign can keep audio
    for good whatever the default says — so the page needs both numbers to know
    whether it may print it.
    """
    unset = (await anon_client.get("/public/policies")).json()["retention"]
    assert unset["max_audio_mode"] == "retain_indefinitely"
    assert unset["max_audio_days"] is None
    assert unset["max_transcript_mode"] == "retain_indefinitely"

    await set_audio_retention(
        db,
        settings_service.AUDIO_RETENTION_RETAIN_DAYS,
        30,
        settings_service.AUDIO_RETENTION_RETAIN_DAYS,
        30,
    )

    capped = (await anon_client.get("/public/policies")).json()["retention"]
    assert capped["max_audio_mode"] == "retain_days"
    assert capped["max_audio_days"] == 30


async def test_notice_contact_is_null_when_nothing_is_published(
    anon_client: AsyncClient,
):
    body = (await anon_client.get("/public/policies")).json()
    assert body["notice_contact"] is None


async def test_notice_contact_appears_once_published(
    anon_client: AsyncClient, db: AsyncSession
):
    await settings_service.set_content_notice_contact(
        db,
        settings_service.ContentNoticeContact(
            email="notices@amberwake.example",
        ),
    )

    body = (await anon_client.get("/public/policies")).json()

    assert body["notice_contact"] == {
        "name": "",
        "email": "notices@amberwake.example",
        "url": "",
        "postal_address": "",
        "instructions": "",
    }


async def test_operator_words_pass_through(anon_client: AsyncClient, db: AsyncSession):
    await settings_service.set_site_about(
        db,
        settings_service.SiteAbout(
            operator_name="Dana",
            contact_email="dana@amberwake.example",
            privacy_words="Amberwake is a private server for a few groups of friends.",
        ),
    )

    body = (await anon_client.get("/public/policies")).json()

    assert body["operator_name"] == "Dana"
    assert body["contact_email"] == "dana@amberwake.example"
    assert (
        body["privacy_words"]
        == "Amberwake is a private server for a few groups of friends."
    )


async def test_policies_strings_are_null_not_empty_when_unset(
    anon_client: AsyncClient,
):
    body = (await anon_client.get("/public/policies")).json()

    assert body["operator_name"] is None
    assert body["contact_email"] is None
    assert body["contact_url"] is None
    assert body["privacy_words"] is None


# ── This server's own terms and privacy policy (#1871) ──────────────────────

TERMS = "https://amberwake.example/terms"
POLICY = "https://amberwake.example/privacy"


async def test_its_own_terms_and_policy_are_linked_where_people_read_them(
    anon_client: AsyncClient, db: AsyncSession
):
    await settings_service.set_site_about(
        db, settings_service.SiteAbout(terms_url=TERMS, privacy_url=POLICY)
    )
    assert (await anon_client.get("/api/meta")).json()["terms_url"] == TERMS
    ways = (await anon_client.get("/auth/ways")).json()
    assert (ways["terms_url"], ways["privacy_url"]) == (TERMS, POLICY)
    assert (await anon_client.get("/public/policies")).json()["privacy_url"] == POLICY


async def test_without_them_nothing_is_linked(anon_client: AsyncClient):
    assert (await anon_client.get("/api/meta")).json()["terms_url"] is None
    ways = (await anon_client.get("/auth/ways")).json()
    assert (ways["terms_url"], ways["privacy_url"]) == (None, None)
    assert (await anon_client.get("/public/policies")).json()["privacy_url"] is None


async def test_the_version_is_still_told_when_the_settings_cant_be_read(
    anon_client: AsyncClient, monkeypatch
):
    from sqlalchemy.exc import OperationalError

    from app.version import APP_VERSION

    async def down(db):
        raise OperationalError("select", {}, Exception("down"))

    monkeypatch.setattr(settings_service, "get_site_about", down)
    answer = await anon_client.get("/api/meta")
    assert answer.status_code == 200
    assert answer.json() == {"version": APP_VERSION, "terms_url": None}
