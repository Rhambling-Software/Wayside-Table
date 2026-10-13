"""The wiki links in a text, resolved for one reader (#1135, D296)."""

import uuid

from pydantic import BaseModel


class VisibleLink(BaseModel):
    """``[[target]]`` in a recap, note or fact means the page ``id`` **to this
    reader**. Only pages they may open are ever listed: a name that means a
    page they can't see, no page, or several is left out, so the list can't be
    used to tell the three apart or to count what is hidden."""

    target: str
    """The title as written in the text (any case or spacing is matched)."""
    id: uuid.UUID
    campaign_id: uuid.UUID
    """Where the page is, so a link can be drawn from this row alone."""
