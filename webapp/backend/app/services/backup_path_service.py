"""Helpers for validating application-owned backup destinations."""

import os
from pathlib import Path, PurePosixPath

_DEFAULT_BACKUP_ROOT = "/app/backups"


def get_backup_root() -> Path:
    """Return the canonical backup root directory (respects BACKUP_ROOT env var for test isolation)."""
    return Path(os.environ.get("BACKUP_ROOT", _DEFAULT_BACKUP_ROOT)).resolve()


def get_backup_root_display() -> str:
    """Return the display string for the backup root shown in the admin UI."""
    return _DEFAULT_BACKUP_ROOT


def normalize_backup_destination(raw_path: str | None) -> str:
    """Normalize a backup destination to a relative path under the backup root."""
    if raw_path is None:
        return "."

    trimmed = raw_path.strip()
    if not trimmed or trimmed == ".":
        return "."

    if ":" in trimmed:
        raise ValueError("Backup destination must not include a drive prefix")

    normalized_input = trimmed.replace("\\", "/")

    # Backwards compatibility for legacy absolute paths that already live under the root.
    if normalized_input.startswith("/"):
        candidate = Path(normalized_input).resolve()
        try:
            relative = candidate.relative_to(get_backup_root())
        except ValueError as exc:
            raise ValueError(
                "Backup destination must stay within /app/backups"
            ) from exc
        return "." if str(relative) == "." else relative.as_posix()

    posix_path = PurePosixPath(normalized_input)
    if posix_path.is_absolute():
        raise ValueError("Backup destination must be relative to /app/backups")
    if ".." in posix_path.parts:
        raise ValueError("Backup destination must not contain traversal segments")

    parts = [part for part in posix_path.parts if part not in ("", ".")]
    return "/".join(parts) if parts else "."


def resolve_backup_destination(raw_path: str | None) -> Path:
    """Resolve a validated backup destination under the backup root."""
    relative_path = normalize_backup_destination(raw_path)
    root = get_backup_root()
    resolved = root if relative_path == "." else (root / relative_path).resolve()
    try:
        resolved.relative_to(root)
    except ValueError as exc:
        raise ValueError("Backup destination must stay within /app/backups") from exc
    return resolved
