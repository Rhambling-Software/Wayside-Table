"""Golden tests for the one email template (lane 10 PR 3, #736, D154).

Every ``build_*`` function in ``app.notifications.email`` is a pure function
of its arguments — no SMTP, no database — so these assert on the HTML and
text they build directly, the way the survey's "golden tests for the
templates" (§3.3) asks for.
"""

from app.notifications.email import build_notification_email, build_recap_email
from app.notifications.templates import EmailButton, render, unsubscribe_headers


# ── The shared template ─────────────────────────────────────────────────────


def test_render_builds_html_and_a_text_fallback():
    html, text = render(
        heading="Session 14 is on",
        body_html="<p>Monday at 8:00 PM</p>",
        button=EmailButton("Open it", "https://example.test/sessions/1"),
        footer_html="Sent by Wayside Table.",
    )

    assert "Session 14 is on" in html
    assert "Monday at 8:00 PM" in html
    assert "https://example.test/sessions/1" in html
    assert "Open it" in html
    assert "Sent by Wayside Table." in html

    assert "Session 14 is on" in text
    assert "Monday at 8:00 PM" in text
    assert "https://example.test/sessions/1" in text
    assert "Sent by Wayside Table." in text
    assert "<" not in text  # no tags leaked into the fallback


def test_render_offers_several_buttons_instead_of_one():
    html, text = render(
        heading="Session 14 is on",
        body_html="<p>Monday at 8:00 PM</p>",
        buttons=[
            EmailButton("I'm in", "https://example.test/a"),
            EmailButton("Maybe", "https://example.test/b"),
            EmailButton("I can't", "https://example.test/c"),
        ],
        footer_html="Sent by Wayside Table.",
    )

    for label, url in (
        ("I'm in", "https://example.test/a"),
        ("Maybe", "https://example.test/b"),
        ("I can't", "https://example.test/c"),
    ):
        assert label in html and url in html
        assert label in text and url in text


def test_unsubscribe_headers_are_rfc_8058():
    headers = unsubscribe_headers(
        "https://example.test/email/stop?t=abc", "noreply@example.test"
    )

    # The backend's one-click address, not the page: a mail app POSTs to it,
    # and the page is static files that answer a POST with 405 (#736).
    assert headers["List-Unsubscribe"] == (
        "<https://example.test/api/email/stop/one-click?t=abc>, "
        "<mailto:noreply@example.test>"
    )
    assert headers["List-Unsubscribe-Post"] == "List-Unsubscribe=One-Click"


# ── The notification email (EX-040, EX-041) ─────────────────────────────────


def test_notification_email_carries_the_line_and_the_link_and_nothing_else():
    html, text = build_notification_email(
        line="Session 14 is on: Mon 21 Sep, 8:00 PM BST",
        url="https://example.test/sessions/14",
        when="Mon 21 Sep, 8:00 PM BST",
    )

    assert "Session 14 is on: Mon 21 Sep, 8:00 PM BST" in html
    assert "https://example.test/sessions/14" in html
    # Nothing of the session's content, as #655 requires.
    assert "summary" not in html.lower()
    assert text  # a text part exists at all


def test_notification_email_shows_the_stop_link_when_given_one():
    html, _text = build_notification_email(
        line="Session 14 is on",
        url="https://example.test/sessions/14",
        stop_url="https://example.test/email/stop?t=abc",
    )

    assert "https://example.test/email/stop?t=abc" in html
    assert "Change what you get" in html


def test_notification_email_falls_back_to_the_settings_sentence_with_no_stop_url():
    html, _text = build_notification_email(
        line="Session 14 is on", url="https://example.test/sessions/14"
    )

    assert "Settings" in html
    assert "Notifications" in html


def test_notification_email_offers_answer_buttons_when_given_them():
    html, text = build_notification_email(
        line="Session 14 is on: Mon 21 Sep, 8:00 PM BST",
        url="https://example.test/sessions/14",
        answer=[
            EmailButton("I'm in", "https://example.test/email/answer?t=x&a=yes"),
            EmailButton("Maybe", "https://example.test/email/answer?t=x&a=maybe"),
            EmailButton("I can't", "https://example.test/email/answer?t=x&a=no"),
        ],
    )

    for label in ("I'm in", "Maybe", "I can't"):
        assert label in html
        assert label in text
    # The plain "Open it" button is not offered alongside the answer row.
    assert "Open it in Wayside Table" not in html


def test_notification_email_says_quest_board_once_in_the_brand_line():
    # EX-040's drawing: the brand line, then the body. A heading repeating
    # "Wayside Table" under the brand said it twice (#945's review).
    html, text = build_notification_email(
        line="Session 14 is on", url="https://example.test/sessions/14"
    )

    assert "<h2" not in html
    assert text.startswith("Session 14 is on")


def test_render_leaves_the_heading_out_when_given_none():
    html, text = render(
        heading=None, body_html="<p>Monday at 8:00 PM</p>", footer_html="Sent."
    )

    assert "<h2" not in html
    assert text.startswith("Monday at 8:00 PM")


# ── The recap (EX-039) ───────────────────────────────────────────────────────


def test_recap_email_carries_the_summary():
    html, _text = build_recap_email(
        session_title="The Amberwake Council",
        campaign_name="The Amberwake Accord",
        summary="They found the door.",
    )

    assert "The Amberwake Council" in html
    assert "The Amberwake Accord" in html
    assert "They found the door." in html


def test_recap_email_escapes_free_text():
    html, _text = build_recap_email(
        session_title="<script>alert(1)</script>",
        campaign_name="Camp & Co",
        summary="Line one <b>bold</b>\nLine two",
    )

    assert "<script>" not in html
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in html
    assert "Camp &amp; Co" in html
    assert "Line one &lt;b&gt;bold&lt;/b&gt;<br>Line two" in html
