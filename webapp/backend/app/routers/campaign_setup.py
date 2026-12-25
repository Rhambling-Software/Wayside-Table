"""Starting a campaign from another one (#125).

Mounted under ``/api/campaigns``. **GMs of the source campaign only**: a
setup carries GM-only text, and an owner who is only a player reads none of it
(#644), so `require_gm` and nothing weaker. Three routes:

``GET  /{campaign_id}/setup``       what the dialog offers: the pages grouped by
                                    kind with their default ticks, the maps,
                                    the table's lines and veils, the campaign's
                                    own content packs, who would be invited.
``POST /{campaign_id}/setup-file``  "Save the setup as a file": the zip.
``POST /{campaign_id}/clone``       "Start a new campaign from this one": a
                                    background job (the import's, #1054).

The file is read back by the ordinary import (`POST /campaigns/import`); there
is no second importer. See ``app/services/setup_archive.py`` and
``app/services/clone_service.py``.
"""

from __future__ import annotations

import logging
import uuid
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from fastapi.responses import JSONResponse
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.dependencies import require_gm
from app.database import get_db
from app.limiter import limiter
from app.models.campaign import Campaign, CampaignMember
from app.models.map import Map
from app.models.user import User
from app.reference import affirmation as affirmation_module
from app.schemas.campaign_import import ImportJobResponse
from app.schemas.campaign_setup import (
    CloneRequest,
    SetupFileRequest,
    SetupMembers,
    SetupOverview,
    SetupPack,
    SetupPageGroup,
    SetupChoices,
)
from app.services import (
    archive_zip,
    audit_service,
    clone_service,
    import_jobs,
    safety_service,
    settings_service,
    setup_archive,
)

logger = logging.getLogger(__name__)

router = APIRouter()


async def _options(
    db: AsyncSession, campaign_id: uuid.UUID, choices: SetupChoices, **more
) -> setup_archive.SetupOptions:
    """The choices as the export takes them, after checking that every page
    named is a live page of this campaign (a page of another campaign must
    never be copied through this one)."""
    wanted = set(choices.pages)
    if wanted - await setup_archive.live_page_ids(db, campaign_id):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="A page you chose isn't in this campaign.",
        )
    return setup_archive.SetupOptions(
        page_ids=wanted,
        maps=choices.maps,
        include_safety=choices.include_safety,
        **more,
    )


@router.get("/{campaign_id}/setup", response_model=SetupOverview)
async def get_setup_overview(
    campaign_id: uuid.UUID,
    current_user: User = Depends(require_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> SetupOverview:
    """What "Start a new campaign from this one" and "Save the setup as a file"
    offer (GM of the campaign only).

    ``groups`` lists the live wiki pages by kind, the world first, each page
    with ``default_ticked``: the world (places, organisations, deities,
    creatures, artifacts, concepts, historical events, documents, NPCs) starts
    ticked; player characters, quests and any page made from a session
    (``linked_session_id``) do not.
    """
    campaign = await db.get(Campaign, campaign_id)
    groups = await setup_archive.page_picks(db, campaign_id)
    map_count = (
        await db.scalar(
            select(func.count())
            .select_from(Map)
            .where(Map.campaign_id == campaign_id, Map.deleted_at.is_(None))
        )
    ) or 0
    entries = await safety_service.list_entries(db, campaign_id)
    packs = await clone_service.campaign_packs(db, campaign_id)
    members = (
        await db.execute(
            select(CampaignMember.role, func.count())
            .join(User, User.id == CampaignMember.user_id)
            .where(
                CampaignMember.campaign_id == campaign_id,
                CampaignMember.user_id != current_user.id,
                User.is_system.is_(False),
            )
            .group_by(CampaignMember.role)
        )
    ).all()
    by_role = {role.value: count for role, count in members}
    return SetupOverview(
        source_name=campaign.name,
        groups=[SetupPageGroup(**g) for g in groups],
        has_maps=map_count > 0,
        map_count=map_count,
        safety_entries=len(entries),
        packs=[SetupPack(id=p.id, name=p.name) for p in packs],
        affirmation=affirmation_module.current(),
        members=SetupMembers(
            players=by_role.get("player", 0), gms=by_role.get("gm", 0)
        ),
    )


@router.post(
    "/{campaign_id}/archive-suggestion/dismiss",
    status_code=status.HTTP_204_NO_CONTENT,
)
async def dismiss_archive_suggestion(
    campaign_id: uuid.UUID,
    current_user: User = Depends(require_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> Response:
    """Answer the one-shot's single "archive it?" suggestion (Q191), whichever
    way: it is shown once as a "Needs you" item (`archive_one_shot`) and not
    again. Archiving the campaign (Settings → Archive) ends it too. GM only;
    idempotent, and harmless on a campaign that is not a one-shot."""
    campaign = await db.get(Campaign, campaign_id)
    if campaign is not None and campaign.one_shot_archive_dismissed_at is None:
        campaign.one_shot_archive_dismissed_at = datetime.now(timezone.utc)
        await db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/{campaign_id}/setup-file")
@limiter.limit("20/hour")
async def save_setup_file(
    request: Request,
    campaign_id: uuid.UUID,
    body: SetupFileRequest,
    current_user: User = Depends(require_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
):
    """ "Save the setup as a file" (GM of the campaign only): a zip that any
    Wayside Table 4.6 or later starts a campaign from with "Start from a file"
    (the ordinary import).

    It holds the settings, the game system, the calendar, the wiki's templates
    and reputation levels, the pages and (if asked) the maps chosen, and (if
    asked) the table's lines and veils. It holds no content packs: a pack
    travels as its own `.qbpack` (Settings → Content packs), and the clone
    ("Start a new campaign from this one") copies them.
    """
    options = await _options(db, campaign_id, body)
    campaign = await db.get(Campaign, campaign_id)
    # Imported late: the export is the campaigns router's, and this one is
    # mounted beside it.
    from app.routers.campaign_export import build_campaign_export

    spool, size, filename = await build_campaign_export(db, campaign_id, options)
    try:
        await audit_service.log_event(
            db,
            event="campaign.setup.file_saved",
            description=f"Saved the setup of {campaign.name} as a file",
            actor_id=current_user.id,
            campaign_id=campaign_id,
            target_type="campaign",
            target_id=str(campaign_id),
            context={
                "pages": len(options.page_ids),
                "maps": options.maps,
                "lines_and_veils": options.include_safety,
            },
        )
        await db.commit()
    except BaseException:
        spool.close()
        raise
    # The response closes the file when it has been sent, or has failed.
    return archive_zip.SpoolResponse(spool, size, filename=filename)


@router.post(
    "/{campaign_id}/clone",
    response_model=ImportJobResponse,
    status_code=status.HTTP_202_ACCEPTED,
)
@limiter.limit("10/hour")
async def start_clone(
    request: Request,
    campaign_id: uuid.UUID,
    body: CloneRequest,
    current_user: User = Depends(require_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
):
    """ "Start a new campaign from this one" (GM of the source only; an
    archived source is fine).

    A background job, the import's own (#1054): the answer is the job, and
    `GET /api/campaigns/import/jobs/{id}` follows it until `done`, whose
    `result.id` is the new campaign and whose `result.clone` says what did not
    come: the packs that could not be copied, and whether the invitations
    failed. The caller owns the new campaign and is
    its GM. Nobody else is added: with `invite_same_people`, each other member
    of the source gets an ordinary single-use invitation (the invites page
    lists them, labelled with their names; the source's GMs are invited as
    GMs).

    * `include_packs` copies the campaign's own content packs and needs the
      current affirmation (`affirmed: true` and `affirmation_version`, from
      `GET /setup`), else 422 with the wording beside `detail`, as the pack
      import answers.
    * `include_safety` (the table's lines and veils) is honoured only together
      with `invite_same_people`.
    """
    options = await _options(db, campaign_id, body)
    if body.include_packs:
        try:
            affirmation_module.check(body.affirmed, body.affirmation_version)
        except affirmation_module.AffirmationRequired as exc:
            return JSONResponse(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, content=exc.payload
            )
    clone = clone_service.CloneJob(
        source_id=str(campaign_id),
        user_id=str(current_user.id),
        name=body.name,
        pages=sorted(str(p) for p in options.page_ids),
        maps=body.maps,
        include_packs=body.include_packs,
        include_safety=body.include_safety,
        invite_same_people=body.invite_same_people,
    )

    # The import's own limits: one at a time for a person, two on a server.
    job_id = (await import_jobs.open_job(db, current_user.id)).id
    try:
        limit = await settings_service.get_campaign_import_limit_bytes(db)
        if not await import_jobs.set_waiting(db, job_id, limit, clone=clone.as_args()):
            raise archive_zip.stalled_upload()
        await db.commit()
    except Exception:
        await import_jobs.drop_job(db, job_id)
        await db.commit()
        raise

    try:
        await import_jobs.queue_clone(job_id, clone.as_args())
    except Exception:  # noqa: BLE001 — the broker is away
        logger.warning("clone %s: could not be queued", job_id)
        await import_jobs.fail(
            db, job_id, import_jobs.NOT_QUEUED, only_from=("waiting",)
        )
        await db.commit()
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=import_jobs.NOT_QUEUED[1],
        )
    job = await import_jobs.get_job(db, job_id)
    return ImportJobResponse(**import_jobs.view(job))
