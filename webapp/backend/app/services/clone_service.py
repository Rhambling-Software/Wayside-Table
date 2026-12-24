"""Start a new campaign from an existing one (#125, T1 to T12).

One server action built on the export and the import that already exist:

1. The request (``routers/campaign_setup.py``) checks who is asking and what
   they asked for, takes a place in the import limits (``import_jobs.open_job``)
   and queues ``clone_campaign`` (``app/tasks/import_jobs.py``) with
   :class:`CloneJob` as its arguments.
2. The worker builds the **setup flavour** of the source's export
   (``setup_archive``) into the job's pending upload, and then reads it
   exactly as it reads any import, in the same transaction, under the same
   lock and memory bound. The new campaign is made by ``import_campaign``, so
   whatever applies to an imported campaign (the caller owns it and is its GM;
   a hosted instance's "may this happen?" for creating one) applies to a clone.
3. Once the campaign exists, :func:`finish` does what a file cannot carry:
   copies the campaign's own content packs (only when the request carried the
   current affirmation), makes the invitations for "Invite the same people",
   and writes the two audit entries (T11). What it could not do is put on the
   job (:class:`CloneOutcome`), and the job reads "done" only then, so the
   person who started it is told (#1655).

**Nobody is added to the new campaign** (Q190 a). An invitation is an ordinary
invite link (``invite_service``), single use and labelled with the person's
name, expiring like any other; a GM of the old campaign gets one that makes
them a GM again when they accept it (``invited_role``).
"""

from __future__ import annotations

import logging
import uuid
from dataclasses import asdict, dataclass, field

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.campaign import Campaign, CampaignMember, MemberRole
from app.models.content_pack import ContentPack
from app.models.user import User
from app.models.notification import NotificationKind
from app.services import audit_service, invite_service, notification_service
from app.services.setup_archive import SetupOptions

logger = logging.getLogger(__name__)

#: How long an invitation made by a clone lasts: the invites page's default.
INVITE_DAYS = 7


@dataclass
class CloneJob:
    """What the worker is told. JSON-safe: it travels as a task argument."""

    source_id: str
    user_id: str
    name: str
    pages: list[str] = field(default_factory=list)
    maps: bool = False
    include_packs: bool = False
    include_safety: bool = False
    invite_same_people: bool = False

    def as_args(self) -> dict:
        return asdict(self)

    @classmethod
    def from_args(cls, raw: dict) -> "CloneJob":
        return cls(**raw)

    @property
    def lines_and_veils(self) -> bool:
        """Lines & veils belong to a table, not a world (T6): they travel with
        the people, not without."""
        return self.include_safety and self.invite_same_people

    def setup_options(self) -> SetupOptions:
        return SetupOptions(
            page_ids={uuid.UUID(p) for p in self.pages},
            maps=self.maps,
            include_safety=self.lines_and_veils,
            name=self.name,
        )


@dataclass
class CloneOutcome:
    """What a clone could not bring, for the person who started it (#1655).

    Filled in as :func:`finish` goes, so what it says holds wherever that
    stops: a thing asked for counts as missing until it has been done.
    """

    #: The names of the campaign's own packs that did not come.
    packs_left_out: list[str] = field(default_factory=list)
    invitations_failed: bool = False


async def campaign_packs(db: AsyncSession, campaign_id: uuid.UUID) -> list[ContentPack]:
    """The campaign's own packs that hold content (instance packs are every
    campaign's already)."""
    return list(
        (
            await db.execute(
                select(ContentPack)
                .where(
                    ContentPack.scope == "campaign",
                    ContentPack.campaign_id == campaign_id,
                    ContentPack.status == "active",
                )
                .order_by(ContentPack.name, ContentPack.id)
            )
        )
        .scalars()
        .all()
    )


async def copy_packs(
    db: AsyncSession,
    source_id: uuid.UUID,
    new_id: uuid.UUID,
    user_id: uuid.UUID,
    outcome: CloneOutcome | None = None,
) -> dict:
    """Copy the source's own content packs into the new campaign, as the person
    cloning (who affirmed them again in the request, T5). A pack is copied as
    its own export: a record the pack's licence does not let out is not in it,
    and is counted as left behind.

    One pack that cannot be copied leaves the others to come. Each is its own
    transaction (``import_pack`` commits), and a rollback expires every row the
    session holds, so the loop carries ids and names and loads the rows afresh
    for each pack (#1655).
    """
    from app.reference import export_service
    from app.reference import import_service as pack_import
    from app.reference.affirmation import AFFIRMATION_VERSION

    outcome = outcome if outcome is not None else CloneOutcome()
    packs = [(pack.id, pack.name) for pack in await campaign_packs(db, source_id)]
    outcome.packs_left_out = [name for _id, name in packs]
    copied, left_behind, failed = 0, 0, []
    for pack_id, name in packs:
        try:
            pack = await db.get_one(ContentPack, pack_id)
            user = await db.get_one(User, user_id)
            payload, manifest = await export_service.export_pack(db, pack)
            await pack_import.import_pack(
                db,
                data=payload,
                filename=export_service.export_filename(pack),
                url=None,
                scope="campaign",
                campaign_id=new_id,
                system_key=None,
                format_hint=None,
                default_visibility="gm",
                user=user,
                affirmed=True,
                affirmation_version=AFFIRMATION_VERSION,
            )
            await db.commit()
            copied += 1
            left_behind += len(manifest["withheld"])
            outcome.packs_left_out.remove(name)
        except Exception as exc:  # noqa: BLE001 — told to the person, and in the audit entry
            logger.warning("clone: could not copy a content pack: %s", exc)
            await db.rollback()
            failed.append(name)
    return {"copied": copied, "records_left_behind": left_behind, "failed": failed}


async def invite_same_people(
    db: AsyncSession, source_id: uuid.UUID, campaign: Campaign, creator: User
) -> list[dict]:
    """One ordinary invitation for each other member of the source, in the new
    campaign. Nobody is added: each invite is single use, labelled with the
    person's name, and a GM of the source is invited as a GM."""
    rows = (
        await db.execute(
            select(CampaignMember, User)
            .join(User, User.id == CampaignMember.user_id)
            .where(
                CampaignMember.campaign_id == source_id,
                CampaignMember.user_id != creator.id,
            )
            .order_by(CampaignMember.role, User.display_name, User.id)
        )
    ).all()
    made = []
    for member, person in rows:
        if person.is_system:
            continue
        role = "gm" if member.role == MemberRole.gm else "player"
        invite = await invite_service.create_invite(
            db,
            campaign,
            creator,
            expires_in_days=INVITE_DAYS,
            max_uses=1,
            label=person.effective_display_name,
            invited_role=role,
        )
        made.append({"id": str(invite.id), "label": invite.label, "role": role})
        # Q190: the person is sent the invitation, to accept like any other.
        # Nobody is added; the invite is the usual single-use link, redeemed
        # by whoever opens it (as every invite always has been). No campaign
        # id on the row: they are not members of the new campaign, and a row
        # about a campaign its reader is not in would read as unavailable.
        await notification_service.notify(
            db,
            kind=NotificationKind.campaign_invitation,
            subject_type="campaign_invite",
            subject_id=invite.id,
            recipients=[person.id],
            actor_id=creator.id,
        )
    return made


async def finish(
    job: CloneJob,
    new_id: uuid.UUID,
    db: AsyncSession,
    outcome: CloneOutcome | None = None,
) -> dict:
    """What happens once the new campaign exists. Best effort: the campaign is
    committed already, and what fails here is told to the person who asked
    (*outcome*, which the caller puts on the job), in the audit entry and in
    the log, never raised."""
    from app.services import setup_archive

    outcome = outcome if outcome is not None else CloneOutcome()
    outcome.invitations_failed = job.invite_same_people

    source_id = uuid.UUID(job.source_id)
    source = await db.get(Campaign, source_id)
    campaign = await db.get(Campaign, new_id)
    actor = await db.get(User, uuid.UUID(job.user_id))
    if campaign is None or actor is None:
        return {}
    # Read now: a rollback below expires every row, and the entries at the end
    # are written whatever came before them.
    source_name = source.name if source is not None else "a campaign"
    campaign_name, actor_id = campaign.name, actor.id

    packs: dict = {}
    if job.include_packs:
        packs = await copy_packs(db, source_id, new_id, actor_id, outcome)

    invitations: list[dict] = []
    if job.invite_same_people:
        try:
            campaign = await db.get_one(Campaign, new_id)
            actor = await db.get_one(User, actor_id)
            invitations = await invite_same_people(db, source_id, campaign, actor)
            await db.commit()
            outcome.invitations_failed = False
        except Exception:  # noqa: BLE001 — told to the person, and in the entry
            logger.exception("clone: could not make the invitations")
            await db.rollback()
            invitations = []

    # What the dialog left unticked is recorded here and not in the file (T12).
    offered = await setup_archive.live_page_ids(db, source_id)
    chosen = {uuid.UUID(p) for p in job.pages} & offered
    context = {
        "source_campaign_id": job.source_id,
        "new_campaign_id": str(new_id),
        "pages_copied": len(chosen),
        "pages_not_copied": len(offered) - len(chosen),
        "maps": job.maps,
        "lines_and_veils": job.lines_and_veils,
        "packs_requested": job.include_packs,
        "packs": packs,
        "invited": len(invitations),
        "invite_failed": outcome.invitations_failed,
    }
    await audit_service.log_event(
        db,
        event="campaign.setup.copied_out",
        description=f"Started a new campaign from this one: {campaign_name}",
        actor_id=actor_id,
        campaign_id=source_id,
        target_type="campaign",
        target_id=str(new_id),
        context=context,
    )
    await audit_service.log_event(
        db,
        event="campaign.setup.copied_from",
        description=f"Started from the setup of {source_name}",
        actor_id=actor_id,
        campaign_id=new_id,
        target_type="campaign",
        target_id=job.source_id,
        context=context,
    )
    await db.commit()
    return context
