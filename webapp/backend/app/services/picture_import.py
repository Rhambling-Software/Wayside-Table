"""Bring a picture in from a web address, as a page's attachment (#1181).

One function, :func:`fetch_and_attach`, behind the editor's route
(``POST .../attachments/from-url``) and Wiki health's "Bring it in"
(:func:`app.services.wiki_health.bring_pictures_in`), so the rate limit, the
fetcher and the provenance are the same for both. The fetch itself is
:func:`app.services.image_service.fetch_remote_image`, the page-picture
fetcher: this module never opens a connection.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone

from sqlalchemy.ext.asyncio import AsyncSession

from app.models.lore_entry import LoreAttachment, LoreEntry
from app.services import files_service, handout_service, image_service, media_limits


class BringInError(Exception):
    """Why a picture was not brought in; ``status`` is the HTTP answer."""

    def __init__(self, status: int, detail: str) -> None:
        super().__init__(detail)
        self.status = status
        self.detail = detail


async def fetch_and_attach(
    db: AsyncSession, entry: LoreEntry, url: str, user_id: uuid.UUID
) -> LoreAttachment:
    """Charge the rate limit (429 / 503 as :class:`fastapi.HTTPException`),
    download *url* and store it as a picture attached to *entry*, with the
    address and the time kept on it. Flushes; the caller commits.

    :class:`BringInError` 422 for anything wrong with the address or the file:
    not https, not a public address, the site refused, too large, not a JPEG,
    PNG, WebP or GIF."""
    address = (url or "").strip()
    await media_limits.charge_fetch(entry.campaign_id, user_id)
    try:
        data = await image_service.fetch_remote_image(address)
        return await handout_service.add_attachment(
            db,
            entry,
            data,
            created_by=user_id,
            source_url=address,
            fetched_at=datetime.now(timezone.utc),
        )
    except (image_service.ImageError, files_service.AttachmentError) as exc:
        raise BringInError(422, str(exc)) from None


async def discard(
    db: AsyncSession, campaign_id: uuid.UUID, attachment: LoreAttachment
) -> None:
    """Take back an attachment that was stored and then not used: its file and
    its row."""
    files_service.absolute_path(campaign_id, attachment.path).unlink(missing_ok=True)
    await db.delete(attachment)
    await db.flush()
