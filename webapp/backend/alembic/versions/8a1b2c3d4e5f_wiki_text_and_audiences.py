"""The wiki's text and page audiences (lane 8 PR 1, #734, IS-028, IS-127)

Two things.

**Pages get an audience.** ``lore_entries.audience_kind`` (lane 7's five
kinds, ``table`` for every existing page: they were all public) and
``audience_user_id``, and ``lore_entry_audience_people`` for a ``chosen``
audience's people — the shape ``app.services.audience_service.PeopleTable``
reads.

**The notes move into the text** ("nothing is lost", #593). A page's secrets
used to live beside its body, in ``gm_notes`` and ``player_private_notes``;
now they are blocks in it, which ``app/services/wiki_text.py`` renders for
each reader. For every page **and every version** (so History and "put back"
stay coherent):

* the body's own lines that would now read as block markers (a line starting
  ``:::``) are escaped with a backslash first, so no old text changes meaning;
* ``gm_notes`` becomes a ``:::gm`` block at the **top**;
* ``player_private_notes`` becomes a block at the **foot**, for the people
  who could read it: the page's *primary* owners. It names the character a
  primary owner plays that is linked to the page (``:::for Ossian Vale``), so
  it follows the character; failing that, the primary owners themselves
  (``:::for @Priya``); failing that — no primary owner who is still a member,
  or a name two characters or two players share, or one with a comma — it is
  a ``:::gm`` block. It never reaches anyone who couldn't read it before.
  (Today only a *primary* owner reads the private notes; the survey's "the
  page's character" would have widened them whenever the character and the
  primary owner differ, so the character is named only when its player *is* a
  primary owner.)

The two columns stay, unread, for one release; lane 8's clean-up migration
drops them.

Facts and timeline rows keep their JSON: ``visibility`` is read as an
audience (``public`` → ``table``, ``gm`` → ``gm``, ``player_private`` → the
page's primary owners), so nothing needs rewriting.

**Downgrade** reads the notes back out of the text: the top ``:::gm`` block
into ``gm_notes``, a ``:::for`` block at the foot into
``player_private_notes``, and **every other block's text into ``gm_notes``**
(the old schema has nowhere narrower to put it, and the body is public
there). A page narrower than the table has its whole body moved into
``gm_notes`` for the same reason — its title stays visible, which the old
schema cannot help. Then the table and the columns go. Lost on the way down:
who each page and block was for, beyond "GMs" and "everyone".

Revision ID: 8a1b2c3d4e5f
Revises: 7f2d0c1a3b4e
Create Date: 2026-09-26

"""

from __future__ import annotations

import re

from sqlalchemy import text

from alembic import op

# revision identifiers, used by Alembic.
revision = "8a1b2c3d4e5f"
down_revision = "7f2d0c1a3b4e"
branch_labels = None
depends_on = None

#: ``app.models.audience.AUDIENCE_KINDS`` (a test holds them equal).
AUDIENCE_KINDS = ("table", "party", "mine", "chosen", "gm")

# ── The text, frozen here: migrations don't import app code ─────────────────
# (the same rules as app/services/wiki_text.py on the day this was written;
# a test holds the two to the same output for the migration's inputs).

MARKER = re.compile(r"^[ \t]*:::(.*)$")
MARKER_LIKE = re.compile(r"^([ \t]*)(\\*:::.*)$")
ESCAPED = re.compile(r"^([ \t]*)\\(\\*:::.*)$")


def _norm(value: str | None) -> str:
    return (value or "").replace("\r\n", "\n").replace("\r", "\n")


def escape_body(body: str | None) -> str:
    """Only lines that would now be markers: everything else is untouched."""
    return "\n".join(
        re.sub(r"^([ \t]*):::", r"\1\\:::", line) if MARKER.match(line) else line
        for line in _norm(body).split("\n")
    )


def escape_notes(notes: str) -> str:
    """wiki_text.escape_markers: one more backslash on any marker-like line,
    so wiki_text.unescape_markers gives the notes back exactly."""
    return "\n".join(
        MARKER_LIKE.sub(r"\1\\\2", line) for line in _norm(notes).split("\n")
    )


def compose(
    gm_notes: str | None, body: str | None, private: str | None, header: str
) -> str:
    """wiki_text.compose_legacy, with the old body escaped."""
    parts: list[str] = []
    notes = _norm(gm_notes).strip("\n")
    if notes.strip():
        parts.append(f":::gm\n{escape_notes(notes)}\n:::")
    body_text = escape_body(body)
    if body_text.strip():
        parts.append(body_text)
    private_text = _norm(private).strip("\n")
    if private_text.strip():
        parts.append(f"{header}\n{escape_notes(private_text)}\n:::")
    return "\n\n".join(parts)


def _key(name: str) -> str:
    return " ".join(name.casefold().split())


def _nameable(name: str | None) -> bool:
    return bool(name and name.strip()) and "," not in name and not name.startswith("@")


def private_header(
    *,
    owner_ids: list,
    owner_characters: list[tuple],
    character_names: list[str],
    member_names: dict,
) -> str:
    """The foot block's header for a page's private notes.

    *owner_ids* are the page's primary owners who are still members,
    *owner_characters* ``(name, user_id)`` for characters linked to the page
    and played by one of them, *character_names* every character's name in
    the campaign, *member_names* ``{user_id: name}`` for every member.
    """
    character_keys = [_key(n) for n in character_names]
    names = sorted({name for name, _uid in owner_characters})
    covered = {uid for _name, uid in owner_characters}
    if (
        names
        and covered >= set(owner_ids)
        and all(_nameable(n) and character_keys.count(_key(n)) == 1 for n in names)
    ):
        return ":::for " + ", ".join(names)
    member_keys = [_key(n) for n in member_names.values() if n]
    people = sorted(member_names.get(uid) or "" for uid in owner_ids)
    if people and all(
        _nameable(n) and member_keys.count(_key(n)) == 1 for n in people
    ):
        return ":::for " + ", ".join(f"@{n}" for n in people)
    return ":::gm"


# ── Upgrade ──────────────────────────────────────────────────────────────────


def _in(column: str, values: tuple[str, ...]) -> str:
    return f"{column} IN ({', '.join(repr(v) for v in values)})"


def upgrade() -> None:
    op.execute(
        "ALTER TABLE lore_entries ADD COLUMN IF NOT EXISTS audience_kind TEXT "
        "NOT NULL DEFAULT 'table'"
    )
    op.execute(
        "ALTER TABLE lore_entries ADD COLUMN IF NOT EXISTS audience_user_id UUID "
        "REFERENCES users (id) ON DELETE SET NULL"
    )
    op.execute(
        "ALTER TABLE lore_entries DROP CONSTRAINT IF EXISTS "
        "ck_lore_entries_audience_kind"
    )
    op.execute(
        "ALTER TABLE lore_entries ADD CONSTRAINT ck_lore_entries_audience_kind "
        f"CHECK ({_in('audience_kind', AUDIENCE_KINDS)})"
    )
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS lore_entry_audience_people (
            id            UUID PRIMARY KEY,
            lore_entry_id UUID NOT NULL
                          REFERENCES lore_entries (id) ON DELETE CASCADE,
            user_id       UUID REFERENCES users (id) ON DELETE CASCADE,
            character_id  UUID
                          REFERENCES campaign_characters (id) ON DELETE CASCADE,
            CONSTRAINT ck_lore_entry_audience_people_who
                CHECK (num_nonnulls(user_id, character_id) = 1)
        )
        """
    )
    for column in ("lore_entry_id", "user_id", "character_id"):
        op.execute(
            f"CREATE INDEX IF NOT EXISTS ix_lore_entry_audience_people_{column} "
            f"ON lore_entry_audience_people ({column})"
        )
    move_notes_into_the_text(op.get_bind())


def _headers(bind) -> dict:
    """``{entry_id: header}`` for every page with private notes somewhere
    (on the page or on any of its versions)."""
    entries = bind.execute(
        text(
            "SELECT e.id, e.campaign_id FROM lore_entries e "
            "WHERE NULLIF(btrim(e.player_private_notes), '') IS NOT NULL "
            "OR EXISTS (SELECT 1 FROM lore_entry_versions v "
            "WHERE v.lore_entry_id = e.id "
            "AND NULLIF(btrim(v.player_private_notes), '') IS NOT NULL)"
        )
    ).all()
    if not entries:
        return {}
    campaigns = {row.campaign_id for row in entries}
    members: dict = {}
    for row in bind.execute(
        text(
            "SELECT m.campaign_id, m.user_id, "
            "COALESCE(NULLIF(u.display_name_override, ''), u.display_name) AS name "
            "FROM campaign_members m JOIN users u ON u.id = m.user_id "
            "WHERE m.campaign_id = ANY(:ids)"
        ),
        {"ids": list(campaigns)},
    ):
        members.setdefault(row.campaign_id, {})[row.user_id] = row.name
    characters: dict = {}
    linked: dict = {}
    for row in bind.execute(
        text(
            "SELECT campaign_id, user_id, name, lore_entry_id "
            "FROM campaign_characters WHERE campaign_id = ANY(:ids)"
        ),
        {"ids": list(campaigns)},
    ):
        characters.setdefault(row.campaign_id, []).append(row.name)
        if row.lore_entry_id is not None:
            linked.setdefault(row.lore_entry_id, []).append((row.name, row.user_id))
    owners: dict = {}
    for row in bind.execute(
        text(
            "SELECT lore_entry_id, user_id FROM lore_entry_owners "
            "WHERE owner_role = 'primary' AND lore_entry_id = ANY(:ids)"
        ),
        {"ids": [row.id for row in entries]},
    ):
        owners.setdefault(row.lore_entry_id, []).append(row.user_id)

    out = {}
    for entry in entries:
        member_names = members.get(entry.campaign_id, {})
        owner_ids = [u for u in owners.get(entry.id, []) if u in member_names]
        out[entry.id] = private_header(
            owner_ids=owner_ids,
            owner_characters=[
                (name, uid)
                for name, uid in linked.get(entry.id, [])
                if uid in owner_ids
            ],
            character_names=characters.get(entry.campaign_id, []),
            member_names=member_names,
        )
    return out


def _needs_work(row) -> bool:
    return bool(
        (row.gm_notes or "").strip()
        or (row.player_private_notes or "").strip()
        or ":::" in (row.body or "")
    )


def move_notes_into_the_text(bind) -> dict:
    """The data step. Returns counts, for the tests and the report."""
    headers = _headers(bind)
    counts = {
        "entries": 0,
        "versions": 0,
        "gm_blocks": 0,
        "private_blocks": 0,
        "private_as_gm": 0,
        "escaped_bodies": 0,
    }
    for table, key, count_key in (
        ("lore_entries", "id", "entries"),
        ("lore_entry_versions", "lore_entry_id", "versions"),
    ):
        rows = bind.execute(
            text(
                f"SELECT id, {key} AS entry_id, body, gm_notes, player_private_notes "
                f"FROM {table} WHERE NULLIF(btrim(gm_notes), '') IS NOT NULL "
                "OR NULLIF(btrim(player_private_notes), '') IS NOT NULL "
                "OR body LIKE '%:::%'"
            )
        ).all()
        for row in rows:
            if not _needs_work(row):
                continue
            header = headers.get(row.entry_id, ":::gm")
            new_body = compose(
                row.gm_notes, row.body, row.player_private_notes, header
            )
            if new_body == (row.body or ""):
                continue
            bind.execute(
                text(f"UPDATE {table} SET body = :body WHERE id = :id"),
                {"body": new_body, "id": row.id},
            )
            counts[count_key] += 1
            if (row.gm_notes or "").strip():
                counts["gm_blocks"] += 1
            if (row.player_private_notes or "").strip():
                counts["private_blocks"] += 1
                if header == ":::gm":
                    counts["private_as_gm"] += 1
            if escape_body(row.body) != _norm(row.body):
                counts["escaped_bodies"] += 1
    return counts


# ── Downgrade ────────────────────────────────────────────────────────────────


def split_everything(body: str | None) -> tuple[str | None, str, str | None]:
    """``(gm_notes, body, private_notes)`` for the old schema: the top
    ``:::gm`` block, the foot ``:::for`` block, and every other block's text
    folded into the GM notes (fail closed), markers unescaped."""
    lines = _norm(body).split("\n")
    # Tolerant scan: a stack of open blocks, a stray closer is text.
    regions: list[tuple[int, int]] = []  # top-level blocks, inclusive
    depth = 0
    start = 0
    for i, line in enumerate(lines):
        m = MARKER.match(line)
        if m is None:
            continue
        if m.group(1).strip():
            if depth == 0:
                start = i
            depth += 1
        elif depth:
            depth -= 1
            if depth == 0:
                regions.append((start, i))
    if depth:
        regions.append((start, len(lines) - 1))

    def content(region) -> str:
        a, b = region
        closer = MARKER.match(lines[b])
        closed = b > a and closer is not None and not closer.group(1).strip()
        inner = lines[a + 1 : b] if closed else lines[a + 1 : b + 1]
        return "\n".join(ESCAPED.sub(r"\1\2", line) for line in inner).strip("\n")

    gm_parts: list[str] = []
    private = None
    first = next((i for i, line in enumerate(lines) if line.strip()), None)
    last = next((i for i in range(len(lines) - 1, -1, -1) if lines[i].strip()), None)
    for region in regions:
        header = lines[region[0]].strip()
        kind = header[3:].split(None, 1)[0].lower() if len(header) > 3 else ""
        if region[0] == first and kind == "gm":
            gm_parts.insert(0, content(region))
        elif region[1] == last and kind == "for" and private is None:
            private = content(region)
        elif kind == "gm":
            gm_parts.append(content(region))
        else:
            gm_parts.append(f"({header[3:].strip()})\n{content(region)}")
    hidden = {i for a, b in regions for i in range(a, b + 1)}
    kept = [
        ESCAPED.sub(r"\1\2", line) for i, line in enumerate(lines) if i not in hidden
    ]
    rest = re.sub(r"\n{3,}", "\n\n", "\n".join(kept)).strip("\n")
    gm = "\n\n".join(p for p in gm_parts if p.strip()) or None
    return gm, rest, private or None


def downgrade() -> None:
    bind = op.get_bind()
    for table in ("lore_entries", "lore_entry_versions"):
        # The text is the truth: the old columns were unread since the
        # upgrade, so a note deleted since must not come back from them.
        bind.execute(
            text(
                f"UPDATE {table} SET gm_notes = NULL, player_private_notes = NULL "
                "WHERE body NOT LIKE '%:::%'"
            )
        )
        rows = bind.execute(
            text(f"SELECT id, body FROM {table} WHERE body LIKE '%:::%'")
        ).all()
        for row in rows:
            gm, body, private = split_everything(row.body)
            bind.execute(
                text(
                    f"UPDATE {table} SET body = :body, gm_notes = :gm, "
                    "player_private_notes = :private WHERE id = :id"
                ),
                {"body": body, "gm": gm, "private": private, "id": row.id},
            )
    # A page only some could read: the old schema has no such thing, so its
    # body becomes GM notes rather than public text.
    bind.execute(
        text(
            "UPDATE lore_entries SET "
            "gm_notes = CASE WHEN NULLIF(btrim(body), '') IS NULL THEN gm_notes "
            "WHEN NULLIF(btrim(gm_notes), '') IS NULL THEN body "
            "ELSE body || E'\\n\\n' || gm_notes END, "
            "body = '' WHERE audience_kind <> 'table'"
        )
    )
    op.execute("DROP TABLE IF EXISTS lore_entry_audience_people")
    op.execute(
        "ALTER TABLE lore_entries DROP CONSTRAINT IF EXISTS "
        "ck_lore_entries_audience_kind"
    )
    op.execute("ALTER TABLE lore_entries DROP COLUMN IF EXISTS audience_user_id")
    op.execute("ALTER TABLE lore_entries DROP COLUMN IF EXISTS audience_kind")
