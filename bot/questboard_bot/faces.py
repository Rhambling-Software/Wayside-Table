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

Where text a person wrote may land (#1166). There is no escaping for Discord's
markdown here: it does not converge, so the rules are structural instead.

1. **Plain-text posts that ping** (``vote_nudge``, ``rsvp_nudge``) hold no
   person-written text at all: the session by number, never by title, and
   people who have not linked Discord counted, never named.
2. **Names of people** in a description or a field value go through
   ``plain_name``, an allow-list (letters, digits, spaces, ``' - .``), never
   an escaper.
3. **GM-written prose** in a description or field value (the approved summary,
   the recap excerpt, a cancel reason, handout and reveal text, quest and thread
   titles, a campaign name or a session title that reaches a description) is
   TRUSTED: it is the GM's own post to their own channel and keeps its
   markdown. Only two guards touch it: Discord's length limits, and collapsing
   to one line where the face expects one line.
4. **The link field** is built only from a URL that passes ``safe_url``, the
   one validator the nudge shares; otherwise the field is left off.
5. **Titles and footers** are plain text in Discord, so person-written text
   may stay in them unchanged. That includes the session's own title (#1184,
   D304): an embed title that names a session reads "Session 14 · The
   Lantern Market" (``session_heading``), cut so the whole title fits Discord's 256.
   A description or field still says "Session 14" (``session_name``), and
   rule 1's two lines never carry the title.

``tests/test_faces_text.py`` lists every public function here against these
rules; a new face without a row fails it.
"""

from __future__ import annotations

import unicodedata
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
    if title and title.lower() != "untitled session":
        return title
    return "the session"


#: Discord's limit on an embed's title.
_TITLE_MAX = 256


def session_heading(extra: dict, *, reserve: int = 0) -> str:
    """"Session 14 · The Lantern Market at Dusk" for an embed title (#1184, D304).

    The number and, when the session has a real title, the title after it. The
    title is GM-written text and sits only in an embed title, which Discord
    draws as plain text (rule 5); a description or field keeps ``session_name``
    (the number), and so do the two pinging lines.

    *reserve* is how many characters of the embed title the face spends on
    everything else ("In an hour: ", the campaign's name). The session's title
    is cut with an ellipsis to fit what is left of Discord's 256, so the kind and
    the number are never the part that goes.

    A title that is the backend's placeholder ("Untitled session", or
    "Session 14" from a backend that sent its fallback name) is no title. With no
    number there is nothing to put a title after: it is ``session_name`` exactly.
    """
    number = extra.get("number")
    if not (isinstance(number, int) and not isinstance(number, bool) and number > 0):
        return session_name(extra)
    base = f"Session {number}"
    return base + title_after(extra, reserve + len(base))


def title_after(extra: dict, reserve: int = 0) -> str:
    """" · The Lantern Market" to put after text that already names the session by
    number, or "" (no number, no real title, or no room). *reserve* is every
    other character of the embed title. For a title whose question must stay on
    the number ("When should Session 14 be? · The Lantern Market · Campaign").
    """
    number = extra.get("number")
    if not (isinstance(number, int) and not isinstance(number, bool) and number > 0):
        return ""
    title = one_line(extra.get("title"))
    if not title or title.lower() == "untitled session" or title == f"Session {number}":
        return ""
    room = _TITLE_MAX - reserve - len(SEP)
    if room < 2:
        return ""
    if len(title) > room:
        title = title[: room - 1].rstrip() + "…"
    return f"{SEP}{title}"


_NAME_KEEP = frozenset("'-. ")
_NAME_MAX = 40


def plain_name(value) -> str:
    """A person's name, reduced to what cannot be read as anything but a name.

    An allow-list, not an escaper (#1166, rule 2): Unicode letters, digits and
    their combining marks, spaces, and ``' - .`` are kept; everything else
    (mentions, brackets, backticks, markdown, control and format characters,
    emoji) is dropped. Whitespace collapses, the result is at most 40
    characters, and nothing left reads "Someone".
    """
    out: list[str] = []
    marks = 0
    for ch in str(value if value is not None else "")[:400].replace("’", "'"):
        if ch.isspace():
            out.append(" ")
            marks = 0
        elif ch in _NAME_KEEP:
            out.append(ch)
            marks = 0
        else:
            kind = unicodedata.category(ch)[0]
            if kind in "LN":
                out.append(ch)
                marks = 0
            elif kind == "M" and out and marks < 3:
                out.append(ch)  # a combining mark, a few per letter at most
                marks += 1
    return " ".join("".join(out).split())[:_NAME_MAX].rstrip() or "Someone"


_STORY_KEEP = frozenset("'-.,–— ")
_STORY_MAX = 120


def story_range(value) -> str:
    """A session's in-world range ("3–5 Mirtul, 1492 DR"), made safe (#126).

    The text is built from names the GM typed into the campaign's calendar
    (months, festival days, the era), so it is treated as person-written text
    on rule 2's terms: an allow-list, never an escaper. Unicode letters, digits
    and their combining marks, spaces and ``' - . , –`` are kept, everything
    else (mentions, brackets, backticks, markdown, control and format
    characters, emoji) is dropped. Whitespace collapses and the result is at
    most 120 characters. Nothing left gives an empty string, and the face then
    leaves the line out.
    """
    out: list[str] = []
    marks = 0
    for ch in str(value if value is not None else "")[:600].replace("’", "'"):
        if ch.isspace():
            out.append(" ")
            marks = 0
        elif ch in _STORY_KEEP:
            out.append(ch)
            marks = 0
        else:
            kind = unicodedata.category(ch)[0]
            if kind in "LN":
                out.append(ch)
                marks = 0
            elif kind == "M" and out and marks < 3:
                out.append(ch)
                marks += 1
    return " ".join("".join(out).split())[:_STORY_MAX].rstrip()


def one_line(text) -> str:
    """GM prose collapsed to a single line (rule 3's second guard)."""
    return " ".join(str(text if text is not None else "").split())


_APP_HOST: str | None = None


def set_app_host(public_url: str | None) -> None:
    """Tell the faces the host Quest Board's links must point at, if known."""
    global _APP_HOST
    try:
        host = (urlsplit(str(public_url or "")).hostname or "").lower()
    except ValueError:
        host = ""
    _APP_HOST = host or None


def safe_url(url, *, host: str | None = None) -> str | None:
    """*url* if it may be put in a post as a link, else None (#1166, rule 4).

    http or https, at most 300 characters, no whitespace or control character,
    none of ``<>()[]``, and, when the bot knows the app's host, that host. The
    URL is never encoded or patched: it passes as it is or not at all.
    """
    value = str(url or "")
    if not value.startswith(("https://", "http://")) or len(value) > 300:
        return None
    if any(c.isspace() or c in "<>()[]" or ord(c) < 32 for c in value):
        return None
    wanted = host if host is not None else _APP_HOST
    if wanted:
        try:
            if (urlsplit(value).hostname or "").lower() != wanted.lower():
                return None
        except ValueError:
            return None
    return value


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


def _in_zone(unix: int, zone) -> str | None:
    """"Monday 22 September at 8:00 pm CEST (<t:N:t> your time)", or None.

    The campaign's own zone named by its abbreviation (a numeric one reads
    ``UTC+3``), with Discord's local time beside it for anyone elsewhere. The
    zone name is resolved, never printed; a missing, unknown or hostile one
    gives None and the caller falls back to Discord's own timestamp.
    """
    try:
        from zoneinfo import ZoneInfo

        local = datetime.fromtimestamp(unix, ZoneInfo(str(zone)))
        abbr = local.tzname() or ""
        if not abbr or abbr[0] in "+-":
            offset = local.utcoffset()
            minutes = int(offset.total_seconds() // 60) if offset else 0
            sign = "+" if minutes >= 0 else "-"
            hours, mins = divmod(abs(minutes), 60)
            abbr = f"UTC{sign}{hours}" + (f":{mins:02d}" if mins else "")
        weekday = (
            "Monday Tuesday Wednesday Thursday Friday Saturday Sunday".split()
        )[local.weekday()]
        month = (
            "January February March April May June July August September "
            "October November December"
        ).split()[local.month - 1]
        return (
            f"{weekday} {local.day} {month} at {local.hour % 12 or 12}:"
            f"{local.minute:02d} {'am' if local.hour < 12 else 'pm'} {abbr} "
            f"(<t:{unix}:t> your time)"
        )
    except Exception:  # noqa: BLE001 - missing, unknown or hostile zone
        return None


def when(value, *, relative: bool = False, zone=None) -> str | None:
    """A session time, or None.

    With the campaign's *zone* (an IANA name from the event's ``timezone``)
    it reads in that zone with Discord's local time beside it (#1167);
    without one, or with one that does not resolve, a Discord timestamp
    ("Monday, 22 September 2026 20:00") that each reader sees in their own.
    With *relative*, "· **in 3 days**" follows it, which Discord keeps up to
    date by itself.
    """
    t = epoch(value)
    if t is None:
        return None
    text = _in_zone(t, zone) or f"<t:{t}:F>"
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
        url = safe_url(extra.get(key))
        if url:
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
    """"Priya, Marcus, Tomás", each name through ``plain_name``."""
    return ", ".join(plain_name(n) for n in names if n)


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
        description=description or None,
        color=TONES[tone],
    )
    for entry in fields or []:
        name, value = entry[0], entry[1]
        wide = bool(entry[2]) if len(entry) > 2 else False
        if value in (None, ""):
            continue
        embed.add_field(name=name, value=str(value), inline=not wide)
    link = safe_url(url)
    if link:
        embed.add_field(name=LINK_FIELD_NAME, value=f"[{link_text}]({link})", inline=False)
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
    "React with every time that works. Taking a reaction off means that time doesn't. Maybe? Answer in Quest Board."
)


#: The field a one-shot's premise is posted under (#1519).
PREMISE_FIELD = "The premise"


def premise_of(extra: dict) -> str | None:
    """A one-shot's premise as the backend sent it (``extra["premise"]``),
    trimmed to fit a field; None for anything else, so the field falls away."""
    text = str(extra.get("premise") or "").strip()
    if not text:
        return None
    return text if len(text) <= 1024 else text[:1023].rstrip() + "…"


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
    campaign = _campaign(extra)
    tail = f"{SEP}{campaign}" if campaign else ""
    question = f"When should {session_name(extra)} be?"
    title = question + title_after(extra, len(question) + len(tail)) + tail
    description = "Vote for every time that works."
    closes = epoch(extra.get("closes_at"))
    if closes is not None:
        description += f" Voting closes <t:{closes}:R>."
    # One slot per line, wide, each with the campaign's zone and the reader's
    # own time in brackets: about 70 characters a line, so even ten slots are
    # under 800 characters and far inside Discord's field and embed limits.
    zone = extra.get("timezone")
    fields = [(emoji, when(t, zone=zone), True) for emoji, t in slots]
    # A one-shot's first session carries its premise, the campaign's pitch (#1519).
    fields.append((PREMISE_FIELD, premise_of(extra), True))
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
    tail = f"{SEP}{campaign}" if campaign else ""
    question = f"Closed: When should {name} be?"
    title = question + title_after(extra, len(question) + len(tail)) + tail
    decided = when(extra.get("confirmed_time"), zone=extra.get("timezone"))
    description = (
        f"Voting has closed: {name} is **{decided}**."
        if decided
        else "Voting has closed."
    )
    description += " Quest Board no longer counts reactions here."
    # Every option stays, including on a poll posted before this shape (its
    # fields were named "🇦 Option A"); only the old instructions, the old
    # link and the link line go, and the link is added back once below.
    dropped = {"How to vote", "Quest Board", "Voting is closed", LINK_FIELD_NAME}
    slot_fields = [
        (f.name, f.value, not f.inline) for f in embed.fields if f.name not in dropped
    ]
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
    stamp = when(slot_time, zone=extra.get("timezone")) or "a new time"
    who = plain_name(extra["added_by"]) if str(extra.get("added_by") or "").strip() else ""
    lead = f"{who} added" if who else "Added:"
    return face(
        "accent",
        f"A time was added{SEP}"
        + session_heading(extra, reserve=len(f"A time was added{SEP}")),
        description=f"{lead} **{emoji} {stamp}**. Votes already cast still count.",
        url=link_of(extra),
        footer=_campaign(extra),
    )


CONFIRMED_FOOTER = "React ✅ if you're in, ❌ if you're not, ❔ if you might."


def confirmed(extra: dict) -> discord.Embed:
    """EX-022: the session is on."""
    campaign = _campaign(extra)
    tail = f"{SEP}{campaign}" if campaign else ""
    title = f"On: {session_heading(extra, reserve=len('On: ') + len(tail))}{tail}"
    return face(
        "good",
        title,
        fields=[
            ("When", when(extra.get("confirmed_time"), zone=extra.get("timezone"))),
            ("Where", where(extra)),
            (PREMISE_FIELD, premise_of(extra), True),
        ],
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
        return "In 1 hour"
    if hours < 23.5:
        return f"In {round(hours)} hours"
    days = hours / 24
    if days < 1.5:
        return "Tomorrow"
    if 6.5 <= days < 7.5:
        return "In 1 week"
    return f"In {round(days)} days"


def reminder(extra: dict) -> discord.Embed:
    """EX-026: a reminder, with who has said they are in.

    On the final reminder only, the backend may add the last approved recap
    and the open threads (#110); both are the campaign's opt-in and both have
    been cleared for the table (D96), so they ride along as wide fields.
    """
    lead = f"{reminder_lead(extra.get('hours_until'))}: "
    recap = str(extra.get("recap_excerpt") or "").strip()
    threads = [one_line(t) for t in (extra.get("open_threads") or []) if t]
    return face(
        "accent",
        lead + session_heading(extra, reserve=len(lead)),
        fields=[
            (
                "When",
                when(extra.get("confirmed_time"), relative=True, zone=extra.get("timezone")),
            ),
            ("Where", where(extra)),
            ("Who's in", who_is_in(extra)),
            ("Last time", recap[:1024], True),
            ("Open threads", "\n".join(f"• {t}" for t in threads)[:1024], True),
        ],
        url=link_of(extra),
        footer=_campaign(extra),
    )


def _numbered(extra: dict) -> str:
    """"Session 14", or "the next session": the number, never a title (rule 1)."""
    number = extra.get("number")
    if isinstance(number, int) and not isinstance(number, bool) and number > 0:
        return f"Session {number}"
    return "the next session"


def _mentions(extra: dict, limit: int) -> str:
    """``<@id> <@id> and 3 more`` from the all-digit ids in ``discord_user_ids``."""
    ids: list[str] = []
    for raw in extra.get("discord_user_ids") or []:
        uid = str(raw)
        if uid.isascii() and uid.isdigit() and uid not in ids:
            ids.append(uid)
    mentions = " ".join(f"<@{u}>" for u in ids[:limit])
    if len(ids) > limit:
        mentions += f" and {len(ids) - limit} more"
    return mentions


def vote_nudge(extra: dict, poll_url: str | None = None, *, max_mentions: int = 40) -> str:
    """EX-027: one line naming who has not voted, with a way to the poll.

    Plain text, not an embed, because a mention inside an embed pings nobody.
    It holds no text a person typed (#1166, rule 1): the session by number,
    never its title, and people who have not linked their Discord are counted,
    not named, with the one thing that fixes it (#392).
    """
    name = _numbered(extra)
    unlinked = len([n for n in (extra.get("unlinked_names") or []) if n])
    mentions = _mentions(extra, max_mentions)
    closes = epoch(extra.get("closes_at"))
    line = (
        f"Voting on {name} closes <t:{closes}:R>."
        if closes is not None
        else f"Voting on {name} is still open."
    )
    line += " Which times work?"
    target = poll_url or link_of(extra)
    if target:
        label = "The poll" if poll_url else "Vote in Quest Board"
        line += f" [{label}]({target})"
    text = f"{mentions} {line}" if mentions else line
    if unlinked:
        who = "1 other hasn't" if unlinked == 1 else f"{unlinked} others haven't"
        text += (
            f"\n{who} linked Discord: `/link` connects your account, so your reactions count."
        )
    return text[:2000]


#: The most the nudge will say it could not ping; past it, "N+".
_UNLINKED_CAP = 99


def _unlinked_count(value: object) -> int:
    """A count the backend sent, or 0 when it is not a non-negative int.

    A bool is an int in Python and is not a count; a string, a float and a
    negative number are not either. Nothing is parsed out of text.
    """
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        return 0
    return value


def rsvp_nudge(extra: dict) -> str:
    """D302, D303: one plain line asking who has not answered "Are you in?".

    It holds no text a person typed: not the title, not the campaign's name, not
    a display name, and none of those is read here. It is built from mentions of
    Discord ids that are all digits, fixed words, the session number as an int,
    the time in the campaign's zone with a Discord timestamp beside it (each
    reader sees their own) and the backend's session link when it passes
    ``safe_url``, wrapped as ``<url>``. A link that does not is left off and the
    line is still sent. The answer is the confirmed post's own, in the same
    words: the bot puts the same three reactions on this message and counts
    them the same way. People who have not linked Discord are counted, never
    named, in the vote reminder's own words (``unlinked_count``, an int the
    backend sends; anything else is ignored, and the count stops at 99+).
    """
    mentions = _mentions(extra, 40)
    session = _numbered(extra)
    stamp = when(extra.get("confirmed_time"), zone=extra.get("timezone"))
    line = f"Are you in for {session}" + (f", {stamp}?" if stamp else "?")
    line += f" {CONFIRMED_FOOTER}"
    url = safe_url(extra.get("session_url"))
    if url:
        line += f" Answer here: <{url}>"
    text = f"{mentions} {line}" if mentions else line
    unlinked = _unlinked_count(extra.get("unlinked_count"))
    if unlinked:
        if unlinked == 1:
            who = "1 other hasn't"
        elif unlinked > _UNLINKED_CAP:
            who = f"{_UNLINKED_CAP}+ others haven't"
        else:
            who = f"{unlinked} others haven't"
        text += (
            f"\n{who} linked Discord: `/link` connects your account, so your reactions count."
        )
    return text


def cancelled(extra: dict) -> discord.Embed:
    """EX-028: cancelled, by whom, and why when the GM said (D101)."""
    name = session_name(extra)
    who = plain_name(extra["cancelled_by"]) if str(extra.get("cancelled_by") or "").strip() else ""
    reason = one_line(extra.get("reason"))
    stamp = when(extra.get("confirmed_time"), zone=extra.get("timezone"))
    sentence = f"{who} canceled {name}" if who else f"{_cap(name)} is canceled"
    if stamp:
        sentence += f", planned for {stamp}"
    sentence += f": “{reason}”" if reason else "."
    return face(
        "muted",
        "Cancelled: " + session_heading(extra, reserve=len("Cancelled: ")),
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
    length = duration_phrase(extra.get("duration_s"))
    parts = []
    if length:
        parts.append(f"{_cap(length)}.")
    if summary_status == "approved":
        parts.append("Its summary is in Quest Board.")
    elif length or summary_status == "awaiting_approval":
        parts.append("The summary follows once the GM has approved it.")
    paragraphs = [" ".join(parts)] if parts else []
    url = link_of(extra)
    ask, home = stars_wishes(extra.get("stars_wishes"))
    if ask:
        # The one link goes where the answering is done (#1255). Just after a
        # session its page has nothing new for a player: the summary waits on
        # the GM (D96), and Home links to the session anyway.
        paragraphs.append(ask)
        url = home
    return face(
        "accent",
        "Played: " + session_heading(extra, reserve=len("Played: ")),
        description="\n\n".join(paragraphs) or None,
        url=url,
        footer=_campaign(extra),
    )


def stars_wishes(ask) -> tuple[str | None, str | None]:
    """The star-and-wish line for "Played", and Home's link (#1255).

    ``(None, None)`` unless the backend sent the block with a link this post
    may carry: Home is where the answering is done, so an ask with nowhere to
    answer it is not made. The GM's name is :func:`plain_name`'d, and left out
    when there is none (#644 allows a campaign with no GM).
    """
    if not isinstance(ask, dict):
        return None, None
    home = safe_url(ask.get("url"))
    if not home:
        return None, None
    who = f" for {plain_name(ask['gm_name'])}" if ask.get("gm_name") else ""
    line = f"**What went well, and what would you change?** Write 1 line each{who}."
    closes = epoch(ask.get("closes_at"))
    if closes is not None:
        line += f" It’s on your Home page in Quest Board, and closes <t:{closes}:R>."
    else:
        line += " It’s on your Home page in Quest Board."
    return line, home


def at_risk(extra: dict) -> discord.Embed:
    """EX-030: short-handed. In a channel only when no GM can be told by DM (D151)."""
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
        "Short-handed: " + session_heading(extra, reserve=len("Short-handed: ")),
        description=description,
        fields=[
            ("When", when(extra.get("confirmed_time"), zone=extra.get("timezone"))),
            ("Where", where(extra)),
        ],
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
    goes = f"Quest Board deletes it <t:{t}:R>, on <t:{t}:F>" if t is not None else "Quest Board deletes it soon"
    description = f"{_cap(name)}'s audio is in the trash, and {goes}."
    if extra.get("processing_failed"):
        description += (
            " Its transcription failed, so the audio is the only copy of that session."
        )
    description += " A GM can restore it from the session page."
    return face(
        "warn",
        f"Audio about to go{SEP}"
        + session_heading(extra, reserve=len(f"Audio about to be deleted{SEP}")),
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
    who = str(extra.get("approved_by") or "").strip()
    quote = extra.get("top_quote")
    quote_line = None
    label = "Quote of the session"
    if isinstance(quote, dict) and quote.get("text"):
        # The GM's pick, or the table's, is named for what it is (#1191).
        if quote.get("is_best") is True:
            label = "Line of the night"
        speaker = plain_name(quote["speaker"]) if str(quote.get("speaker") or "").strip() else "Unknown"
        quote_line = f"“{one_line(quote['text'])}” — {speaker}"
    footer = f"Approved by {who}." if who else "Approved by the GM."
    campaign = _campaign(extra)
    if campaign:
        footer = f"{footer}{SEP}{campaign}"
    return face(
        "good",
        f"The summary{SEP}" + session_heading(extra, reserve=len(f"The summary{SEP}")),
        description=str(extra.get("summary") or "").strip() or None,
        fields=[
            # "In the story: 3–5 Mirtul, 1492 DR" (#126, Q186 a), when the
            # session has dates; above the quote, as a fact about the session.
            ("In the story", story_range(extra.get("world_range")), True),
            (label, quote_line, True),
        ],
        url=link_of(extra),
        footer=footer,
    )


def connected(extra: dict) -> discord.Embed:
    """EX-036: the campaign's "Send a test message", from its settings."""
    who = plain_name(extra["sent_by"]) if str(extra.get("sent_by") or "").strip() else ""
    campaign = _campaign(extra)
    lead = f"{who} sent this test." if who else "This is a test."
    tail = (
        f" Posts for {campaign} will arrive here."
        if campaign
        else " Posts for this campaign will arrive here."
    )
    return face("good", "Quest Board is connected", description=lead + tail)


def vote_counts(extra: dict, slots: list[tuple[str, object, int, int]]) -> discord.Embed:
    """EX-037: the count so far. *slots* are ``(emoji, time, yes, maybe)``."""
    fields = []
    for emoji, t, yes, maybe in slots:
        value = f"{when(t, zone=extra.get('timezone')) or 'A time'}{SEP}**{yes}**"
        if maybe:
            value += f"{SEP}{maybe} maybe"
        fields.append((emoji, value))
    return face(
        "accent",
        f"Votes so far{SEP}" + session_heading(extra, reserve=len(f"Votes so far{SEP}")),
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
        fields=[
            ("When", when(extra.get("when"), zone=extra.get("timezone"))),
            ("Where", where(extra)),
        ],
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
            "Everyone runs /link so their reactions count. New commands can take up to 1 hour to appear in Discord."
        ),
    )


# ── Recording (EX-010, EX-013 to EX-015, IS-448) ──────────────────────────────


#: What a recording post's title spends before the session: its longest kind.
_RECORDING_KIND_MAX = len(f"Recording kept, not yet sent{SEP}")


def recording_label(number, title: str | None) -> str:
    """The session's name for a recording post's title, from what the bot
    fetched: "Session 14 · The Lantern Market" (#1184), cut to leave room for the
    longest kind. A description that quotes it uses ``recording_number`` instead.
    """
    return session_heading(
        {"number": number, "title": title}, reserve=_RECORDING_KIND_MAX
    )


def recording_number(label: str) -> str:
    """*label* without its title: "Session 14" for "Session 14 · The Lantern Market"."""
    return label.partition(SEP)[0] if label.startswith("Session ") else label


def recording_started(label: str, voice_mention: str, who: str | None = None) -> discord.Embed:
    """EX-010: the announcement, the one thing the group's consent asks for."""
    lead = f"{plain_name(who)} has started recording" if who else "Recording has started"
    return face(
        "live",
        f"● Recording{SEP}{label}",
        description=f"{lead} in {voice_mention}. Each voice is kept as its own track.",
    )


def test_started(who: str | None, campaign: str, voice_mention: str, seconds: int) -> discord.Embed:
    """IS-447: Test the bot's announcement (D124, D171)."""
    person = plain_name(who) if who else "The GM"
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
        description=f"The results are with {plain_name(who) if who else 'the GM'} in Quest Board.",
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
            f"It reached {span}, the longest this server records. I saved what I captured. The GM can start another with `/record start`."
        ),
    )


def recording_saved(
    label: str, voices: int, duration_s, damaged: list[str] | None = None
) -> discord.Embed:
    """EX-014: handed over — the one that matters, said plainly (D96).

    *damaged* is None when the audio decoded (#1492 follow-up). Otherwise the
    post turns amber and says so while the table is still there: a list of the
    people whose audio broke, or an empty list when it broke for the whole
    recording rather than for anyone in particular.
    """
    length = duration_phrase(duration_s)
    lead = voices_phrase(voices) + (f", {length}" if length else "")
    fields = None
    if damaged is not None:
        fields = [("Check the audio", damaged_audio_sentence(damaged), True)]
    return face(
        "good" if damaged is None else "warn",
        f"Recording saved{SEP}{label}",
        description=(
            f"{lead}. Quest Board has it, and I'll post the summary here once the GM approves it."
        ),
        fields=fields,
    )


def cannot_hear_yet(label: str) -> discord.Embed:
    """#1502: thirty seconds in, the bot still has no voice keys, so nothing
    said is being recorded yet. Text, because a bot without keys can't be
    heard in voice either. The ready chime still plays if the keys come."""
    return face(
        "warn",
        f"Not hearing the voice channel yet{SEP}{label}",
        description=(
            "I've joined, but I'm having trouble hearing the channel, so I haven't recorded anything said so far. Wait for my chime before "
            "you start; if it hasn't played within a minute, stop and start again."
        ),
    )


def audio_trouble(label: str) -> discord.Embed:
    """#1502: the live check says most of the last minute didn't decode."""
    return face(
        "warn",
        f"The audio isn't coming through clearly{SEP}{label}",
        description=(
            "I couldn't decode most of the last minute, so the transcript will be poor. Stop, then run Test the bot before starting again."
        ),
    )


def audio_not_saving(label: str) -> discord.Embed:
    """#1614: audio arrives, but the disk refuses it."""
    return face(
        "warn",
        f"The recording isn't being saved{SEP}{label}",
        description=(
            "I can hear the table, but I can't write the audio to the server's disk, which may be full. I'll keep trying, "
            "and what I saved so far is kept. Tell whoever runs this Quest Board server."
        ),
    )


def recording_rejoined(label: str, away_s: float) -> discord.Embed:
    """D411: the bot lost the voice channel, and is recording again."""
    length = "less than a minute" if away_s < 60 else f"about {duration_phrase(away_s)}"
    return face(
        "warn",
        f"Recording again{SEP}{label}",
        description=(
            f"I lost the connection to the voice channel for {length}. I'm back and recording, but anything said in that time is missing."
        ),
    )


def recording_cut_off(label: str) -> discord.Embed:
    """#1614: the bot is out of the voice channel for good, so the recording ended."""
    return face(
        "warn",
        f"Recording ended early{SEP}{label}",
        description=(
            "I was disconnected from the voice channel, so I stopped recording. I saved what I captured. The GM can start another with `/record start`."
        ),
    )


def damaged_audio_sentence(names: list[str]) -> str:
    """Whose audio didn't come through, and what to do before next time."""
    people = [plain_name(n) for n in names][:4]
    if not people:
        whose = "Much of this recording"
    elif len(people) == 1:
        whose = f"Much of {people[0]}'s audio"
    else:
        whose = f"Much of {', '.join(people[:-1])} and {people[-1]}'s audio"
    return (
        f"{whose} didn't come through clearly, so the transcript may be poor. "
        "Run Test the bot before the next session."
    )


def nothing_recorded(label: str) -> discord.Embed:
    """EX-014: nobody spoke, or nothing was captured at all."""
    return face(
        "muted",
        f"Nothing recorded{SEP}{label}",
        description=(
            "Nobody spoke while I was in the voice channel, so there's nothing to transcribe."
        ),
    )


def not_sent_again(label: str, url: str | None = None) -> discord.Embed:
    """EX-014: the session already has a transcript; this take is kept (#397)."""
    return face(
        "muted",
        f"Not sent again{SEP}{label}",
        description=(
            f"{_cap(recording_number(label))} already has a transcript, so I kept this recording but didn't send it. A GM can use it from the session's page."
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
            "Quest Board didn't answer. The audio is safe on the server, and I'll send it again the next time I start."
        ),
    )


def recording_problem(label: str, hint: str) -> discord.Embed:
    """EX-014: the one without a known cause. The exception stays in the log."""
    return face(
        "live",
        f"Recording problem{SEP}{label}",
        description=(
            f"Something went wrong while I handed the audio to Quest Board. It's safe on the server. {hint}"
        ),
    )


def recovered(label: str) -> discord.Embed:
    """EX-015: after a restart, the audio was recovered and handed over."""
    return face(
        "good",
        f"Recovered{SEP}{label}",
        description=(
            "I restarted during the session. The audio I captured before that is safe, and Quest Board is transcribing it now."
        ),
    )


def recovered_not_sent(label: str) -> discord.Embed:
    """EX-015: after a restart, the audio is safe but not handed over yet."""
    return face(
        "warn",
        f"Recovered, not yet sent{SEP}{label}",
        description=(
            "I restarted during the session. The audio I captured before that is safe, but Quest Board hasn't taken it yet. I'll keep trying."
        ),
    )


def nothing_to_recover(label: str) -> discord.Embed:
    """EX-015: after a restart, nothing had been captured."""
    return face(
        "muted",
        f"Nothing to recover{SEP}{label}",
        description=(
            "I restarted during the session before anyone had spoken, so there's nothing to transcribe. The GM can start again with `/record start`."
        ),
    )
