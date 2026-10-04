"""What a campaign's export does with pronouns (#999; #653's open question).

Written down as it is, not changed. An export is a file a GM takes to another
server, and it carries members by display name. So:

* **a character's pronouns travel**, on each of the member's characters and on
  the character's wiki page, like the rest of the fiction;
* **a player's own do not**: ``users.pronouns`` is in no member of the zip.
  A person's pronouns are theirs to give to a server, and a file leaving this
  one attached to their name is not them giving them. Whether it should carry
  them is a question for the owner; until it is answered, this is the guard
  that the answer stays "no" rather than changing by accident.

The table is the discussions tests' (:mod:`tests.discussions.world`).
"""

from __future__ import annotations

from app.models.lore_entry import LoreEntry, LoreType
from tests.export.test_export_bin import _export

#: Nobody else's, so a hit in the file is this test's own row.
PLAYERS = "xe/xyr-999"
CHARACTERS = "ey/em-999"
PAGES = "fae/faer-999"


async def test_the_export_carries_the_fictions_pronouns_and_no_players(api, world, db):
    world.users["marcus"].pronouns = PLAYERS
    world.users["dana"].pronouns = PLAYERS
    world.characters["Wren Halloway"].pronouns = CHARACTERS
    db.add(
        LoreEntry(
            campaign_id=world.campaign.id,
            entry_type=LoreType.npc,
            title="Captain Ilse Varn",
            body="Runs the Amber Gull.",
            pronouns=PAGES,
        )
    )
    await db.flush()

    _content, archive, data = await _export(api, world)

    marcus = next(m for m in data["members"] if m["display_name"] == "Marcus")
    # The character's, on the character (and on the old one-character keys).
    assert marcus["character_pronouns"] == CHARACTERS
    assert [c["pronouns"] for c in marcus["characters"]] == [CHARACTERS]
    # The player's own key is not there at all.
    assert "pronouns" not in marcus
    ilse = next(e for e in data["lore_entries"] if e["title"] == "Captain Ilse Varn")
    assert ilse["pronouns"] == PAGES

    # And not anywhere else in the file, under any key or in any page.
    for name in archive.namelist():
        text = archive.read(name).decode("utf-8", errors="replace")
        assert PLAYERS not in text, name


async def test_members_md_says_whose_the_pronouns_are(api, world, db):
    """``members.md`` printed a character's pronouns straight after the
    player's name and role — "**Marcus** (Player) — *Wren Halloway* (ey/em)"
    — where they read as Marcus's own, and for a member with pronouns and no
    character name they stood beside the player's name alone (#991). The
    character is on a line of its own now, and its pronouns say whose they
    are."""
    world.users["marcus"].pronouns = PLAYERS
    world.characters["Wren Halloway"].pronouns = CHARACTERS
    # A character nobody has named yet, with pronouns all the same.
    nameless = world.characters["Nix Tallow"]
    nameless.is_active = True
    nameless.name = ""
    nameless.pronouns = PAGES
    await db.flush()

    _content, archive, _data = await _export(api, world)
    lines = archive.read("members.md").decode("utf-8").split("\n")

    marcus = lines.index("- **Marcus** (Player)")
    assert lines[marcus + 1] == (
        f"  - Character: *Wren Halloway* (the character's pronouns: {CHARACTERS})"
    )
    ines = lines.index("- **Ines** (Player)")
    assert lines[ines + 1] == (
        f"  - Character: *Unnamed* (the character's pronouns: {PAGES})"
    )
    # No pronouns on any line that names a player, and never a player's own.
    for line in lines:
        if line.startswith("- **"):
            assert "(" not in line.split("**")[2].replace("(Player)", "").replace(
                "(GM)", ""
            ), line
    assert PLAYERS not in "\n".join(lines)
    # A member with no character has just their own line.
    ade = lines.index("- **Ade** (Player)")
    assert ade == len(lines) - 1 or lines[ade + 1].startswith("- **")
