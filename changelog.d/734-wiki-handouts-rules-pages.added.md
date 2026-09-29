- **[webapp] Handouts and Rules & bestiary, two new chapters of the wiki
  (lane 8 page P6, #734; WIKI-14, WIKI-15).**
  - **Handouts** (`/wiki/handouts`): a GM's handouts by session with who each
    went to, the ones not shown yet first as GM prep, and a reveal outside
    play as "Between sessions". **Show it** picks who (the audience picker,
    characters first), posts to Discord unless switched off (D61), says
    when, and names the piece of a letter shown in parts; **Take it back**
    uses the server's own revoke route. A player reads what was shown to
    her, by session, "Just you" on hers alone, and may add one (just her and
    the GMs) where the campaign lets her write pages.
  - **A handout's own page** shows its file: an image, a PDF previewed in the
    browser's viewer with "Download the PDF" beside it (download only on a
    phone), or plain text. Every file is read through the authorised files
    route, never a `/media/` address.
  - **Rules & bestiary** (`/wiki/rules`): search the campaign's loaded rules,
    each hit tagged as rules; a rule opens with its source, a creature as a
    stat block, and a GM can **Make it ours**. The licence line for each
    loaded pack sits at the foot; with no pack loaded the page says where a
    GM loads one.
  - **Server (#916):** a live reveal that covers a player opens that
    handout's page to her to read (rendered for her, so GM blocks never
    reach her), and nothing else — not the wiki's lists, search or any
    write; taking it back closes it again. `GET /api/campaigns/{cid}/handouts`
    lists the handouts shown to the reader, grouped by session. A player's
    own handout page is hers and the GMs'. A page made with "Make it ours"
    says which rules entry it came from.
  - Both chapters join the Contents' wiki group.
