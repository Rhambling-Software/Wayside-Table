"""The wiki's links, references, names, one Save, and who may edit
(lane 8 PR 2a, #734; IS-033, IS-037, IS-042, IS-046, IS-048, IS-049, IS-053,
IS-054, IS-085, IS-088, IS-399; D72)

* **``lore_links``** — one row per ``[[link]]`` in a page's text: who links
  where (``to_entry_id``, NULL while nobody has written the page or two pages
  share the name), the name as written and its match key, the section, what
  is shown, whether it embeds, and the opening line of the block it sits in
  (``block``, resolved when read). Rewritten on every save.
* **``lore_references``** — one row per footnote (``[^1]: …``): its label and
  kind (``url``, ``thread``, ``post``, ``session``, ``rule``, ``note``), its
  target, a session's moment, and its block.
* **``lore_name_targets``** — D72: the page a GM points a shared name at.
* **Relationships** gain an audience (lane 7's columns and a people table,
  ``table`` for every existing one: they were all public) and the sessions
  they started and ended in (IS-085).
* **``lore_entries.version_id``** — a new id at every change of the page's
  content; a save sends the one it started from, and a mismatch is a 409
  (IS-049).
* **``campaigns.wiki_edit_mode``** — ``gm_only``, ``own_pages`` (the default:
  today's behaviour), ``everyone`` or ``suggest``.
* **``wiki_templates``** (IS-046) and **``reputation_levels``** (IS-088) — a
  campaign's own; with no rows, Quest Board's and Pathfinder's seven.
* **Suggestions** (IS-054): ``lore_entry_drafts`` gains ``suggested_by``,
  ``base_version_id`` and ``current_timeline_events``, and the draft mode
  ``suggestion``. The one-draft-per-entry rule becomes one GM draft per entry,
  plus one pending suggestion per entry per player.

**Data.** Every live page's text is read once for its links and footnotes
(the same rules as ``app/services/wiki_links.py``, frozen here; a test holds
the two equal), each link resolved by title, then by alias or the title
without its "(kind)", ignoring case — a name that means two pages resolves to
neither. Nothing is rewritten.

**Downgrade** drops the new tables and columns. What the older schema has no
place for goes the safe way: a relationship narrower than the table becomes a
**pending proposal** (the old schema shows proposals to GMs only, and a GM
can approve it back), pending suggestions are deleted, and relationship
spans, name targets, templates, levels and the edit mode are lost. The enum
value ``suggestion`` stays (Postgres can't drop one); no row uses it.

Revision ID: 8b2c3d4e5f6a
Revises: 10b2c3d4e5f6
Create Date: 2026-09-27

"""

from __future__ import annotations

import re
import uuid

from sqlalchemy import text

from alembic import op

# revision identifiers, used by Alembic.
revision = "8b2c3d4e5f6a"
down_revision = "10b2c3d4e5f6"
branch_labels = None
depends_on = None

#: ``app.models.audience.AUDIENCE_KINDS`` (a test holds them equal).
AUDIENCE_KINDS = ("table", "party", "mine", "chosen", "gm")
#: ``app.models.campaign.WIKI_EDIT_MODES``.
WIKI_EDIT_MODES = ("gm_only", "own_pages", "everyone", "suggest")
#: ``app.models.lore_entry.REFERENCE_KINDS``.
REFERENCE_KINDS = ("url", "thread", "post", "session", "rule", "note")


def _in(column: str, values: tuple[str, ...]) -> str:
    return f"{column} IN ({', '.join(repr(v) for v in values)})"


# ── The text, frozen here: migrations don't import app code ─────────────────
# (app/services/wiki_links.py's parse and names on the day this was written;
# tests/wiki/test_wiki_links_migration.py holds the two to the same output).

MARKER = re.compile(r"^[ \t]*:::(.*)$")
FENCE = re.compile(r"^ {0,3}(`{3,}|~{3,})")
LINK = re.compile(r"(?<!\\)(!?)\[\[([^\[\]\n]+?)\]\]")
FOOTNOTE = re.compile(r"^ {0,3}\[\^([^\]\s]+)\]:[ \t]*(.*?)[ \t]*$")
INLINE_CODE = re.compile(r"(`+)[^`\n]*?\1")
URL = re.compile(r"^https?://[^\s<>\"']+$", re.IGNORECASE)
TYPED = re.compile(r"^(thread|post|rule|session):([0-9a-fA-F-]{32,36})(?:@(\S+))?$")
TIME = re.compile(r"^(?:(\d+):)?(\d{1,2}):(\d{1,2})$|^(\d+)$")
QUALIFIED = re.compile(r"^(.*\S)\s*\([^()]*\)\s*$")


def key(name: str | None) -> str:
    return " ".join((name or "").casefold().split())


def bare_name(title: str | None) -> str | None:
    m = QUALIFIED.match((title or "").strip())
    return m.group(1).strip() if m else None


def _line_blocks(lines: list[str]) -> list[tuple[str, ...]]:
    """Per line, the opening lines of the blocks it is inside."""
    out: list[tuple[str, ...]] = []
    stack: list[str] = []
    for line in lines:
        m = MARKER.match(line)
        if m is None:
            out.append(tuple(stack))
            continue
        if not m.group(1).split():
            out.append(tuple(stack))
            if stack:
                stack.pop()
            continue
        stack.append(line.strip())
        out.append(tuple(stack))
    return out


def _fenced(lines: list[str]) -> list[bool]:
    out: list[bool] = []
    fence = None
    for line in lines:
        m = FENCE.match(line)
        if fence is None:
            if m is not None:
                fence = m.group(1)
                out.append(True)
                continue
            out.append(False)
        else:
            out.append(True)
            if (
                m is not None
                and m.group(1)[0] == fence[0]
                and len(m.group(1)) >= len(fence)
            ):
                fence = None
    return out


def _seconds(value):
    if not value:
        return None
    m = TIME.match(value)
    if not m:
        return None
    if m.group(4) is not None:
        return int(m.group(4))
    return int(m.group(1) or 0) * 3600 + int(m.group(2)) * 60 + int(m.group(3))


def parse_target(raw: str):
    stripped = raw.strip()
    first = stripped.split(None, 1)[0] if stripped else ""
    if URL.match(first):
        return "url", first, None, None
    m = TYPED.match(first)
    if m:
        try:
            target = uuid.UUID(m.group(2))
        except ValueError:
            return "note", None, None, None
        kind = m.group(1)
        return kind, None, target, _seconds(m.group(3)) if kind == "session" else None
    return "note", None, None, None


def parse(body: str | None):
    """``(links, refs)``: links as ``(title, section, display, embed, block,
    position)`` and footnotes as ``(label, kind, url, target_id, at_seconds,
    note, block, position)``."""
    lines = (body or "").replace("\r\n", "\n").replace("\r", "\n").split("\n")
    blocks = _line_blocks(lines)
    fenced = _fenced(lines)
    links, refs = [], []
    position = 0
    for i, line in enumerate(lines):
        if fenced[i] or MARKER.match(line) or "[" not in line:
            continue
        block = "\n".join(blocks[i]) if blocks[i] else None
        f = FOOTNOTE.match(line)
        if f:
            kind, url, target, at = parse_target(f.group(2))
            note = (f.group(2).strip() or None) if kind == "note" else None
            refs.append((f.group(1), kind, url, target, at, note, block, position))
            position += 1
            continue
        for m in LINK.finditer(INLINE_CODE.sub(lambda c: " " * len(c.group(0)), line)):
            target_text, _, shown = m.group(2).partition("|")
            title, _, section = target_text.partition("#")
            title = title.strip()
            if not title:
                continue
            links.append(
                (
                    title,
                    section.strip() or None,
                    shown.strip() or None,
                    m.group(1) == "!",
                    block,
                    position,
                )
            )
            position += 1
    return links, refs


def resolver(pages: list[tuple], aliases: list[tuple]):
    """A name → page function over ``(id, title)`` pages (in creation order)
    and ``(page id, alias)`` aliases: a unique title, else a unique other
    name (an alias, or a title's bare name), else None."""
    titles: dict[str, list] = {}
    others: dict[str, list] = {}
    for entry_id, title in pages:
        titles.setdefault(key(title), []).append(entry_id)
        bare = bare_name(title)
        if bare and entry_id not in others.setdefault(key(bare), []):
            others[key(bare)].append(entry_id)
    for entry_id, alias in aliases:
        if entry_id not in others.setdefault(key(alias), []):
            others[key(alias)].append(entry_id)

    def resolve(name_key: str):
        titled = titles.get(name_key, [])
        if titled:
            return titled[0] if len(titled) == 1 else None
        found = others.get(name_key, [])
        return found[0] if len(found) == 1 else None

    return resolve


def index_every_page(bind) -> dict:
    """Write ``lore_links`` and ``lore_references`` for every live page."""
    counts = {"pages": 0, "links": 0, "resolved": 0, "references": 0}
    campaigns = [
        row.campaign_id
        for row in bind.execute(
            text(
                "SELECT DISTINCT campaign_id FROM lore_entries "
                "WHERE deleted_at IS NULL"
            )
        )
    ]
    for campaign_id in campaigns:
        live = bind.execute(
            text(
                "SELECT id, title, body, proposed_by_bot FROM lore_entries "
                "WHERE campaign_id = :c AND deleted_at IS NULL "
                "ORDER BY created_at, id"
            ),
            {"c": campaign_id},
        ).all()
        named = [(r.id, r.title) for r in live if not r.proposed_by_bot]
        aliases = [
            (r.lore_entry_id, r.alias)
            for r in bind.execute(
                text(
                    "SELECT a.lore_entry_id, a.alias FROM lore_entry_aliases a "
                    "JOIN lore_entries e ON e.id = a.lore_entry_id "
                    "WHERE e.campaign_id = :c AND e.deleted_at IS NULL "
                    "AND NOT e.proposed_by_bot"
                ),
                {"c": campaign_id},
            )
        ]
        resolve = resolver(named, aliases)
        link_rows: list[dict] = []
        ref_rows: list[dict] = []
        for page in live:
            links, refs = parse(page.body)
            counts["pages"] += 1
            for title, section, display, embed, block, position in links:
                to_entry = resolve(key(title))
                link_rows.append(
                    {
                        "id": uuid.uuid4(),
                        "c": campaign_id,
                        "f": page.id,
                        "t": to_entry,
                        "title": title,
                        "k": key(title),
                        "s": section,
                        "d": display,
                        "e": embed,
                        "b": block,
                        "p": position,
                    }
                )
                counts["resolved"] += to_entry is not None
            for label, kind, url, target, at, note, block, position in refs:
                ref_rows.append(
                    {
                        "id": uuid.uuid4(),
                        "c": campaign_id,
                        "e": page.id,
                        "l": label,
                        "k": kind,
                        "u": url,
                        "t": target,
                        "a": at,
                        "n": note,
                        "b": block,
                        "p": position,
                    }
                )
        # One statement per campaign each (executemany), not one per row.
        if link_rows:
            bind.execute(
                text(
                    "INSERT INTO lore_links (id, campaign_id, from_entry_id, "
                    "to_entry_id, to_title, to_key, section, display, embed, "
                    "block, position) VALUES (:id, :c, :f, :t, :title, :k, "
                    ":s, :d, :e, :b, :p)"
                ),
                link_rows,
            )
        if ref_rows:
            bind.execute(
                text(
                    "INSERT INTO lore_references (id, campaign_id, "
                    "lore_entry_id, label, kind, url, target_id, at_seconds, "
                    "note, block, position) VALUES (:id, :c, :e, :l, :k, :u, "
                    ":t, :a, :n, :b, :p)"
                ),
                ref_rows,
            )
        counts["links"] += len(link_rows)
        counts["references"] += len(ref_rows)
    return counts


# ── Schema ───────────────────────────────────────────────────────────────────


def upgrade() -> None:
    # Who may edit.
    op.execute(
        "ALTER TABLE campaigns ADD COLUMN IF NOT EXISTS wiki_edit_mode TEXT "
        "NOT NULL DEFAULT 'own_pages'"
    )
    op.execute(
        "ALTER TABLE campaigns DROP CONSTRAINT IF EXISTS ck_campaigns_wiki_edit_mode"
    )
    op.execute(
        "ALTER TABLE campaigns ADD CONSTRAINT ck_campaigns_wiki_edit_mode "
        f"CHECK ({_in('wiki_edit_mode', WIKI_EDIT_MODES)})"
    )

    # One Save: a page's version.
    op.execute(
        "ALTER TABLE lore_entries ADD COLUMN IF NOT EXISTS version_id UUID "
        "NOT NULL DEFAULT gen_random_uuid()"
    )

    # Relationships: an audience, and a span.
    op.execute(
        "ALTER TABLE lore_relationships "
        "ADD COLUMN IF NOT EXISTS audience_kind TEXT NOT NULL DEFAULT 'table', "
        "ADD COLUMN IF NOT EXISTS audience_user_id UUID "
        "REFERENCES users (id) ON DELETE SET NULL, "
        "ADD COLUMN IF NOT EXISTS start_session_id UUID "
        "REFERENCES sessions (id) ON DELETE SET NULL, "
        "ADD COLUMN IF NOT EXISTS end_session_id UUID "
        "REFERENCES sessions (id) ON DELETE SET NULL"
    )
    op.execute(
        "ALTER TABLE lore_relationships "
        "DROP CONSTRAINT IF EXISTS ck_lore_relationships_audience_kind"
    )
    op.execute(
        "ALTER TABLE lore_relationships ADD CONSTRAINT "
        "ck_lore_relationships_audience_kind "
        f"CHECK ({_in('audience_kind', AUDIENCE_KINDS)})"
    )
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS lore_relationship_audience_people (
            id              UUID PRIMARY KEY,
            relationship_id UUID NOT NULL
                            REFERENCES lore_relationships (id) ON DELETE CASCADE,
            user_id         UUID REFERENCES users (id) ON DELETE CASCADE,
            character_id    UUID
                            REFERENCES campaign_characters (id) ON DELETE CASCADE,
            CONSTRAINT ck_lore_relationship_audience_people_who
                CHECK (num_nonnulls(user_id, character_id) = 1)
        )
        """
    )
    for column in ("relationship_id", "user_id", "character_id"):
        op.execute(
            "CREATE INDEX IF NOT EXISTS "
            f"ix_lore_relationship_audience_people_{column} "
            f"ON lore_relationship_audience_people ({column})"
        )

    # Links, references, and names.
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS lore_links (
            id            UUID PRIMARY KEY,
            campaign_id   UUID NOT NULL REFERENCES campaigns (id) ON DELETE CASCADE,
            from_entry_id UUID NOT NULL
                          REFERENCES lore_entries (id) ON DELETE CASCADE,
            to_entry_id   UUID REFERENCES lore_entries (id) ON DELETE SET NULL,
            to_title      TEXT NOT NULL,
            to_key        TEXT NOT NULL,
            section       TEXT,
            display       TEXT,
            embed         BOOLEAN NOT NULL DEFAULT false,
            block         TEXT,
            position      INTEGER NOT NULL
        )
        """
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_lore_links_from_entry_id "
        "ON lore_links (from_entry_id)"
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_lore_links_to_entry_id "
        "ON lore_links (to_entry_id)"
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_lore_links_campaign_key "
        "ON lore_links (campaign_id, to_key)"
    )
    op.execute(
        f"""
        CREATE TABLE IF NOT EXISTS lore_references (
            id            UUID PRIMARY KEY,
            campaign_id   UUID NOT NULL REFERENCES campaigns (id) ON DELETE CASCADE,
            lore_entry_id UUID NOT NULL
                          REFERENCES lore_entries (id) ON DELETE CASCADE,
            label         TEXT NOT NULL,
            kind          TEXT NOT NULL,
            url           TEXT,
            target_id     UUID,
            at_seconds    INTEGER,
            note          TEXT,
            block         TEXT,
            position      INTEGER NOT NULL,
            CONSTRAINT ck_lore_references_kind CHECK ({_in("kind", REFERENCE_KINDS)})
        )
        """
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_lore_references_lore_entry_id "
        "ON lore_references (lore_entry_id)"
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_lore_references_target "
        "ON lore_references (kind, target_id)"
    )
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS lore_name_targets (
            id            UUID PRIMARY KEY,
            campaign_id   UUID NOT NULL REFERENCES campaigns (id) ON DELETE CASCADE,
            name          TEXT NOT NULL,
            name_key      TEXT NOT NULL,
            lore_entry_id UUID NOT NULL
                          REFERENCES lore_entries (id) ON DELETE CASCADE,
            CONSTRAINT uq_lore_name_targets_campaign_name
                UNIQUE (campaign_id, name_key)
        )
        """
    )

    # A campaign's templates and reputation levels.
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS wiki_templates (
            id          UUID PRIMARY KEY,
            campaign_id UUID NOT NULL REFERENCES campaigns (id) ON DELETE CASCADE,
            entry_type  TEXT NOT NULL,
            text        TEXT NOT NULL,
            updated_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
            CONSTRAINT uq_wiki_templates_campaign_type
                UNIQUE (campaign_id, entry_type)
        )
        """
    )
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS reputation_levels (
            id          UUID PRIMARY KEY,
            campaign_id UUID NOT NULL REFERENCES campaigns (id) ON DELETE CASCADE,
            position    INTEGER NOT NULL,
            name        TEXT NOT NULL,
            CONSTRAINT uq_reputation_levels_campaign_position
                UNIQUE (campaign_id, position) DEFERRABLE INITIALLY DEFERRED
        )
        """
    )

    # Suggestions.
    op.execute("ALTER TYPE loredraftmode ADD VALUE IF NOT EXISTS 'suggestion'")
    op.execute(
        "ALTER TABLE lore_entry_drafts "
        "ADD COLUMN IF NOT EXISTS suggested_by UUID "
        "REFERENCES users (id) ON DELETE CASCADE, "
        "ADD COLUMN IF NOT EXISTS base_version_id UUID, "
        "ADD COLUMN IF NOT EXISTS current_timeline_events JSONB"
    )
    op.execute(
        "ALTER TABLE lore_entry_drafts "
        "DROP CONSTRAINT IF EXISTS uq_lore_entry_drafts_entry_id"
    )
    op.execute("DROP INDEX IF EXISTS uq_lore_entry_drafts_entry_id")
    op.execute(
        "CREATE UNIQUE INDEX IF NOT EXISTS uq_lore_entry_drafts_entry_id "
        "ON lore_entry_drafts (lore_entry_id) WHERE suggested_by IS NULL"
    )
    op.execute(
        "CREATE UNIQUE INDEX IF NOT EXISTS uq_lore_entry_drafts_suggestion "
        "ON lore_entry_drafts (lore_entry_id, suggested_by) "
        "WHERE suggested_by IS NOT NULL"
    )

    bind = op.get_bind()
    # Idempotent: a re-run starts the records from scratch.
    bind.execute(text("DELETE FROM lore_links"))
    bind.execute(text("DELETE FROM lore_references"))
    index_every_page(bind)


def downgrade() -> None:
    # Suggestions have nowhere to go: one draft per entry again.
    op.execute("DELETE FROM lore_entry_drafts WHERE suggested_by IS NOT NULL")
    op.execute("DROP INDEX IF EXISTS uq_lore_entry_drafts_suggestion")
    op.execute("DROP INDEX IF EXISTS uq_lore_entry_drafts_entry_id")
    op.execute(
        "ALTER TABLE lore_entry_drafts ADD CONSTRAINT uq_lore_entry_drafts_entry_id "
        "UNIQUE (lore_entry_id)"
    )
    op.execute(
        "ALTER TABLE lore_entry_drafts "
        "DROP COLUMN IF EXISTS current_timeline_events, "
        "DROP COLUMN IF EXISTS base_version_id, "
        "DROP COLUMN IF EXISTS suggested_by"
    )

    op.execute("DROP TABLE IF EXISTS reputation_levels")
    op.execute("DROP TABLE IF EXISTS wiki_templates")
    op.execute("DROP TABLE IF EXISTS lore_name_targets")
    op.execute("DROP TABLE IF EXISTS lore_references")
    op.execute("DROP TABLE IF EXISTS lore_links")

    # A relationship narrower than the table would be public in the old
    # schema: it goes back to the GMs' proposals queue instead.
    op.execute(
        "UPDATE lore_relationships SET proposed_by_bot = true, "
        "bot_proposed_at = COALESCE(bot_proposed_at, now()) "
        "WHERE audience_kind <> 'table'"
    )
    op.execute("DROP TABLE IF EXISTS lore_relationship_audience_people")
    op.execute(
        "ALTER TABLE lore_relationships "
        "DROP CONSTRAINT IF EXISTS ck_lore_relationships_audience_kind, "
        "DROP COLUMN IF EXISTS end_session_id, "
        "DROP COLUMN IF EXISTS start_session_id, "
        "DROP COLUMN IF EXISTS audience_user_id, "
        "DROP COLUMN IF EXISTS audience_kind"
    )

    op.execute("ALTER TABLE lore_entries DROP COLUMN IF EXISTS version_id")
    op.execute(
        "ALTER TABLE campaigns "
        "DROP CONSTRAINT IF EXISTS ck_campaigns_wiki_edit_mode, "
        "DROP COLUMN IF EXISTS wiki_edit_mode"
    )
