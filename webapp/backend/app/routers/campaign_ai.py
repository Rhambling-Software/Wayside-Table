"""A campaign's own AI provider settings, and testing them.

Part of what was one file, ``campaigns.py`` (#1669). Mounted under
``/api/campaigns`` with the others.
"""

from datetime import datetime
import uuid

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from sqlalchemy import exists, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.dependencies import get_current_user, require_gm, require_gm_or_owner
from app.database import get_db
from app.limiter import limiter
from app.models.campaign import Campaign
from app.models.room_recording import RoomRecordingPart
from app.models.session import Session
from app.models.user import User
from app.services import ai_switch
from app.services.session_label import display_title


router = APIRouter()


# ── Per-campaign AI providers (bring your own) ────────────────────────────────
#
# One instance, several groups, each able to bring their own API key and pay
# their own transcription and summarisation bill (#128). These endpoints manage
# one campaign's overrides; the *resolution* of campaign-vs-instance lives in
# ``settings_service``, once per side, and nothing here re-implements it.
#
# Three things are load-bearing about this surface and easy to get wrong:
#
# 1. **The admin still holds the switch.** When ``allow_campaign_ai_overrides``
#    is off, every route below but the read refuses with 403 (the read says so
#    in ``overrides_allowed``, #777). A GM cannot make this instance call an
#    arbitrary host because they found the URL of an endpoint.
# 2. **A key goes in and never comes out.** The response carries
#    ``*_api_key_set`` booleans and no ciphertext, no plaintext, no prefix, no
#    length. Blank on write preserves what is stored; clearing is an explicit
#    flag, because "I did not retype my key" and "delete my key" must not be
#    the same request.
# 3. **URLs go through the same SSRF policy as the instance's**, with the same
#    internal-host allowance. That guard is the reason this feature can be
#    handed to a non-admin at all.


class CampaignAiSettingsRequest(BaseModel):
    """A whole-form PUT of one campaign's AI overrides.

    The endpoint URLs, models, providers and window are **replaced** by what is
    sent — deliberately unlike the admin bot-settings endpoint, where blank
    means "preserve". Here the endpoint URL *is* the on/off switch for its
    side, so blank has to mean "go back to the instance default" or a GM could
    turn an override on and never off.

    The two keys are the exception, and keep the familiar convention: blank
    preserves, and ``clear_llm_key`` / ``clear_asr_key`` delete. A form that
    cannot show you your key cannot ask you to retype it on every save.
    """

    llm_endpoint_url: str = ""
    llm_api_key: str = ""
    clear_llm_key: bool = False
    llm_model: str = ""
    #: "" means sniff it from the URL, exactly as an unset instance provider does.
    llm_provider: str = ""
    #: None or 0 resolves through the same known-model table the instance uses.
    llm_context_tokens: int | None = None

    asr_endpoint_url: str = ""
    asr_api_key: str = ""
    clear_asr_key: bool = False
    asr_provider: str = ""
    asr_model: str = ""


class CampaignAiSettingsResponse(BaseModel):
    """What a GM may see. Never a key, in any form."""

    llm_endpoint_url: str
    llm_api_key_set: bool
    llm_model: str
    llm_provider: str
    llm_provider_choices: list[str]
    llm_context_tokens: int | None
    #: True when this side has no override and the instance's LLM is in use.
    #: The UI says so per side, because "my own LLM, the instance's Whisper" is
    #: an ordinary configuration and a single "using defaults" flag would lie
    #: about half of it.
    llm_using_instance_default: bool

    asr_endpoint_url: str
    asr_api_key_set: bool
    asr_provider: str
    asr_provider_choices: list[str]
    asr_model: str
    asr_using_instance_default: bool

    updated_at: datetime | None

    #: Whether this instance currently allows per-campaign AI overrides.
    #: False here does not mean "nothing is stored" — see #777: a campaign can
    #: have overrides from when the switch was on, and this field is how the
    #: GM's page tells "never set up" apart from "set up, then switched off".
    overrides_allowed: bool


async def _require_campaign_ai_overrides_enabled(db: AsyncSession) -> None:
    """403 unless an admin has turned the feature on for this instance.

    403 rather than 404: the route exists, and telling a GM it does not would
    send them looking for a bug instead of an admin. The detail names what has
    to happen and who has to do it.
    """
    from app.services import settings_service

    if not await settings_service.get_allow_campaign_ai_overrides(db):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=(
                "Per-campaign AI providers are turned off on this instance. An "
                "admin must enable them in Admin → AI models."
            ),
        )


def _campaign_ai_response(row, overrides_allowed: bool) -> CampaignAiSettingsResponse:
    """Build the masked response from a row (or ``None`` for "nothing set")."""
    from app.providers.registry import ASR_PROVIDERS, LLM_PROVIDERS

    llm_url = (getattr(row, "llm_endpoint_url", "") or "") if row else ""
    asr_url = (getattr(row, "asr_endpoint_url", "") or "") if row else ""
    return CampaignAiSettingsResponse(
        llm_endpoint_url=llm_url,
        # The only thing ever said about a key.
        llm_api_key_set=bool(row and (row.llm_api_key or "")),
        llm_model=(getattr(row, "llm_model", "") or "") if row else "",
        llm_provider=(getattr(row, "llm_provider", "") or "") if row else "",
        llm_provider_choices=sorted(LLM_PROVIDERS),
        llm_context_tokens=getattr(row, "llm_context_tokens", None) if row else None,
        llm_using_instance_default=not llm_url.strip(),
        asr_endpoint_url=asr_url,
        asr_api_key_set=bool(row and (row.asr_api_key or "")),
        asr_provider=(getattr(row, "asr_provider", "") or "") if row else "",
        asr_provider_choices=sorted(ASR_PROVIDERS),
        asr_model=(getattr(row, "asr_model", "") or "") if row else "",
        asr_using_instance_default=not asr_url.strip(),
        updated_at=getattr(row, "updated_at", None) if row else None,
        overrides_allowed=overrides_allowed,
    )


def _validated_ai_provider(submitted: str, known: dict, label: str) -> str:
    """Return a provider name from the registry, or "" for "detect from URL".

    Rejected here rather than stored, for the reason the admin endpoint gives:
    ``resolve_llm_provider`` raises on an unknown name at generation time, so a
    typo in a settings form would become every summary failing hours later with
    no obvious cause.
    """
    choice = (submitted or "").strip().lower()
    if not choice:
        return ""
    if choice not in known:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=(
                f"Wayside Table doesn't know the {label} provider “{choice}”. Choose one of: {', '.join(sorted(known))}, or leave it blank to detect it from the endpoint URL."
            ),
        )
    return choice


def _validated_ai_url(raw: str, field: str) -> str:
    """Normalise a GM-supplied AI endpoint through the instance's URL policy.

    The same function, the same allowed internal hosts and the same
    private-range rule the admin's own endpoints go through. This is the SSRF
    guard, and it is what makes handing this form to a non-admin defensible:
    without it, "endpoint URL" is a free request to any address the container
    can route to.
    """
    from app.services import settings_service
    from app.services.url_policy_service import normalize_service_url

    value = (raw or "").strip()
    if not value:
        return ""
    try:
        return normalize_service_url(
            value,
            allowed_internal_hosts=settings_service.allowed_ai_internal_hosts(),
            allow_private_ip_targets=settings_service.settings.allow_private_service_urls,
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"{field}: {exc}",
        )


class AiFeatures(BaseModel):
    on: bool


class AiFeaturesState(AiFeatures):
    #: Whether the campaign has recordings or transcripts. How long they are
    #: kept stays on the settings page while AI features are off.
    recordings: bool


@router.get("/{campaign_id}/ai-features", response_model=AiFeaturesState)
async def read_ai_features(
    campaign: Campaign = Depends(require_gm_or_owner),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> AiFeaturesState:
    recorded = or_(
        Session.transcript.is_not(None),
        Session.audio_processing_status.is_not(None),
        exists().where(RoomRecordingPart.session_id == Session.id),
    )
    found = await db.scalar(
        select(exists().where(Session.campaign_id == campaign.id, recorded))
    )
    return AiFeaturesState(on=campaign.ai_enabled, recordings=bool(found))


@router.put("/{campaign_id}/ai-features", response_model=AiFeatures)
async def turn_ai_features(
    data: AiFeatures,
    campaign: Campaign = Depends(require_gm_or_owner),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> AiFeatures | JSONResponse:
    """Turn the campaign's AI features on or off (GM or owner, #1857), and tell
    every other member. While they are off, nothing from the campaign goes to
    any AI, and nobody can record.

    409 to turn them off while a session is being recorded, with that session as
    ``session``: its GM stops the recording first.
    """
    if not data.on and campaign.ai_enabled:
        session = await ai_switch.being_recorded(db, campaign)
        if session is not None:
            name = display_title(session)
            return JSONResponse(
                status_code=status.HTTP_409_CONFLICT,
                content={
                    "detail": f"{name} is being recorded. Stop the recording "
                    "first, then turn off AI features.",
                    "session": {"id": str(session.id), "name": name},
                },
            )
    await ai_switch.turn(db, campaign, data.on, actor_id=current_user.id)
    return AiFeatures(on=data.on)


@router.get("/{campaign_id}/ai-settings", response_model=CampaignAiSettingsResponse)
async def get_campaign_ai_settings(
    campaign_id: uuid.UUID,
    _: User = Depends(require_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> CampaignAiSettingsResponse:
    """Return this campaign's AI provider overrides (GM only, #128).

    A campaign that has never set any gets the same shape with everything blank
    and both ``*_using_instance_default`` true, rather than a 404 — "no
    overrides" is a state, not a missing resource, and the form has to render
    either way.

    Unlike the write endpoints, this one answers even while the instance
    switch is off (#777, by owner decision): a GM who set up per-campaign AI
    before an admin turned the feature off still needs to see what is stored,
    and the page needs ``overrides_allowed`` to tell "never set up" apart from
    "set up, then switched off" — a distinction the response shape (blank
    fields either way) cannot make on its own. The response never contains a
    key, so there is nothing here a switched-off instance needed to hide.
    """
    from app.services import campaign_ai_service, settings_service

    overrides_allowed = await settings_service.get_allow_campaign_ai_overrides(db)
    row = await campaign_ai_service.get_row(db, campaign_id)
    return _campaign_ai_response(row, overrides_allowed)


@router.put("/{campaign_id}/ai-settings", response_model=CampaignAiSettingsResponse)
async def set_campaign_ai_settings(
    campaign_id: uuid.UUID,
    data: CampaignAiSettingsRequest,
    current_user: User = Depends(require_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> CampaignAiSettingsResponse:
    """Replace this campaign's AI provider overrides (GM only, #128).

    Both sides are written every time, independently: clearing the LLM endpoint
    returns *that* side to the instance default and leaves the ASR side alone.
    Keys are encrypted before they reach the row and are never logged — the
    audit entry records that the settings changed, not what they changed to.
    """
    await _require_campaign_ai_overrides_enabled(db)

    from app.services import audit_service, campaign_ai_service
    from app.services.url_policy_service import same_service_address
    from app.providers.registry import ASR_PROVIDERS, LLM_PROVIDERS

    llm_url = _validated_ai_url(data.llm_endpoint_url, "LLM endpoint URL")
    asr_url = _validated_ai_url(data.asr_endpoint_url, "Transcription endpoint URL")
    llm_provider = _validated_ai_provider(data.llm_provider, LLM_PROVIDERS, "LLM")
    asr_provider = _validated_ai_provider(data.asr_provider, ASR_PROVIDERS, "ASR")
    asr_model = (data.asr_model or "").strip()

    # The same 400 an admin gets for the same mistake, from the same rule
    # (#128). Caught at save time rather than at transcription time: the
    # alternative is a form that saves happily and a session, recorded hours
    # later, that fails in a worker nobody is watching — by which point the
    # recording exists and the evening is over. Imported from the admin router
    # rather than restated, because two copies of "which model does this
    # gateway serve" is how they stop agreeing.
    from app.routers.users import _reject_unusable_asr_model

    _reject_unusable_asr_model(asr_url, asr_provider, asr_model)

    existing = await campaign_ai_service.get_row(db, campaign_id)

    def _resolve_key(side: str, submitted: str, clear: bool, url: str) -> str | None:
        """Blank preserves, ``clear`` deletes, anything else replaces.

        A blank key is only preserved while the address is the one it was
        entered for: a key belongs to its provider.
        """
        if clear:
            return None
        if submitted:
            return campaign_ai_service.encode_api_key(submitted)
        stored_url = getattr(existing, f"{side}_endpoint_url", None)
        if not same_service_address(url, stored_url):
            return None
        return getattr(existing, f"{side}_api_key", None)

    row = await campaign_ai_service.upsert_row(
        db,
        campaign_id,
        updated_by_id=current_user.id,
        values={
            "llm_endpoint_url": llm_url or None,
            "llm_api_key": _resolve_key(
                "llm", data.llm_api_key, data.clear_llm_key, llm_url
            ),
            "llm_model": (data.llm_model or "").strip() or None,
            "llm_provider": llm_provider or None,
            # 0 and None both mean "resolve it from the model", which is what
            # the instance setting means too — see resolve_context_tokens.
            "llm_context_tokens": (
                max(0, int(data.llm_context_tokens))
                if data.llm_context_tokens
                else None
            ),
            "asr_endpoint_url": asr_url or None,
            "asr_api_key": _resolve_key(
                "asr", data.asr_api_key, data.clear_asr_key, asr_url
            ),
            "asr_provider": asr_provider or None,
            "asr_model": asr_model or None,
        },
    )

    # No endpoint, no provider, no key — nothing here is a value worth leaking
    # into an audit trail that admins can read across campaigns.
    await audit_service.log_event(
        db,
        event="campaign.ai_settings.updated",
        description="Campaign AI provider settings updated",
        actor_id=current_user.id,
        campaign_id=campaign_id,
    )
    await db.commit()
    # Always True here: the guard above already raised if it were not.
    return _campaign_ai_response(row, overrides_allowed=True)


@router.delete("/{campaign_id}/ai-settings", status_code=status.HTTP_204_NO_CONTENT)
async def delete_campaign_ai_settings(
    campaign_id: uuid.UUID,
    current_user: User = Depends(require_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> Response:
    """Remove this campaign's overrides entirely, both sides (GM only, #128).

    Distinct from clearing the fields one at a time: this deletes the row, so
    the stored keys go with it. That is the action a GM wants when they are
    leaving a provider, and it is idempotent — deleting nothing succeeds.
    """
    await _require_campaign_ai_overrides_enabled(db)

    from app.services import audit_service, campaign_ai_service

    existed = await campaign_ai_service.delete_row(db, campaign_id)
    if existed:
        await audit_service.log_event(
            db,
            event="campaign.ai_settings.deleted",
            description="Campaign AI provider settings removed",
            actor_id=current_user.id,
            campaign_id=campaign_id,
        )
        await db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


async def _require_campaign_side_override(db: AsyncSession, campaign_id, side: str):
    """400 unless this campaign actually overrides *side*.

    The Test buttons probe the campaign's **own** endpoint and only ever that.
    Falling back to the instance's would put its reachability, its latency and —
    through a transport error string — its URL in front of a non-admin who has
    no business with any of it. It would also make the button mean two
    different things depending on state, which is the worst property a
    diagnostic can have.
    """
    from app.services import campaign_ai_service

    row = await campaign_ai_service.get_row(db, campaign_id)
    if row is None or not (getattr(row, f"{side}_endpoint_url", "") or "").strip():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=(
                "This campaign has no endpoint of its own, and it uses the "
                "instance default. An admin can test the endpoint in Admin → AI models."
            ),
        )
    return row


@router.post("/{campaign_id}/ai-settings/test-llm", response_model=dict)
@limiter.limit("10/minute")
async def test_campaign_llm(
    request: Request,
    campaign_id: uuid.UUID,
    _: User = Depends(require_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> dict:
    """Probe this campaign's own LLM endpoint (GM only, #128).

    The same probe the admin button makes — ``ask_service.test_llm`` against
    a resolved config, through the real adapter and the real concurrency slot —
    so it reports on the request generation would actually make. Capability
    gaps come back on the failure path too, because a wrongly-guessed provider
    is a plausible reason for the failure and hiding the gaps would hide the
    likeliest explanation (#358).
    """
    await _require_campaign_ai_overrides_enabled(db)
    await _require_campaign_side_override(db, campaign_id, "llm")

    import time

    from app.services import settings_service
    from app.services.ask_service import test_llm
    from app.services.capability_service import describe_llm

    llm = await settings_service.get_llm_config(db, campaign_id=campaign_id)
    if llm is None:
        return {
            "ok": False,
            "error": "Wayside Table refused this campaign's LLM endpoint. Check the URL.",
            "gaps": [],
        }

    declared = await describe_llm(db, campaign_id=campaign_id)
    capabilities = {
        "provider": declared.get("provider"),
        "provider_pinned": declared.get("provider_pinned"),
        "gaps": declared.get("gaps", []),
    }

    start = time.monotonic()
    try:
        response = await test_llm(llm)
        return {
            "ok": True,
            "response": (response or "").strip()[:200],
            "elapsed_ms": int((time.monotonic() - start) * 1000),
            **capabilities,
        }
    except Exception as exc:
        return {"ok": False, "error": str(exc)[:300], **capabilities}


@router.post("/{campaign_id}/ai-settings/test-asr", response_model=dict)
@limiter.limit("10/minute")
async def test_campaign_asr(
    request: Request,
    campaign_id: uuid.UUID,
    _: User = Depends(require_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> dict:
    """Probe this campaign's own transcription endpoint (GM only, #128).

    One second of silence through the configured adapter — the same
    ``ai_probe_service.probe_asr`` the admin button uses, so the two cannot
    drift into testing different things.
    """
    await _require_campaign_ai_overrides_enabled(db)
    await _require_campaign_side_override(db, campaign_id, "asr")

    from app.services import settings_service
    from app.services.ai_probe_service import probe_asr
    from app.services.capability_service import describe_asr

    whisper = await settings_service.get_whisper_config(db, campaign_id=campaign_id)
    if whisper is None:
        return {
            "ok": False,
            "error": (
                "This campaign's transcription endpoint was rejected — check "
                "the URL."
            ),
            "gaps": [],
        }

    declared = await describe_asr(db, campaign_id=campaign_id)
    capabilities = {
        "provider": declared.get("provider"),
        "gaps": declared.get("gaps", []),
    }
    return {**await probe_asr(whisper), **capabilities}
