- **[webapp] Character sheets and stat blocks are kept on the server.** A
  player character's page, an NPC's or a creature's can now carry a sheet,
  made with the game's own definition (or a generic one for any game without,
  and for a campaign with no system). Every value is checked against the
  definition as it is saved; each field can be shown to the table, the party,
  just its player and the GMs, or chosen people, and a character's player
  always reads the whole of their own sheet. A GM can lock part of a
  character's sheet. Autosaves that cross another window's edit are refused
  with the sheet as it now stands, edits keep a history (one entry per person
  per ten minutes of editing) that can be put back, and hit points and
  conditions change at the table without filling that history. Rows added
  from loaded rules keep their numbers if the pack is later taken down. The
  page's stat block is written from the sheet, and every reader gets only the
  lines they may see. A sheet exports as Quest Board JSON. Nothing on screen
  yet (#737).
