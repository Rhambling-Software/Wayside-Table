"""Discussions in a campaign's export, and back in on import (#654; lane 7
PR 2, export schema 13).

**What goes out:** every thread that isn't deleted, with its posts in order,
its audience (members by the export's member key, characters by their player's
key and name), what it is about (a session or an article by their export keys),
its answer and verdict, lock, hidden and edited marks, and which article each
answer was made canon in. **Not** follows or read markers (they are one
person's), or a deleted thread (it is gone for everyone).

**A thread about a page in the bin** still names its page (#1009): the page
is in the file, in the wiki's bin (``archive_bin``), and comes back in the
bin. So the thread comes back as it reads in the old campaign while its page
is binned, about nothing and with its own audience, and gets its "on <page>"
chip back when a GM restores the page, as it would there. The same for an
answer made canon in a binned page. A **hidden post** travels hidden, body
and all, as the GMs' to un-hide; a player reads no body.

**What comes back in** is a new campaign whose only account is the importer's,
so nobody an audience names exists there yet:

* ``table`` and ``party`` come back as they were (``party`` as the new
  campaign's main party: a thread for any *other* party is exported as
  ``gm``, since "party" in the file means the main one — D168);
* ``mine``, ``chosen`` and ``gm`` come back as **GMs only** — narrowed, never
  widened, since an import must not show anyone what they could not see
  before. A GM can widen it again once people have joined;
* a writer comes back as their name (``imported_starter`` /
  ``imported_author``), because the account behind it isn't here.
"""

from __future__ import annotations

import logging
import uuid
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.audience import AUDIENCE_GM, AUDIENCE_PARTY, AUDIENCE_TABLE
from app.models.campaign_character import CampaignCharacter
from app.models.discussion import (
    THREAD_KINDS,
    VERDICTS,
    DiscussionAudiencePerson,
    DiscussionPost,
    DiscussionThread,
)
from app.models.user import User
from app.services import archive_bin
from app.services import archive_json as J

logger = logging.getLogger(__name__)

#: Audiences an import keeps as they are; any other becomes GMs only.
KEPT_ON_IMPORT = (AUDIENCE_TABLE, AUDIENCE_PARTY)


def _iso(dt: datetime | None) -> str | None:
    return dt.isoformat() if dt is not None else None


async def export_threads(
    db: AsyncSession,
    campaign_id: uuid.UUID,
    *,
    member_key: dict[uuid.UUID, str],
    session_key: dict[uuid.UUID, str],
    lore_key: dict[uuid.UUID, str],
) -> list[dict]:
    threads = list(
        (
            await db.execute(
                select(DiscussionThread)
                .where(
                    DiscussionThread.campaign_id == campaign_id,
                    DiscussionThread.deleted_at.is_(None),
                )
                .order_by(DiscussionThread.created_at, DiscussionThread.id)
            )
        ).scalars()
    )
    if not threads:
        return []
    # The threads, and their posts, as subqueries and not as lists of their
    # ids, which would carry an argument a row (#1113).
    live_threads = select(DiscussionThread.id).where(
        DiscussionThread.campaign_id == campaign_id,
        DiscussionThread.deleted_at.is_(None),
    )
    live_posts = select(DiscussionPost.id).where(
        DiscussionPost.thread_id.in_(live_threads)
    )
    posts = list(
        (
            await db.execute(
                select(DiscussionPost)
                .where(DiscussionPost.thread_id.in_(live_threads))
                .order_by(DiscussionPost.created_at, DiscussionPost.id)
            )
        ).scalars()
    )
    people = list(
        (
            await db.execute(
                select(DiscussionAudiencePerson)
                .where(
                    DiscussionAudiencePerson.thread_id.in_(live_threads)
                    | DiscussionAudiencePerson.post_id.in_(live_posts)
                )
                # No created_at on this table: by key, so two exports agree.
                .order_by(DiscussionAudiencePerson.id)
            )
        ).scalars()
    )
    characters = {
        c.id: c
        for c in (
            await db.execute(
                select(CampaignCharacter).where(
                    CampaignCharacter.campaign_id == campaign_id
                )
            )
        ).scalars()
    }
    user_ids = {t.started_by for t in threads} | {p.author_id for p in posts}
    user_ids.discard(None)
    names = (
        {
            u.id: u.effective_display_name
            for u in (
                await db.execute(
                    select(User).where(
                        User.id.in_(
                            select(DiscussionThread.started_by).where(
                                DiscussionThread.id.in_(live_threads)
                            )
                        )
                        | User.id.in_(
                            select(DiscussionPost.author_id).where(
                                DiscussionPost.id.in_(live_posts)
                            )
                        )
                    )
                )
            ).scalars()
        }
        if user_ids
        else {}
    )

    def who(user_id, imported) -> dict:
        return {
            "member_key": member_key.get(user_id) if user_id else None,
            "name": names.get(user_id) or imported or "Deleted user",
        }

    from app.models.party import Party

    main_party = await db.scalar(
        select(Party.id).where(Party.campaign_id == campaign_id, Party.is_main)
    )

    def audience(kind, owner_attr: str, owner_id, party_id=None) -> dict:
        mine = [p for p in people if getattr(p, owner_attr) == owner_id]
        if kind == AUDIENCE_PARTY and party_id not in (None, main_party):
            # Another party than the main one: the import has only one.
            kind = AUDIENCE_GM
        return {
            "kind": kind,
            "member_keys": sorted(
                member_key[p.user_id]
                for p in mine
                if p.user_id is not None and p.user_id in member_key
            ),
            "characters": [
                {
                    "member_key": member_key.get(characters[p.character_id].user_id),
                    "name": characters[p.character_id].name,
                }
                for p in mine
                if p.character_id is not None and p.character_id in characters
            ],
        }

    out = []
    for thread in threads:
        mine = [p for p in posts if p.thread_id == thread.id]
        answer = next(
            (i for i, p in enumerate(mine) if p.id == thread.answer_post_id), None
        )
        thread_audience = audience(
            thread.audience_kind, "thread_id", thread.id, thread.audience_party_id
        )
        if thread.audience_user_id in member_key:
            thread_audience["member_keys"] = [member_key[thread.audience_user_id]]
        out.append(
            {
                # What a page's footnotes call it (#1657), and only that.
                "id": str(thread.id),
                "kind": thread.kind,
                "title": thread.title,
                "created_at": _iso(thread.created_at),
                "last_post_at": _iso(thread.last_post_at),
                "started_by": who(thread.started_by, thread.imported_starter),
                "about": {
                    "session_key": session_key.get(thread.session_id)
                    if thread.session_id
                    else None,
                    "lore_key": lore_key.get(thread.lore_entry_id)
                    if thread.lore_entry_id
                    else None,
                },
                "audience": thread_audience,
                "answer_post": answer,
                "verdict": thread.verdict,
                "verdict_at": _iso(thread.verdict_at),
                "locked": thread.locked_at is not None,
                "locked_at": _iso(thread.locked_at),
                "posts": [
                    {
                        "id": str(p.id),
                        "author": who(p.author_id, p.imported_author),
                        "body": p.body,
                        "created_at": _iso(p.created_at),
                        "audience": audience(
                            p.audience_kind, "post_id", p.id, p.audience_party_id
                        )
                        if p.audience_kind
                        else None,
                        "hidden": p.hidden_at is not None,
                        "hidden_at": _iso(p.hidden_at),
                        "edited_at": _iso(p.edited_at),
                        "canon_lore_key": lore_key.get(p.canon_lore_entry_id)
                        if p.canon_lore_entry_id
                        else None,
                        "canon_at": _iso(p.canon_at),
                    }
                    for p in mine
                ],
            }
        )
    return out


def old_id(raw: dict) -> uuid.UUID | None:
    """The id a row had where the archive was made; older archives have none."""
    try:
        return uuid.UUID(str(raw.get("id")))
    except ValueError:
        return None


def _narrowed(kind) -> str:
    return kind if kind in KEPT_ON_IMPORT else AUDIENCE_GM


def _threads_of(threads) -> list:
    """The file's threads, as :func:`import_threads` loops over them."""
    return threads if isinstance(threads, list) else []


def _posts_of(raw: dict) -> list:
    """One thread's posts, as :func:`import_threads` loops over them."""
    return raw.get("posts") if isinstance(raw.get("posts"), list) else []


def count(threads) -> dict[str, int]:
    """How many threads and posts :func:`import_threads` would loop over,
    for the count an import takes before it builds anything
    (``import_bounds``, #1105). The same two lists it reads, before its own
    skipping: never fewer than it makes."""
    rows = _threads_of(threads)
    return {
        "threads": len(rows),
        "posts": sum(len(_posts_of(raw)) for raw in rows if isinstance(raw, dict)),
    }


async def import_threads(
    db: AsyncSession,
    campaign_id: uuid.UUID,
    threads: list,
    *,
    session_by_key: dict,
    lore_by_key: dict,
    moved: dict[tuple[str, uuid.UUID], uuid.UUID] | None = None,
) -> int:
    """Add the archive's threads to the new campaign, inside the caller's
    transaction. Returns how many came in. Anything malformed is skipped, as
    the rest of the import does. *moved* is told each thread's and post's new
    id, for the pages' footnotes (``wiki_links.move_footnotes``)."""
    moved = {} if moved is None else moved
    now = datetime.now(timezone.utc)
    count = 0
    unreadable = 0
    for raw in _threads_of(threads):
        if not isinstance(raw, dict) or raw.get("kind") not in THREAD_KINDS:
            unreadable += 1
            continue
        # A thread that says it was deleted is not brought back live (#990):
        # the export never writes one, and nothing here could put it in the
        # bin. The same for a post — and a thread whose opening post is the
        # deleted one would open on a reply, so it stays out whole.
        if archive_bin.marked_deleted(raw):
            continue
        title = raw.get("title")
        raw_posts = _posts_of(raw)
        if raw_posts and archive_bin.marked_deleted(raw_posts[0]):
            continue
        # Each post with its place in the file, which is what ``answer_post``
        # counts in: leaving one out must not move the answer onto another.
        posts = [
            (place, p)
            for place, p in enumerate(raw_posts)
            if isinstance(p, dict)
            and isinstance(p.get("body"), str)
            and p["body"]
            and not archive_bin.marked_deleted(p)
        ]
        unreadable += sum(
            not (isinstance(p, dict) and isinstance(p.get("body"), str) and p["body"])
            for p in raw_posts
        )
        if not isinstance(title, str) or not title.strip() or not posts:
            unreadable += 1
            continue
        about = raw.get("about") if isinstance(raw.get("about"), dict) else {}
        session = session_by_key.get(str(about.get("session_key")))
        entry = lore_by_key.get(str(about.get("lore_key")))
        created = J.parse_time(raw.get("created_at")) or now
        verdict = raw.get("verdict") if raw.get("kind") == "rumour" else None
        thread = DiscussionThread(
            id=uuid.uuid4(),
            campaign_id=campaign_id,
            kind=raw["kind"],
            title=title.strip(),
            imported_starter=_name(raw.get("started_by")),
            session_id=session.id if session and not entry else None,
            lore_entry_id=entry.id if entry else None,
            audience_kind=_narrowed((raw.get("audience") or {}).get("kind")),
            verdict=verdict if verdict in VERDICTS else None,
            verdict_at=J.parse_time(raw.get("verdict_at"))
            if verdict in VERDICTS
            else None,
            locked_at=(J.parse_time(raw.get("locked_at")) or now)
            if raw.get("locked")
            else None,
            created_at=created,
            last_post_at=J.parse_time(raw.get("last_post_at")) or created,
        )
        db.add(thread)
        if (old := old_id(raw)) is not None:
            moved["thread", old] = thread.id
        made: list[DiscussionPost] = []
        by_place: dict[int, DiscussionPost] = {}
        for i, (place, p) in enumerate(posts):
            kind = (p.get("audience") or {}).get("kind")
            canon = lore_by_key.get(str(p.get("canon_lore_key")))
            post = DiscussionPost(
                id=uuid.uuid4(),
                thread_id=thread.id,
                imported_author=_name(p.get("author")),
                body=p["body"],
                # A note keeps being a note — for the GMs, unless it was for
                # the table or the party. The opening post never has one.
                audience_kind=_narrowed(kind) if kind and i else None,
                # Either mark hides it: a file that says when a post was
                # hidden and forgets ``hidden`` must not show it (#990).
                hidden_at=(J.parse_time(p.get("hidden_at")) or now)
                if p.get("hidden") or p.get("hidden_at")
                else None,
                edited_at=J.parse_time(p.get("edited_at")),
                canon_lore_entry_id=canon.id if canon else None,
                canon_at=(J.parse_time(p.get("canon_at")) or now) if canon else None,
                created_at=J.parse_time(p.get("created_at")) or created,
            )
            made.append(post)
            if (old := old_id(p)) is not None:
                moved["post", old] = post.id
            if i:
                by_place[place] = post
        # The posts need the thread's row, and the answer needs the posts'.
        await db.flush()
        db.add_all(made)
        await db.flush()
        answer = raw.get("answer_post")
        answered = (
            by_place.get(answer)
            if isinstance(answer, int) and not isinstance(answer, bool)
            else None
        )
        if (
            raw["kind"] == "question"
            and answered is not None
            and answered.audience_kind is None
            and answered.hidden_at is None
        ):
            thread.answer_post_id = answered.id
        count += 1
    if unreadable:
        logger.warning(
            "import: campaign %s left out %d discussion rows it couldn't read",
            campaign_id,
            unreadable,
        )
    return count


def _name(who) -> str:
    if isinstance(who, dict) and isinstance(who.get("name"), str) and who["name"]:
        return who["name"][:200]
    return "Someone"
