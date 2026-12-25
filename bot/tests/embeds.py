"""Reading an embed back, for the tests."""

from __future__ import annotations

import discord

from questboard_bot.faces import LINK_FIELD_NAME, TONES


def tone_of(embed: discord.Embed) -> str | None:
    """Which tone an embed wears."""
    value = embed.colour.value if embed.colour is not None else None
    for name, colour in TONES.items():
        if colour == value:
            return name
    return None


def link_in(embed: discord.Embed) -> str | None:
    """The one link an embed carries, or None."""
    for field in embed.fields:
        if field.name == LINK_FIELD_NAME:
            return str(field.value)
    return None
