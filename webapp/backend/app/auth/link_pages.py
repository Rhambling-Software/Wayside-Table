"""The pages of the Discord linking flow (#392, #728): one that asks the person
to confirm the link, and the two it can dead-end on.

Opening the link only asks. It names both accounts, and the link is made when
the person presses the button, because the URL can reach someone other than the
person who ran `/link`.

`GET /auth/link` is opened by a **browser**, from a link the bot DMs, and the
two dead ends used to answer that browser with raw JSON:

    {"detail":"Link token is invalid or expired"}
    {"detail":"This Discord account is already linked to a different Wayside Table user"}

The first is unhelpful and the second is worse — a player who reads it has no
idea that the fix is to sign in as the other account and run `/unlink`, so they
run `/link` again, get the same page, and have found a loop the flow cannot get
them out of.

These are deliberately tiny self-contained pages rather than a redirect into the
SPA. A redirect would need a route, a query-parameter vocabulary and a component
for a page nobody should ever see twice, and it would land an unauthenticated
user on an app that immediately bounces them to a login they do not need. The
whole answer is one sentence and the next step.

The styling is inline, which the backend's CSP normally forbids
(``default-src 'none'``); ``SecurityHeadersMiddleware`` relaxes ``style-src``
for HTML responses only, and only far enough to allow an inline stylesheet. See
its docstring for why that is a smaller concession than it looks.

The palette below is the redesign's kit (PUB-9, ``docs/design/redesign-surfaces``)
written out literally — this file has no stylesheet to import from, so the
values are copied from ``webapp/frontend/src/ui/tokens.css`` (the Lapis Table
look, #661) rather than referenced. Light and dark both apply, chosen by
``prefers-color-scheme`` rather than the app's own toggle, because a page
opened straight from a Discord DM never runs the app's theme bootstrap.
"""

from html import escape

from fastapi import status
from fastapi.responses import HTMLResponse

_STYLE = """
  :root { color-scheme: light dark; }
  body {
    margin: 0; min-height: 100vh; display: flex; align-items: center;
    justify-content: center; background: #eef1f7; color: #161a24;
    font-family: "Figtree", ui-sans-serif, system-ui, -apple-system, "Segoe UI",
                 Roboto, Helvetica, Arial, sans-serif; padding: 1.5rem;
  }
  main {
    max-width: 32rem; width: 100%; background: #ffffff;
    border: 1px solid #d3d9e5; border-left: 3px solid #7c5400;
    border-radius: 14px; padding: 2rem;
  }
  h1 { font-size: 1.25rem; margin: 0 0 0.75rem; color: #161a24; }
  p { margin: 0 0 1rem; line-height: 1.6; color: #414859; }
  p:last-child { margin-bottom: 0; }
  code {
    background: #e3e8f1; border: 1px solid #d3d9e5; border-radius: 6px;
    padding: 0.1rem 0.35rem; font-size: 0.95em; color: #163d84;
  }
  .hint { color: #596175; font-size: 0.875rem; }
  strong { color: #161a24; overflow-wrap: anywhere; }
  button {
    font: inherit; font-weight: 600; min-height: 2.75rem; cursor: pointer;
    padding: 0.5rem 1.25rem; margin: 0 0 1rem; border: 0; border-radius: 10px;
    background: #163d84; color: #ffffff;
  }
  button:focus-visible { outline: 3px solid #7c5400; outline-offset: 2px; }
  @media (prefers-color-scheme: dark) {
    body { background: #0f131c; color: #e8ecf5; }
    main { background: #161c28; border-color: #252d3c; border-left-color: #e3b35c; }
    h1 { color: #e8ecf5; }
    p { color: #b4bccd; }
    code { background: #0a0d14; border-color: #252d3c; color: #c3d4ff; }
    .hint { color: #919bb0; }
    strong { color: #e8ecf5; }
    button { background: #c3d4ff; color: #0a0d14; }
    button:focus-visible { outline-color: #e3b35c; }
  }
"""


def _page(title: str, heading: str, body: str, status_code: int) -> HTMLResponse:
    html = (
        "<!DOCTYPE html>"
        '<html lang="en"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width, initial-scale=1">'
        f"<title>{title} — Wayside Table</title>"
        f"<style>{_STYLE}</style></head>"
        f"<body><main><h1>{heading}</h1>{body}</main></body></html>"
    )
    return HTMLResponse(content=html, status_code=status_code)


def link_confirm_page(
    token: str, discord_name: str, account_name: str, *, replaces: bool
) -> HTMLResponse:
    """Ask before linking, naming the Discord account and the Wayside Table one.

    *replaces* says this person already has another Discord account linked,
    which this one takes the place of.
    """
    who = (
        f"The Discord account <strong>@{escape(discord_name)}</strong>"
        if discord_name
        else "The Discord account that ran <code>/link</code>"
    )
    replaced = (
        "<p>It replaces the Discord account you have linked now.</p>"
        if replaces
        else ""
    )
    return _page(
        "Link Discord account",
        "Link this Discord account?",
        (
            f"<p>{who} will be linked to your Wayside Table account, "
            f"<strong>{escape(account_name)}</strong>. What it does in Discord "
            "will count as you.</p>"
            f"{replaced}"
            '<form method="post" action="/auth/link">'
            f'<input type="hidden" name="token" value="{escape(token)}">'
            '<button type="submit">Link Discord account</button></form>'
            '<p class="hint">Not your Discord account? Close this page and '
            "nothing changes.</p>"
        ),
        status.HTTP_200_OK,
    )


def link_expired_page() -> HTMLResponse:
    """The one-time token was already used, or its ten minutes ran out."""
    return _page(
        "Link expired",
        "That link has run out",
        (
            "<p>Links last ten minutes. Run <code>/link</code> again in the "
            "campaign&rsquo;s Discord server for a new one.</p>"
            '<p class="hint">Nothing has changed, and no account was '
            "touched.</p>"
        ),
        status.HTTP_400_BAD_REQUEST,
    )


def link_conflict_page() -> HTMLResponse:
    """The Discord account is already bound to a different Wayside Table user.

    Names `/unlink` explicitly. Without it the reader has no route out: running
    `/link` again produces this same page for ever, because the conflict is on
    the *other* account and nothing they can do from here touches it.
    """
    return _page(
        "Already linked",
        "That Discord account is already linked",
        (
            "<p>It belongs to a different Wayside Table account. Sign in as "
            "that one, run <code>/unlink</code> in Discord, then run "
            "<code>/link</code> again here.</p>"
        ),
        status.HTTP_409_CONFLICT,
    )
