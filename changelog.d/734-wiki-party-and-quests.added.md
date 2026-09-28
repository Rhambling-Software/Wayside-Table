- **[webapp] The party and the quest log, as wiki pages (lane 8 PR P5, #734;
  WIKI-12, WIKI-13).**
  - **The party** (`/wiki/party`): each party's home base, fund, XP pool,
    members with pronouns and companions, and active quests; What we carry
    (notable items, then the ledger, filtered by holder; add, give, change);
    XP and gold side by side with each character's total; downtime with
    Pathfinder's activities to pick from and a GM's Approve; Who has been in
    it, current then former, with moving a character to another party and
    why; and Where we stand in the margin. Removing a line is undone, never
    confirmed (D12). A player adds to the ledger only where the campaign
    allows it and changes only her own lines (D6); an unplaced row counts in
    the main party (D236).
  - **Quests** (`/wiki/quests`): Rumours waiting for the GM first, then each
    status, with its colour, a failed quest struck through, when it started,
    and "The quest log did not load" rather than an empty list. A new quest is
    a new page, opened in its editor.
  - The Contents gains Quests and The party under The wiki; "Quests & loot"
    goes. **`/campaigns/:id/manage` now redirects to the party page**, and the
    old campaign page is deleted with `LootLedger`, `QuestLog` and the
    components only it used. An ownership offer is answered with Accept and
    Decline on This week's banner itself.
  - Frontend only: no backend or bot change.
