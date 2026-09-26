"""Deterministic identities for everything the seed writes.

Every row id is ``uuid5(NAMESPACE, key)`` for a stable, human-readable key such
as ``"session:amberwake:12"`` or ``"segment:amberwake:12:0034"``. Two runs of
the seed, a month apart or on two machines, therefore write the same ids, which
is what makes ``--reset`` a true rebuild rather than a new campaign every time.

Every random choice goes through :func:`rng`, which is seeded from a fixed
integer and a stable label, never from the clock.
"""

from __future__ import annotations

import random
import uuid
import zlib

#: Fixed for ever. Changing it changes every id the seed has ever written, and a
#: ``--reset`` would then leave the previous campaign behind instead of
#: replacing it.
NAMESPACE = uuid.UUID("8f0e6a51-3c1d-5b7e-9a2f-0d45c2b1a821")

#: The one seed every random choice derives from.
SEED = 821

#: The issuer every invented user carries. No identity provider issues it, so
#: none of these accounts can ever sign in.
DEMO_ISSUER = "demo-seed"


def did(key: str) -> uuid.UUID:
    """The id for *key*. Same key, same id, always."""
    return uuid.uuid5(NAMESPACE, key)


def rng(label: str) -> random.Random:
    """A generator for one purpose, seeded from :data:`SEED` and *label*.

    One generator per purpose rather than one for the whole run, so that adding
    a session script (which draws filler) does not reshuffle the loot, the
    votes or anything else drawn after it.
    """
    return random.Random(SEED * 1_000_003 + zlib.crc32(label.encode("utf-8")))
