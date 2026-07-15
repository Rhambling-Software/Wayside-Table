"""Keep Discord embeds within the platform's total-size budget.

Discord enforces per-field limits (title <= 256, description <= 4096, each
field name <= 256, each field value <= 1024, footer text <= 2048) AND a
combined total across all of those of <= 6000 characters. Exceeding either
raises a 400 discord.HTTPException and the whole send fails — there is no
partial degradation.

Building an embed with several add_field() calls plus a long description can
individually satisfy each per-field limit while still blowing the 6000 total.
fit_embed() is meant to be called once, after all fields have been added,
right before sending.
"""

import discord

_MAX_TOTAL = 6000
_MAX_DESCRIPTION = 4096
_MAX_FIELD_VALUE = 1024
_ELLIPSIS = "…"


def _embed_total_length(embed: discord.Embed) -> int:
    """Sum embed text the way Discord counts it toward the 6000 total."""
    total = 0
    if embed.title:
        total += len(str(embed.title))
    if embed.description:
        total += len(str(embed.description))
    if embed.footer and embed.footer.text:
        total += len(str(embed.footer.text))
    if embed.author and embed.author.name:
        total += len(str(embed.author.name))
    for field in embed.fields:
        total += len(str(field.name)) + len(str(field.value))
    return total


def fit_embed(
    embed: discord.Embed,
    max_total: int = _MAX_TOTAL,
    *,
    description_limit: int = _MAX_DESCRIPTION,
    field_value_limit: int = _MAX_FIELD_VALUE,
) -> discord.Embed:
    """Mutate *embed* in place so it fits Discord's size limits, and return it.

    Enforces the individual description and field-value caps first, then — if
    the combined total is still over *max_total* — truncates the description
    further. The description is the compressible part; fields are short and
    carry structured information, so they are left alone once each is under
    its own limit.
    """
    if embed.description and len(embed.description) > description_limit:
        embed.description = _truncate(embed.description, description_limit)

    for i, field in enumerate(embed.fields):
        value = str(field.value)
        if len(value) > field_value_limit:
            embed.set_field_at(
                i, name=field.name, value=_truncate(value, field_value_limit), inline=field.inline
            )

    overage = _embed_total_length(embed) - max_total
    if overage > 0 and embed.description:
        new_limit = max(0, len(embed.description) - overage)
        embed.description = _truncate(embed.description, new_limit)

    return embed


def _truncate(text: str, limit: int) -> str:
    """Truncate *text* to at most *limit* chars, appending an ellipsis marker
    if anything was cut."""
    if len(text) <= limit:
        return text
    if limit <= len(_ELLIPSIS):
        return _ELLIPSIS[:limit]
    return text[: limit - len(_ELLIPSIS)] + _ELLIPSIS
