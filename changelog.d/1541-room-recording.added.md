- **[webapp] Record the room from one microphone, or add a recording you
  already have, and name the voices before the summary is written (#1541).**
  A GM records from the browser's microphone, or uploads a file, from the
  session's Recording panel. The audio is sent in pieces as it records, so a
  closed page loses only what was not yet sent, and "Record the rest" starts a
  new part. Quest Board joins the parts, has the transcription server separate
  the voices (it needs the server's new voice-separation support), and writes
  the transcript as Voice 1, Voice 2 and so on, Voice 1 being the one who talked
  most. The GM then names each voice from two short clips as a member of the
  campaign, a guest, more than one person, or noise, and "Write the summary"
  applies the names and runs the same summary, highlights, attendance and
  notices a Discord recording gets. A voice that may be several people is
  flagged (`QB_ROOM_VOICE_SPREAD_THRESHOLD`, default 0.30). A member erased from
  a session is erased from a room recording's voices too. One migration; no bot
  API change.
