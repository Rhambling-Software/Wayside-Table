"""The pinging line of a nudge carries nothing a person typed (#1158).

Escaping user text for Discord's markdown parser is a losing game, so the
design does not try: the plain-text ``content`` is built only from validated
numeric ids, fixed words, the session number, a time the bot renders and links
the bot or backend made. The title, campaign name and display names ride in an
embed on the same message, where a mention pings nobody.
"""

from unittest.mock import AsyncMock

from questboard_bot import faces
from questboard_bot.cogs.notifications import NotificationsCog

SESSION_ID = "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee"
SESSION_URL = f"https://questboard.example.com/sessions/{SESSION_ID}"
BASES = ["https://questboard.example.com"]

HOSTILE = (
    "@everyone @here <@123> <@&456> [x](http://evil) `tick` \\\\ \\* "
    "\n# heading\n> quote\n-# small discord.gg/abc https://evil.example.org"
)


def _extra(**over) -> dict:
    return {
        "number": 14,
        "title": "The Amberwake Council",
        "campaign_name": "Westmarch",
        "confirmed_time": "2026-09-22T19:00:00+00:00",
        "discord_user_ids": ["101", "102"],
        "unlinked_names": ["Ines"],
        "closes_at": "2026-09-20T19:00:00+00:00",
        "session_url": SESSION_URL,
        **over,
    }


def _hostile(**over) -> dict:
    return _extra(
        title=HOSTILE, campaign_name=HOSTILE, unlinked_names=[HOSTILE], **over
    )


def test_the_rsvp_line_is_byte_identical_whatever_the_title_says():
    plain = faces.rsvp_nudge(_extra(), base_urls=BASES)
    assert faces.rsvp_nudge(_hostile(), base_urls=BASES) == plain


def test_the_vote_line_is_byte_identical_whatever_the_title_says():
    plain = faces.vote_nudge(_extra(), base_urls=BASES)
    assert faces.vote_nudge(_hostile(), base_urls=BASES) == plain
    assert faces.vote_nudge(_hostile(), "https://discord.com/channels/1/2/3") == (
        faces.vote_nudge(_extra(), "https://discord.com/channels/1/2/3")
    )


def test_even_with_no_number_the_title_never_enters_the_line():
    plain = faces.rsvp_nudge(_extra(number=None), base_urls=BASES)
    assert faces.rsvp_nudge(_hostile(number=None), base_urls=BASES) == plain
    assert "Are you in for the session" in plain


def test_the_line_has_only_ids_fixed_words_a_time_and_the_link():
    text = faces.rsvp_nudge(_extra(), base_urls=BASES)
    assert text == (
        "<@101> <@102> Are you in for Session 14, "
        "<t:1790103600:F>? "
        "React ✅ if you are in, ❌ if you are not, ❔ if you might. "
        f"Session page: <{SESSION_URL}>"
    )
    assert "\n" not in text and "!" not in text


def test_the_hostile_text_is_in_the_embed_where_it_pings_nobody():
    card = faces.nudge_card(_hostile(), what="answered")
    assert "@everyone" not in (card.description or "")  # defused in the embed too
    assert "everyone" in (card.description or "")
    assert card.fields and "Not linked yet" == card.fields[0].name


def test_only_numeric_ids_are_ever_mentioned():
    ids = ["101", "<@&456>", "@everyone", "12 34", "", "٣٣", "101"]
    assert faces.mention_ids({"discord_user_ids": ids}) == ["101"]
    text = faces.rsvp_nudge(_extra(discord_user_ids=ids))
    assert text.count("<@") == 1 and "<@101>" in text


def test_the_mention_list_is_capped_and_the_line_fits():
    ids = [str(10**17 + i) for i in range(60)]
    text = faces.rsvp_nudge(_extra(discord_user_ids=ids), base_urls=BASES)
    assert text.count("<@") == 40 and "and 20 more" in text
    assert len(text) <= 2000 and f"<{SESSION_URL}>" in text


def test_the_link_is_the_backends_on_our_host_and_wrapped():
    assert faces.safe_link(SESSION_URL, BASES) == f"<{SESSION_URL}>"
    assert f"Session page: <{SESSION_URL}>" in faces.rsvp_nudge(
        _extra(), base_urls=BASES
    )


def test_a_link_off_our_host_or_not_http_is_dropped():
    for bad in (
        "https://evil.example.org/sessions/1",
        "https://questboard.example.com.evil.org/x",
        "javascript:alert(1)",
        "ftp://questboard.example.com/x",
        "https://questboard.example.com/x y",
        "https://questboard.example.com/x>[y](http://evil)",
        "https://questboard.example.com/x\nhttp://evil",
        "https://questboard.example.com/" + "a" * 400,
        "",
        None,
    ):
        assert faces.safe_link(bad, BASES) is None, bad
    for text in (
        faces.rsvp_nudge(
            _extra(session_url="https://evil.example.org/x"), base_urls=BASES
        ),
        faces.vote_nudge(
            _extra(session_url="https://evil.example.org/x"), base_urls=BASES
        ),
    ):
        assert "evil" not in text


async def test_a_hostile_event_pings_exactly_the_validated_ids(bot, channel):
    cog = NotificationsCog(bot)
    cog._resolve_channel = AsyncMock(return_value=(channel, None))
    for event_type in ("rsvp_nudge", "session_vote_reminder"):
        channel.send.reset_mock()
        await cog.on_bot_notify(
            {
                "event_type": event_type,
                "session_id": SESSION_ID,
                "campaign_id": "11111111-2222-3333-4444-555555555555",
                "guild_id": "777666555444333222",
                "channel_id": "999888777666555444",
                "extra": _hostile(
                    discord_user_ids=["101", "<@&456>", "@everyone", "102"]
                ),
            }
        )
        kwargs = channel.send.call_args.kwargs
        allowed = kwargs["allowed_mentions"]
        assert allowed.everyone is False and allowed.roles is False
        assert [u.id for u in allowed.users] == [101, 102]
        assert "@everyone" not in kwargs["content"]
        assert "evil" not in kwargs["content"] and "<@&" not in kwargs["content"]
        assert kwargs["embed"] is not None
