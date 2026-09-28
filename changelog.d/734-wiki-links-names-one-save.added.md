- **[webapp] The wiki's links, references and names, one Save, and who may edit**
  (lane 8 wave 1 PR 2a, #734, #779; IS-033, IS-036, IS-037, IS-042, IS-046, IS-048,
  IS-049, IS-053, IS-054, IS-085, IS-088, IS-399; D72). Server only; the pages follow.
  - **Links are records.** Every `[[link]]` and footnote in a page's text is written
    to `lore_links` / `lore_references` on each save (and backfilled by migration
    `8b2c3d4e5f6a`), each with the block it sits in, read per reader: "Mentioned in"
    never names a page, or a link inside a block, the reader can't see. An article
    now says what each name it links means to its reader (a page, the
    disambiguation page, plain words for a page they can't see, or wanted), and
    lists the footnotes they may open (`https`, a thread or post, a moment in a
    session, a rule), numbered for them. The server never fetches a URL.
  - **Names (D72).** A name another page has is a 409 that says what to call the
    two ("Kettlebridge (town)", "Kettlebridge (boat)"); the bare name then opens a
    disambiguation page (`GET /lore/by-name/{name}`), unless a GM points it at one
    page. A renamed page keeps its old name as another name, and can rewrite the
    links that use it; a renamed character keeps their `:::for` blocks.
  - **One Save.** A save sends the `version_id` it started from; if someone saved
    since, it is a 409 carrying the page as it now is, and nothing is saved. A
    phone can save one heading's section (`GET /lore/{id}/sections/{n}`).
  - **Who may edit** (Settings → Wiki): only the GMs, players their own pages (the
    default, and today's behaviour — now including pages they made, which they may
    start), players anything, or players suggest. A suggestion — a new page, an
    edit, a relationship — waits in the GMs' queue and is merged as its writer, so
    nothing they couldn't see is touched.
  - **Relationships** have an audience of their own and may start and end in a
    session. **Templates** per kind and the **reputation levels** (Pathfinder's
    seven to start) are the campaign's to change; exports carry all of it.
