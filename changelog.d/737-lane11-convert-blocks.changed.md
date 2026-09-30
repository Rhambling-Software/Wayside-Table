- **[webapp] Existing stat blocks become blocks on the new sheets, automatically.**
  On upgrade, every person's and creature's stat block turns into a creature
  sheet for its game — Pathfinder 2e, D&D 5e, a game added by a content pack,
  or the generic stat block when its game is gone — keeping who could see it:
  a block everyone could read stays readable by everyone at the table, and a
  GM-only or player-private one stays with the GMs. Nothing is lost: the old
  block is kept with the sheet, a value that doesn't fit the new sheet is kept
  aside rather than dropped, and the page's block is rebuilt the first time
  it's opened. The stat block editor on a page, the importer, "Stat block" and
  "Convert stats" all work on the sheet now; a drafted stat block fills the
  new block's fields and, once approved, lands on the page's sheet instead of
  in its text. Administrators can run `python -m app.sheets.rebuild_projections`
  (with `--dry-run` to see what it would do); the worker also does it once
  when it starts (#737).
