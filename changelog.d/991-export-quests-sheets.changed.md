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
  GMs only until a GM shows it again.
  **A sheet's version history does not travel:** the sheet arrives with one
  version, "Imported with the campaign", and "Put back" has nothing older to
  offer. **A character still being started does not travel:** its player
  starts it again in the new campaign.
  **A sheet is only ever put under the definition it was made under.** The
  built-in ones are on every server; for a content pack's, the import looks
  for the identical definition and installs nothing, so a sheet whose rules
  are not on the new server is left out and its page arrives with its
  printed block as before. The import says so: under "Imported …" it lists
  each such page with the rules it needs (`sheets_left_out` in the
  response), and once an administrator has loaded those rules as a content
  pack, importing the file again brings the sheets. Rows from a pack the new
  server lacks read from their kept copy, marked as removed.
  **XP is what it was.** The campaign's parties and who was in them now
  travel, and an XP award keeps whose it was and the day it was given, where
  an import used to make every award the one party's: with sheets arriving,
  that would have counted every award on every sheet and lit "Level n is
  waiting" for characters who had earned none of it. An award to a party is
  that party's; an award to one character counts for nobody until that
  character's placeholder is claimed, and is the character's again then; an
  award to somebody or some party the file does not hold stays in the ledger
  and counts toward no sheet. A claimed character is in the party it was in,
  and one who had left or retired is not put back in the main party. The new
  campaign is linked to the same game system and levels the same way.
  A quest's file under `wiki/` gains a `## Quest` section and a page with a
  sheet a `## Stat block` section. A Quest Board older than this one refuses
  a schema 17 file by its version. An archive from before this release
  imports as it did, with two differences, both refusals or narrowings: a
  printed block's line for named people now comes back for the GMs only, and
  a page whose `stats` is not a stat block (a file edited by hand) is refused
  with a message naming the page, where it used to import and then fail each
  time the page was opened. Maps and handout files are still to come. See
  `docs/API.md`.
