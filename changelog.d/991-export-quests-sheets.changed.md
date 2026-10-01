- **[webapp] A campaign's export now carries each quest's details and each
  character sheet and stat block, and an import brings them back (#991,
  part 1; export schema 17).** A quest used to come back as a plain page: no
  status, giver, reward or objectives, and so not in the quest log. A
  character or a stat block came back as the block its page printed, with no
  sheet behind it. Both now travel on the page's own entry in `data.json`
  (`quest` and `sheet`), so they go where the page goes, into the bin with a
  binned page. **A quest** keeps its status, giver, reward, sessions, story
  arc and objectives; a hidden objective stays hidden. **A sheet** keeps its
  values, its rows, the damage taken and conditions, its locks, its kept
  rolls and the day it was made, and a character's player owns it again once
  the GM gives their placeholder to their account. Nothing is shown wider
  than it was: an objective or a field for the table or the main party comes
  back as it was, and one for named people or one person comes back for the
  GMs only until a GM shows it again. A sheet's history does not travel (it
  arrives with one "Imported with the campaign" version), nor does a
  character still being started. **A sheet is only ever put under the
  definition it was made under.** The built-in ones are on every server; for
  a content pack's, the import looks for the identical definition and
  installs nothing, so a sheet whose rules are not on the new server is left
  out, its page arrives with its printed block as before, and the import's
  answer lists it (`sheets_left_out`): load those rules and import again.
  Rows from a pack the new server lacks read from their kept copy, marked as
  removed. The new campaign is linked to the same game system and levels the
  same way, and XP awards keep the day they were given, since a sheet counts
  the awards since it was made. A quest's file under `wiki/` gains a
  `## Quest` section and a page with a sheet a `## Stat block` section. A
  Quest Board older than this one refuses a schema 17 file by its version;
  an archive from before this release imports as it did, except that a
  printed block's line for named people now comes back for the GMs only.
  Maps and handout files are still to come. See `docs/API.md`.
