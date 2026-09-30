"""Lane 8's wiki (#734) and lane 10's bot tests (#736), for the demo seed.

A mixin for :class:`demo.engine.Builder`, kept apart only for length: the same
rules hold (rows written directly, ids from ``did``, dates from the run, no
service that notifies). What it adds:

* the Amberwake Accord's two parties and the Tuesday Tide's one, with who has
  been in them over time, a home base and reputation; custody, downtime and
  the unidentified ring;
* quest pages from the 27 ``plot_threads``, in the shape migration
  ``8f6a7b8c9d0e`` gives them, with details, objectives and personal notes;
* handouts (files, reveals with their audiences, one taken back), private page
  pictures, footnotes, the link index and the wiki's history feed;
* the maps: atlases, maps drawn with Pillow and cut into tiles here, markers,
  links and the party's trail;
* players' suggestions in the Tuesday Tide, which is set to "Players suggest,
  I decide";
* six finished bot tests and what they spent (D124, D227).

**Files.** Pictures, handouts, map images and tiles are made in memory and
queued on ``report.files`` (paths relative to ``settings.media_root``, every
one under ``private/``). Nothing touches the disk here: the CLI writes them
only after the database commit, and never for ``--dry-run``
(:func:`demo.engine.write_media`).
"""

from __future__ import annotations

import hashlib
import importlib.util
import io
import uuid
from datetime import datetime, timedelta
from pathlib import Path

from sqlalchemy import select

from app.models.lore_entry import (
    LoreAttachment,
    LoreEntry,
    LoreEntryAudiencePerson,
    LoreLink,
    LoreReference,
    LoreRelationship,
    LoreType,
)
from app.models.lore_entry_draft import LoreDraftMode, LoreDraftStatus, LoreEntryDraft
from app.models.lore_entry_version import LoreEntryVersion
from app.models.lore_personal_note import LorePersonalNote
from app.models.map import Atlas, Map, MapLink, MapMarker, TrailStop
from app.models.party import (
    DowntimeEntry,
    LootCustody,
    Party,
    PartyMember,
    ReputationChange,
)
from app.models.plot_thread import QuestStatus
from app.models.quest import QuestDetails, QuestObjective, QuestObjectiveAudiencePerson
from app.models.recording_test import RecordingTest
from app.models.session_usage import SessionUsage
from app.models.shelf_reveal import ShelfReveal, ShelfRevealAudiencePerson
from app.models.wiki_event import WikiEvent
from demo import world
from demo.ids import rng

#: The quests migration, whose body shape the seed's quest pages use. Loaded
#: from the backend's own ``alembic/versions`` (in the image beside ``demo/``).
_QUESTS_MIGRATION = (
    Path(__file__).resolve().parents[1]
    / "alembic"
    / "versions"
    / "8f6a7b8c9d0e_quests_as_pages.py"
)


def _quest_body(notes: str | None, summary: str | None) -> str:
    """The migration's own ``_quest_body``: a ``:::gm`` block from the notes,
    then the summary."""
    spec = importlib.util.spec_from_file_location("_qb_quests", _QUESTS_MIGRATION)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module._quest_body(notes, summary)


def _png(image) -> bytes:
    out = io.BytesIO()
    image.save(out, format="PNG", optimize=True)
    return out.getvalue()


def _font(size: int):
    from PIL import ImageFont

    try:
        return ImageFont.load_default(size=size)
    except (TypeError, OSError):  # Pillow without FreeType: the bitmap font
        return ImageFont.load_default()


class WikiMixin:
    """Lane 8's and lane 10's rows. Mixed into :class:`demo.engine.Builder`."""

    # ── entry points ──────────────────────────────────────────────────────────

    async def lane8(self) -> None:
        """Everything after the campaigns exist: parties, items, handouts,
        pictures, maps, the link index and the history feed.

        For the original Amberwake, the Tuesday Tide's share too (its party,
        its suggestions, its link index); the GM copy (#951) mirrors only
        Amberwake's own."""
        from demo.engine import TUESDAY_ID

        tuesday_id = TUESDAY_ID if self.variant.salt is None else None
        self.party_ids: dict[str, uuid.UUID] = {}
        await self._parties(self.main_id, tuesday_id)
        await self._items(self.main_id)
        await self._page_audiences()
        await self._handouts(self.main_id)
        await self._maps(self.main_id)
        await self._personal_notes()
        if tuesday_id is not None:
            await self._suggestions(tuesday_id)
        # "Based on …" (IS-068): the house rules exist only with pf2e.
        if self.pf2e is not None:
            for slug, rule in world.BASED_ON.items():
                entry = await self.db.get(LoreEntry, self.lore_ids[slug])
                entry.source_reference_entry_id = self._rule_id(rule)
        await self.flush()
        # Last: the index and the feed read every page made above.
        for campaign_id in (self.main_id, tuesday_id):
            if campaign_id is not None:
                await self._link_index(campaign_id)
        await self._history(self.main_id)
        await self.flush()

    # ── pages: audiences, pictures ────────────────────────────────────────────

    def _page_audience(self, slug: str) -> dict:
        """The audience columns for a written article (D166)."""
        kind, _people = world.PAGE_AUDIENCES.get(slug, ("table", ()))
        return {"audience_kind": kind}

    async def _page_audiences(self) -> None:
        for slug, (kind, people) in world.PAGE_AUDIENCES.items():
            if slug not in self.lore_ids or kind != "chosen":
                continue
            for person in people:
                self.add(
                    LoreEntryAudiencePerson(
                        id=self.did(f"page-audience:{slug}:{person}"),
                        lore_entry_id=self.lore_ids[slug],
                        user_id=self.uid(person),
                    )
                )

    def _picture_url(self, campaign_id: uuid.UUID, slug: str) -> str | None:
        """A written article's ``image_url``, and its file queued (#894): the
        authorised route, never a public ``/media`` address."""
        if slug not in world.PICTURES:
            return None
        from app.services.image_service import image_route_url

        entry_id = self.lore_ids[slug]
        data = self._portrait(slug)
        self.report.files.append(
            (f"private/campaigns/{campaign_id}/lore/{entry_id}/image.png", data)
        )
        return image_route_url(
            campaign_id, entry_id, hashlib.sha256(data).hexdigest()[:12]
        )

    def _portrait(self, slug: str) -> bytes:
        from PIL import Image, ImageDraw

        draw_rng = rng(f"picture:{slug}")
        hue = tuple(draw_rng.randrange(60, 200) for _ in range(3))
        image = Image.new("RGB", (320, 240), hue)
        draw = ImageDraw.Draw(image)
        for _ in range(6):
            x, y = draw_rng.randrange(0, 320), draw_rng.randrange(0, 240)
            r = draw_rng.randrange(20, 70)
            shade = tuple(max(0, c - draw_rng.randrange(20, 60)) for c in hue)
            draw.ellipse((x - r, y - r, x + r, y + r), fill=shade)
        title = world.WIKI_BY_SLUG[slug].title
        draw.rectangle((0, 196, 320, 240), fill=(20, 24, 32))
        draw.text((12, 206), title, fill=(240, 236, 224), font=_font(18))
        return _png(image)

    # ── parties, reputation, items ───────────────────────────────────────────

    async def _parties(self, main_id: uuid.UUID, tuesday_id: uuid.UUID | None) -> None:
        made = self.start_of(1) - timedelta(days=7)
        for party in world.PARTIES:
            self.party_ids[party.key] = self.did(f"party:{party.key}")
            self.add(
                Party(
                    id=self.party_ids[party.key],
                    campaign_id=main_id,
                    name=party.name,
                    is_main=party.main,
                    lore_entry_id=self.lore_ids.get(party.page) if party.page else None,
                    home_entry_id=self.lore_ids.get(party.home) if party.home else None,
                    created_at=made
                    if party.main
                    else self.start_of(7) - timedelta(days=1),
                )
            )
        tuesday_party = self.did("party:tuesday")
        if tuesday_id is not None:
            self.add(
                Party(
                    id=tuesday_party,
                    campaign_id=tuesday_id,
                    name=world.TUESDAY_PARTY,
                    is_main=True,
                    created_at=self.now - timedelta(days=39),
                )
            )
        await self.flush()
        for index, m in enumerate(world.MEMBERSHIPS):
            left = self.start_of(m.left) + timedelta(hours=1) if m.left else None
            self.add(
                PartyMember(
                    id=self.did(f"party-member:{index}"),
                    party_id=self.party_ids[m.party],
                    character_id=self.did(f"character:{m.character}")
                    if m.character
                    else None,
                    lore_entry_id=self.lore_ids.get(m.page) if m.page else None,
                    role=m.role,
                    joined_session_id=self.sid(m.joined)
                    if m.joined in world.PLAYED_BY_NUMBER
                    else None,
                    joined_at=self.start_of(m.joined),
                    joined_reason=m.joined_reason,
                    left_session_id=self.sid(m.left) if m.left else None,
                    left_at=left,
                    left_reason=m.left_reason,
                    place_entry_id=self.lore_ids.get(m.place) if m.place else None,
                    of_character_id=self.did(f"character:{m.of}") if m.of else None,
                    note=m.note,
                )
            )
        for char_key, *_rest in world.TUESDAY_CAST if tuesday_id else ():
            self.add(
                PartyMember(
                    id=self.did(f"party-member:tuesday:{char_key}"),
                    party_id=tuesday_party,
                    character_id=self.did(f"character:{world.TUESDAY_KEY}:{char_key}"),
                    joined_at=self.now - timedelta(days=39),
                )
            )
        for index, (org, level, number, note, audience) in enumerate(world.REPUTATION):
            self.add(
                ReputationChange(
                    id=self.did(f"reputation:{index}"),
                    campaign_id=main_id,
                    party_id=self.party_ids["irregulars"],
                    org_entry_id=self.lore_ids[org],
                    level_position=level,
                    session_id=self.sid(number),
                    note=note,
                    audience_kind=audience,
                    created_by_id=self.gm,
                    created_at=self.start_of(number) + timedelta(hours=1, minutes=5),
                )
            )
        for index, (char, after, activity, days, note, status, edited) in enumerate(
            world.DOWNTIME
        ):
            player = self.uid(world.CHAR_BY_KEY[char].player)
            logged = self.start_of(after) + timedelta(days=1, hours=index)
            approved = status == "approved"
            self.add(
                DowntimeEntry(
                    id=self.did(f"downtime:{index}"),
                    campaign_id=main_id,
                    character_id=self.did(f"character:{char}"),
                    session_id=self.sid(after),
                    activity=activity,
                    days=days,
                    note=note,
                    status=status,
                    approved_by=self.gm if approved else None,
                    approved_at=logged + timedelta(days=1) if approved else None,
                    created_by=self.gm if edited else player,
                    created_at=logged,
                )
            )

    async def _items(self, main_id: uuid.UUID) -> None:
        """Custody on five items (IS-121), from the ledger lines as written."""

        def holder(value: str | None) -> dict:
            if value is None:
                return {"kind": None, "character": None, "entry": None}
            if value == "pool":
                return {"kind": "pool", "character": None, "entry": None}
            if ":" in value:
                kind, slug = value.split(":", 1)
                return {"kind": kind, "character": None, "entry": self.lore_ids[slug]}
            return {
                "kind": "character",
                "character": self.did(f"character:{value}"),
                "entry": None,
            }

        for index, (key, event, source, target, number, note) in enumerate(
            world.CUSTODY
        ):
            before, after = holder(source), holder(target)
            by = (
                self.uid(world.CHAR_BY_KEY[target].player)
                if event == "taken"
                else self.gm
            )
            self.add(
                LootCustody(
                    id=self.did(f"custody:{index}"),
                    campaign_id=main_id,
                    loot_entry_id=self.did(f"loot:{key}"),
                    event=event,
                    from_kind=before["kind"],
                    from_character_id=before["character"],
                    from_entry_id=before["entry"],
                    to_kind=after["kind"],
                    to_character_id=after["character"],
                    to_entry_id=after["entry"],
                    session_id=self.sid(number),
                    note=note,
                    created_by_id=by,
                    created_at=self.start_of(number)
                    + timedelta(minutes=52, seconds=index),
                )
            )

    def ring_page(self, main_id: uuid.UUID) -> uuid.UUID:
        """The unidentified ring's page (IS-122). Written with the wiki."""
        slug, title, player_title, body, found = world.RING
        entry_id = self.did(f"lore:amberwake:{slug}")
        self.add(
            LoreEntry(
                id=entry_id,
                campaign_id=main_id,
                entry_type=LoreType.artifact,
                title=title,
                player_title=player_title,
                body=body,
                summary="A plain silver band, black with salt.",
                linked_session_id=self.sid(found),
                created_by=self.gm,
                created_at=self.start_of(found) + timedelta(hours=2),
                updated_at=self.start_of(found) + timedelta(hours=2),
            )
        )
        return entry_id

    # ── quests ───────────────────────────────────────────────────────────────

    def quest_pages(self, main_id: uuid.UUID, opened: dict, closed: dict) -> None:
        """Every plot thread as a quest page (#925), as migration
        ``8f6a7b8c9d0e`` makes one — a ``:::gm`` block from its notes, the
        summary, the audience from ``player_visible``, a "concerns" link —
        but with the seed's own stable ids rather than the migration's
        random ones, so ``--reset`` keeps every quest's address."""
        self.quest_ids: dict[str, uuid.UUID] = {}
        threads_by_quest = {
            t.quest: t for t in world.THREADS if t.quest and t.verdict == "confirmed"
        }
        for quest in world.QUESTS:
            page_id = self.did(f"lore:amberwake:quest:{quest.key}")
            self.quest_ids[quest.key] = page_id
            intro = opened.get(quest.key)
            resolved = (
                closed.get(quest.key)
                if quest.status in ("completed", "failed", "abandoned")
                else None
            )
            anchor = (
                self.start_of(intro)
                if intro
                else self.start_of(world.LAST_PLAYED) - timedelta(days=3)
            )
            detail = world.QUEST_DETAILS.get(quest.key, world.QuestDetail())
            body = _quest_body(quest.notes or None, quest.summary or None)
            if detail.truth:
                body = f"{body}\n\n:::gm\nThe reward, really: {detail.truth}\n:::"
            audience = "table" if quest.visible else "gm"
            self.add(
                LoreEntry(
                    id=page_id,
                    campaign_id=main_id,
                    entry_type=LoreType.quest,
                    title=quest.title,
                    body=body,
                    summary=quest.summary or None,
                    audience_kind=audience,
                    created_by=self.gm,
                    created_at=anchor + timedelta(hours=2),
                    updated_at=(self.start_of(resolved) if resolved else anchor)
                    + timedelta(hours=2),
                )
            )
            rumour = threads_by_quest.get(quest.key)
            self.add(
                QuestDetails(
                    lore_entry_id=page_id,
                    status=QuestStatus(quest.status),
                    arc_id=self.did(f"arc:{detail.arc}") if detail.arc else None,
                    main=detail.main,
                    giver_entry_id=self.lore_ids.get(detail.giver)
                    if detail.giver
                    else None,
                    giver_note=detail.giver_note,
                    reward=detail.reward,
                    started_session_id=self.sid(intro) if intro else None,
                    ended_session_id=self.sid(resolved) if resolved else None,
                    # D196: made from a confirmed rumour, so "Posted by".
                    posted_by_user_id=self.uid(rumour.by) if rumour else None,
                    legacy_plot_thread_id=self.did(f"quest:{quest.key}"),
                )
            )
            if quest.lore and quest.lore in self.lore_ids:
                self.add(
                    LoreRelationship(
                        id=self.did(f"relationship:quest:{quest.key}"),
                        campaign_id=main_id,
                        from_entry_id=page_id,
                        to_entry_id=self.lore_ids[quest.lore],
                        relation_label="concerns",
                        audience_kind=audience,
                        created_by=self.gm,
                        created_at=anchor + timedelta(hours=2),
                    )
                )

    def tuesday_quest(
        self,
        quest_key: str,
        title: str,
        status: str,
        intro: int,
        resolved: int | None,
        created: datetime,
    ) -> None:
        """One of the Tuesday Tide's two quests, as its page (#925)."""
        from demo.engine import TUESDAY_ID

        key = world.TUESDAY_KEY
        page_id = self.did(f"lore:{key}:quest:{quest_key}")
        self.add(
            LoreEntry(
                id=page_id,
                campaign_id=TUESDAY_ID,
                entry_type=LoreType.quest,
                title=title,
                body=f"{title}.",
                summary=f"{title}.",
                created_by=self.gm,
                created_at=created + timedelta(days=2),
            )
        )
        self.add(
            QuestDetails(
                lore_entry_id=page_id,
                status=QuestStatus(status),
                main=True,
                started_session_id=self.sid(intro, key),
                ended_session_id=self.sid(resolved, key) if resolved else None,
                legacy_plot_thread_id=self.did(f"quest:{quest_key}"),
            )
        )

    def quest_objectives(self) -> None:
        for key, lines in world.OBJECTIVES.items():
            for position, (text, done, audience, people, note) in enumerate(lines):
                objective_id = self.did(f"objective:{key}:{position}")
                self.add(
                    QuestObjective(
                        id=objective_id,
                        lore_entry_id=self.quest_ids[key],
                        position=position,
                        text=text,
                        done_session_id=self.sid(done) if done else None,
                        note=note,
                        audience_kind=audience,
                    )
                )
                for person in people:
                    self.add(
                        QuestObjectiveAudiencePerson(
                            id=self.did(
                                f"objective-audience:{key}:{position}:{person}"
                            ),
                            objective_id=objective_id,
                            user_id=self.uid(person),
                        )
                    )

    async def _personal_notes(self) -> None:
        for person, target, text in world.PERSONAL_NOTES:
            kind, key = target.split(":", 1)
            entry_id = self.quest_ids[key] if kind == "quest" else self.handout_ids[key]
            self.add(
                LorePersonalNote(
                    id=self.did(f"personal-note:{person}:{target}"),
                    user_id=self.uid(person),
                    lore_entry_id=entry_id,
                    body=text,
                    updated_at=self.start_of(world.LAST_PLAYED) + timedelta(days=1),
                )
            )

    # ── handouts ─────────────────────────────────────────────────────────────

    def _handout_file(
        self, handout: world.Handout, title: str
    ) -> tuple[str, bytes, int | None]:
        """``(extension, bytes, pages)``: an image, a four-page PDF or text."""
        from PIL import Image, ImageDraw

        if handout.file == "text":
            text = f"{title}\n\n{handout.body or title}\n"
            return "txt", text.encode("utf-8"), None
        if handout.file == "pdf":
            pages = []
            for number in range(1, 5):
                page = Image.new("RGB", (612, 792), (250, 246, 236))
                draw = ImageDraw.Draw(page)
                draw.text((72, 72), title, fill=(30, 30, 30), font=_font(26))
                draw.text(
                    (72, 130),
                    f"Article {number}. Read aloud in the Amberwake square.",
                    fill=(60, 60, 60),
                    font=_font(16),
                )
                for line in range(12):
                    y = 180 + line * 34
                    draw.line((72, y, 540, y), fill=(200, 196, 186), width=2)
                draw.text((290, 740), str(number), fill=(90, 90, 90), font=_font(14))
                pages.append(page)
            out = io.BytesIO()
            pages[0].save(
                out, format="PDF", save_all=True, append_images=pages[1:], resolution=72
            )
            return "pdf", out.getvalue(), len(pages)
        image = Image.new("RGB", (640, 480), (236, 226, 200))
        draw = ImageDraw.Draw(image)
        draw_rng = rng(f"handout:{handout.key}")
        for _ in range(9):
            x0, y0 = draw_rng.randrange(40, 600), draw_rng.randrange(80, 440)
            x1, y1 = draw_rng.randrange(40, 600), draw_rng.randrange(80, 440)
            draw.line((x0, y0, x1, y1), fill=(120, 96, 64), width=3)
        draw.text((24, 20), title, fill=(60, 40, 20), font=_font(24))
        return "png", _png(image), None

    async def _handouts(self, main_id: uuid.UUID) -> None:
        """Six handouts (§3.8): files, and every one a reveal with its session
        and audience; one taken back. No Discord: the campaign has none, so
        the reveals carry no targets and no message ids."""
        self.handout_ids: dict[str, uuid.UUID] = {}
        for handout in world.HANDOUTS:
            if handout.slug:
                entry_id = self.lore_ids[handout.slug]
                title = world.WIKI_BY_SLUG[handout.slug].title
            else:
                entry_id = self.did(f"lore:amberwake:handout:{handout.key}")
                title = handout.title
                first = min(r.session for r in handout.reveals if r.session)
                body = handout.body
                if handout.key == "torn-letter":
                    body += (
                        "\n\n:::gm\nThree pieces: the top half, the middle strip, "
                        f"and {world.TORN_LETTER_UNSHOWN.lower()}, which the party "
                        "has not found.\n:::"
                    )
                self.add(
                    LoreEntry(
                        id=entry_id,
                        campaign_id=main_id,
                        entry_type=LoreType.document,
                        title=title,
                        body=body,
                        summary=handout.body.split(". ")[0].rstrip(".") + ".",
                        # A handout is GM prep until a reveal shows it.
                        audience_kind="gm",
                        created_by=self.gm,
                        created_at=self.start_of(first) - timedelta(days=2),
                        updated_at=self.start_of(first) - timedelta(days=2),
                    )
                )
            self.handout_ids[handout.key] = entry_id
        await self.flush()
        for handout in world.HANDOUTS:
            entry_id = self.handout_ids[handout.key]
            title = (
                world.WIKI_BY_SLUG[handout.slug].title
                if handout.slug
                else handout.title
            )
            ext, data, pages = self._handout_file(handout, title)
            attachment_id = self.did(f"attachment:{handout.key}")
            path = f"campaigns/{main_id}/files/{attachment_id}.{ext}"
            self.report.files.append((f"private/{path}", data))
            first = min(r.session for r in handout.reveals if r.session)
            self.add(
                LoreAttachment(
                    id=attachment_id,
                    lore_entry_id=entry_id,
                    kind={"png": "image", "pdf": "pdf", "txt": "text"}[ext],
                    path=path,
                    bytes=len(data),
                    pages=pages,
                    created_by=self.uid(handout.by),
                    created_at=self.start_of(first) - timedelta(days=1),
                )
            )
            for index, reveal in enumerate(handout.reveals):
                reveal_id = self.did(f"handout-reveal:{handout.key}:{index}")
                shown = self.start_of(reveal.session) + timedelta(minutes=30 + index)
                self.add(
                    ShelfReveal(
                        id=reveal_id,
                        session_id=self.sid(reveal.session) if reveal.session else None,
                        lore_entry_id=entry_id,
                        piece_label=reveal.piece,
                        audience_kind=reveal.audience,
                        title=title,
                        player_text="",
                        targets=[],
                        revealed_by=self.gm,
                        revealed_at=shown,
                        revoked_at=shown + timedelta(hours=reveal.taken_back_hours)
                        if reveal.taken_back_hours is not None
                        else None,
                    )
                )
                for person in reveal.people:
                    self.add(
                        ShelfRevealAudiencePerson(
                            id=self.did(
                                f"handout-reveal-person:{handout.key}:{index}:{person}"
                            ),
                            reveal_id=reveal_id,
                            user_id=self.uid(person),
                        )
                    )
                for char in reveal.characters:
                    self.add(
                        ShelfRevealAudiencePerson(
                            id=self.did(
                                f"handout-reveal-person:{handout.key}:{index}:{char}"
                            ),
                            reveal_id=reveal_id,
                            character_id=self.did(f"character:{char}"),
                        )
                    )

    # ── maps ─────────────────────────────────────────────────────────────────

    def _draw_map(self, key: str, size: tuple[int, int]) -> bytes:
        """A map, deterministically from ``rng("map:<key>")``: sea, a
        coastline, the markers' labels. Enough to pan and zoom over."""
        from PIL import Image, ImageDraw

        width, height = size
        draw_rng = rng(f"map:{key}")
        underground = key == "halls"
        image = Image.new("RGB", size, (38, 44, 52) if underground else (92, 132, 160))
        draw = ImageDraw.Draw(image)
        if underground:
            for _ in range(14):
                x, y = (
                    draw_rng.randrange(40, width - 200),
                    draw_rng.randrange(40, height - 160),
                )
                draw.rectangle(
                    (
                        x,
                        y,
                        x + draw_rng.randrange(80, 200),
                        y + draw_rng.randrange(60, 140),
                    ),
                    fill=(120, 112, 98),
                    outline=(200, 190, 170),
                    width=3,
                )
        else:
            points = [(0, 0)]
            for step in range(0, width + 1, width // 24):
                points.append((step, int(height * 0.35) + draw_rng.randrange(-60, 120)))
            points += [(width, height), (0, height)]
            land = (196, 182, 140) if key != "glass" else (170, 196, 200)
            # Land to the south-west of the coast; the sea above it.
            draw.polygon([(0, height), *points[1:-2], (width, height)], fill=land)
            for _ in range(40):
                x, y = draw_rng.randrange(0, width), draw_rng.randrange(0, height)
                draw.ellipse((x - 3, y - 3, x + 3, y + 3), fill=(120, 150, 110))
        for marker in world.MARKERS:
            if marker.map != key:
                continue
            draw.ellipse(
                (marker.x - 6, marker.y - 6, marker.x + 6, marker.y + 6),
                fill=(40, 30, 20),
            )
            draw.text(
                (marker.x + 10, marker.y - 10),
                marker.label,
                fill=(250, 250, 240) if underground else (30, 24, 16),
                font=_font(16),
            )
        return _png(image)

    async def _maps(self, main_id: uuid.UUID) -> None:
        """The atlases (§3.9), each map's image drawn and cut into tiles right
        here — ``app.tasks.map_tiles.cut_tiles``, the task's own function,
        called directly, because the seed may not queue Celery work — so
        every map with an image is ``ready``. One map is ``failed``, with no
        image: the state the page tells a GM about plainly."""
        from PIL import Image

        from app.tasks.map_tiles import cut_tiles

        atlas_ids = {a.key: self.did(f"atlas:{a.key}") for a in world.ATLASES}
        map_ids = {m.key: self.did(f"map:{m.key}") for m in world.MAPS}
        marker_ids = {m.key: self.did(f"marker:{m.key}") for m in world.MARKERS}
        made = self.start_of(3)
        atlases = {}
        for atlas in world.ATLASES:
            atlases[atlas.key] = Atlas(
                id=atlas_ids[atlas.key],
                campaign_id=main_id,
                name=atlas.name,
                audience_kind=atlas.audience,
                created_by=self.gm,
                created_at=made,
            )
            self.add(atlases[atlas.key])
        maps = {}
        for index, m in enumerate(world.MAPS):
            fields: dict = {"tiles_status": "failed", "tiles_failure_reason": m.failure}
            if m.size is not None:
                data = self._draw_map(m.key, m.size)
                folder = f"campaigns/{main_id}/maps/{map_ids[m.key]}"
                self.report.files.append((f"private/{folder}/original.png", data))
                with Image.open(io.BytesIO(data)) as image:
                    for col, row, tile in cut_tiles(image):
                        self.report.files.append(
                            (f"private/{folder}/tiles/0/{col}/{row}.jpg", tile)
                        )
                fields = {
                    "image_path": f"{folder}/original.png",
                    "width": m.size[0],
                    "height": m.size[1],
                    "bytes": len(data),
                    "tiles_status": "ready",
                }
            maps[m.key] = Map(
                id=map_ids[m.key],
                campaign_id=main_id,
                atlas_id=atlas_ids[m.atlas],
                name=m.name,
                scale_label=m.scale,
                audience_kind=m.audience,
                created_by=self.gm,
                created_at=made + timedelta(days=7 * index),
                **fields,
            )
            self.add(maps[m.key])
        await self.flush()
        for marker in world.MARKERS:
            by = self.uid(marker.by)
            revealed = marker.revealed
            self.add(
                MapMarker(
                    id=marker_ids[marker.key],
                    map_id=map_ids[marker.map],
                    x=float(marker.x),
                    y=float(marker.y),
                    kind=marker.kind,
                    label=marker.label,
                    line=marker.line,
                    lore_entry_id=self.lore_ids.get(marker.page)
                    if marker.page
                    else None,
                    child_map_id=map_ids[marker.child] if marker.child else None,
                    org_entry_id=self.lore_ids.get(marker.org) if marker.org else None,
                    audience_kind=marker.audience,
                    audience_user_id=by if marker.audience == "mine" else None,
                    revealed_at=self.start_of(22) + timedelta(minutes=40)
                    if revealed
                    else None,
                    created_by=by,
                    created_at=made + timedelta(days=1),
                )
            )
        await self.flush()
        # The two cycles, closed now that both ends exist.
        for atlas in world.ATLASES:
            atlases[atlas.key].root_map_id = map_ids[atlas.root]
        for m in world.MAPS:
            if m.parent:
                maps[m.key].parent_marker_id = marker_ids[m.parent]
        for index, (source, target, note, audience) in enumerate(world.MAP_LINKS):
            self.add(
                MapLink(
                    id=self.did(f"map-link:{index}"),
                    from_marker_id=marker_ids[source],
                    to_marker_id=marker_ids[target],
                    note=note,
                    audience_kind=audience,
                )
            )
        for number, marker, days in world.TRAIL:
            self.add(
                TrailStop(
                    id=self.did(f"trail:{number}"),
                    party_id=self.party_ids["irregulars"],
                    session_id=self.sid(number),
                    marker_id=marker_ids[marker],
                    days_on_road=days,
                    created_by=self.gm,
                    created_at=self.start_of(number) + timedelta(hours=1, minutes=10),
                )
            )

    # ── suggestions (the Tuesday Tide: "Players suggest, I decide") ──────────

    async def _suggestions(self, tuesday_id: uuid.UUID) -> None:
        """Players' suggested edits (IS-054), waiting for Dana or Priya. Each
        is the page as its player read it, edited, against the page's
        version at the time."""
        pages = {slug: (title, body) for slug, title, _kind, body in world.TUESDAY_WIKI}
        for index, (person, slug, added) in enumerate(world.TUESDAY_SUGGESTIONS):
            title, body = pages[slug]
            self.add(
                LoreEntryDraft(
                    id=self.did(f"suggestion:{slug}:{person}"),
                    lore_entry_id=self.did(f"lore:{world.TUESDAY_KEY}:{slug}"),
                    status=LoreDraftStatus.ready,
                    mode=LoreDraftMode.suggestion,
                    current_title=title,
                    current_body=f"{body}\n\n{added}",
                    suggested_by=self.uid(person),
                    base_version_id=self.did(f"version-id:{world.TUESDAY_KEY}:{slug}"),
                    requested_by=self.uid(person),
                    requested_at=self.now - timedelta(days=2, hours=index),
                )
            )

    # ── the link index and the history feed ──────────────────────────────────

    async def _link_index(self, campaign_id: uuid.UUID) -> None:
        """``lore_links`` and ``lore_references`` for every page, as the save
        path records them (``wiki_links.index_page``): the same pure parser
        and name index, with stable ids."""
        from app.services import wiki_links

        names = await wiki_links.load_names(self.db, campaign_id)
        entries = (
            await self.db.execute(
                select(LoreEntry).where(
                    LoreEntry.campaign_id == campaign_id,
                    LoreEntry.proposed_by_bot.is_(False),
                )
            )
        ).scalars()
        for entry in entries:
            links, refs = wiki_links.parse(entry.body)
            for link in links:
                name_key = wiki_links.key(link.title)
                self.add(
                    LoreLink(
                        id=self.did(f"lore-link:{entry.id}:{link.position}"),
                        campaign_id=campaign_id,
                        from_entry_id=entry.id,
                        to_entry_id=names.resolve(name_key),
                        to_title=link.title,
                        to_key=name_key,
                        section=link.section,
                        display=link.display,
                        embed=link.embed,
                        block=link.block,
                        position=link.position,
                    )
                )
            for ref in refs:
                self.add(
                    LoreReference(
                        id=self.did(f"lore-reference:{entry.id}:{ref.position}"),
                        campaign_id=campaign_id,
                        lore_entry_id=entry.id,
                        label=ref.label,
                        kind=ref.kind,
                        url=ref.url,
                        target_id=ref.target_id,
                        at_seconds=ref.at_seconds,
                        note=ref.note,
                        block=ref.block,
                        position=ref.position,
                    )
                )

    def footnotes(self, slug: str) -> str:
        """The footnote lines an article carries (IS-130 to IS-134), and the
        markers that cite them, as the text to append to its body."""
        refs = world.REFERENCES.get(slug)
        if not refs:
            return ""
        markers, lines = [], []
        for number, (kind, target) in enumerate(refs, start=1):
            if kind == "url":
                value = str(target)
            elif kind == "thread":
                value = f"thread:{self.did(f'thread:{target}')}"
            elif kind == "post":
                thread, index = target
                value = f"post:{self.did(f'post:{thread}:{index}')}"
            elif kind == "session":
                session, at = target
                value = f"session:{self.sid(session)}@{at}"
            else:  # a house rule
                value = f"rule:{self._rule_id(str(target))}"
            markers.append(f"[^{number}]")
            lines.append(f"[^{number}]: {value}")
        return " " + "".join(markers) + "\n\n" + "\n".join(lines)

    async def _history(self, main_id: uuid.UUID) -> None:
        """The wiki's feed (IS-051, D60), as every write path records it:
        made, each saved version, the two deletions, three reveals."""
        entries = {
            e.id: e
            for e in (
                await self.db.execute(
                    select(LoreEntry).where(
                        LoreEntry.campaign_id == main_id,
                        LoreEntry.proposed_by_bot.is_(False),
                    )
                )
            ).scalars()
        }
        for entry in entries.values():
            self.add(
                WikiEvent(
                    id=self.did(f"wiki-event:created:{entry.id}"),
                    campaign_id=main_id,
                    kind="created",
                    lore_entry_id=entry.id,
                    actor_id=entry.created_by,
                    session_id=entry.linked_session_id,
                    created_at=entry.created_at,
                )
            )
            if entry.deleted_at is not None:
                self.add(
                    WikiEvent(
                        id=self.did(f"wiki-event:deleted:{entry.id}"),
                        campaign_id=main_id,
                        kind="deleted",
                        lore_entry_id=entry.id,
                        actor_id=entry.deleted_by_id,
                        created_at=entry.deleted_at,
                    )
                )
        versions = (
            await self.db.execute(
                select(LoreEntryVersion).where(
                    LoreEntryVersion.lore_entry_id.in_(list(entries))
                )
            )
        ).scalars()
        for version in versions:
            self.add(
                WikiEvent(
                    id=self.did(f"wiki-event:updated:{version.id}"),
                    campaign_id=main_id,
                    kind="updated",
                    lore_entry_id=version.lore_entry_id,
                    version_id=version.id,
                    actor_id=version.edited_by,
                    created_at=version.created_at,
                )
            )
        # Three pages widened to the table at the session the party met them.
        for slug, number in (
            ("the-tidewright", 11),
            ("tamsin-reed", 12),
            ("the-drowned-halls", 13),
        ):
            self.add(
                WikiEvent(
                    id=self.did(f"wiki-event:revealed:{slug}"),
                    campaign_id=main_id,
                    kind="revealed",
                    lore_entry_id=self.lore_ids[slug],
                    actor_id=self.gm,
                    session_id=self.sid(number),
                    created_at=self.start_of(number) + timedelta(hours=1, minutes=20),
                )
            )

    def gm_only_edit(self, article, body: str, sidebar: list, timeline: list) -> None:
        """An earlier version of one page that differs from today's only
        inside a GM block (§3.5): a player's History and Recent changes skip
        it, a GM's show it."""
        from app.services import wiki_text

        before = body.replace(
            "backdated on Mercy's orders", "signed by Mercy herself, undated"
        )
        assert before != body, "the GM-only edit's sentence is not in the page"
        assert wiki_text.table_view(before) == wiki_text.table_view(body)
        self.add(
            LoreEntryVersion(
                id=self.did(f"lore-version:{article.slug}:gm-only"),
                lore_entry_id=self.lore_ids[article.slug],
                entry_type=article.kind,
                title=article.title,
                pronouns=article.pronouns,
                body=before,
                sidebar_fields=sidebar,
                timeline_events=timeline,
                edited_by=self.gm,
                created_at=self.start_of(world.LAST_PLAYED) + timedelta(days=1),
            )
        )

    # ── lane 10: bot tests (D124, D227) ───────────────────────────────────────

    async def recording_tests(self, main_id: uuid.UUID) -> None:
        """Six finished runs of "Test the bot", run by Dana. Every one is
        terminal and kept, with its audio deleted and no directory under
        ``audio_temp/tests/``, so the sweep has nothing to settle, forget or
        delete. What four of them spent is on the campaign's usage (D227),
        and one more run's spend stays after its results were deleted."""
        for test in world.RECORDING_TESTS:
            started = self.now - timedelta(days=test.days_ago, hours=3)
            finished = started + timedelta(seconds=test.seconds + 40)
            stages: dict = {}
            order = ("recording", "handing_over", "transcribing", "summarising")
            clock = started
            for stage in order:
                if test.status == "stopped" and stage != "recording":
                    break
                begin = clock
                clock = clock + timedelta(
                    seconds=test.seconds if stage == "recording" else 8
                )
                stages[stage] = {"started_at": begin.isoformat()}
                if test.failed_stage == stage:
                    break
                stages[stage]["finished_at"] = clock.isoformat()
            heard = None
            if test.speakers or test.silent or test.unlinked:
                heard = {
                    "speakers": [
                        {"name": name, "seconds": seconds}
                        for name, seconds in test.speakers
                    ],
                    "silent": list(test.silent),
                    "unlinked": test.unlinked,
                }
            test_id = self.did(f"recording-test:{test.key}")
            self.add(
                RecordingTest(
                    id=test_id,
                    campaign_id=main_id,
                    started_by=self.gm,
                    keep=True,
                    seconds=test.seconds,
                    status=test.status,
                    failed_stage=test.failed_stage,
                    error=test.error,
                    stages=stages,
                    heard=heard,
                    voice_channel="Table voice",
                    transcript=test.transcript,
                    summary=test.summary,
                    audio_deleted_at=finished,
                    created_at=started,
                    finished_at=finished,
                )
            )
            if test.usage:
                self._test_usage(main_id, test_id, test, started, finished)
        await self.flush()
        # D227: a run whose results Dana deleted afterwards. Its spend stays.
        started = self.now - timedelta(days=world.DELETED_TEST_USAGE_DAYS_AGO)
        self._test_usage(main_id, None, None, started, started + timedelta(seconds=70))

    def _test_usage(self, main_id, test_id, test, started, finished) -> None:
        from app.models.session_usage import USAGE_PURPOSE_TEST

        succeeded = test is None or test.usage == "succeeded"
        summarised = test is None or test.failed_stage != "transcribing"
        audio = float(sum(s for _n, s in test.speakers)) if test else 24.0
        self.add(
            SessionUsage(
                id=self.did(f"usage:test:{test.key if test else 'deleted'}"),
                session_id=None,
                recording_test_id=test_id,
                purpose=USAGE_PURPOSE_TEST,
                campaign_id=main_id,
                started_at=started,
                finished_at=finished,
                wall_clock_seconds=(finished - started).total_seconds(),
                retry_count=0,
                audio_seconds_submitted=audio,
                audio_seconds_transcribed=audio if summarised else 0.0,
                asr_provider="whisper-local",
                asr_model="large-v3",
                asr_endpoint_host="whisper.demo.invalid",
                asr_seconds=6.5 if summarised else 60.0,
                llm_provider="openai-compatible" if summarised else None,
                llm_model="demo-seed (scripted, no AI)" if summarised else None,
                llm_endpoint_host="llm.demo.invalid" if summarised else None,
                llm_calls=1 if summarised else 0,
                llm_prompt_tokens=310 if summarised else 0,
                llm_completion_tokens=64 if succeeded and summarised else 0,
                llm_seconds=3.2 if summarised else 0.0,
                cost_is_estimate=True,
                status="succeeded" if succeeded else "failed",
            )
        )
