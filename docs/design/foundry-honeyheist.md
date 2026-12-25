# Honey Heist in Foundry: the full adapter (#1528, D357)

Status: built 2026-12-16 against the **honey-heist** system (jbhaywood/
foundryvtt-honeyheist, MIT, v1.80, Foundry 13 to 14), read from its
`module/data-models.js` and `CONFIG.HONEYHEIST`. **Nothing here is measured on a
live world yet**: the fixture (`tests/fixtures/foundry_honeyheist/boris.json`)
is hand-built from the data model, and a live check on foundry-dev is pending.

D357 (owner): every game system Wayside Table supports gets a full Foundry
adapter. Until this, a Honey Heist campaign got the generic fallback.

The adapter mirrors 5e's (`adapters/honeyheist.py`, `adapters/honeyheist_character.py`)
at a much smaller scale: the system has **one actor type, `character`**, and its
data is whole numbers and keys from its own choice lists. There is nothing to
look up, no items and no play state.

## 1. Readiness

The campaign's game system key is `honeyheist`; the Foundry system id is
`honey-heist`. `foundry_system_id()` (in `adapters/__init__.py`) says so, and
`Readiness.mismatch`, the readiness check and the character frames compare the
world's id with it. The adapter has no `generic_fallback`: as for pf2e, a
campaign paired to a world running another system is refused, not sent
generically.

## 2. NPCs

`npc_actor` is the generic adapter's (name, portrait, GM-only journal) with
`type: "character"`. The creature sheet has no numbers ("No numbers" is its own
reminder), so no stats are sent; a source whose `values` has a `bear` (0 to 6)
would carry `stats.bear` and `stats.criminal = 6 - bear`. The module accepts a
`character` NPC **only where the world has no `npc` type**.

## 3. Members

`member_fields`: `system.stats.bear` and `system.stats.criminal`. Members shows
"Bear 4 · Criminal 2".

## 4. Character sheets

| Wayside Table | Actor path | Notes |
|---|---|---|
| `name` | `name` | |
| `bear` | `system.stats.bear` | 0 to 6; a sheet with none sends the definition's default, 3 |
| computed `criminal` (`6 - bear`) | `system.stats.criminal` | sent as `6 - bear`; **never read back** |
| `descriptor` | `system.descriptor` | rookie, washed-up, retired, unhinged, slick, incompetent; unset is `""` |
| `kind` | `system.bear-type` | grizzly, polar, panda, black, sun, honey-badger |
| `role` | `system.role` | muscle, brains, driver, hacker, face, thief |
| `hat` (free text) | `system.hat`, `.hat2a`, `.hat2b` | see below |
| `disguise.top_colour` | `system.disguise.colour` | the d6 index, 1 to 6; 0 is not rolled |
| `disguise.top` | `system.disguise.top` | |
| `disguise.bottom_colour` | `system.disguise.pattern` | |
| `disguise.bottom` | `system.disguise.bottom` | |
| `disguise.accessory` | `system.disguise.accessory` | 0 is none |
| `relationships` (rows) | `system.biography`, a section | see below |
| `notes` | not sent | a wiki section, not sheet data; as #1399 sends none |

**Hats.** The sheet's hat is free text. Text that is one of the system's hats
(Trilby, Top, Bowler, Flat Cap, Cowboy, Fez, Crown; case, hyphens and a trailing
"hat" ignored) goes as its key (Trilby is the system's `tribly`). Two hats
joined by "and" go as `roll-twice` with `hat2a` and `hat2b`, which is what a
pull of a Roll Twice makes ("Fez and Crown"), so a pull then a send is stable.
Anything else is sent as `hat: ""` and stays in Wayside Table; the report says so
("hat_not_sent").

**Disguise.** The sheet keeps the outfit behind the campaign option, so an
outfit with **nothing chosen** sends no `disguise` at all and Foundry's rolls
are left alone. Once any piece is chosen, all five go and an unset one is 0.
A pull maps 0 to "unset" by leaving the scalar out, so a piece cleared in
Foundry is not cleared on the sheet.

**Bear and Criminal** are build values here, not play state: the sheet holds
Bear as a plain number. A Foundry whose two do not add to 6 is noted ("Bear and
Criminal add up to 7 in Foundry, not 6. Criminal is worked out from Bear here.");
only Bear is read in.

**The biography (owner, 2026-12-15).** A send appends the relationships under
`<h2>Relationships</h2>` (a list; names and notes escaped) after the actor's own
biography. The module cuts the old section (from the heading on) and writes the
new one, leaving what the GM wrote above it, and writes nothing when the result
is unchanged. A pull cuts everything from the heading on and keeps the rest in
the projection's `extras.biography`: a round trip leaves the biography as it
was, and a GM's edit above the heading comes back. The biography has no sheet
field (the sheet's notes are a wiki section), so it is **not** read into the
sheet and not part of the build hash. The module reads it up to 8,000 characters
(`max` on the path).

## 5. The module

`sheetsHoneyHeist.js`, dispatched from `sheets.js` for a payload whose `system`
is `honeyheist`. It checks every leaf of the document's system data against the
system's key lists, accepts the biography section only if it is the four tags
the server writes (`h2`, `ul`, `li`, `strong`), makes or updates a `character`
(adopting one Wayside Table did not make only when told to), and reports no
missing items. `character.js` classifies a change to the system's own keys as a
build change, and a read path may carry a `max` (up to 16,000) for one text.

A Honey Heist character needs module **5.3.0-rc1** (`HONEYHEIST_MIN_MODULE`).

## Not in scope

Play events beyond the generic reading, and the system's roll tables.

## Checks before release

On a Foundry world with `honey-heist` installed, with the v5.3 rc:
- send a bear, and check the stats, keys, hat, disguise and the biography;
- edit the biography above the heading, send again, and check it survives;
- change Bear in Foundry and Update from Foundry;
- push an NPC and check it is a character with its journal;
- check Members shows Bear and Criminal;
- confirm `system.bear-type` and the other paths against a real actor.
