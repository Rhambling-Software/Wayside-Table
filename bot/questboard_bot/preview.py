"""Post every drawn Discord message into a channel of your own (D164, O17).

Dev's demo campaigns have no Discord and send nothing, by design, so nobody
has seen the bot's posts in a real Discord client. This is how the owner
reviews them — the companion of the dev email preview
(``GET /api/dev/email-preview/{kind}``): every face from
``questboard_bot.face_fixtures``, invented examples only, posted one after
another into a channel you name.

**A private test server of your own, never a friends' server (D164).** Nothing
checks that for you — the bot cannot tell whose server it is — so the command
lists what it would post and where, and posts only with ``--yes``::

    python -m questboard_bot.preview --channel 123456789012345678
    python -m questboard_bot.preview --channel 123456789012345678 --yes
    python -m questboard_bot.preview --channel 123… --only confirmed reminder --yes
    python -m questboard_bot.preview --list

``--voice-channel <id>`` makes "Where" and the recording posts name a real
voice channel instead of Discord's "#unknown".

It needs only ``DISCORD_BOT_TOKEN``. It talks to Discord's REST API, not the
gateway, so it runs beside a live bot without disturbing it, and it never
mentions anyone: the nudge's invented mentions go out with pings switched off.
"""

from __future__ import annotations

import argparse
import asyncio
import os
import sys

import discord

from questboard_bot.face_fixtures import Specimen, specimens

#: Between posts, to stay well inside Discord's rate limits.
_PAUSE_SECONDS = 1.0


def _parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="python -m questboard_bot.preview",
        description=(
            "Post every drawn Discord message, from invented examples, into a "
            "channel of your own test server (D164)."
        ),
    )
    p.add_argument("--channel", help="The text channel to post into (its ID).")
    p.add_argument(
        "--voice-channel",
        help="A voice channel's ID, so Where and the recording posts name a real one.",
    )
    p.add_argument(
        "--only",
        nargs="+",
        metavar="KEY",
        help="Post only these (see --list for the keys).",
    )
    p.add_argument("--list", action="store_true", help="List every post and exit.")
    p.add_argument(
        "--yes",
        action="store_true",
        help="Actually post. Without it, only says what would be posted, and where.",
    )
    return p


def choose(all_specimens: list[Specimen], only: list[str] | None) -> list[Specimen]:
    """The specimens to post, in the drawing's order. Unknown keys raise."""
    if not only:
        return list(all_specimens)
    known = {s.key for s in all_specimens}
    unknown = [k for k in only if k not in known]
    if unknown:
        raise SystemExit(
            f"No such post: {', '.join(unknown)}. Known: {', '.join(sorted(known))}"
        )
    return [s for s in all_specimens if s.key in only]


def heading(specimen: Specimen) -> str:
    """The line posted above each face, naming its coverage row."""
    return f"`{specimen.row}` · {specimen.caption} (`{specimen.key}`)"


async def post_all(channel, chosen: list[Specimen]) -> int:
    """Post each specimen to *channel*, with its heading. Returns how many."""
    quiet = discord.AllowedMentions.none()
    posted = 0
    for specimen in chosen:
        post = specimen.post()
        content = heading(specimen)
        if post.content:
            content = f"{content}\n{post.content}"
        message = await channel.send(
            content=content[:2000], embed=post.embed, allowed_mentions=quiet
        )
        for emoji in post.reactions:
            await message.add_reaction(emoji)
            await asyncio.sleep(0.3)
        posted += 1
        await asyncio.sleep(_PAUSE_SECONDS)
    return posted


async def _run(args: argparse.Namespace) -> int:
    voice = args.voice_channel or None
    all_specimens = specimens(voice_channel_id=voice) if voice else specimens()
    chosen = choose(all_specimens, args.only)

    if args.list or not args.channel:
        for s in chosen:
            print(f"{s.key:22} {s.row:7} {s.caption}")
        if not args.list:
            print("\nGive --channel <id> (and --yes) to post these.", file=sys.stderr)
        return 0

    try:
        channel_id = int(args.channel)
    except ValueError:
        print("--channel must be a Discord channel ID (digits only).", file=sys.stderr)
        return 2

    token = os.environ.get("DISCORD_BOT_TOKEN", "")
    if not token:
        print("DISCORD_BOT_TOKEN is not set.", file=sys.stderr)
        return 2

    client = discord.Client(intents=discord.Intents.none())
    await client.login(token)
    try:
        channel = await client.fetch_channel(channel_id)
        guild = getattr(channel, "guild", None)
        where = f"#{getattr(channel, 'name', channel_id)}"
        if guild is not None:
            where += f" in {guild.name}"
        if not args.yes:
            print(f"Would post {len(chosen)} messages to {where}.")
            print("Only into a private test server of your own (D164). Add --yes to post.")
            return 0
        count = await post_all(channel, chosen)
        print(f"Posted {count} messages to {where}.")
        return 0
    finally:
        await client.close()


def main(argv: list[str] | None = None) -> int:
    return asyncio.run(_run(_parser().parse_args(argv)))


if __name__ == "__main__":
    sys.exit(main())
