"""What the add-on adds to the app's menus (#1143, step 5) and says on its pages
(#1145).

docs/design/add-on-seam.md, section 6. The add-on's own routes are under the
same prefix.
"""

import uuid
from typing import Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from app.addons import notices
from app.addons.loader import current
from app.addons.policy import is_path
from app.auth.dependencies import get_current_user, require_campaign_member
from app.database import get_db
from app.models.user import User
from app.services import settings_service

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


class AiNoticesOut(BaseModel):
    """Why AI can't be used in the campaign now, for each of its two halves. None
    is that it can, as far as the add-on is concerned."""

    #: What writes: suggestions, drafts, the Prep tools.
    writing: NoticeOut | None = None
    #: Recording, which needs a transcript and a summary.
    recording: NoticeOut | None = None


@router.get("/notices/campaign-ai/{campaign_id}", response_model=AiNoticesOut)
async def addon_ai_notices(
    campaign_id: uuid.UUID,
    current_user: User = Depends(require_campaign_member),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> AiNoticesOut:
    """What the page says beside the AI features it greys out (#1857). A half
    that runs on the campaign's own AI keys has nothing to say, and with AI
    features off there is nothing to grey out."""
    if current() is None or await settings_service.ai_is_off(db, campaign_id):
        return AiNoticesOut()
    llm = await settings_service.get_llm_config(db, campaign_id=campaign_id)
    asr = await settings_service.get_whisper_config(db, campaign_id=campaign_id)
    writes_itself = llm is not None and llm.campaign_address
    hears_itself = asr is not None and asr.campaign_address
    if writes_itself and hears_itself:
        return AiNoticesOut()
    place = notices.Place("campaign-ai", current_user.id, campaign_id)
    said = [n for n in _shown(await notices.at(place)) if n.blocks]
    first = said[0] if said else None
    return AiNoticesOut(writing=None if writes_itself else first, recording=first)
