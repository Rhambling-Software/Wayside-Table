"""What the add-on adds to the app's menus (#1143, step 5) and says on its pages
(#1145).

docs/design/add-on-seam.md, section 6. The add-on's own routes are under the
same prefix.
"""

import uuid
from typing import Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel

from app.addons import notices
from app.addons.loader import current
from app.addons.policy import is_path
from app.auth.dependencies import get_current_user, require_campaign_member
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
    #: Whether a page has anything to ask for at ``/notices``.
    notices: bool = False


@router.get("", response_model=AddonOut)
async def addon_pages(current_user: User = Depends(get_current_user)) -> AddonOut:
    addon = current()
    if addon is None:
        return AddonOut()
    pages = addon.pages.shown_to(is_admin=current_user.is_admin) if addon.pages else {}
    return AddonOut(**pages, notices=addon.notices is not None)


class ActionOut(BaseModel):
    label: str
    href: str


class NoticeOut(BaseModel):
    kind: Literal["hint", "quiet", "warn"]
    title: str
    text: str | None = None
    action: ActionOut | None = None
    blocks: bool = False


def _shown(said: list[notices.Notice]) -> list[NoticeOut]:
    return [
        NoticeOut(
            kind=notice.kind,
            title=notice.title,
            text=notice.text,
            action=(
                ActionOut(label=notice.action.label, href=notice.action.href)
                if notice.action and is_path(notice.action.href)
                else None
            ),
            blocks=notice.blocks,
        )
        for notice in said
    ]


@router.get("/notices/{page}", response_model=list[NoticeOut])
async def addon_notices(
    page: Literal["home", "new-campaign", "delete-account"],
    current_user: User = Depends(get_current_user),
) -> list[NoticeOut]:
    return _shown(await notices.at(notices.Place(page, current_user.id)))


@router.get("/notices/campaign/{campaign_id}", response_model=list[NoticeOut])
async def addon_campaign_notices(
    campaign_id: uuid.UUID,
    current_user: User = Depends(require_campaign_member),
) -> list[NoticeOut]:
    place = notices.Place("campaign", current_user.id, campaign_id)
    return _shown(await notices.at(place))
