"""``GET /api/addon``: what the add-on adds to the app's menus (#1143, step 5).

docs/design/add-on-seam.md, section 6. The add-on's own routes are under the
same prefix.
"""

from typing import Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel

from app.addons.loader import current
from app.auth.dependencies import get_current_user
from app.models.user import User

router = APIRouter()


class PageOut(BaseModel):
    slot: Literal["account", "admin"]
    path: str
    label: str


class AddonOut(BaseModel):
    """Empty on a server without an add-on."""

    pages: list[PageOut] = []
    script: str | None = None
    style: str | None = None


@router.get("", response_model=AddonOut)
async def addon_pages(current_user: User = Depends(get_current_user)) -> AddonOut:
    addon = current()
    if addon is None or addon.pages is None:
        return AddonOut()
    return AddonOut(**addon.pages.shown_to(is_admin=current_user.is_admin))
