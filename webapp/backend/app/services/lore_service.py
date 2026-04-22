"""Campaign lore entry business logic."""

import uuid
from datetime import datetime, timezone

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.campaign import Campaign
from app.models.lore_entry import LoreEntry, LoreType
from app.models.session import Session

_MAX_CONTEXT_LORE_ENTRIES = 40
_MAX_CONTEXT_BODY_CHARS = 1200
_MAX_TRANSCRIPT_CHARS = 16000


def _truncate(value: str | None, limit: int) -> str:
    text = (value or "").strip()
    if len(text) <= limit:
        return text
    return text[: limit - 1].rstrip() + "…"


def _normalise_key(value: str) -> str:
    return " ".join(value.lower().split())


def _coerce_uuid(value: str | None) -> uuid.UUID | None:
    if not value:
        return None
    try:
        return uuid.UUID(str(value))
    except ValueError:
        return None


def _validate_lore_type(value: str) -> LoreType:
    try:
        return LoreType(value)
    except ValueError as exc:
        raise ValueError(
            f"Invalid entry_type '{value}'. Must be one of: {[t.value for t in LoreType]}"
        ) from exc


async def list_lore_entries(
    db: AsyncSession,
    campaign_id: uuid.UUID,
    search: str | None = None,
) -> list[LoreEntry]:
    """Return approved (non-proposed) lore entries for a campaign, ordered by type then title.

    When *search* is provided, only entries whose title or body contain the term
    (case-insensitive) are returned.
    """
    from sqlalchemy import or_

    q = (
        select(LoreEntry)
        .where(
            LoreEntry.campaign_id == campaign_id,
            LoreEntry.proposed_by_bot == False,  # noqa: E712
        )
    )
    if search:
        term = f"%{search}%"
        q = q.where(or_(LoreEntry.title.ilike(term), LoreEntry.body.ilike(term)))
    q = q.order_by(LoreEntry.entry_type, LoreEntry.title)
    result = await db.execute(q)
    return list(result.scalars().all())


async def list_bot_proposals(db: AsyncSession, campaign_id: uuid.UUID) -> list[LoreEntry]:
    """Return pending bot-proposed lore entries for a campaign (GM view only)."""
    result = await db.execute(
        select(LoreEntry)
        .where(
            LoreEntry.campaign_id == campaign_id,
            LoreEntry.proposed_by_bot == True,  # noqa: E712
        )
        .order_by(LoreEntry.bot_proposed_at, LoreEntry.title)
    )
    return list(result.scalars().all())


async def create_lore_entry(
    db: AsyncSession,
    campaign_id: uuid.UUID,
    creator_id: uuid.UUID,
    entry_type: LoreType,
    title: str,
    body: str,
    linked_session_id: uuid.UUID | None,
) -> LoreEntry:
    entry = LoreEntry(
        campaign_id=campaign_id,
        created_by=creator_id,
        entry_type=entry_type,
        title=title,
        body=body,
        linked_session_id=linked_session_id,
    )
    db.add(entry)
    await db.commit()
    await db.refresh(entry)
    return entry


async def create_bot_lore_proposals(
    db: AsyncSession,
    campaign_id: uuid.UUID,
    session_id: uuid.UUID,
    proposals: list[dict],
) -> list[LoreEntry]:
    """Create lore entries proposed by the bot (pending GM approval)."""
    now = datetime.now(timezone.utc)
    await db.execute(
        delete(LoreEntry).where(
            LoreEntry.campaign_id == campaign_id,
            LoreEntry.linked_session_id == session_id,
            LoreEntry.proposed_by_bot == True,  # noqa: E712
        )
    )
    entries = []
    for p in proposals:
        entry = LoreEntry(
            campaign_id=campaign_id,
            entry_type=LoreType(p["entry_type"]),
            title=p["title"],
            body=p["body"],
            linked_session_id=p.get("linked_session_id") or session_id,
            proposed_for_entry_id=p.get("proposed_for_entry_id"),
            proposed_by_bot=True,
            bot_proposed_at=now,
        )
        db.add(entry)
        entries.append(entry)
    await db.commit()
    for e in entries:
        await db.refresh(e)
    return entries


async def approve_lore_proposal(db: AsyncSession, entry: LoreEntry) -> LoreEntry:
    """Approve a bot proposal, either creating a new entry or updating an existing one."""
    if entry.proposed_for_entry_id:
        target = await db.get(LoreEntry, entry.proposed_for_entry_id)
        if target and target.campaign_id == entry.campaign_id:
            updated = await update_lore_entry(
                db,
                target,
                {
                    "entry_type": entry.entry_type,
                    "title": entry.title,
                    "body": entry.body,
                    "linked_session_id": entry.linked_session_id,
                },
                editor_id=None,
            )
            await db.delete(entry)
            await db.commit()
            await db.refresh(updated)
            return updated
    entry.proposed_by_bot = False
    entry.bot_proposed_at = None
    entry.proposed_for_entry_id = None
    await db.commit()
    await db.refresh(entry)
    return entry


async def list_lore_versions(
    db: AsyncSession, entry_id: uuid.UUID
) -> list:
    """Return version snapshots for a lore entry, newest first."""
    from app.models.lore_entry_version import LoreEntryVersion
    result = await db.execute(
        select(LoreEntryVersion)
        .where(LoreEntryVersion.lore_entry_id == entry_id)
        .order_by(LoreEntryVersion.created_at.desc())
    )
    return list(result.scalars().all())


async def update_lore_entry(
    db: AsyncSession,
    entry: LoreEntry,
    updates: dict,
    editor_id: uuid.UUID | None = None,
) -> LoreEntry:
    """Snapshot current content, then apply a partial update.

    A version is written whenever body, title, or entry_type changes.
    Only keys present in `updates` are written.
    """
    from app.models.lore_entry_version import LoreEntryVersion

    snapshot_fields = {"body", "title", "entry_type"}
    if any(k in updates for k in snapshot_fields):
        entry_type_str = (
            entry.entry_type.value
            if hasattr(entry.entry_type, "value")
            else str(entry.entry_type)
        )
        db.add(LoreEntryVersion(
            lore_entry_id=entry.id,
            entry_type=entry_type_str,
            title=entry.title,
            body=entry.body,
            edited_by=editor_id,
        ))

    for key, value in updates.items():
        setattr(entry, key, value)
    await db.commit()
    await db.refresh(entry)
    return entry


async def delete_lore_entry(db: AsyncSession, entry: LoreEntry) -> None:
    await db.delete(entry)
    await db.commit()


async def generate_session_lore_proposals(
    db: AsyncSession,
    session: Session,
) -> dict:
    """Generate reviewable lore proposals from a session transcript and/or summary."""
    from app.services import audio_service, settings_service

    if not (session.summary or session.transcript):
        raise ValueError("This session does not have a summary or transcript to analyse yet.")

    llm_cfg = await settings_service.get_llm_config(db)
    if llm_cfg is None:
        raise RuntimeError("LLM endpoint not configured. Set it in Admin → Bot Settings.")

    campaign = await db.get(Campaign, session.campaign_id)
    if campaign is None:
        raise ValueError("Campaign not found for this session.")

    approved_entries = await list_lore_entries(db, session.campaign_id)
    approved_by_id = {entry.id: entry for entry in approved_entries}
    approved_lines = []
    for entry in approved_entries[:_MAX_CONTEXT_LORE_ENTRIES]:
        approved_lines.append(
            "\n".join(
                [
                    f"ID: {entry.id}",
                    f"Type: {entry.entry_type.value}",
                    f"Title: {entry.title}",
                    f"Body: {_truncate(entry.body, _MAX_CONTEXT_BODY_CHARS)}",
                ]
            )
        )

    prompt_parts = [
        f"Campaign: {campaign.name}",
        f"Game system: {campaign.game_system or 'Unknown'}",
        f"Session ID: {session.id}",
        f"Session title: {session.title or 'Untitled Session'}",
        f"Session status: {session.status.value if hasattr(session.status, 'value') else session.status}",
    ]
    if session.confirmed_time:
        prompt_parts.append(f"Confirmed time: {session.confirmed_time.isoformat()}")
    if session.summary:
        prompt_parts.append(f"Session summary:\n{session.summary.strip()}")
    if session.transcript:
        prompt_parts.append(
            "Session transcript:\n"
            + _truncate(session.transcript, _MAX_TRANSCRIPT_CHARS)
        )
    prompt_parts.append(
        "Approved lore entries:\n"
        + ("\n\n".join(approved_lines) if approved_lines else "(none yet)")
    )
    prompt_parts.append(
        "Return JSON only. Use existing IDs for updates when the session materially changes an "
        "existing NPC, faction, item, location, or event. Use null for proposed_for_entry_id for "
        "genuinely new lore. Do not emit duplicate proposals for unchanged lore."
    )

    raw = await audio_service.generate_structured_text(
        "\n\n".join(prompt_parts),
        llm_cfg.endpoint_url,
        llm_cfg.api_key,
        llm_cfg.model,
        max_tokens=4096,
    )
    payload = audio_service.extract_json_object(raw)
    items = payload.get("proposals")
    if items is None:
        raise ValueError("LLM response did not include a 'proposals' array.")
    if not isinstance(items, list):
        raise ValueError("LLM response 'proposals' must be an array.")

    valid_proposals: list[dict] = []
    seen_keys: set[tuple[str | uuid.UUID | None, str, str]] = set()
    skipped_existing = 0

    for item in items:
        if not isinstance(item, dict):
            continue
        title = (item.get("title") or "").strip()
        body = (item.get("body") or "").strip()
        if not title or not body:
            continue
        entry_type = _validate_lore_type(str(item.get("entry_type") or "other"))
        target_id = _coerce_uuid(item.get("proposed_for_entry_id"))
        if target_id and target_id not in approved_by_id:
            target_id = None

        dedupe_key = (
            target_id,
            entry_type.value,
            _normalise_key(title),
        )
        if dedupe_key in seen_keys:
            continue

        if target_id:
            target = approved_by_id[target_id]
            if (
                target.entry_type == entry_type
                and _normalise_key(target.title) == _normalise_key(title)
                and _normalise_key(target.body) == _normalise_key(body)
            ):
                skipped_existing += 1
                continue
        else:
            if any(
                existing.entry_type == entry_type
                and _normalise_key(existing.title) == _normalise_key(title)
                and _normalise_key(existing.body) == _normalise_key(body)
                for existing in approved_entries
            ):
                skipped_existing += 1
                continue

        seen_keys.add(dedupe_key)
        valid_proposals.append(
            {
                "entry_type": entry_type.value,
                "title": title,
                "body": body,
                "linked_session_id": session.id,
                "proposed_for_entry_id": target_id,
            }
        )

    created = await create_bot_lore_proposals(
        db,
        campaign_id=session.campaign_id,
        session_id=session.id,
        proposals=valid_proposals,
    )
    return {
        "count": len(created),
        "updated_count": sum(1 for item in valid_proposals if item["proposed_for_entry_id"]),
        "new_count": sum(1 for item in valid_proposals if not item["proposed_for_entry_id"]),
        "skipped_existing": skipped_existing,
    }
