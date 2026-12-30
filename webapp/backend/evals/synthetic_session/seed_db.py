"""Seed a database with the campaign, members, links and characters the scene needs.

The point of this script is a single assertion the rest of the harness cannot
make on its own: that ``speaker_service.resolve_speakers`` produces the labels
the manifest says it will, **against real rows**. Every existing test of that
function builds its inputs by hand; nothing has ever checked that the row shapes
a real campaign actually has resolve the way the code assumes.

Three label paths, one per roster entry, and all three are load-bearing:

* **GM** -- a ``CampaignMember`` with ``role=gm``. The reserved ``"GM"`` label
  wins even if that member also has a character.
* **linked player with a character** -- ``PlatformLink`` (discord) -> ``User``
  -> ``CampaignMember`` -> one active ``CampaignCharacter``. The label is the
  character's name.
* **unlinked guest** -- a Discord id with no ``PlatformLink`` at all. The label
  falls back to the display name from ``speakers.json`` and the role is
  ``unknown``. This is the row the #344 snowflake-as-value fixture needs: with a
  *linked* owner ``resolve_speakers`` recovers the name from the database and
  the broken path is never taken.

## The links are seeded **verified**, and that is load-bearing (#506)

``attendance_service`` resolves Discord ids to members through verified links
only -- an unclaimed link must never drive attendance -- so a fixture whose
links have a null ``verified_at`` seeds a roster the attendance path cannot
see. It did, for a release: a live run produced
``{'spoke': 0, 'in_channel_silent': 0, 'unmatched': 5}``. All five captured
speakers came back as strangers, four of them people the database plainly
knows, and the uncaptured member check (#114) -- one of the things this fixture
exists to exercise -- was never reached, because a silent member is only
proposed once their id resolves. ``--verify`` now checks the links as well as
the labels.

## Idempotence, and why it is by deletion

Re-running replaces the fixture's rows rather than adding to them, and it does
that by deleting the campaign (which cascades) and rebuilding. An upsert would
be gentler but would also let a half-changed roster survive a re-run, and a
fixture that silently keeps a stale character name is worse than one that takes
two seconds longer.

It only ever touches ids derived from the fixture's own namespace -- see
``_uuid5`` -- so it cannot collide with real data even if pointed at a
populated database by mistake. It still refuses to run without
``--i-know-this-writes``, because "cannot collide" is a claim about this code
and not about the database it is aimed at.

Usage::

    python -m evals.synthetic_session.seed_db --print-sql
    DATABASE_URL=postgresql+asyncpg://... \\
      python -m evals.synthetic_session.seed_db --i-know-this-writes --verify

``--print-sql`` opens no connection, but it does still need the app's settings
to *import* (``app.config.Settings()`` validates on import, so ``SECRET_KEY``,
``DATABASE_URL``, ``DATABASE_MIGRATE_URL`` and the four ``OIDC_*`` values must be
present even though nothing reads them). The same is true of the eval harness's
own CI job, which is why it sets dummy values.
"""

from __future__ import annotations

import argparse
import asyncio
import os
import sys
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from evals.synthetic_session import assemble, paths, roster

#: All fixture ids are UUID5 under this namespace, so they are stable across
#: runs and machines and cannot be mistaken for production ids.
FIXTURE_NAMESPACE = uuid.UUID("433f1e5a-0000-4000-8000-000000000433")

CAMPAIGN_NAME = "Halloway Reach (synthetic session fixture #433)"
SESSION_TITLE = "The tide mill (synthetic session fixture #433)"
GUILD_ID = "900000000000000900"
CHANNEL_ID = "900000000000000901"

#: When the fixture's Discord links were "claimed" (#506).
#:
#: Fixed rather than ``now()``, in keeping with the seeded ids above: two seeds
#: of the same fixture should differ in nothing a query can see.
#:
#: Non-null is the load-bearing part. ``attendance_service`` resolves Discord
#: ids to members through **verified** links only -- an unclaimed link must
#: never drive attendance -- so links seeded without this resolved nobody, and
#: the attendance autofill path came back
#: ``{'spoke': 0, 'in_channel_silent': 0, 'unmatched': 5}`` on a live run:
#: every captured speaker reported as a stranger, and no silent member
#: proposed at all. The production flow that sets this is ``routers/auth.py``'s
#: link claim, and every real link the bot acts on has been through it.
LINK_VERIFIED_AT = datetime(2026, 1, 1, tzinfo=timezone.utc)


def _uuid5(*parts: str) -> uuid.UUID:
    return uuid.uuid5(FIXTURE_NAMESPACE, "/".join(parts))


CAMPAIGN_ID = _uuid5("campaign")
SESSION_ID = _uuid5("session")


def user_id_for(discord_user_id: str) -> uuid.UUID:
    return _uuid5("user", discord_user_id)


@dataclass(frozen=True)
class SeedPlan:
    """What seeding will write, in a form that can be printed without a database."""

    campaign_id: uuid.UUID
    session_id: uuid.UUID
    users: tuple[tuple[uuid.UUID, str, str], ...]
    """(user_id, display_name, discord_user_id) for linked members only."""

    members: tuple[tuple[uuid.UUID, str], ...]
    """(user_id, role)."""

    characters: tuple[tuple[uuid.UUID, str], ...]
    """(user_id, character name)."""

    unlinked: tuple[str, ...]
    """Discord ids that deliberately have no link, member row, or user."""


def plan() -> SeedPlan:
    users: list[tuple[uuid.UUID, str, str]] = []
    members: list[tuple[uuid.UUID, str]] = []
    characters: list[tuple[uuid.UUID, str]] = []
    unlinked: list[str] = []
    for speaker in roster.SPEAKERS:
        if not speaker.linked:
            unlinked.append(speaker.discord_user_id)
            continue
        uid = user_id_for(speaker.discord_user_id)
        users.append((uid, speaker.display_name, speaker.discord_user_id))
        members.append((uid, "gm" if speaker.role == "gm" else "player"))
        for name in speaker.characters:
            characters.append((uid, name))
    return SeedPlan(
        campaign_id=CAMPAIGN_ID,
        session_id=SESSION_ID,
        users=tuple(users),
        members=tuple(members),
        characters=tuple(characters),
        unlinked=tuple(unlinked),
    )


def owner_id(seed: SeedPlan) -> uuid.UUID:
    """The campaign's owner (#644): the first GM, as the migration would pick.

    The users are inserted before the campaign, so the NOT NULL, ON DELETE
    RESTRICT ``campaigns.owner_id`` always has a row to point at.
    """
    for uid, role in seed.members:
        if role == "gm":
            return uid
    return seed.members[0][0]


def render_sql(seed: SeedPlan) -> str:
    """A readable, non-executable rendering of what seeding does.

    Not used to seed -- the real path goes through the app's own models, so the
    fixture cannot drift from the schema without the ORM complaining. This
    exists so the effect can be reviewed, and so ``--print-sql`` gives an answer
    without a database to point at.
    """
    lines = [
        "-- Synthetic session fixture (#433). Ids are UUID5 under",
        f"-- {FIXTURE_NAMESPACE}, so they are stable and cannot collide.",
        f"DELETE FROM campaigns WHERE id = '{seed.campaign_id}';  "
        "-- cascades to members, characters, sessions",
    ]
    for uid, name, discord in seed.users:
        lines.append(
            f"INSERT INTO users (id, oidc_sub, oidc_issuer, display_name) VALUES "
            f"('{uid}', 'synthetic-433:{discord}', "
            f"'https://synthetic.invalid/433', '{name}');"
        )
        lines.append(
            f"INSERT INTO platform_links "
            f"(id, user_id, platform, platform_user_id, verified_at) VALUES "
            f"('{_uuid5('link', discord)}', '{uid}', 'discord', '{discord}', "
            f"'{LINK_VERIFIED_AT.isoformat()}');  "
            "-- verified: attendance resolves through verified links only"
        )
    lines.append(
        f"INSERT INTO campaigns (id, name, guild_id, owner_id) VALUES "
        f"('{seed.campaign_id}', '{CAMPAIGN_NAME}', '{GUILD_ID}', "
        f"'{owner_id(seed)}');"
    )
    for uid, role in seed.members:
        lines.append(
            f"INSERT INTO campaign_members (campaign_id, user_id, role) VALUES "
            f"('{seed.campaign_id}', '{uid}', '{role}');"
        )
    for uid, name in seed.characters:
        lines.append(
            f"INSERT INTO campaign_characters "
            f"(id, campaign_id, user_id, name, is_active, position) VALUES "
            f"('{_uuid5('character', str(uid), name)}', '{seed.campaign_id}', "
            f"'{uid}', '{name}', true, 0);"
        )
    lines.append(
        f"INSERT INTO sessions (id, campaign_id, title, scheduling_mode, status, "
        f"created_by) VALUES ('{seed.session_id}', '{seed.campaign_id}', "
        f"'{SESSION_TITLE}', 'direct', 'completed', '{seed.users[0][0]}');"
    )
    for discord in seed.unlinked:
        lines.append(
            f"-- {discord} is deliberately absent: the unlinked guest path "
            "(#344) needs an owner the database does not know."
        )
    return "\n".join(lines) + "\n"


async def seed(database_url: str | None = None) -> SeedPlan:
    """Write the fixture's rows through the app's own models."""
    from sqlalchemy import delete, select
    from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

    from app.models.campaign import Campaign, CampaignMember, MemberRole
    from app.models.campaign_character import CampaignCharacter
    from app.models.platform_link import PlatformLink, PlatformType
    from app.models.session import SchedulingMode, Session, SessionStatus
    from app.models.user import User

    url = database_url or os.environ.get("DATABASE_URL")
    if not url:
        raise SystemExit("DATABASE_URL is not set and --database-url was not given")

    seed_plan = plan()
    engine = create_async_engine(url, echo=False)
    try:
        async with AsyncSession(engine) as db:
            # Delete the campaign first (cascades to members, characters and
            # sessions), then the users, which the campaign no longer references.
            await db.execute(delete(Campaign).where(Campaign.id == CAMPAIGN_ID))
            user_ids = [uid for uid, _, _ in seed_plan.users]
            await db.execute(
                delete(PlatformLink).where(PlatformLink.user_id.in_(user_ids))
            )
            await db.execute(delete(User).where(User.id.in_(user_ids)))
            await db.commit()

            for uid, name, discord in seed_plan.users:
                db.add(
                    User(
                        id=uid,
                        oidc_sub=f"synthetic-433:{discord}",
                        oidc_issuer="https://synthetic.invalid/433",
                        display_name=name,
                    )
                )
                db.add(
                    PlatformLink(
                        id=_uuid5("link", discord),
                        user_id=uid,
                        platform=PlatformType.discord,
                        platform_user_id=discord,
                        # See LINK_VERIFIED_AT: without this the fixture's
                        # links exist and resolve nobody, because attendance
                        # deliberately ignores unclaimed ones.
                        verified_at=LINK_VERIFIED_AT,
                    )
                )
            db.add(
                Campaign(
                    id=CAMPAIGN_ID,
                    name=CAMPAIGN_NAME,
                    ai_enabled=True,
                    guild_id=GUILD_ID,
                    owner_id=owner_id(seed_plan),
                )
            )
            await db.flush()

            for uid, role in seed_plan.members:
                db.add(
                    CampaignMember(
                        campaign_id=CAMPAIGN_ID,
                        user_id=uid,
                        role=MemberRole.gm if role == "gm" else MemberRole.player,
                    )
                )
            await db.flush()

            for uid, name in seed_plan.characters:
                db.add(
                    CampaignCharacter(
                        id=_uuid5("character", str(uid), name),
                        campaign_id=CAMPAIGN_ID,
                        user_id=uid,
                        name=name,
                        is_active=True,
                        position=0,
                    )
                )
            db.add(
                Session(
                    id=SESSION_ID,
                    campaign_id=CAMPAIGN_ID,
                    title=SESSION_TITLE,
                    scheduling_mode=SchedulingMode.direct,
                    status=SessionStatus.completed,
                    created_by=seed_plan.users[0][0],
                    confirmed_time=datetime.now(timezone.utc) - timedelta(hours=2),
                )
            )
            await db.commit()

            # Read the campaign back rather than trusting the writes. A seed
            # script that reports success without checking is the same class of
            # mistake as a fixture that asserts the mapping it created.
            found = (
                (
                    await db.execute(
                        select(CampaignMember).where(
                            CampaignMember.campaign_id == CAMPAIGN_ID
                        )
                    )
                )
                .scalars()
                .all()
            )
            if len(found) != len(seed_plan.members):
                raise RuntimeError(
                    f"seeded {len(seed_plan.members)} members but read back "
                    f"{len(found)}"
                )
    finally:
        await engine.dispose()
    return seed_plan


async def verify_labels(database_url: str | None = None) -> list[str]:
    """Resolve the fixture's speakers against the seeded rows and diff the labels.

    This is the assertion the seeding exists for. Returned as a list of
    problems so a caller can print all of them.
    """
    from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

    from app.services import speaker_service

    manifest = assemble.load_manifest()
    speakers = {
        s["discord_user_id"]: s["display_name"]
        for s in manifest["speakers"]
        if s["has_track"]
    }
    expected = {
        s["discord_user_id"]: (s["expected_label"], s["expected_role"])
        for s in manifest["speakers"]
        if s["has_track"]
    }

    url = database_url or os.environ.get("DATABASE_URL")
    engine = create_async_engine(url, echo=False)
    problems: list[str] = []
    try:
        async with AsyncSession(engine) as db:
            identities = await speaker_service.resolve_speakers(
                db, CAMPAIGN_ID, speakers, session_id=SESSION_ID
            )
    finally:
        await engine.dispose()

    got = {i.owner_id: (i.label, i.role) for i in identities}
    for owner, (label, role) in sorted(expected.items()):
        if owner not in got:
            problems.append(f"{owner}: no identity resolved")
            continue
        if got[owner] != (label, role):
            problems.append(
                f"{owner}: resolved {got[owner]!r}, manifest says {(label, role)!r}"
            )
    for owner in got:
        if owner not in expected:
            problems.append(f"{owner}: resolved an identity the manifest does not name")
    return problems


async def verify_links(database_url: str | None = None) -> list[str]:
    """Every seeded Discord link exists and is **verified** (#506).

    Cheap -- one indexed select -- and it catches the failure that made the
    attendance half of this fixture untestable for a release. An unverified
    link is not a broken row: it is a row that exists, joins, and is then
    deliberately ignored by ``attendance_service``, so the symptom is five
    known players reported as unmatched strangers with nothing raised anywhere.
    Exactly the shape of defect this harness was built to make loud.

    What ``--verify`` cannot check is the other half -- that Dunmar (the silent
    track) and Marn (presence only) come back as ``in_channel_silent`` -- which
    needs a processed session. See README.md -> "The full live run".
    """
    from sqlalchemy import select
    from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

    from app.models.platform_link import PlatformLink

    seed_plan = plan()
    expected = {discord for _, _, discord in seed_plan.users}
    url = database_url or os.environ.get("DATABASE_URL")
    engine = create_async_engine(url, echo=False)
    problems: list[str] = []
    try:
        async with AsyncSession(engine) as db:
            rows = (
                (
                    await db.execute(
                        select(PlatformLink).where(
                            PlatformLink.platform_user_id.in_(sorted(expected))
                        )
                    )
                )
                .scalars()
                .all()
            )
    finally:
        await engine.dispose()

    found = {row.platform_user_id: row for row in rows}
    for discord in sorted(expected):
        row = found.get(discord)
        if row is None:
            problems.append(f"{discord}: no platform link was seeded")
        elif row.verified_at is None:
            problems.append(
                f"{discord}: link is not verified, so attendance will treat "
                "this member as a stranger"
            )
    return problems


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database-url", default=None)
    parser.add_argument(
        "--print-sql",
        action="store_true",
        help="Print the equivalent SQL and exit without touching a database.",
    )
    parser.add_argument(
        "--verify",
        action="store_true",
        help=(
            "After seeding, resolve every speaker and diff against the "
            "manifest, and check every seeded Discord link is verified."
        ),
    )
    parser.add_argument("--i-know-this-writes", action="store_true")
    args = parser.parse_args(argv)

    if args.print_sql:
        print(render_sql(plan()))
        return 0
    if not args.i_know_this_writes:
        parser.error(
            "seeding writes to the database named by DATABASE_URL. Pass "
            "--i-know-this-writes, or --print-sql to see what it would do."
        )

    seeded = asyncio.run(seed(args.database_url))
    print(
        f"seeded campaign {seeded.campaign_id} with {len(seeded.members)} member(s), "
        f"{len(seeded.characters)} character(s), "
        f"{len(seeded.unlinked)} deliberately unlinked speaker(s)"
    )
    print(f"session {seeded.session_id}")
    print(f"manifest {paths.MANIFEST_PATH}")
    if args.verify:
        problems = asyncio.run(verify_labels(args.database_url))
        for problem in problems:
            print(f"  MISMATCH {problem}")
        link_problems = asyncio.run(verify_links(args.database_url))
        for problem in link_problems:
            print(f"  LINK {problem}")
        if problems or link_problems:
            return 1
        print("  every speaker resolved to the label the manifest expects")
        print(
            f"  every one of the {len(seeded.users)} seeded Discord links is "
            "verified, so attendance can resolve them"
        )
        print(
            "  after a live run, expect attendance proposals of 4 spoke "
            "(GM, Ilsa, Rook, Petra), 2 in_channel_silent (Dunmar's silent "
            "track, Marn's presence) and 1 unmatched (Corvin, deliberately "
            "unlinked) -- see README.md, 'The full live run'"
        )
    return 0


if __name__ == "__main__":
    sys.exit(main())
