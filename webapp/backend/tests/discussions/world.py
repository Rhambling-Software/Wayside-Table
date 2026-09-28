"""A campaign to talk in, and a client that can be anyone (lane 7, #733).

Shared by the discussions tests. The fiction is invented: *The Amberwake
Accord*, run by Dana with Joss as co-GM.

=========  ======================  =========================================
who        role                    characters
=========  ======================  =========================================
dana       GM
joss       GM (co-GM)
priya      player                  Ossian Vale (active)
marcus     player                  Wren Halloway (active)
tomas      player                  Bastian Crowe (active), Old Bastian (not)
ines       player                  Nix Tallow (**not active**: outside the party)
ade        player                  none (outside the party)
kit        not a member
=========  ======================  =========================================

**One client, many people.** The conftest's client fixtures override the
current user on the module-level app, so two of them in one test are both
whoever ran last. :class:`Api` sets the override before every request instead,
so a crawl can walk as each reader in turn and mean it.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field

import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.dependencies import get_current_user
from app.database import get_db
from app.main import app
from app.models.campaign import Campaign, CampaignMember, MemberRole
from app.models.campaign_character import CampaignCharacter
from app.models.lore_entry import LoreEntry, LoreType
from app.models.quest import QuestDetails
from app.models.session import SchedulingMode, Session, SessionStatus
from app.models.user import User

PEOPLE = {
    "dana": MemberRole.gm,
    "joss": MemberRole.gm,
    "priya": MemberRole.player,
    "marcus": MemberRole.player,
    "tomas": MemberRole.player,
    "ines": MemberRole.player,
    "ade": MemberRole.player,
    "kit": None,
}
NAMES = {
    "dana": "Dana",
    "joss": "Joss",
    "priya": "Priya",
    "marcus": "Marcus",
    "tomas": "Tomás",
    "ines": "Ines",
    "ade": "Ade",
    "kit": "Kit",
}
#: (owner, name, active)
CHARACTERS = [
    ("priya", "Ossian Vale", True),
    ("marcus", "Wren Halloway", True),
    ("tomas", "Bastian Crowe", True),
    ("tomas", "Old Bastian", False),
    ("ines", "Nix Tallow", False),
]
GMS = ("dana", "joss")
MEMBERS = tuple(name for name, role in PEOPLE.items() if role is not None)
PLAYERS = tuple(name for name in MEMBERS if name not in GMS)


@dataclass
class World:
    campaign: Campaign
    users: dict[str, User]
    characters: dict[str, CampaignCharacter]
    played: Session
    upcoming: Session
    cancelled: Session
    article: LoreEntry
    proposal: LoreEntry
    trashed_article: LoreEntry
    quest: LoreEntry
    """A quest page (lane 8 PR 4): ``table``-audience, so players can see it."""
    secret_quest: LoreEntry
    """A GM-only quest page."""
    other_campaign: Campaign
    other_session: Session
    extra: dict = field(default_factory=dict)

    def id(self, name: str) -> uuid.UUID:
        return self.users[name].id


async def build_world(db: AsyncSession) -> World:
    users = {}
    for key in PEOPLE:
        user = User(
            oidc_sub=f"{key}-{uuid.uuid4()}",
            oidc_issuer="http://test-issuer",
            display_name=NAMES[key],
            email=f"{key}@amberwake.example",
            pronouns="she/her" if key in ("dana", "priya", "ines") else None,
        )
        db.add(user)
        users[key] = user
    await db.flush()

    campaign = Campaign(name="The Amberwake Accord", owner_id=users["dana"].id)
    other = Campaign(name="The Tuesday Tide", owner_id=users["kit"].id)
    db.add_all([campaign, other])
    await db.flush()
    for key, role in PEOPLE.items():
        if role is not None:
            db.add(
                CampaignMember(
                    campaign_id=campaign.id, user_id=users[key].id, role=role
                )
            )
    db.add(
        CampaignMember(
            campaign_id=other.id, user_id=users["kit"].id, role=MemberRole.gm
        )
    )
    await db.flush()

    characters = {}
    for position, (owner, name, active) in enumerate(CHARACTERS):
        character = CampaignCharacter(
            campaign_id=campaign.id,
            user_id=users[owner].id,
            name=name,
            is_active=active,
            position=position,
        )
        db.add(character)
        characters[name] = character
    await db.flush()

    def _session(camp: Campaign, title: str, status: SessionStatus) -> Session:
        s = Session(
            campaign_id=camp.id,
            title=title,
            scheduling_mode=SchedulingMode.direct,
            status=status,
            created_by=users["dana"].id if camp is campaign else users["kit"].id,
        )
        db.add(s)
        return s

    played = _session(campaign, "The Tidewright's Bargain", SessionStatus.completed)
    upcoming = _session(campaign, "Kettlebridge at dusk", SessionStatus.confirmed)
    cancelled = _session(campaign, "The flooded crossing", SessionStatus.cancelled)
    other_session = _session(other, "Elsewhere", SessionStatus.completed)
    await db.flush()

    def _entry(title: str, **kw) -> LoreEntry:
        e = LoreEntry(
            campaign_id=campaign.id,
            entry_type=LoreType.document,
            title=title,
            body="Kept by the harbour office.",
            **kw,
        )
        db.add(e)
        return e

    from datetime import datetime, timezone

    article = _entry("The Tidewatch Ledger")
    proposal = _entry("A ledger the bot guessed at", proposed_by_bot=True)
    trashed = _entry("A torn page", deleted_at=datetime.now(timezone.utc))
    quest = LoreEntry(
        campaign_id=campaign.id,
        entry_type=LoreType.quest,
        title="Where Sister Quill has been",
        body="",
        audience_kind="table",
    )
    secret_quest = LoreEntry(
        campaign_id=campaign.id,
        entry_type=LoreType.quest,
        title="The Survey Office's debt",
        body="",
        audience_kind="gm",
    )
    db.add_all([quest, secret_quest])
    await db.flush()
    quest_details = QuestDetails(lore_entry_id=quest.id)
    secret_quest_details = QuestDetails(lore_entry_id=secret_quest.id)
    db.add_all([quest_details, secret_quest_details])
    await db.flush()

    return World(
        campaign=campaign,
        users=users,
        characters=characters,
        played=played,
        upcoming=upcoming,
        cancelled=cancelled,
        article=article,
        proposal=proposal,
        trashed_article=trashed,
        quest=quest,
        secret_quest=secret_quest,
        other_campaign=other,
        other_session=other_session,
        extra={
            "quest_details": quest_details,
            "secret_quest_details": secret_quest_details,
        },
    )


class Api:
    """An HTTP client that is whoever the call names."""

    def __init__(self, client: AsyncClient, world: World):
        self.client = client
        self.world = world

    async def __call__(self, who: str, method: str, url: str, **kwargs):
        user = self.world.users[who]

        async def _user():
            return user

        app.dependency_overrides[get_current_user] = _user
        return await self.client.request(method, url, **kwargs)

    # Shorthands for the common calls.
    async def start(self, who: str, **payload):
        response = await self(
            who,
            "POST",
            f"/api/campaigns/{self.world.campaign.id}/discussions",
            json=payload,
        )
        assert response.status_code == 201, response.text
        return response.json()

    async def reply(self, who: str, thread_id, body: str, audience=None):
        payload = {"body": body}
        if audience is not None:
            payload["audience"] = audience
        response = await self(
            who, "POST", f"/api/discussions/{thread_id}/posts", json=payload
        )
        assert response.status_code == 201, response.text
        return response.json()


@pytest_asyncio.fixture
async def world(db: AsyncSession) -> World:
    return await build_world(db)


@pytest_asyncio.fixture
async def api(db: AsyncSession, world: World):
    async def _get_db():
        yield db

    app.dependency_overrides[get_db] = _get_db
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as client:
        yield Api(client, world)
    app.dependency_overrides.clear()
