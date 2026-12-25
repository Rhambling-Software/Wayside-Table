# Wayside Table → Foundry, automatically (v5.1, item 3)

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
  consumable counts are pulled whenever the world is open, and Wayside Table
  never pushes them. Hero points at session start are the one exception, as
  now.
- **The first link** is still the one-time choice. Nothing is pushed for a
  character until it has been made.
- **A build change made in Foundry** still shows "Foundry's build differs",
  with Update from Foundry.

## 0. Foundry is the source of truth (owner, 2026-11-29; D374)

Many groups will have played in Foundry for a long time before they try
Wayside Table. **Nothing Wayside Table does automatically may overwrite progress
made in Foundry.** In practice:

- **The first link** of an existing character offers "Use Foundry's
  character" first, as the recommended choice. "Use Wayside Table's sheet"
  stays for a group that built in Wayside Table first. Its preview already
  lists everything Foundry would lose.
- **Coins and items are never replaced wholesale.** Wayside Table sends
  *changes* to Foundry, such as "+50 gp" or "add Ring of Feather Falling",
  never totals or whole inventories. It removes only items it added itself.
- **An automatic send never runs over unread Foundry changes.** If
  Foundry's build has changed since Wayside Table last read it, the send waits.
  The GM sees the suggested updates (section 3) first.

## 1. Build changes in Wayside Table go automatically (confirmed)

A new **sheet version** of a linked, chosen character queues the same
`update_character` that Send to Foundry queues:
- a level-up;
- a feat, spell or gear change;
- a put-back.

It goes the moment the world is open, or waits as Send does today.
- The unchanged short circuit (#1447) keeps an edit that changes nothing in
  Foundry from sending anything.
- If Foundry's build differs from what Wayside Table last read, the automatic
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

### Wayside Table → Foundry

- **Loot held by a character:** a loot entry whose holder is a character
  appears on that character's sheet as an inventory row, marked as from the
  ledger and linked to the entry. It's edited on the ledger.
  - **Assigning an entry** adds the item in Foundry.
  - **Changing the holder** moves it.
  - **Removing the entry, or giving it to the party,** removes it from
    Foundry, but only the item Wayside Table added. An item that was already
    in Foundry is never removed.
- **Gold given to a character** on the ledger goes to Foundry as a change to
  their coins ("+50 gp"), converted to the system's coins: pp/gp/sp/cp, plus
  ep for 5e. Foundry's total is never overwritten.

### Foundry → Wayside Table: suggested updates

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
  ("Matched to Foundry's coins when linked").
- Foundry's items stay. They're offered as suggested updates, so a GM can
  bring existing treasure onto the ledger or leave it.

Nothing is counted twice, and nothing Foundry had is lost.

### As built (#1464, 2026-11-29)

- **Where it lives:** `app/services/foundry_ledger.py` (the three flows),
  `app/foundry/adapters/ledger_items.py` (coins and carried items read from a
  report, per system) and the module's `scripts/ledger.js`. The link's state
  is one JSONB column, `foundry_links.ledger`; the suggestions are
  `foundry_suggestions`.
- **The sheet's ledger rows are read, not stored.** "From the party ledger"
  on a sheet is the ledger's lines that character holds, read on every page
  load (`GET …/lore/{entry}/ledger-items`). A copy on the sheet would have to
  be kept in step on every ledger write and could drift; a read can't.
- **Coins and items travel in the build report**, not the play-state pull:
  the build report already reads every carried item (and pf2e's coins are
  treasure items), and dnd5e's `system.currency` was added to it. Both are
  kept out of the build projection, so a purchase never reads as "Foundry's
  build differs" and never holds an automatic send. A coin change reaches the
  ledger after the report's 30-second quiet time.
- **Sending:** a ledger change is noted in its own transaction (an outbox on
  the link: signed copper, and "items changed"), and a worker turns it into
  one `set_play` command at queue slot 3, coalesced while it waits for the
  world. Coins go as signed amounts per coin; pf2e's own purse makes change,
  and dnd5e's is made change for by breaking larger coins first. The items
  go as the full list of the ledger's lines that character holds; the module
  removes only items carrying `flags.quest-board.loot` that aren't on it,
  marks Foundry's own item when the GM added it to the ledger, and changes a
  quantity only by the difference since the last send.
- **Applied once (#1769).** Coins and quantities travel as differences, so a
  command that arrives twice must change nothing the second time. The actor
  keeps the ids of its last 20 ledger commands (`flags.quest-board.ledger`)
  and an item the id of the last one that changed its count. dnd5e writes the
  coins and the id together; pf2e writes the id straight after its purse has
  moved, and puts back what it took when giving change fails.
- **What came back is what was done.** The answer names the items that are
  really there. The rest is worked out again and goes as a new command.
- **A send that ends without an answer.** One that waited too long and never
  left goes back to the outbox. Any other (cancelled, or no answer after five
  tries) is shown to the GM as a change Foundry didn't make. A late "yes"
  settles it and a late "no" isn't counted twice. Nothing is sent again by
  itself, because Foundry may have made the change.
- **Another actor.** Linking a character to another actor cancels what was on
  its way to the old one, so a late answer can't bring the old actor back.
- **Locks.** The link's ledger state is written whole, so every change to it
  holds the link's row; a caller that also takes the command takes that first.
- **Coins from Foundry:** the link remembers the total the ledger expects;
  a report that differs while no ledger command is with Foundry becomes a
  "Changed in Foundry" entry (`foundry_origin = 'change'`), in gold pieces,
  with the session if one is in progress. Entries Foundry made are never
  sent back, removed or restored included.
- **The opening entry** is the difference between Foundry's coins and the
  ledger's own total for that character, so a ledger that already tracked
  some of it isn't counted twice. Gold recorded before the first report isn't
  sent (the opening reconciles it).
- **Limit:** one command carries at most 100 ledger items per character. The
  rest stay out of Foundry, and the GM is told how many.
- **Not built:** a ledger line's *name* change doesn't rename the Foundry
  item (the item is Foundry's once it's there); a gold line in a currency that
  isn't a coin ("favours") is never synced; a failed coin change isn't
  retried (the reason is shown to the GM on the sheet), while failed items
  are retried up to three times.

### After the rc1 live check (2026-11-30)

- **Ledger commands were cancelled before they left.** The stale check meant
  for the session-start hero point reset dropped every `set_play` without a
  live session, which included the ledger's. It now drops only a hero reset
  (`_is_hero_reset`: `set_play` at `PLAY_INDEX` carrying a `session_id`).
  Ledger changes and portraits are never stale.
- **Which consumables a character carries counts as build (§0).** A potion
  deleted in Foundry was put back by the next automatic send, because
  consumables were left out of the build entirely. A consumable added or
  removed now reads as "Foundry's build differs", holds the automatic send,
  shows in the diff and is removed from the sheet by Update from Foundry. A
  change of count alone is still play state. The build hash is unchanged
  (`consumables_differ` is checked beside it), so no character linked before
  this reads as changed.
- **The opening entry** reads "Matched to Foundry's coins when linked": it is
  the amount that makes the ledger match Foundry's coins, not the amount
  Foundry held.
- **The sheet state's `has_sheet`** now says whether a sheet exists. It used
  to mean "has a page", so a page with no sheet offered "Use Wayside Table's".
  `can_send` follows it.

### After the rc2 live check (2026-11-30)

- **A refused gold change is kept per ledger line.** A withdrawal Foundry
  refused ("Not enough coins.") was dropped from the outbox, so deleting its
  ledger line then sent the opposite (+1000 gp) for a change that never
  happened. Each ledger command now carries which lines its coins came from
  (`gold_entries`). A refusal records them in `ledger.refused`, and a later
  removal or restore of such a line settles against it and sends nothing.
  A refused line never holds back any other change. A late success clears it.
  Items already worked from what Foundry took (`loot_sent` is written only
  on success). A failed add whose line is then removed now sends no item
  change at all.
- **An automatic send asks for a fresh report first, with the world open.**
  The module reports a build change only after 30 s of quiet, so under load
  Update from Foundry read a report from before a deletion, released the
  waiting send, and the send put the deleted item back. With a holder
  connected, an automatic send (including the one Update from Foundry
  releases) records a `verify` marker and leaves the same note a Refresh
  does, so the module reports every watched build at once.
  - The fresh report decides, in `store_build`: it goes only if Foundry's
    build still matches the agreed one (`foundry_autosend.note_verified`,
    then `auto_send(..., verified=True)`). If it differs, the send is held.
  - No fresh report within 90 s (`VERIFY_SECONDS`): the send is held for the
    GM.
  - With no world open, the command waits in the queue as before.

### After the rc3 live check (2026-11-30)

- **A version saved while another send is under way is no longer lost.** On
  dev a level-up to 5 was saved while an earlier send (a species change) was
  with Foundry. The level-up's automatic send recorded its `verify` marker
  and asked for a fresh report. Then the earlier send's result came back, and
  `foundry_sheets.on_result` rebuilt `link.report` from that result, which
  removed the marker. The fresh report found no marker and released nothing.
  Foundry stayed at level 4, with a report of "level: ours 5, theirs 4" (the
  sheet against the earlier send's read-back).
  - `on_result` now keeps a waiting send's marker when it rewrites the
    report.
  - **The convergence check.** Every successful character result notes one
    more automatic send (`foundry_autosend.note_followup`), by the command's
    author. If the sheet has moved on since the command was built, that send
    carries the newer version. If it hasn't, it ends at `unchanged`. It never
    loops, a failed command never gets here, and a held or pending link is
    skipped.
  - **Unchanged before verifying.** `auto_send` now compares the sheet's
    digest with the last push (`_already_pushed`) before asking Foundry for a
    fresh report, so a check with nothing to send costs no refresh.

### After the rc4 live check (2026-11-30)

- **No suggestion seen for Ivo's picked-up items: a test-script fault, not the
  feature.** The rc4 scripts read `.suggestions` from
  `GET /campaigns/{id}/foundry/suggestions`, which answers a plain list, so
  they never saw one; each suggestion was then cleared when the script removed
  the item again, which is why the database held none. rc1's script read the
  list and saw them. Tests now cover a picked-up 5e item suggested once and
  surviving a held automatic send, a send's result and the follow-up.
- **Build gear is never treasure (refines D374).** Foundry's items at the first
  link become suggestions only when they are not the sheet's build rows. A
  carried item is skipped when it carries Wayside Table's row flag, or its name
  is the name of one of the sheet's entries (the entry's own name, or its rules
  record's). "Use Foundry's character" and Update from Foundry read Foundry's
  items onto the sheet without stamping them, and each had become a "gained"
  suggestion (six for Wren on dev). Pending suggestions this rule now excludes
  are removed at the next report (`foundry_ledger.recompute`,
  `_sheet_row_names`).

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
