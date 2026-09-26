"""A roster without a database, for the text tests (lane 8, #734).

The same people as :mod:`tests.discussions.world`, built as an
:class:`~app.services.audience_service.Roster` directly so the parser, the
renderer and the merge can be tested (and fuzzed) without Postgres.
"""

from __future__ import annotations

import uuid

from app.services.audience_service import Character, Person, Roster

CAMPAIGN = uuid.UUID(int=100)
U = {
    name: uuid.UUID(int=i + 1)
    for i, name in enumerate(["dana", "joss", "priya", "marcus", "tomas", "ines", "ade"])
}
GMS = {"dana", "joss"}
C = {
    "Ossian Vale": (uuid.UUID(int=201), "priya", True),
    "Wren Halloway": (uuid.UUID(int=202), "marcus", True),
    "Bastian Crowe": (uuid.UUID(int=203), "tomas", True),
    "Old Bastian": (uuid.UUID(int=204), "tomas", False),
    "Nix Tallow": (uuid.UUID(int=205), "ines", False),
}
NAMES = {
    "dana": "Dana",
    "joss": "Joss",
    "priya": "Priya",
    "marcus": "Marcus",
    "tomas": "Tomás",
    "ines": "Ines",
    "ade": "Ade",
}


def roster(extra_characters: dict | None = None) -> Roster:
    characters = dict(C)
    characters.update(extra_characters or {})
    return Roster(
        campaign_id=CAMPAIGN,
        people={
            uid: Person(
                user_id=uid, name=NAMES[name], pronouns=None, is_gm=name in GMS
            )
            for name, uid in U.items()
        },
        characters={
            cid: Character(
                id=cid, user_id=U[owner], name=cname, pronouns=None, is_active=active
            )
            for cname, (cid, owner, active) in characters.items()
        },
    )


ROSTER = roster()


def viewer(name: str):
    return ROSTER.viewer(U[name])
