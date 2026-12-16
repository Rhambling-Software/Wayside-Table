"""This week, in one response (#729, lane 3: CAMP-1).

CAMP-1 is the page a campaign is opened on, and it had no endpoint of its own:
drawn from what existed it is the next session, the RSVP roster, the at-risk
evaluation, the vote's options, the last session played, and — for a GM — the
waiting title suggestions and what is on the prep sheet. Five or six requests
before the page can say anything. Home was given the same treatment in lane 1
(``GET /api/me/home``), so an aggregate here is the house pattern rather than a
novelty.

The drawing's caption is the specification: *"It answers three questions in the
order people ask them: when, who is coming, and what still needs doing."* This
model is those three, in that order — ``session``, ``roster``, ``gm``.

Three rules, all of them inherited:

**Nothing here is new.** Every field is a fact some other endpoint already
tells a member of this campaign. The aggregate exists to save requests, not to
publish anything.

**Nothing GM-only is in the common part.** Prep and the waiting title
suggestions are in ``gm``, which is ``null`` for a player — not an empty
object, and not a set of nulls a player could count.

**Nothing derivable is repeated.** The tally ("5 of 6 have answered") and the
reader's own answer are both the roster read one way; they are not fields,
because two copies of a fact can disagree and one cannot.

What is deliberately *not* here, and why:

* **The campaign itself** — its name, system, description and time zone are
  ``GET /api/campaigns/{id}``, which this page already asks for. D45 put the
  About card on this page; it did not make it this endpoint's.
* **The whole "Previously on" recap.** ``last_time`` carries its first
  sentence, the same line Home's card shows. The full recap and the open loops
  are ``GET /api/sessions/{id}/shelf/cold-open``, which is already
  member-readable (#388).
* **Whether the bot is recording.** That is ``GET /api/campaigns/{id}/live``,
  which is polled every few seconds off a Redis cache; this page is not, and a
  second answer to the same question would be stale half the time.
"""

import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

from app.models.campaign import MemberRole
from app.schemas.home import HomeLastTime, HomeVote


class ThisWeekSession(BaseModel):
    """The one session this week is about, chosen exactly as Home chooses it.

    Being played now beats the next confirmed one, which beats an open vote
    (``home_service.pick_this_week``). ``null`` on the endpoint when the
    campaign has none of the three — a brand-new campaign, or one that is
    archived, whose page says "Nothing scheduled yet" rather than erroring.
    """

    id: uuid.UUID
    # "Session 14" (#760, D86).
    number: int | None = None
    title: str | None = None
    status: str
    scheduling_mode: str
    confirmed_time: datetime | None = None
    end_time: datetime | None = None
    # The campaign's zone, not the reader's. D17 draws one time and it is the
    # reader's own — but the reconciliation line ("the table calls this
    # Monday's session") needs to know which day the table is calling it, and
    # that is this. Null when the campaign has not set one.
    timezone: str | None = None
    live: bool = False
    vote: HomeVote | None = None


class ThisWeekRsvp(BaseModel):
    """One member's row in the roster: who they are, and whether they are in.

    ``status`` is ``null`` for somebody who has not answered, which is not the
    same as "no" and is drawn differently — a GM chasing an answer has to be
    able to tell the two apart.

    The name fields are both here because the drawing prints the *character*
    for a player and the *person* for the GM, who has none: the page picks, and
    both facts are already on the member.
    """

    user_id: uuid.UUID
    display_name: str
    pronouns: str | None = None
    role: MemberRole
    character_name: str | None = None
    character_pronouns: str | None = None
    status: Literal["yes", "maybe", "no"] | None = None
    responded_at: datetime | None = None


class ThisWeekAtRisk(BaseModel):
    """Present only when the session is actually at risk.

    The same evaluation the at-risk Discord warning is sent on
    (``availability_service.evaluate_session_at_risk``), so the page and the
    warning cannot disagree about whether a session is in trouble. Absent —
    ``null`` — when the campaign has set no quorum, which is the default and
    means the feature is off.
    """

    likely_attendance: int
    quorum_min_players: int


class ThisWeekPrep(BaseModel):
    """What is on the prep sheet for this session, for the GM's "Continue".

    The GM's beat notes, the Workbench results kept against the session, and
    the cards on its shelf; and, since the prep sheet (lane 6), the drawn
    sub-line's own words, counted as Planning's Sessions ahead counts them
    (``planning_service.sheet_stats``): ``beats`` (the non-blank lines of the
    beat notes), whether ``plan_drafted``, and whether the sheet has been
    saved yet (``has_sheet``: "Continue" rather than "Start its sheet"). The
    sheet lives at the session's own address, so it needs no id of its own.
    """

    has_beat_notes: bool = False
    generation_results: int = 0
    shelf_cards: int = 0
    beats: int = 0
    plan_drafted: bool = False
    has_sheet: bool = False


class ThisWeekGm(BaseModel):
    """The parts of the page that are the GM's alone. ``null`` for a player."""

    # How many pre-generated next-session titles are waiting — the "Ideas from
    # Session 13 are waiting" behind Name it
    # (``campaigns.next_session_title_suggestions``).
    title_suggestions: int = 0
    prep: ThisWeekPrep | None = None
    # Whether this campaign has ever had a session at all, in any state. The
    # last tick of the getting-started checklist, and the one item on it that
    # cannot be read off the campaign or the roster. False is what makes the
    # page the checklist rather than a session.
    has_any_session: bool = False
    # What the GM's "Remind who hasn't answered" button needs (#1158, D302):
    # when the last reminder of the page's session went (the 12-hour limit is
    # shown from it), and how many players are unanswered, counted as the
    # reminder itself counts them (a GM and a member who muted the campaign are
    # not). 0 for a session that is not confirmed. A player's payload has
    # neither: ``gm`` is null for them.
    rsvp_nudged_at: datetime | None = None
    unanswered_players: int = 0


class ThisWeekLine(BaseModel):
    """A highlight as the one-shot page shows it: a quote has a speaker, a
    moment has only when it happened."""

    kind: str
    speaker: str | None = None
    text: str
    timestamp_ref: str | None = None


class ThisWeekOneShotSession(BaseModel):
    """One played session of a one-shot (#1529, D381).

    Before the GM approves it, only the fact that it was played is here:
    ``approved`` is false and the recap, the line and the highlights are empty,
    so the page says the recap is on its way. Highlights are drafts until
    approval (D96), and the page holds the recap back with them.
    """

    session_id: uuid.UUID
    number: int | None = None
    title: str | None = None
    played_at: datetime | None = None
    approved: bool = False
    # The recap's first sentence, as ``last_time`` and Home carry it.
    recap_line: str | None = None
    has_summary: bool = False
    line_of_the_night: ThisWeekLine | None = None
    # Every other approved highlight, quotes first, in the order they were
    # found; the line of the night is not repeated here.
    highlights: list[ThisWeekLine] = Field(default_factory=list)


class ThisWeekOneShot(BaseModel):
    """A one-shot that has been played and has nothing scheduled (#1529, D381).

    The page shows how it went instead of "Nothing scheduled yet". ``null`` on
    the endpoint for every long campaign, for a one-shot with something
    scheduled, and for one not yet played.
    """

    # Oldest first: the page lists them in the order they were played.
    sessions: list[ThisWeekOneShotSession]
    # Who played: the members recorded as attending any of the sessions, or
    # null when no attendance was ever recorded, and the page then names every
    # player on the roster.
    played_by: list[uuid.UUID] | None = None


class ThisWeekResponse(BaseModel):
    """``GET /api/campaigns/{id}/this-week``."""

    session: ThisWeekSession | None = None
    # Every member of the campaign, answered or not — which is why it is the
    # membership read, not the answers. Empty only for a campaign with no
    # members, which cannot happen.
    roster: list[ThisWeekRsvp] = Field(default_factory=list)
    at_risk: ThisWeekAtRisk | None = None
    last_time: HomeLastTime | None = None
    gm: ThisWeekGm | None = None
    # A played one-shot with nothing scheduled (#1529): how it went.
    one_shot: ThisWeekOneShot | None = None
