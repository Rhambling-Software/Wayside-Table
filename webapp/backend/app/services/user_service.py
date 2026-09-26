"""User profile business logic."""

from sqlalchemy.ext.asyncio import AsyncSession

from app.models.user import User
from app.schemas.user import UserUpdate


async def update_user(
    db: AsyncSession,
    user: User,
    data: UserUpdate,
) -> User:
    """Apply only the provided profile fields to the user."""
    for field, value in data.model_dump(exclude_unset=True).items():
        setattr(user, field, value)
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


async def count_admins(db: AsyncSession) -> int:
    """Return the number of administrators (#835).

    Excludes the reserved "Deleted user" tombstone (``is_system``) — it is
    never an administrator, but this mirrors the same exclusion used
    everywhere else admins are counted or listed. Deleted users don't need a
    separate exclusion: deletion removes the row outright (see
    ``account_deletion_service``), so there is no lingering "deleted" admin
    row to count.
    """
    from sqlalchemy import func, select

    result = await db.scalar(
        select(func.count())
        .select_from(User)
        .where(User.is_system.is_(False), User.is_admin.is_(True))
    )
    return result or 0


async def set_admin(db: AsyncSession, user: User, is_admin: bool) -> User:
    """Grant or revoke admin status for a user."""
    user.is_admin = is_admin
    await db.commit()
    await db.refresh(user)
    return user
