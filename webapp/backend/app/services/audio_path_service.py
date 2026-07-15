"""Helpers for validating audio paths stored in session records."""

from pathlib import Path

from app.config import settings


def get_audio_root() -> Path:
    """Return the canonical audio temp root directory."""
    return Path(settings.audio_temp_dir).resolve()


def validate_audio_path(
    raw_path: str,
    *,
    require_exists: bool = False,
    require_directory: bool | None = None,
) -> Path:
    """Resolve and validate that an audio path stays under the configured root."""
    if not raw_path:
        raise ValueError("Audio path is empty")

    try:
        resolved_path = Path(raw_path).resolve()
    except Exception as exc:
        raise ValueError("Audio path could not be resolved") from exc

    allowed_root = get_audio_root()
    try:
        resolved_path.relative_to(allowed_root)
    except ValueError as exc:
        raise ValueError(f"Audio path must stay within {allowed_root}") from exc

    if require_exists and not resolved_path.exists():
        raise ValueError("Audio path does not exist")
    if (
        require_directory is True
        and resolved_path.exists()
        and not resolved_path.is_dir()
    ):
        raise ValueError("Audio path must be a directory")
    if (
        require_directory is False
        and resolved_path.exists()
        and not resolved_path.is_file()
    ):
        raise ValueError("Audio path must be a file")

    return resolved_path
