"""One change at a time to what a person is in a campaign.

Joining checks "is this person a member already?" and then adds the row, and
making a character active clears the old one and then sets the new one. Two
requests at the same moment both pass the check, and the second then breaks a
unique index: a server error for something with an ordinary answer. Whoever
takes this lock before the check waits for the first and sees what it did.
"""

import uuid

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession


async def lock(db: AsyncSession, campaign_id: uuid.UUID, user_id: uuid.UUID) -> None:
    """Hold this person's place in this campaign until the transaction ends."""
    await db.execute(
        text("SELECT pg_advisory_xact_lock(hashtextextended(:k, 0))"),
        {"k": f"qb:member:{campaign_id}:{user_id}"},
    )
