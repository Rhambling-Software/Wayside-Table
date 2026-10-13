"""What the nudge posts guarantee about person-written text and links (#1158).

Titles, campaign names and display names are typed by users; the session link
comes from the backend. Neither may ping, link, or take over the layout of a
plain-text post.
"""

from questboard_bot import faces

SESSION_URL = "https://questboard.example.com/sessions/aaaaaaaa-bbbb"
BASES = ["https://questboard.example.com"]


def _extra(**over) -> dict:
    return {
        "number": 14,
        "confirmed_time": "2026-09-22T19:00:00+00:00",
        "discord_user_ids": ["101", "102"],
        "unlinked_names": ["Ines"],
        "session_url": SESSION_URL,
        **over,
    }


def test_the_link_is_the_backends_on_our_host_and_wrapped():
    text = faces.rsvp_nudge(_extra(), base_urls=BASES)
    assert f"Session page: <{SESSION_URL}>" in text
    assert faces.safe_link(SESSION_URL, BASES) == f"<{SESSION_URL}>"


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
    text = faces.rsvp_nudge(
        _extra(session_url="https://evil.example.org/x"), base_urls=BASES
    )
    assert "evil" not in text and "Session page" not in text


def test_a_title_is_one_line_with_no_heading_quote_or_list():
    out = faces.plain("line one\n# Heading\n> quote\n- item\n-# small\r\nend")
    assert "\n" not in out and "\r" not in out
    assert faces.plain("# Heading").startswith("​#")
    assert faces.plain("> quote").startswith("​>")
    assert faces.plain("-# small").startswith("​-")


def test_backticks_and_angle_brackets_are_neutralised():
    out = faces.plain("`code` <b> > y")
    assert "`code`" not in out
    assert "<b>" not in out


def test_bare_urls_and_invites_do_not_become_links():
    out = faces.plain("see https://evil.example.org/x and discord.gg/abc and evil.com")
    assert "://" not in out
    assert "discord.gg" not in out and "evil.com" not in out
    assert "evil" in out  # still readable


def test_a_long_title_is_capped_and_cannot_push_the_link_out():
    extra = _extra(
        number=None,
        title="x" * 5000,
        unlinked_names=["n" * 500] * 30,
        discord_user_ids=[str(10**17 + i) for i in range(60)],
    )
    text = faces.rsvp_nudge(extra, base_urls=BASES)
    assert len(text) <= 2000
    assert f"Session page: <{SESSION_URL}>" in text
    assert "x" * 100 not in text
    assert faces.plain("x" * 5000).endswith("…")
    assert len(faces.plain("x" * 5000)) <= faces.PLAIN_LIMIT


def test_display_names_get_the_same_treatment_as_titles():
    hostile = "Eve\n# big\n> q @everyone [x](http://evil) discord.gg/x `c`"
    for text in (
        faces.rsvp_nudge(_extra(unlinked_names=[hostile])),
        faces.vote_nudge({"discord_user_ids": [], "unlinked_names": [hostile]}),
    ):
        names_line = text.split("Not linked yet: ", 1)[1].split(". `/link`", 1)[0]
        assert "\n" not in names_line
        assert "@everyone" not in text and "](http://evil)" not in text
        assert "discord.gg" not in text


def test_the_vote_nudge_link_is_checked_too():
    ok = faces.vote_nudge(
        {"session_url": SESSION_URL, "discord_user_ids": ["1"]}, base_urls=BASES
    )
    assert f"Vote in Quest Board: <{SESSION_URL}>" in ok
    bad = faces.vote_nudge(
        {"session_url": "https://evil.example.org/x", "discord_user_ids": ["1"]},
        base_urls=BASES,
    )
    assert "evil" not in bad
