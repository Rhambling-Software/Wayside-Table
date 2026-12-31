"""How much one person can ask of the server in a while (#1149).

Counted per person, and not per address like ``app.limiter``'s, so a table that
shares a connection doesn't share a count. The routes of one kind share one count.
Like those, a count is kept by each worker process, so it can be passed by up to
once for each of them.

They are far above what people do. They stop a script, or a page that is stuck.
"""

from fastapi import Depends, HTTPException, Request
from limits import parse_many

from app.auth.dependencies import get_current_user
from app.limiter import limiter, too_many
from app.models.user import User


def _limit(kind: str, rates: str):
    items = parse_many(rates)

    async def count(request: Request, user: User = Depends(get_current_user)) -> None:
        if not limiter.enabled:
            return
        for item in items:
            key = (f"user:{user.id}", kind)
            if not limiter.limiter.hit(item, *key):
                # Where ``too_many`` looks for when it starts again.
                request.state.view_rate_limit = (item, key)
                detail, headers = too_many(request)
                raise HTTPException(429, detail, headers=headers)

    return Depends(count)


#: Sending a file.
UPLOADS = _limit("uploads", "60/minute;1000/hour")
#: The server gets a picture from another site.
FETCHES = _limit("fetches", "30/minute;300/hour")
#: Something is written or read by AI, or a generator is run.
AI = _limit("ai", "60/minute;600/hour")
#: An add-on's routes that ask another company, or change something. The add-on
#: puts it on them.
ADDON = _limit("addon", "30/minute")
#: Looking through a whole campaign, or for a person.
SEARCHES = _limit("searches", "120/minute")
