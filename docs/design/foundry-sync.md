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

## 0. Foundry is the source of truth (owner, 2026-11-29; D374)

Many groups will have played in Foundry for a long time before they try
Quest Board. **Nothing Quest Board does automatically may overwrite progress
made in Foundry.** In practice:

- **The first link** of an existing character offers "Use Foundry's
  character" first, as the recommended choice. "Use Quest Board's sheet"
  stays for a group that built in Quest Board first. Its preview already
  lists everything Foundry would lose.
- **Coins and items are never replaced wholesale.** Quest Board sends
  *changes* to Foundry, such as "+50 gp" or "add Ring of Feather Falling",
  never totals or whole inventories. It removes only items it added itself.
- **An automatic send never runs over unread Foundry changes.** If
  Foundry's build has changed since Quest Board last read it, the send waits.
  The GM sees the suggested updates (section 3) first.

## 1. Build changes in Quest Board go automatically (confirmed)

A new **sheet version** of a linked, chosen character queues the same
`update_character` that Send to Foundry queues:
- a level-up;
- a feat, spell or gear change;
- a put-back.

It goes the moment the world is open, or waits as Send does today.
- The unchanged short circuit (#1447) keeps an edit that changes nothing in
  Foundry from sending anything.
- If Foundry's build differs from what Quest Board last read, the automatic
  send waits (section 0). The sheet says "Waiting: Foundry has changes to
  look at first."
- **Send to Foundry stays**, as "Send again", for a GM who wants to force a
  send. It keeps the preview of what Foundry will change.

Edits made through the sheet's hot controls (HP, conditions) are play state:
they're never versions and never pushed.

## 2. The picture

A linked character's wiki picture changing (chosen, replaced or removed)
updates the actor's `img` and the prototype token's texture, through the
signed picture link the NPC push already uses. A Foundry portrait that was
*brought in* by #1428 is not sent back, so the two never fight over it.

## 3. Treasure: the ledger, the sheet and Foundry

**Decided (Q283 (a), owner, 2026-11-29; D373):** the ledger feeds the sheet,
and the sheet feeds Foundry, so there is one path into Foundry. **Foundry
stays the truth for what a character actually has** (section 0). The ledger
sends changes, and Foundry's changes come back.

### Quest Board → Foundry

- **Loot held by a character:** a loot entry whose holder is a character
  appears on that character's sheet as an inventory row, marked as from the
  ledger and linked to the entry. It's edited on the ledger.
  - **Assigning an entry** adds the item in Foundry.
  - **Changing the holder** moves it.
  - **Removing the entry, or giving it to the party,** removes it from
    Foundry, but only the item Quest Board added. An item that was already
    in Foundry is never removed.
- **Gold given to a character** on the ledger goes to Foundry as a change to
  their coins ("+50 gp"), converted to the system's coins: pp/gp/sp/cp, plus
  ep for 5e. Foundry's total is never overwritten.

### Foundry → Quest Board: suggested updates

The GM decides. A **Suggested updates** card on the campaign's Foundry page,
and on the character's sheet, lists what Foundry shows that the ledger
doesn't. Each suggestion has **Add to the ledger** / **Not treasure**
(dismiss):
- "Wren picked up a Potion of Healing in Foundry." → add a loot entry held
  by Wren.
- "Foundry no longer has the ledger's Ring of Feather Falling (Wren)." →
  remove the entry, or give it back to the party.
- An item moved between two characters → change the holder.

The suggestion is worked out from the play-state pull, so it needs no new
Foundry command. A dismissed suggestion doesn't come back for the same item.
This is built so a later campaign setting can apply the suggestions
automatically. The owner may choose that later, and it's not built now.

**Coins changed in Foundry** (spent at a shop, picked up) become a ledger
entry on that character on their own: "Changed in Foundry", with the session
if one is in progress. That's the [S7] rule, and it only records what
Foundry already holds, so it can't overwrite anything. The GM can edit or
reword the entry afterwards.

### The first link

Foundry's coins and items win, whichever first-link choice is made:
- Foundry's coins become **one opening ledger entry** for the character
  ("In Foundry when linked").
- Foundry's items stay. They're offered as suggested updates, so a GM can
  bring existing treasure onto the ledger or leave it.

Nothing is counted twice, and nothing Foundry had is lost.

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
- coins read in the play-state paths: pf2e keeps coins as treasure items,
  so the coin items' quantities are read and written; 5e uses
  `system.currency.*`;
- a coin write in `set_play`'s allow-list, used only when the ledger changes.

## Questions for the owner

None open:
- Q283 (a) is D373.
- The owner's review of 2026-11-29 is D374, which covers three answers:
  automatic sends confirmed; suggested updates from Foundry, which the GM
  decides; Foundry as the source of truth.
