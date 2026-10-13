"""A quest's details in a campaign's export, and back in on import (#991;
export schema 17).

A quest is a wiki page of kind ``quest`` with one ``quest_details`` row and
its objectives (:mod:`app.models.quest`). The page has always travelled; the
row had not, so a quest came back as a plain page: no status, no giver, no
reward, no objectives, and nothing in the quest log, which lists the pages
that *have* details.

**Where it is in the file.** Under ``quest`` on the page's own object, in
``lore_entries`` or, for a page in the bin, in ``wiki_bin.pages``. So a quest
whose page is binned travels with its page into the bin (#1009), a page has
one ``quest`` and never two, and there is no second list of keys to disagree
with the first.

**What goes out**

* ``status``, ``main``, ``giver_note`` and ``reward``, as they are.
* **The giver, the sessions it started and ended in, and its story arc**, by
  the file's own keys. A giver in the bin is still named (the bin's pages are
  in the file): the pointer is kept and finds no page while the page is
  binned, which is how a fact that names a binned page behaves.
* **Who posted the rumour it was made from** (D196), as the member's key and
  name.
* **Every objective**, in order, with the session it was done in, its note,
  and its own audience: by kind, with the people a ``chosen`` or ``mine`` one
  names as member keys.

**What comes back in**

* The facts follow the page: whoever may read the page reads its status, its
  giver's note and its reward, in the old campaign and in the new one. The
  page's audience is narrowed by the page's own import, so nothing here has
  to be.
* **An objective keeps its audience only if it was the table's or the main
  party's.** A hidden one (GMs only) comes back hidden; one for named
  people, or for one person, comes back as **the GMs'** (D263): nobody it
  names has an account in the new campaign, and an import never shows
  anybody what they could not see before.
* A key that names nothing comes back as no link, never as a guess.
* **Who posted it does not come back**: the column is an account's id, and a
  member arrives as a placeholder with none. The name stays in the file.

**What does not travel**: ``legacy_plot_thread_id``, which is the upgrade's
own bookkeeping and names a row of a table the file never held.

**The readable half.** A quest's Markdown file under ``wiki/`` gains a
``## Quest`` section: :func:`export_quests` hands back its lines. It is the
GM's own export, so every objective is there, and one the table cannot read
says so, as a fact with a narrower audience does. A giver in the bin is not
named in it: nothing in the bin is in a file a person reads.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased, selectinload

from app.models.audience import (
    AUDIENCE_GM,
    AUDIENCE_PARTY,
    AUDIENCE_TABLE,
)
from app.models.campaign_character import CampaignCharacter
from app.models.lore_entry import LoreEntry
from app.models.plot_thread import QuestStatus
from app.models.quest import QuestDetails, QuestObjective
from app.models.user import User
from app.services import archive_json as J
from app.services.session_label import display_title

#: An objective's audiences an import keeps as they are; any other becomes
#: the GMs'.
KEPT_ON_IMPORT = (AUDIENCE_TABLE, AUDIENCE_PARTY)

#: The most the quest's own form lets a GM write (``QuestDetailsUpdate`` and
#: ``QuestObjectiveIn`` in ``app.routers.campaigns``; a test holds them
#: equal). Every quest an export carries is within them, so a file past one
#: was made by hand, and would come in as a quest no GM could then save.
OBJECTIVES_MAX = 50
OBJECTIVE_TEXT_MAX = 1000
OBJECTIVE_NOTE_MAX = 2000
GIVER_NOTE_MAX = 1000
REWARD_MAX = 2000


def _at_most(value: str | None, limit: int, what: str) -> str | None:
    if value is not None and len(value) > limit:
        raise J.Refused(f"{what} is longer than {limit} characters.")
    return value


# ── Export ───────────────────────────────────────────────────────────────────


Carried = aliased(LoreEntry)


def _on_the_way_out(campaign_id: uuid.UUID) -> tuple:
    """The pages the file carries (``lore_key``): the campaign's own, live or
    in the bin, but not a proposal. Said as a join, not a list of their ids,
    which would carry an argument a page (#1113)."""
    return (
        LoreEntry.campaign_id == campaign_id,
        LoreEntry.proposed_by_bot == False,  # noqa: E712
    )


async def export_quests(
    db: AsyncSession,
    campaign_id: uuid.UUID,
    *,
    sessions: list,
    lore_key: dict[uuid.UUID, str],
    session_key: dict[uuid.UUID, str],
    member_key: dict[uuid.UUID, str],
    arc_key: dict[uuid.UUID, str],
) -> tuple[dict[uuid.UUID, dict], dict[uuid.UUID, list[str]]]:
    """``({page id: its "quest" object}, {page id: its Markdown lines})`` for
    every page the file carries that has quest details.

    *lore_key* names the live pages and the ones in the bin (#1009); the
    Markdown is asked for only for the live ones.
    """
    if not lore_key:
        return {}, {}
    details = (
        await db.scalars(
            select(QuestDetails)
            .options(
                selectinload(QuestDetails.objectives).selectinload(
                    QuestObjective.audience_people
                )
            )
            .join(LoreEntry, LoreEntry.id == QuestDetails.lore_entry_id)
            .where(*_on_the_way_out(campaign_id))
            .order_by(QuestDetails.lore_entry_id)
        )
    ).all()
    if not details:
        return {}, {}

    characters = {
        c.id: c
        for c in (
            await db.scalars(
                select(CampaignCharacter).where(
                    CampaignCharacter.campaign_id == campaign_id
                )
            )
        ).all()
    }
    posters = (
        select(QuestDetails.posted_by_user_id)
        .join(LoreEntry, LoreEntry.id == QuestDetails.lore_entry_id)
        .where(*_on_the_way_out(campaign_id))
    )
    names = {
        u.id: u.effective_display_name
        for u in (await db.scalars(select(User).where(User.id.in_(posters)))).all()
    }
    # The givers that are live pages, by name, for the Markdown only. The
    # GM's own file: the true title, as the page's own file has.
    giver_ids = (
        select(QuestDetails.giver_entry_id)
        .join(Carried, Carried.id == QuestDetails.lore_entry_id)
        .where(
            Carried.campaign_id == campaign_id,
            Carried.proposed_by_bot == False,  # noqa: E712
            QuestDetails.giver_entry_id.is_not(None),
        )
    )
    giver_title = {
        row.id: row.title
        for row in await db.execute(
            select(LoreEntry.id, LoreEntry.title).where(
                LoreEntry.id.in_(giver_ids),
                LoreEntry.campaign_id == campaign_id,
                LoreEntry.deleted_at.is_(None),
            )
        )
    }
    session_title = {s.id: display_title(s) for s in sessions}

    def audience(objective: QuestObjective) -> dict:
        named = [p.user_id for p in objective.audience_people if p.user_id is not None]
        if objective.audience_user_id is not None:
            named.append(objective.audience_user_id)
        return {
            "kind": objective.audience_kind,
            "member_keys": sorted({member_key[u] for u in named if u in member_key}),
            "characters": [
                {
                    "member_key": member_key.get(characters[p.character_id].user_id),
                    "name": characters[p.character_id].name,
                }
                for p in objective.audience_people
                if p.character_id is not None and p.character_id in characters
            ],
        }

    out: dict[uuid.UUID, dict] = {}
    readable: dict[uuid.UUID, list[str]] = {}
    for d in details:
        status = d.status.value if hasattr(d.status, "value") else str(d.status)
        out[d.lore_entry_id] = {
            "status": status,
            "main": bool(d.main),
            "giver_lore_key": lore_key.get(d.giver_entry_id),
            "giver_note": d.giver_note,
            "reward": d.reward,
            "started_session_key": session_key.get(d.started_session_id),
            "ended_session_key": session_key.get(d.ended_session_id),
            "arc_key": arc_key.get(d.arc_id),
            "posted_by": {
                "member_key": member_key.get(d.posted_by_user_id),
                "name": names.get(d.posted_by_user_id) or "Deleted user",
            }
            if d.posted_by_user_id is not None
            else None,
            "objectives": [
                {
                    "text": o.text,
                    "note": o.note,
                    "done_session_key": session_key.get(o.done_session_id),
                    "audience": audience(o),
                }
                for o in d.objectives
            ],
        }

        lines = ["", "## Quest", "", f"- **Status:** {status}"]
        lines.append("- **Main quest**" if d.main else "- **Side quest**")
        if d.giver_entry_id in giver_title or d.giver_note:
            who = giver_title.get(d.giver_entry_id)
            said = " — ".join(part for part in (who, d.giver_note) if part)
            lines.append(f"- **Given by:** {said}")
        if d.reward:
            lines.append(f"- **Reward:** {d.reward}")
        if d.started_session_id in session_title:
            lines.append(f"- **Started in:** {session_title[d.started_session_id]}")
        if d.ended_session_id in session_title:
            lines.append(f"- **Ended in:** {session_title[d.ended_session_id]}")
        if d.objectives:
            lines += ["", "### Objectives", ""]
            for o in d.objectives:
                done = o.done_session_id is not None
                line = f"- [{'x' if done else ' '}] {o.text}"
                if o.done_session_id in session_title:
                    line += f" (done in {session_title[o.done_session_id]})"
                lines.append(line)
                if o.note:
                    lines.append(f"  - {o.note}")
                if o.audience_kind != AUDIENCE_TABLE:
                    lines.append(f"  - Visibility: {o.audience_kind}")
        readable[d.lore_entry_id] = lines
    return out, readable


# ── Import ───────────────────────────────────────────────────────────────────


@dataclass(frozen=True)
class ObjectivePlan:
    text: str
    note: str | None
    done_session_key: str | None
    audience_kind: str


@dataclass(frozen=True)
class QuestPlan:
    """One page's ``quest`` object, read and checked, before anything is
    written."""

    status: QuestStatus
    main: bool
    giver_lore_key: str | None
    giver_note: str | None
    reward: str | None
    started_session_key: str | None
    ended_session_key: str | None
    arc_key: str | None
    objectives: list[ObjectivePlan] = field(default_factory=list)


def narrowed(audience) -> str:
    """The audience an objective comes back with: its own if the table or
    the main party had it, else the GMs'. An objective that says nothing was
    the table's, as one made with no audience is."""
    if audience is None:
        return AUDIENCE_TABLE
    kind = audience.get("kind") if isinstance(audience, dict) else None
    return kind if kind in KEPT_ON_IMPORT else AUDIENCE_GM


def plan(raw, page: str) -> QuestPlan | None:
    """The page's ``quest`` as a plan, or None if the page has none. Raises
    :class:`~app.services.archive_json.Refused` for one that is not a
    quest's details: a status no quest has, objectives that are not a list of
    objects, a name that is not text, or more or longer than the quest's form
    lets a GM write."""
    if raw is None:
        return None
    what = f"The quest details of page '{page}'"
    quest = J.obj(raw, what)
    J.check(quest, what)
    try:
        status = QuestStatus(quest.get("status", QuestStatus.active.value))
    except ValueError:
        raise J.Refused(
            f"Invalid quest status '{quest.get('status')}' for page '{page}'."
        ) from None
    objectives = []
    rows = J.rows(quest.get("objectives"), f"{what}: objectives")
    if len(rows) > OBJECTIVES_MAX:
        raise J.Refused(f"{what} has more than {OBJECTIVES_MAX} objectives.")
    for row in rows:
        said = J.text(row.get("text"), f"{what}: an objective's text")
        if not said.strip():
            raise J.Refused(f"{what}: an objective has no text.")
        _at_most(said, OBJECTIVE_TEXT_MAX, f"{what}: an objective's text")
        objectives.append(
            ObjectivePlan(
                text=said,
                note=_at_most(
                    J.opt_text(row.get("note"), f"{what}: an objective's note"),
                    OBJECTIVE_NOTE_MAX,
                    f"{what}: an objective's note",
                ),
                done_session_key=J.key(row.get("done_session_key")),
                audience_kind=narrowed(row.get("audience")),
            )
        )
    return QuestPlan(
        status=status,
        main=J.flag(quest.get("main", False), f"{what}: main"),
        giver_lore_key=J.key(quest.get("giver_lore_key")),
        giver_note=_at_most(
            J.opt_text(quest.get("giver_note"), f"{what}: giver_note"),
            GIVER_NOTE_MAX,
            f"{what}: giver_note",
        ),
        reward=_at_most(
            J.opt_text(quest.get("reward"), f"{what}: reward"),
            REWARD_MAX,
            f"{what}: reward",
        ),
        started_session_key=J.key(quest.get("started_session_key")),
        ended_session_key=J.key(quest.get("ended_session_key")),
        arc_key=J.key(quest.get("arc_key")),
        objectives=objectives,
    )


def write(
    db: AsyncSession,
    page_id: uuid.UUID,
    quest: QuestPlan,
    *,
    page_id_by_key: dict[str, uuid.UUID],
    session_by_key: dict,
    arc_by_key: dict,
) -> None:
    """Add one page's details and objectives to the caller's transaction. The
    page's row is already written (a page in the bin, with its stamp)."""

    def session_id(key: str | None) -> uuid.UUID | None:
        found = session_by_key.get(key) if key is not None else None
        return found.id if found is not None else None

    arc = arc_by_key.get(quest.arc_key) if quest.arc_key is not None else None
    details = QuestDetails(
        lore_entry_id=page_id,
        status=quest.status,
        main=quest.main,
        # Kept when the giver is in the bin: the route finds no live page
        # there, and finds it again when a GM restores it (#1009).
        giver_entry_id=page_id_by_key.get(quest.giver_lore_key)
        if quest.giver_lore_key is not None
        else None,
        giver_note=quest.giver_note,
        reward=quest.reward,
        started_session_id=session_id(quest.started_session_key),
        ended_session_id=session_id(quest.ended_session_key),
        arc_id=arc.id if arc is not None else None,
        # An account's id, and the file names a placeholder: nobody.
        posted_by_user_id=None,
    )
    details.objectives = []
    for position, row in enumerate(quest.objectives):
        objective = QuestObjective(
            position=position,
            text=row.text,
            note=row.note,
            done_session_id=session_id(row.done_session_key),
            audience_kind=row.audience_kind,
            audience_user_id=None,
        )
        # Touched, as ``quest_service.replace_objectives`` does: nobody is
        # named, in the file or here.
        objective.audience_people = []
        details.objectives.append(objective)
    db.add(details)
