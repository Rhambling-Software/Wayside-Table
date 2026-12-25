"""User profile business logic."""

from fastapi import HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.user import User
from app.schemas.user import UserUpdate


async def update_user(
    db: AsyncSession,
    user: User,
    data: UserUpdate,
) -> User:
    """Apply only the provided profile fields to the user."""
    old_name = user.effective_display_name
    for field, value in data.model_dump(exclude_unset=True).items():
        setattr(user, field, value)
    new_name = user.effective_display_name
    if new_name != old_name:
        # Their old name must not outlive the change in their sessions (#1377).
        from app.services import person_rename

        try:
            await person_rename.rename_person(db, user, old_name, new_name)
        except Exception:
            # Nothing is logged or chained: a DBAPI error carries the statement
            # parameters, which here are the person's names (#1377).
            await db.rollback()
            raise HTTPException(
                status_code=500,
                detail=(
                    "Quest Board couldn't change your name everywhere, so it changed nothing. Try again."
                ),
            ) from None
    await db.commit()
    await db.refresh(user)
    return user


async def get_user_count(db: AsyncSession) -> int:
    """Return the total number of registered (non-system) users."""
    from sqlalchemy import func, select

    result = await db.scalar(
        select(func.count()).select_from(User).where(User.is_system.is_(False))
    )
    return result or 0


async def get_all_users(db: AsyncSession) -> list[User]:
    """Return all real users ordered by creation date (admin view).

    The reserved "Deleted user" tombstone (``is_system``) is never listed.
    """
    from sqlalchemy import select

    result = await db.execute(
        select(User).where(User.is_system.is_(False)).order_by(User.created_at)
    )
    return list(result.scalars().all())


async def count_admins(db: AsyncSession, *, lock: bool = False) -> int:
    """Return the number of administrators (#835).

    With *lock*, their rows are held until the transaction ends, so that two of
    them leaving at the same moment are counted one after the other (#1585).

    Excludes the reserved "Deleted user" tombstone (``is_system``) — it is
    never an administrator, but this mirrors the same exclusion used
    everywhere else admins are counted or listed. Deleted users don't need a
    separate exclusion: deletion removes the row outright (see
    ``account_deletion_service``), so there is no lingering "deleted" admin
    row to count.
    """
    from sqlalchemy import select

    query = (
        select(User.id)
        .where(User.is_system.is_(False), User.is_admin.is_(True))
        .order_by(User.id)
    )
    if lock:
        query = query.with_for_update()
    return len((await db.scalars(query)).all())


async def set_admin(db: AsyncSession, user: User, is_admin: bool) -> User:
    """Grant or revoke admin status for a user."""
    user.is_admin = is_admin
    await db.commit()
    await db.refresh(user)
    return user
