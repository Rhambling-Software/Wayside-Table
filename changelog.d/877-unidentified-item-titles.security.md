- **[webapp] An unidentified item's true name no longer reaches players
  outside the wiki (#877).** A page with a name the party knows it by ("A
  tarnished silver ring") showed that name on every wiki read, but not
  everywhere a page is named. A player could read the real one in the
  page's History, in the bell line, email and Discord post for a handout
  shown to them, in a reveal's own title, in "another page is already
  called that" when they guessed it, in a campaign timeline row with no
  words of its own, in the quest log, the bot's `/quests`, the pre-session
  reminder's open threads and the session page's open loops, in "Add to a
  sheet", in the name a new character sheet starts with, in "… reached
  level 7" and in a rest's "… has no hit dice". The wiki's list was also
  sorted by the real name. Each now uses the name the reader knows; a GM
  still reads the real one in their own views, and words written once for
  everyone (a reveal, a Discord post, a milestone) carry the party's name.
  A new test lists every read of a title in the server and fails on one
  nobody has classified (`tests/wiki/test_title_readers.py`).
