- **[webapp] History per reader, Recent changes, Wiki health, merging two pages,
  personal notes, and canon in a block** (lane 8 wave 2 PR 2b, #734; IS-051,
  IS-055 to IS-060, IS-105, IS-147, IS-148, D1, D69, D197, D219). Server only.
  - **History** (`GET /lore/{id}/versions`) opens to anyone who may edit the page,
    not only the GM and the primary owner, and drops a version that changed
    nothing this reader could see. Restoring an earlier version widens the same
    way: a character's own player may restore her own page, safely — her restore
    is merged against the live body, never overwriting a block she can't see.
  - **Recent changes** (`GET /wiki/recent`) is one feed — made, saved, deleted,
    put back, renamed, merged — filtered so nobody learns that something they
    cannot see has changed. Migration `8c3d4e5f6a7b` adds `wiki_events`.
  - **Wiki health** (`GET /wiki/health`, GM-only): wanted links, unlinked
    mentions, possible duplicates, orphans and stale pages.
  - **Merging two pages** (IS-060): "Merge or Keep both" starts the existing
    LLM-merge draft (`POST /lore/{id}/merge`); approving it now also moves the
    other page's aliases, links, relationships, references, appearances, owners,
    personal notes and Discussions threads onto the survivor, and trashes it.
  - **Personal notes** (IS-105, `lore_personal_notes`): a player's own notes on a
    page, read by the writer and every GM (D197), and never AI context.
  - **Canon answers wrap in a block** (IS-148, D219) instead of being refused: a
    party or private answer is written as `:::party` or `:::for`, naming a player
    as well as a character, pre-filled from the thread's or post's own audience.
    A new page made this way starts at that same audience, so its title doesn't
    leak to someone who can't read the one block on it. Every canon write adds a
    `decided in` footnote automatically, and a backfill adds one to every post
    already made canon.
  - **The NPC tracker folds into the wiki** (D1): the migration makes a People
    page for any tracked NPC with no page of that name, carrying its session
    appearances. The old tracker stays working for one more release.
  - **The 60 s wait before wiki proposals land is now usually instant**: each
    match pass fires consolidation itself once every category is in, rather than
    waiting for the 60 s backstop — which still runs, and now waits longer for a
    slow local model before giving up.
