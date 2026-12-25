"""Set one side of the instance's retention, the way Admin saves both."""

from app.services import settings_service


async def _set(db, **sides) -> None:
    now = await settings_service.get_retention_defaults(db)
    both = {
        "audio_mode": now.audio_mode,
        "audio_days": now.audio_days,
        "transcript_mode": now.transcript_mode,
        "transcript_months": now.transcript_months,
    }
    await settings_service.set_retention_defaults(db, **{**both, **sides})


async def set_audio_retention(db, mode, days, max_mode=None, max_days=None) -> None:
    await _set(
        db,
        audio_mode=mode,
        audio_days=days,
        max_audio_mode=max_mode,
        max_audio_days=max_days,
    )


async def set_transcript_retention(
    db, mode, months, max_mode=None, max_months=None
) -> None:
    await _set(
        db,
        transcript_mode=mode,
        transcript_months=months,
        max_transcript_mode=max_mode,
        max_transcript_months=max_months,
    )
