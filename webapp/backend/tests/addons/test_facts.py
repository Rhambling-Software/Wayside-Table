"""What an add-on can read about accounts and campaigns, and do to them (#1145)."""

import uuid
from datetime import datetime, timezone
from unittest.mock import patch

import pytest

from app.addons import api
from app.config import settings
from app.models.session import SessionStatus
from app.services import settings_service
from app.services.settings_service import SmtpConfig

SMTP = SmtpConfig("mail", 587, "", "", "table@example.com", True)


async def test_an_account_is_written_to_where_it_signs_in(db, player_user):
    player_user.display_name_override = "Wes"
    player_user.email = "from-the-provider@example.com"
    await db.commit()
    facts = (await api.accounts(db, [player_user.id, uuid.uuid4()]))[player_user.id]
    assert (facts.name, facts.email) == ("Wes", "from-the-provider@example.com")
    player_user.sign_in_email = "wes@example.com"
    await db.commit()
    facts = (await api.accounts(db, [player_user.id]))[player_user.id]
    assert facts.email == "wes@example.com"
    assert await api.accounts(db, []) == {}


async def test_accounts_are_found_by_name_or_address(db, player_user, gm_user):
    player_user.display_name_override = "100% Wes"
    player_user.sign_in_email = "wes@example.com"
    await db.commit()
    for text in ("% wes", "WES@", " wes "):
        assert [a.id for a in await api.find_accounts(db, text)] == [player_user.id]
    # Not a wildcard, and nothing asked for is nothing found.
    assert await api.find_accounts(db, "_00%") == []
    assert await api.find_accounts(db, "  ") == []


async def test_a_campaigns_facts(db, campaign, gm_user, player_user, confirmed_session):
    played = datetime(2026, 12, 1, 19, tzinfo=timezone.utc)
    confirmed_session.status = SessionStatus.completed
    confirmed_session.confirmed_time = played
    await db.commit()
    (facts,) = await api.campaigns(db, owner_ids=[campaign.owner_id])
    assert (facts.id, facts.name) == (campaign.id, campaign.name)
    assert facts.last_played_at == played
    assert facts.owner_is_gm == (campaign.owner_id == gm_user.id)
    assert gm_user.effective_display_name in facts.gms
    assert (facts.is_archived, facts.is_trashed) == (False, False)
    assert await api.campaigns(db, ids=[campaign.id]) == [facts]
    assert await api.campaigns(db, ids=[]) == []


@pytest.mark.parametrize("wrong", [{}, {"ids": [], "owner_ids": []}])
async def test_campaigns_are_asked_for_one_way(db, wrong):
    with pytest.raises(TypeError):
        await api.campaigns(db, **wrong)


async def test_a_campaign_goes_to_the_trash_and_keeps_its_clock(db, campaign):
    await api.trash_campaign(db, campaign.id)
    since = campaign.deleted_at
    assert since is not None
    await api.trash_campaign(db, campaign.id)
    assert campaign.deleted_at == since
    assert (await api.campaigns(db, ids=[campaign.id]))[0].is_trashed
    await api.trash_campaign(db, uuid.uuid4())  # gone already


def test_a_page_has_its_whole_address(monkeypatch):
    monkeypatch.setattr(settings, "app_url", "https://table.example/")
    assert api.address("/addon/plan") == "https://table.example/addon/plan"


async def _send(db, account_id, **changed):
    return await api.send_email(
        db,
        account_id,
        **{
            "subject": "Dana’s news\r\nBcc: all@example.com",
            "paragraphs": ["Hollow <b>Ash</b>"],
            "why": "You own it.",
            "button": api.Action("Open it", "/addon/plan?a=1&b=2"),
            **changed,
        },
    )


async def test_an_email_is_the_apps_own_and_its_text_is_text(db, player_user):
    player_user.sign_in_email = "wes@example.com"
    await db.commit()
    with (
        patch.object(settings_service, "get_smtp_config", return_value=SMTP),
        patch("app.notifications.email.EmailNotificationBackend._deliver") as delivered,
    ):
        assert await _send(db, player_user.id)
        smtp, to, message = delivered.call_args.args
        assert (smtp, to) == (SMTP, "wes@example.com")
        assert delivered.call_args.kwargs["raise_on_failure"]
        assert message["Bcc"] is None
        html = message.get_payload()[1].get_payload(decode=True).decode()
        assert "Hollow &lt;b&gt;Ash" in html
        assert "/addon/plan?a=1&amp;b=2" in html
        with pytest.raises(ValueError):
            await _send(db, player_user.id, button=api.Action("Go", "//evil.example"))
        assert delivered.call_count == 1
        assert not await _send(db, uuid.uuid4())


async def test_a_server_without_email_says_it_sent_nothing(db, player_user):
    player_user.sign_in_email = "wes@example.com"
    await db.commit()
    assert not await _send(db, player_user.id)


async def test_who_owns_a_campaign(db, campaign, player_user):
    assert await api.campaign_owners(db) == [campaign.owner_id]
    await api.trash_campaign(db, campaign.id)
    assert await api.campaign_owners(db) == []


async def test_what_a_campaign_stores_and_its_limit(
    gm_client, db, campaign, gm_user, monkeypatch
):
    from app.addons import loader, storage
    from app.version import ADDON_API_VERSION

    (facts,) = await api.campaigns(db, ids=[campaign.id])
    assert gm_user.id in facts.gm_ids
    assert await api.stored_bytes(db, campaign.id) == 0

    async def answer(campaign_id):
        assert campaign_id == campaign.id
        return 1024

    async def breaks(campaign_id):
        raise RuntimeError

    url = f"/api/campaigns/{campaign.id}/stored-files"
    assert (await gm_client.get(url)).json()["limit_bytes"] is None
    for limit, shown in ((answer, 1024), (breaks, None)):
        addon = api.Addon(ADDON_API_VERSION, storage_limit=limit)
        monkeypatch.setattr(loader, "current", lambda addon=addon: addon)
        assert await storage.limit_of(campaign.id) == shown
        assert (await gm_client.get(url)).json()["limit_bytes"] == shown
