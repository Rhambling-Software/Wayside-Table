- **[webapp] Sheets reach Admin, the rules, Prep and Members & characters (#737).**
  Admin → Content packs lists every sheet definition on the instance — built
  in, from a pack, or made from a pack's older stat blocks — with its version,
  whether it is active or deprecated, how many sheets are on it and how its
  fixtures did; a pack's row names its own definitions and which sheets are
  still on an older version. Loading a pack that carries definitions shows the
  validator's report for each: activated or not, every error (with a "did you
  mean" where there is one), every warning, and which fixtures failed and why.
  One error stops that definition only; the pack's content still goes in, and
  a campaign's own pack says its definitions are not used. An open rules
  result has **Add to a sheet ▾**, listing the characters and blocks the reader
  may edit that take it — a player's own character, a GM's every sheet — and
  puts the entry on with where it came from; a reader with nothing to edit
  gets no menu. Instant NPC can **Save as a page, with a block**: a new NPC
  page with a block drafted for the campaign's game, waiting in Suggested wiki
  updates to be checked (no button where the game has no block to draft).
  Members & characters has **Open the sheet** on a character whose page has
  one, and the members list names each character's `sheet_id`.
