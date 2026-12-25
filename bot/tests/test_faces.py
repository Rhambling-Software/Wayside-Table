"""Golden tests for every Discord post's face (lane 10, EXT-2, #736).

The journeys cannot see Discord (lane 10 survey §5), so these are EXT-2's
coverage: every drawn post, built from the same invented examples the dev
preview posts (``questboard_bot.face_fixtures``), pinned for its tone, title,
fields, footer and link — and checked to stand up with no link at all, as it
must on a server with no public address.

A change to a face should change this table on purpose, in the same commit.
"""

from datetime import datetime, timezone
from unittest.mock import AsyncMock, MagicMock

import discord
import pytest

from questboard_bot import faces
from questboard_bot.face_fixtures import (
    CAMPAIGN,
    GM,
    HOME_URL,
    SESSION_URL,
    VOICE_CHANNEL_ID,
    specimens,
    without_links,
)
from questboard_bot.preview import choose, heading, post_all
from tests.embeds import link_in, tone_of

NOW = datetime(2026, 9, 21, 12, 0, tzinfo=timezone.utc)
SESSION_AT = int(datetime(2026, 9, 24, 19, 0, tzinfo=timezone.utc).timestamp())
CLOSES = int(datetime(2026, 9, 23, 0, 0, tzinfo=timezone.utc).timestamp())
WHERE = f"<#{VOICE_CHANNEL_ID}>"
LINK = f"[Open in Wayside Table]({SESSION_URL})"
C = CAMPAIGN
T = "The Amberwake Council"

#: key → (tone, title, [field names], footer or None)
GOLDEN = {
    "proposed": ("accent", f"When should Session 14 be? · {T} · {C}", ["🇦", "🇧", "🇨"], faces.POLL_FOOTER),
    "time-added": ("accent", f"A time was added · Session 14 · {T}", [], C),
    "poll-closed": ("muted", f"Closed: When should Session 14 be? · {T} · {C}", ["🇦", "🇧", "🇨"], None),
    "confirmed": ("good", f"On: Session 14 · {T} · {C}", ["When", "Where"], faces.CONFIRMED_FOOTER),
    "confirmed-no-voice": ("good", f"On: Session 14 · {T} · {C}", ["When"], faces.CONFIRMED_FOOTER),
    "reminder": ("accent", f"In 1 hour: Session 14 · {T}", ["When", "Where", "Who's in"], C),
    "reminder-last-time": (
        "accent", f"Tomorrow: Session 14 · {T}",
        ["When", "Where", "Who's in", "Last time", "Open threads"], C,
    ),
    "cancelled": ("muted", f"Cancelled: Session 14 · {T}", [], C),
    "played": ("accent", f"Played: Session 14 · {T}", [], C),
    "played-ask": ("accent", f"Played: Session 14 · {T}", [], C),
    "short-handed": ("warn", f"Short-handed: Session 14 · {T}", ["When", "Where"], C),
    "audio-going": ("warn", f"Audio about to go · Session 6 · {T}", [], C),
    "revealed": ("reveal", "Revealed: Odile Marsh", [], C),
    "handout": ("reveal", "📎 A torn letter", [], C),
    "approved": ("good", f"The summary · Session 14 · {T}", [], f"Approved by Dana Whitlock. · {C}"),
    "votes-so-far": ("accent", f"Votes so far · Session 14 · {T}", ["🇦", "🇧", "🇨"], C),
    "connected": ("good", "Wayside Table is connected", [], None),
    "welcome": (
        "accent", "Wayside Table is here", ["This server's ID"],
        "Everyone runs /link so their reactions count. New commands can take up to "
        "1 hour to appear in Discord.",
    ),
    "recording": ("live", f"● Recording · Session 14 · {T}", [], None),
    "test-started": ("live", f"● Recording a test · {C}", [], None),
    "test-finished": ("muted", f"Test finished · {C}", [], None),
    "saved": ("good", f"Recording saved · Session 14 · {T}", [], None),
    "saved-damaged": ("warn", f"Recording saved · Session 14 · {T}", ["Check the audio"], None),
    "keys-late": ("warn", f"Not hearing the voice channel yet · Session 14 · {T}", [], None),
    "audio-trouble": ("warn", f"The audio isn't coming through clearly · Session 14 · {T}", [], None),
    "not-saving": ("warn", f"The recording isn't being saved · Session 14 · {T}", [], None),
    "rejoined": ("warn", f"Recording again · Session 14 · {T}", [], None),
    "cut-off": ("warn", f"Recording ended early · Session 14 · {T}", [], None),
    "limit": ("warn", f"Recording stopped · Session 14 · {T}", [], None),
    "nothing-recorded": ("muted", f"Nothing recorded · Session 14 · {T}", [], None),
    "not-sent-again": ("muted", f"Not sent again · Session 13 · {T}", [], None),
    "kept-not-sent": ("warn", f"Recording kept, not yet sent · Session 14 · {T}", [], None),
    "recording-problem": ("live", f"Recording problem · Session 14 · {T}", [], None),
    "recovered": ("good", f"Recovered · Session 14 · {T}", [], None),
    "recovered-not-sent": ("warn", f"Recovered, not yet sent · Session 14 · {T}", [], None),
    "nothing-to-recover": ("muted", f"Nothing to recover · Session 14 · {T}", [], None),
    "dm": ("accent", f"Session 14 is on · {C}", ["When", "Where"], faces.DM_FOOTER),
}

#: Descriptions pinned word for word: the ones D96, D101, D152 and D171 decided.
DESCRIPTIONS = {
    "time-added": (
        f"Dana Whitlock added **🇨 <t:{SESSION_AT + 5 * 86400 - 6 * 3600}:F>**. "
        "Votes already cast still count."
    ),
    "poll-closed": (
        f"Voting has closed: Session 14 is **<t:{SESSION_AT}:F>**. Wayside Table no "
        "longer counts reactions here."
    ),
    "cancelled": (
        f"Dana Whitlock canceled Session 14, planned for <t:{SESSION_AT}:F>: "
        "“Half of us are ill. Next week instead.”"
    ),
    "played": "3 hours 40 minutes. The summary follows once the GM has approved it.",
    "played-ask": (
        "**What went well, and what would you change?** Write 1 line each for Dana Whitlock. "
        f"It’s on your Home page in Wayside Table, and closes <t:{CLOSES}:R>."
    ),
    "short-handed": (
        "2 expected, and the campaign needs 3. The GM decides whether it goes ahead."
    ),
    "connected": (
        "Dana Whitlock sent this test. Posts for The Amberwake Accord will arrive here."
    ),
    "recording": (
        f"Dana Whitlock has started recording in {WHERE}. Each voice is kept as its "
        "own track."
    ),
    "saved": (
        "Five voices, 3 hours 40 minutes. Wayside Table has it, and "
        "I'll post the summary here once the GM approves it."
    ),
    "limit": (
        "It reached 6 hours, the longest this server records. I saved what I captured. "
        "The GM can start another with `/record start`."
    ),
    "test-started": (
        f"Dana Whitlock is testing the bot in {WHERE} for 30 seconds. Nothing from a "
        "test reaches the table."
    ),
    "test-finished": "The results are with Dana Whitlock in Wayside Table.",
}


@pytest.fixture(scope="module")
def by_key():
    return {s.key: s for s in specimens(NOW)}


def test_every_specimen_has_a_golden_row(by_key):
    """A new face without a row here is the failing test."""
    embedded = {k for k, s in by_key.items() if s.post().embed is not None}
    assert embedded == set(GOLDEN)
    assert set(by_key) == set(GOLDEN) | {"nudge"}


@pytest.mark.parametrize("key", sorted(GOLDEN))
def test_each_face(by_key, key):
    tone, title, field_names, footer = GOLDEN[key]
    specimen = by_key[key]
    embed = specimen.post().embed

    assert tone_of(embed) == tone
    assert embed.title == title
    assert [f.name for f in embed.fields if f.name != faces.LINK_FIELD_NAME] == field_names
    assert (embed.footer.text if embed.footer else None) == footer
    # One link, and only on the faces drawn with one. Home's when the post
    # asks for a star and a wish, since that is where they are answered.
    expected = f"[Open in Wayside Table]({HOME_URL})" if key == "played-ask" else LINK
    assert link_in(embed) == (expected if specimen.linked else None)
    if key in DESCRIPTIONS:
        assert embed.description == DESCRIPTIONS[key]


@pytest.mark.parametrize("key", sorted(GOLDEN))
def test_each_face_stands_without_a_public_address(by_key, key):
    """No link rather than a broken one (#391), and nothing else changes."""
    specimen = by_key[key]
    bare = specimen.render(without_links(specimen.extra)).embed
    full = specimen.post().embed
    assert link_in(bare) is None
    assert "](" not in (bare.description or "")
    assert bare.title == full.title
    assert [f.name for f in bare.fields] == [
        f.name for f in full.fields if f.name != faces.LINK_FIELD_NAME
    ]


def test_the_link_is_always_the_last_line(by_key):
    for key, specimen in by_key.items():
        embed = specimen.post().embed
        if embed is None or not specimen.linked:
            continue
        assert embed.fields[-1].name == faces.LINK_FIELD_NAME, key
        assert embed.fields[-1].inline is False, key


def test_times_are_discord_timestamps_in_each_readers_zone(by_key):
    """D17: When is a <t:…:F> stamp, never a time written out in one zone."""
    confirmed = by_key["confirmed"].post().embed
    assert {f.name: f.value for f in confirmed.fields}["When"] == f"<t:{SESSION_AT}:F>"
    reminder = by_key["reminder"].post().embed
    assert {f.name: f.value for f in reminder.fields}["When"] == (
        f"<t:{SESSION_AT}:F> · **<t:{SESSION_AT}:R>**"
    )


def test_where_is_the_voice_channel_as_a_mention(by_key):
    """D159: Discord draws the mention with its icon and current name."""
    embed = by_key["confirmed"].post().embed
    assert {f.name: f.value for f in embed.fields}["Where"] == WHERE


def test_who_is_in_names_only_the_answers_given(by_key):
    embed = by_key["reminder"].post().embed
    assert {f.name: f.value for f in embed.fields}["Who's in"] == (
        "Priya, Tomás, Dana Whitlock · Ines maybe"
    )


def test_the_approved_post_carries_the_summary(by_key):
    """D96: the only summary post, so it is the one that carries it."""
    embed = by_key["approved"].post().embed
    assert embed.description.startswith("The party reached Kettlebridge")


def test_played_never_carries_a_summary():
    embed = faces.played({"number": 14, "summary": "S"}, "approved")
    assert embed.description == "Its summary is in Wayside Table."


def test_a_session_played_without_the_bot_promises_nothing():
    embed = faces.played({"number": 14}, None)
    assert embed.description is None


ASK = {"url": HOME_URL, "closes_at": "2026-09-23T00:00:00+00:00", "gm_name": GM}


def test_played_asks_for_a_star_and_a_wish_after_what_it_says_of_the_summary():
    """#1255: its own paragraph, after the length and the summary line."""
    embed = faces.played(
        {"number": 14, "duration_s": 3600, "session_url": SESSION_URL, "stars_wishes": ASK},
        "awaiting_approval",
    )
    first, second = embed.description.split("\n\n")
    assert first == "1 hour. The summary follows once the GM has approved it."
    assert second.startswith("**What went well, and what would you change?** Write 1 line each for Dana Whitlock.")
    assert link_in(embed) == f"[Open in Wayside Table]({HOME_URL})"


def test_no_ask_without_somewhere_to_answer_it():
    """No usable Home link, no ask, and the post links to the session as before."""
    for url in (None, "", "javascript:alert(1)", "https://questboard.example/x y"):
        embed = faces.played(
            {"number": 14, "session_url": SESSION_URL, "stars_wishes": {**ASK, "url": url}},
            None,
        )
        assert embed.description is None, url
        assert link_in(embed) == LINK, url


def test_the_ask_names_no_one_when_the_campaign_has_no_gm():
    line, _home = faces.stars_wishes({**ASK, "gm_name": None})
    assert line.startswith("**What went well, and what would you change?** Write 1 line each.")


def test_the_gm_name_in_the_ask_is_a_plain_name():
    """#1166: a name typed by a person cannot ping, link or format."""
    line, _home = faces.stars_wishes({**ASK, "gm_name": "@everyone [x](https://evil.example)"})
    assert "@" not in line and "](" not in line


def test_an_unreadable_closing_time_drops_only_the_time():
    line, _home = faces.stars_wishes({**ASK, "closes_at": "soon"})
    assert line.endswith("It’s on your Home page in Wayside Table.")
    assert "<t:" not in line


def test_a_handout_says_why_nothing_is_attached_and_still_links_last():
    """#896: the one thing the handler adds to a handout's face is why the
    file is missing — and the link stays the last line even then."""
    note = "This file is too large to attach. Read it in Wayside Table."
    embed = faces.handout({"title": "A torn letter", "url": SESSION_URL}, note=note)
    assert embed.title == "📎 A torn letter"
    assert embed.description.startswith(note)
    assert link_in(embed) == LINK


def test_a_handout_with_no_title_is_still_a_handout():
    assert faces.handout({}).title == "📎 A handout"


def test_the_nudge_is_a_line_of_mentions_not_an_embed(by_key):
    post = by_key["nudge"].post()
    assert post.embed is None
    stamp = int(datetime(2026, 9, 22, 12, 0, tzinfo=timezone.utc).timestamp())
    assert post.content == (
        "<@100000000000000101> <@100000000000000102> Voting on Session 14 closes "
        f"<t:{stamp}:R>. Which times work? [Vote in Wayside Table]({SESSION_URL})\n"
        "1 other hasn't linked Discord: `/link` connects your account, so your reactions count."
    )


def test_the_nudge_links_the_poll_itself_when_it_knows_it():
    text = faces.vote_nudge({"number": 14}, "https://discord.com/channels/1/2/3")
    assert text.endswith("[The poll](https://discord.com/channels/1/2/3)")


def test_the_dm_carries_no_campaign_content(by_key):
    """D152: the bell's line, the time, Where, a link — and nothing else."""
    embed = by_key["dm"].post().embed
    assert embed.description is None


@pytest.mark.parametrize(
    "extra, name",
    [
        ({"number": 14, "title": "The Amberwake Council"}, "Session 14"),
        ({"title": "The Amberwake Council"}, "The Amberwake Council"),
        ({"title": "Untitled session"}, "the session"),
        ({"number": True, "title": "T"}, "T"),
        ({}, "the session"),
    ],
)
def test_session_name(extra, name):
    assert faces.session_name(extra) == name


def test_six_tones_that_are_all_different():
    assert len(set(faces.TONES.values())) == len(faces.TONES) == 6


def test_an_oversized_summary_still_fits_discord():
    embed = faces.approved({"number": 14, "summary": "x" * 9000})
    assert len(embed.description) <= 4096


def test_the_approved_post_names_the_line_of_the_night():
    plain = faces.approved({"top_quote": {"text": "Hi", "speaker": "Ana"}})
    best = faces.approved({"top_quote": {"text": "Hi", "speaker": "Ana", "is_best": True}})
    assert [f.name for f in plain.fields] == ["Quote of the session"]
    assert [f.name for f in best.fields] == ["Line of the night"]


# ── The dev preview (D164, O17) ───────────────────────────────────────────────


def test_the_preview_refuses_a_key_it_does_not_know():
    with pytest.raises(SystemExit, match="No such post: nope"):
        choose(specimens(NOW), ["nope"])


async def test_the_preview_posts_each_face_under_its_row_and_pings_nobody(by_key):
    channel = MagicMock()
    message = MagicMock()
    message.add_reaction = AsyncMock()
    channel.send = AsyncMock(return_value=message)
    chosen = choose(list(by_key.values()), ["confirmed", "nudge"])

    import questboard_bot.preview as preview

    preview._PAUSE_SECONDS = 0
    assert await post_all(channel, chosen) == 2

    first, second = channel.send.await_args_list
    assert first.kwargs["content"] == heading(by_key["confirmed"])
    assert first.kwargs["embed"].title == f"On: Session 14 · {T} · {C}"
    assert first.kwargs["allowed_mentions"].users is False
    assert second.kwargs["embed"] is None
    assert second.kwargs["content"].startswith(heading(by_key["nudge"]) + "\n<@")
    # The confirmed post's ✅ ❌ ❔, so it looks as it will.
    assert [c.args[0] for c in message.add_reaction.await_args_list] == [
        "✅", "❌", "❔",
    ]


def test_the_preview_only_lists_without_a_channel(capsys):
    from questboard_bot.preview import main

    assert main(["--list"]) == 0
    out = capsys.readouterr().out
    assert "confirmed" in out and "EX-022" in out


def test_every_tone_is_a_discord_colour():
    for value in faces.TONES.values():
        assert isinstance(discord.Colour(value), discord.Colour)


def test_a_one_shots_premise_rides_on_its_poll_and_on_post():
    """#1519: the backend sends a one-shot's premise with its first session."""
    from questboard_bot import faces

    extra = {"campaign_name": "Honey Heist", "premise": "Five bears, one honey vault."}
    for embed in (faces.poll(extra, []), faces.confirmed({**extra, "confirmed_time": "2026-12-20T19:00:00+00:00"})):
        premise = [f for f in embed.fields if f.name == faces.PREMISE_FIELD]
        assert premise and premise[0].value == "Five bears, one honey vault."
        assert premise[0].inline is False


def test_no_premise_no_field():
    from questboard_bot import faces

    embed = faces.confirmed({"campaign_name": "A Long One", "confirmed_time": "2026-12-20T19:00:00+00:00"})
    assert not [f for f in embed.fields if f.name == faces.PREMISE_FIELD]
