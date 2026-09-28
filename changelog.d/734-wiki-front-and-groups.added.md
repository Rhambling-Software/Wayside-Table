- **[webapp] The wiki's front page and a group, rebuilt (lane 8 PR P1, #734;
  WIKI-1, WIKI-2, D60).**
  - **The front page** (`/wiki`) leads with a search box scoped to the wiki and
    the rules, then "Recently revealed or updated" (the top of Recent changes,
    D60), "People you've met" (appearances the reader may see, most recent
    session first), and Browse by group. A GM's copy also carries "Waiting for
    you" (the top of Suggested wiki updates) and Wiki health's counts.
  - **A group** (`/wiki/g/:group`) lists a group's pages A to Z, narrowed by
    type with a chip when it holds more than one — People, Places, Groups and
    Things are now Contents entries; Events and Lore stay reachable only from
    Browse by group. `WikiFront.jsx` and its test are deleted.
  - **`WikiText`** (`src/wiki/`): the parser and renderer for the wiki's block
    syntax (`:::gm`, `:::for`, `:::party`, footnotes, `[[links]]`) that PR P2
    wires into the article page — built here, tested, and not yet on any page.
  - Frontend only: no backend or bot change.
