# Quest Board → Foundry, automatically (v5.1, item 3)

Status: design, 2026-11-29. It builds on `foundry-sheets.md` (D367, D369) and
carries out what the owner decided there as **[S7]**:
- automatic push of inventory, effects, resources, weapons, gold, level and
  picture;
- the **party ledger as the source of truth for treasure**, mirrored into
  Foundry as changes;
- **gold spent in Foundry becomes a ledger entry**.

Today none of this happens:
- a linked character goes to Foundry only when someone presses **Send to
  Foundry**;
- coins never travel (D369 (d));
- the ledger (`loot_entries` with a holder, `gold_ledger_entries` per
  character) and the sheet's inventory and coins are not connected at all.

## What stays as it is

- **Foundry owns play state** (D367): HP, conditions, slots, uses and
  consumable counts are pulled whenever the world is open, and Quest Board
  never pushes them. Hero points at session start are the one exception, as
  now.
- **The first link** is still the one-time choice. Nothing is pushed for a
  character until it has been made.
- **A build change made in Foundry** still shows "Foundry's build differs",
  with Update from Foundry.

## 1. Build changes in Quest Board go automatically

A new **sheet version** of a linked, chosen character queues the same
`update_character` that Send to Foundry queues:
- a level-up;
- a feat, spell or gear change;
- a put-back.

It goes the moment the world is open, or waits as Send does today. The
unchanged short circuit (#1447) keeps an edit that changes nothing in Foundry
from sending anything. **Send to Foundry stays**, as "Send again", for a GM
who wants to force it.

Edits made through the sheet's hot controls (HP, conditions) are play state:
they're never versions and never pushed.

## 2. The picture

A linked character's wiki picture changing (chosen, replaced or removed)
updates the actor's `img` and the prototype token's texture, through the
signed picture link the NPC push already uses. A Foundry portrait that was
*brought in* by #1428 is not sent back, so the two never fight over it.

## 3. Treasure: the ledger, the sheet and Foundry

**The open question (Q283).** The ledger records what the party found and who
carries it. The sheet records what the character carries. Recommended: **the
ledger feeds the sheet**, and the sheet feeds Foundry, so there is one path
into Foundry.

- **Loot held by a character:** a loot entry whose holder is a character
  appears on that character's sheet as an inventory row, marked as from the
  ledger and linked to the entry.
  - Changing the holder moves the row.
  - Removing the entry, or giving it to the party, takes the row away.
  - These rows are edited on the ledger, not the sheet, and they reach
    Foundry like any other row (section 1).
- **Gold held by a character:** the sum of that character's
  `gold_ledger_entries` *is* the sheet's coins, read-only on the sheet
  (converted to the system's coin fields: pp/gp/sp/cp, plus ep for 5e).
  Coins then go to Foundry as part of the character's play state, pushed
  only when the ledger changes.
- **Gold changed in Foundry** (spent at a shop, picked up) is pulled with the
  play state, and the difference becomes a **ledger entry** on that
  character: "Changed in Foundry", with the session if one is in progress.
  The sheet's coins follow. This is the owner's [S7] rule.
- **An item gained or dropped in Foundry** is a build change, as today: "Foundry's
  build differs" and Update from Foundry. The ledger isn't changed
  automatically. A GM records treasure on the ledger, and Update from Foundry
  shows the GM what the character picked up. If an item that came from the
  ledger is removed in Foundry, the sheet flags it for the GM ("Foundry no
  longer has the ledger's Ring of Feather Falling") instead of changing the
  ledger.

**Coins on the first send** (`foundry-sheets.md` §4): with the ledger as the
record, a newly created actor gets the ledger's coins, and an adopted actor
does too; Foundry's own coins are replaced. A first link that reads in
Foundry's character ("Keep Foundry's") records Foundry's coins as one
opening ledger entry, so nothing is counted twice.

## 4. Effects and resources

- **Effects** (pf2e effect items, 5e ActiveEffects that aren't conditions)
  are build data when the sheet records them (a feat's lasting effect), and
  travel with section 1.
- **Temporary ones** (a spell's buff in combat) are Foundry's play state and
  aren't pushed.
- **Resources'** maximums are build data (section 1); their current values
  are play state (pulled).

## 5. What the module needs

Nothing new for section 1, which uses the existing `update_character`.
Section 2 uses the existing picture link and an actor update.
Section 3 needs:
- coins read in the play-state paths (pf2e `system.currency`? no: pf2e keeps
  coins as treasure items, so the coin items' quantities are read and
  written; 5e `system.currency.*`);
- a coin write in `set_play`'s allow-list, used only when the ledger changes.

## Questions for the owner

- **Q283:** does the ledger feed the sheet (recommended), or does it go to
  Foundry on its own?
