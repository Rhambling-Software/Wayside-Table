- **[webapp] A wiki page in the bin now travels in a campaign's export, and
  an import puts it straight into the bin (#1009).** Since #990 a binned page
  was left out of the file, so moving a campaign ended the days a GM has to
  restore it (30 unless the instance says otherwise). It is now carried in
  `data.json` (a new `wiki_bin` section; export schema 16) with the time it
  was binned, and an import writes it already binned: for the GMs only until
  one restores it, never live for a moment, and with the days it had left
  rather than a fresh count. What stood
  beside it comes back as it stood (its aliases, owners, relationships, name
  targets, picture, shelf cards and prep items, the thread about it), so
  Restore brings back what it would have in the old campaign. What was shown
  at the table stays shown until a GM takes it back, as it does where it came
  from: a card shown from the page, and the page's own reveal when it was
  shown in a session, are still listed under that session for the people they
  were shown to, by the title they were shown with; a player's handouts list
  leaves the page out until it is restored. A binned page is in nothing a person reads:
  no file under `wiki/`, no count in `README.md`, its picture under
  `media/bin/lore/`. **A page already past the bin's days when the file is
  imported is deleted by the next daily purge**, as it would have been where
  it came from, so restore it as soon as you have imported. Every other bin still
  stays behind, and an archive from before this release imports as it did. A
  Quest Board older than this one refuses a schema 16 file by its version;
  this one now says "made by a newer Quest Board … update, then import it
  again" when it meets a file newer than it reads. A fact or a timeline row
  that names a page further down the file now keeps its link on import, where
  it used to lose it. See `docs/API.md`.
