- **[webapp] In a campaign that levels by milestones, the GM can hand a level
  to the player (#1007).** Until now only the GM could level a character
  there. Beside Level up in the sheet's header a GM now has "Let Priya level
  up": it marks the character's next level as waiting, the player is told in
  the bell, and their sheet says "Level 4 is waiting" with Level up and Not
  yet, exactly as it does in an XP campaign when the XP is there. The GM's
  header then reads "Level 4 is waiting for Priya", with Take it back.
  Reaching the level clears the mark, whether the player does it or the GM
  levels the character as before. It is one level at a time, a lock on Level
  still stops the player, and the server refuses a player's level-up in a
  milestone campaign unless the mark is set. Marking a level makes no version
  of the sheet, is not part of a sheet's export, and nothing about it goes to
  email or Discord. An XP campaign is unchanged: its levels wait on the XP.
  The demo seed's Hollow & Ash now levels by milestones, with Tam Ridley's
  level 4 waiting. Migration `c1007a1b2c3d` adds three nullable columns to
  `character_sheets` and the `level_waiting` notification kind.
