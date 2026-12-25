"""The one email template (lane 10 PR 3, #736, D154).

Every email Wayside Table sends — a notification, a recap, a calendar invite, the
admin test — used to build its own HTML by hand, each with its own heading
style, its own footer wording and its own idea of what "unsubscribe" meant.
That drifted (headline 2/EX-039..043 in the survey): three different footer
sentences, none of them a working link.

One function instead. Every caller hands it a heading, one or more body
paragraphs (already escaped — this module trusts what it is given, the same
convention every caller already followed) and an optional button, and gets
back an HTML body and a plain-text fallback that say the same thing. The
footer is built here too, from the fixed "why you got this" line every email
needs plus whatever unsubscribe control this particular email offers — a
one-click stop link, or nothing (the admin's test email, which nobody
"receives" in the notification sense).

Kept deliberately plain — inline styles, no external stylesheet, no images —
because a mail client is not a browser and an inbox is not a place to spend a
design budget; the brand line at the top is the whole of Wayside Table's
identity here.
"""

from __future__ import annotations

from dataclasses import dataclass
from urllib.parse import urlsplit, urlunsplit


@dataclass(frozen=True)
class EmailButton:
    label: str
    url: str


def brand_line() -> str:
    return (
        "<div style='font-size:13px;color:#888;letter-spacing:.05em;"
        "text-transform:uppercase;margin-bottom:16px;'>Wayside Table</div>"
    )


def render(
    *,
    heading: str | None,
    body_html: str,
    button: EmailButton | None = None,
    buttons: list[EmailButton] | None = None,
    footer_html: str,
) -> tuple[str, str]:
    """The HTML and a text fallback for one email.

    ``heading`` and ``body_html`` are pre-escaped fragments — every caller
    already escapes GM- and LLM-controlled text before it reaches here, and a
    second escape here would double-encode it. ``button`` is the one
    call-to-action most emails carry (a single link, styled to stand out);
    ``buttons`` is the answer-from-email row (O8) — several short buttons side
    by side, offered instead of, never alongside, ``button``. A ``heading``
    of ``None`` leaves the heading out: a notification's one line is its
    whole message, and a heading saying "Wayside Table" under the brand line
    only repeated it (EX-040's drawing has the brand, then the body).
    """
    button_html = ""
    button_text = ""
    if button is not None:
        button_html = (
            "<p style='margin:24px 0;'>"
            f"<a href='{button.url}' style='background:#4f46e5;color:#fff;"
            "padding:10px 20px;border-radius:6px;text-decoration:none;"
            f"display:inline-block;'>{button.label}</a></p>"
        )
        button_text = f"\n{button.label}: {button.url}\n"
    elif buttons:
        cells = "".join(
            "<a href='"
            f"{b.url}' style='background:#4f46e5;color:#fff;padding:8px 16px;"
            "border-radius:6px;text-decoration:none;display:inline-block;"
            f"margin:0 8px 8px 0;'>{b.label}</a>"
            for b in buttons
        )
        button_html = f"<p style='margin:24px 0;'>{cells}</p>"
        button_text = "\n" + "\n".join(f"{b.label}: {b.url}" for b in buttons) + "\n"

    heading_html = (
        f"<h2 style='margin:0 0 12px;'>{heading}</h2>" if heading is not None else ""
    )
    html = (
        "<div style='font-family:sans-serif;font-size:15px;color:#1a1a1a;"
        "max-width:480px;'>"
        f"{brand_line()}"
        f"{heading_html}"
        f"{body_html}"
        f"{button_html}"
        f"<hr style='border:none;border-top:1px solid #ddd;margin:24px 0;'>"
        f"<div style='color:#888;font-size:12px;'>{footer_html}</div>"
        "</div>"
    )
    heading_text = f"{heading}\n\n" if heading is not None else ""
    text = f"{heading_text}{_strip_tags(body_html)}\n{button_text}\n---\n{_strip_tags(footer_html)}"
    return html, text


def footer(*, why: str, unsubscribe_html: str = "") -> str:
    """The footer every email carries: why you got it, then how to stop it.

    ``unsubscribe_html`` is already a finished link/sentence (built by the
    caller, which is the one that knows the stop token) — an empty string for
    the one email that has no such control (the admin's connection test,
    which is not addressed to anybody's preferences).
    """
    parts = [why]
    if unsubscribe_html:
        parts.append(unsubscribe_html)
    return " ".join(parts)


def _strip_tags(html: str) -> str:
    """A crude HTML→text fallback: good enough for the paragraphs this module
    ever builds (``<p>``, ``<strong>``, ``<br>``, ``<a>``), never asked to
    parse anything richer."""
    import re

    text = re.sub(r"<br\s*/?>", "\n", html)
    text = re.sub(r"</p>", "\n\n", text)
    text = re.sub(r"<[^>]+>", "", text)
    text = text.replace("&amp;", "&").replace("&lt;", "<").replace("&gt;", ">")
    text = text.replace("&#39;", "'").replace("&quot;", '"')
    return "\n".join(line.strip() for line in text.strip().splitlines() if line.strip())


#: Where a mail app's own Unsubscribe button POSTs (``app.routers.email``).
ONE_CLICK_PATH = "/api/email/stop/one-click"


def one_click_url(stop_url: str) -> str:
    """The address for ``List-Unsubscribe``: the backend's, with the same token.

    Not *stop_url* itself. That is the page (``/email/stop?t=``), which the
    frontend's nginx serves as static files and answers a POST to with a 405 —
    so a mail app pressing its own Unsubscribe, which POSTs
    ``List-Unsubscribe=One-Click`` to exactly this address (RFC 8058), stopped
    nothing, silently. Found by J2 (#736).
    """
    parts = urlsplit(stop_url)
    return urlunsplit((parts.scheme, parts.netloc, ONE_CLICK_PATH, parts.query, ""))


def unsubscribe_headers(stop_url: str, mailto: str) -> dict[str, str]:
    """RFC 8058 one-click headers: the mail app's own Unsubscribe button.

    *stop_url* is the footer's page link; the header carries its one-click
    twin (:func:`one_click_url`). ``mailto`` is the instance's own
    from-address — a mail client that only honours the mailto form still gives
    the reader *something* to click.
    """
    return {
        "List-Unsubscribe": f"<{one_click_url(stop_url)}>, <mailto:{mailto}>",
        "List-Unsubscribe-Post": "List-Unsubscribe=One-Click",
    }
