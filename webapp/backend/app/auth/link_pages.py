"""The two pages the Discord linking flow can dead-end on (#392).

`GET /auth/link` is opened by a **browser**, from a link the bot DMs, and two
of its outcomes used to answer that browser with raw JSON:

    {"detail":"Link token is invalid or expired"}
    {"detail":"This Discord account is already linked to a different Questboard user"}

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
"""

from fastapi import status
from fastapi.responses import HTMLResponse

# Matches the app's dark surface (gray-900/gray-800 in Tailwind terms) and its
# indigo accent, so the page reads as part of Quest Board rather than as an
# error page from somewhere else.
_STYLE = """
  :root { color-scheme: dark; }
  body {
    margin: 0; min-height: 100vh; display: flex; align-items: center;
    justify-content: center; background: #111827; color: #f9fafb;
    font-family: ui-sans-serif, system-ui, -apple-system, "Segoe UI", Roboto,
                 Helvetica, Arial, sans-serif; padding: 1.5rem;
  }
  main {
    max-width: 32rem; width: 100%; background: #1f2937;
    border: 1px solid #374151; border-radius: 0.75rem; padding: 2rem;
  }
  h1 { font-size: 1.25rem; margin: 0 0 0.75rem; }
  p { margin: 0 0 1rem; line-height: 1.6; color: #d1d5db; }
  p:last-child { margin-bottom: 0; }
  code {
    background: #111827; border: 1px solid #374151; border-radius: 0.25rem;
    padding: 0.1rem 0.35rem; font-size: 0.95em; color: #a5b4fc;
  }
  .hint { color: #9ca3af; font-size: 0.875rem; }
"""


def _page(title: str, heading: str, body: str, status_code: int) -> HTMLResponse:
    html = (
        "<!DOCTYPE html>"
        '<html lang="en"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width, initial-scale=1">'
        f"<title>{title} — Quest Board</title>"
        f"<style>{_STYLE}</style></head>"
        f"<body><main><h1>{heading}</h1>{body}</main></body></html>"
    )
    return HTMLResponse(content=html, status_code=status_code)


def link_expired_page() -> HTMLResponse:
    """The one-time token was already used, or its ten minutes ran out."""
    return _page(
        "Link expired",
        "This link has expired",
        (
            "<p>Quest Board linking links last ten minutes and can only be used "
            "once, so this one is no longer valid.</p>"
            "<p>Run <code>/link</code> again in Discord and open the new link "
            "the bot sends you.</p>"
            '<p class="hint">Nothing has changed on your account. You can close '
            "this tab.</p>"
        ),
        status.HTTP_400_BAD_REQUEST,
    )


def link_conflict_page() -> HTMLResponse:
    """The Discord account is already bound to a different Quest Board user.

    Names `/unlink` explicitly. Without it the reader has no route out: running
    `/link` again produces this same page for ever, because the conflict is on
    the *other* account and nothing they can do from here touches it.
    """
    return _page(
        "Already linked",
        "This Discord account is already linked",
        (
            "<p>This Discord account is connected to a different Quest Board "
            "account, and a Discord account can only be linked to one at a "
            "time.</p>"
            "<p>To move it: sign in to Quest Board as that other account and "
            "run <code>/unlink</code> in Discord, then run <code>/link</code> "
            "again from here.</p>"
            '<p class="hint">If you are not sure which account that is, ask your '
            "GM or an administrator — nothing has been changed.</p>"
        ),
        status.HTTP_409_CONFLICT,
    )
