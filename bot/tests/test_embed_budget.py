"""Tests for the fit_embed total-size budget helper."""

import discord

from questboard_bot.utils.embed_budget import _embed_total_length, fit_embed


def _total(embed: discord.Embed) -> int:
    return _embed_total_length(embed)


def test_under_budget_embed_passes_through_unchanged():
    embed = discord.Embed(title="Title", description="A short description.")
    embed.add_field(name="Field", value="Value", inline=False)
    embed.set_footer(text="Footer text")

    original_description = embed.description
    fit_embed(embed)

    assert embed.description == original_description
    assert embed.fields[0].value == "Value"
    assert _total(embed) <= 6000


def test_over_total_budget_truncates_description_with_ellipsis():
    # Two max-size fields plus a max-size description together exceed 6000;
    # the description must absorb the overage.
    embed = discord.Embed(title="Session Recap — Test", description="X" * 4096)
    embed.add_field(name="GM Notes", value="Y" * 1024, inline=False)
    embed.add_field(name="Party feedback", value="Z" * 1024, inline=False)
    embed.set_footer(text="Test Campaign")

    fit_embed(embed)

    assert _total(embed) <= 6000
    assert embed.description.endswith("…")
    # Fields are left alone — only the description was compressed.
    assert embed.fields[0].value == "Y" * 1024
    assert embed.fields[1].value == "Z" * 1024


def test_over_description_limit_is_capped_to_4096():
    embed = discord.Embed(title="T", description="Z" * 5000)
    fit_embed(embed)
    assert len(embed.description) <= 4096
    assert embed.description.endswith("…")


def test_over_field_value_limit_is_capped_to_1024():
    embed = discord.Embed(title="T", description="short")
    embed.add_field(name="Notes", value="N" * 2000, inline=False)
    fit_embed(embed)
    assert len(embed.fields[0].value) <= 1024
    assert embed.fields[0].value.endswith("…")
    assert _total(embed) <= 6000

