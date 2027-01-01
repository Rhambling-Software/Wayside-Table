"""Public (unauthenticated) API routes for Wayside Table.

These endpoints require no session cookie.  Covers:
  - Public analytics via share token
  - The front door's identity and numbers (PUB-11, #728)
  - Privacy and licences: the administrator's words plus this server's own
    settings, read live (PUB-12, PUB-6, #728)
"""

import time
from dataclasses import dataclass
from datetime import date

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_db
from app.limiter import limiter
from app.models.campaign import Campaign
from app.models.session import Session, SessionStatus
from app.models.user import User
from app.services import analytics_service, settings_service

router = APIRouter()


# ── Reuse the analytics response shape ─────────────────────────────────────────


class PublicMemberAnalytics(BaseModel):
    user_id: str
    display_name: str
    role: str
    sessions_eligible: int
    sessions_attended: int
    attendance_rate: float | None
    vote_sessions_eligible: int
    vote_sessions_participated: int
    vote_participation_rate: float | None


class PublicAnalyticsResponse(BaseModel):
    campaign_name: str
    total_sessions: int
    proposed_sessions: int
    confirmed_sessions: int
    completed_sessions: int
    cancelled_sessions: int
    average_gap_days: float | None
    sessions_last_30_days: int
    # The drawn sentence reads over the last 12 months, not 30 days (D89,
    # owner, 2026-09-22, #728) — added beside the 30-day figure rather than
    # replacing it, since the authenticated campaign analytics page
    # (`GET /campaigns/{id}/analytics`) still shows that one.
    sessions_last_12_months: int
    members: list[PublicMemberAnalytics]


@router.get("/analytics/{share_token}", response_model=PublicAnalyticsResponse)
@limiter.limit("30/minute")
async def get_public_analytics(
    request: Request,
    share_token: str,
    db: AsyncSession = Depends(get_db, scope="function"),
) -> PublicAnalyticsResponse:
    """Return analytics for a campaign identified by its public share token.

    No authentication required.  Returns 404 (not 403) if the token is invalid
    or has been revoked, so as not to leak which tokens exist.
    """
    result = await db.execute(
        select(Campaign).where(
            Campaign.analytics_share_token == share_token,
            # Unauthenticated, so the dependency gate in app/auth/dependencies
            # never runs for this route — a trashed campaign has to be excluded
            # here or its analytics stay world-readable through an old link for
            # the whole grace period (#405).
            Campaign.deleted_at.is_(None),
        )
    )
    campaign = result.scalar_one_or_none()
    if campaign is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Wayside Table can't find that analytics link. Ask the GM for a new one.",
        )

    data = await analytics_service.get_campaign_analytics(db, campaign.id)
    return PublicAnalyticsResponse(
        campaign_name=campaign.name,
        total_sessions=data.total_sessions,
        proposed_sessions=data.proposed_sessions,
        confirmed_sessions=data.confirmed_sessions,
        completed_sessions=data.completed_sessions,
        cancelled_sessions=data.cancelled_sessions,
        average_gap_days=data.average_gap_days,
        sessions_last_30_days=data.sessions_last_30_days,
        sessions_last_12_months=data.sessions_last_12_months,
        members=[
            PublicMemberAnalytics(
                user_id=str(m.user_id),
                display_name=m.display_name,
                role=m.role,
                sessions_eligible=m.sessions_eligible,
                sessions_attended=m.sessions_attended,
                attendance_rate=m.attendance_rate,
                vote_sessions_eligible=m.vote_sessions_eligible,
                vote_sessions_participated=m.vote_sessions_participated,
                vote_participation_rate=m.vote_participation_rate,
            )
            for m in data.members
        ],
    )


# ── PUB-11: the front door ──────────────────────────────────────────────────────


class SiteNumbersResponse(BaseModel):
    campaigns_running: int
    sessions_played: int
    running_since: date | None


class PublicSiteResponse(BaseModel):
    server_name: str | None
    operator_name: str | None
    contact_email: str | None
    contact_url: str | None
    blurb: str | None
    numbers: SiteNumbersResponse | None


@dataclass(frozen=True)
class _SiteNumbers:
    campaigns_running: int
    sessions_played: int
    running_since: date | None


# Counted at most once a minute (D62's numbers, IS-385). An unauthenticated
# endpoint that runs three aggregates per hit is a small denial-of-service
# surface, and nobody watches these tick — a stale minute costs nothing.
_SITE_NUMBERS_TTL_SECONDS = 60.0
_site_numbers_cache: _SiteNumbers | None = None
_site_numbers_cache_at: float = 0.0


def reset_site_numbers_cache() -> None:
    """Forget the cached front-door numbers. For tests, and for nothing else.

    Module-level precisely so production does not re-run the aggregates on
    every hit; the suite resets it around every test (``tests/conftest.py``),
    the same pattern as ``app.providers.asr.reset_capability_cache``.
    """
    global _site_numbers_cache, _site_numbers_cache_at
    _site_numbers_cache = None
    _site_numbers_cache_at = 0.0


async def _get_site_numbers(db: AsyncSession) -> _SiteNumbers:
    global _site_numbers_cache, _site_numbers_cache_at
    now = time.monotonic()
    if (
        _site_numbers_cache is not None
        and (now - _site_numbers_cache_at) < _SITE_NUMBERS_TTL_SECONDS
    ):
        return _site_numbers_cache

    campaigns_running = (
        await db.scalar(
            select(func.count())
            .select_from(Campaign)
            .where(Campaign.deleted_at.is_(None), Campaign.is_archived.is_(False))
        )
    ) or 0
    sessions_played = (
        await db.scalar(
            select(func.count())
            .select_from(Session)
            .join(Campaign, Campaign.id == Session.campaign_id)
            .where(
                Session.status == SessionStatus.completed,
                Campaign.deleted_at.is_(None),
            )
        )
    ) or 0
    # The first account is created at the first sign-in, which is the closest
    # thing the database holds to when this server started.
    earliest_account = await db.scalar(select(func.min(User.created_at)))
    running_since = earliest_account.date() if earliest_account else None

    numbers = _SiteNumbers(
        campaigns_running=campaigns_running,
        sessions_played=sessions_played,
        running_since=running_since,
    )
    _site_numbers_cache = numbers
    _site_numbers_cache_at = now
    return numbers


@router.get("/site", response_model=PublicSiteResponse)
@limiter.limit("30/minute")
async def get_public_site(
    request: Request,
    db: AsyncSession = Depends(get_db, scope="function"),
) -> PublicSiteResponse:
    """The front door: who runs this server, and a few of its own numbers.

    Unauthenticated by design (D62) — this is what a stranger meets before an
    account exists. Every string is ``null`` rather than ``""`` when unset, so
    the page can draw "not said how to reach them yet" off the null
    (IS-388). ``numbers`` is entirely absent, not zeros, when the
    administrator has turned it off (IS-385, "the numbers turned off") — a
    server too new to have played anything still reports zeros with
    ``running_since`` possibly ``null``, and leaves the wording that says so
    to the page.
    """
    about = await settings_service.get_site_about(db)
    numbers = None
    if about.show_numbers:
        computed = await _get_site_numbers(db)
        numbers = SiteNumbersResponse(
            campaigns_running=computed.campaigns_running,
            sessions_played=computed.sessions_played,
            running_since=computed.running_since,
        )
    return PublicSiteResponse(
        server_name=about.server_name or None,
        operator_name=about.operator_name or None,
        contact_email=about.contact_email or None,
        contact_url=about.contact_url or None,
        blurb=about.blurb or None,
        numbers=numbers,
    )


# ── PUB-12 / PUB-6: privacy and licences ────────────────────────────────────────


class RetentionResponse(BaseModel):
    audio_mode: str
    audio_days: int
    transcript_mode: str
    transcript_months: int
    # The absolute cap above the default (D24). Here because PUB-12 prints the
    # drawing's "A GM can keep less than this. Nobody can keep more." and that
    # sentence is true only where the cap *is* the default — on an instance
    # with no cap a campaign can keep audio for good whatever the default says.
    # Printing the guarantee unconditionally would put a promise this server
    # does not enforce on the one page whose whole purpose is not to drift from
    # what the server does, which is the failure `IS-387` exists to prevent. No
    # more sensitive than the default beside it: it is the longest anyone here
    # can keep a reader's voice, which is the reader's business.
    max_audio_mode: str = settings_service.AUDIO_RETENTION_RETAIN_INDEFINITELY
    max_audio_days: int | None = None
    max_transcript_mode: str = settings_service.TRANSCRIPT_RETENTION_RETAIN_INDEFINITELY
    max_transcript_months: int | None = None


class PublicNoticeContact(BaseModel):
    name: str
    email: str
    url: str
    postal_address: str
    instructions: str


class PublicPoliciesResponse(BaseModel):
    operator_name: str | None
    contact_email: str | None
    contact_url: str | None
    privacy_words: str | None
    privacy_url: str | None
    """This server's own full privacy policy, when it has one (#1871)."""
    retention: RetentionResponse
    notice_contact: PublicNoticeContact | None


@router.get("/policies", response_model=PublicPoliciesResponse)
@limiter.limit("30/minute")
async def get_public_policies(
    request: Request,
    db: AsyncSession = Depends(get_db, scope="function"),
) -> PublicPoliciesResponse:
    """Privacy and licences: the administrator's own words, plus what this
    server actually does.

    Unauthenticated (D63) — the privacy policy and who to contact have to be
    readable before signing in. ``retention`` is
    ``settings_service.get_retention_defaults`` verbatim, read live rather
    than typed onto the page: the whole point of IS-387 is that this cannot
    lie the day the settings change. ``notice_contact`` is ``null`` until an
    operator has published one (IS-388); the page falls back to the
    operator's own address in that case, not this endpoint, because the
    licences page (PUB-6) and the privacy page (PUB-12) word that fallback
    differently.
    """
    about = await settings_service.get_site_about(db)
    retention = await settings_service.get_retention_defaults(db)
    contact = await settings_service.get_content_notice_contact(db)
    return PublicPoliciesResponse(
        operator_name=about.operator_name or None,
        contact_email=about.contact_email or None,
        contact_url=about.contact_url or None,
        privacy_words=about.privacy_words or None,
        privacy_url=about.privacy_url or None,
        retention=RetentionResponse(
            audio_mode=retention.audio_mode,
            audio_days=retention.audio_days,
            transcript_mode=retention.transcript_mode,
            transcript_months=retention.transcript_months,
            max_audio_mode=retention.max_audio_mode,
            max_audio_days=retention.max_audio_days,
            max_transcript_mode=retention.max_transcript_mode,
            max_transcript_months=retention.max_transcript_months,
        ),
        notice_contact=(
            PublicNoticeContact(**contact.as_dict()) if contact.is_set else None
        ),
    )
