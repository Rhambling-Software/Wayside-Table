- **[repo] Journeys J2 and J4b cover lane 10 (#736).** J2 asserts what reaches
  the bot — a vote's number and closing time, the confirmation's number, a ❔ from
  Discord showing on the session page, the cancel reason, and a Discord DM with the
  bell's line — and what reaches Mailpit: the confirmation to the player's own
  address, the time in her zone, the unsubscribe headers, answering from the email,
  and Stop → Undo → Stop. The new J4b tests the bot from Settings → Recording and
  checks nothing else happened, and that a recording whose announcement lands
  nowhere still records and says so (D171). The fake bot hands a test's
  generated near-silent WAVs over as the real bot does. J2's bell check no longer
  depends on how many rows earlier runs added (#887).
