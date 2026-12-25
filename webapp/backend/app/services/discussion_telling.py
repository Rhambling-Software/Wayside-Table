"""Telling people about discussions: who hears, and what the bell says
(lane 7 PR 2, #733, #654).

**Who hears** (each rule one function, and T5 one constant):

* a new thread — everyone who can see it (T5(a), :data:`NEW_THREAD_TELLS`);
* a reply — the thread's followers who can see *that post* ("nobody is told of
  a post they can't see");
* a verdict on a rumour — its followers;
* a thread widened — the one who started it ("Priya is told", IS-142).

Followers are the explicit Follows, plus by default the starter, anyone who
has posted and the GMs, less anyone who explicitly unfollowed
(:func:`followers`). Nobody is told of their own action (``notify`` drops the
actor). Email and Discord follow each person's settings grid, where the
Discussions row defaults to off.

**What the bell says** is built when the row is read, at the reader's
privilege (:func:`bell_lines`): a row about a thread or post the reader can no
longer see — narrowed, deleted, a hidden audience — says "No longer available"
(IS-162), and a rumour whose verdict was taken back does too.
"""

from __future__ import annotations

import uuid
from collections.abc import Sequence
from dataclasses import dataclass

from sqlalchemy import and_, exists, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from app.models.campaign import CampaignMember, MemberRole
from app.models.discussion import (
    KIND_QUESTION,
    KIND_RUMOUR,
    DiscussionAudiencePerson,
    DiscussionFollow,
    DiscussionPost,
    DiscussionThread,
)
from app.models.notification import Notification, NotificationKind
from app.models.user import User
from app.schemas.attention import AttentionItem
from app.services import audience_service as aud
from app.services import notification_service
from app.services.audience_service import (
    AUDIENCE_CHOSEN,
    AUDIENCE_MINE,
    AUDIENCE_PARTY,
    AUDIENCE_TABLE,
    Audience,
    Roster,
    Viewer,
)

#: T5: who hears about a new thread. ``"audience"`` is T5(a), everyone who can
#: see it; ``"gms"`` would be T5(c); ``"nobody"`` T5(b).
NEW_THREAD_TELLS = "audience"

SUBJECT_THREAD = "discussion_thread"
SUBJECT_POST = "discussion_post"


def thread_href(thread: DiscussionThread) -> str:
    return f"/campaigns/{thread.campaign_id}/discussions/{thread.id}"


async def _audience_rows(
    db: AsyncSession, *, thread_ids=(), post_ids=()
) -> list[DiscussionAudiencePerson]:
    clauses = []
    if thread_ids:
        clauses.append(DiscussionAudiencePerson.thread_id.in_(list(thread_ids)))
    if post_ids:
        clauses.append(DiscussionAudiencePerson.post_id.in_(list(post_ids)))
    if not clauses:
        return []
    rows = await db.execute(select(DiscussionAudiencePerson).where(or_(*clauses)))
    return list(rows.scalars().all())


def thread_audience(thread: DiscussionThread, people) -> Audience:
    """Who may see *thread*. The one copy of this and :func:`post_audience`:
    who is told must be who can read it."""
    return aud.audience_of(
        thread.audience_kind,
        thread.audience_user_id,
        [p for p in people if p.thread_id == thread.id],
        party_id=thread.audience_party_id,
    )


def post_audience(post: DiscussionPost, people) -> Audience | None:
    """Who may see *post* within its thread; None when it is the thread's."""
    if post.audience_kind is None:
        return None
    return aud.audience_of(
        post.audience_kind,
        post.audience_user_id,
        [p for p in people if p.post_id == post.id],
        party_id=post.audience_party_id,
    )


# ── Who hears ────────────────────────────────────────────────────────────────


async def followers(
    db: AsyncSession, thread: DiscussionThread, roster: Roster
) -> set[uuid.UUID]:
    """Everyone following the thread: the explicit Follows, and by default its
    starter, everyone who has posted and the GMs, less explicit Unfollows."""
    explicit = dict(
        (
            await db.execute(
                select(DiscussionFollow.user_id, DiscussionFollow.following).where(
                    DiscussionFollow.thread_id == thread.id
                )
            )
        ).all()
    )
    posters = set(
        (
            await db.execute(
                select(DiscussionPost.author_id)
                .where(
                    DiscussionPost.thread_id == thread.id,
                    DiscussionPost.author_id.is_not(None),
                )
                .distinct()
            )
        ).scalars()
    )
    implicit = posters | set(roster.gm_ids)
    if thread.started_by is not None:
        implicit.add(thread.started_by)
    return {u for u in implicit if explicit.get(u, True)} | {
        u for u, following in explicit.items() if following
    }


async def thread_started(
    db: AsyncSession, thread: DiscussionThread, audience: Audience, roster: Roster
) -> None:
    if NEW_THREAD_TELLS == "nobody":
        return
    recipients = roster.members_of(audience)
    if NEW_THREAD_TELLS == "gms":
        recipients &= roster.gm_ids
    await notification_service.notify(
        db,
        kind=NotificationKind.thread_started,
        subject_type=SUBJECT_THREAD,
        subject_id=thread.id,
        recipients=sorted(recipients),
        campaign_id=thread.campaign_id,
        actor_id=thread.started_by,
    )


async def replied(
    db: AsyncSession,
    thread: DiscussionThread,
    audience: Audience,
    post: DiscussionPost,
    post_audience: Audience | None,
    roster: Roster,
) -> None:
    can_see = roster.members_of(audience, post_audience)
    recipients = await followers(db, thread, roster) & can_see
    await notification_service.notify(
        db,
        kind=NotificationKind.thread_reply,
        subject_type=SUBJECT_POST,
        subject_id=post.id,
        recipients=sorted(recipients),
        campaign_id=thread.campaign_id,
        actor_id=post.author_id,
    )


async def decided(
    db: AsyncSession,
    thread: DiscussionThread,
    audience: Audience,
    roster: Roster,
    actor_id: uuid.UUID,
) -> None:
    recipients = await followers(db, thread, roster) & roster.members_of(audience)
    await notification_service.notify(
        db,
        kind=NotificationKind.rumour_decided,
        subject_type=SUBJECT_THREAD,
        subject_id=thread.id,
        recipients=sorted(recipients),
        campaign_id=thread.campaign_id,
        actor_id=actor_id,
    )


async def widened(
    db: AsyncSession,
    thread: DiscussionThread,
    before: Audience,
    after: Audience,
    roster: Roster,
    actor_id: uuid.UUID,
) -> None:
    """Tell the starter, when more people can see their thread than could."""
    if not roster.members_of(after) - roster.members_of(before):
        return
    starter = thread.started_by
    if starter is None or starter not in roster.members_of(after):
        return
    await notification_service.notify(
        db,
        kind=NotificationKind.thread_widened,
        subject_type=SUBJECT_THREAD,
        subject_id=thread.id,
        recipients=[starter],
        campaign_id=thread.campaign_id,
        actor_id=actor_id,
    )


# ── What the bell says ───────────────────────────────────────────────────────


@dataclass(frozen=True)
class BellLine:
    """One row's sentence and link, or ``what is None``: no longer available."""

    what: str | None
    href: str | None = None


async def bell_lines(
    db: AsyncSession, notifications: Sequence[Notification], reader: User
) -> dict[uuid.UUID, BellLine]:
    """The discussion rows of a page of the bell, keyed by notification id,
    each worked out at *reader*'s privilege now."""
    mine = [
        n for n in notifications if n.subject_type in (SUBJECT_THREAD, SUBJECT_POST)
    ]
    if not mine:
        return {}
    post_ids = {n.subject_id for n in mine if n.subject_type == SUBJECT_POST}
    posts = (
        {
            p.id: p
            for p in (
                await db.execute(
                    select(DiscussionPost).where(DiscussionPost.id.in_(post_ids))
                )
            ).scalars()
        }
        if post_ids
        else {}
    )
    thread_ids = {n.subject_id for n in mine if n.subject_type == SUBJECT_THREAD}
    thread_ids |= {p.thread_id for p in posts.values()}
    threads = (
        {
            t.id: t
            for t in (
                await db.execute(
                    select(DiscussionThread).where(DiscussionThread.id.in_(thread_ids))
                )
            ).scalars()
        }
        if thread_ids
        else {}
    )
    people = await _audience_rows(db, thread_ids=list(threads), post_ids=list(posts))

    rosters: dict[uuid.UUID, Roster] = {}
    for campaign_id in {t.campaign_id for t in threads.values()}:
        rosters[campaign_id] = await aud.load_roster(db, campaign_id)
    who = {t.started_by for t in threads.values()} | {
        p.author_id for p in posts.values()
    }
    who.discard(None)
    names = {}
    if who:
        rows = await db.execute(select(User).where(User.id.in_(who)))
        names = {u.id: u.effective_display_name for u in rows.scalars()}

    out: dict[uuid.UUID, BellLine] = {}
    for n in mine:
        post = posts.get(n.subject_id) if n.subject_type == SUBJECT_POST else None
        thread = threads.get(post.thread_id if post else n.subject_id)
        if thread is None or thread.deleted_at is not None:
            out[n.id] = BellLine(None)
            continue
        roster = rosters[thread.campaign_id]
        viewer = roster.viewer(reader.id)
        audience = thread_audience(thread, people)
        audiences = [audience, post_audience(post, people) if post else None]
        if (n.subject_type == SUBJECT_POST and post is None) or not viewer.can_see(
            *audiences
        ):
            out[n.id] = BellLine(None)
            continue
        out[n.id] = _line(n, thread, audience, post, roster, viewer, names)
    return out


def _starter_name(thread: DiscussionThread, names: dict) -> str:
    return names.get(thread.started_by) or thread.imported_starter or "Someone"


def _line(
    n: Notification,
    thread: DiscussionThread,
    audience: Audience,
    post: DiscussionPost | None,
    roster: Roster,
    viewer: Viewer,
    names: dict,
) -> BellLine:
    kind = NotificationKind(n.kind)
    href = thread_href(thread)
    title = thread.title
    if kind is NotificationKind.thread_reply and post is not None:
        author = names.get(post.author_id) or post.imported_author or "Someone"
        return BellLine(f"{author} replied to {title}", f"{href}#post-{post.id}")
    if kind is NotificationKind.rumour_decided:
        if thread.kind != KIND_RUMOUR or thread.verdict is None:
            return BellLine(None)
        return BellLine(f"{thread.verdict.capitalize()}: {title}", href)
    if kind is NotificationKind.thread_widened:
        return BellLine(f"More people can see {title} now", href)
    # thread_started
    starter = _starter_name(thread, names)
    if thread.kind == KIND_QUESTION:
        if (
            audience.kind == AUDIENCE_MINE
            and viewer.is_gm
            and viewer.user_id != audience.user_id
        ):
            return BellLine(f"{starter} asked you something: {title}", href)
        if (
            audience.kind == AUDIENCE_CHOSEN
            and thread.started_by in roster.gm_ids
            and not viewer.is_gm
        ):
            return BellLine(f"A question for you from {starter}: {title}", href)
        return BellLine(f"{starter} asked a question: {title}", href)
    if thread.kind == KIND_RUMOUR:
        return BellLine(f"{starter} posted a rumour: {title}", href)
    return BellLine(f"{starter} started a thread: {title}", href)


# ── Needs you (IS-152) ───────────────────────────────────────────────────────


async def needs_you(
    db: AsyncSession,
    user_id: uuid.UUID,
    memberships: dict[uuid.UUID, tuple[str, MemberRole, str | None]],
) -> list[AttentionItem]:
    """What discussions are waiting on one person, across their campaigns.

    * a GM: rumours to decide, and players' open questions no GM has
      answered yet ("N questions waiting") — one counted row per campaign;
    * a player: a GM's open question they are inside and haven't posted in —
      "A question for you" when they were chosen for it, "A question for the
      party" when it is for the table or the party.

    One query per kind; a player's audience check is the audience service's
    SQL form, one clause per campaign.
    """
    T = DiscussionThread
    items: list[AttentionItem] = []
    gm_ids = [c for c, (_, role, _tz) in memberships.items() if role == MemberRole.gm]
    player_ids = [c for c in memberships if c not in gm_ids]

    def _item(kind: str, campaign_id: uuid.UUID, **kwargs) -> AttentionItem:
        name, _role, tz = memberships[campaign_id]
        return AttentionItem(
            kind=kind,
            campaign_id=campaign_id,
            campaign_name=name,
            timezone=tz,
            **kwargs,
        )

    open_question = and_(
        T.kind == KIND_QUESTION,
        T.answer_post_id.is_(None),
        T.deleted_at.is_(None),
        T.locked_at.is_(None),
    )
    starter_is_gm = exists(
        select(1).where(
            CampaignMember.campaign_id == T.campaign_id,
            CampaignMember.user_id == T.started_by,
            CampaignMember.role == MemberRole.gm,
        )
    )

    if gm_ids:
        board = "/campaigns/{}/discussions?kind={}&state=open"
        for row in await db.execute(
            select(T.campaign_id, func.count().label("n"))
            .where(
                T.campaign_id.in_(gm_ids),
                T.kind == KIND_RUMOUR,
                T.verdict.is_(None),
                T.deleted_at.is_(None),
            )
            .group_by(T.campaign_id)
        ):
            items.append(
                _item(
                    "rumours_to_decide",
                    row.campaign_id,
                    title=memberships[row.campaign_id][0],
                    href=board.format(row.campaign_id, "rumour"),
                    count=int(row.n),
                )
            )
        gm = aliased(CampaignMember)
        post = aliased(DiscussionPost)
        a_gm_posted = exists(
            select(1)
            .select_from(post)
            .join(
                gm,
                and_(
                    gm.campaign_id == T.campaign_id,
                    gm.user_id == post.author_id,
                    gm.role == MemberRole.gm,
                ),
            )
            .where(post.thread_id == T.id)
        )
        for row in await db.execute(
            select(T.campaign_id, func.count().label("n"))
            .where(
                T.campaign_id.in_(gm_ids),
                open_question,
                ~starter_is_gm,
                ~a_gm_posted,
            )
            .group_by(T.campaign_id)
        ):
            items.append(
                _item(
                    "questions_waiting",
                    row.campaign_id,
                    title=memberships[row.campaign_id][0],
                    href=board.format(row.campaign_id, "question"),
                    count=int(row.n),
                )
            )

    if player_ids:
        viewers = await aud.viewers_for(db, user_id, player_ids)
        people = aud.PeopleTable(DiscussionAudiencePerson, "thread_id")
        visible = or_(
            *(
                and_(
                    T.campaign_id == campaign_id,
                    aud.sql_can_see(
                        viewer,
                        kind=T.audience_kind,
                        user_id=T.audience_user_id,
                        party_id=T.audience_party_id,
                        owner_id=T.id,
                        people=people,
                    ),
                )
                for campaign_id, viewer in viewers.items()
            )
        )
        mine = aliased(DiscussionPost)
        posted = exists(
            select(1).where(mine.thread_id == T.id, mine.author_id == user_id)
        )
        for row in await db.execute(
            select(T.id, T.campaign_id, T.title, T.audience_kind, T.created_at).where(
                T.campaign_id.in_(player_ids),
                T.audience_kind.in_((AUDIENCE_CHOSEN, AUDIENCE_TABLE, AUDIENCE_PARTY)),
                open_question,
                starter_is_gm,
                visible,
                ~posted,
            )
        ):
            chosen = row.audience_kind == AUDIENCE_CHOSEN
            items.append(
                _item(
                    "question_for_you" if chosen else "question_for_party",
                    row.campaign_id,
                    title=row.title,
                    href=f"/campaigns/{row.campaign_id}/discussions/{row.id}",
                    when=row.created_at,
                )
            )
    return items
