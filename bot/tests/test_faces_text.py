"""Where text a person wrote may land in a post (#1166), and the campaign's
zone on every session time (#1167).

``ROWS`` lists every public function in ``faces`` against the three kinds of
text that can reach it, where each lands (title, description, field, none), and
the rule in the header of ``faces.py`` that guards it. A function added to
``faces`` without a row fails ``test_every_face_has_a_row``.

Each row is then run against hostile strings, and the check follows from the
landing, not from a list of what to look for:

* **n**, a person's name: in a description or field it must come out exactly as
  ``plain_name`` of it would (rule 2); in a title or footer it may be anything,
  so the body must be unaffected.
* **p**, GM-written prose: trusted in a description or field (rule 3), so it
  must arrive as written, collapsed to one line where the row says so.
* **t**, text that lands only in a title or footer (rule 5): the body must be
  unaffected.
* **none**: the output must be identical for hostile and benign input (rule 1).
"""

from __future__ import annotations

import inspect
from dataclasses import dataclass
from datetime import datetime, timezone

import discord
import pytest

from questboard_bot import faces

URL = "https://questboard.example.com/sessions/abc"
AT = "2026-10-13T18:00:00+00:00"
UNIX = int(datetime(2026, 10, 13, 18, 0, tzinfo=timezone.utc).timestamp())

HOSTILE = [
    "@everyone <@123> <@&456> [x](http://evil) `tick` *b* _i_ ~s~ ||sp|| > q # h\nnext",
    "Dana‮⁦evil​‍⁩ [a](<http://e>)",
    "line one\n\nline two\r\n> quote\n```code```",
    "<@1><@2><#3>" + "z" * 300,
]
BENIGN = "x"


@pytest.fixture(autouse=True)
def _no_app_host():
    faces.set_app_host(None)
    yield
    faces.set_app_host(None)


def _extra(**over) -> dict:
    return {
        "confirmed_time": AT,
        "session_url": URL,
        "timezone": "Europe/Berlin",
        **over,
    }


def _poll_embed(**over) -> discord.Embed:
    return faces.poll(_extra(**over), [("🇦", AT)])


@dataclass
class Row:
    build: object  # (n, p, t) -> str | discord.Embed
    n: str = "none"
    p: str = "none"
    t: str = "none"
    p_oneline: bool = False
    why: str = ""
    helper: bool = False


def _helper(why: str) -> Row:
    return Row(build=None, helper=True, why=why)


ROWS: dict[str, Row] = {
    # ── helpers: they return a piece, the caller places it ───────────────────
    "session_name": _helper("a title or number; callers put it in a title, or in a description as GM prose"),
    "plain_name": _helper("rule 2 itself; tested below"),
    "one_line": _helper("rule 3's guard; tested below"),
    "story_range": _helper("the calendar's names as an allow-list (#126); tested below"),
    "set_app_host": _helper("configuration"),
    "safe_url": _helper("rule 4 itself; tested below"),
    "epoch": _helper("a number"),
    "when": _helper("a time; tested below"),
    "where": _helper("a channel mention of digits"),
    "premise_of": _helper("the GM's premise, trimmed to a field; poll and confirmed place it (#1519)"),
    "link_of": _helper("passes safe_url"),
    "duration_phrase": _helper("a number"),
    "voices_phrase": _helper("a number"),
    "damaged_audio_sentence": _helper("names pass through plain_name; tested in test_capture_health"),
    "reminder_lead": _helper("fixed words"),
    "face": _helper("the shape; its link goes through safe_url, tested below"),
    "tone_of": _helper("reads a colour"),
    "link_in": _helper("reads the link field"),
    "session_heading": _helper(
        "the number and the session's title, for an EMBED TITLE only (#1184, rule 5); tested below"
    ),
    "title_after": _helper("the session's title after a numbered question, for an EMBED TITLE only (#1184)"),
    "recording_label": _helper("session_heading for a recording post's title"),
    "recording_number": _helper("a recording label cut back to the number, for a description"),
    # ── names of people (rule 2) ─────────────────────────────────────────────
    "names_list": Row(lambda n, p, t: faces.names_list([n, n]), n="description"),
    "who_is_in": Row(
        lambda n, p, t: faces.who_is_in({"rsvp": {"yes": [n], "maybe": [n]}}),
        n="field",
    ),
    # ── posts that ping hold no person-written text (rule 1) ─────────────────
    "vote_nudge": Row(
        lambda n, p, t: faces.vote_nudge(
            _extra(
                title=t,
                campaign_name=t,
                unlinked_names=[n],
                discord_user_ids=["101", n],
                session_url=URL,
            ),
            None,
        ),
        why="rule 1",
    ),
    "rsvp_nudge": Row(
        lambda n, p, t: faces.rsvp_nudge(
            _extra(title=t, campaign_name=t, unlinked_names=[n], unlinked_count=3,
                discord_user_ids=["101", n])
        ),
        why="rule 1",
    ),
    # ── embeds ────────────────────────────────────────────────────────────────
    "poll": Row(
        lambda n, p, t: faces.poll(_extra(title=t, campaign_name=t, premise=p), [("🇦", AT)]),
        p="field",
        t="title",
        why="the session's title lands in the embed title, after the number (#1184); "
        "a one-shot's premise, the GM's prose, in its own field (#1519)",
    ),
    "closed_poll": Row(
        lambda n, p, t: faces.closed_poll(
            _poll_embed(), _extra(title=p, campaign_name=t)
        ),
        p="description",
        t="title",
        p_oneline=False,
        why="the session's title lands in the embed title, after the number (#1184)",
    ),
    "time_added": Row(
        lambda n, p, t: faces.time_added(
            _extra(title=t, campaign_name=t, added_by=n), "🇦", AT
        ),
        n="description",
        t="title",
        why="the session's title lands in the embed title, after the number (#1184)",
    ),
    "confirmed": Row(
        lambda n, p, t: faces.confirmed(_extra(title=t, campaign_name=t, premise=p)),
        p="field",
        t="title",
        why="the session's title lands in the embed title, after the number (#1184); "
        "a one-shot's premise, the GM's prose, in its own field (#1519)",
    ),
    "reminder": Row(
        lambda n, p, t: faces.reminder(
            _extra(
                title=t,
                campaign_name=t,
                rsvp={"yes": [n], "maybe": [n]},
                recap_excerpt=p,
                open_threads=[p],
            )
        ),
        n="field",
        p="field",
        t="title",
        p_oneline=False,
        why="the session's title lands in the embed title, after the number (#1184)",
    ),
    "cancelled": Row(
        lambda n, p, t: faces.cancelled(
            _extra(title=p, campaign_name=t, cancelled_by=n, reason=p)
        ),
        n="description",
        p="description",
        t="title",
        p_oneline=True,
        why="the session's title lands in the embed title, after the number (#1184)",
    ),
    "played": Row(
        lambda n, p, t: faces.played(_extra(title=t, campaign_name=t), "approved"),
        t="title",
        why="the session's title lands in the embed title, after the number (#1184)",
    ),
    "stars_wishes": Row(
        lambda n, p, t: faces.stars_wishes({"url": URL, "closes_at": AT, "gm_name": n})[0],
        n="description",
        why="the GM's name, in the line the Played post adds to its description (#1255)",
    ),
    "at_risk": Row(
        lambda n, p, t: faces.at_risk(_extra(title=t, campaign_name=t)), t="title",
        why="the session's title lands in the embed title, after the number (#1184)",
    ),
    "audio_going": Row(
        lambda n, p, t: faces.audio_going(_extra(title=p, campaign_name=t, deletion_at=AT)),
        p="description",
        t="title",
        why="the session's title lands in the embed title, after the number (#1184)",
    ),
    "revealed": Row(
        lambda n, p, t: faces.revealed(_extra(title=t, campaign_name=t, player_text=p)),
        p="description",
        t="title",
    ),
    "handout": Row(
        lambda n, p, t: faces.handout(_extra(title=t, campaign_name=t)), t="title"
    ),
    "approved": Row(
        lambda n, p, t: faces.approved(
            _extra(
                title=t,
                campaign_name=t,
                summary=p,
                top_quote={"text": p, "speaker": n},
                approved_by=t,
            )
        ),
        n="field",
        p="description",
        t="title",
        why="the session's title lands in the embed title, after the number (#1184)",
    ),
    "connected": Row(
        lambda n, p, t: faces.connected(_extra(sent_by=n, campaign_name=p)),
        n="description",
        p="description",
    ),
    "vote_counts": Row(
        lambda n, p, t: faces.vote_counts(
            _extra(title=t, campaign_name=t), [("🇦", AT, 2, 1)]
        ),
        t="title",
        why="the session's title lands in the embed title, after the number (#1184)",
    ),
    "notification_dm": Row(
        lambda n, p, t: faces.notification_dm(_extra(line=t, campaign_name=t, when=AT)),
        t="title",
    ),
    "welcome": Row(lambda n, p, t: faces.welcome(1234)),
    "recording_started": Row(
        lambda n, p, t: faces.recording_started(t, "<#1>", n),
        n="description",
        t="title",
        why="the session's title lands in the embed title, after the number (#1184)",
    ),
    "test_started": Row(
        lambda n, p, t: faces.test_started(n, t, "<#1>", 30),
        n="description",
        t="title",
    ),
    "test_finished": Row(
        lambda n, p, t: faces.test_finished(n, t), n="description", t="title"
    ),
    "limit_reached": Row(lambda n, p, t: faces.limit_reached(t, 4), t="title", why="the session's title lands in the embed title, after the number (#1184)"),
    "cannot_hear_yet": Row(lambda n, p, t: faces.cannot_hear_yet(t), t="title", why="the session's title lands in the embed title, after the number (#1502)"),
    "audio_trouble": Row(lambda n, p, t: faces.audio_trouble(t), t="title", why="the session's title lands in the embed title, after the number (#1502)"),
    "audio_not_saving": Row(lambda n, p, t: faces.audio_not_saving(t), t="title", why="the session's title lands in the embed title, after the number (#1614)"),
    "recording_rejoined": Row(lambda n, p, t: faces.recording_rejoined(t, 130.0), t="title", why="the session's title lands in the embed title, after the number (D411)"),
    "recording_cut_off": Row(lambda n, p, t: faces.recording_cut_off(t), t="title", why="the session's title lands in the embed title, after the number (#1614)"),
    "recording_saved": Row(lambda n, p, t: faces.recording_saved(t, 3, 600), t="title", why="the session's title lands in the embed title, after the number (#1184)"),
    "nothing_recorded": Row(lambda n, p, t: faces.nothing_recorded(t), t="title", why="the session's title lands in the embed title, after the number (#1184)"),
    "not_sent_again": Row(
        lambda n, p, t: faces.not_sent_again(p, URL), p="description", t="title",
        why="the session's title lands in the embed title, after the number (#1184)",
    ),
    "kept_not_sent": Row(lambda n, p, t: faces.kept_not_sent(t), t="title", why="the session's title lands in the embed title, after the number (#1184)"),
    "recording_problem": Row(lambda n, p, t: faces.recording_problem(t, "Try again."), t="title", why="the session's title lands in the embed title, after the number (#1184)"),
    "recovered": Row(lambda n, p, t: faces.recovered(t), t="title", why="the session's title lands in the embed title, after the number (#1184)"),
    "recovered_not_sent": Row(lambda n, p, t: faces.recovered_not_sent(t), t="title", why="the session's title lands in the embed title, after the number (#1184)"),
    "nothing_to_recover": Row(lambda n, p, t: faces.nothing_to_recover(t), t="title", why="the session's title lands in the embed title, after the number (#1184)"),
}


def _public_functions() -> set[str]:
    return {
        name
        for name, fn in inspect.getmembers(faces, inspect.isfunction)
        if fn.__module__ == faces.__name__ and not name.startswith("_")
    }


def _body(out) -> str:
    """What a reader sees outside the title and footer."""
    if isinstance(out, str):
        return out
    parts = [out.description or ""]
    for f in out.fields:
        parts.append(f"{f.name}\n{f.value}")
    return "\n".join(parts)


def _full(out) -> str:
    if isinstance(out, str):
        return out
    footer = out.footer.text if out.footer and out.footer.text else ""
    return f"{out.title}\n{_body(out)}\n{footer}"


def test_every_face_has_a_row():
    public = _public_functions()
    assert public - set(ROWS) == set(), (
        "add a row to ROWS for each new function in faces.py, saying where "
        "person-written text lands in it and which rule guards it"
    )
    assert set(ROWS) - public == set(), "a row names a function faces no longer has"


def test_helpers_say_why_they_hold_no_text_of_their_own():
    for name, row in ROWS.items():
        if row.helper:
            assert row.why, name


ROLE_PLACES = {"title", "description", "field", "none"}
BUILT = [(name, row) for name, row in ROWS.items() if not row.helper]


@pytest.mark.parametrize("name, row", BUILT, ids=[n for n, _ in BUILT])
def test_rows_name_real_places(name, row):
    assert {row.n, row.p, row.t} <= ROLE_PLACES


@pytest.mark.parametrize("hostile", HOSTILE)
@pytest.mark.parametrize("name, row", BUILT, ids=[n for n, _ in BUILT])
def test_a_names_text_lands_only_as_plain_name_allows(name, row, hostile):
    cleaned = faces.plain_name(hostile)
    got = row.build(hostile, BENIGN, BENIGN)
    if row.n in ("description", "field"):
        assert _body(got) == _body(row.build(cleaned, BENIGN, BENIGN)), name
    elif row.n == "none":
        assert _full(got) == _full(row.build(BENIGN, BENIGN, BENIGN)), name


@pytest.mark.parametrize("hostile", HOSTILE)
@pytest.mark.parametrize("name, row", BUILT, ids=[n for n, _ in BUILT])
def test_gm_prose_is_trusted_where_declared_and_nowhere_else(name, row, hostile):
    got = row.build(BENIGN, hostile, BENIGN)
    if row.p in ("description", "field"):
        want = faces.one_line(hostile) if row.p_oneline else hostile
        # [1:]: a face may capitalise the first letter of a sentence.
        assert want.strip()[1:] in _body(got), name
    else:
        assert _full(got) == _full(row.build(BENIGN, BENIGN, BENIGN)), name


@pytest.mark.parametrize("hostile", HOSTILE)
@pytest.mark.parametrize("name, row", BUILT, ids=[n for n, _ in BUILT])
def test_title_and_footer_text_never_reaches_the_body(name, row, hostile):
    got = row.build(BENIGN, BENIGN, hostile)
    if row.t == "title":
        assert _body(got) == _body(row.build(BENIGN, BENIGN, BENIGN)), name
        if not isinstance(got, str):
            assert len(got.title) <= 256
    else:
        assert _full(got) == _full(row.build(BENIGN, BENIGN, BENIGN)), name


@pytest.mark.parametrize("name, row", [(n, r) for n, r in BUILT if r.build])
def test_the_pinging_posts_hold_no_person_written_text_at_all(name, row):
    if name not in ("vote_nudge", "rsvp_nudge"):
        pytest.skip("not a plain-text post")
    for h in HOSTILE:
        out = row.build(h, h, h)
        assert isinstance(out, str)
        assert out == row.build(BENIGN, BENIGN, BENIGN), name
        assert "everyone" not in out and "evil" not in out


# ── plain_name (rule 2) ──────────────────────────────────────────────────────


@pytest.mark.parametrize(
    "raw, want",
    [
        ("Dana", "Dana"),
        ("Tomás Ñandú", "Tomás Ñandú"),
        ("Priya K. O'Neil-Smith", "Priya K. O'Neil-Smith"),
        ("O’Neil", "O'Neil"),
        ("李雷 7", "李雷 7"),
        ("नमस्ते", "नमस्ते"),
        ("@everyone", "everyone"),
        ("<@1>", "1"),
        ("[x](http://e)", "xhttpe"),
        ("`tick`", "tick"),
        ("*_~|>#", "Someone"),
        ("a\nb\t\tc", "a b c"),
        ("Dana‮evil", "Danaevil"),
        ("a​b‍c﻿", "abc"),
        ("", "Someone"),
        (None, "Someone"),
        ("   ", "Someone"),
        ("🎲🎲", "Someone"),
    ],
)
def test_plain_name_keeps_names_and_drops_the_rest(raw, want):
    assert faces.plain_name(raw) == want


def test_plain_name_is_capped_and_trimmed():
    out = faces.plain_name("a" * 100)
    assert out == "a" * 40
    assert faces.plain_name("a" * 39 + " " + "b" * 20) == "a" * 39


def test_plain_name_limits_a_stack_of_combining_marks():
    assert len(faces.plain_name("e" + "́" * 30)) <= 4


def test_one_line_collapses_whitespace_only():
    assert faces.one_line("a \n\n b\t**c**") == "a b **c**"


# ── the link (rule 4) ────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    "bad",
    [
        "javascript:alert(1)",
        "ftp://x.example/a",
        "https://questboard.example.com/a b",
        "https://questboard.example.com/a\nb",
        "https://questboard.example.com/<x>",
        "https://questboard.example.com/a)[b](http://evil",
        "https://questboard.example.com/[x]",
        "https://questboard.example.com/" + "a" * 300,
        "",
        None,
    ],
)
def test_safe_url_refuses_what_could_break_out_of_a_link(bad):
    assert faces.safe_url(bad) is None


def test_safe_url_passes_a_plain_link_unchanged():
    assert faces.safe_url(URL) == URL


def test_safe_url_holds_the_apps_host_when_it_is_known():
    faces.set_app_host("https://questboard.example.com")
    assert faces.safe_url(URL) == URL
    assert faces.safe_url("https://evil.example.org/sessions/abc") is None
    assert faces.safe_url("https://questboard.example.com.evil.org/x") is None


def test_a_link_that_fails_leaves_the_field_off_and_the_post_on():
    embed = faces.confirmed(_extra(session_url="https://questboard.example.com/a b"))
    assert faces.link_in(embed) is None
    assert embed.title.startswith("On:")


def test_the_nudge_and_the_embeds_share_the_validator():
    bad = "https://questboard.example.com/a)(b"
    assert "Answer here" not in faces.rsvp_nudge(_extra(session_url=bad))
    assert faces.link_in(faces.confirmed(_extra(session_url=bad))) is None


# ── the vote reminder (rule 1) ───────────────────────────────────────────────


def test_the_vote_reminder_names_the_session_by_number_and_counts_the_unlinked():
    text = faces.vote_nudge(
        {
            "number": 14,
            "title": "@everyone",
            "discord_user_ids": ["101"],
            "unlinked_names": ["Ines", "Wes"],
        }
    )
    assert text.startswith("<@101> Voting on Session 14 is still open.")
    assert text.endswith(
        "\n2 others haven't linked Discord: `/link` connects your account, so "
        "your reactions count."
    )
    assert "Ines" not in text and "everyone" not in text


def test_one_unlinked_person_reads_in_the_singular():
    text = faces.vote_nudge({"number": 14, "unlinked_names": ["Ines"]})
    assert "\n1 other hasn't linked Discord: `/link`" in text


def test_without_a_number_the_vote_reminder_never_falls_back_to_the_title():
    text = faces.vote_nudge({"title": "The Amberwake Council"})
    assert "the next session" in text and "Amberwake" not in text


# ── the campaign's zone (#1167) ──────────────────────────────────────────────

BERLIN = f"Tuesday 13 October at 8:00 pm CEST (<t:{UNIX}:t> your time)"


def test_the_time_reads_in_the_campaigns_zone_with_the_readers_beside_it():
    assert faces.when(AT, zone="Europe/Berlin") == BERLIN


def test_the_relative_time_is_kept():
    assert faces.when(AT, relative=True, zone="Europe/Berlin") == (
        f"{BERLIN} · **<t:{UNIX}:R>**"
    )


@pytest.mark.parametrize("bad", [None, "", "Mars/Olympus", "../../etc/passwd", "<@1> [x](y)", 5])
def test_a_missing_or_unknown_zone_falls_back_to_discords_own_time(bad):
    assert faces.when(AT, zone=bad) == f"<t:{UNIX}:F>"


def test_a_numeric_abbreviation_is_shown_as_utc_plus_hours():
    assert "9:00 pm UTC+3 (" in faces.when(AT, zone="Europe/Istanbul")


def test_every_face_that_shows_a_session_time_names_the_zone():
    extra = _extra(number=14)
    seen = {
        "confirmed": faces.confirmed(extra),
        "reminder": faces.reminder(extra),
        "at_risk": faces.at_risk(extra),
        "cancelled": faces.cancelled(extra),
        "time_added": faces.time_added(extra, "🇦", AT),
        "closed_poll": faces.closed_poll(_poll_embed(), extra),
        "vote_counts": faces.vote_counts(extra, [("🇦", AT, 1, 0)]),
        "notification_dm": faces.notification_dm({**extra, "when": AT}),
        "poll": faces.poll(extra, [("🇦", AT)]),
    }
    for name, embed in seen.items():
        assert BERLIN in _body(embed), name
    assert BERLIN in faces.rsvp_nudge(extra)


def test_without_a_zone_every_face_keeps_discords_own_timestamp():
    extra = _extra(number=14)
    del extra["timezone"]
    for embed in (faces.confirmed(extra), faces.reminder(extra), faces.at_risk(extra)):
        assert f"<t:{UNIX}:F>" in _body(embed)
        assert "your time" not in _body(embed)


def test_the_reminders_relative_time_follows_the_zoned_one():
    body = _body(faces.reminder(_extra(number=14)))
    assert f"{BERLIN} · **<t:{UNIX}:R>**" in body


def test_a_ten_slot_poll_carries_the_bracket_on_every_line_inside_the_limits():
    slots = [(f"E{i}", AT) for i in range(10)]
    embed = faces.poll(_extra(number=14, campaign_name="Westmarch"), slots)
    values = [f.value for f in embed.fields if f.name != faces.LINK_FIELD_NAME]
    assert len(values) == 10
    assert all(BERLIN == v for v in values)
    assert all(len(v) <= 1024 for v in values)
    assert len(embed.fields) <= 25
    assert len(_full(embed)) < 6000
    assert all(not f.inline for f in embed.fields)


def test_a_closed_poll_keeps_the_zoned_lines_of_the_poll_it_closes():
    extra = _extra(number=14)
    closed = faces.closed_poll(faces.poll(extra, [("🇦", AT)]), extra)
    assert BERLIN in [f.value for f in closed.fields]


# ── the session's title in an embed title (#1184, D304) ─────────────────────

TITLE = "The Lantern Market at Dusk"


def test_the_heading_is_the_number_then_the_title():
    assert faces.session_heading({"number": 14, "title": TITLE}) == (
        f"Session 14 · {TITLE}"
    )


def test_a_reminder_title_reads_as_the_owner_asked():
    embed = faces.reminder(_extra(number=14, title=TITLE, hours_until=1))
    assert embed.title == f"In 1 hour: Session 14 · {TITLE}"


@pytest.mark.parametrize(
    "title", [None, "", "   ", "Untitled session", "Session 14", "\n \t"]
)
def test_no_title_or_a_placeholder_leaves_just_the_number(title):
    assert faces.session_heading({"number": 14, "title": title}) == "Session 14"
    assert faces.session_heading({"number": 14}) == "Session 14"


@pytest.mark.parametrize("extra", [{}, {"title": TITLE}, {"title": "Untitled session"}])
def test_with_no_number_the_heading_is_exactly_the_session_name(extra):
    assert faces.session_heading(extra) == faces.session_name(extra)


def test_a_multi_line_title_is_one_line():
    got = faces.session_heading({"number": 14, "title": "Maps\n\nand   Beds\r\n> q"})
    assert got == "Session 14 · Maps and Beds > q"


def test_a_long_title_is_cut_so_the_whole_embed_title_fits():
    embed = faces.reminder(_extra(number=14, title="w" * 400, hours_until=1))
    assert embed.title.startswith("In 1 hour: Session 14 · w")
    assert embed.title.endswith("…")
    assert len(embed.title) == 256


@pytest.mark.parametrize("campaign", ["Amberwake", "c" * 120, "c" * 400])
def test_a_long_title_and_a_campaign_name_still_fit_and_keep_kind_and_number(campaign):
    extra = _extra(number=14, title="w" * 400, campaign_name=campaign)
    for embed in (faces.confirmed(extra), faces.poll(extra, [("🇦", AT)])):
        assert len(embed.title) <= 256
        assert "Session 14" in embed.title
    assert faces.confirmed(extra).title.startswith("On: Session 14")


def test_the_label_for_a_recording_post_leaves_room_for_the_longest_kind():
    label = faces.recording_label(14, "w" * 400)
    assert label.startswith("Session 14 · w")
    for embed in (
        faces.kept_not_sent(label),
        faces.recovered_not_sent(label),
        faces.recording_saved(label, 3, 600),
    ):
        assert len(embed.title) <= 256 and "…" in embed.title
        assert embed.title.count("Session 14") == 1


def test_a_description_that_quotes_the_recording_stays_on_the_number():
    label = faces.recording_label(14, TITLE)
    embed = faces.not_sent_again(label, URL)
    assert embed.title == f"Not sent again · Session 14 · {TITLE}"
    assert embed.description.startswith("Session 14 already has a transcript")


def test_descriptions_and_fields_keep_the_number_only():
    extra = _extra(number=14, title=TITLE, deletion_at=AT, hours_until=1)
    for embed in (
        faces.cancelled(extra),
        faces.closed_poll(_poll_embed(), extra),
        faces.audio_going(extra),
    ):
        assert TITLE not in _body(embed)
        assert TITLE in embed.title


@pytest.mark.parametrize("hostile", HOSTILE)
def test_the_two_pinging_lines_are_byte_identical_with_and_without_a_title(hostile):
    base = {
        "number": 14,
        "discord_user_ids": ["101"],
        "unlinked_names": ["Ines"],
        "unlinked_count": 2,
        "session_url": URL,
        "timezone": "Europe/Berlin",
        "confirmed_time": AT,
    }
    titled = {**base, "title": hostile, "campaign_name": hostile}
    assert faces.vote_nudge(titled) == faces.vote_nudge(base)
    assert faces.rsvp_nudge(titled) == faces.rsvp_nudge(base)


def test_notification_dm_is_unchanged_by_a_title():
    base = _extra(line="Dana replied", when=AT, number=14)
    assert _full(faces.notification_dm({**base, "title": TITLE})) == _full(
        faces.notification_dm(base)
    )


def test_the_poll_keeps_its_question_on_the_number_and_puts_the_title_after():
    extra = _extra(number=14, title=TITLE, campaign_name="Amberwake")
    assert faces.poll(extra, [("🇦", AT)]).title == (
        f"When should Session 14 be? · {TITLE} · Amberwake"
    )
    assert faces.closed_poll(_poll_embed(), extra).title == (
        f"Closed: When should Session 14 be? · {TITLE} · Amberwake"
    )
    bare = _extra(number=14, campaign_name="Amberwake")
    assert faces.poll(bare, [("🇦", AT)]).title == "When should Session 14 be? · Amberwake"


def test_a_long_poll_title_is_cut_never_the_question_or_campaign():
    extra = _extra(number=14, title="w" * 400, campaign_name="Amberwake")
    for embed in (faces.poll(extra, [("🇦", AT)]), faces.closed_poll(_poll_embed(), extra)):
        assert len(embed.title) == 256
        assert "When should Session 14 be? · w" in embed.title
        assert embed.title.endswith("… · Amberwake")


# ── The in-world range (#126, Q186 a) ─────────────────────────────────────────


def test_story_range_keeps_a_range_as_the_calendar_reads_it():
    assert faces.story_range("3–5 Mirtul, 1492 DR") == "3–5 Mirtul, 1492 DR"
    assert faces.story_range("30 Mirtul – 2 Kythorn, 1492 DR") == (
        "30 Mirtul – 2 Kythorn, 1492 DR"
    )
    assert faces.story_range("about Midsummer, 200 before DR") == (
        "about Midsummer, 200 before DR"
    )


@pytest.mark.parametrize("hostile", HOSTILE)
def test_story_range_is_an_allow_list_never_an_escaper(hostile):
    out = faces.story_range(f"3 {hostile}, 1492 DR")
    assert len(out) <= 120
    assert "\n" not in out
    for ch in "@<>[]()`*_~|#:/\\":
        assert ch not in out


def test_the_approved_post_says_where_in_the_story_it_was():
    embed = faces.approved(_extra(number=14, summary="S", world_range="3–5 Mirtul, 1492 DR"))
    fields = {f.name: f.value for f in embed.fields}
    assert fields["In the story"] == "3–5 Mirtul, 1492 DR"


@pytest.mark.parametrize("missing", [None, "", "   ", "@@@ <> ``` []"])
def test_the_approved_post_has_no_story_line_without_a_range(missing):
    extra = _extra(number=14, summary="S")
    if missing is not None:
        extra["world_range"] = missing
    assert "In the story" not in {f.name for f in faces.approved(extra).fields}


@pytest.mark.parametrize("hostile", HOSTILE)
def test_a_hostile_calendar_name_cannot_ping_or_link_from_the_approved_post(hostile):
    embed = faces.approved(_extra(number=14, summary="S", world_range=f"1 {hostile} 1492"))
    value = {f.name: f.value for f in embed.fields}.get("In the story", "")
    assert "@" not in value and "<" not in value and "](" not in value
