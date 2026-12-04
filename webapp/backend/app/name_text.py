"""Hygiene for a person's display name (#1377)."""

import unicodedata


def has_control_char(value: str) -> bool:
    """Whether *value* holds any control character (including \\r, \\n and \\t)."""
    return any(unicodedata.category(ch) == "Cc" for ch in value)


def clean_name(value: str) -> str:
    """Drop control characters and collapse runs of whitespace."""
    kept = "".join(
        " " if ch.isspace() else ch
        for ch in value
        if unicodedata.category(ch) != "Cc" or ch.isspace()
    )
    return " ".join(kept.split())
