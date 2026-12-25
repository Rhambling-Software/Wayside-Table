"""A campaign's discussions (lane 7, #733, #654). Mounted under ``/api``.

The board and starting a thread are campaign-scoped
(``/campaigns/{id}/discussions``, members only). Everything about one thread
or post is addressed by its own id (``/discussions/{id}``,
``/discussion-posts/{id}``), and **a thread or post the caller can't see is a
404 with the same body as one that doesn't exist** — never a 403, which would
say that it does. A 403 is for something the caller can see but may not do.

The rules (who may do what, what a thread can be about) are
:mod:`app.services.discussion_service`'s; who can see what is
:mod:`app.services.audience_service`'s. This module only translates.
"""

import uuid
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.dependencies import get_current_user, require_campaign_member
from app.database import get_db
from app.models.user import User
from app.schemas.discussion import (
    AnswerIn,
    AudienceBody,
    AudienceChangeOut,
    AudienceCheckOut,
    CanonIn,
    CanonMade,
    FollowIn,
    FollowOut,
    PostCreate,
    PostOut,
    PostUpdate,
    TalkCounts,
    ThreadCreate,
    ThreadDeleted,
    ThreadList,
    ThreadOut,
    ThreadRead,
    ThreadUpdate,
    VerdictIn,
)
from app.services import discussion_service as talk
from app.services.discussion_service import DiscussionError, ThreadContext

router = APIRouter(tags=["discussions"])


def _raise(exc: DiscussionError) -> None:
    raise HTTPException(status_code=exc.status, detail=exc.detail) from exc


async def _thread(
    db: AsyncSession, thread_id: uuid.UUID, user: User, *, deleted: bool = False
) -> ThreadContext:
    try:
        return await talk.load_thread(db, thread_id, user.id, deleted=deleted)
    except DiscussionError as exc:
        _raise(exc)


async def _view(db: AsyncSession, ctx: ThreadContext) -> dict:
    return await talk.thread_view(db, ctx)


# ── The board ────────────────────────────────────────────────────────────────


@router.get("/campaigns/{campaign_id}/discussions", response_model=ThreadList)
async def list_discussions(
    campaign_id: uuid.UUID,
    kind: Literal["question", "discussion", "rumour"] | None = Query(default=None),
    state: Literal["open", "answered", "confirmed", "denied"] | None = Query(
        default=None
    ),
    session_id: uuid.UUID | None = Query(default=None),
    lore_entry_id: uuid.UUID | None = Query(default=None),
    plot_thread_id: uuid.UUID | None = Query(default=None),
    cursor: str | None = Query(default=None, max_length=200),
    limit: int = Query(default=talk.PAGE_SIZE, ge=1, le=talk.PAGE_MAX),
    user: User = Depends(require_campaign_member),
    db: AsyncSession = Depends(get_db, scope="function"),
):
    """The threads this member can see, newest activity first. The Talk tabs
    are this list with ``session_id`` or ``lore_entry_id``."""
    try:
        return await talk.list_threads(
            db,
            campaign_id,
            user.id,
            kind=kind,
            state=state,
            session_id=session_id,
            lore_entry_id=lore_entry_id,
            plot_thread_id=plot_thread_id,
            cursor=cursor,
            limit=limit,
        )
    except DiscussionError as exc:
        _raise(exc)


@router.post(
    "/campaigns/{campaign_id}/discussions",
    response_model=ThreadOut,
    status_code=status.HTTP_201_CREATED,
)
async def start_discussion(
    campaign_id: uuid.UUID,
    payload: ThreadCreate,
    user: User = Depends(require_campaign_member),
    db: AsyncSession = Depends(get_db, scope="function"),
):
    """Start a question, a discussion or a rumour, with its opening post."""
    try:
        ctx = await talk.create_thread(db, campaign_id, user.id, payload)
    except DiscussionError as exc:
        _raise(exc)
    return await _view(db, ctx)


@router.get("/campaigns/{campaign_id}/talk-counts", response_model=TalkCounts)
async def talk_counts(
    campaign_id: uuid.UUID,
    session_id: uuid.UUID | None = Query(default=None),
    lore_entry_id: uuid.UUID | None = Query(default=None),
    user: User = Depends(require_campaign_member),
    db: AsyncSession = Depends(get_db, scope="function"),
):
    """The Contents count, and one session's or article's Talk tab counts."""
    if session_id and lore_entry_id:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Ask about a session or an article, not both.",
        )
    return await talk.talk_counts(
        db, campaign_id, user.id, session_id=session_id, lore_entry_id=lore_entry_id
    )


# ── A thread ─────────────────────────────────────────────────────────────────


@router.get("/discussions/{thread_id}", response_model=ThreadOut)
async def read_discussion(
    thread_id: uuid.UUID,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db, scope="function"),
):
    """The thread and the posts this reader can see, oldest first. A read,
    nothing more: it does not mark the thread read (a prefetch or a link
    preview must not, #1163); the page asks for that with ``POST .../read``."""
    ctx = await _thread(db, thread_id, user)
    return await _view(db, ctx)


@router.post("/discussions/{thread_id}/read", status_code=status.HTTP_204_NO_CONTENT)
async def mark_discussion_read(
    thread_id: uuid.UUID,
    payload: ThreadRead | None = None,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db, scope="function"),
):
    """Mark the thread read for this reader, up to the newest post the page
    showed (``up_to``), or to now. Idempotent. A thread this reader cannot see
    is a 404, as for the GET."""
    ctx = await _thread(db, thread_id, user)
    await talk.mark_read(db, ctx, payload.up_to if payload else None)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.patch("/discussions/{thread_id}", response_model=ThreadOut)
async def update_discussion(
    thread_id: uuid.UUID,
    payload: ThreadUpdate,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db, scope="function"),
):
    """Retitle it (its starter or a GM), or change who can see it (a GM either
    way; its starter only wider)."""
    ctx = await _thread(db, thread_id, user)
    try:
        await talk.update_thread(db, ctx, payload)
    except DiscussionError as exc:
        _raise(exc)
    return await _view(db, ctx)


@router.post(
    "/discussions/{thread_id}/audience-change", response_model=AudienceChangeOut
)
async def preview_audience_change(
    thread_id: uuid.UUID,
    payload: AudienceBody,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db, scope="function"),
):
    """Who a change would let in and shut out. Changes nothing."""
    ctx = await _thread(db, thread_id, user)
    try:
        return talk.audience_change(ctx, payload.audience)
    except DiscussionError as exc:
        _raise(exc)


@router.post("/discussions/{thread_id}/audience-check", response_model=AudienceCheckOut)
async def check_note_audience(
    thread_id: uuid.UUID,
    payload: AudienceBody,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db, scope="function"),
):
    """Whether a GM's note for this audience fits inside the thread (IS-145),
    so the page can say "Refused" before posting."""
    ctx = await _thread(db, thread_id, user)
    try:
        return talk.audience_check(ctx, payload.audience)
    except DiscussionError as exc:
        _raise(exc)


@router.post(
    "/discussions/{thread_id}/posts",
    response_model=PostOut,
    status_code=status.HTTP_201_CREATED,
)
async def reply_to_discussion(
    thread_id: uuid.UUID,
    payload: PostCreate,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db, scope="function"),
):
    """Reply. A GM's ``audience`` makes it a note for fewer people. 409 when
    the thread is locked; 422 when the note would reach outside it."""
    ctx = await _thread(db, thread_id, user)
    try:
        post = await talk.reply(db, ctx, payload)
    except DiscussionError as exc:
        _raise(exc)
    return await talk.post_view(db, ctx, post)


@router.post("/discussions/{thread_id}/answer", response_model=ThreadOut)
async def mark_answer(
    thread_id: uuid.UUID,
    payload: AnswerIn,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db, scope="function"),
):
    """Mark a question's answer (the asker or a GM), or reopen it (``null``)."""
    ctx = await _thread(db, thread_id, user)
    try:
        await talk.mark_answer(db, ctx, payload.post_id)
    except DiscussionError as exc:
        _raise(exc)
    return await _view(db, ctx)


@router.post("/discussions/{thread_id}/verdict", response_model=ThreadOut)
async def rumour_verdict(
    thread_id: uuid.UUID,
    payload: VerdictIn,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db, scope="function"),
):
    """Confirm or deny a rumour (a GM), or take the verdict back (``null``)."""
    ctx = await _thread(db, thread_id, user)
    try:
        await talk.set_verdict(
            db, ctx, payload.verdict, make_quest_title=payload.make_quest_title
        )
    except DiscussionError as exc:
        _raise(exc)
    return await _view(db, ctx)


async def _locked(db, thread_id, user, locked: bool):
    ctx = await _thread(db, thread_id, user)
    try:
        await talk.set_locked(db, ctx, locked)
    except DiscussionError as exc:
        _raise(exc)
    return await _view(db, ctx)


@router.post("/discussions/{thread_id}/lock", response_model=ThreadOut)
async def lock_discussion(
    thread_id: uuid.UUID,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db, scope="function"),
):
    """Lock it (a GM): still readable, and nobody posts, a GM included."""
    return await _locked(db, thread_id, user, True)


@router.post("/discussions/{thread_id}/unlock", response_model=ThreadOut)
async def unlock_discussion(
    thread_id: uuid.UUID,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db, scope="function"),
):
    return await _locked(db, thread_id, user, False)


@router.delete("/discussions/{thread_id}", response_model=ThreadDeleted)
async def delete_discussion(
    thread_id: uuid.UUID,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db, scope="function"),
):
    """Delete it (a GM), with an undo: ``POST …/restore``."""
    ctx = await _thread(db, thread_id, user)
    try:
        deleted_at = await talk.delete_thread(db, ctx)
    except DiscussionError as exc:
        _raise(exc)
    return {"id": ctx.thread.id, "deleted_at": deleted_at}


@router.post("/discussions/{thread_id}/restore", response_model=ThreadOut)
async def restore_discussion(
    thread_id: uuid.UUID,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db, scope="function"),
):
    ctx = await _thread(db, thread_id, user, deleted=True)
    try:
        await talk.restore_thread(db, ctx)
    except DiscussionError as exc:
        _raise(exc)
    return await _view(db, ctx)


@router.put("/discussions/{thread_id}/follow", response_model=FollowOut)
async def follow_discussion(
    thread_id: uuid.UUID,
    payload: FollowIn,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db, scope="function"),
):
    """Follow or unfollow. Stored only as an explicit choice; the starter,
    everyone who has posted and the GMs follow unless they say otherwise."""
    ctx = await _thread(db, thread_id, user)
    await talk.set_following(db, ctx, payload.following)
    return {"following": payload.following}


# ── A post ───────────────────────────────────────────────────────────────────


async def _post(db, post_id, user):
    try:
        return await talk.load_post(db, post_id, user.id)
    except DiscussionError as exc:
        _raise(exc)


@router.patch("/discussion-posts/{post_id}", response_model=PostOut)
async def edit_discussion_post(
    post_id: uuid.UUID,
    payload: PostUpdate,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db, scope="function"),
):
    """Edit a post: its writer, or a GM (T9). Marked as edited; no history."""
    ctx, post = await _post(db, post_id, user)
    try:
        await talk.edit_post(db, ctx, post, payload.body)
    except DiscussionError as exc:
        _raise(exc)
    return await talk.post_view(db, ctx, post)


async def _hidden(db, post_id, user, hidden: bool):
    ctx, post = await _post(db, post_id, user)
    try:
        await talk.set_hidden(db, ctx, post, hidden)
    except DiscussionError as exc:
        _raise(exc)
    return await talk.post_view(db, ctx, post)


@router.post("/discussion-posts/{post_id}/hide", response_model=PostOut)
async def hide_discussion_post(
    post_id: uuid.UUID,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db, scope="function"),
):
    """Hide a post (a GM). Its body is withheld from everyone else."""
    return await _hidden(db, post_id, user, True)


@router.post("/discussion-posts/{post_id}/unhide", response_model=PostOut)
async def unhide_discussion_post(
    post_id: uuid.UUID,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db, scope="function"),
):
    return await _hidden(db, post_id, user, False)


@router.delete("/discussion-posts/{post_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_discussion_post(
    post_id: uuid.UUID,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db, scope="function"),
):
    """Delete a post for good (a GM), never the opening post."""
    ctx, post = await _post(db, post_id, user)
    try:
        await talk.delete_post(db, ctx, post)
    except DiscussionError as exc:
        _raise(exc)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post(
    "/discussion-posts/{post_id}/canon",
    response_model=CanonMade,
    status_code=status.HTTP_201_CREATED,
)
async def make_discussion_post_canon(
    post_id: uuid.UUID,
    payload: CanonIn,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db, scope="function"),
):
    """Make a marked answer, or a confirmed rumor, canon (a GM; IS-146): a new
    article, or a section of one, in a block of its own audience if narrower
    than the table (D219); 409 when it is canon already."""
    ctx, post = await _post(db, post_id, user)
    try:
        lore_entry_id = await talk.make_canon(db, ctx, post, payload)
    except DiscussionError as exc:
        _raise(exc)
    return {"lore_entry_id": lore_entry_id}
