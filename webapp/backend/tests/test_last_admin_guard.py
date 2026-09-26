"""Tests for the last-administrator guard (#835).

The site must always keep at least one administrator, so both ways an admin
role can be removed — demotion via ``PATCH /admin/users/{id}/admin`` and
account deletion — are refused with 409 when they would leave zero.
"""

import uuid

from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.user import User


async def _make_admin(db: AsyncSession, *, name: str = "Second Admin") -> User:
    user = User(
        oidc_sub=f"admin-{uuid.uuid4()}",
        oidc_issuer="http://test-issuer",
        display_name=name,
        email=f"{name.lower().replace(' ', '-')}@test.example",
        is_admin=True,
    )
    db.add(user)
    await db.flush()
    return user


# ── Demotion via PATCH /admin/users/{id}/admin ──────────────────────────────


async def test_demoting_the_last_admin_is_refused(
    admin_client: AsyncClient, admin_user: User, db: AsyncSession
):
    """`admin_user` is the sole administrator; revoking it must be refused."""
    resp = await admin_client.patch(
        f"/api/admin/users/{admin_user.id}/admin",
        params={"is_admin": False},
    )
    assert resp.status_code == 409
    assert resp.json()["detail"] == (
        "This is the only administrator. Make someone else an administrator " "first."
    )

    await db.refresh(admin_user)
    assert admin_user.is_admin is True


async def test_demoting_one_of_two_admins_succeeds(
    admin_client: AsyncClient, admin_user: User, db: AsyncSession
):
    """With a second administrator present, revoking one is allowed."""
    second_admin = await _make_admin(db)

    resp = await admin_client.patch(
        f"/api/admin/users/{second_admin.id}/admin",
        params={"is_admin": False},
    )
    assert resp.status_code == 200
    assert resp.json()["is_admin"] is False

    await db.refresh(second_admin)
    assert second_admin.is_admin is False
    # The acting admin is untouched.
    await db.refresh(admin_user)
    assert admin_user.is_admin is True


async def test_demoting_yourself_when_another_admin_exists_succeeds(
    admin_client: AsyncClient, admin_user: User, db: AsyncSession
):
    """Not part of the fix: this was already allowed and must stay allowed."""
    await _make_admin(db)

    resp = await admin_client.patch(
        f"/api/admin/users/{admin_user.id}/admin",
        params={"is_admin": False},
    )
    assert resp.status_code == 200
    assert resp.json()["is_admin"] is False

    await db.refresh(admin_user)
    assert admin_user.is_admin is False


# ── Deletion paths ───────────────────────────────────────────────────────────


async def test_deleting_the_last_admin_via_self_service_is_refused(
    admin_client: AsyncClient, admin_user: User, db: AsyncSession
):
    """DELETE /api/me as the sole administrator must be refused (#835)."""
    resp = await admin_client.delete("/api/me")
    assert resp.status_code == 409
    assert resp.json()["detail"] == (
        "This is the only administrator. Make someone else an administrator "
        "before deleting this account."
    )

    assert await db.get(User, admin_user.id) is not None


async def test_deleting_the_last_admin_via_admin_route_is_refused(
    admin_client: AsyncClient, admin_user: User, db: AsyncSession
):
    """The admin-initiated delete route guards the same invariant (#835)."""
    resp = await admin_client.delete(f"/api/admin/users/{admin_user.id}")
    assert resp.status_code == 409
    assert resp.json()["detail"] == (
        "This is the only administrator. Make someone else an administrator "
        "before deleting this account."
    )

    assert await db.get(User, admin_user.id) is not None


async def test_deleting_one_of_two_admins_succeeds(
    admin_client: AsyncClient, admin_user: User, db: AsyncSession
):
    """With a second administrator present, deleting one is allowed."""
    second_admin = await _make_admin(db)

    resp = await admin_client.delete(f"/api/admin/users/{second_admin.id}")
    assert resp.status_code == 204
    assert await db.get(User, second_admin.id) is None
