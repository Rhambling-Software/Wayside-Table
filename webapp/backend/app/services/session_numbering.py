"""A session's number: given at creation, frozen, never reused (#760, D86).

Numbering is per campaign and starts at 1. It is assigned when the session is
*created*, not when it is played, because the breadcrumb, the bell and the live
bar all name a session that has not happened yet. It never changes: a
cancelled session keeps its number, so a campaign's sequence has gaps. A
number that skips is honest; one that shifts is a lie about something somebody
already wrote down in a recap, the wiki or a Discord message.

**A counter, not ``max + 1``.** ``campaigns.next_session_number`` is advanced by
one ``UPDATE … RETURNING`` in the creating transaction. Two things follow:

* ``max(number) + 1`` would give a deleted newest session's number to the next
  one, and D86 says never reused. The counter only goes up.
* The UPDATE takes the campaign row's lock, so two sessions created at once in
  the same campaign are serialised by Postgres rather than by a
  read-then-write in Python: the second waits for the first to commit and then
  reads the counter it left. ``uq_sessions_campaign_number`` is the backstop,
  not the mechanism.

**Every creation path allocates.** The three that exist — ``create_session``
(which the one-shot uses), the import, and series materialisation — call
:func:`allocate_session_number` themselves (the import takes all of its
numbers in one statement, :func:`allocate_session_numbers`, #1105). Anything that adds a ``Session``
through the ORM without a number is caught by :func:`_number_new_sessions`, a
``before_flush`` hook, so a fourth path added later (or a test fixture, or the
eval seed) is numbered by the same counter instead of failing on ``NOT NULL``.
A Core ``INSERT`` does not pass through the ORM and is not caught; there is
one, the series materialisation, and it allocates explicitly.
"""

from __future__ import annotations

import uuid

from sqlalchemy import event, inspect, text
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Session as OrmSession

from app.models.campaign import Campaign
from app.models.session import Session

#: Advance the campaign's counter and return the number it stood at. One
#: statement, so there is no window between reading the number and claiming it.
ALLOCATE_SQL = text(
    "UPDATE campaigns SET next_session_number = next_session_number + 1 "
    "WHERE id = :campaign_id RETURNING next_session_number - 1"
)


#: The same for *count* numbers at once: the counter moves past all of them
#: and the first is returned. The rest follow it, one by one.
ALLOCATE_MANY_SQL = text(
    "UPDATE campaigns SET next_session_number = next_session_number + :count "
    "WHERE id = :campaign_id RETURNING next_session_number - :count"
)


class CampaignNotFoundError(LookupError):
    """There is no campaign row to take a number from."""


async def allocate_session_number(db: AsyncSession, campaign_id: uuid.UUID) -> int:
    """The next number in *campaign_id*, claimed in *db*'s transaction.

    The campaign row stays locked until that transaction ends, which is what
    keeps two concurrent creates from getting the same number. If the
    transaction rolls back, so does the claim — the number is not burned.
    """
    number = (
        await db.execute(ALLOCATE_SQL, {"campaign_id": campaign_id})
    ).scalar_one_or_none()
    if number is None:
        raise CampaignNotFoundError(f"No campaign {campaign_id} to number a session in")
    return int(number)


async def allocate_session_numbers(
    db: AsyncSession, campaign_id: uuid.UUID, count: int
) -> int:
    """Claim the next *count* numbers in *campaign_id* in one statement, and
    return the first: the numbers are it and the ``count - 1`` after it.

    Exactly the numbers *count* calls of :func:`allocate_session_number`
    would have given, in the same order, and the counter left where they
    would have left it. For the import, which numbers thousands of sessions
    at once (#1105).
    """
    if count < 1:
        raise ValueError("There is no claiming fewer than one number")
    first = (
        await db.execute(
            ALLOCATE_MANY_SQL, {"campaign_id": campaign_id, "count": count}
        )
    ).scalar_one_or_none()
    if first is None:
        raise CampaignNotFoundError(f"No campaign {campaign_id} to number a session in")
    return int(first)


def _campaign_of(session: Session) -> tuple[uuid.UUID | None, Campaign | None]:
    """The session's campaign id, and its Campaign object if one is attached.

    Read without loading anything: this runs inside a flush, where a lazy load
    would be both wrong and, under asyncio, impossible.
    """
    loaded = inspect(session).attrs.campaign.loaded_value
    campaign = loaded if isinstance(loaded, Campaign) else None
    if session.campaign_id is not None:
        return session.campaign_id, campaign
    if campaign is not None:
        return campaign.id, campaign
    return None, None


@event.listens_for(OrmSession, "before_flush")
def _number_new_sessions(orm_session: OrmSession, _flush_context, _instances) -> None:
    """Give every new, unnumbered session a number before it is inserted.

    The same counter as :func:`allocate_session_number`, reached synchronously
    because flush is synchronous (under ``AsyncSession`` this already runs in
    the greenlet that owns the connection).

    A campaign that is itself new in this flush has no row to UPDATE yet, so
    its counter is advanced on the object instead and goes into the INSERT
    with it. Nobody else can create a session in a campaign that has not been
    committed, so there is nothing to lock.
    """
    new = orm_session.new
    pending = [obj for obj in new if isinstance(obj, Session) and obj.number is None]
    if not pending:
        return
    # In the order they were added, so a batch reads 1, 2, 3 as it was written.
    pending.sort(key=lambda obj: inspect(obj).insert_order or 0)
    new_campaigns = {
        obj.id: obj for obj in new if isinstance(obj, Campaign) and obj.id is not None
    }
    connection = None
    for session in pending:
        campaign_id, campaign = _campaign_of(session)
        unsaved = campaign if campaign is not None and campaign in new else None
        if unsaved is None and campaign_id in new_campaigns:
            unsaved = new_campaigns[campaign_id]
        if unsaved is not None:
            number = unsaved.next_session_number or 1
            unsaved.next_session_number = number + 1
            session.number = number
            continue
        if campaign_id is None:
            # Nothing to number it from; the INSERT fails on campaign_id first.
            continue
        if connection is None:
            connection = orm_session.connection()
        number = connection.execute(
            ALLOCATE_SQL, {"campaign_id": campaign_id}
        ).scalar_one_or_none()
        if number is not None:
            session.number = int(number)
