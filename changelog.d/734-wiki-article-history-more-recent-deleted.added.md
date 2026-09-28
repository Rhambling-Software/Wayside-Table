- **[webapp] An article's read view, History, More, Recent changes and Deleted
  articles (lane 8 PR P2, #734; WIKI-3, WIKI-5, WIKI-6, WIKI-17, WIKI-18).**
  - **An article** (`/wiki/:entryId`) renders the body through `WikiText`
    (PR P1) with the server's own `?as_user=` for a GM's "See it as…"; a page
    outside the reader's audience says only "This page isn't shared with you"
    (W3). Relationships, appearances, mentioned-in, references and a timeline
    follow, with a margin for the picture, facts, a stat block, and (an item
    page) who has had it.
  - **History** (`/wiki/:entryId/history`) restores through the server's own
    `POST …/versions/{id}/restore`, replacing the old article page's plain
    PATCH, which never called it.
  - **The ⋯ More menu**: adding to a session's shelf, the three LLM drafts,
    Convert the stats, merging a page into this one, and deleting with an
    undo — replacing the last `alert()`-shaped delete in the product.
  - **Recent changes** (`/wiki/recent`) and **Deleted articles**
    (`/wiki/deleted`, GM only) round out the wiki's four remaining P1/P2
    surfaces; the front page's "All recent changes" now leads to the former.
  - Lane 7's Read · Talk · History tab bar is kept; History is now a plain
    link to its own page rather than an inline panel.
  - The read half of `WikiArticle.jsx` is deleted; its edit half stays at
    `/wiki/:entryId/edit` until PR 3 rebuilds the editor.
  - Frontend only: no backend or bot change.
