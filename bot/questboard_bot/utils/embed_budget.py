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
_MAX_NAME = 256  # a title, an author and a field's name
_MAX_FOOTER = 2048
# A field cut shorter than this says nothing worth its line.
_MIN_FIELD_VALUE = 60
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

    Enforces the individual caps first, then, if the combined total is still
    over *max_total*, truncates the description. If that isn't enough the
    longest field values are shortened to one common length, and only when that
    would leave them next to nothing are fields dropped from the end: compare
    ``len(embed.fields)`` before and after to say how many are shown.
    """
    if embed.title and len(embed.title) > _MAX_NAME:
        embed.title = _truncate(embed.title, _MAX_NAME)
    if embed.author and embed.author.name and len(embed.author.name) > _MAX_NAME:
        embed.set_author(
            name=_truncate(embed.author.name, _MAX_NAME),
            url=embed.author.url,
            icon_url=embed.author.icon_url,
        )
    if embed.footer and embed.footer.text and len(embed.footer.text) > _MAX_FOOTER:
        embed.set_footer(
            text=_truncate(embed.footer.text, _MAX_FOOTER),
            icon_url=embed.footer.icon_url,
        )
    if embed.description and len(embed.description) > description_limit:
        embed.description = _truncate(embed.description, description_limit)

    for i, field in enumerate(embed.fields):
        name, value = str(field.name), str(field.value)
        if len(name) > _MAX_NAME or len(value) > field_value_limit:
            embed.set_field_at(
                i,
                name=_truncate(name, _MAX_NAME),
                value=_truncate(value, field_value_limit),
                inline=field.inline,
            )

    overage = _embed_total_length(embed) - max_total
    if overage > 0 and embed.description:
        new_limit = max(0, len(embed.description) - overage)
        embed.description = _truncate(embed.description, new_limit)

    _shorten_fields(embed, max_total)
    return embed


def _shorten_fields(embed: discord.Embed, max_total: int) -> None:
    """Bring *embed* under *max_total* by its field values, longest first."""
    while embed.fields and _embed_total_length(embed) > max_total:
        lengths = [len(str(f.value)) for f in embed.fields]
        room = max_total - (_embed_total_length(embed) - sum(lengths))
        # The longest a value may be for all of them to fit.
        limit = max(lengths)
        while limit > 0 and sum(min(n, limit) for n in lengths) > room:
            limit -= 1
        if limit < min(_MIN_FIELD_VALUE, max(lengths)):
            embed.remove_field(len(embed.fields) - 1)
            continue
        for i, field in enumerate(embed.fields):
            embed.set_field_at(
                i,
                name=field.name,
                value=_truncate(str(field.value), limit),
                inline=field.inline,
            )


def _truncate(text: str, limit: int) -> str:
    """Truncate *text* to at most *limit* chars, appending an ellipsis marker
    if anything was cut."""
    if len(text) <= limit:
        return text
    if limit <= len(_ELLIPSIS):
        return _ELLIPSIS[:limit]
    return text[: limit - len(_ELLIPSIS)] + _ELLIPSIS
