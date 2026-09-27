- **[webapp] Quests are wiki pages now** (lane 8 wave 2 PR 4, #734, §3.7; D196).
  Server only; the quest page follows.
  - Every existing `plot_threads` row becomes a page of kind `quest`, keeping its
    title, status, sessions and reward note: the GM's private notes move into a
    `:::gm` block at the top of the body, and `player_visible` becomes the page's
    own audience — `table` when it was visible, `gm` when it wasn't. Migrations
    `8e5f6a7b8c9d` and `8f6a7b8c9d0e`.
  - **A rumour may be about no quest yet** (D196/W10). Confirming one offers
    "Make it a quest," which creates the page and posts it under whoever started
    the rumour.
  - The bot's `/quests`, the pre-session reminder's open threads, Prep's context,
    the shelf's open loops and the Quests drawer's quick add all read quest pages
    now; `GET/POST/PATCH/DELETE .../planning/threads` and `GET .../quests` are
    removed in favour of `GET/POST .../lore/quests`, filtered per reader like any
    other page. The bot's response shape is unchanged — no contract bump.
