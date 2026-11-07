- **[webapp] Pathbuilder import, the backend: a Pathfinder 2e character comes in from Pathbuilder's build JSON or its filled character-sheet PDF (#958, D82).**
  A preview first, with a report of what was read and what was not (and the
  numbers Pathbuilder worked out held against Quest Board's); then one confirm
  makes the page's sheet or, when the provenance matches, updates the same one.
  The mapping is the pack's `imports.pathbuilder` map in the Pathfinder 2e
  definition. Feats, items and spells are matched to the campaign's rules by
  name and kept as text when not found. The server never calls Pathbuilder
  (its site blocks servers): the browser fetches the JSON and posts it. The
  PDF's form fields are read, never rendered, off the event loop, with size,
  page and field limits. The page that uses it follows.
