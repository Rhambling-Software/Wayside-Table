"""Sessions cog — /next, /recap, /history, /note, /ask slash commands.

Provides players and GMs with quick access to session information and campaign
memory from within Discord:

  /next          — upcoming confirmed session with countdown
  /quests        — active, player-visible quests for the campaign
  /recap <id>    — summary and table notes for a specific session
  /history       — list of recent completed sessions with their IDs
  /note <text>   — add to your notes on the next (or a specified) session;
                   the GM can read them (D97)
  /ask <question>— answer a question using campaign session history

/note and /ask require the user to have linked their Discord account to Quest
Board via /link.  /note and /ask also require the Quest Board backend endpoints
added in v0.9.0 and v0.10.0 respectively — until those are deployed the
commands will return a clear "not yet available" message rather than crashing.
"""

import logging
import uuid
from datetime import timezone

import discord
from discord import app_commands
from discord.ext import commands

from questboard_bot.api_client import AmbiguousCampaignError, user_message_for
from questboard_bot.utils.embed_budget import fit_embed

log = logging.getLogger(__name__)

#: Shown when a guild binds more than one campaign and neither the channel
#: nor an explicit ``campaign:`` narrows a command to one (O9, #736). Named
#: with the command's own invocation so the retry is a copy-paste, the same
#: idea as the "no such session" refusal below.
AMBIGUOUS_CAMPAIGN = (
    "This server has more than one campaign. Say which one with `campaign:` "
    "— it fills in as you type."
)

# Embed colours (shared with notifications.py conventions).
_COLOR_SESSION = 0x57F287   # Green — confirmed / summary
_COLOR_NOTE = 0x5865F2      # Blurple — neutral info
_COLOR_QA = 0x5865F2        # Blurple — Q&A
_COLOR_QUEST = 0xE67E22     # Orange — quest log

# Shown when nothing is scheduled *and* no campaign names this server. Those
# two states used to be one message (#373): a server nobody had finished
# setting up said "No upcoming sessions are scheduled", which is true, useless,
# and gives the GM nothing to act on. Naming the exact field and quoting the
# guild's own id makes the fix a copy-paste.
NO_CAMPAIGN_LINKED = (
    "This server is not connected to a Quest Board campaign. A GM connects it "
    "in the campaign's Settings → Discord."
)


async def campaign_setup_notice(bot, guild) -> str | None:
    """The "link a campaign first" instruction, or None if one is linked.

    Called only on the empty path, so the ordinary case costs no extra request.
    A failure to ask (an older backend without the endpoint, or an outage)
    returns None: the caller then falls back to its "nothing scheduled"
    wording, which is the safer of the two guesses — telling a working server it
    is misconfigured would be worse than the vagueness this replaces.
    """
    try:
        campaigns = await bot.api.get_guild_campaigns(str(guild.id))
    except Exception as exc:
        log.warning(
            "Could not check campaign binding for guild %s: %s", guild.id, exc
        )
        return None
    if campaigns:
        return None
    return NO_CAMPAIGN_LINKED


async def campaign_autocomplete(
    interaction: discord.Interaction, current: str
) -> list[app_commands.Choice[str]]:
    """Fill in a `campaign:` argument as it is typed (O9, #736).

    Only offered for a server with more than one campaign is genuinely
    useful, but it costs nothing to offer everywhere: the picker is empty in
    a DM (no guild to ask) and one choice in a single-campaign server, which
    a GM never needs to use.

    Not a cog method, for the same reason as `/record start`'s picker
    (``recording.session_id_autocomplete``): ``app_commands.autocomplete``
    calls it as ``callback(interaction, value)`` with no ``self``.
    """
    guild = interaction.guild
    client = getattr(interaction, "client", None)
    if guild is None or client is None:
        return []
    try:
        campaigns = await client.api.get_guild_campaigns(str(guild.id))
    except Exception as exc:
        log.warning(
            "Could not load campaigns for guild %s: %s", guild.id, exc
        )
        return []
    needle = (current or "").strip().lower()
    choices = []
    for c in campaigns:
        if needle and needle not in c.name.lower():
            continue
        choices.append(app_commands.Choice(name=c.name[:100], value=str(c.campaign_id)))
        if len(choices) == 25:
            break
    return choices


def _source_footer(sources: list[dict]) -> str:
    """"From Session 13." / "From Sessions 12 and 13." (O16, #736).

    *sources* is every session fed to the model as context, in the order the
    backend sent them — not what the model claims it drew on, which only
    Quest Board can say reliably.
    """
    numbers = [str(s["number"]) for s in sources if s.get("number") is not None]
    if not numbers:
        return "From the campaign's sessions."
    if len(numbers) == 1:
        return f"From Session {numbers[0]}."
    if len(numbers) == 2:
        return f"From Sessions {numbers[0]} and {numbers[1]}."
    return f"From Sessions {', '.join(numbers[:-1])} and {numbers[-1]}."


class SessionsCog(commands.Cog, name="Sessions"):
    """Slash commands for browsing session info and campaign history."""

    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot

    # ── /next ─────────────────────────────────────────────────────────────────

    @app_commands.command(
        name="next",
        description="Show the next scheduled session for this server.",
    )
    @app_commands.describe(
        campaign="Which campaign, if this server has more than one (autocomplete)."
    )
    @app_commands.autocomplete(campaign=campaign_autocomplete)
    async def next_session(
        self, interaction: discord.Interaction, campaign: str | None = None
    ) -> None:
        """Post an embed showing the next confirmed session with a countdown."""
        if interaction.guild is None:
            await interaction.response.send_message(
                "This command must be used in a server.", ephemeral=True
            )
            return

        await interaction.response.defer()
        channel_id = str(interaction.channel_id) if interaction.channel_id else None

        try:
            session = await self.bot.api.get_next_session(
                str(interaction.guild.id), channel_id=channel_id, campaign_id=campaign
            )
        except AmbiguousCampaignError:
            await interaction.followup.send(AMBIGUOUS_CAMPAIGN, ephemeral=True)
            return
        except Exception as exc:
            log.warning("Failed to fetch next session for guild %s: %s", interaction.guild.id, exc)
            await interaction.followup.send(
                user_message_for(exc), ephemeral=True
            )
            return

        if session is None:
            notice = await campaign_setup_notice(self.bot, interaction.guild)
            await interaction.followup.send(
                notice or "No upcoming sessions are scheduled for this server.",
                ephemeral=True,
            )
            return

        dt = session.confirmed_time
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        ts = int(dt.timestamp())

        # "Next: Session 14 · The Amberwake Accord" (EX-002, D86): the number
        # and campaign, not the session's own title, which the drawing leaves
        # out here — the table already knows what campaign this is.
        if session.number is not None:
            title = f"Next: Session {session.number} · {session.campaign_name}"
        else:
            title = f"Next: {session.title or 'Untitled Session'}"
        footer = session.campaign_name
        if session.game_system:
            footer += f" • {session.game_system}"

        embed = discord.Embed(title=title, color=_COLOR_SESSION)
        embed.add_field(
            name="When",
            value=f"<t:{ts}:F> · <t:{ts}:R>",
            inline=False,
        )
        if session.rsvp_counts is not None:
            counts = session.rsvp_counts
            embed.add_field(
                name="Who's in",
                value=f"{counts.yes} yes · {counts.maybe} maybe · {counts.no} no",
                inline=False,
            )
        embed.set_footer(text=footer)

        await interaction.followup.send(embed=embed)

    # ── /quests ───────────────────────────────────────────────────────────────

    @app_commands.command(
        name="quests",
        description="List the active quests visible to players for this server.",
    )
    @app_commands.describe(
        campaign="Which campaign, if this server has more than one (autocomplete)."
    )
    @app_commands.autocomplete(campaign=campaign_autocomplete)
    async def quests(
        self, interaction: discord.Interaction, campaign: str | None = None
    ) -> None:
        """Post an embed listing the campaign's active, player-visible quests."""
        if interaction.guild is None:
            await interaction.response.send_message(
                "This command must be used in a server.", ephemeral=True
            )
            return

        await interaction.response.defer()
        channel_id = str(interaction.channel_id) if interaction.channel_id else None

        try:
            quests = await self.bot.api.get_guild_quests(
                str(interaction.guild.id), channel_id=channel_id, campaign_id=campaign
            )
        except AmbiguousCampaignError:
            await interaction.followup.send(AMBIGUOUS_CAMPAIGN, ephemeral=True)
            return
        except Exception as exc:
            log.warning(
                "Failed to fetch quests for guild %s: %s", interaction.guild.id, exc
            )
            await interaction.followup.send(
                user_message_for(exc), ephemeral=True
            )
            return

        if not quests:
            notice = await campaign_setup_notice(self.bot, interaction.guild)
            await interaction.followup.send(
                notice or "📜 No active quests are posted for this server right now.",
                ephemeral=True,
            )
            return

        embed = discord.Embed(
            title="📜 Active Quests",
            color=_COLOR_QUEST,
        )
        # Discord caps an embed at 25 fields; keep headroom and note any overflow.
        shown = quests[:24]
        for quest in shown:
            summary = quest.player_summary or "*No description provided.*"
            embed.add_field(
                name=f"⚔️ {quest.title}",
                value=summary,
                inline=False,
            )
        if len(quests) > len(shown):
            embed.set_footer(
                text=f"Showing {len(shown)} of {len(quests)} active quests."
            )

        await interaction.followup.send(embed=fit_embed(embed))

    # ── /recap ────────────────────────────────────────────────────────────────

    @app_commands.command(
        name="recap",
        description="Show the summary and table notes for a session.",
    )
    @app_commands.describe(
        number="The session's number, e.g. 13 (shown by /history).",
        session_id="Quest Board session ID (UUID from the session page URL) — for an older link.",
        campaign="Which campaign, if this server has more than one (autocomplete).",
    )
    @app_commands.autocomplete(campaign=campaign_autocomplete)
    async def recap(
        self,
        interaction: discord.Interaction,
        number: int | None = None,
        session_id: str | None = None,
        campaign: str | None = None,
    ) -> None:
        """Fetch and post a session's stored summary and/or table notes.

        ``session_notes`` is the session's table note (D97): anyone at the
        table can write it, so it is not labelled as the GM's. *number* is
        what `/history` shows and what the drawing means by "/recap 13"
        (O9) — the UUID form stays for an old link or `/record start`'s own
        picker, neither of which any command exposes a number for.
        """
        if number is None and session_id is None:
            await interaction.response.send_message(
                "Give a session number (`/history` lists them) or a session ID.",
                ephemeral=True,
            )
            return

        session_uuid: uuid.UUID | None = None
        if session_id is not None:
            try:
                session_uuid = uuid.UUID(session_id)
            except ValueError:
                await interaction.response.send_message(
                    f"`{session_id}` is not a valid session ID. "
                    "Copy the UUID from the Quest Board session page.",
                    ephemeral=True,
                )
                return

        await interaction.response.defer()

        try:
            if session_uuid is not None:
                session = await self.bot.api.get_session_summary(session_uuid)
            else:
                if interaction.guild is None:
                    await interaction.followup.send(
                        "This command must be used in a server, or with a session ID.",
                        ephemeral=True,
                    )
                    return
                channel_id = (
                    str(interaction.channel_id) if interaction.channel_id else None
                )
                session = await self.bot.api.get_session_by_number(
                    str(interaction.guild.id),
                    number,
                    channel_id=channel_id,
                    campaign_id=campaign,
                )
        except AmbiguousCampaignError:
            await interaction.followup.send(
                f"Which campaign? `/recap {number} campaign:` — it fills in as "
                "you type.",
                ephemeral=True,
            )
            return
        except Exception as exc:
            log.warning(
                "Failed to fetch session summary for %s: %s",
                session_id or number, exc,
            )
            await interaction.followup.send(
                user_message_for(
                    exc,
                    "Could not fetch that session from Quest Board. "
                    "Check that the session ID is correct and try again.",
                ),
                ephemeral=True,
            )
            return

        has_summary = bool(session.summary and session.summary.strip())
        has_notes = bool(session.session_notes and session.session_notes.strip())
        # D96: the backend withholds a summary until a GM approves it. "Nothing
        # was recorded" would be false, and would send someone to re-record.
        awaiting_approval = session.summary_status == "awaiting_approval"

        if not has_summary and not has_notes and awaiting_approval:
            await interaction.followup.send(
                "This session's summary is waiting for the GM's approval. "
                "It will be here once they approve it in Quest Board.",
                ephemeral=True,
            )
            return

        if not has_summary and not has_notes:
            await interaction.followup.send(
                "No transcript or table notes have been recorded for this session yet.\n"
                "Use `/record start` during a session to generate a summary automatically.",
                ephemeral=True,
            )
            return

        # "Session 13 · The Drowned Halls" (EX-004, D86) — the number leads,
        # the same convention as every other post since lane 10's one shape.
        title = session.title or "Untitled Session"
        if session.number is not None:
            title = f"Session {session.number} · {title}"
        embed = discord.Embed(title=title, color=_COLOR_SESSION)

        if session.confirmed_time:
            dt = session.confirmed_time
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            ts = int(dt.timestamp())
            embed.add_field(name="Played", value=f"<t:{ts}:F>", inline=False)

        if has_summary:
            embed.description = session.summary
        elif awaiting_approval:
            embed.add_field(
                name="Summary",
                value="Waiting for the GM's approval.",
                inline=False,
            )

        if has_notes:
            embed.add_field(
                name="Table notes",
                value=session.session_notes,
                inline=False,
            )

        if session.feedback_counts is not None:
            fc = session.feedback_counts
            total = fc.accurate + fc.issues + fc.wrong
            if total > 0:
                embed.add_field(
                    name="Party feedback",
                    value=f"👍 {fc.accurate}  ⚠️ {fc.issues}  ❌ {fc.wrong}",
                    inline=False,
                )

        embed.set_footer(text=session.campaign_name)
        await interaction.followup.send(embed=fit_embed(embed))

    # ── /history ──────────────────────────────────────────────────────────────

    @app_commands.command(
        name="history",
        description="List recent completed sessions with their numbers.",
    )
    @app_commands.describe(
        campaign="Which campaign, if this server has more than one (autocomplete)."
    )
    @app_commands.autocomplete(campaign=campaign_autocomplete)
    async def history(
        self, interaction: discord.Interaction, campaign: str | None = None
    ) -> None:
        """Post a private, compact list of the last 10 completed sessions.

        Private (EX-005): the list is a reference for the reader, not the
        table, and it once printed a UUID nobody at the table needed to see.
        """
        if interaction.guild is None:
            await interaction.response.send_message(
                "This command must be used in a server.", ephemeral=True
            )
            return

        await interaction.response.defer(ephemeral=True)
        channel_id = str(interaction.channel_id) if interaction.channel_id else None

        guild_id = str(interaction.guild.id)
        try:
            sessions, total = await self.bot.api.get_session_list(
                guild_id, limit=10, channel_id=channel_id, campaign_id=campaign
            )
        except AmbiguousCampaignError:
            await interaction.followup.send(AMBIGUOUS_CAMPAIGN, ephemeral=True)
            return
        except Exception as exc:
            log.warning("Failed to fetch session list for guild %s: %s", guild_id, exc)
            await interaction.followup.send(
                user_message_for(
                    exc,
                    "Could not fetch session history from Quest Board. "
                    "Please try again shortly.",
                ),
                ephemeral=True,
            )
            return

        if not sessions:
            notice = await campaign_setup_notice(self.bot, interaction.guild)
            await interaction.followup.send(
                notice or "No completed sessions found for this server yet.",
                ephemeral=True,
            )
            return

        # "13 · The Drowned Halls · 8 Sep" (EX-005): numbered, for /recap.
        lines = []
        for s in sessions:
            title = s.title or "Untitled Session"
            if s.confirmed_time:
                dt = s.confirmed_time
                if dt.tzinfo is None:
                    dt = dt.replace(tzinfo=timezone.utc)
                date_str = f"<t:{int(dt.timestamp())}:d>"
            else:
                date_str = "unknown date"
            number_str = f"{s.number} · " if s.number is not None else ""
            lines.append(f"{number_str}{title} · {date_str}")

        more = total - len(sessions)
        if more > 0:
            lines.append(f"… and {more} more")

        embed = discord.Embed(
            title="The last ten sessions",
            description="\n".join(lines),
            color=_COLOR_NOTE,
        )
        await interaction.followup.send(embed=embed, ephemeral=True)

    # ── /note ─────────────────────────────────────────────────────────────────

    @app_commands.command(
        name="note",
        description="Add to your notes on the next session (or a specific one). Your GM can read them.",
    )
    @app_commands.describe(
        text="The note to save.",
        session_id="Session ID to attach the note to (optional — defaults to the next session).",
    )
    async def note(
        self,
        interaction: discord.Interaction,
        text: str,
        session_id: str | None = None,
    ) -> None:
        """Add a line to the linked user's own notes on a session.

        A player's go to their "just me and the GM" note, which every GM of the
        campaign can read (D97, D106); a GM's go to the GMs' note. Nothing here
        says the note is private, because it is not.
        """
        if interaction.guild is None:
            await interaction.response.send_message(
                "This command must be used in a server.", ephemeral=True
            )
            return

        discord_user_id = str(interaction.user.id)

        # All responses are ephemeral: nobody else in the channel needs to see
        # someone's note being saved.
        await interaction.response.defer(ephemeral=True)

        # Verify the user is linked.
        try:
            link = await self.bot.api.get_platform_link("discord", discord_user_id)
        except Exception as exc:
            log.warning("Failed to check platform link for user %s: %s", discord_user_id, exc)
            await interaction.followup.send(
                user_message_for(exc), ephemeral=True
            )
            return

        if link is None:
            await interaction.followup.send(
                "Your Discord account is not linked to Quest Board yet, so "
                "there is nowhere to save it. Run `/link` first; it takes a "
                "minute.",
                ephemeral=True,
            )
            return

        # Resolve the target session.
        resolved_session_id: uuid.UUID | None = None
        session_label = "the session"

        if session_id is not None:
            try:
                resolved_session_id = uuid.UUID(session_id)
            except ValueError:
                await interaction.followup.send(
                    f"`{session_id}` is not a valid session ID.",
                    ephemeral=True,
                )
                return
        else:
            # Default to the next upcoming session for this guild.
            try:
                next_session = await self.bot.api.get_next_session(
                    str(interaction.guild.id)
                )
            except Exception as exc:
                log.warning(
                    "Failed to fetch next session for /note (guild=%s): %s",
                    interaction.guild.id, exc,
                )
                await interaction.followup.send(
                    user_message_for(
                        exc,
                        "Could not fetch the next session from Quest Board. "
                        "Try again shortly, or specify a session ID explicitly.",
                    ),
                    ephemeral=True,
                )
                return

            if next_session is None:
                await interaction.followup.send(
                    "No upcoming session found for this server. "
                    "Specify a session ID explicitly if you want to add a note "
                    "to a past session.",
                    ephemeral=True,
                )
                return

            resolved_session_id = next_session.session_id
            session_label = (
                f"Session {next_session.number}"
                if next_session.number is not None
                else f"*{next_session.title or 'Untitled Session'}*"
            )

        # Save the note.
        try:
            await self.bot.api.post_session_note(
                resolved_session_id, discord_user_id, text
            )
        except Exception as exc:
            log.warning(
                "Failed to save note for user %s session %s: %s",
                discord_user_id, resolved_session_id, exc,
            )
            await interaction.followup.send(
                user_message_for(
                    exc,
                    "Could not save the note to Quest Board. Please try again shortly.",
                ),
                ephemeral=True,
            )
            return

        # "Saved on Session 13, for you and Dana. It is in your notes there,
        # under Just me and the GM." (EX-006, D97, D106). A GM's own note goes
        # to the GMs' note instead, and this command has no way to know which
        # it was without asking Quest Board again, so it names the shared
        # section rather than a specific GM.
        await interaction.followup.send(
            f"✅ Saved on {session_label}. Your GM can read it there, "
            "under Just me and the GM.",
            ephemeral=True,
        )

    # ── /ask ──────────────────────────────────────────────────────────────────

    @app_commands.command(
        name="ask",
        description="Ask a question about your campaign's history.",
    )
    @app_commands.describe(
        question="Your question about the campaign.",
        campaign="Which campaign, if this server has more than one (autocomplete).",
    )
    @app_commands.autocomplete(campaign=campaign_autocomplete)
    async def ask(
        self,
        interaction: discord.Interaction,
        question: str,
        campaign: str | None = None,
    ) -> None:
        """Answer a question using session summaries stored in Quest Board.

        Private (EX-007): campaign memory can include things a player would
        rather not surface mid-session in front of the table.
        """
        if interaction.guild is None:
            await interaction.response.send_message(
                "This command must be used in a server.", ephemeral=True
            )
            return

        await interaction.response.defer(ephemeral=True)
        channel_id = str(interaction.channel_id) if interaction.channel_id else None

        guild_id = str(interaction.guild.id)

        try:
            result = await self.bot.api.ask_question(
                guild_id, question, channel_id=channel_id, campaign_id=campaign
            )
        except AmbiguousCampaignError:
            await interaction.followup.send(AMBIGUOUS_CAMPAIGN, ephemeral=True)
            return
        except Exception as exc:
            log.warning("Q&A API call failed for guild %s: %s", guild_id, exc)
            await interaction.followup.send(
                user_message_for(exc), ephemeral=True
            )
            return

        answer: str = result.get("answer", "")
        # Absent on a backend older than #426, which is why this defaults rather
        # than indexing — the field is additive and carries no contract bump.
        truncated: bool = bool(result.get("truncated", False))
        # Every session fed to the model as context (O16). Absent on a
        # backend that predates it.
        sources: list[dict] = result.get("sources") or []
        # The backend says so explicitly since #373. It answers this case with
        # prose ("No session summaries are available yet…"), so the empty-answer
        # test below never fired and a campaign with nothing recorded got a
        # sentence shaped like an answer. The empty test is kept for a backend
        # that predates the field.
        reason: str = result.get("reason") or ""

        if reason == "awaiting_approval":
            # D96: summaries exist, and none is approved yet, so there is
            # nothing the bot may answer from.
            await interaction.followup.send(
                "This campaign's session summaries are waiting for the GM's "
                "approval. I can answer questions about a session once its "
                "summary has been approved in Quest Board.",
                ephemeral=True,
            )
            return

        if reason == "no_transcripts" or not answer.strip():
            await interaction.followup.send(
                "No session recordings have been summarised for this campaign yet, "
                "so there is no campaign memory to search.\n"
                "Record a session with `/record start` and I'll be able to answer "
                "questions about it once it has been transcribed.",
                ephemeral=True,
            )
            return

        title_question = question if len(question) <= 100 else question[:97] + "…"

        # In the description, not the footer: a truncated answer is a
        # correctness problem — the GM may act on a partial answer — and footer
        # text is small grey print that is easy to read past. The budget is cut
        # to 3900 so the notice cannot itself push the embed over Discord's
        # 4096-character description limit.
        if truncated:
            description = answer[:3900].rstrip() + (
                "\n\n⚠️ *This answer was cut off at the model's output limit. "
                "Ask something narrower to see the rest.*"
            )
        else:
            description = answer[:4000]

        embed = discord.Embed(
            title=title_question,
            description=description,
            color=_COLOR_QA,
        )
        # "From Sessions 12 and 13. It can be wrong: check the session if it
        # matters." (EX-007, O16) — worked out by Quest Board from what was
        # actually fed to the model, never a time or number the AI wrote
        # itself.
        embed.set_footer(text=f"{_source_footer(sources)} It can be wrong: check the session if it matters.")

        await interaction.followup.send(embed=fit_embed(embed), ephemeral=True)


async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(SessionsCog(bot))
