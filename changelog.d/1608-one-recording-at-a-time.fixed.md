- **[webapp] A session's recordings are transcribed one at a time (#1608).** Two
  recordings of one session could be transcribed at once, and the last to finish
  replaced the other. The bot now keeps the second one and sends it again when it
  next starts, including when the session is being recorded in the room. A
  transcript a GM writes while a recording is being transcribed is
  kept, and the new one goes in Versions. A new transcript no longer inherits the
  deletion date of an old one in the bin.
