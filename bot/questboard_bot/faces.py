"""The one shape every Discord post takes (lane 10, EXT-2, #736).

Every post the bot makes in a channel is built here, and nowhere else, so the
twenty kinds of post cannot drift apart again. Until this module each handler
picked its own emoji title, its own colour and its own footer; a reader had to
learn fourteen layouts to follow one campaign.

The shape (the drawing's ``emb()``, ``lane8.html`` EXT-2):

* **a coloured edge** saying what kind of post it is — one of six tones;
* **a title in words, the kind first**, then the session by number
  ("On: Session 14", "Cancelled: Session 14", "Recording saved · Session 14");
* **the facts as fields** — When, Where, Who's in;
* **one link** back to Quest Board, and none at all when the server has no
  public address (never a broken one);
* **Discord timestamps** for every time, so each reader sees their own zone
  (D17).

Every builder is a pure function of an event's ``extra`` (plus whatever the
handler fetched, passed in), so ``tests/test_faces.py`` can pin each face and
``python -m questboard_bot.preview`` can post every one from invented examples
(D164) without a backend or a real session.

Nothing here may log, or put in a post, anything a backend did not send for
exactly that purpose: a summary goes only into the approved post (D96), and a
revealed card's text only as its player-safe layer.
"""

from __future__ import annotations

import re
from datetime import datetime, timezone
from urllib.parse import urlsplit

import discord

from questboard_bot.utils.embed_budget import fit_embed

# ── Tones ─────────────────────────────────────────────────────────────────────
#
# Six colours, chosen to read as themselves on Discord's light *and* dark
# themes: the bright greens and yellows Discord's own palette uses vanish
# against the light theme's white, so good and warn are a step deeper.
TONES: dict[str, int] = {
    "accent": 0x5865F2,  # blurple: news, the default
    "good": 0x2D9F5A,  # green: it is on, it worked, it is saved
    "warn": 0xD98E04,  # amber: something needs a GM's eye
    "muted": 0x80848E,  # grey: closed, cancelled, nothing happened
    "live": 0xED4245,  # red: recording now, or it went wrong
    "reveal": 0x9B59B6,  # purple: something the GM chose to show
}

#: Between the kind and the thing, and between the parts of a line.
SEP = " · "

#: The link is the last field, under a name Discord draws as nothing, so it
#: reads as a line of its own under the facts, as drawn.
LINK_FIELD_NAME = "​"
LINK_TEXT = "Open in Quest Board"

#: The bot's status line (D158). One status shows in every server the bot is
#: in, so while recording it names no session and no time.
STATUS_IDLE = "Quest Board · /help"
STATUS_RECORDING = "Recording · /help"

_SLOT_EMOJIS = ["🇦", "🇧", "🇨", "🇩", "🇪"]
_NUMBER_WORDS = [
    "No", "One", "Two", "Three", "Four", "Five", "Six", "Seven", "Eight", "Nine", "Ten",
]


# ── Pieces ────────────────────────────────────────────────────────────────────


def session_name(extra: dict) -> str:
    """"Session 14", or the title from a backend that sent no number.

    Numbers are the campaign's own (D86): every post names the session the
    way the table does. A backend older than lane 10 sends no ``number``, and
    the title is then the best name there is.
    """
    number = extra.get("number")
    if isinstance(number, int) and not isinstance(number, bool) and number > 0:
        return f"Session {number}"
    title = str(extra.get("title") or "").strip()
    if title and title != "Untitled Session":
        return title
    return "the session"


def _cap(text: str) -> str:
    """Capitalise the first letter only ("the session" at a sentence start)."""
    return text[:1].upper() + text[1:] if text else text


def _campaign(extra: dict) -> str | None:
    name = str(extra.get("campaign_name") or "").strip()
    return name or None


def epoch(value) -> int | None:
    """Seconds since the epoch for an ISO string or datetime, or None."""
    if value is None or value == "":
        return None
    try:
        dt = value if isinstance(value, datetime) else datetime.fromisoformat(str(value))
    except (TypeError, ValueError):
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    try:
        return int(dt.timestamp())
    except (OverflowError, OSError, ValueError):
        return None


def when(value, *, relative: bool = False) -> str | None:
    """A Discord timestamp ("Monday, 22 September 2026 20:00"), or None.

    With *relative*, "· **in 3 days**" follows it, which Discord keeps up to
    date by itself.
    """
    t = epoch(value)
    if t is None:
        return None
    text = f"<t:{t}:F>"
    if relative:
        text += f"{SEP}**<t:{t}:R>**"
    return text


def where(extra: dict) -> str | None:
    """The campaign's voice channel as a Discord mention, or None (D159).

    A mention, not a name: Discord draws it with the speaker icon and the
    channel's current name, so a renamed channel is never stale. No voice
    channel set means no Where line, rather than a wrong one (IS-456).
    """
    raw = str(extra.get("voice_channel_id") or "").strip()
    return f"<#{raw}>" if raw.isdigit() else None


def link_of(extra: dict) -> str | None:
    """The one link back, if the backend sent an absolute one (#391).

    An instance with no public address sends none, and the post then has no
    link at all rather than one that goes nowhere.
    """
    for key in ("session_url", "campaign_url", "url"):
        url = str(extra.get(key) or "")
        if url.startswith(("https://", "http://")):
            return url
    return None


def duration_phrase(seconds) -> str | None:
    """"3 hours 40 minutes", "1 hour", "40 minutes" — or None if unknown."""
    try:
        total = int(seconds)
    except (TypeError, ValueError):
        return None
    if total <= 0:
        return None
    hours, rest = divmod(total, 3600)
    minutes = rest // 60
    parts = []
    if hours:
        parts.append(f"{hours} hour{'s' if hours != 1 else ''}")
    if minutes or not hours:
        minutes = max(minutes, 1)
        parts.append(f"{minutes} minute{'s' if minutes != 1 else ''}")
    return " ".join(parts)


def voices_phrase(count: int) -> str:
    """"Five voices", "One voice", "12 voices"."""
    word = _NUMBER_WORDS[count] if 0 <= count < len(_NUMBER_WORDS) else str(count)
    return f"{word} voice{'s' if count != 1 else ''}"


def names_list(names: list[str]) -> str:
    """"Priya, Marcus, Tomás"."""
    return ", ".join(str(n) for n in names if n)


def who_is_in(extra: dict) -> str | None:
    """"Priya, Marcus, Tomás · Ines maybe" from the event's ``rsvp``, or None.

    Only the answers people gave: someone who has not answered is not "out".
    With nobody in and nobody maybe there is nothing to say, and no line.
    """
    rsvp = extra.get("rsvp")
    if not isinstance(rsvp, dict):
        return None
    yes = [str(n) for n in (rsvp.get("yes") or []) if n]
    maybe = [str(n) for n in (rsvp.get("maybe") or []) if n]
    parts = []
    if yes:
        parts.append(names_list(yes[:12]) + (f" and {len(yes) - 12} more" if len(yes) > 12 else ""))
    if maybe:
        parts.append(f"{names_list(maybe[:6])} maybe")
    return SEP.join(parts) or None


_ZW = "\u200b"


def inert(text: object, *, limit: int | None = None, oneline: bool = False, plain: bool = False) -> str:
    """Person-written text made safe for an embed's description or field value.

    Those render markdown, including masked links, so this is applied by
    ``face()`` to everything a builder hands it (titles and footers are plain
    text and are not touched). It always:

    * breaks masked links: ``](`` gets a zero-width space between;
    * breaks autolinks: ``://`` and ``www.`` and ``discord.gg/`` (invites);
    * leaves everything else as it was, so a summary's paragraphs, a ``**bold**``
      a builder wrote, a ``<t:..>`` timestamp and a ``<#channel>`` still render.

    With ``plain`` (a short thing a person typed, such as a title or a name) it
    also escapes markdown and mentions and breaks ``<``. With ``oneline`` any run
    of whitespace and control characters becomes one space, and ``limit`` caps
    the length with ``…``.
    """
    out = str(text)
    if oneline:
        out = " ".join(re.sub(r"[\x00-\x1f\x7f\u2028\u2029]+", " ", out).split())
    if limit is not None and len(out) > limit:
        out = out[: max(0, limit - 1)].rstrip() + "…"
    if plain:
        out = discord.utils.escape_mentions(discord.utils.escape_markdown(out))
        out = out.replace("<", "<" + _ZW).replace("[", "\\[").replace("]", "\\]")
    out = re.sub(r"\]\s*\(", "]" + _ZW + "(", out)
    out = out.replace("://", ":" + _ZW + "//")
    out = re.sub(r"(?i)\b(www\.|discord\.gg/|discord\.com/invite/|discordapp\.com/invite/)", lambda m: m.group(1)[:1] + _ZW + m.group(1)[1:], out)
    return out


def _safe_url(url: str) -> str:
    """A link's address kept from closing its own ``[text](url)`` early."""
    return url.replace(" ", "%20").replace(")", "%29").replace("(", "%28").replace("<", "%3C").replace(">", "%3E")


def face(
    tone: str,
    title: str,
    *,
    description: str | None = None,
    fields: list[tuple] | None = None,
    url: str | None = None,
    link_text: str = LINK_TEXT,
    footer: str | None = None,
) -> discord.Embed:
    """The one shape. Every post in a channel is one of these.

    *fields* are ``(name, value)`` pairs, or ``(name, value, True)`` for a
    wide one (a paragraph, not a fact); a field with no value is left out, so
    a builder can list every fact and let the missing ones fall away.
    """
    embed = discord.Embed(
        title=title[:256],
        description=inert(description) if description else None,
        color=TONES[tone],
    )
    for entry in fields or []:
        name, value = entry[0], entry[1]
        wide = bool(entry[2]) if len(entry) > 2 else False
        if value in (None, ""):
            continue
        embed.add_field(name=name, value=inert(value), inline=not wide)
    if url:
        embed.add_field(
            name=LINK_FIELD_NAME, value=f"[{link_text}]({_safe_url(url)})", inline=False
        )
    if footer:
        embed.set_footer(text=footer[:2048])
    fit_embed(embed)
    return embed


def tone_of(embed: discord.Embed) -> str | None:
    """Which tone an embed wears, for tests and the preview's index."""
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


# ── A session, from proposed to played ────────────────────────────────────────

POLL_FOOTER = (
    "React with every time that works. Taking a reaction off means that time "
    "does not. Maybe? Answer in Quest Board."
)


def poll(
    extra: dict,
    slots: list[tuple[str, object]],
    *,
    slot_count_if_unknown: int = 0,
) -> discord.Embed:
    """EX-019: the proposed session and its poll.

    *slots* are ``(emoji, time)`` in the order the reactions map to. Empty
    when the times could not be fetched: the poll still goes up, saying how
    many there are, because the reactions still work.
    """
    name = session_name(extra)
    campaign = _campaign(extra)
    title = f"When should {name} be?"
    if campaign:
        title += f"{SEP}{campaign}"
    description = "Vote for every time that works."
    closes = epoch(extra.get("closes_at"))
    if closes is not None:
        description += f" Voting closes <t:{closes}:R>."
    fields = [(emoji, when(t)) for emoji, t in slots]
    if not slots:
        description += (
            f" There are {slot_count_if_unknown} times to choose from: react with "
            "their letters."
            if slot_count_if_unknown
            else " React to vote on the proposed times."
        )
    return face(
        "accent",
        title,
        description=description,
        fields=fields,
        url=link_of(extra),
        footer=POLL_FOOTER,
    )


def closed_poll(embed: discord.Embed, extra: dict) -> discord.Embed:
    """EX-021: the poll once it is decided — relabelled, grey, no legend.

    Built from the message's own embed, so the options stay as the record of
    what the table was asked; only what is now false (the call to vote, the
    reaction legend) goes.
    """
    name = session_name(extra)
    campaign = _campaign(extra)
    title = f"Closed: When should {name} be?"
    if campaign:
        title += f"{SEP}{campaign}"
    decided = when(extra.get("confirmed_time"))
    description = (
        f"Voting has closed: {name} is **{decided}**."
        if decided
        else "Voting has closed."
    )
    description += " Reactions here are no longer counted."
    # Every option stays, including on a poll posted before this shape (its
    # fields were named "🇦 Option A"); only the old instructions, the old
    # link and the link line go, and the link is added back once below.
    dropped = {"How to vote", "Quest Board", "Voting is closed", LINK_FIELD_NAME}
    slot_fields = [(f.name, f.value) for f in embed.fields if f.name not in dropped]
    return face(
        "muted",
        title,
        description=description,
        fields=slot_fields,
        url=link_of(extra),
    )


def time_added(extra: dict, emoji: str, slot_time) -> discord.Embed:
    """EX-020: a time was added to an open vote, as a post of its own.

    The poll itself is rebuilt in place (#371); this says so where people
    will see it, because an edited message two days up the channel is read by
    nobody.
    """
    name = session_name(extra)
    stamp = when(slot_time) or "a new time"
    who = str(extra.get("added_by") or "").strip()
    lead = f"{who} added" if who else "Added:"
    return face(
        "accent",
        f"A time was added{SEP}{name}",
        description=f"{lead} **{emoji} {stamp}**. Votes already cast still count.",
        url=link_of(extra),
        footer=_campaign(extra),
    )


CONFIRMED_FOOTER = "React ✅ if you are in, ❌ if you are not, ❔ if you might."


def confirmed(extra: dict) -> discord.Embed:
    """EX-022: the session is on."""
    name = session_name(extra)
    campaign = _campaign(extra)
    title = f"On: {name}"
    if campaign:
        title += f"{SEP}{campaign}"
    return face(
        "good",
        title,
        fields=[("When", when(extra.get("confirmed_time"))), ("Where", where(extra))],
        url=link_of(extra),
        footer=CONFIRMED_FOOTER,
    )


def reminder_lead(hours_until) -> str:
    """"In an hour", "In 3 hours", "Tomorrow", "In 3 days", "In a week".

    From the campaign's own offsets (never a fixed list: root CLAUDE.md),
    so any offset reads as itself.
    """
    try:
        hours = float(hours_until or 0)
    except (TypeError, ValueError):
        hours = 0.0
    if hours <= 0:
        return "Soon"
    if hours < 1:
        minutes = max(1, round(hours * 60))
        return f"In {minutes} minute{'s' if minutes != 1 else ''}"
    if hours < 1.5:
        return "In an hour"
    if hours < 23.5:
        return f"In {round(hours)} hours"
    days = hours / 24
    if days < 1.5:
        return "Tomorrow"
    if 6.5 <= days < 7.5:
        return "In a week"
    return f"In {round(days)} days"


def reminder(extra: dict) -> discord.Embed:
    """EX-026: a reminder, with who has said they are in.

    On the final reminder only, the backend may add the last approved recap
    and the open threads (#110); both are the campaign's opt-in and both have
    been cleared for the table (D96), so they ride along as wide fields.
    """
    name = session_name(extra)
    recap = str(extra.get("recap_excerpt") or "").strip()
    threads = [str(t) for t in (extra.get("open_threads") or []) if t]
    return face(
        "accent",
        f"{reminder_lead(extra.get('hours_until'))}: {name}",
        fields=[
            ("When", when(extra.get("confirmed_time"), relative=True)),
            ("Where", where(extra)),
            ("Who's in", who_is_in(extra)),
            ("Last time", recap[:1024], True),
            ("Open threads", "\n".join(f"• {t}" for t in threads)[:1024], True),
        ],
        url=link_of(extra),
        footer=_campaign(extra),
    )


def safe_link(url: object, base_urls: tuple[str, ...] | list[str] | None) -> str | None:
    """A backend-supplied link, or None when it cannot be trusted in a post.

    Only ``http(s)``, with a host, no whitespace, control or angle-bracket
    characters, at most 300 characters, and (when ``base_urls`` is given) on the
    host of the configured Quest Board address. Returned wrapped as ``<url>``,
    so it is a link of its own that adjacent text cannot fuse with.
    """
    text = str(url or "")
    if not text.startswith(("https://", "http://")) or len(text) > 300:
        return None
    if re.search(r"[\s\x00-\x1f\x7f<>  ]", text):
        return None
    host = (urlsplit(text).hostname or "").lower()
    if not host:
        return None
    if base_urls is not None:
        allowed = {(urlsplit(str(b)).hostname or "").lower() for b in base_urls}
        if host not in allowed - {""}:
            return None
    return f"<{text}>"


def mention_ids(extra: dict, *, max_mentions: int = 40) -> list[str]:
    """The Discord ids a nudge may mention: digits only, capped, deduplicated."""
    ids: list[str] = []
    for raw in extra.get("discord_user_ids") or []:
        uid = str(raw).strip()
        if uid.isascii() and uid.isdigit() and uid not in ids:
            ids.append(uid)
    return ids[:max_mentions] if max_mentions else ids


def session_label(extra: dict) -> str:
    """"Session 14" from the integer number, else "the session".

    Never the title: a pinging line carries no text a person typed.
    """
    number = extra.get("number")
    if isinstance(number, int) and not isinstance(number, bool) and number > 0:
        return f"Session {number}"
    return "the session"


def _mention_line(extra: dict, max_mentions: int) -> str:
    ids = mention_ids(extra, max_mentions=0)
    mentions = " ".join(f"<@{u}>" for u in ids[:max_mentions])
    if len(ids) > max_mentions:
        mentions += f" and {len(ids) - max_mentions} more"
    return mentions


def nudge_card(extra: dict, *, what: str) -> discord.Embed:
    """The embed that rides with a nudge: which session, and who is not linked.

    Everything a person typed (the session's title, the campaign's name,
    display names) is here and not in the pinging line: an embed's mentions
    ping nobody. *what* is "answered" or "voted".
    """
    title = inert(extra.get("title") or "", limit=100, oneline=True, plain=True)
    session_title = title if title and title != "Untitled Session" else None
    unlinked = [
        inert(n, limit=40, oneline=True, plain=True)
        for n in (extra.get("unlinked_names") or [])
        if n
    ]
    shown = ""
    if unlinked:
        shown = names_list(unlinked[:10])
        if len(unlinked) > 10:
            shown += f" and {len(unlinked) - 10} more"
        shown += ". `/link` connects your account, so your reaction counts."
    return face(
        "accent",
        f"Who hasn't {what}{SEP}{session_label(extra)}",
        description=session_title,
        fields=[("Not linked yet", shown, True)],
        footer=_campaign(extra),
    )


def vote_nudge(
    extra: dict,
    poll_url: str | None = None,
    *,
    max_mentions: int = 40,
    base_urls: tuple[str, ...] | list[str] | None = None,
) -> str:
    """EX-027: one line of mentions saying voting is open, with a way to the poll.

    Plain text, because a mention inside an embed pings nobody. It carries no
    text a person typed: mentions of validated ids, fixed words, the session
    number, a time and links the bot or the backend made (``nudge_card`` holds
    the rest). People who have not linked are named in that card (#392).
    """
    name = session_label(extra)
    mentions = _mention_line(extra, max_mentions)
    closes = epoch(extra.get("closes_at"))
    line = (
        f"Voting on {name} closes <t:{closes}:R>."
        if closes is not None
        else f"Voting on {name} is still open."
    )
    line += " Which times work?"
    if poll_url:
        line += f" [The poll]({poll_url})"
    else:
        target = safe_link(link_of(extra), base_urls)
        if target:
            line += f" Vote in Quest Board: {target}"
    text = f"{mentions} {line}" if mentions else line
    return text[:2000]


def rsvp_nudge(
    extra: dict,
    *,
    max_mentions: int = 40,
    base_urls: tuple[str, ...] | list[str] | None = None,
) -> str:
    """D302, D303: one line of mentions asking who has not answered "Are you in?".

    Plain text, so the mentions ping, and so carrying nothing a person typed:
    validated ids, fixed words, the session number, a Discord timestamp (each
    reader sees their own zone) and the backend's link. The way to answer is
    the confirmed post's own, in the same words (``CONFIRMED_FOOTER``): the bot
    puts the same three reactions on this message and counts them the same way.
    The title, campaign and unlinked names are in ``nudge_card``.
    """
    mentions = _mention_line(extra, max_mentions)
    stamp = epoch(extra.get("confirmed_time"))
    line = f"Are you in for {session_label(extra)}"
    line += f", <t:{stamp}:F>?" if stamp is not None else "?"
    line += f" {CONFIRMED_FOOTER}"
    target = safe_link(link_of(extra), base_urls)
    if target:
        line += f" Session page: {target}"
    text = f"{mentions} {line}" if mentions else line
    return text[:2000]


def cancelled(extra: dict) -> discord.Embed:
    """EX-028: cancelled, by whom, and why when the GM said (D101)."""
    name = session_name(extra)
    who = str(extra.get("cancelled_by") or "").strip()
    reason = str(extra.get("reason") or "").strip()
    stamp = when(extra.get("confirmed_time"))
    sentence = f"{who} cancelled {name}" if who else f"{_cap(name)} is cancelled"
    if stamp:
        sentence += f", planned for {stamp}"
    sentence += f": “{reason}”" if reason else "."
    return face(
        "muted",
        f"Cancelled: {name}",
        description=sentence,
        url=link_of(extra),
        footer=_campaign(extra),
    )


def played(extra: dict, summary_status: str | None = None) -> discord.Embed:
    """EX-029: played, how long, and what happens to the summary (D96).

    The summary reaches Discord only once a GM has approved it, and this says
    so rather than promising it "when it is ready". Nothing is said about a
    summary when there is no recording and none is waiting: a session played
    without the bot has nothing to follow.
    """
    name = session_name(extra)
    length = duration_phrase(extra.get("duration_s"))
    parts = []
    if length:
        parts.append(f"{_cap(length)}.")
    if summary_status == "approved":
        parts.append("Its summary is in Quest Board.")
    elif length or summary_status == "awaiting_approval":
        parts.append("The summary follows once the GM has approved it.")
    return face(
        "accent",
        f"Played: {name}",
        description=" ".join(parts) or None,
        url=link_of(extra),
        footer=_campaign(extra),
    )


def at_risk(extra: dict) -> discord.Embed:
    """EX-030: short-handed. In a channel only when no GM can be told by DM (D151)."""
    name = session_name(extra)
    likely = extra.get("likely_attendance")
    quorum = extra.get("quorum")
    if likely is not None and quorum is not None:
        description = (
            f"{likely} expected, and the campaign needs {quorum}. The GM decides "
            "whether it goes ahead."
        )
    else:
        description = "Fewer are expected than the campaign needs. The GM decides whether it goes ahead."
    return face(
        "warn",
        f"Short-handed: {name}",
        description=description,
        fields=[("When", when(extra.get("confirmed_time"))), ("Where", where(extra))],
        url=link_of(extra),
        footer=_campaign(extra),
    )


def audio_going(extra: dict) -> discord.Embed:
    """EX-031: a recording about to be deleted for good (#402).

    In a channel only when no GM can be told by DM (D151). It says plainly
    when the audio is the only copy of anything (a failed transcription left
    no transcript).
    """
    name = session_name(extra)
    t = epoch(extra.get("deletion_at"))
    goes = f"goes for good <t:{t}:R>, on <t:{t}:F>" if t is not None else "goes for good soon"
    description = f"{_cap(name)}'s audio is in the bin and {goes}."
    if extra.get("processing_failed"):
        description += (
            " Its transcription failed, so the audio is the only copy of that session."
        )
    description += " A GM can put it back from the session."
    return face(
        "warn",
        f"Audio about to go{SEP}{name}",
        description=description,
        url=link_of(extra),
        footer=_campaign(extra),
    )


def revealed(extra: dict) -> discord.Embed:
    """EX-032: a card the GM revealed — only its player-safe layer."""
    title = str(extra.get("title") or "").strip() or "A card"
    return face(
        "reveal",
        f"Revealed: {title}",
        description=str(extra.get("player_text") or ""),
        url=link_of(extra),
        footer=_campaign(extra),
    )


def handout(extra: dict, *, note: str | None = None) -> discord.Embed:
    """A handout shown to the table or a party (channel), or DMed to named
    people instead (D61, §3.8, lane 8 PR 5, #896's EXT-2 port).

    *note* is the one thing the handler knows that the backend didn't send:
    whether the file could not be attached this time — too large for
    Discord's own cap, or no longer available (revoked, deleted). Nothing
    else here is read from anywhere but ``extra``; the file itself is the
    caller's to attach.
    """
    title = str(extra.get("title") or "").strip() or "A handout"
    return face(
        "reveal",
        f"📎 {title}",
        description=note,
        url=link_of(extra),
        footer=_campaign(extra),
    )


def approved(extra: dict) -> discord.Embed:
    """EX-035: the summary, approved — the only summary post since D96."""
    name = session_name(extra)
    who = str(extra.get("approved_by") or "").strip()
    quote = extra.get("top_quote")
    quote_line = None
    if isinstance(quote, dict) and quote.get("text"):
        speaker = str(quote.get("speaker") or "").strip() or "Unknown"
        quote_line = f"“{quote['text']}” — {speaker}"
    footer = f"Approved by {who}." if who else "Approved by the GM."
    campaign = _campaign(extra)
    if campaign:
        footer = f"{footer}{SEP}{campaign}"
    return face(
        "good",
        f"The summary{SEP}{name}",
        description=str(extra.get("summary") or "").strip() or None,
        fields=[("Quote of the session", quote_line, True)],
        url=link_of(extra),
        footer=footer,
    )


def connected(extra: dict) -> discord.Embed:
    """EX-036: the campaign's "Send a test message", from its settings."""
    who = str(extra.get("sent_by") or "").strip()
    campaign = _campaign(extra)
    lead = f"{who} sent this test." if who else "This is a test."
    tail = (
        f" Posts for {campaign} will arrive in this channel."
        if campaign
        else " Posts for this campaign will arrive in this channel."
    )
    return face("good", "Quest Board is connected", description=lead + tail)


def vote_counts(extra: dict, slots: list[tuple[str, object, int, int]]) -> discord.Embed:
    """EX-037: the count so far. *slots* are ``(emoji, time, yes, maybe)``."""
    name = session_name(extra)
    fields = []
    for emoji, t, yes, maybe in slots:
        value = f"{when(t) or 'A time'}{SEP}**{yes}**"
        if maybe:
            value += f"{SEP}{maybe} maybe"
        fields.append((emoji, value))
    return face(
        "accent",
        f"Votes so far{SEP}{name}",
        fields=fields,
        footer=_campaign(extra),
    )


# ── Direct messages (EXT-4, D152) ─────────────────────────────────────────────

DM_FOOTER = "You get these here because you chose Discord DM in Quest Board → Notifications."


def notification_dm(extra: dict) -> discord.Embed:
    """IS-167: the bell's line, the time, a link — never campaign content (D152)."""
    line = str(extra.get("line") or "Something new in Quest Board")
    campaign = _campaign(extra)
    title = f"{line}{SEP}{campaign}" if campaign and campaign not in line else line
    return face(
        "accent",
        title,
        fields=[("When", when(extra.get("when"))), ("Where", where(extra))],
        url=link_of(extra),
        footer=DM_FOOTER,
    )


# ── Joining a server (EX-017) ─────────────────────────────────────────────────


def welcome(guild_id: int) -> discord.Embed:
    """EX-017: once, for whoever added the bot.

    The server's id is still quoted: a GM without a linked Discord account
    connects the campaign by typing it (D226).
    """
    return face(
        "accent",
        "Quest Board is here",
        description=(
            "To post a campaign's sessions here, a GM connects this server in the "
            "campaign's Settings → Discord. Type `/help` for what I can do."
        ),
        fields=[("This server's ID", f"`{guild_id}`")],
        footer=(
            "Everyone runs /link so their reactions count. New commands can take "
            "up to an hour to appear in Discord."
        ),
    )


# ── Recording (EX-010, EX-013 to EX-015, IS-448) ──────────────────────────────


def recording_label(number, title: str | None) -> str:
    """The session's name for a recording post, from what the bot fetched."""
    return session_name({"number": number, "title": title})


def recording_started(label: str, voice_mention: str, who: str | None = None) -> discord.Embed:
    """EX-010: the announcement, the one thing the group's consent asks for."""
    lead = f"{who} has started recording" if who else "Recording has started"
    return face(
        "live",
        f"● Recording{SEP}{label}",
        description=f"{lead} in {voice_mention}. Each voice is kept as its own track.",
    )


def test_started(who: str | None, campaign: str, voice_mention: str, seconds: int) -> discord.Embed:
    """IS-447: Test the bot's announcement (D124, D171)."""
    person = who or "The GM"
    return face(
        "live",
        f"● Recording a test{SEP}{campaign}",
        description=(
            f"{person} is testing the bot in {voice_mention} for {seconds} seconds. "
            "Nothing from a test reaches the table."
        ),
    )


def test_finished(who: str | None, campaign: str) -> discord.Embed:
    """IS-448: one line, and nothing of what was said."""
    return face(
        "muted",
        f"Test finished{SEP}{campaign}",
        description=f"The results are with {who or 'the GM'} in Quest Board.",
    )


def limit_reached(label: str, hours: int) -> discord.Embed:
    """EX-013: stopped at the server's limit (``MAX_RECORDING_HOURS``).

    The server's, not the campaign's: it is the bot's setting.
    """
    span = f"{hours} hour{'s' if hours != 1 else ''}"
    return face(
        "warn",
        f"Recording stopped{SEP}{label}",
        description=(
            f"It reached {span}, the longest this server records. What was captured "
            "is saved. The GM can start another with `/record start`."
        ),
    )


def recording_saved(label: str, voices: int, duration_s) -> discord.Embed:
    """EX-014: handed over — the one that matters, said plainly (D96)."""
    length = duration_phrase(duration_s)
    lead = voices_phrase(voices) + (f", {length}" if length else "")
    return face(
        "good",
        f"Recording saved{SEP}{label}",
        description=(
            f"{lead}. Quest Board has it, and the summary is posted here once the "
            "GM has approved it."
        ),
    )


def nothing_recorded(label: str) -> discord.Embed:
    """EX-014: nobody spoke, or nothing was captured at all."""
    return face(
        "muted",
        f"Nothing recorded{SEP}{label}",
        description=(
            "Nobody spoke while I was in the voice channel, so there is nothing to "
            "transcribe."
        ),
    )


def not_sent_again(label: str, url: str | None = None) -> discord.Embed:
    """EX-014: the session already has a transcript; this take is kept (#397)."""
    return face(
        "muted",
        f"Not sent again{SEP}{label}",
        description=(
            f"{_cap(label)} already has a transcript, so this recording was kept but "
            "not sent. A GM can use it from the session's page."
        ),
        url=url or None,
    )


def kept_not_sent(label: str) -> discord.Embed:
    """EX-014: Quest Board did not answer; the bot retries by itself (#399).

    The drawing says "as soon as Quest Board is back", but the retry runs
    when the bot next starts (``_retry_pending_handoffs``), so that is what
    this says.
    """
    return face(
        "warn",
        f"Recording kept, not yet sent{SEP}{label}",
        description=(
            "Quest Board did not answer. The audio is safe on the server, and I "
            "will send it again by myself the next time I start."
        ),
    )


def recording_problem(label: str, hint: str) -> discord.Embed:
    """EX-014: the one without a known cause. The exception stays in the log."""
    return face(
        "live",
        f"Recording problem{SEP}{label}",
        description=(
            f"Something went wrong handing the audio over. It is kept on the server. {hint}"
        ),
    )


def recovered(label: str) -> discord.Embed:
    """EX-015: after a restart, the audio was recovered and handed over."""
    return face(
        "good",
        f"Recovered{SEP}{label}",
        description=(
            "I restarted during the session. The audio captured before that was "
            "safe and is being transcribed now."
        ),
    )


def recovered_not_sent(label: str) -> discord.Embed:
    """EX-015: after a restart, the audio is safe but not handed over yet."""
    return face(
        "warn",
        f"Recovered, not yet sent{SEP}{label}",
        description=(
            "I restarted during the session. The audio captured before that is "
            "safe, but Quest Board has not taken it yet. I will keep trying."
        ),
    )


def nothing_to_recover(label: str) -> discord.Embed:
    """EX-015: after a restart, nothing had been captured."""
    return face(
        "muted",
        f"Nothing to recover{SEP}{label}",
        description=(
            "I restarted during the session before anyone had spoken, so there is "
            "nothing to transcribe. The GM can start again with `/record start`."
        ),
    )
