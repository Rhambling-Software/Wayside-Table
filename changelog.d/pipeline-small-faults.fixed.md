- **[webapp] A long recording works with silence trimming off.** Each long track
  is sent to the speech server in thirty-minute parts instead of all at once, and
  a player who hardly spoke no longer fails the transcript for everyone. (#1628)
- **[webapp] An odd answer from the AI model does less harm.** Key moments that
  come back unreadable no longer replace a good quote board, a title or wiki
  suggestion that isn't text is left out by itself, and a problem while saving
  key moments no longer loses the summary. (#1628)
- **[webapp] A plain `.aac` file can be used as a session's recording.** (#1628)
